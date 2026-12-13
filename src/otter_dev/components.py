"""Components: a factory (any importable callable) and its arguments, loaded, checked and built.

    # <root>/components/scripted/repo-tour.yaml
    component: otter_scripted_model.service:scripted_stream    # module:attribute (dotted allowed)
    config:                                                     # its arguments, by name
      streams:
        - !ref scripted:fixed-stream:list-packages
        - !component {component: otter_scripted_model.service:fixed_stream, config: {events: [...]}}
      after_last: error

A component may have an `id`: the run then has one instance of it, however it is reached (a `!ref` to
its file, or `!shared ID`). One without an id is built afresh each time it is used.

In four steps, each catching what it can as early as it can:

1. `load_component`: read the files, follow every `!ref`, read every `!env`/`!secret` from the
   environment (a missing variable is an error). `Components` keeps those with an id.
2. `link`, once everything is loaded: find the component each `!shared` names, and the order to build
   those with an id in.
3. `check`: import every factory and match its config to its parameters. Arguments that contain
   no component are validated against their type hints now.
4. `build` (async), bottom-up: a component's own components first, each a fresh instance, except that
   those with an id have already been built; then its arguments that contain components are validated, with the real instances; then its factory is
   called (and awaited, if it returns an awaitable). If anything fails, what this component
   already built is closed.
"""

import importlib
import inspect
import os
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pydantic_core
from pydantic import JsonValue

from otter_dev.errors import InvalidInput, ProjectRaised
from otter_dev.files import Env, Inline, Ref, Secret, Shared, is_id, locate, read_file
from otter_dev.settings import display_path
from otter_dev.sharing import check_kept, keep
from otter_dev.signatures import Bound, Signature, signature_of

__all__ = [
    "ComponentNode",
    "Components",
    "EnvValue",
    "SecretValue",
    "SharedUse",
    "build",
    "build_within",
    "check",
    "check_nested",
    "check_value",
    "close",
    "close_all",
    "contains_component",
    "is_component",
    "link",
    "load_component",
    "materialize",
    "parse_component",
    "plain",
    "resolve",
    "to_record",
    "validate_built",
    "validate_star_built",
]

_KEYS = {"id", "component", "config"}
_IMPORT_PATH = re.compile(r"^[A-Za-z_]\w*(\.[A-Za-z_]\w*)*:[A-Za-z_]\w*(\.[A-Za-z_]\w*)*$")


@dataclass(frozen=True)
class EnvValue:
    """`!env NAME`, read: recorded as its value."""

    name: str
    value: str


@dataclass(frozen=True)
class SecretValue:
    """`!secret NAME`, read: recorded as its name only."""

    name: str
    value: str


@dataclass(eq=False)
class ComponentNode:
    """A component as loaded: its factory's import path and its arguments, as written (with
    ComponentNodes, EnvValues and SecretValues where tags were). `check` fills in the rest."""

    target: str
    config: dict[str, object]
    origin: str
    id: str | None = None
    factory: Callable[..., object] | None = None
    signature: Signature | None = None
    data: dict[str, object] = field(default_factory=dict)
    """Validated arguments that contain no component."""
    deferred: list[str] = field(default_factory=list)
    """Arguments that contain components: validated when those are built."""


@dataclass(eq=False)
class SharedUse:
    """`!shared ID`, where it is used. `link` finds the component."""

    id: str
    origin: str
    node: ComponentNode | None = None


@dataclass
class Components:
    """The components of one run: the folder that references to them start from, those with an id,
    and every use of `!shared`."""

    folder: Path
    by_id: dict[str, ComponentNode] = field(default_factory=dict)
    uses: list[SharedUse] = field(default_factory=list)

    def known(self, name: str, at: str) -> ComponentNode | None:
        """The component with the id `name`, if what is written at `at` has been loaded already. The
        same id written anywhere else is an error."""
        found = self.by_id.get(name)
        if found is not None and found.origin != at:
            raise InvalidInput(
                f"{at}: the id {name!r} is already given to a component in {found.origin}; to use that one here, write !shared {name}"
            )
        return found


# --- Loading -------------------------------------------------------------------------------


def is_component(data: dict[str, object]) -> bool:
    """Whether `data`, as read from a file, is written as a component. Its tags aren't followed and
    nothing is imported, so it may still not load."""
    target = data.get("component")
    return (
        set(data) <= _KEYS
        and isinstance(target, str)
        and _IMPORT_PATH.fullmatch(target.strip()) is not None
        and isinstance(data.get("config"), dict | None)
        and (data.get("id") is None or is_id(data["id"]))
    )


def load_component(target: str, *, components: Components, cwd: Path) -> ComponentNode:
    """The component `target` names: a reference below `components` or a path (from `cwd`)."""
    return _load_file(locate(target, folder=components.folder, relative_to=cwd, what="component"), components, ())


