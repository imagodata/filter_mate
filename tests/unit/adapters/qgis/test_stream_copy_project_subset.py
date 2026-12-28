# -*- coding: utf-8 -*-
"""rewrite_saved_layer / reattach_project / switch_to_stream (adapters/qgis/stream_copy.py): a filter set on the
local copy in the language of the copy never goes back on the service (audit of 2026-11-24).

A GeoPackage filter such as ``json_each`` does not parse as QGIS and the WFS does not read it: put back as it is,
the layer reads everything with the filter text still displayed. The project file holds the service without it,
the record keeps it for the copy, the copy reads it again when the project is read, and going back to the service
drops it with a note.

The module loads for real under a synthetic package; qgis.core only gives QgsTask, QgsDataSourceUri (a stand-in
with the parameters the copy reads and writes) and QgsExpression (valid unless it names ``json_each``); the derived
sources registry is a stand-in recording what source each layer reads.
"""
import importlib
import os
import pathlib
import sys
import tempfile
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_stream_copy_project_test"

SQLITE_SUBSET = '"tags" IN (SELECT value FROM json_each("tags"))'
QGIS_SUBSET = '"num" < 1000'
CUT = "intersects_bbox($geometry, geom_from_wkt('POLYGON((0 0, 100 0, 100 50, 0 50, 0 0))'))"
SERVICE = "url=http://127.0.0.1:9999/wfs&typename=fm:capped&version=auto"


class _Uri:
    """QgsDataSourceUri stand-in: the parameters of a source, read and written."""

    def __init__(self, source=""):
        self._params = {}
        for part in str(source or "").split("&"):
            if "=" in part:
                key, value = part.split("=", 1)
                self._params[key.strip().lower()] = value

    def param(self, name):
        return self._params.get((name or "").lower(), "")

    def removeParam(self, key):
        self._params.pop((key or "").lower(), None)

    def setParam(self, key, value):
        self._params[(key or "").lower()] = value

    def setSql(self, sql):
        self._sql = sql

    def uri(self, _expand=True):
        parts = [f"{key}={value}" for key, value in self._params.items()]
        if getattr(self, "_sql", ""):
            parts.append(f"sql={self._sql}")
        return "&".join(parts)


class _Expression:
    """QgsExpression stand-in: json_each is SQLite, unknown to QGIS."""

    def __init__(self, text):
        self._text = text or ""

    def isValid(self):
        return "json_each" not in self._text


class _Task:
    Flag = types.SimpleNamespace(CanCancel=1)


class _Signal:
    def connect(self, _slot):
        pass


class _QgsProjectType:
    """QgsProject stand-in: install() only connects its hooks."""

    writeMapLayer = _Signal()
    readProject = _Signal()
    layersAdded = _Signal()

    @classmethod
    def instance(cls):
        return cls()

    def mapLayers(self):
        return {}


class _Layer:
    """A vector layer stand-in: source, provider, subset and custom properties."""

    def __init__(self, source, provider, subset="", layer_id="lyr1", name="Capped"):
        self._source = source
        self._provider = provider
        self._subset = subset
        self._id = layer_id
        self._name = name
        self._props = {}
        self.subsets = [subset]
        self.repaints = 0

    def source(self):
        return self._source

    def providerType(self):
        return self._provider

    def subsetString(self):
        return self._subset

    def setSubsetString(self, value):
        self._subset = value
        self.subsets.append(value)
        return True

    def isValid(self):
        return True

    def isEditable(self):
        return False

    def renderer(self):
        return None

    def customProperty(self, key):
        return self._props.get(key)

    def setCustomProperty(self, key, value):
        self._props[key] = value

    def removeCustomProperty(self, key):
        self._props.pop(key, None)

    def id(self):
        return self._id

    def name(self):
        return self._name

    def triggerRepaint(self):
        self.repaints += 1


class _Resolver:
    def writePath(self, path):
        return path

    def readPath(self, path):
        return path


