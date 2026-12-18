"""A zone drawn on a raster keeps the pixels whose centre it holds, and no other: real QGIS, local rasters made here.

Run with QT_QPA_PLATFORM=offscreen and the Python bindings of QGIS (no QGIS window, no plugin). What it holds:

- the pixels left by a zone, alone or with a range, classes and a second zone, are those a test of each centre keeps, in
  a projected CRS, in degrees, in a CRS without an authority code and without any CRS;
- the filter is read back to the letter, taken away, and made again as a project does when it opens;
- its raster stays in the cache as long as the layer reads it;
- a zone drawn in the CRS of the map comes back in that of the layer, short enough to be written in a project.
"""
import importlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("FILTERMATE_LOG_DIR", tempfile.mkdtemp(prefix="fm_zone_logs_"))

import numpy as np
from osgeo import gdal, osr
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY, QgsProject,
                       QgsRasterLayer, QgsRectangle)

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "fm_raster_zone"
for part in ("", "core", "core.modules", "core.agent", "core.domain", "filtermate_core", "adapters", "adapters.modules",
             "adapters.qgis", "adapters.qgis.coverage_layers"):
    module = types.ModuleType(PACKAGE + ("." + part if part else ""))
    module.__path__ = [str(ROOT / part.replace(".", "/"))]
    sys.modules[module.__name__] = module

app = QgsApplication([], False)
app.initQgis()
print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
layer_filter = importlib.import_module(PACKAGE + ".adapters.modules.layer_filter")
zoned = importlib.import_module(PACKAGE + ".adapters.qgis.coverage_layers.zoned_selection")
adapter = importlib.import_module(PACKAGE + ".adapters.qgis.coverage_layers.raster_adapter")
jobs = importlib.import_module(PACKAGE + ".adapters.qgis.coverage_layers.source_jobs")
snapshots = importlib.import_module(PACKAGE + ".adapters.qgis.coverage_layers.snapshots")
cache = importlib.import_module(PACKAGE + ".adapters.qgis.coverage_layers.cache")
map_zone = importlib.import_module(PACKAGE + ".core.modules.map_zone")
importlib.import_module(PACKAGE + ".adapters.qgis.point_cloud_capability").is_raster_filtering_enabled = lambda: True
raster_filter = layer_filter.raster_filter
WORK = Path(os.environ.get("FILTERMATE_TEST_OUTPUT") or tempfile.mkdtemp(prefix="fm_zone_"))
FAILED = []
CUSTOM = ('PROJCS["Site",GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],'
          'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],'
          'PARAMETER["latitude_of_origin",45.1],PARAMETER["central_meridian",2.3],PARAMETER["scale_factor",1],'
          'PARAMETER["false_easting",1234],PARAMETER["false_northing",5678],UNIT["metre",1]]')


def check(label, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + label + ("" if condition else f": {str(detail)[:600]}"), flush=True)
    if not condition:
        FAILED.append(label)
    return bool(condition)


def raster(name, crs, origin, pixel, size=(60, 40), kind=gdal.GDT_Float32):
    """Values from 0 to 20 that repeat nowhere near, a corner without a value."""
    wide, high = size
    rows, columns = np.mgrid[0:high, 0:wide]
    values = ((rows * 7 + columns * 3) % 41) / 2.0
    if kind != gdal.GDT_Float32:
        values = np.floor(values / 4)
    values[:5, :5] = -9999 if kind == gdal.GDT_Float32 else 255
    path = str(WORK / f"{name}.tif")
    made = gdal.GetDriverByName("GTiff").Create(path, wide, high, 1, kind)
    if crs:
        reference = osr.SpatialReference()
        reference.ImportFromEPSG(crs) if isinstance(crs, int) else reference.ImportFromWkt(crs)
        made.SetProjection(reference.ExportToWkt())
    made.SetGeoTransform((origin[0], pixel[0], 0, origin[1], 0, -pixel[1]))
    made.GetRasterBand(1).SetNoDataValue(-9999 if kind == gdal.GDT_Float32 else 255)
    made.GetRasterBand(1).WriteArray(values)
    made = None
    layer = QgsRasterLayer(path, name, "gdal")
    assert layer.isValid()
    values = values.astype("float64")
    values[:5, :5] = np.nan
    return layer, values


def shape(origin, pixel, points):
    """A polygon in pixels of the raster, as WKT."""
    ring = ", ".join(f"{origin[0] + x * pixel[0]!r} {origin[1] - y * pixel[1]!r}" for x, y in points + points[:1])
    return f"POLYGON(({ring}))"


def holds(wkt, layer):
    """Which pixels have their centre in ``wkt``, asked one by one to GEOS."""
    polygon, extent = QgsGeometry.fromWkt(wkt), layer.extent()
    wide, high = extent.width() / layer.width(), extent.height() / layer.height()
    return np.array([[polygon.contains(QgsPointXY(extent.xMinimum() + (column + 0.5) * wide,
                                                  extent.yMaximum() - (row + 0.5) * high))
                      for column in range(layer.width())] for row in range(layer.height())])


