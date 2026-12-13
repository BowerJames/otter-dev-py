"""Reading scenario, component and action files, and the tags in them.

A file is YAML, JSON or TOML, chosen by its suffix. Five tags mark values that aren't plain data:

    !component {factory, config}      create an instance from imported code
    !ref a:b:c                        create one from a component file: a reference, or a path
    !id NAME                          the scenario's component with this id; creates nothing
    !env NAME                         the value of an environment variable
    !secret NAME                      the value of an environment variable that is never recorded

In YAML they are tags; in every format (and in run files) a tag can also be written as a one-key
mapping, `{"!ref": "a:b:c"}`. Reading gives plain data with an `Inline`, `Ref`, `Id`, `Env` or
`Secret` where each tag was. A key written twice in one mapping is an error, not the last one wins.

A reference `a:b:c` is the file `<folder>/a/b/c.<suffix>`. A value with a `/` or a config suffix is
a path instead: relative to the file it is written in, or (on the command line) to the working
directory.
"""

import json
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

from otter_dev.errors import InvalidInput

__all__ = [
    "SUFFIXES",
    "TAGS",
    "Env",
    "Id",
    "Inline",
    "Ref",
    "Secret",
    "is_id",
    "is_path",
    "locate",
    "read_file",
    "read_tags",
]


@dataclass(frozen=True)
class Ref:
    """`!ref`: a component in a file."""

    target: str


@dataclass(frozen=True)
class Inline:
    """`!component`: a component written here (a mapping with `factory` and `config`)."""

    value: dict[str, object]


@dataclass(frozen=True)
class Id:
    """`!id`: the scenario's component with this id."""

    name: str


@dataclass(frozen=True)
class Env:
    """`!env`: an environment variable's value, recorded."""

    name: str


@dataclass(frozen=True)
class Secret:
    """`!secret`: an environment variable's value, never recorded."""

    name: str


TAGS = ("!component", "!ref", "!id", "!env", "!secret")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ID = re.compile(r"[A-Za-z0-9_-]+")


def is_id(value: object) -> bool:
    """Whether `value` can be a component's id."""
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _tag(tag: str, value: object, where: str) -> object:
    """The tag `tag` on `value`, checked."""
    if tag == "!component":
        if not isinstance(value, dict):
            raise InvalidInput(f"{where}: !component takes a mapping with `factory` and `config`; to name a file use !ref")
        return Inline({str(key): item for key, item in value.items()})
    if not isinstance(value, str):
        raise InvalidInput(f"{where}: {tag} takes a name, not {type(value).__name__}")
    if not value.strip():
        raise InvalidInput(f"{where}: {tag} needs a name")
    if tag == "!ref":
        return Ref(value.strip())
    if tag == "!id":
        if not is_id(value.strip()):
            raise InvalidInput(f"{where}: !id {value!r} is not an id: use letters, digits, - and _")
        return Id(value.strip())
    if not _NAME.fullmatch(value.strip()):
        raise InvalidInput(f"{where}: {tag} {value!r} is not an environment variable name")
    return Env(value.strip()) if tag == "!env" else Secret(value.strip())


