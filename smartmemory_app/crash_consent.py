"""Asking whether anonymous crash reports stay on, and keeping the answer.

The answer lives in one place: ``crash_reports`` in the config file (config.py).
Every writer here changes that one setting and nothing else.
"""

from __future__ import annotations

import os
from pathlib import Path

import click

from smartmemory_app import config, config_store, console, crash_reporter
from smartmemory_app.env_pin import write_config_table
from smartmemory_app.env_sources import ConfigUnreadableError, read_config_table_strict

ENV_SWITCH = "SMARTMEMORY_CRASH_REPORTS"

# Facts: report_schema.py (what a report may hold) and the README.
NOTICE = (
    "Anonymous crash reports go to SmartMemory when something breaks.\n"
    "Sent: versions, operating system, command and option names, error class names,\n"
    "code file and line, level and source line of recent log lines, setup check\n"
    "results and a random install ID. A slow hook or a failed tour step sends a\n"
    "short note too.\n"
    "Not sent: your memories, searches, file contents, folder names, host names,\n"
    "keys, or the text of error and log messages (except a few fixed sentences of ours).\n"
    "This switch does not cover usage events (see the README)."
)
QUESTION = "Keep anonymous crash reports on?"
ON_LINE = (
    "Anonymous crash reports are on. Turn them off with: sm config crash_reports false"
)
OFF_LINE = (
    "Anonymous crash reports are off. Turn them on with: sm config crash_reports true"
)
UNREADABLE_LINE = "Anonymous crash reports are off: the config file cannot be read."
ENV_OFF_LINE = (
    f"Anonymous crash reports are off because {ENV_SWITCH} is set in this shell. "
    "It wins over the config file."
)
HELD_LINE = (
    "Anonymous crash reports wait for your answer and none are sent until then. "
    "Answer with: sm config crash_reports true (or false)"
)
SWITCHED_OFF_LINE = (
    "Anonymous crash reports stay off: they were turned off while this question "
    "was open. Turn them on with: sm config crash_reports true"
)
# What saving an answer can raise: a busy or broken config file, or the disk.
NOT_SAVED = (click.ClickException, OSError)


def first_setup() -> bool:
    """True until a setup has written a mode into the config file."""
    path = config.config_path()
    return not path.exists() or config.load_config(apply_env=False).mode is None


def stored_answer() -> bool:
    """The file layer only: the environment switch is never written back."""
    return config.load_config(apply_env=False).crash_reports


def _readable() -> bool:
    try:
        read_config_table_strict(config.config_path())
    except ConfigUnreadableError:
        return False
    return True


def should_ask() -> bool:
    """False when the environment decides, or the file could not keep an answer."""
    return ENV_SWITCH not in os.environ and _readable()


def save_answer(on: bool) -> None:
    """Write ``crash_reports`` and leave every other setting of the config as it is."""
    with config_store.config_lock(config.config_path()) as path:
        raw = read_config_table_strict(path)
        raw.pop("crash_reports", None)  # a line above the sections would still count
        if not isinstance(raw.get("smartmemory"), dict):
            raw["smartmemory"] = {}
        raw["smartmemory"]["crash_reports"] = on
        write_config_table(path, raw)
    config_store.clear_answer_pending()


def remove_config_keeping_no(path: Path) -> None:
    """Uninstall. A stored no is never away from the disk: the file is replaced in one step."""
    with config_store.config_lock(path):
        if not path.exists():
            return
        if _readable() and config_store.answer_stored():
            config_store.clear_answer_pending()  # it must not outlive the answer
        if stored_answer():
            path.unlink()
            click.echo(f"Removed config file: {path}")
            return
        write_config_table(path, {"smartmemory": {"crash_reports": False}})
    click.echo(f"Removed your settings from: {path}")
    click.echo("Kept one setting there: crash reports stay off")


def start_asking() -> None:
    """A first setup is about to ask: no program sends a report until there is an answer."""
    if not (first_setup() and _readable()):
        return
    # Under the writers' lock: nobody stores an answer between the look and the mark.
    with config_store.config_lock(config.config_path()):
        if not config_store.answer_stored():
            config_store.mark_answer_pending()


def status_line() -> str:
    """One true line about what happens to reports now."""
    if not _readable():
        return UNREADABLE_LINE
    if not config.load_config().crash_reports:
        # Off in the file, or off only because of the environment.
        return ENV_OFF_LINE if stored_answer() else OFF_LINE
    return HELD_LINE if config_store.answer_pending() else ON_LINE


def report_environment() -> None:
    """A path that did not ask still says so when the environment decides."""
    if ENV_SWITCH in os.environ:
        click.echo(status_line())


def record(on: bool, *, shown: bool | None = None) -> bool:
    """Keep the answer, then let the reporter act on it. Returns what was stored.

    ``shown`` is the answer a question offered. An on that was offered does not
    undo an off stored while the question was open.
    """
    with config_store.config_lock(config.config_path()):
        if on and shown and not stored_answer():
            on = False
        save_answer(on)
    _act_on(on)
    return on


def _keep_answer(*, yes: bool) -> bool | None:
    """A run that cannot ask. A stored answer is not written again.

    None stored: the default is stored. Returns None while the question is open
    and this run may not answer it.
    """
    with config_store.config_lock(config.config_path()):
        if not yes and config_store.answer_pending():
            return None
        on = stored_answer()
        if not config_store.answer_stored():
            save_answer(on)
    _act_on(on)
    return on


def _act_on(on: bool) -> None:
    crash_reporter.release_sending()
    if not on:
        crash_reporter.flush_outbox()  # off clears what waits, now


def hold_until_answered() -> None:
    """First setup: queue reports, send none, until the answer is stored."""
    if first_setup():
        crash_reporter.hold_sending()


def ask(*, yes: bool) -> None:
    """The text form of the question. A run that cannot ask prints one line."""
    if not _readable() or ENV_SWITCH in os.environ:
        click.echo(status_line())
        crash_reporter.release_sending()
        return
    if not console.can_ask(yes=yes):
        # Somebody was asked and gave no answer: only --yes or a person may answer.
        on = _keep_answer(yes=yes)
        click.echo(HELD_LINE if on is None else ON_LINE if on else OFF_LINE)
        return
    click.echo(NOTICE)
    start_asking()
    shown = stored_answer()
    answer = click.confirm(QUESTION, default=shown)
    if record(answer, shown=shown) != answer:
        click.echo(SWITCHED_OFF_LINE)
    click.echo("")


def config_command(value: str | None) -> None:
    """``sm config crash_reports [true|false]``."""
    if value is not None:
        if value not in ("true", "false"):
            raise click.ClickException(
                f"Invalid value '{value}' for crash_reports. Allowed: true, false"
            )
        record(value == "true")
    on = stored_answer()
    click.echo(f"crash_reports = {'true' if on else 'false'}")
    if on and config_store.answer_pending():
        click.echo(HELD_LINE)
    if on and not config.load_config().crash_reports:
        click.echo(f"Reports stay off here because {ENV_SWITCH} is set in this shell.")
