"""The dashboard page as the agent asks it, keeps it under a name and takes it back (core/modules/page_state.py)."""
import json

import pytest

from core.modules import model, page_state as page, panel_layout, window_grid as grid
from core.modules.errors import WidgetError

pytestmark = pytest.mark.unit

MODULES = [{"id": "m1", "title": "A", "rows": [{"id": "m1.w1", "kind": "stat"}, {"id": "m1.w2", "kind": "range"}]},
           {"id": "m2", "title": "B", "rows": [{"id": "m2.w1", "kind": "chart"}]}]
TILES = {"head:module_m1": (0, 0, 12, 2), "m1.w1": (0, 2, 3, 4), "m1.w2": (3, 2, 4, 6)}


def state(members=(), apart=(), **more):
    return {"page": list(members), "apart": [list(group) for group in apart], "layout": "grid", "grid": {}, "zones": {},
            "map": {}, "tab": "dashboard", "saved": {}, **more}


# --- what the agent asks --------------------------------------------------------------------------------------------

def test_the_tiles_are_named_by_the_ids_the_agent_reads():
    wanted = page.asked({"on": True, "tiles": {"m1.w2": {"column": 6.0, "high": 10}, "m1": {"wide": 12}, "map": {"row": 0}},
                         "map": None}, MODULES)
    assert wanted == {"on": True, "tiles": {"m1.w2": {"column": 6, "high": 10}, "head:module_m1": {"wide": 12},
                                            "map": {"row": 0}}}
    assert [page.told_tile(name) for name in wanted["tiles"]] == ["m1.w2", "m1", "map"]


@pytest.mark.parametrize("value, said", [
    (None, "on, tiles, map, show, use, forget"), ({}, "on, tiles, map, show"), ("on", "on, tiles, map, show"),
    ({"hide": True}, "on, tiles, map, show"), ({"on": None}, "on, tiles, map, show"),
    ({"show": True}, "dashboard.show is dashboard or relations"), ({"show": "legend"}, "dashboard or relations"),
    ({"rename": "Works"}, "dashboard.rename is an object"), ({"rename": {}}, "dashboard.rename is an object"),
    ({"rename": {"A": "B", "C": "D"}}, "dashboard.rename is an object"), ({"rename": {"A": 3}}, "24 characters at most"),
    ({"on": "yes"}, "dashboard.on is true or false"), ({"map": 1}, "dashboard.map is true or false"),
    ({"save": "  "}, "24 characters at most"), ({"save": "x" * 25}, "24 characters at most"),
    ({"use": ""}, "24 characters at most"),
    ({"tiles": []}, "dashboard.tiles is an object"), ({"tiles": {}}, "dashboard.tiles is an object"),
    ({"tiles": {"m3.w1": {"row": 0}}}, "No tile 'm3.w1'"), ({"tiles": {"m1.w1": {}}}, "m1.w1 does not"),
    ({"tiles": {"m1.w1": {"width": 3}}}, "m1.w1 does not"), ({"tiles": {"m1.w1": [0, 0, 3, 4]}}, "m1.w1 does not"),
    ({"tiles": {"m1.w1": {"column": 12}}}, "m1.w1 does not"), ({"tiles": {"m1.w1": {"wide": 0}}}, "m1.w1 does not"),
    ({"tiles": {"m1.w1": {"wide": 13}}}, "m1.w1 does not"), ({"tiles": {"m1.w1": {"high": 101}}}, "m1.w1 does not"),
    ({"tiles": {"m1.w1": {"row": -1}}}, "m1.w1 does not"), ({"tiles": {"m1.w1": {"row": 1.5}}}, "m1.w1 does not"),
    ({"tiles": {"m1.w1": {"row": True}}}, "m1.w1 does not")])
def test_what_is_no_option_of_the_page_is_refused_in_words(value, said):
    with pytest.raises(WidgetError) as refused:
        page.asked(value, MODULES)
    assert said in str(refused.value)


