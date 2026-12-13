"""otter-dev end to end: commands, exit codes, output and run files, on the sample project."""

import os
import subprocess
import sys
from collections.abc import Coroutine
from pathlib import Path

import pytest

from support import PROJECTS, Otter, lines, only_run, run_files
from otter_dev import runner


def closed() -> list[str]:
    return list(sys.modules["sample_things"].CLOSED)


# --- Observing what calls return ---------------------------------------------------------


def test_values_of_each_kind_of_call(project: Path, otter: Otter) -> None:
    result = otter("run", "counter", "-a", "add-five", "-a", "add-positional", "-a", "count-to-three", "-a", "tick-twice", "-a", "total")
    assert result.code == 0, result.err
    # add -> 15, add [5] -> 20, a generator's items then its return value, an async generator's
    # items, a coroutine's result
    assert result.values == [15, 20, 21, 22, 23, "counted to 23", {"value": 24}, {"value": 25}, 25]
    assert "[action 3: count-to-three · count_to]" in result.err


def test_the_run_file_records_starting_conditions_then_observations(project: Path, otter: Otter) -> None:
    assert otter("run", "counter", "-a", "count-to-three").code == 0
    recorded = only_run(project)
    assert [line["kind"] for line in recorded] == ["run", "component", "action", "start", "item", "item", "item", "result", "end"]
    assert recorded[1] == {"kind": "component", "component": "sample_things:Counter", "config": {"start": 10}, "id": None}
    assert recorded[2] == {"kind": "action", "action": 1, "method": "count_to", "args": [3]}
    assert recorded[7]["value"] == "counted to 13" and recorded[7]["items"] == 3
    assert recorded[-1]["status"] == "ok" and recorded[-1]["error"] is None
    assert recorded[0]["id"] in run_files(project)[0].name


def test_json_prints_every_line(project: Path, otter: Otter) -> None:
    result = otter("run", "counter", "-a", "add-five", "--json")
    assert [value["kind"] for value in result.values] == ["run", "component", "action", "start", "result", "end"]
    assert result.values == lines(run_files(project)[0])


def test_async_factories_dunder_calls_and_builtins(project: Path, otter: Otter) -> None:
    assert otter("run", "async-counter", "-a", "total").values == [3]
    assert otter("run", "greeter", "-a", "greet").values == ["otter greets world!"]
    assert otter("run", "store", "-a", "get-a").values == [1]


def test_dotted_methods_reach_into_attributes(project: Path, otter: Otter) -> None:
    assert otter("run", "holder", "-a", "holder-add").values == [11]


def test_values_without_json_form_are_recorded_as_repr(project: Path, otter: Otter, tmp_path: Path) -> None:
    action = tmp_path / "self.yaml"
    action.write_text("method: __getattribute__\nargs: [add]\n")
    result = otter("run", "counter", "-a", str(action))
    assert result.code == 0
    assert result.out.startswith("<bound method Counter.add")
    assert only_run(project)[4]["value"] is None and only_run(project)[4]["repr"].startswith("<bound method")


