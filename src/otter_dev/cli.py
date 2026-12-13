"""The `otter-dev` command.

    otter-dev run COMPONENT [-s SCENARIO] [-a ACTION ...] [--log-level LEVEL] [--json] [--traceback]
    otter-dev rerun ID [--log-level LEVEL] [--json] [--traceback]
    otter-dev root
    otter-dev clean [--dry-run] [-y]
    otter-dev runs list [--component TEXT] [--status STATUS] [--last N]
    otter-dev runs clean (--older-than AGE | --keep N | --status STATUS | --all) [--dry-run] [-y]

Exit codes: 0 completed; 1 the project's code raised; 2 invalid input (a file, a reference, a
value, a setting, a command-line argument); 3 otter-dev itself crashed; 130 interrupted.
"""

import asyncio
import json
import os
import sys
import traceback
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal, NoReturn

import cyclopts
from pydantic import BaseModel, JsonValue

from otter_dev import cleaning, runner
from otter_dev.actions import Action
from otter_dev.errors import InvalidInput, ProjectRaised
from otter_dev.logs import LogLevel
from otter_dev.records import Failure
from otter_dev.runs import StoredRun, find_runs, parse_age, remove_runs, select_runs
from otter_dev.settings import Root, display_path, project_root, recording, resolve_root

__all__ = ["app", "main"]

OK, RAISED, INVALID, CRASHED, INTERRUPTED = 0, 1, 2, 3, 130

app = cyclopts.App(
    name="otter-dev",
    help="Build components from config files, act on them, and record what happens.",
    default_parameter=cyclopts.Parameter(negative=()),
    suppress_keyboard_interrupt=False,
)
runs_app = cyclopts.App(name="runs", help="List and remove recorded runs (the root's runs/ folder).")
app.command(runs_app)

RunStatus = Literal["ok", "error", "interrupted", "running"]


def _root() -> Root:
    return resolve_root(Path.cwd(), os.environ)


@app.command
def run(
    component: str,
    /,
    *,
    scenario: Annotated[str | None, cyclopts.Parameter(name=["--scenario", "-s"])] = None,
    action: Annotated[list[str] | None, cyclopts.Parameter(name=["--action", "-a"])] = None,
    log_level: LogLevel | None = None,
    as_json: Annotated[bool, cyclopts.Parameter(name="--json")] = False,
    show_traceback: Annotated[bool, cyclopts.Parameter(name="--traceback")] = False,
) -> int:
    """Build COMPONENT once, apply the actions to it in order, and record the run.

    Parameters
    ----------
    component
        A reference (a:b:c, a file in the root's components/ folder) or a path to a component file.
    scenario
        A sequence of actions in one file: a reference (in the root's scenarios/ folder) or a path.
        Its actions come before any given with -a.
    action
        An action: a reference (in the root's actions/ folder) or a path. Repeat for a sequence.
    log_level
        Record logs from this level up, by setting the root logger's level: by default only
        warnings and errors are logged, unless your code configures logging. Logs are recorded (and
        printed by --json); whether they also reach the terminal is up to your code.
    as_json
        Print every line of the run file on stdout, instead of each value.
    show_traceback
        If the project's code raises, print its full traceback too.
    """
    cwd = Path.cwd()
    root = _root()
    _import_from_project(cwd)
    checked = runner.plan(component, action or [], scenario=scenario, root=root, cwd=cwd)
    return _run(checked, component, root=root, cwd=cwd, log_level=log_level, as_json=as_json, show_traceback=show_traceback)


@app.command
def rerun(
    run_id: Annotated[str, cyclopts.Parameter(name="ID")],
    /,
    *,
    log_level: LogLevel | None = None,
    as_json: Annotated[bool, cyclopts.Parameter(name="--json")] = False,
    show_traceback: Annotated[bool, cyclopts.Parameter(name="--traceback")] = False,
) -> int:
    """Run a recorded run again, with the code as it is now, as a new run.

    The component and the actions come from the run file, so the files they were written in may
    have changed or gone. Each !secret is read from the environment again; each !env is the value
    recorded.

    Parameters
    ----------
    run_id
        The run's id (its file's name, without .jsonl), or enough of its start to tell it apart.
    log_level
        Record logs from this level up, by setting the root logger's level: by default only
        warnings and errors are logged, unless your code configures logging. Logs are recorded (and
        printed by --json); whether they also reach the terminal is up to your code.
    as_json
        Print every line of the new run file on stdout, instead of each value.
    show_traceback
        If the project's code raises, print its full traceback too.
    """
    cwd = Path.cwd()
    root = _root()
    _import_from_project(cwd)
    checked = runner.plan_rerun(run_id, root=root)
    return _run(checked, checked.component.target, root=root, cwd=cwd, log_level=log_level, as_json=as_json, show_traceback=show_traceback)


