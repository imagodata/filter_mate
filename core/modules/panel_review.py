# -*- coding: utf-8 -*-
"""What FilterMate remarks of a custom panel as it stands (26/12/2026): beside what describe_module reads of it.

With each request the agent is sent the custom tabs by their ids, kinds and titles (core/agent/request_context.py).
To say what would make a panel better it needs more: the field of each widget, its settings, and what whoever
designs panels sees at a glance. This module sees the latter. Facts of the panel, counted and compared, never an
opinion on its subject: too many widgets for a dock, what chooses under what it changes, two widgets that filter
one field, a name twice, a widget named by its field, a layer gone, a filter turned off, nothing that counts.

Each remark names the widgets it is about by their ids: the agent proposes one change for each, one at a time
(skills/panel-review). The words are for the model, in English, as the notes of the other tools of the panels.

Pure: the layers that are gone are told by the caller (adapters/agent/modules_tools.py).
"""
from __future__ import annotations

from typing import Any, Collection, Dict, List, Mapping, Optional, Sequence, Tuple

from . import choosers, kinds, model, split
from . import widget_types as builtin

DOCK_SHOWS = 6  # the widgets a dock shows without scrolling (skills/panel-design); one more and a split is proposed
MOST_REMARKS = 8  # what one reading says: a review is a few changes, one at a time
MOST_NAMED = 4  # the widgets one remark names; the others are counted

# What a widget is for, in the order a panel reads from the top (skills/panel-design, « One panel, one question »)
CHOOSES, COUNTS, DRAWS = 0, 1, 2
_PART = {builtin.RANGE: CHOOSES, builtin.VALUES: CHOOSES, choosers.PICK: CHOOSES, choosers.PERIOD: CHOOSES,
         "spatial": CHOOSES, "cross": CHOOSES, "stat": COUNTS, builtin.SUMMARY: COUNTS,
         builtin.CHART: DRAWS, choosers.RECORD: DRAWS, choosers.RESULTS: DRAWS}
_WORDS = {CHOOSES: "chooses", COUNTS: "a figure", DRAWS: "a chart or a list of features"}
# The widgets that filter the one field they are made on: two of them on one field narrow the layer twice
_ONE_FIELD = (builtin.RANGE, builtin.VALUES, choosers.PICK, choosers.PERIOD)
# What says how many features the choices leave: a figure, the list of results, a chart (it counts by value)
_COUNTED = ("stat", builtin.SUMMARY, choosers.RESULTS, builtin.CHART)

# What is remarked is a fact of the panel, with what it does to who reads it. What to do of it is said by the skill
# (skills/panel-review), which FilterMate Cloud holds.
EMPTY = "The panel has no widget yet."
LONG = "{count} widgets: a dock shows about {most} without scrolling."
LONG_SPLIT = " FilterMate has a split to propose for it."
ORDER = ("{low} ({low_part}) stands under {high} ({high_part}){more}: a panel reads from the top, what chooses, then "
         "the figures, then the charts and the lists.")
SAME_FIELD = "{ids}: filters of the same field ({field} of {layer}). Each narrows the layer."
SAME_FIELD_ELSEWHERE = ("{id}: filters the field {field} of {layer}, as {other} of the panel {panel} does. Both narrow "
                        "the layer.")
SAME_NAME = "{ids}: the same title ({name})."
NO_TITLE = "{ids}: no title, named by the field ({fields})."
GONE = "{ids}: the layer is no longer in the project, nothing shows."
OFF = "{ids}: turned off, filters nothing until the user turns it on."
NO_COUNT = "Nothing here says how many features the choices leave."
MORE = "{count} more remarks were left out."


def _ids(rows: Sequence[Mapping[str, Any]]) -> str:
    """The ids of ``rows``, the first ones named and the others counted."""
    names = [str(row.get("id")) for row in rows]
    return ", ".join(names[:MOST_NAMED]) + (f" and {len(names) - MOST_NAMED} more" if len(names) > MOST_NAMED else "")


def _layer(row: Mapping[str, Any]) -> Tuple[str, str]:
    return str(row.get("layer_id") or ""), str(row.get("layer_name") or "")


def _field_key(row: Mapping[str, Any]) -> Optional[Tuple[str, str]]:
    """The field ``row`` filters, with its layer (by id, else by name); None for a widget that filters no one field."""
    field = str(row.get("field") or "").strip()
    layer_id, layer_name = _layer(row)
    if row.get("kind") not in _ONE_FIELD or not field or not (layer_id or layer_name):
        return None
    return layer_id or layer_name, field


def _order(rows: Sequence[Mapping[str, Any]]) -> str:
    """The first widget that stands under one that reads after it, and how many others do."""
    found, count, highest = None, 0, None
    for row in rows:
        part = _PART.get(row.get("kind"))
        if part is None:
            continue
        if highest is not None and part < highest[0]:
            count += 1
            found = found or (row, part, highest[1], highest[0])
        elif highest is None or part > highest[0]:
            highest = (part, row)
    if found is None:
        return ""
    low, low_part, high, high_part = found
    return ORDER.format(low=low.get("id"), low_part=_WORDS[low_part], high=high.get("id"),
                        high_part=_WORDS[high_part], more=f", and {count - 1} more do" if count > 1 else "")


