"""A layer the agent makes is a file of the project's store in the temporary folder of QGIS, and the project says so.

The evaluation bench (``scripts/agent_eval.py``) plays the agent on a simulated project, with no QGIS: it cannot tell where
a layer lives. This is the case that does, for the producers of the chat that need no network: a Processing algorithm
(``run_algorithm``: a buffer, its centroids), a cartogram and the contour lines of a raster of the store. For each layer
that comes out:

- its source is a file of the project's store (``data_store.managed_path``), that exists, under the temporary folder of
  Processing, read by a file provider (ogr or gdal), never ``memory`` and never GDAL ``/vsimem``;
- the project says it: QGIS marks it temporary (``isTemporary()``: the "Temporary layer only!" of the layer tree and the
  warning when the project closes), and ``data_store.pending_layers`` (what Save project and layers copies) lists it;
- the tool says it where it answers in words (the cartogram: "a file in the temporary folder of QGIS").

    docker run --rm --user 1000:1000 -v "$PWD":/src:ro -e HOME=/tmp/home -e QT_QPA_PLATFORM=offscreen \\
        qgis/qgis:ltr bash -c 'mkdir -p /tmp/home && python3 /src/tests/qgis_headless/check_agent_stored_layers.py'

Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import os
import struct
import sys
import tempfile
import types
from pathlib import Path

sys.dont_write_bytecode = True
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
package = types.ModuleType("filter_mate")
package.__path__ = [os.environ.get("FM_REPO", "/src")]
sys.modules["filter_mate"] = package
work = Path(tempfile.mkdtemp(prefix="fm-stored-layers-"))
os.environ["FILTERMATE_LOG_DIR"] = str(work / "logs")

from osgeo import gdal  # noqa: E402
from qgis.core import (  # noqa: E402
    QgsApplication, QgsFeature, QgsField, QgsGeometry, QgsProcessingUtils, QgsProject, QgsRasterLayer, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QVariant  # noqa: E402

app = QgsApplication([], False)
app.initQgis()
sys.path.append("/usr/share/qgis/python/plugins")
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
RESULTS = []


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} {label}" + (f" -- {str(detail)[:300]}" if not condition else ""), flush=True)


def squares(project):
    """Four squares of a kilometre in Lambert-93 (metres: the buffer and the cartogram keep plain units), in memory: a
    layer of the user, which no store holds."""
    layer = QgsVectorLayer("Polygon?crs=EPSG:2154", "communes", "memory")
    layer.dataProvider().addAttributes([QgsField("nom", QVariant.String), QgsField("population", QVariant.Double)])
    layer.updateFields()
    for index in range(4):
        feature = QgsFeature(layer.fields())
        x = 600000.0 + (index % 2) * 1000
        y = 6600000.0 + (index // 2) * 1000
        feature.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} {y}, {x + 1000} {y}, {x + 1000} {y + 1000}, "
                                                f"{x} {y + 1000}, {x} {y}))"))
        feature.setAttributes([f"c{index}", 1000.0 * (index + 1)])
        layer.dataProvider().addFeature(feature)
    project.addMapLayer(layer)
    return layer


def hill(data_store, project):
    """A raster of the store: a 30 x 30 cone, a few metres between its levels."""
    path = data_store.new_path("hill.tif", 30 * 30 * 4)
    dataset = gdal.GetDriverByName("GTiff").Create(path, 30, 30, 1, gdal.GDT_Float32)
    dataset.SetGeoTransform([600000, 30, 0, 6601000, 0, -30])
    dataset.SetProjection("EPSG:2154")
    heights = [100.0 + 40.0 - ((x - 15) ** 2 + (y - 15) ** 2) ** 0.5 * 2 for y in range(30) for x in range(30)]
    dataset.GetRasterBand(1).WriteRaster(0, 0, 30, 30, struct.pack("<900f", *heights), buf_type=gdal.GDT_Float32)
    dataset = None
    layer = QgsRasterLayer(path, "relief", "gdal")
    project.addMapLayer(layer)
    return layer


def main():
    from filter_mate.adapters.agent import data_store
    from filter_mate.adapters.public_api import cartograms, processing_tools, terrain

    project = QgsProject.instance()
    communes = squares(project)
    hill(data_store, project)  # the raster "relief", in the store
    processing_folder = Path(QgsProcessingUtils.tempFolder()).resolve()
    answers = {}
    answers["buffer"] = processing_tools.run_algorithm("native:buffer", {"INPUT": communes.id(), "DISTANCE": 50.0})
    answers["centroids"] = processing_tools.run_algorithm("native:centroids", {"INPUT": communes.id()})
    answers["cartogram"] = cartograms.make_cartogram("communes", "population", kind="dorling")
    answers["contours"] = terrain.contour_lines("relief", 10.0)

    made = {
        "buffer": answers["buffer"]["layers"][0]["layer_id"], "centroids": answers["centroids"]["layers"][0]["layer_id"],
        "cartogram": answers["cartogram"]["layer_id"], "contours": answers["contours"]["layer_id"]}
    pending = {layer.id() for layer in data_store.pending_layers(project)}
    root = Path(data_store.store_for(project).root).resolve()
    check("the store of the project is in the temporary folder of Processing, named for FilterMate",
          root.parent == processing_folder and root.name.startswith(data_store.FOLDER_PREFIX), root)
    for name, layer_id in made.items():
        layer = project.mapLayer(layer_id)
        source = data_store.managed_path(layer.source()) if layer is not None else ""
        check(f"{name}: a layer of the project, valid, with features", layer is not None and layer.isValid()
              and layer.featureCount() > 0)
        check(f"{name}: its source is a file of the project's store, that exists",
              bool(source) and os.path.isfile(source) and root in Path(source).resolve().parents, layer.source())
        check(f"{name}: read by a file provider, not held in memory nor on /vsimem",
              layer.providerType() in ("ogr", "gdal") and "/vsimem" not in layer.source(), layer.providerType())
        check(f"{name}: the project says it is temporary (QGIS marks it, the save of the agent lists it)",
              layer.isTemporary() and layer_id in pending)
    check("a layer of the user, held in memory, is not one the project says is the agent's",
          communes.providerType() == "memory" and communes.id() not in pending)
    check("the cartogram says where it lives", "temporary folder of QGIS" in answers["cartogram"].get("temporary", ""),
          answers["cartogram"].get("temporary"))
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception:  # a crash is a failure with its stack
        import traceback
        traceback.print_exc()
        code = 1
    app.exitQgis()
    sys.exit(code)
