"""« Autour » (PR 4 of the simplified creation of the panels): a double click on the tab of a panel renames it,
« Icon ▸ » in the right click menu of a panel out of its session, « Duplicate panel » proposes « X (copy) », in the
complete plugin, run by QGIS with --code.

Same harness as check_create_menu.py: a disposable --profiles-path, --profile and --noplugins; FM_LAYOUT_GUI_WORK and
FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to FM_LAYOUT_GUI_WORK/results.json and
checks.log, the pictures to FM_LAYOUT_GUI_WORK/shots.

    docker run --rm --init -m 3g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_around_tabs.py; cat /tmp/work/checks.log"

What it holds, on a GeoPackage of « Aménités » (40 points) and « Zones » (4 squares): « Explore » makes a panel above
FILTERING; a double click on its tab (the row of tabs, or its chip in the rail) opens the form of « Rename… » under the
pointer, leaves the panel open, and the name typed is its title; a double click on EXPLORING renames nothing; the right
click menu of the panel, out of a session, has « Role ▸ », « Placement ▸ » then « Icon ▸ », whose grid changes its icon
without a session; « Duplicate panel » proposes « <title> (copy) », then « <title> (copy) 2 » once that one exists.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QSettings, Qt, QTimer
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtWidgets import QApplication, QDialog, QLineEdit, QListWidget, QMenu, QPushButton
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "« Autour »: rename by a double click, Icon ▸, X (copy)",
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


def written(memory, name):
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding, options.layerName = "GPKG", "UTF-8", name
    path = str(WORK / f"{name}.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def amenities():
    """40 points 1 km apart: ``id`` 1 to 40, ``nom`` « Lieu 01 »..., ``type`` « école », « parc » or « musée »."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=nom:string(20)&field=type:string(10)",
                            "Aménités", "memory")
    features = []
    for number in range(1, 41):
        item = QgsFeature(memory.fields())
        item.setAttributes([number, f"Lieu {number:02}", ("école", "parc", "musée")[number % 3]])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + 1000 * number, 6860000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    return written(memory, "Aménités")


