"""The panels window: the widths its columns get back, where it opens, what the layout of the project keeps of it."""
import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[4]


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rules = _module("fm_panels_window_test", "core/modules/panels_window.py")
layout = _module("fm_panels_window_layout_test", "core/modules/panel_layout.py")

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
