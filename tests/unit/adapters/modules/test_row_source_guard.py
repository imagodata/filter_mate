"""A web source is refused before a panel widget can read its fields or feature values (audit W8)."""
import copy
import importlib
from pathlib import Path
import sys
import types
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[4]
PKG = "fm_widget_source_guard_test"
pytestmark = pytest.mark.unit

SOURCES = [
    ("WFS", "url='https://example.org/wfs' typename='zones'"),
    ("OAPIF", "url='https://example.org/collections/zones'"),
    ("arcgisfeatureserver", "url='https://example.org/FeatureServer/0'"),
    ("ogr", "WFS:https://example.org/wfs|layername=zones"),
    ("ogr", "OAPIF:https://example.org/collections/zones"),
]


class Fields(list):
    def lookupField(self, name):  # noqa: N802 - QGIS
        return next((index for index, field in enumerate(self) if field.name() == name), -1)

    def at(self, index):
        return self[index]


class Layer:
    def __init__(self, layer_id, name, provider="memory", uri="Point", unreadable=False):
        self._id, self._name = layer_id, name
        self.provider, self.uri = provider, uri
        definitions = [types.SimpleNamespace(name=lambda name=name: name, isNumeric=lambda: True,
                                             typeName=lambda: "integer") for name in ("id", "n")]
        fields = Fields(definitions)
        self.fields = Mock(side_effect=AssertionError("remote fields were read")) if unreadable else Mock(return_value=fields)
        self.minimumValue, self.maximumValue = Mock(return_value=1), Mock(return_value=10)
        self.uniqueValues = Mock(return_value=[1, 2, 10])
        self.getFeatures = Mock(side_effect=AssertionError("the source was scanned"))

    def providerType(self):  # noqa: N802 - QGIS
        return self.provider

    def id(self):
        return self._id

    def name(self):
        return self._name

    def isValid(self):  # noqa: N802 - QGIS
        return True

    def source(self):
        return self.uri


@pytest.fixture
def env(monkeypatch):
    for suffix in ("", ".core", ".adapters", ".adapters.modules", ".adapters.agent", ".adapters.qgis", ".adapters.public_api"):
        package = types.ModuleType(PKG + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    for name in list(sys.modules):
        if name.startswith(PKG + ".") and name.count(".") > 2:
            monkeypatch.delitem(sys.modules, name)
    # The refusal's copy hint needs no copy or settings I/O. The classifier and refusal themselves are real.
    stream = types.ModuleType(PKG + ".adapters.qgis.stream_copy")
    stream.can_copy = lambda layer: True
    stream.copy_limits = lambda: types.SimpleNamespace(chat_max_features=50_000)
    monkeypatch.setitem(sys.modules, stream.__name__, stream)
    rows = importlib.import_module(PKG + ".adapters.modules.rows")
    store = importlib.import_module(PKG + ".adapters.modules.store")
    introspection = importlib.import_module(PKG + ".adapters.public_api.introspection")
    monkeypatch.setattr(store, "QgsVectorLayer", Layer)
    monkeypatch.setattr(introspection, "layer_kind", lambda layer: introspection.LayerKind.VECTOR)
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    monkeypatch.setattr(probe, "stable_key_for_layer", lambda layer: types.SimpleNamespace(is_field=True, name="id"))
    monkeypatch.setattr(rows, "quote_field", lambda field: '"' + field + '"')
    monkeypatch.setattr(rows, "QgsExpression", lambda text: types.SimpleNamespace(hasParserError=lambda: False))
    source, target = Layer("local", "Local"), Layer("target", "Target")
    layers = {source.id(): source, target.id(): target}
    project = types.SimpleNamespace(layers=layers, mapLayer=layers.get, entries={}, writes=0,
                                    mapLayersByName=lambda name: [layer for layer in layers.values() if layer.name() == name])
    panel = rows.model.make_module([], "Zones")
    return types.SimpleNamespace(rows=rows, project=project, source=source, target=target, modules=[panel])


@pytest.mark.parametrize("provider, uri", SOURCES)
@pytest.mark.parametrize("kind", ["range", "values", "stat", "chart", "summary", "cross", "spatial"])
def test_remote_sources_are_refused_before_any_field_or_value_read(env, provider, uri, kind):
    source = Layer("remote", "Remote", provider, uri, unreadable=True)
    env.project.layers[source.id()] = source
    before = copy.deepcopy(env.modules)
    with pytest.raises(env.rows.WidgetError, match="web service"):
        env.rows.create_row(env.modules, "m1", kind, layer=source.id(), field="n", display="id",
                            targets=[env.target.id()], project=env.project)
    source.fields.assert_not_called()
    source.minimumValue.assert_not_called()
    source.maximumValue.assert_not_called()
    source.uniqueValues.assert_not_called()
    source.getFeatures.assert_not_called()
    assert env.modules == before and not env.project.entries and not env.project.writes


@pytest.mark.parametrize("provider, uri", [
    ("memory", "Point"), ("ogr", "/data/zones.gpkg"), ("postgres", "dbname='gis' table=zones"),
])
@pytest.mark.parametrize("kind", ["range", "values", "stat", "chart", "summary", "spatial"])
def test_local_widgets_keep_their_creation_path(env, provider, uri, kind):
    source = Layer("source", "Source", provider, uri)
    env.project.layers[source.id()] = source
    row = env.rows.create_row(env.modules, "m1", kind, layer=source.id(), field="n", project=env.project,
                              targets=[env.target.id()])
    assert row["kind"] == kind and row["field"] == "n" and row["layer_id"] == source.id()
    assert env.modules[0]["rows"] == []  # the factory constructs, its caller commits


@pytest.mark.parametrize("kind", ["cross", "spatial"])
def test_remote_layers_remain_valid_spatial_targets(env, kind):
    remote = Layer("remote", "Remote target", *SOURCES[0], unreadable=True)
    env.project.layers[remote.id()] = remote
    row = env.rows.create_row(env.modules, "m1", kind, layer=env.source.id(), field="n", display="id",
                              targets=[remote.id()], project=env.project)
    assert row["targets"] == [{"layer_id": remote.id(), "layer_name": remote.name(), "centroid": False}]
    remote.fields.assert_not_called()
    remote.getFeatures.assert_not_called()
