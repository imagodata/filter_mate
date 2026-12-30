# -*- coding: utf-8 -*-
"""The panels a GeoPackage export takes along: what goes, under which layers, and what stays."""
import copy
import json

import pytest

from core.modules import carried, kinds, model, page_state, panel_layout, twins
from core.modules.facets import Link

pytestmark = pytest.mark.unit

HERE = {"communes_1": "Communes", "parcels_2": "Parcels", "roads_3": "Roads", "photo_4": "Photo"}
THERE = {"communes_1": ("Communes_ab", "Communes"), "parcels_2": ("Parcels_cd", "parcels")}


def goes(reference):
    return THERE.get(reference.get("layer_id"))


def row(row_id, kind, layer="communes_1", field="name", **options):
    base = {"id": row_id, "kind": kind, "layer_id": layer, "layer_name": HERE[layer], "field": field, "title": ""}
    return kinds.get(kind).make(base, **options)


def panels(*rows_of, **settings):
    """Panels m1, m2… with these rows."""
    modules = []
    for number, rows in enumerate(rows_of, 1):
        modules.append(dict(model.make_module(modules, f"Panel {number}", place="bottom"), rows=[]))
        for one in rows:
            modules = model.with_row(modules, f"m{number}", one)
    return modules


def read_again(modules):
    """As the project the panels go to gives them back."""
    return model.parse(model.dumps(modules))[0]


def test_a_widget_reads_its_layer_under_its_new_id():
    here = panels([row("m1.w1", "values", values=["Albi", "Gaillac"])])
    before = copy.deepcopy(here)
    there = carried.carried(here, goes)
    assert (there[0]["rows"][0]["layer_id"], there[0]["rows"][0]["layer_name"]) == ("Communes_ab", "Communes")
    assert here == before, "the panels of the project exported are not changed"
    assert read_again(there) == there


def test_a_widget_whose_layer_is_not_exported_stays_with_the_panel_it_leaves_empty():
    here = panels([row("m1.w1", "values", values=["Albi"]), row("m1.w2", "stat", layer="roads_3", field="")],
                  [row("m2.w1", "stat", layer="roads_3", field="")])
    there = carried.carried(here, goes)
    assert [(module["id"], [one["id"] for one in module["rows"]]) for module in there] == [("m1", ["m1.w1"])]


def test_nothing_chosen_nor_filtered_goes():
    here = panels([
        dict(row("m1.w1", "values", values=["Albi", "Gaillac"]), chosen=["Albi"]),
        dict(row("m1.w2", "range", field="people", minimum=0, maximum=10), low=4),
        row("m1.w3", "pick", key="id", chosen=[7], name="Albi"),
        dict(row("m1.w4", "map_choice", field="id"), chosen=[1, 2]),
        dict(row("m1.w5", "chart"), applied_pick={"values": ["Albi"], "named": [], "others": False})])
    here[0]["applied"] = {"communes_1": {"print": "abc", "conditions": ['"name" = \'Albi\'']}}
    there = read_again(carried.carried(here, goes))[0]
    assert there["applied"] == {} and [one["id"] for one in there["rows"]] == ["m1.w1", "m1.w2", "m1.w3", "m1.w5"]
    values, people, pick, chart = there["rows"]
    assert values["chosen"] == values["values"] == ["Albi", "Gaillac"]
    assert (people["low"], people["high"]) == (0, 10)
    assert pick["chosen"] == [] and "name" not in pick and "applied_pick" not in chart


def test_what_was_chosen_before_an_expression_took_its_place_stays():
    spatial = dict(row("m1.w1", "spatial", key="id"), mode="custom_selection", expression='"people" > 10', chosen=["SECRET"])
    there = read_again(carried.carried(panels([spatial]), goes))[0]["rows"][0]
    assert there["mode"] == "custom_selection" and there["expression"] == '"people" > 10' and there["chosen"] == []


def test_a_spatial_filter_keeps_the_targets_that_go():
    spatial = row("m1.w1", "spatial", key="id", targets=[
        {"layer_id": "parcels_2", "layer_name": "Parcels", "centroid": True},
        {"layer_id": "roads_3", "layer_name": "Roads", "centroid": False}])
    spatial["by_layer"] = {"roads_3": {"chosen": [1]}}
    there = read_again(carried.carried(panels([spatial]), goes))[0]["rows"][0]
    assert there["targets"] == [{"layer_id": "Parcels_cd", "layer_name": "parcels", "centroid": True}]
    assert there["by_layer"] == {}


