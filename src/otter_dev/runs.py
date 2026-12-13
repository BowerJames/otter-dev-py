"""Run files: writing one, and finding, reading and removing them in `<root>/runs/`.

    greet-twice_20261213180512123_3f2a9c1e.jsonl

A run file's name is for people: the scenario's name, when the run started (UTC, to the millisecond,
so that names sort by time) and the start of the run's id. The whole id is in the file.

Only files that are verifiably runs are ever touched: named like this, or `<uuid>.jsonl` as they
were before runs were scenarios, with a valid `run` line first whose id is the one in the name.
Symlinks are never followed; anything else in runs/ is left alone.
"""

import json
import re
import threading
import uuid
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO

from pydantic import BaseModel, JsonValue, ValidationError

from otter_dev.errors import InvalidInput
from otter_dev.records import RunEnded, RunStarted, ScenarioRecord
from otter_dev.settings import display_path

__all__ = [
    "STILL_RUNNING_FOR",
    "RunFile",
    "StoredRun",
    "file_name",
    "find_run",
    "find_runs",
    "parse_age",
    "read_scenario",
    "remove_runs",
    "select_runs",
    "split_running",
]

_RUN_FILE = re.compile(
    r"(?:.+_\d{17}_(?P<short>[0-9a-f]{8})|(?P<whole>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}))\.jsonl"
)
_LONGEST_NAME = 100
STILL_RUNNING_FOR = timedelta(hours=1)
"""A run without an `end` line younger than this may belong to a live process: never removed."""

_AGE_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def file_name(started: RunStarted) -> str:
    """The name of a run's file. References have `:`, which some systems don't allow in a name."""
    name = re.sub(r"[^A-Za-z0-9_.-]", "-", (started.scenario or "run").replace(":", ".")).lstrip(".")[:_LONGEST_NAME]
    at = started.started_at.astimezone(UTC)
    return f"{name or 'run'}_{at:%Y%m%d%H%M%S}{at.microsecond // 1000:03d}_{started.id[:8]}.jsonl"


class RunFile:
    """One run's lines, starting with the `run` line, which it writes. Each line goes to the file
    (when recording; flushed, so a crash keeps everything so far) and to `echo`. Lines may come from
    any thread, since a project can log from any."""

    def __init__(
        self,
        folder: Path | None,
        echo: Callable[[BaseModel], None],
        *,
        scenario: str,
        replaced: dict[str, str],
        rerun_of: str | None,
    ) -> None:
        self.path: Path | None = None
        self._file: IO[str] | None = None
        self._echo = echo
        self._lock = threading.RLock()
        while True:
            started = RunStarted(
                id=str(uuid.uuid4()), started_at=datetime.now(UTC), scenario=scenario, set=replaced, rerun_of=rerun_of
            )
            if folder is None:
                break
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / file_name(started)
            try:
                self._file = path.open("x", encoding="utf-8")
            except FileExistsError:  # the same name, millisecond and start of an id: try another id
                continue
            self.path = path
            break
        self.write(started)

    def write(self, line: BaseModel) -> None:
        with self._lock:
            if self._file is not None:
                self._file.write(line.model_dump_json() + "\n")
                self._file.flush()
            self._echo(line)

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None


@dataclass(frozen=True)
class StoredRun:
    path: Path
    started: RunStarted
    scenario: ScenarioRecord | None
    """None if the run died before it was written, or is from before runs were scenarios."""
    ended: RunEnded | None
    lines: int

    @property
    def factories(self) -> list[str]:
        """The import path of every component in the scenario."""
        return list(_factories(self.scenario.model_dump())) if self.scenario is not None else []

    @property
    def status(self) -> str:
        return self.ended.status if self.ended is not None else "running"

    def may_be_running(self, now: datetime) -> bool:
        return self.ended is None and now - self.started.started_at < STILL_RUNNING_FOR


def find_runs(
    runs: Path,
    *,
    status: Collection[str] | None = None,
    scenario: str | None = None,
    component: str | None = None,
) -> list[StoredRun]:
    """Every verifiable run in `runs`, newest first; optionally only those with one of `status`,
    whose scenario's name contains `scenario`, or with a component whose import path contains
    `component`."""
    found = [
        run
        for run in _scan(runs)
        if (not status or run.status in status)
        and (scenario is None or scenario in (run.started.scenario or ""))
        and (component is None or any(component in factory for factory in run.factories))
    ]
    return sorted(found, key=lambda run: (run.started.started_at, run.started.id), reverse=True)


