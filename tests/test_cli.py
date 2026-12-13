"""otter-dev end to end: commands, exit codes, output and run files, on the sample project."""

import os
import subprocess
import sys
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest

from otter_dev import runner
from support import PROJECTS, Otter, lines, only_run, run_files, scenario, write


def made(project: Path) -> dict[str, Any]:
    """The component `it` as the only run recorded it."""
    found: dict[str, Any] = only_run(project)[1]["components"]["it"]["!component"]
    return found


def closed() -> list[str]:
    return list(sys.modules["sample_things"].CLOSED)


# --- Observing what calls return ---------------------------------------------------------


def test_values_of_each_kind_of_call(project: Path, otter: Otter) -> None:
    result = otter("run", scenario(project, "counter", "add-five", "add-positional", "count-to-three", "tick-twice", "total"))
    assert result.code == 0, result.err
    # add -> 15, add [5] -> 20, a generator's items then its return value, an async generator's
    # items, a coroutine's result
    assert result.values == [15, 20, 21, 22, 23, "counted to 23", {"value": 24}, {"value": 25}, 25]
    assert "[action 3: it.count_to (count-to-three)]" in result.err


def test_the_run_file_records_the_scenario_then_observations(project: Path, otter: Otter) -> None:
    assert otter("run", scenario(project, "counter", "count-to-three")).code == 0
    recorded = only_run(project)
    assert [line["kind"] for line in recorded] == ["run", "scenario", "start", "item", "item", "item", "result", "end"]
    assert recorded[1] == {
        "kind": "scenario",
        "components": {"it": {"!component": {"factory": "sample_things:Counter", "config": {"start": 10}}}},
        "actions": [{"target": "it", "call": "count_to", "args": [3]}],
    }
    assert recorded[6]["value"] == "counted to 13" and recorded[6]["items"] == 3
    assert recorded[-1]["status"] == "ok" and recorded[-1]["error"] is None


def test_json_prints_every_line(project: Path, otter: Otter) -> None:
    result = otter("run", scenario(project, "counter", "add-five"), "--json")
    assert [value["kind"] for value in result.values] == ["run", "scenario", "start", "result", "end"]
    assert result.values == lines(run_files(project)[0])


def test_async_factories_dunder_calls_and_builtins(project: Path, otter: Otter) -> None:
    assert otter("run", scenario(project, "async-counter", "total")).values == [3]
    assert otter("run", scenario(project, "greeter", "greet")).values == ["otter greets world!"]
    assert otter("run", scenario(project, "store", "get-a")).values == [1]


def test_dotted_methods_reach_into_attributes(project: Path, otter: Otter) -> None:
    assert otter("run", scenario(project, "holder", "holder-add")).values == [11]


def test_values_without_json_form_are_recorded_as_repr(project: Path, otter: Otter) -> None:
    result = otter("run", scenario(project, "counter", "{target: it, call: __getattribute__, args: [add]}"))
    assert result.code == 0
    assert result.out.startswith("<bound method Counter.add")
    assert only_run(project)[3]["value"] is None and only_run(project)[3]["repr"].startswith("<bound method")


