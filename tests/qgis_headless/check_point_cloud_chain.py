"""Real QGIS and PDAL: the terrain, the buildings and the trees of a cloud made for it (filtermate:terrain_buildings_trees).

No image of QGIS ships a recent pdal: build one first (tests/qgis_headless/install_pdal.sh; on release-3_28 take its own
/usr/bin/pdal 2.3 away, the plugin finds it first), then, from the repository:

    docker run --rm --network none -v "$PWD:/src:ro" -e QT_QPA_PLATFORM=offscreen <image> \\
        python3 /src/tests/qgis_headless/check_point_cloud_chain.py

A slope of 3 % with a house (two roof slopes), a flat hall and four trees, 10 points a square metre, the pulses of the trees coming
back twice. What is drawn is known, so what is found is compared with it. On real tiles: scripts/lidar_chain/.
"""
import importlib
import os
from pathlib import Path
import sys
import tempfile
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import faulthandler  # noqa: E402
faulthandler.enable()
os.environ.setdefault("FILTERMATE_LOG_DIR", tempfile.mkdtemp(prefix="fm_chain_logs_"))

import numpy as np
from osgeo import gdal, ogr
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry, QgsPointCloudLayer, QgsPointXY,
                       QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsRectangle, QgsReferencedRectangle,
                       QgsVectorLayer)

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "fm_chain_check"
for part in ("", "core", "core.domain", "adapters", "adapters.qgis", "adapters.qgis.coverage_layers", "processing",
             "processing.algorithms"):
    module = types.ModuleType(PACKAGE + ("." + part if part else ""))
    module.__path__ = [str(ROOT / part.replace(".", "/"))]
    sys.modules[module.__name__] = module

app = QgsApplication([], False)
app.initQgis()
pdal_cli = importlib.import_module(PACKAGE + ".adapters.qgis.coverage_layers.pdal_cli")
chain = importlib.import_module(PACKAGE + ".adapters.qgis.coverage_layers.point_cloud_chain")
Algorithm = importlib.import_module(PACKAGE + ".processing.algorithms.point_cloud_terrain_algorithm").TerrainBuildingsTreesAlgorithm
print(f"QGIS {Qgis.QGIS_VERSION}, GDAL {gdal.__version__}, pdal {pdal_cli.version()}", flush=True)
FAILURES = []
WORK = Path(tempfile.mkdtemp(prefix="fm_chain_"))
X, Y = 700000.0, 6600000.0
HOUSE, HALL = (20, 60, 34, 70), (60, 20, 95, 45)  # in metres from the corner: left, bottom, right, top
TREES = ((20, 20, 3.5, 11.0), (35, 22, 3.0, 8.0), (45, 85, 4.0, 14.0), (80, 75, 3.0, 9.0))  # x, y, radius, height


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f": {detail}" if detail != "" else ""), flush=True)
    if not condition:
        FAILURES.append(name)


def ground(x, y):
    return 100.0 + 0.03 * x + 0.01 * y


def cloud(classes=True, pulses=True):
    """``x y z class return returns`` of each point."""
    rng = np.random.default_rng(5)
    x, y = rng.uniform(0, 120, 120000), rng.uniform(0, 100, 120000)
    z, kind = ground(x, y) + rng.normal(0, 0.02, len(x)), np.full(len(x), 2)
    inside = (x > HOUSE[0]) & (x < HOUSE[2]) & (y > HOUSE[1]) & (y < HOUSE[3])
    z[inside] = ground(27, 65) + 8 - 0.6 * abs(y[inside] - 65) + rng.normal(0, 0.02, int(inside.sum()))
    kind[inside] = 6
    inside = (x > HALL[0]) & (x < HALL[2]) & (y > HALL[1]) & (y < HALL[3])
    z[inside], kind[inside] = ground(77, 32) + 10 + rng.normal(0, 0.02, int(inside.sum())), 6
    rows = [np.c_[x, y, z, kind, np.ones(len(x)), np.ones(len(x))]]
    for left, bottom, radius, high in TREES:
        distance = np.hypot(x - left, y - bottom)
        under = distance < radius
        rows[0][under, 4:] = 2  # the last return, on the ground under the crown
        top = ground(left, bottom) + high - 0.5 * radius * (distance[under] / radius) ** 2 - rng.exponential(0.4, int(under.sum()))
        top[np.argmin(distance[under])] = ground(left, bottom) + high
        rows.append(np.c_[x[under], y[under], top, np.full(int(under.sum()), 5), np.ones(int(under.sum())),
                          np.full(int(under.sum()), 2)])
    points = np.concatenate(rows)
    points[:, 0] += X
    points[:, 1] += Y
    if not classes:
        points[:, 3] = 1
    if not pulses:
        points[:, 4:] = 0
    return points