@pytest.mark.parametrize("key", ["save", "use", "forget"])
@pytest.mark.parametrize("name", [True, False, 3, ["a"], {"n": 1}, "a\nb", "a\x00", "a\u2028b", "\u200bA", "x" * 25, " "])
def test_the_name_of_a_page_is_a_text_on_one_line(key, name):
    """The model reads the names again: true was kept as « True », a list as its brackets, two lines as they were."""
    with pytest.raises(WidgetError) as refused:
        page.asked({key: name}, MODULES)
    assert f"dashboard.{key} takes the name of a page" in str(refused.value)


def test_a_name_is_kept_without_the_spaces_around_it_and_a_narrow_space_is_a_space():
    assert page.asked({"save": " Réunion\u202f: été "}, MODULES) == {"save": "Réunion : été"}
    assert page.asked({"rename": {"A ": " B"}}, MODULES) == {"rename": {"A": "B"}}


def test_what_the_page_gives_otherwise_is_named_part_by_part():
    asked = {"m1.w1": {"column": 0, "row": 0, "wide": 3}, "m1.w2": {"column": 3}, "map": {"row": 0}}
    assert page.missed(asked, TILES) == ["m1.w1 (row 0 asked, 2)"]
    assert page.missed({"head:module_m1": {"wide": 6, "row": 1}}, TILES) == ["m1 (wide 6 asked, 12; row 1 asked, 0)"]


# --- pages under a name ---------------------------------------------------------------------------------------------

def test_a_page_is_kept_without_what_is_apart_and_replaces_the_one_of_its_name():
    now = state(["module_m1"], [["module_m2"]], grid=grid.written(TILES), map={"shown": True})
    pages = page.with_page({"Old": state(), "Works": state()}, "works", now)
    assert list(pages) == ["Old", "works"] and set(pages["works"]) == set(page.PAGE_PARTS)
    assert page.kept_name(pages, "WORKS") == "works" and list(pages) == ["Old", "works"]
    with pytest.raises(WidgetError, match="Old, works"):
        page.kept_name(pages, "Else")
    with pytest.raises(WidgetError, match="it keeps none"):
        page.kept_name({}, "Else")


def test_no_more_pages_than_a_project_keeps():
    pages = {f"p{index}": state() for index in range(page.MAX_PAGES)}
    with pytest.raises(WidgetError, match="12 dashboard pages at most.*p0, p1"):
        page.with_page(pages, "one more", state())
    assert len(page.with_page(pages, "P3", state(["module_m1"]))) == page.MAX_PAGES


def test_a_page_is_forgotten_renamed_and_one_replaced_is_named():
    pages = {"Meeting": state(["module_m1"]), "Works": state()}
    assert page.kept_as_asked(pages, {"forget": "meeting"}, {}) == ({"Works": pages["Works"]}, "")
    found, replaced = page.kept_as_asked(pages, {"rename": {"MEETING": "Committee"}}, {})
    assert list(found) == ["Committee", "Works"] and found["Committee"] == pages["Meeting"] and not replaced
    assert list(page.kept_as_asked(pages, {"rename": {"Meeting": "meeting"}}, {})[0]) == ["meeting", "Works"]
    found, replaced = page.kept_as_asked(pages, {"save": "meeting"}, state(["module_m2"]))
    assert replaced == "Meeting" and found["meeting"]["page"] == ["module_m2"]
    full = {f"P{index}": state() for index in range(page.MAX_PAGES)}  # one leaves its place to another
    assert "New" in page.kept_as_asked(full, {"forget": "P3", "save": "New"}, state())[0]
    for wrong, said in (({"forget": "Else"}, "Meeting, Works"), ({"rename": {"Else": "A"}}, "Meeting, Works"),
                        ({"rename": {"Meeting": "works"}}, "under 'Works' already")):
        with pytest.raises(WidgetError, match=said):
            page.kept_as_asked(pages, wrong, {})
    assert list(pages) == ["Meeting", "Works"]


