# -*- coding: utf-8 -*-
"""The four dashboard kinds, reusable in a tab, and the statistics of a tab: validation, summaries and conditions.

Each constructor and reader returns a new row. The registry imports this module;
this module never imports the agent's facade or the registry.
"""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Context, Decimal
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from .chart_picks import pick_expression
from .clicked_object import CLICKED_OBJECT
from .similar_objects import SIMILAR_OBJECTS
from .cloud_cut import CLOUD_CUT
from .errors import WidgetError
from .map_zone import MAP_ZONE
from .zone_values import ZONE_VALUES

RANGE, VALUES, STAT, CHART = "range", "values", "stat", "chart"
KINDS = (RANGE, VALUES, STAT, CHART)
# The widgets a point cloud takes: their condition is the one its own filter understands, and what they show comes from
# the statistics QGIS keeps of it (adapters/modules/cloud_rows.py). The others read features, which a cloud has not.
CLOUD_ONLY = (CLOUD_CUT,)  # a point cloud only: nothing in them is read in features
CLOUD_KINDS = CLOUD_ONLY + (RANGE, VALUES)
CLOUD_READ = CLOUD_KINDS + (MAP_ZONE,)  # the rows that read a cloud: its widgets, and the zone drawn on the map for it
LAS = "las"  # ``coding`` of a list of values: the classes of a LiDAR point, shown by their names
PIXELS = "pixels"  # ``coding`` too: the classes of a raster (a land cover), shown by the names of its legend
CODED = (LAS, PIXELS)  # drawn as in EXPLORING, none kept is all of them
# The widgets a raster of one band takes: their condition goes into the selection of pixels FilterMate keeps of it, and
# what they show comes from its pixels (adapters/modules/raster_rows.py).
PIXEL_KINDS = (MAP_ZONE, ZONE_VALUES)  # nothing in them is read in features: a raster, or a cloud for its zone
# An orthophoto, read as it is drawn: none of its values counts, it can have several bands (``raster_rows.refusal``).
PICTURE_KINDS = (CLICKED_OBJECT, SIMILAR_OBJECTS)
RASTER_KINDS = (RANGE, VALUES) + PIXEL_KINDS + PICTURE_KINDS
NO_FEATURES = PIXEL_KINDS + CLOUD_ONLY + PICTURE_KINDS  # a vector layer takes none of them
# Widgets that show the layer; a chart filters only with a choice that Filtrer applied (``applied_pick``).
SHOWING = (STAT, CHART)
CATEGORIES, HISTOGRAM = "categories", "histogram"
CHART_MODES = (CATEGORIES, HISTOGRAM)
BARS, COLUMNS, PIE = "bars", "columns", "pie"
CHART_FORMATS = (BARS, COLUMNS, HISTOGRAM, PIE)
LAYER, SELECTION, EXTENT = "layer", "selection", "extent"
SUMMARY_SCOPES = (SELECTION, EXTENT, LAYER)
MAX_BARS = 8  # the most frequent values; the others are summed in one bar
HISTOGRAM_BINS = 10
RANGE_BINS = 24  # the bars over the bounds of a range widget, under its handles
AGGREGATES = ("count", "sum", "mean", "min", "max")
# The figures of a panel only: how many features have one of some values and what share that is (« 16, 19 % »), and how
# many there are for each feature of another layer (« 4.3 visits for a place »).
SHARE, PER = "share", "per"
PANEL_AGGREGATES = AGGREGATES + (SHARE, PER)
COUNTS = ("count", SHARE, PER)  # what needs no number in the field
SEGMENTS = "segments"  # ``look`` of a list of values: a few short ones, side by side
MOST_SEGMENTS, MOST_LETTERS = 3, 24
COMPARE = "compare"  # ``look`` of a figure: on a line, beside the same one for the whole layer
# A widget of statistics, as the Statistical Summary panel of QGIS: a custom panel only, never a widget of the dashboard
# of 5.1 (KINDS). The statistics it may show by the type of its values, in the order of that panel.
SUMMARY = "summary"
NUMBER, TEXT, DATE = "number", "text", "date"
SUMMARY_STATISTICS = {
    NUMBER: ("count", "sum", "mean", "median", "stdev", "stdev_sample", "min", "max", "range", "minority", "majority",
             "variety", "q1", "q3", "iqr", "missing"),
    TEXT: ("count", "distinct", "missing", "min", "max", "min_length", "max_length", "mean_length", "minority",
           "majority"),
    DATE: ("count", "distinct", "missing", "min", "max", "range"),
}
# What it shows when it names none, or none of the type of its values (a field whose type changed); in the order of
# the panel too, as the editor ticks them.
SUMMARY_DEFAULTS = {NUMBER: ("count", "sum", "mean", "median", "stdev", "min", "max"),
                    TEXT: ("count", "distinct", "missing", "majority"), DATE: ("count", "min", "max", "range")}
