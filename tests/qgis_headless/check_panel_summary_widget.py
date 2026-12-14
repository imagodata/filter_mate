"""The summary widget of a custom panel (several statistics of one field, as the Statistical Summary panel of QGIS) in
the complete plugin, run by QGIS with --code.

Same harness as check_dashboard_panel_gui.py: a disposable --profiles-path, --profile and --noplugins;
FM_LAYOUT_GUI_WORK and FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to
FM_LAYOUT_GUI_WORK/results.json, the pictures of the panel to FM_LAYOUT_GUI_WORK/shots.

    docker run --rm --init -m 3g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_panel_summary_widget.py; cat /tmp/work/checks.log"

What it holds, on a GeoPackage of twelve features whose values are known (a number, a text and a date, with NULLs):

- the editor of the dock offers the statistics of the type of the field, ticked by default, and describes them;
- a summary of each type made by the controller of the dock shows exactly what Python's statistics module (and, for
  the quartiles and the minority, QGIS itself on the same values) gives, as the table formats it;
- it follows a filter written on the layer, and the selection (with « n selected of m ») while it follows it; a
  summary over the whole filtered layer ignores the selection;
- create_widget of the agent makes one, refuses a statistic of another type, and its answer holds no value;
- the project written and read again keeps the widgets, which read their layer again;
- its field removed, it shows « — » and why, without an exception.
"""
import faulthandler
import datetime
import json
import os
from pathlib import Path
import statistics as python_statistics
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsStatisticalSummary,
    QgsStringStatisticalSummary, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QDate, QEvent, QSettings, Qt, QTimer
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
VALUES = [4, 8, 15, 16, 23, 42, None, 8, 0.5, 100, None, 7]
NAMES = ["alpha", "beta", "beta", None, "gamma", "alpha", "beta", "", "beta", None, "alpha", "epsilon"]
DAYS = [None if index in (3, 7) else datetime.date(2024, 1, 1) + datetime.timedelta(days=10 * index)
        for index in range(12)]


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the summary widget of a custom panel, complete plugin",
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


