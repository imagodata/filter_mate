# -*- coding: utf-8 -*-
"""The plan of the panels the agent would build, shown on a card before anything is made (show_plan, 26/12/2026).

Validated by Simon on 26/12/2026 (« la carte de plan avec Construire »): the plan the skill panel-studio wrote in the
thread becomes a card, each panel a line to tick with its widgets under it, then Build and Dismiss. The card makes
nothing itself: Build sends the order of the user as their next request, in their words (``order``), and the agent
builds with its tools as for any order, in the mode chosen, each change undone with its turn.

Plain Python: what the tool reads of its arguments and what it answers; the card is ui/widgets/agent_thread.PanelsCard,
its buttons ui/controllers/agent_panels.py.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence, Tuple

MOST_PANELS, MOST_WIDGETS = 4, 8  # as the schema says: a plan is short, several short panels
SEPARATOR = " · "
# What the tool answers: what the user sees and what a click does, facts of the card (how to go on is said by the
# skill panel-studio)
SHOWN = ("The user sees this plan on a card, each panel a line to tick with its widgets under it. Build sends their "
         "order as their next request, with the panels ticked; Dismiss closes the card. Nothing is built until then.")


def shown(arguments: Mapping[str, Any]) -> List[Tuple[str, str, str]]:
    """``(title, where it opens, its widgets on one line)`` of each panel of the plan, as the card shows them."""
    found = []
    for panel in list(arguments.get("panels") or ())[:MOST_PANELS]:
        lines = [" ".join(str(line).split()) for line in list(panel.get("widgets") or ())[:MOST_WIDGETS]]
        found.append((" ".join(str(panel.get("title") or "").split()), " ".join(str(panel.get("where") or "").split()),
                      SEPARATOR.join(line for line in lines if line)))
    return [panel for panel in found if panel[0]]


def answer(panels: Sequence[Tuple[str, str, str]]) -> Dict[str, Any]:
    """What show_plan tells the model: the titles the card shows, and what its buttons do."""
    return {"shown": [title for title, _where, _widgets in panels], "note": SHOWN}


def quoted(titles: Sequence[str]) -> str:
    """The titles of the panels ticked, as the order names them: « “Sites”, “Bâti” »."""
    return ", ".join(f"“{title}”" for title in titles)
