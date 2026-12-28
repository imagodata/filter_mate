# -*- coding: utf-8 -*-
"""Where a distance around the features of a source layer is drawn (core/geometry/crs_utils.metric_crs_for).

One rule for the filter task (``configure_metric_crs``) and for the numbers said before Filter: on 18/12/2026, the
numbers drew 150 m in EPSG:3857 (121 m at La Valette) where the GeoPackage filter drew them in the UTM zone, and said
« Aménités 105 → 73 » of a layer Filter left at 105.
"""
import math
import types
from unittest.mock import MagicMock

import pytest

from core.geometry import crs_utils

pytestmark = pytest.mark.unit


@pytest.fixture
def world(monkeypatch):
    found = MagicMock(name="the UTM zone")
    optimal = MagicMock(return_value=found)
    geometry = MagicMock(name="QgsGeometry")
    monkeypatch.setattr(crs_utils, "get_optimal_metric_crs", optimal)
    monkeypatch.setattr(crs_utils, "QgsGeometry", geometry)
    monkeypatch.setattr(crs_utils, "_wider_than_a_zone", lambda _extent, _crs: False)

    def crs(geographic, metric):
        monkeypatch.setattr(crs_utils, "is_geographic_crs", lambda _crs: geographic)
        monkeypatch.setattr(crs_utils, "is_metric_crs", lambda _crs: metric)
        return MagicMock(name="crs")
    return crs, optimal, geometry, found


def test_a_crs_in_metres_keeps_the_distance(world):
    crs, optimal, _geometry, _found = world
    assert crs_utils.metric_crs_for(crs(False, True), MagicMock()) is None
    optimal.assert_not_called()


@pytest.mark.parametrize("geographic, metric", [(True, False), (False, False)], ids=["degrees", "feet"])
def test_otherwise_the_zone_of_the_middle_of_the_layer(world, geographic, metric):
    crs, optimal, geometry, found = world
    source_crs, layer = crs(geographic, metric), MagicMock()
    assert crs_utils.metric_crs_for(source_crs, layer) is found
    geometry.fromRect.assert_called_once_with(layer.extent.return_value)
    optimal.assert_called_once_with(geometry=geometry.fromRect.return_value, source_crs=source_crs)


def test_without_a_layer_the_default(world):
    crs, optimal, _geometry, found = world
    source_crs = crs(True, False)
    assert crs_utils.metric_crs_for(source_crs) is found
    optimal.assert_called_once_with(geometry=None, source_crs=source_crs)


def test_what_is_chosen_changes_nothing_in_a_layer_as_wide_as_a_zone(world):
    """2026-12-27: the features chosen and the distance count for a wider layer only."""
    crs, optimal, geometry, found = world
    source_crs, layer = crs(True, False), MagicMock()
    assert crs_utils.metric_crs_for(source_crs, layer, [MagicMock()], 150.0) is found
    optimal.assert_called_once_with(geometry=geometry.fromRect.return_value, source_crs=source_crs)


MERCATOR, ZONE = (0.5, 0.71), (0.9996, 1.004)  # the metres on the ground of 1 m drawn, from 45° to 60°


@pytest.fixture
def wide(world, monkeypatch):
    """A layer wider than a zone; ``grounds``: what 1 m drawn is on the ground, by CRS; ``edge``: the longest one chosen."""
    crs, optimal, geometry, zone = world
    mercator = MagicMock(name="EPSG:3857")
    made = MagicMock(return_value=mercator)
    state = types.SimpleNamespace(crs=crs(True, False), layer=MagicMock(), mercator=mercator, zone=zone, made=made,
                                  optimal=optimal, geometry=geometry, edge=0.01, extents=[], limits=[],
                                  grounds={id(mercator): MERCATOR, id(zone): ZONE})
    monkeypatch.setattr(crs_utils, "QgsCoordinateReferenceSystem", made)
    monkeypatch.setattr(crs_utils, "_wider_than_a_zone", lambda _extent, _crs: True)
    monkeypatch.setattr(crs_utils, "_has_points", lambda layer: layer is state.points)
    monkeypatch.setattr(crs_utils, "extent_of", lambda _shapes: MagicMock(name="around them"))
    monkeypatch.setattr(crs_utils, "ground_metres",
                        lambda found, extent, _crs: state.extents.append(extent) or state.grounds[id(found)])
    monkeypatch.setattr(crs_utils, "_has_an_edge_over",
                        lambda _shape, longest: state.limits.append(longest) or state.edge > longest)
    state.points = MagicMock(name="a layer of points")
    return state


def test_in_a_wide_layer_the_zone_of_what_is_chosen(wide):
    """100 m were 71 m at 45° and 50 m at 60°: drawn in EPSG:3857, whatever was chosen."""
    assert crs_utils.metric_crs_for(wide.crs, wide.layer, [MagicMock()], 100.0) is wide.zone
    around = wide.extents[0]
    wide.geometry.fromPointXY.assert_called_once_with(around.center.return_value)  # not the middle of the layer
    wide.optimal.assert_called_once_with(geometry=wide.geometry.fromPointXY.return_value, source_crs=wide.crs)


