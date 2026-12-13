"""Starting runs for the page, each as an `otter-dev run` or `rerun` of its own.

So the project's code never gets into the server, a run is what the command would do, and code that
was changed since the last run is read anew. A run is given the server's environment and folder. It
isn't in the terminal's reach, so stopping it is up to the page, and to the server when that ends.
"""

import asyncio
import contextlib
import json
import os
import signal
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = ["Launcher", "NotStarted"]

_CHUNK = 1 << 16
_LAST = 20_000
"""How many bytes of the end of stderr are kept, to say why a run didn't start."""


class NotStarted(Exception):
    """The command ended, or took too long, before there was a run. Says why."""


@dataclass(eq=False)
class _Started:
    process: asyncio.subprocess.Process
    run: asyncio.Future[str]
    """The run's id, once the command has printed it."""
    errors: bytearray = field(default_factory=bytearray)
    reading: list[asyncio.Task[None]] = field(default_factory=list)
    stops: int = 0

    def signal(self) -> None:
        """As Ctrl-C does: once lets the run close what it built, twice stops that too. It reaches the
        processes the run started, as it would in a terminal. More than that kills it."""
        self.stops += 1
        with contextlib.suppress(ProcessLookupError):
            if sys.platform == "win32":
                self.process.terminate()
            else:
                os.killpg(self.process.pid, signal.SIGINT if self.stops <= 2 else signal.SIGKILL)


class Launcher:
    def __init__(self, folder: Path, *, patience: float = 120, grace: float = 5) -> None:
        """`folder`: where the commands are run. `patience`: the seconds one has to start its run,
        which is after importing the project's code. `grace`: those each has to stop at the end."""
        self.folder = folder
        self.patience = patience
        self.grace = grace
        self._all: set[_Started] = set()
        self._watching: set[asyncio.Task[None]] = set()

    def is_going(self, run_id: str) -> bool:
        """Whether the run was started here and its process is still there."""
        return self._find(run_id) is not None

    async def start(self, command: str, name: str) -> str:
        """Start `otter-dev <command> <name>`. Returns the new run's id once there is one."""
        # -P: without it, `-m` puts the folder first on the import path, which the command doesn't.
        # --json: the first line the command prints is then the `run` line.
        argv = [sys.executable, "-P", "-m", "otter_dev", command, "--json", "--", name]
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=self.folder,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        started = _Started(process, asyncio.get_running_loop().create_future())
        started.reading = [asyncio.create_task(_read_out(started)), asyncio.create_task(_read_errors(started))]
        self._all.add(started)
        watching = asyncio.create_task(self._watch(started))
        self._watching.add(watching)
        watching.add_done_callback(self._watching.discard)

        either: list[asyncio.Future[Any]] = [started.run, watching]
        await asyncio.wait(either, timeout=self.patience, return_when=asyncio.FIRST_COMPLETED)
        if started.run.done():
            return started.run.result()
        if not watching.done():
            while not watching.done():
                started.signal()
                await asyncio.wait({watching}, timeout=1)
            raise NotStarted(f"it was stopped, as it hadn't started after {self.patience:g} seconds")
        raise NotStarted(_why(started))

    def stop(self, run_id: str) -> bool:
        """Ask a run started here to stop. False if it isn't going."""
        found = self._find(run_id)
        if found is not None:
            found.signal()
        return found is not None

    async def close(self) -> None:
        """Stop every run started here, as nothing else could once the server has gone."""
        while self._watching:
            self.interrupt()
            await asyncio.wait(self._watching, timeout=self.grace)

    def interrupt(self) -> None:
        for started in tuple(self._all):
            started.signal()

    def _find(self, run_id: str) -> _Started | None:
        # Asked from other threads too, so not while going through the set itself.
        return next((each for each in tuple(self._all) if each.run.done() and each.run.result() == run_id), None)

    async def _watch(self, started: _Started) -> None:
        """Until the process has ended and what it printed is read. Something it started may go on
        and keep its output open, which isn't waited for."""
        await started.process.wait()
        self._all.discard(started)
        await asyncio.wait(started.reading, timeout=1)
        for task in started.reading:
            task.cancel()


async def _read_out(started: _Started) -> None:
    """Find the `run` line, before which the project may print its own. What follows is in the run
    file, and is only read so that the command can go on printing it."""
    assert started.process.stdout is not None
    rest = b""
    while chunk := await started.process.stdout.read(_CHUNK):
        if started.run.done():
            continue
        *whole, rest = (rest + chunk).split(b"\n")
        for line in whole:
            if (run_id := _run_id(line)) is not None:
                started.run.set_result(run_id)
                rest = b""
                break


async def _read_errors(started: _Started) -> None:
    assert started.process.stderr is not None
    while chunk := await started.process.stderr.read(_CHUNK):
        started.errors += chunk
        del started.errors[:-_LAST]


def _run_id(line: bytes) -> str | None:
    try:
        data = json.loads(line)
    except ValueError:
        return None
    return data["id"] if isinstance(data, dict) and data.get("kind") == "run" and isinstance(data.get("id"), str) else None


def _why(started: _Started) -> str:
    text = started.errors.decode("utf-8", "replace").strip()
    return text.removeprefix("error: ") or f"it ended with exit code {started.process.returncode}, and said nothing"
