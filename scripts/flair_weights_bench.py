# -*- coding: utf-8 -*-
"""Which FLAIR weights the detector by class ships: FLAIR-INC U-Net resnet34 (98 MB) or FLAIR-HUB swin-tiny UPerNet.

Written 2026-12-16 before any run of FLAIR-HUB. Zones, tiles (512, the middle 384 kept), truth and objects of flair_bench.py
(A: estavar, tournefeuille, castelnau ; B: luynes, mougins, stmedard), read with three figures:
  F1       buildings of at least 20 m2 found at an IoU of 0.5 with BD TOPO, zones pooled
  outline  median IoU of the building found under the pole of each roof of scripts/truth (0 when there is none)
  pools    F1 of the pools against OpenStreetMap, IoU 0.3 (OSM is incomplete: compares the two, says no quality)

FLAIR-HUB is taken when, on B, its F1 on buildings is at least that of FLAIR-INC - 0.01, its outline at least that of
FLAIR-INC - 0.01, one of the two gains at least 0.02, and a km2 takes at most three times as long. FLAIR-INC otherwise.

Result (same day), on B: FLAIR-INC F1 0.595 (precision 0.608, recall 0.583), outline 0.485, pools 0.402, 119 s; FLAIR-HUB F1 0.638
(0.673, 0.607), outline 0.516, pools 0.473, 177 s. FLAIR-HUB is taken. On A: F1 0.730 and 0.749, pools 0.723 and 0.812.

argv: zones folder, roofs.geojson, inc.onnx, hub.onnx, output json
"""
import json
import sys
import time

import geopandas as gpd
import numpy as np
import onnxruntime as ort
import rasterio
import shapely
from rasterio.features import shapes
from scipy import ndimage as ndi
from shapely.geometry import Point, shape

ZDIR, ROOFS, INC, HUB, OUT = sys.argv[1:]
ZONES = {'A': ['estavar', 'tournefeuille', 'castelnau'], 'B': ['luynes', 'mougins', 'stmedard']}
# name: file, the logits never trained, the index of the pools
MODELS = {'inc': (INC, [14, 15, 16, 18], 12), 'hub': (HUB, [15, 16, 17, 18], 2)}


def classes(net, dead, image):
    _, h, w = image.shape
    pad = np.pad(image, ((0, 0), (64, 512), (64, 512)), 'reflect').astype(np.float32)
    out = np.zeros((h, w), np.uint8)
    for r in range(0, h, 384):
        for c in range(0, w, 384):
            z = net.run(None, {'image': pad[:, r:r + 512, c:c + 512][None]})[0][0]
            z[dead] = -1e9
            k = z.argmax(0)[64:448, 64:448][:h - r, :w - c]
            out[r:r + k.shape[0], c:c + k.shape[1]] = k
    return out


def objects(mask, transform, least):
    mask = ndi.binary_fill_holes(ndi.binary_opening(mask, iterations=1))
    found = (shape(s).simplify(.1).buffer(0) for s, _ in shapes(mask.astype(np.uint8), mask=mask, transform=transform))
    return [g for g in found if g.area >= least]


def right(found, truth, least):
    tree, pairs = shapely.STRtree(truth), []
    for i, g in enumerate(found):
        for j in tree.query(g):
            shared = g.intersection(truth[j]).area
            if shared / (g.area + truth[j].area - shared) >= least:
                pairs.append((shared / (g.area + truth[j].area - shared), i, j))
    a, b = set(), set()
    for _v, i, j in sorted(pairs, reverse=True):
        if i not in a and j not in b:
            a.add(i), b.add(j)
    return len(a)


def truth_of(path, least, box):
    g = gpd.read_file(path).set_crs(2154, allow_override=True)
    merged = shapely.union_all(shapely.make_valid(shapely.force_2d(g.geometry.values)))
    return [p for p in shapely.get_parts(merged) if p.geom_type == 'Polygon' and p.area >= least and p.within(box)]


roofs = gpd.read_file(ROOFS).set_crs(2154, allow_override=True)
roofs = roofs[roofs.geometry.notna() & ~roofs.geometry.is_empty]
options = ort.SessionOptions()
options.intra_op_num_threads = 4  # as the plugin (sam_model.MAX_THREADS)
rows = []
for name, (path, dead, pool) in MODELS.items():
    net = ort.InferenceSession(path, options, providers=['CPUExecutionProvider'])
    for zset, zones in ZONES.items():
        for zone in zones:
            with rasterio.open(f'{ZDIR}/{zone}_ortho.tif') as src:
                image, transform, box = src.read((1, 2, 3)), src.transform, shapely.box(*src.bounds)
            started = time.time()
            out = classes(net, dead, image)
            seconds = time.time() - started
            np.save(f'{ZDIR}/{zone}_{name}.npy', out)
            buildings, pools = truth_of(f'{ZDIR}/{zone}_buildings.geojson', 20, box), truth_of(f'{ZDIR}/{zone}_pools.geojson', 8, box)
            found, water = objects(out == 0, transform, 20), objects(out == pool, transform, 8)
            outline = []
            for roof in roofs[roofs.zone == zone].geometry:
                pole = Point(shapely.maximum_inscribed_circle(roof, .1).coords[0])
                under = [g for g in found if g.contains(pole)]
                shared = under[0].intersection(roof).area if under else 0.
                outline.append(shared / (under[0].area + roof.area - shared) if under else 0.)
            row = dict(model=name, set=zset, zone=zone, seconds=round(seconds), found=len(found), truth=len(buildings),
                       right=right(found, buildings, .5), outline=[round(v, 3) for v in outline],
                       pools_found=len(water), pools_truth=len(pools), pools_right=right(water, pools, .3))
            rows.append(row)
            print({k: v for k, v in row.items() if k != 'outline'}, 'outline', round(float(np.median(outline)), 3), flush=True)
            json.dump(rows, open(OUT, 'w'))
for zset in ZONES:
    for name in MODELS:
        part = [r for r in rows if r['set'] == zset and r['model'] == name]
        total = {k: sum(r[k] for r in part) for k in ('found', 'truth', 'right', 'pools_found', 'pools_truth', 'pools_right', 'seconds')}
        outline = [v for r in part for v in r['outline']]
        print(zset, name, 'precision %.3f recall %.3f F1 %.3f' % (
            total['right'] / total['found'], total['right'] / total['truth'], 2 * total['right'] / (total['found'] + total['truth'])),
            'outline %.3f (n=%d, none %.0f%%)' % (np.median(outline), len(outline), 100 * np.mean([v == 0 for v in outline])),
            'pools F1 %.3f' % (2 * total['pools_right'] / max(1, total['pools_found'] + total['pools_truth'])), total['seconds'], 's')
