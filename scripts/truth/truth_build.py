# drawn outlines to a GeoJSON in EPSG:2154, and what the second drawing and BD TOPO say of them
import json, glob, sys, numpy as np, geopandas as gpd, shapely
from shapely.geometry import Polygon
C=json.load(open('truth/crops.json')); ZB={}; rows=[]; P={}
iou=lambda a,b:a.intersection(b).area/a.union(b).area
def known(k):
    z=C[k]['zone']
    if z not in ZB:
        g=gpd.read_file(f'zones/{z}_buildings.geojson').set_crs(2154,allow_override=True); g['geometry']=shapely.force_2d(g.geometry.values); ZB[z]=g.explode(index_parts=False)
    g=ZB[z][ZB[z].cleabs==C[k]['id']]; return max(g.geometry,key=lambda q:q.area)
for f in sorted(glob.glob('truth/drawn_*.txt')):
    for l in open(f):
        k,s,*c=l.split(); m=C[k]; g=None
        if c:
            P[k]=Polygon([tuple(map(float,p.split(','))) for p in c]); assert P[k].is_valid,k
            g=Polygon([(m['x0']+x*m['res'],m['y1']-y*m['res']) for x,y in P[k].exterior.coords])
        rows.append(dict(key=k,zone=m['zone'],cleabs=m['id'],status=s,geometry=g))
g=gpd.GeoDataFrame(rows,crs=2154); g.to_file('truth/roofs.geojson',driver='GeoJSON')
d=g[g.geometry.notna()]; B=['luynes','mougins','stmedard']
print(g.groupby(['zone','status']).size().unstack(fill_value=0)); print('drawn A',(~d.zone.isin(B)).sum(),'B',d.zone.isin(B).sum())
K=json.load(open('truth/repeat_key.json')); r=[]
for l in open('truth/repeat.txt'):
    n,*c=l.split(); k,dx,dy=K[n]; q=Polygon([(1000-(float(p.split(',')[0])-dx),float(p.split(',')[1])-dy) for p in c]); r.append((round(iou(q.buffer(0),P[k]),3),k))
print('repeat median',np.median([a for a,_ in r]),'q10',round(np.quantile([a for a,_ in r],.1),3),sorted(r)[:4])
for n,S in (('A',d[~d.zone.isin(B)]),('B',d[d.zone.isin(B)])):
    v=[iou(known(k),q) for k,q in zip(S.key,S.geometry)]; print('BD TOPO against drawn',n,'median',round(np.median(v),3),'under .7:',sum(x<.7 for x in v),'/',len(v))
