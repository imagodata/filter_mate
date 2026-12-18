# -*- coding: utf-8 -*-
"""Post hoc reading of scripts/sam_precision_bench.py (decided after the first results, it adopts nothing):
the same numbers on the buildings that touch no other footprint: BD TOPO cuts a row of houses the image shows as one roof."""
import json, sys, os
import numpy as np, geopandas as gpd, shapely
Z = sys.argv[1]; rows = [r for p in sys.argv[2:] if os.path.exists(p) for r in json.load(open(p))]
alone = {}
for z in {r['zone'] for r in rows}:
    g = gpd.read_file(f'{Z}/{z}_buildings.geojson').set_crs(2154, allow_override=True); g['geometry'] = shapely.force_2d(g.geometry.values); t = shapely.STRtree(g.geometry.values)
    for i, c in zip(*(lambda q: (q[0], q[1]))(t.query(g.geometry.values, predicate='dwithin', distance=.3))):
        if i != c: alone[z, g.cleabs[i]] = False
V = sorted({(r['model'], r['zoom']) for r in rows})
for only in (False, True):
    print('\nisolated only' if only else '\nall')
    for z in ('estavar', 'tournefeuille', 'castelnau', 'luynes', 'mougins', 'stmedard', 'B'):
        out = []
        for v in V:
            d = [r for r in rows if (r['model'], r['zoom']) == v and (r['zone'] == z or (z == 'B' and r['set'] == 'B')) and (not only or alone.get((r['zone'], r['id']), True))]
            if len(d) >= 5: out.append(f"{v[0]}z{v[1]} n{len(d)} pt {np.median([r['point_shift'] for r in d]):.2f} box {np.median([r['box_shift'] for r in d]):.2f}")
        print(z, '|', ' | '.join(out))
