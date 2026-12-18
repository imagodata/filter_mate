# -*- coding: utf-8 -*-
"""The pixels of a raster that a zone drawn on the map holds.

A zone cuts pixels, not polygons made of them: the filter of a panel stays instant, whatever the raster. It is burnt in
a raster of its own, 1 where the centre of a pixel is inside, on the cells of the raster it cuts; the virtual raster of
the selection reads it beside the values (``raster_adapter.selection_virtual_uri``), and the figures of the panel count
the same cells.
"""
from __future__ import annotations

import logging
import math
import os
from typing import Any, Dict, NamedTuple, Optional, Sequence, Tuple

from qgis.core import QgsGeometry, QgsRectangle, QgsWkbTypes

from . import cache
from .geometry_tools import make_valid, transform_geometry

logger = logging.getLogger(__name__)

REFERENCE = "fm_zone"  # the zone beside the raster, in the formula of the raster calculator
MOST_CELLS = 100_000_000  # burnt at once; a larger zone has cells of several pixels, seen along its edge only
MOST_TEXT = 20_000  # core/modules/map_zone.py: a longer polygon is refused
_made: Dict[Tuple[Any, ...], str] = {}  # the rasters of this session, by grid and zones: a range moved keeps its zone


class Window(NamedTuple):
    """Cells of a raster: their extent, and how many."""

    extent: QgsRectangle
    width: int
    height: int


def crossed(zones: Sequence[str]) -> QgsGeometry:
    """What all the ``zones`` hold together."""
    shape = QgsGeometry.fromWkt(zones[0]) if zones else QgsGeometry()
    for wkt in zones[1:]:
        shape = shape.intersection(QgsGeometry.fromWkt(wkt))
    return shape


def window(extent: QgsRectangle, width: int, height: int, shape: QgsGeometry) -> Optional[Window]:
    """The cells of a raster that ``shape`` may hold; None when it is beside the raster."""
    if shape.isEmpty() or width < 1 or height < 1:
        return None
    box = shape.boundingBox()
    wide, high = extent.width() / width, extent.height() / height
    first = max(0, math.floor((box.xMinimum() - extent.xMinimum()) / wide))
    last = min(width, math.ceil((box.xMaximum() - extent.xMinimum()) / wide))
    top = max(0, math.floor((extent.yMaximum() - box.yMaximum()) / high))
    bottom = min(height, math.ceil((extent.yMaximum() - box.yMinimum()) / high))
    if last <= first or bottom <= top:
        return None
    return Window(QgsRectangle(extent.xMinimum() + first * wide, extent.yMaximum() - bottom * high,
                               extent.xMinimum() + last * wide, extent.yMaximum() - top * high),
                  last - first, bottom - top)


def grown(cells: Window, extent: QgsRectangle) -> Tuple[Window, int, int]:
    """``cells`` with the ones around them that the raster of ``extent`` has, and how many were added at the left and
    at the top: the slope of a pixel is read on its neighbours."""
    inner, wide, high = cells.extent, cells.extent.width() / cells.width, cells.extent.height() / cells.height
    left, right = int(inner.xMinimum() - extent.xMinimum() > wide / 2), int(extent.xMaximum() - inner.xMaximum() > wide / 2)
    top, bottom = int(extent.yMaximum() - inner.yMaximum() > high / 2), int(inner.yMinimum() - extent.yMinimum() > high / 2)
    return (Window(QgsRectangle(inner.xMinimum() - left * wide, inner.yMinimum() - bottom * high,
                                inner.xMaximum() + right * wide, inner.yMaximum() + top * high),
                   cells.width + left + right, cells.height + top + bottom), left, top)


def _burnt(shape: QgsGeometry, cells: Window, driver: str, path: str = "", crs_wkt: str = "",
           options: Sequence[str] = ()) -> Any:
    from osgeo import gdal, ogr
    target = gdal.GetDriverByName(driver).Create(path, cells.width, cells.height, 1, gdal.GDT_Byte, list(options))
    if target is None:
        raise OSError(f"the raster of a zone could not be written: {gdal.GetLastErrorMsg()}")
    extent = cells.extent
    target.SetGeoTransform((extent.xMinimum(), extent.width() / cells.width, 0.0,
                            extent.yMaximum(), 0.0, -extent.height() / cells.height))
    if crs_wkt:
        target.SetProjection(crs_wkt)
    target.GetRasterBand(1).SetNoDataValue(0)
    if shape.isEmpty():
        return target
    source = (ogr.GetDriverByName("MEM") or ogr.GetDriverByName("Memory")).CreateDataSource("zone")  # GDAL 3.11 renamed it
    layer = source.CreateLayer("zone", target.GetSpatialRef() if crs_wkt else None, ogr.wkbUnknown)
    feature = ogr.Feature(layer.GetLayerDefn())
    feature.SetGeometry(ogr.CreateGeometryFromWkb(bytes(shape.asWkb())))
    layer.CreateFeature(feature)
    gdal.RasterizeLayer(target, [1], layer, burn_values=[1])
    return target


def inside(shape: QgsGeometry, cells: Window) -> Any:
    """Which cells have their centre in ``shape``: a numpy array of booleans, from the top left."""
    burnt = _burnt(shape, cells, "MEM")  # held while it is read: its band does not keep it
    return burnt.GetRasterBand(1).ReadAsArray() == 1


