# -*- coding: utf-8 -*-
"""Which Processing algorithms a model may run (core/agent/processing_policy.py) and what its formulas may hold."""
import pytest

from core.agent.processing_policy import (
    CHECKED_TYPES, DENIED, INTERPOLATION_TYPES, VALUE_ALGORITHMS, forced_values, matches, named_layer_destinations,
    normalize_proposal, refusal,
    restore_enum_parameters,
)
from core.agent.sql_guard import expression_problem, processing_expression_problem

pytestmark = pytest.mark.unit

BUFFER = [("INPUT", "source", False), ("DISTANCE", "distance", False), ("OUTPUT", "sink", False)]


def test_replay_resolves_reordered_enum_choices_and_keeps_their_selection_order():
    original = {"STATISTICS": [2, 0], "STRATEGY": 1, "COUNT": 4}
    selections = {"STATISTICS": [{"index": 2, "label": "Mean"}, {"index": 0, "label": "Count"}],
                  "STRATEGY": [{"index": 1, "label": "Fastest"}]}
    definitions = {"STATISTICS": (["Median", "Count", "Sum", "Mean"], True),
                   "STRATEGY": (["Fastest", "Shortest"], False)}
    assert restore_enum_parameters(original, selections, definitions) == (
        {"STATISTICS": [3, 1], "STRATEGY": 0, "COUNT": 4}, [])
    assert restore_enum_parameters(original, {}, definitions) == (original, [])
    assert original["STATISTICS"] == [2, 0]


@pytest.mark.parametrize("options,multiple,selected", [
    (["Count", "Median"], True, [{"index": 1, "label": "Mean"}]),
    (["Mean", "Median", "Mean"], True, [{"index": 1, "label": "Mean"}]),
    (["Count", "Mean"], False, [{"index": 1, "label": "Mean"}, {"index": 0, "label": "Count"}]),
    (["Count", "Mean"], True, [{"index": 1, "label": None}]),
])
def test_replay_leaves_unavailable_or_ambiguous_enum_choices_for_review(options, multiple, selected):
    values = {"STATISTICS": [1], "NAME": "Zone"}
    assert restore_enum_parameters(values, {"STATISTICS": selected}, {"STATISTICS": (options, multiple)}) == (
        {"NAME": "Zone"}, ["STATISTICS"])


def test_an_algorithm_of_qgis_that_makes_a_layer_runs():
    assert refusal("native:buffer", "native", BUFFER) == ""
    assert refusal("qgis:regularpoints", "qgis", [("EXTENT", "extent", False), ("OUTPUT", "sink", False)]) == ""
    assert refusal("native:rastercalc", "native", [("LAYERS", "multilayer", False), ("OUTPUT", "rasterDestination", False)]) == ""


def test_chain_diagnostic_identifies_misplaced_inputs_and_preserves_a_valid_link():
    steps = [{"id": "buffer", "algorithm_id": "native:buffer", "parameters": {"INPUT": "roads", "DISTANCE": 25}},
             {"id": "centroids", "algorithm_id": "native:centroids",
              "parameters": {"INPUT": {"step": "buffer", "output": "OUTPUT"}}}]
    with pytest.raises(ValueError) as failure:
        normalize_proposal({"steps": steps, "algorithm_id": "native:buffer", "parameters": {"DISTANCE": 50},
                            "names": {"INPUT": "roads"}})
    message = str(failure.value)
    assert "remove these top-level fields: parameters, names" in message and '"INPUT": {"step":' in message
    assert normalize_proposal({"steps": steps, "algorithm_id": "native:buffer"}) == {"steps": steps}


def test_layout_misidentified_as_a_processing_step_points_to_the_review_field():
    first = {"id": "overlay", "algorithm_id": "native:intersection"}
    steps = [first, {"id": "map", "algorithm_id": "qgis:Create_layout"}]
    with pytest.raises(ValueError, match="use algorithm_id, parameters and layout_name without steps"):
        normalize_proposal({"steps": steps, "parameters": {"overlay": {"INPUT": "Parcels"}}})
    steps[1]["algorithm_id"] = "model:create_layout"
    assert normalize_proposal({"steps": steps}) == {"steps": steps}


