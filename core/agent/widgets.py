# -*- coding: utf-8 -*-
"""Small controls the agent makes for the user: a description, never code.

Plain Python. A widget is a dict, kept as JSON in the project, drawn by FilterMate with widgets it knows:

- ``range``: two bounds on a numeric field, over a histogram of that field; moving them filters the layer;
- ``values``: the values of a field, each ticked or not; ticking filters the layer;
- ``stat``: a number computed on the layer as it is filtered now (count, sum, mean, minimum, maximum);
- ``chart``: bars of the layer as filtered now: the features of each value of a field (the most frequent ones), or
  a histogram of a numeric field.

A widget filters only its own layer, and composes with the filter the layer has: what a widget asks of a layer is a
few conditions (``condition``), joined with AND to the others the filter holds, which are not the widget's (a filter of
the user, of the agent, of another widget). Moving a bound or ticking a value replaces the conditions that widget wrote
before by the ones it writes now (``recomposed``) and touches nothing else; taking the widget away takes its conditions
away (and only them). When the filter of the layer changes otherwise and a condition of a widget is no longer in it,
the widget lets go of it (``reflected``): a range goes back to the end of its field, every value is ticked again. What
a widget writes is built here from the field and values it holds, quoted by the caller's functions (QGIS's), never
from text a model wrote: a model only chooses the kind, the layer, the field and the title.
"""
from __future__ import annotations

import bisect
import json
import math
from array import array
from collections import Counter
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

if __package__ == "agent":  # the offline benches load agent alone, without core/__init__ and QGIS
    from modules import kinds as widget_kinds
    from modules.kinds import WidgetError
    from modules.widget_types import (  # noqa: F401 - existing dashboard API
        AGGREGATES, CATEGORIES, CHART, CHART_MODES, HISTOGRAM, HISTOGRAM_BINS, KINDS, MAX_BARS, MAX_DECIMALS,
        MAX_TITLE, MAX_VALUES, MAX_WIDGETS, NOTHING, RANGE, RANGE_BINS, SHOWING, STAT, VALUES, Quote,
        _number, _range_bounds, decimals,
    )
else:
    from ..modules import kinds as widget_kinds
    from ..modules.kinds import WidgetError
    from ..modules.widget_types import (  # noqa: F401 - existing dashboard API
        AGGREGATES, CATEGORIES, CHART, CHART_MODES, HISTOGRAM, HISTOGRAM_BINS, KINDS, MAX_BARS, MAX_DECIMALS,
        MAX_TITLE, MAX_VALUES, MAX_WIDGETS, NOTHING, RANGE, RANGE_BINS, SHOWING, STAT, VALUES, Quote,
        _number, _range_bounds, decimals,
    )


def _clean(widget: Any) -> Optional[Dict[str, Any]]:
    """A stored widget as it may be drawn, or None when it cannot be (an older or damaged entry)."""
    if not isinstance(widget, dict):
        return None
    kind = widget.get("kind")
    if kind not in KINDS or not isinstance(widget.get("id"), str) or not isinstance(widget.get("layer_id"), str):
        return None
    out = {
        "id": widget["id"], "kind": kind, "layer_id": widget["layer_id"],
        "layer_name": str(widget.get("layer_name") or ""), "title": str(widget.get("title") or "")[:MAX_TITLE],
        "field": str(widget.get("field") or ""),
    }
    return widget_kinds.get(kind).clean(widget, out)


def parse(stored: str) -> List[Dict[str, Any]]:
    """The widgets kept in a project; what cannot be read is left out."""
    try:
        value = json.loads(stored) if stored else []
    except (ValueError, RecursionError):
        return []
    if not isinstance(value, list):
        return []
    widgets = [widget for widget in (_clean(item) for item in value[:MAX_WIDGETS]) if widget is not None]
    seen, unique = set(), []
    for widget in widgets:
        if widget["id"] not in seen:
            seen.add(widget["id"])
            unique.append(widget)
    return unique


