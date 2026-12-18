# -*- coding: utf-8 -*-
"""The mask the plugin shows first at a click (SamOnnxProvider.predict_click), against the drawn roofs.

    python scripts/roof_click_plugin.py <zones> <model folder> <roofs.geojson> <out_click.json>

Not a new test: checks that the plugin, which compares the masks at low resolution, does as well as the rule
read by roof_click_choice.py, on the same clicks, and how long it takes."""
import ast, importlib.util, json, os, sys, time
import numpy as np, rasterio, geopandas as gpd, shapely
from rasterio.features import shapes
from rasterio.transform import from_origin
from rasterio.windows import from_bounds
from shapely.geometry import Point, shape
HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'adapters', 'qgis', 'coverage_layers')
spec = importlib.util.spec_from_file_location('sam_model', os.path.join(HERE, 'sam_model.py')); sam = importlib.util.module_from_spec(spec); spec.loader.exec_module(sam)
def function(name, path, **scope):
    """One function of a module that imports QGIS, without QGIS."""
    tree = ast.parse(open(os.path.join(HERE, path), encoding='utf-8').read())
    node = next(n for n in tree.body if getattr(n, 'name', '') == name); node.returns = None
    for a in node.args.args: a.annotation = None
    node.body = [n for n in node.body if not isinstance(n, ast.ImportFrom)]
    exec(compile(ast.Module([node], []), path, 'exec'), scope); return scope[name]
part_at = function('part_at', 'segmentation.py', flood_fill=function('flood_fill', 'raster_adapter.py'))
zdir, folder, truth, table = sys.argv[1:5]
g = gpd.read_file(truth).set_crs(2154, allow_override=True); g = g[g.geometry.notna() & ~g.geometry.is_empty]
rows = {(r['key'], r['click']): r for r in json.load(open(table))}; order = list(json.load(open(table)))
model = sam.SamOnnxProvider(folder); n = model.input_size; out = []; count = 0
for zone, part in g.groupby('zone'):
    with rasterio.open(f'{zdir}/{zone}_ortho.tif') as src:
        for _, f in part.iterrows():
            t = f.geometry; c = src.res[0]; w = c*n; clicks = [shapely.maximum_inscribed_circle(t, .1).coords[0]]
            inner = t.buffer(-1); rr = np.random.default_rng(count)
            while len(clicks) < 3 and not inner.is_empty:
                q = Point(rr.uniform(t.bounds[0], t.bounds[2]), rr.uniform(t.bounds[1], t.bounds[3]))
                if inner.contains(q): clicks.append((q.x, q.y))
            count += len(clicks)
            for j, p in enumerate(clicks):
                x0 = src.bounds.left+round((p[0]-w/2-src.bounds.left)/c)*c; y1 = src.bounds.top-round((src.bounds.top-p[1]-w/2)/c)*c
                rgb = src.read((1, 2, 3), window=from_bounds(x0, y1-w, x0+w, y1, src.transform), boundless=True).transpose(1, 2, 0)[:n, :n]
                emb = model.embed(rgb); pix = [((p[0]-x0)/c, (y1-p[1])/c)]
                s0 = time.perf_counter(); model.predict_masks(emb, pix, [1], None); s1 = time.perf_counter()
                masks, scores, k = model.predict_click(emb, pix, [1], part_at); s2 = time.perf_counter()
                r = rows[(f.key, j)]; total = lambda m: (m.get('again') or {}).get('same', 0)+m['stability']+(m.get('again') or {}).get('score', 0)
                ref = max(range(3), key=lambda i: total(r['masks'][i])); old = max(range(3), key=lambda i: r['masks'][i]['score'])
                assert all(abs(a-b['score']) < .02 for a, b in zip(scores, r['masks'])), (f.key, j, scores)
                out.append((r['set'], r['masks'][old]['iou'], r['masks'][ref]['iou'], r['masks'][k]['iou'], k == ref, s1-s0, s2-s1))
for s in 'AB':
    q = [o for o in out if o[0] == s]; a = np.array([o[1:] for o in q], float); d = a[:, 2]-a[:, 0]
    print(f"{s} n={len(q)} | score {np.median(a[:,0]):.3f} rule {np.median(a[:,1]):.3f} plugin {np.median(a[:,2]):.3f} mean {d.mean():+.3f} | lose {(d<-.05).mean():.0%} win {(d>.05).mean():.0%}"
          f" | same mask as the rule {a[:,3].mean():.0%} | before {np.median(a[:,4])*1000:.0f} ms, now {np.median(a[:,5])*1000:.0f} ms (max {a[:,5].max()*1000:.0f})")
