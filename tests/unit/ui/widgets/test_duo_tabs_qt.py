"""The face of the dock with the row of tabs: the row, the line of each half, the band of criteria, the main button of
the bar (ui/widgets/duo_tabs.py, half_header.py, criteria_band.py, ui/layout/main_action.py), with real Qt controls."""
import importlib
import sys
import types

import pytest

from . import test_module_tab_qt as support
from .test_module_tab_qt import _APP, PKG, QtCore, QtGui, QtWidgets, registry

real_qt = support.real_qt
pytestmark = pytest.mark.unit
NATIVE = "filtering"  # the duo of FilterMate is known by its lower section or its upper one: here one key is enough


def settled():
    for _turn in range(6):
        _APP.processEvents()


@pytest.fixture
def row():
    """``make(width, names, current, ...)``: the row of tabs at a width, ``names``: the titles of custom tabs."""
    module = importlib.import_module(PKG + ".ui.widgets.duo_tabs")
    made, keys = [], []

    def make(width, names, current=None, counts=None, resting="", native=True, halved=False, below=False, icons=None):
        for number, name in enumerate(names):
            key = f"module_t{number}"
            registry.REGISTRY.add(registry.Section(key, name, "filter_multi.png", "top", True))
            keys.append(key)
        tabs = (["exploring"] if native else []) + list(keys)
        labels = {key: (registry.REGISTRY.get(key).title, registry.REGISTRY.get(key).title) for key in keys}
        if native:
            labels["exploring"] = ("Explore + filter", "EXPLORING + FILTERING")
        bar = module.make_tabs(icons=icons)
        if below:
            bar.serve_half()
        made.append(bar)
        bar.resize(width, module.ROW_HEIGHT)
        bar.show()
        fixed = () if below else ("agent", "exporting", "configuration")
        bar.set_tabs(module.fixed_order(fixed, tabs), labels, current, counts or {}, resting, halved=halved)
        settled()
        return bar
    yield make
    for bar in made:
        bar.setParent(None)  # out of the widget of ``narrowed``
        bar.close()
        bar.deleteLater()
    for key in keys:
        registry.REGISTRY.remove(key)


class Icons:
    """The icon manager of the dock, as the rows use it: the icon of a panel by the name of its file."""

    def __init__(self):
        self.drawn = []

    def set_button_icon(self, button, name):
        pixmap = QtGui.QPixmap(16, 16)
        pixmap.fill(QtGui.QColor("#3070c0"))
        button.setIcon(QtGui.QIcon(pixmap))
        button.setProperty("icon_name", name)
        self.drawn.append((button.property("fm_section"), name))


def narrowed(bar, width):
    """``bar`` at ``width`` in a widget around it, as in the dock: a window keeps the width of what it holds."""
    around = QtWidgets.QWidget()
    around.resize(width, bar.height())
    bar.setParent(around)
    bar.setMinimumSize(0, 0)  # the one its layout gave the window it was
    bar.setGeometry(0, 0, width, bar.height())
    around.show()
    bar.show()
    bar.around = around  # as long as the row
    settled()
    return around


def seen(bar):
    return [key for key in bar.sections() if bar.chip(key).isVisible()]


# --- the row of tabs ----------------------------------------------------------------------------------------------

def test_agent_exporting_the_list_and_the_creator_are_there_whatever_the_number_of_tabs(row):
    bar = row(360, [f"Panel {number}" for number in range(30)], current="module_t17")
    assert bar.chip("agent").isVisible() and bar.chip("exporting").isVisible()
    assert bar._more.isVisible() and bar._create.isVisible()
    # The keys that walk the row are said where the row is listed (A12, 23/12/2026)
    assert bar._more.toolTip().split("\n") == ["Every panel", "Ctrl+PgDown: Next · Ctrl+PgUp: Previous"]
    assert bar._more.accessibleName() == "Every panel"
    boxes = sorted((bar.chip(key).geometry() for key in seen(bar)), key=lambda box: box.x())
    assert all(left.right() < right.x() for left, right in zip(boxes, boxes[1:]))
    ends = [box.right() for box in boxes] + [bar._more.geometry().right(), bar._create.geometry().right()]
    assert max(ends) < bar.width(), (bar.width(), ends)


def test_the_open_tab_is_named_and_the_duo_of_filtermate_stays_beside_it(row):
    bar = row(360, [f"Panel {number}" for number in range(30)], current="module_t17")
    assert bar.chip("module_t17").isVisible() and bar.chip("module_t17").text() == "Panel 17"
    assert bar.chip("module_t17").isChecked()
    assert bar.chip("exploring").isVisible() and bar.chip("exploring").text() == ""


def test_the_tab_to_come_back_to_is_named_while_agent_is_open(row):
    bar = row(360, [f"Panel {number}" for number in range(30)], current="agent", resting="module_t17")
    assert bar.chip("agent").isChecked() and bar.chip("module_t17").text() == "Panel 17"


def test_the_tabs_without_room_are_in_the_list_with_their_criteria(row):
    bar = row(360, [f"Panel {number}" for number in range(30)], current="module_t0", counts={"module_t29": 3})
    over = bar.overflow()
    assert "module_t29" in over and len(over) > 20
    menu = bar.more_menu()
    actions = {action.objectName(): action for action in menu.actions() if action.objectName()}
    assert {"action_duo_" + key for key in over} <= set(actions)
    assert "(3)" in actions["action_duo_module_t29"].text() and actions["action_duo_module_t0"].isChecked()
    assert "action_duo_configuration" in actions  # it has no button while it is closed
    asked = []
    bar.chosen.connect(asked.append)
    actions["action_duo_module_t29"].trigger()
    assert asked == ["module_t29"]


def test_configuration_has_its_button_while_it_is_open(row):
    bar = row(500, ["Places"], current="configuration")
    assert bar.chip("configuration").isVisible() and bar.chip("configuration").text() == "CONFIGURATION"
    bar.set_current("module_t0")
    assert not bar.chip("configuration").isVisible()


def test_the_number_of_criteria_widens_the_tab_and_goes_away(row):
    bar = row(600, ["Places"], current="module_t0")
    before = bar.chip("module_t0").width()
    bar.set_counts({"module_t0": 2})
    assert bar.chip("module_t0").count() == 2 and bar.chip("module_t0").width() > before
    assert bar.chip("module_t0").text() == "Places"
    bar.set_counts({})
    assert bar.chip("module_t0").count() == 0 and bar.chip("module_t0").width() == before


def test_a_long_name_is_whole_once_its_tab_is_open(row):
    """Until 21/12/2026 a closed tab showed its name cut at 150 px; it is its icon now, its name in its tooltip."""
    long = "The places of the municipality that have an official name"
    bar = row(900, [long, "Roads"], current="module_t1")
    assert bar.chip("module_t0").text() == "" and bar.chip("module_t0").toolTip() == long
    bar.set_current("module_t0")
    assert bar.chip("module_t0").text() == long


def test_a_closed_tab_of_a_panel_is_its_icon_and_the_open_one_has_its_name_beside_it(row):
    """« icône toujours, + titre si choisi », « Onglet ouvert » (Simon, 21/12/2026): the icon chosen for a panel never
    showed in the row of tabs, its name only."""
    module = importlib.import_module(PKG + ".ui.widgets.duo_tabs")
    icons = Icons()
    bar = row(900, ["Places", "Roads & paths"], current="module_t1", counts={"module_t0": 2}, icons=icons)
    closed, opened = bar.chip("module_t0"), bar.chip("module_t1")
    assert not closed.icon().isNull() and not opened.icon().isNull()
    assert closed.property("icon_name") == opened.property("icon_name") == "filter_multi.png"
    assert closed.isVisible() and closed.text() == "" and closed.width() == module.SQUARE
    assert closed.toolTip() == "Places" and closed.accessibleName() == "Places"
    assert closed.count() == 0, "a square has no room for the number: the list says it"
    assert opened.text() == "Roads && paths" and opened.width() > module.SQUARE and opened.isChecked()
    bar.set_current("module_t0")
    assert closed.text() == "Places" and closed.count() == 2 and opened.text() == "" and opened.width() == module.SQUARE
    labels = {key: bar._names[key] for key in bar.sections() if key in bar._names}
    bar.set_tabs(bar.sections(), labels, "agent", {}, "module_t1")  # none open: the one to come back to is named
    assert opened.text() == "Roads && paths" and closed.text() == "" and closed.isVisible()
    assert bar.chip("exploring").text() == "" and bar.chip("exploring").width() == module.SQUARE, "as before"


