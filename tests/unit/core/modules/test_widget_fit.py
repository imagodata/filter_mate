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
    F("late", T), F("huge", T, distinct=2000, capped=True)))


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
    (dict(kind="range", field="postcode"), ("reads as a code", "range")),
    (dict(kind="stat", field="postcode", aggregate="sum"), ("reads as a code", "sum")),
    (dict(kind="stat", field="postcode", aggregate="mean"), ("reads as a code", "mean")),
])
def test_what_does_not_suit_a_field_is_said_with_what_does(row, words):
    found = said(row)
    for word in words:
        assert word in found, (word, found)
    assert found.endswith(widget_fit.AS_ASKED)  # the user may have named it: made, never refused


@pytest.mark.parametrize("row", [
    chart("kind", "pie"), chart("amenity", "bars"), chart("amenity", "columns"), chart("levels", "bars", numeric=True),
    chart("population", "histogram", numeric=True), chart("postcode", "bars", numeric=True),
    dict(kind="values", field="kind"), dict(kind="range", field="population"), dict(kind="range", field="levels"),
    dict(kind="stat", field="population", aggregate="sum"), dict(kind="stat", field="", aggregate="count"),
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


def count(aggregate="count", **more):
    return make_stat(dict(id="", kind="stat", layer_id="L", field="", title=""), aggregate=aggregate, **more)


def test_the_third_count_of_a_panel_is_said_once():
    """32 of the 81 widgets of a real profile were counts, one for each layer of the project."""
    assert widget_fit.piled([count()], count()) == widget_fit.piled([count()] * 2, count()) == ""
    third = widget_fit.piled([count()] * 3, count())
    assert "holds 3 counts" in third and "remove_widget" in third and "unless the user asked" in third
    assert widget_fit.piled([count()] * 4, count()) == ""  # said already
    beside = count(look="compare")  # set against the whole layer: more than how many there are
    assert widget_fit.piled([count(), count(), beside], beside) == widget_fit.piled([count(), count(), beside], count()) == ""


def test_the_dashboards_of_the_plus_button_are_not_said_to_pile_counts():
    """A layer and one linked to it: two counts at most in what « + » makes, one under the remark."""
    a, b = (ready_duos._Layer(profile.LayerProfile(i, i, profile.POINT, 50, fields=(
        F("name", T, distinct=50), F("type", T, distinct=4))), frozenset(), ready_duos.Hints()) for i in "ab")
    duos = ready_duos._family(a, [(b, "id")], b, "id")
    counts = [w for duo in duos for w in (*duo.above, *duo.below) if w["kind"] == "stat" and w["aggregate"] == "count"]
    assert 1 <= len(counts) < widget_fit.MANY_COUNTS
