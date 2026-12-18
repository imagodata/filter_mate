# -*- coding: utf-8 -*-
"""The values of a raster in the zone drawn for its panel: the lowest, the middle one, the highest, the area they cover
and the part of it above a value; independent of QGIS and Qt.

It shows and chooses nothing: the zone is a choice of the panel (``map_zone.py``), the range another widget.
"""
from __future__ import annotations

import math
from typing import Any, Dict, NamedTuple, Optional

ZONE_VALUES = "zone_values"
VALUE, SLOPE = "value", "slope"
QUANTITIES = (VALUE, SLOPE)


class Figures(NamedTuple):
    """Of the pixels kept; the first three are None without any."""

    low: Optional[float]
    middle: Optional[float]
    high: Optional[float]
    count: int
    share: Optional[float] = None  # 0 to 1, those from ``above`` up


def _number(value: Any) -> Optional[float]:
    known = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return float(value) if known else None


def make_zone_values(entry: Dict[str, Any], *, quantity: str = VALUE, above: Any = None, **_args: Any) -> Dict[str, Any]:
    return clean_zone_values(dict(entry, quantity=quantity, above=above), entry)


def clean_zone_values(stored: Dict[str, Any], entry: Dict[str, Any]) -> Dict[str, Any]:
    quantity = stored.get("quantity")
    return dict(entry, quantity=quantity if quantity in QUANTITIES else VALUE, above=_number(stored.get("above")))


def summary_zone_values(row: Dict[str, Any], _share_values: bool) -> Dict[str, Any]:
    return {"field": row["field"], "quantity": row["quantity"], "above": row["above"]}


def figures(values: Any, kept: Any, above: Optional[float] = None) -> Figures:
    """Args: ``values`` is a numpy array, NaN where there is none; ``kept`` says which count; ``above`` asks for the
    part of them from that value up."""
    import numpy as np
    held = values[kept & np.isfinite(values)]
    if not len(held):
        return Figures(None, None, None, 0)
    share = None if above is None else float(np.count_nonzero(held >= above)) / len(held)
    return Figures(float(held.min()), float(np.median(held)), float(held.max()), len(held), share)


def places(low: Optional[float], high: Optional[float]) -> int:
    """The decimals that tell apart the values from ``low`` to ``high``: one for the heights of a district, none for
    the altitudes of a range of mountains, three for an index from 0 to 1."""
    if low is None or high is None or not high > low or 1 < high - low < 100:
        return 1
    return 0 if high - low >= 100 else min(8, 2 - math.floor(math.log10(high - low)))
