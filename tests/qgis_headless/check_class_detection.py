"""Real QGIS: the objects of a class found by FLAIR, by Processing, for the agent and in the PIPETTE group of the dock.

docker run --rm --network none -v "$PWD:/src:ro" -e QT_QPA_PLATFORM=offscreen qgis/qgis:ltr \
    python3 /src/tests/qgis_headless/check_class_detection.py

The stand-in model calls bright pixels buildings and the rest herbaceous vegetation: a polygon in the right place
proves the tiles reached the model and came back on the map. FM_PANEL_PNG writes a picture of the panel.
"""
import importlib
import os
from pathlib import Path
import sys
import tempfile
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import faulthandler  # noqa: E402
faulthandler.enable()
os.environ.setdefault("FILTERMATE_LOG_DIR", tempfile.mkdtemp(prefix="fm_class_logs_"))

import numpy as np
from osgeo import gdal, osr
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry, QgsProcessingContext,
                       QgsProcessingFeedback, QgsProcessingUtils, QgsProject, QgsRasterLayer, QgsRectangle)
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import QEventLoop, QSize, QT_VERSION_STR, QTimer

gdal.UseExceptions()
ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "fm_class_detection_check"
for part in ("", "core", "core.agent", "core.domain", "core.ports", "adapters", "adapters.agent", "adapters.public_api",
             "adapters.qgis", "adapters.qgis.coverage_layers",
             "ui", "ui.controllers", "ui.tools", "ui.widgets", "ui.widgets.coverage_panels",
             "processing", "processing.algorithms"):
    module = types.ModuleType(PACKAGE + ("." + part if part else ""))
    module.__path__ = [str(ROOT / part.replace(".", "/"))]
    sys.modules[module.__name__] = module

app = QgsApplication([], True)
app.initQgis()
print(f"QGIS {Qgis.QGIS_VERSION}, Qt {QT_VERSION_STR}", flush=True)


def load(name):
    return importlib.import_module(PACKAGE + "." + name)


detection = load("adapters.qgis.coverage_layers.class_detection")
adapter = load("adapters.qgis.coverage_layers.raster_adapter")
panels = load("ui.widgets.coverage_panels.raster_exploring_panel")
controllers = load("ui.controllers.segmentation_controller")
algorithms = load("processing.algorithms.class_detection_algorithm")
tool = load("adapters.public_api.detected_objects")
operations = load("adapters.public_api.operations")
failures = []


def check(name, condition, detail=""):
    print(("ok   " if condition else "FAIL ") + name + (f" : {detail}" if detail != "" else ""), flush=True)
    if not condition:
        failures.append(name)


def spin(until, timeout=60000):
    loop, timer = QEventLoop(), QTimer()
    timer.setInterval(20)
    timer.timeout.connect(lambda: loop.quit() if until() else None)
    timer.start()
    QTimer.singleShot(timeout, loop.quit)
    loop.exec()
    timer.stop()
    return until()


class BrightModel:
    input_size = 512
    pause = 0.0

    def classify(self, rgb):
        assert rgb.shape == (512, 512, 3) and rgb.dtype == np.uint8
        time.sleep(self.pause)
        return np.where(rgb[:, :, 0] > 128, 0, 8).astype(np.uint8)


# Roofs in pixels of 20 cm: rows then columns. The second crosses the edge of two tiles (384), the last one is under 20 m2.
ROOFS = {"first": (100, 160, 100, 180), "crossing": (350, 430, 360, 420), "corner": (0, 50, 900, 1000), "shed": (600, 615, 600, 615)}
NOISE = np.random.default_rng(0).integers(0, 40, (1000, 1000)).astype(np.uint8)


def make_raster(folder, name, epsg=2154, origin=(600000.0, 6100200.0), cell=0.2):
    path = str(Path(folder) / f"{name}.tif")
    ds = gdal.GetDriverByName("GTiff").Create(path, 1000, 1000, 3, gdal.GDT_Byte)
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(epsg)
    ds.SetProjection(crs.ExportToWkt())
    ds.SetGeoTransform((origin[0], cell, 0, origin[1], 0, -cell))
    for band in (1, 2, 3):
        array = NOISE.copy()
        for top, bottom, left, right in ROOFS.values():
            array[top:bottom, left:right] = 210 + NOISE[top:bottom, left:right] // 4
        ds.GetRasterBand(band).WriteArray(array)
    ds = None
    layer = QgsRasterLayer(path, name, "gdal")
    assert layer.isValid()
    return layer


def roof(layer, name):
    top, bottom, left, right = ROOFS[name]
    cell, extent = layer.extent().width() / 1000, layer.extent()
    return QgsGeometry.fromRect(QgsRectangle(extent.xMinimum() + left * cell, extent.yMaximum() - bottom * cell,
                                             extent.xMinimum() + right * cell, extent.yMaximum() - top * cell))


