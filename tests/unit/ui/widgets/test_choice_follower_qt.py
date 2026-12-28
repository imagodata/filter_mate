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
                          chosen=chosen, criteria=criteria, waits=follower.Waits)
    made.forget()
    _APP.processEvents()


def test_the_layer_of_a_choice_becomes_the_active_one_and_exploring_holds_what_is_selected(scene):
    """The dock linked to the legend does not hear it twice."""
    assert scene.choose("L", 3) == ["disconnect", ("active", "L"), "connect", ("layer", "L"),
                                    ("exploring", "L", [3], "single_selection")]
    assert scene.choose("L", 3, 4, 5) == [("exploring", "L", [3, 4, 5], "multiple_selection")]
    assert scene.dock._fm_native.sync.call_count == 2


def test_filter_clicked_right_after_a_choice_starts_from_it(scene):
    """2026-12-28: not a moment later, when the choice was handed over: Filter had started from the one before."""
    scene.dock.current_layer = scene.dock.active = scene.layers["L"]
    assert scene.follower.follow_now() and scene.dock.said() == [], "nothing is on its way"
    scene.layers["L"].selected = [3]
    scene.follower.chosen("module_m1", "L")
    assert scene.follower.follow_now()
    assert scene.dock.said() == [("exploring", "L", [3], "single_selection")] and not scene.follower._timer.isActive()


def test_filter_does_not_start_from_a_layer_filtering_did_not_show(scene):
    """FILTERING takes the layer of the choice, with its own layers to filter: the user sees them first."""
    scene.layers["L"].selected = [3]
    scene.follower.chosen("module_m1", "L")
    assert not scene.follower.follow_now() and scene.dock.current_layer is scene.layers["L"]
    assert scene.follower.follow_now(), "shown now: the next click filters"


def test_filter_does_not_start_from_the_choice_of_before_while_the_last_one_waits(scene):
    scene.dock.current_layer = scene.dock.active = scene.layers["L"]
    scene.panels._auto = {"m9": None}  # a panel that filters by itself is about to
    scene.layers["L"].selected = [3]
    scene.follower.chosen("module_m1", "L")
    assert not scene.follower.follow_now() and not scene.follower.follow_now() and scene.dock.said() == []
    scene.panels._auto = {}
    assert scene.follower.follow_now() and scene.dock.said() == [("exploring", "L", [3], "single_selection")]
    # The layer a panel only asked for is no choice: Filter does not wait for it
    scene.panels._auto = {"m9": None}
    scene.follower._stands_above = lambda host: True
    scene.follower.leads("module_m1", "V")
    scene.follower._timer.stop()
    scene.follower._follow()
    assert scene.follower._again.isActive() and scene.follower.follow_now()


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
    scene.panels._driver = SimpleNamespace(
        facets=SimpleNamespace(known=lambda host_id: reading if host_id == "module_m1" else None),
        owes=lambda _host_id: False, _left_by=lambda _host_id: None)
    assert scene.choose("T") == []  # nothing selected there
    scene.layers["L"].selected = [1, 2]
    assert scene.choose("T")[-1] == ("exploring", "L", [1, 2], "multiple_selection")
    assert scene.choose("T", host="module_m2") == []


@pytest.fixture
def long_table(scene):
    """A table a task reads: ``owed``, the panels whose choice waits for it; ``known``, how a panel was last read;
    ``at_once``, the panels read on the thread of the interface."""
    state = SimpleNamespace(owed=set(), known={}, at_once=[], waits=False, loading=True,
                            reading=SimpleNamespace(told=("T", "L"), layers=("T", "L"), covers=lambda key: key == "T"))

    def in_a_task(_host_id):
        if state.waits:
            raise scene.waits
        return state.reading
    scene.panels._driver = SimpleNamespace(
        facets=SimpleNamespace(known=state.known.get, of=lambda host_id: state.at_once.append(host_id) or state.reading),
        owes=state.owed.__contains__, loads=lambda _host_id: state.loading, _left_by=in_a_task)
    return state


