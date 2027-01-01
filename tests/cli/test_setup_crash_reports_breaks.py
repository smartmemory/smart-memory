"""Fix round 1: two programs, an interruption, and the other answers of setup.

Same throwaway HOME and recorder as test_setup_crash_reports: nothing leaves the computer.
"""

# ruff: noqa: F811  (the imported fixtures are used by name)
from __future__ import annotations

import asyncio
import os
import threading
from pathlib import Path

import click
import pytest
import tomli_w
from filelock import FileLock

from smartmemory_app import config, crash_reporter, port_probe, setup
from tests.cli.test_setup_crash_reports import (  # noqa: F401  (fixtures)
    HOW_OFF,
    LOCAL_ANSWERS,
    QUESTION,
    _tui,
    crash,
    file_table,
    local_setup,
    ok,
    run,
    sent,
    stored,
    terminal,
    write_config,
)
from tests.unit.test_setup_resumable import world  # noqa: F401  (fixture)

OFF = '[smartmemory]\nmode = "local"\ncrash_reports = false\n'


@pytest.fixture(autouse=True)
def _restore_endpoint(monkeypatch):
    """A stored llm_base_url is put in the environment by the config: undo that."""
    monkeypatch.setenv("OPENAI_BASE_URL", "")
    monkeypatch.delenv("OPENAI_BASE_URL")


@pytest.mark.parametrize("fails_at", ["replace", "echo"])
def test_uninstall_that_breaks_off_keeps_the_no(sent, monkeypatch, fails_at):
    write_config(OFF)

    def broken(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(
        *((os, "replace") if fails_at == "replace" else (click, "echo")), broken
    )
    with pytest.raises(KeyboardInterrupt):
        setup._remove_config_file()
    assert config.config_path().exists()
    assert stored() is False


def test_uninstall_never_takes_the_no_off_the_disk(sent, monkeypatch):
    write_config(OFF)
    removed = []
    real = Path.unlink

    def unlink(path, *args, **kwargs):
        removed.append(path.name)
        real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)
    setup._remove_config_file()
    assert "config.toml" not in removed
    assert file_table() == {"smartmemory": {"crash_reports": False}}


def _move_port(monkeypatch):
    monkeypatch.delenv("SMARTMEMORY_DAEMON_PORT")
    monkeypatch.setattr(
        port_probe, "probe_port", lambda p: port_probe.PortState(p, port_probe.FOREIGN)
    )
    monkeypatch.setattr(port_probe, "pick_free_port", lambda **k: 19556)
    port_probe.ensure_daemon_port_free(lambda line: None)


def _switch(monkeypatch):
    from smartmemory_app import cli_workspace

    monkeypatch.setattr(cli_workspace, "_save_session_selection", lambda *a: None)
    cli_workspace._switch_remote(config.load_config(), "ws_new")


def _login(monkeypatch):
    import httpx

    reply = httpx.Response(
        200,
        json={"default_team_id": "ws_new", "email": "x@example.com"},
        request=httpx.Request("GET", "http://x"),
    )
    monkeypatch.setattr(httpx, "get", lambda *a, **k: reply)
    monkeypatch.setattr(config, "set_api_key", lambda key: None)
    setup._remote_login("k" * 20, "http://127.0.0.1:1")


def _config_command(monkeypatch):
    ok(run("config", "daemon_port", "19556"))


def _email(monkeypatch):
    from smartmemory_app.cli import _remember_contact_email

    _remember_contact_email("person@example.com")


def _env_decision(monkeypatch):
    from smartmemory_app.env_pin import set_decision

    set_decision("SMARTMEMORY_LLM_MODEL", "ignore")


WRITERS = {
    "port_move": (_move_port, "19556"),
    "workspace_switch": (_switch, "ws_new"),
    "hosted_login": (_login, "ws_new"),
    "config_command": (_config_command, "19556"),
    "contact_email": (_email, "person@example.com"),
    "env_decision": (_env_decision, "SMARTMEMORY_LLM_MODEL"),
}


