"""Components with an id: one instance in a run, however it is reached."""

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from support import Otter, Result, lines, only_run, run_files

PART = "sample_things:Part"


def part(name: str, uses: str = "", id: str = "") -> str:
    """A Part as a YAML mapping in flow style."""
    return f"{{{f'id: {id}, ' if id else ''}component: {PART}, config: {{name: {name}, uses: {{{uses}}}}}}}"


def built() -> list[str]:
    return list(sys.modules["sample_things"].BUILT)


def closed() -> list[str]:
    return list(sys.modules["sample_things"].CLOSED)


def write(project: Path, name: str, text: str) -> None:
    path = project / "local" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


# --- What is shared ------------------------------------------------------------------------


def test_a_tool_stops_the_loop_that_calls_it(project: Path, otter: Otter) -> None:
    """The event is built for the tool, and the action is given the same one."""
    result = otter("run", "loop", "-a", "run-loop")
    assert result.code == 0 and result.values == ["turn 1", "turn 2", "aborted"], result.err
    _, component, action, *_ = only_run(project)
    assert component["config"]["tools"][0]["!component"]["config"]["event"] == {
        "!component": {"id": "abort", "component": "asyncio:Event", "config": {}}
    }
    assert action["args"] == {"abort": {"!shared": "abort"}}


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("!ref clock", "!ref clock", True),
        ("!ref clock", "!shared clock", True),
        ("!shared clock", "!ref clock", True),  # used before the place that has the id
        ("!ref ./clock.yaml", "!ref clock", True),
        ("!ref counter", "!ref counter", False),  # no id
        (f"!component {part('x', id='x')}", "!shared x", True),
        (f"!component {part('x', id='x')}", f"!component {part('x', id='y')}", False),
        (f"!component {part('a', uses='c: !ref clock')}", f"!component {part('b', uses='c: !ref clock')}", False),
    ],
)
def test_one_instance_for_an_id(project: Path, otter: Otter, first: str, second: str, same: bool) -> None:
    write(project, "components/p.yaml", f"component: {PART}\nconfig: {{uses: {{a: {first}, b: {second}}}}}\n")
    write(project, "actions/same.yaml", "method: same\nargs: [a, b]\n")
    result = otter("run", "p", "-a", "same")
    assert result.values == [same], result.err
    assert built().count("clock") <= 1


def test_a_file_used_twice_shares_what_has_an_id_inside_it(project: Path, otter: Otter) -> None:
    write(project, "components/inner.yaml", f"component: {PART}\nconfig: {{name: inner, uses: {{x: !component {part('x', id='x')}}}}}\n")
    write(project, "components/p.yaml", f"component: {PART}\nconfig: {{uses: {{a: !ref inner, b: !ref inner}}}}\n")
    assert otter("run", "p").code == 0
    assert built() == ["x", "inner", "inner", "part"]
    uses = only_run(project)[1]["config"]["uses"]
    assert uses["b"]["!component"]["config"]["uses"] == {"x": {"!shared": "x"}}


def test_actions_share_across_files_scenarios_and_repeats(project: Path, otter: Otter) -> None:
    write(project, "components/p.yaml", f"component: {PART}\n")
    write(project, "actions/mark.yaml", "method: mark\nargs: [!ref clock]\n")  # needs nothing from the component
    write(project, "actions/inline.yaml", f"method: mark\nargs: [!component {part('y', id='y')}]\n")
    write(project, "scenarios/s.yaml", "actions: [mark, {method: mark, args: {other: !shared clock}}, inline]\n")
    result = otter("run", "p", "-s", "s", "-a", "mark", "-a", "inline")
    assert result.values == [1, 2, 1, 3, 2], result.err
    assert built() == ["clock", "y", "part"] and closed() == ["part", "y", "clock"]


@pytest.mark.parametrize("given", ["!shared p", "!ref p"])
def test_an_action_can_be_given_the_main_component(project: Path, otter: Otter, given: str) -> None:
    write(project, "components/p.yaml", f"id: p\ncomponent: {PART}\n")
    write(project, "actions/me.yaml", f"method: is_me\nargs: [{given}]\n")
    assert otter("run", "p", "-a", "me").values == [True]
    assert closed() == ["part"]
    recorded = only_run(project)
    assert recorded[1]["id"] == "p" and recorded[2]["args"] == [{"!shared": "p"}]


