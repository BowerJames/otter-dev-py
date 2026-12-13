"""Scenarios: their components and how they are wired together, and which one each action acts on."""

import json
import shutil
import sys
from pathlib import Path

import pytest

from support import Otter, Result, lines, only_run, run_files, run_id, write

PART = "sample_things:Part"


def part(name: str, uses: str = "") -> str:
    """A Part, in YAML's flow style."""
    return f"!component {{factory: {PART}, config: {{name: {name}, uses: {{{uses}}}}}}}"


def run(project: Path, otter: Otter, text: str, *options: str) -> Result:
    write(project, "scenarios/s.yaml", text)
    return otter("run", "s", *options)


def built() -> list[str]:
    return list(sys.modules["sample_things"].BUILT)


def closed() -> list[str]:
    return list(sys.modules["sample_things"].CLOSED)


# --- Actions and the components they act on ------------------------------------------------


def test_a_tool_stops_the_loop_that_calls_it(project: Path, otter: Otter) -> None:
    """A component file, an action and another action all use the one event."""
    result = otter("run", "stop-a-loop")
    assert result.code == 0 and result.values == ["turn 1", "turn 2", "aborted", True], result.err
    assert [line for line in result.err.splitlines() if line.startswith("[action")] == [
        "[action 1: loop.run (run-loop)]",
        "[action 2: abort.is_set]",
    ]
    recorded = only_run(project)[1]
    assert list(recorded["components"]) == ["abort", "loop"]  # in the order they are built
    assert recorded["components"]["loop"]["!component"]["config"]["tools"][0]["!component"]["config"] == {"event": {"!id": "abort"}}
    assert recorded["actions"][0] == {"target": "loop", "call": "run", "args": {"abort": {"!id": "abort"}}}


def test_actions_on_several_components_in_json(project: Path, otter: Otter) -> None:
    assert otter("run", "several").values == [11, 10]


def test_an_action_file_can_be_used_on_any_component(project: Path, otter: Otter) -> None:
    text = (
        "components: {a: !ref counter, b: !ref async-counter}\n"
        "actions: [{target: a, action: add-five}, {target: b, action: add-five}, {target: a, action: add-five}]\n"
    )
    assert run(project, otter, text).values == [15, 8, 20]


def test_a_scenario_without_actions_only_builds_and_closes(project: Path, otter: Otter) -> None:
    result = run(project, otter, "components: {it: !ref clock}\n")
    assert result.code == 0 and result.out == "" and built() == closed() == ["clock"]


def test_paths_in_a_scenario_are_relative_to_it(project: Path, otter: Otter, tmp_path: Path) -> None:
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    (folder / "act.yaml").write_text("call: absorb\nargs: [!ref ./c.yaml]\n")
    (folder / "c.yaml").write_text("factory: sample_things:Counter\nconfig: {start: 3}\n")
    (folder / "s.yaml").write_text("components: {it: !ref ./c.yaml}\nactions: [{target: it, action: ./act.yaml}]\n")
    assert otter("run", str(folder / "s.yaml")).values == [6]


# --- One instance for an id ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("!id clock", "!id clock", True),
        ("!id clock", "!ref clock", False),  # a !ref always creates
        ("!ref clock", "!ref clock", False),
        (part("x"), part("x"), False),
    ],
)
def test_one_instance_for_an_id(project: Path, otter: Otter, first: str, second: str, same: bool) -> None:
    text = (
        f"components:\n  it: {part('it', f'a: {first}, b: {second}')}\n  clock: !ref clock\n"
        "actions: [{target: it, call: same, args: [a, b]}]\n"
    )
    assert run(project, otter, text).values == [same]


def test_one_file_under_two_ids_is_two_instances(project: Path, otter: Otter) -> None:
    text = "components: {a: !ref clock, b: !ref clock}\nactions: [{target: a, call: is_me, args: [!id b]}, {target: a, call: is_me, args: [!id a]}]\n"
    assert run(project, otter, text).values == [False, True]


def test_files_use_the_scenarios_components(project: Path, otter: Otter) -> None:
    write(project, "components/outer.yaml", f"factory: {PART}\nconfig: {{uses: {{inner: !ref inner, c: !id clock}}}}\n")
    write(project, "components/inner.yaml", f"factory: {PART}\nconfig: {{name: inner, uses: {{c: !id clock}}}}\n")
    write(project, "actions/mark.yaml", "call: mark\nargs: [!id clock]\n")
    text = "components: {o: !ref outer, clock: !ref clock}\nactions: [{target: o, action: mark}, {target: clock, action: mark}]\n"
    assert run(project, otter, text).values == [1, 2]
    assert built() == ["clock", "inner", "part"] and closed() == ["part", "clock"]


# --- --set ---------------------------------------------------------------------------------


def test_set_builds_a_component_from_another_file(project: Path, otter: Otter) -> None:
    assert otter("run", "count").values[0] == 15
    assert otter("run", "count", "--set", "counter=async-counter").values[0] == 8
    assert otter("run", "count", "--set", "counter=local/components/async-counter.yaml").values[0] == 8  # from where you are
    assert otter("run", "several", "--set", "left=counter", "--set", "right=async-counter").values == [13, 3]