@pytest.mark.parametrize("name", WRITERS)
def test_an_opt_out_made_while_another_program_writes_stays(sent, monkeypatch, name):
    """The other program answers after this writer read the file and before it writes."""
    from smartmemory_app import crash_consent

    write_config('[smartmemory]\nmode = "local"\ncrash_reports = true\n')
    write, its_change = WRITERS[name]
    other = threading.Thread(target=crash_consent.save_answer, args=(False,))
    real = tomli_w.dumps

    def dumps(*args, **kwargs):
        if threading.current_thread() is threading.main_thread() and not other.ident:
            other.start()
            other.join(0.5)
        return real(*args, **kwargs)

    monkeypatch.setattr(tomli_w, "dumps", dumps)
    write(monkeypatch)
    other.join(10)
    assert stored() is False
    assert its_change in config.config_path().read_text(encoding="utf-8")


def test_a_lock_that_cannot_be_had_is_an_error_and_writes_nothing(sent, monkeypatch):
    from smartmemory_app import config_store

    write_config('[smartmemory]\nmode = "local"\ncrash_reports = true\n')
    before = config.config_path().read_bytes()
    monkeypatch.setattr(config_store, "LOCK_SECONDS", 0.2, raising=False)
    with FileLock(f"{config.config_path().resolve()}.lock"):
        for args in (("crash_reports", "false"), ("daemon_port", "19556")):
            result = run("config", *args)
            assert result.exit_code != 0, result.output
            assert "Nothing was changed" in result.output
    assert config.config_path().read_bytes() == before


def test_the_plain_writer_replaces_the_file_whole(sent, tmp_path):
    write_config(OFF)
    same_file = tmp_path / "hard-link"
    os.link(config.config_path(), same_file)
    cfg = config.load_config(apply_env=False)
    cfg.daemon_port = 19556
    config.save_config(cfg)
    assert same_file.read_text(encoding="utf-8") == OFF, "cut in place"
    assert file_table()["local"]["daemon_port"] == 19556


def test_a_writer_with_an_old_answer_does_not_carry_it_back(sent):
    write_config('[smartmemory]\nmode = "local"\ncrash_reports = true\n')
    old = config.load_config(apply_env=False)
    ok(run("config", "crash_reports", "false"))
    config.save_config(old)
    assert stored() is False


def _queue_unsent(monkeypatch):
    with monkeypatch.context() as offline:
        offline.setattr(crash_reporter, "_post", lambda payload: False)
        crash()


def _another_program():
    crash_reporter.release_sending()  # its own process holds nothing in memory
    crash_reporter.flush_outbox()


def test_a_broken_off_first_setup_leaves_reports_unsent(sent, terminal, monkeypatch):
    _queue_unsent(monkeypatch)

    def interrupted(*args, **kwargs):
        raise click.Abort

    monkeypatch.setattr(click, "confirm", interrupted)
    assert run("setup", "--mode", "local").exit_code != 0
    _another_program()
    ok(run("config"))
    assert sent == []
    ok(run("config", "crash_reports", "true"))
    _another_program()
    assert len(sent) == 1


def test_a_second_terminal_sends_nothing_while_the_question_is_open(
    sent, terminal, monkeypatch
):
    _queue_unsent(monkeypatch)
    seen = []

    def confirm(text, **kwargs):
        if QUESTION.rstrip("?") in text:
            _another_program()
            seen.append(len(sent))
        return False

    monkeypatch.setattr(click, "confirm", confirm)
    ok(run("setup", "--mode", "local", typed="none\nlocal\nsm\n\n"))
    assert seen == [0]
    assert sent == []


def test_quitting_the_full_screen_question_leaves_reports_unsent(sent, monkeypatch):
    _queue_unsent(monkeypatch)
    _tui(["q"])
    _another_program()
    assert sent == []
    _tui(["enter"])
    _another_program()
    assert len(sent) == 1


