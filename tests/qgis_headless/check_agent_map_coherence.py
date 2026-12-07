# -*- coding: utf-8 -*-
"""What the agent adds arrives placed and styled (core/agent/map_coherence.py), in a real (headless) QGIS.

    docker run --rm --user 1000:1000 -v "$PWD":/src:ro -e QT_QPA_PLATFORM=offscreen qgis/qgis:ltr \\
        python3 /src/tests/qgis_headless/check_agent_map_coherence.py

For each tool that brings a layer in (a file, OpenStreetMap, a basemap, elevation, population, contours, a cartogram,
a Processing output, an image of a service), on an empty map, over a light basemap and over a dark one: where the layer
went in the tree, the style it started with, then Undo (the layer is gone and the tree as it was) and Redo (back, at
the same place, in the same colour). Without the network: the servers of the other benches run on this machine.
``FM_SHOTS=<folder>`` also writes a picture of the map of each scene after every tool ran. Prints one PASS / FAIL line
per check and an INFO line per tool; exits with 1 when one failed.
"""
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsFields, QgsField, QgsGeometry, QgsMapRendererSequentialJob,
    QgsMapSettings, QgsFillSymbol, QgsMarkerSymbol, QgsProject, QgsRasterLayer, QgsRectangle, QgsSingleSymbolRenderer,
    QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes,
)
from qgis.PyQt.QtCore import QCoreApplication, QSize, QVariant  # noqa: E402
from qgis.PyQt.QtGui import QColor, QImage, QPainter  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
RESULTS = []
LYON = "POLYGON((4.78 45.70, 4.92 45.70, 4.92 45.80, 4.78 45.80, 4.78 45.70))"
EXTENT = QgsRectangle(4.78, 45.70, 4.92, 45.80)
HOSPITALS = [{"key": "amenity", "value": "hospital"}]
SCENES = {"empty map": None, "light basemap": "Esri Light Gray (local tiles)", "dark basemap": "Carto Dark (local tiles)"}


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} {label}" + (f" -- {str(detail)[:600]}" if not condition else ""), flush=True)


def info(text):
    print("INFO " + text, flush=True)


def write_layer(path, driver, name, geometry, rows):
    """A layer of ``geometry`` (a WKB type) with a name and a population, from WKT rows, in EPSG:4326."""
    fields = QgsFields()
    fields.append(QgsField("name", QVariant.String))
    fields.append(QgsField("population", QVariant.Double))
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = driver
    options.layerName = name
    writer = QgsVectorFileWriter.create(path, fields, geometry, QgsCoordinateReferenceSystem("EPSG:4326"),
                                        QgsProject.instance().transformContext(), options)
    for index, wkt in enumerate(rows):
        feature = QgsFeature(fields)
        feature.setGeometry(QgsGeometry.fromWkt(wkt))
        feature.setAttributes([f"{name} {index}", 1000.0 * (index + 1)])
        writer.addFeature(feature)
    del writer


def fixtures(work):
    files = {}
    squares = [f"POLYGON(({4.79 + 0.04 * c} {45.71 + 0.04 * r}, {4.82 + 0.04 * c} {45.71 + 0.04 * r}, "
               f"{4.82 + 0.04 * c} {45.74 + 0.04 * r}, {4.79 + 0.04 * c} {45.74 + 0.04 * r}, "
               f"{4.79 + 0.04 * c} {45.71 + 0.04 * r}))" for r in range(2) for c in range(3)]
    write_layer(os.path.join(work, "communes.gpkg"), "GPKG", "communes", QgsWkbTypes.Polygon, squares)
    write_layer(os.path.join(work, "points.geojson"), "GeoJSON", "points", QgsWkbTypes.Point,
                [f"POINT({4.80 + 0.02 * i} {45.72 + 0.01 * i})" for i in range(6)])
    write_layer(os.path.join(work, "lines.geojson"), "GeoJSON", "lines", QgsWkbTypes.LineString,
                [f"LINESTRING(4.79 {45.71 + 0.03 * i}, 4.91 {45.73 + 0.03 * i})" for i in range(3)])
    write_layer(os.path.join(work, "zones.geojson"), "GeoJSON", "zones", QgsWkbTypes.Polygon,
                ["POLYGON((4.84 45.75, 4.90 45.75, 4.90 45.79, 4.84 45.79, 4.84 45.75))"])
    # a file of the user that carries a style of its own (a .qml beside it): it keeps it
    write_layer(os.path.join(work, "styled.geojson"), "GeoJSON", "styled", QgsWkbTypes.Point, ["POINT(4.85 45.74)"])
    mine = QgsVectorLayer(os.path.join(work, "styled.geojson"), "styled", "ogr")
    mine.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple({"color": "#123456"})))
    mine.saveNamedStyle(os.path.join(work, "styled.qml"))
    import check_agent_terrain as terrain_bench
    terrain_bench.make_dem(os.path.join(work, "relief.tif"), 4326, (4.78, 45.80), 0.0005, size=280, slope=0.5)
    terrain_bench.make_dem(os.path.join(work, "second.tif"), 4326, (4.80, 45.79), 0.0005, size=200, slope=0.5)
    return files


