"""What the choices of a panel say, in a few words each; independent of QGIS and Qt.

The band over the splitter names the criteria of the two panels of a duo, wherever their widgets are: a panel scrolls,
and half of the choices that make a filter may be out of view.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional

from . import model
from .choosers import CHOOSE_ONE, PERIOD
from .map_choice import MAP_CHOICE
from .map_zone import MAP_ZONE
from .raster_filter import area_text
from .shared_choice import as_read, neutral
from .spatial import chooses
from .widget_types import PIXELS

NAMED = 2  # the values written one by one; beyond, how many of them


class Criterion(NamedTuple):
    row_id: str
    text: str


def without_choice(module: Dict[str, Any], row_id: str) -> Optional[Dict[str, Any]]:
    """The row ``row_id`` choosing nothing (``model.neutral``), None when the panel has no such row. A spatial filter
    beside a list keeps what it chose by itself (``shared_choice.neutral``): it is not what the panel reads."""
    return next((row for row in neutral(module)["rows"] if row["id"] == row_id), None)


def criteria(module: Dict[str, Any], named: Optional[Callable[[Any], str]] = None,
             period: Optional[Callable[[Mapping[str, Any]], str]] = None,
             labelled: Optional[Callable[[Any, Any], str]] = None) -> List[Criterion]:
    """The choices of a panel, in the order of its rows, its charts with the bars they show (``applied_pick``). A zone
    is drawn once for all the rasters of the panel, and said once.

    Args:
        named: The name of a class of LiDAR points in the words of the user, for a list that shows names
            (``coding``); None: its code.
        period: The period a widget chose in the words of the user; None: its first and last days.
        labelled: A title and what it says in one sentence of the language of the user (« Type : 5 » in French,
            ``infrastructure.wording``); None: « Type: 5 ».
    """
    found, zoned = [], False
    # A spatial filter that reads the list of its layer is said by its title while the list chooses, as one that
    # chooses by an expression: the choice made in the row itself is not what it filters by (``shared_choice``)
    for row, still in zip(as_read(module["rows"]), as_read(model.neutral(module)["rows"])):
        if not row.get("on", True) or (row == still and not _custom(row)):
            continue
        text = _text(row, named, period, labelled or _labelled)
        if row.get("kind") == MAP_ZONE:
            text, zoned = "" if zoned else text, zoned or bool(text)
        if text:
            found.append(Criterion(row["id"], text))
    return found


def _custom(row: Mapping[str, Any]) -> bool:
    return row.get("kind") == "spatial" and row.get("mode") == "custom_selection" and chooses(row)


def _title(row: Mapping[str, Any]) -> str:
    return str(row.get("title") or row.get("label") or row.get("field") or row.get("kind") or "")


def number(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    if float(value).is_integer() and abs(value) < 1e15:
        return f"{int(value):,}".replace(",", " ")
    return f"{value:.6g}"


def _labelled(label: Any, text: Any) -> str:
    return f"{label}: {text}"


def _values(row: Mapping[str, Any], values: List[Any], total: int = 0, said: Callable[[Any], str] = number,
            labelled: Callable[[Any, Any], str] = _labelled) -> str:
    """``cafe, bar``, or ``Type: 5``, or ``Type: 3 / 4`` when the whole list is known."""
    if not values:
        return labelled(_title(row), 0)
    if len(values) <= NAMED:
        return ", ".join("NULL" if value is None else said(value) for value in values)
    return labelled(_title(row), f"{len(values)}" + (f" / {total}" if total else ""))


def _namer(row: Mapping[str, Any], named: Optional[Callable[[Any], str]]) -> Callable[[Any], str]:
    """How the values of a list are said: a class of a raster by the name its legend gives it, one of LiDAR points by
    ``named``, a plain value as it is."""
    if row.get("coding") == PIXELS:
        return lambda value: str((row.get("labels") or {}).get(str(value)) or number(value))
    return named if named is not None and row.get("coding") else number


def _days(row: Mapping[str, Any]) -> str:
    low, high = row.get("low"), row.get("high")
    return f"{low} – {high}" if low and high else f"≥ {low}" if low else f"≤ {high}"


def _text(row: Mapping[str, Any], named: Optional[Callable[[Any], str]] = None,
          period: Optional[Callable[[Mapping[str, Any]], str]] = None,
          labelled: Callable[[Any, Any], str] = _labelled) -> str:
    kind = row.get("kind")
    if kind == "range":
        low, high, least, most = (row.get(name) for name in ("low", "high", "minimum", "maximum"))
        if low is not None and high is not None and low != least and high != most:
            return f"{_title(row)} {number(low)} – {number(high)}"
        if low is not None and low != least:
            return f"{_title(row)} ≥ {number(low)}"
        return f"{_title(row)} ≤ {number(high)}" if high is not None else ""
    if kind == "values":
        return _values(row, list(row.get("chosen") or []), len(row.get("values") or []),
                       _namer(row, named), labelled)
    if kind == "pick" and row.get("mode") == "custom_selection":
        return _title(row) if row.get("expression") else ""
    if kind in CHOOSE_ONE:
        if not row.get("chosen"):
            return ""
        first = str(row.get("name") or row["chosen"][0])
        return f"{first} +{len(row['chosen']) - 1}" if len(row["chosen"]) > 1 else first
    if kind == PERIOD:
        return labelled(_title(row), (period or _days)(row))
    if kind == MAP_CHOICE:
        return labelled(_title(row), number(len(row['chosen']))) if row["chosen"] else ""
    if kind == MAP_ZONE:
        size, unit = area_text(row.get("area"))
        return " ".join(filter(None, (_title(row), size and number(float(size)), unit))) if row["wkt"] else ""
    if kind == "spatial":
        if _custom(row):
            return _title(row)
        return labelled(_title(row), len(row.get('chosen') or [])) if chooses(row) else ""
    if kind == "chart":
        picked = row.get("applied_pick") or {}
        if "low" in picked and "high" in picked:
            return f"{_title(row)} {number(picked['low'])} – {number(picked['high'])}"
        values = list(picked.get("values") or [])
        if picked.get("others"):
            return labelled(_title(row), len(values) + 1)
        return _values(row, values, labelled=labelled) if values else ""
    return ""
