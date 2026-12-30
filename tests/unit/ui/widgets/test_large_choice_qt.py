"""« Several » of EXPLORING on a choice of many features (28/12/2026): a click in a chart selected 75,000 of 300,000,
and QGIS was held 3 s to read them, add their rows and tick them. The rows follow a part at a time, and the features are
read in a task; whoever asks what is chosen gets it at once.

The widget is the real one, on a layer that stands for QGIS, with a few rows that count for many. The whole way in QGIS
is tests/qgis_headless/check_long_layers_stay_alive.py."""
import ast
import gc
import importlib
import random
import sys
import threading
import time
from contextlib import nullcontext
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from .test_feature_list_follows_filter import (  # noqa: F401 - offers and canvas are fixtures
    TREES, Checked, Layer, Request, Row, canvas, click, offers, rows, shown, ticked)
from .test_module_tab_qt import _APP, PKG, ROOT, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit
KEYS = [row[0] for row in TREES]
SOURCE = ROOT / "ui" / "controllers" / "exploring_controller.py"


class Trees(Layer):
    """Their ids in QGIS are their keys."""
    selected = ()

    def __init__(self, **options):
        super().__init__(TREES, **options)


class Asked(Request):
    def setLimit(self, limit):  # noqa: N802 - QGIS name
        return super().setLimit(None if limit < 0 else limit)

    def setSubsetOfAttributes(self, *_args):  # noqa: N802 - QGIS name
        return self

    setNoAttributes = setSubsetOfAttributes  # noqa: N815 - QGIS name


@pytest.fixture
def many(offers, monkeypatch):  # noqa: F811
    """``many(layer, limit, ticked)``: the list, for which more than 8 rows are many, put 3 at a time."""
    module = importlib.import_module(PKG + ".ui.widgets.custom_widgets")
    tasks = importlib.import_module(PKG + ".adapters.qgis.async_query")
    facets = importlib.import_module(PKG + ".adapters.modules.facets")
    reads = importlib.import_module(PKG + ".adapters.modules.long_reads")
    submitted, clock, unknown = [], [0.0], set()

    def features(layer, request):
        chosen = getattr(layer, "chosen", None)
        return (feature for feature in module.safe_iterate_features(layer, request)
                if chosen is None or feature.id() in chosen)

    def as_now(layer):
        """A snapshot: its filter as it is now."""
        copy = Trees(provider=layer.provider)
        copy.rows, copy.subset = layer.rows, layer.subset
        return copy

    def submit(owner, attribute, layer, _text, compute, deliver, loading=None, quiet=False, in_slices=False,
               given_up_by=()):
        slot, whole = SimpleNamespace(task=object(), over=[]), as_now(layer)

        def cancel():
            if slot.task is not None:
                slot.task = None
                [call() for call in slot.over]
        slot.cancel = cancel
        setattr(owner, attribute, slot)
        read = SimpleNamespace(isCanceled=lambda: False, features=lambda request, source=None: features(
            whole if source is None else source, request))

        def end(fails=False):
            """The reading is over; what it read is of the layer as it was when it was asked for."""
            if slot.task is None:
                return
            if in_slices:
                steps = compute(read)
                while True:
                    try:
                        next(steps)
                    except StopIteration as done:
                        found = done.value
                        break
            else:
                found = compute(read)
            slot.task = None
            if not fails:
                deliver(found)
            [call() for call in slot.over]
        slot.end, slot.in_slices, slot.given_up_by, slot.quiet = end, in_slices, given_up_by, quiet
        submitted.append(slot)
        return SimpleNamespace(when_settled=slot.over.append)

    def selected_in(layer):
        """What is selected in it now, in the layer as it is now: OGR gives what the filter hides of it too."""
        copy = as_now(layer)
        copy.chosen = set(layer.selected)
        if layer.provider == "ogr":
            copy.subset = ""
        return copy
    monkeypatch.setattr(module, "ROWS_AT_ONCE", 8)
    monkeypatch.setattr(module, "QgsFeatureRequest", Asked)
    monkeypatch.setattr(importlib.import_module("qgis.core"), "QgsVectorLayerSelectedFeatureSource", selected_in,
                        raising=False)

    def monotonic():
        clock[0] += tasks.SLICE / 3.5
        return clock[0]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=monotonic, perf_counter=lambda: 0.0))
    monkeypatch.setattr(facets, "variables_of", lambda _layer, column: None if column[1] in unknown else [])
    monkeypatch.setattr(facets, "evaluated_in", lambda _layer, _variables: lambda _fields: None)
    monkeypatch.setattr(reads, "geopackage", lambda _layer: None)
    monkeypatch.setattr(reads, "read_in", lambda task, request, gather, _file, source=None, some=False: gather(
        task.features(request, source)))
    monkeypatch.setattr(tasks, "read_now", lambda layer, compute, quiet: (True, compute(SimpleNamespace(
        features=lambda request, source=None: features(layer if source is None else source, request)))))
    monkeypatch.setattr(tasks, "task_source", lambda layer, make: make(layer))

    def make(layer, limit=1000, ticked=()):  # noqa: F811
        widget = offers(layer, limit, ticked)
        widget.list_widgets["places"].put_all()
        monkeypatch.setattr(tasks, "submit_query", submit)
        widget.submitted, widget.unknown, widget.ends = submitted, unknown, []
        widget.populationFinished.connect(lambda: widget.ends.append(ticked_now(widget)))
        return widget
    return make


def ticked_now(widget):
    return [row[1] for row in widget.list_widgets["places"].ticked()]


def listed(widget):
    return widget.list_widgets["places"]


def turns(widget, count=1000):
    """The event loop turns until the rows are put."""
    while listed(widget)._following is not None and count:
        count -= 1
        _APP.processEvents()
        listed(widget)._follower.setInterval(0)


def state(widget):
    """All that shows of the list, and what it says to who asks."""
    here = listed(widget)
    return dict(
        rows=[(item.text(), item.data(3), item.checkState(), item.data(4), item.isHidden()) for item in rows(widget)],
        looks=[(item.data(3), item.data(6), item.data(9)) for item in rows(widget) if item.checkState() == Checked],
        features=plain(here.getFeaturesList()), total=here.getTotalFeaturesListCount(),
        chosen=plain(here.getSelectedFeaturesList()), said=widget.items_le.text(), ticked=here.ticked(),
        checked=widget.checkedItems(), asked=plain(widget.currentSelectedFeatures() or []))


def plain(rows_):
    """A row, a list or a tuple: many of them are tuples, that Python does not go through to free its memory."""
    return [tuple(row) for row in rows_]


