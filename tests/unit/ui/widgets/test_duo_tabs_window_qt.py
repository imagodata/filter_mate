"""The button of the panels window, at the end of the row of tabs (ui/widgets/duo_tabs.py ``set_window``): the
mockup's « Ouvrir la fenêtre », which was behind the right click of a tab."""
import importlib

import pytest

from . import test_duo_tabs_qt as rows
from .test_module_tab_qt import PKG, QtCore, QtWidgets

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
    # Its room goes back to the tabs: as many as before, or one more square where the open tab was put by the narrower
    # row (21/12/2026: the closed tabs are squares, the names are no longer moved by the same steps both ways)
    assert not button.isVisible() and len(rows.seen(bar)) >= without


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


def whole_as_shown(bar, tabs):
    """Every panel in the row as the row shows it: the open one by its whole name, the others by their icon."""
    square = importlib.import_module(PKG + ".ui.widgets.duo_tabs").SQUARE
    return all(bar.chip(key).isVisible() and (bar.chip(key).text() == name if key == bar.current()
                                              else bar.chip(key).text() == "" and bar.chip(key).width() == square)
               for key, name in tabs)


def test_whole_names_before_it(row):
    """The row names its panels whole without the button and not with it: the button is in the list (a « Pla… » under
    QGIS 4); with room for every name, it is in the row. Closed, a panel is its icon (21/12/2026): whole is as shown."""
    tabs = (("module_t0", "Places"), ("module_t1", "Quality"))
    bar = row(560, [name for _key, name in tabs], current="exploring")
    rows.narrowed(bar, 560)

    def whole():
        return whole_as_shown(bar, tabs)
    gave = []
    for width in range(560, 120, -4):
        bar.set_window(None)
        bar.around.resize(width, bar.height())
        bar.setGeometry(0, 0, width, bar.height())
        rows.settled()
        without = whole()
        bar.set_window(False, lambda: None)
        rows.settled()
        if window_of(bar).isVisible():
            continue
        gave.append(width)
        assert whole() == without or any(bar.chip(key).isVisible() for key, _name in tabs), width
    assert gave and max(gave) < 560, "in the row with room, in the list once names are cut"


def test_the_open_panel_whole_before_it(row):
    """Several panels, the open one cut beside the button and whole without it (« Sh… » at 306 pixels under QGIS 4.4,
    20/12/2026): the button is in the list."""
    names = ["Shops", "Shop types", "Tree species"]
    bar = row(560, names, current="module_t0")
    rows.narrowed(bar, 560)

    def whole():
        chip = bar.chip("module_t0")
        return chip.isVisible() and chip.text() == "Shops"
    gave = []
    for width in range(560, 120, -4):
        bar.set_window(None)
        bar.around.resize(width, bar.height())
        bar.setGeometry(0, 0, width, bar.height())
        rows.settled()
        without = whole()
        bar.set_window(False, lambda: None)
        rows.settled()
        assert whole() or not without, width
        if without and not window_of(bar).isVisible():
            gave.append(width)
    assert gave, "a width where the button gave its place to the open panel"


@pytest.mark.parametrize("current", ["module_t0", "exploring", "agent"])
def test_the_arrows_reach_both_ends_beside_it(row, current):
    """Sixteen panels and the button of the window in the row: « › » stayed lit and moved nothing at some widths (525,
    540, 615, 630 and 705 pixels of 17 with a panel open; a band of 36 pixels with EXPLORING or AGENT open: audit of
    21/12/2026). The row tries itself without the button, and each try started from where the other one had left the
    names."""
    names = [f"Panneau {number}" for number in range(16)]
    bar = row(720, names, current=current)
    rows.narrowed(bar, 720)
    bar.set_window(False, lambda: None)
    stuck, stepped = [], 0
    for width in range(330, 721, 15):
        bar.around.resize(width, bar.height())
        bar.setGeometry(0, 0, width, bar.height())
        bar.set_current("module_t1")
        bar.set_current(current)  # the names back where the row puts them for the tab that opens
        rows.settled()
        if not rows.arrows(bar)[0]:
            continue
        stepped += 1
        turns = 0
        while bar.scroll(1) and turns < 3 * len(names):
            turns += 1
        if rows.named(bar)[-1:] != [len(names) - 1] or rows.arrows(bar)[3]:
            stuck.append((width, "forth"))
        turns = 0
        while bar.scroll(-1) and turns < 3 * len(names):
            turns += 1
        if rows.named(bar)[:1] != [0] or rows.arrows(bar)[1]:
            stuck.append((width, "back"))
    assert stepped > 5 and not stuck, stuck


@pytest.mark.parametrize("current", ["module_t0", "exploring"])
def test_every_panel_shown_before_it(row, current):
    """Closed, a panel is a square (21/12/2026). The button compares each tab to the width it asks for as the row shows
    it: where the row shows every panel without the button, it shows them all with it, the button in the list when
    they had not all room beside it; and in the row as long as they have."""
    tabs = (("module_t0", "Places"), ("module_t1", "Quality"), ("module_t2", "Visits"))
    bar = row(560, [name for _key, name in tabs], current=current)
    rows.narrowed(bar, 560)
    gave, kept = [], []
    for width in range(560, 120, -4):
        bar.set_window(None)
        bar.around.resize(width, bar.height())
        bar.setGeometry(0, 0, width, bar.height())
        rows.settled()
        without = whole_as_shown(bar, tabs) and not rows.arrows(bar)[0]
        bar.set_window(False, lambda: None)
        rows.settled()
        if without:
            assert whole_as_shown(bar, tabs), width
            (kept if window_of(bar).isVisible() else gave).append(width)
    assert gave and kept and min(kept) > max(gave), (gave, kept)
