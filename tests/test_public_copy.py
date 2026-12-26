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
    """A small clone of the public repository."""
    folder = tmp_path / "public"
    folder.mkdir()
    (folder / "old.py").write_text("x = 1\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qm", "old"]):
        subprocess.run(["git", "-C", str(folder), *args], check=True)
    subprocess.run(["git", "-C", str(folder), "remote", "add", "origin", "https://github.com/imagodata/filter_mate.git"], check=True)
    return folder


def _zip(path, files):
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr("filter_mate/" + name, content)
    return path


def test_a_private_part_stays_here(copy, tmp_path):
    text = "One<!--private--> `scripts/x.py`<!--/private-->.\n\n<!--private-->\n## Bench\n\nall of it\n<!--/private-->\n\n## End\n"
    public_text = copy.served_stubs.public_text
    assert public_text(text) == public_text(text.replace("<!--", "<!-- ").replace("-->", " -->")) == "One.\n\n## End\n"
    assert public_text("as it is\n\n\n\nkept") == "as it is\n\n\n\nkept"
    for alone in ("a <!--private--> b", "a <!-- /private --> b"):
        with pytest.raises(ValueError, match="alone"):
            public_text(alone)
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "README.md").write_text(text, encoding="utf-8")
    (tmp_path / "README.md").write_text("as it is", encoding="utf-8")
    assert copy.served_stubs.cut_private_parts(tmp_path) == [str(Path("skills") / "README.md")]
    assert (tmp_path / "skills" / "README.md").read_text(encoding="utf-8") == "One.\n\n## End\n"


@pytest.mark.parametrize("line, said", [
    ("see github.com/imagodata/filter_mate-private", True), ("../filtermate-cloud/agent_texts.json", True),
    ("the private repository holds it", True), ("secrets.CLOUD_SERVICE_TOKEN", True), ("OSGEO_PASSWORD=x", True),
    ("/home/simon/dev/x.py", True), ("C:\\Users\\Simon\\x", True), ("<!--private-->", True), ("<!-- /private -->", True),
    ("our private\nrepository", True), ("le dépôt privé", True), ("see filtermate_cloud/agent_texts.py", True),
    ("sk-ant-REDACTED" + "x" * 20, True), ("sk_live_" + "a" * 20, True), ("-----BEGIN OPENSSH PRIVATE KEY-----", True),
    ("ssh root@51.15.200.7", True), ("version 2.3.9.3", False), ("http://127.0.0.1:8000", False), ("192.168.1.10", False),
    ("providers/filtermate_cloud.py", False),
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
            content = copy.served_stubs.public_text(content.decode("utf-8")).encode("utf-8")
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
        '<a href="https://raw.githubusercontent.com/imagodata/filter_mate/main/install.sh">b</a>'
        '<a href="https://github.com/imagodata/filter_mate/tree/main/examples">c</a>', encoding="utf-8")
    problems = copy.dead_ends(tree, site)
    assert sorted(re.findall(r"(?:to|opens|names) (\S+?)(?:,| of)", " | ".join(problems))) == [
        "docs/B.md", "docs/GONE.md", "examples", "img/no.png", "install.sh", "tests/x.py"]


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
    with pytest.raises(SystemExit, match="out of the folder"):
        copy.assemble(_zip(tmp_path / "c.zip", {"../../c.py": "x"}), tmp_path / "three")
    assert not (tmp_path / "c.py").exists()


def test_a_text_of_the_agent_is_found_in_every_kind_of_file(copy):
    said = ["Read the layer \"parcels\" before you say how many objects it has, always.",
            "Never tell the user a number the tools did not give in this conversation."]
    texts = {"system.chat.0": "\n".join(said)}
    escaped = [f"<source>{sentence.replace(chr(34), '&quot;')}</source>" for sentence in said]
    assert copy.words_of_the_agent({"standalone/start.sh": "# " + said[0], "a.pro": "x"}, texts) == [
        "standalone/start.sh holds words of the agent: system.chat.0"]
    assert copy.words_of_the_agent({"i18n/a_fr.ts": escaped[0], "i18n/a_de.ts": escaped[1]}, texts) == [
        "i18n/*.ts holds words of the agent: system.chat.0"]
    assert copy.words_of_the_agent({"i18n/a_fr.ts": "<source>Filter</source>"}, texts) == []


def test_the_installers_install_the_version_published(copy):
    files = {"standalone/install.sh": "S=refs/tags/v5.1.2.zip", "standalone/install.ps1": "S=refs/tags/v5.2.0.zip"}
    assert copy.other_versions(files, "5.2.0") == ["standalone/install.sh: installs v5.1.2, not v5.2.0"]
    here = {name: (ROOT / name).read_text(encoding="utf-8") for name in copy.INSTALLERS}
    version = re.search(r"^version=(\S+)", (ROOT / "metadata.txt").read_text(encoding="utf-8"), re.MULTILINE).group(1)
    assert copy.other_versions(here, version) == []


def test_a_zip_of_another_commit_is_refused(copy, repository, tmp_path, monkeypatch):
    monkeypatch.setattr(copy, "ROOT", repository)
    files = {"a.py": "x = 1  \n", "README.md": "One<!--private--> two<!--/private-->\n", "core/agent/x.py": "words"}
    for name, text in files.items():
        (repository / name).parent.mkdir(parents=True, exist_ok=True)
        (repository / name).write_text(text, encoding="utf-8")
    subprocess.run(["git", "-C", str(repository), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repository), "-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qm", "v"], check=True)
    zipped = {"a.py": "x = 1\n", "README.md": "One\n", "core/agent/x.py": "{{fm:x}}", "core/agent/served_sizes.json": "{}"}
    assert copy.other_commit(_zip(tmp_path / "a.zip", zipped)) == []
    assert copy.other_commit(_zip(tmp_path / "b.zip", {**zipped, "a.py": "x = 2\n", "gone.py": ""})) == [
        "a.py is not the same in the zip and here", "gone.py is in the zip and not here"]
    (repository / "a.py").write_text("x = 3\n", encoding="utf-8")
    (repository / "new.md").write_text("mine", encoding="utf-8")
    assert copy.other_commit(_zip(tmp_path / "c.zip", {})) == ["not committed here: a.py", "not committed here: new.md"]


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
    with pytest.raises(SystemExit, match="not a clone of the public repository"):
        copy._destination(ROOT)