class Tiles(BaseHTTPRequestHandler):
    """A basemap on this machine: the same tile for every address, grey (light) or near black (dark)."""
    dark = False

    def log_message(self, *args):
        pass

    def do_GET(self):
        image = QImage(256, 256, QImage.Format.Format_RGB32)
        image.fill(QColor("#262626" if Tiles.dark else "#ececec"))
        painter = QPainter(image)
        painter.setPen(QColor("#3a3a3a" if Tiles.dark else "#d4d4d4"))
        for step in range(0, 256, 32):
            painter.drawLine(step, 0, step, 255)
            painter.drawLine(0, step, 255, step)
        painter.end()
        from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        body = bytes(data)
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve_tiles_png():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Tiles)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def tree():
    return [node.layerId() if hasattr(node, "layerId") else node.name()
            for node in QgsProject.instance().layerTreeRoot().children()]


def place_of(layer_id):
    names = []
    root = QgsProject.instance().layerTreeRoot()
    for node in root.children():
        layer = node.layer() if hasattr(node, "layer") else None
        names.append(layer.name() if layer is not None else node.name())
    ids = tree()
    return ids.index(layer_id), names


def render(path):
    project = QgsProject.instance()
    settings = QgsMapSettings()
    from filter_mate.adapters.public_api import map_coherence as adapter
    from filter_mate.core.agent import map_coherence as rule
    # The rasters of data (relief, population) are opaque and would hide the basemap: the picture shows the data over it.
    settings.setLayers([layer for layer in project.layerTreeRoot().layerOrder()
                        if project.layerTreeRoot().findLayer(layer.id()).isVisible()
                        and adapter.layer_level(layer) != rule.RASTER])
    settings.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    settings.setExtent(EXTENT)
    settings.setOutputSize(QSize(1000, 700))
    settings.setBackgroundColor(QColor("white"))
    job = QgsMapRendererSequentialJob(settings)
    job.start()
    job.waitForFinished()
    job.renderedImage().save(path)


