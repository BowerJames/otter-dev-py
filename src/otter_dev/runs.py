"""Run files: writing one, and finding, listing and removing them in `<root>/runs/`.

Only files that are verifiably runs are ever touched: `<uuid>.jsonl` whose first line is a valid
`run` line with that same id. Symlinks are never followed; anything else in runs/ is left alone.
"""

import json
import re
import uuid
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import IO

from pydantic import BaseModel, ValidationError

from otter_dev.errors import InvalidInput
from otter_dev.records import ActionRecord, ComponentRecord, RunEnded, RunStarted

__all__ = [
    "STILL_RUNNING_FOR",
    "RunFile",
    "StoredRun",
    "find_runs",
    "parse_age",
    "remove_runs",
    "select_runs",
]

_RUN_FILE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.jsonl$")
STILL_RUNNING_FOR = timedelta(hours=1)
"""A run without an `end` line younger than this may belong to a live process: never removed."""

_AGE_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


class RunFile:
    """One run's lines. Each line goes to the file (when recording; flushed, so a crash keeps
    everything so far) and to `echo`."""

    def __init__(self, folder: Path | None, echo: Callable[[BaseModel], None]) -> None:
        self.id = str(uuid.uuid4())
        self.path: Path | None = None
        self._file: IO[str] | None = None
        if folder is not None:
            folder.mkdir(parents=True, exist_ok=True)
            self.path = folder / f"{self.id}.jsonl"
            self._file = self.path.open("x", encoding="utf-8")
        self._echo = echo

    def write(self, line: BaseModel) -> None:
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
    ended: RunEnded | None
    component: str | None
    actions: int
    lines: int

    @property
    def status(self) -> str:
        return self.ended.status if self.ended is not None else "running"

    def may_be_running(self, now: datetime) -> bool:
        return self.ended is None and now - self.started.started_at < STILL_RUNNING_FOR


def find_runs(runs: Path, *, status: Collection[str] | None = None, component: str | None = None) -> list[StoredRun]:
    """Every verifiable run in `runs`, newest first; optionally only those with one of `status`,
    or whose component's import path contains `component`."""
    found = [
        run
        for run in _scan(runs)
        if (not status or run.status in status) and (component is None or component in (run.component or ""))
    ]
    return sorted(found, key=lambda run: (run.started.started_at, run.started.id), reverse=True)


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


def _scan(runs: Path) -> Iterator[StoredRun]:
    if runs.is_symlink() or not runs.is_dir():
        return
    for path in runs.iterdir():
        if path.is_symlink() or not path.is_file() or not _RUN_FILE.match(path.name):
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        if not lines:
            continue
        try:
            started = RunStarted.model_validate_json(lines[0])
        except ValidationError:
            continue
        if f"{started.id}.jsonl" != path.name:
            continue
        component = _parse(ComponentRecord, lines[1]) if len(lines) > 1 else None
        yield StoredRun(
            path=path,
            started=started,
            ended=_parse(RunEnded, lines[-1]) if len(lines) > 1 else None,
            component=component.component if component is not None else None,
            actions=sum(1 for line in lines if _parse(ActionRecord, line) is not None),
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
