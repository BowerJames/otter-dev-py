"""A run: build a component once, apply actions to it in order, and record what happens.

1. Load the component and every action, a scenario's first, following every tag (otter_dev.files,
   .components, .scenarios).
2. Check: import every factory, match configs to parameters, validate arguments without
   components. Mistakes stop here (InvalidInput), before anything is recorded.
3. Record the starting conditions: the run, the component and the actions, written out in full.
4. Build the component, bottom-up, and around it every component with an id, each after those it
   needs. Match every action to the built instance.
5. Apply the actions in order, observing what each call returns (otter_dev.observe). Components
   in an action's arguments, unless they have an id, are built just before it and closed after it.
6. Close the instances from 4, newest first, whatever happened.

From 4 to 6, what is logged through Python's `logging` is recorded too, in order (otter_dev.logs).

The project's exceptions are observations: recorded, and the run stops with status error. An
input that turns out not to fit (a built instance of the wrong type, an action the instance
doesn't have) is recorded too, then raised as InvalidInput.

A rerun differs only in step 1: the component and actions come from a run file's starting
conditions instead of from files. `!secret`s are read from the environment again, since only their
names were recorded; `!env`s are the values recorded.
"""

import asyncio
import logging
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, JsonValue

from otter_dev import actions as actions_module
from otter_dev.components import (
    ComponentNode,
    Components,
    build,
    check,
    close,
    close_all,
    link,
    load_component,
    parse_component,
    to_record,
)
from otter_dev.errors import InvalidInput, ProjectRaised, qualified_name
from otter_dev.files import read_tags
from otter_dev.logs import LogLevel, capture, describe
from otter_dev.observe import observe
from otter_dev.records import (
    ActionRecord,
    ActionResult,
    ActionStarted,
    ComponentRecord,
    Failure,
    Item,
    Logged,
    RunEnded,
    RunStarted,
    Status,
)
from otter_dev.runs import RunFile, find_run, read_start
from otter_dev.scenarios import load_scenario
from otter_dev.settings import Root, display_path
from otter_dev.values import to_json

__all__ = ["Outcome", "Plan", "plan", "plan_rerun", "run"]


@dataclass(frozen=True)
class Plan:
    """A loaded and checked run: the component and the actions, nothing built yet."""

    component: ComponentNode
    actions: list[actions_module.Action]
    order: list[ComponentNode]
    """What to build for the whole run, in order: the component, and every one with an id."""


@dataclass(frozen=True)
class Outcome:
    status: Status
    failure: Failure | None
    path: Path | None


def plan(component: str, actions: Sequence[str], *, scenario: str | None = None, root: Root, cwd: Path) -> Plan:
    """Steps 1 and 2: load and check everything. The scenario's actions come before `actions`.
    Raises InvalidInput, or ProjectRaised if importing a factory's module raised."""
    components = Components(root.components)
    node = load_component(component, components=components, cwd=cwd)
    loaded: list[actions_module.Action] = []
    if scenario is not None:
        loaded += load_scenario(
            scenario, scenarios=root.scenarios, actions=root.actions, components=components, cwd=cwd
        )
    loaded += [
        actions_module.load_action(each, actions=root.actions, components=components, relative_to=cwd)
        for each in actions
    ]
    return _checked(node, loaded, components)


def plan_rerun(run_id: str, *, root: Root) -> Plan:
    """Steps 1 and 2 for a recorded run, named by its id or the start of it. Raises as `plan` does."""
    stored = find_run(root.runs, run_id)
    component, actions = read_start(stored)
    origin = str(display_path(stored.path))
    components = Components(root.components)
    node = parse_component(
        {"id": component.id, "component": component.component, "config": read_tags(component.config, origin)},
        origin=origin,
        here=root.runs,
        components=components,
    )
    loaded = [
        actions_module.parse_action(
            {"method": action.method, "args": read_tags(action.args, origin)},
            name=None,
            origin=f"{origin}, action {action.action}",
            here=root.runs,
            components=components,
        )
        for action in actions
    ]
    return _checked(node, loaded, components)


def _checked(node: ComponentNode, loaded: list[actions_module.Action], components: Components) -> Plan:
    order = link(components, node)
    check(node)
    for action in loaded:
        actions_module.check(action)
    return Plan(component=node, actions=loaded, order=order)