def main():
    from filter_mate.adapters.agent import data_store
    from filter_mate.adapters.agent.turn_effects import EffectsRecorder, apply_effects
    from filter_mate.adapters.public_api import map_coherence as adapter
    from filter_mate.adapters.public_api import (
        cartograms, osm_features, population as population_adapter, processing_tools, project_control, terrain)
    from filter_mate.core.agent import elevation, map_coherence as rule, palettes, population
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.open_data import KIND_OVERPASS, KIND_XYZ
    from filter_mate.core.agent.sources import make_source, platform_domains, platform_name
    import check_agent_osm as osm_bench
    import check_agent_population as population_bench
    import check_agent_terrain as terrain_bench

    work = tempfile.mkdtemp()
    shots = os.environ.get("FM_SHOTS", "")
    project = QgsProject.instance()
    fixtures(work)
    # --- the servers of this machine ---------------------------------------------------------------------------
    overpass_state = {"status": 200, "body": osm_bench.osm_document(), "delay": 0.0, "asked": []}
    overpass = osm_bench.serve_overpass(overpass_state)
    osm_source = make_source(f"http://127.0.0.1:{overpass.server_address[1]}/api/interpreter", KIND_OVERPASS, "Banc")
    osm_platform, osm_domains = platform_name(osm_source), platform_domains([osm_source])
    tiles_server = serve_tiles_png()
    basemap = {}  # the basemap source of the scene: its own path, QGIS keeps the tiles it was served
    tile = os.path.join(work, "tile.tif")
    terrain_bench.make_dem(tile, 4326, (4.0, 46.0), 1.0 / 1200, size=1200, slope=0.3)
    with open(tile, "rb") as handle:
        dem_server, _asked = terrain_bench.serve_tiles({terrain_bench.TILE: handle.read()}, [0.0])
    real_dem = elevation.SOURCES[0]
    local_dem = elevation.ElevationSource(real_dem.id, real_dem.title, f"http://127.0.0.1:{dem_server.server_address[1]}",
                                          real_dem.resolution, real_dem.attribution, real_dem.note)
    terrain.known = lambda identifier: local_dem if (identifier or "").strip().lower() == real_dem.id else None
    real_people = population.SOURCES[0]
    grid_files, _people = population_bench.make_grid(work, real_people)
    people_server, _asked = population_bench.serve(grid_files, [0.0])
    local_people = population_bench.local_source(people_server.server_address[1])
    population_adapter.known = lambda identifier: local_people if (identifier or "").strip().lower() == real_people.id \
        else None

    # --- what each tool does ------------------------------------------------------------------------------------
    def add_file(name, kind="vector"):
        return lambda: project_control.add_layer(os.path.join(work, name), kind=kind)

    def run_centroids():
        return processing_tools.run_algorithm("native:centroids", {"INPUT": "Communes"})

    def service_stand_in():
        layer = QgsRasterLayer("type=xyz&url=http://127.0.0.1:9/%7Bz%7D/%7Bx%7D/%7By%7D.png&zmax=19&zmin=0",
                               "Orthophoto of a service (stand-in)", "wms")
        words = adapter.settle(layer, "backdrop")
        return {"layer_id": layer.id(), "name": layer.name(), "arranged": words}

    tools = [
        ("add_layer (points file)", "add_layer", add_file("points.geojson")),
        ("add_layer (lines file)", "add_layer", add_file("lines.geojson")),
        ("add_layer (polygons file)", "add_layer", add_file("zones.geojson")),
        ("add_layer (raster file)", "add_layer", add_file("second.tif", "raster")),
        ("add_layer (points file with a style of its own)", "add_layer", add_file("styled.geojson")),
        ("add_osm_features", "add_osm_features", lambda: osm_features.add_osm_features(
            osm_platform, HOSPITALS + [{"key": "building"}, {"key": "highway", "value": "primary"}], extent_wkt=LYON, crs="EPSG:4326", extra_domains=osm_domains)),
        ("add_basemap", "add_basemap", lambda: project_control.add_basemap(
            basemap["platform"], name="Esri Light Gray (added)" if not Tiles.dark else "Carto Dark (added)",
            extra_domains=basemap["domains"])),
        ("add_service_layer (image, stand-in)", "add_service_layer", service_stand_in),
        ("add_elevation", "add_elevation", lambda: terrain.add_elevation(extent_wkt=LYON, crs="EPSG:4326")),
        ("add_population", "add_population", lambda: population_adapter.add_population(
            extent_wkt=LYON, crs="EPSG:4326")),
        ("contour_lines", "contour_lines", lambda: terrain.contour_lines("Relief of the user", 20.0)),
        ("make_cartogram", "make_cartogram", lambda: cartograms.make_cartogram("Communes", "population", kind="dorling")),
        ("run_algorithm (centroids)", "run_algorithm", run_centroids),
    ]

    def made_ids(answer):
        if "layers" in answer:
            return [row["layer_id"] for row in answer["layers"]]
        return [answer["layer_id"]]

    def setup(scene):
        project.removeAllMapLayers()
        project.layerTreeRoot().clear()
        data_store.store_for(project)
        Tiles.dark = scene == "dark basemap"
        source = make_source(f"http://127.0.0.1:{tiles_server.server_address[1]}/{scene.split()[0]}/{{z}}/{{x}}/{{y}}.png",
                             KIND_XYZ, "Tuiles")
        basemap["platform"], basemap["domains"] = platform_name(source), platform_domains([source])
        if SCENES[scene]:
            base = QgsRasterLayer(f"type=xyz&url=http://127.0.0.1:{tiles_server.server_address[1]}/{scene.split()[0]}/%7Bz%7D/%7Bx%7D/%7By%7D.png"
                                  "&zmax=19&zmin=0", SCENES[scene], "wms")  # a path per scene: QGIS keeps tiles it was served
            project.addMapLayer(base, False)
            project.layerTreeRoot().addLayer(base)
        communes = QgsVectorLayer(os.path.join(work, "communes.gpkg"), "Communes", "ogr")
        communes.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({"color": "#8c564b"})))  # the user's own
        project.addMapLayer(communes, False)
        project.layerTreeRoot().insertLayer(0, communes)
        relief = QgsRasterLayer(os.path.join(work, "relief.tif"), "Relief of the user", "gdal")
        project.addMapLayer(relief, False)
        project.layerTreeRoot().insertLayer(1, relief)
        return communes

    def colour_of(layer):
        colors = adapter.layer_colors(layer)
        return colors[0] if colors else ""

    for scene in SCENES:
        communes = setup(scene)
        user_color = colour_of(communes)
        variant = "dark" if scene == "dark basemap" else "light"
        check(f"[{scene}] the variant read from the map is {variant}", adapter.map_variant() == variant,
              adapter.map_variant())
        info(f"== {scene}: tree {place_of(communes.id())[1]}")
        for label, tool_name, run in tools:
            before_tree = tree()
            before_colors = adapter.used_colors()
            recorder = EffectsRecorder()
            recorder.before_call(ToolCallPart("c", tool_name, {}))
            answer = run()
            recorder.after_call()
            ids = made_ids(answer)
            layers = [project.mapLayer(layer_id) for layer_id in ids]
            check(f"[{scene}] {label}: the layer is in the project", all(layer is not None and layer.isValid() for layer in layers),
                  answer)
            words = answer.get("arranged") or "; ".join(row.get("arranged", "") for row in answer.get("layers", []))
            check(f"[{scene}] {label}: the answer says where and how", "placed" in words, answer)
            levels = [adapter.node_level(child) for child in project.layerTreeRoot().children()]
            for layer in layers:
                index, names = place_of(layer.id())
                own = levels[index]
                above = [level for level in levels[:index] if level is not None]
                check(f"[{scene}] {label}: {layer.name()!r} sits under no layer of a lower kind than its own... "
                      "none of the layers above it is of its level or a higher one", own is not None and all(level < own for level in above), (own, levels, names))
                style = adapter.style_digest(layer)
                info(f"{label:36s} -> {layer.name()!r} at {index + 1}/{len(names)} ({rule.LEVELS[own] if own is not None else '?'})"
                     f" | {style or 'no style of its own'} | {answer.get('arranged') or ''}")
                if "style of its own" in label:
                    check(f"[{scene}] {label}: the style the file brought is kept, nothing is made over it",
                          colour_of(layer) == "#123456" and "styled" not in words, (colour_of(layer), words))
                elif tool_name == "add_population":
                    transparency = layer.renderer().rasterTransparency()
                    pixels = transparency.transparentSingleValuePixelList() if transparency is not None else []
                    check(f"[{scene}] {label}: the empty pixels are transparent, the densest ones are drawn",
                          len(pixels) == 1 and pixels[0].max == 0.5 and pixels[0].min < 0, [(p.min, p.max) for p in pixels])
                elif isinstance(layer, QgsVectorLayer) and layer.isSpatial() and tool_name != "contour_lines":
                    color = colour_of(layer)
                    palette = palettes.PALETTES["filtermate"]
                    wanted = palette.dark if variant == "dark" else palette.colors
                    check(f"[{scene}] {label}: starts in a palette colour of the {variant} map", color in wanted, (color, wanted))
                    siblings = [c for c in before_colors] + [colour_of(other) for other in layers if other is not layer
                                                             and layers.index(other) < layers.index(layer)]
                    check(f"[{scene}] {label}: in a colour no other layer shown uses",
                          rule.nearest(color, siblings) >= rule.DISTINCT or len(set(siblings)) >= len(wanted),
                          (color, siblings))
                    check(f"[{scene}] {label}: one symbol, not QGIS's random one", adapter.style_info(layer)["renderer"]
                          == "singleSymbol")
            check(f"[{scene}] {label}: the layer of the user is left as it is", colour_of(communes) == user_color
                  and project.mapLayer(communes.id()) is not None)
            effects = recorder.finish()
            after = {layer_id: (place_of(layer_id)[0], adapter.style_digest(project.mapLayer(layer_id))) for layer_id in ids}
            apply_effects(effects, undo=True)
            check(f"[{scene}] {label}: Undo removes it and the tree is as it was",
                  all(project.mapLayer(layer_id) is None for layer_id in ids) and tree() == before_tree, (tree(), before_tree))
            apply_effects(effects, undo=False)
            QCoreApplication.processEvents()  # what QGIS does later with a layer it finds without a node would show now
            back = {layer_id: (place_of(layer_id)[0], adapter.style_digest(project.mapLayer(layer_id)))
                    if project.mapLayer(layer_id) is not None else None for layer_id in ids}
            check(f"[{scene}] {label}: Redo brings it back at the same place with the same style", back == after,
                  (back, after))
            project.removeMapLayers(ids)
            check(f"[{scene}] {label}: the tree is back to its start for the next tool", tree() == before_tree,
                  (tree(), before_tree))
        # every tool in one turn, the picture, then the whole turn undone
        before_tree = tree()
        recorder = EffectsRecorder()
        all_ids = []
        for label, tool_name, run in tools:
            recorder.before_call(ToolCallPart("c", tool_name, {}))
            all_ids += made_ids(run())
            recorder.after_call()
        levels = [adapter.node_level(child) for child in project.layerTreeRoot().children()]
        check(f"[{scene}] one turn with every tool: the tree reads from points to the basemaps",
              rule.in_order(levels), (levels, place_of(all_ids[0])[1]))
        info(f"== {scene}, after every tool in one turn, top first: {place_of(all_ids[0])[1]}")
        if shots:
            render(os.path.join(shots, f"map_coherence_{scene.replace(' ', '_')}.png"))
        apply_effects(recorder.finish(), undo=True)
        check(f"[{scene}] one turn with every tool: Undo takes them all away", tree() == before_tree, (tree(), before_tree))
    check_position_and_summary(work)


