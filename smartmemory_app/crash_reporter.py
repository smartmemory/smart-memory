"""Bounded, anonymous PostHog crash and support reporting. Never raises."""

import hashlib
import json
import logging
import os
import sys
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx

from smartmemory_app.bug_report import debug_log_path, gather_environment
from smartmemory_app.config_store import answer_pending
from smartmemory_app.expected_exceptions import is_expected
from smartmemory_app import report_schema
from smartmemory_app.report_privacy import private_value

PUBLIC_PROJECT_KEY = "phc_eGs3l5JzZLqjSKOGVRrRChCJX90umc0mU5Ju2WxuBSs"  # PostHog project "SmartMemory" (277617)
DEFAULT_HOST = "https://us.i.posthog.com"
log = logging.getLogger(__name__)
_held = False  # a first setup queues reports until the crash report answer is stored


def hold_sending() -> None:
    global _held
    _held = True


def release_sending() -> None:
    global _held
    _held = False


@dataclass(frozen=True)
class ReportResult:
    status: str
    report_id: str | None = None


def bounded_report(call, *args, **kwargs) -> ReportResult:
    """Report functions enqueue synchronously, then bound their transport wait."""
    return call(*args, **kwargs)


def flush_outbox(data_dir: Path | None = None) -> set[str]:
    """Send what waits beside the install id, plus any legacy outbox under HOME.

    With reports off nothing is sent: what waits is deleted.
    """
    from smartmemory_app import report_outbox

    delivered: set[str] = set()
    try:
        roots = [report_outbox.directory(data_dir)]
        roots += [r for r in report_outbox.roots() if r not in roots]
        if not enabled():
            # A test run is not the user's choice, so it leaves a real outbox alone.
            for root in [] if under_test() else roots:
                report_outbox.discard(root)
            return delivered
        if _held or answer_pending():
            return delivered
        for root in roots:
            delivered |= report_outbox.flush(_post_unless_asked, enabled, root)
    except Exception as exc:
        log.warning("Report outbox unavailable (%s)", type(exc).__name__)
    return delivered


def _post_unless_asked(payload: dict) -> bool:
    """A setup in another terminal may have started to ask while this flush ran."""
    return False if answer_pending() else _post(payload)


def _disabled(data_dir: Path | None = None) -> ReportResult:
    """Off also clears what waits, now: the next start may be days away."""
    flush_outbox(data_dir)
    return ReportResult("disabled")


def flush_in_background(
    report_id: str | None = None,
    *,
    wait: float = 0.1,
    data_dir: Path | None = None,
) -> ReportResult:
    results = []

    def run():
        results.append(flush_outbox(data_dir))

    thread = threading.Thread(target=run, name="smartmemory-report-outbox", daemon=True)
    thread.start()
    thread.join(wait)
    if report_id and results and report_id in results[0]:
        return ReportResult("sent", report_id)
    return ReportResult("queued", report_id)


def under_test() -> bool:
    """True inside a pytest run unless a test opts in (decided at send time)."""
    if os.environ.get("SMARTMEMORY_CRASH_REPORTS_IN_TESTS") == "1":
        return False
    if "PYTEST_CURRENT_TEST" in os.environ:
        return True
    # A constant-key read, not ``"pytest" in sys.modules``: the 2.0 storage.ingest census
    # (test_save_return_compat) accepts sys.modules only by a constant subscript.
    try:
        sys.modules["pytest"]
    except KeyError:
        return False
    return True


def enabled() -> bool:
    """config.load_config reads the variable and the file with one parser."""
    if under_test():
        log.debug("Crash reporting is a no-op under pytest")
        return False
    try:
        from smartmemory_app.config import load_config

        return load_config().crash_reports is True
    except Exception:
        log.warning("Crash reporting disabled because config could not be read")
        return False


def _install_id(data_dir: Path) -> str:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / ".install-id"
    try:
        with path.open("x", encoding="utf-8") as file:
            file.write(str(uuid.uuid4()))
    except FileExistsError:
        pass
    # Validate persisted data so a modified file cannot become an identity field.
    return str(uuid.UUID(path.read_text(encoding="utf-8").strip()))