def test_what_is_ticked_is_known_at_once_and_the_rows_follow(many):
    widget = many(Trees())
    assert widget.setCheckedFeatureIds(KEYS[:20], emit_signal=False) == 20
    assert widget.getCheckedFeatureIds() == KEYS[:20] and not ticked(widget)  # no row was gone through yet
    said = widget.items_le.text()
    assert said.startswith("Tree 01") and widget.ends == []
    turns(widget, 1)
    assert 0 < len(ticked(widget)) < 20 and widget.getCheckedFeatureIds() == KEYS[:20]
    turns(widget)
    assert len(ticked(widget)) == 20 and widget.items_le.text() == said and widget.ends == [KEYS[:20]]
    assert not widget.said  # none of it is a choice made in the list


def test_what_is_ticked_is_sorted_once_until_a_row_changes(many):
    widget = many(Trees(), ticked=(KEYS[8], KEYS[2], KEYS[5]))
    said = listed(widget).by_name()
    assert said == sorted(listed(widget).ticked(), key=lambda row: row[0]) and len(said) == 3
    assert listed(widget).by_name() is said
    given = widget.checkedItems()
    assert [row[:2] for row in given] == [list(row[:2]) for row in said] and all(len(row) == 4 for row in given)
    given[0][0], given[0][3] = "another", None
    assert widget.checkedItems()[0][:2] == list(said[0][:2]), "who asks may write in his own"
    widget.setCheckedFeatureIds(KEYS[4:5], emit_signal=False)
    assert [row[1] for row in listed(widget).by_name()] == KEYS[4:5]


def _played(many, monkeypatch, moves, few, limit, provider="ogr"):
    module = importlib.import_module(PKG + ".ui.widgets.custom_widgets")
    widget = many(Trees(provider=provider), limit, KEYS[:3])
    monkeypatch.setattr(module, "ROWS_AT_ONCE", 10_000 if few else 8)
    found = []
    for name, value, steps in moves:
        if name == "tick":
            widget.setCheckedFeatureIds(value, emit_signal=False)
        elif name == "untick":
            widget.uncheck_feature(value)
        elif name == "none":
            widget.deselect_all("De-select All")
        elif name == "all":
            widget.select_all("Select All")
        elif name == "filter":
            widget.layer.subset = value
            widget._last_populate = (None, 0.0)
            widget._populate_features_sync("name", preserve_checked=True)
        elif name == "text":
            widget.filter_le.setText(value)
            widget._filter_debounce_timer.stop()
            widget.filter_items(value)
        found.append((widget.getCheckedFeatureIds(), widget.items_le.text(),
                      plain(listed(widget).getSelectedFeaturesList())))
        turns(widget, steps)
    turns(widget)
    return state(widget), found


def _moves(draw):
    for _number in range(draw.randint(1, 6)):
        name = draw.choice(["tick", "tick", "tick", "none", "untick", "filter", "all", "text"])
        yield name, {"tick": sorted(draw.sample(KEYS, draw.randint(0, 30))), "untick": draw.choice(KEYS),
                     "filter": draw.choice(["", "tree", "5-40"]), "text": draw.choice(["", "tree 1"])}.get(name)


@pytest.mark.parametrize("seed", range(40))
def test_many_rows_end_as_a_few_do(many, monkeypatch, seed):
    """The same choices, unticks, filters and searches, on the list that goes through its rows at once and on the one
    that puts them a part at a time."""
    draw = random.Random(seed)
    moves, limit = [(*move, 1000) for move in _moves(draw)], draw.choice([5, 20, 1000])
    (got, on_the_way), (expected, before) = (_played(many, monkeypatch, moves, few, limit) for few in (False, True))
    for number, move in enumerate(moves):
        assert (move, on_the_way[number]) == (move, before[number]), moves
    assert not [(name, value, expected[name]) for name, value in got.items() if value != expected[name]], (limit, moves)


@pytest.mark.parametrize("seed", range(40))
def test_a_choice_made_before_the_rows_of_the_last_one_are_put(many, monkeypatch, seed):
    """What is ticked is the same. The rows of a choice left meanwhile, that the list was cut before, are not added to it
    to be shown unticked."""
    draw = random.Random(seed)
    moves, limit = [(*move, draw.choice([0, 1, 3])) for move in _moves(draw)], draw.choice([5, 20, 1000])
    (got, on_the_way), (expected, before) = (_played(many, monkeypatch, moves, few, limit) for few in (False, True))
    for number, move in enumerate(moves):
        (keys, said, chosen), (keys_before, said_before, chosen_before) = on_the_way[number], before[number]
        assert (move, sorted(keys), said, chosen) == (move, sorted(keys_before), said_before, chosen_before), moves
    there = {row[1] for row in got["rows"]}
    left = [row for row in expected["rows"] if row[1] not in there]
    assert not [row for row in left if row[2] == Checked or row[1] in KEYS[:5]], (limit, moves)
    assert sorted(got["rows"]) == sorted(row for row in expected["rows"] if row not in left), (limit, moves)
    assert got["total"] == len(got["rows"]) and [row[1] for row in got["features"]] == [row[1] for row in got["rows"]]
    assert sorted(row[0] for row in got["looks"]) == sorted(row[0] for row in expected["looks"])
    assert (got["checked"], got["asked"], got["said"]) == (expected["checked"], expected["asked"], expected["said"])


def test_the_rows_are_no_object_python_goes_through(many):
    """Each row made here was one more to go through, whenever Python looks for what to free: 0.1 s more for 300,000 of
    them, in one go (QGIS 4.4, 28/12/2026)."""
    def held():
        gc.collect()
        return sum(type(one).__name__ == "QListWidgetItem" for one in gc.get_objects())
    before = held()
    widget = many(Trees(), 1000, KEYS[:20])
    assert widget.list_widgets["places"].count() == len(KEYS) and held() == before


def test_the_features_selected_on_the_map_are_read_in_a_task(many):
    layer = Trees()
    layer.selected = KEYS[10:40]
    widget, told = many(layer, 20, KEYS[:2]), []
    layer.rows = layer.rows[::-1]  # QGIS gives those of a layer in memory in no order
    del widget.read[:]
    widget.tickSelected(told.append)
    layer.selected = KEYS[:5]  # what is selected later is another choice
    asked, = widget.submitted
    assert widget.awaitsTicks() and widget.awaitsRows() and not widget.read and not told and asked.quiet
    assert ticked(widget) == ["Tree 01", "Tree 02"]  # those of before stay meanwhile
    asked.end()
    assert not widget.awaitsTicks() and told == [KEYS[10:40]] and widget.getCheckedFeatureIds() == KEYS[10:40]
    turns(widget)
    assert ticked(widget) == ["Tree %02d" % key for key in KEYS[10:40]] and listed(widget).count() == 40
    assert widget.items_le.text().startswith("Tree 11") and not widget.said


def test_who_uses_the_choice_has_it_read_at_once(many):
    """Filter clicked just after the click in the chart: it starts from the features selected, never from those of
    before."""
    layer = Trees()
    layer.selected = KEYS[10:40]
    for ask in ("getCheckedFeatureIds", "checkedItems", "currentSelectedFeatures"):
        widget, told = many(layer, 20, KEYS[:2]), []
        widget.tickSelected(told.append)
        assert [row if ask == "getCheckedFeatureIds" else row[1] for row in getattr(widget, ask)()] == KEYS[10:40]
        assert told == [KEYS[10:40]] and not widget.awaitsTicks()
        widget.submitted[-1].end()  # the task had begun: what it read is no longer waited for
        assert told == [KEYS[10:40]]


