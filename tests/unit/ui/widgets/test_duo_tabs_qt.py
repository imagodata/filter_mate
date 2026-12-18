"""The face of the dock with the row of tabs: the row, the line of each half, the band of criteria, the main button of
the bar (ui/widgets/duo_tabs.py, half_header.py, criteria_band.py, ui/layout/main_action.py), with real Qt controls."""
import importlib
import types

import pytest

from . import test_module_tab_qt as support
from .test_module_tab_qt import _APP, PKG, QtCore, QtWidgets, registry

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

    def make(width, names, current=None, counts=None, resting="", native=True, halved=False, below=False):
        for number, name in enumerate(names):
            key = f"module_t{number}"
            registry.REGISTRY.add(registry.Section(key, name, "filter_multi.png", "top", True))
            keys.append(key)
        tabs = (["exploring"] if native else []) + list(keys)
        labels = {key: (registry.REGISTRY.get(key).title, registry.REGISTRY.get(key).title) for key in keys}
        if native:
            labels["exploring"] = ("Explore + filter", "EXPLORING + FILTERING")
        bar = module.make_tabs()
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


def test_a_long_name_is_cut_unless_its_tab_is_open(row):
    long = "The places of the municipality that have an official name"
    bar = row(900, [long, "Roads"], current="module_t1")
    assert bar.chip("module_t0").text().endswith("…") and bar.chip("module_t0").toolTip() == long
    bar.set_current("module_t0")
    assert bar.chip("module_t0").text() == long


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


def test_the_list_says_whether_the_two_halves_open_together_and_changes_it(row):
    bar, asked, linked = row(360, ["One"]), [], [None]

    def entry():
        return next((action for action in bar.more_menu().actions() if action.objectName() == "action_duo_chain"), None)
    assert entry() is None  # no dock around it
    bar.set_chain(lambda: linked[0], asked.append)
    assert entry() is None  # nothing to part
    linked[0] = True
    assert entry().isChecked()
    entry().trigger()
    linked[0] = False
    assert not entry().isChecked()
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
    assert line.title.text() == "Places" and line.fold_button.isVisible() and not line.above.isVisible()
    assert "Places" in line.fold_button.accessibleName() and "Places" in line.menu_button.accessibleName()
    line.fold_button.click()
    line.set_section("module_m1", "Places", True, False, False)  # alone: there would be nothing left
    assert not line.fold_button.isVisible()
    line.set_section("module_m1", "Places", False, False, False)
    assert line.fold_button.isVisible() and asked == [True]


def test_agent_has_its_two_places_and_its_cross(line):
    asked = []
    line.agent_asked.connect(asked.append)
    line.set_section("agent", "AGENT", True, True, False)
    line.set_agent_place(whole=False)
    assert line.above.isChecked() and not line.whole.isChecked() and not line.fold_button.isVisible()
    for button in (line.whole, line.above, line.close_button):
        assert button.isVisible() and button.toolTip() == button.accessibleName() != ""
        button.click()
    assert asked == ["whole", "above", "close"]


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


# --- the main button of the bar -----------------------------------------------------------------------------------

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
    yield types.SimpleNamespace(dock=dock, main=manager.main, opened=opened, place=place, module=module, order=order,
                                layout=layout)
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
