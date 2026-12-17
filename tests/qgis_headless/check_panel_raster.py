"""The widgets of a raster in a custom panel, in the complete plugin, run by QGIS with --code.

Same harness as check_panel_cloud.py; its rasters are made here. What it holds:

- a range reads the ends of the raster, draws its pixels as bars (the one of the ground cut, and said) read in the
  background, the same before Filter and after it;
- Filter keeps the pixels asked, Undo, Redo and Unfilter go with it, the band says the area kept;
- the classes of a land cover are those of its legend: their names, colours and areas;
- one click filters a raster and a vector layer; EXPLORING says the filter of the panel, and reads its own;
- a raster of three bands is refused, with the reason; the form offers the other two, with the widgets they take;
- saved and opened again, the panel shows what it filtered and still unfilters it.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

import numpy as np
from osgeo import gdal, osr
from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsMapRendererSequentialJob, QgsMapSettings,
    QgsPalettedRasterRenderer, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, QSize, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QComboBox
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the widgets of a raster in a custom panel",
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
    """A GeoPackage of 48 places: a type (24 cafe, 12 bar, 8 museum, 4 atm), stars 1 to 48, half of each type old.
    Not on one line: QGIS 4.4.0 stops on a C++ error when it reprojects an extent without a height, and says so in a
    dialog that waits for a click."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer"
                            "&field=old:integer", name, "memory")
    features, number = [], 0
    for kind, count in zip(TYPES, COUNTS):
        for index in range(count):
            number += 1
            item = QgsFeature(memory.fields())
            item.setAttributes([number, kind, number, index % 2])
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000 + number % 5)))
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


SIDE, PIXEL = 200, 0.5  # a hundred metres: 4 pixels for a square metre, one hectare in all
CLASSES = {1: ("Bâti", "#d7301f"), 2: ("Route", "#969696"), 3: ("Herbe", "#a1d76a"), 5: ("Eau", "#2b8cbe")}


def heights():
    """The ground at 0, a roof of 40 by 50 pixels at 6 m, one of 20 by 20 at 11.5 m, trees from 1 to 5 m, and a corner
    of 10 by 10 without a value."""
    values = np.zeros((SIDE, SIDE), "float32")
    values[20:60, 20:70] = 6
    values[100:120, 100:120] = 11.5
    values[150:160, 0:100] = np.linspace(1, 5, 100, dtype="float32")
    values[:10, :10] = -9999
    return values


def land_cover():
    values = np.full((SIDE, SIDE), 3, "uint8")
    values[20:60, 20:70] = 1
    values[80:90, :] = 2
    values[180:, :] = 5
    return values


def raster(name, *bands):
    path = str(WORK / f"{name}.tif")
    kind = gdal.GDT_Float32 if bands[0].dtype == "float32" else gdal.GDT_Byte
    made = gdal.GetDriverByName("GTiff").Create(path, SIDE, SIDE, len(bands), kind)
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(2154)
    made.SetProjection(crs.ExportToWkt())
    made.SetGeoTransform((650000, PIXEL, 0, 6860100, 0, -PIXEL))
    for number, values in enumerate(bands, 1):
        if kind == gdal.GDT_Float32:  # before the pixels: GDAL leaves out the blocks of zeros, read back as NoData
            made.GetRasterBand(number).SetNoDataValue(-9999)
        made.GetRasterBand(number).WriteArray(values)
    made = None
    layer = QgsRasterLayer(path, name, "gdal")
    assert layer.isValid(), layer.error().message()
    return layer


def drawn(layer, column, row):
    """The colour the map gives a pixel over a red ground: red where the raster is transparent."""
    settings = QgsMapSettings()
    settings.setLayers([layer])
    settings.setDestinationCrs(layer.crs())
    settings.setExtent(layer.extent())
    settings.setOutputSize(QSize(SIDE, SIDE))
    settings.setBackgroundColor(QColor("#ff0000"))
    job = QgsMapRendererSequentialJob(settings)
    job.start()
    job.waitForFinished()
    return job.renderedImage().pixelColor(column, row).name()


def pixels(layer):
    """The pixels that hold a value now, sorted."""
    from filter_mate.adapters.qgis.coverage_layers.raster_adapter import read_band_array
    read = read_band_array(layer.dataProvider(), 1, layer.extent(), SIDE, SIDE)
    return np.sort(read[np.isfinite(read)], axis=None)


