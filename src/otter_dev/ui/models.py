"""What the server sends to the page. The page's types are generated from these (scripts/build-ui.sh)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

__all__ = [
    "Started",
    "Choice",
    "CleanUp",
    "Deleted",
    "Everything",
    "Folder",
    "Kept",
    "ToDelete",
    "File",
    "Link",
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
        description="Its arguments, with tags as one-key mappings. A `!component` in it also has a `file`, if it is in another, and its `note`."
    )
    file: str | None = Field(description="The file it is written in. None for a run's: its run file has all of it.")
    uses: list[str] = Field(description="The ids it uses, anywhere in its config.")
    note: str | None = Field(description="The comments on it, in the scenario and at the top of its own file.")


class SetupAction(_Model):
    target: str
    call: str
    args: JsonValue
    file: str | None = Field(description="What names the file its call is in, if it is in one.")
    uses: list[str] = Field(description="The ids its arguments use.")
    note: str | None = Field(description="The comments on it, in the scenario and at the top of its own file.")


class Variable(_Model):
    """An environment variable that a setup reads."""

    name: str
    secret: bool
    is_set: bool = Field(description="Whether it is set for the server, which may differ from where runs are started.")
    value: str | None = Field(description="Never given for a secret.")


class Setup(_Model):
    """What a scenario builds and does, from its files or from a run file."""

    about: str | None = Field(description="The comment at the top of the scenario's file.")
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
    can_stop: bool = Field(description="Whether it was started from the page and is still going.")
    error: str | None
    scenario: str | None = Field(description="None for a run from before runs were scenarios.")
    set: dict[str, str]
    rerun_of: str | None
    actions: int | None
    lines: int


class RunDetail(_Model):
    run: Run
    setup: Setup | None
    has_notes: bool = Field(
        description="Whether the setup has the notes of the scenario's file. A run file has none, so only if the scenario is still as it was run."
    )
    setup_error: str | None = Field(description="Why there is no setup, if it was recorded but can't be read.")
    original: Run | None = Field(description="The run it is a rerun of, if that is still there.")
    reruns: list[Run]


class Started(_Model):
    id: str = Field(description="The new run's.")


class Kept(_Model):
    path: str
    reason: str


class Choice(_Model):
    """Runs to delete, by their paths."""

    paths: list[str]
    kept: list[Kept] = Field(description="Those it would be too, but that can't be deleted.")


class Folder(_Model):
    path: str
    paths: list[str] = Field(description="The files in it to delete.")


class Everything(_Model):
    folders: list[Folder]
    kept: list[Kept]


class CleanUp(_Model):
    """What could be deleted, for each way to say what should be."""

    runs: list[Run] = Field(description="Every run, newest first.")
    older: Choice = Field(description="Runs older than the days asked for.")
    beyond: Choice = Field(description="All but as many of the newest runs as asked for.")
    failed: Choice
    every: Choice
    everything: Everything


class ToDelete(_Model):
    paths: list[str] = Field(description="As `CleanUp` or a run has them. Any other is ignored.")


class Deleted(_Model):
    count: int
    kept: list[Kept] = Field(description="Those of the paths that can't be deleted.")


class ScenarioSummary(_Model):
    name: str
    path: str
    about: str | None
    error: str | None
    components: int
    actions: int
    runs: int
    last_run: Run | None


class Link(_Model):
    """Where a file names another one."""

    kind: Literal["component", "action"]
    name: str = Field(description="As written: a reference or a path.")
    path: str


class File(_Model):
    path: str
    text: str
    links: list[Link]


class ScenarioDetail(_Model):
    name: str
    path: str
    error: str | None
    setup: Setup | None
    files: list[File] = Field(description="The scenario's file, and then each one it is written in besides.")
    runs: list[Run] = Field(description="Every run of a scenario with this name, newest first.")
    as_it_is: str | None = Field(description="The id of the newest run of the scenario as it is now, if there is one.")
