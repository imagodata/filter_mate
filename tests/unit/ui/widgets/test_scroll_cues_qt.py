"""Where a long panel is: the shades at the edges beyond which there is more, the menu that goes to a widget.

The same in the complete plugin, with the footer of a panel and the zones of the panels window:
tests/qgis_headless/check_panel_scroll.py.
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
PKG = "fm_scroll_cues_qt_test"


def _load():
    qt = {"qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui, "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)
    try:
        package = types.ModuleType(PKG)
        package.__path__ = [str(ROOT / "ui" / "widgets")]
        sys.modules[PKG] = package
        return importlib.import_module(PKG + ".scroll_cues")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


cues = _load()
_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.mark.parametrize("value, shown", [(0, (False, True)), (1, (True, True)), (399, (True, True)),
                                          (400, (True, False))])
def test_a_shade_at_each_edge_beyond_which_there_is_more(value, shown):
    assert cues.cues_of(*cues.beyond(value, 0, 400)) == shown


def test_nothing_to_scroll_no_shade():
    assert cues.cues_of(*cues.beyond(0, 0, 0)) == (False, False)


class _Page(QtWidgets.QWidget):
    """Five rows of 100 px under one another, named; ``insets`` what covers the edges of its view."""

    def __init__(self):
        super().__init__()
        self.insets = (0, 0)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.rows = []
        for name in "abcde":
            row = QtWidgets.QGroupBox(self)
            row.setAccessibleName(name.upper())
            row.setFixedHeight(100)
            layout.addWidget(row)
            self.rows.append(row)

    def jump_rows(self):
        return [(row.accessibleName(), row) for row in self.rows if row.isVisibleTo(self)]

    def cue_insets(self):
        return self.insets


@pytest.fixture
def area():
    made = QtWidgets.QScrollArea()
    made.setWidgetResizable(True)
    made.setWidget(_Page())
    made.resize(200, 220)
    made.show()
    _APP.processEvents()
    yield made
    made.deleteLater()
    _APP.processEvents()


def _shades(made):
    return made.top.isVisible(), made.bottom.isVisible()


def test_the_shades_follow_the_scroll_bar(area):
    made = cues.ScrollCues.attach(area)
    bar = area.verticalScrollBar()
    assert bar.maximum() > 0 and _shades(made) == (False, True)
    bar.setValue(bar.maximum() // 2)
    assert _shades(made) == (True, True)
    bar.setValue(bar.maximum())
    assert _shades(made) == (True, False)
    viewport = area.viewport()
    assert made.top.geometry() == QtCore.QRect(0, 0, viewport.width(), cues.SHADE)
    assert made.bottom.geometry().bottom() == viewport.height() - 1


def test_made_once_per_area(area):
    assert cues.ScrollCues.attach(area) is cues.ScrollCues.attach(area)
    assert len(area.findChildren(cues.ScrollCues)) == 1


def test_the_shades_go_inside_what_covers_the_edges(area):
    made = cues.ScrollCues.attach(area)
    area.widget().insets = (30, 40)
    bar = area.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    assert made.top.y() == 30
    assert made.bottom.geometry().bottom() == area.viewport().height() - 40 - 1


def test_the_shades_let_the_pointer_through(area):
    made = cues.ScrollCues.attach(area)
    assert made.top.testAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert made.bottom.focusPolicy() == QtCore.Qt.FocusPolicy.NoFocus


def test_the_menu_lists_the_top_each_widget_and_the_bottom(area):
    made = cues.ScrollCues.attach(area)
    menu = made.fill(QtWidgets.QMenu())
    texts = [action.text() for action in menu.actions() if not action.isSeparator()]
    assert texts == ["Top", "A", "B", "C", "D", "E", "Bottom"]
    bottom = next(action for action in menu.actions() if action.objectName() == "action_scroll_bottom")
    bottom.trigger()
    assert area.verticalScrollBar().value() == area.verticalScrollBar().maximum()
    area.widget().rows[1].hide()
    again = made.fill(QtWidgets.QMenu())
    assert "B" not in [action.text() for action in again.actions()]


def test_a_widget_without_a_name_has_its_number(area):
    area.widget().rows[2].setAccessibleName("")
    menu = cues.ScrollCues.attach(area).fill(QtWidgets.QMenu())
    assert "Widget 3" in [action.text() for action in menu.actions()]


def test_going_to_a_widget_shows_it_from_its_top_under_what_covers_the_view(area):
    area.activateWindow()
    made = cues.ScrollCues.attach(area)
    page = area.widget()
    page.insets = (20, 0)
    made.go_to(page.rows[2])
    assert area.verticalScrollBar().value() == 200 - cues.GAP - 20
    made.go_to(page.rows[4])  # the last one: as far as the bar goes
    assert area.verticalScrollBar().value() == area.verticalScrollBar().maximum()


def test_rows_given_to_it_win_over_those_of_the_page(area):
    label = QtWidgets.QLabel("x", area.widget())
    made = cues.ScrollCues.attach(area, rows=lambda: [("Only", label)])
    assert [title for title, _row in made.rows()] == ["Only"]


def test_a_widget_of_another_page_is_not_gone_to(area):
    made = cues.ScrollCues.attach(area)
    other = QtWidgets.QWidget()
    area.verticalScrollBar().setValue(50)
    made.go_to(other)
    assert area.verticalScrollBar().value() == 50
    other.deleteLater()


def test_the_area_of_a_page(area):
    assert cues.cue_area(area.widget()) is area
    assert cues.cue_area(QtWidgets.QWidget()) is None
