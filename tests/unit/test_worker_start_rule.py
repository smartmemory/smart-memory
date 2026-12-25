"""Every worker the app starts goes through core's one start rule (BUG-LITE-WORKERS-PILE-UP-ON-QUICK-SAVES-1)."""

import sys

import pytest
from filelock import FileLock

from smartmemory.pipeline.work_graph import spawn
from smartmemory_app import daemon, worker_entry

ENTRY = [sys.executable, "-P", "-m", "smartmemory_app.worker_entry", "--data-dir"]


@pytest.fixture
def launched(tmp_path, monkeypatch):
    """Recorded starts of both launchers on one store; nothing runs."""
    seen = []
    monkeypatch.setattr(
        "smartmemory.utils.process.subprocess.Popen",
        lambda argv, **kwargs: seen.append((argv, kwargs)),
    )
    monkeypatch.setattr(daemon, "_data_dir", lambda: tmp_path)
    monkeypatch.setattr(daemon, "_upgrade_worker_agent", lambda: None)
    monkeypatch.setattr(daemon, "_retire_legacy_workers", lambda: False)
    monkeypatch.setattr(worker_entry, "_older_core_reported", False, raising=False)
    return seen


def _start(launcher, folder):
    if launcher == "save":
        worker_entry.spawn_worker_if_idle(folder)
    else:
        daemon._start_workers()


ARGUMENTS = {"save": ["--idle-exit", "300"], "daemon": []}


@pytest.mark.parametrize("launcher", ["save", "daemon"])
def test_launcher_hands_core_its_own_command(tmp_path, monkeypatch, launcher):
    calls = []
    monkeypatch.setattr(
        spawn,
        "start_worker_once",
        lambda data_dir, command: calls.append(command(tmp_path)) or True,
    )
    monkeypatch.setattr(daemon, "_data_dir", lambda: tmp_path)
    monkeypatch.setattr(daemon, "_upgrade_worker_agent", lambda: None)
    monkeypatch.setattr(daemon, "_retire_legacy_workers", lambda: False)
    _start(launcher, tmp_path)
    assert calls == [[*ENTRY, str(tmp_path), *ARGUMENTS[launcher]]]


@pytest.mark.parametrize("launcher", ["save", "daemon"])
def test_older_core_still_starts_a_worker_and_says_so_once(
    tmp_path, monkeypatch, caplog, launched, launcher
):
    monkeypatch.delattr(spawn, "start_worker_once")
    _start(launcher, tmp_path)
    _start(launcher, tmp_path)
    command = [*ENTRY, str(tmp_path), *ARGUMENTS[launcher]]
    assert [argv for argv, _ in launched] == [command, command]
    assert launched[0][1]["cwd"] == str(tmp_path)
    assert [r.levelname for r in caplog.records].count("WARNING") == 1
    assert "older core" in caplog.text
    with FileLock(tmp_path / ".worker.lock"):
        _start(launcher, tmp_path)
    assert len(launched) == 2, "a running worker is not doubled"
