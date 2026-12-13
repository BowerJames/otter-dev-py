"""Components: a factory (any importable callable) and its arguments, loaded, checked and built.

    # <root>/components/scripted/repo-tour.yaml
    factory: otter_scripted_model.service:scripted_stream      # module:attribute (dotted allowed)
    config:                                                     # its arguments, by name
      streams:
        - !ref scripted:fixed-stream:list-packages
        - !component {factory: otter_scripted_model.service:fixed_stream, config: {events: [...]}}
      after_last: error

The same is written after a `!component` tag. A `!ref` or `!component` creates an instance each time
it is used; `!id NAME` uses the scenario's component of that name (otter_dev.scenarios).

In three steps, each catching what it can as early as it can:

1. Load: read the files, follow every `!ref`, read every `!env`/`!secret` from the environment. A
   variable that isn't set is noted; `check_set` makes it an error, so that what can't be run here can
   still be shown.
2. `check`: import every factory and match its config to its parameters. Arguments that contain
   no component are validated against their type hints now.
3. `build` (async), bottom-up: a component's own components first, each a fresh instance; then its
   arguments that contain components are validated, with the real instances; then its factory is
   called (and awaited, if it returns an awaitable). If anything fails, what this component
   already built is closed. The components it uses by id must have been built before it.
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
from otter_dev.files import Env, Id, Inline, Ref, Secret, locate, read_file
from otter_dev.settings import display_path
from otter_dev.sharing import check_kept, keep
from otter_dev.signatures import Bound, Signature, signature_of

__all__ = [
    "Built",
    "ComponentNode",
    "EnvValue",
    "IdUse",
    "SecretValue",
    "build",
    "build_within",
    "check",
    "check_nested",
    "check_set",
    "check_value",
    "close",
    "close_all",
    "contains_component",
    "ids_in",
    "is_component",
    "load_component",
    "plain",
    "resolve",
    "validate_built",
    "validate_star_built",
    "variables_in",
]

_KEYS = {"factory", "config"}
_IMPORT_PATH = re.compile(r"^[A-Za-z_]\w*(\.[A-Za-z_]\w*)*:[A-Za-z_]\w*(\.[A-Za-z_]\w*)*$")


@dataclass(frozen=True)
class EnvValue:
    """`!env NAME`, read: recorded as its value."""

    name: str
    value: str | None
    """None if it isn't set."""
    origin: str


@dataclass(frozen=True)
class SecretValue:
    """`!secret NAME`, read: recorded as its name only."""

    name: str
    value: str | None
    """None if it isn't set."""
    origin: str


@dataclass(frozen=True)
class IdUse:
    """`!id NAME`, and where it is written."""

    name: str
    origin: str


@dataclass(eq=False)
class ComponentNode:
    """A component as loaded: its factory's import path and its arguments, as written (with
    ComponentNodes, IdUses, EnvValues and SecretValues where tags were). `check` fills in the rest."""

    factory: str
    config: dict[str, object]
    origin: str
    """Where it is written, for error messages."""
    file: Path
    """The file it is written in."""
    function: Callable[..., object] | None = None
    signature: Signature | None = None
    data: dict[str, object] = field(default_factory=dict)
    """Validated arguments that contain no component."""
    deferred: list[str] = field(default_factory=list)
    """Arguments that contain components: validated when those are built."""


type Built = Mapping[ComponentNode | str, object]
"""Instances: those of a scenario's components by id, others by their node."""


# --- Loading -------------------------------------------------------------------------------


def is_component(data: dict[str, object]) -> bool:
    """Whether `data`, as read from a file, is written as a component. Its tags aren't followed and
    nothing is imported, so it may still not load."""
    factory = data.get("factory")
    return (
        set(data) <= _KEYS
        and isinstance(factory, str)
        and _IMPORT_PATH.fullmatch(factory.strip()) is not None
        and isinstance(data.get("config"), dict | None)
    )


def load_component(target: str, *, components: Path, relative_to: Path) -> ComponentNode:
    """The component in the file `target` names: a reference below `components` or a path (from
    `relative_to`)."""
    return _load_file(locate(target, folder=components, relative_to=relative_to, what="component"), components, ())