def zone_raster(layer: Any, zones: Sequence[str]) -> str:
    """The file that is 1 inside every one of ``zones``, on the cells of ``layer`` and in its CRS."""
    extent = layer.extent()
    key = (extent.toString(12), layer.width(), layer.height(), layer.crs().toWkt(), tuple(zones))
    path = _made.get(key, "")
    if path and os.path.isfile(path):  # removed from the cache once no filter reads it
        return path
    shape = crossed(zones)
    cells = window(extent, layer.width(), layer.height(), shape)
    if cells is None:  # beside the raster, or zones that do not meet: one cell, outside
        wide, high = extent.width() / layer.width(), extent.height() / layer.height()
        cells, shape = Window(QgsRectangle(extent.xMinimum(), extent.yMaximum() - high, extent.xMinimum() + wide,
                                           extent.yMaximum()), 1, 1), QgsGeometry()
    step = max(1, math.ceil(math.sqrt(cells.width * cells.height / MOST_CELLS)))
    if step > 1:
        cells = Window(cells.extent, math.ceil(cells.width / step), math.ceil(cells.height / step))
    path = cache.new_path("zone", ".tif")
    try:
        _burnt(shape, cells, "GTiff", path, layer.crs().toWkt(), ("TILED=YES", "COMPRESS=DEFLATE", "BIGTIFF=IF_SAFER"))
    finally:
        cache.settle([path])  # read by the source of the raster in this very turn
    while len(_made) >= 32:
        _made.pop(next(iter(_made)))
    _made[key] = path
    return path


def _polygons(geometry: QgsGeometry) -> QgsGeometry:
    """A valid polygon of ``geometry``: a line drawn by hand crosses itself."""
    shape = make_valid(geometry)
    if shape.isEmpty() or shape.type() == QgsWkbTypes.GeometryType.PolygonGeometry:
        return shape
    parts = [part for part in shape.asGeometryCollection() if part.type() == QgsWkbTypes.GeometryType.PolygonGeometry]
    return QgsGeometry.unaryUnion(parts) if parts else QgsGeometry()


def zone_text(geometry: QgsGeometry, crs: Any, layer: Any, context: Any = None) -> Tuple[str, Optional[float]]:
    """A zone drawn on the map as a panel keeps it for ``layer``.

    Args:
        geometry: The polygon drawn, in ``crs``.
        context: The transform context of the project.

    Returns:
        Its polygon in the CRS of the layer, as fine as its pixels, and its area in square metres (None when unknown);
        ``("", None)`` when it is beside the layer.
    """
    from .segmentation import ground_area
    if crs != layer.crs():
        # A straight side on the map is not one in another CRS
        geometry = geometry.densifyByCount(max(1, min(20, 400 // max(1, sum(1 for _ in geometry.vertices())))))
    shape = _polygons(transform_geometry(geometry, crs, layer.crs(), context))
    extent = layer.extent()
    if shape.isEmpty() or not shape.intersects(QgsGeometry.fromRect(extent)):
        return "", None
    cell = min(extent.width() / max(1, layer.width()), extent.height() / max(1, layer.height()))
    places = max(0, min(15, math.ceil(-math.log10(cell / 50)))) if cell > 0 else 6
    tolerance, text, drawn = cell / 4, "", shape
    for _attempt in range(40):
        drawn = _polygons(shape.simplify(tolerance))
        if drawn.isEmpty():
            drawn = shape
        text = drawn.asWkt(places)
        if len(text) <= MOST_TEXT:
            break
        tolerance *= 2
    return text, ground_area(drawn, layer.crs())


def box_text(geometry: QgsGeometry, crs: Any, layer: Any, context: Any = None) -> Tuple[str, Optional[float]]:
    """A zone drawn on the map as a panel keeps it for the point cloud ``layer``: the box around it, which is all the
    filter of a cloud can ask of the place of its points (``core/modules/map_zone.py``).

    Args:
        geometry: The polygon drawn, in ``crs``.
        context: The transform context of the project.

    Returns:
        Its rectangle in the CRS of the cloud, its sides moved outwards to a millimetre (1e-9 degree), and its area in
        square metres (None when unknown); ``("", None)`` when it is beside the cloud. Not cut to the cloud, as the
        zone of a raster is not: a cloud cut for a while by EXPLORING would keep a zone cut too.
    """
    from .segmentation import ground_area
    if crs != layer.crs():
        # A straight side on the map is not one in another CRS
        geometry = geometry.densifyByCount(max(1, min(20, 400 // max(1, sum(1 for _ in geometry.vertices())))))
    shape = _polygons(transform_geometry(geometry, crs, layer.crs(), context))
    if shape.isEmpty():
        return "", None
    box, met = shape.boundingBox(), shape.boundingBox().intersect(layer.extent())
    if met.isEmpty() or not (met.width() > 0 and met.height() > 0 and box.width() > 0 and box.height() > 0):
        return "", None
    places = 9 if layer.crs().isGeographic() else 3
    grain = 10.0 ** places
    drawn = QgsGeometry.fromRect(QgsRectangle(
        math.floor(box.xMinimum() * grain) / grain, math.floor(box.yMinimum() * grain) / grain,
        math.ceil(box.xMaximum() * grain) / grain, math.ceil(box.yMaximum() * grain) / grain))
    return drawn.asWkt(places), ground_area(drawn, layer.crs())
