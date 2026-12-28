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


class Memory(Layer):
    """A memory layer, and the threads that ask it for its features. A copy shows those it was handed over."""

    def __init__(self, layer_id, subset="", crs="EPSG:2154", fields=("id",), refuses=False):
        super().__init__(layer_id, "memory", "Point?crs=EPSG:2154&uid={a}")
        self.subset, self.handed_over_to, self.from_layer = subset, [], None
        self._crs, self._fields, self.refuses, self.edited = crs, list(fields), refuses, False

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset

    def setSubsetString(self, subset):  # noqa: N802 - QGIS name
        self.subset = "" if self.refuses else subset
        return not self.refuses

    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def isEditable(self):  # noqa: N802 - QGIS name
        return self.edited

    def crs(self):
        return self._crs

    def setCrs(self, crs):  # noqa: N802 - QGIS name
        self._crs = crs

    def fields(self):
        return types.SimpleNamespace(names=lambda: self._fields)

    def dataProvider(self):  # noqa: N802 - QGIS name
        self.handed_over_to.append(threading.current_thread() is threading.main_thread())
        return types.SimpleNamespace(handlePostCloneOperations=lambda source: setattr(self, "from_layer", source.of), of=self)


@pytest.fixture
def copied(facts, monkeypatch):
    """``(source_refusal.py, a project of these layers, the copies made)`` with the snapshot that makes them."""
    package = "fm_test_unfiltered"
    for name in (package, f"{package}.infrastructure", f"{package}.infrastructure.utils", f"{package}.adapters",
                 f"{package}.adapters.backends"):
        module = types.ModuleType(name)
        module.__path__ = []
        monkeypatch.setitem(sys.modules, name, module)
    spec = importlib.util.spec_from_file_location(
        f"{package}.adapters.backends.source_refusal", ROOT / "adapters" / "backends" / "source_refusal.py")
    refusal = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, refusal)
    spec.loader.exec_module(refusal)
    monkeypatch.setattr(refusal, "unfiltered_of", core_facts.unfiltered_of, raising=False)
    monkeypatch.setitem(sys.modules, f"{package}.infrastructure.utils.validation_utils",
                        types.SimpleNamespace(is_sip_deleted=lambda _layer: False))
    namespace = {"__package__": f"{package}.infrastructure.utils", "__name__": f"{package}.infrastructure.utils.layer_facts"}
    source = (ROOT / "infrastructure" / "utils" / "layer_facts.py").read_text(encoding="utf-8")
    exec(compile(source, "layer_facts.py", "exec"), namespace)
    copies, layers = [], []

    def second_layer(source, name, _provider):
        copies.append(Memory(name))
        copies[-1].values["source"] = source
        return copies[-1]

    project = types.SimpleNamespace(mapLayers=lambda: {layer.values["id"]: layer for layer in layers})
    monkeypatch.setitem(sys.modules, "qgis.core", types.SimpleNamespace(
        QgsProject=types.SimpleNamespace(instance=lambda: project), QgsVectorLayer=second_layer,
        Qgis=types.SimpleNamespace(versionInt=lambda: 34415), QgsFeatureSource=types.SimpleNamespace(
            SpatialIndexPresence=types.SimpleNamespace(SpatialIndexPresent=2))))
    return refusal, layers, copies, namespace["capture_layer_facts"]


@pytest.mark.parametrize("version, indexed, copied_there", [(34415, True, True), (40400, True, False), (40400, False, True)])
def test_a_copy_that_would_make_its_index_is_not_made(copied, monkeypatch, version, indexed, copied_there):
    """2026-12-28: 1.3 s for 300,000 points in QGIS 4.4, on the main thread, at each Filter."""
    refusal, layers, copies, capture_layer_facts = copied
    shops = Memory("shops", '"id" > 3')
    shops.hasSpatialIndex = lambda: 2 if indexed else 1
    layers.append(shops)
    monkeypatch.setattr(sys.modules["qgis.core"], "Qgis", types.SimpleNamespace(versionInt=lambda: version))
    snapshot = capture_layer_facts(unfiltered=["shops"])
    assert snapshot is not None and bool(copies) is copied_there
    assert (in_worker(lambda: refusal.own_reading(shops)) is shops) is not copied_there