def test_two_layers_come_to_one_are_no_target_of_themselves():
    spatial = row("m1.w1", "spatial", key="id", targets=[{"layer_id": "parcels_2", "layer_name": "Parcels"}])
    there = carried.carried(panels([spatial]), lambda _reference: ("one", "One"))
    assert there[0]["rows"][0]["targets"] == [] and read_again(there)[0]["rows"], "the row is still read"


def test_what_a_widget_says_of_a_linked_layer_goes_with_that_layer():
    for linked, kept in (("parcels_2", "Parcels_cd"), ("roads_3", None)):
        related = {"layer_id": linked, "layer_name": HERE[linked], "fields": []}
        results = row("m1.w1", "results", key="id", related=related)
        results = kinds.choosers.switched(results)  # its other view keeps the linked layer too
        there = read_again(carried.carried(panels([results]), goes))[0]["rows"][0]
        assert (there.get("related") or {}).get("layer_id") == kept
        assert (there["other_view"].get("related") or {}).get("layer_id") == kept


def test_results_sorted_by_a_layer_that_stays_are_by_their_names_from_the_first():
    related = {"layer_id": "roads_3", "layer_name": "Roads", "fields": []}
    results = row("m1.w1", "results", key="id", related=related)
    assert (results["sort"], results["descending"]) == (":related", True)
    for one, view in ((results, lambda there: there),
                      (kinds.choosers.switched(results), lambda there: kinds.choosers.switched(there))):
        there = view(read_again(carried.carried(panels([one]), goes))[0]["rows"][0])
        assert (there["kind"], there["sort"], there["descending"]) == ("results", ":title", False)


def test_an_expression_names_the_layers_where_it_goes():
    text = "aggregate('parcels_2', 'sum', \"area\") + aggregate('parcels_25', 'sum', \"communes_1\")"
    record = row("m1.w1", "record", key="id", subtitle=text)
    there = carried.moved(carried.Carried(modules=panels([record])), THERE).modules[0]["rows"][0]
    moved = text.replace("'parcels_2'", "'Parcels_cd'").replace("communes_1", "Communes_ab")
    assert there["subtitle"] == moved and there["key"] == "id"
    turned = carried.moved(carried.Carried(modules=panels([kinds.choosers.switched(record)])), THERE).modules[0]["rows"][0]
    assert turned["other_view"]["subtitle"] == moved


def test_a_figure_by_a_layer_that_stays_does_not_go():
    def figure(other):
        return row("m1.w1", "stat", field="", aggregate="per", per={"layer_id": other, "layer_name": HERE[other]})
    assert carried.carried(panels([figure("roads_3")]), goes) == []
    there = read_again(carried.carried(panels([figure("parcels_2")]), goes))
    assert there[0]["rows"][0]["per"] == {"layer_id": "Parcels_cd", "layer_name": "parcels"}


def test_a_kind_this_version_does_not_know_stays():
    here = panels([row("m1.w1", "stat", field=""), {"id": "m1.w2", "kind": "from_the_future", "layer_id": "roads_3"}])
    assert [one["id"] for one in carried.carried(here, goes)[0]["rows"]] == ["m1.w1"]


def test_a_duo_goes_whole_or_leaves_a_panel_alone():
    here = panels([row("m1.w1", "stat", field="")], [row("m2.w1", "stat", layer="parcels_2", field="")])
    here = model.with_duo(model.changed_module(here, "m1", place="top"), "m1", "m2")
    assert model.duos(carried.carried(here, goes)) == {"m1": "m2"}
    alone = carried.carried(here, lambda one: THERE["parcels_2"] if one["layer_id"] == "parcels_2" else None)
    assert [module["id"] for module in alone] == ["m2"] and "duo" not in alone[0]


def test_every_layer_the_widgets_read_is_named():
    here = panels([
        row("m1.w1", "spatial", key="id", targets=[{"layer_id": "roads_3", "layer_name": "Roads"}]),
        row("m1.w2", "stat", field="", aggregate="per", per={"layer_id": "parcels_2", "layer_name": "Parcels"})])
    assert carried.layers_of(here) == {"communes_1", "roads_3", "parcels_2"}


# --- the values of the features that are not in the file -------------------------------------------------------------