def shown(layer, width=0, height=0):
    array = adapter.read_band_array(layer.dataProvider(), 1, layer.extent(), width or layer.width(),
                                    height or layer.height())
    array[~np.isfinite(array) | (array < -1e30)] = np.nan
    return array


def same(found, wanted):
    return np.array_equal(np.isnan(found), np.isnan(wanted)) and np.allclose(found, wanted, equal_nan=True)


LASSO = [(3.2, 2.1), (41.7, 4.4), (55.3, 21.9), (30.1, 12.6), (22.4, 37.8), (8.6, 30.2)]
BOX = [(20.3, 8.2), (48.9, 8.2), (48.9, 33.7), (20.3, 33.7)]
PLACES = {
    "lambert": (2154, (650000.25, 6860000.75), (0.5, 0.5)),
    "degrees": (4326, (2.3456789, 48.8765432), (0.00001, 0.000007)),
    "custom": (CUSTOM, (1000.1, 5000.3), (2.0, 3.0)),
    "nowhere": (None, (10.0, 90.0), (1.0, 1.0)),
}
for name, (crs, origin, pixel) in PLACES.items():
    layer, values = raster(name, crs, origin, pixel)
    source = layer.source()
    if crs is None:
        check("without a CRS, QGIS opens no virtual raster: nothing is written and the raster stays",
              not layer_filter.put(layer, '"@1" >= 3.0') and layer.source() == source and same(shown(layer), values))
        continue
    lasso, box = shape(origin, pixel, LASSO), shape(origin, pixel, BOX)
    inside, boxed = holds(lasso, layer), holds(box, layer)
    zone = map_zone.condition(lasso)
    for label, parts, kept in (
            ("a zone alone", [zone], inside),
            ("a zone and a range", ['"@1" >= 3.0', '"@1" <= 8.0', zone], inside & (values >= 3) & (values <= 8)),
            ("two zones", [zone, map_zone.condition(box)], inside & boxed),
            ("a zone with nothing in the range", ["1 = 0", zone], inside & False)):
        text = raster_filter.joined(parts)
        check(f"{name}: {label} is written", layer_filter.put(layer, text), text)
        wanted = np.where(kept, values, np.nan)
        found = shown(layer)
        check(f"{name}: {label} keeps the pixels whose centre it holds", same(found, wanted),
              f"{int((~np.isnan(found)).sum())} for {int((~np.isnan(wanted)).sum())}, "
              f"{int((np.isnan(found) != np.isnan(wanted)).sum())} differ, crs {layer.crs().authid()!r}")
        check(f"{name}: {label} is read back to the letter", layer_filter.read(layer) == text, layer_filter.read(layer))
    check(f"{name}: the layer keeps its extent and its size", (layer.width(), layer.height()) == (60, 40), layer.extent())
    beside = [(80, 5), (90, 5), (90, 15)]
    layer_filter.put(layer, map_zone.condition(shape(origin, pixel, beside)))
    check(f"{name}: a zone beside the raster keeps nothing", np.isnan(shown(layer)).all())
    layer_filter.put(layer, "")
    check(f"{name}: taken away, the raster is the one of the user",
          layer.source() == source and layer.providerType() == "gdal" and same(shown(layer), values))

# --- classes
layer, values = raster("classes", 2154, (650000.0, 6860000.0), (1.0, 1.0), kind=gdal.GDT_Byte)
lasso = shape((650000.0, 6860000.0), (1.0, 1.0), LASSO)
text = raster_filter.joined(['"@1" IN (1, 3)', map_zone.condition(lasso)])
layer_filter.put(layer, text)
kept = holds(lasso, layer) & np.isin(values, (1, 3))
check("classes and a zone", same(shown(layer), np.where(kept, values, np.nan)) and layer_filter.read(layer) == text)
found = shown(layer, 30, 20)
check("drawn at half its size, about as many pixels are left", abs((~np.isnan(found)).sum() * 4 - kept.sum()) < 0.3 * kept.sum(),
      ((~np.isnan(found)).sum() * 4, kept.sum()))

# --- the cache, and the project opened again
held = [entry for entry in cache.entry_sizes() if entry.startswith("zone")]
cache.collect_garbage([layer.source()])
left = [entry for entry in cache.entry_sizes() if entry.startswith("zone")]
check("the raster of the zone in use stays in the cache, the others go", len(held) > 1 and len(left) == 1, (held, left))
check("the layer still reads it", same(shown(layer), np.where(kept, values, np.nan)))
snapshot = snapshots.take_snapshot(layer, layer_filter.LayerKind.RASTER)
check("what the project keeps holds the zone", json.loads(snapshot.selection)["zones"] == [lasso], snapshot.selection)
again = QgsRasterLayer(snapshot.base_source, "classes", snapshot.base_provider)
check("made again when the project opens", jobs.apply_stored_selection(again, snapshot) is not None
      and same(shown(again), np.where(kept, values, np.nan)) and layer_filter.read(again) == text)
layer_filter.put(layer, "")
cache.collect_garbage([again.source()])
check("the second layer still reads it", same(shown(again), np.where(kept, values, np.nan)))

