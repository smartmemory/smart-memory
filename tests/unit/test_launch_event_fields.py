"""BUG-LITE-CRASH-REPORT-CARRIES-USER-TEXT-1 M2: launch events carry no name of the user's."""

import json
from types import SimpleNamespace

import httpx
import pytest
from click.testing import CliRunner
from fastapi import FastAPI
from fastapi.testclient import TestClient

from smartmemory_app import config, launch_metrics
from smartmemory_app.local_api import api

SECRET = "quillfeather-merger"
FULL = {
    "setup.complete": {"mode": "local", "warming": True, "resumed": True},
    "mcp.install": {"client": "claude-code", "dry_run": False},
    "index.start": {"languages": ["python", "typescript"]},
    "index.complete": {"files": 3, "entities": 4, "edges": 0, "elapsed_s": 1.5},
}
BAD_VALUES = [SECRET, [SECRET], {SECRET: 1}, None, float("nan")]


@pytest.fixture
def remote(monkeypatch, tmp_path):
    """A remote-mode install whose hosted service is a stand-in. Returns what it got."""
    monkeypatch.delenv("SMARTMEMORY_DISABLE_LAUNCH_METRICS", raising=False)
    monkeypatch.setenv("SMARTMEMORY_DATA_DIR", str(tmp_path / "data"))
    settings = SimpleNamespace(
        mode="remote", api_url="https://hosted.test", team_id="", daemon_port=19015
    )
    monkeypatch.setattr(config, "load_config", lambda: settings)
    monkeypatch.setattr(config, "get_api_key", lambda: "made-up")
    rows, client = [], httpx.Client

    def handler(request):
        rows.append(json.loads(request.content))
        return httpx.Response(200, json={}, request=request)

    def stub(**kwargs):
        return client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "Client", stub)
    monkeypatch.setattr(
        httpx, "post", lambda url, json=None, **kw: stub().post(url, json=json)
    )
    return rows


@pytest.fixture
def route(remote):
    app = FastAPI()
    app.mount("/memory", api)
    return lambda body: TestClient(app).post("/memory/launch/event", json=body)


@pytest.mark.parametrize("event", FULL)
def test_listed_fields_still_leave(remote, event):
    assert launch_metrics.emit(event, FULL[event]) is True
    assert remote == [{"event_type": event, "props": FULL[event]}]


@pytest.mark.parametrize("event", sorted(launch_metrics.VALID_EVENT_TYPES))
def test_nothing_else_leaves(remote, event):
    for value in BAD_VALUES:
        props = dict.fromkeys(FULL.get(event, ()), value)
        launch_metrics.emit(event, {**props, "repo": SECRET, SECRET: 1})
    assert [row["props"] for row in remote] == [{}] * len(BAD_VALUES)


def test_the_local_route_forwards_only_listed_fields(remote, route, tmp_path):
    props = {**FULL["index.complete"], "repo": SECRET, "path": f"/x/{SECRET}"}
    assert route({"event_type": "index.complete", "props": props}).status_code == 200
    assert remote == [{"event_type": "index.complete", "props": FULL["index.complete"]}]
    # A name of its own is not an event of ours: kept here without its fields, not sent.
    assert route({"event_type": SECRET, "props": {"repo": SECRET}}).status_code == 200
    assert route({"event_type": "index.start", "props": [SECRET]}).status_code == 200
    assert len(remote) == 2 and SECRET not in json.dumps(remote)


def test_local_mode_writes_no_repository_name(route, monkeypatch, tmp_path):
    config.load_config().mode = "local"
    monkeypatch.setattr(
        "smartmemory_app.storage._resolve_data_dir", lambda: tmp_path / "data"
    )
    route(
        {"event_type": "index.start", "props": {"repo": SECRET, "languages": ["all"]}}
    )
    row = json.loads((tmp_path / "data/launch_events.jsonl").read_text())
    assert row["props"] == {"languages": ["all"]}


def test_code_index_in_remote_mode_sends_no_folder_name(remote, monkeypatch, tmp_path):
    """The real command on a folder with a private name, with only the engine replaced."""
    from smartmemory.code.models import IndexResult
    from smartmemory_app import cli, storage

    folder = tmp_path / SECRET
    folder.mkdir()
    (folder / "a.py").write_text("x = 1\n")
    result = IndexResult(repo=SECRET, replaced=True, files_parsed=1, entities_created=2)
    engine = SimpleNamespace(ingest_code=lambda **kw: result)
    monkeypatch.setattr(storage, "get_memory", lambda: engine)
    for repo in (["--repo", SECRET], []):
        run = CliRunner().invoke(cli.cli, ["code", "index", str(folder), *repo])
        assert run.exit_code == 0, run.output
    assert [row["event_type"] for row in remote] == [
        "index.start",
        "index.complete",
    ] * 2
    assert SECRET not in json.dumps(remote)
    assert remote[1]["props"]["files"] == 1
