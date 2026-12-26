"""The panels window: the widths its columns get back, where it opens, where each widget goes in zones, what the
layout of the project keeps of it."""
import json

import pytest

from core.modules import panel_layout as layout
from core.modules import panels_window as rules

pytestmark = pytest.mark.unit

LEFT = (0, 0, 1920, 1040)  # the screen of QGIS
RIGHT = (1920, 0, 2560, 1400)  # the second screen


# --- the widths of the columns ------------------------------------------------------------------------------------

def test_each_column_gets_back_the_width_it_had():
    assert rules.column_sizes(["m1", "m2"], ["m1", "m2"], [300, 900]) == [300, 900]
    assert rules.column_sizes(["m2", "m1"], ["m1", "m2"], [300, 900]) == [900, 300]


def test_a_panel_the_window_did_not_hold_gets_the_mean_of_the_others():
    assert rules.column_sizes(["m1", "m3", "m2"], ["m1", "m2"], [300, 900]) == [300, 600, 900]


def test_no_width_known_shares_the_window_equally():
    assert rules.column_sizes(["m1", "m2"], [], []) == []
    assert rules.column_sizes(["m1"], ["m1", "m2"], [300]) == []  # widths that cannot be told apart
    assert rules.column_sizes(["m1"], ["m1"], [0]) == []
    assert rules.column_sizes(["m1"], ["m1"], [True]) == []


# --- where it opens ----------------------------------------------------------------------------------------------

def test_it_opens_where_it_stood_on_the_screen_that_still_holds_it():
    assert rules.placed((2000, 100, 1500, 900), [LEFT, RIGHT], 0) == (2000, 100, 1500, 900)


def test_a_window_partly_off_its_screen_is_brought_back_whole():
    assert rules.placed((3800, 800, 1000, 900), [LEFT, RIGHT], 0) == (3480, 500, 1000, 900)


def test_a_window_larger_than_its_screen_is_made_smaller():
    assert rules.placed((1920, 0, 3000, 2000), [LEFT, RIGHT], 0) == (1920, 0, 2560, 1400)


def test_its_screen_gone_it_opens_whole_in_the_middle_of_the_screen_of_qgis():
    # The second screen is unplugged: the window kept on it opens on the screen of QGIS, no larger than it.
    assert rules.placed((2000, 100, 2400, 900), [LEFT], 0) == (0, 70, 1920, 900)
    assert rules.placed((5000, 100, 800, 600), [RIGHT, LEFT], 1) == (560, 220, 800, 600)


