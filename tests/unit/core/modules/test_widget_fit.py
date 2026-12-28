# -*- coding: utf-8 -*-
"""Whether a widget the agent made suits its field (27/12/2026, « choix du bon widget »): what core/modules/widget_fit.py
says, and what it keeps to itself."""
import pytest

from core.modules import profile, ready_duos, widget_fit
from core.modules.widget_types import make_chart, make_stat

pytestmark = pytest.mark.unit

T, INT, REAL = profile.TEXT, profile.INTEGER, profile.REAL
F = profile.FieldProfile
PLACES = profile.LayerProfile("L", "Places", profile.POINT, 1000, fields=(
    F("kind", T, distinct=6), F("amenity", T, distinct=14), F("street", T, distinct=300), F("name", T, distinct=960),
    F("levels", INT, distinct=5, minimum=0, maximum=4), F("population", INT, distinct=640, minimum=1, maximum=9000),
    F("postcode", INT, distinct=9, minimum=83000, maximum=83990), F("height", REAL, distinct=410, minimum=0, maximum=80),
    F("late", T), F("huge", T, distinct=2000, capped=True),
    F("day", profile.DATE, distinct=960), F("year", INT, distinct=15), F("arrondissement", INT, distinct=20),
    F("pop_insee", INT, distinct=640, minimum=1, maximum=9000), F("code_postal", REAL, distinct=30)))


def chart(field, shape="", numeric=False, **more):
    return make_chart(dict(id="m1.w1", kind="chart", layer_id="L", field=field, title=""), numeric=numeric, shape=shape,
                      **more)


def said(row, layer=PLACES):
    return widget_fit.misfit(row, layer)


@pytest.mark.parametrize("row, words", [
    (chart("amenity", "pie"), ("14 values", "up to 6", "shape bars")),
    (chart("street", "bars"), ("300 values", "8 most frequent", "pick")),
    (chart("street", "pie"), ("300 values", "pick")),  # a list, not bars: the same field again would be said again
    (chart("huge", "bars"), ("more than 2000 values", "pick")),
    (chart("name", "bars"), ("960 values for 1000 features", "names them", "pick")),
    (chart("population", "bars", numeric=True), ("a number of 640 values", "histogram")),
    (chart("levels", "histogram", numeric=True), ("5 whole values", "shape bars")),
    (chart("postcode", "histogram", numeric=True), ("reads as a code", "spread")),
    (dict(kind="values", field="amenity"), ("14 values", "Past 12", "multiple_selection")),
    (dict(kind="range", field="postcode"), ("reads as a code", "two bounds", "multiple_selection")),
    (dict(kind="stat", field="code_postal", aggregate="sum"), ("reads as a code", "sum")),  # stored as a real
    (dict(kind="values", field="population"), ("a number of 640 values", "A range")),
    (dict(kind="values", field="day"), ("a date of 960 values", "kind period")),
    (chart("day", "bars"), ("a date of 960 values", "kind period", "data_expression")),
    (dict(kind="stat", field="postcode", aggregate="sum"), ("reads as a code", "sum")),
    (dict(kind="stat", field="postcode", aggregate="mean"), ("reads as a code", "mean")),
])
def test_what_does_not_suit_a_field_is_said_with_what_does(row, words):
    found = said(row)
    for word in words:
        assert word in found, (word, found)
    assert found.endswith(widget_fit.AS_ASKED + widget_fit.CHANGE)  # the user may have named it: made, never refused


@pytest.mark.parametrize("row", [
    chart("kind", "pie"), chart("amenity", "bars"), chart("amenity", "columns"), chart("levels", "bars", numeric=True),
    chart("population", "histogram", numeric=True), chart("postcode", "bars", numeric=True),
    dict(kind="values", field="kind"), dict(kind="range", field="population"), dict(kind="range", field="levels"),
    dict(kind="stat", field="population", aggregate="sum"), dict(kind="stat", field="", aggregate="count"),
    # review of 27/12/2026: a measure whose name holds « insee », numbers that say which one
    dict(kind="stat", field="pop_insee", aggregate="sum"), dict(kind="range", field="pop_insee"),
    chart("pop_insee", "histogram", numeric=True), chart("year", "bars", numeric=True),
    chart("arrondissement", "bars", numeric=True),
    dict(kind="stat", field="postcode", aggregate="min"), dict(kind="pick", field="name"),
    dict(kind="results", field="name"), chart("late", "pie"),  # not read in time: nothing is known of it
    chart("gone", "pie"), chart("", "pie", data_expression="lower(\"amenity\")"),
])
def test_what_suits_or_is_not_known_is_left_alone(row):
    assert said(row) == ""


