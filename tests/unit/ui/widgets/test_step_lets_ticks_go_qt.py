# -*- coding: utf-8 -*-
"""Rows ticked in « Several » that Undo or Redo hides are no longer chosen (26/12/2026).

They left the list and stayed the choice: Filter went to features nothing showed as chosen, « One » offered them alone
once the filter was taken off in QGIS, and they were selected again when the layer was left and opened again. The whole
way in QGIS is tests/qgis_headless/check_several_follows_filter.py."""
import importlib
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from .test_feature_list_follows_filter import (  # noqa: F401 - offers and canvas are fixtures
    MUSEUMS, NAMES, TREES, Checked, canvas, chosen, greyed, offers, rows, shown, ticked)
from .test_linked_list_of_one_qt import Filed, Places, Reading, linked  # noqa: F401 - linked is a fixture
from .test_module_tab_qt import PKG, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit


class Follower(SimpleNamespace):
    """A signal keeps a method by a weak reference to its owner: a plain SimpleNamespace takes none."""


@pytest.fixture
def steps(linked, monkeypatch):  # noqa: F811
    """``make(layer, ticked, group)``: the list, its follower, and what FilterMate does to the layer."""
    whole = importlib.import_module(PKG + ".ui.controllers.whole_choices")
    monkeypatch.setattr(whole, "QgsVectorLayer", Places)
    monkeypatch.setattr(whole, "is_layer_valid", lambda _layer: True)

    def make(layer, chosen_there, group="single_selection"):
        several, offered, one = linked(layer, chosen_there, group)
        layer.subsetStringChanged = MagicMock()
        dock, told, due = one.dock, [], []
        dock._last_multiple_selection_fids = list(chosen_there)
        dock._last_multiple_selection_layer_id = "places"
        dock._suppress_tracking_zoom, dock._exploring_cache = False, MagicMock()
        dock._exploring_ctrl.exploring_features_changed = lambda ticks, _by_key: told.append(
            ([row[1] for row in ticks], dock._suppress_tracking_zoom))
        follower = Follower(_dock=dock, _several=lambda: several, _stepped={}, _heard={}, _listed={}, _list=None,
                            _hidden_by=None, _beyond=None, _filters={}, _reselect=None, _link_awaited=False,
                            _copy=lambda read: Places(read.rows),
                            _timer=MagicMock(), _changed=lambda *_args: due.append(1), of=lambda read: read,
                            hides=lambda _layer: False, forget_layers=lambda: None)
        for name in ("follow", "_follow_filter", "_take_list", "step_taken", "let_go", "_rows_came",
                     "_shows_choice_again", "_select_again", "without_filter", "hidden_choice"):
            setattr(follower, name, MethodType(getattr(whole.WholeChoices, name), follower))
        follower._take_list()
        dock._fm_whole = follower

        def turn():
            """The timer of the follower, once the event loop turns."""
            while due:
                del due[:]
                follower.follow()

        def read():
            while several.asked:
                several.asked.pop(0)()
            turn()

        def filtered(subset, step=False, wait=False):
            """Filter, or Undo and Redo (``step``), as FilterResultHandler: the list is read again, a web service
            answers after."""
            layer.subset = subset
            due.append(1)
            if step:
                follower.step_taken(layer)
            several._last_populate = (None, 0.0)
            several.setDisplayExpression("name", preserve_checked=True)
            if step:
                follower.let_go(layer)
            turn()
            if not wait:
                read()
        return SimpleNamespace(several=several, offered=offered, one=one, dock=dock, told=told, filtered=filtered,
                               read=read, turn=turn, follower=follower,
                               kept=lambda: dock._last_multiple_selection_fids)
    return make


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_the_rows_a_step_hides_are_no_longer_chosen(steps, provider):
    at = steps(Places(provider=provider), [1, 2], "multiple_selection")
    at.filtered("museum", step=True)
    assert at.several.currentSelectedFeatures() is False and at.kept() is None
    assert at.told == [([], True)]  # the map and the band follow, without a zoom
    assert at.several.items_le.text() == "" and at.dock._suppress_tracking_zoom is False
    at.dock._exploring_cache.invalidate.assert_called_with("places", "multiple_selection")
    at.filtered("", step=True)
    assert not ticked(at.several) and not chosen(at.several) and at.kept() is None and len(at.told) == 1


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_the_rows_a_step_leaves_stay_chosen(steps, provider):
    at = steps(Places(provider=provider), [5, 1, 3], "multiple_selection")
    at.filtered("museum", step=True)
    assert sorted(chosen(at.several)) == [3, 5] == sorted(at.kept()) and ticked(at.several) == [NAMES[2], NAMES[4]]
    assert at.told == [([3, 5], True)] and at.several.items_le.text() == ", ".join((NAMES[2], NAMES[4]))
    at.filtered("museum", step=True)
    assert sorted(chosen(at.several)) == [3, 5] and len(at.told) == 1  # nothing more went


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_one_offers_every_feature_once_the_filter_goes_in_qgis(steps, provider):
    """« One » in use, « Several » closed: its list is not read again as the filter is taken off."""
    layer = Places(provider=provider)
    at = steps(layer, [1, 2])
    at.several.hide()
    assert at.offered() == NAMES[:2]
    at.filtered("museum", step=True)
    assert layer.kept(at.one.text) == MUSEUMS and at.offered() == MUSEUMS  # at once, then each time it is linked
    layer.subset = ""
    assert at.offered() == NAMES
    assert not at.told and at.kept() is None  # what « One » selected on the map stays