def run(follower):
    """The timer of a choice on its way ran out."""
    assert follower._timer.isActive()
    follower._timer.stop()
    follower._follow()


def test_the_map_follows_a_table_without_reading_it(scene, long_table):
    """2026-12-28: the panel was read again on the thread of the interface, to know which layers it reads."""
    long_table.known["module_m1"] = long_table.reading
    scene.layers["L"].selected = [1, 2]
    assert scene.choose("T")[-1] == ("exploring", "L", [1, 2], "multiple_selection")
    assert long_table.at_once == []


@pytest.mark.parametrize("now", (False, True))
def test_a_table_put_in_the_panel_since_it_was_last_read_leads_to_the_map(scene, long_table, now):
    """What was known of the panel is of before the widget the choice is made in."""
    long_table.known["module_m1"] = SimpleNamespace(told=("P",), layers=("P",), covers=lambda key: key == "P")
    scene.layers["L"].selected = [1, 2]
    if now:
        scene.follower.chosen("module_m1", "T")
        scene.follower.follow_now()
    said = scene.dock.said() if now else scene.choose("T")
    assert said[-1:] == [("exploring", "L", [1, 2], "multiple_selection")]
    assert long_table.at_once == ["module_m1"] * now


def test_a_choice_made_while_its_table_is_read_leads_to_the_map_once_it_is(scene, long_table):
    long_table.known["module_m1"], follower = long_table.reading, scene.follower
    long_table.owed.add("module_m1")
    scene.layers["L"].selected = [9]  # of the choice of before
    assert scene.choose("T") == [] and follower._choice_waits()
    for _look in range(200):
        run(follower)
    assert scene.dock.said() == [] and follower._choice_waits(), "still on its way, as long as it is read"
    long_table.owed.clear()
    scene.layers["L"].selected = [1, 2]
    run(follower)
    assert scene.dock.said()[-1] == ("exploring", "L", [1, 2], "multiple_selection")
    assert long_table.at_once == [] and not follower._timer.isActive()


def test_filter_clicked_meanwhile_reads_the_table_at_once(scene, long_table):
    """Filter filters by what is chosen now (``WidgetsDriver.select_now``)."""
    long_table.waits = True
    scene.follower.chosen("module_m1", "T")
    scene.layers["L"].selected = [1, 2]
    assert scene.follower.follow_now() is False, "FILTERING took another layer: the user has not seen its own"
    assert scene.dock.said()[-1] == ("exploring", "L", [1, 2], "multiple_selection")
    assert long_table.at_once == ["module_m1"]


def test_the_table_of_a_panel_nobody_sees_is_not_waited_for_for_ever(scene, long_table):
    """What is read for it is let go as the panels in view are refreshed: it would be read again without an end."""
    long_table.waits, long_table.loading, follower = True, False, scene.follower
    follower.leads("module_m1", "T")
    looks = 0
    while follower._timer.isActive():
        assert follower._bare
        run(follower)
        looks += 1
    assert 1 < looks <= 50 and scene.dock.said() == [] and not follower._bare
    long_table.waits = False
    scene.layers["L"].selected = [1, 2]
    assert scene.choose("T")[-1] == ("exploring", "L", [1, 2], "multiple_selection")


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


def test_a_selection_is_told_without_its_features(scene):
    """2026-12-28: Python made two sets of the 75 000 features of a click in a chart for each slot told of it, 0.03 s."""
    class Told(QtCore.QObject):
        selectionChanged = QtCore.pyqtSignal(list, list, bool)
    layer, looked = Told(), []
    layer.selectedFeatureCount = lambda: looked.append(1) or 2
    scene.follower._watch(layer)
    assert scene.follower.metaObject().indexOfSlot("_selection_changed()") >= 0
    layer.selectionChanged.emit([1], [2], True)
    assert looked == [1]
    scene.follower._watch(None)
    layer.selectionChanged.emit([1], [2], True)
    assert looked == [1]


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


