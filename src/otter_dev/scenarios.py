"""Scenarios: a sequence of actions in one file.

    # <root>/scenarios/overdraw.yaml
    actions:
      - open-account              # an action file, named as after -a; no tag
      - method: withdraw          # or an action written here
        args: {amount: 80}

A scenario is a list of actions and nothing more: it says nothing of the component, so the same one
runs against any component with those methods. It is expanded when it is loaded, so the rest of a
run sees only actions, and the run file holds those.

An action is named by a reference (below the root's actions/) or a path, relative to the scenario
file. A string here can only name an action, so it needs no tag; `!ref` always means a component.
"""

from pathlib import Path

from otter_dev.actions import Action, load_action, parse_action
from otter_dev.components import Components
from otter_dev.errors import InvalidInput
from otter_dev.files import Ref, locate, read_file
from otter_dev.settings import display_path

__all__ = ["is_scenario", "load_scenario"]


def is_scenario(data: dict[str, object]) -> bool:
    """Whether `data`, as read from a file, is written as a scenario. Its actions aren't looked at,
    so it may still not load."""
    return set(data) == {"actions"} and isinstance(data["actions"], list)


def load_scenario(target: str, *, scenarios: Path, actions: Path, components: Components, cwd: Path) -> list[Action]:
    """The actions of the scenario `target` names: a reference below `scenarios` or a path (from
    `cwd`)."""
    path = locate(target, folder=scenarios, relative_to=cwd, what="scenario")
    data = read_file(path)
    origin = str(display_path(path))
    if unknown := sorted(set(data) - {"actions"}):
        raise InvalidInput(f"{origin}: unknown keys {', '.join(unknown)}; a scenario has only `actions`")
    steps = data.get("actions")
    if not isinstance(steps, list) or not steps:
        raise InvalidInput(f"{origin}: `actions` must be a list of at least one action")
    return [
        _step(step, origin=f"{origin}, action {number}", here=path.parent, actions=actions, components=components)
        for number, step in enumerate(steps, start=1)
    ]


def _step(step: object, *, origin: str, here: Path, actions: Path, components: Components) -> Action:
    if isinstance(step, str):
        try:
            return load_action(step, actions=actions, components=components, relative_to=here)
        except InvalidInput as exc:
            raise InvalidInput(f"{origin}: {exc}") from exc
    if isinstance(step, dict):
        data = {str(key): value for key, value in step.items()}
        return parse_action(data, name=None, origin=origin, here=here, components=components)
    if isinstance(step, Ref):
        raise InvalidInput(f"{origin}: name an action without a tag: {step.target}")
    raise InvalidInput(f"{origin}: write an action's name, or a mapping with `method` and `args`")
