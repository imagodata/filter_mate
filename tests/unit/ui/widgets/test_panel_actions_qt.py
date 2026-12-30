"""The margin of the upper panel of a duo (ui/widgets/action_margin.py) and what its buttons do on the map
(ui/controllers/panel_actions.py), with the real controller of the panels."""
import importlib
import sys
import types

import pytest

from . import test_module_tab_qt as support
from . import test_panel_duo_actions_qt as duos_support
from .test_module_tab_qt import _APP, PKG, QtCore, QtWidgets, model
from .test_spatial_row_qt import QTest

real_qt, host, passes, duo, apart = support.real_qt, support.host, support.passes, duos_support.duo, duos_support.apart
pytestmark = pytest.mark.unit
BUTTONS = ["zoom", "pick", "flash", "follow", "drop", "object", "alike", "zone", "cut", "layer", "more"]
FEATURES = ("zoom", "pick", "flash", "follow", "zone", "layer")


class Tool(QtCore.QObject):
    """A selection tool of QGIS: checkable, one of them pressed at a time."""
    every = []

    def __init__(self, name):
        super().__init__()
        self.name, self.checked = name, False
        Tool.every.append(self)

    def isChecked(self):  # noqa: N802 - Qt name
        return self.checked

    def trigger(self):
        for tool in Tool.every:
            tool.checked = tool is self


class Canvas(QtCore.QObject):
    mapToolSet = QtCore.pyqtSignal(object, object)

    def __init__(self):
        super().__init__()
        self._viewport = QtWidgets.QWidget()

    def viewport(self):
        return self._viewport


class Signals(QtCore.QObject):
    user_selected = QtCore.pyqtSignal(str)
    chosen = QtCore.pyqtSignal(str, str)
    cut_moved = QtCore.pyqtSignal()


@pytest.fixture
def world(duo, monkeypatch):
    """The duo with a map: one layer « Places » whose features 4 and 2 are selected, the tools of QGIS, a driver."""
    ctrl, module = duo.ctrl, importlib.import_module(PKG + ".ui.controllers.panel_actions")
    Tool.every = []
    tools = {name: Tool(name) for name in ("actionPan", "actionSelect") + module.ZONE_TOOLS}
    said = types.SimpleNamespace(active=None, zoomed=[], selected=[4, 2])
    layer = types.SimpleNamespace(id=lambda: "L", name=lambda: "Places", isSpatial=lambda: True,
                                  subsetString=lambda: "", selectedFeatureCount=lambda: len(said.selected))
    canvas = Canvas()
    iface = types.SimpleNamespace(mapCanvas=lambda: canvas, activeLayer=lambda: None,
                                  setActiveLayer=lambda chosen: setattr(said, "active", chosen),
                                  **{name: (lambda tool=tool: tool) for name, tool in tools.items()})
    ctrl._margin.teardown()
    driver, signals = ctrl._driver, Signals()
    driver.user_selected, driver.chosen, driver.claims = signals.user_selected, signals.chosen, None
    driver.cut_moved, driver.cut_lines = signals.cut_moved, lambda: []
    monkeypatch.setattr(ctrl._dock, "iface", iface, raising=False)
    monkeypatch.setattr(module.store, "layer_of", lambda row, project=None: layer)
    monkeypatch.setattr(module.PanelActions, "_keys", staticmethod(
        lambda chosen, field, ids=None: sorted(said.selected if ids is None else ids)))
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    key = types.SimpleNamespace(is_field=True, name="id")
    monkeypatch.setattr(probe, "stable_key_for_layer", lambda chosen: key)
    zoom = importlib.import_module(PKG + ".adapters.modules.result_zoom")
    monkeypatch.setattr(zoom, "zoom_to_layers",
                        lambda layers, selected, project, shown: said.zoomed.append((len(layers), selected)) or True)
    defaults = importlib.import_module(PKG + ".adapters.modules.margin_defaults")
    said.kinds = {}
    said.read, said.written = [], []
    monkeypatch.setattr(defaults, "read_all", lambda dock=None: said.read.append(dock) or {
        kind: dict(choice) for kind, choice in said.kinds.items()})
    monkeypatch.setattr(defaults, "write", lambda kind, choice, dock=None: (
        said.written.append((kind, dict(choice), dock)), said.kinds.__setitem__(kind, dict(choice))))
    actions = ctrl._margin = module.PanelActions(ctrl)
    actions._hand_timer.setInterval(60000)  # a click on the map stays the last thing done
    for name in ("m1", "m2"):  # the margins of the panels speak to this one alone, not to the one taken down
        margin = ctrl.tab(name).actions
        for signal in (margin.asked, margin.menu_asked, margin.shown):
            signal.disconnect()
        actions.watch(ctrl.tab(name))
    for name in ("m1", "m2"):
        ctrl.tab(name).in_view = lambda: True  # no window is shown here: what is done on the map is for a panel in view
    yield types.SimpleNamespace(ctrl=ctrl, actions=actions, tools=tools, said=said, layer=layer, key=key,
                                driver=driver, canvas=canvas, module=module, ran=duo.ran)
    actions.teardown()


def click_map(world):
    QTest.mouseClick(world.canvas.viewport(), QtCore.Qt.MouseButton.LeftButton)


def kept(world, module_id="m1"):
    held = next(module for module in world.ctrl.modules() if module["id"] == module_id)
    return [row for row in held["rows"] if row["kind"] == "map_choice"]


# --- the margin ---------------------------------------------------------------------------------------------------

@pytest.fixture
def margin():
    made = importlib.import_module(PKG + ".ui.widgets.action_margin")
    area, page = QtWidgets.QScrollArea(), QtWidgets.QWidget()
    layout = QtWidgets.QHBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    actions = made.ActionMargin(page)
    layout.addWidget(actions.room)
    layout.addWidget(QtWidgets.QWidget(), 1)
    page.setMinimumHeight(1200)
    area.setWidget(page)
    area.setWidgetResizable(True)
    area.resize(300, 320)
    area.show()
    _APP.processEvents()
    yield types.SimpleNamespace(actions=actions, area=area, page=page)
    area.close()
    area.deleteLater()


def test_the_margin_holds_actions_of_one_size_and_takes_no_place_while_it_is_hidden(margin):
    actions = margin.actions
    assert list(actions.buttons) == BUTTONS and actions.isHidden() and actions.room.isHidden()
    actions.set_shown(True)
    _APP.processEvents()
    assert not actions.isHidden() and actions.room.width() == 32
    assert {(button.width(), button.height()) for button in actions.buttons.values()} == {(32, 32)}
    assert [name for name, button in actions.buttons.items() if button.isCheckable()] == [
        "pick", "follow", "drop", "object", "zone", "cut"]


def test_the_margin_shows_the_buttons_it_is_told_and_is_as_high_as_they_are(margin):
    actions = margin.actions
    actions.set_shown(True)
    _APP.processEvents()
    # More stands under them whatever they are: it is no button of the layers, and is not one of ``tools``
    assert actions.tools() == FEATURES and actions.height() == actions.room.minimumHeight() == 7 * 32 + 6 * 2
    assert [name for name, button in actions.buttons.items() if button.isVisible()] == list(FEATURES) + ["more"]
    actions.set_tools(name for name in ("cut", "zoom", "drop", "follow"))  # of a point cloud, in the order of the margin
    _APP.processEvents()
    assert actions.tools() == ("zoom", "follow", "drop", "cut")
    assert [name for name, button in actions.buttons.items() if button.isVisible()] == [
        "zoom", "follow", "drop", "cut", "more"]
    assert actions.height() == actions.room.minimumHeight() == 5 * 32 + 4 * 2
    assert [button.y() for button in actions.buttons.values() if button.isVisible()] == [0, 34, 68, 102, 136]
    actions.set_tools(("more", "zoom"))  # More is not asked for: it is there
    assert actions.tools() == ("zoom",) and actions.height() == 2 * 32 + 2


def test_the_first_buttons_stand_as_those_of_exploring_with_its_icons_for_zoom_and_follow(margin):
    """Zoom, what is chosen on the map, what shows it, Follow: the ranks of the rail of EXPLORING for a vector layer;
    Zoom and Follow are drawn as there, Flash as its Identify (asked on 21/12/2026)."""
    made = importlib.import_module(PKG + ".ui.widgets.action_margin")
    rail = importlib.import_module(PKG + ".ui.controllers.exploring_tool_choice")
    names = importlib.import_module(PKG + ".core.modules.margin_tools")
    kinds = importlib.import_module(PKG + ".core.domain.exploring_tools")
    actions = margin.actions
    actions.set_shown(True)
    _APP.processEvents()
    first = sorted((name for name in actions.tools()), key=lambda name: actions.buttons[name].y())[:4]
    assert first == ["zoom", "pick", "flash", "follow"]
    assert [names.AS_EXPLORING[name] for name in first] == list(kinds.TOOLS[kinds.VECTOR][:4])
    for name in names.SAME_AS_EXPLORING + ("flash",):
        assert made.ICONS[name] == rail.icon_name(kinds.VECTOR, names.AS_EXPLORING[name]), name
    assert (made.ICONS["zoom"], made.ICONS["follow"], made.ICONS["flash"]) == ("zoom", "track", "identify")


def test_more_stands_at_the_foot_of_the_margin_and_asks_for_its_menu(margin):
    actions = margin.actions
    actions.set_shown(True)
    _APP.processEvents()
    more = actions.buttons["more"]
    assert more.isVisible() and not more.isCheckable() and more.objectName() == "pushButton_module_action_more"
    assert more.y() == max(button.y() for button in actions.buttons.values() if button.isVisible())
    asked, menus = [], []
    actions.asked.connect(lambda name, on: asked.append(name))
    actions.menu_asked.connect(lambda name, place: menus.append((name, place)))
    QTest.mouseClick(more, QtCore.Qt.MouseButton.LeftButton)
    assert asked == [] and [name for name, _place in menus] == ["more"]
    # under the button, where More of EXPLORING opens its own (``CoverageDockExtras._popup``)
    assert menus[0][1] == more.mapToGlobal(more.rect().bottomLeft())


def test_the_margin_stays_in_view_however_far_the_panel_is_scrolled(margin):
    margin.actions.set_shown(True)
    _APP.processEvents()
    bar = margin.area.verticalScrollBar()
    for value in (0, 300, bar.maximum()):
        bar.setValue(value)
        _APP.processEvents()
        assert margin.actions.mapTo(margin.area.viewport(), QtCore.QPoint()).y() == 0, value
    margin.area.resize(300, 90)  # too short for it: it scrolls with the panel
    bar.setValue(0)
    _APP.processEvents()
    bar.setValue(40)
    _APP.processEvents()
    assert margin.actions.mapTo(margin.area.viewport(), QtCore.QPoint()).y() == -40


def test_seated_in_the_head_of_a_panel_the_margin_is_a_row_of_smaller_buttons_and_back_a_column(margin):
    """On the page of the panels window (ui/layout/panels_board.py): the same buttons, in a row, as high as the pencil
    of the head; its room in the column takes no place meanwhile."""
    actions = margin.actions
    actions.set_shown(True)
    _APP.processEvents()
    head = QtWidgets.QWidget()
    line = QtWidgets.QHBoxLayout(head)
    line.setContentsMargins(0, 0, 0, 0)
    try:
        assert actions.seat(head) and not actions.seat(head)
        line.addWidget(actions)
        head.show()
        _APP.processEvents()
        assert actions.seated() and actions.parentWidget() is head and not actions.isHidden()
        assert actions.room.isHidden()
        shown = [button for button in actions.buttons.values() if button.isVisible()]
        assert {(button.width(), button.height()) for button in shown} == {(22, 22)}
        assert [(button.x(), button.y()) for button in shown] == [(24 * index, 0) for index in range(7)]
        assert actions.size() == QtCore.QSize(7 * 22 + 6 * 2, 22)
        actions.set_tools(("zoom", "follow"))
        assert actions.size() == QtCore.QSize(3 * 22 + 2 * 2, 22)
        actions.set_shown(False)
        actions.set_shown(True)
        assert actions.room.isHidden()  # no room in the column while it is in a row
        line.removeWidget(actions)
        assert actions.seat(None)
        _APP.processEvents()
        assert not actions.seated() and actions.parentWidget() is margin.page and not actions.isHidden()
        assert not actions.room.isHidden() and actions.size() == QtCore.QSize(32, 3 * 32 + 2 * 2)
        assert actions.room.minimumHeight() == actions.height()
        assert {(button.width(), button.height()) for button in actions.buttons.values() if button.isVisible()} == {
            (32, 32)}
        assert actions.mapTo(margin.area.viewport(), QtCore.QPoint()).y() == 0  # beside what the page shows again
    finally:
        head.deleteLater()


def test_a_button_greyed_while_its_margin_is_frozen_is_greyed_once_it_is_free(margin):
    """A layout session freezes the margin (LayoutEditor._freeze): what a button is told meanwhile is its own state,
    which it has once the margin is free again, with what it says."""
    actions, zoom = margin.actions, margin.actions.buttons["zoom"]
    actions.say("zoom", "Zoom to what is shown", True)
    actions.setEnabled(False)
    actions.say("zoom", "No widget reads a layer", False)
    actions.setEnabled(True)
    assert not zoom.isEnabled() and zoom.toolTip() == "No widget reads a layer"
    actions.setEnabled(False)
    actions.say("zoom", "Zoom to what is shown", True)
    actions.setEnabled(True)
    assert zoom.isEnabled()


def test_a_button_says_what_it_does_now(margin):
    margin.actions.say("pick", "Choose on the map: Places", True, True)
    button = margin.actions.buttons["pick"]
    assert button.toolTip() == button.accessibleName() == "Choose on the map: Places" and button.isChecked()
    margin.actions.say("zoom", "Zoom", False, True)
    assert not margin.actions.buttons["zoom"].isEnabled() and not margin.actions.buttons["zoom"].isChecked()


def test_only_the_upper_panel_has_the_margin_and_not_while_it_is_edited(duo):
    upper, lower = duo.ctrl.tab("m1"), duo.ctrl.tab("m2")
    assert not upper.actions.isHidden() and lower.actions.isHidden()
    assert upper.keys.isHidden() and lower.keys.isHidden()
    upper.set_editing(True)
    assert upper.actions.isHidden()
    upper.set_editing(False)
    assert not upper.actions.isHidden()


def reads_above(ctrl):
    """The upper panel of the duo only shows figures now: the lower one alone chooses."""
    ctrl.save(model.without_row(ctrl.modules(), "m1.w2"))
    _APP.processEvents()
    return ctrl.tab("m1"), ctrl.tab("m2")


def test_the_margin_of_a_duo_stands_in_the_half_that_explores_and_never_in_both(duo):
    upper, lower = reads_above(duo.ctrl)
    assert upper.actions.isHidden() and not lower.actions.isHidden()
    lower.set_editing(True)
    assert lower.actions.isHidden() and upper.actions.isHidden()  # not above meanwhile: it would come and go
    lower.set_editing(False)
    assert not lower.actions.isHidden()
    row = dict(duo.ctrl.modules()[1]["rows"][1], id="m1.w9")
    duo.ctrl.save(model.with_row(duo.ctrl.modules(), "m1", row))  # the upper one chooses again
    _APP.processEvents()
    assert not upper.actions.isHidden() and lower.actions.isHidden()


def test_a_lower_panel_that_no_longer_opens_with_its_mate_has_no_margin(duo):
    upper, lower = reads_above(duo.ctrl)
    duo.ctrl.save(model.with_duo(duo.ctrl.modules(), "m2"))
    _APP.processEvents()
    assert lower.actions.isHidden() and not upper.actions.isHidden()  # each as its place says, as before


def test_the_buttons_of_the_margin_below_act_for_the_duo_which_keeps_its_choice_above(world):
    """No widget shows a choice on the map: it is kept with the upper panel, as before the roles, where that panel
    finds it once shown without its mate."""
    upper, lower = reads_above(world.ctrl)
    lower.isVisible = lambda: True
    world.actions.refresh()
    assert upper.actions.isHidden() and not lower.actions.isHidden() and lower.actions.tools() == FEATURES
    world.actions.act("m2", "pick", True)
    click_map(world)
    world.driver.user_selected.emit("L")
    assert [row["chosen"] for row in kept(world, "m1")] == [[2, 4]] and kept(world, "m2") == []


def test_one_choice_on_the_map_for_a_layer_in_a_duo_wherever_its_margin_stands(world):
    world.actions.act("m1", "pick", True)
    click_map(world)
    world.driver.user_selected.emit("L")
    assert [row["chosen"] for row in kept(world, "m1")] == [[2, 4]]
    world.actions.act("m1", "pick", False)
    reads_above(world.ctrl)  # the margin goes below, what was chosen from it above stays there
    world.actions.act("m2", "pick", True)
    world.said.selected = [7]
    click_map(world)
    world.driver.user_selected.emit("L")
    assert [row["chosen"] for row in kept(world, "m1")] == [[7]] and kept(world, "m2") == []


def test_a_tool_held_from_a_margin_that_leaves_for_the_other_half_goes_with_it(world):
    world.actions.act("m1", "pick", True)
    assert world.actions._tool[:2] == ("m1", "pick") and world.tools["actionSelect"].isChecked()
    _upper, lower = reads_above(world.ctrl)
    lower.isVisible = lambda: True
    world.actions.refresh()
    assert world.actions._tool[:2] == ("m2", "pick") and world.tools["actionSelect"].isChecked()
    assert lower.actions.buttons["pick"].isChecked()
    click_map(world)
    world.driver.user_selected.emit("L")
    assert [row["chosen"] for row in kept(world, "m1")] == [[2, 4]] and kept(world, "m2") == []
    row = dict(world.ctrl.modules()[1]["rows"][1], id="m1.w9")
    world.ctrl.save(model.with_row(world.ctrl.modules(), "m1", row))  # the upper one chooses again: back above
    assert world.actions._tool[:2] == ("m1", "pick") and world.tools["actionSelect"].isChecked()
    world.actions.act("m1", "pick", False)
    assert world.actions._tool is None and world.tools["actionPan"].isChecked()


def test_the_lower_half_folded_or_in_the_panels_window_the_margin_stays_in_view_above(world):
    """Review of 21/12/2026: the duo had no margin left in view once the half that holds it was folded."""
    upper, lower = reads_above(world.ctrl)
    upper.isVisible = lower.isVisible = lambda: True
    world.ctrl.section_opened("module_m2")
    assert upper.actions.isHidden() and not lower.actions.isHidden()
    lower.isVisible = lambda: False  # folded
    world.ctrl.section_opened(None)  # as the dock says it
    assert not upper.actions.isHidden() and lower.actions.isHidden()
    lower.isVisible = lambda: True
    lower._rows_elsewhere = lambda: True  # its widgets are in the zones of the panels window
    world.actions.refresh()  # as each turn of the status
    assert not upper.actions.isHidden() and lower.actions.isHidden()
    lower._rows_elsewhere = lambda: False
    world.actions.refresh()
    assert upper.actions.isHidden() and not lower.actions.isHidden()
    lower.hidden_by_window = lambda: True  # in a column of the panels window, minimized: Qt still says it is visible
    world.actions.place()
    assert not upper.actions.isHidden() and lower.actions.isHidden()
    lower.hidden_by_window = lambda: False
    world.actions.place()
    assert upper.actions.isHidden() and not lower.actions.isHidden()


