"""Values as the run file keeps them, and the rule that a SecretStr comes from `!secret`."""

import dataclasses
import json
from collections.abc import Iterator

import pydantic_core
from pydantic import BaseModel, JsonValue, SecretStr

__all__ = ["secrets_in", "to_json"]


def to_json(value: object) -> tuple[JsonValue, str | None]:
    """`value` as JSON (through pydantic: models, dataclasses, enums, dates, paths and more), or
    (None, its repr) when it has no JSON form."""
    try:
        if isinstance(value, BaseModel):
            jsonable: JsonValue = value.model_dump(mode="json")
        else:
            jsonable = pydantic_core.to_jsonable_python(value)
        json.dumps(jsonable)
    except (pydantic_core.PydanticSerializationError, TypeError, ValueError):
        return None, repr(value)
    return jsonable, None


def secrets_in(value: object, *, skip: frozenset[int] = frozenset()) -> Iterator[SecretStr]:
    """Every SecretStr in `value`: through dicts, lists, tuples, sets, pydantic models and
    dataclasses. Objects whose id is in `skip` (instances built from components, which checked
    their own) are not entered."""
    seen: set[int] = set()

    def walk(item: object) -> Iterator[SecretStr]:
        if id(item) in skip or id(item) in seen:
            return
        seen.add(id(item))
        if isinstance(item, SecretStr):
            yield item
        elif isinstance(item, dict):
            for each in item.values():
                yield from walk(each)
        elif isinstance(item, list | tuple | set | frozenset):
            for each in item:
                yield from walk(each)
        elif isinstance(item, BaseModel):
            for name in type(item).model_fields:
                yield from walk(getattr(item, name, None))
        elif dataclasses.is_dataclass(item) and not isinstance(item, type):
            for each in dataclasses.fields(item):
                yield from walk(getattr(item, each.name, None))

    yield from walk(value)
