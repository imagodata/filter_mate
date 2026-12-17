# -*- coding: utf-8 -*-
"""What a widget asks of the values of its field, told on the values themselves; independent of QGIS and Qt.

The condition a widget writes (``Kind.condition``) is read by the database of its layer. A duo counts what each choice
leaves before any filter is written, on values already read: the same question, asked in Python.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .map_choice import MAP_CHOICE
from .widget_types import CATEGORIES, CHART, EXTENT, RANGE, SELECTION, STAT, SUMMARY, VALUES, _number

Test = Callable[[Any], bool]
# (is an expression, the field or the expression): what is read of a layer for a widget
Column = Tuple[bool, str]


def column_of(row: Dict[str, Any]) -> Optional[Column]:
    """What a widget reads of its layer; None for one that only counts its features."""
    if row.get("data_expression"):
        return True, row["data_expression"]
    if row.get("kind") == STAT and row.get("aggregate") == "count":
        return None
    return (False, row["field"]) if row.get("field") else None


def label_of(row: Dict[str, Any]) -> Optional[Column]:
    """The expression of the labels of a chart, when it has one."""
    return (True, row["label_expression"]) if row.get("kind") == CHART and row.get("label_expression") else None


def _range_test(row) -> Optional[Test]:
    whole = row.get("integer", False)
    low = row["low"] if row["low"] > row["minimum"] else None
    high = row["high"] if row["high"] < row["maximum"] else None
    if low is None and high is None:
        return None
    low = int(round(low)) if whole and low is not None else low
    high = int(round(high)) if whole and high is not None else high

    def test(value):
        number = _number(value)
        return number is not None and (low is None or number >= low) and (high is None or number <= high)
    return test


def _values_test(row) -> Optional[Test]:
    chosen = set(row["chosen"])
    return None if chosen == set(row["values"]) else chosen.__contains__


def pick_test(picked: Optional[dict]) -> Optional[Test]:
    """The choice of a chart (``chart_picks.pick_expression``), told on a value."""
    if not picked:
        return None
    if "low" in picked and "high" in picked:
        low, high, last = float(picked["low"]), float(picked["high"]), bool(picked.get("last"))

        def within(value):
            number = _number(value)
            return number is not None and low <= number and (number <= high if last else number < high)
        return within
    values, others = set(picked.get("values", [])), bool(picked.get("others"))
    named = set(picked.get("named", []))
    if not values and not others:
        return None
    return lambda value: value in values or others and value not in named


def test_of(row: Dict[str, Any], picked: Optional[dict] = None) -> Optional[Test]:
    """What a widget asks of the value of each feature; None when it asks nothing (turned off, nothing chosen).

    Args:
        row: The widget.
        picked: The choice a chart shows.
    """
    if not row.get("on", True):
        return None
    kind = row.get("kind")
    if kind == RANGE:
        return _range_test(row)
    if kind == VALUES:
        return _values_test(row)
    if kind == CHART:
        return pick_test(picked)
    if kind == MAP_CHOICE:
        return set(row["chosen"]).__contains__ if row.get("chosen") else None
    return None


def told(row: Dict[str, Any], picked: Optional[dict] = None) -> bool:
    """Whether ``test_of`` says all that a widget asks: not the bars clicked over the map extent, which keep the
    features in view alone."""
    return not (row.get("kind") == CHART and row.get("scope") == EXTENT and picked)


def counted(row: Dict[str, Any]) -> bool:
    """Whether the figures of a widget are counted on the values read for its duo: not those of the map extent or of
    the layer whatever is chosen, nor of a summary (QGIS computes it), nor the points of the classes of a cloud."""
    return row.get("kind") != SUMMARY and row.get("scope", SELECTION) == SELECTION and not row.get("coding")


def chooses_only(row: Dict[str, Any]) -> bool:
    """Whether a widget only leads to the others: a list of districts above the figures of the places."""
    return row.get("kind") in (VALUES, MAP_CHOICE)


def aggregate(name: str, values: Sequence[Any], features: int) -> Optional[float]:
    """The figure of a stat over ``values``, those of ``features`` features; None without a number."""
    if name == "count":
        return float(features)
    numbers = [number for number in map(_number, values) if number is not None]
    if not numbers:
        return None
    if name == "sum":
        return float(sum(numbers))
    if name == "mean":
        return float(sum(numbers) / len(numbers))
    return float(min(numbers) if name == "min" else max(numbers)) if name in ("min", "max") else None


def is_categories(row: Dict[str, Any]) -> bool:
    return row.get("mode") == CATEGORIES


def value_counts(values: Sequence[Any], wanted: Sequence[Any]) -> List[int]:
    """How many of ``values`` are each of ``wanted``."""
    counts: Dict[Any, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return [counts.get(value, 0) for value in wanted]