def test_one_processing_step_preserves_its_output_name_and_layout():
    parameters = {"INPUT": "Buildings", "OVERLAY": "Zoning"}
    step = {"algorithm_id": "native:intersection", "id": "overlay",
            "parameters": parameters, "names": {"OUTPUT": "Exposed buildings"}}
    proposal = {"algorithm_id": step["algorithm_id"], "parameters": parameters,
                "steps": [step], "layout_name": "Map of exposed buildings"}
    assert normalize_proposal(proposal) == {
        "algorithm_id": step["algorithm_id"], "parameters": parameters,
        "names": step["names"], "layout_name": proposal["layout_name"]}
    with pytest.raises(ValueError, match="conflicts.*parameters"):
        normalize_proposal(dict(proposal, parameters=dict(parameters, OVERLAY="Other")))
    with pytest.raises(ValueError, match="algorithm_id in the step"):
        normalize_proposal(dict(proposal, steps=[dict(step, algorithm_id="")]))


def test_empty_steps_preserve_a_single_proposal_but_do_not_define_a_chain():
    separate = {"algorithm_id": "native:intersection", "layout_name": "Exposure map",
                "parameters": {"INPUT": "Buildings", "OVERLAY": "Zoning"}}
    assert normalize_proposal(dict(separate, steps=[])) == separate
    with pytest.raises(ValueError, match="Give algorithm_id, steps or a complete top-level service_area"):
        normalize_proposal({"steps": []})
    with pytest.raises(ValueError, match="algorithm_id in the step"):
        normalize_proposal(dict(separate, steps=[{"id": "overlay"}]))


def test_plain_output_labels_only_name_managed_layer_destinations():
    given = {"OUTPUT": "Altitude moyenne", "FILE_OUTPUT": "table", "INPUT": "communes"}
    assert named_layer_destinations(given, {"OTHER": "Other layer"}, ("OUTPUT",)) == (
        dict(given, OUTPUT=True), {"OUTPUT": "Altitude moyenne", "OTHER": "Other layer"})
    assert given["OUTPUT"] == "Altitude moyenne"
    for value in ("../terrain", "terrain.gpkg", "memory:", "/tmp/result", "TEMPORARY_OUTPUT"):
        parameters = dict(given, OUTPUT=value)
        assert named_layer_destinations(parameters, {}, ("OUTPUT",)) == (parameters, {})
    with pytest.raises(ValueError, match="conflicts with names.OUTPUT"):
        named_layer_destinations(given, {"OUTPUT": "Other name"}, ("OUTPUT",))


def test_nested_service_area_is_normalized_only_when_both_layer_references_agree():
    service_area = {"network": "Routes", "origin": {"x": 700000, "y": 6600000, "crs": "EPSG:2154"},
                    "minutes": 10, "speed_kmh": 4.5, "snap_metres": 30}
    look_up = {"Routes": "roads_1", "roads_1": "roads_1", "roads_2": "roads_2"}.get
    proposal = {"parameters": {"service_area": service_area, "input_layer": "roads_1"},
                "layout_name": "Walking access"}
    assert normalize_proposal(proposal, resolve_network=look_up) == {
        "service_area": service_area, "layout_name": "Walking access"}
    assert normalize_proposal({"parameters": {"service_area": service_area}}) == {"service_area": service_area}
    with pytest.raises(ValueError, match="different Processing algorithm"):
        normalize_proposal(dict(proposal, algorithm_id="native:buffer"), resolve_network=look_up)
    with pytest.raises(ValueError, match="Use the layer ID"):
        normalize_proposal(proposal, resolve_network={"roads_1": "roads_1"}.get)
    with pytest.raises(ValueError, match="same unique project layer"):
        normalize_proposal({"parameters": dict(proposal["parameters"], input_layer="roads_2")}, resolve_network=look_up)
    with pytest.raises(ValueError, match="Unknown fields beside service_area"):
        normalize_proposal({"parameters": dict(proposal["parameters"], DISTANCE=100)}, resolve_network=look_up)
    with pytest.raises(ValueError, match="Give algorithm_id, steps or a complete top-level service_area"):
        normalize_proposal({"parameters": {"input_layer": "roads_1"}})


