"""What an automatic report may contain. Everything else stays on the machine.

Default deny (BUG-LITE-CRASH-REPORT-CARRIES-USER-TEXT-1). The reporter used to send log
lines and exception messages through a word filter, so a search query or the first words
of a note went out with them. Nothing here filters text. Each function builds its result
from parts it can name in advance (a version, a line number, a name written in a file of
Python, SmartMemory or a listed package), and ``outgoing`` drops every field without a rule.
"""

import logging
import platform
import re
import sys
from functools import lru_cache
from pathlib import Path

from smartmemory_app.report_names import (
    OTHER,
    OUR_PACKAGES,
    class_name,
    code_path,
    function_names,
    installed,
    is_class_name,
    is_ours,
    our_roots,
)

log = logging.getLogger(__name__)

# ── 1. Fixed lists ───────────────────────────────────────────────────────────

MESSAGE_KEPT = "(message kept on this machine)"
LIBRARY_LOGGERS = frozenset(
    "asyncio fastapi filelock httpcore httpx huggingface_hub onnxruntime openai spacy "
    "starlette tokenizers urllib3 usearch uvicorn watchfiles".split()
)
SOURCES = frozenset(
    "asgi cli daemon daemon_thread doctor event hook-shell install tour".split()
)
HOOKS = frozenset({"orient", "recall", "observe", "learn", "distill", "persist"})
# Our own fixed exception texts: pattern of the text -> what is sent for it, with the
# placeholders empty. Other messages need no entry: the frame names the raising line.
FIXED_MESSAGES = (
    (
        re.compile(
            r"\d+ check\(s\) failed\. Fix the FAIL rows above before [a-zA-Z ]+, "
            r"then run: sm doctor"
        ),
        "{} check(s) failed. Fix the FAIL rows above before {}, then run: sm doctor",
    ),
)
# A hook marker is written by our own shell script: a listed hook name and an exit code.
HOOK_MESSAGES = frozenset(
    f"{hook} exit {code}" for hook in HOOKS for code in range(1, 256)
)
DOCTOR_CHECKS = frozenset(
    {
        # doctor.py rows
        "API key",
        "Config file",
        "Daemon or service",
        "Graph backend",
        "Inherited SMARTMEMORY_* vars",
        "LLM",
        "Local daemon",
        "Mode",
        "Python",
        "SmartMemory service",
        "Tenant and workspace",
        # install and store rows
        "Core",
        "Daemon",
        "Daemon port",
        "Doctor",
        "Embedding runtime",
        "Free disk",
        "Git Bash",
        "Hooks",
        "Keyring",
        "Models",
        "Native embedding",
        "Native usearch",
        "Network huggingface.co",
        "Network pypi.org",
        "SQLite",
        "Storage",
        "Vector count",
        "Vector dimension",
        "Vector file",
        "Vector load",
        "Write lock",
    }
)
CHECK_STATES = ("OK", "FAIL", "warning", "timed out")
TOUR_STEPS = frozenset({"seeded_content", "ask", "run"})
TOUR_REASONS = frozenset(
    {
        "search did not return the seeded Postgres fact",
        "recall did not return non-empty seeded content",
        "ask returned no answer",
    }
)
HOOK_COMMANDS = frozenset({"lifecycle orient", "lifecycle recall"})
HOOK_PHASES = frozenset({"start", "payload", "daemon", "engine", "persist_prompt"})

# ── 2. Exceptions ────────────────────────────────────────────────────────────


def message(exc: BaseException) -> str:
    """One of our own fixed texts with empty placeholders, else a fixed notice."""
    try:
        text = str(exc)
    except Exception:
        return MESSAGE_KEPT  # A broken __str__ must not lose the report.
    if type(exc).__name__ == "HookShellError" and text in HOOK_MESSAGES:
        return text
    for pattern, template in FIXED_MESSAGES:
        if pattern.fullmatch(text):
            return template
    return MESSAGE_KEPT


def _frame(path: str, function: str, line: int | None) -> dict:
    known = installed(path) is not None
    return {
        "filename": path.rsplit("/", 1)[-1] if known else OTHER,
        "abs_path": path if known else OTHER,
        "function": function if function in function_names(path) else OTHER,
        "lineno": line if known and type(line) is int and 0 <= line < 10**6 else 0,
        "in_app": known and is_ours(path),
        "platform": "python",
    }


def exception_chain(exc: BaseException | None) -> list[BaseException]:
    """Outer exception first, innermost cause last."""
    chain, seen = [], set()
    while exc is not None and id(exc) not in seen and len(chain) < 20:
        seen.add(id(exc))
        chain.append(exc)
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return chain


