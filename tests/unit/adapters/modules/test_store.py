"""The tab store owns only FilterMate/modules and protects future project formats."""
import importlib
import json
from pathlib import Path
import sys
import types
from unittest.mock import Mock

import pytest

from core.modules import model

pytestmark = pytest.mark.unit


class FakeLayer:
    def __init__(self, layer_id, name, valid=True):
        self._id, self._name, self._valid = layer_id, name, valid

    def id(self):
        return self._id

    def name(self):
        return self._name

    def isValid(self):
        return self._valid


class FakeCoverage:
    """A point cloud or a raster: not a vector layer."""

    def __init__(self, layer_id, name):
        self.id, self.name, self.isValid = (lambda: layer_id), (lambda: name), (lambda: True)


class FakeProject:
    def __init__(self, entries=None, layers=()):
        self.entries, self.layers = dict(entries or {}), {layer.id(): layer for layer in layers}
        self.writes, self.removes = 0, 0

    def readEntry(self, scope, key, default=""):
        return self.entries.get((scope, key), default), (scope, key) in self.entries

    def readBoolEntry(self, scope, key, default=False):
        return bool(self.entries.get((scope, key), default)), (scope, key) in self.entries

    def writeEntry(self, scope, key, value):
        self.entries[scope, key] = value
        self.writes += 1
        return True

    def removeEntry(self, scope, key):
        self.entries.pop((scope, key), None)
        self.removes += 1
        return True

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)

    def mapLayersByName(self, name):
        return [layer for layer in self.layers.values() if layer.name() == name]


