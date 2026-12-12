"""Helpers shared by the tests."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROJECTS = Path(__file__).parent / "projects"


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    err: str

    @property
    def values(self) -> list[Any]:
        """stdout as JSON values, one per line."""
        return [json.loads(line) for line in self.out.splitlines()]


Otter = Callable[..., Result]


def run_files(project: Path) -> list[Path]:
    return sorted((project / "local" / "runs").glob("*.jsonl"))


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def only_run(project: Path) -> list[dict[str, Any]]:
    files = run_files(project)
    assert len(files) == 1, files
    return lines(files[0])
