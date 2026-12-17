# -*- coding: utf-8 -*-
"""What limits the outline SAM draws on an orthophoto: the model, its quantization, or the size of the cell it decides on.

SAM decides its masks on a grid four times coarser than its window (256 for 1024): on a native 20-25 cm window the
outline of a roof is decided every metre. Pre-registered 2026-12-16, before any run:

- zones: 1 km squares of BD ORTHO at 20 cm. A (explore): estavar, tournefeuille, castelnau. B (decide): luynes,
  mougins, stmedard. 25 buildings of BD TOPO a zone, 50 to 2000 m2, 110 m inside, every k-th by cleabs.
- variants: model (tiny int8 = shipped, tiny fp32, base+ int8, large int8, sam3 tracker int8) x zoom (z1 = native
  cell as shipped; z2 = cell half the native one, the image enlarged; z3 = a third).
- prompts: point (pole of inaccessibility) ; box + point of the footprint (the Processing algorithm).
- measures: IoU with the footprint ; IoU after the best shift of at most 3 m (the footprint is not the roof seen from
  above: lean of the image), which judges the outline alone.
- A variant is ADOPTABLE over the shipped one when, on B, the median IoU of its prompt gains at least 0.02 and at most
  10 % of the buildings lose more than 0.05. A is reported, never used to choose a threshold.
- A zoomed window whose side is under 1.5 times the box of the footprint falls back to the zoom that holds it (a rule
  the plugin can apply to a box; for a point the same fallback uses the truth, so the point results of z2/z3 are
  slightly optimistic for large buildings: the share of fallbacks is printed).
"""
import json, os, sys, time
import numpy as np, rasterio, geopandas as gpd, onnxruntime as ort, shapely
from rasterio.enums import Resampling
from rasterio.features import rasterize, shapes
from rasterio.transform import from_origin
from rasterio.windows import from_bounds
from shapely.geometry import shape, Point
from shapely.affinity import translate

ZDIR, MDIR, OUT = sys.argv[1:4]
MODELS = {'tiny_q': ('_quantized', '_quantized'), 'tiny_fp32': ('', ''), 'baseplus_q': ('_quantized', ''),
          'large_q': ('_quantized', ''), 'sam3_q': ('_quantized', '')}
PLAN = [tuple(p.split(':')) for p in sys.argv[4].split(',')]          # model:zoom
ZONES = {'A': ['estavar', 'tournefeuille', 'castelnau'], 'B': ['luynes', 'mougins', 'stmedard']}
PER_ZONE = 25

class Model:
    def __init__(self, name):
        enc, dec = MODELS[name]; d = os.path.join(MDIR, name); o = ort.SessionOptions(); o.intra_op_num_threads = 4
        self.e = ort.InferenceSession(f'{d}/vision_encoder{enc}.onnx', o, providers=['CPUExecutionProvider'])
        self.d = ort.InferenceSession(f'{d}/prompt_encoder_mask_decoder{dec}.onnx', o, providers=['CPUExecutionProvider'])
        sam3 = name.startswith('sam3'); self.size = 1008 if sam3 else 1024
        self.mean = np.array([.5]*3 if sam3 else [.485, .456, .406], np.float32)
        self.std = np.array([.5]*3 if sam3 else [.229, .224, .225], np.float32)
    def embed(self, rgb):
        x = ((rgb.astype(np.float32)/255 - self.mean)/self.std).transpose(2, 0, 1)[None]
        return {f'image_embeddings.{i}': v for i, v in enumerate(self.e.run(None, {'pixel_values': x}))}
    def predict(self, emb, pts, box):
        f = dict(emb); f['input_points'] = np.array([[pts]], np.float32); f['input_labels'] = np.ones((1, 1, len(pts)), np.int64)
        f['input_boxes'] = np.array([[box]], np.float32) if box else np.zeros((1, 0, 4), np.float32)
        s, m = self.d.run(['iou_scores', 'pred_masks'], f); return m[0, 0], s[0, 0]

def upsample(g, size):
    g = g.astype(np.float32); n = g.shape[0]; p = (np.arange(size)+.5)*n/size-.5
    lo = np.clip(np.floor(p).astype(int), 0, n-1); hi = np.clip(lo+1, 0, n-1); w = np.clip(p-lo, 0, 1).astype(np.float32)
    r = g[lo]*(1-w)[:, None]+g[hi]*w[:, None]; return r[:, lo]*(1-w)+r[:, hi]*w

