# -*- coding: utf-8 -*-
"""In a real QGIS with its PDAL: the class footprint as the plugin reads it now, and a clicked object at 0.5 m against 1 m.

Click rule, set 2026-12-16 before any run: 20 blocks of BD TOPO a tile (50 to 2000 m2, every k-th by position), clicked at
their pole. Cells of 0.5 m are ADOPTED for the click when, over the 60 blocks of luynes, mougins and stmedard, the median
IoU gains at least 0.02, at most 10 % lose more than 0.05, and the median click stays under 3 s. Cerdagne is reported.
First run, 0.5 m everywhere: 0.621 -> 0.668, none loses, 0.83 s (4.5 s at most): adopted. But a click in a forest took up
to 9 s, so the plugin now reads 0.5 m in the first window only (clicked_object), which is what is read below, with the
same blocks and the same rule; 12 clicks at random on the high vegetation of two tiles give the time.

argv: plugins folder, data folder, output json.
"""
import json
import os
import random
import statistics as st
import sys
import time

PLUGINS, FOLDER, OUT = sys.argv[1:4]
sys.path.insert(0, PLUGINS)
from qgis.core import QgsApplication, QgsGeometry, QgsVectorLayer  # noqa: E402

app = QgsApplication([], False)
app.initQgis()
from filter_mate.adapters.qgis.coverage_layers import pdal_cli  # noqa: E402
from filter_mate.adapters.qgis.coverage_layers import point_cloud_objects as objects  # noqa: E402
from filter_mate.adapters.qgis.coverage_layers.point_cloud_footprint import open_point_cloud  # noqa: E402
from filter_mate.adapters.qgis.coverage_layers.raster_adapter import geometry_parts  # noqa: E402

print('pdal', pdal_cli.find_pdal(), pdal_cli.version(), flush=True)
out = {'class': [], 'click': []}


def iou(a, b):
    if a is None or a.isEmpty():
        return 0.
    inter = a.intersection(b).area()
    return inter / (a.area() + b.area() - inter)


for tile in ('cerdagne', 'luynes', 'mougins', 'stmedard'):
    layer = open_point_cloud(os.path.join(FOLDER, f'{tile}.copc.laz'), tile, 'copc')
    for code in ((6, 5, 4, 2) if tile in ('cerdagne', 'mougins') else (6,)):
        started = time.perf_counter()
        found = objects.class_footprint(layer, code)
        row = dict(tile=tile, code=code, seconds=round(time.perf_counter() - started, 1), cell=found.cell_size,
                   parts=len(geometry_parts(found.geometry)), points=found.points_read)
        out['class'].append(row)
        print(row, flush=True)
    vector = QgsVectorLayer(os.path.join(FOLDER, f'{tile}_bdtopo.geojson'), tile, 'ogr')
    merged = QgsGeometry.unaryUnion([f.geometry().makeValid() for f in vector.getFeatures()])
    inner = QgsGeometry.fromRect(layer.extent().buffered(-70))
    blocks = [p for p in map(objects.filled_part, geometry_parts(merged)) if 50 <= p.area() <= 2000 and p.within(inner)]
    blocks.sort(key=lambda p: (round(p.boundingBox().center().x()), p.boundingBox().center().y()))
    for block in blocks[::max(1, len(blocks) // 20)][:20]:
        pole = block.poleOfInaccessibility(.25)[0].asPoint()
        row = dict(tile=tile)
        for cell in (1.0, 0.5):
            started = time.perf_counter()
            found = (objects.object_footprint(layer, pole.x(), pole.y(), 6, resolution=cell) if cell == 1.0
                     else objects.clicked_object(layer, pole.x(), pole.y(), 6))
            row[str(cell)] = [round(iou(found.geometry, block), 4), round(time.perf_counter() - started, 2)]
        out['click'].append(row)
    if tile in ('cerdagne', 'mougins'):
        box, draw = layer.extent(), random.Random(0)
        for _ in range(12):
            x, y = (draw.uniform(low + 80, high - 80) for low, high in ((box.xMinimum(), box.xMaximum()), (box.yMinimum(), box.yMaximum())))
            row = dict(tile=tile)
            for name, read in (('1.0', objects.object_footprint), ('0.5', objects.clicked_object)):
                started = time.perf_counter()
                found = read(layer, x, y, 5, seed_radius=5)
                row[name] = [0 if found.geometry.isEmpty() else found.resolution, round(time.perf_counter() - started, 2)]
            out.setdefault('forest', []).append(row)
    json.dump(out, open(OUT, 'w'))
for name, tiles in (('forest', ('cerdagne', 'mougins')),):
    rows = [r for r in out['forest'] if r['1.0'][0]]
    print(name, len(rows), 'seconds before', st.median(r['1.0'][1] for r in rows), max(r['1.0'][1] for r in rows), 'now',
          st.median(r['0.5'][1] for r in rows), max(r['0.5'][1] for r in rows), 'kept at 0.5 m', sum(r['0.5'][0] == .5 for r in rows))
for name, tiles in (('A', ('cerdagne',)), ('B', ('luynes', 'mougins', 'stmedard'))):
    rows = [r for r in out['click'] if r['tile'] in tiles]
    gain = [r['0.5'][0] - r['1.0'][0] for r in rows]
    print(name, len(rows), 'median IoU 1 m', st.median(r['1.0'][0] for r in rows), '0.5 m', st.median(r['0.5'][0] for r in rows),
          'lose', round(sum(g < -.05 for g in gain) / len(gain), 3), 'win', round(sum(g > .05 for g in gain) / len(gain), 3),
          'seconds', st.median(r['1.0'][1] for r in rows), st.median(r['0.5'][1] for r in rows), max(r['0.5'][1] for r in rows), flush=True)
os._exit(0)
