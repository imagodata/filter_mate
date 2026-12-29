# -*- coding: utf-8 -*-
import json

import pytest

from core.agent.project_summary import (
    CHANGES_HEADER, CUSTOM_ORDER_HEADER, HEADER, LAYERS_HEADER, LIKELY, LINKS_HEADER, MAX_LAYERS, MAX_LINKS, NOW_HEADER, UNCHANGED,
    project_changes, project_state, project_summary, project_update)
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import AgentSession

pytestmark = pytest.mark.unit


def test_layers_counts_filters_and_selection():
    text = project_summary([{"name": "communes", "layer_kind": "vector", "feature_count": 586,
                             "active_filter_expression": '"population" > 10000'},
                            {"name": "MNT", "layer_kind": "raster", "feature_count": -1}],
                           [{"name": "routes", "selected_count": 3}])
    assert text.splitlines() == [HEADER, LAYERS_HEADER, '- communes (vector, 586 features, filter: "population" > 10000)',
                                 "- MNT (raster)", "Selected: routes (3)"]


def test_objects_drawn_in_the_dock_get_a_line():
    view = {"drawn_objects": [{"name": "ortho", "count": 4}, {"name": "empty", "count": 0}, "not a row"]}
    text = project_summary([{"name": "ortho", "layer_kind": "raster"}], [], view)
    assert text.splitlines()[-1] == "Objects drawn in the dock: ortho (4)"
    assert "Objects drawn" not in project_summary([{"name": "ortho", "layer_kind": "raster"}])
    # before what changed since the last answer, which stays last
    before = project_state([{"layer_id": "o", "name": "ortho"}])
    lines = project_summary([{"layer_id": "o", "name": "ortho"}, {"layer_id": "n", "name": "bati"}], [], view,
                            before=before).splitlines()
    assert lines[-3:] == ["Objects drawn in the dock: ortho (4)", CHANGES_HEADER, "- layers added: bati"]


def test_bounded():
    rows = [{"name": f"l{n}", "layer_kind": "vector", "active_filter_expression": "x" * 500} for n in range(80)]
    text = project_summary(rows)
    assert f"and {80 - MAX_LAYERS} more layers" in text and len(text) < 6000 and "Selected: nothing" in text


def test_no_layer_no_summary():
    assert project_summary([]) == ""


def test_the_summary_follows_the_request_in_its_message():
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [], "S")
    session.add_user_text("garde les communes", "Project when...")
    content = json.loads(session.next_request().body)["messages"][-1]["content"]
    assert [block["text"] for block in content] == ["garde les communes", "Project when..."]
    session.add_user_text("encore")
    assert len(session.messages[-1].parts) == 1  # no context, no empty block


VIEW = {"available": True, "project_crs": "EPSG:2154", "canvas_crs": "EPSG:2154", "scale": 24999.6,
        "extent": [569000.4, 6270000.0, 580000.0, 6280000.2], "active_layer_name": "communes"}


def test_the_map_and_the_place_of_each_layer():
    text = project_summary([{"name": "communes", "layer_kind": "vector", "feature_count": 586, "crs_authid": "EPSG:2154"},
                            {"name": "ortho", "layer_kind": "raster", "crs_authid": "EPSG:4326", "group": "Fonds",
                             "visible": False}], view=VIEW)
    assert text.splitlines()[1:5] == [
        "Map: CRS EPSG:2154, scale 1:25000, visible extent xmin ymin xmax ymax = 569000 6270000 580000 6280000, "
        "active layer: communes", LAYERS_HEADER,
        "- communes (vector, 586 features)", "- ortho (raster, EPSG:4326, group: Fonds, hidden)"]


