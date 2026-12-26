# -*- coding: utf-8 -*-
"""What « Exclude » hid is ticked again in « Several » once it is shown again (26/12/2026).

A Filter hides the features it was made from, which stay the choice: the next one starts from them again. After Undo,
Unfilter or the Query Builder of QGIS their rows came back unticked, and Filter went on starting from them. The whole
way in QGIS is tests/qgis_headless/check_several_follows_filter.py."""
import pytest

from .test_feature_list_follows_filter import (  # noqa: F401 - offers and canvas are fixtures
    MUSEUMS, NAMES, PLACES, TREES, canvas, chosen, click, greyed, offers, shown, ticked)
from .test_linked_list_of_one_qt import Places, linked  # noqa: F401 - linked is a fixture
from .test_module_tab_qt import real_qt  # noqa: F401 - real_qt is a fixture
from .test_step_lets_ticks_go_qt import steps  # noqa: F401 - steps is a fixture

pytestmark = pytest.mark.unit
TWO = NAMES[:2]


def still_the_choice(at, *fids):
    return chosen(at.several) == list(fids) == at.kept()


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_undo_gives_them_back_as_often_as_it_is_done_again(steps, provider):  # noqa: F811
    at = steps(Places(provider=provider), [1, 2], "multiple_selection")
    at.filtered("museum")
    assert not ticked(at.several) and still_the_choice(at, 1, 2)
    for _turn in range(2):
        at.filtered("", step=True)
        assert ticked(at.several) == TWO and still_the_choice(at, 1, 2) and shown(at.several) == NAMES
        assert at.several.items_le.text() == ", ".join(TWO)
        at.filtered("museum", step=True)  # done again, all is as the Filter left it
        assert not ticked(at.several) and still_the_choice(at, 1, 2) and at.several.items_le.text() == ""
    assert not at.told and not at.several.said


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_so_does_a_filter_taken_off_in_another_way(steps, provider):  # noqa: F811
    """Unfilter, a panel, the agent, the Query Builder: the list follows the filter by itself."""
    layer = Places(provider=provider)
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    layer.subset = ""
    at.follower.follow()
    at.read()
    assert ticked(at.several) == TWO and still_the_choice(at, 1, 2) and not greyed(at.several)
    assert at.offered() == TWO  # « One », linked


@pytest.mark.parametrize("provider, gesture, subset, read", [
    ("ogr", None, "", [""]), ("ogr", None, "2-5", ["2-5"]), ("ogr", None, "3-5", []), ("WFS", None, "", []),
    ("ogr", lambda several: several.deselect_all("De-select All"), "", [])])
def test_so_does_a_list_that_is_closed(steps, provider, gesture, subset, read):  # noqa: F811
    """Its field names what is ticked: « Nothing chosen », while Filter started from the two. A list that hides no
    choice waits to be opened, as one whose choice stays hidden; and that of a web service, where Filter starts from
    the rows ticked alone."""
    layer = Places(provider=provider)
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    if gesture:
        gesture(at.several)
    at.several.hide()
    del at.several.read[:]
    layer.subset = subset
    at.follower.follow()
    at.read()
    assert at.several.read == read and ticked(at.several) == (TWO if read else [])


def test_a_closed_list_is_asked_once_for_a_filter(steps):  # noqa: F811
    """Followed again for anything else (a word of FILTERING, a panel), the layer was read each time."""
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    at.several.hide()
    at.dock._exploring_ctrl.exploring_link_widgets = lambda: None  # it reads the layer too, as before
    layer.subset, layer.given = "3-5", 0
    asked = []
    rows_of = at.dock._exploring_ctrl._expression_of_rows
    at.dock._exploring_ctrl._expression_of_rows = lambda *args: asked.append(layer.subset) or rows_of(*args)
    for subset in ("museum", "3-5", "3-5", "", ""):
        layer.subset = subset
        at.follower.follow()
    assert asked == ["3-5", ""] and ticked(at.several) == TWO
    layer.subset = "museum"  # filtered again, and the filter taken off before the follower turned
    at.several._last_populate = (None, 0.0)
    at.several.setDisplayExpression("name", preserve_checked=True)
    assert not ticked(at.several)
    layer.subset = ""
    at.follower.follow()
    assert ticked(at.several) == TWO


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
@pytest.mark.parametrize("gesture, left", [(lambda several: click(several, "Louvre"), ["Louvre"]),
                                           (lambda several: several.deselect_all("De-select All"), [])])