STATISTICS = tuple(dict.fromkeys(key for keys in SUMMARY_STATISTICS.values() for key in keys))
MAX_WIDGETS = 12
MAX_VALUES = 50
MAX_TITLE = 60
MAX_WIDGET_EXPRESSION = 1000
MAX_DECIMALS = 15  # what a float holds
NOTHING = "1 = 0"  # every value unticked: the layer shows nothing, as the user asked
# Why Filtrer leaves the choice of a chart out (it stays a selection): the words of the dashboard's « Filter this
# choice », translated where they are shown (context AgentWidgets).
PICK_SCOPE = "Direct filtering is available for field charts outside the map extent scope."
PICK_FIELD = "The chart field is no longer available."
PICK_INVALID = "This chart choice cannot be saved as a filter."

Quote = Callable[[Any], str]


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:  # an int beyond the largest float
        return None
    return number if math.isfinite(number) else None


def _numbers(values: Iterable[Any]) -> List[float]:
    """``_number`` of each of ``values`` that has one. 300,000 of a long layer took 0.1 s for each figure of a panel, on
    the thread of the interface (2026-12-28): when they are all plain numbers, Python goes through them by itself."""
    values = values if isinstance(values, (list, tuple)) else list(values)
    if set(map(type, values)) <= {int, float, type(None)}:
        try:
            return list(filter(math.isfinite, map(float, [value for value in values if value is not None])))
        except OverflowError:  # an int beyond the largest float
            pass
    return [number for number in map(_number, values) if number is not None]


def _rounded_as_before(value: float) -> float:
    """``value`` with the 2 decimals a range showed in FilterMate 5.1, ties away from 0 as Qt rounds them."""
    return float(Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP, context=Context(prec=400)))


def _scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def decimals(widget: Dict[str, Any]) -> int:
    """The decimals a range widget shows its bounds with: none for whole numbers, else at least 2 and enough for a
    hundredth of its span (a field between 0.001 and 0.005 is not rounded to 0), but never a step Qt 5 takes for no
    change: it compares two numbers within 1e-12 of their size as equal (qFuzzyCompare)."""
    if widget.get("integer"):
        return 0
    span = widget["maximum"] - widget["minimum"]
    places = max(2, math.ceil(2 - math.log10(span) - 1e-9)) if 0 < span < math.inf else 2  # 1e-9: 2.0000000001 is 2
    size = max(abs(widget["minimum"]), abs(widget["maximum"]))
    if size > 0:
        places = min(places, math.floor(11 - math.log10(size)))
    return max(0, min(MAX_DECIMALS, places))


def _format_number(value: float, integer: bool) -> str:
    return str(int(round(value))) if integer else repr(float(value))


def _range_bounds(widget: Dict[str, Any], quote_field: Quote) -> Tuple[str, str]:
    """What a range widget writes for each of its bounds ("" at an end of its field: it asks nothing there)."""
    field = quote_field(widget["field"]) if widget.get("field") else ""
    integer = widget.get("integer", False)
    low = f"{field} >= {_format_number(widget['low'], integer)}" if widget["low"] > widget["minimum"] else ""
    high = f"{field} <= {_format_number(widget['high'], integer)}" if widget["high"] < widget["maximum"] else ""
    return low, high


