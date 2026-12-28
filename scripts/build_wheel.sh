#!/bin/bash
# =============================================================================
# FilterMate - pip package (wheel) builder
# =============================================================================
# Builds dist/filtermate-<VERSION>-py3-none-any.whl: the plugin as the Python
# package `filter_mate`, with the `filtermate` command (see standalone/).
#
# Only what git tracks goes in, as for the plugin zip: the build runs on a copy
# of the tracked files, so notes, logs and scratch files of the checkout stay out.
#
# Refused from a tree where the texts of the agent are in words or that opens without an account: build from a
# checkout of the public repository. --local builds it all the same, for this machine: its version ends in "+local",
# which PyPI refuses.
#
# Usage:
#   bash scripts/build_wheel.sh [--local]
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DIST="$ROOT/dist"
LOCAL=0
for argument in "$@"; do
    case "$argument" in
        --local) LOCAL=1 ;;
        *) echo "Unknown option: $argument" >&2; exit 2 ;;
    esac
done
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

if ! git -C "$ROOT" rev-parse --is-inside-work-tree > /dev/null 2>&1; then
    echo "ERROR: not a git checkout: the wheel is built from the tracked files." >&2
    exit 1
fi

echo "[1/3] Copying the tracked files..."
(cd "$ROOT" && git ls-files -z | tar --null --files-from=- --ignore-failed-read -cf - 2>/dev/null) | tar -xf - -C "$STAGE"

if [ "$LOCAL" = 1 ]; then
    # A version with "+local" is refused by PyPI: this wheel installs, and cannot be published.
    python3 -c 'import re, sys; p = sys.argv[1]; t = open(p, encoding="utf-8").read(); open(p, "w", encoding="utf-8").write(re.sub(r"(?m)^(version=[^\s+]+)", r"\1+local", t))' "$STAGE/metadata.txt"
    echo "Local wheel: for this machine only, never to be shared."
else
    # A package of the plugin goes by the rules of the zip: the texts of the agent named, and an account (a version on PyPI
    # cannot be taken back). The full check where its script is; the public repository has the named copy only.
    if [ -f "$SCRIPT_DIR/served_stubs.py" ]; then
        python3 "$SCRIPT_DIR/served_stubs.py" "$STAGE" --publishable
    elif [ ! -f "$STAGE/core/agent/served_sizes.json" ]; then
        echo "ERROR: the texts of the agent are in words and the copy opens without an account: nothing built." >&2
        echo "Build from a checkout of the public repository of the version." >&2
        exit 1
    fi
fi

echo "[2/3] Building the wheel..."
mkdir -p "$DIST"
if command -v uv > /dev/null 2>&1; then
    (cd "$STAGE" && uv build --wheel --out-dir "$STAGE/out" > "$STAGE/build.log" 2>&1) || { cat "$STAGE/build.log"; exit 1; }
else
    (cd "$STAGE" && python3 -m build --wheel --outdir "$STAGE/out" > "$STAGE/build.log" 2>&1) || { cat "$STAGE/build.log"; exit 1; }
fi
WHEEL="$(ls "$STAGE"/out/filtermate-*.whl)"
rm -f "$DIST"/filtermate-*.whl  # one wheel in dist/: the Docker image installs dist/filtermate-*.whl
cp "$WHEEL" "$DIST/"

echo "[3/3] Checking its contents..."
python3 - "$DIST/$(basename "$WHEEL")" <<'PY'
import sys
import zipfile

names = zipfile.ZipFile(sys.argv[1]).namelist()
needed = ("filter_mate/__init__.py", "filter_mate/metadata.txt", "filter_mate/filter_mate_dockwidget_base.ui",
          "filter_mate/standalone/cli.py", "filter_mate/standalone/host/app.py",
          "filter_mate/adapters/backends/memory/backend.py", "filter_mate/i18n/FilterMate_fr.qm",
          "filter_mate/config/config.default.json", "filter_mate/icon.png")
missing = [name for name in needed if name not in names]
stray = [name for name in names if "__pycache__" in name or "/tests/" in name or name.endswith((".ts", ".log"))]
if missing or stray:
    print("ERROR: missing", missing, "stray", stray[:5])
    sys.exit(1)
print(f"  {len(names)} files")
PY

echo ""
echo "Built: $DIST/$(basename "$WHEEL")"
echo "Install: pipx install $DIST/$(basename "$WHEEL")"
