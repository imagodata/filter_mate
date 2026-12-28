# -*- coding: utf-8 -*-
"""« Undo » of the agent never stays stuck and loses nothing without saying it (audit of 2026-12-27: I3, I4, two minor
findings). In a real QGIS: ``tests/qgis_headless/check_agent_undo_never_stuck.py``; with the real local copies and
snapshots over stand-ins of QGIS: ``test_agent_undo_sources.py``.

``turn_checkpoint`` and ``turn_effects`` are the real ones, loaded by path under a private package with the pure domain;
QGIS, the snapshots and the local copies are stand-ins.
"""
import ast
import importlib
import importlib.util
import json
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_agent_undo_never_stuck_test"


class VectorLayer:
    """What the undo reads of a vector layer: its filter, its editing mode, whether its edits are saved."""

    def __init__(self, layer_id, subset="", name=""):
        self._id, self._name, self.subset = layer_id, name or layer_id, subset
        self.reads, self.area = "", ""  # its copy ("" on its service), its work area
        self.selected = []
        self.editing = self.modified = False
        self.refuses = False  # its source does not take a filter, whoever edits it

    def id(self):
        return self._id

    def name(self):
        return self._name

    def setName(self, name):
        self._name = name

    def isValid(self):
        return True

    def providerType(self):
        return "ogr"

    def isEditable(self):
        return self.editing

    def isModified(self):
        return self.modified

    def subsetString(self):
        return self.subset

    def selectedFeatureCount(self):
        return len(self.selected)

    def selectedFeatureIds(self):
        return list(self.selected)

    def selectByIds(self, ids):
        self.selected = list(ids)


class Project:
    def __init__(self):
        self.layers = {}

    def add(self, *layers):
        self.layers.update((layer.id(), layer) for layer in layers)
        return layers[0]

    def mapLayers(self):
        return dict(self.layers)

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)

    def removeMapLayer(self, layer_id):
        del self.layers[layer_id]

    def relationManager(self):
        return types.SimpleNamespace(relations=lambda: {})

    def crs(self):
        return None

    def layerTreeRoot(self):
        return types.SimpleNamespace(findLayer=lambda layer_id: None)

    def layoutManager(self):
        return types.SimpleNamespace(layoutByName=lambda name: name, printLayouts=lambda: [])


def _module(monkeypatch, name, path=None, **attrs):
    module = types.ModuleType(f"{_PKG}{name}")
    module.__path__ = [str(path)] if path else []
    for key, value in attrs.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    return module