def test_repeated_service_area_inputs_preserve_exact_origin_and_distance():
    service_area = {"network": "Routes", "origin": {"x": 700000, "y": 6600000, "crs": "EPSG:2154"},
                    "minutes": 10, "speed_kmh": 4.5, "snap_metres": 30}
    look_up = {"Routes": "roads_1", "roads_1": "roads_1"}.get
    repeated = {"minutes": 10, "input_layer": "roads_1", "origin_x": "700000", "origin_y": 6600000,
                "speed_kmh": 4.5, "snap_tolerance_metres": 30}
    proposal = {"algorithm_id": "native:serviceareafrompoint", "parameters": repeated, "service_area": service_area}
    assert normalize_proposal(proposal, resolve_network=look_up) == {"service_area": service_area}
    assert normalize_proposal(dict(proposal, parameters=dict(repeated, origin={"x": 700000})),
                              resolve_network=look_up) == {"service_area": service_area}
    with pytest.raises(ValueError, match="including the origin CRS"):
        normalize_proposal(dict(proposal, service_area={}), resolve_network=look_up)
    for fields, reason in (({"origin_y": 660000}, r"disagree on origin\.y"),
                           ({"origin": {"crs": "EPSG:4326"}}, r"disagree on origin\.crs"),
                           ({"snap_tolerance_m": 20}, "disagree on snap_metres"),
                           ({"input_layer": "Another network"}, "same unique project layer"),
                           ({"INPUT": "Routes"}, "Unknown service-area field INPUT"),
                           ({"origin_y": True}, r"Invalid service-area field origin\.y")):
        with pytest.raises(ValueError, match=reason):
            normalize_proposal(dict(proposal, parameters=dict(repeated, **fields)), resolve_network=look_up)


def test_service_area_uses_the_exact_point_from_the_current_request():
    service_area = {"network": "Routes", "origin": "request_point", "minutes": 10, "speed_kmh": 4.5}
    request = "Depuis +7.000001e5,6600000.25 [epsg:2154] sur le réseau Routes."
    proposal = normalize_proposal({"service_area": service_area}, request_text=request)
    assert proposal["service_area"]["origin"] == {"x": 700000.1, "y": 6600000.25, "crs": "EPSG:2154"}
    assert service_area["origin"] == "request_point"


@pytest.mark.parametrize("request_text", ["", "700000,6600000", "1, 2, 3, 4 [EPSG:2154]",
                                          "700000,6600000 [EPSG:2154] ou 700000,6600001 [EPSG:2154]"])
def test_service_area_does_not_infer_a_request_point_from_an_unspecified_or_ambiguous_request(request_text):
    service_area = {"network": "Routes", "origin": "request_point", "minutes": 10, "speed_kmh": 4.5}
    with pytest.raises(ValueError, match="one unambiguous"):
        normalize_proposal({"service_area": service_area}, request_text=request_text)


@pytest.mark.parametrize("provider", ["gdal", "grass", "saga", "pdal", "script", "model", "project", "filtermate"])
def test_registered_providers_use_the_same_parameter_and_output_rules(provider):
    assert refusal(f"{provider}:x", provider, BUFFER) == ''
    assert 'makes no layer' in refusal(f"{provider}:x", provider, [("INPUT", "source", False)])
    assert 'provider' in refusal('x', '', BUFFER)


def test_what_makes_no_layer_is_refused():
    # truncate, selection, projection, index, import into a database: they act in place
    for algorithm, parameters in (("native:truncatetable", [("INPUT", "vector", False)]),
                                  ("native:selectbyexpression", [("INPUT", "vector", False), ("EXPRESSION", "expression", False)]),
                                  ("native:definecurrentprojection", [("INPUT", "vector", False), ("CRS", "crs", False)]),
                                  ("native:createspatialindex", [("INPUT", "vector", False)])):
        assert "makes no layer" in refusal(algorithm, "native", parameters), algorithm


def test_values_algorithms_run_without_a_layer():
    assert refusal("native:rasterlayerproperties", "native", [("INPUT", "raster", False)]) == ""
    assert "native:basicstatisticsforfields" in VALUE_ALGORITHMS


def test_code_sql_and_network_are_refused_by_name():
    for algorithm in ("qgis:executesql", "qgis:advancedpythonfieldcalculator", "native:postgisexecuteandloadsql",
                      "native:httprequest", "native:zonalstatistics"):
        assert algorithm in DENIED
        assert refusal(algorithm, algorithm.split(":")[0], BUFFER) != ""


def test_files_connections_and_layouts():
    assert "writes a file" in refusal("native:package", "native", [("LAYERS", "multilayer", False),
                                                                    ("OUTPUT", "fileDestination", False)])
    # an optional file output stays unset: the algorithm runs
    assert refusal("native:listuniquevalues", "native", [("INPUT", "source", False),
                                                         ("OUTPUT_HTML_FILE", "fileDestination", True)]) == ""
    for kind in ("file", "providerconnection", "layout", "fields_mapping", "aggregates", "execute_sql"):
        assert kind in refusal("native:x", "native", [(kind.upper(), kind, False), ("OUTPUT", "sink", False)]), kind
        assert refusal("native:x", "native", [(kind.upper(), kind, True), ("OUTPUT", "sink", False)]) == "", kind


