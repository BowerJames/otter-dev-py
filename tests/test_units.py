"""The parts that are awkward to reach through the command line."""

import asyncio
import inspect
from collections.abc import AsyncIterator, Callable, Generator, Iterator
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from pathlib import Path
from typing import Protocol, runtime_checkable

import pytest
from pydantic import BaseModel, SecretStr

from otter_dev.errors import InvalidInput, ProjectRaised
from otter_dev.files import Env, Id, Inline, Ref, Secret, locate, read_file
from otter_dev.observe import observe
from otter_dev.runs import parse_age
from otter_dev.settings import recording, resolve_root
from otter_dev.signatures import signature_of
from otter_dev.values import to_json

# --- files ---------------------------------------------------------------------------------


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_tags_in_each_format(tmp_path: Path) -> None:
    expected = {"a": Ref("x:y"), "b": Inline({"factory": "m:f", "config": {}}), "c": Env("HOME"), "d": Secret("KEY"), "e": Id("x-1")}
    yaml_file = write(
        tmp_path / "c.yaml",
        "a: !ref x:y\nb: !component {factory: m:f, config: {}}\nc: !env HOME\nd: !secret KEY\ne: !id x-1\n",
    )
    json_file = write(
        tmp_path / "c.json",
        '{"a": {"!ref": "x:y"}, "b": {"!component": {"factory": "m:f", "config": {}}},'
        ' "c": {"!env": "HOME"}, "d": {"!secret": "KEY"}, "e": {"!id": "x-1"}}',
    )
    toml_file = write(
        tmp_path / "c.toml",
        'a = {"!ref" = "x:y"}\nb = {"!component" = {factory = "m:f", config = {}}}\n'
        'c = {"!env" = "HOME"}\nd = {"!secret" = "KEY"}\ne = {"!id" = "x-1"}\n',
    )
    for path in (yaml_file, json_file, toml_file):
        assert read_file(path) == expected, path


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("a: !component m:f\n", "!component takes a mapping .* use !ref"),
        ("a: !ref\n", "line 1: !ref needs a name"),
        ("a: !env not-a-name\n", "!env"),
        ("a: !id x:y\n", "!id 'x:y' is not an id"),
        ("a: !id {factory: m:f}\n", "!id takes a name"),
        ("a: !shared x\n", "line 1: !shared is now called !id"),
        ("a: !nope x\n", "line 1: unknown tag !nope; the tags are !component"),
        ("b: 1\na: {x: 1, y: 2, x: 3}\n", "line 2: 'x' is given twice"),
        ("a: [1\n", "invalid syntax"),
        ("- 1\n", "must be a mapping"),
        ("a: 2026-13-45\n", "invalid syntax: month must be in 1..12"),
    ],
)
def test_bad_files(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(InvalidInput, match=message):
        read_file(write(tmp_path / "c.yaml", text))


def test_a_key_given_twice_in_json(tmp_path: Path) -> None:
    with pytest.raises(InvalidInput, match="'a' is given twice"):
        read_file(write(tmp_path / "c.json", '{"x": {"a": 1, "a": 2}}'))


def test_yaml_merge_keys(tmp_path: Path) -> None:
    text = "base: &base {a: 1, b: 2}\nmore: {<<: *base, b: 3}\n"
    assert read_file(write(tmp_path / "c.yaml", text))["more"] == {"a": 1, "b": 3}


def test_a_file_that_is_not_text(tmp_path: Path) -> None:
    path = tmp_path / "c.yaml"
    path.write_bytes(b"a: \xff\n")
    with pytest.raises(InvalidInput, match="not UTF-8 text"):
        read_file(path)


def test_locate(tmp_path: Path) -> None:
    folder = tmp_path / "components"
    found = write(folder / "a" / "b.yaml", "factory: m:f\n")
    assert locate("a:b", folder=folder, relative_to=tmp_path, what="component") == found
    assert locate("components/a/b.yaml", folder=folder, relative_to=tmp_path, what="component") == found
    write(folder / "a" / "b.json", "{}")
    with pytest.raises(InvalidInput, match="ambiguous"):
        locate("a:b", folder=folder, relative_to=tmp_path, what="component")
    with pytest.raises(InvalidInput, match=r"no component 'a:c'.*there: a:b"):
        locate("a:c", folder=folder, relative_to=tmp_path, what="component")


# --- signatures ----------------------------------------------------------------------------


class Quacks(Protocol):
    def quack(self) -> str: ...


@runtime_checkable
class Checked(Protocol):
    def quack(self) -> str: ...


class Duck:
    def quack(self) -> str:
        return "quack"


def takes(a: int, /, b: str, *rest: int, c: float = 1.0, **extra: bool) -> None: ...


def test_binding_names_positions_and_extras() -> None:
    signature = signature_of(takes, "takes")
    bound = signature.bind([1, "x", 2, 3], where="here")
    assert bound.named == {"a": 1, "b": "x"} and bound.star == [2, 3]
    bound = signature.bind({"a": 1, "b": "x", "flag": True}, where="here")
    assert bound.named == {"a": 1, "b": "x", "flag": True}
    assert signature.validate({"flag": "yes"}, where="here") == {"flag": True}
    with pytest.raises(InvalidInput, match="needs 'b'"):
        signature.bind({"a": 1}, where="here")


def test_calling_positional_only_parameters_by_position() -> None:
    seen: list[object] = []

    def record(a: int, /, b: int, *rest: int) -> None:
        seen.extend([a, b, rest])

    signature = signature_of(record, "record")
    signature.call(record, {"a": 1, "b": 2}, [3])
    assert seen == [1, 2, (3,)]


def test_unknown_names_list_the_parameters() -> None:
    def only(a: int) -> None: ...

    with pytest.raises(InvalidInput, match="has no parameter 'z'; parameters: a"):
        signature_of(only, "only").bind({"z": 1}, where="here")


def test_protocols_are_checked_only_when_runtime_checkable() -> None:
    def loose(x: Quacks, xs: list[Quacks]) -> None: ...

    def strict(x: Checked) -> None: ...

    assert signature_of(loose, "loose").validate({"x": 1, "xs": [1, "a"]}, where="here") == {"x": 1, "xs": [1, "a"]}
    duck = Duck()
    assert signature_of(strict, "strict").validate({"x": duck}, where="here") == {"x": duck}
    with pytest.raises(InvalidInput, match="x:"):
        signature_of(strict, "strict").validate({"x": 1}, where="here")


def test_unresolvable_annotations_accept_anything() -> None:
    def odd(x: "NotDefinedAnywhere", y: Callable[[int], int]) -> None: ...  # type: ignore[name-defined]  # noqa: F821

    signature = signature_of(odd, "odd")
    assert signature.validate({"x": object, "y": abs}, where="here") == {"x": object, "y": abs}
    with pytest.raises(InvalidInput, match="y:"):
        signature.validate({"y": 3}, where="here")


class Opaque:
    """A callable whose parameters can't be read."""

    __signature__ = "unreadable"

    def __call__(self, *args: object, **kwargs: object) -> tuple[object, ...]:
        return (*args, *kwargs.items())


def test_callables_without_a_signature_are_called_as_given() -> None:
    opaque = Opaque()
    signature = signature_of(opaque, "opaque")
    assert not signature.inspectable
    bound = signature.bind([1, 2], where="here")
    assert signature.call(opaque, bound.named, bound.star) == (1, 2)
    bound = signature.bind({"a": 1}, where="here")
    assert signature.call(opaque, bound.named, bound.star) == (("a", 1),)


# --- values --------------------------------------------------------------------------------


class Colour(Enum):
    RED = "red"


@dataclass
class Point:
    x: int
    when: timedelta


class Model(BaseModel):
    colour: Colour
    key: SecretStr


def test_to_json() -> None:
    assert to_json(Point(1, timedelta(seconds=2))) == ({"x": 1, "when": "PT2S"}, None)
    assert to_json(Model(colour=Colour.RED, key=SecretStr("k"))) == ({"colour": "red", "key": "**********"}, None)
    assert to_json(Path("/a")) == ("/a", None)
    value, text = to_json(object())
    assert value is None and text is not None and text.startswith("<object object")


# --- observe -------------------------------------------------------------------------------


def test_observing_each_shape() -> None:
    items: list[object] = []

    def generator() -> Generator[int, None, int]:
        yield 1
        return 2  # noqa: B901 - a generator's return value is the result

    async def agen() -> AsyncIterator[int]:
        yield 3

    async def coroutine() -> list[int]:
        return [4]

    assert asyncio.run(observe(generator(), items.append)) == 2
    assert asyncio.run(observe(agen(), items.append)) is None
    assert asyncio.run(observe(coroutine(), items.append)) == [4]
    assert asyncio.run(observe([5], items.append)) == [5]
    assert items == [1, 3]


def test_project_errors_while_observing() -> None:
    closed: list[str] = []

    def failing() -> Iterator[int]:
        try:
            yield 1
            raise ValueError("late")
        finally:
            closed.append("closed")

    with pytest.raises(ProjectRaised) as raised:
        asyncio.run(observe(failing(), lambda item: None))
    assert isinstance(raised.value.error, ValueError) and closed == ["closed"]


def test_tool_errors_while_observing_are_not_the_projects() -> None:
    def items() -> Iterator[int]:
        yield 1

    def broken(item: object) -> None:
        raise KeyError("otter-dev's own bug")

    with pytest.raises(KeyError):
        asyncio.run(observe(items(), broken))


def test_observe_is_a_coroutine_function() -> None:
    assert inspect.iscoroutinefunction(observe)


# --- settings and runs ---------------------------------------------------------------------


def test_root_from_the_environment_then_the_nearest_table(tmp_path: Path) -> None:
    write(tmp_path / "pyproject.toml", '[tool.otter-dev]\nroot = "local"\n')
    package = tmp_path / "packages" / "a"
    write(package / "pyproject.toml", '[project]\nname = "a"\n')  # no table: skipped
    root = resolve_root(package, {})
    assert root.path == tmp_path / "local" and root.source == str(tmp_path / "pyproject.toml")
    assert resolve_root(package, {"OTTER_DEV_ROOT": "elsewhere"}).path == package / "elsewhere"
    assert recording(package, {}) is True
    assert recording(package, {"OTTER_DEV_RECORD": "off"}) is False
    write(tmp_path / "pyproject.toml", '[tool.otter-dev]\nroot = "local"\nrecord = false\n')
    assert recording(package, {}) is False
    assert recording(package, {"OTTER_DEV_RECORD": "1"}) is True
    with pytest.raises(InvalidInput, match="OTTER_DEV_RECORD"):
        recording(package, {"OTTER_DEV_RECORD": "maybe"})


def test_no_root(tmp_path: Path) -> None:
    with pytest.raises(InvalidInput, match="no root configured"):
        resolve_root(tmp_path, {})
    assert recording(tmp_path, {}) is True


def test_parse_age() -> None:
    assert parse_age("90s") == timedelta(seconds=90)
    assert parse_age("2w") == timedelta(weeks=2)
    with pytest.raises(InvalidInput):
        parse_age("7 days")