def test_the_features_of_a_memory_layer_are_handed_over_where_the_task_is_created(copied):
    """2026-12-27: the worker took them from the layer while the main thread could be writing in them (edits saved)."""
    refusal, layers, copies, capture_layer_facts = copied
    filtered, stored = Memory("shops", '"id" > 3'), Layer("zones")
    layers += [filtered, stored]
    snapshot = capture_layer_facts(unfiltered=["shops"])
    held, = copies  # of the layer that a worker cannot open again
    assert filtered.handed_over_to == [True] and held.from_layer is filtered
    copy = in_worker(lambda: refusal.memory_copy(filtered))
    assert copy is copies[1] and copy is not held and copy.from_layer is held
    assert filtered.handed_over_to == [True]  # not asked by the worker
    assert held.handed_over_to == [True, False]  # the copy of the task was: nobody edits it
    snapshot.release()
    in_worker(lambda: refusal.memory_copy(filtered))
    assert filtered.handed_over_to == [True, False]  # a layer no task read: as before


def test_only_the_layers_a_filter_reads_are_copied_and_once(copied):
    _refusal, layers, copies, capture_layer_facts = copied
    layers += [Memory("shops"), Memory("zones")]
    capture_layer_facts()
    assert copies == []
    snapshot = capture_layer_facts(layers[:1], unfiltered=["shops"])  # given, as the source layer is, and of the project
    assert [copy.from_layer for copy in copies] == layers[:1] and len(snapshot) == 2


@pytest.mark.parametrize("subset", ["", '"id" > 3'])
def test_a_layer_read_whole_or_through_its_filter_is_not_read_where_it_is_edited(copied, subset):
    """2026-12-28: the source layer and a target read within its filter were still read in the layer of the project."""
    refusal, layers, copies, capture_layer_facts = copied
    shops = Memory("shops", subset)
    layers.append(shops)
    snapshot = capture_layer_facts(unfiltered=["shops"])
    shops.handed_over_to.clear()
    read = in_worker(lambda: refusal.own_reading(shops))
    assert read is copies[1] and read.subset == subset and read.from_layer is copies[0]
    assert shops.handed_over_to == [] and copies[0].subset == ""  # that of the task shows all: another may read it
    assert snapshot is not None and refusal.own_reading(shops) is shops  # the main thread reads the layer


def test_the_copy_is_in_the_projection_the_user_gave_the_layer(copied):
    """2026-12-28: the source of a memory layer keeps the one it was made in."""
    refusal, layers, copies, capture_layer_facts = copied
    shops = Memory("shops", crs="EPSG:3857")
    layers.append(shops)
    snapshot = capture_layer_facts(unfiltered=["shops"])
    assert snapshot is not None and in_worker(lambda: refusal.own_reading(shops)).crs() == copies[0].crs() == "EPSG:3857"


@pytest.mark.parametrize("change", ["edited", "a joined field", "a filter refused", "not read by the task", "a file"])
def test_what_only_the_layer_has_is_read_in_it(copied, change):
    refusal, layers, copies, capture_layer_facts = copied
    shops = Memory("shops", '"id" > 3', fields=("id", "of_the_join") if change == "a joined field" else ("id",))
    shops.edited = change == "edited"
    if change == "a file":
        shops.values["providerType"] = "ogr"
    if change != "not read by the task":
        layers.append(shops)
    snapshot = capture_layer_facts(unfiltered=["shops"])
    if change == "a filter refused":
        second = sys.modules["qgis.core"].QgsVectorLayer
        sys.modules["qgis.core"].QgsVectorLayer = lambda *args: setattr(second(*args), "refuses", True) or copies[-1]
    assert in_worker(lambda: refusal.own_reading(shops)) is shops and snapshot is not None
