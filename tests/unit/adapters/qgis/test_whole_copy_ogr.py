# -*- coding: utf-8 -*-
"""The copy without its filter the lists of EXPLORING read (``adapters/qgis/whole_layer.py``).

An OGR layer is opened again on its source without the filter, not cloned: while a clone lived, the layer of the
project could no longer count its features in a GeoPackage (``featureCount()`` -1 after each filter, bench of
20/12/2026). It is given what a list reads of the layer: its joins but the auxiliary storage, its virtual fields, its
aliases, its widgets and its display expression. The other providers are still cloned (PostgreSQL keeps its ids in a
clone only). QGIS is faked here; the real readings are in tests/qgis_headless/check_duo_options.py.
"""
import importlib.util
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_PATH = pathlib.Path(__file__).resolve().parents[4] / "adapters" / "qgis" / "whole_layer.py"


class Field:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name


class Fields:
    def __init__(self, names):
        self.names = list(names)

    def count(self):
        return len(self.names)

    def at(self, index):
        return Field(self.names[index])

    def indexOf(self, name):  # noqa: N802 - QGIS name
        return self.names.index(name) if name in self.names else -1


class Join:
    def __init__(self, layer_id):
        self.layer_id = layer_id

    def joinLayerId(self):  # noqa: N802 - QGIS name
        return self.layer_id


class Layer:
    """The layer of the project: a field of the source, a joined one, a virtual one; a join and the auxiliary one."""

    def __init__(self, provider="ogr"):
        self.provider, self.cloned = provider, False

    def providerType(self):  # noqa: N802 - QGIS name
        return self.provider

    def name(self):
        return "places"

    def source(self):
        return '/data/city.gpkg|layername=places|subset="stars" >= 13'

    def clone(self):
        self.cloned = True
        return Copy("cloned", '"stars" >= 13')

    def auxiliaryLayer(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(id=lambda: "auxiliary")

    def vectorJoins(self):  # noqa: N802 - QGIS name
        return [Join("quarters"), Join("auxiliary")]

    def fields(self):
        return Fields(["name", "quarters_name", "double_stars"])

    def expressionField(self, index):  # noqa: N802 - QGIS name
        return '"stars" * 2' if index == 2 else ""

    def attributeAlias(self, index):  # noqa: N802 - QGIS name
        return {0: "Nom", 1: "Quartier"}.get(index, "")

    def editorWidgetSetup(self, index):  # noqa: N802 - QGIS name
        return f"widget {index}"

    def displayExpression(self):  # noqa: N802 - QGIS name
        return '"name"'


class Copy:
    def __init__(self, uri, subset=""):
        self.uri, self.subset, self.joins, self.virtual = uri, subset, [], []
        self.aliases, self.widgets, self.shown = {}, {}, None
        self.names = ["name"]

    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset

    def setSubsetString(self, subset):  # noqa: N802 - QGIS name
        self.subset = subset

    def addJoin(self, join):  # noqa: N802 - QGIS name
        self.joins.append(join.joinLayerId())
        self.names.append("quarters_name")

    def addExpressionField(self, expression, field):  # noqa: N802 - QGIS name
        self.virtual.append((expression, field.name()))
        self.names.append(field.name())

    def fields(self):
        return Fields(self.names)

    def setFieldAlias(self, index, alias):  # noqa: N802 - QGIS name
        self.aliases[self.names[index]] = alias

    def setEditorWidgetSetup(self, index, setup):  # noqa: N802 - QGIS name
        self.widgets[self.names[index]] = setup

    def setDisplayExpression(self, expression):  # noqa: N802 - QGIS name
        self.shown = expression


class Registry:
    def decodeUri(self, provider, uri):  # noqa: N802 - QGIS name
        path, *rest = uri.split("|")
        return dict({"path": path}, **dict(part.split("=", 1) for part in rest))

    def encodeUri(self, provider, parts):  # noqa: N802 - QGIS name
        return "|".join([parts["path"]] + [f"{key}={value}" for key, value in parts.items() if key != "path"])


@pytest.fixture
def whole(monkeypatch):
    opened = []

    def vector_layer(uri, name, provider, options=None):
        opened.append((uri, name, provider))
        return Copy(uri)
    vector_layer.LayerOptions = lambda *args: args
    core = types.SimpleNamespace(QgsVectorLayer=vector_layer,
                                 QgsProviderRegistry=types.SimpleNamespace(instance=lambda: Registry()))
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    spec = importlib.util.spec_from_file_location("fm_whole_copy_ogr_test", _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.opened = opened
    return module


def test_an_ogr_layer_is_opened_again_without_its_filter_not_cloned(whole):
    layer = Layer()
    copy = whole.whole_copy(layer)
    assert not layer.cloned and whole.opened == [("/data/city.gpkg|layername=places", "places", "ogr")]
    assert copy.subsetString() == ""


def test_it_reads_what_the_layer_shows_but_the_auxiliary_storage(whole):
    copy = whole.whole_copy(Layer())
    assert copy.joins == ["quarters"]
    assert copy.virtual == [('"stars" * 2', "double_stars")]
    assert copy.aliases == {"name": "Nom", "quarters_name": "Quartier"}
    assert copy.widgets == {"name": "widget 0", "quarters_name": "widget 1", "double_stars": "widget 2"}
    assert copy.shown == '"name"'


@pytest.mark.parametrize("provider", ["postgres", "spatialite", "memory"])
def test_the_other_providers_are_cloned_and_their_filter_taken_off(whole, provider):
    layer = Layer(provider)
    copy = whole.whole_copy(layer)
    assert layer.cloned and whole.opened == [] and copy.subsetString() == ""


def test_a_provider_whose_ids_may_change_has_no_copy(whole):
    assert whole.whole_copy(Layer("wfs")) is None
