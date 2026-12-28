"""The page of the panels window: the cells of a tile, where a tile moved or sized goes and what makes room for it,
the page with nothing set, what the zones give it, a narrow window, what a project keeps."""
import json
import random

import pytest

from core.modules import kinds
from core.modules import panels_window
from core.modules import window_grid as grid

pytestmark = pytest.mark.unit

MAP = grid.MAP
PANELS = [("m1", [("m1.w1", "chart"), ("m1.w2", "stat"), ("m1.w3", "values")]), ("m2", [("m2.w1", "results")])]


def one_on_another(items):
    names = sorted(items)
    return [(one, other) for index, one in enumerate(names) for other in names[index + 1:]
            if grid.overlap(items[one], items[other])]


def past_the_page(items, columns=grid.COLUMNS):
    return [name for name, (x, y, wide, high) in items.items()
            if x < 0 or y < 0 or wide < 1 or high < 1 or x + wide > columns]


def with_room_above(items):
    return [name for name, (x, y, wide, high) in items.items()
            if y > 0 and not any(grid.overlap((x, y - 1, wide, high), cell)
                                 for other, cell in items.items() if other != name)]


def sound(items, columns=grid.COLUMNS):
    return not one_on_another(items) and not past_the_page(items, columns) and not with_room_above(items)


def above(items, but=None):
    """The pairs of tiles one above the other: they share a column, and the first ends where the second starts or
    higher."""
    names = [name for name in sorted(items) if name != but]
    return {(one, other) for one in names for other in names
            if one != other and items[one][0] < items[other][0] + items[other][2]
            and items[other][0] < items[one][0] + items[one][2]
            and items[one][1] + items[one][3] <= items[other][1]}


# --- pixels ------------------------------------------------------------------------------------------------------

def test_a_tile_stands_on_its_cells_less_the_gap():
    assert grid.pitch(1188) == 100
    assert grid.rect_of((0, 0, 3, 4), 1188) == (0, 0, 288, 84)
    assert grid.rect_of((3, 4, 6, 12), 1188) == (300, 96, 588, 276)
    assert grid.rect_of((9, 0, 3, 2), 1188) == (900, 0, 288, 36)


@pytest.mark.parametrize("width", range(300, 2600, 37))
def test_the_tiles_of_a_row_fill_the_page_whatever_its_width(width):
    rects = [grid.rect_of((column, 0, 1, 1), width) for column in range(grid.COLUMNS)]
    assert rects[0][0] == 0
    assert rects[-1][0] + rects[-1][2] == width
    assert all(after[0] - (before[0] + before[2]) == grid.GAP for before, after in zip(rects, rects[1:]))


@pytest.mark.parametrize("columns", (grid.COLUMNS, grid.HALF))
def test_what_a_tile_holds_is_as_wide_in_every_column(columns):
    """Review of 25/12/2026: a pixel more in one column than in another, a text goes to a second line, the tile needs a
    row more, that row sends it to the other column, where it needs one less, without end."""
    for width in range(700, 2100):
        for wide in range(1, columns + 1):
            cells = [(x, 0, wide, 2) for x in range(columns - wide + 1)]
            rects = [grid.rect_of(cell, width, columns) for cell in cells]
            spares = [grid.spare_of(cell, width, columns) for cell in cells]
            assert set(spares) <= {0, 1}
            assert len({rect[2] - spare for rect, spare in zip(rects, spares)}) == 1, (width, wide)
            assert rects[0][0] == 0 and rects[-1][0] + rects[-1][2] == width


@pytest.mark.parametrize("columns", (grid.COLUMNS, grid.HALF))
def test_tiles_that_end_at_the_same_column_end_at_the_same_pixel(columns):
    """Seen on 25/12/2026: under a tile of eight columns, one of four ended a pixel further."""
    for width in range(700, 2100):
        for end in range(1, columns + 1):
            rights = {left + wide for left, _top, wide, _high in (
                grid.rect_of((x, 0, end - x, 2), width, columns) for x in range(end))}
            assert len(rights) == 1, (width, end)
            if end < columns:
                assert grid.rect_of((end, 0, 1, 2), width, columns)[0] - rights.pop() == grid.GAP


@pytest.mark.parametrize("width", (700, 1188, 1600, 1921))
def test_a_tile_dragged_to_where_it_stands_stays(width):
    for cell in ((0, 0, 3, 4), (3, 4, 6, 12), (9, 20, 3, 2), (11, 7, 1, 1), (0, 3, 12, 100)):
        left, top, wide, high = grid.rect_of(cell, width)
        assert grid.cell_at(left, top, width) == cell[:2]
        assert grid.span_at(wide, high, width) == cell[2:]


def test_a_corner_dragged_goes_to_the_nearest_cell():
    assert grid.cell_at(149, 11, 1188) == (1, 0)
    assert grid.cell_at(150, 12, 1188) == (2, 1)  # a half goes on
    assert grid.cell_at(-80, -80, 1188) == (0, 0)
    assert grid.cell_at(5000, 240, 1188) == (11, 10)
    assert grid.span_at(0, 0, 1188) == (1, 1)
    assert grid.span_at(5000, 50000, 1188) == (12, grid.MOST_HIGH)


def test_a_length_that_is_none_gives_a_page_all_the_same():
    most = grid.MOST_NUMBER
    assert grid.rect_of((11, 3, 1, 2), float("inf")) == grid.rect_of((11, 3, 1, 2), most)
    assert grid.rect_of((11, 3, 1, 2), most)[0] + grid.rect_of((11, 3, 1, 2), most)[2] == most
    for width in (float("nan"), -500, None, "wide"):
        assert grid.rect_of((11, 3, 1, 2), width) == grid.rect_of((11, 3, 1, 2), 0) == (11, 72, 1, 36)
    assert grid.pitch(float("inf")) == grid.pitch(most)
    assert grid.pitch(float("nan")) == grid.pitch(-3) == grid.pitch(0) == 1
    assert grid.pitch(0, 12, 0) == 1  # never nothing: it divides
    assert grid.cell_at(float("inf"), float("inf"), 1188) == grid.cell_at(most, most, 1188) == (11, 41667)
    assert grid.cell_at(float("nan"), None, 1188) == grid.cell_at("left", -3, float("nan")) == (0, 0)
    assert grid.span_at(float("inf"), float("inf"), 1188) == (12, grid.MOST_HIGH)
    assert grid.span_at(float("nan"), None, float("inf")) == (1, 1)


def test_the_page_is_as_high_as_its_lowest_tile():
    assert grid.page_height({}) == 0
    assert grid.rows_of({"a": (0, 0, 3, 4), "b": (3, 0, 3, 16)}) == 16
    assert grid.page_height({"a": (0, 0, 3, 4), "b": (3, 0, 3, 16)}) == 16 * 24 - 12


def test_a_narrow_window_shows_six_columns_then_one():
    assert [grid.columns_for(width) for width in (1600, 1100, 1099, 700, 699, 0)] == [12, 12, 6, 6, 1, 1]
    assert grid.NARROW_FROM == panels_window.ZONES_FROM  # where the window showed its columns before


# --- no tile on another ------------------------------------------------------------------------------------------

def test_tiles_one_on_another_go_under_each_other_as_they_are_read():
    assert grid.settled({"b": (3, 2, 6, 4), "a": (0, 0, 6, 4)}) == {"a": (0, 0, 6, 4), "b": (3, 4, 6, 4)}


def test_every_tile_goes_up_while_nothing_is_in_the_way():
    assert grid.settled({"a": (0, 5, 3, 2), "b": (6, 9, 3, 2), "c": (0, 20, 3, 1)}) == {
        "a": (0, 0, 3, 2), "b": (6, 0, 3, 2), "c": (0, 2, 3, 1)}


def test_a_tile_past_the_edge_of_the_page_comes_back_in():
    assert grid.settled({"a": (10, 0, 6, 2)}) == {"a": (6, 0, 6, 2)}
    assert grid.settled({"a": (0, 0, 40, 2)}) == {"a": (0, 0, 12, 2)}
    assert grid.settled({"a": (-3, -3, 0, 0)}) == {"a": (0, 0, 1, 1)}
    assert grid.settled({"a": (0, 0, 3, 5000)}) == {"a": (0, 0, 3, grid.MOST_HIGH)}


def test_a_page_has_one_column_at_least():
    for columns in (0, -1):
        assert grid.settled({"a": (3, 0, 4, 2), "b": (0, 0, 2, 2)}, None, columns) == {
            "a": (0, 0, 1, 2), "b": (0, 2, 1, 2)}
        assert grid.moved({"a": (3, 0, 4, 2)}, "a", 5, 0, columns) == {"a": (0, 0, 1, 2)}
        assert grid.added({}, "a", (3, 2), (), columns) == {"a": (0, 0, 1, 2)}
        assert grid.flowed({"a": (3, 0, 4, 2)}, columns) == {"a": (0, 0, 1, 2)}
        assert grid.arranged([("m1", [])], True, (), None, columns) == {MAP: (0, 0, 1, 16), "head:m1": (0, 16, 1, 2)}


def test_a_tile_moved_takes_the_place_and_those_it_covers_go_under_it():
    items = {"a": (0, 0, 6, 4), "b": (6, 0, 6, 4), "c": (0, 4, 12, 3)}
    assert grid.moved(items, "c", 0, 0) == {"c": (0, 0, 12, 3), "a": (0, 3, 6, 4), "b": (6, 3, 6, 4)}


