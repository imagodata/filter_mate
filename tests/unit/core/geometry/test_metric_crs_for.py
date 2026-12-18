# -*- coding: utf-8 -*-
"""Where a distance around the features of a source layer is drawn (core/geometry/crs_utils.metric_crs_for).

One rule for the filter task (``configure_metric_crs``) and for the numbers said before Filter: on 18/12/2026, the
numbers drew 150 m in EPSG:3857 (121 m at La Valette) where the GeoPackage filter drew them in the UTM zone, and said
« Aménités 105 → 73 » of a layer Filter left at 105.
"""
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


def test_a_layer_of_a_continent_is_drawn_in_web_mercator(world, monkeypatch):
    crs, optimal, _geometry, _found = world
    made = MagicMock(name="QgsCoordinateReferenceSystem")
    monkeypatch.setattr(crs_utils, "QgsCoordinateReferenceSystem", made)
    monkeypatch.setattr(crs_utils, "_wider_than_a_zone", lambda _extent, _crs: True)
    assert crs_utils.metric_crs_for(crs(True, False), MagicMock()) is made.return_value
    made.assert_called_once_with(crs_utils.DEFAULT_METRIC_CRS)
    optimal.assert_not_called()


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
