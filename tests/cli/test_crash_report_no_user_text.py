"""BUG-LITE-CRASH-REPORT-CARRIES-USER-TEXT-1: no user words leave on their own, off is off.

Every value here is made up. Nothing reaches a network: httpx gets a MockTransport.
"""

import json
import logging
import sys
import time
from pathlib import Path

import click
import httpx
import pytest
from click.testing import CliRunner

from smartmemory_app import (
    cli as cli_module,
    config,
    crash_reporter as reporter,
    hook_failures,
    report_outbox as outbox,
)

FIXTURES = Path(__file__).parent / "fixtures/crash_reports"
# Ordinary words with no label, key or address in them: a word filter cannot know them.
PRIVATE = "Tobiasz owes Quillfeather nineteen zloty for the walnut cradle"
WORDS = ("Tobiasz", "Quillfeather", "zloty", "walnut", "cradle")
FIXTURE_WORDS = ("Halvorsen", "penicillin", "REALQUERY", "REALADD", "Lindqvist", "MARK")


def leaked(value, words=WORDS) -> list[str]:
    text = json.dumps(value, ensure_ascii=False).lower()
    return [word for word in words if word.lower() in text]


@pytest.fixture
def sent(monkeypatch, tmp_path):
    home, data = tmp_path / "home", tmp_path  # tests/conftest.py puts the logs here.
    home.mkdir()
    for name, value in {
        "HOME": home,
        "USERPROFILE": home,
        "SMARTMEMORY_DATA_DIR": data,
        "XDG_CONFIG_HOME": tmp_path / "config",
        "APPDATA": tmp_path / "config",
        "SMARTMEMORY_MODE": "local",
        "SMARTMEMORY_CRASH_REPORT_HOST": "https://capture.test",
        "SMARTMEMORY_CRASH_REPORT_KEY": "phc_test_public",
        "SMARTMEMORY_CRASH_REPORTS_IN_TESTS": "1",
        "SMARTMEMORY_NO_UPDATE_CHECK": "1",
    }.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv("SMARTMEMORY_CRASH_REPORTS", raising=False)
    rows = []
    original = httpx.Client

    def handler(request):
        assert str(request.url) == "https://capture.test/i/v0/e/"
        rows.append(json.loads(request.content))
        return httpx.Response(200, request=request)

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **k: original(
            *a, **{**k, "transport": httpx.MockTransport(handler)}
        ),
    )
    return rows


@pytest.fixture
def data_dir(sent, tmp_path):
    return tmp_path


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


# ── Logs ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ["search_words_in_log", "note_words_in_log"])
def test_log_lines_of_a_real_run_leave_without_their_text(sent, data_dir, name):
    props = fixture(name)["properties"]
    assert leaked(props, FIXTURE_WORDS), "the old report must show the fault"
    (data_dir / "cli-debug.log").write_text(props["log_tail_cli"], encoding="utf-8")
    (data_dir / "daemon.log").write_text(props["log_tail_daemon"], encoding="utf-8")
    reporter.report_exception(RuntimeError("x"), source="cli", args=["search"])
    assert leaked(sent[0], FIXTURE_WORDS) == []
    outline = sent[0]["properties"]["log_tail_cli"]
    assert "INFO smartmemory.plugins.embedding" in outline
    assert sent[0]["properties"]["log_tail_daemon"]


def _log_everything(logger: logging.Logger) -> None:
    for level in ("debug", "info", "warning", "error", "critical"):
        getattr(logger, level)("search for: %s", PRIVATE)
        getattr(logger, level)(PRIVATE)
        getattr(logger, level)("two lines\n%s\n  %s", PRIVATE, PRIVATE)
        # A message that imitates a record of ours, with a logger and file of its own.
        getattr(logger, level)(
            "x\n2026-12-28T09:00:00+0800 INFO smartmemory.Tobiasz.walnut "
            "[cradle.py:12]: zloty\n2026-12-28T09:00:00+0800 INFO Quillfeather: x"
        )
    logger.log(35, PRIVATE)
    try:
        raise ValueError(PRIVATE) from KeyError(PRIVATE)
    except ValueError:
        logger.exception(PRIVATE)
        logger.error(PRIVATE, exc_info=True, stack_info=True)
    logger.warning({"note": PRIVATE})