def test_on_the_page_of_the_panels_window_the_margin_of_the_half_that_explores_is_said_and_used_in_its_head(world):
    """6f: the margin of a panel on the page of the panels window stands in its head (ActionMargin.seat), whatever the
    other half shows in the dock; it is said there, though the page of its panel does not show, and its tool chooses
    for the duo as from the dock."""
    upper, lower = reads_above(world.ctrl)
    upper.isVisible = lambda: True  # the upper one in view in the dock, the lower one on the page
    lower._rows_elsewhere = lambda: True
    head = QtWidgets.QWidget()
    try:
        lower.actions.seat(head)
        world.actions.refresh()
        assert upper.actions.isHidden() and not lower.actions.isHidden() and lower.margin_room()
        assert lower.actions.tools() == FEATURES
        assert lower.actions.buttons["pick"].toolTip() == "Choose on the map: Places"
        world.actions.act("m2", "pick", True)
        assert lower.actions.buttons["pick"].isChecked() and world.tools["actionSelect"].isChecked()
        click_map(world)
        world.driver.user_selected.emit("L")
        assert [row["chosen"] for row in kept(world, "m1")] == [[2, 4]] and kept(world, "m2") == []
        world.actions.act("m2", "pick", False)
        lower.in_view = lambda: False  # the window hidden, or its relations shown: the margin of the duo in view above
        world.actions.refresh()
        assert not upper.actions.isHidden() and lower.actions.isHidden() and not lower.margin_room()
        lower.in_view = lambda: True
        world.actions.refresh()
        assert upper.actions.isHidden() and not lower.actions.isHidden()
    finally:
        lower.actions.seat(None)
        head.deleteLater()


def test_the_half_above_that_explores_on_the_page_gives_the_margin_to_the_half_in_the_dock_out_of_view(world):
    """The page under the relations, the window hidden or minimized: the head of the half above has no room for the
    margin, the half in the dock shows it; back in view, the head holds it again (whichever half explores)."""
    upper, lower = world.ctrl.tab("m1"), world.ctrl.tab("m2")  # both choose: the margin above
    lower.isVisible = lambda: True  # the lower one in view in the dock, the upper one on the page
    upper._rows_elsewhere = lambda: True
    head = QtWidgets.QWidget()
    try:
        upper.actions.seat(head)
        world.actions.refresh()
        assert not upper.actions.isHidden() and lower.actions.isHidden() and upper.margin_room()
        world.actions.act("m1", "pick", True)
        upper.in_view, upper.hidden_by_window = (lambda: False), (lambda: True)  # ModuleTab.hidden_by_window
        world.actions.place()  # as the window says it (PanelsWindow._seen)
        _APP.processEvents()  # shown, its buttons are said (``ActionMargin.shown``)
        assert upper.actions.isHidden() and not lower.actions.isHidden()
        assert world.actions._tool[0] == "m2" and lower.actions.buttons["pick"].isChecked()  # the tool with it
        click_map(world)
        world.driver.user_selected.emit("L")
        assert [row["chosen"] for row in kept(world, "m1")] == [[2, 4]] and kept(world, "m2") == []  # for the duo
        upper.in_view, upper.hidden_by_window = (lambda: True), (lambda: False)
        world.actions.place()
        assert not upper.actions.isHidden() and lower.actions.isHidden() and world.actions._tool[0] == "m1"
        world.actions.act("m1", "pick", False)
        upper.in_view, upper.hidden_by_window = (lambda: False), (lambda: True)
        lower.isVisible = lambda: False  # the half in the dock folded too: no room anywhere, above as before
        world.actions.place()
        assert upper.holds_margin() and not lower.holds_margin()
        lower.isVisible = lambda: True
        lower.has_widgets = lambda: False  # nothing in it to act for: above as before
        world.actions.place()
        assert upper.holds_margin() and not lower.holds_margin()
    finally:
        upper.actions.seat(None)
        head.deleteLater()


def test_the_buttons_chosen_for_the_margin_follow_it_to_the_other_half(world):
    """Review of 21/12/2026: chosen above in a project of before, they were read in the panel that holds the margin
    now, which had none: a button the user had hidden came back."""
    world.actions._show_own("m1", "follow", False)
    assert world.ctrl.modules()[0]["margin"] == {"follow": False}
    upper, lower = reads_above(world.ctrl)
    lower.isVisible = lambda: True
    world.actions.refresh()
    assert "follow" not in lower.actions.tools()
    menu = world.actions._menu("m2", "zoom", QtCore.QPoint(0, 0))
    mine = entries(menu.findChild(QtWidgets.QMenu, "menu_module_actions_panel"))
    assert not mine["action_margin_follow"].isChecked() and mine["action_margin_flash"].isChecked()
    mine["action_margin_flash"].trigger()  # one button more hidden, from the margin below
    menu.close()
    held = {module["id"]: module.get("margin") for module in world.ctrl.modules()}
    assert held["m1"] == held["m2"] == {"follow": False, "flash": False}, "one choice for the duo, with both panels"
    world.actions._show_own("m2", None, False)  # « As for every panel of its layers »
    world.actions.refresh()
    assert [module.get("margin") for module in world.ctrl.modules()] == [None, None]
    assert lower.actions.tools() == FEATURES


def test_with_the_halves_chosen_separately_the_margin_is_where_the_panels_that_show_work_together(apart):
    """The duo m1 and m2 shown together, the margin is in the half that chooses; m2 under another panel, each is as
    its place says, as before."""
    ctrl = apart.ctrl
    ctrl.save(model.without_row(ctrl.modules(), "m1.w2"))  # m1 only shows figures
    tabs = {name: ctrl.tab(name) for name in ("m1", "m2", "m3")}

    def margins():
        return {name for name, tab in tabs.items() if not tab.actions.isHidden()}
    apart.show("module_m1", "module_m2")
    assert margins() == {"m2", "m3"}  # m3 is not in view: alone above, as its place says
    apart.show("module_m3", "module_m2")
    assert margins() == {"m1", "m3"}, "m2 no longer shows with its mate: a lower panel alone has no margin"
    apart.show("module_m1", "module_m2")
    assert margins() == {"m2", "m3"}


def test_a_tool_held_from_a_margin_that_leaves_for_good_is_put_away(world):
    world.actions.act("m1", "zone", True)
    assert world.actions._tool[:2] == ("m1", "zone")
    modules = model.with_duo(world.ctrl.modules(), "m2")
    world.ctrl.save(model.changed_module(modules, "m1", place="bottom"))  # a lower panel alone has no margin
    assert world.actions._tool is None and world.ctrl.tab("m1").actions.isHidden()


# --- second review of the margin of a duo (21/12/2026) --------------------------------------------------------------

def test_the_lower_half_with_buttons_of_its_own_the_margin_stays_in_view_above(world, monkeypatch):
    """A spatial filter turned off keeps its button in the column of its panel, beside which no margin shows
    (``model.keyed``): the duo had no margin left in view, and a tool in hand no button to put it away. Ranges stand
    for spatial filters here, as in the ``series`` fixture of test_module_tab_qt."""
    monkeypatch.setattr(support.kinds, "switched", lambda name: name == "range")
    ctrl = world.ctrl
    upper, lower = reads_above(ctrl)  # m1: a count; m2: a count and a « spatial filter »
    upper.isVisible = lower.isVisible = lambda: True
    world.actions.refresh()
    assert upper.actions.isHidden() and not lower.actions.isHidden()
    world.actions.act("m2", "pick", True)
    row = next(row for row in ctrl.modules()[1]["rows"] if row["id"] == "m2.w2")
    ctrl.save(model.replaced_row(ctrl.modules(), dict(row, on=False)))  # turned off from its card
    _APP.processEvents()
    assert not lower.keys.isHidden()
    assert not upper.actions.isHidden() and lower.actions.isHidden(), "the margin of the duo is in view, above"
    world.actions.refresh()
    assert world.actions._tool[:2] == ("m1", "pick") and upper.actions.buttons["pick"].isChecked()
    ctrl.save(model.replaced_row(ctrl.modules(), dict(row, on=True)))  # on again: back beside it
    _APP.processEvents()
    assert upper.actions.isHidden() and not lower.actions.isHidden() and lower.keys.isHidden()


def test_a_panel_shown_without_its_mate_then_with_it_keeps_one_choice_on_the_map(world, apart):
    """Made beside the margin, the choice on the map of a layer was kept below while the duo showed together, and
    above once the upper panel showed without its mate: two for one layer once together again, and Filter kept the
    features that are in both. It is kept above, wherever the margin stands."""
    ctrl = world.ctrl
    ctrl.save(model.without_row(ctrl.modules(), "m1.w2"))  # m1 only shows figures
    _APP.processEvents()
    upper, lower = ctrl.tab("m1"), ctrl.tab("m2")
    upper.isVisible = lower.isVisible = lambda: True
    apart.show("module_m1", "module_m2")
    world.actions.refresh()
    assert upper.actions.isHidden() and not lower.actions.isHidden()
    world.actions.act("m2", "pick", True)
    click_map(world)
    world.driver.user_selected.emit("L")
    world.actions.act("m2", "pick", False)
    assert [row["chosen"] for row in kept(world, "m1")] == [[2, 4]] and kept(world, "m2") == []
    apart.show("module_m1", "filtering")  # FILTERING below: m1 alone above, with its margin
    lower.isVisible = lambda: False
    world.actions.refresh()
    assert not upper.actions.isHidden()
    world.actions.act("m1", "pick", True)
    world.said.selected = [7]
    click_map(world)
    world.driver.user_selected.emit("L")
    world.actions.act("m1", "pick", False)
    apart.show("module_m1", "module_m2")  # the duo together again
    assert [row["chosen"] for row in kept(world, "m1")] == [[7]] and kept(world, "m2") == []


def test_the_zone_drawn_from_a_margin_below_is_kept_with_the_upper_panel(zoned):
    """As a choice on the map: the upper panel shown without its mate finds its zone, and the duo never holds two."""
    zoned.actions._keep_zone("m2", zoned.raster, *zoned.text)  # as the tool of a margin that stands below
    (row,) = zone_rows(zoned)
    assert row["id"].startswith("m1.") and row["wkt"] == zoned.text[0]
    zoned.actions._keep_zone("m1", zoned.raster, "Polygon ((0 0, 2 0, 2 2, 0 0))", 2.0)
    (row,) = zone_rows(zoned)
    assert row["id"].startswith("m1.") and row["area"] == 2.0


def test_the_buttons_chosen_for_a_duo_stay_with_each_panel_once_they_part(world):
    """Chosen from the margin below, they were kept below alone and those of the upper panel forgotten: a button
    hidden there came back once the duo was undone."""
    world.actions._show_own("m1", "follow", False)
    upper, lower = reads_above(world.ctrl)
    lower.isVisible = lambda: True
    world.actions.refresh()
    world.actions._show_own("m2", "flash", False)  # from the margin below
    world.ctrl.save(model.with_duo(world.ctrl.modules(), "m2"))  # the duo undone: m1 alone above
    upper.isVisible = lambda: True
    world.actions.refresh()
    assert not upper.actions.isHidden()
    assert "follow" not in upper.actions.tools() and "flash" not in upper.actions.tools()


def test_two_choices_of_buttons_in_a_duo_the_upper_one_shows_wherever_the_margin_stands(world):
    """Each panel kept a choice of its own before they worked together: the margin does not show one then the other
    as it goes from a half to the other."""
    modules = model.changed_module(world.ctrl.modules(), "m1", margin={"follow": False})
    world.ctrl.save(model.changed_module(modules, "m2", margin={"flash": False}))
    upper, lower = world.ctrl.tab("m1"), world.ctrl.tab("m2")
    upper.isVisible = lower.isVisible = lambda: True
    world.actions.refresh()
    above = upper.actions.tools()
    assert not upper.actions.isHidden() and "follow" not in above and "flash" in above
    reads_above(world.ctrl)
    world.actions.refresh()
    assert not lower.actions.isHidden() and lower.actions.tools() == above


def test_the_handle_between_the_halves_is_placed_again_when_the_margin_changes_half(duo):
    """The margin takes room in its panel: the height each half asks for is said again (``need_changed``)."""
    lower, told = duo.ctrl.tab("m2"), []
    lower.need_changed.connect(told.append)
    assert not lower.holds_margin()
    lower.set_margin(True)
    assert told == [False] and lower.holds_margin()
    lower.set_margin(True)  # where it already stands: nothing moves
    assert told == [False]


def test_the_drawing_tool_of_a_margin_that_leaves_for_good_gives_the_map_back(zoned):
    zoned.actions.act("m1", "zone", True)
    assert zoned.drawer.on and not zoned.tools["actionPan"].isChecked()
    modules = model.with_duo(zoned.ctrl.modules(), "m2")
    zoned.ctrl.save(model.changed_module(modules, "m1", place="bottom"))  # a lower panel alone has no margin
    assert zoned.actions._tool is None and zoned.tools["actionPan"].isChecked()


def test_a_margin_that_cannot_be_placed_does_not_stop_what_the_margins_say(world, monkeypatch):
    """A panel on its way out: the turn of the status goes on, the margins are placed at the next one."""
    def gone(modules=None):
        raise RuntimeError("wrapped C/C++ object has been deleted")
    upper = world.ctrl.tab("m1")
    upper.isVisible = lambda: True
    monkeypatch.setattr(world.actions, "place", gone)
    world.actions.refresh()
    assert not upper.actions.isHidden() and upper.actions.tools() == FEATURES


# --- what its buttons do ------------------------------------------------------------------------------------------

def test_zoom_goes_to_what_is_selected_else_to_what_is_shown(world):
    world.actions.act("m1", "zoom", False)
    world.said.selected = []
    world.actions.act("m1", "zoom", False)
    assert world.said.zoomed == [(1, True), (1, False)]


def test_follow_is_kept_with_the_panel_and_opens_no_editing(world):
    world.actions.act("m1", "follow", True)
    assert world.ctrl.modules()[0]["zoom"] is True and not world.ctrl._panel_editing("module_m1")
    assert world.said.zoomed == [(1, True)] and world.actions.follows("m1") and world.actions.follows("m2")
    world.actions.act("m1", "follow", False)
    assert not world.actions.follows("m1") and len(world.said.zoomed) == 1


def test_the_button_says_whether_the_duo_follows_and_stops_both_panels(world):
    world.ctrl.save(model.changed_module(world.ctrl.modules(), "m2", zoom=True))
    button = world.ctrl.tab("m1").actions.buttons["follow"]
    world.actions._say(world.ctrl.tab("m1"), world.ctrl.modules()[0])
    assert button.isChecked()
    world.actions.act("m1", "follow", False)
    world.actions._say(world.ctrl.tab("m1"), world.ctrl.modules()[0])
    assert not world.actions.follows("m1") and not button.isChecked()


def test_a_choice_moves_the_map_only_while_it_is_followed(world):
    world.driver.chosen.emit("module_m2", "L")
    assert not world.actions._follow_timer.isActive()
    world.actions.act("m1", "follow", True)
    world.said.zoomed.clear()
    world.driver.chosen.emit("module_m2", "L")
    assert world.actions._follow_timer.isActive()
    world.actions._go()
    assert world.said.zoomed == [(1, True)]


def test_what_is_chosen_by_hand_waits_for_filter_as_any_choice(world):
    world.actions.act("m1", "pick", True)
    assert world.tools["actionSelect"].isChecked() and world.said.active is world.layer
    click_map(world)
    assert world.driver.claims("L") == "module_m1" and world.driver.claims("other") is None
    world.driver.user_selected.emit("L")
    assert [row["chosen"] for row in kept(world)] == [[2, 4]] and kept(world)[0]["field"] == "id"
    assert world.ctrl._duos._waits(world.ctrl.modules()[0]) and world.ran == []
    world.ctrl.act("m1", "filter")
    assert world.ran == [("m1", "filter")]
    world.said.selected = [7]
    world.driver.user_selected.emit("L")
    assert [row["chosen"] for row in kept(world)] == [[7]]  # one choice for a layer, not one for each click


def test_a_selection_made_any_other_way_stays_a_selection(world):
    world.driver.user_selected.emit("L")  # no tool taken
    world.actions.act("m1", "pick", True)
    world.driver.user_selected.emit("L")  # the attribute table: nobody clicked on the map
    click_map(world)
    world.tools["actionPan"].trigger()
    world.driver.user_selected.emit("L")  # another tool of QGIS since
    assert kept(world) == []


def test_a_panel_made_later_under_the_same_id_does_not_take_the_tool(world):
    world.actions.act("m1", "pick", True)
    click_map(world)
    world.ctrl._margin.forget("m2")
    assert world.actions._tool is not None
    world.ctrl.reload()
    assert world.actions._tool is None and world.tools["actionSelect"].isChecked()
    world.driver.user_selected.emit("L")
    assert kept(world) == []
    world.actions.act("m1", "pick", True)
    world.ctrl.save([module for module in world.ctrl.modules() if module["id"] != "m1"])
    assert world.actions._tool is None


def test_nothing_is_chosen_for_a_duo_one_panel_of_which_is_edited(world, monkeypatch):
    world.actions.act("m1", "pick", True)
    click_map(world)
    monkeypatch.setattr(world.ctrl, "_panel_editing", lambda host: host == "module_m2")
    world.driver.user_selected.emit("L")
    assert kept(world) == []


def test_a_choice_on_the_map_has_no_form_in_the_session_of_its_panel(world):
    world.actions.choose("m1", world.layer)
    tab = world.ctrl.tab("m1")
    tab.set_local_editing(True) if hasattr(tab, "set_local_editing") else setattr(tab, "_local_editing", True)
    world.ctrl._inline.refresh()
    assert kept(world)[0]["id"] not in world.ctrl._inline.forms


def test_the_button_comes_up_when_another_tool_is_taken(world):
    world.actions.act("m1", "pick", True)
    world.tools["actionPan"].trigger()
    world.canvas.mapToolSet.emit(None, None)
    _APP.processEvents()
    assert world.actions._tool is None


def test_the_same_button_again_gives_the_map_back(world):
    world.actions.act("m1", "zone", True)
    assert world.tools["actionSelectPolygon"].isChecked()
    world.actions.act("m1", "zone", False)
    assert world.tools["actionPan"].isChecked() and world.actions._tool is None


def test_too_many_features_are_said_and_the_choice_stays(world):
    world.actions.choose("m1", world.layer)
    world.said.selected = list(range(2001))
    world.actions.choose("m1", world.layer)
    assert kept(world)[0]["chosen"] == [2, 4]
    assert "2000" in str(world.ctrl.tab("m1").status())


def test_a_layer_without_a_key_cannot_filter_and_says_so(world):
    world.key.is_field = False
    with pytest.raises(ValueError, match="Places has no field"):
        world.actions.choose("m1", world.layer)
    assert kept(world) == []


def test_what_is_selected_on_the_map_is_not_written_in_a_filter_that_reads_a_list(world):
    """The choice made in the row of such a filter is not what it starts from (core/modules/shared_choice.py): what is
    selected is kept beside the list, as in a panel without a spatial filter, and the filter reads it with the list."""
    spatial = dict(id="m1.w8", kind="spatial", on=True, layer_id="L", mode="multiple_selection", key="id", chosen=[])
    listed = dict(id="m1.w9", kind="values", on=True, layer_id="L", field="type")

    def start(*rows):
        tab = types.SimpleNamespace(widgets=lambda: list(rows), module_id=lambda: "m1")
        return world.module.PanelActions._start_of(types.SimpleNamespace(_tabs=lambda name: [tab]), "m1", world.layer)
    assert start(spatial) == ("m1", spatial)
    assert start(listed, spatial) == ("", None)
    assert start(dict(listed, on=False), spatial) == ("m1", spatial)
    assert start(dict(listed, layer_id="M"), spatial) == ("m1", spatial)


def test_in_a_duo_what_is_selected_on_the_map_is_kept_where_a_filter_reads_it(world):
    """A filter that reads the list of its layer reads what was chosen on the map too, in its own panel only: the
    choice is kept there, not in the upper panel where it goes otherwise (review of 22/12/2026: with the list and its
    filter in the lower panel, what was selected on the map no longer reached the filter)."""
    spatial = dict(id="m2.w8", kind="spatial", on=True, layer_id="L", mode="multiple_selection", key="id", chosen=[])
    listed = dict(id="m2.w9", kind="values", on=True, layer_id="L", field="type")
    seen = dict(id="m1.w1", kind="results", on=True, layer_id="L", field="name")
    kept_above = dict(id="m1.w7", kind="map_choice", on=True, layer_id="L", field="id", chosen=[1])

    def chooser(lower, upper=(seen,), hidden=()):
        tabs = [types.SimpleNamespace(widgets=lambda rows=rows: list(rows), module_id=lambda name=name: name,
                                      choices=lambda rows=rows, more=more: list(rows) + list(more))
                for name, rows, more in (("m1", upper, hidden), ("m2", lower, ()))]
        actions = types.SimpleNamespace(_tabs=lambda name: tabs, _upper=lambda name: "m1")
        return world.module.PanelActions._chooser(actions, "m2", world.layer)
    assert chooser([listed, spatial]) == "m2"
    assert chooser([spatial]) == "m1"  # no list: the filter takes the selection in its row, or the upper panel does
    assert chooser([dict(listed, layer_id="M"), spatial]) == "m1"
    assert chooser([listed, spatial], hidden=[kept_above]) == "m1"  # never two in a duo: the one that is there


