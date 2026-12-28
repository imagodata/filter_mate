# -*- coding: utf-8 -*-
"""
CRS Utilities Module

EPIC-1 Migration: Created from orphan modules/crs_utils.pyc
Date: January 2026

Provides coordinate reference system utilities for:
- CRS type detection (geographic vs metric)
- CRS transformation
- Optimal metric CRS selection

Usage:
    from ...core.geometry.crs_utils import (        is_geographic_crs,
        is_metric_crs,
        get_optimal_metric_crs
    )
"""

import logging
import math
from typing import Iterable, Optional, Tuple

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsPoint,
    QgsProject,
    QgsRectangle,
    QgsUnitTypes,
    QgsWkbTypes
)

logger = logging.getLogger('FilterMate.Core.Geometry.CRS')

# Default metric CRS (Web Mercator)
DEFAULT_METRIC_CRS = "EPSG:3857"


def is_geographic_crs(crs: Optional[QgsCoordinateReferenceSystem]) -> bool:
    """
    Check if CRS uses geographic coordinates (degrees).

    Args:
        crs: Coordinate reference system to check

    Returns:
        bool: True if CRS is geographic (lat/lon)
    """
    if crs is None or not crs.isValid():
        return False
    return crs.isGeographic()


def is_metric_crs(crs: Optional[QgsCoordinateReferenceSystem]) -> bool:
    """
    Check if CRS uses metric units (meters, km).

    Args:
        crs: Coordinate reference system to check

    Returns:
        bool: True if CRS uses metric units
    """
    if crs is None or not crs.isValid():
        return False

    units = crs.mapUnits()
    return units in (
        QgsUnitTypes.DistanceUnit.DistanceMeters,
        QgsUnitTypes.DistanceUnit.DistanceKilometers,
        QgsUnitTypes.DistanceUnit.DistanceCentimeters,
        QgsUnitTypes.DistanceUnit.DistanceMillimeters
    )


def get_crs_units(crs: Optional[QgsCoordinateReferenceSystem]) -> str:
    """
    Get human-readable unit name for CRS.

    Args:
        crs: Coordinate reference system

    Returns:
        str: Unit name (e.g., "meters", "degrees")
    """
    if crs is None or not crs.isValid():
        return "unknown"

    units = crs.mapUnits()
    unit_names = {
        QgsUnitTypes.DistanceUnit.DistanceMeters: "meters",
        QgsUnitTypes.DistanceUnit.DistanceKilometers: "kilometers",
        QgsUnitTypes.DistanceUnit.DistanceFeet: "feet",
        QgsUnitTypes.DistanceUnit.DistanceNauticalMiles: "nautical miles",
        QgsUnitTypes.DistanceUnit.DistanceYards: "yards",
        QgsUnitTypes.DistanceUnit.DistanceMiles: "miles",
        QgsUnitTypes.DistanceUnit.DistanceDegrees: "degrees",
        QgsUnitTypes.DistanceUnit.DistanceCentimeters: "centimeters",
        QgsUnitTypes.DistanceUnit.DistanceMillimeters: "millimeters",
    }
    return unit_names.get(units, "unknown")


def get_optimal_metric_crs(
    geometry: Optional[QgsGeometry] = None,
    source_crs: Optional[QgsCoordinateReferenceSystem] = None
) -> QgsCoordinateReferenceSystem:
    """
    Get optimal metric CRS for a geometry or location.

    Attempts to select an appropriate UTM zone based on geometry centroid.
    Falls back to Web Mercator (EPSG:3857) if UTM cannot be determined.

    Args:
        geometry: Optional geometry to determine location
        source_crs: CRS of the geometry (needed for reprojection)

    Returns:
        QgsCoordinateReferenceSystem: Metric CRS (UTM zone or Web Mercator)
    """
    # Default fallback
    default_crs = QgsCoordinateReferenceSystem(DEFAULT_METRIC_CRS)

    if geometry is None or geometry.isEmpty():
        return default_crs

    try:
        # Get centroid in WGS84
        centroid = geometry.centroid().asPoint()

        # If source CRS is provided and not WGS84, transform centroid
        if source_crs is not None and source_crs.isValid():
            wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
            if source_crs.authid() != "EPSG:4326":
                transform = QgsCoordinateTransform(source_crs, wgs84, QgsProject.instance())
                centroid = transform.transform(centroid)

        lon = centroid.x()
        lat = centroid.y()

        # Calculate UTM zone
        utm_zone = int((lon + 180) / 6) + 1

        # Determine hemisphere
        if lat >= 0:
            epsg_code = 32600 + utm_zone  # Northern hemisphere
        else:
            epsg_code = 32700 + utm_zone  # Southern hemisphere

        utm_crs = QgsCoordinateReferenceSystem(f"EPSG:{epsg_code}")
        if utm_crs.isValid():
            logger.debug(f"Selected UTM zone: EPSG:{epsg_code}")
            return utm_crs

    except Exception as e:
        logger.warning(f"Could not determine optimal UTM zone: {e}")

    return default_crs