# --- the polygons a cross filter makes of it
chosen = raster_filter.selection(raster_filter.joined(['"@1" >= 1', '"@1" <= 3', map_zone.condition(lasso)]))
job = jobs.RasterSourceJob(layer, chosen, filter_source=False)
polygons = job._raw_geometry(lambda: False)
wanted = QgsGeometry.fromWkt(lasso)
check("the polygons made of it stay in the zone", not polygons.isEmpty() and polygons.difference(wanted.buffer(0.01, 4)).area() < 0.01,
      polygons.area())
job.release()

# --- a zone drawn on the map
layer, values = raster("drawn", 2154, (650000.0, 6860000.0), (0.5, 0.5), size=(800, 600))
web = QgsCoordinateReferenceSystem("EPSG:3857")
to_map = lambda shape: adapter and importlib.import_module(
    PACKAGE + ".adapters.qgis.coverage_layers.geometry_tools").transform_geometry(shape, layer.crs(), web)
extent = QgsRectangle(650050, 6859750, 650250, 6859900)
text, area = zoned.zone_text(to_map(QgsGeometry.fromRect(extent)), web, layer)
drawn = QgsGeometry.fromWkt(text)
check("a zone drawn in the CRS of the map is that of the layer", drawn.symDifference(
    QgsGeometry.fromRect(extent)).area() < 20 and abs(area - 30000) < 60, (text, area))
check("written with no more decimals than its pixels need", len(text) < 400 and map_zone.shape_of(map_zone.condition(text)) == text, text)
bow = QgsGeometry.fromWkt("POLYGON((650050 6859750, 650250 6859900, 650250 6859750, 650050 6859900, 650050 6859750))")
text, area = zoned.zone_text(bow, layer.crs(), layer)
check("a line that crosses itself makes two parts", abs(area - 15000) < 30 and map_zone.shape_of(map_zone.condition(text)) == text,
      (text, area))
check("and cuts the raster", layer_filter.put(layer, map_zone.condition(text))
      and abs((~np.isnan(shown(layer))).sum() * 0.25 - 15000) < 60, (~np.isnan(shown(layer))).sum() * 0.25)
layer_filter.put(layer, "")
turns = [(650200 + (100 + 20 * math.sin(k / 3)) * math.cos(k * math.tau / 9000),
          6859850 + (100 + 20 * math.sin(k / 3)) * math.sin(k * math.tau / 9000)) for k in range(9000)]
text, area = zoned.zone_text(QgsGeometry.fromPolygonXY([[QgsPointXY(*point) for point in turns + turns[:1]]]),
                             layer.crs(), layer)
check("a very long line is drawn with fewer points", 0 < len(text) <= zoned.MOST_TEXT == map_zone.MAX_TEXT
      and abs(area - math.pi * 100 * 100) < 4000, (len(text), area))
check("a zone beside the layer is none", zoned.zone_text(QgsGeometry.fromRect(QgsRectangle(0, 0, 10, 10)), layer.crs(),
                                                         layer) == ("", None))
degrees, _values = raster("drawn_degrees", 4326, (2.3456789, 48.8765432), (0.00001, 0.00001), size=(100, 100))
text, area = zoned.zone_text(QgsGeometry.fromRect(QgsRectangle(2.3459, 48.8758, 2.3464, 48.8762)), degrees.crs(), degrees)
check("in degrees, as fine as the pixels", QgsGeometry.fromWkt(text).symDifference(
    QgsGeometry.fromRect(QgsRectangle(2.3459, 48.8758, 2.3464, 48.8762))).area() < 1e-11 and 1500 < area < 1800, (text, area))

# --- a large raster
path = str(WORK / "large.tif")
made = gdal.GetDriverByName("GTiff").Create(path, 20000, 20000, 1, gdal.GDT_Byte, ["SPARSE_OK=TRUE", "TILED=YES"])
made.SetGeoTransform((650000, 0.5, 0, 6860000, 0, -0.5))
reference = osr.SpatialReference()
reference.ImportFromEPSG(2154)
made.SetProjection(reference.ExportToWkt())
made = None
large = QgsRasterLayer(path, "large", "gdal")
for side in (500, 9000):
    began = time.monotonic()
    layer_filter.put(large, map_zone.condition(QgsGeometry.fromRect(
        QgsRectangle(650400, 6859900 - side, 650400 + side, 6859900)).asWkt(1)))
    spent = time.monotonic() - began
    check(f"a zone of {side} m in a raster of 400 million pixels ({spent:.2f} s)", spent < 6)
began = time.monotonic()
text = layer_filter.read(large)
layer_filter.put(large, raster_filter.joined(['"@1" >= 0'] + raster_filter.conjuncts(text)))
check("a range moved in the same zone does not draw it again", time.monotonic() - began < 1, time.monotonic() - began)

print(f"{len(FAILED)} failed" if FAILED else "All passed", flush=True)
QgsProject.instance().clear()
cache.purge_session()
os._exit(1 if FAILED else 0)
