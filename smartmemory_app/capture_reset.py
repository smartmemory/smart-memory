"""Clear the captures that wait beside the store, so a cleared store is not filled again from its own queues."""

from __future__ import annotations

import contextlib
import json
import logging
import os
from pathlib import Path

from filelock import FileLock, Timeout

from smartmemory_app.capture_slices import write_offset

log = logging.getLogger(__name__)

# Folders of the data dir that hold text waiting to be saved, or state that says it already was
# (BUG-LITE-WORKSPACE-TAG-SAVE-REFUSED-1, review L1). Left behind by a clear, a queued capture was saved again.
_CAPTURE_DIRS = ("hook-queue", "hook-spill", "captures", "folders", "sessions")
# What stays: locks and process markers (no text), and each transcript's captured-up-to offset, without which the
# next capture of that transcript starts again at byte 0 and brings the cleared text back.
_CAPTURE_KEEP = ("worker.lock", "ledger.lock", "worker.pid", "remote-drain")


class CaptureBusy(RuntimeError):
    """A capture worker holds the queue, so what it is saving cannot be cleared with it."""


def _capture_files(data_path: Path) -> list[Path]:
    """Every waiting capture under ``data_path``: queued, running, dead-lettered, held and spilled ones."""
    offsets = data_path / "captures" / "offsets"
    return sorted(
        path
        for name in _CAPTURE_DIRS
        for path in (data_path / name).rglob("*")
        if (path.is_file() or path.is_symlink())
        and path.name not in _CAPTURE_KEEP
        and offsets not in path.parents
    )


@contextlib.contextmanager
def captures_idle(data_path: Path):
    """Hold the capture locks, so no worker saves a claimed capture into the store being cleared."""
    with contextlib.ExitStack() as stack:
        for name in (
            "hook-queue/worker.lock",
            "captures/worker.lock",
            "captures/ledger.lock",
        ):
            lock = data_path / name
            if not lock.parent.is_dir():
                continue
            try:
                stack.enter_context(FileLock(lock, timeout=0))
            except Timeout as exc:
                raise CaptureBusy(f"a capture is being saved ({name} is held)") from exc
        yield


def _skip_waiting_transcripts(root: Path) -> None:
    """Mark every transcript that was waiting as captured to its present end: only what it gains later is saved."""
    waiting = {}
    for path in sorted((root / "events").glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            waiting[record["capture_id"]] = record
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("Clear could not read capture event %s: %s", path.name, exc)
    pending = [r for r in waiting.values() if r.get("status") != "done"]
    for name in ("held-all", "quarantine-large"):
        for path in (root / name).glob("*.json"):
            try:
                pending.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError) as exc:
                log.warning("Clear could not read held capture %s: %s", path.name, exc)
    for transcript in {
        r.get("transcript_path") for r in pending if isinstance(r, dict)
    } - {None}:
        try:
            size = os.stat(transcript).st_size
        except OSError:
            continue  # the transcript is gone, nothing can be captured from it
        write_offset(root, transcript, size)


def remove_captures(data_path: Path) -> int:
    """Delete every waiting capture. Raises when one is left, since its text would be saved again."""
    files = _capture_files(data_path)
    _skip_waiting_transcripts(data_path / "captures")
    failed = []
    for path in files:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Clear retained queued capture %s: %s", path.name, exc)
            failed.append(path.name)
    if failed:
        raise RuntimeError(
            f"Clear incomplete: {len(failed)} queued capture file(s) could not be removed and may be saved again: "
            f"{', '.join(failed[:5])}. Run smartmemory stop, then clear again."
        )
    if files:
        log.info("Clear removed %d queued capture file(s)", len(files))
    return len(files)
