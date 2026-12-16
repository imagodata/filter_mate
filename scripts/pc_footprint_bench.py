# -*- coding: utf-8 -*-
"""The footprint of a class read by PDAL in cells of 0.5 m against the shipped one (QGIS identify, cells of 1 or 2 m).

Pre-registered 2026-12-16, before any run on the deciding tiles.

- Tiles of LiDAR HD, class 6 (buildings). A (explore): the Cerdagne tile of the test project, already read by
  scripts/lidar_probe.py. B (decide): the tiles of luynes, mougins, stmedard (scripts/lidar_tiles.py), never opened before.
- Truth: the buildings of BD TOPO merged into blocks, at least 20 m2, wholly inside the tile. It lies on the walls, the
  points on the roofs: both readings carry the same error. The roofs drawn on the orthophoto are no truth here (lean).
- shipped: point_cloud_objects.class_footprint as it is. pdal05c1 / pdal05c2: points counted in cells of 0.5 m by
  readers.copc + filters.expression + writers.gdal, gaps closed by 1 or 2 cells, shrunk back as the shipped one.
- Parts of at least 20 m2, holes filled. A block is found when one part overlaps it at an IoU of 0.5 or more.
- c1 or c2 is chosen on A alone (best F1). It is ADOPTED when, over the blocks of B taken together, its F1 is at least
  0.05 above the shipped one, and on no tile of B more than 0.02 under it.
- Reported beside: seconds, median IoU of the blocks.

Usage, in an image of QGIS: pc_footprint_bench.py <folder>, holding <tile>.copc.laz, <tile>_bdtopo.geojson, <tile>_6.tif
(made outside by PDAL: the image has none).
"""
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.environ.get('FM_PARENT', '/plugins'))
from osgeo import gdal, ogr  # noqa: E402
from qgis.core import QgsApplication, QgsGeometry, QgsSpatialIndex, QgsFeature, QgsVectorLayer  # noqa: E402

gdal.UseExceptions()
app = QgsApplication([], False)
app.initQgis()
from filter_mate.adapters.qgis.coverage_layers import point_cloud_objects as objects  # noqa: E402
from filter_mate.adapters.qgis.coverage_layers.geometry_tools import dilate_mask, mask_to_geometry, shrink_back  # noqa: E402
from filter_mate.adapters.qgis.coverage_layers.point_cloud_footprint import open_point_cloud  # noqa: E402
from filter_mate.adapters.qgis.coverage_layers.raster_adapter import geometry_parts  # noqa: E402

FOLDER = sys.argv[1]
TILES = {'A': ['cerdagne'], 'B': ['luynes', 'mougins', 'stmedard']}


def blocks(tile, box):
    layer = QgsVectorLayer(f'{FOLDER}/{tile}_bdtopo.geojson', tile, 'ogr')
    merged = QgsGeometry.unaryUnion([f.geometry().makeValid() for f in layer.getFeatures()])
    inner = QgsGeometry.fromRect(box.buffered(-2))
    return [p for p in map(objects.filled_part, geometry_parts(merged)) if p.area() >= 20 and p.within(inner)]


def read(parts, truth):
    parts = [objects.filled_part(p) for p in parts]
    parts = [p for p in parts if p.area() >= 20]
    index, best = QgsSpatialIndex(), []
    for i, p in enumerate(parts):
        f = QgsFeature(i)
        f.setGeometry(p)
        index.addFeature(f)
    used = set()
    for t in truth:
        top, at = 0., None
        for i in index.intersects(t.boundingBox()):
            inter = parts[i].intersection(t).area()
            v = inter / (parts[i].area() + t.area() - inter)
            if v > top:
                top, at = v, i
        best.append(top)
        if top >= .5:
            used.add(at)
    # a part outside every block inside the tile still counts as found wrongly; those crossing the side are left out
    return dict(found=len(parts), truth=len(truth), hits=len(used), recall=sum(b >= .5 for b in best), iou=float(np.median(best)))


def f1(r):
    p, q = r['hits'] / max(1, r['found']), r['recall'] / max(1, r['truth'])
    return 2 * p * q / max(1e-9, p + q), p, q


out = {}
for group, tiles in TILES.items():
    for tile in tiles:
        path = f'{FOLDER}/{tile}.copc.laz'
        if not os.path.exists(f'{FOLDER}/{tile}_6.tif'):
            print('missing', tile)
            continue
        layer = open_point_cloud(path, tile, 'copc')
        truth, inner = blocks(tile, layer.extent()), QgsGeometry.fromRect(layer.extent().buffered(-2))
        started = time.perf_counter()
        shipped = objects.class_footprint(layer, 6)
        spent = time.perf_counter() - started
        rows = {'shipped': (shipped.geometry, spent, shipped.cell_size)}
        source = gdal.Open(f'{FOLDER}/{tile}_6.tif')
        occupied, gt = np.nan_to_num(source.ReadAsArray()).astype('int64') % 65535 > 0, source.GetGeoTransform()
        occupied = np.pad(occupied, 4)
        gt = (gt[0] - 4 * gt[1], gt[1], 0., gt[3] + 4 * gt[1], 0., gt[5])
        for close in (1, 2):
            started = time.perf_counter()
            grid = shrink_back(dilate_mask(occupied, close), occupied, close)
            rows[f'pdal05c{close}'] = (mask_to_geometry(grid, gt, layer.crs().toWkt(), simplify_tolerance=gt[1] * .5),
                                       time.perf_counter() - started, gt[1])
        for name, (geometry, spent, cell) in rows.items():
            r = read([p for p in geometry_parts(geometry) if p.within(inner)], truth)
            r.update(group=group, seconds=round(spent, 1), cell=cell)
            out[f'{tile}/{name}'] = r
            f, p, q = f1(r)
            print(f"{group} {tile:9s} {name:9s} cell {cell:.1f} {spent:5.1f}s found {r['found']:5d} blocks {r['truth']:5d} "
                  f"F1 {f:.3f} precision {p:.3f} recall {q:.3f} median IoU {r['iou']:.3f}", flush=True)
for group in TILES:
    for name in ('shipped', 'pdal05c1', 'pdal05c2'):
        rs = [r for k, r in out.items() if k.endswith('/' + name) and r['group'] == group]
        if rs:
            f, p, q = f1({k: sum(r[k] for r in rs) for k in ('found', 'truth', 'hits', 'recall')})
            print(f'{group} all {name:9s} F1 {f:.3f} precision {p:.3f} recall {q:.3f}')
json.dump(out, open(f'{FOLDER}/footprint.json', 'w'))
