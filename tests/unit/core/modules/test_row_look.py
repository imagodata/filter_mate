"""How and where a widget shows, as the agent says it (core/modules/row_look.py, 26/12/2026): what the menu of a
widget and a layout session set by hand, taken in the options of create_widget and set_widget."""
import pytest

from core.modules import icons, kinds, model, row_look, row_shape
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


@pytest.mark.parametrize("place", [-1, model.MAX_ROWS, 1.5, "0", True])
def test_a_place_is_a_rank_among_the_widgets_of_a_panel(place):
    with pytest.raises(WidgetError, match="options.position is the place of the widget"):
        row_look.place_of({"position": place})


def test_the_place_is_taken_out_of_the_options():
    assert row_look.place_of({"position": 0, "folded": True}) == ({"folded": True}, 0)
    assert row_look.place_of({"position": model.MAX_ROWS - 1}) == ({}, model.MAX_ROWS - 1)
    assert row_look.place_of({"folded": True}) == ({"folded": True}, None)
    assert row_look.place_of(None) == (None, None) and row_look.place_of("x") == ("x", None)


def test_an_option_given_null_is_not_given_and_a_whole_number_may_be_written_with_a_point():
    """Review of 26/12/2026: ``{"position": null}`` and ``{"height": 80.0}`` failed the whole call."""
    assert row_look.place_of({"position": None, "folded": None, "height": 80.0, "card": None}) == (
        {"height": 80, "card": None}, None)  # card says by itself what it must be: a text
    assert row_look.place_of({"position": 2.0}) == ({}, 2)
    assert row_look.said({"lines": None, "height": 80.5}) == {"lines": None, "height": 80.5}  # refused where checked


def test_a_height_taken_back_leaves_the_lines_of_the_results():
    """Review of 26/12/2026: ``height: 0`` went to ``row_shape.with_height``, which reads lines for the results and
    set them to their least."""
    results = row(kind="results", lines=20)
    assert row_look.shown(results, {"height": 0, "folded": True}) == dict(results, collapsed=True)
    assert row_look.shown(dict(RANGE, height=80), {"height": 0}) == RANGE


@pytest.mark.parametrize("given, alone", [
    ({"options": {"folded": True}}, True), ({"title": "Name", "options": {"height": 40, "card": ""}}, True),
    ({"title": "Name"}, False),  # a rename: no option
    ({"options": {}}, False), ({"options": {"folded": True, "lines": 5}}, False),  # lines: the results read more
    ({"options": {"folded": True}, "field": "kind"}, False), ({"options": "folded"}, False)])
def test_what_changes_a_widget_in_its_place(given, alone):
    assert row_look.alone(given) is alone


def tab(*rows, layout="rows"):
    return {"id": "m1", "title": "Panel", "layout": layout, "rows": list(rows)}


def test_the_agent_reads_only_what_is_not_the_usual_way():
    assert row_look.told(RANGE, tab(RANGE)) == {}
    assert row_look.told(dict(RANGE, show_title=True, collapsed=False, height=0, card=""), tab(RANGE)) == {}
    made = dict(RANGE, show_title=False, collapsed=True, height=80, card="Figures")
    # In a card it names, laid out in groups: the card is under its own name, the widget hides its own; it folds
    assert row_look.told(made, tab(made, layout="groups")) == {
        "show_title": False, "folded": True, "height": 80, "card": "Figures"}
    # Laid out in rows: its name hides, and only figures fold
    assert row_look.told(made, tab(made)) == {"show_title": False, "height": 80, "card": "Figures"}


def test_a_name_is_read_where_it_shows_and_is_not_what_its_kind_does():
    """Review of 26/12/2026: a count, a spatial filter are stored without their name shown, as any new one of
    their kind, and came back as ``show_title: false`` under a name the dock shows."""
    spatial, count = row(kind="spatial", show_title=False), row(kind="stat", show_title=False)
    assert row_look.told(spatial, tab(spatial)) == {}  # its usual way
    assert row_look.told(dict(spatial, show_title=True), tab(spatial)) == {"show_title": True}
    assert row_look.told(count, tab(count)) == {} and not row_look.names(tab(count), count)  # always named
    assert row_look.told(dict(RANGE, show_title=False), tab(RANGE, layout="groups")) == {}  # a card under its name
    assert row_look.told(RANGE) == {}  # without its panel, nothing is said of its name


def test_what_shows_of_a_name_and_of_a_fold_where_the_widget_stands():
    first, second = dict(RANGE, id="m1.w1", card="Figures"), dict(RANGE, id="m1.w2", card="Figures")
    alone = dict(RANGE, id="m1.w3")
    count = row(id="m1.w4", kind="stat")
    groups, lines = tab(first, second, alone, count, layout="groups"), tab(first, second, alone, count)
    assert [row_look.names(groups, one) for one in (first, second, alone, count)] == [True, True, False, False]
    assert [row_look.names(lines, one) for one in (first, second, alone, count)] == [True, True, True, False]
    assert [row_look.folds(groups, one) for one in (first, second, alone, count)] == [True, False, True, True]
    # Laid out in rows no card joins them (ModuleTab._show_as_is): only the figures fold (second review of 26/12)
    assert [row_look.folds(lines, one) for one in (first, second, alone, count)] == [False, False, False, True]
    # The same card named by two widgets that are not neighbours: two cards, each of one widget, that folds
    apart = tab(first, alone, second, layout="groups")
    assert row_look.names(apart, second) and row_look.folds(apart, second)


