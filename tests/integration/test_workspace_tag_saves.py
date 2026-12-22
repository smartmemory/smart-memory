"""BUG-LITE-WORKSPACE-TAG-SAVE-REFUSED-1: a local save tagged with a project workspace is stored and stays separated.

Real SQLite store and real ingest in a temp data dir. Every save path that carries a workspace is driven through its
own entry: the hook queue and its consumer, the daemon route, the CLI pin, the transcript capture.
"""

from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import smartmemory_app.storage as storage
from smartmemory_app import capture_queue, hook_consumer
from smartmemory_app.workspace_tag import TAG_KEY, row_workspace

pytestmark = pytest.mark.integration

A, B = "ws_aaaaaaaaaaaa", "ws_bbbbbbbbbbbb"


@pytest.fixture
def store(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("SMARTMEMORY_DATA_DIR", str(data))
    monkeypatch.setenv("SMARTMEMORY_MODE", "local")
    monkeypatch.setenv("SMARTMEMORY_RECALL_FLOOR", "0.1")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("SMARTMEMORY_WORKSPACE_ID", raising=False)
    storage._shutdown()
    monkeypatch.setattr(storage, "_memory", None)
    monkeypatch.setattr(storage, "_remote_memory", None)
    monkeypatch.setattr(storage, "_data_path", None)
    yield data
    storage._shutdown()


@pytest.fixture
def daemon(store):
    from smartmemory_app.local_api import api

    app = FastAPI()
    app.mount("/memory", api)
    with TestClient(app) as client:
        yield client


def _properties(item_id):
    conn = storage.get_memory()._graph.backend._conn
    row = conn.execute(
        "SELECT properties FROM nodes WHERE item_id=?", (item_id,)
    ).fetchone()
    return json.loads(row[0]) if row else None


def _by_origin(origin):
    conn = storage.get_memory()._graph.backend._conn
    rows = [json.loads(r[0]) for r in conn.execute("SELECT properties FROM nodes")]
    return [
        p for p in rows if p.get("origin") == origin and p["node_category"] == "memory"
    ]


def _make_old_form(item_id, workspace):
    """Rewrite one stored row to what core 2.0.1 and earlier stored: the tag in the ownership stamp."""
    from smartmemory.save.source_write import install_source_boundary

    conn = storage.get_memory()._graph.backend._write_conn
    properties = _properties(item_id)
    properties.pop(TAG_KEY, None)
    properties["workspace_id"] = workspace
    conn.execute("DROP TRIGGER temp.sm2_source_update")
    conn.execute(
        "UPDATE nodes SET properties=? WHERE item_id=?",
        (json.dumps(properties), item_id),
    )
    conn.commit()
    install_source_boundary(conn)


def _queue(root, phase, job_id, body, workspace=None):
    root = capture_queue.hook_queue_dir(root)
    payload = root / "payloads" / f"{job_id}.{phase}.json"
    payload.write_text(json.dumps(body))
    (root / "queue" / f"{job_id}.{phase}.json").write_text(
        json.dumps(
            {
                "phase": phase,
                "session_id": body["session_id"],
                "payload_path": str(payload),
                "workspace_id": workspace,
            }
        )
    )
    return root


HOOKS = [
    ("observe", "hook:observe", {"tool_name": "Edit", "tool_response": "ok"}),
    ("learn", "hook:learn", {"tool_name": "Bash", "error": "disk full"}),
    ("distill", "lifecycle:distill", {"last_assistant_message": "We chose Postgres."}),
]


# ── Saves ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("phase,origin,body", HOOKS)
def test_queued_hook_capture_is_stored_with_its_folder_tag(
    store, tmp_path, phase, origin, body
):
    from smartmemory_app.recall_format import derive_workspace_id

    project = tmp_path / "project"
    project.mkdir()
    body = {**body, "session_id": f"s-{phase}", "cwd": str(project)}
    root = _queue(store / "hook-queue", phase, "1", body)

    assert hook_consumer.consume(root, idle_exit=0, max_attempts=1) == 1

    assert capture_queue.hook_counts(root) == {"queue": 0, "running": 0, "dead": 0}
    [row] = _by_origin(origin)
    assert row_workspace(row) == derive_workspace_id(str(project))


def test_dead_lettered_capture_comes_back_through_requeue(store, monkeypatch):
    """The user's way back: captures this bug dead-lettered are stored by ``sm lifecycle requeue-hooks``."""
    body = {
        "session_id": "s",
        "cwd": "/",
        "last_assistant_message": "We chose Postgres.",
    }
    root = _queue(store / "hook-queue", "distill", "1", body, workspace=A)
    # The released behaviour: the workspace reaches core as its ownership stamp, and core refuses the save.
    with monkeypatch.context() as old:
        old.setattr(storage, "tag_properties", dict)
        hook_consumer.consume(root, idle_exit=0, max_attempts=1)
    assert capture_queue.hook_counts(root)["dead"] == 1
    assert _by_origin("lifecycle:distill") == []

    assert capture_queue.run_requeue_dead_hooks(None, False, root) == 0
    hook_consumer.consume(root, idle_exit=0, max_attempts=1)

    assert capture_queue.hook_counts(root) == {"queue": 0, "running": 0, "dead": 0}
    [row] = _by_origin("lifecycle:distill")
    assert "We chose Postgres." in row["content"]
    assert row_workspace(row) == A


def test_daemon_ingest_with_workspace_or_cwd_is_stored_and_separated(
    daemon, tmp_path, monkeypatch
):
    # Two plain folders, even when the temp dir itself sits inside a git checkout.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.resolve()))
    here, there = tmp_path / "here", tmp_path / "there"
    here.mkdir()
    there.mkdir()
    origin = {"origin": "cli:add"}

    def ingest(**body):
        response = daemon.post("/memory/ingest", json={"context": origin, **body})
        assert response.status_code == 200, response.text
        return response.json()["item_id"]

    def recall(**params):
        return daemon.get("/memory/recall", params={"top_k": 10, **params}).json()[
            "context"
        ]

    ingest(content="alpha note about invoices", workspace_id=A)
    ingest(content="beta note about payroll", workspace_id=B)
    ingest(content="folder note about shipping", cwd=str(here))
    ingest(content="untagged note about lunch")

    alpha, beta = recall(workspace_id=A), recall(workspace_id=B)
    assert "invoices" in alpha and "payroll" not in alpha and "shipping" not in alpha
    assert "payroll" in beta and "invoices" not in beta and "shipping" not in beta
    assert "shipping" in recall(cwd=str(here))
    assert "shipping" not in recall(cwd=str(there))
    assert "lunch" in alpha and "lunch" in beta


def test_cli_add_uses_the_pinned_workspace(store, monkeypatch):
    from click.testing import CliRunner

    from smartmemory_app import cli

    monkeypatch.setattr(cli, "_daemon_request", lambda *a, **k: None)
    runner = CliRunner()
    created = runner.invoke(
        cli.cli, ["workspace", "create", "proj", "--switch"], catch_exceptions=False
    )
    assert created.exit_code == 0, created.output
    added = runner.invoke(cli.cli, ["add", "pinned note about tax"])
    assert added.exit_code == 0, added.output

    [row] = _by_origin("cli:add")
    pinned = row_workspace(row)
    assert pinned and pinned in created.output
    from smartmemory_app.cli_workspace import _local_counts

    assert _local_counts()[pinned] == 1


def test_transcript_capture_is_stored_with_its_workspace(store, tmp_path, monkeypatch):
    from smartmemory_app import capture_worker

    monkeypatch.setenv("SMARTMEMORY_CAPTURE_HOLD", "0")
    transcript = tmp_path / "session.jsonl"
    turns = [("user", "We use Postgres for billing."), ("assistant", "Noted.")]
    transcript.write_text(
        "".join(
            json.dumps(
                {
                    "type": role,
                    "sessionId": "s",
                    "cwd": "/",
                    "timestamp": "2026-12-22T00:00:00Z",
                    "message": {"role": role, "content": text},
                }
            )
            + "\n"
            for role, text in turns
        )
    )
    job = capture_queue.enqueue("s", str(transcript), A, "/")

    receipt = capture_worker.capture_transcript(job)

    [item_id] = receipt["item_ids"]
    assert row_workspace(_properties(item_id)) == A


def test_session_lesson_keeps_its_workspace(store):
    from smartmemory_app.lesson_lifecycle import decision_workspace
    from smartmemory_app.recall_format import _item_to_recall_dict
    from smartmemory_app.workspace_tag import tag_properties

    mem = storage.get_memory()
    context = {"workspace_id": A, "session_id": "s"}
    lesson = mem.add_decision(
        content="Deploy on Tuesdays", context_snapshot=tag_properties(context)
    )
    mem.update_properties(lesson.decision_id, tag_properties(context))

    assert decision_workspace(mem, mem.get_decision(lesson.decision_id)) == A
    [row] = mem._graph.search_nodes({"memory_type": "decision"})
    assert _item_to_recall_dict(row)["metadata"]["workspace_id"] == A
    assert _properties(lesson.decision_id)[TAG_KEY] == A


# ── Edit and delete ────────────────────────────────────────────────────────


@pytest.mark.parametrize("old_form", [False, True], ids=["new", "stored-by-2.0.1"])
@pytest.mark.parametrize("mode", ["merge", "replace"])
def test_edit_keeps_the_tag(daemon, mode, old_form):
    item_id = storage.ingest(
        "alpha note", properties={"workspace_id": A}, origin="cli:add"
    )
    if old_form:
        _make_old_form(item_id, A)

    response = daemon.patch(
        f"/memory/{item_id}",
        json={"properties": {"content": "edited note", TAG_KEY: B}, "write_mode": mode},
    )

    assert response.status_code == 200, response.text
    row = _properties(item_id)
    assert row["content"] == "edited note"
    assert row_workspace(row) == A
    assert "edited note" not in storage.recall(top_k=10, workspace_id=B)
    assert "edited note" in storage.recall(top_k=10, workspace_id=A)


@pytest.mark.parametrize("old_form", [False, True], ids=["new", "stored-by-2.0.1"])
def test_delete_removes_a_tagged_row(daemon, old_form):
    item_id = storage.ingest("alpha note", properties={"workspace_id": A})
    if old_form:
        _make_old_form(item_id, A)

    assert daemon.delete(f"/memory/{item_id}").status_code == 204
    assert _properties(item_id) is None


@pytest.mark.parametrize(
    "stamps", [{"tenant_id": "tenant_x"}, {"user_id": "someone"}, {"scope": "personal"}]
)
def test_another_owners_row_is_still_refused(store, stamps):
    """The ownership refusal is not weakened: a row this store never tagged itself is not claimed."""
    from smartmemory.save.source_write import SourceWriteRefused

    item_id = storage.ingest("someone else's note")
    _make_old_form(item_id, A)
    conn = storage.get_memory()._graph.backend._write_conn
    from smartmemory.save.source_write import install_source_boundary

    foreign = {**_properties(item_id), **stamps}
    conn.execute("DROP TRIGGER temp.sm2_source_update")
    conn.execute(
        "UPDATE nodes SET properties=? WHERE item_id=?", (json.dumps(foreign), item_id)
    )
    conn.commit()
    install_source_boundary(conn)

    with pytest.raises(SourceWriteRefused):
        storage.get_memory().update_properties(item_id, {"content": "taken"})
    with pytest.raises(SourceWriteRefused):
        storage.delete(item_id)
    assert _properties(item_id) == foreign


def test_search_and_get_answer_the_workspace(store):
    item_id = storage.ingest("alpha note", properties={"workspace_id": A})
    storage.ingest("beta note", properties={"workspace_id": B})

    assert storage.get(item_id)["metadata"]["workspace_id"] == A
    found = storage.search("*", filters={"workspace_id": A})
    assert [r["item_id"] for r in found] == [item_id]


# ── Edge paths (review-codex M1, M2, M3, L1) ───────────────────────────────


@pytest.mark.parametrize("label", ["local", "lite_" + "a" * 32])
def test_label_that_looks_like_a_store_identity_is_kept(daemon, label):
    response = daemon.post(
        "/memory/ingest",
        json={
            "content": "oranges invoice",
            "workspace_id": label,
            "context": {"origin": "cli:add"},
        },
    )

    assert response.status_code == 200, response.text
    item_id = response.json()["item_id"]
    assert row_workspace(_properties(item_id)) == label
    assert storage.get(item_id)["metadata"]["workspace_id"] == label
    assert "oranges" not in storage.recall(top_k=10, workspace_id=B)
    assert "oranges" in storage.recall(top_k=10, workspace_id=label)
    storage.get_memory().update_properties(item_id, {"content": "pears invoice"})
    assert row_workspace(_properties(item_id)) == label


def _abort(when):
    """A temporary trigger that fails one statement on the store's writing connection."""
    conn = storage.get_memory()._graph.backend._write_conn
    conn.execute(
        f"CREATE TEMP TRIGGER test_abort BEFORE {when} "
        "BEGIN SELECT RAISE(ABORT, 'test stop'); END"
    )
    conn.commit()


@pytest.mark.parametrize("method", ["delete", "delete_with_report"])
def test_failed_delete_leaves_the_row_in_its_project(store, method):
    item_id = storage.ingest(
        "apricot invoice", properties={"workspace_id": A}, origin="cli:add"
    )
    _make_old_form(item_id, A)
    conn = storage.get_memory()._graph.backend._write_conn
    conn.execute(
        f"CREATE TEMP TRIGGER test_abort BEFORE DELETE ON nodes WHEN OLD.item_id = '{item_id}' "
        "BEGIN SELECT RAISE(ABORT, 'test stop'); END"
    )
    conn.commit()

    with pytest.raises(sqlite3.IntegrityError, match="test stop"):
        getattr(storage.get_memory(), method)(item_id)

    assert row_workspace(_properties(item_id)) == A
    assert "apricot" not in storage.recall(top_k=10, workspace_id=B)
    assert "apricot" in storage.recall(top_k=10, workspace_id=A)


def _supersede(item_id, metadata=None):
    from smartmemory.models.memory_item import MemoryItem

    item = MemoryItem(
        content="crates of raspberries",
        memory_type="episodic",
        origin="cli:add",
        metadata=metadata or {},
    )
    new_id = storage.get_memory().ingest_superseding(item, supersedes=item_id)
    assert new_id
    return new_id


@pytest.mark.parametrize("old_form", [False, True], ids=["new", "stored-by-2.0.1"])
def test_superseding_note_inherits_the_label(store, old_form):
    item_id = storage.ingest(
        "crates of apples", properties={"workspace_id": A}, origin="cli:add"
    )
    if old_form:
        _make_old_form(item_id, A)

    new_id = _supersede(item_id)

    assert row_workspace(_properties(new_id)) == A
    assert "raspberries" not in storage.recall(top_k=10, workspace_id=B)
    assert "raspberries" in storage.recall(top_k=10, workspace_id=A)


@pytest.mark.parametrize("key", ["workspace_id", TAG_KEY])
def test_superseding_note_keeps_its_own_label(store, caplog, key):
    item_id = storage.ingest("crates of apples", properties={"workspace_id": A})

    new_id = _supersede(item_id, {key: B})

    assert row_workspace(_properties(new_id)) == B
    assert f"moves it from workspace {A} to {B}" in caplog.text


@pytest.mark.parametrize("own", [None, B], ids=["inherits", "own-label"])
def test_superseding_decision_inherits_the_label(store, own):
    from smartmemory.models.decision import Decision
    from smartmemory_app.lesson_lifecycle import decision_workspace
    from smartmemory_app.workspace_tag import tag_properties

    mem = storage.get_memory()
    old = mem.add_decision(
        content="Deploy on Tuesdays",
        context_snapshot=tag_properties({"workspace_id": A}),
    )
    mem.update_properties(old.decision_id, tag_properties({"workspace_id": A}))
    replacement = Decision(
        decision_id="dec_replacement",
        content="Deploy on Fridays",
        context_snapshot={"workspace_id": own} if own else {},
    )

    mem.supersede_decision(old.decision_id, replacement, "changed")

    new = mem.get_decision("dec_replacement")
    assert decision_workspace(mem, new) == (own or A)
    assert storage.get("dec_replacement")["metadata"]["workspace_id"] == (own or A)


def test_decide_replace_keeps_the_label(store):
    from smartmemory_app.lesson_lifecycle import decision_workspace
    from smartmemory_app.local_decisions import (
        ConflictChoice,
        DecisionWrite,
        create_decision,
    )
    from smartmemory_app.workspace_tag import tag_properties

    mem = storage.get_memory()
    old = mem.add_decision(
        content="Deploy on Tuesdays",
        context_snapshot=tag_properties({"workspace_id": A}),
    )

    made = create_decision(
        DecisionWrite(
            content="Deploy on Fridays",
            rationale="changed",
            conflict_choices={old.decision_id: ConflictChoice(choice="replace")},
        )
    )

    new = mem.get_decision(made["decision_id"])
    assert decision_workspace(mem, new) == A


def test_wildcard_with_exact_type_false_lists_everything(store):
    for word in ("one", "two", "three"):
        storage.ingest(f"{word} note", origin="cli:add")

    assert len(storage.search("*", top_k=1, exact_type=False)) == len(
        storage.search("*", top_k=1)
    )
    assert len(storage.search("*", top_k=1, exact_type=False)) == 3


# ── sm clear (review L1) ───────────────────────────────────────────────────


def test_clear_drops_waiting_captures(store, tmp_path, monkeypatch):
    from smartmemory_app.capture_slices import read_offset
    from smartmemory_app.store_reset import remove_store_files

    storage.ingest("a stored note")
    body = {"session_id": "s", "cwd": "/", "last_assistant_message": "secret plan"}
    root = _queue(store / "hook-queue", "distill", "1", body)
    _queue(root, "distill", "2", body)
    (root / "queue" / "2.distill.json").rename(root / "dead" / "2.distill.json")
    spill = store / "hook-spill"
    spill.mkdir()
    (spill / "20261222T000000000000Z-1-learn.json").write_text("{}")
    (store / "folders").mkdir()
    (store / "folders" / "abc.json").write_text("{}")
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("secret plan\n")
    monkeypatch.setenv("SMARTMEMORY_CAPTURE_HOLD", "0")
    capture_queue.enqueue("s", str(transcript), A)
    monkeypatch.setenv("SMARTMEMORY_CAPTURE_HOLD", "1")
    held = tmp_path / "held.jsonl"
    held.write_text("another secret\n")
    capture_queue.enqueue("s2", str(held), A)
    storage._shutdown()

    remove_store_files(store)

    hook_consumer.consume(root, idle_exit=0)
    assert _by_origin("lifecycle:distill") == []
    assert capture_queue.jobs() == []
    for name in ("hook-queue", "hook-spill", "folders", "captures"):
        left = [p for p in (store / name).rglob("*.json") if p.parent.name != "offsets"]
        assert left == []
    captures = store / "captures"
    for path in (transcript, held):  # the next capture starts after the cleared text
        assert read_offset(captures, str(path.resolve())) == path.stat().st_size


def test_clear_refuses_while_a_capture_is_being_saved(store):
    from filelock import FileLock

    from smartmemory_app.store_reset import remove_store_files

    storage.ingest("a stored note")
    storage._shutdown()
    root = capture_queue.hook_queue_dir(store / "hook-queue")
    with FileLock(root / "worker.lock"), pytest.raises(RuntimeError, match="refused"):
        remove_store_files(store)
    with sqlite3.connect(store / "memory.db") as db:
        assert db.execute("SELECT COUNT(*) FROM nodes").fetchone()[0] > 0
