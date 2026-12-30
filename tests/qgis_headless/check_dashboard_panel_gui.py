"""The dashboard of a project of 5.1 opened in the complete plugin, and the panels that took over from it, run by QGIS
with --code (review of 2026-12-13).

Same harness as check_panel_workflow.py: a disposable --profiles-path, --profile and --noplugins; FM_LAYOUT_GUI_WORK
and FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to FM_LAYOUT_GUI_WORK/results.json.

    docker run --rm --init -m 3g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_dashboard_panel_gui.py; cat /tmp/work/checks.log"

What it holds, through the panels controller of the dock and QgsProject.read, as a user opens a project:

- the dashboard (a range and a chart that filter a GeoPackage layer over a filter of the user, and a count) becomes
  one panel that applies by itself and reads applied, the filter as it was, no pass and no step at the opening; the
  project is said changed once QGIS is done reading it, and the message bar says which panel the dashboard is now;
  another project read before the event loop ran is not said changed;
- Undo of the first pass of that panel gives back the layers and the choice of before (no « Changes to apply »);
  Redo the choice of the pass;
- a layer unavailable at the opening (its file gone) keeps its widgets in the old entry, and no panel is made of
  them; its file back and the project saved and opened again, they are converted, and Unfilter leaves the filter of
  the user alone;
- a value with a backslash, quoted as 5.1 quoted it (QGIS escapes it, the provider not): the panel holds it, and its
  Unfilter takes it out;
- create_widget without a panel, twice in one request: one panel, opened;

and what the dashboard was checked for in check_agent_chat.py until it went, for a panel: the condition the user wrote
too, taken out without the user's; a choice refused while the layer is edited, the filter and what the panel holds
kept; a layer of the panel removed without an error; the count and the chart following a filter written elsewhere.
(A range whose field grew is widened when its widget is saved again: check_widget_domain_refresh.py.)
"""
import faulthandler
import json
import os
from pathlib import Path
import shutil
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsProjectBadLayerHandler,
    QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, QTimer
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
START = time.monotonic()
USER = '"pop" < 5000'
TYPES = ("urban", "rural", "coast")


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the dashboard of 5.1 opened as a panel, complete plugin",
              "results": RESULTS, "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def check(label, condition, detail=""):
    RESULTS.append({"label": label, "passed": bool(condition), "detail": str(detail)[:500]})
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(f"{'PASS' if condition else 'FAIL'} {label}" + (f": {str(detail)[:500]}" if not condition else "")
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


class Unavailable(QgsProjectBadLayerHandler):
    """A layer whose source is missing stays in the project, unavailable, without the dialog of QGIS."""

    def handleBadLayers(self, layers):  # noqa: N802
        pass


def communes(name, values=None):
    """A GeoPackage of 60 communes: pop 100 to 6000, a type, and a text that may hold a backslash."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=pop:integer&field=type:string(20)"
                            "&field=dir:string(20)", name, "memory")
    features = []
    for index in range(60):
        item = QgsFeature(memory.fields())
        item.setAttributes([index + 1, 100 * (index + 1), TYPES[index % 3],
                            (values or ("plain",))[index % len(values or ("plain",))]])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + index, 6860000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / f"{name}.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer, path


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
    start = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer", "start", "memory")
    QgsProject.instance().addMapLayer(start)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.agent.agent_widgets import quote_field, quote_value, value_quoter
    from filter_mate.adapters.modules import dashboard, rows, runner, store
    from filter_mate.core.agent.widgets import conjuncts, dumps, layer_conditions, parse, recomposed
    from filter_mate.core.modules import kinds, model
    from filter_mate.core.modules.apply_plan import settings as criteria
    from filter_mate.core.services.cross_filter_service import get_cross_filter_service
    from filter_mate.config.feedback_config import FeedbackLevel, get_feedback_level
    check("the messages are at their default level", get_feedback_level() is FeedbackLevel.NORMAL, get_feedback_level())
    # What the message bar of QGIS shows, not what is asked of ``feedback``: a level may keep it back (30/12/2026)
    message_bar = qgis.utils.iface.messageBar()

    def said():
        return [(item.text(), item.level() == Qgis.MessageLevel.Success) for item in message_bar.items()
                if item.text().startswith(("The dashboard", "Undone: ", "Done again: "))]
    starts, start_pass = [], modules._start_pass

    def counted(module, page, *more, **options):
        starts.append(module["id"])
        return start_pass(module, page, *more, **options)
    modules._start_pass = counted
    project = QgsProject.instance()

    def history(module_id):
        return len(get_cross_filter_service().history.undo_stack(model.history_key(module_id)))

    def done():
        return modules._feedback is None and not runner.pass_running() and idle()

    def dashboard_of(layer, extra=()):
        population = dict(kinds.get("range").make(dict(id="w1", kind="range", layer_id=layer.id(),
                                                       layer_name=layer.name(), field="pop", title="Population"),
                                                  minimum=100, maximum=6000, integer=True), low=1000)
        number = kinds.get("stat").make(dict(id="w2", kind="stat", layer_id=layer.id(), layer_name=layer.name(),
                                             field=""), aggregate="count")
        kind = dict(kinds.get("chart").make(dict(id="w3", kind="chart", layer_id=layer.id(), layer_name=layer.name(),
                                                 field="type"), numeric=False),
                    applied_pick=dict(values=["urban"], named=list(TYPES), others=False))
        return parse(dumps([population, number, kind, *extra]))

    def project_of_5_1(name, widgets_of, quote=None, values=None):
        """A project file as 5.1 left it: the filter of the user, then the conditions of the widgets."""
        other = QgsProject()
        layer, path = communes(name, values)
        other.addMapLayer(layer)
        widgets = widgets_of(layer)
        own = layer_conditions(widgets, layer.id(), quote_field, quote or value_quoter(layer))
        assert layer.setSubsetString(recomposed(USER, (), own)), own
        other.writeEntry(dashboard.SCOPE, dashboard.KEY, dumps(widgets))
        file_name = str(WORK / f"{name}.qgz")
        assert other.write(file_name)
        subset = layer.subsetString()
        del other
        return file_name, path, subset, own

    def opened(file_name):
        starts.clear()
        message_bar.clearWidgets()
        require(f"{Path(file_name).name} is read", project.read(file_name))
        settle(1500)
        until(done, 10)

    # --- the dashboard of a project of 5.1, opened ------------------------------------------------------------------
    file_name, _path, subset, own = project_of_5_1("communes", dashboard_of)
    opened(file_name)
    layer = project.mapLayersByName("communes")[0]
    panels = store.read_modules(project)
    panel = panels[0] if len(panels) == 1 else {}
    check("one panel, named after its layer, that applies by itself", panel.get("title") == "communes"
          and panel.get("auto") is True and len(panel.get("rows", ())) == 3, panels)
    check("the old entry is gone", not project.readEntry(dashboard.SCOPE, dashboard.KEY, "")[1])
    check("the filter of the layer is the same", layer.subsetString() == subset, (layer.subsetString(), subset))
    check("no pass and no step at the opening", not starts and history(panel.get("id", "m1")) == 0,
          (starts, history(panel.get("id", "m1"))))
    pid = panel.get("id", "m1")
    tab = modules.tab(pid)
    check("the panel reads applied, nothing to apply", tab is not None and panel.get("applied_settings")
          == criteria(panel) and tab._status.text() == "Filter applied · 1 layer(s) · Applies automatically",
          tab._status.text() if tab is not None else None)
    check("the project is said changed once QGIS read it", project.isDirty() is True)
    check("the message bar says once which panel the dashboard is now",
          said() == [("The dashboard of this project is now the panel “communes”.", True)], said())

    # --- Undo and Redo of its first pass -------------------------------------------------------------------------
    sections.open_section(model.section_key(pid))
    settle(800)
    control = tab.control(tab.widgets()[0]["id"])
    control.low.setValue(2000)
    control.flush()
    check("a choice runs its first pass", until(lambda: starts and done(), 15) and len(starts) == 1, starts)
    settle(800)
    passed = layer.subsetString()
    check("the pass replaced the bound of the dashboard", '"pop" >= 2000' in conjuncts(passed)
          and '"pop" >= 1000' not in conjuncts(passed) and USER in conjuncts(passed), passed)
    modules.run(pid, "undo")
    settle(800)
    until(done, 10)
    check("Undo of the first pass gives the layer back", layer.subsetString() == subset, layer.subsetString())
    check("and the choice the panel opened with", tab.widgets()[0]["low"] == 1000
          and store.read_modules(project)[0]["rows"][0]["low"] == 1000, tab.widgets()[0].get("low"))
    modules.refresh_status()
    check("the panel reads applied again, nothing to apply", tab._status.text()
          == "Filter applied · 1 layer(s) · Applies automatically", tab._status.text())
    modules.run(pid, "redo")
    settle(800)
    until(done, 10)
    check("Redo gives the pass back, and its choice", layer.subsetString() == passed and tab.widgets()[0]["low"] == 2000,
          (layer.subsetString(), tab.widgets()[0].get("low")))
    check("neither Undo nor Redo ran a pass", len(starts) == 1, starts)
    sections.open_section("filtering")
    settle(800)
    check("the fixture: the panel is out of view", not tab.isVisible())
    for command, words, expected in (("undo", "Undone: ", subset), ("redo", "Done again: ", passed)):
        message_bar.clearWidgets()
        modules.act(None, command)
        settle(800)
        until(done, 10)
        check(f"{command} of a panel out of view is said in the message bar", layer.subsetString() == expected
              and [text.startswith(words) and success for text, success in said()] == [True],
              (layer.subsetString(), said()))

    # --- another project read before the event loop ran --------------------------------------------------------------
    plain = QgsProject()
    plain.addMapLayer(QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer", "plain", "memory"))
    plain_file = str(WORK / "plain.qgz")
    assert plain.write(plain_file)
    del plain
    opened(plain_file)
    baseline = project.isDirty()
    project.read(file_name)  # converted...
    project.read(plain_file)  # ...and another one read at once
    settle(1500)
    check("a project read right after the converted one is not said changed", project.isDirty() is baseline is False
          and project.fileName() == plain_file and not said(), (project.isDirty(), baseline, said()))

    # --- a layer unavailable at the opening ----------------------------------------------------------------------
    unavailable = Unavailable()
    project.setBadLayerHandler(unavailable)
    file_name, path, subset, own = project_of_5_1("moved", dashboard_of)
    shutil.move(path, path + ".away")
    opened(file_name)
    moved = project.mapLayersByName("moved")[0]
    check("the fixture: the layer is there, unavailable", not moved.isValid())
    check("its widgets stay in the old entry, no panel is made of them", store.read_modules(project) == []
          and project.readEntry(dashboard.SCOPE, dashboard.KEY, "")[1] and not said(),
          (store.read_modules(project), said()))
    shutil.move(path + ".away", path)
    moved.setDataSource(moved.source(), "moved", "ogr")
    check("the fixture: its file back, the layer holds its filter again", moved.isValid()
          and moved.subsetString() == subset, moved.subsetString())
    saved = str(WORK / "moved_again.qgz")
    assert project.write(saved)
    opened(saved)
    moved = project.mapLayersByName("moved")[0]
    panels = store.read_modules(project)
    check("opened again, its widgets are a panel holding their conditions", len(panels) == 1
          and panels[0].get("applied", {}).get(moved.id(), {}).get("conditions") == own
          and not project.readEntry(dashboard.SCOPE, dashboard.KEY, "")[1], panels)
    if panels:
        modules.run(panels[0]["id"], "unfilter")
        until(done, 10)
    check("its Unfilter leaves the filter of the user alone", moved.subsetString() == USER, moved.subsetString())

    # --- a value with a backslash, quoted as 5.1 quoted it ------------------------------------------------------------
    def folders(layer):
        values = kinds.get("values").make(dict(id="w1", kind="values", layer_id=layer.id(), layer_name=layer.name(),
                                               field="dir", title=""), values=["C:\\data", "plain"])
        return parse(dumps([dict(values, chosen=["C:\\data"])]))

    file_name, _path, subset, own = project_of_5_1("folders", folders, quote=quote_value, values=("C:\\data", "plain"))
    opened(file_name)
    folder_layer = project.mapLayersByName("folders")[0]
    panels = store.read_modules(project)
    check("the condition of 5.1 is what the panel holds", len(panels) == 1 and own[0].count("\\\\") == 1
          and panels[0]["applied"].get(folder_layer.id(), {}).get("conditions") == own
          and panels[0]["rows"][0]["chosen"] == ["C:\\data"], (own, panels))
    if panels:
        modules.run(panels[0]["id"], "unfilter")
        until(done, 10)
    check("its Unfilter takes it out", folder_layer.subsetString() == USER, folder_layer.subsetString())

    # --- create_widget without a panel, twice in one request ----------------------------------------------------------
    from types import SimpleNamespace
    from filter_mate.adapters.agent.modules_tools import ModuleTools
    project.clear()
    settle(500)
    layer, _path = communes("agent")
    project.addMapLayer(layer)
    settle(500)
    sections.open_section("filtering")
    settle(300)
    turn = {}
    first = ModuleTools(dock, SimpleNamespace(name_of=lambda _id: None), turn).run(
        "create_widget", {"kind": "range", "layer": "agent", "field": "pop"})
    settle(300)
    second = ModuleTools(dock, SimpleNamespace(name_of=lambda _id: None), turn).run(
        "create_widget", {"kind": "stat", "layer": "agent", "aggregate": "count"})
    settle(300)
    panels = store.read_modules(project)
    check("two widgets of one request without a panel: one panel", [len(tab["rows"]) for tab in panels] == [2]
          and first["module"]["id"] == second["module"]["id"], (panels, first.get("note"), second.get("note")))
    # Above FILTERING the dock names no active panel (the bar serves FILTERING): the panel is the one the row shows
    key = model.section_key(panels[0]["id"]) if panels else ""
    view = getattr(modules, "_view", None)
    check("the panel made is open, above FILTERING", bool(panels) and sections.is_open(key)
          and (view is None or view.showing() == (key, "filtering")),
          (key, view.showing() if view is not None else None, modules.active_id()))
    third = ModuleTools(dock, SimpleNamespace(name_of=lambda _id: None), {}).run(
        "create_widget", {"kind": "stat", "layer": "agent", "aggregate": "count", "title": "Again"})
    settle(300)
    check("a widget of another request without a panel goes to it: the panel above FILTERING is the panel open",
          third["module"]["id"] == first["module"]["id"] and len(store.read_modules(project)) == 1
          and "new custom panel" not in third.get("note", ""), (third.get("note"), len(store.read_modules(project))))
    check("the panel made for a widget is above FILTERING, as create_module makes one without place nor duo",
          panels and (panels[0]["place"], panels[0].get("duo")) == ("top", "filtering")
          and "above FILTERING" in first.get("note", ""), (panels, first.get("note")))

    # --- what the dashboard was checked for, for a panel ------------------------------------------------------------
    def panel_of(widgets, auto=False):
        modules.set_direct(auto)  # « Filter directly » of the dock: the panel filters at each choice, or waits
        made = model.make_module(store.read_modules(project), "Checks")
        found = model.with_module(store.read_modules(project), made)
        for kind, options in widgets:
            row = rows.create_row(found, made["id"], project=project, kind=kind, layer=layer.id(), **options)
            found = model.with_row(found, made["id"], row)
        module = found[-1]
        module["applied_settings"] = criteria(dict(module, rows=[]))
        modules.save(model.with_module(found, module))
        settle(300)
        sections.open_section(model.section_key(made["id"]))
        settle(500)
        return made["id"], modules.tab(made["id"])

    for module in store.read_modules(project):
        modules.delete(module["id"])
    settle(300)
    mid, page = panel_of([("range", dict(field="pop"))])
    layer.setSubsetString('"pop" >= 3000')  # the filter of the user
    control = page.control(page.widgets()[0]["id"])
    control.low.setValue(3000)
    control.flush()
    settle(300)
    modules.run(mid, "filter", confirmed=True)
    until(done, 10)
    check("the condition the user wrote too is written again", conjuncts(layer.subsetString()).count('"pop" >= 3000')
          == 2, layer.subsetString())
    modules.run(mid, "unfilter")
    until(done, 10)
    check("Unfilter takes the panel's out, the user's stays", layer.subsetString() == '"pop" >= 3000',
          layer.subsetString())
    modules.delete(mid)
    settle(300)

    layer.setSubsetString("")
    mid, page = panel_of([("range", dict(field="pop"))], auto=True)
    control = page.control(page.widgets()[0]["id"])
    control.low.setValue(2000)
    control.flush()
    until(lambda: done() and store.read_modules(project)[-1].get("applied"), 15)
    held, applied = layer.subsetString(), store.read_modules(project)[-1].get("applied")
    starts.clear()
    layer.startEditing()
    control.low.setValue(4000)
    control.flush()
    until(lambda: starts and done(), 15)
    settle(500)
    check("a choice while the layer is edited is refused: the filter and what the panel holds stay",
          len(starts) == 1 and layer.subsetString() == held and store.read_modules(project)[-1].get("applied") == applied
          and "Save or discard the edits" in page._status.text(), (starts, layer.subsetString(), page._status.text()))
    layer.rollBack()
    modules.run(mid, "unfilter")
    until(done, 10)
    modules.delete(mid)
    settle(300)

    layer.setSubsetString("")
    mid, page = panel_of([("stat", dict(aggregate="count")), ("chart", dict(field="type"))])
    stat_id, chart_id = (row["id"] for row in page.widgets())
    def shown(count):
        return (page.control(stat_id).value.text().split("/")[-1].strip() == str(count)
                and sum(bar["count"] for bar in page.control(chart_id).bars or ()) == count)

    check("the count and the chart read the layer", until(lambda: shown(60), 10),
          (page.control(stat_id).value.text(), page.control(chart_id).bars))
    layer.setSubsetString('"pop" <= 3000')  # written elsewhere: FILTERING, the user, the agent
    check("they follow a filter written elsewhere", until(lambda: shown(30), 10),
          (page.control(stat_id).value.text(), page.control(chart_id).bars))
    errors = len(ERRORS)
    project.removeMapLayer(layer.id())
    settle(800)
    modules.refresh_status()
    check("a layer of the panel removed leaves no error", len(ERRORS) == errors and modules.tab(mid) is not None,
          ERRORS[errors:errors + 1])
    modules.delete(mid)
    settle(300)
    modules._start_pass = start_pass
    check("no unhandled Python exception", not ERRORS, ERRORS[:1])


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
    check("watchdog", False, "The recipe exceeded four minutes")
    os._exit(2)


QTimer.singleShot(4 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