def _load_file(path: Path, components: Path, stack: tuple[Path, ...]) -> ComponentNode:
    if path in stack:
        cycle = " -> ".join(str(display_path(each)) for each in (*stack[stack.index(path) :], path))
        raise InvalidInput(f"components refer to each other in a cycle: {cycle}")
    return _node(read_file(path), str(display_path(path)), path, components, (*stack, path), where="")


def _node(data: dict[str, object], origin: str, file: Path, components: Path, stack: tuple[Path, ...], *, where: str) -> ComponentNode:
    at = f"{origin} ({where})" if where else origin
    if "component" in data and "factory" not in data:
        raise InvalidInput(f"{at}: `component` is now called `factory`")
    if "id" in data:
        raise InvalidInput(f"{at}: a component can't give itself an id; list it under an id in a scenario's `components`")
    if unknown := sorted(set(data) - _KEYS):
        raise InvalidInput(f"{at}: unknown keys {', '.join(unknown)}; a component has `factory` and `config`")
    factory = data.get("factory")
    if not isinstance(factory, str) or not _IMPORT_PATH.fullmatch(factory.strip()):
        raise InvalidInput(f"{at}: `factory` must be an import path, module:attribute (e.g. mypackage.models:build)")
    config = data.get("config")
    if config is None:
        config = {}
    if not isinstance(config, dict):
        raise InvalidInput(f"{at}: `config` must be a mapping of the factory's arguments")
    prefix = f"{where}.config" if where else "config"
    resolved = {
        str(key): resolve(value, origin=origin, file=file, components=components, stack=stack, where=f"{prefix}.{key}")
        for key, value in config.items()
    }
    return ComponentNode(factory=factory.strip(), config=resolved, origin=at, file=file)


def resolve(value: object, *, origin: str, file: Path, components: Path, stack: tuple[Path, ...] = (), where: str = "") -> object:
    """`value` with its tags followed: `!ref` and `!component` as ComponentNodes, `!id` as an IdUse,
    `!env` and `!secret` read from the environment. `file` is what it is written in: paths in `!ref`
    are relative to its folder."""""
    if isinstance(value, Ref):
        try:
            path = locate(value.target, folder=components, relative_to=file.parent, what="component")
        except InvalidInput as exc:
            raise InvalidInput(f"{origin} ({where}): {exc}") from exc
        return _load_file(path, components, stack)
    if isinstance(value, Inline):
        return _node(value.value, origin, file, components, stack, where=where)
    if isinstance(value, Id):
        return IdUse(value.name, f"{origin} ({where})")
    if isinstance(value, Env | Secret):
        kind = EnvValue if isinstance(value, Env) else SecretValue
        return kind(value.name, os.environ.get(value.name), f"{origin} ({where})")
    if isinstance(value, dict):
        return {
            key: resolve(item, origin=origin, file=file, components=components, stack=stack, where=f"{where}.{key}")
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            resolve(item, origin=origin, file=file, components=components, stack=stack, where=f"{where}[{index}]")
            for index, item in enumerate(value)
        ]
    return value


def variables_in(value: object) -> Iterator[EnvValue | SecretValue]:
    """Every `!env` and `!secret` in loaded data."""
    if isinstance(value, EnvValue | SecretValue):
        yield value
    elif isinstance(value, ComponentNode):
        yield from variables_in(value.config)
    elif isinstance(value, dict | list | tuple):
        for item in value.values() if isinstance(value, dict) else value:
            yield from variables_in(item)


def ids_in(value: object, *, nested: bool = True) -> Iterator[IdUse]:
    """Every `!id` in loaded data. Without `nested`, not those in the configs of components in it."""
    if isinstance(value, IdUse):
        yield value
    elif isinstance(value, ComponentNode):
        if nested:
            yield from ids_in(value.config)
    elif isinstance(value, dict | list | tuple):
        for item in value.values() if isinstance(value, dict) else value:
            yield from ids_in(item, nested=nested)


# --- Records -------------------------------------------------------------------------------


def plain(value: object) -> JsonValue:
    """Loaded data as JSON, as the run file keeps it: `!ref`s as the components they named, `!env`
    as its value, `!secret` as its name."""
    if isinstance(value, ComponentNode):
        return {"!component": {"factory": value.factory, "config": plain(value.config)}}
    if isinstance(value, IdUse):
        return {"!id": value.name}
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