def test_another_choice_made_meanwhile_stays(steps, provider, gesture, left):  # noqa: F811
    at = steps(Places(provider=provider), [1, 2], "multiple_selection")
    at.filtered("museum")
    gesture(at.several)
    at.filtered("", step=True)
    assert ticked(at.several) == left and chosen(at.several) == [NAMES.index(name) + 1 for name in left]


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_they_are_looked_for_beyond_a_list_cut_at_its_limit(steps, provider):  # noqa: F811
    at = steps(Places(TREES, provider=provider), [40, 50], "multiple_selection")
    at.several.list_widgets["places"].setLimit(5)
    at.filtered("1-30")
    assert not ticked(at.several) and still_the_choice(at, 40, 50)
    del at.several.read[:]
    at.filtered("1-30")
    assert at.several.read == ["1-30"]  # the same filter hides them still: not looked for again
    at.filtered("", step=True)
    assert ticked(at.several) == ["Tree 40", "Tree 50"] and len(shown(at.several)) == 7


def test_a_service_is_not_asked_for_them_while_the_filter_hides_them(steps):  # noqa: F811
    at = steps(Places(TREES, provider="WFS"), [40, 50], "multiple_selection")
    at.filtered("1-30")
    del at.several.read[:]
    at.filtered("1-30")
    assert at.several.read == ["1-30"]
    at.filtered("1-20")  # another filter that hides them: all its rows came, they are not among them
    assert at.several.read == ["1-30", "1-20"] and not ticked(at.several) and still_the_choice(at, 40, 50)


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_the_ones_still_hidden_stay_ticked_greyed(steps, provider):  # noqa: F811
    """A filter shows one of the two: the other one is still chosen, as a row a panel hides, and Redo leaves both, as
    the Filter had."""
    at = steps(Places(provider=provider), [1, 4], "multiple_selection")
    at.filtered("2-3")
    for _turn in range(2):
        at.filtered("museum", step=True)
        assert ticked(at.several) == ["Bastille", "Louvre"] and greyed(at.several) == ["Bastille"]
        assert still_the_choice(at, 1, 4) and shown(at.several) == ["Bastille", *MUSEUMS]
        at.filtered("2-3", step=True)
        assert not ticked(at.several) and still_the_choice(at, 1, 4)
    at.filtered("", step=True)
    assert ticked(at.several) == ["Bastille", "Louvre"] and not greyed(at.several) and still_the_choice(at, 1, 4)
    assert not at.told and not at.several.said


def test_a_custom_expression_leaves_out_what_it_does_not_keep(steps):  # noqa: F811
    """Of the two chosen, the filter shows both: the one left out by the expression is no row the filter hides."""
    at = steps(Places(), [4, 5], "multiple_selection")
    at.filtered("square")
    at.several.list_widgets["places"].setFilterExpression("louvre")
    at.filtered("museum")
    assert ticked(at.several) == ["Louvre"] == shown(at.several)


def test_two_filters_that_hide_them_are_undone_and_done_again(steps):  # noqa: F811
    at = steps(Places(), [1, 2], "multiple_selection")
    at.filtered("museum")
    at.filtered("4-5")
    for _turn in range(2):
        for subset, there in (("museum", []), ("", TWO), ("museum", []), ("4-5", [])):
            at.filtered(subset, step=True)
            assert ticked(at.several) == there and still_the_choice(at, 1, 2)


def test_a_step_back_to_a_filter_another_one_followed(steps):  # noqa: F811
    """The second one hides them too, then goes: the first had hidden them all the same."""
    at = steps(Places(), [1, 2], "multiple_selection")
    at.filtered("museum")
    at.filtered("4-5")
    at.filtered("")
    assert ticked(at.several) == TWO
    at.filtered("museum", step=True)
    assert not ticked(at.several) and still_the_choice(at, 1, 2) and not at.told


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_one_deleted_since_does_not_stop_redo(steps, provider):  # noqa: F811
    layer = Places(provider=provider)
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    layer.rows = layer.rows[1:]
    at.filtered("", step=True)
    assert ticked(at.several) == ["Concorde"]
    at.filtered("museum", step=True)
    assert not ticked(at.several) and chosen(at.several) == [2] and not at.told


