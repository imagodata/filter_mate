"""The agent keeps creating "cross" rows: they come out as spatial filters."""
import importlib
from pathlib import Path
import sys
import types
from unittest.mock import MagicMock

import pytest

from core.modules import model

pytestmark = pytest.mark.unit


class FakeField:
    def __init__(self, name, type_name="Integer"):
        self._name, self._type = name, type_name

    def name(self):
        return self._name

    def typeName(self):
        return self._type

    def isNumeric(self):
        return self._type == "Integer"


class FakeFields(list):
    def lookupField(self, name):
        return next((n for n, field in enumerate(self) if field.name().lower() == name.lower()), -1)

    def at(self, index):
        return self[index]


class FakeLayer:
    def __init__(self, layer_id, name, fields=()):
        self._id, self._name, self._fields = layer_id, name, FakeFields(fields)

    def id(self):
        return self._id

    def name(self):
        return self._name

    def fields(self):
        return self._fields


ZONES = FakeLayer("zones", "Zones", [FakeField("id"), FakeField("Name", "String")])
CABLES = FakeLayer("cables", "Cables", [FakeField("gid")])


@pytest.fixture
def rows(monkeypatch):
    root = Path(__file__).resolve().parents[4]
    name = "fm_rows_test"
    for suffix in ("", ".adapters", ".adapters.modules", ".adapters.agent", ".adapters.qgis", ".core", ".core.modules"):
        package = types.ModuleType(name + suffix)
        package.__path__ = [str(root.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(root)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    for real in ("core.modules.model", "core.modules.kinds", "core.modules.cross", "core.modules.errors"):
        monkeypatch.setitem(sys.modules, f"{name}.{real}", importlib.import_module(real))
    layers = {layer.id(): layer for layer in (ZONES, CABLES)}
    stubs = {".adapters.agent.agent_widgets": types.SimpleNamespace(
                 _plain=lambda value: value, quote_field=lambda field: '"' + field + '"', quote_value=repr),
             ".adapters.modules.store": types.SimpleNamespace(
                 layer_of=lambda row, project=None: layers.get(row["layer_id"]) or next(
                     (layer for layer in layers.values() if layer.name() == row["layer_name"]), None)),
             ".adapters.qgis.source_capability_probe": types.SimpleNamespace(
                 stable_key_for_layer=lambda layer: types.SimpleNamespace(is_field=True, name="id"))}
    for suffix, stub in stubs.items():
        monkeypatch.setitem(sys.modules, name + suffix, stub)
    module = importlib.import_module(name + ".adapters.modules.rows")
    monkeypatch.setattr(module, "QgsExpression", lambda text: types.SimpleNamespace(hasParserError=lambda: False))
    return module


def test_create_row_cross_makes_a_spatial_row(rows):
    modules = [model.make_module([], "Zones")]
    row = rows.create_row(modules, "m1", "cross", layer="zones", display="Name", targets=["Cables"],
                          centroid_targets=["Cables"], project=MagicMock())
    assert row["kind"] == "spatial" and row["mode"] == "multiple_selection"
    assert row["key"] == "id" and row["expression"] == '"Name"' and row["chosen"] == []
    assert row["targets"] == [dict(layer_id="cables", layer_name="Cables", centroid=True)]
    assert row["settings"]["geometric_predicates"] == ["Intersect"] and row["filter_source"] is True
    assert row["id"] == "m1.w1" and row["layer_id"] == "zones"