SET = dict(has_layers_to_filter=True, layers_to_filter=["V", "L", "gone"], has_geometric_predicates=True,
           geometric_predicates=["Intersect"], has_buffer_value=True, buffer_value=150.0)


@pytest.fixture
def swapped(scene, monkeypatch):
    """Panels put one after the other above FILTERING: what is asked of the options of the layers, and when."""
    options = importlib.import_module(PKG + ".adapters.public_api.panel_options")
    dock, follower = scene.dock, scene.follower
    asked, refused, above = [], set(), ["module_m1"]

    def write(dock, layers, project=None):
        for item in layers:
            if refused & set(item["filtering"]):
                raise ValueError("refused")
        asked.append((layers, dock.current_layer.id()))  # with the layer the dock shows when it is written
        for item in layers:
            stored = dock.PROJECT_LAYERS.setdefault(item["layer"], {}).setdefault("filtering", {})
            for key, value in item["filtering"].items():
                if key.startswith("has_"):
                    stored[key] = value
                else:
                    stored[key], stored["has_" + key] = value, True
    monkeypatch.setattr(options, "set_layer_options", write)
    dock.PROJECT_LAYERS = {"L": dict(filtering=dict(SET, layers_to_filter=list(SET["layers_to_filter"]))),
                           "V": dict(filtering=dict(has_buffer_value=True, buffer_value=50.0)), "away": {}, "C": {}}
    scene.panels._view.explorer = lambda: above[0]

    def lead(host, layer_id, shows=True):
        above[0] = host if shows else above[0]
        del asked[:]
        follower.leads(host, layer_id)
        follower._timer.stop()
        follower._follow()
        return list(asked)
    return SimpleNamespace(lead=lead, dock=dock, follower=follower, refused=refused, above=above, scene=scene,
                           options=lambda layer_id: dock.PROJECT_LAYERS[layer_id]["filtering"])


def test_filtering_keeps_what_it_was_set_to_under_another_panel_above_it(swapped):
    """Decided on 20/12/2026 (« Tout garder »): the panel above is replaced by another one, on another layer, and
    FILTERING below keeps its layers to filter, its relation and its distance. Each layer kept its own: they were to
    be ticked again at each change of the panel above."""
    lead, dock = swapped.lead, swapped.dock
    assert lead("module_m1", "L") == [], "the first panel shown above FILTERING: no panel was replaced"
    # Before the dock reads the options of the layer: its own distance stays, the rest follows, but itself and a
    # layer the project no longer has
    assert lead("module_m2", "V") == [
        ([dict(layer="V", filtering=dict(layers_to_filter=["L"], geometric_predicates=["Intersect"]))], "L")]
    assert dock.current_layer.id() == "V" and swapped.options("V")["buffer_value"] == 50.0
    assert lead("module_m2", "V") == [], "the same layer again: nothing to keep"
    assert lead("module_m1", "L") == [], "back: what the layer has is its own"
    assert lead("module_m1", "V") == [], "the same panel, on another of its layers: each layer keeps its own"


def test_what_a_layer_took_follows_filtering_again_and_what_is_set_for_it_stays(swapped):
    """Review of 20/12/2026: the options taken were the layer's own from then on, and it showed an old copy of
    FILTERING each time its panel came back."""
    lead = swapped.lead
    lead("module_m1", "L")
    lead("module_m2", "V")
    lead("module_m1", "L")
    swapped.options("L").update(geometric_predicates=["Within"], buffer_value=300.0)  # set otherwise under the first
    assert lead("module_m2", "V") == [([dict(layer="V", filtering=dict(geometric_predicates=["Within"]))], "L")]
    lead("module_m1", "L")
    swapped.options("V")["geometric_predicates"] = ["Touch"]  # set for that layer since: its own
    swapped.options("L")["geometric_predicates"] = ["Overlaps"]
    assert lead("module_m2", "V") == []
    swapped.follower.forget()  # another project
    lead("module_m1", "L")
    assert swapped.follower._carried == {} and swapped.follower._above == ("module_m1", "L")