class _Project:
    def __init__(self, layers):
        self._layers = {layer.id(): layer for layer in layers}

    def mapLayers(self):
        return dict(self._layers)

    def pathResolver(self):
        return _Resolver()

    def absoluteFilePath(self):
        return ""


def _snapshots_module():
    module = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.snapshots")
    state = {"swaps": []}

    def registry():
        return types.SimpleNamespace(get=lambda _key: None, is_derived=lambda _key: False)

    def swap_source(layer, source, provider, _registry=None):
        layer._source = source
        layer._provider = provider
        layer._subset = ""  # a new provider has no filter
        state["swaps"].append((source, provider))
        return True

    def _set_text(element, _document, tag, text):
        element["tags"][tag] = text

    def _set_custom_property(element, _document, name, value):
        element["props"][name] = value

    def _remove_custom_property(element, name):
        element["props"].pop(name, None)

    def _set_tree_layer_source(document, layer_id, source, provider):
        document["tree"][layer_id] = (source, provider)

    module.registry = registry
    module.swap_source = swap_source
    module._set_text = _set_text
    module._set_custom_property = _set_custom_property
    module._remove_custom_property = _remove_custom_property
    module._set_tree_layer_source = _set_tree_layer_source
    module.state = state
    return module


def _load():
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.domain", _ROOT / "core" / "domain"),
                       (".adapters", _ROOT / "adapters"), (".adapters.qgis", _ROOT / "adapters" / "qgis"),
                       (".adapters.qgis.coverage_layers", _ROOT / "adapters" / "qgis" / "coverage_layers")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    sys.modules[f"{_PKG}.adapters.qgis.coverage_layers.snapshots"] = _snapshots_module()
    core = sys.modules["qgis.core"]
    saved = {name: getattr(core, name, None) for name in ("QgsTask", "QgsDataSourceUri", "QgsExpression")}
    core.QgsTask, core.QgsDataSourceUri, core.QgsExpression = _Task, _Uri, _Expression
    try:
        return importlib.import_module(f"{_PKG}.adapters.qgis.stream_copy")
    finally:
        for name, value in saved.items():
            if value is None:
                delattr(core, name)
            else:
                setattr(core, name, value)


stream_copy = _load()
rules = stream_copy.rules
undo_report = stream_copy.undo_report


@pytest.fixture(autouse=True)
def qgis_stand_ins(monkeypatch):
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsDataSourceUri", _Uri, raising=False)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsExpression", _Expression, raising=False)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", _QgsProjectType, raising=False)


def _copy_path():
    handle, path = tempfile.mkstemp(prefix="fm-copy-", suffix=".gpkg")
    os.close(handle)
    return path