def _fingerprint(exc: BaseException, dedupe_key: str | None) -> str:
    """Names the outbox file. It stays local, so the real class and path are fine."""
    last, tb = (), exc.__traceback__
    while tb is not None:
        code = tb.tb_frame.f_code
        if str(tb.tb_frame.f_globals.get("__name__")).startswith("smartmemory"):
            last = (code.co_filename, code.co_name, tb.tb_lineno)
        tb = tb.tb_next
    identity = (type(exc).__name__, *last)
    return hashlib.sha256(json.dumps(dedupe_key or identity).encode()).hexdigest()


def _versions(source: str) -> dict:
    env = gather_environment()
    return {
        "$process_person_profile": False,
        "$geoip_disable": True,
        "report_id": uuid.uuid4().hex[:12],
        "smartmemory_version": report_schema.version(env.wrapper_version),
        "smartmemory_core_version": report_schema.version(env.core_version),
        "python_version": report_schema.version(env.python_version),
        "os": report_schema.os_name(),
        "source": source if source in report_schema.SOURCES else report_schema.OTHER,
    }


def _log_outlines(data_dir: Path, max_bytes: int) -> dict:
    outlines = {}
    for name, filename in (
        ("log_tail_cli", "cli-debug.log"),
        ("log_tail_daemon", "daemon.log"),
    ):
        try:
            outlines[name] = report_schema.read_log_outline(
                data_dir / filename, max_bytes
            )
        except OSError:
            log.warning("Crash report log outline unavailable: %s", filename)
            outlines[name] = ""
    return outlines


def _post(payload: dict) -> bool:
    """Transport runs outside the queue lock while its immutable claim is held."""
    if under_test():
        log.debug("Crash/support report send skipped under pytest")
        return False
    try:
        host = os.environ.get("SMARTMEMORY_CRASH_REPORT_HOST", DEFAULT_HOST).rstrip("/")
        with httpx.Client(timeout=5, trust_env=True) as client:
            response = client.post(host + "/i/v0/e/", json=payload)
            response.raise_for_status()
        return True
    except Exception as exc:
        log.warning("Crash/support report could not be sent (%s)", type(exc).__name__)
        return False


def _public_key() -> str:
    key = os.environ.get("SMARTMEMORY_CRASH_REPORT_KEY", PUBLIC_PROJECT_KEY)
    if not key.startswith("phc_"):
        raise ValueError("Crash reporting requires a public project key")
    return key


def _capture(
    event: str,
    properties: dict,
    data_dir: Path,
    fingerprint: str,
    dedupe_seconds: int,
    wait: float = 0.4,
) -> ReportResult:
    """The only way out for an automatic report: report_schema decides every field."""
    payload = {
        "api_key": _public_key(),
        "event": event,
        "properties": report_schema.outgoing(event, properties),
        "distinct_id": _install_id(data_dir),
    }
    return _queue(payload, data_dir, fingerprint, dedupe_seconds, wait)


def _queue(
    payload: dict,
    data_dir: Path,
    fingerprint: str,
    dedupe_seconds: int = 600,
    wait: float = 0.4,
    manual: bool = False,
) -> ReportResult:
    from smartmemory_app import report_outbox

    try:
        # Same data_dir as the install id: one id, one outbox, one cap.
        payload, accepted = report_outbox.enqueue(
            payload, fingerprint, dedupe_seconds, data_dir=data_dir, manual=manual
        )
    except report_outbox.ManualCapReached:
        return ReportResult("capped")
    if not accepted:
        return ReportResult("suppressed")
    return flush_in_background(
        payload["properties"]["report_id"], wait=wait, data_dir=data_dir
    )


def report_exception(
    exc: BaseException,
    *,
    source: str,
    args: list[str] | None = None,
    data_dir: Path | None = None,
    handled: bool = False,
    context: dict | None = None,
    dedupe_key: str | None = None,
    dedupe_seconds: int = 600,
) -> ReportResult:
    try:
        if is_expected(exc):
            return ReportResult("expected")  # Not a crash: nothing is captured.
        if not enabled():
            return _disabled(data_dir)
        data_dir = data_dir or debug_log_path().parent
        exceptions = report_schema.exception_list(exc, handled)
        properties = {
            **_versions(source),
            "command": report_schema.command_name(
                sys.argv[1:] if args is None else args
            ),
            **_log_outlines(data_dir, 30_000),
            "$exception_list": exceptions,
        }
        if failed := report_schema.failed_checks(exc):
            properties["failed_checks"] = failed
        if context:
            properties["diagnostic_step"] = next(
                (
                    frame["function"]
                    for frame in reversed(exceptions[0]["stacktrace"]["frames"])
                    if frame["in_app"]
                ),
                properties["source"],
            )
            properties["doctor"] = report_schema.check_states(context.get("doctor", []))
        return _capture(
            "$exception",
            properties,
            data_dir,
            _fingerprint(exc, dedupe_key),
            dedupe_seconds,
        )
    except Exception as error:
        log.warning("Crash report unavailable (%s)", type(error).__name__)
        return ReportResult("failed")