def dumps(widgets: Sequence[Dict[str, Any]]) -> str:
    return json.dumps(list(widgets), ensure_ascii=False, sort_keys=True)


def new_id(widgets: Sequence[Dict[str, Any]]) -> str:
    taken = {widget["id"] for widget in widgets}
    number = 1
    while f"w{number}" in taken:
        number += 1
    return f"w{number}"


def has_field_filter(widgets: Sequence[Dict[str, Any]], layer_id: str, field: str) -> bool:
    """Whether a range or values widget already owns filtering controls for this field."""
    return any(widget["layer_id"] == layer_id and widget["kind"] not in SHOWING and widget["field"] == field
               for widget in widgets)


def make(widgets: Sequence[Dict[str, Any]], kind: str, layer_id: str, layer_name: str, title: str = "",
         field: str = "", aggregate: str = "", minimum: Any = None, maximum: Any = None, integer: bool = False,
         values: Optional[Iterable[Any]] = None, numeric: bool = False, shape: str = "",
         scope: str = "", data_expression: str = "", label_expression: str = "") -> Dict[str, Any]:
    """A new widget, checked; the caller read ``minimum``/``maximum`` or ``values`` from the layer.

    Raises:
        WidgetError: With what the model should do instead.
    """
    if len(widgets) >= MAX_WIDGETS:
        raise WidgetError(f"There are already {MAX_WIDGETS} widgets: remove one first (remove_widget).")
    descriptor = widget_kinds.get(kind)
    if kind not in KINDS or descriptor is None:
        raise WidgetError(f"kind must be one of {', '.join(KINDS)}.")
    if kind not in SHOWING and has_field_filter(widgets, layer_id, field):
        raise WidgetError(f"A widget already filters {field!r} of this layer.")
    entry = {"id": new_id(widgets), "kind": kind, "layer_id": layer_id, "layer_name": layer_name,
             "title": (title or "").strip()[:MAX_TITLE], "field": field}
    entry = descriptor.make(entry, aggregate=aggregate, minimum=minimum, maximum=maximum,
                            integer=integer, values=values, numeric=numeric, shape=shape, scope=scope,
                            data_expression=data_expression, label_expression=label_expression)
    cleaned = _clean(entry)
    if cleaned is None:  # make and _clean say the same thing; a difference is a bug here, not a model mistake
        raise WidgetError("This widget could not be made.")
    return cleaned


def condition(widget: Dict[str, Any], quote_field: Quote, quote_value: Quote) -> str:
    """What this widget asks of its layer now; empty when it lets everything through."""
    descriptor = widget_kinds.get(widget["kind"])
    if descriptor is None or descriptor.condition is None:
        return ""
    return descriptor.condition(widget, quote_field, quote_value)


# --- the filter of a layer: the conditions of its widgets among the others ----------------------------------------------
# A filter is read as the conditions joined by AND at its top ("conjuncts"), each without the parentheses that wrap it
# whole. The text of a condition is compared as written: the widgets write theirs, and FilterMate keeps what it is given.

def _skip_quoted(text: str, start: int) -> int:
    """Where a quoted string or identifier opening at ``start`` ends (past its closing quote), -1 when it never does."""
    quote, index, size = text[start], start + 1, len(text)
    while index < size:
        if text[index] == quote:
            if index + 1 < size and text[index + 1] == quote:  # '' or "" inside
                index += 2
                continue
            return index + 1
        index += 1
    return -1


