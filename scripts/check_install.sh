#!/usr/bin/env bash
# Three cases for a wrapper wheel, each proved by a local save and search:
#   a  plain install of the wheel
#   b  healthy upgrade: a published wrapper with tokenizers<1 (as installed before tokenizers 1.0), then the wheel
#   c  repair: a published wrapper as it installs today (tokenizers 1.x, local setup fails), then the wheel
# All three run; any failure makes the exit status 1. Only case b's old install gets a limit from this script.
#
# Run INSIDE a clean throwaway Linux container (python:3.12-slim, outbound network for PyPI
# and the local models). Never on a Mac: `sm setup` registers a launchd job there.
# .github/workflows/fresh-install.yml (job install-upgrade) runs it that way.
#
#   WRAPPER_VERSION=X.Y.Z[.postN] CORE_VERSION=X.Y.Z MCP_VERSION=X.Y.Z UPGRADE_FROM=X.Y.Z[.postN] \
#       scripts/check_install.sh <wheel folder>
#   ... scripts/check_install.sh --check-inputs     # only check the form of the inputs, run nothing
#
# Optional: UPGRADE_FROM_CORE, UPGRADE_FROM_MCP. Empty means the exact pin of the published
# UPGRADE_FROM wrapper.
#
# The folder holds the smartmemory WRAPPER_VERSION wheel and the smartmemory-mcp MCP_VERSION wheel, and
# nothing else. Both are installed by path and checked in pip's report by file and sha256,
# so no index copy can stand in for them.
#
# Local mode: a smartmemory wheel whose own METADATA offers the `lite` extra is installed
# as smartmemory[lite], else plainly. This holds for both arms and for UPGRADE_FROM.
set -euo pipefail

USAGE="usage: check_install.sh <wheel folder> | --check-inputs"
ARG="${1:?$USAGE}"
[ "$#" = 1 ] || { echo "FATAL: $USAGE" >&2; exit 2; }

NEW="${WRAPPER_VERSION:-}" CORE="${CORE_VERSION:-}" MCP="${MCP_VERSION:-}" OLD="${UPGRADE_FROM:-}"
OLD_CORE="${UPGRADE_FROM_CORE:-}" OLD_MCP="${UPGRADE_FROM_MCP:-}"

PLAIN='^[0-9]+\.[0-9]+\.[0-9]+$'
POST='^[0-9]+\.[0-9]+\.[0-9]+(\.post[1-9][0-9]*)?$'

check_form() {  # name, value, pattern, wanted form
    [[ "$2" =~ $3 ]] || { printf 'FATAL: %s must be %s, got %q\n' "$1" "$4" "$2" >&2; exit 2; }
}
check_form WRAPPER_VERSION "$NEW" "$POST" "X.Y.Z or X.Y.Z.postN"
check_form CORE_VERSION "$CORE" "$PLAIN" "X.Y.Z"
check_form MCP_VERSION "$MCP" "$PLAIN" "X.Y.Z"
check_form UPGRADE_FROM "$OLD" "$POST" "X.Y.Z or X.Y.Z.postN"
[ -z "$OLD_CORE" ] || check_form UPGRADE_FROM_CORE "$OLD_CORE" "$PLAIN" "X.Y.Z"
[ -z "$OLD_MCP" ] || check_form UPGRADE_FROM_MCP "$OLD_MCP" "$PLAIN" "X.Y.Z"
if [ "$OLD" = "$NEW" ] || [ "$(printf '%s\n%s\n' "$OLD" "$NEW" | sort -V | head -n 1)" != "$OLD" ]; then
    echo "FATAL: UPGRADE_FROM $OLD is not older than WRAPPER_VERSION $NEW" >&2; exit 2
fi

if [ "$ARG" = --check-inputs ]; then
    echo "inputs have the right form: $OLD -> $NEW, core $CORE, mcp $MCP (nothing installed or run)"
    exit 0
fi

[ "$(uname -s)" = Linux ] || { echo "FATAL: Linux container only" >&2; exit 2; }
[ -f /.dockerenv ] || [ -f /run/.containerenv ] || { echo "FATAL: not inside a container" >&2; exit 2; }
WHEELS="$(cd "$ARG" && pwd)"
shopt -s nullglob
new_whl=("$WHEELS"/smartmemory-"$NEW"-*.whl); mcpw=("$WHEELS"/smartmemory_mcp-"$MCP"-*.whl)
shopt -s dotglob; all=("$WHEELS"/*); shopt -u dotglob
[ "${#new_whl[@]}" = 1 ] && [ "${#mcpw[@]}" = 1 ] && [ "${#all[@]}" = 2 ] ||
    { echo "FATAL: $WHEELS must hold exactly one smartmemory $NEW and one smartmemory-mcp $MCP wheel, it holds: ${all[*]##*/}" >&2; exit 2; }

