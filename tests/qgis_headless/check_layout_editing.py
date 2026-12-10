"""Real PyQGIS layout components and .qgz persistence, without installing FilterMate.

Run with a QGIS Python, outside pytest (whose conftest simulates QGIS):
    python check_layout_editing.py --work-dir /tmp/fm-layout-recipe

Uses the repository's .ui, native QGIS widgets, section/panel/module controllers,
and real project storage. The surrounding dock is a test host, not the complete
plugin or its processing engine. All settings, logs and projects stay in work-dir.
"""
import argparse
import faulthandler
import hashlib
import json
import os
from pathlib import Path
import sys
import traceback
from types import SimpleNamespace


def check_panel_options(dock, editor, source, project, check):
    """Real edit sessions and layer resolution; option persistence callbacks are recorded by a small API host."""
    import copy
    from filter_mate.adapters.public_api import panel_options

    calls = []
    exports = {"DATATYPE_TO_EXPORT": "GPKG", "HAS_DATATYPE_TO_EXPORT": False}
    props = {source.id(): {"exploring": {}, "filtering": {"buffer_value": 0.0}}}
    record = lambda *args, **kwargs: calls.append((args, kwargs))
    api = SimpleNamespace(
        widgets_initialized=True, _fm_layout_editor=editor, isVisible=dock.isVisible,
        current_layer=source, PROJECT_LAYERS=props, project_props={"EXPORTING": exports},
        CONFIG_DATA={"CURRENT_PROJECT": {"EXPORTING": exports}}, widgets={},
        settingLayerVariable=SimpleNamespace(emit=record), resettingLayerVariable=SimpleNamespace(emit=record),
        current_layer_changed=record, _synchronize_layer_widgets=record,
        exporting_populate_combobox=record, set_exporting_properties=record, setProjectVariablesEvent=record)

    def held(call):
        try:
            call()
        except ValueError as exc:
            return getattr(exc, "busy", False) is True and "rearranging" in str(exc)
        return False

    layer_change = [{"layer": source.id(), "filtering": {"buffer_value": 100}}]
    layer_undo = {"values": {"filtering": {"buffer_value": 0}}}
    export_change = {"datatype_to_export": "GeoJSON"}
    export_undo = {"values": {"EXPORTING": {"DATATYPE_TO_EXPORT": "GPKG"}}}
    check("options: real FILTERING session starts", editor.begin_panel("filtering"))
    before = copy.deepcopy(props)
    check("options: current-layer reload waits for FILTERING", held(
        lambda: panel_options.set_layer_options(api, layer_change, project=project)))
    check("options: a refused layer call changed and saved nothing", props == before and not calls)
    check("options: layer undo leaves the edited panel", not panel_options.restore_layer_state(
        api, source.id(), layer_undo, project=project) and props == before and not calls)
    changed = panel_options.set_export_options(api, export_change, project=project)
    check("options: EXPORTING stays live during FILTERING editing", changed["changed"]["datatype_to_export"] == "GeoJSON")
    check("options: FILTERING session finishes", editor.finish())
    check("options: real EXPORTING session starts", editor.begin_panel("exporting"))
    before = copy.deepcopy(exports)
    calls.clear()
    check("options: export changes wait for EXPORTING", held(
        lambda: panel_options.set_export_options(api, {"batch_zip": True}, project=project)))
    check("options: export undo leaves the edited panel", not panel_options.restore_export_state(api, export_undo)
          and exports == before and not calls)
    changed = panel_options.set_layer_options(api, layer_change, project=project)
    check("options: FILTERING stays live during EXPORTING editing", changed["shown_in_panel"]
          and props[source.id()]["filtering"]["buffer_value"] == 100)
    check("options: reads remain available during editing", isinstance(panel_options.layer_options(api, source.id(), project), dict)
          and isinstance(panel_options.export_options(api, project), dict))
    check("options: EXPORTING session finishes", editor.finish())
    changed = panel_options.set_export_options(api, {"batch_zip": True}, project=project)
    check("options: export changes resume after Done", changed["changed"]["batch_zip"] is True)
    dock._fm_sections.open_section("filtering")