def _split_top(text: str, joiner: str) -> Optional[List[str]]:
    """``text`` cut at each ``joiner`` (AND, OR) at its top: outside quotes, brackets and a CASE, and an AND of a
    BETWEEN is not one. None when it is not well formed (an open quote or bracket)."""
    parts: List[str] = []
    depth = case = between = 0
    start = index = 0
    size = len(text)
    while index < size:
        char = text[index]
        if char in "'\"`":
            index = _skip_quoted(text, index)
            if index < 0:
                return None
            continue
        if text.startswith(("--", "/*"), index):  # a comment: where it ends is the backend's to say
            return None
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return None
        elif depth == 0 and (char.isalpha() or char == "_") and (
                index == 0 or not (text[index - 1].isalnum() or text[index - 1] == "_")):
            end = index
            while end < size and (text[end].isalnum() or text[end] == "_"):
                end += 1
            word = text[index:end].upper()
            if word == "CASE":
                case += 1
            elif word == "END" and case:
                case -= 1
            elif not case and word == "BETWEEN":
                between += 1
            elif not case and word == joiner:
                if joiner == "AND" and between:
                    between -= 1
                else:
                    parts.append(text[start:index].strip())
                    start = end
            index = end
            continue
        index += 1
    if depth or case:
        return None
    parts.append(text[start:].strip())
    return parts


def _enclosed(text: str) -> bool:
    """Whether one pair of brackets wraps the whole of ``text``: ``(a) OR (b)`` is not wrapped."""
    if not (text.startswith("(") and text.endswith(")")):
        return False
    depth, index, size = 0, 0, len(text)
    while index < size:
        char = text[index]
        if char in "'\"`":
            index = _skip_quoted(text, index)
            if index < 0:
                return False
            continue
        depth += (char == "(") - (char == ")")
        if depth == 0 and index < size - 1:
            return False
        index += 1
    return depth == 0


def conjuncts(expression: str) -> List[str]:
    """The conditions joined by AND at the top of ``expression``, as far down as brackets wrap them: ``(a) AND ((b)
    AND (c OR d))`` holds a, b and ``c OR d``. A text that cannot be cut (an open quote) is one condition."""
    text = (expression or "").strip()
    if not text:
        return []
    parts = _split_top(text, "AND")
    if parts is None or not all(parts):
        return [text]
    either = _split_top(text, "OR")  # OR binds less than AND: a AND b OR c is one condition, not two
    if either is None or len(either) > 1:
        return [text]
    found: List[str] = []
    for part in parts:
        inner = part[1:-1].strip() if _enclosed(part) else ""
        found += conjuncts(inner) if inner else [part]
    return found


def joined(conditions: Sequence[str]) -> str:
    """The filter that holds ``conditions``: the one, or each in brackets joined by AND."""
    if len(conditions) <= 1:
        return conditions[0] if conditions else ""
    return " AND ".join(f"({item}\n)" if "--" in item else f"({item})" for item in conditions)


def widget_conditions(widget: Dict[str, Any], quote_field: Quote, quote_value: Quote) -> List[str]:
    """The conditions a widget has explicitly applied to its layer."""
    if widget["kind"] == CHART and widget.get("applied_pick"):
        from ..modules.chart_picks import pick_expression
        return conjuncts(pick_expression(widget["field"], widget["applied_pick"], quote_field, quote_value))
    return conjuncts(condition(widget, quote_field, quote_value)) if widget["kind"] not in SHOWING else []


def layer_conditions(widgets: Sequence[Dict[str, Any]], layer_id: str, quote_field: Quote, quote_value: Quote
                     ) -> List[str]:
    """The conditions the widgets of a layer write into its filter, widget by widget."""
    found: List[str] = []
    for widget in widgets:
        if widget["layer_id"] == layer_id:
            found += widget_conditions(widget, quote_field, quote_value)
    return found


def recomposed(current: str, before: Sequence[str], after: Sequence[str], unique: bool = False) -> str:
    """The filter ``current`` of a layer once the conditions the widgets wrote into it (``before``) are the ones they
    write now (``after``): the others are kept as they are, and ``after`` takes the place of the first of ``before``
    (the end when none is there). ``current`` itself when nothing is to change.

    A condition of ``after`` the filter holds already is written again (so that taking the widget away leaves the one
    that was there: a filter of the user that a widget happens to say too), unless ``unique``: for a filter restored
    from a record that held them."""
    held = conjuncts(current)
    if sorted(before) == sorted(after) and all(held.count(item) >= after.count(item) for item in after):
        return current
    leaving, kept, place = list(before), [], None
    for item in held:
        if item in leaving:
            leaving.remove(item)
            place = len(kept) if place is None else place
        else:
            kept.append(item)
    place = len(kept) if place is None else place
    kept[place:place] = [item for item in after if not (unique and item in kept)]
    return current if kept == held else joined(kept)


