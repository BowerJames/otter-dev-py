"""The project's scenarios and runs as the page gets them (otter_dev.ui.models). No web code here."""

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import JsonValue

from otter_dev import cleaning
from otter_dev.components import ComponentNode, EnvValue, ids_in, plain, variables_in
from otter_dev.errors import InvalidInput
from otter_dev.files import Inline, Ref, locate, read_file
from otter_dev.notes import read_notes
from otter_dev.runs import StoredRun, find_run, find_runs, select_runs, split_running
from otter_dev.scenarios import Scenario, find_scenarios, load_recorded, load_scenario
from otter_dev.settings import Root
from otter_dev.ui.models import (
    Choice,
    CleanUp,
    Deleted,
    Everything,
    Folder,
    Kept,
    File,
    Link,
    Project,
    Run,
    RunDetail,
    RunStatus,
    ScenarioDetail,
    ScenarioSummary,
    Setup,
    SetupAction,
    SetupComponent,
    Variable,
)

__all__ = ["Views"]


@dataclass(frozen=True)
class _Notes:
    """A scenario's notes, with those at the top of the files it names."""

    about: str | None
    components: dict[str, str | None]
    actions: list[str | None]


@dataclass(frozen=True)
class Views:
    root: Root
    folder: Path
    """The project's folder: paths are shown from here."""
    recording: bool
    can_stop: Callable[[str], bool] = lambda run_id: False
    """Whether the run with this id was started from the page and is still going."""

    def project(self) -> Project:
        return Project(
            name=self.folder.name, path=str(self.folder), root=self._path(self.root.path), recording=self.recording
        )

    def scenarios(self) -> list[ScenarioSummary]:
        found = find_scenarios(self.root)
        named = Counter(name for name, _ in found)
        runs: dict[str | None, list[StoredRun]] = {}
        for run in find_runs(self.root.runs):
            runs.setdefault(run.started.scenario, []).append(run)
        summaries = []
        for name, path in found:
            scenario, error = self._load(path, alone=named[name] == 1)
            its_runs = runs.get(name, [])
            summaries.append(
                ScenarioSummary(
                    name=name,
                    path=self._path(path),
                    about=read_notes(path).about,
                    error=error,
                    components=len(scenario.components) if scenario else 0,
                    actions=len(scenario.actions) if scenario else 0,
                    runs=len(its_runs),
                    last_run=self._run(its_runs[0]) if its_runs else None,
                )
            )
        return summaries

    def scenario(self, name: str) -> ScenarioDetail:
        """Raises InvalidInput if there is none; one that doesn't load is given with its error."""
        paths = [path for each, path in find_scenarios(self.root) if each == name]
        if not paths:
            raise InvalidInput(f"no scenario {name!r}")
        path = paths[0]
        scenario, error = self._load(path, alone=len(paths) == 1)
        runs = [run for run in find_runs(self.root.runs, scenario=name) if run.started.scenario == name]
        return ScenarioDetail(
            name=name,
            path=self._path(path),
            error=error,
            setup=self._setup(scenario, notes=_notes(scenario, path)) if scenario else None,
            files=self._files(path),
            runs=[self._run(run) for run in runs],
            as_it_is=next((run.started.id for run in runs if scenario and _is_as_run(scenario, run)), None),
        )

    def runs(
        self, *, scenario: str | None = None, component: str | None = None, status: Collection[RunStatus] | None = None
    ) -> list[Run]:
        """As `otter-dev runs list`."""
        return [self._run(run) for run in find_runs(self.root.runs, scenario=scenario, component=component, status=status)]

    def run(self, run_id: str) -> RunDetail:
        """Raises InvalidInput unless exactly one run's id starts with `run_id`."""
        found = find_run(self.root.runs, run_id)
        setup, error, notes = None, None, None
        if found.scenario is not None:
            notes = self._notes_for(found)
            try:
                setup = self._setup(load_recorded(found, root=self.root), notes=notes, recorded=True)
            except InvalidInput as exc:
                error = str(exc)
        others = find_runs(self.root.runs)
        return RunDetail(
            run=self._run(found),
            setup=setup,
            has_notes=notes is not None,
            setup_error=error,
            original=next((self._run(run) for run in others if run.started.id == found.started.rerun_of), None),
            reruns=[self._run(run) for run in others if run.started.rerun_of == found.started.id],
        )

    def _load(self, path: Path, *, alone: bool) -> tuple[Scenario | None, str | None]:
        """The scenario in the file, or why there is none. Not `alone`: another file has its name."""
        if not alone:
            return None, "another file here has the same name with a different suffix; keep only one"
        try:
            return load_scenario(str(path), replace={}, root=self.root, cwd=self.folder), None
        except InvalidInput as exc:
            return None, str(exc)

    def clean_up(self, *, older_than: timedelta, keep: int) -> CleanUp:
        now = datetime.now(UTC)
        runs = find_runs(self.root.runs)

        def choice(selected: list[StoredRun]) -> Choice:
            removable, running = split_running(selected, now=now)
            return Choice(
                paths=[self._path(run.path) for run in removable],
                kept=[Kept(path=self._path(run.path), reason="may still be running") for run in running],
            )

        found = cleaning.look(self.root, now=now)
        root = self.root
        folders = [
            Folder(path=self._path(folder), paths=[self._path(path) for path in found.removable if path.is_relative_to(folder)])
            for folder in (root.scenarios, root.components, root.actions, root.runs, root.scratch)
        ]
        return CleanUp(
            runs=[self._run(run) for run in runs],
            older=choice(select_runs(runs, now=now, older_than=older_than, keep=None)),
            beyond=choice(select_runs(runs, now=now, older_than=None, keep=keep)),
            failed=choice([run for run in runs if run.status == "error"]),
            every=choice(runs),
            everything=Everything(folders=[folder for folder in folders if folder.paths], kept=self._kept(found)),
        )

    def delete(self, paths: Collection[str]) -> Deleted:
        """Delete those of `paths` that `otter-dev clean` would. They are only compared with what is
        there now, never opened, so one can't lead anywhere else."""
        found = cleaning.look(self.root, now=datetime.now(UTC))
        wanted = set(paths)
        chosen = [path for path in found.removable if self._path(path) in wanted]
        cleaning.remove(chosen, root=self.root)
        return Deleted(count=len(chosen), kept=[each for each in self._kept(found) if each.path in wanted])

    def _kept(self, found: cleaning.Contents) -> list[Kept]:
        return [Kept(path=self._path(path), reason=reason) for path, reason in found.kept]

    def _notes_for(self, run: StoredRun) -> _Notes | None:
        """The notes of the scenario that `run` ran, if its file is still as it was then."""
        paths = [path for name, path in find_scenarios(self.root) if name == run.started.scenario]
        if len(paths) != 1:
            return None
        scenario, _ = self._load(paths[0], alone=True)
        return _notes(scenario, paths[0]) if scenario and _is_as_run(scenario, run) else None

    def _files(self, path: Path) -> list[File]:
        """The file at `path`, and every component and action file that it or one of those names."""
        found: dict[Path, File] = {}

        def add(path: Path) -> None:
            if path in found:
                return
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return
            found[path] = File(path=self._path(path), text=text, links=[])  # its place, before those it names
            named = list(self._named(path))
            links = [Link(kind=kind, name=name, path=self._path(target)) for kind, name, target in named]
            found[path] = File(path=self._path(path), text=text, links=links)
            for _, _, target in named:
                add(target)

        add(path)
        return list(found.values())

    def _named(self, path: Path) -> Iterator[tuple[Literal["component", "action"], str, Path]]:
        """The component and action files that the one at `path` names, as far as they are there."""
        try:
            data = read_file(path)
        except InvalidInput:
            return
        entries = data.get("actions")
        names: list[tuple[Literal["component", "action"], object]] = [("component", ref.target) for ref in _refs(data)]
        if isinstance(entries, list):
            names += [("action", entry["action"]) for entry in entries if isinstance(entry, dict) and "action" in entry]
        for kind, name in dict.fromkeys((kind, name) for kind, name in names if isinstance(name, str)):
            folder = self.root.components if kind == "component" else self.root.actions
            try:
                target = locate(name, folder=folder, relative_to=path.parent, what=kind)
            except InvalidInput:
                continue
            if target.is_file():
                yield kind, name, target

    def _run(self, run: StoredRun) -> Run:
        started, ended = run.started, run.ended
        return Run(
            id=started.id,
            path=self._path(run.path),
            started_at=started.started_at,
            ended_at=ended.ended_at if ended else None,
            status=ended.status if ended else "running",
            may_be_running=run.may_be_running(datetime.now(UTC)),
            can_stop=ended is None and self.can_stop(started.id),
            error=ended.error if ended else None,
            scenario=started.scenario,
            set=started.set,
            rerun_of=started.rerun_of,
            actions=len(run.scenario.actions) if run.scenario else None,
            lines=run.lines,
        )

    def _setup(self, scenario: Scenario, *, notes: _Notes | None, recorded: bool = False) -> Setup:
        """`recorded`: it is from a run file, so nothing in it is in other files."""
        nodes = scenario.components
        return Setup(
            about=notes.about if notes else None,
            components=[
                SetupComponent(
                    id=id,
                    factory=node.factory,
                    config=self._shown(node.config, node.file),
                    file=None if recorded else self._path(node.file),
                    uses=_uses(node),
                    note=notes.components.get(id) if notes else None,
                )
                for id, node in nodes.items()
            ],
            actions=[
                SetupAction(
                    target=action.target,
                    call=action.call,
                    args=self._shown(action.args, None),
                    file=action.file,
                    uses=_uses(action.args),
                    note=notes.actions[index] if notes else None,
                )
                for index, action in enumerate(scenario.actions)
            ],
            variables=_variables([*nodes.values(), *(action.args for action in scenario.actions)]),
        )

    def _shown(self, value: object, file: Path | None) -> JsonValue:
        """Loaded data as it is written: as a run file has it, but with `!env` by name, and with the
        file of each component in it that isn't in `file`."""
        if isinstance(value, ComponentNode):
            inner: dict[str, JsonValue] = {"factory": value.factory, "config": self._shown(value.config, value.file)}
            if file is not None and value.file != file:
                inner["file"] = self._path(value.file)
                if about := read_notes(value.file).about:
                    inner["note"] = about
            return {"!component": inner}
        if isinstance(value, EnvValue):
            return {"!env": value.name}
        if isinstance(value, dict):
            return {str(key): self._shown(item, file) for key, item in value.items()}
        if isinstance(value, list):
            return [self._shown(item, file) for item in value]
        return plain(value)

    def _path(self, path: Path) -> str:
        return str(path.relative_to(self.folder) if path.is_relative_to(self.folder) else path)


