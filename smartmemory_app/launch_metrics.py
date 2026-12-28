"""LAUNCH-METRICS-1 — CLI-side launch event emission.

Remote mode POSTs directly to the hosted /memory/launch/event route. Local
mode POSTs to the daemon, which appends to ``launch_events.jsonl`` in the data
dir (local data stays local). An absent daemon is logged at DEBUG, unexpected
failures at WARNING. Observability must never break a CLI command.

An event carries only the fields in EVENT_FIELDS, each a number or a fixed word, in
every mode. A repository or folder name is not among them
(BUG-LITE-CRASH-REPORT-CARRIES-USER-TEXT-1).
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from typing import Any, Callable, Mapping, Optional

log = logging.getLogger(__name__)


VALID_EVENT_TYPES = frozenset(
    {
        "install.start",
        "setup.complete",
        "mcp.install",
        "index.start",
        "index.complete",
        "recall.invoke",
        "recall.first",
        "recall.accepted",
        "decision.create",
    }
)


def _flag(value: Any) -> bool:
    return type(value) is bool


def _number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _word(*allowed: str) -> Callable[[Any], bool]:
    return lambda value: isinstance(value, str) and value in allowed


def _words(*allowed: str) -> Callable[[Any], bool]:
    word = _word(*allowed)
    return lambda value: isinstance(value, (list, tuple)) and all(map(word, value))


# Event -> field -> the values it may have. An event that is not here sends no field.
EVENT_FIELDS: dict[str, dict[str, Callable[[Any], bool]]] = {
    "setup.complete": {
        "mode": _word("local", "remote"),
        "warming": _flag,
        "resumed": _flag,
    },
    "mcp.install": {
        "client": _word("claude-code", "cursor", "codex"),
        "dry_run": _flag,
    },
    "index.start": {"languages": _words("python", "typescript", "all")},
    "index.complete": {
        "files": _number,
        "entities": _number,
        "edges": _number,
        "elapsed_s": _number,
    },
}


def event_fields(event_type: str, props: Any) -> dict[str, Any]:
    """The part of ``props`` this event may carry."""
    given = props if isinstance(props, Mapping) else {}
    rules = EVENT_FIELDS.get(event_type, {})
    kept = {k: v for k, v in given.items() if k in rules and rules[k](v)}
    if len(kept) < len(given):
        # Field names can come from any local caller, so only their number is logged.
        log.warning(
            "launch_metrics: %d field(s) left out, no rule allows them",
            len(given) - len(kept),
        )
    return kept


def _daemon_url() -> Optional[str]:
    try:
        from smartmemory_app.config import load_config

        return f"http://127.0.0.1:{load_config().daemon_port}"
    except Exception:
        return None


def emit(event_type: str, props: Optional[Mapping[str, Any]] = None) -> bool:
    """Best-effort emit. Returns True on apparent success, False otherwise.

    Honors ``SMARTMEMORY_DISABLE_LAUNCH_METRICS=1`` for opt-out.
    """
    if os.environ.get("SMARTMEMORY_DISABLE_LAUNCH_METRICS") == "1":
        return False
    from smartmemory_app.crash_reporter import under_test

    if under_test() and os.environ.get("SMARTMEMORY_LAUNCH_METRICS_IN_TESTS") != "1":
        log.debug("launch_metrics: no-op under pytest event=%s", event_type)
        return False
    if event_type not in VALID_EVENT_TYPES:
        log.warning("launch_metrics: rejected unknown event_type")
        return False

    try:
        import httpx  # type: ignore
    except Exception:
        return False

    payload = {"event_type": event_type, "props": event_fields(event_type, props)}
    started = time.monotonic()
    result: list[bool] = []
    target = ["daemon"]

    def send() -> None:
        try:
            from smartmemory_app.config import get_api_key, load_config

            cfg = load_config()
            if cfg.mode == "remote":
                target[0] = "hosted service"
                key = get_api_key()
                if not key:
                    log.warning(
                        "launch_metrics: no remote API key event=%s", event_type
                    )
                    return
                url = f"{cfg.api_url.rstrip('/')}/memory/launch/event"
                headers = {"Authorization": f"Bearer {key}"}
                if cfg.team_id:
                    headers["X-Workspace-Id"] = cfg.team_id
                # Remote setup and RemoteMemory honor proxy env vars too.
                with httpx.Client(trust_env=True) as client:
                    r = client.post(url, json=payload, headers=headers, timeout=2.0)
            else:
                base = _daemon_url()
                if not base:
                    return
                # Localhost must bypass proxies, including optional SOCKS extras.
                with httpx.Client(trust_env=False) as client:
                    r = client.post(
                        f"{base}/memory/launch/event", json=payload, timeout=2.0
                    )
            if 200 <= r.status_code < 300:
                result.append(True)
            else:
                log.warning(
                    "launch_metrics: %s rejected event=%s status=%s",
                    target[0],
                    event_type,
                    r.status_code,
                )
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            # Only telemetry is lost when the daemon is stopped, never user data.
            level = logging.DEBUG if target[0] == "daemon" else logging.WARNING
            log.log(
                level,
                "launch_metrics: %s unreachable event=%s err=%s",
                target[0],
                event_type,
                type(exc).__name__,
            )
        except Exception as exc:
            # Never include a remote URL or credentials reflected in an exception.
            log.warning(
                "launch_metrics: %s emit failed event=%s err=%s",
                target[0],
                event_type,
                type(exc).__name__,
            )
        finally:
            if not result:
                result.append(False)

    # HTTP timeouts are per phase. Bound config/keychain, DNS, proxy setup and
    # transport together so telemetry never holds up setup beyond two seconds.
    try:
        thread = threading.Thread(
            target=send, name="smartmemory-launch-event", daemon=True
        )
        thread.start()
        thread.join(max(0.0, 2.0 - (time.monotonic() - started)))
    except Exception as exc:
        log.warning(
            "launch_metrics: emit failed event=%s err=%s",
            event_type,
            type(exc).__name__,
        )
        return False
    if not result:
        # The daemon may still be timing out its connect phase at this deadline.
        # This is telemetry only, no user data is lost. Unexpected exceptions
        # and reachable HTTP errors retain their WARNING in send().
        log.log(
            logging.DEBUG if target[0] == "daemon" else logging.WARNING,
            "launch_metrics: %s emit exceeded two-second budget event=%s",
            target[0],
            event_type,
        )
    return bool(result and result[0])