def test_the_pages_kept_forget_a_panel_and_follow_a_widget_as_the_page_in_view():
    """An id is given again once it is free: a panel made under it stood on the pages kept, at the tiles of the one
    before it; and a widget moved to another panel lost its tile there."""
    zones = {"order": ["m1.w1", "m1.w2", "m2.w1"], "tiles": {"m1.w2": [2, 1]}}
    tiles = grid.written({**TILES, "m2.w1": (7, 2, 5, 6), "map": (0, 8, 6, 12)})
    pages = {"A": {**page.with_page({}, "A", state(["module_m1", "module_m2"], grid=tiles, zones=zones))["A"]}}
    assert page.forgotten(pages, ["module_m9"], ["m9.w1"]) == pages  # nothing to write
    left = page.forgotten(pages, ["module_m1"])["A"]
    assert left["page"] == ["module_m2"] and set(grid.read(left["grid"])) == {"m2.w1", "map"}
    assert left["zones"] == {"order": ["m2.w1"]}
    left = page.forgotten(pages, [], ["m1.w2"])["A"]  # a widget made anew under its id
    assert left["page"] == ["module_m1", "module_m2"] and "m1.w2" not in grid.read(left["grid"])
    assert page.followed(pages, {"m8.w1": "m9.w1"}) == pages
    moved = page.followed(pages, {"m1.w2": "m2.w1"})["A"]  # m2.w1 was deleted, m1.w2 took its id there
    assert grid.read(moved["grid"])["m2.w1"] == TILES["m1.w2"] and "m1.w2" not in grid.read(moved["grid"])
    assert moved["zones"] == {"order": ["m1.w1", "m2.w1"], "tiles": {"m2.w1": [2, 1]}}


def test_the_pages_are_read_again_as_they_were_and_what_cannot_be_read_is_left_out():
    pages = page.with_page({}, "Travaux été", state(["module_m1"], grid=grid.written(TILES), map={"shown": True}))
    assert page.read_pages(page.dump_pages(pages)) == (pages, page.VERSION)
    for text in (None, 3, "", "{", "[]", "3", "null", '{"pages": {}}', '{"version": true, "pages": {}}'):
        assert page.read_pages(text) == ({}, 0)
    assert page.read_pages('{"version": 9, "pages": {"A": {}}}') == ({}, 9)  # of a newer FilterMate: not touched
    found, _version = page.read_pages(json.dumps({"version": 1, "pages": {
        "A": {"page": ["module_m1", 3, "module_m1"], "layout": "???", "grid": [1], "zones": 4, "map": "x"},
        "x" * 25: {}, "": {}, "C\nD": {}, "B": 7}}))
    assert list(found) == ["A", "B"] and found["A"]["page"] == ["module_m1"] and found["A"]["grid"] == {}
    many = {"version": 1, "pages": {f"p{index}": {} for index in range(40)}}
    assert len(page.read_pages(json.dumps(many))[0]) == page.MAX_PAGES


def test_a_page_recalled_takes_the_panels_the_project_still_has_out_of_their_panel_of_qgis():
    now = state(["module_m1"], [["module_m2", "filtering"], ["module_m3"]], saved={"A": {}})
    kept = {**{part: state()[part] for part in page.PAGE_PARTS}, "page": ["module_m2", "module_m9"], "layout": "columns"}
    found = page.recalled(dict(now, tab="relations"), kept, {"module_m1", "module_m2", "module_m3"})
    assert found["tab"] == "dashboard"
    assert found["page"] == ["module_m2"] and found["layout"] == "columns" and found["saved"] == {"A": {}}
    assert found["apart"] == [["filtering"], ["module_m3"]]


