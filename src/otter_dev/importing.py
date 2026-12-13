"""What factories can be imported from: the project, its environment, and the root's scratch/ folder.

    # <root>/scratch/tools.py          component: scratch.tools:add_tool
    from mypackage.tools import Tool
    from scratch.maths import add

    def add_tool() -> Tool:
        return Tool("add", add)

scratch/ holds code that a run needs but the project shouldn't ship. It is an ordinary package named
`scratch`, importable only under otter-dev. The project comes first on the import path and the root
last, so nothing in the root can stand in for the project's modules or its environment's. These are
plain entries in `sys.path`, which processes started by `multiprocessing` are given too.
"""

import importlib.util
import sys
from pathlib import Path

from otter_dev.errors import InvalidInput
from otter_dev.settings import SCRATCH_DIR, Root, display_path

__all__ = ["set_up"]


def set_up(project: Path, root: Root) -> None:
    """Make the project's modules, and those in the root's scratch/ if it has any, importable."""
    if str(project) not in sys.path:
        sys.path.insert(0, str(project))
    if not root.scratch.is_dir() or not any(root.scratch.iterdir()):
        return
    if other := _another_scratch(root.scratch):
        raise InvalidInput(
            f"{display_path(root.scratch)} can't be used: `{SCRATCH_DIR}` is already a module here, {other}; rename that one, "
            f"or move your scratch code out"
        )
    if str(root.path) not in sys.path:
        sys.path.append(str(root.path))


def _another_scratch(folder: Path) -> str | None:
    """Where else `scratch` would be imported from. To Python any folder of that name is a package;
    one without Python files in it (notes, say) is no trouble."""
    spec = importlib.util.find_spec(SCRATCH_DIR)
    if spec is None:
        return None
    for place in map(Path, spec.submodule_search_locations or [spec.origin or "built in"]):
        if place.resolve() != folder.resolve() and not (place.is_dir() and next(place.rglob("*.py"), None) is None):
            return str(place)
    return None