def parse_component(data: dict[str, object], *, origin: str, here: Path, components: Components) -> ComponentNode:
    """The component written as `data`, with its tags followed. Paths in `!ref` are relative to
    `here`; `origin` says where it is written, for error messages."""
    return _node(data, origin, here, components, (), where="")


def _load_file(path: Path, components: Components, stack: tuple[Path, ...]) -> ComponentNode:
    if path in stack:
        cycle = " -> ".join(str(display_path(each)) for each in (*stack[stack.index(path) :], path))
        raise InvalidInput(f"components refer to each other in a cycle: {cycle}")
    return _node(read_file(path), str(display_path(path)), path.parent, components, (*stack, path), where="")


def _node(
    data: dict[str, object], origin: str, here: Path, components: Components, stack: tuple[Path, ...], *, where: str
) -> ComponentNode:
    at = f"{origin} ({where})" if where else origin
    if unknown := sorted(set(data) - _KEYS):
        raise InvalidInput(f"{at}: unknown keys {', '.join(unknown)}; a component has `component`, `config` and `id`")
    target = data.get("component")
    if not isinstance(target, str) or not _IMPORT_PATH.fullmatch(target.strip()):
        raise InvalidInput(f"{at}: `component` must be an import path, module:attribute (e.g. mypackage.models:build)")
    config = data.get("config")
    if config is None:
        config = {}
    if not isinstance(config, dict):
        raise InvalidInput(f"{at}: `config` must be a mapping of the factory's arguments")
    name = data.get("id")
    if name is not None:
        if not isinstance(name, str) or not is_id(name):
            raise InvalidInput(f"{at}: `id` must be text made of letters, digits, - and _")
        if known := components.known(name, at):
            return known
    prefix = f"{where}.config" if where else "config"
    resolved = {
        str(key): resolve(value, origin=origin, here=here, components=components, stack=stack, where=f"{prefix}.{key}")
        for key, value in config.items()
    }
    node = ComponentNode(target=target.strip(), config=resolved, origin=at, id=name)
    if name is not None:
        components.known(name, at)  # its own config may have used the id
        components.by_id[name] = node
    return node


def resolve(
    value: object, *, origin: str, here: Path, components: Components, stack: tuple[Path, ...] = (), where: str = ""
) -> object:
    """`value` with its tags followed: `!ref` and `!component` as ComponentNodes, `!shared` as a
    SharedUse, `!env` and `!secret` read from the environment. Paths in `!ref` are relative to `here`."""
    if isinstance(value, Ref):
        path = locate(value.target, folder=components.folder, relative_to=here, what="component")
        return _load_file(path, components, stack)
    if isinstance(value, Inline):
        return _node(value.value, origin, here, components, stack, where=where)
    if isinstance(value, Shared):
        use = SharedUse(value.id, f"{origin} ({where})")
        components.uses.append(use)
        return use
    if isinstance(value, Env | Secret):
        found = os.environ.get(value.name)
        if found is None:
            raise InvalidInput(f"{origin} ({where}): environment variable {value.name} is not set")
        return EnvValue(value.name, found) if isinstance(value, Env) else SecretValue(value.name, found)
    if isinstance(value, dict):
        return {
            key: resolve(item, origin=origin, here=here, components=components, stack=stack, where=f"{where}.{key}")
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            resolve(item, origin=origin, here=here, components=components, stack=stack, where=f"{where}[{index}]")
            for index, item in enumerate(value)
        ]
    return value


# --- Linking -------------------------------------------------------------------------------


def link(components: Components, main: ComponentNode) -> list[ComponentNode]:
    """Find the component each `!shared` names. Returns `main` and every component with an id, in
    the order to build them: each after those it needs, and `main` as late as that allows."""
    for use in components.uses:
        use.node = components.by_id.get(use.id)
        if use.node is None:
            ids = ", ".join(sorted(components.by_id))
            raise InvalidInput(
                f"{use.origin}: no component in this run has the id {use.id!r}"
                f"{f' (it has {ids})' if ids else ''}{_where_it_is(use.id, components.folder)}"
            )
    order: list[ComponentNode] = []

    def visit(node: ComponentNode, path: tuple[ComponentNode, ...]) -> None:
        if node in path:
            cycle = " -> ".join(str(each.id) for each in (*path[path.index(node) :], node))
            raise InvalidInput(f"{node.origin}: components need each other in a cycle: {cycle}")
        if node not in order:
            for needed in _needs(node.config):
                visit(needed, (*path, node))
            order.append(node)

    for node in (main, *components.by_id.values()):
        visit(node, ())
    after = [main]
    for node in order:
        if node is not main and any(needed in after for needed in _needs(node.config)):
            after.append(node)
    return [node for node in order if node not in after] + after