def exception_list(exc: BaseException, handled: bool) -> list[dict]:
    items = []
    for item in exception_chain(exc):
        frames, tb = [], item.__traceback__
        while tb is not None:
            code = tb.tb_frame.f_code
            path = code_path(code.co_filename)
            frames.append(_frame(path, code.co_name, tb.tb_lineno))
            tb = tb.tb_next
        items.append(
            {
                "type": class_name(item),
                "value": message(item),
                "mechanism": {"handled": handled, "synthetic": False},
                "stacktrace": {"type": "raw", "frames": frames[-100:]},
            }
        )
    return items


# ── 3. Logs ──────────────────────────────────────────────────────────────────

LOG_RECORD = re.compile(
    r"(?P<time>\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:,\d{3})?(?:[+-]\d{4})?) "
    r"(?P<level>DEBUG|INFO|WARNING|ERROR|CRITICAL) "
    r"(?P<name><other>|[A-Za-z_][\w.]*)(?: \[(?P<file>\w+\.py):(?P<line>\d{1,5})\])?(?::|$)"
)


@lru_cache(maxsize=1)
def _our_files() -> frozenset[str]:
    return frozenset(
        path.with_suffix(".py").name
        for root in our_roots().values()
        for path in root.rglob("*.py*")
        if path.suffix in {".py", ".pyc"} and path.parent.name != "__pycache__"
    )


@lru_cache(maxsize=1024)
def _logger_name(name: str) -> str:
    """A module that exists in our packages, or the first part of a listed library."""
    parts = name.split(".")
    root = our_roots().get(parts[0])
    if root is None:
        return parts[0] if parts[0] in LIBRARY_LOGGERS else OTHER
    known, path = [parts[0]], root
    for part in parts[1:]:
        path = path / part
        files = (path.with_suffix(suffix) for suffix in (".py", ".pyc"))
        if not path.is_dir() and not any(file.is_file() for file in files):
            break
        known.append(part)
    return ".".join(known)


def log_outline(text: str, max_bytes: int = 30_000) -> str:
    """Time, level, logger, source file and line of each record. Never its message."""
    rows = []
    for line in text.splitlines():
        match = LOG_RECORD.match(line)
        if match is None:
            continue
        name = _logger_name(match["name"])
        row = f"{match['time']} {match['level']} {name}"
        if name.split(".")[0] in OUR_PACKAGES and match["file"] in _our_files():
            row += f" [{match['file']}:{match['line']}]"
        rows.append(row)
    kept, size = [], 0
    for row in reversed(rows):
        size += len(row.encode()) + 1
        if size > max_bytes:
            break
        kept.append(row)
    return "\n".join(reversed(kept))


def read_log_outline(path: Path, max_bytes: int) -> str:
    from smartmemory_app.bug_report import read_log_tail

    return log_outline(read_log_tail(path) or "", max_bytes=max_bytes)


# ── 4. Command, system and checks ────────────────────────────────────────────


def command_name(args: list[str]) -> str:
    """Declared command and option names only: ``add --json``, never a value."""
    import click

    # Read, never import: outside the CLI there is no command to name.
    module = sys.modules.get("smartmemory_app.cli")
    main = sys.modules.get("__main__")
    if module is None and getattr(main, "__spec__", None) is not None:
        module = main if main.__spec__.name == "smartmemory_app.cli" else None
    command = getattr(module, "cli", None)
    if command is None:
        return ""
    names, rest = [], list(args)
    while rest and isinstance(command, click.Group) and rest[0] in command.commands:
        command = command.commands[rest[0]]
        names.append(rest.pop(0))
    if not names:
        return ""
    declared = {
        option
        for param in command.params
        if isinstance(param, click.Option)
        for option in (*param.opts, *param.secondary_opts)
    }
    flags = [arg.split("=", 1)[0] for arg in rest]
    return " ".join([*names, *dict.fromkeys(f for f in flags if f in declared)])


def version(value: str) -> str:
    """A version without its local part, which a private build can name freely."""
    match = re.match(r"\d+(?:\.\d+)*(?:\.?(?:a|b|rc|post|dev)\d+)*", value)
    return match[0] if match else "not-installed"


def os_name() -> str:
    """System, numeric release and machine. A Linux kernel name can hold a host name."""
    system = platform.system()
    release = platform.mac_ver()[0] if system == "Darwin" else platform.release()
    number = re.match(r"\d+(?:\.\d+)*", release or "")
    parts = [{"Darwin": "macOS"}.get(system, system), number[0] if number else ""]
    parts.append(platform.machine())
    if system == "Linux" and "microsoft" in release.lower():
        parts.append("WSL")
    return "-".join(part for part in parts if re.fullmatch(r"[\w.]+", part))