def check_position_and_summary(work):
    """What the model is told of the map (order and style of each layer, what changed since) and group_layers with a
    position, undone with the turn."""
    from filter_mate.adapters.agent.turn_effects import EffectsRecorder, apply_effects
    from filter_mate.adapters.public_api import layer_tree, map_coherence as adapter, project_control
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.project_summary import LAYERS_HEADER, project_changes, project_state, project_summary
    from filter_mate.filtermate_core.domain.layer_kind import LayerKind
    from filter_mate.adapters.public_api.operations import layer_kind
    project = QgsProject.instance()
    project.removeAllMapLayers()
    project.layerTreeRoot().clear()
    for name in ("points.geojson", "lines.geojson", "zones.geojson"):
        project_control.add_layer(os.path.join(work, name))
    for name in ("Data", "Other"):
        project.layerTreeRoot().addGroup(name)

    def names():
        return [node.layer().name() if hasattr(node, "layer") and node.layer() is not None else node.name()
                for node in project.layerTreeRoot().children()]

    def rows():
        found = []
        for node in project.layerTreeRoot().findLayers():
            layer = node.layer()
            kind = layer_kind(layer)
            found.append({"layer_id": layer.id(), "name": layer.name(), "layer_kind": kind.value,
                          "style": adapter.style_digest(layer) if kind is not LayerKind.POINT_CLOUD else ""})
        return found

    order = names()
    check("summary: the layers arrive points over lines over polygons (then the two groups the bench made)",
          order[:3] == ["points.geojson", "lines.geojson", "zones.geojson"], order)
    text = project_summary(rows())
    lines = text.splitlines()
    check("summary: the order is announced and each layer line tells its style",
          LAYERS_HEADER in lines and any(line.startswith("- points.geojson") and "style: single #" in line for line in lines),
          text)
    layer = lambda name: project.mapLayersByName(name)[0]  # noqa: E731
    before = project_state(rows())
    recorder = EffectsRecorder()
    recorder.before_call(ToolCallPart("g", "group_layers", {"layers": ["zones.geojson"]}))
    done = layer_tree.group_layers(["zones.geojson"], position=1)
    recorder.after_call()
    check("group_layers: position 1 is the first of the top of the tree", names()[0] == "zones.geojson"
          and done["moved"] == ["zones.geojson"], names())
    check("summary: a new order is told as a change since the last answer",
          project_changes(before, project_state(rows()))[0].startswith("- layer order changed, top first: zones.geojson, points"),
          project_changes(before, project_state(rows())))
    layer_tree.group_layers(["zones.geojson"], position=3)
    check("group_layers: moved down in its own group it ends where asked, not one place higher",
          [n for n in names() if n.endswith(".geojson")] == ["points.geojson", "lines.geojson", "zones.geojson"], names())
    layer_tree.group_layers(["points.geojson"], position=2)
    check("group_layers: position 2 is the second", names()[:2] == ["lines.geojson", "points.geojson"], names())
    layer_tree.group_layers(["lines.geojson"], position=99)
    check("group_layers: a position past the end is the last of the group",
          [n for n in names() if n.endswith(".geojson")][-1] == "lines.geojson", names())
    layer_tree.group_layers(["lines.geojson"], group="Data", position=1)
    check("group_layers: a position in a group", [child.layer().name() for child in
                                                  project.layerTreeRoot().findGroup("Data").children()]
          == ["lines.geojson"], names())
    try:
        layer_tree.group_layers(["zones.geojson"], position=-1)
        refused = False
    except ValueError:
        refused = True
    check("group_layers: a position below 1 is refused", refused)
    apply_effects(recorder.finish(), undo=True)
    check("group_layers: undoing the turn puts the layers and the groups back as they were",
          names() == order, (names(), order))
    mid = project_state(rows())
    from filter_mate.adapters.public_api import layer_style
    layer_style.set_layer_style("lines.geojson", "single", color="#ff00ff")
    check("summary: a new style is told as a change since the last answer",
          "- style changed: lines.geojson" in project_changes(mid, project_state(rows())),
          project_changes(mid, project_state(rows())))
    from filter_mate.adapters.public_api import introspection
    described = introspection.describe_layer("lines.geojson")["style"]
    check("describe_layer: gives the colours of a layer", described.get("colors") == ["#ff00ff"], described)
    # colours of every kind of renderer (the symbols of a category or a range are read while their copy is alive:
    # read after it went, they crashed QGIS 3.22 to 4.2)
    for mode, extra in (("categorized", {"field": "name"}), ("graduated", {"field": "population", "classes": 3}),
                        ("rules", {"rules": [{"label": "big", "expression": '"population" > 2000', "color": "#aa0000"},
                                             {"label": "others", "expression": "", "color": "#00aa00"}]})):
        layer_style.set_layer_style("zones.geojson", mode, **extra)
        QCoreApplication.processEvents()
        found = adapter.layer_colors(layer("zones.geojson"))
        check(f"colours: a {mode} layer gives its colours and its digest without a crash",
              len(found) >= 1 and mode in adapter.style_digest(layer("zones.geojson")),
              (found, adapter.style_digest(layer("zones.geojson"))))
        described = introspection.describe_layer("zones.geojson")["style"]
        check(f"colours: describe_layer of a {mode} layer lists them", described.get("colors") == found, described)
    # several layers at a position, and a group between the layers: Undo and Redo keep the places
    project.removeAllMapLayers()
    project.layerTreeRoot().clear()
    for name in ("a", "b", "c", "d", "e"):
        write_layer(os.path.join(work, f"{name}.geojson"), "GeoJSON", name, QgsWkbTypes.Point, ["POINT(4.8 45.7)"])
        project_control.add_layer(os.path.join(work, f"{name}.geojson"))
    layer_tree.group_layers(["a.geojson", "b.geojson", "c.geojson", "d.geojson", "e.geojson"])
    project.layerTreeRoot().insertGroup(2, "G")
    base = names()
    layer_tree.group_layers(["a.geojson", "b.geojson"], position=5)
    check("group_layers: two layers at a position keep their order and land together, after the others",
          names() == ["G", "c.geojson", "d.geojson", "e.geojson", "a.geojson", "b.geojson"], names())
    layer_tree.group_layers(["e.geojson", "c.geojson"], position=2)
    check("group_layers: two layers coming from above and below land at the position",
          names() == ["G", "e.geojson", "c.geojson", "d.geojson", "a.geojson", "b.geojson"], names())
    layer_tree.group_layers(["a.geojson", "a.geojson"], position=1)
    check("group_layers: a layer given twice is moved once", names().count("a.geojson") == 1 and names()[0] == "a.geojson",
          names())
    recorder = EffectsRecorder()
    recorder.before_call(ToolCallPart("g", "group_layers", {}))
    before = names()
    layer_tree.group_layers(["b.geojson"], position=1)
    recorder.after_call()
    effects = recorder.finish()
    after = names()
    apply_effects(effects, undo=True)
    check("group_layers: Undo puts a layer back under a group as it was", names() == before, (names(), before))
    apply_effects(effects, undo=False)
    check("group_layers: Redo puts it back first", names() == after, (names(), after))
    json.dumps(base)
    done = layer_tree.group_layers(["a.geojson"], above="c.geojson", position=2)
    check("group_layers: position with above is said to be unused", "not used" in done.get("note", ""), done)
    check_suggestions(work)


