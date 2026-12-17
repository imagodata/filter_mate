"""EXPLORING with a raster or a point cloud, as with a vector layer: the cards of the mockup, run by QGIS with --code.

Same harness as check_native_duo.py, plus FM_CLOUD, the path of a .copc.laz with a Classification (the point cloud part
is skipped without it). What it holds:

- no card repeats the layer chosen above it; its details are the tooltip of the chooser;
- one card says how to choose: the values, the pipette or an expression of a raster; the classes, the attributes or an
  expression of a point cloud; the group in use alone is shown, and its line of words names the three;
- what the user does in a group, the pipettes of the margin and a saved state bring the group they need;
- no title has a box; what is rare is in a folded card; nothing is cut at the right of a narrow dock;
- the band is the one of the vector layers;
- while the layout is edited, the cards stay and their words are moved;
- with the section headers, the groups are back as they were.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsPalettedRasterRenderer, QgsPointCloudLayer, QgsProject, QgsRasterLayer, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QSettings, Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QWidget
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(90, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
CLOUD = os.environ.get("FM_CLOUD", "")
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()
LEFT = Qt.MouseButton.LeftButton
CODE = int(Qt.ItemDataRole.UserRole)  # of a class row; then its count, its colour, its name, its count as written


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "EXPLORING with a raster or a point cloud",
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


def raster_file(name, bands, kind, crs=2154, origin=(650000, 6860900), cell=20.0):
    from osgeo import gdal, osr
    path = str(WORK / f"{name}.tif")
    height, width = bands[0].shape
    dataset = gdal.GetDriverByName("GTiff").Create(path, width, height, len(bands), kind)
    dataset.SetGeoTransform((origin[0], cell, 0, origin[1], 0, -cell))
    reference = osr.SpatialReference()
    reference.ImportFromEPSG(crs)
    dataset.SetProjection(reference.ExportToWkt())
    for index, values in enumerate(bands, start=1):
        dataset.GetRasterBand(index).WriteArray(values)
    dataset = None
    return path


def rasters():
    """Heights (one band), a photograph (four bands), a land cover (classes), another one whose codes are far apart."""
    import numpy
    from osgeo import gdal
    rng = numpy.random.default_rng(3)
    y, x = numpy.mgrid[0:120, 0:120]
    heights = 12 * numpy.exp(-((x - 60) ** 2 + (y - 50) ** 2) / 900) + rng.random((120, 120)) * 2 + 140
    photo = [numpy.clip(base + 60 * numpy.sin(x / step) + rng.normal(0, 12, (120, 120)), 0, 255).astype("uint8")
             for base, step in ((110, 9), (120, 13), (90, 17), (150, 21))]
    cover = (1 + (x // 40) + 3 * (y // 60)).astype("uint8")
    world = numpy.array([10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100, 100], dtype="uint8")[(x // 10).astype(int)]
    made = [QgsRasterLayer(raster_file("heights", [heights.astype("float32")], gdal.GDT_Float32), "Heights"),
            QgsRasterLayer(raster_file("photo", photo, gdal.GDT_Byte), "Photo"),
            QgsRasterLayer(raster_file("cover", [cover], gdal.GDT_Byte), "Cover"),
            QgsRasterLayer(raster_file("world", [world], gdal.GDT_Byte), "World")]
    names = ("Water", "Meadow", "Forest", "Road", "Buildings", "Bare ground")
    colors = ("#3b7dd8", "#a6d96a", "#1a7f37", "#7a7a7a", "#c94f3a", "#c9a36a")
    made[2].setRenderer(QgsPalettedRasterRenderer(made[2].dataProvider(), 1, [
        QgsPalettedRasterRenderer.Class(index, QColor(color), name)
        for index, (name, color) in enumerate(zip(names, colors), start=1)]))
    made[3].setRenderer(QgsPalettedRasterRenderer(made[3].dataProvider(), 1, [
        QgsPalettedRasterRenderer.Class(code, QColor(colors[index % 6]), f"Class {code}")
        for index, code in enumerate((10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100))]))
    return made


def shown_groups(panel):
    """The cards seen, from the top."""
    from qgis.PyQt.QtWidgets import QGroupBox
    shown = [group for group in panel.findChildren(QGroupBox) if group.isVisible()]
    return [group.objectName() for group in sorted(shown, key=lambda group: group.mapTo(panel, QPoint(0, 0)).y())]


def cut(dock, area):
    """The widgets of EXPLORING that run past the right edge of its view."""
    edge = area.viewport().width()
    out = []
    for child in area.widget().findChildren(QWidget):
        if child.isVisible() and child.width() > 1:
            right = child.mapTo(area.widget(), QPoint(child.width(), 0)).x()
            if right > edge + 1:
                out.append((child.objectName() or type(child).__name__, right - edge))
    if out:  # what asks for that width
        out.insert(0, sorted(((child.minimumSizeHint().width(), child.objectName() or type(child).__name__)
                              for child in area.widget().findChildren(QWidget) if child.isVisible()), reverse=True)[:9])
    return out


def click(widget, at=None):
    QTest.mouseClick(widget, LEFT, Qt.KeyboardModifier.NoModifier, at or widget.rect().center())
    settle(200)


def click_row(rows, code):
    """As the pointer does, anywhere on the row."""
    for row in range(rows.count()):
        item = rows.item(row)
        if item.data(Qt.ItemDataRole.UserRole) == code:
            rows.scrollToItem(item)
            QTest.mouseClick(rows.viewport(), LEFT, Qt.KeyboardModifier.NoModifier,
                             rows.visualItemRect(item).center())
            settle(200)
            return
    raise LookupError(code)


def steps(dock, vector, layers, shot):
    heights, photo, cover, world = layers[:4]
    coverage = dock._controller_integration.coverage_controller
    area, native, sections = dock.scrollArea_frame_exploring, dock._fm_native, dock._fm_sections
    chooser = dock.comboBox_filtering_current_layer

    def activate(layer, wait=1200):
        qgis.utils.iface.setActiveLayer(layer)
        settle(wait)
        until(idle, 20)
        settle(700)

    def word(panel, group, key):
        line = panel._cards.segments(group)
        area.ensureWidgetVisible(line, 0, 0)
        click(line.button(key))

    def band():
        settle(400)
        strip = coverage._extras._strip
        return f"{strip.caption()} > {strip.value()}", strip.kind()

    def part():
        return round(dock._fm_sections._splitter.sizes()[0] / sum(dock._fm_sections._splitter.sizes()), 2)

    activate(vector)
    shot("00_vector.png")
    vector_part = part()

    # --- a raster of one band
    activate(heights)
    panel = coverage._raster_panel
    panel._runtime_asked = True  # no dialog offers SAM
    shot("01_heights.png")
    check("heights: no card repeats the layer", coverage._extras._card.isHidden())
    check("heights: the chooser says the rest", "Float32" in chooser.toolTip() and "heights.tif" in chooser.toolTip(),
          chooser.toolTip())
    check("heights: one card", shown_groups(panel) == ["mGroupBox_raster_value_range"], shown_groups(panel))
    check("heights: its title", panel._range_group.title() == "Choose", panel._range_group.title())
    words = panel._cards.segments("range")
    check("heights: the three ways", words.keys() == ["range", "pipette", "expression"]
          and [words.button(key).text() for key in words.keys()] == ["Values", "Pipette", "Expression"], words.keys())
    check("heights: nothing is cut", not cut(dock, area), cut(dock, area))
    check("heights: the band", band() == ("All of Heights > ", "vector"), band())
    check("heights: EXPLORING takes the height of its card", part() > 0.3, (vector_part, part()))
    panel._min_spin.setFocus()
    panel._min_spin.lineEdit().selectAll()
    QTest.keyClicks(panel._min_spin.lineEdit(), "145")
    QTest.keyClick(panel._min_spin.lineEdit(), Qt.Key.Key_Return)
    until(lambda: panel.kept_ratio() is not None, 20)
    shot("05_range.png")
    said, _kind = band()
    check("heights: a bound typed", panel.selection() is not None and panel.selection().minimum == 145, panel.selection())
    check("heights: the band names the choice and what it keeps", said.startswith("≥ 145 > ") and said.endswith("%"), said)
    panel.set_pixel_values(651200, 6860000, {1: 148.25})
    settle(200)
    check("heights: what was read is said", panel._readout.isVisible() and panel._readout.text().startswith("148.25"),
          panel._readout.text())
    word(panel, "range", "pipette")
    check("heights: another way to choose", shown_groups(panel) == ["mGroupBox_raster_pipette"], shown_groups(panel))
    check("heights: its tool goes on the map", panel.pipette_was_on())
    check("heights: the pipette card is not empty", panel._tolerance_spin.isVisible() and panel._target_segments.isVisible())
    shot("06_pipette.png")
    click(panel._target_buttons["object"])
    check("heights: an object, its engine is asked", panel.pick_target() == "object" and panel._engine_segments.isVisible()
          and panel._engine_segments.current() == "color", (panel.pick_target(), panel._engine_segments.current()))
    check("heights: nothing is cut with an object", not cut(dock, area), cut(dock, area))
    shot("07_object.png")
    click(panel._target_buttons["similar_objects"])
    check("heights: nothing is cut with similar objects", not cut(dock, area), cut(dock, area))
    shot("08_similar.png")
    click(panel._target_buttons["similar"])
    word(panel, "pipette", "expression")
    check("heights: the expression", shown_groups(panel) == ["mGroupBox_raster_expression"]
          and panel._expression_edit.isVisible(), shown_groups(panel))
    check("heights: no empty histogram under it", panel._expression_histogram.isVisible()
          is panel._expression_histogram.has_bars(), panel._expression_histogram.has_bars())
    check("heights: nothing is cut with an expression", not cut(dock, area), cut(dock, area))
    shot("09_expression.png")
    word(panel, "expression", "range")
    area.verticalScrollBar().setValue(0)
    title = QPoint(60, 14)
    click(panel._range_group, title)
    check("heights: a click on the title folds the card", panel._range_group.isCollapsed() and panel._range_group.isChecked())
    folded = part()
    click(panel._range_group, title)
    settle(600)
    check("heights: and unfolds it, whole", not panel._range_group.isCollapsed() and panel._histogram.isVisible()
          and panel._quantity_edit.isHidden() and panel._quantity_status.isHidden() and panel._band_note.isHidden()
          and panel._cards.segments("range").isVisible(), (folded, part()))

    # --- a photograph
    activate(photo)
    shot("02_photo.png")
    check("photo: the bands come after the choice", shown_groups(panel)[:1] == ["mGroupBox_raster_value_range"]
          or panel.layout().indexOf(panel._bands_group) > panel.layout().indexOf(panel._range_group), shown_groups(panel))
    check("photo: they are folded", panel._bands_group.isVisible() and panel._bands_group.isCollapsed()
          and panel._bands_group.title() == "Bands", panel._bands_group.title())
    check("photo: the bands read", panel._band_note.isVisible() and panel._band_note.text() == "3 bands", panel._band_note.text())
    check("photo: nothing is cut", not cut(dock, area), cut(dock, area))
    area.ensureWidgetVisible(panel._bands_group, 0, 0)
    click(panel._bands_group, title)
    check("photo: a click unfolds them", not panel._bands_group.isCollapsed() and panel._display_combo.isVisible())
    for number in (2, 3):
        panel._band_rows[number]["pipette"].click()
        settle(300)
    check("photo: one band left", panel._band_note.text() == "Band 1" and panel._derivative_combo.isEnabled(), panel._band_note.text())
    check("photo: nothing is cut with the bands", not cut(dock, area), cut(dock, area))
    shot("10_bands.png")

    # --- a land cover
    activate(cover)
    shot("03_cover.png")
    check("cover: its classes first", shown_groups(panel) == ["mGroupBox_raster_pipette"], shown_groups(panel))
    words = panel._cards.segments("pipette")
    check("cover: the word", [words.button(key).text() for key in words.keys()] == ["Classes", "Values", "Expression"], words.keys())
    rows = panel._class_rows
    check("cover: a row for each class", rows.isVisible() and rows.count() == 6 and rows.item(2).data(CODE + 3) == "Forest",
          rows.count())
    shares = [rows.item(row).data(CODE + 1) for row in range(rows.count())]
    check("cover: their pixels", all(shares) and len(set(shares)) == 1, shares)
    click_row(rows, 3)
    until(lambda: panel.kept_ratio() is not None, 20)
    check("cover: a click keeps the class", panel.selection() is not None and sorted(panel.selection().classes) == [3],
          panel.selection())
    check("cover: the band names it", band()[0].startswith("Forest > "), band())
    click_row(rows, 1)
    check("cover: a second one", sorted(panel.selection().classes) == [1, 3] and band()[0].startswith("Forest, Water"), band())
    shot("11_classes.png")
    click_row(rows, 3)
    click_row(rows, 1)
    check("cover: none again", panel.selection() is None and band()[0].startswith("All of Cover"), (panel.selection(), band()))
    panel.set_color_sample({1: 5.0})  # the pipette on the map
    settle(300)
    checked = [rows.item(row).data(CODE) for row in range(rows.count()) if rows.item(row).checkState() == Qt.CheckState.Checked]
    check("cover: the pipette checks its row", checked == [5] and panel._chips_widget.isHidden(), checked)
    check("cover: nothing is cut", not cut(dock, area), cut(dock, area))

    # --- each layer comes back as it was left
    activate(heights)
    check("heights again: its choice", shown_groups(panel) == ["mGroupBox_raster_value_range"]
          and panel.selection() is not None and panel.selection().minimum == 145, (shown_groups(panel), panel.selection()))

    activate(world)
    shares = {rows.item(row).data(CODE): rows.item(row).data(CODE + 4) for row in range(rows.count())}
    check("world: the pixels of codes far apart", shares == {
        **{code: "8.3 %" for code in (10, 20, 30, 40, 50, 60, 70, 80, 90, 95)}, 100: "16.7 %"}, shares)

    if len(layers) > 4:
        cloud_steps(dock, coverage, layers[4], activate, word, band, shot)

    # --- a vector layer again, then the layouts of 5.1.1
    activate(vector)
    check("vector again: its card", not coverage._host.isVisible() and native.choice.group(native.choice.current()).isVisible())
    check("vector again: the height it had", abs(part() - vector_part) < 0.06, (vector_part, part()))
    activate(photo)
    editor = dock._fm_layout_editor
    editor.begin_panel("exploring")
    settle(600)
    words = {name: word for word, name in panel.card_choices().items() if word.isVisible()}
    placed = sorted(words, key=lambda name: words[name].x())
    check("edited: the cards stay", native.cards and len(shown_groups(panel)) == 2 and len(words) == 3
          and shown_groups(panel)[-1] == "mGroupBox_raster_bands", (shown_groups(panel), list(words)))
    check("edited: the words are moved, the rest waits", all(word.isEnabled() for word in words.values())
          and not panel._bands_group.isEnabled(), list(words))
    first, second = words[placed[0]], words[placed[1]]
    first.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(first, Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
    settle(400)
    check("edited: the word is one place further, in every card", second.x() < first.x()
          and editor.chosen_group_order("raster").index(placed[1]) < editor.chosen_group_order("raster").index(placed[0]),
          editor.chosen_group_order("raster"))
    shot("12_edited.png")
    editor.undo()
    settle(300)
    check("edited and undone: the words of before", first.x() < second.x(),
          (first.x(), second.x(), editor.chosen_group_order("raster")))
    activate(cover)  # « Classes » in the place of « Pipette »: its words are new buttons
    words = {name: word for word, name in panel.card_choices().items() if word.isVisible()}
    check("edited, another layer: its words are moved too, its rows wait", editor.is_editing("exploring") and len(words) == 3
          and all(word.isEnabled() and word in editor._exploring_drag._handles for word in words.values())
          and not panel._class_rows.isEnabled(), (list(words), panel._class_rows.isEnabled()))
    placed = sorted(words, key=lambda name: words[name].x())
    chosen = panel.selection()
    QTest.mouseClick(words[placed[1]], Qt.MouseButton.LeftButton)
    settle(200)
    check("edited, another layer: a click on a word chooses nothing", words[placed[0]].isVisible()
          and panel.selection() == chosen, shown_groups(panel))
    activate(photo)
    editor.finish()
    settle(600)
    check("edited: live again", panel._bands_group.isEnabled() and native.cards
          and panel._range_group.title() == "Choose", shown_groups(panel))
    sections.set_headers("stacked")
    settle(600)
    check("headers: the groups and the card of the layer", len(shown_groups(panel)) == 4 and coverage._extras._card.isVisible()
          and panel._range_group.title().startswith("VALUE RANGE"), shown_groups(panel))
    shot("13_headers.png")
    sections.set_headers("rail")
    settle(600)
    check("tabs: the cards", panel._range_group.title() == "Choose" and coverage._extras._card.isHidden(), shown_groups(panel))


def cloud_steps(dock, coverage, cloud, activate, word, band, shot):
    area, panel = dock.scrollArea_frame_exploring, coverage._pc_panel
    activate(cloud, 2500)
    rows = panel._classes_list
    until(lambda: rows.count() and rows.item(0).data(CODE + 1) > 0, 8)
    counted = rows.most() > 0  # QGIS gives the points of a class only when it read the whole cloud
    settle(600)
    check("cloud: from its first card", area.verticalScrollBar().value() == 0, area.verticalScrollBar().value())
    shot("04_cloud.png")
    check("cloud: no card repeats the layer", coverage._extras._card.isHidden())
    check("cloud: one choice, then the rest", shown_groups(panel) == ["mGroupBox_point_cloud_classes", "mGroupBox_point_cloud_height"],
          shown_groups(panel))
    check("cloud: the titles", (panel._classes_group.title(), panel._hag_group.title()) == ("Choose", "More options"),
          (panel._classes_group.title(), panel._hag_group.title()))
    check("cloud: the rest is folded", panel._hag_group.isCollapsed())
    names = [rows.item(row).data(CODE + 3) for row in range(rows.count())]
    check("cloud: the classes it holds, by their names", "Ground" in names and not any("-" in name[:4] for name in names), names)
    said = [rows.item(row).data(CODE + 4) for row in range(rows.count())]
    check("cloud: their points", all(said) if counted else not any(said), (counted, said))
    check("cloud: the points of a small one are counted", counted or cloud.pointCount() > 1e6, cloud.pointCount())
    check("cloud: nothing is cut", not cut(dock, area), cut(dock, area))
    check("cloud: every class", panel._class_summary_label.text() == "All classes", panel._class_summary_label.text())
    click_row(rows, 2)
    said, kind = band()
    check("cloud: a click keeps the class", panel.checked_class_codes() == [2], panel.checked_class_codes())
    check("cloud: the band", said.startswith("Ground > ") and ("points" in said or not counted) and kind == "vector", (said, kind))
    shot("14_ground.png")
    word(panel, "classes", "ranges")
    check("cloud: attributes", shown_groups(panel)[0] == "mGroupBox_point_cloud_ranges", shown_groups(panel))
    panel._add_condition_button.click()
    settle(300)
    check("cloud: nothing is cut with a condition", not cut(dock, area), cut(dock, area))
    shot("15_attributes.png")
    word(panel, "ranges", "expression")
    check("cloud: an expression", shown_groups(panel)[0] == "mGroupBox_point_cloud_expression", shown_groups(panel))
    shot("16_cloud_expression.png")
    word(panel, "expression", "classes")
    check("cloud: the classes as they were left", panel.checked_class_codes() == [2] and rows.isVisible())
    area.ensureWidgetVisible(panel._hag_group, 0, 0)
    click(panel._hag_group, QPoint(60, 14))
    check("cloud: the rest unfolds", not panel._hag_group.isCollapsed() and panel._hag_check.isVisible()
          and panel._apply_tiles_check.isVisible() and not panel._hag_spin.isEnabled())
    check("cloud: nothing is cut with the rest", not cut(dock, area), cut(dock, area))
    shot("17_options.png")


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
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = True
    if os.environ.get("FM_DARK"):  # the same recipe, for its captures
        config["APP"]["DOCKWIDGET"]["COLORS"]["ACTIVE_THEME"]["value"] = "dark"
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project = QgsProject.instance()
    vector = QgsVectorLayer("Polygon?crs=EPSG:2154&field=id:integer&field=nom:string(30)", "Quartiers", "memory")
    layers = rasters()
    if CLOUD:
        layers.append(QgsPointCloudLayer(CLOUD, "Lines", "copc"))
    for layer in (vector, *layers):
        require(f"{layer.name()} opens", layer.isValid(), layer.error().message())
    for layer in (*reversed(layers), vector):
        project.addMapLayer(layer)
    qgis.utils.iface.setActiveLayer(vector)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    steps(dock, vector, layers, shot)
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
