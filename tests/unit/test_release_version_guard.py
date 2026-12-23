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


def _release(
    tmp_path,
    version,
    requires=(PIN,),
    *,
    mcp=MCP,
    wheels=1,
    sdist=False,
    declared=None,
    optional=None,
    metadata=None,
    upload=False,
):
    """Run scripts/release.sh over one hand-built wheel, with PyPI offline.

    ``declared`` is project.dependencies (default: the wheel's unmarked requirements),
    ``optional`` is project.optional-dependencies (default: the wheel's extra requirements).
    ``metadata`` replaces text in the wheel's METADATA. ``upload`` runs the whole script
    with a stub build (which also leaves a stray wheel) and a stub twine.
    """
    repo = tmp_path / "test_release_version"
    (repo / "scripts").mkdir(parents=True)
    for name in ("release.sh", "sync_mcp_pin.py"):
        shutil.copy2(ROOT / "scripts" / name, repo / "scripts" / name)
    if declared is None:
        declared = [*(r for r in requires if ";" not in r), MCP]
    offered = {}
    for requirement in requires:
        spec, _, marker = requirement.partition(";")
        if "extra ==" in marker:
            offered.setdefault(marker.split("'")[-2], []).append(spec)
    if optional is None:
        optional = offered
    (repo / "pyproject.toml").write_text(
        f'[project]\nname = "smartmemory"\nversion = "{version}"\n'
        f"dependencies = {json.dumps(list(declared))}\n"
        "[project.optional-dependencies]\n"
        + "".join(f"{k} = {json.dumps(v)}\n" for k, v in optional.items())
    )
    (repo / "dist").mkdir()
    info = f"smartmemory-{version}.dist-info"
    lines = [*requires, *([mcp] if mcp else [])]
    for tag in ("py3", "py2")[:wheels]:
        with zipfile.ZipFile(
            repo / "dist" / f"smartmemory-{version}-{tag}-none-any.whl", "w"
        ) as z:
            z.writestr("smartmemory_app/__init__.py", "")
            text = (
                f"Metadata-Version: 2.4\nName: smartmemory\nVersion: {version}\n"
                + "".join(f"Provides-Extra: {e}\n" for e in offered)
                + "".join(f"Requires-Dist: {r}\n" for r in lines)
            )
            for old, new in (metadata or {}).items():
                assert old in text
                text = text.replace(old, new)
            z.writestr(f"{info}/METADATA", text)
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
    if upload:
        (repo / "dist").rename(repo / "built")
        stubs = {
            "uv": "mkdir -p dist && cp built/*.whl dist/ && : > dist/other-1-py3-none-any.whl",
            "twine": '[ "$1" = --version ] && { echo "twine version 7.0.0"; exit 0; }\n'
            "printf '%s\\n' \"$@\" > uploaded",
        }
        for name, body in stubs.items():
            (repo / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
            (repo / "bin" / name).chmod(0o755)
    return subprocess.run(
        ["bash", "scripts/release.sh", *([] if upload else ["--check-only"])],
        cwd=repo,
        env={
            **os.environ,
            "PATH": str(repo / "bin") + os.pathsep + os.environ["PATH"],
            "PYTHONPATH": str(fixtures),
            "HOME": str(fixtures),
            "TWINE": str(repo / "bin" / "twine"),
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


@pytest.mark.parametrize(
    "requires,metadata,message",
    [
        # No core header at all: the pin only appears in the description.
        (
            (),
            {MCP + "\n": f"{MCP}\n\nRequires-Dist: {PIN}\n"},
            "needs one exact",
        ),
        ((PIN, "smartmemory--core==2.0.29"), None, "needs one exact"),
        ((PIN, PIN), None, "needs one exact"),
        ((PIN, "smartmemory-core[lite]==2.0.29; extra == 'lite'"), None, "disagrees"),
    ],
)
def test_refuses_a_pin_outside_the_headers_or_a_second_pin(
    tmp_path, requires, metadata, message
):
    result = _release(tmp_path, "2.0.28.post1", requires, metadata=metadata)
    assert result.returncode == 1, result.stdout + result.stderr
    assert message in result.stderr


@pytest.mark.parametrize(
    "requirement",
    [
        "smartmemory-core == 2.0.28",
        "smartmemory-core ==2.0.28",
        "smartmemory-core== 2.0.28",
        "smartmemory_core==2.0.28",
        " smartmemory-core==2.0.28",
    ],
)
def test_the_core_pin_has_one_spelling(tmp_path, requirement):
    """smartmemory-core[extras]==X with no spaces, the form the build backend writes."""
    result = _release(tmp_path, "2.0.28", (requirement,))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "needs one exact" in result.stderr


@pytest.mark.parametrize("field,value", [("Name", "other"), ("Version", "2.0.28")])
def test_refuses_a_wheel_whose_headers_say_something_else(tmp_path, field, value):
    header = {"Name": "smartmemory", "Version": "2.0.28.post1"}[field]
    result = _release(
        tmp_path,
        "2.0.28.post1",
        metadata={f"{field}: {header}\n": f"{field}: {value}\n"},
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"METADATA {field}" in result.stderr


@pytest.mark.parametrize(
    "declared",
    [
        ("smartmemory-core[lite]==2.0.28", MCP),
        (PIN, MCP, "click>=8.0"),
        (PIN.replace("2.0.28", "2.0.29"), MCP),
    ],
)
def test_refuses_a_wheel_built_from_other_dependencies(tmp_path, declared):
    result = _release(tmp_path, "2.0.28.post1", declared=declared)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "project.dependencies" in result.stderr


def test_compares_dependencies_by_meaning_not_spelling(tmp_path):
    result = _release(
        tmp_path,
        "2.0.28.post1",
        (PIN, "openai<3,>=1.0.0"),
        declared=(
            "SmartMemory_Core[wikipedia, lite] == 2.0.28",
            "openai>=1.0.0,<3",
            MCP,
        ),
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_uploads_only_the_checked_wheel(tmp_path):
    result = _release(tmp_path, "2.0.28.post1", upload=True)
    assert result.returncode == 0, result.stdout + result.stderr
    uploaded = (tmp_path / "test_release_version" / "uploaded").read_text().split()
    assert uploaded == [
        "upload",
        "--non-interactive",
        "dist/smartmemory-2.0.28.post1-py3-none-any.whl",
    ]
    assert result.stdout.rstrip().endswith(
        "gh workflow run fresh-install.yml -R smartmemory/smart-memory "
        "-f published_version=2.0.28.post1"
    )


LITE_CORE = "smartmemory-core[lite]"
LIMIT = "tokenizers>=0.15,<1"
LITE = {"lite": [LITE_CORE, LIMIT]}
BUILT_CORE = f"{LITE_CORE}; extra == 'lite'"
BUILT_LIMIT = "tokenizers<1,>=0.15; extra == 'lite'"


def test_accepts_the_extras_as_the_build_writes_them(tmp_path):
    result = _release(
        tmp_path, "2.0.28.post1", (PIN, BUILT_CORE, BUILT_LIMIT), optional=LITE
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_accepts_an_extra_requirement_with_its_own_marker(tmp_path):
    """The build wraps the requirement's marker in parentheses and lowercases the extra."""
    result = _release(
        tmp_path,
        "2.0.28.post1",
        (
            PIN,
            "a>=1; (sys_platform == 'win32' or python_version < '3.12') and extra == 'my-extra'",
        ),
        optional={
            "My_Extra": ['a >= 1; sys_platform == "win32" or python_version < "3.12"']
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    "built,message",
    [
        ((), "does not offer the extras ['lite']"),
        ((BUILT_CORE,), "Only in the source"),
        ((BUILT_LIMIT,), "Only in the source"),
        ((BUILT_CORE, "tokenizers>=0.15; extra == 'lite'"), "Only in the source"),
        ((BUILT_CORE, "tokenizers<1,>=0.15; extra == 'tui'"), "Only in the wheel"),
        (
            (BUILT_CORE, BUILT_LIMIT, "extra-thing; extra == 'lite'"),
            "Only in the wheel",
        ),
    ],
    ids=["no-extra", "no-limit", "no-core", "other-limit", "other-extra", "more"],
)
def test_refuses_a_wheel_whose_extras_differ_from_the_source(tmp_path, built, message):
    result = _release(tmp_path, "2.0.28.post1", (PIN, *built), optional=LITE)
    assert result.returncode == 1, result.stdout + result.stderr
    assert message in result.stderr


def test_refuses_extra_requirements_without_the_extra_being_offered(tmp_path):
    result = _release(
        tmp_path,
        "2.0.28.post1",
        (PIN, BUILT_CORE, BUILT_LIMIT),
        optional=LITE,
        metadata={"Provides-Extra: lite\n": ""},
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "does not offer the extras ['lite']" in result.stderr
