"""A small project for otter-dev's tests: plain Python that imports nothing from otter-dev."""

import asyncio
import logging
import multiprocessing
import threading
from collections.abc import AsyncIterator, Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, SecretStr

CLOSED: list[str] = []
"""What has been closed, in order, so tests can check clean-up."""

BUILT: list[str] = []
"""The Parts that have been built, in order."""


class Counter:
    def __init__(self, start: int = 0, step: int = 1, name: str = "counter") -> None:
        self.value = start
        self.step = step
        self.name = name

    def add(self, n: int) -> int:
        self.value += n
        return self.value

    def count_to(self, n: int) -> Iterator[int]:
        for _ in range(n):
            self.value += self.step
            yield self.value
        return f"counted to {self.value}"

    async def tick(self, times: int) -> AsyncIterator[dict[str, int]]:
        for _ in range(times):
            self.value += self.step
            yield {"value": self.value}

    async def total(self) -> int:
        return self.value

    def absorb(self, other: "Counter") -> int:
        self.value += other.value
        return self.value

    def fail(self, message: str) -> None:
        raise ValueError(message)

    def _secret(self) -> None:
        raise AssertionError("private methods must not be callable")

    def close(self) -> None:
        CLOSED.append(self.name)


async def async_counter(start: int = 0) -> Counter:
    return Counter(start=start, name="async")


def greeter(name: str, punctuation: str = "!") -> Callable[[str], str]:
    def greet(other: str, /) -> str:
        return f"{name} greets {other}{punctuation}"

    return greet


class Pair:
    def __init__(self, left: Counter, right: Counter) -> None:
        self.left = left
        self.right = right

    def totals(self) -> list[int]:
        return [self.left.value, self.right.value]

    def close(self) -> None:
        CLOSED.append("pair")


class Holder:
    def __init__(self, counter: Counter) -> None:
        self.counter = counter


class Speaker(Protocol):
    def speak(self) -> str: ...


def chorus(speakers: list[Speaker]) -> int:
    return len(speakers)


class Style(BaseModel):
    word: str
    times: int = 1


def shout(style: Style) -> str:
    return " ".join([style.word.upper()] * style.times)


class Client:
    def __init__(self, base_url: str, api_key: SecretStr) -> None:
        self.base_url = base_url
        self.api_key = api_key

    def describe(self) -> dict[str, object]:
        return {"base_url": self.base_url, "key_length": len(self.api_key.get_secret_value())}


def broken(reason: str) -> Counter:
    raise RuntimeError(reason)


class Unclosable:
    def close(self) -> None:
        raise OSError("cannot close")

    def ping(self) -> str:
        return "pong"


LOG = logging.getLogger("sample.noisy")


class Noisy:
    """Logs at every stage; `configure` sets logging up as an app would."""

    def __init__(self, configure: bool = False) -> None:
        if configure:
            logging.basicConfig(level=logging.INFO, format="APP %(message)s")
        LOG.warning("building")

    def work(self) -> Iterator[int]:
        LOG.info("starting")
        yield 1
        LOG.warning("%s way", "half")
        yield 2

    def swallow(self) -> str:
        try:
            raise ValueError("hidden")
        except ValueError:
            LOG.exception("carrying on")
        return "fine"

    def misuse(self) -> None:
        LOG.warning("%d items", "no")
        LOG.warning("odd name \udcff")

    def in_threads(self, threads: int, each: int) -> Iterator[int]:
        def log(thread: int) -> None:
            for n in range(each):
                LOG.warning("thread %d: %d", thread, n)

        started = [threading.Thread(target=log, args=(n,)) for n in range(threads)]
        for thread in started:
            thread.start()
        yield from range(each)
        for thread in started:
            thread.join()

    def close(self) -> None:
        LOG.warning("closing")


@dataclass
class Tool:
    name: str
    run: Callable[..., object]


class Executor:
    def __init__(self, tools: list[Tool]) -> None:
        self.tools = {tool.name: tool for tool in tools}

    def execute(self, name: str, arguments: dict[str, object]) -> object:
        return self.tools[name].run(**arguments)

    def execute_elsewhere(self, name: str, arguments: dict[str, object]) -> object:
        """In a new process, which has to import the tool's code for itself."""
        with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as pool:
            return pool.submit(self.tools[name].run, **arguments).result()


class Loop:
    """Calls its first tool on its second turn, and stops when it is told to."""

    def __init__(self, tools: list[Tool]) -> None:
        self.tools = tools

    async def run(self, abort: asyncio.Event, turns: int = 4) -> AsyncIterator[str]:
        for turn in range(1, turns + 1):
            if abort.is_set():
                yield "aborted"
                return
            yield f"turn {turn}"
            if turn == 2:
                self.tools[0].run()


class Part:
    """Holds whatever it is given, and can say which things are one object."""

    def __init__(self, name: str = "part", uses: dict[str, object] | None = None) -> None:
        self.name = name
        self.uses = uses or {}
        BUILT.append(name)

    def same(self, first: str, second: str) -> bool:
        return self.uses[first] is self.uses[second]

    def uses_it(self, name: str, other: object) -> bool:
        return self.uses[name] is other

    def is_me(self, other: object) -> bool:
        return self is other

    def mark(self, other: "Part") -> int:
        """How many times `other` has been marked."""
        other.uses["marks"] = marks = int(str(other.uses.get("marks", 0))) + 1
        return marks

    def write(self, log: list[str], text: str) -> int:
        log.append(text)
        return len(log)

    def write_all(self, *logs: list[str]) -> list[int]:
        return [self.write(log, "all") for log in logs]

    def count(self, log: Iterable[str]) -> int:
        return len(list(log))

    def join(self, logs: list[list[str]]) -> int:
        return len(logs)

    def freeze(self, log: tuple[str, ...]) -> int:
        return len(log)

    def close(self) -> None:
        CLOSED.append(self.name)
        if self.name == "unclosable":
            raise OSError("cannot close")
