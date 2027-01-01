"""BUG-LITE-SETUP-TURNS-CRASH-REPORTS-BACK-ON-1: setup asks about crash reports and keeps the answer.

Real config files in a throwaway HOME. The reporter's transport (``_post``) is replaced by a
recorder, its host points at a closed loopback port and the conftest socket guard refuses every
non-loopback connect, so nothing can leave the computer.
"""

from __future__ import annotations

import asyncio
import tomllib

import click
import pytest
from click.testing import CliRunner

from smartmemory_app import config, crash_reporter, port_probe, setup
from smartmemory_app.cli import cli
from tests.unit.test_setup_resumable import world  # noqa: F401  (fixture)

LOCAL_ANSWERS = "n\nnone\nlocal\nsm\n\n"  # coreference, LLM, embedding, spaCy, data dir
QUESTION = "crash reports on?"
HOW_OFF = "sm config crash_reports false"


@pytest.fixture
def sent(world, monkeypatch):  # noqa: F811
    posts: list[dict] = []
    monkeypatch.delenv("SMARTMEMORY_CRASH_REPORTS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORT_HOST", "http://127.0.0.1:1")
    monkeypatch.setattr(
        crash_reporter, "_post", lambda payload: posts.append(payload) or True
    )
    return posts


@pytest.fixture
def terminal(monkeypatch):
    monkeypatch.setattr("smartmemory_app.console.interactive_terminal", lambda: True)


def run(*args, typed: str | None = None):
    return CliRunner().invoke(cli, list(args), input=typed)


def ok(result):
    assert result.exit_code == 0, result.output
    return result


def stored() -> bool:
    return config.load_config(apply_env=False).crash_reports


def file_table() -> dict:
    return tomllib.loads(config.config_path().read_text(encoding="utf-8"))


def write_config(text: str) -> None:
    config.config_path().parent.mkdir(parents=True, exist_ok=True)
    config.config_path().write_text(text, encoding="utf-8")


def local_setup(answer: str):
    return ok(run("setup", "--mode", "local", typed=answer + LOCAL_ANSWERS))


def crash() -> None:
    try:
        raise RuntimeError("synthetic")
    except RuntimeError as exc:
        crash_reporter.report_exception(exc, source="cli", args=["setup"])


def test_the_recorder_is_the_only_way_out(sent):
    crash()
    assert len(sent) == 1, "the stubbed transport must see what would have been sent"


@pytest.mark.parametrize(
    "answer, expected", [("y\n", True), ("n\n", False), ("\n", True)]
)
def test_first_setup_stores_the_answer(sent, terminal, answer, expected):
    result = local_setup(answer)
    assert result.output.count(QUESTION) == 1
    assert stored() is expected
    assert file_table()["smartmemory"].get("crash_reports", True) is expected


def test_answer_is_stored_before_the_first_setup_step(sent, terminal, monkeypatch):
    seen = []
    monkeypatch.setattr(setup, "_ensure_spacy", lambda *a: seen.append(stored()))
    local_setup("n\n")
    assert seen == [False]
    assert sent == []


def test_nothing_is_sent_before_the_answer(sent, terminal, monkeypatch):
    """A report waiting from before a first setup, and one made while the question is open."""
    real_post = crash_reporter._post
    monkeypatch.setattr(crash_reporter, "_post", lambda payload: False)
    crash()
    monkeypatch.setattr(crash_reporter, "_post", real_post)
    open_question = []

    def answer_no(text, **kwargs):
        if QUESTION.rstrip("?") not in text:
            return False
        crash()
        open_question.append(len(sent))
        return False

    monkeypatch.setattr(click, "confirm", answer_no)
    ok(run("setup", "--mode", "local", typed="none\nlocal\nsm\n\n"))
    assert open_question == [0]
    assert sent == []


