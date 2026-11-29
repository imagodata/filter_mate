# -*- coding: utf-8 -*-
"""The agent zooms on a project without any layer, in a real QGIS with its window and its layer tree (2026-11-29).

QGIS draws nothing on a map without a layer, and the first layer that comes gives the map its CRS and its extent a
turn of the event loop later: a zoom made before is lost, one made right after it is cut short. The chat adds the
default basemap of the sources the user enabled first when the user lets it run alone, else says what is needed;
undoing the turn takes the basemap and the CRS back. The model is a local fake (``check_agent_chat.Provider``) and no
tile is asked: the connection check of the basemap is a stand-in (``check_agent_basemap_network.py`` covers it).

    docker run --rm --network none --user 1000:1000 -e HOME=/tmp -v "$PWD:/src:ro" qgis/qgis:ltr \\
      timeout 600 dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck \\
      --lang en --profiles-path /tmp/profiles --code /src/tests/qgis_headless/check_agent_zoom_empty_map.py

QGIS 3.22: without ``dbus-run-session --``. Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import json
import os
import sys
import tempfile
import time
import traceback

os.environ.setdefault("FILTERMATE_LOG_DIR", tempfile.mkdtemp())  # the plugin folder is read only in the image
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,
                       QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer)
from qgis.PyQt.QtCore import QCoreApplication, QTimer
from qgis.PyQt.QtWidgets import QLabel, QToolBox
from qgis.utils import iface
import qgis.utils

# QGIS < 3.28 runs --code with exec() and no __file__: FM_REPO (default /src) then.
REPO = os.environ.get('FM_REPO') or (os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                                     if '__file__' in globals() else '/src')
RESULTS = []
ERRORS = []


def _show_exception(type_, value, tb, msg=None, messagebar=False, level=None):
    """qgis.utils.showException opens a modal dialog that would hold the run: printed and counted instead."""
    ERRORS.append(f"{type_.__name__}: {value}")
    print(f"   [Python exception] {msg or ''}\n{''.join(traceback.format_exception(type_, value, tb))}", flush=True)


qgis.utils.showException = _show_exception
TOULOUSE = 'POLYGON((1.35 43.53, 1.52 43.53, 1.52 43.67, 1.35 43.67, 1.35 43.53))'
ZOOM = {"extent_wkt": TOULOUSE, "crs": "EPSG:4326"}


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} {label}" + (f" -- {detail}" if not condition else ""), flush=True)


def spin(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)


def wait(condition, seconds=15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


def on_toulouse():
    """Whether the map shows Toulouse (the view in degrees holds its middle and is a few tens of km wide)."""
    canvas = iface.mapCanvas()
    to_degrees = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(),
                                        QgsCoordinateReferenceSystem('EPSG:4326'), QgsProject.instance())
    view = to_degrees.transformBoundingBox(canvas.extent())
    return view.contains(QgsPointXY(1.44, 43.6)) and view.width() < 1.0


def view():
    canvas = iface.mapCanvas()
    return (f"layers={[layer.name() for layer in QgsProject.instance().mapLayers().values()]} "
            f"crs={QgsProject.instance().crs().authid()} map_crs={canvas.mapSettings().destinationCrs().authid()} "
            f"extent={canvas.extent().toString(1)}")


def results(provider):
    """The tool results the fake model received, in order: (content, is_error)."""
    found = {}
    for request in provider.requests:
        for message in request["body"]["messages"]:
            if message["role"] != "user" or not isinstance(message["content"], list):
                continue
            for part in message["content"]:
                if part.get("type") == "tool_result":
                    content = part.get("content")
                    text = content if isinstance(content, str) else json.dumps(content)
                    found[part["tool_use_id"]] = (text, bool(part.get("is_error")))
    return found


def main():
    print(f"QGIS {Qgis.version()}", flush=True)
    package_root = tempfile.mkdtemp()
    os.symlink(REPO, os.path.join(package_root, "filter_mate"))
    sys.path[:0] = [package_root, os.path.join(REPO, "tests", "qgis_headless")]
    sys.dont_write_bytecode = True
    from check_agent_chat import SECRET, Provider, text_turn, tool_turn, tools_turn
    from filter_mate.adapters.agent import settings as agent_settings
    from filter_mate.adapters.agent.settings import AgentSettings, save_settings, target_of
    from filter_mate.adapters.public_api import project_control
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController

    # No tile is asked: the connection check of a basemap has its own bench, and the network is off here.
    project_control.check_basemap = lambda platform, extra_domains='': {'platform': platform, 'status': 200}
    manager = QgsApplication.authManager()
    manager.setMasterPassword("fm-test-master", True)
    authcfg = agent_settings.store_key(SECRET)
    provider = Provider()

    class Plugin:
        def get_public_api(self):
            return api

    api = FilterMatePublicAPI(None)
    host = QToolBox()
    host.addItem(QLabel("filtering"), "FILTERING")
    answers = {"yes": True}
    chat = AgentChatController(lambda page: host.insertItem(0, page, "AGENT"), Plugin(), host,
                               ask_user=lambda title, text: answers["yes"])
    chat.open_settings = lambda: False
    chat._settings_dialog = lambda: False
    host.show()
    panel = chat.panel

    def settings(**changes):
        values = dict(preset="anthropic", model="test-model", base_url=provider.url, consent=True, authcfg=authcfg,
                      consent_target=target_of("anthropic", provider.url),
                      key_target=target_of("anthropic", provider.url), tool_families=False,
                      enabled_sources=("osm_tiles",))
        values.update(changes)
        save_settings(AgentSettings(**values))
        chat._refresh_ready()
        chat.new_conversation()

    def ask(text):
        panel.input.setText(text)
        panel.input.returnPressed.emit()
        return wait(lambda: not panel._working, 20)

    def empty_project(**changes):
        iface.newProject(False)
        spin(0.4)
        settings(**changes)

    # 1. Act, a basemap enabled (5.1.4): the data of a source the user ticked comes without a question, so the
    # zoom adds the basemap itself, then zooms; undoing the turn takes both back.
    empty_project()
    provider.reset((200, {}, tool_turn("zoom_to", ZOOM, "toolu_z0")), (200, {}, text_turn("Voici Toulouse.")))
    check("act: the request ends", ask("zoome sur Toulouse"))
    answer = results(provider).get("toolu_z0", ("", True))
    check("act: the zoom adds the basemap enabled itself, and says so", not answer[1] and "OpenStreetMap" in answer[0]
          and "undoing the turn removes it" in answer[0], answer)
    spin(1.0)
    check("act: one layer, the basemap, and the map keeps Toulouse a second later",
          [layer.name() for layer in QgsProject.instance().mapLayers().values()] == ["OpenStreetMap"]
          and on_toulouse(), view())
    chat._on_undo()
    spin(0.5)
    check("act: undoing the turn takes the basemap and the CRS back",
          not QgsProject.instance().mapLayers() and QgsProject.instance().crs().authid() == "EPSG:4326", view())

    # 1b. Always ask for add_basemap (Tools tab): the zoom says what is needed, and the model does it once asked.
    empty_project(tool_rules='{"add_basemap": "ask"}')
    before = iface.mapCanvas().extent().toString(1)
    provider.reset((200, {}, tool_turn("zoom_to", ZOOM, "toolu_z1")),
                   (200, {}, tool_turn("add_basemap", {"platform": "osm_tiles"}, "toolu_b1")),
                   (200, {}, tool_turn("zoom_to", ZOOM, "toolu_z2")),
                   (200, {}, text_turn("Voici Toulouse.")))
    check("asked: the request ends", ask("zoome sur Toulouse"))
    told = results(provider)
    first = told.get("toolu_z1", ("", False))
    check("asked: the zoom on an empty map does not claim a view, it names the basemap to add first",
          first[1] and "no layer" in first[0] and "add_basemap" in first[0] and "osm_tiles" in first[0], first)
    check("asked: the basemap the user said yes to is added, then the zoom goes", not told.get("toolu_b1", ("", 1))[1]
          and not told.get("toolu_z2", ("", 1))[1], told)
    spin(1.0)
    check("asked: one layer, the basemap, and the map keeps Toulouse a second later",
          [layer.name() for layer in QgsProject.instance().mapLayers().values()] == ["OpenStreetMap"]
          and on_toulouse(), f"{before} -> {view()}")
    check("asked: the project took the CRS of its first layer", QgsProject.instance().crs().authid() == "EPSG:3857",
          view())
    chat._on_undo()
    spin(0.5)
    check("asked: undoing the turn takes the basemap and the CRS back",
          not QgsProject.instance().mapLayers() and QgsProject.instance().crs().authid() == "EPSG:4326", view())

    # 2. add_basemap allowed always (Tools tab): the zoom adds it itself and says so in one sentence.
    empty_project(tool_rules='{"add_basemap": "allow"}')
    provider.reset((200, {}, tool_turn("zoom_to", ZOOM, "toolu_z3")), (200, {}, text_turn("Voici Toulouse.")))
    check("allowed: the request ends", ask("zoome sur Toulouse"))
    answer = results(provider).get("toolu_z3", ("", True))
    check("allowed: the zoom succeeds and tells the basemap it added", not answer[1] and "OpenStreetMap" in answer[0]
          and "undoing the turn removes it" in answer[0], answer)
    spin(1.0)
    check("allowed: the map shows Toulouse over the basemap", on_toulouse() and len(QgsProject.instance().mapLayers())
          == 1, view())
    layer = next(iter(QgsProject.instance().mapLayers().values()), None)
    check("allowed: the basemap keeps its attribution", layer is not None
          and "OpenStreetMap" in " ".join(layer.metadata().rights()), layer and layer.metadata().rights())
    chat._on_undo()
    spin(0.5)
    check("allowed: undoing the turn takes the basemap and the CRS back",
          not QgsProject.instance().mapLayers() and QgsProject.instance().crs().authid() == "EPSG:4326", view())
    chat._on_redo()
    spin(0.5)
    check("allowed: redoing the turn brings the basemap and its CRS back",
          len(QgsProject.instance().mapLayers()) == 1 and QgsProject.instance().crs().authid() == "EPSG:3857", view())

    # 3. The basemap and the zoom in one answer of the model: the zoom is not undone by QGIS a moment later.
    empty_project(tool_rules='{"add_basemap": "allow"}')
    provider.reset((200, {}, tools_turn(("add_basemap", {"platform": "osm_tiles"}), ("zoom_to", ZOOM))),
                   (200, {}, text_turn("Voici Toulouse.")))
    check("one answer: the request ends", ask("ajoute OpenStreetMap et zoome sur Toulouse"))
    told = results(provider)
    check("one answer: both calls succeed, the zoom is not cut short", told and not any(error for _, error in told.values())
          and "interrupted" not in json.dumps(told), told)
    spin(1.0)
    check("one answer: the map keeps Toulouse a second later", on_toulouse(), view())

    # 4. No basemap enabled: nothing is added, nothing claimed, and the way to the sources is named.
    empty_project(enabled_sources=())
    before = iface.mapCanvas().extent().toString(1)
    provider.reset((200, {}, tool_turn("zoom_to", ZOOM, "toolu_z4")), (200, {}, text_turn("Pas de couche.")))
    check("no source: the request ends", ask("zoome sur Toulouse"))
    answer = results(provider).get("toolu_z4", ("", False))
    check("no source: the zoom fails and says to add a layer or enable a basemap", answer[1]
          and "no layer" in answer[0] and "show_settings_link" in answer[0], answer)
    check("no source: no layer added, the map not moved", not QgsProject.instance().mapLayers()
          and iface.mapCanvas().extent().toString(1) == before, view())

    # 5. Propose: the zoom the user said yes to does not add a basemap behind their back.
    empty_project(tool_rules='{"add_basemap": "allow"}')
    chat._on_posture_changed("propose")
    provider.reset((200, {}, tool_turn("zoom_to", ZOOM, "toolu_z5")), (200, {}, text_turn("Il faut un fond.")))
    check("propose: the request ends", ask("zoome sur Toulouse"))
    answer = results(provider).get("toolu_z5", ("", False))
    check("propose: nothing added, the basemap to add is named for the user to confirm", answer[1]
          and "add_basemap" in answer[0] and not QgsProject.instance().mapLayers(), answer)
    chat._on_posture_changed("act")

    # 7. An extent without its CRS (review of #672): read in the CRS the map had, not in the Web Mercator of the
    # basemap; the basemap is a step of its own (card, history, recipe), and the recipe replays on an empty project.
    empty_project(tool_rules='{"add_basemap": "allow"}')
    provider.reset((200, {}, tool_turn("zoom_to", {"extent_wkt": TOULOUSE}, "toolu_z7")),
                   (200, {}, tool_turn("save_recipe", {"name": "Toulouse"}, "toolu_r7")),
                   (200, {}, text_turn("Voici Toulouse.")))
    check("no crs: the request ends", ask("zoome sur Toulouse et garde-le en recette"))
    answer = results(provider).get("toolu_z7", ("", True))
    spin(1.0)
    check("no crs: the degrees asked are read as degrees, the map shows Toulouse", not answer[1] and on_toulouse(),
          f"{answer} {view()}")
    check("no crs: the card of the thread says the basemap was added",
          "Basemap added: OpenStreetMap" in panel.thread.toPlainText(), panel.thread.toPlainText()[-300:])
    from filter_mate.adapters.agent.recipes_store import read_recipes
    from filter_mate.adapters.agent.turn_checkpoint import TurnCheckpoint
    steps = TurnCheckpoint.turns()[-1]["steps"] if TurnCheckpoint.turns() else []
    check("no crs: the history of the turn lists the basemap as its own step", "Basemap added: OpenStreetMap" in steps,
          steps)
    recipe = next((item for item in read_recipes() if item["name"] == "Toulouse"), None)
    kept = [(step["tool"], step["arguments"].get("crs")) for step in (recipe or {}).get("steps", [])]
    check("no crs: the recipe keeps the basemap, then the zoom with the CRS it was asked in",
          kept == [("add_basemap", None), ("zoom_to", "EPSG:4326")], kept)
    QgsProject.instance().removeAllMapLayers()
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    spin(0.5)
    check("recipe: its run on an empty project ends", recipe is not None and chat.run_recipe(recipe["id"]) is not False)
    wait(lambda: not chat._replaying, 20)
    spin(1.0)
    check("recipe: the basemap comes back and the map shows Toulouse",
          [layer.name() for layer in QgsProject.instance().mapLayers().values()] == ["OpenStreetMap"]
          and on_toulouse(), view())

    # 8. A CRS the user set on the empty project: the answer says the basemap changed it, the undo puts it back.
    iface.newProject(False)
    spin(0.4)
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    spin(0.4)
    settings(tool_rules='{"add_basemap": "allow"}')
    provider.reset((200, {}, tool_turn("zoom_to", ZOOM, "toolu_z8")), (200, {}, text_turn("Voici Toulouse.")))
    check("user crs: the request ends", ask("zoome sur Toulouse"))
    answer = results(provider).get("toolu_z8", ("", True))
    spin(1.0)
    check("user crs: the answer says the project CRS went from EPSG:2154 to EPSG:3857", not answer[1]
          and "from EPSG:2154 to EPSG:3857" in answer[0] and on_toulouse(), f"{answer} {view()}")
    chat._on_undo()
    spin(0.5)
    check("user crs: undoing the turn puts EPSG:2154 back", not QgsProject.instance().mapLayers()
          and QgsProject.instance().crs().authid() == "EPSG:2154", view())

    # 9. A project whose layers cannot be drawn: nothing is added, the zoom names them.
    iface.newProject(False)
    spin(0.4)
    table = QgsVectorLayer("None?field=a:integer", "table", "memory")
    broken = QgsVectorLayer(os.path.join(tempfile.mkdtemp(), "missing.gpkg"), "broken", "ogr")
    QgsProject.instance().addMapLayers([table, broken])
    spin(0.4)
    settings(tool_rules='{"add_basemap": "allow"}')
    provider.reset((200, {}, tools_turn(("zoom_to", ZOOM), ("zoom_to", {"layer": "nowhere"}))),
                   (200, {}, text_turn("Rien à montrer.")))
    check("blank map: the request ends", ask("zoome sur Toulouse"))
    told = results(provider)
    area, missing = told.get("toolu_m0", ("", False)), told.get("toolu_m1", ("", False))
    check("blank map: nothing added, and the zoom names the layers that cannot be drawn", area[1]
          and "no layer of the project can be drawn" in area[0] and "'table' have no geometry" in area[0]
          and "the map has no layer" not in area[0]
          and not any(layer.name() == "OpenStreetMap" for layer in QgsProject.instance().mapLayers().values()),
          area)
    check("blank map: a layer not found is said as such", missing[1] and "not found" in missing[0], missing)

    # 10. A bookmark zoom on an empty project: the basemap first, as for zoom_to.
    iface.newProject(False)
    spin(0.4)
    from qgis.core import QgsBookmark, QgsReferencedRectangle, QgsRectangle
    mark = QgsBookmark()
    mark.setName("Capitole")
    mark.setExtent(QgsReferencedRectangle(QgsRectangle(1.40, 43.58, 1.48, 43.62),
                                          QgsCoordinateReferenceSystem("EPSG:4326")))
    QgsProject.instance().bookmarkManager().addBookmark(mark)
    settings(tool_rules='{"add_basemap": "allow"}')
    provider.reset((200, {}, tool_turn("bookmark", {"action": "zoom", "name": "Capitole"}, "toolu_k10")),
                   (200, {}, text_turn("Voici le Capitole.")))
    check("bookmark: the request ends", ask("va au signet Capitole"))
    answer = results(provider).get("toolu_k10", ("", True))
    spin(1.0)
    check("bookmark: the basemap is added first and the map goes to the bookmark", not answer[1]
          and "OpenStreetMap" in answer[0] and on_toulouse(), f"{answer} {view()}")

    # 6. A map with a layer: the zoom is as before, nothing added.
    iface.newProject(False)
    spin(0.4)
    points = QgsVectorLayer("Point?crs=EPSG:2154", "points", "memory")
    feature = QgsFeature()
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(574000, 6280000)))
    points.dataProvider().addFeatures([feature])
    QgsProject.instance().addMapLayer(points)
    spin(0.4)
    settings()
    provider.reset((200, {}, tool_turn("zoom_to", ZOOM, "toolu_z6")), (200, {}, text_turn("Voici Toulouse.")))
    check("with a layer: the request ends", ask("zoome sur Toulouse"))
    answer = results(provider).get("toolu_z6", ("", True))
    spin(0.5)
    check("with a layer: the zoom succeeds, without a note, and adds nothing", not answer[1] and "note" not in answer[0]
          and list(QgsProject.instance().mapLayers()) == [points.id()] and on_toulouse(), f"{answer} {view()}")


def run():
    try:
        main()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    check("no Python exception reached QGIS", not ERRORS, ERRORS)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)


QTimer.singleShot(10 * 60 * 1000, lambda: (print("FAIL watchdog", flush=True), os._exit(2)))
QTimer.singleShot(2000, run)
