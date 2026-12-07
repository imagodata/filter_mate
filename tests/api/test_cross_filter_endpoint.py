# -*- coding: utf-8 -*-
"""FilterMate 5 — POST /filters/cross and layer kinds in GET /layers."""
from __future__ import annotations

import pytest

from filtermate_api.accessors import LayerSummary


@pytest.fixture
def mixed_layers() -> list[LayerSummary]:
    return [
        LayerSummary(layer_id="V1", name="batiment", provider_type="ogr", feature_count=134,
                     geometry_type="MultiPolygon", crs_authid="EPSG:2154"),
        LayerSummary(layer_id="R1", name="mnt", provider_type="gdal", geometry_type="Raster",
                     crs_authid="EPSG:2154", layer_kind="raster"),
        LayerSummary(layer_id="P1", name="lhd", provider_type="copc", feature_count=25111931,
                     geometry_type="PointCloud", crs_authid="EPSG:2154", layer_kind="point_cloud"),
    ]


class TestLayerKinds:
    def test_layers_carry_their_kind(self, client_factory, mixed_layers):
        body = client_factory(layers=mixed_layers).get("/layers").json()
        assert {item["name"]: item["layer_kind"] for item in body} == {
            "batiment": "vector", "mnt": "raster", "lhd": "point_cloud"}

    def test_kind_defaults_to_vector(self):
        assert LayerSummary(layer_id="x", name="x", provider_type="ogr").layer_kind == "vector"


