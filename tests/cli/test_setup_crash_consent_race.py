"""A crash report answer that another terminal stores while setup runs is not undone."""

# ruff: noqa: F811  (the imported fixtures are used by name)
from __future__ import annotations

from contextlib import contextmanager

from smartmemory_app import config_store, console, crash_consent
from tests.cli.test_setup_crash_reports import (  # noqa: F401  (fixtures)
    sent,
    stored,
    write_config,
)
from tests.unit.test_setup_resumable import world  # noqa: F401  (fixture)


def test_an_unattended_setup_keeps_an_off_stored_while_it_runs(sent, monkeypatch):
    real_lock = config_store.config_lock
    for yes in (True, False):
        write_config("[smartmemory]\ncrash_reports = true\n")
        other = [False]  # what the other terminal still has to store

        @contextmanager
        def lock_after_the_other_writer(path=None):
            # The other terminal gets in just before setup takes the writers' lock.
            if other:
                answer = other.pop()
                crash_consent.save_answer(answer)
            with real_lock(path) as target:
                yield target

        with monkeypatch.context() as patched:
            patched.setattr(config_store, "config_lock", lock_after_the_other_writer)
            patched.setattr(console, "can_ask", lambda **_: False)
            crash_consent.ask(yes=yes)
        assert other == []
        assert stored() is False, f"yes={yes}"