def test_without_a_distance_a_wide_layer_stays_in_web_mercator(wide):
    """Nothing is drawn: the shapes keep the edges they have in degrees, straight along the parallels."""
    assert crs_utils.metric_crs_for(wide.crs, wide.layer, [MagicMock()]) is wide.mercator
    wide.made.assert_called_once_with(crs_utils.DEFAULT_METRIC_CRS)
    wide.optimal.assert_not_called()


def test_a_long_edge_stays_in_web_mercator(wide):
    """The 49th parallel between Canada and the USA, an edge of 28°, would bend by 95 km for a distance 50 m closer."""
    wide.edge = 28.0
    assert crs_utils.metric_crs_for(wide.crs, wide.layer, [MagicMock()], 100.0) is wide.mercator


@pytest.mark.parametrize("distance, longest", [(1.0, 0.045), (100.0, 0.452), (-100.0, 0.452), (10000.0, 4.52)])
def test_an_edge_may_be_as_long_as_the_distance_gains(wide, distance, longest):
    """An edge of e radians moves by less than R·e²/8: compared with the metres the zone gives back to the distance."""
    crs_utils.metric_crs_for(wide.crs, wide.layer, [MagicMock()], distance)
    assert wide.limits == [pytest.approx(longest, abs=0.005 * max(1, longest))]
    gained = abs(distance) * 0.4960  # 0.5 of the distance lost in EPSG:3857, 0.004 in the zone
    assert crs_utils.EARTH_RADIUS * math.radians(wide.limits[0]) ** 2 / 8 == pytest.approx(gained)


def test_a_layer_in_feet_bends_in_both(wide, monkeypatch):
    monkeypatch.setattr(crs_utils, "is_geographic_crs", lambda _crs: False)
    wide.edge = 90000.0
    assert crs_utils.metric_crs_for(wide.crs, wide.layer, [MagicMock()], 100.0) is wide.zone and wide.limits == []


def test_a_zone_that_is_not_closer_is_not_taken(wide):
    wide.grounds[id(wide.zone)] = (0.3, 1.0)  # what is chosen spans the Earth
    assert crs_utils.metric_crs_for(wide.crs, wide.layer, [MagicMock()], 100.0) is wide.mercator


def test_near_the_equator_the_zone_is_not_worth_it(wide):
    """1 % closer: no edge is short enough for that, and QGIS would add a vertex every few metres to answer so."""
    wide.grounds[id(wide.mercator)] = (0.985, 1.0)
    assert crs_utils.metric_crs_for(wide.crs, wide.layer, [MagicMock()], 0.001) is wide.mercator and wide.limits == []


@pytest.mark.parametrize("unknown", ["zone", "mercator"])
def test_a_scale_that_cannot_be_measured_changes_nothing(wide, unknown):
    wide.grounds[id(getattr(wide, unknown))] = None
    assert crs_utils.metric_crs_for(wide.crs, wide.layer, [MagicMock()], 100.0) is wide.mercator


def test_all_the_features_of_a_wide_layer(wide):
    """Its edges are not read: its points alone go to the zone of its middle."""
    assert crs_utils.metric_crs_for(wide.crs, wide.layer, None, 100.0) is wide.mercator
    wide.optimal.assert_not_called()
    assert crs_utils.metric_crs_for(wide.crs, wide.points, None, 100.0) is wide.zone
    wide.geometry.fromPointXY.assert_called_once_with(wide.points.extent.return_value.center.return_value)


class _Factors:
    def __init__(self, scale, valid=True):
        self._scale, self._valid = scale, valid

    def isValid(self):  # noqa: N802 - QGIS name
        return self._valid

    def meridionalScale(self):  # noqa: N802 - QGIS name
        return self._scale

    parallelScale = meridionalScale


class _Extent:
    def __init__(self, west, south, east, north):
        self.xMinimum, self.yMinimum, self.yMaximum = (lambda: west), (lambda: south), (lambda: north)
        self.width = lambda: east - west


def _measured(monkeypatch, extent, factors=lambda _x, y: _Factors(1 / math.cos(math.radians(y))), unit=1.0):
    asked = []
    monkeypatch.setattr(crs_utils, "QgsPoint", lambda x, y: asked.append((x, y)) or (x, y))
    monkeypatch.setattr(crs_utils, "QgsCoordinateReferenceSystem", MagicMock())
    monkeypatch.setattr(crs_utils, "QgsUnitTypes", types.SimpleNamespace(
        DistanceUnit=types.SimpleNamespace(DistanceMeters="m"), fromUnitToUnitFactor=lambda unit, _metres: unit))
    degrees, crs = MagicMock(), MagicMock()
    crs.mapUnits.return_value = unit
    degrees.authid.return_value = "EPSG:4326"
    crs.factors.side_effect = lambda point: factors(*point)
    return crs_utils.ground_metres(crs, _Extent(*extent), degrees), asked, crs, degrees