def test_the_layers_ticked_now_are_those_filtering_keeps_and_the_layer_left_keeps_them(swapped):
    """Review of 20/12/2026: a tick in the list is written to the options of the layer when Filter runs. Read from
    them, FILTERING gave the list of the last Filter, or none; and the ticks of the layer left were lost."""
    lead, dock = swapped.lead, swapped.dock
    role = QtCore.Qt.ItemDataRole.UserRole
    ticks = {"V": True, "away": True, "L": False}
    items = [SimpleNamespace(checkState=lambda name=name: QtCore.Qt.CheckState.Checked if ticks[name]
                             else QtCore.Qt.CheckState.Unchecked,
                             data=lambda asked, name=name: dict(layer_id=name) if asked == role else None)
             for name in ticks]
    dock.checkableComboBoxLayer_filtering_layers_to_filter = SimpleNamespace(model=lambda: SimpleNamespace(
        rowCount=lambda: len(items), item=lambda row: items[row]))
    key, saved = [True], []
    dock.pushButton_checkable_filtering_layers_to_filter = SimpleNamespace(isChecked=lambda: key[0])
    dock.settingLayerVariable = SimpleNamespace(emit=lambda layer, keys: saved.append((layer.id(), keys)))
    swapped.options("L")["layers_to_filter"] = ["gone", "raster"]  # of the last Filter; « raster » is not listed now
    lead("module_m1", "L")
    assert lead("module_m2", "V") == [
        ([dict(layer="V", filtering=dict(layers_to_filter=["away"], geometric_predicates=["Intersect"]))], "L")]
    assert swapped.options("L")["layers_to_filter"] == ["V", "away", "gone", "raster"]
    # Saved with the project, as the list the other layer took is (third review of 20/12/2026)
    assert saved == [("L", [("filtering", "layers_to_filter")])]
    # Its key off: the list is not used, and what is saved for the layer left stays as it is
    lead("module_m1", "L")
    swapped.options("L")["layers_to_filter"] = ["V"]
    key[0], ticks["L"] = False, True
    swapped.follower._carried.clear()
    swapped.options("V").pop("layers_to_filter")
    assert lead("module_m2", "V") == [] and swapped.options("L")["layers_to_filter"] == ["V"]
    # (the list of this bench is one for every layer: what it says of « V », left meanwhile, is not looked at)
    assert [name for name, _keys in saved if name == "L"] == ["L"], "nothing ticked that the layer has not already"


def test_nothing_is_kept_when_no_panel_above_filtering_is_replaced(swapped):
    """Review of 20/12/2026: any change of layer led by the panel above FILTERING copied the options of the layer
    left, whatever it was: the layer the dock showed when the project opened, the other layer of the same panel."""
    lead, dock, scene = swapped.lead, swapped.dock, swapped.scene
    lead("module_m1", "L")
    assert lead("module_m9", "V", shows=False) == [], "a panel that does not stand above FILTERING"
    dock.current_layer = scene.layers["away"]
    assert lead("module_m2", "V") == [], "FILTERING is on another layer than the one the panel of before gave it"
    lead("module_m1", "L")
    swapped.above[0] = None  # EXPLORING itself above FILTERING
    assert lead("module_m2", "V", shows=False) == []
    lead("module_m1", "L")
    dock._fm_layout_editor = SimpleNamespace(is_editing=lambda section: section == "filtering")
    assert lead("module_m2", "V") == [], "the rows of FILTERING are being rearranged"