def test_a_component_that_is_replaced_need_not_load(project: Path, otter: Otter) -> None:
    text = "components: {it: !ref client, clock: !ref clock}\nactions: [{target: it, call: mark, args: [!id clock]}]\n"
    assert run(project, otter, text).code == 2  # SAMPLE_BASE_URL isn't set
    write(project, "components/p.yaml", f"factory: {PART}\nconfig: {{uses: {{c: !id clock}}}}\n")
    assert run(project, otter, text, "--set", "it=p").values == [1]


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--set", "nope=counter"], "--set nope: local/scenarios/count.yaml has no component 'nope'; it has counter"),
        (["--set", "counter=nope"], "--set counter: no component 'nope'"),
        (["--set", "counter"], "--set counter: write it as ID=FILE"),
        (["--set", "counter="], "write it as ID=FILE"),
        (["--set", "counter=counter", "--set", "counter=clock"], "--set counter: given twice"),
    ],
)
def test_mistakes_in_set(project: Path, otter: Otter, options: list[str], message: str) -> None:
    result = otter("run", "count", *options)
    assert result.code == 2 and message in result.err and run_files(project) == []


# --- Building and closing ------------------------------------------------------------------


def test_built_after_what_they_use_and_closed_in_reverse(project: Path, otter: Otter) -> None:
    fresh = part("fresh", "a: !id a")
    text = (
        "components:\n"
        f"  c: {part('c', f'own: {part("own", "b: !id b")}')}\n"
        f"  a: {part('a')}\n"
        f"  b: {part('b', 'a: !id a')}\n"
        f"  d: {part('d')}\n"
        f"actions: [{{target: d, call: is_me, args: [{fresh}]}}]\n"
    )
    assert run(project, otter, text).values == [False]
    assert built() == ["a", "b", "own", "c", "d", "fresh"]
    assert closed() == ["fresh", "d", "c", "b", "a"]  # `own` is for `c` to close


def test_closed_when_an_action_raises(project: Path, otter: Otter) -> None:
    text = f"components: {{c: !ref clock, p: {part('p')}}}\nactions: [{{target: p, call: same, args: [a, b]}}]\n"
    result = run(project, otter, text)
    assert result.code == 1 and "error in action 1: KeyError" in result.err and closed() == ["p", "clock"]


def test_a_component_that_raises_while_it_is_built(project: Path, otter: Otter) -> None:
    result = run(project, otter, f"components: {{c: !ref clock, bad: !ref broken:raises, p: {part('p')}}}\n")
    assert result.code == 1 and "error building bad: RuntimeError: no luck" in result.err
    assert built() == closed() == ["clock"]
    *_, error, end = only_run(project)
    assert (error["during"], error["action"], error["id"]) == ("build", None, "bad") and end["status"] == "error"


def test_a_component_that_raises_while_it_is_closed(project: Path, otter: Otter) -> None:
    result = run(project, otter, f"components: {{c: !ref clock, u: {part('unclosable')}, p: {part('p')}}}\n")
    assert result.code == 1 and "error closing u: OSError: cannot close" in result.err
    assert closed() == ["p", "unclosable", "clock"]  # the others are still closed
    assert only_run(project)[-2]["id"] == "u"


# --- Mistakes ------------------------------------------------------------------------------

