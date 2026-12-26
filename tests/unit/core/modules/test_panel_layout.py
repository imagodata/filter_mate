"""Visual moves never change the definition or functional ownership of a widget."""
import json
import random

import pytest

from core.modules import panel_layout as layout

pytestmark = pytest.mark.unit


def test_round_trip_keeps_mixed_native_custom_order_and_unknown_future_rows():
    state = {"rails": {"top": ["exploring", "agent"],
                       "bottom": ["module_m1", "filtering", "exporting"]},
             "rows": {"module_m1": ["filtering.buffer", "m1.w1", "extension.future"]},
             "panels": [["module_m1", "exporting"]]}
    assert layout.parse(layout.dumps(state)) == (state, 1)


@pytest.mark.parametrize("text", ["", "not json", "[]", '{"version":true}', '{"version":0}'])
def test_invalid_entries_are_read_without_side_effects(text):
    assert layout.parse(text) == (layout.empty(), 0)


def test_a_future_layout_is_recognized_without_interpreting_it():
    assert layout.parse('{"version":42,"data":"future"}') == (layout.empty(), 42)


def test_bad_duplicates_are_removed_once_across_rows_and_panel_groups():
    state, _ = layout.parse(json.dumps({"version": 1,
        "rails": {"top": ["exploring", "exploring"], "bottom": ["exploring", "filtering"]},
        "rows": {"a": ["x", "x", None], "b": ["x", "y"]}, "panels": [["a", "a"], ["a", "b"]]}))
    assert state["rails"] == {"top": ["exploring"], "bottom": ["filtering"]}
    assert state["rows"] == {"a": ["x"], "b": ["y"]}
    assert state["panels"] == [["a"], ["b"]]


def _names(text):
    return text.split()


def test_changes_taken_back_then_made_again_give_the_orders_they_had():
    """Whatever each step removes, makes and moves; nothing the user made since is lost or said twice."""
    draw = random.Random(227)
    for _ in range(300):
        orders = [draw.sample("ABCDEF", draw.randint(1, 6)) for _ in range(draw.randint(2, 4))]
        steps = list(zip(orders, orders[1:]))
        undone = [(after, before) for before, after in reversed(steps)]
        assert layout.back_in_order(orders[-1], undone, sorted(orders[0])) == orders[0]
        assert layout.back_in_order(orders[0], steps, sorted(orders[-1])) == orders[-1]
        theirs = list(orders[-1])
        theirs.insert(draw.randint(0, len(theirs)), "U")
        draw.shuffle(theirs)
        assert sorted(layout.back_in_order(theirs, undone, orders[0] + ["U"])) == sorted(orders[0] + ["U"])


@pytest.mark.parametrize("here, was, wanted, present, found", [
    ("B X", "B X", "A B X", "A B X", "A B X"),
    ("B X U", "B X", "A B X", "A B U X", "A B X U"),  # U, of the user, after the one it followed
    ("X B", "B X", "A B X", "A B X", "A X B"),  # moved by the user: their order, A before what it stood before
    ("A N B", "A N B", "A B", "A B N", "A N B"),  # N, made by the change, stays though it is taken back
    ("B X A", "B X", "A B X", "A B X", "B X A"),  # another A, made since under the freed id: where it is
    ("A B", "B A", "B A", "A B C", "A B C"),  # one that nothing placed: after the one before it in ``present``
])
def test_the_names_the_user_moved_or_made_since_keep_their_place(here, was, wanted, present, found):
    assert layout.back_in_order(_names(here), [(_names(was), _names(wanted))], _names(present)) == _names(found)


def test_names_take_their_turn_and_leave_the_others_in_place():
    assert layout.in_turn(_names("f A e B C"), _names("C Z A B")) == _names("f C e A B")


def test_new_tabs_follow_the_saved_order_without_forcing_custom_tabs_to_the_end():
    assert layout.ordered(iter(["module_m1", "exporting"]),
                          ["filtering", "exporting", "module_m1", "module_m2"]) == [
                              "module_m1", "exporting", "filtering", "module_m2"]


def test_missing_destination_returns_rows_home_without_duplicating_them():
    owners = {"filtering": ["filtering.source", "filtering.buffer"], "module_m1": ["m1.w1"]}
    assert layout.placements({"rows": {"gone": ["filtering.buffer"], "module_m1": ["m1.w1"]}}, owners) == owners


