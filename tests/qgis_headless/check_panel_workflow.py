"""Creating and editing a panel in the complete plugin, run by QGIS with --code.

Same harness as check_layout_session.py: a disposable --profiles-path, --profile and --noplugins;
FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy) and FM_FIXTURES
(make_fixtures.py output). Results go to FM_LAYOUT_GUI_WORK/results.json.

What it holds: the creation button is on the rail without a session; a click on the pencil of the title bar
edits the panel the keyboard is in and leaves the keyboard there; the bar of that session has a menu that
leads to every panel, with the history of the session kept; the creation dialog holds nothing back, and the
panel it creates opens empty, in its session, with what to do in its middle and no words about rows; its
first widget brings them; the bar of a custom panel holds its commands, and deleting the panel ends the
session. The creation dialog (« Empty panel… » of the menu of « + », since 22/12/2026) asks a title and a model, no
icon: the panel takes the one of its subject; the editor of a widget asks the layer, its field, then proposes the
widget that suits the field; the icon of a panel changes from the bar of its session, in a grid of pictures.

A panel made in the dock waits for Filter (2026-12-16); « Filter directly », one option for the whole dock out of a
session (18/12/2026), makes it apply by itself: the bar of its session has no option of its own any more. While it
does: a range changed filters the
layer without a click, two changes close together make one pass with the last value, each pass is one step of its
history, and neither Undo, Unfilter nor a value changed during the session starts one; Undo puts the choice of the
pass it goes back to on the panel.

The operator who replays one panel all day (a spatial filter of one zone, applying by itself, « Zoom to the result »
on): the name of a zone typed then Enter filters the layers and takes the map to the zone; « next » goes to the zone
after, in one step of the history; « Reset all » gives the layers and the choice back in one step, which Undo takes
back whole.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateTransform, QgsFeature, QgsFieldProxyModel, QgsGeometry, QgsPointXY, QgsProject,
    QgsRectangle, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, QTimer, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFormLayout, QListWidget, QMenu, QPushButton, QWidget,
)
from qgis.utils import iface
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
START = time.monotonic()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "creating and editing a panel, complete plugin",
              "results": RESULTS, "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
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


def settle(wait=150):
    QTest.qWait(wait)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # a panel that went is deleted for good
    QCoreApplication.processEvents()


def focused():
    return QApplication.focusWidget()


def name_of(widget):
    return "none" if widget is None else widget.objectName() or type(widget).__name__


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = False
    # The two rails: the chips this recipe clicks. The row of tabs has its own (check_panel_tabs.py).
    config["APP"]["DOCKWIDGET"]["SECTION_HEADERS"]["value"] = "rails"
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    manifest = json.loads((Path(os.environ["FM_FIXTURES"]) / "manifest.json").read_text(encoding="utf-8"))
    source = QgsVectorLayer(manifest["zones"] + "|layername=zones", "zones", "ogr")
    QgsProject.instance().addMapLayer(source)
    iface.setActiveLayer(source)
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
    QTest.qWait(2500)  # let deferred startup restores finish
    editor = dock._fm_layout_editor
    sections = dock._fm_sections
    host = "filtering"
    sections.open_section(host)
    iface.mainWindow().activateWindow()
    settle()

    def menu_actions(menu):
        return {action.objectName(): action for action in menu.findChildren(type(menu.menuAction()))
                if action.objectName()}

    def close_menus():
        for menu in QApplication.topLevelWidgets():
            if isinstance(menu, QMenu) and menu.isVisible():
                menu.close()
        settle()

    modules = dock._fm_modules
    create = modules.create_button

    # --- the creation button is on the rail without a session
    content = dock.dockWidgetContents
    rail = create.parentWidget()
    with_button = (content.minimumSizeHint().width(), rail.minimumSizeHint().width())
    create.hide()
    settle()
    without = (content.minimumSizeHint().width(), rail.minimumSizeHint().width())
    create.show()
    settle()
    check("the creation button does not make the dock wider than it could be", with_button[0] == without[0]
          and rail.minimumSizeHint().width() <= content.minimumSizeHint().width(), f"{with_button} {without}")
    check("the creation button shows without a session", not editor.editing and create.isVisible()
          and create.isEnabled(), (create.isVisible(), create.isEnabled()))

    # --- the pencil edits the panel the keyboard is in, and leaves the keyboard there
    page = sections._pages[host]
    target = next((child for child in page.findChildren(QWidget) if child.isVisible() and child.isEnabled()
                   and child.focusPolicy() == Qt.FocusPolicy.StrongFocus), None)
    require("FILTERING has a field that takes the keyboard", target is not None)
    target.setFocus(Qt.FocusReason.OtherFocusReason)
    settle()
    held = focused()
    require("the keyboard is in FILTERING", held is not None and page.isAncestorOf(held)
            and editor.active_panel() == host, (name_of(held), editor.active_panel()))
    QTest.mouseClick(editor.toggle, Qt.MouseButton.LeftButton)
    settle()
    check("the pencil starts a session of the panel the keyboard is in", editor.editing
          and editor.editing_host == host and editor.toggle.isChecked() and not editor.is_editing("exploring"),
          editor.editing_host)
    check("the click did not take the keyboard to the pencil", focused() is not editor.toggle, name_of(focused()))
    check("the creation button stays during a session", create.isVisible())
    check("the bar of a panel shows the button of its menu", editor.panel_button.isVisible()
          and bool(editor.panel_button.toolTip())
          and editor.panel_button.accessibleName() == editor.panel_button.toolTip())
    bar_width = editor.toolbar.width()
    check("the bar holds its buttons in its width", editor.finish_button.geometry().right() <= bar_width
          and editor.panel_button.geometry().left() >= 0 and editor.toolbar.minimumSizeHint().width() <= bar_width,
          (bar_width, editor.toolbar.minimumSizeHint().width(), editor.finish_button.geometry()))

    # --- the menu of the bar leads to every panel, and keeps the history of the session
    order = list(editor.positions()[host])
    require("a row moves in the session of FILTERING", editor.move_row(order[0], host, 1))
    settle()
    menu = editor.show_panel_menu()
    settle()
    require("the menu of the bar opens", menu is not None and menu.isVisible())
    found = menu_actions(menu)
    check("a panel of the plugin has only the way to every panel in it", list(found) == ["action_layout_every_panel"],
          list(found))
    session = editor.session
    found["action_layout_every_panel"].trigger()
    close_menus()
    check("the session is of every panel now, the same one", editor.editing and editor.editing_host is None
          and editor.session == session and editor.is_editing("exploring") and editor.is_editing("exporting"),
          (editor.editing_host, editor.session, session))
    check("the bar of every panel has no menu of a panel", not editor.panel_button.isVisible()
          and editor.toolbar.isVisible() and editor.finish_button.isVisible())
    check("the history of the session is kept", editor.undo_button.isVisible() and editor.undo_button.isEnabled()
          and editor.changed())
    editor.undo()
    settle()
    check("Undo puts back the row moved before the session was widened", list(editor.positions()[host]) == order,
          list(editor.positions()[host]))
    QTest.mouseClick(editor.toggle, Qt.MouseButton.LeftButton)
    settle()
    # It ended the session in silence, as Done: it shows the way out now (``LayoutEditor.pencil_clicked``)
    check("the pencil shows the way out, it does not end the session", editor.editing and editor.toggle.isChecked()
          and editor.finish_button.isVisible())
    editor.finish()
    settle()
    check("Done ends the session", not editor.editing and not editor.toggle.isChecked())
    check("Filter is back after the session", dock.pushButton_action_filter.isEnabled())

    def empty_panel_dialog():
        """« + » opens its menu (22/12/2026); its « Empty panel… » is the dialog that creates a panel."""
        QTest.mouseClick(create, Qt.MouseButton.LeftButton)
        settle()
        menu = modules.create_menu._menu
        entry = next((item for item in menu.actions() if item.objectName() == "action_create_empty"), None) \
            if menu is not None else None
        if menu is not None:
            menu.close()
        if entry is not None:
            entry.trigger()
        settle()
        return next((item for item in dock.findChildren(QDialog) if item.objectName() == "dialog_module_editor"
                     and item.isVisible()), None)

    # --- the creation dialog holds nothing back
    held = dock.pushButton_action_filter.isEnabled()
    dialog = empty_panel_dialog()
    require("« Empty panel… » of the menu of the creation button opens its dialog", dialog is not None)
    check("the dialog opens no session and holds nothing back", not editor.editing
          and dock.pushButton_action_filter.isEnabled() == held)
    dialog.close()
    settle()
    check("closing the dialog creates nothing and opens no session", not editor.editing and not modules.modules())

    # --- a panel created opens empty, in its session, with what to do in its middle
    dialog = empty_panel_dialog()
    require("the dialog again", dialog is not None)
    save = dialog.buttons.button(QDialogButtonBox.StandardButton.Save)
    rows = [dialog.form.itemAt(row, QFormLayout.ItemRole.FieldRole).widget() for row in range(dialog.form.rowCount())]
    asked = [widget for widget in rows if widget is not dialog.where]  # where the panel goes is said, not asked
    check("the dialog asks a title and a model, nothing else: no icon", asked == [dialog.title, dialog.source]
          and all(widget.isVisible() for widget in asked) and not dialog.icon.isVisible()
          and not dialog.fields_area.isVisible() and not save.isEnabled(), [name_of(widget) for widget in rows])
    check("the dialog fits what it asks", dialog.height() <= 380, dialog.size())
    dialog.title.setText("Besoin")
    require("a title is enough to create a panel", save.isEnabled())
    save.click()
    settle(400)
    require("the panel exists and is the one edited", len(modules.modules()) == 1
            and editor.is_editing("module_m1") and sections.is_open("module_m1"), editor.editing_host)
    picked = modules.modules()[0]["icon"]  # the one of its subject: « Besoin » names none, the default
    check("it has an icon, and stands in the bottom rail", bool(picked)
          and modules.modules()[0]["place"] == "bottom" and "module_m1" in sections.bottom_rail.sections(),
          modules.modules()[0]["icon"])
    tab = modules.tab("m1")
    check("the empty panel says what to do and offers Add widget", tab.empty.isVisible() and tab.add_widget.isVisible()
          and tab.add_widget.isEnabled())
    starters = tab.starters.findChildren(QPushButton)
    check("it offers the three widgets that filter, in its width", tab.starters.isVisible() and len(starters) == 3
          and all(button.isVisible() and button.width() > 20 for button in starters)
          and tab.starters.geometry().right() <= tab.width(),
          ([button.width() for button in starters], tab.starters.geometry(), tab.width()))
    middle = tab.empty.parentWidget().width() // 2
    check("the words are in the middle of the panel", abs(tab.empty.geometry().center().x() - middle) <= 14
          and tab.empty.alignment() & Qt.AlignmentFlag.AlignHCenter,
          (tab.empty.geometry(), tab.empty.parentWidget().width()))
    check("no words about rows where there is none", not editor.inspector.isVisible())
    check("the bar of the session is in view over the empty panel", editor.toolbar.isVisible()
          and editor.finish_button.isVisible() and not editor.toolbar.visibleRegion().isEmpty())

    # --- a starter opens the editor of a widget on its kind
    QTest.mouseClick(tab.findChild(QPushButton, "pushButton_module_start_range"), Qt.MouseButton.LeftButton)
    settle()
    widget_dialog = next((item for item in dock.findChildren(QDialog)
                          if item.objectName() == "dialog_module_widget_editor" and item.isVisible()), None)
    require("a starter opens the editor of a widget", widget_dialog is not None)
    check("on the kind it names", widget_dialog.kind.currentData() == "range", widget_dialog.kind.currentData())
    widget_dialog.close()
    settle()

    # --- the plain editor of a widget: the layer, its field, then the widget the field proposes
    QTest.mouseClick(tab.add_widget, Qt.MouseButton.LeftButton)
    settle()
    widget_dialog = next((item for item in dock.findChildren(QDialog)
                          if item.objectName() == "dialog_module_widget_editor" and item.isVisible()), None)
    require("Add widget opens the editor of a widget", widget_dialog is not None)
    form = widget_dialog.form
    first = [form.itemAt(row, QFormLayout.ItemRole.FieldRole).widget() for row in range(3)]
    # The line of the catalogue (core/modules/catalogue.py): the kinds of the project stay behind it, not shown
    check("it asks the layer, its field, then the widget", first == [widget_dialog.layer, widget_dialog.field,
                                                                     widget_dialog.entry]
          and not widget_dialog.kind.isVisible(), [name_of(w) for w in first])
    widget_dialog.layer.setCurrentIndex(widget_dialog.layer.findData(source.id()))
    check("every field of the layer is offered", widget_dialog.field.layer() == source
          and widget_dialog.field.filters() == QgsFieldProxyModel.AllTypes)
    widget_dialog.field.setField("name")
    check("a text field proposes a list of values", widget_dialog.kind.currentData() == "values",
          widget_dialog.kind.currentData())
    widget_dialog.field.setField("fid")
    check("a number proposes a range", widget_dialog.kind.currentData() == "range", widget_dialog.kind.currentData())
    widget_dialog.title.setText("Identifiant")
    save = widget_dialog.buttons.button(QDialogButtonBox.StandardButton.Save)
    require("the widget can be saved", save.isEnabled())
    save.click()
    settle(400)
    require("the panel has its first widget, still in its session", len(tab.widgets()) == 1
            and editor.is_editing("module_m1"), (len(tab.widgets()), editor.editing_host))
    check("the empty words and the starters are gone", not tab.empty.isVisible() and not tab.starters.isVisible()
          and tab.add_widget.isVisible())
    check("the words about rows come with the first row", editor.inspector.isVisible())
    check("the body of the panel is back to its edges", tab._body_layout.contentsMargins().top() == 0)

    # --- the menu of its chip places it and leads to its session; what changes the panel is in the bar
    chip_menu = dock._fm_panels.build_menu("module_m1", dock)
    names = [action.objectName() for action in chip_menu.actions() if action.objectName()]
    check("in its session, the menu of the chip ends the session; its role is in the bar (lot 3)",
          names[:2] == ["action_section_edit_done", "action_section_edit_discard"]
          and "action_section_move" not in names and "action_panel_roles" not in names, names)
    check("the menu of the chip deletes the panel, and no longer renames, copies or configures it",
          "action_section_delete" in names
          and not [name for name in names if name.rsplit("_", 1)[-1] in ("rename", "duplicate", "configure")]
          and not menu_actions(chip_menu).get("action_section_layout_rows"), names)
    chip_menu.deleteLater()

    # --- the bar of a custom panel holds its commands; deleting the panel ends the session
    menu = editor.show_panel_menu()
    settle()
    require("the menu of the bar opens on a custom panel", menu is not None and menu.isVisible())
    found = menu_actions(menu)
    wanted = {"action_panel_mate_none", "action_panel_mate_new",  # « Opens with »
              "action_layout_panel_add_widget", "action_layout_panel_rename", "action_layout_panel_duplicate",
              "action_panel_roles", "action_panel_role_explore", "action_panel_role_filter",  # « Role ▸ »
              "action_panel_role_read", "action_layout_panel_layout_rows", "action_layout_panel_layout_groups",
              "action_panel_placement", "action_panel_place_alone", "action_panel_place_above",  # « Placement ▸ »
              "action_panel_place_duo", "action_panel_place_window",
              "action_layout_panel_zoom", "action_layout_panel_delete", "action_layout_every_panel"}
    pictures = menu.findChild(QMenu, "menu_layout_panel_icon")
    icons_grid = pictures.findChild(QListWidget, "listWidget_module_icons") if pictures is not None else None
    require("the menu has the icons of the panel as pictures", icons_grid is not None and icons_grid.count() > 20
            and icons_grid.currentData() == picked)
    cells = [item for item in map(icons_grid.item, range(icons_grid.count())) if item.data(Qt.ItemDataRole.UserRole)]
    titles = [item for item in map(icons_grid.item, range(icons_grid.count()))
              if not item.data(Qt.ItemDataRole.UserRole)]
    check("the grid has the 80 icons, each a picture with its tip, under the titles of their 10 themes",
          len(cells) == 80 and all(not item.icon().isNull() and item.toolTip() for item in cells)
          and len(titles) == 10 and icons_grid.item(0) is titles[0] and all(item.text() for item in titles),
          (len(cells), len(titles)))
    other = next(icons_grid.item(n).data(Qt.ItemDataRole.UserRole) for n in range(icons_grid.count())
                 if icons_grid.item(n).data(Qt.ItemDataRole.UserRole) not in (None, picked))
    icons_grid.chosen.emit(other)
    close_menus()
    check("an icon picked there is the icon of the panel, in its session", modules.modules()[0]["icon"] == other
          and editor.is_editing("module_m1") and not sections.bottom_rail._chips["module_m1"].icon().isNull(),
          modules.modules()[0]["icon"])
    menu = editor.show_panel_menu()
    settle()
    found = menu_actions(menu)
    check("it holds the commands of the panel", set(found) == wanted
          and all(action.text() for action in found.values()), sorted(set(found) ^ wanted))
    found["action_layout_panel_layout_groups"].trigger()
    close_menus()
    check("the layout of the panel changes from the bar, in the session", modules.modules()[0].get("layout") == "groups"
          and editor.is_editing("module_m1"))

    # --- a panel that applies by itself: « Filter directly » of the dock (one option, 18/12/2026), out of a session
    menu = editor.show_panel_menu()
    settle()
    check("a panel made in the dock waits for Filter, and the bar of its session has no option of its own",
          "action_layout_panel_auto" not in menu_actions(menu) and "auto" not in modules.modules()[0],
          modules.modules()[0].get("auto"))
    close_menus()
    check("« Filter directly » cannot change during the session (Discard would not give it back)",
          not modules.can_set_direct())
    require("the session ends", editor.finish())
    settle(600)
    modules.set_direct(True)
    settle()
    check("« Filter directly » on: the panel applies by itself", modules.direct()[1] is True
          and modules.modules()[0].get("auto") is True, modules.direct())
    require("the session of the panel opens again", editor.begin_panel("module_m1"))
    settle()
    from filter_mate.adapters.modules import runner
    starts = []
    start_pass = modules._start_pass

    def counted(module, page, *more, **options):
        starts.append(dict(module["rows"][0]))
        return start_pass(module, page, *more, **options)
    modules._start_pass = counted
    row = tab.widgets()[0]
    control = tab.control(row["id"])
    total = source.featureCount()
    lowest, highest = row["minimum"], row["maximum"]

    def choose(value):
        control.low.setValue(value)
        control.flush()

    def passed(count):
        return until(lambda: len(starts) >= count and modules._feedback is None and idle(), 10)

    from filter_mate.core.modules.model import history_key
    from filter_mate.core.services.cross_filter_service import get_cross_filter_service

    def steps():
        return len(get_cross_filter_service().history.undo_stack(history_key("m1")))
    steps_before = steps()
    choose(lowest + 1)  # a value of the session: saved, never applied
    settle(600)
    check("a value changed during the session starts no pass", not starts and not source.subsetString(),
          source.subsetString())
    require("the session ends", editor.finish())
    settle(600)
    check("ending the session starts no pass", not starts and not source.subsetString())
    middle = lowest + (highest - lowest) // 2
    choose(middle)
    check("a changed range filters the layer without a click", passed(1) and len(starts) == 1
          and starts[0]["low"] == middle and bool(source.subsetString()) and source.featureCount() < total,
          (len(starts), source.subsetString(), source.featureCount(), total))
    first = source.featureCount()
    check("the panel says it applies by itself", until(lambda: "Applies automatically" in tab._status.text(), 3),
          tab._status.text())
    choose(highest)
    choose(highest - 1)
    check("two changes close together make one pass, the last value", passed(2) and (settle(800) or True)
          and len(starts) == 2 and starts[1]["low"] == highest - 1 and source.featureCount() < first,
          ([item["low"] for item in starts], source.featureCount(), first))
    check("one history step per pass", runner.can_undo("m1") and steps() == steps_before + 2, (steps(), steps_before))
    modules.run("m1", "undo")
    settle(800)
    check("Undo puts back the first pass and starts none", len(starts) == 2 and source.featureCount() == first,
          (len(starts), source.featureCount(), first))
    check("Undo puts the choice of the first pass back on the panel", tab.widgets()[0]["low"] == middle
          and tab.control(row["id"]).low.value() == middle and "Changes to apply" not in tab._status.text(),
          (tab.widgets()[0]["low"], tab.control(row["id"]).low.value(), tab._status.text()))
    modules.run("m1", "unfilter")
    settle(800)
    check("Unfilter takes the filter away and starts no pass", len(starts) == 2 and not source.subsetString()
          and not modules.modules()[0]["applied"], (len(starts), source.subsetString()))
    modules._start_pass = start_pass
    require("the session of the panel opens again", editor.begin_panel("module_m1"))
    settle()
    menu = editor.show_panel_menu()
    settle()
    menu_actions(menu)["action_layout_panel_delete"].trigger()
    settle()
    confirm = next((button for owner in QApplication.topLevelWidgets()
                    if isinstance(owner, QMenu) and owner.isVisible()
                    for button in owner.findChildren(QPushButton)
                    if button.objectName() == "pushButton_module_confirm"), None)
    require("deleting asks first", confirm is not None and modules.modules())
    confirm.click()
    settle(400)
    close_menus()
    check("the panel is deleted and its session ended", not modules.modules() and not editor.editing
          and not editor.toolbar.isVisible(), (len(modules.modules()), editor.editing))
    check("nothing is held back after the panel went", not editor._frozen, [name_of(w) for w in editor._frozen])
    sections.open_section(host)
    check("Filter is back in FILTERING", until(lambda: dock.pushButton_action_filter.isEnabled(), 5),
          (sections.bottom_key() if callable(getattr(sections, "bottom_key", None)) else None,
           dock.pushButton_action_filter.isEnabled()))

    operator(plugin, modules, sections)
    check("no unhandled Python exception", not ERRORS, ERRORS[:1])
    plugin.unload()


ZONES = {"Zone 12": (0, 2), "Zone 13": (1, 3), "Zone 14": (2, 1)}  # name: (place, poles in it)
SIDE, X0, Y0 = 1000.0, 700000.0, 6600000.0  # EPSG:2154, metres: three zones 9 km apart


def zone_rect(name):
    place = ZONES[name][0]
    return QgsRectangle(X0 + place * 10000, Y0, X0 + place * 10000 + SIDE, Y0 + SIDE)


def operator_layers():
    """The zones of the operator (polygons named « Zone 12 »…) and the poles they hold (the target)."""
    zones = QgsVectorLayer("Polygon?crs=EPSG:2154&field=name:string&field=id:integer", "operator zones", "memory")
    poles = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer", "operator poles", "memory")
    shapes, points = [], []
    for number, (name, (_place, held)) in enumerate(ZONES.items(), 1):
        feature = QgsFeature(zones.fields())
        feature.setGeometry(QgsGeometry.fromRect(zone_rect(name)))
        feature.setAttributes([name, number])
        shapes.append(feature)
        for each in range(held):
            point = QgsFeature(poles.fields())
            corner = zone_rect(name)
            point.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(corner.xMinimum() + 100 + each * 200,
                                                                 corner.yMinimum() + 500)))
            point.setAttributes([len(points) + 1])
            points.append(point)
    zones.dataProvider().addFeatures(shapes)
    poles.dataProvider().addFeatures(points)
    for made in (zones, poles):
        made.updateExtents()
    return zones, poles


def operator(plugin, modules, sections):
    """The operator's pass: a zone typed then Enter, the next zone, everything reset then taken back."""
    from filter_mate.adapters.modules import rows as row_kinds, runner
    from filter_mate.core.modules import model
    from filter_mate.core.services.cross_filter_service import get_cross_filter_service
    zones, poles = operator_layers()
    QgsProject.instance().addMapLayers([zones, poles])
    require("the layers of the operator are read by the app", until(
        lambda: zones.id() in plugin.app.PROJECT_LAYERS and poles.id() in plugin.app.PROJECT_LAYERS and idle(), 30))
    listed = modules.modules()
    modules.set_direct(True)  # « Filter directly » of the dock: the panel of the operator applies by itself
    made = model.make_module(listed, "Operator", auto=True, zoom=True)
    listed = model.with_module(listed, made)
    row = row_kinds.create_row(listed, made["id"], "spatial", layer=zones.id(), mode="single_selection",
                               expression='"name"', targets=[poles.id()],
                               settings=dict(geometric_predicates=["Intersect"]))
    listed = model.with_row(listed, made["id"], row)
    modules.save(listed)
    module_id = made["id"]
    sections.open_section(model.section_key(module_id))
    settle(600)
    page = modules.tab(module_id)

    def picker():
        """The control of the spatial filter: built again when a step hands its row a choice of its own."""
        return page.control(page.widgets()[0]["id"])
    control = picker()
    require("the panel of the operator shows a picker of one zone", control is not None
            and control.next is not None and control._line() is not None)
    canvas = iface.mapCanvas()
    to_map = QgsCoordinateTransform(zones.crs(), canvas.mapSettings().destinationCrs(), QgsProject.instance())

    def on(name):
        """The map shows the zone ``name``, close: the zone in it, the map no wider than a few zones."""
        zone, shown = to_map.transformBoundingBox(zone_rect(name)), canvas.extent()
        return shown.contains(zone) and shown.width() < 5 * zone.width() and shown.height() < 5 * zone.height()

    def key_of(name):
        return next(feature[control.widget["key"]] for feature in zones.getFeatures()
                    if feature["name"] == name) if control.widget.get("key") else None

    def steps():
        return len(get_cross_filter_service().history.undo_stack(model.history_key(module_id)))

    def done():
        return modules._feedback is None and modules._pass is None and idle()

    canvas.setExtent(to_map.transformBoundingBox(QgsRectangle(X0 - 50000, Y0 - 50000, X0 + 80000, Y0 + 80000)))
    canvas.refresh()
    settle(300)
    total, before = poles.featureCount(), steps()
    starts, start_pass = [], modules._start_pass

    def counted(module, *more, **options):
        starts.append(module["id"])
        return start_pass(module, *more, **options)
    modules._start_pass = counted
    try:
        line = control._line()
        line.setFocus()
        line.selectAll()
        QTest.keyClicks(line, "zone 13")
        settle(800)
        check("typing a name runs no pass", not starts and not poles.subsetString(), (starts, poles.subsetString()))
        QTest.keyClick(line, Qt.Key.Key_Return)
        typed = until(lambda: len(starts) == 1 and done() and bool(poles.subsetString()), 30)
        check("Enter after the name of a zone filters the layers", typed and poles.featureCount() == ZONES["Zone 13"][1]
              and control.widget["chosen"] == [key_of("Zone 13")],
              (len(starts), poles.subsetString(), poles.featureCount(), control.widget.get("chosen")))
        check("the map goes to the zone", until(lambda: on("Zone 13"), 5),
              (canvas.extent().toString(1), to_map.transformBoundingBox(zone_rect("Zone 13")).toString(1)))
        check("one history step for the zone typed", steps() == before + 1, (steps(), before))
        # The buttons come back once the pass is over and the row has taken its result: wait for them, not a pause.
        check("next is offered after the zone typed",
              until(lambda: control.next.isEnabled() and control.previous.isEnabled(), 10))
        control.next.click()
        nexted = until(lambda: len(starts) == 2 and done() and poles.featureCount() == ZONES["Zone 14"][1], 30)
        check("next goes to the zone after and filters it", nexted
              and control.widget["chosen"] == [key_of("Zone 14")],
              (len(starts), poles.subsetString(), poles.featureCount(), control.widget.get("chosen")))
        check("next is one step of the history", steps() == before + 2, (steps(), before))
        check("the map follows the zone", until(lambda: on("Zone 14"), 5), canvas.extent().toString(1))
        check("next is off at the end of the list", not control.next.isEnabled())
        check("Reset all is offered", not page.reset_button.isHidden() and page.reset_button.isEnabled())
        extent = QgsRectangle(canvas.extent())
        page.reset_button.click()
        settle(800)
        check("Reset all gives the layers back", not poles.subsetString() and poles.featureCount() == total
              and not next(item for item in modules.modules() if item["id"] == module_id)["applied"],
              (poles.subsetString(), poles.featureCount()))
        control = picker()
        check("Reset all clears the choice", control.widget["chosen"] == []
              and next(item for item in modules.modules() if item["id"] == module_id)["rows"][0]["chosen"] == [],
              control.widget.get("chosen"))
        check("Reset all is one step and runs no pass", steps() == before + 3 and len(starts) == 2,
              (steps(), before, len(starts)))
        check("Reset all leaves the map where it is", canvas.extent() == extent, canvas.extent().toString(1))
        modules.run(module_id, "undo")
        settle(800)
        check("Undo takes the layers back", poles.featureCount() == ZONES["Zone 14"][1], poles.subsetString())
        control = picker()
        check("Undo takes the choice back", control.widget["chosen"] == [key_of("Zone 14")]
              and next(item for item in modules.modules() if item["id"] == module_id)["rows"][0]["chosen"]
              == [key_of("Zone 14")] and control.control.feature().attribute("name") == "Zone 14",
              (control.widget.get("chosen"), control.control.feature().attribute("name")))
        check("Undo of Reset all runs no pass", until(done, 5) and len(starts) == 2, len(starts))
    finally:
        modules._start_pass = start_pass
        if runner.pass_running():
            until(done, 30)
        modules.delete(module_id)
        settle(400)
        QgsProject.instance().removeMapLayers([zones.id(), poles.id()])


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
    check("watchdog", False, "The panel recipe exceeded four minutes")
    os._exit(2)


QTimer.singleShot(4 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
