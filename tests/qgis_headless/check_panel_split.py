"""A custom panel of many widgets split into panels that work together, in the complete plugin, run by QGIS with --code.

Same harness as check_panel_summary_widget.py: a disposable --profiles-path, --profile and --noplugins;
FM_LAYOUT_GUI_WORK and FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to
FM_LAYOUT_GUI_WORK/results.json, the pictures to FM_LAYOUT_GUI_WORK/shots.

    docker run --rm --init -m 3g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_panel_split.py; cat /tmp/work/checks.log"

What it holds, on a GeoPackage of 48 places (a type: 24 cafe, 12 bar, 8 museum, 4 atm; half of each type old):

- a panel of eight widgets proposes its split (its filters in one panel, what they show beside) in its menu and, while
  it is edited, above its rows; a panel of three proposes nothing;
- the split is asked first, then made in a session: Undo takes it back, Redo makes it again, Done keeps it;
- the filter the panel held stays on the layer, and the count that moved to the other panel still reads it;
- the two panels work together: closed in the dock, the other panel catches up when it is shown; side by side (one
  in a panel of QGIS of its own), a value unticked in one, the count and the pie of the other follow without Filter;
- a filter widget moved to a panel of its own takes its condition with it: the layer ends with the same filter, each
  panel holds its own part, and Unfilter of one leaves the part of the other;
- a panel made by a split then deleted before Done takes its condition off the layer; Discard writes nothing.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLabel, QPushButton
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()
TYPES = ("cafe", "bar", "museum", "atm")
COUNTS = (24, 12, 8, 4)


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "a custom panel split into panels that work together",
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


def places(name="places"):
    """A GeoPackage of 48 places: a type (24 cafe, 12 bar, 8 museum, 4 atm), stars 1 to 48, half of each type old."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer"
                            "&field=old:integer", name, "memory")
    features, number = [], 0
    for kind, count in zip(TYPES, COUNTS):
        for index in range(count):
            number += 1
            item = QgsFeature(memory.fields())
            item.setAttributes([number, kind, number, index % 2])
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000)))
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
    layer = places()
    project.addMapLayer(layer)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections, editor = dock._fm_modules, dock._fm_sections, dock._fm_layout_editor
    panels = dock._fm_panels
    from filter_mate.adapters.modules import runner, store
    from filter_mate.core.modules import model, split
    from filter_mate.core.modules.apply_plan import settings as fingerprint

    def done():
        return modules._feedback is None and not runner.pass_running() and not modules._auto and idle()

    def stored(module_id):
        return next((tab for tab in store.read_modules(project) if tab["id"] == module_id), None)

    def control(module_id, title):
        tab = modules.tab(module_id)
        row = next(row for row in tab.widgets() if (row["title"] or row["kind"]) == title)
        return tab.control(row["id"])

    def figure(module_id):
        """The number of its count: what the choices of the panels leave, said before the features of the whole layer
        (« 36 of 48 »)."""
        return control(module_id, "Count").value.text().split(" ")[0]

    def row_id(module_id, title):
        return next(row["id"] for row in stored(module_id)["rows"] if (row["title"] or row["kind"]) == title)

    def untick(listed, values):
        if hasattr(listed, "choices"):  # two or three values side by side: a click keeps one of them
            kept = [str(index) for index, value in enumerate(listed.widget["values"]) if value not in values]
            assert len(kept) == 1, kept
            QTest.mouseClick(listed.choices.button(kept[0]), Qt.MouseButton.LeftButton)
            listed.flush()
            return
        for index in range(listed.values.count()):
            item = listed.values.item(index)
            if item.data(Qt.ItemDataRole.UserRole) in values:
                item.setCheckState(Qt.CheckState.Unchecked)
        listed.flush()

    def shot(widget, name, width=440):
        widget.resize(width, max(widget.sizeHint().height(), 120))
        settle(300)
        widget.grab().save(str(SHOTS / name))

    def menu_actions(key):
        menu = panels.build_menu(key, dock)
        names = [action.objectName() for action in menu.actions()] if menu is not None else []
        if menu is not None:
            menu.deleteLater()
        return names

    # --- a panel of three widgets proposes nothing ------------------------------------------------------------------
    small = modules.create("Small", widget=dict(kind="stat", layer=layer.id(), aggregate="count"))
    for widget in (dict(kind="chart", layer=layer.id(), field="type", shape="pie", title="Pie"),
                   dict(kind="values", layer=layer.id(), field="old", title="Old")):
        modules.save_widget(small, widget)
    settle(800)
    check("a panel a dock shows whole proposes no split", modules.split_proposal(small) is None
          and "action_section_split" not in menu_actions(model.section_key(small)), menu_actions(model.section_key(small)))
    modules.delete(small)
    settle(500)

    # --- a panel of eight widgets -----------------------------------------------------------------------------------
    modules.set_direct(True)  # « Filter directly » of the dock: the panels filter at each choice
    pid = modules.create("Places", widget=dict(kind="stat", layer=layer.id(), aggregate="count", title="Count"))
    for widget in (dict(kind="values", layer=layer.id(), field="type", title="Types"),
                   dict(kind="chart", layer=layer.id(), field="type", shape="pie", title="Pie"),
                   dict(kind="values", layer=layer.id(), field="old", title="Old"),
                   dict(kind="chart", layer=layer.id(), field="type", shape="bars", title="Bars"),
                   dict(kind="range", layer=layer.id(), field="stars", title="Stars"),
                   dict(kind="chart", layer=layer.id(), field="stars", shape="histogram", title="Histogram"),
                   dict(kind="summary", layer=layer.id(), field="stars", title="Statistics")):
        modules.save_widget(pid, widget)
    key = model.section_key(pid)
    sections.open_section(key)
    modules.section_opened(key)
    settle(2500)
    tab = modules.tab(pid)
    found = modules.split_proposal(pid)
    check("a panel of eight widgets proposes its filters in one panel and what they show beside",
          found is not None and found.how == split.ROLES and [len(part.rows) for part in found.parts] == [3, 5],
          found)
    check("its menu offers the split", "action_section_split" in menu_actions(key), menu_actions(key))
    check("in use, the panel says nothing of its length", tab.split_button.isHidden())
    check("the count reads the whole layer", until(lambda: control(pid, "Count").value.text() == "48", 15),
          control(pid, "Count").value.text())
    untick(control(pid, "Types"), ("museum", "atm"))
    check("two values unticked filter the layer without Filter",
          until(lambda: "cafe" in layer.subsetString() and done(), 30), layer.subsetString())
    check("the count follows", until(lambda: control(pid, "Count").value.text() == "36 of 48", 15),
          control(pid, "Count").value.text())
    filtered = layer.subsetString()

    # --- asked while the panel is edited, made as a step ------------------------------------------------------------
    require("the session of the panel opens", editor.begin_panel(key))
    settle(800)
    check("edited, the panel says the split proposed above its rows",
          not tab.split_button.isHidden() and "8" in tab.split_button.text() and "2" in tab.split_button.text()
          and bool(tab.split_button.toolTip()), tab.split_button.text())
    bar_menu = editor.panel_menu()
    check("the menu of the session offers it too", bar_menu is not None and any(
        action.objectName() == "action_layout_panel_split" for action in bar_menu.actions()))
    if bar_menu is not None:
        bar_menu.deleteLater()
    shot(tab, "01_long_panel_edit.png")
    tab.split_button.click()
    settle(400)
    bubble = modules._menus[-1] if modules._menus else None
    require("the split is asked first", bubble is not None and len(store.read_modules(project)) == 1)
    words = bubble.findChild(QLabel).text()
    check("the question names each panel and its widgets",
          "Places" in words and "3 widget" in words and "5 widget" in words and "figures" in words, words)
    bubble.grab().save(str(SHOTS / "02_split_asked.png"))
    bubble.findChild(QPushButton, "pushButton_module_confirm").click()
    settle(1200)
    made = store.read_modules(project)
    require("the split makes a second panel right after the first",
            [tab["id"] for tab in made][0] == pid and len(made) == 2, [(tab["id"], tab["title"]) for tab in made])
    other = made[1]["id"]
    check("the filters stay, what they show goes beside, with the options of the panel",
          [row["kind"] for row in made[0]["rows"]] == ["values", "values", "range"]
          and [row["kind"] for row in made[1]["rows"]] == ["stat", "chart", "chart", "chart", "summary"]
          and made[1]["title"] == "Places · figures" and made[1].get("auto") is True
          and made[1]["place"] == made[0]["place"], made)
    check("the split is a step of a session of every panel", editor.editing and editor.editing_host is None)
    editor.undo()
    settle(800)
    check("Undo takes the split back", len(store.read_modules(project)) == 1
          and len(store.read_modules(project)[0]["rows"]) == 8 and modules.tab(other) is None,
          [(tab["id"], len(tab["rows"])) for tab in store.read_modules(project)])
    editor.redo()
    settle(800)
    check("Redo makes it again", [len(tab["rows"]) for tab in store.read_modules(project)] == [3, 5],
          [(tab["id"], len(tab["rows"])) for tab in store.read_modules(project)])
    check("Done keeps it", editor.finish() is not False and not editor.editing
          and [len(tab["rows"]) for tab in store.read_modules(project)] == [3, 5])
    until(done, 30)
    settle(1500)
    other = store.read_modules(project)[1]["id"]

    # --- the filter stays, the panels work together ------------------------------------------------------------------
    check("the filter the panel held stays on the layer", layer.subsetString() == filtered,
          (layer.subsetString(), filtered))
    sections.open_section(model.section_key(other))
    modules.section_opened(model.section_key(other))
    settle(1500)
    check("the count that moved still reads the filtered layer",
          until(lambda: figure(other) == "36", 15), control(other, "Count").value.text())
    check("the panel left with a dock's worth of widgets proposes nothing more",
          modules.split_proposal(pid) is None and modules.split_proposal(other) is None)
    shot(modules.tab(other), "03_figures_panel.png")
    sections.open_section(key)
    modules.section_opened(key)
    settle(1200)
    shot(modules.tab(pid), "04_filters_panel.png")
    untick(control(pid, "Types"), ("bar",))
    check("a value unticked in the panel of the filters filters the layer",
          until(lambda: "bar" not in layer.subsetString() and "cafe" in layer.subsetString() and done(), 30),
          layer.subsetString())
    # In the dock one section shows at a time: the other panel reads its layer again when it comes into view.
    sections.open_section(model.section_key(other))
    modules.section_opened(model.section_key(other))
    check("closed in the dock, the other panel catches up as soon as it is shown",
          until(lambda: figure(other) == "24", 15), control(other, "Count").value.text())
    tick_all = control(pid, "Types")
    for index in range(tick_all.values.count()):
        if tick_all.values.item(index).data(Qt.ItemDataRole.UserRole) == "bar":
            tick_all.values.item(index).setCheckState(Qt.CheckState.Checked)
    tick_all.flush()
    require("the fixture: bar ticked again", until(lambda: "bar" in layer.subsetString() and done(), 30),
            layer.subsetString())
    # Side by side: the panel of the figures in a panel of QGIS of its own, the filters in the dock.
    require("the panel of the figures opens in its own panel of QGIS", panels.detach(model.section_key(other)))
    sections.open_section(key)
    modules.section_opened(key)
    settle(1500)
    check("both panels are in view", modules.tab(pid).in_view() and modules.tab(other).in_view(),
          (modules.tab(pid).in_view(), modules.tab(other).in_view()))
    check("side by side, the count shows the filter", until(lambda: figure(other) == "36", 15),
          control(other, "Count").value.text())
    untick(control(pid, "Types"), ("bar",))
    check("a value unticked in one panel filters the layer again",
          until(lambda: "bar" not in layer.subsetString() and "cafe" in layer.subsetString() and done(), 30),
          layer.subsetString())
    check("the count of the other panel follows without Filter",
          until(lambda: figure(other) == "24", 15), control(other, "Count").value.text())
    check("its pie follows too",
          until(lambda: [bar["value"] for bar in control(other, "Pie").chart.bars if bar["count"]] == ["cafe"], 15),
          control(other, "Pie").chart.bars)

    # --- a filter moved to a panel of its own takes its condition with it ---------------------------------------------
    untick(control(pid, "Old"), (1,))
    check("a second filter of the panel narrows the layer",
          until(lambda: "old" in layer.subsetString() and done(), 30)
          and until(lambda: figure(other) == "12", 15),
          (layer.subsetString(), control(other, "Count").value.text()))
    both = layer.subsetString()
    created = modules.split(pid, parts=[{"title": "Age", "widgets": [row_id(pid, "Old")]}])
    require("a split a caller describes makes its panel", len(created) == 1 and stored(created[0]) is not None
            and stored(created[0])["title"] == "Age", created)
    age = created[0]
    check("the widget keeps its choice in its new panel",
          [row["kind"] for row in stored(age)["rows"]] == ["values"] and stored(age)["rows"][0]["chosen"] == [0],
          stored(age)["rows"])
    # The session of the split stays open longer than the pause of a pass: the passes it asks wait for Done (dropped,
    # they left the condition of the widget with the panel it came from, a filter nobody could take back).
    settle(2500)
    check("while the session lasts, the passes of the split wait",
          editor.editing and set(modules._deferred) == {pid, age} and layer.subsetString() == both,
          (editor.editing, dict(modules._deferred), layer.subsetString()))
    editor.finish()
    check("after Done, the layer holds the same conditions",
          until(lambda: done() and sorted(layer.subsetString().replace("(", "").replace(")", "").split(" AND "))
                == sorted(both.replace("(", "").replace(")", "").split(" AND ")), 40), (layer.subsetString(), both))
    settle(1000)
    check("each panel holds its own part of the filter",
          layer.id() in stored(age).get("applied", {}) and layer.id() in stored(pid).get("applied", {})
          and any("old" in condition for condition in stored(age)["applied"][layer.id()].get("conditions", ()))
          and not any("old" in condition for condition in stored(pid)["applied"][layer.id()].get("conditions", ())),
          (stored(age).get("applied"), stored(pid).get("applied")))
    check("the count still reads both", until(lambda: figure(other) == "12", 15),
          control(other, "Count").value.text())
    check("both panels apply by themselves again, nothing waits for Filter",
          not modules._deferred and not modules._auto
          and stored(age).get("applied_settings") == fingerprint(stored(age))
          and stored(pid).get("applied_settings") == fingerprint(stored(pid)),
          (dict(modules._deferred), dict(modules._auto)))
    untick(control(age, "Old"), (0,))
    check("another choice in the new panel replaces the one that moved, it does not add to it",
          until(lambda: done() and layer.subsetString().count('"old"') == 1 and "(1)" in layer.subsetString(), 30)
          and layer.featureCount() > 0, (layer.subsetString(), layer.featureCount()))
    modules.run(pid, "unfilter")
    check("Unfilter of one panel leaves the part of the other",
          until(lambda: done() and "old" in layer.subsetString() and "type" not in layer.subsetString(), 30),
          layer.subsetString())
    # The panel unfiltered keeps its ticks (« cafe » alone), and the figures of every panel count what the panels
    # choose: 12 of the 48, where the layer shows 24 again. It read the layer before one choice was shared by all the
    # panels (b81809c48); what Unfilter leaves chosen in a panel that filters by itself is still to be settled.
    check("the count says what the panels still choose", until(lambda: figure(other) == "12", 15),
          (control(other, "Count").value.text(), layer.featureCount()))
    modules.run(age, "unfilter")
    check("Unfilter of the other clears the layer", until(lambda: done() and layer.subsetString() == "", 30),
          layer.subsetString())

    # --- a panel made by a split, then deleted before Done: its condition leaves the layer ----------------------------
    types = control(pid, "Types")
    for index in range(types.values.count()):
        if types.values.item(index).data(Qt.ItemDataRole.UserRole) == "bar":
            types.values.item(index).setCheckState(Qt.CheckState.Checked)
    types.flush()
    require("the fixture: the panel filters by its types alone",
            until(lambda: done() and "bar" in layer.subsetString() and "old" not in layer.subsetString(), 30),
            layer.subsetString())
    typed = layer.subsetString()
    kinds_panel, = modules.split(pid, parts=[{"title": "Kinds", "widgets": [row_id(pid, "Types")]}])
    settle(500)
    modules.delete(kinds_panel)
    settle(2500)  # longer than the pause of a pass
    check("the panel deleted in the session, the layer waits for Done",
          editor.editing and stored(kinds_panel) is None and layer.subsetString() == typed,
          (editor.editing, layer.subsetString()))
    editor.abandon()
    settle(2500)
    check("Discard gives the widget back and writes nothing",
          done() and layer.subsetString() == typed and "values" in [row["kind"] for row in stored(pid)["rows"]],
          (layer.subsetString(), stored(pid)["rows"]))
    kinds_panel, = modules.split(pid, parts=[{"title": "Kinds", "widgets": [row_id(pid, "Types")]}])
    settle(500)
    modules.delete(kinds_panel)
    settle(500)
    editor.finish()
    check("after Done, the condition that went with the panel deleted is no longer on the layer",
          until(lambda: done() and layer.subsetString() == "", 30), layer.subsetString())
    check("the panel split holds what it applied, nothing waits",
          not modules._deferred and not modules._auto
          and stored(pid).get("applied_settings") == fingerprint(stored(pid)),
          (dict(modules._deferred), dict(modules._auto)))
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
    check("watchdog", False, "The recipe exceeded five minutes")
    os._exit(2)


QTimer.singleShot(5 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
