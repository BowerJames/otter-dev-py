"""The project's scenarios and runs as the page gets them (otter_dev.ui.models). No web code here."""

from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import JsonValue

from otter_dev.components import ComponentNode, EnvValue, ids_in, plain, variables_in
from otter_dev.errors import InvalidInput
from otter_dev.runs import StoredRun, find_run, find_runs
from otter_dev.scenarios import Scenario, find_scenarios, load_recorded, load_scenario
from otter_dev.settings import Root
from otter_dev.ui.models import (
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
class Views:
    root: Root
    folder: Path
    """The project's folder: paths are shown from here."""
    recording: bool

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
        scenario, error = self._load(paths[0], alone=len(paths) == 1)
        return ScenarioDetail(
            name=name,
            path=self._path(paths[0]),
            error=error,
            setup=self._setup(scenario, recorded=False) if scenario else None,
            runs=[self._run(run) for run in find_runs(self.root.runs, scenario=name) if run.started.scenario == name],
        )

    def runs(
        self, *, scenario: str | None = None, component: str | None = None, status: Collection[RunStatus] | None = None
    ) -> list[Run]:
        """As `otter-dev runs list`."""
        return [self._run(run) for run in find_runs(self.root.runs, scenario=scenario, component=component, status=status)]

    def run(self, run_id: str) -> RunDetail:
        """Raises InvalidInput unless exactly one run's id starts with `run_id`."""
        found = find_run(self.root.runs, run_id)
        setup, error = None, None
        if found.scenario is not None:
            try:
                setup = self._setup(load_recorded(found, root=self.root), recorded=True)
            except InvalidInput as exc:
                error = str(exc)
        others = find_runs(self.root.runs)
        return RunDetail(
            run=self._run(found),
            setup=setup,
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

    def _run(self, run: StoredRun) -> Run:
        started, ended = run.started, run.ended
        return Run(
            id=started.id,
            path=self._path(run.path),
            started_at=started.started_at,
            ended_at=ended.ended_at if ended else None,
            status=ended.status if ended else "running",
            may_be_running=run.may_be_running(datetime.now(UTC)),
            error=ended.error if ended else None,
            scenario=started.scenario,
            set=started.set,
            rerun_of=started.rerun_of,
            actions=len(run.scenario.actions) if run.scenario else None,
            lines=run.lines,
        )

    def _setup(self, scenario: Scenario, *, recorded: bool) -> Setup:
        """`recorded`: it is from a run file, so nothing in it is in other files."""
        nodes = scenario.components
        return Setup(
            components=[
                SetupComponent(
                    id=id,
                    factory=node.factory,
                    config=self._shown(node.config, node.file),
                    file=None if recorded else self._path(node.file),
                    uses=_uses(node),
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
                )
                for action in scenario.actions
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