def test_native_row_moves_without_touching_its_original_owner_or_the_input_layout():
    owners = {"filtering": ["filtering.source", "filtering.buffer"], "module_m1": ["m1.w1"]}
    before = layout.empty()
    after = layout.moved_row(before, "filtering.buffer", "module_m1", 0, owners)
    assert before == layout.empty()
    assert after["rows"] == {"filtering": ["filtering.source"], "module_m1": ["filtering.buffer", "m1.w1"]}
    assert owners["filtering"] == ["filtering.source", "filtering.buffer"]


def test_custom_row_can_be_shown_in_exporting_and_keep_its_owner_id():
    owners = {"exporting": ["exporting.folder"], "module_m1": ["m1.w1"]}
    after = layout.moved_row(layout.empty(), "m1.w1", "exporting", 99, owners)
    assert after["rows"]["exporting"] == ["exporting.folder", "m1.w1"]
    assert not after["rows"]["module_m1"]


def test_unknown_row_placements_survive_editing_known_rows():
    state = layout.empty()
    state["rows"] = {"filtering": ["extension.row"], "extension.host": ["extension.other"]}
    after = layout.moved_row(state, "filtering.buffer", "filtering", 0, {"filtering": ["filtering.buffer"]})
    assert after["rows"] == {"filtering": ["filtering.buffer", "extension.row"],
                             "extension.host": ["extension.other"]}


def test_a_row_restored_from_a_missing_host_can_move_without_a_stale_duplicate():
    state = layout.empty()
    state["rows"] = {"missing": ["filtering.buffer", "extension.other"]}
    owners = {"filtering": ["filtering.buffer"], "exporting": []}
    after = layout.clean(layout.moved_row(state, "filtering.buffer", "exporting", 0, owners))
    assert layout.placements(after, owners) == {"filtering": [], "exporting": ["filtering.buffer"]}
    assert after["rows"]["missing"] == ["extension.other"]


def test_unknown_drop_is_rejected():
    with pytest.raises(layout.LayoutError):
        layout.moved_row(layout.empty(), "gone", "filtering", 0, {"filtering": []})


def test_exploring_choices_round_trip_by_layer_kind_and_allow_an_empty_toolbar():
    state = layout.empty()
    state["exploring"] = {"vector": {"order": ["reset", "zoom", "link"],
                                     "hidden": ["zoom", "sync", "identify", "follow", "zone", "link", "more", "reset"]},
                          "raster": {"order": ["pipette", "zoom"], "hidden": ["preview"]}}
    assert layout.parse(layout.dumps(state)) == (state, 1)


def test_unknown_exploring_kind_is_ignored_without_losing_readable_choices():
    state = layout.empty()
    state["exploring"] = {"future": {"hidden": ["x"]}, "vector": {"hidden": ["zoom", "zoom", None]}}
    cleaned = layout.clean(state)
    assert cleaned["exploring"] == {"vector": {"hidden": ["zoom"], "order": []}}


def test_history_has_independent_snapshots_and_discards_redo_after_a_new_edit():
    history = layout.History(limit=2)
    state = {"layout": layout.empty(), "modules": []}
    history.begin(state)
    changed = {"layout": layout.moved_row(layout.empty(), "x", "b", 0, {"a": ["x"], "b": []}), "modules": []}
    assert history.record(state, changed)
    state["modules"].append("later mutation")
    undone = history.undo(changed)
    assert not undone["modules"]
    assert history.redo(undone) == changed
    assert not history.record(changed, changed)
    history.undo(changed)
    assert history.record(undone, {"layout": layout.empty(), "modules": ["new tab"]})
    assert not history.redo_stack and not history.baseline["modules"]


# --- The widgets of a panel put in order outside a session (the agent, and its turn undone) -------------------------

OWNERS = {"module_m1": ["m1.w1", "m1.w2", "m1.w3"], "module_m2": ["m2.w1"], "filtering": ["filtering.buffer"]}


def test_a_line_put_in_order_keeps_the_other_panels_and_what_this_version_does_not_know():
    state = dict(layout.empty(), rows={"module_m1": ["m1.w2", "m1.w1", "extension.future"],
                                       "filtering": ["m1.w3", "filtering.buffer"]})
    out = layout.with_line(state, "module_m1", ["m1.w1", "m1.w2"], OWNERS)
    assert layout.placements(out, OWNERS) == {"module_m1": ["m1.w1", "m1.w2"], "module_m2": ["m2.w1"],
                                             "filtering": ["m1.w3", "filtering.buffer"]}
    assert out["rows"]["module_m1"] == ["m1.w1", "m1.w2", "extension.future"]
    assert state["rows"]["module_m1"][0] == "m1.w2"  # the layout given is left as it was


