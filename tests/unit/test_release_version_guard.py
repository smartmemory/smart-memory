"""The release guard on the wrapper version and its core pin, run on a real small wheel."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

ROOT = Path(__file__).parents[2]
PIN = "smartmemory-core[lite,wikipedia]==2.0.28"
MCP = "smartmemory-mcp==2.0.13"


def _release(tmp_path, version, requires=(PIN,), *, mcp=MCP, wheels=1, sdist=False):
    """Run scripts/release.sh --check-only over one hand-built wheel, with PyPI offline."""
    repo = tmp_path / "test_release_version"
    (repo / "scripts").mkdir(parents=True)
    for name in ("release.sh", "sync_mcp_pin.py"):
        shutil.copy2(ROOT / "scripts" / name, repo / "scripts" / name)
    (repo / "pyproject.toml").write_text(
        f'[project]\nname = "smartmemory"\nversion = "{version}"\n'
        f'dependencies = ["{MCP}"]\n'
    )
    (repo / "dist").mkdir()
    info = f"smartmemory-{version}.dist-info"
    lines = [*requires, *([mcp] if mcp else [])]
    for tag in ("py3", "py2")[:wheels]:
        with zipfile.ZipFile(
            repo / "dist" / f"smartmemory-{version}-{tag}-none-any.whl", "w"
        ) as z:
            z.writestr("smartmemory_app/__init__.py", "")
            z.writestr(
                f"{info}/METADATA",
                f"Metadata-Version: 2.4\nName: smartmemory\nVersion: {version}\n"
                + "".join(f"Requires-Dist: {r}\n" for r in lines),
            )
            z.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n")
            z.writestr(f"{info}/RECORD", "")
    if sdist:
        (repo / "dist" / f"smartmemory-{version}.tar.gz").write_bytes(b"")
    fixtures = repo / "fixtures"
    fixtures.mkdir()
    pypi = {"info": {"version": "2.0.13"}, "releases": {"2.0.13": [{}]}}
    (fixtures / "sitecustomize.py").write_text(
        "import io, urllib.request\n"
        f"urllib.request.urlopen = lambda *a, **kw: io.BytesIO({json.dumps(pypi).encode()!r})\n"
    )
    (repo / "bin").mkdir()
    (repo / "bin" / "python3").symlink_to(sys.executable)
    return subprocess.run(
        ["bash", "scripts/release.sh", "--check-only"],
        cwd=repo,
        env={
            **os.environ,
            "PATH": str(repo / "bin") + os.pathsep + os.environ["PATH"],
            "PYTHONPATH": str(fixtures),
        },
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("version", ["2.0.28", "2.0.28.post1", "2.0.28.post12"])
def test_accepts_core_pin_or_its_post_release(tmp_path, version):
    result = _release(tmp_path, version)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "pins core ==2.0.28" in result.stdout


def test_accepts_the_unversioned_lite_extra_beside_the_exact_pin(tmp_path):
    result = _release(
        tmp_path, "2.0.28.post1", (PIN, "smartmemory-core[lite]; extra == 'lite'")
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    "version",
    [
        "2.0.28.dev1",
        "2.0.28.post1.dev1",
        "2.0.28rc1",
        "2.0.28a1",
        "2.0.28+local",
        "2.0.28.post1+local",
        "2.0.28.post",
        "2.0.28.post0",
        "2.0.28.post01",
        "2.0.29.post1",
        "2.0.2.post1",
    ],
)
def test_refuses_any_other_version(tmp_path, version):
    result = _release(tmp_path, version)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "does not match its core pin" in result.stderr


@pytest.mark.parametrize(
    "version,requires",
    [
        ("2.0.28.post1", ("smartmemory-core==2.0.28.post1",)),
        ("2.0.28.post1", ()),
        ("2.0.28.post1", ("smartmemory-core",)),
        ("2.0.28.post1", ("smartmemory-core>=2.0.28",)),
        ("2.0.28.post1", ("smartmemory-core==2.0.*",)),
        ("2.0.28.post1", ("smartmemory-core==2.0.28,>=2.0",)),
        ("2.0.28.post1", ("smartmemory-core==2.0.28+local",)),
        ("2.0.28.post1", ("smartmemory-core==2.0.28; extra == 'lite'",)),
        ("2.0.28.post1", ("smartmemory-core-extras==2.0.28",)),
    ],
)
def test_refuses_a_missing_or_inexact_core_pin(tmp_path, version, requires):
    result = _release(tmp_path, version, requires)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "needs one exact smartmemory-core==X pin" in result.stderr


def test_refuses_an_extra_that_pins_another_core(tmp_path):
    result = _release(
        tmp_path,
        "2.0.28.post1",
        (PIN, "smartmemory-core[lite]==2.0.29; extra == 'lite'"),
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "disagrees" in result.stderr


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"sdist": True}, "sdist present"),
        ({"wheels": 2}, "expected exactly one"),
        ({"mcp": "smartmemory-mcp==2.0.12"}, "current exact MCP pin"),
    ],
)
def test_other_guards_still_hold_for_a_post_release(tmp_path, kwargs, message):
    result = _release(tmp_path, "2.0.28.post1", **kwargs)
    assert result.returncode == 1, result.stdout + result.stderr
    assert message in result.stderr
