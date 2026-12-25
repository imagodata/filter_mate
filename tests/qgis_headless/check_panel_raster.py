"""The widgets of a raster in a custom panel, in the complete plugin, run by QGIS with --code.

Same harness as check_panel_cloud.py; its rasters are made here. What it holds:

- a range reads the ends of the raster, draws its pixels as bars (the one of the ground cut, and said) read in the
  background, the same before Filter and after it;
- Filter keeps the pixels asked, Undo, Redo and Unfilter go with it, the band says the area kept;
- the classes of a land cover are those of its legend: their names, colours and areas;
- one click filters a raster and a vector layer; EXPLORING says the filter of the panel, and reads its own;
- a raster of three bands is refused, with the reason; the form offers the other two, with the widgets they take;
- saved and opened again, the panel shows what it filtered and still unfilters it;
- a zone drawn with the margin is a choice of the panel: « Values of the zone » and the bars follow it at once, Filter
  cuts the pixels, Undo and Redo go with it, it is kept in the project; the value under the pointer is said;
- an object clicked in a photo goes to its « Clicked object » card; its « Similar objects » card shows the objects
  like it in the map in view, kept or rejected one by one, and the margin writes them with it.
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
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFeatureRequest,
    QgsGeometry, QgsMapRendererSequentialJob, QgsMapSettings, QgsPalettedRasterRenderer, QgsPointXY, QgsProject,
    QgsRasterLayer, QgsRectangle, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes,
)
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QSettings, QSize, Qt, QTimer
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


# The buildings of « Keep nearby », by their name: (x0, y0) of a square of 6 m, and how far it is from the roof clicked
# (A: x 650010 to 650035, y 6860070 to 6860090), the roof like it (B: x 650055 to 650080, y 6860030 to 6860050) and the
# small roof the colour does not find alike (x 650010 to 650025, y 6860025 to 6860040)
BUILDINGS = {"Près A": (650040, 6860075),  # 5 m from A, 26.6 m from B
             "Près B": (650060, 6860006),  # 18 m from B, 58 m from A
             "Loin": (650120, 6860035),  # 40 m from B, 85 m from A
             "Très loin": (650200, 6860000),  # 120 m from B
             "Petit toit": (649990, 6860010)}  # 16.6 m from the small roof, 55.8 m from A, 59 m from B


def blocks(name="Bâtiments", crs="EPSG:2154", memory=False):
    """The buildings of :data:`BUILDINGS` in a GeoPackage (a field that tells them apart, as a choice on the map
    needs), or in a layer in memory."""
    layer = QgsVectorLayer(f"Polygon?crs={crs}&field=name:string(20)", name, "memory")
    features = []
    for label, (x, y) in BUILDINGS.items():
        item = QgsFeature(layer.fields())
        item.setAttributes([label])
        item.setGeometry(QgsGeometry.fromRect(QgsRectangle(x, y, x + 6, y + 6)))
        features.append(item)
    layer.dataProvider().addFeatures(features)
    if memory:
        return layer
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / "buildings.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    written = QgsVectorLayer(path, name, "ogr")
    assert written.isValid(), written.error().message()
    return written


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


def three_roofs():
    """The land cover with a roof like the first, of 40 by 50 pixels; a small one, of 30 by 30, under half its area;
    and a strip of roof of 8 by 200, of an area near its own but of another shape."""
    values = land_cover()
    values[100:140, 110:160] = 1
    values[120:150, 20:50] = 1
    values[166:174, :] = 1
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
            made.GetRasterBand(number).SetUnitType("metre")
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
        from filter_mate.core.modules.band_words import sentence
        return sentence(PanelCriteria(modules).figures([key])).replace("\u202f", " ").replace("\u00a0", " ")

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
    check("the band says the area they cover", until(lambda: figures(key) == "625 m² Hauteurs kept", 5),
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

    # Its preview, a transparency, over a raster whose source the Undo of the panel changes
    from filter_mate.filtermate_core.domain.raster_filter_criteria import RasterSelection
    panel_of.set_selection(RasterSelection(minimum=5))
    coverage._on_raster_preview_toggled(True)
    settle(300)
    tree = 75, 155  # 4 m: kept by the filter of the panel, not by the preview
    check("EXPLORING previews what it would keep", drawn(height, *tree) == "#ff0000" != drawn(height, 110, 110),
          (drawn(height, *tree), drawn(height, 110, 110)))
    click(key)
    qgis.utils.iface.setActiveLayer(height)
    press("undo")
    check("Undo of the panel takes the preview away", layer_filter.read(height) and not panel_of.preview_enabled()
          and drawn(height, *tree) != "#ff0000" == drawn(height, 150, 180),
          (layer_filter.read(height), panel_of.preview_enabled(), drawn(height, *tree), drawn(height, 150, 180)))
    unfilter(height)
    check("and the raster is whole again", drawn(height, 150, 180) == whole_drawn, drawn(height, 150, 180))
    unfilter(cover, vector)
    check("Unfilter gives the three back", vector.featureCount() == 48 and len(pixels(height)) == len(whole)
          and len(pixels(cover)) == SIDE * SIDE, (vector.subsetString(), layer_filter.read(height), layer_filter.read(cover)))

    # --- refused ----------------------------------------------------------------------------------------------------
    for label, description, word in (
            ("a raster of three bands is refused", dict(kind="range", layer=photo.id()), "bands"),
            ("a chart of a raster too, that says what a raster takes", dict(kind="chart", layer=height.id(), field="@1"),
             "a list of classes or the values of a zone"),
            ("a section of a raster too, in the words of a raster", dict(kind="cloud_cut", layer=height.id()),
             "A raster takes a range"),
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
    check("the form offers the rasters a panel filters, and the photo for the object clicked",
          form.layer.findData(height.id()) > 0 and form.layer.findData(cover.id()) > 0
          and form.layer.findData(photo.id()) > 0)

    def offered(layer):
        form.layer.setCurrentIndex(form.layer.findData(layer.id()))
        settle(200)
        combo = form.field.findChild(QComboBox)
        return ([form.kind.itemData(n) for n in range(form.kind.count()) if form.kind.model().item(n).isEnabled()],
                [combo.itemText(n) for n in range(combo.count()) if combo.itemText(n)])
    check("heights take a range and the values of a zone", offered(height) == (["range", "zone_values"], ["@1"]),
          offered(height))
    check("a land cover a range or its classes", offered(cover) == (["range", "values"], ["@1"]), offered(cover))
    check("a photo the object clicked first, the objects like it, and no band",
          offered(photo) == (["clicked_object", "objects_alike"], [])
          and form.kind.currentData() == "clicked_object" and form.is_valid(), (offered(photo), form.is_valid()))

    def lines(layer):  # the list the form shows: a line for the kinds it merges (core/modules/catalogue.py)
        offered(layer)
        return [form.entry.itemData(n) for n in range(form.entry.count()) if form.entry.model().item(n).isEnabled()]
    shown = (lines(height), lines(cover), lines(photo))
    check("the list shown offers the same, and greys the others",
          shown == (["range", "zone_values"], ["range", "pick"], ["clicked_object", "objects_alike"]), shown)
    from filter_mate.adapters.modules import raster_rows

    def refused(layer, kind):
        try:
            raster_rows.options(layer, kind, "")
        except WidgetError as exc:
            return str(exc)
        return ""
    check("nor the agent makes one on a raster of one band, as the form does not",
          refused(height, "clicked_object").startswith("A raster takes a range") and not refused(photo, "clicked_object"),
          (refused(height, "clicked_object"), refused(photo, "clicked_object")))
    form.layer.setCurrentIndex(form.layer.findData(cover.id()))
    settle(200)
    form.field.setField("@1")
    settle(100)
    check("its classes first", form.kind.currentData() == "values" and form.is_valid(), form.kind.currentData())
    offered(vector)
    enabled = [form.kind.itemData(n) for n in range(form.kind.count()) if form.kind.model().item(n).isEnabled()]
    check("back on a vector layer, every widget of features is offered",
          enabled == ["range", "values", "pick", "period", "record", "results", "spatial", "stat", "summary",
                      "chart"], enabled)
    shown = [form.entry.itemData(n) for n in range(form.entry.count()) if form.entry.model().item(n).isEnabled()]
    check("and the list shown offers its six lines for them",
          shown == ["range", "pick", "results", "spatial", "stat", "chart"], shown)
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

    # --- a zone -----------------------------------------------------------------------------------------------------
    # One choice for the project: the range and the classes this panel still chooses would count in the duo below.
    modules.run(panel, "reset")
    settle(200)
    until(lambda: idle() and not modules._duos.running, 30)
    settle(600)
    span, classes = control(panel, "range", height)[1], control(panel, "values", cover)[1]
    check("« Reset all » takes back what the panel chose", (span["low"], span["high"]) == (
        span["minimum"], span["maximum"]) and classes["chosen"] == classes["values"],
        (span["low"], span["high"], span["minimum"], span["maximum"], classes["chosen"]))
    unfilter(vector)
    canvas, margin = qgis.utils.iface.mapCanvas(), modules._margin
    # The margin of the duo stands in the half that chooses (roles.margin, lot 2 of 21/12/2026): the range below
    # here, not the figures of the zone above. It is read where it stands (margin.holder).
    below = modules.create("Canopée", widget=dict(kind="range", layer=height.id(), title="Plage de valeurs"))
    above = modules.create("Valeurs", place="top", mate=below, widget=dict(
        kind="zone_values", layer=height.id(), above=3))
    key = model.section_key(above)
    settle(1200)
    canvas.setExtent(QgsRectangle(650000, 6860000, 650100, 6860100))
    canvas.refresh()
    until(lambda: not canvas.isDrawing(), 20)
    values, ground = heights(), raster_rows.pixel_area(height)  # of a pixel, on the ellipsoid: 0.25 m² on the plan
    values[values == -9999] = np.nan

    def plain(label):
        return label.text().replace("\u202f", " ").replace("\u00a0", " ")

    def zone():
        """What « Values of the zone » shows: its figures, the area, the share, the note."""
        shown = control(above, "zone_values")[0]
        return [plain(shown.figures[end]) for end in ("low", "middle", "high")] + [
            plain(shown.area), plain(shown.share), shown.note.text()]

    def at(x, y):
        point = canvas.getCoordinateTransform().transform(QgsPointXY(x, y))
        return QPoint(round(point.x()), round(point.y()))

    def drag(*corners):
        """The mouse pressed on the map at the first corner, released at the last."""
        view, none = canvas.viewport(), Qt.KeyboardModifier.NoModifier
        QTest.mousePress(view, Qt.MouseButton.LeftButton, none, at(*corners[0]))
        for corner in corners[1:]:
            QTest.mouseMove(view, at(*corner))
            QTest.qWait(30)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, none, at(*corners[-1]))
        settle(400)

    def zones(module=above):
        return [row for item in store.read_modules(project) if item["id"] == module for row in item["rows"]
                if row["kind"] == "map_zone" and row["wkt"]]

    def inside(wkt):
        """Which pixels have their centre in ``wkt``, one by one."""
        shape = QgsGeometry.fromWkt(wkt)
        engine = QgsGeometry.createGeometryEngine(shape.constGet())
        engine.prepareGeometry()
        box, found = shape.boundingBox(), np.zeros((SIDE, SIDE), bool)
        for line in range(SIDE):
            for column in range(SIDE):
                point = QgsPointXY(650000 + (column + 0.5) * PIXEL, 6860100 - (line + 0.5) * PIXEL)
                held = QgsGeometry.fromPointXY(point)  # kept while the engine reads it
                found[line, column] = box.contains(point) and engine.contains(held.constGet())
        return found

    def metres(count):
        return f"{round(count * ground):,} m²".replace(",", " ")
    check("without a zone, the figures are those of the whole raster", until(lambda: zone()[0] == "0.0 m", 20)
          and zone()[:4] == ["0.0 m", "0.0 m", "11.5 m", metres(SIDE * SIDE - 100)] and "no zone" in zone()[5], zone())
    check("and the share from the value asked up", zone()[4] == (
        f"{round(100 * np.count_nonzero(values >= 3) / (SIDE * SIDE - 100))} % from 3 m up"), zone())
    check("the range says the unit of the file", plain(control(below, "range")[0].ends[1]) == "11.5 m",
          plain(control(below, "range")[0].ends[1]))
    shot("07_no_zone.png")
    button = modules.tab(margin.holder(above)).actions.buttons["zone"]
    check("the margin draws a zone on the raster", button.isEnabled() and "Hauteurs" in button.toolTip(), button.toolTip())
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    settle(300)
    check("its tool is on the map", margin._zones().is_on() and button.isChecked(), canvas.mapTool())
    drag((650005, 6860085), (650020, 6860075), (650040, 6860065))
    require("the zone is a choice of the panel", len(zones()) == 1, zones())
    cut = inside(zones()[0]["wkt"])
    chosen = values[cut]
    check("it has its place and its area", abs(zones()[0]["area"] - 700) < 30 and abs(len(chosen) / 4 - 700) < 30,
          (zones()[0], len(chosen)))
    check("the figures are those of its pixels", until(lambda: zone()[5] == "", 20) and zone() == [
        "0.0 m", f"{np.median(chosen):.1f} m", "6.0 m", metres(len(chosen)),
        f"{round(100 * np.count_nonzero(chosen >= 3) / len(chosen))} % from 3 m up", ""], (zone(), len(chosen)))
    check("the criterion says its area", any("Zone" in text and "m²" in text for text in criteria()), criteria())
    check("its outline is on the map", len(margin._zones()._bands) == 1, margin._zones()._bands)
    check("the raster is not cut before Filter", len(pixels(height)) == len(whole) and bar["filter"].isEnabled())
    ranged = control(below, "range")[0]
    check("the bars are those of the zone", sum(ranged.bars["counts"]) <= len(chosen) and max(ranged.bars["counts"]) > 0
          and not any(ranged.bars["counts"][-3:]), ranged.bars)
    ranged.low.setValue(3)
    ranged.flush()
    settle(700)
    high = chosen[chosen >= 3]
    check("the range narrows the figures, before Filter", until(lambda: zone()[0] == "6.0 m", 10) and zone()[:5] == [
        "6.0 m", "6.0 m", "6.0 m", metres(len(high)), "100 % from 3 m up"], (zone(), len(high)))
    shot("08_zone.png")
    canvas.grab().save(str(SHOTS / "08_map.png"))
    press("filter")
    check("Filter keeps the pixels of the zone and of the range", np.array_equal(pixels(height), np.sort(high)),
          (len(pixels(height)), len(high), layer_filter.read(height)))
    check("the band says the area they cover", until(lambda: figures(key) == f"{metres(len(high))} Hauteurs kept", 5),
          (figures(key), len(high) / 4))
    check("the figures are the same after it", zone()[:4] == ["6.0 m", "6.0 m", "6.0 m", metres(len(high))], zone())
    shot("09_zone_filtered.png")
    press("undo")
    check("Undo takes the zone away", len(pixels(height)) == len(whole), layer_filter.read(height))
    press("redo")
    check("Redo gives it back", len(pixels(height)) == len(high) and len(zones()) == 1, (layer_filter.read(height), zones()))

    # the choice written to a layer
    write = modules.tab(margin.holder(above)).actions.buttons["layer"]
    margin.refresh()
    check("the margin writes the choice of the raster", "layer" in modules.tab(margin.holder(above)).actions.tools()
          and write.isEnabled() and write.toolTip() == "Write the choice to a new layer: Hauteurs", write.toolTip())
    before = set(project.mapLayers())
    QTest.mouseClick(write, Qt.MouseButton.LeftButton)
    QTest.mouseClick(write, Qt.MouseButton.LeftButton)  # twice: one layer
    require("its layer comes once its pixels are read", until(lambda: set(project.mapLayers()) - before and idle(), 30))
    settle(600)
    made = [project.mapLayer(name) for name in set(project.mapLayers()) - before]
    require("one layer", len(made) == 1, [layer.name() for layer in made])
    made = made[0]
    shape = next(made.getFeatures()).geometry()
    check("one multipolygon, in the CRS of the raster, named after it", (
        made.name(), made.featureCount(), made.crs() == height.crs(), QgsWkbTypes.isMultiType(shape.wkbType())) == (
        "Hauteurs, choice", 1, True, True), (made.name(), made.featureCount(), made.crs().authid()))
    check("it covers the pixels the panels keep, no other", abs(shape.area() - len(high) * PIXEL ** 2)
          <= 0.02 * len(high) * PIXEL ** 2, (shape.area(), len(high) * PIXEL ** 2))
    measured = next(made.getFeatures())["area_m2"]
    check("with its area", abs(measured - len(high) * ground) <= 0.02 * len(high) * ground, (measured, len(high) * ground))
    tree = project.layerTreeRoot()
    placed, below_it = tree.findLayer(made.id()), tree.findLayer(height.id())
    check("above the raster in the list of layers", placed is not None and below_it is not None
          and placed.parent() is below_it.parent()
          and placed.parent().children().index(placed) < below_it.parent().children().index(below_it))
    check("the raster is as it was", len(pixels(height)) == len(high), layer_filter.read(height))
    held = QgsGeometry.fromWkt(zones()[0]["wkt"]).buffer(PIXEL, 1)
    check("in the zone, where the pixels it keeps are", held.contains(shape), (shape.boundingBox().toString(2),
                                                                            held.boundingBox().toString(2)))
    symbol = made.renderer().symbol()
    check("its symbol has the colour of the zones", (symbol.color().getRgb(), symbol.symbolLayer(0).strokeColor().getRgb())
          == ((194, 24, 91, 48), (194, 24, 91, 255)), (symbol.color().getRgb(), symbol.symbolLayer(0).strokeColor().getRgb()))
    from filter_mate.adapters.modules import raster_choice
    asked = modules._driver.raster_choice(model.section_key(above), height)
    probe = raster_choice.ChoiceTask(height, asked, "probe", lambda *_args: None)
    box = QgsGeometry.fromWkt(zones()[0]["wkt"]).boundingBox()
    read_cells = (probe.job._width, probe.job._height)
    check("only the pixels around the zone are read", read_cells[0] < SIDE and read_cells[1] < SIDE
          and probe.job._extent.contains(box)
          and read_cells[0] <= round(box.width() / PIXEL) + 4 and read_cells[1] <= round(box.height() / PIXEL) + 4,
          (read_cells, probe.job._extent.toString(2), box.toString(2)))
    probe.job.release()
    probe.geometry = QgsGeometry.fromWkt("GeometryCollection (Polygon ((650000 6860000, 650010 6860000, 650010 6860010, "
                                         "650000 6860000)), LineString (650020 6860020, 650030 6860030))")
    parts, _area = raster_choice.layer_of(probe)
    kept_shape = next(parts.getFeatures()).geometry() if parts is not None else QgsGeometry()
    check("a choice cut into a line by its zone keeps its polygons alone", parts is not None and parts.featureCount() == 1
          and kept_shape.type() == QgsWkbTypes.GeometryType.PolygonGeometry and abs(kept_shape.area() - 50) < 1e-6,
          kept_shape.asWkt(1))
    probe.geometry = QgsGeometry()
    check("a choice of no pixel, no layer", raster_choice.layer_of(probe) == (None, None))
    del probe
    check("the map draws it", until(lambda: made.id() in [layer.id() for layer in canvas.layers()], 5),
          [layer.name() for layer in canvas.layers()])
    settings = QgsMapSettings()
    settings.setLayers([made])
    settings.setDestinationCrs(made.crs())
    settings.setExtent(made.extent().buffered(2))
    settings.setOutputSize(QSize(400, 300))
    settings.setBackgroundColor(QColor("#ffffff"))
    job = QgsMapRendererSequentialJob(settings)
    job.start()
    job.waitForFinished()
    image = job.renderedImage()
    image.save(str(SHOTS / "09b_choice_layer_alone.png"))
    tinted = [image.pixelColor(x, y) for x in range(0, 400, 4) for y in range(0, 300, 4)
              if image.pixelColor(x, y).name() != "#ffffff"]
    rose = [colour for colour in tinted if colour.red() > colour.green() + 8 and colour.blue() > colour.green()]
    check("drawn in the colour of the zones", tinted and len(rose) >= 0.9 * len(tinted),
          (len(tinted), len(rose), [colour.name() for colour in tinted[:5]]))
    seen = canvas.extent()
    canvas.setExtent(made.extent().buffered(10))
    canvas.refresh()
    settle(800)
    until(lambda: not canvas.isDrawing(), 20)
    shot("09b_choice_layer.png")
    project.removeMapLayer(made.id())
    canvas.setExtent(seen)  # the pointer goes where it went
    canvas.refresh()
    settle(600)
    until(lambda: not canvas.isDrawing(), 20)

    # the pointer
    line = control(above, "zone_values")[0].pointer
    QTest.mouseMove(canvas.viewport(), at(650045, 6860045))
    QTest.mouseMove(canvas.viewport(), at(650025, 6860080))
    check("the value under the pointer is said", until(lambda: plain(line) == "Value 6.0 m", 5), plain(line))
    QTest.mouseMove(canvas.viewport(), at(650055, 6860045))
    check("that of a pixel the filter hides too", until(lambda: plain(line) == "Value 11.5 m", 5), plain(line))
    control(above, "zone_values")[0].segments.chosen.emit("slope")
    settle(400)
    line = control(above, "zone_values")[0].pointer
    QTest.mouseMove(canvas.viewport(), at(650056, 6860046))
    check("its slope with the other segment", until(lambda: plain(line) == "Slope 0.0°", 5) and zone()[2].endswith("°"),
          (plain(line), zone()))
    shot("10_slope.png")
    QCoreApplication.sendEvent(canvas.viewport(), QEvent(QEvent.Type.Leave))
    check("off the map, nothing", until(lambda: "pointer over" in plain(line), 5), plain(line))
    control(above, "zone_values")[0].segments.chosen.emit("value")
    settle(300)
    check("the segment is no change to apply", not modules.tab(above)._status.text().startswith("Changes"),
          modules.tab(above)._status.text())

    # another shape, beside, cleared
    margin._draw_shape(above, "radius")
    drag((650055, 6860045), (650060, 6860045), (650065, 6860045))
    cut = inside(zones()[0]["wkt"])
    check("a second zone takes the place of the first", len(zones()) == 1 and abs(zones()[0]["area"] - 314) < 25
          and until(lambda: zone()[2] == "11.5 m", 10), (zones()[0]["area"], zone()))
    press("filter")
    round_one = values[cut]
    check("and cuts as its pixels do", np.array_equal(pixels(height), np.sort(round_one[round_one >= 3])),
          (len(pixels(height)), np.count_nonzero(round_one >= 3)))
    modules._margin.act(above, "zoom", False)
    settle(600)
    check("Zoom goes to the zone", canvas.extent().contains(QgsGeometry.fromWkt(zones()[0]["wkt"]).boundingBox())
          and canvas.extent().height() < 60, canvas.extent().toString())
    canvas.setExtent(QgsRectangle(649900, 6859950, 650200, 6860150))
    until(lambda: not canvas.isDrawing(), 20)
    drag((650150, 6860100), (650170, 6860080))
    # Said beside the buttons, in the half of the duo that holds the margin
    status = modules.tab(modules._margin.holder(above))._status
    check("beside the raster, it is said and no zone is kept", not zones() and "beside Hauteurs" in status.text(),
          (zones(), status.text()))
    margin._draw_shape(above, "polygon")
    for corner in ((650010, 6860090), (650060, 6860090), (650035, 6860050)):
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(*corner))
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, at(650035, 6860060))
    settle(500)
    check("a polygon is closed by a right click", len(zones()) == 1 and abs(zones()[0]["area"] - 1000) < 60
          and not status.text().startswith("The zone"), (zones(), status.text()))
    margin.clear_zone(above)
    settle(500)
    check("cleared, its outline goes", not zones() and not margin._zones()._bands, (zones(), margin._zones()._bands))

    # --- the pipette of the margin ----------------------------------------------------------------------------------
    margin.refresh()
    tools = modules.tab(margin.holder(above)).actions
    said = modules.tab(margin.holder(above))._status  # what a tool taken at the margin says, it says in its panel
    check("the margin of a raster: zoom, follow, the pipette, the object, the zone and the layer", tools.tools() == (
        "zoom", "follow", "drop", "object", "zone", "layer"), tools.tools())
    drop = tools.buttons["drop"]
    check("the pipette says the raster it reads", drop.isEnabled() and drop.toolTip() == "Pipette: Hauteurs",
          drop.toolTip())
    QTest.mouseClick(drop, Qt.MouseButton.LeftButton)
    settle(300)
    check("its tool is on the map", margin._zones().is_on(True) and drop.isChecked()
          and not tools.buttons["zone"].isChecked(), canvas.mapTool())
    shown_before = len(pixels(height))
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     at(650022.75, 6860079.75))  # the middle of a pixel of the roof at 6 m
    settle(600)
    ranged, span = control(below, "range", height)
    check("a click on a roof sets the range around its height, a bar on each side", (span["low"], span["high"]) == (
        5.52, 6.48), (span["low"], span["high"]))
    check("its card shows it", (round(ranged.low.value(), 2), round(ranged.high.value(), 2)) == (5.52, 6.48),
          (ranged.low.value(), ranged.high.value()))
    check("it is a change to apply, and no filter yet", bar["filter"].isEnabled()
          and len(pixels(height)) == shown_before, (bar["filter"].isEnabled(), len(pixels(height)), shown_before))
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     at(650002.75, 6860097.25))  # the corner without a value
    settle(500)
    span = control(below, "range", height)[1]
    check("where the raster has no value, the panel says so and keeps its range", (span["low"], span["high"]) == (
        5.52, 6.48) and said.text() == "Nothing to read under the click in Hauteurs.", (span, said.text()))
    shot("10b_pipette.png")
    QTest.mouseClick(drop, Qt.MouseButton.LeftButton)
    settle(300)
    check("put away, the map has another tool", not margin._zones().is_on(True) and not drop.isChecked(),
          canvas.mapTool())
    ranged = control(below, "range", height)[0]
    ranged.low.setValue(ranged.low.minimum())
    ranged.high.setValue(ranged.high.maximum())
    ranged.flush()
    settle(800)
    span = control(below, "range", height)[1]
    require("the range is whole again", (span["low"], span["high"]) == (span["minimum"], span["maximum"]), span)

    # --- an object clicked ------------------------------------------------------------------------------------------
    from filter_mate.adapters.modules import raster_object
    margin.refresh()
    outline = tools.buttons["object"]
    check("the margin outlines an object by its colour, without SAM", outline.isEnabled()
          and outline.toolTip() == "Outline an object by its colour: Hauteurs", outline.toolTip())
    QTest.mouseClick(outline, Qt.MouseButton.LeftButton)
    settle(300)
    check("its tool is on the map", margin._zones().is_on(True) and outline.isChecked() and not drop.isChecked(),
          canvas.mapTool())

    def click_at(x, y, wait=800):
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(x, y))
        settle(wait)

    def roof_pixels():
        return inside(zones()[0]["wkt"]) if len(zones()) == 1 else np.zeros((SIDE, SIDE), bool)
    click_at(650022.75, 6860079.75)  # the roof at 6 m, of 40 by 50 pixels
    roof = roof_pixels()
    check("the roof clicked is the zone, its pixels and no other", np.count_nonzero(roof) == 2000
          and (heights()[roof] == 6).all() and abs(zones()[0]["area"] - 500) < 15,
          (np.count_nonzero(roof), zones()[0]["area"] if zones() else None))
    check("its outline is on the map, and the panel waits for Filter", len(margin._zones()._bands) == 1
          and bar["filter"].isEnabled(), (margin._zones()._bands, bar["filter"].isEnabled()))
    shot("10c_object.png")
    click_at(650055.25, 6860044.75)  # the roof at 11.5 m, of 20 by 20 pixels
    roof = roof_pixels()
    check("another object takes its place", np.count_nonzero(roof) == 400 and (heights()[roof] == 11.5).all(),
          np.count_nonzero(roof))
    tree = (650040.25, 6860022.25)  # the row of trees from 1 to 5 m, at 4.2 m there
    click_at(*tree)
    alike = np.count_nonzero(roof_pixels())
    ranged = control(below, "range", height)[0]
    ranged.low.setValue(3)
    ranged.flush()
    settle(700)
    click_at(*tree)
    kept = roof_pixels()
    check("the pixels like the one clicked, or the patch the range keeps when it keeps it", alike == 540
          and np.count_nonzero(kept) == 500 and (heights()[kept] >= 3).all(), (alike, np.count_nonzero(kept)))
    click_at(650002.75, 6860097.25)  # the corner without a value
    check("where the raster has no value, the panel says so and keeps the zone", np.count_nonzero(roof_pixels()) == 500
          and said.text() == "No object under the click in Hauteurs.", (said.text(), zones()))

    class Sam:
        """SAM as the task reads it: the window drawn and encoded, a square of 10 by 10 cells around the click."""
        input_size = 64

        def __init__(self):
            self.seen, self.embedded = None, 0

        def embed(self, rgb):
            self.seen, self.embedded = rgb, self.embedded + 1
            return {}

        def predict_click(self, embedding, points, labels, part):
            mask = np.zeros((self.input_size, self.input_size), bool)
            column, row = int(points[0][0]), int(points[0][1])
            mask[row - 5:row + 5, column - 5:column + 5] = True
            return [mask], [1.0], 0
    canvas.setExtent(height.extent())  # what SAM sees goes by the map in view: the square stays in the raster
    canvas.refresh()
    settle(600)
    until(lambda: not canvas.isDrawing(), 20)
    sam, model_of, ready_of = Sam(), raster_object.model, raster_object.ready
    raster_object.model, raster_object.ready = (lambda: sam), (lambda: True)
    try:
        margin.refresh()
        check("with SAM, it says so", outline.toolTip() == "Outline an object with SAM 2.1: Hauteurs", outline.toolTip())
        visible = canvas.mapSettings().visibleExtent()
        side = min(visible.width(), visible.height())
        click_at(650022.75, 6860079.75, 100)
        require("its object comes", until(lambda: idle() and np.count_nonzero(roof_pixels()) not in (0, 500), 30),
                zones())
        settle(400)
        shape, cell = QgsGeometry.fromWkt(zones()[0]["wkt"]), max(PIXEL, side / 64)
        check("the square SAM gives, around the click", shape.contains(QgsGeometry.fromPointXY(
            QgsPointXY(650022.75, 6860079.75))) and abs(zones()[0]["area"] - (10 * cell) ** 2) < 0.1 * (10 * cell) ** 2,
            (zones()[0]["area"], (10 * cell) ** 2, cell))
        check("the window as the map draws the raster", sam.seen is not None and sam.seen.shape == (64, 64, 3)
              and sam.seen.max() > sam.seen.min(), None if sam.seen is None else (sam.seen.shape, sam.seen.max()))
        near = QgsGeometry.fromPointXY(QgsPointXY(650026.75, 6860075.75))  # the same street: the window SAM saw
        click_at(650026.75, 6860075.75, 100)
        require("a second object comes", until(lambda: idle() and len(zones()) == 1 and QgsGeometry.fromWkt(
            zones()[0]["wkt"]).contains(near), 30), zones())
        check("without a second encoding of the window", sam.embedded == 1, sam.embedded)
    finally:
        raster_object.model, raster_object.ready = model_of, ready_of
    QTest.mouseClick(outline, Qt.MouseButton.LeftButton)
    settle(300)
    check("put away, the map has another tool", not margin._zones().is_on(True) and not outline.isChecked(),
          canvas.mapTool())
    margin.clear_zone(above)
    ranged = control(below, "range", height)[0]
    ranged.low.setValue(ranged.low.minimum())
    ranged.flush()
    settle(800)
    span = control(below, "range", height)[1]
    require("no zone, and the range whole again", not zones() and (span["low"], span["high"]) == (
        span["minimum"], span["maximum"]), (zones(), span))

    # with the classes of another raster and the features of a layer
    modules.save_widget(below, dict(kind="values", layer=cover.id(), title="Occupation"))
    modules.save_widget(below, dict(kind="values", layer=vector.id(), field="type", title="Types"))
    ranged = control(below, "range", height)[0]
    ranged.low.setValue(ranged.low.minimum())
    ranged.flush()
    settle(1000)
    margin._draw_shape(above, "rectangle")
    drag((650009.6, 6860020.2), (650020.4, 6859990))
    check("one zone cuts the two rasters", len(zones()) == 2, zones())
    cut = inside(next(row for row in zones() if row["layer_id"] == cover.id())["wkt"])
    codes = land_cover()[cut]
    expected = [metres(np.count_nonzero(codes == code)) if code in codes else "" for code in sorted(CLASSES)]
    check("the areas of the classes are those of the zone", until(lambda: [item[2] for item in rows_of(
        control(below, "values", cover)[0])] == expected, 10), (rows_of(control(below, "values", cover)[0]), expected))
    check("and chooses the places it touches", sorted(item["id"] for item in vector.selectedFeatures()) == list(range(10, 21)),
          sorted(item["id"] for item in vector.selectedFeatures()))
    shot("11_zone_three_layers.png")
    press("filter")
    check("one click filters the three", vector.featureCount() == 11 and len(pixels(cover)) == len(codes)
          and len(pixels(height)) == np.count_nonzero(cut), (vector.featureCount(), len(pixels(cover)), len(codes)))
    from filter_mate.adapters.modules import raster_rows
    from filter_mate.core.modules.raster_filter import RasterSelectionMode
    base, road = raster_rows._base_layer(cover), (650010.25, 6860057.25)  # out of the zone, the road of rows 80 to 90
    like, found = raster_object._like(base, cover, *road), raster_object.patch(cover, *road)
    check("under its filter, a land cover is outlined by the class clicked, as its legend draws it", base is not cover
          and like is not None and like.mode == RasterSelectionMode.CLASSES and like.classes == frozenset({2})
          and not found.truncated and abs(found.geometry.area() - 2000 * PIXEL * PIXEL) < 1,
          (base is cover, like, found.truncated, found.geometry.area()))

    # saved and opened again
    held, kept_zones = layer_filter.read(height), [row["wkt"] for row in zones()]
    require("the project is saved with its zones", project.write(path))
    project.clear()
    settle(1500)
    check("another project shows no outline", not margin._zones()._bands, margin._zones()._bands)
    require("and opened again with them", project.read(path))
    settle(3000)
    found = {layer.name(): layer for layer in project.mapLayers().values()}
    height, cover, vector = found["Hauteurs"], found["Occupation"], found["places"]
    click(key)
    settle(1500)
    check("the rasters keep their zones", layer_filter.read(height) == held and [row["wkt"] for row in zones()] == kept_zones
          and len(pixels(height)) == np.count_nonzero(cut), (layer_filter.read(height), held, len(pixels(height))))
    check("the panel its figures and its outlines", until(lambda: zone()[3] == metres(np.count_nonzero(cut)), 20)
          and len(margin._zones()._bands) == 2, (zone(), margin._zones()._bands))
    unfilter(height, cover, vector)
    check("which it unfilters", len(pixels(height)) == len(whole) and vector.featureCount() == 48,
          (layer_filter.read(height), vector.subsetString()))

    # --- two panels on one raster -----------------------------------------------------------------------------------
    from filter_mate.adapters.modules import runner
    margin.clear_zone(above)

    def states():
        return [runner.state_of(item) for item in store.read_modules(project) if item["id"] in (panel, below)]

    def least(name, value):
        ranged = control(name, "range", height)[0]
        ranged.low.setValue(value)
        ranged.flush()
        settle(600)
    for name, where, value in ((panel, model.section_key(panel), 3), (below, key, 5)):
        click(where)
        least(name, value)
        press("filter")
    check("each adds its own", states() == ["applied", "applied"] and pixels(height)[0] >= 5, (states(), layer_filter.read(height)))
    require("saved with the two", project.write(path))
    project.clear()
    settle(1500)
    require("and opened again with the two", project.read(path))
    settle(3500)
    found = {layer.name(): layer for layer in project.mapLayers().values()}
    height, cover, vector, photo = found["Hauteurs"], found["Occupation"], found["places"], found["Photo"]
    check("each still knows its filter", states() == ["applied", "applied"], (states(), layer_filter.read(height)))
    modules.run(below, "unfilter")
    until(lambda: idle() and not modules._duos.running, 30)
    settle(600)
    check("one unfiltered leaves the filter of the other", pixels(height)[0] >= 3 and pixels(height)[0] < 5,
          (layer_filter.read(height), pixels(height)[:1]))

    # --- the object clicked in a photo, in its card -----------------------------------------------------------------
    pictured = modules.create("Objets", place="top", widget=dict(kind="clicked_object", layer=photo.id()))
    click(model.section_key(pictured))
    settle(1200)
    card, card_row = control(pictured, "clicked_object", photo)
    check("a photo of three bands takes a « Clicked object », SAM greyed without its model",
          card_row["engine"] == "sam" and card_row["field"] == "" and not card.engines.button("sam").isEnabled()
          and card.engines.current() == "colour" and card.note.isVisible(), (card_row, card.note.text()))
    margin.refresh()
    tools = modules.tab(pictured).actions
    check("its margin: zoom, follow, the object and the layer", tools.tools() == ("zoom", "follow", "object", "layer")
          and tools.buttons["object"].toolTip() == "Outline an object: Photo"
          and not tools.buttons["layer"].isEnabled(), (tools.tools(), tools.buttons["object"].toolTip()))
    QTest.mouseClick(tools.buttons["object"], Qt.MouseButton.LeftButton)
    settle(300)
    click_at(650022.75, 6860079.75)  # the roof of 40 by 50 pixels

    def held():
        return control(pictured, "clicked_object", photo)[1]
    shape = QgsGeometry.fromWkt(held()["object_wkt"] or "")
    check("the roof clicked is the object of the card, by its colour", not shape.isEmpty()
          and np.count_nonzero(inside(held()["object_wkt"])) == 2000 and abs(held()["object_area"] - 500) < 15
          and np.hypot(held()["object_at"][0] - 650022.75, held()["object_at"][1] - 6860079.75) < 0.5,  # a pixel
          (held()["object_area"], held()["object_at"]))
    check("it is no zone, and nothing waits for Filter", not zones(pictured) and not layer_filter.read(photo),
          (zones(pictured), layer_filter.read(photo)))
    check("its outline is on the map, in yellow", margin._zones().object_count() == 1, margin._zones().object_count())
    card = control(pictured, "clicked_object", photo)[0]
    check("the card shows its area and its picture", until(lambda: card.picture.image() is not None, 10)
          and plain(card.area) == "500 m²" and card.picture.image().width() == 192 and not card.note.isVisible(),
          (plain(card.area), card.picture.image()))
    pictured_image = card.picture.image()
    opaque = [pictured_image.pixelColor(x, y).alpha() > 0
              for x in range(0, pictured_image.width(), 4) for y in range(0, pictured_image.height(), 4)]
    check("its picture is of the photo, not of its outline alone", sum(opaque) > 0.9 * len(opaque),
          (sum(opaque), len(opaque)))
    shot("11_clicked_object.png")
    click_at(650025.25, 6860004.75)  # the water, 20 rows along the south side
    check("another click, another object", abs(held()["object_area"] - 1000) < 30, held()["object_area"])
    click_at(650022.75, 6860079.75)
    card.engines.button("sam").click()
    settle(300)
    check("a greyed SAM is not chosen", held()["engine"] == "sam" and card.engines.current() == "colour", held())
    card.engines.button("colour").click()
    settle(500)
    check("the colour chosen is kept", held()["engine"] == "colour", held())
    margin.refresh()
    check("the layer button writes it", tools.buttons["layer"].isEnabled(), tools.buttons["layer"].toolTip())
    before = set(project.mapLayers())
    QTest.mouseClick(tools.buttons["layer"], Qt.MouseButton.LeftButton)
    settle(600)
    made = [project.mapLayer(layer_id) for layer_id in set(project.mapLayers()) - before]
    check("a layer of its own, the object and its area", len(made) == 1 and made[0].name() == "Photo, objects outlined"
          and made[0].featureCount() == 1 and abs(next(made[0].getFeatures())["area_m2"] - 500) < 15
          and made[0].crs() == photo.crs(), [(layer.name(), layer.featureCount()) for layer in made])
    for layer in made:
        project.removeMapLayer(layer.id())
    QTest.mouseClick(tools.buttons["object"], Qt.MouseButton.LeftButton)
    settle(300)

    # --- the objects like the one clicked, in a photo of three roofs ------------------------------------------------
    roofs = raster("Toits", three_roofs(), three_roofs(), three_roofs())
    project.addMapLayer(roofs)
    roofed = modules.create("Toits", place="top", widget=dict(kind="clicked_object", layer=roofs.id()))
    modules.save_widget(roofed, dict(kind="objects_alike", layer=roofs.id()))
    click(model.section_key(roofed))
    settle(1200)
    canvas.setExtent(roofs.extent())
    canvas.refresh()
    until(lambda: not canvas.isDrawing(), 20)

    def alike_card():
        return control(roofed, "objects_alike", roofs)

    def shown_tiles():
        return [tile for tile in alike_card()[0].tiles if tile.isVisible()]
    card = alike_card()[0]
    check("a « Similar objects » card says how to look, before any object", card.note.isVisible()
          and "Outline an object" in card.note.text() and not shown_tiles() and not card.counts.isVisible(),
          card.note.text())
    margin.refresh()
    tools = modules.tab(roofed).actions
    check("its margin: zoom, follow, the object, the like of it and the layer",
          tools.tools() == ("zoom", "follow", "object", "alike", "layer") and not tools.buttons["alike"].isEnabled()
          and "outline an object first" in tools.buttons["alike"].toolTip(),
          (tools.tools(), tools.buttons["alike"].toolTip()))
    QTest.mouseClick(tools.buttons["object"], Qt.MouseButton.LeftButton)
    settle(300)
    click_at(650022.75, 6860079.75, 1500)  # the first roof, of 40 by 50 pixels
    clicked = control(roofed, "clicked_object", roofs)[1]
    row = alike_card()[1]
    found = row.get("found") or []
    check("the roof like it is found, by its colour, and the small roof and the strip are not",
          len(found) == 1 and found[0]["score"] is None and abs(found[0]["area"] - 500) < 15
          and row.get("searched_from") == clicked["object_wkt"],
          [(item["area"], item["score"]) for item in found])
    twin = inside(found[0]["wkt"]) if found else np.zeros((SIDE, SIDE), bool)
    check("it is the other roof, its pixels and no other", np.count_nonzero(twin) == 2000 and twin[100:140, 110:160].all(),
          np.count_nonzero(twin))
    card = alike_card()[0]
    check("its card shows it, kept, its likeness greyed: the colour scores none", len(shown_tiles()) == 1
          and shown_tiles()[0].isChecked() and not card.likeness.isEnabled()
          and card.likeness.toolTip() == "The colour does not score the likeness: all it found is shown"
          and card.counts.text() == "Kept: 1, rejected: 0" and not card.note.isVisible(),
          (len(shown_tiles()), card.counts.text(), card.note.text()))
    check("its tile shows its picture", until(lambda: alike_card()[0].tiles[0].image() is not None, 10)
          and alike_card()[0].tiles[0].image().width() == 144, alike_card()[0].tiles[0].image())
    margin.refresh()
    check("the clicked roof and the one like it are on the map, the like of it looked for again from the margin",
          margin._zones().object_count() == 2 and tools.buttons["alike"].isEnabled()
          and tools.buttons["alike"].toolTip() == "Look for similar objects in the map: Toits",
          (margin._zones().object_count(), tools.buttons["alike"].toolTip()))
    shot("12_similar_objects.png")
    QTest.mouseClick(shown_tiles()[0], Qt.MouseButton.LeftButton)
    settle(600)
    check("a tile clicked rejects its object: off the map, and not written",
          len(alike_card()[1].get("rejected") or []) == 1 and not alike_card()[0].tiles[0].isChecked()
          and alike_card()[0].counts.text() == "Kept: 0, rejected: 1" and margin._zones().object_count() == 1,
          (alike_card()[1].get("rejected"), margin._zones().object_count()))
    QTest.mouseClick(shown_tiles()[0], Qt.MouseButton.LeftButton)
    settle(600)
    check("clicked again, kept again", not alike_card()[1].get("rejected") and margin._zones().object_count() == 2,
          (alike_card()[1].get("rejected"), margin._zones().object_count()))
    margin.refresh()
    before = set(project.mapLayers())
    QTest.mouseClick(tools.buttons["layer"], Qt.MouseButton.LeftButton)
    settle(600)
    made = [project.mapLayer(layer_id) for layer_id in set(project.mapLayers()) - before]
    check("the layer button writes the clicked roof and the one like it",
          len(made) == 1 and made[0].name() == "Toits, objects outlined" and made[0].featureCount() == 2
          and all(abs(feature["area_m2"] - 500) < 15 for feature in made[0].getFeatures()),
          [(layer.name(), layer.featureCount()) for layer in made])
    for layer in made:
        project.removeMapLayer(layer.id())
    canvas.setExtent(QgsRectangle(650000, 6860060, 650045, 6860100))  # the first roof, not the other
    canvas.refresh()
    until(lambda: not canvas.isDrawing(), 20)
    QTest.mouseClick(tools.buttons["alike"], Qt.MouseButton.LeftButton)
    settle(800)
    row = alike_card()[1]
    check("looked for again where the map shows no other roof: none, and the card says so",
          not row.get("found") and row.get("searched_from") == clicked["object_wkt"]
          and alike_card()[0].note.text() == "No object like it in the map." and margin._zones().object_count() == 1,
          (row.get("found"), alike_card()[0].note.text(), canvas.extent().toString()))
    canvas.setExtent(roofs.extent())
    canvas.refresh()
    until(lambda: not canvas.isDrawing(), 20)
    QTest.mouseClick(tools.buttons["alike"], Qt.MouseButton.LeftButton)
    settle(800)
    check("and again over the whole photo: the other roof", len(alike_card()[1].get("found") or []) == 1
          and margin._zones().object_count() == 2, alike_card()[1].get("found"))
    QTest.mouseClick(tools.buttons["object"], Qt.MouseButton.LeftButton)
    settle(300)

    # --- the buildings near the roofs kept: « Keep nearby » --------------------------------------------------------
    from filter_mate.adapters.modules import near_features
    context = project.transformContext()
    objects = [clicked["object_wkt"], alike_card()[1]["found"][0]["wkt"]]
    lambert = QgsCoordinateReferenceSystem("EPSG:2154")
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    degrees = blocks("En degrés", memory=True)
    to_degrees = QgsCoordinateTransform(lambert, wgs84, context)
    moved = QgsVectorLayer("Polygon?crs=EPSG:4326&field=name:string(20)", "En degrés", "memory")
    copies = []
    for feature in degrees.getFeatures():
        shape = QgsGeometry(feature.geometry())
        shape.transform(to_degrees)
        item = QgsFeature(moved.fields())
        item.setAttributes([feature["name"]])
        item.setGeometry(shape)
        copies.append(item)
    moved.dataProvider().addFeatures(copies)

    def names(layer, ids):
        return sorted(feature["name"] for feature in layer.getFeatures(QgsFeatureRequest().setFilterFids(ids)))
    check("the buildings of a layer in degrees within 25 m and 50 m of roofs in metres",
          names(moved, near_features.within(moved, objects, lambert, 25, context)) == ["Près A", "Près B"]
          and names(moved, near_features.within(moved, objects, lambert, 50, context)) == ["Loin", "Près A", "Près B"]
          and not near_features.within(moved, objects, lambert, 0, context),
          names(moved, near_features.within(moved, objects, lambert, 50, context)))
    in_degrees = []
    for wkt in objects:
        shape = QgsGeometry.fromWkt(wkt)
        shape.transform(to_degrees)
        in_degrees.append(shape.asWkt())
    check("roofs in degrees too: measured in metres in the UTM zone of their centre",
          near_features.metric_crs(wgs84, [QgsGeometry.fromWkt(wkt) for wkt in in_degrees], context).authid()
          == "EPSG:32631"
          and names(moved, near_features.within(moved, in_degrees, wgs84, 25, context)) == ["Près A", "Près B"]
          and names(moved, near_features.within(moved, in_degrees, wgs84, 10, context)) == ["Près A"],
          names(moved, near_features.within(moved, in_degrees, wgs84, 25, context)))
    mercator = QgsCoordinateReferenceSystem("EPSG:3857")
    to_mercator = QgsCoordinateTransform(lambert, mercator, context)
    in_mercator = []
    for wkt in objects:
        shape = QgsGeometry.fromWkt(wkt)
        shape.transform(to_mercator)
        in_mercator.append(shape.asWkt())
    check("roofs in Web Mercator: not its metres, 1.5 times too large here, but those of the UTM zone",
          near_features.metric_crs(mercator, [QgsGeometry.fromWkt(wkt) for wkt in in_mercator], context).authid()
          == "EPSG:32631"
          and near_features.metric_crs(lambert, [QgsGeometry.fromWkt(wkt) for wkt in objects], context) == lambert
          and names(moved, near_features.within(moved, in_mercator, mercator, 25, context)) == ["Près A", "Près B"],
          names(moved, near_features.within(moved, in_mercator, mercator, 25, context)))

    buildings = blocks()
    project.addMapLayer(buildings)
    housed = modules.create("Bâtiments", mate=roofed, widget=dict(kind="values", layer=buildings.id(), field="name"))
    click(model.section_key(roofed))
    settle(1200)
    require("the duo of the roofs and the buildings is open", sections.is_open(model.section_key(roofed))
            and sections.is_open(model.section_key(housed)), sections.view.row.current())
    margin.refresh()
    settle(300)

    def chosen():
        return sorted(feature["name"] for feature in buildings.selectedFeatures())

    def choice():
        return next((row for module in store.read_modules(project) if module["id"] in (roofed, housed)
                     for row in module["rows"] if row["kind"] == "map_choice" and row["layer_id"] == buildings.id()),
                    None)

    def chosen_keys():
        held = choice() or {}
        return sorted(held.get("chosen") or []), sorted(feature[held["field"]] for feature in
                                                        buildings.selectedFeatures()) if held else None
    card = alike_card()[0]
    check("« Keep nearby » names the buildings of the duo, unticked, its distances hidden", card.near_box.isEnabled()
          and not card.near_box.isChecked() and card.near_box.text() == "Keep nearby: Bâtiments"
          and not card.near.isVisible() and not alike_card()[1].get("near"),
          (card.near_box.isEnabled(), card.near_box.text(), card.near.isVisible()))
    QTest.mouseClick(card.near_box, Qt.MouseButton.LeftButton)
    settle(1500)
    card = alike_card()[0]
    check("ticked, it keeps within 25 m: its chips show it", alike_card()[1].get("near") == 25
          and card.near_box.isChecked() and card.near_box.text() == "Keep within 25 m: Bâtiments"
          and card.near.isVisible() and card.near.current() == "25" and card.near.keys() == ["10", "25", "50"],
          (alike_card()[1].get("near"), card.near_box.text(), card.near.current()))
    check("the buildings within 25 m of the roof clicked and of the one like it are selected", chosen() ==
          ["Près A", "Près B"], chosen())
    check("and are the choice on the map of the duo", choice() is not None and len(chosen_keys()[0]) == 2
          and chosen_keys()[0] == chosen_keys()[1], chosen_keys())
    shot("13_keep_nearby.png")
    press("filter")
    check("Filter keeps them", layer_filter.read(buildings) and buildings.featureCount() == 2
          and sorted(feature["name"] for feature in buildings.getFeatures()) == ["Près A", "Près B"],
          (buildings.subsetString(), buildings.featureCount()))
    alike_card()[0].near.button("50").click()
    settle(1500)
    check("filtered, 50 m still finds the one further: the buildings are read without the filter of the panels",
          alike_card()[1].get("near") == 50 and len(chosen_keys()[0]) == 3 and chosen() == ["Près A", "Près B"],
          (chosen_keys(), chosen()))
    press("filter")
    check("and Filter keeps the three", buildings.featureCount() == 3
          and sorted(feature["name"] for feature in buildings.getFeatures()) == ["Loin", "Près A", "Près B"],
          (buildings.subsetString(), buildings.featureCount()))
    unfilter(buildings)
    check("unfiltered, all of them again", buildings.featureCount() == 5, buildings.featureCount())
    click(model.section_key(roofed))
    settle(600)
    check("the duo open again", sections.is_open(model.section_key(roofed)) and sections.is_open(model.section_key(housed)),
          sections.view.row.current())
    alike_card()[0].near.button("10").click()
    settle(1500)
    check("10 m: the building near the roof clicked only", alike_card()[1].get("near") == 10 and chosen() == ["Près A"]
          and alike_card()[0].near_box.text() == "Keep within 10 m: Bâtiments", (alike_card()[1].get("near"), chosen()))
    alike_card()[0].near.button("50").click()
    settle(1500)
    check("50 m: one more, near the roof like it; the small roof the colour left out counts for nothing",
          alike_card()[1].get("near") == 50 and chosen() == ["Loin", "Près A", "Près B"]
          and chosen_keys()[0] == chosen_keys()[1], (chosen(), chosen_keys()))
    QTest.mouseClick(shown_tiles()[0], Qt.MouseButton.LeftButton)
    settle(1500)
    check("the roof like it rejected, the buildings near it are no longer chosen",
          len(alike_card()[1].get("rejected") or []) == 1 and chosen() == ["Près A"]
          and chosen_keys()[0] == chosen_keys()[1], (chosen(), alike_card()[1].get("rejected")))
    QTest.mouseClick(shown_tiles()[0], Qt.MouseButton.LeftButton)
    settle(1500)
    check("kept again, chosen again", chosen() == ["Loin", "Près A", "Près B"], chosen())
    QTest.mouseClick(alike_card()[0].near_box, Qt.MouseButton.LeftButton)
    settle(1500)
    card = alike_card()[0]
    check("unticked: nothing chosen, the chips hidden", not alike_card()[1].get("near") and not chosen()
          and not (choice() or {}).get("chosen") and not card.near.isVisible()
          and card.near_box.text() == "Keep nearby: Bâtiments", (chosen(), choice(), card.near_box.text()))

    # --- the raster goes --------------------------------------------------------------------------------------------
    click(model.section_key(panel))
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
    check("watchdog", False, "The recipe exceeded eight minutes")
    os._exit(2)


QTimer.singleShot(8 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