def test_its_criterion_is_taken_back_by_its_cross(world):
    world.actions.choose("m1", world.layer)
    told = importlib.import_module(PKG + ".ui.controllers.panel_criteria").PanelCriteria(world.ctrl)
    said = told.every()["module_m1"]
    assert [entry.text for entry in said] == ["On the map: 2"]
    told.drop("module_m1", said[0].row_id)
    assert kept(world)[0]["chosen"] == [] and told.every().get("module_m1", []) == []


def test_it_is_no_widget_of_the_panel(world):
    world.actions.choose("m1", world.layer)
    tab = world.ctrl.tab("m1")
    assert len(tab.choices()) == len(tab.widgets()) + 1
    assert all(row["kind"] != "map_choice" for row in tab.widgets())
    assert kept(world)[0]["id"] not in tab._views


def test_the_margin_says_what_waits_and_on_which_layer(world):
    tab = world.ctrl.tab("m1")
    world.actions._say(tab, world.ctrl.modules()[0])
    buttons = tab.actions.buttons
    assert buttons["zoom"].toolTip() == "Zoom to the selected features" and buttons["layer"].isEnabled()
    assert buttons["follow"].toolTip() == "Follow the features on the map"  # both in the words of EXPLORING
    assert buttons["pick"].toolTip() == "Choose on the map: Places"
    assert buttons["more"].toolTip() == buttons["more"].accessibleName() == "Buttons of this panel"
    assert buttons["more"].isEnabled()
    world.said.selected = []
    world.actions._say(tab, world.ctrl.modules()[0])
    assert buttons["zoom"].toolTip() == "Zoom to what is shown" and not buttons["layer"].isEnabled()


def test_a_panel_gone_is_no_error(world):
    world.actions.act("m77", "zoom", False)
    assert world.said.zoomed == []


# --- the question on large targets --------------------------------------------------------------------------------

def _answer(world_ctrl, name):
    menu = world_ctrl._menus[-1]
    next(button for button in menu.findChildren(QtWidgets.QPushButton) if button.text() == name).click()
    _APP.processEvents()


@pytest.fixture
def asked(passes, monkeypatch):
    """A duo whose first pass asks before it starts."""
    ctrl = passes.ctrl
    modules = model.changed_module(ctrl.modules(), "m1", place="top")
    modules = model.with_module(modules, model.copy_module(modules, "m1", "Second"))
    modules = model.changed_module(modules, "m2", place="bottom")
    ctrl.save(model.with_duo(modules, "m1", "m2"))
    monkeypatch.setattr(ctrl, "_slow_targets", lambda module: ["Roads"] if module["id"] == "m1" else [])
    duos_support.choose(types.SimpleNamespace(ctrl=ctrl), "m1", 3)
    duos_support.choose(types.SimpleNamespace(ctrl=ctrl), "m2", 5)
    ctrl.act("m1", "filter")
    assert ctrl._confirming == "m1" and not passes.made
    return passes


def test_once_accepted_both_panels_filter(asked):
    _answer(asked.ctrl, "Filter")
    assert [made.module["id"] for made in asked.made] == ["m1"]
    asked.made[0].finish(done={"L": "x"})
    for _turn in range(4):
        _APP.processEvents()
    assert [made.module["id"] for made in asked.made] == ["m1", "m2"]


def test_accepted_and_refused_at_once_the_other_panel_does_not_filter_alone(asked, monkeypatch):
    monkeypatch.setattr(asked.ctrl.tab("m1"), "is_valid", lambda: False)
    _answer(asked.ctrl, "Filter")
    for _turn in range(4):
        _APP.processEvents()
    assert not asked.made and not asked.ctrl._duos.running


def test_refused_the_other_panel_does_not_filter_alone(asked):
    _answer(asked.ctrl, "Cancel")
    for _turn in range(4):
        _APP.processEvents()
    assert not asked.made and not asked.ctrl._duos.running and asked.ctrl._confirming is None


# --- the zone of a duo that reads a raster ------------------------------------------------------------------------

@pytest.fixture
def zoned(world, monkeypatch):
    """The duo also reads a raster « Height »; the drawing tool and the geometry of QGIS are stood in for."""
    raster = types.SimpleNamespace(id=lambda: "R", name=lambda: "Height", isSpatial=lambda: True, crs=lambda: "crs")
    rows = importlib.import_module(PKG + ".adapters.modules.raster_rows")
    monkeypatch.setattr(rows, "is_raster", lambda layer: layer is raster)
    monkeypatch.setattr(rows, "refusal", lambda layer: "")
    monkeypatch.setattr(world.module.store, "layer_of",
                        lambda row, project=None: raster if row.get("layer_id") == "R" else world.layer)
    monkeypatch.setattr(world.module.PanelActions, "layers", lambda actions, module_id: list(world.vectors))
    world.vectors = []

    class Drawer(QtCore.QObject):
        drawn, clicked = QtCore.pyqtSignal(object), QtCore.pyqtSignal(object)
        shape, on, pointing, outlines, gone, marked = "rectangle", False, False, (), False, True

        def is_on(self, pointing=False):
            return self.pointing if pointing else self.on

        def holds_map(self):
            return self.on or self.pointing

        def put_away(self):
            self.on = self.pointing = False

        def start(self, shape=""):
            self.on, self.pointing = True, False

        def point(self):
            self.on, self.pointing = False, True

        def unmark(self):
            self.marked = False

        def show(self, zones):
            self.outlines = list(zones)

        def show_cuts(self, cuts):
            self.cuts = list(cuts)

        def show_objects(self, objects):
            self.objects = list(objects)

        def teardown(self):
            self.gone = True
    drawer = world.actions._drawer = Drawer()
    drawer.drawn.connect(world.actions._zone_drawn)
    drawer.clicked.connect(world.actions._clicked)
    world.canvas.mapSettings = lambda: types.SimpleNamespace(destinationCrs=lambda: "map crs")
    monkeypatch.setattr(world.ctrl._project, "transformContext", lambda: "context", raising=False)
    cut = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.zoned_selection")
    world.text = ("Polygon ((0 0, 1 0, 1 1, 0 0))", 5.5)
    monkeypatch.setattr(cut, "zone_text", lambda geometry, crs, layer, context: world.text)
    touched = world.touched = []
    monkeypatch.setattr(world.module.PanelActions, "_touch", staticmethod(
        lambda layer, geometry, crs, context: touched.append(layer.id())))
    widget = dict(id="m1.w9", kind="range", layer_id="R", layer_name="Height", field="@1", title="Height",
                  minimum=0.0, maximum=18.0, low=0.0, high=18.0, integer=False, on=True)
    world.ctrl.save(model.with_row(world.ctrl.modules(), "m1", widget))
    for name in ("m1", "m2"):
        tab = world.ctrl.tab(name)
        tab.layer_resolver = lambda row: raster if row.get("layer_id") == "R" else world.layer
        tab.isVisible = lambda: True
    world.raster, world.drawer, world.pixels = raster, drawer, None
    world.driver.raster_choice = lambda host_id, layer: world.pixels  # what the panels choose of the raster
    return world


def zone_rows(world):
    return [row for module in world.ctrl.modules() for row in module["rows"] if row["kind"] == "map_zone"]


def test_the_zone_of_a_raster_is_drawn_with_the_tool_of_filtermate(zoned):
    zoned.actions.act("m1", "zone", True)
    button = zoned.ctrl.tab("m1").actions.buttons["zone"]
    assert zoned.drawer.on and button.isChecked() and "Height" in button.toolTip()
    assert not any(zoned.tools[name].isChecked() for name in zoned.module.ZONE_TOOLS)
    zoned.drawer.drawn.emit("polygon")
    (row,) = zone_rows(zoned)
    assert (row["layer_id"], row["wkt"], row["area"], row["on"]) == ("R", *zoned.text, True)
    zoned.actions.refresh()
    assert zoned.drawer.outlines == [(zoned.text[0], "crs")] and zoned.touched == []


def test_the_zone_drawn_from_the_head_of_a_panel_of_the_page_shows_on_the_map(zoned):
    """6f: a panel on the page of the panels window, whose page of the dock does not show: the zone drawn with the
    button of its head shows on the map all the same (PanelActions.refresh), as long as the page is in view."""
    upper = zoned.ctrl.tab("m1")
    upper.isVisible = lambda: False
    upper._rows_elsewhere = lambda: True
    head = QtWidgets.QWidget()
    try:
        upper.actions.seat(head)
        zoned.actions.act("m1", "zone", True)
        zoned.drawer.drawn.emit("polygon")
        zoned.actions.refresh()
        assert zoned.drawer.outlines == [(zoned.text[0], "crs")]
        upper.in_view = lambda: False  # the window hidden, or its relations shown
        zoned.actions.refresh()
        assert zoned.drawer.outlines == []
    finally:
        upper.actions.seat(None)
        head.deleteLater()


def test_a_second_zone_takes_the_place_of_the_first_and_clearing_it_keeps_none(zoned):
    zoned.actions.act("m1", "zone", True)
    zoned.drawer.drawn.emit("polygon")
    zoned.text = ("Polygon ((5 5, 6 5, 6 6, 5 5))", 1.0)
    zoned.drawer.drawn.emit("polygon")
    assert [row["wkt"] for row in zone_rows(zoned)] == [zoned.text[0]]
    zoned.actions.clear_zone("m1")
    assert [row["wkt"] for row in zone_rows(zoned)] == [""] and zoned.drawer.outlines == []


def test_a_zone_beside_the_raster_says_so_and_keeps_nothing(zoned):
    zoned.actions.act("m1", "zone", True)
    zoned.text = ("", None)
    zoned.drawer.drawn.emit("polygon")
    assert zone_rows(zoned) == [] and "beside Height" in zoned.ctrl.tab("m1")._status.text()
    zoned.text = ("Polygon ((0 0, 1 0, 1 1, 0 0))", 5.5)
    zoned.drawer.drawn.emit("polygon")
    assert zone_rows(zoned) and "beside" not in zoned.ctrl.tab("m1")._status.text()


def test_a_zone_chooses_what_it_touches_in_the_layers_with_features(zoned):
    zoned.vectors = [zoned.layer]
    zoned.actions.act("m1", "zone", True)
    button = zoned.ctrl.tab("m1").actions.buttons["zone"]
    assert "Height" in button.toolTip() and "Places" in button.toolTip()
    zoned.drawer.drawn.emit("polygon")
    assert zoned.touched == ["L"] and len(zone_rows(zoned)) == 1
    assert zoned.driver.claims("L") == "module_m1"  # its selection is a choice of the duo, not one made elsewhere


def test_no_zone_is_kept_while_the_panel_is_edited_or_once_the_tool_is_left(zoned):
    zoned.actions.act("m1", "zone", True)
    zoned.actions.act("m1", "zone", False)
    assert zoned.tools["actionPan"].isChecked()
    zoned.drawer.drawn.emit("polygon")
    assert zone_rows(zoned) == []


def test_zoom_goes_to_the_zone_when_nothing_is_selected(zoned, monkeypatch):
    zoom, went = importlib.import_module(PKG + ".adapters.modules.result_zoom"), []
    monkeypatch.setattr(zoom, "zoom_to_zones", lambda zones, project, iface: went.append(zones) or True, raising=False)
    zoned.actions.act("m1", "zone", True)
    zoned.drawer.drawn.emit("polygon")
    zoned.actions.act("m1", "zoom", False)
    assert went == [[(zoned.text[0], "crs")]] and zoned.said.zoomed == []


def test_a_zone_no_widget_reads_goes_when_the_panels_are_saved_and_the_cross_takes_the_other(zoned):
    zoned.actions.act("m1", "zone", True)
    zoned.drawer.drawn.emit("polygon")
    held = zone_rows(zoned)[0]
    gone = dict(held, id="m1.w20", layer_id="gone", layer_name="Gone")  # of a raster no widget reads any more
    zoned.ctrl.save(model.with_row(zoned.ctrl.modules(), "m1", gone))
    assert [row["layer_id"] for row in zone_rows(zoned)] == ["R"]  # nothing would show it, and Filter would cut by it
    zoned.drawer.drawn.emit("polygon")
    assert [row["layer_id"] for row in zone_rows(zoned) if row["wkt"]] == ["R"]
    criteria = importlib.import_module(PKG + ".ui.controllers.panel_criteria").PanelCriteria(zoned.ctrl)
    criteria.drop("module_m1", held["id"])
    assert not [row for row in zone_rows(zoned) if row["wkt"]]


# --- the buttons of a duo, by what its layers are -----------------------------------------------------------------

def row_of(world, row_id):
    return next(row for module in world.ctrl.modules() for row in module["rows"] if row["id"] == row_id)


@pytest.fixture
def clouded(zoned, monkeypatch):
    """The duo reads a point cloud « LiDAR » alone: the list of its classes, and a section."""
    world = zoned
    cloud = types.SimpleNamespace(id=lambda: "C", name=lambda: "LiDAR", isSpatial=lambda: True, crs=lambda: "crs")
    monkeypatch.setattr(world.module, "is_point_cloud_layer", lambda layer: layer is cloud)
    monkeypatch.setattr(world.module.store, "layer_of", lambda row, project=None: (
        cloud if row.get("layer_id") == "C" else world.raster if row.get("layer_id") == "R" else world.layer))
    monkeypatch.setattr(world.module.cloud_cuts, "box_of", lambda layer: (0.0, 0.0, 100.0, 200.0))
    world.here, world.code = (50.0, 150.0), 6
    monkeypatch.setattr(world.module.PanelActions, "_in_layer", lambda actions, point, layer, searched=False: (
        types.SimpleNamespace(x=lambda: world.here[0], y=lambda: world.here[1]) if world.here else None))
    monkeypatch.setattr(world.module.PanelActions, "_class_under", lambda actions, layer, point: world.code)
    modules = [dict(module, rows=[row for row in module["rows"] if row.get("layer_id") != "R"])
               for module in world.ctrl.modules()]
    modules = model.with_row(modules, "m1", dict(
        id="m1.w11", kind="values", layer_id="C", layer_name="LiDAR", field="Classification", title="Classes",
        values=[2, 3, 5, 6], chosen=[2, 3, 5, 6], coding="las", on=True))
    modules = model.with_row(modules, "m1", dict(
        id="m1.w12", kind="cloud_cut", layer_id="C", layer_name="LiDAR", field="Z", title="Section", at=0.5,
        width=2.0, on=True))
    world.ctrl.save(modules)
    for name in ("m1", "m2"):
        world.ctrl.tab(name).layer_resolver = lambda row: cloud if row.get("layer_id") == "C" else world.layer
    world.cloud = cloud
    cut = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.zoned_selection")
    world.box = ("Polygon ((10 100, 60 100, 60 200, 10 200, 10 100))", 5000.0)
    monkeypatch.setattr(cut, "box_text", lambda geometry, crs, layer, context: world.box)
    zones = importlib.import_module(PKG + ".core.modules.map_zone")
    # The zones the card of a section crosses (WidgetsDriver.boxes): those of every panel, one choice for the project
    world.driver.boxes = lambda host_id, layer: zones.zones_of(
        [row for module in world.ctrl.modules() for row in module["rows"] if row.get("on", True)], layer.id())
    world.only = lambda *ids: monkeypatch.setattr(world.module.PanelActions, "shown", lambda actions, module_id: [
        layer for layer in (world.layer, world.raster, cloud) if layer.id() in ids])
    world.only("C")
    return world


def test_a_duo_of_features_shows_the_buttons_of_features(world):
    tab = world.ctrl.tab("m1")
    tab.isVisible = lambda: True
    tab.actions.set_tools(("zoom", "cut"))  # as another duo left it
    world.actions.refresh()
    assert tab.actions.tools() == FEATURES


# --- flash, and the buttons the user shows ------------------------------------------------------------------------

def flashing(world):
    """The map flashes what it is given; the layer reads the shapes of its selected features."""
    flashed = []
    world.canvas.flashGeometries = lambda shapes, crs, *rest: flashed.append((len(shapes), crs, rest[2:]))
    shape = types.SimpleNamespace(isEmpty=lambda: False)
    feature = types.SimpleNamespace(hasGeometry=lambda: True, geometry=lambda: shape)
    world.layer.selectedFeatureIds = lambda: set(world.said.selected)
    world.layer.getFeatures = lambda request: [feature for _ in world.said.selected]
    world.layer.crs = lambda: "EPSG:2154"
    return flashed


def test_flash_shows_what_is_chosen_as_identify_of_exploring(world):
    flashed, tab = flashing(world), world.ctrl.tab("m1")
    world.actions._say(tab, world.ctrl.modules()[0])
    button = tab.actions.buttons["flash"]
    assert tab.actions.tools()[2] == "flash" and button.isEnabled() and button.toolTip() == "Flash what is chosen"
    assert not button.isCheckable()
    world.actions.act("m1", "flash", False)
    assert flashed == [(2, "EPSG:2154", (6, 400))]
    assert world.said.zoomed == [] and not world.ctrl._panel_editing("module_m1")


def test_flash_is_off_while_nothing_is_chosen_and_says_so(world):
    flashed, tab = flashing(world), world.ctrl.tab("m1")
    world.said.selected = []
    world.actions._say(tab, world.ctrl.modules()[0])
    button = tab.actions.buttons["flash"]
    assert not button.isEnabled() and button.toolTip() == "Nothing is chosen to flash"
    world.actions.act("m1", "flash", False)
    assert flashed == [] and "Nothing is chosen to flash" in str(tab.status())


def test_flash_reads_at_most_the_features_the_map_can_flash(world, monkeypatch):
    flashed = flashing(world)
    asked = []
    world.said.selected = list(range(700))
    world.layer.getFeatures = lambda request: asked.append(request) or []
    monkeypatch.setattr(world.module, "MOST_FLASHED", 500)
    read = []
    monkeypatch.setattr(world.module, "QgsFeatureRequest", lambda: types.SimpleNamespace(
        setFilterFids=lambda ids: read.append(list(ids)) or types.SimpleNamespace(setNoAttributes=lambda: None)))
    assert world.actions.flash("m1") == 0 and flashed == []
    assert read == [list(range(500))] and len(asked) == 1


def entries(menu):
    return {action.objectName(): action for action in menu.actions() if action.objectName()}


def margin_menu(world, name="zoom"):
    tab = world.ctrl.tab("m1")
    tab.isVisible = lambda: True  # no window is shown here: the margins in view are said again after a choice
    world.actions._say(tab, world.ctrl.modules()[0])
    menu = world.actions._menu("m1", name, QtCore.QPoint(0, 0))
    mine = menu.findChild(QtWidgets.QMenu, "menu_module_actions_panel")
    kind = menu.findChild(QtWidgets.QMenu, "menu_module_actions_features")
    return menu, mine, kind


def test_a_right_click_on_a_button_chooses_the_buttons_of_the_panel(world):
    menu, mine, kind = margin_menu(world)
    shown = entries(mine)
    assert [name for name in shown if shown[name].isChecked()] == ["action_margin_" + name for name in FEATURES]
    assert mine.title() == "Buttons of this panel" and kind.title() == "Buttons of every panel of vector layers"
    assert menu.findChild(QtWidgets.QMenu, "menu_module_actions_raster") is None
    shown["action_margin_follow"].trigger()
    menu.close()
    tab = world.ctrl.tab("m1")
    world.actions._say(tab, world.ctrl.modules()[0])
    assert world.ctrl.modules()[0]["margin"] == {"follow": False}
    assert tab.actions.tools() == ("zoom", "pick", "flash", "zone", "layer")
    assert not world.ctrl._panel_editing("module_m1")