@pytest.mark.parametrize("yes, answered", [((), False), (("--yes",), True)])
def test_only_yes_or_a_person_answers_after_a_break_off(
    sent, terminal, monkeypatch, yes, answered
):
    _queue_unsent(monkeypatch)
    monkeypatch.setattr(
        click, "confirm", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt)
    )
    run("setup", "--mode", "local")
    monkeypatch.setattr("smartmemory_app.console.interactive_terminal", lambda: False)
    run("setup", "--mode", "local", *yes)
    _another_program()
    assert bool(sent) is answered


STORED = {
    "coreference": True,
    "llm_provider": "none",
    "llm_model": "",
    "llm_base_url": "http://127.0.0.1:1/v1",
    "embedding_provider": "ollama",
    "spacy_model": "en_core_web_trf",
    "daemon_port": 19555,
    "data_dir": "~/elsewhere",
}


def write_stored(mode: str = "local", **local) -> dict:
    table = {**STORED, **local}
    write_config(
        tomli_w.dumps(
            {"smartmemory": {"mode": mode, "crash_reports": False}, "local": table}
        )
    )
    return table


@pytest.mark.parametrize("mode", ["local", "remote"])
def test_enter_all_the_way_keeps_every_stored_choice(sent, terminal, mode):
    table = write_stored(mode)
    ok(run("setup", "--mode", "local", typed="\n" * 8))
    assert file_table()["local"] == table


def test_enter_keeps_the_stored_local_model(sent, terminal):
    table = write_stored(llm_provider="lmstudio", llm_model="my/model")
    ok(run("setup", "--mode", "local", typed="\n" * 9))
    assert file_table()["local"] == table


@pytest.mark.parametrize("args", [("--yes",), ()])
def test_a_run_that_cannot_ask_keeps_the_stored_mode_and_choices(sent, args):
    table = write_stored()
    ok(run("setup", *args))
    assert file_table()["smartmemory"]["mode"] == "local"
    assert file_table()["local"] == table


def test_enter_on_the_mode_question_keeps_local(sent, terminal):
    table = write_stored()
    ok(run("setup", typed="\n" * 9))
    assert file_table()["smartmemory"]["mode"] == "local"
    assert file_table()["local"] == table


@pytest.mark.parametrize(
    "provider, model", [("none", ""), ("lmstudio", "my/model"), ("openai", "")]
)
def test_full_screen_enter_keeps_every_stored_choice(
    sent, monkeypatch, provider, model
):
    from smartmemory_app import setup_tui

    async def nothing_found(name):
        return []

    monkeypatch.setattr(setup_tui, "lite_installed", lambda: True)
    monkeypatch.setattr(setup_tui, "_discover_models", nothing_found)
    write_stored(llm_provider=provider, llm_model=model)

    async def drive():
        app = setup_tui.SetupApp()
        async with app.run_test() as pilot:
            for _ in range(8):
                if type(app.screen).__name__ == "SummaryScreen":
                    break
                await pilot.press("enter")
                await pilot.pause()
            return type(app.screen).__name__, app._result

    screen, result = asyncio.run(drive())
    assert screen == "SummaryScreen"
    assert (
        result.llm_provider,
        result.llm_model,
        result.embedding_provider,
        result.spacy_model,
        result.coreference,
        result.data_dir,
    ) == (provider, model, "ollama", "en_core_web_trf", True, "~/elsewhere")


def test_full_screen_result_keeps_the_data_folder_as_stored(sent, monkeypatch):
    write_stored()
    result = setup.SetupResult(data_dir="~/elsewhere", llm_provider="none")
    setup._apply_setup_result(result)
    assert file_table()["local"]["data_dir"] == "~/elsewhere"