def test_a_card_joins_only_the_widgets_without_a_button_in_a_panel_laid_out_in_groups():
    """Second review of 26/12/2026: a widget alone in a card it names hides its name there, and a spatial filter
    with a button in the margin stands in no card (``SharedCards._may_join``)."""
    solo = dict(RANGE, id="m1.w1", card="Solo")
    assert row_look.names(tab(solo, layout="groups"), solo) and row_look.folds(tab(solo, layout="groups"), solo)
    assert row_look.unseen(tab(solo, layout="groups"), solo, {"show_title": False, "folded": True}) == ""
    first, second = (row(id=name, kind="spatial", card="Steps") for name in ("m1.w1", "m1.w2"))
    series = tab(first, second, layout="groups")  # nothing but spatial filters: each has its button
    assert not row_look.names(series, second) and row_look.folds(series, second)  # a card of its own, under its name
    off = row(id="m1.w2", kind="spatial", card="Figures", on=False)  # turned off: it keeps its button
    mixed = tab(dict(RANGE, id="m1.w1", card="Figures"), off, dict(RANGE, id="m1.w3", card="Figures"), layout="groups")
    assert row_look.folds(mixed, mixed["rows"][2])  # the first of its own card: the filter between them parts them


@pytest.mark.parametrize("layout, one, look, word", [
    ("groups", "m1.w3", {"show_title": False}, "laid out in groups"),
    ("groups", "m1.w3", {"show_title": True}, "laid out in groups"),  # either way, nothing shows of it
    ("groups", "m1.w4", {"show_title": False}, "always show their name"),
    ("rows", "m1.w3", {"folded": True}, "laid out in rows"),
    ("rows", "m1.w2", {"folded": True}, "laid out in rows"),  # no card joins widgets there
    ("groups", "m1.w2", {"folded": True}, "folds with its first one, m1.w1: fold that one"),
    ("groups", "m1.w2", {"folded": True, "show_title": False}, "folds with its first one, m1.w1"),
    ("rows", "m1.w3", {"folded": False}, ""),  # unfolded: as it shows already
    ("rows", "m1.w3", {"show_title": False, "height": 80, "card": "x"}, ""),
    ("groups", "m1.w3", {"folded": True}, ""), ("rows", "m1.w4", {"folded": True}, ""),
    ("groups", "m1.w1", {"folded": True, "show_title": False}, "")])
def test_the_model_is_told_what_is_kept_and_shows_nothing(layout, one, look, word):
    rows = [dict(RANGE, id="m1.w1", card="Figures"), dict(RANGE, id="m1.w2", card="Figures"),
            dict(RANGE, id="m1.w3"), row(id="m1.w4", kind="stat")]
    said = row_look.unseen(tab(*rows, layout=layout), next(r for r in rows if r["id"] == one), look)
    assert (word in said and "{" not in said) if word else said == ""  # the tool formats its notes: no brace


# --- the icon of its button, its rank on the dashboard page (27/12/2026) --------------------------------------------

NEAR = row(kind="spatial", id="m1.w1", show_title=False)


def test_an_icon_is_one_of_the_words_of_the_panels_and_goes_back_to_the_one_of_its_kind():
    row_look.checked({"icon": "tree"})
    row_look.checked({"icon": ""})
    for wrong in ("nothing", 3, True, "../tree.png"):
        with pytest.raises(WidgetError, match="icon is one of these words.*tree"):
            row_look.checked({"icon": wrong})
    made = row_look.shown(NEAR, {"icon": "tree"})
    assert made["icon"] == icons.file_name("tree") and model.shows_only(NEAR, made)
    assert row_look.shown(made, {"icon": ""})["icon"] == kinds.get("spatial").icon
    assert row_look.shown(made, {"folded": True})["icon"] == made["icon"]
    assert row_look.alone({"options": {"icon": "tree"}}) is True


def test_a_widget_without_a_button_takes_no_icon():
    for kind in ("stat", "summary"):
        with pytest.raises(WidgetError, match="no button"):
            row_look.refused_before(kind, {"icon": "tree"})
        with pytest.raises(WidgetError, match="no button"):
            row_look.shown(row(kind=kind), {"icon": "tree"})
        row_look.refused_before(kind, {"icon": ""})


def test_the_icon_is_told_where_a_button_bears_it():
    first = row_look.shown(NEAR, {"icon": "tree"})
    series = tab(first, dict(NEAR, id="m1.w2"))
    assert row_look.told(first, series) == {"icon": "tree"} and row_look.unseen(series, first, {"icon": "tree"}) == ""
    assert row_look.told(dict(NEAR, id="m1.w2"), series) == {}
    mixed = tab(first, dict(RANGE, id="m1.w2"))
    assert row_look.told(first, mixed) == {} and row_look.unseen(mixed, first, {"icon": "tree"}) == row_look.ICON_KEPT
    off = dict(first, on=False)
    assert row_look.told(off, tab(off, dict(RANGE, id="m1.w2"))) == {"icon": "tree"}  # its button turns it on again


def test_the_rank_on_the_page_is_said_when_it_is_not_the_one_asked():
    assert row_look.on_page(None, 0, 3) == "" and row_look.on_page(1, 1, 3) == ""
    assert row_look.on_page(2, 11, 3) == ""  # past the last: the last
    said = row_look.on_page(2, 0, 3)
    assert "rank 2" in said and "not 0" in said and "dashboard.tiles" in said and "{" not in said
