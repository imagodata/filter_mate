# -*- coding: utf-8 -*-
"""What FilterMate remarks of a custom panel as it stands (26/12/2026): beside what describe_module reads of it.

With each request the agent is sent the custom tabs by their ids, kinds and titles (core/agent/request_context.py).
To say what would make a panel better it needs more: the field of each widget, its settings, and what can be counted
of the panel. This module counts it. Facts only, each true of any panel it is said of: a layer gone or that does not
answer (its own, or the other one it counts with), a spatial filter whose layers to filter are gone or do not answer,
a filter turned off, a name shown twice, more widgets or cards open than a dock shows, a widget named by its field.

What it does not say (review of 26/12/2026: each was said of panels FilterMate makes itself, or was false):
- the order of the widgets: the skills put what chooses first, then its figures (the count first when nothing is
  chosen, 27/12/2026); a panel laid out otherwise by its user is no mistake;
- « nothing counts »: the band of a panel says how many features are kept, and a raster has none;
- two filters of one field: no panel can hold two (rows.create_row), and two panels above FILTERING that start with
  the same choice are two duos, not a mistake.

Each remark names the widgets it is about by their ids: the agent proposes one change for each, one at a time
(skills/panel-review). The words are for the model, in English, as the notes of the other tools of the panels.

Pure: the layers that are gone or do not answer are told by the caller (adapters/agent/modules_tools.py).
"""
from __future__ import annotations

from typing import Any, Collection, Dict, List, Mapping, Optional, Sequence

from . import kinds, model, row_look, split

DOCK_SHOWS = split.PANEL_SIZE  # the widgets a dock shows without scrolling
MOST_REMARKS = 8  # what one reading says: a review is a few changes, one at a time
MOST_NAMED = 4  # the widgets one remark names; the others are counted

# What is remarked is a fact of the panel. What to do of it is said by the skill (skills/panel-review), which
# FilterMate Cloud holds.
EMPTY = "The panel has no widget yet."
GONE = "{ids}: the layer is no longer in the project, nothing shows."
UNREAD = ("{ids}: a layer of the project bears its id or its name and cannot be read (a source that does not answer, "
          "several layers of that name), nothing shows.")
# Follow-up of 26/12/2026: the other layer of a widget (the one a figure is counted per, the related one of a record
# or of a list of results) was not looked at: gone, the panel was said to read well.
OTHER_GONE = "{ids}: the other layer it reads is no longer in the project."
OTHER_UNREAD = "{ids}: the other layer it reads is in the project and cannot be read."
TARGETS_GONE = "{id}: none of its {count} layers to filter is in the project any more, it filters nothing."
TARGETS_LESS = "{id}: {lost} of its {count} layers to filter are no longer in the project."
TARGETS_UNREAD = "{id}: {lost} of its {count} layers to filter are in the project and cannot be read."
OFF = "{ids}: turned off, filters nothing until the user turns it on."
SAME_NAME = "{ids}: the same name shown ({name})."
LONG = "{count} widgets or cards open: a dock shows about {most} without scrolling."
LONG_SPLIT = " FilterMate has a split to propose for it."
SUITS = "{id}: {words}"  # core/modules/widget_fit.py, what create_widget says of a widget the agent makes
NO_TITLE = "{ids}: no title, named by the field ({fields})."
MORE = "{count} more remarks were left out."


def _ids(rows: Sequence[Mapping[str, Any]]) -> str:
    """The ids of ``rows``, the first ones named and the others counted."""
    names = [str(row.get("id")) for row in rows]
    return ", ".join(names[:MOST_NAMED]) + (f" and {len(names) - MOST_NAMED} more" if len(names) > MOST_NAMED else "")