def test_a_line_put_in_order_stores_no_other_line_and_keeps_a_row_lent_for_now():
    """Second review of 26/12/2026: every line was stored, without the rows lent for now (the source layer at the
    top of EXPLORING is no row of FILTERING meanwhile), which then came back last in their section."""
    state = dict(layout.empty(), rows={"filtering": ["filtering.source", "filtering.buffer"]})
    out = layout.with_line(state, "module_m1", ["m1.w3", "m1.w1", "m1.w2"], OWNERS)  # OWNERS: the source is lent
    assert out["rows"] == {"filtering": ["filtering.source", "filtering.buffer"],
                           "module_m1": ["m1.w3", "m1.w1", "m1.w2"]}
    back = dict(OWNERS, filtering=["filtering.source", "filtering.buffer"])
    assert layout.placements(out, back)["filtering"] == ["filtering.source", "filtering.buffer"]


@pytest.mark.parametrize("host, line", [
    ("module_m1", ["m1.w1"]),  # one of its rows left out
    ("module_m1", ["m1.w1", "m1.w2", "m1.w3", "m2.w1"]),  # one of another panel
    ("module_m9", []),
])
def test_a_line_that_is_not_the_rows_of_the_panel_is_refused(host, line):
    with pytest.raises(layout.LayoutError):
        layout.with_line(layout.empty(), host, line, OWNERS)


@pytest.mark.parametrize("now, wanted, found", [
    ("c a b", "a b c", "a b c"),  # a move taken back
    ("a b c", "c a b", "c a b"),  # and made again
    ("a b", "a b", None),  # the widget made first is gone with its panel as it was: nothing to move
    ("a b n", "n a b", "n a b"),  # made again, it came last: back to the place the call gave it
    ("c a", "c b a", None),  # one removed from the middle that is not back
    ("c a b", "c b a", "c b a"),  # back, last: to its place
    ("c a b u", "a b c", "a b u c"),  # one of theirs made since stays after the one it follows
    ("c u a b", "a b c", "a b c u"),  # placed by the user after the one that moves back: it follows it
    ("u c a b", "a b c", "u a b c"),  # placed first by the user: first
    ("c b", "a b c", "b c"),  # one deleted since
    ("a b c", "a b c", None),  # already so
    ("b a", "", None),  # a panel gone that the turn made again: nothing is known of its order
])
def test_the_widgets_of_a_panel_go_back_in_line(now, wanted, found):
    assert layout.back_in_line(_names(now), _names(wanted)) == (found and _names(found))


@pytest.mark.parametrize("now, left, stands", [
    ("c a b", "c a b", True), ("a c b", "c a b", False),  # moved by the user since: they stay as they put them
    ("c a b u", "c a b", True), ("c b", "c a b", True),  # one of theirs made since, one deleted since: no move
    ("a b", "n a b", True), ("a b c", "", True)])
def test_whether_the_widgets_stand_as_a_move_left_them(now, left, stands):
    assert layout.stands(_names(now), _names(left)) is stands


@pytest.mark.parametrize("line, read, name, rank, index", [
    ("a b c", "a b c", "c", 0, 0), ("a b c", "a b c", "a", 2, 2), ("a b c", "a b c", "b", 1, 1),
    ("a b c", "a b c", "a", 9, 2),  # beyond the last: last
    ("a b c", "a b c", "n", 1, 1), ("a b c", "a b c", "n", 3, 3),  # one made: among those read
    # A row of another panel stands first in the line the dock shows: the rank is among those the agent read
    ("x a b c", "a b c", "a", 1, 2), ("x a b c", "a b c", "c", 0, 1),
    # One of its own is shown elsewhere (the line lacks it): beside the nearest one read that the line holds
    ("b c", "a b c", "c", 1, 0), ("b c", "a b c", "c", 0, 0), ("b", "a b c", "b", 2, 0),
    # The project keeps another order than the one shown and read: before the one that follows it there
    ("c a b", "a b c", "a", 1, 0), ("c a b", "a b c", "b", 0, 1)])
def test_where_a_widget_goes_to_stand_at_a_rank_among_those_read(line, read, name, rank, index):
    assert layout.beside(_names(line), _names(read), name, rank) == index
