# -*- coding: utf-8 -*-
"""
2026-11-20: the layers of the project are read on the main thread for the worker of a task.

``capture_layer_facts`` reads the provider, the source, the id and the name of every layer of the project (and
of the layers a task is given) where it is called; ``detect_layer_provider_type`` and ``capability_for_layer``
then answer in a worker without calling the layer (QGIS 4.3 reports ``providerType()`` called from another
thread than the one the layer lives in).

Modules tested: infrastructure.utils.layer_facts, infrastructure.utils.layer_utils,
adapters.qgis.source_capability_probe
"""
import importlib.util
import sys
import threading
import types
from pathlib import Path

import pytest

from filtermate_core.domain import layer_facts as core_facts

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
_UTILS_DIR = ROOT / "infrastructure" / "utils"
_PKG = "fmtest_layer_facts_pkg"


def _load(name):
    """``infrastructure/utils/<name>.py`` in a package of its own (its relative imports of the plugin fall back)."""
    full = f"{_PKG}.{name}"
    if full in sys.modules:
        return sys.modules[full]
    if _PKG not in sys.modules:
        package = types.ModuleType(_PKG)
        package.__path__ = [str(_UTILS_DIR)]
        package.__package__ = _PKG
        sys.modules[_PKG] = package
    spec = importlib.util.spec_from_file_location(full, _UTILS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


def _probe():
    path = ROOT / "adapters" / "qgis" / "source_capability_probe.py"
    spec = importlib.util.spec_from_file_location("fm_test_layer_facts_probe", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Layer:
    """A layer that notes the thread of each read."""

    def __init__(self, layer_id, provider="ogr", source="/data/bdtopo.gpkg|layername=commune"):
        self.values = {"providerType": provider, "source": source, "id": layer_id, "name": layer_id.upper()}
        self.deleted = False
        self.reads = []

    def _read(self, what):
        self.reads.append((what, threading.current_thread() is threading.main_thread()))
        if self.deleted:
            raise RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
        return self.values[what]

    def providerType(self):
        return self._read("providerType")

    def source(self):
        return self._read("source")

    def id(self):
        return self._read("id")

    def name(self):
        return self._read("name")

    def read_off_the_main_thread(self):
        return [what for what, on_main in self.reads if not on_main]


def in_worker(function):
    outcome = {}

    def run():
        try:
            outcome["result"] = function()
        except BaseException as error:  # noqa: B902 - handed back to the test
            outcome["error"] = error

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    if "error" in outcome:
        raise outcome["error"]
    return outcome["result"]


@pytest.fixture
def facts(monkeypatch):
    module = _load("layer_facts")
    monkeypatch.setattr(module, "is_sip_deleted", lambda layer: layer.deleted)
    yield module
    with core_facts._LOCK:
        core_facts._SNAPSHOTS[:] = []


def _project(monkeypatch, layers):
    project = types.SimpleNamespace(mapLayers=lambda: {layer.values["id"]: layer for layer in layers})
    monkeypatch.setitem(sys.modules, "qgis.core",
                        types.SimpleNamespace(QgsProject=types.SimpleNamespace(instance=lambda: project)))


def test_the_project_and_the_layers_given_are_read_where_the_task_is_created(facts, monkeypatch):
    zones, pts, added = Layer("zones"), Layer("pts", "postgres", "dbname='gis' table=\"public\".\"pts\""), Layer("new")
    _project(monkeypatch, [zones, pts])
    snapshot = facts.capture_layer_facts([added, "an_id_of_a_removed_layer"])
    assert len(snapshot) == 3
    for layer in (zones, pts, added):
        assert layer.reads == [("providerType", True), ("source", True), ("id", True), ("name", True)]
    assert in_worker(lambda: [core_facts.provider_key_of(layer) for layer in (zones, pts, added)]) == [
        "ogr", "postgres", "ogr"]
    assert in_worker(lambda: (core_facts.id_of(pts), core_facts.name_of(pts))) == ("pts", "PTS")
    assert zones.read_off_the_main_thread() == pts.read_off_the_main_thread() == added.read_off_the_main_thread() == []


def test_a_task_starts_without_a_project(facts, monkeypatch):
    def no_project():
        raise RuntimeError("no project")

    monkeypatch.setitem(sys.modules, "qgis.core",
                        types.SimpleNamespace(QgsProject=types.SimpleNamespace(instance=no_project)))
    assert facts.capture_layer_facts() is None
    facts.release_layer_facts(None)  # finished() of such a task


def test_a_layer_removed_under_the_task_raises_as_before(facts, monkeypatch):
    pts = Layer("pts")
    _project(monkeypatch, [pts])
    snapshot = facts.capture_layer_facts()
    assert in_worker(lambda: core_facts.provider_key_of(pts)) == "ogr"
    pts.deleted = True  # what sip tells once QGIS deleted the layer
    with pytest.raises(RuntimeError):
        in_worker(lambda: core_facts.provider_key_of(pts))
    assert snapshot is not None


def test_released_in_finished_the_layers_answer_for_themselves(facts, monkeypatch):
    pts = Layer("pts")
    _project(monkeypatch, [pts])
    facts.release_layer_facts(facts.capture_layer_facts())
    assert in_worker(lambda: core_facts.facts_of(pts)) is None


@pytest.mark.parametrize("provider, source, expected", [
    ("ogr", "/data/bdtopo.gpkg|layername=commune", "spatialite"),
    ("ogr", "/data/communes.shp", "ogr"),
    ("ogr", "/vsicurl/https://example.org/communes.gpkg|layername=commune", "ogr"),
    ("postgres", "dbname='gis' table=\"public\".\"commune\" (geom)", "postgresql"),
    ("WFS", "url='https://example.org/wfs' typename='commune'", "ogr"),
    ("memory", "Polygon?crs=EPSG:2154", "memory"),
])
def test_the_backend_of_a_layer_is_told_in_a_worker_without_calling_it(facts, monkeypatch, provider, source,
                                                                         expected):
    layer_utils = _load("layer_utils")
    monkeypatch.setattr(layer_utils, "QGIS_AVAILABLE", True)
    monkeypatch.setattr(layer_utils, "QgsVectorLayer", Layer)
    layer = Layer("commune", provider, source)
    on_main = layer_utils.detect_layer_provider_type(layer)
    _project(monkeypatch, [layer])
    snapshot = facts.capture_layer_facts()
    assert in_worker(lambda: layer_utils.detect_layer_provider_type(layer)) == on_main == expected
    assert layer.read_off_the_main_thread() == []
    assert snapshot is not None


def test_the_capability_of_a_layer_is_told_in_a_worker_without_calling_it(facts, monkeypatch):
    probe = _probe()
    layer = Layer("commune", "WFS", "url='https://example.org/wfs' typename='commune'")
    _project(monkeypatch, [layer])
    snapshot = facts.capture_layer_facts()
    capability = in_worker(lambda: probe.capability_for_layer(layer))
    assert capability.is_remote_service
    assert in_worker(lambda: probe.is_remote_layer(layer)) is True
    assert layer.read_off_the_main_thread() == []
    assert probe.capability_for_layer(layer) is capability  # the main thread reads the layer: same classification
    assert snapshot is not None


class VectorLayer:
    def __init__(self, valid=True, provider="ogr", subset="", lives_in="the main one"):
        self.valid, self.provider, self.subset, self.lives_in = valid, provider, subset, lives_in

    def thread(self):
        return self.lives_in

    def isValid(self):
        return self.valid

    def providerType(self):
        return self.provider

    def subsetString(self):
        return self.subset


class FeatureSource:
    """Its first reading takes the variables of the project, for a memory layer with a subset."""

    def __init__(self, layer):
        self.layer, self.made_on = layer, threading.current_thread().name
        self.readings = []

    def getFeatures(self, _request):
        self.readings.append(threading.current_thread().name)
        return types.SimpleNamespace(close=lambda: self.readings.append("closed"))


@pytest.fixture
def reading(facts, monkeypatch):
    """QGIS 4.4: what makes a source of a layer notes its thread; the call to the main thread is run in another one."""
    core = types.SimpleNamespace(
        Qgis=types.SimpleNamespace(QGIS_VERSION_INT=40400), QgsVectorLayer=VectorLayer,
        QgsVectorLayerFeatureSource=FeatureSource)
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", types.SimpleNamespace(
        QThread=types.SimpleNamespace(currentThread=lambda: threading.current_thread().name)))
    monkeypatch.setattr(_load("layer_reading"), "_bare_request", lambda: "no attribute")

    def on_main_thread(function, *args):
        outcome = []
        thread = threading.Thread(target=lambda: outcome.append(function(*args)), name="the main one")
        thread.start()
        thread.join()
        return outcome[0]

    monkeypatch.setattr(facts, "on_main_thread", on_main_thread)
    held = []

    def hold_main_thread(timeout):
        held.append("held")
        return lambda: held.append("let go")

    monkeypatch.setattr(facts._main_thread(), "hold_main_thread", hold_main_thread)
    return types.SimpleNamespace(facts=facts, core=core, held=held)