def test_a_tile_dropped_on_the_upper_half_of_another_takes_its_place_on_its_lower_half_goes_under_it():
    items = {"tall": (0, 0, 6, 12), "small": (6, 0, 3, 4)}
    assert grid.moved(items, "small", 0, 5) == {"small": (0, 0, 3, 4), "tall": (0, 4, 6, 12)}
    assert grid.moved(items, "small", 0, 6) == {"tall": (0, 0, 6, 12), "small": (0, 12, 3, 4)}
    assert grid.moved(items, "small", 0, 11) == {"tall": (0, 0, 6, 12), "small": (0, 12, 3, 4)}
    assert grid.moved(items, "small", 3, 0) == {"small": (3, 0, 3, 4), "tall": (0, 4, 6, 12)}


def test_a_tile_dropped_under_everything_comes_up_under_the_last():
    items = {"a": (0, 0, 12, 4), "b": (0, 4, 6, 4)}
    assert grid.moved(items, "a", 0, 50) == {"b": (0, 0, 6, 4), "a": (0, 4, 12, 4)}


def test_a_tile_moved_past_the_page_stays_on_it():
    assert grid.moved({"a": (0, 0, 4, 2)}, "a", 99, 0) == {"a": (8, 0, 4, 2)}
    assert grid.moved({"a": (5, 0, 4, 2)}, "a", -5, -5) == {"a": (0, 0, 4, 2)}


def test_the_tiles_a_tile_covers_keep_their_order_under_it():
    items = {"a": (0, 0, 6, 2), "b": (0, 2, 6, 2), "c": (0, 4, 6, 2), "d": (0, 6, 6, 2), "new": (6, 0, 6, 6)}
    assert grid.moved(items, "new", 0, 0) == {
        "new": (0, 0, 6, 6), "a": (0, 6, 6, 2), "b": (0, 8, 6, 2), "c": (0, 10, 6, 2), "d": (0, 12, 6, 2)}


def test_a_tile_dropped_where_it_comes_back_to_its_place_moves_nothing_else():
    page = grid.arranged([("m1", [("m1.w1", "results")]), ("m2", [("m2.w1", "results"), ("m2.w2", "results")])])
    assert page["m2.w2"] == (6, 16, 6, 12)
    assert grid.moved(page, "m1.w1", 0, 14) == page  # on the head of the next panel: before it, where it was
    under = {"head:m1": (0, 0, 12, 2), "head:m2": (0, 2, 12, 2), "m1.w1": (0, 4, 6, 12), "m2.w2": (6, 4, 6, 12),
             "m2.w1": (0, 16, 6, 12)}
    assert grid.moved(page, "m1.w1", 0, 15) == under  # on the lower half of that head: after it
    assert grid.moved(page, "m1.w1", 0, 16) == under


def test_a_tile_under_one_that_is_covered_stays_under_it():
    items = {"held": (0, 0, 4, 4), "covered": (4, 0, 4, 2), "under": (6, 2, 4, 2)}
    assert grid.settled(items) == items
    assert grid.sized(items, "held", 6, 4) == {"held": (0, 0, 6, 4), "covered": (4, 4, 4, 2), "under": (6, 6, 4, 2)}


def test_a_page_with_tiles_one_on_another_is_settled_before_a_tile_is_moved():
    items = {"a": (0, 0, 6, 4), "b": (0, 1, 6, 4), "held": (6, 0, 6, 2)}
    assert grid.moved(items, "held", 0, 5) == {"a": (0, 0, 6, 4), "held": (0, 4, 6, 2), "b": (0, 6, 6, 4)}


def test_a_tile_made_wider_keeps_its_place_and_a_taller_one_beside_it_goes_under():
    items = {"top": (0, 0, 3, 2), "left": (0, 2, 3, 4), "right": (3, 0, 3, 8)}
    assert grid.settled(items) == items
    assert grid.sized(items, "left", 6, 4) == {"top": (0, 0, 3, 2), "left": (0, 2, 6, 4), "right": (3, 6, 3, 8)}


def test_a_tile_made_lower_lets_those_under_it_come_up():
    assert grid.sized({"a": (0, 0, 6, 8), "b": (0, 8, 6, 4)}, "a", 6, 4) == {"a": (0, 0, 6, 4), "b": (0, 4, 6, 4)}


def test_a_tile_is_never_smaller_than_the_least_asked_nor_wider_than_the_page():
    assert grid.sized({"a": (0, 0, 6, 8)}, "a", 1, 1, (3, 4)) == {"a": (0, 0, 3, 4)}
    assert grid.sized({"a": (0, 0, 6, 8)}, "a", 0, -3) == {"a": (0, 0, 1, 1)}
    assert grid.sized({"a": (4, 0, 2, 4)}, "a", 40, 4) == {"a": (4, 0, 8, 4)}
    assert grid.sized({"a": (4, 0, 2, 4)}, "a", 2, 500) == {"a": (4, 0, 2, grid.MOST_HIGH)}
    # the least it is given goes past the right edge: its left moves in
    assert grid.sized({"a": (10, 0, 2, 4)}, "a", 2, 4, (3, 4)) == {"a": (9, 0, 3, 4)}


def test_a_tile_the_page_has_not_changes_nothing():
    items = {"a": (0, 0, 6, 4), "b": (0, 4, 6, 4)}
    assert grid.moved(items, "none", 0, 0) == items
    assert grid.sized(items, "none", 3, 3) == items
    assert grid.stepped(items, "none", across=1) == items
    assert grid.settled(items, "none") == items


# --- the keys ----------------------------------------------------------------------------------------------------

def test_the_keys_move_a_tile_after_the_one_under_it_and_before_the_one_above():
    items = {"a": (0, 0, 6, 4), "b": (0, 4, 6, 4), "c": (6, 0, 6, 8)}
    swapped = {"b": (0, 0, 6, 4), "a": (0, 4, 6, 4), "c": (6, 0, 6, 8)}
    assert grid.stepped(items, "a", down=1) == swapped
    assert grid.stepped(items, "b", down=-1) == swapped
    assert grid.stepped(items, "a", down=-1) == items  # nothing above it
    assert grid.stepped(items, "b", down=1) == items  # nothing under it
    assert grid.stepped(items, "a") == items


def test_the_keys_move_a_tile_one_column_and_what_it_covers_goes_under_it():
    items = {"a": (0, 0, 6, 4), "b": (0, 4, 6, 4), "c": (6, 0, 6, 8)}
    after = grid.stepped(items, "a", across=1)
    assert after["a"] == (1, 0, 6, 4)
    assert after["c"] == (6, 4, 6, 8)
    assert sound(after)
    # at its row, even on the lower half of a tall tile: a step to the side never sends it down
    tall = {"top": (0, 0, 6, 8), "held": (0, 8, 6, 4), "tall": (6, 0, 6, 12)}
    assert grid.stepped(tall, "held", across=1) == {"top": (0, 0, 6, 8), "held": (1, 8, 6, 4), "tall": (6, 12, 6, 12)}
    assert grid.moved(tall, "held", 1, 8) == {"top": (0, 0, 6, 8), "tall": (6, 0, 6, 12), "held": (1, 12, 6, 4)}
    assert grid.stepped(items, "a", across=-1) == items  # at the left edge
    assert grid.stepped(items, "c", across=1) == items  # at the right edge


# --- a new tile --------------------------------------------------------------------------------------------------

def test_a_new_tile_goes_beside_the_last_of_its_panel():
    items = {"head:m1": (0, 0, 12, 2), "m1.w1": (0, 2, 3, 4), "head:m2": (0, 6, 12, 2), "m2.w1": (0, 8, 6, 12)}
    after = grid.added(items, "m1.w2", (3, 4), ["head:m1", "m1.w1"])
    assert after == dict(items, **{"m1.w2": (3, 2, 3, 4)})


def test_a_new_tile_with_no_room_beside_goes_under_its_panel_and_the_next_panel_under_it():
    items = {"head:m1": (0, 0, 12, 2), "m1.w1": (0, 2, 12, 4), "head:m2": (0, 6, 12, 2), "m2.w1": (0, 8, 6, 12)}
    assert grid.added(items, "m1.w2", (6, 12), ["head:m1", "m1.w1"]) == {
        "head:m1": (0, 0, 12, 2), "m1.w1": (0, 2, 12, 4), "m1.w2": (0, 6, 6, 12),
        "head:m2": (0, 18, 12, 2), "m2.w1": (0, 20, 6, 12)}


def test_the_whole_of_the_next_panel_goes_under_a_new_tile_with_no_room_beside():
    items = {"head:m1": (0, 0, 12, 2), "m1.w1": (0, 2, 12, 4), "head:m2": (0, 6, 12, 2), "m2.w1": (0, 8, 6, 12),
             "m2.w2": (6, 8, 6, 12)}
    assert grid.added(items, "m1.w2", (6, 12), ["head:m1", "m1.w1"]) == {
        "head:m1": (0, 0, 12, 2), "m1.w1": (0, 2, 12, 4), "m1.w2": (0, 6, 6, 12),
        "head:m2": (0, 18, 12, 2), "m2.w1": (0, 20, 6, 12), "m2.w2": (6, 20, 6, 12)}