async def run(
    checked: Plan,
    *,
    runs: Path | None,
    echo: Callable[[BaseModel], None],
    on_value: Callable[[JsonValue, str | None], None],
    on_action: Callable[[int, actions_module.Action], None],
    on_start: Callable[[Path], None],
    log_level: LogLevel | None = None,
) -> Outcome:
    """Steps 3 to 6. `runs` is the folder to record in (None: not recorded). `echo` receives every
    line, `on_value` each item and each result that isn't None, `on_action` each action as it
    starts, and `on_start` the run file's path once it exists. `log_level` sets the root logger's."""
    file = RunFile(runs, echo)
    status: Status = "ok"
    message: str | None = None
    failure: Failure | None = None

    current: int | None = None

    def on_record(record: logging.LogRecord) -> None:
        text, error = describe(record)
        at = datetime.fromtimestamp(record.created, UTC)
        file.write(
            Logged(action=current, at=at, level=record.levelname, logger=record.name, message=text, traceback=error)
        )

    def other(node: ComponentNode) -> str | None:
        return None if node is checked.component else node.id

    def fail(found: Failure) -> None:
        nonlocal status, message, failure
        file.write(found)
        status, message = "error", f"{found.type}: {found.message}"
        failure = failure or found

    try:
        file.write(RunStarted(id=file.id, started_at=datetime.now(UTC), actions=len(checked.actions)))
        if file.path is not None:
            on_start(file.path)
        ids: set[str] = set()
        record = to_record(checked.component, ids)
        file.write(
            ComponentRecord(
                component=checked.component.target, config=_object(record["config"]), id=checked.component.id
            )
        )
        for number, action in enumerate(checked.actions, start=1):
            written = actions_module.to_record(action, ids)
            args = written["args"]
            assert isinstance(args, dict | list)
            file.write(ActionRecord(action=number, method=action.method, args=args))

        with capture(on_record, level=log_level):
            built: list[tuple[ComponentNode, object]] = []
            shared: dict[int, object] = {}
            try:
                for node in checked.order:
                    started = time.perf_counter()
                    try:
                        made = await build(node, shared)
                    except (ProjectRaised, InvalidInput) as exc:
                        fail(_failure("build", None, exc, started, id=other(node)))
                        if isinstance(exc, InvalidInput):
                            raise
                        return Outcome(status=status, failure=failure, path=file.path)
                    built.append((node, made))
                    if node.id is not None:
                        shared[id(node)] = made
                instance = next(made for node, made in built if node is checked.component)
                calls = []
                for number, action in enumerate(checked.actions, start=1):
                    started = time.perf_counter()
                    try:
                        calls.append(actions_module.prepare(instance, action))
                    except (ProjectRaised, InvalidInput) as exc:
                        fail(_failure("action", number, exc, started))
                        if isinstance(exc, InvalidInput):
                            raise
                        return Outcome(status=status, failure=failure, path=file.path)
                for number, call in enumerate(calls, start=1):
                    on_action(number, call.action)
                    current = number
                    found = await _apply(number, call, shared, file.write, on_value)
                    if found is not None:
                        fail(found)
                        if found.type == qualified_name(InvalidInput):
                            raise InvalidInput(found.message)
                        break
            finally:
                current = None
                for node, made in reversed(built):
                    started = time.perf_counter()
                    try:
                        await close(made)
                    except ProjectRaised as exc:
                        fail(_failure("close", None, exc, started, id=other(node)))
            return Outcome(status=status, failure=failure, path=file.path)
    except (KeyboardInterrupt, asyncio.CancelledError):
        status, message = "interrupted", None
        raise
    except InvalidInput as exc:
        status, message = "error", str(exc)
        raise
    except BaseException as exc:
        status, message = "error", f"otter-dev crashed: {qualified_name(type(exc))}: {exc}"
        raise
    finally:
        file.write(RunEnded(status=status, error=message, ended_at=datetime.now(UTC)))
        file.close()


async def _apply(
    number: int,
    call: actions_module.Call,
    shared: Mapping[int, object],
    write: Callable[[BaseModel], None],
    on_value: Callable[[JsonValue, str | None], None],
) -> Failure | None:
    """Apply one action and record what it does. Returns its failure, if it failed."""
    write(ActionStarted(action=number, at=datetime.now(UTC)))
    started = time.perf_counter()
    items = 0

    def on_item(item: object) -> None:
        nonlocal items
        items += 1
        value, text = to_json(item)
        write(Item(action=number, at=datetime.now(UTC), value=value, repr=text))
        on_value(value, text)

    instances: list[object] = []
    try:
        returned, instances = await actions_module.invoke(call, shared)
        result = await observe(returned, on_item)
    except (ProjectRaised, InvalidInput) as exc:
        await close_all(instances)
        return _failure("action", number, exc, started)
    except BaseException:
        await close_all(instances)
        raise
    for instance in reversed(instances):
        try:
            await close(instance)
        except ProjectRaised as exc:
            return _failure("close", number, exc, started)
    value, text = to_json(result)
    write(ActionResult(action=number, value=value, repr=text, items=items, duration_seconds=_since(started)))
    if result is not None:
        on_value(value, text)
    return None


def _failure(
    during: Literal["build", "action", "close"],
    action: int | None,
    exc: ProjectRaised | InvalidInput,
    started: float,
    *,
    id: str | None = None,
) -> Failure:
    if isinstance(exc, InvalidInput):
        return Failure(
            during=during,
            action=action,
            id=id,
            type=qualified_name(InvalidInput),
            message=str(exc),
            duration_seconds=_since(started),
        )
    error = exc.error
    return Failure(
        during=during,
        action=action,
        id=id,
        type=qualified_name(type(error)),
        message=str(error),
        traceback="".join(traceback.format_exception(error)),
        duration_seconds=_since(started),
    )


def _since(started: float) -> float:
    return round(time.perf_counter() - started, 6)


def _object(value: JsonValue) -> dict[str, JsonValue]:
    assert isinstance(value, dict)
    return value
