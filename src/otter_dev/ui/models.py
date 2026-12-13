"""What the server sends to the page. The page's types are generated from these (scripts/build-ui.sh)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

__all__ = [
    "Project",
    "Run",
    "RunDetail",
    "RunStatus",
    "ScenarioDetail",
    "ScenarioSummary",
    "Setup",
    "SetupAction",
    "SetupComponent",
    "Variable",
]

RunStatus = Literal["ok", "error", "interrupted", "running"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Project(_Model):
    name: str
    path: str
    root: str = Field(description="The root, from the project's folder if it is inside it.")
    recording: bool = Field(description="Whether runs are recorded, unless a command's environment says otherwise.")


class SetupComponent(_Model):
    id: str
    factory: str
    config: JsonValue = Field(
        description="Its arguments, with tags as one-key mappings. A `!component` in it also has a `file`, if it is in another."
    )
    file: str | None = Field(description="The file it is written in. None for a run's: its run file has all of it.")
    uses: list[str] = Field(description="The ids it uses, anywhere in its config.")


class SetupAction(_Model):
    target: str
    call: str
    args: JsonValue
    file: str | None = Field(description="What names the file its call is in, if it is in one.")
    uses: list[str] = Field(description="The ids its arguments use.")


class Variable(_Model):
    """An environment variable that a setup reads."""

    name: str
    secret: bool
    is_set: bool = Field(description="Whether it is set for the server, which may differ from where runs are started.")
    value: str | None = Field(description="Never given for a secret.")


class Setup(_Model):
    """What a scenario builds and does, from its files or from a run file."""

    components: list[SetupComponent] = Field(description="In the order they are built.")
    actions: list[SetupAction]
    variables: list[Variable]


class Run(_Model):
    id: str
    path: str
    started_at: datetime
    ended_at: datetime | None
    status: RunStatus = Field(description="`running` if it has no end: it is still going, or it died.")
    may_be_running: bool
    error: str | None
    scenario: str | None = Field(description="None for a run from before runs were scenarios.")
    set: dict[str, str]
    rerun_of: str | None
    actions: int | None
    lines: int


class RunDetail(_Model):
    run: Run
    setup: Setup | None
    setup_error: str | None = Field(description="Why there is no setup, if it was recorded but can't be read.")
    original: Run | None = Field(description="The run it is a rerun of, if that is still there.")
    reruns: list[Run]


class ScenarioSummary(_Model):
    name: str
    path: str
    error: str | None
    components: int
    actions: int
    runs: int
    last_run: Run | None


class ScenarioDetail(_Model):
    name: str
    path: str
    error: str | None
    setup: Setup | None
    runs: list[Run] = Field(description="Every run of a scenario with this name, newest first.")
