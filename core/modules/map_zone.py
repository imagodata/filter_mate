# -*- coding: utf-8 -*-
"""The zone drawn on the map for a raster of a panel; independent of QGIS and Qt.

The pixels of a raster cannot be selected one by one as features are: a zone is drawn, and those whose centre it holds
are chosen. Kept as a row of the panel, as what is chosen on a layer with features is (``map_choice.py``): Filter, Undo,
« Reset all » and the band over the splitter treat it as any choice, and no widget shows it.
"""
from __future__ import annotations

import math
import re
from typing import Any, Callable, Dict, Iterable, List, Optional

from .errors import WidgetError

MAP_ZONE = "map_zone"
FIELD = "@"  # no band: a zone is the same for all
# Written in the project with the conditions of the panel: the caller draws a zone with fewer points (zone_text).
MAX_TEXT = 20_000
# QGIS writes « Polygon ((…)) » or « POLYGON((…)) », by version
_WITHIN = re.compile(r"^\"@\" WITHIN '((?:MULTI)?POLYGON ?\([-+0-9e., ()]+\))'$", re.IGNORECASE)


def condition(wkt: str) -> str:
    """``"@" WITHIN 'POLYGON((…))'``: what a zone asks, in the coordinates of its layer; "" for no zone."""
    return f"\"{FIELD}\" WITHIN '{wkt}'" if wkt else ""


def shape_of(text: str) -> str:
    """The polygon of a condition of a zone; "" for any other text."""
    found = _WITHIN.match(text)
    return found.group(1) if found else ""


def make_map_zone(entry: Dict[str, Any], *, wkt: str = "", area: Optional[float] = None, **_args: Any) -> Dict[str, Any]:
    row = clean_map_zone(dict(entry, wkt=wkt, area=area), entry)
    if row is None:
        raise WidgetError("A zone needs a polygon.")
    return row


def clean_map_zone(stored: Dict[str, Any], entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    wkt, area = stored.get("wkt"), stored.get("area")
    if not isinstance(wkt, str) or len(wkt) > MAX_TEXT or wkt and not shape_of(condition(wkt)):
        return None
    known = isinstance(area, (int, float)) and not isinstance(area, bool) and math.isfinite(area) and area > 0
    return dict(entry, field=FIELD, wkt=wkt, area=float(area) if wkt and known else None)


def condition_map_zone(row: Dict[str, Any], _quote_field: Callable[[str], str],
                       _quote_value: Callable[[Any], str]) -> str:
    return condition(row.get("wkt") or "")


def summary_map_zone(row: Dict[str, Any], _share_values: bool) -> Dict[str, Any]:
    return {"zone": bool(row["wkt"]), "square_metres": row["area"]}


def zones_of(rows: Iterable[Dict[str, Any]], layer_id: str) -> List[str]:
    """The polygons drawn for ``layer_id`` in ``rows``, each once."""
    return list(dict.fromkeys(row["wkt"] for row in rows if row.get("kind") == MAP_ZONE and row.get("wkt")
                              and row.get("layer_id") == layer_id))