@pytest.fixture
def agent(monkeypatch):
    filter_state = importlib.import_module("filtermate_core.domain.filter_state")
    kinds = importlib.import_module("filtermate_core.domain.layer_kind").LayerKind
    project = Project()
    history = filter_state.CrossOperationHistory()
    service = types.SimpleNamespace(history=history, can_undo=history.can_undo)

    def snapshot(layer, kind):
        return filter_state.LayerSnapshot(layer.id(), kind.value, subset=layer.subset)

    def restore(pairs, use_before, project=project):
        """As ``CrossFilterService._restore``: a layer changed since is left; the ids of those it asked a filter of."""
        restored = []
        for before, after in pairs:
            wanted, expected = (before, after) if use_before else (after, before)
            layer = project.mapLayer(wanted.layer_id)
            if layer.subset == expected.subset != wanted.subset:
                restored.append(wanted.layer_id)
                if not layer.editing and not layer.refuses:
                    layer.subset = wanted.subset
        return restored
    service._restore = restore

    def what_it_reads(layer):
        return {"copy": layer.reads, "area": layer.area, "filter": layer.subset, "saved": 0}

    def how_it_stands(layer, wanted, left_as):
        """As the ones of ``stream_copy`` (their own tests: test_stream_copy_project_subset.py); a file named ``gone``."""
        if layer.reads == wanted["copy"]:
            return "there"
        if layer.reads != left_as["copy"] or layer.subset not in (left_as["filter"], wanted["filter"]):
            return "changed"
        return "gone" if wanted["copy"] == "gone" else "editing" if layer.editing else "ready"

    def read_again(layer, wanted, left_as):
        stands = how_it_stands(layer, wanted, left_as)
        if stands != "ready":
            return stands
        layer.reads, layer.area, layer.subset = wanted["copy"], wanted["area"], wanted["filter"]
        return "done"

    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtXml", types.SimpleNamespace(QDomDocument=object))
    monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication",
                        types.SimpleNamespace(translate=lambda context, text: text), raising=False)
    core = sys.modules["qgis.core"]
    monkeypatch.setattr(core, "QgsProject", types.SimpleNamespace(instance=lambda: project), raising=False)
    monkeypatch.setattr(core, "QgsVectorLayer", VectorLayer, raising=False)
    _module(monkeypatch, "")
    _module(monkeypatch, ".core", _ROOT / "core")
    for name in (".adapters", ".adapters.agent", ".adapters.public_api", ".adapters.qgis",
                 ".adapters.qgis.coverage_layers"):
        _module(monkeypatch, name)
    _module(monkeypatch, ".adapters.public_api.operations", _api_service=lambda: service, busy_reason=lambda: "",
            layer_kind=lambda layer: kinds.VECTOR, resolve_layer=project.mapLayer)
    _module(monkeypatch, ".adapters.public_api.project_control", crs_definition=lambda crs: "EPSG:4326",
            map_has_layer=lambda: True)
    _module(monkeypatch, ".adapters.public_api.panel_options", running_dock=lambda: None)
    _module(monkeypatch, ".adapters.public_api.fields_joins", join_specs=lambda layer: [])
    _module(monkeypatch, ".adapters.agent.plugin_settings", take_applied=lambda: {}, current_values=lambda paths: {})
    told = []
    _module(monkeypatch, ".adapters.public_api.stream_copy", tell_changed=told.append)
    tools = _module(monkeypatch, ".adapters.public_api.map_coherence", ADDED=set())
    copies = _module(monkeypatch, ".adapters.qgis.stream_copy", what_it_reads=what_it_reads, how_it_stands=how_it_stands,
                     read_again=read_again, reads_another=lambda first, second: first["copy"] != second["copy"])
    _module(monkeypatch, ".adapters.qgis.coverage_layers.snapshots", take_snapshot=snapshot)
    loaded = {}
    for name in ("turn_effects", "turn_checkpoint"):
        spec = importlib.util.spec_from_file_location(f"{_PKG}.adapters.agent.{name}",
                                                      _ROOT / "adapters" / "agent" / f"{name}.py")
        module = loaded[name] = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, module)
        spec.loader.exec_module(module)
    effects = loaded["turn_effects"]
    monkeypatch.setattr(effects, "_place", lambda found, layer_id: ((), 0))
    monkeypatch.setattr(effects, "_definition", lambda layer: "<qlr/>")
    # The layers undone and brought back are the same objects: what a definition holds is the bench's to check
    gone = {}
    monkeypatch.setattr(project, "removeMapLayer", lambda layer_id: gone.update({layer_id: project.layers.pop(layer_id)}))
    monkeypatch.setattr(effects, "_bring_back", lambda found, layer_id, definition, place: bool(
        layer_id in project.layers or (layer_id in gone and project.add(gone.pop(layer_id)))))
    turns = loaded["turn_checkpoint"]
    return types.SimpleNamespace(project=project, effects=effects, turns=turns, point=turns.TurnCheckpoint(),
                                 history=history, key=turns.HISTORY_KEY, tools=tools, told=told, copies=copies)


def why(left):
    """Why each of ``left`` stayed, by the id of its layer (``core/agent/undo_report.py``)."""
    return {name.of or str(name): name.why for name in left}


def run(agent, *calls):
    """A turn as the engine runs it: ``(tool, arguments, what it does)`` each."""
    for tool, arguments, change in calls:
        call = types.SimpleNamespace(name=tool, arguments=arguments)
        agent.point.begin(call)
        change()
        agent.point.end_call(call, types.SimpleNamespace(is_error=False, content=""))
    return list(agent.point.commit())


def filtering(layer, subset):
    return "apply_filter", {"layer": layer.id()}, lambda: setattr(layer, "subset", subset)


def copying(layer, path="a.gpkg", subset="", area="", action="copy"):
    def change():
        layer.reads, layer.subset, layer.area = path, subset, area or layer.area
    return "local_copy", {"layer": layer.id(), "action": action}, change


