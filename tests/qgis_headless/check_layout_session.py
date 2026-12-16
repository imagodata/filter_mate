"""The session of the layout editor in the complete plugin, run by QGIS with --code.

Same harness as check_layout_keyboard.py: a disposable --profiles-path, --profile and --noplugins;
FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy) and FM_FIXTURES
(make_fixtures.py output). Results go to FM_LAYOUT_GUI_WORK/results.json.

What it holds (audit of 2026-12-06): an entry that is refused says so in the message bar and leaves the
session that is open; Discard asks before it loses changes, and neither asks nor writes in the project when
nothing changed; a tool hidden from the menu of the rail opens no session; the shortcut edits a panel that has
rows when the keyboard is in one that has none; Escape ends the session from its bar; the bar of the session
keeps Done and Discard in view in a small dock; the list of the tools closes with Close; closing the dock ends
the session.

After the review of that change: the bar follows the page of the session into a panel and back to the dock
(it was deleted with the panel, and Filter and Export stayed held); Ctrl+Z from the bar stays with the layout;
a row dragged under the bar still scrolls the panel up; the splitter keeps what the user set during a session
of EXPLORING.

With the layout of EXPLORING: the buttons of its rail and its groups are the handles of the session, a click
or Space does not run them, Tab leaves one and Escape ends the session from it; the drop line is drawn where
the button will go and the rail follows; the button of the title bar has the size of its neighbours and
starts a session of the panel in use, which its bar opens to every panel (check_panel_workflow.py holds the rest).
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import Qgis, QgsApplication, QgsProject, QgsVectorLayer
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QSettings, QTimer, Qt
from qgis.PyQt.QtGui import QCursor, QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (QAbstractButton, QApplication, QDialogButtonBox, QListWidget, QMessageBox,
                                 QPushButton, QWidget)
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "session of the layout editor, complete plugin",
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
    project = QgsProject.instance()
    bar = iface.messageBar()
    explore_floor = dock.frame_exploring.minimumHeight()

    def shown_rows():
        return [editor.rows[key] for key in editor.positions()[host] if editor.rows[key].button.isVisible()]

    def messages():
        return [item.text() for item in bar.items()]

    def answer_discard(role, seen):
        def act():
            box = QApplication.activeModalWidget()
            seen.append(name_of(box))
            if isinstance(box, QMessageBox):
                seen.append(name_of(box.defaultButton()) if box.defaultButton() is not None else "none")
                next(button for button in box.buttons() if box.buttonRole(button) == role).click()
        QTimer.singleShot(300, act)

    # --- an entry that is refused says so, and leaves what is open as it is
    before = len(messages())
    dock._plugin_busy = True
    try:
        check("editing does not start while an operation runs", not editor.begin_panel(host) and not editor.editing)
        settle()
        check("the refusal is said in the message bar", len(messages()) == before + 1, messages()[-1:])
    finally:
        dock._plugin_busy = False
    bar.clearWidgets()
    require("editing of FILTERING starts", editor.begin_panel(host) and editor.is_editing(host))
    settle()
    dock._plugin_busy = True
    try:
        check("another panel is refused while an operation runs, the session stays where it is",
              not editor.begin_panel("exporting") and editor.is_editing(host))
    finally:
        dock._plugin_busy = False
    bar.clearWidgets()

    # --- the bar of the session keeps its way out in view
    def bar_in_view(label):
        settle()
        seen = [button.visibleRegion().boundingRect().size() == button.size()
                for button in (editor.finish_button, editor.abandon_button)]
        check(f"{label}: Done and Discard are whole and in view", all(seen),
              (seen, editor.toolbar.height(), editor.toolbar.width(), dock.width(), dock.height()))
        check(f"{label}: the bar of the session has the height it needs, on one line",
              editor.toolbar.minimumSizeHint().height() <= editor.toolbar.height() <= 56,
              (editor.toolbar.height(), editor.toolbar.minimumSizeHint().height()))

    bar_in_view("FILTERING")

    # --- Discard with nothing changed: no question, nothing written
    project.setDirty(False)
    seen = []
    answer_discard(QMessageBox.ButtonRole.RejectRole, seen)
    QTest.mouseClick(editor.abandon_button, Qt.MouseButton.LeftButton)
    QTest.qWait(500)
    check("Discard with nothing changed asks nothing", not editor.editing and seen and not isinstance(
        QApplication.activeModalWidget(), QMessageBox) and "messageBox_layout_discard" not in seen, seen)
    check("Discard with nothing changed leaves the project unmodified", not project.isDirty())

    # --- Discard with a change: asked, Cancel by default keeps the session and the change
    require("editing of FILTERING starts again", editor.begin_panel(host))
    order = list(editor.positions()[host])
    require("a row moves", editor.move_row(order[0], host, 1))
    moved = list(editor.positions()[host])
    seen = []
    answer_discard(QMessageBox.ButtonRole.RejectRole, seen)
    QTest.mouseClick(editor.abandon_button, Qt.MouseButton.LeftButton)
    settle()
    check("Discard with a change asks first", seen[:1] == ["messageBox_layout_discard"], seen)
    check("Cancel keeps the session and what was done", editor.is_editing(host)
          and list(editor.positions()[host]) == moved)
    # --- the bar stays in view when the panel scrolls
    area = editor.toolbar.parentWidget().parentWidget()
    scroll = area.verticalScrollBar()
    check("FILTERING scrolls in this dock (else the next check means nothing)", scroll.maximum() > 0, scroll.maximum())
    scroll.setValue(scroll.maximum())
    bar_in_view("FILTERING scrolled to its end")
    check("the bar is at the top of what is shown", editor.toolbar.mapTo(area, QPoint(0, 0)).y() <= area.frameWidth() + 1,
          editor.toolbar.mapTo(area, QPoint(0, 0)).y())
    scroll.setValue(0)
    settle()
    first_row = editor.rows[editor.positions()[host][0]].holder
    check("at the top, the bar hides no row", first_row.mapTo(area, QPoint(0, 0)).y()
          >= editor.toolbar.mapTo(area, QPoint(0, 0)).y() + editor.toolbar.height() - 1,
          (first_row.mapTo(area, QPoint(0, 0)).y(), editor.toolbar.height()))
    seen = []
    answer_discard(QMessageBox.ButtonRole.DestructiveRole, seen)
    QTest.mouseClick(editor.abandon_button, Qt.MouseButton.LeftButton)
    settle()
    check("Discard confirmed puts the rows back and ends the session", not editor.editing
          and list(editor.positions()[host]) == order, editor.positions()[host])

    # --- a tool hidden from the menu of the rail opens no session
    from filter_mate.ui.controllers.exploring_tool_choice import LAYOUT_BUTTONS
    coverage = dock._controller_integration.coverage_controller
    require("the rail of a vector layer is shown", until(lambda: coverage.rail().rail_kind() == "vector", 20))
    extras = coverage.rail()
    hidden_before = set(extras.hidden_tools("vector"))
    link = dock.pushButton_checkable_exploring_linking_widgets
    check("hiding a tool from the rail is applied", extras.set_tool_shown("vector", "link", False) and link.isHidden())
    check("it opens no session: the actions stay usable", not editor.editing
          and dock.pushButton_action_filter.isEnabled() == (not editor.blocks_action("filter")), editor.editing)
    check("showing it again is applied too", extras.set_tool_shown("vector", "link", "link" not in hidden_before)
          and link.isHidden() == ("link" in hidden_before) and not editor.editing)

    # --- the shortcut edits a panel that has rows when the keyboard is in one that has none
    sections.open_section("configuration")
    iface.mainWindow().activateWindow()
    settle()
    page = sections._pages["configuration"]
    target = next((child for child in page.findChildren(QWidget)
                   if child.isVisible() and child.focusPolicy() != Qt.FocusPolicy.NoFocus), page)
    target.setFocus(Qt.FocusReason.OtherFocusReason)
    settle()
    inside = focused() is not None and (focused() is page or page.isAncestorOf(focused()))
    check("the keyboard is in CONFIGURATION", inside and editor.active_panel() == "configuration",
          (name_of(focused()), editor.active_panel()))
    dock._toggle_layout_editing()
    settle()
    check("the shortcut starts a session all the same", editor.editing and (
        editor.editing_host in editor.hosts or editor.editing_host == "exploring"), editor.editing_host)

    # --- Escape on the bar of the session ends it
    editor.finish_button.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    QTest.keyClick(focused() or editor.finish_button, Qt.Key.Key_Escape)
    settle()
    check("Escape on the bar of the session ends it", not editor.editing)

    # --- EXPORTING and EXPLORING keep the way out in view too; the list of tools closes with Close
    require("editing of EXPORTING starts", editor.begin_panel("exporting"))
    bar_in_view("EXPORTING")
    editor.finish()
    dialog = editor.show_exploring_tools()
    require("the list of the tools opens a session of EXPLORING", dialog is not None and editor.is_editing("exploring"))
    bar_in_view("EXPLORING")
    check("EXPLORING shows no row inspector: it has no row to select", editor.inspector.isHidden())
    tools = dialog.findChild(QListWidget, "listWidget_layout_exploring_tools")
    box = dialog.findChild(QDialogButtonBox, "buttonBox_layout_tools")
    check("the list of the tools has a name and says how it is used", tools is not None
          and tools.accessibleName() == dialog.windowTitle() and bool(tools.toolTip()))
    close = box.button(QDialogButtonBox.StandardButton.Close) if box is not None else None
    check("it closes with Close, and Done stays the button of the session", close is not None and not [
        button for button in dialog.findChildren(QPushButton) if button.text() == editor.finish_button.text()])
    if close is not None:
        QTest.mouseClick(close, Qt.MouseButton.LeftButton)
        settle()
    check("closing the list keeps the session", dialog.isHidden() and editor.is_editing("exploring"))

    # --- the handles of EXPLORING: the buttons of its rail and its groups move, and do not hold the keyboard
    drag = editor._exploring_drag
    zoom, group = dock.pushButton_exploring_zoom, dock.mGroupBox_exploring_single_selection
    follow = next((handle for handle in drag._widgets("buttons", "vector")
                   if handle.isCheckable() and handle.isVisibleTo(drag.page)), None)
    require("the rail shows a button that can be checked", follow is not None)
    check("the buttons of the rail and the groups are the handles of the session", all(
        handle in drag._handles and handle.isEnabled() for handle in (zoom, follow, group))
        and editor.exploring_button.isVisible(), [name_of(handle) for handle in drag._handles][:6])
    check("what a group holds is held back", not any(
        child.isEnabled() for child in group.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
        if child.objectName() != "widget_layout_group_mark"))  # the guard's own, which follows the ticks
    was_followed = follow.isChecked()
    QTest.mouseClick(follow, Qt.MouseButton.LeftButton)
    follow.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    QTest.keyClick(follow, Qt.Key.Key_Space)
    settle()
    check("a click or Space on a handle does not run its button", follow.isChecked() == was_followed
          and editor.is_editing("exploring"))
    if focused() is follow:
        QTest.keyClick(follow, Qt.Key.Key_Tab)
        settle()
        check("Tab leaves a handle", focused() is not follow, name_of(focused()))
    else:
        check("Tab leaves a handle", False, "the handle did not take the keyboard: " + name_of(focused()))
    kind = editor.exploring_kind()
    table = {button: key for key, button in LAYOUT_BUTTONS[kind].items()}
    shown = [handle for handle in drag._widgets("buttons", kind) if handle.isVisibleTo(drag.page)]
    order_before = list(editor.exploring_order(kind))
    require("the rail shows at least two buttons to move", len(shown) >= 2, [name_of(handle) for handle in shown])
    keys = [table[handle.objectName()] for handle in shown]
    check("with no order saved, the order of the session is the one the rail shows",
          [key for key in order_before if key in keys] == keys, (keys, order_before))
    first, last = shown[0], shown[-1]
    # What a drag does once started (QDrag.exec holds its caller until the drop): the pointer over the first button.
    drag._moving = ("buttons", kind, last.objectName())
    drag._point = first.mapTo(drag.page, QPoint(first.width() // 2, 1))
    before, visible = drag._indicate()
    line_y = drag._line.mapTo(drag.page, QPoint(0, 0)).y()
    check("the drop line is drawn above the button under the pointer", before == first.objectName()
          and drag._line.isVisible() and abs(line_y - first.mapTo(drag.page, QPoint(0, 0)).y()) <= 2,
          (before, line_y, first.mapTo(drag.page, QPoint(0, 0)).y()))
    drag._moving = None
    drag._clear_indicator()
    moved = editor.move_exploring_item("buttons", kind, last.objectName(), before, visible)
    settle()
    now = [handle for handle in drag._widgets("buttons", kind) if handle.isVisibleTo(drag.page)]
    check("the button dropped there is the first of the rail", moved and now and now[0] is last
          and editor.exploring_order(kind)[0] == table[last.objectName()] and not drag._line.isVisible(),
          [name_of(handle) for handle in now])
    editor.undo()
    settle()
    check("Undo puts the rail back in its order", list(editor.exploring_order(kind)) == order_before,
          editor.exploring_order(kind))
    follow.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    QTest.keyClick(follow, Qt.Key.Key_Escape)
    settle()
    check("Escape on a handle ends the session", not editor.editing)
    check("the handles are plain buttons again", not drag._handles and follow.isEnabled()
          and not editor.exploring_button.isVisible())
    QTest.mouseClick(follow, Qt.MouseButton.LeftButton)
    settle()
    check("and a click runs them", follow.isChecked() != was_followed)
    QTest.mouseClick(follow, Qt.MouseButton.LeftButton)
    settle()

    # --- an unticked group keeps what it had enabled (its fold button); nothing drives EXPLORING meanwhile
    unticked = dock.mGroupBox_exploring_multiple_selection

    def held_by(box):
        return [(name_of(child), child.isEnabled()) for child in box.findChildren(
            QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)]

    require("a group of EXPLORING is unticked", not unticked.isChecked())
    held = held_by(unticked)
    check("an unticked group has widgets of its own enabled", any(enabled for _name, enabled in held), held)
    require("the session of EXPLORING starts for the groups", editor.begin_panel("exploring"))
    settle()
    from filter_mate.adapters.public_api.exploring_drive import set_exploring
    refusals = []
    for request in ({"press": ["zoom"]}, {"tools": {"follow": not was_followed}}, {"layer": dock.current_layer.id()}):
        try:
            refusals.append(set_exploring(dock, **request))
        except ValueError as error:
            refusals.append(str(error))
    check("a script or the agent drives nothing of EXPLORING during its session", all(
        isinstance(refusal, str) and "rearranging" in refusal for refusal in refusals)
        and follow.isChecked() == was_followed, refusals)
    editor.finish()
    settle()
    check("what an unticked group holds is as it was before the session", not unticked.isChecked()
          and held_by(unticked) == held, [pair for pair in zip(held, held_by(unticked)) if pair[0] != pair[1]])
    check("and the rail is driven again", "pressed" in set_exploring(dock, press=["zoom"]))

    # --- what the dock does at a change of layer (every widget enabled, another group ticked), during a session
    def groups_now():
        return {box.objectName(): (box.isChecked(), held_by(box)) for box in (
            dock.mGroupBox_exploring_single_selection, unticked, dock.mGroupBox_exploring_custom_selection)}

    def other_group(tick):
        dock.set_widgets_enabled_state(True)
        (unticked if tick else group).setChecked(True)
        settle()

    def differences(wanted):
        return [(name, wanted[name], now) for name, now in groups_now().items() if now != wanted[name]]

    other_group(True)
    other_group(False)  # once round first: the dock folds the groups it unticks
    at_first = groups_now()
    other_group(True)
    alone = groups_now()
    other_group(False)
    require("the groups are back as they were", groups_now() == at_first, differences(at_first))
    require("the session of EXPLORING starts for a change of group", editor.begin_panel("exploring"))
    settle()
    other_group(True)
    editor.finish()
    settle()
    check("a group ticked for another during the session leaves both as it does without one",
          groups_now() == alone, differences(alone))
    other_group(False)
    check("and the groups come back as they were", groups_now() == at_first, differences(at_first))

    # --- the button of the title bar: the size of its neighbours, a panel in and out, every panel from its bar
    bar = dock._fm_title_bar
    check("the layout button has the size of the buttons of the title bar", editor.toggle.isVisible()
          and editor.toggle.size() == bar.close_button.size(), (editor.toggle.size(), bar.close_button.size()))
    QTest.mouseClick(editor.toggle, Qt.MouseButton.LeftButton)
    settle()
    check("it starts a session of the panel in use", editor.editing and editor.editing_host is not None
          and editor.editing_host == editor.panel_to_edit() and editor.toggle.isChecked(), editor.editing_host)
    check("which its bar opens to every panel", editor.widen() and editor.editing_host is None
          and editor.is_editing("filtering") and editor.is_editing("exploring"), editor.editing_host)
    settle()
    QTest.mouseClick(editor.toggle, Qt.MouseButton.LeftButton)
    settle()
    check("a second click shows the way out and does not leave", editor.editing and editor.toggle.isChecked())
    check("Done ends it", editor.finish() and not editor.editing and not editor.toggle.isChecked())
    require("the session of EXPLORING starts again", editor.begin_panel("exploring"))
    page_floor = dock.frame_exploring.minimumHeight()
    editor.finish()
    settle()
    check("after the session EXPLORING has its own height again", dock.frame_exploring.minimumHeight() <= page_floor
          and dock.frame_exploring.minimumHeight() == explore_floor, (dock.frame_exploring.minimumHeight(), explore_floor))

    # --- the bar of the session follows its page: out of the dock, into another panel, back to the dock
    panels = dock._fm_panels
    filter_button = dock.pushButton_action_filter

    def bar_alive(where):
        alive = not sip.isdeleted(editor.toolbar)
        check("the bar of the session is still there " + where, alive)
        return alive

    sections.open_section(host)
    settle()
    filter_before = filter_button.isEnabled()
    require("editing of FILTERING starts in the dock", editor.begin_panel(host))
    order = list(editor.positions()[host])
    editor.move_row(order[0], host, 1)
    settle()
    require("FILTERING leaves the dock during its session", panels.detach(host))
    settle(400)
    panel = panels.panel(host)
    if bar_alive("once its section is in a panel of its own"):
        check("it went to that panel, Done and Discard in view", panel is not None
              and panel.isAncestorOf(editor.toolbar) and not editor.finish_button.visibleRegion().isEmpty()
              and not editor.abandon_button.visibleRegion().isEmpty(), name_of(editor.toolbar.parentWidget()))
        editor.undo_button.setFocus(Qt.FocusReason.TabFocusReason)
        settle()
        check("Ctrl+Z from the bar stays with the layout, not with the filters", editor.active_panel() == host
              and editor.is_editing(editor.active_panel()), (editor.active_panel(), name_of(focused())))
    require("EXPORTING leaves the dock too", panels.detach("exporting"))
    settle(400)
    panels.move(host, panels.panel("exporting"))
    settle(400)
    if bar_alive("once its section is moved into another panel"):
        check("it is in the panel that took the section", panels.panel(host) is not None
              and panels.panel(host).isAncestorOf(editor.toolbar))
    panels.panel(host).close()  # the X of the panel: its sections go back to the dock, the panel is deleted
    settle(600)
    sections.open_section(host)
    settle()
    if bar_alive("once the panel is closed"):
        check("it is back in the dock, Done in view", dock.isAncestorOf(editor.toolbar)
              and not editor.finish_button.visibleRegion().isEmpty(), name_of(editor.toolbar.parentWidget()))
    check("the session went on through all of it", editor.is_editing(host)
          and list(editor.positions()[host])[1] == order[0])
    check("Done ends it", editor.finish() and not editor.editing)
    settle()
    check("Filter is given back as it was, nothing stays held", filter_button.isEnabled() == filter_before
          and not editor._frozen, (filter_button.isEnabled(), filter_before, len(editor._frozen)))
    require("a session starts again afterwards", editor.begin_panel("exporting"))
    bar_in_view("EXPORTING after the panels")
    editor.abandon()
    panels.attach_all()
    settle(400)

    # --- a row dragged under the pinned bar still scrolls the panel up
    sections.open_section(host)
    settle()
    require("editing of FILTERING starts for a drag", editor.begin_panel(host))
    settle()
    viewport = editor._pinned
    if check("the bar is pinned over the page that scrolls", viewport is not None):
        page = editor.hosts[host].page
        scroll = viewport.parentWidget().verticalScrollBar()
        scroll.setValue(scroll.maximum())
        settle()
        start = scroll.value()
        under_bar = QPoint(viewport.width() // 2, editor.toolbar.height() // 2)
        editor.toolbar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)  # as a drag sets it
        below = viewport.childAt(under_bar)
        check("a drag over the bar reaches the page under it", below is page or page.isAncestorOf(below),
              name_of(below))
        editor._hover = host, editor.positions()[host][-1]
        QCursor.setPos(viewport.mapToGlobal(under_bar))
        settle()
        editor._autoscroll()
        check("the panel scrolls up with the pointer under the bar", start > 0 and scroll.value() < start,
              (start, scroll.value(), viewport.mapFromGlobal(QCursor.pos()).y()))
        editor._clear_drag_mark()
        editor.toolbar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
    editor.abandon()

    # --- the splitter keeps what the user set during a session of EXPLORING
    require("editing of EXPLORING starts for the splitter", editor.begin_panel("exploring"))
    settle()
    roomed = editor._roomed
    if check("EXPLORING was given room for the bar", roomed is not None and roomed[2] is not None):
        splitter = roomed[2]
        handle = splitter.handle(1)
        grab = QPoint(handle.width() // 2, handle.height() // 2)

        def mouse(kind, point, button, buttons):
            QApplication.sendEvent(handle, QMouseEvent(
                kind, QPointF(point), QPointF(handle.mapToGlobal(point)), button, buttons,
                Qt.KeyboardModifier.NoModifier))

        mouse(QEvent.Type.MouseButtonPress, grab, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        mouse(QEvent.Type.MouseMove, grab + QPoint(0, 24), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        mouse(QEvent.Type.MouseButtonRelease, grab + QPoint(0, 24), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        settle()
        set_by_user = splitter.sizes()
        check("the handle of the splitter was moved", set_by_user != roomed[3], (roomed[3], set_by_user))
        editor.finish()
        settle()
        check("what the user set during the session is kept", splitter.sizes() == set_by_user,
              (set_by_user, splitter.sizes(), roomed[3]))
    editor.finish()
    settle()
    check("EXPLORING has its own height again after that session too",
          dock.frame_exploring.minimumHeight() == explore_floor, dock.frame_exploring.minimumHeight())

    # --- the session always ends (audit of 2026-12-07)
    editor_module = sys.modules[type(editor).__module__]
    store = editor_module.layout_store
    real_write = store.write

    def refused(*_args, **_kwargs):
        raise editor_module.panel_layout.LayoutError("the bench refuses the write")

    def retries():
        return [button for item in iface.messageBar().items() for button in item.findChildren(QPushButton)
                if button.text() == "Retry"]

    sections.open_section(host)
    settle()
    require("editing of FILTERING starts for the save checks", editor.begin_panel(host))
    order = list(editor.positions()[host])
    store.write = refused
    try:
        editor.move_row(order[0], host, 1)
        settle()
        check("a layout that cannot be saved is said on the bar", bool(editor._save_error))
        check("Done ends the session all the same", editor.finish() and not editor.editing)
        settle()
        check("a warning offers Retry", len(retries()) == 1, len(retries()))
        check("what was done stays on screen", list(editor.positions()[host])[1] == order[0])
    finally:
        store.write = real_write
    saved_path = str(WORK / "saved-after-retry.qgz")
    check("the project is saved", QgsProject.instance().write(saved_path))
    check("the layout was written again before it", not editor._save_error, editor._save_error)
    reread = QgsProject()
    reread.read(saved_path)
    rows = json.loads(reread.readEntry("FilterMate", "ui_layout")[0] or "{}").get("rows", {}).get(host, [])
    check("and the saved file holds it", rows[1:2] == [order[0]], rows)
    settle()
    check("the warning with Retry is gone once written", not retries(), len(retries()))

    filter_before = filter_button.isEnabled()
    require("a session for Discard", editor.begin_panel(host))
    editor.move_row(list(editor.positions()[host])[0], host, 1)
    dock._plugin_busy = True
    try:
        editor._refresh_discard()
        check("Discard is greyed while an operation runs, and says why", not editor.abandon_button.isEnabled()
              and bool(editor.abandon_button.toolTip()), editor.abandon_button.toolTip())
        check("Done is not", editor.finish_button.isEnabled())
    finally:
        dock._plugin_busy = False
    editor._refresh_discard()
    check("Discard comes back once the operation ends", editor.abandon_button.isEnabled())
    editor._confirm_discard = lambda: True
    check("one Discard ends the session", editor.abandon(confirm=True) and not editor.editing)
    del editor._confirm_discard

    require("a session for Escape on a chip", editor.begin_panel(host))
    chip = next(button for button in sections.top_rail.findChildren(QAbstractButton) if button.isVisible())
    QTest.keyClick(chip, Qt.Key.Key_Escape)
    settle()
    check("Escape on a chip of a rail ends the session", not editor.editing, name_of(chip))

    require("a session before the dock floats", editor.begin_panel(host))
    dock.setFloating(True)
    settle(400)
    check("floating the dock keeps the session", editor.is_editing(host))
    dock.setFloating(False)
    settle(400)
    check("docking it again keeps it too", editor.is_editing(host))
    dock.hide()
    settle(400)
    check("hiding the dock ends the session", not editor.editing)
    dock.show()
    settle(400)
    check("shown again, nothing is held", not editor._frozen and filter_button.isEnabled() == filter_before,
          (len(editor._frozen), filter_button.isEnabled(), filter_before))

    require("a session of EXPLORING", editor.begin_panel("exploring"))
    if panels.detach("exploring"):
        settle(400)
        exploring_panel = panels.panel("exploring")
        check("the bar of EXPLORING went into its panel, Done in view", not sip.isdeleted(editor.toolbar)
              and exploring_panel is not None and exploring_panel.isAncestorOf(editor.toolbar)
              and not editor.finish_button.visibleRegion().isEmpty(), name_of(editor.toolbar.parentWidget()))
        check("Done ends the session of EXPLORING out of the dock", editor.finish() and not editor.editing)
        exploring_panel.close()
        settle(600)
    else:
        check("EXPLORING leaves the dock during its session", False)

    # --- closing the dock ends the session, as Done
    sections.open_section(host)
    require("editing of FILTERING starts a last time", editor.begin_panel(host))
    order = list(editor.positions()[host])
    editor.move_row(order[0], host, 1)
    moved = list(editor.positions()[host])
    dock.close()
    settle()
    check("closing the dock ends the session and keeps what was done", not editor.editing
          and list(editor.positions()[host]) == moved, editor.editing)

    check("no unhandled Python exception", not ERRORS, ERRORS[:1])
    plugin.unload()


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
    check("watchdog", False, "The session recipe exceeded four minutes")
    os._exit(2)


QTimer.singleShot(4 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
