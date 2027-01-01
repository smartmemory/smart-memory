"""SmartMemory CLI — daemon management + memory operations.

Local memory commands try the daemon HTTP API first, then direct storage.
Remote memory commands use the configured hosted service without a local daemon.
"""

import json
import logging
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import click

from smartmemory_app import cli_decide
from smartmemory_app.add_options import AddCommand, SearchCommand
from smartmemory_app.console import configure_console_encoding, read_utf8_stdin
from smartmemory_app.daemon import (
    RESTART_TIMEOUT,
    START_TIMEOUT,
    STOP_TIMEOUT,
    bounded_lifecycle,
)
from smartmemory_app.daemon_diagnosis import WARMING_NOTE
from smartmemory_app.remote_cli import require_local
from smartmemory_app.diagnostics import redact_credentials
from smartmemory_app import scope_header as _scope_header
from smartmemory_app.runtime_diagnostics import ConsoleFormatter, RedactingFormatter

log = logging.getLogger(__name__)


def _configure_cli_logging() -> None:
    """Install the CLI's root logging policy (DIST-CLI-QUIET-1).

    Default WARNING so user-facing commands stay clean of pipeline INFO chatter,
    while degradation warnings remain visible (no-silent-degradation rule).
    Installing a root handler up front also neutralizes import-time
    ``logging.basicConfig()`` calls in third-party deps (e.g. fastcoref), which
    are no-ops once the root logger already has a handler.

    Override with ``SMARTMEMORY_LOG_LEVEL=DEBUG|INFO|WARNING|ERROR``.
    """
    level_name = os.environ.get("SMARTMEMORY_LOG_LEVEL", "WARNING").upper()
    level = getattr(logging, level_name, None)
    if not isinstance(level, int):
        level = logging.WARNING
    # The root logger must admit DEBUG records for the background file handler.
    # Console handlers retain the user-selected level, so this does not make the
    # command itself noisier. Libraries that read their own logger level to decide
    # on output do see DEBUG: sentence-transformers then draws tqdm bars by default,
    # which core suppresses with an explicit show_progress_bar=False at every
    # encode/predict (F3-HOOK-VISIBILITY-TQDM-STDOUT-1).
    logging.basicConfig(level=logging.DEBUG, format="%(levelname)s: %(message)s")
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    for handler in root_logger.handlers:
        if not getattr(handler, "_smartmemory_debug_file", False):
            handler.setLevel(level)
            handler.setFormatter(ConsoleFormatter("%(levelname)s: %(message)s"))

    _install_cli_debug_handler(root_logger)

    if log.isEnabledFor(logging.DEBUG):
        import importlib.metadata
        import platform

        try:
            wrapper_version = importlib.metadata.version("smartmemory")
        except importlib.metadata.PackageNotFoundError:
            wrapper_version = "not-installed"
        try:
            core_version = check_installation().core_version or "not-installed"
        except Exception:
            core_version = "unavailable"
        try:
            daemon_url = _daemon_url()
        except Exception:
            daemon_url = "unavailable"
        log.debug(
            "startup diagnostics: smartmemory=%s smartmemory-core=%s python=%s platform=%s daemon_url=%s",
            wrapper_version,
            core_version,
            platform.python_version(),
            platform.platform(),
            daemon_url,
        )


def _install_cli_debug_handler(root_logger: logging.Logger) -> None:
    """Install one rotating DEBUG handler at the configured local data path."""
    from smartmemory_app.bug_report import debug_log_path
    from smartmemory_app.runtime_diagnostics import SharedRotatingFileHandler

    try:
        path = debug_log_path()
    except Exception:
        return
    for handler in list(root_logger.handlers):
        if not getattr(handler, "_smartmemory_debug_file", False):
            continue
        if Path(handler.baseFilename) == path:
            handler.setLevel(logging.DEBUG)
            return
        root_logger.removeHandler(handler)
        handler.close()

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = SharedRotatingFileHandler(
            path,
            maxBytes=5_000_000,
            backupCount=2,
            encoding="utf-8",
        )
    except Exception:
        # Diagnostics must never prevent the command being diagnosed from running.
        return

    file_handler._smartmemory_debug_file = True  # type: ignore[attr-defined]
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        RedactingFormatter(
            "%(asctime)s %(levelname)s %(name)s [%(filename)s:%(lineno)d]: %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )
    )
    root_logger.addHandler(file_handler)


from smartmemory_app.install_check import (  # noqa: E402
    MIN_CORE_VERSION,
    PYSOCKS_ERROR,
    SOCKS_PROXY_ERROR,
    check_installation,
)


def _parse_props(explicit: tuple[str, ...] = ()) -> dict[str, str]:
    """Parse --prop key=value pairs (PropertyCommand already rewrote --key value)."""
    props = {}
    for prop in explicit:
        key, separator, value = prop.partition("=")
        if not separator or not key or not value:
            raise click.ClickException("--prop requires a non-empty key=value pair.")
        if key in props:
            raise click.ClickException(f"Invalid or duplicate property: {key}.")
        props[key] = value
    return props


_TIME_HELP = (
    "ISO-8601 with Z or an offset (2026-10-27T01:25:30Z or 2026-10-26T21:25-04:00), "
    "or a relative duration (7d, 24h, 30m). A time without an offset is read as UTC."
)


def _search_window(resolve, since: str | None, until: str | None) -> dict:
    """Resolve --since/--until; a bad value is a usage error (exit 2) naming its option."""
    for flag, value in (("--since", since), ("--until", until)):
        try:
            resolve(**{flag[2:]: value}, relative=True)
        except ValueError as exc:
            raise click.UsageError(
                f"Invalid value for {flag}: {value!r}. Use {_TIME_HELP}"
            ) from exc
    try:
        return resolve(since, until, relative=True)
    except ValueError as exc:
        raise click.UsageError(f"--since must not be after --until: {exc}") from exc


def _daemon_url() -> str:
    from smartmemory_app.config import load_config

    return f"http://127.0.0.1:{load_config().daemon_port}"


_DAEMON_NOT_RUNNING_MSG = (
    "SmartMemory daemon is not running. Run `sm start` (first time: `sm setup`)."
)
_DAEMON_LOG_HINT = "~/.smartmemory/daemon.log"
_DEBUG_PREVIEW_LIMIT = 4000
_SENSITIVE_DEBUG_KEYS = frozenset(
    {
        "auth",
        "authorization",
        "cookie",
        "password",
        "proxy-authorization",
        "secret",
        "set-cookie",
    }
)


def _is_sensitive_debug_key(key: object) -> bool:
    """Return whether a request field name is credential-shaped."""
    normalized = str(key).strip().lower().replace("_", "-")
    return (
        normalized in _SENSITIVE_DEBUG_KEYS
        or normalized.endswith("-api-key")
        or normalized.endswith("-secret")
        or normalized.endswith("-token")
    )


