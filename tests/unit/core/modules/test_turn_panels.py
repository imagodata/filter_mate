"""What a turn of the agent did to the custom panels, told from what the user did meanwhile
(core/modules/turn_panels.py)."""
import copy

import pytest

from core.modules import choosers, kinds, model, row_shape, turn_panels
from core.modules.duos import FILTERING
from core.modules.map_choice import MAP_CHOICE

pytestmark = pytest.mark.unit


def _row(row_id, kind="range", **more):
    base = dict(id=row_id, kind=kind, layer_id="L", layer_name="L", title="n", field="n")
    return dict(kinds.get(kind).make(base, **(dict(minimum=0, maximum=10) if kind == "range" else {})), **more)


def _panel(name, title="", rows=(), **more):
    return dict(model.make_module([], title or name.upper()), id=name, rows=list(rows), **more)


A, B, U = _panel("m1", "A", [_row("m1.w1"), _row("m1.w2")]), _panel("m2", "B"), _panel("m3", "U")
A2, A3 = dict(A, title="A2"), dict(A, title="A3")


@pytest.mark.parametrize("left, found, kept, theirs", [
    ([A2, B], [A2, B], [A2, B], ""),  # nothing meanwhile
    ([A2, B], [A2, B, U], [A2, B], "m3"),  # one made
    ([A2, B], [A2], [A2, B], "m2"),  # one removed
    ([A2, B], [A3, B], [A2, B], "m1"),  # one changed
    ([B], [B, A3], [B], "m1"),  # one under the id of a panel the turn removed
    ([A2, B], [B, A2], [A2, B], ""),  # only their order
    ([], [], [], ""),
])
def test_what_the_user_made_of_the_panels_is_not_of_the_turn(left, found, kept, theirs):
    assert turn_panels.of_the_turn(left, found) == (kept, theirs.split())


@pytest.mark.parametrize("change", [
    {"low": 4, "high": 6}, {"on": False}, {"collapsed": True}, {"applied_pick": [1]}, {"targets": [{"layer_id": "M"}]},
    {"chosen": ["a"], "name": "a"}, {"wkt": "POINT(0 0)", "area": 1}, {"at": 2}, {"sort": "n"}])
def test_a_choice_and_a_click_count_for_the_turn(change):
    """The layers of the turn take their filters back: the panels say again what these layers hold."""
    now = dict(A2, rows=[_row("m1.w1", **change), _row("m1.w2")])
    assert turn_panels.of_the_turn([A2], [now]) == ([now], [])


@pytest.mark.parametrize("change", [
    {"settings": {"geometric_predicates": ["Contain"], "buffer_value": 50.0}},  # in the band
    {"mode": "custom_selection", "expression": "n > 2"},  # typed in it
    {"mode": "multiple_selection", "chosen": [1, 2]}])  # two features taken from the map
def test_the_band_of_a_spatial_filter_counts_for_the_turn(change):
    row = kinds.get("spatial").make(dict(_row("m1.w1"), kind="spatial"), mode="single_selection", key="id")
    left, now = _panel("m1", rows=[row]), _panel("m1", rows=[dict(row, **change)])
    assert turn_panels.of_the_turn([left], [now]) == ([now], [])
    assert turn_panels.of_the_turn([left], [_panel("m1", rows=[dict(row, filter_source=False)])])[1] == ["m1"]


RESULTS = kinds.get("results").make(dict(_row("m1.w1"), kind="results"), key="id", fields=["a"])


@pytest.mark.parametrize("change", [
    choosers.switched, lambda row: choosers.switched(choosers.switched(row)),
    lambda row: choosers.switched(dict(row, sort="a", descending=True))])
def test_a_list_shown_as_a_card_is_the_same_widget(change):
    """« List · Card » is a click in the panel; what is made of the one or the other is not."""
    whole, off = _panel("m1", rows=[RESULTS]), _panel("m4", rows=[RESULTS])
    now = _panel("m1", rows=[change(RESULTS)])
    assert turn_panels.of_the_turn([whole], [now]) == ([now], [])
    assert turn_panels.widgets(now) == turn_panels.widgets(off)
    for row in now["rows"]:
        for made in (dict(row, fields=["a", "b"]), dict(row, title="Mine"), dict(row, field="m")):
            assert turn_panels.of_the_turn([whole], [_panel("m1", rows=[made])])[1] == ["m1"]