def test_what_is_chosen_is_what_was_selected_whatever_the_filter_becomes(many):
    layer = Trees()
    layer.selected = KEYS[10:40]
    widget, told = many(layer, 1000), []
    widget.tickSelected(told.append)
    layer.subset = "1-5"  # Filter, before the task ends: it is given up
    widget.submitted[-1].cancel()
    assert widget.awaitsTicks() and not told
    _APP.processEvents()
    assert told == [KEYS[10:40]] and not widget.awaitsTicks()


def test_another_choice_takes_the_place_of_the_one_being_read(many):
    layer = Trees()
    layer.selected = KEYS[10:40]
    for other in (lambda widget: widget.setCheckedFeatureIds([4], emit_signal=False),
                  lambda widget: widget.setCheckedFeatureIds([], emit_signal=False),
                  lambda widget: widget.deselect_all("De-select All")):
        widget, told = many(layer, 1000, [1]), []
        widget.tickSelected(told.append)
        other(widget)
        now = widget.getCheckedFeatureIds()
        assert now == ([4] if now else []) and not widget.awaitsTicks()
        widget.submitted[-1].end()
        _APP.processEvents()
        turns(widget)
        assert widget.getCheckedFeatureIds() == now and not told


def test_a_task_that_fails_leaves_the_choice_to_this_thread(many):
    layer = Trees()
    layer.selected = KEYS[10:40]
    widget, told = many(layer, 1000, [1]), []
    widget.tickSelected(told.append)
    widget.submitted[-1].end(fails=True)
    assert not told and widget.awaitsTicks()
    _APP.processEvents()
    assert told == [KEYS[10:40]]


def test_the_rows_of_a_join_are_read_on_this_thread_a_part_at_a_time(many):
    layer = Trees()
    layer.selected = KEYS[10:40]
    widget, told = many(layer, 1000), []
    widget.unknown.add("name")
    widget.tickSelected(told.append)
    asked = widget.submitted[-1]
    assert asked.in_slices and "beforeCommitChanges" in asked.given_up_by and "willBeDeleted" in asked.given_up_by
    asked.end()
    assert told == [KEYS[10:40]]


def test_a_row_clicked_while_they_are_put_is_the_one_clicked(many):
    widget = many(Trees())
    widget.resize(300, 2000)
    widget.show()
    widget.setCheckedFeatureIds(KEYS[:20], emit_signal=False)
    click(widget, "Tree 02")
    assert widget.getCheckedFeatureIds() == [1, *KEYS[2:20]] and len(ticked(widget)) == 19


def test_the_list_of_another_layer_takes_the_choice_of_this_one_first(many):
    layer = Trees()
    layer.selected = KEYS[10:40]
    widget, told = many(layer, 1000), []
    widget.tickSelected(told.append)
    widget.reset()
    assert not widget.awaitsTicks()
    widget.submitted[-1].end()
    _APP.processEvents()
    assert not told


def test_a_list_emptied_while_its_rows_are_put_puts_none(many):
    widget = many(Trees())
    widget.setCheckedFeatureIds(KEYS[:20], emit_signal=False)
    listed(widget).clear()
    _APP.processEvents()
    assert listed(widget).count() == 0 and listed(widget).ticked() == [] and not listed(widget).takes_time()


def _under_another_filter(many, monkeypatch, few=False, typed="", limit=5):
    """Eight trees ticked, then another filter, and thirty trees selected on the map; ``few``: as a few rows are read."""
    module = importlib.import_module(PKG + ".ui.widgets.custom_widgets")
    layer = Trees()
    widget, told = many(layer, limit, KEYS[:8]), []
    if typed:
        widget.filter_le.setText(typed)
        widget._filter_debounce_timer.stop()
        widget.filter_items(typed)
        turns(widget)
    layer.subset, layer.selected = "8-50", KEYS[10:40]
    widget._last_populate = (None, 0.0)
    del widget.read[:], widget.ends[:]
    if few:
        monkeypatch.setattr(module, "ROWS_AT_ONCE", 10_000)
        widget.follow_filter()
        widget.setCheckedFeatureIds(KEYS[10:40], emit_signal=False)
    else:
        widget.tickSelected(told.append)
    return SimpleNamespace(widget=widget, told=told, layer=layer, asked=widget.submitted[-1] if not few else None)


@pytest.mark.parametrize("typed, limit", [("", 5), ("", 1000), ("tree 1", 5), ("tree 1", 25), ("tree 2", 20)])
def test_the_rows_of_the_list_come_with_those_to_tick_after_another_filter(many, monkeypatch, typed, limit):
    """2026-12-28: a click in a chart, once a panel had filtered the layer, read the list again on the thread of the
    interface, then the 75,000 rows ticked before, 0.6 s, to untick them."""
    at = _under_another_filter(many, monkeypatch, typed=typed, limit=limit)
    widget, said = at.widget, at.widget.items_le.text()
    assert widget.awaitsTicks() and not widget.read
    at.asked.end()
    assert widget.awaitsTicks() and not at.told and widget.items_le.text() == said  # the rows first, those ticked then
    assert listed(widget).getSubsetString() == "8-50" and not ticked(widget) and not widget.ends
    _APP.processEvents()
    turns(widget)
    assert at.told == [KEYS[10:40]] and not widget.awaitsTicks() and not widget.said
    assert widget.read == ["", "8-50", "8-50"], \
        "by the task, and no more: those selected, that OGR finds by their ids, those of them the filter shows, then the list"
    got = state(widget)
    expected = state(_under_another_filter(many, monkeypatch, few=True, typed=typed, limit=limit).widget)
    left = {(row[0], row[1]) for row in expected["rows"]} - {(row[0], row[1]) for row in got["rows"]}
    assert left <= {(TREES[key - 1][1], key) for key in KEYS[:8]}, "no longer chosen: they were listed to be unticked"
    rows_ = sorted(row for row in expected["rows"] if row[:2] not in left)
    if typed:  # the rows added for the choice were not hidden by the text, but by the next reading of the list
        got["rows"], rows_ = ([row[:4] for row in kept] for kept in (got["rows"], rows_))
    assert sorted(got["rows"]) == rows_
    assert got["said"] == expected["said"] and got["checked"] == expected["checked"]
    assert listed(widget).isTruncated() is (limit < 20 or limit < 43 and not typed)


def test_the_choice_is_used_between_the_rows_of_the_list_and_those_to_tick(many, monkeypatch):
    at = _under_another_filter(many, monkeypatch)
    at.asked.end()
    assert at.widget.getCheckedFeatureIds() == KEYS[10:40] and at.told == [KEYS[10:40]]
    _APP.processEvents()
    turns(at.widget)
    assert at.told == [KEYS[10:40]] and len(ticked(at.widget)) == 30 and len(at.widget.read) == 3


