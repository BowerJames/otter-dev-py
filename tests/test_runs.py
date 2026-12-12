"""otter-dev runs list and runs clean."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from support import Otter, run_files


def fake_run(runs: Path, *, age: timedelta, status: str | None, component: str = "pkg:thing") -> Path:
    """A run file that started `age` ago; without an end line when `status` is None."""
    runs.mkdir(parents=True, exist_ok=True)
    run_id = str(uuid.uuid4())
    started = datetime.now(UTC) - age
    lines = [
        {"kind": "run", "id": run_id, "started_at": started.isoformat()},
        {"kind": "component", "component": component, "config": {}},
    ]
    if status is not None:
        lines.append({"kind": "end", "status": status, "error": None, "ended_at": started.isoformat()})
    path = runs / f"{run_id}.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    return path


@pytest.fixture
def runs(project: Path) -> Path:
    return project / "local" / "runs"


def test_list_newest_first_with_filters(project: Path, otter: Otter, runs: Path) -> None:
    old = fake_run(runs, age=timedelta(days=3), status="ok", component="pkg:old")
    new = fake_run(runs, age=timedelta(minutes=1), status="error", component="pkg:new")
    live = fake_run(runs, age=timedelta(minutes=2), status=None)
    result = otter("runs", "list")
    assert result.code == 0
    listed = result.out.splitlines()
    assert [line.split()[-1] for line in listed] == [f"local/runs/{p.name}" for p in (new, live, old)]
    assert "running" in listed[1] and result.err.strip() == "3 runs"
    assert len(otter("runs", "list", "--status", "ok").out.splitlines()) == 1
    assert otter("runs", "list", "--component", "new").out.count("pkg:new") == 1
    assert otter("runs", "list", "--last", "1").err.strip() == "1 of 3 runs"


def test_only_verifiable_run_files_are_seen_or_removed(project: Path, otter: Otter, runs: Path) -> None:
    fake_run(runs, age=timedelta(days=3), status="ok")
    notes = runs / "notes.txt"
    notes.write_text("keep me")
    impostor = runs / f"{uuid.uuid4()}.jsonl"
    impostor.write_text('{"kind": "run", "id": "someone-else", "started_at": "2020-01-01T00:00:00Z"}\n')
    assert otter("runs", "clean", "--all", "-y").code == 0
    assert notes.exists() and impostor.exists()
    assert run_files(project) == [impostor]


def test_clean_needs_a_selection_and_confirmation(project: Path, otter: Otter, runs: Path) -> None:
    path = fake_run(runs, age=timedelta(days=3), status="ok")
    result = otter("runs", "clean")
    assert result.code == 2 and "choose what to remove" in result.err
    result = otter("runs", "clean", "--all")  # stdin is not a terminal under pytest
    assert result.code == 2 and "pass -y" in result.err
    assert path.exists()
    result = otter("runs", "clean", "--all", "--dry-run")
    assert result.code == 0 and f"would remove: local/runs/{path.name}" in result.out and path.exists()
    result = otter("runs", "clean", "--all", "-y")
    assert result.code == 0 and not path.exists()


def test_clean_selections(project: Path, otter: Otter, runs: Path) -> None:
    week = fake_run(runs, age=timedelta(days=8), status="ok")
    day = fake_run(runs, age=timedelta(days=1), status="error")
    hour = fake_run(runs, age=timedelta(hours=2), status="ok")
    assert otter("runs", "clean", "--older-than", "7d", "-y").code == 0
    assert not week.exists() and day.exists() and hour.exists()
    assert otter("runs", "clean", "--status", "error", "-y").code == 0
    assert not day.exists() and hour.exists()
    fake_run(runs, age=timedelta(hours=3), status="ok")
    assert otter("runs", "clean", "--keep", "1", "-y").code == 0
    assert run_files(project) == [hour]


def test_runs_that_may_still_be_running_are_kept(project: Path, otter: Otter, runs: Path) -> None:
    live = fake_run(runs, age=timedelta(minutes=5), status=None)
    stale = fake_run(runs, age=timedelta(hours=5), status=None)
    result = otter("runs", "clean", "--all", "-y")
    assert result.code == 0 and "kept (may still be running)" in result.err
    assert live.exists() and not stale.exists()


def test_invalid_ages(project: Path, otter: Otter) -> None:
    result = otter("runs", "clean", "--older-than", "soon")
    assert result.code == 2 and "invalid age" in result.err


def test_real_runs_are_listed(project: Path, otter: Otter) -> None:
    assert otter("run", "counter", "-a", "fail").code == 1
    listed = otter("runs", "list", "--status", "error").out
    assert "sample_things:Counter" in listed and "1 actions" in listed
