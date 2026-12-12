"""Time public data acquisition separately from the two Agent release paths.

    docker run --rm -v "$PWD":/src:ro -e QT_QPA_PLATFORM=offscreen -e FM_DURABLE_DIR=/var/tmp \
        qgis/qgis:stable python3 /src/tests/qgis_headless/measure_agent_release_paths.py

The public sources are read over a small extent near Perrigny-lès-Dijon.
Pass --local to use a small in-memory reference project with no network calls.
Use --path service-area or --path territory to time one path independently.
Each analysis runs three times with the acquired layers already in the project.
The times exclude model calls and the time a user spends in the review dialog.
"""
import argparse
import json
import os
import sys
from collections import defaultdict
from time import perf_counter

from check_agent_processing import work  # initialise the test QGIS application and Processing registry
from osgeo import ogr
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,
                       QgsGeometry, QgsProject, QgsVectorLayer)

from filter_mate.adapters.agent import source_metadata
from filter_mate.adapters.agent.processing_trace import for_layer, report_payload
from filter_mate.adapters.qgis.coverage_layers import cache
from filter_mate.adapters.public_api.layouts import create_layout
from filter_mate.adapters.public_api.processing_proposals import prepare, reviewed, service_area
from filter_mate.adapters.public_api.processing_tools import run_algorithm
from filter_mate.adapters.public_api.project_control import add_service_layer
from filter_mate.core.agent.library_products import DDT_PERRIGNY
from filter_mate.ui.controllers.stream_copy_actions import StreamCopyActions

AREA = [4.9985, 47.238, 5.033, 47.269]
ROADS = "BDTOPO_V3:troncon_de_route"
BUILDINGS = "BDTOPO_V3:batiment"
BUILDING_ID = "cleabs"
ZONING = "ms:N_ZONE_REG_PPRN_20080007_S_021"
ZONING_ID = "67377699831ee9d824c40cbc"
ZONING_WFS = (
    "https://ogc.geo-ide.developpement-durable.gouv.fr/wxs?"
    "map=/opt/data/stack/mapfiles/1.4/org_37980/91d06519-a976-471d-919d-c4798682c342.internet.map"
)


def acquire(project, platform, typename, **kwargs):
    result = add_service_layer(platform, typename, area=AREA, **kwargs)
    layer = project.mapLayer(result["layer_id"])
    observed = result.get("vector_observation", {})
    assert layer.isValid() and result["mode"] == "copy" and observed.get("copy_complete") is True, result
    assert layer.featureCount() == observed.get("copied_count"), result
    return layer, observed


def acquired(label, read, *args, **kwargs):
    start = perf_counter()
    try:
        layer, observation = read(*args, **kwargs)
    except (AssertionError, ValueError, RuntimeError) as exc:
        print(json.dumps({"phase": "acquisition", "source": label, "seconds": perf_counter() - start,
                          "status": "failed", "error": str(exc)}), flush=True)
        return None
    print(json.dumps({"phase": "acquisition", "source": label, "seconds": perf_counter() - start,
                      "features": layer.featureCount(), "observation": observation}), flush=True)
    return layer


def analysed(project, plan):
    verified = reviewed(plan)
    result = run_algorithm(verified["algorithm_id"], verified["parameters"], record_trace=True)
    output = project.mapLayer(result["layers"][0]["layer_id"])
    report = report_payload(for_layer(output))
    assert report["status"] == "succeeded"
    return output, report


def measure_service_area(project, roads):
    longest = max((feature.geometry() for feature in roads.getFeatures()), key=lambda geometry: geometry.length())
    point = longest.interpolate(longest.length() / 2).asPoint()
    origin = {"x": point.x(), "y": point.y(), "crs": roads.crs().authid()}
    for attempt in range(1, 4):
        start = perf_counter()
        plan = service_area(roads.id(), origin, 10, 4.5, 25)
        output, report = analysed(project, plan)
        elapsed = perf_counter() - start
        assert output.featureCount() > 0 and any(row["id"] == ROADS for row in report["sources"])
        print(json.dumps({"phase": "analysis", "path": "service_area", "attempt": attempt, "seconds": elapsed,
                          "features": output.featureCount()}), flush=True)
        project.removeMapLayer(output.id())


def reference_areas(buildings, zoning, project):
    """Intersect each building and zoning pair via OGR, independently of Processing."""
    to_input = QgsCoordinateTransform(zoning.crs(), buildings.crs(), project)
    to_metres = QgsCoordinateTransform(buildings.crs(), QgsCoordinateReferenceSystem("EPSG:2154"), project)
    zones = []
    for feature in zoning.getFeatures():
        geometry = feature.geometry()
        geometry.transform(to_input)
        zones.append(ogr.CreateGeometryFromWkb(bytes(geometry.asWkb())))
    areas = defaultdict(float)
    for feature in buildings.getFeatures():
        geometry = ogr.CreateGeometryFromWkb(bytes(feature.geometry().asWkb()))
        for zone in zones:
            intersection = geometry.Intersection(zone)
            assert intersection is not None, f"OGR could not intersect building {feature[BUILDING_ID]}"
            if intersection.GetArea() > 0:
                projected = QgsGeometry()
                projected.fromWkb(intersection.ExportToWkb())
                projected.transform(to_metres)
                areas[feature[BUILDING_ID]] += projected.area()
    return areas