def _checked(entry: Dict[str, Any], clean: Callable) -> Dict[str, Any]:
    """A constructor used directly by a tab observes the same checks as a dashboard constructor."""
    result = clean(entry, entry)
    if result is None:
        raise WidgetError("This widget could not be made.")
    return result


def make_range(entry: Dict[str, Any], minimum: Any = None, maximum: Any = None, integer: bool = False, **_args) -> Dict[str, Any]:
    """Construct the type-specific fields without changing the supplied base row."""
    entry = dict(entry)
    field = entry["field"]
    low, high = _number(minimum), _number(maximum)
    if low is None or high is None:
        raise WidgetError(f"{field!r} has no numeric values among the features shown: a range needs numbers.")
    if low == high:
        raise WidgetError(f"Every feature shown has the same value of {field!r} ({low:g}): nothing to choose.")
    places = decimals({"integer": integer, "minimum": low, "maximum": high})
    if round(low, places) == round(high, places):  # the two ends of the box would be one number
        raise WidgetError(f"The values of {field!r} shown differ by too little for a range ({low!r} to {high!r}).")
    entry.update(minimum=low, maximum=high, low=low, high=high, integer=bool(integer))
    return _checked(entry, clean_range)


def clean_range(widget: Dict[str, Any], base: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Read the fields of a stored row, or refuse a damaged description."""
    out = dict(base)
    low, high = _number(widget.get("minimum")), _number(widget.get("maximum"))
    if low is None or high is None or low > high or not out["field"]:
        return None
    start, end = _number(widget.get("low")), _number(widget.get("high"))
    start = low if start is None else min(max(start, low), high)
    end = high if end is None else min(max(end, start), high)
    if not widget.get("integer"):  # a bound at an end, saved rounded by FilterMate 5.1 (0.125 saved 0.13)
        start = low if start == _rounded_as_before(low) else start
        end = high if end == _rounded_as_before(high) else end
    out.update(minimum=low, maximum=high, low=start, high=end,
               integer=bool(widget.get("integer")))
    return out


def summary_range(widget: Dict[str, Any], share_values: bool) -> Dict[str, Any]:
    """The type-specific fields the model may see."""
    row = {}
    if share_values:
        # Unshared, the selection stays out: on creation it is the field extremes (audit of 2026-11-24).
        row.update(low=widget["low"], high=widget["high"])
    return row


def side_by_side(values: Any) -> bool:
    """Whether values are few and short enough to stand side by side with their counts (``SEGMENTS``)."""
    return 1 < len(values) <= MOST_SEGMENTS and sum(len(str(value)) for value in values) <= MOST_LETTERS


def make_values(entry: Dict[str, Any], values: Optional[Iterable[Any]] = None, coding: str = "", look: str = "",
                labels: Optional[Mapping[str, str]] = None, chosen: Optional[Iterable[Any]] = None,
                **_args) -> Dict[str, Any]:
    """Construct the type-specific fields without changing the supplied base row.

    Args:
        chosen: The values ticked, those of a list that becomes this one (« Change to »); all of them by default.
        coding: What the values are codes of (``LAS``, ``PIXELS``), for the widget to show their names; "" for plain
            values.
        labels: The names of the classes of a raster (``PIXELS``), by their code written as a text.
        look: ``SEGMENTS`` for a few short values side by side.
    """
    entry = dict(entry)
    field = entry["field"]
    found = [value for value in (values or ()) if _scalar(value)]
    if not found:
        raise WidgetError(f"{field!r} has no values among the features shown.")
    if len(found) > MAX_VALUES:
        raise WidgetError(f"{field!r} takes more than {MAX_VALUES} values: use a range widget, or filter first.")
    ordered = sorted(found, key=lambda value: (value is None, type(value).__name__, value if value is not None else 0))
    wanted = list(chosen or ())
    ticked = [value for value in ordered if value in wanted]
    # None of them among the values read (gone, or filtered out by another panel): all ticked, as a new list is; none
    # ticked would keep no feature
    entry.update(values=ordered, chosen=ticked or list(ordered))
    if coding:
        entry["coding"] = coding
    if labels:
        entry["labels"] = dict(labels)
    entry["look"] = look
    return _checked(entry, clean_values)


def clean_values(widget: Dict[str, Any], base: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Read the fields of a stored row, or refuse a damaged description."""
    out = dict(base)
    values = widget.get("values")
    if not isinstance(values, list) or not values or not out["field"]:
        return None
    values = [value for value in values if _scalar(value)][:MAX_VALUES]
    chosen = widget.get("chosen")
    chosen = list(values) if not isinstance(chosen, list) else [value for value in chosen if value in values]
    out.update(values=values, chosen=chosen)
    if widget.get("coding") in CODED:
        # shown as in EXPLORING: no class kept is all of them
        out.update(coding=widget["coding"], chosen=chosen or list(values))
        if widget["coding"] == PIXELS:
            labels = widget.get("labels")
            labels = labels if isinstance(labels, dict) else {}
            out["labels"] = {str(value): str(labels.get(str(value)) or value)[:MAX_TITLE] for value in values}
    elif widget.get("look") == SEGMENTS and side_by_side(values):
        out["look"] = SEGMENTS
    else:
        out.pop("look", None)
    return out


def summary_values(widget: Dict[str, Any], share_values: bool) -> Dict[str, Any]:
    """The type-specific fields the model may see."""
    row = {}
    row.update(values=len(widget["values"]), ticked=len(widget["chosen"]))
    return row


def _widget_expression(widget: Dict[str, Any], key: str) -> str:
    value = widget.get(key)
    if isinstance(value, str) and len(value) <= MAX_WIDGET_EXPRESSION:
        return value.strip()
    return ""


def make_stat(entry: Dict[str, Any], aggregate: str = "", scope: str = "", data_expression: str = "",
              among: Any = None, per: Any = None, look: str = "", **_args) -> Dict[str, Any]:
    """Construct the type-specific fields without changing the supplied base row.

    Args:
        among: For ``SHARE``, the values of the field to count.
        per: For ``PER``, the other layer: ``{"layer_id", "layer_name"}``.
        look: ``COMPARE``, or "" for the figure alone.
    """
    entry = dict(entry)
    field = entry["field"]
    aggregate = aggregate or "count"
    if aggregate not in PANEL_AGGREGATES:
        raise WidgetError(f"aggregate must be one of {', '.join(PANEL_AGGREGATES)}.")
    if aggregate not in COUNTS and not (field or data_expression):
        raise WidgetError(f"{aggregate} needs a numeric field or expression.")
    if aggregate == SHARE and not (field and isinstance(among, (list, tuple)) and among):
        raise WidgetError("share needs a field, and the values of it to count (among).")
    if aggregate == PER and not (isinstance(per, dict) and per.get("layer_id")):
        raise WidgetError("per needs the other layer.")
    if aggregate == PER and per["layer_id"] == entry.get("layer_id"):
        raise WidgetError("per counts the features of a layer for each one of another layer.")
    if look not in ("", COMPARE):
        raise WidgetError(f"look must be {COMPARE}, or empty.")
    entry.update(aggregate=aggregate, scope=scope, data_expression=data_expression, among=among, per=per, look=look)
    return _checked(entry, clean_stat)


def clean_stat(widget: Dict[str, Any], base: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Read the fields of a stored row, or refuse a damaged description."""
    out = dict(base)
    aggregate = widget.get("aggregate") or "count"
    expression = _widget_expression(widget, "data_expression") if aggregate not in COUNTS else ""
    if aggregate not in PANEL_AGGREGATES or (aggregate not in COUNTS and not (out["field"] or expression)):
        return None
    out.update(aggregate=aggregate)
    if expression:
        out.update(field="", data_expression=expression)
    if aggregate == SHARE:
        among = widget.get("among")
        among = list(dict.fromkeys(value for value in among if _scalar(value))) if isinstance(
            among, (list, tuple)) else []
        if not out["field"] or not among:
            return None
        out["among"] = among[:MAX_VALUES]
    if aggregate == PER:
        per = widget.get("per")
        if not isinstance(per, dict) or not isinstance(per.get("layer_id"), str) or not per["layer_id"]:
            return None
        out.update(field="", per={"layer_id": per["layer_id"], "layer_name": str(per.get("layer_name") or "")})
    if widget.get("look") == COMPARE:
        out["look"] = COMPARE
    if widget.get("scope") in (LAYER, EXTENT) and aggregate != PER:
        out["scope"] = widget["scope"]
    return out


def summary_stat(widget: Dict[str, Any], share_values: bool) -> Dict[str, Any]:
    """The type-specific fields the model may see."""
    row = {"aggregate": widget["aggregate"], "scope": widget.get("scope", SELECTION)}
    if widget.get("data_expression"):
        row["data_expression"] = widget["data_expression"]
    if widget.get("among"):
        row["among"] = list(widget["among"]) if share_values else len(widget["among"])
    if widget.get("per"):
        row["per"] = widget["per"]["layer_name"]
    if widget.get("look"):
        row["look"] = widget["look"]
    return row


def make_summary(entry: Dict[str, Any], statistics: Any = None, scope: str = "", data_expression: str = "",
                 value_type: str = "", **_args) -> Dict[str, Any]:
    """Construct the type-specific fields without changing the supplied base row.

    Args:
        statistics: Keys of ``STATISTICS`` in the order to show them; none: ``SUMMARY_DEFAULTS`` of its values.
        value_type: ``NUMBER``, ``TEXT`` or ``DATE`` of its field when the caller knows it: a statistic of another
            type is refused (the model asked a median of a text). An expression is known only once read.
    """
    entry = dict(entry)
    if not (entry["field"] or data_expression):
        raise WidgetError("A statistics widget needs a field or expression.")
    if statistics is None:
        statistics = []
    if not isinstance(statistics, (list, tuple)) or not all(isinstance(key, str) for key in statistics):
        raise WidgetError("statistics must be a list of names of statistics.")
    allowed = SUMMARY_STATISTICS.get(value_type, STATISTICS)
    refused = [key for key in statistics if key not in allowed]
    if refused:
        kind = f"a {value_type} field" if value_type in SUMMARY_STATISTICS else "a widget"
        named = ", ".join(key[:40] for key in refused[:5])
        raise WidgetError(f"Not statistics of {kind}: {named}. Choose among {', '.join(allowed)}.")
    entry.update(statistics=list(dict.fromkeys(statistics)), scope=scope, data_expression=data_expression)
    return _checked(entry, clean_summary)


def clean_summary(widget: Dict[str, Any], base: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Read the fields of a stored row, or refuse a damaged description; a statistic this version does not know is
    left out (the widget shows the others, or its defaults)."""
    out = dict(base)
    expression = _widget_expression(widget, "data_expression")
    if not (out["field"] or expression):
        return None
    statistics = widget.get("statistics")
    known = [key for key in statistics if key in STATISTICS] if isinstance(statistics, list) else []
    out.update(statistics=list(dict.fromkeys(known)))
    if expression:
        out.update(field="", data_expression=expression)
    if widget.get("scope") in (LAYER, EXTENT):
        out["scope"] = widget["scope"]
    return out


def summary_summary(widget: Dict[str, Any], share_values: bool) -> Dict[str, Any]:
    """The type-specific fields the model may see: what it shows, never a value it read (none is stored)."""
    row = {"statistics": list(widget["statistics"]) or "default", "scope": widget.get("scope") or SELECTION}
    if widget.get("data_expression"):
        row["data_expression"] = widget["data_expression"]
    return row


def summary_keys(widget: Dict[str, Any], value_type: str) -> Tuple[str, ...]:
    """The statistics a summary widget shows, in order, for values of ``value_type``: those it names of that type,
    else the defaults of the type; before its values are read (``value_type`` ""), those it names, else a count."""
    named = widget.get("statistics") or []
    allowed = SUMMARY_STATISTICS.get(value_type)
    if allowed is None:
        return tuple(named) or ("count",)
    return tuple(key for key in named if key in allowed) or SUMMARY_DEFAULTS[value_type]


def chart_format(widget: Dict[str, Any]) -> str:
    return HISTOGRAM if widget.get("mode") == HISTOGRAM else widget.get("shape", BARS)


def make_chart(entry: Dict[str, Any], numeric: bool = False, shape: str = "", scope: str = "",
               data_expression: str = "", label_expression: str = "", **_args) -> Dict[str, Any]:
    """Construct the type-specific fields without changing the supplied base row."""
    entry = dict(entry)
    field = entry["field"]
    if not (field or data_expression):
        raise WidgetError("A chart needs a field or expression.")
    if shape and shape not in CHART_FORMATS:
        raise WidgetError(f"shape must be one of {', '.join(CHART_FORMATS)}.")
    if shape == HISTOGRAM and not (numeric or data_expression):
        raise WidgetError("A histogram needs a numeric field.")
    mode = HISTOGRAM if shape == HISTOGRAM or (not shape and numeric) else CATEGORIES
    entry.update(mode=mode, shape=shape, scope=scope, data_expression=data_expression, label_expression=label_expression)
    return _checked(entry, clean_chart)


def clean_chart(widget: Dict[str, Any], base: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Read the fields of a stored row, or refuse a damaged description."""
    out = dict(base)
    mode = widget.get("mode")
    expression = _widget_expression(widget, "data_expression")
    if mode not in CHART_MODES or not (out["field"] or expression):
        return None
    out.update(mode=mode)
    if expression:
        out.update(field="", data_expression=expression)
    if mode == CATEGORIES and widget.get("shape") in (COLUMNS, PIE):
        out["shape"] = widget["shape"]
    label = _widget_expression(widget, "label_expression")
    if label:
        out["label_expression"] = label
    if widget.get("scope") in (LAYER, EXTENT):
        out["scope"] = widget["scope"]
    applied = clean_chart_filter(widget.get("applied_pick"))
    if applied and out["field"]:
        out["applied_pick"] = applied
    return out


def clean_chart_filter(pick):
    """Validate a chart choice before applying it as a persistent condition."""
    if not isinstance(pick, dict):
        return None
    if "low" in pick or "high" in pick:
        low, high = _number(pick.get("low")), _number(pick.get("high"))
        if low is not None and high is not None and low <= high:
            return dict(low=low, high=high, last=pick.get("last") is True)
        return None
    values, named = pick.get("values", []), pick.get("named", [])
    for entries in (values, named):
        if not isinstance(entries, list) or len(entries) > MAX_VALUES:
            return None
        if any(not _scalar(value) or isinstance(value, float) and not math.isfinite(value) for value in entries):
            return None
    others = pick.get("others") is True
    if values or others:
        return dict(values=list(values), named=list(named), others=others)
    return None


def pick_criterion(row) -> tuple:
    """What the condition of a chart's choice depends on (its kind, layer, field, mode, scope, expression): while it
    stays, the choice the chart applied stays its own; its title, shape or labels do not count."""
    return (row.get("kind"), row.get("layer_id"), row.get("field") or "", row.get("mode"),
            row.get("scope") or SELECTION, row.get("data_expression") or "")


def pick_refusal(row, field_refusal) -> str:
    """Why Filtrer leaves out the choice of the chart ``row``, which stays a selection; "" when it writes it.

    Args:
        row: A chart.
        field_refusal: ``field_refusal(row)``: ``PICK_FIELD`` when its layer or its field is gone, ``PICK_INVALID``
            when no condition finds again the values of its field (not one of the provider, a date and time), "".
    """
    # Over the map extent, the bars count the features in view: a condition would keep them everywhere.
    if row.get("scope") == EXTENT or row.get("data_expression"):
        return PICK_SCOPE
    if not row.get("field"):
        return PICK_FIELD
    return field_refusal(row)


def picked_rows(rows, picks, field_refusal):
    """The rows of a panel once Filtrer takes the choice each of its charts shows: the choice becomes what the chart
    applies (``applied_pick``, frozen by ``clean_chart_filter``), a chart without one applies nothing.

    A chart that is off keeps what it had, as its control cannot be clicked; so does a chart whose choice no
    condition can say (``pick_refusal``): its click stays a selection, as before Filtrer took choices, and it holds
    back neither the other rows nor what it applied (its layer gone, it keeps it, as a row off).

    Args:
        rows: The rows of the panel.
        picks: ``{row id: choice}`` of its charts that have one.
        field_refusal: As for ``pick_refusal``.
    """
    result = []
    for row in rows:
        pick = picks.get(row.get("id"))
        if (row.get("kind") != CHART or not row.get("on", True) or pick is None and not row.get("applied_pick")
                or pick_refusal(row, field_refusal)):
            result.append(row)
            continue
        criterion = clean_chart_filter(pick) if pick is not None else None
        if pick is not None and criterion is None:
            result.append(row)
            continue
        row = {key: value for key, value in row.items() if key != "applied_pick"}
        if criterion is not None:
            row["applied_pick"] = criterion
        result.append(row)
    return result


def left_pick(rows, picks, field_refusal) -> str:
    """Why the choice a chart of the panel shows stays a selection that Filtrer leaves out (the first such chart
    that is on, ``pick_refusal``), "" when Filtrer takes every choice shown."""
    for row in rows:
        pick = picks.get(row.get("id"))
        if row.get("kind") == CHART and row.get("on", True) and pick is not None:
            refusal = pick_refusal(row, field_refusal) or ("" if clean_chart_filter(pick) else PICK_INVALID)
            if refusal:
                return refusal
    return ""


def summary_chart(widget: Dict[str, Any], share_values: bool) -> Dict[str, Any]:
    """The type-specific fields the model may see."""
    row = {"mode": widget["mode"], "shape": chart_format(widget), "scope": widget.get("scope", SELECTION)}
    row.update({key: widget[key] for key in ("data_expression", "label_expression") if widget.get(key)})
    if widget.get("applied_pick"):
        row["filters"] = True  # its choice filters the layer; a chart without one weighs as before
    return row


def condition_range(widget: Dict[str, Any], quote_field: Quote, quote_value: Quote) -> str:
    """The quoted expression this filtering row asks of its layer."""
    return " AND ".join(part for part in _range_bounds(widget, quote_field) if part)


def condition_chart(widget: Dict[str, Any], quote_field: Quote, quote_value: Quote) -> str:
    """The quoted expression the choice a chart applied asks of its layer, as the dashboard writes it; "" without
    one: a chart without a choice filters nothing."""
    pick = widget.get("applied_pick")
    return pick_expression(widget["field"], pick, quote_field, quote_value) if pick and widget.get("field") else ""


def condition_values(widget: Dict[str, Any], quote_field: Quote, quote_value: Quote) -> str:
    """The quoted expression this filtering row asks of its layer."""
    field = quote_field(widget["field"]) if widget.get("field") else ""
    chosen, values = widget["chosen"], widget["values"]
    if set(chosen) == set(values):
        return ""
    if not chosen:
        return NOTHING
    if widget.get("coding") == LAS and 2 * len(set(chosen)) > len(set(values)):
        # The classes listed are those QGIS saw in a sample of the cloud: keeping most of them leaves out those
        # left out, not the rare ones the sample missed (a bridge deck, a virtual point).
        left = [value for value in values if value not in chosen]
        return f"{field} NOT IN ({', '.join(quote_value(value) for value in left)})"
    listed = [value for value in chosen if value is not None]
    parts = [f"{field} IN ({', '.join(quote_value(value) for value in listed)})"] if listed else []
    if None in chosen:
        parts.append(f"{field} IS NULL")
    return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"