def adding(agent, *layers, noted=()):
    def change():
        agent.project.add(*layers)
        agent.tools.ADDED.update(layer.id() for layer in (noted or layers))
    return "add_layer", {}, change


# --- the local copy of a service (I3) -----------------------------------------------------------------------------------

ZONE = "intersects_bbox($geometry, geom_from_wkt('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))'))"


@pytest.mark.parametrize("before, on_copy", [(ZONE, ""), (f'("num" < 3) AND {ZONE}', '"num" < 3'), ("", "")])
def test_the_undo_of_a_local_copy_reads_the_service_again_and_frees_the_turns_before(agent, before, on_copy):
    """The filter of the service was put on the copy, which refused it: each click left the turn where it was. Without a
    zone nothing moved but the source: the turn was not recorded, its Undo undid the one before."""
    first, layer = VectorLayer("communes"), VectorLayer("parcels", before)
    agent.project.add(first, layer)
    run(agent, filtering(first, "x > 1"))
    assert run(agent, copying(layer, subset=on_copy)) == ["parcels"]
    assert len(agent.history.undo_stack(agent.key)) == 2
    assert agent.point.undo() == (["parcels"], [])
    assert (layer.reads, layer.subset) == ("", before) and agent.told == ["parcels"]
    assert agent.point.undo() == (["communes"], [])
    assert first.subset == "" and not agent.point.can_undo()
    agent.point.redo()
    assert agent.point.redo() == (["parcels"], [])
    assert (layer.reads, layer.subset, first.subset) == ("a.gpkg", on_copy, "x > 1")


def test_a_copy_then_a_filter_of_it_go_back_in_one_step_or_one_by_one(agent):
    layer = agent.project.add(VectorLayer("parcels", ZONE))
    run(agent, copying(layer, area="moved"), filtering(layer, '"num" < 3'))
    assert agent.point.undo() == (["parcels"], []) and (layer.reads, layer.subset, layer.area) == ("", ZONE, "")
    assert agent.point.redo() == (["parcels"], [])
    assert (layer.reads, layer.subset, layer.area) == ("a.gpkg", '"num" < 3', "moved")
    assert agent.point.undo_to_step(1) == (["parcels"], []) and (layer.reads, layer.subset) == ("a.gpkg", "")
    assert agent.point.undo_to_step(0) == ([], [])  # that go-back is the last operation now, and it has no steps
    agent.point.undo()
    assert agent.point.undo_to_step(0) == (["parcels"], []) and (layer.reads, layer.subset) == ("", ZONE)
    assert agent.point.undo() == (["parcels"], []) and (layer.reads, layer.subset) == ("a.gpkg", '"num" < 3')


def test_going_back_before_a_copy_with_no_filter_moved_puts_the_source_back(agent):
    """« Undo back to here » and the history panel gave no layer to restore: nothing was done, not even said."""
    layer, other = VectorLayer("parcels"), VectorLayer("communes")
    agent.project.add(layer, other)
    run(agent, filtering(other, "x > 1"), copying(layer))
    assert agent.point.undo_to_step(1) == (["parcels"], [])
    assert layer.reads == "" and other.subset == "x > 1"


def test_what_a_copy_can_no_longer_give_back_is_named_once(agent):
    """The file of the copy is gone, or the user moved the layer since: it stays, and never takes the filter of a source it
    does not read (the service, given the filter of the copy, would be read whole)."""
    first, layer = VectorLayer("communes"), VectorLayer("parcels", "")
    agent.project.add(first, layer)
    layer.reads = "gone"
    run(agent, filtering(first, "x > 1"))
    run(agent, copying(layer, path="", subset=ZONE, action="back"))
    done, left = agent.point.undo()
    assert (done, left, why(left)) == ([], ["parcels"], {"parcels": "gone"}) and (layer.reads, layer.subset) == ("", ZONE)
    assert agent.point.undo() == (["communes"], [])


def test_a_protected_layer_keeps_its_copy_when_the_agent_undoes_its_turn(agent):
    layer = agent.project.add(VectorLayer("parcels", ZONE))
    run(agent, copying(layer))
    done, left = agent.point.undo(keep=frozenset({"parcels"}))
    assert (done, why(left)) == ([], {"parcels": "protected"}) and layer.reads == "a.gpkg"


