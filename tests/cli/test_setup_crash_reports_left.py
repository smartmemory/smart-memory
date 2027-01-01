"""What review r2 left: an unlisted stored provider on the full screen, and a mark left behind.

Same throwaway HOME and recorder as test_setup_crash_reports: nothing leaves the computer.
"""

# ruff: noqa: F811  (the imported fixtures are used by name)
from __future__ import annotations

import asyncio
import threading

import click
import pytest
from filelock import FileLock

from smartmemory_app import config, config_store, setup
from tests.cli.test_setup_crash_reports import (  # noqa: F401  (fixtures)
    _tui,
    file_table,
    ok,
    run,
    sent,
    stored,
    terminal,
    write_config,
)
from tests.cli.test_setup_crash_reports_breaks import (  # noqa: F401  (fixtures)
    _another_program,
    _login,
    _queue_unsent,
    _restore_endpoint,
    write_stored,
)
from tests.unit.test_setup_resumable import world  # noqa: F401  (fixture)


def _enter_to_summary(monkeypatch):
    """Press Enter on every screen of the full-screen setup. Returns what was shown."""
    from smartmemory_app import setup_tui

    async def nothing_found(name):
        return []

    monkeypatch.setattr(setup_tui, "lite_installed", lambda: True)
    monkeypatch.setattr(setup_tui, "_discover_models", nothing_found)
    rows = {}

    async def drive():
        app = setup_tui.SetupApp()
        async with app.run_test() as pilot:
            for _ in range(8):
                if type(app.screen).__name__ == "SummaryScreen":
                    break
                for found in app.screen.query(setup_tui.OptionList):
                    if found.id in ("llm-list", "embed-list"):
                        rows[found.id] = (
                            found.get_option_at_index(0).id,
                            found.highlighted,
                        )
                await pilot.press("enter")
                await pilot.pause()
            return app._result

    return asyncio.run(drive()), rows


def test_full_screen_enter_keeps_a_provider_that_is_not_listed(sent, monkeypatch):
    table = write_stored(llm_provider="deepseek", llm_model="deepseek-chat")
    result, rows = _enter_to_summary(monkeypatch)
    setup._apply_setup_result(result)
    assert file_table()["local"] == table
    assert rows["llm-list"] == ("deepseek", 0)


def test_full_screen_enter_keeps_an_embedding_provider_that_is_not_listed(
    sent, monkeypatch
):
    table = write_stored(llm_provider="none", embedding_provider="voyage")
    result, rows = _enter_to_summary(monkeypatch)
    setup._apply_setup_result(result)
    assert file_table()["local"] == table
    assert rows["embed-list"] == ("voyage", 0)


def _mark():
    return config.config_path().parent / config_store.PENDING_NAME


@pytest.mark.parametrize("failure", [KeyboardInterrupt, PermissionError])
def test_a_stored_yes_wins_over_a_mark_left_behind(
    sent, terminal, monkeypatch, failure
):
    """Stopped, or refused, between storing the answer and removing the mark."""
    _queue_unsent(monkeypatch)
    real = type(_mark()).unlink

    def unlink(path, *args, **kwargs):
        if path.name == config_store.PENDING_NAME:
            raise failure()
        real(path, *args, **kwargs)

    with monkeypatch.context() as broken:
        broken.setattr(type(_mark()), "unlink", unlink)
        run("setup", "--mode", "local", typed="y\nnone\nlocal\nsm\n\n")
    assert _mark().exists()
    assert file_table()["smartmemory"]["crash_reports"] is True
    _another_program()
    assert len(sent) == 1


@pytest.mark.parametrize("answer", [True, False])
def test_no_mark_is_made_over_an_answer_another_program_just_stored(
    sent, monkeypatch, answer
):
    """The other program answers after this one looked and before it makes the mark."""
    from smartmemory_app import crash_consent

    other = threading.Thread(target=crash_consent.record, args=(answer,))
    real = config_store.mark_answer_pending

    def mark():
        other.start()
        other.join(0.5)
        real()

    monkeypatch.setattr(config_store, "mark_answer_pending", mark)
    crash_consent.start_asking()
    other.join(10)
    assert stored() is answer
    assert not _mark().exists()


def _break_off(monkeypatch):
    with monkeypatch.context() as broken:

        def interrupted(*args, **kwargs):
            raise click.Abort

        broken.setattr(click, "confirm", interrupted)
        assert run("setup", "--mode", "local").exit_code != 0


def test_another_program_saving_settings_does_not_answer_the_question(
    sent, terminal, monkeypatch
):
    _queue_unsent(monkeypatch)
    _break_off(monkeypatch)
    _login(monkeypatch)
    assert file_table()["smartmemory"] == {"mode": "remote"}
    _another_program()
    assert sent == []
    ok(run("config", "crash_reports", "true"))
    _another_program()
    assert len(sent) == 1


def test_uninstall_after_a_yes_leaves_no_mark(sent):
    write_config('[smartmemory]\nmode = "local"\ncrash_reports = true\n')
    _mark().touch()
    setup._remove_config_file()
    assert not config.config_path().exists()
    assert not _mark().exists()


def test_uninstall_with_an_unreadable_config_keeps_reports_off(sent):
    write_config("[smartmemory\n")
    setup._remove_config_file()
    assert file_table() == {"smartmemory": {"crash_reports": False}}


def test_a_busy_config_stops_the_full_screen_question_with_a_message(sent, monkeypatch):
    from smartmemory_app import setup_tui

    monkeypatch.setattr(config_store, "LOCK_SECONDS", 0.2)
    config.config_path().parent.mkdir(parents=True, exist_ok=True)

    async def drive():
        app = setup_tui.SetupApp()
        async with app.run_test() as pilot:
            await pilot.pause()
        return app._setup_error

    with FileLock(f"{config.config_path().resolve()}.lock"):
        error = asyncio.run(drive())
    assert "Nothing was changed" in (error or "")
    assert not _mark().exists()
