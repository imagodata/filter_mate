# -*- coding: utf-8 -*-
"""A label and what it says are joined by one sentence of the catalogue: « Places : Défiltrer » in French, where
the code wrote « Places: Défiltrer » (audit of 23/12/2026, A9)."""
import ast
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from infrastructure import wording

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]


def test_in_english_the_colon_follows_the_label(monkeypatch):
    monkeypatch.setattr(wording, "_tr", lambda text: text)
    assert wording.labelled("Places", "Unfilter") == "Places: Unfilter"
    assert wording.labelled("On the map", 24) == "On the map: 24"


def test_in_french_the_colon_takes_its_space(monkeypatch):
    monkeypatch.setattr(wording, "_tr", lambda text: "{label}\u00a0: {text}")
    assert wording.labelled("Places", "Défiltrer") == "Places\u00a0: Défiltrer"


def test_a_translation_that_lost_a_name_is_said_in_english(monkeypatch):
    monkeypatch.setattr(wording, "_tr", lambda text: "{label} : {texte}")
    assert wording.labelled("Places", "Unfilter") == "Places: Unfilter"
    monkeypatch.setattr(wording, "_tr", lambda text: "{label}: {text} {")
    assert wording.labelled("Places", "Unfilter") == "Places: Unfilter"


def test_without_a_catalogue_it_is_said_in_english(monkeypatch):
    """The translator of a unit test is a stand-in: what it answers is no sentence."""
    monkeypatch.setattr(wording, "_tr", lambda text: MagicMock())
    assert wording.labelled("Places", "Unfilter") == "Places: Unfilter"


def test_braces_in_what_is_said_are_kept(monkeypatch):
    monkeypatch.setattr(wording, "_tr", lambda text: text)
    assert wording.labelled("{layer}", "{count} of {total}") == "{layer}: {count} of {total}"


def test_the_keys_follow_the_first_line_of_a_tooltip(monkeypatch):
    """« Undo (Ctrl+Z) », « Every panel (…) » then its other lines: the keys are read with what they do (A12)."""
    monkeypatch.setattr(wording, "keys_said", lambda keys: keys)
    assert wording.with_keys("Undo", wording.UNDO_KEYS) == "Undo (Ctrl+Z)"
    assert wording.with_keys("Edit panel layout", wording.EDIT_KEYS) == "Edit panel layout (Ctrl+Shift+E)"
    assert wording.with_keys("Undo: Clip\nHistory: DEM", "Ctrl+Z") == "Undo: Clip (Ctrl+Z)\nHistory: DEM"


def test_keys_are_said_as_they_are_bound_when_qt_has_no_word_for_them(monkeypatch):
    """A stand-in of Qt (a unit test) answers no text: the keys as the shortcut was given them."""
    assert wording.keys_said("F5") == "F5"
    import qgis.PyQt.QtGui as gui
    monkeypatch.setattr(gui, "QKeySequence", MagicMock(), raising=False)
    assert wording.keys_said(wording.REDO_KEYS) == "Ctrl+Y"


def test_the_keys_said_are_the_keys_bound():
    """The tooltips name the keys ``keyboard_shortcuts_for`` binds: one changed without the other is a lie."""
    bound = (ROOT / "filter_mate_dockwidget.py").read_text(encoding="utf-8")
    for keys in (wording.REDO_KEYS, wording.EDIT_KEYS, wording.NEXT_TAB_KEYS, wording.PREVIOUS_TAB_KEYS,
                 wording.RELOAD_KEYS):
        assert f'"{keys}"' in bound, keys
    assert wording.UNDO_KEYS == "Ctrl+Z" and "QKeySequence.StandardKey.Undo" in bound


# What the interface still joins by itself with « : », and why: none of it is a sentence shown in the language of
# the user (reasons kept for the log, texts sent to the model, a path and its table).
_LEFT = {
    "ui/controllers/agent_chat_controller.py": 3,
    "ui/controllers/backend_controller.py": 1,
    "ui/controllers/favorites_controller.py": 1,
    "ui/controllers/filtering_controller.py": 9,
}


def _joined(path: Path) -> int:
    """The f-strings of ``path`` that join a value to another with « : », outside what is logged or raised."""
    module = ast.parse(path.read_text(encoding="utf-8"))
    parents = {child: parent for parent in ast.walk(module) for child in ast.iter_child_nodes(parent)}
    found = 0
    for node in ast.walk(module):
        if not isinstance(node, ast.JoinedStr):
            continue
        parts = node.values
        if not any(isinstance(part, ast.FormattedValue) and isinstance(parts[at + 1], ast.Constant)
                   and isinstance(parts[at + 1].value, str) and parts[at + 1].value.startswith(": ")
                   and (parts[at + 1].value != ": " or at + 2 < len(parts))
                   for at, part in enumerate(parts[:-1])):
            continue
        above, logged = node, False
        while above in parents and not logged:
            above = parents[above]
            if isinstance(above, (ast.Raise, ast.Assert)):
                logged = True
            elif isinstance(above, ast.Call) and isinstance(above.func, ast.Attribute):
                logged = above.func.attr in ("debug", "info", "warning", "error", "exception", "critical",
                                             "logMessage", "tr")
            elif isinstance(above, ast.Call) and isinstance(above.func, ast.Name):
                logged = above.func.id in ("print", "ValueError", "RuntimeError", "TypeError", "KeyError",
                                           "ToolFailure")
        found += not logged
    return found


def test_the_interface_joins_no_label_with_a_glued_colon():
    """A new « f"{title}: {text}" » shown to the user is « Titre: texte » in French: ``wording.labelled`` joins
    them. What is left is counted, file by file."""
    found = {}
    for path in sorted((ROOT / "ui").rglob("*.py")):
        count = _joined(path)
        if count:
            found[path.relative_to(ROOT).as_posix()] = count
    assert found == _LEFT
    glued = [f"{path.relative_to(ROOT).as_posix()}:{number}" for path in sorted((ROOT / "ui").rglob("*.py"))
             for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"""\+ f?["']: ["'{]""", line)]
    assert not glued, glued  # « tr("…") + ": " + name », the same colon by another road