def metric_crs_for(crs: Optional[QgsCoordinateReferenceSystem], layer=None, shapes: Optional[Iterable] = None,
                   distance: float = 0.0) -> Optional[QgsCoordinateReferenceSystem]:
    """The CRS a filter draws its distance in around the features of a source layer whose CRS is ``crs``.

    None when ``crs`` is in metres: the distance is drawn in it. Otherwise (degrees, feet) the UTM zone of the middle
    of the extent of ``layer``, EPSG:3857 when none fits. One rule for the engines (``configure_metric_crs`` of the
    filter task, the OGR source) and for the numbers said before Filter (ui/controllers/target_counts.py): a distance
    of 150 m drawn in EPSG:3857 is 150 / cos(latitude) too short (121 m at La Valette, 36° N).

    ``shapes`` (the geometries chosen in the layer; None: all its features) and ``distance`` count for a layer wider
    than a zone only: ``_crs_of_a_wide_layer``.
    """
    if not (is_geographic_crs(crs) or not is_metric_crs(crs)):
        return None
    extent = layer.extent() if layer else None
    if extent and _wider_than_a_zone(extent, crs):
        return _crs_of_a_wide_layer(crs, layer, list(shapes or ()), distance)
    return get_optimal_metric_crs(geometry=QgsGeometry.fromRect(extent) if extent else None, source_crs=crs)


WIDEST_ZONED = 12.0  # degrees of longitude a layer may span to be drawn in one UTM zone: the zone and its neighbours
MOST_NORTH = 85.0  # degrees of latitude: EPSG:3857 has no pole
EARTH_RADIUS = 6371000.0  # metres


def _crs_of_a_wide_layer(crs, layer, shapes: list, distance: float) -> QgsCoordinateReferenceSystem:
    """Where ``distance`` is drawn around ``shapes``, chosen in a layer of a continent (none: all its features).

    A feature 90° away from the middle of the layer is out of reach of its UTM zone (the transform fails, or stretches
    the distance seven times). EPSG:3857 holds everywhere, but its distances are short by cos(latitude): 100 m are 71 m
    at 45°, 50 m at 60°. So the zone of the middle of what is chosen is taken, not of the layer, where its distances
    are closer to those of the ground (2026-12-27).

    Not when an edge of a shape is long: it is straight in degrees, as in EPSG:3857 along a parallel, and bends once it
    is drawn in a zone (the 28° of the 49th parallel between Canada and the USA: by 95 km). An edge of e radians moves
    by less than R·e²/8, compared with what the zone gains on the distance. The edges of a whole layer are not read:
    only its points go to a zone.
    """
    mercator = QgsCoordinateReferenceSystem(DEFAULT_METRIC_CRS)
    if not distance or not (shapes or _has_points(layer)):
        return mercator
    extent = extent_of(shapes) if shapes else layer.extent()
    zone = get_optimal_metric_crs(geometry=QgsGeometry.fromPointXY(extent.center()), source_crs=crs)
    drawn, zoned = (ground_metres(candidate, extent, crs) for candidate in (mercator, zone))
    if drawn is None or zoned is None:
        return mercator
    gained = _furthest_from_one(drawn) - _furthest_from_one(zoned)  # metres, on 1 m
    if gained <= APPROXIMATE:  # not worth it, and no edge would be short enough
        return mercator
    longest = math.degrees(math.sqrt(8 * abs(distance) * gained / EARTH_RADIUS))
    if is_geographic_crs(crs) and any(_has_an_edge_over(shape, longest) for shape in shapes):
        return mercator
    return zone