def test_the_agent_shows_and_hides_the_buttons_as_the_menu_does_for_both_panels_of_the_duo(world):
    """set_module with ``margin``: several at once, one choice for the duo, forgotten when none is named."""
    world.ctrl.save(world.actions.with_buttons(world.ctrl.modules(), "m1", {"follow": False, "layer": False}))
    assert [module["margin"] for module in world.ctrl.modules()] == [{"follow": False, "layer": False}] * 2
    assert world.actions.buttons("m1") == (FEATURES, ("zoom", "pick", "flash", "zone"))
    world.actions._say(world.ctrl.tab("m1"), world.ctrl.modules()[0])
    assert world.ctrl.tab("m1").actions.tools() == ("zoom", "pick", "flash", "zone")
    world.ctrl.save(world.actions.with_buttons(world.ctrl.modules(), "m1", {}))
    assert not any("margin" in module for module in world.ctrl.modules())
    assert world.actions.buttons("m1") == (FEATURES, FEATURES)


def test_more_opens_the_choice_of_the_buttons_as_a_right_click_does(world):
    tab = world.ctrl.tab("m1")
    tab.isVisible = lambda: True
    world.actions._say(tab, world.ctrl.modules()[0])
    opened = []
    world.actions._menu = lambda module_id, name, place: opened.append((module_id, name))
    QTest.mouseClick(tab.actions.buttons["more"], QtCore.Qt.MouseButton.LeftButton)
    assert opened == [("m1", "more")]
    del world.actions._menu
    menu, mine, kind = margin_menu(world, "more")
    assert [action.menu() for action in menu.actions() if action.menu() is not None] == [mine, kind]
    assert "action_margin_more" not in entries(mine) and "action_margin_more" not in entries(kind)
    assert list(entries(mine)) == ["action_margin_" + name for name in FEATURES]


def test_zoom_and_follow_of_a_panel_of_features_are_named_as_those_of_exploring(world):
    _menu, mine, kind = margin_menu(world)
    for menu in (mine, kind):
        said = {name: action.text() for name, action in entries(menu).items()}
        assert said["action_margin_zoom"] == "Zoom to the selected features"
        assert said["action_margin_follow"] == "Follow the features on the map"
        assert said["action_margin_pick"] == "Choose on the map" and said["action_margin_flash"] == "Flash"


def test_the_last_button_shown_cannot_be_hidden_and_the_panel_goes_back_to_its_kind(world):
    world.ctrl.save(model.changed_module(world.ctrl.modules(), "m1", margin={
        name: False for name in FEATURES if name != "zoom"}))
    _menu, mine, _kind = margin_menu(world)
    shown = entries(mine)
    assert world.ctrl.tab("m1").actions.tools() == ("zoom",)
    assert shown["action_margin_zoom"].isChecked() and not shown["action_margin_zoom"].isEnabled()
    back = next(action for action in mine.actions() if action.text() == "As for every panel of its layers")
    assert back.isEnabled()
    back.trigger()
    assert "margin" not in world.ctrl.modules()[0]
    world.actions._say(world.ctrl.tab("m1"), world.ctrl.modules()[0])
    assert world.ctrl.tab("m1").actions.tools() == FEATURES


def test_a_button_hidden_for_a_kind_of_layer_goes_from_every_panel_of_that_kind_unless_one_shows_it(world):
    _menu, mine, kind = margin_menu(world)
    entries(kind)["action_margin_layer"].trigger()
    assert world.said.kinds == {"features": {"layer": False}}
    tab = world.ctrl.tab("m1")
    world.actions._say(tab, world.ctrl.modules()[0])
    assert tab.actions.tools() == ("zoom", "pick", "flash", "follow", "zone")
    _menu, mine, kind = margin_menu(world)
    assert not entries(kind)["action_margin_layer"].isChecked()
    entries(mine)["action_margin_layer"].trigger()  # this panel shows it all the same
    world.actions._say(tab, world.ctrl.modules()[0])
    assert tab.actions.tools() == FEATURES and world.ctrl.modules()[0]["margin"] == {"layer": True}
    _menu, _mine, kind = margin_menu(world)
    entries(kind)["action_margin_layer"].trigger()  # shown again for the kind: no choice is kept
    assert world.said.kinds == {"features": {}}


def test_the_choice_of_a_kind_is_read_from_and_written_to_the_configuration_of_the_dock(world):
    dock = world.ctrl._dock
    _menu, _mine, kind = margin_menu(world)
    assert world.said.read and all(found is dock for found in world.said.read)
    entries(kind)["action_margin_layer"].trigger()
    assert world.said.written == [("features", {"layer": False}, dock)]


def test_a_change_of_the_configuration_reaches_the_margins_open_as_a_right_click_does(world):
    """The Configuration tab, the agent or a configuration read again from its file changed the setting."""
    tab = world.ctrl.tab("m1")
    tab.isVisible = lambda: True
    world.actions._say(tab, world.ctrl.modules()[0])
    assert tab.actions.tools() == FEATURES
    world.said.kinds["features"] = {"follow": False, "layer": False}
    assert tab.actions.tools() == FEATURES  # nothing is read again until the dock says so
    world.actions.kind_choices_changed()
    assert tab.actions.tools() == ("zoom", "pick", "flash", "zone")
    world.ctrl.save(model.changed_module(world.ctrl.modules(), "m1", margin={"layer": True}))  # the panel wins
    world.actions.kind_choices_changed()
    assert tab.actions.tools() == ("zoom", "pick", "flash", "zone", "layer")
    world.said.kinds.clear()
    world.ctrl.save(model.changed_module(world.ctrl.modules(), "m1", margin={}))
    world.actions.kind_choices_changed()
    assert tab.actions.tools() == FEATURES


def test_a_choice_that_cannot_be_kept_holds_in_the_choices_in_use_not_in_a_stale_copy(world, monkeypatch):
    """The write fails (the configuration cannot be saved now): the margins still follow the choice, in this session;
    the choices read again meanwhile (a change of the configuration) are the ones it lands in."""
    defaults = importlib.import_module(PKG + ".adapters.modules.margin_defaults")

    def refuse(kind, choice, dock=None):
        world.actions.kind_choices_changed()  # the configuration changed meanwhile: the choices are read again
        raise OSError("config.json is read only")

    monkeypatch.setattr(defaults, "write", refuse)
    tab = world.ctrl.tab("m1")
    tab.isVisible = lambda: True
    world.actions._say(tab, world.ctrl.modules()[0])
    world.actions._show_kind("features", "layer", False)
    assert world.actions._kind_choices() == {"features": {"layer": False}}
    assert tab.actions.tools() == ("zoom", "pick", "flash", "follow", "zone")
    world.actions._show_kind("features", "layer", True)
    assert world.actions._kind_choices() == {} and tab.actions.tools() == FEATURES


def test_a_button_hidden_while_its_tool_is_held_puts_the_tool_away(world):
    world.actions.act("m1", "pick", True)
    assert world.tools["actionSelect"].isChecked() and world.actions._tool is not None
    _menu, mine, _kind = margin_menu(world, "pick")
    entries(mine)["action_margin_pick"].trigger()
    assert world.actions._tool is None and "pick" not in world.ctrl.tab("m1").actions.tools()


def test_the_buttons_are_those_of_the_layers_as_soon_as_the_margin_shows(clouded):
    tab = clouded.ctrl.tab("m1")
    tab.actions.set_shown(False)
    tab.actions.set_tools(FEATURES)
    tab.actions.set_shown(True)  # no turn of the status is waited for
    QTest.qWait(20)
    assert tab.actions.tools() == ("zoom", "follow", "drop", "object", "zone", "cut")


def test_a_duo_of_a_raster_takes_the_pipette_and_the_zone_and_writes_the_pixels_it_keeps(zoned, monkeypatch):
    tab, read = zoned.ctrl.tab("m1"), [zoned.raster]
    monkeypatch.setattr(zoned.module.PanelActions, "shown", lambda actions, module_id: list(read))
    zoned.actions.refresh()
    assert tab.actions.tools() == ("zoom", "follow", "drop", "object", "zone", "layer")
    drop = tab.actions.buttons["drop"]
    assert drop.isEnabled() and drop.toolTip() == "Pipette: Height"
    zoned.vectors, read[:] = [zoned.layer], [zoned.layer, zoned.raster]  # features too
    zoned.actions.refresh()
    assert tab.actions.tools() == ("zoom", "pick", "flash", "follow", "drop", "object", "zone", "layer")
    # Features and pixels: what is chosen is not features alone, the words are those of the panels
    assert tab.actions.buttons["zoom"].toolTip() == "Zoom to what is chosen"
    assert tab.actions.buttons["follow"].toolTip() == "Follow the choice: the map goes to it each time it changes"


def test_a_duo_of_a_point_cloud_takes_the_pipette_the_zone_and_the_place_of_its_section(clouded):
    tab = clouded.ctrl.tab("m1")
    clouded.actions.refresh()
    assert tab.actions.tools() == ("zoom", "follow", "drop", "object", "zone", "cut")
    buttons = tab.actions.buttons
    assert buttons["drop"].toolTip() == "Pipette: LiDAR" and buttons["cut"].toolTip() == "Move the section: LiDAR"
    assert buttons["follow"].toolTip() == "Follow the choice: the map goes to it each time it changes"
    assert buttons["zone"].toolTip() == "Draw a zone: LiDAR"
    assert buttons["drop"].isEnabled() and buttons["zone"].isEnabled() and buttons["cut"].isEnabled()


def test_the_pipette_and_the_section_say_what_they_miss(clouded):
    ctrl = clouded.ctrl
    ctrl.save([dict(module, rows=[row for row in module["rows"] if row.get("layer_id") != "C" or row["kind"] == "range"])
               for module in ctrl.modules()])
    clouded.actions.refresh()
    buttons = ctrl.tab("m1").actions.buttons
    assert not buttons["drop"].isEnabled() and "no range of a raster nor list of classes" in buttons["drop"].toolTip()
    assert not buttons["cut"].isEnabled() and "no section" in buttons["cut"].toolTip()


# --- the pipette --------------------------------------------------------------------------------------------------

def test_the_pipette_sets_the_range_of_a_raster_around_the_value_clicked(zoned, monkeypatch):
    rows = importlib.import_module(PKG + ".adapters.modules.raster_rows")
    read = []
    monkeypatch.setattr(rows, "value_under", lambda layer, point, crs, context, base=None: (
        read.append((layer.id(), point, crs, context)) or (7.25, point)))
    zoned.actions.act("m1", "drop", True)
    button = zoned.ctrl.tab("m1").actions.buttons["drop"]
    assert zoned.drawer.pointing and button.isChecked() and not zoned.drawer.on
    zoned.drawer.clicked.emit("point")
    row = row_of(zoned, "m1.w9")
    assert (row["low"], row["high"]) == (6.5, 8.0) and read == [("R", "point", "map crs", "context")]
    assert next(held for held in zoned.ctrl.tab("m1").widgets() if held["id"] == "m1.w9")["low"] == 6.5
    assert not zoned.ctrl.tab("m1")._status.property("error")


def test_a_click_where_the_raster_has_no_value_says_so_and_sets_nothing(zoned, monkeypatch):
    rows = importlib.import_module(PKG + ".adapters.modules.raster_rows")
    monkeypatch.setattr(rows, "value_under", lambda layer, point, crs, context, base=None: None)
    zoned.actions.act("m1", "drop", True)
    zoned.drawer.clicked.emit("point")
    row, status = row_of(zoned, "m1.w9"), zoned.ctrl.tab("m1")._status
    assert (row["low"], row["high"]) == (0.0, 18.0)
    assert status.text() == "Nothing to read under the click in Height." and status.property("error")
    monkeypatch.setattr(rows, "value_under", lambda layer, point, crs, context, base=None: (3.0, point))
    zoned.drawer.clicked.emit("point")
    assert row_of(zoned, "m1.w9")["low"] == 2.25 and not status.property("error")


def test_the_pipette_ticks_the_class_clicked_in_a_cloud_and_unticks_it_at_the_next_click(clouded):
    clouded.actions.act("m1", "drop", True)
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w11")["chosen"] == [6]
    clouded.code = 2
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w11")["chosen"] == [2, 6]
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w11")["chosen"] == [6]
    clouded.code = 9
    clouded.drawer.clicked.emit("point")
    status = clouded.ctrl.tab("m1")._status
    assert row_of(clouded, "m1.w11")["chosen"] == [6] and status.text() == "9 is not in the list “Classes”."
    clouded.code = None
    clouded.drawer.clicked.emit("point")
    assert status.text() == "Nothing to read under the click in LiDAR."


def test_what_is_selected_while_the_pipette_is_held_is_no_choice_of_the_duo(zoned):
    zoned.vectors = [zoned.layer]
    zoned.actions.act("m1", "drop", True)
    click_map(zoned)
    assert zoned.driver.claims("L") is None
    zoned.driver.user_selected.emit("L")
    assert kept(zoned) == []


def test_no_point_is_taken_while_the_panel_is_edited_or_once_the_tool_is_left(clouded, monkeypatch):
    clouded.actions.act("m1", "drop", True)
    edited = [True]
    monkeypatch.setattr(clouded.module.PanelActions, "_edited", lambda actions, module_id: edited[0])
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w11")["chosen"] == [2, 3, 5, 6]
    edited[0] = False
    clouded.actions.act("m1", "drop", False)
    assert clouded.tools["actionPan"].isChecked() and clouded.actions._tool is None
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w11")["chosen"] == [2, 3, 5, 6]
    clouded.actions.act("m1", "drop", True)
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w11")["chosen"] == [6]  # in hand again, and the panel no longer edited


def test_a_click_for_a_panel_out_of_view_is_not_taken_and_its_tool_leaves_the_map(clouded):
    clouded.actions.act("m1", "drop", True)
    clouded.ctrl.tab("m1").in_view = lambda: False  # the dock closed, or another panel over it
    clouded.tools["actionPan"].checked = False
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w11")["chosen"] == [2, 3, 5, 6]
    assert clouded.actions._tool is None and clouded.tools["actionPan"].isChecked()


def test_a_panel_gone_takes_its_tool_off_the_map(clouded):
    clouded.actions.act("m1", "cut", True)
    clouded.tools["actionPan"].checked = False
    clouded.actions.forget("m2")  # another one: the tool stays
    assert clouded.actions._tool is not None and not clouded.tools["actionPan"].isChecked()
    clouded.actions.forget("m1")
    assert clouded.actions._tool is None and clouded.tools["actionPan"].isChecked()


def test_a_tool_of_filtermate_back_on_the_map_with_no_panel_is_put_away(clouded):
    clouded.actions.act("m1", "drop", True)
    clouded.drawer.pointing = False  # another tool of QGIS took the map
    clouded.actions._tool_checked()
    assert clouded.actions._tool is None
    clouded.tools["actionPan"].checked = False
    clouded.drawer.pointing = True  # and gave it back to the one it found there
    clouded.actions._tool_checked()
    assert clouded.tools["actionPan"].isChecked()
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w11")["chosen"] == [2, 3, 5, 6]


def test_a_tool_whose_button_goes_with_the_layers_of_the_duo_is_put_away(clouded):
    tab = clouded.ctrl.tab("m1")
    tab.isVisible = lambda: True
    clouded.actions.act("m1", "cut", True)
    assert tab.actions.buttons["cut"].isChecked()
    clouded.tools["actionPan"].checked = False
    clouded.only("L")  # the duo reads its layer of features alone now
    clouded.actions.refresh()
    assert "cut" not in tab.actions.tools() and clouded.actions._tool is None
    assert clouded.tools["actionPan"].isChecked() and not tab.actions.buttons["cut"].isChecked()


def test_a_button_left_pressed_by_a_panel_out_of_view_does_not_put_away_the_tool_of_another(clouded):
    clouded.actions.act("m1", "drop", True)
    clouded.tools["actionPan"].checked = False
    clouded.actions.act("m2", "drop", False)
    assert clouded.actions._tool == ("m1", "drop", "") and not clouded.tools["actionPan"].isChecked()


def test_the_pipette_sets_every_list_of_the_classes_of_the_cloud(clouded):
    ctrl = clouded.ctrl
    ctrl.save(model.with_row(ctrl.modules(), "m2", dict(
        id="m2.w31", kind="values", layer_id="C", layer_name="LiDAR", field="Classification", title="Classes below",
        values=[2, 6], chosen=[2, 6], coding="las", on=True)))
    ctrl.tab("m2").layer_resolver = ctrl.tab("m1").layer_resolver
    clouded.actions.act("m1", "drop", True)
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w11")["chosen"] == [6] and row_of(clouded, "m2.w31")["chosen"] == [6]
    clouded.code = 3  # a class the second list does not have: the first one takes it, and nothing is said
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w11")["chosen"] == [3, 6] and row_of(clouded, "m2.w31")["chosen"] == [6]
    assert not ctrl.tab("m1")._status.property("error")


# --- the place of a section ---------------------------------------------------------------------------------------

def test_the_section_passes_through_the_point_clicked(clouded):
    clouded.actions.act("m1", "cut", True)
    button = clouded.ctrl.tab("m1").actions.buttons["cut"]
    assert clouded.drawer.pointing and button.isChecked()
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w12")["at"] == 0.25 and not clouded.drawer.marked  # 150 of a cloud from 0 to 200
    assert clouded.ctrl.tab("m1").control("m1.w12").handle.value() == 25
    clouded.here = (50.0, 33.3)
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w12")["at"] == 0.83  # a place of its handle


def test_a_click_beside_the_cloud_moves_no_section_and_says_so(clouded):
    clouded.actions.act("m1", "cut", True)
    clouded.here = (150.0, 150.0)
    clouded.drawer.clicked.emit("point")
    status = clouded.ctrl.tab("m1")._status
    assert row_of(clouded, "m1.w12")["at"] == 0.5 and status.text() == "The click is beside LiDAR."
    clouded.here = None  # out of what the CRS of the cloud covers
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w12")["at"] == 0.5 and status.text() == "The click is beside LiDAR."


# --- the zone of a point cloud ------------------------------------------------------------------------------------

def test_the_zone_of_a_point_cloud_is_the_box_around_what_is_drawn(clouded):
    clouded.actions.act("m1", "zone", True)
    assert clouded.drawer.on and clouded.ctrl.tab("m1").actions.buttons["zone"].isChecked()
    assert not any(clouded.tools[name].isChecked() for name in clouded.module.ZONE_TOOLS)  # no feature to select
    clouded.drawer.drawn.emit("polygon")
    (row,) = zone_rows(clouded)
    assert (row["layer_id"], row["field"], row["wkt"], row["area"]) == ("C", "XY", *clouded.box)
    condition = importlib.import_module(PKG + ".core.modules.kinds").get("map_zone").condition(row, str, str)
    assert condition == "X >= 10 AND X <= 60 AND Y >= 100 AND Y <= 200"  # what Filter writes to the cloud
    clouded.actions.refresh()
    assert clouded.drawer.outlines == [(clouded.box[0], "crs")] and clouded.touched == []
    clouded.actions.clear_zone("m1")
    assert [row["wkt"] for row in zone_rows(clouded)] == [""] and clouded.drawer.outlines == []


def test_a_zone_beside_the_cloud_says_so_and_keeps_nothing(clouded):
    clouded.actions.act("m1", "zone", True)
    clouded.box = ("", None)
    clouded.drawer.drawn.emit("polygon")
    assert zone_rows(clouded) == [] and "beside LiDAR" in clouded.ctrl.tab("m1")._status.text()