def test_a_tab_shows_the_icon_of_its_panel_and_takes_another_one_at_once(row):
    """The tab of a duo is the one of its upper panel: its icon. Changed in the menu of the panel
    (``DockChrome.change_section``), the row draws it again."""
    module = importlib.import_module(PKG + ".ui.widgets.duo_tabs")
    icons = Icons()
    bar = row(900, ["Places", "Trees"], current="module_t1", icons=icons)
    registry.REGISTRY.change("module_t0", icon="star.png")
    registry.REGISTRY.change("module_t1", icon="tree.png")
    labels = {"exploring": ("Explore + filter", "EXPLORING + FILTERING"), "module_t0": ("Places", "Places + Trees")}
    keys = module.fixed_order(("agent", "exporting", "configuration"), ["exploring", "module_t0"])
    bar.set_tabs(keys, labels, "module_t0", {})  # Trees below Places: one tab, the one of Places
    assert bar.chip("module_t0").property("icon_name") == "star.png" and bar.chip("module_t1") is None
    assert bar.chip("module_t0").text() == "Places" and bar.chip("module_t0").toolTip() == "Places + Trees"
    registry.REGISTRY.change("module_t0", icon="shop.png")
    bar.redraw_icons()
    assert bar.chip("module_t0").property("icon_name") == "shop.png" and icons.drawn[-1] == ("module_t0", "shop.png")


def test_each_half_chosen_separately_its_row_shows_the_icons_of_its_panels(row):
    icons = Icons()
    bar = row(360, ["Places", "Trees"], current="module_t0", halved=True, below=True, icons=icons)
    registry.REGISTRY.change("module_t0", icon="star.png")
    registry.REGISTRY.change("module_t1", icon="tree.png")
    bar.redraw_icons()
    assert [bar.chip(key).property("icon_name") for key in ("module_t0", "module_t1")] == ["star.png", "tree.png"]
    assert bar.chip("module_t0").text() == "Places" and bar.chip("module_t1").text() == ""


def test_an_ampersand_of_a_name_is_shown(row):
    bar = row(600, ["Parks & Rec"], current="module_t0")
    assert bar.chip("module_t0").text() == "Parks && Rec"
    assert any(action.text().startswith("Parks && Rec") for action in bar.more_menu().actions())


def test_the_plus_presses_the_button_of_the_panels_while_it_serves(row):
    bar, pressed = row(500, ["Places"], current="module_t0"), []
    button = QtWidgets.QPushButton("+")
    button.setToolTip("Create panel")
    button.clicked.connect(lambda: pressed.append(True))
    bar.set_creator(button)
    assert bar._create.toolTip() == "Create panel"
    bar._create.click()
    button.setEnabled(False)
    bar._create.click()
    assert pressed == [True]


def test_only_the_tabs_of_custom_panels_change_places(row):
    bar, moved = row(900, ["A", "B", "C"], current="module_t0"), []
    bar.reordered.connect(moved.append)
    assert not bar.move("exporting", 0) and not bar.move("exploring", 4) and moved == []
    assert bar.move("module_t2", bar.shown_sections().index("module_t0")) and moved == [["module_t2", 0]]
    assert not bar.move("module_t0", bar.shown_sections().index("module_t0"))


def test_a_narrow_dock_is_not_widened_by_the_number_of_panels(row):
    few, many = row(400, ["A"], current="module_t0"), None
    asked = few.minimumSizeHint().width()
    for number in range(1, 20):
        registry.REGISTRY.add(registry.Section(f"module_more{number}", f"More {number}", "", "top", True))
    try:
        many = row(400, [], native=True)
        keys = ["exploring"] + [f"module_more{number}" for number in range(1, 20)]
        many.set_tabs(["agent"] + keys + ["exporting", "configuration"],
                      {key: (key, key) for key in keys}, "module_more3", {})
        assert many.minimumSizeHint().width() == asked
    finally:
        for number in range(1, 20):
            registry.REGISTRY.remove(f"module_more{number}")


def test_the_row_of_the_lower_half_has_its_tabs_only_and_the_list_when_some_have_no_room(row):
    bar = row(360, ["Number one", "Two"], current="module_t1", halved=True, below=True)
    assert seen(bar) == ["exploring", "module_t0", "module_t1"]
    assert not bar._create.isVisible() and not bar._more.isVisible() and bar.chip("module_t1").text() == "Two"
    around = narrowed(bar, bar.minimumSizeHint().width())
    assert bar._more.isVisible() and bar.overflow() and bar.chip("module_t1").isVisible()
    assert bar._more.geometry().right() < around.width()


def test_the_open_section_of_filtermate_gives_its_name_up_to_the_panels_when_each_half_is_chosen_separately(row):
    bar = row(600, ["One", "Two"], current="exploring", halved=True)
    assert bar.chip("exploring").text() == "Explore + filter"
    around = narrowed(bar, 260)
    assert around.isVisible() and bar.chip("exploring").text() == "" and bar.chip("exploring").isChecked()
    assert bar.chip("module_t0").isVisible()


def test_the_tab_to_come_back_to_is_in_the_list_rather_than_cut_to_three_dots(row):
    bar = row(300, ["Places to see"], current="exporting", counts={"module_t0": 1}, resting="module_t0")
    assert "module_t0" in bar.overflow() and bar.chip("exporting").isChecked()
    assert not bar.chip("module_t0").text().endswith("…")


def named(bar):
    """The tabs of custom panels in the row, by their number."""
    return [int(key[len("module_t"):]) for key in seen(bar) if key.startswith("module_t")]


def arrows(bar):
    back, forth = bar._steps
    return back.isVisible(), back.isEnabled(), forth.isVisible(), forth.isEnabled()


def inside(bar):
    boxes = [bar.chip(key).geometry() for key in seen(bar)] + [button.geometry() for button in bar._steps
                                                              if button.isVisible()]
    boxes = sorted(boxes + [bar._more.geometry(), bar._create.geometry()], key=lambda box: box.x())
    return all(left.right() < right.x() for left, right in zip(boxes, boxes[1:])) and boxes[-1].right() < bar.width()


class Wheel:
    def __init__(self, turn):
        self.turn, self.taken = turn, False

    def angleDelta(self):  # noqa: N802 - Qt name
        return QtCore.QPoint(0, self.turn)

    def accept(self):
        self.taken = True


def test_the_names_move_along_the_row_when_they_have_not_all_room(row):
    """2026-12-18: seven panels, one name in a narrow dock: the others were only in the list."""
    bar = row(420, [f"Panel {number}" for number in range(12)], current="module_t0")
    assert arrows(bar) == (True, False, True, True) and named(bar)[0] == 0 and inside(bar)
    first = named(bar)
    assert bar.scroll(1) and named(bar)[0] == 1 and named(bar) != first  # the open tab leaves with the others
    assert arrows(bar) == (True, True, True, True) and not bar.chip("module_t0").isVisible()
    assert bar.chip("exploring").isVisible() and bar.chip("agent").isVisible() and inside(bar)
    turns = 0
    while bar.scroll(1):
        turns += 1
        assert named(bar) == list(range(named(bar)[0], named(bar)[-1] + 1)) and inside(bar)  # without a hole
    assert turns and named(bar)[-1] == 11 and arrows(bar) == (True, True, True, False)
    assert bar.overflow() == [f"module_t{number}" for number in range(named(bar)[0])]
    while bar.scroll(-1):
        pass
    assert named(bar)[0] == 0 and arrows(bar) == (True, False, True, True)
    assert bar.chip("module_t0").isChecked() and bar.chip("module_t0").text() == "Panel 0"


def test_the_row_shows_the_tab_that_opens_with_those_before_it(row):
    bar = row(420, [f"Panel {number}" for number in range(12)], current="module_t7")
    shown = named(bar)
    assert shown[-1] == 7 and shown == list(range(shown[0], 8)) and len(shown) > 1
    assert arrows(bar) == (True, True, True, True)
    while bar.scroll(-1):
        pass
    assert 7 not in named(bar)
    bar.set_current("module_t7")  # the same one: the names stay where the user moved them
    assert 7 not in named(bar)
    bar.set_current("module_t9")
    assert named(bar)[-1] == 9 and bar.chip("module_t9").text() == "Panel 9" and bar.chip("module_t9").isChecked()
    bar.scroll(1)
    bar.set_current("module_t2")  # before those shown
    assert named(bar)[0] == 2


def test_the_open_tab_chosen_in_the_list_is_back_in_the_row(row):
    bar = row(420, [f"Panel {number}" for number in range(12)], current="module_t7")
    while bar.scroll(-1):
        pass
    assert 7 not in named(bar)
    menu = bar.more_menu()
    next(action for action in menu.actions() if action.objectName() == "action_duo_module_t7").trigger()
    assert named(bar)[-1] == 7 and bar.chip("module_t7").isChecked()


def test_the_names_moved_stay_while_agent_is_open_and_the_row_is_drawn_again(row):
    names = [f"Panel {number}" for number in range(12)]
    bar = row(420, names, current="module_t0")
    bar.scroll(1)
    bar.scroll(1)
    shown = named(bar)
    labels = {f"module_t{number}": (name, name) for number, name in enumerate(names)}
    labels["exploring"] = ("Explore + filter", "EXPLORING + FILTERING")
    bar.set_tabs(bar.sections(), labels, "agent", {}, "module_t0")
    assert named(bar) == shown and bar.chip("agent").isChecked()
    bar.set_counts({"module_t3": 2})
    assert named(bar)[0] == shown[0]