def test_a_worker_reads_a_layer_from_a_source_the_main_thread_makes(reading):
    """2026-12-30: from QGIS 4.4 on, making it reads the variables of the project: QGIS crashed when a worker did."""
    layer = VectorLayer()
    assert core_facts._WORKER_SOURCE == [reading.facts._worker_source]  # layer_features goes there
    source = in_worker(lambda: core_facts.feature_source(layer))
    assert (source.layer, source.made_on, source.readings) == (layer, "the main one", [])
    assert core_facts.feature_source(layer) is layer  # the main thread
    broken, provider = VectorLayer(valid=False), object()
    assert in_worker(lambda: core_facts.feature_source(broken)) is broken  # it has no feature: as asked of the layer
    assert in_worker(lambda: core_facts.feature_source(provider)) is provider
    reading.core.Qgis.QGIS_VERSION_INT = 40205
    assert in_worker(lambda: core_facts.feature_source(layer)) is layer


def test_a_worker_makes_the_source_of_its_own_layer_as_the_main_thread_waits(reading):
    """2026-12-30: QGIS reports each call to a layer of the worker made on the main thread."""
    def read(valid):
        layer = VectorLayer(valid, provider="memory", subset='"pop" > 5', lives_in=threading.current_thread().name)
        return threading.current_thread().name, layer, core_facts.feature_source(layer)

    worker, _layer, source = in_worker(lambda: read(True))
    assert (source.made_on, source.readings, reading.held) == (worker, [worker, "closed"], ["held", "let go"])

    def broken(_layer):
        raise RuntimeError("no source")

    reading.core.QgsVectorLayerFeatureSource = broken
    with pytest.raises(RuntimeError, match="no source"):
        in_worker(lambda: read(True))
    assert reading.held == ["held", "let go"] * 2  # whatever happens


def test_the_variables_a_subset_is_evaluated_with_are_read_on_the_main_thread(reading):
    """2026-12-30: the first reading of a memory layer with a subset takes those of the project, in any QGIS."""
    source = in_worker(lambda: core_facts.feature_source(VectorLayer(provider="memory", subset='"pop" > 5')))
    assert source.readings == ["the main one", "closed"]
    for plain in (VectorLayer(provider="memory"), VectorLayer(subset='"pop" > 5')):
        assert in_worker(lambda: core_facts.feature_source(plain)).readings == []


def test_a_worker_whose_task_is_canceled_reads_nothing_itself(reading, monkeypatch):
    """The main thread, that canceled it, may be changing the project."""
    def no_answer(function, *args):
        raise TimeoutError("The main thread did not answer the worker of a task")

    monkeypatch.setattr(reading.facts, "on_main_thread", no_answer)
    with pytest.raises(TimeoutError):
        in_worker(lambda: core_facts.feature_source(VectorLayer()))

    def canceled():
        with core_facts.canceled_with(lambda: True):
            return core_facts.feature_source(VectorLayer(lives_in=threading.current_thread().name))

    with pytest.raises(TimeoutError):
        in_worker(canceled)
    assert reading.held == []