def test_a_copy_being_edited_holds_the_turn_and_says_so(agent):
    layer = agent.project.add(VectorLayer("parcels", ZONE))
    run(agent, copying(layer))
    layer.editing = True
    done, left = agent.point.undo()
    assert (done, why(left)) == ([], {"parcels": "editing"})
    assert agent.point.can_undo() and layer.reads == "a.gpkg"
    layer.editing = False
    assert agent.point.undo() == (["parcels"], []) and not agent.point.can_undo()


def test_the_history_panel_keeps_a_copy_among_what_it_goes_back_over():
    timeline = importlib.import_module("core.domain.history_timeline")
    assert "local_copy" in timeline.BACK_EFFECTS
    effect = ("local_copy", "parcels", "service", "copy", "parcels")
    assert timeline._as_done((effect,), True) == [("local_copy", "parcels", "copy", "service", "parcels")]


# --- a layer that refuses its filter -------------------------------------------------------------------------------------

def test_a_filter_refused_holds_the_turn_only_while_the_layer_is_edited(agent):
    first, second = VectorLayer("communes"), VectorLayer("roads")
    agent.project.add(first, second)
    run(agent, filtering(first, "x > 1"))
    run(agent, filtering(second, "y > 1"))
    second.editing = True
    assert why(agent.point.undo()[1]) == {"roads": "editing"}
    assert len(agent.history.undo_stack(agent.key)) == 2  # it can be tried again
    second.editing, second.refuses = False, True  # its database does not answer
    done, left = agent.point.undo()
    assert (done, why(left)) == ([], {"roads": "refused"})
    assert agent.point.undo() == (["communes"], []) and first.subset == ""
    second.refuses = False
    agent.point.redo()
    agent.point.redo()
    assert agent.point.undo() == (["roads"], []) and second.subset == ""  # Redo then Undo tries it again


# --- unsaved edits (I4) --------------------------------------------------------------------------------------------------

def test_a_layer_the_turn_added_stays_with_the_edits_the_user_did_not_save(agent):
    """Undo removed it, edits included, without a word; the tool remove_layers refuses to (2026-12-25)."""
    communes, mine, other = agent.project.add(VectorLayer("communes")), VectorLayer("mine"), VectorLayer("other")
    run(agent, adding(agent, mine, other), filtering(communes, "x > 1"))
    mine.editing = mine.modified = True
    done, left = agent.point.undo()
    assert (done, why(left)) == (["communes", "other"], {"mine": "unsaved"})
    assert agent.project.mapLayer("mine") is mine and "other" not in agent.project.layers and communes.subset == ""
    assert not agent.point.can_undo()
    assert agent.point.redo()[1] == []
    assert agent.project.mapLayer("mine") is mine and "other" in agent.project.layers
    mine.modified = False  # saved: an editing mode with nothing in it holds nothing
    assert agent.point.undo()[1] == [] and "mine" not in agent.project.layers


def test_a_go_back_leaves_that_layer_too(agent):
    communes, mine = agent.project.add(VectorLayer("communes")), VectorLayer("mine")
    run(agent, filtering(communes, "x > 1"), adding(agent, mine), filtering(communes, "x > 2"))
    mine.editing = mine.modified = True
    done, left = agent.point.undo_to_step(1)
    assert (done, why(left)) == (["communes"], {"mine": "unsaved"})
    assert communes.subset == "x > 1" and "mine" in agent.project.layers


def test_a_redo_that_removes_a_layer_leaves_the_edits_of_the_user(agent):
    """Undone, a layer the turn removed is back; the user edits it; applying the turn again removed it with them."""
    roads = agent.project.add(VectorLayer("roads"))
    run(agent, ("remove_layers", {"layers": ["roads"]}, lambda: agent.project.removeMapLayer("roads")))
    agent.point.undo()
    roads.editing = roads.modified = True
    assert why(agent.point.redo()[1]) == {"roads": "unsaved"} and agent.project.mapLayer("roads") is roads