def test_the_row_has_no_arrows_while_every_tab_has_room(row):
    bar = row(900, ["One", "Two", "Three"], current="module_t2")
    assert arrows(bar)[0] is False and arrows(bar)[2] is False and not bar.scroll(1) and not bar.scroll(-1)
    around = narrowed(bar, 330)
    assert around.isVisible() and arrows(bar)[0] and bar.overflow() and bar.chip("module_t2").isVisible()
    bar.scroll(-1)
    around.resize(900, bar.height())
    bar.setGeometry(0, 0, 900, bar.height())
    settled()
    assert named(bar) == [0, 1, 2] and not arrows(bar)[0] and bar.overflow() == []


def test_the_wheel_moves_the_names_one_notch_one_name(row):
    bar = row(420, [f"Panel {number}" for number in range(12)], current="module_t0")
    down = Wheel(-120)
    bar.wheelEvent(down)
    assert down.taken and named(bar)[0] == 1
    for _event in range(3):  # a touchpad: a notch in several events
        bar.wheelEvent(Wheel(-40))
    assert named(bar)[0] == 2
    bar.wheelEvent(Wheel(-60))
    bar.wheelEvent(Wheel(120))  # turned back: what was left of the other way is forgotten
    assert named(bar)[0] == 1
    up = Wheel(240)
    bar.wheelEvent(up)
    assert up.taken and named(bar)[0] == 0  # at the end: taken, the panels under the row do not move


def test_a_narrow_dock_keeps_the_open_name_whole_rather_than_two_arrows(row):
    """The arrows cost nothing of what the row shows: without room for them, it is as before, the list has the
    others, and the wheel is left to what is under the row."""
    bar = row(420, ["Day visit", "Services and places", "Around the stop"], current="module_t0")
    around = narrowed(bar, bar.minimumSizeHint().width())
    assert named(bar) == [0] and arrows(bar)[0] is False and arrows(bar)[2] is False
    assert not bar.scroll(1) and not bar.scroll(-1) and named(bar) == [0]
    assert bar.overflow()[-2:] == ["module_t1", "module_t2"]
    assert max(bar.chip(key).geometry().right() for key in seen(bar)) < bar._more.geometry().x() < around.width()


LONG = ["Day visit", "Services and places around", "A", "Places to see in the old town of the city", "Roads", "Museums",
        "Parks & gardens", "X", "Bus stops", "Shops", "Rivers and lakes of the region", "Z"]
OPEN = (("module_t0", ""), ("module_t5", ""), ("module_t11", ""), ("module_t3", ""), ("exploring", ""),
        ("agent", "module_t5"), ("agent", "exploring"), ("exporting", "module_t7"), ("configuration", "module_t9"),
        (None, "module_t4"), (None, ""))


def wrong(bar):
    """What a row whose names move must never show, whatever its width and wherever they were moved to. Without the
    arrows the row is the one of before, the list has the others: only that nothing moves is looked at."""
    back, forth = bar._steps
    if back.isVisible() != forth.isVisible():
        return ["one arrow without the other"]
    if not back.isVisible():
        return ["moved without the arrows"] if bar.scroll(1) or bar.scroll(-1) else []
    found = []
    boxes = [(key, bar.chip(key).geometry()) for key in seen(bar)]
    boxes += [(button.objectName(), button.geometry()) for button in (back, forth, bar._more, bar._create)
              if button.isVisible()]
    boxes.sort(key=lambda box: box[1].x())
    found += [f"{left} over {right}" for (left, one), (right, other) in zip(boxes, boxes[1:]) if one.right() >= other.x()]
    if boxes[-1][1].right() >= bar.width():
        found.append(f"{boxes[-1][0]} out of the row")
    shown = named(bar)
    if not shown:
        return found + ["arrows and no name"]
    if shown != list(range(shown[0], shown[-1] + 1)):
        found.append(f"a hole in {shown}")
    if not bar.chip("exploring").isVisible():
        found.append("the duo of FilterMate left for the arrows")
    if back.isEnabled() != (shown[0] != 0) or forth.isEnabled() != (shown[-1] != len(LONG) - 1):
        found.append(f"arrows {arrows(bar)} with {shown}")
    return found


@pytest.mark.parametrize("halved", [False, True])
@pytest.mark.parametrize("below", [False, True])
def test_whatever_the_width_the_names_moved_leave_the_row_whole(row, halved, below):
    """2026-12-18, from a review: every width of the dock, each section open in turn, the names moved from one end to
    the other. Nothing over anything, no hole, the duo of FilterMate there, and the open tab not cut for two arrows."""
    if below and not halved:
        return  # the row of the lower half is there when each half is chosen separately
    situations = [one for one in OPEN if not below or one[0] not in ("agent", "exporting", "configuration")]
    bar, bad, moved = row(700, LONG, below=below, halved=halved), [], 0
    around = narrowed(bar, 700)
    labels = {key: bar._names[key] for key in bar.sections() if key in bar._names}
    for width in range(200, 701, 20):
        around.resize(width, bar.height())
        bar.setGeometry(0, 0, width, bar.height())
        for current, resting in situations:
            bar.set_tabs(bar.sections(), labels, None, {})
            bar.set_tabs(bar.sections(), labels, current, {"module_t5": 2, "module_t11": 1}, resting, halved=halved)
            settled()
            found = wrong(bar)
            custom = current if current and current.startswith("module_") else None
            if custom and not bar.chip(custom).isVisible():
                found.append("the open tab is not in the row")
            if custom and bar._steps[0].isVisible() and bar.chip(custom).text() != labels[custom][0]:
                found.append(f"the open tab cut for the arrows: {bar.chip(custom).text()}")
            for step in (1, -1):
                turns = 0
                while bar.scroll(step):
                    turns, moved = turns + 1, moved + 1
                    settled()
                    found += ["moved: " + one for one in wrong(bar)]
                    if turns > len(LONG):
                        found.append("the names never reach the end")
                        break
            if custom and bar._steps[0].isVisible() and named(bar)[:1] != [0]:
                found.append(f"not back at the first name: {named(bar)}")
            if found:
                bad.append((width, current, resting, sorted(set(found))[:4]))
    assert not bad, bad
    assert moved > 100  # the arrows were there in most widths


def test_a_tab_dropped_after_the_last_name_shown_goes_after_that_one(row):
    bar = row(520, [f"Panel {number}" for number in range(12)], current="module_t7")
    shown, asked = named(bar), []
    assert shown[0] > 0 and shown[-1] < 11 and len(shown) > 2  # names left out on both sides
    bar.reordered.connect(asked.append)
    bar.drop(f"module_t{shown[0]}", bar.chip(f"module_t{shown[-1]}").geometry().right() + 3, bar)
    assert asked == [[f"module_t{shown[0]}", shown[-1]]]  # after the last one shown, the first one out of the count
    bar.drop(f"module_t{shown[-1]}", bar.chip("exploring").geometry().right() + 2, bar)
    assert asked[1:] == [[f"module_t{shown[-1]}", shown[0]]]  # before the first one shown, after those left out
    bar.drop(f"module_t{shown[0]}", bar._steps[0].geometry().center().x(), bar)  # on « ‹ »
    assert asked[2:] == [[f"module_t{shown[0]}", shown[-1]]]


def test_the_row_of_the_lower_half_moves_its_names_too(row):
    bar = row(300, [f"Panel {number}" for number in range(8)], current="module_t0", halved=True, below=True)
    assert arrows(bar) == (True, False, True, True) and bar._more.isVisible()
    assert bar.scroll(1) and named(bar)[0] == 1
    assert bar._steps[1].geometry().right() < bar._more.geometry().x() <= bar.width() - bar._more.width()


