"""Where otter-dev keeps its files, and whether it records runs.

Each setting comes from, first match wins:

1. An environment variable: OTTER_DEV_ROOT, OTTER_DEV_RECORD.
2. The `[tool.otter-dev]` table of the nearest pyproject.toml, from the working directory
   upwards, that has one (files without the table are skipped). `root` is relative to that file.

The root is required: without one, every command stops with an error. Recording is off unless a
setting turns it on. The project root (put first on Python's import path, so factories can be
imported) is the folder holding the `[tool.otter-dev]` table, else the working directory.
"""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from otter_dev.errors import InvalidInput

__all__ = [
    "ACTIONS_DIR",
    "COMPONENTS_DIR",
    "RECORD_ENV_VAR",
    "ROOT_ENV_VAR",
    "RUNS_DIR",
    "SCENARIOS_DIR",
    "SCRATCH_DIR",
    "TABLE",
    "Root",
    "display_path",
    "find_table",
    "project_root",
    "recording",
    "resolve_root",
]

ROOT_ENV_VAR = "OTTER_DEV_ROOT"
RECORD_ENV_VAR = "OTTER_DEV_RECORD"
TABLE = "otter-dev"

COMPONENTS_DIR = "components"
ACTIONS_DIR = "actions"
SCENARIOS_DIR = "scenarios"
SCRATCH_DIR = "scratch"
RUNS_DIR = "runs"

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})


@dataclass(frozen=True)
class Root:
    path: Path
    source: str
    """Where the setting came from: the environment variable's name, or the pyproject.toml."""

    @property
    def components(self) -> Path:
        return self.path / COMPONENTS_DIR

    @property
    def actions(self) -> Path:
        return self.path / ACTIONS_DIR

    @property
    def scenarios(self) -> Path:
        return self.path / SCENARIOS_DIR

    @property
    def scratch(self) -> Path:
        return self.path / SCRATCH_DIR

    @property
    def runs(self) -> Path:
        return self.path / RUNS_DIR


def find_table(start: Path) -> tuple[dict[str, object], Path] | None:
    """The `[tool.otter-dev]` table of the nearest pyproject.toml at or above `start` that has
    one, and that file's path."""
    for directory in (start, *start.parents):
        pyproject = directory / "pyproject.toml"
        if not pyproject.is_file():
            continue
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise InvalidInput(f"{pyproject}: invalid TOML: {exc}") from exc
        tool = data.get("tool")
        table = tool.get(TABLE) if isinstance(tool, dict) else None
        if isinstance(table, dict):
            return table, pyproject
    return None


def resolve_root(cwd: Path, environ: Mapping[str, str]) -> Root:
    """The root directory, from OTTER_DEV_ROOT or `[tool.otter-dev] root`. It is not created."""
    if value := environ.get(ROOT_ENV_VAR, "").strip():
        return Root(path=(cwd / Path(value).expanduser()).resolve(), source=ROOT_ENV_VAR)
    found = find_table(cwd)
    if found is not None:
        table, pyproject = found
        root = table.get("root")
        if root is not None:
            if not isinstance(root, str) or not root.strip():
                raise InvalidInput(f"{pyproject}: [tool.{TABLE}] root must be a non-empty string")
            return Root(path=(pyproject.parent / Path(root).expanduser()).resolve(), source=str(pyproject))
    raise InvalidInput(f'no root configured: set {ROOT_ENV_VAR}, or [tool.{TABLE}] root = "<folder>" in pyproject.toml')


def recording(cwd: Path, environ: Mapping[str, str]) -> bool:
    """Whether runs are recorded, from OTTER_DEV_RECORD or `[tool.otter-dev] record`; off otherwise."""
    if value := environ.get(RECORD_ENV_VAR, "").strip():
        flag = value.lower()
        if flag in _TRUE:
            return True
        if flag in _FALSE:
            return False
        raise InvalidInput(f"{RECORD_ENV_VAR} must be one of 1/true/yes/on or 0/false/no/off")
    found = find_table(cwd)
    if found is None:
        return False
    table, pyproject = found
    record = table.get("record", False)
    if not isinstance(record, bool):
        raise InvalidInput(f"{pyproject}: [tool.{TABLE}] record must be true or false")
    return record


def project_root(cwd: Path) -> Path:
    """The folder holding the `[tool.otter-dev]` table, else `cwd`."""
    found = find_table(cwd)
    return found[1].parent if found is not None else cwd


def display_path(path: Path) -> Path:
    """`path` relative to the working directory when it is inside it."""
    try:
        return path.relative_to(Path.cwd())
    except ValueError:
        return path
