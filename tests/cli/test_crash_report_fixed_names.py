"""BUG-LITE-CRASH-REPORT-CARRIES-USER-TEXT-1 round 2: only fixed names leave, off clears.

A file, function, class or logger name is sent when it is written in the standard library,
in SmartMemory or in a package Lite depends on. Every value here is made up.
"""

import json
import logging
import re
import sys
import sysconfig
import tomllib
import types
from pathlib import Path

import click
import pytest

from smartmemory_app import crash_reporter as reporter
from smartmemory_app import report_outbox as outbox
from smartmemory_app import report_names as names
from smartmemory_app import report_schema as schema
from tests.cli.test_crash_report_no_user_text import (  # noqa: F401 (fixtures)
    PRIVATE,
    data_dir,
    leaked,
    sent,
)

SITE = Path(sysconfig.get_path("purelib"))
STDLIB = Path(sysconfig.get_path("stdlib"))
RAISE = "def {name}(error):\n    raise error\n"


def raised(filename, error=None, name="walnut", module="click.core") -> BaseException:
    """An error that went through run-time code claiming to be ``name`` in ``filename``."""
    space = {"__name__": module}
    exec(compile(RAISE.format(name=name), str(filename), "exec"), space)
    try:
        space[name](error or ValueError(PRIVATE))
    except BaseException as exc:
        return exc


def clear_caches():
    for module in (names, schema):
        for cached in vars(module).values():
            if hasattr(cached, "cache_clear"):
                cached.cache_clear()


def frames(row) -> list[dict]:
    return row["properties"]["$exception_list"][0]["stacktrace"]["frames"]


# ── Files ────────────────────────────────────────────────────────────────────

FOREIGN = {
    "own package in site-packages": SITE / "Quillfeather/zloty.py",
    "own module in site-packages": SITE / "Tobiasz.py",
    "own file inside a listed package": SITE / "click/Tobiasz.py",
    "own file beside the standard library": STDLIB / "Tobiasz.py",
    "own file inside a standard package": STDLIB / "json/Tobiasz.py",
    "own file inside our package": Path(schema.__file__).parent / "Tobiasz.py",
    "frozen name": "<frozen Tobiasz.walnut>",
    "frozen name under a standard one": "<frozen importlib.Tobiasz>",
    "relative path": "build/lib/smartmemory/Tobiasz.py",
}


@pytest.mark.parametrize("where", FOREIGN)
def test_a_file_outside_the_list_has_no_name(sent, where):  # noqa: F811
    reporter.report_exception(raised(FOREIGN[where]), source="cli")
    assert leaked(sent[0]) == []
    assert frames(sent[0])[-1] == {
        "filename": "<other>",
        "abs_path": "<other>",
        "function": "<other>",
        "lineno": 0,
        "in_app": False,
        "platform": "python",
    }


def test_a_real_private_package_in_site_packages_has_no_name(
    sent,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    """Installed the way pip installs it, with metadata and a RECORD of its files."""
    root = tmp_path / "site-packages"
    package = root / "quillfeather"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        "class TobiaszError(ValueError): pass\n"
        "def walnut():\n    raise TobiaszError('cradle')\n"
    )
    info = root / "quillfeather-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: quillfeather\n")
    (info / "RECORD").write_text("quillfeather/__init__.py,,\n")
    monkeypatch.syspath_prepend(str(root))
    monkeypatch.setattr("site.getsitepackages", lambda: [str(root)])
    clear_caches()
    import quillfeather

    try:
        quillfeather.walnut()
    except ValueError as exc:
        reporter.report_exception(exc, source="cli")
    finally:
        sys.modules.pop("quillfeather")
    assert leaked(sent[0]) == []
    item = sent[0]["properties"]["$exception_list"][0]
    assert item["type"] == "ValueError"


# ── Functions ────────────────────────────────────────────────────────────────