def test_a_list_and_a_range_say_what_the_file_holds():
    here = panels([row("m1.w1", "values", values=["Albi", "Gaillac", None]),
                   row("m1.w2", "range", field="people", minimum=0, maximum=900, integer=True)])
    assert carried.wanted(here) == {("communes_1", "name", "values"): {"Albi", "Gaillac", None},
                                    ("communes_1", "people", "range"): set()}
    names, people = carried.with_domains(here, {("communes_1", "name", "values"): {"Albi"},
                                                ("communes_1", "people", "range"): (3, 40)})[0]["rows"]
    assert names["values"] == names["chosen"] == ["Albi"]
    assert [people[key] for key in ("minimum", "low", "high", "maximum")] == [3, 3, 40, 40]


@pytest.mark.parametrize("found", [
    {}, {("communes_1", "name", "values"): None, ("communes_1", "people", "range"): None},
    {("communes_1", "name", "values"): set(), ("communes_1", "people", "range"): (None, None)}])
def test_a_field_the_file_does_not_say_takes_its_widget_away(found):
    here = panels([row("m1.w1", "values", values=["Albi"]),
                   row("m1.w2", "range", field="people", minimum=0, maximum=9), row("m1.w3", "stat", field="")],
                  [row("m2.w1", "values", values=["Albi"])])
    assert [(module["id"], [one["id"] for one in module["rows"]]) for module in carried.with_domains(here, found)] \
        == [("m1", ["m1.w3"])]


def test_yes_no_and_times_are_found_as_a_geopackage_writes_them():
    here = panels([row("m1.w1", "values", field="built", values=[False, True]),
                   row("m1.w2", "values", field="seen", values=["2026-01-02T03:04:05", "2026-01-03T00:00:00"]),
                   row("m1.w3", "values", field="day", values=["2026-01-02", "2026-01-03"])])
    built, seen, day = carried.with_domains(here, {
        ("communes_1", "built", "values"): {1}, ("communes_1", "day", "values"): {"2026-01-03"},
        ("communes_1", "seen", "values"): {carried.as_written("2026-01-02T03:04:05.000Z")}})[0]["rows"]
    assert built["values"] == [True] and seen["values"] == ["2026-01-02T03:04:05"] and day["values"] == ["2026-01-03"]


@pytest.mark.parametrize("written, read", [
    ("2026-01-02T10:00:00.000+02:00", "2026-01-02T10:00:00+02:00"), ("2026-01-02T10:00:00+0000", "2026-01-02T10:00:00"),
    ("2026-01-02T10:00:00.5Z", "2026-01-02T10:00:00")])
def test_a_time_is_the_same_however_it_is_written(written, read):
    assert carried.as_written(written) == carried.as_written(read)


def test_a_time_elsewhere_is_another_one():
    assert carried.as_written("2026-01-02T10:00:00+02:00") != carried.as_written("2026-01-02T10:00:00Z")


def test_a_field_may_be_a_list_in_a_panel_and_a_range_in_another():
    both = [row("m1.w1", "values", field="stars", values=[1, 2, 3, 9])], [
        row("m2.w1", "range", field="stars", minimum=1, maximum=9, integer=True)]
    for here in (panels(*both), panels(*[[dict(one, id=f"m{number}.w1") for one in rows]
                                         for number, rows in enumerate(reversed(both), 1)])):
        assert carried.wanted(here) == {("communes_1", "stars", "values"): {1, 2, 3, 9},
                                        ("communes_1", "stars", "range"): set()}
        there = carried.with_domains(here, {("communes_1", "stars", "values"): {2, 3, 1},
                                            ("communes_1", "stars", "range"): (1, 3)})
        rows = {one["kind"]: one for module in there for one in module["rows"]}
        assert rows["values"]["values"] == [1, 2, 3] and (rows["range"]["minimum"], rows["range"]["maximum"]) == (1, 3)


def test_two_lists_of_a_field_look_for_the_values_of_both():
    here = panels([row("m1.w1", "values", values=["Albi"])], [row("m2.w1", "values", values=["Gaillac"])])
    assert carried.wanted(here) == {("communes_1", "name", "values"): {"Albi", "Gaillac"}}


# --- the entries of the project -----------------------------------------------------------------------------------------


