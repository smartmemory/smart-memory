#!/usr/bin/env bash
#
# Manual out-of-CI release for the `smartmemory` wrapper.
#
# The wrapper is a thin CLI shipped as a single py3-none-any wheel (it legitimately
# contains .py — the protected source lives in smartmemory-core, not here). So unlike
# the core script this does NOT assert pyc-only. It DOES stay FAIL-CLOSED on sdists:
# per policy we publish wheels only, never a .tar.gz.
#
# Release order: publish smartmemory-core FIRST (this wheel pins it exactly), then run this.
# Prereqs: `uv`, `twine`, a valid ~/.pypirc. Set version + core pin + commit first.
#
# Usage:
#   scripts/release.sh              # build wheel, verify, upload
#   scripts/release.sh --dry-run    # build + verify, do NOT upload
#   scripts/release.sh --check-only # verify existing dist/ only (no build)
#
set -euo pipefail

DRY_RUN=0; CHECK_ONLY=0
for a in "$@"; do
  case "$a" in
    --dry-run)    DRY_RUN=1 ;;
    --check-only) CHECK_ONLY=1 ;;
    *) echo "unknown arg: $a" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/.."   # repo root
VER="$(python3 -c "import tomllib,sys; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])")"
echo ">> smartmemory (wrapper) release ${VER}"

# Resolve the uploader BEFORE building: a stale twine should cost zero build time.
if [ "${DRY_RUN}" -eq 0 ] && [ "${CHECK_ONLY}" -eq 0 ]; then
  # ---- twine resolution + version gate (added 2026-08-15) ------------------------------
  # Do NOT use `python3 -m twine`: that binds the upload to whichever interpreter is first
  # on PATH (here, the conda base env), which is exactly how a stale twine got used. twine
  # is a standalone CLI and belongs in its own environment (pipx), independent of any
  # project interpreter.
  #
  # The version floor is load-bearing. The wrapper builds with hatchling, which emits
  # `Metadata-Version: 2.5`; twine validates that field against its bundled `packaging`,
  # and twine < 7 ships a packaging too old to know 2.5, so it rejects a VALID wheel with
  # "'2.5' is not a valid metadata version". Fail here with an actionable message rather
  # than after a full multi-wheel build.
  TWINE_BIN="${TWINE:-$(command -v twine || true)}"
  if [ -z "${TWINE_BIN}" ]; then
    echo "FATAL: twine not found. Install it isolated:  pipx install twine" >&2
    exit 1
  fi
  TWINE_MAJOR="$("${TWINE_BIN}" --version 2>/dev/null | sed -n 's/.*twine version \([0-9][0-9]*\).*/\1/p')"
  if [ -z "${TWINE_MAJOR}" ] || [ "${TWINE_MAJOR}" -lt 7 ]; then
    echo "FATAL: twine >= 7 required (found: $("${TWINE_BIN}" --version 2>&1 | head -1))." >&2
    echo "       Older twine rejects hatchling's Metadata-Version 2.5 on a valid wheel." >&2
    echo "       Fix:  pipx install twine   (or: pipx upgrade twine)" >&2
    exit 1
  fi
  echo ">> twine: ${TWINE_BIN} ($("${TWINE_BIN}" --version 2>&1 | head -1 | cut -d, -f1))"
fi

# ---- smartmemory-mcp pin freshness ---------------------------------------------------
# Owner decision 2026-10-03: sync the exact pin to the latest published MCP.
# Run BEFORE building so the wheel contains the updated dependency. Unreachable
# PyPI is UNCHECKED, an unpublished pin or failed tracked-lock refresh is fatal.
python3 scripts/sync_mcp_pin.py

if [ "${CHECK_ONLY}" -eq 0 ]; then
  rm -rf dist build
  echo ">> building py3-none-any wheel (--wheel only, never sdist)"
  uv build --wheel --out-dir dist
fi

# ---- FAIL-CLOSED guards ---------------------------------------------------------------
python3 - "${VER}" <<'PY'
import glob, os, re, sys, zipfile

