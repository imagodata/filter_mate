# -*- coding: utf-8 -*-
"""The rows "@" offers: the layers of the project (2026-11-24), then its custom panels and their widgets (28/12/2026).

Pure: the panel shows the labels, and inserts what the model resolves. A name of one layer only is written as is;
a name several layers share is shown with its group, and the layer id is written, the only reference every tool
resolves to the layer meant (a bare name would reach the first layer of that name, or none).

A panel or a widget writes its title and its id, as « Ask the agent about … » of its menu does (core/modules/
agent_ask.py): the agent knows it by its id, the user by its title. A panel keeps the word of the menu before its
title, which is what the choice of the tools reads a panel by; a widget is its id.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..modules import agent_ask
from .skill_commands import matching


def mention_rows(entries: Sequence[Tuple[str, str, str]]) -> List[Tuple[str, str]]:
    """``[(label, text to insert)]`` for ``[(layer id, name, qualifier)]``: nameless layers stay out."""
    counts = Counter(name for _, name, _ in entries if name)
    rows = []
    for layer_id, name, qualifier in entries:
        if not name:
            continue
        if counts[name] > 1:
            tag = qualifier or ("…" + layer_id[-6:] if len(layer_id) > 6 else layer_id)
            rows.append((f"{name} ({tag})", layer_id))
        else:
            rows.append((name, name))
    return sorted(rows, key=lambda row: row[0].lower())


def panel_rows(modules: Sequence[Dict[str, Any]],
               written: Optional[Callable[[str, str], str]] = None) -> List[Tuple[str, str, str, str]]:
    """``[(title, label, id, text to insert)]`` for the panels, then for their widgets: a choice no widget shows stays
    out (``agent_ask.named``). The id in the label tells a panel from a layer, and two widgets of a title apart; the
    label of a widget says its panel.

    ``written(title, id)``: what a panel chosen writes, the word of the dock for a panel before its title
    (``agent_ask.written``); the title and the id alone without it. A widget needs no word: its id names nothing else."""
    panels, widgets = [], []
    for module in modules:
        found = agent_ask.named(modules, module.get("id"))
        if found is None:
            continue
        panel, module_id = found
        text = written(panel, module_id) if written is not None else f"“{panel}” ({module_id})"
        panels.append((panel, f"{panel} ({module_id})", module_id, text))
        for row in module.get("rows", ()):
            found = agent_ask.named(modules, module_id, row.get("id"))
            if row.get("id") and found is not None:
                title, row_id = found
                widgets.append((title, f"{title} — {panel} ({row_id})", row_id, f"“{title}” ({row_id})"))
    return panels + widgets


def called_for(typed: str, rows: Sequence[Tuple[str, str, str, str]]) -> List[Tuple[str, str]]:
    """``[(label, text to insert)]`` of the ``panel_rows`` whose title ``typed`` calls for, as the skills are found
    (``matching``: whatever the case and the accents); the panels stay before the widgets."""
    kept: List[Tuple[str, str]] = []
    for widgets in (False, True):
        named = [(title, (label, text)) for title, label, row_id, text in rows
                 if bool(agent_ask.parts(row_id)[1]) is widgets]
        kept += [chosen for _title, chosen in (matching(typed, named) if typed else named)]
    return kept
