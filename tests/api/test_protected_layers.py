# -*- coding: utf-8 -*-
"""Layers protected from the agent: the rule of the chat (core/agent/permissions.py), checked again by
QGISFilterMateAccessor on the main thread."""
from __future__ import annotations

import types
from unittest.mock import MagicMock

import pytest

from core.agent.permissions import PROTECTION_UNREADABLE
from filtermate_api.accessors import qgis as qgis_accessor
from filtermate_api.accessors import LayerProtected, LayerSummary
from tests.memory_accessor import InMemoryAccessor
from filtermate_api.agent_tools import build_handlers
from filtermate_api.accessors.qgis import QGISFilterMateAccessor


class Protection:
    """``cadastre`` (id L1) is protected; the favorite ``fav-cadastre`` filters it."""

    def name_of(self, reference):
        return "cadastre" if reference in ("cadastre", "L1") else None

    def names(self):
        return ["cadastre"]

    def favorite_layers(self, favorite_id):
        return ["L1"] if favorite_id == "fav-cadastre" else ["L2"]

    def theme_layers(self, name):
        return ["L1"] if name == "Cadastre" else []

    def layers_joining(self, references):
        return ["L1"] if "owners" in references else []

    def same_data(self, references):
        return ["L1"] if "cadastre again" in references else []


@pytest.fixture
def operations(monkeypatch):
    """Every plugin module is a recorder: what reaches it is what was not refused."""
    module = MagicMock()
    module.busy_reason.return_value = ""
    module.editing_reason.return_value = ""
    module.raster_selection_from_dict.side_effect = lambda value: value
    module.point_cloud_criteria_from_dict.side_effect = lambda value: value
    module.cross_filter.return_value = types.SimpleNamespace(
        done={"L2": "routes"}, done_names=["routes"], failed={}, skipped={}, error="", outputs={}, details={})
    monkeypatch.setattr(qgis_accessor, "_plugin_module", lambda name: module)
    monkeypatch.setattr(qgis_accessor, "_project_protection", Protection)
    return module


@pytest.fixture
def accessor():
    public_api = MagicMock()
    plugin = types.SimpleNamespace(app=types.SimpleNamespace(favorites_manager=MagicMock(), history_manager=None))
    return QGISFilterMateAccessor(public_api=public_api, plugin=plugin)


def _sys_qgis(monkeypatch):
    """A QgsProject for the methods that read it before the operation (cross filter, geometry)."""
    import sys
    core = types.ModuleType("qgis.core")
    core.QgsProject = MagicMock()
    geometry = MagicMock()
    geometry.isNull.return_value = False
    core.QgsGeometry = types.SimpleNamespace(fromWkt=lambda wkt: geometry)
    crs = MagicMock()
    crs.isValid.return_value = True
    core.QgsCoordinateReferenceSystem = lambda authid: crs
    monkeypatch.setitem(sys.modules, "qgis.core", core)


WRITES = [
    ("apply_filter", lambda a: a.apply_filter("cadastre", '"a" = 1', "test")),
    ("apply_filter by id", lambda a: a.apply_filter("L1", '"a" = 1', "test")),
    ("cross_filter target", lambda a: a.cross_filter("routes", ["cadastre"], ["Intersect"])),
    ("cross_filter masked source", lambda a: a.cross_filter("cadastre", ["routes"], ["Intersect"], filter_source=True)),
    ("cross_filter source criteria", lambda a: a.cross_filter("cadastre", [], ["Intersect"],
                                                              point_cloud_criteria={"classes": [6], "z_min": None})),
    ("geometry_filter", lambda a: a.cross_filter_by_geometry("POINT(0 0)", "EPSG:2154", ["cadastre"], ["Intersect"])),
    ("point_cloud_filter", lambda a: a.filter_point_clouds(["cadastre"], {"classes": [6]})),
    ("clear_filters", lambda a: a.clear_filters(["routes", "cadastre"])),
    ("clear_filters of every layer", lambda a: a.clear_filters([])),
    ("apply_favorite", lambda a: a.apply_favorite("fav-cadastre")),
    ("set_layer_style", lambda a: a.set_layer_style("cadastre", "single")),
    ("set_labels", lambda a: a.set_labels("cadastre", field="nom")),
    ("update_features", lambda a: a.update_features("cadastre", values={"a": 1})),
    ("delete_features", lambda a: a.delete_features("cadastre", expression='"a" = 1')),
    ("add_features", lambda a: a.add_features("cadastre", features=[{"wkt": "POINT(0 0)"}])),
    ("add_field", lambda a: a.add_field("cadastre", "densite")),
    ("join_layers", lambda a: a.join_layers("cadastre", "routes", "a", "a")),
    ("apply_style_preset", lambda a: a.apply_style_preset("cadastre", "ign/bdtopo/classique")),
    ("set_form", lambda a: a.set_form("cadastre", [{"field": "a", "alias": "A"}])),
    ("relations add, the parent", lambda a: a.relations("add", parent_layer="cadastre", parent_field="a",
                                                        child_layer="routes", child_field="a")),
    ("relations add, the child", lambda a: a.relations("add", parent_layer="routes", parent_field="a",
                                                       child_layer="cadastre", child_field="a")),
    ("rename_layer", lambda a: a.rename_layer("cadastre", "parcelles")),
    # A copy reads and writes the source of its layer, and is not protected: an edit of it was one of the layer.
    ("duplicate_layer", lambda a: a.duplicate_layer("cadastre", name="copie")),
    ("remove_layers", lambda a: a.remove_layers(["routes", "cadastre"])),
    ("map_theme apply", lambda a: a.map_theme("apply", "Cadastre")),
    ("remove_layers joined by it", lambda a: a.remove_layers(["owners"])),
    # Its data, through another layer opened on the same source
    ("update_features of its data", lambda a: a.update_features("cadastre again", values={"a": 1})),
    ("delete_features of its data", lambda a: a.delete_features("cadastre again", expression='"a" = 1')),
    ("add_features to its data", lambda a: a.add_features("cadastre again", features=[{"wkt": "POINT(0 0)"}])),
    ("add_field to its data", lambda a: a.add_field("cadastre again", "densite")),
]