ONE = "components: {it: !ref counter}\n"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("actions: []\n", "`components` must be a mapping of at least one id"),
        ("components: {}\n", "`components` must be a mapping of at least one id"),
        ("components: [!ref counter]\n", "`components` must be a mapping of at least one id"),
        (f"{ONE}notes: x\n", "unknown keys notes; a scenario has `components` and `actions`"),
        ("components: {it: counter}\n", "s.yaml (components.it): write this as `!component"),
        ("components: {it: {factory: sample_things:Counter}}\n", "s.yaml (components.it): write this as `!component"),
        ("components: {it: !id other, other: !ref counter}\n", "s.yaml (components.it): write this as `!component"),
        ("components: {a b: !ref counter}\n", "'a b' is not an id"),
        ("components: {7: !ref counter}\n", "7 is not an id"),
        ("components: {it: !ref counter, it: !ref clock}\n", "'it' is given twice in one mapping"),
        ("components: {it: !ref nope}\n", "no component 'nope'"),
        ("components: {it: !component {component: sample_things:Counter}}\n", "`component` is now called `factory`"),
        ("components: {it: !component {id: x, factory: sample_things:Counter}}\n", "a component can't give itself an id"),
        (f"{ONE}actions: {{}}\n", "`actions` must be a list"),
        (f"{ONE}actions: [total]\n", "s.yaml, action 1: write {target: ID, action: FILE}"),
        (f"{ONE}actions: [{{call: total}}]\n", "s.yaml, action 1: `target` must be the id"),
        (f"{ONE}actions: [{{target: nope, call: total}}]\n", "action 1: no component 'nope' to act on; the scenario has it"),
        (f"{ONE}actions: [{{target: it}}]\n", "action 1: `call` must name a method"),
        (f"{ONE}actions: [{{target: it, method: total}}]\n", "action 1: `method` is now called `call`"),
        (f"{ONE}actions: [{{target: it, action: total, args: []}}]\n", "`action` names a file that has the call, so args can't be given too"),
        (f"{ONE}actions: [{{target: it, action: 3}}]\n", "`action` must name an action file"),
        (f"{ONE}actions: [{{target: it, call: total, 1: x}}]\n", "unknown keys 1; this has `target`, `call` and `args`"),
        (f"{ONE}actions: [{{target: it, call: _secret}}]\n", "'_secret' is private"),
        (f"{ONE}actions: [{{target: it, call: add, args: {{n: !env SAMPLE_NAME}}}}]\n", "action 1 (args.n): environment variable SAMPLE_NAME is not set"),
        (f"{ONE}actions: [{{target: it, action: run-loop}}]\n", "run-loop.yaml (args.abort): the scenario has no component 'abort'; it has it"),
        ("components: {it: !ref loop}\n", "loop.yaml (config.tools[0].config.event): the scenario has no component 'abort'"),
        (f"components: {{a: {part('a', 'a: !id a')}}}\n", "components use each other in a cycle: a -> a"),
        (f"components: {{x: !ref clock, a: {part('a', f'n: {part("n", "b: !id b")}')}, b: {part('b', 'a: !id a')}}}\n", "in a cycle: a -> b -> a"),
    ],
)
def test_mistakes_exit_2_before_anything_is_recorded(project: Path, otter: Otter, text: str, message: str) -> None:
    result = run(project, otter, text)
    assert result.code == 2 and message in result.err, result.err
    assert run_files(project) == []


def test_an_action_file_cannot_say_what_to_act_on(project: Path, otter: Otter) -> None:
    write(project, "actions/a.yaml", "target: it\ncall: total\n")
    result = run(project, otter, f"{ONE}actions: [{{target: it, action: a}}]\n")
    assert result.code == 2 and "a.yaml: unknown keys target; this has `call` and `args`" in result.err


def test_an_instance_of_the_wrong_type(project: Path, otter: Otter) -> None:
    text = "components: {loop: !ref loop, abort: !component {factory: asyncio:Event}}\nactions: [{target: loop, call: run, args: {abort: !ref clock}}]\n"
    result = run(project, otter, text)
    assert result.code == 2 and "abort: Input should be an instance of Event" in result.err
    assert only_run(project)[-1]["status"] == "error" and closed() == ["clock"]


# --- Plain containers, which checking arguments copies ---------------------------------------


def use_log(project: Path, otter: Otter, *calls: str) -> Result:
    actions = "".join(f"  - {{target: it, {call}}}\n" for call in calls)
    return run(project, otter, f"components:\n  log: !ref log\n  it: {part('it', 'log: !id log')}\nactions:\n{actions}")


def test_a_list_is_passed_as_itself(project: Path, otter: Otter) -> None:
    result = use_log(
        project,
        otter,
        "call: write, args: [!id log, one]",
        "call: write_all, args: [!id log, !id log]",
        "call: count, args: [!id log]",  # an Iterable
        "call: uses_it, args: [log, !id log]",
    )
    assert result.values == [1, [2, 3], 3, True], result.err


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("call: join, args: [[!id log]]", "s.yaml, action 1: logs: 'log' is a list inside another value, where it would be copied"),
        ("call: freeze, args: [!id log]", "s.yaml, action 1: log: 'log' is a list that would be converted"),
    ],
)
def test_a_list_that_would_be_copied_is_refused(project: Path, otter: Otter, call: str, message: str) -> None:
    result = use_log(project, otter, call)
    assert result.code == 2 and message in result.err, result.err


def test_containers_without_an_id_are_checked_as_any_value(project: Path, otter: Otter) -> None:
    result = use_log(project, otter, "call: join, args: [[!ref log]]", "call: write_all, args: [!ref log]")
    assert result.values == [1, [1]], result.err


# --- Run files -----------------------------------------------------------------------------


def test_a_rerun_wires_it_the_same_from_the_run_file_alone(project: Path, otter: Otter) -> None:
    write(project, "actions/mark.yaml", "call: mark\nargs: [!id clock]\n")
    text = (
        f"components:\n  it: {part('it', 'c: !id clock')}\n  clock: !ref clock\n"
        "actions:\n  - {target: it, action: mark}\n  - {target: it, call: uses_it, args: [c, !id clock]}\n  - {target: clock, action: mark}\n"
    )
    result = run(project, otter, text)
    assert result.values == [1, True, 2], result.err
    (first,) = run_files(project)
    assert json.dumps(lines(first)[1]).count('"name": "clock"') == 1
    for folder in ("components", "actions", "scenarios"):
        shutil.rmtree(project / "local" / folder)
    again = otter("rerun", run_id(first))
    assert again.values == result.values, again.err
    (second,) = set(run_files(project)) - {first}
    assert lines(second)[1] == lines(first)[1]