RULE="$(cd "$(dirname "$0")" && pwd)/fresh_install_check.py"
lite_spec() { python3 -I "$RULE" --lite-spec "$1"; }  # wheel path -> path, or path[lite]
NEW_SPEC="$(lite_spec "${new_whl[0]}")"

ROOT="$(mktemp -d)"
# Nothing inherited from the caller: no keys, no SMARTMEMORY_* settings.
BASE_PATH=/usr/local/bin:/usr/bin:/bin

arm_env() {  # arm, command...
    local arm=$1; shift
    env -i HOME="$ROOT/$arm/home" PATH="$ROOT/$arm/venv/bin:$BASE_PATH" LANG=C.UTF-8 TERM=dumb CI=1 \
        SMARTMEMORY_CRASH_REPORTS=0 "$@"
}

seed_local_config() {  # arm: stored local choices, so a setup that cannot ask (CI=1) has what it needs
    # A version that still asks takes the piped answers instead.
    arm_env "$1" sh -c 'f="$HOME/.config/smartmemory/config.toml"; mkdir -p "${f%/*}"
        grep -Eqs "^\[(smartmemory|local)\]" "$f" || printf "\n[smartmemory]\nmode = \"local\"\n\n[local]\nllm_provider = \"none\"\n" >>"$f"'
}

new_arm() {
    mkdir -p "$ROOT/$1/home" "$ROOT/$1/proj"
    python3 -m venv "$ROOT/$1/venv"
    arm_env "$1" python -m pip install -q --only-binary=:all: --upgrade pip
}

install() {  # arm, pip arguments: wheels only
    local arm=$1; shift
    arm_env "$arm" python -m pip install -q --only-binary=:all: "$@"
}

mcp_installed() {  # arm: the installed smartmemory-mcp version, or nothing
    arm_env "$1" python -I -c 'from importlib.metadata import distributions
print(next((d.version for d in distributions() if (d.metadata["Name"] or "").replace("_", "-") == "smartmemory-mcp"), ""))'
}

tokenizers_major() {  # arm, wanted major version: print the installed tokenizers version and check it
    arm_env "$1" python -I - "$2" <<'PY'
import sys
from importlib.metadata import version
got = version("tokenizers")
print("tokenizers installed:", got)
sys.exit(0 if got.split(".")[0] == sys.argv[1] else f"FAIL: wanted {sys.argv[1]}.x")
PY
}

install_local() {  # arm: both local wheels by path, then prove pip took exactly those files
    local kept
    kept="$(mcp_installed "$1")"
    [ "$kept" = "$MCP" ] || kept=""  # pip leaves an installed MCP of the same version alone
    install "$1" --upgrade --report "$ROOT/$1/report.json" "$NEW_SPEC" "${mcpw[0]}"
    python3 -I - "$ROOT/$1/report.json" "$kept" "${new_whl[0]}" "${mcpw[0]}" <<'PY'
import hashlib, json, os, sys
from urllib.parse import unquote, urlsplit
report, kept, *wheels = sys.argv[1:]
items = {i["metadata"]["name"].lower().replace("_", "-"): i["download_info"] for i in json.load(open(report))["install"]}
for name, wheel in zip(("smartmemory", "smartmemory-mcp"), wheels):
    info = items.get(name)
    if info is None and name == "smartmemory-mcp" and kept:
        print(f"{name} {kept} was already installed, pip kept it")
        continue
    if info is None:
        sys.exit(f"FAIL: pip's report does not list {name}")
    url = urlsplit(info["url"])
    if url.scheme != "file" or os.path.realpath(unquote(url.path)) != os.path.realpath(wheel):
        sys.exit(f"FAIL: {name} came from {info['url']}, not {wheel}")
    with open(wheel, "rb") as f:
        want = hashlib.sha256(f.read()).hexdigest()
    got = info.get("archive_info", {}).get("hashes", {}).get("sha256")
    if got != want:
        sys.exit(f"FAIL: {name} sha256 in pip's report does not match {wheel}")
    print(f"installed from {wheel}, sha256 matches")
PY
    # the wrapper must ask for this MCP by itself, not only receive it from the command line
    arm_env "$1" python -I - "$MCP" <<'PY'
import sys
from importlib.metadata import requires
want = f"smartmemory-mcp=={sys.argv[1]}"
got = [r for r in requires("smartmemory") if r.replace("_", "-").startswith("smartmemory-mcp")]
print("wrapper requires:", got)
sys.exit(0 if got == [want] else f"FAIL: wanted {[want]}")
PY
}

