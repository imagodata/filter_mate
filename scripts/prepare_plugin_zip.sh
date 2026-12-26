#!/bin/bash
# =============================================================================
# FilterMate - Plugin ZIP Preparation Script
# =============================================================================
# Creates a clean ZIP archive of the plugin. Only the one of --cloud is published on plugins.qgis.org
# (scripts/publish_qgis.py refuses the other, which is for a QGIS of ours).
#
# Usage:
#   cd <plugin-root>
#   bash scripts/prepare_plugin_zip.sh [--cloud [--served <agent_texts.json>]]
#
# --cloud: the plugin of FilterMate Cloud (decided on 21/12/2026). The texts of the agent (instructions, descriptions
#   of the tools, skills) are written as references the service puts back (scripts/served_stubs.py, which checks the
#   copy and stops the build when a request would differ or a text is left in words); the REST API and the MCP
#   servers, the providers other than FilterMate Cloud and the eval cases of the skills stay in the repository
#   (OUT_OF_CLOUD of the same script). --served: the agent_texts.json of the
#   service (filtermate-cloud), which must name every text of this version: export it first
#   (scripts/export_agent_texts.py --merge), deploy it before this zip is published.
#
# Output:
#   dist/filter_mate_v<VERSION>.zip, dist/filter_mate_v<VERSION>-cloud.zip with --cloud
# =============================================================================

set -euo pipefail

CLOUD=0
SERVED=""
while [ $# -gt 0 ]; do
    case "$1" in
        --cloud) CLOUD=1 ;;
        --served) SERVED="${2:?--served needs the agent_texts.json of the service}"; shift ;;
        *) echo "Unknown argument: $1 (bash scripts/prepare_plugin_zip.sh [--cloud [--served <agent_texts.json>]])"; exit 2 ;;
    esac
    shift
done
if [ -n "$SERVED" ] && [ "$CLOUD" -eq 0 ]; then
    echo "ERROR: --served goes with --cloud"
    exit 2
fi
if [ -n "$SERVED" ]; then
    SERVED="$(cd "$(dirname "$SERVED")" && pwd)/$(basename "$SERVED")"
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PLUGIN_NAME="filter_mate"

# Extract version from metadata.txt
VERSION=$(grep "^version=" "$PLUGIN_DIR/metadata.txt" | cut -d= -f2 | tr -d '[:space:]')
if [ -z "$VERSION" ]; then
    echo "ERROR: Could not extract version from metadata.txt"
    exit 1
fi

DIST_DIR="$PLUGIN_DIR/dist"
BUILD_DIR="$DIST_DIR/build_tmp"
ZIP_NAME="${PLUGIN_NAME}_v${VERSION}.zip"
if [ "$CLOUD" -eq 1 ]; then
    ZIP_NAME="${PLUGIN_NAME}_v${VERSION}-cloud.zip"
    # What stays in the repository, out of the plugin of FilterMate Cloud (the REST API and the MCP servers, the other
    # providers, the eval cases of the skills): scripts/served_stubs.py removes it from the copy (OUT_OF_CLOUD).
fi
ZIP_PATH="$DIST_DIR/$ZIP_NAME"

echo "============================================"
echo "  FilterMate Plugin ZIP Builder v${VERSION}"
if [ "$CLOUD" -eq 1 ]; then
    echo "  FilterMate Cloud: the texts of the agent named"
fi
echo "============================================"
echo ""

# --- Step 1: Clean previous build ---
echo "[1/7] Cleaning previous build artifacts..."
rm -rf "$BUILD_DIR" "$DIST_DIR/tracked_files.lst"
mkdir -p "$BUILD_DIR/$PLUGIN_NAME"
mkdir -p "$DIST_DIR"

# --- Step 2: Copy plugin files ---
echo "[2/7] Copying plugin files..."
# Only what git tracks (the excludes below still apply): files left in the checkout that git does not know
# (personal notes, reports, scratch outputs) went into the release zip. Outside a git checkout, everything.
FILES_FROM=()
if git -C "$PLUGIN_DIR" rev-parse --is-inside-work-tree > /dev/null 2>&1; then
    git -C "$PLUGIN_DIR" ls-files -z > "$DIST_DIR/tracked_files.lst"
    FILES_FROM=(--from0 --files-from="$DIST_DIR/tracked_files.lst" --ignore-missing-args)
    UNTRACKED=$(git -C "$PLUGIN_DIR" ls-files --others --exclude-standard | wc -l)
    echo "  Tracked files only ($UNTRACKED untracked left out)"
