"""Code in the root's scratch/ folder: what it can import, and who can import it."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from support import Otter, run_files


def test_scratch_code_imports_the_project_and_other_scratch_code(project: Path, otter: Otter) -> None:
    """scratch/tools.py imports sample_things, scratch.maths and .maths."""
    result = otter("run", "executor", "-s", "tools")
    assert result.code == 0 and result.values == [5, 8], result.err


def test_scratch_code_imports_the_environment_and_subfolders(project: Path, otter: Otter) -> None:
    folder = project / "local" / "scratch" / "deep" / "er"
    folder.mkdir(parents=True)
    (folder / "model.py").write_text(
        "import pydantic\nfrom scratch.maths import double\n\n"
        "def make(n: int) -> pydantic.BaseModel:\n"
        "    return pydantic.create_model('M', n=(int, ...))(n=double(n))\n"
    )
    (project / "c.yaml").write_text("component: scratch.deep.er.model:make\nconfig: {n: 2}\n")
    (project / "a.yaml").write_text("method: model_dump\n")
    assert otter("run", "c.yaml", "-a", "a.yaml").values == [{"n": 4}]


def test_other_processes_can_import_scratch_code(project: Path) -> None:
    command = Path(sys.executable).parent / "otter-dev"
    done = subprocess.run(
        [str(command), "run", "executor", "-a", "add-elsewhere"], capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0 and done.stdout == "5\n", done.stderr


def test_a_root_outside_the_project(project: Path, otter: Otter, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (project / "local").rename(tmp_path / "root with spaces")
    monkeypatch.setenv("OTTER_DEV_ROOT", str(tmp_path / "root with spaces"))
    assert otter("run", "executor", "-s", "tools").values == [5, 8]


def test_a_rerun_uses_scratch_code_as_it_is_now(project: Path, otter: Otter) -> None:
    assert otter("run", "executor", "-s", "tools").code == 0
    (first,) = run_files(project)
    for name in [name for name in sys.modules if name.partition(".")[0] == "scratch"]:
        del sys.modules[name]  # as in a new process
    maths = project / "local" / "scratch" / "maths.py"
    maths.write_text(maths.read_text().replace("a + b", "a * b  # changed"))
    assert otter("rerun", first.stem).values == [6, 8]


def test_scratch_code_never_stands_in_for_the_projects(project: Path, otter: Otter) -> None:
    for folder in (project / "local", project / "local" / "scratch"):
        (folder / "sample_things.py").write_text("raise RuntimeError('the wrong one')\n")
    assert otter("run", "executor", "-s", "tools").values == [5, 8]


@pytest.mark.parametrize("module", ["scratch.py", "scratch/__init__.py", "scratch/notes.py"])
def test_a_project_with_a_scratch_of_its_own(project: Path, otter: Otter, module: str) -> None:
    own = project / module
    own.parent.mkdir(exist_ok=True)
    own.write_text("")
    result = otter("run", "counter", "-a", "total")
    assert result.code == 2 and "local/scratch can't be used: `scratch` is already a module here" in result.err
    assert str(project / "scratch") in result.err and run_files(project) == []
    shutil.rmtree(project / "local" / "scratch")
    assert otter("run", "counter", "-a", "total").code == 0  # nothing to confuse it with


def test_a_project_folder_named_scratch_without_code_is_no_trouble(project: Path, otter: Otter) -> None:
    (project / "scratch").mkdir()
    (project / "scratch" / "notes.md").write_text("ideas\n")
    assert otter("run", "executor", "-s", "tools").values == [5, 8]


def test_a_root_that_is_the_project(project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    for path in (project / "local").iterdir():
        path.rename(project / path.name)
    monkeypatch.setenv("OTTER_DEV_ROOT", ".")
    assert otter("run", "executor", "-s", "tools").values == [5, 8]


def test_scratch_code_that_is_missing_or_raises(project: Path, otter: Otter) -> None:
    (project / "c.yaml").write_text("component: scratch.gone:make\n")
    result = otter("run", "c.yaml")
    assert result.code == 2 and "cannot import 'scratch.gone'" in result.err
    (project / "local" / "scratch" / "gone.py").write_text("import scratch.nowhere\n")
    result = otter("run", "c.yaml")
    assert result.code == 1 and "No module named 'scratch.nowhere'" in result.err


def test_clean_empties_scratch(project: Path, otter: Otter) -> None:
    scratch = project / "local" / "scratch"
    assert otter("run", "executor", "-s", "tools").code == 0
    (scratch / "data").mkdir()
    (scratch / "data" / "input.csv").write_text("1,2\n")
    assert "would remove: local/scratch/data/input.csv" in otter("clean", "--dry-run").out
    assert otter("clean", "-y").code == 0
    assert scratch.is_dir() and list(scratch.iterdir()) == []