def test_a_new_tile_never_goes_up_above_its_panel():
    items = {"head:p1": (0, 0, 12, 2), "p1.w": (0, 2, 3, 4), "head:p2": (0, 6, 3, 2), "p2.w1": (0, 8, 3, 4)}
    assert grid.settled(items) == items
    # beside the last of its panel it would go up to the row of the first panel: under its panel then
    assert grid.added(items, "p2.w2", (3, 4), ["head:p2", "p2.w1"]) == dict(items, **{"p2.w2": (0, 12, 3, 4)})
    right = {"head:p1": (0, 0, 12, 2), "head:p2": (6, 2, 6, 2), "p2.w1": (6, 4, 6, 4), "p1.w": (0, 2, 6, 12)}
    assert grid.added(right, "p2.w2", (8, 4), ["head:p2", "p2.w1"])["p2.w2"] == (4, 14, 8, 4)


def test_a_new_tile_takes_the_place_of_no_tile_that_started_above_it():
    page = grid.arranged([("m1", [("m1.w1", "stat"), ("m1.w2", "stat")])], True)
    assert page == {MAP: (6, 0, 6, 16), "head:m1": (0, 0, 6, 2), "m1.w1": (0, 2, 3, 4), "m1.w2": (3, 2, 3, 4)}
    mates = ["head:m1", "m1.w1", "m1.w2"]
    assert grid.added(page, "m1.w3", (12, 4), mates) == dict(page, **{"m1.w3": (0, 16, 12, 4)})  # under the map
    assert grid.added(page, "m1.w3", (6, 4), mates) == dict(page, **{"m1.w3": (0, 6, 6, 4)})
    # a tile made wider is held, and the map is a tile as any other: it goes under it
    assert grid.sized(page, "m1.w2", 9, 4) == dict(page, **{"m1.w2": (3, 2, 9, 4), MAP: (6, 6, 6, 16)})


def test_a_head_takes_the_rows_it_is_given_and_never_fewer_than_its_least():
    panels = [("m1", [("m1.w1", "stat")]), ("m2", [])]
    page = grid.arranged(panels, False, (), {"head:m1": (1, 5), "head:m2": (9, 1)})
    assert page == {"head:m1": (0, 0, 12, 5), "m1.w1": (0, 5, 3, 4), "head:m2": (0, 9, 12, 2)}


def test_a_new_tile_of_a_panel_with_no_tile_goes_under_everything():
    items = {"head:m1": (0, 0, 12, 2), "m1.w1": (0, 2, 3, 4)}
    assert grid.added(items, "m9.w1", (4, 8), ["head:m9"]) == dict(items, **{"m9.w1": (0, 6, 4, 8)})
    assert grid.added({}, "m9.w1", (40, 500)) == {"m9.w1": (0, 0, 12, grid.MOST_HIGH)}
    again = grid.added(items, "m1.w1", (3, 4), ["head:m1"])  # made again: as a new one
    assert again == {"head:m1": (0, 0, 12, 2), "m1.w1": (0, 2, 3, 4)}


# --- the page with nothing set -----------------------------------------------------------------------------------

def test_with_nothing_set_each_panel_is_under_the_one_before_its_head_first():
    assert grid.arranged(PANELS) == {
        "head:m1": (0, 0, 12, 2), "m1.w2": (0, 2, 3, 4), "m1.w3": (3, 2, 3, 12), "m1.w1": (6, 2, 6, 12),
        "head:m2": (0, 14, 12, 2), "m2.w1": (0, 16, 6, 12)}


def test_the_widgets_of_a_panel_come_as_the_zones_ordered_them():
    page = grid.arranged(PANELS)
    assert [name for name in grid.reading(page) if name.startswith("m1.")] == ["m1.w2", "m1.w3", "m1.w1"]
    charts = [("m1", [("a", "chart"), ("b", "chart")])]
    assert grid.reading(grid.arranged(charts)) == ["head:m1", "a", "b"]
    assert grid.reading(grid.arranged(charts, order=["b", "a"])) == ["head:m1", "b", "a"]


def test_the_map_is_at_the_top_right_and_the_heads_as_wide_as_what_is_left():
    assert grid.arranged(PANELS, with_map=True) == {
        MAP: (6, 0, 6, 26), "head:m1": (0, 0, 6, 2), "m1.w2": (0, 2, 3, 4), "m1.w3": (3, 2, 3, 12),
        "m1.w1": (0, 14, 6, 12), "head:m2": (0, 26, 12, 2), "m2.w1": (0, 28, 6, 12)}
    assert grid.arranged([], with_map=True) == {MAP: (6, 0, 6, 16)}
    assert grid.arranged([]) == {}


SHORT = [("m1", [("m1.w1", "pick")]), ("m2", [("m2.w1", "stat"), ("m2.w2", "pick")]), ("m3", [("m3.w1", "chart")])]


def test_panels_whose_widgets_make_one_row_stand_side_by_side():
    """A panel of one drop-down list left the rest of its row empty (audit of 23/12/2026, D4)."""
    # Their heads share what their widgets leave, the last one ends at the edge of the page; the third panel does not
    # fit beside them
    assert grid.arranged(SHORT) == {
        "head:m1": (0, 0, 4, 2), "m1.w1": (0, 2, 3, 4), "head:m2": (4, 0, 8, 2), "m2.w1": (4, 2, 3, 4),
        "m2.w2": (7, 2, 3, 4), "head:m3": (0, 6, 12, 2), "m3.w1": (0, 8, 6, 12)}


def test_a_panel_with_no_widget_or_more_than_a_row_of_them_has_its_row_for_itself():
    for rows in ([], [("m0.w1", "chart"), ("m0.w2", "chart"), ("m0.w3", "stat")]):
        page = grid.arranged([("m0", rows), SHORT[0], SHORT[2]])
        assert page["head:m0"][:3] == (0, 0, 12), rows
    three = grid.arranged([(panel, [(panel + ".w", "pick")]) for panel in ("a", "b", "c", "d", "e")])
    assert [three["head:" + panel][:3] for panel in "abcde"] == [
        (0, 0, 3), (3, 0, 3), (6, 0, 3), (9, 0, 3), (0, 6, 12)]


def test_the_head_of_a_panel_that_takes_more_rows_moves_nothing_of_the_one_beside_it():
    at_rest, chosen = grid.arranged(SHORT), grid.arranged(SHORT, sizes={"head:m1": (3, 5)})
    assert chosen["head:m1"][3] == 5 and chosen["m1.w1"][1] == 5
    assert all(chosen[name] == at_rest[name] for name in ("head:m2", "m2.w1", "m2.w2"))


def test_panels_side_by_side_start_under_the_whole_of_those_before_never_beside_a_widget_of_them():
    panels = [("c", [("c.w", "pick")]), ("d", [("d.w", "pick")])]
    for before in ([("a", [("a.w", "pick")]), ("b", [("b.w1", "results"), ("b.w2", "values")])],  # one low, one high
                   [("a", [("a.w1", "values"), ("a.w2", "results"), ("a.w3", "stat"), ("a.w4", "chart")])]):
        page = grid.arranged(before + panels)
        foot = max(y + high for name, (_x, y, _wide, high) in page.items() if not name.endswith(("c", "d", "c.w", "d.w")))
        assert page["head:c"][1] == page["head:d"][1] == foot and grid.settled(page) == page
        assert grid.by_panel(page)[-4:] == ["head:c", "c.w", "head:d", "d.w"]


def test_beside_the_map_the_widgets_of_a_panel_stay_under_its_head_then_take_the_whole_width_under_it():
    """« Open » stood alone under the map, away from its panel (audit of 23/12/2026, D4)."""
    sizes = {"n1": (2, 5), "n2": (2, 5), "q": (3, 7), "l": (3, 7), "open": (3, 5), "types": (6, 11)}
    rows = [("n1", "stat"), ("n2", "stat"), ("q", "pick"), ("l", "pick"), ("open", "pick"), ("types", "chart")]
    page = grid.arranged([("m1", rows)], True, (), sizes)
    assert page["open"] == (0, 14, 3, 5)
    assert page["types"] == (0, 19, 6, 11) and page[MAP] == (6, 0, 6, 19)  # the map ends with the tiles before
    page = grid.arranged([("m1", rows + [("more", "chart"), ("last", "chart")])], True, (), dict(sizes, more=(6, 11)))
    assert page["more"] == (6, 19, 6, 11) and page["last"][0] == 0  # under the map, the whole width
    # A map as high as MOST_MAP at most
    tall = grid.arranged([("m1", [("a", "chart"), ("b", "chart"), ("c", "chart")])], True, (),
                         {"a": (6, 10), "b": (6, 40)})
    assert tall[MAP][3] == grid.MOST_MAP


def test_beside_the_map_two_short_panels_stand_side_by_side_too():
    page = grid.arranged(SHORT[:1] + [("m2", [("m2.w1", "pick")])], True)
    assert page == {MAP: (6, 0, 6, 16), "head:m1": (0, 0, 3, 2), "m1.w1": (0, 2, 3, 4), "head:m2": (3, 0, 3, 2),
                    "m2.w1": (3, 2, 3, 4)}


def test_the_page_is_read_panel_by_panel_the_map_with_the_first():
    page = grid.arranged(SHORT[:1] + [("m2", [("m2.w1", "pick")])], True)
    assert grid.by_panel(page) == ["head:m1", MAP, "m1.w1", "head:m2", "m2.w1"]
    assert grid.reading(page) == ["head:m1", "head:m2", MAP, "m1.w1", "m2.w1"]
    assert grid.by_panel({"a": (0, 0, 3, 2), "head:m1": (0, 2, 12, 2), "b": (0, 4, 3, 2)}) == ["a", "head:m1", "b"]
    assert grid.by_panel({}) == []


