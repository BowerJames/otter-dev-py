"""Actions: one call of a method on one of a scenario's components.

    actions:                             # in a scenario file
      - target: executor                 # the component's id
        call: tools.call                 # a public method; a dotted path reaches into attributes
        args:                            # by name (a mapping) or in order (a list)
          name: search_files
          arguments: {pattern: TODO}
      - target: executor
        action: tools:search             # or the call and args in <root>/actions/tools/search.yaml

An action file never says what to act on, so it can be used on any component with the method.

Each part of `call` must be public: a name with a leading underscore is refused, unless it is a
dunder such as `__call__` (which calls the instance itself) or `__len__`. Tags work in `args` as in
a component's config; a component created there is built just before the action and closed after it.

Loading and checking the components in `args` happens with everything else, before the run.
Matching `args` to the method needs the built instance, so `prepare` does that after building and
before any action runs.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from otter_dev.components import (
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
from otter_dev.files import is_id, locate, read_file
from otter_dev.records import ActionRecord
from otter_dev.settings import display_path
from otter_dev.signatures import Signature, signature_of

__all__ = ["Action", "Call", "check", "invoke", "is_action", "parse_action", "prepare", "public_methods", "to_record"]

_KEYS = {"call", "args"}
_PART = re.compile(r"^[A-Za-z_]\w*$")


@dataclass(frozen=True)
class Action:
    """An action as loaded: what to act on, the method's path and its arguments (with tags followed)."""

    target: str
    call: str
    args: dict[str, object] | list[object]
    origin: str
    file: str | None
    """What named the file its call is in (a reference or path, as given), if it is in one."""
    path: Path
    """The file its call is in: that one, or the scenario's."""


def is_action(data: dict[str, object]) -> bool:
    """Whether `data`, as read from a file, is written as an action file. Its tags aren't followed,
    so it may still not load."""
    call = data.get("call")
    return (
        set(data) <= _KEYS
        and isinstance(call, str)
        and all(_PART.fullmatch(part) for part in call.split("."))
        and isinstance(data.get("args"), dict | list | None)
    )


def parse_action(entry: object, *, origin: str, file: Path, actions: Path, components: Path) -> Action:
    """The action in a scenario's `entry`, with its file, if it names one, read and its tags
    followed. `file` is what the entry is written in: paths are relative to its folder. `origin` says
    where the entry is, for error messages."""
    if not isinstance(entry, dict):
        raise InvalidInput(f"{origin}: write {{target: ID, action: FILE}} for an action in a file, or {{target: ID, call: ..., args: ...}}")
    data = {str(key): value for key, value in entry.items()}
    target = data.pop("target", None)
    if not is_id(target):
        raise InvalidInput(f"{origin}: `target` must be the id of the component to act on")
    assert isinstance(target, str)
    if "action" not in data:
        call, args = _call(data, origin=origin, file=file, components=components, whole="`target`, `call` and `args`")
        return Action(target=target, call=call, args=args, origin=origin, file=None, path=file)
    named = data.pop("action")
    if data:
        raise InvalidInput(f"{origin}: `action` names a file that has the call, so {', '.join(sorted(data))} can't be given too")
    if not isinstance(named, str):
        raise InvalidInput(f"{origin}: `action` must name an action file")
    try:
        path = locate(named, folder=actions, relative_to=file.parent, what="action")
        data = read_file(path)
    except InvalidInput as exc:
        raise InvalidInput(f"{origin}: {exc}") from exc
    origin = f"{origin}, {display_path(path)}"
    call, args = _call(data, origin=origin, file=path, components=components, whole="`call` and `args`")
    return Action(target=target, call=call, args=args, origin=origin, file=named, path=path)


def _call(
    data: dict[str, object], *, origin: str, file: Path, components: Path, whole: str
) -> tuple[str, dict[str, object] | list[object]]:
    """The `call` and `args` in `data`, checked. `whole` is what the mapping they are in may have."""
    if "method" in data and "call" not in data:
        raise InvalidInput(f"{origin}: `method` is now called `call`")
    if unknown := sorted(set(data) - _KEYS):
        raise InvalidInput(f"{origin}: unknown keys {', '.join(unknown)}; this has {whole}")
    call = data.get("call")
    if not isinstance(call, str) or not all(_PART.fullmatch(part) for part in call.split(".")):
        raise InvalidInput(f"{origin}: `call` must name a method, e.g. __call__ or tools.call")
    for part in call.split("."):
        if _private(part):
            raise InvalidInput(f"{origin}: {part!r} is private; actions call public methods only")
    args = data.get("args")
    if args is None:
        args = {}
    if not isinstance(args, dict | list):
        raise InvalidInput(f"{origin}: `args` must be a mapping (by name) or a list (in order)")
    resolved = resolve(args, origin=origin, file=file, components=components, where="args")
    assert isinstance(resolved, dict | list)
    return call, resolved


def check(action: Action) -> None:
    """Import and check every component in the action's arguments."""
    check_nested(action.args)


def to_record(action: Action) -> ActionRecord:
    args = plain(action.args)
    assert isinstance(args, dict | list)
    return ActionRecord(target=action.target, call=action.call, args=args)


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
    parts = action.call.split(".")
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


async def invoke(call: Call, by_id: Mapping[str, object]) -> tuple[object, list[object]]:
    """Build the components in the arguments, check them, and call the method. `by_id` holds the
    scenario's components. Returns what the method returned (not yet observed) and the
    instances built for it, which the caller closes after observing. If anything fails, those
    instances are closed here."""
    star = call.star
    built, instances = await build_within([call.deferred, star if call.star_deferred else []], by_id)
    try:
        arguments = call.data | validate_built(call.signature, call.deferred, built, where=call.action.origin)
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