def report_event(
    event: str,
    properties: dict,
    *,
    dedupe_key: str,
    dedupe_seconds: int = 86400,
    wait: float = 0.4,
) -> ReportResult:
    """Send one anonymous, non-exception event (e.g. a hook deadline overrun).

    Unlike ``report_exception`` this carries no log outline and no traceback: only
    versions, OS and the properties ``report_schema.EVENTS`` lists for this event,
    each from fixed values or numbers. ``dedupe_key`` limits it to one event per
    install per ``dedupe_seconds``. The event is queued in
    the outbox first, then flushed for at most ``wait`` seconds; anything left
    is delivered by the next CLI or daemon start.
    """
    try:
        if not enabled():
            return _disabled()
        data_dir = debug_log_path().parent
        fingerprint = hashlib.sha256(
            json.dumps(["event", event, dedupe_key]).encode()
        ).hexdigest()
        return _capture(
            event,
            {**properties, **_versions("event")},
            data_dir,
            fingerprint,
            dedupe_seconds,
            wait,
        )
    except Exception as error:
        log.warning("Event report unavailable (%s)", type(error).__name__)
        return ReportResult("failed")


def report_in_background(
    exc: BaseException,
    *,
    source: str,
    data_dir: Path | None = None,
    handled: bool = False,
) -> None:
    # Enqueue before returning, so a short-lived daemon cannot lose the report.
    report_exception(exc, source=source, data_dir=data_dir, handled=handled)


def crash_notice(exc: BaseException, args: list[str]) -> str:
    result = bounded_report(report_exception, exc, source="cli", args=args)
    if result.status == "sent":
        return f"Crash report sent (ID {result.report_id}). Disable: SMARTMEMORY_CRASH_REPORTS=0"
    if result.status == "failed":
        return "Crash report could not be sent, run smartmemory report --zip"
    if result.status == "queued":
        return "Crash report queued for the next CLI or daemon start. Run smartmemory report --zip for a local copy."
    return ""


def support_report(texts: dict[str, str], contact_email: str | None = None) -> dict:
    """The complete body of a manual send. The CLI shows it, then sends this object.

    Doctor output, settings and the user's message may be in it because the user reads
    them first. Logs follow the automatic rule: nobody checks hundreds of lines.
    """
    data_dir = debug_log_path().parent
    properties = {
        **_versions("manual"),
        "source": "manual",
        **_log_outlines(data_dir, 8_000),
        **private_value(
            {
                "doctor": texts["doctor.txt"],
                "environment": texts["environment.txt"],
                "config": texts["config.txt"],
                "message": texts.get("message.txt", ""),
            }
        ),
    }
    if contact_email:
        # Typed on purpose, so attached after the redactor, which would strip it.
        properties["contact_email"] = contact_email
        properties["$set"] = {"email": contact_email}
        # False would make PostHog drop $set.
        properties["$process_person_profile"] = True
    return {
        "api_key": _public_key(),
        "event": "smartmemory_support_report",
        "properties": properties,
        "distinct_id": _install_id(data_dir),
    }


def render_support_report(report: dict) -> str:
    """Every name and value of ``support_report``, for the user to read."""
    rows = {"event": report["event"], "install id": report["distinct_id"]}
    rows |= report["properties"]
    lines = []
    for name, value in rows.items():
        text = value if isinstance(value, str) else json.dumps(value)
        if "\n" in text:
            lines += [f"{name}:", *("  " + line for line in text.splitlines())]
        else:
            lines.append(f"{name}: {text}")
    return "\n".join(lines)


def send_support_report(report: dict) -> ReportResult:
    """Send what the user was shown. Off means off for a manual send too."""
    try:
        if not enabled():
            return _disabled()
        return _queue(
            report, debug_log_path().parent, uuid.uuid4().hex, wait=0.4, manual=True
        )
    except Exception as error:
        log.warning("Support report unavailable (%s)", type(error).__name__)
        return ReportResult("failed")