# --- Checking ------------------------------------------------------------------------------


def contains_component(value: object) -> bool:
    if isinstance(value, ComponentNode | IdUse):
        return True
    if isinstance(value, dict):
        return any(contains_component(item) for item in value.values())
    if isinstance(value, list | tuple):
        return any(contains_component(item) for item in value)
    return False


def check_set(value: object) -> None:
    """Make sure that every environment variable in loaded data is set."""
    for each in variables_in(value):
        if each.value is None:
            raise InvalidInput(f"{each.origin}: environment variable {each.name} is not set")


def check(node: ComponentNode) -> None:
    """Import the factory of `node` and of every component in it, and check their arguments:
    names against parameters, and every argument without a component against its type hint."""
    node.function = _import(node.factory, node.origin)
    node.signature = signature_of(node.function, node.factory)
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
    validated = signature.validate({name: _materialize(value, {}) for name, value in data.items()}, where=where)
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


# --- Building ------------------------------------------------------------------------------


def _materialize(value: object, built: Built) -> object:
    """`value` as passed to a callable: env and secret values as strings, each component as its
    instance."""
    if isinstance(value, EnvValue | SecretValue):
        return value.value
    if isinstance(value, ComponentNode):
        return built[value]
    if isinstance(value, IdUse):
        return built[value.name]
    if isinstance(value, dict):
        return {key: _materialize(item, built) for key, item in value.items()}
    if isinstance(value, list):
        return [_materialize(item, built) for item in value]
    if isinstance(value, tuple):
        return tuple(_materialize(item, built) for item in value)
    return value


async def build(node: ComponentNode, by_id: Mapping[str, object]) -> object:
    """Build a checked component: its own components first, then its factory. `by_id` holds the
    scenario's components built so far; all that this one uses must be there."""
    assert node.function is not None and node.signature is not None, "check() first"
    deferred = {name: node.config[name] for name in node.deferred}
    built, instances = await build_within(deferred, by_id)
    try:
        arguments = node.data | validate_built(node.signature, deferred, built, where=node.origin)
        try:
            instance = node.signature.call(node.function, arguments, [])
            while inspect.isawaitable(instance):
                instance = await instance
        except Exception as exc:
            raise ProjectRaised("build", exc) from exc
    except BaseException:
        await close_all(instances)
        raise
    return instance


def validate_built(signature: Signature, arguments: Mapping[str, object], built: Built, *, where: str) -> dict[str, object]:
    """Validate arguments that contain components, now that those are built, making sure that those
    used by id are still the same objects afterwards."""
    values = {name: _materialize(value, built) for name, value in arguments.items()}
    validated = signature.validate(values, where=where)
    for name, value in arguments.items():
        validated[name] = _still_shared(value, values[name], validated[name], built, where=f"{where}: {name}")
    return validated


def validate_star_built(signature: Signature, star: list[object], built: Built, *, where: str) -> list[object]:
    """`validate_built` for the extra positional arguments."""
    values = [_materialize(value, built) for value in star]
    checked = signature.validate_star(values, where=where)
    return [
        _still_shared(value, values[index], checked[index], built, where=f"{where}: argument {index + 1} of the extra ones")
        for index, value in enumerate(star)
    ]


def _still_shared(value: object, given: object, checked: object, built: Built, *, where: str) -> object:
    """`checked`, or `given` in its place where an instance used by id had been copied."""
    if isinstance(value, IdUse):
        return keep(given, checked, label=repr(value.name), where=where)
    for use in ids_in(value, nested=False):
        check_kept(built[use.name], checked, label=repr(use.name), where=where)
    return checked


async def build_within(value: object, by_id: Mapping[str, object]) -> tuple[Built, list[object]]:
    """Build every component in `value`, in order. Returns those and the ones in `by_id` together,
    and the ones built here in build order. If one fails, those already built here are closed."""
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
    built: dict[ComponentNode | str, object] = dict(by_id.items())
    instances: list[object] = []
    try:
        for node in nodes:
            built[node] = instance = await build(node, by_id)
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