def rows_of(control):
    """``[(code, name, count written, kept)]`` of a list of classes."""
    listed = control.values

    def plain(text):
        return (text or "").replace("\u202f", " ").replace("\u00a0", " ")
    role = int(Qt.ItemDataRole.UserRole)
    return [(listed.item(row).data(role), listed.item(row).data(role + 3), plain(listed.item(row).data(role + 4)),
             listed.item(row).checkState() == Qt.CheckState.Checked) for row in range(listed.count())]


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
    if os.environ.get("FM_DARK"):  # the same recipe, for its captures
        config["APP"]["DOCKWIDGET"]["COLORS"]["ACTIVE_THEME"]["value"] = "dark"
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project = QgsProject.instance()
    vector = places()
    project.addMapLayer(vector)
    height, cover, photo = raster("Hauteurs", heights()), raster("Occupation", land_cover()), \
        raster("Photo", land_cover(), land_cover(), land_cover())
    cover.setRenderer(QgsPalettedRasterRenderer(cover.dataProvider(), 1, [
        QgsPalettedRasterRenderer.Class(code, QColor(color), name) for code, (name, color) in CLASSES.items()]))
    project.addMapLayers([photo, cover, height])
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.modules import layer_filter, store
    from filter_mate.core.modules import model
    from filter_mate.core.modules.errors import WidgetError
    from filter_mate.ui.controllers.panel_criteria import PanelCriteria
    from filter_mate.ui.widgets.raster_controls import SurfacesControl

    def click(key):
        QTest.mouseClick(sections.view.row.chip(key), Qt.MouseButton.LeftButton)
        settle(250)

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    def control(module, kind, layer=None):
        row = next(row for item in store.read_modules(project) if item["id"] == module for row in item["rows"]
                   if row["kind"] == kind and (layer is None or row["layer_id"] == layer.id()))
        return modules.tab(module).control(row["id"]), row
    bar = {name: getattr(dock, button) for name, button in
           dict(filter="pushButton_action_filter", undo="pushButton_action_undo_filter",
                redo="pushButton_action_redo_filter", unfilter="pushButton_action_unfilter").items()}

    def press(name):
        QTest.mouseClick(bar[name], Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(600)

    def unfilter(*layers):
        """« Unfilter » acts on the active layer."""
        for layer in layers:
            qgis.utils.iface.setActiveLayer(layer)
            settle(300)
            press("unfilter")

    def keep(module, code):
        listed = control(module, "values", cover)[0].values
        for row in range(listed.count()):
            if listed.item(row).data(Qt.ItemDataRole.UserRole) == code:
                listed.scrollToItem(listed.item(row))
                QTest.mouseClick(listed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 listed.visualItemRect(listed.item(row)).center())
                settle(700)
                return
        raise LookupError(code)

    def criteria():
        return [item.text for found in PanelCriteria(modules).every().values() for item in found]

    def figures(key):
        return PanelCriteria(modules).figures([key]).replace("\u202f", " ").replace("\u00a0", " ")

    qgis.utils.iface.mainWindow().resize(1580, 960)
    qgis.utils.iface.setActiveLayer(vector)
    settle(600)

    # --- a range ----------------------------------------------------------------------------------------------------
    whole = pixels(height)
    require("the raster of heights is the one made", len(whole) == SIDE * SIDE - 100 and whole[-1] == 11.5, len(whole))
    whole_drawn = drawn(height, 150, 180)
    panel = modules.create("Hauteurs", widget=dict(kind="range", layer=height.id()))
    key = model.section_key(panel)
    settle(1200)
    ranged, row = control(panel, "range", height)
    check("the range goes from end to end", (row["minimum"], row["maximum"]) == (0, 11.5) and row["field"] == "@1", row)
    bars = lambda: (control(panel, "range", height)[0].bars or {})  # noqa: E731
    check("its pixels are drawn as bars", until(lambda: sum(bars().get("counts") or []), 20), bars())
    note = bars().get("note", "")
    check("the bar of the ground is cut, and said", max(bars()["counts"]) < 10000 and "Bar cut" in note
          and note.endswith("m²"), bars())
    untouched = list(bars()["counts"])
    shot("01_range.png")
    ranged.low.setValue(3)
    ranged.high.setValue(8)
    ranged.flush()
    settle(700)
    check("a choice waits for Filter", len(pixels(height)) == len(whole) and bar["filter"].isEnabled()
          and not layer_filter.read(height), layer_filter.read(height))
    check("the band names it", len(criteria()) == 1 and "3" in criteria()[0] and "8" in criteria()[0], criteria())
    press("filter")
    kept = pixels(height)
    expected = whole[(whole >= 3) & (whole <= 8)]
    check("Filter keeps the pixels asked", len(kept) == len(expected) and np.allclose(kept, expected),
          (len(kept), len(expected), layer_filter.read(height)))
    check("the map draws nothing around them", drawn(height, 150, 180) == "#ff0000" != drawn(height, 40, 40),
          (drawn(height, 150, 180), drawn(height, 40, 40)))
    first = layer_filter.read(height)
    check("the band says the area they cover", until(lambda: figures(key) == "Shown: 625 m² Hauteurs", 5),
          (figures(key), len(expected) / 4))
    check("the bars stay those of the whole raster", bars().get("counts") == untouched, bars())
    shot("02_filtered.png")
    control(panel, "range", height)[0].high.setValue(11.5)
    control(panel, "range", height)[0].flush()
    settle(500)
    press("filter")
    check("one bound alone is a filter", pixels(height)[-1] == 11.5 and pixels(height)[0] >= 3, pixels(height)[[0, -1]])
    second = layer_filter.read(height)
    press("undo")
    check("Undo goes back one step", layer_filter.read(height) == first and len(pixels(height)) == len(expected),
          (layer_filter.read(height), first))
    press("redo")
    check("Redo gives it back", layer_filter.read(height) == second != first, layer_filter.read(height))
    unfilter(height)
    check("Unfilter shows the whole raster", layer_filter.read(height) == "" and len(pixels(height)) == len(whole)
          and height.providerType() == "gdal", (layer_filter.read(height), height.source()))
    check("drawn as it was, its transparent values too", drawn(height, 150, 180) == whole_drawn
          and not height.renderer().rasterTransparency().transparentSingleValuePixelList(), drawn(height, 150, 180))

    # --- the classes of a land cover --------------------------------------------------------------------------------
    modules.save_widget(panel, dict(kind="values", layer=cover.id()))
    settle(800)
    listed, row = control(panel, "values", cover)
    check("the classes are those of its legend", row["values"] == sorted(CLASSES) and row["coding"] == "pixels"
          and row["labels"] == {str(code): name for code, (name, _color) in CLASSES.items()}, row)
    check("drawn as in EXPLORING", isinstance(listed, SurfacesControl), type(listed).__name__)
    check("with the area of each", until(lambda: [item[2] for item in rows_of(control(panel, "values", cover)[0])] == [
        "500 m²", "500 m²", "8 002 m²", "1 000 m²"], 20), rows_of(control(panel, "values", cover)[0]))
    shot("03_classes.png")
    keep(panel, 1)
    keep(panel, 5)
    check("the band names them", any("Bâti" in text and "Eau" in text for text in criteria()), criteria())
    ranged = control(panel, "range", height)[0]
    ranged.low.setValue(3)
    ranged.flush()
    settle(500)
    press("filter")
    check("one click filters the two rasters", sorted(set(pixels(cover))) == [1, 5] and pixels(height)[0] >= 3,
          (sorted(set(pixels(cover))), pixels(height)[:1]))
    check("the band says the two areas", "1 500 m² Occupation" in figures(key) and "Hauteurs" in figures(key), figures(key))
    shot("04_two_rasters.png")

    # --- with a vector layer ----------------------------------------------------------------------------------------
    modules.save_widget(panel, dict(kind="values", layer=vector.id(), field="type", title="Types"))
    settle(800)
    types = control(panel, "values", vector)[0]
    for index in range(types.values.count()):
        if types.values.item(index).data(Qt.ItemDataRole.UserRole) != "bar":
            types.values.item(index).setCheckState(Qt.CheckState.Unchecked)
    types.flush()
    settle(500)
    press("filter")
    check("and a vector layer with them", vector.featureCount() == 12 and sorted(set(pixels(cover))) == [1, 5],
          (vector.featureCount(), layer_filter.read(cover)))
    check("the margin is not greyed by the rasters", modules.tab(panel).actions is not None
          and until(lambda: modules._margin.layers(panel) == [vector], 5))

    # --- EXPLORING --------------------------------------------------------------------------------------------------
    coverage = dock._controller_integration.coverage_controller
    click("exploring")
    qgis.utils.iface.setActiveLayer(height)
    settle(1500)
    strip = coverage._extras._strip
    check("EXPLORING says the filter of the panel", strip.isVisible() and str(strip.value()), (strip.caption(), strip.value()))
    shot("05_exploring.png")
    panel_of = coverage._raster_panel
    check("in its own groups", layer_filter.raster_filter.text(panel_of.selection()) == layer_filter.read(height),
          panel_of.selection())
    click(key)
    unfilter(height)
    click("exploring")
    qgis.utils.iface.setActiveLayer(height)
    settle(800)
    check("and no more once the panel took it away", panel_of.selection() is None, panel_of.selection())
    click(key)
    unfilter(cover, vector)
    check("Unfilter gives the three back", vector.featureCount() == 48 and len(pixels(height)) == len(whole)
          and len(pixels(cover)) == SIDE * SIDE, (vector.subsetString(), layer_filter.read(height), layer_filter.read(cover)))

    # --- refused ----------------------------------------------------------------------------------------------------
    for label, description, word in (
            ("a raster of three bands is refused", dict(kind="range", layer=photo.id()), "bands"),
            ("a chart of a raster too", dict(kind="chart", layer=height.id(), field="@1"), "raster"),
            ("a list without classes", dict(kind="values", layer=height.id()), "legend"),
            ("a band it has not", dict(kind="range", layer=height.id(), field="@4"), "one band")):
        try:
            modules.save_widget(panel, description)
            check(label, False, "accepted")
        except WidgetError as exc:
            check(label, word in str(exc), exc)

    # --- the form ---------------------------------------------------------------------------------------------------
    from filter_mate.ui.dialogs.module_editor import WidgetEditor
    form = WidgetEditor(project=project, default_layer=vector.id())
    check("the form offers the rasters a panel filters", form.layer.findData(height.id()) > 0
          and form.layer.findData(cover.id()) > 0 and form.layer.findData(photo.id()) < 0)

    def offered(layer):
        form.layer.setCurrentIndex(form.layer.findData(layer.id()))
        settle(200)
        combo = form.field.findChild(QComboBox)
        return ([form.kind.itemData(n) for n in range(form.kind.count()) if form.kind.model().item(n).isEnabled()],
                [combo.itemText(n) for n in range(combo.count()) if combo.itemText(n)])
    check("heights take a range", offered(height) == (["range"], ["@1"]), offered(height))
    check("a land cover a range or its classes", offered(cover) == (["range", "values"], ["@1"]), offered(cover))
    form.field.setField("@1")
    settle(100)
    check("its classes first", form.kind.currentData() == "values" and form.is_valid(), form.kind.currentData())
    offered(vector)
    enabled = [form.kind.itemData(n) for n in range(form.kind.count()) if form.kind.model().item(n).isEnabled()]
    check("back on a vector layer, every widget is offered", len(enabled) == form.kind.count(), enabled)
    form.close()
    form.deleteLater()

    # --- saved and opened again -------------------------------------------------------------------------------------
    press("filter")
    held = layer_filter.read(height), layer_filter.read(cover)
    check("filtered again", all(held), held)
    path = str(WORK / "rasters.qgz")
    require("the project is saved", project.write(path))
    project.clear()
    settle(1500)
    require("and opened again", project.read(path))
    settle(3000)
    found = {layer.name(): layer for layer in project.mapLayers().values()}
    height, cover, vector = found["Hauteurs"], found["Occupation"], found["places"]
    click(key)
    settle(1500)
    check("the rasters keep their filters", (layer_filter.read(height), layer_filter.read(cover)) == held
          and sorted(set(pixels(cover))) == [1, 5] and pixels(height)[0] >= 3,
          (layer_filter.read(height), layer_filter.read(cover), held, pixels(height)[:1], sorted(set(pixels(cover))),
           [(span.min(), span.max()) for span in height.dataProvider().userNoDataValues(1)]))
    check("drawn as before", drawn(height, 150, 180) == "#ff0000", drawn(height, 150, 180))
    ranged, row = control(panel, "range", height)
    check("the panel its range", (row["low"], row["high"]) == (3, 11.5), row)
    listed, row = control(panel, "values", cover)
    check("its classes", row["chosen"] == [1, 5] and [item[0] for item in rows_of(listed) if item[3]] == [1, 5],
          rows_of(listed))
    check("and their areas, of the whole raster", until(lambda: [item[2] for item in rows_of(
        control(panel, "values", cover)[0])] == ["500 m²", "500 m²", "8 002 m²", "1 000 m²"], 20),
        rows_of(control(panel, "values", cover)[0]))
    shot("06_opened_again.png")
    unfilter(height, cover)
    check("which it still unfilters", not layer_filter.read(height) and not layer_filter.read(cover)
          and len(pixels(height)) == len(whole), (layer_filter.read(height), layer_filter.read(cover)))

    # --- the raster goes --------------------------------------------------------------------------------------------
    project.removeMapLayer(height.id())
    settle(1500)
    error = modules.tab(panel).row_error(control(panel, "range")[1]["id"])
    check("the raster gone, its widget says so", error.isVisible() and "no longer" in error.text(), error.text())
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
