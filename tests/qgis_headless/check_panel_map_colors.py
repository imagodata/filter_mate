"""The colours of the map in the charts and lists of a panel, and panels that apply by themselves, in the complete
plugin run by QGIS with --code (2026-12-14).

Same harness as check_dashboard_panel_gui.py: a disposable --profiles-path, --profile and --noplugins;
FM_LAYOUT_GUI_WORK and FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to
FM_LAYOUT_GUI_WORK/results.json.

    docker run --rm --init -m 3g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_panel_map_colors.py; cat /tmp/work/checks.log"

What it holds, on a GeoPackage layer of places (a type, a number):

- adapters/modules/symbology.py, renderer by renderer: a single symbol gives its colour to every value; categories on
  the field give theirs without a feature read, a category hidden in the legend none, the category of the other
  values its own, the last of two categories of one value, a date as a widget holds it; rules give the colour of
  the rule drawn above for most features of a value, ELSE only to the values no rule keeps, whatever its place; a
  rule unticked in the legend draws nothing, nor the rules under it, and keeps its features from ELSE, a rule
  without a symbol does not; a class unticked is not drawn either when the features are asked; a value drawn half
  one colour half another has none; graduated classes colour the classes of a histogram of the same field; a symbol
  whose fill is transparent or absent gives its stroke, a line without a pen nothing; clusters give the colours of
  the renderer they draw; a heatmap none;
- through the dock: the pie, the bars and the list of a panel hold these colours; they follow a renderer set on the
  layer and a category unticked in the legend, without a filter and without a pass; a value a filter hides keeps its
  dot when the features had to be asked, one never seen takes it when the filter shows it, and a colour read under
  a filter is read again once the layer shows all its features;
- a panel made in the dock, and one made by create_module of the agent, wait for Filter; ``auto`` true makes a tick
  filter the layer at once, the count follows, and the summary given to the model says which.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback
from types import SimpleNamespace

from qgis.core import (
    Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsFeature, QgsFillSymbol, QgsGeometry,
    QgsGraduatedSymbolRenderer, QgsHeatmapRenderer, QgsLineSymbol, QgsMarkerSymbol, QgsPointClusterRenderer,
    QgsPointXY, QgsProject, QgsRendererCategory, QgsRendererRange, QgsRuleBasedRenderer, QgsSimpleLineSymbolLayer,
    QgsSingleSymbolRenderer, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QDate, QEvent, QSettings, Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(60, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
START = time.monotonic()
TYPES = ("cafe", "bar", "museum", "atm")  # 24, 12, 8, 4 features
COUNTS = (24, 12, 8, 4)
ORANGE, TEAL, PURPLE, GREEN, GREY, RED = "#d9783e", "#2a9d9f", "#8a6fb8", "#4caf6e", "#cfcfcf", "#c0392b"


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the colours of the map in the panels, panels that apply alone",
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


def marker(color, **more):
    return QgsMarkerSymbol.createSimple(dict(color=color, name="circle", size="3", **more))


def badge(color):
    """A coloured disc under a white pictogram, as a tourist map draws its places."""
    symbol = marker(color)
    white = marker("#ffffff")  # kept while its layer is copied: the layer belongs to it
    top = white.symbolLayer(0).clone()
    top.setSize(1.5)
    symbol.appendSymbolLayer(top)
    return symbol


def categorized(colors, attribute="type", other=None):
    categories = [QgsRendererCategory(value, badge(color), value) for value, color in colors.items()]
    if other:
        categories.append(QgsRendererCategory("", marker(other), "others"))
    return QgsCategorizedSymbolRenderer(attribute, categories)


def one_rule(label, text, color, active=True, under=()):
    """A rule (``color`` None: without a symbol; ``text`` "ELSE"), with the rules ``under`` it."""
    rule = QgsRuleBasedRenderer.Rule(badge(color) if color else None, 0, 0, "" if text == "ELSE" else text, label)
    if text == "ELSE":
        rule.setIsElse(True)
    rule.setActive(active)
    for child in under:
        rule.appendChild(child)
    return rule


def rules(entries):
    """``entries``: (label, filter or "ELSE", colour) or rules of ``one_rule``, in the order of the legend."""
    root = QgsRuleBasedRenderer.Rule(None)
    for entry in entries:
        root.appendChild(one_rule(*entry) if isinstance(entry, tuple) else entry)
    return QgsRuleBasedRenderer(root)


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
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.agent.modules_tools import ModuleTools
    from filter_mate.adapters.modules import runner, store, symbology
    from filter_mate.core.modules import model

    def done():
        return modules._feedback is None and not runner.pass_running() and idle()

    values = list(TYPES)

    # --- the renderers, read ---------------------------------------------------------------------------------------
    layer.setRenderer(QgsSingleSymbolRenderer(badge(ORANGE)))
    check("a single symbol: its colour, of its first layer that draws, for every value",
          symbology.value_colors(layer, "type", values) == ({value: ORANGE for value in values}, True)
          and symbology.layer_color(layer) == ORANGE, symbology.value_colors(layer, "type", values))
    check("and for the classes of a histogram", symbology.bin_colors(layer, "stars", [(1, 10), (10, 48)])
          == [ORANGE, ORANGE])
    hollow = marker("0,0,0,0", outline_color=RED, outline_width="0.6")
    check("a symbol with a transparent fill gives its stroke", symbology.symbol_color(hollow) == RED,
          symbology.symbol_color(hollow))
    outline = QgsFillSymbol.createSimple({"color": RED, "style": "no", "outline_color": TEAL, "outline_width": "0.6"})
    check("a polygon drawn as an outline only gives its stroke, not the fill the map does not show",
          symbology.symbol_color(outline) == TEAL, symbology.symbol_color(outline))
    check("a line without a pen, a fill without brush nor pen: nothing",
          symbology.symbol_color(QgsLineSymbol.createSimple({"line_color": RED, "line_style": "no"})) is None
          and symbology.symbol_color(QgsFillSymbol.createSimple(
              {"color": RED, "style": "no", "outline_color": TEAL, "outline_style": "no"})) is None)
    # A white fill ringed in a colour is seen in the colour of the ring (asked on 21/12/2026: a layer drawn by status
    # with white symbols and a dashed outline of the colour of the status gave white bars)

    def ringed(fill, ring, **more):
        return marker(fill, outline_color=ring, outline_style="dash", outline_width="0.4", **more)
    check("a white fill ringed in a colour gives the ring", symbology.symbol_color(ringed("255,255,255", "251,106,74"))
          == "#fb6a4a", symbology.symbol_color(ringed("255,255,255", "251,106,74")))
    # A grey ring is a code as a colour is (review of 21/12/2026: his status « to do » is a grey dashed ring); the
    # ink of an outline, black or the dark grey QGIS gives by default, is none
    check("a white fill ringed in grey gives the grey", symbology.symbol_color(ringed("255,255,255", "158,158,158"))
          == "#9e9e9e", symbology.symbol_color(ringed("255,255,255", "158,158,158")))
    check("a white fill ringed in black keeps white", symbology.symbol_color(ringed("255,255,255", "0,0,0")) == "#ffffff",
          symbology.symbol_color(ringed("255,255,255", "0,0,0")))
    check("a white fill with the outline QGIS gives by default keeps white",
          symbology.symbol_color(marker("255,255,255")) == "#ffffff", symbology.symbol_color(marker("255,255,255")))
    check("a pale fill that is a colour keeps itself, whatever its ring",
          symbology.symbol_color(ringed("#ffe0e0", "251,106,74")) == "#ffe0e0",
          symbology.symbol_color(ringed("#ffe0e0", "251,106,74")))
    check("a white fill whose ring is not drawn keeps white",
          symbology.symbol_color(marker("255,255,255", outline_color="251,106,74", outline_style="no")) == "#ffffff",
          symbology.symbol_color(marker("255,255,255", outline_color="251,106,74", outline_style="no")))
    check("a white polygon ringed in a colour gives the ring", symbology.symbol_color(QgsFillSymbol.createSimple(
        {"color": "255,255,255", "outline_color": "251,106,74", "outline_width": "0.4"})) == "#fb6a4a")
    # The ring may be another layer of the symbol: a polygon outlined by a line layer, a line over its white halo
    outlined = QgsFillSymbol.createSimple({"color": "255,255,255", "outline_style": "no"})
    outlined.appendSymbolLayer(QgsSimpleLineSymbolLayer(QColor(251, 106, 74), 0.6))
    check("a white polygon outlined by a line layer of a colour gives that colour",
          symbology.symbol_color(outlined) == "#fb6a4a", symbology.symbol_color(outlined))
    inked = QgsFillSymbol.createSimple({"color": "255,255,255", "outline_style": "no"})
    inked.appendSymbolLayer(QgsSimpleLineSymbolLayer(QColor(35, 35, 35), 0.26))
    check("outlined in ink by a line layer, it keeps white", symbology.symbol_color(inked) == "#ffffff",
          symbology.symbol_color(inked))
    haloed = QgsLineSymbol.createSimple({"line_color": "255,255,255,200", "line_width": "2.6"})
    haloed.appendSymbolLayer(QgsSimpleLineSymbolLayer(QColor(211, 47, 47), 1.6))
    check("a line of a colour over its white halo gives the colour", symbology.symbol_color(haloed) == "#d32f2f",
          symbology.symbol_color(haloed))
    dotted = marker("255,255,255")
    blue = marker("31,120,180")  # kept: a layer read from a symbol that is gone is a dangling pointer
    dot = blue.symbolLayer(0).clone()
    dot.setSize(1)
    dotted.appendSymbolLayer(dot)
    check("a white disc outlined in ink with a dot of a colour gives the dot", symbology.symbol_color(dotted) == "#1f78b4",
          symbology.symbol_color(dotted))
    status = QgsRuleBasedRenderer.Rule(None)
    for label, text, ring in (("Cafés", "\"type\" = 'cafe'", "251,106,74"), ("Bars", "\"type\" = 'bar'", "42,157,159")):
        status.appendChild(QgsRuleBasedRenderer.Rule(ringed("255,255,255", ring), 0, 0, text, label))
    other = QgsRuleBasedRenderer.Rule(ringed("255,255,255", "158,158,158"), 0, 0, "", "others")
    other.setIsElse(True)
    status.appendChild(other)
    layer.setRenderer(QgsRuleBasedRenderer(status))
    read = symbology.value_colors(layer, "type", values)
    check("rules that draw white symbols ringed in two colours and a grey: each value takes the colour of its ring",
          read == ({"cafe": "#fb6a4a", "bar": "#2a9d9f", "museum": "#9e9e9e", "atm": "#9e9e9e"}, False), read)
    # describe_layer says the field such a style is drawn by: what its rules read, the most read first
    from filter_mate.adapters.public_api import introspection
    said = introspection.describe_layer(layer.id())["style"]
    check("describe_layer names the field the rules are drawn by, and no field of its own",
          said.get("fields") == ["type"] and "field" not in said, said)
    nested = QgsRuleBasedRenderer.Rule(None)
    for label, text in (("Old", '"old" = 1'), ("New", '"old" = 0')):
        group = QgsRuleBasedRenderer.Rule(None, 0, 0, text, label)
        for kind, ring in (("cafe", "251,106,74"), ("bar", "42,157,159"), ("museum", "158,158,158")):
            group.appendChild(QgsRuleBasedRenderer.Rule(ringed("255,255,255", ring), 0, 0, f"\"type\" = '{kind}'", kind))
        nested.appendChild(group)
    layer.setRenderer(QgsRuleBasedRenderer(nested))
    said = introspection.describe_layer(layer.id())["style"]
    check("rules within rules: the field read by more rules comes first", said.get("fields") == ["type", "old"], said)
    layer.setRenderer(QgsRuleBasedRenderer(status))

    renderer = categorized({"cafe": ORANGE, "bar": TEAL, "museum": PURPLE}, other=GREY)
    layer.setRenderer(renderer)
    read = symbology.value_colors(layer, "type", values + [None])
    check("categories on the field: theirs, the others and NULL the category of the other values, nothing asked",
          read == ({"cafe": ORANGE, "bar": TEAL, "museum": PURPLE, "atm": GREY, None: GREY}, True), read)
    check("the class attribute quoted or in another case is the same field",
          symbology._names(layer, '"Type"', "type") and symbology._names(layer, "type", "TYPE")
          and not symbology._names(layer, "typ", "type"))
    twins = QgsVectorLayer("Point?crs=EPSG:2154&field=Type:string&field=type:string&field=day:date", "twins", "memory")
    check("unless the layer has both spellings as two fields", not symbology._names(twins, "Type", "type")
          and symbology._names(twins, '"type"', "type"))
    for number, day in enumerate((QDate(2020, 1, 2), QDate(2020, 1, 2), QDate(2021, 6, 30))):
        item = QgsFeature(twins.fields())
        item.setAttributes(["a", "b", day])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000)))
        twins.dataProvider().addFeatures([item])
    twins.setRenderer(QgsCategorizedSymbolRenderer("day", [
        QgsRendererCategory(QDate(2020, 1, 2), marker(ORANGE), "a"),
        QgsRendererCategory(QDate(2021, 6, 30), marker(TEAL), "b"), QgsRendererCategory("", marker(GREY), "others")]))
    read = symbology.value_colors(twins, "day", ["2020-01-02", "2021-06-30", "1999-01-01"])
    check("categories of dates: a date is found as a widget holds it, its ISO text",
          read == ({"2020-01-02": ORANGE, "2021-06-30": TEAL, "1999-01-01": GREY}, True), read)
    layer.setRenderer(QgsCategorizedSymbolRenderer("type", [
        QgsRendererCategory("cafe", marker(ORANGE), "first"), QgsRendererCategory("cafe", marker(RED), "again")]))
    read = symbology.value_colors(layer, "type", ["cafe"])
    check("of two categories of one value, the last, as QGIS draws", read == ({"cafe": RED}, True), read)
    layer.setRenderer(categorized({"cafe": ORANGE, "bar": TEAL}))
    read = symbology.value_colors(layer, "type", values)
    check("without a category of the other values, a value of none has no colour",
          read == ({"cafe": ORANGE, "bar": TEAL, "museum": None, "atm": None}, True), read)
    hidden = categorized({"cafe": ORANGE, "bar": TEAL})
    hidden.updateCategoryRenderState(1, False)
    layer.setRenderer(hidden)
    read = symbology.value_colors(layer, "type", values)
    check("a category hidden in the legend has no colour", read[0]["bar"] is None and read[0]["cafe"] == ORANGE, read)
    layer.setRenderer(categorized({"0": ORANGE, "1": TEAL}, attribute="old"))
    read = symbology.value_colors(layer, "old", [0, 1])
    check("numbers are found as the renderer looks them up", read == ({0: ORANGE, 1: TEAL}, True), read)
    read = symbology.value_colors(layer, "type", values)
    check("categories on another field: a value drawn half and half has no colour",
          read == ({value: None for value in values}, False), read)

    layer.setRenderer(rules([("others", "ELSE", GREY), ("Cafés", "\"type\" = 'cafe'", ORANGE),
                             ("Bars", "\"type\" = 'bar' AND \"id\" > 0", TEAL),
                             ("Museums", "\"type\" = 'museum'", PURPLE)]))
    read = symbology.value_colors(layer, "type", values + ["zoo"])
    check("rules: the colour of the rule of each value, ELSE for the value no rule keeps, though it comes first; "
          "a value without a feature is left out",
          read == ({"cafe": ORANGE, "bar": TEAL, "museum": PURPLE, "atm": GREY}, False), read)
    layer.setRenderer(rules([("Cafés", "\"type\" = 'cafe'", ORANGE),
                             ("Old cafés", "\"type\" = 'cafe' AND \"old\" = 1 AND \"id\" > 4", RED),
                             ("Bars", "\"type\" = 'bar'", TEAL)]))
    read = symbology.value_colors(layer, "type", values)
    check("a value kept by two rules takes the colour of most of its features (10 red above, 14 orange); without "
          "ELSE the others have none",
          read[0].get("cafe") == ORANGE and read[0].get("bar") == TEAL and read[0].get("museum") is None
          and "museum" in read[0], read)
    layer.setRenderer(rules([("Cafés", "\"type\" = 'cafe'", ORANGE), ("Every place", "\"id\" > 0", RED)]))
    read = symbology.value_colors(layer, "type", ["cafe", "bar"])
    check("of two rules that keep a feature, the one drawn above", read == ({"cafe": RED, "bar": RED}, False), read)
    layer.setRenderer(rules([one_rule("Cafés", "\"type\" = 'cafe'", ORANGE, active=False),
                             ("others", "ELSE", GREY)]))
    read = symbology.value_colors(layer, "type", ["cafe", "bar"])
    check("a rule unticked in the legend draws nothing, and its features are not those of ELSE",
          read == ({"cafe": None, "bar": GREY}, False), read)
    layer.setRenderer(rules([
        one_rule("Drinks", "\"type\" IN ('cafe', 'bar')", ORANGE, active=False,
                 under=[one_rule("Cafés", "\"type\" = 'cafe'", TEAL)]), ("others", "ELSE", GREY)]))
    read = symbology.value_colors(layer, "type", ["cafe", "bar", "museum"])
    check("nor do the rules under it", read == ({"cafe": None, "bar": None, "museum": GREY}, False), read)
    layer.setRenderer(rules([one_rule("Cafés", "\"type\" = 'cafe'", None), ("others", "ELSE", GREY)]))
    read = symbology.value_colors(layer, "type", ["cafe", "bar"])
    check("a rule without a symbol nor a rule that draws leaves its features to ELSE",
          read == ({"cafe": GREY, "bar": GREY}, False), read)
    layer.setRenderer(rules([
        one_rule("Drinks", "\"type\" IN ('cafe', 'bar')", ORANGE,
                 under=[one_rule("Cafés", "\"type\" = 'cafe'", TEAL, active=False),
                        one_rule("others", "ELSE", PURPLE)])]))
    read = symbology.value_colors(layer, "type", ["cafe", "bar"])
    check("under a rule: its own symbol where its rule is unticked, its ELSE above it elsewhere",
          read == ({"cafe": ORANGE, "bar": PURPLE}, False), read)
    unticked = QgsCategorizedSymbolRenderer("upper(\"type\")", [
        QgsRendererCategory("CAFE", marker(ORANGE), "cafés"), QgsRendererCategory("BAR", marker(TEAL), "bars")])
    unticked.updateCategoryRenderState(0, False)
    layer.setRenderer(unticked)
    read = symbology.value_colors(layer, "type", ["cafe", "bar"])
    check("categories on an expression, the features asked: a category unticked is not drawn",
          read == ({"cafe": None, "bar": TEAL}, False), read)
    scaled = rules([("Cafés", "\"type\" = 'cafe'", ORANGE)])
    scaled.rootRule().children()[0].setMinimumScale(5000)
    scaled.rootRule().children()[0].setMaximumScale(1000)
    layer.setRenderer(scaled)
    read = symbology.value_colors(layer, "type", ["cafe"])
    check("a rule shown between two scales gives its colour at any zoom", read == ({"cafe": ORANGE}, False), read)

    ranges = [QgsRendererRange(1, 16, marker(GREEN), "low"), QgsRendererRange(16, 32, marker(ORANGE), "mid"),
              QgsRendererRange(32, 48, marker(RED), "high")]
    layer.setRenderer(QgsGraduatedSymbolRenderer("stars", ranges))
    check("graduated classes colour the classes of a histogram of the same field",
          symbology.bin_colors(layer, "stars", [(1, 10), (17, 30), (40, 48), (60, 70)]) == [GREEN, ORANGE, RED, None],
          symbology.bin_colors(layer, "stars", [(1, 10), (17, 30), (40, 48), (60, 70)]))
    check("and nothing of another field", symbology.bin_colors(layer, "id", [(1, 10)]) == [None])
    read = symbology.value_colors(layer, "type", values)
    check("graduated on a number: each type has the colour most of its features are drawn with",
          read[0].get("cafe") == GREEN and read[0].get("atm") == RED, read)
    low_hidden = QgsGraduatedSymbolRenderer("stars", [QgsRendererRange(1, 16, marker(GREEN), "low"),
                                                       QgsRendererRange(16, 48, marker(RED), "high")])
    low_hidden.updateRangeRenderState(0, False)
    layer.setRenderer(low_hidden)
    read = symbology.value_colors(layer, "type", values)
    check("a class unticked is not drawn: most cafés have no colour then", read[0].get("cafe") is None
          and read[0].get("atm") == RED, read)

    cluster = QgsPointClusterRenderer()
    cluster.setEmbeddedRenderer(categorized({"cafe": ORANGE, "bar": TEAL}))
    layer.setRenderer(cluster)
    read = symbology.value_colors(layer, "type", ["cafe", "bar"])
    check("clusters give the colours of the renderer they draw", read == ({"cafe": ORANGE, "bar": TEAL}, True), read)
    layer.setRenderer(QgsHeatmapRenderer())
    check("a heatmap gives none", symbology.value_colors(layer, "type", values) == ({}, True)
          and symbology.bin_colors(layer, "stars", [(1, 10)]) == [None])

    # --- through the dock ------------------------------------------------------------------------------------------
    layer.setRenderer(categorized({"cafe": ORANGE, "bar": TEAL, "museum": PURPLE}, other=GREY))
    pid = modules.create("Places", widget=dict(kind="stat", layer=layer.id(), aggregate="count"))
    panel = next(tab for tab in store.read_modules(project) if tab["id"] == pid)
    check("a panel made in the dock waits for Filter", "auto" not in panel, panel)
    modules.set_direct(True)  # « Filter directly » of the dock: the panel filters at each choice
    for widget in (dict(kind="values", layer=layer.id(), field="type", title="Types"),
                   dict(kind="chart", layer=layer.id(), field="type", shape="pie", title="Pie"),
                   dict(kind="chart", layer=layer.id(), field="type", shape="bars", title="Bars"),
                   dict(kind="chart", layer=layer.id(), field="stars", shape="histogram", title="Stars")):
        modules.save_widget(pid, widget)
    sections.open_section(model.section_key(pid))
    modules.section_opened(model.section_key(pid))
    settle(2500)
    tab = modules.tab(pid)
    rows = {row["title"] or row["kind"]: row["id"] for row in tab.widgets()}
    count, listed, pie, bars, stars = (tab.control(rows[name]) for name in ("stat", "Types", "Pie", "Bars", "Stars"))
    expected = [ORANGE, TEAL, PURPLE, GREY]  # cafe, bar, museum, atm: the bars by count

    def dots():
        return [(listed.values.item(index).data(Qt.ItemDataRole.UserRole),
                 getattr(listed, "_dots", [None] * 4)[index]) for index in range(listed.values.count())]

    check("the pie and the bars hold the colours of the map, in the order of their bars",
          until(lambda: pie.chart.colors == expected, 10) and bars.chart.colors == expected
          and [bar["value"] for bar in pie.chart.bars] == list(TYPES), (pie.chart.colors, pie.chart.bars))
    check("and draw them", [color.name() for color in pie.chart.bar_colors()] == expected
          and [color.name() for color in bars.chart.bar_colors()] == expected)
    check("the list has a dot per value, in the order of its values",
          dict(dots()) == {"cafe": ORANGE, "bar": TEAL, "museum": PURPLE, "atm": GREY}, dots())
    check("a histogram of a field the map does not class keeps the colour of the chart", stars.chart.colors is None,
          stars.chart.colors)
    before = (layer.subsetString(), store.read_modules(project))
    layer.setRenderer(categorized({"cafe": RED, "bar": TEAL, "museum": PURPLE}, other=GREY))
    check("a renderer set on the layer: the pie, the bars and the list follow",
          until(lambda: pie.chart.colors == [RED, TEAL, PURPLE, GREY], 10)
          and bars.chart.colors == [RED, TEAL, PURPLE, GREY] and dict(dots())["cafe"] == RED,
          (pie.chart.colors, dots()))
    check("without a filter nor a change of the panel", (layer.subsetString(), store.read_modules(project)) == before)
    key = next(item.ruleKey() for item in layer.renderer().legendSymbolItems() if item.label() == "bar")
    layer.renderer().checkLegendSymbolItem(key, False)  # « bar » unticked in the legend, as the layer tree does it
    layer.emitStyleChanged()
    check("the fixture: the category is hidden", not layer.renderer().legendSymbolItemChecked(key), key)
    check("a category unticked in the legend loses its colour in the panel",
          until(lambda: pie.chart.colors == [RED, None, PURPLE, GREY], 10), pie.chart.colors)
    layer.setRenderer(QgsGraduatedSymbolRenderer("stars", ranges))
    check("graduated on the field of the histogram: its classes take the colours of theirs",
          until(lambda: stars.chart.colors is not None, 10) and stars.chart.colors[0] == GREEN
          and stars.chart.colors[-1] == RED, stars.chart.colors)
    layer.setRenderer(QgsSingleSymbolRenderer(badge(TEAL)))
    check("a single symbol: the bars in its colour, the pie in shades of it",
          until(lambda: bars.chart.colors == [TEAL] * 4, 10)
          and [color.name() for color in bars.chart.bar_colors()] == [TEAL] * 4
          and pie.chart.bar_colors()[0].name() == TEAL
          and len({color.name() for color in pie.chart.bar_colors()}) == 4,
          [color.name() for color in pie.chart.bar_colors()])

    # --- the panel applies by itself: a tick filters, the count and the charts follow ------------------------------
    layer.setRenderer(rules([("Cafés", "\"type\" = 'cafe'", ORANGE), ("Bars", "\"type\" = 'bar'", TEAL),
                             ("Museums", "\"type\" = 'museum'", PURPLE), ("others", "ELSE", GREY)]))
    check("rules: every value of the list has its dot", until(
        lambda: dict(dots()) == {"cafe": ORANGE, "bar": TEAL, "museum": PURPLE, "atm": GREY}, 10), dots())
    check("the count reads the whole layer", until(lambda: count.value.text() == "48", 10), count.value.text())
    for index in range(listed.values.count()):
        item = listed.values.item(index)
        if item.data(Qt.ItemDataRole.UserRole) in ("museum", "atm"):
            item.setCheckState(Qt.CheckState.Unchecked)
    listed.flush()
    check("two values unticked filter the layer without Filter",
          until(lambda: "cafe" in layer.subsetString() and done(), 20), layer.subsetString())
    check("the count follows", until(lambda: count.value.text() == "36 of 48", 10), count.value.text())
    check("the pie follows, in the colours of the map", until(
        lambda: [(bar["value"], bar["count"]) for bar in pie.chart.bars] == [
            ("cafe", 24), ("bar", 12), ("museum", 0), ("atm", 0)] and pie.chart.colors[:2] == [ORANGE, TEAL], 10),
        (pie.chart.bars, pie.chart.colors))
    check("the values the filter hides keep their dot",
          dict(dots()) == {"cafe": ORANGE, "bar": TEAL, "museum": PURPLE, "atm": GREY}, dots())
    # Symbols set while the filter hides two values: their colour was never seen.
    layer.setRenderer(rules([("Cafés", "\"type\" = 'cafe'", RED), ("Bars", "\"type\" = 'bar'", TEAL),
                             ("Museums", "\"type\" = 'museum'", PURPLE), ("others", "ELSE", GREY)]))
    check("symbols set under a filter: the values it hides have no dot yet",
          until(lambda: dict(dots()) == {"cafe": RED, "bar": TEAL, "museum": None, "atm": None}, 10), dots())
    check("the panel says it applied", "Applies automatically" in tab._status.text()
          and "Filter applied" in tab._status.text(), tab._status.text())
    modules.run(pid, "unfilter")
    until(done, 20)
    settle(500)
    check("Unfilter gives the layer back", layer.subsetString() == "", layer.subsetString())
    check("and they take their dot once the filter shows them",
          until(lambda: dict(dots()) == {"cafe": RED, "bar": TEAL, "museum": PURPLE, "atm": GREY}, 10), dots())
    # A colour read under a filter is that of the features the filter left: read again without it.
    layer.setSubsetString('"old" = 1')
    layer.setRenderer(rules([("Cafés", "\"type\" = 'cafe'", ORANGE),
                             ("Old cafés", "\"type\" = 'cafe' AND \"old\" = 1 AND \"id\" > 4", RED),
                             ("others", "ELSE", GREY)]))
    check("under a filter that keeps the old places, most cafés shown are red",
          until(lambda: dict(dots()).get("cafe") == RED, 10), dots())
    layer.setSubsetString("")
    check("the filter gone, the dot is the colour of most cafés of the layer",
          until(lambda: dict(dots()).get("cafe") == ORANGE, 10), dots())

    # --- the panels of the agent ------------------------------------------------------------------------------------
    until(done, 30)
    modules.set_direct(False)  # « auto » of the agent is « Filter directly » of the dock, for every panel
    tools = ModuleTools(dock, SimpleNamespace(name_of=lambda _key: None))
    answer = tools.run("create_module", {"title": "By the agent"})
    made = next(tab for tab in store.read_modules(project) if tab["id"] == answer["module"]["id"])
    check("a panel made by create_module waits for Filter, and the model is told",
          "auto" not in made and answer["module"]["auto"] is False, (made, answer["module"]))
    check("without place nor duo it is above FILTERING, and the model is told how to make it alone",
          (made["place"], made.get("duo")) == ("top", "filtering") and "give place" in answer.get("note", ""),
          (made, answer.get("note")))
    answer = tools.run("create_module", {"title": "At once", "auto": True})
    made = next(tab for tab in store.read_modules(project) if tab["id"] == answer["module"]["id"])
    check("auto true is kept, and told", made.get("auto") is True and answer["module"]["auto"] is True
          and modules.direct()[1] is True, made)
    answer = tools.run("set_module", {"module_id": made["id"], "auto": False})
    check("set_module turns it off", answer["module"]["auto"] is False and "auto" not in next(
        tab for tab in store.read_modules(project) if tab["id"] == made["id"]), answer["module"])
    check("no exception", not ERRORS, ERRORS[:1])


try:
    main()
except Exception:  # noqa: BLE001
    ERRORS.append(traceback.format_exc())
    check("the bench ran to its end", False, ERRORS[-1])
finally:
    save_report()
    os._exit(0)
