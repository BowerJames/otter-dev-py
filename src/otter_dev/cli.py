"""The `otter-dev` command.

    otter-dev run SCENARIO [--set ID=FILE ...] [--log-level LEVEL] [--json] [--traceback]
    otter-dev rerun ID [--log-level LEVEL] [--json] [--traceback]
    otter-dev ui [--port N] [--no-open]
    otter-dev root
    otter-dev clean [--dry-run] [-y]
    otter-dev runs list [--scenario TEXT] [--component TEXT] [--status STATUS] [--last N]
    otter-dev runs clean (--older-than AGE | --keep N | --status STATUS | --all) [--dry-run] [-y]

Exit codes: 0 completed; 1 the project's code raised; 2 invalid input (a file, a reference, a
value, a setting, a command-line argument); 3 otter-dev itself crashed; 130 interrupted (`ui` ends
that way as a matter of course: 0).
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

from otter_dev import cleaning, importing, runner
from otter_dev.actions import Action
from otter_dev.errors import InvalidInput, ProjectRaised
from otter_dev.logs import LogLevel
from otter_dev.output import flush, is_read, note, out
from otter_dev.records import Failure
from otter_dev.runs import StoredRun, find_runs, parse_age, remove_runs, select_runs, split_running
from otter_dev.scenarios import Scenario
from otter_dev.settings import Root, display_path, project_root, recording, resolve_root

__all__ = ["app", "main"]

OK, RAISED, INVALID, CRASHED, INTERRUPTED = 0, 1, 2, 3, 130

app = cyclopts.App(
    name="otter-dev",
    help="Run scenarios: build components, act on them, and record what happens.",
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
    scenario: str,
    /,
    *,
    replace: Annotated[list[str] | None, cyclopts.Parameter(name="--set")] = None,
    log_level: LogLevel | None = None,
    as_json: Annotated[bool, cyclopts.Parameter(name="--json")] = False,
    show_traceback: Annotated[bool, cyclopts.Parameter(name="--traceback")] = False,
) -> int:
    """Run SCENARIO: build its components, take its actions in order, and record what happens.

    Parameters
    ----------
    scenario
        A reference (a:b:c, a file in the root's scenarios/ folder) or a path to a scenario file.
    replace
        ID=FILE: build the component ID from this component file instead, for this run. FILE is a
        reference (in the root's components/ folder) or a path. Repeat for more components.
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
    importing.set_up(project_root(cwd), root)
    checked = runner.plan(scenario, replace=_replacements(replace or []), root=root, cwd=cwd)
    return _run(checked, root=root, cwd=cwd, log_level=log_level, as_json=as_json, show_traceback=show_traceback)


def _replacements(given: list[str]) -> dict[str, str]:
    """`--set ID=FILE`, each as given on the command line, by id."""
    replacements: dict[str, str] = {}
    for each in given:
        id, equals, file = each.partition("=")
        if not equals or not id or not file:
            raise InvalidInput(f"--set {each}: write it as ID=FILE, e.g. agent=agents:scripted")
        if id in replacements:
            raise InvalidInput(f"--set {id}: given twice")
        replacements[id] = file
    return replacements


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

    The scenario comes from the run file, so the files it was written in may have changed or gone.
    Each !secret is read from the environment again; each !env is the value recorded. The new run
    records the id of the one it is a rerun of.

    Parameters
    ----------
    run_id
        The run's id, or enough of its start to tell it apart: the last part of its file's name.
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
    importing.set_up(project_root(cwd), root)
    checked = runner.plan_rerun(run_id, root=root)
    return _run(checked, root=root, cwd=cwd, log_level=log_level, as_json=as_json, show_traceback=show_traceback)


def _run(
    scenario: Scenario,
    *,
    root: Root,
    cwd: Path,
    log_level: LogLevel | None,
    as_json: bool,
    show_traceback: bool,
) -> int:
    """Run a checked scenario, printing as it goes."""
    runs = root.runs if recording(cwd, os.environ) else None

    def echo(line: BaseModel) -> None:
        if as_json:
            out(line.model_dump_json())

    def stop_if_lost() -> None:
        """A run goes on only while something keeps what it finds: a run file, or a reader."""
        if runs is None and not is_read():
            note("[run stopped: nothing is reading the output, and recording is off]")
            raise KeyboardInterrupt

    def on_value(value: JsonValue, text: str | None) -> None:
        if not as_json:
            out(json.dumps(value, ensure_ascii=False) if text is None else text)
        stop_if_lost()

    def on_action(number: int, given: Action) -> None:
        stop_if_lost()
        note(f"[action {number}: {given.target}.{given.call}{f' ({given.file})' if given.file else ''}]")

    started: list[Path] = []

    def on_start(path: Path) -> None:
        started.append(path)
        note(f"[run: {display_path(path)}]")

    outcome: runner.Outcome | None = None
    try:
        outcome = asyncio.run(
            runner.run(
                scenario,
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
            note(f"[run {status}: {display_path(started[0])}]")
    if outcome.failure is None:
        return OK
    _report(outcome.failure, show_traceback)
    return RAISED


def _ended_status(path: Path) -> str:
    """The status in a run file's last line (the run ended early, by an exception)."""
    try:
        last = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    except (OSError, ValueError, IndexError):
        return "error"
    return str(last.get("status", "error")) if last.get("kind") == "end" else "error"


def _report(failure: Failure, show_traceback: bool) -> None:
    if failure.during == "build":
        where = f"building {failure.id}"
    elif failure.during == "close":
        where = f"closing what action {failure.action} built" if failure.action else f"closing {failure.id}"
    else:
        where = f"in action {failure.action}"
    note(f"error {where}: {failure.type}: {failure.message}")
    if show_traceback and failure.traceback:
        note(failure.traceback.rstrip())


@app.command(name="root")
def show_root() -> int:
    """Print the root folder (stdout) and which setting chose it (stderr)."""
    found = _root()
    out(str(found.path))
    note(f"from: {found.source}")
    return OK


@app.command(name="clean")
def clean_root(
    *,
    dry_run: bool = False,
    yes: Annotated[bool, cyclopts.Parameter(name=["--yes", "-y"])] = False,
) -> int:
    """Remove every scenario, component, action, run and scratch file, once development has settled.

    This can't be undone. Everything in the root's scratch/ goes. In its other folders, anything
    that isn't verifiably otter-dev's is kept and listed, as is a run without an end that started
    under an hour ago, in case it is still going. At a terminal, removing needs a `y` answer;
    elsewhere the command refuses unless -y is given, so it never waits for input. To remove only
    runs, use `otter-dev runs clean`.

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
        note(f"kept ({why}): {display_path(path)}")
    return _remove(
        found.removable, "files", lambda: cleaning.remove(found.removable, root=root), dry_run=dry_run, yes=yes
    )


@app.command
def ui(
    *,
    port: int | None = None,
    no_open: Annotated[bool, cyclopts.Parameter(name="--no-open")] = False,
) -> int:
    """Look through scenarios and runs in a browser, and run them, until Ctrl-C. Needs `otter-dev[ui]`.

    Only this machine can open the page. It shows scenarios and runs as they are, including runs
    still going. A run started from it is an `otter-dev run` or `rerun` of its own, and is stopped
    when this is.

    Parameters
    ----------
    port
        Use this port. By default 4747, or the first free one after it.
    no_open
        Only print the page's address, and don't open a browser.
    """
    cwd = Path.cwd()
    root = _root()
    recorded = recording(cwd, os.environ)
    try:
        from otter_dev.ui.browser import open_page
        from otter_dev.ui.server import listen, serve
        from otter_dev.ui.views import Views
    except ModuleNotFoundError as exc:
        if (exc.name or "").partition(".")[0] not in {"fastapi", "starlette", "uvicorn"}:
            raise
        raise InvalidInput("the ui isn't installed; install otter-dev[ui] in place of otter-dev") from exc
    listening = listen(port)
    url = f"http://localhost:{listening.getsockname()[1]}/"
    out(url)
    if not no_open and not open_page(url):
        note("[no browser found; open the address yourself]")
    note("[Ctrl-C stops it]")
    serve(Views(root=root, folder=project_root(cwd), recording=recorded), listening)
    return OK


@runs_app.command(name="list")
def list_runs(
    *,
    scenario: str | None = None,
    component: str | None = None,
    status: list[RunStatus] | None = None,
    last: int | None = None,
) -> int:
    """List recorded runs, newest first.

    Parameters
    ----------
    scenario
        Only runs of scenarios whose name contains this text.
    component
        Only runs with a component whose import path contains this text.
    status
        Only runs with this status; repeat to allow several.
    last
        Only the newest N runs.
    """
    found = find_runs(_root().runs, status=status, scenario=scenario, component=component)
    shown = found[:last] if last is not None else found
    for each in shown:
        out(_describe(each))
    note(f"{len(shown)} of {len(found)} runs" if last is not None else f"{len(found)} runs")
    return OK


@runs_app.command
def clean(
    *,
    older_than: str | None = None,
    keep: int | None = None,
    scenario: str | None = None,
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
    scenario
        Only runs of scenarios whose name contains this text.
    component
        Only runs with a component whose import path contains this text.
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
    candidates = select_runs(find_runs(_root().runs, status=status, scenario=scenario, component=component), now=now, older_than=age, keep=keep)
    selected, running = split_running(candidates, now=now)
    for each in running:
        note(f"kept (may still be running): {display_path(each.path)}")
    return _remove(
        [each.path for each in selected], "runs", lambda: remove_runs(selected), dry_run=dry_run, yes=yes
    )


def _remove(paths: list[Path], what: str, remove: Callable[[], None], *, dry_run: bool, yes: bool) -> int:
    """List `paths` and, once confirmed, `remove` them: at a terminal by a `y`, elsewhere by -y only,
    so that it never waits for input."""
    if dry_run or (paths and not yes):
        for path in paths:
            out(f"would remove: {display_path(path)}")
    if dry_run:
        note(f"would remove {len(paths)} {what}")
        return OK
    if paths and not yes:
        if not sys.stdin.isatty():
            raise InvalidInput(f"not removing {len(paths)} {what} without confirmation; pass -y to confirm")
        note(f"Remove {len(paths)} {what}? [y/N] ", end="")
        if sys.stdin.readline().strip().lower() not in {"y", "yes"}:
            note("cancelled; nothing removed")
            return OK
    remove()
    for path in paths:
        out(f"removed: {display_path(path)}")
    note(f"removed {len(paths)} {what}")
    return OK


def _describe(found: StoredRun) -> str:
    name = " ".join([found.started.scenario or "-", *(f"{id}={file}" for id, file in found.started.set.items())])
    if found.started.rerun_of is not None:
        name += f" (rerun of {found.started.rerun_of[:8]})"
    actions = len(found.scenario.actions) if found.scenario is not None else "-"
    return (
        f"{found.started.started_at:%Y-%m-%d %H:%M:%S}  {found.status:<11}  {name:<40}  "
        f"{actions:>2} actions  {found.lines:>5} lines  {display_path(found.path)}"
    )


def execute(argv: Sequence[str]) -> int:
    """Run the command `argv` (without the program name) and return its exit code."""
    try:
        result = app(list(argv), exit_on_error=False, print_error=True, result_action="return_value")
    except cyclopts.CycloptsError:
        return INVALID
    except InvalidInput as exc:
        note(f"error: {exc}")
        return INVALID
    except ProjectRaised as exc:  # importing a factory's module raised: nothing was recorded
        note(f"error importing a factory: {exc}")
        return RAISED
    except KeyboardInterrupt:
        return INTERRUPTED
    except Exception:
        note("otter-dev crashed; this is a bug in otter-dev:")
        note(traceback.format_exc().rstrip())
        return CRASHED
    return result if isinstance(result, int) else OK


def main(argv: Sequence[str] | None = None) -> NoReturn:
    code = execute(sys.argv[1:] if argv is None else argv)
    flush()
    sys.exit(code)
