# -*- coding: utf-8 -*-
"""A zone drawn for a raster of a panel: a row without a widget, crossed with the range and the classes."""
import json

import pytest

np = pytest.importorskip("numpy")

from core.modules import criteria, kinds, map_zone, model, raster_filter
from core.modules.errors import WidgetError
from core.modules.map_zone import MAP_ZONE
from core.modules.widget_types import NOTHING
from filtermate_core.domain.raster_filter_criteria import RasterSelection

pytestmark = pytest.mark.unit
SQUARE = "Polygon ((0 0, 100.5 0, 100.5 -1.5e-05, 0 100, 0 0))"
OTHER = "MULTIPOLYGON(((5 5, 6 5, 6 6, 5 5)), ((1 1, 2 1, 2 2, 1 1)))"
BASE = {"id": "m1.w9", "kind": MAP_ZONE, "layer_id": "R", "layer_name": "Heights", "field": "@", "title": "Zone"}


def zone(wkt=SQUARE, area=55_000.0, **more):
    return kinds.get(MAP_ZONE).make(dict(BASE, **more), wkt=wkt, area=area)


def condition(row):
    return kinds.get(MAP_ZONE).condition(row, lambda name: f'"{name}"', json.dumps)


def panel(*rows):
    base = dict(id="m1.w1", kind="range", layer_id="R", layer_name="Heights", title="Height", field="@1")
    tab = dict(model.make_module([], "Heights"), id="m1")
    for row in (dict(kinds.get("range").make(base, field="@1", minimum=0, maximum=18), low=3, high=8),) + rows:
        tab = model.with_row([tab], "m1", row)[0]
    return tab


def test_it_is_a_choice_without_a_widget_nobody_is_offered():
    from core.agent.request_context import modules_part
    assert kinds.hidden(MAP_ZONE) and MAP_ZONE not in kinds.names() and kinds.filters(MAP_ZONE)
    assert MAP_ZONE not in modules_part([panel(zone())]) and "POLYGON" not in modules_part([panel(zone())]).upper()


@pytest.mark.parametrize("wkt", [SQUARE, OTHER])
def test_what_it_writes_in_the_filter_is_read_back_to_the_letter(wkt):
    asked = condition(zone(wkt))
    chosen = raster_filter.selection(asked)
    assert chosen.zones == (wkt,) and chosen.minimum is None and not chosen.is_empty
    stored = RasterSelection.from_dict(json.loads(json.dumps(chosen.to_dict())))
    assert stored == chosen and raster_filter.text(stored) == asked


def test_it_is_crossed_with_the_range_and_with_another_zone():
    text = raster_filter.joined(['"@1" >= 3', '"@1" <= 8', condition(zone()), condition(zone(OTHER))])
    chosen = raster_filter.selection(text)
    assert (chosen.minimum, chosen.maximum, chosen.zones) == (3, 8, (SQUARE, OTHER))
    assert raster_filter.conjuncts(raster_filter.text(chosen)) == raster_filter.conjuncts(text)


@pytest.mark.parametrize("first", [NOTHING, '"@1" IN (1, 4)'])
def test_the_classes_and_nothing_at_all_keep_their_zone(first):
    text = raster_filter.joined([first, condition(zone())])
    assert raster_filter.text(raster_filter.selection(text)) == text


def test_the_calculator_needs_the_raster_that_says_where_the_zone_is():
    chosen = raster_filter.selection(raster_filter.joined(['"@1" >= 3', condition(zone())]))
    with pytest.raises(ValueError):
        chosen.to_calc_formula("r")
    with pytest.raises(ValueError):
        chosen.keeps(4)
    assert chosen.to_calc_formula("r", "z") == '(("r@1" >= 3) AND ("z@1" = 1))'
    assert raster_filter.selection(condition(zone())).to_calc_formula("r", "z") == '("z@1" = 1)'
    assert "1 zone" in chosen.describe()


@pytest.mark.parametrize("wkt", ["POINT(0 0)", "POLYGON((0 0, 1 0, 1 1, 0 0))' OR 1=1 --", "x" * 10, None, 3,
                                 "POLYGON((" + "1 1, " * 5000 + "1 1))"])
def test_a_text_that_is_no_polygon_is_no_zone(wkt):
    with pytest.raises(WidgetError):
        zone(wkt)
    assert kinds.get(MAP_ZONE).clean(dict(BASE, wkt=wkt), dict(BASE)) is None


@pytest.mark.parametrize("area", [None, True, float("nan"), -3, "5"])
def test_an_area_that_is_not_known_is_not_said(area):
    row = zone(area=area)
    assert row["area"] is None and criteria.criteria(panel(row))[-1].text == "Zone"


