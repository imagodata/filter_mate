# -*- coding: utf-8 -*-
"""« Clicked object »: the object last clicked in an orthophoto with the margin of its panel, outlined by SAM 2.1 or by
its colour (the mockup of 16/12/2026); independent of QGIS and Qt.

It shows, and chooses nothing: what it holds is the object the similar ones are searched from. Undo leaves it as it
is, as the mockup does (its object is not part of what is filtered).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from .map_zone import MAX_TEXT

CLICKED_OBJECT = "clicked_object"
SAM, COLOUR = "sam", "colour"
ENGINES = (SAM, COLOUR)
FIELD = ""  # no band: it reads the picture as it is drawn
SHOWN = ("engine", "object_wkt", "object_area", "object_at")  # what a click changes: nothing that Undo takes back


def _number(value: Any) -> Optional[float]:
    known = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return float(value) if known else None


def _point(value: Any) -> Optional[List[float]]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    x, y = (_number(part) for part in value)
    return [x, y] if x is not None and y is not None else None


def make_clicked_object(entry: Dict[str, Any], *, engine: Any = SAM, **_args: Any) -> Dict[str, Any]:
    return clean_clicked_object(dict(entry, engine=engine), entry)


def clean_clicked_object(stored: Dict[str, Any], entry: Dict[str, Any]) -> Dict[str, Any]:
    engine, shape = stored.get("engine"), stored.get("object_wkt")
    shape = shape if isinstance(shape, str) and len(shape) <= MAX_TEXT else ""
    area = _number(stored.get("object_area")) if shape else None
    return dict(entry, field=FIELD, engine=engine if engine in ENGINES else SAM, object_wkt=shape,
                object_area=area if area is None or area >= 0 else None,
                object_at=_point(stored.get("object_at")) if shape else None)


def summary_clicked_object(row: Dict[str, Any], _share_values: bool) -> Dict[str, Any]:
    return {"engine": row["engine"], "object": bool(row["object_wkt"]), "area_m2": row["object_area"]}


def clicked(row: Dict[str, Any], wkt: str, area: Optional[float], at: Any) -> Dict[str, Any]:
    """``row`` holding the object ``wkt`` (CRS of its raster), of ``area`` m², clicked at ``at`` (the same CRS)."""
    return clean_clicked_object(dict(row, object_wkt=wkt, object_area=area, object_at=at), row)