def test_the_layout_of_the_panels_reads_nothing_of_the_pages_and_keeps_its_own():
    """A FilterMate that does not know the pages reads the layout as before: they are in an entry of their own, and what
    this lot writes in the layout is what « Edit the page » writes already."""
    layout = {"version": panel_layout.VERSION, "window": {"members": ["module_m1"], "layout": "grid",
                                                          "grid": grid.written(TILES), "map": {"shown": True}}}
    read = panel_layout.clean(layout)
    assert panel_layout.clean(dict(layout, panel_pages={"version": 1, "pages": {"A": {}}})) == read


# --- a turn taken back ----------------------------------------------------------------------------------------------

def test_a_panel_goes_back_where_it_was_on_the_page_apart_or_in_the_dock():
    one, two = "module_m1", "module_m2"
    for before in (state([two]), state([two], [[one]]), state([two], [["filtering", one, "exporting"]])):
        after = page.recalled(before, {"page": [two, one]}, {one, two})
        assert page.taken_back(after, [(after, before)]) == (before, [], False)
        assert page.taken_back(before, [(before, after)])[0] == after


def test_it_goes_back_with_what_is_left_of_its_group_and_at_its_rank():
    before = state([], [["filtering", "module_m1", "exporting"]])
    after = state(["module_m1"], [["filtering", "exporting"]])
    now = state(["module_m1"], [["exporting"], ["filtering"]])  # the user split the group since
    found, moved, left = page.taken_back(now, [(after, before)])
    assert found["apart"] == [["module_m1", "exporting"], ["filtering"]]
    assert not moved and not left
    before = state(["module_m1", "module_m2", "module_m3"])
    after = state(["module_m1", "module_m3"])
    now = state(["module_m4", "module_m1", "module_m3"])
    assert page.taken_back(now, [(after, before)])[0]["page"] == ["module_m4", "module_m1", "module_m2", "module_m3"]


def test_a_panel_the_user_moved_since_stays_and_is_named_once():
    before, after = state(), state(["module_m1", "module_m2"])
    now = state(["module_m2"], [["module_m1"]])
    found, moved, left = page.taken_back(now, [(after, before), (after, before)])
    assert found == state([], [["module_m1"]]) and moved == ["module_m1"] and not left
    # one the turn left as the user has it is said already
    assert page.taken_back(now, [(after, before)], {"module_m1"})[1] == []
    # there already: nothing to say
    assert page.taken_back(state(), [(after, before)]) == (state(), [], False)


def test_two_changes_are_taken_back_one_after_the_other():
    first, second, third = state(), state(["module_m1"]), state(["module_m1"], map={"shown": True})
    assert page.taken_back(third, [(third, second), (second, first)]) == (first, [], False)
    assert page.taken_back(first, [(first, second), (second, third)]) == (third, [], False)


def test_the_tiles_the_user_set_since_stay_and_those_that_came_are_kept():
    before, after = state(["module_m1"]), state(["module_m1"], grid=grid.written(TILES))
    assert page.taken_back(after, [(after, before)]) == (before, [], False)
    mine = grid.written({**TILES, "m1.w1": (0, 2, 4, 4), "m1.w2": (4, 2, 4, 6)})
    found, moved, left = page.taken_back(dict(after, grid=mine), [(after, before)])
    assert found["grid"] == mine and left and not moved
    # a widget made since: its tile is on the page, the others stand as the turn left them
    other = grid.put(TILES, "m1.w1", {"wide": 6})
    first, second = state(grid=grid.written(TILES)), state(grid=grid.written(other))
    now = state(grid=grid.written({**other, "m1.w3": (0, grid.rows_of(other), 6, 8)}))
    found, _moved, left = page.taken_back(now, [(second, first)])
    cells = grid.read(found["grid"])
    assert not left and {name: cells[name] for name in TILES} == grid.settled(TILES) and "m1.w3" in cells


