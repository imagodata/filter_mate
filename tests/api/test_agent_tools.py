# -*- coding: utf-8 -*-
"""The read routes added for the agent, the chat tools on an accessor, and catalog / MCP agreement."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from core.agent.messages import ToolCallPart
from core.agent.tool_catalog import (
    CHAT_ONLY, CHECK_DATASET_FILE, SEARCH_DATASETS, SETTINGS_TOOLS, SKILL_TOOLS, chat_tools, load_catalog,
)
from core.agent.tool_executor import ToolExecutor
from filtermate_api.accessors import (
    AddedCatalogueLayer, CrossFilterResult, FavoritesUnavailable, FieldValues, FilteredLayer, FilterPreview, FilterRejected,
    InMemoryAccessor, LayerDetails, LayerSummary, MapContext, OperationResult, PlacesResult,
)
from filtermate_api.agent_tools import build_handlers
from filtermate_api.accessors.main_thread import QGISBusy

ROOT = Path(__file__).resolve().parents[2]


class Accessor(InMemoryAccessor):
    """Records what reaches QGIS, and lets a test choose the answers."""

    def __init__(self, **kwargs):
        super().__init__(layers=[LayerSummary("L1", "communes", "ogr", feature_count=9, crs_authid="EPSG:2154")])
        self.calls = []
        self.answers = kwargs

    def _answer(self, name, default, **seen):
        self.calls.append((name, seen))
        answer = self.answers.get(name, default)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def cross_filter(self, **kwargs):
        return self._answer("cross_filter", CrossFilterResult(filtered=["b"]), **kwargs)

    def cross_filter_by_geometry(self, **kwargs):
        return self._answer("geometry", CrossFilterResult(filtered=["b"]), **kwargs)

    def filter_point_clouds(self, **kwargs):
        return self._answer("point_clouds", OperationResult(done=["p"]), **kwargs)

    def clear_filters(self, **kwargs):
        return self._answer("clear", OperationResult(done=["a"]), **kwargs)

    def export_layers(self, **kwargs):
        return self._answer("export", OperationResult(done=["a"]), **kwargs)

    def get_filter_state(self):
        return self._answer("state", [FilteredLayer("L1", "communes", "vector", subset="a")])

    def describe_layer(self, layer):
        return self._answer("describe", InMemoryAccessor.describe_layer(self, layer), layer=layer)

    def search_open_data(self, query, **kwargs):
        return self._answer("open_data", InMemoryAccessor.search_open_data(self, query, **kwargs), query=query, **kwargs)

    def field_values(self, layer, field_name, search="", limit=50):
        return self._answer("values", FieldValues("communes", field_name, ["x"]), layer=layer, search=search, limit=limit)

    def preview_filter(self, layer_name, expression):
        return self._answer("preview", FilterPreview(layer_name, expression, True, 4), expression=expression)

    def map_context(self):
        return self._answer("map", MapContext(available=True, extent_wkt="POLYGON((0 0))"))


@pytest.fixture
def api(tmp_path):
    return Accessor(), tmp_path


def run(accessor, root, tool_name, **arguments):
    tools = chat_tools()
    result = ToolExecutor(tools, build_handlers(accessor, root, platforms=("datagouv", "ign_wfs", "earth_search"))).execute(
        ToolCallPart("c", tool_name, arguments))
    return result.is_error, (result.content if result.is_error else json.loads(result.content))


class TestLayersOfTheSameName:
    """Each tool picked one of them its own way, without a word (audit of 2026-11-14)."""

    def _accessor(self):
        accessor = Accessor()
        accessor.layers.append(LayerSummary("L2", "communes", "ogr", feature_count=3, crs_authid="EPSG:2154"))
        accessor.layers.append(LayerSummary("L3", "routes", "ogr", feature_count=5, crs_authid="EPSG:2154"))
        return accessor

    @pytest.mark.parametrize("tool, arguments", [
        ("describe_layer", {"layer": "communes"}),
        ("apply_filter", {"layer_name": "communes", "expression": '"pop" > 1'}),
        ("remove_layers", {"layers": ["routes", "communes"]}),
        ("cross_filter", {"source_layer": "routes", "target_layers": ["communes"], "predicates": ["Intersect"]}),
        ("group_layers", {"layers": ["routes"], "above": "communes"}),
    ])
    def test_a_name_several_layers_have_is_refused_with_their_ids(self, tmp_path, tool, arguments):
        accessor = self._accessor()
        failed, message = run(accessor, tmp_path, tool, **arguments)
        assert failed and "2 layers are named 'communes'" in message and "L1, L2" in message
        assert not accessor.calls  # nothing ran

    def test_an_id_or_a_name_alone_passes(self, tmp_path):
        accessor = self._accessor()
        assert run(accessor, tmp_path, "describe_layer", layer="L2")[0] is False
        assert run(accessor, tmp_path, "describe_layer", layer="routes")[0] is False
        failed, message = run(accessor, tmp_path, "describe_layer", layer="absente")
        assert failed and "named" not in message  # not found, as before

    def test_the_name_of_a_group_is_not_the_name_of_a_layer(self, tmp_path):
        failed, message = run(self._accessor(), tmp_path, "rename_layer", layer="communes", name="Admin", group=True)
        assert "layers are named" not in str(message)


class TestHandlers:
    def test_one_handler_per_chat_tool(self, tmp_path):
        # The keyword and file tools use the catalogue adapter directly.
        controller = {tool.name for tool in CHAT_ONLY + SETTINGS_TOOLS + SKILL_TOOLS} - {SEARCH_DATASETS, CHECK_DATASET_FILE}
        assert set(build_handlers(Accessor(), tmp_path)) == {tool.name for tool in chat_tools()} - controller

    def test_reads(self, api):
        accessor, root = api
        assert run(accessor, root, "list_layers")[1]["layers"][0]["name"] == "communes"
        assert run(accessor, root, "filter_state")[1]["layers"][0]["subset"] == "a"
        assert run(accessor, root, "describe_layer", layer="communes")[1]["layer_id"] == "L1"
        assert run(accessor, root, "map_context")[1]["available"] is True

    def test_wfs_area_check_forwards_only_to_an_enabled_platform(self, api):
        accessor, root = api
        bbox = [4.9985, 47.238, 5.033, 47.269]
        query = "BDTOPO_V3:batiment"
        failed, _answer = run(accessor, root, "search_open_data", query=query, platform="georisques_wfs", area=bbox)
        assert failed and not accessor.calls
        failed, answer = run(accessor, root, "search_open_data", query=query, platform="ign_wfs", area=bbox)
        assert not failed and answer["platform"] == "ign_wfs"
        assert accessor.calls[-1][1]["area"] == bbox and accessor.calls[-1][1]["query"] == query

    def test_describe_layer_explains_wfs_counts_at_acquisition(self, tmp_path):
        observed = {"mode": "copy", "encoding": "geojson", "area_filter_applied": True,
                    "server_count": 931, "copied_count": 930, "outside_count": 1, "copy_complete": True}
        sources = [
            {"id": "buildings", "service": "wfs", "vector_observation": observed},
            {"id": "roads", "service": "wfs", "vector_observation": {
                "mode": "copy", "server_count": 120, "copied_count": 87, "copy_complete": False}},
            {"id": "zoning", "service": "wfs", "vector_observation": dict(observed, outside_count=0)},
            {"id": "background", "service": "wfs", "vector_observation": {"mode": "stream", "server_count": 10}},
        ]
        accessor = Accessor(describe=LayerDetails("L1", "intersection", "vector", source_records=sources))
        failed, answer = run(accessor, tmp_path, "describe_layer", layer="communes")
        assert not failed
        complete, incomplete, unverified, streaming = answer["source_records"]
        assert complete["vector_observation"] == observed
        assert complete["copy_counts"] == {"within_requested_bounds": 930, "copied_within_bounds": 930,
                                           "excluded_outside_bounds": 1, "received_before_bounds_check": 931}
        assert "930 features within the requested bounds" in complete["copy_assessment"]
        assert "931 features before the local bounds check" in complete["copy_assessment"]
        assert "1 outside the requested bounds and excluded locally" in complete["copy_assessment"]
        assert "verified complete" in complete["copy_assessment"]
        assert "reported an incomplete copy" in incomplete["copy_assessment"]
        assert "copy_counts" not in incomplete
        assert "Coverage of the request is unverified" in unverified["copy_assessment"]
        assert streaming == sources[-1] and "copy_assessment" not in sources[0]

    @pytest.mark.parametrize("provider,local_copy", [("wms", False), ("gdal", True)])
    def test_describe_layer_reports_the_zonal_limit_for_a_rendered_raster(self, tmp_path, provider, local_copy):
        rendered = LayerDetails("L1", "Relief", "raster", provider_type=provider, rendered_map_copy=local_copy)
        failed, answer = run(Accessor(describe=rendered), tmp_path, "describe_layer", layer="Relief")
        assert not failed
        assert "WMS, WMTS or XYZ" in answer["zonal_statistics_limit"]
        assert "numeric raster such as a DEM" in answer["zonal_statistics_limit"]

        elevation = LayerDetails("L2", "MNT", "raster", provider_type="gdal")
        failed, answer = run(Accessor(describe=elevation), tmp_path, "describe_layer", layer="MNT")
        assert not failed
        assert "zonal_statistics_limit" not in answer

    def test_reading_tools_defaults(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "layer_statistics", layer="communes")
        assert not error and (answer["layer_name"], answer["field"], answer["measure"]) == ("communes", "", "")
        error, answer = run(accessor, root, "layer_statistics", layer="communes", field="pop", group_by="dept",
                            selected_only=True, limit=3)
        assert not error and (answer["field"], answer["group_by"], answer["selected_only"]) == ("pop", "dept", True)
        error, answer = run(accessor, root, "sample_features", layer="communes")
        assert not error and answer["features"] == [] and answer["crs_authid"] == "EPSG:2154"
        error, answer = run(accessor, root, "identify_at", x=570000.5, y=6270000)
        assert not error and (answer["x"], answer["layers"], answer["skipped"]) == (570000.5, [], [])

    def test_project_crs(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "set_project_crs", crs="2154")
        assert not error and answer["crs"] == "EPSG:2154"
        assert run(accessor, root, "set_project_crs", crs="Lambert")[0] is True
        assert run(accessor, root, "set_project_crs", crs="")[0] is True

    def test_field_and_join_tools(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "add_field", layer="communes", name="densite", type="decimal",
                            formula='"pop" / 2')
        assert not error and answer["computed"] == 9 and answer["type"] == "decimal" and "formula_error" not in answer
        assert run(accessor, root, "add_field", layer="communes", name="x", type="float")[0] is True
        assert run(accessor, root, "add_field", layer="nope", name="x")[0] is True
        assert run(accessor, root, "join_layers", layer="communes", join_layer="communes", target_field="a",
                   join_field="a")[0] is True
        assert run(accessor, root, "join_layers", layer="communes", target_field="a", join_field="a")[0] is True

    def test_official_style_tools(self, api):
        """2026-11-22: the official styles listed for a layer, applied, a variant or a preset outside the catalog
        refused before the accessor."""
        accessor, root = api
        error, answer = run(accessor, root, "list_style_presets")
        assert not error and "ign/bdtopo/classique" in [row["preset"] for row in answer["presets"]]
        error, answer = run(accessor, root, "list_style_presets", layer="communes")
        assert not error and answer["presets"][0]["preset"] == "ign/bdtopo/classique"
        error, answer = run(accessor, root, "apply_style_preset", layer="communes", preset="ign/bdtopo/classique",
                            variant="sombre", all_scales=True)
        assert not error and answer["variant"] == "sombre"
        assert run(accessor, root, "apply_style_preset", layer="communes", preset="ign/bdtopo/classique",
                   variant="sepia")[0] is True
        assert run(accessor, root, "apply_style_preset", layer="communes", preset="")[0] is True
        assert run(accessor, root, "apply_style_preset", layer="communes", preset="osm/colorful")[0] is True
        assert run(accessor, root, "apply_style_preset", layer="nope", preset="osm/colorful")[0] is True

    def test_form_and_relation_tools(self, api):
        """2026-11-22: the form of a layer and the relations of the project, checked against the catalog first."""
        accessor, root = api
        error, answer = run(accessor, root, "set_form", layer="communes", fields=[
            {"field": "type", "widget": "value_map", "values": ["A", {"value": "B", "label": "Bâti"}]},
            {"field": "pop", "widget": "range", "min": 0, "max": 10, "not_null": True, "enforce": True}])
        assert not error and [row["field"] for row in answer["fields"]] == ["type", "pop"]
        assert run(accessor, root, "set_form", layer="communes", fields=[])[0] is True
        assert run(accessor, root, "set_form", layer="communes", fields=[{"field": "a", "widget": "slider"}])[0] is True
        assert run(accessor, root, "set_form", layer="communes", fields=[{"field": "a", "colour": "red"}])[0] is True
        assert run(accessor, root, "set_form", layer="communes", fields=[{"field": "a"}] * 51)[0] is True
        error, answer = run(accessor, root, "relations", action="add", parent_layer="communes", parent_field="insee",
                            child_layer="communes", child_field="parent", strength="composition")
        assert not error and answer["relation"]["strength"] == "composition"
        assert run(accessor, root, "relations", action="list")[1]["relations"][0]["id"] == answer["relation"]["id"]
        assert run(accessor, root, "relations", action="add", strength="weak")[0] is True
        assert run(accessor, root, "relations", action="remove", name=answer["relation"]["name"])[0] is False
        assert run(accessor, root, "relations", action="remove", name="nope")[0] is True

    def test_layer_tree_tools(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "group_layers", layers=["communes", "nope"], group="Base/Admin")
        assert not error and answer["moved"] == ["communes"] and answer["not_found"] == ["nope"]
        assert run(accessor, root, "group_layers", layers=["nope"])[0] is True
        assert run(accessor, root, "group_layers", layers=[])[0] is True  # at least one layer
        error, answer = run(accessor, root, "rename_layer", layer="communes", name="Communes 31")
        assert not error and answer == {"layer_id": "L1", "name": "Communes 31", "previous": "communes"}
        assert run(accessor, root, "rename_layer", layer="nope", name="x")[0] is True
        assert run(accessor, root, "rename_layer", layer="communes", name="")[0] is True

    def test_bookmark_and_tree_options(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "bookmark", action="add", name="Centre")
        assert not error and answer["bookmarks"] == ["Centre"]
        assert run(accessor, root, "bookmark", action="zoom", name="nope")[0] is True
        assert run(accessor, root, "bookmark", action="go", name="Centre")[0] is True
        assert run(accessor, root, "bookmark", action="remove", name="Centre")[1]["bookmarks"] == []
        assert run(accessor, root, "rename_layer", layer="Base", name="Fond", group=True)[1]["previous"] == "Base"
        assert run(accessor, root, "group_layers", layers=["communes"], above="routes")[0] is False

    def test_map_theme_tool(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "map_theme", action="save", name="Relief")
        assert not error and answer["themes"] == ["Relief"]
        assert run(accessor, root, "map_theme", action="apply", name="Relief")[0] is False
        assert run(accessor, root, "map_theme", action="apply", name="nope")[0] is True
        assert run(accessor, root, "map_theme", action="erase", name="Relief")[0] is True
        assert run(accessor, root, "map_theme", action="list")[1]["themes"] == ["Relief"]

    def test_suggest_crs_and_a_projection_made_for_the_data(self, api):
        """2026-11-22: projections suited to the data; a PROJ: string set as it is."""
        accessor, root = api
        error, answer = run(accessor, root, "suggest_crs", purpose="areas")
        assert not error and answer["suggestions"][0]["keeps"] == "equal-area"
        assert run(accessor, root, "suggest_crs", purpose="beauty")[0] is True
        assert run(accessor, root, "suggest_crs", layers=["nope"])[0] is True
        made = "PROJ:+proj=laea +lat_0=43.55 +lon_0=1.45 +x_0=0 +y_0=0 +ellps=WGS84 +units=m +no_defs"
        assert run(accessor, root, "set_project_crs", crs=made)[0] is False

    def test_make_cartogram(self, api):
        """2026-11-22: a layer whose areas show a field."""
        accessor, root = api
        error, answer = run(accessor, root, "make_cartogram", layer="communes", field="population")
        assert not error and answer["kind"] == "contiguous" and answer["error_after"] < answer["error_before"]
        assert run(accessor, root, "make_cartogram", layer="communes", field="population", kind="bubble")[0] is True
        assert run(accessor, root, "make_cartogram", layer="nope", field="population")[0] is True
        assert run(accessor, root, "make_cartogram", layer="communes", field="population", iterations=99)[0] is True

    def test_design_style_and_palettes(self, api):
        """2026-11-22: a style composed from a validated palette; the palettes by role."""
        accessor, root = api
        error, answer = run(accessor, root, "design_style", layer="communes", mode="categorized", field="nom",
                            look="outlined")
        assert not error and answer["mode"] == "categorized" and answer["colors"]
        assert run(accessor, root, "design_style", layer="communes", look="sparkle")[0] is True
        assert run(accessor, root, "design_style", layer="nope")[0] is True
        error, answer = run(accessor, root, "list_palettes", role="sequential")
        assert not error and all(row["role"] == "sequential" for row in answer["palettes"])

    def test_layout_tools(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "create_layout", name="Carte", title="Communes")
        assert not error and answer["name"] == "Carte" and answer["items"] == ["map"]
        error, answer = run(accessor, root, "export_layout", name="Carte", format="png")
        assert not error and answer["path"] == "Carte.png" and answer["format"] == "png"  # relative: no host path
        assert run(accessor, root, "export_layout", name="Carte", subfolder="../out")[0] is True
        assert run(accessor, root, "create_layout", name="Carte", page="B0")[0] is True
        assert run(accessor, root, "create_layout", name="Carte", extent=[1, 2, 3])[0] is True

    def test_layout_formats_atlas_and_reading(self, api):
        """2026-11-22: jpg, svg and tif besides pdf and png; an atlas of a layer; what a layout holds."""
        accessor, root = api
        error, answer = run(accessor, root, "export_layout", name="Carte", format="jpg", dpi=300)
        assert not error and answer["path"] == "Carte.jpg" and "files" not in answer and "atlas" not in answer
        assert run(accessor, root, "export_layout", name="Carte", format="bmp")[0] is True
        error, answer = run(accessor, root, "export_layout", name="Carte", atlas=True, single_file=False)
        assert not error and answer["atlas"] and answer["files"] == 3 and answer["path"] == "Carte_atlas"
        error, answer = run(accessor, root, "describe_layout", name="Carte")
        assert not error and answer["items"][0]["ref"] == "map1"
        assert run(accessor, root, "describe_layout")[1] == {"layouts": [], "templates": []}
        error, answer = run(accessor, root, "set_atlas", layout="Carte", coverage_layer="communes",
                            page_name='"nom"', map_mode="fixed")
        assert not error and answer["pages"] == 3 and answer["map_mode"] == "fixed"
        assert run(accessor, root, "set_atlas", layout="Carte", coverage_layer="nope")[0] is True
        assert run(accessor, root, "set_atlas", layout="Carte", map_mode="zoom")[0] is True
        assert run(accessor, root, "set_atlas", layout="Carte", enabled=False)[1] == {"layout": "Carte", "atlas": False}

    def test_edit_layout_and_templates(self, api):
        """2026-11-22: a layout changed item by item, all or none; a layout made from a template."""
        accessor, root = api
        error, answer = run(accessor, root, "edit_layout", layout="Carte", changes=[
            {"do": "add_text", "text": "[% \"nom\" %]", "x": 10, "y": 10}, {"do": "move", "ref": "map1", "x": 5}])
        assert not error and [row["do"] for row in answer["done"]] == ["add_text", "move"]
        assert run(accessor, root, "edit_layout", layout="Carte", changes=[{"do": "remove", "ref": "nope"}])[0] is True
        assert run(accessor, root, "edit_layout", layout="Carte", changes=[{"do": "explode"}])[0] is True
        assert run(accessor, root, "edit_layout", layout="Carte", changes=[])[0] is True
        assert run(accessor, root, "edit_layout", layout="Carte", changes=[{"do": "add_page", "x": -1}])[0] is True
        assert run(accessor, root, "create_layout", name="Modèle", template="A4 paysage")[0] is False

    def test_edit_tools(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "update_features", layer="communes", values={"nom": "x"}, expression="true")
        assert not error and answer["changed"] == 1 and answer["feature_count"] == 1 and answer["editing"] is True
        error, answer = run(accessor, root, "delete_features", layer="communes", selected_only=True)
        assert not error and answer["deleted"] == 1
        error, answer = run(accessor, root, "add_features", layer="communes", features=[{"wkt": "POINT(1 2)"}])
        assert not error and answer["added"] == 1
        assert run(accessor, root, "update_features", layer="communes", expression="true")[0] is True
        assert run(accessor, root, "add_features", layer="communes", features=[])[0] is True

    def test_style_tools(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "set_layer_style", layer="communes", mode="graduated", field="pop")
        assert not error and (answer["mode"], answer["field"], answer["classes"]) == ("graduated", "pop", 5)
        error, answer = run(accessor, root, "set_labels", layer="communes", field="nom")
        assert not error and answer["labels"] is True and answer["field"] == "nom"
        error, answer = run(accessor, root, "set_labels", layer="communes", enabled=False)
        assert not error and answer["labels"] is False
        assert run(accessor, root, "set_layer_style", layer="x", mode="single")[0] is True
        error, answer = run(accessor, root, "set_layer_style", layer="communes", mode="rules", rules=[
            {"expression": '"pop" > 5000', "color": "red", "label": "Towns"}, {"color": "#cccccc"}])
        assert not error and answer["mode"] == "rules" and answer["classes"] == 2
        assert run(accessor, root, "set_layer_style", layer="communes", mode="rules",
                   rules=[{"expression": '"pop" > 1'}])[0] is True  # a rule has a color: refused by the schema
        assert run(accessor, root, "set_layer_style", layer="communes", mode="rules",
                   rules=[{"color": "red", "symbol": "x"}])[0] is True  # and nothing else than its three keys
        error, answer = run(accessor, root, "set_labels", layer="communes", expression='upper("nom")',
                            visible_from_scale=50000)
        assert not error and answer["expression"] == 'upper("nom")' and answer["visible_from_scale"] == 50000
        assert run(accessor, root, "set_labels", layer="communes", field="nom", visible_from_scale=0)[0] is True

    @pytest.mark.parametrize("arguments", [
        {"layer": "communes", "mode": "bivariate"}, {"layer": "communes", "mode": "graduated", "classes": 13},
        {"layer": "communes", "mode": "dot_density", "per_dot": 0},
        {"layer": "communes", "mode": "heatmap", "width": 25},
        {"layer": "communes", "mode": "single", "opacity": 2}, {"layer": "communes", "mode": "graduated",
                                                                "method": "natural"},
    ])
    def test_style_refuses_bad_arguments(self, api, arguments):
        accessor, root = api
        assert run(accessor, root, "set_layer_style", **arguments)[0] is True

    def test_processing_tools(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "find_algorithms", query="buffer")
        assert not error and answer["algorithms"][0]["id"] == "native:buffer" and answer["total"] == 1
        error, answer = run(accessor, root, "describe_algorithm", algorithm_id="native:buffer")
        assert not error and [row["name"] for row in answer["parameters"]] == ["INPUT", "OUTPUT"]
        error, answer = run(accessor, root, "run_algorithm", algorithm_id="native:buffer",
                            parameters={"INPUT": "communes"}, names={"OUTPUT": "zone"})
        assert not error and answer["layers"][0]["name"] == "zone" and answer["feature_count"] == answer["layers"][0]["feature_count"]
        assert run(accessor, root, "describe_algorithm", algorithm_id="gdal:x")[0] is True
        assert run(accessor, root, "run_algorithm", algorithm_id="native:buffer", parameters={"INPUT": "x"})[0] is True

    @pytest.mark.parametrize("tool,arguments", [
        ("find_algorithms", {"query": ""}),
        ("find_algorithms", {"query": "a", "limit": 51}),
        ("run_algorithm", {"algorithm_id": "native:buffer", "parameters": [1]}),
        ("run_algorithm", {"algorithm_id": "native:buffer", "names": {"OUTPUT": ""}}),
    ])
    def test_processing_tools_refuse_bad_arguments(self, api, tool, arguments):
        accessor, root = api
        assert run(accessor, root, tool, **arguments)[0] is True

    @pytest.mark.parametrize("tool,arguments", [
        ("layer_statistics", {"layer": "communes", "measure": "volume"}),
        ("layer_statistics", {"layer": "communes", "limit": 101}),
        ("sample_features", {"layer": "communes", "limit": 21}),
        ("sample_features", {"layer": "communes", "fields": ["a"] * 51}),
        ("identify_at", {"x": 1e10, "y": 0}),
        ("identify_at", {"x": 0}),
        ("identify_at", {"x": 0, "y": 0, "tolerance": -1}),
    ])
    def test_reading_tools_refuse_bad_arguments(self, api, tool, arguments):
        accessor, root = api
        assert run(accessor, root, tool, **arguments)[0] is True

    def test_reading_tools_nothing_found(self, api):
        accessor, root = api
        assert run(accessor, root, "layer_statistics", layer="x") == (True, "Layer or field not found.")
        assert run(accessor, root, "sample_features", layer="x") == (True, "Layer not found.")
        assert run(accessor, root, "identify_at", x=0, y=0, layers=["x"])[0] is True

    def test_field_values_defaults(self, api):
        accessor, root = api
        assert run(accessor, root, "field_values", layer="communes", field="nom")[1]["values"] == ["x"]
        # 20 since lot 3 of the token diet (2026-11-16): the reading tools return less by default
        assert accessor.calls[-1] == ("values", {"layer": "communes", "search": "", "limit": 20})

    def test_apply_filter_is_tagged_and_applied(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "apply_filter", layer_name="communes", expression="a = 1", source="spoof")
        assert not error and answer["active_filters"] == {"communes": "a = 1"}
        assert accessor._last_applied_source == "agent_chat"

    def test_apply_filter_says_the_total_when_the_layer_had_no_filter(self, tmp_path):
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type="postgres", feature_count=12))
        error, answer = run(accessor, tmp_path, "apply_filter", layer_name="communes", expression="a = 1")
        assert not error and answer["feature_count"] == 12 and answer["total_count"] == 12 and "warning" not in answer

    @pytest.mark.parametrize("operator", [None, ""])
    def test_apply_filter_replaces_a_previous_filter_without_reporting_a_total(self, tmp_path, operator):
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type="postgres", feature_count=3,
                                                  subset="b = 2"))
        error, answer = run(accessor, tmp_path, "apply_filter", layer_name="communes", expression="a = 1",
                            operator=operator)
        assert not error and answer["feature_count"] == 3 and "total_count" not in answer
        assert answer["expression"] == "a = 1" and answer["replaced_filter"] == "b = 2"

    def test_apply_filter_that_keeps_nothing_says_so(self, tmp_path):
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type="postgres", feature_count=0))
        error, answer = run(accessor, tmp_path, "apply_filter", layer_name="communes", expression="a = 1")
        assert not error and "No feature kept" in answer["warning"]

    def test_cross_filter_says_what_each_target_keeps_and_warns_on_none(self, tmp_path):
        accessor = Accessor(cross_filter=CrossFilterResult(filtered=["b", "c"], kept={"b": 0, "c": 7}))
        error, answer = run(accessor, tmp_path, "cross_filter", source_layer="a", target_layers=["b", "c"],
                            predicates=["Intersect"])
        assert not error, answer
        assert answer["kept"] == {"b": 0, "c": 7}
        assert "direction of the predicate" in answer["warnings"]["b"] and "c" not in answer["warnings"]

    @pytest.mark.parametrize("subset, selections, selected_only, refused", [
        ("", [], True, True),  # nothing selected, no filter: the whole layer would be used
        ("", [{"layer_id": "S1", "name": "routes", "selected_count": 3}], True, False),
        ("nature = 'A'", [], True, False),  # its filter says which features: "the roads I kept"
        ("", [], False, False),  # every feature, on purpose
    ])
    def test_a_source_with_nothing_selected_is_not_used_whole_by_mistake(self, tmp_path, subset, selections,
                                                                        selected_only, refused):
        accessor = Accessor(describe=LayerDetails("S1", "routes", "vector", subset=subset),
                            map=MapContext(available=True, selections=selections))
        error, answer = run(accessor, tmp_path, "cross_filter", source_layer="routes", target_layers=["b"],
                            selected_only=selected_only)
        assert error is refused, answer
        if refused:
            assert "select_features" in answer and "selected_only false" in answer
            assert not [name for name, _ in accessor.calls if name == "cross_filter"]

    def test_cross_filter_says_the_pixels_and_points_kept_and_warns_on_none(self, tmp_path):
        """2026-11-30 (audit P11): a raster or a point cloud target is counted in its unit, apart from features."""
        measures = {"dem": {"unit": "pixels", "kept": 0, "of": 100}, "lidar": {"unit": "points", "kept": 0, "of": 9},
                    "tiles": {"unit": "points", "kept": None, "of": 9, "note": "not counted"},
                    "ortho": {"unit": "pixels", "kept": 40, "of": 100}}
        accessor = Accessor(cross_filter=CrossFilterResult(filtered=list(measures), measures=measures))
        error, answer = run(accessor, tmp_path, "cross_filter", source_layer="a", target_layers=list(measures),
                            predicates=["Intersect"])
        assert not error, answer
        assert answer["measures"] == measures and answer["kept"] == {}
        assert answer["warnings"]["dem"].startswith("No pixel kept.")
        assert answer["warnings"]["lidar"].startswith("No point kept.")
        assert set(answer["warnings"]) == {"dem", "lidar"}  # not counted is not nothing kept

    def test_geometry_filter_warns_on_an_emptied_target(self, tmp_path):
        accessor = Accessor(geometry=CrossFilterResult(filtered=["b"], kept={"b": 0}))
        error, answer = run(accessor, tmp_path, "geometry_filter", wkt="POINT(0 0)", crs="EPSG:2154",
                            target_layers=["b"], predicates=["Intersect"])
        assert not error and "No feature kept" in answer["warnings"]["b"]

    @pytest.mark.parametrize("provider", ["ogr", "spatialite"])
    def test_invalid_sql_is_not_applied_where_the_provider_would_accept_it(self, tmp_path, provider):
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type=provider),
                            preview=FilterPreview("communes", "bad", False, error="could not run"))
        assert run(accessor, tmp_path, "apply_filter", layer_name="communes", expression="bad") == (
            True, "Nothing was applied, the expression is invalid: could not run")
        assert not accessor._active

    def test_postgres_rejects_by_itself_so_no_trial_run(self, tmp_path):
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type="postgres"))
        assert run(accessor, tmp_path, "apply_filter", layer_name="communes", expression="a = 1")[0] is False
        assert "preview" not in [name for name, _ in accessor.calls]

    def test_web_service_behind_ogr_is_applied_without_trial(self, tmp_path):
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type="ogr"),
                            preview=FilterRejected("a web service"))
        assert run(accessor, tmp_path, "apply_filter", layer_name="communes", expression="a = 1")[0] is False
        assert accessor._active == {"communes": "a = 1"}

    def test_a_layer_id_is_applied_by_its_id_and_answered_by_its_name(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "apply_filter", layer_name="L1", expression="a = 1")
        assert not error and answer["layer_name"] == "communes" and accessor._active == {"communes": "a = 1"}

    def test_among_layers_of_the_same_name_the_one_named_by_its_id_is_tried_filtered_and_counted(self, tmp_path):
        # The protection checks the layer of the id: applying by the name would filter the first of the name.
        class Twins(Accessor):
            def __init__(self):
                super().__init__()
                self.layers = [LayerSummary("L1", "communes", "ogr", feature_count=9),
                               LayerSummary("L2", "communes", "ogr", feature_count=4)]
                self.applied, self.tried = [], []

            def preview_filter(self, layer_name, expression):
                self.tried.append(layer_name)
                return super().preview_filter(layer_name, expression)

            def apply_filter(self, layer_name, expression, source):
                self.applied.append(layer_name)
                return super().apply_filter(layer_name, expression, source)

        accessor = Twins()
        error, answer = run(accessor, tmp_path, "apply_filter", layer_name="L2", expression="a = 1")
        assert not error and answer["layer_name"] == "communes" and answer["total_count"] == 4
        assert accessor.applied == ["L2"] and accessor.tried == ["L2"]
        assert [seen["layer"] for name, seen in accessor.calls if name == "describe"] == ["L2", "L2"]

    def test_busy_after_the_change_does_not_look_like_a_failure(self, tmp_path):
        class Busy(Accessor):
            def get_active_filters(self):
                raise QGISBusy("task")

        accessor = Busy()
        error, answer = run(accessor, tmp_path, "apply_filter", layer_name="communes", expression="a = 1")
        assert not error and answer["success"] is True and answer["active_filters"] == {}

    def test_export_keeps_the_paths_of_this_machine(self, tmp_path):
        folder = (tmp_path / "export").resolve()
        accessor = Accessor(export=OperationResult(done=["a"], outputs={"a": str(folder / "a.gpkg")}))
        answer = run(accessor, tmp_path, "export_layers", layers=["a"])[1]
        assert answer["outputs"] == {"a": "a.gpkg"}
        assert not {"package", "tables", "styles"} & set(answer)  # only when a package or styles fill them

    def test_export_package_and_styles_from_the_sub_folder(self, tmp_path):
        """2026-11-22: the zip by its name in the sub-folder, the files by their names in the zip."""
        folder = (tmp_path / "export").resolve()
        accessor = Accessor(export=OperationResult(
            done=["a", "b"], outputs={"b": "b.tif"}, package=str(folder / "lot.zip"), tables={"a": "a"},
            styles={"a": "lot.gpkg", "b": "b.qml"}))
        failed, answer = run(accessor, tmp_path, "export_layers", layers=["a", "b"], single_file=True, zip=True,
                             styles="qml", package_name="lot")
        assert not failed and answer["package"] == "lot.zip" and answer["outputs"] == {"b": "b.tif"}
        assert answer["tables"] == {"a": "a"} and answer["styles"] == {"a": "lot.gpkg", "b": "b.qml"}
        assert str(tmp_path) not in json.dumps(answer)
        options = accessor.calls[-1][1]
        assert (options["styles"], options["single_file"], options["zip_archive"], options["package_name"]) == (
            "qml", True, True, "lot")

    @pytest.mark.parametrize("tool,key", [("apply_filter", "layer_name"), ("preview_filter", "layer_name")])
    def test_a_second_statement_never_reaches_qgis(self, api, tool, key):
        accessor, root = api
        error, message = run(accessor, root, tool, **{key: "communes"}, expression="$a$'$a$ IS NULL; DROP TABLE x; --'")
        assert error and "WHERE" in message
        assert not accessor._active and not accessor.calls

    @pytest.mark.parametrize("tool,arguments,message", [
        ("describe_layer", {"layer": "x"}, "Layer not found."),
        ("field_values", {"layer": "x", "field": "y"}, "Layer or field not found."),
        ("preview_filter", {"layer_name": "x", "expression": "a"}, "Layer not found."),
    ])
    def test_nothing_found(self, tmp_path, tool, arguments, message):
        accessor = Accessor(describe=None, values=None, preview=None)
        assert run(accessor, tmp_path, tool, **arguments) == (True, message)

    def test_unknown_layer_on_apply(self, api):
        accessor, root = api
        assert run(accessor, root, "apply_filter", layer_name="x", expression="a")[0] is True

    def test_cross_filter_defaults_and_empty_criteria(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "cross_filter", source_layer="a", target_layers=["b"],
                            point_cloud_criteria={"classes": []})
        assert not error and answer["filtered"] == ["b"]
        seen = accessor.calls[-1][1]
        assert seen["predicates"] == ["Intersect"] and seen["selected_only"] is True and seen["buffer"] == 0.0
        assert seen["point_cloud_criteria"] is None

    def test_cross_filter_forwards_per_target_point_on_surface(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "cross_filter", source_layer="a", target_layers=["b"],
                            centroid_targets=["b"])
        assert not error and answer["filtered"] == ["b"]
        assert accessor.calls[-1][1]["centroid_targets"] == ["b"]

    def test_cross_filter_source_missing_or_failed(self, tmp_path):
        assert run(Accessor(cross_filter=None), tmp_path, "cross_filter", source_layer="a", target_layers=["b"]) == (
            True, "Source layer not found.")
        failed = Accessor(cross_filter=CrossFilterResult(error="no selection"))
        assert run(failed, tmp_path, "cross_filter", source_layer="a", target_layers=["b"]) == (
            True, "Cross filter failed: no selection")

    def test_point_cloud_needs_a_criterion(self, api):
        accessor, root = api
        assert run(accessor, root, "point_cloud_filter", layers=["p"], criteria={})[0] is True
        assert not accessor.calls
        assert run(accessor, root, "point_cloud_filter", layers=["p"], criteria={"z_min": 0})[1]["done"] == ["p"]

    def test_geometry_and_clear(self, api):
        accessor, root = api
        assert run(accessor, root, "geometry_filter", wkt="POINT(0 0)", crs="EPSG:2154", target_layers=["b"])[0] is False
        cleared = run(accessor, root, "clear_filters", layers=["a"])[1]
        assert cleared["done"] == ["a"] and "notes" not in cleared

    def test_remote_layers_follow_the_open_data_choice(self, tmp_path):
        accessor = Accessor()
        tools = chat_tools()
        closed = ToolExecutor(tools, build_handlers(accessor, tmp_path))  # closed unless opened
        result = closed.execute(ToolCallPart("c", "add_layer", {"source": "https://x.org/a.geojson"}))
        assert result.is_error and "open data" in result.content
        result = closed.execute(ToolCallPart("c", "add_layer", {"source": "/data/a.gpkg", "name": "a"}))
        assert not result.is_error and json.loads(result.content)["name"] == "a"
        opened = ToolExecutor(tools, build_handlers(accessor, tmp_path, allow_remote_sources=True))
        assert not opened.execute(ToolCallPart("c", "add_layer", {"source": "https://x.org/b.geojson"})).is_error

    def test_add_layer_opens_a_file_export_layers_wrote(self, tmp_path):
        """2026-11-24: the chat names the files of export_layers below its sub-folder; add_layer read them as paths of
        the folder of QGIS and answered "this file does not exist" (a WFS layer exported to be read locally)."""
        accessor = Accessor()
        (tmp_path / "europe_map").mkdir()
        (tmp_path / "europe_map" / "Pays du monde.gpkg").write_bytes(b"")
        failed, answer = run(accessor, tmp_path, "add_layer", source="europe_map/Pays du monde.gpkg|layername=Europe")
        assert not failed and answer["name"] == "Europe"  # never the path of this machine, which a title from it is
        failed, answer = run(accessor, tmp_path, "add_layer", source="Pays du monde.gpkg")  # as outputs names it
        assert not failed and answer["name"] == "Pays du monde"
        failed, answer = run(accessor, tmp_path, "add_layer", source="Pays du monde.gpkg", name="Europe")
        assert not failed and answer["name"] == "Europe"

    def test_add_layer_bare_name_found_once_or_said(self, tmp_path):
        accessor = Accessor()
        failed, message = run(accessor, tmp_path, "add_layer", source="a.gpkg")
        assert failed and "no file a.gpkg" in message and str(tmp_path) not in message
        for folder in ("x", "y"):
            (tmp_path / folder).mkdir()
            (tmp_path / folder / "a.gpkg").write_bytes(b"")
        failed, message = run(accessor, tmp_path, "add_layer", source="a.gpkg")
        assert failed and "several files a.gpkg" in message and "<subfolder>/" in message
        assert not run(accessor, tmp_path, "add_layer", source="y/a.gpkg")[0]

    @pytest.mark.parametrize("source", ["../a.gpkg", "europe_map/../../a.gpkg", "a b/x.gpkg", "..", "./a.gpkg"])
    def test_add_layer_never_leaves_the_export_root(self, tmp_path, source):
        (tmp_path / "root").mkdir()
        (tmp_path / "a.gpkg").write_bytes(b"")
        accessor = Accessor()
        failed, message = run(accessor, tmp_path / "root", "add_layer", source=source)
        assert failed and not accessor.layers[1:]

    def test_driving_tools(self, api):
        accessor, root = api
        assert run(accessor, root, "zoom_to", layer="communes", selected_only=True)[1]["scale"] == 10000.0
        assert run(accessor, root, "zoom_to", layer="nope")[0] is True
        assert run(accessor, root, "select_features", layer="communes", expression='"a" = 1')[1]["selected_count"] == 3
        assert run(accessor, root, "set_layers_visibility", layers=["communes", "x"], visible=False)[1]["failed"] == {"x": "layer not found"}
        assert run(accessor, root, "search_open_data", query="communes")[1]["count"] == 0
        assert run(accessor, root, "remove_layers", layers=["communes"])[1]["done"] == ["communes"]
        assert accessor.layers == []

    def test_only_enabled_platforms_can_be_searched(self, api):
        accessor, root = api
        failed, message = run(accessor, root, "search_open_data", query="x", platform="opendatasoft")
        assert failed and "not enabled" in message
        assert run(accessor, root, "search_imagery")[1]["platform"] == "earth_search"
        assert run(accessor, root, "add_service_layer", platform="ign_wfs", typename="A:b")[1]["name"] == "A:b"
        assert run(accessor, root, "add_service_layer", platform="prg_pl", typename="A:b")[0] is True
        failed, message = run(accessor, root, "find_place", query="Toulouse", platform="photon")
        assert failed and "not enabled" in message  # a geocoder is asked only when the user ticked it
        failed, message = run(accessor, root, "add_basemap", platform="carto_light")
        assert failed and "not enabled" in message  # a basemap is added only when the user ticked it

    def test_keyword_search_cannot_send_an_extent_or_a_file(self, api):
        accessor, root = api
        query = {"query": "communes 2026", "platform": "ign_wfs", "limit": 4}
        failed, answer = run(accessor, root, SEARCH_DATASETS, **query)
        assert not failed and answer["platform"] == "ign_wfs"
        assert accessor.calls == [("open_data", dict(query, extra_domains=""))]
        for field, value in (("area", [1.42, 43.59, 1.44, 43.61]), ("resource_url", "https://example.org/a.gpkg")):
            failed, reason = run(accessor, root, SEARCH_DATASETS, **dict(query, **{field: value}))
            assert failed and f"$.{field}: unknown argument" in reason
        failed, reason = run(accessor, root, SEARCH_DATASETS, **dict(query, platform="opendatasoft"))
        assert failed and "not enabled" in reason and len(accessor.calls) == 1

    def test_scoped_wfs_check_can_use_the_layer_named_in_the_active_request(self, api):
        accessor, root = api
        active = "Vérifie la couche `BDTOPO_V3:batiment` et son emprise. Le projet est en EPSG:2154."
        executor = ToolExecutor(chat_tools(), build_handlers(
            accessor, root, platforms=("ign", "datagouv"), platform_aliases={"ign": "ign_wfs"},
            request_text=lambda: active,
        ))
        check = {"platform": "ign", "query": "@request_layer", "area": [4.99, 47.23, 5.03, 47.27]}
        result = executor.execute(ToolCallPart("wfs", "search_open_data", check))
        assert not result.is_error, result.content
        assert accessor.calls[-1] == ("open_data", {
            "query": "BDTOPO_V3:batiment", "platform": "ign_wfs", "limit": 10,
            "extra_domains": "", "area": check["area"],
        })

        active = "Vérifie le même service que précédemment."
        for options in (check, dict(check, platform="datagouv"), dict(check, area=None), dict(check, platform="disabled")):
            assert executor.execute(ToolCallPart("refused", "search_open_data", options)).is_error
        active = "Vérifie WFS:roads et WFS:buildings."
        assert executor.execute(ToolCallPart("ambiguous", "search_open_data", check)).is_error
        assert len(accessor.calls) == 1
        explicit = executor.execute(ToolCallPart("explicit", "search_open_data", dict(check, query="WFS:roads")))
        assert not explicit.is_error and accessor.calls[-1][1]["query"] == "WFS:roads"

    @pytest.mark.parametrize("primary_down", [False, True])
    @pytest.mark.parametrize("secondary, status", [
        (FilterRejected("opendatasoft returned HTTP 503"), "unavailable"),
        ([], "no_match_in_results"),
        ([{"id": "undated", "metadata": {"updated": "2025-02-01"}}], "year_unverified"),
        ([{"id": "2025", "metadata": {"start": "2025-02-01", "end": "2025-08-31"}}], "declared_year"),
    ])
    def test_keyword_fallback_uses_unchanged_criteria_and_keeps_each_catalogue_evidence(
            self, api, primary_down, secondary, status):
        from filtermate_api.accessors.results import OpenDataResult

        accessor, root = api
        calls = []

        def search(query, *, platform, limit, extra_domains):
            calls.append((platform, query, limit))
            if platform == "datagouv":
                if primary_down:
                    raise FilterRejected("datagouv returned HTTP 503")
                rows = [{"id": "old", "metadata": {"start": "2023-01-01", "end": "2023-12-31", "updated": "2025-03-01"}}]
            elif isinstance(secondary, Exception):
                raise secondary
            else:
                rows = secondary
            return OpenDataResult(platform, query, rows, len(rows))

        accessor.search_open_data = search
        executor = ToolExecutor(chat_tools(), build_handlers(accessor, root, platforms=("datagouv", "opendatasoft")))
        result = executor.execute(ToolCallPart("search", SEARCH_DATASETS, {
            "query": "bâtiments Dijon", "fallback": {"platform": "opendatasoft", "year": 2025}, "limit": 4,
        }))
        assert not result.is_error, result.content
        answer = json.loads(result.content)
        assert calls == [("datagouv", "bâtiments Dijon 2025", 4), ("opendatasoft", "bâtiments Dijon 2025", 4)]
        assert answer["fallback"]["status"] == status
        if primary_down:
            assert answer["primary"]["status"] == "unavailable"
            assert "remains unknown" in answer["primary"]["note"]
            assert all(row["platform"] == "opendatasoft" for row in answer["datasets"])
        else:
            assert answer["primary"]["status"] == "no_match_in_results"
            assert answer["primary"]["scope"] == "returned_results"
            assert answer["primary"]["returned_periods"] == ["2023"]
            assert "entire catalogue is unknown" in answer["primary"]["note"]
            former = next(row for row in answer["datasets"] if row["id"] == "old")
            assert former["platform"] == "datagouv" and former["year_status"] == "outside_requested_year"
        if status == "declared_year":
            assert answer["datasets"][0]["platform"] == "opendatasoft"
            assert answer["fallback"]["returned_periods"] == ["2025"]
        elif status == "unavailable":
            assert "remains unknown" in answer["fallback"]["note"]
        elif status == "year_unverified":
            assert "returned_periods" not in answer["fallback"]

    def test_keyword_fallback_validates_sources_and_skips_a_second_portal_after_a_match_or_stop(self, api):
        from filtermate_api.accessors.results import OpenDataResult

        accessor, root = api
        calls = []
        stopped = False

        def search(query, *, platform, **kwargs):
            calls.append(platform)
            if stopped:
                raise FilterRejected("did not answer: stopped")
            row = {"id": "dijon", "metadata": {"start": "2025-01-01T10:00:00Z", "end": "2025-12-31"}}
            return OpenDataResult(platform, query, [row], 1)

        accessor.search_open_data = search
        executor = ToolExecutor(chat_tools(), build_handlers(
            accessor, root, platforms=("datagouv", "opendatasoft", "ign_wfs", "same"),
            platform_aliases={"same": "datagouv"}))
        args = {"platform": "datagouv", "query": "Dijon 2025", "fallback": {"platform": "opendatasoft", "year": 2025}}
        for platform, expected in (("open_canada", "not enabled"), ("same", "different"), ("ign_wfs", "CKAN")):
            result = executor.execute(ToolCallPart(platform, SEARCH_DATASETS, dict(args, fallback={"platform": platform, "year": 2025})))
            assert result.is_error and expected in result.content and not calls
        result = executor.execute(ToolCallPart("match", SEARCH_DATASETS, args))
        assert not result.is_error and calls == ["datagouv"]
        assert json.loads(result.content)["fallback"]["status"] == "not_needed"
        stopped = True
        result = executor.execute(ToolCallPart("stop", SEARCH_DATASETS, args))
        assert result.is_error and "stopped" in result.content and calls == ["datagouv", "datagouv"]

    def test_file_check_needs_the_exact_id_url_and_scope(self, api):
        accessor, root = api
        scope = {"platform": "datagouv", "dataset_id": "communes-2026",
                 "area": [1.42, 43.59, 1.44, 43.61], "resource_url": "https://example.org/communes.gpkg"}
        for field in scope:
            failed, reason = run(accessor, root, CHECK_DATASET_FILE, **{key: value for key, value in scope.items() if key != field})
            assert failed and f"$.{field}: required" in reason
        failed, reason = run(accessor, root, CHECK_DATASET_FILE, **dict(scope, platform="opendatasoft"))
        assert failed and "not enabled" in reason and not accessor.calls
        failed, answer = run(accessor, root, CHECK_DATASET_FILE, **scope)
        assert not failed and answer["platform"] == "datagouv"
        assert accessor.calls == [("open_data", {"query": scope["dataset_id"], "platform": "datagouv", "limit": 1,
                                                "area": scope["area"], "resource_url": scope["resource_url"], "extra_domains": ""})]

    def test_embedded_mcp_describes_the_shared_catalogue_tool(self):
        tool = next(spec for spec in chat_tools(chat_descriptions=False) if spec.name == "search_open_data")
        shared = next(spec for spec in load_catalog() if spec.name == tool.name)
        assert tool.description == shared.description and tool.input_schema == shared.input_schema

    def test_imagery_fallback_checks_permissions_and_preserves_the_public_source_name(self, api):
        from filtermate_api.accessors.results import ImagerySearchResult

        accessor, root = api
        called = []
        address = "https://stac.example.org/api?token=SECRET"

        def search(**kwargs):
            called.append(kwargs)
            return ImagerySearchResult(kwargs["platform"], "", requested_bbox=kwargs["bbox"],
                                       fallback={"platform": kwargs["fallback_platform"], "status": "unavailable"})

        accessor.search_imagery = search
        args = {"platform": "earth_search", "fallback_platform": "private_catalogue", "bbox": [4.94, 47.26, 4.96, 47.28]}
        failed, message = run(accessor, root, "search_imagery", **args)
        assert failed and "not enabled" in message and not called
        executor = ToolExecutor(chat_tools(), build_handlers(
            accessor, root, platforms=("earth_search", "private_catalogue"),
            platform_aliases={"private_catalogue": address}))
        result = executor.execute(ToolCallPart("c", "search_imagery", args))
        assert not result.is_error and called[0]["fallback_platform"] == address
        answer = json.loads(result.content)
        assert answer["requested_bbox"] == args["bbox"]
        assert answer["fallback"] == {"platform": "private_catalogue", "status": "unavailable"}
        assert "SECRET" not in result.content

    def test_imagery_check_forwards_assets_only_on_an_enabled_catalogue(self, api):
        from filtermate_api.accessors.results import OpenDataResult

        accessor, root = api
        asked = []

        def search(**kwargs):
            asked.append(kwargs)
            return OpenDataResult(kwargs['platform'], 'scene')

        accessor.search_imagery = search
        box = [4.94, 47.26, 4.96, 47.28]
        urls = ['https://example.org/red.tif', 'https://example.org/nir.tif']
        failed, _ = run(accessor, root, 'search_imagery', platform='copernicus_dataspace', bbox=box, verify_assets=urls)
        assert failed and not asked
        failed, _ = run(accessor, root, 'search_imagery', platform='earth_search', bbox=box, verify_assets=urls)
        assert not failed and asked[0]['verify_assets'] == urls and asked[0]['bbox'] == box

    def test_elevation_is_added_only_from_a_source_the_user_ticked(self, tmp_path):
        accessor, lyon = Accessor(), "POLYGON((4.78 45.7, 4.92 45.7, 4.92 45.8, 4.78 45.8, 4.78 45.7))"
        failed, message = run(accessor, tmp_path, "add_elevation", extent_wkt=lyon, crs="EPSG:4326")
        assert failed and "not enabled" in message and len(accessor.layers) == 1
        asked = []
        accessor.add_elevation = lambda platform, **options: asked.append((platform, options)) \
            or InMemoryAccessor.add_elevation(accessor, platform, **options)
        executor = ToolExecutor(chat_tools(), build_handlers(accessor, tmp_path, platforms=("copernicus_dem",)))
        result = executor.execute(ToolCallPart("c", "add_elevation", {"extent_wkt": lyon, "crs": "EPSG:4326"}))
        answer = json.loads(result.content)
        assert not result.is_error and answer["platform"] == "copernicus_dem" and answer["resolution"] == 30.0
        assert (answer["minimum"], answer["maximum"]) == (150.0, 600.0)  # what the contours are drawn between
        assert "" not in answer.values() and None not in answer.values()  # what the call did not set is not told
        platform, options = asked[0]
        assert platform == "copernicus_dem" and options["extent_wkt"] == lyon and options["resolution"] is None
        for wrong in ({"extent_wkt": lyon, "resolution": 5}, {"extent_wkt": lyon, "resolution": 6000}, {"platform": ""}):
            assert executor.execute(ToolCallPart("c", "add_elevation", wrong)).is_error, wrong  # refused by the schema
        # An address a model would write is no argument of the tool: the call runs, and nothing of it reaches QGIS.
        made = executor.execute(ToolCallPart("c", "add_elevation", {"extent_wkt": lyon, "url": "https://example.org/dem.tif"}))
        assert not made.is_error and len(asked) == 2 and "example.org" not in json.dumps(asked[-1])
        refused = executor.execute(ToolCallPart("c", "add_elevation", {"extent_wkt": lyon, "platform": "earth_search"}))
        assert refused.is_error and "not enabled" in refused.content  # a platform of another kind is not ticked here

    def test_population_is_added_only_from_a_source_the_user_ticked(self, tmp_path):
        accessor, lyon = Accessor(), "POLYGON((4.78 45.7, 4.92 45.7, 4.92 45.8, 4.78 45.8, 4.78 45.7))"
        failed, message = run(accessor, tmp_path, "add_population", extent_wkt=lyon, crs="EPSG:4326")
        assert failed and "not enabled" in message and len(accessor.layers) == 1
        asked = []
        accessor.add_population = lambda platform, **options: asked.append((platform, options)) \
            or InMemoryAccessor.add_population(accessor, platform, **options)
        executor = ToolExecutor(chat_tools(), build_handlers(accessor, tmp_path, platforms=("meta_population",)))
        result = executor.execute(ToolCallPart("c", "add_population", {"extent_wkt": lyon, "crs": "EPSG:4326"}))
        answer = json.loads(result.content)
        assert not result.is_error and answer["platform"] == "meta_population" and answer["total"] == 823263
        assert answer["crs_authid"] == "EPSG:4326" and answer["resolution"] == "about 65 x 93 m"
        assert "" not in answer.values() and None not in answer.values()  # what the call did not set is not told
        platform, options = asked[0]
        assert platform == "meta_population" and options["extent_wkt"] == lyon and options["resolution"] is None
        assert not executor.execute(ToolCallPart("c", "add_population", {"extent_wkt": lyon, "resolution": 1000})).is_error
        assert asked[-1][1]["resolution"] == 1000
        for wrong in ({"extent_wkt": lyon, "resolution": 10}, {"extent_wkt": lyon, "resolution": 20000}, {"platform": ""}):
            assert executor.execute(ToolCallPart("c", "add_population", wrong)).is_error, wrong  # refused by the schema
        # An address a model would write is no argument of the tool: the call runs, and nothing of it reaches QGIS.
        made = executor.execute(ToolCallPart("c", "add_population", {"extent_wkt": lyon, "url": "https://example.org/p.tif"}))
        assert not made.is_error and "example.org" not in json.dumps(asked[-1])
        refused = executor.execute(ToolCallPart("c", "add_population", {"extent_wkt": lyon, "platform": "copernicus_dem"}))
        assert refused.is_error and "not enabled" in refused.content  # a source of another kind is not ticked here

    def test_openstreetmap_features_come_only_from_a_server_the_user_ticked(self, tmp_path):
        accessor, lyon = Accessor(), "POLYGON((4.78 45.7, 4.92 45.7, 4.92 45.8, 4.78 45.8, 4.78 45.7))"
        hospitals = [{"key": "amenity", "value": "hospital"}]
        failed, message = run(accessor, tmp_path, "add_osm_features", tags=hospitals, extent_wkt=lyon, crs="EPSG:4326")
        assert failed and "not enabled" in message and len(accessor.layers) == 1
        asked = []
        accessor.add_osm_features = lambda platform, tags, **options: asked.append((platform, tags, options)) \
            or InMemoryAccessor.add_osm_features(accessor, platform, tags, **options)
        address = "https://overpass.example.org/api/interpreter?key=SECRET"
        executor = ToolExecutor(chat_tools(), build_handlers(
            accessor, tmp_path, platforms=("overpass_de", "overpass_mine_1a2b3c"),
            extra_domains=f"{address}:overpass", platform_aliases={"overpass_mine_1a2b3c": address}))
        result = executor.execute(ToolCallPart("c", "add_osm_features", {
            "tags": hospitals, "extent_wkt": lyon, "crs": "EPSG:4326", "platform": "overpass_de", "geometry": "points"}))
        answer = json.loads(result.content)
        assert not result.is_error and answer["platform"] == "overpass_de" and answer["tags"] == ["amenity=hospital"]
        assert [row["geometry"] for row in answer["layers"]] == ["points"] and answer["feature_count"] == 12
        assert asked[0][0] == "overpass_de" and asked[0][1] == hospitals and asked[0][2]["geometry"] == "points"
        # A server the user added is named by its id: its address, which may hold a key, is what QGIS is given and
        # never what the model reads.
        result = executor.execute(ToolCallPart("c", "add_osm_features", {
            "tags": [{"key": "building"}], "platform": "overpass_mine_1a2b3c"}))
        assert not result.is_error and asked[-1][0] == address and "SECRET" not in result.content
        assert json.loads(result.content)["platform"] == "overpass_mine_1a2b3c"
        assert [row["geometry"] for row in json.loads(result.content)["layers"]] == ["points", "polygons"]
        # The server of the schema's default is not ticked here: refused, with the names of those that are.
        refused = executor.execute(ToolCallPart("c", "add_osm_features", {"tags": [{"key": "building"}]}))
        assert refused.is_error and "not enabled" in refused.content and "overpass_de" in refused.content
        assert "SECRET" not in refused.content and "example.org" not in refused.content
        refused = executor.execute(ToolCallPart("c", "add_osm_features", {"tags": hospitals, "platform": address}))
        assert refused.is_error and "SECRET" not in refused.content.replace(address, "")  # the address is not a name
        for wrong in ({"tags": []}, {}, {"tags": hospitals, "geometry": "areas"}, {"tags": [{"value": "hospital"}]},
                      {"tags": [{"key": "amenity", "value": "x" * 81}]}, {"tags": [{"key": "k", "operator": "~"}]},
                      {"tags": [{"key": f"k{index}"} for index in range(11)]}, {"tags": "amenity=hospital"}):
            call = ToolCallPart("c", "add_osm_features", dict(wrong, platform="overpass_de"))
            assert executor.execute(call).is_error, wrong  # refused by the schema

    def test_the_host_of_a_server_the_user_added_never_comes_back_either(self, tmp_path):
        """A server that cannot be reached is told by its host, not by its address: 'Host x not found'."""
        address = "https://overpass.example.org/api/interpreter?key=SECRET"
        accessor = Accessor()

        def unreachable(platform, tags, **options):
            raise FilterRejected(f"{platform} did not answer: Host overpass.example.org not found; ask another one")
        accessor.add_osm_features = unreachable
        executor = ToolExecutor(chat_tools(), build_handlers(
            accessor, tmp_path, platforms=("overpass_mine_1a2b3c",), extra_domains=f"{address}:overpass",
            platform_aliases={"overpass_mine_1a2b3c": address}))
        refused = executor.execute(ToolCallPart("c", "add_osm_features", {
            "tags": [{"key": "building"}], "platform": "overpass_mine_1a2b3c"}))
        assert refused.is_error and "example.org" not in refused.content and "SECRET" not in refused.content
        assert "overpass_mine_1a2b3c did not answer: Host overpass_mine_1a2b3c not found" in refused.content

    @pytest.mark.parametrize("said, read", [
        # The address the request was sent to: the one the user gave, with a search added, and still its key.
        ("Error transferring https://api.example.org/search?q=Lyon&key=SECRET - server replied: Forbidden",
         "Error transferring mine - server replied: Forbidden"),
        ("see https://API.Example.org:8443/v2/status?key=SECRET.", "see mine"),
        ("https://user:pw@api.example.org/x failed", "mine failed"),
        ("Host api.example.org. not found (api.example.org)", "Host mine not found (mine)"),
        # Another server is another server, whatever its name holds.
        ("https://api.example.org.evil.net/x and https://notapi.example.org/y and myapi.example.org",
         "https://mine.evil.net/x and https://notapi.example.org/y and myapi.example.org"),
    ])
    def test_no_address_of_a_server_the_user_added_comes_back(self, said, read):
        from filtermate_api.agent_tools import _renamed
        assert _renamed(said, "https://api.example.org/search?key=SECRET", "mine") == read

    def test_on_this_machine_only_the_same_port_is_the_same_server(self):
        from filtermate_api.agent_tools import _renamed
        mine = "http://localhost:8080/api/interpreter?key=SECRET"
        assert _renamed("http://localhost:8080/api/status?key=SECRET did not answer", mine, "mine") == "mine did not answer"
        other = "http://localhost:5432/x did not answer; localhost is this machine"
        assert _renamed(other, mine, "mine") == other

    def test_contours_and_a_copy_are_layers_made_of_the_project(self, api):
        accessor, root = api
        error, answer = run(accessor, root, "contour_lines", layer="communes", interval=25, index_interval=100)
        assert not error and (answer["interval"], answer["index_interval"], answer["index_count"]) == (25, 100, 4)
        assert answer["fields"] == ["elevation", "is_index"] and answer["feature_count"] == 18
        error, answer = run(accessor, root, "contour_lines", layer="communes", interval=10)
        assert not error and "index_interval" not in answer and answer["index_count"] == 0
        for wrong in ({"layer": "communes"}, {"layer": "communes", "interval": 0}, {"layer": "communes", "interval": -5},
                      {"layer": "communes", "interval": 25, "index_interval": 0},
                      {"layer": "communes", "interval": 25, "band": 0}):
            assert run(accessor, root, "contour_lines", **wrong)[0] is True, wrong
        assert run(accessor, root, "contour_lines", layer="nope", interval=25)[0] is True
        error, answer = run(accessor, root, "duplicate_layer", layer="communes", name="Ombrage")
        assert not error and answer["name"] == "Ombrage" and answer["layer_id"] != "L1"
        assert run(accessor, root, "duplicate_layer", layer="nope")[0] is True

    def test_the_heights_of_contours_are_values_of_the_project(self, tmp_path):
        accessor = Accessor()
        executor = ToolExecutor(chat_tools(), build_handlers(accessor, tmp_path, share_values=False))
        result = executor.execute(ToolCallPart("c", "contour_lines", {"layer": "communes", "interval": 25}))
        answer = json.loads(result.content)
        assert not result.is_error and "minimum" not in answer and "maximum" not in answer and answer["feature_count"]
        seen = []
        accessor.contour_lines = lambda layer, interval, **options: seen.append(options) \
            or InMemoryAccessor.contour_lines(accessor, layer, interval, **options)
        executor = ToolExecutor(chat_tools(), build_handlers(accessor, tmp_path, share_values=False))
        executor.execute(ToolCallPart("c", "contour_lines", {"layer": "communes", "interval": 25}))
        assert seen[0]["share_values"] is False  # a refusal names no height either: QGIS is told

    def test_the_range_of_a_raster_style_is_a_value_of_the_project(self, tmp_path):
        accessor = Accessor()
        seen = []
        accessor.set_layer_style = lambda layer, mode, **options: seen.append(options) \
            or InMemoryAccessor.set_layer_style(accessor, layer, mode, **options)
        for shared in (False, True):
            executor = ToolExecutor(chat_tools(), build_handlers(accessor, tmp_path, share_values=shared))
            result = executor.execute(ToolCallPart("c", "set_layer_style", {"layer": "communes", "mode": "pseudocolor",
                                                                            "cut": 2}))
            assert not result.is_error and seen[-1]["share_values"] is shared  # QGIS is told, which hides the range

    def test_the_note_on_a_range_left_out_reaches_the_model(self, tmp_path):
        from filtermate_api.accessors import StyleResult
        accessor = Accessor()
        accessor.set_layer_style = lambda layer, mode, **options: StyleResult(
            layer_name=layer, mode=mode, band=1, note="minimum and maximum are not told")
        executor = ToolExecutor(chat_tools(), build_handlers(accessor, tmp_path, share_values=False))
        answer = json.loads(executor.execute(ToolCallPart("c", "set_layer_style", {
            "layer": "communes", "mode": "pseudocolor", "cut": 2})).content)
        assert answer["note"] == "minimum and maximum are not told" and "minimum" not in answer

    def test_a_relief_is_a_style(self, api):
        accessor, root = api
        seen = []
        accessor.set_layer_style = lambda layer, mode, **options: seen.append(options) \
            or InMemoryAccessor.set_layer_style(accessor, layer, mode, **options)
        error, answer = run(accessor, root, "set_layer_style", layer="communes", mode="hillshade", blend="multiply",
                            multidirectional=True, opacity=0.3)
        assert not error and answer == {"layer_name": "communes", "mode": "hillshade", "opacity": 0.3, "blend": "multiply"}
        # The light stays the usual one (QGIS is not told another), the factor is left to the layer.
        assert "azimuth" not in seen[0] and "altitude" not in seen[0]
        assert (seen[0]["z_factor"], seen[0]["multidirectional"]) == (None, True)
        error, answer = run(accessor, root, "set_layer_style", layer="communes", mode="pseudocolor", ramp="Terrain",
                            cut=2, discrete=True, classes=8)
        assert not error and (seen[1]["cut"], seen[1]["discrete"], seen[1]["classes"], seen[1]["blend"]) == (2, True, 8, "")
        error, answer = run(accessor, root, "set_layer_style", layer="communes", mode="rules", rules=[
            {"expression": '"is_index" = 1', "color": "#5b3a1e", "width": 0.6}, {"color": "#a67c52", "width": 0.2}])
        assert not error and [rule.get("width") for rule in seen[2]["rules"]] == [0.6, 0.2]
        error, answer = run(accessor, root, "set_layer_style", layer="communes", mode="keep", blend="overlay")
        assert not error and answer["blend"] == "overlay" and seen[3]["opacity"] is None
        # A light given by a recipe kept before, or by a client that knows it, is followed; one that is none is not.
        assert not run(accessor, root, "set_layer_style", layer="communes", mode="hillshade", azimuth=135, altitude=30)[0]
        assert (seen[4]["azimuth"], seen[4]["altitude"]) == (135.0, 30.0)
        # One that is no angle is refused, not replaced by the usual light without a word.
        for light, word in (({"azimuth": 400}, "azimuth is a number from 0 to 360"),
                            ({"altitude": "high"}, "altitude is a number from 0 to 90"),
                            ({"altitude": 91}, "altitude"), ({"azimuth": True}, "azimuth"),
                            ({"azimuth": float("nan")}, "azimuth"), ({"azimuth": "315"}, "azimuth")):
            error, answer = run(accessor, root, "set_layer_style", layer="communes", mode="hillshade", **light)
            assert error and word in answer, (light, answer)
        assert len(seen) == 5
        for wrong in ({"mode": "hillshade", "z_factor": 0}, {"mode": "pseudocolor", "cut": 50},
                      {"mode": "pseudocolor", "cut": 0}, {"mode": "keep", "blend": "burn"},
                      {"mode": "single", "width": 0}, {"mode": "single", "width": 21},
                      {"mode": "rules", "rules": [{"color": "red", "width": 0}]}):
            assert run(accessor, root, "set_layer_style", layer="communes", **wrong)[0] is True, wrong
        error, answer = run(accessor, root, "set_labels", layer="communes", field="nom", placement="curved")
        assert not error and answer["placement"] == "curved"
        assert run(accessor, root, "set_labels", layer="communes", field="nom", placement="diagonal")[0] is True

    def test_thematic_maps_and_the_look_of_labels_reach_qgis(self, api):
        accessor, root = api
        styles, labels = [], []
        accessor.set_layer_style = lambda layer, mode, **options: styles.append((mode, options)) \
            or InMemoryAccessor.set_layer_style(accessor, layer, mode, **options)
        accessor.set_labels = lambda layer, **options: labels.append(options) \
            or InMemoryAccessor.set_labels(accessor, layer, **options)
        for mode, extra in (("heatmap", {"width": 12, "ramp": "Magma"}), ("point_cluster", {"width": 4}),
                            ("point_displacement", {}), ("proportional", {"field": "pop", "width": 15}),
                            ("dot_density", {"field": "pop", "per_dot": 100}), ("2.5d", {"field": "h", "z_factor": 3}),
                            ("graduated", {"field": "change", "center": 0, "ramp": "RdBu"})):
            error, answer = run(accessor, root, "set_layer_style", layer="communes", mode=mode, **extra)
            assert not error and answer["mode"] == mode, (mode, answer)
            assert all(styles[-1][1][key] == value for key, value in extra.items()), (mode, styles[-1])
        # What the model did not give is passed as None: QGIS keeps its own defaults.
        assert styles[0][1]["per_dot"] is None and styles[0][1]["center"] is None
        error, answer = run(accessor, root, "set_labels", layer="communes", field="nom", placement="perimeter",
                            background="white", background_opacity=0.7, callouts=True, font="Arial", bold=True,
                            wrap=15, priority=8, obstacle=False, visible_from_scale=100000, visible_to_scale=2000)
        assert not error and answer["placement"] == "perimeter"
        assert {key: labels[-1][key] for key in ("background", "background_opacity", "callouts", "font", "bold",
                                                   "wrap", "priority", "obstacle", "visible_to_scale")} == {
            "background": "white", "background_opacity": 0.7, "callouts": True, "font": "Arial", "bold": True,
            "wrap": 15, "priority": 8, "obstacle": False, "visible_to_scale": 2000}
        error, answer = run(accessor, root, "set_labels", layer="communes", field="nom")
        assert not error and "obstacle" not in labels[-1] and "wrap" not in labels[-1]  # QGIS defaults kept
        for wrong in ({"wrap": 2}, {"priority": 11}, {"background_opacity": 2}, {"placement": "spiral"},
                      {"visible_to_scale": 0}):
            assert run(accessor, root, "set_labels", layer="communes", field="nom", **wrong)[0] is True, wrong

    def test_a_basemap_the_user_added_is_named_by_its_id(self, tmp_path):
        accessor, asked = Accessor(), []
        accessor.add_basemap = lambda platform, name="", extra_domains=None: asked.append((platform, extra_domains)) \
            or InMemoryAccessor.add_basemap(accessor, platform, name, extra_domains)
        address = "https://tiles.example.org/{z}/{x}/{y}.png?apikey=abc"
        handlers = build_handlers(accessor, tmp_path, platforms=("xyz_mine_1a2b3c", "carto_light"),
                                  extra_domains=f"{address}:xyz", platform_aliases={"xyz_mine_1a2b3c": address})
        executor = ToolExecutor(chat_tools(), handlers)
        assert not executor.execute(ToolCallPart("c", "add_basemap", {"platform": "xyz_mine_1a2b3c"})).is_error
        assert not executor.execute(ToolCallPart("c", "add_basemap", {"platform": "carto_light"})).is_error
        assert [platform for platform, _ in asked] == [address, "carto_light"]
        refused = executor.execute(ToolCallPart("c", "add_basemap", {"platform": address}))
        assert refused.is_error and "abc" not in refused.content.replace(address, "")  # the address is not a name

    def test_the_address_of_a_service_never_comes_back_to_the_model(self, tmp_path):
        """2026-11-14: the id went in; the address came back in the answer, in a refusal, in the list of a refusal."""
        address = "https://api.example.org/geocode/search?apiKey=SECRET"
        accessor = Accessor()

        def find_place(query, platform="", limit=5, extra_domains=None):
            if query == "down":
                raise FilterRejected(f"{platform.upper()} did not answer: {platform}&q=down timed out")
            return PlacesResult(platform, query, [], 0)
        accessor.find_place = find_place
        handlers = build_handlers(accessor, tmp_path, platforms=("geocoder_mine_1a2b3c",), extra_domains=f"{address}:geocoder",
                                  platform_aliases={"geocoder_mine_1a2b3c": address.lower()})
        executor = ToolExecutor(chat_tools(), handlers)
        found = executor.execute(ToolCallPart("c", "find_place", {"query": "Albi", "platform": "geocoder_mine_1a2b3c"}))
        assert not found.is_error and json.loads(found.content)["platform"] == "geocoder_mine_1a2b3c"
        down = executor.execute(ToolCallPart("c", "find_place", {"query": "down", "platform": "geocoder_mine_1a2b3c"}))
        other = executor.execute(ToolCallPart("c", "find_place", {"query": "Albi", "platform": "photon"}))
        by_address = executor.execute(ToolCallPart("c", "find_place", {"query": "Albi", "platform": address}))
        for refused in (down, other, by_address):
            assert refused.is_error and "secret" not in refused.content.lower().replace(address.lower(), ""), refused.content
        assert "geocoder_mine_1a2b3c did not answer" in down.content and "api.example.org" not in down.content
        assert "Enabled: geocoder_mine_1a2b3c." in other.content

    def test_export_stays_below_the_root(self, api):
        accessor, root = api
        assert run(accessor, root, "export_layers", layers=["a"], subfolder="ok/sub")[0] is False
        assert accessor.calls[-1][1]["folder"].startswith(str(root.resolve()))
        accessor.calls.clear()
        for subfolder in ("../out", "/etc", "a/../../b"):
            assert run(accessor, root, "export_layers", layers=["a"], subfolder=subfolder) == (True, "Invalid subfolder.")
        assert not accessor.calls

    def test_unusable_export_root(self, tmp_path):
        target = tmp_path / "file"
        target.write_text("x")
        assert run(Accessor(), target, "export_layers", layers=["a"]) == (True, "The export folder is not available.")

    @pytest.mark.parametrize("error,fragment", [
        (QGISBusy("task running"), "busy"), (FilterRejected("bad sql"), "bad sql"), (FavoritesUnavailable("later"), "later"),
    ])
    def test_refusals_reach_the_model(self, tmp_path, error, fragment):
        accessor = Accessor(map=error)
        failed, message = run(accessor, tmp_path, "map_context")
        assert failed and fragment in message


@pytest.fixture
def make_client():
    from fastapi.testclient import TestClient
    from filtermate_api.config import APIConfig
    from filtermate_api.server import create_app
    return lambda accessor: TestClient(create_app(APIConfig(), accessor=accessor), base_url="http://127.0.0.1")


class TestRoutes:
    def test_details_keep_default_field_keys_for_rest_clients(self, make_client):
        fields = [{"name": "name", "type": "String", "alias": "", "filterable": True},
                  {"name": "total", "type": "Real", "alias": "Total", "filterable": False}]
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", fields=fields))
        client = make_client(accessor)
        response = client.get("/layers/details", params={"layer": "communes"})
        assert response.status_code == 200 and response.json()["fields"] == fields

    def test_details(self, client):
        response = client.get("/layers/details", params={"layer": "communes"})
        assert response.status_code == 200 and response.json()["layer_kind"] == "vector"
        assert client.get("/layers/details", params={"layer": "absent"}).status_code == 404

    def test_details_by_id_is_not_shadowed(self, client):
        assert client.get("/layers/details", params={"layer": "L1"}).json()["name"] == "communes"

    def test_field_values(self, client):
        response = client.get("/layers/field-values", params={"layer": "communes", "field": "nom"})
        assert response.status_code == 200 and response.json()["field"] == "nom"
        assert client.get("/layers/field-values", params={"layer": "x", "field": "y"}).status_code == 404

    def test_crs_route(self, client):
        assert client.post("/map/crs", json={"crs": "EPSG:2154"}).json()["crs"] == "EPSG:2154"
        assert client.post("/map/crs", json={"crs": "nope"}).status_code == 400
        assert client.post("/map/crs", json={"crs": ""}).status_code == 422

    def test_field_and_join_routes(self, client):
        response = client.post("/layers/fields", json={"layer": "communes", "name": "d", "type": "decimal"})
        assert response.status_code == 200 and response.json()["field"] == "d"
        assert client.post("/layers/fields", json={"layer": "communes", "name": "d", "type": "float"}).status_code == 422
        assert client.post("/layers/fields", json={"layer": "nope", "name": "d"}).status_code == 400
        assert client.post("/layers/join", json={"layer": "communes", "join_layer": "communes", "target_field": "a",
                                                 "join_field": "a"}).status_code == 400
        assert client.post("/layers/join", json={"layer": "communes", "target_field": "a"}).status_code == 422

    def test_official_style_routes(self, client):
        response = client.post("/layers/style/presets", json={})
        assert response.status_code == 200 and response.json()["presets"]
        assert client.post("/layers/style/presets", json={"layer": "communes"}).json()["presets"][0]["table"] == \
            "communes"
        assert client.post("/layers/style/presets", json={"layer": "nope"}).status_code == 400
        response = client.post("/layers/style/preset", json={"layer": "communes", "preset": "ign/bdtopo/classique",
                                                             "variant": "gris"})
        assert response.status_code == 200 and response.json()["preset"] == "ign/bdtopo/classique"
        assert client.post("/layers/style/preset", json={"layer": "communes", "preset": "ign/bdtopo/classique",
                                                         "variant": "sepia"}).status_code == 422
        assert client.post("/layers/style/preset", json={"layer": "communes", "preset": "plan"}).status_code == 400

    def test_form_and_relation_routes(self, client):
        response = client.post("/layers/form", json={"layer": "communes", "fields": [
            {"field": "type", "widget": "value_map", "values": ["A", {"value": "B", "label": "Bâti"}]}]})
        assert response.status_code == 200 and response.json()["fields"][0]["field"] == "type"
        assert client.post("/layers/form", json={"layer": "communes", "fields": []}).status_code == 422
        assert client.post("/layers/form", json={"layer": "communes", "fields": [
            {"field": "a", "widget": "slider"}]}).status_code == 422
        assert client.post("/layers/form", json={"layer": "nope", "fields": [{"field": "a"}]}).status_code == 400
        added = client.post("/project/relations", json={"action": "add", "parent_layer": "communes",
                                                        "parent_field": "insee", "child_layer": "communes",
                                                        "child_field": "parent"})
        assert added.status_code == 200 and added.json()["relation"]["strength"] == "association"
        assert client.post("/project/relations", json={"action": "list"}).json()["relations"]
        assert client.post("/project/relations", json={"action": "drop"}).status_code == 422
        assert client.post("/project/relations", json={"action": "remove", "name": "nope"}).status_code == 400

    def test_bookmark_route(self, client):
        assert client.post("/map/bookmarks", json={"action": "add", "name": "A"}).json()["bookmarks"] == ["A"]
        assert client.post("/map/bookmarks", json={"action": "zoom", "name": "B"}).status_code == 400
        assert client.post("/map/bookmarks", json={"action": "go"}).status_code == 422

    def test_layer_tree_routes(self, client):
        assert client.post("/layers/group", json={"layers": ["communes"], "group": "Base"}).json()["moved"] == ["communes"]
        assert client.post("/layers/group", json={"layers": ["nope"]}).status_code == 400
        assert client.post("/layers/group", json={"layers": []}).status_code == 422
        assert client.post("/layers/rename", json={"layer": "communes", "name": "C"}).json()["previous"] == "communes"
        assert client.post("/layers/rename", json={"layer": "communes", "name": ""}).status_code == 422
        assert client.post("/map/themes", json={"action": "save", "name": "A"}).json()["themes"] == ["A"]
        assert client.post("/map/themes", json={"action": "apply", "name": "B"}).status_code == 400
        assert client.post("/map/themes", json={"action": "erase", "name": "A"}).status_code == 422

    def test_layout_routes(self, client):
        response = client.post("/layouts", json={"name": "Carte", "page": "A3", "orientation": "portrait"})
        assert response.status_code == 200 and response.json()["page"] == "A3"
        assert client.post("/layouts", json={"name": "Carte", "page": "B0"}).status_code == 422
        assert client.post("/layouts", json={"name": ""}).status_code == 422
        assert client.post("/layouts/export", json={"name": "Carte", "subfolder": "../x"}).status_code == 422
        assert client.post("/layouts/export", json={"name": "Carte", "dpi": 1000}).status_code == 422
        assert client.post("/layouts/export", json={"name": "Carte", "format": "tif"}).status_code == 200
        assert client.post("/layouts/export", json={"name": "Carte", "format": "bmp"}).status_code == 422
        atlas = client.post("/layouts/export", json={"name": "Carte", "atlas": True}).json()
        assert atlas["atlas"] and atlas["pages"] == 3 and atlas["path"] == "Carte_atlas"
        assert client.get("/layouts/details", params={"name": "Carte"}).json()["pages"][0]["width_mm"] == 297.0
        response = client.post("/layouts/atlas", json={"layout": "Carte", "coverage_layer": "communes",
                                                       "filter": "\"pop\" > 10"})
        assert response.status_code == 200 and response.json()["atlas"] is True
        assert client.post("/layouts/atlas", json={"layout": "Carte", "coverage_layer": "nope"}).status_code == 400
        assert client.post("/layouts/atlas", json={"layout": "Carte", "margin": 900}).status_code == 422
        edited = client.post("/layouts/edit", json={"layout": "Carte", "changes": [
            {"do": "add_table", "layer": "communes", "columns": ["nom"], "max_rows": 10}]})
        assert edited.status_code == 200 and edited.json()["done"][0]["do"] == "add_table"
        assert client.post("/layouts/edit", json={"layout": "Carte", "changes": [{"do": "nope"}]}).status_code == 422
        assert client.post("/layouts/edit", json={"layout": "Carte", "changes": [
            {"do": "add_text", "text": "a", "font": 3}]}).status_code == 422
        assert client.post("/layouts", json={"name": "T", "template": "Modèle"}).status_code == 200

    def test_layout_manifest_path_is_relative_for_rest_and_chat(self, make_client, tmp_path, monkeypatch):
        from filtermate_api.accessors import LayoutExport

        def export_layout(name, folder, **options):
            target = Path(folder) / "Atlas"
            return LayoutExport(name=name, path=str(target), sources_file=str(target / "filtermate-sources.json"),
                                note="Atlas note", atlas=True, files=2, pages=2)

        accessor = Accessor()
        monkeypatch.setattr(accessor, "export_layout", export_layout)
        response = make_client(accessor).post("/layouts/export", json={"name": "Atlas", "atlas": True})
        assert response.status_code == 200
        error, chat = run(accessor, tmp_path, "export_layout", name="Atlas", atlas=True)
        assert not error
        for result in (response.json(), chat):
            assert result["path"] == "Atlas" and result["sources_file"] == str(Path("Atlas") / "filtermate-sources.json")
            assert result["note"] == "Atlas note" and result["files"] == result["pages"] == 2

    def test_edit_routes(self, client):
        response = client.post("/layers/features/update", json={"layer": "communes", "values": {"a": 1}, "expression": "true"})
        assert response.status_code == 200 and response.json()["changed"] == 1
        assert client.post("/layers/features/update", json={"layer": "communes"}).status_code == 400
        assert client.post("/layers/features/delete", json={"layer": "communes", "expression": "true"}).json()["deleted"] == 1
        response = client.post("/layers/features/add", json={"layer": "communes", "features": [{"wkt": "POINT(1 2)"}]})
        assert response.status_code == 200 and response.json()["added"] == 1
        assert client.post("/layers/features/add", json={"layer": "communes", "features": []}).status_code == 422
        assert client.post("/layers/features/add", json={"layer": "communes", "features": [{"x": 1}]}).status_code == 422

    def test_style_routes(self, client):
        response = client.post("/layers/style", json={"layer": "communes", "mode": "categorized", "field": "nom"})
        assert response.status_code == 200 and response.json()["field"] == "nom"
        assert client.post("/layers/style", json={"layer": "communes", "mode": "x"}).status_code == 422
        assert client.post("/layers/style", json={"layer": "nope", "mode": "single"}).status_code == 400
        # 2026-11-12: NaN / Infinity (sent as JSON literals) and an inverted range are refused
        for body in ('{"layer": "dem", "mode": "gray", "minimum": NaN, "maximum": 10}',
                     '{"layer": "dem", "mode": "gray", "minimum": 0, "maximum": Infinity}',
                     '{"layer": "dem", "mode": "gray", "opacity": NaN}',
                     '{"layer": "dem", "mode": "gray", "minimum": 10, "maximum": 2}',
                     '{"layer": "dem", "mode": "gray", "minimum": 5, "maximum": 5}'):
            response = client.post("/layers/style", content=body, headers={"Content-Type": "application/json"})
            assert response.status_code == 422, body
        response = client.post("/layers/labels", json={"layer": "communes", "field": "nom", "size": 9})
        assert response.status_code == 200 and response.json()["labels"] is True
        assert client.post("/layers/labels", json={"layer": "communes", "size": 100}).status_code == 422
        response = client.post("/layers/style", json={"layer": "communes", "mode": "dot_density", "field": "pop",
                                                      "per_dot": 50})
        assert response.status_code == 200 and response.json()["mode"] == "dot_density"
        assert client.post("/layers/style", json={"layer": "communes", "mode": "graduated", "field": "pop",
                                                  "center": 0}).status_code == 200
        response = client.post("/layers/labels", json={"layer": "communes", "field": "nom", "background": "white",
                                                       "callouts": True, "wrap": 20, "placement": "free"})
        assert response.status_code == 200 and response.json()["placement"] == "free"
        for body in ({"layer": "communes", "visible_from_scale": 1000, "visible_to_scale": 5000},
                     {"layer": "communes", "priority": 11}, {"layer": "communes", "placement": "spiral"}):
            assert client.post("/layers/labels", json=body).status_code == 422, body

    def test_processing_routes(self, client):
        response = client.get("/processing/algorithms", params={"query": "buffer"})
        assert response.status_code == 200 and response.json()["algorithms"][0]["id"] == "native:buffer"
        assert client.get("/processing/algorithms", params={"query": ""}).status_code == 422
        assert client.get("/processing/algorithm", params={"id": "native:buffer"}).json()["name"] == "Buffer"
        assert client.get("/processing/algorithm", params={"id": "gdal:x"}).status_code == 400
        response = client.post("/processing/run", json={"algorithm_id": "native:buffer", "parameters": {"INPUT": "communes"}})
        assert response.status_code == 200 and response.json()["layers"][0]["layer_kind"] == "vector"
        assert client.post("/processing/run", json={"algorithm_id": "native:buffer", "other": 1}).status_code == 422

    def test_statistics_sample_identify(self, client):
        response = client.post("/layers/statistics", json={"layer": "communes", "field": "pop", "group_by": "dept"})
        assert response.status_code == 200 and response.json()["group_by"] == "dept"
        assert client.post("/layers/statistics", json={"layer": "x"}).status_code == 404
        assert client.post("/layers/statistics", json={"layer": "communes", "measure": "volume"}).status_code == 422
        assert client.post("/layers/statistics", json={"layer": "communes", "other": 1}).status_code == 422
        response = client.post("/layers/sample", json={"layer": "communes", "limit": 2, "fields": ["nom"]})
        assert response.status_code == 200 and response.json()["layer_name"] == "communes"
        assert client.post("/layers/sample", json={"layer": "x"}).status_code == 404
        assert client.post("/layers/sample", json={"layer": "communes", "limit": 21}).status_code == 422
        response = client.post("/map/identify", json={"x": 1.5, "y": 43.6, "crs": "EPSG:4326"})
        assert response.status_code == 200 and response.json()["crs"] == "EPSG:4326"
        assert client.post("/map/identify", json={"x": 1e10, "y": 0}).status_code == 422
        assert client.post("/map/identify", json={"x": 0, "y": 0, "layers": ["x"]}).status_code in (400, 404, 409, 422)

    @pytest.mark.parametrize("limit", [0, 201])
    def test_field_values_limit(self, client, limit):
        params = {"layer": "communes", "field": "nom", "limit": limit}
        assert client.get("/layers/field-values", params=params).status_code == 422

    def test_preview(self, client):
        response = client.post("/filters/preview", json={"layer_name": "communes", "expression": "a = 1"})
        assert response.status_code == 200 and response.json()["valid"] is True
        assert client.post("/filters/preview", json={"layer_name": "x", "expression": "a"}).status_code == 404
        assert client.post("/filters/preview", json={"layer_name": "communes", "expression": ""}).status_code == 422

    def test_driving_routes(self, client):
        assert client.post("/map/zoom", json={"layer": "communes"}).status_code == 200
        assert client.post("/map/zoom", json={"layer": "absent"}).status_code == 400
        assert client.post("/layers/select", json={"layer": "communes", "expression": '"a"=1'}).json()["selected_count"] == 3
        assert client.post("/layers/visibility", json={"layers": ["communes"], "visible": True}).json()["done"] == ["communes"]
        added = client.post("/layers/add", json={"source": "/data/a.gpkg", "name": "a"})
        assert added.status_code == 200 and added.json()["name"] == "a"
        assert "replacement_source" not in added.json()
        assert client.post("/layers/add", json={"source": "/data/a.gpkg", "kind": "cube"}).status_code == 422
        assert client.post("/open-data/search", json={"query": "communes"}).json()["count"] == 0
        assert client.post("/open-data/search", json={"query": ""}).status_code == 422
        assert client.get("/open-data/search", params={"query": "x"}).status_code == 405  # a page cannot trigger it
        assert client.post("/layers/remove", json={"layers": ["a"]}).json()["done"] == ["a"]
        assert client.post("/layers/add-service", json={"platform": "ign_wfs", "typename": "A:b"}).json()["provider_type"] == "WFS"
        assert client.post("/open-data/imagery", json={"bbox": [1, 2, 3, 4]}).status_code == 200
        assert client.post("/open-data/imagery", json={"bbox": [1, 2]}).status_code == 422

    def test_map_context(self, client):
        response = client.get("/map/context")
        assert response.status_code == 200 and response.json()["available"] is False

    @pytest.mark.parametrize("route, request_body", [
        ("/layers/add", {"source": "https://example.org/stops.geojson"}),
        ("/layers/add-service", {"platform": "ign_wfs", "typename": "stops"}),
    ])
    def test_acquisition_routes_require_catalogue_evidence_for_a_replacement(self, client, route, request_body):
        reference = {"platform": "datagouv", "id": "earlier-stops", "bbox": [4, 47, 5, 48]}
        response = client.post(route, json=dict(request_body, fallback_from=reference))
        assert response.status_code == 400 and "catalogue results" in response.json()["detail"]
        response = client.post(route, json=dict(request_body, fallback_from=dict(reference, bbox=[4, 47])))
        assert response.status_code == 422

    def test_file_replacement_route_returns_observed_source_evidence(self, make_client):
        accessor = Accessor()
        source = {"id": "replacement", "catalogue_fallback": {"reference": {"id": "earlier", "platform": "datagouv"}}}
        accessor.add_layer = lambda *_args, **_kwargs: AddedCatalogueLayer("L2", "replacement", "ogr", replacement_source=source)
        response = make_client(accessor).post("/layers/add", json={
            "source": "https://example.org/stops.geojson", "fallback_from": {"platform": "datagouv", "id": "earlier"},
        })
        assert response.status_code == 200 and response.json()["replacement_source"] == source

    def test_scoped_open_data_route(self, make_client):
        from filtermate_api.accessors.results import OpenDataResult

        bbox = [4.9985, 47.238, 5.033, 47.269]
        query = "BDTOPO_V3:batiment"
        observation = {"status": "sample_readable", "features_read": 1}
        accessor = Accessor(open_data=OpenDataResult("ign_wfs", query, [{"id": query, "availability": observation}], 1))
        client = make_client(accessor)
        payload = {"query": query, "platform": "ign_wfs", "area": bbox}
        response = client.post("/open-data/search", json=payload)
        assert response.status_code == 200 and response.json()["datasets"][0]["availability"] == observation
        assert accessor.calls[-1][1]["area"] == bbox
        assert client.post("/open-data/search", json=dict(payload, area=[4.9985, 47.238])).status_code == 422
        file_url = "https://example.org/stops.geojson"
        assert client.post("/open-data/search", json=dict(payload, platform="datagouv", query="stops",
                                                          resource_url=file_url)).status_code == 200
        assert accessor.calls[-1][1]["resource_url"] == file_url

    def test_imagery_route_accepts_up_to_two_assets_for_a_check(self, client):
        box = [4.94, 47.26, 4.96, 47.28]
        urls = [f'https://example.org/{band}.tif' for band in ('red', 'nir', 'blue')]
        assert client.post('/open-data/imagery', json={'bbox': box, 'verify_assets': urls[:2]}).status_code == 200
        assert client.post('/open-data/imagery', json={'bbox': box, 'verify_assets': urls}).status_code == 422

    def test_cross_filter_gives_the_measures_of_rasters_and_point_clouds(self, make_client):
        measures = {"dem": {"unit": "pixels", "kept": 50, "of": 100, "note": "estimated"},
                    "lidar": {"unit": "points", "kept": None, "of": 9}}
        client = make_client(Accessor(cross_filter=CrossFilterResult(filtered=["dem", "lidar"], measures=measures)))
        response = client.post("/filters/cross", json={"source_layer": "communes", "target_layers": ["dem", "lidar"]})
        assert response.status_code == 200, response.text
        assert response.json()["measures"] == measures and response.json()["kept"] == {}

    def test_rejection_is_a_400(self, make_client):
        client = make_client(Accessor(preview=FilterRejected("not a vector layer")))
        response = client.post("/filters/preview", json={"layer_name": "mnt", "expression": "a"})
        assert response.status_code == 400 and "not a vector layer" in response.text


def test_details_serialize_nested_values():
    details = LayerDetails("L", "n", "raster", bands=[{"band": 1, "name": "a", "classes": [{"value": 1, "label": "x"}]}],
                           pixel_size=0.25)
    assert replace(details, name="m").bands[0]["classes"][0]["label"] == "x"


def test_catalog_agrees_with_the_mcp_server():
    """Fails when a tool changes in filtermate_api/mcp/server.py and scripts/export_agent_tools.py was not run."""
    pytest.importorskip("mcp")
    import importlib.util
    spec = importlib.util.spec_from_file_location("export_agent_tools", ROOT / "scripts" / "export_agent_tools.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def shape(schema):
        """What a change in a tool alters, without what depends on the pydantic version."""
        return {"required": sorted(schema.get("required", [])), "properties": sorted(schema.get("properties", {})),
                "descriptions": {name: item.get("description") for name, item in schema.get("properties", {}).items()}}

    fresh = {entry["name"]: entry for entry in module.catalog_entries()}
    stored = {tool.name: tool for tool in load_catalog()}
    assert set(fresh) == set(stored)
    for name, tool in stored.items():
        assert fresh[name]["description"] == tool.description, name
        assert shape(fresh[name]["input_schema"]) == shape(tool.input_schema), name
        assert (fresh[name]["read_only"], fresh[name]["destructive"], fresh[name]["idempotent"]) == (
            tool.read_only, tool.destructive, tool.idempotent), name


class TestRestFiltersArePlainClauses:
    """REST and the stdio MCP server, which relays to it, take the filters the chat takes."""

    @pytest.mark.parametrize("route", ["/filters/apply", "/filters/preview"])
    @pytest.mark.parametrize("expression", [
        "1=1; DROP TABLE communes", "\"pop\" > (SELECT max(pop) FROM x)", "$$; DROP TABLE x; $$",
        "E'\\x27; DROP TABLE x'", "pg_sleep(10) IS NULL", "\"pop\" > 1 -- comment", "$area > 1e6",
    ])
    def test_refused_before_qgis(self, route, expression, make_client):
        calls = []

        class Watching(Accessor):
            def apply_filter(self, *args, **kwargs):
                calls.append(args)
                return True

            def preview_filter(self, *args, **kwargs):
                calls.append(args)
                return None

        response = make_client(Watching()).post(route, json={"layer_name": "communes", "expression": expression})
        assert response.status_code == 400 and "plain WHERE clause" in response.json()["detail"] and not calls

    def test_a_plain_filter_passes(self, make_client):
        response = make_client(Accessor()).post("/filters/apply", json={"layer_name": "communes", "expression": '"pop" > 1000 AND "nom" LIKE \'A%\''})
        assert response.status_code != 400, response.text


class TestLayerListing:
    """What list_layers and filter_state give the model: what it asked for, long filters cut."""

    def test_kind_name_and_limit(self):
        from filtermate_api.layer_listing import select_layers
        rows = [{"name": "Routes A", "layer_kind": "vector"}, {"name": "MNT", "layer_kind": "raster"},
                {"name": "routes B", "layer_kind": "vector"}]
        assert [row["name"] for row in select_layers(rows, kind="vector")["layers"]] == ["Routes A", "routes B"]
        assert [row["name"] for row in select_layers(rows, name_contains="ROUTES")["layers"]] == ["Routes A", "routes B"]
        cut = select_layers(rows, limit=1)
        assert len(cut["layers"]) == 1 and cut["more"] == 2 and "limit" in cut["note"]
        assert "more" not in select_layers(rows)

    def test_a_long_filter_is_cut_with_its_length(self):
        from filtermate_api.layer_listing import MAX_FILTER_CHARS, select_layers
        long = "x = 1 OR " * 100
        row = select_layers([{"name": "a", "active_filter_expression": long}])["layers"][0]
        assert len(row["active_filter_expression"]) == MAX_FILTER_CHARS + 1 and row["active_filter_expression_length"] == len(long)

    def test_the_chat_tools_take_the_same_arguments(self, tmp_path):
        accessor = Accessor()
        error, answer = run(accessor, tmp_path, "list_layers", kind="raster")
        assert not error and answer == {"layers": []}
        error, answer = run(accessor, tmp_path, "list_layers", name_contains="commu")
        assert not error and [row["name"] for row in answer["layers"]] == ["communes"]

    def test_filter_state_cuts_a_long_subset(self, tmp_path):
        accessor = Accessor(state=[FilteredLayer("L1", "communes", "vector", subset="a" * 900)])
        error, answer = run(accessor, tmp_path, "filter_state")
        assert not error and answer["layers"][0]["subset_length"] == 900


class TestCombinedFilters:
    """operator on apply_filter: the new condition with the current filter, never a copy of it by the model."""

    def test_the_combination_puts_each_side_in_parentheses(self):
        from filtermate_api.filter_combine import combined
        assert combined("a = 1 OR b = 2", "c = 3", "AND") == ("(a = 1 OR b = 2) AND (c = 3)", "")
        assert combined("a = 1", "c = 3", "AND NOT") == ("(a = 1) AND NOT (c = 3)", "")
        assert combined("a = 1", "c = 3", None) == ("c = 3", "a = 1")  # replaced, and said so
        assert combined("", "c = 3", "OR") == ("c = 3", "")
        with pytest.raises(ValueError):
            combined("a = 1", "c = 3", "XOR")

    def test_and_not_without_a_filter_removes_the_condition_from_the_layer(self):
        """2026-11-12: it applied the condition, the opposite of what AND NOT asks."""
        from filtermate_api.filter_combine import combined
        assert combined("", "\"class\" = 'major'", "AND NOT") == ("NOT (\n\"class\" = 'major'\n)", "")
        assert combined(None, "c = 3", "and not") == ("NOT (\nc = 3\n)", "")
        # 2026-11-12 (review): a trailing comment no longer swallows the closing parenthesis
        assert combined("", "c = 3 -- the note", "AND NOT") == ("NOT (\nc = 3 -- the note\n)", "")
        assert combined("", "c = 3", "AND") == ("c = 3", "")

    def test_an_empty_condition_keeps_the_filter(self):
        """2026-11-12: it gave "(a = 1) AND ()"."""
        from filtermate_api.filter_combine import combined
        assert combined("a = 1", "  ", "AND") == ("a = 1", "")
        assert combined("a = 1", "", "AND NOT") == ("a = 1", "")
        assert combined("", "", "AND NOT") == ("", "")

    def test_the_chat_excludes_from_an_unfiltered_layer(self, tmp_path):
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type="postgres", subset=""))
        error, answer = run(accessor, tmp_path, "apply_filter", layer_name="communes",
                            expression="\"class\" = 'major'", operator="AND NOT")
        assert not error and answer["expression"] == "NOT (\n\"class\" = 'major'\n)"
        assert accessor._active["communes"] == answer["expression"]

    def test_rest_and_not_on_an_unfiltered_layer_excludes(self, make_client):
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type="postgres", subset=""))
        response = make_client(accessor).post("/filters/apply", json={
            "layer_name": "communes", "expression": "\"class\" = 'major'", "operator": "AND NOT"})
        assert response.status_code == 200, response.text
        assert response.json()["expression"] == "NOT (\n\"class\" = 'major'\n)"

    def test_the_chat_narrows_a_filtered_layer(self, tmp_path):
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type="postgres", subset='"pop" > 10'))
        error, answer = run(accessor, tmp_path, "apply_filter", layer_name="communes", expression="\"dept\" = '31'",
                            operator="AND")
        assert not error and answer["expression"] == "(\"pop\" > 10) AND (\"dept\" = '31')"
        assert accessor._active["communes"] == answer["expression"] and "replaced_filter" not in answer

    def test_a_replacement_says_what_it_removed(self, tmp_path):
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type="postgres", subset='"pop" > 10'))
        error, answer = run(accessor, tmp_path, "apply_filter", layer_name="communes", expression="\"dept\" = '31'")
        assert not error and answer["replaced_filter"] == '"pop" > 10' and answer["expression"] == "\"dept\" = '31'"

    def test_a_replacement_stays_in_the_work_area_of_a_web_service_layer(self, tmp_path, make_client):
        """2026-12-25: a cross filter wrote a list of keys over the cut; the next filter was asked of the whole service."""
        area = "intersects_bbox($geometry, geom_from_wkt('POLYGON((0 0, 10 0, 10 20, 0 20, 0 0))'))"
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type="WFS", subset='"id" IN (1, 2)'))
        accessor.work_area_cut = lambda layer: area if layer == "communes" else ""
        error, answer = run(accessor, tmp_path, "apply_filter", layer_name="communes", expression="\"dept\" = '31'")
        assert not error and answer["expression"] == f"(\"dept\" = '31') AND {area}"
        assert accessor._active["communes"] == answer["expression"] and answer["replaced_filter"] == '"id" IN (1, 2)'
        response = make_client(accessor).post("/filters/apply", json={"layer_name": "communes", "expression": "\"dept\" = '31'"})
        assert response.status_code == 200 and response.json()["expression"] == answer["expression"], response.text

    def test_rest_combines_and_checks_only_the_new_condition(self, make_client):
        accessor = Accessor(describe=LayerDetails("L1", "communes", "vector", provider_type="postgres", subset='"pop" > 10'))
        response = make_client(accessor).post("/filters/apply", json={
            "layer_name": "communes", "expression": "\"dept\" = '31'", "operator": "AND"})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["expression"] == "(\"pop\" > 10) AND (\"dept\" = '31')" and body["replaced_filter"] == ""
        refused = make_client(accessor).post("/filters/apply", json={
            "layer_name": "communes", "expression": "1=1; DROP TABLE x", "operator": "AND"})
        assert refused.status_code == 400


class TestSaveFavoriteTool:
    def test_native_mcp_saves_favorites_without_exposing_chat_only_tools(self, tmp_path):
        from core.agent.mcp_server import McpProtocol, RequestHead
        accessor = Accessor()
        accessor.apply_filter("communes", '"pop" > 10', source="test")
        tools = tuple(tool for tool in chat_tools() if not tool.chat_only)
        executor = ToolExecutor(tools, build_handlers(accessor, tmp_path))
        protocol = McpProtocol(lambda: tools, lambda spec, arguments, client: executor.execute(
            ToolCallPart("mcp", spec.name, arguments)), "FilterMate", "test")

        def request(method, params):
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
            return json.loads(protocol.handle(RequestHead("POST", "/mcp", {}, 0, len(body)), body).body)["result"]

        listed = {tool["name"] for tool in request("tools/list", {})["tools"]}
        assert "save_favorite" in listed
        assert not ({"open_layout", "preview_atlas", "flash_features", "set_active_layer", "show_message"} & listed)
        result = request("tools/call", {"name": "save_favorite", "arguments": {"name": "Kept externally"}})
        assert not result["isError"]
        saved = json.loads(result["content"][0]["text"])["favorite"]
        assert saved["name"] == "Kept externally" and saved["expression"] == '"pop" > 10'

    def test_saves_the_active_filter_under_a_name(self, tmp_path):
        accessor = Accessor()
        accessor.apply_filter("communes", '"pop" > 10', source="test")

        error, answer = run(accessor, tmp_path, "save_favorite", name="Big", description="big ones")

        assert not error, answer
        assert answer["favorite"]["name"] == "Big"
        assert answer["favorite"]["layer_name"] == "communes"
        assert answer["favorite"]["expression"] == '"pop" > 10'
        assert answer["favorite"]["favorite_id"]

    def test_without_an_active_filter_it_fails(self, tmp_path):
        error, message = run(Accessor(), tmp_path, "save_favorite", name="Big")

        assert error and "filter" in str(message)

    def test_a_duplicate_name_fails(self, tmp_path):
        accessor = Accessor()
        accessor.apply_filter("communes", '"pop" > 10', source="test")
        run(accessor, tmp_path, "save_favorite", name="Big")

        error, message = run(accessor, tmp_path, "save_favorite", name="Big")

        assert error and "already" in str(message)

    def test_a_blank_name_fails(self, tmp_path):
        accessor = Accessor()
        accessor.apply_filter("communes", '"pop" > 10', source="test")

        error, message = run(accessor, tmp_path, "save_favorite", name="   ")

        assert error and "name" in str(message)