class TestCrossFilter:
    def test_centroid_targets_are_supported_without_changing_other_layers(self, client_factory, mixed_layers):
        client = client_factory(layers=mixed_layers + [LayerSummary("V2", "cables", "ogr")])
        response = client.post("/filters/cross", json={
            "source_layer": "batiment", "target_layers": ["cables"], "centroid_targets": ["cables"]})
        assert response.status_code == 200 and response.json()["filtered"] == ["cables"]
        active = {item["name"]: item["has_active_filter"] for item in client.get("/layers").json()}
        assert active["cables"] and not active["batiment"] and not active["mnt"]

    def test_a_centroid_target_outside_the_targets_is_refused_without_filtering(self, client_factory, mixed_layers):
        client = client_factory(layers=mixed_layers + [LayerSummary("V2", "cables", "ogr")])
        response = client.post("/filters/cross", json={
            "source_layer": "batiment", "target_layers": ["cables"], "centroid_targets": ["mnt"]})
        assert response.status_code == 400 and "centroid target not among" in response.json()["detail"]
        assert not any(item["has_active_filter"] for item in client.get("/layers").json())

    @pytest.mark.parametrize("centroids", [["mnt"] * 51, "mnt", [""]])
    def test_centroid_references_are_a_bounded_list(self, client_factory, mixed_layers, centroids):
        response = client_factory(layers=mixed_layers).post("/filters/cross", json={
            "source_layer": "batiment", "target_layers": ["mnt"], "centroid_targets": centroids})
        assert response.status_code == 422

    def test_filters_raster_and_point_cloud_targets(self, client_factory, mixed_layers):
        client = client_factory(layers=mixed_layers)
        response = client.post("/filters/cross", json={
            "source_layer": "batiment", "target_layers": ["mnt", "lhd"],
            "predicates": ["Intersect"], "buffer": 2.0})
        assert response.status_code == 200
        body = response.json()
        assert body["filtered"] == ["mnt", "lhd"]
        assert body["failed"] == {}
        layers = {item["name"]: item for item in client.get("/layers").json()}
        assert layers["mnt"]["has_active_filter"] is True

    def test_unknown_targets_are_reported(self, client_factory, mixed_layers):
        response = client_factory(layers=mixed_layers).post("/filters/cross", json={
            "source_layer": "batiment", "target_layers": ["mnt", "ghost"]})
        assert response.status_code == 200
        assert response.json()["failed"] == {"ghost": "layer not found"}

    def test_unknown_source_is_404(self, client_factory, mixed_layers):
        response = client_factory(layers=mixed_layers).post(
            "/filters/cross", json={"source_layer": "ghost", "target_layers": ["lhd"]})
        assert response.status_code == 404
        assert response.json()["detail"] == "Source layer not found"

    def test_raster_source_needs_a_selection(self, client_factory, mixed_layers):
        response = client_factory(layers=mixed_layers).post(
            "/filters/cross", json={"source_layer": "mnt", "target_layers": ["lhd"]})
        assert response.status_code == 400
        # The reason is given (audit 2026-10): the client can fix its request.
        assert response.json()["detail"] == "Cross filter failed: a raster source needs a pixel selection"

    def test_raster_source_with_a_range(self, client_factory, mixed_layers):
        client = client_factory(layers=mixed_layers)
        response = client.post("/filters/cross", json={
            "source_layer": "mnt", "target_layers": ["batiment", "lhd"], "coverage_min": 50,
            "raster_selection": {"band": 1, "mode": "range", "minimum": 1240, "maximum": 1270},
            "filter_source": True})
        assert response.status_code == 200
        assert response.json()["filtered"] == ["batiment", "lhd"]
        assert {item["name"]: item["has_active_filter"] for item in client.get("/layers").json()}["mnt"] is True

    def test_raster_source_with_segments(self, client_factory, mixed_layers):
        """2026-11-10: the objects drawn with SAM in the dock are a selection of the API too."""
        response = client_factory(layers=mixed_layers).post("/filters/cross", json={
            "source_layer": "mnt", "target_layers": ["batiment"],
            "raster_selection": {"segments": ["POLYGON((0 0,10 0,10 10,0 10,0 0))"]}})
        assert response.status_code == 200
        assert response.json()["filtered"] == ["batiment"]

    @pytest.mark.parametrize("selection", [
        {"segments": ["POINT(0 0)"]},
        {"segments": ["POLYGON((0 0,1 0,1 1,0 0))"], "minimum": 1},
    ])
    def test_invalid_segments_are_refused(self, client_factory, mixed_layers, selection):
        response = client_factory(layers=mixed_layers).post("/filters/cross", json={
            "source_layer": "mnt", "target_layers": ["batiment"], "raster_selection": selection})
        assert response.status_code in (400, 422)

    def test_raster_source_with_a_slope_range(self, client_factory, mixed_layers):
        response = client_factory(layers=mixed_layers).post("/filters/cross", json={
            "source_layer": "mnt", "target_layers": ["batiment"],
            "raster_selection": {"band": 1, "mode": "range", "maximum": 15, "derivative": "slope_percent"}})
        assert response.status_code == 200

    def test_bbox_is_a_predicate_of_the_catalog(self, client_factory, mixed_layers):
        from filtermate_core.domain.filter_options import PREDICATE_LABELS
        client = client_factory(layers=mixed_layers + [LayerSummary("V2", "cables", "ogr")])
        for predicates in (["BBOX"], list(PREDICATE_LABELS)):
            response = client.post("/filters/cross", json={
                "source_layer": "batiment", "target_layers": ["cables"], "predicates": predicates})
            assert response.status_code == 200 and response.json()["filtered"] == ["cables"], predicates
        described = client.get("/openapi.json").json()["components"]["schemas"]["CrossFilterRequestBody"]
        assert described["properties"]["predicates"]["description"] == "Any of " + ", ".join(PREDICATE_LABELS)

    def test_point_cloud_source_with_criteria(self, client_factory, mixed_layers):
        response = client_factory(layers=mixed_layers).post("/filters/cross", json={
            "source_layer": "lhd", "target_layers": ["batiment", "lhd"], "predicates": ["Disjoint"],
            "point_cloud_criteria": {"classes": [6]}})
        assert response.status_code == 200
        assert response.json()["filtered"] == ["batiment"]

    @pytest.mark.parametrize("payload", [
        {"source_layer": "batiment", "target_layers": []},
        {"source_layer": "batiment", "target_layers": ["mnt"], "predicates": ["Nearby"]},
        {"source_layer": "batiment", "target_layers": ["mnt"], "operator": "XOR"},
        {"source_layer": "batiment", "target_layers": ["mnt"], "coverage_min": 150},
        {"source_layer": "mnt", "target_layers": ["lhd"], "raster_selection": {"mode": "range"}},
        {"source_layer": "mnt", "target_layers": ["lhd"], "raster_selection": {"minimum": 5, "maximum": 1}},
        {"source_layer": "mnt", "target_layers": ["lhd"], "raster_selection": {"mode": "classes"}},
        {"source_layer": "mnt", "target_layers": ["lhd"], "raster_selection": {"mode": "slope", "minimum": 1}},
        {"source_layer": "mnt", "target_layers": ["lhd"], "raster_selection": {"minimum": 1, "colour": "red"}},
        {"source_layer": "mnt", "target_layers": ["lhd"], "raster_selection": {"maximum": 15, "derivative": "curvature"}},
        {"source_layer": "mnt", "target_layers": ["lhd"],
         "raster_selection": {"mode": "classes", "classes": [1], "derivative": "slope_degrees"}},
        {"source_layer": "lhd", "target_layers": ["mnt"], "point_cloud_criteria": {"classes": [300]}},
        {"source_layer": "lhd", "target_layers": ["mnt"], "point_cloud_criteria": {"return_number": 0}},
    ])
    def test_invalid_payloads_are_422(self, client_factory, mixed_layers, payload):
        assert client_factory(layers=mixed_layers).post("/filters/cross", json=payload).status_code == 422
