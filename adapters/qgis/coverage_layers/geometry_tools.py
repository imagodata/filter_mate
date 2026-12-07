# -*- coding: utf-8 -*-
"""
Geometry helpers shared by the coverage adapters.

* :func:`mask_to_geometry` turns a boolean grid (pixels of a raster selection,
  cells holding points of a point cloud selection) into one valid polygon;
  :func:`sieve_mask`, :func:`polygonize_mask`, :func:`merge_tile_polygons` and
  :func:`pixel_to_map` are its steps, for a grid read tile by tile.
* :func:`buffer_geometry` applies the FILTERING buffer settings.
* :func:`transform_geometry` reprojects a geometry for a target layer.
"""
import logging
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCoordinateTransformContext,
    QgsGeometry,
    QgsRectangle,
)
from qgis.PyQt.QtGui import QTransform

try:
    from ....filtermate_core.domain.filter_options import BBOX, predicate
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.filter_options import BBOX, predicate

logger = logging.getLogger(__name__)


def _end_cap(buffer_type: str):
    style = getattr(Qgis, 'EndCapStyle', None)
    name = (buffer_type or 'Round').strip().lower()
    if style is not None:
        return {'flat': style.Flat, 'square': style.Square}.get(name, style.Round)
    return {'flat': 2, 'square': 3}.get(name, 1)


def _join_style(buffer_type: str):
    style = getattr(Qgis, 'JoinStyle', None)
    name = (buffer_type or 'Round').strip().lower()
    if style is not None:
        return style.Miter if name in ('flat', 'square') else style.Round
    return 2 if name in ('flat', 'square') else 1


def buffer_geometry(geometry: QgsGeometry, value: float, segments: int = 5, buffer_type: str = 'Round') -> QgsGeometry:
    """Buffer ``geometry`` like the vector engine does (negative value = erosion).

    Args:
        geometry: Source geometry.
        value: Distance in the geometry's CRS units; 0 returns a copy.
        segments: Segments per quarter circle.
        buffer_type: ``Round``, ``Flat`` or ``Square``.
    """
    if geometry is None or geometry.isEmpty() or not value:
        return QgsGeometry(geometry) if geometry is not None else QgsGeometry()
    try:
        result = geometry.buffer(float(value), int(segments or 5), _end_cap(buffer_type), _join_style(buffer_type), 2.0)
    except TypeError:
        result = geometry.buffer(float(value), int(segments or 5))
    if result is None or result.isEmpty():
        return QgsGeometry()
    return result


def transform_geometry(geometry: QgsGeometry, source_crs: QgsCoordinateReferenceSystem,
                       target_crs: QgsCoordinateReferenceSystem,
                       context: Optional[QgsCoordinateTransformContext] = None) -> QgsGeometry:
    """Return a copy of ``geometry`` in ``target_crs`` (no-op when the CRS are equal or invalid)."""
    result = QgsGeometry(geometry)
    if result.isEmpty() or not source_crs.isValid() or not target_crs.isValid() or source_crs == target_crs:
        return result
    transform = QgsCoordinateTransform(source_crs, target_crs, context or QgsCoordinateTransformContext())
    result.transform(transform)
    return result


def make_valid(geometry: QgsGeometry) -> QgsGeometry:
    """Return a valid version of ``geometry`` (unchanged when already valid)."""
    if geometry is None or geometry.isEmpty():
        return QgsGeometry()
    try:
        if geometry.isGeosValid():
            return geometry
        fixed = geometry.makeValid()
        return fixed if fixed is not None and not fixed.isEmpty() else geometry
    except Exception:
        return geometry


@dataclass
class UnionReport:
    """What a union had to do: the parts it repaired, those it left out (GEOS could not use them), and the message of GEOS
    when the union failed all the same (``error``)."""

    repaired: int = 0
    dropped: int = 0
    error: str = ''