def _drop(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _record(path, subset=""):
    return rules.LocalCopy(kind=rules.KIND_FEATURES, stream_source=SERVICE, stream_provider="wfs", path=path,
                           extent=(-5.0, -5.0, 405.0, 205.0), crs="EPSG:3857", captured="2026-11-24T00:00:00",
                           subset=subset)


def _element():
    return {"tags": {}, "props": {}}


def test_project_holds_service_without_copy_side_filter_but_record_keeps_it():
    path = _copy_path()
    try:
        record = _record(path)
        layer = _Layer(f"{path}|layername=capped", "ogr", SQLITE_SUBSET)
        layer.setCustomProperty(rules.PROPERTY, record.to_json())
        element, document = _element(), {"tree": {}}
        stream_copy.rewrite_saved_layer(_Project([layer]), layer, element, document)
        assert "json_each" not in element["tags"]["datasource"]
        assert "filter=" not in element["tags"]["datasource"]
        assert "127.0.0.1:9999" in element["tags"]["datasource"]
        stored = rules.LocalCopy.from_json(element["props"][rules.PROPERTY])
        assert stored is not None and stored.subset == SQLITE_SUBSET
        assert rules.LocalCopy.from_json(layer.customProperty(rules.PROPERTY)).subset == SQLITE_SUBSET
    finally:
        _drop(path)


def test_project_keeps_service_readable_filter_on_service_and_record():
    path = _copy_path()
    try:
        record = _record(path)
        layer = _Layer(f"{path}|layername=capped", "ogr", QGIS_SUBSET)
        layer.setCustomProperty(rules.PROPERTY, record.to_json())
        element, document = _element(), {"tree": {}}
        stream_copy.rewrite_saved_layer(_Project([layer]), layer, element, document)
        assert "filter=" in element["tags"]["datasource"]
        assert rules.LocalCopy.from_json(element["props"][rules.PROPERTY]).subset == QGIS_SUBSET
    finally:
        _drop(path)


@pytest.mark.parametrize("own, service", [("", CUT), (QGIS_SUBSET, f"({QGIS_SUBSET}) AND {CUT}"), (SQLITE_SUBSET, CUT)])
def test_a_project_saved_on_the_copy_keeps_the_cut_of_its_service(own, service):
    """2026-12-25: the record lost it with the first save, and « back to its service » read the whole service."""
    path = _copy_path()
    try:
        layer = _Layer(f"{path}|layername=capped", "ogr", own)
        layer.setCustomProperty(rules.PROPERTY, _record(path, f"({QGIS_SUBSET}) AND {CUT}").to_json())
        element, document = _element(), {"tree": {}}
        stream_copy.rewrite_saved_layer(_Project([layer]), layer, element, document)
        assert service in element["tags"]["datasource"]
        kept = rules.LocalCopy.from_json(layer.customProperty(rules.PROPERTY)).subset
        assert kept == (f"({own}) AND {CUT}" if own else CUT)
        # Read again: the copy takes its own filter, without the cut, whatever its language.
        again = _Layer(element["tags"]["datasource"], "wfs", service)
        again.setCustomProperty(rules.PROPERTY, element["props"][rules.PROPERTY])
        assert stream_copy.reattach_project(_Project([again])) == (1, [])
        assert stream_copy.split_extent_subset(again.subsetString())[1] is None
        assert own in again.subsetString() and bool(again.subsetString()) is bool(own)
        stream_copy.switch_to_stream(again)
        assert again.subsetString() == service
    finally:
        _drop(path)


@pytest.mark.parametrize("held, own, service", [
    ('"id" IN (1, 2)', '"id" IN (1, 2)', '"id" IN (1, 2)'),  # untouched: as it was
    ('"id" IN (1, 2)', QGIS_SUBSET, f"({QGIS_SUBSET}) AND {CUT}"),
    ('"id" IN (1, 2)', "", CUT),
])
def test_a_filter_changed_on_a_copy_that_held_no_cut_comes_back_to_the_work_area(monkeypatch, held, own, service):
    """2026-12-25: a list of keys had taken the place of the cut before the copy."""
    path = _copy_path()
    cut_module = types.ModuleType(f"{_PKG}.adapters.qgis.work_area_cut")
    cut_module.cut_of_service = lambda layer: CUT
    monkeypatch.setitem(sys.modules, cut_module.__name__, cut_module)
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis"], "work_area_cut", cut_module, raising=False)
    try:
        layer = _Layer(f"{path}|layername=capped", "ogr", own)
        layer.setCustomProperty(rules.PROPERTY, _record(path, held).to_json())
        stream_copy.switch_to_stream(layer)
        assert layer.subsetString() == service
    finally:
        _drop(path)


def test_read_again_applies_record_filter_to_copy_when_service_holds_none():
    path = _copy_path()
    try:
        stored = _record(path, SQLITE_SUBSET)
        layer = _Layer(SERVICE, "wfs", "")
        layer.setCustomProperty(rules.PROPERTY, stored.to_json())
        reattached, missing = stream_copy.reattach_project(_Project([layer]))
        assert (reattached, missing) == (1, [])
        assert layer.providerType() == "ogr"
        assert layer.subsetString() == SQLITE_SUBSET
    finally:
        _drop(path)


def test_read_again_keeps_service_filter_from_project():
    path = _copy_path()
    try:
        stored = _record(path, QGIS_SUBSET)
        layer = _Layer(f"{SERVICE}&filter={QGIS_SUBSET}", "wfs", QGIS_SUBSET)
        layer.setCustomProperty(rules.PROPERTY, stored.to_json())
        reattached, _missing = stream_copy.reattach_project(_Project([layer]))
        assert reattached == 1
        assert layer.subsetString() == QGIS_SUBSET
    finally:
        _drop(path)


def test_back_to_service_drops_copy_side_filter_with_a_note():
    path = _copy_path()
    try:
        layer = _Layer(f"{path}|layername=capped", "ogr", SQLITE_SUBSET)
        layer.setCustomProperty(rules.PROPERTY, _record(path).to_json())
        notes = stream_copy.switch_to_stream(layer)
        assert layer.providerType() == "wfs"
        assert layer.subsetString() == ""
        assert notes
    finally:
        _drop(path)


def test_back_to_service_keeps_service_readable_filter():
    path = _copy_path()
    try:
        layer = _Layer(f"{path}|layername=capped", "ogr", QGIS_SUBSET)
        layer.setCustomProperty(rules.PROPERTY, _record(path).to_json())
        assert stream_copy.switch_to_stream(layer) == []
        assert layer.subsetString() == QGIS_SUBSET
    finally:
        _drop(path)


def test_stored_service_readable_filter_is_not_resurrected_once_cleared():
    """A stale compatible subset in the record never comes back: the project source decides."""
    path = _copy_path()
    try:
        stored = _record(path, QGIS_SUBSET)
        layer = _Layer(SERVICE, "wfs", "")
        layer.setCustomProperty(rules.PROPERTY, stored.to_json())
        reattached, _missing = stream_copy.reattach_project(_Project([layer]))
        assert reattached == 1
        assert layer.subsetString() == ""
    finally:
        _drop(path)


def test_clearing_copy_filter_updates_the_record_before_reopening():
    path = _copy_path()
    try:
        layer = _Layer(f"{path}|layername=capped", "ogr", "")
        layer.setCustomProperty(rules.PROPERTY, _record(path, SQLITE_SUBSET).to_json())
        element, document = _element(), {"tree": {}}
        stream_copy.rewrite_saved_layer(_Project([layer]), layer, element, document)
        stored = rules.LocalCopy.from_json(element["props"][rules.PROPERTY])
        assert stored.subset == ""
        reopened = _Layer(element["tags"]["datasource"], "wfs", "")
        reopened.setCustomProperty(rules.PROPERTY, stored.to_json())
        assert stream_copy.reattach_project(_Project([reopened])) == (1, [])
        assert reopened.subsetString() == ""
    finally:
        _drop(path)


def test_recopy_keeps_the_previous_file_until_replacement(monkeypatch):
    path = _copy_path()
    try:
        layer = _Layer(f"{path}|layername=capped", "ogr", SQLITE_SUBSET)
        layer.setCustomProperty(rules.PROPERTY, _record(path).to_json())
        core = sys.modules['qgis.core']
        monkeypatch.setattr(core, 'QgsCoordinateReferenceSystem', lambda crs: crs, raising=False)
        monkeypatch.setattr(core, 'QgsRectangle', lambda *coords: types.SimpleNamespace(width=lambda: 410),
                            raising=False)

        def plan_copy(*_args, **_kwargs):
            assert os.path.isfile(path)
            assert layer.providerType() == "wfs" and layer.subsetString() == ""
            return types.SimpleNamespace(refusal="")

        monkeypatch.setattr(stream_copy, 'plan_copy', plan_copy)
        monkeypatch.setattr(stream_copy, 'evict_service_cache', lambda: True)
        _plan, previous = stream_copy.recopy_plan(layer)
        assert previous.subset == SQLITE_SUBSET
        assert os.path.isfile(previous.path)
        stream_copy.back_to(layer, previous)
        assert stream_copy.is_local_copy(layer)
        assert layer.subsetString() == SQLITE_SUBSET
    finally:
        _drop(path)


# --- the undo of a turn of the agent (read_again, 2026-12-27) -----------------------------------------------------------

AREA = "filtermate/work_area_cut"


@pytest.fixture
def store(monkeypatch):
    """The store of the files of the agent: what a save of the project moved, what it made permanent."""
    found = types.SimpleNamespace(moved={}, protected=set(), resolve=lambda path: found.moved.get(path, path))
    monkeypatch.setattr(stream_copy.data_store, "store_for", lambda project=None: found)
    return found


class _Strict(_Layer):
    """Its GeoPackage refuses the cut by extent of the service, as SQLite does (no such function)."""

    def setSubsetString(self, value):
        assert self._provider != "ogr" or "intersects_bbox" not in value, "a cut by extent asked of a GeoPackage"
        return super().setSubsetString(value)


def _copied(path, before, after="", area=("", "")):
    """A layer a turn copied, and what the recorder kept of it before and after."""
    layer = _Strict(SERVICE, "wfs", before)
    if area[0]:
        layer.setCustomProperty(AREA, area[0])
    was = stream_copy.what_it_reads(layer)
    stream_copy.switch_to_copy(layer, _record(path, before))
    layer.setSubsetString(after)
    if area[1]:
        layer.setCustomProperty(AREA, area[1])
    return layer, was, stream_copy.what_it_reads(layer)


@pytest.mark.parametrize("before, after", [(CUT, ""), (f"({QGIS_SUBSET}) AND {CUT}", QGIS_SUBSET), ("", ""),
                                           ('"num" IN (1, 2)', '"num" IN (1, 2)')])
def test_a_copy_undone_then_done_again(store, before, after):
    """The cut by extent of the service is no SQL for a GeoPackage: it was put on the copy, refused at each click."""
    path = _copy_path()
    try:
        layer, was, now = _copied(path, before, after)
        assert layer.providerType() == "ogr" and was["copy"] == "" and now["copy"]
        assert stream_copy.read_again(layer, was, now) == "done"
        assert layer.providerType() == "wfs" and layer.subsetString() == before
        assert stream_copy.record_of(layer) is None and layer.customProperty(rules.PROPERTY) is None
        assert os.path.isfile(path)  # its Redo reads it again
        assert stream_copy.read_again(layer, was, now) == "there"
        assert stream_copy.read_again(layer, now, was) == "done"
        assert layer.providerType() == "ogr" and layer.subsetString() == after
        assert stream_copy.record_of(layer).path == path
    finally:
        _drop(path)


def test_the_work_area_of_the_layer_goes_back_with_its_source(store):
    path = _copy_path()
    try:
        layer, was, now = _copied(path, CUT, area=("the area it had", "the area of the copy"))
        assert stream_copy.read_again(layer, was, now) == "done"
        assert layer.customProperty(AREA) == "the area it had"
        assert stream_copy.read_again(layer, now, was) == "done"
        assert layer.customProperty(AREA) == "the area of the copy"
        layer, was, now = _copied(path, "", area=("", "the area of the copy"))
        assert stream_copy.read_again(layer, was, now) == "done" and layer.customProperty(AREA) is None
    finally:
        _drop(path)


def test_what_moved_since_is_left_with_its_filter(store):
    path, other = _copy_path(), _copy_path()
    try:
        layer, was, now = _copied(path, CUT)
        layer.setSubsetString(QGIS_SUBSET)  # the user filters the copy
        assert stream_copy.read_again(layer, was, now) == undo_report.CHANGED
        assert layer.providerType() == "ogr" and layer.subsetString() == QGIS_SUBSET
        layer, was, now = _copied(path, CUT)
        stream_copy.switch_to_copy(layer, _record(other), subset="")  # copied again by the user
        assert stream_copy.read_again(layer, was, now) == undo_report.CHANGED
        assert stream_copy.record_of(layer).path == other
        layer, was, now = _copied(path, CUT)
        assert stream_copy.read_again(layer, was, now) == "done"
        # Since, another service, or another layer of the same one (2026-12-28: that one was replaced)
        for another in (SERVICE.replace("9999", "8888"), SERVICE.replace("fm:capped", "fm:other")):
            layer._source = another
            assert stream_copy.read_again(layer, now, was) == undo_report.CHANGED and layer.source() == another
    finally:
        _drop(path)
        _drop(other)


def test_a_copy_whose_file_is_gone_is_left_on_its_service_cut(store):
    """Given the filter of the copy alone, the service would be read whole."""
    path = _copy_path()
    layer, was, now = _copied(path, CUT)
    assert stream_copy.read_again(layer, was, now) == "done"
    _drop(path)
    assert stream_copy.read_again(layer, now, was) == undo_report.GONE
    assert layer.providerType() == "wfs" and layer.subsetString() == CUT


def test_a_copy_being_edited_waits(store, monkeypatch):
    path = _copy_path()
    try:
        layer, was, now = _copied(path, CUT)
        monkeypatch.setattr(layer, "isEditable", lambda: True, raising=False)
        assert stream_copy.read_again(layer, was, now) == undo_report.EDITING and layer.providerType() == "ogr"
    finally:
        _drop(path)


def test_a_service_that_does_not_answer_leaves_the_copy(store, monkeypatch):
    path = _copy_path()
    try:
        layer, was, now = _copied(path, CUT)
        snapshots = sys.modules[f"{_PKG}.adapters.qgis.coverage_layers.snapshots"]
        monkeypatch.setattr(snapshots, "swap_source", lambda *_args: False)
        assert stream_copy.read_again(layer, was, now) == undo_report.UNOPENED
        assert layer.providerType() == "ogr" and stream_copy.record_of(layer).path == path
    finally:
        _drop(path)


def test_a_service_that_does_not_take_its_filter_is_never_left_whole(store, monkeypatch):
    path = _copy_path()
    try:
        layer, was, now = _copied(path, CUT, QGIS_SUBSET)
        real = layer.setSubsetString
        monkeypatch.setattr(layer, "setSubsetString",
                            lambda text: "intersects_bbox" not in text and real(text), raising=False)
        assert stream_copy.read_again(layer, was, now) == undo_report.REFUSED
        assert layer.providerType() == "ogr" and layer.subsetString() == QGIS_SUBSET
    finally:
        _drop(path)


def test_a_copy_saved_with_its_project_since_is_the_same_copy(store):
    """« Save the project and its data » moved the file next to the project: undone, and done again from there."""
    path, saved = _copy_path(), _copy_path()
    try:
        layer, was, now = _copied(path, CUT)
        store.moved[path], store.protected = saved, {saved}
        layer._source = f"{saved}|layername=capped"
        layer.setCustomProperty(rules.PROPERTY, _record(saved, CUT).to_json())
        layer.setCustomProperty(stream_copy.data_store.PERSISTENT_PROPERTY, True)
        assert stream_copy.read_again(layer, was, now) == "done" and os.path.isfile(saved)
        assert stream_copy.read_again(layer, now, was) == "done"
        assert stream_copy.record_of(layer).path == saved
        stream_copy.switch_to_stream(layer)  # the user, from the dock: a file the project names is never removed
        assert os.path.isfile(saved)
    finally:
        _drop(path)
        _drop(saved)


def test_a_copy_kept_with_its_project_stays_so_when_its_service_refuses_the_filter(store, monkeypatch):
    """2026-12-28: put back on its copy without that mark, the way back of the dock then deleted a file the project
    names."""
    path = _copy_path()
    try:
        layer, was, now = _copied(path, QGIS_SUBSET)
        layer.setCustomProperty(stream_copy.data_store.PERSISTENT_PROPERTY, True)
        real = layer.setSubsetString
        monkeypatch.setattr(layer, "setSubsetString",
                            lambda text: not (layer.providerType() == "wfs" and text) and real(text), raising=False)
        assert stream_copy.read_again(layer, was, now) == undo_report.REFUSED and layer.providerType() == "ogr"
        assert layer.customProperty(stream_copy.data_store.PERSISTENT_PROPERTY) is True
        stream_copy.switch_to_stream(layer)  # the user, from the dock
        assert os.path.isfile(path)
    finally:
        _drop(path)


def test_a_layer_that_cannot_go_back_to_its_copy_is_not_said_left(store, monkeypatch):
    """2026-12-28: its service refused its filter, then the copy did not open: it is on its service, whole."""
    path = _copy_path()
    try:
        layer, was, now = _copied(path, QGIS_SUBSET)
        monkeypatch.setattr(layer, "setSubsetString", lambda text: False, raising=False)
        snapshots = sys.modules[f"{_PKG}.adapters.qgis.coverage_layers.snapshots"]
        real = snapshots.swap_source
        monkeypatch.setattr(snapshots, "swap_source",
                            lambda layer, source, provider, *rest: provider == "wfs" and real(layer, source, provider))
        assert stream_copy.read_again(layer, was, now) == undo_report.BARE
        assert layer.providerType() == "wfs" and layer.subsetString() == ""
    finally:
        _drop(path)


def test_the_work_area_stays_with_the_filter_the_user_set_since(store):
    """2026-12-28: back on the service by the dock, then filtered: the area said was then not the one of the filter."""
    path = _copy_path()
    try:
        layer, was, now = _copied(path, CUT, area=("the area it had", "the area of the copy"))
        stream_copy.leave_copy(layer)
        layer.setSubsetString(QGIS_SUBSET)
        assert stream_copy.read_again(layer, was, now) == "there"
        assert layer.customProperty(AREA) == "the area of the copy" and layer.subsetString() == QGIS_SUBSET
        layer.setSubsetString(CUT)
        assert stream_copy.read_again(layer, was, now) == "there" and layer.customProperty(AREA) == "the area it had"
    finally:
        _drop(path)


def test_a_filter_already_as_before_does_not_keep_the_copy(store):
    path = _copy_path()
    try:
        layer, was, now = _copied(path, "", QGIS_SUBSET)
        layer.setSubsetString("")  # by the user, as it was before the turn
        assert stream_copy.read_again(layer, was, now) == "done" and layer.providerType() == "wfs"
    finally:
        _drop(path)


def test_the_same_copy_under_another_record_is_the_same_source(store):
    """A copy again that is not made writes the record anew, under the filter of then: a turn of nothing was recorded."""
    path, other = _copy_path(), _copy_path()
    try:
        layer, was, now = _copied(path, CUT)
        rewritten = {**now, "copy": _record(path, QGIS_SUBSET).to_json()}
        assert rewritten["copy"] != now["copy"] and not stream_copy.reads_another(now, rewritten)
        assert stream_copy.reads_another(was, now) and stream_copy.reads_another(now, was)
        assert stream_copy.reads_another(now, {**now, "copy": _record(other).to_json()})
        assert not stream_copy.reads_another(was, {**was, "filter": "other"})
    finally:
        _drop(path)
        _drop(other)


def test_the_table_of_a_copy_keeps_its_name_when_the_project_renames_the_file(monkeypatch):
    """« Save the project and its data » writes ``parcels_2.gpkg`` when the name is taken: its table is still parcels, and
    Redo did not open it."""
    tables = {"/saved/parcels_2.gpkg": ["parcels"]}

    def opened(path):
        names = tables.get(path)
        return names and types.SimpleNamespace(GetLayerCount=lambda: len(names), GetLayer=lambda index: types.SimpleNamespace(
            GetName=lambda: names[index]))
    osgeo = types.ModuleType("osgeo")
    osgeo.ogr = types.SimpleNamespace(Open=opened)
    monkeypatch.setitem(sys.modules, "osgeo", osgeo)
    monkeypatch.setitem(sys.modules, "osgeo.ogr", osgeo.ogr)
    assert stream_copy._copy_source(_record("/saved/parcels_2.gpkg")) == ("/saved/parcels_2.gpkg|layername=parcels", "ogr")
    # One that does not open: by its name, as before
    assert stream_copy._copy_source(_record("/saved/roads.gpkg")) == ("/saved/roads.gpkg|layername=roads", "ogr")


class _Heard:
    """A signal that calls what is connected to it."""

    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self, *values):
        for slot in list(self.slots):
            slot(*values)