def test_secrets_in_a_shared_component(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAMPLE_NAME", "key-1234567890")
    write(project, "components/p.yaml", f"id: p\ncomponent: {PART}\nconfig: {{name: !secret SAMPLE_NAME}}\n")
    assert otter("run", "p").code == 0
    assert "key-1234567890" not in run_files(project)[0].read_text()


# --- Building and closing ------------------------------------------------------------------


def test_built_after_what_they_need_and_closed_in_reverse(project: Path, otter: Otter) -> None:
    write(
        project,
        "components/p.yaml",
        f"id: main\ncomponent: {PART}\nconfig: {{name: main, uses: {{b: !component {part('b', uses='a: !shared a', id='b')}}}}}\n",
    )
    needs_main = f"!component {part('after', uses='m: !shared main, d: !shared deep', id='after')}"
    fresh = f"!component {part('fresh', uses='a: !shared a')}"
    write(
        project,
        "scenarios/s.yaml",
        "actions:\n"
        f"  - {{method: is_me, args: [{fresh}]}}\n"
        f"  - {{method: is_me, args: [{needs_main}]}}\n"
        f"  - {{method: is_me, args: [!component {part('a', id='a')}]}}\n"
        f"  - {{method: is_me, args: [!component {part('deep', uses='x: !shared after2', id='deep')}]}}\n"
        f"  - {{method: is_me, args: [!component {part('after2', uses='m: !shared main', id='after2')}]}}\n",
    )
    assert otter("run", "p", "-s", "s").code == 0
    assert built() == ["a", "b", "main", "after2", "deep", "after", "fresh"]
    assert closed() == ["fresh", "after", "deep", "after2", "main", "b", "a"]


def test_closed_when_an_action_raises(project: Path, otter: Otter) -> None:
    write(project, "components/p.yaml", f"component: {PART}\nconfig: {{uses: {{c: !ref clock}}}}\n")
    write(project, "actions/bad.yaml", "method: same\nargs: [c, nothing]\n")
    result = otter("run", "p", "-a", "bad")
    assert result.code == 1 and "KeyError" in result.err
    assert closed() == ["part", "clock"]


def test_a_shared_component_that_raises_while_it_is_built(project: Path, otter: Otter) -> None:
    bad = "!component {id: bad, component: sample_things:broken, config: {reason: no luck}}"
    write(project, "components/p.yaml", f"component: {PART}\nconfig: {{uses: {{c: !ref clock, bad: {bad}}}}}\n")
    result = otter("run", "p")
    assert result.code == 1 and "error building bad: RuntimeError: no luck" in result.err
    assert built() == closed() == ["clock"]
    *_, error, end = only_run(project)
    assert (error["during"], error["action"], error["id"]) == ("build", None, "bad") and end["status"] == "error"


def test_a_shared_component_that_raises_while_it_is_closed(project: Path, otter: Otter) -> None:
    uses = f"c: !ref clock, u: !component {part('unclosable', id='u')}"
    write(project, "components/p.yaml", f"component: {PART}\nconfig: {{uses: {{{uses}}}}}\n")
    result = otter("run", "p")
    assert result.code == 1 and "error closing u: OSError: cannot close" in result.err
    assert closed() == ["part", "unclosable", "clock"]  # the others are still closed
    assert only_run(project)[-2]["id"] == "u"


# --- Mistakes ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("component", "message"),
    [
        (f"component: {PART}\nconfig: {{uses: {{a: !shared nope}}}}\n", "p.yaml (config.uses.a): no component in this run has the id 'nope'"),
        (f"id: p\ncomponent: {PART}\nconfig: {{uses: {{a: !shared nope}}}}\n", "has the id 'nope' (it has p)"),
        (f"component: {PART}\nconfig: {{uses: {{a: !shared clock}}}}\n", "; local/components/clock.yaml does: use !ref clock"),
        (
            f"component: {PART}\nconfig: {{uses: {{a: !component {part('x', id='x')}, b: !component {part('x', id='x')}}}}}\n",
            "p.yaml (config.uses.b): the id 'x' is already given to a component in local/components/p.yaml (config.uses.a); "
            "to use that one here, write !shared x",
        ),
        (f"component: {PART}\nconfig: {{uses: {{a: !ref clock, b: !component {part('x', id='clock')}}}}}\n", "the id 'clock' is already given"),
        (f"component: {PART}\nconfig: {{uses: {{a: !component {part('x', uses=f'b: !component {part("y", id="x")}', id='x')}}}}}\n", "the id 'x' is already given"),
        (f"id: p\ncomponent: {PART}\nconfig: {{uses: {{a: !shared p}}}}\n", "in a cycle: p -> p"),
        (
            f"component: {PART}\nconfig: {{uses: {{a: !component {part('a', uses='b: !shared b', id='a')}, "
            f"b: !component {part('b', uses=f'c: !component {part("c", uses="a: !shared a")}', id='b')}}}}}\n",
            "in a cycle: a -> b -> a",
        ),
        (f"id: p\ncomponent: {PART}\nconfig: {{uses: {{a: !ref p}}}}\n", "components refer to each other in a cycle"),
        (f"id: a b\ncomponent: {PART}\n", "`id` must be text made of letters, digits, - and _"),
        (f"id: 7\ncomponent: {PART}\n", "`id` must be text"),
        (f"component: {PART}\nconfig: {{uses: {{a: !component {{id: x, component: {PART}, config: {{nam: x}}}}}}}}\n", "has no parameter 'nam'"),
    ],
)
def test_mistakes_exit_2_before_anything_is_recorded(project: Path, otter: Otter, component: str, message: str) -> None:
    write(project, "components/p.yaml", component)
    result = otter("run", "p")
    assert result.code == 2 and message in result.err, result.err
    assert run_files(project) == []


