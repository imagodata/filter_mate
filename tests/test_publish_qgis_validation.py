# -*- coding: utf-8 -*-
"""
scripts/publish_qgis.py validates the release archive (the 'Verify the ZIP' step of release.yml).

Checks: the plugin of FilterMate Cloud and no other, forbidden file types, size ceilings, mandatory metadata.txt keys (and the icon file),
Python 3.8 grammar and unscoped Qt enums in the Python files of the archive.
"""
import configparser
import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import public_copy  # noqa: E402
import publish_qgis  # noqa: E402

METADATA = """[general]
name=FilterMate
qgisMinimumVersion=3.22
description=d
about=a
version=5.0.2
author=x
email=x@example.org
repository=https://example.org/r
tracker=https://example.org/t
icon=icon.png
"""


def _build(tmp_path, extra=None, metadata=METADATA, init="def classFactory(iface):\n    return None\n"):
    path = tmp_path / "plugin.zip"
    files = {
        "filter_mate/metadata.txt": metadata,
        "filter_mate/__init__.py": init,
        "filter_mate/filter_mate.py": "x = 1\n",
        "filter_mate/icon.png": b"png",
        "filter_mate/core/agent/served_sizes.json": "{}",  # the plugin of FilterMate Cloud
    }
    files.update(extra or {})
    files = {name: content for name, content in files.items() if content is not None}
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return path


pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _paths_as_they_were(monkeypatch):
    """The scripts put themselves, and the package of the agent, first in sys.path: not for the tests that follow."""
    monkeypatch.setattr(sys, "path", list(sys.path))


def test_a_clean_archive_is_accepted(tmp_path):
    assert publish_qgis.validate(_build(tmp_path)) == "5.0.2"


@pytest.mark.parametrize("name", ["filter_mate/a.pyc", "filter_mate/x.log", "filter_mate/lib.so",
                                  "filter_mate/lib.dll", "filter_mate/tool.exe"])
def test_forbidden_file_types_are_refused(tmp_path, name):
    with pytest.raises(ValueError, match="forbidden file type"):
        publish_qgis.validate(_build(tmp_path, {name: b"x"}))


def test_a_missing_metadata_key_is_refused(tmp_path):
    with pytest.raises(ValueError, match='missing or empty "tracker"'):
        publish_qgis.validate(_build(tmp_path, metadata=METADATA.replace("tracker=https://example.org/t\n", "")))


def test_the_icon_must_be_shipped(tmp_path):
    path = _build(tmp_path, metadata=METADATA.replace("icon=icon.png", "icon=other.png"))
    with pytest.raises(ValueError, match='icon "other.png" is not in the archive'):
        publish_qgis.validate(path)


def test_size_ceilings(tmp_path, monkeypatch):
    path = _build(tmp_path, {"filter_mate/data.bin": b"0" * 4096})
    monkeypatch.setattr(publish_qgis, "MAX_ENTRY_BYTES", 1024)
    with pytest.raises(ValueError, match="file larger than"):
        publish_qgis.validate(path)
    monkeypatch.setattr(publish_qgis, "MAX_ENTRY_BYTES", 10 ** 9)
    monkeypatch.setattr(publish_qgis, "MAX_ARCHIVE_BYTES", 100)
    with pytest.raises(ValueError, match="Archive larger than"):
        publish_qgis.validate(path)


def test_unscoped_qt_enums_in_the_archive_are_refused(tmp_path):
    source = "from qgis.PyQt.QtWidgets import QSizePolicy as SP\nx = SP.Fixed\n"
    with pytest.raises(ValueError, match="filter_mate/ui.py:2 unscoped Qt enum QSizePolicy.Fixed"):
        publish_qgis.validate(_build(tmp_path, {"filter_mate/ui.py": source}))


def test_python_310_syntax_is_refused(tmp_path):
    source = "match x:\n    case 1:\n        pass\n"
    with pytest.raises(ValueError, match="filter_mate/m.py"):
        publish_qgis.validate(_build(tmp_path, {"filter_mate/m.py": source}))


