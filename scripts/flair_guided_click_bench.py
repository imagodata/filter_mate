# -*- coding: utf-8 -*-
"""A click guided by FLAIR: does knowing where the building is help SAM choose?

Pre-registered 2026-12-16, after sam_precision_bench.py and flair_bench.py and before this run. Same 150 buildings, same
click, SAM 2.1 tiny int8 on the native window; the classes are the "plain" maps of flair_bench.py (buildings opened by a
pixel, holes filled). When the click falls on a FLAIR building component of at most 5000 m2:

- choose: of the three masks of the click, the one with the best IoU with that component;
- box: the click and the bounding box of that component;
- flair: the component itself, without SAM.
With no component under the click, each is the shipped answer. B has been looked at by the two benches before (the medians, not
these variants). Adopted when, on B, the median IoU gains at least 0.02 and at most 10 % of the buildings lose more than 0.05.
"""
import json, sys
src = open(__file__.replace('flair_guided_click_bench', 'sam_precision_bench')).read().split('\nrows = []')[0]
sys.argv = ['x', 'zones', 'models', 'out_guided.json', 'tiny_q:z1']; exec(src)
from scipy import ndimage as ndi
model = Model('tiny_q'); rows = []
for zset, zones in ZONES.items():
    for zone in zones:
        cls = np.load(f'{ZDIR}/{zone}_plain.npy'); lab, _ = ndi.label(ndi.binary_fill_holes(ndi.binary_opening(cls == 0))); size = np.bincount(lab.ravel()); where = ndi.find_objects(lab)
        with rasterio.open(f'{ZDIR}/{zone}_ortho.tif') as s:
            for _, f in buildings(zone, s.bounds).iterrows():
                t = f.geometry; p = shapely.maximum_inscribed_circle(t, .25).coords[0]; c, n = s.res[0], model.size
                c0, r0 = round((p[0]-s.bounds.left)/c-n/2), round((s.bounds.top-p[1])/c-n/2); x0, y1 = s.bounds.left+c0*c, s.bounds.top-r0*c
                rgb = s.read((1, 2, 3), window=from_bounds(x0, y1-n*c, x0+n*c, y1, s.transform), out_shape=(3, n, n)).transpose(1, 2, 0)
                tr = from_origin(x0, y1, c, c); emb = model.embed(rgb); pix = ((p[0]-x0)/c, (y1-p[1])/c); at = Point(p)
                m, sc = model.predict(emb, [pix], None); G = [geom(upsample(x, n) > 0, tr, c, at) for x in m]; g = dict.fromkeys(('shipped', 'choose', 'box', 'flair'), G[int(np.argmax(sc))])
                k = lab[int(r0+pix[1]), int(c0+pix[0])]; hit = bool(k and size[k]*c*c <= 5000)
                if hit:
                    sl = where[k-1]; q = lab[sl] == k; comp = geom(q, from_origin(s.bounds.left+sl[1].start*c, s.bounds.top-sl[0].start*c, c, c), c, at)
                    if comp is not None:
                        g['flair'] = comp; g['choose'] = max((x for x in G if x is not None), key=lambda x: iou(x, comp), default=g['shipped'])
                        b = (float(sl[1].start-c0), float(sl[0].start-r0), float(sl[1].stop-c0), float(sl[0].stop-r0)); b = tuple(min(max(v, 0.), float(n)) for v in b)
                        mb, sb = model.predict(emb, [pix], b); gb = geom(upsample(mb[int(np.argmax(sb))], n) > 0, tr, c, shapely.box(*comp.bounds)); g['box'] = gb if gb is not None else g['shipped']
                rows.append(dict(set=zset, zone=zone, id=f['cleabs'], area=round(t.area), hit=hit, **{v: round(iou(x, t), 4) if x is not None else 0. for v, x in g.items()}, **{v+'_shift': round(shifted(x, t), 4) if x is not None else 0. for v, x in g.items()}))
        print(zone, len(rows), flush=True); json.dump(rows, open(OUT, 'w'))
for s in 'AB':
    d = [r for r in rows if r['set'] == s]; print(s, 'clicks on a component', round(np.mean([r['hit'] for r in d]), 2))
    for v in ('shipped', 'choose', 'box', 'flair'):
        gain = np.median([r[v] for r in d])-np.median([r['shipped'] for r in d]); lose = np.mean([r[v] < r['shipped']-.05 for r in d])
        print(f"  {v}: median {np.median([r[v] for r in d]):.3f} ({gain:+.3f}) losers {lose:.0%} shift {np.median([r[v+'_shift'] for r in d]):.3f} under 0.3: {np.mean([r[v] < .3 for r in d]):.0%}", 'ADOPTED' if s == 'B' and gain >= .02 and lose <= .10 else '')