def _has_points(layer) -> bool:
    return layer.geometryType() == QgsWkbTypes.GeometryType.PointGeometry


def _has_an_edge_over(shape, longest: float) -> bool:
    """Whether a vertex is added when ``shape`` is given one every ``longest`` units (read by QGIS, not one by one)."""
    if shape.isNull() or shape.isEmpty():
        return False
    dense = shape.densifyByDistance(longest)  # named: constGet() of a geometry nothing holds any more closes QGIS
    return dense.isNull() or dense.constGet().nCoordinates() > shape.constGet().nCoordinates()  # null: GEOS refused it


def extent_of(shapes: Iterable) -> QgsRectangle:
    """The rectangle around geometries of one CRS. An empty one has none: its corner would be (0, 0)."""
    extent = QgsRectangle()
    for shape in shapes:
        if not shape.isNull() and not shape.isEmpty():
            extent.combineExtentWith(shape.boundingBox())
    return extent


def ground_metres(crs: QgsCoordinateReferenceSystem, extent, extent_crs) -> Optional[Tuple[float, float]]:
    """``(the least, the most)`` metres on the ground of a distance of 1 drawn in ``crs``, over ``extent`` (in
    ``extent_crs``): (0.5, 0.71) in EPSG:3857 from 45° to 60° of latitude, 0.3 in a CRS in feet. None when it cannot be
    measured."""
    try:
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        if extent_crs.authid() != "EPSG:4326":
            extent = QgsCoordinateTransform(extent_crs, wgs84, QgsProject.instance()).transformBoundingBox(extent)
        south, north = max(extent.yMinimum(), -MOST_NORTH), min(extent.yMaximum(), MOST_NORTH)
        latitudes = {south + (north - south) * step / 4 for step in range(5)} | ({0.0} if south < 0 < north else set())
        longitudes = {extent.xMinimum() + extent.width() * step / 4 for step in range(5)}
        drawn = []
        for longitude in longitudes:
            for latitude in latitudes:
                factors = crs.factors(QgsPoint(longitude, latitude))
                if not factors.isValid():
                    return None
                drawn += [factors.meridionalScale(), factors.parallelScale()]
        if not all(0 < scale < math.inf for scale in drawn):
            return None
        unit = QgsUnitTypes.fromUnitToUnitFactor(crs.mapUnits(), QgsUnitTypes.DistanceUnit.DistanceMeters)
        return unit / max(drawn), unit / min(drawn)
    except Exception as e:  # nosec B110 - a CRS PROJ does not measure, an extent out of its reach
        logger.debug(f"The distances of {crs.authid()} were not measured: {e}")
        return None


def _furthest_from_one(ground: Tuple[float, float]) -> float:
    return max(abs(metres - 1) for metres in ground)


APPROXIMATE = 0.02  # of a distance: in the UTM zone of a layer narrower than ``WIDEST_ZONED``, 0.012 at most


def approximate_ground(crs: QgsCoordinateReferenceSystem, extent, extent_crs) -> Optional[Tuple[float, float]]:
    """``ground_metres`` where a distance drawn in ``crs`` is worth saying approximate; None where it is right, or not
    known."""
    ground = ground_metres(crs, extent, extent_crs)
    return ground if ground is not None and _furthest_from_one(ground) > APPROXIMATE else None


def _wider_than_a_zone(extent, crs) -> bool:
    """Whether ``extent``, in ``crs``, spans more longitudes than one UTM zone holds well. False when unknown."""
    try:
        if not is_geographic_crs(crs) or crs.authid() != "EPSG:4326":
            wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
            extent = QgsCoordinateTransform(crs, wgs84, QgsProject.instance()).transformBoundingBox(extent)
        return extent.width() > WIDEST_ZONED
    except Exception:  # nosec B110 - an extent that cannot be read in degrees: the middle decides, as before
        return False


