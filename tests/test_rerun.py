"""otter-dev rerun: running a recorded run again from its run file alone."""

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from support import Otter, lines, run_files


def recorded_run(project: Path, otter: Otter, *argv: str) -> Path:
    """Run `otter-dev run ARGV...` and return its run file."""
    before = set(run_files(project))
    otter("run", *argv)
    (path,) = set(run_files(project)) - before
    return path


def new_run(project: Path, *before: Path) -> list[dict[str, Any]]:
    (path,) = set(run_files(project)) - set(before)
    return lines(path)


def starting_conditions(recorded: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [line for line in recorded if line["kind"] in {"component", "action"}]


def rewrite(path: Path, recorded: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(line) + "\n" for line in recorded))


def forget_the_inputs(project: Path) -> None:
    for folder in ("components", "actions", "scenarios"):
        shutil.rmtree(project / "local" / folder)


@pytest.mark.parametrize(
    "argv",
    [
        ["counter", "-s", "mixed", "-a", "tick-twice"],  # a scenario, and a component in an action
        ["pair", "-a", "totals"],  # nested components
        ["greeter", "-a", "greet"],  # positional arguments
        ["counter"],  # no actions
    ],
)
def test_a_rerun_needs_only_the_run_file(project: Path, otter: Otter, argv: list[str]) -> None:
    first = recorded_run(project, otter, *argv)
    text = first.read_text()
    forget_the_inputs(project)
    result = otter("rerun", first.stem)
    assert result.code == 0, result.err
    again = new_run(project, first)
    assert starting_conditions(again) == starting_conditions(lines(first))
    observed = [line for line in lines(first) if line["kind"] in {"item", "result"}]
    assert result.values == [line["value"] for line in observed if line["value"] is not None]
    assert again[0]["id"] != first.stem and first.read_text() == text


def test_a_rerun_uses_the_code_as_it_is_now(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    first = recorded_run(project, otter, "counter", "-a", "fail")
    result = otter("rerun", first.stem)
    assert result.code == 1 and "error in action 1: ValueError: boom" in result.err
    assert "[action 1: fail]" in result.err

    def fixed(self: object, message: str) -> str:
        return f"no {message}"

    monkeypatch.setattr(sys.modules["sample_things"].Counter, "fail", fixed)
    assert otter("rerun", first.stem).values == ["no boom"]


def test_a_rerun_can_be_rerun(project: Path, otter: Otter) -> None:
    first = recorded_run(project, otter, "counter", "-s", "mixed")
    assert otter("rerun", first.stem).code == 0
    second = new_run(project, first)
    assert otter("rerun", second[0]["id"], "--json").values[1:6] == second[1:6]


def test_secrets_are_read_again_and_env_is_not(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAMPLE_BASE_URL", "https://one.test")
    monkeypatch.setenv("SAMPLE_API_KEY", "key-1234567890")
    first = recorded_run(project, otter, "client", "-a", "describe")
    monkeypatch.setenv("SAMPLE_BASE_URL", "https://two.test")
    monkeypatch.setenv("SAMPLE_API_KEY", "other")
    assert otter("rerun", first.stem).values == [{"base_url": "https://one.test", "key_length": 5}]
    assert new_run(project, first)[1]["config"]["api_key"] == {"!secret": "SAMPLE_API_KEY"}
    monkeypatch.delenv("SAMPLE_API_KEY")
    result = otter("rerun", first.stem)
    assert result.code == 2 and "environment variable SAMPLE_API_KEY is not set" in result.err


def test_the_start_of_an_id_is_enough_if_one_run_has_it(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = ["aaaa1111-0000-4000-8000-000000000000", "aaaa2222-0000-4000-8000-000000000000"]
    given = iter(ids)
    monkeypatch.setattr("otter_dev.runs.uuid.uuid4", lambda: next(given))
    otter("run", "counter", "-a", "add-five")
    otter("run", "counter", "-a", "total")
    monkeypatch.undo()
    monkeypatch.chdir(project)
    result = otter("rerun", "aaaa")
    assert result.code == 2 and f"'aaaa' is the start of 2 runs' ids: {ids[0]}, {ids[1]}" in result.err
    assert otter("rerun", "AAAA2").values == [10]


@pytest.mark.parametrize("run_id", ["nope", "", "*", "../runs"])
def test_unknown_ids_exit_2(project: Path, otter: Otter, run_id: str) -> None:
    first = recorded_run(project, otter, "counter", "-a", "total")
    result = otter("rerun", run_id)
    assert result.code == 2 and f"no run {run_id!r} in local/runs" in result.err
    assert run_files(project) == [first]


def test_a_run_that_died_early_is_rerun_only_if_all_its_actions_were_recorded(project: Path, otter: Otter) -> None:
    first = recorded_run(project, otter, "counter", "-a", "add-five", "-a", "total")
    recorded = lines(first)
    rewrite(first, recorded[:4])  # died while building: everything it started from is there
    assert otter("rerun", first.stem).values == [15, 15]
    for kept in (1, 2, 3):
        rewrite(first, recorded[:kept])
        result = otter("rerun", first.stem)
        assert result.code == 2 and "starting conditions are incomplete" in result.err
    first.write_text("".join(json.dumps(line) + "\n" for line in recorded[:3]) + '{"kind": "act')
    assert otter("rerun", first.stem).code == 2


def test_run_files_without_a_count_of_actions_are_rerun_if_the_run_ended(project: Path, otter: Otter) -> None:
    first = recorded_run(project, otter, "counter", "-a", "add-five", "-a", "total")
    recorded = lines(first)
    del recorded[0]["actions"]
    rewrite(first, recorded)
    assert otter("rerun", first.stem).values == [15, 15]
    rewrite(first, recorded[:4])
    assert otter("rerun", first.stem).code == 2


def test_an_action_that_no_longer_fits(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    first = recorded_run(project, otter, "counter", "-a", "add-five", "-a", "total")
    monkeypatch.delattr(sys.modules["sample_things"].Counter, "total")
    result = otter("rerun", first.stem)
    assert result.code == 2 and f"{first.name}, action 2: Counter has no 'total'" in result.err


def test_line_separators_inside_values(project: Path, otter: Otter) -> None:
    """JSON leaves U+2028 as it is in a string; it doesn't end a line of the run file."""
    name = f"a{chr(0x2028)}b"
    (project / "c.json").write_text(json.dumps({"component": "sample_things:greeter", "config": {"name": name}}))
    first = recorded_run(project, otter, "c.json", "-a", "greet")
    assert otter("rerun", first.stem).out == f'"{name} greets world!"\n'
    assert otter("runs", "list", "--component", "greeter", "--status", "ok").err.strip() == "2 runs"
