"""What is chosen in a widget of a panel carries on (ui/controllers/choice_follower.py): the active layer, then
EXPLORING and FILTERING. The whole way, with the filter after it, is tests/qgis_headless/check_choice_follow.py."""
import importlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import _APP, PKG, QtCore, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit


class Layer:
    def __init__(self, name, selected=(), spatial=True, editable=False):
        self._id, self.selected, self.spatial, self.editable = name, list(selected), spatial, editable

    def id(self):
        return self._id

    def isSpatial(self):
        return self.spatial

    def isEditable(self):
        return self.editable

    def selectedFeatureIds(self):
        return list(self.selected)

    def selectedFeatureCount(self):
        return len(self.selected)

    def removeSelection(self):
        self.selected = []

    def select(self, ids):
        self.selected = list(ids)

    def triggerRepaint(self):
        pass


class Cloud(Layer):
    """Of another kind than the vector layers."""


class Dock(QtCore.QObject):
    def __init__(self, layers):
        super().__init__()
        self.active, self.events = None, []
        self.iface = SimpleNamespace(activeLayer=lambda: self.active, setActiveLayer=self._activated)
        self.project_props = {"OPTIONS": {"LAYERS": {"LINK_LEGEND_LAYERS_AND_CURRENT_LAYER_FLAG": True}}}
        self.current_layer, self.current_exploring_groupbox = layers["away"], "single_selection"
        self.select_button = True
        self.pushButton_checkable_exploring_selecting = SimpleNamespace(isChecked=lambda: self.select_button)
        self._exploring_ctrl = SimpleNamespace(_sync_widgets_from_qgis_selection=lambda group=None: self.events.append(
            ("exploring", self.current_layer.id(), self.current_layer.selectedFeatureIds(), group)))
        self._fm_native = SimpleNamespace(sync=Mock())

    def _activated(self, layer):
        self.active = layer
        self.events.append(("active", layer.id()))

    def manageSignal(self, names, what):
        assert names == ["QGIS", "LAYER_TREE_VIEW"]
        self.events.append(what)

    def current_layer_changed(self, layer, manual_change=False):
        assert manual_change
        self.current_layer = layer
        self.events.append(("layer", layer.id()))

    def said(self):
        """What happened since the last time."""
        events, self.events = self.events, []
        return events


@pytest.fixture
def scene(real_qt, monkeypatch):  # noqa: F811
    follower = importlib.import_module(PKG + ".ui.controllers.choice_follower")  # with the Qt of the tests
    layers = {name: Layer(name) for name in ("L", "V", "away")}
    layers["T"] = Layer("T", spatial=False)
    layers["C"] = Cloud("C")
    monkeypatch.setattr(follower, "QgsVectorLayer", type("Vector", (Layer,), {}))
    for name in ("L", "V", "T", "away"):
        layers[name].__class__ = follower.QgsVectorLayer
    shown = {"exploring"}
    monkeypatch.setattr(follower, "section_open", lambda dock, key: key in shown)
    monkeypatch.setattr(importlib.import_module(PKG + ".ui.controllers.selection_modes"), "select_quietly",
                        lambda layer, ids: layer.select(ids))
    dock = Dock(layers)

    class Panels(QtCore.QObject):
        _dock, _closed, _project = dock, False, SimpleNamespace(mapLayer=layers.get)
        _driver = SimpleNamespace(facets=None)
    panels = Panels()
    made = follower.ChoiceFollower(panels)

    def choose(layer_id, *selected, host="module_m1"):
        if layer_id in layers and layer_id != "T":
            layers[layer_id].selected = list(selected)
        made.chosen(host, layer_id)
        made.chosen(host, layer_id)  # several values in a row are followed once
        assert made._timer.isActive() and dock.events == []
        made._timer.stop()
        made._follow()
        return dock.said()
    yield SimpleNamespace(dock=dock, panels=panels, layers=layers, shown=shown, follower=made, choose=choose)
    made.forget()
    _APP.processEvents()


