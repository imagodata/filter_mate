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
        self.shown = list(range(1, 501))  # the features its filter leaves
        self.counted = None  # what the layer answers when it does not count them

    def featureCount(self):
        return len(self.shown) if self.counted is None else self.counted

    def getFeatures(self, request):
        return [SimpleNamespace(id=lambda fid=fid: fid) for fid in self.shown[:request.limit]]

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
        self.active, self.events, self.held = None, [], None
        self.iface = SimpleNamespace(activeLayer=lambda: self.active, setActiveLayer=self._activated)
        self.project_props = {"OPTIONS": {"LAYERS": {"LINK_LEGEND_LAYERS_AND_CURRENT_LAYER_FLAG": True}}}
        self.current_layer, self.current_exploring_groupbox = layers["away"], "single_selection"
        self.select_button = True
        self.pushButton_checkable_exploring_selecting = SimpleNamespace(isChecked=lambda: self.select_button)
        # Given features: those a filter left, nothing being selected on the map
        self._exploring_ctrl = SimpleNamespace(_sync_widgets_from_qgis_selection=lambda given=None, group=None: (
            self.events.append(("exploring", self.current_layer.id(), self.current_layer.selectedFeatureIds()
                                if given is None else [feature.id() for feature in given], group))))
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
        if self.held is not None:
            layer.select(self.held)  # linked to the map, EXPLORING selects what it held of the layer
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
    # A panel that filters at each choice (m9), and what it chooses: {layer: its conditions}
    chosen = {}
    monkeypatch.setattr(follower.apply_plan, "plan", lambda module, *_quotes: SimpleNamespace(conditions=dict(chosen)))
    monkeypatch.setattr(follower, "QgsFeatureRequest", lambda: SimpleNamespace(
        setLimit=lambda limit: SimpleNamespace(limit=limit)))
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.qgis.source_capability_probe"), "counts_cheaply",
                        lambda layer: not getattr(layer, "slow", False))

    class Panels(QtCore.QObject):
        _dock, _closed, _project = dock, False, SimpleNamespace(mapLayer=layers.get)
        _driver = SimpleNamespace(facets=None)
        _feedback, _confirming, _auto = None, None, {}

        def working(self):
            return self._feedback is not None or self._confirming is not None

        def modules(self):
            return [{"id": "m1", "rows": []}, {"id": "m9", "auto": True, "rows": []}]
    panels = Panels()
    criteria = {}  # {panel: the criteria it holds}, as PanelCriteria.every: none once Undo or « Clear » took them back
    panels._view = SimpleNamespace(criteria=SimpleNamespace(every=lambda: criteria))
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
    yield SimpleNamespace(dock=dock, panels=panels, layers=layers, shown=shown, follower=made, choose=choose,
                          chosen=chosen, criteria=criteria)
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


def test_exploring_holds_the_choice_whether_its_button_links_it_to_the_map_or_not(scene):
    """Asked on 18/12/2026: the button is off by default, and EXPLORING of another tab showed no place chosen."""
    scene.dock.select_button = False
    assert scene.choose("L", 3)[-1] == ("exploring", "L", [3], "single_selection")


def test_a_panel_that_filters_at_each_choice_hands_over_what_its_filter_leaves(scene):
    """Nothing is selected on the map: the place chosen is the one feature the layer shows."""
    scene.chosen["L"], scene.layers["L"].shown = ("name = 'Casa'",), [7]
    assert scene.choose("L", host="module_m9")[-2:] == [("layer", "L"), ("exploring", "L", [7], "single_selection")]
    assert scene.layers["L"].selected == []
    scene.layers["L"].shown = [7, 8, 9]
    assert scene.choose("L", host="module_m9") == [("exploring", "L", [7, 8, 9], "multiple_selection")]
    # Taken back in the panel: its filter goes, and EXPLORING holds nothing of it any more
    scene.chosen.clear()
    scene.layers["L"].shown = list(range(1, 501))
    assert scene.choose("L", host="module_m9") == [("exploring", "L", [], "multiple_selection")]
    assert scene.choose("L", host="module_m9") == []


def test_what_the_filter_leaves_is_read_not_counted(scene):
    """A GeoPackage without its table of counts answers the count of the whole layer, filtered or not (reviewed on
    2026-12-18): seven features left of 930 are still the ones chosen."""
    scene.chosen["L"], scene.layers["L"].shown, scene.layers["L"].counted = ("name = 'Casa'",), [7], 930
    assert scene.choose("L", host="module_m9")[-1] == ("exploring", "L", [7], "single_selection")


