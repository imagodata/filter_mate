# -*- coding: utf-8 -*-
"""What « Exclude » hid is ticked again in « Several » once it is shown again (26/12/2026).

A Filter hides the features it was made from, which stay the choice: the next one starts from them again. After Undo,
Unfilter or the Query Builder of QGIS their rows came back unticked, and Filter went on starting from them. The whole
way in QGIS is tests/qgis_headless/check_several_follows_filter.py."""
import ast
import importlib
import re
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from .test_feature_list_follows_filter import (  # noqa: F401 - offers and canvas are fixtures
    MUSEUMS, NAMES, PLACES, TREES, canvas, chosen, click, greyed, offers, shown, ticked)
from .test_linked_list_of_one_qt import SOURCE, Places, linked  # noqa: F401 - linked is a fixture
from .test_module_tab_qt import PKG, real_qt  # noqa: F401 - real_qt is a fixture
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

NOTHING = ("Nothing chosen", [])
HIDDEN = ("2 hidden by the filter", ["2 hidden by the filter", *TWO])


def said(at, on=True):
    """What the field and its tooltip say; the band and the line under the list say the same."""
    native_duo = importlib.import_module(PKG + ".ui.layout.native_duo")
    field = importlib.import_module(PKG + ".ui.widgets.check_field").CheckField(None, "comboBox_test", "Several")
    field.resize(600, 30)
    setattr(at.dock, native_duo.SEVERAL, at.several)
    card = SimpleNamespace(on=on, several=field, _dock=at.dock)
    for name in ("hidden", "said_hidden"):
        setattr(card, name, MethodType(getattr(native_duo.ChoiceCard, name), card))
    native_duo.ChoiceCard._say_several(card)
    names = [str(row[0]) for row in at.several.checkedItems()]
    duo = SimpleNamespace(counts=None, choice=card)
    band = native_duo.NativeDuo.band(duo, "multiple_selection", names, len(names), "", "Places")[0]
    line = at.several.items_le.placeholderText()
    assert line == ("" if names or band == "Nothing chosen" else band)
    if not on:
        return line
    assert field.text() == band
    return band, field.toolTip().splitlines()


def test_the_field_says_what_filter_starts_from_again(steps):  # noqa: F811
    at = steps(Places(), [1, 2], "multiple_selection")
    assert said(at) == ("Bastille, Concorde", TWO)
    for subset in ("museum", "museum", "4-5"):  # read again with the same filter, then with another one
        at.filtered(subset)
        assert said(at) == HIDDEN and said(at, on=False) == HIDDEN[0]
    at.filtered("", step=True)
    assert said(at) == ("Bastille, Concorde", TWO)
    at.filtered("museum", step=True)
    assert said(at) == HIDDEN
    click(at.several, "Louvre")
    assert said(at) == ("Louvre", ["Louvre"])
    at.several.deselect_all("De-select All")
    at.dock._last_multiple_selection_fids = None  # the dock hears « None »
    assert said(at) == NOTHING


@pytest.mark.parametrize("provider", ["WFS", "postgres", "spatialite", "memory"])
def test_it_is_not_said_where_filter_does_not_start_from_them(steps, provider):  # noqa: F811
    """A web service is asked for the rows ticked alone; elsewhere the features are read through the filter."""
    layer = Places(provider=provider)
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    layer.getFeatures = None  # nor is it asked
    assert at.kept() == [1, 2] and said(at) == NOTHING


def test_the_layer_answers_whatever_the_list_was_read_with(steps):  # noqa: F811
    """Closed, it is not read again while they stay hidden. Nothing is said once a filter shows one of them: its row
    comes ticked."""
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    at.several.hide()
    del at.several.read[:]
    layer.subset = "3-5"
    at.follower.follow()
    assert said(at) == HIDDEN and at.several.read == [""]  # their names, where Filter reads them
    for subset in ("2-5", ""):
        layer.subset = subset
        assert said(at) == NOTHING


def test_a_service_read_as_a_file_is_not_asked(steps, monkeypatch):  # noqa: F811
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    at = steps(Places(), [1, 2], "multiple_selection")
    at.filtered("museum")
    monkeypatch.setattr(probe, "counts_cheaply", lambda _layer: False)
    at.dock.current_layer.getFeatures = None
    assert said(at) == NOTHING