def test_the_band_says_how_large_it_is_and_takes_it_away():
    tab = panel(zone())
    assert [item.text for item in criteria.criteria(tab)] == ["Height 3 – 8", "Zone 5.5 ha"]
    still = criteria.without_choice(tab, "m1.w9")
    assert still["wkt"] == "" and still["area"] is None and condition(still) == ""
    assert [item.text for item in criteria.criteria(model.with_row([tab], "m1", still)[0])] == ["Height 3 – 8"]


def test_the_project_gives_it_back_as_it_was():
    again = model.parse(model.dumps([panel(zone())]))[0]
    assert again[0]["rows"][-1]["wkt"] == SQUARE and again[0]["rows"][-1]["area"] == 55_000.0


def test_the_zones_of_a_raster_among_the_choices_of_a_duo():
    rows = [zone(), zone(OTHER, layer_id="X"), zone("", id="m1.w8"), zone(id="m2.w3"), {"kind": "range", "layer_id": "R"}]
    assert map_zone.zones_of(rows, "R") == [SQUARE]


def test_which_values_a_filter_keeps():
    values = np.array([1.0, 3.0, 4.0, 9.0])
    assert raster_filter.holding(values, None).all()
    assert raster_filter.holding(values, raster_filter.selection('"@1" >= 3 AND "@1" <= 4')).tolist() == [False, True, True, False]
    assert raster_filter.holding(values, raster_filter.selection('"@1" IN (1, 9)')).tolist() == [True, False, False, True]
    assert not raster_filter.holding(values, raster_filter.selection(NOTHING)).any()


def test_a_zone_drawn_for_two_rasters_is_one_criterion():
    first, second = zone(), zone(id="m1.w8", layer_id="C", layer_name="Cover")
    said = [found for found in criteria.criteria(panel(first, second)) if found.row_id != "m1.w1"]
    assert [found.row_id for found in said] == ["m1.w9"]
    said = criteria.criteria(panel(dict(first, wkt="", area=None), second))  # beside the first raster
    assert [found.row_id for found in said] == ["m1.w1", "m1.w8"]


def test_a_zone_goes_with_the_last_widget_of_its_duo_that_reads_its_raster():
    upper = dict(panel(zone()), place="top")
    lower = dict(model.make_module([upper], "Canopy"), id="m2", place="bottom", duo="m1", rows=[dict(
        kinds.get("range").make(dict(id="m2.w1", kind="range", layer_id="R", layer_name="Heights", title="",
                                     field="@1"), field="@1", minimum=0, maximum=18))])
    kinds_of = lambda modules: [[row["kind"] for row in module["rows"]] for module in modules]  # noqa: E731

    assert kinds_of(model.settled([upper, lower])) == [["range", MAP_ZONE], ["range"]]
    alone = model.without_row([upper, lower], "m1.w1")
    assert kinds_of(model.settled(alone)) == [[MAP_ZONE], ["range"]]  # its mate still reads the raster
    assert kinds_of(model.settled(model.without_row(alone, "m2.w1"))) == [[], []]
    assert kinds_of(model.settled([dict(upper, rows=upper["rows"][1:])])) == [[]]  # no mate: no widget reads it


def test_a_zone_stays_with_a_widget_that_finds_its_raster_by_its_name():
    renamed = [dict(row, layer_id="another id") if row["kind"] == "range" else row for row in panel(zone())["rows"]]
    assert [row["kind"] for row in model.settled([dict(panel(), rows=renamed)])[0]["rows"]] == ["range", MAP_ZONE]


# --- the zone of a point cloud: the box around it ---------------------------------------------------------------------

RECTANGLE = "Polygon ((652100.125 6861200, 652180.5 6861200, 652180.5 6861275.75, 652100.125 6861275.75, 652100.125 6861200))"
CLOUD = dict(BASE, layer_id="L", layer_name="LiDAR", field=map_zone.BOX)


def box(wkt=RECTANGLE, area=6_000.0, **more):
    return kinds.get(MAP_ZONE).make(dict(CLOUD, **more), wkt=wkt, area=area)


def test_a_cloud_is_asked_the_box_of_its_zone_in_the_words_of_its_filter():
    row = box()
    assert row["field"] == map_zone.BOX and row["wkt"] == RECTANGLE
    assert condition(row) == "X >= 652100.125 AND X <= 652180.5 AND Y >= 6861200 AND Y <= 6861275.75"
    assert condition(dict(row, wkt="", area=None)) == ""
    assert condition(zone(RECTANGLE)).startswith('"@" WITHIN')  # the same polygon cuts a raster by its shape