def find_run(runs: Path, run_id: str) -> StoredRun:
    """The one run in `runs` whose id is, or starts with, `run_id`."""
    wanted = run_id.strip().lower()
    found = sorted(_scan(runs, prefix=wanted), key=lambda run: run.started.id) if wanted else []
    if not found:
        raise InvalidInput(f"no run {run_id!r} in {display_path(runs)}; `otter-dev runs list` shows them")
    if len(found) > 1:
        ids = ", ".join(run.started.id for run in found[:5]) + (", ..." if len(found) > 5 else "")
        raise InvalidInput(f"{run_id!r} is the start of {len(found)} runs' ids: {ids}; give more of it")
    return found[0]


def read_scenario(run: StoredRun) -> ScenarioRecord:
    """The scenario that `run` ran."""
    if run.scenario is not None:
        return run.scenario
    if run.started.scenario is None:
        raise InvalidInput(f"{display_path(run.path)}: this run is from before runs were scenarios, so it can't be rerun")
    raise InvalidInput(f"{display_path(run.path)}: the run died before its scenario was recorded, so it can't be rerun")


def select_runs(runs: list[StoredRun], *, now: datetime, older_than: timedelta | None, keep: int | None) -> list[StoredRun]:
    """Of `runs` (newest first): those beyond the newest `keep`, and older than `older_than`."""
    selected = []
    for rank, run in enumerate(runs):
        if keep is not None and rank < keep:
            continue
        if older_than is not None and now - run.started.started_at <= older_than:
            continue
        selected.append(run)
    return selected


def split_running(selected: list[StoredRun], *, now: datetime) -> tuple[list[StoredRun], list[StoredRun]]:
    """`selected` as those that may be removed, and those kept because they may still be going."""
    running = [run for run in selected if run.may_be_running(now)]
    return [run for run in selected if not run.may_be_running(now)], running


def remove_runs(selected: list[StoredRun]) -> None:
    for run in selected:
        if run.path.is_file() and not run.path.is_symlink():
            run.path.unlink()


def parse_age(text: str) -> timedelta:
    """`30m`, `12h`, `7d`, `2w` (or `s`) as a timedelta."""
    match = re.fullmatch(r"\s*(\d+)\s*([smhdw])\s*", text.lower())
    if match is None:
        raise InvalidInput(f"invalid age {text!r}: use a number and a unit, e.g. 30m, 12h, 7d or 2w")
    return timedelta(**{_AGE_UNITS[match.group(2)]: int(match.group(1))})


def _lines(path: Path) -> list[str]:
    """The lines of a run file. Not `splitlines`, which also splits at characters that JSON leaves
    as they are inside a string, such as U+2028. The last one may be half written, even to the middle
    of a character."""
    return path.read_text(encoding="utf-8", errors="replace").removesuffix("\n").split("\n")


def _factories(value: JsonValue) -> Iterator[str]:
    """The factory of every `!component` in a recorded scenario."""
    if isinstance(value, dict):
        inner = value.get("!component")
        if len(value) == 1 and isinstance(inner, dict):
            yield str(inner.get("factory"))
            value = inner
        for item in value.values():
            yield from _factories(item)
    elif isinstance(value, list):
        for item in value:
            yield from _factories(item)


def _scan(runs: Path, *, prefix: str = "") -> Iterator[StoredRun]:
    """Every verifiable run in `runs` whose id starts with `prefix`."""
    if runs.is_symlink() or not runs.is_dir():
        return
    for path in runs.iterdir():
        named = _RUN_FILE.fullmatch(path.name)
        if named is None or path.is_symlink() or not path.is_file():
            continue
        id = named["short"] or named["whole"]
        if not id.startswith(prefix[: len(id)]):
            continue
        try:
            lines = _lines(path)
        except FileNotFoundError:  # removed since the folder was listed
            continue
        try:
            started = RunStarted.model_validate_json(lines[0])
        except ValidationError:
            continue
        if not started.id.startswith(id) or not started.id.startswith(prefix):
            continue
        yield StoredRun(
            path=path,
            started=started,
            scenario=_parse(ScenarioRecord, lines[1]) if len(lines) > 1 else None,
            ended=_parse(RunEnded, lines[-1]) if len(lines) > 1 else None,
            lines=len(lines),
        )


def _parse[LineT: BaseModel](model: type[LineT], line: str) -> LineT | None:
    """`line` as `model`, if it is a valid line of that kind."""
    try:
        data = json.loads(line)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("kind") != model.model_fields["kind"].default:
        return None
    try:
        return model.model_validate(data)
    except ValidationError:
        return None