def test_the_layer_is_asked_once_for_a_choice_and_a_filter(steps, monkeypatch):  # noqa: F811
    """The band is written again for anything."""
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    del at.several.read[:]
    asked, read = [], Places.getFeatures
    monkeypatch.setattr(Places, "getFeatures", lambda read_one, request: asked.append(read_one.subset) or read(
        read_one, request))
    for turn in range(3):
        assert said(at) == HIDDEN
        layer.selected = (103 + turn,)  # what is selected on the map meanwhile is not the choice
    assert asked == ["museum", ""] and at.several.read == [""]  # does it show one, then how many there are
    at.dock._last_multiple_selection_fids = [2]
    assert said(at) == ("One hidden by the filter", ["One hidden by the filter", "Concorde"])
    layer.subset = "2-5"
    assert said(at) == NOTHING and asked == ["museum", ""] * 2 + ["2-5"]


def test_a_large_choice_is_counted_and_its_first_names_read(steps):  # noqa: F811
    """The names of thousands were read one packet after the other, for a tooltip of twenty lines."""
    at = steps(Places(TREES), [], "multiple_selection")
    at.dock._last_multiple_selection_fids = list(range(1, 51))
    at.filtered("51-60")
    looked = []
    rows_of = at.several.rowsOf
    at.several.rowsOf = lambda keys, read: looked.append(len(keys)) or rows_of(keys, read)
    text, lines = said(at)
    assert text == lines[0] == "50 hidden by the filter" and lines[1:] == [row[1] for row in TREES[:18]] + ["+32"]
    assert looked == [18]


@pytest.mark.parametrize("kept, of", [(None, None), ([1, 2], "trees")])
def test_it_is_not_said_once_the_dock_let_it_go(steps, kept, of):  # noqa: F811
    """Its layer left, then opened again while « One » is in use: the list remembers them, Filter does not. It starts
    from what is selected on the map then, that QGIS leaves selected when a filter hides it."""
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    at.dock._last_multiple_selection_fids, at.dock._last_multiple_selection_layer_id = kept, of
    assert chosen(at.several) == [1, 2] and said(at) == NOTHING
    layer.selected = (102, 101)
    assert said(at) == HIDDEN
    layer.selected = (102,)
    assert said(at) == ("One hidden by the filter", ["One hidden by the filter", "Concorde"])
    layer.selected = (102, 104)  # « Louvre » is shown: Filter starts from it alone
    assert said(at) == NOTHING


def test_what_the_dock_keeps_goes_before_what_is_selected_on_the_map(steps):  # noqa: F811
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    layer.selected = (104,)
    at.filtered("museum")
    assert said(at) == HIDDEN
    at.dock._last_multiple_selection_fids = [2]  # another choice, the map is the same
    assert said(at) == ("One hidden by the filter", ["One hidden by the filter", "Concorde"])


@pytest.mark.parametrize("group", ["single_selection", "custom_selection"])
@pytest.mark.parametrize("on", [True, False])
def test_what_is_selected_on_the_map_is_that_of_several_alone(steps, group, on):  # noqa: F811
    """One chosen in « One », then hidden: the line of « Several » said it. Filter reads the map for « Several »."""
    layer = Places()
    at = steps(layer, [], group)
    layer.selected = (102,)
    at.filtered("museum")
    layer.getFeatures = at.follower._copy = None  # nothing is opened nor read to learn it
    assert said(at, on) == (NOTHING if on else "")


def test_without_a_choice_nothing_is_opened(steps):  # noqa: F811
    """A second reading of the file was opened for each filtered layer made current."""
    at = steps(Places(), [], "multiple_selection")
    at.filtered("museum")
    at.follower._copy = None
    assert said(at) == NOTHING
    click(at.several, "Louvre")
    at.dock._last_multiple_selection_fids = [4]
    assert said(at) == ("Louvre", ["Louvre"])


def test_a_large_selection_that_is_shown_is_not_read(steps, monkeypatch):  # noqa: F811
    layer, asked, read = Places(TREES), [], Places.getFeatures
    at = steps(layer, [], "multiple_selection")
    at.filtered("1-40")
    monkeypatch.setattr(Places, "getFeatures", lambda read_one, request: asked.append(request.ids) or read(
        read_one, request))
    layer.selected = range(140, 100, -1)
    for _turn in range(3):
        assert said(at) == NOTHING
    assert asked == [[101], None]  # one of them, and whether it is shown
    layer.selected = range(150, 140, -1)
    assert said(at)[0] == "10 hidden by the filter"


