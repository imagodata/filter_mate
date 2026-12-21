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

from qgis.core import Qgis, QgsApplication, QgsFieldProxyModel, QgsProject, QgsProperty, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QSettings, QTimer, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialogButtonBox, QMenu, QProgressBar, QPushButton, QWidget
from qgis.utils import iface
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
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


def filtered(controller, module_id):
    """Filtrer of a panel, to its end: the pass runs on the native engine and reports when its tasks are over.

    Returns:
        The words of the panel once the pass is over, and whether they are an error.
    """
    controller.run(module_id, "filter", confirmed=True)
    until(lambda: controller._pass is None and controller._feedback is None and idle())
    tab = controller.tab(module_id)
    return (tab._status.text(), bool(tab._status.property("error"))) if tab is not None else ("panel gone", True)


def widget_ux(dock, editor, controller):
    """Exercise the editor forms, icons and shared task surface with real QGIS/Qt."""
    from filter_mate.core.domain.exploring_tools import DEFAULT_HIDDEN
    from filter_mate.ui.dialogs.module_editor import WidgetEditor
    from filter_mate.ui.controllers.exploring_tool_choice import LAYOUT_BUTTONS, SHORTCUTS, tool_icon, usual_order

    isolated = QgsProject()
    for name in ("Source", "Target A", "Target B"):
        layer = QgsVectorLayer("Point?field=label:string&field=depth:double", name, "memory")
        isolated.addMapLayer(layer)
    source = isolated.mapLayersByName("Source")[0]
    form = WidgetEditor(parent=dock, project=isolated)
    form.layer.setCurrentIndex(form.layer.findData(source.id()))
    check("every field is offered until a widget is picked, and the field proposes it",
          form.field.filters() == QgsFieldProxyModel.AllTypes and form.field.currentField()[0] == "label"
          and form.kind.currentData() == "values", form.field.currentField())
    form.field.setField("depth")
    check("a numeric field proposes a numeric range", form.kind.currentData() == "range", form.kind.currentData())
    form.kind.setCurrentIndex(form.kind.findData("values"))
    form.kind.setCurrentIndex(form.kind.findData("range"))
    # A range is of numbers or of days, as its field says (core/modules/catalogue.py): both are offered, no text
    check("a range offers the numbers and the dates, and keeps the number it had",
          form.field.filters() == QgsFieldProxyModel.Numeric | QgsFieldProxyModel.Date
          and form.field.currentField()[0] == "depth" and form.kind.currentData() == "range",
          (form.field.currentField(), form.kind.currentData()))
    form.kind.setCurrentIndex(form.kind.findData("stat"))
    form.aggregate.setCurrentIndex(form.aggregate.findData("sum"))
    check("numeric widgets offer numeric fields only",
          form.field.filters() == QgsFieldProxyModel.Numeric and form.field.currentField()[0] == "depth",
          form.field.currentField())
    form.kind.setCurrentIndex(form.kind.findData("spatial"))
    form.display.setField("label")
    check("display expression offers quoted source fields", form.description()["expression"] == '"label"')
    form.display.setField('"label" || \' / \' || "depth"')
    menu = form._targets_menu.menu()
    menu.actions()[0].menu().actions()[0].trigger()
    check("right-click bulk checks target layers without changing representative points",
          len(form.description()["targets"]) == 2 and not form.description()["centroid_targets"])
    menu.actions()[1].menu().actions()[0].trigger()
    check("representative point bulk action is independent", len(form.description()["centroid_targets"]) == 2)
    menu.deleteLater()
    menu = form._predicates_menu.menu()
    menu.actions()[1].trigger()
    check("no predicate is Intersect, as in FILTERING (core/modules/spatial.py): Save stays", form.is_valid())
    menu.actions()[0].trigger()
    check("selecting predicates keeps the form valid and its expression", form.is_valid()
          and form.description()["expression"] == '"label" || \' / \' || "depth"')
    menu.deleteLater()
    form.show()
    QTest.qWait(100)
    form.grab().save(str(WORK / "widget-spatial-form.png"))
    form.close()

    editor.begin()
    dialog = editor.show_exploring_tools()
    for kind in DEFAULT_HIDDEN:
        editor._tool_kind.setCurrentIndex(editor._tool_kind.findData(kind))
        order = tuple(LAYOUT_BUTTONS[kind])
        for dark in (False, True):
            icons = [tool_icon(kind, key, dark) for key in order]
            check(f"{kind} icons exist for every tool in {'dark' if dark else 'light'} mode",
                  all(icon is not None and not icon.isNull() for icon in icons))
        check(f"{kind} chooser has every icon even while another rail is active",
              all(not editor._tool_list.item(n).icon().isNull() for n in range(editor._tool_list.count())))
        editor.set_exploring_tools(kind, order, reversed(order), shortcuts=SHORTCUTS[kind])
        editor._default_tools()
        check(f"{kind} Reset restores the compact default and standard order",
              editor.exploring_hidden(kind) == frozenset(DEFAULT_HIDDEN[kind])
              and SHORTCUTS[kind].keys() <= editor.exploring_layout_hidden(kind)
              and list(editor.exploring_order(kind)) == usual_order(kind))
    dialog.grab().save(str(WORK / "exploring-tools.png"))
    editor.abandon()
    panel_visual_checks(dock, editor, controller)