KNOWN = {
    "dependency": (click.core.__file__, "click/core.py"),
    "standard library": (json.decoder.__file__, "json/decoder.py"),
    "ours": (schema.__file__, "smartmemory_app/report_schema.py"),
    "frozen": ("<frozen importlib._bootstrap>", "<frozen importlib._bootstrap>"),
}


@pytest.mark.parametrize("where", KNOWN)
def test_a_run_time_function_name_does_not_pass(sent, where):  # noqa: F811
    filename, label = KNOWN[where]
    reporter.report_exception(raised(filename), source="cli", context={"doctor": []})
    assert leaked(sent[0]) == []
    assert frames(sent[0])[-1]["abs_path"] == label
    assert frames(sent[0])[-1]["function"] == "<other>"


def test_a_renamed_code_object_does_not_pass(sent):  # noqa: F811
    def original():
        raise ValueError(PRIVATE)

    code = original.__code__.replace(
        co_name="Tobiasz", co_qualname="Tobiasz", co_filename=click.core.__file__
    )
    try:
        types.FunctionType(code, {"PRIVATE": PRIVATE})()
    except ValueError as exc:
        reporter.report_exception(exc, source="cli")
    assert leaked(sent[0]) == []


def test_names_written_in_the_file_still_leave(sent):  # noqa: F811
    try:
        json.loads("{")
    except ValueError as exc:
        reporter.report_exception(exc, source="cli")
    item = sent[0]["properties"]["$exception_list"][0]
    assert item["type"] == "JSONDecodeError"
    assert [(f["abs_path"], f["function"]) for f in frames(sent[0])[1:]] == [
        ("json/__init__.py", "loads"),
        ("json/decoder.py", "decode"),
        ("json/decoder.py", "raw_decode"),
    ]


def test_the_compiled_core_keeps_its_names(sent, tmp_path, monkeypatch):  # noqa: F811
    """The published core has no source files, and its code says build/lib/smartmemory/..."""
    import py_compile

    root = tmp_path / "smartmemory"
    (root / "graph").mkdir(parents=True)
    source = tmp_path / "search.py"
    source.write_text(RAISE.format(name="find_it"))
    built = "build/lib/smartmemory/graph/search.py"
    py_compile.compile(str(source), cfile=str(root / "graph/search.pyc"), dfile=built)
    for module in (names, schema):
        monkeypatch.setattr(module, "our_roots", lambda: {"smartmemory": root})
    clear_caches()
    for name in ("find_it", "walnut"):
        reporter.report_exception(
            raised(built, name=name), source="cli", dedupe_key=name
        )
    assert [frames(row)[-1]["abs_path"] for row in sent] == [
        "smartmemory/graph/search.py"
    ] * 2
    assert [frames(row)[-1]["function"] for row in sent] == ["find_it", "<other>"]
    assert schema._logger_name("smartmemory.graph.search") == "smartmemory.graph.search"
    clear_caches()


# ── Exception classes ────────────────────────────────────────────────────────


@pytest.mark.parametrize("module", ["click.core", "json", "builtins", "sqlite3"])
def test_a_run_time_class_name_does_not_pass(sent, monkeypatch, module):  # noqa: F811
    kind = type("Tobiasz", (ValueError,), {"__module__": module})
    monkeypatch.setattr(sys.modules[module], "Tobiasz", kind, raising=False)
    reporter.report_exception(kind(PRIVATE), source="cli")
    assert leaked(sent[0]) == []
    assert sent[0]["properties"]["$exception_list"][0]["type"] == "ValueError"


def test_odd_entries_in_sys_modules_do_not_lose_the_report(sent, monkeypatch):  # noqa: F811
    monkeypatch.setitem(sys.modules, "odd_object", object())
    monkeypatch.setitem(sys.modules, "odd_none", None)
    kind = type("Tobiasz", (ValueError,), {"__module__": ["odd"]})
    reporter.report_exception(kind(PRIVATE), source="cli")
    assert sent[0]["properties"]["$exception_list"][0]["type"] == "ValueError"
    assert leaked(sent[0]) == []