@pytest.mark.parametrize("window", [False, True])
def test_many_panels_in_a_narrow_dock_are_icons_the_arrows_all_reach(row, window):
    """21/12/2026: a closed tab is a square, far more of them have room. At each width the closed tabs are their icon,
    the open one is named, nothing is over anything, and the arrows reach every tab, without a hole."""
    module, count = importlib.import_module(PKG + ".ui.widgets.duo_tabs"), 30
    bar = row(700, [f"Panel {number}" for number in range(count)], current="module_t17")
    around = narrowed(bar, 700)
    if window:
        bar.set_window(False, lambda: None)
    button = bar.findChild(QtWidgets.QPushButton, "pushButton_duo_window")
    bad, stepped = [], 0

    def check(width):
        found = []
        for key in seen(bar):
            chip = bar.chip(key)
            if key.startswith("module_t") and key != "module_t17" and (chip.text() or chip.width() != module.SQUARE):
                found.append(f"{key} not a square")
        if bar.chip("module_t17").isVisible() and not bar.chip("module_t17").text():
            found.append("the open tab without its name")
        buttons = [bar._more, bar._create] + [one for one in bar._steps + [button] if one.isVisible()]
        boxes = sorted([(key, bar.chip(key).geometry()) for key in seen(bar)]
                       + [(one.objectName(), one.geometry()) for one in buttons], key=lambda box: box[1].x())
        if any(left.right() >= right.x() for (_one, left), (_other, right) in zip(boxes, boxes[1:])) \
                or boxes[-1][1].right() >= width:
            found.append("over: " + " ".join(f"{name}:{box.x()}+{box.width()}" for name, box in boxes))
        shown = named(bar)  # without the arrows: the open tab, then the first ones, as before
        if bar._steps[0].isVisible() and (not shown or shown != list(range(shown[0], shown[-1] + 1))):
            found.append(f"a hole in {shown}")
        if not set(bar._names) <= set(seen(bar)) | set(bar.overflow()):
            found.append("a tab neither in the row nor in the list")
        return found
    for width in range(bar.minimumSizeHint().width(), 701, 25):  # the dock is never narrower
        around.resize(width, bar.height())
        bar.setGeometry(0, 0, width, bar.height())
        bar.set_current("module_t1")
        bar.set_current("module_t17")  # the names where the row puts them for the tab that opens
        settled()
        bad += [(width, one) for one in check(width)]
        if not arrows(bar)[0]:
            continue
        stepped += 1
        reached = set(named(bar))
        for step in (1, -1):
            turns = 0
            while bar.scroll(step) and turns <= count:
                turns += 1
                settled()
                reached |= set(named(bar))
                bad += [(width, "moved: " + one) for one in check(width)]
        if reached != set(range(count)):
            bad.append((width, f"never reached: {sorted(set(range(count)) - reached)}"))
    assert stepped > 5 and not bad, (stepped, bad[:6])


def test_the_list_says_whether_the_two_halves_are_chosen_separately_and_changes_it(row):
    """Simon, 18/12/2026: « Choose the upper and the lower panels separately », checked with the two rows; it only
    parts the halves or puts them together again, the chain of the splitter links."""
    bar, asked, apart = row(360, ["One"]), [], [None]

    def entry():
        return next((action for action in bar.more_menu().actions() if action.objectName() == "action_duo_chain"), None)
    assert entry() is None  # no dock around it
    bar.set_chain(lambda: apart[0], asked.append)
    assert entry() is None  # nothing to part
    apart[0] = False
    assert entry().text() == "Choose the upper and the lower panels separately" and not entry().isChecked()
    entry().trigger()
    apart[0] = True
    assert entry().isChecked()
    entry().trigger()
    assert asked == [True, False]  # parted, then together again


# --- the line of a half -------------------------------------------------------------------------------------------

@pytest.fixture
def line():
    made = importlib.import_module(PKG + ".ui.widgets.half_header").HalfHeader()
    made.resize(320, made.height())
    made.show()
    yield made
    made.close()
    made.deleteLater()


def test_a_half_folds_while_the_other_one_is_open_and_always_opens_again(line):
    asked = []
    line.fold_asked.connect(lambda: asked.append(True))
    line.set_section("module_m1", "Places", True, True, False)
    assert line.title.text() == "Places" and line.fold_button.isVisible() and line.menu_button.isVisible()
    assert "Places" in line.fold_button.accessibleName() and "Places" in line.menu_button.accessibleName()
    line.fold_button.click()
    line.set_section("module_m1", "Places", True, False, False)  # alone: there would be nothing left
    assert not line.fold_button.isVisible()
    line.set_section("module_m1", "Places", False, False, False)
    assert line.fold_button.isVisible() and asked == [True]


def test_agent_has_its_name_and_the_label_of_its_requests_and_no_button(line):
    """Asked on 21/12/2026: AGENT is always on the whole dock; its line keeps the title and where its requests go. A
    right click on the line opens the menu of the section, as the right click on its button of the row."""
    asked = []
    line.menu_asked.connect(asked.append)
    line.set_section("agent", "AGENT", True, True, False)
    trailer = QtWidgets.QLabel("Claude Sonnet", line)
    line.row.insertWidget(1, trailer)
    trailer.show()
    assert line.title.text() == "AGENT" and trailer.isVisible()
    assert [button for button in line.findChildren(QtWidgets.QPushButton) if not button.isHidden()] == []
    assert not hasattr(line, "agent_asked") and not hasattr(line, "set_agent_place")
    line.customContextMenuRequested.emit(QtCore.QPoint(3, 3))
    assert len(asked) == 1
    line.set_section("exploring", "EXPLORING", True, True, False)  # the others keep their menu and their arrow
    assert line.menu_button.isVisible() and line.fold_button.isVisible()


# --- the band of criteria -----------------------------------------------------------------------------------------

@pytest.fixture
def band():
    made = importlib.import_module(PKG + ".ui.widgets.criteria_band").CriteriaBand()
    made.resize(320, 60)
    made.show()
    settled()
    yield made
    made.close()
    made.deleteLater()


def crosses(band):
    return [chip for chip in band._chips if chip.isVisible()]


def test_under_a_panel_the_band_says_what_filtering_keeps(band):
    """« utiliser version simplifiée » (18/12/2026): « → 484 matching » after the figures, as the band of EXPLORING,
    what each layer would show in its tooltip."""
    band.say([("m1", "w1", "cafe", "")], "29 of 48 shops chosen")
    assert band.matching.isHidden() and band.arrow.isHidden()
    band.set_matching("484 matching", "trees: 48 → 12")
    settled()
    assert band.matching.isVisible() and band.arrow.isVisible() and band.matching.text() == "484 matching"
    assert band.arrow.toolTip() == band.matching.toolTip() == "trees: 48 → 12"
    assert band.matching.geometry().left() > band.arrow.geometry().left() >= band.figures.geometry().left()
    band.set_matching("")
    assert band.matching.isHidden() and band.arrow.isHidden() and band.matching.toolTip() == ""


def test_nothing_matching_without_a_distance_offers_the_one_to_try(band):
    """Points chosen, buildings to filter, at 0 m: « → 0 matching », and Filter emptied the layers without a word
    (20/12/2026). The distance the data suggest is a link after the number."""
    tried = []
    band.tried.connect(tried.append)
    band.say([("m1", "w1", "restaurant", "")], "30 of 272 amenities chosen")
    band.set_matching("0 matching", "roads: 120 → 0", 150)
    settled()
    assert band.nearer.isVisible() and band.nearer.text() == "try 150 m"
    assert "150 m" in band.nearer.toolTip() and band.nearer.accessibleName() == band.nearer.toolTip()
    assert band.nearer.geometry().left() > band.matching.geometry().left()
    band.nearer.click()
    assert tried == [150.0]
    band.set_matching("362 matching", "roads: 120 → 115")
    settled()
    assert band.nearer.isHidden(), "something matches: nothing to try"
    band.set_matching("0 matching", "", 150)
    band.set_matching("")
    assert band.nearer.isHidden() and band.matching.isHidden()
    band.nearer.click()
    assert tried == [150.0], "hidden, it tries nothing"


def test_a_sentence_without_room_ends_with_three_dots_and_stays_whole(band):
    long = "29 of 48 shops chosen · 12 of 48 trees chosen · 3 of 9 roads chosen"
    band.say([("m1", "w1", "cafe", "")], long)
    band.set_matching("29 matching")
    band.resize(240, band.height())
    settled()
    assert band.figures.text() == long and band.figures.toolTip() == long
    assert band.figures.width() < band.figures.fontMetrics().horizontalAdvance(long)
    assert not band.grab().isNull()  # drawn cut, without an error of the style


def test_a_sentence_short_of_room_drops_its_total_before_its_words(band):
    """« 29 shops chosen » rather than « 29 of 48 sh… » at 306 px with « + 1 layer → 29 matching » (20/12/2026)."""
    words = _words()
    said = words.told(words.CHOSEN, [words.Counted("L", "shops", "29", "48"), words.Counted("T", "trees", "24", "48")])
    band.say([("module_m1", "m1.w1", "cafe")], said)
    band.set_matching("29 matching")
    band.resize(600, band.height())
    settled()
    assert band.figures.text() == "29 of 48 shops chosen" and band.figures.shown() == band.figures.text()
    room = band.figures.fontMetrics().horizontalAdvance("29 shops chosen") + 4
    band.resize(band.width() - band.figures.width() + room, band.height())
    settled()
    assert band.figures.width() < band.figures.fontMetrics().horizontalAdvance("29 of 48 shops chosen")
    assert band.figures.shown() == "29 shops chosen" and band.figures.text() == "29 of 48 shops chosen"
    assert band.figures.toolTip() == "29 of 48 shops chosen · 24 of 48 trees"
    assert not band.grab().isNull()
    room = band.figures.fontMetrics().horizontalAdvance("29 shops") + 4
    band.resize(band.width() - band.figures.width() + room, band.height())
    settled()
    assert band.figures.shown() == "29 shops", "narrower: the sign and the colour say the state"