def rest_of_filter(subset: str, own: Sequence[str]) -> Tuple[str, ...]:
    """The conditions of the filter ``subset`` that are not ``own`` (those a widget wrote), in a fixed order: what else
    filters the layer."""
    leaving, rest = list(own), []
    for item in conjuncts(subset):
        if item in leaving:
            leaving.remove(item)
        else:
            rest.append(item)
    return tuple(sorted(rest))


def reflected(widgets: Sequence[Dict[str, Any]], layer_id: str, subset: str, quote_field: Quote, quote_value: Quote
              ) -> List[Dict[str, Any]]:
    """The widgets of a layer as its filter ``subset`` leaves them: a bound or a choice whose condition is no longer in
    the filter (cleared, replaced by another one) is let go: the bound goes back to the end of its field, every value
    is ticked again. The widgets of other layers, and those the filter still holds, are returned as they are."""
    held = set(conjuncts(subset))
    found = []
    for widget in widgets:
        if widget["layer_id"] == layer_id and widget["kind"] == RANGE:
            low, high = _range_bounds(widget, quote_field)
            widget = dict(widget, low=widget["minimum"] if low and low not in held else widget["low"],
                          high=widget["maximum"] if high and high not in held else widget["high"])
        elif widget["layer_id"] == layer_id and widget["kind"] == VALUES:
            if any(item not in held for item in widget_conditions(widget, quote_field, quote_value)):
                widget = dict(widget, chosen=list(widget["values"]))
        elif widget["layer_id"] == layer_id and widget.get("applied_pick"):
            if any(item not in held for item in widget_conditions(widget, quote_field, quote_value)):
                widget = dict(widget)
                widget.pop("applied_pick")
        found.append(widget)
    return found


def rebased(current: Sequence[Dict[str, Any]], leaving: Sequence[Dict[str, Any]], wanted: Sequence[Dict[str, Any]],
            skip: Callable[[Dict[str, Any]], bool] = lambda widget: False) -> List[Dict[str, Any]]:
    """The widgets ``current`` with the changes of a turn taken back (or applied again): each widget that differs
    between ``leaving`` (the state the turn left, or began with) and ``wanted`` is put in its ``wanted`` state, or
    removed (a widget the turn made goes whatever the user did with it), unless it is not as ``leaving`` has it (the user
    moved it since), or ``skip`` says its layer is to be left as it is. What the turn did not touch, and the user's moves of other widgets, stay."""
    here = {widget["id"]: widget for widget in current}
    left = {widget["id"]: widget for widget in leaving}
    goal = {widget["id"]: widget for widget in wanted}
    result = list(current)
    for widget_id in [*left, *(key for key in goal if key not in left)]:
        old, new, now = left.get(widget_id), goal.get(widget_id), here.get(widget_id)
        if old == new or skip(new or old or now):
            continue
        if new is None:  # a widget the turn made: it goes, moved since or not
            result = [widget for widget in result if widget["id"] != widget_id]
        elif now != old:  # moved since, or put back by the user: theirs
            continue
        elif now is None:
            result.append(new)
        else:
            result = [new if widget["id"] == widget_id else widget for widget in result]
    return result


def summary(widgets: Sequence[Dict[str, Any]], share_values: bool = True) -> List[Dict[str, Any]]:
    """The widgets as the model sees them: what they are, not every value they hold.

    ``share_values`` False: the range selection stays out (on creation it is the field extremes, audit of
    2026-11-24), as chart data does; the widget stays listed so the model can still remove it.
    """
    rows = []
    for widget in widgets:
        row = {"widget_id": widget["id"], "kind": widget["kind"], "layer": widget["layer_name"],
               "title": widget["title"]}
        if widget["field"]:
            row["field"] = widget["field"]
        descriptor = widget_kinds.get(widget["kind"])
        if descriptor is not None:
            row.update(descriptor.summary(widget, share_values))
        rows.append(row)
    return rows