def test_a_zone_is_kept_by_the_raster_as_drawn_and_by_the_cloud_as_a_box(clouded):
    ctrl = clouded.ctrl
    ctrl.save(model.with_row(ctrl.modules(), "m2", dict(
        id="m2.w9", kind="range", layer_id="R", layer_name="Height", field="@1", title="Height", minimum=0.0,
        maximum=18.0, low=0.0, high=18.0, integer=False, on=True)))
    for name in ("m1", "m2"):
        ctrl.tab(name).layer_resolver = lambda row: clouded.raster if row.get("layer_id") == "R" else clouded.cloud
    clouded.only("R", "C")
    clouded.actions.act("m1", "zone", True)
    assert ctrl.tab("m1").actions.buttons["zone"].toolTip() == "Draw a zone: Height · LiDAR"
    clouded.drawer.drawn.emit("polygon")
    held = {row["layer_id"]: (row["field"], row["wkt"]) for row in zone_rows(clouded)}
    assert held == {"R": ("@", clouded.text[0]), "C": ("XY", clouded.box[0])}


def test_the_section_goes_across_the_zone_drawn_for_its_cloud(clouded):
    clouded.actions.act("m1", "zone", True)
    clouded.drawer.drawn.emit("polygon")  # from 100 to 200 north, of a cloud from 0 to 200
    clouded.actions.act("m1", "cut", True)
    clouded.here = (50.0, 175.0)
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w12")["at"] == 0.25  # a quarter of the way down the zone; 0.125 of the cloud
    clouded.here = (80.0, 40.0)  # in the cloud, south of the zone: as near as the zone lets it
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w12")["at"] == 1.0 and not clouded.ctrl.tab("m1")._status.property("error")
    clouded.actions.clear_zone("m1")
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w12")["at"] == 0.8  # 40 of the whole cloud again


def test_a_click_places_the_section_across_the_zones_its_card_crosses(clouded):
    wkt, asked = "Polygon ((0 100, 100 100, 100 200, 0 200, 0 100))", []  # kept by a panel out of the duo
    clouded.driver.boxes = lambda host_id, layer: asked.append((host_id, layer.id())) or [wkt]
    clouded.actions.act("m1", "cut", True)
    clouded.here = (50.0, 175.0)
    clouded.drawer.clicked.emit("point")
    assert asked == [("module_m1", "C")] and row_of(clouded, "m1.w12")["at"] == 0.25


def test_a_zone_kept_as_one_of_a_raster_is_one_of_the_cloud_once_drawn_again(clouded):
    ctrl = clouded.ctrl
    clouded.actions.act("m1", "zone", True)
    clouded.drawer.drawn.emit("polygon")
    held = zone_rows(clouded)[0]
    ctrl.save(model.with_row(ctrl.modules(), "m1", dict(held, field="@")))  # as a version without the zone of a cloud
    clouded.drawer.drawn.emit("polygon")
    assert [(row["field"], row["wkt"]) for row in zone_rows(clouded)] == [("XY", clouded.box[0])]


def test_the_pipette_and_the_section_share_their_tool_and_each_keeps_its_button(clouded):
    clouded.actions.act("m1", "drop", True)
    clouded.actions.act("m1", "cut", True)
    buttons = clouded.ctrl.tab("m1").actions.buttons
    assert buttons["cut"].isChecked() and not buttons["drop"].isChecked()
    clouded.drawer.clicked.emit("point")
    assert row_of(clouded, "m1.w12")["at"] == 0.25 and row_of(clouded, "m1.w11")["chosen"] == [2, 3, 5, 6]


# --- the object clicked in a raster, made the zone of the duo -----------------------------------------------------

class Shape:
    """A geometry of QGIS, as far as the margin reads it."""

    def __init__(self, empty=False):
        self.empty = empty

    def isEmpty(self):  # noqa: N802 - QGIS name
        return self.empty


@pytest.fixture
def outlined(zoned, monkeypatch):
    """A click in the raster; SAM is not on the machine unless a test puts it there."""
    world, found, started = zoned, [], []
    objects = importlib.import_module(PKG + ".adapters.modules.raster_object")
    world.raster.extent = lambda: types.SimpleNamespace(contains=lambda point: point != "beside")
    monkeypatch.setattr(world.module.PanelActions, "_in_layer", lambda actions, point, layer, searched=False: point)
    monkeypatch.setattr(world.module.PanelActions, "_to_map", lambda actions, shape, layer: shape)
    monkeypatch.setattr(world.module.PanelActions, "_visible_side", lambda actions, layer: 120.0)
    world.sam, world.shape, world.truncated, world.queued = None, Shape(), False, False
    monkeypatch.setattr(objects, "ready", lambda: world.sam is not None)
    monkeypatch.setattr(objects, "model", lambda: world.sam)
    monkeypatch.setattr(objects, "patch", lambda layer, x, y, chosen: found.append((layer, x, y, chosen))
                        or objects.Patch(world.shape, world.truncated))

    def start(layer, x, y, side, sam, done):
        task = types.SimpleNamespace(layer_id=layer.id(), at=(x, y), x=x, y=y, side=side, sam=sam, done=done,
                                     failure="", geometry=Shape(), canceled=False, stopped=False)
        task.isCanceled, task.cancel = lambda: task.canceled, lambda: setattr(task, "canceled", True)
        if world.queued:  # a QgsTask still in the queue of QGIS: no QgsTask.Running
            task.status = lambda: "queued"
        started.append(task)
        return task
    monkeypatch.setattr(objects, "start", start)
    monkeypatch.setattr(world.ctrl._project, "mapLayer", lambda layer_id: world.raster if layer_id == "R" else None,
                        raising=False)
    world.found, world.started = found, started
    return world


def point(x, y):
    return types.SimpleNamespace(x=lambda: x, y=lambda: y)


def status(world, module_id="m1"):
    return world.ctrl.tab(module_id)._status.text()


def test_the_object_clicked_in_a_raster_is_outlined_by_its_colour_and_made_the_zone(outlined):
    button = outlined.ctrl.tab("m1").actions.buttons["object"]
    outlined.actions.refresh()
    assert button.isEnabled() and button.toolTip() == "Outline an object by its colour: Height"
    outlined.actions.act("m1", "object", True)
    assert button.isChecked() and outlined.drawer.pointing
    outlined.pixels = pixels_of(3.0)  # the patch of what the panels keep, when they keep the pixel clicked
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    assert outlined.found == [(outlined.raster, 4.0, 5.0, outlined.pixels)]
    (row,) = zone_rows(outlined)
    assert (row["layer_id"], row["wkt"], row["area"]) == ("R", *outlined.text)
    assert not outlined.drawer.marked  # its outline is drawn where the point was
    assert status(outlined) == "Changes to apply · click Filter"  # a zone, as one drawn by hand
    assert outlined.drawer.pointing and button.isChecked()  # the next click outlines another one


def test_no_object_under_the_click_or_a_click_beside_the_raster_says_so(outlined):
    outlined.actions.act("m1", "object", True)
    outlined.shape = Shape(empty=True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    assert zone_rows(outlined) == [] and status(outlined) == "No object under the click in Height."
    outlined.drawer.clicked.emit("beside")
    assert status(outlined) == "The click is beside Height." and len(outlined.found) == 1


def test_sam_outlines_the_object_in_the_background_and_the_last_click_wins(outlined):
    outlined.sam = "SAM 2.1"
    button = outlined.ctrl.tab("m1").actions.buttons["object"]
    outlined.actions.refresh()
    assert button.toolTip() == "Outline an object with SAM 2.1: Height"
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    outlined.drawer.clicked.emit(point(6.0, 7.0))
    first, last = outlined.started
    assert first.canceled and not last.canceled and outlined.found == []
    assert (last.layer_id, last.at, last.side, last.sam) == ("R", (6.0, 7.0), 120.0, "SAM 2.1")
    assert status(outlined) == "Preparing the segmentation of this area…"
    first.done(first, True)  # it ended before it heard it was stopped: not heard
    assert zone_rows(outlined) == []
    last.done(last, True)
    (row,) = zone_rows(outlined)
    assert row["wkt"] == outlined.text[0] and status(outlined) == "Changes to apply · click Filter"
    assert not outlined.drawer.marked


def test_what_sam_misses_or_fails_is_said_and_a_cancel_is_not(outlined):
    outlined.sam = "SAM 2.1"
    outlined.actions.act("m1", "object", True)
    for failure, geometry, result, said in (
            ("", Shape(empty=True), True, "No object under the click in Height."),
            ("no memory", Shape(), False, "The segmentation of this area failed: no memory")):
        outlined.drawer.clicked.emit(point(4.0, 5.0))
        task = outlined.started[-1]
        task.failure, task.geometry = failure, geometry
        task.done(task, result)
        assert status(outlined) == said and zone_rows(outlined) == []
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    task = outlined.started[-1]
    task.canceled = True
    task.done(task, False)
    assert status(outlined) == "" and zone_rows(outlined) == []


def test_an_object_awaited_for_a_project_gone_or_a_raster_removed_is_no_zone(outlined, monkeypatch):
    outlined.sam = "SAM 2.1"
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    task = outlined.started[-1]
    outlined.actions.forget()  # another project
    assert task.canceled
    task.done(task, True)
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    task = outlined.started[-1]
    monkeypatch.setattr(outlined.ctrl._project, "mapLayer", lambda layer_id: None, raising=False)
    task.done(task, True)
    assert zone_rows(outlined) == []


def out_of_view(world, module_id="m1"):
    """The window no longer shows the half that holds the margin: the other half takes it, the tool in hand with it."""
    tab = world.ctrl.tab(module_id)
    tab.in_view, tab.hidden_by_window = (lambda: False), (lambda: True)
    world.actions.place()  # as the window says it (PanelsWindow._seen)
    assert world.actions._tool[0] != module_id


def test_the_point_clicked_goes_with_its_object_though_the_tool_went_to_the_other_half_meanwhile(outlined):
    """SAM takes some seconds: a half folded or a window hidden meanwhile left the mark of the click on the map, beside
    the outline of the object."""
    outlined.sam = "SAM 2.1"
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    outlined.drawer.marked = True  # as the tool marks the point clicked
    out_of_view(outlined)
    (task,) = outlined.started
    task.done(task, True)
    assert [row["wkt"] for row in zone_rows(outlined)] == [outlined.text[0]]
    assert outlined.actions._tool[:2] == ("m2", "object") and not outlined.drawer.marked


def test_what_sam_misses_is_said_in_the_half_in_view(outlined):
    outlined.sam = "SAM 2.1"
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    out_of_view(outlined)
    task = outlined.started[-1]
    task.failure = "no memory"
    task.done(task, False)
    assert status(outlined, "m2") == "The segmentation of this area failed: no memory"
    assert status(outlined, "m1") == ""  # « Preparing the segmentation… » goes all the same


def test_the_mark_of_another_button_or_of_another_duo_stays_when_an_object_comes_late(outlined):
    outlined.sam = "SAM 2.1"
    for held in (("m1", "drop"), ("m3", "object")):  # the pipette since, or the object of other panels
        outlined.actions.act("m1", "object", True)
        outlined.drawer.clicked.emit(point(4.0, 5.0))
        outlined.actions._tool = held + (outlined.module.OWN,)
        outlined.drawer.marked = True  # by its click
        task = outlined.started[-1]
        task.done(task, True)
        assert len(zone_rows(outlined)) == 1 and outlined.drawer.marked, held


def test_a_task_still_queued_is_flagged_not_cancelled_and_held_until_its_callback(outlined):
    outlined.sam, outlined.queued = "SAM 2.1", True
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    outlined.drawer.clicked.emit(point(6.0, 7.0))
    first, last = outlined.started
    assert first.stopped and not first.canceled and not last.stopped  # QGIS 3.22 crashes on a queued task cancelled
    assert outlined.actions._running == [first, last]  # ... and on one whose last Python reference goes
    first.done(first, False)
    assert outlined.actions._running == [last] and status(outlined) == "Preparing the segmentation of this area…"
    last.done(last, True)
    assert outlined.actions._running == [] and len(zone_rows(outlined)) == 1


def test_an_object_sam_outlines_late_is_the_choice_of_its_duo_whatever_tool_is_held(outlined, monkeypatch):
    outlined.sam, outlined.vectors, claimed = "SAM 2.1", [outlined.layer], []
    monkeypatch.setattr(outlined.module.PanelActions, "_touch", staticmethod(
        lambda layer, geometry, crs, context: claimed.append(outlined.driver.claims(layer.id()))))
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    task = outlined.started[-1]
    outlined.actions.act("m1", "object", False)  # the tool is put down before SAM ends
    task.done(task, True)
    assert claimed == ["module_m1"] and len(zone_rows(outlined)) == 1  # its charts keep their picks
    assert outlined.driver.claims("L") is None  # a selection made by hand afterwards is no choice of the duo


def test_a_zone_drawn_or_cleared_or_a_click_beside_leaves_the_object_awaited_unheard(outlined):
    outlined.sam = "SAM 2.1"
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    task, drawn = outlined.started[-1], outlined.text[0]
    outlined.actions.act("m1", "zone", True)
    outlined.drawer.drawn.emit("polygon")
    outlined.text = ("Polygon ((7 7, 8 7, 8 8, 7 7))", 0.5)  # the outline of the object, were it heard
    task.done(task, True)
    assert task.stopped and [row["wkt"] for row in zone_rows(outlined)] == [drawn]
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    task = outlined.started[-1]
    outlined.actions.clear_zone("m1")
    task.done(task, True)
    assert task.stopped and [row["wkt"] for row in zone_rows(outlined)] == [""]
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    task = outlined.started[-1]
    outlined.drawer.clicked.emit("beside")
    task.done(task, True)
    assert task.stopped and [row["wkt"] for row in zone_rows(outlined)] == [""]
    assert status(outlined) == "The click is beside Height."


def test_a_raster_sam_cannot_look_at_says_so(outlined, monkeypatch):
    outlined.sam = "SAM 2.1"

    def refuse(layer, x, y, side, sam, done):
        raise RuntimeError("its source cannot be opened again")
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.modules.raster_object"), "start", refuse)
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    assert status(outlined) == "This raster cannot be segmented" and outlined.actions._outlining == {}
    assert outlined.actions._running == [] and zone_rows(outlined) == []


def test_an_object_too_large_or_a_raster_its_colour_cannot_be_read_in_says_so(outlined, monkeypatch):
    outlined.actions.act("m1", "object", True)
    outlined.truncated = True  # its outline would be the side of the pixels read around the click
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    assert zone_rows(outlined) == [] and status(outlined) == "The object clicked in Height is too large: draw a zone."
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.modules.raster_object"), "patch",
                        lambda layer, x, y, chosen: 1 / 0)  # what the provider of the raster raises
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    assert zone_rows(outlined) == [] and status(outlined) == "No object under the click in Height."


# --- the object clicked in a point cloud: its points chosen -----------------------------------------------------

class Box:
    """A rectangle of QGIS, as far as the margin reads it."""

    def __init__(self, *sides):
        self.sides = list(sides)

    def grow(self, by):
        west, south, east, north = self.sides
        self.sides = [west - by, south - by, east + by, north + by]


class Building(Shape):
    """The points of one class around a click, as ``point_cloud_objects.clicked_object`` outlines them."""

    def boundingBox(self):  # noqa: N802 - QGIS name
        return Box(40.0, 140.0, 60.0, 160.0)


@pytest.fixture
def picked(clouded, monkeypatch):
    """A click in the cloud: the class drawn there is 6, the building of that class around it 20 m a side."""
    world, read, boxed = clouded, [], []
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")
    world.found = types.SimpleNamespace(geometry=Building(), truncated=False, message="", cell_size=0.5)
    monkeypatch.setattr(objects, "clicked_object", lambda layer, x, y, code, seed_radius=0.0: read.append(
        (layer, x, y, code, seed_radius)) or world.found)
    world.code_in_copy = 5
    monkeypatch.setattr(objects, "class_under", lambda layer, x, y, radius=0.0: world.code_in_copy)
    world.reader = world.cloud
    monkeypatch.setattr(world.module.PanelActions, "_cloud_reader", lambda actions, cloud: world.reader)
    monkeypatch.setattr(world.module.PanelActions, "_in_layer", lambda actions, point, layer, searched=False: (
        None if not world.here else (types.SimpleNamespace(x=lambda: world.here[0], y=lambda: world.here[1]), 1.5)
        if searched else types.SimpleNamespace(x=lambda: world.here[0], y=lambda: world.here[1])))
    monkeypatch.setattr(world.module, "QgsGeometry", types.SimpleNamespace(
        fromRect=lambda box: boxed.append(box.sides) or Shape()))
    monkeypatch.setattr(world.module.PanelActions, "_to_map", lambda actions, shape, layer: shape)
    world.read, world.boxed = read, boxed
    return world


def test_the_building_clicked_in_a_cloud_chooses_its_points_by_its_box_and_its_class(picked):
    button = picked.ctrl.tab("m1").actions.buttons["object"]
    picked.actions.refresh()
    assert button.isEnabled() and button.toolTip() == "Choose the points of an object: LiDAR"
    picked.actions.act("m1", "object", True)
    assert button.isChecked() and picked.drawer.pointing
    picked.drawer.clicked.emit("point")
    assert picked.read == [(picked.cloud, 50.0, 150.0, 6, 1.5)]  # the class drawn under the click, as the pipette
    assert picked.boxed == [[39.5, 139.5, 60.5, 160.5]]  # a cell more around: every point of the cells read
    (row,) = zone_rows(picked)
    assert (row["layer_id"], row["field"], row["wkt"]) == ("C", "XY", picked.box[0])
    assert row_of(picked, "m1.w11")["chosen"] == [6]  # its class alone: in its box, its points
    assert status(picked) == "Changes to apply · click Filter" and not picked.drawer.marked
    assert picked.drawer.pointing and button.isChecked()  # the next click chooses another one


def test_a_cloud_under_a_filter_tells_the_class_from_the_points_it_hides_too(picked):
    picked.reader = types.SimpleNamespace(id=lambda: "C copy")  # the map draws only the points the filter keeps
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    assert picked.read == [(picked.reader, 50.0, 150.0, 5, 1.5)] and row_of(picked, "m1.w11")["chosen"] == [5]


def test_what_the_cloud_holds_no_object_of_is_said_and_nothing_is_chosen(picked, monkeypatch):
    picked.actions.act("m1", "object", True)
    for found, code, said in (
            (dict(message="a virtual point cloud (VPC) is read tile by tile"), 6,
             "Object not read: a virtual point cloud (VPC) is read tile by tile"),
            (dict(geometry=Building(empty=True)), 6,
             "No point of class 6 under the click: click on the object itself"),
            (dict(geometry=Building(empty=True), truncated=True), 6,
             "Too many points around the click: the object could not be read"),
            (dict(truncated=True), 6, "The object clicked in LiDAR is too large: draw a zone."),  # a forest, cut
            (dict(), 9, "9 is not in the list “Classes”."),
            (dict(), None, "No classified point under the click")):
        picked.found = types.SimpleNamespace(**dict(dict(geometry=Building(), truncated=False, message="",
                                                         cell_size=0.5), **found))
        picked.code = code
        picked.drawer.clicked.emit("point")
        assert status(picked) == said and zone_rows(picked) == []
        assert row_of(picked, "m1.w11")["chosen"] == [2, 3, 5, 6]
    picked.code, picked.here = 6, (150.0, 150.0)
    picked.drawer.clicked.emit("point")
    assert status(picked) == "The click is beside LiDAR." and zone_rows(picked) == []


def test_a_cloud_that_cannot_be_read_point_by_point_says_why(picked, monkeypatch):
    def refuse(actions, cloud):
        raise RuntimeError("the point cloud could not be read (not indexed yet?)")
    monkeypatch.setattr(picked.module.PanelActions, "_cloud_reader", refuse)
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    assert status(picked) == "Object not read: the point cloud could not be read (not indexed yet?)"
    assert picked.read == [] and zone_rows(picked) == []