class TestTheAccessorRefusesAChangeOfAProtectedLayer:
    @pytest.mark.parametrize("label, write", WRITES, ids=[label for label, _ in WRITES])
    def test_refused_before_anything_reaches_qgis(self, accessor, operations, monkeypatch, label, write):
        _sys_qgis(monkeypatch)
        favorites = accessor._plugin.app.favorites_manager
        with pytest.raises(LayerProtected, match="'cadastre'"):
            write(accessor)
        reached = [name for name, _args, _kwargs in operations.mock_calls
                   if name.split(".")[0].split("(")[0] not in (  # reads of the source before the check
                       "busy_reason", "resolve_layer", "layer_kind_by_class")]
        assert reached == [] and not accessor._public_api.mock_calls, reached
        assert not [call for call in favorites.mock_calls if call[0] != "get_favorite"]

    def test_used_as_a_source_or_the_table_of_a_join_it_stays_usable(self, accessor, operations, monkeypatch):
        _sys_qgis(monkeypatch)
        assert accessor.cross_filter("cadastre", ["routes"], ["Intersect"]).filtered == ["routes"]
        operations.join_layers.return_value = {"layer_name": "routes", "join_layer_name": "cadastre",
                                               "target_field": "a", "join_field": "a"}
        try:
            accessor.join_layers("routes", "cadastre", "a", "a")
        except LayerProtected:
            pytest.fail("the table of a join is only read")
        except TypeError:  # the recorder's answer is not a whole JoinAdded: it was reached, which is the point
            pass
        assert operations.join_layers.called

    def test_a_relation_of_a_protected_layer_is_not_removed(self, accessor, operations):
        """2026-11-22: a relation removed is named by its id or name: its layers are found, then checked."""
        operations.relation_layers.return_value = ["L1", "L2"]
        with pytest.raises(LayerProtected, match="'cadastre'"):
            accessor.relations("remove", name="parcelles des communes")
        assert not operations.relations.called
        operations.relation_layers.return_value = ["L3", "L2"]
        operations.relations.return_value = {"action": "remove"}
        assert accessor.relations("remove", name="routes des communes") == {"action": "remove"}
        operations.relations.return_value = {"action": "list", "relations": []}
        assert accessor.relations("list")["relations"] == []

    def test_the_lookup_table_of_a_form_is_only_read(self, accessor, operations):
        operations.set_form.return_value = {"layer_name": "routes", "fields": []}
        assert accessor.set_form("routes", [{"field": "a", "widget": "value_relation", "layer": "cadastre",
                                             "key": "a"}])["layer_name"] == "routes"

    def test_protected_layers_that_cannot_be_read_refuse_the_change(self, accessor, operations, monkeypatch):
        def unreadable():
            raise ImportError("protected_layers")
        monkeypatch.setattr(qgis_accessor, "_project_protection", unreadable)
        with pytest.raises(LayerProtected) as refused:
            accessor.remove_layers(["routes"])
        assert str(refused.value) == PROTECTION_UNREADABLE and not operations.remove_layers.called


class Refusing(InMemoryAccessor):
    """An accessor that refuses, as the QGIS one does for a protected layer."""

    def _refuse(self, *args, **kwargs):
        raise LayerProtected("Not done: the user protected 'cadastre' from the agent in this project.")

    apply_filter = set_layer_style = rename_layer = clear_filters = _refuse


def test_the_chat_tools_answer_the_refusal(tmp_path):
    handlers = build_handlers(Refusing(layers=[LayerSummary("L1", "cadastre", "ogr")]), tmp_path)
    from core.agent.tool_executor import ToolFailure
    with pytest.raises(ToolFailure, match="protected 'cadastre'"):
        handlers["rename_layer"]({"layer": "cadastre", "name": "x"})