def test_another_choice_between_the_rows_of_the_list_and_those_to_tick(many, monkeypatch):
    at = _under_another_filter(many, monkeypatch)
    at.asked.end()
    at.widget.setCheckedFeatureIds([12], emit_signal=False)
    _APP.processEvents()
    turns(at.widget)
    assert at.widget.getCheckedFeatureIds() == [12] == [row[1] for row in listed(at.widget).ticked()] and not at.told


def test_a_list_only_this_thread_can_read_follows_the_filter_as_it_is_shown(many, monkeypatch):
    layer = Trees()
    widget, told = many(layer, 5, KEYS[:3]), []
    widget.unknown.add("name")
    layer.subset, layer.selected = "8-50", KEYS[10:40]
    widget.tickSelected(told.append)
    assert widget.submitted[-1].in_slices
    widget.submitted[-1].end()
    _APP.processEvents()
    turns(widget)
    assert told == [KEYS[10:40]] and listed(widget).getSubsetString() == "" and len(ticked(widget)) == 30
    widget._last_populate = (None, 0.0)
    assert widget.follow_filter() is True and widget.getCheckedFeatureIds() == KEYS[10:40]
    assert set(shown(widget)) == {TREES[key - 1][1] for key in (*range(8, 13), *KEYS[10:40])}


@pytest.mark.parametrize("link, by_the_task", [('"name" <> 1', 3), ('"label" <> 1', 2)], ids=["its own", "joined"])
def test_a_link_on_a_joined_field_is_not_for_a_task_to_read(many, monkeypatch, link, by_the_task):
    """2026-12-28: the expression that links « Several » to « One » leaves the rows out as they are read: with a joined
    field, the worker read the layer it is joined to."""
    at = _under_another_filter(many, monkeypatch)
    widget = at.widget
    widget._drop_awaited()
    widget.unknown.add("label")
    listed(widget).setFilterExpression(link)
    del widget.read[:]
    widget.tickSelected(at.told.append)
    assert not widget.submitted[-1].in_slices
    widget.submitted[-1].end()
    _APP.processEvents()
    assert len(widget.read) == by_the_task and at.told == [KEYS[10:40]]


def test_a_feature_that_cannot_be_read_does_not_lose_the_others(many, monkeypatch):
    """As in the list read at once (``_populate_features_sync``)."""
    layer = Trees()
    layer.selected = KEYS[10:40]
    widget, told = many(layer), []
    row_of = type(widget)._row_from_feature

    def row(feature, *given):
        if feature.id() == 12:
            raise KeyError("id")
        return row_of(feature, *given)
    monkeypatch.setattr(type(widget), "_row_from_feature", staticmethod(row))
    widget.tickSelected(told.append)
    widget.submitted[-1].end()
    assert told == [[key for key in KEYS[10:40] if key != 12]]


def test_rows_that_are_not_all_put_leave_the_list_free(many):
    """An error on the way: the list would have said for ever that its rows are still being put."""
    widget, ended = many(Trees(), ticked=KEYS[:2]), []
    listed(widget).followed.connect(lambda: ended.append(True))

    def fails():
        yield
        raise RuntimeError("a row that is gone")
    listed(widget).follow([("Tree 09", 9, True)], fails())
    turns(widget)
    assert ended == [True] and listed(widget)._following is None and not listed(widget)._follower.isActive()
    assert ticked_now(widget) == KEYS[:2], "what its rows say"


def test_what_was_selected_with_the_filter_of_now_is_known_to_be_shown(many):
    layer = Trees()
    layer.selected = KEYS[10:40]
    widget = many(layer, 20, KEYS[:2])
    assert not widget.showsTicks()  # ticked in the list: the filter may hide some
    widget.tickSelected(lambda _keys: None)
    widget.submitted[-1].end()
    _APP.processEvents()
    assert widget.showsTicks()
    layer.subset = "20-60"
    assert not widget.showsTicks()
    layer.subset = ""
    widget.setCheckedFeatureIds(KEYS[:30], emit_signal=False)
    assert not widget.showsTicks()


@pytest.mark.parametrize("read", ["by a task", "a part at a time", "at once"])
@pytest.mark.parametrize("subset", ["41-60", "39-60", "8-60"], ids=["all hidden", "all but two", "none hidden"])
def test_what_the_filter_of_a_file_hides_of_a_large_selection_is_not_ticked(many, monkeypatch, subset, read):
    """2026-12-30: OGR gives by their ids the features selected that its filter hides. 6,000 of them were ticked, and Filter
    started from them; 4,000 were not: they are chosen, and no row shows them."""
    module, layer = importlib.import_module(PKG + ".ui.widgets.custom_widgets"), Trees()
    layer.subset, layer.selected = subset, KEYS[10:40]
    left = [key for key in KEYS[10:40] if layer.lets_through(TREES[key - 1])]
    widget, told = many(layer, 5), []
    if read == "a part at a time":
        widget.unknown.add("name")
    widget.tickSelected(told.append)
    if read != "at once":
        widget.submitted[-1].end()
        _APP.processEvents()
    assert widget.getCheckedFeatureIds() == left and told == [KEYS[10:40]] and widget.showsTicks()
    turns(widget)
    got = state(widget)
    few = many(layer, 5)
    monkeypatch.setattr(module, "ROWS_AT_ONCE", 10_000)
    few.setCheckedFeatureIds(KEYS[10:40], emit_signal=False)
    assert got == state(few) and few.getCheckedFeatureIds() == left


def test_a_list_that_offers_what_the_filter_hides_ticks_it(many):
    """« Add »: its rows are read in the layer without its filter."""
    layer = Trees()
    layer.subset, layer.selected = "39-60", KEYS[10:40]
    widget = many(layer)
    widget.reads = lambda _layer: Trees()
    widget.tickSelected(lambda _keys: None)
    widget.submitted[-1].end()
    assert sorted(widget.getCheckedFeatureIds()) == KEYS[10:40]


# --- the reading itself: nothing is replaced between the list and QGIS --------------------------------------------------

class Given(Asked):
    """A feature request that keeps what it is given, copied as QgsFeatureRequest(request) does."""
    Flag = SimpleNamespace(NoGeometry=1, NoFlags=0, SubsetOfAttributes=2)
    feedback = None

    def __init__(self, other=None):
        super().__init__()
        vars(self).update(vars(other) if other is not None else {})

    def flags(self):
        return 0

    def setFeedback(self, feedback):  # noqa: N802 - QGIS name
        self.feedback = feedback

    def setTimeout(self, _milliseconds):  # noqa: N802 - QGIS name
        pass


class Feedback:
    canceled = False

    def cancel(self):
        self.canceled = True


class Text(str):
    """The expression of a calculated field."""

    def hasParserError(self):  # noqa: N802 - QGIS name
        return False

    def referencedVariables(self):  # noqa: N802 - QGIS name
        return set()

    referencedFunctions = referencedColumns = referencedVariables  # noqa: N815 - QGIS names


