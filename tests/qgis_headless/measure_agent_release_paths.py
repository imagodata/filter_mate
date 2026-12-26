"""Time public data acquisition separately from the two Agent release paths.

    docker run --rm -v "$PWD":/src:ro -e QT_QPA_PLATFORM=offscreen -e FM_DURABLE_DIR=/var/tmp \
        qgis/qgis:stable python3 /src/tests/qgis_headless/measure_agent_release_paths.py

The public sources are read over a small extent near Perrigny-lès-Dijon.
Pass --local to use a small in-memory reference project with no network calls.
Use --path service-area or --path territory to time one path independently.
Each analysis runs three times with the acquired layers already in the project.
The analysis times exclude model calls and time in the review dialog. Pass --agent-model to measure the time until a
correct proposal appears in the Agent panel and the time until the panel allows opening its review. It uses FilterMate
Cloud (or the service of --agent-url), with the access token of an account in FM_CLOUD_TOKEN: the units of that account are
spent, and the token is not renewed (measure one --path at a time). The project stays prepared during the request.
Pass --apply-reviewed to open the matching card, accept its review, verify the project outputs and undo that run.
This measures time from the request to a verified result with automated review and step confirmations on the test project.
"""
import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path
from time import perf_counter, sleep
from types import SimpleNamespace
from unittest.mock import patch

import cloud_fixture
from check_agent_processing import app, work  # initialise the test QGIS application and Processing registry
from osgeo import ogr
from qgis.PyQt.QtCore import QTranslator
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


def checked_areas(output, expected, project):
    observed = defaultdict(float)
    to_metres = QgsCoordinateTransform(output.crs(), QgsCoordinateReferenceSystem("EPSG:2154"), project)
    for feature in output.getFeatures():
        geometry = feature.geometry()
        geometry.transform(to_metres)
        observed[feature[BUILDING_ID]] += geometry.area()
    assert observed and observed.keys() == expected.keys(), "Building identifiers differ from the pairwise OGR reference"
    error = max(abs(observed[key] - expected[key]) for key in expected)
    assert error <= 0.01, f"Maximum error per building: {error} m²"
    return {"building_ids": len(observed), "area_m2": sum(observed.values()), "max_error_m2": error}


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
    for attempt, output in enumerate(attempts, 1):
        print(json.dumps({"phase": "reference", "path": "territorial_study", "attempt": attempt,
                          **checked_areas(output, expected, project)}), flush=True)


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


def panel_cases(roads, buildings, zoning, language):
    if roads is not None:
        origin = service_origin(roads)
        # Use the same literal as the QGIS map's Insert coordinates into Agent action.
        x, y = (f"{origin[key]:.12g}" for key in ("x", "y"))
        coordinates = f"{x},{y} [{origin['crs']}]"
        if language == "en":
            prompt = (f'/network-analysis Prepare a reviewed ten-minute walking service area at 4.5 km/h on '
                      f'"{roads.name()}", starting at {coordinates}, with a 25 m snap tolerance. '
                      "Use a line output. Open the Processing proposal and wait for approval.")
        else:
            prompt = (f"/network-analysis Prépare la revue d’une desserte de 10 minutes à pied à 4,5 km/h sur la couche "
                      f"« {roads.name()} », départ {coordinates}, raccordement 25 m. La sortie doit être des tronçons. "
                      "Ouvre la proposition Processing et attends ma validation.")
        expected = service_area(roads.id(), dict(origin, x=float(x), y=float(y)), 10, 4.5, 25)
        yield "service_area", prompt, expected
    if buildings is not None and zoning is not None:
        if language == "en":
            name = "Map of exposed buildings"
            prompt = (f'/workflows Prepare one Processing proposal with an intersection using "{buildings.name()}" '
                      f'as input and "{zoning.name()}" as overlay, followed by a print layout named "{name}" '
                      "of the resulting layer. Open the editable review and wait for approval.")
        else:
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


