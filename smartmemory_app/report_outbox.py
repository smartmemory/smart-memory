"""Durable reports at the fixed hook-marker rendezvous.

A queued file carries FORMAT, the version of the content rule it was built under. A file
from an older version can hold log and exception text, so it is dropped, never sent."""

import atexit
import json
import logging
import math
import os
import re
import time
import uuid
from pathlib import Path

import psutil
from filelock import FileLock

log = logging.getLogger(__name__)
# 2: built by report_schema, or shown to the user before a manual send.
FORMAT = 2
MAX_REPORTS = 50
MAX_AGE = 14 * 86400
MAX_CORRUPT = 10
# Per install per UTC day, counted inside the overall 20/day cap.
MANUAL_DAILY_CAP = 5
DAILY_CAP = 20
KEPT_WHEN_OFF = frozenset({".queue.lock", ".reservations", ".delivered"})
# Every file this module writes starts with a hex fingerprint (see enqueue).
_OWN_NAME = re.compile(r"\.?[0-9a-f]{32,64}\.")
# At least twice the report transport's 5-second timeout, with contention headroom.
CLAIM_LEASE_SECONDS = 60
# Lock wait when an interrupted or exiting sender puts its claim back in the queue.
RELEASE_LOCK_SECONDS = 0.5
# Claims this process holds, claim -> queued path. Interpreter exit kills the daemon
# sender thread (crash_reporter.flush_in_background) mid-send without running its
# finally, so _release_held puts them back at exit (OPS-REPORT-OUTBOX-SENDING-LEAK-1).
_held: dict[Path, Path] = {}


class ManualCapReached(Exception):
    """The install already sent MANUAL_DAILY_CAP manual support reports today."""


def directory(data_dir: Path | None = None) -> Path:
    """Beside the install id, so one install id has exactly one outbox and cap.

    The install id lives in the configured data dir (``SMARTMEMORY_DATA_DIR``),
    so the dedupe/cap state must too. Under ``$HOME`` it was per HOME: processes
    with different HOMEs and one data dir shared an id but not the cap.
    """
    if data_dir is None:
        from smartmemory_app import bug_report

        data_dir = bug_report.debug_log_path().parent
    return Path(data_dir) / "report-outbox"


def legacy_directory() -> Path:
    """Where outboxes lived before the move: under the shell-marker HOME dir."""
    from smartmemory_app.hook_failures import marker_directory

    return marker_directory() / "report-outbox"


def roots() -> list[Path]:
    """The current outbox, plus an existing legacy one so its reports still drain."""
    current, legacy = directory(), legacy_directory()
    return [current, legacy] if legacy != current and legacy.is_dir() else [current]


def queued_count() -> int:
    """Read-only, including in-flight and expired entries until a sender prunes."""
    return sum(
        len(list(root.glob("*.json"))) + len(list(root.glob("*.sending")))
        for root in roots()
    )


def _atomic(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".tmp")
    try:
        with temporary.open("w", encoding="utf-8") as file:
            json.dump(value, file)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _quarantine(path: Path) -> None:
    """Called under the queue lock. Keep a bounded, inspectable failure record."""
    path.rename(path.with_name(path.name + "." + uuid.uuid4().hex + ".corrupt"))
    log.warning("Quarantined malformed report state/envelope: %s", path.name)
    files = sorted(path.parent.glob("*.corrupt"), key=lambda p: p.stat().st_mtime)
    for old in files[:-MAX_CORRUPT]:
        old.unlink(missing_ok=True)


