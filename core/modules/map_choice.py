# -*- coding: utf-8 -*-
"""What the user chose on the map for a panel, with the buttons of its margin; independent of QGIS and Qt.

Kept as a row of the panel, so that Filter, Undo, « Reset all » and the band over the splitter treat it as any choice,
but no widget shows it (``kinds.Kind.hidden``): the features are selected on the map, and the band says how many.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional

from .errors import WidgetError

MAP_CHOICE = "map_choice"
# The keys are written in the filter of the layer and in the project, and read again at each turn of the panel.
MAX_KEYS = 2000
CHUNK = 1000  # an IN list of Oracle holds no more


def _keys(values: Any) -> List[Any]:
    """Numbers and texts, each once in the order given: what a key field holds, a ``numeric`` one decimals."""
    return list(dict.fromkeys(value for value in values if isinstance(value, (int, str, float))
                              and not isinstance(value, bool) and (isinstance(value, str) or math.isfinite(value))))


def make_map_choice(entry: Dict[str, Any], *, chosen: Any = (), **_args: Any) -> Dict[str, Any]:
    row = clean_map_choice(dict(entry, chosen=list(chosen)), entry)
    if row is None:
        raise WidgetError(f"A choice on the map needs a key field and {MAX_KEYS} features at most.")
    return row


def clean_map_choice(stored: Dict[str, Any], entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    chosen = stored.get("chosen")
    if not entry.get("field") or not isinstance(chosen, list):
        return None
    keys = _keys(chosen)
    # Cut, the choice would filter other features than those the user saw selected
    return dict(entry, chosen=keys) if len(keys) <= MAX_KEYS else None


def condition_map_choice(row: Dict[str, Any], quote_field: Callable[[str], str],
                         quote_value: Callable[[Any], str]) -> str:
    keys, field = row.get("chosen") or [], quote_field(row["field"])
    parts = [f"{field} IN ({', '.join(quote_value(key) for key in keys[start:start + CHUNK])})"
             for start in range(0, len(keys), CHUNK)]
    return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")" if parts else ""


def summary_map_choice(row: Dict[str, Any], _share_values: bool) -> Dict[str, Any]:
    return {"field": row["field"], "chosen": len(row["chosen"])}
