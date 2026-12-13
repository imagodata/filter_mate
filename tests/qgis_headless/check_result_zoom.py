"""« Zoom to the result » of a panel (adapters/modules/result_zoom.py) with QGIS' own transforms. Run with python3
in a qgis/qgis image.

    docker run --rm --init --network none -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_result_zoom.py

The buffer of a spatial filter is in metres, as the pass reads it: in the CRS of the source when it is in metres,
else in the metric CRS the pass chooses for it (its UTM zone). A buffer of 50 on a layer in degrees once grew the
extent by 50 degrees.
"""
import os
from pathlib import Path
import sys
import tempfile
import traceback
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_result_zoom_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
os.environ["FILTERMATE_LOG_DIR"] = str(WORK / "logs")
(WORK / "filter_mate").symlink_to(Path(__file__).resolve().parents[2], target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.dont_write_bytecode = True

from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY,
    QgsProject, QgsRectangle, QgsVectorLayer,
)

RESULTS = []


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} result zoom: {label}"
          + (f"  -- {str(detail)[:400]}" if not condition and detail != "" else ""), flush=True)


def layer_of(kind, crs, geometries, name):
    layer = QgsVectorLayer(f"{kind}?crs={crs}&field=id:integer&field=width:double", name, "memory")
    features = []
    for index, (geometry, width) in enumerate(geometries):
        feature = QgsFeature(layer.fields())
        feature.setGeometry(geometry)
        feature.setAttributes([index + 1, width])
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    QgsProject.instance().addMapLayer(layer)
    return layer


def row_for(layer, chosen, **settings):
    mode = settings.pop("mode", "single_selection")
    return dict(id="m1.w1", kind="spatial", layer_id=layer.id(), layer_name=layer.name(), mode=mode, key="id",
                key_numeric=True, chosen=list(chosen), expression=settings.pop("expression", ""),
                settings=dict(dict(buffer_value=0.0, buffer_value_expression=""), **settings))


def box(x, y, size):
    return QgsGeometry.fromRect(QgsRectangle(x, y, x + size, y + size))


def utm(rect, crs):
    """``rect`` of a layer in degrees in UTM 31N, the zone of the pass around Paris."""
    return QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs), QgsCoordinateReferenceSystem("EPSG:32631"),
                                  QgsProject.instance().transformContext()).transformBoundingBox(rect)


def close(rect, expected, tolerance=0.5):
    return all(abs(a - b) <= tolerance for a, b in zip(
        (rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()),
        (expected.xMinimum(), expected.yMinimum(), expected.xMaximum(), expected.yMaximum())))


def grown(rect, delta):
    rect = QgsRectangle(rect)
    rect.grow(delta)
    return rect


def main():
    from qgis.gui import QgsMapCanvas
    from filter_mate.adapters.modules.result_zoom import choice_extent, zoom_to_choice

    paris = QgsRectangle(2.35, 48.85, 2.36, 48.86)
    degrees = layer_of("Polygon", "EPSG:4326", [(QgsGeometry.fromRect(paris), 7.0)], "zones in degrees")
    extent, crs = choice_extent(row_for(degrees, [1], buffer_value=50), degrees)
    check("a buffer of 50 on a layer in degrees: 50 metres around the choice, in its UTM zone",
          crs.authid() == "EPSG:32631" and close(extent, grown(utm(paris, "EPSG:4326"), 50)),
          (crs.authid(), extent.toString(1)))
    extent, crs = choice_extent(row_for(degrees, [1]), degrees)
    check("without a buffer, the extent of the choice in the CRS of the layer",
          crs.authid() == "EPSG:4326" and close(extent, paris, 1e-9), (crs.authid(), extent.toString(6)))
    extent, crs = choice_extent(row_for(degrees, [1], buffer_value_expression='"width" * 2'), degrees)
    check("a buffer by expression on a layer in degrees: metres too, read on the feature",
          crs.authid() == "EPSG:32631" and close(extent, grown(utm(paris, "EPSG:4326"), 14)), extent.toString(1))

    lambert = layer_of("Polygon", "EPSG:2154", [(box(700000, 6600000, 1000), 10.0), (box(705000, 6600000, 1000), 40.0),
                                                (box(710000, 6600000, 1000), None)], "zones in metres")
    one = QgsRectangle(700000, 6600000, 701000, 6601000)
    extent, crs = choice_extent(row_for(lambert, [1], buffer_value=50), lambert)
    check("a buffer of 50 on a layer in metres: 50 around the choice, in its CRS",
          crs.authid() == "EPSG:2154" and close(extent, grown(one, 50)), extent.toString(1))
    extent, _ = choice_extent(row_for(lambert, [1], buffer_value=-200), lambert)
    check("a negative buffer: the extent of the choice", close(extent, one), extent.toString(1))
    extent, _ = choice_extent(row_for(lambert, [1, 2, 3], buffer_value=1000, buffer_value_expression='"width"'),
                              lambert)
    check("a buffer by expression: each feature grown by its own, NULL by nothing; the value left aside",
          close(extent, QgsRectangle(700000 - 10, 6600000 - 40, 711000, 6601000 + 40)), extent.toString(1))
    extent, _ = choice_extent(row_for(lambert, [], mode="custom_selection", expression='"id" >= 2'), lambert)
    check("a custom filter: the features of its expression",
          close(extent, QgsRectangle(705000, 6600000, 711000, 6601000)), extent.toString(1))

    canvas = QgsMapCanvas()
    canvas.resize(600, 400)
    canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    canvas.setExtent(QgsRectangle(0, 6000000, 1200000, 7200000))
    host = types.SimpleNamespace(mapCanvas=lambda: canvas)
    moved = zoom_to_choice(row_for(degrees, [1], buffer_value=50), iface_obj=host)
    view = canvas.extent()
    to_map = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), canvas.mapSettings().destinationCrs(),
                                    QgsProject.instance().transformContext())
    target = to_map.transformBoundingBox(paris)
    check("the map in Lambert goes to the zone in degrees and its 50 metres, not 50 degrees",
          moved and view.contains(target) and view.width() < 5000 and view.height() < 5000,
          (moved, view.toString(0), target.toString(0)))

    poles = layer_of("Point", "EPSG:2154", [(QgsGeometry.fromPointXY(QgsPointXY(702000, 6602000)), None)], "poles")
    canvas.setExtent(QgsRectangle(700000, 6600000, 704000, 6604000))
    width = canvas.extent().width()
    moved = zoom_to_choice(row_for(poles, [1]), iface_obj=host)
    center = canvas.center()
    check("a point is centered at the scale the map has",
          moved and abs(center.x() - 702000) < 1 and abs(center.y() - 6602000) < 1
          and abs(canvas.extent().width() - width) < 1, (moved, center.toString(1), canvas.extent().width(), width))


if __name__ == "__main__":
    app = QgsApplication([], True)
    app.initQgis()
    print("QGIS " + Qgis.QGIS_VERSION, flush=True)
    try:
        main()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