def test_a_layer_kept_for_its_edits_is_left_whole(agent, monkeypatch):
    """2026-12-28: its selection, its visibility and its place in the tree were put back under the hands of its user."""
    mine, other = VectorLayer("mine"), agent.project.add(VectorLayer("other"))
    placed = []
    _module(monkeypatch, ".adapters.public_api.layer_tree", move_layer=lambda layer_id, group, at: placed.append(
        (layer_id, at)), ensure_group=lambda path: (types.SimpleNamespace(setItemVisibilityChecked=lambda on: None), False))
    checked = []
    node = types.SimpleNamespace(setItemVisibilityChecked=checked.append, name=lambda: "mine",
                                 itemVisibilityChecked=lambda: True)
    monkeypatch.setattr(agent.project, "layerTreeRoot", lambda: types.SimpleNamespace(
        findLayer=lambda layer_id: node, findLayers=lambda: [], children=lambda: []))
    monkeypatch.setattr(agent.effects, "_place", lambda found, layer_id: ((), {"mine": 7, "other": 3}[layer_id]))
    agent.project.add(mine)
    mine.editing = mine.modified = True
    mine.selected = [4]
    tree = json.dumps({"layers": [["mine", [], 0], ["other", [], 1]], "groups": []})
    effects = (("added", "mine", "<qlr/>", ((), 0), "mine"), ("selection", "mine", (), (1, 2)),
               ("visibility", "mine", False, True), ("tree", "", tree, "{}"), ("selection", "other", (9,), ()))
    done, left = agent.effects.apply_effects(effects, undo=True, stay=frozenset({"mine"}))
    assert why(left) == {"mine": "unsaved"} and agent.project.mapLayer("mine") is mine
    assert mine.selected == [4] and checked == [] and other.selected == [9]
    assert placed == [("other", 0), ("mine", 1)]  # below the others, where its user has it


# --- what an undo says of a layer, and never does to it (review of 2026-12-28) --------------------------------------------

def test_two_layers_of_one_name_are_told_apart(agent):
    """2026-12-28: by their names, the reason of one was said of both."""
    first, second = VectorLayer("a", name="Parcels"), VectorLayer("b", name="Parcels")
    agent.project.add(first, second)
    run(agent, filtering(first, "x"), filtering(second, "y"))
    first.subset, second.refuses = "of the user", True
    done, left = agent.point.undo()
    assert (done, left) == ([], ["Parcels", "Parcels"]) and why(left) == {"a": "changed", "b": "refused"}
    second.refuses, first.subset = False, "x"
    agent.point.redo()
    assert agent.point.undo() == (["Parcels", "Parcels"], [])


def test_a_database_that_writes_the_filter_its_way_took_it(agent):
    """PostgreSQL is given a filter with its casts: read again, it is another text, and « refused » was not true."""
    layer = agent.project.add(VectorLayer("roads", '"code" < 3'))
    run(agent, filtering(layer, ""))
    service = sys.modules[f"{_PKG}.adapters.public_api.operations"]._api_service()
    service._restore = lambda pairs, use_before, project=None: (setattr(layer, "subset", '"code"::integer < 3'), ["roads"])[1]
    assert agent.point.undo() == (["roads"], [])


def test_the_filter_of_the_middle_of_a_turn_is_never_put_back(agent):
    """2026-12-28: a filter set, the layer copied, the filter taken off: Undo put it on the service, where the user had
    never seen it."""
    layer = agent.project.add(VectorLayer("parcels"))
    run(agent, filtering(layer, "x"), copying(layer, subset="x"), filtering(layer, ""))
    assert agent.point.undo() == (["parcels"], []) and (layer.reads, layer.subset) == ("", "")
    assert agent.point.redo() == (["parcels"], []) and (layer.reads, layer.subset) == ("a.gpkg", "")
    # Before each of its steps: the filter of then, whatever the steps between
    for step, reads, subset in ((2, "a.gpkg", "x"), (1, "", "x"), (0, "", "")):
        assert agent.point.undo_to_step(step)[1] == [] and (layer.reads, layer.subset) == (reads, subset), step
        assert agent.point.undo()[1] == [] and (layer.reads, layer.subset) == ("a.gpkg", ""), step


