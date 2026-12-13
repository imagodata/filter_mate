# -*- coding: utf-8 -*-
"""Local copy of a web service layer, in a real (headless) QGIS, with no network.

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr \\
        python3 /src/tests/qgis_headless/check_stream_copy.py

2026-11-22. A layer of tiles, of a WMS or of a WFS is copied over an area to a file next to the project, and reads it;
the project file keeps the service and finds the copy again when it is read; the layer goes back to its service.
The servers are those of check_stream_extent_clip.py (a WFS 2.0 of 5000 points, a tile server whose tiles say their
level and place by their color, a WMS).

2026-11-30: above auto_features the chat copies an area in pieces into one file (check_pieces: 24,000 points, each once,
the ceiling, Stop in the middle of the pieces).

Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import json
import os
import sys
import tempfile
import threading
import time
import zipfile
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import check_stream_extent_clip as fixture  # noqa: E402  (the servers and the plugin link)
from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsRasterLayer, QgsRectangle,
)

RESULTS = fixture.RESULTS
check = fixture.check
CRS = QgsCoordinateReferenceSystem("EPSG:3857")
SLOW = {"seconds": 0.0}  # each page of features the server of check_pieces answers after this long
PAGES = []  # (bbox, filter) of every page of features asked of that server, when it arrives (before the wait)


class PreviewMapHandler(fixture.MapHandler):
    preview_tiles = []

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path not in ("/preview-wmts", "/preview-wmts-partial"):
            return super().do_GET()
        query = {key.lower(): values[0] for key, values in parse_qs(parsed.query).items()}
        request = query.get("request", "").lower()
        if request == "gettile":
            self.preview_tiles.append((parsed.path, query.get("tilematrix"), query.get("tilecol"), query.get("tilerow")))
            if parsed.path.endswith("-partial") and query.get("tilecol") == "1":
                self.send_error(503)
                return
            self._send(fixture.png(fixture.WMS_COLOR), "image/png")
            return
        if request != "getcapabilities":
            self.send_error(400)
            return
        base = f"http://127.0.0.1:{self.server.server_port}{parsed.path}"
        self._send(f"""<?xml version="1.0"?>
<Capabilities xmlns="http://www.opengis.net/wmts/1.0" xmlns:ows="http://www.opengis.net/ows/1.1"
 xmlns:xlink="http://www.w3.org/1999/xlink" version="1.0.0">
 <ows:ServiceIdentification><ows:Title>Fixture</ows:Title><ows:ServiceType>OGC WMTS</ows:ServiceType>
 <ows:ServiceTypeVersion>1.0.0</ows:ServiceTypeVersion></ows:ServiceIdentification>
 <ows:OperationsMetadata><ows:Operation name="GetTile"><ows:DCP><ows:HTTP>
  <ows:Get xlink:href="{base}?"><ows:Constraint name="GetEncoding"><ows:AllowedValues><ows:Value>KVP</ows:Value>
  </ows:AllowedValues></ows:Constraint></ows:Get></ows:HTTP></ows:DCP></ows:Operation></ows:OperationsMetadata>
 <Contents>
  <Layer><ows:Title>Fixture tiles</ows:Title><ows:Identifier>tiles</ows:Identifier>
   <ows:WGS84BoundingBox><ows:LowerCorner>-1 -1</ows:LowerCorner><ows:UpperCorner>1 1</ows:UpperCorner>
   </ows:WGS84BoundingBox><Style isDefault="true"><ows:Identifier>normal</ows:Identifier></Style>
   <Format>image/png</Format><TileMatrixSetLink><TileMatrixSet>fixture</TileMatrixSet></TileMatrixSetLink>
  </Layer>
  <TileMatrixSet><ows:Identifier>fixture</ows:Identifier><ows:SupportedCRS>urn:ogc:def:crs:EPSG::3857</ows:SupportedCRS>
   <TileMatrix><ows:Identifier>0</ows:Identifier><ScaleDenominator>1553041.294642857</ScaleDenominator>
    <TopLeftCorner>-111322 111322</TopLeftCorner><TileWidth>256</TileWidth><TileHeight>256</TileHeight>
    <MatrixWidth>2</MatrixWidth><MatrixHeight>2</MatrixHeight>
   </TileMatrix>
  </TileMatrixSet>
 </Contents>
