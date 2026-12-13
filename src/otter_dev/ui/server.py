"""The server behind the page: routes over otter_dev.ui.views, and the page's own files.

Run files can hold anything the project's code returned or logged, so only this machine can reach
the server (127.0.0.1), and it answers only requests addressed to it by a local name. Without that
check, a website could reach it by pointing its own name at 127.0.0.1. No other site may read what it
sends, as it never says so (CORS). Any site can still send it something, unread, so it deletes files
and starts runs only for a request that its own page made.
"""

import errno
import os
import signal
import socket
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import FrameType
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from otter_dev.errors import InvalidInput
from otter_dev.records import RunLine
from otter_dev.runs import find_run
from otter_dev.scenarios import find_scenarios
from otter_dev.ui.follow import follow
from otter_dev.ui.launch import Launcher, NotStarted
from otter_dev.ui.models import CleanUp, Deleted, Project, Run, RunDetail, RunStatus, ScenarioDetail, ScenarioSummary, Started, ToDelete
from otter_dev.ui.views import Views

__all__ = ["DEFAULT_PORT", "create_app", "listen", "serve"]

DEFAULT_PORT = 4747
_TRIES = 20
_MOST = 100_000
"""The most days, or runs to keep, that can be asked for."""
_STATIC = Path(__file__).parent / "static"
_HEADERS = [
    (b"content-security-policy", b"default-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"cache-control", b"no-store"),
]


def create_app(views: Views, *, stopping: Callable[[], bool] = lambda: False, launcher: Launcher | None = None) -> FastAPI:
    """`stopping` says when the server is to stop, so that runs being followed don't hold it up."""
    launcher = launcher or Launcher(Path.cwd())
    views = replace(views, can_stop=launcher.is_going)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await launcher.close()

    app = FastAPI(title="otter-dev ui", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(_Headers)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"], www_redirect=False)

    @app.exception_handler(InvalidInput)
    def not_found(request: Request, exc: InvalidInput) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.get("/api/project")
    def project() -> Project:
        return views.project()

    @app.get("/api/scenarios")
    def scenarios() -> list[ScenarioSummary]:
        return views.scenarios()

    @app.get("/api/scenarios/{name}")
    def scenario(name: str) -> ScenarioDetail:
        return views.scenario(name)

    @app.post("/api/scenarios/{name}/run", dependencies=[Depends(_from_the_page)])
    async def start(name: str) -> Started:
        """Answers once the run has started, or with why it didn't."""
        if all(each != name for each, _ in find_scenarios(views.root)):
            raise InvalidInput(f"no scenario {name!r}")
        return await launch("run", name)

    @app.post("/api/runs/{run_id}/rerun", dependencies=[Depends(_from_the_page)])
    async def rerun(run_id: str) -> Started:
        """Answers as running a scenario does."""
        return await launch("rerun", find_run(views.root.runs, run_id).started.id)

    async def launch(command: str, name: str) -> Started:
        if not views.recording:
            raise HTTPException(409, "recording is off, so there would be nothing to show")
        try:
            return Started(id=await launcher.start(command, name))
        except NotStarted as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/runs/{run_id}/stop", dependencies=[Depends(_from_the_page)], status_code=204)
    async def stop(run_id: str) -> None:
        """Does nothing if it has ended. A run started elsewhere is stopped there."""
        launcher.stop(run_id)

    @app.get("/api/runs")
    def runs(
        scenario: str | None = None,
        component: str | None = None,
        status: Annotated[list[RunStatus] | None, Query()] = None,
    ) -> list[Run]:
        return views.runs(scenario=scenario, component=component, status=status)

    @app.get("/api/clean-up")
    def clean_up(
        older_than_days: Annotated[int, Query(ge=0, le=_MOST)] = 7, keep: Annotated[int, Query(ge=0, le=_MOST)] = 20
    ) -> CleanUp:
        return views.clean_up(older_than=timedelta(days=older_than_days), keep=keep)

    @app.post("/api/delete", dependencies=[Depends(_from_the_page)])
    def delete(body: ToDelete) -> Deleted:
        try:
            return views.delete(body.paths)
        except OSError as exc:
            raise HTTPException(500, f"not everything could be deleted: {exc}") from exc

    @app.get("/api/runs/{run_id}")
    def run(run_id: str) -> RunDetail:
        return views.run(run_id)

    @app.get(
        "/api/runs/{run_id}/lines",
        response_class=StreamingResponse,
        responses={200: {"model": RunLine, "description": "Server-sent events, each with one line of the run file."}},
    )
    def lines(run_id: str, last_event_id: Annotated[int, Header(ge=0)] = 0) -> StreamingResponse:
        """Every line of the run, then new ones as they are written, each as an event whose id is the
        line's number. An `over` event says that there will be no more. A browser that lost the
        connection asks for what comes after the last one it got."""
        path = find_run(views.root.runs, run_id).path

        async def events() -> AsyncIterator[str]:
            async for batch in follow(path, after=last_event_id, stopping=stopping):
                yield "".join(f"id: {number}\ndata: {line}\n\n" for number, line in batch)
            if not stopping():
                yield "event: over\ndata:\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    app.mount("/assets", StaticFiles(directory=_STATIC / "assets", check_dir=False))

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str) -> Response:
        """The page itself, for every address in it: it reads the address and shows what is there."""
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, f"no route /{path}")
        return FileResponse(_STATIC / "index.html")

    return app


def _from_the_page(request: Request, origin: Annotated[str | None, Header()] = None) -> None:
    """A browser says which site a POST is from, and doesn't let the site choose."""
    if origin != f"http://{request.headers.get('host')}":
        raise HTTPException(403, "only the page itself can do this")


class _Headers:
    """Adds `_HEADERS` to every response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                names = {name for name, _ in _HEADERS}
                message["headers"] = [*(each for each in message["headers"] if each[0] not in names), *_HEADERS]
            await send(message)

        await self.app(scope, receive, with_headers)


def listen(port: int | None) -> socket.socket:
    """A socket for the server: on `port`, or on the first free one from DEFAULT_PORT up."""
    if port is not None and not 1 <= port <= 65535:
        raise InvalidInput("--port must be from 1 to 65535")
    for each in [port] if port is not None else range(DEFAULT_PORT, DEFAULT_PORT + _TRIES):
        found = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name == "posix":  # elsewhere this would allow taking a port that is in use
            found.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            found.bind(("127.0.0.1", each))
            found.listen(128)
        except OSError as exc:
            found.close()
            if exc.errno == errno.EADDRINUSE:
                continue
            raise InvalidInput(f"can't use port {each}: {exc.strerror}") from exc
        return found
    if port is not None:
        raise InvalidInput(f"port {port} is in use; give another, or leave --port out to have a free one found")
    raise InvalidInput(f"ports {DEFAULT_PORT} to {DEFAULT_PORT + _TRIES - 1} are all in use; give another with --port")


def serve(views: Views, listening: socket.socket) -> None:
    """Serve the page until interrupted (Ctrl-C), which is how it is meant to end. The runs started from
    the page end with it, also if it ends because the terminal was closed."""
    launcher = Launcher(Path.cwd())
    app = create_app(views, stopping=lambda: server.should_exit, launcher=launcher)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=3))

    def hang_up(number: int, frame: FrameType | None) -> None:
        server.should_exit = True

    if sys.platform != "win32":
        signal.signal(signal.SIGHUP, hang_up)
    try:
        server.run(sockets=[listening])
    except KeyboardInterrupt:
        pass
    finally:
        launcher.interrupt()  # none are left, unless Ctrl-C was pressed again before they had ended
