"""Actions: one call of a method on a built instance.

    # <root>/actions/tools/find.yaml
    method: tools.call            # a public method; a dotted path reaches into attributes
    args:                         # by name (a mapping) or in order (a list)
      name: search_files
      arguments: {pattern: TODO}

Each part of `method` must be public: a name with a leading underscore is refused, unless it is a
dunder such as `__call__` (which calls the instance itself) or `__len__`. Tags work in `args` as in
a component's config; a component there is built just before the action and closed after it, unless it
has an id.

Loading and checking the components in `args` happens with everything else, before the run.
Matching `args` to the method needs the built instance, so `prepare` does that after building and
before any action runs.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import JsonValue

from otter_dev.components import (
    Components,
    build_within,
    check_nested,
    check_value,
    close_all,
    contains_component,
    plain,
    resolve,
    validate_built,
    validate_star_built,
)
from otter_dev.errors import InvalidInput, ProjectRaised
from otter_dev.files import locate, read_file
from otter_dev.settings import display_path
from otter_dev.signatures import Signature, signature_of

__all__ = ["Action", "Call", "check", "invoke", "is_action", "load_action", "parse_action", "prepare", "public_methods", "to_record"]

_KEYS = {"method", "args"}
_PART = re.compile(r"^[A-Za-z_]\w*$")


@dataclass(frozen=True)
class Action:
    """An action as loaded: the method's path and its arguments (with tags followed)."""

    method: str
    args: dict[str, object] | list[object]
    origin: str
    name: str | None
    """What named its file (a reference or path, as given); None if written in a scenario."""


def is_action(data: dict[str, object]) -> bool:
    """Whether `data`, as read from a file, is written as an action. Its tags aren't followed, so it
    may still not load."""
    method = data.get("method")
    return (
        set(data) <= _KEYS
        and isinstance(method, str)
        and all(_PART.fullmatch(part) for part in method.split("."))
        and isinstance(data.get("args"), dict | list | None)
    )


def load_action(target: str, *, actions: Path, components: Components, relative_to: Path) -> Action:
    """The action `target` names: a reference below `actions` or a path (from `relative_to`)."""
    path = locate(target, folder=actions, relative_to=relative_to, what="action")
    return parse_action(read_file(path), name=target, origin=str(display_path(path)), here=path.parent, components=components)


def parse_action(data: dict[str, object], *, name: str | None, origin: str, here: Path, components: Components) -> Action:
    """The action written as `data`, with its tags followed. Paths in `!ref` are relative to
    `here`; `origin` says where it is written, for error messages."""
    if unknown := sorted(set(data) - _KEYS):
        raise InvalidInput(f"{origin}: unknown keys {', '.join(unknown)}; an action has `method` and `args`")
    method = data.get("method")
    if not isinstance(method, str) or not all(_PART.fullmatch(part) for part in method.split(".")):
        raise InvalidInput(f"{origin}: `method` must name a method, e.g. __call__ or tools.call")
    for part in method.split("."):
        if _private(part):
            raise InvalidInput(f"{origin}: {part!r} is private; actions call public methods only")
    args = data.get("args")
    if args is None:
        args = {}
    if not isinstance(args, dict | list):
        raise InvalidInput(f"{origin}: `args` must be a mapping (by name) or a list (in order)")
    resolved = resolve(args, origin=origin, here=here, components=components, where="args")
    assert isinstance(resolved, dict | list)
    return Action(method=method, args=resolved, origin=origin, name=name)


def check(action: Action) -> None:
    """Import and check every component in the action's arguments."""
    check_nested(action.args)


def to_record(action: Action, written: set[str]) -> dict[str, JsonValue]:
    """The action written out in full; `written` is as for a component's record."""
    return {"method": action.method, "args": plain(action.args, written)}


def _private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__") and len(name) > 4)


@dataclass
class Call:
    """An action matched to an instance: the callable and its checked arguments."""

    action: Action
    target: Callable[..., object]
    signature: Signature
    data: dict[str, object]
    deferred: dict[str, object] = field(default_factory=dict)
    """Arguments that contain components: validated when those are built."""
    star: list[object] = field(default_factory=list)
    """Extra positional arguments, for a `*args`; as loaded if they contain components."""
    star_deferred: bool = False


def public_methods(instance: object) -> list[str]:
    """What an action may call on `instance`, for error messages."""
    names = [name for name in dir(instance) if not name.startswith("_") and callable(getattr(instance, name, None))]
    return (["__call__"] if callable(instance) else []) + names


def prepare(instance: object, action: Action) -> Call:
    """Find the method on `instance` and match the arguments to it. Nothing is called (looking up
    an attribute can run a property's code; an exception from it is the project's)."""
    parts = action.method.split(".")
    holder: object = instance
    path = type(instance).__name__
    for part in parts[:-1]:
        holder = _attribute(holder, part, path, action.origin)
        path = f"{path}.{part}"
    last = parts[-1]
    if last == "__call__":
        if not callable(holder):
            raise InvalidInput(f"{action.origin}: {path} can't be called; it has {_listing(holder)}")
        target: object = holder
    else:
        target = _attribute(holder, last, path, action.origin)
        if not callable(target):
            raise InvalidInput(f"{action.origin}: {path}.{last} is not a method")
    assert callable(target)
    signature = signature_of(target, f"{path}.{last}" if last != "__call__" else path)
    bound = signature.bind(action.args, where=action.origin)
    data, deferred = check_value(signature, bound, where=action.origin)
    star_deferred = contains_component(bound.star)
    star = bound.star if star_deferred else validate_star_built(signature, bound.star, {}, where=action.origin)
    return Call(
        action=action,
        target=target,
        signature=signature,
        data=data,
        deferred={name: bound.named[name] for name in deferred},
        star=star,
        star_deferred=star_deferred,
    )


def _attribute(holder: object, name: str, path: str, origin: str) -> object:
    try:
        return getattr(holder, name)
    except AttributeError:
        raise InvalidInput(f"{origin}: {path} has no {name!r}; it has {_listing(holder)}") from None
    except Exception as exc:
        raise ProjectRaised("action", exc) from exc


def _listing(holder: object) -> str:
    methods = public_methods(holder)
    return f"methods {', '.join(methods)}" if methods else "no public methods"


async def invoke(call: Call, shared: Mapping[int, object]) -> tuple[object, list[object]]:
    """Build the components in the arguments, check them, and call the method. `shared` holds the
    instances of components with an id. Returns what the method returned (not yet observed) and the
    instances built for it, which the caller closes after observing. If anything fails, those
    instances are closed here."""
    star = call.star
    built, instances = await build_within([call.deferred, star if call.star_deferred else []], shared)
    try:
        arguments = dict(call.data)
        if call.deferred:
            arguments.update(validate_built(call.signature, call.deferred, built, where=call.action.origin))
        if call.star_deferred:
            star = validate_star_built(call.signature, star, built, where=call.action.origin)
        try:
            returned = call.signature.call(call.target, arguments, star)
        except Exception as exc:
            raise ProjectRaised("action", exc) from exc
    except BaseException:
        await close_all(instances)
        raise
    return returned, instances