def test_in_a_narrow_window_panels_side_by_side_come_one_under_the_other():
    page = grid.arranged(SHORT)
    for columns in (6, 1):
        narrow = grid.flowed(page, columns)
        assert grid.reading(narrow) == ["head:m1", "m1.w1", "head:m2", "m2.w1", "m2.w2", "head:m3", "m3.w1"]
        assert all(narrow["head:m%d" % number][2] == columns for number in (1, 2, 3))
    # Two figures beside each other: never one column of six each
    assert grid.flowed({"a": (0, 0, 2, 4), "b": (2, 0, 2, 4)}, 6) == {"a": (0, 0, 2, 4), "b": (2, 0, 2, 4)}


PAIRS = [(panel, [(panel + ".w", "values"), (panel + ".x", "values")]) for panel in "abcdef"]


def _of_heads(page, panels):
    return {panel: page[grid.head_of(panel)][::2] for panel, _rows in panels}  # their column and their width


@pytest.mark.parametrize("panel", "abcdef")
def test_a_band_that_shows_and_a_list_that_grows_leave_every_panel_beside_the_one_it_was_beside(panel):
    """Review of the lot: with a criterion of the first panel applied, those under it went one under the other, the
    page half as high again."""
    at_rest = grid.arranged(PAIRS)
    assert _of_heads(at_rest, PAIRS) == {"a": (0, 6), "b": (6, 6), "c": (0, 6), "d": (6, 6), "e": (0, 6), "f": (6, 6)}
    for more in ({"head:" + panel: (3, 5)}, {panel + ".w": (3, 15)}, {panel + ".x": (3, 4)}):
        page = grid.arranged(PAIRS, sizes=more)
        assert _of_heads(page, PAIRS) == _of_heads(at_rest, PAIRS), more
        assert grid.settled(page) == page and grid.rows_of(page) <= grid.rows_of(at_rest) + 3
        column = page["head:" + panel][0]
        assert {name: cell for name, cell in page.items() if cell[0] < 6 and column == 6 or cell[0] >= 6 > column} == {
            name: cell for name, cell in at_rest.items() if cell[0] < 6 and column == 6 or cell[0] >= 6 > column}


def test_the_list_above_a_panel_is_made_to_end_with_its_own_never_a_figure():
    two = [("c", [("c.w", "pick")]), ("d", [("d.w", "pick")])]
    page = grid.arranged([("a", [("a.w1", "values"), ("a.w2", "values"), ("a.w3", "chart")])] + two,
                         sizes={"a.w1": (3, 5), "a.w2": (3, 6), "a.w3": (6, 14)})
    assert page["a.w1"] == (0, 2, 3, 5) and page["a.w2"] == (3, 2, 3, 14) and page["a.w3"] == (6, 2, 6, 14)
    assert page["head:c"] == (0, 16, 6, 2) and page["head:d"] == (6, 16, 6, 2)
    # Two figures beside a chart: made as high as it, they would be two empty tiles
    page = grid.arranged([("a", [("a.w1", "stat"), ("a.w2", "stat"), ("a.w3", "chart")])] + two)
    assert page["a.w1"][3] == page["a.w2"][3] == 4 and page["head:c"][2] != 6
    # A list folded by the user stays folded
    page = grid.arranged([("a", [("a.w1", "values"), ("a.w2", "chart")])] + two, sizes={"a.w1": (3, 2)})
    assert page["a.w1"][3] == 2


@pytest.mark.parametrize("who", ["a.1", "a.2", "a.3"])
def test_a_line_more_under_a_figure_or_a_list_leaves_the_panels_under_it_side_by_side(who):
    """Second review of the lot: « selected / total » under a figure, an error under a drop-down list, and the two
    panels under them went one under the other: the page half as high again at each selection on the map."""
    panels = [("a", [("a.1", "stat"), ("a.2", "period"), ("a.3", "pick")]), ("b", [("b.w", "chart")]),
              ("c", [("c.w", "values")])]
    at_rest = grid.arranged(panels)
    assert _of_heads(at_rest, panels) == {"a": (0, 12), "b": (0, 7), "c": (7, 5)}
    for more in (1, 2, 5):
        page = grid.arranged(panels, sizes={who: (3, 4 + more)})
        assert _of_heads(page, panels) == _of_heads(at_rest, panels)
        assert {page["a.%d" % number][3] for number in (1, 2, 3)} == {4 + more}  # a row ends on one line
        assert page["head:b"][1] == page["head:c"][1] == at_rest["head:b"][1] + more
    # One folded by the user stays folded; those of a row above the last keep their height
    page = grid.arranged(panels[:1], sizes={"a.1": (3, 6), "a.3": (3, 2)})
    assert (page["a.1"][3], page["a.2"][3], page["a.3"][3]) == (6, 6, 2)
    five = [("a", [("a.%d" % number, "pick") for number in range(5)])]
    page = grid.arranged(five, sizes={"a.2": (3, 5)})
    assert page["a.4"][1] > 0 and page["a.1"][3] == page["a.3"][3] == 4


def test_a_list_is_never_made_to_end_with_the_panel_beside_its_own():
    """Second review of the lot: three values made as high as the long record of the panel beside, nearly empty."""
    panels = [("a", [("a.v", "values")]), ("b", [("b.p", "pick"), ("b.r", "record")]), ("c", [("c.w", "record")]),
              ("d", [("d.w", "pick")])]
    page = grid.arranged(panels, sizes={"a.v": (3, 5), "b.r": (4, 20)})
    assert page["a.v"][3] == 5 and page["b.r"][3] == 20
    # Whichever of the two panels above is the lowest, those under them stand at the same place
    other = grid.arranged(panels, sizes={"a.v": (3, 20), "b.r": (4, 5)})
    assert _of_heads(page, panels) == _of_heads(other, panels)


# A panel of the bench of 25/12/2026: two figures, two drop-down lists, a yes or no, a chart.
PLACES = ("p", [("p.f1", "stat"), ("p.f2", "stat"), ("p.q", "pick"), ("p.l", "pick"), ("p.o", "values"),
                ("p.t", "chart")])
PLACES_ROWS = {"p.f1": 5, "p.f2": 5, "p.q": 7, "p.l": 7, "p.o": 5, "p.t": 11}


def _places(figure, **rows):
    kinds_of = dict(PLACES[1])
    return {name: (figure if kind == "stat" else grid.size_of(kind)[0],
                   rows.get(name[2:], PLACES_ROWS[name])) for name, kind in kinds_of.items()}


@pytest.mark.parametrize("figure", (2, 3))
def test_a_chart_goes_to_the_left_rather_than_a_step_lower_than_the_short_list_beside_it(figure):
    """Seen on 25/12/2026: « Type » started two rows under « Ouvert », at its right, and half the page was empty under
    « Ouvert »."""
    page = grid.arranged([PLACES], sizes=_places(figure))
    assert sound(page) and list(page) == [grid.head_of("p"), *(name for name, _kind in PLACES[1])]
    low, chart = page["p.o"], page["p.t"]
    assert low[0] == 0 and chart[0] == 0 and chart[1] == low[1] + low[3]
    assert [name for name in grid.reading(page) if name in ("p.o", "p.t")] == ["p.o", "p.t"]
    asked = {name: size[1] for name, size in _places(figure).items()}
    narrow = grid.flowed(page, 6, list(page), asked)
    assert sound(narrow, 6) and narrow["p.t"][0] == 0
    kept = grid.flowed(page, 6)  # a page the user set: each tile where it always landed
    assert sound(kept, 6) and kept["p.t"][0] == kept["p.o"][0] > 0


def _sized(rows):
    """``[(widget, kind)]`` and the sizes of a panel whose ``rows`` are ``(widget, kind, rows high)``."""
    return [row[:2] for row in rows], {name: (grid.size_of(kind)[0], high) for name, kind, high in rows}


def test_the_panels_under_a_chart_put_at_the_left_keep_their_columns():
    """The chart at the left costs one row, and the two heads under it would no longer stand side by side the same."""
    first, sizes = _sized([("p.a", "record", 6), ("p.b", "chart", 11), ("p.c", "range", 8)])
    under = [(name, [(f"{name}.w", "record")]) for name in ("q", "r")]
    sizes.update({"q.w": (4, 4), "r.w": (4, 4)})
    page = grid.arranged([("p", first), *under], sizes=sizes)
    assert sound(page) and [page[grid.head_of(name)][0::2] for name in ("q", "r")] == [(0, 6), (6, 6)]
    assert page["p.b"][0] == 3  # it stays


def test_a_tile_stays_where_the_next_one_fills_the_hole_at_its_left():
    rows, sizes = _sized([("p.a", "results", 12), ("p.b", "summary", 8), ("p.c", "record", 10), ("p.d", "record", 6)])
    page = grid.arranged([("p", rows)], sizes=sizes)
    assert page["p.c"][:2] == (6, page["p.b"][1] + 8) and page["p.d"][:2] == (0, page["p.a"][1] + 12)