ver = sys.argv[1]
tars = glob.glob("dist/*.tar.gz")
if tars:
    sys.exit(f"FATAL: sdist present in dist/ ({[os.path.basename(t) for t in tars]}) — "
             "we publish wheels only. Aborting.")

wheels = glob.glob("dist/smartmemory-*.whl")
if not wheels:
    sys.exit("FATAL: no wrapper wheel found in dist/.")
if len(wheels) != 1:
    sys.exit(f"FATAL: expected exactly one py3-none-any wheel, found {len(wheels)}: {wheels}")

w = wheels[0]; base = os.path.basename(w)
if f"-{ver}-" not in base:
    sys.exit(f"FATAL: {base} does not match pyproject version ({ver}).")

# The wrapper version is the core pin itself, or that pin plus .postN for a wrapper-only
# fix (a packaging change that ships no new core). Nothing else.
# Extra requirements such as `smartmemory-core[lite]; extra == 'lite'` carry a marker and
# may be unversioned (the base pin fixes the version) or repeat that same pin.
meta = next(n for n in zipfile.ZipFile(w).namelist() if n.endswith("METADATA"))
core = [r for r in (l.split(":", 1)[1].strip() for l in zipfile.ZipFile(w).read(meta).decode().splitlines()
                    if l.lower().startswith("requires-dist:"))
        if re.match(r"smartmemory[-_.]core(?![A-Za-z0-9_.-])", r, re.I)]
base_pins = [r for r in core if ";" not in r]
exact = re.fullmatch(
    r"smartmemory-core\s*(?:\[[^\]]*\])?\s*==\s*([0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.dev[0-9]+)?)",
    base_pins[0] if len(base_pins) == 1 else "",
)
if not exact:
    sys.exit(f"FATAL: {base} needs one exact smartmemory-core==X pin without .postN or +local "
             f"(found: {core}).")
pin = exact[1]
for extra in (r for r in core if ";" in r):
    spec = re.sub(r"^[^\[\s=<>!~;(]+\s*(?:\[[^\]]*\])?", "", extra.split(";")[0]).strip()
    if spec and spec.replace(" ", "") != f"=={pin}":
        sys.exit(f"FATAL: {base} has a second core requirement that disagrees with =={pin}: {extra}")
post = rf"{re.escape(pin)}\.post[1-9][0-9]*" if re.fullmatch(r"[0-9.]+", pin) else r"(?!)"
if ver != pin and not re.fullmatch(post, ver):
    sys.exit(f"FATAL: {base} version {ver} does not match its core pin smartmemory-core=={pin}. "
             "Wrapper and core versions move in lockstep; only .postN (N from 1) may be added.")

# --check-only can inspect a wheel built before the source pin was bumped.
# Refuse that stale artifact as well as a build that ignored the new exact pin.
import tomllib
mcp_pin = next(d for d in tomllib.load(open("pyproject.toml", "rb"))["project"]["dependencies"]
               if d.replace(" ", "").startswith("smartmemory-mcp=="))
requires = [l.split(":", 1)[1].strip().replace(" ", "")
            for l in zipfile.ZipFile(w).read(meta).decode().splitlines()
            if l.lower().startswith("requires-dist:")]
if mcp_pin.replace(" ", "") not in requires:
    sys.exit(f"FATAL: {base} does not contain the current exact MCP pin {mcp_pin}. "
             "Rebuild the wheel before releasing.")

print(f">> guards passed: {base}, no sdist, pins core =={pin}, {mcp_pin}")
PY


if [ "${DRY_RUN}" -eq 1 ] || [ "${CHECK_ONLY}" -eq 1 ]; then
  echo ">> dry-run/check-only — not uploading."
  exit 0
fi

echo ">> uploading wheel to PyPI (~/.pypirc token)"
env -u TWINE_USERNAME -u TWINE_PASSWORD "${TWINE_BIN}" upload --non-interactive dist/*.whl
echo ">> done: smartmemory ${VER} (wheel only)"