def test_a_key_that_reads_as_an_id_is_not_taken_for_it(steps):  # noqa: F811
    layer = Places()
    at = steps(layer, [], "multiple_selection")
    at.filtered("museum")
    at.dock._last_multiple_selection_fids, layer.selected = [1, 2], (1, 2)
    assert said(at) == HIDDEN
    at.dock._last_multiple_selection_fids = None
    layer.feature = lambda _fid: SimpleNamespace(attribute=lambda _index: 4)
    assert said(at) == NOTHING


def another_one(at, _layer):
    """Of another project, with the same id and the same filter: the list still shows the first one."""
    at.dock.current_layer = Places()
    at.dock.current_layer.subset = "museum"


@pytest.mark.parametrize("change", [another_one, lambda at, layer: setattr(at.dock, "current_layer", None),
                                    lambda at, layer: at.dock.PROJECT_LAYERS.clear(),
                                    lambda at, layer: setattr(layer, "isEditable", lambda: True)])
def test_nothing_is_said_between_two_layers_nor_of_one_being_edited(steps, change):  # noqa: F811
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    at.filtered("museum")
    change(at, layer)
    assert said(at) == NOTHING


def test_from_exclude_to_add_and_back_it_is_said_again(steps):  # noqa: F811
    at = steps(Places(), [1, 2], "multiple_selection")
    at.filtered("museum")
    at.several.reads = lambda _layer: Places()
    at.several.read_again()
    assert said(at) == ("Bastille, Concorde", TWO)
    at.several.reads = None
    at.several.read_again()
    assert said(at) == HIDDEN


def test_what_the_filter_shows_is_not_said_hidden_when_the_list_has_no_row_for_it(steps):  # noqa: F811
    """Left out by an expression of the link, or beyond a list cut at its limit."""
    at = steps(Places(), [4], "multiple_selection")
    at.several.list_widgets["places"].setFilterExpression("orsay")
    at.filtered("museum")
    assert not ticked(at.several) and said(at) == NOTHING
    layer = Places(TREES)
    layer.subset = "1-50"
    at = steps(layer, [], "multiple_selection")
    at.several.list_widgets["places"].setLimit(5)
    at.filtered("1-50")
    at.dock._last_multiple_selection_fids = [40, 45]
    assert not ticked(at.several) and said(at) == NOTHING


def test_what_was_taken_on_the_map_is_named_as_its_row_would_be(steps):  # noqa: F811
    """It had no row ticked. « Shown by » changed, the names do; one deleted since is not among them."""
    layer = Places()
    at = steps(layer, [], "multiple_selection")
    at.dock._last_multiple_selection_fids = [1, 2]
    assert said(at) == NOTHING  # shown, unticked
    at.filtered("museum")
    assert said(at) == HIDDEN
    at.several._last_populate = (None, 0.0)
    at.several.setDisplayExpression("id", preserve_checked=True)
    assert said(at) == (HIDDEN[0], [HIDDEN[0], "1", "2"])
    layer.rows = [row for row in layer.rows if row[0] != 1]
    layer.subset = "4-5"
    assert said(at) == ("One hidden by the filter", ["One hidden by the filter", "2"])


# --- ticked and greyed: what Filter reads (26/12/2026) ---

def read_by_filter(at, keys, monkeypatch):
    """``get_exploring_features`` of the rows ticked: what it gives Filter to filter the other layers with."""
    choice = importlib.import_module(PKG + ".adapters.native_filter.choice")

    def matching(layer, expression):
        asked = {int(key) for key in re.findall(r"\d+", expression)}
        return [layer.feature(row[0] + 100) for row in layer.rows if layer.lets_through(row) and row[0] in asked]
    monkeypatch.setattr(choice, "features_matching", matching)
    whole = importlib.import_module(PKG + ".ui.controllers.whole_choices")
    monkeypatch.setattr(whole, "whole_choices", lambda dock: dock._fm_whole)  # the follower stands for it
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    controller = next(node for node in tree.body if getattr(node, "name", "") == "ExploringController")
    space = {"__package__": PKG + ".ui.controllers", "logger": MagicMock(), "QgsFeature": type(None)}
    names = ("get_exploring_features", "_beyond_filter")
    found = [node for node in controller.body if getattr(node, "name", "") in names]
    exec(compile(ast.Module(body=found, type_ignores=[]), str(SOURCE), "exec"), space)
    link = at.dock._exploring_ctrl
    for name in names:
        setattr(link, name, MethodType(space[name], link))
    features, expression = link.get_exploring_features([[str(key), key] for key in keys], True)
    return [feature.attribute(0) for feature in features], expression