def test_the_band_of_the_panels_says_the_numbers_of_filtering_for_a_choice_of_its_layer(band):
    """``DuoView._say_criteria``: « → N matching » once the panel chose, for the source layer it counts only."""
    import types
    duo_view = importlib.import_module(PKG + ".ui.layout.duo_view")
    words = importlib.import_module(PKG + ".core.modules.band_words")
    asked = []

    def matching(layer_ids):
        asked.append(list(layer_ids))
        return ("12 matching", "trees: 48 → 12") if "shops" in layer_ids else ("", "")
    counted = [words.Counted("shops", "shops", "29", "48")]
    criteria = types.SimpleNamespace(figures=lambda keys: words.told(words.CHOSEN, counted), is_busy=lambda: False,
                                     title=lambda key: key)
    view = types.SimpleNamespace(band=band, criteria=criteria, _said_by_band=lambda listed: ["m1"],
                                 under_agent=lambda: False, _sections=types.
                                 SimpleNamespace(_dock=types.SimpleNamespace(_fm_native=types.SimpleNamespace(
                                     matching=matching))))
    chosen = {"m1": [types.SimpleNamespace(row_id="w1", text="cafe")]}
    duo_view.DuoView._say_criteria(view, [], chosen)
    settled()
    assert band.matching.isVisible() and band.matching.text() == "12 matching" and asked == [["shops"]]
    counted[:] = [words.Counted("roads", "roads", "3", "9")]  # another layer counted: not the numbers of this one
    duo_view.DuoView._say_criteria(view, [], chosen)
    assert band.matching.isHidden()
    counted[:] = [words.Counted("shops", "shops", "29", "48")]
    duo_view.DuoView._say_criteria(view, [], {})  # nothing chosen in the panels: nothing asked
    assert band.matching.isHidden() and len(asked) == 2


def test_nothing_chosen_is_said_in_words(band):
    assert band.say([], "")
    assert band.figures.isVisible() and band.figures.text() and not band._clear.isVisible() and crosses(band) == []


def test_each_criterion_has_its_cross(band):
    taken = []
    band.resize(900, 60)  # whatever the font of the platform, both have room
    settled()
    band.dropped.connect(lambda *where: taken.append(where))
    assert band.say([("module_m1", "m1.w1", "cafe, bar"), ("module_m2", "m2.w1", "Stars ≥ 4")], "Selected: 36 places")
    assert band._clear.isVisible() and band.figures.text() == "Selected: 36 places"
    second = crosses(band)[1]
    assert second.text() == "Stars ≥ 4  ×" and "Stars ≥ 4" in second.accessibleName()
    second.click()
    assert taken == [("module_m2", "m2.w1")]


def test_the_criteria_without_room_are_counted_and_named(band):
    band.say([("module_m1", f"m1.w{number}", f"A criterion {number}") for number in range(9)], "")
    settled()
    inside = crosses(band)
    assert 1 <= len(inside) < 9 and band._more.isVisible() and band._more.text() == f"+{9 - len(inside)}"
    assert "A criterion 8" in band._more.toolTip()
    assert all(band.rect().contains(chip.geometry()) for chip in inside)
    assert band.rect().contains(band._clear.geometry())
    band.resize(1600, 60)
    settled()
    assert len(crosses(band)) == 9 and not band._more.isVisible()


def test_the_same_words_are_not_drawn_again(band):
    said = [("module_m1", "m1.w1", "cafe")]
    band.say(said, "Selected: 12 places")
    chip = crosses(band)[0]
    assert not band.say(list(said), "Selected: 12 places")
    assert not band.say(said, "Selected: 14 places"), "only the figures changed: the same height"
    assert crosses(band)[0] is chip and band.figures.text() == "Selected: 14 places"
    height = band.height()
    assert not band.say(said, "") and not band.say([], ""), "the first choice moves nothing under the pointer"
    assert band.height() == height and band._none.isVisibleTo(band)
    assert band.figures.text() == "Nothing chosen: everything is shown"


def test_a_running_filter_holds_the_crosses(band):
    said = [("module_m1", "m1.w1", "cafe")]
    band.say(said, "", busy=True)
    assert not crosses(band)[0].isEnabled() and not band._clear.isEnabled()
    band.say(said, "")
    assert crosses(band)[0].isEnabled() and band._clear.isEnabled()


def test_an_ampersand_of_a_criterion_is_shown(band):
    band.say([("module_m1", "m1.w1", "R&D")], "")
    assert crosses(band)[0].text() == "R&&D  ×"


def _words():
    return importlib.import_module(PKG + ".core.modules.band_words")


def test_the_band_says_what_is_chosen_then_what_is_kept_in_a_sentence(band):
    """Chosen by the user on 18/12/2026: « N of M », a verb for each state."""
    words, said = _words(), [("module_m1", "m1.w1", "cafe")]
    band.say(said, words.told(words.CHOSEN, [words.Counted("L", "places", "24", "48")]))
    assert band.figures.text() == "24 of 48 places chosen" and band.figures.toolTip() == band.figures.text()
    band.say(said, words.told(words.KEPT, [words.Counted("L", "places", "57", "300"), words.Counted("T", "trees", "46")]))
    assert band.figures.text() == "57 of 300 places kept" and band.figures.toolTip() == "57 of 300 places kept · 46 trees"
    band.say([], words.Said())
    assert band.figures.text() == "Nothing chosen: everything is shown"


def test_every_sentence_of_the_band_is_in_the_catalogues():
    """The sentences are translated one by one in ui/widgets/criteria_band.py: none of band_words.py is left out."""
    module, asked = importlib.import_module(PKG + ".ui.widgets.criteria_band"), []
    words = list(_words().WORDS.values())  # « {count} {layer} » too: some languages name the layer first
    kept = module._tr
    try:
        module._tr = lambda text: asked.append(text) or text
        assert [module._words(text) for text in words] == words
    finally:
        module._tr = kept
    assert set(words) <= set(asked)


def test_the_link_of_the_band_clears_the_choices_then_removes_the_filter(band):
    """« Clear » while the choices wait for Filter, « Unfilter » once the layers are filtered."""
    words, said, asked = _words(), [("module_m1", "m1.w1", "cafe")], []
    band.cleared.connect(lambda: asked.append("clear"))
    band.set_unfilter(lambda: asked.append("unfilter"))
    band.say(said, words.told(words.CHOSEN, [words.Counted("L", "places", "24", "48")]))
    chip = crosses(band)[0]
    assert band._clear.text() == "Clear" and not band.filtered
    band._clear.click()
    band.say(said, words.told(words.KEPT, [words.Counted("L", "places", "24", "48")], filtered=True))
    assert band._clear.text() == "Unfilter" and band.filtered and "filter of the layers" in band._clear.toolTip()
    assert crosses(band)[0] is chip, "the same criteria are not drawn again for another link"
    band._clear.click()
    assert asked == ["clear", "unfilter"]
    band.say(said, words.told(words.CHOSEN, [words.Counted("L", "places", "24", "48")]))
    assert band._clear.text() == "Clear"
    band.say(said, words.told(words.CHOSEN, [words.Counted("L", "places", "12", "24")], filtered=True))
    assert band._clear.text() == "Unfilter", "a choice that waits over a filter: the link removes the filter"


def test_the_link_to_the_other_layers_is_said_in_english_when_its_translation_lost_its_field(monkeypatch):
    module = importlib.import_module(PKG + ".ui.widgets.criteria_band")
    monkeypatch.setattr(module, "_tr", lambda text: text.replace("{count}", "{nombre}"))
    assert module.others_text(3) == "+ 3 layers" and module.others_text(1) == "+ 1 layer"


def test_the_band_writes_its_first_layer_the_others_behind_a_link(band):
    """« + N layers » (chosen by the user on 18/12/2026): the first layer in full, the list on a click, a cross on each
    layer filtered, that unfilters it alone."""
    words, asked = _words(), []
    band.resize(600, 60)
    band.set_unfilter(lambda: asked.append("all"), asked.append)
    layers = [words.Counted("L", "places", "57", "300", held=True), words.Counted("T", "trees", "46", "800"),
              words.Counted("V", "visits", "9", "90", held=True)]
    band.say([], words.told(words.KEPT, layers, filtered=True))
    settled()
    assert band.figures.text() == "57 of 300 places kept" and band.others.isVisible()
    assert band.others.text() == "+ 2 layers" and "46 of 800 trees" in band.figures.toolTip()
    band.others.click()
    settled()
    menu = band._layers_menu
    lines = [action.defaultWidget() for action in menu.actions()]
    texts = [line.findChild(QtWidgets.QLabel).text() for line in lines]
    assert texts == ["57 of 300 places kept", "46 of 800 trees", "9 of 90 visits kept"], "kept: the layers it holds"
    assert [action.text() for action in menu.actions()] == texts, "what a screen reader says of each line"
    crossed = [line.findChild(QtWidgets.QToolButton) for line in lines]
    assert [cross is not None for cross in crossed] == [True, False, True], "a cross on each layer it can unfilter"
    assert lines[0].focusProxy() is crossed[0], "the arrows of the menu reach the cross"
    crossed[2].click()
    assert asked == ["V"] and not menu.isVisible()
    band.others.click()
    assert band._layers_menu is menu, "the click that closed the list does not open it again"
    band._menu_closed_at = 0.0
    band.others.click()
    settled()
    assert band._layers_menu is not menu and band._layers_menu.isVisible()
    band.say([], words.told(words.KEPT, layers[1:], filtered=True))
    assert not band._layers_menu.isVisible(), "what it listed changed: the list goes"
    band.say([], words.told(words.KEPT, layers[:2], filtered=True))
    assert band.others.text() == "+ 1 layer"
    band.say([], words.told(words.KEPT, layers[:1], filtered=True))
    assert band.others.isHidden() and band.figures.text() == "57 of 300 places kept"
    band.say([], words.told(words.KEPT, layers, filtered=True), busy=True)
    assert not band.others.isEnabled()


