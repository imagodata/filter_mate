# -*- coding: utf-8 -*-
"""The tooltips of Undo and Redo of the action bar: what they would undo or redo, in which history, how far.

Undo walks one of three histories, depending on what is open (FilterMateApp.update_undo_redo_buttons): the turns of
the agent, the raster / point cloud filters of the current source, the vector filters of the dock. One composition
for the three, so that the agent says it the way the others do (ui/controllers/history_controller.py,
ui/controllers/agent_chat_controller.py).
"""
from __future__ import annotations

from typing import Optional

from qgis.PyQt.QtCore import QCoreApplication

from ...core.domain.history_timeline import KIND_AGENT, KIND_COVERAGE, KIND_VECTOR

LABEL_LENGTH = 80  # what the step did, on one line of the tooltip


def _tr(text: str) -> str:
    return QCoreApplication.translate("FilterMateDockWidget", text)


def _short(label: str) -> str:
    text = " ".join((label or "").split())
    return text if len(text) <= LABEL_LENGTH else text[:LABEL_LENGTH - 1].rstrip() + "…"


def history_name(kind: str, source: str = "") -> str:
    """The history Undo walks, as the tooltip and the history panel name it; "" for none."""
    if kind == KIND_AGENT:
        return _tr("turns of the agent")
    if kind == KIND_COVERAGE:
        return _tr("raster / point cloud filters of {}").format(source) if source else _tr("raster / point cloud filters")
    if kind == KIND_VECTOR:
        return source or _tr("vector filters of the dock")
    return ""


def button_tip(undo: bool, label: str = "", kind: str = "", left: int = 0, source: str = "",
               available: Optional[bool] = None, right_click: bool = True, went_back: Optional[str] = None,
               refused: str = "", first: bool = False, keys: str = "") -> str:
    """The tooltip of Undo (``undo``) or Redo.

    Args:
        undo: Undo, or Redo.
        label: What the click would undo or redo, "" when its history has no words for it.
        kind: The history it walks (``KIND_VECTOR``, ``KIND_COVERAGE``, ``KIND_AGENT``), "" for none.
        left: How many steps it can take one after the other from here.
        source: The layer of a raster / point cloud history.
        available: Whether the click would do something (default: a ``label`` is given).
        right_click: A right-click opens the history of the project (the history panel is set up).
        went_back: What the click takes is a "go back to before this step" of the history panel: the step it went
            back before (H7); None otherwise.
        refused: Why the click refuses the step its history would take (a go-back set back one of its layers since,
            H7), said instead of it; "" when it does not.
        first: The go-back is taken first, whatever section is open (``back_first``); else the history of the section
            takes it (AGENT open: one of the steps of the agent).
        keys: The keys that do what the click does (« Ctrl+Z »), written after the first line while the click
            would do something; "" for none.
    """
    available = bool(label) if available is None else available
    name = history_name(kind, source)
    if refused:
        lines = [refused]
    elif available and went_back is not None:
        lines = [(_tr("Undo the go-back to before: {}") if undo else _tr("Redo the go-back to before: {}")).format(
            _short(went_back) or "—")]
        if first:
            lines.append(_tr("A go-back comes first, whatever section is open."))
            name = ""  # recorded with the turns of the agent, but none of them
    elif available and label:
        lines = [(_tr("Undo: {}") if undo else _tr("Redo: {}")).format(_short(label))]
    elif available:
        lines = [_tr("Undo") if undo else _tr("Redo")]
    else:
        lines = [_tr("Nothing to undo.") if undo else _tr("Nothing to redo.")]
    if keys and available and not refused:
        lines[0] = f"{lines[0]} ({keys})"
    if name:
        lines.append(_tr("History: {}").format(name))
    if available and left > 0:
        lines.append((_tr("Steps to undo: {}") if undo else _tr("Steps to redo: {}")).format(left))
    if right_click:
        lines.append(_tr("Right-click: the history of the project"))
    return "\n".join(lines)