def main(work):
    work.mkdir(parents=True, exist_ok=True)
    for key, folder in (("QGIS_CUSTOM_CONFIG_PATH", "profile"), ("QGIS_AUTH_DB_DIR_PATH", "auth"),
                        ("FILTERMATE_LOG_DIR", "logs"), ("CPL_TMPDIR", "tmp"),
                        ("TEMP", "tmp"), ("TMP", "tmp"), ("TMPDIR", "tmp")):
        target = work / folder
        target.mkdir(exist_ok=True)
        os.environ[key] = str(target)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    sys.dont_write_bytecode = True
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root.parent))
    tested_sources = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in (
        "ui/controllers/layout_editor.py", "ui/controllers/modules_controller.py",
        "ui/controllers/widgets_driver.py", "ui/layout/widget_rows.py", "ui/layout/exploring_layout.py",
        "ui/controllers/coverage_dock_extras.py", "ui/controllers/exploring_tool_choice.py", "ui/styles/mockup_design.py",
        "core/modules/panel_layout.py", "adapters/modules/layout_store.py",
        "adapters/public_api/operations.py", "adapters/public_api/panel_options.py")}

    from qgis.core import Qgis, QgsApplication, QgsProject, QgsProperty, QgsPropertyDefinition, QgsVectorLayer
    from qgis.PyQt import uic
    from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt
    from qgis.PyQt.QtGui import QIcon
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QDockWidget, QMainWindow

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    for scope in (QSettings.Scope.UserScope, QSettings.Scope.SystemScope):
        QSettings.setPath(QSettings.Format.IniFormat, scope, str(work / "profile"))
    app = QgsApplication([], True, str(work / "profile"))
    QCoreApplication.setOrganizationName("FilterMateLayoutRecipe")
    QCoreApplication.setApplicationName("layout-editing")
    app.initQgis()
    print(f"Runtime QGIS {Qgis.QGIS_VERSION}; Python {sys.version.split()[0]}", flush=True)

    from filter_mate.adapters.modules import layout_store, store
    from filter_mate.core.modules import kinds, model
    from filter_mate.ui.controllers.exploring_tool_choice import LAYOUT_BUTTONS, SHORTCUTS
    from filter_mate.ui.controllers.layout_editor import LayoutEditor
    from filter_mate.ui.controllers.modules_controller import ModulesController
    from filter_mate.ui.controllers.widgets_driver import install_widgets_driver
    from filter_mate.ui.layout.dock_chrome import install_dock_chrome
    from filter_mate.ui.layout.mockup_layout import align_key_columns, merge_buffer_rows
    from filter_mate.ui.layout.section_panels import SectionPanels
    from filter_mate.ui.widgets.custom_widgets import QgsCheckableComboBoxLayer

    results, errors, tasks = [], [], []

    def check(label, condition):
        results.append({"label": label, "passed": bool(condition)})
        print(f"{'PASS' if condition else 'FAIL'} {label}", flush=True)

    def exception(kind, value, tb):
        errors.append("".join(traceback.format_exception(kind, value, tb)))
        print(errors[-1], flush=True)

    sys.excepthook = exception

    def pump():
        for _ in range(8):
            app.processEvents()
            QTest.qWait(10)

    project = QgsProject.instance()
    vector_path = work / "source.geojson"
    vector_path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [number, number]},
         "properties": {"n": number}} for number in (1, 2, 3)]}), encoding="utf-8")
    source = QgsVectorLayer(str(vector_path), "Source", "ogr")
    project.addMapLayer(source)
    source.setSubsetString('"n" >= 2')
    source.selectByIds([next(source.getFeatures()).id()])
    subset, selection = source.subsetString(), source.selectedFeatureIds()
    subset_events = []
    source.subsetStringChanged.connect(lambda: subset_events.append(True))
    check("persistent vector fixture", source.isValid() and source.featureCount() == 2)

    module = model.make_module([], "Borrowed rows")
    row = kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id=source.id(),
                                       layer_name=source.name(), title="n", field="n"), minimum=0, maximum=10)
    modules = model.with_row([module], "m1", dict(row, low=2))
    store.write_modules(modules, project)
    print("SETUP module project storage ready", flush=True)

    form, _base = uic.loadUiType(str(root / "filter_mate_dockwidget_base.ui"))
    print("SETUP native form compiled", flush=True)

    class Dock(QDockWidget, form):
        def select_tabTools_index(self, *_args):
            pass

        def launchTaskEvent(self, *args):
            tasks.append(args)

    window = QMainWindow()
    dock = Dock(window)
    dock.setupUi(dock)
    print("SETUP native form instantiated", flush=True)
    dock.CONFIG_DATA = json.loads((root / "config/config.default.json").read_text(encoding="utf-8"))
    dock._icon_manager = SimpleNamespace(dockwidget=dock, is_dark_mode=False,
                                        set_button_icon=lambda button, *_args: button.setIcon(QIcon()))
    for section, name in (("filtering", "checkableComboBoxLayer_filtering_layers_to_filter"),
                          ("exporting", "checkableComboBoxLayer_exporting_layers")):
        widget = QgsCheckableComboBoxLayer(getattr(dock, section.upper()))
        widget.setObjectName(name)
        getattr(dock, f"verticalLayout_{section}_values").insertWidget(1 if section == "filtering" else 0, widget)
        setattr(dock, name, widget)
    check("native buffer rows merged", merge_buffer_rows(dock))
    align_key_columns(dock)
    install_dock_chrome(dock)
    dock._fm_panels = SectionPanels(dock, window)
    driver = install_widgets_driver(dock)
    dock._fm_modules = controller = ModulesController(dock, driver)
    dock._fm_layout_editor = editor = LayoutEditor(dock)
    window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
    window.resize(1100, 900)
    window.show()
    pump()
    check_panel_options(dock, editor, source, project, check)

    spin = dock.mQgsDoubleSpinBox_filtering_buffer_value
    segments = dock.mQgsSpinBox_filtering_buffer_segments
    shape = dock.comboBox_filtering_buffer_type
    override = dock.mPropertyOverrideButton_filtering_buffer_value_property
    shape.addItems(["Round", "Square"])
    shape.setCurrentIndex(1)
    spin.setValue(25)
    segments.setValue(8)
    definition = QgsPropertyDefinition("buffer", "Buffer", QgsPropertyDefinition.Double)
    override.init(0, QgsProperty.fromExpression('"n" * 3'), definition, source)
    value_events = []
    spin.valueChanged.connect(value_events.append)
    control = controller.tab("m1").control("m1.w1")
    button = editor.rows["filtering.buffer"].button
    check("edit session starts", editor.begin())
    editor.move_row("filtering.buffer", "module_m1", 0)
    holder = editor.rows["filtering.buffer"].holder
    check("complete native buffer retains original widgets and expression",
          all(holder.isAncestorOf(widget) for widget in (spin, segments, shape, override))
          and editor.rows["filtering.buffer"].button is button
          and spin.value() == 25 and segments.value() == 8 and shape.currentIndex() == 1
          and override.toProperty().expressionString() == '"n" * 3')
    editor.move_row("m1.w1", "exporting", 0)
    check("borrowed module row keeps its control and owner", controller.tab("m1").control("m1.w1") is control
          and editor.rows["m1.w1"].owner == "module_m1")
    dock._fm_sections.bottom_rail.move("module_m1", 0)
    check("detach mixed tab", dock._fm_panels.detach("module_m1"))
    pump()
    check("detached buffer still has original expression", holder.isAncestorOf(override)
          and override.toProperty().expressionString() == '"n" * 3')
    editor.undo()
    check("undo reattaches the same row", not dock._fm_panels.detached()
          and editor.rows["filtering.buffer"].button is button)
    editor.redo()
    check("redo restores detached group", dock._fm_panels.detached() == ("module_m1",))
    controller.move("m1", "top")
    check("moving a detached tab to the top saves its attached membership",
          "module_m1" in dock._fm_sections.top_rail.sections() and not dock._fm_panels.detached()
          and editor._state["panels"] == [] and layout_store.read(project)[0]["panels"] == [])
    editor.undo()
    check("undo stack change restores the panel and original controls",
          store.read_modules(project)[0]["place"] == "bottom" and dock._fm_panels.detached() == ("module_m1",)
          and editor.rows["filtering.buffer"].button is button and controller.tab("m1").control("m1.w1") is control)
    editor.redo()
    check("redo stack change keeps the top rail and panel state consistent",
          store.read_modules(project)[0]["place"] == "top" and not dock._fm_panels.detached()
          and editor._state["panels"] == [] and editor.rows["filtering.buffer"].button is button)
    check("top module can be detached again", dock._fm_panels.detach("module_m1"))
    check("layout operations leave values, subset and selection untouched", not value_events and not subset_events
          and source.subsetString() == subset and source.selectedFeatureIds() == selection and not tasks)
    for kind in ("vector", "raster", "point_cloud"):
        shortcut = {"vector": "polygon", "raster": "zone", "point_cloud": "profile"}[kind]
        editor.set_exploring_tools(kind, ["zoom", "more"], [shortcut, "reset", "zoom"], shortcuts=("reset", shortcut))
    chooser = editor.show_exploring_tools()
    for kind, shortcut in (("vector", "polygon"), ("raster", "zone"), ("point_cloud", "profile")):
        editor._tool_kind.setCurrentIndex(editor._tool_kind.findData(kind))
        items = {editor._tool_list.item(i).data(Qt.ItemDataRole.UserRole): editor._tool_list.item(i)
                 for i in range(editor._tool_list.count())}
        visible_shortcuts = {key for key in SHORTCUTS[kind] if items[key].checkState() == Qt.CheckState.Checked}
        check(f"{kind} chooser shows all commands and the saved checks", set(items) == set(LAYOUT_BUTTONS[kind])
              and all(not item.icon().isNull() for item in items.values()) and visible_shortcuts == {"reset", shortcut})
    chooser.close()
    group_order = editor.exploring_group_order("vector")[::-1]
    editor.set_exploring_groups("vector", group_order)
    editor.finish()
    spin.setValue(40)
    check("native value signal still connected after reparent", value_events == [40])
    saved_layout = layout_store.read(project)[0]
    saved_modules = store.read_modules(project)
    project_path = work / "layout-a.qgz"
    saved = project.write(project_path.as_posix())
    check("project saved on disk", saved)
    if not saved:
        print(f"PROJECT WRITE ERROR: {project.error()}", flush=True)
        fallback = project.write((work / "diagnostic.qgs").as_posix())
        print(f"DIAGNOSTIC .qgs write: {fallback}; {project.error()}", flush=True)
    reopened = QgsProject()
    check("independent .qgz read", reopened.read(project_path.as_posix()))
    check("mixed rails, detached group, placements and Exploring persist", layout_store.read(reopened)[0] == saved_layout)
    check("business module entry remains independent", store.read_modules(reopened) == saved_modules)
    reopened.setDirty(False)
    check("equivalent layout write stays clean", not layout_store.write(saved_layout, reopened) and not reopened.isDirty())
    reloaded = project.read(project_path.as_posix())
    check("project A reload", reloaded)
    pump()
    check("project reload restores native identity and placement", reloaded and editor.rows["filtering.buffer"].button is button
          and editor.host_of("filtering.buffer") == "module_m1" and not editor.editing)
    groups = dock.verticalLayout_exploring_tabs_content
    check("project reload restores the reordered Exploring group boxes", editor.exploring_group_order("vector") == group_order
          and [groups.itemAt(i).widget().objectName() for i in range(groups.count())
               if groups.itemAt(i).widget() is not None] == group_order)
    check("project reload restores each set of Exploring shortcuts in order",
          all(editor.exploring_order(kind)[0] == shortcut and set(editor.exploring_shortcuts(kind)) == {"reset", shortcut}
              for kind, shortcut in (("vector", "polygon"), ("raster", "zone"), ("point_cloud", "profile"))))
    project.clear()
    pump()
    check("empty project has independent layout and history", editor.host_of("filtering.buffer") == "filtering"
          and not editor.history.undo_stack and editor.exploring_hidden("vector") is None)
    print(f"EMPTY PROJECT STATE: {editor._state!r}; buffer host: {editor.host_of('filtering.buffer')}; "
          f"history: {len(editor.history.undo_stack)}; entry: {layout_store.read(project)!r}", flush=True)
    future = '{"version":42,"data":"future"}'
    project.writeEntry(layout_store.SCOPE, layout_store.KEY, future)
    future_path = work / "layout-future.qgz"
    check("future project saved", project.write(future_path.as_posix()))
    check("future project reopened", project.read(future_path.as_posix()))
    check("future project refuses editing", not editor.begin())
    check("future entry untouched", project.readEntry(layout_store.SCOPE, layout_store.KEY)[0] == future)
    project.clear()
    # Exercise the older-API bridge using real project removal signals. This
    # selects removeAll on a modern runtime; it does not claim to run QGIS 3.22.
    getattr(project, editor._early_project_signal).disconnect(editor._project_clearing)
    editor._early_project_signal = "removeAll"
    project.removeAll.connect(editor._project_clearing)
    project.addMapLayer(QgsVectorLayer(str(vector_path), "Legacy bridge", "ogr"))
    editor.begin()
    editor.set_exploring_tools("vector", ["zoom"])
    project.removeAllMapLayers()
    pump()
    check("removeAll bridge releases its guard after removing layers only",
          not editor._project_changing and editor.exploring_hidden("vector") == {"zoom"} and editor.begin())
    project.clear()
    pump()
    check("removeAll bridge also isolates a cleared project", not editor._project_changing
          and editor.exploring_hidden("vector") is None and layout_store.read(project)[1] == 0)
    check("no task dispatched by restoration", not tasks)
    check("no unhandled Qt/Python exception", not errors)
    editor.teardown()
    controller.teardown()
    driver.teardown()
    dock._fm_panels.shutdown()
    window.close()
    window.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    report = {"qgis": Qgis.QGIS_VERSION, "results": results, "exceptions": errors,
              "tested_sources_sha256": tested_sources,
              "scope": "native UI and controllers with a test dock host; not the complete plugin"}
    (work / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    passed = sum(item["passed"] for item in results)
    print(f"{passed}/{len(results)} passed; report: {work / 'results.json'}", flush=True)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    faulthandler.enable()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        status = main(args.work_dir.resolve())
    except Exception:
        traceback.print_exc()
        status = 1
    # QGIS background jobs may still hold C++ objects; the process owns this isolated runtime.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(status)