# Types of the parameters of the algorithms allowed in QGIS 3.44.6, besides layers, extents, points, CRS, formulas,
# options and destinations; then simple ones that exist in other versions.
PLAIN = ["number", "field", "string", "boolean", "distance", "band", "area", "scale", "matrix", "duration",
         "raster_calc_expression", "relief_colors", "meshdatasetgroups", "meshdatasettime", "color", "datetime", "range",
         "geometry", "volume", "attribute", "pointcloudattribute"]


@pytest.mark.parametrize("kind", PLAIN + ["idw_interpolation_data", "source", "multilayer", "extent", "point", "crs",
                                          "expression", "enum"])
def test_known_types_are_given(kind):
    assert refusal("native:x", "native", [("P", kind, False), ("OUTPUT", "sink", False)]) == ""


@pytest.mark.parametrize("kind", ["coordinateoperation", "alignrasterlayers", "annotation", "a_type_of_tomorrow",
                                  "dxflayers", "tininputlayers", "vectortilewriterlayers"])
def test_a_type_not_known_as_safe_is_refused_when_required_and_left_unset_when_optional(kind):
    # A PROJ operation names a grid by path or URL; other types carry paths or layers outside the project.
    assert kind in refusal("native:x", "native", [("P", kind, False), ("OUTPUT", "sink", False)])
    assert refusal("native:x", "native", [("P", kind, True), ("OUTPUT", "sink", False)]) == ""


def test_interpolations_run_their_rows_are_rewritten_by_the_adapter():
    idw = [("INTERPOLATION_DATA", "idw_interpolation_data", False), ("DISTANCE_COEFFICIENT", "number", False),
           ("EXTENT", "extent", False), ("PIXEL_SIZE", "number", False), ("OUTPUT", "rasterDestination", False)]
    assert refusal("qgis:idwinterpolation", "qgis", idw) == ""


def test_the_types_qgis_4_gave_to_a_pixel_size_and_to_the_rows_of_an_interpolation_are_known():
    """2026-11-14: unknown here, a heatmap was refused in QGIS 4.2 and the interpolations in 4.3."""
    heat = [("INPUT", "source", False), ("RADIUS", "distance", False), ("PIXEL_SIZE", "heatmappixelsize", False),
            ("OUTPUT", "rasterDestination", False)]
    assert refusal("native:heatmapkerneldensityestimation", "native", heat) == ""
    tin = [("INTERPOLATION_DATA", "interpolationdata", False), ("EXTENT", "extent", False),
           ("PIXEL_SIZE", "interpolationpixelsize", False), ("OUTPUT", "rasterDestination", False)]
    assert refusal("native:tininterpolation", "native", tin) == ""
    assert {"interpolationdata", "idw_interpolation_data"} <= INTERPOLATION_TYPES <= CHECKED_TYPES


def test_what_sends_data_out_is_refused_by_name():
    for algorithm in ("native:batchnominatimgeocoder", "native:openurl"):
        assert algorithm in DENIED
        assert refusal(algorithm, "native", BUFFER)


def test_the_sources_of_the_layers_are_not_made_a_layer_the_model_reads():
    """native:exportlayersinformation makes a layer (so the rule alone let it run) of the source of each layer."""
    parameters = [("LAYERS", "multilayer", False), ("OUTPUT", "sink", False)]
    assert refusal("native:exportlayersinformation", "native", parameters) != ""
    assert refusal("native:buffer", "native", BUFFER) == ""


def test_a_merge_runs_without_the_sources_of_its_layers():
    """2026-11-13, seen in QGIS 3.44: native:mergevectorlayers adds "layer" and "path" to its output, the path the
    source of each layer (a folder of this machine, the host and the user of a database), which the model then reads.
    ADD_SOURCE_FIELDS turns them off: FilterMate sets it, and refuses the algorithm where QGIS has no such option."""
    merge = [("LAYERS", "multilayer", False), ("CRS", "crs", True), ("OUTPUT", "sink", False)]
    assert refusal("native:mergevectorlayers", "native", merge + [("ADD_SOURCE_FIELDS", "boolean", True)]) == ""
    assert forced_values("native:mergevectorlayers") == {"ADD_SOURCE_FIELDS": False}
    assert "source" in refusal("native:mergevectorlayers", "native", merge)
    assert forced_values("native:buffer") == {}


