"""Which files in a data folder are SmartMemory's own, and removing only those (``sm uninstall``)."""

# === 1. IMPORTS ===
import logging
import os
import shutil
from pathlib import Path

import click

# === 2. TYPES ===
log = logging.getLogger(__name__)

# Files SmartMemory writes at the top of its data folder. A name missing here is left on disk and reported, so the
# failure is a leftover file rather than someone else's file deleted.
OWN_FILES = (
    "memory.db*",
    "memory.fts.db*",
    "memory.usearch*",
    "mirror.sqlite3*",
    "entity_patterns.jsonl*",
    "seeds_applied.json",
    "okf_namespace.json",
    "installed_packs.json",
    "interactions.jsonl",
    "launch_events.jsonl*",
    "hook-recall.jsonl*",
    "hooks.log*",
    "hook-failures.tsv*",
    ".hook-failure-state.json*",
    "daemon.log*",
    "daemon-output.log*",
    "worker.log*",
    "cli-debug.log*",
    "transcript_ingest.log*",
    "transcript_ingest_ledger.jsonl",
    "daemon.pid",
    "daemon-autostart.stamp",
    ".daemon.stop-*",
    ".worker.pid",
    ".worker.starting",
    ".worker.stop-*",
    "worker.*.pid",
    ".worker.lock",
    ".write.lock",
    ".mirror.lock",
    "observe-drain.*",
    ".install-check-*.json*",
    ".install-id",
    "install_id",
    ".last-seen-version",
    ".local-hint.json",
    ".store-generation",
    ".update-check.json",
    "update_check.json",
    "update_check.lock",
    "installed-hooks.json",
    "interrupted.json",
    "setup-state.json",
    "sse_seq.json",
    "smartmemory-bin.path",
    "smartmemory-support-*.zip",
)
# Folders only SmartMemory would name this way: removed whole.
OWN_DIRS = ("hook-queue", "hook-queue-quarantine", "hook-spill", "persist-spool", "report-outbox",
            "spool-prefilter-quarantine", "public_knowledge")  # fmt: skip
# Folders with ordinary names: only SmartMemory's files inside them go.
SHARED_DIRS = {
    "sessions": ("*.json", "*.lock", "*.tmp"),
    "folders": ("*.json", "*.lock"),
}
# Present in ``captures/`` once SmartMemory has used it.
CAPTURE_MARKERS = ("events", "offsets", "ledger.lock")
STORE_FILES = ("memory.db", "captures", "hook-queue", "entity_patterns.jsonl")


# === 3. PUBLIC API ===
def data_dirs(default_dir: Path) -> list[Path]:
    """The data folders this install uses. Read BEFORE the config file is removed.

    ``SMARTMEMORY_DATA_DIR`` wins. Without it, the folder set in the config file, plus the default folder when the two
    differ and the default holds a store (the store itself ignores the config setting).
    """
    from smartmemory_app.config import load_config

    if raw := os.environ.get("SMARTMEMORY_DATA_DIR"):
        found = [Path(raw).expanduser()]
    else:
        configured = load_config(apply_env=False).data_dir
        chosen = Path(configured).expanduser()
        if configured == "~/.smartmemory":
            chosen = default_dir
        found = [chosen]
        if chosen.resolve() != default_dir.resolve() and holds_data(default_dir):
            found.append(default_dir)
    return [path for path in found if path.is_dir()]


def holds_data(data_dir: Path) -> bool:
    return any((data_dir / name).exists() for name in STORE_FILES)


def remove_own_files(data_dir: Path, *, default_dir: Path) -> None:
    """Delete SmartMemory's files in ``data_dir``; the folder itself goes only when nothing else is left in it."""
    for target in _own_paths(
        data_dir, is_default=data_dir.resolve() == default_dir.resolve()
    ):
        _delete(target)
    for name in (*SHARED_DIRS, "captures", "packs", "notes"):
        _remove_if_empty(data_dir / name)
    _remove_if_empty(data_dir)
    if not data_dir.exists():
        click.echo(f"Removed data directory: {data_dir}")
        return
    left = sorted(entry.name for entry in data_dir.iterdir())
    click.echo(f"Removed SmartMemory's files from {data_dir}.")
    click.echo(
        f"Left {len(left)} item(s) there that are not recognised as SmartMemory's: {', '.join(left[:10])}"
    )


# === 4. INTERNAL HELPERS ===
def _own_paths(data_dir: Path, *, is_default: bool) -> set[Path]:
    paths = {
        path
        for pattern in OWN_FILES
        for path in data_dir.glob(pattern)
        if not path.is_dir()
    }
    paths |= {data_dir / name for name in OWN_DIRS if (data_dir / name).is_dir()}
    for name, patterns in SHARED_DIRS.items():
        paths |= {
            path
            for pattern in patterns
            for path in (data_dir / name).glob(pattern)
            if path.is_file()
        }
    captures = data_dir / "captures"
    if any((captures / marker).exists() for marker in CAPTURE_MARKERS):
        paths.add(captures)
    if is_default:
        paths |= {data_dir / "packs"} if (data_dir / "packs").is_dir() else set()
        paths |= set((data_dir / "notes").glob("*.md"))
    return paths


def _delete(path: Path) -> None:
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    except OSError as exc:
        log.warning(
            "Uninstall could not delete %s, so its contents remain on disk: %s",
            path,
            exc,
        )


def _remove_if_empty(path: Path) -> None:
    if path.is_dir() and not path.is_symlink() and not any(path.iterdir()):
        path.rmdir()