def _same_field(tab: Mapping[str, Any], rows: Sequence[Mapping[str, Any]],
                modules: Sequence[Mapping[str, Any]]) -> List[str]:
    """Two widgets that filter one field: in the panel, then with another panel (said once for a widget)."""
    out, here = [], {}
    for row in rows:
        key = _field_key(row)
        if key is not None:
            here.setdefault(key, []).append(row)
    for (_layer_key, field), group in here.items():
        if len(group) > 1:
            out.append(SAME_FIELD.format(ids=_ids(group), field=field, layer=_layer(group[0])[1] or _layer(group[0])[0]))
    for other in modules:
        if other.get("id") == tab.get("id"):
            continue
        for theirs in model.widget_rows(other.get("rows", ())):
            key = _field_key(theirs)
            mine = here.get(key) if key is not None else None
            if mine and len(mine) == 1:  # two in this panel were said already
                out.append(SAME_FIELD_ELSEWHERE.format(
                    id=mine[0].get("id"), field=key[1], layer=_layer(mine[0])[1] or key[0], other=theirs.get("id"),
                    panel=f"{other.get('title') or other.get('id')} ({other.get('id')})"))
                here[key] = []  # once for this widget, whatever the number of panels
    return out


def _same_name(rows: Sequence[Mapping[str, Any]]) -> List[str]:
    groups: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows:
        title = " ".join(str(row.get("title") or "").split())
        if title:
            groups.setdefault(title.casefold(), []).append(row)
    return [SAME_NAME.format(ids=_ids(group), name=" ".join(str(group[0].get("title")).split()))
            for group in groups.values() if len(group) > 1]


def _untitled(rows: Sequence[Mapping[str, Any]]) -> str:
    """The widgets that show their name and are named by their field, for want of a title."""
    found = [row for row in rows if kinds.named_when_new(row.get("kind")) and row.get("show_title", True) is not False
             and not str(row.get("title") or "").strip() and str(row.get("field") or "").strip()]
    if not found:
        return ""
    fields = list(dict.fromkeys(str(row.get("field")).strip() for row in found))
    return NO_TITLE.format(ids=_ids(found), fields=", ".join(fields[:MOST_NAMED]) + ("…" if len(fields) > MOST_NAMED else ""))


def with_fields(description: Mapping[str, Any], tab: Mapping[str, Any]) -> Dict[str, Any]:
    """``description`` (a panel as the tools of the panels tell it) with the field of each of its widgets: what a
    review reads, and the custom tabs sent with each request leave out."""
    fields = {row.get("id"): str(row.get("field") or "") for row in tab.get("rows", ())}
    return dict(description, rows=[dict(row, field=fields[row["id"]]) if fields.get(row["id"]) else row
                                   for row in description["rows"]])


def remarks(tab: Mapping[str, Any], modules: Sequence[Mapping[str, Any]] = (), gone: Collection[str] = (),
            mate: Optional[Mapping[str, Any]] = None) -> List[str]:
    """What FilterMate remarks of ``tab``, its widgets in the order they are shown; [] for a panel it finds nothing to
    say of. The gravest first: what shows nothing, what misleads, then what reads badly.

    Args:
        modules: The custom panels of the project, for what this one shares with the others.
        gone: The ids of the widgets whose layer is no longer in the project.
        mate: The panel it opens with, in a duo: what one half counts, the other need not.
    """
    rows = model.widget_rows(tab.get("rows", ()))
    if not rows:
        return [EMPTY]
    out: List[str] = []
    lost = [row for row in rows if row.get("id") in gone]
    if lost:
        out.append(GONE.format(ids=_ids(lost)))
    out.extend(_same_field(tab, rows, modules))
    off = [row for row in rows if kinds.switched(row.get("kind")) and row.get("on", True) is False]
    if off:
        out.append(OFF.format(ids=_ids(off)))
    out.extend(_same_name(rows))
    if len(rows) > DOCK_SHOWS:
        out.append(LONG.format(count=len(rows), most=DOCK_SHOWS) + (LONG_SPLIT if len(rows) >= split.SPLIT_FROM else ""))
    order = _order(rows)
    if order:
        out.append(order)
    both = rows + (model.widget_rows(mate.get("rows", ())) if mate else [])
    if any(kinds.filters(row.get("kind")) for row in both) and not any(row.get("kind") in _COUNTED for row in both):
        out.append(NO_COUNT)
    untitled = _untitled(rows)
    if untitled:
        out.append(untitled)
    if len(out) > MOST_REMARKS:
        out = out[:MOST_REMARKS] + [MORE.format(count=len(out) - MOST_REMARKS)]
    return out
