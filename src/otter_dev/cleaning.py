"""Clearing the root: every component, action, scenario, run and scratch file, once development has
settled.

Removing is permanent (the root is usually kept out of git), and a root can be pointed at a folder
whose components/ or actions/ belong to something else. So only files that are verifiably
otter-dev's are removed: configs that read as what their folder holds, and runs as otter_dev.runs
knows them. Everything else there is kept, with the reason. Nothing marks a scratch file as
otter-dev's but the folder it is in, so all of scratch/ goes. Symlinks are never followed or removed.
"""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from otter_dev.actions import is_action
from otter_dev.components import is_component
from otter_dev.errors import InvalidInput
from otter_dev.files import read_file
from otter_dev.runs import find_runs
from otter_dev.scenarios import is_scenario
from otter_dev.settings import Root

__all__ = ["Contents", "look", "remove"]


@dataclass(frozen=True)
class Contents:
    """What is in a root's folders."""

    removable: list[Path]
    kept: list[tuple[Path, str]]
    """Files that aren't to be removed, each with why."""


def look(root: Root, *, now: datetime) -> Contents:
    """Sort every file in the root's folders into those to remove and those to keep."""
    removable: list[Path] = []
    kept: list[tuple[Path, str]] = []
    configs: list[tuple[Path, str, Callable[[dict[str, object]], bool]]] = [
        (root.components, "a component", is_component),
        (root.actions, "an action", is_action),
        (root.scenarios, "a scenario", is_scenario),
    ]
    for folder, kind, matches in configs:
        for path in _files(folder):
            if path.is_symlink():
                kept.append((path, "a symlink"))
            elif _reads_as(path, matches):
                removable.append(path)
            else:
                kept.append((path, f"not {kind} file"))
    runs = {run.path: run for run in find_runs(root.runs)}
    for path in _files(root.runs):
        if path.is_symlink():
            kept.append((path, "a symlink"))
        elif path not in runs:
            kept.append((path, "not a run file"))
        elif runs[path].may_be_running(now):
            kept.append((path, "may still be running"))
        else:
            removable.append(path)
    for path in _files(root.scratch):
        if path.is_symlink():
            kept.append((path, "a symlink"))
        else:
            removable.append(path)
    return Contents(removable=removable, kept=kept)


def remove(paths: Iterable[Path], *, root: Root) -> None:
    """Remove `paths`, then the subfolders that leaves empty. The root's own folders stay."""
    own = {root.components, root.actions, root.scenarios, root.runs, root.scratch}
    for path in paths:
        if path.is_symlink():
            continue
        path.unlink(missing_ok=True)
        for folder in path.parents:
            if folder in own:
                break
            try:
                folder.rmdir()
            except OSError:  # not empty
                break


def _files(folder: Path) -> Iterator[Path]:
    """Every file below `folder`, and every symlink (including to a folder), in order."""
    if folder.is_symlink():
        yield folder
        return
    for directory, _, names in sorted(folder.walk(follow_symlinks=False)):
        yield from (directory / name for name in sorted(names))


def _reads_as(path: Path, matches: Callable[[dict[str, object]], bool]) -> bool:
    try:
        return matches(read_file(path))
    except InvalidInput:
        return False