def test_what_a_metre_drawn_is_on_the_ground(monkeypatch):
    (least, most), _asked, crs, degrees = _measured(monkeypatch, (-10, 45, 30, 60))
    assert (round(least, 3), round(most, 3)) == (0.5, 0.707)
    assert crs_utils.approximate_ground(crs, _Extent(-10, 45, 30, 60), degrees) == (least, most)
    assert crs_utils.approximate_ground(crs, _Extent(-10, 0, 30, 10), degrees) is None  # 1.5 % at 10°: not said


def test_a_unit_that_is_not_the_metre_counts(monkeypatch):
    """2026-12-28: PROJ gives a scale without a unit. In a CRS in feet that is right, the distance of 1 drawn is a foot,
    and nothing was said of it."""
    (least, most), _asked, crs, degrees = _measured(monkeypatch, (0, 0, 1, 0), lambda _x, _y: _Factors(1.0), 0.3048)
    assert least == most == 0.3048 and crs_utils.approximate_ground(crs, _Extent(0, 0, 1, 0), degrees) == (0.3048, 0.3048)


class _Shape:
    """``corners``: of its rectangle, None for an empty geometry; ``dense``: how many vertices GEOS gives it, None
    when it refuses it."""

    def __init__(self, corners=(0, 0, 1, 1), vertices=5, dense=5):
        self.corners, self.vertices, self.dense = corners, vertices, dense

    def isNull(self):  # noqa: N802 - QGIS name
        return self.vertices is None

    def isEmpty(self):  # noqa: N802 - QGIS name
        return self.corners is None

    def boundingBox(self):  # noqa: N802 - QGIS name
        assert self.corners is not None, "that of an empty geometry is (0, 0, 0, 0)"
        return self.corners

    def densifyByDistance(self, _longest):  # noqa: N802 - QGIS name
        return _Shape(vertices=self.dense)

    def constGet(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(nCoordinates=lambda: self.vertices)


@pytest.mark.parametrize("shape, found", [
    (_Shape(dense=5), False), (_Shape(dense=9), True), (_Shape(dense=None), True), (_Shape(corners=None), False),
    (_Shape(vertices=None), False)], ids=["short", "long", "refused by GEOS", "empty", "null"])
def test_a_long_edge_is_one_that_gets_a_vertex(shape, found):
    """2026-12-28: a geometry that could not be read (null) was one of short edges, and went to the zone."""
    assert crs_utils._has_an_edge_over(shape, 0.5) is found


def test_the_extent_of_what_is_chosen_is_that_of_what_has_a_shape(monkeypatch):
    """2026-12-28: the rectangle of an empty geometry is at (0, 0), and the zone was the one of the Gulf of Guinea."""
    added = []
    monkeypatch.setattr(crs_utils, "QgsRectangle",
                        lambda: types.SimpleNamespace(combineExtentWith=added.append))
    crs_utils.extent_of([_Shape(corners=None), _Shape(corners=(2, 48, 3, 49)), _Shape(vertices=None)])
    assert added == [(2, 48, 3, 49)]


def test_the_equator_is_looked_at_and_the_poles_are_not(monkeypatch):
    (least, most), asked, *_rest = _measured(monkeypatch, (-180, -90, 180, 80))
    assert most == 1.0 and {y for _x, y in asked} >= {0.0, -85.0, 80.0}
    assert least == pytest.approx(math.cos(math.radians(85)))


@pytest.mark.parametrize("factors", [
    lambda _x, _y: _Factors(1.0, valid=False), lambda _x, _y: _Factors(float("inf")), lambda _x, _y: _Factors(0.0)],
    ids=["out of its reach", "infinite", "none"])
def test_a_crs_that_is_not_measured_says_nothing(monkeypatch, factors):
    found, _asked, crs, degrees = _measured(monkeypatch, (0, 0, 10, 10), factors)
    assert found is None and crs_utils.approximate_ground(crs, _Extent(0, 0, 10, 10), degrees) is None


@pytest.mark.parametrize("width, wide", [(0.02, False), (11.9, False), (12.5, True), (360.0, True)])
def test_wider_than_a_zone_in_degrees(monkeypatch, width, wide):
    monkeypatch.setattr(crs_utils, "is_geographic_crs", lambda _crs: True)
    crs, extent = MagicMock(), MagicMock()
    crs.authid.return_value = "EPSG:4326"
    extent.width.return_value = width
    assert crs_utils._wider_than_a_zone(extent, crs) is wide


def test_wider_than_a_zone_unknown_is_not(monkeypatch):
    monkeypatch.setattr(crs_utils, "is_geographic_crs", lambda _crs: True)
    crs, extent = MagicMock(), MagicMock()
    crs.authid.return_value = "EPSG:4326"
    extent.width.side_effect = RuntimeError("deleted")
    assert crs_utils._wider_than_a_zone(extent, crs) is False
