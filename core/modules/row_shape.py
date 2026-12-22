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

from typing import Any, Dict, List, Mapping, Optional, Sequence

from .choosers import CUSTOM, LEAST_LINES, LINES, MOST_LINES, MULTIPLE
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


def only_heights(before: Optional[Mapping[str, Any]], after: Mapping[str, Any]) -> bool:
    """Whether the panel ``after`` differs from ``before`` by the heights given to its widgets alone: what they show
    is not read again from the layers (the lines of the results are, they show more features)."""
    def plain(module: Mapping[str, Any]) -> Dict[str, Any]:
        return dict(module, rows=[{key: value for key, value in row.items() if key != "height"}
                                  for row in module.get("rows", ())])
    return before is not None and before != after and plain(before) == plain(after)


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


def _among_lists(row: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> bool:
    """Whether the card of ``row`` holds another list to choose from: the lists of a card choose one under the other
    (``choosers.under``)."""
    return bool(row.get("card")) and any(other.get("id") != row.get("id") and other.get("card") == row["card"]
                                         and other.get("kind") == PICK for other in rows)


def _at_an_end(row: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> bool:
    """Whether ``row`` is first or last of the widgets of its card that follow one another: the card stays whole
    without it (``model.shared_cards``)."""
    place = next((index for index, other in enumerate(rows) if other.get("id") == row.get("id")), None)
    return place is None or not (0 < place < len(rows) - 1 and rows[place - 1].get("card") == row["card"]
                                 and rows[place + 1].get("card") == row["card"])


def described(row: Mapping[str, Any], to: str, layer: str = "", rows: Sequence[Mapping[str, Any]] = (),
              names: Optional[Mapping[str, Sequence[str]]] = None) -> Dict[str, Any]:
    """The arguments of ``rows.create_row`` that make ``row`` a widget of type ``to``: same layer, field and name.

    Args:
        layer: The id of the layer ``row`` reads now, found by its name when its own id is stale; its own by default.
        rows: The widgets of its panel, in their order. Its card stays, unless it would enter the lists of that card
            from an end of the card (it would choose under them, or they under it): it then stands beside the card.
            In the middle of its card it stays, a list among the lists, as a card cut in two would leave the lists
            of its second part out of those of the first (``choosers.under``); a list that leaves them stays too:
            what is no list cuts no list off the ones above it.
        names: Each type as it is named (``names[type][0]`` is the word shown). A name that only said its type
            (« Histogram ») is the one of the new type; a name the user wrote stays.
    """
    title = row.get("title", "")
    spellings = (names or {}).get(type_of(row), ())
    if title.strip() and title.strip().casefold() in {word.casefold() for word in spellings}:
        title = next(iter((names or {}).get(to, ())), title)
    out: Dict[str, Any] = dict(layer=layer or row.get("layer_id", ""), field=row["field"], title=title)
    if isinstance(row.get("show_title"), bool):
        out["show_title"] = row["show_title"]
    enters = to == PICK and row.get("kind") != PICK
    if row.get("card") and not (enters and _among_lists(row, rows) and _at_an_end(row, rows)):
        out["card"] = row["card"]
    if to in (BARS, HISTOGRAM):
        out.update(kind="chart", shape=to)
        if row.get("kind") == "chart" and row.get("scope"):
            out["scope"] = row["scope"]
    elif to == PICK:
        out.update(kind=PICK, key=row["field"])  # its key is its field: it chooses a value, not a feature
        out.update(_ticked_as_chosen(row))
    else:
        out["kind"] = to
        if to == VALUES and row.get("kind") == PICK and row.get("chosen") and row.get("mode") != CUSTOM:
            out["chosen"] = list(row["chosen"])  # what the list chose stays ticked (M7 of the audit of 21/12/2026)
    return out


def _ticked_as_chosen(row: Mapping[str, Any]) -> Dict[str, Any]:
    """What a list of values to tick keeps, as a list to choose from takes it: one, or several; nothing for all of
    them, which choose nothing."""
    if row.get("kind") != VALUES or not isinstance(row.get("chosen"), list):
        return {}
    ticked, every = list(row["chosen"]), list(row.get("values") or [])
    if not ticked or set(ticked) == set(every) or None in ticked:
        # Nothing to choose by: all of them. A list does not choose « no value »: with it ticked, the list keeps
        # all rather than a part (wider, and it says « All »)
        return {}
    return dict(chosen=ticked, mode=MULTIPLE) if len(ticked) > 1 else dict(chosen=ticked)