def test_the_ids_selected_on_a_copy_are_not_selected_on_the_service(agent):
    """The features have other ids there: others were selected, then taken for the choice of the user."""
    layer = agent.project.add(VectorLayer("parcels"))
    layer.selected = [70]

    def select():
        layer.selected = [1, 2]
    run(agent, copying(layer), ("select_features", {"layer": "parcels"}, select))
    agent.point.undo_to_step(0)
    assert layer.reads == "" and layer.selected == []
    agent.point.undo()
    assert layer.reads == "a.gpkg" and layer.selected == [1, 2]
    agent.point.undo()
    assert layer.reads == "" and layer.selected == []
    agent.point.redo()
    assert layer.selected == [1, 2]
    agent.point.undo()
    run(agent, ("select_features", {"layer": "parcels"}, select))  # and as it was, on one source
    agent.point.undo()
    assert layer.selected == []


# --- an effect that fails (minor 7) --------------------------------------------------------------------------------------

@pytest.mark.parametrize("error", [ValueError("odd"), KeyError("odd"), TypeError("odd"), RuntimeError("deleted")])
@pytest.mark.parametrize("effect, said", [
    (("layer_name", "roads", "old", "new"), "Roads of the town"),
    (("style", "roads", "<a/>", "<b/>", "roads then"), "Roads of the town"),
    (("form", "roads", "<a/>", "<b/>", "roads then"), "Roads of the town"),
    (("layout", "", "<a/>", "", "Map A4"), "Map A4"),
    (("tree", "", "{}", "{ }"), "layer tree"),
    (("bookmarks", "", "<a/>", "<b/>"), "bookmarks"),
    (("themes", "", "<a/>", "<b/>"), "map themes"),
    (("notes", "", (), ("a",)), "project notes"),
    (("recipes", "", "[]", "[{}]"), "recipes of the agent"),
    (("project_crs", "", "EPSG:4326", "EPSG:2154"), "project CRS"),
])
def test_an_effect_that_fails_is_named_and_the_others_are_undone(agent, monkeypatch, effect, said, error):
    """Any error but RuntimeError stopped the undo half way: the filters were back, the rest was not, and the history
    had already moved. The name said is one the user reads, never an id nor a word of the code."""
    roads, made = VectorLayer("roads", name="Roads of the town"), VectorLayer("made")
    agent.project.add(roads, made)
    failed = []

    class Failing(tuple):
        """Read by the branch of its kind only: whatever it calls first, it fails there."""

        def __getitem__(self, item):
            if item in (2, 3):
                failed.append(item)
                raise error
            return tuple.__getitem__(self, item)
    monkeypatch.setattr(agent.effects, "_where", lambda *_args: "")
    # What each branch imports before it reads its effect
    _module(monkeypatch, ".adapters.public_api.project_control", crs_from_definition=None)
    _module(monkeypatch, ".adapters.public_api.layer_tree", set_bookmarks_xml=None, set_themes_xml=None)
    _module(monkeypatch, ".adapters.public_api.layouts", fingerprint=lambda layout: layout, fingerprint_of_xml=None)
    _module(monkeypatch, ".adapters.agent.recipes_store", read_recipes=lambda project: [], write_recipes=None)
    _module(monkeypatch, ".adapters.agent.project_notes_store", read_notes=lambda project: [], write_notes=None)
    done, left = agent.effects.apply_effects((("added", "made", "", ((), 0), "made"), Failing(effect)), undo=True,
                                             presence=False)
    assert (done, left) == ([], [said])
    done, left = agent.effects.apply_effects((("added", "made", "", ((), 0), "made"), Failing(effect)), undo=True)
    assert (done, left) == (["made"], [said]) and "made" not in agent.project.layers
    assert len(failed) == 2  # that error, not another one met on the way


# --- the layers the user loads while a tool runs (minor 8) ---------------------------------------------------------------

def test_a_layer_the_user_loads_while_a_tool_runs_is_not_the_turns(agent):
    """A download or a treatment lets the events turn: everything that came meanwhile was the turn's, and went with its
    Undo."""
    ours, theirs = VectorLayer("ours"), VectorLayer("theirs")
    assert run(agent, adding(agent, theirs, ours, noted=[ours])) == ["ours"]
    assert agent.point.undo() == (["ours"], []) and list(agent.project.layers) == ["theirs"]


