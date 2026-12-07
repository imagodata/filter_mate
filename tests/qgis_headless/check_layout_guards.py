"""What holds while a panel is being edited, in the complete plugin, run by QGIS with --code.

Same harness as check_layout_keyboard.py: a disposable --profiles-path, --profile and --noplugins;
FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy) and FM_FIXTURES
(make_fixtures.py output). Results go to FM_LAYOUT_GUI_WORK/results.json.

What it holds (audit of 2026-12-06):
- E4: the actions the editor froze stay disabled whatever business code does meanwhile (the dock enabling every
  widget, the Unfilter menu after a filter changed, Compare after a pin), and Done gives them the state their own
  rules give then, not the one kept at the start of the session;
- E3: the operations of scripts, REST, MCP and the agent wait while the panel they act for is edited, said why;
  the agent leaves the custom tabs alone during any session. A custom tab's runner and EXPORTING are not held by
  an edit of FILTERING.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import Qgis, QgsApplication, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QSettings, QTimer
from qgis.PyQt.QtTest import QTest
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "what holds while a panel is being edited, complete plugin",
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


def settle(ms=400):
    QTest.qWait(ms)  # the Unfilter menu follows a filter after its own short delay
    QCoreApplication.processEvents()


class _NothingProtected:
    def name_of(self, _reference):
        return None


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
    compare = dock._controller_integration.compare_controller
    unfilter_menu = dock._unfilter_menu
    require("Unfilter and Compare are there", unfilter_menu is not None and compare is not None
            and compare.button is not None)
    unfilter, compare_button = dock.pushButton_action_unfilter, compare.button
    dock._fm_sections.open_section("filtering")
    iface.mainWindow().activateWindow()
    settle()

    from filter_mate.adapters.agent.modules_tools import ModuleTools
    from filter_mate.adapters.modules import store
    from filter_mate.adapters.public_api import operations
    from filter_mate.core.agent.tool_executor import ToolFailure
    from filter_mate.filtermate_api.accessors.main_thread import QGISBusy
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor

    def rules():
        """What the business rules give the two buttons now, run outside any session."""
        dock.select_tabTools_index()
        compare._sync_button()
        return unfilter.isEnabled(), compare_button.isEnabled()

    # --- E4: a filter and a pin make Unfilter and Compare available
    source.setSubsetString("\"name\" IS NOT NULL")
    compare.pin()
    settle()
    require("before the session: Unfilter and Compare available", unfilter.isEnabled() and compare_button.isEnabled(),
            (unfilter.isEnabled(), compare_button.isEnabled()))

    require("editing of FILTERING starts", editor.begin_panel("filtering") and editor.is_editing("filtering"))
    settle()
    check("the session holds Unfilter and Compare", not unfilter.isEnabled() and not compare_button.isEnabled(),
          (unfilter.isEnabled(), compare_button.isEnabled()))

    held = ("pushButton_action_filter", "pushButton_action_unfilter", "pushButton_action_undo_filter",
            "pushButton_action_compare")

    def enabled_held():
        return [name for name in held if getattr(dock, name).isEnabled()]

    dock.set_widgets_enabled_state(True)
    settle()
    check("the dock enabling every widget leaves the frozen actions disabled", not enabled_held(), enabled_held())
    unfilter_menu.refresh_enabled()
    check("the Unfilter menu refreshing leaves it disabled", not unfilter.isEnabled())
    source.setSubsetString("\"name\" <> ''")  # a filter changes: the Unfilter menu follows it by itself
    settle()
    check("a filter changing meanwhile leaves Unfilter disabled", not unfilter.isEnabled())
    compare.pin()
    check("a pin taken meanwhile leaves Compare disabled", not compare_button.isEnabled())
    dock.select_tabTools_index()
    settle()
    check("the action bar recomputed leaves the frozen actions disabled", not enabled_held(), enabled_held())

    # --- E3, during the same session
    report = operations.clear_filters([source])
    check("an operation of a script waits while FILTERING is edited", report.details.get("busy") is True
          and "FILTERING" in (report.error or ""), report.error)
    check("the filter is still there", bool(source.subsetString()), source.subsetString())
    accessor = QGISFilterMateAccessor(public_api=plugin.get_public_api(), plugin=plugin)
    try:
        accessor.apply_filter(source.id(), "\"name\" = 'none'", "bench")
        refused = ""
    except QGISBusy as error:
        refused = str(error)
    check("a filter of REST, MCP or the agent waits too, said why", "FILTERING" in refused, refused)
    check("its filter is not applied", source.subsetString() == "\"name\" <> ''", source.subsetString())
    reason = getattr(operations, "editing_reason", lambda _panel: "missing")("exporting")
    check("an edit of FILTERING does not hold EXPORTING", reason == "", reason)
    tabs = store.read_modules()
    try:
        ModuleTools(dock, _NothingProtected()).run("create_module", {"title": "Made by the agent"})
        said = ""
    except ToolFailure as error:
        said = str(error)
    check("the agent cannot change the custom tabs during the session", "rearranging" in said, said)
    check("no tab was made", store.read_modules() == tabs, len(store.read_modules()))
    check("the session is still open", editor.is_editing("filtering"))
    # A session nobody sees holds nothing outside the dock: hiding the dock ends it, as Done does (spec of the
    # reliable exit, 2026-12-07), so no filter of a script, of REST or of the agent waits on a hidden dock.
    dock.hide()
    QTest.qWait(200)
    hidden = operations.editing_reason("filtering")
    check("hiding the dock ends the session: it holds no operation", hidden == "" and not editor.editing,
          (hidden, editor.editing))
    dock.show()
    QTest.qWait(300)
    check("shown again, nothing is held and no session came back", operations.editing_reason("filtering") == ""
          and not editor.editing, operations.editing_reason("filtering"))
    require("editing of FILTERING starts again", editor.begin_panel("filtering") and editor.is_editing("filtering"))

    # --- E4: things change before Done, the way business code disables them unseen
    source.setSubsetString("")
    compare.unpin()
    settle()
    require("Done ends the session", editor.finish() and not editor.editing)
    settle()
    after = (unfilter.isEnabled(), compare_button.isEnabled())
    check("after Done, Unfilter and Compare are as their rules say", after == rules(), (after, rules()))
    check("nothing is filtered or pinned: both unavailable", after == (False, False), after)

    # --- E4: only a pin removed during a session, which Compare's rule sees and the state kept at the freeze does not
    compare.pin()
    settle()
    require("pinned again: Compare available", compare_button.isEnabled())
    require("a second session starts", editor.begin_panel("filtering"))
    compare.unpin()
    settle()
    require("Done ends it", editor.finish())
    settle()
    after = compare_button.isEnabled()
    check("the pin removed meanwhile: Compare after Done as its rule says", after == rules()[1], (after, rules()))

    # --- E3, once the session is over
    source.setSubsetString("\"name\" IS NOT NULL")
    report = operations.clear_filters([source])
    check("the operation runs once the session is over", not report.error and not source.subsetString(),
          report.error)
    try:
        answer = ModuleTools(dock, _NothingProtected()).run("create_module", {"title": "Made by the agent"})
        made = answer["module"]["id"]
    except ToolFailure as error:
        made = ""
        check("the agent makes a tab once the session is over", False, error)
    if made:
        check("the agent makes a tab once the session is over", any(tab["id"] == made for tab in store.read_modules()))
        ModuleTools(dock, _NothingProtected()).run("remove_module", {"module_id": made})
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
    check("watchdog", False, "The guards recipe exceeded four minutes")
    os._exit(2)


QTimer.singleShot(4 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
