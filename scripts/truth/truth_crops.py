# -*- coding: utf-8 -*-
"""Crops to draw the roofs on: the image alone, a cross at the point asked, a ruler in crop pixels. No known outline is shown."""
import json, os, sys
import numpy as np, rasterio, geopandas as gpd, shapely
from PIL import Image, ImageDraw, ImageFont
from rasterio.enums import Resampling
from rasterio.windows import from_bounds
Z, OUT = sys.argv[1:3]; PX = 1000
ZONES = ['estavar', 'tournefeuille', 'castelnau', 'luynes', 'mougins', 'stmedard']
F = ImageFont.load_default(20)
def buildings(zone, b):
    g = gpd.read_file(f'{Z}/{zone}_buildings.geojson').set_crs(2154, allow_override=True)
    g['geometry'] = shapely.force_2d(g.geometry.values); g = g.explode(index_parts=False).reset_index(drop=True)
    g = g[(g.area >= 50) & (g.area <= 2000) & g.within(shapely.box(b.left+110, b.bottom+110, b.right-110, b.top-110))].sort_values('cleabs')
    return g.iloc[::max(1, len(g)//25)][:25]
meta = {}
for zone in ZONES:
    with rasterio.open(f'{Z}/{zone}_ortho.tif') as src:
        for i, (_, f) in enumerate(buildings(zone, src.bounds).iterrows()):
            t = f.geometry; p = shapely.maximum_inscribed_circle(t, .25).coords[0]; b = t.bounds
            side = float(np.ceil(max(36., 1.7*max(b[2]-b[0], b[3]-b[1]))/4)*4)
            # centred on the point, not on the known outline
            x0, y1 = p[0]-side/2, p[1]+side/2; r = side/PX
            im = src.read((1, 2, 3), window=from_bounds(x0, y1-side, x0+side, y1, src.transform), out_shape=(3, PX, PX), resampling=Resampling.cubic, boundless=True).transpose(1, 2, 0)
            im = Image.fromarray(im.astype(np.uint8)); k = f'{zone}_{i:02d}'; im.save(f'{OUT}/{k}_raw.png')
            page = Image.new('RGB', (PX+50, PX+30), 'white'); page.paste(im, (50, 30)); d = ImageDraw.Draw(page)
            for v in range(0, PX+1, 50):
                if v % 100 == 0: d.text((50+v-14, 4), str(v), fill='black', font=F); d.text((4, 30+v-10 if v < PX else v+6), str(v), fill='black', font=F)
                for w in range(0, PX+1, 50):
                    c = 'yellow' if v % 100 == 0 and w % 100 == 0 else 'white'; n = 2 if c == 'yellow' else 1
                    d.line((50+v-n, 30+w, 50+v+n, 30+w), fill=c); d.line((50+v, 30+w-n, 50+v, 30+w+n), fill=c)
            d.line((542, 530, 558, 530), fill='red', width=2); d.line((550, 522, 550, 538), fill='red', width=2)
            page.save(f'{OUT}/{k}.jpg', quality=92); meta[k] = dict(zone=zone, id=f['cleabs'], x0=x0, y1=y1, res=r, side=side)
json.dump(meta, open(f'{OUT}/../crops.json', 'w'), indent=0); print(len(meta), sorted(m['side'] for m in meta.values())[::15])