def test_an_action_whose_id_the_run_does_not_have(project: Path, otter: Otter) -> None:
    result = otter("run", "counter", "-a", "run-loop")
    assert result.code == 2 and "run-loop.yaml (args.abort): no component in this run has the id 'abort'" in result.err


def test_an_instance_of_the_wrong_type(project: Path, otter: Otter) -> None:
    write(project, "actions/wrong.yaml", "method: run\nargs: {abort: !ref clock}\n")
    result = otter("run", "loop", "-a", "wrong")
    assert result.code == 2 and "abort: Input should be an instance of Event" in result.err
    assert only_run(project)[-1]["status"] == "error" and closed() == ["clock"]


# --- Plain containers, which checking arguments copies ---------------------------------------


def use_log(project: Path, otter: Otter, *calls: str) -> Result:
    write(project, "components/p.yaml", f"component: {PART}\nconfig: {{uses: {{log: !ref log}}}}\n")
    write(project, "scenarios/s.yaml", "actions:\n" + "".join(f"  - {call}\n" for call in calls))
    return otter("run", "p", "-s", "s")


def test_a_list_is_passed_as_itself(project: Path, otter: Otter) -> None:
    result = use_log(
        project,
        otter,
        "{method: write, args: [!shared log, one]}",
        "{method: write_all, args: [!shared log, !ref log]}",
        "{method: count, args: [!shared log]}",  # an Iterable
        "{method: uses_it, args: [log, !shared log]}",
    )
    assert result.values == [1, [2, 3], 3, True], result.err


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("{method: join, args: [[!shared log]]}", "s.yaml, action 1: logs: 'log' is a list inside another value, where it would be copied"),
        ("{method: freeze, args: [!shared log]}", "s.yaml, action 1: log: 'log' is a list that would be converted"),
    ],
)
def test_a_list_that_would_be_copied_is_refused(project: Path, otter: Otter, call: str, message: str) -> None:
    result = use_log(project, otter, call)
    assert result.code == 2 and message in result.err, result.err


def test_without_an_id_containers_are_checked_as_before(project: Path, otter: Otter) -> None:
    write(project, "components/p.yaml", f"component: {PART}\n")
    write(project, "actions/join.yaml", "method: join\nargs: [[!component {component: builtins:list}]]\n")
    write(project, "actions/all.yaml", "method: write_all\nargs: [!component {component: builtins:list}]\n")
    assert otter("run", "p", "-a", "join", "-a", "all").values == [1, [1]]


# --- Run files -----------------------------------------------------------------------------


def starting(recorded: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [line for line in recorded if line["kind"] in {"component", "action"}]


def test_a_rerun_shares_again_from_the_run_file_alone(project: Path, otter: Otter) -> None:
    write(project, "components/p.yaml", f"id: p\ncomponent: {PART}\nconfig: {{uses: {{b: !component {part('b', uses='c: !shared clock', id='b')}}}}}\n")
    write(project, "actions/a.yaml", "method: mark\nargs: [!ref clock]\n")
    write(project, "actions/b.yaml", "method: uses_it\nargs: [b, !shared b]\n")
    write(project, "actions/me.yaml", "method: is_me\nargs: [!shared p]\n")
    first_result = otter("run", "p", "-a", "a", "-a", "b", "-a", "me", "-a", "a")
    assert first_result.values == [1, True, True, 2], first_result.err
    (first,) = run_files(project)
    text = json.dumps(starting(lines(first)))
    assert text.count('"id": "clock"') == text.count('"id": "b"') == text.count('"id": "p"') == 1
    for folder in ("components", "actions"):
        shutil.rmtree(project / "local" / folder)
    again = otter("rerun", first.stem)
    assert again.values == first_result.values, again.err
    (second,) = set(run_files(project)) - {first}
    assert starting(lines(second)) == starting(lines(first))


def test_clean_knows_files_with_an_id(project: Path, otter: Otter) -> None:
    assert "would remove: local/components/clock.yaml" in otter("clean", "--dry-run").out
