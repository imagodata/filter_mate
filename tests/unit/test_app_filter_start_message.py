# -*- coding: utf-8 -*-
"""The message of a filter that starts names the backend of the PostgreSQL layers it filters.

« OGR (fallback) » was read on the source layer alone. PostgreSQL targets filtered from a GeoPackage were announced
as filtered by OGR: ``postgresql_connection_available`` of the GeoPackage is False, it is not a PostgreSQL layer
(2026-12-21, after the name of the backend was corrected in the registration of the layers). The method is extracted
from filter_mate_app.py with ast, the plugin module itself is never imported.
"""
import ast
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_APP = Path(__file__).resolve().parents[2] / "filter_mate_app.py"


def _layer(layer_id):
    return types.SimpleNamespace(id=lambda: layer_id)


def _props(layer_id, provider, available):
    """What is registered for a layer, as far as the message reads it."""
    return {"layer_id": layer_id, "layer_provider_type": provider, "postgresql_connection_available": available}


@pytest.fixture
def message():
    """message(source, targets=(), forced=None) -> (backend, number of layers, said as a fallback)."""
    tree = ast.parse(_APP.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateApp")
    method = next(node for node in cls.body
                  if isinstance(node, ast.FunctionDef) and node.name == "_show_filter_start_message")
    said = []

    def show_backend_info(provider_type, layer_count=1, operation='filter', is_fallback=False):
        said.append((provider_type, layer_count, is_fallback))

    namespace = {"show_backend_info": show_backend_info}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(_APP), "exec"), namespace)

    def say(source, targets=(), forced=None):
        app = types.SimpleNamespace(dockwidget=types.SimpleNamespace(forced_backends=forced or {}))
        namespace["_show_filter_start_message"](
            app, "filter", {"infos": source}, list(targets), [_layer(props["layer_id"]) for props in targets],
            _layer(source["layer_id"]))
        assert len(said) == 1
        return said[0]

    return say


class TestPostgresqlLayersOfAFilter:

    def test_a_postgresql_layer_filtered_alone(self, message):
        assert message(_props("cables", "postgresql", True)) == ("postgresql", 1, False)

    def test_postgresql_targets_filtered_from_a_geopackage(self, message):
        zones = _props("zones", "ogr", False)
        targets = [_props("cables", "postgresql", True), _props("boites", "postgresql", True)]
        assert message(zones, targets) == ("postgresql", 3, False)

    @pytest.mark.parametrize("kind", ["spatialite", "memory", "raster", "pointcloud"])
    def test_postgresql_targets_filtered_from_any_layer_that_is_not_one(self, message, kind):
        assert message(_props("source", kind, False), [_props("cables", "postgresql", True)]) == (
            "postgresql", 2, False)

    def test_a_postgresql_source_with_targets_of_postgresql(self, message):
        assert message(_props("zones", "postgresql", True), [_props("cables", "postgresql", True)]) == (
            "postgresql", 2, False)

    def test_a_source_without_the_value_at_all(self, message):
        source = {"layer_id": "zones", "layer_provider_type": "ogr"}
        assert message(source, [_props("cables", "postgresql", True)]) == ("postgresql", 2, False)


class TestAPostgresqlLayerThatPostgresqlDoesNotFilter:
    """The value False on a PostgreSQL layer itself is still said: it is the only case the message is about."""

    def test_the_source(self, message):
        assert message(_props("cables", "postgresql", False)) == ("postgresql", 1, True)

    def test_one_of_the_targets(self, message):
        targets = [_props("cables", "postgresql", True), _props("boites", "postgresql", False)]
        assert message(_props("zones", "ogr", False), targets) == ("postgresql", 3, True)

    def test_a_postgresql_source_whose_targets_are_right(self, message):
        assert message(_props("zones", "postgresql", False), [_props("cables", "postgresql", True)]) == (
            "postgresql", 2, True)


class TestTheOtherBackends:

    def test_layers_forced_to_ogr_are_said_so(self, message):
        forced = {"zones": "ogr", "cables": "ogr"}
        assert message(_props("zones", "postgresql", True), [_props("cables", "postgresql", True)], forced) == (
            "ogr", 2, True)

    def test_spatialite_targets(self, message):
        assert message(_props("zones", "ogr", False), [_props("parcelles", "spatialite", False)]) == (
            "spatialite", 2, False)

    def test_geopackage_targets_of_a_postgresql_source(self, message):
        assert message(_props("zones", "postgresql", True), [_props("parcelles", "ogr", False)]) == ("ogr", 2, False)

    def test_no_target_and_no_dock(self, message):
        assert message(_props("zones", "ogr", False)) == ("ogr", 1, False)
