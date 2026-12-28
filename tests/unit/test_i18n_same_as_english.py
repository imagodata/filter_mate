# -*- coding: utf-8 -*-
"""scripts/i18n_check_same.py: a message French translates is not left in English by most other catalogues.

The texts of the Cloud account, of the widgets and of dictation (235 of them) went out with their French alone and were
English in 32 languages, marked finished: no count of unfinished messages showed them (analysis of 27/12/2026).
"""
import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "i18n_check_same.py"


def _script():
    spec = importlib.util.spec_from_file_location("fm_test_i18n_check_same", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _catalogue(folder, language, translation, source="Manage billing"):
    (folder / f"FilterMate_{language}.ts").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE TS>\n<TS version="2.0">\n<context>\n    <name>AgentPanel</name>\n'
        f'    <message>\n        <source>{source}</source>\n        <translation>{translation}</translation>\n    </message>\n'
        '</context>\n</TS>\n', encoding="utf-8")


def test_a_message_only_french_translates_is_listed(tmp_path):
    check = _script()
    _catalogue(tmp_path, "fr", "Gérer la facturation")
    for language in ("de", "es", "it"):
        _catalogue(tmp_path, language, "Manage billing")
    assert check.left_in_english(check.catalogues(str(tmp_path)), most=3) == [(3, "AgentPanel", "Manage billing")]


def test_a_word_one_language_shares_with_english_is_not(tmp_path):
    check = _script()
    _catalogue(tmp_path, "fr", "Gérer la facturation")
    _catalogue(tmp_path, "de", "Manage billing")
    _catalogue(tmp_path, "es", "Gestionar la facturación")
    _catalogue(tmp_path, "it", "Gestisci la fatturazione")
    assert check.left_in_english(check.catalogues(str(tmp_path)), most=3) == []


def test_tokens_and_acronyms_are_the_same_everywhere_by_right(tmp_path):
    check = _script()
    for source in ("RGB", "URL: {0}", "{label}: {text}", "EXPLORING: {}"):
        assert not check.says_something(source), source
    assert check.says_something("Failed to export layer '{0}': {1}")
    _catalogue(tmp_path, "fr", "URL : {0}", source="URL: {0}")
    for language in ("de", "es", "it"):
        _catalogue(tmp_path, language, "URL: {0}", source="URL: {0}")
    assert check.left_in_english(check.catalogues(str(tmp_path)), most=3) == []


def test_a_text_french_keeps_as_it_is_is_not_listed(tmp_path):
    check = _script()
    for language in ("fr", "de", "es", "it"):
        _catalogue(tmp_path, language, "FilterMate Cloud", source="FilterMate Cloud")
    assert check.left_in_english(check.catalogues(str(tmp_path)), most=3) == []


def test_the_real_catalogues_leave_no_message_in_english():
    check = _script()
    left = check.left_in_english(check.catalogues())
    assert left == [], "shown in English in most languages: " + "; ".join(f"{context}: {source!r}" for _, context, source in left)