def test_hosted_setup_again_keeps_the_picked_workspace(sent, monkeypatch):
    write_config(
        '[smartmemory]\nmode = "remote"\n[remote]\napi_url = "http://127.0.0.1:1"\n'
        'api_key_set = true\nteam_id = "ws_picked"\n'
    )
    monkeypatch.setattr(config, "get_api_key", lambda: "k" * 20)
    _login(monkeypatch)
    assert file_table()["remote"]["team_id"] == "ws_picked"


@pytest.fixture
def inherited(sent, monkeypatch):
    """An undecided SMARTMEMORY_LLM_PROVIDER from the shell, the check switched on."""
    from smartmemory_app import env_pin, env_sources

    # The test's own settings are decided, so only the one under test is asked about.
    for name in [n for n in os.environ if n.startswith("SMARTMEMORY_")]:
        if name not in ("SMARTMEMORY_ENV_CHECK", "SMARTMEMORY_LLM_PROVIDER"):
            env_pin.set_decision(name, "use")
    monkeypatch.delenv("SMARTMEMORY_ENV_CHECK", raising=False)
    monkeypatch.setenv("SMARTMEMORY_LLM_PROVIDER", "openai")
    monkeypatch.setattr(env_sources, "_pre_pin_names", None)
    monkeypatch.setattr(env_pin, "_applied", False)


@pytest.mark.parametrize("how", ["yes", "ci", "no_terminal"])
def test_a_run_that_cannot_ask_leaves_inherited_settings_out(
    inherited, monkeypatch, how
):
    from smartmemory_app import env_pin

    write_config(
        config.config_path().read_text(encoding="utf-8")
        + '[smartmemory]\nmode = "local"\n[local]\nllm_provider = "none"\n'
    )
    monkeypatch.setattr(env_pin, "_stdin_is_tty", lambda: how != "no_terminal")
    if how == "ci":
        monkeypatch.setenv("CI", "1")
    args = ("--yes",) if how == "yes" else ()
    result = ok(run("setup", "--mode", "local", *args))
    assert "Choice" not in result.output
    assert result.output.count("Not using settings inherited") == 1
    assert "SMARTMEMORY_LLM_PROVIDER" not in os.environ
    assert file_table()["local"]["llm_provider"] == "none"


@pytest.mark.parametrize(
    "args, missing",
    [
        (("--mode", "local"), "LLM provider"),
        (("--mode", "remote"), "API key"),
        ((), "--mode"),
    ],
)
def test_a_run_that_cannot_ask_stops_at_once_and_names_what_is_missing(
    sent, args, missing
):
    result = run("setup", *args, typed="n\nnone\nlocal\nsm\n\n")
    assert result.exit_code != 0, result.output
    assert missing in result.output
    assert not config.config_path().exists()


@pytest.mark.parametrize(
    "value, file, line",
    [
        ("0", "true", "off because SMARTMEMORY_CRASH_REPORTS"),
        ("1", "false", "off. Turn them on with"),
        ("1", "true", "are on. Turn them off with"),
    ],
)
def test_one_true_status_line_when_the_environment_decides(
    sent, monkeypatch, value, file, line
):
    write_config(f'[smartmemory]\nmode = "local"\ncrash_reports = {file}\n')
    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", value)
    result = ok(run("setup", "--mode", "local", "--yes"))
    assert result.output.count("crash reports are") == 1
    assert line in result.output


def test_full_screen_path_prints_the_status_line(sent, monkeypatch):
    from smartmemory_app import setup_tui

    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", "0")
    monkeypatch.setattr("smartmemory_app.console.interactive_terminal", lambda: True)
    monkeypatch.setattr(setup, "_can_run_tui", lambda: True)
    monkeypatch.setattr(
        setup_tui, "run_setup_tui", lambda: setup.SetupResult(mode="remote")
    )
    monkeypatch.setattr(setup, "_setup_remote", lambda *a: None)
    result = ok(run("setup"))
    assert result.output.count("off because SMARTMEMORY_CRASH_REPORTS") == 1
