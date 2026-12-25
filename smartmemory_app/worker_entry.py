"""Wrapper-configured entry point for the persistent core worker."""

import argparse
import inspect
import logging
import subprocess
import sys
from pathlib import Path

from smartmemory_app.storage import apply_runtime_config, _resolve_data_dir

logger = logging.getLogger(__name__)

#: Core's on-demand worker exits after this many idle seconds (core ``work_graph/spawn.py``).
ON_DEMAND_IDLE_EXIT = 300


_older_core_reported = False


def start_worker(data_dir, *, idle_exit: float | None = None) -> bool:
    """Start this held entry detached for one store, unless a worker runs or is loading.

    The one start of every worker the app launches. The rule (lock, mark of a loading worker, log file) is core's
    ``start_worker_once``; only the command is the app's (BUG-LITE-WORKERS-PILE-UP-ON-QUICK-SAVES-1). ``idle_exit``
    None is the daemon's worker, which stays.
    """

    def command(path: Path) -> list[str]:
        entry = [sys.executable, "-P", "-m", "smartmemory_app.worker_entry"]
        entry += ["--data-dir", str(path)]
        return entry if idle_exit is None else [*entry, "--idle-exit", str(idle_exit)]

    try:
        from smartmemory.pipeline.work_graph.spawn import start_worker_once
    except ImportError:
        return _start_worker_on_older_core(data_dir, command)
    return start_worker_once(data_dir, command)


def _start_worker_on_older_core(data_dir, command) -> bool:
    """A core without ``start_worker_once`` (2.0.28 and before): only a worker that has loaded is seen."""
    global _older_core_reported
    from smartmemory.pipeline.work_graph.spawn import worker_is_running
    from smartmemory.utils.process import spawn_detached

    if not _older_core_reported:
        _older_core_reported = True
        logger.warning(
            "older core has no start_worker_once; quick saves may start more than one worker"
        )
    try:
        path = Path(data_dir).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        if worker_is_running(path):
            return False
        with (path / "worker.log").open("ab") as output:
            spawn_detached(
                command(path),
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                cwd=str(path),
            )
        return True
    except Exception:
        logger.warning(
            "Worker spawn failed; deferred work waits for the next worker",
            exc_info=True,
        )
        return False


def spawn_worker_if_idle(data_dir) -> bool:
    """Core's on-demand spawn, launching this held entry instead of ``smartmemory.cli worker run``.

    WRAPPER-2.0-LLM-PROVIDER-NONE-PORT-1: core's worker never imports the wrapper, so it
    runs without ``apply_runtime_config()``: no provider-none hold, no route pin. It then
    sent LLM work queued before a switch to ``none`` to whatever provider was ambient.
    Same start rule, log and idle exit as core's; only the entry module differs.
    """
    return start_worker(data_dir, idle_exit=ON_DEMAND_IDLE_EXIT)


def install_worker_spawner() -> None:
    """Point core's ``spawn_worker_if_idle`` at :func:`spawn_worker_if_idle`, always.

    Core's factory imports the spawner inside ``create_lite_memory`` (call time), so
    every store built after this runs gets the held entry. A spawner already replaced
    in this process (a test fake) is left alone.
    """
    from smartmemory.pipeline.work_graph import spawn

    current = spawn.spawn_worker_if_idle
    if current is spawn_worker_if_idle:
        return
    if getattr(current, "__module__", None) != spawn.__name__:
        logger.warning(
            "Core worker spawner already replaced in this process (%s.%s); left as is",
            getattr(current, "__module__", "?"),
            getattr(current, "__qualname__", "?"),
        )
        return
    spawn.spawn_worker_if_idle = spawn_worker_if_idle


def run_configured_worker(data_dir, *, idle_exit: float, lease: float) -> int:
    """Apply the persisted provider config, then run core's work-graph worker.

    The one place the wrapper starts core's ``run_worker``: without
    ``apply_runtime_config()`` first, core's ``get_default_model()`` ranks an
    importable Claude Agent SDK above the configured provider (TOUR-ASK-502-1).
    """
    apply_runtime_config()
    from smartmemory.pipeline.work_graph.worker import run_worker

    return run_worker(
        str(data_dir),
        idle_exit=idle_exit,
        lease=lease,
        **_v2_kwargs(data_dir, run_worker),
    )


def _v2_kwargs(data_dir, run_worker) -> dict:
    """``{"v2": cfg}`` only for a core whose ``run_worker`` accepts ``v2``; ``{}`` runs the legacy drain.

    An older core has neither ``lite_handlers`` nor a ``v2`` parameter, so passing ``v2=None`` to it raises TypeError.
    """
    if "v2" not in inspect.signature(run_worker).parameters:
        logger.warning(
            "core run_worker has no v2 parameter (older core); the worker runs the legacy drain only, no v2 records"
        )
        return {}
    return {"v2": _v2_config(data_dir)}


def _v2_config(data_dir):
    """Core's switch-gated v2 worker config (U20.S1-HANDLERS): None, the legacy drain, while the switch is OFF."""
    try:
        from smartmemory.pipeline.work_graph.lite_handlers import lite_v2_worker_config
    except ImportError:
        logger.warning(
            "core has no lite_handlers (older core); the worker runs the legacy drain only, no v2 records"
        )
        return None
    return lite_v2_worker_config(str(data_dir))


def main():
    from smartmemory_app.billing_mode import bind_lite_billing_mode

    bind_lite_billing_mode()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir")
    parser.add_argument("--idle-exit", type=float, default=0.0)
    args = parser.parse_args()
    from smartmemory_app.runtime_diagnostics import install_daemon_diagnostics

    install_daemon_diagnostics(_resolve_data_dir(args.data_dir), redact_output=True)
    # The launchd plist carries no key: read it from the keychain or shell profile.
    from smartmemory_app.config import load_llm_keys_from_stores

    load_llm_keys_from_stores()
    return run_configured_worker(
        _resolve_data_dir(args.data_dir), idle_exit=args.idle_exit, lease=60
    )


if __name__ == "__main__":
    main()
