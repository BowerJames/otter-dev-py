"""Scenarios: what a run is. The components, how they are wired together, and the actions to take.

    # <root>/scenarios/stop-a-loop.yaml
    components:                          # each by its id
      abort: !component {factory: asyncio:Event}
      agent: !component
        factory: mypackage.agent:agent
        config:
          model: !ref scripted:calls-stop                  # from a component file
          tools:
            - !component {factory: scratch.tools:stop_tool, config: {event: !id abort}}
    actions:                             # in order; may be left out
      - {target: agent, call: run, args: {abort: !id abort}}
      - {target: abort, call: is_set}

A component here is created once, and `!id` uses it wherever it is written. Ids come only from the
scenario, so everything that is shared can be seen in it. A component created inside a config has no
id, and nothing else can use it.

A run file holds the scenario in this same form, with nothing left in other files, so a rerun parses
it as a file is parsed.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from os.path import normpath
from pathlib import Path

from pydantic import JsonValue

from otter_dev import actions as actions_module
from otter_dev.actions import Action, parse_action
from otter_dev.components import ComponentNode, check, check_set, ids_in, load_component, plain, resolve
from otter_dev.errors import InvalidInput
from otter_dev.files import SUFFIXES, Inline, Ref, is_id, locate, read_file, read_tags
from otter_dev.records import ScenarioRecord
from otter_dev.runs import StoredRun, read_scenario
from otter_dev.settings import Root, display_path

__all__ = [
    "Scenario",
    "check_scenario",
    "find_scenarios",
    "is_scenario",
    "load_recorded",
    "load_scenario",
    "parse_scenario",
    "to_record",
]

_KEYS = {"components", "actions"}


@dataclass(frozen=True)
class Scenario:
    """A scenario as loaded, with nothing imported or built yet."""

    name: str
    components: dict[str, ComponentNode]
    """By id, in the order to build them: each after those it uses."""
    actions: list[Action]
    replaced: dict[str, str] = field(default_factory=dict)
    """The components given in place of the scenario's own, and what named their files."""
    rerun_of: str | None = None
    """The id of the run it was loaded from, if it was."""


def is_scenario(data: dict[str, object]) -> bool:
    """Whether `data`, as read from a file, is written as a scenario. Its components and actions
    aren't looked into, so it may still not load."""
    components = data.get("components")
    return (
        set(data) <= _KEYS
        and isinstance(components, dict)
        and len(components) > 0
        and all(isinstance(value, Inline | Ref) for value in components.values())
        and isinstance(data.get("actions"), list | None)
    )


def load_scenario(target: str, *, replace: Mapping[str, str], root: Root, cwd: Path) -> Scenario:
    """The scenario `target` names: a reference below the root's scenarios/ or a path (from `cwd`).
    `replace` gives component files to use in place of some of its components, by id; they are named
    in the same way."""
    path = locate(target, folder=root.scenarios, relative_to=cwd, what="scenario")
    data = read_file(path)
    replacements = {}
    for name, file in replace.items():
        try:
            replacements[name] = load_component(file, components=root.components, relative_to=cwd)
        except InvalidInput as exc:
            raise InvalidInput(f"--set {name}: {exc}") from exc
    return parse_scenario(
        data,
        name=_name(path, root.scenarios),
        origin=str(display_path(path)),
        file=path,
        root=root,
        replacements=replacements,
        replaced=replace,
    )


def load_recorded(run: StoredRun, *, root: Root) -> Scenario:
    """The scenario that `run` ran, from its run file alone."""
    record = read_scenario(run)
    origin = str(display_path(run.path))
    actions: list[JsonValue] = [action.model_dump() for action in record.actions]
    return parse_scenario(
        {"components": read_tags(record.components, origin), "actions": read_tags(actions, origin)},
        name=run.started.scenario or "run",
        origin=origin,
        file=run.path,
        root=root,
        replaced=run.started.set,
        rerun_of=run.started.id,
    )


def find_scenarios(root: Root) -> list[tuple[str, Path]]:
    """Every file in the root's scenarios/ that could be a scenario, with its name, in order. They
    aren't read. Two files that differ only in their suffix have the same name."""
    found = [
        directory / name
        for directory, _, names in root.scenarios.walk()
        for name in names
        if Path(name).suffix.lower() in SUFFIXES
    ]
    return sorted((_name(path, root.scenarios), path) for path in found)


