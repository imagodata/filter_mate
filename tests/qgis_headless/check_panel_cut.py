"""The section of a point cloud in a custom panel, in the complete plugin, run by QGIS with --code.

Same harness as check_panel_cloud.py (FM_CLOUD, the path of a .copc.laz with a Classification). What it holds:

- the card draws the points of a strip two metres wide across the cloud, those QGIS gives for it, west on the left,
  each in the colour of its class, and says how many they are and how long the strip is;
- its handle moves the strip from the north to the south: the card follows, the line on the map too, and nothing waits
  for Filter;
- a class kept in the panel leaves the others grey, before Filter as after it, though the cloud is filtered then;
- the form offers a section to a cloud only, and asks no attribute for it;
- saved and opened again, the section is where it was left; the cloud gone, the widget says it.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsDoubleRange, QgsFeature, QgsGeometry, QgsPointCloudLayer, QgsPointXY, QgsProject,
    QgsRectangle, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
CLOUD = os.environ["FM_CLOUD"]
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()
TYPES = ("cafe", "bar", "museum", "atm")
COUNTS = (24, 12, 8, 4)


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the section of a point cloud in a custom panel",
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
    cloud = QgsPointCloudLayer(CLOUD, "LiDAR", "copc")
    require("the point cloud opens", cloud.isValid(), CLOUD)
    project.addMapLayer(cloud)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.modules import cloud_cuts, store
    from filter_mate.adapters.modules.cloud_rows import points
    from filter_mate.core.modules import cloud_cut, model
    from filter_mate.core.modules.errors import WidgetError
    require("QGIS reads the classes of the cloud", until(lambda: points(cloud, "Classification"), 60))
    canvas = qgis.utils.iface.mapCanvas()

    def click(key):
        QTest.mouseClick(sections.view.row.chip(key), Qt.MouseButton.LeftButton)
        settle(250)

    def shot(name, what=None):
        settle(300)
        (what or dock).grab().save(str(SHOTS / name))

    def control(module, kind, field=""):
        row = next(row for item in store.read_modules(project) if item["id"] == module for row in item["rows"]
                   if row["kind"] == kind and (not field or row["field"] == field))
        return modules.tab(module).control(row["id"]), row
    bar = {name: getattr(dock, button) for name, button in
           dict(filter="pushButton_action_filter", undo="pushButton_action_undo_filter",
                redo="pushButton_action_redo_filter", unfilter="pushButton_action_unfilter").items()}

    def press(name):
        QTest.mouseClick(bar[name], Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(600)

    def keep(module, code):
        listed = control(module, "values")[0].values
        for row in range(listed.count()):
            if listed.item(row).data(Qt.ItemDataRole.UserRole) == code:
                listed.scrollToItem(listed.item(row))
                QTest.mouseClick(listed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 listed.visualItemRect(listed.item(row)).center())
                settle(700)
                return
        raise LookupError(code)

    def strip(at, width=2.0):
        """The points QGIS gives for the strip at ``at``, read here from the layer of the project."""
        where = cloud_cut.line(cloud_cuts.box_of(cloud), at)
        box = QgsRectangle(where.west, where.north - width / 2, where.east, where.north + width / 2)
        return where, cloud.dataProvider().identify(0.0, QgsGeometry.fromRect(box), QgsDoubleRange(), 1000000)

    def read(module):
        """The section its card shows, once it is read."""
        card = control(module, "cloud_cut")[0]
        require("its section is read", until(lambda: (card._shown or {}).get("cut") is not None
                                             and not card._shown.get("reading") and card.view._cut is card._shown["cut"],
                                             30), card._shown)
        return card, card._shown["cut"]

    def same(read, given):
        """Whether the numbers read are those given, in any order (the card keeps them in single precision)."""
        import numpy as np
        return len(read) == len(given) and bool(np.allclose(np.sort(np.asarray(read, "float64")), np.sort(given),
                                                            atol=0.01))

    def drawn(card):
        """``{colour: points}`` the card draws, "" for the points left grey."""
        return {name: shape.count() for name, shape in card.view.groups()}

    qgis.utils.iface.mainWindow().resize(1580, 960)
    qgis.utils.iface.setActiveLayer(cloud)
    canvas.setExtent(cloud.extent())
    settle(600)

    # --- the section of the whole cloud -----------------------------------------------------------------------------
    panel = modules.create("LiDAR", widget=dict(kind="cloud_cut", layer=cloud.id()))
    key = model.section_key(panel)
    settle(1200)
    card, row = control(panel, "cloud_cut")
    check("it is named Section, and stands in the middle", (row["title"], row["field"], row["at"], row["width"])
          == ("Section", "Z", 0.5, 2.0), row)
    holder = modules.tab(panel)._views[row["id"]][3]
    check("its card says the cloud", (holder.layer_tag.name(), holder.layer_tag._icon) == ("LiDAR", "layer_cloud")
          and not holder.layer_tag.isHidden(), (holder.layer_tag.name(), holder.layer_tag._icon))
    card, cut = read(panel)
    where, given = strip(0.5)
    check("it holds the points QGIS gives for its strip", 0 < len(cut.along) == len(given) and not cut.thinned,
          (len(cut.along), len(given), cut.thinned))
    check("west on the left, in metres", abs(cut.length - (where.east - where.west)) < 0.01
          and 0 <= cut.along.min() and cut.along.max() <= cut.length
          and same(cut.along, [point["X"] - where.west for point in given]),
          (cut.length, cut.along.min(), cut.along.max()))
    check("with their elevations and their classes", same(cut.heights, [point["Z"] for point in given])
          and sorted(int(code) for code in cut.codes) == sorted(int(point["Classification"]) for point in given),
          sorted(set(int(code) for code in cut.codes)))
    check("every point kept: nothing is chosen", bool(cut.kept.all()), int(cut.kept.sum()))
    figure = f"{len(given):,}".replace(",", " ")
    plain = " ".join(card.said.text().replace(" ", " ").replace("\xa0", " ").split())
    check("it says how many they are, over two metres", plain == f"{len(given):,} points over 2 m wide".replace(",", " "),
          (card.said.text(), figure))
    check("and how long the strip is", (card.start.text(), " ".join(card.end.text().split())) == (
        "0 m", f"{round(cut.length):,} m".replace(",", " ")), (card.start.text(), card.end.text(), cut.length))
    shown = drawn(card)
    check("it draws them all, none grey", sum(shown.values()) >= 0.98 * len(given) and "" not in shown, shown)
    colors = cloud_cuts.colors(cloud)
    codes = sorted(set(int(code) for code in cut.codes))
    check("each class in the colour QGIS gives it", set(shown) <= {colors.get(code, "#9678aa") for code in codes}
          and len(shown) > 1, (shown, {code: colors.get(code) for code in codes}))
    check("its handle is in the middle, and waits for nothing", card.handle.value() == cloud_cut.STEPS // 2
          and card.handle.isEnabled() and not card.note.isVisible() and not bar["filter"].isEnabled(),
          (card.handle.value(), card.note.text(), bar["filter"].isEnabled()))
    drawer = modules._margin._drawer
    check("its line is on the map", drawer is not None and drawer.cut_count() == 1,
          drawer.cut_count() if drawer is not None else None)

    def northing():
        return drawer._lines[-1].asGeometry().boundingBox().center().y() if drawer._lines else None
    check("where the strip is", abs(northing() - where.north) < 0.01, (northing(), where.north))
    shot("01_section.png")
    shot("01_section_map.png", canvas)

    # --- its handle -------------------------------------------------------------------------------------------------
    before = cut
    card.handle.setValue(20)
    check("the handle moves the strip at once", until(lambda: card.view._cut is not None and card.view._cut is not before
                                                      and not (card._shown or {}).get("reading"), 30), card._shown)
    card, cut = read(panel)
    where, given = strip(0.2)
    check("to the points of the place it is at", 0 < len(cut.along) == len(given), (len(cut.along), len(given)))
    check("the line on the map follows", abs(northing() - where.north) < 0.01 and drawer.cut_count() == 1,
          (northing(), where.north))
    settle(900)
    card, row = control(panel, "cloud_cut")
    check("where it is left is kept", row["at"] == 0.2 and card.handle.value() == 20, row)
    check("and is no change to apply", not bar["filter"].isEnabled() and cloud.subsetString() == "",
          (bar["filter"].isEnabled(), cloud.subsetString()))
    card.handle.setValue(50)
    settle(900)
    card, cut = read(panel)
    check("back in the middle, the section it left is found again", len(cut.along) == len(strip(0.5)[1]),
          len(cut.along))

    # --- with the classes of the panel ------------------------------------------------------------------------------
    modules.save_widget(panel, dict(kind="values", layer=cloud.id(), field="Classification"))
    settle(1500)
    card, cut = read(panel)
    where, given = strip(0.5)
    inside = {}
    for point in given:
        inside[int(point["Classification"])] = inside.get(int(point["Classification"]), 0) + 1
    code = max(inside, key=inside.get)
    require("the strip crosses more than one class", len(inside) > 1, inside)
    keep(panel, code)
    require("a class kept reads the section again", until(
        lambda: control(panel, "cloud_cut")[0].view._cut is not None
        and not control(panel, "cloud_cut")[0].view._cut.kept.all(), 30))
    card, cut = read(panel)
    check("a class kept in the panel leaves the others grey", int(cut.kept.sum()) == inside[code]
          and set(int(value) for value in cut.codes[cut.kept]) == {code}, (int(cut.kept.sum()), inside))
    shown = drawn(card)
    check("drawn so, before Filter", shown.get("", 0) > 0 and set(shown) == {"", colors.get(code, "#9678aa")}
          and cloud.subsetString() == "", (shown, cloud.subsetString()))
    check("every point is still there", len(cut.along) == len(given), (len(cut.along), len(given)))
    shot("02_one_class.png")
    press("filter")
    check("Filter filters the cloud", str(code) in cloud.subsetString(), cloud.subsetString())
    card, cut = read(panel)
    check("and the section still shows the others in grey", len(cut.along) == len(given)
          and int(cut.kept.sum()) == inside[code] and drawn(card).get("", 0) > 0,
          (len(cut.along), int(cut.kept.sum()), drawn(card)))
    shot("03_filtered.png")
    shot("03_filtered_map.png", canvas)
    press("unfilter")
    settle(600)
    keep(panel, code)  # the class is let go: none kept is all of them
    require("the class let go reads the section again", until(
        lambda: control(panel, "cloud_cut")[0].view._cut is not None
        and control(panel, "cloud_cut")[0].view._cut.kept.all() and not cloud.subsetString(), 30),
        (cloud.subsetString(), control(panel, "values")[1].get("chosen")))
    card, cut = read(panel)
    check("Unfilter and no class: none is grey", "" not in drawn(card) and bool(cut.kept.all()), drawn(card))

    # --- a filter the panel did not write ---------------------------------------------------------------------------
    cloud.setSubsetString(f"Classification = {code}")
    require("a filter written elsewhere reads the section again", until(
        lambda: control(panel, "cloud_cut")[0].view._cut is not None
        and not control(panel, "cloud_cut")[0].view._cut.kept.all(), 30))
    card, cut = read(panel)
    check("the points the map hides are grey too", int(cut.kept.sum()) == inside[code] and len(cut.along) == len(given),
          (int(cut.kept.sum()), len(cut.along)))
    cloud.setSubsetString("")
    until(lambda: control(panel, "cloud_cut")[0].view._cut is not None and control(panel, "cloud_cut")[0].view._cut.kept.all(), 30)

    # --- refused, in the words of the user --------------------------------------------------------------------------
    try:
        modules.save_widget(panel, dict(kind="cloud_cut", layer=vector.id()))
        check("a section of a vector layer is refused", False, "accepted")
    except WidgetError as exc:
        check("a section of a vector layer is refused", "point cloud" in str(exc) and "Traceback" not in str(exc), exc)
    try:
        modules.save_widget(panel, dict(kind="zone_values", layer=cloud.id()))
        check("the values of a zone of a cloud are refused", False, "accepted")
    except WidgetError as exc:
        check("the values of a zone of a cloud are refused, in the words of a cloud",
              "A point cloud takes a range, a list of values or a section" in str(exc), exc)

    # --- the form ---------------------------------------------------------------------------------------------------
    from filter_mate.ui.dialogs.module_editor import WidgetEditor
    form = WidgetEditor(project=project, default_layer=vector.id())
    form.show()
    settle(200)
    names = [form.entry.itemData(n) for n in range(form.entry.count())]  # the list shown, not the kinds it holds
    item = form.entry.model().item(names.index("cloud_cut"))
    check("the form greys the section for a vector layer", not item.isEnabled(), item.isEnabled())
    form.layer.setCurrentIndex(form.layer.findData(cloud.id()))
    settle(200)
    check("and offers it for a cloud", item.isEnabled(), item.isEnabled())
    form.entry.setCurrentIndex(names.index("cloud_cut"))
    form.entry.activated.emit(names.index("cloud_cut"))
    settle(200)
    check("it asks no attribute, and is ready", form.kind.currentData() == "cloud_cut" and not form.field.isVisible()
          and form.is_valid() and form.description()["field"] == "", (form.field.isVisible(), form.is_valid()))
    form.layer.setCurrentIndex(form.layer.findData(vector.id()))
    settle(200)
    check("back on a vector layer, another widget takes its place", form.kind.currentData() != "cloud_cut",
          form.kind.currentData())
    form.close()
    form.deleteLater()

    # --- two sections, in two panels --------------------------------------------------------------------------------
    second = modules.create("North", widget=dict(kind="cloud_cut", layer=cloud.id()))
    settle(1200)
    click(model.section_key(second))
    settle(800)
    other, _cut = read(second)
    other.handle.setValue(5)
    settle(900)
    other, north = read(second)
    check("a second section reads its own strip", len(north.along) == len(strip(0.05)[1])
          and control(second, "cloud_cut")[1]["at"] == 0.05, len(north.along))
    check("the map shows the line of the panel in view only", drawer.cut_count() == 1
          and abs(northing() - strip(0.05)[0].north) < 0.01, (drawer.cut_count(), northing(), strip(0.05)[0].north))
    click(key)
    settle(800)
    card, cut = read(panel)
    check("the first one is where it was", len(cut.along) == len(given) and control(panel, "cloud_cut")[1]["at"] == 0.5,
          len(cut.along))
    check("and its line is back on the map", drawer.cut_count() == 1 and abs(northing() - where.north) < 0.01,
          (drawer.cut_count(), northing(), where.north))
    modules.delete(second)
    settle(800)

    # --- saved and opened again -------------------------------------------------------------------------------------
    card.handle.setValue(80)
    settle(900)
    card, cut = read(panel)
    left = len(cut.along)
    path = str(WORK / "section.qgz")
    require("the project is saved", project.write(path))
    project.clear()
    settle(1500)
    require("and opened again", project.read(path))
    settle(3000)
    cloud = next(layer for layer in project.mapLayers().values() if layer.name() == "LiDAR")
    require("with its cloud", until(lambda: points(cloud, "Classification"), 60))
    click(key)
    settle(1500)
    card, cut = read(panel)
    row = control(panel, "cloud_cut")[1]
    check("opened again, the section is where it was left", row["at"] == 0.8 and card.handle.value() == 80
          and len(cut.along) == left == len(strip(0.8)[1]), (row["at"], len(cut.along), left))
    drawer = modules._margin._drawer
    check("with its line on the map", drawer is not None and drawer.cut_count() == 1,
          drawer.cut_count() if drawer is not None else None)
    shot("04_opened_again.png")

    # --- the margin of a duo that reads a cloud ---------------------------------------------------------------------
    lower = modules.create("Classes", widget=dict(kind="values", layer=cloud.id(), field="Classification"))
    upper = modules.create("Coupe", place="top", mate=lower, widget=dict(kind="cloud_cut", layer=cloud.id()))
    click(model.section_key(upper))
    canvas.setExtent(cloud.extent())
    canvas.refresh()
    until(lambda: not canvas.isDrawing(), 30)
    settle(1500)
    # The margin stands in the half of the duo that chooses (roles.margin): read where it stands
    margin = modules._margin
    tools = modules.tab(margin.holder(upper)).actions
    margin.refresh()
    check("the margin of a cloud: zoom, follow, the pipette, an object, the zone and the section", tools.tools() == (
        "zoom", "follow", "drop", "object", "zone", "cut"), tools.tools())
    check("each says the cloud", (tools.buttons["drop"].toolTip(), tools.buttons["cut"].toolTip()) == (
        "Pipette: LiDAR", "Move the section: LiDAR"), (tools.buttons["drop"].toolTip(), tools.buttons["cut"].toolTip()))
    read(upper)

    def click_map(x, y):
        place = canvas.getCoordinateTransform().transform(QgsPointXY(x, y))
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(round(place.x()), round(place.y())))
        settle(900)
    QTest.mouseClick(tools.buttons["cut"], Qt.MouseButton.LeftButton)
    settle(300)
    check("the tool of the section is on the map", margin._zones().is_on(True) and tools.buttons["cut"].isChecked(),
          canvas.mapTool())
    where, given = strip(0.3)
    click_map((where.west + where.east) / 2, where.north)
    moved, placed = control(upper, "cloud_cut")
    check("a click on the map: the section passes there", placed["at"] == 0.3 and moved.handle.value() == 30, placed)
    moved, cut = read(upper)
    check("it reads the points of this place", 0 < len(cut.along) == len(given), (len(cut.along), len(given)))
    drawer = margin._drawer
    check("and its line on the map follows", drawer.cut_count() == 1 and abs(northing() - where.north) < 0.01,
          (drawer.cut_count(), northing(), where.north))
    listed = control(lower, "values")[1]
    check("which chooses nothing: the list and the cloud are as they were", listed["chosen"] == listed["values"]
          and cloud.subsetString() == "", (listed["chosen"], cloud.subsetString()))
    box = cloud_cuts.box_of(cloud)
    click_map(box[2] + (box[2] - box[0]) / 50, where.north)
    check("a click beside the cloud leaves it there and says so", control(upper, "cloud_cut")[1]["at"] == 0.3
          and modules.tab(upper)._status.text() == "The click is beside LiDAR.", modules.tab(upper)._status.text())
    shot("05_section_moved.png")
    shot("05_section_moved_map.png", canvas)

    QTest.mouseClick(tools.buttons["drop"], Qt.MouseButton.LeftButton)
    settle(300)
    check("the pipette takes the tool, and the section lets its button go", margin._zones().is_on(True)
          and tools.buttons["drop"].isChecked() and not tools.buttons["cut"].isChecked(), canvas.mapTool())
    target = given[len(given) // 2]
    reach = 3 * canvas.mapUnitsPerPixel() + 1.0
    around = QgsRectangle(target["X"] - reach, target["Y"] - reach, target["X"] + reach, target["Y"] + reach)
    near = {int(point["Classification"]) for point in cloud.dataProvider().identify(
        0.0, QgsGeometry.fromRect(around), QgsDoubleRange(), 1000000)}
    click_map(target["X"], target["Y"])
    chosen = control(lower, "values")[1]["chosen"]
    check("a click on a point keeps its class alone", len(chosen) == 1 and chosen[0] in near
          and len(listed["values"]) > 1, (chosen, sorted(near), listed["values"]))
    check("it is a change to apply", bar["filter"].isEnabled() and cloud.subsetString() == "",
          (bar["filter"].isEnabled(), cloud.subsetString()))
    require("the section shows the class kept", until(
        lambda: control(upper, "cloud_cut")[0].view._cut is not None
        and not control(upper, "cloud_cut")[0].view._cut.kept.all(), 30))
    shot("06_pipette.png")
    click_map(target["X"], target["Y"])
    check("a second click lets it go: the list chooses nothing again", control(lower, "values")[1]["chosen"]
          == listed["values"], control(lower, "values")[1]["chosen"])
    QTest.mouseClick(tools.buttons["drop"], Qt.MouseButton.LeftButton)
    settle(300)
    check("put away, the map has another tool", not margin._zones().is_on(True)
          and not tools.buttons["drop"].isChecked(), canvas.mapTool())

    # --- the points of an object clicked ----------------------------------------------------------------------------
    import numpy as np
    from filter_mate.core.modules import map_zone
    every = cloud.dataProvider().identify(0.0, QgsGeometry.fromRect(cloud.extent()), QgsDoubleRange(), 1000000)
    spread = np.array([(point["X"], point["Y"], int(point["Classification"])) for point in every], "float64")
    roofs = spread[spread[:, 2] == 6][:, :2]
    require("the cloud has buildings", len(roofs) > 100, len(roofs))

    def building(*away, code=6):
        """A point of class ``code`` (a building) in the cell of 4 m that holds the most of them, among points of that
        class mostly (a click on a cloud filtered reads the class of most points around it: no tree beside it), 80 m
        at least from each of ``away``."""
        held = spread[spread[:, 2] == code][:, :2]
        cells = np.floor(held / 4.0).astype("int64")
        keys, counts = np.unique(cells, axis=0, return_counts=True)
        for index in np.argsort(-counts, kind="stable"):
            centre = (keys[index] + 0.5) * 4.0
            if any(np.hypot(*(centre - point)) < 80 for point in away):
                continue
            near = spread[np.hypot(spread[:, 0] - centre[0], spread[:, 1] - centre[1]) <= 8.0]
            if len(near) and np.mean(near[:, 2] == code) >= 0.8:
                return held[(cells == keys[index]).all(axis=1)][0]
        return None

    def boxes():
        return [map_zone.box_of(row["wkt"]) for item in store.read_modules(project) if item["id"] in (upper, lower)
                for row in item["rows"] if row["kind"] == "map_zone" and row["wkt"] and row["field"] == "XY"]

    def holds(box, point):
        return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]
    first, whole = building(), cloud_cuts.box_of(cloud)
    require("a building among points of its class", first is not None, len(roofs))
    second = building(first)
    outline = tools.buttons["object"]
    check("the margin chooses the points of an object", outline.isEnabled()
          and outline.toolTip() == "Choose the points of an object: LiDAR", outline.toolTip())
    QTest.mouseClick(outline, Qt.MouseButton.LeftButton)
    settle(300)
    check("its tool is on the map", margin._zones().is_on(True) and outline.isChecked()
          and not tools.buttons["drop"].isChecked(), canvas.mapTool())
    click_map(*first)
    found, status = boxes(), modules.tab(upper)._status.text()
    require("a building clicked: the box around its points is the zone of the duo", len(found) == 1
            and holds(found[0], first), (found, first, status))
    built = found[0]
    check("its box, not the cloud", 4 < (built[2] - built[0]) * (built[3] - built[1])
          < 0.25 * (whole[2] - whole[0]) * (whole[3] - whole[1]), (built, whole))
    roof = roofs[np.hypot(roofs[:, 0] - first[0], roofs[:, 1] - first[1]) <= 3.0]
    check("it holds the points of the roof around the click", len(roof) > 0 and all(holds(built, point)
                                                                                     for point in roof), (len(roof), built))
    check("and its class alone in the list: its points", control(lower, "values")[1]["chosen"] == [6],
          control(lower, "values")[1]["chosen"])
    check("a change to apply, the cloud as it was", status == "Changes to apply · click Filter"
          and bar["filter"].isEnabled() and cloud.subsetString() == "", (status, cloud.subsetString()))
    shot("06b_object.png")
    press("filter")
    left = cloud.dataProvider().identify(0.0, QgsGeometry.fromRect(cloud.extent()), QgsDoubleRange(), 1000000)
    check("Filter shows the points of the building, and no other", 0 < len(left) < len(every) and all(
        int(point["Classification"]) == 6 and holds(built, (point["X"], point["Y"])) for point in left),
        (len(left), len(every)))
    require("a second building far from the first", second is not None, first)
    click_map(*second)
    found = boxes()
    check("the cloud filtered, another building clicked is read all the same", len(found) == 1
          and holds(found[0], second) and not holds(found[0], first)
          and control(lower, "values")[1]["chosen"] == [6], (found, first, second, control(lower, "values")[1]["chosen"],
                                                             modules.tab(upper)._status.text()))
    # Filter again: each panel starts from the filter less its own conditions, what it keeps holds those of its
    # mate. A tree clicked then is read as the cloud was before the panels, not under the class of the building
    press("filter")
    left = cloud.dataProvider().identify(0.0, QgsGeometry.fromRect(cloud.extent()), QgsDoubleRange(), 1000000)
    check("Filter again shows the points of the second building", 0 < len(left) and all(
        int(point["Classification"]) == 6 and holds(found[0], (point["X"], point["Y"])) for point in left), len(left))
    check("filtered twice, the panels know the filter the cloud had before them",
          margin._before_panels(cloud, cloud.subsetString()) == "", (cloud.subsetString(),
                                                                     margin._before_panels(cloud, cloud.subsetString())))
    offered = control(lower, "values")[1]["values"]
    tree, grown = next(((spot, code) for code in (5, 4, 3) if code in offered for spot in (building(code=code),)
                       if spot is not None), (None, None))
    check("a tree among points of its class", tree is not None, offered)
    if tree is not None:
        click_map(*tree)
        status, chosen, again = modules.tab(upper)._status.text(), control(lower, "values")[1]["chosen"], boxes()
        check("and a tree clicked is read as the cloud was before them, not under the class of the building",
              status != "No classified point under the click" and (
                  chosen == [grown] and len(again) == 1 and holds(again[0], tree) or "too large" in status),
              (status, grown, chosen, again, tree))
    QTest.mouseClick(outline, Qt.MouseButton.LeftButton)
    settle(300)
    check("put away, the map has another tool", not margin._zones().is_on(True) and not outline.isChecked(),
          canvas.mapTool())
    press("unfilter")
    margin.clear_zone(upper)
    listed = control(lower, "values")[1]
    modules._row_changed(modules._generation, modules.tab(lower), dict(listed, chosen=listed["values"]))
    settle(800)
    require("no zone, the list chooses nothing, the cloud is whole again", not boxes()
            and control(lower, "values")[1]["chosen"] == listed["values"] and cloud.subsetString() == "",
            (boxes(), cloud.subsetString()))

    # --- the zone of a duo that reads a cloud -----------------------------------------------------------------------
    from filter_mate.ui.controllers.panel_criteria import PanelCriteria

    def spot(x, y):
        place = canvas.getCoordinateTransform().transform(QgsPointXY(x, y))
        return QPoint(round(place.x()), round(place.y()))

    def drag(*corners):
        """The mouse pressed on the map at the first corner, released at the last."""
        view, none = canvas.viewport(), Qt.KeyboardModifier.NoModifier
        QTest.mousePress(view, Qt.MouseButton.LeftButton, none, spot(*corners[0]))
        for corner in corners[1:]:
            QTest.mouseMove(view, spot(*corner))
            QTest.qWait(30)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, none, spot(*corners[-1]))
        settle(600)

    def zones():
        return [row for item in store.read_modules(project) if item["id"] in (upper, lower) for row in item["rows"]
                if row["kind"] == "map_zone" and row["wkt"]]

    def criteria():
        return [item.text for found in PanelCriteria(modules).every().values() for item in found]

    def span():
        """From where to where the line of the section goes on the map, west and east."""
        if not drawer._lines:
            return None
        ends = drawer._lines[-1].asGeometry().boundingBox()
        return ends.xMinimum(), ends.xMaximum()

    def sample():
        """Points of the cloud as its filter leaves it, from all over it."""
        return cloud.dataProvider().identify((box[2] - box[0]) / 100, QgsGeometry.fromRect(cloud.extent()),
                                             QgsDoubleRange(), 200000)
    button = tools.buttons["zone"]
    check("the margin draws a zone on the cloud", button.isEnabled() and button.toolTip() == "Draw a zone: LiDAR",
          button.toolTip())
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    settle(300)
    check("with the tool of FilterMate", margin._zones().is_on() and button.isChecked(), canvas.mapTool())
    wide, high = box[2] - box[0], box[3] - box[1]
    asked = (box[0] + 0.30 * wide, box[1] + 0.40 * high, box[0] + 0.65 * wide, box[1] + 0.75 * high)
    drag((asked[0], asked[3]), ((asked[0] + asked[2]) / 2, (asked[1] + asked[3]) / 2), (asked[2], asked[1]))
    require("the zone is a choice of the duo", len(zones()) == 1, zones())
    held = zones()[0]
    kept, grain = map_zone.box_of(held["wkt"]), 2 * canvas.mapUnitsPerPixel()
    check("the cloud keeps the box drawn", held["field"] == "XY" and held["layer_id"] == cloud.id()
          and all(abs(read - drawn) <= grain for read, drawn in zip(kept, asked)), (held, asked))
    flat = (kept[2] - kept[0]) * (kept[3] - kept[1])
    check("and its area", held["area"] is not None and abs(held["area"] - flat) < 0.02 * flat, (held["area"], flat))
    check("the criterion says its area", [text for text in criteria() if text.startswith("Zone")
                                          and ("m²" in text or " ha" in text)], criteria())
    check("its outline is on the map", len(margin._zones()._bands) == 1, margin._zones()._bands)
    check("the cloud is not filtered before Filter", cloud.subsetString() == "" and bar["filter"].isEnabled(),
          (cloud.subsetString(), bar["filter"].isEnabled()))

    def within(point):
        return kept[0] <= point["X"] <= kept[2] and kept[1] <= point["Y"] <= kept[3]
    everywhere = sample()
    require("the cloud has points in the zone and beside it", any(map(within, everywhere))
            and not all(map(within, everywhere)), len(everywhere))
    require("the section is read again across the zone", until(
        lambda: span() is not None and abs(span()[0] - kept[0]) < 0.01 and abs(span()[1] - kept[2]) < 0.01, 30),
        (span(), kept))
    placed = control(upper, "cloud_cut")[1]["at"]
    where = cloud_cut.line(kept, placed)
    given = cloud.dataProvider().identify(0.0, QgsGeometry.fromRect(QgsRectangle(
        where.west, where.north - 1.0, where.east, where.north + 1.0)), QgsDoubleRange(), 1000000)
    require("the section of the zone is read", until(
        lambda: abs(read(upper)[1].length - (kept[2] - kept[0])) < 0.01, 30), read(upper)[1].length)
    card, cut = read(upper)
    check("the section goes across the zone, at the same place of it", abs(northing() - where.north) < 0.01
          and 0 < len(cut.along) == len(given), (northing(), where.north, len(cut.along), len(given)))
    check("none of its points is grey", bool(cut.kept.all()) and "" not in drawn(card), drawn(card))
    shot("07_zone.png")
    shot("07_zone_map.png", canvas)
    QTest.mouseClick(tools.buttons["cut"], Qt.MouseButton.LeftButton)
    settle(300)
    click_map((kept[0] + kept[2]) / 2, (box[1] + kept[1]) / 2)  # in the cloud, south of the zone
    check("a click beside the zone takes the section as near as the zone lets it",
          control(upper, "cloud_cut")[1]["at"] == 1.0 and abs(northing() - kept[1]) < 0.01
          and not modules.tab(upper)._status.property("error"),
          (control(upper, "cloud_cut")[1]["at"], northing(), kept[1], modules.tab(upper)._status.text()))
    there = kept[1] + 0.7 * (kept[3] - kept[1])
    click_map((kept[0] + kept[2]) / 2, there)
    step = (kept[3] - kept[1]) / cloud_cut.STEPS  # a place of its handle
    check("a click in the zone: the section passes there", control(upper, "cloud_cut")[1]["at"] == 0.3
          and until(lambda: abs(northing() - there) <= step / 2 + 2 * canvas.mapUnitsPerPixel(), 10),
          (control(upper, "cloud_cut")[1]["at"], northing(), there))
    QTest.mouseClick(tools.buttons["cut"], Qt.MouseButton.LeftButton)
    settle(300)
    press("filter")
    subset = cloud.subsetString()

    def asks(part, text):
        """Whether ``text`` holds the condition ``part`` whole: « X >= 1 » is not in « X >= 1.5 »."""
        import re
        return re.search(re.escape(part) + r"(?![\d.])", text) is not None
    check("Filter asks the cloud the box of the zone", subset and all(
        asks(part, subset) for part in map_zone.box_condition(held["wkt"]).split(" AND ")), subset)
    left = sample()
    check("the cloud shows the points of the box, and no other", 0 < len(left) < len(everywhere)
          and all(map(within, left)), (len(left), len(everywhere)))
    canvas.refresh()
    until(lambda: not canvas.isDrawing(), 30)
    shot("08_zone_filtered.png")
    shot("08_zone_filtered_map.png", canvas)
    check("the zone is still the choice of the duo", [row["wkt"] for row in zones()] == [held["wkt"]]
          and len(margin._zones()._bands) == 1, zones())
    press("undo")
    check("Undo gives the cloud back whole", cloud.subsetString() == "" and len(sample()) == len(everywhere),
          (cloud.subsetString(), len(sample())))
    press("redo")
    check("Redo cuts it again", cloud.subsetString() == subset, cloud.subsetString())
    press("unfilter")
    settle(600)
    check("Unfilter too gives it back whole", cloud.subsetString() == "", cloud.subsetString())
    margin.clear_zone(upper)
    settle(900)
    check("cleared, the zone and its outline go", not zones() and not margin._zones()._bands
          and not [text for text in criteria() if text.startswith("Zone")], (zones(), criteria()))
    check("and the section goes across the whole cloud again", until(
        lambda: span() is not None and abs(span()[0] - box[0]) < 0.01 and abs(span()[1] - box[2]) < 0.01, 30),
        (span(), box))
    press("filter")
    check("Filter then asks the cloud nothing of X and Y", "X >=" not in cloud.subsetString()
          and len(sample()) == len(everywhere), cloud.subsetString())
    press("unfilter")
    settle(600)
    # a tool whose panel is out of view leaves the map at the first click, which does nothing
    QTest.mouseClick(tools.buttons["cut"], Qt.MouseButton.LeftButton)
    settle(300)
    click(key)  # the first panel of the bench takes the place of the duo
    settle(800)
    here = control(upper, "cloud_cut")[1]["at"]
    far = cloud_cut.line(box, 0.7)
    click_map((far.west + far.east) / 2, far.north)
    check("a click for a panel out of view moves nothing", control(upper, "cloud_cut")[1]["at"] == here,
          control(upper, "cloud_cut")[1]["at"])
    check("and its tool leaves the map", until(lambda: not margin._zones().holds_map(), 5) and margin._tool is None,
          (canvas.mapTool(), margin._tool))
    click(model.section_key(upper))
    settle(800)
    QTest.mouseClick(tools.buttons["cut"], Qt.MouseButton.LeftButton)
    settle(300)
    require("in view again, the tool is taken again", margin._zones().is_on(True) and margin._tool is not None,
            (canvas.mapTool(), margin._tool))
    modules.delete(upper)
    settle(500)
    check("a panel deleted leaves no tool of its own on the map", not margin._zones().holds_map()
          and margin._tool is None, (canvas.mapTool(), margin._tool))
    modules.delete(lower)
    settle(800)
    click(key)
    settle(1200)

    # --- the cloud goes ---------------------------------------------------------------------------------------------
    project.removeMapLayer(cloud.id())
    settle(1500)
    error = modules.tab(panel).row_error(row["id"])
    check("the cloud gone, its widget says so", error.isVisible() and "no longer" in error.text(), error.text())
    check("and its line leaves the map", modules._margin._drawer.cut_count() == 0, modules._margin._drawer.cut_count())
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