def test_a_refusal_by_name_says_what_the_algorithm_does():
    """Every one read "it runs code, SQL or a network request written by the model": wrong for those that write in
    place or make a layer of the sources, and the model then looks for code it never wrote."""
    in_place = refusal("native:zonalstatistics", "native", BUFFER)
    sources = refusal("native:exportlayersinformation", "native", BUFFER)
    assert "in place" in in_place and "SQL" not in in_place
    assert "source" in sources and "SQL" not in sources
    assert "SQL" in refusal("qgis:executesql", "qgis", BUFFER)
    assert "request" in refusal("native:httprequest", "native", BUFFER)
    assert all(refusal(algorithm, "native", BUFFER) for algorithm in DENIED)


def test_deprecated():
    assert "deprecated" in refusal("native:old", "native", BUFFER, deprecated=True)


def test_search_words():
    assert matches("join location", ["native:joinattributesbylocation", "Join attributes by location"])
    assert matches("BUFFER", ["native:buffer"]) and not matches("buffer voronoi", ["native:buffer"])


@pytest.mark.parametrize("formula", ['"pop" * 2', "sqrt($area) / 10", "round(\"surface\" / 10000, 2)",
                                     "buffer($geometry, 10)", "if(\"pop\" > 5, 'big', 'small')", "x(centroid($geometry))"])
def test_formulas_that_compute(formula):
    assert processing_expression_problem(formula) == ""


@pytest.mark.parametrize("formula", ["env('HOME')", "eval('1')", "file_exists('/etc/passwd')",
                                     "aggregate('communes', 'sum', \"pop\")", "get_feature('a', 'b', 1)",
                                     "sqlite_fetch_and_increment('/tmp/x', 't', 'id', 'k', 'a', map('s', '1'))",
                                     "load_layer('/tmp/a.shp', 'ogr')", "\"a\"(1)"])
def test_formulas_that_read_or_write_elsewhere(formula):
    assert processing_expression_problem(formula)


def test_the_selection_list_stays_narrower():
    assert expression_problem("sqrt($area)") and not processing_expression_problem("sqrt($area)")


def test_model_expressions_only_gain_their_declared_variables():
    assert processing_expression_problem('@DISTANCE * 2')
    assert not processing_expression_problem('@DISTANCE * 2', variables={'@DISTANCE'})
    assert processing_expression_problem("env('HOME')", variables={'@DISTANCE'})
    assert processing_expression_problem('@project_path', variables={'@DISTANCE'})


# --- what reaches a program outside QGIS (audit of 2026-11-30) ---------------------------------------------------------

@pytest.mark.parametrize("provider, outside", [
    ("native", False), ("qgis", False), ("3d", False), ("model", False), ("project", False),
    ("gdal", True), ("grass", True), ("grass7", True), ("saga", True), ("sagang", True), ("otb", True), ("pdal", True),
    ("script", True), ("r", True), ("some_plugin", True), ("", True),
])
def test_only_the_algorithms_of_qgis_itself_run_inside_it(provider, outside):
    from core.agent.processing_policy import runs_outside

    assert runs_outside(provider) is outside


@pytest.mark.parametrize("value", [
    None, "", True, 0, 12, -3.5, "name", "field_1", "DN", "elev.tif", "2026-11-30T10:00:00", "#ff8800", "EPSG:2154",
    ["a", "b_2"], [1, 2.5], [[0, 1, "x"], [2, 3, "y"]],
])
def test_a_number_a_flag_or_a_simple_name_may_go_outside(value):
    from core.agent.processing_policy import outside_value_problem

    assert outside_value_problem(value) == ""


@pytest.mark.parametrize("value", [
    "1=1$(touch /tmp/pwn)",            # grass:v.extract writes "where" into a /bin/sh script between double quotes
    "a`id`", 'a" ; rm -rf ~ ; "', "a\\", "a\nb",
    "ELEV --config GDAL_HTTP_PROXY x",  # gdal:contour splits FIELD_NAME into arguments
    "--optfile", "-sql", "pop > 100", "a b", "%USERPROFILE%", "a&b", "a|b", "a;b", "a'b", "x" * 200,
    ["ok", "not ok"], [["a", "$(x)"]], {"a": 1}, object(),
])
def test_what_a_command_line_would_read_stays_inside(value):
    from core.agent.processing_policy import outside_value_problem

    assert "outside QGIS" in outside_value_problem(value)
