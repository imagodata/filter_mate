# -*- coding: utf-8 -*-
"""The combos of FILTERING are filled from the catalog of the filter options, with or without the controller.

The module is loaded for real under a synthetic package (``ui/managers/__init__.py`` pulls the whole dock); the
dock is a stand-in with the widgets the manager fills.
"""
import importlib
import pathlib
import sys
import types
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_combobox_population_test"
LABELS = ["Intersect", "Contain", "Disjoint", "Equal", "Touch", "Overlap", "Are within", "Cross", "BBOX"]


def _load():
    for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.managers", _ROOT / "ui" / "managers"),
                       (".ui.widgets", _ROOT / "ui" / "widgets"),
                       (".infrastructure", _ROOT / "infrastructure"), (".core", _ROOT / "core"),
                       (".core.domain", _ROOT / "core" / "domain")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return importlib.import_module(f"{_PKG}.ui.managers.combobox_population_manager")


manager_module = _load()


class _Combo:
    def __init__(self):
        self.items = []
        self.keys = []

    def clear(self):
        self.items = []
        self.keys = []

    def addItem(self, text, data=None):
        self.items.append(text)
        self.keys.append(data)

    def addItems(self, texts):
        self.items.extend(texts)

    def count(self):
        return len(self.items)

    def itemText(self, index):
        return self.items[index]

    def currentText(self):
        return self.items[0] if self.items else ""

    def setCurrentIndex(self, index):
        pass


@pytest.fixture(autouse=True)
def labels_as_written(monkeypatch):
    """The context of the labels has no translation: they are matched as English text."""
    monkeypatch.setattr(manager_module, "QCoreApplication",
                        SimpleNamespace(translate=lambda context, text: text))
    monkeypatch.setattr(sys.modules[f"{_PKG}.ui.widgets.end_caps"], "QCoreApplication",
                        SimpleNamespace(translate=lambda context, text: text))


def _dock(integration=None, widgets=None):
    predicates, buffer_types = _Combo(), _Combo()
    if widgets is None:
        widgets = {"FILTERING": {"GEOMETRIC_PREDICATES": {"WIDGET": predicates},
                                 "BUFFER_TYPE": {"WIDGET": buffer_types}}}
    return SimpleNamespace(_controller_integration=integration, widgets=widgets, predicates=None,
                           comboBox_filtering_geometric_predicates=predicates, buffer_types=buffer_types)


def test_without_a_controller_the_combos_are_filled_from_the_catalog():
    dock = _dock()
    manager = manager_module.ComboboxPopulationManager(dock)
    manager.filtering_populate_predicates_checkable_combobox()
    manager.filtering_populate_buffer_type_combobox()
    assert dock.comboBox_filtering_geometric_predicates.items == LABELS and dock.predicates == LABELS
    assert dock.buffer_types.items == ["Round", "Flat", "Square"]
    assert dock.buffer_types.keys == ["Round", "Flat", "Square"]


def test_the_ends_of_the_buffer_show_a_word_and_keep_their_key(monkeypatch):
    """« Bouts du tampon : Round » was read in a French dock (audit of 23/12/2026, A9)."""
    french = {"Round": "Rond", "Flat": "Plat", "Square": "Carré"}
    monkeypatch.setattr(manager_module, "end_cap_word", lambda key: french.get(key, key))
    dock = _dock()
    manager_module.ComboboxPopulationManager(dock).filtering_populate_buffer_type_combobox()
    assert dock.buffer_types.items == ["Rond", "Plat", "Carré"]
    assert dock.buffer_types.keys == ["Round", "Flat", "Square"]


def test_the_list_of_the_controller_is_shown_as_it_is():
    integration = SimpleNamespace(delegate_filtering_get_available_predicates=lambda: list(LABELS))
    dock = _dock(integration)
    manager_module.ComboboxPopulationManager(dock).filtering_populate_predicates_checkable_combobox()
    assert dock.comboBox_filtering_geometric_predicates.items == LABELS


def test_a_broken_table_of_widgets_still_fills_the_combo_from_the_catalog():
    dock = _dock(widgets={"FILTERING": {"GEOMETRIC_PREDICATES": {}}})  # no "WIDGET": the first attempt raises
    manager_module.ComboboxPopulationManager(dock).filtering_populate_predicates_checkable_combobox()
    assert dock.comboBox_filtering_geometric_predicates.items == LABELS
