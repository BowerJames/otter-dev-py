"""A run: build a scenario's components, take its actions in order, and record what happens.

1. Load the scenario, following every reference and tag (otter_dev.scenarios).
2. Check: import every factory, match configs to parameters, validate arguments without
   components. Mistakes stop here (InvalidInput), before anything is recorded.
3. Record the scenario, written out in full.
4. Build its components, each after those it uses. Match every action to the component it acts on.
5. Take the actions in order, observing what each call returns (otter_dev.observe). Components
   created in an action's arguments are built just before it and closed after it.
6. Close the components from 4, newest first, whatever happened.

From 4 to 6, what is logged through Python's `logging` is recorded too, in order (otter_dev.logs).

The project's exceptions are observations: recorded, and the run stops with status error. An
input that turns out not to fit (a built instance of the wrong type, an action the component
doesn't have) is recorded too, then raised as InvalidInput.

A rerun differs only in step 1: the scenario comes from a run file, and the new run records
that run's id. `!secret`s are read from the environment again, since only their names were recorded;
`!env`s are the values recorded.
"""

import asyncio
import logging
import time
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, JsonValue

from otter_dev import actions as actions_module
from otter_dev.components import build, close, close_all
from otter_dev.errors import InvalidInput, ProjectRaised, qualified_name
from otter_dev.files import read_tags
from otter_dev.logs import LogLevel, capture, describe
from otter_dev.observe import observe
from otter_dev.records import ActionResult, ActionStarted, Failure, Item, Logged, RunEnded, Status
from otter_dev.runs import RunFile, find_run, read_scenario
from otter_dev.scenarios import Scenario, check_scenario, load_scenario, parse_scenario, to_record
from otter_dev.settings import Root, display_path
from otter_dev.values import to_json

__all__ = ["Outcome", "plan", "plan_rerun", "run"]


@dataclass(frozen=True)
class Outcome:
    status: Status
    failure: Failure | None
    path: Path | None


def plan(target: str, *, replace: Mapping[str, str], root: Root, cwd: Path) -> Scenario:
    """Steps 1 and 2: load and check everything. `replace` is as for `load_scenario`. Raises
    InvalidInput, or ProjectRaised if importing a factory's module raised."""
    scenario = load_scenario(target, replace=replace, root=root, cwd=cwd)
    check_scenario(scenario)
    return scenario


def plan_rerun(run_id: str, *, root: Root) -> Scenario:
    """Steps 1 and 2 for a recorded run, named by its id or the start of it. Raises as `plan` does."""
    stored = find_run(root.runs, run_id)
    record = read_scenario(stored)
    origin = str(display_path(stored.path))
    actions: list[JsonValue] = [action.model_dump() for action in record.actions]
    scenario = parse_scenario(
        {"components": read_tags(record.components, origin), "actions": read_tags(actions, origin)},
        name=stored.started.scenario or "run",
        origin=origin,
        here=root.runs,
        root=root,
        replaced=stored.started.set,
        rerun_of=stored.started.id,
    )
    check_scenario(scenario)
    return scenario


async def run(
    scenario: Scenario,
    *,
    runs: Path | None,
    echo: Callable[[BaseModel], None],
    on_value: Callable[[JsonValue, str | None], None],
    on_action: Callable[[int, actions_module.Action], None],
    on_start: Callable[[Path], None],
    log_level: LogLevel | None = None,
) -> Outcome:
    """Steps 3 to 6, for a checked scenario. `runs` is the folder to record in (None: not recorded).
    `echo` receives every line, `on_value` each item and each result that isn't None, `on_action`
    each action as it starts, and `on_start` the run file's path once it exists. `log_level` sets the
    root logger's."""
    file = RunFile(runs, echo, scenario=scenario.name, replaced=scenario.replaced, rerun_of=scenario.rerun_of)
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

    def fail(found: Failure) -> None:
        nonlocal status, message, failure
        file.write(found)
        status, message = "error", f"{found.type}: {found.message}"
        failure = failure or found

    def outcome() -> Outcome:
        return Outcome(status=status, failure=failure, path=file.path)

    try:
        if file.path is not None:
            on_start(file.path)
        file.write(to_record(scenario))

        with capture(on_record, level=log_level):
            built: dict[str, object] = {}
            try:
                for id, node in scenario.components.items():
                    started = time.perf_counter()
                    try:
                        built[id] = await build(node, built)
                    except (ProjectRaised, InvalidInput) as exc:
                        fail(_failure("build", None, exc, started, id=id))
                        if isinstance(exc, InvalidInput):
                            raise
                        return outcome()
                calls = []
                for number, action in enumerate(scenario.actions, start=1):
                    started = time.perf_counter()
                    try:
                        calls.append(actions_module.prepare(built[action.target], action))
                    except (ProjectRaised, InvalidInput) as exc:
                        fail(_failure("action", number, exc, started))
                        if isinstance(exc, InvalidInput):
                            raise
                        return outcome()
                for number, call in enumerate(calls, start=1):
                    on_action(number, call.action)
                    current = number
                    found = await _apply(number, call, built, file.write, on_value)
                    if found is not None:
                        fail(found)
                        if found.type == qualified_name(InvalidInput):
                            raise InvalidInput(found.message)
                        break
            finally:
                current = None
                for id, instance in reversed(built.items()):
                    started = time.perf_counter()
                    try:
                        await close(instance)
                    except ProjectRaised as exc:
                        fail(_failure("close", None, exc, started, id=id))
            return outcome()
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
    by_id: Mapping[str, object],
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
        returned, instances = await actions_module.invoke(call, by_id)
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
