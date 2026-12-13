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
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]


def run_id(path: Path) -> str:
    found = lines(path)[0]["id"]
    assert isinstance(found, str)
    return found


def only_run(project: Path) -> list[dict[str, Any]]:
    files = run_files(project)
    assert len(files) == 1, files
    return lines(files[0])


def write(project: Path, name: str, text: str) -> Path:
    """Write a file below the sample's root."""
    path = project / "local" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def scenario(project: Path, component: str, *actions: str) -> str:
    """Write a scenario with one component, `it`, and these actions on it; returns its name.
    `component` names a file or starts with a tag. An action names a file or is written in braces."""
    entries = [each if each.startswith("{") else f"{{target: it, action: '{each}'}}" for each in actions]
    listed = "".join(f"  - {each}\n" for each in entries)
    made = component if component.startswith("!") else f"!ref {component}"
    write(project, "scenarios/made.yaml", f"components:\n  it: {made}\nactions:\n{listed}")
    return "made"
