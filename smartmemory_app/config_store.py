"""Writing the config file: one lock, whole-file replacement, and the unanswered question.

Every writer of config.toml reads, changes and replaces it inside ``config_lock``, so
no writer carries an older value back over one another writer just stored.
"""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from pathlib import Path

import click
from filelock import FileLock, Timeout

from smartmemory_app.env_sources import (
    ConfigUnreadableError,
    read_config_table_strict,
)

log = logging.getLogger(__name__)
LOCK_SECONDS = 5
# Beside the config file while a first setup has asked about crash reports and got no answer.
PENDING_NAME = "crash-answer-pending"
_local = threading.local()


class ConfigBusyError(click.ClickException):
    """Another program holds the config file. Nothing was written."""

    def __init__(self, path: Path) -> None:
        super().__init__(
            f"Cannot update {path}: another SmartMemory program is writing it. "
            "Nothing was changed. Try again."
        )


@contextmanager
def config_lock(path: Path | None = None):
    """Hold the writers' lock. Yields the file to write (symlinks followed)."""
    if path is None:
        from smartmemory_app.config import config_path

        path = config_path()
    path = Path(path).resolve()
    held = getattr(_local, "held", None)
    if held is None:
        held = _local.held = set()
    if path in held:
        yield path
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = FileLock(f"{path}.lock")
    try:
        lock.acquire(timeout=LOCK_SECONDS)
    except Timeout:
        raise ConfigBusyError(path) from None
    held.add(path)
    try:
        yield path
    finally:
        held.discard(path)
        lock.release()


def change_config(**changes) -> None:
    """Read the file layer, set these settings and replace the file, under the lock.

    Never the environment layer: inherited values must not be written into the file.
    """
    from smartmemory_app.config import config_path, load_config, save_config

    with config_lock(config_path()):
        cfg = load_config(apply_env=False)
        for name, value in changes.items():
            setattr(cfg, name, value)
        save_config(cfg)


def write_config(cfg, path: Path) -> None:
    """The body of ``config.save_config``. A stored crash report answer is never changed."""
    from smartmemory_app.config import crash_reports_switch
    from smartmemory_app.env_pin import carry_over_tables, write_config_table

    with config_lock(path) as target:
        raw = read_config_table_strict(target)
        answers = [
            table["crash_reports"]
            for table in (raw, raw.get("smartmemory", {}))
            if "crash_reports" in table
        ]
        reports = cfg.crash_reports
        if answers:
            reports = all(
                crash_reports_switch(a, "crash_reports in the config file")
                for a in answers
            )
        data = _tables(cfg, reports)
        # Writing the default while the question is open would look like an answer.
        unanswered = not answers and reports and answer_pending()
        if cfg.mode is None and reports and cfg.hook_sync and not cfg.contact_email:
            if not answers:
                del data["smartmemory"]
        if unanswered:
            data.get("smartmemory", {}).pop("crash_reports", None)
        # CLI-ENV-DETECT-1: keep tables other writers own (per-project env decisions).
        carry_over_tables(target, data)
        write_config_table(target, data)


def _tables(cfg, reports: bool) -> dict:
    data: dict = {
        "smartmemory": {
            "crash_reports": reports,
            **({"contact_email": cfg.contact_email} if cfg.contact_email else {}),
        },
        "local": {
            "coreference": cfg.coreference,
            "llm_provider": cfg.llm_provider,
            "llm_model": cfg.llm_model,
            "llm_base_url": cfg.llm_base_url,
            "embedding_provider": cfg.embedding_provider,
            "spacy_model": cfg.spacy_model,
            "daemon_port": cfg.daemon_port,
            "data_dir": cfg.data_dir,
        },
        "remote": {
            "api_url": cfg.api_url,
            "api_key_set": cfg.api_key_set,
            "team_id": cfg.team_id,
        },
    }
    if not cfg.hook_sync:
        data["smartmemory"]["hook_sync"] = False
    if cfg.mode is not None:
        data["smartmemory"]["mode"] = cfg.mode
    return data


def _pending_path() -> Path:
    from smartmemory_app.config import config_path

    return config_path().parent / PENDING_NAME


def answer_stored() -> bool:
    """True when the config file holds a crash report answer. Raises if unreadable."""
    from smartmemory_app.config import config_path

    raw = read_config_table_strict(config_path())
    return "crash_reports" in raw or "crash_reports" in raw.get("smartmemory", {})


def answer_pending() -> bool:
    """True while the first crash report question has no answer. Unknown counts as yes.

    A stored answer wins over a mark that was left behind.
    """
    try:
        return _pending_path().exists() and not answer_stored()
    except (OSError, ConfigUnreadableError) as exc:
        log.warning(
            "Crash reports are held: cannot tell whether the question was answered (%s)",
            type(exc).__name__,
        )
        return True


def mark_answer_pending() -> None:
    path = _pending_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.touch()


def clear_answer_pending() -> None:
    """Remove the mark. Call it only when an answer is stored: that answer wins anyway."""
    try:
        _pending_path().unlink(missing_ok=True)
    except OSError as exc:
        log.warning(
            "The answer is stored, but the mark of the open question stays (%s)",
            type(exc).__name__,
        )
