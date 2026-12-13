"""Readers of stdout that go away before the command is done, as `head` does."""

import subprocess
import sys
from pathlib import Path

import pytest

from support import only_run, run_files, write

COMMAND = str(Path(sys.executable).parent / "otter-dev")
LONG = """
components: {c: !ref counter}
actions:
  - {target: c, call: count_to, args: [20000]}
  - {target: c, action: total}
"""


def read_a_line(*argv: str, stderr_too: bool = False) -> tuple[int, str, str]:
    """Run `otter-dev ARGV...`, read one line of its output and go away. Returns its exit code,
    the line, and the rest of stderr."""
    with subprocess.Popen(
        [COMMAND, *argv], stdout=subprocess.PIPE, stderr=subprocess.STDOUT if stderr_too else subprocess.PIPE, text=True
    ) as process:
        assert process.stdout is not None
        line = process.stdout.readline()
        process.stdout.close()
        errors = process.stderr.read() if process.stderr is not None else ""
        return process.wait(timeout=60), line, errors


@pytest.mark.parametrize("options", [[], ["--json"]])
@pytest.mark.parametrize("stderr_too", [False, True])
def test_a_recorded_run_is_finished(project: Path, options: list[str], stderr_too: bool) -> None:
    write(project, "scenarios/long.yaml", LONG)
    code, line, errors = read_a_line("run", "long", *options, stderr_too=stderr_too)
    assert code == 0 and line
    assert "Traceback" not in errors and "Broken" not in errors
    recorded = only_run(project)
    assert sum(each["kind"] == "item" for each in recorded) == 20000
    assert recorded[-2]["value"] == 20010 and recorded[-1]["status"] == "ok"
    if not stderr_too:
        assert errors.splitlines()[-1].startswith("[run ok: ")


def test_a_failure_still_decides_the_exit_code(project: Path) -> None:
    write(project, "scenarios/long.yaml", LONG + "  - {target: c, action: fail}\n")
    code, _, errors = read_a_line("run", "long")
    assert code == 1 and "error in action 3: ValueError: boom" in errors


@pytest.mark.parametrize("options", [[], ["--json"]])
def test_a_run_that_is_not_recorded_stops(project: Path, options: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTTER_DEV_RECORD", "0")
    write(project, "components/telling.yaml", "factory: scratch.telling:Telling\n")
    write(
        project,
        "scratch/telling.py",
        "import pathlib\n\n\nclass Telling:\n    n = None\n\n"
        "    def count(self):\n        for self.n in range(10**9):\n            yield self.n\n\n"
        "    def close(self):\n        pathlib.Path('closed').write_text(str(self.n))\n",
    )
    write(project, "scenarios/s.yaml", "components: {t: !ref telling}\nactions: [{target: t, call: count}]\n")
    code, _, errors = read_a_line("run", "s", *options)
    assert code == 130 and errors.splitlines()[-1:] == ["[run stopped: nothing is reading the output, and recording is off]"]
    assert "Traceback" not in errors
    assert (project / "closed").exists() and run_files(project) == []


def test_what_the_project_prints_is_dropped_too(project: Path) -> None:
    write(project, "components/printer.yaml", "factory: scratch.printer:Printer\n")
    write(
        project,
        "scratch/printer.py",
        "class Printer:\n    def go(self):\n        for n in range(5000):\n            yield n\n"
        "        for n in range(5000):\n            print('x' * 100, flush=True)\n        return 'done'\n",
    )
    write(project, "scenarios/s.yaml", "components: {p: !ref printer}\nactions: [{target: p, call: go}]\n")
    assert read_a_line("run", "s")[0] == 0
    assert only_run(project)[-2]["value"] == "done"


@pytest.mark.parametrize("argv", [["runs", "list"], ["clean", "--dry-run"], ["root"]])
def test_other_commands(project: Path, argv: list[str]) -> None:
    write(project, "scenarios/long.yaml", LONG)
    for n in range(3000):
        write(project, f"scratch/file-{n}.txt", "")
    code, _, errors = read_a_line(*argv)
    assert code == 0 and "Traceback" not in errors and "Broken" not in errors
