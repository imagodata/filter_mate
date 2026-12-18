# -*- coding: utf-8 -*-
"""The zone drawn on the map for a raster or a point cloud of a panel; independent of QGIS and Qt.

The pixels of a raster cannot be selected one by one as features are: a zone is drawn, and those whose centre it holds
are chosen. Kept as a row of the panel, as what is chosen on a layer with features is (``map_choice.py``): Filter, Undo,
« Reset all » and the band over the splitter treat it as any choice, and no widget shows it.

The points of a cloud neither: its filter knows their X and their Y only, so the zone a cloud keeps is the box around
what was drawn (``BOX``), as the zone of EXPLORING is.
"""
from __future__ import annotations

import math
import re
from decimal import Decimal
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .errors import WidgetError

MAP_ZONE = "map_zone"
FIELD = "@"  # no band: a zone is the same for all
BOX = "XY"  # ``field`` of the zone of a point cloud: asked of the X and the Y of its points, between those of its box
# Written in the project with the conditions of the panel: the caller draws a zone with fewer points (zone_text).
MAX_TEXT = 20_000
# QGIS writes « Polygon ((…)) » or « POLYGON((…)) », by version
_WITHIN = re.compile(r"^\"@\" WITHIN '((?:MULTI)?POLYGON ?\([-+0-9e., ()]+\))'$", re.IGNORECASE)
_NUMBER = re.compile(r"^[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?$", re.IGNORECASE)
FARTHEST = 1e12  # a coordinate further than this, in any CRS, is no place: its bounds would be digits only


def condition(wkt: str) -> str:
    """``"@" WITHIN 'POLYGON((…))'``: what a zone asks, in the coordinates of its layer; "" for no zone."""
    return f"\"{FIELD}\" WITHIN '{wkt}'" if wkt else ""


def shape_of(text: str) -> str:
    """The polygon of a condition of a zone; "" for any other text."""
    found = _WITHIN.match(text)
    return found.group(1) if found else ""


def box_of(wkt: str) -> Optional[Tuple[float, float, float, float]]:
    """West, south, east, north of the polygon of a zone; None for a text that is not one, that holds no surface, or
    whose points are not each an X and a Y."""
    if not wkt or not shape_of(condition(wkt)):
        return None
    across, up = [], []
    for point in re.sub(r"^[A-Za-z ]*", "", wkt).replace("(", " ").replace(")", " ").split(","):
        numbers = point.split()
        if len(numbers) != 2 or not all(_NUMBER.match(number) for number in numbers):
            return None  # a point of 3 numbers, a number cut in two, a comma with nothing after it
        x, y = map(float, numbers)
        if not (abs(x) <= FARTHEST and abs(y) <= FARTHEST):
            return None
        across.append(x)
        up.append(y)
    if len(across) < 3:
        return None
    box = min(across), min(up), max(across), max(up)
    return box if box[2] > box[0] and box[3] > box[1] else None


def _bound(value: float) -> str:
    """``value`` as it was read from the polygon: the bounds are already rounded outwards (``zone_text``, its box), and
    the decimals of the binary number would move them by a hair, inwards as often as outwards."""
    text = format(Decimal(repr(float(value))), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("", "-", "-0") else text


def reads(row: Dict[str, Any], cloud: bool) -> bool:
    """Whether a zone ``row`` is one of a point cloud (``cloud``) or of a raster: a zone found again for a layer of
    the other sort asks it a condition it cannot read."""
    return (row.get("field") == BOX) == cloud


def box_condition(wkt: str) -> str:
    """``X >= .. AND X <= .. AND Y >= .. AND Y <= ..``: the points of a cloud in the box of a zone, in the words of
    its filter (those EXPLORING writes its own zone with); "" for no zone."""
    box = box_of(wkt)
    if box is None:
        return ""
    west, south, east, north = map(_bound, box)
    return f"X >= {west} AND X <= {east} AND Y >= {south} AND Y <= {north}"


def make_map_zone(entry: Dict[str, Any], *, wkt: str = "", area: Optional[float] = None, **_args: Any) -> Dict[str, Any]:
    row = clean_map_zone(dict(entry, wkt=wkt, area=area), entry)
    if row is None:
        raise WidgetError("A zone needs a polygon.")
    return row


def clean_map_zone(stored: Dict[str, Any], entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    wkt, area = stored.get("wkt"), stored.get("area")
    if not isinstance(wkt, str) or len(wkt) > MAX_TEXT or wkt and not shape_of(condition(wkt)):
        return None
    field = BOX if stored.get("field") == BOX else FIELD
    if field == BOX and wkt and box_of(wkt) is None:
        return None
    known = isinstance(area, (int, float)) and not isinstance(area, bool) and math.isfinite(area) and area > 0
    return dict(entry, field=field, wkt=wkt, area=float(area) if wkt and known else None)


def condition_map_zone(row: Dict[str, Any], _quote_field: Callable[[str], str],
                       _quote_value: Callable[[Any], str]) -> str:
    wkt = row.get("wkt") or ""
    return box_condition(wkt) if row.get("field") == BOX else condition(wkt)


def summary_map_zone(row: Dict[str, Any], _share_values: bool) -> Dict[str, Any]:
    return {"zone": bool(row["wkt"]), "square_metres": row["area"]}


def zones_of(rows: Iterable[Dict[str, Any]], layer_id: str) -> List[str]:
    """The polygons drawn for ``layer_id`` in ``rows``, each once."""
    return list(dict.fromkeys(row["wkt"] for row in rows if row.get("kind") == MAP_ZONE and row.get("wkt")
                              and row.get("layer_id") == layer_id))
