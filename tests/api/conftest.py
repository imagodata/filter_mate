# -*- coding: utf-8 -*-
"""Shared fixtures for the tests of the accessors of FilterMate and of the tools of the chat."""
from __future__ import annotations

import pytest

from filtermate_api.accessors import Favorite, LayerSummary
from tests.memory_accessor import InMemoryAccessor


class _NothingProtected:
    """A project where the user protected no layer from the agent."""

    def name_of(self, reference):
        return None

    def names(self):
        return []

    def favorite_layers(self, favorite_id):
        return []


@pytest.fixture(autouse=True)
def _no_protected_layers(monkeypatch):
    """The stand-in projects of these tests protect no layer: QGISFilterMateAccessor checks every change against the
    protected layers of the open project, which the mocks cannot answer (test_protected_layers.py checks it)."""
    from filtermate_api.accessors import qgis as qgis_accessor
    monkeypatch.setattr(qgis_accessor, "_project_protection", _NothingProtected)


@pytest.fixture
def sample_layers() -> list[LayerSummary]:
    return [
        LayerSummary(
            layer_id="L1",
            name="communes",
            provider_type="postgresql",
            feature_count=35000,
            geometry_type="MultiPolygon",
            crs_authid="EPSG:2154",
        ),
        LayerSummary(
            layer_id="L2",
            name="roads",
            provider_type="ogr",
            feature_count=12000,
            geometry_type="LineString",
            crs_authid="EPSG:2154",
        ),
    ]


@pytest.fixture
def sample_favorites() -> list[Favorite]:
    return [
        Favorite(
            favorite_id="fav-communes-large",
            name="Large communes",
            description="Communes >10k pop",
            layer_name="communes",
            expression='"population" > 10000',
        ),
        Favorite(
            favorite_id="fav-roads-major",
            name="Major roads",
            layer_name="roads",
            expression='"class" = \'major\'',
        ),
        # Intentionally has no layer_name — represents a malformed favorite
        # so the "not found" answer is exercised.
        Favorite(favorite_id="fav-orphan", name="Orphan"),
    ]


@pytest.fixture
def accessor(sample_layers, sample_favorites) -> InMemoryAccessor:
    return InMemoryAccessor(
        layers=list(sample_layers),
        favorites=list(sample_favorites),
    )