@pytest.fixture
def store(monkeypatch):
    root = Path(__file__).resolve().parents[4]
    package_name = "fm_modules_store_test"
    for suffix in ("", ".adapters", ".adapters.modules", ".core", ".core.modules"):
        package = types.ModuleType(package_name + suffix)
        package.__path__ = [str(root.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(root)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    monkeypatch.setitem(sys.modules, package_name + ".core.modules.model", model)
    module_name = package_name + ".adapters.modules.store"
    monkeypatch.delitem(sys.modules, module_name, raising=False)
    module = importlib.import_module(module_name)
    monkeypatch.setattr(module, "QgsVectorLayer", FakeLayer)
    monkeypatch.setattr(module, "QgsProject", types.SimpleNamespace(instance=lambda: FakeProject()))
    return module


def test_nothing_is_written_when_nothing_changed(store):
    project = FakeProject()
    assert store.write_modules([], project) is False
    assert project.writes == project.removes == 0
    assert store.write_modules([model.make_module([], "Zones")], project) is True
    assert store.write_modules(store.read_modules(project), project) is False
    assert project.writes == 1
    assert store.write_modules([], project) is True
    assert project.removes == 1 and (store.SCOPE, store.KEY) not in project.entries
    assert store.write_modules([], project) is False and project.removes == 1


@pytest.fixture
def layout_store(store, monkeypatch):
    name = store.__package__ + ".layout_store"
    monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module(name)


def test_layout_reads_and_equivalent_writes_leave_the_project_clean(layout_store):
    project = FakeProject()
    project.setDirty = dirty = Mock()
    state, version = layout_store.read(project)
    assert version == 0 and not layout_store.write(state, project)
    state["rails"]["bottom"] = ["module_m1", "filtering", "exporting"]
    assert layout_store.write(state, project)
    assert layout_store.read(project) == (state, 1)
    dirty.assert_called_once_with(True)
    assert not layout_store.write(state, project) and project.writes == 1
    dirty.assert_called_once_with(True)


def test_layout_future_format_is_rechecked_before_every_write(layout_store):
    project = FakeProject()
    assert layout_store.writable(project)
    future = '{"version":42,"data":"future"}'
    project.entries[layout_store.SCOPE, layout_store.KEY] = future
    assert not layout_store.writable(project)
    with pytest.raises(layout_store.panel_layout.LayoutError, match="newer"):
        layout_store.write(layout_store.panel_layout.empty(), project)
    assert project.writes == 0 and project.entries[layout_store.SCOPE, layout_store.KEY] == future


def test_layout_projects_and_business_entries_stay_independent(layout_store):
    business = {("FilterMate", "modules"): '{"version":1,"modules":[]}',
                ("FilterMateAgent", "widgets"): "[]"}
    first, second = FakeProject(business), FakeProject(business)
    state = layout_store.panel_layout.empty()
    state["rows"] = {"exporting": ["filtering.buffer"]}
    assert layout_store.write(state, first)
    assert layout_store.read(second) == (layout_store.panel_layout.empty(), 0)
    assert second.entries == business
    assert {key: first.entries[key] for key in business} == business


def test_layout_failed_write_does_not_mark_the_project_dirty(layout_store):
    project = FakeProject()
    project.setDirty = dirty = Mock()
    project.writeEntry = lambda *_: False
    state = layout_store.panel_layout.empty()
    state["rows"] = {"exporting": ["filtering.buffer"]}
    with pytest.raises(layout_store.panel_layout.LayoutError, match="could not be saved"):
        layout_store.write(state, project)
    dirty.assert_not_called()
    assert not project.entries


def test_a_newer_file_is_never_written_over_or_removed(store):
    text = json.dumps({"version": 3, "modules": [{"id": "m1", "new": [1, 2]}]})
    project = FakeProject({("FilterMate", "modules"): text})
    assert store.read_modules(project) == [] and store.writable(project) is False
    assert store.write_modules([model.make_module([], "Zones")], project) is False
    assert store.write_modules([], project) is False
    assert project.writes == project.removes == 0 and project.entries[store.SCOPE, store.KEY] == text


def test_writability_is_rechecked_after_a_project_or_entry_changes(store):
    project = FakeProject()
    assert store.writable(project)
    project.entries[store.SCOPE, store.KEY] = '{"version": 4, "modules": []}'
    assert store.write_modules([model.make_module([], "Zones")], project) is False
    project.entries.clear()
    assert store.write_modules([model.make_module([], "Zones")], project) is True


def test_two_stores_do_not_touch_each_other(store):
    project = FakeProject({("FilterMateAgent", "widgets"): "[]", ("Other", "data"): "kept"})
    store.write_modules([model.make_module([], "Zones")], project)
    store.write_modules([], project)
    assert project.entries == {("FilterMateAgent", "widgets"): "[]", ("Other", "data"): "kept"}


def test_the_id_of_a_panel_gone_is_kept_from_the_next_ones(store):
    project = FakeProject()
    assert store.retired() == frozenset()
    modules = [dict(model.make_module([], "A")), dict(model.make_module([{"id": "m1"}], "B"))]
    assert store.write_modules(modules, project) and store.retired() == frozenset()
    assert store.write_modules(modules[::-1], project) and store.retired() == frozenset()  # an order, nothing gone
    assert store.write_modules(modules[1:], project) and store.retired() == {"m1"}
    assert model.make_module(modules[1:], "C", retired=store.retired())["id"] == "m3"
    assert store.write_modules([], project) and store.retired() == {"m1", "m2"}  # the entry removed whole
    assert store.write_modules(modules, project) and store.retired() == {"m1", "m2"}  # back by an Undo, for how long?


def test_what_is_not_written_makes_no_id_gone(store):
    modules = [dict(model.make_module([], "A"))]
    newer = json.dumps({"version": model.VERSION + 1, "modules": modules})
    project = FakeProject({(store.SCOPE, store.KEY): newer})
    assert store.write_modules([], project) is False and store.retired() == frozenset()


def test_equivalent_json_does_not_dirty_the_project_and_unknown_rows_are_kept(store):
    unknown = {"id": "m1.w1", "kind": "future", "new": {"flags": [1, 2]}}
    modules = [dict(model.make_module([], "Zones"), rows=[unknown])]
    text = json.dumps({"modules": modules, "version": 1}, indent=4)
    project = FakeProject({("FilterMate", "modules"): text})
    assert store.write_modules(store.read_modules(project), project) is False
    assert project.writes == 0 and project.entries[store.SCOPE, store.KEY] == text
    edited = model.changed_module(store.read_modules(project), "m1", title="Other")
    store.write_modules(edited, project)
    assert store.read_modules(project)[0]["rows"] == [unknown]


def test_layer_is_found_by_id_then_unique_name_and_never_chosen_arbitrarily(store):
    one, two, three = FakeLayer("id2", "Zones MRO"), FakeLayer("id3", "Cables"), FakeLayer("id4", "Cables")
    project = FakeProject(layers=[one, two, three])
    assert store.layer_of({"layer_id": "id3", "layer_name": "Zones MRO"}, project) is two
    assert store.layer_of({"layer_id": "gone", "layer_name": "Zones MRO"}, project) is one
    assert store.layer_of({"layer_id": "gone", "layer_name": "Cables"}, project) is None
    assert store.layer_of({"layer_id": "gone", "layer_name": "Missing"}, project) is None


def test_invalid_or_nonvector_layers_are_not_used_as_references(store):
    invalid = FakeLayer("bad", "Zone", valid=False)
    raster = types.SimpleNamespace(id=lambda: "raster", name=lambda: "Raster", isValid=lambda: True)
    project = FakeProject(layers=[invalid, raster])
    assert store.layer_of({"layer_id": "bad"}, project) is None
    assert store.layer_of({"layer_name": "Zone"}, project) is None
    assert store.layer_of({"layer_id": "raster"}, project) is None
    assert store.layer_of({"layer_name": "Raster"}, project) is None
    for reference in (None, {}, {"layer_id": []}, {"layer_name": []}):
        assert store.layer_of(reference, project) is None


def test_default_project_is_used_only_when_no_project_was_supplied(store, monkeypatch):
    project = FakeProject()
    monkeypatch.setattr(store.QgsProject, "instance", lambda: project)
    assert store.write_modules([model.make_module([], "Zones")]) is True
    assert store.read_modules()[0]["title"] == "Zones" and store.writable()


def test_filter_directly_is_kept_with_the_project(store):
    project, other = FakeProject(), FakeProject()
    assert store.direct(project) is False
    assert store.set_direct(True, project) is True
    assert store.direct(project) is True and project.entries[store.SCOPE, store.DIRECT] is True
    assert store.direct(other) is False  # the option of a project, not of QGIS
    assert store.set_direct(False, project) is True
    # Written off too: what a panel says of itself no longer counts
    assert store.direct(project) is False and project.entries[store.SCOPE, store.DIRECT] is False
    assert store.read_modules(project) == []  # beside the panels, not in their entry


def test_a_project_of_before_is_on_when_one_of_its_panels_filtered_by_itself_read_only(store):
    """No entry: the panels set it one by one before 18/12/2026. One that applied by itself is the option on for the
    whole dock (one truth); nothing is written for it."""
    zones = model.make_module([], "Zones")
    roads = model.make_module([zones], "Roads", auto=True)
    project = FakeProject()
    store.write_modules([zones, roads], project)
    writes = project.writes
    assert store.direct(project) is True and project.writes == writes
    assert (store.SCOPE, store.DIRECT) not in project.entries
    assert store.direct(project, modules=[zones]) is False  # those given, not those of the project
    assert store.direct(FakeProject(), modules=[roads]) is True
    store.set_direct(False, project)
    assert store.direct(project) is False  # the entry says it from then on


def test_filter_directly_the_project_did_not_take_is_said(store):
    project = FakeProject()
    project.writeEntry = lambda *_args: False
    assert store.set_direct(True, project) is False and store.direct(project) is False


def test_each_panel_does_what_filter_directly_says(store):
    zones = model.make_module([], "Zones")
    roads = model.make_module([zones], "Roads", auto=True)
    assert store.with_direct([zones, roads], True) == [dict(zones, auto=True), roads]
    assert store.with_direct([zones, roads], False) == [zones, {k: v for k, v in roads.items() if k != "auto"}]
    assert store.with_direct([zones], False)[0] is zones  # as it was, not copied


def test_failed_project_writes_are_reported(store):
    project = FakeProject()
    project.writeEntry = lambda *args: False
    assert store.write_modules([model.make_module([], "Zones")], project) is False
    project.entries[store.SCOPE, store.KEY] = model.dumps([model.make_module([], "Zones")])
    project.removeEntry = lambda *args: False
    assert store.write_modules([], project) is False


def test_a_converted_row_is_written_as_spatial(store):
    cross = dict(id="m1.w1", kind="cross", layer_id="zones", layer_name="Zones", title="", field="", key="id",
                 display="", chosen=[1], targets=[dict(layer_id="cables", layer_name="Cables")],
                 predicates=["Intersect"], buffer=0.0)
    stored = json.dumps({"version": 1, "modules": [{"id": "m1", "title": "Zones", "rows": [cross]}]})
    project = FakeProject({(store.SCOPE, store.KEY): stored})
    modules = store.read_modules(project)
    assert modules[0]["rows"][0]["kind"] == "spatial"
    assert store.write_modules([model.make_module([], "Other")], project) is True
    assert store.write_modules(modules, project) is True
    written = json.loads(project.entries[store.SCOPE, store.KEY])
    assert [row["kind"] for row in written["modules"][0]["rows"]] == ["spatial"]
    assert "cross" not in project.entries[store.SCOPE, store.KEY]


def test_a_zone_is_found_again_for_a_layer_of_the_sort_it_was_drawn_for(store, monkeypatch):
    cloud, raster = FakeCoverage("C", "LiDAR"), FakeCoverage("R", "Heights")
    monkeypatch.setattr(store, "is_point_cloud_layer", lambda layer: layer is cloud)
    monkeypatch.setattr(store, "is_raster_layer", lambda layer: layer is raster)
    project = FakeProject(layers=[cloud, raster])
    of_cloud = {"kind": "map_zone", "layer_id": "C", "layer_name": "LiDAR", "field": "XY"}
    of_raster = {"kind": "map_zone", "layer_id": "R", "layer_name": "Heights", "field": "@"}
    assert store.layer_of(of_cloud, project) is cloud and store.layer_of(of_raster, project) is raster
    # A raster gone, a cloud of its name in its place: the polygon would be asked of the cloud as of a raster
    assert store.layer_of(dict(of_raster, layer_id="gone", layer_name="LiDAR"), project) is None
    assert store.layer_of(dict(of_cloud, layer_id="R", layer_name="Heights"), project) is None
    assert store.layer_of(dict(of_cloud, layer_id="R"), project) is cloud  # its name finds the cloud again
    assert store.layer_of({"kind": "range", "layer_id": "C"}, project) is cloud
    assert store.layer_of({"kind": "cloud_cut", "layer_id": "R"}, project) is None


def _stored(project):
    return json.loads(project.readEntry("FilterMate", "modules", "")[0])["modules"]


def test_a_panel_or_a_row_that_cannot_be_read_stays_as_written_when_another_panel_changes(store):
    project = FakeProject()
    good = model.make_module([], "Zones")
    rows = [{"id": "m1.w%d" % number, "kind": "stat", "layer_id": "L", "layer_name": "Layer", "title": "s", "field": ""}
            for number in range(1, 15)]
    broken_row = {"id": "nope", "kind": "stat", "note": "kept"}
    unreadable = {"id": "m2", "title": "", "rows": [], "note": "kept too"}
    project.writeEntry("FilterMate", "modules", json.dumps(
        {"version": 1, "modules": [dict(good, rows=rows + [broken_row]), unreadable]}))
    read = store.read_modules(project)
    assert len(read) == 1 and len(read[0]["rows"]) == model.MAX_ROWS
    assert store.write_modules([dict(read[0], title="Renamed")], project)
    stored = _stored(project)
    assert stored[0]["title"] == "Renamed" and stored[1] == unreadable
    assert [row["id"] for row in stored[0]["rows"]] == [row["id"] for row in rows] + ["nope"]
    assert store.write_modules([], project)  # the panel deleted: the one that cannot be read stays
    assert _stored(project) == [unreadable]