def _project():
    here = panels([row("m1.w1", "stat", field=""), row("m1.w2", "stat", layer="roads_3", field="")],
                  [row("m2.w1", "stat", layer="roads_3", field="")], [row("m3.w1", "stat", layer="parcels_2", field="")])
    layout = panel_layout.clean({
        "rails": {"top": ["exploring", "module_m2"], "bottom": ["filtering", "module_m1", "from_the_future"]},
        "panels": [["module_m2"], ["agent"]],
        "rows": {"module_m1": ["m1.w2", "m1.w1"], "module_m2": ["m2.w1"], "filtering": ["filtering.layers", "m2.w1"]},
        "window": {"members": ["module_m1", "module_m3"], "sizes": [300, 200], "geometry": [0, 0, 900, 600],
                   "layout": "grid", "grid": {"columns": 12, "items": {"m1.w1": [0, 0, 6, 10], "m1.w2": [6, 0, 6, 10]}}}})
    page = {"page": ["module_m1", "module_m2"], "layout": "grid", "zones": {}, "map": {},
            "grid": {"columns": 12, "items": {"m1.w1": [0, 0, 6, 10], "m2.w1": [6, 0, 6, 10]}}}
    return carried.Carried(modules=here, known=carried.names_of(here), layout=layout, pages={"Morning": page},
                           apart=frozenset({"m1|m2"}), direct=True,
                           links=(Link("communes_1", "id", "parcels_2", "commune"),
                                  Link("communes_1", "id", "roads_3", "commune")))


def test_the_entries_name_only_what_goes():
    there = carried.moved(_project(), THERE)
    entries = carried.entries(there)
    assert set(entries) == {"modules", "filter_directly", "ui_layout", "panel_pages"}
    assert [module["id"] for module in model.parse(entries["modules"])[0]] == ["m1", "m3"]
    assert entries["filter_directly"] is True
    layout, version = panel_layout.parse(entries["ui_layout"])
    assert version == panel_layout.VERSION
    assert layout["rails"] == {"top": ["exploring"], "bottom": ["filtering", "module_m1", "from_the_future"]}
    assert layout["panels"] == [["agent"]]
    assert layout["rows"] == {"module_m1": ["m1.w1"], "filtering": ["filtering.layers"]}
    assert layout["window"]["members"] == ["module_m1", "module_m3"] and layout["window"]["sizes"] == [300, 200]
    assert set(layout["window"]["grid"]["items"]) == {"m1.w1"}
    page = page_state.read_pages(entries["panel_pages"])[0]["Morning"]
    assert page["page"] == ["module_m1"] and set(page["grid"]["items"]) == {"m1.w1"}
    for text in entries.values():
        assert "roads" not in json.dumps(text).lower() and "communes_1" not in json.dumps(text)


def test_a_page_that_loses_all_its_panels_does_not_go():
    project = _project()
    morning = project.pages["Morning"]
    pages = {"Secret roads": dict(morning, page=["module_m2"]), "Empty": dict(morning, page=[], grid={})}
    text = carried.entries(carried.moved(project._replace(pages=pages), THERE))["panel_pages"]
    assert set(page_state.read_pages(text)[0]) == {"Empty"}
    del pages["Empty"]
    assert "panel_pages" not in carried.entries(carried.moved(project._replace(pages=pages), THERE))


def test_a_window_that_loses_a_panel_keeps_the_widths_of_the_others():
    project = _project()
    left = carried.moved(project, {"parcels_2": THERE["parcels_2"]})
    window = panel_layout.parse(carried.entries(left)["ui_layout"])[0]["window"]
    assert window["members"] == ["module_m3"] and window["sizes"] == [200] and "grid" not in window


def test_a_project_without_a_layout_of_its_own_is_given_none():
    entries = carried.entries(carried.moved(_project()._replace(layout=None, pages={}, direct=False), THERE))
    assert set(entries) == {"modules", "filter_directly"} and entries["filter_directly"] is False


def test_twins_kept_apart_stay_so_when_both_go():
    here = panels([row("m1.w1", "stat", field="")], [row("m2.w1", "stat", layer="parcels_2", field="")])
    here = [dict(module, title="Same") for module in here]
    project = carried.Carried(modules=here, known=carried.names_of(here), apart=frozenset({"m1|m2"}))
    assert twins.read_apart(carried.entries(carried.moved(project, THERE))["panel_twins_apart"]) == {"m1|m2"}


def test_a_link_goes_with_its_two_layers():
    assert carried.moved(_project(), THERE).links == (Link("Communes_ab", "id", "Parcels_cd", "commune"),)


def test_no_panel_no_entry():
    assert carried.entries(carried.moved(_project(), {})) == {}
