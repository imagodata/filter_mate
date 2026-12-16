"""Layout editing with the keyboard, in the complete plugin, run by QGIS with --code.

Same harness as check_layout_editing_gui.py: a disposable --profiles-path, --profile and --noplugins;
FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy) and FM_FIXTURES
(make_fixtures.py output). Results go to FM_LAYOUT_GUI_WORK/results.json.

What it holds (audit of 2026-12-06): Tab and Shift+Tab leave the button of a row being edited (they were
swallowed with every other key, and the keyboard stayed on the row for good); Alt+Up and Alt+Down move the
row; Escape ends the session; the menu opens from the keyboard; a double click leaves no button held down;
a row no panel shows and an insertion line Qt deleted raise nothing.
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
from qgis.PyQt.QtCore import QCoreApplication, QPoint, QSettings, QTimer, Qt
from qgis.PyQt.QtGui import QContextMenuEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "layout editing with the keyboard, complete plugin",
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


def settle():
    QTest.qWait(150)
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
    host = "filtering"
    dock._fm_sections.open_section(host)
    iface.mainWindow().activateWindow()
    settle()

    def shown_rows():
        return [editor.rows[key] for key in editor.positions()[host] if editor.rows[key].button.isVisible()]

    # With the row of tabs, FILTERING is three cards and the band: its rows are there while its layout is edited.
    policies = {key: row.button.focusPolicy() for key, row in editor.rows.items()}
    require("editing of the panel starts", editor.begin_panel(host) and editor.is_editing(host))
    settle()
    require("FILTERING shows at least three rows", len(shown_rows()) >= 3, len(shown_rows()))
    first, second = shown_rows()[0], shown_rows()[1]
    policy_before = policies[first.key]
    check("the button of an edited row is a Tab stop", first.button.focusPolicy() == Qt.FocusPolicy.StrongFocus,
          first.button.focusPolicy())

    # --- Tab and Shift+Tab leave the row
    first.button.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    require("the window takes the keyboard (else nothing below means anything)", focused() is first.button,
            name_of(focused()))
    check("the focus that came with Tab selects the row", editor._selected == first.key, editor._selected)
    QTest.keyClick(first.button, Qt.Key.Key_Tab)
    settle()
    check("Tab leaves the button of the row", focused() is not first.button, name_of(focused()))
    first.button.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    QTest.keyClick(first.button, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    settle()
    check("Shift+Tab leaves the button of the row", focused() is not first.button, name_of(focused()))
    second.button.setFocus(Qt.FocusReason.BacktabFocusReason)
    settle()
    check("the row reached with the keyboard is the selected one", editor._selected == second.key, editor._selected)

    # --- Tab goes down the rows as they are shown, and stops on no grip
    def walk(start, key, modifier=Qt.KeyboardModifier.NoModifier):
        start.setFocus(Qt.FocusReason.TabFocusReason)
        settle()
        QTest.keyClick(focused(), key, modifier)
        settle()
        return focused()

    def grip_of(row):
        return next(handle for handle in row.handles if handle.objectName() == "toolButton_layout_row_grip")

    def stop_of(row):  # what holds the keyboard for a row: its button, its grip when the button is disabled
        return row.button if row.button.isEnabled() else grip_of(row)

    stops = [stop_of(row) for row in shown_rows()]
    reached = [walk(above, Qt.Key.Key_Tab) for above in stops[:-1]]
    check("Tab goes from a row to the one shown below it", reached == stops[1:], [name_of(w) for w in reached])
    reached = [walk(below, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier) for below in stops[1:]]
    check("Shift+Tab goes from a row to the one shown above it", reached == stops[:-1],
          [name_of(w) for w in reached])
    check("a grip is a Tab stop only where the button of the row is disabled",
          all((grip_of(row).focusPolicy() == Qt.FocusPolicy.StrongFocus) != row.button.isEnabled()
              for row in shown_rows()), [row.button.isEnabled() for row in shown_rows()])
    disabled = [row for row in shown_rows() if not row.button.isEnabled()]
    if disabled and shown_rows().index(disabled[-1]) > 0:
        # The plugin enables the button of a row, then disables it again (a rule of the panel, a layer that
        # loads): each time, the stop of the row is the one that can take the keyboard.
        off = disabled[-1]
        above = stop_of(shown_rows()[shown_rows().index(off) - 1])
        off.button.setEnabled(True)
        settle()
        check("a row whose button comes on is reached on its button", walk(above, Qt.Key.Key_Tab) is off.button,
              name_of(focused()))
        above.setFocus(Qt.FocusReason.TabFocusReason)
        settle()
        off.button.setEnabled(False)
        settle()
        QTest.keyClick(focused(), Qt.Key.Key_Tab)
        settle()
        check("and on its grip once the button went off again", focused() is grip_of(off), name_of(focused()))
    disabled = [row for row in shown_rows() if not row.button.isEnabled()]
    if disabled:
        last, before = disabled[-1], list(editor.positions()[host])
        grip_of(last).setFocus(Qt.FocusReason.TabFocusReason)
        settle()
        check("the grip of a row whose button is disabled selects it", editor._selected == last.key, editor._selected)
        QTest.keyClick(grip_of(last), Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
        settle()
        check("Alt+Up on that grip moves the row and keeps the keyboard",
              editor.positions()[host].index(last.key) == before.index(last.key) - 1 and focused() is grip_of(last),
              (editor.positions()[host], name_of(focused())))
        QTest.keyClick(grip_of(last), Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
        settle()
        check("Alt+Down on that grip moves it back", list(editor.positions()[host]) == before)
    else:
        check("a row whose button is disabled is in the fixture (else the grip path is not exercised)", False)

    # --- Alt+Up / Alt+Down move the row and keep the keyboard on it
    order = list(editor.positions()[host])
    first.button.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    QTest.keyClick(first.button, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    settle()
    check("Alt+Up on the first row changes nothing", list(editor.positions()[host]) == order)
    QTest.keyClick(first.button, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    settle()
    moved = list(editor.positions()[host])
    check("Alt+Down moves the row one place down", moved.index(first.key) == order.index(first.key) + 1
          and sorted(moved) == sorted(order), moved)
    check("the keyboard stays on the row that moved", focused() is first.button, name_of(focused()))
    check("the move is one step of the history", editor.history.can_undo() if hasattr(editor.history, "can_undo")
          else bool(editor.history.undo_stack))
    after = [stop_of(row) for row in shown_rows()]
    reached = [walk(above, Qt.Key.Key_Tab) for above in after[:-1]]
    check("after a move, Tab still follows the rows as shown", after != stops and reached == after[1:],
          [name_of(w) for w in reached])
    first.button.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    QTest.keyClick(first.button, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    settle()
    check("Alt+Up moves it back", list(editor.positions()[host]) == order, editor.positions()[host])
    keypad = Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.KeypadModifier
    QTest.keyClick(first.button, Qt.Key.Key_Down, keypad)
    settle()
    check("Alt+Down moves the row when the arrow carries the keypad flag (macOS, numeric pad)",
          list(editor.positions()[host]) == moved, editor.positions()[host])
    QTest.keyClick(first.button, Qt.Key.Key_Up, keypad)
    settle()
    QTest.keyClick(first.button, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier)
    settle()
    check("Alt+Shift+Down is not the shortcut", list(editor.positions()[host]) == order, editor.positions()[host])
    QTest.keyClick(first.button, Qt.Key.Key_Down)
    QTest.keyClick(first.button, Qt.Key.Key_A)
    settle()
    check("any other key is held back: still editing, same order", editor.is_editing(host)
          and list(editor.positions()[host]) == order)

    # --- the menu from the keyboard opens on the row, not where the pointer is
    asked = []
    real_menu = editor.row_menu
    editor.row_menu = lambda row_id, position: asked.append((row_id, position))
    try:
        QApplication.sendEvent(first.button, QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, QPoint(0, 0),
                                                              QPoint(-500, -500)))
    finally:
        editor.row_menu = real_menu
    centre = first.button.mapToGlobal(first.button.rect().center())
    check("the menu asked from the keyboard opens on the button", asked == [(first.key, centre)], asked)

    # --- a double click leaves no button held down
    QTest.mouseDClick(first.button, Qt.MouseButton.LeftButton)
    settle()
    check("a double click leaves the button up and the session open", not first.button.isDown()
          and editor.is_editing(host))
    check("the second press of a double click can start a drag", editor._press is not None
          and editor._press[2] == first.key, editor._press)
    QTest.mouseRelease(first.button, Qt.MouseButton.LeftButton)
    settle()

    # --- an insertion line Qt deleted with its page is made again
    names = [key for key in editor.positions()[host] if key != first.key]
    editor._indicate(host, names, 0)
    sip.delete(editor._lines[host])
    try:
        editor._indicate(host, names, 1)
        check("an insertion line deleted by Qt is made again", editor._lines[host].isVisible())
    except RuntimeError as error:
        check("an insertion line deleted by Qt is made again", False, repr(error))
    editor._clear_drag_mark()

    # --- Escape ends the session and keeps what was done
    first.button.setFocus(Qt.FocusReason.TabFocusReason)
    settle()
    QTest.keyClick(first.button, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    settle()
    QTest.keyClick(first.button, Qt.Key.Key_Escape)
    settle()
    check("Escape ends the session", not editor.editing)
    kept = list(editor.positions()[host])  # the relation and the distance are in the band again
    check("Escape keeps the move, as Done does", len(kept) > 1 and kept == [key for key in moved if key in kept], kept)
    check("the button gets back the focus policy it had", first.button.focusPolicy() == policy_before,
          (first.button.focusPolicy(), policy_before))
    checked = first.button.isChecked()
    check("after Escape the keyboard is no longer on the button", focused() is not first.button, name_of(focused()))
    if focused() is not None:
        QTest.keyClick(focused(), Qt.Key.Key_Space)
        settle()
    check("Space after Escape does not run the button", first.button.isChecked() == checked)

    # --- a session of the whole dock edits also a row no panel shows (the source row lent to EXPLORING):
    # it has no menu, and asking for it raises nothing (the audit met KeyError: None)
    require("editing of the whole dock starts", editor.begin() and editor.editing_host is None)
    real_host_of = editor.host_of
    editor.host_of = lambda row_id: None
    try:
        editor.row_menu(first.key, centre)
        check("the menu of a row no panel shows does nothing", True)
    except Exception as error:
        check("the menu of a row no panel shows does nothing", False, repr(error))
    finally:
        editor.host_of = real_host_of
    editor.finish()
    check("the session of the whole dock ends", not editor.editing)

    # --- EXPLORING: Alt+Up / Alt+Down move a button of its rail and a group, and keep the keyboard on them
    require("editing of EXPLORING starts", editor.begin_panel("exploring"))
    settle()
    drag = editor._exploring_drag
    kind = editor.exploring_kind()
    page = dock._fm_sections._pages["exploring"]
    alt = Qt.KeyboardModifier.AltModifier

    def shown_handles(category):
        return [widget for widget in drag._widgets(category, kind) if widget.isVisibleTo(page)]

    for category, label in (("buttons", "button of the rail"), ("groups", "group")):
        handles = shown_handles(category)
        require(f"EXPLORING shows at least two handles ({label})", len(handles) >= 2, len(handles))
        moving, below = handles[0], handles[1]
        steps = len(editor.history.undo_stack)
        moving.setFocus(Qt.FocusReason.TabFocusReason)
        settle()
        QTest.keyClick(moving, Qt.Key.Key_Up, alt)
        settle()
        check(f"Alt+Up on the first {label} changes nothing", shown_handles(category) == handles
              and len(editor.history.undo_stack) == steps)
        QTest.keyClick(moving, Qt.Key.Key_Down, alt)
        settle()
        now = shown_handles(category)
        check(f"Alt+Down moves the {label} one place down", now[:2] == [below, moving]
              and sorted(map(name_of, now)) == sorted(map(name_of, handles)), [name_of(w) for w in now])
        check(f"it is one step of the history ({label})", len(editor.history.undo_stack) == steps + 1)
        check(f"the keyboard stays on the {label} that moved", focused() is moving, name_of(focused()))
        QTest.keyClick(moving, Qt.Key.Key_Down)
        settle()
        check(f"an arrow without Alt moves no {label}", shown_handles(category) == now)
        QTest.keyClick(moving, Qt.Key.Key_Up, alt)
        settle()
        check(f"Alt+Up puts the {label} back", shown_handles(category) == handles, [name_of(w) for w in handles])
    check("moved and moved back, EXPLORING has no change to discard", not editor.changed())
    editor.finish()
    settle()
    check("the session of EXPLORING ends", not editor.editing)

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
    check("watchdog", False, "The keyboard recipe exceeded four minutes")
    os._exit(2)


QTimer.singleShot(4 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