def test_what_exploring_selected_of_the_layer_before_is_not_left_on_the_map(scene):
    """Linked to the map, EXPLORING selects again what it held when it takes the layer: the feature of another day
    would stay selected beside the place the panel filters by."""
    scene.chosen["L"], scene.layers["L"].shown, scene.dock.held = ("name = 'Casa'",), [7], [42]
    assert scene.choose("L", host="module_m9")[-1] == ("exploring", "L", [7], "single_selection")
    assert scene.layers["L"].selected == []


def test_a_question_of_a_panel_is_let_answered_first(scene):
    scene.chosen["L"], scene.layers["L"].shown = ("name = 'Casa'",), [7]
    scene.panels._confirming = "m9"  # its filter on large targets waits for an answer
    assert scene.choose("L", host="module_m9") == ["disconnect", ("active", "L"), "connect"]
    assert scene.follower._again.isActive()
    scene.panels._confirming = None
    scene.follower.look()
    assert scene.dock.said()[-1] == ("exploring", "L", [7], "single_selection")


def test_a_filter_that_is_not_of_the_panel_is_no_choice(scene):
    """The layer came filtered (twelve steps of a day): a panel that chooses nothing there hands nothing over; nor
    does one that waits for Filter, a layer slow to read, or more features than EXPLORING lists as chosen."""
    scene.layers["L"].shown = [1, 2, 3]
    assert scene.choose("L", host="module_m9")[-1] == ("layer", "L")
    scene.chosen["L"] = ("type = 'museum'",)
    assert scene.choose("L", host="module_m1") == []
    scene.layers["L"].slow = True
    assert scene.choose("L", host="module_m9") == []
    scene.layers["L"].slow, scene.layers["L"].shown = False, list(range(1, 202))
    assert scene.choose("L", host="module_m9") == []
    scene.layers["L"].shown = list(range(1, 201))
    assert scene.choose("L", host="module_m9")[-1][3] == "multiple_selection"


def test_the_pass_of_a_panel_is_let_over_before_exploring_reads_the_layer(scene):
    scene.chosen["L"], scene.layers["L"].shown = ("name = 'Casa'",), [7]
    scene.panels._auto = {"m9": None}  # asked, not started
    assert scene.choose("L", host="module_m9") == ["disconnect", ("active", "L"), "connect"]
    assert scene.follower._again.isActive()
    scene.panels._auto, scene.panels._feedback = {}, object()  # it runs
    scene.follower.look()
    assert scene.dock.said() == [] and scene.follower._again.isActive()
    scene.panels._feedback = None
    scene.follower.look()
    assert scene.dock.said() == [("layer", "L"), ("exploring", "L", [7], "single_selection")]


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


class _Signal:
    """``selectionChanged`` of a layer, for the follower to hear."""

    def __init__(self):
        self.heard = []

    def connect(self, slot):
        self.heard.append(slot)

    def disconnect(self, slot):
        self.heard.remove(slot)

    def emit(self):
        for slot in list(self.heard):
            slot()


def test_a_choice_no_longer_selected_is_taken_back_from_exploring(scene):
    """Undo, Unfilter or « Clear » empty the selection without a choice in a widget: EXPLORING held the features of
    before, the band said « nothing chosen » and Filter filtered by them (seen on 20/12/2026)."""
    layer, follower = scene.layers["L"], scene.follower
    layer.selectionChanged = _Signal()
    scene.choose("L", 3, 4)
    assert layer.selectionChanged.heard, "the layer handed over is followed"
    layer.selected = [3]
    layer.selectionChanged.emit()
    assert not follower._back.isActive(), "still chosen: nothing to take back"
    layer.selected = []
    layer.selectionChanged.emit()
    assert follower._back.isActive() and scene.dock.said() == []
    follower._back.stop()
    follower._take_back()
    assert scene.dock.said() == [("exploring", "L", [], "multiple_selection")]
    assert not layer.selectionChanged.heard, "taken back: followed no more"
    layer.selectionChanged.emit()
    assert not follower._back.isActive()


