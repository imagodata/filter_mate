# -*- coding: utf-8 -*-
"""The plan of the panels the agent would build, shown on a card before anything is made (show_plan, 26/12/2026).

Validated by Simon on 26/12/2026 (« la carte de plan avec Construire »): the plan the skill panel-studio wrote in the
thread becomes a card, each panel a line to tick with its widgets under it, ticked one by one too (27/12/2026), then
Build and Dismiss. The card makes nothing itself: Build sends the order of the user as their next request, in their words (``order``), and the agent
builds with its tools as for any order, in the mode chosen, each change undone with its turn.

Plain Python: what the tool reads of its arguments and what it answers; the card is ui/widgets/agent_thread.PanelsCard,
its buttons ui/controllers/agent_panels.py.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

MOST_PANELS, MOST_WIDGETS = 4, 8  # as the schema says: a plan is short, several short panels
Panel = Tuple[str, str, Tuple[str, ...]]  # its title, where it opens, its widgets, one line each
SEPARATOR = " · "
_QUOTES = str.maketrans({mark: "'" for mark in '“”"'})
# What the tool answers: what the user sees and what a click does, facts of the card (how to go on is said by the
# skill panel-studio)
SHOWN = ("The user sees this plan on a card: each panel and each of its widgets is a line to tick. Build sends their "
         "order as their next request, with what is ticked; Dismiss closes the card. Nothing is built until then.")


def shown(arguments: Mapping[str, Any]) -> List[Panel]:
    """``(title, where it opens, its widgets)`` of each panel of the plan, as the card shows them."""
    found = []
    for panel in list(arguments.get("panels") or ())[:MOST_PANELS]:
        lines = [" ".join(str(line).split()) for line in list(panel.get("widgets") or ())[:MOST_WIDGETS]]
        title = " ".join(str(panel.get("title") or "").split()).translate(_QUOTES)  # it stays within its quotes
        found.append((title, " ".join(str(panel.get("where") or "").split()),
                      tuple(line for line in lines if line)))
    return [panel for panel in found if panel[0]]


def answer(panels: Sequence[Panel]) -> Dict[str, Any]:
    """What show_plan tells the model: the titles the card shows, and what its buttons do."""
    return {"shown": [title for title, _where, _widgets in panels], "note": SHOWN}


def quoted(panels: Sequence[Panel], ranks: Sequence[int]) -> str:
    """The panels ticked, as the order names them: « “Sites”, “Bâti” ». Two panels of the plan under one title (the
    two halves of a duo) are told apart by where each opens, or by its rank in the plan."""
    titles = [title for title, _where, _widgets in panels]
    places = [(title, where) for title, where, _widgets in panels]
    named = []
    for rank in ranks:
        title, where, _widgets = panels[rank]
        mark = ""
        if titles.count(title) > 1:
            mark = f" ({where})" if where and places.count((title, where)) == 1 else f" ({rank + 1})"
        named.append(f"“{title}”{mark}")
    return ", ".join(named)


def accepted(panels: Sequence[Panel], ranks: Sequence[int], kept: Optional[Mapping[int, Sequence[int]]] = None) -> str:
    """What goes with the order to the model: each panel ticked with its widgets as the card showed them. The order
    holds the titles alone, and the plan written in the thread may be gone (a long conversation summarised, another
    model taken): the widgets are said again (review of 26/12/2026).

    ``kept``: the ranks of the widgets ticked, by rank of panel; a panel it does not name keeps all of them. Those left
    out are named too: the plan the model wrote still holds them, and it would build them."""
    lines = []
    for rank in ranks:
        title, where, widgets = panels[rank]
        held = range(len(widgets)) if kept is None or rank not in kept else kept[rank]
        taken = SEPARATOR.join(line for place, line in enumerate(widgets) if place in held)
        left = SEPARATOR.join(line for place, line in enumerate(widgets) if place not in held)
        lines.append(f"“{title}”" + (f" ({where})" if where else "") + (f": {taken}" if taken else "")
                     + (f" [unticked by the user, do not build: {left}]" if left else ""))
    return "the user accepted these panels of the plan shown on the card: " + " | ".join(lines)
