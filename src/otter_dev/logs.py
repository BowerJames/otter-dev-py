"""Capturing what the project logs through Python's `logging`, without changing how it logs.

The capture is a log record factory, which sees every record as it is created. A handler on the root
logger would be simpler but gets in the project's way: with one there, `basicConfig` does nothing and
warnings no longer reach stderr by default, while `dictConfig` removes it. Handlers, formatters,
filters and propagation are left as the project has them.

Python creates a record only if its logger's level allows, which is WARNING unless something says
otherwise. `level` sets the root logger's for the duration; a level the project sets still wins for
the loggers it sets it on, and on the root logger if it does so later.
"""

import logging
import threading
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Literal

__all__ = ["LogLevel", "capture", "describe"]

LogLevel = Literal["debug", "info", "warning", "error"]


@contextmanager
def capture(on_record: Callable[[logging.LogRecord], None], *, level: LogLevel | None) -> Iterator[None]:
    """Pass every log record created inside the `with` to `on_record`, from whichever thread it was
    logged in, one at a time.

    The factory runs inside the project's logging calls, where an exception would look like the
    project's. So one from `on_record` (a bug in otter-dev, a full disk) is kept, ends the capture,
    and is raised when the `with` is left."""
    root = logging.getLogger()
    make, root_level = logging.getLogRecordFactory(), root.level
    lock = threading.RLock()
    capturing = True
    failed: Exception | None = None

    def factory(*args: object, **kwargs: object) -> logging.LogRecord:
        nonlocal capturing, failed
        record = make(*args, **kwargs)
        # makeLogRecord, for records from elsewhere, makes a blank one first: not something logged.
        if isinstance(record.name, str):
            with lock:
                if capturing:
                    try:
                        on_record(record)
                    except Exception as exc:
                        capturing, failed = False, exc
        return record

    logging.setLogRecordFactory(factory)
    if level is not None:
        root.setLevel(level.upper())
    try:
        yield
    finally:
        with lock:  # a thread the project left running may still be logging
            capturing = False
        logging.setLogRecordFactory(make)
        if level is not None:
            root.setLevel(root_level)
    if failed is not None:
        raise failed


def describe(record: logging.LogRecord) -> tuple[str, str | None]:
    """A record's message, and the traceback of the exception logged with it, if any."""
    try:
        message = record.getMessage()
    except Exception:  # arguments that don't fit the message: logging reports it, and goes on
        message = str(record.msg)
    message = message.encode("utf-8", "backslashreplace").decode("utf-8")  # e.g. an undecodable file name
    error = record.exc_info[1] if record.exc_info else None
    return message, "".join(traceback.format_exception(error)) if error is not None else None