def category_bars(counts: Iterable[Any], total: int, limit: int = MAX_BARS) -> List[Dict[str, Any]]:
    """The bars of a chart of categories: the ``limit`` most frequent values, then one bar for all the others.

    ``counts`` holds ``(value, count)``; ``total`` is the number of features of the layer. Each bar is
    ``{"value", "count", "others"}``; ``others`` is True for the bar of the rest.
    """
    ranked = sorted(((value, count) for value, count in counts), key=lambda item: (-item[1], str(item[0])))
    bars = [{"value": value, "count": count, "others": False} for value, count in ranked[:limit]]
    rest = total - sum(bar["count"] for bar in bars)
    if rest > 0:
        bars.append({"value": None, "count": rest, "others": True})
    return bars


def histogram_bars(values: Iterable[Any], bins: int = HISTOGRAM_BINS) -> List[Dict[str, Any]]:
    """The bars of a histogram: ``bins`` equal intervals of the finite numbers of ``values``, as
    ``{"low", "high", "count"}``."""
    numbers = [float(value) for value in values if _number(value) is not None]
    if not numbers:
        return []
    low, high = min(numbers), max(numbers)
    if low == high:
        return [{"low": low, "high": high, "count": len(numbers)}]
    # Count against the exact edges a chart click selects. A normalized position can round a number into the
    # preceding bin (e.g. -9.9 in [-10, -9]), or count a zero-width bin when subnormal edges coincide.
    edges = range_edges(low, high, bins)
    counts = [0] * bins
    for number in numbers:
        counts[min(bisect.bisect_right(edges, number) - 1, bins - 1)] += 1
    return [{"low": edges[index], "high": edges[index + 1], "count": count} for index, count in enumerate(counts)]


def label_bars(bars, records, mode):
    """Choose one display label per category or bin. Values and edges still drive selection."""
    if not bars:
        return bars
    labels = [Counter() for _bar in bars]
    if mode == CATEGORIES:
        positions = {bar["value"]: i for i, bar in enumerate(bars) if not bar.get("others")}
        for value, label in records:
            i = positions.get(value)
            if i is not None and label is not None and str(label).strip():
                labels[i][str(label)] += 1
    else:
        lows = [bar["low"] for bar in bars]
        for value, label in records:
            number = _number(value)
            if number is not None and label is not None and str(label).strip():
                i = bisect.bisect_right(lows, number) - 1
                labels[i][str(label)] += 1
    for bar, counts in zip(bars, labels):
        if counts:
            bar["label"] = min(counts, key=lambda text: (-counts[text], text))
    return bars


def range_edges(minimum: float, maximum: float, bins: int = RANGE_BINS) -> List[float]:
    """The ``bins + 1`` edges of equal intervals from ``minimum`` to ``maximum``, never decreasing; the first and the
    last are the two bounds themselves."""
    # A weighted mean of the bounds, as in histogram_bars: no width that rounds to 0 or overflows.
    edges = [minimum * (1 - index / bins) + maximum * (index / bins) for index in range(bins + 1)]
    edges[0], edges[-1] = minimum, maximum
    for index in range(1, bins + 1):
        edges[index] = max(edges[index], edges[index - 1])
    return edges


class RangeReading(NamedTuple):
    """The field of a range widget read from its layer: its numbers within the bounds of the widget, sorted, 8 bytes
    each; and the features left out: a value outside the bounds (or not a finite number), none (NULL)."""

    values: array
    outside: int
    empty: int


def read_range(values: Iterable[Any], minimum: float, maximum: float) -> RangeReading:
    """The values of the field of a range widget, read from its layer, as RangeReading keeps them."""
    numbers, outside, empty = [], 0, 0
    for value in values:
        if value is None:
            empty += 1
            continue
        number = _number(value)
        if number is not None and minimum <= number <= maximum:
            numbers.append(number)
        else:
            outside += 1
    numbers.sort()
    return RangeReading(array("d", numbers), outside, empty)


