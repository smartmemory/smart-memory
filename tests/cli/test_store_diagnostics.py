"""Read-only diagnostics against real SQLite, native indexes and OS locks."""

import hashlib
import sqlite3

import pytest

from smartmemory_app.diagnostic_process import offline_checks as real_offline_checks


def make_store(path, dimension=384, items=1):
    from smartmemory.stores.vector.backends.usearch import UsearchVectorBackend

    path.mkdir(exist_ok=True)
    with sqlite3.connect(path / "memory.db") as db:
        db.execute(
            "CREATE TABLE nodes(item_id TEXT, memory_type TEXT, properties TEXT)"
        )
        db.executemany(
            "INSERT INTO nodes VALUES (?, 'semantic', '{\"node_category\":\"memory\"}')",
            [(str(i),) for i in range(items)],
        )
    with UsearchVectorBackend(
        collection_name="memory", persist_directory=str(path)
    ) as vector:
        vector.add(
            item_id="0",
            embedding=[1.0] + [0.0] * (dimension - 1),
            metadata={"content": "test"},
        )
    return path


def test_vector_diagnostics_readonly_and_persisted_path(tmp_path):
    from smartmemory_app.store_diagnostics import vector_rows, sqlite_rows

    path = make_store(tmp_path)
    before = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in path.iterdir()
        if p.is_file()
    }
    rows = vector_rows(path, 384)
    assert any("Vector load: OK" in row for row in rows)
    assert any("Vector dimension: OK" in row for row in rows)
    assert any("Vector count: OK" in row for row in rows)
    assert any("SQLite: OK" in row for row in sqlite_rows(path))
    after = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in path.iterdir()
        if p.is_file()
    }
    assert before == after


@pytest.mark.parametrize("mode", ["corrupt", "dimension", "count", "absent"])
def test_vector_failures_have_existing_repair_command(tmp_path, mode):
    from smartmemory_app.store_diagnostics import vector_rows

    path = make_store(
        tmp_path,
        dimension=3 if mode == "dimension" else 384,
        items=30 if mode == "count" else 1,
    )
    index = next(path.glob("*.usearch"))
    if mode == "corrupt":
        index.write_bytes(b"broken index")
    elif mode == "absent":
        index.unlink()
    rows = "\n".join(vector_rows(path, 384))
    prefix = {
        "corrupt": "Vector load",
        "dimension": "Vector dimension",
        "count": "Vector count",
        "absent": "Vector file",
    }[mode]
    assert f"{prefix}: warning:" in rows
    assert "smartmemory admin reindex" in rows


def test_write_lock_active_and_stale(tmp_path):
    import os
    from filelock import FileLock
    from smartmemory_app.store_diagnostics import lock_row

    lock = FileLock(tmp_path / ".write.lock")
    with lock:
        (tmp_path / ".worker.pid").write_text(str(os.getpid()))
        assert "Write lock: warning: live" in lock_row(tmp_path)
    (tmp_path / ".worker.pid").unlink()
    assert "ownership unverified" in lock_row(tmp_path)


def test_sqlite_corruption_has_explicit_reset_warning(tmp_path):
    from smartmemory_app.store_diagnostics import sqlite_rows

    (tmp_path / "memory.db").write_bytes(b"not SQLite")
    rows = "\n".join(sqlite_rows(tmp_path))
    assert "SQLite: warning:" in rows
    assert "smartmemory clear --yes" in rows and "deletes" in rows


def test_offline_probe_deadline_kills_blocking_native_import(monkeypatch, tmp_path):
    import os
    import time
    import psutil

    shadow = tmp_path / "blocking"
    package = shadow / "usearch"
    package.mkdir(parents=True)
    pid_file = tmp_path / "test_F_probe.pid"
    (package / "__init__.py").write_text(
        f"import os,time\nfrom pathlib import Path\nPath({str(pid_file)!r}).write_text(str(os.getpid()))\ntime.sleep(30)\n"
    )
    monkeypatch.setenv(
        "PYTHONPATH", str(shadow) + os.pathsep + os.environ.get("PYTHONPATH", "")
    )
    started = time.monotonic()
    rows = real_offline_checks("native", budget=0.5)
    assert time.monotonic() - started < 2
    assert "timed out" in rows[-1]
    assert pid_file.exists()
    assert not psutil.pid_exists(int(pid_file.read_text()))