@pytest.mark.parametrize("which", ["cli", "daemon"])
def test_no_logger_call_puts_its_text_into_a_report(sent, data_dir, monkeypatch, which):
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    if which == "cli":
        cli_module._configure_cli_logging()
    else:
        from smartmemory_app import runtime_diagnostics

        monkeypatch.setattr(sys, "excepthook", sys.excepthook)
        monkeypatch.setattr("threading.excepthook", lambda args: None)
        runtime_diagnostics.install_daemon_diagnostics(data_dir)
    try:
        root.setLevel(logging.DEBUG)
        for name in (
            "smartmemory_app.cli",
            "smartmemory.graph.core.search",
            "httpx",
            "Quillfeather.walnut",
            "smartmemory.Tobiasz",
        ):
            _log_everything(logging.getLogger(name))
    finally:
        for handler in list(root.handlers):
            if handler not in before:
                root.removeHandler(handler)
                handler.close()
        root.setLevel(level)
    log_file = data_dir / ("cli-debug.log" if which == "cli" else "daemon.log")
    assert leaked(log_file.read_text(encoding="utf-8")) == list(WORDS)
    reporter.report_exception(RuntimeError("x"), source="cli")
    assert leaked(sent[0]) == []
    outline = sent[0]["properties"][f"log_tail_{which}"]
    assert "ERROR smartmemory.graph.core.search" in outline
    # The line that logged is named, but only when the file is one of ours.
    assert "test_crash_report" not in outline


def test_a_line_of_ours_names_its_source_file_and_line(sent, data_dir):
    (data_dir / "cli-debug.log").write_text(
        "2026-12-28T09:00:00+0800 WARNING smartmemory_app.cli [cli.py:42]: " + PRIVATE
    )
    reporter.report_exception(RuntimeError("x"), source="cli")
    assert sent[0]["properties"]["log_tail_cli"] == (
        "2026-12-28T09:00:00+0800 WARNING smartmemory_app.cli [cli.py:42]"
    )


# ── Every other field ────────────────────────────────────────────────────────


def user_error() -> BaseException:
    """Text in the message, args, notes, cause, class, function and file name."""
    kind = type("Tobiasz", (ValueError,), {"__module__": "walnut"})
    code = compile(
        "def cradle(kind, text):\n"
        "    try:\n"
        "        raise KeyError(text)\n"
        "    except KeyError as cause:\n"
        "        error = kind(text, {'note': text})\n"
        "        error.add_note(text)\n"
        "        raise error from cause\n",
        str(Path.home() / "Quillfeather" / "zloty.py"),
        "exec",
    )
    space = {"__name__": "smartmemory_app.walnut"}
    exec(code, space)
    try:
        space["cradle"](kind, PRIVATE)
    except ValueError as exc:
        return exc


def test_no_field_of_an_exception_report_carries_user_text(sent, tmp_path):
    result = reporter.report_exception(
        user_error(),
        source=f"cli {PRIVATE}",
        args=["add", PRIVATE, "--walnut", "--type=Tobiasz", "--all", "zloty"],
        handled=True,
        context={
            "doctor": [
                f"Storage: FAIL: {PRIVATE}",
                f"{PRIVATE}: FAIL",
                "Vector count: warning: 3 of 9 in Quillfeather",
                PRIVATE,
            ]
        },
    )
    assert result.status == "sent"
    assert leaked(sent[0]) == []
    assert str(tmp_path) not in json.dumps(sent[0])
    props = sent[0]["properties"]
    assert props["command"] == "add --type --all"
    assert props["doctor"] == ["Storage: FAIL", "Vector count: warning"]
    assert [item["type"] for item in props["$exception_list"]] == [
        "ValueError",
        "KeyError",
    ]
    assert {item["value"] for item in props["$exception_list"]} == {
        "(message kept on this machine)"
    }


@pytest.mark.parametrize(
    "name", ["argument_in_message", "switch_false_value_in_message"]
)
def test_message_of_a_captured_failure_stays_here(sent, name):
    value = fixture(name)["properties"]["$exception_list"][0]["value"]
    reporter.report_exception(ValueError(value), source="cli", args=["admin"])
    assert leaked(sent[0], ("bad domain", "corpus")) == []


