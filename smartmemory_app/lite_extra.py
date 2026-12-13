"""Lite is an opt-in extra: say what to install when local mode lacks it.

PKG-LITE-AS-EXTRA-1 (OWNER 2026-12-13): ``pip install smartmemory`` gives the hosted
service wrapper; ``pip install "smartmemory[lite]"`` adds the local engine (vector
index and embedding runtime). This module is the one place that decides whether
the local engine is installed and the one wording for the install line.

Checks use ``importlib.util.find_spec`` only: nothing heavy is imported.
"""

from __future__ import annotations

import importlib.util

from smartmemory_app.config import UnconfiguredError

# ---------------------------------------------------------------------------
# 1. Public constants
# ---------------------------------------------------------------------------

LITE_INSTALL_CMD = 'pip install "smartmemory[lite]"'

# The vector index Lite stores into, and the two embedding runtimes core accepts
# (the [lite]/[onnx] pair, or sentence-transformers from [torch]/[gpu]).
_VECTOR_MODULES = ("usearch",)
_ONNX_MODULES = ("onnxruntime", "tokenizers")
_TORCH_MODULES = ("sentence_transformers",)


# ---------------------------------------------------------------------------
# 2. Errors
# ---------------------------------------------------------------------------


class LiteNotInstalledError(UnconfiguredError):
    """Local mode was asked for and the Lite extra is not installed.

    An ``UnconfiguredError`` (so the local API answers 503) and a ``ClickException``
    (so the CLI prints the message and exits 1, with no traceback).
    """

    def __init__(self, missing: list[str]):
        self.missing = list(missing)
        super().__init__(lite_missing_message(self.missing))


# ---------------------------------------------------------------------------
# 3. Public API
# ---------------------------------------------------------------------------


def _absent(names: tuple[str, ...]) -> list[str]:
    """Names from ``names`` that cannot be found on the import path."""
    missing = []
    for name in names:
        try:
            if importlib.util.find_spec(name) is None:
                missing.append(name)
        except (ImportError, ValueError):
            missing.append(name)
    return missing


def missing_lite_modules() -> list[str]:
    """The Lite modules this environment lacks (empty when local mode can run)."""
    missing = _absent(_VECTOR_MODULES)
    onnx_missing = _absent(_ONNX_MODULES)
    if onnx_missing and _absent(_TORCH_MODULES):
        missing.extend(onnx_missing)
    return missing


def lite_installed() -> bool:
    """Whether the local engine (the ``[lite]`` extra) is installed."""
    return not missing_lite_modules()


def lite_missing_message(missing: list[str] | None = None) -> str:
    """The one message shown when local mode needs the Lite extra."""
    names = ", ".join(missing if missing is not None else missing_lite_modules())
    return (
        "Local mode needs SmartMemory Lite, which is not installed"
        + (f" (missing: {names})" if names else "")
        + ".\n"
        f"  Install it: {LITE_INSTALL_CMD}\n"
        "  Or use the hosted service: smartmemory setup --mode remote\n"
        "Your settings were not changed."
    )


def require_lite() -> None:
    """Raise ``LiteNotInstalledError`` when the Lite extra is missing."""
    missing = missing_lite_modules()
    if missing:
        raise LiteNotInstalledError(missing)


def not_configured_message() -> str:
    """The one message for a memory command run before any setup."""
    return (
        "SmartMemory is not set up yet. Run: smartmemory setup\n"
        "  (the hosted service is the default; to run it on this machine instead, "
        f"first: {LITE_INSTALL_CMD})"
    )
