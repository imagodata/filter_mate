# -*- coding: utf-8 -*-
"""« Ask the agent about … » of the menu of a panel and of one of its widgets (26/12/2026): what it is named by.

The agent reads the custom tabs of the project by their ids (``m1``, ``m1.w3``: core/agent/request_context.py), the
user by their titles. The request the menu writes, and does not send, starts with both: the title the user reads and
the id the agent changes in its place. What the user wants is typed after it.

Pure: the words around the name are the dock's, translated (ModulesController.ask_agent); the words of a request that
names one this way are read in core/agent/preoffer.py (``widget_named``, ``panel_named``).
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Sequence, Tuple

from . import kinds

# The longest name written in a request: a title holds fewer letters (model.MAX_ROW_TITLE), a field may not
MOST_LETTERS = 60


def _one_line(text: Any) -> str:
    """``text`` on one line, without the quotation marks the request puts around it."""
    words = " ".join(str(text or "").split())
    for mark in "“”«»\"":
        words = words.replace(mark, "")
    words = " ".join(words.split())
    return words if len(words) <= MOST_LETTERS else words[:MOST_LETTERS - 1].rstrip() + "…"


def named(modules: Sequence[Dict[str, Any]], module_id: str, row_id: str = "") -> Optional[Tuple[str, str]]:
    """``(name, id)`` of the panel ``module_id``, or of its widget ``row_id``: the name its menu shows, the id the agent
    knows it by. None when it is gone, or when it is a choice no widget shows (what was chosen on the map)."""
    tab = next((tab for tab in modules if tab.get("id") == module_id), None)
    if tab is None:
        return None
    if not row_id:
        return _one_line(tab.get("title")) or module_id, module_id
    row = next((row for row in tab.get("rows", ()) if row.get("id") == row_id), None)
    if row is None or kinds.hidden(row.get("kind")):
        return None
    return _one_line(row.get("title") or row.get("field") or row.get("layer_name")) or row_id, row_id