def test_what_is_chosen_again_meanwhile_or_shown_elsewhere_is_not_taken_back(scene):
    layer, follower = scene.layers["L"], scene.follower
    layer.selectionChanged = _Signal()
    scene.choose("L", 3)
    layer.selected = []
    layer.selectionChanged.emit()
    follower._back.stop()
    layer.selected = [7]  # a filter that selects again what it kept
    follower._take_back()
    assert scene.dock.said() == []
    layer.selected = []
    scene.dock.current_layer = scene.layers["away"]  # the user went to another layer in EXPLORING
    follower._take_back()
    assert scene.dock.said() == []


def test_a_filter_under_way_is_waited_for_before_the_choice_is_taken_back(scene):
    layer, follower = scene.layers["L"], scene.follower
    layer.selectionChanged = _Signal()
    scene.choose("L", 3)
    layer.selected = []
    scene.dock._filtering_in_progress = True
    follower._take_back()
    assert scene.dock.said() == [] and follower._back.isActive()
    follower._back.stop()
    scene.dock._filtering_in_progress = False
    follower._take_back()
    assert scene.dock.said() == [("exploring", "L", [], "multiple_selection")]


def test_a_selection_that_filter_spent_is_not_a_choice_taken_back(scene):
    """The task of Filter removes the selection of the layers of some providers, the user may empty the map: the
    panel still holds its criterion, EXPLORING keeps what it was handed and Filter filters by it again."""
    layer, follower = scene.layers["L"], scene.follower
    layer.selectionChanged = _Signal()
    scene.choose("L", 3)
    scene.criteria["module_m1"] = ["cafe"]
    layer.selected = []
    layer.selectionChanged.emit()
    follower._back.stop()
    follower._take_back()
    assert scene.dock.said() == [] and layer.selectionChanged.heard, "still handed over, still followed"
    scene.criteria.clear()  # Undo, Unfilter or « Clear » since: nothing is chosen in the panels
    layer.selectionChanged.emit()
    follower._back.stop()
    follower._take_back()
    assert scene.dock.said() == [("exploring", "L", [], "multiple_selection")]


def test_a_choice_on_its_way_is_followed_before_anything_is_taken_back(scene):
    layer, follower = scene.layers["L"], scene.follower
    layer.selectionChanged = _Signal()
    scene.choose("L", 3)
    layer.selected = []
    follower.chosen("module_m1", "L")  # chosen again in a widget, not followed yet
    follower._take_back()
    assert scene.dock.said() == [] and follower._back.isActive(), "asked again once the choice is followed"
    follower._back.stop()
    follower._timer.stop()
    del scene.panels._view  # the panels cannot be read: nothing is taken back
    follower._take_back()
    assert scene.dock.said() == []


def test_a_choice_that_waits_out_of_view_does_not_hold_the_take_back_for_ever(scene):
    """Review of 20/12/2026: a layer owed to EXPLORING while neither it nor FILTERING shows stayed owed, and what was
    taken back was asked again every 400 ms for ten minutes."""
    layer, follower = scene.layers["L"], scene.follower
    layer.selectionChanged = _Signal()
    scene.choose("L", 3)
    scene.shown.clear()
    scene.choose("V", 2)  # owed: nothing takes it out of view
    assert follower._owed == "V"
    scene.dock.active = layer
    layer.selected = []
    follower._take_back()
    assert not follower._back.isActive()
    assert scene.dock.said() == [("exploring", "L", [], "multiple_selection")]


def test_what_another_panel_chooses_does_not_keep_a_choice_that_went(scene):
    """Review of 20/12/2026: a criterion in any panel of the project kept what was handed over from this one."""
    layer, follower = scene.layers["L"], scene.follower
    layer.selectionChanged = _Signal()
    scene.choose("L", 3)
    scene.criteria["module_m2"] = ["museum"]  # chosen in another panel, on another layer
    layer.selected = []
    follower._take_back()
    assert scene.dock.said() == [("exploring", "L", [], "multiple_selection")]


