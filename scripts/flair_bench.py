# -*- coding: utf-8 -*-
"""FLAIR (IGN, 15 classes, RGB, ONNX on the CPU) as the detector FilterMate lacks: buildings and pools of a whole raster.

Pre-registered 2026-12-16, before any run, on the zones of scripts/flair_bench_data.py (A: estavar, tournefeuille,
castelnau ; B: luynes, mougins, stmedard), 1 km2 at 20 cm:

- variants: plain = tiles of 512, the middle 384 kept ; tta = the same, probabilities averaged over the 4 flips ;
  sam = each building component of "plain" drawn again by SAM 2.1 tiny int8 from its box and its inner point.
- truth: BD TOPO buildings of at least 20 m2, merged where they touch ; OSM pools (incomplete: their recall is read,
  their precision is a floor).
- an object found = a component of at least 20 m2 (pools 8 m2), opened by one pixel, holes filled ; right when its IoU
  with a block is at least 0.5, one to one.
- FLAIR is WORTH A LOT of its own when, on B (the three zones pooled), precision and recall on buildings are both at least 0.50
  (the similar objects of SAM: 0.36 and 0.32 on their own bench). tta or sam is adopted when F1 on B gains at least 0.02.
"""
import json, sys, time
import numpy as np, rasterio, geopandas as gpd, onnxruntime as ort, shapely
from rasterio.features import rasterize, shapes
from scipy import ndimage as ndi
from shapely.geometry import shape
sys.argv, args = sys.argv[:1], sys.argv[1:]
ZDIR, FLAIR, MDIR, OUT = args
ZONES = {'A': ['estavar', 'tournefeuille', 'castelnau'], 'B': ['luynes', 'mougins', 'stmedard']}
o = ort.SessionOptions(); o.intra_op_num_threads = 8
net = ort.InferenceSession(FLAIR, o, providers=['CPUExecutionProvider'])
DEAD = [14, 15, 16, 18]  # 1-based 15, 16, 17, 19 of the model card
def soft(x):
    z = net.run(None, {'image': x})[0]; z[:, DEAD] = -1e9; z -= z.max(1, keepdims=True); e = np.exp(z); return (e/e.sum(1, keepdims=True))[0]
def infer(img, tta):
    _, h, w = img.shape; pad = np.pad(img, ((0, 0), (64, 512), (64, 512)), 'reflect').astype(np.float32); cls = np.zeros((h, w), np.uint8)
    for r in range(0, h, 384):
        for c in range(0, w, 384):
            t = pad[:, r:r+512, c:c+512][None]; p = soft(t)
            if tta:
                for ax in ((3,), (2,), (2, 3)): p = p + np.flip(soft(np.ascontiguousarray(np.flip(t, ax))), tuple(a-1 for a in ax))
            k = p.argmax(0)[64:448, 64:448][:h-r, :w-c]; cls[r:r+k.shape[0], c:c+k.shape[1]] = k
    return cls
def objects(mask, tr, least):
    m = ndi.binary_fill_holes(ndi.binary_opening(mask, iterations=1))
    return [g for g in (shape(s).simplify(.1).buffer(0) for s, _ in shapes(m.astype(np.uint8), mask=m, transform=tr)) if g.area >= least]
def match(found, truth, t=.5):
    tree = shapely.STRtree(truth); cand = []
    for i, g in enumerate(found):
        for j in tree.query(g):
            a = g.intersection(truth[j]).area; v = a/(g.area+truth[j].area-a)
            if v >= t: cand.append((v, i, j))
    si, sj, vs = set(), set(), []
    for v, i, j in sorted(cand, reverse=True):
        if i not in si and j not in sj: si.add(i); sj.add(j); vs.append(v)
    return len(vs), vs
def truth_of(path, least, box):
    g = gpd.read_file(path).set_crs(2154, allow_override=True); u = shapely.union_all(shapely.make_valid(shapely.force_2d(g.geometry.values)))
    return [p for p in shapely.get_parts(u) if p.geom_type == 'Polygon' and p.area >= least and p.within(box)]