def iou(a, b):
    return a.intersection(b).area() / a.combine(b).area()


class Feedback(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.told = []

    def reportError(self, error, fatalError=False):
        self.told.append(error)


def run(layer, **parameters):
    algorithm, context, feedback = algorithms.DetectClassesAlgorithm().create(), QgsProcessingContext(), Feedback()
    context.setProject(QgsProject.instance())
    results, ok = algorithm.run({"RASTER": layer, "CLASSES": [0], "OUTPUT": "memory:", **parameters}, context, feedback)
    found = []
    if ok:
        output = QgsProcessingUtils.mapLayerFromString(results["OUTPUT"], context)
        found = [(f["class"], f["area_m2"], QgsGeometry(f.geometry())) for f in output.getFeatures()]
    return ok, results, found, feedback.told


def test_algorithm(folder):
    layer = make_raster(folder, "ortho")
    ok, results, found, _told = run(layer)
    check("one polygon a roof, the shed under 20 m2 left out", ok and len(found) == 3 and results["OBJECTS"] == 3, len(found))
    for name in ("first", "crossing", "corner"):
        best = max((iou(geometry, roof(layer, name)) for _class, _area, geometry in found), default=0)
        check(f"the roof '{name}' is in its place", best > 0.95, f"IoU {best:.3f}")
    check("its class and its area", {item[0] for item in found} == {"building"}
          and abs(sorted(item[1] for item in found)[-1] - 200.0) < 6, sorted(item[1] for item in found))
    ok, _results, found, _told = run(layer, EXTENT="600010,600050,6100160,6100190 [EPSG:2154]")
    check("only the area asked", ok and len(found) == 1, len(found))
    ok, _results, _found, told = run(layer, EXTENT="0,10,0,10 [EPSG:2154]")
    check("an area off the raster is refused", not ok and any("off the raster" in item for item in told), told)
    mercator = make_raster(folder, "mercator", 3857, (250000.0, 6250000.0), 0.2 / np.cos(np.radians(48.9)))
    ok, _results, found, _told = run(mercator)
    check("the areas of a Web Mercator raster are those of the ground",
          ok and len(found) == 3 and abs(max(item[1] for item in found) - 200.0) < 8, [item[1] for item in found])
    degrees = make_raster(folder, "degrees", 4326, (2.0, 48.0), 2e-6)
    ok, _results, _found, told = run(degrees)
    check("a raster in degrees is refused", not ok and any("degrees" in item for item in told), told)
    ready, detection.missing_reason = detection.missing_reason, lambda: "model"
    ok, _results, _found, told = run(layer)
    detection.missing_reason = ready
    check("without the model its file is told", not ok and any(".onnx" in item for item in told), told)


def test_holes_and_no_data(folder):
    rows = np.full((1000, 1000), 8, dtype=np.uint8)
    rows[100:400, 100:400] = 0
    rows[200:300, 200:300] = 8  # a court of 400 m2
    rows[230:260, 230:260] = 0  # a shed in it, 36 m2
    read = detection.ClassRaster(rows, detection.DetectionGrid(0.0, 0.0, 0.2, 1000, 1000))
    found = detection.class_objects(read, 0, 20.0)
    check("the court of a building is filled, the shed in it goes", len(found) == 1 and abs(found[0].area() - 3600) < 10,
          [item.area() for item in found])
    grass = sorted(item.area() for item in detection.class_objects(read, 8, 20.0))
    check("the hole of the grass is kept, and the court", len(grass) == 2 and abs(grass[0] - 364) < 10
          and abs(grass[1] - 36400) < 30, grass)
    check("canceled, it stops", detection.class_objects(read, 0, 20.0, lambda: True) == [])
    layer = make_raster(folder, "nodata")
    path = str(Path(folder) / "void.tif")
    ds = gdal.GetDriverByName("GTiff").CreateCopy(path, gdal.Open(layer.source()))
    for band in (1, 2, 3):
        array = np.maximum(ds.GetRasterBand(band).ReadAsArray(), 1)
        array[:, 500:] = 0
        ds.GetRasterBand(band).WriteArray(array)
        ds.GetRasterBand(band).SetNoDataValue(0)
    ds = None
    void = QgsRasterLayer(path, "void", "gdal")
    ok, _results, found, _told = run(void, CLASSES=[8])
    limit = void.extent().xMinimum() + 100.0
    check("no class where there is no data", ok and found and all(item[2].boundingBox().xMaximum() <= limit + 0.3 for item in found),
          [item[1] for item in found])


def test_agent(folder):
    project = QgsProject.instance()
    layer = make_raster(folder, "agent_ortho")
    project.addMapLayer(layer)
    answer = tool.detect_objects("agent_ortho", ["building", "water"], extent_wkt=layer.extent().asWktPolygon())
    check("the tool adds a layer and counts each class", answer["objects"] == 3 and answer["by_class"]["building"]["count"] == 3
          and answer["by_class"]["water"] == {"count": 0, "area_m2": 0.0}, answer)
    added = project.mapLayer(answer["layer"]["layer_id"])
    check("one colour a class", added.renderer().type() == "categorizedSymbol" and added.featureCount() == 3)
    before = len(project.mapLayers())
    answer = tool.detect_objects("agent_ortho", ["snow"], extent_wkt=layer.extent().asWktPolygon())
    check("nothing found, no layer", answer["layer"] is None and len(project.mapLayers()) == before, answer)
    check("and nothing left running", operations._RUNNING == [], operations._RUNNING)
    BrightModel.pause = 0.3
    QTimer.singleShot(400, lambda: project.removeMapLayer(layer.id()))
    try:
        tool.detect_objects("agent_ortho", ["building"], extent_wkt=layer.extent().asWktPolygon())
        check("a raster removed meanwhile", False)
    except ValueError as exc:
        check("a raster removed meanwhile adds nothing", "left the project" in str(exc), exc)
    finally:
        BrightModel.pause = 0.0
    project.removeAllMapLayers()


class Host:
    """The little of CoverageModeController the segmentation controller uses."""

    def __init__(self, layer, panel, canvas):
        self._active_layer, self._raster_panel, self._canvas, self._torn_down = layer, panel, canvas, False

    def _iface(self):
        return types.SimpleNamespace(mapCanvas=lambda: self._canvas)

    def _base_raster(self, layer):
        return layer

    @staticmethod
    def _raster_capability(_layer):
        return types.SimpleNamespace(has_raw_values=True)

    @staticmethod
    def _call(target, method, *args):
        getattr(target, method)(*args)

    def _tool_on_map(self, item):
        return item is not None and self._canvas.mapTool() is item

    def _release_map_tool(self, item, _previous):
        self._canvas.unsetMapTool(item)

    def _show_picker_state(self, _active):
        pass


def check_download(panel):
    """The FLAIR model downloaded from the panel: asked first, checked, put in the profile (no network here)."""
    import hashlib
    import io
    from qgis.PyQt.QtWidgets import QMessageBox
    flair = importlib.import_module(PACKAGE + ".adapters.qgis.coverage_layers.flair_model")
    sam = importlib.import_module(PACKAGE + ".adapters.qgis.coverage_layers.sam_model")
    detection = importlib.import_module(PACKAGE + ".adapters.qgis.coverage_layers.class_detection")
    controllers = importlib.import_module(PACKAGE + ".ui.controllers.segmentation_controller")
    content, folder = b"flair" * 300000, tempfile.mkdtemp(prefix="fm_flair_")
    kept = [(module, name, getattr(module, name)) for module, name in (
        (flair, "BASE_URL"), (flair, "SIZE"), (flair, "SHA256"), (sam, "open_url"), (detection, "model_directory"),
        (detection, "missing_reason"), (QMessageBox, "question"))]
    asked, answers = [], [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    try:
        flair.BASE_URL, flair.SIZE, flair.SHA256 = "https://models.example/flair/", len(content), "0" * 64
        sam.open_url = lambda url, proxy=None, timeout=60.0: io.BytesIO(content)
        detection.model_directory = lambda: folder
        detection.missing_reason = lambda: "" if flair.is_installed(folder) else "model"
        QMessageBox.question = staticmethod(lambda _parent, _title, text: (asked.append(text), answers.pop(0))[1])
        controller = controllers.SegmentationController(types.SimpleNamespace(
            _raster_panel=panel, _torn_down=False, _iface=lambda: None,
            _call=lambda target, method, *args: getattr(target, method)(*args)))
        controller.model_state = lambda: types.SimpleNamespace(  # SAM is there
            runtime=True, installed=True, installing_runtime=False, runtime_failed=False)
        panel.detectorInstallRequested.connect(controller.install_detector)
        controller._refresh_readiness()
        button = panel._detection_install_button
        check("the download is offered with its size", not button.isHidden() and "(2 MB)" in button.text(), button.text())
        button.click()
        check("nothing is downloaded after a no", controller._detector_download is None and "models.example" in asked[0])
        answers.append(QMessageBox.StandardButton.Yes)
        button.click()
        check("the button waits", not button.isEnabled())
        check("the download ends", spin(lambda: controller._detector_download is None))
        check("another file is refused and told", not os.listdir(folder) and button.isEnabled()
              and "not the expected file" in panel._segment_status.text(), panel._segment_status.text())
        flair.SHA256 = hashlib.sha256(content).hexdigest()
        button.click()
        check("the second download ends", spin(lambda: controller._detector_download is None))
        check("the model is in the profile and the search shows", os.listdir(folder) == [flair.MODEL_FILE]
              and not panel._detection_widget.isHidden() and button.isHidden(), panel._segment_status.text())
        panel.detectorInstallRequested.disconnect(controller.install_detector)
    finally:
        for module, name, value in kept:
            setattr(module, name, value)
    panel.set_segmentation_readiness(True, True)
    panel.set_segmentation_status("")


def test_dock(folder):
    layer = make_raster(folder, "dock_ortho")
    QgsProject.instance().addMapLayer(layer)
    canvas = QgsMapCanvas()
    canvas.resize(QSize(600, 600))
    canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    canvas.setLayers([layer])
    canvas.setExtent(layer.extent())
    many = controllers.SegmentationController(Host(layer, types.SimpleNamespace(
        set_proposal_count=lambda _count: None, set_segmentation_status=lambda _text: None), canvas))
    squares = [f"Polygon (({x} {y}, {x + 8} {y}, {x + 8} {y + 8}, {x} {y + 8}, {x} {y}))"
               for x in range(600000, 600600, 10) for y in range(6100000, 6100500, 10)]
    begin = time.time()
    many._set_proposals([(wkt, "") for wkt in squares])
    first, begin = time.time() - begin, time.time()
    many._decide_proposal(QgsGeometry.fromWkt(squares[-1]).centroid().asPoint(), False)
    check("3,000 proposals, a click does not hold QGIS", many.proposal_count() == 2999 and time.time() - begin < 0.5,
          f"{first:.2f} s to show, {time.time() - begin:.2f} s a click")
    many.drop()
    panel = panels.RasterExploringPanel()
    panel.set_summary(adapter.read_raster_summary(layer))
    panel.set_segmentation_readiness(True, True)
    panel._target_buttons[panels.PICK_OBJECT].setChecked(True)
    check("no search by class without its model", panel._detection_widget.isHidden())
    check("no download offered while the model is hosted nowhere", panel._detection_install_button.isHidden())
    check_download(panel)
    panel.set_detection_readiness(True)
    check("no download offered once it is there", panel._detection_install_button.isHidden())
    check("it shows once the model is there", not panel._detection_widget.isHidden() and panel._detection_combo.count() == 15)
    panel._target_buttons[panels.PICK_SIMILAR].setChecked(True)
    check("and not for similar pixels", panel._segment_widget.isHidden() and panel._detection_widget.isHidden())
    panel._target_buttons[panels.PICK_OBJECT].setChecked(True)
    controller = controllers.SegmentationController(Host(layer, panel, canvas))
    panel.classDetectionRequested.connect(controller.detect_class)
    BrightModel.pause = 0.1
    panel._detection_button.click()
    check("the button waits for the search", not panel._detection_button.isEnabled() and controller.on_map())
    check("the search ends", spin(lambda: controller._search is None))
    BrightModel.pause = 0.0
    check("three buildings proposed, none selected yet", controller.proposal_count() == 3 and panel.segment_count() == 0,
          panel._segment_status.text())
    check("the button is back", panel._detection_button.isEnabled())
    controller._on_point(roof(layer, "first").centroid().asPoint(), True)
    check("a click keeps one", panel.segment_count() == 1 and controller.proposal_count() == 2, panel._segment_status.text())
    controller._on_point(roof(layer, "corner").centroid().asPoint(), False)
    check("a right click rejects one", panel.segment_count() == 1 and controller.proposal_count() == 1)
    controller.validate()
    check("Enter keeps the others", panel.segment_count() == 2 and controller.proposal_count() == 0, panel._segment_status.text())
    if os.environ.get("FM_PANEL_PNG"):
        panel.resize(340, 900)
        panel.show()
        spin(lambda: False, 300)
        panel.grab().save(os.environ["FM_PANEL_PNG"])
    panel._detection_button.click()
    spin(lambda: controller._search is None)
    check("the objects kept are not proposed again", controller.proposal_count() == 1, panel._segment_status.text())
    controller.clear()
    BrightModel.pause = 0.3
    panel._detection_button.click()
    task = controller._search
    spin(lambda: False, 200)
    controller.clear()
    check("Escape stops the search", controller._search is None and panel._detection_button.isEnabled(), panel._segment_status.text())
    check("its task ends", spin(lambda: task not in controller._running, 5000))
    BrightModel.pause = 0.0
    check("the objects kept stay", panel.segment_count() == 2 and controller.proposal_count() == 0)
    controller.drop()
    QgsProject.instance().removeAllMapLayers()


detection.missing_reason = lambda: ""
detection.find_detector = lambda _model=BrightModel(): _model
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    test_algorithm(folder)
    test_holes_and_no_data(folder)
    test_agent(folder)
    test_dock(folder)

print(f"{len(failures)} failure(s)", flush=True)
app.exitQgis()
os._exit(1 if failures else 0)