def test_the_same_rows_ticked_since_are_another_choice(steps):  # noqa: F811
    """Made from what the layer shows: Redo hides them, they are no longer the choice, as for any step."""
    at = steps(Places(), [1, 2], "multiple_selection")
    at.filtered("museum")
    at.filtered("", step=True)
    for name in ("Bastille", "Bastille"):  # unticked, then ticked
        click(at.several, name)
    at.filtered("museum", step=True)
    assert not ticked(at.several) and not chosen(at.several)


@pytest.mark.parametrize("tick", [lambda several: click(several, "Louvre"),
                                  lambda several: several.setCheckedFeatureIds([1, 2, 4], emit_signal=False)])
def test_redo_hides_them_with_another_one_ticked(steps, tick):  # noqa: F811
    """By a click, or from the map: then the one left is the choice, this Filter was not made from the three."""
    at = steps(Places(), [1, 2], "multiple_selection")
    at.filtered("museum")
    at.filtered("", step=True)
    tick(at.several)
    at.dock._last_multiple_selection_fids = chosen(at.several)  # as announced
    at.filtered("museum", step=True)
    assert ticked(at.several) == ["Louvre"] and still_the_choice(at, 4) and at.told == [([4], True)]


def test_another_row_ticked_while_a_service_answers(steps):  # noqa: F811
    at = steps(Places(provider="WFS"), [1, 2], "multiple_selection")
    at.filtered("museum")
    at.filtered("", step=True, wait=True)
    click(at.several, "Louvre")
    at.read()
    assert ticked(at.several) == ["Louvre"] and chosen(at.several) == [4]


def test_another_row_ticked_while_a_service_answers_for_a_filter_that_hides_it(steps):  # noqa: F811
    """What was looked for is no longer the choice: the row ticked meanwhile goes with the Undo, as for any step."""
    at = steps(Places(provider="WFS"), [1, 2], "multiple_selection")
    at.filtered("museum")
    at.filtered("square", step=True, wait=True)
    click(at.several, "Louvre")
    at.dock._last_multiple_selection_fids = chosen(at.several)  # as announced
    at.read()
    assert not ticked(at.several) and not chosen(at.several) and at.kept() is None


def test_a_list_of_postgresql_that_waits_for_the_map_ticks_them_too(steps, canvas):  # noqa: F811
    at = steps(Places(provider="postgres"), [1, 2], "multiple_selection")
    at.filtered("museum")
    canvas.draws()
    at.filtered("", step=True)
    assert not ticked(at.several)
    canvas.drawn()
    at.turn()
    assert ticked(at.several) == TWO and still_the_choice(at, 1, 2)


def test_a_list_that_offers_what_the_filter_hides_ticks_them_greyed(steps):  # noqa: F811
    """« Add » chosen after an « Exclude », then « Exclude » again: the list reads the layer without its filter, then
    with it. The choice is the same all along: nothing is said, that would zoom on it or lose it."""
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    at.several.reads = lambda _layer: Places()
    at.several.read_again()
    assert shown(at.several) == NAMES and ticked(at.several) == TWO and greyed(at.several) == [*TWO, "Vosges"]
    at.several.reads = None
    at.several.read_again()
    assert shown(at.several) == MUSEUMS and still_the_choice(at, 1, 2) and not at.several.said
    at.several.reads = lambda _layer: Places()
    at.several.read_again()
    click(at.several, "Vosges")
    del at.several.said[:]
    at.several.reads = None
    at.several.read_again()
    assert not chosen(at.several) and [told[0] for told in at.several.said] == [[]]  # another choice: said, as before


def test_one_deleted_is_not_offered_with_what_the_filter_hides(steps):  # noqa: F811
    at = steps(Places(), [1, 2], "multiple_selection")
    at.filtered("museum")
    at.several.reads = lambda _layer: Places(PLACES[1:])
    at.several.read_again()
    assert ticked(at.several) == ["Concorde"] and shown(at.several) == NAMES[1:]


def test_a_custom_expression_linked_to_the_list_gives_them_back_too(steps):  # noqa: F811
    at = steps(Places(), [1, 2], "multiple_selection")
    listed = at.several.list_widgets["places"]
    for expression, left in (("louvre", []), ("", TWO)):
        listed.setFilterExpression(expression)
        at.several.setDisplayExpression("name", preserve_checked=True)
        assert ticked(at.several) == left and still_the_choice(at, 1, 2)