def _import_from_project(cwd: Path) -> None:
    """Put the project's root first on the import path, so its factories can be imported."""
    project = str(project_root(cwd))
    if project not in sys.path:
        sys.path.insert(0, project)


def _run(
    checked: runner.Plan,
    component: str,
    *,
    root: Root,
    cwd: Path,
    log_level: LogLevel | None,
    as_json: bool,
    show_traceback: bool,
) -> int:
    """Carry out a checked run, printing as it goes. `component` is what to call it in errors."""
    runs = root.runs if recording(cwd, os.environ) else None

    def echo(line: BaseModel) -> None:
        if as_json:
            print(line.model_dump_json(), flush=True)

    def on_value(value: JsonValue, text: str | None) -> None:
        if not as_json:
            print(json.dumps(value, ensure_ascii=False) if text is None else text, flush=True)

    def on_action(number: int, given: Action) -> None:
        _note(f"[action {number}: {f'{given.name} · ' if given.name else ''}{given.method}]")

    started: list[Path] = []

    def on_start(path: Path) -> None:
        started.append(path)
        _note(f"[run: {display_path(path)}]")

    outcome: runner.Outcome | None = None
    try:
        outcome = asyncio.run(
            runner.run(
                checked,
                runs=runs,
                echo=echo,
                on_value=on_value,
                on_action=on_action,
                on_start=on_start,
                log_level=log_level,
            )
        )
    finally:
        if started:
            status = outcome.status if outcome is not None else _ended_status(started[0])
            _note(f"[run {status}: {display_path(started[0])}]")
    if outcome.failure is None:
        return OK
    _report(outcome.failure, component, show_traceback)
    return RAISED


def _ended_status(path: Path) -> str:
    """The status in a run file's last line (the run ended early, by an exception)."""
    try:
        last = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    except (OSError, ValueError, IndexError):
        return "error"
    return str(last.get("status", "error")) if last.get("kind") == "end" else "error"


def _report(failure: Failure, component: str, show_traceback: bool) -> None:
    if failure.during == "build":
        where = f"building {component}"
    elif failure.during == "close":
        where = f"closing what action {failure.action} built" if failure.action else f"closing {component}"
    else:
        where = f"in action {failure.action}"
    _note(f"error {where}: {failure.type}: {failure.message}")
    if show_traceback and failure.traceback:
        _note(failure.traceback.rstrip())


@app.command(name="root")
def show_root() -> int:
    """Print the root folder (stdout) and which setting chose it (stderr)."""
    found = _root()
    print(found.path)
    _note(f"from: {found.source}")
    return OK


@app.command(name="clean")
def clean_root(
    *,
    dry_run: bool = False,
    yes: Annotated[bool, cyclopts.Parameter(name=["--yes", "-y"])] = False,
) -> int:
    """Remove every component, action, scenario and run, once development has settled.

    This can't be undone. Anything in the root's folders that isn't verifiably otter-dev's is kept
    and listed, as is a run without an end that started under an hour ago, in case it is still
    going. At a terminal, removing needs a `y` answer; elsewhere the command refuses unless -y is
    given, so it never waits for input. To remove only runs, use `otter-dev runs clean`.

    Parameters
    ----------
    dry_run
        Print what would be removed, and remove nothing.
    yes
        Remove without asking.
    """
    root = _root()
    found = cleaning.look(root, now=datetime.now(UTC))
    for path, why in found.kept:
        _note(f"kept ({why}): {display_path(path)}")
    return _remove(
        found.removable, "files", lambda: cleaning.remove(found.removable, root=root), dry_run=dry_run, yes=yes
    )


@runs_app.command(name="list")
def list_runs(
    *,
    component: str | None = None,
    status: list[RunStatus] | None = None,
    last: int | None = None,
) -> int:
    """List recorded runs, newest first.

    Parameters
    ----------
    component
        Only runs whose component's import path contains this text.
    status
        Only runs with this status; repeat to allow several.
    last
        Only the newest N runs.
    """
    found = find_runs(_root().runs, status=status, component=component)
    shown = found[:last] if last is not None else found
    for each in shown:
        print(_describe(each))
    _note(f"{len(shown)} of {len(found)} runs" if last is not None else f"{len(found)} runs")
    return OK