def test_an_option_the_layer_cannot_take_leaves_it_the_others(swapped):
    """Review of 20/12/2026: all or none, one layer to filter refused left the layer without the relation and the
    distance either."""
    lead = swapped.lead
    swapped.options("V").clear()
    lead("module_m1", "L")
    swapped.refused.add("layers_to_filter")
    assert lead("module_m2", "V") == [([dict(layer="V", filtering=dict(geometric_predicates=["Intersect"]))], "L"),
                                      ([dict(layer="V", filtering=dict(buffer_value=150.0))], "L")]
    assert swapped.follower._carried["V"] == dict(geometric_predicates=["Intersect"], buffer_value=150.0)
    assert swapped.dock.current_layer.id() == "V"
    # None of them: the layer is shown all the same
    lead("module_m1", "L")
    swapped.options("V").clear()
    swapped.follower._carried.clear()
    swapped.refused.update(("geometric_predicates", "buffer_value"))
    assert lead("module_m2", "V") == [] and swapped.dock.current_layer.id() == "V"


def test_a_layer_the_dock_does_not_take_gets_its_options_back(swapped, monkeypatch):
    """Review of 20/12/2026: written before the dock reads the layer, the options stayed on a layer it refused."""
    lead, dock = swapped.lead, swapped.dock
    lead("module_m1", "L")
    saved = []
    dock.settingLayerVariable = SimpleNamespace(emit=lambda layer, keys: saved.append((layer.id(), sorted(keys))))
    monkeypatch.setattr(dock, "current_layer_changed", lambda layer, manual_change=False: None)
    assert len(lead("module_m2", "V")) == 1
    assert swapped.options("V") == dict(has_buffer_value=True, buffer_value=50.0)
    assert saved == [("V", [("filtering", "geometric_predicates"), ("filtering", "has_geometric_predicates"),
                            ("filtering", "has_layers_to_filter"), ("filtering", "layers_to_filter")])]
    assert "V" not in swapped.follower._carried and dock.current_layer.id() == "L"
    assert swapped.follower._above == ("module_m1", "L")


def test_a_layer_that_is_no_vector_layer_takes_nothing(swapped):
    lead = swapped.lead
    lead("module_m1", "L")
    assert lead("module_m2", "C") == []


def test_an_option_turned_off_follows_filtering_too_and_one_turned_off_for_the_layer_stays_off(swapped):
    """Third review of 20/12/2026: the relation turned off under the first panel stayed on for the layer that had
    taken it; and turned off for that layer, it was ticked again at each change of the panel above."""
    lead, options = swapped.lead, swapped.options
    lead("module_m1", "L")
    lead("module_m2", "V")
    assert options("V")["geometric_predicates"] == ["Intersect"]
    lead("module_m1", "L")
    options("L")["has_geometric_predicates"] = False  # turned off under the first panel
    assert lead("module_m2", "V") == [([dict(layer="V", filtering=dict(has_geometric_predicates=False))], "L")]
    assert options("V")["has_geometric_predicates"] is False
    assert "geometric_predicates" not in swapped.follower._carried["V"], "given back: taken again when one is set"
    lead("module_m1", "L")
    options("L").update(has_geometric_predicates=True, geometric_predicates=["Within"])
    assert lead("module_m2", "V") == [([dict(layer="V", filtering=dict(geometric_predicates=["Within"]))], "L")]
    # Turned off for that layer, by the user under its panel: its own
    options("V")["has_geometric_predicates"] = False
    lead("module_m1", "L")
    assert lead("module_m2", "V") == []
    options("L")["geometric_predicates"] = ["Touch"]
    lead("module_m1", "L")
    assert lead("module_m2", "V") == [] and options("V")["has_geometric_predicates"] is False