else
    echo "  WARNING: not a git checkout, every file is copied"
fi
rsync -a --quiet ${FILES_FROM[@]+"${FILES_FROM[@]}"} \
    --exclude='.git' \
    --exclude='.git/**' \
    --exclude='.github' \
    --exclude='.github/**' \
    --exclude='.vscode' \
    --exclude='.vscode/**' \
    --exclude='.agents' \
    --exclude='.codex' \
    --exclude='.claude' \
    --exclude='.claude/**' \
    --exclude='.serena' \
    --exclude='.serena/**' \
    --exclude='_bmad' \
    --exclude='_bmad/**' \
    --exclude='_bmad-output' \
    --exclude='_bmad-output/**' \
    --exclude='__pycache__' \
    --exclude='**/__pycache__' \
    --exclude='*.pyc' \
    --exclude='*.pyo' \
    --exclude='*.py[cod]' \
    --exclude='.mcp.json' \
    --exclude='.pml.json' \
    --exclude='.pml' \
    --exclude='.gitignore' \
    --exclude='.dockerignore' \
    --exclude='.gitattributes' \
    --exclude='.DS_Store' \
    --exclude='Thumbs.db' \
    --exclude='*.swp' \
    --exclude='*.swo' \
    --exclude='*~' \
    --exclude='*.log' \
    --exclude='*.env' \
    --exclude='*.backup' \
    --exclude='*.bak' \
    --exclude='*.orig' \
    --exclude='dist' \
    --exclude='dist/**' \
    --exclude='build' \
    --exclude='build/**' \
    --exclude='scripts' \
    --exclude='scripts/**' \
    --exclude='knowledge' \
    --exclude='/reports' \
    --exclude='/reports/**' \
    --exclude='/research_notes' \
    --exclude='/research_notes/**' \
    --exclude='/skills/export' \
    --exclude='/skills/export/**' \
    --exclude='knowledge/**' \
    --exclude='website' \
    --exclude='website/**' \
    --exclude='tests' \
    --exclude='tests/**' \
    --exclude='*.egg-info' \
    --exclude='*.egg-info/**' \
    --exclude='.pytest_cache' \
    --exclude='.pytest_cache/**' \
    --exclude='.coverage' \
    --exclude='htmlcov' \
    --exclude='htmlcov/**' \
    --exclude='.mypy_cache' \
    --exclude='.mypy_cache/**' \
    --exclude='.ruff_cache' \
    --exclude='.ruff_cache/**' \
    --exclude='coverage' \
    --exclude='coverage/**' \
    --exclude='pytest.ini' \
    --exclude='setup.cfg' \
    --exclude='.flake8' \
    --exclude='requirements-*.txt' \
    --exclude='config/backups' \
    --exclude='config/backups/**' \
    --exclude='logs/*' \
    --exclude='logs/.gitkeep' \
    --exclude='examples' \
    --exclude='examples/**' \
    --exclude='*.code-workspace' \
    --exclude='*.sqlite-wal' \
    --exclude='*.sqlite-shm' \
    --exclude='diagnose_*.py' \
    --exclude='debug_*.py' \
    --exclude='test_*.py' \
    --exclude='docs' \
    --exclude='docs/**' \
    --exclude='i18n/*.ts' \
    --exclude='i18n/*.pro' \
    --exclude='CLAUDE.md' \
    --exclude='/CONTRIBUTING.md' \
    --exclude='/standalone' \
    --exclude='/standalone/**' \
    --exclude='/pyproject.toml' \
    --exclude='BACKLOG*.md' \
    "$PLUGIN_DIR/" "$BUILD_DIR/$PLUGIN_NAME/"

# --- Step 3: Strip trailing whitespace ---
echo "[3/7] Stripping trailing whitespace from Python files..."
find "$BUILD_DIR/$PLUGIN_NAME" -name "*.py" -type f -exec \
    python3 -c "
import sys, re
for path in sys.argv[1:]:
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()
    cleaned = re.sub(r'[ \t]+\n', '\n', content)
    if cleaned != content:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(cleaned)
" {} +

