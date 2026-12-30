"""The panel of a raster or of a point cloud built while QGIS removes the layer shown before it.

Same harness as check_layer_batch_removal.py (run by QGIS with --code, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE), plus
FM_FIXTURES, the folder make_fixtures.py wrote (its point cloud).

29/12/2026: ``project.removeMapLayer()`` of the layer shown (a script, another extension, the agent) turns the dock to the
next one within ``layersWillBeRemoved``. The first raster or point cloud of the session builds its panel then, whose list
of terrain models read the layers of the project, the one leaving among them, and connected itself to the removal too
late to hear of that one: it kept a layer QGIS deleted right after, and QGIS died when it read that one, to measure the
list or at a later removal, which reads them all.

In each scene, a new FilterMate (the panel is built once by session) shows « a leaves », which sorts before the others, and
the layer goes:

- « raster », « cloud »: the next one is a raster, a point cloud;
- « several »: it goes with the raster next, a point cloud follows;
- « group »: it goes with a vector layer and the only raster, which the dock shows on its way to the vector layer left;
- « agent »: the agent removes it;
- « companion »: another extension takes it away in a slot of ``layerWillBeRemoved(str)``, when « z stays » goes;
- « active »: « z stays » goes, and another extension makes a raster active in that same slot;
- « clear »: a witness, the project is closed with a raster in it, and another project is filled;
- « vector »: a witness, it goes with the vector layer next, another follows, and the raster is picked later;
- « tree »: a witness, « Remove Layer » of the Layers panel, which turns the dock to the next layer before the removal.

Then: the dock shows the next layer as soon as the removal is over; the list holds the layers of the project and only
them; QGIS outlives the removal of the others, one by one, and the list still follows the project. Without the fix, QGIS
reads a deleted layer: it dies there or later, or lives on with a wrong list, by the luck of the memory; the first seven
scenes fail every time, the witnesses never.

« prefix » is another story: the panel is there, a raster goes whose id begins the one of the raster chosen (ids given by
hand, or by a tool). The first fix asked QGIS to take out a layer QGIS had taken out already, and lost the other one.

« left_out » is another one (30/12/2026): the rasters GDAL reads from a tile service are not offered as terrain models. QGIS
keeps them by their addresses: once removed, they hid the terrain models added next that took the address of one. A NOTE
says how many did, by the luck of the memory: without the fix, « the terrain models added next are all offered » fails
only when one did. Those added once the panel was built were offered: without the fix, the two checks about tiles added
later fail every time.

« stuck » (30/12/2026) joins the two: a raster of tiles goes, and two terrain models come before it in the list whose
ids begin with its own, in capitals. QGIS takes one of them out and kept the row of the raster it deletes, as in its own
lists. Left out by its address, that row was not offered; told again which layers to leave out, without that one, QGIS
offered it and died as it drew the list. The list now takes that row out itself. Then tiles come and go: QGIS reads every
row of the list to find theirs.

FM_SCENES=name,name plays only those. When QGIS dies, the last NOTE of checks.log says where, and there may be no FAIL at
all: a whole run is 134 PASS and no FAIL, 114 before QGIS 3.26 (FilterMate takes no point cloud there: « cloud » and
« several » are not played, a NOTE says so).
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointCloudLayer, QgsPointXY,
    QgsProject, QgsRasterLayer, QgsSettings, QgsVectorLayer,
)
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QItemSelectionModel, QObject, QSettings, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QWidget
import qgis.utils

faulthandler.enable()
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
FIXTURES = Path(os.environ["FM_FIXTURES"])
RESULTS, ERRORS = [], []
ONLY = [name for name in os.environ.get("FM_SCENES", "").split(",") if name]
POINT_CLOUD_MIN_VERSION = 32600  # filtermate_core/domain/point_cloud_support.py
START = time.monotonic()
project = QgsProject.instance()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "a panel built while a layer is removed",
              "results": RESULTS, "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def log(line):
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")


def check(label, condition, detail=""):
    RESULTS.append({"label": label, "passed": bool(condition), "detail": str(detail)[:800]})
    log(f"{'PASS' if condition else 'FAIL'} {label}" + (f": {str(detail)[:800]}" if not condition else ""))
    save_report()
    return bool(condition)


def require(label, condition, detail=""):
    if not check(label, condition, detail):
        raise RuntimeError(label)


def exception(kind, value, tb, *_args, **_kwargs):
    ERRORS.append("".join(traceback.format_exception(kind, value, tb)))
    save_report()


def until(condition, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        QTest.qWait(50)
    return False


def points(name):
    layer = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=name:string(30)", name, "memory")
    item = QgsFeature(layer.fields())
    item.setAttributes([1, name])
    item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(700100, 6599500)))
    layer.dataProvider().addFeatures([item])
    layer.updateExtents()
    return layer


def raster(name):
    return QgsRasterLayer(str(FIXTURES / "dem.tif"), name)


def tiles(name):
    return QgsRasterLayer("""<GDAL_WMS><Service name="TMS"><ServerUrl>http://127.0.0.1:9/${z}/${x}/${y}.png</ServerUrl></Service>
        <DataWindow><UpperLeftX>-20037508.34</UpperLeftX><UpperLeftY>20037508.34</UpperLeftY>
        <LowerRightX>20037508.34</LowerRightX><LowerRightY>-20037508.34</LowerRightY><TileLevel>3</TileLevel>
        <TileCountX>1</TileCountX><TileCountY>1</TileCountY><YOrigin>top</YOrigin></DataWindow><Projection>EPSG:3857</Projection>
        <BlockSizeX>256</BlockSizeX><BlockSizeY>256</BlockSizeY><BandsCount>3</BandsCount><Timeout>1</Timeout></GDAL_WMS>""", name)


def cloud(name):
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    return QgsPointCloudLayer(manifest["ept"], name, "ept")


def start_plugin(running=False):
    """A new FilterMate, on a new project. Returns its app."""
    if running:
        require("FilterMate is unloaded", qgis.utils.unloadPlugin("filter_mate"))
        QTest.qWait(500)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        project.clear()
        QTest.qWait(500)
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    project.addMapLayers([points("y stays"), points("z stays")])
    qgis.utils.updateAvailablePlugins()
    require("FilterMate starts", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("its dock is ready", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                       and plugin.app.dockwidget.widgets_initialized
                                       and len(plugin.app.PROJECT_LAYERS) == 2, 60))
    QTest.qWait(1500)
    return plugin.app


def coverage_panel(app):
    return app.dockwidget.findChild(QWidget, "widget_point_cloud_exploring_panel")


def terrain_list(app):
    (combo,) = coverage_panel(app).findChildren(QgsMapLayerComboBox)
    return combo


def listed(app):
    """(rows of the list besides the empty one, a deleted layer has one too; the rasters it offers)"""
    combo = terrain_list(app)
    rows = combo.model().sourceModel().rowCount() - 1
    if rows > project.count():  # the name of a deleted layer is not to be read: QGIS would die of the bench
        return rows, None
    return rows, sorted(combo.itemText(row).split(" [")[0] for row in range(combo.count()) if combo.itemText(row))


def right(app):
    rasters = sorted(layer.name() for layer in project.mapLayers().values() if isinstance(layer, QgsRasterLayer))
    return (project.count(), rasters)


def shown(app):
    layer = app.dockwidget.current_layer
    return layer.name() if layer is not None and not sip.isdeleted(layer) else None


def by_script(layers):
    project.removeMapLayers([layer.id() for layer in layers])


def by_the_agent(layers):
    from filter_mate.adapters.public_api.project_control import remove_layers
    remove_layers([layer.name() for layer in layers])


def by_a_companion(layers):
    _with_z_stays("companion", lambda: by_script(layers))


def by_the_next_made_active(_layers):
    _with_z_stays("active", lambda: qgis.utils.iface.setActiveLayer(project.mapLayersByName("b")[0]))


def _with_z_stays(key, act):
    """« z stays » is removed, and the slot of another extension on ``layerWillBeRemoved(str)`` does something of its own."""
    gone = project.mapLayersByName("z stays")[0].id()
    app = qgis.utils.plugins["filter_mate"].app

    def slot(layer_id):
        if layer_id == gone:
            act()
            # Built later, at the next turn of the loop, the panel would prove nothing here
            check(f"{key}: the panel of the raster is built within that slot", coverage_panel(app) is not None)

    project.layerWillBeRemoved[str].connect(slot)
    try:
        project.removeMapLayer(gone)
    finally:
        project.layerWillBeRemoved[str].disconnect(slot)


def by_closing(_layers):
    project.clear()


def by_the_layers_panel(layers):
    view = qgis.utils.iface.layerTreeView()
    flags = QItemSelectionModel.SelectionFlag
    for layer in layers:
        view.selectionModel().setCurrentIndex(view.node2index(project.layerTreeRoot().findLayer(layer.id())),
                                              flags.Rows | (flags.ClearAndSelect if layer is layers[0] else flags.Select))
    QTest.qWait(500)
    qgis.utils.iface.mainWindow().findChild(QObject, "mActionRemoveLayer").trigger()
    until(lambda: not project.mapLayersByName("a leaves"), 5)


SCENES = {  # {key: (the layers besides « a leaves », how many of them go with it, how, the one shown next)}
    "raster": ((("b", raster), ("c", points)), 0, by_script, "b"),
    "cloud": ((("b", cloud), ("c", raster)), 0, by_script, "b"),
    "several": ((("b", raster), ("c", cloud), ("d", raster)), 1, by_script, "c"),
    "group": ((("b", points), ("c", raster), ("d", points)), 2, by_script, "d"),
    "agent": ((("b", raster), ("c", points)), 0, by_the_agent, "b"),
    "companion": ((("b", raster), ("c", points)), 0, by_a_companion, "b"),
    "active": ((("b", raster), ("c", points)), 0, by_the_next_made_active, "b"),
    "clear": ((("b", raster), ("c", points)), 2, by_closing, None),
    "vector": ((("b", points), ("c", points), ("d", raster)), 1, by_script, "c"),
    "tree": ((("b", raster), ("c", points)), 0, by_the_layers_panel, "b"),
}


def play(key, app):
    others, along, remove, following = SCENES[key]
    layers = [points("a leaves")] + [make(name) for name, make in others]
    require(f"{key}: the layers are read", all(layer.isValid() for layer in layers), [layer.name() for layer in layers])
    project.addMapLayers(layers)
    ids = {layer.id() for layer in layers}
    require(f"{key}: FilterMate knows them", until(lambda: ids <= set(app.PROJECT_LAYERS), 60), app.PROJECT_LAYERS.keys())
    QTest.qWait(1000)
    combo = app.dockwidget.comboBox_filtering_current_layer
    combo.setLayer(layers[0])
    qgis.utils.iface.setActiveLayer(layers[0])
    require(f"{key}: « a leaves » is shown, no raster panel is built yet",
            until(lambda: shown(app) == "a leaves", 10) and coverage_panel(app) is None, (shown(app), coverage_panel(app)))
    QTest.qWait(700)
    log(f"NOTE {key}: the removal")
    remove(layers[:1 + along])
    QCoreApplication.processEvents()
    if following is not None:
        check(f"{key}: the dock shows the next layer as soon as the removal is over", shown(app) == following, shown(app))
    QTest.qWait(2000)
    if following is None:
        project.addMapLayers([points("e"), raster("f"), points("g")])
        until(lambda: len(app.PROJECT_LAYERS) == 3, 30)
        QTest.qWait(1000)
    if coverage_panel(app) is None:  # « vector », « clear »: the panel comes with the raster picked
        (first,) = [layer for layer in project.mapLayers().values() if isinstance(layer, QgsRasterLayer)]
        combo.setLayer(first)
        QTest.qWait(1000)
    check(f"{key}: the list of terrain models holds the layers of the project, and only them", listed(app) == right(app),
          (listed(app), right(app)))
    for layer in sorted(project.mapLayers().values(), key=lambda layer: layer.name(), reverse=True)[:-1]:
        log(f"NOTE {key}: « {layer.name()} » goes in its turn")
        project.removeMapLayer(layer.id())
        QTest.qWait(500)
    check(f"{key}: QGIS outlives the removal of the others", project.count() == 1)
    project.addMapLayer(raster("terrain"))
    QTest.qWait(1500)
    check(f"{key}: the list follows the project", listed(app) == right(app), (listed(app), right(app)))


def given_ids(key, layers):
    """The layers in the project, under the ids asked: {id: layer}. QGIS reads an id of more than ten characters only."""
    project.addMapLayers(list(layers.values()))
    path = WORK / f"{key}.qgs"  # QgsMapLayer.setId() is of QGIS 3.38: a project file gives the ids in every version
    require(f"{key}: the project is written", project.write(str(path)))
    text = path.read_text(encoding="utf-8")
    for layer_id, layer in layers.items():
        text = text.replace(layer.id(), layer_id)
    path.write_text(text, encoding="utf-8")
    require(f"{key}: it is read again, with its ids", project.read(str(path)) and set(layers) <= set(project.mapLayers()),
            list(project.mapLayers()))


def play_prefix(app):
    """The raster chosen has the id « terrain_model_2019 », and « terrain_model » goes."""
    layers = {"terrain_model": raster("model"), "terrain_model_2019": raster("model of 2019")}
    given_ids("prefix", layers)
    require("prefix: FilterMate knows them", until(lambda: set(layers) <= set(app.PROJECT_LAYERS), 60),
            app.PROJECT_LAYERS.keys())
    QTest.qWait(1500)
    app.dockwidget.comboBox_filtering_current_layer.setLayer(project.mapLayer("terrain_model_2019"))
    require("prefix: the raster panel is built", until(lambda: coverage_panel(app) is not None, 10))
    terrain_list(app).setLayer(project.mapLayer("terrain_model_2019"))
    log("NOTE prefix: « terrain_model » goes")
    project.removeMapLayer("terrain_model")
    QTest.qWait(1000)
    check("prefix: the list of terrain models holds the layers of the project, and only them", listed(app) == right(app),
          (listed(app), right(app)))
    chosen = terrain_list(app).currentLayer()
    check("prefix: the raster chosen is still chosen", chosen is not None and chosen.id() == "terrain_model_2019",
          chosen.id() if chosen is not None else None)


def play_left_out(app):
    """Rasters of tiles are there as the panel is built, another comes; terrain models take the place of the first ones."""
    left_out = [tiles(f"tiles {number}") for number in range(20)]
    require("left_out: the tiles are read", all(layer.isValid() for layer in left_out), [layer.name() for layer in left_out])
    project.addMapLayers([raster("model"), *left_out])
    require("left_out: FilterMate knows the model", until(
        lambda: project.mapLayersByName("model")[0].id() in app.PROJECT_LAYERS, 60), app.PROJECT_LAYERS.keys())
    QTest.qWait(1500)
    app.dockwidget.comboBox_filtering_current_layer.setLayer(project.mapLayersByName("model")[0])
    require("left_out: the raster panel is built", until(lambda: coverage_panel(app) is not None, 10))
    check("left_out: rasters of tiles are not offered as terrain models", listed(app)[1] == ["model"], listed(app))
    project.addMapLayer(tiles("late tiles"))
    QTest.qWait(500)
    check("left_out: nor is one added later", listed(app)[1] == ["model"], listed(app))
    log("NOTE left_out: ten tiles go one by one, a model comes each time, then ten go at once and ten models come")
    models, taken = [], 0
    for leaving in (*([layer] for layer in left_out[:10]), left_out[10:]):
        addresses = {sip.unwrapinstance(layer) for layer in leaving}
        project.removeMapLayers([layer.id() for layer in leaving])
        coming = [raster(f"model {len(models) + number:02}") for number in range(len(leaving))]
        project.addMapLayers(coming)
        taken += sum(sip.unwrapinstance(layer) in addresses for layer in coming)
        models += coming
    log(f"NOTE left_out: {taken} of the 20 models took the address of a raster of tiles removed right before")
    QTest.qWait(1500)
    offered = listed(app)[1]
    check("left_out: the terrain models added next are all offered",
          offered is not None and {"model", *(layer.name() for layer in models)} <= set(offered), listed(app))
    check("left_out: and still no tiles", offered is not None and not [name for name in offered if "tiles" in name],
          listed(app))
    late = project.mapLayersByName("late tiles")[0]
    address = sip.unwrapinstance(late)
    project.removeMapLayer(late.id())
    after = raster("model after")
    project.addMapLayer(after)
    log(f"NOTE left_out: the tiles added later go, a model comes: it took their address: {sip.unwrapinstance(after) == address}")
    QTest.qWait(1000)
    check("left_out: the terrain model that comes once the tiles added later are gone is offered",
          listed(app)[1] == sorted(["model", "model after", *(layer.name() for layer in models)]), listed(app))


def play_stuck(app):
    """Tiles go, two terrain models before them in the list have ids that begin with theirs, in capitals."""
    layers = {"tiles_of_a_town": tiles("gone"), "TILES_OF_A_TOWN_1": raster("model 1"), "TILES_OF_A_TOWN_2": raster("model 2")}
    given_ids("stuck", layers)
    require("stuck: FilterMate knows the models", until(
        lambda: {"TILES_OF_A_TOWN_1", "TILES_OF_A_TOWN_2"} <= set(app.PROJECT_LAYERS), 60), app.PROJECT_LAYERS.keys())
    QTest.qWait(1500)
    app.dockwidget.comboBox_filtering_current_layer.setLayer(project.mapLayer("TILES_OF_A_TOWN_1"))
    require("stuck: the raster panel is built", until(lambda: coverage_panel(app) is not None, 10))
    combo = terrain_list(app)
    check("stuck: the tiles are not offered as a terrain model", listed(app) == (project.count(), ["model 1", "model 2"]),
          listed(app))
    log("NOTE stuck: « gone » goes")
    project.removeMapLayer("tiles_of_a_town")
    rows = combo.model().sourceModel().rowCount() - 1
    log(f"NOTE stuck: the project has {project.count()} layers, the list keeps {rows} rows; its entries are read")

    def offered():  # a deleted layer offered is read here
        return [name for name in (combo.itemText(row).split(" [")[0] for row in range(combo.count())) if name]

    check("stuck: the row of the raster deleted is out of the list, with « model 1 » that QGIS took out of it",
          rows == project.count() - 1 and offered() == ["model 2"], (rows, project.count(), offered()))
    log("NOTE stuck: the popup of the list opens")
    QTest.qWait(500)
    combo.showPopup()
    QTest.qWait(1000)
    combo.hidePopup()
    QTest.qWait(500)
    check("stuck: QGIS outlives the list drawn", True)
    log("NOTE stuck: tiles come")
    late = tiles("late tiles")
    project.addMapLayer(late)
    QTest.qWait(500)
    check("stuck: tiles added next are not offered", offered() == ["model 2"], offered())
    log("NOTE stuck: and go, QGIS reads every row of the list")
    project.removeMapLayer(late.id())
    QTest.qWait(500)
    check("stuck: QGIS outlives the next removal", offered() == ["model 2"], offered())


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    QgsSettings().setValue("qgis/askToDeleteLayers", False)  # « Remove 1 legend entry? »
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    for kind in ("RASTER", "POINT_CLOUD"):
        config["APP"]["OPTIONS"][kind]["enabled"]["value"] = True
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    played = 0
    alone = {"prefix": play_prefix, "left_out": play_left_out, "stuck": play_stuck}
    for key in [key for key in (*SCENES, *alone) if not ONLY or key in ONLY]:
        others = SCENES[key][0] if key in SCENES else ()
        if Qgis.QGIS_VERSION_INT < POINT_CLOUD_MIN_VERSION and any(make is cloud for _name, make in others):
            log(f"NOTE {key}: not played, FilterMate takes no point cloud before QGIS 3.26 ({Qgis.QGIS_VERSION})")
            continue
        app = start_plugin(running=played > 0)
        play(key, app) if key in SCENES else alone[key](app)
        played += 1
    check("no exception", not ERRORS, ERRORS[:2])


def run():
    try:
        main()
    except Exception:
        exception(*sys.exc_info())
        check("recipe completed", False, ERRORS[-1])
    save_report()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if RESULTS and all(item["passed"] for item in RESULTS) and not ERRORS else 1)


def watchdog():
    check("watchdog", False, "The recipe exceeded eight minutes")
    os._exit(2)


QTimer.singleShot(8 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