def check_panel_output(project, plan, new_layers, new_layouts, areas):
    from qgis.core import QgsLayoutItemMap

    assert new_layers, "The reviewed proposal did not create an output layer"
    records = {layer_id: for_layer(project.mapLayer(layer_id)) for layer_id in new_layers}
    assert all(record and record["algorithm_id"] == plan["algorithm_id"] and record["status"] == "succeeded"
               for record in records.values()), "An output is missing its successful Processing run"
    record = next(iter(records.values()))
    assert all(row["run_id"] == record["run_id"] for row in records.values()), "The outputs came from different runs"
    report = report_payload(record)
    sources = {row["id"] for row in report.get("sources", ())}
    if not plan["layout_name"]:
        assert not new_layouts and ROADS in sources, "The service area did not preserve the source or output scope"
        line_output, = (row["layer_id"] for row in record["layers"] if row["output"] == "OUTPUT_LINES")
        layer = project.mapLayer(line_output)
        assert layer.id() in new_layers and layer.featureCount() > 0, "The reachable lines are empty"
        assert any(row["rule"] == "service_area_connectivity" and row["status"] == "passed"
                   for row in report["checks"]), "The reachable lines failed their connectivity check"
        return {"features": layer.featureCount(), "sources": sorted(sources)}

    assert new_layouts == {plan["layout_name"]} and {BUILDINGS, ZONING_ID} <= sources, +        "The territorial study did not create its named layout with both sources"
    layer_id, = new_layers
    layer = project.mapLayer(layer_id)
    layout = project.layoutManager().layoutByName(plan["layout_name"])
    credits = layout.itemById("filtermate-source-credits")
    assert credits and all(source in credits.text() for source in (BUILDINGS, ZONING_ID)), "Map credits lack a source"
    assert any(isinstance(item, QgsLayoutItemMap) and item.layers() == [layer] for item in layout.items()), +        "The map does not show the actual intersection"
    return {"features": layer.featureCount(), "sources": sorted(sources), "layout": layout.name(),
            **checked_areas(layer, areas, project)}


def apply_review(button):
    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtWidgets import QApplication, QDialogButtonBox
    from filter_mate.ui.widgets.agent_processing import ProcessingProposalDialog

    timing = {}

    def accept():
        dialog = QApplication.activeModalWidget()
        if not isinstance(dialog, ProcessingProposalDialog):
            return
        timing["review"] = perf_counter()
        timing["title"] = dialog.windowTitle()
        actions = dialog.findChild(QDialogButtonBox)
        run = next((item for item in actions.buttons()
                    if actions.buttonRole(item) == QDialogButtonBox.ButtonRole.AcceptRole), None)
        if run is not None and run.isEnabled():
            timing["accept"] = perf_counter()
            run.click()
        if dialog.revised is None:
            timing["error"] = dialog.error.text() or "The review was not accepted"
            dialog.reject()

    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(accept)
    timer.start(0)
    try:
        button.click()
    finally:
        timer.stop()
    timing["end"] = perf_counter()
    return timing


