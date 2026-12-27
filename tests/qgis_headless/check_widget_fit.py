"""What the agent is told of a widget it just made, on the layers of a real QGIS (27/12/2026, core/modules/widget_fit.py).

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_widget_fit.py

The real tools create_widget and set_widget, on memory layers and a GeoPackage: ``fit`` when another widget shows the
field better, silence when the widget suits it, nothing false of a filtered layer, and what the reading costs.
"""
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_widget_fit_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
os.environ["FILTERMATE_LOG_DIR"] = str(WORK / "logs")
ROOT = Path(os.environ.get("FM_REPO") or Path(__file__).resolve().parents[2])
(WORK / "filter_mate").symlink_to(ROOT, target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.dont_write_bytecode = True

from qgis.core import (Qgis, QgsApplication, QgsCoordinateTransformContext, QgsFeature, QgsProject,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)

RESULTS = []
FIELDS = ("type:string", "use:string", "name:string", "street:string", "population:integer", "levels:integer",
          "postcode:integer", "height:double")


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} widget fit: {label}" + (f" -- {detail}" if not condition else ""), flush=True)


def places(count, name):
    layer = QgsVectorLayer("Point?crs=EPSG:3857&" + "&".join(f"field={field}" for field in FIELDS), name, "memory")
    features = []
    for n in range(count):
        feature = QgsFeature(layer.fields())
        feature.setAttributes([f"type {n % 14}", f"use {n % 4}", f"Place {n}", f"street {n % 120}", 13 * n + 7, n % 5,
                               83000 + n % 30, n * 0.25])
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    return layer