def test_bandit_findings_are_problems_but_not_the_subprocess_import():
    report = {"results": [
        {"test_id": "B404", "filename": "filter_mate/a.py", "line_number": 1, "issue_text": "import subprocess"},
        {"test_id": "B314", "filename": "filter_mate/b.py", "line_number": 8, "issue_text": "xml parse"}]}
    assert publish_qgis.bandit_problems(report) == ["Bandit B314 filter_mate/b.py:8 xml parse"]
    assert publish_qgis.bandit_problems({}) == []


def test_detect_secrets_findings_are_problems():
    report = {"results": {"filter_mate/c.py": [{"type": "Secret Keyword", "line_number": 3}]}}
    assert publish_qgis.secrets_problems(report) == ["detect-secrets Secret Keyword filter_mate/c.py:3"]
    assert publish_qgis.secrets_problems({"results": {}}) == []


def test_security_findings_reject_the_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(publish_qgis, "check_security", lambda archive: ["Bandit B603 filter_mate/x.py:1 call"])
    with pytest.raises(ValueError, match="Bandit B603"):
        publish_qgis.validate(_build(tmp_path), security=True)
    assert publish_qgis.validate(_build(tmp_path), security=False) == "5.0.2"


def test_flake8_findings_are_problems():
    output = "filter_mate/a.py:3:5: E731 do not assign a lambda expression, use a def\n\n"
    assert publish_qgis.flake8_problems(output) == ["flake8 filter_mate/a.py:3:5: E731 do not assign a lambda expression, use a def"]
    assert publish_qgis.flake8_problems("") == []


def test_the_zip_of_the_whole_repository_is_never_published(tmp_path):
    """Its agent has its texts in words: published once, they cannot be taken back."""
    path = _build(tmp_path, {"filter_mate/core/agent/served_sizes.json": None})
    with pytest.raises(ValueError, match="not the plugin of FilterMate Cloud"):
        publish_qgis.validate(path)


@pytest.mark.parametrize("name", [
    "filtermate_api/README.md", "skills/charts/evals.json"])
def test_what_stays_in_the_repository_is_refused(tmp_path, name):
    with pytest.raises(ValueError, match="out of the plugin of FilterMate Cloud: filter_mate/" + name):
        publish_qgis.validate(_build(tmp_path, {"filter_mate/" + name: "{}"}))


def test_a_name_that_only_looks_like_it_is_accepted(tmp_path):
    extra = {"filter_mate/filtermate_api/README_name.py": "x = 1\n", "filter_mate/skills/charts/SKILL.md": "x"}
    assert publish_qgis.validate(_build(tmp_path, extra)) == "5.0.2"


