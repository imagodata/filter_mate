"""The button of the panels window, at the end of the row of tabs (ui/widgets/duo_tabs.py ``set_window``): the
mockup's « Ouvrir la fenêtre », which was behind the right click of a tab."""
import pytest

from . import test_duo_tabs_qt as rows
from .test_module_tab_qt import QtCore, QtWidgets

real_qt, row = rows.real_qt, rows.row
pytestmark = pytest.mark.unit
NAMES = ["Places", "Quality", "Visits"]


def window_of(bar):
    return bar.findChild(QtWidgets.QPushButton, "pushButton_duo_window")


def test_no_button_until_the_project_has_panels_to_show_in_the_window(row):
    bar = row(420, NAMES, current="module_t0")
    button = window_of(bar)
    assert button is not None and not button.isVisible()
    bar.set_window(False)  # nothing to call yet
    assert not button.isVisible()
    bar.set_window(None, lambda: None)  # no panel of widgets
    assert not button.isVisible()


def test_it_stands_at_the_end_of_the_row_and_opens_the_window(row):
    bar = row(420, NAMES, current="module_t0")
    asked = []
    bar.set_window(False, lambda: asked.append("window"))
    rows.settled()
    button = window_of(bar)
    assert button.isVisible() and not button.isChecked()
    assert button.toolTip() == "Open the panels in their window: the dashboard and the relations"
    assert button.accessibleName() == button.toolTip()
    assert bar._create.geometry().right() < button.geometry().x()  # after « + », as the mockup draws it
    assert button.geometry().right() < bar.width()
    QtWidgets.QApplication.sendEvent(button, QtCore.QEvent(QtCore.QEvent.Type.Enter))
    button.click()
    assert asked == ["window"]
    assert not button.isChecked()  # pressed once the panels are there, not by the click itself


def test_it_stays_pressed_while_the_panels_are_in_the_window_and_brings_them_back(row):
    bar = row(420, NAMES, current="module_t0")
    asked = []
    bar.set_window(True, lambda: asked.append("back"))
    rows.settled()
    button = window_of(bar)
    assert button.isVisible() and button.isChecked()
    assert button.toolTip() == "Bring the panels back to the dock"
    button.click()
    assert asked == ["back"] and button.isChecked()  # until the panels say they are back
    bar.set_window(False)
    assert not button.isChecked() and button.toolTip().startswith("Open the panels")


def test_the_tabs_leave_it_its_room(row):
    names = [f"Panel {number}" for number in range(30)]
    bar = row(360, names, current="module_t17")
    without = len(rows.seen(bar))
    bar.set_window(False, lambda: None)
    rows.settled()
    button = window_of(bar)
    boxes = sorted((bar.chip(key).geometry() for key in rows.seen(bar)), key=lambda box: box.x())
    assert all(left.right() < right.x() for left, right in zip(boxes, boxes[1:]))
    ends = [box.right() for box in boxes] + [bar._more.geometry().right(), bar._create.geometry().right(),
                                             button.geometry().right()]
    assert max(ends) < bar.width(), (bar.width(), ends)
    assert bar.chip("module_t17").isVisible() and bar.chip("agent").isVisible() and bar.chip("exporting").isVisible()
    assert len(rows.seen(bar)) <= without
    bar.set_window(None)
    rows.settled()
    assert not button.isVisible() and len(rows.seen(bar)) == without  # its room goes back to the tabs


def test_the_row_of_the_lower_half_has_none(row):
    bar = row(360, NAMES, current="module_t0", native=False, halved=True, below=True)
    bar.set_window(False, lambda: None)
    rows.settled()
    assert not window_of(bar).isVisible()


def test_a_panel_named_in_the_row_before_it(row):
    """Too narrow for a panel beside EXPLORING and the button (a dock of 306 pixels under QGIS 4): the button goes
    to the list, the row names the panel."""
    bar = row(420, ["Shops"], current="exploring")
    rows.narrowed(bar, 420)

    def at(width):
        bar.around.resize(width, bar.height())
        bar.setGeometry(0, 0, width, bar.height())
        rows.settled()
    for width in range(420, 120, -4):
        bar.set_window(None)
        at(width)
        named = bar.chip("module_t0").isVisible()
        bar.set_window(False, lambda: None)
        rows.settled()
        if named and not window_of(bar).isVisible():
            break
        assert window_of(bar).isVisible() or not named, width
    else:
        pytest.fail("no width where the button gives its place to the panel")
    asked = []
    bar.set_window(False, lambda: asked.append("window"))
    assert bar.chip("module_t0").isVisible() and not window_of(bar).isVisible()
    action = next(item for item in bar.more_menu().actions() if item.objectName() == "action_duo_window")
    assert action.text().startswith("Open the panels") and not action.isChecked()
    action.trigger()
    assert asked == ["window"]
    at(width + 200)
    assert window_of(bar).isVisible() and bar.chip("module_t0").isVisible(), "room again: back in the row"
    assert not any(item.objectName() == "action_duo_window" for item in bar.more_menu().actions())
