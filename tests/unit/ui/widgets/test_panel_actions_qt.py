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
        drawn = QtCore.pyqtSignal(object)
        shape, on, outlines, gone = "rectangle", False, (), False

        def is_on(self):
            return self.on

        def start(self, shape=""):
            self.on = True

        def show(self, zones):
            self.outlines = list(zones)

        def show_cuts(self, cuts):
            self.cuts = list(cuts)

        def teardown(self):
            self.gone = True
    drawer = world.actions._drawer = Drawer()
    drawer.drawn.connect(world.actions._zone_drawn)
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
    world.raster, world.drawer = raster, drawer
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