def test_a_filter_makes_no_name_nor_class_of_a_field():
    """Read under a filter that leaves few features, any field has as many values as features, a number few values:
    nothing is said of it. More values than a pie reads stay too many."""
    few = profile.LayerProfile("L", "Places", profile.POINT, 10, filtered=True, fields=(
        F("amenity", T, distinct=9), F("population", INT, distinct=4, minimum=1, maximum=9)))
    assert said(chart("amenity", "bars"), few) == "" == said(chart("population", "histogram", numeric=True), few)
    assert "9 values" in said(chart("amenity", "pie"), few)
    assert said(chart("amenity", "pie"), None) == ""  # a raster, a web service


def test_the_name_of_a_field_is_said_as_it_is_written():
    layer = profile.LayerProfile("L", "x", profile.POINT, 100, fields=(F("{a}", T, distinct=9),))
    assert "'{a}' has 9 values" in said(chart("{a}", "pie"), layer)


def test_six_places_of_six_populations_are_no_few_classes():
    """Review of 27/12/2026: « bars, one for each, read better »: six bars of one."""
    small = profile.LayerProfile("L", "Communes", profile.POLYGON, 6, fields=(F("population", INT, distinct=6),))
    assert said(chart("population", "histogram", numeric=True), small) == ""


def test_a_pie_of_as_many_names_as_features_is_not_sent_to_bars():
    small = profile.LayerProfile("L", "Communes", profile.POLYGON, 8, fields=(F("nom", T, distinct=8),))
    assert "names them" in said(chart("nom", "pie"), small) and "names them" in said(chart("nom", "bars"), small)


@pytest.mark.parametrize("name", ["pop_region", "water_level", "niveau_eau", "surface_lot", "conso_an", "no2", "geocode_score"])
def test_a_measure_named_with_a_place_or_a_time_stays_a_measure(name):
    """Second review of 27/12/2026: « region » in « pop_region » sent 400 populations to a list to choose from."""
    layer = profile.LayerProfile("L", "Places", profile.POINT, 1000, fields=(F(name, REAL, distinct=400),))
    assert "shape histogram" in said(chart(name, "bars", numeric=True), layer)
    assert "A range" in said(dict(kind="values", field=name), layer) and said(dict(kind="range", field=name), layer) == ""


def test_a_postcode_read_as_a_real_is_a_code_everywhere():
    layer = profile.LayerProfile("L", "Places", profile.POINT, 1000, fields=(
        F("code_postal", REAL, distinct=400, minimum=1000.0, maximum=95000.0), F("hauteur", REAL, distinct=400, minimum=1.0, maximum=40.0)))
    assert "reads as a code" in said(dict(kind="range", field="code_postal"), layer)
    assert [item.name for item in ready_duos._Layer(layer, frozenset(), ready_duos.Hints()).numbers] == ["hauteur"]


@pytest.mark.parametrize("name", ["annee", "dept", "etage"])
def test_a_sum_of_what_says_which_one_says_nothing(name):
    layer = profile.LayerProfile("L", "Places", profile.POINT, 1000, fields=(F(name, INT, distinct=20),))
    assert "its sum says nothing" in said(dict(kind="stat", field=name, aggregate="sum"), layer)
    assert said(dict(kind="stat", field=name, aggregate="mean"), layer) == ""  # the mean year of the buildings


@pytest.mark.parametrize("row, there, advised", [
    (chart("day", "bars"), dict(kind="period", field="day"), "a period"),
    (chart("postcode", "histogram", numeric=True), dict(kind="pick", field="postcode"), "(pick)")])
def test_nothing_the_panel_refuses_is_advised(row, there, advised):
    there = dict(there, id="m1.w2", layer_id="L")
    alone, beside = widget_fit.misfit(row, PLACES, [row]), widget_fit.misfit(row, PLACES, [row, there])
    assert advised in alone and beside and advised not in beside


