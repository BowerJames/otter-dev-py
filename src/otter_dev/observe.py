"""Observing what a call returned: by what it is, not by how the method was defined.

- an awaitable is awaited, and what it gives is observed in turn;
- an async iterator is iterated to the end, then closed: each item is observed;
- a sync iterator (a generator) likewise; a generator's return value is the result;
- anything else, a list or None included, is the result.

Awaiting, iterating and closing run the project's code, so an exception from them is reported as
ProjectRaised; an exception from `on_item` (otter-dev's own code) is not.
"""

import inspect
from collections.abc import AsyncIterator, Callable, Iterator
from typing import cast

from otter_dev.errors import During, ProjectRaised

__all__ = ["observe"]


async def observe(returned: object, on_item: Callable[[object], None], *, during: During = "action") -> object:
    """Observe `returned`; each item goes to `on_item`. Returns the result (None after an async
    iterator)."""
    value = returned
    while inspect.isawaitable(value):
        try:
            value = await value
        except Exception as exc:
            raise ProjectRaised(during, exc) from exc
    if hasattr(value, "__anext__"):
        await _async(cast(AsyncIterator[object], value), on_item, during)
        return None
    if hasattr(value, "__next__"):
        return _sync(cast(Iterator[object], value), on_item, during)
    return value


async def _async(iterator: AsyncIterator[object], on_item: Callable[[object], None], during: During) -> None:
    try:
        while True:
            try:
                item = await iterator.__anext__()
            except StopAsyncIteration:
                break
            except Exception as exc:
                raise ProjectRaised(during, exc) from exc
            on_item(item)
    except BaseException:
        await _aclose(iterator, during, quiet=True)
        raise
    await _aclose(iterator, during, quiet=False)


def _sync(iterator: Iterator[object], on_item: Callable[[object], None], during: During) -> object:
    result: object = None
    try:
        while True:
            try:
                item = next(iterator)
            except StopIteration as stop:
                result = stop.value
                break
            except Exception as exc:
                raise ProjectRaised(during, exc) from exc
            on_item(item)
    except BaseException:
        _close(iterator, during, quiet=True)
        raise
    _close(iterator, during, quiet=False)
    return result


async def _aclose(iterator: object, during: During, *, quiet: bool) -> None:
    close = getattr(iterator, "aclose", None)
    if not callable(close):
        return
    try:
        await close()
    except Exception as exc:
        if not quiet:  # an error already on its way out matters more
            raise ProjectRaised(during, exc) from exc


def _close(iterator: object, during: During, *, quiet: bool) -> None:
    close = getattr(iterator, "close", None)
    if not callable(close):
        return
    try:
        close()
    except Exception as exc:
        if not quiet:
            raise ProjectRaised(during, exc) from exc