versions() {  # arm, wrapper, core, mcp
    arm_env "$1" python -I - "$2" "$3" "$4" <<'PY'
import sys
from importlib.metadata import version
want = dict(zip(("smartmemory", "smartmemory-core", "smartmemory-mcp"), sys.argv[1:]))
got = {name: version(name) for name in want}
print("versions:", got)
sys.exit(0 if got == want else f"FAIL: wanted {want}")
PY
}

old_pins() {  # arm: fill an empty OLD_CORE / OLD_MCP from the published old wrapper's own exact pins
    local pins
    pins="$(arm_env "$1" python -I - <<'PY'
import re, sys
from importlib.metadata import requires
found = {}
for requirement in requires("smartmemory"):
    m = re.fullmatch(r"smartmemory[-_](core|mcp)(?:\[[^\]]*\])?==([0-9]+\.[0-9]+\.[0-9]+)", requirement.replace(" ", ""))
    if m:
        found[m[1]] = m[2]
if len(found) != 2:
    sys.exit(f"FAIL: the old wrapper does not pin core and MCP exactly: {requires('smartmemory')}")
print(found["core"], found["mcp"])
PY
    )"
    OLD_CORE="${OLD_CORE:-${pins% *}}"
    OLD_MCP="${OLD_MCP:-${pins#* }}"
}

setup_local() {  # arm: the answers are coreference, LLM provider, embeddings, spaCy size, data directory
    ( cd "$ROOT/$1/proj"
      arm_env "$1" sm env set SMARTMEMORY_CRASH_REPORTS use
      seed_local_config "$1"
      printf 'n\nnone\nlocal\nsm\n\n' | arm_env "$1" timeout 900 sm setup --mode local
      local_mode "$1" )
}

setup_must_fail() {  # arm: local setup must stop on the tokenizers call that 1.x removed
    local rc=0
    ( cd "$ROOT/$1/proj"
      arm_env "$1" sm env set SMARTMEMORY_CRASH_REPORTS use
      seed_local_config "$1"
      printf 'n\nnone\nlocal\nsm\n\n' | arm_env "$1" timeout 900 sm setup --mode local ) >"$ROOT/$1/setup.out" 2>&1 || rc=$?
    cat "$ROOT/$1/setup.out"
    [ "$rc" != 0 ] || { echo "FAIL: setup of $OLD succeeded, expected it to fail"; return 1; }
    grep -q enable_truncation "$ROOT/$1/setup.out" || { echo "FAIL: setup failed for another reason (exit $rc)"; return 1; }
    echo "setup of $OLD failed as expected (exit $rc)"
}

local_mode() {  # arm
    ( cd "$ROOT/$1/proj"
      arm_env "$1" sm config | tee "$ROOT/$1/config.txt"
      grep -Eq '^ *mode += local$' "$ROOT/$1/config.txt" || { echo "FAIL: not in local mode"; exit 1; } )
}

CHECK_WARNING=1  # 0 while the published old version runs: only the new version's output is judged

no_unreviewed_warning() {  # output files of one sm command
    [ "$CHECK_WARNING" = 0 ] && return 0
    ! grep -h "has not reviewed" "$@" || { echo "FAIL: warned about an unreviewed inherited setting"; return 1; }
}

save() {  # arm, text
    local rc=0
    ( cd "$ROOT/$1/proj"; arm_env "$1" timeout 300 sm add "$2" ) >"$ROOT/$1/add.out" 2>&1 || rc=$?
    cat "$ROOT/$1/add.out"
    [ "$rc" = 0 ] || return "$rc"
    no_unreviewed_warning "$ROOT/$1/add.out"
}

