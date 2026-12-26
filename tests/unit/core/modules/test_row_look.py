"""How and where a widget shows, as the agent says it (core/modules/row_look.py, 26/12/2026): what the menu of a
widget and a layout session set by hand, taken in the options of create_widget and set_widget."""
import pytest

from core.modules import model, row_look, row_shape
from core.modules.errors import WidgetError

pytestmark = pytest.mark.unit


def row(**values):
    return dict(dict(id="m1.w1", layer_id="L", layer_name="Layer", title="Kind", field="kind"), **values)


RANGE = row(kind="range", minimum=0, maximum=10, low=0, high=10)
BARS = row(kind="chart", mode="categories")


def test_the_look_is_set_on_the_row_and_taken_back():
    made = row_look.shown(RANGE, {"show_title": False, "folded": True, "height": 120, "card": "Figures"})
    assert (made["show_title"], made["collapsed"], made["height"], made["card"]) == (False, True, 120, "Figures")
    assert RANGE == row(kind="range", minimum=0, maximum=10, low=0, high=10)  # the row given is not changed
    back = row_look.shown(made, {"show_title": True, "folded": False, "height": 0, "card": " "})
    assert back["show_title"] is True and {"collapsed", "height", "card"}.isdisjoint(back)
    assert row_look.shown(RANGE, {}) == RANGE


def test_what_the_look_sets_is_only_shown():
    """None of its keys is a choice nor part of what a widget reads: a panel is not filtered again for them."""
    made = row_look.shown(RANGE, {"show_title": False, "folded": True, "height": 120, "card": "Figures"})
    assert model.shows_only(RANGE, made)
    assert set(made) - set(RANGE) <= set(model._SHOWN_KEYS)


def test_a_height_goes_to_what_draws_larger_only():
    with pytest.raises(WidgetError, match="draws larger"):
        row_look.shown(BARS, {"height": 80})
    assert "height" not in row_look.shown(BARS, {"height": 0})  # nothing to take back: no refusal
    assert row_look.shown(BARS, {"folded": True})["collapsed"] is True  # its fold is of any widget
    row_look.refused_before("chart", {"height": 80})  # a chart may be a histogram: known once it is made
    row_look.refused_before("values", {"folded": True})
    with pytest.raises(WidgetError, match="draws larger"):
        row_look.refused_before("values", {"height": 80})


def test_a_widget_remade_that_keeps_its_height_is_left_without_the_one_asked():
    made, word = row_look.remade(BARS, {"height": 80, "folded": True})
    assert "height" not in made and made["collapsed"] is True and word == row_look.HEIGHT_LEFT
    made, word = row_look.remade(RANGE, {"height": 80})
    assert made["height"] == 80 and word == ""
    assert row_look.remade(BARS, {}) == (BARS, "")


@pytest.mark.parametrize("options, said", [
    ({"folded": "yes"}, "folded is true or false"), ({"show_title": 1}, "show_title is true or false"),
    ({"height": row_shape.MOST_HEIGHT + 1}, "height is a whole number"), ({"height": True}, "height is a whole number"),
    ({"height": -1}, "height is a whole number"), ({"height": 12.5}, "height is a whole number")])
def test_an_option_of_the_look_is_what_it_must_be(options, said):
    with pytest.raises(WidgetError, match=said):
        row_look.checked(options)


def test_the_options_of_a_kind_and_those_of_the_look_are_told_apart():
    row_look.checked({"folded": True, "show_title": False, "height": row_shape.MOST_HEIGHT, "lines": "ten"})  # its own
    assert row_look.apart({"lines": 5, "folded": True, "card": "A", "height": 40}) == (
        {"lines": 5, "card": "A"}, {"folded": True, "height": 40})


@pytest.mark.parametrize("place", [-1, model.MAX_ROWS, 1.5, "0", True, None])
def test_a_place_is_a_rank_among_the_widgets_of_a_panel(place):
    with pytest.raises(WidgetError, match="options.position is the place of the widget"):
        row_look.place_of({"position": place})


def test_the_place_is_taken_out_of_the_options():
    assert row_look.place_of({"position": 0, "folded": True}) == ({"folded": True}, 0)
    assert row_look.place_of({"position": model.MAX_ROWS - 1}) == ({}, model.MAX_ROWS - 1)
    assert row_look.place_of({"folded": True}) == ({"folded": True}, None)
    assert row_look.place_of(None) == (None, None) and row_look.place_of("x") == ("x", None)


@pytest.mark.parametrize("given, alone", [
    ({"options": {"folded": True}}, True), ({"title": "Name", "options": {"height": 40, "card": ""}}, True),
    ({"title": "Name"}, False),  # a rename: no option
    ({"options": {}}, False), ({"options": {"folded": True, "lines": 5}}, False),  # lines: the results read more
    ({"options": {"folded": True}, "field": "kind"}, False), ({"options": "folded"}, False)])
def test_what_changes_a_widget_in_its_place(given, alone):
    assert row_look.alone(given) is alone


def test_the_agent_reads_only_what_is_not_the_usual_way():
    assert row_look.told(RANGE) == {}
    assert row_look.told(dict(RANGE, show_title=True, collapsed=False, height=0, card="")) == {}
    assert row_look.told(dict(RANGE, show_title=False, collapsed=True, height=80, card="Figures")) == {
        "show_title": False, "folded": True, "height": 80, "card": "Figures"}