def test_the_lines_of_the_results_are_clicked_too():
    """« and 15 more » under them, as the height given to them in a layout session."""
    left, now = (_panel("m1", rows=[row]) for row in (RESULTS, row_shape.with_height(RESULTS, 20)))
    assert turn_panels.of_the_turn([left], [now]) == ([now], [])


@pytest.mark.parametrize("row", [
    {"id": "m1.w1", "kind": "results"}, {"id": "m1.w1", "kind": "record", "key": "id", "fields": 3}])
def test_a_widget_no_version_wrote_is_compared_as_it_is(row):
    left = _panel("m1", rows=[row])
    assert turn_panels.of_the_turn([left], [copy.deepcopy(left)]) == ([left], [])
    assert turn_panels.of_the_turn([left], [_panel("m1", rows=[dict(row, title="Mine")])])[1] == ["m1"]


T = _panel("m9", "T", place="top")
LOWER, ABOVE = dict(A2, duo="m9"), dict(T, duo=FILTERING)


@pytest.mark.parametrize("panel, panels, held", [
    (LOWER, [LOWER, B, T], True), (LOWER, [LOWER, B], False), (LOWER, [LOWER, dict(T, place="bottom")], False),
    (LOWER, [LOWER, dict(B, duo="m9"), T], False), (LOWER, [LOWER, ABOVE], False),
    (LOWER, [LOWER, dict(T, id="m8")], False),
    (ABOVE, [ABOVE], True), (ABOVE, [ABOVE, dict(B, duo="m9")], False), (A2, [A2], True)])
def test_a_link_holds_while_the_other_panel_is_there_for_it(panel, panels, held):
    """Removed, or in a duo with a third one or with FILTERING: what the user did to that one took the link out, this
    panel is not theirs."""
    alone = {key: value for key, value in panel.items() if key != "duo"}
    assert turn_panels.linked(panel, panels) == (panel if held else alone)
    assert turn_panels.put_back(panels, [panel["id"]]) == [turn_panels.linked(panel, panels), *panels[1:]]
    if panel is LOWER and not held:
        assert turn_panels.of_the_turn([panel], [alone, *panels[1:]])[1] == [one["id"] for one in panels[1:]]


def test_two_panels_put_back_keep_the_duo_they_make():
    assert turn_panels.put_back([LOWER, B, T], ["m1", "m9"]) == [LOWER, B, T]


@pytest.mark.parametrize("written", [
    {"applied": {"L": {"print": "p", "conditions": ["n >= 4"]}}}, {"applied_settings": "s"}, {"auto": True},
    {"margin": ["zoom"]}, {"zoom": True}])
def test_what_a_pass_writes_counts_for_the_turn(written):
    assert turn_panels.of_the_turn([A2], [dict(A2, **written)]) == ([dict(A2, **written)], [])


def test_a_choice_made_on_the_map_counts_for_the_turn():
    """It has a row of its own, that shows nowhere: no widget came."""
    now = dict(A2, rows=[*A2["rows"], {"id": "m1.w3", "kind": MAP_CHOICE, "chosen": [1]}])
    assert turn_panels.of_the_turn([A2], [now]) == ([now], [])


@pytest.mark.parametrize("rows", [
    [_row("m1.w1")], [_row("m1.w2"), _row("m1.w1")], [_row("m1.w1"), _row("m1.w2"), _row("m1.w3")],
    [_row("m1.w1", title="Mine"), _row("m1.w2")], [_row("m1.w1", field="m"), _row("m1.w2")],
    [_row("m1.w1", minimum=-5), _row("m1.w2")], [_row("m1.w1", height=200), _row("m1.w2")],
    [_row("m1.w1", card="Sizes"), _row("m1.w2")], [_row("m1.w1", icon="x.png"), _row("m1.w2")]])
def test_a_widget_made_moved_or_changed_is_the_users(rows):
    assert turn_panels.of_the_turn([A2], [dict(A2, rows=rows)]) == ([A2], ["m1"])