def test_a_click_beside_the_raster_of_the_duo_chooses_the_points_of_its_cloud(picked):
    ctrl = picked.ctrl
    ctrl.save(model.with_row(ctrl.modules(), "m2", dict(
        id="m2.w9", kind="range", layer_id="R", layer_name="Height", field="@1", title="Height", minimum=0.0,
        maximum=18.0, low=0.0, high=18.0, integer=False, on=True)))
    for name in ("m1", "m2"):
        ctrl.tab(name).layer_resolver = lambda row: picked.raster if row.get("layer_id") == "R" else picked.cloud
    picked.raster.extent = lambda: types.SimpleNamespace(contains=lambda point: False)
    picked.only("R", "C")
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    assert len(picked.read) == 1 and row_of(picked, "m1.w11")["chosen"] == [6]
    assert {row["layer_id"] for row in zone_rows(picked) if row["wkt"]} == {"C", "R"}  # one zone for the duo
    assert status(picked) == "Changes to apply · click Filter"


def test_a_cloud_the_panels_filter_is_read_in_a_copy_under_its_filter_of_before(clouded, monkeypatch):
    objects, copies = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects"), []
    monkeypatch.setattr(objects, "base_copy", lambda layer, base="": copies.append(base) or types.SimpleNamespace())
    monkeypatch.setattr(objects, "_readable_reason", lambda layer: "")
    fingerprint = importlib.import_module(PKG + ".core.modules.cross").fingerprint
    cloud, actions, ctrl = clouded.cloud, clouded.actions, clouded.ctrl
    cloud.source, cloud.providerType = (lambda: "a.copc.laz"), (lambda: "copc")
    cloud.subsetString = lambda: "Intensity > 10"  # the filter of the user: read as it is, as EXPLORING does
    assert actions._cloud_reader(cloud) is cloud and copies == []
    # The zone of one panel over the filter of the user, then the class of its mate over the zone
    boxed = "Intensity > 10 AND X >= 0"
    written = boxed + " AND Classification = 6"
    entries = {"m2": {"print": fingerprint(boxed), "conditions": ["X >= 0"], "base": "Intensity > 10"},
               "m1": {"print": fingerprint(written), "conditions": ["Classification = 6"], "base": boxed}}
    modules = [dict(module, applied={"C": entries[module["id"]]}) if module["id"] in entries else module
               for module in ctrl.modules()]
    monkeypatch.setattr(ctrl, "modules", lambda: modules)
    cloud.subsetString = lambda: written  # the panels filter it: their filter hides the other buildings
    first = actions._cloud_reader(cloud)
    assert first is not cloud and actions._cloud_reader(cloud) is first and copies == ["Intensity > 10"]
    actions.forget()  # another project
    assert actions._cloud_reader(cloud) is not first and copies == ["Intensity > 10"] * 2
    monkeypatch.setattr(ctrl._project, "mapLayer", lambda layer_id: None, raising=False)
    actions.refresh()  # the cloud left the project: its file is no longer held open
    assert actions._cloud_copy is None
    cloud.subsetString = lambda: ""
    monkeypatch.setattr(objects, "_readable_reason", lambda layer: "a virtual point cloud (VPC)")
    with pytest.raises(RuntimeError, match="VPC"):
        actions._cloud_reader(cloud)


def test_a_duo_without_a_list_of_the_classes_of_its_cloud_has_no_object_to_choose(picked, monkeypatch):
    button = picked.ctrl.tab("m1").actions.buttons["object"]
    ctrl = picked.ctrl  # a section and a range of Z, say: no list of its classes
    ctrl.save([dict(module, rows=[row for row in module["rows"] if row["id"] != "m1.w11"]) for module in ctrl.modules()])
    picked.actions.refresh()
    said = "Choose the points of an object: these panels have no list of the classes of LiDAR"
    assert not button.isEnabled() and button.toolTip() == said


def test_a_box_beside_what_the_cloud_covers_leaves_its_lists_as_they_were(picked):
    picked.actions.act("m1", "object", True)
    picked.box = ("", None)  # out of what the CRS of the cloud covers, taken back from the map
    picked.drawer.clicked.emit("point")
    assert zone_rows(picked) == [] and row_of(picked, "m1.w11")["chosen"] == [2, 3, 5, 6]
    assert status(picked) == "The zone is beside LiDAR."


def test_a_click_made_while_a_cloud_is_read_takes_the_place_of_the_one_before(picked, monkeypatch):
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")

    def remote(layer, x, y, code, seed_radius=0.0):
        picked.actions._asked += 1  # the loop of Qt turned while a remote cloud was read: another click came
        return picked.found
    monkeypatch.setattr(objects, "clicked_object", remote)
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    assert zone_rows(picked) == [] and row_of(picked, "m1.w11")["chosen"] == [2, 3, 5, 6] and status(picked) == ""


def test_what_one_click_changes_in_two_panels_that_filter_by_themselves_is_one_step(picked):
    waiting = picked.ctrl._auto
    waiting.update({"m1": None, "m2": None})
    try:
        picked.actions._one_step("m1")
        assert waiting["m1"] is waiting["m2"] and waiting["m1"] == {}
    finally:
        waiting.clear()


def test_a_click_leaves_the_panels_that_waited_for_another_gesture_in_their_own_step(picked):
    waiting, actions = picked.ctrl._auto, picked.actions
    try:
        waiting["m2"] = None  # m2 waits for a bar of its chart, clicked before
        before = actions._begin_gesture()
        waiting["m1"] = None
        actions._one_step("m1", before)
        assert waiting == {"m1": None, "m2": None}
        actions._touched.add("m2")  # the click changed m2 too: its pass holds both gestures, the click is one step
        actions._one_step("m1", before)
        assert waiting["m1"] is waiting["m2"] and waiting["m1"] == {}
    finally:
        waiting.clear()


def test_a_click_on_an_object_is_one_step_with_its_mate_that_waited_already(picked, monkeypatch):
    ctrl, waiting = picked.ctrl, picked.ctrl._auto
    monkeypatch.setattr(ctrl._auto_timer, "start", lambda *args: None)  # their passes wait to be started
    modules = model.with_row(ctrl.modules(), "m2", dict(
        id="m2.w5", kind="values", layer_id="C", layer_name="LiDAR", field="Classification", title="Classes below",
        values=[2, 3, 5, 6], chosen=[2, 3, 5, 6], coding="las", on=True))
    ctrl.save(modules)
    ctrl.set_direct(True)  # both filter by themselves: « Filter directly » of the dock
    try:
        waiting.clear()
        waiting["m2"] = None  # m2 waited for another gesture
        picked.actions.act("m1", "object", True)
        picked.drawer.clicked.emit("point")
        assert row_of(picked, "m2.w5")["chosen"] == [6] and "m1" in waiting
        assert waiting["m1"] is waiting["m2"]  # the click changed both: one step
    finally:
        waiting.clear()


def test_a_cloud_its_two_panels_filter_again_and_again_is_read_as_it_was_before_them(clouded, monkeypatch):
    """A panel that filters again starts from the filter less its own conditions: what it keeps from before holds
    those of its mate, and the bases of the two are no longer one over the other."""
    pass_state = importlib.import_module(PKG + ".core.modules.pass_state")
    recomposed = importlib.import_module(PKG + ".core.agent.widgets").recomposed
    fingerprint = importlib.import_module(PKG + ".core.modules.cross").fingerprint
    cloud, ctrl, actions = clouded.cloud, clouded.ctrl, clouded.actions
    applied, held = {"m1": {}, "m2": {}}, {}
    modules = [dict(module, applied=applied[module["id"]]) for module in ctrl.modules()]
    monkeypatch.setattr(ctrl, "modules", lambda: modules)
    cloud.subsetString = lambda: held["text"]

    def filtered(panel, conditions):  # as PanelPass: from its starting point, its conditions in place of its own
        entry = applied[panel].get("C")
        text, own, _left = pass_state.starting_point(held["text"], entry, held["text"])
        start = recomposed(text, own, ())
        held["text"] = recomposed(text, own, tuple(conditions))
        applied[panel]["C"] = dict(print=fingerprint(held["text"]), conditions=list(conditions), base=start)
    for user in ("", "Intensity > 10"):
        for order in (("m1", "m2"), ("m2", "m1")):
            applied["m1"].clear(), applied["m2"].clear()
            held["text"] = user
            for click in range(4):  # the zone of the object in one panel, its class in the other, then Filter
                assert actions._before_panels(cloud, held["text"]) == user, (user, order, click)
                for panel in order:
                    filtered(panel, [f"X >= {click}00"] if panel == "m1" else [f"Classification = {click + 2}"])
    # Something written over the panels since (a preview of EXPLORING, the agent): it stays, theirs go
    applied["m1"]["C"]["print"] = applied["m2"]["C"]["print"] = "another"
    assert actions._before_panels(cloud, held["text"]) == user


def test_the_copy_of_a_cloud_goes_once_no_panel_filters_it_or_it_takes_another_source(clouded, monkeypatch):
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")
    monkeypatch.setattr(objects, "base_copy", lambda layer, base="": types.SimpleNamespace())
    monkeypatch.setattr(objects, "_readable_reason", lambda layer: "")
    fingerprint = importlib.import_module(PKG + ".core.modules.cross").fingerprint
    cloud, actions, ctrl = clouded.cloud, clouded.actions, clouded.ctrl
    cloud.source, cloud.providerType, cloud.subsetString = (lambda: "a.copc.laz"), (lambda: "copc"), (lambda: "X >= 0")
    applied = {"C": {"print": fingerprint("X >= 0"), "conditions": ["X >= 0"], "base": ""}}
    modules = [dict(module, applied=applied) if module["id"] == "m2" else module for module in ctrl.modules()]
    monkeypatch.setattr(ctrl, "modules", lambda: modules)
    monkeypatch.setattr(ctrl._project, "mapLayer", lambda layer_id: cloud if layer_id == "C" else None, raising=False)
    entry = applied["C"]
    actions._cloud_reader(cloud)
    actions.refresh()
    assert actions._cloud_copy is not None  # the panels filter it still
    applied.clear()  # Unfilter
    actions._reading = True
    actions.refresh()
    assert actions._cloud_copy is not None  # not while it is read
    actions._reading = False
    actions.refresh()
    assert actions._cloud_copy is None
    applied["C"] = entry
    actions._cloud_reader(cloud)
    cloud.source = lambda: "b.copc.laz"  # Change the source: the file of before is no longer held open
    actions.refresh()
    assert actions._cloud_copy is None


def test_a_click_made_while_a_cloud_is_read_is_read_once_that_one_is_over(picked, monkeypatch):
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")
    read = []

    def remote(layer, x, y, code, seed_radius=0.0):
        read.append(code)
        if len(read) == 1:  # the loop of Qt turns while a remote cloud is read: another click comes
            assert picked.actions.reading
            picked.code = 5
            picked.drawer.clicked.emit("point")
            assert read == [6]  # not read within the first one
        return picked.found
    monkeypatch.setattr(objects, "clicked_object", remote)
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    assert read == [6, 5] and row_of(picked, "m1.w11")["chosen"] == [5] and len(zone_rows(picked)) == 1
    assert not picked.actions.reading and picked.actions._later is None


def test_a_click_made_while_a_cloud_is_read_waits_for_its_tool(picked, monkeypatch):
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")
    read = []

    def remote(layer, x, y, code, seed_radius=0.0):
        read.append(code)
        if len(read) == 1:
            picked.drawer.clicked.emit("point")  # a click with the object…
            picked.actions.act("m1", "drop", True)  # …then the pipette taken, and the object again: its mark went
            picked.actions.act("m1", "object", True)
        return picked.found
    monkeypatch.setattr(objects, "clicked_object", remote)
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    assert read == [6] and zone_rows(picked) == [] and row_of(picked, "m1.w11")["chosen"] == [2, 3, 5, 6]
    assert picked.actions._later is None


def test_an_object_read_while_the_tool_goes_to_the_other_half_is_chosen_and_so_is_a_click_made_meanwhile(
        picked, monkeypatch):
    """A remote cloud is read with the loop of Qt turning: the half that holds the margin folded, or its window hidden
    meanwhile, the object and the click that waited for it were dropped without a word."""
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")
    meanwhile, read = [], []

    def remote(layer, x, y, code, seed_radius=0.0):
        read.append(code)
        if meanwhile:
            meanwhile.pop()()
        return picked.found
    monkeypatch.setattr(objects, "clicked_object", remote)
    picked.actions.act("m1", "object", True)
    meanwhile.append(lambda: out_of_view(picked))
    picked.drawer.marked = True
    picked.drawer.clicked.emit("point")
    assert row_of(picked, "m1.w11")["chosen"] == [6] and len(zone_rows(picked)) == 1
    assert picked.actions._tool[:2] == ("m2", "object") and not picked.drawer.marked

    def click_then_back():
        picked.code = 5
        picked.drawer.clicked.emit("point")  # waits for the one heard, with the tool of the half below
        upper = picked.ctrl.tab("m1")
        upper.in_view, upper.hidden_by_window = (lambda: True), (lambda: False)
        picked.actions.place()
        assert picked.actions._tool[:2] == ("m1", "object")
    meanwhile.append(click_then_back)
    picked.drawer.clicked.emit("point")
    assert read == [6, 6, 5] and row_of(picked, "m1.w11")["chosen"] == [5]


def test_an_object_read_before_the_margin_is_placed_in_the_half_in_view_is_chosen(picked, monkeypatch):
    """The window says it is hidden at the next turn of the loop (PanelsWindow._seen): the object may come first."""
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")

    def remote(layer, x, y, code, seed_radius=0.0):
        picked.ctrl.tab("m1").in_view = lambda: False
        return picked.found
    monkeypatch.setattr(objects, "clicked_object", remote)
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    assert row_of(picked, "m1.w11")["chosen"] == [6] and len(zone_rows(picked)) == 1


def test_what_a_click_came_to_is_said_in_the_half_in_view_and_goes_with_the_next_click(picked, monkeypatch):
    """The half that held the margin is hidden while the cloud is read: said there, nobody read it, and it was still
    there after a click that chose an object."""
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")
    meanwhile = [lambda: out_of_view(picked)]

    def remote(layer, x, y, code, seed_radius=0.0):
        if meanwhile:
            meanwhile.pop()()
            return types.SimpleNamespace(geometry=None, truncated=False, message="", cell_size=0.5)
        return picked.found
    monkeypatch.setattr(objects, "clicked_object", remote)
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    said = "No point of class 6 under the click: click on the object itself"
    assert status(picked, "m2") == said and status(picked, "m1") != said
    upper = picked.ctrl.tab("m1")  # the window back: the margin above again, what was said still below
    upper.in_view, upper.hidden_by_window = (lambda: True), (lambda: False)
    picked.actions.place()
    picked.drawer.clicked.emit("point")
    assert row_of(picked, "m1.w11")["chosen"] == [6]
    assert status(picked, "m1") == "Changes to apply · click Filter" and status(picked, "m2") != said


def test_what_a_click_came_to_is_said_in_view_though_the_margin_stays_in_the_half_folded(picked, monkeypatch):
    """Two halves in the dock: the one above, folded, keeps the margin; the one below is read."""
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")

    def remote(layer, x, y, code, seed_radius=0.0):
        picked.ctrl.tab("m1").in_view = lambda: False
        return types.SimpleNamespace(geometry=None, truncated=False, message="", cell_size=0.5)
    monkeypatch.setattr(objects, "clicked_object", remote)
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    said = "No point of class 6 under the click: click on the object itself"
    assert picked.ctrl.tab("m1").holds_margin() and status(picked, "m1") != said and status(picked, "m2") == said


def test_too_many_features_under_a_late_object_is_said_in_the_half_in_view(outlined):
    outlined.sam, outlined.vectors = "SAM 2.1", [outlined.layer]
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    out_of_view(outlined)
    outlined.said.selected = list(range(outlined.module.MAX_KEYS + 1))
    task = outlined.started[-1]
    task.done(task, True)
    said = "{} features selected: a choice holds {} at most.".format(
        outlined.module.MAX_KEYS + 1, outlined.module.MAX_KEYS)
    assert status(outlined, "m2") == said and status(outlined, "m1") != said


def test_an_object_that_did_not_come_leaves_what_a_panel_says_of_itself(outlined):
    outlined.sam = "SAM 2.1"
    outlined.actions.act("m1", "object", True)
    outlined.drawer.clicked.emit(point(4.0, 5.0))
    outlined.ctrl.tab("m1").set_status("Its filter failed", True)
    task = outlined.started[-1]
    task.canceled = True
    task.done(task, False)
    assert outlined.ctrl.tab("m1").status() == ("Its filter failed", True)


def test_a_click_leaves_what_the_other_half_says_of_itself(picked):
    lower = picked.ctrl.tab("m2")
    lower.set_status("Its filter failed", True)
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    assert lower.status() == ("Its filter failed", True)


def test_a_tool_that_goes_to_the_other_half_while_an_operation_runs_is_kept(picked):
    """Every margin is greyed meanwhile: its button was taken for one its layers no longer offer."""
    ctrl = picked.ctrl
    picked.actions.act("m1", "object", True)
    for name in ("m1", "m2"):
        ctrl.tab(name).set_busy(True)
    out_of_view(picked)
    picked.actions._say_one(ctrl.tab("m2"))  # its margin shows (``ActionMargin.shown``)
    assert picked.actions._tool[:2] == ("m2", "object") and picked.drawer.pointing
    for name in ("m1", "m2"):
        ctrl.tab(name).set_busy(False)
    picked.actions.refresh()
    assert picked.actions._tool[:2] == ("m2", "object") and ctrl.tab("m2").actions.buttons["object"].isChecked()


def test_a_tool_whose_button_is_greyed_with_no_operation_running_is_put_away(picked):
    ctrl, margin = picked.ctrl, picked.ctrl.tab("m1").actions
    picked.actions.act("m1", "object", True)
    margin.setEnabled(False)  # as a session of the layout freezes it (LayoutEditor._freeze)
    picked.actions.refresh()
    assert picked.actions._tool is None and not margin.buttons["object"].isChecked()
    margin.setEnabled(True)
    picked.actions.act("m1", "object", True)
    assert picked.actions._tool is not None
    ctrl.save([dict(module, rows=[row for row in module["rows"] if row["id"] != "m1.w11"])
               for module in ctrl.modules()])  # no list of the classes of the cloud any more: no object to choose
    picked.actions.refresh()
    assert "object" in margin.tools() and not margin.buttons["object"].isEnabled()
    assert picked.actions._tool is None


def test_an_object_read_for_a_duo_out_of_view_is_dropped(picked, monkeypatch):
    """Both halves out of view: what the click asked for shows nowhere, as before."""
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")

    def remote(layer, x, y, code, seed_radius=0.0):
        out_of_view(picked)
        picked.ctrl.tab("m2").in_view = lambda: False
        return picked.found
    monkeypatch.setattr(objects, "clicked_object", remote)
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    assert zone_rows(picked) == [] and row_of(picked, "m1.w11")["chosen"] == [2, 3, 5, 6]


def test_what_else_is_done_while_a_cloud_is_read_has_its_say(picked, monkeypatch):
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")
    meanwhile = []

    def remote(layer, x, y, code, seed_radius=0.0):
        meanwhile.pop()()
        return picked.found
    monkeypatch.setattr(objects, "clicked_object", remote)
    picked.actions.act("m1", "object", True)
    meanwhile.append(lambda: picked.actions.clear_zone("m1"))  # the zone cleared: the object does not draw it again
    picked.drawer.clicked.emit("point")
    assert zone_rows(picked) == [] and row_of(picked, "m1.w11")["chosen"] == [2, 3, 5, 6]
    # SAM done with an object of before, in a raster: it is no click of the user, the one heard holds
    meanwhile.append(lambda: picked.actions._keep_drawn("m1", Shape()))
    picked.drawer.clicked.emit("point")
    assert row_of(picked, "m1.w11")["chosen"] == [6]