def _stamp(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _timestamps(value) -> bool:
    return isinstance(value, dict) and all(
        isinstance(k, str) and _stamp(v) for k, v in value.items()
    )


def _state(root: Path, name: str) -> dict:
    path = root / name
    default = {"day": "", "count": 0, "recent": {}} if name == ".reservations" else {}
    if not path.exists():
        return default
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if name == ".reservations":
            valid = (
                isinstance(state, dict)
                and isinstance(state.get("day"), str)
                and type(state.get("count")) is int
                and state["count"] >= 0
                and type(state.get("manual", 0)) is int
                and state.get("manual", 0) >= 0
                and _timestamps(state.get("recent"))
            )
        else:
            valid = _timestamps(state)
        if not valid:
            raise ValueError("invalid report state schema")
        return state
    except (ValueError, TypeError):
        _quarantine(path)
        return default


def _is_old(path: Path) -> bool:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return False  # Malformed: quarantined, which never sends either.
    return (
        isinstance(value, dict)
        and isinstance(value.get("payload"), dict)
        and value.get("format") != FORMAT
    )


def _envelope(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or not isinstance(value.get("payload"), dict):
            raise ValueError("invalid envelope")
        props = value["payload"].get("properties")
        if (
            not isinstance(props, dict)
            or not isinstance(props.get("report_id"), str)
            or not props["report_id"]
        ):
            raise ValueError("invalid report identity")
        value.setdefault("created", path.stat().st_mtime)
        if not _stamp(value["created"]):
            raise ValueError("invalid report timestamp")
        if value.get("format") != FORMAT:  # Queued by an older version still running.
            path.unlink(missing_ok=True)
            return None
        return value
    except (ValueError, TypeError):
        _quarantine(path)
        return None


def _remember(root: Path, fingerprint: str, created: float) -> None:
    """Reconstruct dedupe from the report before its last signature is removed."""
    now = time.time()
    state = _state(root, ".reservations")
    state["recent"] = {k: v for k, v in state["recent"].items() if now - v < 86400}
    state["recent"][fingerprint] = max(created, state["recent"].get(fingerprint, 0))
    _atomic(root / ".reservations", state)


def _claim_parts(path: Path) -> tuple[str, str, str, float]:
    identity, lease = path.stem.rsplit(".", 1)
    if "-" in lease:
        claimed_at = int(lease.split("-", 1)[0]) / 1_000_000
    else:
        # Claims written before leases used only PID + process creation time.
        identity, claimed_at = path.stem, path.stat().st_mtime
    fingerprint, pid, started = identity.rsplit(".", 2)
    return fingerprint, pid, started, claimed_at


def _claim_alive(path: Path) -> bool:
    # PID + creation time avoid PID reuse. A bounded lease recovers lost results.
    _, pid, started, claimed_at = _claim_parts(path)
    if time.time() - claimed_at >= CLAIM_LEASE_SECONDS:
        return False
    try:
        process = psutil.Process(int(pid))
        return (
            abs(process.create_time() - int(started) / 1_000_000) < 0.01
            and process.status() != psutil.STATUS_ZOMBIE
        )
    except (ValueError, psutil.NoSuchProcess):
        return False
    except psutil.AccessDenied:
        return True  # A live but uninspectable sender retains its claim.


def _pending(root: Path) -> list[Path]:
    """Recover dead/expired senders and remove acknowledged files under the queue lock."""
    receipts = _state(root, ".delivered")
    files = sorted(
        [*root.glob("*.json"), *root.glob("*.sending")], key=lambda p: p.stat().st_mtime
    )
    old = [path for path in files if _is_old(path)]
    for path in old:
        path.unlink(missing_ok=True)
    if old:
        log.warning("Dropped %d unsent report(s) queued by an older version", len(old))
    pending = []
    for path in files:
        if path in old:
            continue
        envelope = _envelope(path)
        if envelope is None:
            continue
        try:
            fingerprint = (
                _claim_parts(path)[0] if path.suffix == ".sending" else path.stem
            )
        except ValueError:
            _quarantine(path)
            continue
        if envelope["payload"]["properties"]["report_id"] in receipts:
            _remember(root, fingerprint, envelope["created"])
            path.unlink(missing_ok=True)
            continue
        if path.suffix == ".sending":
            try:
                if _claim_alive(path):
                    continue
            except ValueError:
                _quarantine(path)
                continue
            destination = root / (fingerprint + ".json")
            path.rename(destination)
            path = destination
        if time.time() - path.stat().st_mtime > MAX_AGE:
            path.unlink(missing_ok=True)
        else:
            pending.append(path)
    return pending


def _clear(root: Path) -> None:
    """Called under the queue lock. Only hashes, counts and times stay (KEPT_WHEN_OFF)."""
    linked = (
        Path(os.path.realpath(root)) != Path(os.path.realpath(root.parent)) / root.name
    )
    for path in list(root.iterdir()):
        if path.name in KEPT_WHEN_OFF or path.is_dir():
            continue
        if linked and not _OWN_NAME.match(path.name):
            continue  # The folder is a link: a file we did not name may be somebody's.
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Unsent report not deleted (%s)", type(exc).__name__)


def discard(root: Path) -> None:
    """Reports are off: delete every report file, whatever its name. Send nothing."""
    if not root.exists():
        return
    with FileLock(str(root / ".queue.lock"), timeout=0.1):
        _clear(root)


def enqueue(
    payload: dict,
    fingerprint: str,
    dedupe_seconds: int,
    *,
    data_dir: Path | None = None,
    manual: bool = False,
) -> tuple[dict, bool]:
    """Persist first, then reserve. A pending/in-flight identity is reused.

    ``manual`` reports (``report --send``) also count against MANUAL_DAILY_CAP and
    raise ManualCapReached past it. Crash reports are not blocked by it.
    """
    root = directory(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    with FileLock(str(root / ".queue.lock"), timeout=0.1):
        files = _pending(root)
        for path in [*files, *root.glob(fingerprint + ".*.sending")]:
            if path.stem == fingerprint or path.suffix == ".sending":
                envelope = _envelope(path)
                if envelope is not None:
                    return envelope["payload"], True
        now = time.time()
        state = _state(root, ".reservations")
        recent = {k: v for k, v in state["recent"].items() if now - v < 86400}
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        count = state["count"] if state["day"] == day else 0
        manual_count = state.get("manual", 0) if state["day"] == day else 0
        if manual and manual_count >= MANUAL_DAILY_CAP:
            raise ManualCapReached(MANUAL_DAILY_CAP)
        if (
            fingerprint in recent and now - recent[fingerprint] < dedupe_seconds
        ) or count >= DAILY_CAP:
            return payload, False
        claims = len(list(root.glob("*.sending")))
        if claims >= MAX_REPORTS:
            raise OSError("report outbox busy")  # Retain the marker for retry.
        for old in files[: max(0, len(files) + claims - MAX_REPORTS + 1)]:
            old.unlink(missing_ok=True)
        _atomic(
            root / (fingerprint + ".json"),
            {"payload": payload, "created": now, "format": FORMAT},
        )
        recent[fingerprint] = now
        _atomic(
            root / ".reservations",
            {
                "day": day,
                "count": count + 1,
                "manual": manual_count + int(manual),
                "recent": recent,
            },
        )
        return payload, True


def _release(claim: Path, path: Path) -> None:
    """Put a claim this process still holds back in the queue for the next sender."""
    try:
        with FileLock(str(claim.parent / ".queue.lock"), timeout=RELEASE_LOCK_SECONDS):
            if claim.exists():
                claim.rename(path)
    except OSError as exc:
        # The claim keeps this pid: the next sender reclaims it once the pid is dead.
        log.warning("Queued report claim not released (%s)", type(exc).__name__)


@atexit.register
def _release_held() -> None:
    for claim, path in list(_held.items()):
        _held.pop(claim, None)
        _release(claim, path)


def flush(post, allowed, root: Path | None = None) -> set[str]:
    """One mutation lock, immutable claims, no network work under the lock."""
    root = root or directory()
    if not root.exists():
        return set()
    delivered = set()
    with FileLock(str(root / ".queue.lock"), timeout=0.1):
        if not allowed():
            _clear(root)
            return set()
        files = _pending(root)
    for path in files:
        claim = None
        try:
            with FileLock(str(root / ".queue.lock"), timeout=0.1):
                if not path.exists():
                    continue  # Another sender claimed or retention removed it.
                if not allowed():
                    _clear(root)
                    break
                envelope = _envelope(path)
                if envelope is None:
                    continue
                _remember(root, path.stem, envelope["created"])
                if envelope["payload"]["properties"]["report_id"] in _state(
                    root, ".delivered"
                ):
                    path.unlink(missing_ok=True)
                    continue
                started = int(psutil.Process().create_time() * 1_000_000)
                lease = f"{int(time.time() * 1_000_000)}-{uuid.uuid4().hex}"
                claim = root / f"{path.stem}.{os.getpid()}.{started}.{lease}.sending"
                path.rename(claim)
                _held[claim] = path
            try:
                success = post(envelope["payload"])
            except Exception as exc:
                log.warning("Queued report send failed (%s)", type(exc).__name__)
                success = False
            with FileLock(str(root / ".queue.lock"), timeout=0.1):
                if not claim.exists():
                    continue  # Opt-out or lease recovery removed this exact claim.
                if success:
                    report_id = envelope["payload"]["properties"]["report_id"]
                    receipts = _state(root, ".delivered")
                    receipts = {
                        k: v for k, v in receipts.items() if time.time() - v < MAX_AGE
                    }
                    receipts[report_id] = time.time()
                    _atomic(
                        root / ".delivered",
                        dict(
                            sorted(receipts.items(), key=lambda item: item[1])[
                                -MAX_REPORTS:
                            ]
                        ),
                    )
                    delivered.add(report_id)
                    claim.unlink(missing_ok=True)
                else:
                    claim.rename(path)
        except OSError as exc:
            log.warning("Queued report unavailable (%s)", type(exc).__name__)
        finally:
            # Any exit that skipped the result step (lock timeout, BaseException)
            # puts the report back instead of leaving a .sending behind.
            if claim is not None and _held.pop(claim, None) is not None:
                _release(claim, path)
    return delivered


def was_delivered(report_id: str) -> bool:
    """Receipt lookup with malformed bookkeeping recovery under the queue lock."""
    for root in roots():
        if not root.exists():
            continue
        with FileLock(str(root / ".queue.lock"), timeout=0.1):
            if report_id in _state(root, ".delivered"):
                return True
    return False
