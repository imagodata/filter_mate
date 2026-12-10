# -*- coding: utf-8 -*-
"""
scripts/publish_qgis.py validates the release archive (the 'Verify the ZIP' step of release.yml).

Checks: forbidden file types, size ceilings, mandatory metadata.txt keys (and the icon file),
Python 3.8 grammar and unscoped Qt enums in the Python files of the archive.
"""
import configparser
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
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
    }
    files.update(extra or {})
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return path


pytestmark = pytest.mark.unit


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