def _shows_name(tab: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """Whether ``row`` shows a name where it stands in ``tab``: always where ``show_title`` shows nothing (a count,
    statistics, a card of a panel laid out in groups), else as ``show_title`` says (``row_look.names``)."""
    return not row_look.names(tab, row) or row.get("show_title", True) is not False


def _name(tab: Mapping[str, Any], row: Mapping[str, Any]) -> str:
    """The name ``row`` shows: its title, else its field, else its layer, as the panel writes it for every kind
    (ui/widgets/module_tab.py, shared_card.py); "" when it shows none.

    Follow-up of 26/12/2026: the field was read for the kinds named by it only (``kinds.named_when_new``, which says
    whether a new widget shows its name, not what the name is): two figures without a title of one layer show the
    same name and nothing was said."""
    if not _shows_name(tab, row):
        return ""
    for name in (row.get("title"), row.get("field"), row.get("layer_name")):
        name = " ".join(str(name or "").split())
        if name:
            return name
    return ""


def _same_name(tab: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> List[str]:
    groups: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows:
        name = _name(tab, row)
        if name:
            groups.setdefault(name.casefold(), []).append(row)
    return [SAME_NAME.format(ids=_ids(group), name=_name(tab, group[0])) for group in groups.values() if len(group) > 1]


def _untitled(tab: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> str:
    """The widgets that show their name and are named by their field, for want of a title (of any kind: a figure
    without a title shows its field too)."""
    found = [row for row in rows if _shows_name(tab, row)
             and not str(row.get("title") or "").strip() and str(row.get("field") or "").strip()]
    if not found:
        return ""
    fields = list(dict.fromkeys(str(row.get("field")).strip() for row in found))
    return NO_TITLE.format(ids=_ids(found), fields=", ".join(fields[:MOST_NAMED]) + ("…" if len(fields) > MOST_NAMED else ""))


def _open(tab: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> int:
    """The blocks of ``rows`` that stand open. A card of several widgets is one block: its figures stand side by
    side, and it folds with its first widget (``row_look.folds``). One folded where it folds takes a line.

    Review of the correction (26/12/2026): counted one by one, the four figures of a card folded were four widgets
    open, and the single panel FilterMate makes of a family of three levels (three choices in one card, two figures
    in another, a chart, a list) was said too long."""
    by_id = {row.get("id"): row for row in rows}
    heads = dict.fromkeys((row_look.card_of(tab, row.get("id")) or (row.get("id"),))[0] for row in rows)
    return sum(1 for head in heads
               if not (by_id.get(head, {}).get("collapsed") is True and row_look.folds(tab, by_id.get(head, {}))))


def with_fields(description: Mapping[str, Any], tab: Mapping[str, Any]) -> Dict[str, Any]:
    """``description`` (a panel as the tools of the panels tell it) with the field of each of its widgets: what a
    review reads, and the custom tabs sent with each request leave out."""
    fields = {row.get("id"): str(row.get("field") or "") for row in tab.get("rows", ())}
    return dict(description, rows=[dict(row, field=fields[row["id"]]) if fields.get(row["id"]) else row
                                   for row in description["rows"]])


def remarks(tab: Mapping[str, Any], modules: Sequence[Mapping[str, Any]] = (), gone: Collection[str] = (),
            unread: Collection[str] = (), targets_gone: Optional[Mapping[str, int]] = None,
            targets_unread: Optional[Mapping[str, int]] = None, others_gone: Collection[str] = (),
            others_unread: Collection[str] = (), misfits: Optional[Mapping[str, str]] = None) -> List[str]:
    """What FilterMate remarks of ``tab``, its widgets in the order they are shown; [] for a panel it finds nothing to
    say of. What shows or filters nothing first, then what reads badly.

    Args:
        modules: The custom panels of the project: a split is proposed only where one more panel has room.
        gone: The ids of the widgets whose layer is no longer in the project.
        unread: The ids of those whose layer is in the project and cannot be read.
        targets_gone: For a spatial filter, how many of its layers to filter are no longer in the project.
        targets_unread: ... and how many are there and cannot be read.
        others_gone: The ids of the widgets whose other layer (``per``, ``related``) is no longer in the project.
        others_unread: ... and of those whose other layer is there and cannot be read.
        misfits: For a widget whose field another one shows better, why and which one (``widget_fit.misfit``).
    """
    rows = model.widget_rows(tab.get("rows", ()))
    if not rows:
        return [EMPTY]
    out: List[str] = []
    for words, ids in ((GONE, gone), (UNREAD, unread), (OTHER_GONE, others_gone), (OTHER_UNREAD, others_unread)):
        found = [row for row in rows if row.get("id") in ids]
        if found:
            out.append(words.format(ids=_ids(found)))
    for row in rows:
        lost, count = (targets_gone or {}).get(row.get("id"), 0), len(row.get("targets") or ())
        if lost and count:
            out.append((TARGETS_GONE if lost >= count else TARGETS_LESS).format(id=row.get("id"), lost=lost, count=count))
        unseen = (targets_unread or {}).get(row.get("id"), 0)
        if unseen and count:
            out.append(TARGETS_UNREAD.format(id=row.get("id"), lost=unseen, count=count))
    off = [row for row in rows if kinds.switched(row.get("kind")) and row.get("on", True) is False]
    if off:
        out.append(OFF.format(ids=_ids(off)))
    out.extend(SUITS.format(id=row.get("id"), words=misfits[row.get("id")]) for row in rows
               if row.get("id") in (misfits or {}))
    out.extend(_same_name(tab, rows))
    opened = _open(tab, rows)
    if opened > DOCK_SHOWS:
        room = model.MAX_MODULES - len(modules) if modules else model.MAX_MODULES - 1
        out.append(LONG.format(count=opened, most=DOCK_SHOWS)
                   + (LONG_SPLIT if split.proposal(tab, room=room) is not None else ""))
    untitled = _untitled(tab, rows)
    if untitled:
        out.append(untitled)
    if len(out) > MOST_REMARKS + 1:  # one more is said itself: « 1 more » would take its line
        out = out[:MOST_REMARKS] + [MORE.format(count=len(out) - MOST_REMARKS)]
    return out