def zones():
    memory = QgsVectorLayer("Polygon?crs=EPSG:2154&field=id:integer&field=nom:string(20)", "Zones", "memory")
    features = []
    for number in range(4):
        item = QgsFeature(memory.fields())
        item.setAttributes([number + 1, f"Zone {number + 1}"])
        left = 650000 + 10000 * number
        item.setGeometry(QgsGeometry.fromRect(QgsRectangle(left, 6855000, left + 10000, 6865000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    return written(memory, "Zones")


def clicked_twice(widget, second=None, place=None):
    """A double click as the mouse makes it: press, release, the second press (a double click), release; the second
    press and its release on ``second`` at ``place`` (what is under the pointer once the first click moved the tabs)."""
    held, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    for target, kind, buttons in ((widget, QEvent.Type.MouseButtonPress, held),
                                  (widget, QEvent.Type.MouseButtonRelease, none),
                                  (second, QEvent.Type.MouseButtonDblClick, held),
                                  (second, QEvent.Type.MouseButtonRelease, none)):
        target = target if target is not None else widget
        at = place if target is second and place is not None else target.rect().center()
        QApplication.sendEvent(target, QMouseEvent(kind, QPointF(at), QPointF(target.mapToGlobal(at)),
                                                   Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier))
        if kind == QEvent.Type.MouseButtonRelease and target is widget:
            settle(100)  # the first click opens its tab: the tabs move
    settle(400)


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
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project = QgsProject.instance()
    places, areas = amenities(), zones()
    project.addMapLayers([places, areas])
    iface = qgis.utils.iface
    iface.setActiveLayer(places)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections, editor = dock._fm_modules, dock._fm_sections, dock._fm_layout_editor
    from filter_mate.adapters.modules import runner
    from filter_mate.core.modules import model

    def done():
        return modules._feedback is None and not runner.pass_running() and not modules._auto and idle()

    def wait():
        settle(400)
        until(done, 60)
        settle(1200)
        until(done, 60)

    def shot(widget, name):
        settle(300)
        widget.grab().save(str(SHOTS / name))

    def current(layer):
        iface.setActiveLayer(layer)
        settle(900)
        if dock.current_layer is not layer:
            dock.current_layer_changed(layer, True)
            settle(900)
        until(done, 30)
        return dock.current_layer is layer

    def module_of(module_id):
        return next((item for item in modules.modules() if item["id"] == module_id), {})

    def close_menus():
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QMenu) and widget.isVisible():
                widget.close()
        settle(300)

    def tab_of(key):
        """The tab of ``key`` as the user sees it: in the row of tabs when it is on, else its chip in the rail."""
        view = getattr(sections, "view", None)
        if view is not None and getattr(view, "on", False):
            chip = view.row.chip(key)
            if chip is not None and chip.isVisible():
                return chip, "row of tabs"
        for rail, where in ((sections.top_rail, "top rail"), (sections.bottom_rail, "bottom rail")):
            chip = rail.chip(key)
            if chip is not None and chip.isVisible():
                return chip, where
        return None, "none"

    def rename_form():
        menus = [menu for menu in modules._menus if menu.isVisible()]
        field = menus[-1].findChild(QLineEdit) if menus else None
        return (menus[-1] if menus else None), field

    require("Aménités is the layer of EXPLORING", current(places), dock.current_layer)
    before = {item["id"] for item in modules.modules()}
    modules.create_menu.explore()
    wait()
    made = [item["id"] for item in modules.modules() if item["id"] not in before]
    require("« Explore » makes a panel", len(made) == 1, made)
    explored = made[0]
    key = model.section_key(explored)
    sections.open_section(key, by_user=True)
    modules.section_opened(key)
    settle(1500)
    title = module_of(explored).get("title", "")

    # --- a double click on its tab renames it
    chip, where = tab_of(key)
    require("the panel has a tab in view", chip is not None, where)
    shot(dock, "01_panel.png")
    clicked_twice(chip)
    menu, field = rename_form()
    check(f"a double click on its tab ({where}) opens « Rename… » with its title, selected", field is not None
          and field.text() == title and field.selectedText() == title and menu.isVisible(),
          (where, field.text() if field is not None else None, title))
    check("and leaves the panel open: the second click is no click", sections.is_open(key)
          and not editor.editing, (sections.is_open(key), editor.editing_host))
    if menu is not None:
        shot(menu, "02_rename.png")
    if field is not None:
        field.setText("Lieux choisis")
        confirm = menu.findChild(QPushButton, "pushButton_module_confirm")
        confirm.click()
        wait()
    check("the name typed is its title, no session opened", module_of(explored).get("title") == "Lieux choisis"
          and not editor.editing and not [item for item in modules._menus if item.isVisible()],
          (module_of(explored).get("title"), editor.editing_host))
    close_menus()
    chip, where = tab_of(key)
    rail = chip.parentWidget() if chip is not None else None
    while rail is not None and not hasattr(rail, "on_rename"):
        rail = rail.parentWidget()
    if rail is not None:
        clicked_twice(chip, rail, QPoint(rail.width() - 2, rail.height() // 2))
        menu, field = rename_form()
        check(f"the second press beside the tabs ({where}) still renames the tab pressed first", field is not None
              and field.text() == "Lieux choisis" and sections.is_open(key), (field is not None, sections.is_open(key)))
        close_menus()
    else:
        check("the tab of the panel is in a row or a rail", False, where)
    exploring_chip, exploring_where = tab_of("exploring")
    if exploring_chip is not None:
        clicked_twice(exploring_chip)
        menu, field = rename_form()
        check(f"a double click on EXPLORING ({exploring_where}) renames nothing", field is None, exploring_where)
        close_menus()
        sections.open_section(key, by_user=True)
        modules.section_opened(key)
        settle(900)
    else:
        check("EXPLORING has a tab in view", False, exploring_where)

    # --- « Icon ▸ » in the right click menu of the panel, out of a session
    require("no session is open", not editor.editing, editor.editing_host)
    chip_menu = dock._fm_panels.build_menu(key, dock)
    names = [action.objectName() for action in chip_menu.actions() if action.objectName()]
    order = [name for name in names if name in ("action_panel_roles", "action_panel_placement", "action_panel_icon")]
    check("out of a session, its menu has « Role ▸ », « Placement ▸ », then « Icon ▸ »",
          order == ["action_panel_roles", "action_panel_placement", "action_panel_icon"], names)
    check("and « Rename… » too (23/12/2026), before « Delete this panel »: the double click is not the only way",
          "action_section_rename" in names and "action_section_delete" in names
          and names.index("action_section_rename") < names.index("action_section_delete"), names)
    entry = next((action for action in chip_menu.actions() if action.objectName() == "action_panel_icon"), None)
    grid = entry.menu().findChild(QListWidget, "listWidget_module_icons") if entry is not None else None
    held = module_of(explored).get("icon")
    require("« Icon ▸ » holds the grid of icons, on the icon of the panel", grid is not None and grid.count() > 20
            and grid.currentData() == held, (grid.currentData() if grid is not None else None, held))
    other = next(grid.item(n).data(Qt.ItemDataRole.UserRole) for n in range(grid.count())
                 if grid.item(n).data(Qt.ItemDataRole.UserRole) not in (None, held))
    grid.chosen.emit(other)
    wait()
    check("an icon picked there is the icon of the panel, no session opened", module_of(explored).get("icon") == other
          and not editor.editing, (module_of(explored).get("icon"), other, editor.editing_host))
    chip, _where = tab_of(key)
    check("its tab shows it", chip is not None and not chip.icon().isNull())
    close_menus()
    chip_menu.deleteLater()

    # --- « Duplicate panel » proposes « X (copy) »
    def copy_dialog():
        modules.menu_command(explored, "duplicate")
        settle(600)
        return next((item for item in dock.findChildren(QDialog, "dialog_module_editor") if item.isVisible()), None)

    dialog = copy_dialog()
    require("« Duplicate panel » opens the dialog of a panel", dialog is not None)
    check("it proposes « Lieux choisis (copy) »", dialog.title.text() == "Lieux choisis (copy)", dialog.title.text())
    shot(dialog, "03_copy.png")
    known = {item["id"] for item in modules.modules()}
    dialog.submitted.emit()
    wait()
    copies = [item for item in modules.modules() if item["id"] not in known]
    check("the copy is made with that title and the icon of the panel", len(copies) == 1
          and copies[0]["title"] == "Lieux choisis (copy)" and copies[0]["icon"] == other,
          [(item["title"], item["icon"]) for item in copies])
    if editor.editing:
        editor.finish()
        settle(600)
    dialog = copy_dialog()
    require("again", dialog is not None)
    check("a second copy is proposed « Lieux choisis (copy) 2 »", dialog.title.text() == "Lieux choisis (copy) 2",
          dialog.title.text())
    dialog.close()
    settle(300)

    # --- « Rename… » in the right click menu of its tab, out of a session: the form of the double click
    if editor.editing:
        editor.finish()
        settle(600)
    close_menus()
    rename_menu = dock._fm_panels.build_menu(key, dock)
    entry = next((action for action in rename_menu.actions() if action.objectName() == "action_section_rename"), None)
    check("the menu of the tab has « Rename… », enabled", entry is not None and entry.text() == "Rename…"
          and entry.isEnabled(), entry and (entry.text(), entry.isEnabled()))
    if entry is not None:
        entry.trigger()
        settle(400)
        menu, field = rename_form()
        check("it opens the same small form as the double click, with the title selected", field is not None
              and field.text() == "Lieux choisis" and field.selectedText() == "Lieux choisis" and menu.isVisible(),
              (field.text() if field is not None else None))
        check("and no session is opened for a title", not editor.editing, editor.editing_host)
        if field is not None:
            confirm = menu.findChild(QPushButton, "pushButton_module_confirm")
            field.setText("")
            check("an empty name cannot be confirmed", not confirm.isEnabled())
            field.setText("Lieux retenus")
            confirm.click()
            wait()
        check("the name typed is the title of the panel", module_of(explored).get("title") == "Lieux retenus"
              and not editor.editing, (module_of(explored).get("title"), editor.editing_host))
    close_menus()
    rename_menu.deleteLater()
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
