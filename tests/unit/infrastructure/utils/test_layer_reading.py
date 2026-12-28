# -*- coding: utf-8 -*-
"""
2026-12-21: what the task that registers the layers reads of them, on the main thread, for its worker.

The reading answers under the names of the accessors of the layer, and never asks the layer again: QGIS 4.5 crashed in
``displayExpression()`` called from the worker. The real layers are in
``tests/qgis_headless/check_layer_registration_threads.py``.
"""
import importlib
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
_PKG = "fmtest_layer_reading_pkg"


def _package(name, path=None):
    module = types.ModuleType(name)
    module.__path__ = [str(path)] if path else []
    sys.modules[name] = module
    return module


# The two real modules in a package of their own (infrastructure/utils/__init__.py brings the whole plugin)
_package(_PKG, ROOT)
_package(f"{_PKG}.infrastructure", ROOT / "infrastructure")
_package(f"{_PKG}.infrastructure.utils", ROOT / "infrastructure" / "utils")
_package(f"{_PKG}.adapters")
_package(f"{_PKG}.adapters.qgis")
_QUERY = _package(f"{_PKG}.adapters.qgis.async_query")
layer_utils = importlib.import_module(f"{_PKG}.infrastructure.utils.layer_utils")
layer_reading = importlib.import_module(f"{_PKG}.infrastructure.utils.layer_reading")
LayerReading, capture_layer_readings = layer_reading.LayerReading, layer_reading.capture_layer_readings


class _Setup:
    def __init__(self, kind="TextEdit", config=None):
        self._kind, self._config = kind, config or {}

    def type(self):
        return self._kind

    def config(self):
        return self._config


class _Fields(list):
    def count(self):
        return len(self)

    def at(self, index):
        return self[index]

    def indexOf(self, name):
        return next((index for index, field in enumerate(self) if field.name() == name), -1)


def _field(name, setup=None):
    return types.SimpleNamespace(name=lambda: name, editorWidgetSetup=lambda: setup or _Setup())


class _Layer:
    """A vector layer that refuses to be read once ``closed``: the worker has begun."""

    def __init__(self, layer_id="towns_1", fields=(), valid=True, provider=True):
        self.closed = False
        geometry = types.SimpleNamespace(dataSourceUri=lambda: "uri", geometryColumnName=lambda: "geom",
                                         storageType=lambda: "GPKG")
        self._answers = {
            "id": layer_id, "name": "towns", "providerType": "ogr", "source": "/data/towns.gpkg", "isValid": valid,
            "crs": "CRS", "isSpatial": True, "geometryType": 0, "subsetString": '"a" = 1', "displayExpression": '"nom"',
            "fields": _Fields(fields), "primaryKeyAttributes": [0], "vectorJoins": [],
            "dataProvider": geometry if provider else None}

    def __getattr__(self, name):
        if name.startswith("_") or name not in self._answers:
            raise AttributeError(name)

        def answer():
            if self.closed:
                raise AssertionError(f"{name}() of the layer called after the task was created")
            return self._answers[name]
        return answer


@pytest.fixture(autouse=True)
def source(monkeypatch):
    """The feature source of QGIS and what async_query says of the virtual fields that read the project."""
    made = MagicMock(name="QgsVectorLayerFeatureSource")
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsVectorLayerFeatureSource", made, raising=False)
    monkeypatch.setattr(_QUERY, "unsafe_virtual_fields", lambda layer: {"computed"}, raising=False)
    monkeypatch.setattr(_QUERY, "request_reads_fields", lambda request, names, fields: bool(names & set(request)),
                        raising=False)
    return made


def _read(layer, monkeypatch, project_layers=()):
    monkeypatch.setattr(layer_utils, "is_value_relation_layer_available",
                        lambda layer_id, name=None: layer_id in project_layers)
    return LayerReading(layer)


def test_the_features_come_from_the_independent_source(monkeypatch, source):
    layer = _Layer(fields=[_field("nom"), _field("computed")])
    reading = _read(layer, monkeypatch)
    source.assert_called_once_with(layer)
    layer.closed = True
    assert reading.getFeatures(["nom"]) is source.return_value.getFeatures.return_value
    assert (reading.dataProvider().dataSourceUri(), reading.dataProvider().geometryColumnName()) == ("uri", "geom")
    assert reading.dataProvider().storageType() == "GPKG"  # 2026-12-27: what the key of a file is read by
    with pytest.raises(RuntimeError):  # its expression reads the project: not for a worker
        reading.getFeatures(["computed"])


