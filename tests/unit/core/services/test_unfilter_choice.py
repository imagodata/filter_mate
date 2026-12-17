"""Tests for the pure unfilter decision (core/services/unfilter_choice.py): the active layer, the others by a right
click (asked on 17/12/2026)."""
from __future__ import annotations

from core.services.unfilter_choice import FilteredLayerRow, UnfilterMode, decide, last_turn_rows


def ROW(i: int) -> FilteredLayerRow:
    return FilteredLayerRow(f"id{i}", f"L{i}", "x=1", False)


def test_the_active_layer_alone_is_unfiltered():
    assert decide("id1", [ROW(1)]) is UnfilterMode.ACTIVE
    assert decide("id2", [ROW(1), ROW(2)]) is UnfilterMode.ACTIVE


def test_only_other_layers_filtered_asks_which():
    assert decide("id9", [ROW(1)]) is UnfilterMode.MENU
    assert decide("", [ROW(1), ROW(2)]) is UnfilterMode.MENU


def test_a_right_click_always_asks():
    assert decide("id1", [ROW(1)], right_click=True) is UnfilterMode.MENU
    assert decide("id1", [ROW(1), ROW(2)], right_click=True) is UnfilterMode.MENU


def test_nothing_filtered_is_none_even_on_right_click():
    assert decide("id1", []) is UnfilterMode.NONE
    assert decide("id1", [], right_click=True) is UnfilterMode.NONE


def test_last_turn_rows_keeps_only_still_filtered_in_order():
    rows = [ROW(1), ROW(2), ROW(3)]
    assert last_turn_rows(rows, ["id3", "gone", "id1"]) == [ROW(1), ROW(3)]


def test_last_turn_rows_with_no_ids_is_empty():
    assert last_turn_rows([ROW(1), ROW(2)], []) == []
