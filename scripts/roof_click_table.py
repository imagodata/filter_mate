# -*- coding: utf-8 -*-
"""What a click can be told apart by (score, stability, size, the mask its own box gives back): a table, no rule.

SAM against the roofs drawn on the image (scripts/truth/README.md holds the rule, written before the drawing)."""
import json, os, sys, time
import numpy as np, rasterio, geopandas as gpd, shapely
from rasterio.transform import from_origin
from rasterio.windows import from_bounds
from shapely.geometry import Point
sys.argv, ARGS = [sys.argv[0], sys.argv[1], sys.argv[2], os.devnull, ''], sys.argv
SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sam_precision_bench.py'), encoding='utf-8').read()
SRC = SRC.split('\nrows = []')[0].replace("PLAN = [tuple(p.split(':')) for p in sys.argv[4].split(',')]", 'PLAN = []')
exec(compile(SRC, 'sam_precision_bench.py', 'exec'))
TRUTH, OUT, NAMES = ARGS[3], ARGS[4], ARGS[5].split(',')
B = ZONES['B']; g = gpd.read_file(TRUTH).set_crs(2154, allow_override=True); g = g[g.geometry.notna() & ~g.geometry.is_empty]
R = np.random.default_rng(0); loose = {k: R.uniform(-.5, 1.5, 4) for k in sorted(g.key)}
def boxonly(model, emb, bx):
    f = dict(emb); f['input_points'] = np.zeros((1, 1, 0, 2), np.float32); f['input_labels'] = np.zeros((1, 1, 0), np.int64); f['input_boxes'] = np.array([[bx]], np.float32)
    s, m = model.d.run(['iou_scores', 'pred_masks'], f); return m[0, 0], s[0, 0]
rows = []; model = Model('tiny_q')
for zone, part in g.groupby('zone'):
    with rasterio.open(f'{ZDIR}/{zone}_ortho.tif') as src:
        for _, f in part.iterrows():
            t = f.geometry; n = model.size; c = src.res[0]; w = c*n; pole = shapely.maximum_inscribed_circle(t, .1).coords[0]
            # the pole, and two clicks a person could make: anywhere at 1 m inside the edge
            inner = t.buffer(-1); clicks = [pole]; rr = np.random.default_rng(len(rows))
            while len(clicks) < 3 and not inner.is_empty:
                q = Point(rr.uniform(t.bounds[0], t.bounds[2]), rr.uniform(t.bounds[1], t.bounds[3]))
                if inner.contains(q): clicks.append((q.x, q.y))
            for j, p in enumerate(clicks):
                x0 = src.bounds.left+round((p[0]-w/2-src.bounds.left)/c)*c; y1 = src.bounds.top-round((src.bounds.top-p[1]-w/2)/c)*c
                rgb = src.read((1, 2, 3), window=from_bounds(x0, y1-w, x0+w, y1, src.transform), boundless=True).transpose(1, 2, 0)[:n, :n]
                tr = from_origin(x0, y1, c, c); emb = model.embed(rgb); pix = [((p[0]-x0)/c, (y1-p[1])/c)]
                def cands(bx):
                    m, sc = model.predict(emb, pix, bx); o = []
                    for x, s in zip(m, sc):
                        u = upsample(x, n); q = geom(u > 0, tr, c, Point(p)); hi, lo = (u > 1).sum(), (u > -1).sum()
                        o.append(dict(score=round(float(s), 4), stability=round(float(hi/max(1, lo)), 4), area=round(q.area, 1) if q is not None else 0.,
                                      iou=round(iou(q, t), 4) if q is not None else 0., g=q))
                    return o
                first = cands(None)
                for a in first:
                    if a['g'] is None: a['again'] = None; continue
                    b = a['g'].bounds; z = cands(((b[0]-x0)/c, (y1-b[3])/c, (b[2]-x0)/c, (y1-b[1])/c)); k = max(z, key=lambda v: v['score'])
                    a['again'] = dict(score=k['score'], stability=k['stability'], area=k['area'], iou=k['iou'], same=round(iou(k['g'], a['g']), 4) if k['g'] is not None else 0.)
                    a['solid'] = round(a['g'].area/a['g'].minimum_rotated_rectangle.area, 4)
                for a in first: a.pop('g')
                rows.append(dict(set='B' if zone in B else 'A', zone=zone, key=f.key, click=j, area=round(t.area), masks=first))
    print(zone, len(rows), flush=True)
json.dump(rows, open(OUT, 'w'))
