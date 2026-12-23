"""scripts/fresh_install_check.py: the extra rule read from wheel metadata, and the fake server."""

import importlib.util
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "fresh_install_check.py"
spec = importlib.util.spec_from_file_location("fresh_install_check", SCRIPT)
fic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fic)

KEY = "k"
WORKSPACE = fic.FAKE_ME["default_team_id"]


def wheel(tmp_path, metadata):
    path = tmp_path / "smartmemory-9.9.9-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("smartmemory-9.9.9.dist-info/METADATA", metadata)
    return path


@pytest.mark.parametrize(
    "metadata,offered",
    [
        ("Name: smartmemory\nProvides-Extra: dev\nProvides-Extra: lite\n", True),
        ("Name: smartmemory\nProvides-Extra: dev\n\nProvides-Extra: lite\n", False),
    ],
    ids=["header", "only-in-description"],
)
def test_lite_extra_is_read_from_the_metadata_headers(tmp_path, metadata, offered):
    path = wheel(tmp_path, metadata)
    want = f"{path}[lite]" if offered else str(path)
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--lite-spec", str(path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (result.returncode, result.stdout) == (0, want + "\n"), result.stderr


@pytest.fixture
def fake():
    server = fic.FakeService()
    yield server
    server.server.server_close()


def call(fake, method, path, body=None):
    return fake.answer(fic.Request(method, path, f"Bearer {KEY}", WORKSPACE, body))


def round_trip(fake, context):
    code, saved = call(
        fake, "POST", "/memory/ingest", {"content": "note", "context": context}
    )
    assert code == 200
    item = f"/memory/{saved['item_id']}"
    code, got = call(fake, "GET", item)
    assert (code, got["content"], got["workspace_id"], got["tenant_id"]) == (
        200,
        "note",
        WORKSPACE,
        "tenant_fake",
    )
    code, found = call(fake, "POST", "/memory/search", {"query": "note", "top_k": 20})
    assert [r["item_id"] for r in found["results"]] == [saved["item_id"]]
    assert call(fake, "DELETE", item)[0] == 200
    assert call(fake, "GET", item)[0] == 404


def test_fake_server_answers_the_round_trip_and_the_check_accepts_it(fake):
    round_trip(fake, {"origin": "cli:add", "memory_type": "episodic"})
    fake.seen.pop()  # the read after delete above is this test's own
    fic.check_round_trip(fake, KEY)


def test_check_refuses_a_save_with_the_wrong_body(fake):
    round_trip(fake, {"origin": "cli:add"})
    with pytest.raises(fic.StepFailed, match="the save sent"):
        fic.check_round_trip(fake, KEY)


def test_blank_save_is_refused(fake):
    assert call(fake, "POST", "/memory/ingest", {"content": " "})[0] == 422


@pytest.mark.parametrize(
    "printed,found",
    [
        ("Saved 0123456789abcdef0123456789abcdef", "0123456789abcdef0123456789abcdef"),
        (
            "01234567-89ab-cdef-0123-456789abcdef\n",
            "01234567-89ab-cdef-0123-456789abcdef",
        ),
        ("commit " + "a" * 40, None),
        ("sha256 " + "a" * 64, None),
        ("run-" + "a" * 32, None),
    ],
    ids=["hex32", "dashed", "sha1", "sha256", "part-of-a-word"],
)
def test_item_id_is_read_from_sm_add_output(printed, found):
    match = fic.UUID_RE.search(printed)
    assert (match.group(0) if match else None) == found


def _shell_function(source, name):
    start = source.index(name + "() {")
    return source[start : source.index("\n}\n", start) + 3]


@pytest.mark.parametrize("stream", [1, 2], ids=["stdout", "stderr"])
def test_find_note_judges_the_search_attempts_that_miss(tmp_path, stream):
    source = (SCRIPT.parent / "check_install.sh").read_text()
    (tmp_path / "a" / "proj").mkdir(parents=True)
    stubs = f"""set -euo pipefail
ROOT="$1"; CHECK_WARNING=1
sleep() {{ :; }}
arm_env() {{
    if [ ! -e "$ROOT/first" ]; then
        : > "$ROOT/first"
        echo "WARNING: settings this project has not reviewed: X" >&{stream}
        echo "[]"
    else
        echo '[{{"content": "a note"}}]'
    fi
}}
"""
    functions = "".join(
        _shell_function(source, name) for name in ("no_unreviewed_warning", "find_note")
    )
    result = subprocess.run(
        ["bash", "-c", f'{stubs}{functions}find_note a "a note"', "-", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "warned about an unreviewed inherited setting" in result.stdout


@pytest.mark.parametrize(
    "extra,wanted", [("lite", "smartmemory[lite]"), ("dev", "smartmemory")]
)
def test_published_check_installs_lite_when_offered(tmp_path, extra, wanted):
    source = (SCRIPT.parent / "check_published.sh").read_text()
    start = source.index("clean python -m pip download")
    end = source.index("\n", source.index('"$want_spec"\n', start)) + 1
    wheel = tmp_path / "made.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("smartmemory-9.dist-info/METADATA", f"Provides-Extra: {extra}\n")
    stubs = f"""set -euo pipefail
ROOT="$1"; CHECKS="{SCRIPT.parent}"
clean() {{
    case "$*" in
        *"pip download"*) mkdir "$ROOT/offered"; cp "$ROOT/made.whl" "$ROOT/offered/smartmemory-9-py3-none-any.whl" ;;
        *"pip install"*) echo "${{!#}}" > "$ROOT/installed" ;;
        *) "$@" ;;
    esac
}}
"""
    result = subprocess.run(
        ["bash", "-c", stubs + source[start:end], "-", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "installed").read_text() == wanted + "\n"


@pytest.mark.parametrize("name", ["check_install.sh", "check_published.sh"])
@pytest.mark.parametrize(
    "printed,passes",
    [
        ("Saved.", True),
        ("WARNING: settings this project has not reviewed: X", False),
    ],
    ids=["clean", "warned"],
)
def test_shell_checks_fail_on_the_unreviewed_warning(tmp_path, name, printed, passes):
    source = (SCRIPT.parent / name).read_text()
    start = source.index("no_unreviewed_warning() {")
    function = source[start : source.index("\n}\n", start) + 3]
    output = tmp_path / "out"
    output.write_text(printed + "\n")
    result = subprocess.run(
        [
            "bash",
            "-c",
            f'CHECK_WARNING=1\n{function}no_unreviewed_warning "$1"',
            "-",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (result.returncode == 0) is passes, result.stdout + result.stderr