def _same(count, rows):
    """``count`` panels that hold the same ``rows`` (``_sized``)."""
    held, one = _sized(rows)
    panels = [(f"p{number}", [(f"p{number}{name[1:]}", kind) for name, kind in held]) for number in range(count)]
    return panels, {f"p{number}{name[1:]}": size for number in range(count) for name, size in one.items()}


@pytest.mark.parametrize("rows, chart", (
    ([("p.a", "record", 6), ("p.b", "chart", 11), ("p.c", "range", 8)], "b"),
    ([(name, kind, PLACES_ROWS[name]) for name, kind in PLACES[1]], "t"),
))
def test_two_panels_that_hold_the_same_are_laid_out_the_same_however_many_there_are(rows, chart):
    """Review of 25/12/2026: the rows a chart at the left costs were counted for the whole page. The first panel had
    its chart at the left, those after it kept their hole, and a third one gave it back to the two others in a narrow
    window."""
    seen = set()
    for count in range(1, 7):
        panels, sizes = _same(count, rows)
        page = grid.arranged(panels, sizes=sizes)
        narrow = grid.flowed(page, grid.HALF, list(page), {name: size[1] for name, size in sizes.items()})
        assert sound(page) and sound(narrow, grid.HALF)
        for shown in (page, narrow):
            places = [[(cell[0], cell[1] - shown[grid.head_of(f"p{number}")][1], *cell[2:])
                       for name, cell in shown.items() if name.startswith(f"p{number}.")] for number in range(count)]
            assert all(place == places[0] for place in places)
            seen.add((shown is page, str(places[0])))
        assert page[f"p{count - 1}.{chart}"][0] == narrow[f"p{count - 1}.{chart}"][0] == 0
    assert len(seen) == 2  # one way at twelve columns, one at six


def test_a_panel_grows_by_a_few_rows_at_the_most_for_a_tile_at_the_left():
    rows = [("p.a", "record", 6), ("p.b", "chart", 11), ("p.c", "range", 8)]
    panels, sizes = _same(4, rows)
    page = grid.arranged(panels, sizes=sizes)
    feet = [max(page[name][1] + page[name][3] for name, _kind in held) for _panel, held in panels]
    tops = [page[grid.head_of(panel)][1] for panel, _held in panels]
    assert tops[1:] == feet[:-1]
    kept = grid.arranged([("p", [("p.a", "record"), ("p.b", "chart"), ("p.c", "range")]), ("q", [("q.w", "record")]),
                          ("r", [("r.w", "record")])],
                         sizes={"p.a": sizes["p0.a"], "p.b": sizes["p0.b"], "p.c": sizes["p0.c"], "q.w": (4, 4),
                                "r.w": (4, 4)})  # its chart stays, for the two panels under it
    stayed = max(kept[name][1] + kept[name][3] for name in ("p.a", "p.b", "p.c"))
    assert kept["p.b"][0] > 0 and 0 < feet[0] - stayed <= grid.LOW


def test_a_page_does_not_grow_for_a_tile_at_the_left():
    """Review of 25/12/2026: what is higher at the right of the tile moved is not come back to, and the two lists after
    it, side by side, went one under the other: 16 rows more, the right half of the page empty."""
    kinds_of = dict([("p.a", "results"), ("p.b", "record"), ("p.c", "values"), ("p.d", "results"), ("p.e", "results")])
    rows = {"p.a": 12, "p.b": 14, "p.c": 16, "p.d": 12, "p.e": 12}
    sizes = {name: (grid.size_of(kind)[0], rows[name]) for name, kind in kinds_of.items()}
    page = grid.arranged([("p", list(kinds_of.items()))], sizes=sizes)
    assert sound(page) and page["p.d"][1] == page["p.e"][1]
    narrow = [grid.flowed(page, 6, list(page), rows_given) for rows_given in (None, rows)]
    assert grid.rows_of(narrow[1]) - grid.rows_of(narrow[0]) <= grid.LOW


def test_beside_the_map_a_tile_goes_under_the_one_at_its_left_when_the_next_head_stays_as_wide():
    """Second review of 25/12/2026: under the map either way, the next head took the whole width in both cases, and the
    hole stayed because the two were told apart."""
    panels = [("p", [("p.a", "record"), ("p.b", "record")]), ("q", [("q.w", "values")])]
    page = grid.arranged(panels, True, sizes={"p.a": (6, 12), "p.b": (3, 16)})
    narrow = grid.flowed(page, 6, list(page), {"p.a": 12, "p.b": 16, MAP: 12})
    assert sound(narrow, 6) and narrow["p.b"][:2] == (0, 14)  # not (3, 12), under the map
    assert narrow["head:q"] == (0, 30, 6, 2)


def test_a_tile_beside_another_stays_where_it_costs_more_to_move_it():
    # A list nearly as high as the chart: no hole to speak of
    assert grid.arranged([PLACES], sizes=_places(2, o=9))["p.t"][0] == 3
    # A row of its own: a figure and a chart that start together are read together
    beside = grid.arranged([("m", [("m.f", "stat"), ("m.t", "chart")])])
    assert beside["m.f"][1] == beside["m.t"][1] and beside["m.t"][0] == grid.size_of("stat")[0]
    # The next tile stands at its right, on its row: the row is full, the page shorter
    rows = [*PLACES[1][:-1], ("p.r", "values"), ("p.last", "values")]
    page = grid.arranged([("p", rows)], sizes={**_places(2), "p.r": (6, 11), "p.last": (3, 4)})
    assert page["p.r"][0] == 3 and page["p.last"][:2] == (9, page["p.r"][1])


def test_a_tile_goes_under_the_one_at_its_left_for_a_hole_to_speak_of_and_a_few_rows():
    """The tile at the left, three columns wide, ends on row 8; the one at its right would start on row 2."""
    def under(high, floor=8, row=2):
        return grid._under_step([floor] * 3 + [row] * 9, [0] * 12, (0, 0), (row, 3), (6, high), 0)
    assert under(11, floor=6) == (6, 0)  # nine rows of hole, four rows lower
    assert under(8, floor=6) is None and under(9, floor=6) == (6, 0)  # four rows of hole are left
    assert under(11, floor=7) is None  # five rows lower


def test_a_chart_put_at_the_left_never_parts_the_panels_that_stood_side_by_side_under_it():
    """Moved to the left, « Type » leaves the drop-down lists above the right half of the page: no head stands under
    one of those beside a panel that goes on."""
    under = [("a", [("a.v", "values"), ("a.w", "values")]), ("b", [("b.v", "values"), ("b.w", "values")])]
    sizes = _places(2)
    page = grid.arranged([PLACES, *under], sizes=sizes)
    heads = [page[grid.head_of(panel)] for panel in ("a", "b")]
    assert sound(page) and heads[0][1] == heads[1][1] and [head[0] for head in heads] == [0, 6]
    alone = grid.arranged([PLACES, ("a", PLACES[1])], sizes=sizes)
    assert alone["p.t"][0] == 0  # nobody beside anybody: it goes to the left


@pytest.mark.parametrize("seed", range(40))
def test_who_stands_beside_whom_is_never_by_the_height_of_a_tile(seed):
    rng = random.Random(seed)
    names = ["stat", "pick", "period", "values", "range", "chart", "spatial", "record"]
    panels = []
    for number in range(rng.randrange(2, 7)):
        rows = [("m%d.w%d" % (number, row), rng.choice(names)) for row in range(rng.randrange(1, 4))]
        while sum(grid.size_of(kind)[0] for _name, kind in rows) > grid.COLUMNS:
            rows.pop()
        panels.append(("m%d" % number, rows))
    pages = []
    for _ in range(6):
        sizes = {name: (grid.size_of(kind)[0], rng.randrange(3, 20)) for _panel, rows in panels for name, kind in rows}
        sizes.update({grid.head_of(panel): (3, rng.randrange(2, 7)) for panel, _rows in panels})
        page = grid.arranged(panels, sizes=sizes)
        assert sound(page) and grid.settled(page) == page
        for panel, rows in panels:  # none past the foot of its own panel
            foot = max(page[name][1] + max(sizes[name][1], 0) for name, _kind in rows)
            assert all(page[name][1] + page[name][3] <= foot for name, _kind in rows)
        pages.append(_of_heads(page, panels))
    assert all(page == pages[0] for page in pages)


def test_in_six_columns_the_width_of_a_head_never_comes_from_its_height():
    """Review of the lot, blocking: a head with another beside it by its height took its row, was lower there, was no
    longer beside it, was narrow again: the page was laid out again and again, 342 times a second."""
    panels = [("a", [("a.w", "stat")]), ("b", [("b.w", "pick")]), ("c", [("c.w", "pick"), ("c.x", "pick")])]
    for with_map in (False, True):
        for columns in (6, 1):
            for who in "abc":
                wide = set()
                for rows in range(2, 9):
                    sizes = {grid.head_of(who): (3, rows)}
                    page = grid.arranged(panels, with_map, sizes=sizes)
                    narrow = grid.flowed(page, columns, list(page), {name: size[1] for name, size in sizes.items()})
                    assert sound(narrow, columns) and list(narrow) == list(page)
                    wide.add(narrow[grid.head_of(who)][2])
                assert len(wide) == 1 and (with_map or wide == {columns})


