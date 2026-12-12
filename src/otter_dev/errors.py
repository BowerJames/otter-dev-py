"""The two kinds of failure otter-dev tells apart (a third, a bug in otter-dev, is any other exception).

- `InvalidInput`: something the user wrote is wrong (a file, a reference, a value, a setting). The
  command prints `error: ...` and exits 2.
- `ProjectRaised`: the project's own code raised (building, an action, closing). It is an
  observation, recorded in the run file; the command prints one line and exits 1.

Projects never see or import these: they are how otter-dev reports, not an interface.
"""

from typing import Literal

__all__ = ["During", "InvalidInput", "ProjectRaised", "qualified_name"]

During = Literal["import", "build", "action", "close"]


class InvalidInput(Exception):
    """Something the user wrote is wrong. The message says what and where, and never includes a
    value that was given (it could be a secret)."""


class ProjectRaised(Exception):
    """The project's code raised `error` while otter-dev was `during` something."""

    def __init__(self, during: During, error: Exception) -> None:
        super().__init__(f"{qualified_name(type(error))}: {error}")
        self.during: During = during
        self.error = error


def qualified_name(kind: type) -> str:
    """`module.Qualname`, or just the name for built-in exceptions."""
    if kind.__module__ == "builtins":
        return kind.__qualname__
    return f"{kind.__module__}.{kind.__qualname__}"