def test_a_clone_with_something_to_lose_is_left_alone(copy, repository):
    (repository / ".gitignore").write_text("notes/\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repository), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repository), "-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qm", "i"], check=True)
    assert copy._destination(repository) is True
    (repository / "notes").mkdir()
    (repository / "notes" / "mine.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(SystemExit, match="git ignores: notes/"):
        copy._destination(repository)
    for origin in ("https://github.com/imagodata/filter_mate-internal.git", "git@github.com:someone/filter_mate.git"):
        subprocess.run(["git", "-C", str(repository), "remote", "set-url", "origin", origin], check=True)
        with pytest.raises(SystemExit, match="not a clone of the public repository"):
            copy._destination(repository)
    subprocess.run(["git", "-C", str(repository), "remote", "set-url", "origin", "git@github.com:imagodata/filter_mate.git"], check=True)
    subprocess.run(["git", "-C", str(repository), "remote", "add", "other", origin], check=True)
    with pytest.raises(SystemExit, match="not a clone of the public repository"):
        copy._destination(repository)


def test_nothing_is_written_when_the_zip_is_not_the_published_one(copy, tmp_path, capsys):
    files = {"metadata.txt": "[general]\nversion=1.0\n", "__init__.py": "def classFactory(iface):\n    return None\n",
             "filter_mate.py": "x = 1\n"}
    assert copy.main([str(_zip(tmp_path / "a.zip", files)), str(tmp_path / "out")]) == 1
    assert "not the plugin of FilterMate Cloud" in capsys.readouterr().err and not (tmp_path / "out").exists()