def made_crs(text):
    """``EPSG:a+b`` (horizontal + vertical) on every version of QGIS."""
    from osgeo import osr
    system = osr.SpatialReference()
    system.SetFromUserInput(text)
    return QgsCoordinateReferenceSystem.fromWkt(system.ExportToWkt())


def written(name, points, crs="EPSG:2154"):
    text, path = WORK / (name + ".txt"), WORK / name
    np.savetxt(text, points, fmt="%.3f,%.3f,%.3f,%d,%d,%d", header="X,Y,Z,Classification,ReturnNumber,NumberOfReturns", comments="")
    done, message = pdal_cli.run_pipeline([
        {"type": "readers.text", "filename": str(text)},
        {"type": "writers.copc" if name.endswith(".copc.laz") else "writers.las", "filename": str(path), "a_srs": crs}])
    assert done, message
    return str(path)


class Feedback(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.said, self.steps = [], []
        self.progressChanged.connect(self.steps.append)

    def pushInfo(self, text):
        self.said.append(text)

    pushWarning = pushInfo

    def reportError(self, error, fatalError=False):  # noqa: N803 - QGIS name
        self.said.append(error)


def run(layer, **parameters):
    name = f"{layer.name()}_{len(list(WORK.iterdir()))}"
    asked = {"CLOUD": layer, "TERRAIN": str(WORK / (name + "_t.tif")), "HEIGHTS": str(WORK / (name + "_h.tif")),
             "BUILDINGS": str(WORK / (name + "_b.gpkg")), "TREES": str(WORK / (name + "_a.gpkg"))}
    asked.update(parameters)
    algorithm, context, feedback = Algorithm().create(), QgsProcessingContext(), Feedback()
    context.setProject(QgsProject.instance())
    results, done = algorithm.run(asked, context, feedback)
    return results, done, feedback


def features(path):
    layer = QgsVectorLayer(str(path).split("|")[0], "x", "ogr")
    assert layer.isValid(), path
    return list(layer.getFeatures()), layer


def box(bounds):
    return QgsGeometry.fromRect(QgsRectangle(X + bounds[0], Y + bounds[1], X + bounds[2], Y + bounds[3]))


def iou(one, other):
    common = one.intersection(other).area()
    return common / (one.area() + other.area() - common)


def compared(label, results, least):
    """What was found against what was drawn."""
    dataset = gdal.Open(results["TERRAIN"])
    values, transform = dataset.ReadAsArray(), dataset.GetGeoTransform()
    rows, columns = np.indices(values.shape)
    wanted = ground(transform[0] + (columns + 0.5) * transform[1] - X, transform[3] + (rows + 0.5) * transform[5] - Y)
    away = np.abs(values - wanted)
    check(f"{label}: the terrain is the slope, under the hall too", values.shape == (200, 240) and np.percentile(away, 99) < 0.4
          and np.median(away) < 0.05, (values.shape, round(float(np.median(away)), 3), round(float(away.max()), 2)))
    check(f"{label}: in the projection of the cloud", "Lambert-93" in dataset.GetProjection(), dataset.GetProjection()[:60])
    heights = gdal.Open(results["HEIGHTS"]).ReadAsArray()
    check(f"{label}: the hall is 10 m high", abs(float(heights[200 - 64, 154]) - 10) < 0.5, float(heights[200 - 64, 154]))
    found, layer = features(results["BUILDINGS"])
    check(f"{label}: two buildings, the fields", len(found) == 2 == results["BUILDING_COUNT"]
          and [field.name() for field in layer.fields()][-3:] == ["building", "area_m2", "height_m"],
          (len(found), [field.name() for field in layer.fields()]))
    for name, drawn, high in (("hall", HALL, 10.0), ("house", HOUSE, 6.5)):
        best = max(found, key=lambda feature: iou(feature.geometry(), box(drawn)), default=None)
        value = iou(best.geometry(), box(drawn)) if best else 0
        check(f"{label}: the outline of the {name}", value > least, round(value, 3))
        check(f"{label}: its height and its area", best is not None and abs(best["height_m"] - high) < 0.6
              and abs(best["area_m2"] - best.geometry().area()) < 0.1, best.attributes() if best else None)
    found, layer = features(results["TREES"])
    check(f"{label}: four trees, the fields", len(found) == 4 == results["TREE_COUNT"]
          and [field.name() for field in layer.fields()][-4:] == ["tree", "crown_m2", "height_m", "crown_diameter_m"],
          (len(found), [field.name() for field in layer.fields()]))
    for left, bottom, radius, high in TREES:
        trunk = QgsGeometry.fromPointXY(QgsPointXY(X + left, Y + bottom))  # its cell may hold no point: a hole of the crown
        here = [feature for feature in found if feature.geometry().distance(trunk) < 0.6]
        check(f"{label}: the tree of {high:.0f} m", len(here) == 1 and abs(here[0]["height_m"] - high) < 0.5
              and abs(here[0]["crown_diameter_m"] - 2 * radius) < 1.5, [feature.attributes() for feature in here])


def main():
    project = QgsProject.instance()
    full = QgsPointCloudLayer(written("full.copc.laz", cloud()), "full", "copc")
    bare = QgsPointCloudLayer(written("bare.copc.laz", cloud(classes=False)), "bare", "copc")
    photo = QgsPointCloudLayer(written("photo.copc.laz", cloud(pulses=False)), "photo", "copc")
    degrees = QgsPointCloudLayer(written("degrees.copc.laz", cloud(), "EPSG:4326"), "degrees", "copc")
    assert all(layer.isValid() for layer in (full, bare, photo, degrees))
    project.addMapLayers([full, bare, photo, degrees])

    results, done, feedback = run(full)
    check("it runs", done, feedback.said)
    compared("classes", results, 0.9)
    check("the classes are used, nothing to warn of", results["CLASSES_USED"] == 1 and len(feedback.said) == 4, feedback.said)
    check("the progress never goes back", feedback.steps == sorted(feedback.steps) and feedback.steps[-1] == 100, feedback.steps)

    results, done, feedback = run(bare)
    compared("no class in the file", results, 0.8)
    check("it says so", results["CLASSES_USED"] == 0 and any("ground, buildings, trees" in text for text in feedback.said), feedback.said)

    results, done, feedback = run(full, WAY=2)
    compared("classes left aside", results, 0.8)

    _results, done, feedback = run(bare, WAY=1)
    check("the classes only, and there is none", not done and any("has the ground class" in text for text in feedback.said), feedback.said)
    _results, done, feedback = run(photo)
    check("a cloud made from photographs", not done and any("photographs" in text for text in feedback.said), feedback.said)
    _results, done, feedback = run(degrees)
    check("degrees", not done and any("metres" in text for text in feedback.said), feedback.said)
    _results, done, feedback = run(photo, TREES=None, WAY=2)
    check("the buildings of photographs are refused too", not done, feedback.said)
    single = cloud()
    single[:, 4:] = 1  # photographs written as laser points: one return of one
    single = QgsPointCloudLayer(written("single.copc.laz", single[:120000]), "single", "copc")
    project.addMapLayer(single)
    _results, done, feedback = run(single, TREES=None, WAY=2)
    check("no pulse came back twice: said for the buildings alone", done and any("came back twice" in text for text in feedback.said),
          feedback.said)
    for name, crs, word in (("mercator", "EPSG:3857", "Web Mercator"), ("feet", "EPSG:2263", "metres"),
                            ("heights_in_feet", "EPSG:26918+6360", "metres")):
        layer = QgsPointCloudLayer(written(name + ".copc.laz", cloud()), name, "copc")
        if crs == "EPSG:3857":  # the same numbers are near the equator, where it is true: north of it, it is not
            layer = QgsPointCloudLayer(written(name + ".copc.laz", cloud() + [0, -600000, 0, 0, 0, 0], crs), name, "copc")
        else:
            layer.setCrs(made_crs(crs))
        assert layer.isValid() and layer.crs().isValid(), (name, layer.crs().toWkt())
        project.addMapLayer(layer)
        if name == "heights_in_feet" and "VERT" not in layer.crs().toWkt().upper():
            print("SKIP this QGIS keeps no vertical part in a coordinate system", flush=True)
            continue
        _results, done, feedback = run(layer)
        check(f"refused: {name}", not done and any(word in text for text in feedback.said), (layer.crs().authid(), feedback.said))
    heights = QgsPointCloudLayer(written("compound.copc.laz", cloud()), "compound", "copc")
    heights.setCrs(made_crs("EPSG:2154+5720"))
    project.addMapLayer(heights)
    check("heights in metres, with a vertical datum", run(heights, TREES=None, BUILDINGS=None)[1], heights.crs().toWkt()[:40])
    none = QgsPointCloudLayer(full.source(), "none", "copc")
    none.setCrs(QgsCoordinateReferenceSystem())
    project.addMapLayer(none)
    _results, done, feedback = run(none)
    check("no coordinate system", not done and any("no coordinate system" in text for text in feedback.said), feedback.said)

    results, done, feedback = run(full, TREES=None, BUILDINGS=None, HEIGHTS=None, TERRAIN=str(WORK / "terrain.gpkg"))
    check("a raster in the format of its name", done and gdal.Open(results["TERRAIN"]).GetDriver().ShortName == "GPKG", results)
    _results, done, feedback = run(full, TREES=None, BUILDINGS=None, HEIGHTS=None, TERRAIN=str(WORK / "terrain.vrt"))
    check("not a file that holds nothing", not done and not (WORK / "terrain.vrt").exists(), feedback.said)

    area = QgsReferencedRectangle(QgsRectangle(X + 50, Y + 10, X + 110, Y + 60), QgsCoordinateReferenceSystem("EPSG:2154"))
    results, done, feedback = run(full, EXTENT=area, TREES=None, HEIGHTS=None)
    check("a part of it, and what is asked only", done and "TREES" not in results and "HEIGHTS" not in results
          and results["BUILDING_COUNT"] == 1 and gdal.Open(results["TERRAIN"]).RasterXSize == 120, results)
    _results, done, feedback = run(full, EXTENT=QgsReferencedRectangle(QgsRectangle(0, 0, 10, 10), full.crs()))
    check("off the cloud", not done and any("off the point cloud" in text for text in feedback.said), feedback.said)
    _results, done, feedback = run(full, TREES=None, HEIGHTS=None, TERRAIN=None, BUILDINGS=None)
    check("nothing asked", not done, feedback.said)

    full.setSubsetString("Classification = 6")
    results, done, feedback = run(full)
    check("a filter of the layer changes nothing, and it is said", results["TREE_COUNT"] == 4
          and any("filter of the layer" in text for text in feedback.said), feedback.said)
    check("the layer keeps it", full.subsetString() == "Classification = 6")

    # A filter of FilterMate puts a copy of the points kept in the layer: the file it comes from is read, all of it.
    part = QgsPointCloudLayer(written("part.copc.laz", cloud()[:3000]), "part", "copc")
    project.addMapLayer(part)
    snapshots = importlib.import_module(PACKAGE + ".adapters.qgis.coverage_layers.snapshots")
    snapshots.registry().record(snapshots.LayerSnapshot(
        layer_id=part.id(), kind="point_cloud", source=part.source(), provider="copc", derived=True,
        original_source=full.source(), original_provider="copc"), part)
    results, done, feedback = run(part)
    check("a cloud filtered by FilterMate: its file is read", done and results["TREE_COUNT"] == 4, feedback.said)

    las = written("plain.las", cloud())
    result = chain.compute(las, (X, Y, X + 120, Y + 100))
    check("a LAS file", int(result.trees.max()) == 4 and result.ground_from_classes, int(result.trees.max()))
    check("no folder left", not list(Path(tempfile.gettempdir()).glob("fm5_chain_*")))
    try:
        chain.compute(str(WORK / "missing.las"), (X, Y, X + 120, Y + 100))
        check("a missing file", False)
    except chain.ChainError as error:
        check("a missing file", error.reason == "pdal", error.reason)
    stops = iter([False, False, True])
    result = chain.compute(las, (X, Y, X + 120, Y + 100), chain.WITHOUT_CLASSES, is_canceled=lambda: next(stops, True))
    check("canceled", result.canceled)

    holes = np.ones((20, 20), dtype=int)
    holes[5:10, 5:10] = 0
    polygons = chain.terrain.patch_polygons(holes, (0, 1, 0, 20, 0, -1))
    check("a patch keeps its hole", len(polygons) == 1 and ogr.CreateGeometryFromWkb(polygons[0][1]).GetArea() == 375)
    print(f"{len(FAILURES)} failure(s)", flush=True)


main()
sys.stdout.flush()
os._exit(1 if FAILURES else 0)