def test_the_layer_of_a_choice_becomes_the_active_one_and_exploring_holds_what_is_selected(scene):
    """The dock linked to the legend does not hear it twice."""
    assert scene.choose("L", 3) == ["disconnect", ("active", "L"), "connect", ("layer", "L"),
                                    ("exploring", "L", [3], "single_selection")]
    assert scene.choose("L", 3, 4, 5) == [("exploring", "L", [3, 4, 5], "multiple_selection")]
    assert scene.dock._fm_native.sync.call_count == 2


def test_a_choice_taken_back_empties_exploring_and_only_then(scene):
    assert scene.choose("L")[-1] == ("layer", "L"), "nothing chosen here before: EXPLORING keeps what it shows"
    scene.choose("L", 3)
    assert scene.choose("L") == [("exploring", "L", [], "multiple_selection")]
    assert scene.choose("L") == []


def test_an_expression_of_exploring_gives_way_to_the_features_chosen(scene):
    scene.dock.current_exploring_groupbox = "custom_selection"
    assert scene.choose("L", 3)[-1] == ("exploring", "L", [3], "single_selection")


def test_out_of_view_exploring_and_filtering_wait_until_one_of_them_opens(scene):
    scene.shown.clear()
    assert scene.choose("L", 3) == ["disconnect", ("active", "L"), "connect"]
    scene.follower.look()
    assert scene.dock.said() == []
    scene.shown.add("filtering")
    scene.follower.look()
    assert scene.dock.said() == [("layer", "L"), ("exploring", "L", [3], "single_selection")]
    scene.follower.look()
    assert scene.dock.said() == []  # taken once


def test_a_layer_the_user_went_to_since_is_left_as_it_is(scene):
    scene.shown.clear()
    scene.choose("L", 3)
    scene.dock.active = scene.layers["V"]
    scene.shown.add("exploring")
    scene.follower.look()
    assert scene.dock.said() == []


def test_the_layer_being_drawn_keeps_the_tools_of_qgis(scene):
    scene.dock.active = scene.layers["V"]
    scene.layers["V"].editable = True
    assert scene.choose("L", 3) == []
    assert scene.choose("V", 2) == [("layer", "V"), ("exploring", "V", [2], "single_selection")]


def test_a_table_leads_to_the_layer_of_the_map_linked_to_it(scene):
    assert scene.choose("T") == []  # linked to none
    reading = SimpleNamespace(told=("T", "V"), layers=("L",), covers=lambda layer_id: layer_id == "T")
    scene.panels._driver.facets = SimpleNamespace(of=lambda host_id: reading if host_id == "module_m1" else None)
    assert scene.choose("T") == []  # nothing selected there
    scene.layers["L"].selected = [1, 2]
    assert scene.choose("T")[-1] == ("exploring", "L", [1, 2], "multiple_selection")
    assert scene.choose("T", host="module_m2") == []


def test_exploring_kept_apart_from_the_map_takes_the_layer_alone(scene):
    scene.dock.select_button = False
    assert scene.choose("L", 3)[-1] == ("layer", "L")


def test_a_filter_under_way_is_let_over_first(scene):
    scene.dock._filtering_in_progress = True
    assert scene.choose("L", 3) == ["disconnect", ("active", "L"), "connect"]
    assert scene.follower._again.isActive()
    scene.dock._filtering_in_progress = False
    scene.follower.look()
    assert scene.dock.said()[0] == ("layer", "L")


def test_a_point_cloud_is_followed_without_features(scene):
    """Its widgets select no feature: the layer is the active one, EXPLORING keeps its own groups."""
    assert scene.choose("C") == ["disconnect", ("active", "C"), "connect", ("layer", "C")]


def test_nothing_follows_once_the_project_or_the_plugin_went(scene):
    scene.follower.chosen("module_m1", "L")
    scene.follower.forget()
    assert not scene.follower._timer.isActive()
    scene.panels._closed = True
    assert scene.choose("L", 3) == []
    scene.panels._closed, scene.dock.iface = False, SimpleNamespace()
    assert scene.choose("L", 3) == []
