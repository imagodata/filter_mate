# -*- coding: utf-8 -*-
"""The duos a click on the chain undoes, and how to put them back.

Simon, 18/12/2026: the chain of the splitter writes a duo without asking. When the new duo undoes another one, the
upper panel says so for a few seconds, with « Undo » (ui/controllers/link_undo.py). Undo gives back the links the
panels had, and only them: a choice made or a widget changed in between stays.
"""
from __future__ import annotations

from typing import Any, Dict, List, Sequence, Set, Tuple

from . import model
from .duos import FILTERING

Pair = Tuple[str, str]


def links(modules: Sequence[Dict[str, Any]]) -> Set[Pair]:
    """Every duo of ``modules``: ``(upper, lower)``, the lower one FILTERING for a panel that opens with it."""
    return set(model.duos(modules).items()) | {(name, FILTERING) for name in model.explorers(modules)}


def broken_by(modules: Sequence[Dict[str, Any]], module_id: str, mate_id: str) -> List[Pair]:
    """The duos of ``modules`` that making a duo of ``module_id`` and ``mate_id`` undoes, in the order of the panels.

    Raises:
        ModuleError: As ``model.with_duo``.
    """
    order = {module["id"]: index for index, module in enumerate(modules)}
    gone = links(modules) - links(model.with_duo(modules, module_id, mate_id))
    return sorted(gone, key=lambda pair: (order.get(pair[0], len(order)), order.get(pair[1], len(order))))


def with_links_of(current: Sequence[Dict[str, Any]], before: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """``current`` with the duos of ``before`` again: each panel takes the link it had then, or none; a panel made
    since keeps its own."""
    held = {module["id"]: module.get("duo") for module in before}
    result = []
    for module in current:
        module = dict(module)
        if module["id"] in held:
            if held[module["id"]]:
                module["duo"] = held[module["id"]]
            else:
                module.pop("duo", None)
        result.append(module)
    return result