def test_the_release_builds_the_plugin_of_filtermate_cloud_and_no_other():
    root = SCRIPTS.parent
    workflow = (root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    builds = [line.strip() for line in workflow.splitlines() if "prepare_plugin_zip.sh" in line]
    assert builds == ["bash scripts/prepare_plugin_zip.sh --cloud --served service/filtermate_cloud/agent_texts.json"]
    assert "ZIP_NAME=filter_mate_v${VERSION}-cloud.zip" in workflow
    # Everything that can refuse comes before anything public, and the GitHub release after the upload QGIS accepted.
    order = [workflow.index(step) for step in (
        "CHANGELOG.md n'a pas de section", "OSGEO_USERNAME ou OSGEO_PASSWORD absent", "check_service_texts.py", builds[0],
        "--validate-only", "publish_qgis.py \"$ZIP_PATH\"\n\n", "action-gh-release")]
    assert order == sorted(order)
    # A dry run publishes nothing, and no step that fails is passed over.
    assert workflow.count("if: ${{ !inputs.dry_run }}") == 2
    assert "continue-on-error" not in workflow and "|| true" not in workflow


@pytest.fixture(scope="module")
def cloud_copy(tmp_path_factory):
    """The plugin of FilterMate Cloud, as far as its agent goes, made by the build itself."""
    root, copy = SCRIPTS.parent, tmp_path_factory.mktemp("cloud") / "filter_mate"
    for folder in ("core", "filtermate_core", "skills"):  # what core/agent imports
        shutil.copytree(root / folder, copy / folder, ignore=shutil.ignore_patterns("__pycache__", "export"))
    shutil.copy(root / "metadata.txt", copy)
    command = [sys.executable, "-B", str(SCRIPTS / "served_stubs.py"), str(copy)]
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    return copy


def _zip_of(copy, path, changed=None):
    with zipfile.ZipFile(path, "w") as archive:
        for file in sorted(copy.rglob("*")):
            name = file.relative_to(copy).as_posix()
            if file.is_file():
                archive.writestr("filter_mate/" + name, (changed or {}).get(name) or file.read_bytes())
    return path


def test_a_text_of_the_agent_in_words_in_the_zip_is_found(cloud_copy, tmp_path):
    """The names of the files are those of the plugin of FilterMate Cloud: only what they hold tells the two apart."""
    with zipfile.ZipFile(_zip_of(cloud_copy, tmp_path / "good.zip")) as archive:
        assert publish_qgis.check_agent_texts(archive) == []
    skill = "skills/cartography/SKILL.md"
    in_words = {skill: (SCRIPTS.parent / skill).read_bytes()}
    with zipfile.ZipFile(_zip_of(cloud_copy, tmp_path / "bad.zip", in_words)) as archive:
        assert publish_qgis.check_cloud_copy(archive) == []
        assert any("in words" in problem or "holds words of" in problem
                   for problem in publish_qgis.check_agent_texts(archive))


def test_no_file_of_the_plugin_says_a_word_of_the_inside():
    """Only the release read them, on the finished zip: a comment written since stopped it on the day itself."""
    root = SCRIPTS.parent
    script = (SCRIPTS / "prepare_plugin_zip.sh").read_text(encoding="utf-8")
    left_out = ("tests/", "scripts/", "website/", "docs/", "knowledge/", "standalone/", ".github/", "examples/")
    assert all(f"='{folder[:-1]}'" in script or f"='/{folder[:-1]}'" in script for folder in left_out)
    if shutil.which("git") is None or not (root / ".git").exists():
        pytest.skip("not a git checkout")
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True).stdout.decode("utf-8")
    names = {name for name in listed.split("\0") if name and not name.startswith((*left_out, "."))}
    names -= {"CLAUDE.md", "CONTRIBUTING.md"}
    assert len(names) > 1000, "the files of the plugin were not found"
    names.update(public_copy.extras())  # published beside the plugin, in the public repository
    cut = publish_qgis._load_served_stubs().public_text  # the private parts of a page, taken out by the build
    found = []
    for name in sorted(names):
        if (root / name).is_file() and not name.endswith(publish_qgis.PICTURES):
            content = (root / name).read_bytes()
            content = cut(content.decode("utf-8")).encode("utf-8") if name.endswith(".md") else content
            found += publish_qgis.private_words(name, content)
    assert found == []


def test_the_texts_are_looked_for_in_a_zip_that_has_its_shape(tmp_path, monkeypatch):
    monkeypatch.setattr(publish_qgis, "check_agent_texts", lambda archive: ["skills or texts left in words"])
    with pytest.raises(ValueError, match="left in words"):
        publish_qgis.validate(_build(tmp_path), agent=True)
    monkeypatch.setattr(publish_qgis, "check_agent_texts", lambda archive: pytest.fail("ran the agent of a wrong archive"))
    with pytest.raises(ValueError, match="not the plugin of FilterMate Cloud"):
        publish_qgis.validate(_build(tmp_path, {"filter_mate/core/agent/served_sizes.json": None}), agent=True)