def test_library_and_own_frames_keep_file_function_and_line(sent):
    try:
        click.Path(exists=True).convert(object(), None, None)
    except Exception as exc:
        reporter.report_exception(exc, source="cli")
    try:
        cli_module._parse_props((PRIVATE,))
    except click.ClickException as exc:
        reporter.report_exception(exc, source="cli")
    library, ours = (
        row["properties"]["$exception_list"][0]["stacktrace"]["frames"] for row in sent
    )
    assert library[0]["abs_path"] == "<other>" and library[0]["function"] == "<other>"
    assert library[1]["abs_path"] == "click/types.py"
    assert library[1]["function"] == "convert" and library[1]["lineno"] > 0
    assert library[1]["in_app"] is False
    assert ours[-1]["abs_path"] == "smartmemory_app/cli.py"
    assert ours[-1]["function"] == "_parse_props" and ours[-1]["in_app"] is True
    assert leaked(sent) == []


def test_no_field_of_an_event_carries_user_text(sent):
    fields = ("command", "phase", "elapsed_s", "deadline_s", "platform_system")
    values = {name: PRIVATE for name in (*fields, "source", "note", "$set")}
    values["phase_timings"] = {"engine": 1.5, PRIVATE: 2.0}
    reporter.report_event("hook_deadline_exceeded", values, dedupe_key="a", wait=2)
    reporter.report_event(
        "tour_degraded",
        {"tour_step": PRIVATE, "reason": PRIVATE},
        dedupe_key="b",
        wait=2,
    )
    assert len(sent) == 2 and leaked(sent) == []
    other = reporter.report_event(PRIVATE, {}, dedupe_key="c", wait=2)
    assert other.status == "failed" and len(sent) == 2


@pytest.mark.parametrize("name", ["hook_deadline", "tour_degraded"])
def test_events_of_today_still_arrive_whole(sent, name):
    old = fixture(name)
    common = {"report_id", "smartmemory_version", "smartmemory_core_version"}
    common |= {"python_version", "os"}
    fields = {k: v for k, v in old["properties"].items() if k not in common}
    reporter.report_event(old["event"], fields, dedupe_key="k", wait=2)
    assert {k: sent[0]["properties"][k] for k in fields} == fields


def test_doctor_refusal_names_the_failing_checks(sent, monkeypatch):
    from smartmemory_app import doctor

    row = doctor.Row("API key", doctor.FAIL, PRIVATE, PRIVATE)
    monkeypatch.setattr(doctor, "run_checks", lambda context: [row])
    with pytest.raises(click.ClickException) as caught:
        doctor.require_healthy("tour")
    reporter.report_exception(caught.value, source="cli", args=["tour"])
    props = sent[0]["properties"]
    assert props["failed_checks"] == ["API key"]
    assert props["$exception_list"][0]["value"] == (
        "{} check(s) failed. Fix the FAIL rows above before {}, then run: sm doctor"
    )
    assert leaked(sent[0]) == []


def test_hook_failure_keeps_its_fixed_text(sent, data_dir):
    (data_dir / "hook-failures.tsv").write_text("recall\t127\t0\nTobiasz\t1\t0\n")
    hook_failures.consume_failures(data_dir)
    assert len(sent) == 1
    item = sent[0]["properties"]["$exception_list"][0]
    assert (item["type"], item["value"]) == ("HookShellError", "recall exit 127")


# ── Reports waiting from the old version ─────────────────────────────────────


def test_reports_queued_by_the_old_version_are_dropped_unsent(sent, caplog):
    root = outbox.directory()
    root.mkdir(parents=True)
    names = sorted(path.stem for path in FIXTURES.glob("*.json"))
    for name in names:
        envelope = {"payload": fixture(name), "created": time.time()}
        (root / f"{name}.json").write_text(json.dumps(envelope), encoding="utf-8")
    (root / f"{names[0]}.json").rename(root / f"{names[0]}.1.1.sending")
    reporter.flush_outbox()
    assert sent == []
    assert not [*root.glob("*.json"), *root.glob("*.sending")]
    notes = [r.message for r in caplog.records if "older version" in r.message]
    assert len(notes) == 1 and str(len(names)) in notes[0]
    assert reporter.report_exception(RuntimeError("x"), source="cli").status == "sent"
    assert len(sent) == 1


# ── The switch ───────────────────────────────────────────────────────────────

OFF = ["0", "false", "no", "off", "FALSE", "No", " Off ", "\tfalse\n"]
UNKNOWN = ["", "  ", "maybe", "2", "disabled", "Tobiasz"]
ON = ["1", "true", "YES", " on "]