def linked_panel_checks(dock, source):
    from filter_mate.core.modules import kinds, model
    from filter_mate.core.modules.apply_plan import settings
    editor, controller, project = dock._fm_layout_editor, dock._fm_modules, QgsProject.instance()
    targets = [source.clone(), source.clone()]
    for index, target in enumerate(targets):
        target.setName("Linked target " + str(index))
        project.addMapLayer(target)
    target_ids = [target.id() for target in targets]
    require("linked targets registered", until(lambda: all(t.id() in dock.PROJECT_LAYERS for t in targets) and idle()))
    source_key = next(source.getFeatures())["fid"]
    ids = []
    for index, presentation in enumerate(("groups", "rows")):
        modules = controller.modules()
        module = model.make_module(modules, "Linked " + str(index), layout=presentation)
        row = kinds.get("cross").make(dict(id=module["id"] + ".w1", kind="cross", layer_id=source.id(),
                                          layer_name=source.name(), title="Source", field=""),
                                      key="fid", display='"fid"',
                                      targets=[dict(layer_id=targets[0].id(), layer_name=targets[0].name())])
        controller.save(model.with_row(model.with_module(modules, module), module["id"], dict(row, chosen=[source_key])))
        ids.append(module["id"])
    first, second = [controller.tab(key) for key in ids]
    a, b = [tab.control(tab.widgets()[0]["id"]) for tab in (first, second)]
    require("spatial source choices populate", until(lambda: a.control.getCheckedFeatureIds() == [source_key]
                                                    and b.control.getCheckedFeatureIds() == [source_key]))
    dock._fm_sections.open_section(first.host_id())
    controller.section_opened(first.host_id())
    check("at use time a spatial list offers no setting", a.findChild(QPushButton, "pushButton_cross_options") is None
          and a.findChild(QWidget, "widget_cross_options") is None)
    row_id = first.widgets()[0]["id"]
    dialog = controller.edit_widget(ids[0], row_id)
    require("the editor of a widget opens the session of its panel", dialog is not None
            and editor.is_editing(first.host_id()), editor.editing_host)
    save = dialog.buttons.button(QDialogButtonBox.StandardButton.Save)
    dialog._targets_menu.set_checked(0, False)
    # No layer ticked is no refusal since 20/12/2026: the layers to filter are ticked in the row of the panel, as
    # in FILTERING, and the row says to tick them while it has none (``WidgetForm._validate``)
    check("no target, Save stays: the layers to filter are ticked in the row", save.isEnabled())
    target_item = next(dialog.targets.topLevelItem(n) for n in range(dialog.targets.topLevelItemCount())
                       if dialog.targets.topLevelItem(n).data(0, Qt.ItemDataRole.UserRole) == targets[1].id())
    target_item.setCheckState(0, Qt.CheckState.Checked)
    dialog._predicates_menu.set_checked(0, False)
    check("no predicate is Intersect, Save stays", save.isEnabled())
    predicate = next(dialog.predicates.item(n) for n in range(dialog.predicates.count())
                     if dialog.predicates.item(n).data(Qt.ItemDataRole.UserRole) == "Intersect")
    predicate.setCheckState(Qt.CheckState.Checked)
    dialog.submitted.emit()
    editor.finish()
    check("target edits stay in their own panel", first.widgets()[0]["targets"][0]["layer_id"] == targets[1].id()
          and second.widgets()[0]["targets"][0]["layer_id"] == targets[0].id())
    a = first.control(first.widgets()[0]["id"])
    words, error = filtered(controller, ids[0])
    require("linked panel filters only its chosen target", not error
            and targets[1].featureCount() == 1 and targets[0].featureCount() == 5, words)
    dialog = controller.edit_widget(ids[0], row_id)
    dialog.buffer.setValue(1000)
    dialog.submitted.emit()
    editor.finish()
    a = first.control(first.widgets()[0]["id"])
    words, error = filtered(controller, ids[0])
    require("buffer edit reaches spatial engine without changing the other panel", not error
            and targets[1].featureCount() == 5 and second.widgets()[0]["settings"]["buffer_value"] == 0, words)
    dialog = controller.edit_widget(ids[0], row_id)
    editor.finish()
    check("the end of the session closes the editor of a widget", not dialog.isVisible())
    button, _, _, group = first._views[first.widgets()[0]["id"]]
    check("alone in its card, a spatial filter has no box to tick and no button", not group.isCheckable()
          and first.keys.isHidden())
    controller.save(model.replaced_row(controller.modules(), dict(first.widgets()[0], on=False)))
    button, a = first._views[first.widgets()[0]["id"]][:2]  # its control was made again
    check("one stored off shows its button, to be turned on again", not button.isChecked() and not a.isEnabled()
          and not first.widgets()[0]["on"] and not first.keys.isHidden() and not button.isHidden(),
          (button.isChecked(), a.isEnabled(), first.widgets()[0]["on"], first.keys.isHidden(), button.isHidden()))
    button.click()
    check("and its button turns it on", a.isEnabled() and first.widgets()[0]["on"],
          (a.isEnabled(), first.widgets()[0]["on"]))
    stamp = settings(controller.modules()[-2])
    first._views[first.widgets()[0]["id"]][3].setCollapsed(True)
    check("group collapse is stored without changing filter criteria", controller.modules()[-2]["rows"][0].get("collapsed")
          and settings(controller.modules()[-2]) == stamp)
    first._views[first.widgets()[0]["id"]][3].setCollapsed(False)
    editor.begin_panel(first.host_id())
    # The bar of the session is pinned to the viewport that scrolls the panel, the inspector laid out in the panel.
    check("editing is local to one panel", not a.isEnabled() and b.isEnabled()
          and editor.toolbar.parentWidget() in (first, first.parentWidget())
          and editor.inspector.parentWidget() is first,
          (a.isEnabled(), b.isEnabled(), editor.toolbar.parentWidget(), editor.inspector.parentWidget()))
    kept = second.widgets()[0]
    controller.save(model.replaced_row(controller.modules(), dict(kept, settings=dict(kept["settings"],
                                                                                     buffer_value=250))))
    dock._fm_sections._on_dropped_in(second.host_id(), 0, "top")
    editor.abandon()
    check("discard keeps unrelated values and free panel moves", second.widgets()[0]["settings"]["buffer_value"] == 250
          and controller.modules()[-1]["place"] == "top")
    controller.menu_command(ids[0], "layout_rows")
    check("panel style changes retain the same source control", first.control(first.widgets()[0]["id"]) is a
          and not first._views[first.widgets()[0]["id"]][3].isCheckable())
    editor.undo()
    editor.finish()
    snapshot_path = WORK / "linked-panel-settings.qgz"
    require("linked panel settings save", project.write(str(snapshot_path)))
    snapshot = QgsProject()
    require("linked panel settings reload", snapshot.read(str(snapshot_path)))
    from filter_mate.adapters.modules import store
    stored = {module["id"]: module for module in store.read_modules(snapshot)}
    check("each panel retains its type, targets, predicates and buffer on disk",
          stored[ids[0]]["layout"] == "groups" and stored[ids[0]]["rows"][0]["settings"]["buffer_value"] == 1000
          and stored[ids[1]]["rows"][0]["settings"]["buffer_value"] == 250
          and stored[ids[0]]["rows"][0]["targets"][0]["layer_id"] == targets[1].id())
    check("panel style undo restores groups and values", first._module.get("layout") == "groups"
          and first.widgets()[0]["settings"]["buffer_value"] == 1000 and first.control(first.widgets()[0]["id"]) is a)
    editor.begin_panel(first.host_id())
    QTest.qWait(150)
    first.grab().save(str(WORK / "custom-panel-groups-edit.png"))
    editor.finish()
    project.removeMapLayer(target_ids[1])
    require("removing the selected target invalidates the linked panel", until(lambda: not first.is_valid()))
    check("a stale target cannot launch a filter", controller.run(ids[0], "filter") is None and controller._pass is None)
    for module_id in ids:
        controller.delete(module_id)
    require("linked operations settle", until(idle))
    project.removeMapLayers([key for key in target_ids if project.mapLayer(key) is not None])


