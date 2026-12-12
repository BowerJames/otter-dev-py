"""Components: a factory (any importable callable) and its arguments, loaded, checked and built.

    # <root>/components/scripted/repo-tour.yaml
    component: otter_scripted_model.service:scripted_stream    # module:attribute (dotted allowed)
    config:                                                     # its arguments, by name
      streams:
        - !ref scripted:fixed-stream:list-packages
        - !component {component: otter_scripted_model.service:fixed_stream, config: {events: [...]}}
      after_last: error

In three steps, each catching what it can as early as it can:

1. `load_component`: read the files, follow every `!ref`, read every `!env`/`!secret` from the
   environment (a missing variable is an error).
2. `check`: import every factory and match its config to its parameters. Arguments that contain
   no component are validated against their type hints now; a SecretStr must come from `!secret`.
3. `build` (async), bottom-up: a component's own components first, each a fresh instance; then its
   arguments that contain components are validated, with the real instances; then its factory is
   called (and awaited, if it returns an awaitable). If anything fails, what this component
   already built is closed.
"""

import importlib
import inspect
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pydantic_core
from pydantic import JsonValue

from otter_dev.errors import InvalidInput, ProjectRaised
from otter_dev.files import Env, Inline, Ref, Secret, locate, read_file
from otter_dev.settings import display_path
from otter_dev.signatures import Bound, Signature, signature_of
from otter_dev.values import secrets_in

__all__ = [
    "ComponentNode",
    "EnvValue",
    "SecretValue",
    "build",
    "build_within",
    "check",
    "check_nested",
    "check_value",
    "close",
    "close_all",
    "contains_component",
    "guard",
    "load_component",
    "materialize",
    "plain",
    "resolve",
    "to_record",
]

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
    factory: Callable[..., object] | None = None
    signature: Signature | None = None
    data: dict[str, object] = field(default_factory=dict)
    """Validated arguments that contain no component."""
    deferred: list[str] = field(default_factory=list)
    """Arguments that contain components: validated when those are built."""


# --- Loading -------------------------------------------------------------------------------


def load_component(target: str, *, components: Path, cwd: Path) -> ComponentNode:
    """The component `target` names: a reference below `components` or a path (from `cwd`)."""
    return _load_file(locate(target, folder=components, relative_to=cwd, what="component"), components, ())


def _load_file(path: Path, components: Path, stack: tuple[Path, ...]) -> ComponentNode:
    if path in stack:
        cycle = " -> ".join(str(display_path(each)) for each in (*stack[stack.index(path) :], path))
        raise InvalidInput(f"components refer to each other in a cycle: {cycle}")
    return _node(read_file(path), str(display_path(path)), path.parent, components, (*stack, path), where="")


def _node(data: dict[str, object], origin: str, here: Path, components: Path, stack: tuple[Path, ...], *, where: str) -> ComponentNode:
    at = f"{origin} ({where})" if where else origin
    if unknown := sorted(set(data) - {"component", "config"}):
        raise InvalidInput(f"{at}: unknown keys {', '.join(unknown)}; a component has `component` and `config`")
    target = data.get("component")
    if not isinstance(target, str) or not _IMPORT_PATH.fullmatch(target.strip()):
        raise InvalidInput(f"{at}: `component` must be an import path, module:attribute (e.g. mypackage.models:build)")
    config = data.get("config")
    if config is None:
        config = {}
    if not isinstance(config, dict):
        raise InvalidInput(f"{at}: `config` must be a mapping of the factory's arguments")
    prefix = f"{where}.config" if where else "config"
    resolved = {
        str(key): resolve(value, origin=origin, here=here, components=components, stack=stack, where=f"{prefix}.{key}")
        for key, value in config.items()
    }
    return ComponentNode(target=target.strip(), config=resolved, origin=at)