def measures(name):
    """A GeoPackage of twelve points: id, value (real), name (text), day (date), with NULLs in each."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=value:double&field=name:string(20)"
                            "&field=day:date", name, "memory")
    features = []
    for index in range(12):
        item = QgsFeature(memory.fields())
        day = DAYS[index]
        item.setAttributes([index + 1, VALUES[index], NAMES[index],
                            QDate(day.year, day.month, day.day) if day is not None else None])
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
    return layer


def among(chosen, counts, best):
    """The value QGIS chose for a minority or a majority, once checked to be one of those with the ``best`` count."""
    assert chosen in [value for value, count in counts.items() if count == best(counts.values())], (chosen, counts)
    return chosen


def expected_numbers(values):
    """The statistics of numbers, from Python's statistics module; the quartiles, and the minority or the majority
    among several as frequent, which QGIS computes its own way, from QGIS on the same values."""
    found = [value for value in values if value is not None]
    qgis_summary = QgsStatisticalSummary()
    qgis_summary.calculate([float(value) for value in found])
    counts = {value: found.count(value) for value in found}
    return dict(count=len(found), sum=sum(found), mean=python_statistics.mean(found),
                median=python_statistics.median(found), stdev=python_statistics.pstdev(found),
                stdev_sample=python_statistics.stdev(found), min=min(found), max=max(found),
                range=max(found) - min(found), minority=among(qgis_summary.minority(), counts, min),
                majority=among(qgis_summary.majority(), counts, max), variety=len(counts),
                q1=qgis_summary.firstQuartile(),
                q3=qgis_summary.thirdQuartile(), iqr=qgis_summary.interQuartileRange(),
                missing=len(values) - len(found))


def expected_texts(values):
    """As QGIS: the least and the greatest text leave an empty text out (QgsStringStatisticalSummary); missing counts
    the NULL values only (QGIS adds the empty texts)."""
    found = [value for value in values if value is not None]
    counts = {value: found.count(value) for value in found}
    qgis_summary = QgsStringStatisticalSummary()
    qgis_summary.calculate(found)
    return dict(count=len(found), distinct=len(counts), missing=len(values) - len(found),
                min=min(value for value in found if value), max=max(found),
                min_length=min(len(value) for value in found), max_length=max(len(value) for value in found),
                mean_length=python_statistics.mean(len(value) for value in found),
                minority=among(qgis_summary.minority(), counts, min),
                majority=among(qgis_summary.majority(), counts, max))


def expected_days(values):
    found = [value for value in values if value is not None]
    return dict(count=len(found), distinct=len(set(found)), missing=len(values) - len(found),
                min=min(found).isoformat(), max=max(found).isoformat(),
                range=(max(found) - min(found)).total_seconds())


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
    from types import SimpleNamespace
    from filter_mate.adapters.agent.modules_tools import ModuleTools
    from filter_mate.adapters.modules import store
    from filter_mate.core.agent.tool_executor import ToolFailure
    from filter_mate.core.modules import model
    from filter_mate.core.modules.widget_types import DATE, NUMBER, SUMMARY_DEFAULTS, SUMMARY_STATISTICS, TEXT
    from filter_mate.ui.dialogs.module_editor import WidgetEditor
    from filter_mate.ui.widgets.row_controls import statistic_names, statistic_text
    project = QgsProject.instance()
    layer = measures("measures")
    project.addMapLayer(layer)
    settle(500)
    names = statistic_names()

    def table(expected, value_type, keys):
        """``{name: text}`` as the table shows the statistics ``keys`` of ``expected``."""
        return {names[key]: statistic_text(expected[key], key, value_type) for key in keys}

    # --- the editor of the dock ------------------------------------------------------------------------------------
    form = WidgetEditor(None, None, project=project, kind="summary")
    form.layer.setCurrentIndex(form.layer.findData(layer.id()))
    offered = {}
    for field in ("name", "value", "day"):
        form.field.setField(field)
        settle(50)
        offered[field] = (tuple(form._statistic_boxes), form.description().get("statistics"), form.is_valid(),
                          form.statistics.isVisibleTo(form))
    check("the editor offers the statistics of the type of the field, its defaults ticked",
          offered == {"name": (SUMMARY_STATISTICS[TEXT], list(SUMMARY_DEFAULTS[TEXT]), True, True),
                      "value": (SUMMARY_STATISTICS[NUMBER], list(SUMMARY_DEFAULTS[NUMBER]), True, True),
                      "day": (SUMMARY_STATISTICS[DATE], list(SUMMARY_DEFAULTS[DATE]), True, True)}, offered)
    form.field.setField("value")
    settle(50)
    for key, box in form._statistic_boxes.items():
        box.setChecked(key in ("q3", "median"))
    described = form.description()
    check("the editor describes the statistics ticked, in the order of the panel of QGIS",
          described.get("kind") == "summary" and described.get("field") == "value"
          and described.get("statistics") == ["median", "q3"] and described.get("scope") == "selection", described)
    for box in form._statistic_boxes.values():
        box.setChecked(False)
    check("an editor with no statistic ticked cannot save", not form.is_valid())
    form.close()
    form.deleteLater()
    settle(100)

    # --- made by the controller of the dock ------------------------------------------------------------------------
    every_number = list(SUMMARY_STATISTICS[NUMBER])
    mid = modules.create("Stats", widget=dict(kind="summary", layer=layer.id(), field="value",
                                              statistics=every_number, title="Values"))
    texts = modules.save_widget(mid, dict(kind="summary", layer=layer.id(), field="name", scope="layer",
                                          statistics=list(SUMMARY_STATISTICS[TEXT])))
    days = modules.save_widget(mid, dict(kind="summary", layer=layer.id(), field="day"))
    sections.open_section(model.section_key(mid))
    settle(800)
    page = modules.tab(mid)
    number_id = page.widgets()[0]["id"]
    stored = store.read_modules(project)[0]["rows"]
    check("the controller stores three summaries, what they show and nothing read",
          [row["kind"] for row in stored] == ["summary"] * 3 and stored[0]["statistics"] == every_number
          and stored[2]["statistics"] == [] and stored[1]["scope"] == "layer"
          and all(set(row) <= {"id", "kind", "layer_id", "layer_name", "title", "field", "statistics", "scope", "on",
                               "icon", "show_title"} for row in stored), stored)

    def shown(row_id):
        control = page.control(row_id) if page is not None else None
        return control.shown() if control is not None else None

    def note(row_id):
        control = page.control(row_id)
        return control.note.text() if not control.note.isHidden() else ""

    numbers = table(expected_numbers(VALUES), NUMBER, every_number)
    words = table(expected_texts(NAMES), TEXT, SUMMARY_STATISTICS[TEXT])
    dates = table(expected_days(DAYS), DATE, SUMMARY_DEFAULTS[DATE])
    check("the statistics of a number are exactly those of Python (quartiles: of QGIS)",
          until(lambda: shown(number_id) == numbers, 15), (shown(number_id), numbers))
    check("those of a text", until(lambda: shown(texts["id"]) == words, 10), (shown(texts["id"]), words))
    check("those of a date, its defaults in their order", until(lambda: shown(days["id"]) == dates, 10)
          and list(shown(days["id"])) == [names[key] for key in SUMMARY_DEFAULTS[DATE]], (shown(days["id"]), dates))
    check("a whole number without decimals, a mean with the ones it needs",
          shown(number_id).get(names["sum"]) == "223.5" and shown(number_id).get(names["count"]) == "10"
          and shown(number_id).get(names["mean"]) == "22.35" and shown(number_id).get(names["median"]) == "11.5",
          shown(number_id))
    check("a span of dates in days", shown(days["id"]).get(names["range"]) == "110 days", shown(days["id"]))
    page.resize(420, page.sizeHint().height())
    settle(300)
    page.grab().save(str(SHOTS / "summary_whole_layer.png"))

    # --- no key in the column: a group that folds, as those of EXPLORING ---------------------------------------------
    from filter_mate.ui.layout.mockup_layout import BAND, COLLAPSE_BUTTON_HEIGHT, _collapse_button

    def stored_row():
        return store.read_modules(project)[0]["rows"][0]

    key, _control, _error, group = page._views[number_id]
    arrow = _collapse_button(group)
    check("a summary filters nothing: no key in the column, a titled group that is not ticked",
          key.isHidden() and group.title() == "Values" and not group.isFlat() and not group.isCheckable()
          and all(view[0].isHidden() for view in page._views.values()),
          (key.isHidden(), group.title(), group.isFlat(), group.isCheckable()))
    check("its arrow is the one of a group of EXPLORING, as high as the title band",
          arrow is not None and arrow.isVisible() and arrow.height() == COLLAPSE_BUTTON_HEIGHT,
          arrow.geometry() if arrow is not None else None)
    group.setCollapsed(True)
    settle(400)
    check("folded, the title band alone, and the project remembers it",
          page.control(number_id).isHidden() and group.height() <= BAND + 2 and stored_row().get("collapsed") is True,
          (group.height(), stored_row()))
    page.grab().save(str(SHOTS / "summary_folded.png"))
    # Its settings saved again (the row is built anew, the panel on screen), then its name alone: the fold stays.
    modules.save_widget(mid, dict(kind="summary", layer=layer.id(), field="value", statistics=every_number,
                                  title="Values", scope="layer"), number_id)
    settle(500)
    group = page._views[number_id][3]
    check("its settings changed, it is still folded and the project still remembers",
          group.isCollapsed() and stored_row().get("collapsed") is True, (group.isCollapsed(), stored_row()))
    modules.save_widget(mid, dict(kind="summary", layer=layer.id(), field="value", statistics=every_number,
                                  title="Values"), number_id)
    settle(500)
    group = page._views[number_id][3]
    check("back to its first settings, folded all the same",
          group.isCollapsed() and stored_row().get("collapsed") is True and stored_row().get("scope") != "layer",
          (group.isCollapsed(), stored_row()))
    group.setCollapsed(False)
    settle(400)
    check("unfolded, its statistics again and nothing left in the project",
          not page.control(number_id).isHidden() and "collapsed" not in stored_row()
          and until(lambda: shown(number_id) == numbers, 10), (stored_row(), shown(number_id)))
    editor = page._layout_editor
    check("the panel is edited", editor.begin_panel(page.host_id()))
    settle(400)
    check("edited, the place of the key stays empty", page._views[number_id][0].isHidden())
    from qgis.PyQt.QtWidgets import QApplication
    qgis.utils.iface.mainWindow().activateWindow()
    settle(200)
    stop = editor._key_stop(editor.rows[number_id])
    stop.setFocus(Qt.FocusReason.TabFocusReason)
    settle(200)
    check("the keyboard reaches its row on the grip, for want of a key",
          stop.objectName() == "toolButton_layout_row_grip" and QApplication.focusWidget() is stop,
          (stop.objectName(), QApplication.focusWidget().objectName() if QApplication.focusWidget() else None))
    editor.finish()
    settle(600)
    page = modules.tab(mid)
    key, _control, _error, group = page._views[number_id]
    # A panel of counts never shown: QGIS says the state of each group at its first show, which is no change.
    other = modules.create("Counts", widget=dict(kind="stat", layer=layer.id(), aggregate="count", title="All"))
    for title in ("Again", "And again"):
        modules.save_widget(other, dict(kind="stat", layer=layer.id(), aggregate="count", title=title))
    settle(300)
    asked, save = [], modules.save
    modules.save = lambda *args, **kwargs: (asked.append(1), save(*args, **kwargs))[1]
    try:
        sections.open_section(model.section_key(other))
        settle(700)
    finally:
        modules.save = save
    check("the first show of a panel of counts saves nothing", not asked, len(asked))
    modules.save([panel for panel in modules.modules() if panel["id"] != other])
    settle(500)
    sections.open_section(model.section_key(mid))
    settle(700)
    page = modules.tab(mid)
    key, _control, _error, group = page._views[number_id]
    check("the edit over, still no key and the group as it was",
          key.isHidden() and not group.isFlat() and not group.isCheckable() and group.title() == "Values"
          and _collapse_button(group).isVisible() and until(lambda: shown(number_id) == numbers, 10),
          (key.isHidden(), group.isFlat(), group.title()))

    # --- a filter, then a selection ----------------------------------------------------------------------------------
    layer.setSubsetString('"id" <= 6')
    filtered = table(expected_numbers(VALUES[:6]), NUMBER, every_number)
    check("they follow a filter written on the layer", until(lambda: shown(number_id) == filtered, 10)
          and until(lambda: shown(texts["id"]) == table(expected_texts(NAMES[:6]), TEXT, SUMMARY_STATISTICS[TEXT]), 5),
          (shown(number_id), filtered))
    layer.selectByExpression('"id" IN (1, 2, 3)')
    selected = table(expected_numbers(VALUES[:3]), NUMBER, every_number)
    check("a summary that follows the selection shows it, and says how many of how many",
          until(lambda: shown(number_id) == selected and note(number_id) == "3 selected of 6", 10),
          (shown(number_id), note(number_id)))
    check("one over the whole filtered layer does not",
          shown(texts["id"]) == table(expected_texts(NAMES[:6]), TEXT, SUMMARY_STATISTICS[TEXT])
          and note(texts["id"]) == "", (shown(texts["id"]), note(texts["id"])))
    page.grab().save(str(SHOTS / "summary_selection.png"))
    layer.removeSelection()
    check("the selection cleared, back to the filtered layer", until(lambda: shown(number_id) == filtered
                                                                     and note(number_id) == "", 10),
          (shown(number_id), note(number_id)))
    layer.setSubsetString("")

    # --- the agent ----------------------------------------------------------------------------------------------
    tools = ModuleTools(dock, SimpleNamespace(name_of=lambda _id: None))
    made = tools.run("create_widget", {"kind": "summary", "layer": "measures", "field": "name", "module": mid,
                                       "statistics": ["count", "distinct", "majority"], "title": "Names"},
                     share_values=False)
    check("create_widget makes a summary, its answer names what it shows and no value",
          made["widget"].get("kind") == "summary"
          and made["widget"].get("statistics") == ["count", "distinct", "majority"]
          and "beta" not in json.dumps(made) and "alpha" not in json.dumps(made), made.get("widget"))
    try:
        tools.run("create_widget", {"kind": "summary", "layer": "measures", "field": "name", "module": mid,
                                    "statistics": ["median"]})
        refused = ""
    except ToolFailure as exc:
        refused = str(exc)
    check("a statistic of another type is refused with those of the field", "text field: median" in refused
          and "majority" in refused, refused)
    agent_id = made["widget"]["id"]
    page = modules.tab(mid)
    check("the summary of the agent reads its layer", until(lambda: shown(agent_id) == table(
        expected_texts(NAMES), TEXT, ("count", "distinct", "majority")), 10), shown(agent_id))

    # --- written and read again ------------------------------------------------------------------------------------
    path = str(WORK / "summary.qgz")
    require("the project is written", project.write(path))
    before = store.read_modules(project)
    require("the project is read again", project.read(path))
    settle(1500)
    until(idle, 10)
    reopened = store.read_modules(project)
    check("the panel and its summaries come back as they were", [row for module in reopened for row in module["rows"]]
          == [row for module in before for row in module["rows"]], reopened)
    layer = project.mapLayersByName("measures")[0]
    sections.open_section(model.section_key(mid))
    settle(800)
    page = modules.tab(mid)
    check("they read their layer again", page is not None and until(lambda: shown(number_id) == numbers, 15),
          shown(number_id))

    # --- its field gone --------------------------------------------------------------------------------------------
    errors = len(ERRORS)
    require("the fixture: the field is removed",
            layer.dataProvider().deleteAttributes([layer.fields().indexOf("value")]))
    layer.updateFields()
    gone = {names[key]: "—" for key in every_number}
    check("its field gone, it shows — and why", until(lambda: shown(number_id) == gone
                                                      and "no longer in the layer" in note(number_id), 10),
          (shown(number_id), note(number_id)))
    check("the others still read", shown(days["id"]) == dates, shown(days["id"]))
    page.grab().save(str(SHOTS / "summary_field_gone.png"))
    check("a field gone raises nothing", len(ERRORS) == errors, ERRORS[errors:errors + 1])
    modules.delete(mid)
    settle(300)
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
