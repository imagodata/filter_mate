# -*- coding: utf-8 -*-
"""Why an extension left on is off, written on its row of the CONFIGURATION tree
(ui/managers/config_model_manager.note_extensions), in a real tree of Qt. The start of QGIS says nothing of it any more
(2026-12-23). In QGIS, with the tree of the panel and its file: tests/qgis_headless/check_first_launch.py."""
import importlib
import os
import sys
import types
from pathlib import Path

import pytest

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore = importlib.import_module(BINDING + ".QtCore")
QtGui = importlib.import_module(BINDING + ".QtGui")
ROOT = Path(__file__).resolve().parents[4]
PACKAGE = "filter_mate_extension_notes"
Role = QtCore.Qt.ItemDataRole

pytestmark = pytest.mark.unit

SHORT = "Off: qfieldsync is missing"
SENTENCE = "The QFieldCloud extension is off because qfieldsync is missing: install it, then restart QGIS."


class Registry:
    """extensions/registry.ExtensionRegistry: the extensions left on that wait for a dependency."""

    notes = {"qfieldcloud": (SHORT, SENTENCE)}
    fails = False

    def waiting(self):
        if Registry.fails:
            raise RuntimeError("the registry could not be read")
        return dict(Registry.notes)


@pytest.fixture(scope="module")
def module():
    names = {"qgis": types.ModuleType("qgis"), "qgis.PyQt": types.ModuleType("qgis.PyQt"),
             "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui, "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in names}
    sys.modules.update(names)
    made = []
    for suffix in ("", ".ui", ".ui.managers", ".infrastructure", ".infrastructure.utils"):  # their __init__ not run
        package = types.ModuleType(PACKAGE + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        sys.modules[package.__name__] = package
        made.append(package.__name__)
    atomic = types.ModuleType(PACKAGE + ".infrastructure.utils.atomic_io")
    atomic.atomic_json_write = lambda *args, **kwargs: None
    extensions = types.ModuleType(PACKAGE + ".extensions")
    extensions.get_extension_registry = Registry
    for stub in (atomic, extensions):
        sys.modules[stub.__name__] = stub
        made.append(stub.__name__)
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    try:
        yield importlib.import_module(PACKAGE + ".ui.managers.config_model_manager")
    finally:
        for name in [*made, PACKAGE + ".ui.managers.config_model_manager"]:
            sys.modules.pop(name, None)
        for name, before in saved.items():
            if before is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = before


@pytest.fixture(autouse=True)
def registry():
    Registry.notes, Registry.fails = {"qfieldcloud": (SHORT, SENTENCE)}, False


def _tree(section="EXTENSIONS", shown_as=None):
    """A tree as the panel builds it: a section per key of the file, shown under its ``_display_name`` when it has
    one (its key then kept in UserRole), a row per extension whose value column is empty (a dict)."""
    model = QtGui.QStandardItemModel()
    head = QtGui.QStandardItem(shown_as or section)
    if shown_as:
        head.setData(section, Role.UserRole)
    rows = {}
    for key in ("favorites_sharing", "qfieldcloud"):
        rows[key] = (QtGui.QStandardItem(key), QtGui.QStandardItem(""))
        head.appendRow(list(rows[key]))
    model.invisibleRootItem().appendRow([QtGui.QStandardItem("APP"), QtGui.QStandardItem("")])
    model.invisibleRootItem().appendRow([head, QtGui.QStandardItem("")])
    view = QtWidgets.QTreeView()
    view.setModel(model)
    return view, model, rows


def _said(rows, key):
    name, value = rows[key]
    return value.data(Role.DisplayRole), value.data(Role.ToolTipRole), name.data(Role.ToolTipRole)


@pytest.mark.parametrize("shown_as", [None, "Extensions"])
def test_the_row_of_an_extension_that_waits_says_why_it_is_off(module, shown_as):
    view, model, rows = _tree(shown_as=shown_as)
    changed = []
    model.itemChanged.connect(changed.append)
    module.note_extensions(view)
    assert _said(rows, "qfieldcloud") == (SHORT, SENTENCE, SENTENCE)  # a few words, and the sentence on the whole row
    assert _said(rows, "favorites_sharing") == ("", None, None)  # loaded, or turned off: nothing to say
    assert changed == []  # a note is no edit: the panel would have saved the file
    assert not model.signalsBlocked()


def test_the_note_is_written_again_on_a_tree_built_again(module):
    """The panel builds its model again after a reload: the hook of the view runs with every model it is given."""
    view, model, rows = _tree()
    module.note_extensions(view)
    Registry.notes = {"favorites_sharing": ("Off: resource_sharing is missing", "The whole sentence.")}
    view, model, rows = _tree()
    module.note_extensions(view)
    assert _said(rows, "favorites_sharing")[0] == "Off: resource_sharing is missing"
    assert _said(rows, "qfieldcloud") == ("", None, None)


def test_a_tree_without_the_section_or_a_registry_that_fails_leaves_the_tree_as_it_is(module):
    view, model, rows = _tree(section="OTHER")
    module.note_extensions(view)
    assert _said(rows, "qfieldcloud") == ("", None, None)

    view, model, rows = _tree()
    Registry.fails = True
    module.note_extensions(view)  # never an error of the tree
    assert _said(rows, "qfieldcloud") == ("", None, None)

    Registry.fails, Registry.notes = False, {}
    module.note_extensions(view)
    assert _said(rows, "qfieldcloud") == ("", None, None)

    module.note_extensions(QtWidgets.QTreeView())  # no model yet


def test_a_setting_changed_leaves_the_project_that_is_open(module):
    """The tree and config.json hold the project of when they were made: its export options came back with a setting
    changed, and the next save wrote them under the project that is open (2026-12-24)."""
    project = {"EXPORTING": {"HAS_STYLES_TO_EXPORT": True}}
    config = {"APP": {"theme": "dark"}, "gone": 1, "CURRENT_PROJECT": project}
    module.ConfigModelManager._refill(config, {"APP": {"theme": "light"}, "CURRENT_PROJECT": {"EXPORTING": {}}})
    assert config == {"APP": {"theme": "light"}, "CURRENT_PROJECT": project} and config["CURRENT_PROJECT"] is project
    empty = {}
    module.ConfigModelManager._refill(empty, {"CURRENT_PROJECT": {"EXPORTING": {}}})
    assert empty == {"CURRENT_PROJECT": {"EXPORTING": {}}}  # none open yet: the one of the file