def test_in_six_columns_the_map_stays_at_the_top_right_as_high_as_it_asks():
    page = grid.arranged(SHORT, True, sizes={"m3.w1": (6, 30)})
    asked = {MAP: grid.size_of(MAP)[1]}
    narrow = grid.flowed(page, 6, list(page), asked)
    assert narrow[MAP] == (3, 0, 3, 16) and narrow["head:m1"] == (0, 0, 3, 2)
    one = grid.flowed(page, 1, list(page), asked)
    assert one[MAP] == (0, 2, 1, 16) and one["head:m1"] == (0, 0, 1, 2)  # after the name of the first panel
    # A map the user put elsewhere goes where the page is read
    kept = {"head:m1": (0, 0, 12, 2), "m1.w1": (0, 2, 6, 6), MAP: (6, 2, 6, 20)}
    assert grid.flowed(kept, 6) == {"head:m1": (0, 0, 6, 2), "m1.w1": (0, 2, 3, 6), MAP: (3, 2, 3, 20)}


def test_the_map_ends_with_the_panels_beside_it_whatever_comes_next():
    beside = [("m1", [("a", "values"), ("b", "values")])]
    sizes = {"a": (3, 12), "b": (3, 20)}
    for after in ([], [("m2", [("c", "chart"), ("d", "results")])], [("m2", [("c", "pick")]), ("m3", [("d", "pick")])]):
        page = grid.arranged(beside + after, True, sizes=sizes)
        assert page[MAP] == (6, 0, 6, 22), after
        assert grid.settled(page) == page


def test_a_widget_is_read_with_its_own_panel_when_its_head_is_narrower_than_what_it_heads():
    page = {"head:z": (0, 0, 12, 2), "z.w": (0, 2, 3, 4), "head:a": (0, 6, 3, 2), "a.w": (0, 8, 3, 4),
            "a.x": (3, 8, 3, 4), "head:b": (6, 6, 6, 2), "b.w": (6, 8, 3, 4)}
    owners = {"z.w": "z", "a.w": "a", "a.x": "a", "b.w": "b"}
    assert grid.by_panel(page, owners) == ["head:z", "z.w", "head:a", "a.w", "a.x", "head:b", "b.w"]
    # Put by the user under the head of another panel: read there
    page["a.x"] = (9, 8, 3, 4)
    assert grid.by_panel(page, owners)[-3:] == ["head:b", "b.w", "a.x"]


def test_a_figure_beside_others_takes_two_columns_only_where_they_show_it_whole():
    assert grid.figure_columns(grid.FIGURES_FROM) == grid.FIGURE_BESIDE == 2
    assert grid.figure_columns(grid.FIGURES_FROM - 1) == grid.size_of("stat")[0] == 3
    assert grid.pitch(grid.FIGURES_FROM) * 2 - grid.GAP >= 220


def test_a_size_given_replaces_that_of_the_kind():
    page = grid.arranged(PANELS, sizes={"m1.w1": (12, 8), "m2.w1": (99, 999)})
    assert page["m1.w1"] == (0, 14, 12, 8)
    assert page["head:m2"] == (0, 22, 12, 2)
    assert page["m2.w1"] == (0, 24, 12, grid.MOST_HIGH)


@pytest.mark.parametrize("seed", range(25))
def test_the_page_with_nothing_set_is_sound_and_holds_every_widget(seed):
    rng = random.Random(seed)
    names = sorted(kinds.names()) + ["unknown", None]
    panels = [("m%d" % panel, [("m%d.w%d" % (panel, row), rng.choice(names)) for row in range(rng.randrange(0, 13))])
              for panel in range(rng.randrange(1, 7))]
    with_map = rng.random() < 0.5
    page = grid.arranged(panels, with_map)
    widgets = [widget for _panel, rows in panels for widget, _kind in rows]
    assert sorted(page) == sorted(widgets + ["head:" + panel for panel, _rows in panels] + ([MAP] if with_map else []))
    assert sound(page)
    assert grid.settled(page) == page
    order = rng.sample(widgets, len(widgets))[:rng.randrange(0, len(widgets) + 1)] + [{}, 3, None]
    given = {widget: (rng.randrange(-2, 30), rng.randrange(-2, 130)) for widget in widgets if rng.random() < 0.3}
    for columns, ordered, sizes in ((12, (), None), (12, order, given), (6, order, None), (1, (), given),
                                    (5, order, given), (24, order, given)):
        page = grid.arranged(panels, with_map, ordered, sizes, columns)
        names_only = [name for name in ordered if isinstance(name, str)]  # what is no name is left out of the order
        read = [name for panel, rows in panels
                for name in ["head:" + panel] + [widget for widget, _zone in panels_window.half_rows(rows, names_only)]]
        assert [name for name in page if name != MAP] == read  # in the order the page is read
        assert sound(page, columns)
        assert grid.settled(page, None, columns) == page
        for narrow in (6, 1):
            if columns == 12:
                flowed = grid.flowed(page, narrow, list(page))
                assert [name for name in grid.reading(flowed) if name != MAP] == read
                assert sound(flowed, narrow) and [name for name in flowed if name != MAP] == read


# --- what the zones give -----------------------------------------------------------------------------------------

def test_a_tile_of_the_zones_gives_its_span_and_its_height():
    adjustments = {"tiles": {"m1.w1": {"span": 2, "height": 240}, "m2.w1": {"span": 4}, "gone": {"span": 3}}}
    assert grid.zone_sizes(adjustments, {"m1.w1": "chart", "m2.w1": "results", "m1.w2": "stat"}) == {
        "m1.w1": (6, 11), "m2.w1": (12, 12)}
    assert grid.zone_sizes({"tiles": {"a": {"height": 48}}}, {"a": "chart"}) == {"a": (6, 6)}  # never under the least
    assert grid.zone_sizes({"tiles": {"a": {"span": True, "height": "240"}}}, {"a": "chart"}) == {"a": (6, 12)}
    assert grid.zone_sizes({"tiles": {"a": 3}}, {"a": "chart"}) == {}
    assert grid.zone_sizes({"tiles": [1]}, {"a": "chart"}) == {}
    assert grid.zone_sizes({}, {"a": "chart"}) == {}
    assert grid.ZONE_COLUMN * panels_window.MOST_TILES == grid.COLUMNS


def test_a_project_that_kept_zones_finds_its_order_and_its_sizes():
    panels = [("m1", [("a", "chart"), ("b", "chart")])]
    adjustments = panels_window.clean_adjustments({"order": ["b", "a"], "tiles": {"b": {"span": 4}},
                                                   "widths": {"module_m1": 900}, "blocks": ["map", "module_m1"]})
    assert grid.from_zones(panels, adjustments) == {
        "head:m1": (0, 0, 12, 2), "b": (0, 2, 12, 12), "a": (0, 14, 6, 12)}
    assert grid.from_zones(panels, {}) == grid.arranged(panels)
    assert grid.from_zones(panels, {"order": "ba"}, True) == grid.arranged(panels, True)
    for wrong in (None, [], "zones", {"order": [{}, 3, None, ["a"]], "tiles": None}):
        assert grid.from_zones(panels, wrong) == grid.arranged(panels)
        assert grid.zone_sizes(wrong, {"a": "chart"}) == {}


# --- a narrow window ---------------------------------------------------------------------------------------------

def test_in_one_column_the_tiles_follow_each_other_as_the_page_is_read():
    page = grid.arranged(PANELS)
    assert grid.flowed(page, 1) == {
        "head:m1": (0, 0, 1, 2), "m1.w2": (0, 2, 1, 4), "m1.w3": (0, 6, 1, 12), "m1.w1": (0, 18, 1, 12),
        "head:m2": (0, 30, 1, 2), "m2.w1": (0, 32, 1, 12)}


def test_in_six_columns_a_tile_keeps_its_share_of_the_page():
    page = grid.arranged(PANELS)
    narrow = grid.flowed(page, 6)
    assert {name: cell[2] for name, cell in narrow.items()} == {
        "head:m1": 6, "m1.w2": 2, "m1.w3": 2, "m1.w1": 3, "head:m2": 6, "m2.w1": 3}
    assert {name: cell[3] for name, cell in narrow.items()} == {name: cell[3] for name, cell in page.items()}
    assert grid.reading(narrow) == grid.reading(page)
    assert sound(narrow, 6)


def test_a_page_of_twelve_columns_is_shown_as_it_is():
    page = grid.arranged(PANELS, with_map=True)
    assert grid.shown(page, 12) == page
    assert grid.shown(page, 6) == grid.flowed(page, 6)
    assert sound(grid.shown(page, 1), 1)


# --- what a project keeps ----------------------------------------------------------------------------------------

def test_a_widget_moved_to_another_panel_keeps_its_tile():
    items = {"m1.w1": (0, 0, 3, 4), "m2.w1": (3, 0, 3, 4)}
    assert grid.renamed(items, "m1.w1", "m2.w2") == {"m2.w2": (0, 0, 3, 4), "m2.w1": (3, 0, 3, 4)}
    assert grid.renamed(items, "m1.w1", "m2.w1") == items  # the name is taken
    assert grid.renamed(items, "m9.w9", "m2.w2") == items
    assert grid.renamed(items, "m1.w1", "m1.w1") == items


def test_the_tiles_of_what_is_gone_go_and_those_under_them_come_up():
    items = {"a": (0, 0, 12, 2), "b": (0, 2, 12, 4), "c": (0, 6, 12, 2)}
    assert grid.pruned(items, ["a", "c", "z"]) == {"a": (0, 0, 12, 2), "c": (0, 2, 12, 2)}
    assert grid.pruned(items, []) == {}