def test_the_layer_of_a_panel_above_filtering_leads_without_what_is_selected_on_the_map(scene):
    """Review of 20/12/2026: the first widget of a panel above FILTERING handed over what happened to be selected in
    its layer as a choice. The band said nothing chosen, and Filter filtered by it."""
    layer, follower = scene.layers["L"], scene.follower
    layer.selectionChanged = _Signal()
    layer.selected = [3, 4]  # selected on the map before, by the tools of QGIS
    scene.dock.held = [42]  # linked to the map, EXPLORING selects what it held of the layer as it takes it
    follower.leads("module_m1", "L")
    assert follower._timer.isActive()
    follower._timer.stop()
    follower._follow()
    assert scene.dock.said() == ["disconnect", ("active", "L"), "connect", ("layer", "L")]
    assert follower._given == "" and not layer.selectionChanged.heard, "nothing handed over, nothing to take back"
    assert layer.selected == [3, 4], "the selection of the map is left as it is"
    # The panel holds a criterion (it opens above FILTERING with a choice made before): what is chosen is handed over
    scene.dock.current_layer = scene.layers["away"]
    scene.criteria["module_m1"] = ["cafe"]
    follower.leads("module_m1", "L")
    follower._timer.stop()
    follower._follow()
    assert scene.dock.said() == [("layer", "L"), ("exploring", "L", [3, 4], "multiple_selection")]
    assert follower._given == "L"


def test_a_choice_says_more_than_the_layer_of_the_panel(scene):
    """A choice on its way is not replaced by the layer a panel asks for, and one made after it is a choice."""
    follower = scene.follower
    follower.chosen("module_m1", "L")
    follower.leads("module_m2", "V")
    assert follower._asked == ("module_m1", "L") and not follower._bare
    follower._timer.stop()
    follower.leads("module_m2", "V")
    assert follower._asked == ("module_m2", "V") and follower._bare
    follower.leads("module_m1", "L")  # the layer of another panel asked for meanwhile: the last one leads
    assert follower._asked == ("module_m1", "L") and follower._bare
    scene.layers["L"].selected = [3]
    follower.chosen("module_m1", "L")
    assert not follower._bare
    follower._timer.stop()
    follower._follow()
    assert scene.dock.said()[-1] == ("exploring", "L", [3], "single_selection")


def test_the_choice_handed_over_is_judged_by_the_panel_it_was_made_in(scene):
    """Review of 20/12/2026: the panel of the last asking judged what another one had chosen. A panel above FILTERING
    that asked for the same layer, without a criterion, had the choice of the first taken back once Filter spent the
    selection: the next Filter filtered by nothing."""
    layer, follower = scene.layers["L"], scene.follower
    layer.selectionChanged = _Signal()
    scene.criteria["module_m1"] = ["cafe"]
    scene.choose("L", 3)
    follower.leads("module_m2", "L")  # another panel reads the same layer, and chose nothing
    follower._timer.stop()
    follower._follow()
    assert scene.dock.said() == [] and (follower._given, follower._given_host) == ("L", "module_m1")
    layer.selected = []  # spent by Filter
    follower._take_back()
    assert scene.dock.said() == [], "still chosen in the panel it was made in"
    scene.criteria.clear()
    scene.criteria["module_m2"] = ["museum"]  # taken back in the first, something chosen in the second
    follower._take_back()
    assert scene.dock.said() == [("exploring", "L", [], "multiple_selection")]
    assert (follower._given, follower._given_host) == ("", "")


def test_a_choice_that_waits_for_exploring_is_not_replaced_by_the_layer_of_a_panel(scene):
    """Review of 20/12/2026: owed while neither EXPLORING nor FILTERING shows, a choice was lost to the layer a panel
    asked for; one the user left for another layer is no choice any more."""
    follower = scene.follower
    scene.shown.clear()
    scene.choose("L", 3)
    follower.leads("module_m2", "V")
    assert not follower._timer.isActive() and follower._owed == "L"
    scene.shown.add("exploring")
    follower.look()
    assert scene.dock.said() == [("layer", "L"), ("exploring", "L", [3], "single_selection")]
    scene.shown.clear()
    scene.choose("L", 3, 4)
    scene.dock.active = scene.layers["away"]  # the user went to another layer in QGIS
    follower.leads("module_m2", "V")
    assert follower._timer.isActive() and follower._asked == ("module_m2", "V")
    follower._timer.stop()


def test_a_layer_asked_for_that_leads_nowhere_leaves_nothing_behind(scene):
    """A table linked to no layer of the map: what is chosen next is a choice, not the layer of a panel."""
    follower = scene.follower
    follower.leads("module_m1", "T")
    follower._timer.stop()
    follower._follow()
    assert scene.dock.said() == [] and not follower._bare and not follower._owed_bare
    assert scene.choose("L", 3)[-1] == ("exploring", "L", [3], "single_selection")