def test_library_class_names_still_leave():
    import socket
    import sqlite3
    import ssl
    import zlib

    import httpx
    import openai

    request = httpx.Request("GET", "http://x.test")
    known = [
        KeyError(),
        ExceptionGroup("x", [KeyError()]),
        sqlite3.OperationalError(),
        socket.gaierror(),
        ssl.SSLCertVerificationError(),
        zlib.error(),
        httpx.ConnectError("x"),
        openai.APIConnectionError(request=request),
        click.UsageError("x"),
        outbox.ManualCapReached(),
    ]
    assert [schema.class_name(exc) for exc in known] == [
        type(exc).__name__ for exc in known
    ]


# ── The last gate, on its own ────────────────────────────────────────────────


def _good(sent) -> dict:  # noqa: F811
    try:
        json.loads("{")
    except ValueError as exc:
        reporter.report_exception(exc, source="cli", context={"doctor": []})
    return sent[0]["properties"]


def _frame(**change):
    def apply(props):
        frames({"properties": props})[-1].update(change)

    return apply


def _item(**change):
    return lambda props: props["$exception_list"][0].update(change)


BAD = {
    "private file": _frame(abs_path="Tobiasz/a.py", filename="a.py"),
    "private file in a listed package": _frame(
        abs_path="click/Tobiasz.py", filename="Tobiasz.py"
    ),
    "climbing path": _frame(abs_path="click/../Tobiasz.py", filename="Tobiasz.py"),
    "function": _frame(function="Tobiasz"),
    "function of another file": _frame(function="exception_list"),
    "file name": _frame(filename="Tobiasz.py"),
    "line": _frame(lineno="Tobiasz"),
    "platform": _frame(platform="Tobiasz"),
    "extra frame field": _frame(vars="Tobiasz"),
    "class": _item(type="Tobiasz"),
    "mechanism": _item(mechanism={"handled": True, "synthetic": False, "t": "Tobiasz"}),
    "stack trace": lambda props: props["$exception_list"][0]["stacktrace"].update(
        note="Tobiasz"
    ),
}


@pytest.mark.parametrize("what", BAD)
def test_the_last_gate_drops_a_name_it_does_not_know(sent, what):  # noqa: F811
    props = _good(sent)
    assert "$exception_list" in schema.outgoing("$exception", props)
    BAD[what](props)
    kept = schema.outgoing("$exception", props)
    assert "$exception_list" not in kept
    assert leaked(kept) == []


def test_the_last_gate_checks_the_diagnostic_step(sent):  # noqa: F811
    props = _good(sent)
    assert schema.outgoing("$exception", props)["diagnostic_step"] == "cli"
    kept = schema.outgoing("$exception", {**props, "diagnostic_step": "Tobiasz"})
    assert "diagnostic_step" not in kept


# ── The list ─────────────────────────────────────────────────────────────────