def test_a_filter_with_no_choice_left_is_removed_from_the_band(band):
    words, asked = _words(), []
    band.set_unfilter(lambda: asked.append("unfilter"))
    band.say([], words.told(words.KEPT, [words.Counted("L", "places", "57", "300")], filtered=True))
    assert band._clear.isVisible() and band._clear.text() == "Unfilter" and not band._none.isVisible()
    band._clear.click()
    assert asked == ["unfilter"]
    band.set_unfilter(None)
    band._clear.click()  # no controller of panels: nothing is asked, nothing is cleared
    assert asked == ["unfilter"]
    band.say([], words.told(words.KEPT, [], filtered=True))
    assert band._clear.isVisible() and band.figures.text() == "", \
        "a point cloud filtered: no number, the link, and not « everything is shown »"
    band.say([], words.Said())
    assert not band._clear.isVisible() and band._none.isVisible()
    assert band.figures.text() == "Nothing chosen: everything is shown"


def test_the_band_takes_three_aspects_and_a_sign_beside_the_colour(band, monkeypatch):
    """Chosen by the user on 18/12/2026: the selection colour of the project while a choice waits, the blue of Filter
    once filtered, grey at rest; the sign of the selection, then the funnel: the colour is never alone."""
    drawn = []

    def icon(key, dark, color=None):  # QtSvg is not among the bindings of these tests
        drawn.append((key, color))
        pixmap = QtGui.QPixmap(16, 16)
        pixmap.fill(QtGui.QColor(color))
        return QtGui.QIcon(pixmap)
    monkeypatch.setattr(importlib.import_module(PKG + ".ui.styles.mockup_design"), "render_icon", icon)
    words, said = _words(), [("module_m1", "m1.w1", "cafe")]
    places = [words.Counted("L", "places", "24", "48")]
    assert band.state == "rest" and band.sign.isHidden()
    band.selection = lambda: QtGui.QColor("#ff00ff")
    band.say(said, words.told(words.CHOSEN, places, waiting=True))
    assert band.state == "chosen" and not band.sign.isHidden() and not band.sign.pixmap().isNull()
    assert "#ff00ff" in band.styleSheet(), "the edge in the selection colour of the project"
    band.selection = lambda: QtGui.QColor("#00c0ff")
    band.say(said, words.told(words.CHOSEN, places, waiting=True))
    assert "#00c0ff" in band.styleSheet(), "a colour changed in the project is read again, the rest unchanged"
    band.say(said, words.told(words.KEPT, places, filtered=True))
    assert band.state == "kept" and band.styleSheet() == "" and not band.sign.isHidden()
    band.say([], words.Said())
    assert band.state == "rest" and band.sign.isHidden()
    assert [key for key, _color in drawn] == ["select", "select", "filter"], drawn
    band.say(said, words.told("", [], waiting=True))
    assert band.state == "chosen" and band.sign.isHidden(), "a choice on a raster: no sentence, no sign alone"


def test_the_sign_stands_out_on_a_light_panel_and_on_a_dark_one():
    module = importlib.import_module(PKG + ".ui.widgets.criteria_band")
    yellow, white, black = QtGui.QColor("#ffff00"), QtGui.QColor("#f3f3f3"), QtGui.QColor("#2b2b2b")
    sheet, sign = module.chosen_look(yellow, white, dark=False)
    assert module._light(sign) < 0.55 and "border-left: 4px solid #e6e600" in sheet, "the yellow of QGIS, seen"
    _sheet, sign = module.chosen_look(QtGui.QColor("#202080"), black, dark=True)
    assert module._light(sign) >= 0.4
    for selection, ground, dark in (("#ffffff", white, False), ("#000000", black, True), ("#ff00ff", white, False)):
        sheet, sign = module.chosen_look(QtGui.QColor(selection), ground, dark)
        edge = QtGui.QColor(sheet.split("border-left: 4px solid ")[1][:7])
        tint = QtGui.QColor(sheet.split("background-color: ")[1][:7])
        assert abs(module._light(edge) - module._light(ground)) >= 0.12, (selection, edge.name())
        assert abs(module._light(sign) - module._light(tint)) >= 0.4, (selection, sign.name(), tint.name())
    _sheet, sign = module.chosen_look(QtGui.QColor(255, 255, 0, 0), white, dark=False)
    assert sign.alpha() == 255, "a transparent selection colour: drawn opaque"


# --- the main button of the bar -----------------------------------------------------------------------------------

def test_the_band_tells_the_head_of_its_block_what_to_make_of_it(band):
    """23/12/2026, the panels window: shown while it has something of its own to say or to set, else the title of its
    block alone, with « filtered by … » beside it when other blocks alone filtered its layers."""
    words = importlib.import_module(PKG + ".core.modules.band_words")
    assert band.head() == (words.QUIET, "", "")  # never said
    band.say([], words.Said())
    assert band.head() == (words.QUIET, "", "")
    band.say([("module_m1", "w1", "Type = road", "")], words.Said())
    assert band.head() == (words.SHOWN, "", "")
    theirs = words.told(words.KEPT, [words.Counted("L", "places", "12", "48", by=("Filters", "Mixed"), held=True)],
                        filtered=True, theirs=True)
    band.say([], theirs)
    assert band.head() == (words.THEIRS, "filtered by « Filters, Mixed »",
                           "12 of 48 places kept by « Filters, Mixed »")
    band.say([], words.told(words.KEPT, [words.Counted("L", "places", "12", "48", held=True)], filtered=True))
    assert band.head() == (words.SHOWN, "", "")  # its own filter
    band.say([], "A plain text")
    assert band.head() == (words.SHOWN, "", "")
    band.say([], words.Said())
    row = dict(id="m1.w9", kind="cross", settings=dict(geometric_predicates=["intersects"], buffer_value=0.0))
    band.set_relation(("module_m1", row), lambda *args: True)
    assert band.holds_relation() and band.head() == (words.SHOWN, "", "")  # its relation is set there, at rest too
    band.set_relation(None)
    assert band.head() == (words.QUIET, "", "")


@pytest.fixture
def bar(monkeypatch):
    """The dock as the main button reads it: its bar with the six buttons, what is open, where the bar is."""
    module = importlib.import_module(PKG + ".ui.layout.main_action")
    monkeypatch.setattr(importlib.import_module(PKG + ".ui.layout.action_bar_manager"), "QtWidgets", QtWidgets)
    order = importlib.import_module(PKG + ".ui.layout.section_bars").ACTION_ORDER
    dock = QtWidgets.QWidget()
    dock.frame_actions = QtWidgets.QFrame(dock)
    layout = QtWidgets.QHBoxLayout(dock.frame_actions)
    for name in order:
        button = QtWidgets.QPushButton(dock.frame_actions)
        button.setObjectName(name)
        setattr(dock, name, button)
        layout.addWidget(button)
    opened = {"below": "filtering", "agent": False}
    dock._fm_sections = types.SimpleNamespace(view=types.SimpleNamespace(on=True), bottom_key=lambda: opened["below"],
                                              _open_in_stack=lambda key: opened["agent"])
    place = {"at": "top"}
    manager = types.SimpleNamespace(dockwidget=dock, get_position=lambda: place["at"], _get_button_height=lambda: 30,
                                    _get_icon_size=lambda: 18)
    manager.main = module.MainAction(manager)
    nothing_to_filter = module.nothing_to_filter
    # The layers of the project are not those of whatever test ran before
    monkeypatch.setattr(module, "nothing_to_filter", lambda: False)
    yield types.SimpleNamespace(dock=dock, main=manager.main, opened=opened, place=place, module=module, order=order,
                                layout=layout, nothing_to_filter=nothing_to_filter)
    dock.deleteLater()


def names(layout):
    widgets = [layout.itemAt(index).widget() for index in range(layout.count())]
    return [widget.objectName() for widget in widgets if widget is not None]


