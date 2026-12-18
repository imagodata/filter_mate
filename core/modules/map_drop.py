# -*- coding: utf-8 -*-
"""What the pipette of the margin of a duo makes of the point clicked on the map; independent of QGIS and Qt.

The value read under the click sets the range that filters it around it; the class read there is ticked in the list of
the classes, or unticked when it was (the mockup of 16/12/2026). Either is a choice of the panel as one made in its
card: Filter applies it.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from .widget_types import RANGE_BINS, decimals


def around(row: Dict[str, Any], value: float) -> Dict[str, Any]:
    """The range ``row`` set around ``value``: a bar of its card on each side, within its ends. A value read out of
    them (they are estimated on a large raster) is taken at the nearest."""
    low, high = row["minimum"], row["maximum"]
    step, places = (high - low) / RANGE_BINS, decimals(row)
    if row.get("integer"):
        step = max(1.0, float(round(step)))
    value = min(high, max(low, float(value)))
    return dict(row, low=max(low, round(value - step, places)), high=min(high, round(value + step, places)))


def toggled(row: Dict[str, Any], value: Any) -> Optional[Dict[str, Any]]:
    """The list ``row`` with ``value`` ticked when it was not, unticked when it was; None when it has no such value.

    A list that chooses nothing has every value ticked: the first one clicked is then the only one kept, and the last
    one unticked leaves the list as it was, choosing nothing.
    """
    values, chosen = row["values"], row["chosen"]
    held = next((item for item in values if item == value and not isinstance(item, bool)), None)
    if held is None:
        return None
    if len(chosen) == len(values):
        kept = [held]
    elif held in chosen:
        kept = [item for item in chosen if item != held] or list(values)
    else:
        kept = [item for item in values if item in chosen or item == held]
    return dict(row, chosen=kept)