def test_one_is_linked_again_at_once(steps):
    layer = Places()
    at = steps(layer, [1, 2])
    assert at.offered() == NAMES[:2]
    at.follower.follow = lambda: None  # its timer waits while the step ends
    at.filtered("museum", step=True)
    assert layer.kept(at.one.text) == MUSEUMS


def test_the_ones_left_are_told_as_a_click_tells_them(steps):
    """In the order of the list, that Filter reads too: a web service asked in another order is asked twice."""
    at = steps(Places(), [1, 3, 5], "multiple_selection")
    at.several.list_widgets["places"].setSelectedFeaturesList([["5", 5, True], ["1", 1, True], ["3", 3, True]])
    at.dock._exploring_ctrl.forget_ticks({"1"})
    assert at.told == [([3, 5], True)]


def test_what_is_kept_of_another_layer_is_not_touched(steps):
    at = steps(Places(), [1, 2])
    at.dock._last_multiple_selection_layer_id = "trees"
    at.filtered("museum", step=True)
    assert not chosen(at.several) and at.kept() == [1, 2]


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_a_filter_keeps_what_it_was_made_from(steps, provider):
    """« Exclude » hides the features it was asked to leave out, and the next Filter starts from them again."""
    at = steps(Places(provider=provider), [1, 2], "multiple_selection")
    at.filtered("museum")
    assert not ticked(at.several) and chosen(at.several) == [1, 2] == at.kept()
    at.filtered("museum")  # to more layers: the filter of this one is the same
    at.filtered("museum", step=True)  # undone, it still is
    assert chosen(at.several) == [1, 2] == at.kept() and not at.told
    at.filtered("3-4")
    for subset in ("museum", "", "museum"):  # Undo and Redo of these Filters leave the choice as they did
        at.filtered(subset, step=True)
        assert chosen(at.several) == [1, 2] == at.kept() and not at.told


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_a_row_beyond_a_list_cut_at_its_limit_stays_when_the_filter_shows_it(steps, provider):
    at = steps(Places(TREES, provider=provider), [1, 40, 50], "multiple_selection")
    at.several.list_widgets["places"].setLimit(5)
    at.filtered("20-45", step=True)
    assert at.several.list_widgets["places"].isTruncated()
    assert chosen(at.several) == [40] == at.kept() and at.told == [([40], True)]


def test_a_list_read_twice_by_a_step_lets_them_go_too(steps):
    """The second read looks only for the rows the first one left ticked."""
    layer = Places(TREES)
    at = steps(layer, [1, 40, 50], "multiple_selection")
    layer.subset = "20-45"
    at.follower.step_taken(layer)
    for _read in range(2):
        at.several._last_populate = (None, 0.0)
        at.several.setDisplayExpression("name", preserve_checked=True)
    at.follower.let_go(layer)
    assert chosen(at.several) == [40] == at.kept() and at.told == [([40], True)]


