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
    for mark in "“”„«»‹›「」『』\"":  # those of every language of the dock (core/agent/preoffer.py reads them)
        words = words.replace(mark, "")
    words = " ".join(words.split())
    return words if len(words) <= MOST_LETTERS else words[:MOST_LETTERS - 1].rstrip() + "…"


def parts(row_id: Any) -> Tuple[str, str]:
    """``(panel, widget)`` of an id: ``m1`` is a panel, ``m1.w3`` the widget of the panel ``m1`` whatever panel shows it
    (a layout session lends a widget to another panel; its id keeps the panel that holds it, model._row)."""
    name = str(row_id or "")
    return (name.split(".", 1)[0], name) if "." in name else (name, "")


def written(words: str, title: str, row_id: str) -> str:
    """A panel named inside a request (« @ » of the line to ask): ``words`` (the sentence the menu of a panel starts a
    request with, in the language of the dock) without the colon that ends it. The word for a panel before the title
    is what tells « Panel “Sites” (m1) » from a unit, « “surface” (m2) » (core/agent/preoffer.py, ``panel_named``).
    The title and the id alone when the translation lost the id."""
    try:
        text = str(words).format(title=title, id=row_id).rstrip().rstrip(":：").rstrip()
    except (IndexError, KeyError, ValueError):  # a translation whose mark is broken
        text = ""
    return text if "(" + row_id + ")" in text or "（" + row_id + "）" in text else "“{}” ({})".format(title, row_id)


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