def test_a_click_is_heard_to_its_end_before_the_next_one(picked, monkeypatch):
    seen = []
    monkeypatch.setattr(picked.module.PanelActions, "_class_under",
                        lambda actions, layer, point: seen.append(("pipette", actions.reading)) or 6)
    picked.actions.act("m1", "drop", True)
    picked.drawer.clicked.emit("point")
    picked.actions.act("m1", "object", True)
    monkeypatch.setattr(picked.module.PanelActions, "layers", lambda actions, module_id: [picked.layer])
    monkeypatch.setattr(picked.module.PanelActions, "choose", lambda actions, module_id, layer: None)
    monkeypatch.setattr(picked.module.PanelActions, "_touch",  # a WFS: the loop of Qt turns while it is read
                        lambda actions, *args: seen.append(("features", actions.reading)))
    picked.drawer.clicked.emit("point")
    assert seen == [("pipette", True), ("pipette", True), ("features", True)] and not picked.actions.reading


def test_a_click_made_while_a_cloud_is_read_hides_what_went_wrong_with_the_one_before(picked, monkeypatch):
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")

    def remote(layer, x, y, code, seed_radius=0.0):
        picked.actions._asked += 1  # a click beside, a zone drawn: they said what they did
        raise RuntimeError("wrapped C/C++ object of type QgsPointCloudLayer has been deleted")
    monkeypatch.setattr(objects, "clicked_object", remote)
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    assert status(picked) == "" and zone_rows(picked) == []


def test_what_changed_while_a_cloud_is_read_is_heard(picked, monkeypatch):
    objects = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.point_cloud_objects")
    ctrl, meanwhile = picked.ctrl, []

    def remote(layer, x, y, code, seed_radius=0.0):
        meanwhile.pop()()
        return picked.found
    monkeypatch.setattr(objects, "clicked_object", remote)
    picked.actions.act("m1", "object", True)
    meanwhile.append(lambda: setattr(ctrl, "_feedback", object()))  # a pass of another panel started
    try:
        picked.drawer.clicked.emit("point")
        assert status(picked) == "Wait for filtering to finish." and zone_rows(picked) == []
    finally:
        ctrl._feedback = None
    meanwhile.append(lambda: ctrl.save([dict(module, rows=[row for row in module["rows"] if row["id"] != "m1.w11"])
                                        for module in ctrl.modules()]))  # the list of its classes taken away
    picked.drawer.clicked.emit("point")
    assert status(picked) == "Choose the points of an object: these panels have no list of the classes of LiDAR"
    assert zone_rows(picked) == []


def test_an_object_whose_box_is_beside_the_cloud_leaves_the_zone_and_the_class_of_the_one_before(picked):
    picked.actions.act("m1", "object", True)
    picked.drawer.clicked.emit("point")
    (row,) = zone_rows(picked)
    picked.box, picked.code = ("", None), 5  # out of what the CRS of the cloud covers, taken back from the map
    picked.drawer.clicked.emit("point")
    assert status(picked) == "The zone is beside LiDAR." and zone_rows(picked) == [row]
    assert row_of(picked, "m1.w11")["chosen"] == [6]


def test_a_layer_of_the_duo_that_refuses_the_zone_leaves_the_class_chosen_in_the_cloud(picked, monkeypatch):
    def refuse(actions, module_id, layer):
        raise ValueError("The features of Parcels cannot be told apart")
    picked.actions.act("m1", "object", True)
    monkeypatch.setattr(picked.module.PanelActions, "layers", lambda actions, module_id: [picked.layer])
    monkeypatch.setattr(picked.module.PanelActions, "_touch", lambda actions, *args: None)
    monkeypatch.setattr(picked.module.PanelActions, "choose", refuse)
    picked.drawer.clicked.emit("point")
    assert len(zone_rows(picked)) == 1 and row_of(picked, "m1.w11")["chosen"] == [6]


def test_a_cloud_without_a_list_of_its_classes_lets_the_click_through_to_the_next_one(picked, monkeypatch):
    other = types.SimpleNamespace(id=lambda: "C2", name=lambda: "LiDAR 2019", isSpatial=lambda: True, crs=lambda: "crs")
    cloud = picked.cloud
    monkeypatch.setattr(picked.module, "is_point_cloud_layer", lambda layer: layer in (cloud, other))
    picked.actions.act("m1", "object", True)
    monkeypatch.setattr(picked.module.PanelActions, "shown", lambda actions, module_id: [other, cloud])
    picked.drawer.clicked.emit("point")
    assert len(picked.read) == 1 and row_of(picked, "m1.w11")["chosen"] == [6]
    monkeypatch.setattr(picked.module.PanelActions, "shown", lambda actions, module_id: [other])
    picked.drawer.clicked.emit("point")
    assert status(picked) == "Choose the points of an object: these panels have no list of the classes of LiDAR 2019"


def test_the_passes_of_the_panels_wait_while_the_object_of_a_cloud_is_read(picked):
    ctrl = picked.ctrl
    ctrl._auto["m1"] = None
    picked.actions._reading = True
    try:
        ctrl._auto_apply()
        assert "m1" in ctrl._auto
    finally:
        picked.actions._reading = False
        ctrl._auto.clear()
        ctrl._auto_timer.stop()


# --- the choice of a raster, written to a layer -------------------------------------------------------------------

def pixels_of(minimum=10.0, **fields):
    """What the panels choose of a raster: its pixels of ``minimum`` and over."""
    return importlib.import_module(PKG + ".core.modules.raster_filter").RasterSelection(band=1, minimum=minimum,
                                                                                         **fields)


@pytest.fixture
def writing(zoned, monkeypatch):
    """The pixels of the raster are read in tasks that wait to be told they are done."""
    world, started, said, asked = zoned, [], [], []

    def start(layer, selection, name, done):
        if world.refused:
            raise RuntimeError("no provider")
        task = types.SimpleNamespace(layer_id=layer.id(), selection=selection, name=name, done=done, failure="",
                                     canceled=False)
        task.isCanceled, task.cancel = lambda: task.canceled, lambda: setattr(task, "canceled", True)
        started.append(task)
        return task

    def raster_choice(host_id, layer):
        asked.append(host_id)
        return world.pixels

    world.refused, world.gone = False, False
    monkeypatch.setattr(world.module.raster_choice, "start", start)
    world.driver.raster_choice = raster_choice
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_success", lambda text, *_args: said.append(("success", text)))
    monkeypatch.setattr(feedback, "show_warning", lambda text, *_args: said.append(("warning", text)))
    monkeypatch.setattr(world.ctrl._project, "mapLayer",
                        lambda layer_id: world.raster if layer_id == "R" and not world.gone else None, raising=False)
    added = []
    monkeypatch.setattr(world.module.PanelActions, "_add", lambda actions, made, source: added.append((made, source)))
    world.made = (types.SimpleNamespace(name=lambda: "Height, choice"), 4200.0)
    monkeypatch.setattr(world.module.raster_choice, "layer_of", lambda task: world.made)
    world.started, world.said, world.added, world.asked = started, said, added, asked
    return world


def test_the_pixels_a_duo_chooses_of_a_raster_are_written_to_a_layer(writing):
    tab, button = writing.ctrl.tab("m1"), writing.ctrl.tab("m1").actions.buttons["layer"]
    writing.actions.refresh()
    assert not button.isEnabled() and button.toolTip() == "Nothing is chosen to write to a layer"
    writing.pixels = pixels_of()
    writing.actions.refresh()
    assert button.isEnabled() and button.toolTip() == "Write the choice to a new layer: Height"
    assert set(writing.asked) == {model.section_key("m1")}  # the choice of the panels of the duo
    writing.actions.act("m1", "layer", False)
    writing.actions.act("m1", "layer", False)  # asked again while its pixels are read: one layer
    (task,) = writing.started
    assert (task.layer_id, task.selection, task.name) == ("R", writing.pixels, "Height, choice")
    task.done(task, True)
    assert writing.added == [(writing.made[0], writing.raster)]
    assert writing.said == [("success", "New layer “Height, choice”: 4\u202f200 m².")]
    writing.made = (writing.made[0], 55_000.0)
    writing.actions.act("m1", "layer", False)
    writing.started[-1].done(writing.started[-1], True)
    assert len(writing.started) == 2 and "layer" in tab.actions.tools()
    assert writing.said[-1] == ("success", "New layer “Height, choice”: 5.5 ha.")


def test_a_choice_of_no_pixel_writes_nothing(writing):
    button = writing.ctrl.tab("m1").actions.buttons["layer"]
    for nothing in (pixels_of(None), pixels_of(None, mode=importlib.import_module(
            PKG + ".core.modules.raster_filter").RasterSelectionMode.CLASSES, zones=("Polygon ((0 0, 1 0, 1 1, 0 0))",))):
        writing.pixels = nothing  # no bound; none of the classes, in a zone
        writing.actions.refresh()
        assert not button.isEnabled()
        writing.actions.act("m1", "layer", False)
    assert writing.started == []


def test_a_choice_that_keeps_no_pixel_or_cannot_be_read_makes_no_layer_and_says_so(writing):
    writing.pixels = pixels_of()
    writing.made = (None, None)
    writing.actions.act("m1", "layer", False)
    writing.started[-1].done(writing.started[-1], True)
    writing.actions.act("m1", "layer", False)
    writing.started[-1].done(writing.started[-1], False)
    assert writing.added == [] and writing.said == [("warning", "Height: the choice keeps no pixel."),
                                                   ("warning", "Height: the layer could not be written.")]
    writing.actions.act("m1", "layer", False)
    task = writing.started[-1]
    task.canceled = True  # the task manager of QGIS stops it
    task.done(task, False)
    assert len(writing.said) == 2  # not a failure to tell


def test_a_choice_changed_while_it_is_read_is_read_again(writing):
    writing.pixels = pixels_of(10.0)
    writing.actions.act("m1", "layer", False)
    writing.pixels = pixels_of(12.0)
    writing.actions.act("m1", "layer", False)
    old, new = writing.started
    assert old.canceled and not new.canceled and new.selection == pixels_of(12.0)
    old.done(old, False)
    old.done(old, True)  # finished before it heard it was stopped: not heard either
    assert writing.added == [] and writing.said == []
    new.done(new, True)
    assert len(writing.added) == 1


def test_a_choice_read_for_another_project_or_a_raster_gone_is_not_written(writing):
    writing.pixels = pixels_of()
    writing.actions.act("m1", "layer", False)
    task = writing.started[-1]
    writing.actions.forget()  # its project is closed, another opened
    assert task.canceled
    task.done(task, True)
    writing.actions.act("m1", "layer", False)
    task = writing.started[-1]
    writing.gone = True  # the raster removed while its pixels are read
    task.done(task, True)
    assert writing.added == [] and writing.said == []


@pytest.mark.parametrize("count, said", [
    (100_001, ">\u00a0100\u202f000"),  # counted no further than the limit
    (type("Estimate", (int,), {"estimated": True})(300_000), "≈\u00a0300\u202f000"), (250_000, "250\u202f000")])
def test_a_filtered_layer_over_the_limit_is_not_copied_in_memory_and_its_count_is_said_as_it_is(
        writing, monkeypatch, count, said):
    counts = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    asked, copied = [], []
    monkeypatch.setattr(counts, "count_up_to", lambda layer, most: asked.append(most) or count)
    layer = types.SimpleNamespace(name=lambda: "Zones", selectedFeatureIds=lambda: [], featureCount=lambda: 125,
                                  materialize=copied.append)
    monkeypatch.setattr(writing.module.PanelActions, "_written", lambda actions, module_id, layers: [layer])
    assert writing.actions.write("m1") == [] and copied == [] and asked == [100_000]
    assert writing.said == [("warning", f"Zones: {said} features are too many for a layer in memory, 100\u202f000 at "
                                        "most. EXPORTING writes them to a file.")]


def test_a_raster_that_cannot_be_read_says_so_and_the_click_goes_on(writing):
    writing.pixels, writing.refused = pixels_of(), True
    assert writing.actions.write("m1") == []
    assert writing.said == [("warning", "Height: the layer could not be written.")] and writing.started == []
    writing.refused = False
    writing.actions.act("m1", "layer", False)
    assert len(writing.started) == 1


def test_a_choice_read_for_panels_gone_is_not_written(writing):
    writing.pixels = pixels_of()
    writing.actions.act("m1", "layer", False)
    task = writing.started[-1]
    writing.actions.teardown()
    assert task.canceled
    writing.ctrl._closed = True
    try:
        task.done(task, True)
    finally:
        writing.ctrl._closed = False  # its panels are still taken down by the fixture: none left for the next tests
    assert writing.added == [] and writing.said == []


# --- the object clicked in an orthophoto, in its card « Clicked object » -------------------------------------------

@pytest.fixture
def pictured(world, monkeypatch):
    """m1 shows a « Clicked object » of an orthophoto « Ortho »; SAM is not on the machine unless a test puts it."""
    ortho = types.SimpleNamespace(id=lambda: "O", name=lambda: "Ortho", isSpatial=lambda: True, crs=lambda: "ortho crs")
    ortho.extent = lambda: types.SimpleNamespace(contains=lambda point: point != "beside")
    rows = importlib.import_module(PKG + ".adapters.modules.raster_rows")
    objects = importlib.import_module(PKG + ".adapters.modules.raster_object")
    monkeypatch.setattr(rows, "is_raster", lambda layer: layer is ortho)
    monkeypatch.setattr(rows, "refusal", lambda layer: "“Ortho” has 3 bands")
    monkeypatch.setattr(world.module.store, "layer_of",
                        lambda row, project=None: ortho if row.get("layer_id") == "O" else world.layer)
    monkeypatch.setattr(world.module.PanelActions, "layers", lambda actions, module_id: [])
    monkeypatch.setattr(world.module.PanelActions, "_in_layer", lambda actions, point, layer, searched=False: point)
    monkeypatch.setattr(world.module.PanelActions, "_to_map", lambda actions, shape, layer: shape)
    monkeypatch.setattr(world.module.PanelActions, "_visible_side", lambda actions, layer: 120.0)
    found, started, drawn = [], [], []

    class Drawer(QtCore.QObject):
        drawn, clicked = QtCore.pyqtSignal(object), QtCore.pyqtSignal(object)
        on, pointing, marked, objects = False, False, True, ()

        def is_on(self, pointing=False):
            return self.pointing if pointing else self.on

        def holds_map(self):
            return self.on or self.pointing

        def put_away(self):
            self.on = self.pointing = False

        def point(self):
            self.on, self.pointing = False, True

        def unmark(self):
            self.marked = False

        def show(self, zones):
            pass

        def show_cuts(self, cuts):
            pass

        def show_objects(self, shown):
            self.objects = list(shown)

        def teardown(self):
            pass
    drawer = world.actions._drawer = Drawer()
    drawer.clicked.connect(world.actions._clicked)
    world.canvas.mapSettings = lambda: types.SimpleNamespace(destinationCrs=lambda: "map crs")
    monkeypatch.setattr(world.ctrl._project, "transformContext", lambda: "context", raising=False)
    monkeypatch.setattr(world.ctrl._project, "mapLayer", lambda layer_id: ortho if layer_id == "O" else None,
                        raising=False)
    cut = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.zoned_selection")
    world.text = ("Polygon ((0 0, 2 0, 2 2, 0 0))", 2.0)
    monkeypatch.setattr(cut, "zone_text", lambda geometry, crs, layer, context: drawn.append(geometry) or world.text)
    world.sam, world.shape, world.truncated = None, Shape(), False
    monkeypatch.setattr(objects, "ready", lambda: world.sam is not None)
    monkeypatch.setattr(objects, "model", lambda: world.sam)
    monkeypatch.setattr(objects, "patch", lambda layer, x, y, chosen: found.append((layer.id(), x, y, chosen))
                        or objects.Patch(world.shape, world.truncated))

    def start(layer, x, y, side, sam, done):
        task = types.SimpleNamespace(layer_id=layer.id(), x=x, y=y, sam=sam, done=done, failure="", geometry=Shape(),
                                     canceled=False, stopped=False)
        task.isCanceled, task.cancel = lambda: task.canceled, lambda: setattr(task, "canceled", True)
        started.append(task)
        return task
    monkeypatch.setattr(objects, "start", start)
    widget = dict(id="m1.w20", kind="clicked_object", layer_id="O", layer_name="Ortho", field="",
                  title="Clicked object", engine="sam", object_wkt="", object_area=None, object_at=None)
    world.ctrl.save(model.with_row(world.ctrl.modules(), "m1", widget))
    for name in ("m1", "m2"):
        tab = world.ctrl.tab(name)
        tab.layer_resolver = lambda row: ortho if row.get("layer_id") == "O" else world.layer
        tab.isVisible = lambda: True
    world.ortho, world.drawer, world.found, world.started, world.drawn = ortho, drawer, found, started, drawn
    world.objects = objects
    return world


def card_of(world):
    return next(row for module in world.ctrl.modules() for row in module["rows"] if row["id"] == "m1.w20")


def test_a_duo_of_an_orthophoto_takes_the_object_and_writes_it_but_no_pipette_nor_zone():
    module = importlib.import_module(PKG + ".ui.controllers.panel_actions")
    rows = importlib.import_module(PKG + ".adapters.modules.raster_rows")
    ortho = types.SimpleNamespace(id=lambda: "O")
    is_raster = rows.is_raster
    rows.is_raster = lambda layer: layer is ortho
    try:
        assert module.PanelActions._tools([ortho], [], [], [ortho]) == ("zoom", "follow", "object", "layer")
        # A raster of heights beside it still takes the pipette and the zone
        heights = types.SimpleNamespace(id=lambda: "R")
        rows.is_raster = lambda layer: layer in (ortho, heights)
        assert module.PanelActions._tools([ortho, heights], [], [heights], [ortho]) == (
            "zoom", "follow", "drop", "object", "zone", "layer")
    finally:
        rows.is_raster = is_raster


def test_the_object_clicked_in_an_orthophoto_goes_to_its_card_by_its_colour(pictured):
    button = pictured.ctrl.tab("m1").actions.buttons["object"]
    pictured.actions.refresh()
    assert pictured.ctrl.tab("m1").actions.tools() == ("zoom", "follow", "object", "layer")
    assert button.isEnabled() and button.toolTip() == "Outline an object: Ortho"
    assert not pictured.ctrl.tab("m1").actions.buttons["layer"].isEnabled()  # no object yet
    pictured.actions.act("m1", "object", True)
    pictured.drawer.clicked.emit(point(4.0, 5.0))
    assert pictured.found == [("O", 4.0, 5.0, None)]  # an orthophoto: no choice of its pixels
    card = card_of(pictured)
    assert (card["object_wkt"], card["object_area"], card["object_at"]) == ("Polygon ((0 0, 2 0, 2 2, 0 0))", 2.0,
                                                                           [4.0, 5.0])
    assert status(pictured) == "" and not pictured.drawer.marked and pictured.ran == []
    assert zone_rows(pictured) == [] and pictured.drawer.objects == [("Polygon ((0 0, 2 0, 2 2, 0 0))", "ortho crs")]
    assert pictured.ctrl.tab("m1").actions.buttons["layer"].isEnabled()
    assert pictured.ctrl.tab("m1").actions.buttons["object"].isChecked()  # another click outlines another object


def test_an_object_too_large_or_none_leaves_the_card_as_it_was(pictured):
    pictured.actions.act("m1", "object", True)
    pictured.truncated = True
    pictured.drawer.clicked.emit(point(4.0, 5.0))
    assert status(pictured) == "The object clicked in Ortho is too large to be outlined." and not card_of(
        pictured)["object_wkt"]
    pictured.truncated, pictured.shape = False, Shape(empty=True)
    pictured.drawer.clicked.emit(point(4.0, 5.0))
    assert status(pictured) == "No object under the click in Ortho." and not card_of(pictured)["object_wkt"]
    pictured.drawer.clicked.emit("beside")
    assert status(pictured) == "The click is beside Ortho." and len(pictured.found) == 2


