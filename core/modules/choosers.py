# -*- coding: utf-8 -*-
"""The widgets of a duo that choose one thing or show it: a list to pick from, a period, the card of one feature, the
list of those left (the mockup of 16/12/2026). Custom panels only; independent of QGIS and Qt.

``pick``, ``record`` and ``results`` choose a feature by its ``key``, a field each feature has its own value of; a list
whose key is its field chooses a value instead, as « Port » among the districts written on the places.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, NamedTuple, Optional

try:
    from ...filtermate_core.filter.expression_combiner import closable
except ImportError:  # standalone evaluation imports core/ as its root, unit tests the repository root
    from filtermate_core.filter.expression_combiner import closable
from . import periods
from .errors import WidgetError
from .map_choice import MAX_KEYS, condition_map_choice
from .spatial import MAX_EXPRESSION, is_display_expression

PICK, PERIOD, RECORD, RESULTS = "pick", "period", "record", "results"
CHOOSE_ONE = (PICK, RECORD, RESULTS)
CHOOSERS = (PICK, PERIOD, RECORD, RESULTS)
CARDS = (RECORD, RESULTS)  # two views of one choice: the line clicked in the results is the one the card shows
# One widget of the catalogue (core/modules/catalogue.py, asked on 21/12/2026): « List · Card » on the widget makes one
# of the other (``switched``). What each has of its own; the one not shown keeps its part beside the row, under
# ``OTHER_VIEW``, and finds it when it is shown again. A version that does not know that key leaves it out.
OTHER_VIEW = "other_view"
OWN = {RECORD: ("fields", "subtitle", "related"), RESULTS: ("fields", "related", "sort", "descending", "lines")}
MAX_FIELDS, MAX_COLUMNS, MAX_RELATED = 12, 3, 3
MAX_AMONG = 50
MAX_NAME, MAX_FIELD, MAX_SUBTITLE = 200, 200, 2000
LEAST_LINES, LINES, MOST_LINES = 3, 5, 50
# What the results are sorted by, beside their fields: no field is named so
TITLE, RELATED = ":title", ":related"

Quote = Callable[[Any], str]


class FieldWords(NamedTuple):
    """How a field is named, and whether it holds days."""

    label: str
    date: bool = False


def _text(value: Any, most: int) -> str:
    return value.strip() if isinstance(value, str) and 0 < len(value.strip()) <= most else ""


def _plain(value: Any) -> bool:
    """A text, a number, yes or no: what a field holds and a filter can compare."""
    return isinstance(value, (str, int, float)) and value == value


def _names(values: Any, most: int) -> List[str]:
    return list(dict.fromkeys(text for text in (_text(value, MAX_FIELD) for value in values) if text))[:most] \
        if isinstance(values, (list, tuple)) else []


def _choice(stored: Dict[str, Any]) -> Dict[str, Any]:
    """The feature chosen and the name it is told by; one at most."""
    chosen = stored.get("chosen")
    chosen = [value for value in chosen if _plain(value)][:1] if isinstance(chosen, (list, tuple)) else []
    return dict(chosen=chosen, **({"name": str(stored.get("name") or "")[:MAX_NAME]} if chosen else {}))


def _related(stored: Any, own_layer: str, most: int) -> Optional[Dict[str, Any]]:
    """The layer linked to a feature that a widget tells something of; None without one."""
    if not isinstance(stored, dict) or not _text(stored.get("layer_id"), MAX_FIELD) or stored["layer_id"] == own_layer:
        return None
    found = dict(layer_id=stored["layer_id"], layer_name=str(stored.get("layer_name") or ""),
                 fields=_names(stored.get("fields"), most))
    if _text(stored.get("title"), MAX_FIELD):
        found["title"] = _text(stored["title"], MAX_FIELD)  # what the results call them
    field, among = _text(stored.get("field"), MAX_FIELD), stored.get("among")
    among = list(dict.fromkeys(value for value in among if _plain(value))) if isinstance(among, (list, tuple)) else []
    if field and among:
        found.update(field=field, among=among[:MAX_AMONG])
    return found


def _made(entry: Dict[str, Any], clean: Callable, problem: str, **stored: Any) -> Dict[str, Any]:
    row = clean(stored, entry)
    if row is None:
        raise WidgetError(problem)
    return row


# --- pick: a list to choose from -------------------------------------------------------------------


# « One · Several » (lot 5, docs/superpowers/specs/2026-12-22-widget-choisir-une-plusieurs-design.md): the words of the
# mode of a spatial filter and of the segments of EXPLORING. A list of before chooses one and has no ``mode``.
# « Expression » as the third segment: the features an expression keeps (the card « Choose » of EXPLORING, asked on
# 22/12/2026).
SINGLE, MULTIPLE, CUSTOM = "single_selection", "multiple_selection", "custom_selection"
MODES = (SINGLE, MULTIPLE, CUSTOM)
# Several, and the choices an expression set aside, are written in the project under ``several``, ``chosen`` left
# empty: a version that reads one at most sees a list where nothing is chosen, and filters nothing by it, where it
# would have filtered by the first alone, unseen.
SEVERAL = "several"
MOST_SEVERAL = MAX_KEYS  # as many as a choice on the map: an IN list written in the filter and in the project


def make_pick(entry: Dict[str, Any], key: str = "", chosen: Any = (), name: str = "", mode: str = "",
              expression: str = "", **_args: Any) -> Dict[str, Any]:
    return _made(entry, clean_pick, "A list to choose from needs a field, and the key of its layer.",
                 key=key or entry.get("field"), chosen=list(chosen or ()), name=name, mode=mode,
                 expression=expression)


def mode_of(row: Dict[str, Any]) -> str:
    return row["mode"] if row.get("mode") in (MULTIPLE, CUSTOM) else SINGLE


def _several(stored: Dict[str, Any]) -> Dict[str, Any]:
    """What a list of several chose, as the project holds it (``several``) or as a panel does (``chosen``); the name
    of the first."""
    given = stored.get(SEVERAL) if isinstance(stored.get(SEVERAL), list) else stored.get("chosen")
    chosen = _distinct(given) if isinstance(given, (list, tuple)) else []
    # A name with a choice, none without, as ``_choice``: read back, the row is the one written
    return dict(mode=MULTIPLE, chosen=chosen, **({"name": str(stored.get("name") or "")[:MAX_NAME]} if chosen else {}))


def _expression(stored: Dict[str, Any]) -> Dict[str, Any]:
    """An expression, and what One and Several had chosen, kept beside it."""
    typed = stored.get("expression")
    typed = typed.strip() if isinstance(typed, str) and len(typed.strip()) <= MAX_EXPRESSION else ""
    return dict(_several(stored), mode=CUSTOM, expression=typed)


def _distinct(values: Any) -> List[Any]:
    """Each value a field holds once, in the order given; yes and no among them (``_plain``). More than
    ``MOST_SEVERAL`` are none: cut, the list would filter other features than those the user saw ticked
    (``map_choice.clean_map_choice``), and none keeps all of them, as the list says."""
    found = list(dict.fromkeys(value for value in values if _plain(value)))
    return found if len(found) <= MOST_SEVERAL else []


def clean_pick(stored: Dict[str, Any], entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    key = _text(stored.get("key"), MAX_FIELD)
    if not key or not entry.get("field"):
        return None
    mode = mode_of(stored)
    return dict(entry, key=key, **(_several(stored) if mode == MULTIPLE else _expression(stored) if mode == CUSTOM
                                   else _choice(stored)))


def stored_pick(row: Dict[str, Any]) -> Dict[str, Any]:
    """``row`` as the project holds it (``SEVERAL``); ``clean_pick`` reads it back as it was."""
    if row.get("kind") != PICK or mode_of(row) == SINGLE:
        return row
    return dict(row, chosen=[], **{SEVERAL: list(row.get("chosen") or [])})


def with_mode(row: Dict[str, Any], mode: str) -> Dict[str, Any]:
    """``row`` choosing one or several: what was chosen stays, the first alone when it goes to one."""
    if mode_of(row) == mode:
        return row
    if mode in (MULTIPLE, CUSTOM):
        # The expression is of « Expression » alone: the project keeps none beside several (``_several``)
        out = {field: value for field, value in row.items() if field != "expression"}
        return dict(out, mode=mode, **({"expression": ""} if mode == CUSTOM else {}))
    out = {field: value for field, value in row.items() if field not in ("mode", "expression")}
    out["chosen"] = list(row.get("chosen") or [])[:1]
    if not out["chosen"]:
        out.pop("name", None)
    return out


def choose_several(row: Dict[str, Any], keys: Any, name: str = "") -> Dict[str, Any]:
    """``row`` with these ticked, in this order; ``name`` is that of the first."""
    out = {field: value for field, value in row.items() if field != "name"}
    out["chosen"] = _distinct(keys or ())
    return dict(out, name=str(name or "")[:MAX_NAME]) if out["chosen"] else out


def condition_one(row: Dict[str, Any], quote_field: Quote, quote_value: Quote) -> str:
    """The feature (or the value) chosen, or those, or the expression; "" for none."""
    if row.get("kind") == PICK and mode_of(row) == CUSTOM:
        return f"({closable(row['expression'])})" if filters_by_expression(row) else ""
    return condition_map_choice(dict(row, field=row["key"]), quote_field, quote_value)


def filters_by_expression(row: Dict[str, Any]) -> bool:
    """Whether a list on « Expression » filters: a field alone, or a display function, keeps every feature, as in
    EXPLORING (``spatial.is_display_expression``)."""
    return mode_of(row) == CUSTOM and not is_display_expression(row.get("expression") or "")


def summary_pick(row: Dict[str, Any], share_values: bool) -> Dict[str, Any]:
    told = dict(field=row["field"], key=row["key"], chosen=_told(row, share_values))
    if row.get("kind") == PICK and mode_of(row) == MULTIPLE:
        told.update(mode=MULTIPLE, chosen=(list(row["chosen"]) if share_values else len(row["chosen"]))
                    if row.get("chosen") else None)
    elif row.get("kind") == PICK and mode_of(row) == CUSTOM:
        # Its values are those it compares, not told when they are not shared (``spatial.summary_spatial``)
        told.update(mode=CUSTOM, chosen=None, expression=row.get("expression", "") if share_values else "")
    return told


def _told(row: Dict[str, Any], share_values: bool) -> Any:
    return (row.get("name") or row["chosen"][0] if share_values else 1) if row.get("chosen") else None


def by_value(row: Dict[str, Any]) -> bool:
    """Whether a list chooses a value several features may have, not one feature."""
    return row.get("kind") == PICK and row.get("key") == row.get("field")


# --- period: the dates of a field ------------------------------------------------------------------


def make_period(entry: Dict[str, Any], low: Any = None, high: Any = None, preset: str = "", **_args: Any
                ) -> Dict[str, Any]:
    return _made(entry, clean_period, "A period needs a field of dates.", low=low, high=high, preset=preset)


def clean_period(stored: Dict[str, Any], entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """« 30 days » is the last thirty whenever the panel is read: its days are counted again from today, and Filter
    writes them when they changed."""
    if not entry.get("field"):
        return None
    low, high = periods.day_of(stored.get("low")), periods.day_of(stored.get("high"))
    if low and high and low > high:
        low, high = high, low
    if (low or high) and stored.get("preset") in periods.PRESETS:
        low, high = periods.bounds(stored["preset"], periods.today())
        return dict(entry, low=low, high=high, preset=stored["preset"])
    return dict(entry, low=low, high=high)


def condition_period(row: Dict[str, Any], quote_field: Quote, quote_value: Quote) -> str:
    """Up to the end of the last day: a date and time of that day is in the period."""
    field = quote_field(row["field"])
    parts = [f"{field} >= {quote_value(row['low'])}"] if row.get("low") else []
    if row.get("high"):
        parts.append(f"{field} < {quote_value(periods.after(row['high']))}")
    return " AND ".join(parts)


def summary_period(row: Dict[str, Any], share_values: bool) -> Dict[str, Any]:
    told = dict(field=row["field"], chosen=bool(row.get("low") or row.get("high")))
    if share_values:
        told.update(low=row.get("low"), high=row.get("high"))
    return told


# --- record: one feature ---------------------------------------------------------------------------


def make_record(entry: Dict[str, Any], key: str = "", fields: Any = (), subtitle: str = "", related: Any = None,
                chosen: Any = (), name: str = "", **_args: Any) -> Dict[str, Any]:
    return _made(entry, clean_record, "The card of a feature needs a field for its title, and the unique key of its "
                 "layer.", key=key, fields=list(fields or ()), subtitle=subtitle, related=related,
                 chosen=list(chosen or ()), name=name)


def clean_record(stored: Dict[str, Any], entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    key = _text(stored.get("key"), MAX_FIELD)
    if not key or not entry.get("field"):
        return None
    row = dict(entry, key=key, fields=_names(stored.get("fields"), MAX_FIELDS), **_choice(stored))
    return _with_other(_completed(row, stored, MAX_RELATED), stored, RESULTS)


def _completed(row: Dict[str, Any], stored: Dict[str, Any], most: int) -> Dict[str, Any]:
    subtitle, related = _text(stored.get("subtitle"), MAX_SUBTITLE), _related(
        stored.get("related"), row.get("layer_id", ""), most)
    row.update({name: value for name, value in (("subtitle", subtitle), ("related", related)) if value})
    return row


def summary_record(row: Dict[str, Any], share_values: bool) -> Dict[str, Any]:
    told = dict(field=row["field"], fields=list(row["fields"]), chosen=_told(row, share_values))
    if row.get("related"):
        told["related"] = row["related"]["layer_name"]
    return told


# --- results: the features left --------------------------------------------------------------------


def make_results(entry: Dict[str, Any], key: str = "", fields: Any = (), related: Any = None, sort: str = "",
                 descending: Any = None, lines: int = LINES, chosen: Any = (), name: str = "",
                 **_args: Any) -> Dict[str, Any]:
    """``sort``: ``TITLE``, ``RELATED`` or one of ``fields``; by what is linked when nothing is said, the most first."""
    sort = sort or (RELATED if related else TITLE)
    descending = sort != TITLE if descending is None else descending
    return _made(entry, clean_results, "The results need a field for their names, and the unique key of their layer.",
                 key=key, fields=list(fields or ()), related=related, sort=sort, descending=descending, lines=lines,
                 chosen=list(chosen or ()), name=name)


def clean_results(stored: Dict[str, Any], entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    key = _text(stored.get("key"), MAX_FIELD)
    if not key or not entry.get("field"):
        return None
    # The field of the names is the first column already: listed again, it stood twice (an agent did, 18/12/2026)
    columns = [name for name in _names(stored.get("fields"), MAX_FIELDS) if name != entry["field"]][:MAX_COLUMNS]
    row = _completed(dict(entry, key=key, fields=columns, **_choice(stored)), stored, 0)
    row.pop("subtitle", None)
    sort, lines = stored.get("sort"), stored.get("lines")
    if not isinstance(sort, str):
        sort = TITLE  # a list, a dict: no name of a field. Looked up, it stopped every panel of the project opening
    if sort not in row["fields"]:
        sort = {"title": TITLE, "related": RELATED}.get(sort, sort)  # as they were first written
    row["sort"] = sort if sort in row["fields"] or sort == RELATED and row.get("related") else TITLE
    row["descending"] = bool(stored.get("descending"))
    row["lines"] = max(LEAST_LINES, min(MOST_LINES, lines)) if isinstance(lines, int) and not isinstance(
        lines, bool) else LINES
    return _with_other(row, stored, RECORD)


def summary_results(row: Dict[str, Any], share_values: bool) -> Dict[str, Any]:
    told = summary_record(row, share_values)
    told.update(sort=row["sort"].lstrip(":"), descending=row["descending"])
    return told


# --- the results and the card: two views of one widget ----------------------------------------------


def other(kind: str) -> str:
    return RESULTS if kind == RECORD else RECORD


def own(row: Dict[str, Any]) -> Dict[str, Any]:
    """What the results, or the card, have that the other view has not, or not alike (``OWN``)."""
    return {name: row[name] for name in OWN.get(row.get("kind"), ()) if name in row}


def _with_other(row: Dict[str, Any], stored: Dict[str, Any], wanted: str) -> Dict[str, Any]:
    """``row`` with what its other view keeps beside it (``OTHER_VIEW``), read as that view is: its bounds are those
    of a row of that kind."""
    kept = stored.get(OTHER_VIEW)
    if not isinstance(kept, dict):
        return row
    clean = clean_record if wanted == RECORD else clean_results
    made = clean({**{name: kept[name] for name in OWN[wanted] if name in kept}, "key": row["key"]},
                 dict(kind=wanted, layer_id=row.get("layer_id", ""), field=row["field"]))
    if made is not None:
        row[OTHER_VIEW] = own(made)
    return row


def switched(row: Dict[str, Any]) -> Dict[str, Any]:
    """The results as the card of a feature, the card as the results: the other view of the same choice.

    The feature chosen, the field of its names, its key, its title and what only shows the row stay. What the view
    left has of its own is kept beside the other one (``OTHER_VIEW``) and comes back with it; a view never shown
    starts with what the two have alike, the fields and the linked layer, and the order of new results.
    """
    kind = row["kind"]
    wanted = other(kind)
    rest = {name: value for name, value in row.items() if name not in OWN[kind] + (OTHER_VIEW,)}
    kept = row.get(OTHER_VIEW)
    if not isinstance(kept, dict):
        kept = dict(fields=list(row.get("fields") or ()), related=row.get("related"))
        if wanted == RESULTS:
            sort = RELATED if kept["related"] else TITLE
            kept.update(sort=sort, descending=sort != TITLE, lines=LINES)
    clean = clean_record if wanted == RECORD else clean_results
    made = clean({**kept, "key": row["key"], "chosen": row.get("chosen"), "name": row.get("name")},
                 dict(rest, kind=wanted))
    if made is None:
        raise WidgetError("Only the results and the card of a feature are two views of one widget.")
    made[OTHER_VIEW] = own(row)
    return made


def turned(old: Optional[Dict[str, Any]], new: Dict[str, Any]) -> bool:
    """Whether ``new`` is ``old`` shown as its other view (``switched``): nothing is chosen then, nothing waits for
    Filter."""
    return (old is not None and old.get("kind") in CARDS and new.get("kind") == other(old["kind"])
            and old.get("id") == new.get("id") and same_choice(old, new) and old.get("field") == new.get("field")
            and old.get("chosen") == new.get("chosen"))


# --- what they read together -----------------------------------------------------------------------


def same_choice(row: Dict[str, Any], other: Dict[str, Any]) -> bool:
    """Whether two widgets show one choice: the results and the card of a feature of the same layer."""
    return (row.get("kind") in CARDS and other.get("kind") in CARDS and row.get("layer_id") == other.get("layer_id")
            and row.get("key") == other.get("key"))


def under(row: Dict[str, Any], rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The lists under ``row`` in the same card: its district chosen, the places to choose from are those of it. What
    they chose says nothing of the districts to choose from, and goes when another one is chosen."""
    if row.get("kind") != PICK or not row.get("card"):
        return []
    place = next((index for index, other in enumerate(rows) if other.get("id") == row.get("id")), len(rows))
    found = []
    for other in rows[place + 1:]:
        if other.get("card") != row["card"]:
            break
        if other.get("kind") == PICK:
            found.append(other)
    return found


def other_views(row: Dict[str, Any], rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The results and the cards that show the choice of ``row`` and hold one of their own: a feature is chosen in one
    of them, the others follow it and ask nothing else."""
    return [other for other in rows if other.get("id") != row.get("id") and same_choice(row, other)
            and other.get("chosen")]


def choose(row: Dict[str, Any], key: Any = None, name: str = "") -> Dict[str, Any]:
    """``row`` with another choice; None for none."""
    row = {field: value for field, value in row.items() if field != "name"}
    return dict(row, chosen=[key], name=str(name)[:MAX_NAME]) if key is not None else dict(row, chosen=[])


def search_base(text: str, own: Any, written: Any) -> str:
    """The filter ``text`` a list too large to read searches in: without its own condition ``own`` when the filter
    holds it, the other choices of its panel kept (the places of the district chosen); else without all the panel
    ``written`` there, as its figures read it (its choice waits for Filter)."""
    from ..agent.widgets import conjuncts, recomposed
    held = set(conjuncts(text))
    own, written = tuple(own or ()), tuple(written or ())
    parts = own if own and all(part in held for part in own) else written
    return recomposed(text, parts, ()) if parts else text
