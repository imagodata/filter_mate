# -*- coding: utf-8 -*-
"""EXPORTING in cards (audit of 23/12/2026, A13; ui/layout/native_exporting.py), with real Qt controls. In QGIS:
tests/qgis_headless/check_native_duo.py."""
import importlib
import os
import pathlib
import sys
import types

import pytest

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore, QtGui, QtTest = (importlib.import_module(BINDING + "." + name) for name in ("QtCore", "QtGui", "QtTest"))

pytestmark = pytest.mark.unit
Qt = QtCore.Qt
_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_native_exporting_qt_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)
    try:
        for suffix in ("", ".core", ".core.modules", ".infrastructure", ".ui", ".ui.widgets", ".ui.styles", ".ui.layout"):
            package = types.ModuleType(_PKG + suffix)
            package.__path__ = [str(_ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(_ROOT)]
            sys.modules[package.__name__] = package
        return app, importlib.import_module(_PKG + ".ui.layout.native_exporting"), importlib.import_module(
            _PKG + ".ui.layout.widget_rows")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, native_exporting, widget_rows = _load()
KEYS = widget_rows.NATIVE_KEYS["exporting"]


def settled():
    for _turn in range(6):
        _APP.processEvents()


@pytest.fixture
def form(monkeypatch):
    """The page of EXPORTING as the dock has it: a column of keys, a column of rows, each with its field."""
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtWidgets", QtWidgets)  # what ``fit_group`` imports when it runs
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", QtCore)
    dock = QtWidgets.QWidget()
    dock.resize(327, 700)
    page = dock.EXPORTING = QtWidgets.QWidget(dock)
    QtWidgets.QVBoxLayout(dock).addWidget(page)
    across = QtWidgets.QHBoxLayout(page)
    dock.verticalLayout_exporting_keys, dock.verticalLayout_exporting_values = (
        QtWidgets.QVBoxLayout(), QtWidgets.QVBoxLayout())
    across.addLayout(dock.verticalLayout_exporting_keys)
    across.addLayout(dock.verticalLayout_exporting_values, 1)
    for button_name, field_name in widget_rows.EXPORTING_PAIRS:
        button, field = QtWidgets.QPushButton(page), QtWidgets.QLineEdit(page)
        button.setCheckable(True)
        button.setObjectName(button_name)
        button.toggled.connect(field.setEnabled)  # as the dock does
        field.setEnabled(False)
        setattr(dock, button_name, button)
        setattr(dock, field_name, field)
        dock.verticalLayout_exporting_keys.addWidget(button)
        dock.verticalLayout_exporting_values.addWidget(field)
    hosts, rows = widget_rows.native_hosts(dock)
    editing = {"on": False}
    editor = types.SimpleNamespace(hosts=hosts, rows=rows, _state={}, is_editing=lambda host: editing["on"])
    field = QtWidgets.QComboBox(rows["exporting.layers"].control)
    rows["exporting.layers"].control.layout().addWidget(field)
    cards = native_exporting.ExportingCards(dock, editor, field)
    dock.show()
    settled()
    yield types.SimpleNamespace(dock=dock, editor=editor, rows=rows, host=hosts["exporting"], cards=cards, field=field,
                                editing=editing)
    dock.close()
    dock.deleteLater()


def test_the_rows_of_exporting_become_three_cards_and_come_back(form):
    homes = {name: (row.holder.layout(), row.control.width()) for name, row in form.rows.items()}
    assert form.cards.set_on(True) and not form.cards.set_on(True)
    assert [card.title() for card in [form.cards.layers] + form.host.extras] == [
        "Layers to export", "Format", "Destination"]
    assert form.cards.lent() == tuple("exporting." + key for key in ("format", "projection", "styles", "folder", "zip"))
    row = form.rows["exporting.layers"]
    assert row.card is form.cards.layers and form.cards.layers.isAncestorOf(form.field) and row.control.isHidden()
    for name, line in form.cards.lines.items():
        assert line.isAncestorOf(form.rows[name].control) and line.label.text() == form.rows[name].title

    assert form.cards.set_on(False)
    assert form.host.extras == [] and form.cards.lent() == () and row.card is None and row.anchor is None
    assert row.control.isAncestorOf(form.field) and not row.control.isHidden()
    for name, (layout, _width) in homes.items():
        assert layout.indexOf(form.rows[name].control) == layout.count() - 1 - (name == "exporting.layers")
        assert form.rows[name].control.maximumWidth() > 1000
    assert form.cards.set_on(True) and form.cards.set_on(False)  # and again


def test_a_box_is_the_key_of_its_setting(form):
    form.cards.set_on(True)
    form.host.values.addWidget(form.host.extras[0])  # as the editor places it
    settled()
    line, key = form.cards.lines["exporting.projection"], form.dock.pushButton_checkable_exporting_projection
    field = form.dock.mQgsProjectionSelectionWidget_exporting_projection
    assert not line.box.isChecked() and not field.isEnabled()
    line.box.click()
    assert key.isChecked() and field.isEnabled() and line.box.isChecked()
    key.setChecked(False)  # a project read again
    assert not line.box.isChecked()
    QtTest.QTest.mouseClick(line.label, Qt.MouseButton.LeftButton)  # its name too
    assert key.isChecked() and line.box.isChecked()
    key.setEnabled(False)
    settled()
    assert not line.box.isEnabled() and not line.label.isEnabled()


def test_a_key_that_gives_up_leaves_its_box_off(form):
    """The folder is asked when its key goes on; the question closed without an answer, the key goes off again."""
    form.cards.set_on(True)
    line, key = form.cards.lines["exporting.folder"], form.dock.pushButton_checkable_exporting_output_folder
    key.clicked.connect(lambda _on=False: key.setChecked(False))
    line.box.click()
    assert not key.isChecked() and not line.box.isChecked()


def test_a_box_never_undoes_a_key_set_without_its_signals(form):
    """Export and the agent set the keys with their signals blocked: the first click then turned the setting off."""
    form.cards.set_on(True)
    line, key = form.cards.lines["exporting.styles"], form.dock.pushButton_checkable_exporting_styles
    key.blockSignals(True)
    key.setChecked(True)
    key.blockSignals(False)
    assert not line.box.isChecked()
    line.box.click()  # the user wants it on: it is
    assert key.isChecked() and line.box.isChecked()
    key.blockSignals(True)
    key.setChecked(False)
    key.blockSignals(False)
    form.cards.sync()  # what the dock asks once it wrote the keys
    assert not line.box.isChecked()


def test_the_titles_follow_the_language(form, monkeypatch):
    form.cards.set_on(True)
    filtering = sys.modules[_PKG + ".ui.layout.native_filtering"]
    monkeypatch.setattr(filtering, "_tr", lambda text: {"Format": "Formato"}.get(text, text))
    monkeypatch.setattr(native_exporting, "_row_tr", lambda text: {"Styles": "Stili"}.get(text, text))
    for widget in [*form.cards.cards, *form.cards.lines.values()]:
        _APP.sendEvent(widget, QtCore.QEvent(QtCore.QEvent.Type.LanguageChange))
    assert [card.title() for card in form.cards.cards] == ["Formato", "Destination"]
    line = form.cards.lines["exporting.styles"]
    assert line.label.text() == line.box.accessibleName() == "Stili"


@pytest.mark.parametrize("rows", [
    {"exporting": ["exporting.zip", "exporting.layers"]},  # in another order
    {"filtering": ["exporting.styles"]},  # one of them in another panel
])
def test_a_project_that_arranged_the_rows_keeps_them(form, rows):
    form.editor.hosts["filtering"] = types.SimpleNamespace(key="filtering")
    form.editor._state = {"rows": rows}
    assert not form.cards.set_on(True) and not form.cards.on and form.cards.lent() == ()


def test_the_rows_of_the_order_they_came_in_are_cards(form):
    form.editor._state = {"rows": {"exporting": ["exporting." + key for key in KEYS]}}
    assert form.cards.set_on(True)
    form.editing["on"] = True  # they are edited: rows again, to be moved
    assert form.cards.set_on(True) and not form.cards.on
