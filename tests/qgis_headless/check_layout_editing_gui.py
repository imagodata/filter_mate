"""Layout editing in the complete plugin, run by QGIS with --code.

Use a disposable --profiles-path, --profile and --noplugins. Set
FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate
copy) and FM_FIXTURES (make_fixtures.py output). No installed plugin is updated.
Results are written to FM_LAYOUT_GUI_WORK/results.json, including source hashes.
"""
import faulthandler
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import Qgis, QgsApplication, QgsProject, QgsProperty, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QSettings, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.utils import iface
import qgis.utils

faulthandler.enable()
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
START = time.monotonic()
HASHES = {}


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "complete plugin with the real QGIS iface",
              "results": RESULTS, "exceptions": ERRORS, "tested_sources_sha256": HASHES,
              "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def check(label, condition, detail=""):
    RESULTS.append({"label": label, "passed": bool(condition), "detail": str(detail)[:500]})
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(f"{'PASS' if condition else 'FAIL'} {label}: {str(detail)[:500]}\n")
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


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    settings.setValue("qgis/digitizing/validate_geometries", 0)
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = False
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    for name in ("filter_mate_dockwidget.py", "ui/controllers/layout_editor.py", "ui/controllers/modules_controller.py",
                 "ui/controllers/widgets_driver.py", "ui/layout/widget_rows.py", "ui/layout/section_panels.py"):
        HASHES[name] = hashlib.sha256((SOURCE / "filter_mate" / name).read_bytes()).hexdigest()
    manifest = json.loads((Path(os.environ["FM_FIXTURES"]) / "manifest.json").read_text(encoding="utf-8"))
    project = QgsProject.instance()
    source = QgsVectorLayer(manifest["zones"] + "|layername=zones", "zones", "ogr")
    project.addMapLayer(source)
    iface.setActiveLayer(source)
    require("real persistent source fixture", source.isValid() and source.featureCount() == 5)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads with iface", qgis.utils.loadPlugin("filter_mate")
            and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None
            and plugin.app.dockwidget is not None and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    require("fixture registered by the real app", until(lambda: source.id() in plugin.app.PROJECT_LAYERS
            and dock.current_layer is source and idle()))
    QTest.qWait(2500)  # let deferred startup restores finish before editing values
    require("shared layout editor installed", getattr(dock, "_fm_layout_editor", None) is not None)
    editor, controller = dock._fm_layout_editor, dock._fm_modules
    sections, panels = dock._fm_sections, dock._fm_panels
    from filter_mate.core.modules import kinds, model
    from filter_mate.adapters.modules import layout_store
    from filter_mate.ui.controllers.exploring_tool_choice import BUTTONS

    module = model.make_module([], "Layout full plugin")
    row = kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id=source.id(), layer_name=source.name(),
                                       title="fid", field="fid"), minimum=1, maximum=5)
    controller.save(model.with_row([module], "m1", dict(row, low=3)))
    control = controller.tab("m1").control("m1.w1")
    spin, shape = dock.mQgsDoubleSpinBox_filtering_buffer_value, dock.comboBox_filtering_buffer_type
    segments, override = dock.mQgsSpinBox_filtering_buffer_segments, dock.mPropertyOverrideButton_filtering_buffer_value_property
    sections.open_section("filtering")
    dock.pushButton_checkable_filtering_geometric_predicates.setChecked(True)
    dock.pushButton_checkable_filtering_buffer_value.setChecked(True)
    spin.setValue(25)
    segments.setValue(8)
    override.setToProperty(QgsProperty.fromExpression('"fid" * 3'))
    expected_shape = shape.currentIndex()
    expected_selection = source.selectedFeatureIds()
    native_button = editor.rows["filtering.buffer"].button
    tasks, subsets = [], []
    dock.launchingTask.connect(tasks.append)
    source.subsetStringChanged.connect(lambda: subsets.append(source.subsetString()))
    before_subset = source.subsetString()
    require("editing starts in the complete plugin", editor.begin())
    editor.move_row("filtering.buffer", "module_m1", 0)
    editor.move_row("m1.w1", "exporting", 0)
    panels.detach("module_m1")
    editor.undo()
    editor.redo()
    holder = editor.rows["filtering.buffer"].holder
    check("complete native buffer identity, values and expression survive moves and history",
          editor.rows["filtering.buffer"].button is native_button and all(holder.isAncestorOf(w)
          for w in (spin, shape, segments, override)) and spin.value() == 25 and segments.value() == 8
          and shape.currentIndex() == expected_shape and override.toProperty().expressionString() == '"fid" * 3')
    check("borrowed module row keeps its original owner and control",
          editor.rows["m1.w1"].owner == "module_m1" and controller.tab("m1").control("m1.w1") is control)
    for command in ("filter", "export", "unfilter", "undo", "redo"):
        dock.launchTaskEvent(True, command)
    check("editing blocks every business task in the real dock", not tasks and not subsets)
    check("layout operations preserve real layer selection and subset", source.subsetString() == before_subset
          and source.selectedFeatureIds() == expected_selection)
    editor.finish()
    panels.attach_all()
    sections.open_section("module_m1")
    controller.section_opened("module_m1")
    require("original Filter button serves the custom tab", until(lambda: dock.pushButton_action_filter.isEnabled()
            and controller.active_id() == "m1"))
    dock.pushButton_action_filter.click()
    require("explicit Filter click runs the real module engine", until(lambda: source.featureCount() == 3
            and controller._feedback is None), detail=source.subsetString())
    result = controller.run("m1", "unfilter")
    check("explicit Unfilter restores the real layer", result is not None and not result.error
          and source.featureCount() == 5)

    # Actual map tool cleanup, with modes retaining their existing states.
    sections.open_section("filtering")
    iface.setActiveLayer(source)
    require("vector rail ready", until(lambda: dock._controller_integration.coverage_controller.rail().rail_kind() == "vector"))
    zone = dock._controller_integration.coverage_controller.rail()._tool_button(BUTTONS["vector"]["zone"])
    zone.setChecked(True)
    tool = iface.mapCanvas().mapTool()
    require("vector interactive tool starts", zone.isChecked() and tool is not None)
    link = dock.pushButton_checkable_exploring_linking_widgets
    follow = dock.pushButton_checkable_exploring_tracking
    modes = link.isChecked(), follow.isChecked()
    editor.begin()
    editor.set_exploring_tools("vector", ["zone", "link", "follow", "more"], ["reset", "zoom"])
    check("hiding a map tool really releases it", zone.isHidden() and not zone.isChecked()
          and iface.mapCanvas().mapTool() is not tool)
    check("hidden vector modes retain their states", (link.isChecked(), follow.isChecked()) == modes)
    editor.abandon()
    check("discard restores vector button visibility", not zone.isHidden())

    raster = QgsRasterLayer(manifest["dem"], "dem", "gdal")
    from qgis.core import QgsPointCloudLayer, QgsProviderRegistry
    cloud = QgsPointCloudLayer(manifest["las"], "cloud", "pdal") if "pdal" in QgsProviderRegistry.instance().providerList() else (
        QgsPointCloudLayer(manifest["ept"], "cloud", "ept"))
    for kind, layer in (("raster", raster), ("point_cloud", cloud)):
        require(f"real {kind} fixture", layer.isValid())
        project.addMapLayer(layer)
        iface.setActiveLayer(layer)
        coverage = dock._controller_integration.coverage_controller
        require(f"complete plugin displays the {kind} rail", until(lambda: coverage.active_layer is layer
                and coverage.rail().rail_kind() == kind and idle()))
        editor.begin()
        editor.set_exploring_tools(kind, ["zoom", "more"], ["reset", "zoom"])
        check(f"{kind} project visibility reaches the real buttons", all(coverage.rail()._tool_button(BUTTONS[kind][name]).isHidden()
              for name in ("zoom", "more")))
        editor.finish()

    require("business tasks settle before persistence", until(idle))
    saved_layout = layout_store.read(project)[0]
    filename = WORK / "full-plugin.qgz"
    require("complete plugin project saves", project.write(filename.as_posix()), project.error())
    require("complete plugin project reloads", project.read(filename.as_posix()), project.error())
    check("complete plugin restores the saved placement", layout_store.read(project)[0] == saved_layout
          and editor.host_of("filtering.buffer") == "module_m1")
    project.clear()
    check("complete plugin clear leaves an independent empty layout", layout_store.read(project)[1] == 0
          and editor.exploring_hidden("vector") is None)
    check("no unhandled Python exception", not ERRORS, ERRORS[:1])
    plugin.unload()
    check("complete plugin unloads", True)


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
    check("watchdog", False, "The full plugin recipe exceeded six minutes")
    os._exit(2)


QTimer.singleShot(6 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
