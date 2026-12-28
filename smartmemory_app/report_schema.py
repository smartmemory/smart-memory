"""What an automatic report may contain. Everything else stays on the machine.

Default deny (BUG-LITE-CRASH-REPORT-CARRIES-USER-TEXT-1). The reporter used to send log
lines and exception messages through a word filter, so a search query or the first words
of a note went out with them. Nothing here filters text. Each function builds its result
from parts it can name in advance (a version, a class that exists in a library, a line
number, a logger of ours), and ``outgoing`` drops every field without a rule.
"""

import importlib.util
import logging
import os
import platform
import re
import site
import sys
import sysconfig
from functools import lru_cache
from pathlib import Path

log = logging.getLogger(__name__)

# ── 1. Fixed lists ───────────────────────────────────────────────────────────

OTHER = "<other>"
MESSAGE_KEPT = "(message kept on this machine)"
OUR_PACKAGES = ("smartmemory_app", "smartmemory")
LIBRARY_LOGGERS = frozenset(
    "asyncio fastapi filelock groq httpcore httpx huggingface_hub onnxruntime openai "
    "sentence_transformers spacy starlette tokenizers torch transformers urllib3 usearch "
    "uvicorn watchfiles".split()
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

# ── 2. Where code may come from ──────────────────────────────────────────────


@lru_cache(maxsize=1)
def _our_roots() -> dict[str, Path]:
    """Package name -> its real directory, found without importing the package."""
    roots = {}
    for name in OUR_PACKAGES:
        try:
            spec = importlib.util.find_spec(name)
        except (ImportError, ValueError):
            spec = None
        for location in (spec.submodule_search_locations or ()) if spec else ():
            roots[name] = Path(os.path.realpath(location))
            break
    return roots


@lru_cache(maxsize=1)
def _library_roots() -> tuple[Path, ...]:
    """site-packages first: it usually sits inside the standard library directory."""
    names = [sysconfig.get_path(key) for key in ("purelib", "platlib")]
    names += [*site.getsitepackages(), site.getusersitepackages()]
    names += [sysconfig.get_path(key) for key in ("stdlib", "platstdlib")]
    return tuple(dict.fromkeys(Path(os.path.realpath(n)) for n in names if n))


@lru_cache(maxsize=4096)
def code_path(filename: str) -> str:
    """``smartmemory_app/cli.py`` or ``click/core.py``; ``<other>`` for any other file.

    The part before the package is never returned: a virtual environment sits in the
    user's project folder.
    """
    if re.fullmatch(r"<frozen [\w.]+>", filename):
        return filename
    if not os.path.isabs(filename):
        return OTHER
    path = Path(os.path.realpath(filename))
    for name, root in _our_roots().items():
        if path.is_relative_to(root):
            return f"{name}/{path.relative_to(root).as_posix()}"
    for root in _library_roots():
        if path.is_relative_to(root):
            return path.relative_to(root).as_posix()
    return OTHER


def _is_ours(path: str) -> bool:
    return path.split("/", 1)[0] in OUR_PACKAGES


# ── 3. Exceptions ────────────────────────────────────────────────────────────


def class_name(exc: BaseException) -> str:
    """The nearest class that exists by that name in our code or a library.

    A class made at run time, or one from the user's own code, is reported as its
    nearest known base, so its name cannot carry text.
    """
    for cls in type(exc).__mro__:
        module = sys.modules.get(cls.__module__)
        if module is None or getattr(module, cls.__name__, None) is not cls:
            continue
        source = getattr(module, "__file__", None)
        builtin = cls.__module__ in sys.builtin_module_names
        if builtin or (source and code_path(source) != OTHER):
            return cls.__name__
    return "BaseException"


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


def _frame(tb) -> dict:
    path = code_path(tb.tb_frame.f_code.co_filename)
    known = path != OTHER
    return {
        "filename": path.rsplit("/", 1)[-1],
        "abs_path": path,
        "function": tb.tb_frame.f_code.co_name if known else OTHER,
        "lineno": tb.tb_lineno if known else 0,
        "in_app": _is_ours(path),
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
            frames.append(_frame(tb))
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


# ── 4. Logs ──────────────────────────────────────────────────────────────────

LOG_RECORD = re.compile(
    r"(?P<time>\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:,\d{3})?(?:[+-]\d{4})?) "
    r"(?P<level>DEBUG|INFO|WARNING|ERROR|CRITICAL) "
    r"(?P<name><other>|[A-Za-z_][\w.]*)(?: \[(?P<file>\w+\.py):(?P<line>\d{1,5})\])?(?::|$)"
)


@lru_cache(maxsize=1)
def _our_files() -> frozenset[str]:
    return frozenset(
        path.name for root in _our_roots().values() for path in root.rglob("*.py")
    )


@lru_cache(maxsize=1024)
def _logger_name(name: str) -> str:
    """A module that exists in our packages, or the first part of a listed library."""
    parts = name.split(".")
    root = _our_roots().get(parts[0])
    if root is None:
        return parts[0] if parts[0] in LIBRARY_LOGGERS else OTHER
    known, path = [parts[0]], root
    for part in parts[1:]:
        path = path / part
        if not path.is_dir() and not path.with_suffix(".py").is_file():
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


# ── 5. Command, system and checks ────────────────────────────────────────────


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


# ── 6. The last gate ─────────────────────────────────────────────────────────


def _number(value) -> bool:
    return type(value) in (int, float)


def _text(pattern: str):
    return lambda value: isinstance(value, str) and bool(re.fullmatch(pattern, value))


def _command(value) -> bool:
    return isinstance(value, str) and value == command_name(value.split())


def _exceptions(items) -> bool:
    """Shape check of ``exception_list``: every text in it is one of its fixed texts."""
    texts = {MESSAGE_KEPT, *HOOK_MESSAGES, *(text for _, text in FIXED_MESSAGES)}
    return all(
        set(item) == {"type", "value", "mechanism", "stacktrace"}
        and item["value"] in texts
        and re.fullmatch(r"\w+", item["type"])
        and all(
            not os.path.isabs(frame["abs_path"])
            and frame["filename"] == frame["abs_path"].rsplit("/", 1)[-1]
            for frame in item["stacktrace"]["frames"]
        )
        for item in items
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
    "diagnostic_step": _text(r"[\w<>-]+"),  # a function name of ours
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