def test_filter_is_written_at_the_left_and_export_takes_its_place(bar):
    filtering, export = bar.dock.pushButton_action_filter, bar.dock.pushButton_action_export
    bar.main.sync()
    assert filtering.text() == "Filter" and filtering.width() >= bar.module.LEAST_WIDTH and export.width() == 0
    assert names(bar.layout)[0] == "pushButton_action_filter" and names(bar.layout)[2:6] == list(bar.module.BESIDE)
    assert not export.isHidden(), "hidden, a button says that its section is turned off"
    bar.opened["below"] = "exporting"
    bar.main.sync()
    assert export.text() == "Export" and export.width() >= bar.module.LEAST_WIDTH
    assert filtering.width() == 0 and filtering.text() == ""
    bar.opened["agent"] = True  # AGENT open over it: its requests are not exports
    bar.main.sync()
    assert filtering.text() == "Filter"


def test_export_is_written_without_its_colour_while_there_is_nothing_to_export(bar):
    """« No layer to export » over a blue Export (audit of 23/12/2026, A13): it can still be clicked."""
    export, band = bar.dock.pushButton_action_export, types.SimpleNamespace(empty=True)
    bar.dock._fm_sections.view.export_band = band
    bar.main.sync()
    assert bar.dock.pushButton_action_filter.property("fm_main") == "on"  # Filter knows nothing of that band
    bar.opened["below"] = "exporting"
    bar.main.sync()
    assert export.property("fm_main") == "idle" and export.text() == "Export" and export.isEnabled()
    width = export.width()
    band.empty = False
    bar.main.sync()
    assert export.property("fm_main") == "on" and export.width() == width


def test_filter_is_written_without_its_colour_while_the_project_has_nothing_to_filter(bar, monkeypatch):
    """A blue Filter over an empty project (audit of 23/12/2026, seen again on 25/12): it can still be clicked."""
    filtering, export = bar.dock.pushButton_action_filter, bar.dock.pushButton_action_export
    bare = [True]
    monkeypatch.setattr(bar.module, "nothing_to_filter", lambda: bare[0])
    bar.main.sync()
    assert filtering.property("fm_main") == "idle" and filtering.text() == "Filter" and filtering.isEnabled()
    bar.opened["below"] = "exporting"  # Export says what its own band says, not what Filter has to do
    bar.dock._fm_sections.view.export_band = types.SimpleNamespace(empty=False)
    bar.main.sync()
    assert export.property("fm_main") == "on" and filtering.property("fm_main") == "away"
    bar.opened["below"], bare[0] = "filtering", False  # a layer arrived
    bar.main.sync()
    assert filtering.property("fm_main") == "on"


@pytest.mark.parametrize("kinds, nothing", [
    ((), True), (("web",), True), (("vector",), False), (("web", "raster"), False), (("cloud",), False),
    (("tiles", "other"), True), (("web", "vector"), False)])
def test_what_a_project_has_to_filter(bar, monkeypatch, kinds, nothing):
    kind_of = importlib.import_module(PKG + ".filtermate_core.domain.layer_kind").LayerKind
    named = dict(web=kind_of.RASTER, raster=kind_of.RASTER, vector=kind_of.VECTOR, cloud=kind_of.POINT_CLOUD,
                 tiles=kind_of.VECTOR_TILE, other=kind_of.OTHER)
    capability = types.ModuleType(PKG + ".adapters.qgis.point_cloud_capability")
    capability.layer_kind_by_class = named.get
    capability.is_non_analysis_raster = lambda layer: layer == "web"
    for name in (".adapters", ".adapters.qgis"):
        if PKG + name not in sys.modules:
            package = types.ModuleType(PKG + name)
            package.__path__ = []
            monkeypatch.setitem(sys.modules, PKG + name, package)
    monkeypatch.setitem(sys.modules, capability.__name__, capability)
    core = types.ModuleType("qgis.core")
    project = types.SimpleNamespace(mapLayers=lambda: dict(enumerate(kinds)))
    core.QgsProject = types.SimpleNamespace(instance=lambda: project)
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    assert bar.nothing_to_filter() is nothing


@pytest.mark.parametrize("change", [lambda bar: bar.place.update(at="left"),
                                    lambda bar: setattr(bar.dock._fm_sections.view, "on", False)])
def test_a_vertical_bar_and_the_rails_have_the_icons_as_before(bar, change):
    bar.main.sync()
    change(bar)
    bar.main.sync()
    for name in bar.order:
        assert getattr(bar.dock, name).text() == ""
    assert bar.dock.pushButton_action_filter.width() == bar.dock.pushButton_action_export.width() == 30
    assert names(bar.layout) == [name for name in bar.order]
    assert not bar.module.has_main(bar.layout)


def test_a_bar_that_never_had_the_main_button_is_left_alone(bar):
    bar.dock._fm_sections.view.on = False
    button = bar.dock.pushButton_action_filter
    button.setText("as it was")
    bar.main.sync()
    assert button.text() == "as it was" and not bar.main._state


def test_a_filter_button_in_the_panel_of_filtering_is_not_the_main_one(bar):
    elsewhere = QtWidgets.QFrame(bar.dock)
    QtWidgets.QHBoxLayout(elsewhere).addWidget(bar.dock.pushButton_action_filter)
    bar.main.sync()
    assert bar.dock.pushButton_action_filter.text() == "" and bar.dock.pushButton_action_filter.width() == 30


def test_a_bar_built_again_on_another_side_has_its_gaps_back(bar):
    bar.layout.setSpacing(0)  # as the bar is after a turn on a side of the dock
    bar.main.sync()
    assert bar.layout.spacing() == bar.module.GAP
    bar.dock._fm_sections.view.on = False
    bar.main.sync()
    assert bar.layout.spacing() == 0, "the rails spread the buttons with the spacing they had"
    bar.dock._fm_sections.view.on = True
    bar.main.sync()
    assert bar.layout.spacing() == bar.module.GAP


def test_the_band_holds_the_relation_of_filtering_on_a_line_of_its_own(band):
    """A panel above FILTERING in the place of EXPLORING (asked on 18/12/2026): the relation and the distance of
    FILTERING in the band, as in the band of EXPLORING (ui/layout/native_filtering.py lends them by ``form``)."""
    assert band.say([], "")
    low = band.maximumHeight()
    relation = QtWidgets.QComboBox()
    band.form().addWidget(relation)
    band.set_joined(True)
    band.fit()
    assert band.is_joined() and not band._form.isHidden() and band.maximumHeight() > low
    assert band.say([], ""), "its new height is told at the next saying"
    assert not band.say([], ""), "once"
    band.set_joined(False)
    assert not band.is_joined() and band._form.isHidden() and band.maximumHeight() == low


# As the dock draws them (resources/styles/mockup.qss): an edge of 1 px and 4 px on the left, links of 20 px, fields of
# 33 px; the band takes its height from its fonts and its fields, never from what it says at the moment.
_DOCK_LOOK = """
QFrame#frame_criteria_band { border: 1px solid #888; border-left: 4px solid #888; border-radius: 4px; }
QPushButton[fm_criterion="true"] { border: 1px solid #888; padding: 0px 8px; min-height: 18px; max-height: 18px; }
QComboBox, QDoubleSpinBox { border: 1px solid #888; min-height: 23px; max-height: 23px; padding: 4px 8px; }
"""


def test_the_fields_of_filtering_stand_whole_in_the_band(band):
    """Seen on 22/12/2026 (QGIS 4, « Zone MRO: 1 », « + 15 layers »): the relation and the distance of FILTERING lent
    to the band of the panels were cut at their foot, the arrow down of the distance gone. Whole, with or without the
    link to the other layers, at the same height of the band either way."""
    words = _words()
    band.setStyleSheet(_DOCK_LOOK)
    band.resize(600, 60)
    relation, distance = QtWidgets.QComboBox(), QtWidgets.QDoubleSpinBox()
    relation.addItem("Intersect")
    band.form().addWidget(relation, 1)
    band.form().addWidget(distance)
    band.set_joined(True)
    band.fit()
    heights = []
    for layers in ([words.Counted("C", "cables", "32", "3935")],
                   [words.Counted("C", "cables", "32", "3935"), words.Counted("D", "ducts", "9", "90")]):
        band.say([("module_m1", "m1.w1", "Zone MRO: 1")], words.told(words.CHOSEN, layers))
        settled()
        assert band.others.isVisible() == (len(layers) > 1)
        edges = band.contentsRect()
        for field in (relation, distance):
            top = field.mapTo(band, QtCore.QPoint(0, 0)).y()
            assert field.height() >= field.minimumSizeHint().height(), (field, field.height(), layers)
            assert edges.top() <= top and top + field.height() <= edges.bottom() + 1, (field, top, edges, layers)
        heights.append(band.height())
    assert heights[0] == heights[1], "the link to the other layers moves nothing"