</Capabilities>""".encode(), "text/xml")


class SlowWfs(fixture.WfsHandler):
    def do_GET(self):
        query = {key.lower(): value[0] for key, value in parse_qs(urlsplit(self.path).query).items()}
        asked = int(query.get("count", query.get("maxfeatures", 1000)))
        # The counts and the probe of one feature QGIS sends when it opens a layer answer at once.
        if query.get("request", "").lower() == "getfeature" and query.get("resulttype") != "hits" and asked > 1:
            PAGES.append((query.get("bbox", ""), query.get("filter", "")))
            if SLOW["seconds"]:
                time.sleep(SLOW["seconds"])
        return super().do_GET()


class GeoJsonWfs(fixture.WfsHandler):
    def do_GET(self):
        query = {key.lower(): value[0] for key, value in parse_qs(urlsplit(self.path).query).items()}
        if query.get('request', '').lower() == 'getcapabilities':
            base = f'http://127.0.0.1:{self.server.server_port}/wfs'
            body = (fixture.capabilities(base, ('keyed',)).replace('EPSG::3857', 'EPSG::4326')
                    .replace('-1 -1', '4.9 47.1').replace('1 1</ows:UpperCorner>', '5.1 47.4</ows:UpperCorner>').encode())
            kind = 'text/xml'
        elif query.get('outputformat') == 'application/json':
            self.server.geojson_requests.append(query)
            features = [{'type': 'Feature', 'id': f'keyed.{index}', 'properties': {'num': index, 'nom': f'p{index}'},
                         'geometry': {'type': 'Point', 'coordinates': [x, 47.25, 300.0]}}
                        for index, x in enumerate((5.01, 5.02, 5.04))]
            collection = {'type': 'FeatureCollection', 'numberMatched': 3, 'numberReturned': 3, 'features': features,
                          'crs': {'type': 'name', 'properties': {'name': 'urn:ogc:def:crs:EPSG::4326'}}}
            collection.update(self.server.overrides)
            body = json.dumps(collection).encode()
            kind = 'application/json'
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def wait_for(condition, seconds=120.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QgsApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return False


def copy(actions, layer, area, width=800):
    """Plan the copy of ``layer`` over ``area`` (EPSG:3857), run it to its end; the task."""
    from filter_mate.adapters.qgis import stream_copy
    plan = stream_copy.plan_copy(layer, area, CRS, width)
    if plan.refusal:
        return plan, None
    done = []
    refusal = actions.copy(layer, confirm=False, plan=plan, on_done=done.append)
    if refusal:
        plan.refusal = refusal
        return plan, None
    wait_for(lambda: bool(done), plan.limits.timeout_seconds + 30)
    return plan, (done[0] if done else None)


def project_xml(path):
    with zipfile.ZipFile(path) as archive:
        name = next(name for name in archive.namelist() if name.endswith(".qgs"))
        return archive.read(name).decode("utf-8")


def check_tiles(actions, folder, port):
    from filter_mate.adapters.public_api.introspection import describe_layer
    from filter_mate.adapters.qgis import stream_copy
    from filter_mate.filtermate_core.domain import stream_copy as rules
    project = QgsProject.instance()
    uri = f"type=xyz&url=http://127.0.0.1:{port}/tiles/{{z}}/{{x}}/{{y}}.png&zmin=0&zmax=14&crs=EPSG:3857"
    layer = QgsRasterLayer(uri, "Fond de tuiles", "wms")
    project.addMapLayer(layer)
    layer.renderer().setOpacity(0.6)
    stream_source = layer.source()
    check("tiles: the layer opens and can be copied", layer.isValid() and stream_copy.can_copy(layer),
          layer.isValid())
    area = QgsRectangle(100000, 100000, 300000, 250000)  # 200 km by 150 km
    del fixture.TILES[:]
    plan, task = copy(actions, layer, area)
    check("tiles: planned within the budget, at a level of the service, with its estimate",
          not plan.refusal and plan.columns * plan.rows <= 1_000_000 and plan.estimate is not None
          and plan.estimate.requests > 0 and plan.tiled, (plan.refusal, plan.columns, plan.rows))
    record = stream_copy.record_of(layer)
    copies = os.path.join(folder, "etude_filtermate_local")
    check("tiles: the layer reads its copy, a GeoTIFF next to the project, with its opacity",
          task is not None and record is not None and layer.providerType() == "gdal"
          and os.path.dirname(layer.source()) == copies and layer.source().endswith(".tif")
          and abs(layer.renderer().opacity() - 0.6) < 1e-6,
          (task.result.error if task else None, layer.providerType(), layer.source()))
    check("tiles: layer inspection recognises that the local GDAL copy comes from a rendered map",
          describe_layer(layer.id()).get('rendered_map_copy') is True)
    from osgeo import gdal
    dataset = gdal.Open(layer.source())
    check("tiles: the copy has the grid of the plan, four bands and overviews",
          dataset is not None and (dataset.RasterXSize, dataset.RasterYSize) == (plan.columns, plan.rows)
          and dataset.RasterCount == 4 and dataset.GetRasterBand(1).GetOverviewCount() > 0,
          dataset and (dataset.RasterXSize, dataset.RasterYSize, dataset.RasterCount))
    dataset = None
    levels = sorted({z for _name, z, _x, _y in fixture.TILES})
    check("tiles: one level only was asked, and complete", len(levels) == 1 and record is not None and record.complete
          and not record.holes, (levels, record))

    path = os.path.join(folder, "etude.qgz")
    check("tiles: the project is written", project.write(path))
    xml = project_xml(path)
    check("tiles: the project file holds the service, not the copy, and the copy relative to the project",
          "etude_filtermate_local" not in xml.split(rules.PROPERTY)[0].split("<customproperties")[0]
          and "127.0.0.1" in xml and "./etude_filtermate_local/" in xml, xml[:300])
    check("tiles: the layer still reads its copy after the save", stream_copy.is_local_copy(layer))

    layer_id = layer.id()
    project.clear()
    check("tiles: the project is read again", project.read(path))
    wait_for(lambda: project.mapLayer(layer_id) is not None, 5)
    again = project.mapLayer(layer_id)
    check("tiles: read again, the layer finds its copy", again is not None and stream_copy.is_local_copy(again)
          and again.providerType() == "gdal", again and (again.providerType(), again.source()))
    if again is None:
        return
    copied = again.source()
    check("tiles: back to the service, the unused file is removed", actions.back_to_stream(again)
          and again.providerType() == "wms" and not stream_copy.is_local_copy(again)
          and again.customProperty(rules.PROPERTY) is None and not os.path.isfile(copied),
          (again.providerType(), again.source()[:120]))
    check("tiles: back on the service, the layer draws it", again.isValid() and "127.0.0.1" in again.source()
          and (again.source() == stream_source or "tiles" in again.source()))


def check_refusals(actions, port):
    from filter_mate.adapters.qgis import stream_copy
    project = QgsProject.instance()
    osm = QgsRasterLayer("type=xyz&url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png&zmax=19&zmin=0",
                         "OSM", "wms")
    project.addMapLayer(osm)
    plan = stream_copy.plan_copy(osm, QgsRectangle(0, 0, 1000, 1000), CRS, 800)
    check("OpenStreetMap tiles: refused, its terms named", "OpenStreetMap" in plan.refusal, plan.refusal)
    holes = QgsRasterLayer(f"type=xyz&url=http://127.0.0.1:{port}/holes/{{z}}/{{x}}/{{y}}.png&zmin=0&zmax=14"
                           "&crs=EPSG:3857", "Trous", "wms")
    project.addMapLayer(holes)
    _plan, task = copy(actions, holes, QgsRectangle(100000, 100000, 300000, 250000))
    record = stream_copy.record_of(holes)
    check("tiles with holes: copied, said incomplete with the holes counted",
          record is not None and not record.complete and record.holes > 0 and record.notes,
          (task and task.result.error, record))
    dead = QgsRasterLayer(f"type=xyz&url=http://127.0.0.1:{port}/dead/{{z}}/{{x}}/{{y}}.png&zmin=0&zmax=14"
                          "&crs=EPSG:3857", "Mort", "wms")
    project.addMapLayer(dead)
    plan, task = copy(actions, dead, QgsRectangle(100000, 100000, 300000, 250000))
    check("a dead service: nothing copied, the layer on its service, no file left",
          task is not None and task.result.record is None and dead.providerType() == "wms"
          and not os.path.exists(plan.path), (task and task.result.error, plan.path))
    wms = QgsRasterLayer(f"crs=EPSG:3857&format=image/png&layers=plan&styles=&url=http://127.0.0.1:{port}/wms",
                         "WMS", "wms")
    project.addMapLayer(wms)
    del fixture.MAPS[:]
    plan, task = copy(actions, wms, QgsRectangle(-50000, -50000, 50000, 50000), width=500)
    check("WMS: copied at twice the detail of the screen, in blocks the writer asks",
          task is not None and task.result.record is not None and abs(plan.resolution - 100.0) < 1.0
          and wms.providerType() == "gdal" and len(fixture.MAPS) >= 1,
          (plan.refusal, task and task.result.error, plan.resolution, len(fixture.MAPS)))


def check_export(port):
    """EXPORTING and export_layers write a web map as it draws over the visible map; the layer stays on its service."""
    from osgeo import gdal
    from qgis.utils import iface
    from filter_mate.adapters.qgis.coverage_layers import exporters
    project = QgsProject.instance()
    tiles = QgsRasterLayer(f"type=xyz&url=http://127.0.0.1:{port}/tiles/{{z}}/{{x}}/{{y}}.png&zmin=0&zmax=14"
                           "&crs=EPSG:3857", "Tuiles export", "wms")
    project.addMapLayer(tiles)
    folder = tempfile.mkdtemp()
    if iface is None:
        # No map here: the job is planned over an area of the map, as the dock does with the visible one.
        from filter_mate.adapters.qgis import stream_copy
        plan = stream_copy.plan_copy(tiles, QgsRectangle(100000, 100000, 300000, 250000), CRS, 800, with_folder=False)
        job = exporters.WebMapExportJob(tiles, os.path.join(folder, "tuiles.tif"), "COG", plan=plan)
    else:
        job = exporters.raster_export_job(tiles, os.path.join(folder, "tuiles.tif"), "COG")
    done = []
    task = exporters.make_export_task([job], done.extend)
    QgsApplication.taskManager().addTask(task)
    wait_for(lambda: bool(done), 120)
    result = done[0] if done else None
    dataset = gdal.Open(os.path.join(folder, "tuiles.tif")) if result and result.success else None
    check("export task: a web map written as a COG of the plan, the layer still on its service",
          dataset is not None and (dataset.RasterXSize, dataset.RasterYSize) == (job.plan.columns, job.plan.rows)
          and dataset.RasterCount == 4 and tiles.providerType() == "wms" and "still image" in result.message,
          result)
    dataset = None
    direct = job.run(None)  # from the main thread, as export_layers runs it: a worker reads, the loop turns
    check("export from the main thread: the service read off it, the file written", direct.success, direct)
    from filter_mate.adapters.qgis.point_cloud_capability import is_untargetable_raster
    arcgis = QgsRasterLayer("url=https://example.org/arcgis/rest/services/x/MapServer layer=0", "ArcGIS", "arcgismapserver")
    check("an ArcGIS MapServer is still not exported, a web map of tiles is offered",
          not is_untargetable_raster(tiles) and (not arcgis.isValid() or is_untargetable_raster(arcgis)))
    project.removeMapLayer(tiles.id())


def check_agent_tool(port):
    """local_copy as the agent and the REST API call it: over an area, then back; refusals said as errors."""
    from filter_mate.adapters.public_api import stream_copy as tool
    project = QgsProject.instance()
    tiles = QgsRasterLayer(f"type=xyz&url=http://127.0.0.1:{port}/tiles/{{z}}/{{x}}/{{y}}.png&zmin=0&zmax=14"
                           "&crs=EPSG:3857", "Tuiles agent", "wms")
    project.addMapLayer(tiles)
    area = "POLYGON((100000 100000, 300000 100000, 300000 250000, 100000 250000, 100000 100000))"
    try:
        answer = tool.local_copy("Tuiles agent", extent_wkt=area, crs="EPSG:3857")
    except ValueError as exc:
        answer = {"error": str(exc)}
    check("agent tool: the layer copied over the area, the answer says what it reads now",
          answer.get("reads") == "local copy" and answer.get("kind") == "image" and answer.get("file", "").endswith(".tif")
          and tiles.providerType() == "gdal", answer)
    try:
        again = tool.local_copy("Tuiles agent", extent_wkt=area, crs="EPSG:3857")
    except ValueError as exc:
        again = {"error": str(exc)}
    check("agent tool: a layer already on its copy is refused with what to do", "action again" in again.get("error", ""),
          again)
    from filter_mate.adapters.qgis import stream_copy
    first = stream_copy.record_of(tiles)
    try:
        renewed = tool.local_copy("Tuiles agent", action="again")
    except ValueError as exc:
        renewed = {"error": str(exc)}
    second = stream_copy.record_of(tiles)
    check("agent tool: again copies the same area anew, at the same detail, the previous file removed",
          renewed.get("reads") == "local copy" and second is not None and first is not None
          and second.path != first.path and not os.path.exists(first.path)
          and abs(second.resolution - first.resolution) <= first.resolution * 0.02
          and tuple(round(v) for v in second.extent) == tuple(round(v) for v in first.extent), renewed)
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController
    question = AgentChatController._local_copy_question({"layer": "Tuiles agent", "action": "again"})
    check("agent tool: the question of again says what the previous copy was and its size",
          "Local copy of" in question and " MB" in question, question)
    back = tool.local_copy("Tuiles agent", action="back")
    check("agent tool: back to the service", back.get("reads") == "service" and tiles.providerType() == "wms", back)
    try:
        tool.local_copy("Tuiles inconnues")
        unknown = ""
    except ValueError as exc:
        unknown = str(exc)
    check("agent tool: an unknown layer is refused", "not found" in unknown, unknown)
    project.removeMapLayer(tiles.id())


def check_web_map_preview(port):
    from unittest.mock import patch
    from filter_mate.adapters.public_api import project_control
    from filter_mate.core.agent.messages import ToolResultPart
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController

    project = QgsProject.instance()
    before = set(project.mapLayers())
    base = f"http://127.0.0.1:{port}"

    def preview(endpoint, area, layer="plan"):
        with patch.object(project_control, "resolve_platform", return_value=("wms", base + "/" + endpoint)):
            return project_control.search_open_data(layer, platform="test", area=area)["datasets"][0]

    area = [0.85, -0.5, 1.15, 0.1]
    request_count = len(fixture.MAPS)
    row = preview("wms", area)
    info = row["availability"]
    check("WMS preview draws an image over a bounded part of the requested area",
          info["status"] == "image_rendered" and info["kind"] == "rendered_map"
          and row["metadata"]["requested_bbox"] == area and row["metadata"]["extent_relation"] == "partial"
          and info["sample_crs"] == "EPSG:3857" and len(fixture.MAPS) == request_count + 1
          and info["sample_size"] == list(fixture.MAPS[-1][1:3])
          and max(info["sample_size"]) == 128
          and all(abs(left - right) < 0.01 for left, right in zip(info["sample_bounds"], fixture.MAPS[-1][3])), row)
    detail = AgentChatController._catalogue_check_detail(ToolResultPart("map-preview", json.dumps({"datasets": [row]})))
    check("the WMS card shows the requested geographic area and the actual projected preview area",
          "Map preview area (EPSG:3857) · " + ", ".join(map(str, info["sample_bounds"])) in detail
          and "Map bounds cover part of the requested area" in detail
          and "Requested area (EPSG:4326) · " + ", ".join(map(str, area)) in detail, detail)
    outside = preview("wms", [3, 3, 4, 4])
    check("WMS preview of an area outside advertised bounds sends no GetMap",
          outside["availability"]["status"] == "outside" and len(fixture.MAPS) == request_count + 1, outside)
    blank = preview("wmsblank", [-0.5, -0.5, 0.5, 0.5])
    check("WMS preview distinguishes a transparent rendering from visible content",
          blank["availability"]["status"] == "blank_sample", blank)
    failed = preview("wmsdead", [-0.5, -0.5, 0.5, 0.5])
    check("WMS preview keeps a service exception unverified", failed["availability"]["status"] == "unverified", failed)
    count = len(fixture.MAPS)
    try:
        preview("wms", area, layer="unknown")
        problem = ""
    except ValueError as exc:
        problem = str(exc)
    check("WMS preview uses an exact catalogue name and adds no layer",
          "does not offer" in problem and len(fixture.MAPS) == count and set(project.mapLayers()) == before, problem)
    with patch.object(project_control, "resolve_platform", return_value=("wmts", base + "/preview-wmts")):
        tiles = project_control.search_open_data("tiles", platform="test", area=[-0.8, -0.5, 0.75, 0.25])["datasets"][0]
    check("WMTS preview obtains the tiles it intersects and adds no map layer",
          tiles["availability"]["status"] == "image_rendered" and tiles["availability"]["kind"] == "rendered_map"
          and tiles["availability"]["sample_crs"] == "EPSG:3857"
          and {tile[1:] for tile in PreviewMapHandler.preview_tiles if tile[0] == "/preview-wmts"}
          == {("0", "0", "0"), ("0", "1", "0"), ("0", "0", "1"), ("0", "1", "1")}
          and set(project.mapLayers()) == before, tiles)
    with patch.object(project_control, "resolve_platform", return_value=("wmts", base + "/preview-wmts-partial")):
        partial = project_control.search_open_data("tiles", platform="test", area=[-0.8, -0.5, 0.75, 0.25])["datasets"][0]
    check("WMTS preview reports missing tiles when other tiles drew visible pixels",
          partial["availability"]["status"] == "partial_image" and partial["availability"].get("missing_requests") == 2
          and set(project.mapLayers()) == before, partial)


def check_wfs_acquisition(project, port):
    from unittest.mock import patch
    from filter_mate.adapters.agent.source_metadata import keep, layer_coverage_notes, remember, sources_of
    from filter_mate.adapters.qgis.service_area import AreaCount
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor

    base = f"http://127.0.0.1:{port}/wfs"
    area = [-0.00004, -0.00004, 0.00364, 0.00184]
    accessor = QGISFilterMateAccessor(None, None)
    remember('datagouv', 'https://data.example.org', 'datagouv', [{
        'id': 'earlier-district', 'title': 'Earlier district file',
        'metadata': {'bbox': [0.0, 0.0, 0.001, 0.001], 'start': '2020-01-01', 'resolution_metres': 5},
        'resources': []}])
    with patch('filter_mate.adapters.public_api.project_control.resolve_platform', return_value=('wfs', base)):
        before_check = set(project.mapLayers())
        checked = accessor.search_open_data('fm:keyed', platform='sample', area=area)
        evidence = checked.datasets[0]['availability']
        check('an ordinary WFS check reports a readable sample independently of the server count',
              evidence['status'] == 'sample_readable' and evidence['features_read'] == 1
              and evidence['server_count'] == len(fixture.inside(-5, -5, 405, 205))
              and set(project.mapLayers()) == before_check, evidence)
        result = accessor.add_service_layer('sample', 'fm:keyed', area=area, filter='"num" < 100',
                                            fallback_from={'platform': 'datagouv', 'id': 'earlier-district'})
    layer = project.mapLayer(result.layer_id)
    truth = sorted(number for number in fixture.inside(-5, -5, 405, 205) if number < 100)
    observed = result.vector_observation
    kept = sources_of(layer)[0]
    check('WFS acquisition records the filtered service count and the actual copy in the API and provenance',
          result.mode == 'copy' and observed['mode'] == 'copy' and observed['copy_complete']
          and observed['copied_count'] == observed['server_count'] == len(truth)
          and sorted(feature['num'] for feature in layer.getFeatures()) == truth
          and kept['vector_observation'] == observed, (observed, len(truth)))
    replacement = kept.get('catalogue_fallback', {})
    check('WFS replacement compares the catalogue file with the exact service area and preserves the verified copy',
          replacement.get('reference', {}).get('id') == 'earlier-district' and replacement.get('bbox') == area
          and replacement.get('coverage', {}).get('reference') == 'partial'
          and replacement['differences']['resolution_metres'] == {'reference': 5, 'acquired': None}
          and kept['metadata']['requested_bbox'] == area and kept['vector_observation']['copy_complete'], kept)
    inner = [0.0001, 0.0001, 0.0003, 0.0003]
    overlap = [0.003, 0.0001, 0.004, 0.0003]
    distant = [0.005, 0.0001, 0.006, 0.0003]
    current_source = layer.source()
    before = set(project.mapLayers())
    with patch('filter_mate.adapters.public_api.project_control.resolve_platform', return_value=('wfs', base)), \
            patch('filter_mate.adapters.public_api.wfs_catalog.open_layer', side_effect=AssertionError('unexpected WFS open')):
        reused = [accessor.add_service_layer('sample', 'fm:keyed', area=area, extra_domains='')
                  for area in (inner, overlap, distant)]
    check('a reused WFS copy reports whether the new area fits, overlaps or lies outside the recorded area',
          [row.existing_extent_relation for row in reused] == ['within', 'partial', 'outside']
          and [row.requested_bbox for row in reused] == [inner, overlap, distant], [row.note for row in reused])
    check('comparing a new WFS area preserves the active filtered copy and keeps its provenance',
          all(row.existing and row.layer_id == result.layer_id for row in reused)
          and set(project.mapLayers()) == before and layer.source() == current_source and sources_of(layer) == [kept],
          [row.note for row in reused])
    accessor.local_copy(result.layer_id, action='back')
    with patch('filter_mate.adapters.public_api.project_control.resolve_platform', return_value=('wfs', base)), \
            patch('filter_mate.adapters.public_api.wfs_catalog.open_layer', side_effect=AssertionError('unexpected WFS open')):
        restored = accessor.add_service_layer('sample', 'fm:keyed', area=distant, extra_domains='')
    check('a reused WFS stream compares the request with its active spatial filter',
          restored.existing and restored.existing_extent_relation == 'outside' and layer.providerType() == 'WFS'
          and sources_of(layer) == [kept],
          (restored.note, layer.providerType(), layer.subsetString()))
    replacement_stream = fixture.wfs_layer(port, 'strict')
    replacement_source = replacement_stream.source()
    project.removeMapLayer(replacement_stream.id())
    layer.setDataSource(replacement_source, layer.name(), 'WFS')
    check('changing the typename on the same WFS endpoint drops the previous acquisition record',
          layer.isValid() and not sources_of(layer))
    project.removeMapLayer(layer.id())
    with patch('filter_mate.adapters.public_api.project_control.resolve_platform', return_value=('wfs', base)), \
            patch('filter_mate.adapters.qgis.service_area.count', return_value=AreaCount(len(truth) + 1)):
        different = accessor.add_service_layer('sample', 'fm:keyed', area=area, filter='"num" < 100')
    layer = project.mapLayer(different.layer_id)
    observation = different.vector_observation
    warning = 'The copy count differs from the service count for that request.'
    check('WFS acquisition exposes a count mismatch without discarding the readable copy',
          different.mode == 'copy' and different.complete is False and observation['copy_complete'] is False
          and observation['server_count'] == len(truth) + 1 and observation['copied_count'] == len(truth)
          and layer.featureCount() == len(truth) and warning in different.note and warning in layer_coverage_notes(layer),
          (different.note, observation))
    legacy = dict(sources_of(layer)[0], vector_observation=dict(observation, copy_complete=True))
    keep(layer, [legacy])
    check('a saved WFS copy from an earlier version exposes the same count mismatch',
          sources_of(layer)[0]['vector_observation']['copy_complete'] is False and warning in layer_coverage_notes(layer),
          sources_of(layer))
    project.removeMapLayer(layer.id())


def check_wfs_replacement_counts(project, port):
    from unittest.mock import patch
    sys.path.append("/usr/share/qgis/python/plugins")
    from processing.core.Processing import Processing
    from qgis.PyQt.QtCore import QTranslator
    from filter_mate.adapters.agent.processing_trace import for_layer, report_payload
    from filter_mate.adapters.agent.source_metadata import sources_of
    from filter_mate.adapters.public_api import project_control
    from filter_mate.adapters.public_api.processing_tools import run_algorithm
    from filter_mate.ui.controllers.agent_processing import _markdown_report

    Processing.initialize()
    base = f"http://127.0.0.1:{port}/wfs"
    area = [-0.00004, -0.00004, 0.00364, 0.00184]
    reference = {"platform": "sample", "id": "fm:keyed"}
    with patch.object(project_control, "resolve_platform", return_value=("wfs", base)):
        preview = project_control.search_open_data("fm:keyed", platform="sample", area=area)["datasets"][0]["availability"]
        project_control.search_open_data("fm:keyed", platform="sample")  # Listing again retains the scoped check.
        project_control.search_open_data("fm:strict", platform="sample")
        previous_count = preview["server_count"]
        removed = set(fixture.inside(-5, -5, 405, 205)[:5]) - fixture.REMOVED
        fixture.REMOVED.update(removed)
        try:
            found = project_control.add_service_layer("sample", "fm:strict", area=area, fallback_from=reference)
        finally:
            fixture.REMOVED.difference_update(removed)
        layer = project.mapLayer(found["layer_id"])
        source = sources_of(layer)[0]
        comparison = source["catalogue_fallback"]
        result = {"status": "different", "reference_count": previous_count, "acquired_count": previous_count - len(removed)}
        check("a WFS replacement compares counts observed with the same scope and keeps the preview date and scope",
              bool(removed) and comparison.get("wfs_counts") == result
              and comparison["reference"]["wfs_preview"]["checked_at"] == preview["checked_at"]
              and comparison["reference"]["wfs_preview"]["bbox"] == area
              and preview["count_scope"] == source["vector_observation"]["count_scope"]
              and found["feature_count"] == result["acquired_count"], comparison)
        check("the WFS acquisition result reports the measured counts from the layer actually added",
              found["replacement_source"]["catalogue_fallback"]["wfs_counts"] == result
              and found["replacement_source"]["vector_observation"]["count_scope"] == preview["count_scope"], found)
        answer = run_algorithm("native:buffer", {"INPUT": layer.id(), "DISTANCE": 10}, record_trace=True)
        output = project.mapLayer(answer["layers"][0]["layer_id"])
        payload = report_payload(for_layer(output))
        markdown = _markdown_report(payload, "{}")
        count_scope = source["vector_observation"]["count_scope"]
        count_bbox = ", ".join(map(str, count_scope["bbox"]))
        check("the JSON and Markdown Processing reports cite the scoped count difference",
              payload["sources"][0]["catalogue_fallback"]["wfs_counts"] == result
              and sources_of(output) == [source]
              and payload["sources"][0]["vector_observation"]["count_scope"] == count_scope
              and source["accessed"] in markdown
              and f"{previous_count} → {result['acquired_count']}" in markdown
              and f"WFS count bounds ({count_scope['crs']}) · {count_bbox}" in markdown, markdown)
        translator = QTranslator()
        translation_file = os.path.join(os.path.dirname(__file__), "..", "..", "i18n", "FilterMate_fr.qm")
        assert translator.load(translation_file)
        QgsApplication.installTranslator(translator)
        try:
            french = _markdown_report(payload, "{}")
        finally:
            QgsApplication.removeTranslator(translator)
        check("the French report displays the recorded WFS bounds in their native CRS",
              f"Emprise du comptage WFS ({count_scope['crs']}) · {count_bbox}" in french, french)
        project.removeMapLayers([layer.id(), output.id()])

        filtered = project_control.add_service_layer("sample", "fm:strict", area=area, filter='"num" < 100',
                                                     fallback_from=reference)
        layer = project.mapLayer(filtered["layer_id"])
        comparison = sources_of(layer)[0]["catalogue_fallback"]
        check("an attribute-filtered acquisition retains the earlier count without comparing it",
              comparison["wfs_counts"] == {"status": "filtered"}
              and comparison["reference"]["wfs_preview"]["server_count"] == previous_count, comparison)
        project.removeMapLayer(layer.id())


def check_wfs_geojson(project, folder):
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.tool_catalog import SEARCH_DATASETS, chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor
    from filter_mate.core.agent.open_data import sources_with_copy_assessments
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor
    from filter_mate.filtermate_api.agent_tools import build_handlers
    from filter_mate.ui.controllers.agent_processing import _vector_details
    from unittest.mock import patch
    from qgis.core import QgsWkbTypes
    from filter_mate.adapters.agent import data_store, source_metadata
    from filter_mate.adapters.public_api import project_control, wfs_catalog
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.adapters.qgis import stream_copy

    with ThreadingHTTPServer(('127.0.0.1', 0), GeoJsonWfs) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        server.geojson_requests, server.overrides = [], {}
        base = f'http://127.0.0.1:{server.server_port}/wfs'
        typename, bbox = 'fm:keyed', [4.9985, 47.238, 5.033, 47.269]
        try:
            with patch.object(project_control, 'resolve_platform', return_value=('wfs', base)), \
                    patch.object(wfs_catalog, '_IGN_WFS', base), patch.object(wfs_catalog, '_IGN_GEOJSON', {typename}):
                server.overrides = {'numberMatched': 4}
                check('WFS GeoJSON declines a response cut below the announced count',
                      wfs_catalog.geojson_window(base, typename, bbox, 2_000) is None)
                server.overrides = {}
                check('WFS GeoJSON declines a response over the copy limit',
                      wfs_catalog.geojson_window(base, typename, bbox, 2) is None)
                before_check = set(project.mapLayers())
                accessor = QGISFilterMateAccessor(FilterMatePublicAPI(None), None)
                executor = ToolExecutor(chat_tools(), build_handlers(
                    accessor, folder, platforms=('sample_geojson',),
                    platform_aliases={'sample_geojson': 'ign_wfs'},
                    request_text=lambda: f'Vérifie `{typename}` sur cette emprise.'))
                seen = len(server.geojson_requests)
                keywords = {'platform': 'sample_geojson', 'query': 'keyed'}
                attempted = executor.execute(ToolCallPart('invalid', SEARCH_DATASETS, dict(keywords, area=bbox)))
                listed = executor.execute(ToolCallPart('catalogue', SEARCH_DATASETS, keywords))
                records = json.loads(listed.content)['datasets'] if not listed.is_error else []
                check('the keyword tool lists the resource without making a feature request',
                      attempted.is_error and len(server.geojson_requests) == seen
                      and typename in {item['id'] for item in records} and set(project.mapLayers()) == before_check,
                      (attempted.content, listed.content))
                wrong = executor.execute(ToolCallPart('unknown', 'search_open_data', {
                    'platform': 'sample_geojson', 'query': 'fm:keyed_v2', 'area': bbox}))
                check('an unknown WFS identifier points to the exact ID in the request before reading features',
                      wrong.is_error and 'Retry with query "@request_layer"' in wrong.content
                      and len(server.geojson_requests) == seen, wrong.content)
                preview = executor.execute(ToolCallPart('preview', 'search_open_data', {
                    'platform': 'sample_geojson', 'query': 'fm:keeyd', 'area': bbox}))
                checked = json.loads(preview.content) if not preview.is_error else {'datasets': []}
                record, = checked['datasets']
                observation = record['availability']
                check('the WFS area check corrects a rejected transcription and reads only the requested layer',
                      set(project.mapLayers()) == before_check and record['id'] == typename
                      and checked['query'] == typename and checked['query_corrected_from'] == 'fm:keeyd'
                      and len(server.geojson_requests) == seen + 1 and server.geojson_requests[-1]['typenames'] == typename
                      and record['metadata']['requested_bbox'] == bbox and observation['status'] == 'response_verified'
                      and observation['server_count'] == 3 and observation['features_read'] == 2
                      and observation['outside_count'] == 1 and observation['checked_at'], checked)
                outside = [5.06, 47.238, 5.08, 47.269]
                check('a response with all features outside the bounds does not yield a readable in-scope copy',
                      project_control.search_open_data(typename, platform='sample_geojson', area=outside)['datasets'][0]
                      ['availability']['status'] == 'empty_in_scope' and set(project.mapLayers()) == before_check)
                result = project_control.add_service_layer('sample_geojson', typename, area=bbox)
            layer = project.mapLayer(result['layer_id'])
            source = source_metadata.sources_of(layer)[0]
            counts = source['vector_observation']
            request = server.geojson_requests[-1]
            features = {feature['num']: feature.geometry().constGet().z() for feature in layer.getFeatures()}
            check('WFS acquisition consumes a scoped GeoJSON response, preserving attributes and Z in the GeoPackage',
                  request['bbox'].endswith(',urn:ogc:def:crs:OGC::CRS84') and request['typenames'] == typename
                  and result['mode'] == 'copy' and stream_copy.is_local_copy(layer) and layer.providerType() == 'ogr'
                  and QgsWkbTypes.hasZ(layer.wkbType()) and features == {0: 300.0, 1: 300.0}, (result, features))
            check('the WFS observations explain the deliberate spatial exclusion without claiming an incomplete copy',
                  counts == result['vector_observation'] and counts['copied_count'] == 2 and counts['server_count'] == 3
                  and counts['outside_count'] == 1 and counts['copy_complete'] and source['format'] == 'geojson'
                  and source['metadata']['requested_bbox'] == bbox, counts)
            described, = sources_with_copy_assessments([source])
            details = _vector_details(source)
            check('the WFS evidence and Processing report label the in-area count separately from the received total',
                  described['copy_counts'] == {'within_requested_bounds': 2, 'copied_within_bounds': 2,
                                               'excluded_outside_bounds': 1, 'received_before_bounds_check': 3}
                  and 'Features in the response within the requested bounds · 2' in details
                  and 'Features received before checking the requested bounds · 3' in details
                  and 'Verified complete for the requested bounds' in details, details)
            saved = os.path.join(folder, 'geojson-copy.qgz')
            data_store.persist(project, saved)
        finally:
            server.shutdown()
        project.clear()
        reopened = project.read(saved)
        restored = project.mapLayer(result['layer_id'])
        record = stream_copy.record_of(restored) if restored is not None else None
        check('an offline reopening keeps the verified layer, original WFS identity and observed feature counts',
              reopened and record is not None and record.stream_provider == 'WFS' and restored.featureCount() == 2
              and source_metadata.sources_of(restored)[0]['vector_observation'] == counts, saved)
        with patch.object(project_control, 'resolve_platform', return_value=('wfs', base)), \
                patch.object(wfs_catalog, '_IGN_WFS', base), patch.object(wfs_catalog, '_IGN_GEOJSON', {typename}), \
                patch.object(wfs_catalog, 'open_layer', side_effect=AssertionError('unexpected WFS open')):
            reused = project_control.add_service_layer('sample_geojson', typename, area=bbox)
        check('the namespace-scoped copy still matches the canonical service when the same layer is requested again',
              reused['existing'] and reused['layer_id'] == result['layer_id']
              and reused['existing_extent_relation'] == 'within', reused)
        replacement = os.path.join(folder, 'unrelated.geojson')
        with open(replacement, 'w', encoding='utf-8') as stream:
            json.dump({'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'properties': {},
                       'geometry': {'type': 'Point', 'coordinates': [5.02, 47.25]}}]}, stream)
        restored.setDataSource(replacement, restored.name(), 'ogr')
        check('an external replacement for a WFS copy does not inherit the original source or count',
              restored.isValid() and restored.featureCount() == 1 and not source_metadata.sources_of(restored))
        project.clear()


def check_wfs(actions, folder):
    from filter_mate.adapters.qgis import stream_copy
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    server = ThreadingHTTPServer(("127.0.0.1", 0), fixture.WfsHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    project = QgsProject.instance()
    if supports_reply_validation():
        check_wfs_acquisition(project, server.server_port)
        check_wfs_replacement_counts(project, server.server_port)
    layer = fixture.wfs_layer(server.server_port, "keyed")
    check("WFS: the layer opens", layer.isValid())
    if not supports_reply_validation():
        plan = stream_copy.plan_copy(layer, QgsRectangle(-5, -5, 405, 205), CRS, 800)
        check("WFS on a QGIS that cannot check a service: refused with its reason", "3.26" in plan.refusal,
              plan.refusal)
        server.shutdown()
        return
    layer.setSubsetString('"num" < 3000')
    area = QgsRectangle(-5, -5, 405, 205)  # 41 x 21 points
    expected = fixture.inside(-5, -5, 405, 205)
    plan, task = copy(actions, layer, area)
    record = stream_copy.record_of(layer)
    check("WFS: the layer reads a GeoPackage next to the project, every feature of the area in it",
          task is not None and record is not None and layer.providerType() == "ogr" and ".gpkg" in layer.source()
          and record.features == len(expected) and record.complete,
          (task and task.result.error, layer.providerType(), record))
    check("WFS: its filter is on the copy", layer.subsetString() == '"num" < 3000'
          and sorted(f["num"] for f in layer.getFeatures()) == [n for n in expected if n < 3000],
          layer.subsetString())
    # A copy the user made from the dock is kept next to the project: copied again by the agent, it stays there
    # (audit of 2026-11-30: the new copy went to the temporary files of QGIS and the durable one was deleted).
    from filter_mate.adapters.agent import data_store
    from filter_mate.adapters.public_api import stream_copy as tool
    kept_in = os.path.dirname(record.path) if record is not None else ""
    try:
        answer = tool.local_copy(layer.name(), action="again")
    except ValueError as exc:
        answer = str(exc)
    anew = stream_copy.record_of(layer)
    check("WFS: a copy of the dock copied again by the agent stays next to the project",
          anew is not None and not data_store.is_managed(anew.path) and os.path.dirname(anew.path) == kept_in
          and os.path.isfile(anew.path) and anew.features == len(expected) and layer.subsetString() == '"num" < 3000',
          (answer, anew and anew.path, kept_in))
    path = os.path.join(folder, "etude.qgz")
    project.write(path)
    xml = project_xml(path)
    check("WFS: the project file holds the service", f"127.0.0.1:{server.server_port}/wfs" in xml
          and "<provider" in xml and ".gpkg|" not in xml.split("<customproperties")[0], xml[:200])
    check("WFS: back to the service, with its filter", actions.back_to_stream(layer) and layer.providerType() == "WFS"
          and layer.subsetString() == '"num" < 3000', (layer.providerType(), layer.subsetString()))

    # The review of 22 November: the filter set on the copy is the one the project keeps, the one taken off is gone
    # on the service too, and a layer being edited keeps its source.
    copy(actions, layer, area)
    layer.setSubsetString('"num" < 1000')
    project.write(path)
    xml = project_xml(path)
    layer_id = layer.id()
    project.clear()
    project.read(path)
    again = project.mapLayer(layer_id)
    check("WFS: the filter set on the copy is the one the project keeps, and the one read again",
          again is not None and stream_copy.is_local_copy(again) and again.subsetString() == '"num" < 1000'
          and "&quot;num&quot; &lt; 1000" in xml, again and (again.providerType(), again.subsetString()))
    layer = again
    layer.setSubsetString("")
    check("WFS: a filter taken off the copy stays off on the service", actions.back_to_stream(layer)
          and layer.providerType() == "WFS" and layer.subsetString() == "", layer.subsetString())
    copy(actions, layer, area)
    layer.startEditing()
    refused = not actions.back_to_stream(layer)
    check("WFS: a copy being edited does not go back to its service (its edits would go to another provider)",
          refused and stream_copy.is_local_copy(layer), layer.providerType())
    layer.rollBack()
    actions.back_to_stream(layer)

    from filter_mate.config.config import ENV_VARS
    options = ENV_VARS["CONFIG_DATA"]["APP"]["OPTIONS"]
    options["STREAM_COPY"]["max_features"] = {"value": 100}
    _plan, task = copy(actions, layer, area)
    record = stream_copy.record_of(layer)
    check("WFS past the most features: the first ones copied, said incomplete",
          record is not None and record.features == 100 and not record.complete and record.notes,
          (task and task.result.error, record))
    options["STREAM_COPY"]["max_features"] = {"value": 200000}

    # Audit of 2026-11-24 (lot 3): a copy the server cuts short is kept, but never called complete.
    capped = fixture.wfs_layer(server.server_port, "capped")
    check("a capped WFS layer opens", capped.isValid())
    _plan, task = copy(actions, capped, area)
    record = stream_copy.record_of(capped)
    check("a copy the server cuts short is kept but not called complete",
          record is not None and record.features == 50 and not record.complete
          and any("861" in note and "50" in note for note in record.notes),
          (task and task.result.error, record))

    # A filter set on the copy in the language of the copy does not go back on the service.
    copy_nums = sorted(feature["num"] for feature in capped.getFeatures())
    filtered_nums = [num for num in copy_nums if num < 100]
    check("a SQLite filter is set on the copy",
          capped.setSubsetString('"num" < 100 AND "nom" GLOB \'p*\'')
          and sorted(feature["num"] for feature in capped.getFeatures()) == filtered_nums,
          (capped.subsetString(), capped.featureCount()))
    copy_file = stream_copy.record_of(capped).path
    check("back to the service, a filter of the copy stays off it",
          actions.back_to_stream(capped) and capped.providerType() == "WFS" and capped.subsetString() == "",
          (capped.providerType(), capped.subsetString()))
    check("back to the service, the copy file goes (audit of 2026-11-24: never deleted)",
          copy_file and not os.path.isfile(copy_file), copy_file)

    # A filter set on the copy in the language of the copy never reaches the service in the project file either:
    # the project holds the service without it, the record keeps it, the copy reads it again when read.
    copy(actions, capped, area)
    filtered_nums = sorted(feature["num"] for feature in capped.getFeatures() if feature["num"] < 100)
    check("a SQLite filter is set on the copy again",
          capped.setSubsetString('"num" < 100 AND "nom" GLOB \'p*\'')
          and sorted(feature["num"] for feature in capped.getFeatures()) == filtered_nums,
          (capped.subsetString(), capped.featureCount()))
    project.write(path)
    from xml.etree import ElementTree
    written = next((element for element in ElementTree.fromstring(project_xml(path)).iter("maplayer")
                    if element.findtext("id") == capped.id()), None)
    datasource = written.findtext("datasource") if written is not None else ""
    check("the project file holds the service without the filter of the copy",
          "127.0.0.1" in datasource and "GLOB" not in datasource, datasource[-160:])
    layer_id = capped.id()
    project.clear()
    project.read(path)
    again = project.mapLayer(layer_id)
    check("read again, the copy reads its filter from the record",
          again is not None and stream_copy.is_local_copy(again)
          and again.subsetString() == '"num" < 100 AND "nom" GLOB \'p*\''
          and sorted(feature["num"] for feature in again.getFeatures()) == filtered_nums,
          again and (again.providerType(), again.subsetString()))
    project.write(path)
    project.clear()
    project.read(path)
    again = project.mapLayer(layer_id)
    check("a second save and reopen keep the SQLite filter and the same features",
          again is not None and stream_copy.is_local_copy(again)
          and again.subsetString() == '"num" < 100 AND "nom" GLOB \'p*\''
          and sorted(feature["num"] for feature in again.getFeatures()) == filtered_nums)

    # "Copy again" reads the service anew, not the network cache of QGIS.
    cached = fixture.wfs_layer(server.server_port, "cached")
    check("a cached WFS layer opens", cached.isValid())
    _plan, task = copy(actions, cached, area)
    first = stream_copy.record_of(cached)
    asked = len(fixture.ASKED)
    gone = fixture.inside(-5, -5, 405, 205)[:5]
    fixture.REMOVED.update(gone)
    actions._ask = lambda title, text, buttons: 0  # Copy (copy_again already planned without a dialog)
    actions.copy_again(cached)
    wait_for(lambda: cached.id() not in actions._tasks, 180)
    second = stream_copy.record_of(cached)
    check("Copy again reads the service anew: a GetFeature went out and the copy changed",
          second is not None and len(fixture.ASKED) > asked
          and second.features == first.features - len(gone),
          (second and (second.features, first.features), len(fixture.ASKED) - asked))
    actions._ask = lambda title, text, buttons: len(buttons) - 1
    server.shutdown()


def check_pieces(actions):
    """2026-11-30: above auto_features (10,000) the chat copies the area in pieces into one file, each feature once, up
    to chat_max_features; above it nothing is copied; Stop in the middle of the pieces ends the copy and keeps nothing."""
    import glob
    from filter_mate.adapters.agent import bounded_http, data_store
    from filter_mate.adapters.public_api import stream_copy as tool
    from filter_mate.adapters.qgis import stream_copy
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    from filter_mate.config.config import ENV_VARS
    from qgis.PyQt.QtCore import QTimer
    if not supports_reply_validation():
        return
    options = ENV_VARS["CONFIG_DATA"]["APP"]["OPTIONS"]["STREAM_COPY"]
    saved = dict(options)
    options.update({"timeout_seconds": {"value": 600}, "auto_features": {"value": 10000},
                    "chat_max_features": {"value": 100000}, "chat_timeout_seconds": {"value": 120}})
    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowWfs)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    project = QgsProject.instance()
    layer = fixture.wfs_layer(server.server_port, "big")
    layer.setName("Grands")
    check("pieces: the layer of 24,000 points opens", layer.isValid())
    # The whole grid; the middle lines (x = 990, y = 590) are on the edges of two quarters. The truth is what the
    # server holds there: check_wfs took five points out of it (fixture.REMOVED, a service that changed).
    x1, y1, x2, y2 = -10, -10, 1990, 1190
    area = f"POLYGON(({x1} {y1}, {x2} {y1}, {x2} {y2}, {x1} {y2}, {x1} {y1}))"
    truth = sorted(n for n in range(fixture.BIG_TOTAL) if n not in fixture.REMOVED
                   and x1 <= fixture.big_position(n)[0] <= x2 and y1 <= fixture.big_position(n)[1] <= y2)
    print(f"   pieces: {len(truth)} points in the area", flush=True)
    del fixture.ASKED[:]
    started = time.monotonic()
    try:
        answer = tool.local_copy("Grands", extent_wkt=area, crs="EPSG:3857")
        said = ""
    except ValueError as exc:
        answer, said = {}, str(exc)
    print(f"   pieces: {answer.get('feature_count')} features in {time.monotonic() - started:.1f} s, "
          f"{len(fixture.ASKED)} requests", flush=True)
    counts = [entry for entry in fixture.ASKED if entry["hits"]]
    reads = [entry for entry in fixture.ASKED if not entry["hits"] and entry["sent"] > 1]
    notes = " ".join(answer.get("notes") or ())
    check("pieces: the features of the area, over the limit of one read, copied in four pieces, said complete",
          answer.get("reads") == "local copy" and answer.get("feature_count") == len(truth) > 10000
          and answer.get("complete") is True and "4 pieces" in notes and layer.providerType() == "ogr",
          (said, answer))
    copied = sorted(feature["num"] for feature in layer.getFeatures()) if layer.providerType() == "ogr" else []
    check("pieces: every point of the area once, none twice (those of the edges of two pieces neither)",
          copied == truth, (len(copied), len(set(copied)), len(truth)))
    check("pieces: the server counted the area and its quarters, and was read piece by piece, never more than the "
          "limit of one read at a time",
          len(counts) >= 5 and counts[0]["matched"] == len(truth)
          and len({(entry["bbox"], entry["filter"]) for entry in reads}) >= 4
          and all(entry["matched"] <= 10000 for entry in reads),
          ([entry["matched"] for entry in counts], sorted({entry["matched"] for entry in reads})))
    tool.local_copy("Grands", action="back")

    options["chat_max_features"] = {"value": 20000}
    del fixture.ASKED[:]
    try:
        tool.local_copy("Grands", extent_wkt=area, crs="EPSG:3857")
        said = ""
    except ValueError as exc:
        said = str(exc)
    sent = sum(entry["sent"] for entry in fixture.ASKED)
    check("pieces: above chat_max_features nothing is copied, the refusal gives the count, the ceiling and what to do",
          f"{len(truth):,} features" in said and "20,000 at most" in said and "in pieces" in said and "smaller extent_wkt" in said
          and "Never add the layer again" in said and sent < 5 and layer.providerType() == "WFS", (said, sent))
    options["chat_max_features"] = {"value": 100000}

    store = data_store.store_for(project).root

    def files():
        return set(glob.glob(os.path.join(store, "**", "Grands_*.gpkg"), recursive=True))

    before = files()
    del fixture.ASKED[:]
    del PAGES[:]
    SLOW["seconds"] = 1.5  # a page then waits: a piece reads for some seconds, whatever the size of the pages QGIS asks
    # Stop once the second piece is being read (its first page asked and waiting), never later than 60 s.
    at_stop = []
    started = time.monotonic()

    def stop_in_a_piece():
        if not at_stop and (len(set(PAGES)) >= 2 or time.monotonic() - started > 60):
            at_stop.append((len(set(PAGES)), sum(1 for entry in fixture.ASKED if entry["hits"]), time.monotonic()))
            bounded_http.abort_active()

    watch = QTimer()
    watch.setInterval(50)
    watch.timeout.connect(stop_in_a_piece)
    watch.start()
    try:
        tool.local_copy("Grands", extent_wkt=area, crs="EPSG:3857")
        said = "copied"
    except ValueError as exc:
        said = str(exc)
    watch.stop()
    after_stop = time.monotonic() - at_stop[0][2] if at_stop else -1.0
    # The counts QGIS may serve from its network cache (the same area as the first copy): said, not checked.
    print(f"   pieces: Stop after {at_stop[0][2] - started:.1f} s, {at_stop[0][0]} pieces asked, {at_stop[0][1]} counts "
          f"reached the server" if at_stop else "   pieces: never stopped", flush=True)
    check("pieces: Stop while the second piece is read gives the hand back within seconds, the layer on its service",
          at_stop and at_stop[0][0] >= 2 and 0 <= after_stop < 4 and "canceled" in said
          and layer.providerType() == "WFS" and stream_copy.record_of(layer) is None,
          (at_stop[:1] and at_stop[0][:2], round(after_stop, 1), said))
    wound_down = time.monotonic()
    ended = wait_for(lambda: layer.id() not in actions._tasks, 120)
    print(f"   pieces: the task ended {time.monotonic() - wound_down:.1f} s after the hand was given back", flush=True)
    check("pieces: after Stop the task ends and no part of the copy is kept", ended and files() == before,
          sorted(files() - before))
    SLOW["seconds"] = 0.0
    options.clear()
    options.update(saved)
    project.removeMapLayer(layer.id())
    server.shutdown()


def check_review(actions, folder, port, server):
    """What the review of 22 November found on web maps: Copy again cancelled or past the budget, a copy clipped by
    another layer, the opacity of a web map opened offline."""
    from qgis.core import QgsGeometry
    from filter_mate.adapters.agent import source_metadata
    from filter_mate.adapters.public_api import operations
    from filter_mate.adapters.qgis import stream_copy
    project = QgsProject.instance()
    wms = QgsRasterLayer(f"crs=EPSG:3857&format=image/png&layers=plan&styles=&url=http://127.0.0.1:{port}/wms",
                         "WMS revu", "wms")
    project.addMapLayer(wms)
    source = source_metadata.attach(wms, 'plan', fallback={
        'id': 'plan', 'service': 'wms', 'platform': 'test_wms', 'title': wms.name()})
    copy(actions, wms, QgsRectangle(-50000, -50000, 50000, 50000), width=500)
    first = stream_copy.record_of(wms)
    actions._ask = lambda title, text, buttons: len(buttons) - 1  # Cancel at the cost of the new copy
    actions.copy_again(wms)
    check("Copy again, cancelled: the layer reads its previous copy", stream_copy.is_local_copy(wms)
          and stream_copy.record_of(wms).path == first.path, wms.providerType())
    actions._ask = lambda title, text, buttons: 0
    done = []
    actions.copy_again(wms)
    task = actions._tasks.get(wms.id())
    if task is not None:
        task.callback = (lambda inner: lambda ended: (inner(ended), done.append(ended)))(task.callback)
    wait_for(lambda: bool(done) or wms.id() not in actions._tasks, 90)
    second = stream_copy.record_of(wms)
    check("Copy again of a WMS: the detail of the first copy, the previous file removed",
          second is not None and abs(second.resolution - first.resolution) <= first.resolution * 0.02
          and not os.path.exists(first.path), (first.resolution, second and second.resolution))
    check("a renewed WMS copy retains the source of the map actually read", source_metadata.sources_of(wms) == [source])

    tiles = QgsRasterLayer(f"type=xyz&url=http://127.0.0.1:{port}/tiles/{{z}}/{{x}}/{{y}}.png&zmin=0&zmax=14"
                           "&crs=EPSG:3857", "Tuiles revues", "wms")
    project.addMapLayer(tiles)
    copy(actions, tiles, QgsRectangle(100000, 100000, 300000, 250000))
    tiles.renderer().setOpacity(0.4)
    triangle = QgsGeometry.fromWkt("POLYGON((120000 120000, 280000 120000, 200000 240000, 120000 120000))")
    report = operations.cross_filter_by_geometry(triangle, CRS, [tiles.id()])
    path = os.path.join(folder, "etude.qgz")
    project.write(path)
    xml = project_xml(path)
    from xml.etree import ElementTree
    written = next((element for element in ElementTree.fromstring(xml).iter("maplayer")
                    if element.findtext("id") == tiles.id()), None)
    datasource = written.findtext("datasource") if written is not None else ""
    check("a clipped copy keeps its rendered-map origin and the project stores the service",
          not report.error and stream_copy.is_rendered_map_copy(tiles)
          and "127.0.0.1" in datasource and ".tif" not in datasource and ".vrt" not in datasource,
          (report.error, datasource[-160:]))
    layer_id = tiles.id()
    server.shutdown()  # offline from here: the service of the web maps no longer answers
    project.clear()
    project.read(path)
    again = project.mapLayer(layer_id)
    check("offline, read again: the rendered copy retains its opacity",
          again is not None and stream_copy.is_local_copy(again) and again.renderer() is not None
          and stream_copy.is_rendered_map_copy(again) and abs(again.renderer().opacity() - 0.4) < 1e-6,
          again and (again.providerType(), again.renderer() and again.renderer().opacity()))


def main():
    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    from filter_mate.config.config import ENV_VARS
    from filter_mate.ui.controllers.stream_copy_actions import StreamCopyActions
    options = ENV_VARS.setdefault("CONFIG_DATA", {}).setdefault("APP", {}).setdefault("OPTIONS", {})
    options["STREAM_COPY"] = {"max_pixels": {"value": 1000000}, "max_features": {"value": 200000},
                              "timeout_seconds": {"value": 60}}
    options.setdefault("RASTER", {})["enabled"] = {"value": True}  # a copy clipped by another layer (check_review)
    from filter_mate.adapters.qgis.coverage_layers import cache
    cache.set_cache_root(tempfile.mkdtemp())
    server = ThreadingHTTPServer(("127.0.0.1", 0), PreviewMapHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = tempfile.mkdtemp()
    project = QgsProject.instance()
    project.setFileName(os.path.join(folder, "etude.qgz"))
    actions = StreamCopyActions(None)
    actions.start()
    check_tiles(actions, folder, server.server_port)
    project.setFileName(os.path.join(folder, "etude.qgz"))
    check_refusals(actions, server.server_port)
    check_export(server.server_port)
    check_agent_tool(server.server_port)
    check_web_map_preview(server.server_port)
    check_wfs(actions, folder)
    if Qgis.QGIS_VERSION_INT >= 32600:
        project.setFileName(os.path.join(folder, "etude.qgz"))
        check_wfs_geojson(project, folder)
    check_pieces(actions)
    project.setFileName(os.path.join(folder, "etude.qgz"))
    check_review(actions, folder, server.server_port, server)  # shuts the map server down: last
    actions.stop()


if __name__ == "__main__":
    import logging
    logging.raiseExceptions = False
    app = QgsApplication([], True)
    app.initQgis()
    package_root = tempfile.mkdtemp()
    fixture._link(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.dont_write_bytecode = True
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