def _geos_error(geometry) -> str:
    try:
        return str(geometry.lastError() or '')[:300] if geometry is not None else ''
    except (AttributeError, RuntimeError):
        return ''


def union_report(geometries: Sequence[QgsGeometry]) -> Tuple[QgsGeometry, UnionReport]:
    """``(union, report)`` of a list of geometries, an empty geometry for an empty list.

    2026-11-29: GEOS refuses the union of a list that holds an invalid polygon (``TopologyException: side location
    conflict``: 32 of the 3,172 parcels of the RPG, a bow-tie, a ring that crosses itself) and gives an empty geometry,
    which a cross filter read as "no source". The invalid parts are repaired one by one before the union (the check of
    validity of 300,000 polygons takes 0.4 s, their union 71 s); if the union fails all the same it is made by groups,
    so that a polygon GEOS cannot use is left out (counted in ``report.dropped``) and not the others.
    """
    report = UnionReport()
    parts = [g for g in geometries if g is not None and not g.isEmpty()]
    if not parts:
        return QgsGeometry(), report
    if len(parts) == 1:
        return make_valid(QgsGeometry(parts[0])), report
    repaired = []
    for part in parts:
        if part.isGeosValid():
            repaired.append(part)
            continue
        fixed = make_valid(QgsGeometry(part))
        if fixed.isEmpty():
            report.dropped += 1
        else:
            repaired.append(fixed)
            report.repaired += 1
    union = QgsGeometry.unaryUnion(repaired) if repaired else QgsGeometry()
    if union is None or union.isEmpty():
        report.error = _geos_error(union)
        union, left = _chunked_union(repaired)
        report.dropped += left
    if union is None or union.isEmpty():
        return QgsGeometry(), report  # failed all the same: ``error`` says what GEOS answered
    return make_valid(union), report


def union_geometries(geometries: Sequence[QgsGeometry]) -> QgsGeometry:
    """Union of a list of geometries, empty geometry for an empty list (see :func:`union_report`)."""
    return union_report(geometries)[0]


def _chunked_union(parts: Sequence[QgsGeometry], size: int = 200) -> Tuple[QgsGeometry, int]:
    """``(union, left out)``: the union of ``parts`` by groups, then of the groups. A group GEOS cannot unite is united
    one polygon at a time, and a polygon it cannot use is left out."""
    groups, left = [], 0
    for start in range(0, len(parts), size):
        chunk = list(parts[start:start + size])
        united = QgsGeometry.unaryUnion(chunk)
        if united is None or united.isEmpty():
            united = QgsGeometry()
            for item in chunk:
                try:
                    merged = QgsGeometry(item) if united.isEmpty() else united.combine(item)
                except Exception:  # a polygon GEOS cannot use
                    merged = None
                if merged is not None and not merged.isEmpty():
                    united = merged
                else:
                    left += 1
        if not united.isEmpty():
            groups.append(united)
    if not groups:
        return QgsGeometry(), left
    final = groups[0] if len(groups) == 1 else QgsGeometry.unaryUnion(groups)
    return (final if final is not None else QgsGeometry()), left


def extent_polygon(extent: QgsRectangle) -> QgsGeometry:
    return QgsGeometry.fromRect(extent)


def sieve_mask(mask, sieve_pixels: int):
    """``mask`` without its patches smaller than ``sieve_pixels`` cells (GDAL SieveFilter, 8-connected).

    The holes of fewer cells are filled the same way. A cell keeps the value
    the sieve of the whole grid gives it as long as the grid holds every cell
    within ``sieve_pixels`` of it: a tile read with that margin is sieved as the
    whole raster would be.
    """
    import numpy as np
    from osgeo import gdal

    grid = np.ascontiguousarray((mask != 0).astype('uint8'))
    if not sieve_pixels or sieve_pixels <= 1 or not grid.any():
        return grid != 0
    rows, cols = grid.shape
    mem = gdal.GetDriverByName('MEM').Create('', int(cols), int(rows), 1, gdal.GDT_Byte)
    band = mem.GetRasterBand(1)
    band.WriteArray(grid)
    band.SetNoDataValue(0)
    gdal.SieveFilter(band, None, band, int(sieve_pixels), 8)
    return band.ReadAsArray() != 0