class Places(Trees):
    """What each row says is a calculated field, or not."""

    def __init__(self, calculated, **options):
        super().__init__(**options)
        self.calculated = calculated

    def fields(self):
        names = ["id", "name"]
        fields = MagicMock(indexOf=lambda name: names.index(name) if name in names else -1,
                           at=lambda index: SimpleNamespace(name=lambda: names[index]))
        fields.__len__.return_value = 2
        fields.lookupField = fields.indexOf
        return fields

    def expressionField(self, index):  # noqa: N802 - QGIS name
        return "'Tree ' || 1" if self.calculated and index else ""

    def vectorJoins(self):  # noqa: N802 - QGIS name
        return []

    def dataProvider(self):  # noqa: N802 - QGIS name
        return SimpleNamespace(storageType=lambda: "GeoJSON")


@pytest.fixture
def on_qgis(offers, monkeypatch):  # noqa: F811
    """``on_qgis(layer)``: the list, on sources, requests and tasks that do as those of QGIS 4.4. ``tasks``: those given to
    its manager. A worker stops at the third feature until ``goes_on``; ``here``: how many readings were made by
    ``on_main_thread``."""
    core, at = importlib.import_module("qgis.core"), SimpleNamespace(tasks=[], reached=threading.Event(),
                                                                     goes_on=threading.Event(), here=0, asked=False)

    class Task:
        Flag = SimpleNamespace(CanCancel=1)
        canceled = False

        def __init__(self, *_given):
            pass

        def isCanceled(self):  # noqa: N802 - QGIS name
            return self.canceled

        def cancel(self):
            self.canceled = True

        def setDependentLayers(self, _layers):  # noqa: N802 - QGIS name
            pass

    class Source:
        def __init__(self, layer):
            self.rows, self.calculated, self.evaluated = [row for row in layer.rows if layer.lets_through(row)], \
                layer.calculated, False

        def getFeatures(self, request):  # noqa: N802 - QGIS name
            assert not (self.calculated and self.evaluated), "QGIS 4.4 crashes: a calculated field read twice from it"
            self.evaluated = True
            at.here += at.asked
            return self.features(request)

        def features(self, request):
            for number, row in enumerate(self.rows):
                if number == 3 and threading.current_thread() is not threading.main_thread():
                    at.reached.set()
                    at.goes_on.wait(5)
                if request.feedback is not None and request.feedback.canceled:
                    return
                yield Row(id=row[0], name=row[1])

    class Selected(Source):
        def __init__(self, layer):
            super().__init__(layer)
            self.rows = [row for row in self.rows if row[0] in layer.selected]
    for name, value in dict(
            QgsTask=Task, QgsFeedback=Feedback, QgsVectorLayerFeatureSource=Source, QgsFeatureRequest=Given,
            QgsVectorLayerSelectedFeatureSource=Selected, QgsExpression=Text, QgsApplication=SimpleNamespace(
                taskManager=lambda: SimpleNamespace(addTask=at.tasks.append))).items():
        monkeypatch.setattr(core, name, value, raising=False)

    def make(layer):  # noqa: F811
        widget = offers(layer)
        reads = PKG + ".adapters.qgis"
        monkeypatch.delitem(sys.modules, reads + ".async_query")
        monkeypatch.setattr(sys.modules[reads], "async_query", importlib.import_module(reads + ".async_query"))
        monkeypatch.setattr(importlib.import_module(reads + ".source_capability_probe"), "is_remote_layer", lambda _of: False)
        module, facets = (importlib.import_module(PKG + name) for name in (
            ".ui.widgets.custom_widgets", ".adapters.modules.facets"))
        monkeypatch.setattr(module, "QgsFeatureRequest", Given)
        monkeypatch.setattr(facets, "variables_of", lambda _layer, column: [])
        monkeypatch.setattr(facets, "evaluated_in", lambda _layer, _variables: lambda _fields: None)
        return widget
    at.make = make
    return at


@pytest.mark.parametrize("calculated", [False, True], ids=["a field of its own", "a calculated field"])
@pytest.mark.parametrize("when", ["as the task reads", "once the task failed"])
def test_filter_clicked_as_the_features_selected_are_read_has_them_all(on_qgis, calculated, when):
    """2026-12-28: this thread read what the task was reading: the same request, with the feedback of the task given up,
    so that nothing was chosen; and the same source, a crash of QGIS 4.3 and 4.4 when what the rows say is calculated."""
    layer = Places(calculated)
    layer.selected = KEYS[10:40]
    widget, told = on_qgis.make(layer), []
    widget.tickSelected(told.append)
    task, = on_qgis.tasks
    worker = threading.Thread(target=task.run)
    worker.start()
    assert on_qgis.reached.wait(5)
    if when == "once the task failed":
        task.cancel()
        on_qgis.goes_on.set()
        worker.join(5)
        task.finished(False)
        _APP.processEvents()
    chosen = widget.getCheckedFeatureIds()
    on_qgis.goes_on.set()
    worker.join(5)
    assert chosen == KEYS[10:40] and told == [KEYS[10:40]] and task.isCanceled() and task.error is None


def test_what_is_selected_in_a_virtual_layer_is_read_where_the_layers_of_its_query_live(on_qgis, monkeypatch):
    """2026-12-28: its query reads the memory layers of the project in the thread that asks (n° 347)."""
    layer = Places(False, provider="virtual")
    layer.selected = KEYS[10:40]
    widget, told = on_qgis.make(layer), []
    on_main = importlib.import_module(PKG + ".adapters.qgis.main_thread_reads")
    facts = importlib.import_module(PKG + ".infrastructure.utils.layer_facts")
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", SimpleNamespace(instance=lambda: SimpleNamespace(
        mapLayers=lambda: {"towns": object()})))
    monkeypatch.setattr(facts, "memory_layer_names", lambda _layers: {"towns"}, raising=False)

    def asked(function, *args):
        on_qgis.asked = True
        try:
            return function(*args)
        finally:
            on_qgis.asked = False
    monkeypatch.setattr(on_main, "on_main_thread", asked)
    on_qgis.goes_on.set()
    widget.tickSelected(told.append)
    task, = on_qgis.tasks
    worker = threading.Thread(target=task.run)
    worker.start()
    worker.join(5)
    assert task.error is None and on_qgis.here == 1, "read from the worker"
    task.finished(True)
    assert told == [KEYS[10:40]]


# --- what asks the list ---------------------------------------------------------------------------------------------

