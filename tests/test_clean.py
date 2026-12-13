"""otter-dev clean: clearing the root once development has settled."""

import io
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from support import Otter, run_files, scenario

BROKEN = "broken/without-components.yaml"  # the sample scenario that isn't written as one


def files(project: Path) -> set[str]:
    local = project / "local"
    return {str(path.relative_to(local)) for path in local.rglob("*") if not path.is_dir()}


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_clean_removes_everything_and_keeps_the_folders(project: Path, otter: Otter) -> None:
    shutil.rmtree((project / "local" / "scenarios" / BROKEN).parent)
    assert otter("run", scenario(project, "counter", "fail")).code == 1
    before = files(project)
    result = otter("clean", "-y")
    assert result.code == 0, result.err
    assert {line.removeprefix("removed: local/") for line in result.out.splitlines()} == before
    assert result.err.strip() == f"removed {len(before)} files"
    local = project / "local"
    assert {path.name for path in local.rglob("*")} == {"components", "actions", "scenarios", "runs", "scratch"}
    assert (project / "sample_things.py").exists()
    result = otter("clean", "-y")
    assert result.code == 0 and result.err.strip() == "removed 0 files"


def test_dry_run_removes_nothing(project: Path, otter: Otter) -> None:
    before = files(project)
    result = otter("clean", "--dry-run")
    assert result.code == 0 and "would remove: local/components/counter.yaml" in result.out
    assert f"kept (not a scenario file): local/scenarios/{BROKEN}" in result.err
    assert files(project) == before


def test_clean_needs_confirmation(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    before = files(project)
    result = otter("clean")  # stdin is not a terminal under pytest
    assert result.code == 2 and "pass -y to confirm" in result.err and files(project) == before
    monkeypatch.setattr("sys.stdin", Terminal("\n"))
    result = otter("clean")
    assert result.code == 0 and "cancelled; nothing removed" in result.err and files(project) == before
    monkeypatch.setattr("sys.stdin", Terminal("y\n"))
    result = otter("clean")
    assert result.code == 0 and "files? [y/N]" in result.err
    assert files(project) == {f"scenarios/{BROKEN}"}


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("components/README.md", "# Buttons\n"),
        ("components/ui/button.json", '{"factory": "Button", "config": {}}'),  # not an import path
        ("components/ui/package.json", '{"name": "ui", "version": "1.0.0"}'),
        ("components/extra.yaml", "factory: a:b\nowner: someone\n"),
        ("components/misplaced.yaml", "call: add\n"),
        ("components/half-written.yaml", "factory: a:b\nconfig: {a: [1\n"),
        ("components/empty.yaml", ""),
        ("actions/deploy/action.yml", "name: deploy\nruns: {using: composite}\n"),
        ("components/old.yaml", "component: a:b\n"),  # from before runs were scenarios
        ("scenarios/list.yaml", "- total\n"),
        ("scenarios/openapi.yaml", "components: {}\n"),
        ("scenarios/compose.yaml", "components: {web: {image: nginx}}\n"),
        ("runs/notes.txt", "keep me\n"),
        ("runs/0b3c1a52-5f0e-4d43-9d7e-0f8f0c5c1c11.jsonl", '{"kind": "other"}\n'),
        ("runs/greet_20261213180512123_0b3c1a52.jsonl", '{"kind": "other"}\n'),
    ],
)
def test_files_that_are_not_otter_devs_are_kept(project: Path, otter: Otter, path: str, text: str) -> None:
    kept = project / "local" / path
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(text)
    result = otter("clean", "-y")
    assert result.code == 0 and kept.read_text() == text
    assert any(line.startswith("kept (not a") and line.endswith(f": local/{path}") for line in result.err.splitlines())
    assert files(project) == {path, f"scenarios/{BROKEN}"}


def test_configs_that_would_not_load_are_still_removed(project: Path, otter: Otter) -> None:
    """Tags aren't followed and nothing is imported: an unset variable or a module that has gone
    doesn't keep a file."""
    component = project / "local" / "components" / "gone.yaml"
    component.write_text("factory: gone.module:Thing\nconfig: {a: !secret NOT_SET, b: !ref nowhere}\n")
    assert otter("clean", "-y").code == 0
    assert not component.exists()


def test_symlinks_are_neither_followed_nor_removed(project: Path, otter: Otter, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "c.yaml").write_text("factory: a:b\n")
    components = project / "local" / "components"
    (components / "file.yaml").symlink_to(outside / "c.yaml")
    (components / "folder").symlink_to(outside)
    result = otter("clean", "-y")
    assert result.code == 0 and result.err.count("kept (a symlink)") == 2
    assert (outside / "c.yaml").exists() and (components / "file.yaml").is_symlink() and (components / "folder").is_symlink()


def test_a_whole_folder_that_is_a_symlink_is_left_alone(project: Path, otter: Otter, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    (project / "local" / "components").rename(outside)
    (project / "local" / "components").symlink_to(outside)
    result = otter("clean", "-y")
    assert result.code == 0 and "kept (a symlink): local/components" in result.err
    assert (outside / "counter.yaml").exists()


def test_a_run_that_may_still_be_going_is_kept(project: Path, otter: Otter) -> None:
    assert otter("run", scenario(project, "counter")).code == 0
    (path,) = run_files(project)
    started = json.loads(path.read_text().splitlines()[0]) | {"started_at": datetime.now(UTC).isoformat()}
    path.write_text(json.dumps(started) + "\n")
    result = otter("clean", "-y")
    assert result.code == 0 and f"kept (may still be running): local/runs/{path.name}" in result.err
    assert path.exists()


def test_a_root_that_does_not_exist_yet(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTTER_DEV_ROOT", "nowhere")
    result = otter("clean")
    assert result.code == 0 and result.err.strip() == "removed 0 files"
    assert not (project / "nowhere").exists()
