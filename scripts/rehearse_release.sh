#!/usr/bin/env bash
# Plays the steps of « Releasing a version » (CONTRIBUTING.md) that leave this computer untouched and send nothing: the
# release section of the CHANGELOG, the promises, the site, the zip, its validation, the public copy with its commit and
# its tag, the invitation to Discord, the list of the addresses. All of it in a new directory, on the commit checked
# out here.
#
#   bash scripts/rehearse_release.sh <new directory> [--served <agent_texts.json>] [--values <sheet.ini>] [--descriptor <json>]
#
# A line « TO DO » is something a person writes before the release; it does not fail the rehearsal.
#
# --served      the texts of the service (../filtermate-cloud/filtermate_cloud/agent_texts.json)
# --values      the sheet of the site (~/.config/filtermate/release-site.ini)
# --descriptor  what the service offers, saved; without it, the service is asked (https://filtermate.cloud, read only)
#
# It reads the public repository (git clone) and never can push there: the clone has no address to push to. Every step is
# played, whatever the one before said; the last lines give the result of each. Exit status: 0 when all of them passed.
set -uo pipefail

here=$(cd "$(dirname "$0")/.." && pwd)
out=${1:?Usage: rehearse_release.sh <new directory> [--served FILE] [--values FILE] [--descriptor FILE]}; shift
served=$here/../filtermate-cloud/filtermate_cloud/agent_texts.json
values=$HOME/.config/filtermate/release-site.ini
service=(--url https://filtermate.cloud)
while [ $# -gt 0 ]; do
    case "$1" in
        --served) served=$(realpath "$2"); shift 2 ;;
        --values) values=$(realpath "$2"); shift 2 ;;
        --descriptor) service=(--descriptor "$(realpath "$2")"); shift 2 ;;
        *) echo "Unknown argument: $1"; exit 2 ;;
    esac
done
[ ! -e "$out" ] || { echo "$out exists: name a new directory"; exit 2; }
[ -z "$(git -C "$here" status --porcelain)" ] || { echo "Something is left to commit: what is rehearsed is a commit"; exit 2; }
mkdir -p "$out" && out=$(realpath "$out")
tree=$out/filter_mate public=$out/filter_mate-public
results=() failed=0

step() {  # step <name> <command...>: its output in <name>.log
    local name=$1; shift
    if "$@" > "$out/$name.log" 2>&1; then
        results+=("passed  $name: $(tail -n 1 "$out/$name.log" | cut -c1-150)")
    else
        results+=("FAILED  $name: $(tail -n 1 "$out/$name.log" | cut -c1-150)"); failed=1
    fi
    echo "${results[-1]}"
}

version_section() {
    git clone -q --no-hardlinks "$here" "$tree" && git -C "$tree" checkout -q --detach "$(git -C "$here" rev-parse HEAD)" || return 1
    git -C "$tree" remote remove origin
    version=$(sed -n 's/^version=//p' "$tree/metadata.txt")
    python3 - "$tree/CHANGELOG.md" "$version" <<'PY'
import datetime, re, sys
path, version = sys.argv[1:]
source = open(path, encoding='utf-8').read()
if re.search(rf'^## \[{re.escape(version)}\]', source, re.M):
    print(f'CHANGELOG has its section {version}')
else:
    print(f'TO DO: CHANGELOG has no section {version}; one was added to this copy only')
    source = source.replace('## [Unreleased]\n', f'## [Unreleased]\n\n## [{version}] - {datetime.date.today()}\n', 1)
    open(path, 'w', encoding='utf-8').write(source)
assert re.search(rf'^## \[{re.escape(version)}\] - \d{{4}}-\d\d-\d\d$', source, re.M), 'no section of the version'
PY
}
commit_section() { git -C "$tree" -c user.name=rehearsal -c user.email=rehearsal@invalid commit -qam "Rehearsal of $version" --allow-empty && echo "rehearsed as $(git -C "$tree" log --format=%h -1), from $(git -C "$here" rev-parse --short HEAD)"; }
build_zip() { cd "$tree" && bash scripts/prepare_plugin_zip.sh --cloud --served "$served" && ls dist/filter_mate_v"$version"-cloud.zip; }
public_copy() {
    git clone -q --depth 1 https://github.com/imagodata/filter_mate.git "$public" && git -C "$public" remote set-url --push origin no-push-in-a-rehearsal || return 1
    (cd "$tree" && python3 scripts/public_copy.py "$zip" "$public") || return 1
    git -C "$public" -c user.name=rehearsal -c user.email=rehearsal@invalid commit -qm "FilterMate $version" && git -C "$public" tag "v$version" \
        && echo "public commit and tag v$version made here, $(git -C "$public" show --shortstat --format= HEAD | xargs); nothing pushed"
}

version=''
version_section > "$out/0-version.log" 2>&1 || { cat "$out/0-version.log"; exit 1; }
version=$(sed -n 's/^version=//p' "$tree/metadata.txt")
zip=$tree/dist/filter_mate_v$version-cloud.zip
results+=("$(sed 's/^TO DO: /TO DO   0-changelog: /; s/^CHANGELOG has/passed  0-changelog: CHANGELOG has/' "$out/0-version.log" | tail -n 1)")
echo "${results[-1]}"
step 0-version commit_section
step 0-invitations python3 "$tree/scripts/check_release_links.py" --invitations
step 1-texts python3 "$tree/scripts/check_service_texts.py" --served "$served"
step 2-settings python3 "$tree/scripts/build_release_site.py" --values "$values" --server-lines
step 2-site python3 "$tree/scripts/build_release_site.py" --values "$values" --out "$out/site"
step 2-promises python3 "$tree/scripts/check_release_promises.py" "${service[@]}" --site "$out/site"
step 4-zip build_zip
step 5-validate python3 "$tree/scripts/publish_qgis.py" "$zip" --validate-only
step 6-public public_copy
step 11-listed python3 "$tree/scripts/check_release_links.py"
echo
printf '%s\n' "${results[@]}"
[ ! -f "$zip" ] || sha256sum "$zip"
echo "Nothing was sent. Left to a person: the service (1), the site (3), the push (6, 7), plugins.qgis.org (8), the Release (9)."
exit "$failed"