def measure_panel(project, model, base_url, cases, *, apply_reviewed):
    from qgis.core import QgsApplication
    from qgis.PyQt.QtWidgets import QToolBox
    from filter_mate.adapters.agent.settings import AgentSettings, save_settings, target_of
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.ui.controllers import agent_processing
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController
    from filter_mate.ui.widgets.agent_thread import SettingsCard

    if not cases:
        return False
    cloud_fixture.open_session(target_of(base_url), os.environ["FM_CLOUD_TOKEN"])
    save_settings(AgentSettings(model=model, base_url=base_url, consent=True, consent_target=target_of(base_url)))

    confirmations = None

    def confirm_reviewed_step(_title, _detail):
        nonlocal confirmations
        if confirmations is None:
            return False
        confirmations += 1
        return True

    host = QToolBox()
    api = FilterMatePublicAPI(None)
    chat = AgentChatController(lambda page: host.addItem(page, "AGENT"), SimpleNamespace(get_public_api=lambda: api),
                               host, ask_user=confirm_reviewed_step)
    host.show()
    chat.panel.set_mode("propose")
    chat._on_posture_changed("propose")
    show_proposal = agent_processing._show_proposal
    tool_end = chat.on_tool_end
    complete = True
    try:
        for label, prompt, expected in cases:
            areas = (reference_areas(project.mapLayer(expected["parameters"]["INPUT"]),
                                     project.mapLayer(expected["parameters"]["OVERLAY"]), project)
                     if apply_reviewed and expected["layout_name"] else None)
            for attempt in range(1, 4):
                chat.new_conversation()
                initial = set(project.mapLayers())
                initial_layouts = set(layout.name() for layout in project.layoutManager().layouts())
                proposals = []
                calls = []

                def capture(controller, plan):
                    thread = controller.panel.thread
                    old_cards = set(thread.findChildren(SettingsCard))
                    show_proposal(controller, plan)
                    card = next((item for item in thread.findChildren(SettingsCard) if item not in old_cards), None)
                    proposals.append((perf_counter() - started, plan, card))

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
                match = next((proposal for proposal in proposals if matching_proposal(proposal[1], expected)), None)
                ready = elapsed if match is not None and not timed_out and not chat.chat_busy() else None
                unchanged = initial == set(project.mapLayers()) and initial_layouts == {
                    layout.name() for layout in project.layoutManager().layouts()}
                complete &= ready is not None and unchanged
                result = {"phase": "agent_panel", "path": label, "attempt": attempt, "model": model,
                          "proposal_seconds": match[0] if match else None, "ready_seconds": ready,
                          "total_seconds": elapsed, "unchanged": unchanged, "tools": calls, "timed_out": timed_out,
                          "proposals": [{"algorithm": plan.get("algorithm_id"), "layout": plan.get("layout_name"),
                                         "parameters": plan.get("parameters")} for _, plan, _ in proposals]}
                if apply_reviewed and ready is not None and unchanged:
                    card = match[2]
                    before_review = len(chat._transcript)
                    confirmations = 0
                    try:
                        timing = apply_review(card.apply_button) if card else {}
                    finally:
                        result["step_confirmations"] = confirmations
                        confirmations = None
                    new_layers = set(project.mapLayers()) - initial
                    new_layouts = {layout.name() for layout in project.layoutManager().layouts()} - initial_layouts
                    try:
                        assert "accept" in timing, timing.get("error", "The matching review did not open")
                        evidence = check_panel_output(project, expected, new_layers, new_layouts, areas)
                    except (AssertionError, KeyError, ValueError) as exc:
                        complete = False
                        result["execution_error"] = timing.get("error") or str(exc)
                        result["execution_notes"] = [item["text"] for item in chat._transcript[before_review:]
                                                     if item["kind"] == "note"]
                    else:
                        result.update(review_title=timing["title"], review_seconds=timing["review"] - started,
                                      result_seconds=timing["end"] - started,
                                      execution_seconds=timing["end"] - timing["accept"], result=evidence)
                    if new_layers or new_layouts:
                        chat._on_undo()
                    result["undone"] = initial == set(project.mapLayers()) and initial_layouts == {
                        layout.name() for layout in project.layoutManager().layouts()}
                    complete &= result["undone"]
                print(json.dumps(result), flush=True)
                if chat.panel._working:
                    return False
                if result.get("undone") is False:
                    return False
        return complete
    finally:
        chat.shutdown()
        host.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="use prepared in-memory fixtures")
    parser.add_argument("--path", choices=("both", "service-area", "territory"), default="both")
    parser.add_argument("--agent-model", help="measure the real panel with this model of FilterMate Cloud")
    parser.add_argument("--agent-url", default="", help="another address of FilterMate Cloud, for a server of your own")
    parser.add_argument("--language", choices=("fr", "en"), default="fr", help="language of the requests and panel")
    parser.add_argument("--apply-reviewed", action="store_true", help="approve matching proposals in the test project")
    options = parser.parse_args()
    if options.apply_reviewed and not options.agent_model:
        parser.error("--apply-reviewed requires --agent-model")
    if options.agent_model and not os.environ.get("FM_CLOUD_TOKEN"):
        parser.error("--agent-model requires FM_CLOUD_TOKEN, the access token of a FilterMate Cloud account")
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    project.setFileName(str(work / "release-metrics.qgz"))
    print(json.dumps({"qgis": Qgis.QGIS_VERSION, "area": None if options.local else AREA,
                      "language": options.language, "apply_reviewed": options.apply_reviewed}), flush=True)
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
            translations = Path(__file__).resolve().parents[2] / "i18n"
            translator = QTranslator()
            catalog = translations / f"FilterMate_{options.language}.qm"
            assert translator.load(str(catalog)), f"Could not load {catalog}"
            cases = list(panel_cases(roads if service else None, buildings if territory else None, zoning, options.language))
            app.installTranslator(translator)
            try:
                available = measure_panel(project, options.agent_model, options.agent_url, cases,
                                          apply_reviewed=options.apply_reviewed) and available
            finally:
                app.removeTranslator(translator)
        return int(not available)
    finally:
        project.clear()
        actions.stop()


if __name__ == "__main__":
    status = main()
    sys.stdout.flush()
    os._exit(status)
