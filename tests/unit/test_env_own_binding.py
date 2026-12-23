"""BUG-LITE-WARNS-ABOUT-OWN-SETTING-1: the billing mode SmartMemory binds itself is not inherited.

Every Lite entry sets ``SMARTMEMORY_BILLING_MODE=local`` before the CLI checks the shell, so
the check must not report that value. Any other value was set by the user.
"""

import os
import subprocess
import sys

import pytest
from smartmemory.billing.mode import BILLING_MODE_ENV, BillingMode

from smartmemory_app import env_pin, env_sources
from smartmemory_app.env_sources import inherited_vars

CLI = "from smartmemory_app.cli import main; main()"
# A parent that binds, then starts `sm config` as a child with its own environment.
CHILD = (
    "import subprocess, sys\n"
    "from smartmemory_app.billing_mode import bind_lite_billing_mode\n"
    "bind_lite_billing_mode()\n"
    f"sys.exit(subprocess.run([sys.executable, '-c', {CLI!r}, 'config']).returncode)\n"
)
# Bind then load_config, the order of every non-CLI entry, and print the resulting mode.
BIND_THEN_LOAD = (
    "from smartmemory_app.billing_mode import bind_lite_billing_mode\n"
    "bind_lite_billing_mode()\n"
    "from smartmemory_app.config import load_config\n"
    "load_config()\n"
    "from smartmemory.billing.mode import resolve_billing_mode\n"
    "print('MODE=' + resolve_billing_mode().value)\n"
)


@pytest.fixture
def clean(tmp_path, monkeypatch):
    """A shell with no SMARTMEMORY_* at all, an empty HOME and config dir."""
    for name in list(os.environ):
        if name.startswith("SMARTMEMORY_"):
            monkeypatch.delenv(name)
    for sub in ("home", "xdg", "proj"):
        (tmp_path / sub).mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.chdir(tmp_path / "proj")
    monkeypatch.setattr(env_pin, "_applied", False)
    monkeypatch.setattr(env_sources, "_pre_pin_names", None)
    return tmp_path


def _python(code, *args):
    out = subprocess.run(
        [sys.executable, "-c", code, *args],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    return out


@pytest.mark.parametrize(
    "code,args", [(CLI, ("config",)), (CHILD, ())], ids=["entry", "child"]
)
def test_clean_shell_prints_no_warning(clean, code, args):
    out = _python(code, *args)
    assert "has not reviewed" not in out.stderr
    assert BILLING_MODE_ENV not in out.stdout + out.stderr


def test_user_set_enforce_is_reported(clean, monkeypatch):
    monkeypatch.setenv(BILLING_MODE_ENV, "enforce")
    out = _python(CLI, "config")
    assert "has not reviewed" in out.stderr and BILLING_MODE_ENV in out.stderr
    assert "enforce" not in out.stderr, "values are never printed"


def test_own_binding_matches_core():
    assert env_sources.OWN_BINDINGS == {BILLING_MODE_ENV: BillingMode.LOCAL.value}


def test_env_check_loads_without_core_billing():
    _python(
        "import sys\n"
        "sys.modules['smartmemory.billing.mode'] = None  # importing it now raises\n"
        "import smartmemory_app.cli, smartmemory_app.env_pin\n"
    )


def test_only_the_billing_value_is_read():
    read = []

    class Environ(dict):
        def __getitem__(self, name):
            read.append(name)
            return super().__getitem__(name)

        def items(self):
            raise AssertionError("values read")

    environ = Environ({"SMARTMEMORY_API_KEY": "x", BILLING_MODE_ENV: "local"})
    assert env_sources.inherited_names(environ) == ["SMARTMEMORY_API_KEY"]
    assert read == [BILLING_MODE_ENV]


def test_own_binding_is_not_listed(clean):
    assert inherited_vars({BILLING_MODE_ENV: "local"}, clean / "home") == []
    listed = inherited_vars({BILLING_MODE_ENV: "enforce"}, clean / "home")
    assert [v.name for v in listed] == [BILLING_MODE_ENV]


@pytest.mark.parametrize("shell", [None, "local", "enforce"])
def test_stored_ignore_leaves_local(clean, monkeypatch, shell):
    env_pin.set_decision(BILLING_MODE_ENV, "ignore")
    if shell:
        monkeypatch.setenv(BILLING_MODE_ENV, shell)
    assert "MODE=local" in _python(BIND_THEN_LOAD).stdout


@pytest.mark.parametrize("decision,value", [("use", None), ("override", "enforce")])
def test_kept_value_stays(clean, monkeypatch, decision, value):
    env_pin.set_decision(BILLING_MODE_ENV, decision, value)
    monkeypatch.setenv(BILLING_MODE_ENV, "enforce")
    assert "MODE=enforce" in _python(BIND_THEN_LOAD).stdout