find_note() {  # arm, text: enrichment is async, so retry for two minutes
    local _ rc
    for _ in $(seq 60); do
        rc=0
        ( cd "$ROOT/$1/proj"; arm_env "$1" timeout 120 sm search "$2" --json --top-k 10 ) \
            >"$ROOT/$1/search.out" 2>"$ROOT/$1/search.err" || rc=$?
        # every attempt: the next one overwrites both files
        no_unreviewed_warning "$ROOT/$1/search.out" "$ROOT/$1/search.err" || return 1
        if [ "$rc" = 0 ] &&
            python3 -I -c 'import json,sys
raw = open(sys.argv[1]).read()
sys.exit(0 if any(h.get("content") == sys.argv[2] for h in json.loads(raw[raw.find("["):])) else 1)' \
                "$ROOT/$1/search.out" "$2" 2>/dev/null; then
            cat "$ROOT/$1/search.err" >&2
            echo "found: $2"; return 0
        fi
        sleep 2
    done
    echo "FAIL: search never returned: $2"; cat "$ROOT/$1/search.out" "$ROOT/$1/search.err"; return 1
}

stop_daemon() { ( cd "$ROOT/$1/proj"; arm_env "$1" timeout 120 sm stop ); }

NOTE_A="Installcheck: Alice leads Project Atlas in Berlin"
NOTE_OLD="Installcheck: Bruno keeps the Harbor ledger in Lisbon"
NOTE_NEW="Installcheck: Chen runs the Quartz pilot in Osaka"

fetch_old() {  # arm: set old_extra ("[lite]" or empty) from the published old wheel's own METADATA
    arm_env "$1" python -m pip download -q --no-deps --only-binary=:all: -d "$ROOT/$1/old" "smartmemory==$OLD"
    local old_whl=("$ROOT/$1"/old/smartmemory-*.whl) spec
    [ "${#old_whl[@]}" = 1 ] || { echo "FATAL: expected one downloaded smartmemory $OLD wheel" >&2; return 2; }
    spec="$(lite_spec "${old_whl[0]}")"
    old_extra="${spec#"${old_whl[0]}"}"
}

case_a() {
    install_local a
    versions a "$NEW" "$CORE" "$MCP"
    tokenizers_major a 0
    setup_local a
    save a "$NOTE_A"
    find_note a "$NOTE_A"
}

case_b() {
    fetch_old b
    install b "smartmemory$old_extra==$OLD" "tokenizers<1"
    old_pins b
    versions b "$OLD" "$OLD_CORE" "$OLD_MCP"
    tokenizers_major b 0
    setup_local b
    CHECK_WARNING=0
    save b "$NOTE_OLD"
    find_note b "$NOTE_OLD"
    stop_daemon b
    install_local b
    CHECK_WARNING=1
    versions b "$NEW" "$CORE" "$MCP"
    tokenizers_major b 0
    ( cd "$ROOT/b/proj"; arm_env b timeout 300 sm start )
    local_mode b
    find_note b "$NOTE_OLD"
    save b "$NOTE_NEW"
    find_note b "$NOTE_NEW"
}

case_c() {
    fetch_old c
    install c "smartmemory$old_extra==$OLD"
    old_pins c
    versions c "$OLD" "$OLD_CORE" "$OLD_MCP"
    tokenizers_major c 1
    setup_must_fail c
    stop_daemon c || true
    install_local c
    versions c "$NEW" "$CORE" "$MCP"
    tokenizers_major c 0
    setup_local c
    save c "$NOTE_NEW"
    find_note c "$NOTE_NEW"
}

results=()
failed=0
run_case() {  # arm, title: in its own shell, so a failure stops that case only
    local rc
    echo "== case $1: $2"
    set +e
    ( set -e
      new_arm "$1"
      trap 'stop_daemon "'"$1"'" || true' EXIT  # one daemon port: never leave it to the next case
      case $1 in
          a) case_a ;;
          b) case_b ;;
          c) case_c ;;
      esac )
    rc=$?
    set -e
    if [ "$rc" = 0 ]; then
        results+=("PASS case $1: $2")
    else
        results+=("FAIL case $1: $2 (exit $rc)"); failed=1
    fi
}

run_case a "plain install of $NEW"
run_case b "upgrade from $OLD with tokenizers<1"
run_case c "repair of $OLD with tokenizers 1.x"

echo "== results (wrapper $NEW from the local wheel, core $CORE, mcp $MCP)"
printf '%s\n' "${results[@]}"
exit "$failed"