def _notes(scenario: Scenario, path: Path) -> _Notes:
    """The notes on `scenario`, which is in the file at `path`."""
    own = read_notes(path)

    def both(note: str | None, file: Path) -> str | None:
        return "\n".join(each for each in (note, read_notes(file).about if file != path else None) if each) or None

    return _Notes(
        about=own.about,
        components={id: both(own.components.get(id), node.file) for id, node in scenario.components.items()},
        actions=[both(own.actions.get(index), action.path) for index, action in enumerate(scenario.actions)],
    )


def _is_as_run(scenario: Scenario, run: StoredRun) -> bool:
    """Whether `run` ran `scenario` as it is now. An environment variable may have had another value:
    that isn't part of how the scenario is written."""
    record = run.scenario
    return (
        record is not None
        and list(scenario.components) == list(record.components)
        and all(_matches(node, record.components[id]) for id, node in scenario.components.items())
        and len(scenario.actions) == len(record.actions)
        and all(
            (action.target, action.call) == (recorded.target, recorded.call) and _matches(action.args, recorded.args)
            for action, recorded in zip(scenario.actions, record.actions, strict=True)
        )
    )


def _matches(value: object, recorded: object) -> bool:
    """Whether loaded data is what a run file has as `recorded`."""
    if isinstance(value, EnvValue):
        return isinstance(recorded, str)
    if isinstance(value, ComponentNode):
        return _matches({"!component": {"factory": value.factory, "config": value.config}}, recorded)
    if isinstance(value, dict):
        return (
            isinstance(recorded, dict)
            and [str(key) for key in value] == list(recorded)
            and all(_matches(item, recorded[str(key)]) for key, item in value.items())
        )
    if isinstance(value, list):
        return isinstance(recorded, list) and len(value) == len(recorded) and all(map(_matches, value, recorded))
    return plain(value) == recorded


def _refs(value: object) -> Iterator[Ref]:
    """Every `!ref` in data as read from a file."""
    if isinstance(value, Ref):
        yield value
    elif isinstance(value, Inline):
        yield from _refs(value.value)
    elif isinstance(value, dict | list):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _refs(item)


def _uses(value: object) -> list[str]:
    return list(dict.fromkeys(use.name for use in ids_in(value)))


def _variables(values: Iterable[object]) -> list[Variable]:
    found: dict[tuple[str, bool], Variable] = {}
    for value in values:
        for each in variables_in(value):
            secret = not isinstance(each, EnvValue)
            found[each.name, secret] = Variable(
                name=each.name, secret=secret, is_set=each.value is not None, value=None if secret else each.value
            )
    return list(found.values())
