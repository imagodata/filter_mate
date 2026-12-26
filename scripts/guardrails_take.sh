#!/usr/bin/env bash
# Record one take of "Three guardrails" (scripts/guardrails_capture.py) without a screen: QGIS in Docker under Xvfb.
#
#   scripts/guardrails_take.sh <take> [fr|en]
#
#   FM_GUARD_PROVIDER  scripted (default: a rehearsal, the model is played, never published) | cloud
#   FM_AGENT_SESSION   for cloud, the session of a FilterMate Cloud account (environment only); FM_AGENT_MODEL its model
#   FM_WORK            work folder (default ~/dev/fm-video-guardrails): data/, out/<take>/urumea/, profiles/
#   FM_PLUGIN_SRC      the plugin filmed (default: this checkout); FM_IMAGE the Docker image
#   FM_DOCKER_ARGS     more arguments of docker run
# data/zone_inondable_urumea_t100.gpkg must exist: see docs/communication/agent-guardrails/README.md.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
WORK="${FM_WORK:-$HOME/dev/fm-video-guardrails}"
IMAGE="${FM_IMAGE:-fm-video-pdf-lot5}"
TAKE="${1:?take name}"; LNG="${2:-fr}"
[[ "$TAKE" =~ ^[a-z0-9-]+$ ]] || { echo "invalid take: $TAKE" >&2; exit 2; }
[ ! -e "$WORK/out/$TAKE/urumea/meta.json" ] || { echo "take exists: $TAKE" >&2; exit 2; }
[ -s "$WORK/data/zone_inondable_urumea_t100.gpkg" ] || { echo "missing $WORK/data/zone_inondable_urumea_t100.gpkg" >&2; exit 2; }
mkdir -p "$WORK"/{plugins,out/"$TAKE",scripts,cache,profiles/profiles,data}
cp "$REPO"/scripts/{site_videos.py,site_stills.json,guardrails_capture.py} "$WORK/scripts/"
rsync -a --delete --exclude .git --exclude .github --exclude .claude --exclude tests --exclude website --exclude docs \
    --exclude scripts --exclude knowledge --exclude logs --exclude __pycache__ --exclude '*.pyc' --exclude dist \
    "${FM_PLUGIN_SRC:-$REPO}/" "$WORK/plugins/filter_mate/"
PROFILE="guard-$TAKE"
DIR="$WORK/profiles/profiles/$PROFILE"; rm -rf "$DIR"; mkdir -p "$DIR/QGIS"
printf '%s\n' '[Processing]' 'hasPortedOldLog=true' '' '[PythonPlugins]' 'processing=true' 'filter_mate=true' '' \
    '[qgis]' 'style=fusion' 'toolbarIconSize=24' '' '[authentication]' 'using-generated-random-password=true' '' \
    '[rendering]' 'main-canvas-preview-jobs=true' '' '[FilterMate]' 'discord_welcome_dismissed=true' \
    'whats_new_seen=99' "agent\\setup_offered_version=$(sed -n 's/^version=//p' "${FM_PLUGIN_SRC:-$REPO}/metadata.txt")" '' \
    '[locale]' "userLocale=$LNG" 'overrideFlag=true' > "$DIR/QGIS/QGIS4.ini"
cp "$DIR/QGIS/QGIS4.ini" "$DIR/QGIS/QGIS3.ini"
commit=$(git -C "${FM_PLUGIN_SRC:-$REPO}" rev-parse HEAD 2>/dev/null || echo unknown)
printf '{"plugin_commit": "%s", "plugin_version": "%s", "image": "%s", "provider": "%s", "language": "%s"}\n' \
    "$commit" "$(sed -n 's/^version=//p' "${FM_PLUGIN_SRC:-$REPO}/metadata.txt")" "$IMAGE" "${FM_GUARD_PROVIDER:-scripted}" "$LNG" \
    > "$WORK/out/$TAKE/provenance.json"
# shellcheck disable=SC2086
docker run --rm --init ${FM_DOCKER_ARGS:-} --name "fmguard_$TAKE" --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e XDG_CACHE_HOME=/w/cache -e FILTERMATE_NO_FEEDBACK_INVITE=1 -e QGIS_PLUGINPATH=/w/plugins \
    -e FM_VIDEO_OUT="/w/out/$TAKE" -e FM_CLIP=urumea -e FM_GUARD_LANG="$LNG" \
    -e FM_GUARD_PROVIDER="${FM_GUARD_PROVIDER:-scripted}" -e FM_AGENT_MODEL -e FM_AGENT_SESSION -e FM_AGENT_URL \
    -v "$WORK:/w" "$IMAGE" \
    timeout "${FM_TIMEOUT:-1500}" dbus-run-session -- xvfb-run -a -s '-screen 0 1920x1200x24' \
    qgis --nologo --noversioncheck --lang "$LNG" --profiles-path /w/profiles --profile "$PROFILE" \
    --code /w/scripts/guardrails_capture.py > "$WORK/out/$TAKE.stdout.txt" 2>&1 \
    || { echo "take $TAKE failed; see $WORK/out/$TAKE.stdout.txt and out/$TAKE/urumea/capture.log" >&2; exit 1; }
grep -E 'guardrails provider|card |completed|verified|proof|stopped|CAPTURE FAILED' "$WORK/out/$TAKE/urumea/capture.log" | cut -c1-260