def _with_id(value: object) -> ComponentNode | None:
    """The component with an id that `value` is, or names by `!shared`."""
    node = value.node if isinstance(value, SharedUse) else value
    return node if isinstance(node, ComponentNode) and node.id is not None else None


def _needs(value: object, *, nested: bool = True) -> Iterator[ComponentNode]:
    """The components with an id that `value` uses, not going into what those use. Without `nested`,
    not those used by other components in it either."""
    if node := _with_id(value):
        yield node
    elif isinstance(value, ComponentNode):
        if nested:
            yield from _needs(value.config)
    elif isinstance(value, dict | list | tuple):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _needs(item, nested=nested)


def _where_it_is(name: str, folder: Path) -> str:
    """A hint for an id that nothing in the run has, when the component file of that name has it."""
    try:
        path = locate(name, folder=folder, relative_to=folder, what="component")
        found = read_file(path).get("id") == name
    except InvalidInput:
        return ""
    return f"; {display_path(path)} does: use !ref {name}" if found else ""


# --- Records -------------------------------------------------------------------------------


def to_record(node: ComponentNode, written: set[str]) -> dict[str, JsonValue]:
    """The component written out in full: `!ref`s as the components they named, `!env` as its
    value, `!secret` as its name. `written` holds the ids written out so far in this run's record,
    which are written as `!shared` from then on."""
    if node.id is not None:
        written.add(node.id)
    record: dict[str, JsonValue] = {} if node.id is None else {"id": node.id}
    return record | {"component": node.target, "config": _object(plain(node.config, written))}