def test_the_box_of_a_zone_is_around_all_its_points():
    assert map_zone.box_of(RECTANGLE) == (652100.125, 6861200.0, 652180.5, 6861275.75)
    assert map_zone.box_of(SQUARE) == (0.0, -1.5e-05, 100.5, 100.0)
    assert map_zone.box_of(OTHER) == (1.0, 1.0, 6.0, 6.0)
    assert map_zone.box_of("POLYGON((-2.5 48.25, -2.4999 48.25, -2.4999 48.2501, -2.5 48.25))") == (
        -2.5, 48.25, -2.4999, 48.2501)


@pytest.mark.parametrize("wkt", ["", "POINT(0 0)", "POLYGON((1 1, 1 1, 1 1, 1 1))", "POLYGON((0 0, 5 0, 9 0, 0 0))",
                                 "POLYGON((0 0, 1 0, 1 1e999, 0 0))", "POLYGON((0 0, 1 0, 1))",
                                 "POLYGON((10 20 5, 30 20 5, 30 40 5, 10 20 5))",  # 3 numbers a point: not an X, a Y
                                 "POLYGON((0 0, 1-2 0, 1 1, 0 0))", "POLYGON((0 0, 1e 0, 1 1, 0 0))",
                                 "POLYGON((0 0, 1 0, 1 1, 0 0,))", "POLYGON((0 0, 1 0, 1 1e300, 0 0))"])
def test_a_text_without_a_surface_has_no_box(wkt):
    assert map_zone.box_of(wkt) is None and map_zone.box_condition(wkt) == ""


def test_a_cloud_keeps_no_zone_whose_box_cannot_be_read():
    flat = "POLYGON((0 0, 5 0, 9 0, 0 0))"
    with pytest.raises(WidgetError):
        box(flat)
    assert kinds.get(MAP_ZONE).clean(dict(CLOUD, wkt=flat), dict(CLOUD)) is None
    assert zone(flat)["wkt"] == flat  # a raster reads it as it is: no pixel has its centre in it


def test_the_bounds_of_a_box_are_written_without_an_exponent():
    tiny = "POLYGON((1e-05 2e-05, 3.5e-05 2e-05, 3.5e-05 4e-05, 1e-05 2e-05))"
    assert condition(box(tiny)) == "X >= 0.00001 AND X <= 0.000035 AND Y >= 0.00002 AND Y <= 0.00004"
    west = "POLYGON((-0.5 -1, 0 -1, 0 0, -0.5 -1))"
    assert condition(box(west)) == "X >= -0.5 AND X <= 0 AND Y >= -1 AND Y <= 0"


def test_the_project_gives_the_zone_of_a_cloud_back_as_a_box():
    tab = model.with_row([dict(model.make_module([], "LiDAR"), id="m1")], "m1", dict(
        id="m1.w1", kind="values", layer_id="L", layer_name="LiDAR", title="Classes", field="Classification",
        values=[2, 6], chosen=[2, 6], coding="las"))[0]
    tab = model.with_row([tab], "m1", box())[0]
    again = model.parse(model.dumps([tab]))[0][0]["rows"][-1]
    assert (again["field"], again["wkt"], again["area"]) == (map_zone.BOX, RECTANGLE, 6_000.0)
    assert condition(again).startswith("X >= 652100.125 AND")
    assert [item.text for item in criteria.criteria(tab)] == ["Zone 6\u202f000 m²"]
    assert model.neutral(tab)["rows"][-1]["wkt"] == "" and model.neutral(tab)["rows"][-1]["field"] == map_zone.BOX


def test_a_zone_of_another_field_is_that_of_a_raster():
    assert kinds.get(MAP_ZONE).make(dict(BASE, field="Classification"), wkt=SQUARE)["field"] == map_zone.FIELD


def test_a_bound_is_written_as_the_polygon_holds_it():
    south = "POLYGON((300000.125 15591477.278, 300100 15591477.278, 300100 15591577.5, 300000.125 15591477.278))"
    assert condition(box(south)) == "X >= 300000.125 AND X <= 300100 AND Y >= 15591477.278 AND Y <= 15591577.5"
    mercator = "POLYGON((-20037508.343 -1.001, 20037508.343 -1.001, 0 9.999999999, -20037508.343 -1.001))"
    assert map_zone.box_condition(mercator) == (
        "X >= -20037508.343 AND X <= 20037508.343 AND Y >= -1.001 AND Y <= 9.999999999")


def test_a_zone_says_which_sort_of_layer_it_was_drawn_for():
    assert map_zone.reads(box(), cloud=True) and not map_zone.reads(box(), cloud=False)
    assert map_zone.reads(zone(), cloud=False) and not map_zone.reads(zone(), cloud=True)