# --- said while it is hidden (26/12/2026) ---

def hidden(at):
    return [name for name, _fid in at.several.hiddenRows()], at.several.items_le.placeholderText()


SAID = (TWO, "2 hidden by the filter")
NOTHING = ([], "")


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_the_list_knows_what_the_filter_hides(steps, provider):  # noqa: F811
    at = steps(Places(provider=provider), [1, 2], "multiple_selection")
    assert hidden(at) == NOTHING
    for subset in ("museum", "museum", "4-5"):  # read again with the same filter, then with another one
        at.filtered(subset)
        assert hidden(at) == SAID
    at.filtered("", step=True)
    assert hidden(at)[0] == []
    at.filtered("museum", step=True)
    assert hidden(at) == SAID


@pytest.mark.parametrize("gesture", [lambda several: click(several, "Louvre"),
                                     lambda several: several.deselect_all("De-select All")])
def test_another_choice_leaves_nothing_hidden(steps, gesture):  # noqa: F811
    at = steps(Places(), [1, 2], "multiple_selection")
    at.filtered("museum")
    gesture(at.several)
    assert hidden(at)[0] == [] and (ticked(at.several) or hidden(at) == NOTHING)


@pytest.mark.parametrize("provider, subset, names", [
    ("ogr", "3-5", TWO), ("ogr", "", []), ("WFS", "3-5", []), ("WFS", "", [])])
def test_a_closed_list_says_it_as_long_as_it_is_known(steps, provider, subset, names):  # noqa: F811
    """A web service is not asked whether another filter hides them too, until the list is opened."""
    layer = Places(provider=provider)
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    at.several.hide()
    layer.subset = subset
    at.follower.follow()
    at.read()
    assert hidden(at)[0] == names


def test_it_is_not_said_once_the_filter_is_off_nor_beside_a_row_ticked(steps):  # noqa: F811
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    layer.subset = ""
    assert at.several.hiddenRows() == []  # its list is about to be read again
    at = steps(Places(), [1, 2, 4], "multiple_selection")
    at.filtered("museum")
    assert ticked(at.several) == ["Louvre"] and at.several.hiddenRows() == []  # Filter starts from that one


def test_what_is_taken_on_the_map_and_shown_is_not_hidden(steps):  # noqa: F811
    """Its rows are there, unticked; with one of the two hidden, that one is said, without a name: it had no row."""
    layer = Places()
    at = steps(layer, [], "multiple_selection")
    at.several.list_widgets["places"].setSelectedFeaturesList([["3", 3, True], ["4", 4, True]])
    assert at.several.hiddenRows() == []
    at.several.list_widgets["places"].read_with = ("museum", "", False)
    layer.subset = "museum"
    at.several.list_widgets["places"].filter_hides = True
    assert at.several.hiddenRows() == []
    at.several.list_widgets["places"].setSelectedFeaturesList([["3", 3, True], ["9", 9, True]])
    assert at.several.hiddenRows() == [("", 9)]


def test_what_an_expression_of_the_link_leaves_out_is_not_said_of_the_filter(steps):  # noqa: F811
    layer = Places()
    layer.subset = "museum"
    at = steps(layer, [4], "multiple_selection")
    at.several.list_widgets["places"].setFilterExpression("orsay")
    at.several.setDisplayExpression("name", preserve_checked=True)
    assert not ticked(at.several) and chosen(at.several) == [4] and hidden(at) == NOTHING


def test_a_row_a_panel_hides_is_ticked_still_then_hidden_with_the_others(steps):  # noqa: F811
    """Read twice with the filter of the panel, the row kept is not one that went."""
    layer = Places()
    at = steps(layer, [1, 4], "multiple_selection")
    layer.subset = "museum"
    at.follower.follow()
    assert greyed(at.several) == ["Bastille"] and hidden(at)[0] == []
    at.several._last_populate = (None, 0.0)
    at.several.setDisplayExpression("name", preserve_checked=True)
    assert at.several.list_widgets["places"].filter_hides is True
    at.filtered("2-3")
    assert hidden(at) == (["Bastille", "Louvre"], "2 hidden by the filter")
