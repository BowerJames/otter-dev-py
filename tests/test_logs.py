"""What the project logs, in the run file."""

import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from otter_dev import runner
from support import Otter, lines, only_run, run_files, run_id, scenario


def in_a_process(*argv: str) -> subprocess.CompletedProcess[str]:
    """Run `otter-dev ARGV...` in a process of its own. pytest sets logging up, which hides what
    Python does by default."""
    command = Path(sys.executable).parent / "otter-dev"
    return subprocess.run([str(command), *argv], capture_output=True, text=True, timeout=60, check=False)


def logged(recorded: list[dict[str, Any]]) -> list[tuple[int | None, str, str]]:
    return [(line["action"], line["level"], line["message"]) for line in recorded if line["kind"] == "log"]


def test_logs_are_recorded_in_order(project: Path, otter: Otter) -> None:
    result = otter("run", scenario(project, "noisy", "work"))
    assert result.code == 0 and result.values == [1, 2]  # logs aren't values
    recorded = only_run(project)
    assert [line["kind"] for line in recorded] == [
        "run", "scenario", "log", "start", "item", "log", "item", "result", "log", "end",
    ]  # fmt: skip
    assert logged(recorded) == [(None, "WARNING", "building"), (1, "WARNING", "half way"), (None, "WARNING", "closing")]
    assert recorded[2]["logger"] == "sample.noisy" and recorded[2]["traceback"] is None
    assert recorded[0]["started_at"] <= recorded[2]["at"] <= recorded[3]["at"] <= recorded[-1]["ended_at"]


def test_log_level_records_more_for_one_run(project: Path, otter: Otter) -> None:
    root = logging.getLogger()
    before = root.level, logging.getLogRecordFactory()
    result = otter("run", scenario(project, "noisy", "work"), "--log-level", "info", "--json")
    assert (1, "INFO", "starting") in logged(result.values) and result.values == only_run(project)
    assert (root.level, logging.getLogRecordFactory()) == before
    assert otter("run", scenario(project, "noisy"), "--log-level", "loud").code == 2


def test_a_rerun_records_its_own_logs(project: Path, otter: Otter) -> None:
    assert otter("run", scenario(project, "noisy", "work")).code == 0
    (first,) = run_files(project)
    assert otter("rerun", run_id(first), "--log-level", "info").code == 0
    (second,) = set(run_files(project)) - {first}
    assert len(logged(lines(second))) == len(logged(lines(first))) + 1


def test_an_exception_that_is_only_logged(project: Path, otter: Otter) -> None:
    assert otter("run", scenario(project, "noisy", "swallow")).values == ["fine"]
    found = next(line for line in only_run(project) if line.get("level") == "ERROR")
    assert found["message"] == "carrying on" and found["traceback"].endswith("ValueError: hidden\n")


def test_messages_that_cannot_be_formatted(project: Path) -> None:
    done = in_a_process("run", scenario(project, "noisy", "misuse"))
    assert done.returncode == 0 and "--- Logging error ---" in done.stderr  # as without otter-dev
    assert [message for action, _, message in logged(only_run(project)) if action] == ["%d items", "odd name \\udcff"]


def test_logs_from_threads(project: Path, otter: Otter) -> None:
    assert otter("run", scenario(project, "noisy", "in-threads")).values == list(range(50))
    recorded = only_run(project)  # every line is whole
    assert sum(action == 1 for action, _, _ in logged(recorded)) == 200
    assert [line["value"] for line in recorded if line["kind"] == "item"] == list(range(50))


@pytest.mark.parametrize(
    ("component", "terminal", "recorded"),
    [
        ("noisy", ["building", "half way", "closing"], ["building", "half way", "closing"]),
        ("noisy-app", ["APP building", "APP starting", "APP half way", "APP closing"], ["building", "starting", "half way", "closing"]),
    ],
)
def test_the_projects_own_logging_is_unchanged(project: Path, component: str, terminal: list[str], recorded: list[str]) -> None:
    done = in_a_process("run", scenario(project, component, "work"))
    assert done.returncode == 0 and done.stdout == "1\n2\n"
    assert [line for line in done.stderr.splitlines() if not line.startswith("[")] == terminal
    assert [message for _, _, message in logged(only_run(project))] == recorded


def test_failing_to_record_a_log_is_not_the_projects_error(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(record: logging.LogRecord) -> tuple[str, str | None]:
        raise KeyError("a bug")

    monkeypatch.setattr(runner, "describe", broken)
    result = otter("run", scenario(project, "noisy", "work"))
    assert result.code == 3 and "bug in otter-dev" in result.err and result.values == [1, 2]
    recorded = only_run(project)
    assert not any(line["kind"] == "error" for line in recorded)
    assert recorded[-1]["status"] == "error" and recorded[-1]["error"].startswith("otter-dev crashed: KeyError")


def test_records_from_elsewhere_are_not_logs(project: Path) -> None:
    from otter_dev.logs import capture

    seen: list[logging.LogRecord] = []
    with capture(seen.append, level=None):
        logging.makeLogRecord({"name": "remote", "msg": "from another process"})
    logging.getLogger("sample").warning("after")
    assert seen == []
