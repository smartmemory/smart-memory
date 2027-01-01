"""Asking whether anonymous crash reports stay on, and keeping the answer.

The answer lives in one place: ``crash_reports`` in the config file (config.py).
Every writer here changes that one setting and nothing else.
"""

from __future__ import annotations

import os

import click

from smartmemory_app import config, crash_reporter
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
    """Write ``crash_reports`` and leave every other line of the config as it is."""
    path = config.config_path().resolve()
    raw = read_config_table_strict(path)
    raw.pop("crash_reports", None)  # a line above the sections would still count
    if not isinstance(raw.get("smartmemory"), dict):
        raw["smartmemory"] = {}
    raw["smartmemory"]["crash_reports"] = on
    write_config_table(path, raw)


def record(on: bool) -> None:
    """Keep the answer, then let the reporter act on it."""
    save_answer(on)
    crash_reporter.release_sending()
    if not on:
        crash_reporter.flush_outbox()  # off clears what waits, now


def hold_until_answered() -> None:
    """First setup: queue reports, send none, until the answer is stored."""
    if first_setup():
        crash_reporter.hold_sending()


def ask(*, yes: bool) -> None:
    """The text form of the question. A run that cannot ask prints one line."""
    from smartmemory_app.console import interactive_terminal

    if not _readable():
        click.echo(UNREADABLE_LINE)
        return
    if ENV_SWITCH in os.environ:
        if config.load_config().crash_reports:
            click.echo(ON_LINE)
        crash_reporter.release_sending()
        return
    if yes or os.environ.get("CI") or not interactive_terminal():
        on = stored_answer()
        record(on)
        click.echo(ON_LINE if on else OFF_LINE)
        return
    click.echo(NOTICE)
    record(click.confirm(QUESTION, default=stored_answer()))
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
    if on and not config.load_config().crash_reports:
        click.echo(f"Reports stay off here because {ENV_SWITCH} is set in this shell.")
