# -*- coding: utf-8 -*-
"""One catalog of the filter options: predicates (with BBOX), combine operators, buffer types."""
import json
import re
from pathlib import Path

import pytest

from filtermate_core.domain.filter_options import (
    BUFFER_TYPES,
    COMBINE_OPERATORS,
    PREDICATE_LABELS,
    buffer_type_index,
    predicate,
    sql_predicate_call,
)

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
CATALOG = "filtermate_core/domain/filter_options.py"
# A list of labels written by hand: a row of quoted labels, or one of them as an item of a list.
HAND_LISTS = (
    re.compile(r"""[\(\[]\s*["']Intersect["']\s*,\s*["']Contain"""),
    re.compile(r"""["']Are within["']\s*[,\)\]]"""),
)
# A label given to ``_tr`` is a word to translate, written out for the catalogues to find it
# (``ui/widgets/spatial_row.predicate_word``): no list of the predicates there are.
TRANSLATED = re.compile(r"""_tr\(\s*["'][^"']+["']\s*\)""")


def test_the_listed_labels_keep_their_indexes_and_end_with_bbox():
    assert PREDICATE_LABELS == ("Intersect", "Contain", "Disjoint", "Equal", "Touch", "Overlap",
                                "Are within", "Cross", "BBOX")


def test_a_predicate_is_found_by_label_alias_sql_name_or_index():
    assert predicate("Are within") is predicate("within") is predicate("ST_Within") is predicate(6)
    assert predicate(8).label == "BBOX" and predicate("bbox").qgis_code is None


def test_covers_and_coveredby_are_known_but_not_listed():
    assert predicate("covers").sql == "ST_Covers" and "covers" not in PREDICATE_LABELS


def test_an_unknown_predicate_is_refused():
    with pytest.raises(ValueError):
        predicate("Near")


def test_a_predicate_call_is_written_per_dialect():
    assert sql_predicate_call("ST_Intersects", "t.geom", "s.geom", "postgresql") == "ST_Intersects(t.geom, s.geom)"
    assert sql_predicate_call("BBOX", "t.geom", "s.geom", "postgresql") == "(t.geom && s.geom)"
    assert sql_predicate_call("BBOX", "t.geom", "s.geom", "spatialite") == "MbrIntersects(t.geom, s.geom)"


def test_operators_and_buffer_types():
    assert COMBINE_OPERATORS == ("AND", "AND NOT", "OR")
    assert [buffer_type_index(label) for label in BUFFER_TYPES] == [0, 1, 2]


def test_no_module_keeps_its_own_list_of_predicates():
    offenders = []
    for folder in ("ui", "adapters", "core", "filtermate_api", "filtermate_core"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            name = path.relative_to(ROOT).as_posix()
            if name == CATALOG:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if any(pattern.search(TRANSLATED.sub("_tr()", line)) for pattern in HAND_LISTS):
                    offenders.append(f"{name}:{number}")
    assert offenders == []


def _predicate_arguments(node):
    """Every ``predicates`` argument of the tools of the agent."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "predicates" and isinstance(value, dict) and "items" in value:
                yield value
            else:
                yield from _predicate_arguments(value)
    elif isinstance(node, list):
        for item in node:
            yield from _predicate_arguments(item)


def test_the_tools_of_the_agent_offer_the_catalog_predicates():
    catalog = json.loads((ROOT / "core" / "agent" / "tool_catalog.json").read_text(encoding="utf-8"))
    arguments = list(_predicate_arguments(catalog))
    assert len(arguments) == 2  # cross_filter and geometry_filter
    for argument in arguments:
        assert argument["items"]["enum"] == list(PREDICATE_LABELS)
        assert argument["maxItems"] == len(PREDICATE_LABELS)
        assert "BBOX = the bounding boxes meet" in argument["description"]


def test_the_widget_tool_of_the_agent_takes_every_predicate_of_the_catalog():
    from core.agent.tool_catalog import CHAT_ONLY, CREATE_WIDGET
    schema = next(tool for tool in CHAT_ONLY if tool.name == CREATE_WIDGET).input_schema
    predicates = schema["properties"]["predicates"]
    assert predicates["items"]["enum"] == list(PREDICATE_LABELS)
    assert predicates["maxItems"] == len(PREDICATE_LABELS)


def test_the_agent_makes_a_spatial_filter_under_its_own_name():
    """It was made as "cross", the spatial list of 5.1.5, until 21/12/2026: that name is still taken (a recipe saved
    before says it) and handed as the one of today, and no longer said to the model."""
    from core.agent.tool_catalog import CHAT_ONLY, CREATE_WIDGET, current_values, documented_arguments
    schema = next(tool for tool in CHAT_ONLY if tool.name == CREATE_WIDGET).input_schema
    kinds = schema["properties"]["kind"]["enum"]
    assert "spatial" in kinds and "cross" not in kinds
    asked = {"kind": "cross", "layer": "zones", "targets": ["cables"]}
    assert current_values(CREATE_WIDGET, asked) == {"kind": "spatial", "layer": "zones", "targets": ["cables"]}
    assert list(current_values(CREATE_WIDGET, asked)) == list(asked) and asked["kind"] == "cross"
    assert documented_arguments(CREATE_WIDGET, dict(asked, module_id="m1")) == {
        "kind": "spatial", "layer": "zones", "targets": ["cables"], "module": "m1"}
    today = {"kind": "spatial", "layer": "zones"}
    assert current_values(CREATE_WIDGET, today) is today and current_values("apply_filter", asked) is asked
    assert current_values(CREATE_WIDGET, {"kind": ["cross"]}) == {"kind": ["cross"]}  # refused by the schema, as it is


def test_only_some_providers_read_a_rectangle_by_the_box_of_the_features():
    from filtermate_core.domain.filter_options import reads_rectangles_by_box
    assert all(reads_rectangles_by_box(key) for key in ("memory", "postgres", "spatialite", "Memory"))
    # OGR (GeoPackage, Shapefile, GeoJSON...) gives a rectangle the features whose SHAPE meets it (GDAL); what a
    # provider not named here does is not known, so it is not read by rectangle either.
    assert not any(reads_rectangles_by_box(key) for key in ("ogr", "WFS", "oapif", "mssql", "", None))


def test_the_box_of_a_feature_is_compared_through_its_bounds():
    from filtermate_core.domain.filter_options import box_expression
    assert box_expression(0.0, -1.5, 11.0, 1.0) == (
        "x_min($geometry) <= 11.0 AND x_max($geometry) >= 0.0 AND y_min($geometry) <= 1.0 AND y_max($geometry) >= -1.5")


@pytest.mark.parametrize("bounds", [(float("nan"), 0, 1, 1), (0, 0, float("inf"), 1), (0, float("-inf"), 1, 1)])
def test_a_rectangle_without_finite_bounds_has_no_expression(bounds):
    from filtermate_core.domain.filter_options import box_expression
    assert box_expression(*bounds) is None
