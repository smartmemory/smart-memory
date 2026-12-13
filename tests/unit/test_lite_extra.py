"""PKG-LITE-AS-EXTRA-1: Lite is an opt-in extra and the hosted service is the default.

Mechanism tests: which modules count as Lite, what the CLI prints with Lite
missing (one message, exit 1, no traceback, config untouched), and the setup
prompt order and default. The real-install proof is in the unit's realuse/ run.
"""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from smartmemory_app import lite_extra
from smartmemory_app.config import SmartMemoryConfig, config_path, save_config

pytestmark = pytest.mark.real_first_run

INSTALL = 'pip install "smartmemory[lite]"'


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for var in ("SMARTMEMORY_MODE", "SMARTMEMORY_API_KEY", "SMARTMEMORY_API_URL"):
        monkeypatch.delenv(var, raising=False)
    yield tmp_path


def _without(monkeypatch, *absent: str) -> None:
    """Make find_spec report ``absent`` modules as not installed."""
    real = lite_extra.importlib.util.find_spec

    def fake(name, *args, **kwargs):
        return None if name in absent else real(name, *args, **kwargs)

    monkeypatch.setattr(lite_extra.importlib.util, "find_spec", fake)


# ── which modules count ──────────────────────────────────────────────────────


def test_missing_vector_index_or_both_runtimes_means_lite_missing(monkeypatch):
    _without(monkeypatch, "usearch", "onnxruntime", "sentence_transformers")
    assert lite_extra.missing_lite_modules() == ["usearch", "onnxruntime"]
    assert not lite_extra.lite_installed()


def test_torch_runtime_stands_in_for_onnx(monkeypatch):
    _without(monkeypatch, "onnxruntime", "tokenizers")
    real = lite_extra.importlib.util.find_spec
    monkeypatch.setattr(
        lite_extra.importlib.util,
        "find_spec",
        lambda name, *a, **k: object()
        if name in ("sentence_transformers", "usearch")
        else (None if name in ("onnxruntime", "tokenizers") else real(name, *a, **k)),
    )
    assert lite_extra.missing_lite_modules() == []


def test_message_names_the_exact_install_command():
    msg = lite_extra.lite_missing_message(["usearch"])
    assert INSTALL in msg
    assert "smartmemory setup --mode remote" in msg
    assert "missing: usearch" in msg


# ── CLI with Lite missing ────────────────────────────────────────────────────


def test_local_config_without_lite_prints_one_message_and_leaves_config(monkeypatch):
    """An upgraded Lite user whose env lacks the extra: clear message, exit 1, no change."""
    from smartmemory_app.cli import cli

    save_config(SmartMemoryConfig(mode="local"))
    before = config_path().read_bytes()
    _without(
        monkeypatch, "usearch", "onnxruntime", "tokenizers", "sentence_transformers"
    )
    result = CliRunner().invoke(cli, ["--quiet", "search", "hello"])
    assert result.exit_code == 1, result.output
    assert INSTALL in result.output
    assert "Traceback" not in result.output
    assert config_path().read_bytes() == before


def test_command_before_setup_writes_nothing_and_points_to_setup(monkeypatch):
    from smartmemory_app.cli import cli

    result = CliRunner().invoke(cli, ["--quiet", "search", "hello"], input="")
    assert result.exit_code == 1, result.output
    assert "smartmemory setup" in result.output
    assert INSTALL in result.output
    assert "Traceback" not in result.output
    assert not config_path().exists()


def test_get_memory_local_without_lite_raises_lite_error(monkeypatch):
    from smartmemory_app import storage
    from smartmemory_app.config import UnconfiguredError

    save_config(SmartMemoryConfig(mode="local"))
    monkeypatch.setattr(storage, "_memory", None)
    _without(monkeypatch, "usearch")
    with pytest.raises(lite_extra.LiteNotInstalledError) as exc:
        storage.get_memory()
    assert isinstance(exc.value, UnconfiguredError)  # local API maps it to 503
    assert INSTALL in str(exc.value)


# ── setup ────────────────────────────────────────────────────────────────────


def test_setup_prompt_lists_hosted_first_and_defaults_to_it(monkeypatch):
    from smartmemory_app import setup

    seen = {}
    monkeypatch.setattr(
        setup, "_setup_remote", lambda *a, **k: seen.setdefault("remote", True)
    )
    monkeypatch.setattr(
        setup, "_setup_local", lambda *a, **k: pytest.fail("chose local")
    )
    result = CliRunner().invoke(_click_flow(setup), [], input="\n")
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    first = next(i for i, ln in enumerate(lines) if ln.strip().startswith("1."))
    assert "Hosted" in lines[first]
    assert "Local" in lines[first + 1]
    assert seen == {"remote": True}


def _click_flow(setup_module):
    import click

    @click.command()
    def run():
        setup_module._setup_click(None, None)

    return run


def test_setup_local_without_lite_stops_before_any_write(monkeypatch):
    from smartmemory_app import setup

    _without(
        monkeypatch, "usearch", "onnxruntime", "tokenizers", "sentence_transformers"
    )
    monkeypatch.setattr(
        setup, "_setup_local", lambda *a, **k: pytest.fail("wrote config")
    )
    result = CliRunner().invoke(_click_flow(setup), [], input="2\n")
    assert result.exit_code == 1, result.output
    assert INSTALL in result.output
    assert "Traceback" not in result.output
    assert not config_path().exists()


def test_setup_mode_local_flag_without_lite_stops(monkeypatch):
    from smartmemory_app import setup

    _without(
        monkeypatch, "usearch", "onnxruntime", "tokenizers", "sentence_transformers"
    )
    result = CliRunner().invoke(setup.setup, ["--mode", "local", "--yes"])
    assert result.exit_code == 1, result.output
    assert INSTALL in result.output
    assert not config_path().exists()


def test_setup_yes_without_mode_picks_the_hosted_service():
    from smartmemory_app import setup

    result = CliRunner().invoke(setup.setup, ["--yes"])
    assert result.exit_code == 1, result.output
    assert "Remote setup with --yes needs an API key." in result.output
    assert INSTALL in result.output
    assert not config_path().exists()


def test_native_check_on_a_service_install_names_the_extra_and_fails_nothing(
    monkeypatch,
):
    from smartmemory_app import install_check

    _without(monkeypatch, "usearch")
    rows = install_check.native_library_checks()
    assert not [row for row in rows if "FAIL:" in row], rows
    assert any(lite_extra.LITE_INSTALL_CMD in row for row in rows), rows
    assert not any(row.startswith("Native usearch") for row in rows), rows
