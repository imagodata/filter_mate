# -*- coding: utf-8 -*-
"""One list of what was done, from the three histories of FilterMate (core/domain/history_timeline.py)."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from core.domain.compare_states import BeforeMap, BeforeState
from core.domain.history_timeline import (
    KIND_AGENT, KIND_COVERAGE, KIND_STEP, KIND_VECTOR, UndoFocus, agent_item, can_go_back, card_target, changes_map, counts,
    cross_items, label_of, latest, link, linked_pairs, lost_for_redo, made_at, map_before, mark, of_panels, of_unfilter,
    redo_marks, redoable, states_before, step_key, timeline, UNFILTER_KEY, vector_items, walkable, walked_together,
)

pytestmark = pytest.mark.unit

NAMES = {"roads": "Roads", "towns": "Towns", "dem": "DEM"}


def name_of(layer_id):
    return NAMES.get(layer_id, "")


def entry(seconds, layer_ids, previous, description="", expression="", **metadata):
    return SimpleNamespace(timestamp=datetime.fromtimestamp(seconds), layer_ids=tuple(layer_ids),
                           previous_filters=tuple(previous), description=description, expression=expression,
                           get_metadata_value=metadata.get)


def snap(layer_id, subset="", source="/d/a.tif", provider="gdal"):
    return SimpleNamespace(layer_id=layer_id, subset=subset, source=source, provider=provider)


def operation(seconds, pairs, description="", steps=(), effects=()):
    return SimpleNamespace(timestamp=seconds, changes=tuple(pairs), description=description, steps=tuple(steps),
                           effects=tuple(effects))


def step(seconds, key="filtermate_module:m1"):
    return SimpleNamespace(timestamp=seconds, changes=(), description=str(seconds), source_layer_id=key)


def test_two_histories_walked_as_one():
    """Undo takes the newest change of the two, Redo the oldest one undone, whichever is the section open."""
    dock, panel = entry(100, ["roads"], [], "dock"), step(200)
    own = UndoFocus(KIND_VECTOR, (dock,), (), 1, 0, "Roads")
    panels = UndoFocus(KIND_VECTOR, (panel,), (), 1, 0, "panels")
    both = walked_together(own, panels)
    assert both.undo == (panel,) and both.undo_left == 2 and both.source_of(True) == "panels" and of_panels(both.undo)
    assert walked_together(panels, own).undo == (panel,)
    undone = walked_together(own, UndoFocus(KIND_VECTOR, (), (panel,), 0, 1, "panels"))
    assert undone.undo == (dock,) and undone.redo == (panel,) and undone.redo_left == 1
    assert undone.source_of(True) == "Roads" and undone.source_of(False) == "panels"
    all_undone = walked_together(UndoFocus(KIND_VECTOR, (), (dock,), 0, 1, "Roads"),
                                 UndoFocus(KIND_VECTOR, (), (panel,), 0, 1, "panels"))
    assert all_undone.redo == (dock,) and all_undone.redo_left == 2


def test_the_walk_is_the_same_whichever_history_comes_first():
    """2026-12-18 (review): Redo proposed one step from a panel and another from FILTERING; the three histories of
    the bar (panels, dock, Unfilter) give the same steps in any order, but the kind of the section open."""
    dock, panel, click = entry(300, ["roads"], [], "dock"), step(200), step(100, UNFILTER_KEY)
    focuses = [UndoFocus(KIND_VECTOR, (), (dock,), 0, 1, "Roads"), UndoFocus(KIND_VECTOR, (panel,), (), 1, 0, "panels"),
               UndoFocus(KIND_VECTOR, (), (click,), 0, 1)]
    for order in ([0, 1, 2], [1, 0, 2], [2, 1, 0], [1, 2, 0]):
        walked = walked_together(*(focuses[index] for index in order))
        assert (walked.undo, walked.redo, walked.undo_left, walked.redo_left) == ((panel,), (click,), 1, 2)
    assert walked_together(UndoFocus(), UndoFocus(KIND_VECTOR)).kind == ""  # nothing to take: the section's kind


def _walk(events):
    """Steps made, undone and redone in two histories walked as one (``redo_marks`` read after each change, as the
    refreshes of the bar do): what Redo would take, oldest first, and how many."""
    stacks = {"panels": ([], []), "dock": ([], [])}
    seen, marks, clock = (0.0, 0), {}, [0]
    for history, what in events:
        done, undone = stacks[history]
        if what == "make":
            clock[0] += 1
            made = step(clock[0], "filtermate_module:m1") if history == "panels" else entry(clock[0], ["roads"], [])
            done.append(made)
            undone.clear()  # a history forgets what it would redo once it makes a step
        elif what == "undo":
            undone.append(done.pop())
        else:
            done.append(undone.pop())
        seen, marks = redo_marks([ref for done, _ in stacks.values() for ref in done],
                                 [ref for _, undone in stacks.values() for ref in undone], seen, marks)
    lost = lost_for_redo([ref for done, _ in stacks.values() for ref in done],
                         [ref for _, undone in stacks.values() for ref in undone], marks)
    focuses = [UndoFocus(KIND_VECTOR, tuple(done[-1:]), tuple(undone[-1:]) if redoable(undone, lost) else (),
                         len(done), redoable(undone, lost), history) for history, (done, undone) in stacks.items()]
    return walked_together(*focuses), walked_together(*focuses[::-1])


def test_a_step_undone_before_another_one_was_made_is_not_redone_wherever_it_was_made():
    """Case A: the filter of a panel undone, one of the dock made then undone: in one history, the first is lost, and
    Redo takes the filter of the dock alone, from a panel as from FILTERING."""
    for walked in _walk([("panels", "make"), ("panels", "undo"), ("dock", "make"), ("dock", "undo")]):
        assert walked.source_of(False) == "dock" and walked.redo_left == 1


def test_steps_undone_one_after_the_other_are_redone_in_the_order_they_were_made():
    """Case B: a filter of a panel then one of the dock, both undone, the newest first: Redo takes the panel first,
    then the dock (the order of Undo the other way round)."""
    for walked in _walk([("panels", "make"), ("dock", "make"), ("dock", "undo"), ("panels", "undo")]):
        assert walked.source_of(False) == "panels" and walked.redo_left == 2
    walked, _ = _walk([("panels", "make"), ("dock", "make"), ("dock", "undo"), ("panels", "undo"), ("panels", "redo")])
    assert walked.source_of(False) == "dock" and walked.redo_left == 1 and walked.source_of(True) == "panels"


def test_a_step_made_anywhere_takes_redo_from_every_history():
    """The review cases: a panel undone then a filter of the dock (Redo: nothing, from either side); a filter of the
    dock undone then one of a panel (nothing either)."""
    for events in ([("panels", "make"), ("panels", "undo"), ("dock", "make")],
                   [("dock", "make"), ("dock", "undo"), ("panels", "make")]):
        for walked in _walk(events):
            assert walked.redo == () and walked.redo_left == 0 and walked.undo_left == 1


def test_a_step_is_marked_when_first_seen_undone_and_again_once_redone_and_undone():
    old, new = step(5), step(9)
    seen, marks = redo_marks([old, new], [], (0.0, 0), {})
    seen, marks = redo_marks([new], [old], seen, marks)
    # Seen undone with ``new`` there already: undone out of its order (the banner of its panel), nothing made since
    assert marks == {step_key(old): made_at((new,))} and lost_for_redo([new], [old], marks) == frozenset()
    # A reader that starts there did not see it: ``new`` was made since, as far as it can tell
    assert redo_marks([new], [old], (0.0, 0), {})[1] == {step_key(old): made_at((old,))}
    later = step(12)
    seen, marks = redo_marks([new, later], [old], seen, marks)
    assert lost_for_redo([new, later], [old], marks) == {step_key(old)}  # ``later`` was made since
    seen, marks = redo_marks([new, later, old], [], seen, marks)  # redone by its own panel: no longer kept
    assert marks == {} and seen == made_at((later,))
    seen, marks = redo_marks([new, later], [old], seen, marks)  # undone again: it is to redo
    assert lost_for_redo([new, later], [old], marks) == frozenset()
    # A filter of the dock has no op_id: its time alone; ties go to the operation
    assert made_at((entry(10, ["roads"], []),)) == (10.0, 0) and made_at(()) == (0.0, 0)


class _Views:
    """The custom panels, walked from everywhere, and the filters of the dock walked with them from one view only:
    the vector ones (``dock``), or those of one raster (``dem``, ``ortho``). ``redo_marks`` reads them all, as
    ``HistoryController.redo_lost`` does."""

    def __init__(self):
        self.stacks = {name: ([], []) for name in ("panels", "dock", "dem", "ortho")}
        self.seen, self.marks, self.clock, self.made = (0.0, 0), {}, 0, {}

    def play(self, *events, read=True):
        """``"dock make d1"``, ``"panels undo"``, ``"dock redo"``; ``"dem make r1 roads"``: an operation of the raster
        that filters the vector layer roads too. ``read``: the bar reads the stacks after each."""
        for event in events:
            history, what, *name = event.split()
            done, undone = self.stacks[history]
            if what == "make":
                self.clock += 1
                made = (step(self.clock, "filtermate_module:m1") if history == "panels"
                        else entry(self.clock, ["roads"], []) if history == "dock" else step(self.clock, history))
                if name[1:]:
                    made.changes = tuple((SimpleNamespace(layer_id=layer), None) for layer in name[1:])
                self.made[name[0]] = made
                done.append(made)
                undone.clear()
            elif what == "undo":
                undone.append(done.pop())
            else:
                done.append(undone.pop())
            if read:
                self.read()
        return self

    def read(self):
        self.seen, self.marks = redo_marks([ref for done, _ in self.stacks.values() for ref in done],
                                           [ref for _, undone in self.stacks.values() for ref in undone],
                                           self.seen, self.marks)

    def lost(self, view):
        """The names of the steps Redo lost, from the view ``view``."""
        self.read()
        walked = [self.stacks["panels"], self.stacks[view]]
        beside = [ref for name, stacks in self.stacks.items() if name not in ("panels", view)
                  for stack in stacks for ref in stack]
        lost = lost_for_redo([ref for done, _ in walked for ref in done],
                             [ref for _, undone in walked for ref in undone], self.marks, beside)
        return {name for name, made in self.made.items() if step_key(made) in lost}


def test_a_filter_of_a_raster_takes_nothing_from_redo_of_the_vector_filters():
    """2026-12-18 (review): a filter of the dock undone, then an operation on a raster: back on the vector layer,
    Redo is still offered. The buttons never walked the raster from there."""
    views = _Views().play("dock make d1", "dock undo", "dem make r1")
    assert views.lost("dock") == set() and views.lost("dem") == set()
    assert views.play("dem undo").lost("dock") == set()  # undone since, it still takes nothing


def test_an_operation_of_a_raster_that_filters_a_vector_layer_takes_redo_of_its_filter():
    """2026-12-18 (second review): the targets of an operation of a raster are vector layers too. A filter of roads
    undone, then that operation: Redo of the filter was offered again, and a second click wrote over what the
    operation left on roads."""
    views = _Views().play("dock make d1", "dock undo", "dem make r1 roads")
    assert views.lost("dock") == {"d1"} and views.lost("dem") == set()
    assert views.play("dem undo").lost("dock") == {"d1"}  # undone since: lost all the same, as in one history
    views = _Views().play("dock make d1", "dock undo", "dem make r1 towns")  # another layer: nothing taken
    assert views.lost("dock") == set()
    views = _Views().play("dem make r0 roads", "dock make d1", "dock undo")  # made before: nothing taken either
    assert views.lost("dock") == set()
    views = _Views().play("dem make r1 roads", "dem undo", "dock make d1")  # and the other way round
    assert views.lost("dem") == {"r1"}


def test_a_reader_that_starts_takes_a_newer_step_applied_for_one_made_since():
    """A dock made again while the histories stay did not see the steps being undone: before 2026-12-18 a step undone
    was lost for any newer step applied, and a reader that starts still tells it so."""
    views = _Views().play("panels make p1", "panels undo", "dock make d1", read=False)
    assert views.lost("dock") == {"p1"}
    views = _Views().play("panels make p1", "dock make d1", "dock undo", "panels undo", read=False)
    assert views.lost("dock") == set()  # both undone, newest first: Redo takes them back
    views = _Views().play("panels make p1", "dock make d1").play("panels undo")  # seen undone, by its own banner
    assert views.lost("dock") == set()


def test_a_step_of_a_panel_made_from_another_view_takes_redo_of_the_vector_filters():
    """A filter of the dock undone, then a step of a panel made while a raster is the current source: the panels are
    walked from every view, the filter of the dock is lost."""
    views = _Views().play("dock make dx", "dock undo", "panels make p2")
    assert views.lost("dock") == {"dx"}


def test_a_step_undone_from_one_view_is_not_lost_for_a_newer_step_of_another_view():
    """A step of a panel, then one on a raster; the first is undone from the vector layer, where it is the newest.
    The raster shown for the first time, nothing was made since: Redo takes the step of the panel there too."""
    views = _Views().play("panels make p1", "ortho make r9", "panels undo")
    assert views.lost("ortho") == set() and views.lost("dock") == set()
    views = _Views().play("panels make p1", "dock make d5", "panels undo")  # undone with a raster current
    assert views.lost("dock") == set() and views.lost("dem") == set()


def test_a_step_made_and_undone_between_two_readings_still_takes_redo():
    """2026-12-18 (review): the loss was noted only when the stacks were read while the newer step was applied. A
    filter made then undone before the bar read anything is newer all the same than what was undone before it."""
    views = _Views().play("panels make p1", "panels undo")
    views.play("dock make d1", "dock undo", read=False)
    assert views.lost("dock") == {"p1"}


def test_a_click_on_unfilter_is_told_from_the_panels():
    assert of_unfilter((step(1, UNFILTER_KEY),)) and not of_panels((step(1, UNFILTER_KEY),))
    assert not of_unfilter((step(1),)) and not of_unfilter(()) and not of_panels(())


def test_the_vector_filters_of_the_dock_become_items_with_names_counts_and_states_before():
    first = entry(100, ["roads"], [("roads", "")], expression='"type" = 1', source_feature_count=12)
    second = entry(200, ["roads", "towns"], [("roads", '"type" = 1'), ("towns", None)], description="Roads in towns")
    undone = entry(300, ["towns"], [("towns", "x")], description="Later")
    items = vector_items([first, second], [undone], name_of)
    assert [(item.kind, item.label, item.layers, item.applied, item.count, item.position) for item in items] == [
        (KIND_VECTOR, '"type" = 1', ("Roads",), True, "12", 0),
        (KIND_VECTOR, "Roads in towns", ("Roads", "Towns"), True, "", 1),
        (KIND_VECTOR, "Later", ("Towns",), False, "", 0)]
    assert items[1].befores == (BeforeState("roads", '"type" = 1'), BeforeState("towns", ""))
    assert items[2].befores == ()  # undone: the map no longer holds it


def test_a_count_postgresql_only_estimates_is_said_so():
    """After Unfilter, the message says « ≈ 300,000 » and the line of the history said 300000 (review of 25/12/2026)."""
    estimate = type("Estimate", (int,), {"estimated": True})(300_000)  # adapters/qgis/feature_count.py
    counted, estimated = (entry(1, ["a"], [("a", "x")], feature_count=count) for count in (300_000, estimate))
    assert [item.count for item in vector_items([counted, estimated], [], name_of)] == ["300000", "≈\u00a0300000"]


def test_a_layer_gone_keeps_its_id_and_a_long_label_is_cut():
    item = vector_items([entry(1, ["gone"], [("gone", "")], description="a\n  b" + "x" * 500)], [], name_of)[0]
    assert item.layers == ("gone",) and item.label.startswith("a b") and len(item.label) == 200


def test_the_turns_of_the_agent_list_the_steps_of_the_last_one_applied_only():
    old = operation(100, [(snap("roads", "a"), snap("roads", "b"))], "First request",
                    steps=[("Filter", (snap("roads", "a"),)), ("Again", (snap("roads", "ab"),))])
    last = operation(200, [(snap("roads", "b"), snap("roads", "d"))], "Second request",
                     steps=[("Filter roads", (snap("roads", "b"),)), ("Filter towns", (snap("towns", ""),)),
                            ("Roads again", (snap("roads", "c"),))],
                     effects=[("added", "new1", "<qlr/>", (), "Parks"), ("visibility", "towns", True, False)])
    undone = operation(300, [(snap("dem"), snap("dem"))], "Undone", steps=[("x", ()), ("y", ())])
    items = cross_items("agent", [old, last], [undone], name_of, agent=True)
    assert [(item.kind, item.label, item.applied) for item in items] == [
        (KIND_AGENT, "First request", True), (KIND_AGENT, "Second request", True),
        (KIND_STEP, "Filter roads", True), (KIND_STEP, "Filter towns", True), (KIND_STEP, "Roads again", True),
        (KIND_AGENT, "Undone", False)]
    assert items[1].layers == ("Roads", "Parks")  # what it changed beside the filters is named too
    # Before the second step: towns as it was then, and roads as the third step found it.
    assert {state.layer_id: state.subset for state in items[3].befores} == {"towns": "", "roads": "c"}
    assert {state.layer_id: state.subset for state in items[2].befores} == {"roads": "b", "towns": ""}


def test_a_turn_or_a_step_of_the_agent_is_found_by_its_rank_as_its_history_page_lists_it():
    first = operation(100, [(snap("roads", "a"), snap("roads", "b"))], "First", steps=[("Old step", ())])
    last = operation(200, [(snap("roads", "b"), snap("roads", "c"))], "Last",
                     steps=[("Filter roads", (snap("roads", "b"),)), ("Again", (snap("roads", "bc"),))])
    undone = operation(300, [(snap("dem"), snap("dem"))], "Undone")
    listed = timeline(cross_items("agent", [first, last], [undone], name_of, agent=True),
                      cross_items("dem", [operation(150, [], "Clip")], [], name_of))
    assert agent_item(listed, "agent", 0).label == "First"
    assert agent_item(listed, "agent", 1).label == "Last"
    assert agent_item(listed, "agent", 1, 1).label == "Again" and agent_item(listed, "agent", 1, 1).kind == KIND_STEP
    # The item of the list itself: the map before it is composed as the history panel composes it.
    found = agent_item(listed, "agent", 1, 0)
    assert found is next(item for item in listed if item.label == "Filter roads")
    assert {state.layer_id: state.subset for state in map_before(listed, found).states} == {"roads": "b"}
    assert agent_item(listed, "agent", 0, 0) is None  # the steps of an earlier turn are not listed
    assert agent_item(listed, "agent", 2) is None  # undone: its rank is not in the turns applied
    assert agent_item(listed, "agent", 1, 2) is None and agent_item(listed, "other", 0) is None
    assert agent_item(listed, "dem", 0) is None  # a raster operation is not a turn


def test_a_raster_operation_keeps_its_former_source():
    change = (snap("dem", source="/d/dem.tif"), snap("dem", source="/tmp/clip.tif"))
    item = cross_items("dem", [operation(50, [change], "Clip")], [], name_of)[0]
    assert item.kind == KIND_COVERAGE and item.key == "dem" and item.layers == ("DEM",)
    assert item.befores[0].other_source and item.befores[0].source == "/d/dem.tif"


def _three_histories():
    vector = vector_items([entry(100, ["roads"], [("roads", "")], description="V1"),
                           entry(400, ["roads"], [("roads", "agent")], description="V2")],
                          [entry(500, ["roads"], [("roads", "v2")], description="V3 undone")], name_of)
    raster = cross_items("dem", [operation(200, [(snap("dem", source="/d/dem.tif"), snap("dem", source="/t/1.tif"))],
                                           "R1")], [], name_of)
    turn = operation(300, [(snap("roads", "v1"), snap("roads", "agent")), (snap("towns", ""), snap("towns", "t"))],
                     "A1", steps=[("S1", (snap("roads", "v1"),)), ("S2", (snap("towns", ""),))])
    agent = cross_items("agent", [turn], [], name_of, agent=True)
    return vector, raster, agent


def test_one_list_newest_first_with_the_steps_under_their_turn():
    listed = timeline(*_three_histories())
    assert [item.label for item in listed] == ["V3 undone", "V2", "A1", "S1", "S2", "R1", "V1"]
    assert counts(listed) == (4, 1)
    assert latest(listed).label == "V2" and latest(listed, applied=False).label == "V3 undone"
    assert latest([]) is None and counts([]) == (0, 0)


def test_the_map_before_an_item_is_composed_across_the_histories():
    listed = timeline(*_three_histories())
    by_label = {item.label: item for item in listed}

    def before(label):
        return {state.layer_id: (state.source or state.subset) for state in states_before(listed, by_label[label])}
    assert before("V2") == {"roads": "agent"}
    # Before the turn of the agent: roads as the turn found it (not as V2 found it), towns unfiltered.
    assert before("A1") == {"roads": "v1", "towns": ""}
    # Before the raster operation: the DEM on its former source, and everything changed since as it was then.
    assert before("R1") == {"dem": "/d/dem.tif", "roads": "v1", "towns": ""}
    assert before("V1") == {"roads": "", "dem": "/d/dem.tif", "towns": ""}
    assert before("V3 undone") == {}


def test_before_a_step_the_other_steps_of_its_turn_are_not_counted_twice():
    listed = timeline(*_three_histories())
    by_label = {item.label: item for item in listed}
    second = {state.layer_id: state.subset for state in states_before(listed, by_label["S2"])}
    # Before S2, roads already held what S1 left: only V2, done after the turn, changed it since.
    assert second == {"towns": "", "roads": "agent"}
    first = {state.layer_id: state.subset for state in states_before(listed, by_label["S1"])}
    assert first == {"roads": "v1", "towns": ""}


def _turns_with_effects():
    """A vector filter, then two turns of the agent: the first adds a layer and restyles roads, the second restyles
    roads again and hides towns, in two steps."""
    vector = vector_items([entry(100, ["roads"], [("roads", "")], description="V1")], [], name_of)
    first = operation(200, [(snap("roads", "v1"), snap("roads", "a1"))], "A1",
                      effects=[("added", "parks", "<qlr/>", ((), 0), "Parks"),
                               ("style", "roads", "<red/>", "<blue/>", "Roads")])
    second = operation(300, [], "A2", steps=[("Style", ()), ("Hide towns", ())],
                       effects=[("style", "roads", "<blue/>", "<green/>", "Roads"), ("visibility", "towns", True, False)])
    second.step_effects = ((("style", "roads", "<blue/>", "<green/>", "Roads"),), (("visibility", "towns", True, False),))
    agent = cross_items("agent", [first, second], [], name_of, agent=True)
    return timeline(vector, agent)


def test_the_map_before_an_item_holds_what_the_turns_since_did_beside_the_filters():
    listed = _turns_with_effects()
    by_label = {item.label: item for item in listed}
    old = map_before(listed, by_label["V1"])
    # Before the vector filter: roads unfiltered and red, towns shown, parks not there yet.
    assert old.states == (BeforeState("roads", "", style="<red/>"),) and old.label == "V1"
    assert old.present == ("towns",) and old.absent == frozenset({"parks"})
    turn = map_before(listed, by_label["A1"])
    assert turn.states == (BeforeState("roads", "v1", style="<red/>"),) and turn.absent == frozenset({"parks"})
    assert map_before(listed, by_label["A2"]).states == (BeforeState("roads", None, style="<blue/>"),)
    # Before the second step of the last turn: towns shown, roads as the first step left it (its style is not undone).
    step = map_before(listed, by_label["Hide towns"])
    assert step.present == ("towns",) and step.absent == frozenset() and step.states == ()
    first_step = map_before(listed, by_label["Style"])
    assert first_step.states == (BeforeState("roads", None, style="<blue/>"),) and first_step.present == ("towns",)


def test_nothing_before_an_item_undone():
    undone = vector_items([], [entry(1, ["roads"], [("roads", "x")], description="U")], name_of)[0]
    assert map_before([undone], undone) == BeforeMap(label="U") and map_before([undone], undone).empty


def test_what_undo_and_redo_take_is_marked_and_counted():
    applied, scoped_out, top = (entry(seconds, ["roads"], [("roads", "")], description=f"E{seconds}")
                                for seconds in (1, 2, 3))
    redo = entry(4, ["roads"], [("roads", "")], description="R")
    items = vector_items([applied, scoped_out, top], [redo], name_of)
    focus = UndoFocus(KIND_VECTOR, undo=(top,), redo=(redo,), undo_left=1, redo_left=1)
    assert [mark(item, focus) for item in items] == ["", "", "undo", "redo"]
    assert mark(items[2], UndoFocus(KIND_VECTOR, redo=(top,))) == ""  # applied: never what Redo takes
    assert walkable([applied, scoped_out, top], lambda found: found is not scoped_out) == 1
    assert walkable([applied, top], lambda found: True) == 2 and walkable([], lambda found: True) == 0
    assert label_of(top) == "E3" and label_of(SimpleNamespace(expression=' "a"\n= 1')) == '"a" = 1'


def test_a_step_is_never_marked_alone():
    listed = _turns_with_effects()
    turn = next(item for item in listed if item.label == "A2")
    focus = UndoFocus(KIND_AGENT, undo=(turn.ref,))
    assert [item.label for item in listed if mark(item, focus)] == ["A2"]  # not its steps "Style", "Hide towns"


# --- an operation done while a turn of the agent was under way --------------------------------------------------


def _turn_under_way(step_times=(100, 140, 160), started=100):
    """A turn begun at 100 and recorded at 200: step 1 filters V and restyles A, step 2 filters the raster R through
    the API (its own operation, at 150), step 3 filters V again."""
    turn = operation(200, [(snap("V", ""), snap("V", "b")), (snap("R", source="/d/r.tif"), snap("R", source="/t/r.vrt"))],
                     "Turn", steps=[("S1", (snap("V", ""),)), ("S2", (snap("R", source="/d/r.tif"),)),
                                    ("S3", (snap("V", "a"),))],
                     effects=[("style", "A", "<old/>", "<new/>", "A")])
    turn.step_effects = ((("style", "A", "<old/>", "<new/>", "A"),), (), ())
    turn.started, turn.step_times = started, tuple(step_times)
    raster = cross_items("R", [operation(150, [(snap("R", source="/d/r.tif"), snap("R", source="/t/r.vrt"))],
                                         "Clip R")], [], name_of)
    return timeline(raster, cross_items("agent", [turn], [], name_of, agent=True))


def test_a_turn_under_way_counts_only_its_steps_begun_after_the_operation():
    listed = _turn_under_way()
    clip = next(item for item in listed if item.label == "Clip R")
    before = map_before(listed, clip)
    # V as step 3 found it (step 1 had filtered it already), A keeps the style step 1 gave it, R before the clip.
    assert {state.layer_id: (state.source or state.subset) for state in before.states} == {"R": "/d/r.tif", "V": "a"}
    assert all(state.style is None for state in before.states)


def test_a_turn_under_way_whose_steps_began_before_counts_for_nothing():
    listed = _turn_under_way(step_times=(100, 140, 145))
    clip = next(item for item in listed if item.label == "Clip R")
    assert {state.layer_id for state in map_before(listed, clip).states} == {"R"}
    # Without the times of its steps (an earlier record, a turn of one step), the turn under way is not counted.
    listed = _turn_under_way(step_times=())
    assert {state.layer_id for state in map_before(listed, next(i for i in listed if i.label == "Clip R")).states} == {"R"}


@pytest.mark.parametrize("times", [(100, 140), ()])
@pytest.mark.parametrize("when, held", [(195, {}), (205, {"V": "old"}), (99, {})])
def test_the_passes_a_turn_waited_for_add_nothing_to_its_steps(times, when, held):
    """The pass S1 asked runs at the end of the turn, in the history of its panel too: going back to before S2, or
    Compare there, gave the layer the filter of the widget S1 had removed (second review of the follow-ups of #188). A
    pass over after the turn (stopped meanwhile) still counts."""
    turn = operation(200, [(snap("V", "old"), snap("V", ""))], "Turn",
                     steps=[("S1", (snap("V", "old"),)), ("S2", ())])
    turn.started, turn.step_times = 100, times
    listed = timeline(cross_items("filtermate_module:m1", [operation(when, [(snap("V", "old"), snap("V", ""))], "Zones")],
                                  [], name_of), cross_items("agent", [turn], [], name_of, agent=True))
    by_label = {item.label: item for item in listed}
    assert {state.layer_id: state.subset for state in states_before(listed, by_label["S2"])} == held
    assert {state.layer_id: state.subset for state in states_before(listed, by_label["S1"])} == {"V": "old"}
    assert {state.layer_id: state.subset for state in states_before(listed, by_label["Turn"])} == {"V": "old"}


def test_two_steps_of_a_panel_in_the_same_second_keep_their_order():
    steps = [operation(150, [(snap(layer, "old"), snap(layer, "new"))], layer) for layer in "VW"]
    listed = timeline(cross_items("filtermate_module:m1", steps, [], name_of))
    first = next(item for item in listed if item.position == 0)
    assert {state.layer_id for state in states_before(listed, first)} == {"V", "W"}


def test_a_turn_begun_after_the_operation_counts_whole():
    listed = _turn_under_way(started=150)
    clip = next(item for item in listed if item.label == "Clip R")
    before = map_before(listed, clip)
    assert {state.layer_id: state.subset for state in before.states if state.layer_id == "V"} == {"V": ""}
    assert any(state.layer_id == "A" and state.style == "<old/>" for state in before.states)


def test_a_turn_and_its_steps_begin_when_they_began():
    listed = _turn_under_way()
    by_label = {item.label: item for item in listed}
    assert by_label["Turn"].begun == 100 and by_label["Turn"].time == 200
    assert [by_label[name].begun for name in ("S1", "S2", "S3")] == [100, 140, 160]
    assert by_label["Clip R"].begun == 150  # no start of its own: when it was done
    # Listed under their turn all the same.
    assert [item.label for item in listed] == ["Turn", "S1", "S2", "S3", "Clip R"]


# --- a vector filter and the raster operation it ran with ------------------------------------------------------


def test_a_vector_filter_and_its_raster_operation_pair_as_undo_takes_them():
    first = entry(1, ["roads"], [("roads", "")], description="F1")
    other = entry(2, ["towns"], [("towns", "")], description="Other source")
    second = entry(3, ["roads"], [("roads", "a")], description="F2")
    third = entry(4, ["roads"], [("roads", "b")], description="F3, nothing clipped")
    ops = [SimpleNamespace(op_id=11), SimpleNamespace(op_id=12)]
    pairs = linked_pairs([first, other, second, third], "roads", [11, 12, None], ops)
    assert [(found.description, op.op_id) for found, op in pairs] == [("F2", 12), ("F1", 11)]
    # An operation forgotten since (a removed layer, the cache): its run pairs with nothing, the older one still does.
    assert [(found.description, op.op_id) for found, op in linked_pairs([first, second], "roads", [11, 12], ops[:1])] \
        == [("F1", 11)]
    assert linked_pairs([first], "roads", [], ops) == []


def test_the_map_before_a_filter_undoes_the_raster_operation_it_ran_with():
    """The raster task may end before the vector one: its operation is older on the clock, yet one step with it."""
    vector_entry = entry(100, ["roads"], [("roads", "")], description="Roads and DEM")
    clip = operation(90, [(snap("dem", source="/d/dem.tif"), snap("dem", source="/t/clip.vrt"))], "cross filter")
    clip.op_id = 7
    items = timeline(vector_items([vector_entry], [], name_of), cross_items("roads", [clip], [], name_of))
    linked = timeline(link(items, linked_pairs([vector_entry], "roads", [7], [clip])))
    by_label = {item.label: item for item in linked}
    expected = {"roads": "", "dem": "/d/dem.tif"}
    assert {s.layer_id: s.source or s.subset for s in map_before(linked, by_label["Roads and DEM"]).states} == expected
    assert {s.layer_id: s.source or s.subset for s in map_before(linked, by_label["cross filter"]).states} == expected
    assert by_label["cross filter"].time == by_label["Roads and DEM"].time
    # Not linked, the clock leaves the DEM clipped before the filter.
    unlinked = {item.label: item for item in items}
    assert {s.layer_id for s in map_before(items, unlinked["Roads and DEM"]).states} == {"roads"}


def turn(op_id, pairs=(), steps=(), step_effects=(), effects=()):
    return SimpleNamespace(op_id=op_id, changes=tuple(pairs), steps=tuple(steps), step_effects=tuple(step_effects),
                           effects=tuple(effects))


def test_the_card_of_a_step_of_the_last_turn_compares_with_the_map_before_that_step():
    style = ("style", "roads", "<old/>", "<new/>", "roads")
    note = ("notes", "", (), ("a note",))
    old = turn(7, [(snap("roads", "a"), snap("roads", "b"))])
    last = turn(9, [(snap("roads", "b"), snap("roads", "c"))],
                steps=[("Filter", (snap("roads", "b"),)), ("Note", ()), ("Restyle", ())],
                step_effects=[(), (note,), (style,)], effects=(note, style))
    stack = (old, last)
    assert card_target(stack, 9, 0) == (1, 0, True)
    assert card_target(stack, 9, 2) == (1, 2, True)  # a style changed: the map is drawn otherwise
    assert card_target(stack, 9, 1) is None  # a note: nothing of the map to compare
    assert card_target(stack, 9, 3) is None  # no such step
    assert card_target(stack, 7, None) == (0, None, True)  # a turn of a single step: the turn is the step


def test_the_card_of_a_step_of_an_earlier_turn_compares_with_the_map_before_its_whole_request():
    first = turn(3, [(snap("roads", "a"), snap("roads", "c"))],
                 steps=[("A", (snap("roads", "a"),)), ("B", (snap("roads", "b"),))])
    back = turn(4, [(snap("roads", "c"), snap("roads", "b"))])  # "undo back to here" on top
    assert card_target((first, back), 3, 1) == (0, None, False)
    assert card_target((first,), 3, 1) == (0, 1, True)


def test_the_card_of_a_turn_undone_or_forgotten_compares_nothing():
    kept = turn(5, [(snap("roads", "a"), snap("roads", "b"))])
    assert card_target((kept,), 6, None) is None  # undone (in the redo stack) or dropped from the history
    assert card_target((), 5, None) is None
    assert card_target((turn(5, effects=(("selection", "roads", (), (1,)),)),), 5, None) is None


def test_a_turn_changes_the_map_by_a_filter_or_an_effect_compare_draws_or_names():
    assert changes_map(turn(1, [(snap("roads", "a"), snap("roads", "b"))]))
    assert changes_map(turn(1, effects=(("visibility", "roads", True, False),)))
    assert changes_map(turn(1, effects=(("layer_name", "roads", "a", "b", "roads"),)))
    assert not changes_map(turn(1, effects=(("notes", "", (), ("n",)), ("settings", "", "{}", "{}", 0))))


def test_the_walk_ends_after_an_entry_taken_in_part():
    """2026-11-14: Undo of the current layer alone takes its part of a filter of several layers; the rest of that
    filter stays next, out of the scope of the layer: the walk counts the entry, then stops."""
    older, shared, top = (entry(seconds, layers, [], description=f"E{seconds}")
                          for seconds, layers in ((1, ["roads"]), (2, ["roads", "towns"]), (3, ["roads"])))

    def alone(found):
        return found.layer_ids == ("roads",)
    assert walkable([older, shared, top], lambda found: True, alone) == 2
    assert walkable([older, shared, top], lambda found: True) == 3


def test_an_entry_left_without_its_source_pairs_with_no_run():
    """What is left of a filter from roads once its part was undone alone is headed by towns, but ran from roads."""
    rest = entry(1, ["towns"], [("towns", "")], description="Rest")
    rest.ran_from = lambda layer_id: False
    alone = entry(2, ["towns"], [("towns", "")], description="Towns")
    op = SimpleNamespace(op_id=5)
    assert linked_pairs([rest], "towns", [5], [op]) == []
    assert linked_pairs([rest, alone], "towns", [5], [op]) == [(alone, op)]


# --- going back to before a step (2026-11-14) ------------------------------------------------------------------------

def test_what_is_undone_beside_the_filters_is_what_makes_the_map_oldest_first():
    from core.domain.history_timeline import effects_before
    first = operation(100, [(snap("roads", "a"), snap("roads", "b"))], "First", effects=[
        ("style", "roads", "<old/>", "<new/>", "Roads"), ("notes", "", ("n",), ("n", "m")),
        ("selection", "roads", (1,), (2,)), ("settings", "", "{}", "{}", 0)])
    second = operation(200, [], "Second", effects=[
        ("added", "new1", "<qlr/>", (), "Parks"), ("visibility", "towns", True, False), ("edits", "roads", 0, 3, "Roads")])
    items = timeline(cross_items("agent", [first, second], [], name_of, agent=True))
    by_label = {item.label: item for item in items}
    assert [effect[0] for effect in effects_before(items, by_label["First"])] == ["style", "added", "visibility"]
    assert [effect[0] for effect in effects_before(items, by_label["Second"])] == ["added", "visibility"]


def test_an_operation_that_went_back_is_undone_as_what_it_did():
    """A "back to before" holds the effects it undid, as they were done: what it did is each turned round, the last
    first. Going back to before it does them again."""
    from core.domain.history_timeline import effects_before
    back = operation(300, [], "Back to before: First", effects=[
        ("style", "roads", "<old/>", "<new/>", "Roads"), ("added", "new1", "<qlr/>", (), "Parks"),
        ("join", "roads", "spec", "", "Roads")])
    back.effects_reversed = True
    items = timeline(cross_items("agent", [back], [], name_of, agent=True))
    assert effects_before(items, items[0]) == (
        ("removed", "new1", "<qlr/>", (), "Parks"), ("style", "roads", "<new/>", "<old/>", "Roads"))


def test_nothing_is_undone_for_an_item_undone():
    from core.domain.history_timeline import effects_before
    undone = operation(300, [], "Undone", effects=[("visibility", "towns", True, False)])
    items = timeline(cross_items("agent", [], [undone], name_of, agent=True))
    assert effects_before(items, items[0]) == ()


# --- out of the focus of the agent: its last turn when it is the newest change (2026-11-29) ------------------------

def test_out_of_its_focus_the_last_turn_of_the_agent_is_taken_while_it_is_the_newest_change():
    """A filter of the agent, then EXPLORING opened to look at it: Undo takes the turn, Redo puts it back. A filter of
    the dock or a raster operation applied after it (out of the scope of the current layer, or the raster not
    current) stops both: the turn is no longer the newest change, or would not be once redone."""
    from core.domain.history_timeline import agent_turns_next
    first, second = operation(100, [], "First"), operation(200, [], "Second")
    second.started = 180
    raster_during = cross_items("dem", [operation(190, [], "Clip by the turn")], [], name_of)
    # The raster clipped by the second turn while it ran counts for it: it stays applied once that turn is undone,
    # and does not keep the first turn from being undone next.
    assert agent_turns_next(timeline(cross_items("agent", [first, second], [], name_of, agent=True),
                                     raster_during), "agent") == (2, 0)
    second.started = 0  # a turn that does not say when it began: the clip before its end is newer than the first
    assert agent_turns_next(timeline(cross_items("agent", [first, second], [], name_of, agent=True),
                                     raster_during), "agent") == (1, 0)
    vector_before = vector_items([entry(150, ["roads"], [("roads", "")])], [], name_of)
    assert agent_turns_next(timeline(cross_items("agent", [first, second], [], name_of, agent=True),
                                     vector_before), "agent") == (1, 0)  # the first turn only after that filter
    vector_after = vector_items([entry(300, ["roads"], [("roads", "")])], [], name_of)
    assert agent_turns_next(timeline(cross_items("agent", [first, second], [], name_of, agent=True),
                                     vector_after), "agent") == (0, 0)
    raster_after = cross_items("dem", [operation(250, [], "Clip")], [], name_of)
    assert agent_turns_next(timeline(cross_items("agent", [first], [second], name_of, agent=True),
                                     raster_after), "agent") == (0, 0)
    # Undone, the second turn is redone: nothing applied is newer; then the first, undone too, before it.
    assert agent_turns_next(cross_items("agent", [], [second, first], name_of, agent=True), "agent") == (0, 2)
    # The second undone after a filter of the dock it came after: it is redone; the first, older than that filter,
    # is not undone.
    assert agent_turns_next(timeline(cross_items("agent", [first], [second], name_of, agent=True),
                                     vector_before), "agent") == (0, 1)


def test_a_filter_undone_or_a_step_does_not_stop_the_turns_of_the_agent():
    from core.domain.history_timeline import agent_turns_next
    turn = operation(200, [(snap("roads", "a"), snap("roads", "b"))], "Turn",
                     steps=[("S1", (snap("roads", "a"),)), ("S2", (snap("towns", ""),))])
    undone_later = vector_items([], [entry(300, ["roads"], [("roads", "")])], name_of)
    other_key = cross_items("other", [operation(400, [], "Elsewhere")], [], name_of, agent=True)
    assert agent_turns_next(timeline(cross_items("agent", [turn], [], name_of, agent=True), undone_later),
                            "agent") == (1, 0)
    assert agent_turns_next(timeline(cross_items("agent", [turn], [], name_of, agent=True), other_key),
                            "agent") == (0, 0)  # another history of the agent kind is another history
    assert agent_turns_next([], "agent") == (0, 0)


def test_undo_and_redo_may_walk_two_histories():
    focus = UndoFocus(KIND_AGENT, undo=("turn",), redo=("entry",), redo_kind=KIND_VECTOR)
    assert focus.history_of(True) == KIND_AGENT and focus.history_of(False) == KIND_VECTOR
    assert UndoFocus(KIND_COVERAGE).history_of(False) == KIND_COVERAGE  # one history for both, as before
    assert UndoFocus(KIND_AGENT, redo_kind="").history_of(False) == ""  # Redo walks none (no section open below)


def test_a_filter_of_the_dock_made_while_an_undone_turn_ran_still_stops_older_turns():
    """T1 applied (ran 10..20), T2 undone (ran 30..40); the dock filtered E at 35, out of the scope of the current
    layer. E is still applied and newer than T1: Undo must not take T1 over it. Redo puts T2 back (newer than E)."""
    from core.domain.history_timeline import TimelineItem, agent_turns_next
    first = TimelineItem(KIND_AGENT, 20.0, "t1", applied=True, key="agent", position=0, started=10.0)
    second = TimelineItem(KIND_AGENT, 40.0, "t2", applied=False, key="agent", position=0, started=30.0)
    dock = TimelineItem(KIND_VECTOR, 35.0, "E", applied=True, key="", position=0)
    assert agent_turns_next([first, second, dock], "agent") == (0, 1)
    # Applied, T2 owns what was done while it ran: both turns are taken, as before.
    second_applied = TimelineItem(KIND_AGENT, 40.0, "t2", applied=True, key="agent", position=1, started=30.0)
    assert agent_turns_next([first, second_applied, dock], "agent") == (2, 0)


def test_a_step_of_a_panel_goes_back_only_from_the_last_one_applied():
    """H10: going back before a step of a custom panel is its own Undo, one step: the button is off for the others."""
    panel = cross_items("filtermate_module:m1", [operation(100, [(snap("roads"), snap("roads", "a"))]),
                                                 operation(200, [(snap("roads", "a"), snap("roads", "b"))])],
                        [operation(300, [(snap("roads", "b"), snap("roads", "c"))])], name_of)
    layer = cross_items("dem", [operation(150, [(snap("dem"), snap("dem", "x"))]),
                                operation(250, [(snap("dem", "x"), snap("dem", "y"))])], [], name_of)
    items = timeline(panel, layer)
    by_time = {item.time: item for item in items}
    assert can_go_back(items, by_time[200]) and not can_go_back(items, by_time[100])
    assert not can_go_back(items, by_time[300])  # undone
    assert can_go_back(items, by_time[150]) and can_go_back(items, by_time[250])  # other histories: any step
    assert not can_go_back(items, None)


# --- after going back to before a step (H7, audit of 2026-12-08; rule of 2026-12-10) -------------------------------

def gone_back(seconds, pairs, before="First", effects=()):
    """A "go back to before this step" of the history panel: its effects go the other way, and it keeps the step it
    went back before (TurnCheckpoint.back_to)."""
    back = operation(seconds, pairs, "Back to before: " + before, effects=effects)
    back.effects_reversed, back.went_back_before = True, before
    return back


def test_a_go_back_is_a_step_of_the_history_panel_not_an_undo_back_to_here_nor_a_turn():
    from core.domain.history_timeline import changed_layers, went_back
    back = gone_back(400, [(snap("roads", "c"), snap("roads"))], effects=[("visibility", "towns", True, False),
                                                                            ("tree", "", "[]", "[]")])
    back_to_here = operation(400, [(snap("roads", "c"), snap("roads"))], "Back to before: Filter roads")
    back_to_here.effects_reversed = True  # "undo back to here" of the agent: the steps of its last turn
    assert went_back(back) and not went_back(back_to_here) and not went_back(operation(400, [], "Turn"))
    assert changed_layers(back) == {"roads"}  # its filters and sources; not the visibility of towns
    assert changed_layers(entry(100, ["roads", "dem"], [("roads", ""), ("dem", "")])) == {"roads", "dem"}


def three_filters_then_back(*others, back_pairs=None):
    """Three filters of the dock on roads, then back to before the first: the go-back changed roads."""
    filters = vector_items([entry(100, ["roads"], [("roads", "")], "F1"), entry(200, ["roads"], [("roads", "a")], "F2"),
                            entry(300, ["roads"], [("roads", "b")], "F3")], [], name_of)
    pairs = back_pairs if back_pairs is not None else [(snap("roads", "c"), snap("roads"))]
    return timeline(filters, cross_items("agent", [gone_back(400, pairs)], [], name_of, agent=True), *others)


def test_undo_takes_a_go_back_first_until_a_change_after_it_touches_one_of_its_layers():
    """Rule 1 and rule 4: right after a go-back Undo takes it, whatever history it would walk; a change of another
    history done after it on one of its layers (a filter, an Unfilter, a step of a panel) gives Undo back to the
    section open. A change after it on another layer does not."""
    from core.domain.history_timeline import back_first
    assert back_first(three_filters_then_back(), "agent") == (1, 0)
    for later in (vector_items([entry(500, ["roads"], [("roads", "")], "F4")], [], name_of),
                  cross_items("filtermate_module:m1", [operation(500, [(snap("roads"), snap("roads", "p"))])], [],
                              name_of),
                  cross_items("dem", [operation(500, [(snap("roads"), snap("roads", "u"))], "unfilter")], [],
                              name_of)):
        assert back_first(three_filters_then_back(later), "agent") == (0, 0)
        # Not listed (an Unfilter of the bubble, recorded by the API): a change all the same.
        assert back_first(three_filters_then_back(), "agent", later) == (0, 0)
    untouched = vector_items([entry(500, ["towns"], [("towns", "")], "F4")], [], name_of)
    assert back_first(three_filters_then_back(untouched), "agent") == (1, 0)
    undone_since = vector_items([], [entry(500, ["roads"], [("roads", "")], "F4")], name_of)
    assert back_first(three_filters_then_back(undone_since), "agent") == (1, 0)  # undone again: first again


def test_redo_takes_a_go_back_first_as_undo_did():
    """Rule 3: the go-back undone, Redo puts it back first, while no change after it touched one of its layers."""
    from core.domain.history_timeline import back_first
    filters = vector_items([entry(100, ["roads"], [("roads", "")], "F1")], [], name_of)
    back = gone_back(400, [(snap("roads", "c"), snap("roads"))])
    assert back_first(timeline(filters, cross_items("agent", [], [back], name_of, agent=True)), "agent") == (0, 1)
    after = vector_items([entry(500, ["roads"], [("roads", "")], "F4")], [], name_of)
    assert back_first(timeline(after, cross_items("agent", [], [back], name_of, agent=True)), "agent") == (0, 0)


def test_two_go_backs_are_counted_and_a_turn_on_top_has_the_rules_of_the_turns():
    from core.domain.history_timeline import back_first
    first, second = gone_back(400, [(snap("roads", "c"), snap("roads"))]), gone_back(450, [(snap("towns", "t"),
                                                                                             snap("towns"))])
    assert back_first(cross_items("agent", [first, second], [], name_of, agent=True), "agent") == (2, 0)
    assert back_first(cross_items("agent", [], [second, first], name_of, agent=True), "agent") == (0, 2)
    # A filter of towns after the second: the second is no longer first, nor the first under it.
    later = vector_items([entry(500, ["towns"], [("towns", "")])], [], name_of)
    assert back_first(timeline(later, cross_items("agent", [first, second], [], name_of, agent=True)),
                      "agent") == (0, 0)
    turn = operation(500, [(snap("roads"), snap("roads", "t"))], "Turn")
    assert back_first(cross_items("agent", [first, turn], [], name_of, agent=True), "agent") == (0, 0)


def test_a_step_under_a_go_back_is_frozen_only_on_the_layers_it_changed():
    """Rule 2: an older step of another history that changed a layer the go-back changed would put back a state the
    go-back set back: refused. One that changed none of them stays undoable, as does any step after the go-back, and
    every step once the go-back is undone."""
    from core.domain.history_timeline import gone_back_over
    items = three_filters_then_back()
    back = next(item for item in items if item.kind == KIND_AGENT)
    third = next(item for item in items if item.label == "F3")
    assert gone_back_over(items, third.ref) is back
    assert gone_back_over(items, operation(350, [(snap("towns"), snap("towns", "x"))])) is None  # another layer
    assert gone_back_over(items, operation(450, [(snap("roads"), snap("roads", "x"))])) is None  # after it
    undone = timeline(cross_items("agent", [], [back.ref], name_of, agent=True))
    assert gone_back_over(undone, third.ref) is None
    turn = timeline(cross_items("agent", [operation(400, [(snap("roads"), snap("roads", "t"))], "Turn")], [],
                                name_of, agent=True))
    assert gone_back_over(turn, third.ref) is None  # a turn of the agent is no go-back


def test_a_step_of_a_panel_goes_back_from_under_a_go_back_only_off_its_layers():
    """Going back to before the last step of a panel is its Undo (H10): refused under a go-back that changed one of
    its layers, not under one that changed others (rule 2)."""
    for layer, expected in (("roads", False), ("towns", True)):
        panel = cross_items("filtermate_module:m1", [operation(350, [(snap(layer), snap(layer, "p"))])], [], name_of)
        items = three_filters_then_back(panel)
        step = next(item for item in items if item.key == "filtermate_module:m1")
        assert can_go_back(items, step) is expected


def test_redo_is_the_mirror_of_undo_after_a_step_undone_since_the_go_back():
    """The go-back undone, then the third filter of the dock (roads): Redo puts the filter back first, then the
    go-back. A step undone before the go-back was (a filter undone before going back, a filter made after it and
    undone first) leaves the go-back first."""
    from core.domain.history_timeline import back_first, step_key
    back = gone_back(400, [(snap("roads", "c"), snap("roads"))])
    third, later = entry(300, ["roads"], [("roads", "b")], "F3"), entry(500, ["roads"], [("roads", "")], "F4")
    for undone, known, expected in (([third], [], (0, 0)), ([third], [third], (0, 1)),
                                    ([later], [later], (0, 1)), ([later], [], (0, 0)),
                                    ([third], None, (0, 1))):
        items = timeline(vector_items([], undone, name_of), cross_items("agent", [], [back], name_of, agent=True))
        undone_with = None if known is None else {step_key(back): frozenset(step_key(ref) for ref in known)}
        assert back_first(items, "agent", (), undone_with) == expected


def test_redo_puts_back_first_what_undo_took_last_on_other_layers():
    """The go-back on roads undone, then a filter of the dock on towns: Undo took the go-back, then the filter; Redo
    puts the filter back first, then the go-back (the mirror, whatever the layers)."""
    from core.domain.history_timeline import back_first, step_key
    back = gone_back(400, [(snap("roads", "c"), snap("roads"))])
    towns = entry(300, ["towns"], [("towns", "")], "T")
    agent = cross_items("agent", [], [back], name_of, agent=True)
    undone_with = {step_key(back): frozenset()}
    assert back_first(timeline(vector_items([], [towns], name_of), agent), "agent", (), undone_with) == (0, 0)
    assert back_first(timeline(vector_items([towns], [], name_of), agent), "agent", (), undone_with) == (0, 1)


def test_the_steps_are_known_by_their_ids_while_they_are_kept():
    """An operation is known by its op_id (a layer forgotten rebuilds it with the same one), a filter of the dock by
    its entry_id: not by the object, whose id Python gives again to another."""
    from core.domain.history_timeline import step_key
    assert step_key(SimpleNamespace(op_id="o1", entry_id=None)) == step_key(SimpleNamespace(op_id="o1"))
    assert step_key(SimpleNamespace(entry_id="e1", layer_ids=("roads",))) == ("entry_id", "e1", ("roads",))
    assert step_key(SimpleNamespace(op_id="o1")) != step_key(SimpleNamespace(op_id="o2"))


def test_the_layers_of_a_go_back_are_those_whose_filter_or_source_it_set_back():
    """What it did beside the filters (a style, a selection, the visibility, the edits...) freezes no step of the
    other histories: the freeze keeps a filter or a source from coming back over the go-back."""
    from core.domain.history_timeline import back_first, changed_layers
    effects = (("style", "roads", "<a/>", "<b/>", "Roads"), ("visibility", "roads", True, False),
               ("edits", "roads", 0, 3, "Roads"), ("added", "roads", "<qlr/>", (), "Roads"))
    back = gone_back(400, [(snap("towns", "c"), snap("towns"))], effects=effects)
    assert changed_layers(back) == frozenset({"towns"})
    agent = cross_items("agent", [back], [], name_of, agent=True)
    roads = entry(500, ["roads"], [("roads", "")], "R")
    assert back_first(timeline(vector_items([roads], [], name_of), agent), "agent") == (1, 0)


def test_the_parts_of_a_filter_split_by_a_layer_taken_out_are_two_steps():
    """A filter of roads and towns split when a layer leaves its scope keeps its entry_id in both parts: each part is
    known by its layers too, so the part undone later is not taken for the one undone before the go-back."""
    from core.domain.history_timeline import back_first, step_key
    roads = entry(300, ["roads"], [("roads", "")], "E")
    towns = entry(300, ["towns"], [("towns", "")], "E")
    roads.entry_id = towns.entry_id = "X"
    assert step_key(roads) != step_key(towns)
    back = gone_back(400, [(snap("roads", "c"), snap("roads")), (snap("towns", "c"), snap("towns"))])
    agent = cross_items("agent", [], [back], name_of, agent=True)
    undone_with = {step_key(back): frozenset({step_key(roads)})}
    assert back_first(timeline(vector_items([towns], [roads], name_of), agent), "agent", (), undone_with) == (0, 1)
    assert back_first(timeline(vector_items([], [roads, towns], name_of), agent), "agent", (), undone_with) == (0, 0)


def test_a_go_back_that_changed_no_layer_loses_its_place_at_the_next_change():
    """A go-back that only set back the layer tree, the themes, the CRS of the project...: nothing tells what touches
    it, so the next change of any history after it (a filter of the dock, a raster step...) ends its place."""
    from core.domain.history_timeline import back_first
    back = gone_back(400, [], effects=(("tree", "", "after", "before"),))
    agent = cross_items("agent", [back], [], name_of, agent=True)
    assert back_first(timeline(vector_items([], [], name_of), agent), "agent") == (1, 0)
    older = entry(300, ["roads"], [("roads", "")], "F1")
    assert back_first(timeline(vector_items([older], [], name_of), agent), "agent") == (1, 0)
    newer = entry(500, ["towns"], [("towns", "")], "F2")
    assert back_first(timeline(vector_items([older, newer], [], name_of), agent), "agent") == (0, 0)


def test_the_widgets_of_the_former_dashboard_a_go_back_holds_set_back_no_layer():
    """Until 2026-12-13 a go-back that set back the widgets of the dashboard re-filtered their layers; their undo is
    passed over since (turn_effects): the go-back holds no layer, as one that set back the tree only."""
    import json
    from core.domain.history_timeline import back_first, changed_layers
    widgets = ("widgets", "", json.dumps([{"layer_id": "roads", "kind": "check"}]), json.dumps([]))
    back = gone_back(400, [], effects=(widgets,))
    assert changed_layers(back) == frozenset()
    agent = cross_items("agent", [back], [], name_of, agent=True)
    roads = entry(500, ["roads"], [("roads", "")], "R")
    tree = cross_items("agent", [gone_back(400, [], effects=(("tree", "", "after", "before"),))], [], name_of,
                       agent=True)
    assert (back_first(timeline(vector_items([roads], [], name_of), agent), "agent")
            == back_first(timeline(vector_items([roads], [], name_of), tree), "agent"))


def test_holding_is_the_newest_change_that_keeps_the_go_back_from_being_first():
    """What Undo must take back before the go-back: the newest change after it on one of its layers."""
    from core.domain.history_timeline import holding
    back = gone_back(400, [(snap("roads", "c"), snap("roads"))])
    panel = cross_items("filtermate_module:m1", [operation(500, [(snap("roads"), snap("roads", "p"))], "P")], [],
                        name_of)
    towns = cross_items("filtermate_module:m2", [operation(600, [(snap("towns"), snap("towns", "p"))], "Q")], [],
                        name_of)
    items = timeline(panel, towns, cross_items("agent", [back], [], name_of, agent=True))
    agent_item = next(item for item in items if item.key == "agent")
    assert holding(items, agent_item, "agent").key == "filtermate_module:m1"
    assert holding(timeline(towns, cross_items("agent", [back], [], name_of, agent=True)),
                   agent_item, "agent") is None
