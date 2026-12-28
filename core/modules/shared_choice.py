# -*- coding: utf-8 -*-
"""A spatial filter reads the choice of the list that already chooses on its layer, in its panel.

Decided on 21/12/2026 (docs/superpowers/specs/2026-12-21-panneaux-roles-tableau-de-bord-widgets-design.md, § 5): the
selector of features was on the screen twice, in a list to choose from and in the spatial filter under it. With a
list (``pick``) or values to tick (``values``) on its layer in its panel, the spatial filter shows no selector of its
own and starts from what they choose.

Nothing of it is stored: the row keeps its mode and the choice made in it, which a 5.1 reads as before, and which is
its choice again the day the list goes. The row is read so wherever its choice counts (``read``): the steps of the
pass, the order of two panels, the figures of a duo, what the panel says it filters by. Independent of QGIS and Qt.
"""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional, Sequence

try:
    from ...filtermate_core.filter.expression_combiner import closable
except ImportError:  # standalone evaluation imports core/ as its root, unit tests the repository root
    from filtermate_core.filter.expression_combiner import closable
from . import kinds, spatial
from .choosers import PICK
from .map_choice import MAP_CHOICE
from .spatial import CUSTOM, SPATIAL
from .widget_types import NOTHING, VALUES

Quote = Callable[[Any], str]
LISTS = (PICK, VALUES)  # « Choose »: a list to pick from, values to tick
# What is chosen on the map with the margin of the panel is a choice made on the layer too: read with the lists, it
# is not what hides the selector (it comes and goes, as for a role: ``roles.CHOOSING``).
_READ = LISTS + (MAP_CHOICE,)


def _on_its_layer(row: Dict[str, Any], rows: Optional[Sequence[Dict[str, Any]]], names: Sequence[str]
                  ) -> List[Dict[str, Any]]:
    if row.get("kind") != SPATIAL or not row.get("layer_id"):
        return []
    return [other for other in rows or () if isinstance(other, dict) and other.get("kind") in names
            and other.get("on", True) and other.get("layer_id") == row["layer_id"]]


def lists(row: Dict[str, Any], rows: Optional[Sequence[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """The lists whose choice the spatial filter ``row`` reads: those of its layer that are on, among ``rows``, the
    rows of its panel. None for a row that is no spatial filter: with none, the row chooses by itself."""
    return _on_its_layer(row, rows, LISTS)


def condition(row: Dict[str, Any], rows: Optional[Sequence[Dict[str, Any]]], quote_field: Quote = json.dumps,
              quote_value: Quote = json.dumps) -> str:
    """What is chosen on the layer of the spatial filter ``row`` in its panel, as one expression.

    Args:
        row: A spatial filter that reads the lists of its layer (``lists``).
        rows: The rows of its panel.
        quote_field: Quotes a field name; those of QGIS where the expression selects features (the pass, the map).
        quote_value: Quotes a value, likewise.

    Returns:
        The conditions of the lists of its layer and of what was chosen there on the map, all of them to hold. "" when
        nothing is chosen: every value ticked, no line picked. "" as well with every value unticked: the layer then
        shows nothing, and a filter that starts from no feature is refused (``choice.REFUSED_KEEPS_NOTHING``).
    """
    parts = []
    for other in _on_its_layer(row, rows, _READ):
        written = kinds.get(other["kind"]).condition(other, quote_field, quote_value)
        if written == NOTHING:
            return ""
        if written and written not in parts:
            parts.append(written)
    return parts[0] if len(parts) == 1 else " AND ".join(f"({closable(part)})" for part in parts)


def read(row: Dict[str, Any], rows: Optional[Sequence[Dict[str, Any]]], quote_field: Quote = json.dumps,
         quote_value: Quote = json.dumps) -> Dict[str, Any]:
    """The spatial filter ``row`` as its panel runs it.

    With a list on its layer in its panel, it chooses by the expression of what they choose, and leaves its source
    to them: each of them already filters the layer by its choice, and a second filter written over theirs would
    say it replaced them. The choice made in the row itself waits, untouched in the project.

    Args:
        row: A row of a panel.
        rows: The rows of its panel.
        quote_field: As for ``condition``. Those by default tell whether it chooses, and tell two choices apart;
            what they write selects no feature in QGIS.
        quote_value: Likewise.

    Returns:
        ``row`` itself when it is no spatial filter or no list is on its layer; else a copy in the mode of an
        expression.
    """
    if not lists(row, rows):
        return row
    return dict(row, mode=CUSTOM, expression=condition(row, rows, quote_field, quote_value), chosen=[],
                filter_source=False)


def as_read(rows: Optional[Sequence[Dict[str, Any]]], quote_field: Quote = json.dumps,
            quote_value: Quote = json.dumps) -> List[Dict[str, Any]]:
    """The rows of a panel, each spatial filter as its panel runs it (``read``); the others as they are."""
    rows = list(rows or ())
    return [read(row, rows, quote_field, quote_value) if isinstance(row, dict) and row.get("kind") == SPATIAL else row
            for row in rows]


def neutral(module: Dict[str, Any]) -> Dict[str, Any]:
    """``model.neutral(module)``, whose spatial filters beside a list keep what they chose by themselves.

    That choice is not what the panel reads: neither « Reset all » nor the cross of a criterion takes it back, and
    it leaves nothing to reset. It is the choice of the row again once no list is there.
    """
    from . import model  # model reads the kinds this module reads too: imported when asked
    rows = module.get("rows") or ()
    own = {row.get("id"): row for row in rows if isinstance(row, dict) and lists(row, rows)}
    result = model.neutral(module)
    result["rows"] = [model._copy(own[row["id"]]) if row.get("id") in own else row for row in result["rows"]]
    return result


def ticks_only(old: Dict[str, Any], new: Dict[str, Any], rows: Optional[Sequence[Dict[str, Any]]]) -> bool:
    """``spatial.ticks_only`` for a row of the panel of ``rows``: layers ticked in a filter that reads a list are a
    choice made in the panel as soon as the list holds one, since the filter then acts."""
    return spatial.ticks_only(read(old, rows), read(new, rows))
