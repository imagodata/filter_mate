#!/usr/bin/env python3
"""The public repository of a version: the files of its published zip, and what goes with them.

The development, the texts of the agent and the bench stay in this repository. The public one gets one commit for each
version, made of:

- every file of the zip of FilterMate Cloud, byte for byte (plugins.qgis.org asks that both be the same);
- ``EXTRAS``: the sources of the translations, the standalone application (installed from the public main), a few docs;
- ``scripts/public_files``: pages written for that repository (CONTRIBUTING.md, docs/AGENT_MODE.md, .gitignore).

In a doc, what stands between ``<!--private-->`` and ``<!--/private-->`` stays here.

    bash scripts/prepare_plugin_zip.sh --cloud --served <agent_texts.json>
    python3 scripts/public_copy.py dist/filter_mate_v<version>-cloud.zip <folder>

``folder`` is new or empty, or a clean checkout of the public repository: its files are replaced and the change is staged,
never committed nor pushed. Nothing is written when a check fails: a zip that is not the one of FilterMate Cloud, a text
of the agent in words, a word of the inside (``publish_qgis.PRIVATE_WORDS``), a link or a path to a file left here.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess  # nosec B404 - argument lists, never a shell
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List, Set

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_qgis  # noqa: E402
import served_stubs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "scripts" / "public_files"
EXTRAS = (
    "i18n/*.ts", "i18n/FilterMate.pro",
    "standalone/*", "pyproject.toml", "scripts/build_wheel.sh",
    "docs/AI_AND_DATA.md", "docs/AUTOMATION.md", "docs/SEGMENTATION.md", "docs/STANDALONE.md",
    "docs/favorites_sharing/*.md", "docs/examples/skills/*", "docs/releases/*.md",
    ".github/ISSUE_TEMPLATE/config.yml",
)
PRIVATE_PART = re.compile(r"<!--private-->.*?<!--/private-->", re.DOTALL)
# A file of the public main, by its address: the plugin, the site and the versions already installed open them.
ON_MAIN = re.compile(r"(?:github\.com/imagodata/filter_mate/(?:blob|raw)/main|"
                     r"raw\.githubusercontent\.com/imagodata/filter_mate/main)/([\w./-]+[\w-])")
LINK = re.compile(r"\]\(([^)\s]+)\)|(?:src|href)=\"([^\"]+)\"")
# A path of this repository a page tells the reader to open or to run.
PATH_SAID = re.compile(r"(?<![\w/.-])((?:scripts|tests|website|docs/superpowers|docs/internal|docs/audits|"
                       r"filtermate_api/server|filtermate_api/mcp)/[\w./-]*\w)")


def _git(folder: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True,  # nosec B603 B607
                          text=True, encoding="utf-8").stdout


def extras() -> List[str]:
    """The files of ``EXTRAS`` git tracks (``*`` goes through folders)."""
    found = [name for name in _git(ROOT, "ls-files", "-z", "--", *EXTRAS).split("\0") if name]
    for pattern in EXTRAS:
        if not _git(ROOT, "ls-files", "--", pattern).strip():
            raise SystemExit(f"ERROR: nothing tracked for {pattern} (EXTRAS of scripts/public_copy.py)")
    return found


def public_text(text: str) -> str:
    """``text`` without its private parts."""
    out = PRIVATE_PART.sub("", text)
    if "<!--private-->" in out or "<!--/private-->" in out:
        raise ValueError("a private part is opened or closed alone")
    return re.sub(r"\n{3,}", "\n\n", out).rstrip("\n") + "\n" if out != text else text


def assemble(archive: Path, tree: Path) -> Dict[str, Set[str]]:
    """Writes the public repository in ``tree`` (new). The paths, by where they come from."""
    tree.mkdir(parents=True)
    came: Dict[str, Set[str]] = {"zip": set(), "extras": set(), "pages": set()}
    with zipfile.ZipFile(archive) as held:
        for info in held.infolist():
            if info.is_dir():
                continue
            name = info.filename.split("/", 1)[1]
            target = tree / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(held.read(info))
            came["zip"].add(name)
    pages = {path.relative_to(PAGES).as_posix(): path for path in PAGES.rglob("*") if path.is_file()}
    for kind, files in (("extras", {name: ROOT / name for name in extras()}), ("pages", pages)):
        for name, source in files.items():
            target = tree / name
            if target.exists():
                raise SystemExit(f"ERROR: {name} is in the published zip already: one source for each file")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, target)
            if source.suffix == ".md":
                try:
                    target.write_text(public_text(source.read_text(encoding="utf-8")), encoding="utf-8")
                except ValueError as exc:
                    raise SystemExit(f"ERROR: {name}: {exc}") from None
            came[kind].add(name)
    return came


def dead_ends(tree: Path, said_in: Set[str], site: Path) -> List[str]:
    """The links and paths that lead to a file left in this repository."""
    problems = []
    for path in sorted(tree.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in served_stubs.READ + (".sh", ".ps1"):
            continue
        name, text = path.relative_to(tree).as_posix(), path.read_text(encoding="utf-8", errors="replace")
        problems += [f"{name}: opens {there} of the public main, which is not in it"
                     for there in sorted(set(ON_MAIN.findall(text))) if not (tree / there).exists()]
        if path.suffix != ".md":
            continue
        if name != "CHANGELOG.md":  # it tells the past, with the paths of then
            for link in {a or b for a, b in LINK.findall(text)}:
                there = link.split("#")[0].split("?")[0]
                if there and not re.match(r"[a-z]+:", there) and not (path.parent / there).exists():
                    problems.append(f"{name}: links to {there}, which is not in it")
        if name in said_in:
            problems += [f"{name}: names {there}, which is not in it"
                         for there in sorted(set(PATH_SAID.findall(text))) if not (tree / there).exists()]
    for page in sorted(site.glob("*.html")):
        problems += [f"website/{page.name}: opens {there} of the public main, which is not in it"
                     for there in sorted(set(ON_MAIN.findall(page.read_text(encoding="utf-8")))) if not (tree / there).exists()]
    return problems


def check(tree: Path, came: Dict[str, Set[str]]) -> List[str]:
    """What is wrong with the public repository: nothing when it may be shown."""
    added = came["extras"] | came["pages"]  # publish_qgis.validate has read the files of the zip
    texts = served_stubs._probe(ROOT)["texts"]
    problems = [f"{name} holds words of the agent: {', '.join(keys[:3])}"
                for name, keys in served_stubs._left_in_words(tree, texts, added).items()]
    for name in sorted(added):
        problems += publish_qgis.private_words(name, (tree / name).read_bytes())
        if name.lower().endswith(publish_qgis.FORBIDDEN_EXTENSIONS + (".zip",)):
            problems.append(f"{name}: a file of this type has no place in the repository")
    return problems + dead_ends(tree, added | {"README.md"}, ROOT / "website")


def _destination(folder: Path) -> bool:
    """Whether ``folder`` is a checkout to replace; refuses this repository and a folder that holds something else."""
    if not folder.exists() or not any(folder.iterdir()):
        return False
    if not (folder / ".git").exists():
        raise SystemExit(f"ERROR: {folder} is neither empty nor a git checkout")
    here, there = (Path(_git(place, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()) for place in (ROOT, folder))
    if here == there:
        raise SystemExit(f"ERROR: {folder} is a checkout of this repository, not a clone of the public one")
    if _git(folder, "status", "--porcelain").strip():
        raise SystemExit(f"ERROR: {folder} has changes that are not committed")
    return True


def replace(tree: Path, folder: Path, checkout: bool) -> None:
    """Puts ``tree`` in ``folder``; in a checkout, instead of the files it tracks, and staged."""
    if checkout:
        _git(folder, "rm", "-r", "-q", "--ignore-unmatch", ".")
    shutil.copytree(tree, folder, dirs_exist_ok=True)
    if checkout:
        # --force: a rule of .gitignore must not leave a file of the plugin out (memory/ once did in the wheel).
        _git(folder, "-c", "core.autocrlf=false", "add", "--all", "--force", ".")
        staged = {name for name in _git(folder, "ls-files", "-z").split("\0") if name}
        built = {path.relative_to(tree).as_posix() for path in tree.rglob("*") if path.is_file()}
        if staged != built:
            raise SystemExit(f"ERROR: what is staged is not the copy: {sorted(staged ^ built)[:5]}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path, help="the zip of prepare_plugin_zip.sh --cloud")
    parser.add_argument("folder", type=Path, help="a new folder, or a clean checkout of the public repository")
    args = parser.parse_args(argv)
    folder = args.folder.resolve()
    checkout = _destination(folder)
    try:
        version = publish_qgis.validate(args.archive, agent=True)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as work:
        tree = Path(work).resolve() / "public"
        came = assemble(args.archive, tree)
        problems = check(tree, came)
        for problem in problems:
            print(f"ERROR: {problem}", file=sys.stderr)
        if problems:
            print(f"{len(problems)} problem(s): nothing written", file=sys.stderr)
            return 1
        replace(tree, folder, checkout)
    print(f"FilterMate {version} in {folder}: {len(came['zip'])} files of the zip, {len(came['extras'])} more, "
          f"{len(came['pages'])} pages of its own; no text of the agent" + (", staged, not committed" if checkout else ""))
    if f"## [{version}]" not in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"):
        print(f"To do before the release: CHANGELOG.md has no section ## [{version}] yet")
    return 0


if __name__ == "__main__":
    sys.exit(main())
