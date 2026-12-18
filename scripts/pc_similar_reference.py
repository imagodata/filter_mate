# -*- coding: utf-8 -*-
"""In a real QGIS with its PDAL: the similar objects of a clicked building, before and after the cells of 0.5 m.

Written 2026-12-16 before the run. 10 blocks of BD TOPO a tile (those of pc_click_bench.py, every other one), clicked at their
pole, ratios 0.5 to 2, shape not asked. Right: a part kept with an IoU of at least 0.5 with a block whose area is within the
same ratios of the clicked block's (one to one). Three ways:
  before   footprint read by QGIS (2 m, then 1 m), clicked object at 1 m, read again in the cells of the footprint
  reread   footprint counted by PDAL, clicked object read again in its cells by QGIS (a level of the octree)
  part     the same footprint, the clicked object as the part of it under the click
"part" stays in the plugin unless "reread" has a better mean F1 on luynes, mougins and stmedard.

Read on 30 blocks of those three: mean F1 before 0.474, reread 0.627, part 0.623 (Cerdagne, 10 blocks: 0.352, 0.537, 0.468).
"reread" is kept, by the rule. The parts of a footprint counted on every point are 3 % larger than the objects read again.

argv: plugins folder, data folder, output json.
"""
import json
import os
import statistics as st
import sys
import time

PLUGINS, FOLDER, OUT = sys.argv[1:4]
sys.path.insert(0, PLUGINS)
from qgis.core import QgsApplication, QgsGeometry, QgsSpatialIndex, QgsFeature, QgsVectorLayer  # noqa: E402

app = QgsApplication([], False)
app.initQgis()
from filter_mate.adapters.qgis.coverage_layers import point_cloud_cells as cells  # noqa: E402
from filter_mate.adapters.qgis.coverage_layers import point_cloud_objects as objects  # noqa: E402
from filter_mate.adapters.qgis.coverage_layers.point_cloud_footprint import open_point_cloud  # noqa: E402
from filter_mate.adapters.qgis.coverage_layers.raster_adapter import geometry_parts  # noqa: E402


def footprint_part(footprint, shape):
    """The part of the footprint that shares the most area with the clicked object."""
    shared = [(part.intersection(shape).area(), i, part) for i, part in enumerate(geometry_parts(footprint.geometry))
              if part.boundingBoxIntersects(shape)]
    best = max(shared, default=(0., 0, None))
    return best[2] if best[0] else None


def f1(kept, blocks, index, area):
    truth = {i for i, b in enumerate(blocks) if .5 * area <= b.area() <= 2 * area}
    pairs = []
    for k, part in enumerate(kept):
        for i in index.intersects(part.boundingBox()):
            if i in truth:
                shared = part.intersection(blocks[i]).area()
                value = shared / (part.area() + blocks[i].area() - shared)
                if value >= .5:
                    pairs.append((value, k, i))
    used, right = (set(), set()), 0
    for _value, k, i in sorted(pairs, reverse=True):
        if k not in used[0] and i not in used[1]:
            used[0].add(k), used[1].add(i)
            right += 1
    return 2 * right / max(1, len(kept) + len(truth))


rows = []
for tile in ('cerdagne', 'luynes', 'mougins', 'stmedard'):
    layer = open_point_cloud(os.path.join(FOLDER, f'{tile}.copc.laz'), tile, 'copc')
    vector = QgsVectorLayer(os.path.join(FOLDER, f'{tile}_bdtopo.geojson'), tile, 'ogr')
    merged = QgsGeometry.unaryUnion([f.geometry().makeValid() for f in vector.getFeatures()])
    every = [p for p in map(objects.filled_part, geometry_parts(merged)) if p.area() >= 20]
    index = QgsSpatialIndex()
    for i, block in enumerate(every):
        feature = QgsFeature(i)
        feature.setGeometry(block)
        index.addFeature(feature)
    inner = QgsGeometry.fromRect(layer.extent().buffered(-70))
    blocks = [p for p in every if 50 <= p.area() <= 2000 and p.within(inner)]
    blocks.sort(key=lambda p: (round(p.boundingBox().center().x()), p.boundingBox().center().y()))
    counted, usable = objects.class_footprint(layer, 6), cells._usable_source
    cells._usable_source = lambda *a: ''
    before = objects.class_footprint(layer, 6)
    cells._usable_source = usable
    print(tile, 'density', round(layer.pointCount() / layer.extent().area(), 1), 'counted', counted.resolution,
          'before', before.resolution, flush=True)
    for block in blocks[::max(1, len(blocks) // 20)][:20:2]:
        pole = block.poleOfInaccessibility(.25)[0].asPoint()
        row = dict(tile=tile, block=round(block.area()))
        clicked = objects.clicked_object(layer, pole.x(), pole.y(), 6).geometry
        part = footprint_part(counted, clicked)
        references = {
            'before': (before, objects.object_footprint(layer, pole.x(), pole.y(), 6, resolution=before.resolution).geometry),
            'reread': (counted, objects.object_footprint(layer, pole.x(), pole.y(), 6, resolution=counted.resolution).geometry),
            'part': (counted, clicked if part is None else objects.filled_part(part))}
        for name, (footprint, shape) in references.items():
            if shape.isEmpty():
                row[name] = [0., 0]
                continue
            kept, _total = objects.similar_parts(footprint.geometry, [shape.area()], (.5, 2.))
            row[name] = [round(f1(kept, every, index, block.area()), 3), round(shape.area())]
        rows.append(row)
        print(row, flush=True)
    json.dump(rows, open(OUT, 'w'))
for name, tiles in (('A', ('cerdagne',)), ('B', ('luynes', 'mougins', 'stmedard'))):
    part = [r for r in rows if r['tile'] in tiles]
    print(name, len(part), {k: round(st.mean(r[k][0] for r in part), 3) for k in ('before', 'reread', 'part')},
          'area part / reread, median', round(st.median(r['part'][1] / max(1, r['reread'][1]) for r in part), 2), flush=True)
os._exit(0)
