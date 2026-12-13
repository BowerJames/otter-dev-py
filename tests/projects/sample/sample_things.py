"""A small project for otter-dev's tests: plain Python that imports nothing from otter-dev."""

import logging
import multiprocessing
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, SecretStr

CLOSED: list[str] = []
"""What has been closed, in order, so tests can check clean-up."""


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
