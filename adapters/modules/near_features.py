# -*- coding: utf-8 -*-
"""The features of a layer near objects outlined on an orthophoto: « Keep nearby » of a card « Similar objects »
(``core/modules/similar_objects.py``, the mockup of 16/12/2026: the buildings within 25 m of a pool).

The distance is measured in metres, in the CRS of the objects when it is projected in metres, else in the UTM zone of
their centre: a distance in degrees would mean another thing at each latitude.
"""
from __future__ import annotations

import logging
import math
from typing import Any, Iterable, List

from qgis.core import QgsCoordinateReferenceSystem, QgsFeatureRequest, QgsGeometry

from ..qgis.coverage_layers.geometry_tools import transform_geometry

logger = logging.getLogger("FilterMate.Modules")


def _in_metres(crs: Any) -> bool:
    from ..public_api.measures import metres
    return crs.isValid() and not crs.isGeographic() and crs.mapUnits() == metres()


def metric_crs(crs: Any, shapes: List[Any], context: Any) -> Any:
    """Where distances of ``shapes`` (in ``crs``) are measured in metres: ``crs`` itself when it is projected in
    metres, else the UTM zone of their centre (WGS 84)."""
    if _in_metres(crs):
        return crs
    box = shapes[0].boundingBox()
    for shape in shapes[1:]:
        box.combineExtentWith(shape.boundingBox())
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    centre = transform_geometry(QgsGeometry.fromPointXY(box.center()), crs, wgs84, context).asPoint()
    zone = min(60, max(1, int(math.floor((centre.x() + 180.0) / 6.0)) + 1))
    return QgsCoordinateReferenceSystem(f"EPSG:{(32600 if centre.y() >= 0 else 32700) + zone}")


def within(layer: Any, objects: Iterable[str], objects_crs: Any, distance: float, context: Any) -> List[int]:
    """The ids of the features of ``layer`` at most ``distance`` metres from one of ``objects`` (WKT in
    ``objects_crs``), in the order of the layer; none for no object or no distance. What the filter of ``layer``
    shows only: as a zone drawn chooses what it touches."""
    shapes = [shape for shape in (QgsGeometry.fromWkt(wkt or "") for wkt in objects) if not shape.isEmpty()]
    if not shapes or distance <= 0:
        return []
    work = metric_crs(objects_crs, shapes, context)
    near = QgsGeometry.unaryUnion([transform_geometry(shape, objects_crs, work, context) for shape in shapes])
    if near.isEmpty():
        return []
    # The box where the features may be, taken to the CRS of the layer through its outline, densified: a box of a
    # projected CRS bends in another
    reach = near.buffer(distance, 8)
    box = transform_geometry(reach.densifyByCount(8), work, layer.crs(), context).boundingBox()
    found = []
    for feature in layer.getFeatures(QgsFeatureRequest().setFilterRect(box).setNoAttributes()):
        shape = feature.geometry()
        if shape.isNull() or shape.isEmpty():
            continue
        try:
            moved = transform_geometry(shape, layer.crs(), work, context)
        except Exception:  # noqa: BLE001 - QgsCsException: a feature beyond what the CRS covers is not near
            logger.debug("A feature could not be taken to the CRS of the objects", exc_info=True)
            continue
        apart = near.distance(moved)  # -1: GEOS could not measure it
        if 0 <= apart <= distance:
            found.append(feature.id())
    return found

