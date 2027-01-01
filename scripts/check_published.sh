#!/usr/bin/env bash
# What a new user gets from PyPI today: install `smartmemory` by name in a clean container, set it up for local use,
# save one note and find it again. Usage: check_published.sh EXPECTED_VERSION
set -euo pipefail
[ "$#" = 1 ] && [[ "$1" =~ ^[0-9]+(\.[0-9]+)*(\.post[1-9][0-9]*)?$ ]] || { echo "FATAL: usage: $0 EXPECTED_VERSION" >&2; exit 2; }
[ "$(uname -s)" = Linux ] || { echo "FATAL: Linux container only" >&2; exit 2; }
WANT=$1
CHECKS="$(cd "$(dirname "$0")" && pwd)"  # before the cd below
ROOT="$(mktemp -d)"
mkdir -p "$ROOT/home" "$ROOT/proj"
python3 -m venv "$ROOT/venv"
# Nothing inherited from the caller: no keys, no SMARTMEMORY_* settings.
clean() {
    env -i HOME="$ROOT/home" PATH="$ROOT/venv/bin:/usr/local/bin:/usr/bin:/bin" LANG=C.UTF-8 TERM=dumb CI=1 \
        SMARTMEMORY_CRASH_REPORTS=0 "$@"
}
cd "$ROOT/proj"
# Local mode needs the `lite` extra when the wheel PyPI offers has one (fresh_install_check.py has the rule).
clean python -m pip download -q --no-cache-dir --no-deps --only-binary=:all: -d "$ROOT/offered" smartmemory
offered=("$ROOT"/offered/smartmemory-*.whl)
[ "${#offered[@]}" = 1 ] || { echo "FATAL: expected one downloaded smartmemory wheel" >&2; exit 2; }
spec="$(clean python -I "$CHECKS/fresh_install_check.py" --lite-spec "${offered[0]}")"
want_spec="smartmemory${spec#"${offered[0]}"}"
echo "installing from PyPI: $want_spec"
clean python -m pip install -q --no-cache-dir "$want_spec"
clean python -I - "$WANT" <<'PY'
import sys
from importlib.metadata import version
for name in ("smartmemory", "smartmemory-core", "smartmemory-mcp", "tokenizers"):
    print("installed from PyPI:", name, version(name))
sys.exit(0 if version("smartmemory") == sys.argv[1] else f"FAIL: wanted smartmemory {sys.argv[1]}")
PY
clean sm env set SMARTMEMORY_CRASH_REPORTS use
# Stored local choices, so a setup that cannot ask (CI=1) has what it needs. A version
# that still asks takes the piped answers instead.
printf '\n[smartmemory]\nmode = "local"\n\n[local]\nllm_provider = "none"\n' >>"$ROOT/home/.config/smartmemory/config.toml"
printf 'n\nnone\nlocal\nsm\n\n' | clean timeout 900 sm setup --mode local
clean sm config | tee "$ROOT/config.txt"
grep -Eq '^ *mode += local$' "$ROOT/config.txt" || { echo "FAIL: not in local mode"; exit 1; }
no_unreviewed_warning() {  # output files of one sm command
    ! grep -h "has not reviewed" "$@" || { echo "FAIL: warned about an unreviewed inherited setting"; exit 1; }
}
NOTE="Installcheck: Dana opens the Cedar archive in Porto"
clean timeout 300 sm add "$NOTE" 2>&1 | tee "$ROOT/add.out"
no_unreviewed_warning "$ROOT/add.out"
for _ in $(seq 60); do   # enrichment is async, so retry for two minutes
    rc=0
    clean timeout 120 sm search "$NOTE" --json --top-k 10 >"$ROOT/search.out" 2>"$ROOT/search.err" || rc=$?
    cat "$ROOT/search.err" >&2
    [ "$rc" = 0 ] || { echo "FAIL: sm search exited $rc"; exit "$rc"; }
    no_unreviewed_warning "$ROOT/search.out" "$ROOT/search.err"
    if python3 -I -c 'import json,sys
raw = open(sys.argv[1]).read()
sys.exit(0 if any(h.get("content") == sys.argv[2] for h in json.loads(raw[raw.find("["):])) else 1)' "$ROOT/search.out" "$NOTE" 2>/dev/null; then
        clean timeout 120 sm stop
        echo "PASS: smartmemory $WANT installed by name from PyPI, set up for local use, one note saved and found"
        exit 0
    fi
    sleep 2
done
echo "FAIL: search never returned the note"; cat "$ROOT/search.out"; exit 1
