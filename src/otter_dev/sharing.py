"""Keeping a component that is used by its id the same object while arguments are checked.

Checking an argument against its type hint copies a plain list, dict, set or deque when the hint is
for one: `list[str]` gives a new list. For an instance used in several places, a copy would be wrong without
looking wrong, so the original is passed where that is possible, and anything else is an error.
Other objects pass through checking as they are.
"""

import dataclasses
from collections import deque
from collections.abc import Iterator

from pydantic import BaseModel

from otter_dev.errors import InvalidInput

__all__ = ["check_kept", "keep"]

_COPIED = (list, dict, set, deque)


def keep(given: object, checked: object, *, label: str, where: str) -> object:
    """What to pass where a shared instance, `given`, is the whole argument and checking it gave
    `checked`."""
    if checked is given or not isinstance(given, _COPIED):
        return checked
    if isinstance(checked, Iterator):  # the hint is Iterable: wrapped, to check each item as it comes
        return given
    if isinstance(given, type(checked)) and checked == given:
        return given
    raise InvalidInput(
        f"{where}: {label} is a {type(given).__name__} that would be converted to fit the type hint, so it wouldn't be shared"
    )


def check_kept(given: object, checked: object, *, label: str, where: str) -> None:
    """Refuse a shared instance, `given`, that was inside an argument and isn't in `checked`, what
    checking that argument gave."""
    if isinstance(given, _COPIED) and not any(each is given for each in _walk(checked, set())):
        raise InvalidInput(
            f"{where}: {label} is a {type(given).__name__} inside another value, where it would be copied, so it "
            f"wouldn't be shared; give it as an argument of its own, or loosen the type hint"
        )


def _walk(value: object, seen: set[int]) -> Iterator[object]:
    """`value` and everything in it."""
    if id(value) in seen:
        return
    seen.add(id(value))
    yield value
    parts: list[object] = []
    if isinstance(value, dict):
        parts = [*value.keys(), *value.values()]
    elif isinstance(value, list | tuple | set | frozenset | deque):
        parts = list(value)
    elif isinstance(value, BaseModel):
        parts = [part for _, part in value]
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        parts = [getattr(value, field.name, None) for field in dataclasses.fields(value)]
    for part in parts:
        yield from _walk(part, seen)