def test_recording_can_be_turned_off(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTTER_DEV_RECORD", "0")
    result = otter("run", "counter", "-a", "add-five")
    assert result.code == 0 and result.values == [15]
    assert "[run" not in result.err
    assert run_files(project) == []


# --- Scenarios ----------------------------------------------------------------------------


def test_a_scenario_runs_its_actions_in_order(project: Path, otter: Otter) -> None:
    result = otter("run", "counter", "-s", "mixed")
    assert result.code == 0, result.err
    assert result.values == [15, 16, 17, "counted to 17", 17, 24]
    markers = [line for line in result.err.splitlines() if line.startswith("[action")]
    assert markers == [
        "[action 1: add-five · add]",
        "[action 2: count_to]",
        "[action 3: ../actions/total.yaml · total]",
        "[action 4: absorb]",
    ]
    assert closed() == ["absorbed", "counter"]


def test_a_scenario_is_recorded_as_its_actions(project: Path, otter: Otter) -> None:
    assert otter("run", "counter", "-s", "add-twice").code == 0
    recorded = only_run(project)
    assert [line["kind"] for line in recorded] == ["run", "component", "action", "action", "start", "result", "start", "result", "end"]
    assert recorded[2:4] == [
        {"kind": "action", "action": 1, "method": "add", "args": {"n": 5}},
        {"kind": "action", "action": 2, "method": "add", "args": {"n": 1}},
    ]
    assert "add-twice" not in run_files(project)[0].read_text()


def test_a_scenario_runs_against_any_component_that_fits(project: Path, otter: Otter) -> None:
    assert otter("run", "counter", "-s", "add-twice").values == [15, 16]
    assert otter("run", "async-counter", "-s", "add-twice").values == [8, 9]


@pytest.mark.parametrize("options", [["-s", "add-twice", "-a", "total"], ["-a", "total", "--scenario", "add-twice"]])
def test_a_scenario_comes_before_other_actions(project: Path, otter: Otter, options: list[str]) -> None:
    result = otter("run", "counter", *options)
    assert result.values == [15, 16, 16]
    assert "[action 3: total · total]" in result.err


def test_a_scenario_stops_when_an_action_raises(project: Path, otter: Otter) -> None:
    result = otter("run", "counter", "-s", "failing", "-a", "total")
    assert result.code == 1 and result.values == [15]
    assert "error in action 2: ValueError: boom" in result.err


def test_paths_in_a_scenario_are_relative_to_it(project: Path, otter: Otter, tmp_path: Path) -> None:
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    (folder / "act.yaml").write_text("method: add\nargs: {n: 2}\n")
    (folder / "c.yaml").write_text("component: sample_things:Counter\nconfig: {start: 3}\n")
    (folder / "s.yaml").write_text("actions: [./act.yaml, {method: absorb, args: {other: !ref ./c.yaml}}]\n")
    assert otter("run", "counter", "-s", str(folder / "s.yaml")).values == [12, 15]


# --- Components ---------------------------------------------------------------------------


def test_references_and_inline_components_build_fresh_instances(project: Path, otter: Otter) -> None:
    result = otter("run", "pair", "-a", "totals")
    assert result.values == [[10, 100]]
    component = only_run(project)[1]
    assert component["config"]["left"] == {"!component": {"component": "sample_things:Counter", "config": {"start": 10}}}
    assert component["config"]["right"]["!component"]["config"] == {"start": 100, "name": "right"}
    assert closed() == ["pair"]  # what the factory was given is its own to close


def test_json_and_toml_files_and_env(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAMPLE_NAME", "seal")
    assert otter("run", "shout", "-a", "greet").values == ["seal greets world!"]
    assert only_run(project)[1]["config"] == {"name": "seal"}  # !env is recorded as its value
    assert otter("run", "chorus", "-a", "add-five").code == 2  # an int has no add: checked, not run


def test_unchecked_protocols_accept_anything(project: Path, otter: Otter, tmp_path: Path) -> None:
    action = tmp_path / "real.yaml"
    action.write_text("method: __abs__\n")
    assert otter("run", "chorus", "-a", str(action)).values == [1]


def test_secrets_are_recorded_by_name(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAMPLE_BASE_URL", "https://example.test")
    monkeypatch.setenv("SAMPLE_API_KEY", "key-1234567890")
    result = otter("run", "client", "-a", "describe")
    assert result.values == [{"base_url": "https://example.test", "key_length": 14}]
    text = run_files(project)[0].read_text()
    assert "key-1234567890" not in text
    assert only_run(project)[1]["config"]["api_key"] == {"!secret": "SAMPLE_API_KEY"}


def test_secret_values_are_passed_as_plain_values(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    """otter-dev doesn't care how a parameter is typed: a str parameter gets the value as is."""
    monkeypatch.setenv("SAMPLE_NAME", "key-1234567890")
    component = project / "c.yaml"
    component.write_text("component: sample_things:greeter\nconfig: {name: !secret SAMPLE_NAME}\n")
    assert otter("run", "c.yaml", "-a", "greet").values == ["key-1234567890 greets world!"]
    assert only_run(project)[1]["config"] == {"name": {"!secret": "SAMPLE_NAME"}}


def test_values_given_directly_are_never_refused(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    """A literal value or !env where the project types a SecretStr is the project's own business."""
    monkeypatch.setenv("SAMPLE_API_KEY", "key-1234567890")
    for component in ("literal-key", "env-key"):
        assert otter("run", component, "-a", "describe").code == 0


# --- Invalid inputs: exit 2 ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["run", "nope", "-a", "total"], "no component 'nope'"),
        (["run", "counter", "-a", "nope"], "no action 'nope'"),
        (["run", "broken:bad-value", "-a", "total"], "start: Input should be a valid integer"),
        (["run", "broken:unknown-parameter", "-a", "total"], "has no parameter 'begin'; parameters: start, step, name"),
        (["run", "broken:no-module", "-a", "total"], "cannot import 'not_a_module'"),
        (["run", "broken:loop-a", "-a", "total"], "cycle"),
        (["run", "client", "-a", "describe"], "environment variable SAMPLE_BASE_URL is not set"),
        (["run", "counter", "-a", "private"], "'_secret' is private"),
        (["run", "counter", "-s", "nope"], "no scenario 'nope'"),
        (["run", "counter", "-s", "broken:tagged"], "tagged.yaml, action 2: name an action without a tag: add-five"),
        (["run", "counter", "-s", "broken:empty"], "`actions` must be a list of at least one action"),
        (["run", "counter", "-s", "broken:with-component"], "unknown keys component; a scenario has only `actions`"),
        (["run", "counter", "-s", "broken:unknown-action"], "unknown-action.yaml, action 2: no action 'nope'"),
        (["run", "counter", "-s", "broken:private-action"], "private-action.yaml, action 2: local/actions/private.yaml: '_secret' is private"),
        (["run", "counter", "-s", "broken:unknown-key"], "unknown-key.yaml, action 2: unknown keys 1; an action has"),
        (["run", "counter", "-s", "broken:number"], "number.yaml, action 2: write an action's name, or a mapping"),
        (["run", "counter", "-s", "broken:unset-env"], "unset-env.yaml, action 1 (args.n): environment variable SAMPLE_NAME is not set"),
    ],
)
def test_invalid_inputs_exit_2_before_anything_is_recorded(project: Path, otter: Otter, argv: list[str], message: str) -> None:
    result = otter(*argv)
    assert result.code == 2
    assert message in result.err and result.err.startswith("error: ")
    assert run_files(project) == []


def test_validation_errors_never_show_the_value(project: Path, otter: Otter, tmp_path: Path) -> None:
    component = tmp_path / "c.yaml"
    component.write_text("component: sample_things:Counter\nconfig: {start: hunter2-looks-secret}\n")
    result = otter("run", str(component), "-a", "total")
    assert result.code == 2 and "hunter2" not in result.err


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["run", "broken:wrong-type", "-a", "totals"], "left: Input should be an instance of Counter"),
        (["run", "counter", "-a", "no-such-method"], "Counter has no 'launch'; it has methods absorb, add"),
        (["run", "counter", "-s", "broken:no-such-method"], "no-such-method.yaml, action 2: Counter has no 'launch'"),
    ],
)
def test_inputs_that_do_not_fit_what_was_built_are_recorded_then_exit_2(project: Path, otter: Otter, argv: list[str], message: str) -> None:
    result = otter(*argv)
    assert result.code == 2 and message in result.err
    recorded = only_run(project)
    error = next(line for line in recorded if line["kind"] == "error")
    assert error["type"] == "otter_dev.errors.InvalidInput" and message in error["message"]
    assert recorded[-1]["status"] == "error"
    assert "[run error: local/runs/" in result.err