def test_the_head_of_a_panel_is_named_after_it():
    assert grid.head_of("m1") == "head:m1"
    assert grid.panel_of("head:m1") == "m1"
    assert grid.panel_of("m1.w1") == grid.panel_of("head:") == grid.panel_of(MAP) == ""


def test_what_is_read_from_a_project_is_well_formed_and_no_tile_is_on_another():
    value = {"columns": 12, "items": {
        "a": [0, 0, 6, 4], "b": [3, 2, 6, 4], "far": [0, 999999, 2, 2], "wide": [8, 0, 40, 2],
        "short": [0, 0, 6], "left": [-1, 0, 2, 2], "flag": [True, 0, 2, 2], "": [0, 0, 1, 1], "text": "0,0,1,1",
        "huge": [0, 10 ** 9, 2, 2], "flat": [0, 0, 2, 0], "out": [12, 0, 2, 2], "real": [0.0, 0, 2, 2]}}
    assert grid.read(value) == {"a": (0, 0, 6, 4), "wide": (8, 0, 4, 2), "b": (3, 4, 6, 4), "far": (0, 4, 2, 2)}
    for wrong in (None, [], "grid", {}, {"items": []}, {"columns": "12", "items": {"a": [0, 0, 1, 1]}},
                  {"columns": 0, "items": {"a": [0, 0, 1, 1]}}, {"columns": True, "items": {"a": [0, 0, 1, 1]}},
                  {"columns": 49, "items": {"a": [0, 0, 1, 1]}}):
        assert grid.read(wrong) == {}
    assert grid.read({"items": {"a": (0, 0, 3, 4)}}) == {"a": (0, 0, 3, 4)}  # no count of columns: twelve


def test_a_long_page_is_read_again_as_it_was():
    page = {"t%02d" % index: (0, 100 * index, 6, 100) for index in range(41)}
    page.update({"b": (0, 4100, 6, 10), "a": (0, 4110, 6, 10)})
    assert grid.settled(page) == page
    assert grid.read(grid.written(page)) == page
    assert grid.clean(grid.written(page)) == grid.written(page)


def test_no_more_tiles_are_read_than_a_window_may_hold():
    many = {"columns": 12, "items": {"t%05d" % index: [index % 12, index, 1, 1] for index in range(3000)}}
    read = grid.read(many)
    assert len(read) == grid.MOST_ITEMS
    assert sound(read)


def test_a_huge_document_is_not_gone_through_to_its_end():
    taken = []

    class Huge(dict):
        def items(self):
            for index in range(10 ** 7):
                taken.append(index)
                yield "t%d" % index, [index % 12, index, 1, 1]

    assert len(grid.read({"items": Huge()})) == grid.MOST_ITEMS
    assert len(taken) <= grid.MOST_ITEMS + 1


def test_tiles_kept_for_another_count_of_columns_take_the_same_share():
    assert grid.read({"columns": 6, "items": {"a": [0, 0, 3, 4], "b": [3, 0, 3, 4]}}) == {
        "a": (0, 0, 6, 4), "b": (6, 0, 6, 4)}
    assert grid.read({"columns": 24, "items": {"a": [0, 0, 5, 4], "b": [18, 0, 6, 4]}}) == {
        "a": (0, 0, 3, 4), "b": (9, 0, 3, 4)}


def test_what_a_project_keeps_is_read_again_as_it_was():
    page = grid.arranged(PANELS, with_map=True)
    kept = grid.written(page)
    assert kept["columns"] == 12
    assert list(kept["items"]) == sorted(page)
    assert kept["items"]["m1.w2"] == [0, 2, 3, 4]
    assert grid.read(json.loads(json.dumps(kept))) == page
    assert grid.clean(kept) == kept
    assert grid.written({}) == grid.clean({"columns": 12, "items": {}}) == grid.clean(None) == {}


# --- the sizes ---------------------------------------------------------------------------------------------------

def test_every_size_is_that_of_a_kind_of_widget_and_fits_the_page():
    assert all(kinds.get(name) is not None for name in grid.SIZES)
    for kind in (*kinds.names(), "unknown", None, MAP, grid.HEAD):
        wide, high = grid.size_of(kind)
        least_wide, least_high = grid.least_of(kind)
        assert 1 <= least_wide <= wide <= grid.COLUMNS
        assert 2 <= least_high <= high <= grid.MOST_HIGH
    assert grid.size_of("unknown") == grid.size_of(None) == grid.OTHER[0]
    assert grid.size_of(MAP) == (6, 16)
    assert grid.least_of(grid.HEAD) == (3, 2)


# --- whatever is done --------------------------------------------------------------------------------------------

def a_page(rng, count):
    return {"t%d" % index: (rng.randrange(-1, 14), rng.randrange(-1, 30), rng.randrange(0, 14), rng.randrange(0, 12))
            for index in range(count)}


def shuffled(rng, items):
    names = list(items)
    rng.shuffle(names)
    return {name: items[name] for name in names}


@pytest.mark.parametrize("seed", range(40))
def test_whatever_is_read_the_page_is_sound_and_settling_it_again_changes_nothing(seed):
    rng = random.Random(seed)
    raw = a_page(rng, rng.randrange(0, 30))
    page = grid.settled(raw)
    assert sorted(page) == sorted(raw)
    assert sound(page)
    assert grid.settled(page) == page
    assert grid.settled(shuffled(rng, raw)) == page  # whatever the order they are given in
    assert all(page[name][2:] == (max(1, min(raw[name][2], 12)), max(1, raw[name][3])) for name in raw)
    for columns in (6, 1):
        narrow = grid.settled(raw, None, columns)
        assert sorted(narrow) == sorted(raw) and sound(narrow, columns)
        assert grid.settled(narrow, None, columns) == narrow


@pytest.mark.parametrize("seed", range(40))
def test_whatever_is_moved_or_sized_no_tile_is_on_another_and_the_one_held_keeps_its_place(seed):
    rng = random.Random(1000 + seed)
    page = grid.settled(a_page(rng, rng.randrange(1, 25)))
    for _step in range(30):
        name = rng.choice(sorted(page))
        x, y, wide, high = page[name]
        if rng.random() < 0.5:
            column, row = rng.randrange(-2, 15), rng.randrange(-2, 60)
            after = grid.moved(page, name, column, row)
            assert after[name][2:] == (wide, high)
            assert after[name][0] == max(0, min(column, grid.COLUMNS - wide))
            assert grid.moved(shuffled(rng, page), name, column, row) == after
            if after[name][1] > max(0, row):  # lower than it was dropped: it was dropped on the lower half of a tile
                held = (after[name][0], max(0, row), wide, high)
                assert any(grid.overlap(held, cell) and cell[1] < held[1] and 2 * (held[1] - cell[1]) >= cell[3]
                           for other, cell in page.items() if other != name)
        else:
            asked = rng.randrange(0, 15), rng.randrange(0, 20)
            after = grid.sized(page, name, *asked)
            assert after[name][0] == x
            assert after[name][2:] == (max(1, min(asked[0], grid.COLUMNS - x)), max(1, asked[1]))
            assert after[name][1] <= y
            if after[name][2] >= wide:
                assert after[name][1] == y  # wider or as wide: its row too
        assert sorted(after) == sorted(page)
        assert sound(after)
        assert grid.settled(after) == after
        assert above(page, name) <= above(after, name)  # two other tiles one above the other stay so
        page = after


@pytest.mark.parametrize("seed", range(20))
def test_a_tile_given_its_corner_and_its_size_at_once_has_them_and_leaves_the_page_sound(seed):
    """What the agent asks of a tile (set_module, ``dashboard``): any of the four parts of its cell, the others kept."""
    rng = random.Random(5000 + seed)
    page = grid.settled(a_page(rng, rng.randrange(1, 25)))
    most = {"column": 11, "row": 60, "wide": 12, "high": 20}
    for _step in range(30):
        name = rng.choice(sorted(page))
        asked = {part: rng.randrange(1, most[part] + 1) for part in grid.CELL if rng.random() < 0.6}
        after = grid.put(page, name, asked)
        was, got = (dict(zip(grid.CELL, cells[name])) for cells in (page, after))
        cell = {**was, **asked}
        wide, high = cell["wide"], cell["high"]
        left = min(cell["column"], grid.COLUMNS - wide)  # wider than what is at its right: it goes to the left
        if (cell["column"] if "column" in asked else left) == was["column"] and cell["row"] == was["row"]:
            assert after == grid.sized(page, name, wide, high)  # its corner stays, as when its edge is dragged
        else:
            assert (got["wide"], got["high"], got["column"]) == (wide, high, left)
        assert sorted(after) == sorted(page) and sound(after) and grid.settled(after) == after
        assert grid.put(after, name, {}) == after and grid.put(after, "m9.w9", asked) == after
        page = after
    assert grid.put({"a": (0, 0, 6, 8)}, "a", {"wide": 1, "high": 1}, (4, 3)) == {"a": (0, 0, 4, 3)}
    assert grid.put({"a": (0, 0, 9, 4), "b": (9, 0, 3, 4)}, "b", {"wide": 9}) == {"b": (3, 0, 9, 4), "a": (0, 4, 9, 4)}


