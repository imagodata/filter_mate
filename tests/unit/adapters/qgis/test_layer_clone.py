# -*- coding: utf-8 -*-
"""The clone of a temporary layer with a spatial index finds its features (2026-12-17).

Up to QGIS 3.44 ``clone()`` of a memory layer made with ``index=yes`` counts its features and finds none in a
rectangle: Compare and the copy of a layer by the agent drew nothing.
"""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

PATH = Path(__file__).resolve().parents[4] / "adapters" / "qgis" / "layer_clone.py"
INDEXED = "Polygon?crs=EPSG:2154&field=id:integer&index=yes&uid={1}"
BARE = "Polygon?crs=EPSG:2154&field=id:integer&uid={1}"


def _module():
    spec = importlib.util.spec_from_file_location("layer_clone_under_test", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Request:
    def __init__(self):
        self.box = None

    def setNoAttributes(self):  # noqa: N802 - QGIS
        return self

    def setLimit(self, _count):  # noqa: N802 - QGIS
        return self

    def setFilterRect(self, box):  # noqa: N802 - QGIS
        self.box = box
        return self


class _Box:
    def grow(self, _by):
        pass


class _Feature:
    def __init__(self, empty=False):
        self.empty = empty

    def hasGeometry(self):  # noqa: N802 - QGIS
        return not self.empty

    def geometry(self):
        return types.SimpleNamespace(isEmpty=lambda: self.empty, boundingBox=_Box)


class _Layer:
    """A memory layer: ``fills`` says whether QGIS fills the index of a copy (after 3.44)."""

    def __init__(self, source, features, provider="memory", fills=False, subset=""):
        self._source, self._features, self._provider = source, features, provider
        self._fills, self._subset = fills, subset
        self.calls = []

    def clone(self):
        return _Layer(self._source, self._features, self._provider, self._fills, self._subset)

    def name(self):
        return "layer"

    def source(self):
        return self._source

    def providerType(self):  # noqa: N802 - QGIS
        return self._provider

    def subsetString(self):  # noqa: N802 - QGIS
        return self._subset

    def setSubsetString(self, text):  # noqa: N802 - QGIS
        self.calls.append(("subset", text))
        self._subset = text
        return True

    def setDataSource(self, source, _name, _provider):  # noqa: N802 - QGIS
        self.calls.append(("source", source))
        self._source, self._features, self._subset = source, [], ""

    def dataProvider(self):  # noqa: N802 - QGIS
        return types.SimpleNamespace(layer=self, handlePostCloneOperations=self._take)

    def _take(self, provider):
        self.calls.append(("features", None))
        self._features = provider.layer._features

    def updateExtents(self):  # noqa: N802 - QGIS
        self.calls.append(("extent", None))

    def getFeatures(self, request):  # noqa: N802 - QGIS
        if request.box is not None and "index=yes" in self._source and not self._fills:
            return iter(())
        return iter(self._features)


@pytest.fixture(autouse=True)
def _qgis(monkeypatch):
    core = types.ModuleType("qgis.core")
    core.QgsFeatureRequest = _Request
    monkeypatch.setitem(sys.modules, "qgis", types.ModuleType("qgis"))
    monkeypatch.setitem(sys.modules, "qgis.core", core)


@pytest.mark.parametrize("source, bare", [
    (INDEXED, BARE),
    ("Point?index=yes", "Point?"),
    ("Point?crs=EPSG:2154&index=yes", "Point?crs=EPSG:2154&"),
    ("Point?index=yes&crs=EPSG:2154", "Point?crs=EPSG:2154"),
    ("Point?field=index=yes_no:string", "Point?field=index=yes_no:string"),
    (BARE, BARE),
    ("", ""),
])
def test_the_index_is_taken_out_of_the_source(source, bare):
    assert _module().without_index(source) == bare


def test_an_empty_index_is_replaced_by_none_and_the_filter_comes_back():
    layer = _Layer(INDEXED, [_Feature(empty=True), _Feature()], subset='"id" < 2')
    clone = _module().clone_layer(layer)
    assert clone.source() == BARE
    assert clone.subsetString() == '"id" < 2'
    assert [name for name, _value in clone.calls] == ["source", "features", "subset", "extent"]
    assert list(clone.getFeatures(_Request().setFilterRect(_Box())))
    assert layer.source() == INDEXED and layer.calls == []  # the layer itself is left alone


@pytest.mark.parametrize("layer", [
    _Layer(INDEXED, [_Feature()], fills=True),
    _Layer(BARE, [_Feature()]),
    _Layer("/data/index=yes/a.gpkg", [_Feature()], provider="ogr"),
])
def test_a_clone_that_finds_its_features_is_left_as_qgis_made_it(layer):
    clone = _module().clone_layer(layer)
    assert clone.calls == [] and clone.source() == layer.source()


def test_no_clone_stays_no_clone():
    layer = _Layer(INDEXED, [])
    layer.clone = lambda: None
    assert _module().clone_layer(layer) is None
