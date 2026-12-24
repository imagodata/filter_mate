# -*- coding: utf-8 -*-
"""The line of a list of one feature stays empty where QGIS writes « NULL » (null_line.py), on real Qt, offscreen.

The first selector of EXPLORING read « NULL » while no feature was chosen (audit of 23/12/2026, A9).
"""
import importlib
import os
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore, QtGui, QtTest = (importlib.import_module(BINDING + "." + name) for name in ("QtCore", "QtGui", "QtTest"))

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_null_line_qt_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the module loaded keeps the real Qt classes
    try:
        for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.widgets", _ROOT / "ui" / "widgets")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        return app, importlib.import_module(f"{_PKG}.ui.widgets.null_line")
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


APP, null_line = _load()


@pytest.fixture
def picker(monkeypatch):
    """What the guard reads of a ``QgsFeaturePickerWidget``: a widget with an editable list, « NULL » its first."""
    monkeypatch.setattr(null_line, "_null", lambda: "NULL")
    holder = QtWidgets.QWidget()
    combo = QtWidgets.QComboBox(holder)
    combo.setEditable(True)
    combo.addItems(["NULL", "Bakery", "School"])
    yield holder, combo, combo.lineEdit()
    holder.deleteLater()


def test_the_line_is_empty_on_the_empty_entry_and_invites(picker):
    holder, combo, edit = picker
    assert edit.text() == "NULL"
    guard = null_line.keep_empty(holder, "Type a name")
    assert guard is not None and edit.text() == "" and edit.placeholderText() == "Type a name"
    assert combo.currentIndex() == 0 and combo.itemText(0) == "NULL"  # the entry of the list is what QGIS made it


def test_a_feature_chosen_is_written_and_the_empty_entry_is_emptied_again(picker):
    holder, combo, edit = picker
    null_line.keep_empty(holder, "Type a name")
    combo.setCurrentIndex(1)
    APP.processEvents()
    assert edit.text() == "Bakery"
    combo.setCurrentIndex(0)  # QGIS writes its word again: after it read its list, when the choice is cleared
    APP.processEvents()
    assert edit.text() == ""
    edit.setText("NULL")
    APP.processEvents()
    assert edit.text() == ""


def test_what_the_user_types_is_never_touched(picker):
    """A layer may hold a feature named « NULL »: typed, the word stays."""
    holder, combo, edit = picker
    guard = null_line.keep_empty(holder)
    edit.hasFocus = lambda: True
    QtTest.QTest.keyClicks(edit, "NULL")
    APP.processEvents()
    assert edit.text() == "NULL"
    edit.setText("NULL")  # the picker writes the line again once its list is read: still what the user typed
    assert not edit.isModified()
    guard.blank()
    APP.processEvents()
    assert edit.text() == "NULL"
    edit.editingFinished.emit()  # the keyboard left: the word of QGIS on the empty entry is emptied again
    APP.processEvents()
    assert edit.text() == ""
    QtTest.QTest.keyClicks(edit, "Bak")
    combo.setCurrentIndex(0)  # the empty entry chosen while « Bak » was typed: QGIS writes its word, emptied
    edit.setText("NULL")
    APP.processEvents()
    assert edit.text() == ""


def test_a_feature_named_as_the_word_of_qgis_keeps_its_name(picker):
    holder, combo, edit = picker
    chosen = [False]
    holder.feature = lambda: types.SimpleNamespace(isValid=lambda: chosen[0])
    guard = null_line.keep_empty(holder)
    assert edit.text() == ""
    chosen[0] = True
    edit.setText("NULL")
    APP.processEvents()
    assert edit.text() == "NULL"
    chosen[0] = False
    guard.blank()
    assert edit.text() == ""


def test_one_guard_for_the_life_of_a_picker_and_none_without_a_line(picker):
    holder, combo, edit = picker
    first = null_line.keep_empty(holder, "Type a name")
    assert null_line.keep_empty(holder, "Other words") is first and edit.placeholderText() == "Type a name"
    bare = QtWidgets.QWidget()
    assert null_line.keep_empty(bare) is None
    fixed = QtWidgets.QWidget()
    QtWidgets.QComboBox(fixed)  # a list one cannot type in has no line
    assert null_line.keep_empty(fixed) is None


def test_without_the_word_of_qgis_nothing_is_emptied(picker, monkeypatch):
    holder, combo, edit = picker
    monkeypatch.setattr(null_line, "_null", lambda: None)
    null_line.keep_empty(holder)
    assert edit.text() == "NULL"
