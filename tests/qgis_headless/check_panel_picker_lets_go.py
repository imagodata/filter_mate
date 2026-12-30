"""The picker of one feature of a spatial filter, in a panel in view, when its layer leaves the project.

Same harness as check_panel_built_during_removal.py (run by QGIS with --code, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

30/12/2026: up to QGIS 3.44.13 (and in 4.0 and 4.2.0), a QgsFeaturePickerWidget keeps its layer by its address alone. It
reads it there to draw the feature chosen (its conditional style), when the list it was reading arrives, and when it
searches a name typed. The layer was removed, or the project closed, with the panel in view: QGIS 3.22 and 3.28 died, most
often as they drew the panel again. Later versions follow the end of the layer by themselves; they died all the same when
the layer went as the picker read its list (« reading »): the row asked a picker without a layer for its empty entry.

In each scene, on a new project, a panel holds a spatial filter that chooses one feature of « a leaves », and:

- « script », « agent », « tree »: the layer is removed by a script, by the agent, by « Remove Layer » of the Layers panel;
- « close »: the project is closed;
- « reading »: the layer goes as the picker reads its list, right after a click in it (what it reports then was taken for a
  choice); « typed »: a name was just typed; « popup »: its list is open;
- « stage »: the picker reads the copy the row makes of the layer after a pass, which goes with the layer;
- « taken »: the layer leaves the project and is not deleted, as one a task still reads;
- « named »: the widget names the features by an expression of its own. The list of the picker named them as the layer
  does, at first and once the layer was back: QGIS forgets the expression asked before a layer is set.

Then: the picker holds no layer as soon as the removal is over (asked before anything is drawn); the row says its layer is
gone and keeps its choice; QGIS outlives what draws the panel and reads its picker again. The layer comes back under its
own id: the picker lists it again, on the feature chosen.

FM_SCENES=name,name plays only those. Without the fix, QGIS 3.22 and 3.28 die in every scene but « taken » (the last
NOTE of checks.log says where, there may be no FAIL at all). 3.44.15 and 4.4 die in « reading », where the picker was
clicked right before; « close » passes; in « taken » the picker keeps its layer and shows no name; in the others it is
left empty once the layer is back. A whole run is 83 PASS and no FAIL.
"""
import faulthandler
import importlib
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject,
    QgsReadWriteContext, QgsSettings, QgsVectorLayer,
)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QItemSelectionModel, QObject, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QComboBox, QLineEdit
from qgis.PyQt.QtXml import QDomDocument
import qgis.utils

faulthandler.enable()
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
ONLY = [name for name in os.environ.get("FM_SCENES", "").split(",") if name]
START = time.monotonic()
CHOSEN = 7
project = QgsProject.instance()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the picker of a panel whose layer goes",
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


def module(name):
    return importlib.import_module("filter_mate." + name)


def fill(layer, count):
    items = []
    for number in range(1, count + 1):
        item = QgsFeature(layer.fields())
        item.setAttributes([number, f"n{number}"])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(700100 + number, 6599500)))
        items.append(item)
    layer.dataProvider().addFeatures(items)
    layer.updateExtents()
    return layer