def main():
    from filter_mate.adapters.agent.modules_tools import ModuleTools
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model
    from filter_mate.ui.controllers.modules_controller import ModulesController

    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    project = QgsProject.instance()
    memory = places(480, "Places")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", "shops"
    path = str(WORK / "shops.gpkg")
    QgsVectorFileWriter.writeAsVectorFormatV3(places(480, "source"), path, QgsCoordinateTransformContext(), options)
    shops = QgsVectorLayer(f"{path}|layername=shops", "Shops", "ogr")
    big = places(40000, "Big")
    assert shops.isValid() and project.addMapLayers([memory, shops, big])
    app.processEvents()
    panels = SimpleNamespace(save=store.write_modules, modules=store.read_modules, _flush_tabs=lambda: None,
                             _inline=SimpleNamespace(form=lambda _: None), _project=None, _stands_for=None)

    def save_widget(module_id, description, row_id="", worth=False, said=(), **_more):
        """The widget remade as the controller of the panels remakes it, without its dock."""
        modules, row = ModulesController._prepared_widget(panels, module_id, description, row_id, worth, said)
        store.write_modules(model.with_row(modules, module_id, row))
        return row

    panels.save_widget = save_widget
    tools = ModuleTools(SimpleNamespace(_fm_modules=panels), SimpleNamespace(name_of=lambda _: None))
    panel = tools.run("create_module", dict(title="Try", place="bottom"))["module"]["id"]

    def made(remove=True, layer="Places", **arguments):
        answer = tools.run("create_widget", dict(arguments, layer=layer, module=panel))
        if remove:
            tools.run("remove_widget", dict(widget_id=answer["widget"]["id"]))
        return answer.get("fit", "")

    for layer in ("Places", "Shops"):
        for label, arguments, words in (
                ("a pie of 14 values: bars", dict(kind="chart", field="type", shape="pie"), ("14 values", "shape bars")),
                ("bars of a number: a histogram", dict(kind="chart", field="population", shape="bars"), ("histogram",)),
                ("a histogram of five whole numbers: bars", dict(kind="chart", field="levels", shape="histogram"),
                 ("5 whole values", "shape bars")),
                ("a chart of names: a list to choose from", dict(kind="chart", field="name", shape="bars"),
                 ("names them", "pick")),
                ("a chart of 120 streets: a list to choose from", dict(kind="chart", field="street", shape="bars"),
                 ("120 values", "pick")),
                ("14 boxes to tick: a pick on Several", dict(kind="values", field="type"), ("multiple_selection",)),
                ("the sum of a postcode says nothing", dict(kind="stat", field="postcode", aggregate="sum"),
                 ("reads as a code",))):
            said = made(layer=layer, **arguments)
            check(f"{layer}, {label}", all(word in said for word in words), said)
        for label, arguments in (
                ("a pie of 4 values", dict(kind="chart", field="use", shape="pie")),
                ("bars of 14 values", dict(kind="chart", field="type", shape="bars")),
                ("a histogram of a number", dict(kind="chart", field="population", shape="histogram")),
                ("a range of a measure", dict(kind="range", field="height")),
                ("a list to choose a name", dict(kind="pick", field="name")),
                ("a count", dict(kind="stat", aggregate="count", title="Places"))):
            said = made(layer=layer, **arguments)
            check(f"{layer}, nothing is said of {label}", said == "", said)

    # Remade as told, the widget is told nothing more
    answer = tools.run("create_widget", dict(kind="chart", layer="Places", field="type", shape="pie", module=panel))
    again = tools.run("set_widget", dict(widget_id=answer["widget"]["id"], kind="chart", layer="Places", field="type",
                                         shape="bars"))
    check("remade in bars as told, nothing more is said", answer.get("fit") and "fit" not in again, again.get("fit"))
    there = answer["widget"]["id"]
    tools.run("set_widget", dict(widget_id=there, kind="chart", layer="Places", field="type", shape="pie"))
    remarks = tools.describe(dict(module_id=panel))["remarks"]
    check("the review of the panel says it of a pie that is there", any(
        text.startswith(f"{there}: ") and "14 values" in text and "Made as asked" not in text for text in remarks), remarks)
    tools.run("set_widget", dict(widget_id=there, kind="chart", layer="Places", field="type", shape="bars"))
    check("... and nothing of bars", not any("values" in text for text in tools.describe(dict(module_id=panel))["remarks"]))
    tools.run("remove_widget", dict(widget_id=there))

    # Ten features left by a filter make names of any field: nothing false is said of the whole layer
    whole = made(layer="Shops", kind="chart", field="name", shape="bars")
    shops.setSubsetString("\"population\" < 130")
    said = made(layer="Shops", kind="chart", field="type", shape="bars")
    check("a filter that leaves ten features makes no name of a category", "names them" in whole and said == "",
          f"{shops.featureCount()} left: {said}")
    shops.setSubsetString("")

    said = [made(remove=False, kind="stat", aggregate="count", title=f"Count {n}", layer=layer)
            for n, layer in enumerate(("Places", "Places", "Shops", "Big", "Places"))]
    check("the third layer counted in a panel is said, once",
          [bool(words) for words in said] == [False, False, False, True, False], said)

    start = time.monotonic()
    said = made(layer="Big", kind="chart", field="street", shape="pie")
    first = time.monotonic() - start
    start = time.monotonic()
    made(layer="Big", kind="chart", field="type", shape="pie")
    second = time.monotonic() - start
    start = time.monotonic()
    code = made(layer="Big", kind="stat", field="postcode", aggregate="mean")
    figure = time.monotonic() - start
    print(f"INFO a widget of 40,000 features: {first * 1000:.0f} ms, the next one {second * 1000:.0f} ms, a figure "
          f"{figure * 1000:.0f} ms", flush=True)
    check("a figure of a code is told by its name", "reads as a code" in code, code)
    check("a layer of 40,000 features is told in less than 3 s", bool(said) and first < 3, f"{first:.1f} s, {said}")


app = QgsApplication([], True)
app.initQgis()
try:
    main()
except Exception:
    traceback.print_exc()
    RESULTS.append(False)
print(f"{sum(RESULTS)} passed, {len(RESULTS) - sum(RESULTS)} failed", flush=True)
sys.stdout.flush()
os._exit(0 if RESULTS and all(RESULTS) else 1)