@runs_app.command
def clean(
    *,
    older_than: str | None = None,
    keep: int | None = None,
    component: str | None = None,
    status: list[RunStatus] | None = None,
    all_runs: Annotated[bool, cyclopts.Parameter(name="--all")] = False,
    dry_run: bool = False,
    yes: Annotated[bool, cyclopts.Parameter(name=["--yes", "-y"])] = False,
) -> int:
    """Remove recorded runs. Choose which with --older-than, --keep, --status or --all.

    Filters combine. A run without an end that started under an hour ago is kept, in case it is
    still going. At a terminal, removing needs a `y` answer; elsewhere the command refuses unless
    -y is given, so it never waits for input.

    Parameters
    ----------
    older_than
        Only runs that started longer ago than this, e.g. 30m, 12h, 7d or 2w.
    keep
        Keep the newest N runs (of those the other filters allow).
    component
        Only runs whose component's import path contains this text.
    status
        Only runs with this status; repeat to allow several.
    all_runs
        Every run the other filters allow. Needed when no other selection is given.
    dry_run
        Print what would be removed, and remove nothing.
    yes
        Remove without asking.
    """
    if older_than is None and keep is None and not status and not all_runs:
        raise InvalidInput("choose what to remove: --older-than, --keep, --status, or --all")
    if keep is not None and keep < 0:
        raise InvalidInput("--keep must be 0 or more")
    age = parse_age(older_than) if older_than is not None else None
    now = datetime.now(UTC)
    candidates = select_runs(find_runs(_root().runs, status=status, component=component), now=now, older_than=age, keep=keep)
    selected = [each for each in candidates if not each.may_be_running(now)]
    for each in candidates:
        if each.may_be_running(now):
            _note(f"kept (may still be running): {display_path(each.path)}")
    return _remove(
        [each.path for each in selected], "runs", lambda: remove_runs(selected), dry_run=dry_run, yes=yes
    )


def _remove(paths: list[Path], what: str, remove: Callable[[], None], *, dry_run: bool, yes: bool) -> int:
    """List `paths` and, once confirmed, `remove` them: at a terminal by a `y`, elsewhere by -y only,
    so that it never waits for input."""
    if dry_run or (paths and not yes):
        for path in paths:
            print(f"would remove: {display_path(path)}")
    if dry_run:
        _note(f"would remove {len(paths)} {what}")
        return OK
    if paths and not yes:
        if not sys.stdin.isatty():
            raise InvalidInput(f"not removing {len(paths)} {what} without confirmation; pass -y to confirm")
        sys.stdout.flush()
        print(f"Remove {len(paths)} {what}? [y/N] ", end="", file=sys.stderr, flush=True)
        if sys.stdin.readline().strip().lower() not in {"y", "yes"}:
            _note("cancelled; nothing removed")
            return OK
    remove()
    for path in paths:
        print(f"removed: {display_path(path)}")
    _note(f"removed {len(paths)} {what}")
    return OK


def _describe(found: StoredRun) -> str:
    return (
        f"{found.started.started_at:%Y-%m-%d %H:%M:%S}  {found.status:<11}  {found.component or '-':<48}  "
        f"{found.actions:>2} actions  {found.lines:>5} lines  {display_path(found.path)}"
    )


def _note(line: str) -> None:
    """Markers, notes and errors go to stderr, after what is already on stdout."""
    sys.stdout.flush()
    print(line, file=sys.stderr, flush=True)


def execute(argv: Sequence[str]) -> int:
    """Run the command `argv` (without the program name) and return its exit code."""
    try:
        result = app(list(argv), exit_on_error=False, print_error=True, result_action="return_value")
    except cyclopts.CycloptsError:
        return INVALID
    except InvalidInput as exc:
        _note(f"error: {exc}")
        return INVALID
    except ProjectRaised as exc:  # importing a factory's module raised: nothing was recorded
        _note(f"error importing a factory: {exc}")
        return RAISED
    except KeyboardInterrupt:
        return INTERRUPTED
    except Exception:
        _note("otter-dev crashed; this is a bug in otter-dev:")
        _note(traceback.format_exc().rstrip())
        return CRASHED
    return result if isinstance(result, int) else OK


def main(argv: Sequence[str] | None = None) -> NoReturn:
    sys.exit(execute(sys.argv[1:] if argv is None else argv))