def check_suggestions(work):
    """What the agent offers after a request (core/agent/map_advice.py) read from a real map."""
    from filter_mate.adapters.public_api import map_coherence as adapter, project_control
    from filter_mate.core.agent import map_advice
    project = QgsProject.instance()
    project.removeAllMapLayers()
    project.layerTreeRoot().clear()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    for name in ("zones.geojson", "points.geojson"):  # polygons over points: not in the order of their kinds
        project_control.add_layer(os.path.join(work, name))
    from filter_mate.adapters.public_api import layer_tree
    layer_tree.group_layers(["zones.geojson"], position=1)  # the polygons over the points
    layer_tree_root = project.layerTreeRoot()
    rows = [{"layer_id": node.layerId(), "name": node.layer().name(), "layer_kind": "vector", "visible": True,
             "group": "", "feature_count": 6} for node in layer_tree_root.findLayers()]
    rows = adapter.advice_rows(rows)
    check("suggestions: each layer is read for its geometry, its colour, its labels and its field of names",
          all(row["geometry"] in ("point", "polygon") and row["color"].startswith("#") and row["labels"] is False
              and row["name_field"] == "name" for row in rows), rows)
    crs = adapter.better_crs()
    check("suggestions: a map in Web Mercator over Lyon is offered Lambert-93 or a local system",
          crs is not None and crs["crs"] != "EPSG:3857" and crs["current"] == "EPSG:3857", crs)
    found = map_advice.suggestions(rows, crs, {rows[0]["layer_id"]}, set())
    kinds = [item.kind for item in found]
    check("suggestions: the CRS first, then the order when polygons are over points, then labels",
          kinds[0] == map_advice.CRS and map_advice.ORDER in kinds and map_advice.LABELS in kinds, kinds)
    project.setCrs(QgsCoordinateReferenceSystem(crs["crs"]))
    check("suggestions: a map already in the recommended CRS is offered no other", adapter.better_crs() is None,
          adapter.better_crs())
    project.removeAllMapLayers()
    check("suggestions: an empty map has no CRS to advise", adapter.better_crs() is None)


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    sys.path.append("/usr/share/qgis/python/plugins")
    from processing.core.Processing import Processing
    Processing.initialize()
    package_root = tempfile.mkdtemp()
    os.symlink(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.dont_write_bytecode = True
    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        RESULTS.append(False)
    print(f"{RESULTS.count(True)}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if RESULTS.count(False) else 0)
