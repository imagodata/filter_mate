"""The wheel guard on real widgets. Qt gives the focus for a notch of the system only, which
tests/qgis_headless/check_wheel_guard.py turns: here, what the guard does of one sent to a field."""
import importlib
import os
from pathlib import Path
import sys
import types

import pytest

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore = importlib.import_module(BINDING + ".QtCore")
QtGui = importlib.import_module(BINDING + ".QtGui")

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[4]
PKG = "fm_wheel_guard_qt_test"


def _load():
    qt = {"qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui, "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)
    try:
        package = types.ModuleType(PKG)
        package.__path__ = [str(ROOT / "ui" / "widgets")]
        sys.modules[PKG] = package
        return importlib.import_module(PKG + ".wheel_guard")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


guards = _load()
_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def area():
    """A page of ten rows, a number and a list to choose from in its middle, in an area that shows three."""
    page = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(page)
    for index in range(10):
        row = QtWidgets.QPushButton(str(index))
        row.setFixedHeight(60)
        column.addWidget(row)
    page.box, page.combo = QtWidgets.QSpinBox(), QtWidgets.QComboBox()
    page.combo.setEditable(True)
    page.combo.addItems(["a", "b", "c"])
    for widget in (page.box, page.combo):
        widget.setFocusPolicy(QtCore.Qt.FocusPolicy.WheelFocus)
        column.insertWidget(2, widget)
    made = QtWidgets.QScrollArea()
    made.setWidgetResizable(True)
    made.resize(200, 200)
    made.setWidget(page)
    made.show()
    made.activateWindow()
    _APP.processEvents()
    yield made
    made.close()


def _notch(widget, up=True):
    point = QtCore.QPointF(widget.rect().center())
    event = QtGui.QWheelEvent(point, QtCore.QPointF(widget.mapToGlobal(widget.rect().center())), QtCore.QPoint(),
                              QtCore.QPoint(0, 120 if up else -120), QtCore.Qt.MouseButton.NoButton,
                              QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.ScrollPhase.NoScrollPhase, False)
    _APP.sendEvent(widget, event)


def test_the_wheel_gives_no_focus_and_a_click_still_does(area):
    page = area.widget()
    guards.guard_input_wheel(page)
    guards.guard_input_wheel(page)  # once each
    assert page.box.focusPolicy() == page.combo.focusPolicy() == QtCore.Qt.FocusPolicy.StrongFocus
    assert len(page.findChildren(guards._WheelNeedsUse)) == 1


def test_a_field_takes_the_wheel_while_in_use_and_not_once_scrolled_away(area):
    page, bar = area.widget(), area.verticalScrollBar()
    guards.guard_input_wheel(page)
    _notch(page.box)
    _notch(page.combo, up=False)
    assert page.box.value() == 0 and page.combo.currentIndex() == 0  # never clicked
    page.box.setFocus()
    _APP.processEvents()
    _notch(page.box)
    assert page.box.value() == 1
    place = bar.value()
    bar.setValue(place + 60)
    bar.setValue(place)
    assert page.box.hasFocus()
    _notch(page.box)
    assert page.box.value() == 1  # back where it was, with the keyboard, but the panel is being scrolled
    _APP.sendEvent(page.box, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Shift,
                                             QtCore.Qt.KeyboardModifier.NoModifier))
    _notch(page.box)
    assert page.box.value() == 2


def test_a_form_inside_takes_its_guard_with_it(area):
    page = area.widget()
    form = QtWidgets.QWidget(page)
    QtWidgets.QSpinBox(form)
    guards.guard_input_wheel(form)
    guards.guard_input_wheel(page)
    assert [guard.parent() for guard in page.findChildren(guards._WheelNeedsUse)].count(form) == 1
    form.setParent(None)
    form.deleteLater()
    _APP.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    _notch(page.box)
    assert page.box.value() == 0