def measure_territory(project, buildings, zoning):
    layout_name = "Perrigny-lès-Dijon"
    attempts = []
    for attempt in range(1, 4):
        start = perf_counter()
        plan = prepare("native:intersection", {"INPUT": buildings.id(), "OVERLAY": zoning.id()}, layout_name=layout_name)
        output, report = analysed(project, plan)
        layout = create_layout(layout_name, layers=[output.id()], extent_layer=output.id())
        elapsed = perf_counter() - start
        assert output.featureCount() > 0 and "source_credits" in layout["items"]
        assert {BUILDINGS, ZONING_ID} <= {row["id"] for row in report["sources"]}
        assert output.crs() == buildings.crs()
        print(json.dumps({"phase": "analysis", "path": "territorial_study", "attempt": attempt, "seconds": elapsed,
                          "features": output.featureCount()}), flush=True)
        layouts = project.layoutManager()
        layouts.removeLayout(layouts.layoutByName(layout_name))
        attempts.append(project.takeMapLayer(output))

    expected = reference_areas(buildings, zoning, project)
    to_metres = QgsCoordinateTransform(buildings.crs(), QgsCoordinateReferenceSystem("EPSG:2154"), project)
    for attempt, output in enumerate(attempts, 1):
        observed = defaultdict(float)
        for feature in output.getFeatures():
            geometry = feature.geometry()
            geometry.transform(to_metres)
            observed[feature[BUILDING_ID]] += geometry.area()
        assert observed.keys() == expected.keys(), "Building identifiers differ from the pairwise OGR reference"
        error = max(abs(observed[key] - expected[key]) for key in expected)
        assert error <= 0.01, f"Maximum error per building: {error} m²"
        print(json.dumps({"phase": "reference", "path": "territorial_study", "attempt": attempt,
                          "building_ids": len(observed), "area_m2": sum(observed.values()),
                          "max_error_m2": error}), flush=True)


def local_inputs(project):
    def layer(kind, name, source, wkts):
        created = QgsVectorLayer(f"{kind}?crs=EPSG:2154&field={BUILDING_ID}:string", name, "memory")
        for index, wkt in enumerate(wkts):
            feature = QgsFeature(created.fields())
            feature[BUILDING_ID] = str(index)
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
            created.dataProvider().addFeatures([feature])
        created.updateExtents()
        source_metadata.keep(created, [{"id": source}])
        project.addMapLayer(created)
        return created

    return (
        layer("LineString", "Reference roads", ROADS, [
            "LINESTRING (700000 6600000, 700500 6600000)",
            "LINESTRING (700500 6600000, 701000 6600000)",
            "LINESTRING (700050 6600010, 700350 6600010)",
        ]),
        layer("Polygon", "Reference buildings", BUILDINGS, [
            "POLYGON ((0 0,10 0,10 10,0 10,0 0))", "POLYGON ((20 0,30 0,30 10,20 10,20 0))",
        ]),
        layer("Polygon", "Reference zoning", ZONING_ID, ["POLYGON ((5 0,15 0,15 10,5 10,5 0))"]),
    )


def public_inputs(project, service, territory):
    cache.set_cache_root(str(work / "cache"))
    roads = acquired("IGN roads", acquire, project, "ign_wfs", ROADS) if service else None
    if not territory:
        return roads, None, None
    buildings = acquired("IGN buildings", acquire, project, "ign_wfs", BUILDINGS)
    source_metadata.remember("datagouv", ZONING_WFS, "wfs", [{
        "id": ZONING_ID, "title": "PPRN Perrigny-lès-Dijon", "publisher": "DDT Côte-d’Or", "page": DDT_PERRIGNY,
        "metadata": {"licence": "lov2", "updated": "2017-03-16"},
        "resources": [{"typename": ZONING, "format": "wfs"}],
    }])
    zoning = acquired("DDT zoning", acquire, project, ZONING_WFS, ZONING, extra_domains=ZONING_WFS + ":wfs")
    return roads, buildings, zoning


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="use prepared in-memory fixtures")
    parser.add_argument("--path", choices=("both", "service-area", "territory"), default="both")
    options = parser.parse_args()
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    project.setFileName(str(work / "release-metrics.qgz"))
    print(json.dumps({"qgis": Qgis.QGIS_VERSION, "area": None if options.local else AREA}), flush=True)
    service = options.path != "territory"
    territory = options.path != "service-area"
    actions = StreamCopyActions(None)
    actions.start()
    try:
        roads, buildings, zoning = (local_inputs(project) if options.local else public_inputs(project, service, territory))
        expected_provider = "memory" if options.local else "ogr"
        assert all(layer.providerType() == expected_provider for layer in (roads, buildings, zoning) if layer is not None)
        have_service = roads is not None
        have_territory = buildings is not None and zoning is not None
        if service and have_service:
            measure_service_area(project, roads)
        if territory and have_territory:
            measure_territory(project, buildings, zoning)
        return int((service and not have_service) or (territory and not have_territory))
    finally:
        project.clear()
        actions.stop()


if __name__ == "__main__":
    status = main()
    sys.stdout.flush()
    os._exit(status)
