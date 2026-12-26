# -*- coding: utf-8 -*-
"""scripts/public_copy.py: the public repository of a version is its published zip, a few files more, and nothing of the inside."""
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
pytestmark = pytest.mark.unit


@pytest.fixture
def copy(monkeypatch):
    monkeypatch.setattr(sys, "path", [str(SCRIPTS)] + sys.path)
    import public_copy
    return public_copy


@pytest.fixture
def repository(tmp_path):
    """A small checkout of git, as the public one is."""
    folder = tmp_path / "public"
    folder.mkdir()
    (folder / "old.py").write_text("x = 1\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qm", "old"]):
        subprocess.run(["git", "-C", str(folder), *args], check=True)
    return folder


def _zip(path, files):
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr("filter_mate/" + name, content)
    return path


def test_a_private_part_stays_here(copy):
    text = "One<!--private--> `scripts/x.py`<!--/private-->.\n\n<!--private-->\n## Bench\n\nall of it\n<!--/private-->\n\n## End\n"
    assert copy.public_text(text) == "One.\n\n## End\n"
    assert copy.public_text("as it is\n\n\n\nkept") == "as it is\n\n\n\nkept"
    for alone in ("a <!--private--> b", "a <!--/private--> b"):
        with pytest.raises(ValueError, match="alone"):
            copy.public_text(alone)


@pytest.mark.parametrize("line, said", [
    ("see github.com/imagodata/filter_mate-private", True), ("../filtermate-cloud/agent_texts.json", True),
    ("the private repository holds it", True), ("secrets.CLOUD_SERVICE_TOKEN", True), ("OSGEO_PASSWORD=x", True),
    ("/home/simon/dev/x.py", True), ("C:\\Users\\Simon\\x", True), ("<!--private-->", True),
    ("https://filtermate.cloud/compte", False), ("a private library of favorites", False), ("/home/user/x", False),
    ("https://github.com/imagodata/filter_mate/issues", False)])
def test_the_words_of_the_inside_are_found_and_those_of_the_user_are_not(copy, line, said):
    found = copy.publish_qgis.private_words("a.md", ("first\n" + line).encode())
    assert bool(found) is said and all(problem.startswith("a.md:2 says ") for problem in found)
    assert copy.publish_qgis.private_words("a.png", line.encode()) == []


def test_the_pages_of_the_public_repository_say_nothing_of_the_inside(copy):
    """Read here too, without a build: the script would stop on the day of the release."""
    pages = {path.relative_to(copy.PAGES).as_posix(): path for path in copy.PAGES.rglob("*") if path.is_file()}
    assert {"CONTRIBUTING.md", "docs/AGENT_MODE.md", ".gitignore"} <= set(pages)
    held = {name: ROOT / name for name in copy.extras()}
    assert not set(pages) & set(held)
    for name, path in {**held, **pages, "README.md": ROOT / "README.md", "CHANGELOG.md": ROOT / "CHANGELOG.md"}.items():
        content = path.read_bytes()
        if name.endswith(".md"):
            content = copy.public_text(content.decode("utf-8")).encode("utf-8")
            if name != "CHANGELOG.md":
                here = set(copy.PATH_SAID.findall(content.decode("utf-8"))) - set(held)
                assert not here, f"{name} names {here}: between <!--private--> and <!--/private-->, or in EXTRAS"
        assert copy.publish_qgis.private_words(name, content) == []


def test_the_zip_has_no_page_of_the_inside():
    script = (SCRIPTS / "prepare_plugin_zip.sh").read_text(encoding="utf-8")
    assert "--exclude='/CONTRIBUTING.md'" in script and "--exclude='docs'" in script


def test_what_leads_nowhere_is_found(copy, tmp_path):
    tree, site = tmp_path / "tree", tmp_path / "site"
    (tree / "docs").mkdir(parents=True)
    site.mkdir()
    (tree / "README.md").write_text(
        "[a](docs/A.md#top) [b](docs/B.md) [c](https://example.org/x) `tests/x.py` <img src=\"img/no.png?v=1\">", encoding="utf-8")
    (tree / "docs" / "A.md").write_text("[up](../README.md)", encoding="utf-8")
    (tree / "code.py").write_text("U = 'https://github.com/imagodata/filter_mate/blob/main/docs/GONE.md#x'\n", encoding="utf-8")
    (site / "index.html").write_text(
        '<a href="https://github.com/imagodata/filter_mate/blob/main/docs/A.md">a</a>'
        '<a href="https://raw.githubusercontent.com/imagodata/filter_mate/main/install.sh">b</a>', encoding="utf-8")
    problems = copy.dead_ends(tree, {"README.md"}, site)
    assert sorted(re.findall(r"(?:to|opens|names) (\S+?)(?:,| of)", " | ".join(problems))) == [
        "docs/B.md", "docs/GONE.md", "img/no.png", "install.sh", "tests/x.py"]


def test_the_files_are_those_of_the_zip_and_one_source_gives_each(copy, tmp_path, monkeypatch):
    pages = tmp_path / "pages"
    pages.mkdir()
    (pages / "CONTRIBUTING.md").write_text("how\n", encoding="utf-8")
    monkeypatch.setattr(copy, "PAGES", pages)
    monkeypatch.setattr(copy, "extras", lambda: ["docs/AUTOMATION.md"])
    came = copy.assemble(_zip(tmp_path / "a.zip", {"a.py": "x = 1\r\n"}), tmp_path / "one")
    assert came == {"zip": {"a.py"}, "extras": {"docs/AUTOMATION.md"}, "pages": {"CONTRIBUTING.md"}}
    assert (tmp_path / "one" / "a.py").read_bytes() == b"x = 1\r\n"
    assert "private-->" not in (tmp_path / "one" / "docs" / "AUTOMATION.md").read_text(encoding="utf-8")
    with pytest.raises(SystemExit, match="one source"):
        copy.assemble(_zip(tmp_path / "b.zip", {"CONTRIBUTING.md": "other"}), tmp_path / "two")


def test_a_checkout_gets_the_copy_staged_and_never_committed(copy, repository, tmp_path):
    tree = tmp_path / "tree"
    (tree / "memory").mkdir(parents=True)
    (tree / ".gitignore").write_text("memory/\n", encoding="utf-8")
    (tree / "memory" / "backend.py").write_bytes(b"x = 1\r\n")
    head = copy._git(repository, "rev-parse", "HEAD")
    assert copy._destination(repository) is True
    copy.replace(tree, repository, True)
    assert copy._git(repository, "ls-files").split() == [".gitignore", "memory/backend.py"]  # ignored, and there
    assert not (repository / "old.py").exists() and copy._git(repository, "rev-parse", "HEAD") == head
    with pytest.raises(SystemExit, match="not committed"):
        copy._destination(repository)


def test_a_folder_that_holds_something_else_is_left_alone(copy, tmp_path):
    assert copy._destination(tmp_path / "new") is False
    (tmp_path / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(SystemExit, match="neither empty"):
        copy._destination(tmp_path)
    with pytest.raises(SystemExit, match="checkout of this repository"):
        copy._destination(ROOT)


def test_nothing_is_written_when_the_zip_is_not_the_published_one(copy, tmp_path, capsys):
    files = {"metadata.txt": "[general]\nversion=1.0\n", "__init__.py": "def classFactory(iface):\n    return None\n",
             "filter_mate.py": "x = 1\n"}
    assert copy.main([str(_zip(tmp_path / "a.zip", files)), str(tmp_path / "out")]) == 1
    assert "not the plugin of FilterMate Cloud" in capsys.readouterr().err and not (tmp_path / "out").exists()
