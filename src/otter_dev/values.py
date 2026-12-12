"""Values as the run file keeps them."""

import json

import pydantic_core
from pydantic import BaseModel, JsonValue

__all__ = ["to_json"]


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