def range_counts(values: Sequence[float], minimum: float, maximum: float, bins: int = RANGE_BINS, start: int = 0,
                 end: Optional[int] = None) -> List[int]:
    """The features of each of ``bins`` equal intervals of the FIXED bounds ``[minimum, maximum]`` (those of a range
    widget, not those of the values read) among ``values[start:end]``, sorted numbers within the bounds: an interval
    holds its low edge, the last one its high edge too."""
    end = len(values) if end is None else end
    edges = range_edges(minimum, maximum, bins)
    firsts = [bisect.bisect_left(values, edge, start, end) for edge in edges[:-1]] + [end]
    return [firsts[index + 1] - firsts[index] for index in range(bins)]


def range_histogram(values: Iterable[Any], minimum: float, maximum: float, bins: int = RANGE_BINS) -> List[int]:
    """range_counts of any values: a value outside the bounds, not a number or not finite is left out."""
    return range_counts(read_range(values, minimum, maximum).values, minimum, maximum, bins)


def wide_open(widget: Dict[str, Any]) -> Dict[str, Any]:
    """A range widget with its bounds at the ends of its field: it lets every feature through."""
    return dict(widget, low=widget["minimum"], high=widget["maximum"])


def _written(widget: Dict[str, Any], key: str) -> float:
    """A bound of a range widget as its condition writes it."""
    return float(int(round(widget[key]))) if widget.get("integer") else float(widget[key])


def kept_span(values: Sequence[float], widget: Dict[str, Any]) -> Tuple[int, int]:
    """Where the sorted numbers ``values`` the condition of a range widget keeps start and end: the bounds of the
    filter it writes (>= and <=, none at an end, whole numbers for an integer field)."""
    start, end = 0, len(values)
    if widget["low"] > widget["minimum"]:
        start = bisect.bisect_left(values, _written(widget, "low"))
    if widget["high"] < widget["maximum"]:
        end = bisect.bisect_right(values, _written(widget, "high"))
    return start, max(start, end)


def range_reading_holds(opened: Sequence[float], now: Sequence[float], widget: Dict[str, Any]) -> bool:
    """Whether ``opened``, the numbers of a range widget read while it was wide open, still describe its layer read
    ``now`` within its bounds: what its condition keeps of them falls in each bar as what is read now. False after an
    edit of a feature shown, or another filter: then they no longer tell the bars outside the bounds."""
    minimum, maximum = widget["minimum"], widget["maximum"]
    return (range_counts(opened, minimum, maximum, RANGE_BINS, *kept_span(opened, widget))
            == range_counts(now, minimum, maximum, RANGE_BINS))


def unknown_bins(widget: Dict[str, Any], bins: int = RANGE_BINS) -> List[bool]:
    """The bars of a range widget its layer filtered by itself cannot tell: those not whole within its bounds."""
    edges = range_edges(widget["minimum"], widget["maximum"], bins)
    low = _written(widget, "low") if widget["low"] > widget["minimum"] else -math.inf
    high = _written(widget, "high") if widget["high"] < widget["maximum"] else math.inf
    return [not (low <= edges[index] and edges[index + 1] <= high) for index in range(bins)]


def without(widgets: Sequence[Dict[str, Any]], widget_id: str) -> List[Dict[str, Any]]:
    """The widgets less one.

    Raises:
        WidgetError: No widget has this id.
    """
    if not any(widget["id"] == widget_id for widget in widgets):
        known = ", ".join(widget["id"] for widget in widgets) or "none"
        raise WidgetError(f"No widget {widget_id!r} (widgets: {known}).")
    return [widget for widget in widgets if widget["id"] != widget_id]


def replaced(widgets: Sequence[Dict[str, Any]], widget: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The widgets with ``widget`` in place of the one of the same id (its new state)."""
    cleaned = _clean(widget)
    if cleaned is None:
        return list(widgets)
    return [cleaned if item["id"] == cleaned["id"] else item for item in widgets]
