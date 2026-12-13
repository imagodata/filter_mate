"""Time public data acquisition separately from the two Agent release paths.

    docker run --rm -v "$PWD":/src:ro -e QT_QPA_PLATFORM=offscreen -e FM_DURABLE_DIR=/var/tmp \
        qgis/qgis:stable python3 /src/tests/qgis_headless/measure_agent_release_paths.py

The public sources are read over a small extent near Perrigny-lès-Dijon.
Pass --local to use a small in-memory reference project with no network calls.
Use --path service-area or --path territory to time one path independently.
Each analysis runs three times with the acquired layers already in the project.
The analysis times exclude model calls and time in the review dialog. Pass --agent-model to measure the time until a
correct proposal appears in the Agent panel and the time until the panel allows opening its review. It uses Ollama on the
given --agent-url (default localhost), and keeps the project prepared for the duration of the request.
"""
import argparse
import json
import os
import sys
from collections import defaultdict
from time import perf_counter, sleep
from types import SimpleNamespace
from unittest.mock import patch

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


def service_origin(roads):
    longest = max((feature.geometry() for feature in roads.getFeatures()), key=lambda geometry: geometry.length())
    point = longest.interpolate(longest.length() / 2).asPoint()
    return {"x": point.x(), "y": point.y(), "crs": roads.crs().authid()}


def measure_service_area(project, roads):
    origin = service_origin(roads)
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


def panel_cases(roads, buildings, zoning):
    if roads is not None:
        origin = service_origin(roads)
        # Use the same literal as the QGIS map's Insert coordinates into Agent action.
        x, y = (f"{origin[key]:.12g}" for key in ("x", "y"))
        coordinates = f"{x},{y} [{origin['crs']}]"
        prompt = (f"/network-analysis Prépare la revue d’une desserte de 10 minutes à pied à 4,5 km/h sur la couche "
                  f"« {roads.name()} », départ {coordinates}, raccordement 25 m. La sortie doit être des tronçons. "
                  "Ouvre la proposition Processing et attends ma validation.")
        expected = service_area(roads.id(), dict(origin, x=float(x), y=float(y)), 10, 4.5, 25)
        yield "service_area", prompt, expected
    if buildings is not None and zoning is not None:
        name = "Carte des bâtiments exposés"
        prompt = (f"/workflows Prépare dans la même proposition Processing l’intersection de « {buildings.name()} » "
                  f"en entrée et « {zoning.name()} » en superposition, puis une mise en page nommée « {name} » "
                  "pour la couche produite par l’intersection. Ouvre la revue éditable et attends ma validation.")
        expected = prepare("native:intersection", {"INPUT": buildings.id(), "OVERLAY": zoning.id()}, layout_name=name)
        yield "territorial_study", prompt, expected


def matching_proposal(plan, expected):
    if plan.get("algorithm_id") != expected["algorithm_id"] or plan.get("layout_name") != expected["layout_name"]:
        return False
    if [(row["name"], row["geometry"]) for row in plan["outputs"]] != [
            (row["name"], row["geometry"]) for row in expected["outputs"]]:
        return False
    parameters = dict(plan["parameters"])
    correct = dict(expected["parameters"])
    if expected["algorithm_id"] == "native:serviceareafrompoint":
        if parameters.get("SPEED_FIELD"):
            return False
        # The request printed the coordinates with a finite precision. Compare the point in its actual CRS.
        def point(value):
            pair, crs = value.split("[")
            return tuple(round(float(part), 7) for part in pair.split(",")), crs.rstrip("]")

        try:
            if point(parameters.pop("START_POINT")) != point(correct.pop("START_POINT")):
                return False
        except (AttributeError, KeyError, ValueError):
            return False
    return all(parameters.get(key) == value for key, value in correct.items())


def measure_panel(project, model, base_url, cases):
    from qgis.core import QgsApplication
    from qgis.PyQt.QtWidgets import QToolBox
    from filter_mate.adapters.agent.settings import AgentSettings, save_settings, target_of
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.ui.controllers import agent_processing
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController

    if not cases:
        return False
    save_settings(AgentSettings(preset="ollama", model=model, base_url=base_url,
                                consent=True, consent_target=target_of("ollama", base_url)))
    host = QToolBox()
    api = FilterMatePublicAPI(None)
    chat = AgentChatController(lambda page: host.addItem(page, "AGENT"), SimpleNamespace(get_public_api=lambda: api),
                               host, ask_user=lambda *_: False)
    host.show()
    chat.panel.set_mode("propose")
    chat._on_posture_changed("propose")
    show_proposal = agent_processing._show_proposal
    tool_end = chat.on_tool_end
    complete = True
    try:
        for label, prompt, expected in cases:
            for attempt in range(1, 4):
                chat.new_conversation()
                initial = set(project.mapLayers())
                initial_layouts = set(layout.name() for layout in project.layoutManager().layouts())
                proposals = []
                calls = []

                def capture(controller, plan):
                    show_proposal(controller, plan)
                    proposals.append((perf_counter() - started, plan))

                def capture_tool(call, result):
                    calls.append({"name": call.name, "error": result.is_error})
                    tool_end(call, result)

                started = perf_counter()
                with patch.object(agent_processing, "_show_proposal", side_effect=capture), \
                        patch.object(chat, "on_tool_end", side_effect=capture_tool):
                    chat.panel.input.setText(prompt)
                    chat.panel.input.returnPressed.emit()
                    while chat.panel._working and perf_counter() - started < 45:
                        QgsApplication.processEvents()
                        sleep(0.02)
                    timed_out = chat.panel._working
                    if timed_out:
                        chat._on_stop()
                        stopping = perf_counter()
                        while chat.panel._working and perf_counter() - stopping < 5:
                            QgsApplication.processEvents()
                            sleep(0.02)
                elapsed = perf_counter() - started
                match = next((seconds for seconds, plan in proposals if matching_proposal(plan, expected)), None)
                ready = elapsed if match is not None and not timed_out and not chat.chat_busy() else None
                unchanged = initial == set(project.mapLayers()) and initial_layouts == {
                    layout.name() for layout in project.layoutManager().layouts()}
                complete &= ready is not None and unchanged
                print(json.dumps({"phase": "agent_panel", "path": label, "attempt": attempt, "model": model,
                                  "proposal_seconds": match, "ready_seconds": ready, "total_seconds": elapsed,
                                  "unchanged": unchanged,
                                  "tools": calls, "timed_out": timed_out,
                                  "proposals": [{"algorithm": plan.get("algorithm_id"), "layout": plan.get("layout_name"),
                                                 "parameters": plan.get("parameters")} for _, plan in proposals]}), flush=True)
                if chat.panel._working:
                    return False
        return complete
    finally:
        chat.shutdown()
        host.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="use prepared in-memory fixtures")
    parser.add_argument("--path", choices=("both", "service-area", "territory"), default="both")
    parser.add_argument("--agent-model", help="measure the real panel with this Ollama model")
    parser.add_argument("--agent-url", default="http://127.0.0.1:11434", help="Ollama address for panel measurement")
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
        available = (not service or have_service) and (not territory or have_territory)
        if options.agent_model:
            cases = list(panel_cases(roads if service else None, buildings if territory else None, zoning))
            available = measure_panel(project, options.agent_model, options.agent_url, cases) and available
        return int(not available)
    finally:
        project.clear()
        actions.stop()


if __name__ == "__main__":
    status = main()
    sys.stdout.flush()
    os._exit(status)
