# -*- coding: utf-8 -*-
"""scripts/i18n_add_message.py puts the French guillemets right when it adds a translation (2026-12-28).

Three lots in a row brought French sentences with a plain space inside « », and the control of the catalogue
(test_i18n_fr_guillemets.py) was red on main after each: the tool that adds them now writes the non-breaking space.
"""
import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "i18n_add_message.py"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("fm_test_i18n_add_message", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("written, kept", [
    ("« Annuler » ne le rétablit pas.", "«\u00a0Annuler\u00a0» ne le rétablit pas."),
    ("«Annuler» ne le rétablit pas.", "«\u00a0Annuler\u00a0» ne le rétablit pas."),
    ("«\u202fAnnuler\u202f» ne le rétablit pas.", "«\u00a0Annuler\u00a0» ne le rétablit pas."),
    ("«\u00a0Annuler\u00a0» ne le rétablit pas.", "«\u00a0Annuler\u00a0» ne le rétablit pas."),
    ("Dans « {} » puis « {} ».", "Dans «\u00a0{}\u00a0» puis «\u00a0{}\u00a0»."),
    ("Rien à changer : pas de guillemets.", "Rien à changer : pas de guillemets."),
])
def test_french_guillemets_get_their_non_breaking_space(tool, written, kept):
    assert tool.french(written) == kept


def test_only_the_french_translation_is_touched(tool, tmp_path, monkeypatch):
    for language, text in (("fr", "ancien"), ("de", "alt")):
        (tmp_path / f"FilterMate_{language}.ts").write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE TS>\n<TS version="2.1">\n<context>\n    <name>Ctx</name>\n'
            '    <message>\n        <location filename="../a.py" line="1"/>\n        <source>First</source>\n'
            f'        <translation>{text}</translation>\n    </message>\n</context>\n</TS>\n', encoding="utf-8")
    messages = tmp_path / "messages.json"
    messages.write_text('[{"context": "Ctx", "after": "First", "source": "Say « it »", "file": "../a.py", "line": 2, '
                        '"translations": {"fr": "Dites « cela »", "de": "Sag « es »"}}]', encoding="utf-8")
    monkeypatch.setattr(tool, "ROOT", str(tmp_path.parent))
    monkeypatch.setattr(tool.glob, "glob", lambda pattern: sorted(str(path) for path in tmp_path.glob("FilterMate_*.ts")))
    assert tool.main(["i18n_add_message.py", str(messages)]) == 0
    assert "<translation>Dites «\u00a0cela\u00a0»</translation>" in (tmp_path / "FilterMate_fr.ts").read_text(encoding="utf-8")
    assert "<translation>Sag « es »</translation>" in (tmp_path / "FilterMate_de.ts").read_text(encoding="utf-8")
