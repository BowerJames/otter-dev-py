"""The run file: `<root>/runs/<id>.jsonl`, one JSON object per line, each with a `kind`.

    run         id, started_at, and how many actions it has
    component   the component (import path), its id and its config, written out in full
    action      one per action, in order: method and args, written out in full
    start       an action starts
    log         something logged through Python's logging, in order with the lines around it
    item        a value the action's call yielded (0 or more)
    result      the action finished: what the call returned
    error       the project's code raised, or an input didn't fit: during build, action or close
    end         the run ended: ok, error or interrupted

The component and action lines come before anything is built or called, and hold configs, never
file names: `!ref` is written as the `!component` it named, `!env` as its value, `!secret` as
`{"!secret": NAME}`. A component with an id is written out where it first appears, and as
`{"!shared": ID}` after that. A file without an `end` line belongs to a run still going, or one that died.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

__all__ = [
    "ActionRecord",
    "ActionResult",
    "ActionStarted",
    "ComponentRecord",
    "Failure",
    "Item",
    "Logged",
    "RunEnded",
    "RunLine",
    "RunStarted",
    "Status",
]

Status = Literal["ok", "error", "interrupted"]


class _Line(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RunStarted(_Line):
    kind: Literal["run"] = "run"
    id: str = Field(description="The run's id, a UUID; the file is <id>.jsonl.")
    started_at: datetime = Field(description="When the run started (UTC).")
    actions: int | None = Field(
        default=None, ge=0, description="How many action lines follow; null in files from before this was kept."
    )


class ComponentRecord(_Line):
    kind: Literal["component"] = "component"
    component: str = Field(description="The factory, as an import path: module:attribute.")
    config: dict[str, JsonValue] = Field(description="Its arguments, written out in full.")
    id: str | None = Field(default=None, description="Its id, if it has one.")


class ActionRecord(_Line):
    kind: Literal["action"] = "action"
    action: int = Field(ge=1, description="1 for the first action.")
    method: str = Field(description="The method called on the built instance; may be a dotted path.")
    args: dict[str, JsonValue] | list[JsonValue] = Field(description="Its arguments: by name, or in order.")


class ActionStarted(_Line):
    kind: Literal["start"] = "start"
    action: int = Field(ge=1)
    at: datetime


class Logged(_Line):
    kind: Literal["log"] = "log"
    action: int | None = Field(ge=1, description="The action going on; null while building or closing the component.")
    at: datetime
    level: str = Field(description="The level's name, e.g. WARNING.")
    logger: str = Field(description="The logger's name.")
    message: str
    traceback: str | None = Field(default=None, description="The exception logged with it, if any.")


class Item(_Line):
    kind: Literal["item"] = "item"
    action: int = Field(ge=1)
    at: datetime
    value: JsonValue = Field(default=None, description="The item as JSON.")
    repr: str | None = Field(default=None, description="Its repr, when it has no JSON form.")


class ActionResult(_Line):
    kind: Literal["result"] = "result"
    action: int = Field(ge=1)
    value: JsonValue = Field(default=None, description="What the call returned, as JSON.")
    repr: str | None = Field(default=None, description="Its repr, when it has no JSON form.")
    items: int = Field(ge=0, description="How many items the call yielded.")
    duration_seconds: float = Field(ge=0)


class Failure(_Line):
    kind: Literal["error"] = "error"
    during: Literal["build", "action", "close"]
    action: int | None = Field(ge=1, description="The action; null while building or closing for the whole run.")
    id: str | None = Field(
        default=None, description="Which component with an id was being built or closed; null for the run's own."
    )
    type: str = Field(description="The exception's type, qualified: module.Name.")
    message: str
    traceback: str | None = Field(default=None, description="Where the project's code raised it.")
    duration_seconds: float = Field(ge=0)


class RunEnded(_Line):
    kind: Literal["end"] = "end"
    status: Status
    error: str | None = Field(default=None, description="What went wrong, when status is error.")
    ended_at: datetime


RunLine = Annotated[
    RunStarted | ComponentRecord | ActionRecord | ActionStarted | Logged | Item | ActionResult | Failure | RunEnded,
    Field(discriminator="kind"),
]
