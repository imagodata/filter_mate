"""A long custom panel scrolled: what it keeps in place, and what it says, always in view.

The wheel itself, which only a notch of the system tests, runs in tests/qgis_headless/check_panel_scroll.py.
"""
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
PKG = "fm_panel_scroll_qt_test"


def _load():
    qt = {"qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui, "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)
    try:
        package = types.ModuleType(PKG)
        package.__path__ = [str(ROOT / "ui" / "widgets")]
        sys.modules[PKG] = package
        return tuple(importlib.import_module(PKG + "." + name) for name in (
            "scroll_anchor", "panel_footer", "wheel_guard"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


anchors, footers, guards = _load()
_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
ROWS = [("a", -120, 100), ("b", -20, 100), ("c", 80, 100), ("d", 180, 100), ("e", 380, 100)]


@pytest.mark.parametrize("value, maximum, edge", [
    (0, 0, "top"), (0, 500, "top"), (1, 500, "row"), (499, 500, "row"), (500, 500, "bottom")])
def test_the_edges(value, maximum, edge):
    assert anchors.edge_of(value, maximum) == edge


@pytest.mark.parametrize("more, first", [
    ({}, "c"),  # the first that starts in view, not the one cut by its top
    ({"pointer": 200}, "d"), ({"pointer": 10}, "b"), ({"focused": "d", "pointer": 10}, "d"),
    ({"focused": "a"}, "c"),  # the keyboard is in a row out of view
    ({"covered": 90}, "d"),  # the bar of the session hides the start of « c »
    ({"covered": 90, "pointer": 85}, "d"),  # the pointer is on that bar
])
def test_the_row_held(more, first):
    assert anchors.rows_to_hold(ROWS, 300, **more)[0][0] == first


def test_the_next_rows_serve_when_the_first_goes():
    assert [key for key, _top in anchors.rows_to_hold(ROWS, 300)] == ["c", "d", "b"]


class _Panel:
    def __init__(self, count=10, height=200):
        self.page = QtWidgets.QWidget()
        self.layout = QtWidgets.QVBoxLayout(self.page)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.rows = []
        for index in range(count):
            row = QtWidgets.QPushButton(str(index))
            row.setFixedHeight(60)
            self.layout.addWidget(row)
            self.rows.append((str(index), row))
        self.anchor = anchors.ScrollAnchor(self.page, lambda: self.rows)
        self.areas = []
        self.put(height)

    def put(self, height):
        if self.areas:
            self.areas[-1].takeWidget()
            self.areas[-1].hide()
        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        area.resize(200, height)
        area.setWidget(self.page)
        self.areas.append(area)
        area.show()
        self.rest()

    def rest(self):
        done = QtCore.QDeadlineTimer(anchors.SETTLED_MS + 120)
        while not done.hasExpired():
            _APP.processEvents()

    @property
    def bar(self):
        return self.areas[-1].verticalScrollBar()

    def top(self, index):
        return self.rows[index][1].mapTo(self.areas[-1].viewport(), QtCore.QPoint(0, 0)).y()


@pytest.fixture
def panel():
    made = _Panel()
    yield made
    for area in made.areas:
        area.close()


def test_a_row_above_that_grows_moves_nothing_in_view(panel):
    panel.bar.setValue(200)
    before = panel.top(5)
    panel.rows[0][1].setFixedHeight(110)
    panel.rest()
    assert panel.top(5) == before and panel.bar.value() == 250


def test_the_ends_stay_the_ends(panel):
    panel.rows[0][1].setFixedHeight(110)
    panel.rest()
    assert panel.bar.value() == 0
    panel.bar.setValue(panel.bar.maximum())
    for height in (300, 60):
        panel.rows[0][1].setFixedHeight(height)
        panel.rest()
        assert panel.bar.value() == panel.bar.maximum() > 0


def test_a_scroll_during_a_change_is_the_place_to_keep(panel):
    panel.bar.setValue(200)
    panel.rows[0][1].setFixedHeight(110)
    _APP.processEvents()
    panel.bar.setValue(100)
    panel.rest()
    assert panel.bar.value() == 100


def test_another_area_shows_the_same_row(panel):
    panel.bar.setValue(200)
    before = panel.top(4)
    panel.put(240)
    assert panel.top(4) == before
    panel.put(2000)  # it shows whole there: that says nothing of the row looked at
    assert panel.bar.maximum() == 0
    panel.put(200)
    assert panel.top(4) == before


def test_steady_ignores_the_scroll_that_follows_the_keyboard(panel):
    panel.bar.setValue(200)
    before = panel.top(5)
    with panel.anchor.steady():
        panel.bar.setValue(0)
    panel.rest()
    assert panel.top(5) == before


def test_held_row_wins_over_an_end(panel):
    panel.bar.setValue(panel.bar.maximum())
    before = panel.top(8)
    panel.anchor.hold("8")
    panel.rows[9][1].setFixedHeight(300)
    panel.rest()
    assert panel.top(8) == before and panel.bar.value() < panel.bar.maximum()


def _footer(panel):
    footer = footers.PanelFooter(panel.page, 6)
    panel.layout.addWidget(footer.room)
    button = QtWidgets.QPushButton("r", footer)
    button.hide()
    footer.add_button(button)
    return footer, button


def _said(footer, text, quiet=False):
    footer.status.setText(text)
    footer.status.setVisible(bool(text))
    footer.set_quiet(quiet)
    footer.refresh()


def test_the_footer_is_at_the_bottom_of_the_view_wherever_the_panel_is(panel):
    footer, _button = _footer(panel)
    _said(footer, "An error")
    panel.rest()
    height = panel.areas[-1].viewport().height()
    for value in (0, panel.bar.maximum() // 2, panel.bar.maximum()):
        panel.bar.setValue(value)
        assert footer.y() + panel.page.y() + footer.height() == height
    last = panel.rows[-1][1]
    assert last.y() + last.height() <= footer.y() == footer.room.y()  # at the end, it covers no row
    _said(footer, "")
    panel.rest()
    assert footer.isHidden() and footer.room.isHidden()


def test_what_is_true_at_rest_covers_no_row(panel):
    footer, button = _footer(panel)
    _said(footer, "Applies automatically", quiet=True)
    panel.rest()
    assert footer.y() == footer.room.y() > panel.areas[-1].viewport().height()
    button.show()  # « Reset all »: over the rows, within reach
    footer.refresh()
    assert footer.y() + footer.height() == panel.areas[-1].viewport().height()


def test_long_words_take_three_lines_and_are_whole_in_the_tooltip():
    label = footers.StatusLabel()
    label.resize(120, 40)
    label.setText("word " * 60)
    assert label.heightForWidth(120) == 3 * label.fontMetrics().lineSpacing()
    assert label.toolTip() == label.text() == "word " * 60
    label.setText("short")
    assert label.heightForWidth(120) == label.fontMetrics().lineSpacing() and label.toolTip() == ""


def test_the_guard_takes_the_focus_away_from_the_wheel_only(panel):
    box, values = QtWidgets.QSpinBox(), QtWidgets.QListWidget()
    box.setFocusPolicy(QtCore.Qt.FocusPolicy.WheelFocus)
    panel.layout.addWidget(box)
    panel.layout.addWidget(values)
    guards.guard_input_wheel(panel.page)
    assert box.focusPolicy() == QtCore.Qt.FocusPolicy.StrongFocus
    assert box.property("fm_wheel_guarded") and not values.property("fm_wheel_guarded")
    guards.guard_input_wheel(panel.page, lists=True)
    assert values.property("fm_wheel_guarded") and guards.panel_scrolls(values)
    panel.put(3000)
    assert not guards.panel_scrolls(values)  # the panel shows whole: the list keeps its wheel


class _Requests(QtCore.QObject):
    number = 0

    def eventFilter(self, _watched, event):  # noqa: N802 - Qt
        self.number += event.type() == QtCore.QEvent.Type.LayoutRequest
        return False


def test_at_rest_the_footer_lays_nothing_out_again_and_the_place_is_read(panel):
    footer, _button = _footer(panel)
    _said(footer, "An error")
    panel.rest()
    counted = _Requests()
    panel.page.installEventFilter(counted)
    panel.anchor.hold("3")
    panel.rest()
    panel.rest()
    assert counted.number < 10
    assert panel.anchor._aim is None  # the panel came to rest: the row held is let go


def _notch(widget):
    point = QtCore.QPointF(widget.rect().center())
    event = QtGui.QWheelEvent(point, QtCore.QPointF(widget.mapToGlobal(widget.rect().center())), QtCore.QPoint(),
                              QtCore.QPoint(0, 120), QtCore.Qt.MouseButton.NoButton,
                              QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.ScrollPhase.NoScrollPhase, False)
    _APP.sendEvent(widget, event)


def test_a_number_takes_the_wheel_while_in_use_and_not_once_scrolled_away(panel):
    box = QtWidgets.QSpinBox()
    panel.layout.insertWidget(5, box)
    guards.guard_input_wheel(panel.page)
    panel.rest()
    panel.areas[-1].activateWindow()
    _notch(box)
    assert box.value() == 0  # never clicked
    box.setFocus()
    panel.rest()
    _notch(box)
    assert box.value() == 1
    place = panel.bar.value()
    panel.bar.setValue(place + 60)
    panel.bar.setValue(place)
    assert box.hasFocus()
    _notch(box)
    assert box.value() == 1  # back where it was, with the keyboard, but the panel is being scrolled
    QtCore.QCoreApplication.sendEvent(box, QtGui.QKeyEvent(
        QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Shift, QtCore.Qt.KeyboardModifier.NoModifier))
    _notch(box)
    assert box.value() == 2


def test_a_list_keeps_the_wheel_while_its_search_is_written_in(panel):
    host = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(host)
    search, values = QtWidgets.QLineEdit(), QtWidgets.QListWidget()
    values.addItems([str(number) for number in range(40)])
    values.setFixedHeight(80)
    column.addWidget(search)
    column.addWidget(values)
    panel.layout.insertWidget(0, host)
    guards.guard_input_wheel(panel.page, lists=True)
    panel.rest()
    values.verticalScrollBar().setValue(10)
    _notch(values.viewport())
    assert values.verticalScrollBar().value() == 10
    search.setFocus()
    _notch(values.viewport())
    assert values.verticalScrollBar().value() < 10