def test_crash_during_the_question_sends_nothing(sent, terminal, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("terminal went away")

    monkeypatch.setattr(click, "confirm", broken)
    assert run("setup", "--mode", "local").exit_code != 0
    assert sent == []


@pytest.mark.parametrize("answer, expected", [("\n", False), ("y\n", True)])
def test_second_setup_after_no(sent, terminal, answer, expected):
    local_setup("n\n")
    local_setup(answer)
    assert stored() is expected


def test_second_setup_changes_no_other_stored_setting(sent, terminal):
    write_config(
        '[smartmemory]\nmode = "local"\ncrash_reports = false\nhook_sync = false\n'
        'contact_email = "person@example.com"\n'
        '[local]\nllm_provider = "none"\nllm_base_url = "http://127.0.0.1:1/v1"\ndaemon_port = 19555\n'
        '[remote]\napi_url = "https://example.invalid"\napi_key_set = true\nteam_id = "team_kept"\n'
        "[lifecycle]\nenabled = false\n"
    )
    before = file_table()
    local_setup("\n")
    after = file_table()
    assert after["smartmemory"] == before["smartmemory"]
    assert after["remote"] == before["remote"]
    assert after["lifecycle"] == before["lifecycle"]
    for name in ("llm_base_url", "daemon_port"):
        assert after["local"][name] == before["local"][name]


def test_hosted_login_keeps_the_answer(sent, monkeypatch):
    import httpx

    write_config("[smartmemory]\ncrash_reports = false\nhook_sync = false\n")
    reply = httpx.Response(
        200,
        json={"default_team_id": "t", "email": "x@example.com"},
        request=httpx.Request("GET", "http://x"),
    )
    monkeypatch.setattr(httpx, "get", lambda *a, **k: reply)
    monkeypatch.setattr(config, "set_api_key", lambda key: None)
    setup._remote_login("k" * 20, "http://127.0.0.1:1")
    assert stored() is False
    assert file_table()["smartmemory"]["hook_sync"] is False


def test_resumed_setup_keeps_no(sent, terminal, monkeypatch):
    def fail(*args):
        raise RuntimeError("no network")

    monkeypatch.setattr(setup, "_ensure_spacy", fail)
    assert run("setup", "--mode", "local", typed="n\n" + LOCAL_ANSWERS).exit_code != 0
    monkeypatch.setattr(setup, "_ensure_spacy", lambda *a: None)
    result = ok(run("setup", "--mode", "local"))
    assert "Resuming" in result.output
    assert stored() is False
    assert sent == []


def test_yes_keeps_the_stored_no_and_the_stored_choices(sent, terminal):
    write_config(
        '[smartmemory]\nmode = "local"\ncrash_reports = false\n'
        '[local]\nllm_provider = "none"\nspacy_model = "en_core_web_md"\n'
    )
    result = ok(run("setup", "--mode", "local", "--yes"))
    assert QUESTION not in result.output
    assert "sm config crash_reports true" in result.output
    assert stored() is False
    assert file_table()["local"]["llm_provider"] == "none"
    assert file_table()["local"]["spacy_model"] == "en_core_web_md"


@pytest.mark.parametrize("how", ["yes", "no_terminal", "ci"])
def test_a_run_that_cannot_ask_says_how_to_turn_it_off(sent, monkeypatch, how):
    if how != "yes":  # without --yes, only stored local choices can be kept
        write_config('[smartmemory]\nmode = "local"\n[local]\nllm_provider = "none"\n')
    if how != "no_terminal":
        monkeypatch.setattr(
            "smartmemory_app.console.interactive_terminal", lambda: True
        )
    if how == "ci":
        monkeypatch.setenv("CI", "1")
    if how == "yes":
        result = ok(run("setup", "--mode", "local", "--yes"))
    else:
        result = local_setup("")
    assert QUESTION not in result.output
    assert result.output.count(HOW_OFF) == 1
    assert stored() is True


@pytest.mark.parametrize("value", ["0", "1"])
def test_environment_switch_is_not_asked_and_not_stored(
    sent, terminal, monkeypatch, value
):
    write_config('[smartmemory]\nmode = "local"\ncrash_reports = true\n')
    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", value)
    result = local_setup("")
    assert QUESTION not in result.output
    assert stored() is True


def test_config_command_turns_off_and_on(sent):
    assert (
        ok(run("config", "crash_reports", "false"))
        .output.strip()
        .endswith("crash_reports = false")
    )
    assert stored() is False
    assert (
        ok(run("config", "crash_reports"))
        .output.strip()
        .endswith("crash_reports = false")
    )
    assert (
        ok(run("config", "crash_reports", "true"))
        .output.strip()
        .endswith("crash_reports = true")
    )
    assert stored() is True


def test_config_command_beats_a_line_written_above_the_sections(sent):
    write_config('crash_reports = false\n[smartmemory]\nmode = "local"\n')
    ok(run("config", "crash_reports", "true"))
    assert stored() is True


def test_config_command_changes_only_that_setting(sent):
    write_config('[local]\nllm_base_url = "http://127.0.0.1:1/v1"\n')
    ok(run("config", "crash_reports", "false"))
    assert file_table() == {
        "local": {"llm_base_url": "http://127.0.0.1:1/v1"},
        "smartmemory": {"crash_reports": False},
    }


def test_config_command_says_when_the_environment_keeps_it_off(sent, monkeypatch):
    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", "0")
    assert (
        "SMARTMEMORY_CRASH_REPORTS" in ok(run("config", "crash_reports", "true")).output
    )


@pytest.mark.parametrize(
    "args",
    [
        ("no_such_key", "false"),
        ("no_such_key",),
        ("api_url", "x"),
        ("crash_reports", "maybe"),
    ],
)
def test_config_command_refuses(sent, args):
    result = run("config", *args)
    assert result.exit_code != 0, result.output
    assert not config.config_path().exists()


def test_uninstall_keeps_a_no(sent):
    write_config('[smartmemory]\nmode = "local"\ncrash_reports = false\n')
    setup._remove_config_file()
    assert stored() is False
    assert file_table() == {"smartmemory": {"crash_reports": False}}


def test_uninstall_removes_the_file_when_reports_are_on(sent):
    write_config('[smartmemory]\nmode = "local"\n')
    setup._remove_config_file()
    assert not config.config_path().exists()


def test_port_move_does_not_store_the_environment_switch(sent, monkeypatch):
    write_config('[smartmemory]\nmode = "local"\ncrash_reports = true\n')
    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", "0")
    monkeypatch.delenv("SMARTMEMORY_DAEMON_PORT")
    monkeypatch.setattr(
        port_probe, "probe_port", lambda p: port_probe.PortState(p, port_probe.FOREIGN)
    )
    monkeypatch.setattr(port_probe, "pick_free_port", lambda **k: 19556)
    port_probe.ensure_daemon_port_free(lambda line: None)
    assert file_table()["local"]["daemon_port"] == 19556
    assert stored() is True


def test_workspace_switch_does_not_store_the_environment_switch(sent, monkeypatch):
    from smartmemory_app import cli_workspace

    write_config('[smartmemory]\nmode = "remote"\ncrash_reports = true\n')
    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", "0")
    monkeypatch.setattr(cli_workspace, "_save_session_selection", lambda *a: None)
    cli_workspace._switch_remote(config.load_config(), "ws_new")
    assert file_table()["remote"]["team_id"] == "ws_new"
    assert stored() is True


def _tui(keys: list[str]) -> str:
    """Drive the full-screen setup and return the name of the screen it ends on."""
    from smartmemory_app.setup_tui import SetupApp

    async def drive() -> str:
        app = SetupApp()
        async with app.run_test() as pilot:
            for key in keys:
                await pilot.press(key)
                await pilot.pause()
            return type(app.screen).__name__

    return asyncio.run(drive())


def test_full_screen_setup_asks_first_and_enter_keeps_reports_on(sent):
    assert _tui([]) == "CrashReportsScreen"
    assert not config.config_path().exists()
    assert _tui(["enter"]) == "WelcomeScreen"
    assert file_table() == {"smartmemory": {"crash_reports": True}}


def test_full_screen_setup_stores_no_and_enter_keeps_it(sent):
    assert _tui(["down", "enter"]) == "WelcomeScreen"
    assert stored() is False
    _tui(["enter"])
    assert stored() is False


def test_full_screen_setup_does_not_ask_when_the_environment_decides(sent, monkeypatch):
    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", "0")
    assert _tui([]) == "WelcomeScreen"


# ── Fix round 1: two programs, an interruption, and the other answers of setup ──