def iou(a, b):
    i = a.intersection(b).area; u = a.area+b.area-i; return i/u if u else 0.
def shifted(a, b):
    best, at = iou(a, b), (0., 0.)
    for step in (1., .5):
        cx, cy = at
        for dx in np.arange(-3, 3.1, 1.) if step == 1. else (cx-.5, cx, cx+.5):
            for dy in np.arange(-3, 3.1, 1.) if step == 1. else (cy-.5, cy, cy+.5):
                if max(abs(dx), abs(dy)) > 3: continue
                v = iou(translate(a, dx, dy), b)
                if v > best: best, at = v, (dx, dy)
    return best
def geom(mask, tr, cell, anchor):
    parts = [shape(g) for g, v in shapes(mask.astype(np.uint8), mask=mask, transform=tr)]
    parts = [p.simplify(cell*.5).buffer(0) for p in parts if p.area >= 16*cell*cell]
    held = [p for p in parts if p.distance(anchor) <= 2*cell] if anchor.geom_type == 'Point' else [p for p in parts if p.intersects(anchor)]
    return shapely.union_all(held) if held else None

def buildings(zone, b):
    g = gpd.read_file(f'{ZDIR}/{zone}_buildings.geojson'); g = g.set_crs(2154, allow_override=True)
    g['geometry'] = shapely.force_2d(g.geometry.values); g = g.explode(index_parts=False).reset_index(drop=True)
    inner = shapely.box(b.left+110, b.bottom+110, b.right-110, b.top-110)
    g = g[(g.area >= 50) & (g.area <= 2000) & g.within(inner)].sort_values('cleabs')
    return g.iloc[::max(1, len(g)//PER_ZONE)][:PER_ZONE]

rows = []
for name in dict.fromkeys(m for m, _ in PLAN):
    model = Model(name)
    for zset, zones in ZONES.items():
        for zone in zones:
            with rasterio.open(f'{ZDIR}/{zone}_ortho.tif') as src:
                for _, f in buildings(zone, src.bounds).iterrows():
                    t = f.geometry; p = shapely.maximum_inscribed_circle(t, .25).coords[0]; b = t.bounds; side = max(b[2]-b[0], b[3]-b[1])
                    for zoom in [int(z[1]) for m, z in PLAN if m == name]:
                        used = zoom
                        while used > 1 and src.res[0]/used*model.size < 1.5*side: used -= 1
                        cell = src.res[0]/used; w = cell*model.size; cx, cy = (p if True else None)
                        # whole native pixels, so that z1 is the image itself
                        x0 = src.bounds.left+round((cx-w/2-src.bounds.left)/src.res[0])*src.res[0]; y1 = src.bounds.top-round((src.bounds.top-cy-w/2)/src.res[0])*src.res[0]
                        rgb = src.read((1, 2, 3), window=from_bounds(x0, y1-w, x0+w, y1, src.transform), out_shape=(3, model.size, model.size),
                                       resampling=Resampling.cubic).transpose(1, 2, 0)
                        tr = from_origin(x0, y1, cell, cell); s = time.time(); emb = model.embed(rgb); enc = time.time()-s
                        pix = ((p[0]-x0)/cell, (y1-p[1])/cell); box = ((b[0]-x0)/cell, (y1-b[3])/cell, (b[2]-x0)/cell, (y1-b[1])/cell)
                        row = dict(set=zset, zone=zone, id=f['cleabs'], area=round(t.area), model=name, zoom=zoom, used=used, encode=round(enc, 2))
                        for key, bx, anchor in (('point', None, Point(p)), ('box', box, shapely.box(*b))):
                            m, sc = model.predict(emb, [pix], bx); g = geom(upsample(m[int(np.argmax(sc))], model.size) > 0, tr, cell, anchor)
                            row[key] = round(iou(g, t), 4) if g is not None else 0.; row[key+'_shift'] = round(shifted(g, t), 4) if g is not None else 0.
                            if key == 'point': row['point_best3'] = max([round(iou(q, t), 4) for q in (geom(upsample(x, model.size) > 0, tr, cell, anchor) for x in m) if q is not None] or [0.])
                            row[key+'_wkb'] = g.wkb_hex if g is not None else None
                        rows.append(row)
            print(name, zone, len(rows), flush=True); json.dump(rows, open(OUT, 'w'))