def get_layer_crs_info(layer) -> dict:
    """
    Get CRS information for a layer.

    Args:
        layer: QgsVectorLayer or QgsRasterLayer

    Returns:
        dict: CRS info with keys: authid, is_geographic, is_metric, units
    """
    try:
        crs = layer.crs()
        return {
            'authid': crs.authid(),
            'is_geographic': is_geographic_crs(crs),
            'is_metric': is_metric_crs(crs),
            'units': get_crs_units(crs),
            'description': crs.description()
        }
    except Exception:
        return {
            'authid': 'unknown',
            'is_geographic': False,
            'is_metric': False,
            'units': 'unknown',
            'description': 'Invalid CRS'
        }


class CRSTransformer:
    """
    Utility class for CRS transformations.

    Caches transforms for efficiency when processing many features.
    """

    def __init__(
        self,
        source_crs: QgsCoordinateReferenceSystem,
        dest_crs: QgsCoordinateReferenceSystem,
        project: Optional[QgsProject] = None
    ):
        """
        Initialize transformer.

        Args:
            source_crs: Source coordinate reference system
            dest_crs: Destination coordinate reference system
            project: QGIS project for transformation context
        """
        self.source_crs = source_crs
        self.dest_crs = dest_crs
        self.project = project or QgsProject.instance()

        self._forward_transform = QgsCoordinateTransform(
            source_crs, dest_crs, self.project
        )
        self._reverse_transform = QgsCoordinateTransform(
            dest_crs, source_crs, self.project
        )

    def transform(self, geometry: QgsGeometry) -> Optional[QgsGeometry]:
        """
        Transform geometry from source to destination CRS.

        Args:
            geometry: Geometry to transform

        Returns:
            QgsGeometry or None if transformation fails
        """
        if geometry is None or geometry.isEmpty():
            return None

        try:
            result = QgsGeometry(geometry)
            result.transform(self._forward_transform)
            return result
        except Exception as e:
            logger.error(f"CRS transformation failed: {e}")
            return None

    def transform_back(self, geometry: QgsGeometry) -> Optional[QgsGeometry]:
        """
        Transform geometry from destination back to source CRS.

        Args:
            geometry: Geometry to transform back

        Returns:
            QgsGeometry or None if transformation fails
        """
        if geometry is None or geometry.isEmpty():
            return None

        try:
            result = QgsGeometry(geometry)
            result.transform(self._reverse_transform)
            return result
        except Exception as e:
            logger.error(f"Reverse CRS transformation failed: {e}")
            return None


def create_metric_buffer(
    geometry: QgsGeometry,
    distance_meters: float,
    source_crs: QgsCoordinateReferenceSystem,
    segments: int = 8
) -> Optional[QgsGeometry]:
    """
    Create buffer with metric distance, auto-handling CRS.

    Args:
        geometry: Geometry to buffer
        distance_meters: Buffer distance in meters
        source_crs: CRS of the geometry
        segments: Number of segments for round corners

    Returns:
        QgsGeometry buffer in original CRS or None
    """
    if geometry is None or geometry.isEmpty():
        return None

    try:
        if is_metric_crs(source_crs):
            # Already metric, buffer directly
            return geometry.buffer(distance_meters, segments)

        # Need to transform to metric CRS
        metric_crs = get_optimal_metric_crs(geometry, source_crs)
        transformer = CRSTransformer(source_crs, metric_crs)

        # Transform -> buffer -> transform back
        projected = transformer.transform(geometry)
        if projected is None:
            return None

        buffered = projected.buffer(distance_meters, segments)
        if buffered is None or buffered.isEmpty():
            return None

        return transformer.transform_back(buffered)

    except Exception as e:
        logger.error(f"create_metric_buffer failed: {e}")
        return None


__all__ = [
    'DEFAULT_METRIC_CRS',
    'is_geographic_crs',
    'is_metric_crs',
    'get_crs_units',
    'get_optimal_metric_crs',
    'get_layer_crs_info',
    'CRSTransformer',
    'create_metric_buffer',
]
