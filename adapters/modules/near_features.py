# -*- coding: utf-8 -*-
"""The features of a layer near objects outlined on an orthophoto: « Keep nearby » of a card « Similar objects »
(``core/modules/similar_objects.py``, the mockup of 16/12/2026: the buildings within 25 m of a pool).

The distance is measured in metres: in the CRS of the objects when it is projected in metres and keeps them at their
size, else in the UTM zone of their centre. A distance in degrees would mean another thing at each latitude, and one
in Web Mercator is 1.5 times too large in France.
"""
from __future__ import annotations

import logging
import math
from typing import Any, Iterable, List

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea, QgsFeatureRequest, QgsGeometry, QgsPointXY,
)

from ..qgis.coverage_layers.geometry_tools import transform_geometry

logger = logging.getLogger("FilterMate.Modules")

TRUE_SCALE = 0.01  # a CRS in metres whose metre is more than 1 % off on the ground is not measured in


def _in_metres(crs: Any) -> bool:
    from ..public_api.measures import metres
    return crs.isValid() and not crs.isGeographic() and crs.mapUnits() == metres()


def _true_to_scale(crs: Any, centre: Any, context: Any) -> bool:
    """Whether 100 m of ``crs`` at ``centre`` are 100 m on its ellipsoid (1 %): not in Web Mercator or a polar
    projection far from its pole. A CRS without an ellipsoid is taken at its word."""
    ellipsoid = crs.ellipsoidAcronym()
    if not ellipsoid or ellipsoid.upper() == "NONE":
        return True
    measure = QgsDistanceArea()
    measure.setSourceCrs(crs, context)
    if not measure.setEllipsoid(ellipsoid):
        return True
    ground = measure.measureLine(QgsPointXY(centre.x() - 50.0, centre.y()), QgsPointXY(centre.x() + 50.0, centre.y()))
    return ground > 0 and abs(ground - 100.0) <= 100.0 * TRUE_SCALE


def metric_crs(crs: Any, shapes: List[Any], context: Any) -> Any:
    """Where distances of ``shapes`` (in ``crs``) are measured in metres: ``crs`` itself when it is projected in
    metres true to scale there, else the UTM zone of their centre (WGS 84)."""
    box = shapes[0].boundingBox()
    for shape in shapes[1:]:
        box.combineExtentWith(shape.boundingBox())
    if _in_metres(crs) and _true_to_scale(crs, box.center(), context):
        return crs
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    centre = transform_geometry(QgsGeometry.fromPointXY(box.center()), crs, wgs84, context).asPoint()
    zone = min(60, max(1, int(math.floor((centre.x() + 180.0) / 6.0)) + 1))
    return QgsCoordinateReferenceSystem(f"EPSG:{(32600 if centre.y() >= 0 else 32700) + zone}")


def _valid(shape: Any) -> Any:
    """``shape`` as GEOS takes it: an outline rounded where it was written may cross itself, and one such outline
    would make the union of all of them empty."""
    return shape if shape.isGeosValid() else shape.makeValid()


def within(layer: Any, objects: Iterable[str], objects_crs: Any, distance: float, context: Any) -> List[int]:
    """The ids of the features of ``layer`` at most ``distance`` metres from one of ``objects`` (WKT in
    ``objects_crs``), in the order of the layer; none for no object, no distance or objects in no known place. What
    the filter of ``layer`` shows only: the caller reads a copy without the filters of the panels (``PanelActions``).

    Raises:
        QgsCsException: The objects cannot be taken to the CRS of the layer.
    """
    shapes = [_valid(shape) for shape in (QgsGeometry.fromWkt(wkt or "") for wkt in objects) if not shape.isEmpty()]
    if not shapes or distance <= 0 or not objects_crs.isValid():
        return []
    work = metric_crs(objects_crs, shapes, context)
    near = QgsGeometry.unaryUnion([transform_geometry(shape, objects_crs, work, context) for shape in shapes])
    if near.isEmpty():
        return []
    # The box where the features may be, taken to the CRS of the layer through its outline, densified: a box of a
    # projected CRS bends in another
    reach = near.buffer(distance, 8)
    box = transform_geometry(reach.densifyByCount(8), work, layer.crs(), context).boundingBox()
    moving = None if not layer.crs().isValid() or layer.crs() == work else \
        QgsCoordinateTransform(layer.crs(), work, context)
    found = []
    for feature in layer.getFeatures(QgsFeatureRequest().setFilterRect(box).setNoAttributes()):
        shape = feature.geometry()
        if shape.isNull() or shape.isEmpty():
            continue
        if moving is not None:
            shape = QgsGeometry(shape)
            try:
                shape.transform(moving)
            except Exception:  # noqa: BLE001 - QgsCsException: a feature beyond what the CRS covers is not near
                logger.debug("A feature could not be taken to the CRS of the objects", exc_info=True)
                continue
        apart = near.distance(shape)  # -1: GEOS could not measure it
        if 0 <= apart <= distance:
            found.append(feature.id())
    return found