def resolve(value: object, *, origin: str, here: Path, components: Path, stack: tuple[Path, ...] = (), where: str = "") -> object:
    """`value` with its tags followed: `!ref` and `!component` as ComponentNodes, `!env` and
    `!secret` read from the environment. Paths in `!ref` are relative to `here`."""
    if isinstance(value, Ref):
        path = locate(value.target, folder=components, relative_to=here, what="component")
        return _load_file(path, components, stack)
    if isinstance(value, Inline):
        return _node(value.value, origin, here, components, stack, where=where)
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


# --- Records -------------------------------------------------------------------------------


def to_record(node: ComponentNode) -> dict[str, JsonValue]:
    """The component written out in full: `!ref`s as the components they named, `!env` as its
    value, `!secret` as its name."""
    return {"component": node.target, "config": _object(plain(node.config))}


def plain(value: object) -> JsonValue:
    """Loaded data as JSON, as the run file keeps it."""
    if isinstance(value, ComponentNode):
        return {"!component": to_record(value)}
    if isinstance(value, EnvValue):
        return value.value
    if isinstance(value, SecretValue):
        return {"!secret": value.name}
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [plain(item) for item in value]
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
    if isinstance(value, ComponentNode):
        return True
    if isinstance(value, dict):
        return any(contains_component(item) for item in value.values())
    if isinstance(value, list | tuple):
        return any(contains_component(item) for item in value)
    return False


def check(node: ComponentNode) -> None:
    """Import the factory of `node` and of every component in it, and check their arguments:
    names against parameters, and every argument without a component against its type hint."""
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
    for name in data:
        guard(validated[name], data[name], where=f"{where}: {name}")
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


def guard(validated: object, given: object, *, where: str, skip: frozenset[int] = frozenset()) -> None:
    """Refuse a SecretStr that didn't come from `!secret`: written literally or with `!env`, its
    value would be in the run file."""
    allowed = {each.value for each in _secret_values(given)}
    for secret in secrets_in(validated, skip=skip):
        if secret.get_secret_value() not in allowed:
            raise InvalidInput(f"{where}: a secret must be given with !secret NAME, so it is never recorded")


def _secret_values(value: object) -> list[SecretValue]:
    if isinstance(value, SecretValue):
        return [value]
    if isinstance(value, dict):
        return [found for item in value.values() for found in _secret_values(item)]
    if isinstance(value, list | tuple):
        return [found for item in value for found in _secret_values(item)]
    return []


def materialize(value: object, built: dict[int, object]) -> object:
    """`value` as passed to a callable: env and secret values as strings, each ComponentNode as the
    instance built for it (by id)."""
    if isinstance(value, EnvValue | SecretValue):
        return value.value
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


async def build(node: ComponentNode) -> object:
    """Build a checked component: its own components first, then its factory."""
    assert node.factory is not None and node.signature is not None, "check() first"
    deferred = {name: node.config[name] for name in node.deferred}
    built, instances = await build_within(deferred)
    try:
        arguments = dict(node.data)
        if deferred:
            values = {name: materialize(value, built) for name, value in deferred.items()}
            validated = node.signature.validate(values, where=node.origin)
            skip = frozenset(id(instance) for instance in instances)
            for name in deferred:
                guard(validated[name], deferred[name], where=f"{node.origin}: {name}", skip=skip)
            arguments.update(validated)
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


async def build_within(value: object) -> tuple[dict[int, object], list[object]]:
    """Build every component in `value`, in order. Returns them by node id, and in build order.
    If one fails, those already built are closed."""
    nodes: list[ComponentNode] = []

    def collect(item: object) -> None:
        if isinstance(item, ComponentNode):
            nodes.append(item)
        elif isinstance(item, dict):
            for each in item.values():
                collect(each)
        elif isinstance(item, list | tuple):
            for each in item:
                collect(each)

    collect(value)
    built: dict[int, object] = {}
    instances: list[object] = []
    try:
        for node in nodes:
            instance = await build(node)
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
