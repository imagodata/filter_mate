"""The margin of the upper panel of a duo (ui/widgets/action_margin.py) and what its buttons do on the map
(ui/controllers/panel_actions.py), with the real controller of the panels."""
import importlib
import types

import pytest

from . import test_module_tab_qt as support
from . import test_panel_duo_actions_qt as duos_support
from .test_module_tab_qt import _APP, PKG, QtCore, QtWidgets, model
from .test_spatial_row_qt import QTest

real_qt, host, passes, duo = support.real_qt, support.host, support.passes, duos_support.duo
pytestmark = pytest.mark.unit
BUTTONS = ["zoom", "follow", "pick", "zone", "layer"]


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
    monkeypatch.setattr(ctrl._dock, "iface", iface, raising=False)
    monkeypatch.setattr(module.store, "layer_of", lambda row, project=None: layer)
    monkeypatch.setattr(module.PanelActions, "_keys", staticmethod(lambda chosen, field: sorted(said.selected)))
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    key = types.SimpleNamespace(is_field=True, name="id")
    monkeypatch.setattr(probe, "stable_key_for_layer", lambda chosen: key)
    zoom = importlib.import_module(PKG + ".adapters.modules.result_zoom")
    monkeypatch.setattr(zoom, "zoom_to_layers",
                        lambda layers, selected, project, shown: said.zoomed.append((len(layers), selected)) or True)
    actions = ctrl._margin = module.PanelActions(ctrl)
    actions._hand_timer.setInterval(60000)  # a click on the map stays the last thing done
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
    assert [name for name, button in actions.buttons.items() if button.isCheckable()] == ["follow", "pick", "zone"]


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
    assert buttons["zoom"].toolTip() == "Zoom to what is chosen" and buttons["layer"].isEnabled()
    assert buttons["pick"].toolTip() == "Choose on the map: Places"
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