@pytest.fixture
def sync(many, monkeypatch):
    """``sync(layer, ticked, group)``: EXPLORING, told that the selection of the map changed."""
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    controller = next(node for node in tree.body if getattr(node, "name", "") == "ExploringController")
    names = ("_sync_widgets_from_qgis_selection", "_sync_multiple_selection_from_qgis", "_tick_what_is_selected")
    space = {"__package__": PKG + ".ui.controllers", "logger": MagicMock(), "SignalBlocker": lambda _widget: nullcontext(),
             "group_for_count": importlib.import_module(PKG + ".ui.controllers.selection_modes").group_for_count,
             "QgsFeatureRequest": lambda: SimpleNamespace(setLimit=lambda limit: SimpleNamespace(limit=limit))}
    found = [node for node in controller.body if getattr(node, "name", "") in names]
    assert len(found) == len(names)
    exec(compile(ast.Module(body=found, type_ignores=[]), str(SOURCE), "exec"), space)

    def make(layer, limit=1000, ticked=()):  # noqa: F811
        widget = many(layer, limit, ticked)
        dock = MagicMock(current_layer=layer, widgets_initialized=True, current_exploring_groupbox="multiple_selection",
                         PROJECT_LAYERS={"places": {"infos": {"primary_key_name": "id"}}},
                         _last_multiple_selection_fids=list(ticked),
                         widgets={"EXPLORING": {"MULTIPLE_SELECTION_FEATURES": {"WIDGET": widget}}})
        explored = SimpleNamespace(_dockwidget=dock, _sync_single_selection_from_qgis=MagicMock())
        for name in names:
            setattr(explored, name, MethodType(space[name], explored))
        return SimpleNamespace(widget=widget, dock=dock, explored=explored)
    return make


class Selected(Trees):
    def selectedFeatureCount(self):  # noqa: N802 - QGIS name
        return len(self.selected)

    def getSelectedFeatures(self, request):  # noqa: N802 - QGIS name
        """By their ids: OGR gives those its filter hides too (adapters/qgis/selected_features.py)."""
        return iter([Picked(id=key) for key in self.selected
                     if self.provider == "ogr" or self.lets_through(self.rows[key - 1])][:request.limit])

    def selectedFeatures(self):  # noqa: N802 - QGIS name
        assert len(self.selected) <= 8, "read whole, geometry and all, on the thread of the interface"
        return [Picked(id=key) for key in self.selected]


class Picked(dict):
    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def fields(self):
        return [SimpleNamespace(name=lambda: "id")]


def test_a_large_selection_of_the_map_is_not_read_here(sync):
    layer = Selected()
    layer.selected = KEYS[10:40]
    at = sync(layer, 20, [1, 2])
    at.explored._sync_widgets_from_qgis_selection()
    (first, _second), count = at.explored._sync_single_selection_from_qgis.call_args.args
    assert first["id"] == 11 and count == 30  # « One » shows the first one, as before
    assert at.widget.awaitsTicks() and at.dock._last_multiple_selection_fids == [1, 2]
    at.dock._exploring_cache.invalidate.assert_called_once_with("places", "multiple_selection")
    at.widget.submitted[-1].end()
    assert at.widget.getCheckedFeatureIds() == KEYS[10:40] == at.dock._last_multiple_selection_fids
    assert at.dock._last_multiple_selection_layer_id == "places"
    at.dock._update_exploring_buttons_state.assert_called_once_with()
    at.dock.refresh_selection_strip.assert_called_once_with()


@pytest.mark.parametrize("subset, one", [("1-5", None), ("40-60", 40), ("39-60", None)],
                         ids=["none of them", "a single one", "two of them"])
def test_what_the_filter_hides_of_a_large_selection_does_not_count(sync, canvas, subset, one):  # noqa: F811
    """Selected on the map, then hidden by a filter: 2026-12-28, past 5,000 of them, « Several » opened for a single one
    left, and lost what it held when none was. Of a layer in memory: a file gives them all (the test below)."""
    layer = Selected(provider="memory")
    layer.selected = KEYS[10:40]
    at = sync(layer, 1000, [1, 2])
    layer.subset, at.dock.current_exploring_groupbox = subset, "single_selection"
    opened = at.explored._configure_groupbox = MagicMock()
    at.explored._sync_widgets_from_qgis_selection()
    shown_, count = at.explored._sync_single_selection_from_qgis.call_args.args
    if subset == "39-60":
        opened.assert_called_once_with("multiple_selection")
        assert at.widget.awaitsTicks() and shown_[0]["id"] == 39
        return
    assert count == len(shown_) == (0 if one is None else 1) and not opened.called and not at.widget.awaitsTicks()
    assert at.widget.getCheckedFeatureIds() == ([1, 2] if one is None else [one])


def test_a_file_gives_a_large_selection_whatever_its_filter_hides(sync):
    """OGR finds a feature by its id, hidden or not: « Several » opens, as it does for a few."""
    layer = Selected()
    layer.selected = KEYS[10:40]
    at = sync(layer, 1000, [1, 2])
    layer.subset, at.dock.current_exploring_groupbox = "1-5", "single_selection"
    opened = at.explored._configure_groupbox = MagicMock()
    at.explored._sync_widgets_from_qgis_selection()
    opened.assert_called_once_with("multiple_selection")
    assert at.widget.awaitsTicks() and at.explored._sync_single_selection_from_qgis.call_args.args[1] == 30


def test_the_list_is_not_read_again_here_for_a_large_selection(sync):
    layer = Selected()
    at = sync(layer, 20, [1, 2])
    layer.subset, layer.selected = "8-50", KEYS[10:40]
    del at.widget.read[:]
    at.explored._sync_widgets_from_qgis_selection()
    assert at.widget.awaitsTicks() and not at.widget.read
    at.widget.submitted[-1].end()
    assert at.widget.getCheckedFeatureIds() == KEYS[10:40] and listed(at.widget).getSubsetString() == "8-50"
    assert len(at.widget.read) == 3  # by the task


@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.parametrize("collects", [True, False])
def test_python_frees_its_memory_after_the_turn_that_ticks_a_large_selection(sync, monkeypatch, collects, fails):
    """2026-12-29: it went through all it holds as the rows were ticked, or as the band told of them in the same turn:
    0.15 to 0.18 s of the 0.33 s QGIS was held (QGIS 4.4)."""
    time.sleep(.002)
    _APP.processEvents()  # the test before ticked rows too, and Python was to free its memory after it
    layer, seen = Selected(), []
    layer.selected = KEYS[10:40]
    at = sync(layer)
    real = at.widget.setCheckedFeatureIds

    def ticks(*given, **options):
        seen.append(gc.isenabled())
        if fails:
            raise RuntimeError("the list went")
        return real(*given, **options)
    monkeypatch.setattr(at.widget, "setCheckedFeatureIds", ticks)
    at.dock.refresh_selection_strip.side_effect = lambda: seen.append(gc.isenabled())
    at.explored._sync_widgets_from_qgis_selection()
    was = gc.isenabled()
    try:
        gc.enable() if collects else gc.disable()
        try:
            at.widget.submitted[-1].end()
        except RuntimeError:
            assert fails
        assert seen == [False] * (1 if fails else 2) and not gc.isenabled()
        until = time.monotonic() + (5 if collects else .1)
        while not gc.isenabled() and time.monotonic() < until:
            _APP.processEvents()
        assert gc.isenabled() is collects, "stopped by another, it stays so"
    finally:
        gc.enable() if was else gc.disable()


