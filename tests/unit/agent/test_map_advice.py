# -*- coding: utf-8 -*-
"""What the agent offers after a request that changed the map (core/agent/map_advice.py)."""
import pytest

from core.agent import map_advice as advice

pytestmark = pytest.mark.unit


def row(layer_id, kind="vector", geometry="polygon", **more):
    return {"layer_id": layer_id, "name": layer_id.title(), "layer_kind": kind, "geometry": geometry, "visible": True,
            "group": "", "feature_count": 40, "color": "", "labels": False, "name_field": "", **more}


def test_nothing_to_offer_on_a_map_in_order():
    rows = [row("points", geometry="point", color="#2a78d6"), row("lines", geometry="line", color="#eb6834"),
            row("areas", geometry="polygon", color="#1baf7a"), row("relief", "raster", ""),
            row("basemap", "raster", "", backdrop=True)]
    assert advice.suggestions(rows) == []


def test_a_better_crs_comes_first_and_is_only_named():
    found = advice.suggestions([row("areas")], {"crs": "EPSG:2154", "name": "RGF93 / Lambert-93", "current": "EPSG:3857"})
    assert found == [advice.Suggestion(advice.CRS, "crs:EPSG:2154", ("RGF93 / Lambert-93",), "EPSG:2154")]


def test_each_suggestion_is_offered_once_in_a_conversation():
    crs = {"crs": "EPSG:2154", "name": "Lambert-93"}
    assert advice.suggestions([row("a")], crs, offered={"crs:EPSG:2154"}) == []
    assert advice.suggestions([row("a")], crs, offered={"crs:EPSG:3035"})  # another CRS is another suggestion


def test_layers_out_of_the_order_of_their_kinds_are_offered_an_order():
    rows = [row("areas", geometry="polygon"), row("points", geometry="point")]
    assert [item.kind for item in advice.suggestions(rows)] == [advice.ORDER]
    assert advice.disordered(rows) and not advice.disordered(rows[::-1])
    grouped = [row("areas", geometry="polygon", group="Base"), row("points", geometry="point")]
    assert not advice.disordered(grouped)  # what is in a group is the user's own order
    hidden = [row("areas", geometry="polygon", visible=False), row("points", geometry="point")]
    assert not advice.disordered(hidden)
    assert not advice.disordered([row("table", geometry="")] + [row("points", geometry="point")])


def test_labels_are_offered_for_a_layer_just_added_with_a_few_named_features():
    rows = [row("hospitals", geometry="point", name_field="name", feature_count=29)]
    found = advice.suggestions(rows, added={"hospitals"})
    assert found == [advice.Suggestion(advice.LABELS, "labels:hospitals", ("Hospitals",), "name", ("hospitals",))]
    assert advice.suggestions(rows, added=set()) == []  # a layer of the user is not offered labels unasked
    assert advice.suggestions([row("h", geometry="point", name_field="name", labels=True)], added={"h"}) == []
    assert advice.suggestions([row("h", geometry="point", name_field="name", feature_count=5000)], added={"h"}) == []
    assert advice.suggestions([row("h", geometry="point", feature_count=10)], added={"h"}) == []


def test_two_layers_in_one_colour_are_offered_a_palette():
    rows = [row("towns", geometry="point", color="#eb6834"), row("roads", geometry="line", color="#2a78d6"),
            row("rivers", geometry="line", color="#2b79d7")]
    found = advice.suggestions(rows)
    assert [(item.kind, item.names) for item in found] == [(advice.CLASH, ("Roads", "Rivers"))]
    assert advice.suggestions([row("a", color="#2a78d6", visible=False), row("b", color="#2a78d6")]) == []


def test_at_most_three_and_in_the_order_crs_order_labels_clash():
    rows = [row("areas", geometry="polygon", color="#2a78d6"),
            row("hospitals", geometry="point", name_field="name", color="#2a78d6")]
    found = advice.suggestions(rows, {"crs": "EPSG:2154", "name": "Lambert-93"}, added={"hospitals"})
    assert [item.kind for item in found] == [advice.CRS, advice.ORDER, advice.LABELS]
    assert len(found) == advice.MAX_SUGGESTIONS


def test_the_field_of_names():
    assert advice.name_field(["fid", "NAME", "osm_id"]) == "NAME" and advice.name_field(["id", "code"]) == ""
    assert advice.name_field(["nom", "name"]) == "name"


def test_no_order_is_suggested_when_the_user_drew_their_own():
    rows = [row("areas", geometry="polygon"), row("points", geometry="point")]
    assert [item.kind for item in advice.suggestions(rows)] == [advice.ORDER]
    assert advice.suggestions(rows, custom_order=True) == []


def test_two_layers_on_one_palette_are_not_a_clash():
    rows = [row("a", geometry="point", color="#2a78d6", single=False), row("b", geometry="point", color="#2a78d6",
                                                                        single=False)]
    assert advice.suggestions(rows) == []
    assert [item.kind for item in advice.suggestions([row("a", geometry="point", color="#2a78d6"),
                                                       row("b", geometry="point", color="#2a78d6")])] == [advice.CLASH]


def test_a_suggestion_about_layers_knows_their_ids():
    rows = [row("hospitals", geometry="point", name_field="name")]
    assert advice.suggestions(rows, added={"hospitals"})[0].ids == ("hospitals",)