def test_a_layer_the_dock_refuses_still_follows_what_it_took_before(swapped, monkeypatch):
    """Third review of 20/12/2026: its options put back, all it had taken the times before was forgotten too, and
    held as its own from then on."""
    lead, dock, follower = swapped.lead, swapped.dock, swapped.follower
    lead("module_m1", "L")
    lead("module_m2", "V")
    took = dict(follower._carried["V"])
    assert took == dict(layers_to_filter=["L"], geometric_predicates=["Intersect"])
    lead("module_m1", "L")
    swapped.options("L")["geometric_predicates"] = ["Within"]
    dock.settingLayerVariable = SimpleNamespace(emit=lambda layer, keys: None)
    shows = dock.current_layer_changed
    monkeypatch.setattr(dock, "current_layer_changed", lambda layer, manual_change=False: None)
    assert len(lead("module_m2", "V")) == 1
    assert follower._carried["V"] == took and swapped.options("V")["geometric_predicates"] == ["Intersect"]
    monkeypatch.setattr(dock, "current_layer_changed", shows)
    assert lead("module_m2", "V") == [([dict(layer="V", filtering=dict(geometric_predicates=["Within"]))], "L")]
    # A dock that fails while it reads the layer: put back too, and the failure is not hidden

    def fails(layer, manual_change=False):
        raise ValueError("no such layer")
    lead("module_m1", "L")
    swapped.options("L")["geometric_predicates"] = ["Touch"]
    monkeypatch.setattr(dock, "current_layer_changed", fails)
    with pytest.raises(ValueError):
        lead("module_m2", "V")
    assert swapped.options("V")["geometric_predicates"] == ["Within"]


def test_the_panel_above_is_the_one_that_stood_there_when_the_layer_was_asked(swapped, monkeypatch):
    """Third review of 20/12/2026: the dock reads a layer with the events running. Another tab clicked meanwhile,
    the panel that gave FILTERING its layer was not noted, and the next one took nothing."""
    lead, dock = swapped.lead, swapped.dock
    lead("module_m1", "L")
    shows = dock.current_layer_changed

    def slow(layer, manual_change=False):
        swapped.above[0] = "module_m3"  # clicked while the layer loads
        shows(layer, manual_change=manual_change)
    monkeypatch.setattr(dock, "current_layer_changed", slow)
    assert len(lead("module_m2", "V")) == 1 and swapped.follower._above == ("module_m2", "V")
    monkeypatch.setattr(dock, "current_layer_changed", shows)
    assert lead("module_m3", "away") == [([dict(layer="away", filtering=dict(
        layers_to_filter=["L"], geometric_predicates=["Intersect"], buffer_value=50.0))], "V")]


def test_the_panel_put_above_filtering_while_a_choice_is_on_its_way_leads_its_layer_after_it(swapped):
    """Third review of 20/12/2026: a choice says more than the layer of a panel, and is not replaced; the tab of
    another panel clicked just after it was forgotten, and FILTERING stayed on the layer of the panel of before."""
    dock, follower = swapped.dock, swapped.follower
    swapped.lead("module_m1", "L")
    follower.chosen("module_m1", "L")
    swapped.above[0] = "module_m2"
    follower.leads("module_m2", "V")  # the tab of another panel, clicked before the choice is followed
    assert follower._asked == ("module_m1", "L") and follower._lead_later == ("module_m2", "V")
    follower._timer.stop()
    follower._follow()
    assert follower._lead_later is None and follower._asked == ("module_m2", "V") and follower._timer.isActive()
    follower._timer.stop()
    follower._follow()
    assert dock.current_layer.id() == "V"
    # The panel no longer stands above FILTERING once the choice is followed: its layer is not led
    follower.chosen("module_m2", "V")
    follower.leads("module_m1", "L")
    swapped.above[0] = "module_m3"
    follower._timer.stop()
    follower._follow()
    assert follower._lead_later is None and not follower._timer.isActive() and dock.current_layer.id() == "V"
    follower.chosen("module_m2", "V")
    follower.leads("module_m1", "L")
    follower.forget()
    assert follower._lead_later is None