def test_a_virtual_layer_gives_no_feature_to_the_worker(monkeypatch, source):
    """Its query reads the layers of the project, in the thread that asks."""
    layer = _Layer(fields=[_field("nom")])
    layer._answers["providerType"] = "virtual"
    reading = _read(layer, monkeypatch)
    source.assert_not_called()
    with pytest.raises(RuntimeError):
        reading.getFeatures(["nom"])


def test_a_layer_with_joins_gives_the_features_of_its_provider(monkeypatch, source):
    """The feature source of the layer would read the joined tables on the main thread."""
    layer = _Layer(fields=[_field("nom"), _field("joined_nom")])
    provider = layer._answers["dataProvider"]
    monkeypatch.setattr(_Fields, "OriginProvider", 1, raising=False)
    monkeypatch.setattr(_Fields, "fieldOrigin", lambda self, index: 1 if index == 0 else 2, raising=False)
    provider.featureSource = MagicMock()
    layer._answers["vectorJoins"] = ["a join"]
    reading = _read(layer, monkeypatch)
    source.assert_not_called()
    assert reading.getFeatures(["nom"]) is provider.featureSource.return_value.getFeatures.return_value
    with pytest.raises(RuntimeError):
        reading.getFeatures(["joined_nom"])
    reading.release()
    with pytest.raises(RuntimeError):
        reading.getFeatures(["nom"])


def test_a_layer_without_provider_is_read_without_asking_for_its_features(monkeypatch, source):
    layer = _Layer(valid=False, provider=False, fields=[_field("nom")])
    reading = _read(layer, monkeypatch)
    layer.closed = True
    assert (reading.id(), reading.name(), reading.providerType(), reading.source()) \
        == ("towns_1", "towns", "ogr", "/data/towns.gpkg")
    assert (reading.isValid(), reading.crs(), reading.sourceCrs(), reading.isSpatial(), reading.geometryType()) \
        == (False, "CRS", "CRS", True, 0)
    assert (reading.subsetString(), reading.displayExpression()) == ('"a" = 1', '"nom"')
    assert reading.primaryKeyAttributes() == [0]
    assert [field.name() for field in reading.fields()] == ["nom"] and reading.dataProvider() is None
    source.assert_not_called()  # a crash of QGIS on a layer without provider
    with pytest.raises(RuntimeError):
        reading.getFeatures([])


def test_the_related_layers_are_looked_for_when_the_layer_is_read(monkeypatch):
    def relation(target):
        return _Setup("ValueRelation", {"Layer": target, "LayerName": "states", "Key": "code", "Value": "libelle"})
    layer = _Layer(fields=[_field("state", relation("states_1")), _field("lost", relation("gone"))])
    reading = _read(layer, monkeypatch, project_layers={"states_1"})
    layer.closed = True
    monkeypatch.setattr(layer_utils, "is_value_relation_layer_available", MagicMock(side_effect=AssertionError))
    monkeypatch.setattr(layer_utils, "QGIS_AVAILABLE", True)
    assert layer_utils.get_value_relation_info(reading, "state")["layer_available"] is True
    assert layer_utils.get_value_relation_info(reading, "lost", check_layer_availability=True) is None


def test_only_the_layers_to_register_are_read(monkeypatch):
    monkeypatch.setattr(layer_reading, "is_sip_deleted", lambda layer: getattr(layer, "gone", False))
    monkeypatch.setattr(layer_reading, "LayerReading", lambda layer: ("read", layer.id()))
    new, known, deleted = (types.SimpleNamespace(id=lambda name=name: name) for name in ("new", "known", "deleted"))
    deleted.gone = True
    broken = types.SimpleNamespace(id=MagicMock(side_effect=RuntimeError("wrapped C/C++ object has been deleted")))
    given = [new, known, deleted, broken, "an_id", None]
    assert capture_layer_readings(given, {"known": {}}) == {"new": ("read", "new")}


def test_the_backend_is_told_from_a_reading(monkeypatch):
    reading = _read(_Layer(valid=False, provider=False), monkeypatch)
    monkeypatch.setattr(layer_utils, "QGIS_AVAILABLE", True)
    monkeypatch.setattr(layer_utils, "QgsVectorLayer", type("QgsVectorLayer", (), {}))
    assert layer_utils.detect_layer_provider_type(reading) == "spatialite"  # a GeoPackage