def test_a_widget_removed_with_its_tile_comes_back_on_it():
    """The turn removed a widget whose tile stood above others: they came up by themselves, the user moved nothing."""
    gone = grid.pruned(TILES, [name for name in TILES if name != "m1.w1"])
    before, after = state(["module_m1"], grid=grid.written(TILES)), state(["module_m1"], grid=grid.written(gone))
    # undone, the panels are read again first: the tile of the widget may be on the page already, anywhere
    for now in (after, state(["module_m1"], grid=grid.written(dict(gone, **{"m1.w1": (6, 0, 3, 4)})))):
        found, moved, left = page.taken_back(now, [(after, before)])
        assert grid.read(found["grid"]) == grid.settled(TILES) and not left and not moved


def test_the_map_the_layout_and_the_pages_kept_go_back_unless_the_user_changed_them():
    kept = {"A": {"page": []}}
    before = state(["module_m1"], layout="columns", map={}, saved={})
    after = state(["module_m1"], layout="grid", map={"shown": True}, saved=kept)
    assert page.taken_back(after, [(after, before)]) == (before, [], False)
    assert page.taken_back(before, [(before, after)]) == (after, [], False)
    now = dict(after, map={"shown": True, "width": 300}, saved={"A": {"page": ["module_m2"]}, "B": {}})
    found, _moved, left = page.taken_back(now, [(after, before)])
    assert left and found["map"] == now["map"] and found["saved"] == now["saved"] and found["layout"] == "columns"


def test_the_tab_in_view_goes_back_and_one_the_user_chose_since_is_no_part_of_the_page():
    before, after = state(["module_m1"]), state(["module_m1"], tab="relations")
    assert page.taken_back(after, [(after, before)]) == (before, [], False)
    assert page.taken_back(before, [(after, before)]) == (before, [], False)  # the user is back on the dashboard
    other = dict(after, map={"shown": True})
    assert page.taken_back(dict(other, tab="dashboard"), [(other, dict(after))]) == (before, [], False)


def test_the_panels_of_a_page_shown_in_the_place_of_another_go_back_in_their_order():
    one, two, three = "module_m1", "module_m2", "module_m3"
    before, after = state([one, two]), state([two, one])
    assert page.taken_back(after, [(after, before)]) == (before, [], False)
    # another panel came since: the page is no longer the one the turn left, what stands there keeps its order
    assert page.taken_back(state([two, one, three]), [(after, before)])[0]["page"] == [two, one, three]


def test_tiles_come_since_on_a_page_that_arranged_itself_stay_and_it_is_said():
    """The user put another panel on the page and placed its tiles: the undo made the page arrange itself again, and
    lost them without a word."""
    before, after = state(["module_m1"]), state(["module_m1"], grid=grid.written(TILES))
    bottom = grid.rows_of(TILES)
    mine = grid.written({**TILES, "head:module_m2": (0, bottom, 6, 2), "m2.w1": (6, bottom, 6, 20)})
    now = state(["module_m1", "module_m2"], grid=mine)
    found, moved, left = page.taken_back(now, [(after, before)])
    assert found["grid"] == mine and left and not moved


def test_the_pages_kept_go_back_in_their_order():
    pages = {"Meeting": {"page": ["module_m1"]}, "Works": {"page": []}}
    before = state(["module_m2"], saved=pages)
    for name in ("Meeting", "MEETING"):
        after = dict(before, saved=page.with_page(pages, name, before))
        assert list(after["saved"]) == [name, "Works"]
        found = page.taken_back(after, [(after, before)])[0]["saved"]
        assert found == pages and list(found) == list(pages)
    after = dict(before, saved={"Works": pages["Works"]})  # one forgotten
    assert list(page.taken_back(after, [(after, before)])[0]["saved"]) == list(pages)


def test_the_most_a_name_and_a_page_hold_are_those_of_a_panel():
    assert page.MAX_NAME == model.MAX_TITLE and set(page.PAGE_PARTS) <= set(state())