def test_an_upload_always_looks_for_the_texts(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(publish_qgis, "validate", lambda path, **options: asked.append(options) or "5.0.2")
    monkeypatch.setattr(sys, "argv", ["publish_qgis.py", str(_build(tmp_path)), "--validate-only", "--skip-security-scan"])
    publish_qgis.main()
    assert asked == [{"security": False, "agent": True}]


def test_the_version_has_notes_a_github_release_takes():
    root = SCRIPTS.parent
    parser = configparser.ConfigParser()
    parser.read(root / "metadata.txt", encoding="utf-8")
    version = parser["general"]["version"]
    notes = (root / "docs" / "releases" / f"{version}.md").read_text(encoding="utf-8")
    assert version in notes and len(notes) < 125_000
    assert parser["general"]["changelog"].startswith(version + ":")


@pytest.mark.parametrize("served, running, ready", [("a1", "a1", True), ("a1", "b2", False), ("a1", "", False), ("", "", False)])
def test_the_service_holds_the_texts_of_the_plugin(tmp_path, monkeypatch, capsys, served, running, ready):
    import check_service_texts

    texts = tmp_path / "agent_texts.json"
    texts.write_text(json.dumps({"version": served, "texts": {}}), encoding="utf-8")
    monkeypatch.setattr(check_service_texts, "in_service", lambda url: running)
    assert check_service_texts.main(["--served", str(texts)]) == (0 if ready else 1)
    assert ("NOT READY" in capsys.readouterr().out) is not ready


def test_the_service_is_asked_over_https_for_the_version_of_its_texts(monkeypatch):
    import check_service_texts

    asked = []

    def answer(url, timeout):
        asked.append(url)
        return io.BytesIO(json.dumps({"agent_texts": "a1", "version": "other"}).encode())
    monkeypatch.setattr(check_service_texts.urllib.request, "urlopen", answer)
    assert check_service_texts.in_service("https://service.example") == "a1"
    assert asked == ["https://service.example/.well-known/filtermate-agent"]
    with pytest.raises(ValueError, match="https"):
        check_service_texts.in_service("http://service.example")
    assert len(asked) == 1


def test_a_service_that_does_not_answer_is_not_a_yes(tmp_path, monkeypatch):
    import check_service_texts

    def away(url):
        raise OSError("no network")
    texts = tmp_path / "agent_texts.json"
    texts.write_text(json.dumps({"version": "a1"}), encoding="utf-8")
    monkeypatch.setattr(check_service_texts, "in_service", away)
    assert check_service_texts.main(["--served", str(texts)]) == 1
    assert check_service_texts.service_url().startswith("https://")


def test_the_metadata_of_the_plugin_can_be_read():
    """A % in metadata.txt (`150 %` in the changelog) fails the validation: ConfigParser interpolates it."""
    parser = configparser.ConfigParser()
    parser.read(Path(__file__).resolve().parents[1] / "metadata.txt", encoding="utf-8")
    assert parser["general"]["version"] and parser["general"]["changelog"]


@pytest.fixture
def scanners(monkeypatch):
    """Scanner processes, including their exit codes, as the archive validation observes them."""
    replies = {
        "bandit": subprocess.CompletedProcess([], 0, json.dumps({"results": [], "errors": []}), ""),
        "detect_secrets": subprocess.CompletedProcess([], 0, json.dumps({"results": {}}), ""),
        "flake8": subprocess.CompletedProcess([], 0, "", ""),
    }
    monkeypatch.setattr(publish_qgis, "_scanner_command", lambda module, args, tools: ([module], None))

    def run(command, **kwargs):
        reply = replies[command[0]]
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(publish_qgis.subprocess, "run", run)
    return replies


def test_security_scanners_must_return_complete_clean_reports(tmp_path, scanners):
    assert publish_qgis.validate(_build(tmp_path), security=True) == "5.0.2"


@pytest.mark.parametrize("scanner, code, output", [
    ("bandit", 2, '{"results": []}'),
    ("bandit", -9, '{"results": []}'),
    ("bandit", 0, ""),
    ("bandit", 0, "not JSON"),
    ("bandit", 0, "{}"),
    ("bandit", 0, '{"results": {}}'),
    ("bandit", 0, '{"results": [], "errors": [{"filename": "a.py", "reason": "parse failed"}]}'),
    ("bandit", 1, '{"results": []}'),
    ("detect_secrets", 1, '{"results": {}}'),
    ("detect_secrets", 0, ""),
    ("detect_secrets", 0, "not JSON"),
    ("detect_secrets", 0, "{}"),
    ("detect_secrets", 0, "[]"),
    ("detect_secrets", 0, '{"results": []}'),
    ("flake8", 2, ""),
    ("flake8", 1, ""),
])
def test_a_failed_or_incomplete_scanner_rejects_the_archive(tmp_path, scanners, scanner, code, output):
    scanners[scanner] = subprocess.CompletedProcess([], code, output, "scanner diagnostic")
    with pytest.raises(ValueError, match={"bandit": "Bandit", "detect_secrets": "detect-secrets", "flake8": "flake8"}[scanner]):
        publish_qgis.validate(_build(tmp_path), security=True)


@pytest.mark.parametrize("scanner", ["bandit", "detect_secrets", "flake8"])
@pytest.mark.parametrize("error", [FileNotFoundError("scanner unavailable"), subprocess.TimeoutExpired("scanner", 600)])
def test_a_scanner_that_cannot_finish_rejects_the_archive(tmp_path, scanners, scanner, error):
    scanners[scanner] = error
    with pytest.raises(ValueError, match="could not complete"):
        publish_qgis.validate(_build(tmp_path), security=True)


@pytest.mark.parametrize("scanner, output, reason", [
    ("bandit", '{"results": [{"test_id": "B314", "filename": "a.py", "line_number": 1, "issue_text": "XML"}]}', "B314"),
    ("flake8", "filter_mate/a.py:1:1: F821 undefined name 'x'", "F821"),
])
def test_a_scanners_findings_exit_status_keeps_the_findings(tmp_path, scanners, scanner, output, reason):
    scanners[scanner] = subprocess.CompletedProcess([], 1, output, "")
    with pytest.raises(ValueError, match=reason):
        publish_qgis.validate(_build(tmp_path), security=True)


def test_bandits_accepted_subprocess_import_does_not_block_the_archive(tmp_path, scanners):
    report = {"results": [{"test_id": "B404", "filename": "a.py", "line_number": 1, "issue_text": "import subprocess"}]}
    scanners["bandit"] = subprocess.CompletedProcess([], 1, json.dumps(report), "")
    assert publish_qgis.validate(_build(tmp_path), security=True) == "5.0.2"


def test_detect_secrets_findings_in_a_successful_scan_still_reject_the_archive(tmp_path, scanners):
    report = {"results": {"a.py": [{"type": "Secret Keyword", "line_number": 3}]}}
    scanners["detect_secrets"] = subprocess.CompletedProcess([], 0, json.dumps(report), "")
    with pytest.raises(ValueError, match="Secret Keyword"):
        publish_qgis.validate(_build(tmp_path), security=True)


def test_the_listing_leads_to_pages_of_the_site_and_repeats_no_tag():
    """QGIS searches its plugin list for the text typed, as it is, in the name, the description and the tags. An upload
    replaces those of plugins.qgis.org with these."""
    root = Path(__file__).resolve().parents[1]
    parser = configparser.ConfigParser()  # with interpolation, as QGIS reads it
    parser.read_string((root / "metadata.txt").read_text(encoding="utf-8"))
    general = parser["general"]
    pages = re.findall(r"https://www\.filtermate\.cloud/([\w.-]*\w|)", general["about"] + " " + general["homepage"])
    assert len(pages) > 3 and [page for page in pages if page and not (root / "website" / page).is_file()] == []
    assert "github.io" not in general["about"] + general["homepage"]
    assert not re.search(r"</?\w+>", general["description"] + general["about"])
    tags = general["tags"].split(",")
    assert tags == [tag.strip().lower() for tag in tags] and len(set(tags)) == len(tags)
