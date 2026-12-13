"""Fixtures: a copy of a sample project to run otter-dev in, and a way to run it in-process."""

import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from otter_dev.cli import execute
from support import PROJECTS, Otter, Result

@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A fresh copy of tests/projects/sample as the working directory, with recording on and no
    OTTER_DEV_* or SAMPLE_* variables set. Modules imported from it are forgotten afterwards."""
    folder = tmp_path / "sample"
    shutil.copytree(PROJECTS / "sample", folder, ignore=shutil.ignore_patterns("runs", "__pycache__"))
    monkeypatch.chdir(folder)
    for name in ("OTTER_DEV_ROOT", "OTTER_DEV_RECORD", "SAMPLE_NAME", "SAMPLE_BASE_URL", "SAMPLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    path = list(sys.path)
    yield folder
    ours = [name for name, module in sys.modules.items() if _is_below(tmp_path, module)]
    for name in ours:
        del sys.modules[name]
    sys.path[:] = path


def _is_below(folder: Path, module: ModuleType) -> bool:
    """Whether `module` was imported from `folder`. A folder without an __init__.py has no file."""
    places = [getattr(module, "__file__", None) or "/", *getattr(module, "__path__", [])]
    return any(Path(place).is_relative_to(folder) for place in places)


@pytest.fixture
def otter(capsys: pytest.CaptureFixture[str]) -> Otter:
    """Run `otter-dev ARGS...` in-process; returns its exit code, stdout and stderr."""

    def run(*argv: str) -> Result:
        capsys.readouterr()
        code = execute(argv)
        captured = capsys.readouterr()
        return Result(code=code, out=captured.out, err=captured.err)

    return run
