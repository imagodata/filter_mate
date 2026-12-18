"""What the menu of a widget changes of it in a layout session, without the editor of widgets (asked on 18/12/2026):
its height, and its type. Independent of QGIS and Qt.

A histogram, columns, a pie and the histogram of a range draw larger when they are taller: the row keeps the pixels
given beyond its own height (``height``, ``model.MOST_ROW_HEIGHT`` at most). The results show more lines instead. Bars,
a list of values, a card keep the height of what they show: they have none to give.

The values of a field show as bars, as a list to tick or as a list to choose one value; those of a number also as a
histogram or as a range. Only a widget of one field: a chart of an expression or with labels of its own, a list that
chooses a feature by its key keep to the editor.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from .choosers import LEAST_LINES, LINES, MOST_LINES
from .model import MOST_ROW_HEIGHT
from .widget_types import BARS, COLUMNS, HISTOGRAM, PIE

HEIGHT_STEP = 40  # px a click on « Taller » or « Shorter » gives or takes
MOST_HEIGHT = MOST_ROW_HEIGHT  # px beyond its own height at most
LINES_STEP = LINES  # lines of the results a click gives or takes

VALUES, PICK, RANGE = "values", "pick", "range"
SHOWN = (BARS, VALUES, PICK)  # the values of any field
NUMBERS = (HISTOGRAM, RANGE)  # those of a number


def grows(row: Mapping[str, Any]) -> bool:
    """Whether ``row`` draws larger when it is given height (``height``)."""
    kind = row.get("kind")
    if kind == "chart":
        return row.get("mode") == HISTOGRAM or row.get("shape") in (COLUMNS, PIE)
    if kind == RANGE:
        return isinstance(row.get("minimum"), (int, float)) and isinstance(row.get("maximum"), (int, float)) \
            and row["maximum"] > row["minimum"]
    return False


def resizable(row: Mapping[str, Any]) -> bool:
    """Whether the height of ``row`` can be changed: it grows, or it shows lines (the results)."""
    return grows(row) or (row.get("kind") == "results" and isinstance(row.get("lines"), int))


def _clamped(value: int, least: int, most: int) -> int:
    return max(least, min(most, int(value)))


def with_height(row: Mapping[str, Any], height: int) -> Dict[str, Any]:
    """``row`` given ``height`` pixels beyond its own (lines for the results: ``height`` is then a number of lines)."""
    out = dict(row)
    if row.get("kind") == "results":
        out["lines"] = _clamped(height, LEAST_LINES, MOST_LINES)
        return out
    out.pop("height", None)
    height = _clamped(height, 0, MOST_HEIGHT)
    if height:
        out["height"] = height
    return out


def size_of(row: Mapping[str, Any]) -> int:
    """What ``with_height`` takes: the pixels given, or the lines of the results."""
    if row.get("kind") == "results":
        return int(row.get("lines") or LINES)
    height = row.get("height")
    return height if isinstance(height, int) and not isinstance(height, bool) else 0


def resized(row: Mapping[str, Any], steps: int) -> Optional[Dict[str, Any]]:
    """``row`` taller by ``steps`` clicks (shorter when negative); None when it cannot be, or is at its limit."""
    if not resizable(row):
        return None
    step = LINES_STEP if row.get("kind") == "results" else HEIGHT_STEP
    out = with_height(row, size_of(row) + steps * step)
    return None if size_of(out) == size_of(row) else out


def type_of(row: Mapping[str, Any]) -> str:
    """What the menu calls ``row``: one of SHOWN or NUMBERS, the shape of another chart; "" for a widget it does not
    change."""
    if not row.get("field") or row.get("data_expression") or row.get("label_expression"):
        return ""
    kind = row.get("kind")
    if kind in (VALUES, RANGE):
        return kind
    if kind == PICK:
        return PICK if row.get("key") == row["field"] else ""
    if kind == "chart":
        return HISTOGRAM if row.get("mode") == HISTOGRAM else row.get("shape") or BARS
    return ""


def changes(row: Mapping[str, Any], numeric: bool) -> List[str]:
    """The types ``row`` can take from its menu, its own among them when it is one; [] when it takes none.

    Args:
        numeric: Its field holds numbers.
    """
    if not type_of(row):
        return []
    return list(SHOWN + (NUMBERS if numeric else ()))


def described(row: Mapping[str, Any], to: str) -> Dict[str, Any]:
    """The arguments of ``rows.create_row`` that make ``row`` a widget of type ``to``: same layer, field and name."""
    out: Dict[str, Any] = dict(layer=row.get("layer_id", ""), field=row["field"], title=row.get("title", ""))
    if isinstance(row.get("show_title"), bool):
        out["show_title"] = row["show_title"]
    if row.get("card"):
        out["card"] = row["card"]
    if to in (BARS, HISTOGRAM):
        out.update(kind="chart", shape=to)
        if row.get("kind") == "chart" and row.get("scope"):
            out["scope"] = row["scope"]
    elif to == PICK:
        out.update(kind=PICK, key=row["field"])  # its key is its field: it chooses a value, not a feature
    else:
        out["kind"] = to
    return out