def _estimate_class():
    """``Estimate`` of adapters/qgis/feature_count.py, the module loaded alone (the package ``adapters`` needs QGIS)."""
    import importlib.util
    import pathlib
    path = pathlib.Path(__file__).resolve().parents[3] / "adapters" / "qgis" / "feature_count.py"
    spec = importlib.util.spec_from_file_location("fm_feature_count_estimate_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Estimate


def test_a_count_postgresql_only_estimates_is_said_so():
    """The ``reltuples`` of a table opened with estimated metadata (``feature_count.Estimate``), in the rows read in
    QGIS: « ≈ » (23/12/2026)."""
    Estimate = _estimate_class()
    text = project_summary([{"name": "zones", "layer_kind": "vector", "feature_count": Estimate(1200)},
                            {"name": "trees", "layer_kind": "vector", "feature_count": 7}], view=VIEW)
    assert "- zones (vector, ≈ 1200 features)" in text and "- trees (vector, 7 features)" in text


def test_a_view_in_degrees_keeps_its_decimals_and_names_its_crs():
    view = {**VIEW, "canvas_crs": "EPSG:4326", "extent": [1.3, 43.5, 1.5, 43.7]}
    line = project_summary([{"name": "a"}], view=view).splitlines()[1]
    assert "visible extent (EPSG:4326) xmin ymin xmax ymax = 1.30000 43.50000 1.50000 43.70000" in line


def test_without_a_canvas_only_the_crs():
    text = project_summary([{"name": "a"}], view={"available": False, "project_crs": "EPSG:2154",
                                                  "extent": [0, 0, 1, 1], "scale": 5.0})
    assert text.splitlines()[1] == "Map: CRS EPSG:2154"
    assert "Map:" not in project_summary([{"name": "a"}], view={"available": False})
    bad = project_summary([{"name": "a"}], view={**VIEW, "extent": [0, float("nan"), 1, 1], "scale": float("inf")})
    assert bad.splitlines()[1] == "Map: CRS EPSG:2154, active layer: communes"


def _rows(**changes):
    rows = {"c": {"layer_id": "c", "name": "communes", "active_filter_expression": ""},
            "r": {"layer_id": "r", "name": "routes", "active_filter_expression": '"type" = 1'},
            "o": {"layer_id": "o", "name": "ortho", "visible": False}}
    for key, change in changes.items():
        rows[key] = None if change is None else {**rows.get(key, {"layer_id": key, "name": key}), **change}
    return [row for row in rows.values() if row is not None]


def test_what_changed_since_the_last_answer():
    before = project_state(_rows(), [{"layer_id": "c", "name": "communes", "selected_count": 3},
                                     {"layer_id": "r", "name": "routes", "selected_count": 1}], VIEW)
    rows = _rows(c={"active_filter_expression": '"pop" > 5'}, r={"active_filter_expression": ""},
                 o={"visible": True}, n={"name": "bati"})
    selections = [{"layer_id": "c", "name": "communes", "selected_count": 7}]
    view = {**VIEW, "active_layer_name": "routes", "extent": [569000.4, 6270000.0, 590000.0, 6280000.2]}
    assert project_changes(before, project_state(rows, selections, view)) == [
        "- layers added: bati", "- filter changed: communes", "- filter removed: routes", "- now shown: ortho",
        "- selection changed: communes (7 selected)", "- selection cleared: routes", "- active layer is now: routes",
        "- the map view moved: visible extent xmin ymin xmax ymax = 569000 6270000 590000 6280000"]
    text = project_summary(rows, selections, view, before=before)
    assert text.splitlines()[-9] == CHANGES_HEADER and text.endswith("6270000 590000 6280000")


def test_nothing_changed_nothing_said():
    before = project_state(_rows(), [], VIEW)
    assert project_changes(before, project_state(_rows(), [], dict(VIEW))) == []
    assert CHANGES_HEADER not in project_summary(_rows(), [], VIEW, before=before)
    # a removed layer is said once, not again as a selection cleared
    gone = project_changes(project_state(_rows(), [{"layer_id": "r", "name": "routes", "selected_count": 1}], VIEW),
                           project_state(_rows(r=None), [], VIEW))
    assert gone == ["- layers removed: routes"]


def test_changes_are_bounded():
    before = project_state([{"layer_id": str(n), "name": f"l{n}"} for n in range(40)])
    lines = project_changes(before, project_state([{"layer_id": "x", "name": "x"}]))
    assert lines == ["- layers added: x", "- layers removed: l0, l1, l2, l3, l4 and 35 more"]


def test_the_fields_of_the_active_layer_are_said():
    """The quality gate of the token diet (2026-11-17): without them, qwen3:8b guessed "dep" for the field "dept"."""
    view = {**VIEW, "active_fields": ["nom", "insee", "population", "dept"]}
    text = project_summary(_rows(), [], view)
    assert "Fields of the active layer: nom, insee, population, dept" in text.splitlines()
    assert "Fields of the active layer" not in project_summary(_rows(), [], VIEW)


def test_many_fields_are_bounded():
    from core.agent.project_summary import MAX_FIELDS
    view = {**VIEW, "active_fields": [f"f{index}" for index in range(MAX_FIELDS + 7)]}
    line = next(line for line in project_summary(_rows(), [], view).splitlines() if line.startswith("Fields"))
    assert line.endswith("and 7 more") and f"f{MAX_FIELDS - 1}," not in line.split(", ")[-1]


def test_another_active_layer_comes_with_its_fields():
    before = project_state(_rows(), [], {**VIEW, "active_fields": ["nom"]})
    after = project_state(_rows(), [], {**VIEW, "active_layer_name": "routes", "active_fields": ["type", "nom"]})
    assert project_changes(before, after) == ["- active layer is now: routes (fields: type, nom)"]
    same = project_state(_rows(), [], {**VIEW, "active_fields": ["nom"]})
    assert project_changes(before, same) == []  # the same layer, the same fields: nothing to say


# The audit of 2026-11-18: what the full state showed and the update did not say, so the model went on with the
# first state it had read (a name, a CRS, coordinates, a field that is no more).
def _state(rows=None, **view):
    return project_state(rows if rows is not None else _rows(), [], {**VIEW, **view})


def test_a_renamed_layer_is_said_by_its_old_and_new_name():
    renamed = _rows(c={"name": "villages"})
    assert project_changes(_state(), _state(renamed)) == ["- layers renamed: communes -> villages"]
    # the active layer renamed is one layer: said once, not as another active layer
    before = _state(active_layer_id="c")
    after = _state(renamed, active_layer_id="c", active_layer_name="villages")
    assert project_changes(before, after) == ["- layers renamed: communes -> villages"]


def test_a_new_project_crs_is_said_and_so_is_a_canvas_in_another_crs():
    assert project_changes(_state(), _state(project_crs="EPSG:4326", canvas_crs="EPSG:4326")) == [
        "- project CRS is now: EPSG:4326"]
    assert project_changes(_state(), _state(canvas_crs="EPSG:3857")) == ["- map canvas CRS is now: EPSG:3857"]
    assert project_changes(_state(), _state()) == []
    # no CRS read at one end: nothing to compare
    assert not any("CRS" in line for line in project_changes(project_state(_rows(), [], {}), _state()))


def test_the_new_view_comes_with_its_coordinates():
    lines = project_changes(_state(), _state(extent=[1.0, 43.0, 2.5, 44.25], project_crs="EPSG:4326",
                                             canvas_crs="EPSG:4326"))
    assert lines == ["- project CRS is now: EPSG:4326",
                     "- the map view moved: visible extent xmin ymin xmax ymax = 1.00000 43.00000 2.50000 44.25000"]
    other = project_changes(_state(), _state(extent=[0.0, 0.0, 10.0, 10.0], canvas_crs="EPSG:4326"))
    assert other[-1].startswith("- the map view moved: visible extent (EPSG:4326) xmin")


def test_an_active_layer_cleared_is_said():
    assert project_changes(_state(), _state(active_layer_name="")) == ["- no active layer now"]
    assert project_changes(_state(active_layer_name=""), _state(active_layer_name="")) == []


def test_fields_added_or_removed_on_the_active_layer_are_said():
    before = _state(active_fields=["nom", "pop"])
    assert project_changes(before, _state(active_fields=["nom", "pop", "dept"])) == [
        "- fields of the active layer are now: nom, pop, dept"]


def test_the_update_after_a_rename_and_a_new_crs_says_both():
    """The scenario of the audit: roads renamed streets, the project passed to EPSG:4326, parcels added."""
    from core.agent.project_summary import project_update
    before = project_state([{"layer_id": "a", "name": "roads"}], [], {**VIEW})
    rows = [{"layer_id": "a", "name": "streets"}, {"layer_id": "b", "name": "parcels"}]
    text = project_update(rows, [], {**VIEW, "project_crs": "EPSG:4326", "canvas_crs": "EPSG:4326"}, before)
    assert text.splitlines() == [CHANGES_HEADER, "- layers added: parcels", "- layers renamed: roads -> streets",
                                 "- project CRS is now: EPSG:4326", "As they are now:", "- streets (layer)",
                                 "- parcels (layer)"]


def test_a_rename_keeps_its_new_name_whole_on_each_side():
    """Review 2026-11-18: the entry went through the cut of 100 characters of the names: two names of 60 characters
    lost the end of the new one, and an old name of 100 lost the new one altogether."""
    from core.agent.project_summary import project_update
    old, new = "BD TOPO batiments Toulouse Metropole filtre par commune 2024 v3", "Batiments de Toulouse Metropole " \
        "renommes pour la carte"
    before = project_state([{"layer_id": "a", "name": old}], [], VIEW)
    text = project_update([{"layer_id": "a", "name": new}], [], VIEW, before)
    assert f"-> {new}" in text and old[:60] in text
    huge = "O" * 100
    before = project_state([{"layer_id": "a", "name": huge}], [], VIEW)
    line = project_changes(before, project_state([{"layer_id": "a", "name": "Streets"}], [], VIEW))
    assert line == [f"- layers renamed: {'O' * 60}… -> Streets"]


def test_more_renames_than_the_line_names_send_the_whole_state_again():
    from core.agent.project_summary import MAX_NAMES, project_update
    before = project_state([{"layer_id": str(n), "name": f"old{n}"} for n in range(MAX_NAMES + 3)], [], VIEW)
    rows = [{"layer_id": str(n), "name": f"new{n}", "layer_kind": "vector"} for n in range(MAX_NAMES + 3)]
    text = project_update(rows, [], VIEW, before)
    assert text.splitlines()[0] == HEADER and CHANGES_HEADER not in text
    assert all(f"- new{n} (" in text for n in range(MAX_NAMES + 3))
    few = project_update(rows[:MAX_NAMES] + [{"layer_id": str(n), "name": f"old{n}"} for n in range(MAX_NAMES,
                                                                                                MAX_NAMES + 3)],
                         [], VIEW, before)
    assert few.startswith(CHANGES_HEADER) and few.count(" -> new") == MAX_NAMES


def test_a_new_order_of_the_fields_is_not_a_change_and_a_failed_reading_is_not_no_field():
    """Review 2026-11-18: "fields ... are now: y, x" for a reorder; "none" and then the whole list again after one
    reading of the fields that failed."""
    before = _state(active_fields=["x", "y"])
    assert project_changes(before, _state(active_fields=["y", "x"])) == []
    assert project_changes(before, _state(active_fields=[])) == []
    # the state kept after the failed reading still holds the fields the model was told
    kept = project_state(_rows(), [], {**VIEW, "active_fields": []}, previous=before)
    assert project_changes(kept, _state(active_fields=["x", "y"])) == []
    assert project_changes(kept, _state(active_fields=["x", "y", "z"])) == [
        "- fields of the active layer are now: x, y, z"]
    # another active layer is no reading to forget: its own fields come with it
    other = project_state(_rows(), [], {**VIEW, "active_layer_id": "r", "active_layer_name": "routes",
                                        "active_fields": []}, previous=_state(active_layer_id="c",
                                                                                 active_fields=["x"]))
    assert other["active_field_names"] == frozenset()


def test_the_view_lines_come_before_the_cap():
    """Review 2026-11-18: added last, the CRS, the active layer and the view were cut silently by the cap when nine
    other changes came first."""
    from core.agent.project_summary import MAX_CHANGES

    def row(name, **kind):
        return {"layer_id": name, "name": name, "active_filter_expression": "", "visible": True, **kind}
    before_rows = [row("kept", active_filter_expression="a = 1"), row("old"), row("gone"), row("shown", visible=False),
                   row("hidden"), row("cleared"), row("selected")]
    after_rows = [row("kept", active_filter_expression="a = 2"), row("new"), row("shown"), row("hidden", visible=False),
                  row("cleared"), row("selected"), row("renamed", layer_id="old")]
    # 9 kinds of change on the layers: added, removed, renamed, filter changed, filter removed, shown, hidden,
    # selection changed, selection cleared
    before_rows[1]["active_filter_expression"] = "b = 1"
    after_rows[1]["active_filter_expression"] = ""
    before = project_state(before_rows, [{"layer_id": "cleared", "name": "cleared", "selected_count": 1},
                                         {"layer_id": "selected", "name": "selected", "selected_count": 1}], VIEW)
    view = {**VIEW, "project_crs": "EPSG:4326", "canvas_crs": "EPSG:3857", "extent": [0.0, 0.0, 9.0, 9.0],
            "active_layer_name": "", "active_fields": []}
    after = project_state(after_rows, [{"layer_id": "selected", "name": "selected", "selected_count": 4}], view)
    lines = project_changes(before, after)
    assert len(lines) <= MAX_CHANGES
    assert "- project CRS is now: EPSG:4326" in lines and "- no active layer now" in lines
    assert any(line.startswith("- map canvas CRS") for line in lines)
    assert any(line.startswith("- the map view moved") for line in lines)
    assert any(line.startswith("- and ") and "more changes" in line for line in lines)


def test_a_crs_without_identifier_is_said_by_its_description():
    custom = "Custom Lambert (EPSG:0)"
    assert project_changes(_state(), _state(project_crs=custom, canvas_crs=custom)) == [f"- project CRS is now: {custom}"]
    assert project_changes(_state(project_crs=custom, canvas_crs=custom),
                           _state(project_crs=custom, canvas_crs=custom)) == []
    assert f"Map: CRS {custom}" in project_summary(_rows(), [], {**VIEW, "project_crs": custom, "canvas_crs": custom})
    assert len(project_state(_rows(), [], {**VIEW, "project_crs": "x" * 500})["crs"]) <= 81


def test_the_order_and_the_style_of_each_layer_are_told():
    """The layers come top of the map first, each with its style in a few words (the map coherence rule)."""
    rows = [{"layer_id": "p", "name": "hospitals", "layer_kind": "vector", "style": "single #2a78d6, labels name"},
            {"layer_id": "z", "name": "communes", "layer_kind": "vector", "style": "graduated by population (5)"},
            {"layer_id": "b", "name": "Esri Light Gray", "layer_kind": "raster", "style": ""}]
    lines = project_summary(rows).splitlines()
    assert lines[1] == LAYERS_HEADER
    assert lines[2:5] == ["- hospitals (vector, style: single #2a78d6, labels name)",
                          "- communes (vector, style: graduated by population (5))", "- Esri Light Gray (raster)"]
    assert "style:" not in project_summary([rows[2]])


def test_a_new_order_or_a_new_style_is_a_change_since_the_last_answer():
    before = project_state([{"layer_id": "a", "name": "A", "style": "single #111111"},
                            {"layer_id": "b", "name": "B", "style": "single #222222"},
                            {"layer_id": "c", "name": "C", "style": "single #333333"}])
    swapped = project_state([{"layer_id": "b", "name": "B", "style": "single #222222"},
                             {"layer_id": "a", "name": "A", "style": "categorized by kind (4)"},
                             {"layer_id": "c", "name": "C", "style": "single #333333"}])
    assert project_changes(before, swapped) == ["- style changed: A", "- layer order changed, top first: B, A, C"]
    # a layer added in the middle moves nobody: the layers that stayed keep their order
    added = project_state([{"layer_id": "a", "name": "A", "style": "single #111111"},
                           {"layer_id": "n", "name": "N", "style": "single #444444"},
                           {"layer_id": "b", "name": "B", "style": "single #222222"},
                           {"layer_id": "c", "name": "C", "style": "single #333333"}])
    assert project_changes(before, added) == ["- layers added: N"]
    assert project_changes(before, before) == []


def test_a_custom_order_of_drawing_is_not_called_the_order_of_the_map():
    rows = [{"name": "a", "layer_kind": "vector"}, {"name": "b", "layer_kind": "vector"}]
    custom = project_summary(rows, view={"custom_order": True}).splitlines()
    assert CUSTOM_ORDER_HEADER in custom and LAYERS_HEADER not in custom
    assert LAYERS_HEADER in project_summary(rows, view={"custom_order": False}).splitlines()


TOWNS = [{"layer_id": "p", "name": "Plots"}, {"layer_id": "t", "name": "Towns"}]


def _linked(*links):
    return {"links": [dict(zip(("parent", "parent_field", "child", "child_field", "origin"), link)) for link in links]}


OF_TOWN, OF_OWNER = ("t", "code", "p", "town", "form"), ("t", "id", "p", "owner", "relation")


def test_the_links_between_the_layers_come_after_them_by_their_names():
    """28/12/2026: the agent knew the layers, not what links them, before a call of describe_layer for each."""
    lines = project_summary(TOWNS, view=_linked(OF_TOWN, OF_OWNER)).splitlines()
    assert lines == [HEADER, LAYERS_HEADER, "- Plots (layer)", "- Towns (layer)", LINKS_HEADER + LIKELY + ":",
                     "- Towns.code ← Plots.town (form)", "- Towns.id ← Plots.owner (relation)", "Selected: nothing"]
    # Not a character more without a link, or when they were not read
    assert project_summary(TOWNS, view={"links": []}) == project_summary(TOWNS, view={"links": None}) == project_summary(
        TOWNS)


@pytest.mark.parametrize("origin, likely", [("relation", False), ("database", False), ("form", True), ("join", True)])
def test_what_the_panels_do_not_follow_is_said_with_a_form_or_a_join_only(origin, likely):
    """Review of 28/12/2026, n° 13: « followed by the panels » was said of every link."""
    text = project_summary(TOWNS, view=_linked((*OF_OWNER[:4], origin)))
    assert LINKS_HEADER + (LIKELY if likely else "") + ":\n" in text
    assert "follow a relation or a database key" in LINKS_HEADER and "web service" in LINKS_HEADER
    assert "values not checked" in LIKELY and "once the user adds it" in LIKELY


def test_which_side_of_a_join_holds_the_key_is_not_said():
    """Review of 29/12/2026, n° 1: a town joined to its counts of each year; told that a count holds the towns, the
    agent wrote that relation. A form says which side does."""
    lines = project_summary(TOWNS, view=_linked((*OF_TOWN[:4], "join"), OF_OWNER, OF_TOWN)).splitlines()
    assert "- Towns.code = Plots.town (join, parent unknown)" in lines
    assert "- Towns.id ← Plots.owner (relation)" in lines and "- Towns.code ← Plots.town (form)" in lines


def test_the_links_are_twelve_at_most_and_their_names_are_cut():
    many = [("t", f"key{number}" + "x" * 200, "p", "town", "relation") for number in range(MAX_LINKS + 2)]
    many.append(("t", "id", "p", "owner", "form"))  # not listed: what it is worth is not said
    lines = project_summary([TOWNS[0], dict(TOWNS[1], name="T" * 300)], view=_linked(*many)).splitlines()
    first = lines.index(LINKS_HEADER + ":") + 1
    assert MAX_LINKS == 12 and lines[first + MAX_LINKS] == "- and more links"
    assert all(line.startswith("- TTT") and len(line) < 160 for line in lines[first:first + MAX_LINKS])


def test_the_links_are_sent_again_only_when_they_change():
    seen = project_state(TOWNS, [], _linked(OF_TOWN, OF_OWNER))
    assert project_update(TOWNS, [], _linked(OF_TOWN, OF_OWNER), before=seen) == UNCHANGED
    assert project_update(TOWNS, [], _linked(OF_OWNER, OF_TOWN), before=seen) == UNCHANGED
    assert project_update(TOWNS, [], _linked(OF_TOWN), before=seen).splitlines() == [
        CHANGES_HEADER, NOW_HEADER, LINKS_HEADER + LIKELY + ":", "- Towns.code ← Plots.town (form)"]
    assert project_update(TOWNS, [], _linked(), before=seen).splitlines()[-1] == "Links between the layers: none"
    renamed = [TOWNS[0], dict(TOWNS[1], name="Communes")]  # the line of the layer says it
    assert LINKS_HEADER not in project_update(renamed, [], _linked(OF_TOWN, OF_OWNER), before=seen)
    first = project_state(TOWNS, [], _linked())
    assert "- Towns.id ← Plots.owner (relation)" in project_update(TOWNS, [], _linked(OF_OWNER), before=first)
    added = (*OF_TOWN[:4], "relation")  # the user added the one its form says: the panels follow it now
    assert project_update(TOWNS, [], _linked(added, OF_OWNER), before=seen).splitlines()[2:4] == [
        LINKS_HEADER + ":", "- Towns.code ← Plots.town (relation)"]


def test_a_link_past_the_twelve_listed_sends_none_of_them_again():
    """Review of 28/12/2026, n° 13: the thirteenth went, and the same twelve lines were sent."""
    many = [("t", f"key{number}", "p", "town", "relation") for number in range(20)]
    seen = project_state(TOWNS, [], _linked(*many))
    assert project_update(TOWNS, [], _linked(*many[:19]), before=seen) == UNCHANGED
    assert project_update(TOWNS, [], _linked(*many[1:]), before=seen).count("← Plots.town (relation)") == MAX_LINKS


def test_that_there_are_more_links_than_those_listed_is_said_once_and_not_how_many():
    """Review of 29/12/2026, n° 13: past the twelfth, no request said there was another."""
    many = [("t", f"key{number}", "p", "town", "relation") for number in range(MAX_LINKS + 2)]
    seen = project_state(TOWNS, [], _linked(*many[:MAX_LINKS]))
    assert project_update(TOWNS, [], _linked(*many[:-1]), before=seen).splitlines()[-1] == "- and more links"
    seen = project_state(TOWNS, [], _linked(*many[:-1]))
    assert project_update(TOWNS, [], _linked(*many), before=seen) == UNCHANGED
    kept = project_state(TOWNS, [], {"links": None}, previous=seen)
    assert project_update(TOWNS, [], _linked(*many), before=kept) == UNCHANGED
    assert "more links" not in project_update(TOWNS, [], _linked(*many[:MAX_LINKS]), before=seen)
    assert LINKS_HEADER in project_update(TOWNS, [], _linked(*many[:MAX_LINKS]), before=seen)


def test_links_not_read_once_are_those_told_before():
    seen = project_state(TOWNS, [], _linked(OF_TOWN))
    assert project_update(TOWNS, [], {"links": None}, before=seen) == UNCHANGED
    kept = project_state(TOWNS, [], {"links": None}, previous=seen)  # the answer ended on such a reading
    assert project_update(TOWNS, [], _linked(OF_TOWN), before=kept) == UNCHANGED
    # But for those of a layer that went: its line would have been its id
    text = project_summary(TOWNS[:1], view={"links": None}, before=seen)
    assert "←" not in text and "Links between" not in text


def test_the_units_of_a_project_in_feet_are_said_and_so_is_a_change_of_them():
    rows = [{"name": "communes", "layer_kind": "vector", "feature_count": 3, "crs_authid": "EPSG:2154"}]
    feet = dict(VIEW, project_units="distances in feet, areas in acres")
    assert "measures shown to the user: distances in feet, areas in acres" in project_summary(rows, view=feet)
    assert "measures shown" not in project_summary(rows, view=dict(VIEW, project_units=""))
    metres, imperial = project_state(rows, [], dict(VIEW, project_units="")), project_state(rows, [], feet)
    assert project_changes(metres, imperial) == [
        "- measures shown to the user are now: distances in feet, areas in acres"]
    assert project_changes(imperial, metres) == ["- measures shown to the user are now: in metres and square metres"]
    assert project_changes(imperial, imperial) == []
    assert "areas in acres" in project_summary([], view=feet)  # an empty project: the note refers to this line
    assert project_summary([], view=VIEW) == ""


def test_the_instructions_ask_for_the_units_of_the_project_while_it_has_some():
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [], "S")
    session.add_user_text("quelle surface ?")

    def instructions():
        return json.dumps(json.loads(session.next_request().body)["system"])
    assert "measures shown to the user" not in instructions()
    session.other_units = True
    assert "measures shown to the user" in instructions()
    session.other_units = False
    assert "measures shown to the user" not in instructions()