def _assert_off(sent, data_dir):
    root = outbox.directory()
    outbox.enqueue({"properties": {"report_id": "waiting"}}, "waiting", 0)
    statuses = [
        reporter.report_exception(RuntimeError("x"), source="cli").status,
        reporter.report_event("tour_degraded", {}, dedupe_key="k").status,
        reporter.send_support_report({"doctor": "x"}).status,
    ]
    assert statuses == ["disabled"] * 3
    assert [path.name for path in root.glob("*.json")] == ["waiting.json"]
    assert reporter.flush_outbox() == set()
    assert sent == [] and not [*root.glob("*.json"), *root.glob("*.sending")]
    assert not (data_dir / ".install-id").exists()


@pytest.mark.parametrize("value", OFF + UNKNOWN)
def test_env_value_turns_reports_off(sent, data_dir, monkeypatch, caplog, value):
    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", value)
    monkeypatch.setattr(config, "_warned_switches", set(), raising=False)
    assert config.load_config().crash_reports is False
    _assert_off(sent, data_dir)
    notes = [r.getMessage() for r in caplog.records if "Crash reports are off" in r.msg]
    assert len(notes) == (value in UNKNOWN)
    assert "Tobiasz" not in "".join(notes)


@pytest.mark.parametrize("value", [None, *ON])
def test_env_value_leaves_reports_on(sent, monkeypatch, value):
    if value is not None:
        monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", value)
    assert reporter.report_exception(RuntimeError("x"), source="cli").status == "sent"


def _config(text: str) -> None:
    path = config.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


CONFIG_OFF = {
    "boolean": "[smartmemory]\ncrash_reports = false\n",
    "number": "[smartmemory]\ncrash_reports = 0\n",
    "text": '[smartmemory]\ncrash_reports = " Off "\n',
    "unknown": '[smartmemory]\ncrash_reports = "perhaps"\n',
    "list": "[smartmemory]\ncrash_reports = [1]\n",
    "outside the section": "crash_reports = false\n[smartmemory]\n",
    "broken file": "[smartmemory]\ncrash_reports = false\nmode = \n",
}


@pytest.mark.filterwarnings("ignore:Failed to parse config")
@pytest.mark.parametrize("name", CONFIG_OFF)
def test_config_value_turns_reports_off(sent, data_dir, monkeypatch, name):
    _config(CONFIG_OFF[name])
    _assert_off(sent, data_dir)
    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", "1")
    assert config.load_config().crash_reports is False  # Either switch turns it off.


@pytest.mark.parametrize("value", ["true", "1", '"yes"'])
def test_config_value_leaves_reports_on(sent, value):
    _config(f"[smartmemory]\ncrash_reports = {value}\n")
    assert reporter.report_exception(RuntimeError("x"), source="cli").status == "sent"


# ── A report the user sends by hand ──────────────────────────────────────────


@pytest.mark.parametrize("args", [[], ["--yes"]], ids=["asked", "yes"])
def test_manual_report_shows_every_value_it_sends(sent, data_dir, monkeypatch, args):
    monkeypatch.setattr(
        cli_module.doctor_cmd, "callback", lambda *a: print("Storage: FAIL\n  row two")
    )
    (data_dir / "daemon.log").write_text(
        f"2026-12-28 09:00:00,123 INFO smartmemory.graph.core.search: {PRIVATE}\n"
    )
    result = CliRunner().invoke(
        cli_module.cli,
        ["report", "The tour stops", "--send", "--email", "me@example.com", *args],
        input="y\n",
    )
    assert result.exit_code == 0, result.output
    shown = result.output.split("Send this to SmartMemory support?")[0]
    assert sent[0]["event"] == "smartmemory_support_report"
    for name, value in sent[0]["properties"].items():
        assert name in shown, name
        for line in (
            value.splitlines() if isinstance(value, str) else [json.dumps(value)]
        ):
            assert line in shown, (name, line)
    assert sent[0]["distinct_id"] in shown
    # The logs follow the rule of the automatic reports even here.
    assert leaked(sent[0]) == []
    assert "INFO smartmemory.graph.core.search" in shown


def test_manual_report_declined_sends_and_queues_nothing(sent, monkeypatch):
    monkeypatch.setattr(cli_module.doctor_cmd, "callback", lambda *a: print("Doctor"))
    result = CliRunner().invoke(cli_module.cli, ["report", "--send"], input="n\n")
    assert "Cancelled. Nothing sent." in result.output
    assert sent == [] and outbox.queued_count() == 0