@pytest.mark.parametrize("subset, keys, read", [("museum", [1, 4], [1, 4]), ("museum", [1, 2], [1, 2]),
                                               ("", [1, 4], [1, 4])])
def test_filter_reads_the_greyed_ones_too(steps, monkeypatch, subset, keys, read):  # noqa: F811
    """A row ticked that the filter hides is greyed: left out of the features while another one was shown, the layers
    to filter were read without it."""
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    monkeypatch.setattr(probe, "counts_cheaply", lambda _layer: True)
    layer = Places()
    at = steps(layer, keys, "multiple_selection")
    at.filtered(subset, wait=True)
    assert read_by_filter(at, keys, monkeypatch)[0] == read


@pytest.mark.parametrize("provider", ["postgres", "spatialite", "memory"])
def test_a_database_reads_what_it_shows(steps, monkeypatch, provider):  # noqa: F811
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    monkeypatch.setattr(probe, "counts_cheaply", lambda _layer: True)
    at = steps(Places(provider=provider), [1, 4], "multiple_selection")
    at.filtered("museum", wait=True)
    assert read_by_filter(at, [1, 4], monkeypatch)[0] == [4]


def test_refine_leaves_what_its_filter_hides_out_of_the_layers_filtered(steps, monkeypatch):  # noqa: F811
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    monkeypatch.setattr(probe, "counts_cheaply", lambda _layer: True)
    at = steps(Places(), [1, 4], "multiple_selection")
    at.filtered("museum", wait=True)
    at.follower.refines = lambda _layer: True
    assert read_by_filter(at, [1, 4], monkeypatch)[0] == [4]


@pytest.mark.parametrize("props, refines", [
    ({}, False), ({"has_combine_operator": False}, False),
    ({"has_combine_operator": True, "source_layer_combine_operator": "AND"}, True),
    ({"has_combine_operator": True, "source_layer_combine_operator": "OR"}, False)])
def test_which_word_refines(props, refines):
    whole = importlib.import_module(PKG + ".ui.controllers.whole_choices")
    dock = SimpleNamespace(PROJECT_LAYERS={"places": {"filtering": props}},
                           _combine_operator_to_index={"AND": 0, "OR": 2}.get)
    assert whole.WholeChoices.refines(SimpleNamespace(_dock=dock), Places()) is refines


@pytest.mark.parametrize("subset, keys, selected", [("museum", [1, 4], [104]), ("museum", [1, 2], [101, 102]),
                                                    ("", [1, 4], [101, 104]), ("museum", [1], [101])])
def test_one_read_beyond_the_filter_is_not_selected(steps, monkeypatch, subset, keys, selected):  # noqa: F811
    """Read with the others, it would be selected unseen. All hidden, or one alone: as before."""
    choice = importlib.import_module(PKG + ".adapters.native_filter.choice")
    monkeypatch.setattr(choice, "ids_shown", lambda read, _infos, asked: [
        row[0] + 100 for row in read.rows if read.lets_through(row) and row[0] in asked])
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    controller = next(node for node in tree.body if getattr(node, "name", "") == "ExploringController")
    space = {"__package__": PKG + ".ui.controllers"}
    found = [node for node in controller.body if getattr(node, "name", "") == "_ids_to_select"]
    exec(compile(ast.Module(body=found, type_ignores=[]), str(SOURCE), "exec"), space)
    layer = Places()
    at = steps(layer, keys, "multiple_selection")
    layer.subset = subset
    link = at.dock._exploring_ctrl
    features = [layer.feature(key + 100) for key in keys]
    assert sorted(space["_ids_to_select"](link, features, {"infos": {}})) == selected