def _redact_debug_value(value):
    """Copy a request/response value with credential-shaped fields redacted."""
    from collections.abc import Mapping

    if isinstance(value, Mapping):
        return {
            key: (
                "<redacted>"
                if _is_sensitive_debug_key(key)
                else _redact_debug_value(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, tuple):
        return tuple(_redact_debug_value(item) for item in value)
    if isinstance(value, list):
        return [_redact_debug_value(item) for item in value]
    return value


def _debug_preview(value, *, limit: int = _DEBUG_PREVIEW_LIMIT) -> str:
    """Render a redacted, bounded diagnostic preview."""
    safe_value = _redact_debug_value(value)
    try:
        rendered = json.dumps(safe_value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        rendered = repr(safe_value)
    if len(rendered) <= limit:
        return rendered
    return f"{rendered[:limit]}... <truncated {len(rendered) - limit} chars>"


def _response_debug_preview(response) -> str:
    """Return a bounded response-body preview, redacting JSON credentials."""
    try:
        body = response.json()
    except Exception:
        body = response.text
    return _debug_preview(body)


def _daemon_request(method: str, path: str, timeout: int = 120, **kwargs):
    """Try daemon HTTP API. Returns parsed JSON.

    Retries once on connection drop — handles the case where the daemon
    auto-restarts after a pip upgrade (version guard middleware exits the
    process, launchd restarts it within ~5s).

    Uses trust_env=False so proxy env vars (ALL_PROXY/HTTP(S)_PROXY, SOCKS)
    never interfere with local 127.0.0.1 daemon calls (L4).

    Raises click.ClickException with a user-friendly message on transport
    errors or HTTP 5xx responses — no raw tracebacks (L1).
    """
    import httpx
    import time

    _scope_header.print_scope_header(path=path, kwargs=kwargs)
    url = f"{_daemon_url()}{path}"
    debug_enabled = log.isEnabledFor(logging.DEBUG)
    if debug_enabled:
        log.debug(
            "daemon request: method=%s url=%s kwargs=%s",
            method.upper(),
            url,
            _debug_preview(kwargs),
        )
    for attempt in range(2):
        started_at = time.perf_counter()
        try:
            with httpx.Client(trust_env=False) as client:
                r = client.request(method, url, timeout=timeout, **kwargs)
            latency_ms = (time.perf_counter() - started_at) * 1000
            if debug_enabled:
                log.debug(
                    "daemon response: status=%s latency_ms=%.1f body=%s",
                    r.status_code,
                    latency_ms,
                    _response_debug_preview(r),
                )
            r.raise_for_status()
            return r.json() if r.status_code != 204 else {}
        except (
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.RemoteProtocolError,
        ) as exc:
            latency_ms = (time.perf_counter() - started_at) * 1000
            if isinstance(exc, httpx.RemoteProtocolError) and method.upper() not in (
                "GET",
                "HEAD",
                "OPTIONS",
            ):
                raise click.ClickException(
                    "Daemon connection dropped after sending the write. It may have succeeded. "
                    "Check the store before adding it again."
                ) from exc
            if attempt == 0:
                log.debug(
                    "daemon connection dropped after %.1fms (%s); retrying request",
                    latency_ms,
                    type(exc).__name__,
                )
                time.sleep(2)  # wait for launchd to restart daemon (~1.2s startup)
                continue
            # Daemon unreachable: return None so callers fall back to direct local
            # storage (add/search/get all branch on None). Commands with no local
            # fallback surface _DAEMON_NOT_RUNNING_MSG themselves.
            log.debug(
                "daemon unreachable after retry; returning fallback signal: method=%s url=%s",
                method.upper(),
                url,
            )
            click.echo(
                f"({_DAEMON_NOT_RUNNING_MSG} Using direct local access.)", err=True
            )
            return None
        except httpx.HTTPStatusError as e:
            # Surface server errors (e.g. 501 for unsupported filters) to caller
            try:
                body = e.response.json()
                detail = body.get("detail", str(e))
            except Exception:
                body, detail = None, str(e)
            from smartmemory_app.llm_errors import render as _render_llm_failure

            # CLI-TOUR-LLM-ROUTE-1: a coded LLM failure already says where to look.
            if (message := _render_llm_failure(body)) is not None:
                raise click.ClickException(message)
            if e.response.status_code >= 500:
                raise click.ClickException(f"{detail}  (check {_DAEMON_LOG_HINT})")
            raise click.ClickException(detail)
        except httpx.ReadTimeout:
            log.debug(
                "daemon request timed out: method=%s url=%s timeout=%ss",
                method.upper(),
                url,
                timeout,
            )
            if method.upper() != "GET":
                # A write queues behind the model load, so the daemon may still store
                # it after this client gave up: never report that as a plain failure.
                raise click.ClickException(
                    "SmartMemory did not answer in time (timeout). The request may "
                    "still have been saved: run sm status, then sm search to check "
                    f"before adding it again.  (check {_DAEMON_LOG_HINT})"
                )
            raise click.ClickException(
                f"SmartMemory daemon is not responding (timeout).  (check {_DAEMON_LOG_HINT})"
            )


def _child_texts(item: dict) -> list[str]:
    """Text of the matching facts search nested under a memory (`children`, CLI-SEARCH-FACT-COLLAPSE-1)."""
    return [
        str(child["content"])
        for child in item.get("children") or []
        if isinstance(child, dict) and child.get("content")
    ]


def _require_local_ready() -> None:
    """Stop before the daemon when no mode is set or local mode lacks Lite.

    PKG-LITE-AS-EXTRA-1: nothing is written; the message names the next command.
    """
    from smartmemory_app.config import UnconfiguredError, is_configured
    from smartmemory_app.lite_extra import not_configured_message, require_lite

    if not is_configured():
        raise UnconfiguredError(not_configured_message())
    require_lite()


def _memory_request(method: str, path: str, **kwargs):
    """Route explicit memory operations by configured mode before touching a daemon."""
    from smartmemory_app.config import load_config
    from smartmemory_app.remote_cli import request_memory

    cfg = load_config()
    # CLI-WORKSPACE-UX-1: say which scope this touches, and send the pinned workspace.
    _scope_header.print_scope_header(cfg, path=path, kwargs=kwargs)
    kwargs = _scope_header.apply_local_pin(cfg, path, kwargs)
    if cfg.mode == "remote":
        return request_memory(cfg, method, path, **kwargs)
    _require_local_ready()
    if path == "/memory/ask":
        kwargs["json"] = {k: v for k, v in kwargs["json"].items() if k != "reasoning"}
    return _daemon_request(method, path, **kwargs)


def _lifecycle_request(path: str, body: dict):
    """Use the local daemon accelerator only for local lifecycle hooks."""
    from smartmemory_app.config import load_config

    try:
        remote = load_config().mode == "remote"
    except Exception as exc:
        log.warning(
            "Lifecycle %s lost daemon acceleration: mode resolution failed, "
            "using in-process engine: %s",
            path,
            exc,
        )
        return None
    if remote:
        log.debug("Lifecycle %s using in-process engine in remote mode", path)
        return None
    return _lifecycle_via_daemon(path, body)


_DAEMON_CONNECT_TIMEOUT = 1.5
# Same name as lifecycle_api.CLIENT_DEADLINE_KEY (not imported: that pulls FastAPI
# into the hook's cold start).
_DAEMON_DEADLINE_KEY = "client_deadline"
_DAEMON_READ_PATHS = frozenset({"/lifecycle/orient", "/lifecycle/recall"})


def _daemon_marker_live() -> bool:
    """Whether the daemon's own PID marker names a live process.

    The daemon publishes ``daemon.pid`` in the data dir before warmup
    (viewer_server.main), under launchd, Windows and plain subprocess starts
    alike. Without a live marker there is nothing to connect to, so the hook
    must not spend a TCP connect timeout finding that out — on Windows a
    refused localhost connect can itself take seconds.
    """
    from smartmemory_app.daemon import _pid_alive, _pid_file

    try:
        marker = _pid_file()
        raw = marker.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        log.debug("Lifecycle daemon probe skipped: no daemon.pid marker")
        return False
    except OSError as exc:
        log.warning(
            "Lifecycle daemon probe skipped: daemon.pid unreadable (%s), "
            "using in-process engine",
            type(exc).__name__,
        )
        return False
    try:
        pid = int(raw)
    except ValueError:
        log.warning(
            "Lifecycle daemon probe skipped: daemon.pid is not a PID, "
            "using in-process engine"
        )
        return False
    if not _pid_alive(pid):
        log.debug("Lifecycle daemon probe skipped: daemon.pid %s is not running", pid)
        return False
    return True


def _lifecycle_via_daemon(path: str, body: dict, timeout: float = 5.0):
    """POST one lifecycle phase to the warm daemon. Returns parsed JSON, or None.

    DIST-DAEMON-1 promised every memory command tries the daemon first and falls
    back to direct storage; the `lifecycle` group never got wired up, so every
    hook fired a fresh interpreter and paid the ~12-14s embedder cold start. That
    is what made UserPromptSubmit cross Claude Code's 30s kill line (measured over
    120 prompts: median 4.9s, p90 15.2s, max 28.4s).

    Deliberately NOT `_daemon_request`: this is the hook critical path, so it is
    fail-fast rather than resilient — no 2s retry sleep, short timeout, and silent
    on stderr. Any failure returns None and the caller runs the phase in-process,
    exactly as before. The daemon is an accelerator here, never a dependency.

    HOOK-DEADLINE: no connect at all without a live daemon.pid marker, and a
    1.5 s connect timeout when there is one. The read budget stays ``timeout``
    because a warm daemon's recall legitimately takes longer than a connect.

    SM-LIFECYCLE-POOL-SPLIT-1: reads carry the moment this call stops waiting
    (``client_deadline``, epoch seconds), so the daemon drops them instead of
    running them for nobody once they have queued past it.
    """
    try:
        if not _daemon_marker_live():
            return None
        import httpx

        if path in _DAEMON_READ_PATHS:
            import time

            body = {**body, _DAEMON_DEADLINE_KEY: time.time() + timeout}
        with httpx.Client(trust_env=False) as client:
            r = client.post(
                f"{_daemon_url()}{path}",
                json=body,
                timeout=httpx.Timeout(timeout, connect=_DAEMON_CONNECT_TIMEOUT),
            )
        r.raise_for_status()
        return r.json()
    except Exception:
        return None


class _CLIGroup(click.Group):
    """Capture command failures while preserving Click control flow."""

    def main(self, args=None, prog_name=None, **kwargs):
        configure_console_encoding()
        from smartmemory_app.runtime_diagnostics import CLI_COMMAND_ARGS

        command_args = list(sys.argv[1:] if args is None else args)
        token = CLI_COMMAND_ARGS.set(command_args)
        try:
            return super().main(args=args, prog_name=prog_name, **kwargs)
        except (click.ClickException, click.Abort):
            raise
        except Exception as exc:
            from smartmemory_app.bug_report import debug_log_path
            from smartmemory_app.runtime_diagnostics import record_cli_crash

            record_cli_crash(exc, command_args)
            from smartmemory_app.crash_reporter import crash_notice

            notice = (
                ""
                if command_args[:1] in (["lifecycle"], ["doctor"])
                else crash_notice(exc, command_args)
            )
            if os.environ.get("SMARTMEMORY_DEBUG") == "1":
                if notice:
                    click.echo(notice, err=True)
                raise
            try:
                path = str(debug_log_path())
            except Exception:
                path = "~/.smartmemory/cli-debug.log"
            summary = (" ".join(str(exc).split()) or "No additional details")[:500]
            error = click.ClickException(
                redact_credentials(
                    f"{type(exc).__name__}: {summary}\nLog: {path}\n"
                    + (notice + "\n" if notice else "")
                    + "Run `smartmemory report --zip` and email the file to support@smartmemory.ai."
                )
            )
            if not kwargs.get("standalone_mode", True):
                raise error from exc
            error.show()
            raise SystemExit(1) from None
        finally:
            CLI_COMMAND_ARGS.reset(token)

    def invoke(self, ctx):
        try:
            return super().invoke(ctx)
        except click.ClickException as exc:
            from smartmemory_app.install_troubleshooting import (
                handled_install_failure,
                is_install_failure,
            )
            from smartmemory_app.runtime_diagnostics import CLI_COMMAND_ARGS

            args = CLI_COMMAND_ARGS.get() or sys.argv[1:]
            if args[:1] not in (["lifecycle"], ["doctor"]) and is_install_failure(
                exc, args
            ):
                handled_install_failure(exc, args)
            raise  # Click.main owns display and standalone/non-standalone exit semantics.
        except Exception as exc:
            if os.environ.get("SMARTMEMORY_DEBUG") == "1":
                raise
            try:
                from smartmemory.errors import MissingModelError
                from smartmemory.utils.hf_models import HFModelUnavailable
            except ImportError:
                raise exc

            # Core may wrap the model error (e.g. VectorWriteError from the store stage).
            cause, seen = exc, set()
            while cause is not None and id(cause) not in seen:
                if isinstance(cause, (MissingModelError, HFModelUnavailable)):
                    break
                seen.add(id(cause))
                cause = cause.__cause__ or (
                    None if cause.__suppress_context__ else cause.__context__
                )
            else:
                raise
            from smartmemory_app.runtime_diagnostics import (
                CLI_COMMAND_ARGS,
                record_cli_crash,
            )

            record_cli_crash(exc, CLI_COMMAND_ARGS.get() or sys.argv[1:])
            from smartmemory_app.install_troubleshooting import handled_install_failure

            args = CLI_COMMAND_ARGS.get() or sys.argv[1:]
            if args[:1] not in (["lifecycle"], ["doctor"]):
                handled_install_failure(exc, args)
            try:
                from smartmemory_app.bug_report import debug_log_path

                summary = " ".join(str(exc).split())[:500]
                click.echo(
                    redact_credentials(
                        f"{type(exc).__name__}: {summary}\nLog: {debug_log_path()}\n"
                        "Run `smartmemory report --zip` and email the file to support@smartmemory.ai."
                    ),
                    err=True,
                )
            except Exception:
                pass
            raise _model_error(
                f"A required local model is not installed. {_SETUP_HINT}", exc
            ) from exc


@click.group(cls=_CLIGroup)
@click.version_option(package_name="smartmemory", prog_name="smartmemory")
@click.option(
    "--quiet",
    is_flag=True,
    expose_value=False,
    callback=_scope_header.set_quiet,
    help="Hide the mode/tenant/workspace header line.",
)
def cli() -> None:
    """SmartMemory: persistent AI memory system."""
    configure_console_encoding()
    # CLI-ENV-DETECT-1: apply this project's decisions about inherited
    # SMARTMEMORY_* variables, then ask (terminal) or warn once (no terminal).
    try:
        from smartmemory_app.env_pin import check_inherited

        check_inherited(click.get_current_context().invoked_subcommand)
    except click.Abort:
        raise
    except Exception as exc:
        log.warning("Inherited environment check unavailable (%s)", type(exc).__name__)
    from smartmemory_app.bug_report import debug_log_path
    from smartmemory_app.hook_failures import consume_in_background, marker_directory

    try:
        from smartmemory_app.install_check import (
            first_run_check,
            last_store_version,
            store_version_warning,
        )

        command = click.get_current_context().invoked_subcommand
        if command not in {"lifecycle", "doctor"}:
            from smartmemory_app.crash_reporter import flush_in_background

            if command == "setup":
                from smartmemory_app.crash_consent import hold_until_answered

                hold_until_answered()
            flush_in_background()
            consume_in_background(marker_directory())
            if command not in {"doctor", "report"}:
                data_dir = debug_log_path().parent
                # CLI-HOME-SHARED-ACROSS-ENVS-1: read the last version before the check rewrites it.
                previous = last_store_version(data_dir)
                first_run_check(data_dir)
                warning = store_version_warning(previous, data_dir)
                if warning:
                    click.echo(warning, err=True)
    except Exception as exc:
        log.warning(
            "Startup installation diagnostics unavailable (%s)", type(exc).__name__
        )
    try:
        _configure_cli_logging()
    except Exception:
        pass  # Logging must never break the command.


@cli.command("help")
@click.argument("command", required=False)
@click.pass_context
def help_cmd(ctx, command: str | None) -> None:
    """Show Click help for SmartMemory or a command."""
    parent = ctx.parent
    target = cli if command is None else cli.get_command(parent, command)
    if target is None:
        raise click.UsageError(f"No such command {command!r}.", ctx)
    context = (
        parent
        if command is None
        else click.Context(target, info_name=command, parent=parent)
    )
    click.echo(target.get_help(context))


@cli.command("rebuild")
@click.option(
    "--lexical", is_flag=True, required=True, help="Repair the lexical index."
)
@click.option(
    "--backend",
    type=click.Choice(["sqlite", "falkordb"]),
    default="sqlite",
    show_default=True,
)
@click.option(
    "--data-dir",
    type=click.Path(file_okay=False),
    default=None,
    help="Lite data directory.",
)
def rebuild_cmd(lexical, backend, data_dir) -> None:
    """Repair lexical data. FalkorDB may recreate retained Item RANGE indexes.

    VECTOR indexes and application data are preserved. The default target is lite.
    """
    require_local("sm rebuild")
    from smartmemory.cli import main as core_cli

    args = (["--data-dir", data_dir] if data_dir else []) + [
        "rebuild",
        "--lexical",
        "--backend",
        backend,
    ]
    core_cli.main(args=args, prog_name="sm", standalone_mode=False)


@cli.result_callback()
@click.pass_context
def _print_trailing_notices(ctx, result, **_kwargs) -> None:
    """DIST-UPDATE-HINT-1: one dim trailing line per notice, after any command.

    Everything about whether to print at all (opt-out, TTY, hook commands,
    --json, the 24 h cache) lives in update_check.trailing_notices; this only
    renders. It must never change a command's outcome, hence the blanket
    except: a failed hint is not a failed command.
    """
    try:
        from smartmemory_app.update_check import trailing_notices

        for line in trailing_notices(ctx.invoked_subcommand):
            click.echo(click.style(line, dim=True))
    except Exception as exc:  # pragma: no cover - defensive
        log.debug("trailing notices failed: %s", exc)


# Register setup/uninstall commands from setup module
from smartmemory_app.setup import setup as _setup_cmd, uninstall as _uninstall_cmd  # noqa: E402

cli.add_command(_setup_cmd, name="setup")
# `sm init` — alias for `sm setup`. Same Click command registered under a
# second name so option/flag parity is automatic.
cli.add_command(_setup_cmd, name="init")
cli.add_command(_uninstall_cmd, name="uninstall")


@cli.command("login")
@click.option("--api-key", help="SmartMemory API key (stored in the OS keychain).")
@click.option("--api-url", help="Service base URL (overrides SMARTMEMORY_API_URL).")
def login_cmd(api_key: str | None, api_url: str | None) -> None:
    """Log in to your SmartMemory account, so memory is shared across agents and machines."""
    from smartmemory_app.setup import _setup_click

    _setup_click("remote", api_key, api_url)


# `sm code …` and `sm mcp …` subgroups
from smartmemory_app.cli_code import code_group as _code_group  # noqa: E402
from smartmemory_app.cli_mcp import mcp_group as _mcp_group  # noqa: E402

from smartmemory_app.cli_workspace import workspace_group as _workspace_group  # noqa: E402

cli.add_command(_code_group, name="code")
cli.add_command(_mcp_group, name="mcp")
cli.add_command(_workspace_group, name="workspace")

# `sm env`: inherited SMARTMEMORY_* settings, decided per project (CLI-ENV-DETECT-1)
from smartmemory_app.env_pin import env_cmd as _env_cmd  # noqa: E402

cli.add_command(_env_cmd, name="env")


# ── `sm folder …` — a watched local folder as memory (CONN-LOCAL-FS-1) ──
@cli.group("folder")
def folder_group() -> None:
    """Ingest a local folder of notes (Markdown, text, PDF) as memory."""


@folder_group.command("sync")
@click.argument("root", type=click.Path(file_okay=False))
@click.option(
    "--preset",
    type=click.Choice(["markdown", "logseq", "apple_notes"]),
    default="markdown",
    show_default=True,
    help="Which files count: a generic notes folder, a Logseq graph, or an Apple Notes export.",
)
@click.option(
    "--watch",
    "watch_seconds",
    type=click.IntRange(min=5),
    default=None,
    help="Repeat every N seconds.",
)
def folder_sync_cmd(root: str, preset: str, watch_seconds: int | None) -> None:
    """Sync ROOT into memory once (or every N seconds with --watch). Local mode only, on this machine."""
    import time

    from smartmemory_app.folder_sync import FolderSyncError, sync_folder

    require_local("sm folder sync")
    while True:
        try:
            r = sync_folder(root, preset=preset, request=_daemon_request)
        except FolderSyncError as exc:
            raise click.ClickException(str(exc)) from None
        click.echo(
            f"created {r.created}, replaced {r.replaced}, unchanged {r.unchanged}, removed {r.archived}, "
            f"skipped {r.inaccessible}, failed {r.failed}"
            + (f", stopped: {r.error_code}" if r.error_code else "")
        )
        if watch_seconds is None:
            if r.failed or r.error_code:
                raise click.exceptions.Exit(1)
            return
        time.sleep(watch_seconds)


# ── `sm provenance …` — code-to-conversation provenance (CORE-CODE-PROVENANCE-1) ──
def _codex_path_on_or_after(path, root, since: str) -> bool:
    """A rollout lives at ``<root>/YYYY/MM/DD/rollout-*.jsonl``; keep it iff its
    path-date dir is on/after ``since`` (YYYY-MM-DD). Cheapest robust filter — no
    per-file stat. Paths not matching the date layout are kept (not filtered out)."""
    try:
        parts = path.relative_to(root).parts  # (YYYY, MM, DD, filename)
        if len(parts) >= 3:
            return f"{parts[0]}-{parts[1]}-{parts[2]}" >= since
    except Exception:
        pass
    return True


@cli.group("provenance")
def provenance_group() -> None:
    """Code-to-conversation provenance (CORE-CODE-PROVENANCE-1)."""


@provenance_group.command("import-codex")
@click.option(
    "--codex-dir",
    default=None,
    show_default=True,
    help="Codex sessions root (default: ~/.codex/sessions).",
)
@click.option(
    "--since",
    default=None,
    help="Only import rollouts whose path-date dir is on/after YYYY-MM-DD.",
)
@click.option("--dry-run", is_flag=True, help="Parse and count, but do not persist.")
def provenance_import_codex(codex_dir, since, dry_run) -> None:
    """Import Codex apply_patch authorship into the graph as code_provenance evidence."""
    if not dry_run:
        require_local("sm provenance import-codex")
    from pathlib import Path

    from smartmemory.provenance.extract import codex_session_edits, iter_codex_sessions
    from smartmemory_app.storage import persist_provenance

    root = (
        Path(codex_dir).expanduser()
        if codex_dir
        else (Path.home() / ".codex" / "sessions")
    )
    if not root.exists():
        click.echo(f"No Codex sessions directory at {root}")
        return

    sessions = rows = edges = no_patch = 0
    for path in iter_codex_sessions(root):
        if since and not _codex_path_on_or_after(path, root, since):
            continue
        se = codex_session_edits(path)
        if se is None:
            no_patch += 1
            continue
        sessions += 1
        rows += len(se.edits)
        if not dry_run:
            res = persist_provenance(se)
            edges += int(res.get("edges", 0))

    verb = "Would import" if dry_run else "Imported"
    click.echo(
        f"{verb} {rows} evidence rows across {sessions} sessions "
        f"({edges} edges, {no_patch} rollouts had no apply_patch)."
    )


# ── Daemon lifecycle ────────────────────────────────────────────────────────


def _disclose_remote_proxy(action: str) -> bool:
    """Explain local lifecycle scope without resolving credentials or calling hosted APIs."""
    from smartmemory_app.config import load_config

    cfg = load_config()
    if cfg.mode != "remote":
        return False
    click.echo(f"Remote mode: {action} manages the LOCAL proxy/viewer host.")
    click.echo(f"  API:       {redact_credentials(cfg.api_url)}")
    click.echo(
        f"  Workspace: {cfg.team_id or 'default (selected by hosted authentication)'}"
    )
    click.echo("Hosted deployment is not controlled by this command.")
    click.echo("Hosted connectivity: not checked here. Run: sm status")
    click.echo(
        "Extraction runs on the hosted service. Its capability is not checked here."
    )
    return True


def _report_start_status(
    info: dict | None, *, just_started: bool = True, remote: bool = False
) -> None:
    """Print a truthful startup outcome or fail when no daemon answered."""
    if remote:
        if info is None:
            raise click.ClickException(
                "Local proxy/viewer host did not respond after startup. Run: sm doctor"
            )
        status = info.get("status")
        if status == "ok":
            click.echo("Local proxy/viewer host is ready.")
        elif status == "warming":
            click.echo(
                "Local proxy/viewer host is warming up. Readiness is not confirmed."
            )
            click.echo("Check local readiness with: sm start --wait")
        elif status == "degraded":
            click.echo(
                "Local proxy/viewer host needs attention. Readiness is not confirmed."
            )
            reason = info.get("degraded_reason") or "No reason was reported."
            click.echo(f"Problem: {redact_credentials(reason)}")
            click.echo("Next step: Run: sm doctor")
        else:
            raise click.ClickException(
                "Local proxy/viewer host gave an unexpected health response. Run: sm doctor"
            )
        return
    if info is None:
        raise click.ClickException(
            "SmartMemory did not respond after startup. Run: sm doctor"
        )
    if info.get("status") == "ok":
        click.echo("SmartMemory is ready.")
        return
    if info.get("status") == "warming":
        click.echo("SmartMemory is warming up.")
        click.echo(WARMING_NOTE)
        click.echo("Check readiness with: sm status")
        return
    if info.get("status") == "degraded":
        reason = info.get("degraded_reason") or "No reason was reported."
        state = "started" if just_started else "is running"
        click.echo(f"SmartMemory {state}, but it needs attention.")
        click.echo(f"Problem: {redact_credentials(reason)}")
        click.echo("Next step: Run: sm doctor")
        from smartmemory_app.work_graph import blocked_work_warning, get_work_status

        try:
            warning = blocked_work_warning(get_work_status())
        except Exception as exc:  # noqa: BLE001 - diagnostics must not hide degraded startup
            click.echo(
                f"WARNING: Work status unavailable: {redact_credentials(str(exc))}",
                err=True,
            )
        else:
            if warning:
                click.echo(redact_credentials(warning), err=True)
        return
    raise click.ClickException(
        "SmartMemory gave an unexpected health response. Run: sm doctor"
    )


def _start_with_progress(
    *, num_workers: int, message: str, wait_until_ready: bool
) -> dict | None:
    """Start while displaying terminal-safe elapsed progress and daemon lines."""
    from smartmemory_app.daemon import start_daemon
    from smartmemory_app.progress import startup_progress

    with startup_progress(message, emit=click.echo) as on_log:
        return start_daemon(
            num_workers=num_workers,
            on_log=on_log,
            wait_until_ready=wait_until_ready,
        )


def _daemon_failure(action: str, exc: Exception) -> click.ClickException:
    from smartmemory_app.storage import _resolve_data_dir

    log_path = _resolve_data_dir() / "daemon.log"
    detail = str(exc)
    if isinstance(exc, TimeoutError) and str(log_path) not in detail:
        from smartmemory_app.daemon import _startup_failure_message

        detail = _startup_failure_message(detail, log_path)
    return click.ClickException(
        f"SmartMemory did not {action}: {type(exc).__name__}: {redact_credentials(detail)}\n"
        f"Daemon log: {log_path}\nRun: sm doctor"
    )


@cli.command("start")
@click.option(
    "--num-workers",
    default=1,
    show_default=True,
    help="Compatibility option, local mode always uses one core worker.",
)
@click.option(
    "--wait",
    is_flag=True,
    help="Wait for models and saved memories to be fully ready.",
)
@bounded_lifecycle(START_TIMEOUT)
def start_cmd(num_workers: int, wait: bool) -> None:
    """Start the SmartMemory daemon and its core worker."""
    from smartmemory_app.daemon import get_status

    remote = _disclose_remote_proxy("start")
    try:
        current = get_status()
    except Exception as exc:
        raise _daemon_failure("start", exc) from None
    if current is not None:
        if current.get("status") == "ok":
            if remote:
                click.echo("Local proxy/viewer host is already running.")
                _report_start_status(current, just_started=False, remote=True)
            else:
                click.echo("SmartMemory is already running.")
            return
        if current.get("status") != "warming" or not wait:
            _report_start_status(current, just_started=False, remote=remote)
            return
    message = "Starting local proxy/viewer host" if remote else "Starting SmartMemory"
    click.echo(
        f"{message}..." if remote else "Starting SmartMemory (loading models)..."
    )
    try:
        info = _start_with_progress(
            num_workers=num_workers,
            message=message,
            wait_until_ready=wait,
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise _daemon_failure("start", exc) from None
    _report_start_status(info, remote=remote)


@cli.command("stop")
@bounded_lifecycle(STOP_TIMEOUT)
def stop_cmd() -> None:
    """Stop the SmartMemory daemon."""
    from smartmemory_app.daemon import stop_daemon, is_running, should_be_running

    remote = _disclose_remote_proxy("stop")
    try:
        active = is_running(require_healthy=False) or should_be_running()
        stop_daemon()
    except Exception as exc:
        raise _daemon_failure("stop", exc) from None
    if remote:
        click.echo(
            "Local proxy/viewer host stopped."
            if active
            else "Local proxy/viewer host is not running. Local workers stopped."
        )
    else:
        click.echo(
            "Daemon stopped." if active else "Daemon is not running. Workers stopped."
        )


@cli.command("restart")
@click.option(
    "--num-workers",
    default=1,
    show_default=True,
    help="Compatibility option, local mode always uses one core worker.",
)
@bounded_lifecycle(RESTART_TIMEOUT)
def restart_cmd(num_workers: int) -> None:
    """Restart the SmartMemory daemon and its core worker."""
    import time
    from smartmemory_app.daemon import stop_daemon, record_lifecycle_timings

    remote = _disclose_remote_proxy("restart")
    stop_message = (
        "Stopping local proxy/viewer host" if remote else "Stopping SmartMemory"
    )
    start_message = (
        "Starting local proxy/viewer host" if remote else "Starting SmartMemory"
    )
    with record_lifecycle_timings() as timings:
        try:
            try:
                click.echo(f"{stop_message}...")
                from smartmemory_app.progress import startup_progress

                stop_started = time.monotonic()
                try:
                    with startup_progress(stop_message, emit=click.echo):
                        stop_daemon()
                finally:
                    timings["stop daemon"] = max(
                        0,
                        time.monotonic() - stop_started - timings.get("stop worker", 0),
                    )
            except Exception as exc:
                raise _daemon_failure("stop", exc) from None
            click.echo(f"{start_message}...")
            start_started = time.monotonic()
            try:
                info = _start_with_progress(
                    num_workers=num_workers,
                    message=start_message,
                    wait_until_ready=True,
                )
            except click.ClickException:
                raise
            except Exception as exc:
                raise _daemon_failure("start", exc) from None
            finally:
                elapsed = time.monotonic() - start_started
                timings.setdefault("start/spawn", elapsed)
                timings["ready"] = max(0, elapsed - timings["start/spawn"])
            _report_start_status(info, remote=remote)
        finally:
            click.echo(
                "Restart timings: "
                + ", ".join(
                    f"{phase}={timings[phase]:.2f}s"
                    if phase in timings
                    else f"{phase}=not reached"
                    for phase in ("stop worker", "stop daemon", "start/spawn", "ready")
                )
            )


def _installed_version_from_subprocess() -> str | None:
    """Read the installed wrapper version from a fresh Python interpreter."""
    result = subprocess.run(
        [
            sys.executable,
            "-P",
            "-c",
            "from importlib.metadata import version; print(version('smartmemory'))",
        ],
        cwd=str(Path(sys.executable).resolve().parent),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


@cli.command("update")
@click.pass_context
def update_cmd(ctx: click.Context) -> None:
    """Update SmartMemory from PyPI and restart its running daemon."""
    from smartmemory_app import __version__ as current_version
    from smartmemory_app.daemon import get_status
    from smartmemory_app.update_check import latest_version, version_lt

    latest = latest_version(force=True)
    if latest is None:
        click.echo(
            "Could not check for SmartMemory updates (network unavailable or "
            "SMARTMEMORY_NO_UPDATE_CHECK is set). No changes made."
        )
        return
    if not version_lt(current_version, latest):
        click.echo(f"SmartMemory {current_version} is already the latest version.")
        return

    daemon_was_running = get_status() is not None
    click.echo(f"Updating SmartMemory {current_version} to {latest}...")
    result = subprocess.run(
        [sys.executable, "-P", "-m", "pip", "install", "-U", "smartmemory"],
        cwd=str(Path(sys.executable).resolve().parent),
        check=False,
    )
    if result.returncode != 0:
        raise click.ClickException(
            f"SmartMemory update failed (pip exited with status {result.returncode}). The daemon was not restarted."
        )

    installed_version = _installed_version_from_subprocess()
    if installed_version is None:
        raise click.ClickException(
            "SmartMemory was updated, but the installed version could not be verified. The daemon was not restarted."
        )
    click.echo(f"SmartMemory updated: {current_version} → {installed_version}.")

    if daemon_was_running:
        ctx.invoke(restart_cmd, num_workers=1)
    else:
        click.echo("Daemon was not running, it was not started.")


@cli.command("warm")
@click.option(
    "--no-reranker",
    is_flag=True,
    help="Warm only the embedder, skip the reranker model.",
)
def warm_cmd(no_reranker: bool) -> None:
    """Pre-load the local models so the first add/search is instant.

    The first add() otherwise pays a cold embedder load (~12s, or ~38s the first
    time the model downloads) and the first search() pays a cold reranker load.
    Run this once after install, or before a demo, to move that cost off the
    user's first real call (DIST-LITE-WARMSTART-1).
    """
    require_local("sm warm")
    import time

    from smartmemory_app.warm import warm_models

    click.echo("Warming local models (one-time, subsequent runs are cached)...")
    t0 = time.perf_counter()
    try:
        warm_models(reranker=not no_reranker, strict=True)
    except Exception as exc:
        raise click.ClickException(
            redact_credentials(f"Model warmup failed: {exc}")
        ) from exc
    click.echo(
        f"Models warm in {time.perf_counter() - t0:.1f}s. First add/search will now be fast."
    )


@cli.command("status")
@click.option("--json", "as_json", is_flag=True, help="Print status as JSON.")
def status_cmd(as_json: bool) -> None:
    """Show backend status and memory count."""
    from smartmemory_app.daemon import get_status, should_be_running

    from smartmemory_app.config import load_config
    from smartmemory_app.work_graph import blocked_work_warning, get_work_status

    cfg = load_config()
    if cfg.mode == "remote":
        from smartmemory_app.remote_cli import show_status

        if as_json:
            show_status(cfg, as_json=True)
        else:
            show_status(cfg)
        return
    from smartmemory_app.local_status import local_memory_count

    info = get_status()
    count = local_memory_count()
    if as_json:
        # Preserve every existing daemon health field and append disclosure fields.
        payload = (
            dict(info)
            if info is not None
            else {
                "service": "smartmemory",
                "status": "not_responding" if should_be_running() else "stopped",
                "memories": count,
                "mode": "lite",
            }
        )
        payload.update(local_only=True, local_memory_count=count)
        click.echo(json.dumps(payload))
        return
    click.echo("  Mode:       lite (local-only)")
    click.echo(f"  Memories:   {count if count is not None else 'unavailable'}")
    click.echo(
        "These memories are stored only on this machine, not in your cloud account."
    )
    if cfg.mode != "remote":
        try:
            work = get_work_status()
            click.echo(
                f"  Work:       pending={work['pending']}, running={work['running']}, dead={work['dead']}"
            )
            warning = blocked_work_warning(work)
            if warning:
                click.echo(warning, err=True)
        except Exception as exc:
            click.echo(f"Work counts unavailable: {exc}", err=True)
    if info is None:
        if should_be_running():
            click.echo("SmartMemory should be running, but it is not responding.")
            click.echo("Run: sm restart")
            return
        click.echo("SmartMemory daemon is not running.")
        click.echo("Start with: smartmemory start")
        return
    if info.get("reextract_offer"):
        click.echo(info["reextract_offer"])
    status = info.get("status", "?")
    click.echo(f"SmartMemory daemon: {status}")
    if status == "warming":
        click.echo(f"  Models are still loading. {WARMING_NOTE}")
        click.echo("  Check again with: sm status")
        return
    if status == "degraded":
        reason = info.get("degraded_reason") or "No reason was reported."
        click.echo(
            f"  Problem:    SmartMemory could not open your saved memories: {reason}"
        )
        click.echo("  Next step:  Run: sm doctor")
    _llm = info.get("llm_provider", "?")
    # Flag the silent-failure case: a provider is configured but no key is present,
    # so extraction is actually disabled despite the config saying otherwise.
    from smartmemory_app.config import (
        NO_LOCAL_MODEL_OFF_LINE,
        load_config,
        local_llm_without_model,
    )

    if _llm not in ("none", "?") and local_llm_without_model(load_config()):
        click.echo(f"  LLM:        {_llm} (no model chosen, extraction off)")
        click.echo(f"  {NO_LOCAL_MODEL_OFF_LINE}")
    elif info.get("llm_key_present") is False and _llm not in ("none", "?"):
        click.echo(f"  LLM:        {_llm} (no API key: extraction disabled)")
    else:
        click.echo(f"  LLM:        {_llm}")
    click.echo(f"  Embeddings: {info.get('embedding_provider', '?')}")
    click.echo(f"  PID:        {info.get('pid', '?')}")


@cli.command("viewer")
@click.option("--port", default=None, type=int, help="Port override.")
def viewer_cmd(port: int | None) -> None:
    """Open the knowledge graph viewer in the browser."""
    import webbrowser
    from smartmemory_app.daemon import start_daemon, is_running, _port

    if not is_running():
        click.echo("Starting daemon...")
        start_daemon()
    p = port or _port()
    webbrowser.open(f"http://localhost:{p}")


@cli.command("tour")
@click.option("--keep", is_flag=True, help="Keep the isolated tour store after exit.")
@click.option("--code", is_flag=True, help="Show the code-intelligence tour branch.")
@click.option(
    "--port", default=None, type=int, help="Port override for the tour daemon."
)
@click.option(
    "--no-viewer", is_flag=True, help="Run without opening the browser viewer."
)
def tour_cmd(keep: bool, code: bool, port: int | None, no_viewer: bool) -> None:
    """Run the guided SmartMemory onboarding tour."""
    # SETUP-DOCTOR-1: before require_local, so an inherited mode is explained.
    from smartmemory_app.doctor import require_healthy

    require_healthy("tour")
    require_local("sm tour")
    from smartmemory_app import tour

    tour.run_tour(keep=keep, code=code, port=port, no_viewer=no_viewer)


@cli.group("worker", invoke_without_command=True)
@click.option("--loop", is_flag=True, help="Run continuously (compatibility alias).")
@click.pass_context
def worker_cmd(ctx: click.Context, loop: bool) -> None:
    """Manage the core durable work graph."""
    from smartmemory_app.config import load_config

    if load_config().mode == "remote":
        raise click.ClickException("Worker commands are only available in local mode.")
    if ctx.invoked_subcommand is None:
        from smartmemory_app.storage import _resolve_data_dir
        from smartmemory_app.worker_entry import run_configured_worker

        ctx.exit(
            run_configured_worker(
                _resolve_data_dir(), idle_exit=0 if loop else 0.2, lease=60
            )
        )


@worker_cmd.command("requeue-dead")
def requeue_dead_cmd() -> None:
    """Reset dead and skipped boxes for another worker attempt."""
    from smartmemory_app.storage import _resolve_data_dir
    from smartmemory_app.work_graph import get_work_graph
    from smartmemory_app.worker_entry import spawn_worker_if_idle

    count = get_work_graph().requeue_dead()
    if count:
        spawn_worker_if_idle(_resolve_data_dir())
    click.echo(f"Requeued {count} boxes.")


# ── Memory operations ───────────────────────────────────────────────────────

_VALID_MEMORY_TYPES = {
    "pending",
    "semantic",
    "episodic",
    "procedural",
    "zettel",
    "reasoning",
    "opinion",
    "observation",
    "decision",
}


def _validate_memory_type(ctx, param, value: str) -> str:
    if value not in _VALID_MEMORY_TYPES:
        sorted_types = sorted(_VALID_MEMORY_TYPES)
        raise click.BadParameter(
            f"Invalid type '{value}'. Valid types: {', '.join(sorted_types)}"
        )
    return value


_warm_notice_shown = False


def _warm_notice() -> None:
    """Show a one-time notice if a direct (no-daemon) op is about to pay a cold model
    load, so first-run isn't a silent multi-second hang (DIST-LITE-WARMSTART-1). The
    daemon path already prints "loading models" at start; this covers direct CLI ops.
    """
    global _warm_notice_shown
    if _warm_notice_shown:
        return
    from smartmemory_app.warm import is_warm

    if not is_warm():
        click.echo(
            "First run: loading local models (~10–40s, one-time). Tip: run 'smartmemory warm' to pre-load.",
            err=True,
        )
        _warm_notice_shown = True


# LITE-FIRSTRUN-SPACY-1: direct-storage `sm add`/`search`/`get` fetch the Lite
# prerequisites that `sm setup` would have installed (spaCy + the default
# embedding model), terminal or not. `sm recall` (runs in hooks), the hook
# `lifecycle` commands and runtime startup (storage, daemon, MCP, viewer, worker)
# never download; they print the setup line.
AUTO_DOWNLOAD_ENV = "SMARTMEMORY_AUTO_DOWNLOAD_MODELS"  # "0" = never download
_SETUP_HINT = "Run: smartmemory setup"
_first_run_models_ready = False


def _auto_download_disabled() -> bool:
    raw = os.environ.get(AUTO_DOWNLOAD_ENV, "").strip().lower()
    return raw in {"0", "false"}


def _model_error(message: str, detail: object) -> click.ClickException:
    """One user-facing line; the cause goes to a WARNING (no-silent-degradation)."""
    log.warning("%s Details: %s", message, detail)
    return click.ClickException(message)


def _failure_detail(exc: BaseException) -> str:
    message = exc.message if isinstance(exc, click.ClickException) else str(exc)
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__


def _ensure_first_run_models(*, download: bool) -> None:
    """Check the Lite models before direct local access; fetch them when ``download``.

    Reuses the `sm setup` downloaders, whose notices name the model, size and
    "one time only". Non-default embedders (which run repository code) are only
    installed by setup. Raises a one-line ClickException naming `smartmemory setup`
    when a model is missing and is not (or cannot be) fetched.
    """
    global _first_run_models_ready
    if _first_run_models_ready:
        return
    from smartmemory_app.config import load_config

    cfg = load_config()
    if cfg.mode == "remote":
        _first_run_models_ready = True
        return

    import contextlib

    import spacy

    from smartmemory.errors import MissingModelError
    from smartmemory.plugins.embedding import DEFAULT_LOCAL_MODEL, EmbeddingService
    from smartmemory.tools.factory import _require_embedding_model
    from smartmemory.utils import hf_models
    from smartmemory_app import setup
    from smartmemory_app.storage import apply_runtime_config

    apply_runtime_config()  # same embedding-provider pin storage applies next
    missing_spacy = [
        m
        for m in dict.fromkeys((cfg.spacy_model, "en_core_web_sm"))
        if not spacy.util.is_package(m)
    ]
    embedding_model = None
    try:
        _require_embedding_model(allow_download=False)
    except MissingModelError as exc:
        embedding_model = EmbeddingService().local_model_name()
        if hf_models.canonical_id(embedding_model) != DEFAULT_LOCAL_MODEL:
            raise _model_error(
                f"Embedding model {embedding_model!r} is not installed, and only setup "
                f"installs it because it runs code from its model repository. {_SETUP_HINT}",
                exc,
            ) from exc
    except Exception as exc:
        # Backend/dependency resolution failed before the model check.
        configured = EmbeddingService().local_model_name()
        if hf_models.canonical_id(configured) != DEFAULT_LOCAL_MODEL:
            # A remote-code model: setup owns it (and its torch backend).
            raise _model_error(
                f"Embedding model {configured!r} is not installed, and only setup "
                f"installs it because it runs code from its model repository. {_SETUP_HINT}",
                exc,
            ) from exc
        # Default model: a download cannot fix a missing runtime; show core's advice.
        first_line = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
        raise _model_error(
            f"{first_line.rstrip('.')}. Then {_SETUP_HINT[0].lower()}{_SETUP_HINT[1:]}",
            exc,
        ) from exc

    if not (missing_spacy or embedding_model):
        _first_run_models_ready = True
        return
    spacy_what = " and ".join(f"spaCy language model {m!r}" for m in missing_spacy)
    embedding_what = (
        f"local embedding model {embedding_model!r}" if embedding_model else ""
    )
    what = " and ".join(filter(None, (spacy_what, embedding_what)))
    if not download:
        raise _model_error(
            f"Not installed: {what}. {_SETUP_HINT}",
            "this command never downloads models",
        )
    if _auto_download_disabled():
        raise _model_error(
            f"Not installed: {what}, and {AUTO_DOWNLOAD_ENV}=0 turns off automatic "
            f"download. {_SETUP_HINT}",
            "automatic download disabled",
        )
    # stdout carries command output (item ids); download messages go to stderr.
    with contextlib.redirect_stdout(sys.stderr):
        if missing_spacy:
            try:
                setup._ensure_spacy(cfg.spacy_model, replay_on_failure=False)
            except (Exception, SystemExit) as exc:
                # spaCy's downloader can also SystemExit or KeyError on a bad
                # compatibility lookup; every failure gets the same one line.
                raise _model_error(
                    f"Could not download {spacy_what}. {_SETUP_HINT}",
                    _failure_detail(exc),
                ) from exc
        if embedding_model:
            import io

            # The notice and done lines are the progress report. HF progress bars
            # write to stderr; capture them for the debug log instead of the console
            # (no HF global state is touched). Our own lines go to the real stderr
            # through the stdout redirect above.
            hub_output = io.StringIO()
            try:
                with contextlib.redirect_stderr(hub_output):
                    setup._ensure_embedding_model("local", missing=True)
            except (Exception, SystemExit) as exc:
                raise _model_error(
                    f"Could not download {embedding_what}. {_SETUP_HINT}",
                    _failure_detail(exc),
                ) from exc
            finally:
                if hub_output.getvalue().strip():
                    log.debug(
                        "Embedding download output: %s", hub_output.getvalue().strip()
                    )
    _first_run_models_ready = True


def _prepare_direct_access(*, download: bool = False) -> None:
    """Prerequisites first, then the cold-load notice (never "loading" before a check)."""
    from smartmemory_app.config import load_config

    if load_config().mode == "remote":
        return  # no local models to fetch or load
    _ensure_first_run_models(download=download)
    _warm_notice()


@cli.command(
    "add",
    cls=AddCommand,
    context_settings=dict(ignore_unknown_options=True),
)
@click.argument("text", default="-")
@click.option(
    "--type",
    "memory_type",
    default="episodic",
    show_default=True,
    callback=_validate_memory_type,
)
@click.option(
    "--all",
    "as_whole",
    is_flag=True,
    help="Add stdin as one memory instead of line-by-line.",
)
@click.option(
    "--prop",
    "explicit_props",
    multiple=True,
    help="Set a property as key=value. Repeat for multiple properties.",
)
@click.pass_context
def add_cmd(
    ctx, text: str, memory_type: str, as_whole: bool, explicit_props: tuple[str, ...]
) -> None:
    """Add text as a memory. Use - or pipe stdin to read from a file.

    When reading from stdin, each non-empty line becomes a separate memory.
    Use --all to add the entire input as a single memory instead.

    Examples:
        smartmemory add "Alice leads Project Atlas"
        smartmemory add - < notes.txt              # line-by-line
        smartmemory add --all - < document.txt     # whole file
        echo "some text" | smartmemory add -

    Supports arbitrary property flags, before or after the text:
        smartmemory add --project atlas --domain legal "Alice leads Atlas"
    """
    import sys
    from smartmemory_app.storage import USER_RESERVED_PROPERTIES

    props = _parse_props(explicit_props)
    reserved = USER_RESERVED_PROPERTIES.intersection(props)
    if reserved:
        from smartmemory_app.config import load_config

        label = (
            "Reserved remote add properties"
            if load_config().mode == "remote"
            else "Reserved properties"
        )
        hint = (
            " Pick the workspace with `sm workspace switch`."
            if "workspace_id" in reserved
            else ""
        )
        raise click.ClickException(f"{label}: {', '.join(sorted(reserved))}.{hint}")

    if text == "-":
        if sys.stdin.isatty():
            raise click.ClickException(
                'No input. Pipe text or use: smartmemory add "text"'
            )
        try:
            raw = read_utf8_stdin()
        except UnicodeDecodeError as exc:
            raise click.ClickException("Piped memory input must be UTF-8.") from exc
        if not raw.strip():
            raise click.ClickException("Content cannot be empty.")
        chunks = (
            [raw.strip()]
            if as_whole
            else [ln.strip() for ln in raw.splitlines() if ln.strip()]
        )
        if not chunks:
            raise click.ClickException("Content cannot be empty.")
        ids = []
        warning = None
        for chunk in chunks:
            # DIST-LITE-QUIET-1: the CLI declares its producer to the (producer-neutral)
            # daemon so writes are attributed cli:add (tier 1), not origin='unknown'.
            body: dict = {
                "content": chunk,
                "memory_type": memory_type,
                "context": {"origin": "cli:add"},
            }
            if props:
                body["properties"] = props
            result = _memory_request("POST", "/memory/ingest", json=body)
            if isinstance(result, dict) and result.get("status") == "held":
                click.echo(f"Held: {result.get('reason')}")
                continue
            if result:
                ids.append(result.get("item_id", "?"))
                warning = warning or result.get("warning")
            else:
                from smartmemory_app.storage import StoreBusyError, ingest
                from smartmemory_app.remote_backend import RemoteBackendError

                log.debug("daemon unreachable; using in-process fallback: %s", "ingest")
                _prepare_direct_access(download=True)
                # DIST-LITE-QUIET-1: attribute local CLI writes (else origin='unknown').
                try:
                    receipt = ingest(
                        chunk,
                        memory_type,
                        properties=_scope_header.fallback_properties(body, props),
                        origin="cli:add",
                    )
                    if isinstance(receipt, dict) and receipt.get("status") == "held":
                        click.echo(f"Held: {receipt.get('reason')}")
                    else:
                        ids.append(receipt)
                except StoreBusyError as exc:
                    raise click.ClickException(str(exc)) from exc
                except RemoteBackendError as e:
                    raise click.ClickException(
                        f"Add failed: could not reach the SmartMemory service: {e}"
                    )
        click.echo(f"Added {len(ids)} memories")
        for item_id in ids:
            click.echo(item_id)
        if warning:
            # Surface the daemon's extraction disclosure once for the whole batch.
            click.echo(f"⚠  {warning}", err=True)
        return
    if not text.strip():
        raise click.ClickException("Content cannot be empty.")
    # DIST-LITE-QUIET-1: declare the CLI producer to the producer-neutral daemon.
    body: dict = {
        "content": text,
        "memory_type": memory_type,
        "context": {"origin": "cli:add"},
    }
    if props:
        body["properties"] = props
    result = _memory_request("POST", "/memory/ingest", json=body)
    if isinstance(result, dict) and result.get("status") == "held":
        click.echo(f"Held: {result.get('reason')}")
        return
    if result:
        click.echo(result.get("item_id", "?"))
        if result.get("warning"):
            click.echo(f"⚠  {result['warning']}", err=True)
    else:
        from smartmemory_app.storage import StoreBusyError, ingest
        from smartmemory_app.remote_backend import RemoteBackendError

        log.debug("daemon unreachable; using in-process fallback: %s", "ingest")
        _prepare_direct_access(download=True)
        # DIST-LITE-QUIET-1: attribute local CLI writes (else origin='unknown').
        try:
            receipt = ingest(
                text,
                memory_type,
                properties=_scope_header.fallback_properties(body, props),
                origin="cli:add",
            )
            if isinstance(receipt, dict) and receipt.get("status") == "held":
                click.echo(f"Held: {receipt.get('reason')}")
            else:
                click.echo(receipt)
        except StoreBusyError as exc:
            raise click.ClickException(str(exc)) from exc
        except RemoteBackendError as e:
            raise click.ClickException(
                f"Add failed: could not reach the SmartMemory service: {e}"
            )


@cli.command("recall")
@click.option("--cwd", default=None, help="Current working directory for context.")
@click.option("--top-k", default=10, show_default=True)
@click.option(
    "--query", default=None, help="Optional prompt query (UserPromptSubmit hook)."
)
@click.option(
    "--workspace", "workspace_id", default=None, help="Workspace ID override."
)
@click.option(
    "--strict/--no-strict",
    default=False,
    help="Drop legacy items without workspace_id (kills cross-workspace leak).",
)
@click.option(
    "--no-snapshot",
    "no_snapshot",
    is_flag=True,
    default=False,
    help="Skip snapshot frame.",
)
def recall_cmd(
    cwd: str, top_k: int, query: str, workspace_id: str, strict: bool, no_snapshot: bool
) -> None:
    """Recall memories (SessionStart / UserPromptSubmit hook)."""
    params = {
        "cwd": cwd or "",
        "top_k": top_k,
        "query": query or "",
        "workspace_id": workspace_id or "",
        "include_snapshot": "false" if no_snapshot else "true",
        "strict": "true" if strict else "false",
    }
    result = _memory_request("GET", "/memory/recall", params=params)
    if result:
        context = result.get("context", "")
    else:
        from smartmemory_app.storage import recall

        log.debug("daemon unreachable; using in-process fallback: %s", "recall")
        _prepare_direct_access()  # recall runs in hooks: never downloads
        context = recall(
            cwd,
            top_k,
            query=query,
            # CLI-WORKSPACE-UX-1: params carries the pin when the daemon is down.
            workspace_id=params.get("workspace_id") or None,
            include_snapshot=not no_snapshot,
            strict=strict,
        )
    if context:
        click.echo(context)
    else:
        # stdout feeds a model prompt when this runs as a hook, so the empty
        # state goes to stderr and stdout stays empty (CLI-RECALL-EMPTY-STATE-1).
        click.echo(
            'No results. Try different words, or `sm search "<query>"`.', err=True
        )


@cli.command("retag")
@click.option(
    "--content",
    "content_substring",
    required=True,
    help="Substring to match in item content (case-insensitive).",
)
@click.option(
    "--origin",
    "new_origin",
    required=True,
    help='New origin value, e.g. "seed:demo" (tier 4, hidden from recall).',
)
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Show items that would be retagged without modifying.",
)
@click.option(
    "--limit", default=100, show_default=True, help="Max items to retag in one run."
)
def retag_cmd(
    content_substring: str, new_origin: str, dry_run: bool, limit: int
) -> None:
    """Retag items by content match (HOOK-RECALL-RELEVANCE-1 G3.C).

    Use to clean up legacy seed/fixture data that leaks into recall:

      smartmemory retag --content "Alice leads Project Atlas" --origin seed:demo

    seed:* is tier 4, so retagged items disappear from recall but stay in
    storage for audit / re-classification later.
    """
    require_local("sm retag")
    from smartmemory_app.storage import get_memory

    mem = get_memory()
    backend = getattr(getattr(mem, "_graph", None), "backend", None)
    if backend is None:
        click.echo("error: no graph backend available", err=True)
        raise SystemExit(1)

    needle = content_substring.lower()
    matched, updated = [], 0
    snapshot = backend.serialize() if hasattr(backend, "serialize") else {"nodes": []}
    for raw in snapshot.get("nodes", []):
        # Content lives in `properties.content` for SQLite/FalkorDB serialize shape;
        # fall back to top-level `content` for forward-compat.
        props = raw.get("properties") or {}
        content = (
            (props.get("content") if isinstance(props, dict) else None)
            or raw.get("content")
            or ""
        )
        if needle not in content.lower():
            continue
        item_id = raw.get("item_id") or raw.get("id")
        if not item_id:
            continue
        matched.append((item_id, content[:80]))
        if len(matched) >= limit:
            break

    if not matched:
        click.echo(f"No items match content substring {content_substring!r}.")
        return

    click.echo(f"Found {len(matched)} item(s) matching {content_substring!r}:")
    for iid, preview in matched:
        click.echo(f"  {iid[:12]} {preview!r}")

    if dry_run:
        click.echo(
            f"(dry run: re-run without --dry-run to retag with origin={new_origin!r})"
        )
        return

    for iid, _ in matched:
        try:
            backend.set_properties(iid, {"origin": new_origin})
            updated += 1
        except Exception as exc:
            click.echo(f"  failed to retag {iid[:12]}: {exc}", err=True)
    click.echo(f"Retagged {updated}/{len(matched)} items with origin={new_origin!r}.")


@cli.command(
    "search",
    cls=SearchCommand,
    context_settings=dict(ignore_unknown_options=True),
)
@click.argument("query")
@click.option("--top-k", default=5, show_default=True)
@click.option(
    "--origin",
    metavar="PREFIX",
    help="show only memories whose origin starts with PREFIX (e.g. hook:observe)",
)
@click.option(
    "--offset",
    type=click.IntRange(min=0),
    default=None,
    help="Items to skip when listing remote memories with '*'.",
)
@click.option(
    "--include-reference",
    is_flag=True,
    default=False,
    help="Include reference data in results",
)
@click.option("--since", help=f"Inclusive creation time. {_TIME_HELP}")
@click.option("--until", help=f"Exclusive creation time. {_TIME_HELP}")
@click.option(
    "--multi-hop", is_flag=True, help="Follow related entities across search hops"
)
@click.option("--max-hops", type=click.IntRange(1, 10), default=3, help="Default: 3.")
@click.option(
    "--hop-strategy",
    type=click.Choice(["consensus", "relevance", "semantic"]),
    help="consensus: shared entities, relevance: best-result bridges, semantic: asks an LLM",
)
@click.option(
    "--prop",
    "explicit_props",
    multiple=True,
    help="Filter by key=value. Remote '*' supports one exact filter.",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Print full IDs, content and returned fields as JSON.",
)
@click.option(
    "--full",
    is_flag=True,
    help="Print whole memory bodies instead of 200-character previews.",
)
@click.pass_context
def search_cmd(
    ctx,
    query: str,
    top_k: int,
    offset: int | None,
    origin: str | None,
    include_reference: bool,
    since: str | None,
    until: str | None,
    multi_hop: bool,
    max_hops: int,
    hop_strategy: str | None,
    explicit_props: tuple[str, ...],
    as_json: bool,
    full: bool,
) -> None:
    """Search memories by semantic similarity. Use '*' to list all.

    Supports property filters, before or after the query:
        smartmemory search --project atlas --domain legal "who leads it"
        smartmemory search "who leads it" --project atlas
    """
    from smartmemory.search import resolve_search_window

    if origin is not None:
        from smartmemory_app.config import load_config

        if load_config().mode == "remote":
            raise click.ClickException(
                "--origin is not supported in remote mode: the hosted search API "
                "does not accept origin filters. Remove --origin."
            )
    if offset is not None:
        from smartmemory_app.config import load_config

        if query.strip() != "*" or load_config().mode != "remote":
            raise click.ClickException(
                "--offset is only supported by remote sm search '*'."
            )
    if hop_strategy is not None and not multi_hop:
        raise click.ClickException("--hop-strategy requires --multi-hop")
    if (
        not multi_hop
        and ctx.get_parameter_source("max_hops")
        == click.core.ParameterSource.COMMANDLINE
    ):
        raise click.ClickException("--max-hops requires --multi-hop")
    hop_options = {"multi_hop": True, "max_hops": max_hops} if multi_hop else {}
    if hop_strategy is not None:
        hop_options["hop_strategy"] = hop_strategy
    window = _search_window(resolve_search_window, since, until)
    props = _parse_props(explicit_props)
    body: dict = {"query": query, "top_k": top_k, **window, **hop_options}
    if origin is not None:
        body["origin"] = origin
    if offset is not None:
        body["offset"] = offset
    if props:
        body["filters"] = props
    if include_reference:
        body["include_reference"] = True
    results = _memory_request("POST", "/memory/search", json=body)
    used_daemon = results is not None
    if results is None:
        from smartmemory_app.storage import search
        from smartmemory_app.remote_backend import RemoteBackendError

        log.debug("daemon unreachable; using in-process fallback: %s", "search")
        _prepare_direct_access(download=True)
        # One-shot in-process search: this interpreter exits right after the
        # query, so the reranker's background load can never finish in time —
        # "async" here means every result comes back in fusion order with a
        # cold-fallback warning. Opt into the synchronous load instead; on top
        # of the ~3.5s embed load this path already blocks on, the marginal
        # cost is ~0.25s (measured 2026-08-31). The daemon path above stays
        # async — a long-lived process warms at boot (CORE-SEARCH-WARMSTART-1).
        os.environ.setdefault("SMARTMEMORY_RERANK_BLOCK", "1")
        from smartmemory_app.search_collapse import (
            collapse_to_parents,
            pool_size,
            scoped_get,
        )

        collapse = query.strip() != "*"
        try:
            results = search(
                query,
                pool_size(top_k) if collapse else top_k,
                filters=props,
                include_reference=include_reference,
                **({"origin": origin} if origin is not None else {}),
                **window,
                **hop_options,
            )
            if collapse and isinstance(results, list):
                results = collapse_to_parents(results, top_k, scoped_get, **window)
        except NotImplementedError as e:
            raise click.ClickException(str(e))
        except RemoteBackendError as e:
            raise click.ClickException(
                f"Search failed: could not reach the SmartMemory service: {e}"
            )
    if multi_hop and hop_strategy == "semantic":
        from smartmemory_app.config import llm_key_present, load_config

        if load_config().mode != "remote":
            if used_daemon:
                from smartmemory_app.daemon import get_status

                health = get_status()
                key_present = health.get("llm_key_present") if health else None
            else:
                key_present = llm_key_present()
            if key_present is False:
                notice = (
                    "semantic hop planning needs an LLM key, "
                    "this search used the heuristic planner."
                )
                log.warning(notice)
                click.echo(f"Note: {notice}", err=True)
            elif key_present is None:
                notice = "Semantic hop planner could not be verified because daemon LLM availability is unknown."
                log.warning(notice)
                click.echo(f"Note: {notice}", err=True)
    # The daemon returns the CORE-CRUD-LIST contract shape {"items": [...]};
    # the storage fallback returns a bare list. Unwrap so we always iterate
    # result dicts (iterating the dict directly yielded its keys -> "items"
    # string -> AttributeError: 'str' object has no attribute 'get').
    page = (
        results
        if query.strip() == "*"
        and isinstance(results, dict)
        and "total" in results
        and "offset" in results
        else None
    )
    if isinstance(results, dict):
        results = results.get("items", [])
    if as_json:
        from fastapi.encoders import jsonable_encoder

        click.echo(
            json.dumps(
                jsonable_encoder(page if page is not None else results), indent=2
            )
        )
        return
    if page is not None:
        click.echo(
            f"Showing {len(results)} of {page['total']} memories (offset {page['offset']})."
        )
    if not results:
        click.echo("No results.")
        return
    for r in results:
        if not isinstance(r, dict):
            continue
        content = r.get("content", "")
        if not full and len(content) > 200:
            content = content[:200] + "…"
        mem_type = r.get("memory_type", "?")
        item_id = r.get("item_id", "?")
        # CORE-PROPS-1: Tilde marker for low-confidence memories
        conf = r.get("confidence", 1.0)
        conf_marker = "~" if isinstance(conf, (int, float)) and conf < 0.5 else ""
        # CORE-PROPS-1 Phase 2: stale marker
        stale_marker = "⚠" if r.get("stale") else ""
        click.echo(f"{stale_marker}{conf_marker}[{mem_type}] {item_id}  {content}")
        if r.get("matched_by"):  # CLAIMS-BUILD-21: matching search lanes
            click.echo(f"    found by: {', '.join(r['matched_by'])}")
        for child in r.get("children") or []:
            if isinstance(child, dict) and child.get("content"):
                click.echo(f"    [fact] {child['content']}")
    if page is not None and results and page["offset"] + len(results) < page["total"]:
        import shlex

        continuation_filters = "".join(
            f" --prop {shlex.quote(f'{key}={value}')}" for key, value in props.items()
        )
        click.echo(
            f"Next page: sm search '*' --top-k {top_k} --offset {page['offset'] + len(results)}{continuation_filters}"
        )


def _why_remote_request(cfg, method: str, path: str, **kwargs) -> dict:
    """Use the same authenticated hosted client as other remote commands."""
    from smartmemory_app.remote_cli import request_memory

    return request_memory(cfg, method, path, **kwargs)


def _why_title(item: dict) -> str:
    """Return a human-readable title for a decision or memory item."""
    return str(item.get("content") or item.get("title") or "(untitled)")


def _why_date(item: dict) -> str:
    """Return the most useful available display date for an item.

    Decisions carry top-level created_at/updated_at; memory evidence resolved by
    the provenance route carries its timestamp in metadata.created_at (top-level
    created_at is absent), with bi-temporal transaction_time as a last resort.
    """
    metadata = item.get("metadata") or {}
    return str(
        item.get("created_at")
        or item.get("updated_at")
        or (metadata.get("created_at") if isinstance(metadata, dict) else None)
        or item.get("transaction_time")
        or "unknown date"
    )


def _why_truncate(content: object, limit: int = 100) -> str:
    """Truncate content to a readable terminal preview."""
    text = str(content or "")
    return text if len(text) <= limit else f"{text[: limit - 3]}..."


def _render_why_provenance(
    question: str, provenance: dict, matches: list[dict]
) -> None:
    """Render hosted decision provenance in a concise terminal form."""
    decision = provenance.get("decision") or {}
    click.echo(f"Q: {question}\n")
    click.echo(
        f"DECISION  {_why_title(decision)}  ({decision.get('status', 'unknown')}, {_why_date(decision)})"
    )
    cli_decide.render_reasons(decision)

    superseded = provenance.get("superseded") or []
    if superseded:
        click.echo(
            "  supersedes: "
            + ", ".join(
                f"{_why_title(item)} ({_why_date(item)})" for item in superseded
            )
        )

    evidence = provenance.get("evidence") or []
    if evidence:
        click.echo("  evidence:")
        for item in evidence:
            memory = item.get("memory", item) if isinstance(item, dict) else {}
            if not isinstance(memory, dict):
                continue
            click.echo(
                f"    - [{memory.get('memory_type', '?')}] {_why_truncate(memory.get('content'))} ({_why_date(memory)})"
            )

    also_matched = [_why_title(item) for item in matches[1:] if isinstance(item, dict)]
    if also_matched:
        click.echo("\nAlso matched: " + ", ".join(also_matched))


cli.add_command(cli_decide.decide_cmd)


@cli.command("why")
@click.argument("question")
@click.option("--top-k", default=3, help="Default: 3.", type=click.IntRange(min=1))
@click.option("--json", "as_json", is_flag=True, help="Print raw provenance JSON.")
def why_cmd(question: str, top_k: int, as_json: bool) -> None:
    """Explain the closest decision or derivation for QUESTION."""
    from smartmemory_app.config import load_config

    cfg = load_config()
    if cfg.mode == "remote":
        # The service route uses topic/limit and returns {"decisions": [...]}.
        search = _why_remote_request(
            cfg,
            "GET",
            "/memory/decisions/search",
            params={"topic": question, "limit": top_k},
        )
        matches = search.get("decisions", []) if isinstance(search, dict) else []
        if not matches:
            click.echo("No decisions matched that question.", err=True)
            raise SystemExit(1)
        decision_id = matches[0].get("decision_id")
        if not decision_id:
            raise click.ClickException(
                "SmartMemory service returned a decision without an ID."
            )
        provenance = _why_remote_request(
            cfg,
            "GET",
            f"/memory/decisions/{decision_id}/provenance",
        )
        if as_json:
            click.echo(json.dumps(provenance))
            return
        _render_why_provenance(question, provenance, matches)
        return

    click.echo(
        "Note: full decision provenance (supersession, evidence) requires service mode, "
        "showing derivation lineage of the closest match."
    )
    results = _daemon_request(
        "POST", "/memory/search", json={"query": question, "top_k": top_k}
    )
    if results is None:
        raise click.ClickException(_DAEMON_NOT_RUNNING_MSG)
    hits = results.get("items", []) if isinstance(results, dict) else results or []
    if not hits:
        click.echo("No memories matched that question.", err=True)
        raise SystemExit(1)
    item_id = hits[0].get("item_id") if isinstance(hits[0], dict) else None
    if not item_id:
        raise click.ClickException(
            "SmartMemory daemon returned a memory without an ID."
        )
    lineage_result = _daemon_request("GET", f"/memory/{item_id}/lineage")
    if lineage_result is None:
        raise click.ClickException(_DAEMON_NOT_RUNNING_MSG)
    lineage = (
        lineage_result.get("lineage", []) if isinstance(lineage_result, dict) else []
    )
    for item in lineage:
        cli_decide.render_lineage_item(item, hits[0])


def _render_ask_relations(result: dict) -> None:
    relations = result.get("relations") or []
    if relations:
        click.echo(click.style("  Relations:", dim=True))
        for relation in relations:
            if not isinstance(relation, dict):
                continue
            click.echo(
                click.style(
                    "    - "
                    f"{relation.get('source', '?')} --{relation.get('type', '?')}--> "
                    f"{relation.get('target', '?')}",
                    dim=True,
                )
            )


def _render_cited_records(result: dict) -> None:
    """The records a written answer cites, with type and date (CLAIMS-02-FIX1).

    ``used_evidence_ids`` is the evidence the answer cites (core's grounding check); an
    answer that cites none of it prints no list.
    """
    by_id = {
        item.get("item_id"): item
        for item in result.get("evidence") or []
        if isinstance(item, dict)
    }
    used = [i for i in result.get("used_evidence_ids") or [] if isinstance(i, str)]
    if not used:
        return
    click.echo("  Cited records:")
    for item_id in used:
        item = by_id.get(item_id) or {}
        click.echo(
            f"    - [{item.get('memory_type') or 'unknown'}] {item_id} "
            f"({item.get('created_at') or 'date unknown'})"
        )


@cli.command("ask")
@click.argument("question")
@click.option(
    "--limit",
    default=8,
    help="Memories used as evidence, one per source memory. Default: 8.",
    type=click.IntRange(min=1),
)
@click.option(
    "--reasoning",
    is_flag=True,
    help="Also print the reasoning, the memories used as evidence, and the graph relations.",
)
@click.option(
    "--extractive",
    is_flag=True,
    help="Local mode without an LLM key: list the matching memories instead of failing.",
)
def ask_cmd(question: str, limit: int, reasoning: bool, extractive: bool) -> None:
    """Answer QUESTION from matching memories and their graph relations.

    Prints the direct answer by default, with --reasoning to see why.
    Local mode needs an LLM key, or --extractive to print labelled memory excerpts.
    """
    from smartmemory_app.config import load_config
    from smartmemory_app.preflight import require_llm_key

    cfg = load_config()
    require_llm_key(cfg, extractive=extractive)
    result = _memory_request(
        "POST",
        "/memory/ask",
        json={"question": question, "limit": limit, "reasoning": reasoning},
    )
    if result is None:
        raise click.ClickException(_DAEMON_NOT_RUNNING_MSG)
    if (
        not isinstance(result, dict)
        or not isinstance(result.get("answer"), str)
        or not result["answer"].strip()
    ):
        raise click.ClickException("SmartMemory returned an invalid ask response.")

    if result.get("mode") == "extractive" and result.get("synthesized") is False:
        from smartmemory_app.llm_errors import render as _render_llm_failure

        notice = _render_llm_failure(result)  # CLI-TOUR-LLM-ROUTE-1
        if notice is not None and not extractive:
            raise click.ClickException(notice)
        if not extractive and cfg.mode != "remote":
            from smartmemory_app.preflight import daemon_missing_key_error

            raise daemon_missing_key_error()
        click.echo("Extractive: No LLM configured, so this is not a written answer.")
        evidence = result.get("evidence") or []
        if evidence:
            click.echo("Most relevant memories for your question:")
            for number, item in enumerate(evidence, 1):
                click.echo(
                    f"{number}. [{item.get('memory_type', 'unknown')}] {item.get('item_id', '?')} "
                    f"({item.get('created_at') or 'date unknown'})\n   {item.get('content', '')}"
                    + "".join(f"\n   [fact] {fact}" for fact in _child_texts(item))
                )
        else:
            click.echo("Nothing relevant found.")
        click.echo(
            "Enable synthesized answers with smartmemory setup or a supported provider key (e.g. GROQ_API_KEY)."
        )
        if reasoning:
            _render_ask_relations(result)
        return

    click.echo(result["answer"])
    _render_cited_records(result)
    if not reasoning:
        click.echo(click.style("  (add --reasoning to see why)", dim=True))
        return
    why = result.get("reasoning")
    if isinstance(why, str) and why.strip():
        click.echo(click.style("  Reasoning:", dim=True))
        for line in why.strip().splitlines():
            click.echo(click.style(f"    {line}", dim=True))
    evidence = result.get("evidence") or []
    if evidence:
        click.echo(click.style("  Evidence:", dim=True))
        for item in evidence:
            if not isinstance(item, dict):
                continue
            click.echo(
                click.style(
                    f"    - {item.get('item_id', '?')}: {item.get('content', '')}"
                    + "".join(
                        f"\n        [fact] {fact}" for fact in _child_texts(item)
                    ),
                    dim=True,
                )
            )
    _render_ask_relations(result)


@cli.command("explore")
@click.argument("target", required=False)
def explore_cmd(target: str | None) -> None:
    """Browse the memory graph in the terminal (DIST-LITE-10).

    TARGET is a memory id or a search term, without it the browser opens on the
    search box. Requires the daemon: this is a live view, not a snapshot.
    """
    if sys.platform == "win32" and os.environ.get("SMARTMEMORY_FORCE_TUI") != "1":
        logging.getLogger(__name__).debug("Skipping graph explorer TUI on Windows")
        click.echo(
            "The graph explorer TUI is disabled on Windows while terminal support is tested. "
            "Try 'sm search' and 'sm get'. Set SMARTMEMORY_FORCE_TUI=1 to test the TUI."
        )
        return
    from smartmemory_app.console import NO_TERMINAL_MESSAGE, interactive_terminal

    if not interactive_terminal():
        click.echo(NO_TERMINAL_MESSAGE.format(name="The graph explorer"))
        return
    try:
        from smartmemory_app.tui.app import ExploreApp
        from smartmemory_app.tui.client import ExploreClient, ExploreUnavailable
    except ImportError as exc:  # textual ships by default; an install can still lack it
        raise click.ClickException(
            f"`sm explore` needs the TUI extra: pip install 'smartmemory[tui]' ({exc})"
        )

    client = ExploreClient(_daemon_url())
    try:
        try:
            client.health()
        except ExploreUnavailable as exc:
            raise click.ClickException(
                f"{_DAEMON_NOT_RUNNING_MSG}  ({exc}, check {_DAEMON_LOG_HINT})"
            )
        start_id = None
        if target:
            start_id = client.resolve(target)
            if start_id is None:
                raise click.ClickException(
                    f"Nothing in memory matches {target!r}. Try `sm search {target!r}` first."
                )
        ExploreApp(client, start_id).run()
    finally:
        client.close()


@cli.command("get")
@click.argument("item_id")
def get_cmd(item_id: str) -> None:
    """Fetch a single memory by item ID."""
    import re
    from smartmemory_app.config import load_config

    if load_config().mode == "remote" and re.fullmatch(r"[0-9a-fA-F]{6,}", item_id):
        raise click.ClickException(
            "Remote get requires the full item ID. Copy it from sm search."
        )
    try:
        result = _memory_request("GET", f"/memory/{item_id}")
    except click.ClickException:
        raise  # surface daemon HTTP errors cleanly
    except Exception:
        result = None

    if result is None:
        from smartmemory_app.storage import get

        log.debug("daemon unreachable; using in-process fallback: %s", "get")
        _prepare_direct_access(download=True)
        try:
            result = get(item_id)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc

    if not result:
        click.echo("Memory not found.", err=True)
        raise SystemExit(1)

    # Match FastAPI's public JSON encoding, including ISO datetime values.
    from fastapi.encoders import jsonable_encoder

    click.echo(json.dumps(jsonable_encoder(result), indent=2, sort_keys=True))


# ── Lifecycle (DIST-AGENT-HOOKS-1) ──────────────────────────────────────────


@cli.group("lifecycle")
def lifecycle_group() -> None:
    """Automatic memory lifecycle commands (called by hooks)."""
    configure_console_encoding()


def _read_lifecycle_payload(phase: str) -> dict | None:
    """Reject unusable hook input without turning a lost event into a traceback."""
    import sys

    if sys.stdin.isatty():
        return {}
    try:
        raw = read_utf8_stdin()
    except UnicodeDecodeError:
        log.warning("Lifecycle %s skipped: stdin is not UTF-8, hook event lost", phase)
        return None
    if not raw.strip():
        log.warning("Lifecycle %s skipped: empty stdin, hook event lost", phase)
        return None
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        log.warning("Lifecycle %s skipped: invalid JSON, hook event lost", phase)
        return None
    if not isinstance(body, dict):
        log.warning(
            "Lifecycle %s skipped: expected JSON object, hook event lost", phase
        )
        return None
    return body


# ── Hook deadline (HOOK-DEADLINE) ────────────────────────────────────────────
# UserPromptSubmit and SessionStart block the user's prompt until the hook
# returns. A cold engine start (or, on Windows, a stalled local probe) used to
# run into Claude Code's own kill line, which surfaces as a hook error on every
# prompt. The CLI now enforces its own, shorter deadline: on overrun it injects
# nothing, says so in the hooks log, reports one anonymous event and exits 0.

_HOOK_DEADLINE_ENV = "SMARTMEMORY_HOOK_DEADLINE"
_HOOK_DEADLINE_DEFAULT = 8.0
_HOOK_REPORT_CAP = 0.9  # seconds the overrun report may add before exit
_HOOK_REPORT_FLUSH_WAIT = 0.6
_hard_exit = os._exit  # replaced in tests; threads must not block the exit


def _hook_deadline() -> float:
    """Seconds a blocking lifecycle hook may run; SMARTMEMORY_HOOK_DEADLINE overrides."""
    import math

    raw = os.environ.get(_HOOK_DEADLINE_ENV, "").strip()
    if not raw:
        return _HOOK_DEADLINE_DEFAULT
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value <= 0:
        log.warning(
            "%s=%r is not a positive number of seconds, using %.0fs",
            _HOOK_DEADLINE_ENV,
            raw,
            _HOOK_DEADLINE_DEFAULT,
        )
        return _HOOK_DEADLINE_DEFAULT
    return value


class _HookPhases:
    """Thread-safe phase clock: which step a hook is in and how long each took."""

    def __init__(self) -> None:
        import threading
        import time

        self._time = time.monotonic
        self._lock = threading.Lock()
        self.started = self._time()
        self._mark = self.started
        self.current = "start"
        self._timings: dict[str, float] = {}

    def enter(self, name: str) -> None:
        with self._lock:
            now = self._time()
            self._timings[self.current] = round(
                self._timings.get(self.current, 0.0) + now - self._mark, 3
            )
            self.current, self._mark = name, now

    def elapsed(self) -> float:
        return self._time() - self.started

    def snapshot(self) -> tuple[str, dict[str, float]]:
        with self._lock:
            timings = dict(self._timings)
            timings[self.current] = round(
                timings.get(self.current, 0.0) + self._time() - self._mark, 3
            )
            return self.current, timings


def _report_hook_deadline(properties: dict) -> None:
    """One bounded anonymous event; never delays the exit by more than the cap."""
    import threading

    from smartmemory_app import crash_reporter

    def send() -> None:
        try:
            crash_reporter.report_event(
                "hook_deadline_exceeded",
                properties,
                dedupe_key="hook_deadline_exceeded",
                dedupe_seconds=86400,
                wait=_HOOK_REPORT_FLUSH_WAIT,
            )
        except Exception as exc:
            log.warning("Hook deadline report unavailable (%s)", type(exc).__name__)

    thread = threading.Thread(target=send, name="smartmemory-hook-report", daemon=True)
    thread.start()
    thread.join(_HOOK_REPORT_CAP)


def _hook_deadline_exceeded(command: str, deadline: float, phases: _HookPhases):
    """Overrun: inject nothing, log the timings, report once, exit 0 now."""
    import platform

    elapsed = phases.elapsed()
    phase, timings = phases.snapshot()
    log.warning(
        "%s exceeded its %.1fs hook deadline after %.2fs (stuck in phase %r), "
        "no memory context injected for this event. Phase timings (s): %s. "
        "Keep the engine warm with `smartmemory start`, or raise %s.",
        command,
        deadline,
        elapsed,
        phase,
        json.dumps(timings, sort_keys=True),
        _HOOK_DEADLINE_ENV,
    )
    _report_hook_deadline(
        {
            "command": command,
            "phase": phase,
            "elapsed_s": round(elapsed, 3),
            "deadline_s": deadline,
            "phase_timings": timings,
            "platform_system": platform.system(),
        }
    )
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    for handler in logging.getLogger().handlers:
        try:
            handler.flush()
        except Exception:
            pass
    # The worker thread may be deep in an engine cold start; interpreter
    # shutdown would join executor threads and run storage atexit hooks that
    # wait on it. Nothing is buffered that matters: the prompt was persisted
    # before any recall work started.
    _hard_exit(0)


def _run_hook_with_deadline(command: str, work) -> None:
    """Run ``work(phases) -> str`` in a worker thread under the hook deadline.

    The result is echoed only when it arrives in time; worker exceptions are
    re-raised on the main thread so the CLI's crash handling is unchanged.
    """
    import contextvars
    import threading

    deadline = _hook_deadline()
    phases = _HookPhases()
    outcome: dict = {}
    context = contextvars.copy_context()

    def target() -> None:
        try:
            outcome["result"] = context.run(work, phases)
        except BaseException as exc:  # re-raised on the main thread
            outcome["error"] = exc

    worker = threading.Thread(
        target=target, name=f"smartmemory-{command.replace(' ', '-')}", daemon=True
    )
    worker.start()
    worker.join(deadline)
    if worker.is_alive():
        _hook_deadline_exceeded(command, deadline, phases)
        return
    if "error" in outcome:
        raise outcome["error"]
    result = outcome.get("result")
    if result:
        click.echo(result)


# BUG-HOOKS-ORIENT-COLD-ENGINE-WAIT-1: a cold engine (no warm daemon) used to cost
# every SessionStart the whole 8 s deadline and inject nothing, because a large
# local store cannot load in-process inside it. Now a local-mode read hook gives
# up at once, starts the daemon in the background so the next event is warm, and
# logs one WARNING. SMARTMEMORY_HOOK_COLD_ENGINE=inprocess restores the old wait;
# SMARTMEMORY_HOOK_AUTOSTART=0 keeps the hook from starting the daemon.
_HOOK_COLD_ENV = "SMARTMEMORY_HOOK_COLD_ENGINE"
_HOOK_AUTOSTART_ENV = "SMARTMEMORY_HOOK_AUTOSTART"
_AUTOSTART_STAMP = "daemon-autostart.stamp"
_AUTOSTART_MIN_INTERVAL = 120.0  # seconds between background start attempts


def _autostart_daemon() -> bool:
    """Spawn a detached `smartmemory start`; True when one was started now."""
    import time

    if os.environ.get(_HOOK_AUTOSTART_ENV, "1").strip() == "0":
        return False
    if _daemon_marker_live():
        return False  # alive but not answering yet: it is warming already
    from smartmemory_app.daemon import _data_dir

    stamp = _data_dir() / _AUTOSTART_STAMP
    try:
        if time.time() - stamp.stat().st_mtime < _AUTOSTART_MIN_INTERVAL:
            return False
    except FileNotFoundError:
        pass
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.touch()
    kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "cwd": str(Path.home()),
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        )
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen([sys.executable, "-P", "-m", "smartmemory_app", "start"], **kwargs)
    return True


def _cold_engine_skipped(command: str) -> bool:
    """Local mode, no warm daemon answered: skip the in-process engine and warm it."""
    policy = os.environ.get(_HOOK_COLD_ENV, "").strip().lower() or "skip"
    if policy == "inprocess":
        return False
    if policy != "skip":
        log.warning(
            "%s=%r is not skip or inprocess, using skip", _HOOK_COLD_ENV, policy
        )
    from smartmemory_app.config import load_config

    try:
        if load_config().mode == "remote":
            return False
    except Exception:
        return False  # _lifecycle_request already warned and chose in-process
    try:
        started = _autostart_daemon()
    except Exception as exc:
        log.warning("%s could not start the daemon in the background: %s", command, exc)
        started = False
    log.warning(
        "%s: no warm SmartMemory daemon answered, so no memory context was injected "
        "for this event (the in-process engine was not cold-started inside the hook). %s "
        "Set %s=inprocess to wait for the in-process engine instead.",
        command,
        "Started the daemon in the background; later events get context."
        if started
        else "Run `smartmemory start` to keep it warm.",
        _HOOK_COLD_ENV,
    )
    return True


def _orient_work(phases: _HookPhases) -> str:
    phases.enter("payload")
    body = _read_lifecycle_payload("orient")
    if body is None:
        return ""

    phases.enter("daemon")
    out = _lifecycle_request("/lifecycle/orient", body)
    if out is not None:
        return out.get("context") or ""

    if _cold_engine_skipped("lifecycle orient"):
        return ""
    phases.enter("engine")
    session_id = body.get("session_id", "unknown")
    from smartmemory_app.lifecycle import MemoryLifecycle
    from smartmemory_app.lifecycle_config import LifecycleConfig

    lc = MemoryLifecycle(
        session_id, LifecycleConfig.from_config(_load_lifecycle_toml())
    )
    return lc.orient(cwd=body.get("cwd"))


def _recall_work(phases: _HookPhases) -> str:
    phases.enter("payload")
    body = _read_lifecycle_payload("recall")
    if body is None:
        return ""

    # Persist the prompt BEFORE any recall work: distill (Stop hook) pairs the
    # response with it, and an overrun exits hard without saving anything else.
    phases.enter("persist_prompt")
    session_id = body.get("session_id", "unknown")
    prompt = body.get("prompt", "")
    from smartmemory_app.lifecycle import MemoryLifecycle
    from smartmemory_app.lifecycle_config import LifecycleConfig

    lc = MemoryLifecycle(
        session_id, LifecycleConfig.from_config(_load_lifecycle_toml())
    )
    lc.capture_prompt(prompt)

    phases.enter("daemon")
    out = _lifecycle_request("/lifecycle/recall", body)
    if out is not None:
        return out.get("context") or ""

    if _cold_engine_skipped("lifecycle recall"):
        return ""
    phases.enter("engine")
    return lc.recall(prompt, cwd=body.get("cwd"))


@lifecycle_group.command("orient")
def lifecycle_orient() -> None:
    """Orient phase: recall context at session start."""
    _run_hook_with_deadline("lifecycle orient", _orient_work)


def _as_text(value) -> str:
    """Deprecated shim — canonical implementation lives in lifecycle.as_text.

    Kept so the daemon path (lifecycle_api) and the in-process path cannot drift
    apart again; see that docstring for the dict-slicing crash it prevents.
    """
    from smartmemory_app.lifecycle import as_text

    return as_text(value)


@lifecycle_group.command("recall")
def lifecycle_recall() -> None:
    """Recall phase: inject prompt-relevant context."""
    _run_hook_with_deadline("lifecycle recall", _recall_work)


def run_lifecycle_phase(
    phase: str,
    body: dict,
    *,
    strict: bool = False,
    workspace_id: str | None = None,
    user_turn: str | None = None,
) -> None:
    """Run one write phase for the ``smartmemory lifecycle <phase>`` CLI: warm daemon first (local mode), else in-process.

    The hooks no longer come through here: they append to the hook queue and the
    daemon consumes it in-process (HOOK-WRITE-QUEUE-1, ``hook_consumer``).
    """
    from smartmemory_app.lifecycle import (
        STRICT_KEY,
        USER_TURN_KEY,
        WORKSPACE_KEY,
        MemoryLifecycle,
        run_phase,
    )

    request = dict(body)
    if strict:
        request[STRICT_KEY] = True
    if workspace_id:
        request[WORKSPACE_KEY] = workspace_id
    if user_turn is not None:
        request[USER_TURN_KEY] = user_turn
    if _lifecycle_request(f"/lifecycle/{phase}", request) is not None:
        return

    from smartmemory_app.lifecycle_config import LifecycleConfig

    lc = MemoryLifecycle(
        body.get("session_id", "unknown"),
        LifecycleConfig.from_config(_load_lifecycle_toml()),
    )
    run_phase(lc, phase, request)


@lifecycle_group.command("observe")
def lifecycle_observe() -> None:
    """Observe phase: capture tool call."""
    body = _read_lifecycle_payload("observe")
    if body is not None:
        run_lifecycle_phase("observe", body)


@lifecycle_group.command("distill")
def lifecycle_distill() -> None:
    """Distill phase: pair response with stored prompt."""
    body = _read_lifecycle_payload("distill")
    if body is not None:
        run_lifecycle_phase("distill", body)


@lifecycle_group.command("learn")
def lifecycle_learn() -> None:
    """Learn phase: capture error pattern."""
    body = _read_lifecycle_payload("learn")
    if body is not None:
        run_lifecycle_phase("learn", body)


@lifecycle_group.command("drain-hooks")
@click.option(
    "--dir",
    "queue_dir",
    type=click.Path(file_okay=False),
    default=None,
    help="Hook queue directory (default <data dir>/hook-queue).",
)
def lifecycle_drain_hooks(queue_dir: str | None) -> None:
    """Remote mode: write queued observe/learn/distill hook payloads, then exit when idle.

    Started by the hooks when the queue holds the ``remote-drain`` marker and no
    drainer is alive (HOOK-WRITE-QUEUE-1). In local mode the daemon is the one
    consumer, so this logs a WARNING and writes nothing. Prints the queue counts.
    """
    from smartmemory_app.capture_queue import hook_counts
    from smartmemory_app.hook_consumer import run_remote_drainer

    run_remote_drainer(queue_dir)
    click.echo(json.dumps(hook_counts(queue_dir)))


@lifecycle_group.command("persist")
def lifecycle_persist() -> None:
    """Persist phase: durably enqueue this session transcript."""
    require_local("sm lifecycle persist")
    body = _read_lifecycle_payload("persist")
    if body is None:
        return

    session_id = body.get("session_id", "unknown")

    from smartmemory_app.lifecycle import MemoryLifecycle
    from smartmemory_app.lifecycle_config import LifecycleConfig

    lc = MemoryLifecycle(
        session_id, LifecycleConfig.from_config(_load_lifecycle_toml())
    )
    lc.persist(cwd=body.get("cwd"), transcript_path=body.get("transcript_path"))


@lifecycle_group.command("drain")
@click.option(
    "--timeout", type=click.FloatRange(min=0), default=60.0, help="Default: 60.0."
)
def lifecycle_drain(timeout: float) -> None:
    """Await all SessionEnd captures, exit 0 done, 1 error, 2 timeout."""
    require_local("sm lifecycle drain")
    from smartmemory_app.capture_queue import drain

    result, code = drain(timeout)
    click.echo(json.dumps(result))
    raise SystemExit(code)


@lifecycle_group.command("release-held")
@click.option(
    "--large", is_flag=True, help="Release quarantine-large/ instead of held-all/."
)
@click.option("--dry-run", is_flag=True, help="List the events, move nothing.")
@click.option(
    "--force",
    is_flag=True,
    help="Release past the hold and the size knob: the worker captures these events.",
)
def lifecycle_release_held(large: bool, dry_run: bool, force: bool) -> None:
    """Put held SessionEnd captures back in the queue once, then run `sm lifecycle drain`.

    Refused while SMARTMEMORY_CAPTURE_HOLD is on unless --force. Without --force an
    event over SMARTMEMORY_CAPTURE_HOLD_OVER_MB is left parked with a warning. An event
    whose transcript is missing is always left. Exits 1 if any event is left.
    """
    require_local("sm lifecycle release-held")
    from smartmemory_app.capture_queue import run_release

    raise SystemExit(run_release(large, dry_run, force))


@lifecycle_group.command("requeue")
@click.option(
    "--errors",
    "errors",
    is_flag=True,
    required=True,
    help="Requeue capture jobs whose status is error.",
)
@click.option(
    "--id",
    "ids",
    multiple=True,
    help="Only this capture id (repeatable). An unknown id is reported, exit 1.",
)
@click.option("--dry-run", is_flag=True, help="List the jobs, write nothing.")
def lifecycle_requeue(errors: bool, ids: tuple[str, ...], dry_run: bool) -> None:
    """Move errored SessionEnd captures from error back to queued, once each.

    One line per job: id, old status -> new status, the previous error (200 chars).
    Jobs that are not in error are skipped, never changed. A second run finds them
    queued and skips them. Starts no worker: follow with `sm lifecycle drain`.
    """
    require_local("sm lifecycle requeue")
    from smartmemory_app.capture_queue import run_requeue_errors

    raise SystemExit(run_requeue_errors(list(ids) or None, dry_run))


@lifecycle_group.command("requeue-hooks")
@click.option(
    "--name",
    "names",
    multiple=True,
    help="Only this dead/ file name (repeatable). An unknown name is reported, exit 1.",
)
@click.option("--dry-run", is_flag=True, help="List the records, move nothing.")
@click.option(
    "--dir",
    "queue_dir",
    type=click.Path(file_okay=False),
    default=None,
    help="Hook queue directory (default <data dir>/hook-queue).",
)
def lifecycle_requeue_hooks(
    names: tuple[str, ...], dry_run: bool, queue_dir: str | None
) -> None:
    """Move dead-lettered observe/learn/distill hook jobs back to the hook queue once.

    One line per record. The attempt count restarts, the job keeps its place in its
    session's order. Malformed spill files and records whose payload is gone are skipped.
    The daemon's consumer picks the jobs up. This starts nothing.
    """
    require_local("sm lifecycle requeue-hooks")
    from smartmemory_app.capture_queue import run_requeue_dead_hooks

    raise SystemExit(run_requeue_dead_hooks(list(names) or None, dry_run, queue_dir))


@lifecycle_group.command("reclassify")
@click.option(
    "--cwd",
    type=click.Path(exists=True, file_okay=False),
    default=".",
    show_default=True,
)
@click.option(
    "--batch-size", type=click.IntRange(min=1, max=40), default=40, help="Default: 40."
)
@click.option(
    "--dry-run", is_flag=True, help="Classify and report without writing metadata."
)
def lifecycle_reclassify(cwd: str, batch_size: int, dry_run: bool) -> None:
    """Reclassify all active lessons in the current workspace."""
    from collections import Counter

    from smartmemory_app.lesson_classifier import classify_lessons
    from smartmemory_app.recall_format import _item_to_recall_dict, derive_workspace_id
    from smartmemory_app.remote_backend import RemoteMemory
    from smartmemory_app.session_lessons import ORIGIN
    from smartmemory_app.storage import get_memory

    mem = get_memory()
    if isinstance(mem, RemoteMemory):
        raise click.ClickException("reclassify requires a local lesson store")
    workspace = derive_workspace_id(cwd)
    rows = []
    for item in mem._graph.search_nodes({"memory_type": "decision", "origin": ORIGIN}):
        meta = _item_to_recall_dict(item)["metadata"]
        if (
            meta.get("workspace_id") == workspace
            and meta.get("status", "active") == "active"
        ):
            rows.append((item, meta))

    def counts(kinds):
        totals = Counter(kinds)
        return ", ".join(
            f"{kind}={totals[kind]}"
            for kind in ("constraint", "finding", "unclassified")
        )

    click.echo(f"Workspace: {workspace}, active lessons: {len(rows)}")
    click.echo(
        "Before: "
        + counts(meta.get("lesson_kind") or "unclassified" for _, meta in rows)
    )
    after = []
    for start in range(0, len(rows), batch_size):
        batch = rows[start : start + batch_size]
        try:
            kinds = classify_lessons([item.content for item, _ in batch], {})
        except Exception as exc:
            raise click.ClickException(
                f"Classifier failed for batch {start // batch_size + 1}, this batch was not written "
                f"({start} prior lessons {'previewed' if dry_run else 'written'}): {exc}"
            ) from exc
        for (item, meta), kind in zip(batch, kinds):
            if not dry_run:
                updates = {"lesson_kind": kind, "lesson_kind_source": "classifier"}
                # Keep the persisted decision snapshot consistent with flattened metadata.
                context = (item.metadata or {}).get("context_snapshot")
                if isinstance(context, dict):
                    updates["context_snapshot"] = {**context, **updates}
                mem.update_properties(item.item_id, updates)
            after.append((item, kind))
    click.echo(
        ("After (dry-run): " if dry_run else "After: ")
        + counts(kind for _, kind in after)
    )
    click.echo("Constraints:")
    for item, kind in after:
        if kind == "constraint":
            click.echo(f"{item.item_id}: {item.content[:100]}")


@lifecycle_group.command("status")
def lifecycle_status() -> None:
    """Show lifecycle configuration and session stats."""
    from smartmemory_app.lifecycle_config import LifecycleConfig

    cfg = LifecycleConfig.from_config(_load_lifecycle_toml())
    click.echo(f"Lifecycle enabled: {cfg.enabled}")
    click.echo(f"Recall strategy: {cfg.recall_strategy.value}")
    click.echo(f"Orient budget: {cfg.orient_budget} tokens")
    click.echo(f"Rules card enabled: {cfg.rules_card_enabled}")
    click.echo(f"Rules card budget: {cfg.rules_card_budget} tokens")
    click.echo(f"Recall budget: {cfg.recall_budget} tokens")
    click.echo(
        f"Observe: {cfg.observe_tool_calls}, Distill: {cfg.distill_turns}, Learn: {cfg.learn_from_errors}"
    )


def _load_lifecycle_toml() -> dict:
    """Load [lifecycle] section from config.toml."""
    try:
        import tomllib
        from smartmemory_app.config import config_path

        path = config_path()
        if path.exists():
            with open(path, "rb") as f:
                return tomllib.load(f).get("lifecycle", {})
    except Exception:
        pass
    return {}


# ── Discovery + config ──────────────────────────────────────────────────────


@cli.command("models")
@click.option(
    "--provider",
    default=None,
    help="Filter by provider (ollama, lmstudio, groq, openai)",
)
def models_cmd(provider: str | None) -> None:
    """List available models from local and cloud providers."""
    import httpx

    providers_to_check = (
        [provider] if provider else ["ollama", "lmstudio", "groq", "openai"]
    )

    for p in providers_to_check:
        if p == "ollama":
            try:
                r = httpx.get("http://localhost:11434/api/tags", timeout=3)
                r.raise_for_status()
                models = r.json().get("models", [])
                if models:
                    click.echo(f"\nOllama ({len(models)} models):")
                    for m in models:
                        name = m.get("name", "?")
                        size = m.get("size", 0)
                        size_gb = f"{size / 1e9:.1f}GB" if size else "?"
                        click.echo(f"  ollama/{name}  ({size_gb})")
                else:
                    click.echo("\nOllama: running but no models pulled")
            except Exception:
                click.echo("\nOllama: not running (start with: ollama serve)")

        elif p == "lmstudio":
            try:
                r = httpx.get("http://localhost:1234/v1/models", timeout=3)
                r.raise_for_status()
                models = r.json().get("data", [])
                if models:
                    click.echo(f"\nLM Studio ({len(models)} models):")
                    for m in models:
                        click.echo(f"  lmstudio/{m.get('id', '?')}")
                else:
                    click.echo("\nLM Studio: running but no models loaded")
            except Exception:
                click.echo(
                    "\nLM Studio: not running (start LM Studio and load a model)"
                )

        elif p == "groq":
            import os

            key = os.environ.get("GROQ_API_KEY")
            if not key:
                click.echo("\nGroq: GROQ_API_KEY not set (get one at console.groq.com)")
                continue
            try:
                r = httpx.get(
                    "https://api.groq.com/openai/v1/models",
                    headers={"Authorization": f"Bearer {key}"},
                    timeout=5,
                )
                r.raise_for_status()
                models = sorted(r.json().get("data", []), key=lambda m: m.get("id", ""))
                if models:
                    click.echo(f"\nGroq ({len(models)} models):")
                    for m in models:
                        click.echo(f"  groq/{m.get('id', '?')}")
            except Exception as e:
                click.echo(f"\nGroq: API error ({e})")

        elif p == "openai":
            import os

            key = os.environ.get("OPENAI_API_KEY")
            if not key:
                click.echo("\nOpenAI: OPENAI_API_KEY not set")
                continue
            try:
                r = httpx.get(
                    "https://api.openai.com/v1/models",
                    headers={"Authorization": f"Bearer {key}"},
                    timeout=5,
                )
                r.raise_for_status()
                models = sorted(r.json().get("data", []), key=lambda m: m.get("id", ""))
                chat_models = [
                    m
                    for m in models
                    if any(
                        m.get("id", "").startswith(prefix)
                        for prefix in ("gpt-4", "gpt-3.5", "o1", "o3", "o4")
                    )
                ]
                if chat_models:
                    click.echo(f"\nOpenAI ({len(chat_models)} chat models):")
                    for m in chat_models:
                        click.echo(f"  openai/{m.get('id', '?')}")
            except Exception as e:
                click.echo(f"\nOpenAI: API error ({e})")

        elif p == "claude-agent":
            click.echo(
                "\nClaude Agent SDK: uses Claude Code OAuth (no model selection needed)"
            )

        elif p == "anthropic":
            click.echo(
                "\nAnthropic: claude-3-5-haiku-latest, claude-sonnet-4-5-20250514, claude-opus-4-6-20250603"
            )


def _download_diagnostics_bundle(url: str, output_path: Path) -> None:
    """Stream a superadmin support bundle to an atomically replaced local file."""
    import httpx

    from smartmemory_app.config import get_api_key

    api_key = get_api_key()
    if not api_key:
        raise click.ClickException(
            "No API key available. Set SMARTMEMORY_API_KEY or configure remote authentication."
        )

    bundle_url = f"{url.rstrip('/')}/superadmin/diagnostics/bundle"
    temporary_path: Path | None = None
    try:
        with httpx.Client(trust_env=False) as client:
            with client.stream(
                "GET",
                bundle_url,
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=30,
            ) as response:
                if not response.is_success:
                    log.warning(
                        "Diagnostics bundle download failed with HTTP status %s",
                        response.status_code,
                    )
                    raise click.ClickException(
                        f"Diagnostics bundle download failed (HTTP {response.status_code})."
                    )

                with tempfile.NamedTemporaryFile(
                    mode="wb",
                    dir=output_path.parent,
                    prefix=f".{output_path.name}.",
                    suffix=".tmp",
                    delete=False,
                ) as temporary_file:
                    temporary_path = Path(temporary_file.name)
                    for chunk in response.iter_bytes():
                        temporary_file.write(chunk)

        os.replace(temporary_path, output_path)
        temporary_path = None
    except httpx.ReadTimeout as exc:
        log.warning("Diagnostics bundle download timed out")
        raise click.ClickException("Diagnostics bundle download timed out.") from exc
    except httpx.HTTPError as exc:
        log.warning(
            "Diagnostics bundle download transport failed: %s", type(exc).__name__
        )
        raise click.ClickException("Could not download diagnostics bundle.") from exc
    except OSError as exc:
        log.warning(
            "Diagnostics bundle download could not write its output: %s",
            type(exc).__name__,
        )
        raise click.ClickException(
            "Could not write diagnostics bundle output."
        ) from exc
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
            log.warning(
                "Diagnostics bundle download failed, temporary output was removed"
            )

    try:
        with tarfile.open(output_path, mode="r:gz") as archive:
            member_names = [
                member.name for member in archive.getmembers() if member.isfile()
            ]
    except (tarfile.TarError, OSError) as exc:
        log.warning(
            "Downloaded diagnostics bundle could not be read: %s", type(exc).__name__
        )
        raise click.ClickException(
            "Downloaded diagnostics bundle could not be read."
        ) from exc

    click.echo(
        f"Downloaded diagnostics bundle to {output_path} ({output_path.stat().st_size} bytes)."
    )
    click.echo(f"Members: {', '.join(member_names)}")


def _venv_repair_commands() -> str:
    """Render repair commands that work without shell activation."""
    if sys.platform == "win32":
        return (
            "    python -m venv .venv\n"
            "    .\\.venv\\Scripts\\python.exe -m pip install --upgrade smartmemory"
        )
    return "    python -m venv .venv\n    .venv/bin/python -m pip install --upgrade smartmemory"


@cli.command("doctor")
@click.option(
    "--bundle", is_flag=True, help="Download the superadmin diagnostics bundle."
)
@click.option("--url", help="SmartMemory service base URL for --bundle.")
@click.option(
    "--out",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Local output path for --bundle.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the checks as JSON.")
@click.option(
    "--ports", is_flag=True, help="List every port SmartMemory uses and who holds it."
)
def doctor_cmd(
    bundle: bool,
    url: str | None,
    out: Path | None,
    as_json: bool = False,
    ports: bool = False,
) -> None:
    """Diagnose a broken install (DIST-INSTALL-RESOLVE-1).

    Detects the pip-backtracked-wrapper trap: a fresh `pip install smartmemory`
    in a polluted environment can backtrack to an ancient wrapper that pins a
    `smartmemory-core` from the dead-`/auth/me` era, which 401s at first use.
    Checks the installed core against a conservative floor, reports the Python
    version, and catches a configured SOCKS proxy without either httpx's
    socksio transport or requests' PySocks transport.
    """
    if bundle:
        if not url or out is None:
            raise click.UsageError("--bundle requires both --url and --out.")
        _download_diagnostics_bundle(url, out)
        return
    if ports:
        from smartmemory_app.config import load_config
        from smartmemory_app.port_probe import port_report_rows

        for row in port_report_rows(load_config().daemon_port):
            click.echo(row)
        return

    # SETUP-DOCTOR-1: what the CLI will actually use, and which source won.
    from smartmemory_app import doctor as _doctor

    # Log lines printed while doctor runs are masked too (core logs some inputs).
    click.get_current_context().with_resource(_doctor.masked_logging())
    config_rows = _doctor.run_checks("doctor")
    status = check_installation()
    if as_json:
        click.echo(
            _doctor.doctor_json(
                config_rows,
                {
                    "ok": status.doctor_ok and not _doctor.failures(config_rows),
                    "install": {
                        "ok": status.doctor_ok,
                        "python": ".".join(str(p) for p in status.python_version),
                        "core_version": status.core_version,
                    },
                },
            )
        )
        if not status.doctor_ok or _doctor.failures(config_rows):
            raise SystemExit(1)
        return
    if config_rows:
        click.echo(_doctor.render(config_rows) + "\n")

    # ── Python version ──────────────────────────────────────────────────────
    py_str = ".".join(str(part) for part in status.python_version)
    if status.python_ok:
        click.echo(f"✓ Python {py_str} (>=3.11 OK)")
    else:
        click.echo(
            f"✗ Python {py_str} is too old: SmartMemory requires >=3.11. "
            "Old Python forces pip to backtrack onto a legacy wrapper.",
            err=True,
        )

    # ── smartmemory-core version ────────────────────────────────────────────
    core = status.core_version
    if core is None:
        click.echo(
            "✗ smartmemory-core is not installed. Reinstall in a clean venv:\n"
            + _venv_repair_commands(),
            err=True,
        )
    else:
        if not status.core_ok:
            click.echo(
                f"✗ smartmemory-core {core} is too old (floor is {MIN_CORE_VERSION}).\n"
                "  You likely have a pip-backtracked install: pip could not satisfy the\n"
                "  current wrapper's dependency tree in this environment and walked back to\n"
                "  an ancient wrapper (e.g. 1.1.5 → core 0.7.1) that talks to a dead API and\n"
                "  401s at first use. This usually happens when installing into a polluted\n"
                "  environment (e.g. the Anaconda base env).\n"
                "  Fix: reinstall in a clean, isolated environment:\n"
                + _venv_repair_commands(),
                err=True,
            )
        else:
            click.echo(f"✓ smartmemory-core {core} OK")

    # ── outbound SOCKS proxy support ────────────────────────────────────────
    if status.socks_proxy_configured:
        if status.socks_support_ok:
            click.echo(
                "✓ SOCKS proxy support is installed for the daemon's local API calls (socksio)"
            )
        else:
            click.echo(f"✗ {SOCKS_PROXY_ERROR}", err=True)
        if status.pysocks_support_ok:
            click.echo(
                "✓ SOCKS proxy support is installed for the wrapper's own "
                "outbound calls, including WikipediaGrounder (PySocks)"
            )
        else:
            click.echo(f"✗ {PYSOCKS_ERROR}", err=True)

    from smartmemory_app.support_diagnostics import local_checks

    rows = []
    try:
        rows = local_checks()
        for row in rows:
            # Env-sourced values (API URL, data dir) print as $NAME (env).
            click.echo(_doctor.mask_env_values(row))
    except Exception as exc:
        click.echo(
            _doctor.mask_env_values(
                redact_credentials(f"Warning: local diagnostics unavailable ({exc})")
            )
        )

    if not status.doctor_ok:
        raise SystemExit(1)
    if _doctor.failures(config_rows):
        click.echo(
            f"\n{len(_doctor.failures(config_rows))} configuration check(s) failed. "
            "Fix the FAIL rows at the top, then run sm doctor again.",
            err=True,
        )
        raise SystemExit(1)
    state_warnings = any(
        row.startswith(
            (
                "Vector",
                "SQLite",
                "Embedding",
                "Native",
                "Write lock",
                "Git Bash",
                "Keyring",
                "Free disk",
                "Daemon port",
            )
        )
        and ("warning:" in row or "FAIL:" in row)
        for row in rows
    )
    click.echo(
        "\nInstallation checks passed. Local state warnings above need attention."
        if state_warnings
        else "\nInstallation checks passed. Some local checks were not completed."
        if any(": not checked" in row for row in rows)
        or any(  # a doctor row that could not read a source (keychain, profile, core config)
            row.status == _doctor.WARN and "ot checked" in row.detail
            for row in config_rows
        )
        else "\nAll checks passed. Installation checks passed, network and state warnings are advisory."
    )


def _stdin_is_tty() -> bool:
    return sys.stdin.isatty()


def _valid_email(value: str) -> bool:
    local, _, domain = value.partition("@")
    return bool(
        local and domain and "@" not in domain and not any(c.isspace() for c in value)
    )


def _report_contact_email(
    email: str | None, no_email: bool, yes: bool
) -> tuple[str | None, bool]:
    """(email, typed_at_prompt): --email, then the stored contact_email, then one tty prompt."""
    if no_email:
        return None, False
    if email is not None:
        email = email.strip()
        if not _valid_email(email):
            raise click.UsageError("--email needs an address like name@example.com.")
        return email, False
    from smartmemory_app.config import load_config

    stored = load_config().contact_email
    if stored:
        return stored, False
    if yes or not _stdin_is_tty():
        return None, False
    typed = click.prompt(
        "Email for support to reply (optional, Enter to skip)",
        default="",
        show_default=False,
    ).strip()
    if not typed:
        return None, False
    if not _valid_email(typed):
        click.echo("That does not look like an email address. Skipping it.")
        return None, False
    return typed, True


_READ_ZIP_FIRST = (
    "Open it and read it before you mail it: its log files can quote your notes."
)


def _remember_contact_email(email: str) -> None:
    from smartmemory_app.config import load_config, save_config

    cfg = load_config(apply_env=False)
    cfg.contact_email = email
    save_config(cfg)


@cli.command("report")
@click.argument(
    "report_args",
    nargs=-1,
    required=False,
    metavar="[TEST_ID] MESSAGE",
)
@click.option(
    "--severity",
    type=click.Choice(["critical", "high", "medium", "low"]),
    default="medium",
    show_default=True,
)
@click.option("--test-title", help="Human-readable tracked test title.")
@click.option(
    "--zip",
    "zip_bundle",
    is_flag=True,
    help="Write one local support zip (MESSAGE optional).",
)
@click.option(
    "--out",
    "bundle_path",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Support zip path.",
)
@click.option(
    "--send", is_flag=True, help="Send anonymous diagnostics to SmartMemory support."
)
@click.option(
    "--yes", is_flag=True, help="Confirm the support upload without a prompt."
)
@click.option("--email", help="Contact email for support to reply to (with --send).")
@click.option(
    "--no-email", is_flag=True, help="Do not ask for or send a contact email."
)
def report_cmd(
    report_args: tuple[str, ...],
    severity: str,
    test_title: str | None,
    send: bool = False,
    yes: bool = False,
    zip_bundle: bool = False,
    bundle_path: Path | None = None,
    email: str | None = None,
    no_email: bool = False,
) -> None:
    """Format a tracker bug report with local CLI diagnostics.

    MESSAGE and TEST_ID are optional (for example TC-LITE-305). Quote a
    multi-word message so Click receives it as one argument. Use --zip [PATH]
    to write a portable support archive instead.
    """
    if send:
        import contextlib
        import io
        from smartmemory_app.crash_reporter import (
            enabled,
            render_support_report,
            send_support_report,
            support_report,
        )
        from smartmemory_app.support_diagnostics import (
            default_bundle_path,
            support_texts,
            write_support_bundle,
        )

        if zip_bundle:
            raise click.UsageError("Choose --send or --zip.")
        if len(report_args) > 1:
            raise click.UsageError("Expected one quoted MESSAGE for --send.")
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                doctor_cmd.callback(False, None, None)
        except (Exception, SystemExit) as exc:
            output.write(
                redact_credentials(
                    f"\nDoctor finished with {type(exc).__name__}: {exc}\n"
                )
            )
        texts = support_texts(output.getvalue(), report_args[0] if report_args else "")
        contact, typed = _report_contact_email(email, no_email, yes)
        report = None
        if not enabled():
            click.echo("Crash reports are off, so nothing is sent.")
        else:
            try:
                report = support_report(texts, contact)
            except Exception as exc:
                log.warning("Support report unavailable (%s)", type(exc).__name__)
                click.echo("The report could not be built, so nothing is sent.")
        if report is not None:
            click.echo("This is everything the report contains. Please read it:")
            click.echo(render_support_report(report))
            click.echo(
                "Of the logs it has only time, level, logger, source file and line."
            )
            if contact:
                click.echo(f"Includes your contact email: {contact}")
        if (
            report is not None
            and not yes
            and not click.confirm("Send this to SmartMemory support?", default=False)
        ):
            click.echo("Cancelled. Nothing sent.")
            return
        if (
            typed
            and not yes
            and click.confirm("Remember this email for future reports?", default=False)
        ):
            _remember_contact_email(contact)
        from smartmemory_app.crash_reporter import ReportResult

        result = send_support_report(report) if report else ReportResult("disabled")
        if result.status == "sent":
            click.echo(
                f"Sent. Report ID: {result.report_id}. Quote this ID to support@smartmemory.ai."
            )
        else:
            try:
                path = write_support_bundle(
                    bundle_path or default_bundle_path(), output.getvalue(), texts=texts
                )
            except Exception as exc:
                raise click.ClickException(
                    redact_credentials(f"Could not write support bundle: {exc}")
                ) from exc
            if result.status == "queued":
                click.echo(
                    f"Support report queued for the next CLI or daemon start. Support zip: {path}"
                )
            elif result.status == "capped":
                from smartmemory_app.report_outbox import MANUAL_DAILY_CAP

                click.echo(
                    f"Daily limit of {MANUAL_DAILY_CAP} support reports reached for this install. Support zip: {path}"
                )
            else:
                click.echo(f"Could not send. Support zip: {path}")
            click.echo("Email this file to support@smartmemory.ai.")
            click.echo(_READ_ZIP_FIRST)
        return
    if zip_bundle:
        import contextlib
        import io
        from smartmemory_app.support_diagnostics import (
            default_bundle_path,
            write_support_bundle,
        )

        if len(report_args) > 1 or (report_args and bundle_path is not None):
            raise click.UsageError(
                "Use report --zip [PATH] or report --zip --out PATH."
            )
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                doctor_cmd.callback(False, None, None)
        except (Exception, SystemExit) as exc:
            output.write(
                redact_credentials(
                    f"\nDoctor finished with {type(exc).__name__}: {exc}\n"
                )
            )
        try:
            path = bundle_path or (
                Path(report_args[0]) if report_args else default_bundle_path()
            )
            path = write_support_bundle(path, output.getvalue())
        except Exception as exc:
            raise click.ClickException(
                redact_credentials(f"Could not write support bundle: {exc}")
            ) from exc
        click.echo(str(path))
        click.echo(
            "Nothing was sent automatically. Email this file to support@smartmemory.ai."
        )
        click.echo(_READ_ZIP_FIRST)
        return
    if bundle_path is not None:
        raise click.UsageError("--out requires --zip.")
    if not report_args:
        report_args = ("CLI failure diagnostics",)
    if len(report_args) == 1:
        test_id = None
        message = report_args[0]
    elif len(report_args) == 2:
        test_id, message = report_args
    else:
        raise click.UsageError(
            "Expected MESSAGE, optionally preceded by TEST_ID. Quote multi-word messages."
        )

    from smartmemory_app.bug_report import (
        debug_log_path,
        format_bug_report,
        gather_environment,
    )

    report = format_bug_report(
        test_id=test_id,
        test_title=test_title,
        message=message,
        severity=severity,
        environment=gather_environment(),
        log_path=debug_log_path(),
    )
    click.echo(report)
    click.echo(
        "\nPaste this report into the tracker's Bug Report dialog. The dialog "
        "already shows the debug-log path with a one-click copy button, attach "
        "the log file manually there."
    )


@cli.command("config")
@click.argument("key", required=False)
@click.argument("value", required=False)
def config_cmd(key: str | None, value: str | None) -> None:
    """View or change SmartMemory configuration.

    \b
    smartmemory config                  Show all settings
    smartmemory config llm_provider     Show one setting
    smartmemory config llm_provider groq  Change a setting
    smartmemory config env              Review inherited SMARTMEMORY_* settings
    """
    from smartmemory_app.config import load_config, save_config, config_path

    if key == "env":  # `sm config env` is `sm env` (CLI-ENV-DETECT-1)
        click.get_current_context().invoke(_env_cmd)
        return

    cfg = load_config()

    if key is None:
        from smartmemory_app import __version__ as wrapper_version

        try:
            from importlib.metadata import version as _pkg_version

            core_version = _pkg_version("smartmemory-core")
        except Exception:
            core_version = "?"
        click.echo(f"SmartMemory v{wrapper_version} (core {core_version})")
        click.echo(f"Config: {config_path()}\n")
        click.echo(f"  mode              = {cfg.mode}")
        click.echo(f"  llm_provider      = {cfg.llm_provider}")
        click.echo(f"  llm_model         = {cfg.llm_model or '(auto)'}")
        click.echo(f"  embedding_provider = {cfg.embedding_provider}")
        click.echo(f"  daemon_port       = {cfg.daemon_port}")
        click.echo(f"  coreference       = {cfg.coreference}")
        click.echo(f"  data_dir          = {cfg.data_dir}")
        click.echo(f"  crash_reports     = {str(cfg.crash_reports).lower()}")
        click.echo(f"  api_url           = {cfg.api_url}")
        click.echo(f"  api_key_set       = {cfg.api_key_set}")
        click.echo(f"  team_id           = {cfg.team_id or '(none)'}")
        return

    from smartmemory_app.config import LLM_PROVIDER_TABLE

    settable = {
        "llm_provider": {"values": list(LLM_PROVIDER_TABLE)},
        "llm_model": {"values": None},
        "embedding_provider": {"values": ["local", "openai", "ollama"]},
        "daemon_port": {"values": None},
        "coreference": {"values": ["true", "false"]},
        "data_dir": {"values": None},
        "mode": {"values": ["local", "remote"]},
    }

    if key == "crash_reports":
        from smartmemory_app.crash_consent import config_command

        config_command(value)
        return

    if key not in settable:
        current = getattr(cfg, key, None) if key in cfg.__dataclass_fields__ else None
        if value is None and current is not None:
            click.echo(f"{key} = {current}")
            return
        problem = "Unknown key" if current is None else "Key cannot be set"
        raise click.ClickException(
            f"{problem}: {key}\nSettable keys: {', '.join([*settable, 'crash_reports'])}"
        )

    if value is None:
        click.echo(f"{key} = {getattr(cfg, key)}")
        allowed = settable[key]["values"]
        if allowed:
            click.echo(f"Allowed: {', '.join(allowed)}")
        return

    allowed = settable[key]["values"]
    if allowed and value not in allowed:
        click.echo(f"Invalid value '{value}'. Allowed: {', '.join(allowed)}")
        return

    coerced: object = value
    if key == "coreference":
        coerced = value.lower() == "true"
    elif key == "daemon_port":
        coerced = int(value)

    cfg = load_config(apply_env=False)  # never persist inherited env values
    setattr(cfg, key, coerced)
    if key == "llm_provider" and value == "none":
        # WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1 F1: none means no LLM, so a leftover model or
        # endpoint is cleared rather than left to look like a live route.
        cfg.llm_model = ""
        cfg.llm_base_url = ""
    save_config(cfg)
    click.echo(f"{key} = {value}")


# ── Admin subgroup ─────────────────────────────────────────────────────────


@cli.group("admin")
def admin_group() -> None:
    """Administrative commands (import, export, reindex, etc.)."""


@admin_group.command("import")
@click.argument("path", type=click.Path(exists=True), metavar="OKF_BUNDLE_DIR")
@click.option(
    "--mode",
    "import_mode",
    default="full",
    type=click.Choice(["full", "direct"]),
    show_default=True,
    help="full=ingest pipeline, direct=add() skip extraction",
)
@click.option(
    "--batch-size", default=100, show_default=True, help="Checkpoint interval"
)
@click.option("--resume", is_flag=True, help="Resume from last checkpoint")
@click.option("--dry-run", is_flag=True, help="Validate only, don't import")
@click.option("--domain-filter", default=None, help="Filter by metadata.domain")
@click.option(
    "--legacy-jsonl",
    is_flag=True,
    help="Read the legacy single-file JSONL corpus instead of an OKF bundle directory",
)
def import_cmd(
    path: str,
    import_mode: str,
    batch_size: int,
    resume: bool,
    dry_run: bool,
    domain_filter: str | None,
    legacy_jsonl: bool,
) -> None:
    """Import an OKF bundle directory into SmartMemory (default).

    PATH is an OKF bundle directory by default, pass ``--legacy-jsonl`` to read
    a legacy single-file JSONL corpus.
    """
    if not dry_run:
        require_local("sm import")
    from smartmemory.corpus.importer import CorpusImporter

    if legacy_jsonl:
        from smartmemory.corpus.reader import CorpusReader

        reader = CorpusReader(path)
        header = reader.read_header()
        click.echo(
            f"Corpus: source={header.source}, domain={header.domain or '(none)'}"
        )
        total = header.item_count or reader.count_records()
    else:
        from smartmemory.okf import is_reserved

        total = sum(
            1 for page in Path(path).rglob("*.md") if not is_reserved(page.name)
        )
        click.echo(f"OKF bundle: {total} pages")

    if dry_run:
        click.echo("Dry run: validating records...")

    try:
        from rich.progress import (
            Progress,
            SpinnerColumn,
            TimeElapsedColumn,
            MofNCompleteColumn,
        )

        from smartmemory_app.console import interactive_terminal

        # The live bar redraws with escapes, so it needs a terminal on every stream.
        use_rich = interactive_terminal()
    except ImportError:
        use_rich = False

    if not dry_run:
        from smartmemory_app.storage import get_memory

        sm = get_memory()
    else:
        sm = None

    importer = CorpusImporter(
        smart_memory=sm,
        mode=import_mode,
        batch_size=batch_size,
        domain_filter=domain_filter,
        legacy_jsonl=legacy_jsonl,
    )

    if use_rich and total > 0:
        with Progress(
            SpinnerColumn(),
            "[progress.description]{task.description}",
            MofNCompleteColumn(),
            TimeElapsedColumn(),
        ) as progress:
            task = progress.add_task("Importing", total=total)

            def on_progress(stats, record):
                progress.update(task, completed=stats.total)

            stats = importer.run(
                path, resume=resume, dry_run=dry_run, progress_callback=on_progress
            )
    else:
        stats = importer.run(path, resume=resume, dry_run=dry_run)

    action = "Validated" if dry_run else "Imported"
    click.echo(
        f"{action} {stats.imported} records ({stats.errors} errors, {stats.rate:.1f} items/sec)"
    )


@admin_group.command("export")
@click.argument("path", type=click.Path(), metavar="OKF_BUNDLE_DIR")
@click.option("--memory-type", default=None, help="Filter by memory type")
@click.option(
    "--include-entities", is_flag=True, help="Include extracted entities/relations"
)
@click.option("--limit", default=0, help="Max records to export (0=all)")
@click.option(
    "--source",
    default="smartmemory-export",
    help="Source tag in the legacy JSONL corpus header only",
)
@click.option(
    "--domain", default="", help="Domain tag in the legacy JSONL corpus header only"
)
@click.option(
    "--legacy-jsonl",
    is_flag=True,
    help="Write the legacy single-file JSONL corpus instead of an OKF bundle directory",
)
def export_cmd(
    path: str,
    memory_type: str | None,
    include_entities: bool,
    limit: int,
    source: str,
    domain: str,
    legacy_jsonl: bool,
) -> None:
    """Export memories to an OKF bundle directory (default).

    PATH is an OKF bundle directory by default, pass ``--legacy-jsonl`` to
    write a legacy single-file JSONL corpus. ``--source`` and ``--domain``
    apply only to legacy JSONL output.
    """
    require_local("sm export")
    from smartmemory.corpus.exporter import CorpusExporter
    from smartmemory_app.storage import get_memory

    sm = get_memory()
    exporter = CorpusExporter(
        smart_memory=sm,
        memory_type=memory_type,
        include_entities=include_entities,
        limit=limit,
        legacy_jsonl=legacy_jsonl,
    )
    count = exporter.run(path, source=source, domain=domain)
    output_format = "legacy JSONL" if legacy_jsonl else "OKF bundle"
    click.echo(f"Exported {count} records to {path} ({output_format})")


# `sm export` / `sm import` aliases reuse the administrative command objects.
cli.add_command(export_cmd, name="export")
cli.add_command(import_cmd, name="import")


# ── Wikidata mining ────────────────────────────────────────────────────────


@admin_group.command("mine")
@click.option(
    "--domain", "domain_qid", default=None, help="Single P31 QID (e.g. Q9143)"
)
@click.option(
    "--domain-file",
    default=None,
    type=click.Path(exists=True),
    help="JSON config file with multiple domains",
)
@click.option("--all-defaults", is_flag=True, help="Mine expanded default domains")
@click.option("--incremental", default=None, help="Only entities newer than ISO date")
@click.option(
    "--limit", default=5000, show_default=True, help="Per-domain entity limit"
)
@click.option("--output", "-o", default="./mining-output/", help="Output directory")
@click.option(
    "--format",
    "output_format",
    default="both",
    type=click.Choice(["corpus", "snapshot", "both"]),
    show_default=True,
)
@click.option(
    "--quota-limit", default=0, help="Max SPARQL queries per run (0=unlimited)"
)
def mine_cmd(
    domain_qid: str | None,
    domain_file: str | None,
    all_defaults: bool,
    incremental: str | None,
    limit: int,
    output: str,
    output_format: str,
    quota_limit: int,
) -> None:
    """Mine Wikidata for entities via SPARQL."""
    from smartmemory.grounding.miner import (
        EXPANDED_DOMAINS,
        WikidataMiner,
        load_domain_config,
    )

    if domain_file:
        domains = load_domain_config(domain_file)
    elif domain_qid:
        domains = {domain_qid: domain_qid}
    elif all_defaults:
        domains = EXPANDED_DOMAINS
    else:
        click.echo("Specify --domain, --domain-file, or --all-defaults")
        raise SystemExit(1)

    miner = WikidataMiner(quota_limit=quota_limit, limit_per_domain=limit)
    click.echo(f"Mining {len(domains)} domain(s)...")
    result = miner.mine_domains(
        domains=domains,
        output_dir=output,
        output_format=output_format,
        incremental_since=incremental,
    )
    click.echo(
        f"Mined {len(result.entities)} unique entities ({result.total_queries} queries)"
    )
    if result.quota_exhausted:
        click.echo("Quota exhausted: resume with same command to continue")
    for domain_name, count in result.domain_counts.items():
        click.echo(f"  {domain_name}: {count}")


# ── REBEL conversion ───────────────────────────────────────────────────────


@admin_group.command("convert-rebel")
@click.option(
    "--output", "-o", required=True, type=click.Path(), help="Output corpus JSONL path"
)
@click.option("--limit", default=0, help="Max samples to convert (0=all)")
@click.option("--domain", default=None, help="Domain keyword filter (tech, science)")
@click.option(
    "--split", default="train", show_default=True, help="HuggingFace dataset split"
)
def convert_rebel_cmd(output: str, limit: int, domain: str | None, split: str) -> None:
    """Convert REBEL dataset (HuggingFace) to corpus JSONL."""
    from smartmemory.corpus.rebel import REBELConverter

    converter = REBELConverter(domain=domain, limit=limit, split=split)
    click.echo(f"Converting REBEL ({domain or 'all'}, limit={limit or 'unlimited'})...")
    count = converter.convert_to_file(output)
    click.echo(f"Wrote {count} records to {output}")


# ── Seed packs ─────────────────────────────────────────────────────────────


@admin_group.command("list-packs")
def list_packs_cmd() -> None:
    """List available seed packs from the registry."""
    from smartmemory.corpus.registry import PackRegistry

    registry = PackRegistry()
    click.echo("Fetching pack registry...")
    packs = registry.fetch()
    if not packs:
        click.echo("No seed packs available yet. Pack registry coming soon.")
        click.echo("Track progress: https://docs.smartmemory.ai/smartmemory/seed-packs")
        return
    click.echo(f"\n{'Name':<25} {'Version':<10} {'Size':<8} {'Domain':<15} Description")
    click.echo("-" * 80)
    for p in packs:
        click.echo(
            f"{p.name:<25} {p.version:<10} {p.size_mb:<8.1f} {p.domain:<15} {p.description}"
        )


@admin_group.command("install-pack")
@click.argument("name")
@click.option(
    "--source",
    default=None,
    type=click.Path(exists=True),
    help="Local pack directory (skip registry download)",
)
@click.option(
    "--mode",
    "install_mode",
    default="direct",
    type=click.Choice(["full", "direct"]),
    show_default=True,
)
@click.option("--skip-patterns", is_flag=True, help="Skip EntityRuler pattern import")
@click.option("--skip-entities", is_flag=True, help="Skip grounding entity import")
def install_pack_cmd(
    name: str,
    source: str | None,
    install_mode: str,
    skip_patterns: bool,
    skip_entities: bool,
) -> None:
    """Install a seed pack into SmartMemory."""
    require_local("sm admin install-pack")
    from pathlib import Path
    from smartmemory.corpus.pack import InstalledPacks, SeedPack
    from smartmemory_app.storage import get_memory, _resolve_data_dir

    if source:
        pack_dir = source
    else:
        # Check bundled packs first
        bundled = (
            Path(__file__).parent.parent
            / "smart-memory-core"
            / "smartmemory"
            / "data"
            / "seed_packs"
            / name
        )
        if bundled.exists():
            pack_dir = str(bundled)
        else:
            from smartmemory.corpus.registry import PackRegistry

            registry = PackRegistry()
            registry.fetch()
            pack_info = registry.get(name)
            if not pack_info:
                click.echo(f"Pack '{name}' not found in registry.")
                raise SystemExit(1)
            pack_dir = registry.download(pack_info, str(_resolve_data_dir() / "packs"))

    pack = SeedPack(pack_dir)
    errors = pack.validate()
    if errors:
        click.echo(f"Invalid pack: {', '.join(errors)}")
        raise SystemExit(1)

    sm = get_memory()
    installed = InstalledPacks(_resolve_data_dir())
    click.echo(f"Installing pack: {pack.manifest.name} v{pack.manifest.version}...")
    counts = pack.install(
        smart_memory=sm,
        installed_packs=installed,
        mode=install_mode,
        skip_patterns=skip_patterns,
        skip_entities=skip_entities,
    )
    click.echo(
        f"Installed: {counts['corpus']} memories, {counts['patterns']} patterns, {counts['entities']} entities"
    )


# ── Data management ─────────────────────────────────────────────────────────


def _stop_for_clear() -> bool:
    """Stop the daemon and workers that own the store. True when the daemon must come back.

    The daemon cannot clear its own store: its ``daemon.pid`` and its core worker
    are the live owners the reset refuses, so ``/memory/clear`` always answered
    409 while a daemon ran (CLI-CLEAR-DAEMON-1). The CLI stops them, clears in
    process, and restarts what it stopped.
    """
    from smartmemory_app.daemon import _launchd_manages_daemon, is_running, stop_daemon
    from smartmemory_app.progress import startup_progress

    restart = is_running(require_healthy=False) or _launchd_manages_daemon()
    if restart:
        click.echo("SmartMemory is running. Stopping it to clear the store...")
    try:
        with startup_progress("Stopping SmartMemory", emit=click.echo):
            stop_daemon()
    except Exception as exc:
        raise _daemon_failure("stop", exc) from None
    return restart


def _restart_after_clear() -> None:
    """Bring back the daemon `_stop_for_clear` stopped. A failure warns, the clear already happened."""
    try:
        _start_with_progress(
            num_workers=1, message="Restarting SmartMemory", wait_until_ready=False
        )
    except Exception as exc:
        log.warning(
            "Daemon did not restart after sm clear: %s: %s", type(exc).__name__, exc
        )
        click.echo(
            f"Warning: the store was cleared but SmartMemory did not restart "
            f"({type(exc).__name__}). Run: sm start",
            err=True,
        )
        return
    click.echo("SmartMemory restarted.")


@cli.command("clear")
@click.option("--yes", is_flag=True, help="Confirm deletion of all local memories.")
def clear_cmd(yes: bool = False) -> None:
    """Delete all local memories and reset the vector index.

    Captures still waiting to be saved (queued, held or failed) are deleted too.

    Stops a running daemon and its worker first, then restarts them.
    """
    require_local("sm clear")
    if not yes:
        click.confirm("This will delete all local memories. Are you sure?", abort=True)
    # The scope line used to come from the daemon call this command no longer makes.
    _scope_header.print_scope_header(path="/memory/clear")

    restart = _stop_for_clear()
    try:
        from smartmemory_app.storage import _resolve_data_dir, _shutdown

        _shutdown()

        data_path = _resolve_data_dir()
        if not data_path.exists():
            click.echo("No data directory found. Nothing to clear.")
            return

        from smartmemory_app.store_reset import remove_store_files

        try:
            removed = remove_store_files(data_path)
        except RuntimeError as exc:
            raise click.ClickException(str(exc)) from exc

        click.echo(f"Cleared {removed} files from {data_path}")

        from smartmemory_app.setup import _seed_data_dir

        _seed_data_dir()
        from smartmemory_app.store_generation import bump_store_generation

        bump_store_generation()
        click.echo("Re-seeded entity patterns.")
    finally:
        if restart:
            _restart_after_clear()


# ── Admin: reindex ─────────────────────────────────────────────────────────


@admin_group.command("reindex")
def reindex_cmd() -> None:
    """Re-embed all memories with the current embedding model."""
    from smartmemory_app.config import load_config

    cfg = load_config()
    if cfg.mode == "remote":
        raise click.ClickException("Reindex is only available in local mode.")
    result = _daemon_request("POST", "/memory/reindex")
    if result is not None:
        click.echo(
            f"Reindexed {result.get('reindexed', '?')} memories "
            f"({result.get('dims', '?')}d, {result.get('provider', '?')}, "
            f"{result.get('elapsed_s', '?')}s)"
        )
    else:
        raise click.ClickException(
            "Daemon is not running. Start it first: smartmemory start"
        )


@admin_group.command("reextract")
@click.option("--yes", is_flag=True, help="Skip confirmation.")
@click.option("--all", "all_items", is_flag=True, help="Re-extract every user memory.")
@click.option("--ruler", is_flag=True, help="Force the pattern-only pass.")
@click.option("--decline", is_flag=True, help="Stop the re-extraction notice.")
def reextract_cmd(yes: bool, all_items: bool, ruler: bool, decline: bool) -> None:
    """Queue re-extraction without waiting for the daemon or the worker."""
    from smartmemory.pipeline.work_graph.reextract import (
        enqueue_reextract,
        plan_reextract,
    )
    from smartmemory_app.config import load_config
    from smartmemory_app.storage import get_memory
    from smartmemory_app.work_graph import get_work_graph

    if load_config().mode == "remote":
        raise click.ClickException("Reextract is only available in local mode.")
    graph = get_work_graph()
    if decline:
        graph.set_meta("reextract_decision", "declined")
        click.echo("Re-extraction notice declined.")
        return
    memory = get_memory()
    plan = plan_reextract(memory, "all" if all_items else "default", ruler)
    click.echo(
        f"{plan.item_count} memories, about {plan.estimated_tokens} tokens, mode: {plan.mode}."
    )
    if not yes:
        click.confirm("Queue re-extraction?", abort=True)
    count = enqueue_reextract(memory, plan)
    graph.set_meta("reextract_decision", "accepted")
    click.echo(f"Queued {count} re-extraction runs.")


# ── Hidden/internal ─────────────────────────────────────────────────────────


@cli.command("server", hidden=True)
def server_cmd() -> None:
    """Start the SmartMemory MCP server (called by MCP clients, not users)."""
    click.echo(
        "MCP server is now 'smartmemory-mcp'. It's included in your installation."
    )
    click.echo("Run: smartmemory-mcp")


def main() -> None:
    """Run the CLI with literal arguments on Windows."""
    from smartmemory_app.billing_mode import bind_lite_billing_mode

    bind_lite_billing_mode()
    cli(windows_expand_args=False)


if __name__ == "__main__":
    main()