def test_command_line_mistakes_exit_2(project: Path, otter: Otter) -> None:
    assert otter("run", "counter", "--bogus").code == 2
    assert otter("run", "counter", "-s", "mixed", "-s", "add-twice").code == 2  # one scenario a run
    assert otter("runs", "clean").code == 2  # no selection


def test_no_root_exits_2(project: Path, otter: Otter) -> None:
    (project / "pyproject.toml").write_text('[project]\nname = "sample"\nversion = "0"\n')
    result = otter("run", "counter", "-a", "total")
    assert result.code == 2 and "no root configured" in result.err
    assert otter("root").code == 2


# --- The project's code raising: exit 1 ---------------------------------------------------


def test_an_action_raising_is_recorded_and_stops_the_run(project: Path, otter: Otter) -> None:
    result = otter("run", "counter", "-a", "add-five", "-a", "fail", "-a", "total")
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
    result = otter("run", "counter", "-a", "fail", "--traceback")
    assert result.code == 1 and "raise ValueError(message)" in result.err


def test_a_factory_raising(project: Path, otter: Otter) -> None:
    result = otter("run", "broken:raises", "-a", "total")
    assert result.code == 1 and "error building broken:raises: RuntimeError: no luck" in result.err
    error = only_run(project)[-2]
    assert error["during"] == "build" and error["action"] is None


def test_closing_raising(project: Path, otter: Otter) -> None:
    result = otter("run", "unclosable", "-a", "ping")
    assert result.code == 1 and result.values == ["pong"]
    assert "error closing unclosable: OSError: cannot close" in result.err
    assert only_run(project)[-2]["during"] == "close"


def test_components_in_an_action_are_built_before_it_and_closed_after_it(project: Path, otter: Otter) -> None:
    result = otter("run", "counter", "-a", "absorb", "-a", "total")
    assert result.values == [17, 17]
    assert closed() == ["absorbed", "counter"]
    assert only_run(project)[2]["args"] == {
        "other": {"!component": {"component": "sample_things:Counter", "config": {"start": 7, "name": "absorbed"}}}
    }


def test_built_components_are_closed_when_a_later_one_fails(project: Path, otter: Otter, tmp_path: Path) -> None:
    component = tmp_path / "c.yaml"
    component.write_text(
        "component: sample_things:Pair\n"
        "config:\n"
        "  left: !component {component: sample_things:Counter, config: {name: first}}\n"
        "  right: !component {component: sample_things:broken, config: {reason: second}}\n"
    )
    assert otter("run", str(component), "-a", "totals").code == 1
    assert closed() == ["first"]


# --- otter-dev itself: exit 3 and 130 -----------------------------------------------------


def test_a_crash_in_otter_dev_exits_3(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    async def crash(*args: object, **kwargs: object) -> runner.Outcome:
        raise RuntimeError("a bug")

    monkeypatch.setattr(runner, "run", crash)
    result = otter("run", "counter", "-a", "total")
    assert result.code == 3 and "bug in otter-dev" in result.err and "RuntimeError: a bug" in result.err


def test_an_interrupt_exits_130_and_is_recorded(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    import otter_dev.observe as observe_module

    async def interrupted(returned: Coroutine[object, object, object], *args: object, **kwargs: object) -> object:
        returned.close()
        raise KeyboardInterrupt

    monkeypatch.setattr(runner, "observe", interrupted)
    assert otter("run", "counter", "-a", "total").code == 130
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
        [str(command), "run", "counter", "-a", "add-five"],
        cwd=PROJECTS / "sample", env=env, capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "15\n"
