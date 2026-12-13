"""Tools for the sample's executor, which the sample itself doesn't have."""

from sample_things import Tool
from scratch.maths import add

from .maths import double


def add_tool() -> Tool:
    return Tool("add", add)


def double_tool() -> Tool:
    return Tool("double", double)
