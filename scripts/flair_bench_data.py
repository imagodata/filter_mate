# -*- coding: utf-8 -*-
"""Data of the FLAIR land cover bench (scripts/flair_bench.py): 1 km zones of BD ORTHO and their references.

For each zone: the orthophoto read at 0.20 m from the WMS of the IGN Geoplateforme (HR.ORTHOIMAGERY.ORTHOPHOTOS,
fetched in 25 parts, PNG, georeferenced here), the BD TOPO buildings (WFS BDTOPO_V3:batiment) and the OSM
swimming pools (Overpass, leisure=swimming_pool), all in EPSG:2154. Outside QGIS (requests, rasterio, pyproj):

    .venv/bin/python scripts/flair_bench_data.py OUT_DIR
"""
import io
import json
import os
import sys

import numpy as np
import requests

ZONES = {  # name: (latitude, longitude) of the centre; set A tunes, set B confirms (see flair_bench.py)
    'tournefeuille': (43.585, 1.345),
    'castelnau': (43.633, 3.905),
    'luynes': (43.485, 5.43),
    'mougins': (43.60, 6.995),
    'stmedard': (44.89, -0.72),
    'estavar': (42.4695, 1.983),
}
SIZE_M = 1000
CELL = 0.2
PARTS = 5  # requests a side: a quarter of a zone in one reply was cut short by the service
AGENT = {'User-Agent': 'FilterMate-bench'}


def bbox(lat, lon):
    from pyproj import Transformer
    x, y = Transformer.from_crs(4326, 2154, always_xy=True).transform(lon, lat)
    x0 = round((x - SIZE_M / 2) / 10) * 10
    y0 = round((y - SIZE_M / 2) / 10) * 10
    return x0, y0, x0 + SIZE_M, y0 + SIZE_M


def ortho(box, path):
    import rasterio
    from PIL import Image
    from rasterio.transform import from_origin
    x0, y0, x1, y1 = box
    import time
    side = int(SIZE_M / CELL / PARTS)
    image = np.zeros((3, PARTS * side, PARTS * side), dtype=np.uint8)
    step = SIZE_M / PARTS
    for row in range(PARTS):
        for col in range(PARTS):
            qx0 = x0 + col * step
            qy1 = y1 - row * step
            params = {'SERVICE': 'WMS', 'VERSION': '1.3.0', 'REQUEST': 'GetMap', 'LAYERS': 'HR.ORTHOIMAGERY.ORTHOPHOTOS',
                      'STYLES': '', 'CRS': 'EPSG:2154', 'BBOX': f'{qx0},{qy1 - step},{qx0 + step},{qy1}',
                      'WIDTH': side, 'HEIGHT': side, 'FORMAT': 'image/png'}
            for attempt in range(6):
                try:
                    reply = requests.get('https://data.geopf.fr/wms-r/wms', params=params, headers=AGENT, timeout=60)
                    reply.raise_for_status()
                    part = np.asarray(Image.open(io.BytesIO(reply.content)).convert('RGB')).transpose(2, 0, 1)
                    break
                except (requests.RequestException, OSError):
                    if attempt == 5:
                        raise
                    time.sleep(5 * (attempt + 1))
            image[:, row * side:(row + 1) * side, col * side:(col + 1) * side] = part
    with rasterio.open(path, 'w', driver='GTiff', width=PARTS * side, height=PARTS * side, count=3, dtype='uint8',
                       crs='EPSG:2154', transform=from_origin(x0, y1, CELL, CELL), compress='deflate') as out:
        out.write(image)


def buildings(box, path):
    x0, y0, x1, y1 = box
    features, start = [], 0
    while True:
        params = {'SERVICE': 'WFS', 'VERSION': '2.0.0', 'REQUEST': 'GetFeature', 'TYPENAMES': 'BDTOPO_V3:batiment',
                  'SRSNAME': 'EPSG:2154', 'BBOX': f'{x0},{y0},{x1},{y1},EPSG:2154', 'OUTPUTFORMAT': 'application/json',
                  'COUNT': 1000, 'STARTINDEX': start}
        reply = requests.get('https://data.geopf.fr/wfs/ows', params=params, headers=AGENT, timeout=180)
        reply.raise_for_status()
        page = reply.json()['features']
        features += page
        if len(page) < 1000:
            break
        start += 1000
    json.dump({'type': 'FeatureCollection', 'features': features}, open(path, 'w'))
    return len(features)


def pools(box, path):
    from pyproj import Transformer
    x0, y0, x1, y1 = box
    to_wgs = Transformer.from_crs(2154, 4326, always_xy=True)
    lon0, lat0 = to_wgs.transform(x0, y0)
    lon1, lat1 = to_wgs.transform(x1, y1)
    query = f'[out:json][timeout:90];way["leisure"="swimming_pool"]({lat0},{lon0},{lat1},{lon1});out geom;'
    import time
    for attempt in range(5):  # the public Overpass instance answers 429 / 504 when busy
        reply = requests.post('https://overpass-api.de/api/interpreter', data={'data': query}, headers=AGENT,
                              timeout=180)
        if reply.status_code not in (429, 502, 503, 504):
            break
        time.sleep(20 * (attempt + 1))
    reply.raise_for_status()
    to_l93 = Transformer.from_crs(4326, 2154, always_xy=True)
    features = []
    for element in reply.json()['elements']:
        ring = [to_l93.transform(p['lon'], p['lat']) for p in element.get('geometry', [])]
        if len(ring) >= 4:
            features.append({'type': 'Feature', 'properties': {'osm_id': element['id']},
                             'geometry': {'type': 'Polygon', 'coordinates': [ring]}})
    json.dump({'type': 'FeatureCollection', 'features': features}, open(path, 'w'))
    return len(features)


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    meta = {}
    for name, (lat, lon) in ZONES.items():
        box = bbox(lat, lon)
        tif = os.path.join(out_dir, f'{name}_ortho.tif')
        if not os.path.exists(tif):
            ortho(box, tif)
        counts = []
        for kind, read in (('buildings', buildings), ('pools', pools)):
            path = os.path.join(out_dir, f'{name}_{kind}.geojson')
            counts.append(len(json.load(open(path))['features']) if os.path.exists(path) else read(box, path))
        count_b, count_p = counts
        meta[name] = {'bbox': box, 'buildings': count_b, 'pools': count_p}
        print(name, box, 'buildings', count_b, 'pools', count_p, flush=True)
    json.dump(meta, open(os.path.join(out_dir, 'zones.json'), 'w'), indent=1)


if __name__ == '__main__':
    main(sys.argv[1])
