# -*- coding: utf-8 -*-
"""The list of the library once the skills of the user are read again (ui/controllers/agent_library.py): « Edit… » then
Cancel cleared what the user had searched (27/12/2026)."""
import importlib.util
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_library_search_test"


@pytest.fixture
def library(monkeypatch):
    def module(name, **names):
        made = types.ModuleType(name)
        made.__path__ = []
        made.__getattr__ = lambda attribute: MagicMock(name=attribute)
        made.__dict__.update(names)
        monkeypatch.setitem(sys.modules, name, made)
        return made

    class Widget:
        pass

    widgets = module("qgis.PyQt.QtWidgets", QDialog=Widget)
    module("qgis", PyQt=module("qgis.PyQt", QtWidgets=widgets))
    module("qgis.PyQt.QtCore")
    module("qgis.PyQt.QtGui")
    module("qgis.core")
    for name in ("", ".adapters", ".adapters.agent", ".adapters.agent.account_gate", ".adapters.agent.recipes_store",
                 ".adapters.public_api", ".adapters.public_api.processing_catalogue",
                 ".adapters.public_api.processing_models", ".adapters.public_api.processing_proposals", ".core",
                 ".core.agent", ".core.agent.open_data", ".core.agent.sources", ".ui", ".ui.controllers",
                 ".ui.controllers.agent_your_skills", ".ui.controllers.agent_processing"):
        module(_PKG + name)
    spec = importlib.util.spec_from_file_location(f"{_PKG}.ui.controllers.agent_library",
                                                  _ROOT / "ui" / "controllers" / "agent_library.py")
    loaded = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, loaded)
    spec.loader.exec_module(loaded)
    return loaded


class Shown:
    """The dialog: what ``_refresh`` lists, by the words searched and the kind picked."""

    def __init__(self, library, titles):
        self.titles, self.words, self.picked, self.listed, self.row = titles, "", "", list(titles), 0
        self.query = types.SimpleNamespace(clear=lambda: setattr(self, "words", ""))
        self.kind = types.SimpleNamespace(setCurrentIndex=lambda _index: setattr(self, "picked", "skill"),
                                          findData=lambda _key: 2)
        self.rows = types.SimpleNamespace(
            count=lambda: len(self.listed), setCurrentRow=lambda row: setattr(self, "row", row),
            item=lambda row: types.SimpleNamespace(data=lambda _role: ({"name": self.listed[row]}, "")))
        if hasattr(library.LibraryDialog, "_stand_on"):  # without it the words below are what goes red
            self._stand_on = types.MethodType(library.LibraryDialog._stand_on, self)

    def _refresh(self):
        self.listed, self.row = [name for name in self.titles if self.words in name], 0

    def _skill_of(self, row):
        return types.SimpleNamespace(name=row["name"], trust="user")


def _skill(name):
    return types.SimpleNamespace(name=name, trust="user")


def test_the_search_stays_while_it_shows_the_skill(library):
    shown = Shown(library, ["roads", "water-pipes", "water-valves"])
    shown.words = "water"
    library.LibraryDialog._skills_changed(shown, _skill("water-valves"))
    assert (shown.words, shown.picked, shown.listed[shown.row]) == ("water", "", "water-valves")
    library.LibraryDialog._skills_changed(shown, None)  # one removed
    assert shown.words == "water"


def test_a_skill_the_search_would_hide_is_shown_all_the_same(library):
    shown = Shown(library, ["roads", "water-pipes"])
    shown.words = "water"
    library.LibraryDialog._skills_changed(shown, _skill("roads"))
    assert (shown.words, shown.picked, shown.listed[shown.row]) == ("", "skill", "roads")