def polygonize_mask(mask, geotransform: Tuple[float, float, float, float, float, float]) -> List[QgsGeometry]:
    """Polygons of the true cells of a 2D grid, one per patch of 4-connected cells (GDAL Polygonize).

    Two of them never share an edge (they would be one patch): they can be
    collected without a union.

    Args:
        mask: 2D numpy array, non-zero where the cell is selected.
        geotransform: GDAL geotransform of the grid.
    """
    import numpy as np
    from osgeo import gdal, ogr

    grid = np.ascontiguousarray((mask != 0).astype('uint8'))
    if not grid.any():
        return []
    rows, cols = grid.shape
    mem = gdal.GetDriverByName('MEM').Create('', int(cols), int(rows), 1, gdal.GDT_Byte)
    mem.SetGeoTransform(tuple(float(v) for v in geotransform))
    band = mem.GetRasterBand(1)
    band.WriteArray(grid)
    band.SetNoDataValue(0)
    driver = ogr.GetDriverByName('Memory') or ogr.GetDriverByName('MEM')
    vector = driver.CreateDataSource('fm5_mask')
    layer = vector.CreateLayer('mask', None, ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn('v', ogr.OFTInteger))
    gdal.Polygonize(band, band, layer, 0, [], callback=None)
    geometries = []
    for feature in layer:
        if feature.GetField(0) == 0:
            continue
        ogr_geom = feature.GetGeometryRef()
        if ogr_geom is not None:
            geometry = QgsGeometry()
            geometry.fromWkb(bytes(ogr_geom.ExportToWkb()))
            geometries.append(geometry)
    return geometries


def merge_tile_polygons(inner: Sequence[QgsGeometry], edge: Sequence[QgsGeometry]) -> QgsGeometry:
    """One valid (multi)polygon from the polygons of tiles polygonized apart (:func:`polygonize_mask`).

    ``edge`` are the polygons touching an edge their tile shares with another:
    only they can continue across it, and only they go through the union. The
    ``inner`` ones are apart from every other polygon already and are collected
    as they are, which saves most of the union on a large selection.
    """
    merged = union_geometries(edge)
    parts = list(inner)
    if not merged.isEmpty():
        parts.extend(merged.asGeometryCollection() if merged.isMultipart() else [merged])
    if not parts:
        return QgsGeometry()
    if len(parts) == 1:
        return make_valid(parts[0])
    return make_valid(QgsGeometry.collectGeometry(parts))


def pixel_to_map(geometry: QgsGeometry, geotransform: Tuple[float, float, float, float, float, float]) -> QgsGeometry:
    """Copy of ``geometry``, drawn in (column, row) cell coordinates, moved to the map by ``geotransform`` (north up)."""
    result = QgsGeometry(geometry)
    if result.isEmpty():
        return result
    x_origin, size_x, _, y_origin, _, size_y = (float(v) for v in geotransform)
    result.transform(QTransform(size_x, 0.0, 0.0, size_y, x_origin, y_origin))
    return result


def mask_to_geometry(mask, geotransform: Tuple[float, float, float, float, float, float], crs_wkt: str,
                     sieve_pixels: int = 0, simplify_tolerance: float = 0.0) -> QgsGeometry:
    """Polygonize the true cells of a 2D grid.

    Args:
        mask: 2D numpy array, non-zero where the cell is selected.
        geotransform: GDAL geotransform of the grid.
        crs_wkt: CRS of the grid (WKT), unused: the geometry carries none.
        sieve_pixels: Remove selected patches smaller than this number of cells (0 = keep all).
        simplify_tolerance: Douglas-Peucker tolerance of the result (0 = none).

    Returns:
        A valid (multi)polygon, empty when nothing is selected.
    """
    grid = mask != 0
    if not grid.any():
        return QgsGeometry()
    if sieve_pixels and sieve_pixels > 1:
        sieved = sieve_mask(grid, sieve_pixels)
        if sieved.any():  # only small patches: the sieve never empties a selection
            grid = sieved
    result = union_geometries(polygonize_mask(grid, geotransform))
    if simplify_tolerance and simplify_tolerance > 0 and not result.isEmpty():
        simplified = result.simplify(float(simplify_tolerance))
        if simplified is not None and not simplified.isEmpty():
            result = make_valid(simplified)
    return result