# BUG-LITE-DOCTOR-MISCOUNTS-WAITING-VECTORS-1: new vectors wait in memory.fts.db until they
# are moved into the index file, so the file alone does not say how many a store has.

WIDTH = 8

_HOLDER = """
import sys
from smartmemory.stores.vector.backends.usearch import UsearchVectorBackend

store = UsearchVectorBackend(collection_name="memory", persist_directory=sys.argv[1])
for i in range(20):
    store.add(item_id=str(i), embedding=[1.0, float(i)] + [0.0] * 6, metadata={})
print("ready", flush=True)
sys.stdin.read()
"""


def _graph_items(path, ids):
    with sqlite3.connect(path / "memory.db") as db:
        db.execute("DROP TABLE IF EXISTS nodes")
        db.execute(
            "CREATE TABLE nodes(item_id TEXT, memory_type TEXT, properties TEXT)"
        )
        db.executemany(
            "INSERT INTO nodes VALUES (?, 'semantic', '{\"node_category\":\"memory\"}')",
            [(str(i),) for i in ids],
        )


def _open_vectors(path):
    from smartmemory.stores.vector.backends.usearch import UsearchVectorBackend

    return UsearchVectorBackend(collection_name="memory", persist_directory=str(path))


def _save(store, ids):
    for i in ids:
        store.add(
            item_id=str(i),
            embedding=[1.0, float(i)] + [0.0] * (WIDTH - 2),
            metadata={},
        )


def _files(path):
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in path.iterdir()
        if p.is_file() and not p.name.endswith("-shm")
    }


def _doctor(path):
    from smartmemory_app.store_diagnostics import vector_rows

    before = _files(path)
    rows = "\n".join(vector_rows(path, WIDTH))
    assert _files(path) == before, "doctor changed the store"
    return rows


def test_nothing_moved_yet_counts_waiting_vectors_while_another_process_writes(
    tmp_path,
):
    import subprocess
    import sys

    _graph_items(tmp_path, range(20))
    holder = subprocess.Popen(
        [sys.executable, "-c", _HOLDER, str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "ready"
        assert not (tmp_path / "memory.usearch").exists()
        rows = _doctor(tmp_path)
    finally:
        holder.kill()  # no exit fold
        holder.wait(timeout=30)
    assert "Vector count: OK (20 vectors vs 20 items)" in rows, rows
    assert f"Vector dimension: OK ({WIDTH})" in rows
    assert "warning" not in rows and "reindex" not in rows, rows


def test_moved_waiting_and_deleted_vectors_are_counted_once(tmp_path):
    store = _open_vectors(tmp_path)
    try:
        _save(store, range(20))
        store.flush()
        _save(store, range(20, 40))
        _save(store, [0, 1])  # saved again: in the file and waiting
        for i in (2, 3, 4, 20, 21):  # moved and waiting ones
            store.delete(item_id=str(i))
        _graph_items(tmp_path, range(35))
        rows = _doctor(tmp_path)
    finally:
        store.close()
    assert "Vector count: OK (35 vectors vs 35 items)" in rows, rows
    assert "warning" not in rows and "reindex" not in rows, rows


@pytest.mark.parametrize("loss", ["file_removed", "file_removed_then_saved", "never"])
def test_vectors_that_are_really_missing_still_warn(tmp_path, loss):
    store = _open_vectors(tmp_path)
    try:
        if loss == "never":
            _save(store, range(2))  # 30 notes, two have a vector, both waiting
        else:
            _save(store, range(30))
            store.flush()
            (tmp_path / "memory.usearch").unlink()
            if loss == "file_removed_then_saved":
                _save(store, range(30, 32))
        _graph_items(tmp_path, range(30))
        rows = _doctor(tmp_path)
    finally:
        store._dirty = False
        store.close()
    expected = "Vector count: warning:" if loss == "never" else "Vector file: warning:"
    assert expected in rows, rows
    assert "smartmemory admin reindex" in rows


def test_older_store_without_waiting_table_counts_the_index_file(tmp_path):
    with _open_vectors(tmp_path) as store:
        _save(store, range(12))
    with sqlite3.connect(tmp_path / "memory.fts.db") as db:
        (table,) = db.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE 'vec_pending_%'"
        ).fetchone()
        db.execute(f'DROP TABLE "{table}"')
    _graph_items(tmp_path, range(12))
    assert "Vector count: OK (12 vectors vs 12 items)" in _doctor(tmp_path)