def panel_visual_checks(dock, editor, controller):
    check("custom panels contain no internal progress controls",
          all(not tab.findChildren(QProgressBar) for tab in controller._tabs.values()))
    for command, name in (("filter", "pushButton_action_filter"), ("undo", "pushButton_action_undo_filter"),
                          ("redo", "pushButton_action_redo_filter"), ("unfilter", "pushButton_action_unfilter")):
        original = getattr(dock, name)
        check(f"custom panels share the existing {command} button",
              all(tab.buttons[command] is original for tab in controller._tabs.values())
              and len(dock.findChildren(QPushButton, name)) == 1)

    editor.begin_panel("module_m1")
    controller.section_opened("module_m1")
    dock._fm_sections.open_section("module_m1")
    editor._selected = "m1.w1"
    editor._update_inspector()
    dock.setFloating(True)
    for theme in ("default", "dark"):
        dock._theme_manager.set_theme(theme)
        dock.resize(390, 950)
        QTest.qWait(200)
        check(f"{theme} editing commands have icons", all(not button.icon().isNull() for button in (
            editor.toggle, editor.undo_button, editor.redo_button, editor.finish_button)))
        check(f"{theme} layout toggle keeps the title bar footprint", editor.toggle.height() <= 24,
              (editor.toggle.size(), editor.toggle.minimumSize()))
        check(f"{theme} editing toolbar fits the requested narrow width", dock.width() <= 400)
        dock.grab().save(str(WORK / ("layout-edit-" + theme + ".png")))
    dock._theme_manager.set_theme("default")
    dock.setFloating(False)
    editor.abandon()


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
                 "ui/controllers/widgets_driver.py", "ui/controllers/coverage_dock_extras.py", "ui/layout/widget_rows.py", "ui/layout/section_panels.py",
                 "ui/dialogs/module_editor.py", "ui/widgets/checkable_menu.py", "ui/widgets/module_tab.py",
                 "ui/styles/editor_style.py", "ui/styles/mockup_design.py", "resources/styles/mockup.qss",
                 "core/domain/exploring_tools.py", "config/config.default.json", "core/modules/model.py",
                 "core/modules/apply_plan.py", "ui/widgets/spatial_row.py", "ui/widgets/section_rail.py"):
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
    from filter_mate.ui.controllers.exploring_tool_choice import BUTTONS, LAYOUT_BUTTONS, SHORTCUTS

    iface.actionPan().trigger()
    pan = iface.mapCanvas().mapTool()
    dock.pushButton_checkable_exploring_selecting.setChecked(True)
    check("selection sync keeps the current map tool", iface.mapCanvas().mapTool() is pan)
    dock.pushButton_checkable_exploring_selecting.setChecked(False)
    for button_name in ("finish_button", "abandon_button"):
        require("scoped EXPLORING editing starts", editor.begin_panel("exploring"))
        check("EXPLORING page and exit controls stay enabled", dock.frame_exploring.isEnabled()
              and editor.finish_button.isEnabled() and editor.abandon_button.isEnabled())
        check("fresh edit session greys Undo and Redo in place", not editor.undo_button.isHidden()
              and not editor.undo_button.isEnabled() and not editor.redo_button.isEnabled())
        QTest.mouseClick(getattr(editor, button_name), Qt.MouseButton.LeftButton)
        check(f"real click on {button_name} exits scoped editing", not editor.editing)

    module = model.make_module([], "Layout full plugin")
    row = kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id=source.id(), layer_name=source.name(),
                                       title="fid", field="fid"), minimum=1, maximum=5)
    controller.save(model.with_row([module], "m1", dict(row, low=3)))
    widget_ux(dock, editor, controller)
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
    require("native row moves into custom panel", editor.move_row("filtering.buffer", "module_m1", 0))
    require("custom row moves into native panel", editor.move_row("m1.w1", "exporting", 0))
    require("mixed panel detaches", panels.detach("module_m1"))
    editor.undo()
    editor.redo()
    holder = editor.rows["filtering.buffer"].holder
    # With the cards, what few filters need of a buffer is in « More options », edited or not.
    native = dock._fm_native
    rare = native.filtering.options if native.cards else holder
    check("complete native buffer identity, values and expression survive moves and history",
          editor.rows["filtering.buffer"].button is native_button and holder.isAncestorOf(spin)
          and all(rare.isAncestorOf(w) for w in (shape, segments, override)) and spin.value() == 25 and segments.value() == 8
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
    dock.pushButton_checkable_filtering_geometric_predicates.setChecked(False)
    # With the row of tabs, the fields stay ready: the first use of one turns its key on again (LiveFields). The
    # distance stays greyed: an expression gives it here.
    ready = dock._fm_native.cards
    check("native predicate switch still turns the moved buffer off",
          not dock.pushButton_checkable_filtering_buffer_value.isChecked()
          and not dock.pushButton_checkable_filtering_buffer_value.isEnabled()
          and [field.isEnabled() for field in (spin, shape, segments)] == [False, ready, ready],
          (ready, spin.isEnabled(), shape.isEnabled(), segments.isEnabled()))
    dock.pushButton_checkable_filtering_geometric_predicates.setChecked(True)
    dock.pushButton_checkable_filtering_buffer_value.setChecked(True)
    check("native buffer type and segments follow reactivation after a panel move",
          shape.isEnabled() and segments.isEnabled()
          and dock.pushButton_checkable_filtering_buffer_type.isChecked())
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
    linked_panel_checks(dock, source)

    # Actual map tool cleanup, with modes retaining their existing states.
    sections.open_section("filtering")
    iface.setActiveLayer(source)
    require("vector rail ready", until(lambda: dock._controller_integration.coverage_controller.rail().rail_kind() == "vector"))
    editor.begin()
    editor.set_exploring_tools("vector", [], shortcuts=("rectangle",))
    editor.finish()
    rectangle = dock._controller_integration.coverage_controller.rail()._tool_button(LAYOUT_BUTTONS["vector"]["rectangle"])
    iface.actionPan().trigger()
    before_tool = iface.mapCanvas().mapTool()
    rectangle.click()
    tool = iface.mapCanvas().mapTool()
    require("vector selection shortcut starts the native map tool", tool is not None and tool is not before_tool)
    link = dock.pushButton_checkable_exploring_linking_widgets
    follow = dock.pushButton_checkable_exploring_tracking
    modes = link.isChecked(), follow.isChecked()
    editor.begin()
    editor.set_exploring_tools("vector", ["link", "follow", "more"], ["reset", "zoom"], shortcuts=())
    check("hiding a map shortcut releases it", rectangle.isHidden() and iface.mapCanvas().mapTool() is before_tool)
    check("hidden vector modes retain their states", (link.isChecked(), follow.isChecked()) == modes)
    editor.abandon()
    check("discard restores vector button visibility", not rectangle.isHidden())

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
        rail = coverage.rail()
        from filter_mate.core.domain.exploring_tools import DEFAULT_HIDDEN, tools_of
        expected = [name for name in tools_of(kind) if name not in DEFAULT_HIDDEN[kind]]
        visible = [key for key, name in LAYOUT_BUTTONS[kind].items() if not rail._tool_button(name).isHidden()]
        check(f"{kind} default rail has five tools plus More in the agreed order", visible == expected, visible)
        check(f"{kind} object detector is visible", not rail._tool_button(BUTTONS[kind]["detector" if kind == "raster" else "object"]).isHidden())
        menus = []
        original_exec = QMenu.exec
        QMenu.exec = lambda menu, *_args: menus.append(menu)
        try:
            (rail._show_raster_more_menu if kind == "raster" else rail._show_point_cloud_more_menu)()
            menu = menus[-1]
            reset = next((action for action in menu.actions() if action.objectName() == "action_exploring_reset"), None)
            check(f"{kind} Reset remains accessible from More", reset is not None and reset.isEnabled())
            if kind == "raster":
                check("raster hover tool and readout are removed", not hasattr(rail, "_hover_timer")
                      and not hasattr(coverage._raster_panel, "_hover_label")
                      and all("cursor" not in action.text().lower() for action in menu.actions()))
        finally:
            QMenu.exec = original_exec
            for menu in menus:
                menu.deleteLater()
        editor.begin()
        shortcut = "zone" if kind == "raster" else "profile"
        editor.set_exploring_tools(kind, ["zoom", "more"], [shortcut, "reset", "zoom"], shortcuts=("reset", shortcut))
        check(f"{kind} project visibility reaches the real buttons", all(coverage.rail()._tool_button(BUTTONS[kind][name]).isHidden()
              for name in ("zoom", "more")))
        check(f"{kind} optional commands can move onto the real rail", all(not rail._tool_button(SHORTCUTS[kind][key]).isHidden()
              for key in ("reset", shortcut)))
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
