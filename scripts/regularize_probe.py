# -*- coding: utf-8 -*-
"""Exploratory (2026-12-16, no rule set before): right angles given to the outlines of sam_precision_bench.py, box prompt."""
import json, sys
import numpy as np, geopandas as gpd, shapely
from buildingregulariser import regularize_geodataframe
rows = [r for r in json.load(open('out_tiny.json')) if r['model'] == 'tiny_q' and r['zoom'] == 1 and r['box_wkb']]
T = {}
for z in {r['zone'] for r in rows}:
    g = gpd.read_file(f'zones/{z}_buildings.geojson').set_crs(2154, allow_override=True); g['geometry'] = shapely.force_2d(g.geometry.values); g = g.explode(index_parts=False)
    for c, q in zip(g.cleabs, g.geometry): T.setdefault((z, c), []).append(q)
iou = lambda a, b: a.intersection(b).area/a.union(b).area
def big(g): return max(shapely.get_parts(g), key=lambda p: p.area)
raw = [big(shapely.from_wkb(r['box_wkb'])) for r in rows]; truth = [max(T[r['zone'], r['id']], key=lambda q, a=a: q.intersection(a).area) for r, a in zip(rows, raw)]
def haus(a, b): return shapely.hausdorff_distance(a.exterior, b.exterior, densify=.1)
def line(n, G): print(f"{n}: IoU {np.median([iou(a, b) for a, b in zip(G, truth)]):.3f} hausdorff m {np.median([haus(a, b) for a, b in zip(G, truth)]):.2f} vertices {np.median([len(a.exterior.coords)-1 for a in G]):.0f} (BD TOPO {np.median([len(a.exterior.coords)-1 for a in truth]):.0f}) losers {np.mean([iou(a, b) < iou(c, b)-.05 for a, b, c in zip(G, truth, raw)]):.0%}")
line('raw', raw)
line('simplify 0.5 m', [a.simplify(.5) for a in raw]); line('simplify 1 m', [a.simplify(1.) for a in raw])
for kw in (dict(simplify_tolerance=.5, parallel_threshold=1.), dict(simplify_tolerance=1., parallel_threshold=2.)):
    g = regularize_geodataframe(gpd.GeoDataFrame({'k': range(len(raw))}, geometry=raw, crs=2154), **kw)  # rows may come back in another order
    back = {}
    for k, a in zip(g.k, g.geometry):
        if a is not None and not a.is_empty: back[k] = big(a)
    print(len(raw) - len(back), 'lost'); line(f'regularised {kw}', [back.get(i, r) for i, r in enumerate(raw)])