def plain(value: object, written: set[str]) -> JsonValue:
    """Loaded data as JSON, as the run file keeps it. See `to_record` for `written`."""
    if isinstance(value, SharedUse):
        assert value.node is not None, "link() first"
        value = value.node
    if isinstance(value, ComponentNode):
        if value.id in written:
            return {"!shared": value.id}
        return {"!component": to_record(value, written)}
    if isinstance(value, EnvValue):
        return value.value
    if isinstance(value, SecretValue):
        return {"!secret": value.name}
    if isinstance(value, dict):
        return {str(key): plain(item, written) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [plain(item, written) for item in value]
    if value is None or isinstance(value, str | int | float | bool):
        return value
    try:  # YAML gives dates and times as such
        jsonable: JsonValue = pydantic_core.to_jsonable_python(value)
    except pydantic_core.PydanticSerializationError:
        return str(value)
    return jsonable


def _object(value: JsonValue) -> dict[str, JsonValue]:
    assert isinstance(value, dict)
    return value


# --- Checking ------------------------------------------------------------------------------


def contains_component(value: object) -> bool:
    if isinstance(value, ComponentNode | SharedUse):
        return True
    if isinstance(value, dict):
        return any(contains_component(item) for item in value.values())
    if isinstance(value, list | tuple):
        return any(contains_component(item) for item in value)
    return False


def check(node: ComponentNode) -> None:
    """Import the factory of `node` and of every component in it, and check their arguments:
    names against parameters, and every argument without a component against its type hint."""
    if node.signature is not None:  # it has an id, and has been checked where it was used before
        return
    node.factory = _import(node.target, node.origin)
    node.signature = signature_of(node.factory, node.target)
    bound = node.signature.bind(node.config, where=node.origin)
    node.data, node.deferred = check_value(node.signature, bound, where=node.origin)


def check_value(signature: Signature, bound: Bound, *, where: str) -> tuple[dict[str, object], list[str]]:
    """Check bound arguments: the components in them (recursively), and those without one against
    their type hints. Returns the validated data arguments and the names left for building."""
    data: dict[str, object] = {}
    deferred: list[str] = []
    for name, value in bound.named.items():
        check_nested(value)
        if contains_component(value):
            deferred.append(name)
        else:
            data[name] = value
    validated = signature.validate({name: materialize(value, {}) for name, value in data.items()}, where=where)
    return validated, deferred


def check_nested(value: object) -> None:
    if isinstance(value, ComponentNode):
        check(value)
    elif isinstance(value, dict):
        for item in value.values():
            check_nested(item)
    elif isinstance(value, list | tuple):
        for item in value:
            check_nested(item)


def _import(target: str, origin: str) -> Callable[..., object]:
    module_name, _, attributes = target.partition(":")
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name is not None and (module_name == exc.name or module_name.startswith(f"{exc.name}.")):
            raise InvalidInput(f"{origin}: cannot import {module_name!r}: no module named {exc.name!r}") from exc
        raise ProjectRaised("import", exc) from exc
    except Exception as exc:
        raise ProjectRaised("import", exc) from exc
    found: object = module
    for attribute in attributes.split("."):
        try:
            found = getattr(found, attribute)
        except AttributeError as exc:
            raise InvalidInput(f"{origin}: {target}: {module_name} has no {attributes!r}") from exc
    if not callable(found):
        raise InvalidInput(f"{origin}: {target} is not callable, so it can't build anything")
    return found


def materialize(value: object, built: Mapping[int, object]) -> object:
    """`value` as passed to a callable: env and secret values as strings, each component as the
    instance built for it."""
    if isinstance(value, EnvValue | SecretValue):
        return value.value
    if isinstance(value, SharedUse):
        return built[id(value.node)]
    if isinstance(value, ComponentNode):
        return built[id(value)]
    if isinstance(value, dict):
        return {key: materialize(item, built) for key, item in value.items()}
    if isinstance(value, list):
        return [materialize(item, built) for item in value]
    if isinstance(value, tuple):
        return tuple(materialize(item, built) for item in value)
    return value


# --- Building ------------------------------------------------------------------------------


async def build(node: ComponentNode, shared: Mapping[int, object]) -> object:
    """Build a checked component: its own components first, then its factory. `shared` holds the
    instances of those with an id, by node id; all that this one needs must be there."""
    assert node.factory is not None and node.signature is not None, "check() first"
    deferred = {name: node.config[name] for name in node.deferred}
    built, instances = await build_within(deferred, shared)
    try:
        arguments = dict(node.data)
        if deferred:
            arguments.update(validate_built(node.signature, deferred, built, where=node.origin))
        try:
            instance = node.signature.call(node.factory, arguments, [])
            while inspect.isawaitable(instance):
                instance = await instance
        except Exception as exc:
            raise ProjectRaised("build", exc) from exc
    except BaseException:
        await close_all(instances)
        raise
    return instance


def validate_built(
    signature: Signature, arguments: Mapping[str, object], built: Mapping[int, object], *, where: str
) -> dict[str, object]:
    """Validate arguments that contain components, now that those are built, making sure that shared
    instances are still the same objects afterwards."""
    values = {name: materialize(value, built) for name, value in arguments.items()}
    validated = signature.validate(values, where=where)
    for name, value in arguments.items():
        validated[name] = _still_shared(value, values[name], validated[name], built, where=f"{where}: {name}")
    return validated


def validate_star_built(
    signature: Signature, star: list[object], built: Mapping[int, object], *, where: str
) -> list[object]:
    """`validate_built` for the extra positional arguments."""
    values = [materialize(value, built) for value in star]
    checked = signature.validate_star(values, where=where)
    return [
        _still_shared(value, values[index], checked[index], built, where=f"{where}: argument {index + 1} of the extra ones")
        for index, value in enumerate(star)
    ]


def _still_shared(value: object, given: object, checked: object, built: Mapping[int, object], *, where: str) -> object:
    """`checked`, or `given` in its place where a shared instance had been copied."""
    if node := _with_id(value):
        return keep(given, checked, label=repr(node.id), where=where)
    for node in _needs(value, nested=False):
        check_kept(built[id(node)], checked, label=repr(node.id), where=where)
    return checked


async def build_within(value: object, shared: Mapping[int, object]) -> tuple[dict[int, object], list[object]]:
    """Build every component in `value`, in order, except those with an id, which are in `shared`.
    Returns them all by node id, and the ones built here in build order. If one fails, those already
    built here are closed."""
    nodes: list[ComponentNode] = []

    def collect(item: object) -> None:
        if isinstance(item, ComponentNode):
            if item.id is None:
                nodes.append(item)
        elif isinstance(item, dict):
            for each in item.values():
                collect(each)
        elif isinstance(item, list | tuple):
            for each in item:
                collect(each)

    collect(value)
    built: dict[int, object] = dict(shared)
    instances: list[object] = []
    try:
        for node in nodes:
            instance = await build(node, shared)
            built[id(node)] = instance
            instances.append(instance)
    except BaseException:
        await close_all(instances)
        raise
    return built, instances


async def close(instance: object) -> None:
    """Release what `instance` holds, if it says how: `aclose()` or `close()`, awaited if need be."""
    if inspect.isclass(instance) or inspect.isroutine(instance):
        return
    for name in ("aclose", "close"):
        method = getattr(instance, name, None)
        if callable(method):
            try:
                closed = method()
                if inspect.isawaitable(closed):
                    await closed
            except Exception as exc:
                raise ProjectRaised("close", exc) from exc
            return


async def close_all(instances: list[object]) -> None:
    """Close `instances`, newest first, while something else has already gone wrong: their own
    errors are dropped, since the first one matters more."""
    for instance in reversed(instances):
        try:
            await close(instance)
        except ProjectRaised:
            pass