def test_recording_can_be_turned_off(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTTER_DEV_RECORD", "0")
    result = otter("run", scenario(project, "counter", "add-five"))
    assert result.code == 0 and result.values == [15]
    assert "[run" not in result.err
    assert run_files(project) == []


# --- Components ---------------------------------------------------------------------------


def test_references_and_inline_components_build_fresh_instances(project: Path, otter: Otter) -> None:
    result = otter("run", scenario(project, "pair", "totals"))
    assert result.values == [[10, 100]]
    component = made(project)
    assert component["config"]["left"] == {"!component": {"factory": "sample_things:Counter", "config": {"start": 10}}}
    assert component["config"]["right"]["!component"]["config"] == {"start": 100, "name": "right"}
    assert closed() == ["pair"]  # what the factory was given is its own to close


def test_json_and_toml_files_and_env(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAMPLE_NAME", "seal")
    assert otter("run", scenario(project, "shout", "greet")).values == ["seal greets world!"]
    assert made(project)["config"] == {"name": "seal"}  # !env is recorded as its value
    assert otter("run", scenario(project, "chorus", "add-five")).code == 2  # an int has no add: checked, not run


def test_unchecked_protocols_accept_anything(project: Path, otter: Otter) -> None:
    assert otter("run", scenario(project, "chorus", "{target: it, call: __abs__}")).values == [1]


def test_secrets_are_recorded_by_name(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAMPLE_BASE_URL", "https://example.test")
    monkeypatch.setenv("SAMPLE_API_KEY", "key-1234567890")
    result = otter("run", scenario(project, "client", "describe"))
    assert result.values == [{"base_url": "https://example.test", "key_length": 14}]
    text = run_files(project)[0].read_text()
    assert "key-1234567890" not in text
    assert made(project)["config"]["api_key"] == {"!secret": "SAMPLE_API_KEY"}


def test_secret_values_are_passed_as_plain_values(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    """otter-dev doesn't care how a parameter is typed: a str parameter gets the value as is."""
    monkeypatch.setenv("SAMPLE_NAME", "key-1234567890")
    write(project, "components/c.yaml", "factory: sample_things:greeter\nconfig: {name: !secret SAMPLE_NAME}\n")
    assert otter("run", scenario(project, "c", "greet")).values == ["key-1234567890 greets world!"]
    assert made(project)["config"] == {"name": {"!secret": "SAMPLE_NAME"}}


def test_values_given_directly_are_never_refused(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    """A literal value or !env where the project types a SecretStr is the project's own business."""
    monkeypatch.setenv("SAMPLE_API_KEY", "key-1234567890")
    for component in ("literal-key", "env-key"):
        assert otter("run", scenario(project, component, "describe")).code == 0


# --- Invalid inputs: exit 2 ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("component", "actions", "message"),
    [
        ("nope", ["total"], "made.yaml (components.it): no component 'nope'"),
        ("counter", ["nope"], "made.yaml, action 1: no action 'nope'"),
        ("broken:bad-value", [], "start: Input should be a valid integer"),
        ("broken:unknown-parameter", [], "has no parameter 'begin'; parameters: start, step, name"),
        ("broken:no-module", [], "cannot import 'not_a_module'"),
        ("broken:loop-a", [], "cycle"),
        ("client", [], "environment variable SAMPLE_BASE_URL is not set"),
        ("counter", ["total", "private"], "made.yaml, action 2, local/actions/private.yaml: '_secret' is private"),
    ],
)
def test_invalid_inputs_exit_2_before_anything_is_recorded(
    project: Path, otter: Otter, component: str, actions: list[str], message: str
) -> None:
    result = otter("run", scenario(project, component, *actions))
    assert result.code == 2
    assert message in result.err and result.err.startswith("error: ")
    assert run_files(project) == []


def test_validation_errors_never_show_the_value(project: Path, otter: Otter) -> None:
    write(project, "components/c.yaml", "factory: sample_things:Counter\nconfig: {start: hunter2-looks-secret}\n")
    result = otter("run", scenario(project, "c", "total"))
    assert result.code == 2 and "hunter2" not in result.err


@pytest.mark.parametrize(
    ("component", "actions", "during", "message"),
    [
        ("broken:wrong-type", ["totals"], "build", "left: Input should be an instance of Counter"),
        ("counter", ["total", "no-such-method"], "action", "no-such-method.yaml: Counter has no 'launch'; it has methods absorb, add"),
    ],
)
def test_inputs_that_do_not_fit_what_was_built_are_recorded_then_exit_2(
    project: Path, otter: Otter, component: str, actions: list[str], during: str, message: str
) -> None:
    result = otter("run", scenario(project, component, *actions))
    assert result.code == 2 and message in result.err
    recorded = only_run(project)
    error = next(line for line in recorded if line["kind"] == "error")
    assert error["type"] == "otter_dev.errors.InvalidInput" and message in error["message"]
    assert error["during"] == during and recorded[-1]["status"] == "error"
    assert not any(line["kind"] == "start" for line in recorded)
    assert "[run error: local/runs/" in result.err


def test_command_line_mistakes_exit_2(project: Path, otter: Otter) -> None:
    assert otter("run", "count", "--bogus").code == 2
    assert otter("run").code == 2 and otter("run", "count", "tools").code == 2  # one scenario a run
    assert otter("runs", "clean").code == 2  # no selection


def test_no_root_exits_2(project: Path, otter: Otter) -> None:
    (project / "pyproject.toml").write_text('[project]\nname = "sample"\nversion = "0"\n')
    result = otter("run", scenario(project, "counter", "total"))
    assert result.code == 2 and "no root configured" in result.err
    assert otter("root").code == 2


# --- The project's code raising: exit 1 ---------------------------------------------------


def test_an_action_raising_is_recorded_and_stops_the_run(project: Path, otter: Otter) -> None:
    result = otter("run", scenario(project, "counter", "add-five", "fail", "total"))
    assert result.code == 1
    assert result.values == [15]
    assert "error in action 2: ValueError: boom" in result.err
    assert "Traceback" not in result.err
    recorded = only_run(project)
    error = next(line for line in recorded if line["kind"] == "error")
    assert error["during"] == "action" and error["action"] == 2
    assert error["type"] == "ValueError" and error["message"] == "boom"
    assert 'raise ValueError(message)' in error["traceback"]
    assert recorded[-1] == {**recorded[-1], "status": "error", "error": "ValueError: boom"}
    assert sum(line["kind"] == "start" for line in recorded) == 2  # action 3 never started
    assert closed() == ["counter"]


def test_traceback_prints_the_traceback(project: Path, otter: Otter) -> None:
    result = otter("run", scenario(project, "counter", "fail"), "--traceback")
    assert result.code == 1 and "raise ValueError(message)" in result.err


def test_a_factory_raising(project: Path, otter: Otter) -> None:
    result = otter("run", scenario(project, "broken:raises", "total"))
    assert result.code == 1 and "error building it: RuntimeError: no luck" in result.err
    error = only_run(project)[-2]
    assert error["during"] == "build" and error["action"] is None


def test_closing_raising(project: Path, otter: Otter) -> None:
    result = otter("run", scenario(project, "unclosable", "ping"))
    assert result.code == 1 and result.values == ["pong"]
    assert "error closing it: OSError: cannot close" in result.err
    assert only_run(project)[-2]["during"] == "close"


def test_components_in_an_action_are_built_before_it_and_closed_after_it(project: Path, otter: Otter) -> None:
    result = otter("run", scenario(project, "counter", "absorb", "total"))
    assert result.values == [17, 17]
    assert closed() == ["absorbed", "counter"]
    assert only_run(project)[1]["actions"][0]["args"] == {
        "other": {"!component": {"factory": "sample_things:Counter", "config": {"start": 7, "name": "absorbed"}}}
    }


def test_built_components_are_closed_when_a_later_one_fails(project: Path, otter: Otter) -> None:
    write(
        project,
        "components/c.yaml",
        "factory: sample_things:Pair\n"
        "config:\n"
        "  left: !component {factory: sample_things:Counter, config: {name: first}}\n"
        "  right: !component {factory: sample_things:broken, config: {reason: second}}\n",
    )
    assert otter("run", scenario(project, "c")).code == 1
    assert closed() == ["first"]


# --- otter-dev itself: exit 3 and 130 -----------------------------------------------------


def test_a_crash_in_otter_dev_exits_3(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    async def crash(*args: object, **kwargs: object) -> runner.Outcome:
        raise RuntimeError("a bug")

    monkeypatch.setattr(runner, "run", crash)
    result = otter("run", scenario(project, "counter", "total"))
    assert result.code == 3 and "bug in otter-dev" in result.err and "RuntimeError: a bug" in result.err


def test_an_interrupt_exits_130_and_is_recorded(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    import otter_dev.observe as observe_module

    async def interrupted(returned: Coroutine[object, object, object], *args: object, **kwargs: object) -> object:
        returned.close()
        raise KeyboardInterrupt

    monkeypatch.setattr(runner, "observe", interrupted)
    assert otter("run", scenario(project, "counter", "total")).code == 130
    assert only_run(project)[-1]["status"] == "interrupted"
    assert observe_module.observe is not interrupted


# --- root and the installed command -------------------------------------------------------


def test_root(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    result = otter("root")
    assert result.code == 0
    assert result.out.strip() == str(project / "local") and result.err.strip() == f"from: {project / 'pyproject.toml'}"
    monkeypatch.setenv("OTTER_DEV_ROOT", str(tmp_path / "elsewhere"))
    assert otter("root").out.strip() == str(tmp_path / "elsewhere")


def test_the_installed_command(tmp_path: Path) -> None:
    env = {key: value for key, value in os.environ.items() if not key.startswith("OTTER_DEV_")}
    env["OTTER_DEV_RECORD"] = "0"
    command = Path(sys.executable).parent / "otter-dev"
    done = subprocess.run(
        [str(command), "run", "count"],
        cwd=PROJECTS / "sample", env=env, capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == '15\n16\n17\n"counted to 17"\n'