def test_sam_outlines_the_object_of_the_card_unless_the_colour_is_chosen(pictured):
    pictured.sam = "SAM 2.1"
    pictured.actions.act("m1", "object", True)
    pictured.drawer.clicked.emit(point(4.0, 5.0))
    assert pictured.found == [] and len(pictured.started) == 1
    task = pictured.started[-1]
    assert (task.layer_id, task.x, task.y, task.card) == ("O", 4.0, 5.0, ("m1", "m1.w20"))
    task.done(task, True)
    assert card_of(pictured)["object_at"] == [4.0, 5.0] and card_of(pictured)["object_area"] == 2.0
    tab = pictured.ctrl.tab("m1")
    pictured.ctrl._row_changed(pictured.ctrl._generation, tab, dict(card_of(pictured), engine="colour"))
    pictured.text = ("Polygon ((0 0, 3 0, 3 3, 0 0))", 4.5)
    pictured.drawer.clicked.emit(point(6.0, 7.0))
    assert len(pictured.started) == 1 and pictured.found == [("O", 6.0, 7.0, None)]
    assert card_of(pictured)["object_area"] == 4.5 and card_of(pictured)["engine"] == "colour"


def test_the_point_clicked_in_an_orthophoto_goes_too_though_the_tool_went_to_the_other_half(pictured):
    pictured.sam = "SAM 2.1"
    pictured.actions.act("m1", "object", True)
    pictured.drawer.clicked.emit(point(4.0, 5.0))
    pictured.drawer.marked = True
    out_of_view(pictured)
    task = pictured.started[-1]
    task.done(task, True)
    assert card_of(pictured)["object_at"] == [4.0, 5.0] and not pictured.drawer.marked


def test_an_object_sam_outlines_for_a_card_gone_since_goes_nowhere(pictured):
    pictured.sam = "SAM 2.1"
    pictured.actions.act("m1", "object", True)
    pictured.drawer.clicked.emit(point(4.0, 5.0))
    task = pictured.started[-1]
    pictured.ctrl.save(model.without_row(pictured.ctrl.modules(), "m1.w20"))
    task.done(task, True)
    assert all(row["id"] != "m1.w20" for module in pictured.ctrl.modules() for row in module["rows"])
    assert status(pictured) == ""


def test_the_object_of_the_card_is_written_to_a_layer_of_its_own(pictured, monkeypatch):
    made, added, said = [], [], []
    monkeypatch.setattr(pictured.objects, "objects_layer", lambda raster, shapes, name: made.append(
        (raster.id(), shapes, name)) or types.SimpleNamespace(name=lambda: name, featureCount=lambda: len(shapes)))
    monkeypatch.setattr(pictured.module.PanelActions, "_add", lambda actions, copy, source: added.append(source.id()))
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_success", lambda text, *_args: said.append(text))
    assert pictured.actions.write("m1") == [] and made == []
    pictured.actions.act("m1", "object", True)
    pictured.drawer.clicked.emit(point(4.0, 5.0))
    pictured.actions.act("m1", "layer", False)
    assert made == [("O", [("Polygon ((0 0, 2 0, 2 2, 0 0))", 2.0)], "Ortho, objects outlined")] and added == ["O"]
    assert said == ["New layer “Ortho, objects outlined”: 1 features."]


# --- the objects like the one clicked, in a card « Similar objects » ------------------------------------------------

LIKE = [dict(wkt="Polygon ((5 0, 7 0, 7 2, 5 0))", area=2.0, score=0.9),
        dict(wkt="Polygon ((9 0, 11 0, 11 2, 9 0))", area=2.2, score=0.61)]


@pytest.fixture
def alike(pictured, monkeypatch):
    """m1 shows a « Similar objects » of « Ortho » beside its « Clicked object »; the search is a fake one."""
    looked, started = [], []
    searching = types.ModuleType(PKG + ".adapters.modules.raster_alike")
    searching.colour_search = lambda layer, reference, at, visible: looked.append(
        (layer.id(), reference, at, visible)) or list(pictured.like)

    def start(layer, reference, at, visible, side, sam, done):
        task = types.SimpleNamespace(reference=reference, at=at, visible=visible, sam=sam, done=done, failure="",
                                     found=[], canceled=False, stopped=False)
        task.isCanceled, task.cancel = lambda: task.canceled, lambda: setattr(task, "canceled", True)
        started.append(task)
        return task
    searching.start = start
    monkeypatch.setitem(sys.modules, searching.__name__, searching)
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.modules"), "raster_alike", searching, raising=False)
    monkeypatch.setattr(pictured.module.PanelActions, "_visible", lambda actions, layer: "in view")
    widget = dict(id="m1.w21", kind="objects_alike", layer_id="O", layer_name="Ortho", field="",
                  title="Similar objects", likeness=68, found=[], rejected=[], searched_from="")
    pictured.ctrl.save(model.with_row(pictured.ctrl.modules(), "m1", widget))
    pictured.like, pictured.looked, pictured.searches = LIKE, looked, started
    return pictured


def alike_of(world):
    return next(row for module in world.ctrl.modules() for row in module["rows"] if row["id"] == "m1.w21")


def test_the_objects_like_the_one_outlined_by_its_colour_go_to_their_card(alike):
    margin = alike.ctrl.tab("m1").actions
    alike.actions.refresh()
    assert margin.tools() == ("zoom", "follow", "object", "alike", "layer")
    assert not margin.buttons["alike"].isEnabled() and "outline an object first" in margin.buttons["alike"].toolTip()
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))
    reference = "Polygon ((0 0, 2 0, 2 2, 0 0))"
    assert card_of(alike)["object_wkt"] == reference  # the clicked object goes to its own card first
    assert alike.looked == [("O", reference, [4.0, 5.0], "in view")]
    held = alike_of(alike)
    assert [item["score"] for item in held["found"]] == [0.9, 0.61] and held["searched_from"] == reference
    alike.actions.refresh()
    pink = [entry for entry in alike.drawer.objects if len(entry) == 3]
    assert [entry[0] for entry in pink] == [LIKE[0]["wkt"]]  # 61 % is less alike than the card asks
    assert margin.buttons["alike"].isEnabled() and margin.buttons["alike"].toolTip() == (
        "Look for similar objects in the map: Ortho")
    alike.like = LIKE[1:]
    alike.actions.act("m1", "alike", False)  # the map moved: looked for again from the same object
    assert alike.looked[-1] == ("O", reference, [4.0, 5.0], "in view") and len(alike_of(alike)["found"]) == 1


def test_sam_looks_for_the_objects_like_it_in_the_background_and_another_click_stops_it(alike):
    alike.sam = "SAM 2.1"
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))
    outlining = alike.started[-1]
    outlining.done(outlining, True)
    assert alike.looked == [] and len(alike.searches) == 1 and status(alike) == "Looking for similar objects in the map…"
    search = alike.searches[-1]
    assert (search.reference, search.at, search.visible, search.sam) == (
        "Polygon ((0 0, 2 0, 2 2, 0 0))", [4.0, 5.0], "in view", "SAM 2.1")
    alike.drawer.clicked.emit(point(6.0, 7.0))  # another object: this search is no longer awaited
    assert search.canceled or search.stopped
    search.found = LIKE
    search.done(search, True)
    assert alike_of(alike)["found"] == [] and status(alike) == "Preparing the segmentation of this area…"
    outlining = alike.started[-1]
    outlining.done(outlining, True)
    search = alike.searches[-1]
    search.found = LIKE
    search.done(search, True)
    assert len(alike_of(alike)["found"]) == 2 and status(alike) == ""


def test_a_search_that_failed_says_why_and_one_for_a_card_gone_goes_nowhere(alike):
    alike.sam = "SAM 2.1"
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))
    alike.started[-1].done(alike.started[-1], True)
    search = alike.searches[-1]
    search.failure = "the model is damaged"
    search.done(search, False)
    assert status(alike) == "The segmentation of this area failed: the model is damaged"
    alike.actions.act("m1", "alike", False)
    search = alike.searches[-1]
    alike.ctrl.save(model.without_row(alike.ctrl.modules(), "m1.w21"))
    search.found = LIKE
    search.done(search, True)
    assert all(row["id"] != "m1.w21" for module in alike.ctrl.modules() for row in module["rows"])


def test_the_objects_kept_are_written_with_the_one_clicked(alike, monkeypatch):
    made = []
    monkeypatch.setattr(alike.objects, "objects_layer", lambda raster, shapes, name: made.append(
        (raster.id(), shapes, name)) or types.SimpleNamespace(name=lambda: name, featureCount=lambda: len(shapes)))
    monkeypatch.setattr(alike.module.PanelActions, "_add", lambda actions, copy, source: None)
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_success", lambda text, *_args: None)
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))
    alike.actions.act("m1", "layer", False)
    assert made == [("O", [("Polygon ((0 0, 2 0, 2 2, 0 0))", 2.0), (LIKE[0]["wkt"], 2.0)], "Ortho, objects outlined")]


def replaced(world, row):
    """The row of the same id replaced by ``row``, as an edit or the agent would save it."""
    import copy
    modules = copy.deepcopy(world.ctrl.modules())
    for module in modules:
        module["rows"] = [dict(row) if item["id"] == row["id"] else item for item in module["rows"]]
    world.ctrl.save(modules)


def test_a_search_goes_only_to_a_card_that_still_reads_its_photo(alike):
    alike.sam = "SAM 2.1"
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))
    alike.started[-1].done(alike.started[-1], True)
    search = alike.searches[-1]
    replaced(alike, dict(alike_of(alike), layer_id="Q", layer_name="Other"))  # edited to read another photo
    search.found = LIKE
    search.done(search, True)
    assert alike_of(alike)["found"] == [] and alike_of(alike)["layer_id"] == "Q"
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))
    replaced(alike, dict(alike_of(alike), layer_id="O", layer_name="Ortho"))
    alike.actions.act("m1", "alike", False)
    search = alike.searches[-1]
    other = dict(card_of(alike), id="m1.w21")  # the card removed, and its id taken by another widget
    replaced(alike, other)
    search.found = LIKE
    search.done(search, True)
    assert alike_of(alike)["kind"] == "clicked_object" and "found" not in alike_of(alike)


def test_a_search_with_sam_from_another_object_takes_away_what_the_one_before_found(alike):
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))  # by its colour: found at once
    assert len(alike_of(alike)["found"]) == 2
    alike.sam = "SAM 2.1"
    alike.drawer.clicked.emit(point(6.0, 7.0))
    alike.text = ("Polygon ((0 0, 3 0, 3 3, 0 0))", 4.5)
    alike.started[-1].done(alike.started[-1], True)
    assert len(alike.searches) == 1 and alike_of(alike)["found"] == [] and alike_of(alike)["searched_from"] == ""
    assert not [entry for entry in alike.drawer.objects if len(entry) == 3]  # no pink left on the map
    search = alike.searches[-1]
    alike.actions.act("m1", "alike", False)  # the same object looked for again: nothing to take away
    assert alike.searches[-1] is not search and alike_of(alike)["searched_from"] == ""


def test_keep_nearby_chooses_the_features_near_the_objects_kept_and_the_one_clicked(alike, monkeypatch):
    similar = importlib.import_module(PKG + ".core.modules.similar_objects")
    near = importlib.import_module(PKG + ".adapters.modules.near_features")
    asked = []
    monkeypatch.setattr(near, "within", lambda layer, wkts, crs, distance, context: asked.append(
        (layer.id(), list(wkts), crs, distance)) or [7, 3])
    monkeypatch.setattr(alike.module.PanelActions, "layers", lambda actions, module_id: [alike.layer])
    alike.layer.selectByIds = lambda ids: setattr(alike.said, "selected", list(ids))
    alike.actions.refresh()
    card = alike.ctrl.tab("m1").control("m1.w21")
    assert card.near_box.isEnabled() and card.near_box.text() == "Keep nearby: Places"
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))  # by its colour: found at once
    reference, tab = "Polygon ((0 0, 2 0, 2 2, 0 0))", alike.ctrl.tab("m1")
    assert kept(alike) == [] and asked == []  # nothing chosen near until the box is ticked
    alike.ctrl._row_changed(alike.ctrl._generation, tab, similar.with_near(alike_of(alike), 25))
    _APP.processEvents()
    assert asked == [("L", [reference, LIKE[0]["wkt"]], "ortho crs", 25)]
    assert [row["chosen"] for row in kept(alike)] == [[3, 7]] and alike.said.selected == [3, 7]
    alike.ctrl._row_changed(alike.ctrl._generation, tab, similar.toggled(alike_of(alike), 0))  # rejected
    _APP.processEvents()
    assert asked[-1] == ("L", [reference], "ortho crs", 25)
    alike.ctrl._row_changed(alike.ctrl._generation, tab, similar.with_near(alike_of(alike), 0))  # unticked
    _APP.processEvents()
    assert len(asked) == 2 and [row["chosen"] for row in kept(alike)] == [[]] and alike.said.selected == []


@pytest.mark.parametrize("was, metres", [(0, 25), (25, 50), (25, 0)])  # those its card takes (similar_objects.NEAR)
def test_the_agent_that_sets_keep_nearby_asks_its_passes_as_the_agent(alike, monkeypatch, was, metres):
    """28/12/2026: chosen by a timer after its call, the features near were taken for a choice of the user: the pass
    started in the middle of the turn and filtered the layers protected from the agent."""
    similar = importlib.import_module(PKG + ".core.modules.similar_objects")
    near = importlib.import_module(PKG + ".adapters.modules.near_features")
    ctrl = alike.ctrl
    monkeypatch.setattr(ctrl._auto_timer, "start", lambda *args: None)  # their passes wait to be started
    monkeypatch.setattr(near, "within", lambda layer, wkts, crs, distance, context: [distance])
    monkeypatch.setattr(alike.module.PanelActions, "layers", lambda actions, module_id: [alike.layer])
    alike.layer.selectByIds = lambda ids: None

    def changed(distance, **asked):
        """The distance of the card, set by its form, or by set_widget with ``hold``."""
        row = similar.with_near(alike_of(alike), distance)
        monkeypatch.setattr(ctrl, "_prepared_widget", lambda *_args: (ctrl.modules(), row))
        ctrl.save_widget("m1", {}, "m1.w21", **asked)
        _APP.processEvents()
        return [row["chosen"] for row in kept(alike)]
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))  # by its colour: found at once
    assert changed(10) == [[10]] and changed(was) == [[was] if was else []]
    ctrl.set_direct(True)
    try:
        ctrl._auto.clear()
        ctrl.begin_turn()
        assert changed(metres, hold=True) == [[metres] if metres else []]
        assert list(ctrl._auto) == ["m1"] and ctrl._turn_held == ctrl._by_agent == {"m1"}
        assert changed(10) == [[10]]  # by the user, in its form
        assert list(ctrl._auto) == ["m1"] and not ctrl._turn_held and not ctrl._by_agent
    finally:
        ctrl._auto.clear()


def test_keep_nearby_says_when_nothing_is_near(alike, monkeypatch):
    similar = importlib.import_module(PKG + ".core.modules.similar_objects")
    near = importlib.import_module(PKG + ".adapters.modules.near_features")
    monkeypatch.setattr(near, "within", lambda layer, wkts, crs, distance, context: [])
    monkeypatch.setattr(alike.module.PanelActions, "layers", lambda actions, module_id: [alike.layer])
    alike.layer.selectByIds = lambda ids: setattr(alike.said, "selected", list(ids))
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))
    alike.ctrl._row_changed(alike.ctrl._generation, alike.ctrl.tab("m1"), similar.with_near(alike_of(alike), 10))
    _APP.processEvents()
    assert status(alike) == "Nothing of Places is within 10 m of the objects kept." and kept(alike) == []


def test_keep_nearby_leaves_a_choice_alone_before_an_object_is_clicked_and_what_others_said(alike, monkeypatch):
    similar = importlib.import_module(PKG + ".core.modules.similar_objects")
    near = importlib.import_module(PKG + ".adapters.modules.near_features")
    asked, near_ids = [], [7]
    monkeypatch.setattr(near, "within", lambda layer, wkts, crs, distance, context: asked.append(distance)
                        or list(near_ids))
    monkeypatch.setattr(alike.module.PanelActions, "layers", lambda actions, module_id: [alike.layer])
    alike.layer.selectByIds = lambda ids: setattr(alike.said, "selected", list(ids))
    tab = alike.ctrl.tab("m1")
    alike.actions.choose("m1", alike.layer)  # 4 and 2, chosen by hand
    alike.ctrl._row_changed(alike.ctrl._generation, tab, similar.with_near(alike_of(alike), 25))
    _APP.processEvents()
    assert asked == [] and [row["chosen"] for row in kept(alike)] == [[2, 4]]  # no object to be near yet
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))
    _APP.processEvents()
    assert asked and [row["chosen"] for row in kept(alike)] == [[7]]
    tab.set_status("Said by another.", True)
    alike.ctrl._row_changed(alike.ctrl._generation, tab, similar.toggled(alike_of(alike), 0))
    _APP.processEvents()
    assert status(alike) == "Said by another."  # « Keep nearby » takes back only what it said itself
    near_ids[:] = []
    alike.ctrl._row_changed(alike.ctrl._generation, tab, similar.toggled(alike_of(alike), 0))
    _APP.processEvents()
    assert status(alike) == "Nothing of Places is within 25 m of the objects kept."
    near_ids[:] = [3]
    alike.ctrl._row_changed(alike.ctrl._generation, tab, similar.toggled(alike_of(alike), 0))
    _APP.processEvents()
    assert "Nothing of" not in status(alike) and [row["chosen"] for row in kept(alike)] == [[3]]  # the panel says


def test_keep_nearby_chooses_in_each_layer_one_refusing_or_failing_leaves_the_others(alike, monkeypatch):
    similar = importlib.import_module(PKG + ".core.modules.similar_objects")
    near = importlib.import_module(PKG + ".adapters.modules.near_features")
    others = [types.SimpleNamespace(id=lambda name=name: name, name=lambda name=name: name, subsetString=lambda: "",
                                    selectedFeatureCount=lambda: 0, isSpatial=lambda: True)
              for name in ("Bad", "Gone")]

    def within(layer, wkts, crs, distance, context):
        if layer.id() == "Bad":
            raise ValueError("Bad has no field that tells its features apart.")
        if layer.id() == "Gone":
            raise RuntimeError("wrapped C/C++ object has been deleted")
        return [3]
    monkeypatch.setattr(near, "within", within)
    monkeypatch.setattr(alike.module.PanelActions, "layers", lambda actions, module_id: others + [alike.layer])
    alike.layer.selectByIds = lambda ids: setattr(alike.said, "selected", list(ids))
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))
    alike.ctrl._row_changed(alike.ctrl._generation, alike.ctrl.tab("m1"), similar.with_near(alike_of(alike), 50))
    _APP.processEvents()
    assert [row["chosen"] for row in kept(alike)] == [[3]] and alike.said.selected == [3]
    assert status(alike) == "Bad has no field that tells its features apart."


def test_keep_nearby_waits_for_the_operation_under_way(alike, monkeypatch):
    similar = importlib.import_module(PKG + ".core.modules.similar_objects")
    near = importlib.import_module(PKG + ".adapters.modules.near_features")
    asked = []
    monkeypatch.setattr(near, "within", lambda layer, wkts, crs, distance, context: asked.append(distance) or [3])
    monkeypatch.setattr(alike.module.PanelActions, "layers", lambda actions, module_id: [alike.layer])
    monkeypatch.setattr(alike.module, "NEAR_WAIT_MS", 1)
    alike.layer.selectByIds = lambda ids: setattr(alike.said, "selected", list(ids))
    alike.actions.act("m1", "object", True)
    alike.drawer.clicked.emit(point(4.0, 5.0))
    alike.ctrl.save(model.with_row(alike.ctrl.modules(), "m1", similar.with_near(alike_of(alike), 10)))
    alike.ctrl._feedback = object()  # a filter runs
    try:
        alike.actions.near_soon("m1")
        QTest.qWait(30)
        assert asked == []
    finally:
        alike.ctrl._feedback = None
    QTest.qWait(30)
    assert asked == [10] and [row["chosen"] for row in kept(alike)] == [[3]]