def test_what_something_else_sets_for_a_layer_is_its_own(swapped):
    """Third review of 20/12/2026: an offer of « + » says its relation and its distance. The same as those the layer
    had taken before, they were replaced by those of FILTERING at the next change of the panel above."""
    lead, follower = swapped.lead, swapped.follower
    lead("module_m1", "L")
    lead("module_m2", "V")
    follower.set_otherwise("V", ["geometric_predicates", "buffer_value"])  # « + » wrote Intersect again
    follower.set_otherwise("away", None)  # a layer that took nothing
    lead("module_m1", "L")
    swapped.options("L").update(geometric_predicates=["Within"], layers_to_filter=["V", "away"])
    assert lead("module_m2", "V") == [([dict(layer="V", filtering=dict(layers_to_filter=["away"]))], "L")]
    follower.set_otherwise("V")
    assert follower._carried["V"] == {}


def test_a_lead_held_back_is_not_asked_over_what_the_user_chose_since(scene):
    """Fourth review of 20/12/2026: the user gone to another layer before the choice was handed over, the lead it
    held back stayed, and was asked much later, after a choice made in another panel."""
    follower, dock = scene.follower, scene.dock
    scene.panels._view.explorer = lambda: "module_m2"
    scene.layers["L"].selected = [3]
    follower.chosen("module_m1", "L")
    follower.leads("module_m2", "V")
    assert follower._lead_later == ("module_m2", "V")
    scene.shown.clear()  # neither EXPLORING nor FILTERING in view: the choice waits
    follower._timer.stop()
    follower._follow()
    assert follower._lead_later == ("module_m2", "V"), "behind the choice that waits"
    dock.active = scene.layers["away"]  # the user went to another layer meanwhile
    scene.shown.add("exploring")
    follower.look()
    assert follower._lead_later is None and not follower._timer.isActive()
    # A lead waits for the choices made before it only
    follower.chosen("module_m1", "L")
    follower.leads("module_m2", "V")
    follower.chosen("module_m5", "L")
    assert follower._lead_later is None
    follower._timer.stop()
    follower._follow()
    assert dock.current_layer.id() == "L" and not follower._timer.isActive()


def test_a_lead_held_back_by_a_choice_that_leads_nowhere_is_asked(scene):
    """Fourth review of 20/12/2026: behind a table linked to no layer of the map, the lead was never asked, and
    FILTERING stayed on the layer of the panel of before."""
    follower, dock = scene.follower, scene.dock
    scene.panels._view.explorer = lambda: "module_m2"
    follower.chosen("module_m1", "T")
    follower.leads("module_m2", "V")
    follower._timer.stop()
    follower._follow()
    assert follower._lead_later is None and follower._asked == ("module_m2", "V") and follower._timer.isActive()
    follower._timer.stop()
    follower._follow()
    assert dock.current_layer.id() == "V"


def test_a_lead_held_back_while_a_layer_is_handed_over_waits_for_the_choice_made_meanwhile(scene):
    """Fourth review of 20/12/2026: a choice then the tab of a panel, both while the dock took a layer: the lead of
    that panel was thrown away, a choice being on its way."""
    follower, dock = scene.follower, scene.dock
    above = ["module_m2"]
    scene.panels._view.explorer = lambda: above[0]
    scene.layers["L"].selected = [3]
    follower.chosen("module_m1", "L")
    follower.leads("module_m2", "V")
    shows = dock.current_layer_changed

    def busy(layer, manual_change=False):
        shows(layer, manual_change=manual_change)
        follower.chosen("module_m1", "L")  # the events of the dock run: another choice, then another tab
        above[0] = "module_m3"
        follower.leads("module_m3", "away")
    dock.current_layer_changed = busy
    follower._timer.stop()
    follower._follow()
    dock.current_layer_changed = shows
    assert follower._lead_later == ("module_m3", "away") and follower._asked == ("module_m1", "L")
    follower._timer.stop()
    follower._follow()
    assert follower._lead_later is None and follower._asked == ("module_m3", "away") and follower._timer.isActive()
    follower._timer.stop()
    follower._follow()
    assert dock.current_layer.id() == "away"