@pytest.fixture
def heard(store, monkeypatch):
    """A layer on its copy whose saves are heard: ``commit(with edits or not)``."""
    monkeypatch.setattr(_Layer, "isModified", lambda self: getattr(self, "modified", False), raising=False)
    monkeypatch.setattr(stream_copy, "_SAVED", {})
    monkeypatch.setattr(stream_copy, "_HEARD", {})
    real = _Layer.__init__

    def with_signals(self, *args, **kwargs):
        real(self, *args, **kwargs)
        for signal in ("beforeCommitChanges", "afterCommitChanges") + stream_copy._WRITES:
            setattr(self, signal, _Heard())

    def commit(layer, edits=True):
        layer.modified = edits
        layer.beforeCommitChanges.emit(False)
        layer.modified = False
        layer.afterCommitChanges.emit()
    monkeypatch.setattr(_Layer, "__init__", with_signals)
    path = _copy_path()
    yield types.SimpleNamespace(path=path, commit=commit)
    _drop(path)


def test_edits_saved_in_the_copy_since_keep_it_on_the_map(heard):
    """2026-12-28: undone, the layer read its service again and what the user had just saved was no longer shown, not a
    word said."""
    layer, was, now = _copied(heard.path, CUT)
    heard.commit(layer, edits=False)  # the editing mode left without a change
    assert stream_copy.how_it_stands(layer, was, now) == "ready"
    heard.commit(layer)
    assert stream_copy.read_again(layer, was, now) == undo_report.SAVED
    assert layer.providerType() == "ogr" and layer.subsetString() == ""
    # From then on they are part of what a turn finds: the one that goes back undoes
    was, now = stream_copy.what_it_reads(layer), None
    stream_copy.leave_copy(layer)
    now = stream_copy.what_it_reads(layer)
    assert stream_copy.read_again(layer, was, now) == "done" and layer.providerType() == "ogr"