# --- morphology (numpy only: QGIS ships no scipy) ----------------------------

def dilate_mask(mask, radius: int = 1):
    """``mask`` grown by ``radius`` cells in the four directions (a diamond of that radius)."""
    import numpy as np
    grid = np.asarray(mask, dtype=bool)
    for _ in range(max(0, int(radius))):
        grown = grid.copy()
        grown[1:, :] |= grid[:-1, :]
        grown[:-1, :] |= grid[1:, :]
        grown[:, 1:] |= grid[:, :-1]
        grown[:, :-1] |= grid[:, 1:]
        grid = grown
    return grid


def erode_mask(mask, radius: int = 1):
    """``mask`` shrunk by ``radius`` cells: a cell stays set when its four neighbours are.

    The outside of the grid counts as set: a patch on the edge keeps its edge cells (the
    window read around a click is grown when the patch reaches its side, not eroded there).
    """
    import numpy as np
    return ~dilate_mask(~np.asarray(mask, dtype=bool), radius)


def shrink_back(grown, occupied, radius: int = 1):
    """``grown`` (``occupied`` dilated by :func:`dilate_mask`) shrunk back by ``radius`` cells without cutting a thin row.

    An eroded cell goes unless it is occupied, or it is a grown cell between two occupied
    ones (two of its four neighbours: a gap of one cell in a hedge, the step of a diagonal
    row of points). The rim the dilation added goes, so an object is no longer one cell
    larger all around; a neck of grown cells two cells long between two objects is cut;
    a band of grown cells wider than that (two buildings two cells apart along a wall)
    stays, as in a closing. Every occupied cell stays. Cell by cell, so the clicked object
    and the footprint of its class get the same cells (point_cloud_objects).
    """
    import numpy as np
    grown = np.asarray(grown, dtype=bool)
    occupied = np.asarray(occupied, dtype=bool) & grown
    neighbours = np.zeros(grown.shape, dtype='uint8')
    neighbours[1:, :] += occupied[:-1, :]
    neighbours[:-1, :] += occupied[1:, :]
    neighbours[:, 1:] += occupied[:, :-1]
    neighbours[:, :-1] += occupied[:, 1:]
    return erode_mask(grown, radius) | occupied | (grown & (neighbours >= 2))


def open_mask(mask, radius: int = 1):
    """Opening of ``mask``: eroded then dilated by ``radius``.

    The pixel-wide bridges and the specks thinner than ``2 radius + 1`` cells go, the
    patches keep their size: a pool stays apart from the lawn it touches by a line of
    pixels of its colour. A patch thinner than that (a path, a fence) goes with them.
    """
    return dilate_mask(erode_mask(mask, radius), radius)


def patch_cores(mask, radius: int = 1):
    """The patches of ``mask`` without the pixel-wide bridges and corridors that join them.

    A cell stays when at least three of its four neighbours are set (the outside of
    the grid counts as set) and the opening of ``radius`` keeps it. The first rule
    cuts a line of pixels of any length (its cells have two neighbours) and takes the
    corners of a patch; the opening cuts a corridor two cells wide once it is longer
    than ``2 radius``. Each patch keeps its edge cells along the axes, loses the ring
    of a diagonal edge; a patch thinner than three cells goes entirely.
    """
    import numpy as np
    grid = np.asarray(mask, dtype=bool)
    padded = np.pad(grid, 1, constant_values=True)
    neighbours = (padded[:-2, 1:-1].astype(np.int8) + padded[2:, 1:-1] + padded[1:-1, :-2] + padded[1:-1, 2:])
    return grid & (neighbours >= 3) & open_mask(grid, radius)