def points(name, count):
    return fill(QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=name:string(30)", name, "memory"), count)


def described(layer):
    """What another layer needs to be this one, its id included (QgsMapLayer.setId() is of QGIS 3.38)."""
    document = QDomDocument("layer")
    element = document.createElement("maplayer")
    layer.writeLayerXml(element, document, QgsReadWriteContext())
    document.appendChild(element)
    return document


def start_plugin():
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    project.addMapLayer(points("z stays", 3))
    qgis.utils.updateAvailablePlugins()
    require("FilterMate starts", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("its dock is ready", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                       and plugin.app.dockwidget.widgets_initialized
                                       and len(plugin.app.PROJECT_LAYERS) == 1, 60))
    QTest.qWait(1500)
    return plugin.app


def panel(app, source, target, expression="name"):
    """A panel in view with a spatial filter of ``source`` on ``target``. Returns the panel and the id of its row."""
    model, controller = module("core.modules.model"), app.dockwidget._fm_modules
    made = model.make_module(controller.modules(), "One feature")
    modules = model.with_module(controller.modules(), made)
    row = module("adapters.modules.rows").create_row(
        modules, made["id"], "spatial", layer=source.id(), mode="single_selection", expression=expression,
        targets=[target.id()], settings=dict(geometric_predicates=["Intersect"]))
    controller.save(model.with_row(modules, made["id"], dict(row, chosen=[CHOSEN])))
    app.dockwidget._fm_sections.open_section(model.section_key(made["id"]))
    return controller.tab(made["id"]), row["id"]


def by_script(layer, _row):
    project.removeMapLayer(layer.id())


def as_it_is_read(layer, row):
    listed = row._picker_model()

    def reading():
        if listed.isLoading():
            listed.isLoadingChanged.disconnect(reading)
            QTest.mouseClick(row.control.findChild(QLineEdit), Qt.MouseButton.LeftButton)
            by_script(layer, row)

    listed.isLoadingChanged.connect(reading)
    row._detach()
    row.refill()
    require("reading: the layer went as its list was read", until(lambda: not project.mapLayersByName("a leaves"), 5))


def by_the_agent(layer, _row):
    module("adapters.public_api.project_control").remove_layers([layer.name()])


def by_the_layers_panel(layer, _row):
    view, flags = qgis.utils.iface.layerTreeView(), QItemSelectionModel.SelectionFlag
    view.selectionModel().setCurrentIndex(view.node2index(project.layerTreeRoot().findLayer(layer.id())),
                                          flags.Rows | flags.ClearAndSelect)
    qgis.utils.iface.mainWindow().findChild(QObject, "mActionRemoveLayer").trigger()
    until(lambda: not project.mapLayersByName("a leaves"), 5)


def by_closing(_layer, _row):
    project.clear()


def by_taking(layer, _row):
    KEPT.append(project.takeMapLayer(layer))


def nothing(_row, _combo, _line):
    pass


def type_a_name(_row, _combo, line):
    line.setFocus()
    line.selectAll()
    QTest.keyClicks(line, "n4")


def open_the_list(_row, combo, _line):
    combo.showPopup()
    require("popup: the list is open", until(lambda: combo.view().isVisible(), 5))


def make_a_copy(row, _combo, _line):
    live = row.control.layer()
    row.set_stage('"id" < 40')
    require("stage: the picker reads a copy of its layer", row.control.layer() is not live, row.control.layer())
    QTest.qWait(700)


KEPT = []  # the layers taken out of the project and still alive
SCENES = {  # {key: (what is done just before, how the layer goes)}
    "script": (nothing, by_script),
    "agent": (nothing, by_the_agent),
    "tree": (nothing, by_the_layers_panel),
    "reading": (nothing, as_it_is_read),
    "typed": (type_a_name, by_script),
    "popup": (open_the_list, by_script),
    "stage": (make_a_copy, by_script),
    "taken": (nothing, by_taking),
    "named": (nothing, by_script),
    "close": (nothing, by_closing),
}
NAMED = "'x' || \"name\""  # « named »: not what the layer shows of its features


def names(combo):
    """What the list of a picker shows of its features, after its empty entry."""
    model = combo.model()
    return [model.data(model.index(row, 0)) for row in range(1, model.rowCount())]


def play(key, app):
    before, remove = SCENES[key]
    project.clear()
    QTest.qWait(500)
    source, target, other = points("a leaves", 60), points("b", 5), points("c", 5)
    ids = {layer.id() for layer in (source, target, other)}
    project.addMapLayers([source, target, other])
    require(f"{key}: FilterMate knows the layers", until(lambda: ids <= set(app.PROJECT_LAYERS), 60),
            app.PROJECT_LAYERS.keys())
    QTest.qWait(1000)
    shown = f"xn{CHOSEN}" if key == "named" else f"n{CHOSEN}"
    tab, row_id = panel(app, source, target, NAMED if key == "named" else "name")
    row = tab.control(row_id)
    picker = row.control
    combo, line = picker.findChild(QComboBox), picker.findChild(QLineEdit)
    require(f"{key}: the panel shows the feature chosen of « a leaves »",
            until(lambda: combo.model().rowCount() == 61 and line.text() == shown and picker.isVisible(), 20)
            and picker.layer() is source, (combo.model().rowCount(), line.text(), picker.isVisible(), picker.layer()))
    if key == "named":
        check("named: the list names the features as the widget asks", len(names(combo)) == 60
              and all(name.startswith("xn") for name in names(combo)), names(combo)[:4])
    app.dockwidget.comboBox_filtering_current_layer.setLayer(target)  # the dock shows another one: only the panel is played
    QTest.qWait(1000)
    before(row, combo, line)
    source_id, source_as_it_was = source.id(), described(source)
    log(f"NOTE {key}: « a leaves » goes")
    remove(source, row)
    if key == "close":  # the panels are of the project
        QTest.qWait(1500)
        check("close: QGIS outlives the end of the project, and its panels go", not app.dockwidget._fm_modules.modules()
              and sip.isdeleted(picker), app.dockwidget._fm_modules.modules())
        return
    if key != "taken":
        # A layer QGIS holds by the address of one that is deleted would be read by Python here: QGIS dies, or shows it
        check(f"{key}: the picker holds no layer as soon as the removal is over", project.mapLayer(source_id) is None
              and picker.layer() is not source, (project.mapLayer(source_id), picker.layer()))
    log(f"NOTE {key}: the panel is drawn again")
    QCoreApplication.processEvents()
    QTest.qWait(1500)
    check(f"{key}: the picker holds no layer", picker.layer() is None, picker.layer())
    check(f"{key}: the row says its layer is gone, and keeps its choice", tab.row_error(row_id).isVisible()
          and not picker.isEnabled() and tab.widgets()[0]["chosen"] == [CHOSEN],
          (tab.row_error(row_id).text(), picker.isEnabled(), tab.widgets()[0]))
    log(f"NOTE {key}: another layer is shown, the panel is drawn and its picker read again")
    app.dockwidget.comboBox_filtering_current_layer.setLayer(other)
    row._update_steps()
    app.dockwidget.repaint()
    picker.repaint()
    QTest.qWait(1000)
    check(f"{key}: QGIS outlives it", tab.control(row_id) is row)
    log(f"NOTE {key}: « a leaves » comes back under its id")
    if key == "taken":
        back = KEPT.pop()
    else:
        back = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=name:string(30)", "a leaves", "memory")
        back.readLayerXml(source_as_it_was.documentElement(), QgsReadWriteContext())
        fill(back, 20)
    require(f"{key}: it is the same id", back.id() == source_id and back.isValid(), (back.id(), source_id))
    project.addMapLayer(back)
    now = tab.control(row_id).control
    listed, count = now.findChild(QComboBox).model(), back.featureCount() + 1
    check(f"{key}: the picker lists it again, on the feature chosen", until(  # « stage »: a new copy of it
        lambda: (now.layer() is back or key == "stage" and now.layer() is not None) and now.isEnabled() and listed.rowCount() == count
        and now.findChild(QLineEdit).text() == shown, 10),
        (now.layer(), now.isEnabled(), listed.rowCount(), count, now.findChild(QLineEdit).text()))
    if key == "named":
        back_combo = now.findChild(QComboBox)
        check("named: and once the layer is back", until(lambda: len(names(back_combo)) == 20, 10)
              and all(name.startswith("xn") for name in names(back_combo)), names(back_combo)[:4])


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    QgsSettings().setValue("qgis/askToDeleteLayers", False)  # « Remove 1 legend entry? »
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    app = start_plugin()
    for key in SCENES:
        if not ONLY or key in ONLY:
            play(key, app)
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