def test_the_band_of_a_duo_sets_the_relation_and_the_distance_of_its_spatial_filter(band, monkeypatch):
    """« intersect par défaut et buffer » (asked on 18/12/2026): the relation and the distance of the spatial filter of
    the duo on a line of the band, written as in its editor once the arrows are let go."""
    written = []
    row = {"id": "m2.w1", "kind": "spatial",
           "settings": {"geometric_predicates": ["Intersect", "Touch"], "buffer_value": 12.345}}
    assert band.say([], "")
    low = band.maximumHeight()
    band.set_relation(("module_m2", row), lambda *told: written.append(told))
    assert band.holds_relation() and not band._own.isHidden() and band.maximumHeight() > low
    assert band._predicate.currentData() == "Intersect" and band._use.isChecked()
    assert written == [] and not band._relation_timer.isActive(), "shown, not written"
    band._distance.setValue(40.0)
    assert band._relation_timer.isActive()
    band.flush()  # Filter clicked before the arrows are let go
    assert written == [("module_m2", "m2.w1", None, 40.0, True)], "the distance alone: its relations stay"
    assert not band._relation_timer.isActive()
    band.set_relation(("module_m2", row), lambda *told: written.append(told))  # filled again: nothing set yet
    band._predicate.setCurrentIndex(band._predicate.findData("Touch"))
    band._relation_timer.timeout.emit()  # the arrows let go
    assert written[-1] == ("module_m2", "m2.w1", "Touch", None, True), "the relation alone: its distance not rounded"
    band.set_relation(("module_m2", row), lambda *told: written.append(told))
    band._use.setChecked(False)  # turned off at once, nothing else written
    assert written[-1] == ("module_m2", "m2.w1", None, None, False)
    band.set_relation(("module_m2", row), lambda *told: False)  # refused: a filter running
    band._distance.setValue(80.0)
    band.flush()
    assert band._distance.value() == 12.35 and band._use.isChecked(), "refused: the band says the filter as it is"
    band.set_relation(("module_m2", dict(row, on=False)), lambda *told: written.append(told), offer=False)
    assert band.holds_relation() and not band._own.isHidden() and not band._use.isChecked(), "off: there at rest"
    band.set_joined(True)  # a panel above FILTERING: those of FILTERING instead
    assert band._own.isHidden() and band.holds_relation()
    band.set_joined(False)
    band.set_relation(None)
    assert not band.holds_relation() and band._form.isHidden() and band.maximumHeight() == low


def test_a_narrow_band_shows_the_relation_whole_and_the_distance_gives_way():
    """At 306 px under QGIS 4.4 a distance fixed at 112 px left 80 px to the relation: « nters… » (18/12/2026)."""
    module = importlib.import_module(PKG + ".ui.widgets.criteria_band")
    row = QtWidgets.QWidget()
    line = QtWidgets.QHBoxLayout(row)
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(6)
    font = QtGui.QFont(row.font())
    font.setPixelSize(10)  # the fonts of the machine aside: about those of the dock
    row.setFont(font)
    relation, distance = QtWidgets.QComboBox(row), QtWidgets.QDoubleSpinBox(row)
    relation.addItems(["Intersect", "Touch", "Are within"])
    distance.setDecimals(2)
    distance.setRange(-1_000_000, 1_000_000)
    distance.setSuffix(" m")
    distance.setFixedWidth(module.DISTANCE_FIELD)
    line.addWidget(QtWidgets.QLabel("Relation", row))
    line.addWidget(relation, 1)
    line.addWidget(QtWidgets.QLabel("at", row))
    line.addWidget(distance)
    module.fit_relation_row(relation, distance)
    whole = min(relation.minimumSizeHint().width(), module.RELATION_MOST)
    assert relation.minimumWidth() >= whole and distance.maximumWidth() == module.DISTANCE_FIELD
    assert distance.minimumWidth() < module.DISTANCE_FIELD
    least = row.minimumSizeHint().width()
    row.resize(least + 4, 30)
    row.show()
    settled()
    assert relation.width() >= whole, "its words whole"
    assert distance.minimumWidth() <= distance.width() < module.DISTANCE_FIELD, "the distance gave way"
    row.resize(least + 300, 30)
    settled()
    # wide: as before, its own width up to 112 px (159 px asked in the dock, for « -1000000.00 m »)
    assert distance.width() == min(module.DISTANCE_FIELD, distance.sizeHint().width()) > distance.minimumWidth()
    row.close()
    row.deleteLater()


def test_the_band_of_a_duo_proposes_a_spatial_filter_with_a_choice_never_at_rest(band):
    """« pour encart dans panel type exploring ou duo doit faire apparaître la proposition de filtre intersect par
    défaut et buffer » (asked on 18/12/2026), the band hidden at rest all the same: proposed with a choice, unchecked,
    made once checked with the relation and the distance set meanwhile."""
    written = []
    proposed = {"id": "", "kind": "spatial", "on": False, "tip": "Places around what is kept in Districts",
                "settings": {"geometric_predicates": ["Intersect"], "buffer_value": 50.0}}
    band.say([], "")
    low = band.maximumHeight()
    band.set_relation(("module_m2", proposed), lambda *told: written.append(told), offer=False)
    assert band._own.isHidden() and not band.holds_relation() and band.maximumHeight() == low, "at rest: nothing"
    band.set_relation(("module_m2", proposed), lambda *told: written.append(told), offer=True)
    assert not band._own.isHidden() and not band.holds_relation(), "with a choice: proposed, not holding"
    assert not band._use.isChecked() and band._predicate.currentData() == "Intersect" and band._distance.value() == 50.0
    # the box without a word says what ticking it does, then what the filter is (audit of 23/12/2026, B2)
    assert band._use.toolTip() == ("Checked: this spatial filter is on. Unchecked: it is off.\n"
                                   "Places around what is kept in Districts")
    assert band._predicate.toolTip() == "Places around what is kept in Districts" and band.maximumHeight() > low
    band._distance.setValue(120.0)
    assert not band._relation_timer.isActive() and written == [], "proposed: nothing written while unchecked"
    band._use.setChecked(True)
    assert written == [("module_m2", "", "Intersect", 120.0, True)], "checked: made with what was set"
    band.set_relation(("module_m2", proposed), lambda *told: False, offer=True)
    band._use.setChecked(True)
    assert not band._use.isChecked(), "not made (a filter running): unchecked again, nothing made on the next arrow"
    made = dict(proposed, id="m2.w4", on=True, settings={"geometric_predicates": ["Intersect"], "buffer_value": 120.0})
    band.set_relation(("module_m2", made), lambda *told: written.append(told), offer=False)
    assert band.holds_relation() and band._use.isChecked() and not band._own.isHidden(), "on: seen at rest too"
    band.set_relation(None)
    band.set_relation(("module_m2", proposed), lambda *told: written.append(told), offer=False)
    assert band._own.isHidden() and not band.holds_relation(), "proposed: with a choice only"


def test_the_plus_of_the_row_opens_the_menu_under_itself(row):
    bar, opened, pressed = row(500, ["Places"], current="module_t0"), [], []
    button = QtWidgets.QPushButton("+")
    button.clicked.connect(lambda: pressed.append(True))
    bar.set_creator(button, open_at=opened.append)
    bar._create.click()
    assert opened == [bar._create] and pressed == []
    button.setEnabled(False)  # a filter running, a project that cannot be written: nothing opens
    bar._create.click()
    assert opened == [bar._create]


# --- a double click renames (« Autour », PR 4 of the simplified creation, 22/12/2026) -----------------------------

def _clicked_twice(chip):
    """A double click as the mouse makes it: press, release, the second press (a double click), release."""
    held, none = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton
    place = chip.rect().center()
    for kind, buttons in ((QtCore.QEvent.Type.MouseButtonPress, held), (QtCore.QEvent.Type.MouseButtonRelease, none),
                          (QtCore.QEvent.Type.MouseButtonDblClick, held), (QtCore.QEvent.Type.MouseButtonRelease, none)):
        _APP.sendEvent(chip, QtGui.QMouseEvent(kind, QtCore.QPointF(place), QtCore.QPointF(chip.mapToGlobal(place)),
                                               QtCore.Qt.MouseButton.LeftButton, buttons,
                                               QtCore.Qt.KeyboardModifier.NoModifier))
    settled()


def test_a_double_click_on_the_tab_of_a_panel_asks_to_rename_it_and_is_no_second_click(row):
    """The first click opens the tab, as always; the second one is the double click, which asks the rename of the panel
    and does not click again (a second click on an open chip of a rail folds it)."""
    bar = row(600, ["Zones", "Arbres"], current="module_t0")
    asked, chosen = [], []
    bar.chosen.connect(chosen.append)
    bar.on_rename = lambda key: asked.append(key) or key.startswith("module_")
    _clicked_twice(bar.chip("module_t1"))
    assert asked == ["module_t1"] and chosen == ["module_t1"]
    del asked[:], chosen[:]
    _clicked_twice(bar.chip("exploring"))  # no panel to rename: the double click is the two clicks it was
    assert asked == ["exploring"] and chosen == ["exploring", "exploring"]


def test_without_a_rename_a_double_click_stays_two_clicks(row):
    bar = row(600, ["Zones"], current="module_t0")
    chosen = []
    bar.chosen.connect(chosen.append)
    _clicked_twice(bar.chip("module_t0"))
    assert chosen == ["module_t0", "module_t0"]