def test_a_short_selection_of_the_map_is_ticked_at_once(sync):
    layer = Selected()
    layer.selected = [4, 7]
    at = sync(layer)
    at.explored._sync_widgets_from_qgis_selection()
    assert at.widget.getCheckedFeatureIds() == [4, 7] == at.dock._last_multiple_selection_fids
    assert not at.widget.submitted and not at.dock._exploring_cache.invalidate.called


def test_a_large_selection_of_a_layer_left_meanwhile_is_not_the_one_of_the_next(sync):
    layer = Selected()
    layer.selected = KEYS[10:40]
    at = sync(layer)
    at.explored._sync_widgets_from_qgis_selection()
    at.dock.current_layer = Selected()
    at.widget.submitted[-1].end()
    assert at.dock._last_multiple_selection_fids == [] and not at.dock.refresh_selection_strip.called


@pytest.fixture
def counts(many, monkeypatch):
    """What tells of the layers to filter how many features Filter will leave them, for the rows ticked."""
    targets = importlib.import_module(PKG + ".ui.controllers.target_counts")
    choice = importlib.import_module(PKG + ".adapters.native_filter.choice")
    monkeypatch.setattr(targets.reads, "MOST_CHOSEN", 12)
    monkeypatch.setattr(targets, "choice_layer", lambda _dock, layer: layer)
    looked = []

    def let_through(layer, _infos, keys, at_most):
        looked.append(len(keys))
        shown_ = [Shape(key) for key in keys if layer.lets_through(layer.rows[key - 1])]
        return "the keys", shown_ if len(shown_) <= at_most else None
    monkeypatch.setattr(choice, "features_let_through", let_through)

    def make(layer, ticked):  # noqa: F811
        widget = many(layer, 1000, ticked)
        cache = importlib.import_module(PKG + ".infrastructure.cache.exploring_cache").ExploringFeaturesCache()
        dock = SimpleNamespace(current_exploring_groupbox="multiple_selection", PROJECT_LAYERS={"places": {"infos": {}}},
                               _exploring_cache=cache, widgets={"EXPLORING": {"MULTIPLE_SELECTION_FEATURES": {
                                   "WIDGET": widget}}})
        # As the controller: read again when nothing is kept of them
        dock.get_current_features = MagicMock(side_effect=lambda: tuple(map((cache.get("places", "multiple_selection") or {
            "features": [], "expression": "read again"}).get, ("features", "expression"))))
        told = SimpleNamespace(_dock=dock, _many=None)
        for name in ("_chosen", "_uncounted"):
            setattr(told, name, MethodType(getattr(targets.TargetCounts, name), told))
        return SimpleNamespace(told=told, dock=dock, widget=widget, looked=looked)
    return make


class Shape(SimpleNamespace):
    """A feature, with its geometry."""

    def __init__(self, key):
        super().__init__(id=lambda: key, hasGeometry=lambda: True, geometry=lambda: SimpleNamespace(isNull=lambda: True))


class Edited(Trees):
    modified = False

    def isModified(self):  # noqa: N802 - QGIS name
        return self.modified


def test_too_many_features_to_be_counted_are_not_read(counts):
    layer = Edited()
    at = counts(layer, KEYS[:40])
    assert at.told._chosen(layer, "replace") is None and at.told._chosen(layer, "replace") is None
    assert at.looked == [40] and not at.dock.get_current_features.called  # once
    layer.modified = True
    assert at.told._chosen(layer, "replace") is None and at.looked == [40, 40]


def test_the_ones_the_filter_hides_do_not_count(counts):
    layer = Edited()
    at = counts(layer, KEYS[:40])
    layer.subset = "30-60"
    choice = at.told._chosen(layer, "replace")
    assert at.looked == [40] and choice.ids == KEYS[29:40] and len(choice.shapes) == 11
    layer.subset = "20-60"
    assert at.told._uncounted(layer) and at.looked == [40, 40]


def test_those_the_filter_leaves_of_many_are_read_once(counts):
    """2026-12-30: 75,000 ticked, then a filter: they were gone through to learn how many it leaves, then again to read
    them, on the thread of the interface: 1 s more for a GeoJSON."""
    layer = Edited()
    at = counts(layer, KEYS[:40])
    layer.subset = "30-60"
    at.told._chosen(layer, "replace")
    assert at.dock.get_current_features()[1] == "the keys", "as the dock reads them, for Filter too"
    layer.subset = "50-60"
    at.dock.get_current_features.reset_mock()
    assert at.told._chosen(layer, "replace") is None and at.told._chosen(layer, "replace") is None
    assert at.looked == [40, 40] and not at.dock.get_current_features.called, "none is shown: there is nothing to read"


def test_another_choice_of_many_is_counted_again(counts):
    layer = Edited()
    at = counts(layer, KEYS[:40])
    layer.subset = "30-60"
    assert at.told._chosen(layer, "replace") is not None and at.told._chosen(layer, "replace") is not None
    assert at.looked == [40], "once for the same one"
    at.widget.setCheckedFeatureIds(KEYS[25:60])
    assert at.told._chosen(layer, "replace") is None and at.looked == [40, 35], "31 of them are shown"


def test_many_are_counted_where_they_are_chosen(counts, monkeypatch):
    """« Add » offers what the filter hides: Filter takes the 40, not the 11 that are shown."""
    layer, whole = Edited(), Edited()
    at = counts(layer, KEYS[:40])
    layer.subset = "30-60"
    targets = importlib.import_module(PKG + ".ui.controllers.target_counts")
    monkeypatch.setattr(targets, "choice_layer", lambda _dock, _layer: whole)
    assert at.told._chosen(layer, "add") is None and at.looked == [40]
    assert not at.dock.get_current_features.called


def test_a_few_features_are_read_as_before(counts):
    layer = Edited()
    at = counts(layer, KEYS[:12])
    at.told._chosen(layer, "replace")
    assert not at.looked and at.dock.get_current_features.called


def test_those_selected_on_the_map_are_not_counted_again(counts):
    """QGIS goes through a layer in memory to count them: 0.2 s at each click in a chart."""
    layer = Edited()
    layer.selected = KEYS[10:40]
    at = counts(layer, [1])
    at.widget.tickSelected(lambda _keys: None)
    at.widget.submitted[-1].end()
    _APP.processEvents()
    assert at.told._chosen(layer, "replace") is None and not at.looked
    layer.subset = "35-60"
    at.told._chosen(layer, "replace")
    assert at.looked == [30] and at.dock.get_current_features.called