def check_states(rows: list[str]) -> list[str]:
    """``Vector count: warning`` for each row of a listed check, without its detail."""
    states = []
    for row in rows:
        name, _, detail = str(row).partition(":")
        state = next((s for s in CHECK_STATES if detail.strip().startswith(s)), None)
        if name in DOCTOR_CHECKS and state:
            states.append(f"{name}: {state}")
    return states


def failed_checks(exc: BaseException) -> list[str]:
    """Names of the FAIL rows behind a doctor refusal (``doctor.require_healthy``)."""
    for item in exception_chain(exc):
        names = getattr(item, "failed_checks", None)
        if isinstance(names, tuple):
            return [name for name in names if name in DOCTOR_CHECKS]
    return []


# ── 5. The last gate ─────────────────────────────────────────────────────────


def _number(value) -> bool:
    return type(value) in (int, float)


def _text(pattern: str):
    return lambda value: isinstance(value, str) and bool(re.fullmatch(pattern, value))


def _command(value) -> bool:
    return isinstance(value, str) and value == command_name(value.split())


def _exceptions(items) -> bool:
    """Every item is one ``exception_list`` can build: each name is looked up again."""
    texts = {MESSAGE_KEPT, *HOOK_MESSAGES, *(text for _, text in FIXED_MESSAGES)}
    return all(
        set(item) == {"type", "value", "mechanism", "stacktrace"}
        and item["value"] in texts
        and is_class_name(item["type"])
        and set(item["mechanism"]) == {"handled", "synthetic"}
        and all(type(value) is bool for value in item["mechanism"].values())
        and set(item["stacktrace"]) == {"type", "frames"}
        and item["stacktrace"]["type"] == "raw"
        and all(
            frame == _frame(frame["abs_path"], frame["function"], frame["lineno"])
            for frame in item["stacktrace"]["frames"]
        )
        for item in items
    )


def _is_step(value, exceptions) -> bool:
    """A source, or a function of ours that the traceback of this report names."""
    if value in SOURCES | {OTHER}:
        return True
    return _exceptions(exceptions) and any(
        frame["in_app"] and frame["function"] == value
        for item in exceptions
        for frame in item["stacktrace"]["frames"]
    )


def _one_of(allowed):
    return lambda value: isinstance(value, str) and value in allowed


_COMMON = {
    "$process_person_profile": lambda value: value is False,
    "$geoip_disable": lambda value: value is True,
    "report_id": _text(r"[0-9a-f]{12}"),
    "smartmemory_version": lambda value: value == version(value),
    "smartmemory_core_version": lambda value: value == version(value),
    "python_version": lambda value: value == version(value),
    "os": _text(r"[\w.-]+"),
    "source": _one_of(SOURCES | {OTHER}),
}
_EXCEPTION = {
    "command": _command,
    "log_tail_cli": lambda value: value == log_outline(value),
    "log_tail_daemon": lambda value: value == log_outline(value),
    "$exception_list": _exceptions,
    "doctor": lambda value: value == check_states(value),
    "failed_checks": lambda value: all(name in DOCTOR_CHECKS for name in value),
}
EVENTS = {
    "$exception": _EXCEPTION,
    "hook_deadline_exceeded": {
        "command": _one_of(HOOK_COMMANDS),
        "phase": _one_of(HOOK_PHASES),
        "elapsed_s": _number,
        "deadline_s": _number,
        "phase_timings": lambda value: isinstance(value, dict)
        and all(k in HOOK_PHASES and _number(v) for k, v in value.items()),
        "platform_system": _one_of({"Darwin", "Linux", "Windows"}),
    },
    "tour_degraded": {
        "tour_step": _one_of(TOUR_STEPS),
        "reason": lambda value: isinstance(value, str)
        and all(part in TOUR_REASONS for part in value.split(", ")),
    },
}


def outgoing(event: str, properties: dict) -> dict:
    """The properties an automatic event may send. No rule, or a failed rule: dropped."""
    if event not in EVENTS:
        raise ValueError("No send rule for this event")
    rules = {**_COMMON, **EVENTS[event]}
    if event == "$exception":
        rules["diagnostic_step"] = lambda value: _is_step(
            value, properties["$exception_list"]
        )
    kept = {}
    for name, value in properties.items():
        try:
            allowed = name in rules and rules[name](value)
        except Exception:
            allowed = False
        if allowed:
            kept[name] = value
        else:
            log.warning("Report field left out, no rule allows it: %s", name)
    return kept
