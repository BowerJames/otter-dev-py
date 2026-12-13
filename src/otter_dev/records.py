"""The run file: `<root>/runs/<scenario>_<time>_<id>.jsonl`, one JSON object per line, each with a
`kind`.

    run         the run's id, when it started, the scenario's name, and the run it is a rerun of
    scenario    the scenario, written out in full: its components, and its actions in order
    start       an action starts
    log         something logged through Python's logging, in order with the lines around it
    item        a value the action's call yielded (0 or more)
    result      the action finished: what the call returned
    error       the project's code raised, or an input didn't fit: during build, action or close
    end         the run ended: ok, error or interrupted

The scenario line comes before anything is built or called, and is a scenario as a file could hold
it, with nothing left in other files: `!ref` is written as the `!component` it named, an action from
a file as its call and arguments, `!env` as its value, `!secret` as `{"!secret": NAME}`. The names in
the `run` line are labels for people; nothing is looked up by them, and the run that `rerun_of` names
may be gone. A file without an `end` line
belongs to a run still going, or one that died.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

__all__ = [
    "ActionRecord",
    "ActionResult",
    "ActionStarted",
    "Failure",
    "Item",
    "Logged",
    "RunEnded",
    "RunLine",
    "RunStarted",
    "ScenarioRecord",
    "Status",
]

Status = Literal["ok", "error", "interrupted"]


class _Line(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RunStarted(_Line):
    model_config = ConfigDict(extra="ignore", frozen=True)  # files from before runs were scenarios have more

    kind: Literal["run"] = "run"
    id: str = Field(description="The run's id, a UUID; the file's name ends in its first 8 characters.")
    started_at: datetime = Field(description="When the run started (UTC).")
    scenario: str | None = Field(default=None, description="The scenario's name.")
    set: dict[str, str] = Field(default={}, description="The components given with --set, and their files.")
    rerun_of: str | None = Field(default=None, description="The id of the run that this is a rerun of.")


class ActionRecord(BaseModel):
    """An action of the scenario, as an entry in a scenario file."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    target: str = Field(description="The id of the component to act on.")
    call: str = Field(description="The method to call; may be a dotted path.")
    args: dict[str, JsonValue] | list[JsonValue] = Field(description="Its arguments: by name, or in order.")


class ScenarioRecord(_Line):
    kind: Literal["scenario"] = "scenario"
    components: dict[str, JsonValue] = Field(description="Each component by id, as a `!component`, in full.")
    actions: list[ActionRecord] = Field(description="The actions, in order.")


class ActionStarted(_Line):
    kind: Literal["start"] = "start"
    action: int = Field(ge=1)
    at: datetime


class Logged(_Line):
    kind: Literal["log"] = "log"
    action: int | None = Field(ge=1, description="The action going on; null while building or closing the components.")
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
    action: int | None = Field(ge=1, description="The action; null while building or closing the scenario's components.")
    id: str | None = Field(default=None, description="The component being built or closed; null in an action.")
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
    RunStarted | ScenarioRecord | ActionStarted | Logged | Item | ActionResult | Failure | RunEnded,
    Field(discriminator="kind"),
]