@pytest.mark.parametrize("signal", ["committedFeaturesAdded", "committedFeaturesRemoved", "committedGeometriesChanges",
                                    "committedAttributeValuesChanges", "committedAttributesAdded",
                                    "committedAttributesDeleted"])
def test_edits_saved_in_buffered_groups_are_heard_too(heard, signal):
    """The project saves its layers together there, and QGIS never says that the save of a layer starts: only what it
    writes, then that it ended."""
    layer, was, _now = _copied(heard.path, CUT)
    heard.commit(layer)  # in another mode: it does not make the next one count
    now = stream_copy.what_it_reads(layer)
    layer.afterCommitChanges.emit()  # the editing mode left without a change
    assert stream_copy.how_it_stands(layer, was, now) == "ready"
    getattr(layer, signal).emit(layer.id(), ["what was written"])
    layer.afterCommitChanges.emit()
    assert stream_copy.read_again(layer, was, now) == undo_report.SAVED and layer.providerType() == "ogr"


def test_edits_saved_before_the_turn_ended_go_with_it(heard):
    """What was saved before the state the turn left is part of it."""
    layer, was, _now = _copied(heard.path, CUT)
    heard.commit(layer)
    now = stream_copy.what_it_reads(layer)
    assert now["saved"] == 1 and stream_copy.read_again(layer, was, now) == "done"


def test_the_saves_are_heard_once_and_no_more_when_the_plugin_leaves(heard):
    layer, _was, _now = _copied(heard.path, CUT)
    stream_copy.switch_to_copy(layer, _record(heard.path, CUT))  # again: not twice
    twin = _Strict(layer.source(), "ogr", layer_id="twin")
    twin.setCustomProperty(rules.PROPERTY, _record(heard.path).to_json())
    other = _Strict(SERVICE, "wfs", layer_id="other")
    stream_copy._hear_layers([layer, twin, other, types.SimpleNamespace(id=lambda: "raster", customProperty=lambda key: "")])
    for one in (layer, twin, other):
        heard.commit(one)
    assert stream_copy._SAVED == {"lyr1": 1, "twin": 1}
    stream_copy.uninstall()
    heard.commit(layer)
    assert stream_copy._SAVED == {"lyr1": 1, "twin": 1} and stream_copy._HEARD == {}