def _name(path: Path, folder: Path) -> str:
    """What to call the scenario at `path`: its reference, if it is below `folder`."""
    try:
        return ":".join(Path(normpath(path)).relative_to(normpath(folder)).with_suffix("").parts)
    except ValueError:
        return path.stem


def parse_scenario(
    data: Mapping[str, object],
    *,
    name: str,
    origin: str,
    file: Path,
    root: Root,
    replacements: Mapping[str, ComponentNode] = {},
    replaced: Mapping[str, str] = {},
    rerun_of: str | None = None,
) -> Scenario:
    """The scenario written as `data`, with its tags followed. `file` is what it is written in: paths
    are relative to its folder. `origin` says where it is, for error messages."""
    if unknown := sorted(set(data) - _KEYS):
        raise InvalidInput(f"{origin}: unknown keys {', '.join(unknown)}; a scenario has `components` and `actions`")
    written = data.get("components")
    if not isinstance(written, dict) or not written:
        raise InvalidInput(f"{origin}: `components` must be a mapping of at least one id to a component")
    entries = data.get("actions")
    if not isinstance(entries, list | None):
        raise InvalidInput(f"{origin}: `actions` must be a list")
    if missing := sorted(set(replacements) - set(written)):
        raise InvalidInput(f"--set {missing[0]}: {origin} has no component {missing[0]!r}; it has {_listing(written)}")
    components: dict[str, ComponentNode] = {}
    for id, value in written.items():
        where = f"components.{id}"
        if not is_id(id):
            raise InvalidInput(f"{origin}: {id!r} is not an id: use text made of letters, digits, - and _ (in quotes if YAML reads it as something else)")
        if id in replacements:
            components[id] = replacements[id]
            continue
        if not isinstance(value, Inline | Ref):
            raise InvalidInput(f"{origin} ({where}): write this as `!component {{factory: ..., config: ...}}` or `!ref FILE`")
        node = resolve(value, origin=origin, file=file, components=root.components, where=where)
        assert isinstance(node, ComponentNode)
        components[id] = node
    actions = [
        parse_action(entry, origin=f"{origin}, action {number}", file=file, actions=root.actions, components=root.components)
        for number, entry in enumerate(entries or [], start=1)
    ]
    for action in actions:
        if action.target not in components:
            raise InvalidInput(f"{action.origin}: no component {action.target!r} to act on; the scenario has {_listing(components)}")
    for use in ids_in([*components.values(), *(action.args for action in actions)]):
        if use.name not in components:
            raise InvalidInput(f"{use.origin}: the scenario has no component {use.name!r}; it has {_listing(components)}")
    return Scenario(name=name, components=_in_order(components), actions=actions, replaced=dict(replaced), rerun_of=rerun_of)


def _listing(components: Mapping[str, object]) -> str:
    return ", ".join(map(str, components))


def _in_order(components: dict[str, ComponentNode]) -> dict[str, ComponentNode]:
    """`components` with each after those it uses, otherwise in the order written."""
    ordered: dict[str, ComponentNode] = {}

    def visit(id: str, path: tuple[str, ...]) -> None:
        if id in path:
            cycle = " -> ".join((*path[path.index(id) :], id))
            raise InvalidInput(f"{components[id].origin}: components use each other in a cycle: {cycle}")
        if id not in ordered:
            for use in ids_in(components[id].config):
                visit(use.name, (*path, id))
            ordered[id] = components[id]

    for id in components:
        visit(id, ())
    return ordered


def check_scenario(scenario: Scenario) -> None:
    """Make sure that every environment variable is set, import every factory, and check every
    argument that can be checked before building."""
    for node in scenario.components.values():
        check_set(node)
    for action in scenario.actions:
        check_set(action.args)
    for node in scenario.components.values():
        check(node)
    for action in scenario.actions:
        actions_module.check(action)


def to_record(scenario: Scenario) -> ScenarioRecord:
    return ScenarioRecord(
        components={id: plain(node) for id, node in scenario.components.items()},
        actions=[actions_module.to_record(action) for action in scenario.actions],
    )
