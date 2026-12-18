# -*- coding: utf-8 -*-
"""SAM against the roofs drawn on the image (scripts/truth/README.md holds the rule, written before the drawing)."""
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
rows = []
for name in NAMES:
    model = Model(name)
    for zone, part in g.groupby('zone'):
        with rasterio.open(f'{ZDIR}/{zone}_ortho.tif') as src:
            for _, f in part.iterrows():
                t = f.geometry; p = shapely.maximum_inscribed_circle(t, .1).coords[0]; b = t.bounds; n = model.size; c = src.res[0]; w = c*n
                x0 = src.bounds.left+round((p[0]-w/2-src.bounds.left)/c)*c; y1 = src.bounds.top-round((src.bounds.top-p[1]-w/2)/c)*c
                rgb = src.read((1, 2, 3), window=from_bounds(x0, y1-w, x0+w, y1, src.transform), boundless=True).transpose(1, 2, 0)[:n, :n]
                tr = from_origin(x0, y1, c, c); s = time.time(); emb = model.embed(rgb); enc = time.time()-s
                l = loose[f.key]; lb = (b[0]-l[0], b[1]-l[1], b[2]+l[2], b[3]+l[3]); px = lambda q: ((q[0]-x0)/c, (y1-q[3])/c, (q[2]-x0)/c, (y1-q[1])/c)
                row = dict(set='B' if zone in B else 'A', zone=zone, key=f.key, status=f.status, area=round(t.area), model=name, encode=round(enc, 2))
                for key, bx, pt, anchor in (('click', None, 1, Point(p)), ('box', b, 1, shapely.box(*b)), ('loose', lb, 1, shapely.box(*b)), ('boxonly', b, 0, shapely.box(*b))):
                    m, sc = model.predict(emb, [((p[0]-x0)/c, (y1-p[1])/c)], px(bx) if bx else None) if pt else boxonly(model, emb, px(bx))
                    q = [geom(upsample(x, n) > 0, tr, c, anchor) for x in m]; v = [round(iou(a, t), 4) if a is not None else 0. for a in q]; i = int(np.argmax(sc))
                    row[key] = v[i]; row[key+'_all'] = v; row[key+'_scores'] = [round(float(a), 3) for a in sc]; row[key+'_wkb'] = [a.wkb_hex if a is not None else None for a in q]
                rows.append(row)
    json.dump(rows, open(OUT, 'w')); print(name, len(rows), flush=True)
