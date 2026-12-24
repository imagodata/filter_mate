"""The widgets of a point cloud in a custom panel, in the complete plugin, run by QGIS with --code.

Same harness as check_panel_duos.py, plus FM_CLOUD, the path of a .copc.laz with a Classification that QGIS reads whole
(about a million points at most). What it holds:

- a list of classes is drawn as in EXPLORING: the colour, the name, a bar and the points of each; none kept is all;
- the name of the cloud is at the right of the card, with the drawing of a point cloud;
- a choice waits for Filter, which writes the filter of the cloud; Unfilter, Undo and Redo go with it;
- a range of the elevation and the classes are one filter; the widgets of the vector layers of the panel are theirs;
- EXPLORING says the filter of the panel, and its live preview is taken back before the panel filters, or is
  deleted;
- the form offers the point cloud, its attributes, and only the widgets it takes;
- saved and opened again, the panel shows what it filtered; the cloud gone, the widget says it.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointCloudLayer, QgsPointXY, QgsProject, QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QComboBox
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
CLOUD = os.environ["FM_CLOUD"]
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()
TYPES = ("cafe", "bar", "museum", "atm")
COUNTS = (24, 12, 8, 4)


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the widgets of a point cloud in a custom panel",
              "results": RESULTS, "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def check(label, condition, detail=""):
    RESULTS.append({"label": label, "passed": bool(condition), "detail": str(detail)[:800]})
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(f"{'PASS' if condition else 'FAIL'} {label}" + (f": {str(detail)[:800]}" if not condition else "")
                     + "\n")
    save_report()
    return bool(condition)


def require(label, condition, detail=""):
    if not check(label, condition, detail):
        raise RuntimeError(label)


def exception(kind, value, tb, *_args, **_kwargs):
    ERRORS.append("".join(traceback.format_exception(kind, value, tb)))
    save_report()


def until(condition, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        QTest.qWait(50)
    return False


def idle():
    return not [task for task in QgsApplication.taskManager().activeTasks()
                if task.description().startswith("FilterMate")]


def settle(wait=150):
    QTest.qWait(wait)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


def places(name="places"):
    """A GeoPackage of 48 places: a type (24 cafe, 12 bar, 8 museum, 4 atm), stars 1 to 48, half of each type old.
    Not on one line: QGIS 4.4.0 stops on a C++ error when it reprojects an extent without a height, and says so in a
    dialog that waits for a click."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer"
                            "&field=old:integer", name, "memory")
    features, number = [], 0
    for kind, count in zip(TYPES, COUNTS):
        for index in range(count):
            number += 1
            item = QgsFeature(memory.fields())
            item.setAttributes([number, kind, number, index % 2])
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000 + number % 5)))
            features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / f"{name}.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def rows_of(control):
    """``[(code, name, count written, kept)]`` of a list of classes."""
    listed = control.values
    role = int(Qt.ItemDataRole.UserRole)
    return [(listed.item(row).data(role), listed.item(row).data(role + 3), listed.item(row).data(role + 4),
             listed.item(row).checkState() == Qt.CheckState.Checked) for row in range(listed.count())]


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    SHOTS.mkdir(parents=True, exist_ok=True)
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = False
    if os.environ.get("FM_DARK"):  # the same recipe, for its captures
        config["APP"]["DOCKWIDGET"]["COLORS"]["ACTIVE_THEME"]["value"] = "dark"
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project = QgsProject.instance()
    vector = places()
    project.addMapLayer(vector)
    cloud = QgsPointCloudLayer(CLOUD, "LiDAR", "copc")
    require("the point cloud opens", cloud.isValid(), CLOUD)
    project.addMapLayer(cloud)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.modules import store
    from filter_mate.adapters.modules.cloud_rows import points
    from filter_mate.core.modules import model
    from filter_mate.core.modules.errors import WidgetError
    from filter_mate.ui.widgets.class_rows import ClassRows
    require("QGIS reads the classes of the cloud", until(lambda: points(cloud, "Classification"), 60))

    def click(key):
        QTest.mouseClick(sections.view.row.chip(key), Qt.MouseButton.LeftButton)
        settle(250)

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    def control(module, kind, field=""):
        row = next(row for item in store.read_modules(project) if item["id"] == module for row in item["rows"]
                   if row["kind"] == kind and (not field or row["field"] == field))
        return modules.tab(module).control(row["id"]), row
    bar = {name: getattr(dock, button) for name, button in
           dict(filter="pushButton_action_filter", undo="pushButton_action_undo_filter",
                redo="pushButton_action_redo_filter", unfilter="pushButton_action_unfilter").items()}

    def press(name):
        QTest.mouseClick(bar[name], Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(600)

    def keep(module, code):
        """A click on the row of a class, as the pointer does."""
        listed = control(module, "values")[0].values
        for row in range(listed.count()):
            if listed.item(row).data(Qt.ItemDataRole.UserRole) == code:
                listed.scrollToItem(listed.item(row))
                QTest.mouseClick(listed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 listed.visualItemRect(listed.item(row)).center())
                settle(700)
                return
        raise LookupError(code)

    def criteria():
        """The choices the band of the two panels names."""
        from filter_mate.ui.controllers.panel_criteria import PanelCriteria
        return [item.text for found in PanelCriteria(modules).every().values() for item in found]

    qgis.utils.iface.mainWindow().resize(1580, 960)
    qgis.utils.iface.setActiveLayer(vector)
    settle(600)

    # --- a list of classes ------------------------------------------------------------------------------------------
    panel = modules.create("LiDAR", widget=dict(kind="values", layer=cloud.id(), field="Classification"))
    key = model.section_key(panel)
    settle(1200)
    listed, row = control(panel, "values")
    total = points(cloud, "Classification")
    check("its classes are the ones of the cloud", row["values"] == sorted(total), (row["values"], total))
    check("it is named Classes", row["title"] == "Classes", row["title"])
    check("drawn as in EXPLORING", isinstance(listed.values, ClassRows), type(listed.values).__name__)
    check("with the points of each", sum(total.values()) == cloud.pointCount() and listed.values.most() == max(
        total.values()) and all(said for _code, _name, said, _kept in rows_of(listed)), rows_of(listed))
    check("none tinted: nothing is chosen", not any(kept for *_rest, kept in rows_of(listed)), rows_of(listed))
    holder = modules.tab(panel)._views[row["id"]][3]
    check("its card says the cloud", (holder.layer_tag.name(), holder.layer_tag._icon) == ("LiDAR", "layer_cloud")
          and not holder.layer_tag.isHidden(), (holder.layer_tag.name(), holder.layer_tag._icon))
    shot("01_classes.png")
    code = max((code for code in total if code != max(total, key=total.get)), key=total.get)
    other = min(total, key=total.get)
    keep(panel, code)
    listed, row = control(panel, "values")
    check("a click keeps one class", row["chosen"] == [code] and [item[0] for item in rows_of(listed) if item[3]] == [code],
          (row["chosen"], rows_of(listed)))
    check("and filters nothing yet", cloud.subsetString() == "", cloud.subsetString())
    check("Filter waits for it", bar["filter"].isEnabled() and not bar["undo"].isEnabled(), bar["filter"].isEnabled())
    from filter_mate.adapters.qgis.point_cloud_classes import class_name
    check("the band names it", criteria() == [class_name(code)], criteria())
    shot("02_one_class.png")
    press("filter")
    one = cloud.subsetString()
    check("Filter writes the filter of the cloud", "Classification" in one and str(code) in one, one)
    listed, row = control(panel, "values")
    check("its bars stay those of the whole cloud", points(cloud, "Classification") == total
          and listed.values.most() == max(total.values()), points(cloud, "Classification"))
    shot("03_filtered.png")
    keep(panel, other)
    press("filter")
    two = cloud.subsetString()
    check("another class is added to it", str(other) in two and two != one, two)
    press("undo")
    check("Undo goes back one step, the choice waits again", cloud.subsetString() == one and bar["filter"].isEnabled()
          and control(panel, "values")[1]["chosen"] == sorted((code, other)),
          (cloud.subsetString(), control(panel, "values")[1]["chosen"]))
    press("redo")
    check("Redo gives it back", cloud.subsetString() == two, cloud.subsetString())
    press("unfilter")
    check("Unfilter shows the whole cloud", cloud.subsetString() == "", cloud.subsetString())
    for kept in list(control(panel, "values")[1]["chosen"]):
        if len(control(panel, "values")[1]["chosen"]) < len(total):
            keep(panel, kept)
    listed, row = control(panel, "values")
    check("the last class left, none kept is all of them", row["chosen"] == row["values"]
          and not any(item[3] for item in rows_of(listed)), (row["chosen"], rows_of(listed)))

    # --- a range ----------------------------------------------------------------------------------------------------
    modules.save_widget(panel, dict(kind="range", layer=cloud.id(), field="Z"))
    settle(800)
    ranged, row = control(panel, "range")
    stats = cloud.statistics()
    check("a range takes the extremes of the elevation", (row["minimum"], row["maximum"]) == (stats.minimum("Z"), stats.maximum("Z"))
          and row["title"] == "Z", row)
    middle = round((row["minimum"] + row["maximum"]) / 2, 1)
    ranged.low.setValue(middle)
    ranged.flush()
    settle(500)
    keep(panel, code)
    press("filter")
    both = cloud.subsetString()
    check("the classes and the elevation are one filter", "Classification" in both and "Z" in both and "and" in both.lower(),
          both)
    shot("04_classes_and_range.png")
    press("unfilter")

    # --- with a vector layer of the same panel ----------------------------------------------------------------------
    modules.save_widget(panel, dict(kind="values", layer=vector.id(), field="type", title="Types"))
    settle(800)
    types = control(panel, "values", "type")[0]
    for index in range(types.values.count()):
        if types.values.item(index).data(Qt.ItemDataRole.UserRole) != "bar":
            types.values.item(index).setCheckState(Qt.CheckState.Unchecked)
    types.flush()
    settle(500)
    press("filter")
    check("one click filters the two layers", vector.featureCount() == 12 and cloud.subsetString() == both,
          (vector.featureCount(), cloud.subsetString()))
    shot("05_two_layers.png")
    modules.act(panel, "unfilter")
    settle(1200)
    check("and Unfilter both", vector.featureCount() == 48 and cloud.subsetString() == "",
          (vector.subsetString(), cloud.subsetString()))

    # --- EXPLORING follows ------------------------------------------------------------------------------------------
    coverage = dock._controller_integration.coverage_controller
    press("filter")
    click("exploring")
    qgis.utils.iface.setActiveLayer(cloud)
    settle(1500)
    strip = coverage._extras._strip
    check("EXPLORING says the filter of the panel", strip.isVisible() and str(strip.value()), (strip.caption(), strip.value()))
    shot("06_exploring.png")
    click(key)
    qgis.utils.iface.setActiveLayer(cloud)
    press("unfilter")
    # the live preview of EXPLORING is a filter of the cloud too: taken back before the panel filters
    click("exploring")
    for rowed in range(coverage._pc_panel._classes_list.count()):
        item = coverage._pc_panel._classes_list.item(rowed)
        if item.data(Qt.ItemDataRole.UserRole) == other:
            item.setCheckState(Qt.CheckState.Checked)
    settle(500)
    coverage._apply_point_cloud_preview()
    check("EXPLORING previews its own choice", str(other) in cloud.subsetString(), cloud.subsetString())
    click(key)
    press("filter")
    check("the panel filters without the preview", cloud.subsetString() == both, cloud.subsetString())
    qgis.utils.iface.setActiveLayer(cloud)
    press("unfilter")
    check("and leaves nothing of it", cloud.subsetString() == "", cloud.subsetString())

    # --- refused, in the words of the user --------------------------------------------------------------------------
    for label, description in (
            ("a chart of a cloud is refused", dict(kind="chart", layer=cloud.id(), field="Classification")),
            ("a list of elevations too", dict(kind="values", layer=cloud.id(), field="Z")),
            ("an attribute it has not", dict(kind="range", layer=cloud.id(), field="Nothing"))):
        try:
            modules.save_widget(panel, description)
            check(label, False, "accepted")
        except WidgetError as exc:
            check(label, str(exc).strip() and "Traceback" not in str(exc), exc)

    # --- the form ---------------------------------------------------------------------------------------------------
    from filter_mate.ui.dialogs.module_editor import WidgetEditor
    form = WidgetEditor(project=project, default_layer=vector.id())
    index = form.layer.findData(cloud.id())
    check("the form offers the point cloud", index > 0, index)
    form.layer.setCurrentIndex(index)
    settle(200)
    enabled = [form.kind.itemData(n) for n in range(form.kind.count()) if form.kind.model().item(n).isEnabled()]
    check("and the three widgets it takes", enabled == ["range", "values", "cloud_cut"], enabled)

    def lines():  # the list the form shows: a line for the kinds it merges (core/modules/catalogue.py)
        return [form.entry.itemData(n) for n in range(form.entry.count()) if form.entry.model().item(n).isEnabled()]
    check("the list shown offers these three, and greys the others", lines() == ["range", "pick", "cloud_cut"],
          lines())
    combo = form.field.findChild(QComboBox)
    offered = [combo.itemText(n) for n in range(combo.count())]
    check("with its attributes", "Classification" in offered and "Z" in offered and "X" not in offered, offered)
    form.field.setField("Classification")
    settle(100)
    check("a class is a list", form.kind.currentData() == "values" and form.is_valid(), form.kind.currentData())
    form.field.setField("Z")
    settle(100)
    check("an elevation is a range", form.kind.currentData() == "range" and form.is_valid(), form.kind.currentData())
    form.layer.setCurrentIndex(form.layer.findData(vector.id()))
    settle(100)
    enabled = [form.kind.itemData(n) for n in range(form.kind.count()) if form.kind.model().item(n).isEnabled()]
    check("back on a vector layer, every widget of features is offered",
          enabled == ["range", "values", "pick", "period", "record", "results", "spatial", "stat", "summary",
                      "chart"], enabled)
    check("and the list shown offers its six lines for them: « Choose » stands for a list and values to tick",
          lines() == ["range", "pick", "results", "spatial", "stat", "chart"], lines())
    form.close()
    form.deleteLater()

    # --- deleted during a preview of EXPLORING: its filter goes, the end of the preview brings none back -------------
    ghost = modules.create("Ghost", widget=dict(kind="values", layer=cloud.id(), field="Classification"))
    settle(1200)
    click(model.section_key(ghost))
    keep(ghost, code)
    press("filter")
    filtered = cloud.subsetString()
    click("exploring")
    qgis.utils.iface.setActiveLayer(cloud)
    settle(800)
    for rowed in range(coverage._pc_panel._classes_list.count()):
        item = coverage._pc_panel._classes_list.item(rowed)
        if item.data(Qt.ItemDataRole.UserRole) == other:
            item.setCheckState(Qt.CheckState.Checked)
    settle(500)
    coverage._apply_point_cloud_preview()
    previewed = cloud.subsetString()
    modules.delete(ghost)
    settle(800)
    coverage._stop_preview(cloud)
    settle(300)
    check("a panel deleted during a preview takes its filter with it", filtered and previewed != filtered
          and cloud.subsetString() == "", (filtered, previewed, cloud.subsetString()))
    click(key)

    # --- saved and opened again -------------------------------------------------------------------------------------
    press("filter")
    held = cloud.subsetString(), control(panel, "values", "Classification")[1]["chosen"]
    path = str(WORK / "lidar.qgz")
    require("the project is saved", project.write(path))
    project.clear()
    settle(1500)
    require("and opened again", project.read(path))
    settle(3000)
    cloud = next(layer for layer in project.mapLayers().values() if layer.name() == "LiDAR")
    from filter_mate.adapters.qgis import point_cloud_layer_adapter as reader
    require("with its cloud", until(lambda: points(cloud, "Classification"), 60),
            (cloud.isValid(), cloud.subsetString(), str(getattr(cloud, "statisticsCalculationState", lambda: None)()),
             cloud.statistics().sampledPointsCount(), [str(key) for key in reader._reading], list(reader._failed),
             [str(key) for key in reader._whole]))
    click(key)
    settle(1500)
    listed, row = control(panel, "values", "Classification")
    check("the cloud keeps its filter", cloud.subsetString() == held[0] and held[0], (cloud.subsetString(), held[0]))
    check("the panel its classes", row["chosen"] == held[1] and isinstance(listed.values, ClassRows)
          and [item[0] for item in rows_of(listed) if item[3]] == held[1], (row["chosen"], rows_of(listed)))
    check("and their points", until(lambda: modules.tab(panel).control(row["id"]).values.most() == max(total.values()), 10),
          points(cloud, "Classification"))
    check("those of the whole cloud, though QGIS read it through its filter",
          sum(points(cloud, "Classification").values()) == cloud.pointCount(), points(cloud, "Classification"))
    qgis.utils.iface.setActiveLayer(cloud)
    press("unfilter")
    check("which it still unfilters", cloud.subsetString() == "", cloud.subsetString())
    shot("07_opened_again.png")

    # --- the cloud goes ---------------------------------------------------------------------------------------------
    project.removeMapLayer(cloud.id())
    settle(1500)
    error = modules.tab(panel).row_error(row["id"])
    check("the cloud gone, its widget says so", error.isVisible() and "no longer" in error.text(), error.text())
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
    check("watchdog", False, "The recipe exceeded five minutes")
    os._exit(2)


QTimer.singleShot(5 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
