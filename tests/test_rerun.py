"""otter-dev rerun: running a recorded run again from its run file alone."""

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from support import Otter, lines, run_files, run_id, scenario, write


def recorded_run(project: Path, otter: Otter, component: str, *actions: str) -> Path:
    """Run a scenario with this component and these actions, and return its run file."""
    before = set(run_files(project))
    otter("run", scenario(project, component, *actions))
    (path,) = set(run_files(project)) - before
    return path


def new_run(project: Path, *before: Path) -> list[dict[str, Any]]:
    (path,) = set(run_files(project)) - set(before)
    return lines(path)


def rewrite(path: Path, recorded: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(line) + "\n" for line in recorded))


def forget_the_inputs(project: Path) -> None:
    for folder in ("components", "actions", "scenarios"):
        shutil.rmtree(project / "local" / folder)


@pytest.mark.parametrize(
    "argv",
    [
        ["counter", "add-five", "absorb", "{target: it, call: count_to, args: [2]}", "tick-twice"],  # a component in an action
        ["pair", "totals"],  # nested components
        ["greeter", "greet"],  # positional arguments
        ["counter"],  # no actions
    ],
)
def test_a_rerun_needs_only_the_run_file(project: Path, otter: Otter, argv: list[str]) -> None:
    first = recorded_run(project, otter, *argv)
    text = first.read_text()
    forget_the_inputs(project)
    result = otter("rerun", run_id(first))
    assert result.code == 0, result.err
    again = new_run(project, first)
    assert again[1] == lines(first)[1] and again[0]["scenario"] == "made"
    observed = [line for line in lines(first) if line["kind"] in {"item", "result"}]
    assert result.values == [line["value"] for line in observed if line["value"] is not None]
    assert again[0]["id"] != run_id(first) and first.read_text() == text


def test_a_rerun_uses_the_code_as_it_is_now(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    first = recorded_run(project, otter, "counter", "fail")
    result = otter("rerun", run_id(first))
    assert result.code == 1 and "error in action 1: ValueError: boom" in result.err
    assert "[action 1: it.fail]" in result.err

    def fixed(self: object, message: str) -> str:
        return f"no {message}"

    monkeypatch.setattr(sys.modules["sample_things"].Counter, "fail", fixed)
    assert otter("rerun", run_id(first)).values == ["no boom"]


def test_a_rerun_can_be_rerun(project: Path, otter: Otter) -> None:
    first = recorded_run(project, otter, "counter", "add-five", "absorb")
    assert otter("rerun", run_id(first)).code == 0
    second = new_run(project, first)
    assert otter("rerun", second[0]["id"], "--json").values[1] == second[1] == lines(first)[1]


def test_a_rerun_names_the_run_it_came_from(project: Path, otter: Otter) -> None:
    first = recorded_run(project, otter, "counter", "total")
    assert lines(first)[0]["rerun_of"] is None and "rerun" not in otter("runs", "list").out
    otter("rerun", run_id(first)[:8])  # the start of the id is enough; the whole of it is recorded
    second = new_run(project, first)
    assert second[0]["rerun_of"] == run_id(first)
    first.unlink()
    otter("rerun", second[0]["id"])
    listed = otter("runs", "list").out.splitlines()
    assert f"made (rerun of {second[0]['id'][:8]})" in listed[0]
    assert f"made (rerun of {second[0]['rerun_of'][:8]})" in listed[1]


def test_secrets_are_read_again_and_env_is_not(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAMPLE_BASE_URL", "https://one.test")
    monkeypatch.setenv("SAMPLE_API_KEY", "key-1234567890")
    first = recorded_run(project, otter, "client", "describe")
    monkeypatch.setenv("SAMPLE_BASE_URL", "https://two.test")
    monkeypatch.setenv("SAMPLE_API_KEY", "other")
    assert otter("rerun", run_id(first)).values == [{"base_url": "https://one.test", "key_length": 5}]
    assert new_run(project, first)[1]["components"]["it"]["!component"]["config"]["api_key"] == {"!secret": "SAMPLE_API_KEY"}
    monkeypatch.delenv("SAMPLE_API_KEY")
    result = otter("rerun", run_id(first))
    assert result.code == 2 and "environment variable SAMPLE_API_KEY is not set" in result.err


def test_the_start_of_an_id_is_enough_if_one_run_has_it(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = ["aaaa1111-0000-4000-8000-000000000000", "aaaa2222-0000-4000-8000-000000000000"]
    given = iter(ids)
    monkeypatch.setattr("otter_dev.runs.uuid.uuid4", lambda: next(given))
    otter("run", scenario(project, "counter", "add-five"))
    otter("run", scenario(project, "counter", "total"))
    monkeypatch.undo()
    monkeypatch.chdir(project)
    result = otter("rerun", "aaaa")
    assert result.code == 2 and f"'aaaa' is the start of 2 runs' ids: {ids[0]}, {ids[1]}" in result.err
    assert otter("rerun", "AAAA2").values == [10]
    assert otter("rerun", "aaaa2222").values == [10]  # as in the file's name
    assert otter("rerun", "aaaa2222-1").code == 2


@pytest.mark.parametrize("run_id", ["nope", "", "*", "../runs"])
def test_unknown_ids_exit_2(project: Path, otter: Otter, run_id: str) -> None:
    first = recorded_run(project, otter, "counter", "total")
    result = otter("rerun", run_id)
    assert result.code == 2 and f"no run {run_id!r} in local/runs" in result.err
    assert run_files(project) == [first]


def test_a_run_that_died_early_is_rerun_if_its_scenario_was_recorded(project: Path, otter: Otter) -> None:
    first = recorded_run(project, otter, "counter", "add-five", "total")
    recorded = lines(first)
    rewrite(first, recorded[:2])
    assert otter("rerun", run_id(first)).values == [15, 15]
    for text in ("", '{"kind": "scen'):
        first.write_text(json.dumps(recorded[0]) + "\n" + text)
        result = otter("rerun", recorded[0]["id"])
        assert result.code == 2 and "died before its scenario was recorded" in result.err


def test_a_rerun_keeps_what_was_set(project: Path, otter: Otter) -> None:
    assert otter("run", "count", "--set", "counter=async-counter").values[0] == 8
    (first,) = run_files(project)
    forget_the_inputs(project)
    assert otter("rerun", run_id(first)).values[0] == 8
    assert new_run(project, first)[0]["set"] == {"counter": "async-counter"}


def test_an_action_that_no_longer_fits(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    first = recorded_run(project, otter, "counter", "add-five", "total")
    monkeypatch.delattr(sys.modules["sample_things"].Counter, "total")
    result = otter("rerun", run_id(first))
    assert result.code == 2 and f"{first.name}, action 2: Counter has no 'total'" in result.err


def test_line_separators_inside_values(project: Path, otter: Otter) -> None:
    """JSON leaves U+2028 as it is in a string; it doesn't end a line of the run file."""
    name = f"a{chr(0x2028)}b"
    write(project, "components/c.json", json.dumps({"factory": "sample_things:greeter", "config": {"name": name}}))
    first = recorded_run(project, otter, "c", "greet")
    assert otter("rerun", run_id(first)).out == f'"{name} greets world!"\n'
    assert otter("runs", "list", "--component", "greeter", "--status", "ok").err.strip() == "2 runs"