import importlib.util
def sam_model():
    src = open(__file__.replace('flair_bench', 'sam_precision_bench')).read().split('def iou(')[0].replace("ZDIR, MDIR, OUT = sys.argv[1:4]", f"MDIR = {MDIR!r}").replace("PLAN = [tuple(p.split(':')) for p in sys.argv[4].split(',')]", 'PLAN = []')
    ns = {}; exec(src, ns); return ns['Model']('tiny_q'), ns['upsample']
sam, upsample = sam_model(); res = []
def refine(found, img, tr):
    out, (_, h, w) = [], img.shape; left, top, cell = tr.c, tr.f, tr.a; cache = {}
    for g in found:
        b = g.bounds; c, r = ((b[0]+b[2])/2-left)/cell, (top-(b[1]+b[3])/2)/cell
        if max(b[2]-b[0], b[3]-b[1])/cell > 700: out.append(g); continue
        c0, r0 = (int(min(max(round((v-512)/256)*256, 0), n-1024)) for v, n in ((c, w), (r, h)))
        if (c0, r0) not in cache: cache[c0, r0] = sam.embed(img[:, r0:r0+1024, c0:c0+1024].transpose(1, 2, 0))
        p = shapely.maximum_inscribed_circle(g, .5).coords[0]; px = lambda x, y: ((x-left)/cell-c0, (top-y)/cell-r0)
        a, z = px(b[0], b[3]), px(b[2], b[1]); m, s = sam.predict(cache[c0, r0], [px(*p)], (*a, *z)); mk = upsample(m[int(np.argmax(s))], 1024) > 0
        t = rasterio.Affine(cell, 0, left+c0*cell, 0, -cell, top-r0*cell); parts = [shape(q).simplify(.1).buffer(0) for q, _ in shapes(mk.astype(np.uint8), mask=mk, transform=t)]
        parts = [q for q in parts if q.area >= 20 and q.intersects(g)]; out.append(max(parts, key=lambda q: q.intersection(g).area) if parts else g)
    return out
for zset, zones in ZONES.items():
    for zone in zones:
        with rasterio.open(f'{ZDIR}/{zone}_ortho.tif') as s: img, tr, box = s.read((1, 2, 3)), s.transform, shapely.box(*s.bounds)
        B = truth_of(f'{ZDIR}/{zone}_buildings.geojson', 20, box); P = truth_of(f'{ZDIR}/{zone}_pools.geojson', 8, box)
        ref = rasterize(B, out_shape=img.shape[1:], transform=tr).astype(bool)
        for variant in ('plain', 'tta'):
            t0 = time.time(); cls = infer(img, variant == 'tta'); sec = time.time()-t0; np.save(f'{ZDIR}/{zone}_{variant}.npy', cls)
            bm = cls == 0; F = objects(bm, tr, 20); Q = objects(cls == 12, tr, 8)
            sets = [(variant, F, sec)]
            if variant == 'plain': t0 = time.time(); R = refine(F, img, tr); sets.append(('sam', R, time.time()-t0))
            for name, f, sc in sets:
                n, v = match(f, B); row = dict(set=zset, zone=zone, variant=name, seconds=round(sc), found=len(f), truth=len(B), right=n, median_iou=round(float(np.median(v)), 3))
                if name != 'sam':
                    row['pixel_iou'] = round(float((bm & ref).sum()/(bm | ref).sum()), 3); k, _ = match(Q, P, .3); row.update(pools_found=len(Q), pools_truth=len(P), pools_right=k)
                res.append(row); print(json.dumps(row), flush=True); json.dump(res, open(OUT, 'w'))
for zset in ZONES:
    for v in ('plain', 'tta', 'sam'):
        r = [x for x in res if x['set'] == zset and x['variant'] == v]; a, f, t = (sum(x[k] for x in r) for k in ('right', 'found', 'truth'))
        print(zset, v, 'precision %.3f recall %.3f F1 %.3f' % (a/f, a/t, 2*a/(f+t)))
