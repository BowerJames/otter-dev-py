"""otter-dev ui: what the page gets, following runs, who may ask, and the command."""

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from otter_dev.settings import resolve_root
from otter_dev.ui.follow import follow
from otter_dev.ui.server import create_app, listen
from otter_dev.ui.views import Views
from support import Otter, lines, only_run, run_files, run_id, write

SETUP = """
components:
  user: !component {factory: "a.b:user", config: {of: [!id made], key: !secret UI_KEY, url: !env UI_URL, model: !ref models:small}}
  made: !component {factory: "a.b:made", config: {own: !component {factory: "c:d"}}}
actions:
  - {target: user, action: greet}
  - {target: made, call: go, args: [!id user, {n: 1}]}
"""


@pytest.fixture
def client(project: Path) -> Iterator[TestClient]:
    views = Views(root=resolve_root(project, {}), folder=project, recording=True)
    with TestClient(create_app(views), base_url="http://localhost:4747") as client:
        yield client


def get(client: TestClient, path: str) -> Any:
    response = client.get(path)
    assert response.status_code == 200, response.text
    return response.json()


# --- Scenarios -----------------------------------------------------------------------------


def test_every_scenario_is_listed(client: TestClient, project: Path, otter: Otter) -> None:
    otter("run", "count")
    otter("run", "count")
    write(project, "scenarios/twice.yaml", "components: {a: !ref counter}\n")
    write(project, "scenarios/twice.json", "{}")
    write(project, "scenarios/notes.txt", "not a scenario")
    found = {each["name"]: each for each in get(client, "/api/scenarios")}
    assert set(found) == {"broken:without-components", "count", "several", "stop-a-loop", "tools", "twice"}
    count = found["count"]
    assert (count["components"], count["actions"], count["runs"], count["error"]) == (1, 2, 2, None)
    assert count["path"] == "local/scenarios/count.yaml" and count["last_run"]["status"] == "ok"
    assert count["last_run"]["id"] == get(client, "/api/runs")[0]["id"]
    assert "`components` must be" in found["broken:without-components"]["error"]
    assert "same name" in found["twice"]["error"]
    assert found["several"]["last_run"] is None


