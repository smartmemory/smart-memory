"""``sm uninstall`` asks before deleting memories and removes only SmartMemory's own files."""

from unittest.mock import patch

import pytest
from click.testing import CliRunner


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.delenv("SMARTMEMORY_DATA_DIR", raising=False)
    monkeypatch.setattr(
        "smartmemory_app.config.config_path", lambda: tmp_path / "config.toml"
    )
    monkeypatch.setattr("smartmemory_app.setup.DATA_DIR", tmp_path / ".smartmemory")
    return tmp_path


def _store(folder):
    folder.mkdir(exist_ok=True)
    (folder / "memory.db").write_text("memories")
    return folder


def _uninstall(*args, **kwargs):
    from smartmemory_app.setup import uninstall

    with (
        patch("smartmemory_app.daemon.stop_daemon"),
        patch("smartmemory_app.setup._uninstall_launchd_plist"),
        patch("smartmemory_app.setup._deregister_hooks"),
        patch("smartmemory_app.setup._remove_hooks"),
        patch("smartmemory_app.setup._remove_skills"),
    ):
        result = CliRunner().invoke(uninstall, list(args), **kwargs)
    assert result.exit_code == 0, result.output
    return result


def test_no_terminal_keeps_memories_and_says_where(home):
    folder = _store(home / ".smartmemory")
    result = _uninstall()
    assert (folder / "memory.db").exists()
    assert str(folder) in result.output


@pytest.mark.parametrize("answer,kept", [("n\n", True), ("\n", True), ("y\n", False)])
def test_on_a_terminal_it_asks(home, monkeypatch, answer, kept):
    monkeypatch.setattr("smartmemory_app.setup._can_ask", lambda: True)
    folder = _store(home / ".smartmemory")
    result = _uninstall(input=answer)
    assert "delete all local memories" in result.output
    assert (folder / "memory.db").exists() is kept


def test_delete_removes_only_smartmemory_files(home, monkeypatch):
    folder = _store(home / "shared")
    monkeypatch.setenv("SMARTMEMORY_DATA_DIR", str(folder))
    (folder / "thesis.docx").write_text("mine")
    (folder / "notes").mkdir()
    (folder / "notes" / "mine.md").write_text("mine")
    (folder / "sessions").mkdir()
    (folder / "sessions" / "a.json").write_text("{}")
    (folder / "sessions" / "mine.txt").write_text("mine")
    (folder / "hook-queue").mkdir()
    (folder / "hook-queue" / "job").write_text("x")
    result = _uninstall("--delete-data")
    left = sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))
    assert left == [
        "notes",
        "notes/mine.md",
        "sessions",
        "sessions/mine.txt",
        "thesis.docx",
    ]
    assert "thesis.docx" in result.output


def test_folder_set_only_in_config_is_the_one_handled(home):
    chosen = _store(home / "chosen")
    (home / "config.toml").write_text(f'[local]\ndata_dir = "{chosen}"\n')
    _uninstall("--delete-data")
    assert not chosen.exists()


def test_keep_and_delete_together_are_refused(home):
    from smartmemory_app.setup import uninstall

    folder = _store(home / ".smartmemory")
    result = CliRunner().invoke(uninstall, ["--keep-data", "--delete-data"])
    assert result.exit_code != 0
    assert (folder / "memory.db").exists()


def test_delete_removes_the_mark_of_a_starting_worker(home, monkeypatch):
    """Core leaves ``.worker.starting`` when a worker dies while it loads."""
    folder = _store(home / "store")
    monkeypatch.setenv("SMARTMEMORY_DATA_DIR", str(folder))
    (folder / ".worker.starting").write_text("123")
    _uninstall("--delete-data")
    assert not folder.exists()
