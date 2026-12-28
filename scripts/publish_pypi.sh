#!/bin/bash
# =============================================================================
# FilterMate - publish the `filtermate` package on PyPI (or TestPyPI)
# =============================================================================
# Builds the wheel and the source archive from the tracked files, checks them
# with twine, then uploads them. Needs an API token of the PyPI account:
#
#   PYPI_TOKEN=pypi-... bash scripts/publish_pypi.sh --from <folder> --served <agent_texts.json>          # pypi.org
#   ... --test       # test.pypi.org
#   ... --dry-run    # build and check only
#
# --from: the tracked files of another checkout, the public repository of the version. --served (required): the
# agent_texts.json of the service, which must hold every text the package names. Check out the commit of the version
# here first: the package is compared with it.
#
# Refused from a tree where the texts of the agent are in words or that opens without an account (the check of the
# plugin zip, scripts/served_stubs.py), dry run included: publish with --from.
#
# The version is the plugin's (metadata.txt). PyPI refuses a version already
# uploaded: bump metadata.txt first.
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
REPOSITORY="https://upload.pypi.org/legacy/"
DRY_RUN=0
SOURCE="$ROOT"
SERVED=""
while [ $# -gt 0 ]; do
    case "$1" in
        --test) REPOSITORY="https://test.pypi.org/legacy/" ;;
        --dry-run) DRY_RUN=1 ;;
        --from) SOURCE="$(cd "${2:?--from needs a folder}" && pwd)"; shift ;;
        --served) SERVED="${2:?--served needs the agent_texts.json of the service}"; shift ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done
if [ -z "$SERVED" ] || [ ! -f "$SERVED" ]; then
    echo "ERROR: --served <agent_texts.json of the service> is needed: a published version cannot be taken back." >&2
    exit 1
fi
SERVED="$(cd "$(dirname "$SERVED")" && pwd)/$(basename "$SERVED")"
if ! git -C "$SOURCE" rev-parse --is-inside-work-tree > /dev/null 2>&1; then
    echo "ERROR: $SOURCE is not a git checkout: the package is built from the tracked files." >&2
    exit 1
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
(cd "$SOURCE" && git ls-files -z | tar --null --files-from=- --ignore-failed-read -cf - 2>/dev/null) | tar -xf - -C "$STAGE"

# A package of the plugin goes by the rules of the zip: the texts of the agent named, and an account (a version on PyPI
# cannot be taken back). The full check where its script is; the public repository has the named copy only.
if [ -f "$SCRIPT_DIR/served_stubs.py" ]; then
    python3 "$SCRIPT_DIR/served_stubs.py" "$STAGE" --publishable --served "$SERVED"
elif [ ! -f "$STAGE/core/agent/served_sizes.json" ]; then
    echo "ERROR: the texts of the agent are in words and the copy opens without an account: nothing built." >&2
    echo "Build from a checkout of the public repository of the version." >&2
    exit 1
fi

echo "[1/3] Building the wheel and the source archive..."
(cd "$STAGE" && uv build --out-dir "$STAGE/out" > "$STAGE/build.log" 2>&1) || { cat "$STAGE/build.log"; exit 1; }
ls -1 "$STAGE"/out/filtermate-*

echo "[2/3] Checking them..."
uvx twine check --strict "$STAGE"/out/filtermate-*

if [ "$DRY_RUN" = 1 ]; then
    mkdir -p "$ROOT/dist" && cp "$STAGE"/out/filtermate-* "$ROOT/dist/"
    echo "Dry run: copied to dist/, nothing uploaded."
    exit 0
fi
if [ -z "${PYPI_TOKEN:-}" ]; then
    echo "PYPI_TOKEN is not set: nothing uploaded." >&2
    exit 1
fi

echo "[3/3] Uploading to $REPOSITORY..."
TWINE_USERNAME=__token__ TWINE_PASSWORD="$PYPI_TOKEN" uvx twine upload --non-interactive \
    --repository-url "$REPOSITORY" "$STAGE"/out/filtermate-*
echo "Published. Install with: pipx install filtermate"
