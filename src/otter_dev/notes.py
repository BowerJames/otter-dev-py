"""The comments in a scenario, component or action file, for showing beside what they are about.

    # Stopping a loop: it ends after the turn it is in.         <- about the file
    components:
      # Never set by anything but the loop.                     <- about `abort`: directly above it,
      abort: !component {factory: asyncio:Event}                #  or beginning on its line
    actions:
      - {target: loop, call: run}    # two turns, then aborted  <- about the action
                                     # (and not a third)        <- still the same comment

They are for people: nothing that is run depends on them, and they aren't recorded. One that is
anywhere else, such as inside a component's config, is only in the file. JSON has none, and from TOML
only those at the top are read.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

__all__ = ["Notes", "read_notes"]


@dataclass(frozen=True)
class Notes:
    about: str | None = None
    components: dict[str, str] = field(default_factory=dict)
    """By the component's id."""
    actions: dict[int, str] = field(default_factory=dict)
    """By the action's place, from 0."""


@dataclass(frozen=True)
class _Comment:
    column: int
    text: str
    alone: bool
    """Whether there is nothing else on its line."""


def read_notes(path: Path) -> Notes:
    """The notes in a file; none if it can't be read, which loading it says."""
    try:
        text = path.read_text(encoding="utf-8").removeprefix("﻿")
        if path.suffix.lower() == ".toml":
            return Notes(about=_toml_about(text))
        if path.suffix.lower() in {".yaml", ".yml"}:
            return _yaml_notes(text)
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        pass
    return Notes()


def _toml_about(text: str) -> str | None:
    top: list[str] = []
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            break
        top.append(line.strip())
    return _prose(top)


def _yaml_notes(text: str) -> Notes:
    tokens = list(yaml.scan(text, Loader=yaml.SafeLoader))
    comments = _comments(text, [(t.start_mark.index, t.end_mark.index) for t in tokens if isinstance(t, yaml.ScalarToken)])
    content = [t.start_mark.line for t in tokens if not isinstance(t, yaml.StreamStartToken | yaml.DirectiveToken | yaml.DocumentStartToken)]
    first = min(content, default=0)
    top = [comments.pop(line, None) for line in range(first)]
    about = _prose([comment.text if comment else "" for comment in top])

    components: dict[str, str] = {}
    actions: dict[int, str] = {}
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    for key, value in root.value if isinstance(root, yaml.MappingNode) else []:
        if key.value == "components" and isinstance(value, yaml.MappingNode):
            for id, _ in value.value:
                line = id.start_mark.line
                if isinstance(id, yaml.ScalarNode) and (note := _note(comments, line, line)):
                    components[id.value] = note
        elif key.value == "actions" and isinstance(value, yaml.SequenceNode):
            for index, entry in enumerate(value.value):
                # In YAML's indented style, an entry ends only where the next thing starts.
                is_block = isinstance(entry, yaml.CollectionNode) and not entry.flow_style
                last = max(entry.end_mark.line - is_block, entry.start_mark.line)
                if note := _note(comments, entry.start_mark.line, _last_of(comments, text, last)):
                    actions[index] = note
    return Notes(about=about, components=components, actions=actions)


def _last_of(comments: dict[int, _Comment], text: str, last: int) -> int:
    """`last`, without the blank lines and the comments about what comes next that are before it."""
    lines = text.split("\n")
    while last > 0 and (not lines[last].strip() or (last in comments and comments[last].alone and not _continues(comments, last))):
        last -= 1
    return last


def _comments(text: str, scalars: list[tuple[int, int]]) -> dict[int, _Comment]:
    """Every comment by its line. A `#` in a value (one of `scalars`) doesn't start one, nor does one
    that follows something without a space."""
    found: dict[int, _Comment] = {}
    start = 0
    for number, line in enumerate(text.split("\n")):
        for match in re.finditer(r"(?:^|(?<=\s))#", line):
            at = start + match.start()
            if not any(begin <= at < end for begin, end in scalars):
                found[number] = _Comment(match.start(), line[match.start() :], alone=not line[: match.start()].strip())
                break
        start += len(line) + 1
    return found


def _continues(comments: dict[int, _Comment], line: int) -> bool:
    """Whether the comment alone on `line` goes on from one that began beside something."""
    while line in comments and comments[line].alone:
        if line - 1 not in comments or comments[line - 1].column != comments[line].column:
            return False
        line -= 1
    return line in comments


def _note(comments: dict[int, _Comment], first: int, last: int) -> str | None:
    """The comments directly above the lines from `first` to `last`, on them, and going on from them;
    each on lines of its own."""
    above = first
    while above - 1 in comments and comments[above - 1].alone and not _continues(comments, above - 1):
        above -= 1
    while last + 1 in comments and comments[last + 1].alone and _continues(comments, last + 1):
        last += 1
    apart: list[list[str]] = [[]]
    for line in range(above, last + 1):
        if line in comments:
            if not comments[line].alone:
                apart.append([])
            apart[-1].append(comments[line].text)
    return "\n".join(text for each in apart if (text := _prose(each))) or None


def _prose(lines: list[str]) -> str | None:
    """Comment lines as text: lines that were only broken to fit are joined. An empty line, a list item
    or an indented line starts anew."""
    text = ""
    for line in lines:
        line = line.lstrip("#").removeprefix(" ").rstrip()
        starts = not line or line[0].isspace() or re.match(r"([-*]|\d+[.)])\s", line) is not None
        text += line if not text or text.endswith("\n") else f"\n{line}" if starts else f" {line}"
        if not line:
            text += "\n"
    return text.strip("\n") or None