def test_a_setup_is_shown_without_its_code_or_environment(client: TestClient, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """None of the modules exist. The components are in the order they are built."""
    monkeypatch.setenv("UI_URL", "https://one.test")
    monkeypatch.delenv("UI_KEY", raising=False)
    write(project, "components/models/small.yaml", "factory: a.b:small\n")
    write(project, "scenarios/in/here.yaml", SETUP)
    found = get(client, "/api/scenarios/in:here")
    assert found["error"] is None
    made, user = found["setup"]["components"]
    here = "local/scenarios/in/here.yaml"
    assert made == {
        "id": "made",
        "factory": "a.b:made",
        "config": {"own": {"!component": {"factory": "c:d", "config": {}}}},
        "file": here,
        "uses": [],
        "note": None,
    }
    assert user["uses"] == ["made"] and user["config"] == {
        "of": [{"!id": "made"}],
        "key": {"!secret": "UI_KEY"},
        "url": {"!env": "UI_URL"},
        "model": {"!component": {"factory": "a.b:small", "config": {}, "file": "local/components/models/small.yaml"}},
    }
    greet, go = found["setup"]["actions"]
    assert (greet["file"], greet["call"], greet["uses"]) == ("greet", "__call__", [])
    assert (go["file"], go["args"], go["uses"]) == (None, [{"!id": "user"}, {"n": 1}], ["user"])
    assert found["setup"]["variables"] == [
        {"name": "UI_KEY", "secret": True, "is_set": False, "value": None},
        {"name": "UI_URL", "secret": False, "is_set": True, "value": "https://one.test"},
    ]


def test_a_component_in_a_file_says_so(client: TestClient) -> None:
    setup = get(client, "/api/scenarios/stop-a-loop")["setup"]
    assert [(each["id"], each["file"]) for each in setup["components"]] == [
        ("abort", "local/scenarios/stop-a-loop.yaml"),
        ("loop", "local/components/loop.yaml"),
    ]


def test_a_scenario_has_only_its_own_runs(client: TestClient, project: Path, otter: Otter) -> None:
    write(project, "scenarios/count-more.yaml", "components: {a: !ref counter}\n")
    otter("run", "count")
    otter("run", "count-more")
    assert [run["scenario"] for run in get(client, "/api/scenarios/count")["runs"]] == ["count"]
    broken = get(client, "/api/scenarios/broken:without-components")
    assert broken["setup"] is None and "`components` must be" in broken["error"]
    assert client.get("/api/scenarios/nope").status_code == 404


NOTED = """\
# What this is for.
components:
  it: !ref noted     # the one that counts
  other: !component {factory: "sample_things:Counter", config: {start: !env UI_START}}
actions:
  - {target: it, action: noted}     # gives 10
  - {target: other, call: total}
"""


@pytest.fixture
def noted(project: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("UI_START", "1")
    write(project, "components/noted.yaml", "# Starts at ten.\nfactory: sample_things:Counter\nconfig: {start: 10}\n")
    write(project, "actions/noted.yaml", "# Only looks.\ncall: total\n")
    return write(project, "scenarios/noted.yaml", NOTED)


def test_notes_come_from_every_file(client: TestClient, noted: Path) -> None:
    found = get(client, "/api/scenarios/noted")["setup"]
    assert found["about"] == "What this is for."
    assert [each["note"] for each in found["components"]] == ["the one that counts\nStarts at ten.", None]
    assert [each["note"] for each in found["actions"]] == ["gives 10\nOnly looks.", None]
    listed = {each["name"]: each["about"] for each in get(client, "/api/scenarios")}
    assert listed["noted"] == "What this is for." and listed["count"] is None


def test_the_files_of_a_scenario(client: TestClient, project: Path, noted: Path) -> None:
    write(project, "components/outer.yaml", "factory: a:b\nconfig: {in: !ref ./noted.yaml, gone: !ref nowhere}\n")
    noted.write_text(NOTED.replace("!ref noted ", "!ref outer "))
    found = get(client, "/api/scenarios/noted")
    assert "no component 'nowhere'" in found["error"] and found["setup"] is None
    folder = "local/components"
    assert [(file["path"], file["links"]) for file in found["files"]] == [
        (
            "local/scenarios/noted.yaml",
            [
                {"kind": "component", "name": "outer", "path": f"{folder}/outer.yaml"},
                {"kind": "action", "name": "noted", "path": "local/actions/noted.yaml"},
            ],
        ),
        (f"{folder}/outer.yaml", [{"kind": "component", "name": "./noted.yaml", "path": f"{folder}/noted.yaml"}]),
        (f"{folder}/noted.yaml", []),
        ("local/actions/noted.yaml", []),
    ]
    assert found["files"][0]["text"] == noted.read_text()
    noted.write_text("components: [")
    broken = get(client, "/api/scenarios/noted")
    assert broken["error"] is not None and broken["files"][0]["text"] == "components: ["


def test_which_run_is_of_the_scenario_as_it_is(
    client: TestClient, project: Path, otter: Otter, noted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its notes are shown beside no other: what they say may not be about what was run then."""

    def newest() -> Any:
        return get(client, f"/api/runs/{get(client, '/api/runs')[0]['id']}")

    assert get(client, "/api/scenarios/noted")["as_it_is"] is None
    assert otter("run", "noted").code == 0
    first = newest()
    assert get(client, "/api/scenarios/noted")["as_it_is"] == first["run"]["id"] and first["has_notes"]
    assert first["setup"]["about"] == "What this is for." and first["setup"]["actions"][0]["note"] == "gives 10\nOnly looks."

    assert otter("run", "noted", "--set", "it=async-counter").code == 0
    assert get(client, "/api/scenarios/noted")["as_it_is"] == first["run"]["id"]  # not the newest: it ran something else
    assert not newest()["has_notes"] and newest()["setup"]["about"] is None

    noted.write_text(NOTED.replace("gives 10", "gives ten"))  # a comment changes nothing that is run
    monkeypatch.delenv("UI_START")  # nor does the environment change how it is written
    assert get(client, "/api/scenarios/noted")["as_it_is"] == first["run"]["id"]
    write(project, "components/noted.yaml", "factory: sample_things:Counter\nconfig: {start: 11}\n")
    assert get(client, "/api/scenarios/noted")["as_it_is"] is None
    assert not get(client, f"/api/runs/{first['run']['id']}")["has_notes"]
    noted.unlink()
    assert not get(client, f"/api/runs/{first['run']['id']}")["has_notes"]


# --- Runs ----------------------------------------------------------------------------------


def test_runs_are_filtered_as_the_command_does(client: TestClient, project: Path, otter: Otter) -> None:
    write(project, "scenarios/bad.yaml", "components: {a: !ref counter}\nactions: [{target: a, action: fail}]\n")
    otter("run", "count")
    otter("run", "bad")
    otter("run", "tools")
    assert [run["scenario"] for run in get(client, "/api/runs")] == ["tools", "bad", "count"]
    assert [run["scenario"] for run in get(client, "/api/runs?status=error&status=interrupted")] == ["bad"]
    assert [run["scenario"] for run in get(client, "/api/runs?component=Counter")] == ["bad", "count"]
    assert [run["scenario"] for run in get(client, "/api/runs?scenario=oun")] == ["count"]
    assert client.get("/api/runs?status=nope").status_code == 422


def test_a_run_shows_what_it_ran_then(client: TestClient, project: Path, otter: Otter, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SAMPLE_BASE_URL", "https://one.test")
    monkeypatch.setenv("SAMPLE_API_KEY", "key-1234567890")
    path = write(project, "scenarios/made.yaml", "components: {it: !ref client}\nactions: [{target: it, call: describe}]\n")
    otter("run", "made")
    path.unlink()
    (project / "local" / "components" / "client.yaml").unlink()
    (file,) = run_files(project)
    found = get(client, f"/api/runs/{run_id(file)[:8]}")
    assert found["run"]["id"] == run_id(file) and found["run"]["path"] == f"local/runs/{file.name}"
    (it,) = found["setup"]["components"]
    assert it["config"]["base_url"] == "https://one.test" and it["config"]["api_key"] == {"!secret": "SAMPLE_API_KEY"}
    assert it["file"] is None and found["original"] is None and found["reruns"] == []
    assert "key-1234567890" not in json.dumps(found)
    assert client.get("/api/runs/ffffffff").status_code == 404


def test_a_rerun_and_its_original_lead_to_each_other(client: TestClient, project: Path, otter: Otter) -> None:
    otter("run", "count")
    first = only_run(project)[0]["id"]
    otter("rerun", first)
    second = get(client, "/api/runs")[0]
    assert get(client, f"/api/runs/{first}")["reruns"] == [second]
    assert get(client, f"/api/runs/{second['id']}")["original"]["id"] == first
    for file in run_files(project):
        if run_id(file) == first:
            file.unlink()
    found = get(client, f"/api/runs/{second['id']}")
    assert found["original"] is None and found["run"]["rerun_of"] == first


def test_a_run_from_before_scenarios(client: TestClient, project: Path) -> None:
    id = "0b5f6c1e-0000-4000-8000-000000000000"
    write(project, f"runs/{id}.jsonl", json.dumps({"kind": "run", "id": id, "started_at": "2026-01-01T00:00:00Z", "component": "x"}) + "\n")
    found = get(client, f"/api/runs/{id}")
    assert found["setup"] is None and found["run"]["status"] == "running" and not found["run"]["may_be_running"]


def test_a_run_being_written_is_read_up_to_there(client: TestClient, project: Path, otter: Otter) -> None:
    """Half a line is not an error, even one that stops inside a character."""
    otter("run", "count")
    (file,) = run_files(project)
    file.write_bytes(b"\n".join(file.read_bytes().split(b"\n")[:3]) + '\n{"kind":"item","value":"é'.encode()[:-1])
    assert get(client, "/api/runs")[0]["status"] == "running"


# --- Following -----------------------------------------------------------------------------


def events(text: str) -> list[tuple[int, Any]]:
    found = []
    for event in text.split("\n\n"):
        fields = dict(line.split(": ", 1) for line in event.split("\n") if ": " in line)
        if "id" in fields:
            found.append((int(fields["id"]), json.loads(fields["data"])))
    return found


def test_a_finished_run_is_sent_whole(client: TestClient, project: Path, otter: Otter) -> None:
    otter("run", "count")
    (file,) = run_files(project)
    response = client.get(f"/api/runs/{run_id(file)}/lines")
    assert response.headers["content-type"].startswith("text/event-stream")
    assert events(response.text) == list(enumerate(lines(file), start=1))
    assert response.text.endswith("event: over\ndata:\n\n")
    rest = client.get(f"/api/runs/{run_id(file)}/lines", headers={"Last-Event-ID": "3"})
    assert events(rest.text) == events(response.text)[3:]
    assert client.get("/api/runs/ffffffff/lines").status_code == 404


def test_new_lines_are_sent_as_they_are_written(tmp_path: Path) -> None:
    path = tmp_path / "run.jsonl"
    path.write_text('{"kind":"run"}\n{"kind":')

    async def write_on() -> None:
        await asyncio.sleep(0.05)
        for text in ('"item"}\n', '{"kind":"item"}\n{"kind":"end"}\n'):
            with path.open("a") as file:
                file.write(text)
            await asyncio.sleep(0.3)

    async def read() -> list[list[tuple[int, str]]]:
        writing = asyncio.create_task(write_on())
        found = [batch async for batch in follow(path)]
        await writing
        return found

    item, end = '{"kind":"item"}', '{"kind":"end"}'
    assert asyncio.run(asyncio.wait_for(read(), 5)) == [[(1, '{"kind":"run"}')], [(2, item)], [(3, item), (4, end)]]


def test_following_stops_with_the_file_or_the_server(tmp_path: Path) -> None:
    path = tmp_path / "run.jsonl"
    path.write_text('{"kind":"run"}\n')
    stop = False

    async def read(*, remove: bool) -> int:
        nonlocal stop
        count = 0
        async for _ in follow(path, stopping=lambda: stop):
            count += 1
            if remove:
                path.unlink()
            else:
                stop = True
        return count

    assert asyncio.run(asyncio.wait_for(read(remove=False), 5)) == 1
    stop = False
    assert asyncio.run(asyncio.wait_for(read(remove=True), 5)) == 1


# --- Who may ask, and what is sent -----------------------------------------------------------


def test_only_local_names_are_answered(client: TestClient) -> None:
    for host in ("localhost:4747", "127.0.0.1:9999", "localhost"):
        assert client.get("/api/project", headers={"Host": host}).status_code == 200
    for host in ("evil.test", "evil.test:4747", "localhost.evil.test"):
        for path in ("/api/project", "/api/runs", "/"):
            assert client.get(path, headers={"Host": host}).status_code == 400
    response = client.get("/api/project", headers={"Origin": "https://evil.test"})
    assert "access-control-allow-origin" not in response.headers
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_the_page_is_there_for_every_address_in_it(client: TestClient) -> None:
    for path in ("/", "/runs", "/runs/3f2a9c1e", "/scenarios/a:b"):
        response = client.get(path)
        assert response.status_code == 200 and '<div id="root">' in response.text
    for path in ("/api", "/api/nope", "/assets/nope.js", "/assets/%2e%2e/%2e%2e/server.py"):
        assert client.get(path).status_code == 404


def test_the_projects_code_is_never_imported(client: TestClient, project: Path) -> None:
    for path in ("/api/project", "/api/scenarios", "/api/runs", "/api/scenarios/count", "/api/scenarios/tools"):
        get(client, path)
    assert not {name for name in sys.modules if name.partition(".")[0] in {"sample_things", "scratch"}}


def test_what_the_page_is_told_about_the_project(client: TestClient, project: Path) -> None:
    assert get(client, "/api/project") == {"name": "sample", "path": str(project), "root": "local", "recording": True}


# --- The command ---------------------------------------------------------------------------


def test_the_command_serves_until_interrupted(project: Path) -> None:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "otter_dev", "ui", "--no-open", "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        url = process.stdout.readline().strip()
        assert url == f"http://localhost:{port}/"
        run = "3f2a9c1e-0000-4000-8000-000000000000"
        write(project, f"runs/{run}.jsonl", json.dumps({"kind": "run", "id": run, "started_at": "2026-01-01T00:00:00Z"}) + "\n")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/runs/{run}/lines", timeout=10) as following:
            assert following.readline() == b"id: 1\n"
            started = time.monotonic()
            process.send_signal(signal.SIGINT)  # while a run is being followed
            _, err = process.communicate(timeout=10)
        assert process.returncode == 0 and time.monotonic() - started < 2.5
        assert err == "[Ctrl-C stops it]\n"
    finally:
        process.kill()


def test_a_port_in_use(project: Path, otter: Otter) -> None:
    with listen(None) as first:
        port = first.getsockname()[1]
        with listen(None) as second:
            assert second.getsockname()[1] > port
        result = otter("ui", "--no-open", "--port", str(port))
        assert result.code == 2 and f"port {port} is in use" in result.err
    assert otter("ui", "--no-open", "--port", "70000").code == 2


def test_without_the_ui_installed(project: Path) -> None:
    """Every other command works, and this one says what to install."""
    code = "import sys; sys.modules['fastapi'] = None; from otter_dev.cli import main; main(sys.argv[1:])"

    def run(*argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-c", code, *argv], capture_output=True, text=True, timeout=60, env=os.environ, check=False)

    assert run("run", "count").returncode == 0
    result = run("ui", "--no-open")
    assert result.returncode == 2 and "install otter-dev[ui]" in result.stderr
