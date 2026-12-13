"""otter-dev runs list and runs clean."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from otter_dev.records import RunStarted
from otter_dev.runs import file_name
from support import Otter, only_run, run_files, scenario, write


def fake_run(
    runs: Path, *, age: timedelta, status: str | None, factory: str = "pkg:thing", name: str = "greet", old: bool = False
) -> Path:
    """A run file that started `age` ago; without an end line when `status` is None. `old` is as
    they were before runs were scenarios."""
    runs.mkdir(parents=True, exist_ok=True)
    id = str(uuid.uuid4())
    started = RunStarted(id=id, started_at=datetime.now(UTC) - age, scenario=None if old else name)
    made = {"factory": factory, "config": {}}
    second: dict[str, object] = {"kind": "scenario", "components": {"it": {"!component": made}}, "actions": []}
    if old:
        second = {"kind": "component", "component": factory, "config": {}}
    at = started.started_at.isoformat()
    recorded: list[dict[str, object]] = [started.model_dump(mode="json"), second]
    if status is not None:
        recorded.append({"kind": "end", "status": status, "error": None, "ended_at": at})
    path = runs / (f"{id}.jsonl" if old else file_name(started))
    path.write_text("".join(json.dumps(line) + "\n" for line in recorded))
    return path


@pytest.fixture
def runs(project: Path) -> Path:
    return project / "local" / "runs"


def test_list_newest_first_with_filters(project: Path, otter: Otter, runs: Path) -> None:
    old = fake_run(runs, age=timedelta(days=3), status="ok", factory="pkg:old", name="agents:stop")
    new = fake_run(runs, age=timedelta(minutes=1), status="error", factory="pkg:new")
    live = fake_run(runs, age=timedelta(minutes=2), status=None)
    result = otter("runs", "list")
    assert result.code == 0
    listed = result.out.splitlines()
    assert [line.split()[-1] for line in listed] == [f"local/runs/{p.name}" for p in (new, live, old)]
    assert "running" in listed[1] and result.err.strip() == "3 runs"
    assert len(otter("runs", "list", "--status", "ok").out.splitlines()) == 1
    assert otter("runs", "list", "--component", "new").out.splitlines() == [listed[0]]
    assert otter("runs", "list", "--scenario", "agents:").out.splitlines() == [listed[2]]
    assert otter("runs", "list", "--last", "1").err.strip() == "1 of 3 runs"


def test_only_verifiable_run_files_are_seen_or_removed(project: Path, otter: Otter, runs: Path) -> None:
    fake_run(runs, age=timedelta(days=3), status="ok")
    notes = runs / "notes.txt"
    notes.write_text("keep me")
    impostor = runs / f"{uuid.uuid4()}.jsonl"
    impostor.write_text('{"kind": "run", "id": "someone-else", "started_at": "2020-01-01T00:00:00Z"}\n')
    renamed = fake_run(runs, age=timedelta(days=3), status="ok").rename(runs / "greet_20261213180512123_00000000.jsonl")
    assert otter("runs", "clean", "--all", "-y").code == 0
    assert notes.exists()
    assert run_files(project) == sorted([impostor, renamed])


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
    assert otter("run", scenario(project, "counter", "fail")).code == 1
    listed = otter("runs", "list", "--status", "error").out
    assert " made " in listed and "1 actions" in listed


# --- Names ---------------------------------------------------------------------------------


def test_a_run_file_is_named_after_its_scenario(project: Path, otter: Otter) -> None:
    assert otter("run", "count", "--set", "counter=async-counter").code == 0
    (path,) = run_files(project)
    started = only_run(project)[0]
    at = datetime.fromisoformat(started["started_at"])
    assert path.name == f"count_{at:%Y%m%d%H%M%S}{at.microsecond // 1000:03d}_{started['id'][:8]}.jsonl"
    assert started["scenario"] == "count" and started["set"] == {"counter": "async-counter"}
    assert "count counter=async-counter" in otter("runs", "list").out


@pytest.mark.parametrize(
    ("scenario", "start"),
    [
        ("agents:stop", "agents.stop_2"),
        ("a b/c*", "a-b-c-_2"),
        ("../up", "-up_2"),
        ("x" * 300, "x" * 100 + "_2"),
        (None, "run_2"),
    ],
)
def test_names_that_do_not_fit_in_a_file_name(scenario: str | None, start: str) -> None:
    started = RunStarted(id=str(uuid.uuid4()), started_at=datetime(2026, 12, 13, 18, 5, 12, 7999, UTC), scenario=scenario)
    name = file_name(started)
    assert name.startswith(start) and name.endswith(f"_20261213180512007_{started.id[:8]}.jsonl")


def test_a_scenario_is_named_by_its_reference_or_its_file(project: Path, otter: Otter, tmp_path: Path) -> None:
    text = "components: {it: !ref counter}\n"
    path = write(project, "scenarios/deep/er_2.yaml", text)
    (tmp_path / "elsewhere.yaml").write_text(text)
    for target in ("deep:er_2", str(path), "local/actions/../scenarios/deep/er_2.yaml", str(tmp_path / "elsewhere.yaml")):
        assert otter("run", target).code == 0, target
    listed = otter("runs", "list").out.splitlines()
    assert [line.split()[3] for line in listed] == ["elsewhere", "deep:er_2", "deep:er_2", "deep:er_2"]
    assert len(otter("runs", "clean", "--all", "--dry-run").out.splitlines()) == 4


def test_a_name_that_is_taken_is_never_written_over(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = [uuid.UUID(f"aaaaaaaa-0000-4000-8000-00000000000{n}") for n in (1, 2)] + [uuid.UUID("bbbbbbbb-0000-4000-8000-000000000003")]
    given = iter(ids)
    monkeypatch.setattr("otter_dev.runs.uuid.uuid4", lambda: next(given))
    monkeypatch.setattr("otter_dev.runs.file_name", lambda started: f"count_20261213180512123_{started.id[:8]}.jsonl")
    assert otter("run", "count").code == 0
    assert otter("run", "count").code == 0
    assert [path.name[-14:-6] for path in run_files(project)] == ["aaaaaaaa", "bbbbbbbb"]


def test_runs_from_before_are_listed_and_removed_but_not_rerun(project: Path, otter: Otter, runs: Path) -> None:
    path = fake_run(runs, age=timedelta(days=3), status="ok", old=True)
    assert path.name in otter("runs", "list").out
    result = otter("rerun", path.stem)
    assert result.code == 2 and "from before runs were scenarios" in result.err
    assert otter("runs", "clean", "--all", "-y").code == 0 and not path.exists()
