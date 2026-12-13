"""Which comment in a file is about what."""

from pathlib import Path

import pytest

from otter_dev.notes import Notes, read_notes

SCENARIO = """\
# Stopping a loop: it ends after
# the turn it is in.
#
# - once
# - and only once

# Said apart.
components:
  # Never set by anything
  # but the loop.
  abort: !component {factory: asyncio:Event}   # "shared"
  loop: !component          # the thing itself
    factory: a:b#c          # (not about anything on its own)
    config:
      # inside
      text: "a # in quotes"
      more: |
        # not a comment
        x # nor this
  # about the last one
  last: !ref x

# about none of the actions
actions:
  - {target: loop, call: run}   # two turns, then aborted
                                # (and not a third)
  # the plain way
  - target: loop
    call: run                   # again
    args: {a: 1}

  # it is set
  - {target: abort, call: is_set,
     args: {}}                  # true
  - {target: abort, call: "#x"}
  # left over
"""


def notes(tmp_path: Path, text: str, name: str = "s.yaml") -> Notes:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return read_notes(path)


def test_comments_are_about_what_they_are_beside_or_above(tmp_path: Path) -> None:
    found = notes(tmp_path, SCENARIO)
    assert found.about == "Stopping a loop: it ends after the turn it is in.\n\n- once\n- and only once\n\nSaid apart."
    assert found.components == {
        "abort": 'Never set by anything but the loop.\n"shared"',
        "loop": "the thing itself",
        "last": "about the last one",
    }
    assert found.actions == {0: "two turns, then aborted (and not a third)", 1: "the plain way\nagain", 2: "it is set\ntrue"}


@pytest.mark.parametrize(
    ("text", "name", "about"),
    [
        ("factory: a:b\n# later\n", "c.yaml", None),
        ("﻿# é one\r\n# two\r\nfactory: a:b\r\n", "c.yaml", "é one two"),
        ("---\n# after the mark\nfactory: a:b\n", "c.yaml", "after the mark"),
        ("# only this\n", "c.yaml", "only this"),
        ("#\n#\nfactory: a:b\n", "c.yaml", None),
        ("# one\n# two\n\nfactory = 'a:b'  # three\n", "c.toml", "one two"),
        ('{"factory": "a:b"}', "c.json", None),
        ("# fine\nfactory: [\n", "c.yaml", None),
        ("# a list\n- 1 # one\n", "c.yaml", "a list"),
        ("# odd\nactions: [1, [2], null]\ncomponents: {[a]: 1, ? b : 2}\n", "c.yaml", "odd"),
    ],
)
def test_what_is_about_the_whole_file(tmp_path: Path, text: str, name: str, about: str | None) -> None:
    assert notes(tmp_path, text, name) == Notes(about=about)


def test_a_file_that_is_not_there(tmp_path: Path) -> None:
    assert read_notes(tmp_path / "nope.yaml") == Notes()
    (tmp_path / "latin.yaml").write_bytes(b"# \xe9\na: 1\n")
    assert read_notes(tmp_path / "latin.yaml") == Notes()