@pytest.mark.parametrize("limit, left", [(5, [42]), (1000, [])])
def test_a_row_ticked_while_a_service_answers(steps, limit, left):
    """On a list cut at its limit, nobody asked whether the filter hides it: it stays. A whole list says it does."""
    at = steps(Places(TREES, provider="WFS"), [1], "multiple_selection")
    at.several.list_widgets["places"].setLimit(limit)
    at.filtered("20-40", step=True, wait=True)
    assert at.several.takenAway() is None and chosen(at.several) == [1]
    rows(at.several)[41].setCheckState(Checked)
    at.several._emit_checked_items_update(force_emit=True)
    at.dock._last_multiple_selection_fids = chosen(at.several)  # as announced
    at.read()
    assert chosen(at.several) == left and at.kept() == (left or None)


def test_a_list_of_postgresql_that_waits_for_the_map_lets_them_go_too(steps, canvas):  # noqa: F811
    """Shown, it is not followed meanwhile: that would keep the hidden rows ticked, greyed."""
    at = steps(Places(provider="postgres"), [1, 3], "multiple_selection")
    canvas.draws()
    at.filtered("museum", step=True)
    assert at.several.isVisible() and chosen(at.several) == [1, 3]
    canvas.drawn()
    at.turn()
    assert chosen(at.several) == [3] == at.kept() and not greyed(at.several) and not at.follower._stepped


def test_a_list_a_service_failed_to_read_is_asked_again(steps):
    """Shown again, it went on offering what the filter before had left."""
    at = steps(Places(provider="WFS"), [1, 3])
    at.filtered("museum", step=True, wait=True)
    assert at.several.awaitsRows()
    at.follower.follow()
    assert len(at.several.asked) == 1  # it is on its way: not asked twice
    del at.several.asked[:]
    at.several._population_query.task = None  # the service could not be read
    at.follower.follow()
    at.read()
    # As for any change of the filter, the one it hides stays ticked, greyed: what is shown is what is used
    assert greyed(at.several) == [NAMES[0]] and chosen(at.several) == [1, 3] and not at.follower._stepped
    assert [name for name in shown(at.several) if name not in greyed(at.several)] == MUSEUMS


def test_a_row_looked_for_beyond_the_list_of_a_service_is_awaited(steps):
    at = steps(Places(TREES, provider="WFS"), [])
    at.several.list_widgets["places"].setTruncated(True)
    at.several.list_widgets["places"].takeItem(39)
    at.several.setCheckedFeatureIds([1, 40], emit_signal=False)  # selected on the map
    assert at.several.awaitsRows() and ticked(at.several) == ["Tree 01"]
    at.read()
    assert not at.several.awaitsRows() and ticked(at.several) == ["Tree 01", "Tree 40"]


def test_another_filter_before_a_service_answers_is_no_step(steps):
    at = steps(Places(provider="WFS"), [1, 3])
    at.filtered("museum", step=True, wait=True)
    at.filtered("square")
    assert not at.follower._stepped and chosen(at.several) == [1, 3] == at.kept()


def test_a_row_that_stays_ticked_though_hidden_is_still_chosen(steps):
    """The filter changed in QGIS or by a panel: the list keeps the row, greyed."""
    layer = Places()
    at = steps(layer, [1, 3])
    layer.subset = "museum"
    at.several.follow_filter()
    at.filtered("museum", step=True)
    assert greyed(at.several) == [NAMES[0]] and chosen(at.several) == [1, 3] and not at.follower._stepped


def test_the_step_of_a_layer_left_meanwhile_waits_for_it(steps):
    layer = Places(provider="WFS")
    at = steps(layer, [1, 2])
    at.filtered("museum", step=True, wait=True)
    at.dock.current_layer = other = Places([])
    other.id, other.subsetStringChanged = lambda: "trees", MagicMock()
    at.follower.step_taken(other)  # Undo there too, meanwhile
    at.read()
    assert at.follower._stepped["places"] == "museum" and chosen(at.several) == [1, 2]
    at.dock.current_layer = layer
    at.follower.follow()
    assert not chosen(at.several) and at.kept() is None and "places" not in at.follower._stepped


# --- selected on the map again once the filter changed (27/12/2026) ---

