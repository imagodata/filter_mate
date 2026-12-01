"""Tests for the pure unfilter decision (core/services/unfilter_choice.py)."""
from __future__ import annotations

from core.services.unfilter_choice import FilteredLayerRow, UnfilterMode, decide, last_turn_rows


def ROW(i: int) -> FilteredLayerRow:
    return FilteredLayerRow(f"id{i}", f"L{i}", "x=1", False)


def test_filtering_open_with_filtered_target_keeps_today():
    assert decide(True, True, [ROW(1), ROW(2)]) is UnfilterMode.LEGACY


def test_right_click_always_menu_when_something_filtered():
    assert decide(True, True, [ROW(1)], right_click=True) is UnfilterMode.MENU


def test_nothing_filtered_is_none_even_on_right_click():
    assert decide(False, False, []) is UnfilterMode.NONE
    assert decide(True, False, [], right_click=True) is UnfilterMode.NONE


def test_one_filtered_layer_goes_direct():
    assert decide(False, False, [ROW(1)]) is UnfilterMode.DIRECT
    assert decide(True, False, [ROW(1)]) is UnfilterMode.DIRECT  # FILTERING open, target not filtered


def test_several_filtered_layers_open_the_menu():
    assert decide(False, True, [ROW(1), ROW(2)]) is UnfilterMode.MENU  # FILTERING closed: target not trusted


def test_last_turn_rows_keeps_only_still_filtered_in_order():
    rows = [ROW(1), ROW(2), ROW(3)]
    assert last_turn_rows(rows, ["id3", "gone", "id1"]) == [ROW(1), ROW(3)]


def test_filtering_open_target_filtered_single_layer_is_legacy():
    assert decide(True, True, [ROW(1)]) is UnfilterMode.LEGACY


def test_filtering_open_target_not_filtered_two_layers_is_menu():
    assert decide(True, False, [ROW(1), ROW(2)]) is UnfilterMode.MENU


def test_target_filtered_with_no_filtered_layer_is_none():
    assert decide(True, True, []) is UnfilterMode.NONE


def test_last_turn_rows_with_no_ids_is_empty():
    assert last_turn_rows([ROW(1), ROW(2)], []) == []