def test_what_the_code_of_the_agent_adds_is_the_turns(agent):
    """FilterMate did not write that code: which layers it adds cannot be told, all those that came are its own."""
    made = VectorLayer("made")
    assert run(agent, ("run_pyqgis", {"code": "…"}, lambda: agent.project.add(made))) == ["made"]
    assert agent.point.undo() == (["made"], []) and not agent.project.layers


def test_a_step_closed_without_its_tool_takes_all_that_came(agent):
    agent.point.begin(types.SimpleNamespace(name="add_layer", arguments={}))
    agent.project.add(VectorLayer("made"))
    agent.point.end()
    assert list(agent.point.commit()) == ["made"]


# Every way a layer comes in, by the name of the call
ADDERS = {"addMapLayer", "addMapLayers", "addLayer", "insertLayer", "addVectorLayer", "addRasterLayer", "addMeshLayer",
          "addPointCloudLayer", "addVectorTileLayer", "addTiledSceneLayer", "addPluginLayer", "loadLayerDefinition"}
NOT_TOOLS = {
    ("adapters/agent/turn_effects.py", "_bring_back"): "the undo itself",
    ("adapters/public_api/processing_tools.py", "_disk_inputs.copy"): "the temporary store of a run, not the project",
    ("extensions/qfieldcloud/project_builder.py", "QFieldProjectBuilder.build"): "the project written for QField",
    ("infrastructure/utils/layer_tree_utils.py", "_clone_tree_structure"): "the project written beside an export",
    ("standalone/host/sources.py", "Sources._adopt"): "a gesture of the user",
    ("standalone/host/sources.py", "Sources.open_source"): "a gesture of the user",
    ("standalone/host/sources.py", "Sources.add_basemap"): "a gesture of the user",
    ("ui/controllers/coverage_mode_controller.py", "CoverageModeController._on_segments_layer_requested"): "a gesture",
    ("ui/controllers/panel_actions.py", "PanelActions._add"): "a gesture of the user",
}


def _adding(tree):
    """The functions of a module that call one of ADDERS, each with whether it calls ``note_added``."""
    found = {}

    def walk(node, path):
        for child in ast.iter_child_nodes(node):
            inside = path + (child.name,) if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                else path
            if isinstance(child, ast.Call):
                name = getattr(child.func, "attr", getattr(child.func, "id", ""))
                adds, notes = found.setdefault(inside, [False, False])
                found[inside] = [adds or name in ADDERS, notes or name == "note_added"]
            walk(child, inside)
    walk(tree, ())
    return {".".join(path): notes for path, (adds, notes) in found.items() if adds}


def test_every_tool_that_adds_a_layer_says_which():
    """One that did not would leave its layer in the project when its turn is undone. Read in the code, however its lines
    are cut and wherever it is: a new way in is a tool that notes it, or is said above not to be one."""
    silent, tools = set(), set()
    for path in sorted(_ROOT.rglob("*.py")):
        name = path.relative_to(_ROOT).as_posix()
        if name.startswith((".", "tests/", "docs/", "website/", "scripts/", "tools/")):
            continue
        for function, notes in _adding(ast.parse(path.read_text(encoding="utf-8"))).items():
            (tools if notes else silent).add((name, function))
    assert silent == set(NOT_TOOLS)
    assert {function for _name, function in tools} == {
        "settle", "duplicate_layer", "detect_objects", "segment_objects", "similar_objects"}
    cut = "def tool():\n    iface.addVectorLayer(\n        path, name)\n    (QgsProject.instance()\n     .addMapLayer)(layer)\n"
    assert _adding(ast.parse(cut)) == {"tool": False}


def test_the_effect_of_a_copy_is_plain_text(agent):
    """Kept in the history as the other effects: JSON, compared with ==."""
    layer = agent.project.add(VectorLayer("parcels", ZONE))
    run(agent, copying(layer))
    [effect] = agent.history.peek_undo(agent.key).effects
    assert effect[:2] == ("local_copy", "parcels") and effect[4] == "parcels"
    assert json.loads(effect[2]) == {"copy": "", "area": "", "filter": ZONE, "saved": 0}
    assert json.loads(effect[3]) == {"copy": "a.gpkg", "area": "", "filter": "", "saved": 0}
