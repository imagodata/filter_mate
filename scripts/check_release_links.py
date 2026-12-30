#!/usr/bin/env python3
"""The addresses the published plugin opens or cites, and whether each one answers.

Read in what is delivered (the dialogs and the code that opens a page, the metadata, the README, the installers of the
standalone application, the docs of the public repository), plus those a version must have, computed from
``metadata.txt``: the site, its guide and upgrade pages, the public Release, the zip of the public tag. An invitation to
Discord is asked to the API of Discord: its page answers 200 even when the invitation is no longer valid.

    python3 scripts/check_release_links.py              # list them, asks nothing to anyone
    python3 scripts/check_release_links.py --invitations  # asks the invitations to Discord only; before the publication
    python3 scripts/check_release_links.py --online     # asks each one; after the publication

Exit status when it asks: 0 when every address answers 200 (redirects followed) and no invitation expires, 1 otherwise.
``--via http://127.0.0.1:<port>`` asks another server for ``/<host>/<path>`` instead (the tests).
"""
from __future__ import annotations

import argparse
import configparser
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import public_copy  # noqa: E402

ROOT = public_copy.ROOT
SITE = "https://www.filtermate.cloud"
REPO = "https://github.com/imagodata/filter_mate"
RAW = "https://raw.githubusercontent.com/imagodata/filter_mate"
SOURCES = ("metadata.txt", "README.md", "filter_mate.py", "ui/**/*.py", "config/config.default.json",
           "standalone/install.sh", "standalone/install.ps1", "scripts/public_files/docs/*.md",
           ".github/ISSUE_TEMPLATE/config.yml")
# Ours only: the addresses of others (basemaps, models) are not of a release.
OURS = re.compile(r"https?://(?:(?:www\.)?filtermate\.cloud|github\.com/imagodata|raw\.githubusercontent\.com/imagodata|"
                  r"plugins\.qgis\.org/plugins/filter_mate|discord\.gg)(?![\w.-])")
INVITATION = re.compile(r"https://discord\.gg/([\w-]+)$")
INVITES = "https://discord.com/api/v10/invites/"
ADDRESS = re.compile(r"https?://[^\s\"'<>()\[\]`|\\}]+")


def version(root: Path) -> str:
    metadata = configparser.ConfigParser(interpolation=None)
    metadata.read_string((root / "metadata.txt").read_text(encoding="utf-8"))
    return metadata.get("general", "version").strip()


def upgrade_series(root: Path) -> str:
    """The minor version whose page ``upgrade-<it>.html`` the dialog of what is new opens (filter_mate.py)."""
    found = re.search(r"^\s*UPGRADE_SERIES\s*=\s*'(\d+\.\d+)'", (root / "filter_mate.py").read_text(encoding="utf-8"), re.M)
    if not found:
        raise ValueError("filter_mate.py no longer says UPGRADE_SERIES")
    return found.group(1)


def expected(root: Path) -> list:
    """The addresses this version needs, whether or not a text says them."""
    number, series = version(root), upgrade_series(root)
    pages = ("guide", f"upgrade-{series}", "cloud", "feedback")
    return ([f"{SITE}/"] + [f"{SITE}/{page}{suffix}" for page in pages for suffix in (".html", ".fr.html")]
            + [f"{REPO}/blob/main/docs/AI_AND_DATA.md", f"{REPO}/releases", f"{REPO}/releases/tag/v{number}",
               f"{REPO}/releases/download/v{number}/filter_mate_v{number}-cloud.zip",
               f"{REPO}/archive/refs/tags/v{number}.zip",
               f"{RAW}/v{number}/standalone/install.sh", f"{RAW}/v{number}/standalone/install.ps1"])


def sources(root: Path) -> list:
    """The delivered files: SOURCES, and the docs public_copy.py adds to the public repository."""
    files = set()
    for pattern in SOURCES + tuple(name for name in public_copy.EXTRAS if name.startswith("docs/")):
        if pattern.endswith("/*"):
            pattern = pattern[:-1] + "**/*"
        files.update(path for path in root.glob(pattern) if path.is_file())
    return sorted(files)


def cited(root: Path) -> dict:
    """``{address: [file:line, ...]}`` of our addresses in the delivered files. An address built at run time (``{page}``,
    ``$VERSION``) is left out: ``expected`` names those."""
    found = {}
    for path in sources(root):
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for match in ADDRESS.finditer(line):
                address = match.group(0).split("#")[0].rstrip(".,;:!?*")
                if OURS.match(address) and "{" not in address and "$" not in address:
                    found.setdefault(address, []).append(f"{path.relative_to(root).as_posix()}:{number}")
    return found


def addresses(root: Path) -> dict:
    """Every address to ask, with where it comes from."""
    found = cited(root)
    for address in expected(root):
        found.setdefault(address, []).append("needed by this version")
    return found


def answer(address: str, via: str = "", timeout: int = 30) -> str:
    """"" when ``address`` answers 200, else what it answered. An invitation must also have no date of end."""
    invited = INVITATION.match(address)
    if invited:
        address = INVITES + invited.group(1)
    if via:
        parts = urlsplit(address)
        address = f"{via.rstrip('/')}/{parts.netloc}{parts.path or '/'}" + (f"?{parts.query}" if parts.query else "")
    request = urllib.request.Request(address, headers={"User-Agent": "release-link-check"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310 - http(s) only, see OURS
            if response.status != 200:
                return f"HTTP {response.status}"
            ends = json.load(response).get("expires_at") if invited else None
            return f"expires on {ends}" if ends else ""
    except urllib.error.HTTPError as exc:
        return f"HTTP {exc.code}"
    except (OSError, ValueError) as exc:
        return f"no answer: {getattr(exc, 'reason', exc)}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    asked = parser.add_mutually_exclusive_group()
    asked.add_argument("--online", action="store_true", help="ask each address")
    asked.add_argument("--invitations", action="store_true", help="ask the invitations to Discord only")
    parser.add_argument("--via", default="", help="when it asks: the server asked instead, on this computer")
    parser.add_argument("--root", type=Path, default=ROOT, help="the tree read")
    args = parser.parse_args(argv)
    if args.via and urlsplit(args.via).hostname not in ("127.0.0.1", "localhost"):
        parser.error("--via is for a server of this computer")
    try:
        found = addresses(args.root)
        if args.invitations:
            found = {address: where for address, where in found.items() if INVITATION.match(address)}
        number = version(args.root)
    except (OSError, ValueError, configparser.Error) as exc:
        print(f"NOT CHECKED: {exc}")
        return 1
    missing = 0
    for address, where in sorted(found.items()):
        said = f"{where[0]}" + (f" (+{len(where) - 1})" if len(where) > 1 else "")
        if not (args.online or args.invitations):
            print(f"{address}  <- {said}")
            continue
        wrong = answer(address, args.via)
        missing += bool(wrong)
        print(f"{'MISSING' if wrong else 'ok':8}{address}  <- {said}" + (f": {wrong}" if wrong else ""))
    if not (args.online or args.invitations):
        print(f"FilterMate {number}: {len(found)} addresses, none asked (--online asks them, --invitations those of Discord)")
        return 0
    print(f"FilterMate {number}: {missing} of {len(found)} addresses do not answer" if missing
          else f"FilterMate {number}: the {len(found)} addresses answer")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
