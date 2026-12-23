"""scripts/check_install.sh refuses wrong inputs before it installs or runs anything."""

from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "check_install.sh"
GOOD = {
    "WRAPPER_VERSION": "2.0.28.post1",
    "CORE_VERSION": "2.0.28",
    "MCP_VERSION": "2.0.13",
    "UPGRADE_FROM": "2.0.28",
}


def run(*args, **changes):
    env = {"PATH": "/usr/bin:/bin", **GOOD, **changes}
    return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize(
    "changes",
    [{}, {"WRAPPER_VERSION": "2.0.28", "MCP_VERSION": "2.0.12", "UPGRADE_FROM": "2.0.27"}],
    ids=["real", "trial"],
)
def test_right_inputs_are_accepted(changes):
    result = run("--check-inputs", **changes)
    assert result.returncode == 0, result.stderr
    assert "nothing installed or run" in result.stdout


@pytest.mark.parametrize(
    "name,value",
    [
        ("WRAPPER_VERSION", ""),
        ("WRAPPER_VERSION", "2.0.28.post0"),
        ("WRAPPER_VERSION", "2.0.28rc1"),
        ("WRAPPER_VERSION", "2.0.*"),
        ("CORE_VERSION", "2.0.28.post1"),
        ("CORE_VERSION", "2.0"),
        ("MCP_VERSION", ""),
        ("MCP_VERSION", "2.0.13; touch pwned"),
        ("MCP_VERSION", "2.0.13\n--index-url=x"),
        ("UPGRADE_FROM", "latest"),
        ("UPGRADE_FROM", "2.0.28.post1"),
        ("UPGRADE_FROM", "2.0.29"),
        ("UPGRADE_FROM_CORE", "$(id)"),
        ("UPGRADE_FROM_MCP", "2.0"),
    ],
)
def test_wrong_input_is_refused(name, value):
    result = run("--check-inputs", **{name: value})
    assert result.returncode == 2
    assert result.stderr.startswith("FATAL:") and name in result.stderr
    assert result.stdout == ""


def test_extra_argument_is_refused():
    result = run("wheels", "--mcp")
    assert result.returncode == 2
    assert "usage:" in result.stderr