# After the whitespace: what is checked is what is zipped.
if [ "$CLOUD" -eq 1 ]; then
    echo "  Naming the texts of the agent (scripts/served_stubs.py)..."
    if ! python3 "$SCRIPT_DIR/served_stubs.py" "$BUILD_DIR/$PLUGIN_NAME" ${SERVED:+--served "$SERVED"}; then
        rm -rf "$BUILD_DIR" "$DIST_DIR/tracked_files.lst"
        echo "ERROR: the copy is not the plugin of FilterMate Cloud: nothing zipped"
        exit 1
    fi
    if [ -z "$SERVED" ]; then
        echo "  WARNING: without --served, nothing says the service holds the texts of this version"
    fi
    find "$BUILD_DIR/$PLUGIN_NAME" -name '__pycache__' -type d -prune -exec rm -rf {} +
fi

# --- Step 4: Fix file permissions ---
echo "[4/7] Setting correct file permissions..."
find "$BUILD_DIR/$PLUGIN_NAME" -type f -name "*.py" -exec chmod 644 {} +
find "$BUILD_DIR/$PLUGIN_NAME" -type f -name "*.txt" -exec chmod 644 {} +
find "$BUILD_DIR/$PLUGIN_NAME" -type f -name "*.md" -exec chmod 644 {} +
find "$BUILD_DIR/$PLUGIN_NAME" -type f -name "*.ui" -exec chmod 644 {} +
find "$BUILD_DIR/$PLUGIN_NAME" -type f -name "*.qrc" -exec chmod 644 {} +
find "$BUILD_DIR/$PLUGIN_NAME" -type f -name "*.png" -exec chmod 644 {} +
find "$BUILD_DIR/$PLUGIN_NAME" -type f -name "*.svg" -exec chmod 644 {} +
find "$BUILD_DIR/$PLUGIN_NAME" -type f -name "*.ts" -exec chmod 644 {} +
find "$BUILD_DIR/$PLUGIN_NAME" -type f -name "*.qm" -exec chmod 644 {} +
find "$BUILD_DIR/$PLUGIN_NAME" -type d -exec chmod 755 {} +

# --- Step 5: Remove empty directories ---
echo "[5/7] Removing empty directories..."
find "$BUILD_DIR/$PLUGIN_NAME" -type d -empty -delete 2>/dev/null || true

# --- Step 6: Create ZIP ---
echo "[6/7] Creating ZIP archive..."
rm -f "$ZIP_PATH"
if command -v zip &> /dev/null; then
    (cd "$BUILD_DIR" && zip -r -q "$ZIP_PATH" "$PLUGIN_NAME")
else
    echo "  'zip' not found, using Python fallback..."
    python3 -c "
import zipfile, os, sys
build_dir = sys.argv[1]
zip_path = sys.argv[2]
plugin_name = sys.argv[3]
with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
    for root, dirs, files in os.walk(os.path.join(build_dir, plugin_name)):
        for f in files:
            full_path = os.path.join(root, f)
            arcname = os.path.relpath(full_path, build_dir)
            zf.write(full_path, arcname)
print(f'  Created {zip_path}')
" "$BUILD_DIR" "$ZIP_PATH" "$PLUGIN_NAME"
fi

# --- Step 7: Cleanup and report ---
echo "[7/7] Cleaning up..."
rm -rf "$BUILD_DIR" "$DIST_DIR/tracked_files.lst"

# Stats
ZIP_SIZE=$(du -h "$ZIP_PATH" | cut -f1)
FILE_COUNT=$(python3 -c "import zipfile; z=zipfile.ZipFile('$ZIP_PATH'); print(len(z.namelist()))")
PY_COUNT=$(python3 -c "import zipfile; z=zipfile.ZipFile('$ZIP_PATH'); print(len([n for n in z.namelist() if n.endswith('.py')]))")

echo ""
echo "============================================"
echo "  Build complete!"
echo "============================================"
echo "  Version:    $VERSION"
echo "  Output:     $ZIP_PATH"
echo "  Size:       $ZIP_SIZE"
echo "  Files:      $FILE_COUNT total ($PY_COUNT Python)"
echo "============================================"
echo ""
if [ "$CLOUD" -eq 0 ]; then
    echo "The whole repository, for a QGIS of ours: NOT for plugins.qgis.org (see --cloud)"
elif [ -z "$SERVED" ]; then
    echo "NOT checked against the texts of the service: build it with --served before an upload"
else
    echo "Before an upload: scripts/check_service_texts.py, then scripts/publish_qgis.py --validate-only"
fi
