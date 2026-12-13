"""Printing, to readers that may go away.

In `otter-dev run greet | head -1`, `head` exits once it has its line, and the next print fails. That
is neither otter-dev's bug nor the project's, so from then on what is printed to that stream is
dropped. `is_read` says whether stdout still has a reader, for a command to decide whether to go on.
"""

import os
import sys
from typing import TextIO

__all__ = ["flush", "is_read", "note", "out"]

_unread: set[int] = set()
"""The file descriptors whose readers have gone."""


def out(line: str) -> None:
    """Print what the command is for, on stdout."""
    _print(line, sys.stdout)


def note(line: str, *, end: str = "\n") -> None:
    """Print a marker, note or error on stderr, after what is already on stdout."""
    _print("", sys.stdout, end="")
    _print(line, sys.stderr, end=end)


def flush() -> None:
    """Print what is still held back, before Python does it on exiting and fails with a traceback."""
    for stream in (sys.stdout, sys.stderr):
        _print("", stream, end="")


def is_read() -> bool:
    """Whether stdout still has a reader, as far as printing to it has shown."""
    return not _unread or sys.stdout.fileno() not in _unread


def _print(text: str, stream: TextIO, *, end: str = "\n") -> None:
    try:
        print(text, file=stream, end=end, flush=True)
    except BrokenPipeError:
        # Point the stream itself at nothing, so what the project prints is dropped as well.
        nothing = os.open(os.devnull, os.O_WRONLY)
        os.dup2(nothing, stream.fileno())
        os.close(nothing)
        _unread.add(stream.fileno())