def test_one_end_only_is_said_of_a_widget_that_can_go():
    row, there = chart("name", "bars"), dict(id="m1.w2", kind="pick", layer_id="L", field="name")
    told = widget_fit.misfit(row, PLACES, [row, there])
    assert "remove_widget" in told and "set_widget" not in told
    assert "set_widget" in widget_fit.misfit(row, PLACES, [row]) and "remove_widget" not in widget_fit.misfit(row, PLACES, [row])


@pytest.mark.parametrize("kind", ["pick", "values"])
def test_no_second_widget_is_advised_on_a_field_the_panel_filters_already(kind):
    """A panel takes one widget that filters a field: the pick advised would be refused."""
    row = chart("name", "bars")
    there = dict(id="m1.w2", kind=kind, layer_id="L", field="name")
    assert "(pick)" in widget_fit.misfit(row, PLACES, [row, dict(there, field="kind"), dict(there, layer_id="M")])
    told = widget_fit.misfit(row, PLACES, [row, there])
    assert "(pick)" not in told and "remove_widget" in told


def test_every_widget_advised_is_left_alone_once_made():
    """No round of corrections: what is advised of a field is not remarked in its turn."""
    after = {"14": chart("amenity", "bars"), "number": chart("population", "histogram", numeric=True),
             "few": chart("levels", "bars", numeric=True)}
    assert all(said(row) == "" for row in after.values())
    assert said(dict(kind="range", field="population")) == said(dict(kind="period", field="day")) == ""
    assert said(dict(kind="pick", field="amenity")) == said(dict(kind="pick", field="postcode")) == ""


def test_the_values_of_a_figure_are_not_asked_for():
    assert not widget_fit.reads_values(dict(kind="stat", field="postcode", aggregate="sum"))
    assert widget_fit.reads_values(chart("kind", "pie")) and not widget_fit.reads_values(dict(kind="chart", field=""))


def count(layer, number=1, aggregate="count", **more):
    return make_stat(dict(id=f"m1.w{number}", kind="stat", layer_id=layer, field="", title=""), aggregate=aggregate, **more)


def test_the_third_layer_counted_in_a_panel_is_said_once():
    """32 of the 81 widgets of a real profile were counts, one for each layer of the project."""
    a, b, c, d = (count(layer, number) for number, layer in enumerate("abcd", 1))
    assert widget_fit.piled([a], a) == widget_fit.piled([a, b], b) == ""
    third = widget_fit.piled([a, b, c], c)
    assert "counts 3 layers" in third and "remove_widget" in third and "unless the user asked" in third
    assert widget_fit.piled([a, b, c, d], d) == ""  # said already
    beside = count("c", 3, look="compare")  # set against the whole layer: more than how many there are
    assert widget_fit.piled([a, b, beside], beside) == widget_fit.piled([a, beside, d], d) == ""
    # Review of 27/12/2026: one layer counted whole, selected and on the map: three counts, one layer
    assert widget_fit.piled([count("a", 1), count("a", 2), count("a", 3)], count("a", 3)) == ""
    assert widget_fit.piled([a, b, count("a", 3)], count("a", 3)) == ""


def test_the_dashboards_of_the_plus_button_are_not_said_to_pile_counts():
    """A layer and one linked to it: two counts at most in what « + » makes, one under the remark."""
    a, b = (ready_duos._Layer(profile.LayerProfile(i, i, profile.POINT, 50, fields=(
        F("name", T, distinct=50), F("type", T, distinct=4))), frozenset(), ready_duos.Hints()) for i in "ab")
    duos = ready_duos._family(a, [(b, "id")], b, "id")
    counts = [w for duo in duos for w in (*duo.above, *duo.below) if w["kind"] == "stat" and w["aggregate"] == "count"]
    assert 1 <= len(counts) < widget_fit.MANY_COUNTS


@pytest.mark.parametrize("kind", ["pick", "values"])
def test_the_chart_of_a_field_chosen_beside_it_is_not_advised_out(kind):
    """A chart may show the field another widget filters (check of 28/12/2026): its many values are said, and it is
    not told to go for that widget."""
    row = chart("street", "bars")
    there = dict(id="m1.w2", kind=kind, layer_id="L", field="street")
    told = widget_fit.misfit(row, PLACES, [row, there])
    assert "300 values" in told and "a field of fewer values." + widget_fit.AS_ASKED + widget_fit.CHANGE in told
    assert "remove_widget" not in told and "(pick)" not in told