def test_one_or_several_of_a_list_is_a_choice_its_expression_too():
    row = {"id": "m1.w1", "kind": choosers.PICK, "field": "n", "mode": "one", "expression": "", "title": "n"}
    other = dict(row, mode="expression", expression="n > 2", field="m")  # « Shown by » another field
    assert turn_panels.made(_panel("m1", rows=[row])) == turn_panels.made(_panel("m1", rows=[other]))


ONE, TWO, THREE = (_row(f"m1.w{number}", field=f"f{number}") for number in (1, 2, 3))
WHOLE, HALF, OFF = _panel("m1", rows=[ONE, TWO]), _panel("m1", rows=[ONE]), _panel("m4", rows=[dict(TWO, id="m4.w1")])


def _tied(changes, *theirs):
    return turn_panels.tied(changes, sum((turn_panels.moved(*one) for one in theirs), turn_panels.moved(None, None)))


@pytest.mark.parametrize("changes, theirs, tied", [
    ({"m4": (None, OFF)}, [(WHOLE, HALF)], "m4"),  # split off the panel of the user
    ({"m1": (WHOLE, HALF)}, [(None, OFF)], "m1"),  # the one split off is theirs
    ({"m1": (HALF, WHOLE)}, [(OFF, None)], "m1"),  # merged, or the undo of a split
    # Both lose it, or both gain it: it went from none of them to the other
    ({"m1": (WHOLE, HALF)}, [(OFF, None)], ""), ({"m1": (HALF, WHOLE)}, [(None, OFF)], ""),
    ({"m4": (None, OFF)}, [(HALF, dict(HALF, title="New"))], ""),  # no widget went from one to the other
    ({"m4": (None, OFF)}, [(WHOLE, dict(WHOLE, title="New"))], ""),  # one of the same field each
    ({"m2": (B, dict(B, title="B2")), "m3": (None, U)}, [(WHOLE, HALF)], ""),
    ({"m4": (None, OFF)}, [], ""),
    # a widget from the panel of the user to a second one, another one from this one to a third
    ({"m5": (None, _panel("m5", rows=[THREE])), "m4": (_panel("m4", rows=[THREE]), OFF)}, [(WHOLE, HALF)], "m4 m5"),
    # and one of it that the second one loses is not tied for that
    ({"m5": (_panel("m5", rows=[TWO]), None), "m4": (None, OFF)}, [(WHOLE, HALF)], "m4 m5"),
])
def test_a_widget_that_went_from_a_panel_to_another_ties_them(changes, theirs, tied):
    assert _tied(changes, *theirs) == tied.split()


def test_a_widget_told_twice_in_a_panel_is_two():
    """One of the two went: the panel it went to is tied to this one."""
    double = _panel("m1", rows=[ONE, dict(ONE, id="m1.w9")])
    assert _tied({"m4": (None, _panel("m4", rows=[ONE]))}, (double, HALF)) == ["m4"]


def test_a_choice_made_on_the_map_ties_no_panels():
    chosen = {"id": "m1.w3", "kind": MAP_CHOICE, "layer_id": "L", "chosen": [1]}
    assert _tied({"m2": (B, _panel("m2", rows=[chosen]))}, (A, dict(A, rows=[*A["rows"], chosen]))) == []


@pytest.mark.parametrize("found, elsewhere", [
    ([HALF, _panel("m2", rows=[dict(TWO, id="m2.w1", title="Mine", low=3)])], [TWO]),  # moved, chosen since
    ([HALF, B], []),  # deleted
    ([dict(HALF, rows=[]), _panel("m2", rows=[ONE])], []),
])
def test_a_widget_of_a_panel_gone_that_the_user_moved_is_elsewhere(found, elsewhere):
    assert turn_panels.gone_elsewhere(OFF, None, [HALF, OFF, B], found) == turn_panels.moved(
        _panel("m9", rows=elsewhere), None)


def test_nothing_given_is_changed():
    given = [A2, B], [dict(A3, applied_settings="s")]
    kept = copy.deepcopy(given)
    turn_panels.of_the_turn(*given)
    assert given == kept and turn_panels.made(None) is None