def compactness(geometry) -> float:
    """``4 π area / perimeter²`` of a polygon: 1 for a disc, towards 0 for a line; 0 when unknown."""
    import math
    try:
        area, perimeter = float(geometry.area()), float(geometry.length())
    except (AttributeError, TypeError):
        return 0.0
    if not (area > 0 and perimeter > 0):
        return 0.0
    return min(1.0, 4.0 * math.pi * area / (perimeter * perimeter))


# Predicates a target can test against the union of the source features:
# intersecting the union is intersecting one of them, being disjoint from it
# is being disjoint from all of them. The others hold when ONE source feature
# satisfies them (see SourceParts).
WHOLE_SOURCE_METHODS = ('intersects', 'disjoint')

# QgsGeometryEngine methods to call on the *source* engine for a predicate
# expressed on the *target* (target.contains(source) == source.within(target)).
_ENGINE_METHOD_FOR_TARGET_METHOD = {
    'intersects': 'intersects',
    'disjoint': 'disjoint',
    'equals': 'isEqual',
    'touches': 'touches',
    'overlaps': 'overlaps',
    'crosses': 'crosses',
    'contains': 'within',
    'within': 'contains',
}


# BBOX: the box of the target meets the box of the source. No engine method tests it.
BOX_METHOD = predicate(BBOX).geometry_method


class PreparedSource:
    """A source geometry tested against many targets: the geometry and its prepared GEOS engine.

    The engine keeps a pointer to its geometry, kept alive here; BBOX is asked
    to the geometry, the other predicates to the engine.
    """

    __slots__ = ('geometry', 'engine')

    def __init__(self, geometry: QgsGeometry) -> None:
        self.geometry = geometry
        self.engine = QgsGeometry.createGeometryEngine(geometry.constGet())
        self.engine.prepareGeometry()


def prepared_engine(geometry: QgsGeometry) -> PreparedSource:
    """The source geometry with its prepared GEOS engine."""
    return PreparedSource(geometry)


def target_matches(source: PreparedSource, target_geometry: QgsGeometry, methods: Sequence[str]) -> bool:
    """True when ``target.<method>(source)`` holds for at least one method (ORed).

    BBOX compares the box of the target with the box of ``source``: it is meant
    for ONE source element (see SourceParts), the box of a union also covers
    what lies between its elements.
    """
    abstract = target_geometry.constGet()
    for method in methods:
        try:
            if method == BOX_METHOD:
                matched = target_geometry.boundingBoxIntersects(source.geometry)
            else:
                matched = getattr(source.engine, _ENGINE_METHOD_FOR_TARGET_METHOD.get(method, 'intersects'))(abstract)
            if matched:
                return True
        except Exception as exc:  # invalid target geometry
            logger.debug(f"[FM5] predicate {method} failed on a target geometry: {exc}")
    return False


class SourceParts:
    """Source features tested one by one: ``target.<method>(feature)`` for at least one of them."""

    def __init__(self, parts: Sequence[QgsGeometry]) -> None:
        from qgis.core import QgsSpatialIndex
        self._sources: List[PreparedSource] = []
        self._index = QgsSpatialIndex()
        for part in parts:
            if part is None or part.isEmpty():
                continue
            self._index.addFeature(len(self._sources), part.boundingBox())
            self._sources.append(prepared_engine(part))

    def matches(self, target_geometry: QgsGeometry, methods: Sequence[str]) -> bool:
        """True when one source feature whose box meets the target's satisfies one of ``methods``."""
        for number in self._index.intersects(target_geometry.boundingBox()):
            if target_matches(self._sources[number], target_geometry, methods):
                return True
        return False
