"""« Choose » searches a layer too large to read, as EXPLORING (PR 0 of the simplified creation of the panels), in the
complete plugin, run by QGIS with --code.

Same harness as check_panel_split.py: a disposable --profiles-path, --profile and --noplugins; FM_LAYOUT_GUI_WORK and
FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to FM_LAYOUT_GUI_WORK/results.json and
checks.log, the pictures to FM_LAYOUT_GUI_WORK/shots.

    docker run --rm --init -m 3g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_pick_search.py; cat /tmp/work/checks.log"

What it holds, on a GeoPackage of 25 000 points (``id``, ``name`` « Place 00001 »...), in a panel that filters at each
choice: the list searches the layer in place of listing it; a name typed and taken in its list filters by its feature;
the arrows go to another feature, through the whole layer; « Several » says the layer is too large, and « One »
searches again; a filter that leaves few features brings the ordinary list back.

With ``FM_PG`` (``host=fm_pg port=5432 dbname=postgres user=postgres password=fm``, the network and the container of
``check_pg_buffer_expression.py``, and ``--network fm_pg_net`` in place of ``--network none``) the layer is a
PostgreSQL table read with ``estimatedmetadata``, as the project of wyre: its count is estimated (22/12/2026:
17 PASS in LTR).
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsDataSourceUri, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsProviderRegistry,
    QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtWidgets import QComboBox, QToolButton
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
COUNT = 25_000
PG = os.environ.get("FM_PG", "")
TOO_MANY = "This layer has too many features to list them."


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "« Choose » searches a layer too large to read",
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


def places():
    """25 000 points: ``id`` 1 to 25 000, ``name`` « Place 00001 »... In a GeoPackage, or in PostgreSQL with FM_PG."""
    if PG:
        connection = QgsProviderRegistry.instance().providerMetadata("postgres").createConnection(PG, {})
        connection.executeSql("DROP TABLE IF EXISTS public.fm_places")
        connection.executeSql(
            "CREATE TABLE public.fm_places AS SELECT g AS id, 'Place ' || lpad(g::text, 5, '0') AS name, "
            f"ST_SetSRID(ST_MakePoint(650000 + g, 6860000), 2154)::geometry(Point, 2154) AS geom "
            f"FROM generate_series(1, {COUNT}) g")
        connection.executeSql("ALTER TABLE public.fm_places ADD PRIMARY KEY (id)")
        uri = QgsDataSourceUri(PG)
        uri.setDataSource("public", "fm_places", "geom", "", "id")
        uri.setUseEstimatedMetadata(True)
        layer = QgsVectorLayer(uri.uri(False), "places", "postgres")
        assert layer.isValid(), layer.error().message()
        return layer
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=name:string(20)", "places", "memory")
    features = []
    for number in range(1, COUNT + 1):
        item = QgsFeature(memory.fields())
        item.setAttributes([number, f"Place {number:05}"])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / "places.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, "places", "ogr")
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
    if PG:
        check("the layer of PostgreSQL is read with estimatedmetadata, its count estimated",
              QgsDataSourceUri(layer.source()).useEstimatedMetadata(), (layer.source(), layer.featureCount()))
    else:
        check("the layer of the GeoPackage holds 25 000 points", layer.featureCount() == COUNT, layer.featureCount())
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.modules import runner
    from filter_mate.core.modules import model

    def done():
        return modules._feedback is None and not runner.pass_running() and not modules._auto and idle()

    def control(module_id, title):
        tab = modules.tab(module_id)
        row = next(row for row in tab.widgets() if (row["title"] or row["kind"]) == title)
        return tab.control(row["id"])

    def wait():
        settle(400)
        until(done, 60)
        settle(1200)
        until(done, 60)

    def shot(widget, name):
        settle(300)
        widget.grab().save(str(SHOTS / name))

    def kept():
        return [feature["id"] for feature in layer.getFeatures()]

    modules.set_direct(True)  # « Filter directly » of the dock: the panels filter at each choice
    pid = modules.create("Places", widget=dict(kind="stat", layer=layer.id(), aggregate="count", title="Count"))
    modules.save_widget(pid, dict(kind="pick", layer=layer.id(), field="name", key="id", title="Place"))
    key = model.section_key(pid)
    sections.open_section(key)
    modules.section_opened(key)
    settle(2500)
    listed = control(pid, "Place")
    check("the list searches a layer too large to read", until(
        lambda: listed.searching and listed.picker is not None and listed.picker.isVisible(), 30)
        and listed.list.isHidden() and listed.modes.isVisible(),
        (listed.searching, listed.picker, listed.list.isHidden()))
    picker = listed.picker
    combo = picker.findChild(QComboBox)
    lefts = [part.mapTo(listed, part.rect().topLeft()).x() for part in (listed.previous, picker, listed.next)]
    check("its arrows stand on each side of it, as in EXPLORING", lefts == sorted(lefts) and listed.next.isVisible()
          and listed.previous.isVisible() and not listed.next.icon().isNull() and listed.next.isEnabled()
          and not [button for button in picker.findChildren(QToolButton) if button.isVisible()], lefts)
    shot(modules.tab(pid), "01_searched.png")
    edit = combo.lineEdit() if combo is not None else None
    require("its line takes a name", edit is not None)
    check("nothing chosen, its line is empty and says « All »", edit.text() == "" and edit.placeholderText() == "All",
          (edit.text(), edit.placeholderText()))
    picker.grab().save(str(SHOTS / "01b_picker.png"))
    dock.grab().save(str(SHOTS / "01c_dock.png"))
    edit.setFocus()
    QTest.mouseClick(edit, Qt.MouseButton.LeftButton)
    QTest.keyClicks(edit, "Place 12345")

    def row_of(text):
        return next((number for number in range(combo.count()) if combo.itemText(number) == text), -1)

    found = until(lambda: row_of("Place 12345") >= 0, 30)
    check("the name typed is found in the layer", found, dict(
        items=[combo.itemText(number) for number in range(combo.count())][:5], text=edit.text(),
        layer=picker.layer() and (picker.layer().name(), picker.layer().featureCount(), picker.layer().subsetString()),
        display=picker.displayExpression(), model=combo.model().metaObject().className(),
        filter=getattr(combo.model(), "filterValue", lambda: "?")(), editable=combo.isEditable()))
    if found:
        combo.setCurrentIndex(row_of("Place 12345"))
        combo.activated.emit(row_of("Place 12345"))
    wait()
    check("a feature typed and chosen filters by it", kept() == [12345] and listed.widget.get("chosen") == [12345]
          and listed.widget.get("name") == "Place 12345", (kept()[:5], listed.widget))
    shot(modules.tab(pid), "02_chosen.png")
    def state():
        box = picker.findChild(QComboBox)
        return dict(text=box.currentText(), count=box.count(), index=box.currentIndex(),
                    items=[box.itemText(number) for number in range(min(box.count(), 4))],
                    layer=picker.layer() and (picker.layer().subsetString(), picker.layer().featureCount()),
                    copy=listed._copy is not None, display=picker.displayExpression(), fid=picker.feature().id(),
                    stage=listed._stage, filter=layer.subsetString(),
                    applied=next((module.get("applied") for module in modules.modules() if module["id"] == pid), None),
                    unwritten=modules._facets.unwritten(pid, layer))

    check("the feature chosen is shown by its name", until(
        lambda: picker.findChild(QComboBox).currentText() == "Place 12345", 30), state())
    QTest.mouseClick(listed.next, Qt.MouseButton.LeftButton)
    wait()
    chosen = listed.widget.get("chosen") or []
    check("the arrows go to the next name, through the whole layer", len(kept()) == 1
          and chosen == [12346] and kept() == chosen and listed.widget.get("name") == "Place 12346",
          (kept()[:5], chosen, state()))
    QTest.mouseClick(listed.previous, Qt.MouseButton.LeftButton)
    wait()
    check("and back to the one before", kept() == [12345] and listed.widget.get("chosen") == [12345], kept()[:5])
    QTest.mouseClick(listed.next, Qt.MouseButton.LeftButton)
    wait()
    chosen = listed.widget.get("chosen") or []
    QTest.mouseClick(listed.modes.button("multiple_selection"), Qt.MouseButton.LeftButton)
    wait()
    check("several says the layer is too large", listed.several.isVisible() and not listed.several.isEnabled()
          and listed.several.toolTip() == TOO_MANY and not picker.isVisible(),
          (listed.several.isVisible(), listed.several.isEnabled(), listed.several.toolTip()))
    shot(modules.tab(pid), "03_several.png")
    QTest.mouseClick(listed.modes.button("single_selection"), Qt.MouseButton.LeftButton)
    wait()
    check("one searches again", until(lambda: listed.searching and picker.isVisible(), 20)
          and listed.widget.get("chosen") == chosen, (listed.searching, listed.widget))
    layer.setSubsetString('"id" <= 100')  # another filter of the project: few features are left
    wait()
    check("a filter that leaves few features brings the list back", until(
        lambda: not listed.searching and listed.list.isVisible() and len(listed.options) >= 100, 30)
        and not picker.isVisible(), (listed.searching, len(listed.options), listed.list.currentText()))
    shot(modules.tab(pid), "04_listed.png")
    layer.setSubsetString("")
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
