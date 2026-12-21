#!/usr/bin/env bash
# One scene of the audit of 21/12/2026 in a QGIS without a screen (Docker). The scenes record what they see, they do
# not pass or fail: read <out>/<scene>_<image>_<lang>/audit.json and its shots/.
#
#   docs/audits/2026-12-21-scenes/run_scene.sh scene_3_rows.py [image] [lang] [out folder]
#
# One QGIS at a time on a small machine (3 GB each). FM_AUDIT_ONLY=T1,W2 runs some scenes of scene_2..4 only.
set -u
here="$(cd "$(dirname "$0")" && pwd)"
src="$(cd "$here/../../.." && pwd)"   # the plugin folder, which must be named filter_mate
scene="$1"; image="${2:-qgis/qgis:ltr}"; lang="${3:-fr}"; out="${4:-/tmp/fm_audit_scenes}"
name="$(basename "$scene" .py)_$(echo "$image" | tr '/:' '__')_${lang}"
work="$out/$name"; rm -rf "$work" 2>/dev/null; mkdir -p "$work"; chmod 777 "$work"
docker run --rm --init -m 3g --network none -v "$src:/src:ro" -v "$work:/tmp/work" \
  -e FM_AUDIT_ONLY="${FM_AUDIT_ONLY:-}" "$image" bash -c \
 "mkdir -p /tmp/s/filter_mate && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \
  timeout 1500 dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \
  --lang $lang --profiles-path /tmp/work/profiles --profile bench \
  --code /tmp/s/filter_mate/docs/audits/2026-12-21-scenes/$(basename "$scene") > /tmp/work/qgis.log 2>&1; \
  echo EXIT=\$? >> /tmp/work/qgis.log; rm -rf /tmp/work/profiles; chmod -R a+rwX /tmp/work"
echo "$work: $(grep -c '^PASS' "$work/checks.log" 2>/dev/null || echo 0) notes, $(tail -1 "$work/qgis.log" 2>/dev/null)"