def test_those_a_file_hides_are_not_taken_for_too_many(counts):
    """2026-12-29: selected on the map while a filter hides most of them, the layers to filter lost their numbers: OGR
    gives them all the same, and they were said to be shown."""
    layer = Edited()
    layer.subset, layer.selected = "35-60", KEYS[10:40]
    at = counts(layer, [])
    at.widget.tickSelected(lambda _keys: None)
    at.widget.submitted[-1].end()
    _APP.processEvents()
    at.told._chosen(layer, "replace")
    assert not at.looked and at.dock.get_current_features.called  # the 6 that are left are ticked, and no other


def test_the_numbers_wait_for_the_features_being_read(counts):
    layer = Edited()
    layer.selected = KEYS[10:40]
    at = counts(layer, [1])
    at.widget.tickSelected(lambda _keys: None)
    assert at.told._chosen(layer, "replace") is None
    assert at.widget.awaitsTicks() and not at.dock.get_current_features.called  # nor brought here


def test_the_words_of_the_choice_stay_until_the_rows_come(many, monkeypatch):
    """« Nothing chosen », or the features of before with their names: neither is what the click chose."""
    native = importlib.import_module(PKG + ".ui.layout.native_duo")
    whole = importlib.import_module(PKG + ".ui.controllers.whole_choices")
    strip = importlib.import_module(PKG + ".ui.controllers.coverage_dock_extras")
    monkeypatch.setattr(whole, "QgsVectorLayer", Trees)
    monkeypatch.setattr(whole, "is_layer_valid", lambda _layer: True)
    layer = Trees()
    layer.selected = KEYS[10:40]
    layer.subsetStringChanged = MagicMock()
    widget = many(layer, 1000, [1])
    dock = SimpleNamespace(widgets_initialized=True, current_layer=layer, _filtering_in_progress=False,
                           current_exploring_groupbox="multiple_selection", _last_multiple_selection_fids=[2],
                           _last_multiple_selection_layer_id="places",
                           widgets={"EXPLORING": {"MULTIPLE_SELECTION_FEATURES": {"WIDGET": widget}}},
                           **{native.SEVERAL: widget})
    card = SimpleNamespace(_dock=dock, hidden=MagicMock(return_value=(0, [])), several=MagicMock(), on=True)
    follower = SimpleNamespace(_dock=dock, _several=lambda: widget, _timer=MagicMock(), forget_layers=MagicMock(),
                               _heard={}, _changed=MagicMock())
    extras = SimpleNamespace(dockwidget=dock)
    widget.tickSelected(lambda _keys: None)
    native.ChoiceCard._say_several(card)
    whole.WholeChoices.follow(follower)
    assert not card.hidden.called and not follower.forget_layers.called and widget.awaitsTicks()
    follower._timer.start.assert_called_once_with(300)  # looked at again: the filter may have changed meanwhile
    assert whole.WholeChoices.hidden_choice(follower) == (0, [])
    assert strip.CoverageDockExtras._awaits_ticks(extras) is True
    dock.current_exploring_groupbox = "single_selection"
    assert strip.CoverageDockExtras._awaits_ticks(extras) is False
    widget.submitted[-1].end()
    dock.current_exploring_groupbox = "multiple_selection"
    assert strip.CoverageDockExtras._awaits_ticks(extras) is False
    native.ChoiceCard._say_several(card)
    assert card.hidden.called


@pytest.fixture
def zoom(real_qt, monkeypatch):  # noqa: F811
    """``zoom(layer, ids, file)``: the map goes to them; ``(canvas, what the task runs, what gives it to the map)``."""
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    node = next(node for node in ast.walk(tree) if getattr(node, "name", "") == "_zoom_to_many")
    space = {"__package__": PKG + ".ui.controllers", "QgsFeatureRequest": lambda: SimpleNamespace(
        setFilterFids=lambda ids: SimpleNamespace(setNoAttributes=lambda: SimpleNamespace(
            filterFids=lambda: ids, filterRect=lambda: SimpleNamespace(isNull=lambda: True))))}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec"), space)
    asked = []

    def make(layer, ids, file=None):
        monkeypatch.setattr(importlib.import_module(PKG + ".adapters.qgis.async_query"), "submit_query",
                            lambda *given, quiet: asked.append(given[4:6]))
        monkeypatch.setattr(importlib.import_module(PKG + ".adapters.modules.long_reads"), "geopackage", lambda _layer: file)
        view = MagicMock()
        dock = SimpleNamespace(current_layer=layer, tr=lambda text: text, iface=SimpleNamespace(mapCanvas=lambda: view))
        space["_zoom_to_many"](SimpleNamespace(_dockwidget=dock, _remote_loading=None), layer, ids)
        assert not view.method_calls
        return (view, *asked.pop())
    return make


def test_the_map_goes_to_many_features_without_reading_them_here(zoom):
    layer = Trees()
    layer.selected, layer.selectedFeatureIds = KEYS, lambda: layer.selected
    view, _compute, deliver = zoom(layer, KEYS)
    deliver(MagicMock(**{"isEmpty.return_value": False}))
    view.zoomToFeatureExtent.assert_called_once()
    deliver(MagicMock(**{"isEmpty.return_value": True}))  # one place many times: the canvas knows how
    view.zoomToFeatureIds.assert_called_once_with(layer, KEYS)
    view.reset_mock()
    layer.selected = KEYS[:4]  # chosen otherwise meanwhile
    deliver(MagicMock(**{"isEmpty.return_value": False}))
    assert not view.method_calls


@pytest.mark.parametrize("ids, given, readings", [
    (KEYS, [[], KEYS], 3), (range(-60, -1), [range(-60, -1)] * 2, 4), ([-5, 3], [[-5], [-5, 3]], 3)],
    ids=["a file opened without its tables", "none of them saved", "one of them saved"])
def test_the_places_the_map_goes_to_are_read_again_when_the_file_gave_none(zoom, monkeypatch, ids, given, readings):
    """2026-12-28: a GeoPackage opened as another layer of it is given its first filter gives nothing, once. 2026-12-29:
    features pasted, not saved yet, are none of the file: the map did not go to them, without a word."""
    reads = importlib.import_module(PKG + ".adapters.modules.long_reads")
    anywhere = MagicMock()
    anywhere.setFlags.return_value.setNoAttributes.return_value = anywhere
    monkeypatch.setattr(reads, "QgsFeatureRequest", type("Anywhere", (), {
        "Flag": SimpleNamespace(NoGeometry=1), "__new__": lambda _cls: anywhere}))
    monkeypatch.setattr(reads, "time", SimpleNamespace(sleep=lambda _seconds: None))
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.qgis.feature_count"), "count_in_file", lambda *_asked: 60)
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.qgis.async_query"), "extent_of",
                        lambda features: [feature.id() for feature in features])
    made, given = [], iter(given)

    def features(request, _source=None):
        made.append(request)
        return iter([SimpleNamespace(id=lambda key=key: key) for key in (KEYS if request is anywhere else next(given))])
    _canvas, compute, _deliver = zoom(Trees(), list(ids), SimpleNamespace(subsetString=lambda: ""))
    assert compute(SimpleNamespace(features=features, isCanceled=lambda: False)) == list(ids)
    assert len(made) == readings