def test_the_first_time_a_column_per_panel_in_the_middle_of_the_screen_of_qgis():
    x, y, width, height = rules.placed(None, [LEFT, RIGHT], 0, columns=3)
    assert width == 3 * rules.COLUMN_WIDTH and height == int(1040 * rules.HEIGHT_SHARE)
    assert (x, y) == ((1920 - width) // 2, (1040 - height) // 2)
    assert rules.placed(None, [(0, 0, 800, 600)], 0, columns=5)[2] == int(800 * rules.WIDTH_SHARE)
    assert rules.placed(None, [LEFT], 0, columns=1)[2] == rules.MIN_WIDTH


def test_the_first_time_on_its_page_seven_tenths_of_the_screen_of_qgis():
    # Chosen by Simon on 23/12/2026: the window opened 480 px wide, one column of tiles, the words of its banner cut
    x, y, width, height = rules.placed(None, [LEFT, RIGHT], 0, columns=1, grid=True)
    assert width == int(1920 * rules.GRID_SHARE) and height == int(1040 * rules.HEIGHT_SHARE)
    assert (x, y) == ((1920 - width) // 2, (1040 - height) // 2)
    assert rules.placed(None, [LEFT, RIGHT], 1, grid=True)[2] == int(2560 * rules.GRID_SHARE)  # that of QGIS
    assert rules.placed(None, [LEFT], 0, columns=4, grid=True)[2] == width  # whatever it holds: its page, not columns


def test_on_its_page_never_narrower_than_its_twelve_columns_while_the_screen_has_them():
    from core.modules import window_grid
    assert rules.GRID_LEAST >= window_grid.WIDE_FROM
    assert rules.placed(None, [(0, 0, 1366, 728)], 0, grid=True)[2] == rules.GRID_LEAST  # 70 % would be 956
    assert rules.placed(None, [(0, 0, 1024, 728)], 0, grid=True)[:3:2] == (0, 1024)  # a small screen: all of it
    assert rules.placed(None, [], 0, grid=True)[2:] == (rules.GRID_LEAST, 600)  # no screen told


def test_a_place_kept_is_kept_on_its_page_too():
    assert rules.placed((100, 100, 480, 600), [LEFT], 0, grid=True) == (100, 100, 480, 600)


def test_no_screen_known_keeps_what_it_was_given():
    assert rules.placed((10, 20, 600, 400), [], 0) == (10, 20, 600, 400)
    assert rules.placed(None, [], 0, columns=2)[2:] == (max(rules.MIN_WIDTH, 2 * rules.COLUMN_WIDTH), 600)


def test_a_screen_index_out_of_range_takes_the_first_one():
    assert rules.placed((9000, 9000, 800, 600), [RIGHT], 5) == (2800, 400, 800, 600)


# --- what the layout of the project keeps ------------------------------------------------------------------------

def _state(window, panels=()):
    return {"rails": {"top": [], "bottom": []}, "panels": [list(group) for group in panels], "rows": {}, "window": window}


def test_the_window_round_trips_with_the_layout():
    window = {"members": ["module_m2", "module_m1"], "sizes": [420, 640], "geometry": [1920, 0, 1400, 900],
              "maximized": False, "full_screen": True}
    assert layout.parse(layout.dumps(_state(window))) == (_state(window), 1)
    in_columns = dict(window, layout="columns")
    assert layout.parse(layout.dumps(_state(in_columns))) == (_state(in_columns), 1)


def test_the_layout_of_the_window_is_the_grid_unless_it_says_columns():
    """A project of the first window keeps no layout: it opens on its page. One that kept zones too: the grid took
    their place. What is none of them is left out."""
    assert "layout" not in layout.clean(_state({"members": ["module_m1"]}))["window"]
    assert "layout" not in layout.clean(_state({"members": ["module_m1"], "layout": "rows"}))["window"]
    assert layout.clean(_state({"members": [], "layout": "zones"}))["window"]["layout"] == "grid"
    assert layout.clean(_state({"members": [], "layout": "grid"}))["window"]["layout"] == "grid"
    assert layout.clean(_state({"members": [], "layout": "columns"}))["window"]["layout"] == "columns"
    assert rules.layout_of(None) == rules.layout_of("grid") == rules.layout_of("zones") == rules.GRID
    assert rules.layout_of("columns") == rules.COLUMNS
    assert rules.LAYOUTS == (rules.COLUMNS, rules.GRID)


def test_the_layout_of_the_project_keeps_the_tiles_of_the_page():
    tiles = {"columns": 12, "items": {"head:module_m1": [0, 0, 12, 2], "m1.w1": [0, 2, 3, 4], "map": [3, 2, 6, 16]}}
    state = _state({"members": ["module_m1"], "layout": "grid", "grid": tiles})
    parsed, _version = layout.parse(layout.dumps(state))
    assert parsed["window"]["grid"] == tiles and parsed["window"]["layout"] == "grid"
    for wrong in ("tiles", {"items": {"a": [0, 0, 0, 0]}}, {"items": []}, None):
        assert "grid" not in layout.clean(_state({"members": ["module_m1"], "grid": wrong}))["window"]
    # what the zones kept stays beside it, as it was: a version of before reads it
    zones = {"tiles": {"m1.w1": {"span": 2}}}
    both = layout.clean(_state({"members": ["module_m1"], "grid": tiles, "zones": zones}))["window"]
    assert both["grid"] == tiles and both["zones"] == zones


def test_a_layout_without_a_window_gets_none():
    assert "window" not in layout.clean({"rails": {}, "panels": [], "rows": {}})
    assert "window" not in layout.clean(_state("not a window"))


def test_a_panel_in_a_panel_of_qgis_is_not_in_the_window_too():
    cleaned = layout.clean(_state({"members": ["module_m1", "module_m2"], "sizes": [100, 200]}, [["module_m1"]]))
    assert cleaned["window"]["members"] == ["module_m2"] and cleaned["window"]["sizes"] == [200]


def test_what_cannot_be_read_is_left_out():
    cleaned = layout.clean(_state({"members": ["module_m1", "module_m1", "", 3, "module_m2"], "sizes": [1, 2],
                                   "geometry": [0, 0, 0, 500], "maximized": "yes"}))["window"]
    assert cleaned == {"members": ["module_m1", "module_m2"], "sizes": [], "maximized": False, "full_screen": False}
    cleaned = layout.clean(_state({"members": ["module_m1"], "sizes": [True], "geometry": [0, 0, 10 ** 9, 10]}))
    assert cleaned["window"]["sizes"] == [] and "geometry" not in cleaned["window"]
    cleaned = layout.clean(_state({"members": ["module_m1"], "sizes": [-5], "geometry": [-1920, 0, 800, 600]}))
    assert cleaned["window"]["sizes"] == [] and cleaned["window"]["geometry"] == [-1920, 0, 800, 600]


def test_an_empty_window_keeps_where_it_stood():
    window = {"members": [], "sizes": [], "geometry": [100, 100, 800, 600], "maximized": True, "full_screen": False}
    assert json.loads(layout.dumps(_state(window)))["window"] == window


def test_a_window_whose_screen_is_gone_is_not_on_its_screen():
    """Falling back to the screen of QGIS, it opens as a window: neither maximized nor full screen (section_panels)."""
    assert rules.on_its_screen([2000, 100, 1000, 800], [LEFT, RIGHT])
    assert not rules.on_its_screen([5200, 2400, 1100, 650], [LEFT, RIGHT])
    assert not rules.on_its_screen(None, [LEFT])
    assert rules.on_its_screen([5200, 2400, 1100, 650], [])  # no screen known: kept as it is


# --- blocks -------------------------------------------------------------------------------------------------------

TOP = ["module_m1", "module_m3", "module_m5"]  # the panels above, in the order of the rail of the dock
BOTTOM = ["module_m2", "module_m4", "module_m6"]
MATES = {"module_m1": "module_m2", "module_m2": "module_m1", "module_m3": "module_m4", "module_m4": "module_m3"}


def test_a_duo_whose_two_panels_are_in_the_window_is_one_block_in_the_order_of_the_tabs():
    members = ["module_m4", "module_m2", "module_m3", "module_m1"]  # in the order they came
    assert rules.blocks(members, TOP, BOTTOM, MATES) == [("module_m1", "module_m2"), ("module_m3", "module_m4")]


def test_a_panel_whose_mate_is_in_the_dock_is_a_block_alone():
    assert rules.blocks(["module_m2", "module_m3"], TOP, BOTTOM, MATES) == [("module_m3", ""), ("", "module_m2")]
    assert rules.blocks(["module_m6", "module_m5"], TOP, BOTTOM, {}) == [("module_m5", ""), ("", "module_m6")]


def test_a_panel_neither_rail_names_comes_last_alone():
    assert rules.blocks(["module_m9", "module_m1", "module_m2"], TOP, BOTTOM, MATES) == [
        ("module_m1", "module_m2"), ("module_m9", "")]
    assert rules.blocks(["module_m9"], [], [], {}) == [("module_m9", "")]
    assert rules.blocks([], TOP, BOTTOM, MATES) == []


def test_the_blocks_the_user_moved_come_in_his_order_named_by_their_panel_above():
    members = ["module_m1", "module_m2", "module_m3", "module_m4", "module_m6"]
    order = ["module_m6", "module_m3", "gone"]
    assert rules.blocks(members, TOP, BOTTOM, MATES, order) == [
        ("", "module_m6"), ("module_m3", "module_m4"), ("module_m1", "module_m2")]
    assert rules.block_key(("", "module_m6")) == "module_m6" and rules.block_key(("module_m3", "x")) == "module_m3"


def test_a_block_moved_while_another_is_in_the_dock_leaves_it_its_place():
    """Review of 19/12/2026: a block moved dropped from the order those whose panels were in the dock."""
    assert rules.kept_order(["c", "b"], ["b", "a", "c"]) == ["c", "b", "a"]  # after the one before it there
    assert rules.kept_order(["c", "b"], ["a", "x", "b", "c"]) == ["a", "x", "c", "b"]  # first ones: at the start
    assert rules.kept_order(["b", "a"], []) == ["b", "a"]


def test_a_block_asks_the_width_of_what_it_shows():
    assert rules.block_want([]) == rules.BLOCK_LEAST  # nothing yet: a narrow block
    assert rules.block_want([rules.RAIL, rules.RAIL]) == rules.WANTS[rules.RAIL]
    assert rules.block_want([rules.RAIL, rules.TILES]) == rules.WANTS[rules.TILES]  # a chart, a card: wider
    assert rules.block_want([rules.FIGURES]) == rules.BLOCK_LEAST
    # more than two tiles: two of them side by side
    assert rules.block_want([rules.TILES] * 3) == 2 * rules.WANTS[rules.TILES] + rules.GAP


def test_the_blocks_fill_the_window_in_proportion_to_what_they_ask():
    assert rules.block_widths([320, 440], 1520) == [640, 880]
    assert sum(rules.block_widths([300, 440, 440], 1501)) == 1501
    # narrower than they ask: each gives way in proportion down to what it needs, then they scroll across
    assert rules.block_widths([320, 440], 500, [], [240, 240]) == [245, 255]
    assert rules.block_widths([320, 440], 400, [], [240, 240]) == [240, 240]
    assert rules.block_widths([], 900) == []


def test_a_width_the_user_set_is_kept_the_others_take_what_is_left():
    assert rules.block_widths([320, 440, 440], 1600, [600, None, None]) == [600, 500, 500]
    # every width set: the room left goes to all of them, the window is filled
    assert rules.block_widths([320, 440], 1200, [400, 600]) == [480, 720]
    assert rules.block_widths([320, 440, 440], 1000, [400, None, None], [0, 240, 240]) == [400, 300, 300]


def test_a_width_the_user_set_gives_way_on_a_smaller_screen_down_to_what_the_block_needs():
    """Review of 19/12/2026: widths set on a screen of 1800 px held the window at 1566 px on one of 1000. The
    automatic blocks give way first, then those set, each down to what it needs; narrower still, they scroll."""
    assert rules.block_widths([320, 440, 300], 1800, [734, None, None], [240, 240, 240]) == [734, 633, 433]
    assert rules.block_widths([320, 440, 300], 988, [734, None, None], [240, 240, 240]) == [508, 240, 240]
    assert rules.block_widths([320, 440], 600, [400, 600]) == [240, 360]  # both set: in proportion, to their floor
    assert rules.block_widths([320, 440], 600, [400, 600], [300, 300]) == [300, 300]
    assert rules.block_widths([320, 440], 500, [400, 600], [300, 300]) == [300, 300]  # then they scroll across


def test_a_block_is_never_narrower_than_its_panels_need():
    assert rules.block_widths([320, 440], 700, [None, 300], [500, 240]) == [500, 240]
    assert rules.block_widths([320], 100, [], [360]) == [360]
    assert rules.block_widths([440, 440], 700, [], [300, 0]) == [396, 304]  # each gives in proportion, to its floor
    assert rules.block_width(10) == rules.BLOCK_LIMITS[0] and rules.block_width(10 ** 6) == rules.BLOCK_LIMITS[1]


# --- zones --------------------------------------------------------------------------------------------------------

def test_each_kind_goes_to_its_zone():
    """A count is a figure; what shows (statistics) or shows and picks (a chart) is a tile; what chooses, with what
    chooses (``RAIL``)."""
    assert rules.zone_of("stat") == rules.FIGURES
    assert rules.zone_of("summary") == rules.zone_of("chart") == rules.TILES
    for kind in ("values", "range", "spatial", "cross"):
        assert rules.zone_of(kind) == rules.RAIL
    assert rules.zone_of("a kind of a later version") == rules.zone_of(None) == rules.RAIL


def test_in_its_half_a_panel_shows_its_figures_then_what_chooses_then_what_shows():
    rows = [("w1", "values"), ("w2", "stat"), ("w3", "chart"), ("w4", "range"), ("w5", "summary")]
    assert rules.half_rows(rows) == [("w2", rules.FIGURES), ("w1", rules.RAIL), ("w4", rules.RAIL),
                                     ("w3", rules.TILES), ("w5", rules.TILES)]
    assert rules.half_rows([]) == []


def test_in_its_half_each_zone_follows_the_order_the_user_gave_it():
    rows = [("w1", "range"), ("w2", "chart"), ("w3", "values"), ("w4", "chart")]
    assert rules.half_rows(rows, ["w4", "w3", "gone"]) == [("w3", rules.RAIL), ("w1", rules.RAIL),
                                                           ("w4", rules.TILES), ("w2", rules.TILES)]


@pytest.mark.parametrize("width, columns", [
    (0, 1), (279, 1), (280, 1), (571, 1), (572, 2), (605, 2), (864, 3), (1156, 4), (1600, 4), (5000, 4)])
def test_the_tiles_take_one_to_four_columns_of_280_px_at_least(width, columns):
    assert rules.tile_columns(width) == columns


def test_the_figures_are_a_row_of_cards_that_wraps():
    assert rules.figure_columns(1600) == 7  # (1600 + 12) // (200 + 12)
    assert rules.figure_columns(424) == 2
    assert rules.figure_columns(100) == 1


def test_the_page_only_when_chosen_and_not_edited():
    assert rules.use_grid("grid", False)
    assert rules.use_grid("zones", False) and rules.use_grid(None, False)  # a project of before: its page
    assert not rules.use_grid("grid", True)  # a layout session on its panels: columns
    assert not rules.use_grid("columns", False)


# --- what the user sets in zones -----------------------------------------------------------------------------------

def test_the_order_the_user_gave_comes_first_and_a_new_widget_at_the_end():
    assert rules.ordered(["a", "b", "c", "new"], ["c", "a", "b"]) == ["c", "a", "b", "new"]
    assert rules.ordered(["a", "b"], ["gone", "b"]) == ["b", "a"]
    assert rules.ordered(["a", "b"], []) == ["a", "b"]


def test_a_widget_moved_lands_among_the_others_at_the_place_it_is_dropped():
    assert rules.moved(["a", "b", "c", "d"], "a", 2) == ["b", "c", "a", "d"]
    assert rules.moved(["a", "b", "c"], "c", 0) == ["c", "a", "b"]
    assert rules.moved(["a", "b", "c"], "b", 99) == ["a", "c", "b"]
    assert rules.moved(["a", "b", "c"], "b", -3) == ["b", "a", "c"]
    # the order kept for the window: the zone moved in its new order, the others as they were
    assert rules.reordered(["x", "a", "y", "b"], ["b", "a"]) == ["x", "y", "b", "a"]


def test_tiles_flow_in_their_columns_a_span_larger_than_the_columns_shown_as_wide_as_they_are():
    assert rules.flow([1, 1, 1], 2) == [(0, 0, 1), (0, 1, 1), (1, 0, 1)]
    assert rules.flow([2, 1, 1, 3], 3) == [(0, 0, 2), (0, 2, 1), (1, 0, 1), (2, 0, 3)]
    assert rules.flow([3, 1], 2) == [(0, 0, 2), (1, 0, 1)]  # clamped where shown; the span kept is not changed
    assert rules.flow([2, 2], 1) == [(0, 0, 1), (1, 0, 1)]
    assert rules.flow([], 4) == []


def test_an_edge_dragged_snaps_to_whole_columns_and_whole_steps_of_height():
    assert rules.span_of(300, 300, 4) == 1
    assert rules.span_of(300 + 12 + 140, 300, 4) == 1  # less than half a column more
    assert rules.span_of(300 + 12 + 160, 300, 4) == 2
    assert rules.span_of(2000, 300, 3) == 3  # never more than the columns there are
    assert rules.span_of(-50, 300, 3) == 1
    assert rules.stepped(100) == 96 and rules.stepped(110) == 120
    assert rules.stepped(10) == rules.HEIGHT_LIMITS[0]
    assert rules.stepped(10 ** 6) == rules.HEIGHT_LIMITS[1]
    assert rules.stepped(100, minimum=131) == 131  # never under what the tile needs


def test_what_the_user_set_is_checked_as_it_is_read():
    assert rules.clean_adjustments(None) == {}
    assert rules.clean_adjustments({"order": ["a", "b", "a", 3, ""], "rail": 999,
                                    "tiles": {"a": {"span": 2, "height": 250}, "b": {"span": 1}, "c": {"span": 9},
                                              "d": {"height": -4, "span": True}, 7: {"span": 2}, "e": "wide"}}) == {
        "order": ["a", "b"], "tiles": {"a": {"span": 2, "height": 240}}}  # the rail of before the blocks: dropped
    assert rules.clean_adjustments({"rail": "300", "order": "ab", "tiles": []}) == {}


def test_the_order_and_the_widths_of_the_blocks_are_checked_as_they_are_read():
    assert rules.clean_adjustments({"blocks": ["module_m2", "module_m1", "module_m2", 4, ""],
                                    "widths": {"module_m1": 100, "module_m2": 640, "module_m3": 9000,
                                               "module_m4": True, "module_m5": "wide", 7: 400}}) == {
        "blocks": ["module_m2", "module_m1"],
        "widths": {"module_m1": rules.BLOCK_LIMITS[0], "module_m2": 640, "module_m3": rules.BLOCK_LIMITS[1]}}
    assert rules.clean_adjustments({"blocks": "module_m1", "widths": [400]}) == {}
    assert rules.clean_adjustments({"widths": {"module_m1": 10 ** 400, "module_m2": -40}}) == {}


def test_a_widget_removed_takes_what_was_set_for_it_along():
    kept = {"order": ["a", "gone"], "tiles": {"gone": {"span": 2}, "a": {"height": 96}}, "blocks": ["module_m1"]}
    assert rules.pruned(kept, ["a", "b"]) == {"order": ["a"], "tiles": {"a": {"height": 96}}, "blocks": ["module_m1"]}
    assert rules.pruned({"order": ["gone"], "tiles": {"gone": {"span": 2}}}, ["a"]) == {}


def test_a_panel_removed_takes_the_place_and_the_width_of_its_block_along():
    """Review of 19/12/2026: a panel made again under the name of one deleted took its width and its place."""
    kept = {"blocks": ["module_m3", "module_m1"], "widths": {"module_m3": 520, "module_m1": 300}, "order": ["a"]}
    assert rules.forgotten(kept, ["module_m3"]) == {"blocks": ["module_m1"], "widths": {"module_m1": 300},
                                                    "order": ["a"]}
    assert rules.forgotten(kept, ["module_m3", "module_m1"]) == {"order": ["a"]}
    assert rules.pruned(kept, ["a"], ["module_m1", "module_m2"]) == {"blocks": ["module_m1"],
                                                                      "widths": {"module_m1": 300}, "order": ["a"]}
    assert rules.pruned(kept, ["a"]) == kept  # the panels not known yet: their blocks are kept


def test_the_layout_of_the_project_keeps_what_the_user_set_in_zones():
    zones = {"order": ["m1.w2", "m1.w1"], "tiles": {"m1.w2": {"span": 2, "height": 288}},
             "blocks": ["module_m2", "module_m1"], "widths": {"module_m1": 520}}
    state = {"rails": {"top": [], "bottom": ["module_m1"]},
             "window": {"members": ["module_m1"], "sizes": [400], "zones": zones}}
    parsed, _version = layout.parse(layout.dumps(state))
    assert parsed["window"]["zones"] == zones
    state["window"]["zones"] = {"rail": "wide", "tiles": {"x": {"span": 99}}}
    parsed, _version = layout.parse(layout.dumps(state))
    assert "zones" not in parsed["window"]


def test_a_huge_or_negative_number_of_pixels_is_no_setting_and_never_raises():
    huge = 10 ** 400
    assert rules.clean_adjustments({"tiles": {"a": {"height": huge, "span": huge}}, "widths": {"a": huge}}) == {}
    assert rules.clean_adjustments({"tiles": {"a": {"height": -96}}, "widths": {"a": 0}}) == {}
    assert rules.clean_adjustments({"widths": {"a": 10000}})["widths"] == {"a": rules.BLOCK_LIMITS[1]}
    state = {"rails": {"top": [], "bottom": ["module_m1"]},
             "window": {"members": ["module_m1"], "sizes": [400], "zones": {"widths": {"module_m1": huge}}}}
    parsed, _version = layout.parse(layout.dumps(state))
    assert "zones" not in parsed["window"]


# --- the map ------------------------------------------------------------------------------------------------------

def test_among_the_blocks_the_map_needs_room_for_a_column_else_it_hides():
    assert rules.map_beside_columns(rules.MAP_LEAST + rules.COLUMN_WIDTH)
    assert not rules.map_beside_columns(rules.MAP_LEAST + rules.COLUMN_WIDTH - 1)
    assert rules.map_beside_columns(900 - 4 - 6) and not rules.map_beside_columns(600 - 4 - 6)


def test_the_map_takes_what_is_given_it_or_the_width_the_user_gave_it():
    room = 1000
    assert rules.map_split(room, None, 680, rules.TILE_WIDTH) == (680, 320)
    assert rules.map_split(room, 500, 680, rules.TILE_WIDTH) == (500, 500)
    # never so wide that the tiles are narrower than a column, never narrower than MAP_LEAST
    assert rules.map_split(room, 900, 0, rules.TILE_WIDTH) == (room - rules.TILE_WIDTH, rules.TILE_WIDTH)
    assert rules.map_split(room, 100, 0, rules.TILE_WIDTH) == (rules.MAP_LEAST, room - rules.MAP_LEAST)
    # beside the columns: half the room while the user has not set its width
    assert rules.map_split(890, None, round(890 * rules.MAP_SHARE), rules.COLUMN_WIDTH) == (445, 445)


def test_a_room_too_narrow_for_both_goes_to_the_map_and_nothing_is_negative():
    assert rules.map_split(300, None, 0, rules.TILE_WIDTH) == (rules.MAP_LEAST, 300 - rules.MAP_LEAST)
    assert rules.map_split(100, 400, 0, rules.TILE_WIDTH) == (100, 0)
    assert rules.map_split(-50, None, -50, rules.TILE_WIDTH) == (0, 0)


def test_the_map_stands_in_the_middle_of_the_blocks_the_first_half_at_its_left():
    """Chosen by Simon on 20/12/2026, as the mockup: blocks on both sides of the map; a block alone, then the map."""
    assert rules.with_map([]) == [rules.MAP]
    assert rules.with_map(["a"]) == ["a", rules.MAP]
    assert rules.with_map(["a", "b"]) == ["a", rules.MAP, "b"]
    assert rules.with_map(["a", "b", "c"]) == ["a", "b", rules.MAP, "c"]
    assert rules.with_map(["a", "b", "c", "d"]) == ["a", "b", rules.MAP, "c", "d"]
    assert rules.map_cut(["a", "b", "c"], ["c", "a"]) == 2  # an order without the map: the middle again


def test_the_place_the_user_gave_the_map_is_kept_in_the_order_of_the_blocks():
    order = ["a", rules.MAP, "b", "c"]
    assert rules.with_map(["a", "b", "c"], order) == order
    assert rules.with_map(["b", "c"], order) == [rules.MAP, "b", "c"]  # « a » in the dock: the others keep their side
    assert rules.with_map(["a", "b", "c", "new"], order) == order + ["new"]  # a block never ordered: after it
    assert rules.with_map(["a", "b"], ["a", "b", rules.MAP]) == ["a", "b", rules.MAP]  # at the right, as before
    assert rules.with_map(["a", "b"], [rules.MAP, "a", "b"]) == [rules.MAP, "a", "b"]
    # moved across it: the row of the window with the map counted as a place
    assert rules.moved(rules.with_map(["a", "b", "c"]), "b", 2) == ["a", rules.MAP, "b", "c"]


def test_the_place_of_the_map_is_read_and_pruned_with_the_order_of_the_blocks():
    assert rules.clean_adjustments({"blocks": ["module_m1", rules.MAP, "module_m2"]}) == {
        "blocks": ["module_m1", rules.MAP, "module_m2"]}
    assert rules.clean_adjustments({"blocks": [rules.MAP]}) == {}  # a place among no block: the automatic one
    kept = {"blocks": ["module_m1", rules.MAP, "module_m3"], "widths": {"module_m3": 400}}
    assert rules.pruned(kept, [], ["module_m1", "module_m3"]) == kept  # the map is no panel gone
    assert rules.pruned(kept, [], ["module_m1"]) == {"blocks": ["module_m1", rules.MAP]}
    assert rules.forgotten(kept, ["module_m1", "module_m3"]) == {}


def test_the_map_gives_way_to_the_blocks_of_both_sides_down_to_its_least():
    """Half the room, unless that leaves the blocks less than they need side by side (decided on 20/12/2026)."""
    room = 1500
    assert rules.map_split(room, None, room // 2, 600) == (750, 750)  # both sides fit beside half the room
    assert rules.map_split(room, None, room // 2, 1100) == (400, 1100)  # it gives way
    assert rules.map_split(room, None, room // 2, 1400) == (rules.MAP_LEAST, room - rules.MAP_LEAST)  # then they scroll
    assert rules.map_split(room, 1200, room // 2, 600) == (900, 600)  # a width set gives way the same


def test_the_map_is_read_hidden_unless_the_layout_says_it_is_shown():
    assert rules.clean_map(None) == {} and rules.clean_map("shown") == {}
    assert rules.clean_map({"shown": True, "width": 640}) == {"shown": True, "width": 640}
    assert rules.clean_map({"shown": False, "width": 640}) == {"width": 640}  # its width for the next time
    assert rules.clean_map({"shown": "true", "width": "640"}) == {}  # not a boolean, not a number
    assert rules.clean_map({"shown": 1, "width": True}) == {}
    assert rules.clean_map({"shown": True, "width": 10 ** 400}) == {"shown": True}
    assert rules.clean_map({"shown": True, "width": -3}) == {"shown": True}


def test_the_layout_of_the_project_keeps_the_map_of_the_window():
    window = {"members": ["module_m1"], "sizes": [400], "map": {"shown": True, "width": 640}}
    parsed, _version = layout.parse(layout.dumps(_state(window)))
    assert parsed["window"]["map"] == {"shown": True, "width": 640}
    hidden = layout.clean(_state({"members": ["module_m1"]}))["window"]
    assert "map" not in hidden  # a project of before the map: hidden
    assert "map" not in layout.clean(_state({"members": [], "map": {"shown": "yes"}}))["window"]
    assert "map" not in layout.clean(_state({"members": [], "map": [True, 640]}))["window"]


def test_a_reader_of_before_drops_what_it_does_not_know_of_the_window_without_failing():
    """The way a version of before the map reads the layout of a project of after it: a key of the window it does not
    know is left out, nothing else changes (this version reads a key of a later one the same way)."""
    window = {"members": ["module_m1"], "sizes": [400], "geometry": [0, 0, 900, 600], "layout": "columns",
              "map": {"shown": True}, "later": {"anything": [1, 2]}}
    parsed, version = layout.parse(json.dumps(dict(_state(window), version=layout.VERSION)))
    assert version == layout.VERSION and "later" not in parsed["window"]
    assert parsed["window"]["layout"] == "columns" and parsed["window"]["map"] == {"shown": True}


def test_what_the_zones_kept_of_a_widget_moved_to_another_panel_follows_it_not_what_a_widget_deleted_left():
    kept = {"tiles": {"m1.w1": {"span": 2}, "m2.w1": {"height": 300}, "m3.w1": {"span": 1}},
            "order": ["m2.w1", "m1.w1", "m3.w1"], "blocks": ["module_m1"]}
    assert rules.followed(kept, {"m1.w1": "m2.w1"}) == {
        "tiles": {"m2.w1": {"span": 2}, "m3.w1": {"span": 1}}, "order": ["m2.w1", "m3.w1"],
        "blocks": ["module_m1"]}
    assert rules.followed(kept, {}) == kept and rules.followed({}, {"a": "b"}) == {}


@pytest.mark.parametrize("panels", (1, 2, 3))
def test_a_window_nobody_sized_opens_on_its_page_as_wide_as_a_new_one(panels):
    """25/12/2026: a project kept the 480 px, or a column a panel, the window opened with before, one column of tiles."""
    before = rules.placed(None, [LEFT, RIGHT], 0, columns=panels)
    first = rules.placed(None, [LEFT, RIGHT], 0, grid=True)
    assert before[2] < first[2] and rules.placed(before, [LEFT, RIGHT], 0, grid=True) == first
    assert rules.placed(first, [LEFT, RIGHT], 0, grid=True) == first  # then kept
    moved = (60, 30, *before[2:])  # carried to a side: its middle stays there, whole on the screen
    assert rules.placed(moved, [LEFT, RIGHT], 0, grid=True) == (0, 30, first[2], first[3])
    assert rules.placed(before, [LEFT, RIGHT], 0, columns=panels) == before  # in columns, as it was
    away = (9000, 30, before[2], 1100)  # opened on a screen this computer does not have
    assert rules.placed(away, [LEFT, RIGHT], 0, grid=True)[2] == first[2]
    assert rules.placed(away, [LEFT, RIGHT], 0, columns=panels)[2] == before[2]
    assert rules.placed((9000, 30, 700, 1100), [LEFT, RIGHT], 0, grid=True)[2] == 700  # sized by the user


@pytest.mark.parametrize("panels", (1, 2, 3))
def test_a_size_the_user_chose_is_kept_even_that_of_a_column(panels):
    """26/12/2026: narrowed to the width it opened with before, it was widened again at each opening."""
    chosen = rules.placed(None, [LEFT, RIGHT], 0, columns=panels)
    assert rules.placed(chosen, [LEFT, RIGHT], 0, grid=True, sized=True) == chosen
    away = (9000, 30, chosen[2], 900)
    assert rules.placed(away, [LEFT, RIGHT], 0, grid=True, sized=True)[2] == chosen[2]


@pytest.mark.parametrize("panels", (1, 2, 3))
@pytest.mark.parametrize("area", (LEFT, RIGHT))
def test_a_project_of_before_does_not_say_who_sized_the_window_its_place_does(panels, area):
    """26/12/2026: narrowed to the width of a column before that day, it was widened once more."""
    areas, current = [LEFT, RIGHT], [LEFT, RIGHT].index(area)
    before = rules.placed(None, areas, current, columns=panels)
    wide = rules.placed(None, areas, current, grid=True)
    assert not rules.sized_by_user(None, None, areas)  # never opened
    assert not rules.sized_by_user(before, None, areas)  # as it was first opened, nobody touched it
    left, top, width, height = before
    assert not rules.sized_by_user((left + 8, top + 31, width, height), None, areas)  # within a frame
    right = wide[0] + wide[2] - width
    for touched in ((wide[0], top, width, height), (right, top, width, height),  # narrowed by a side
                    (left - 60, top, width, height), (left, top + 60, width, height),  # carried elsewhere
                    (left, top, width, height - 1), (left, top, width + 1, height),
                    (9000, 30, width + 1, height)):  # its screen gone
        assert rules.sized_by_user(touched, None, areas), touched
        assert not rules.sized_by_user(touched, False, areas)  # it is known since
    assert rules.sized_by_user(before, True, areas)
    assert not rules.sized_by_user((9000, 30, width, height), None, areas)  # its screen gone, nothing tells


def test_that_the_user_sized_it_is_said_of_a_size():
    window = {"members": [], "sizes": [], "geometry": [100, 100, 480, 832], "sized": True, "maximized": False,
              "full_screen": False}
    for sized in (True, False):
        window["sized"] = sized
        assert layout.parse(layout.dumps(_state(window))) == (_state(window), 1)
    for wrong in ("yes", 1, 0, None):
        assert "sized" not in layout.clean(_state(dict(window, sized=wrong)))["window"]
    assert "sized" not in layout.clean(_state({"members": ["module_m1"], "sized": True}))["window"]  # of no size


def test_a_window_the_user_sized_keeps_its_size_on_its_page():
    high = int(1040 * rules.HEIGHT_SHARE)
    for size in ((rules.MIN_WIDTH, high - 1), (rules.MIN_WIDTH + 1, high), (700, high), (1900, high)):
        assert rules.placed((10, 20, *size), [LEFT, RIGHT], 0, grid=True) == (10, 20, *size)
