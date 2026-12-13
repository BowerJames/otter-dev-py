"""Reading a run file's lines, and going on as they are written."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path

__all__ = ["follow"]

_CHUNK = 1 << 20
_EVERY = 0.2
"""Seconds between looks for more."""


async def follow(path: Path, *, after: int = 0, stopping: Callable[[], bool] = lambda: False) -> AsyncIterator[list[tuple[int, str]]]:
    """The lines of a run file with their numbers (from 1), a batch at a time: those there are
    beyond the first `after`, then new ones as they are written. Over when the run has ended, when its
    file is removed, or when `stopping`. A line counts once it is whole."""
    number = 0
    last = rest = b""
    with path.open("rb") as file:
        while not stopping():
            chunk = file.read(_CHUNK)
            if not chunk:
                if _is_end(last) or not path.exists():
                    return
                await asyncio.sleep(_EVERY)
                continue
            *whole, rest = (rest + chunk).split(b"\n")
            if not whole:
                continue
            last = whole[-1]
            batch = [(index, line.decode("utf-8", "replace")) for index, line in enumerate(whole, start=number + 1) if index > after]
            number += len(whole)
            if batch:
                yield batch


def _is_end(line: bytes) -> bool:
    try:
        data = json.loads(line)
    except ValueError:
        return False
    return isinstance(data, dict) and data.get("kind") == "end"