@pytest.mark.parametrize("seed", range(20))
def test_in_a_narrow_page_too_a_tile_moved_or_sized_leaves_it_sound(seed):
    rng = random.Random(3000 + seed)
    columns = rng.choice((1, 6))
    page = grid.settled(a_page(rng, rng.randrange(1, 20)), None, columns)
    for _step in range(20):
        name = rng.choice(sorted(page))
        x, y, wide, high = page[name]
        if rng.random() < 0.4:
            after = grid.moved(page, name, rng.randrange(-2, 9), rng.randrange(-2, 60), columns)
            assert after[name][2:] == (wide, high)
        elif rng.random() < 0.5:
            after = grid.sized(page, name, rng.randrange(0, 9), rng.randrange(0, 20), (1, 1), columns)
            assert after[name][0] == x and after[name][1] <= y
            assert after[name][1] == y or after[name][2] < wide  # as wide or wider: its row too
        else:
            after = grid.stepped(page, name, rng.choice((-1, 0, 1)), rng.choice((-1, 0, 1)), columns)
        assert sorted(after) == sorted(page)
        assert sound(after, columns)
        assert above(page, name) <= above(after, name)
        page = after


@pytest.mark.parametrize("seed", range(20))
def test_whatever_is_added_or_flowed_the_page_is_sound(seed):
    rng = random.Random(2000 + seed)
    page = grid.settled(a_page(rng, rng.randrange(0, 20)))
    for index in range(10):
        mates = rng.sample(sorted(page), min(len(page), rng.randrange(0, 4)))
        size = rng.randrange(1, 14), rng.randrange(1, 14)
        after = grid.added(page, "n%d" % index, size, mates)
        assert sorted(after) == sorted([*page, "n%d" % index])
        assert after["n%d" % index][2:] == (min(size[0], grid.COLUMNS), size[1])
        assert sound(after)
        assert above(page) <= above(after)  # what was there keeps its order
        if mates:
            assert after["n%d" % index][1] >= min(page[mate][1] for mate in mates)  # never above its panel
        page = after
    for columns in (6, 1):
        narrow = grid.flowed(page, columns)
        assert grid.reading(narrow) == grid.reading(page)  # read in the same order
        assert sound(narrow, columns)


def test_a_tile_takes_the_rows_its_height_needs():
    # A tile of n rows is n * ROW - GAP pixels high
    assert grid.rows_for(grid.ROW - grid.GAP) == 1
    assert grid.rows_for(84) == 4 and grid.rows_for(85) == 5 and grid.rows_for(108) == 5
    assert grid.rows_for(0) == 1 and grid.rows_for(-40) == 1 and grid.rows_for("high") == 1
    assert grid.rows_for(float("inf")) == grid.MOST_HIGH and grid.rows_for(float("nan")) == 1
    for rows in (1, 2, 7, 30):
        high = grid.rect_of((0, 0, 3, rows), 1200)[3]
        assert grid.rows_for(high) == rows and grid.rows_for(high + 1) == rows + 1


def test_with_nothing_set_a_tile_is_as_high_as_what_it_holds():
    # A drop-down list is one line: its tile is not the twelve rows of a list of values
    assert grid.fitted_rows("values", 76) == 4 < grid.size_of("values")[1]
    assert grid.fitted_rows("values", 150) == 7
    # A long record scrolls in its tile; a figure is shown whole
    assert grid.fitted_rows("record", 4000) == grid.MOST_FITTED
    assert grid.fitted_rows("stat", 100, scrolls=False) == 5 > grid.size_of("stat")[1]
    assert grid.fitted_rows("stat", 4000, scrolls=False) == grid.rows_for(4000)
    # What draws larger takes the rows of its kind, more when it needs more
    assert grid.fitted_rows("chart", 120, grows=True) == grid.size_of("chart")[1]
    assert grid.fitted_rows("chart", 400, grows=True) == grid.rows_for(400) > grid.size_of("chart")[1]
    assert grid.fitted_rows(None, None) == 1 and grid.fitted_rows("no kind", "x", grows=True) == grid.OTHER[0][1]


# --- what is laid out by itself again --------------------------------------------------------------------------------

def _twice(panels, before, after, columns=grid.COLUMNS, with_map=False):
    """The page with the rows ``before``, then ``after``: as it is laid out again, and as it would be anew."""
    def page(sizes, stood, narrow):
        twelve = grid.steady(lambda last: grid.arranged(panels, with_map, sizes=sizes, stood=last), stood)
        rows = {MAP: grid.size_of(MAP)[1], **{name: size[1] for name, size in sizes.items()}}
        return twelve, grid.shown(twelve, columns, list(twelve), rows, narrow)
    first = page(before, None, None)
    return first[1], page(after, *first)[1], page(after, None, None)[1]


@pytest.mark.parametrize("columns", (grid.COLUMNS, grid.HALF))
def test_a_list_that_has_a_line_more_leaves_the_chart_beside_it_where_it_is(columns):
    """25/12/2026: a click in a filter, a list has a line more, and the chart beside it went to the other side."""
    rows, sizes = _sized([("p.a", "values", 9), ("p.b", "chart", 6), ("p.c", "chart", 8)])
    first, again, anew = _twice([("p", rows)], sizes, {**sizes, "p.a": (sizes["p.a"][0], 10)}, columns)
    assert first["p.c"][0] == again["p.c"][0] != anew["p.c"][0]
    assert sound(again, columns) and list(again) == list(anew)
    assert 0 <= grid.rows_of(again) - grid.rows_of(anew) <= grid.LOW


def test_a_tile_does_change_column_for_more_than_a_few_rows():
    """What the page would save by it is worth the move."""
    rows, sizes = _sized([("p.a", "values", 9), ("p.b", "chart", 6), ("p.c", "chart", 8)])
    moved = []
    for high in range(10, 21):
        first, again, anew = _twice([("p", rows)], sizes, {**sizes, "p.a": (sizes["p.a"][0], high)})
        assert grid.rows_of(again) - grid.rows_of(anew) <= grid.LOW
        moved.append(again["p.c"][0] != first["p.c"][0])
    assert not moved[0] and moved[-1] and moved == sorted(moved)


@pytest.mark.parametrize("columns, held, name, high, moves", [
    # The last tile would stand five rows under the hole it can fill now, on a page hardly higher
    (grid.HALF, [("p.a", "range", 13), ("p.b", "values", 12), ("p.c", "range", 15), ("p.d", "summary", 6)],
     "p.b", 8, "p.d"),
    # Each tile a few rows lower at the most, the page seven rows higher
    (grid.COLUMNS, [("p.a", "pick", 12), ("p.b", "summary", 14), ("p.c", "pick", 5), ("p.d", "range", 7)],
     "p.c", 8, "p.b"),
    (grid.HALF, [("p.a", "pick", 12), ("p.b", "summary", 14), ("p.c", "pick", 5), ("p.d", "range", 7)],
     "p.c", 8, "p.b")])
def test_no_column_is_kept_at_the_cost_of_a_hole_or_of_a_higher_page(columns, held, name, high, moves):
    rows, sizes = _sized(held)
    first, again, anew = _twice([("p", rows)], sizes, {**sizes, name: (sizes[name][0], high)}, columns)
    assert again == anew and again[moves][0] != first[moves][0]


def test_another_page_is_laid_out_anew():
    rows, sizes = _sized([("p.a", "values", 9), ("p.b", "chart", 6), ("p.c", "chart", 6)])
    stood = grid.arranged([("p", rows)], sizes=sizes)
    for panels, given in (
            ([("p", rows[:-1])], sizes),  # a widget less
            ([("p", rows)], {**sizes, "p.b": (4, 6)}),  # narrower
            ([("p", rows), ("q", [])], sizes)):
        asked = []
        page = grid.steady(lambda last, panels=panels, given=given: asked.append(last) or grid.arranged(
            panels, sizes=given, stood=last), stood)
        assert asked == [None] and page == grid.arranged(panels, sizes=given)
    assert grid.steady(lambda last: grid.arranged([("p", rows)], sizes=sizes, stood=last), stood) == stood


def test_a_page_laid_out_again_stays_sound_and_as_short():
    """Pages drawn at random, a line more or less in one of their tiles, four times: no tile over another, in the order
    they are read, a few rows higher at the most than laid out anew; and fewer tiles go to another column."""
    draw, moves = random.Random(25), [0, 0]
    kinds_of = ("stat", "values", "pick", "range", "chart", "summary", "record", "results")
    for _page in range(250):
        panels, sizes = [], {}
        for number in range(draw.randint(1, 3)):
            held = [(f"p{number}.w{row}", draw.choice(kinds_of)) for row in range(draw.randint(1, 6))]
            sizes.update({name: (grid.size_of(kind)[0], draw.randint(2, 18)) for name, kind in held})
            panels.append((f"p{number}", held))
        columns, with_map = draw.choice((grid.COLUMNS, grid.HALF)), draw.random() < 0.3
        for _step in range(4):
            name = draw.choice(sorted(sizes))
            after = {**sizes, name: (sizes[name][0], max(2, sizes[name][1] + draw.choice((-1, 1))))}
            first, again, anew = _twice(panels, sizes, after, columns, with_map)
            assert sound(again, columns) and list(again) == list(anew)
            assert grid.rows_of(again) - grid.rows_of(anew) <= 2 * grid.LOW  # that of twelve columns, then of six
            for index, page in enumerate((again, anew)):
                moves[index] += any(first[tile][0] != page[tile][0] for tile in page)
            sizes = after
    assert moves[0] < 0.75 * moves[1]