def test_the_list_covers_every_declared_dependency():
    project = tomllib.loads(
        (Path(__file__).parents[2] / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]
    declared = {
        re.match(r"[A-Za-z0-9-]+", row)[0].lower() for row in project["dependencies"]
    }
    listed = {dist for row in names.PACKAGES.values() for dist in row.split()}
    assert declared - listed == {"smartmemory-core"}  # One of OUR_PACKAGES.
    assert not set(names.PACKAGES) & {*sys.stdlib_module_names, *schema.OUR_PACKAGES}


def test_logger_names_come_from_the_same_list(sent, data_dir):  # noqa: F811
    assert schema.LIBRARY_LOGGERS <= {*names.PACKAGES, "asyncio"}
    row = "2026-12-28T09:00:00+0800 INFO {}: x\n"
    loggers = ("Tobiasz", "smartmemory.Tobiasz", "httpx.Tobiasz", "asyncio")
    (data_dir / "cli-debug.log").write_text("".join(row.format(n) for n in loggers))
    reporter.report_exception(RuntimeError("x"), source="cli")
    sent_names = [
        line.split()[2] for line in sent[0]["properties"]["log_tail_cli"].splitlines()
    ]
    assert sent_names == ["<other>", "smartmemory", "httpx", "asyncio"]


# ── Exception groups ─────────────────────────────────────────────────────────


def test_children_of_an_exception_group_leak_nothing(sent):  # noqa: F811
    child = raised(
        SITE / "Quillfeather.py", type("Tobiasz", (ValueError,), {})("zloty")
    )
    child.add_note(PRIVATE)
    nested = ExceptionGroup(PRIVATE, [child, KeyError(PRIVATE)])
    reporter.report_exception(
        raised("walnut.py", ExceptionGroup(PRIVATE, [nested])), source="daemon"
    )
    assert leaked(sent[0]) == []
    items = sent[0]["properties"]["$exception_list"]
    assert [item["type"] for item in items] == ["ExceptionGroup"]


# ── Off clears the outbox ────────────────────────────────────────────────────

SENDERS = {
    "exception": lambda: reporter.report_exception(RuntimeError("x"), source="cli"),
    "event": lambda: reporter.report_event("tour_degraded", {}, dedupe_key="k"),
    "manual": lambda: reporter.send_support_report({"doctor": "x"}),
    "flush": lambda: reporter.flush_outbox(),
}


@pytest.mark.parametrize("sender", SENDERS)
def test_off_deletes_every_file_with_report_text(sent, monkeypatch, sender):  # noqa: F811
    root = outbox.directory()
    outbox.enqueue({"properties": {"report_id": "waiting"}}, "waiting", 0)
    for name in ("a.json.1f.corrupt", "b.tmp", "c.1.1.sending", "d.v9"):
        (root / name).write_text(PRIVATE, encoding="utf-8")
    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", "0")
    SENDERS[sender]()
    # What stays holds hashes, counts and times: the daily limits survive the switch.
    assert {path.name for path in root.iterdir()} <= {".queue.lock", ".reservations"}
    assert leaked([p.read_text() for p in root.iterdir()]) == []
    assert sent == []


def test_off_waits_for_the_lock_and_never_raises(sent, monkeypatch, caplog):  # noqa: F811
    from filelock import FileLock

    root = outbox.directory()
    outbox.enqueue({"properties": {"report_id": "waiting"}}, "waiting", 0)
    monkeypatch.setenv("SMARTMEMORY_CRASH_REPORTS", "0")
    with FileLock(str(root / ".queue.lock")):
        assert SENDERS["exception"]().status == "disabled"
        assert (root / "waiting.json").exists()
    assert any(r.levelno == logging.WARNING for r in caplog.records)
    SENDERS["exception"]()
    assert not (root / "waiting.json").exists()


def test_a_test_run_never_clears_the_real_outbox(sent, monkeypatch):  # noqa: F811
    root = outbox.directory()
    outbox.enqueue({"properties": {"report_id": "waiting"}}, "waiting", 0)
    monkeypatch.delenv("SMARTMEMORY_CRASH_REPORTS_IN_TESTS")
    for send in SENDERS.values():
        send()
    assert (root / "waiting.json").exists()


def test_off_through_a_linked_outbox_deletes_only_our_own_files(tmp_path):
    other = tmp_path / "somebody"
    other.mkdir()
    keep = [other / name for name in ("thesis.txt", "notes.json", "old.tmp")]
    ours = [other / ("a" * 64 + end) for end in (".json", ".json.1f.corrupt", ".tmp")]
    for path in keep + ours:
        path.write_text("words")
    root = tmp_path / "report-outbox"
    root.symlink_to(other, target_is_directory=True)
    outbox.discard(root)
    assert all(path.exists() for path in keep)
    assert not any(path.exists() for path in ours)