def on_map(at, monkeypatch, layer, checked=True, selected=(), group="multiple_selection", mine=True, cheap=True):
    """What ``_select_again`` selects, once a filter was followed."""
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    monkeypatch.setattr(probe, "counts_cheaply", lambda _layer: cheap)
    modes = importlib.import_module(PKG + ".ui.controllers.selection_modes")
    taken = []
    monkeypatch.setattr(modes, "select_quietly", lambda _layer, ids: taken.append(sorted(ids)))
    layer.selectedFeatureIds = lambda: list(selected)
    at.dock.current_exploring_groupbox = group
    at.dock.pushButton_checkable_exploring_selecting = SimpleNamespace(isChecked=lambda: checked)
    at.dock._exploring_ctrl._has_the_map = lambda: mine
    choice = importlib.import_module(PKG + ".adapters.native_filter.choice")
    monkeypatch.setattr(choice, "ids_shown", lambda read, _infos, keys: [
        row[0] + 100 for row in read.rows if read.lets_through(row) and row[0] in keys])
    at.follower._select_again(layer)
    return taken


def test_the_ticked_rows_are_selected_again_once_the_filter_changed(steps, monkeypatch):
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    at.follower._reselect = layer.id()
    assert on_map(at, monkeypatch, layer) == [[101, 102]]
    assert at.follower._reselect is None


@pytest.mark.parametrize("without", [{"checked": False}, {"selected": (104,)}, {"group": "single_selection"},
                                     {"mine": False}, {"cheap": False}])
def test_the_map_is_left_as_it_is(steps, monkeypatch, without):
    """« Select » off, a selection made since, another group, a map that is not EXPLORING's, a web service."""
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    at.follower._reselect = layer.id()
    assert on_map(at, monkeypatch, layer, **without) == []
    assert at.follower._reselect is None


def test_one_the_filter_hides_is_not_selected(steps, monkeypatch):
    layer = Places()
    at = steps(layer, [1, 4], "multiple_selection")
    at.follower._reselect = layer.id()
    layer.subset = "museum"
    assert on_map(at, monkeypatch, layer) == [[104]]


def test_nothing_is_selected_without_a_change_of_filter(steps, monkeypatch):
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    assert on_map(at, monkeypatch, layer) == []


def test_rows_on_their_way_are_selected_as_they_come(steps, monkeypatch):
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    at.follower._reselect = layer.id()
    at.several.awaitsRows = lambda: True
    assert on_map(at, monkeypatch, layer) == [] and at.follower._reselect == layer.id()
    at.several.awaitsRows = lambda: False
    assert on_map(at, monkeypatch, layer) == [[101, 102]]


@pytest.mark.parametrize("kind", [Places, Filed], ids=["short", "a long file"])
@pytest.mark.parametrize("closed", [False, True, "for a while"], ids=["list open", "list closed", "opened meanwhile"])
def test_what_exclude_hid_is_selected_again_once_shown(steps, monkeypatch, kind, closed):
    """2026-12-30: a task reads whether the filter shows them, of a long file: the rows were ticked again after it, and
    the map, looked at before, stayed bare."""
    tasks, layer = [], kind()

    def submit(_owner, _attribute, read, _description, compute, deliver, **_options):
        tasks.append(Reading(read, compute, deliver))
        return tasks[-1]
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.qgis.async_query"), "submit_query", submit)
    at = steps(layer, [1, 2], "multiple_selection")
    monkeypatch.setattr(importlib.import_module(PKG + ".ui.controllers.whole_choices"), "whole_choices",
                        lambda _dock: SimpleNamespace(schedule=at.follower._changed))
    selected = on_map(at, monkeypatch, layer)

    def settle():
        at.read()
        while tasks:
            tasks.pop(0).end()
            at.read()
    at.filtered("museum")  # « Exclude » hides the two
    settle()
    assert not ticked(at.several) and not selected
    if closed:
        at.several.hide()
    layer.subset = ""
    at.follower.follow()
    if closed == "for a while":
        at.several.show()
    settle()
    assert ticked(at.several) == NAMES[:2] and selected == [[101, 102]] and at.follower._reselect is None


def test_the_filter_that_changed_is_noted(steps):
    """As ``follow`` reads it: the first one of a layer is no change."""
    layer = Places()
    at = steps(layer, [1, 2], "multiple_selection")
    at.follower.follow()
    assert at.follower._reselect is None
    selected = []
    at.follower._select_again = lambda read: selected.append(at.follower._reselect)
    layer.subset = "museum"
    at.dock._exploring_cache.reset_mock()
    at.follower.follow()
    assert selected == [layer.id()]
    at.dock._exploring_cache.invalidate.assert_any_call(layer.id(), "multiple_selection")