def test_the_layers_saved_in_another_order_are_not_saved_again(swapped):
    """Fourth review of 20/12/2026: the same layers to filter, written in another order (by the agent), were saved
    again at each change of the panel above: a project said modified for a click on a tab."""
    lead, dock = swapped.lead, swapped.dock
    role = QtCore.Qt.ItemDataRole.UserRole
    ticks = {"V": True, "away": True, "L": False}
    items = [SimpleNamespace(checkState=lambda name=name: QtCore.Qt.CheckState.Checked if ticks[name]
                             else QtCore.Qt.CheckState.Unchecked,
                             data=lambda asked, name=name: dict(layer_id=name) if asked == role else None)
             for name in ticks]
    dock.checkableComboBoxLayer_filtering_layers_to_filter = SimpleNamespace(model=lambda: SimpleNamespace(
        rowCount=lambda: len(items), item=lambda row: items[row]))
    dock.pushButton_checkable_filtering_layers_to_filter = SimpleNamespace(isChecked=lambda: True)
    saved = []
    dock.settingLayerVariable = SimpleNamespace(emit=lambda layer, keys: saved.append(layer.id()))
    swapped.options("L")["layers_to_filter"] = ["away", "V"]
    lead("module_m1", "L")
    lead("module_m2", "V")
    assert saved == [] and swapped.options("L")["layers_to_filter"] == ["away", "V"]
    ticks["away"] = False  # one unticked since: saved
    lead("module_m1", "L")
    lead("module_m2", "V")
    assert "L" in saved and swapped.options("L")["layers_to_filter"] == ["V"]


def test_the_panel_whose_choice_filter_filters_by_is_told(scene):
    """What Filter of FILTERING filters by under a panel was chosen in that panel: the panel then reads its layer
    without the filter it made, and keeps all its bars (decided on 20/12/2026). Not what was chosen by hand on the
    map since, nor once the panel chooses nothing."""
    follower, layers = scene.follower, scene.layers
    criteria = scene.panels._view.criteria.every()
    selected = {"L": ("module_m1", [3])}
    scene.panels._driver = SimpleNamespace(
        facets=None, _together=lambda host: [host],
        _selected_by=lambda layer, hosts: selected.get(layer.id(), ("", None))[0] in hosts
        and selected[layer.id()][1] == layer.selectedFeatureIds())
    assert follower.given_by(layers["L"]) == "", "nothing handed over"
    criteria["module_m1"] = ["Port"]
    scene.choose("L", 3)
    # A panel shown beside EXPLORING: the user may choose other features in its lists, and Filter filters by them
    assert follower.given_by(layers["L"]) == "", "the panel does not stand above FILTERING"
    scene.panels._view.explorer = lambda: "module_m1"
    assert follower.given_by(layers["L"]) == "module_m1"
    assert follower.given_by(layers["V"]) == "" and follower.given_by(None) == ""
    layers["L"].selected = [8]  # picked by hand on the map since
    assert follower.given_by(layers["L"]) == ""
    layers["L"].selected = []  # Filter spent the selection: EXPLORING holds what it was handed
    assert follower.given_by(layers["L"]) == "module_m1"
    # What EXPLORING is about to filter by is not what it was handed (review of 20/12/2026): an expression typed, a
    # feature unticked in its list. « Select » off, the selection of the map is still the one of the panel
    assert follower.given_by(layers["L"], "multiple_selection", follower._given_count) == "module_m1"
    assert follower.given_by(layers["L"], "custom_selection", None) == ""
    assert follower.given_by(layers["L"], "multiple_selection", follower._given_count + 1) == ""
    assert follower.given_by(layers["L"], "multiple_selection", 0) == "module_m1", "its list has not told yet"
    follower.chosen("module_m1", "L")  # another choice on its way: EXPLORING still holds the one of before
    assert follower.given_by(layers["L"]) == ""
    follower._timer.stop()
    assert follower.given_by(layers["L"]) == "module_m1"
    criteria.clear()  # « Clear », Undo: the panel chooses nothing
    assert follower.given_by(layers["L"]) == ""
