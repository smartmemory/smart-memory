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
CHECKED="$(mktemp)"   # the guards write the one wheel path they validated
trap 'rm -f "${CHECKED}"' EXIT
python3 - "${VER}" "${CHECKED}" <<'PY'
import collections, glob, os, re, sys, tomllib, zipfile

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

def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def project_name(requirement):
    found = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    return normalize(found[1]) if found else ""


def meaning(requirement):
    """One requirement, independent of how its name, extras and clauses are spelled."""
    spec, _, marker = requirement.partition(";")
    found = re.fullmatch(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[([^\]]*)\])?(.*)", spec)
    if not found:
        sys.exit(f"FATAL: unreadable requirement: {requirement!r}")
    extras = sorted(normalize(e.strip()) for e in (found[2] or "").split(",") if e.strip())
    clauses = sorted(c for c in "".join(found[3].split()).strip("()").split(",") if c)
    return (normalize(found[1]), tuple(extras), tuple(clauses), "".join(marker.split()).replace('"', "'"))


def read_headers(wheel):
    """(name, raw value) for each header of the wrapper's own METADATA. The description is not read."""
    path = f"smartmemory-{ver}.dist-info/METADATA"
    with zipfile.ZipFile(wheel) as z:
        if z.namelist().count(path) != 1:
            sys.exit(f"FATAL: {os.path.basename(wheel)} needs exactly one {path}.")
        lines = re.split(r"\r\n|\r|\n", z.read(path).decode())
    headers = []
    for line in lines:
        if not line:
            break
        if line[0] in " \t":
            if not headers or headers[-1][0] in ("name", "version", "requires-dist", "provides-extra"):
                sys.exit(f"FATAL: folded METADATA header: {line!r}")
            continue
        key, colon, value = line.partition(":")
        if not colon:
            sys.exit(f"FATAL: unreadable METADATA header: {line!r}")
        headers.append((key.lower(), value))
    return headers


headers = read_headers(w)
names = [v.strip() for k, v in headers if k == "name"]
if [normalize(n) for n in names] != ["smartmemory"]:
    sys.exit(f"FATAL: {base} METADATA Name is {names}, expected smartmemory.")
versions = [v.strip() for k, v in headers if k == "version"]
if versions != [ver]:
    sys.exit(f"FATAL: {base} METADATA Version is {versions}, expected {ver}.")
requires = [v for k, v in headers if k == "requires-dist"]

# The wrapper version is the core pin itself, or that pin plus .postN for a wrapper-only
# fix (a packaging change that ships no new core). Nothing else.
# The pin has one spelling, the one the build writes: smartmemory-core[extras]==X, no spaces.
# Extra requirements such as `smartmemory-core[lite]; extra == 'lite'` carry a marker and
# may be unversioned (the base pin fixes the version) or repeat that same pin.
core = [r for r in requires if project_name(r) == "smartmemory-core"]
base_pins = [r for r in core if ";" not in r]
exact = re.fullmatch(
    r" (?i:smartmemory-core)(?:\[[A-Za-z0-9_.,-]*\])?==([0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.dev[0-9]+)?)",
    base_pins[0] if len(base_pins) == 1 else "",
)
if not exact:
    sys.exit(f"FATAL: {base} needs one exact smartmemory-core==X pin without .postN or +local "
             f"(found: {[r.strip() for r in core]}).")
pin = exact[1]
for extra in (r.strip() for r in core if ";" in r):
    spec = re.sub(r"^[^\[\s=<>!~;(]+\s*(?:\[[^\]]*\])?", "", extra.split(";")[0]).strip()
    if spec and spec.replace(" ", "") != f"=={pin}":
        sys.exit(f"FATAL: {base} has a second core requirement that disagrees with =={pin}: {extra}")
post = rf"{re.escape(pin)}\.post[1-9][0-9]*" if re.fullmatch(r"[0-9.]+", pin) else r"(?!)"
if ver != pin and not re.fullmatch(post, ver):
    sys.exit(f"FATAL: {base} version {ver} does not match its core pin smartmemory-core=={pin}. "
             "Wrapper and core versions move in lockstep; only .postN (N from 1) may be added.")

# --check-only can inspect a wheel built before the source was changed.
# Refuse that stale artifact as well as a build that ignored the new exact pin.
project = tomllib.load(open("pyproject.toml", "rb"))["project"]
declared = project["dependencies"]
optional = {normalize(k): v for k, v in project.get("optional-dependencies", {}).items()}
mcp_pin = next(d for d in declared if d.replace(" ", "").startswith("smartmemory-mcp=="))
if mcp_pin.replace(" ", "") not in [r.strip().replace(" ", "") for r in requires]:
    sys.exit(f"FATAL: {base} does not contain the current exact MCP pin {mcp_pin}. "
             "Rebuild the wheel before releasing.")
offered = {normalize(v.strip()) for k, v in headers if k == "provides-extra"}
if set(optional) - offered:
    sys.exit(f"FATAL: {base} does not offer the extras {sorted(set(optional) - offered)}. "
             "Rebuild the wheel before releasing.")


def in_extra(requirement, extra):
    """The requirement as the build writes it into METADATA for ``extra``."""
    spec, _, marker = requirement.partition(";")
    marker = marker.strip()
    return f"{spec}; ({marker}) and extra == '{extra}'" if marker else f"{spec}; extra == '{extra}'"


built = collections.Counter(map(meaning, requires))
source = collections.Counter(map(meaning, declared))
source.update(meaning(in_extra(r, extra)) for extra, items in optional.items() for r in items)
if built != source:
    sys.exit(f"FATAL: {base} dependencies differ from project.dependencies and optional-dependencies. "
             f"Only in the wheel: {sorted(built - source)}. Only in the source: {sorted(source - built)}. "
             "Rebuild the wheel before releasing.")

with open(sys.argv[2], "w") as checked:
    checked.write(w)
print(f">> guards passed: {base}, no sdist, pins core =={pin}, {mcp_pin}")
PY


if [ "${DRY_RUN}" -eq 1 ] || [ "${CHECK_ONLY}" -eq 1 ]; then
  echo ">> dry-run/check-only — not uploading."
  exit 0
fi

echo ">> uploading wheel to PyPI (~/.pypirc token)"
env -u TWINE_USERNAME -u TWINE_PASSWORD "${TWINE_BIN}" upload --non-interactive "$(cat "${CHECKED}")"
echo ">> done: smartmemory ${VER} (wheel only)"
echo ">> Next, check what a new user gets. PyPI's index can lag about 10 minutes, so start this once"
echo "   https://pypi.org/simple/smartmemory/ lists ${VER}. A red run is reported at once."
echo "gh workflow run fresh-install.yml -R smartmemory/smart-memory -f published_version=${VER}"