class _Loader(yaml.SafeLoader):
    """yaml.safe_load, plus otter-dev's tags, and no repeated keys."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[object, object]:
        written = [key.value for key, _ in node.value if isinstance(key, yaml.ScalarNode) and key.value != "<<"]
        _no_repeats(written, f"line {node.start_mark.line + 1}")
        return super().construct_mapping(node, deep=deep)


def _no_repeats(keys: list[str], where: str) -> None:
    if repeated := sorted({key for key in keys if keys.count(key) > 1}):
        raise InvalidInput(f"{where}: {', '.join(map(repr, repeated))} is given twice in one mapping")


def _constructor(tag: str) -> Callable[[yaml.SafeLoader, yaml.Node], object]:
    def construct(loader: yaml.SafeLoader, node: yaml.Node) -> object:
        where = f"line {node.start_mark.line + 1}"
        if isinstance(node, yaml.ScalarNode):
            return _tag(tag, loader.construct_scalar(node), where)
        if isinstance(node, yaml.MappingNode):
            return _tag(tag, loader.construct_mapping(node, deep=True), where)
        assert isinstance(node, yaml.SequenceNode)
        return _tag(tag, loader.construct_sequence(node, deep=True), where)

    return construct


def _unknown_tag(loader: yaml.SafeLoader, node: yaml.Node) -> object:
    if node.tag == "!shared":
        raise InvalidInput(f"line {node.start_mark.line + 1}: !shared is now called !id")
    raise InvalidInput(f"line {node.start_mark.line + 1}: unknown tag {node.tag}; the tags are {', '.join(TAGS)}")


for _name in TAGS:
    _Loader.add_constructor(_name, _constructor(_name))
_Loader.add_constructor(None, _unknown_tag)


def _json(text: str) -> object:
    def mapping(pairs: list[tuple[str, object]]) -> dict[str, object]:
        _no_repeats([key for key, _ in pairs], "in JSON")
        return dict(pairs)

    return json.loads(text, object_pairs_hook=mapping)


def _yaml(text: str) -> object:
    return yaml.load(text, Loader=_Loader)  # noqa: S506 - a SafeLoader subclass


_PARSERS: dict[str, Callable[[str], object]] = {".yaml": _yaml, ".yml": _yaml, ".json": _json, ".toml": tomllib.loads}
SUFFIXES: tuple[str, ...] = tuple(_PARSERS)


def read_tags(value: object, where: str) -> object:
    """`value` with every one-key mapping `{"!tag": x}` read as that tag."""
    if isinstance(value, dict):
        if len(value) == 1 and (key := next(iter(value))) in TAGS:
            return _tag(key, read_tags(value[key], where), where)
        return {key: read_tags(item, where) for key, item in value.items()}
    if isinstance(value, list):
        return [read_tags(item, where) for item in value]
    if isinstance(value, Inline):
        return Inline({key: read_tags(item, where) for key, item in value.value.items()})
    return value


def read_file(path: Path) -> dict[str, object]:
    """The mapping in the file at `path`, with tags read."""
    parser = _PARSERS.get(path.suffix.lower())
    if parser is None:
        raise InvalidInput(f"{path}: unsupported format {path.suffix!r}; use one of {', '.join(SUFFIXES)}")
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise InvalidInput(f"{path}: no such file") from exc
    except OSError as exc:
        raise InvalidInput(f"{path}: cannot read it: {exc.strerror}") from exc
    except UnicodeDecodeError as exc:
        raise InvalidInput(f"{path}: it is not UTF-8 text") from exc
    try:
        data = read_tags(parser(text), str(path))
    except InvalidInput as exc:
        raise InvalidInput(f"{path}: {exc}") from exc
    except (yaml.YAMLError, ValueError) as exc:  # ValueError: JSON, TOML, and a YAML date such as 2026-13-45
        raise InvalidInput(f"{path}: invalid syntax: {exc}") from exc
    if not isinstance(data, dict):
        raise InvalidInput(f"{path}: the top level must be a mapping, not {type(data).__name__}")
    return {str(key): value for key, value in data.items()}


# --- References ----------------------------------------------------------------------------

_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


def is_path(target: str) -> bool:
    """Whether `target` is a path rather than a reference: it has a `/` or ends in a config suffix."""
    return "/" in target or "\\" in target or Path(target).suffix.lower() in SUFFIXES


def locate(target: str, *, folder: Path, relative_to: Path, what: str) -> Path:
    """The file `target` names: a path (resolved against `relative_to`), or a reference `a:b:c`,
    the file `<folder>/a/b/c.<suffix>` for exactly one supported suffix."""
    if is_path(target):
        return (relative_to / Path(target).expanduser()).resolve()
    parts = target.split(":")
    if not all(_PART.fullmatch(part) and part not in {".", ".."} for part in parts):
        raise InvalidInput(f"{what} reference {target!r} is not valid: write it as folder:folder:file")
    stem = folder.joinpath(*parts)
    found = [stem.with_name(stem.name + suffix) for suffix in SUFFIXES]
    found = [path for path in found if path.is_file()]
    if len(found) == 1:
        return found[0]
    if found:
        raise InvalidInput(f"{what} {target!r} is ambiguous: {', '.join(str(path) for path in found)}; keep only one")
    raise InvalidInput(f"no {what} {target!r}: {stem}.yaml does not exist ({_nearby(stem, folder)})")


def _nearby(stem: Path, folder: Path) -> str:
    """What is in the folder a reference pointed into, as references, to help fix a typo."""
    directory = stem.parent
    if not directory.is_dir():
        return f"no folder {directory}"
    prefix = ":".join(directory.relative_to(folder).parts)

    def name(entry: str) -> str:
        return f"{prefix}:{entry}" if prefix else entry

    names = sorted(
        {name(path.stem) for path in directory.iterdir() if path.is_file() and path.suffix.lower() in SUFFIXES}
        | {name(f"{path.name}:...") for path in directory.iterdir() if path.is_dir() and not path.name.startswith(".")}
    )
    return f"there: {', '.join(names)}" if names else f"{directory} is empty"
