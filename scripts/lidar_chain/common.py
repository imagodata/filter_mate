import sys,types,importlib.util,json,numpy as np,rasterio,shapely,geopandas as gpd
from rasterio.features import rasterize,shapes; from rasterio.transform import from_origin; from rasterio.fill import fillnodata
from shapely.geometry import shape
from scipy import ndimage as ndi
R='/home/simon/dev/filter_mate-segmentation/adapters/qgis/coverage_layers/point_cloud_terrain.py'
sp=importlib.util.spec_from_file_location('pct',R); P=importlib.util.module_from_spec(sp); sp.loader.exec_module(P)
D='lidar/chain'; T=json.load(open(f'{D}/tiles.json'))
def band(p):
    with rasterio.open(p) as s: a=s.read(1).astype('float32'); nd=s.nodata
    if nd is not None and nd<-100: a[a==nd]=np.nan
    return a
def grids(n,mode): return {k:band(f'chain/{n}_{mode}_{k}.tif') for k in ('ground','top','n','multi','first')}
def ref(n,k):
    a=band(f'{D}/{n}_{k}.tif'); a[(a<-90)]=np.nan; return a
def fill(a,d=400): return fillnodata(np.nan_to_num(a),mask=np.isfinite(a).astype('uint8'),max_search_distance=d,smoothing_iterations=0)
def tr(n): b=T[n]['tile']; return from_origin(b[0],b[3],.5,.5)
def blocks(n):
    b=T[n]['tile']; g=gpd.read_file(f'{D}/{n}_bdtopo.geojson'); inner=shapely.box(b[0]+2,b[1]+2,b[2]-2,b[3]-2)
    u=shapely.union_all(shapely.make_valid(shapely.force_2d(g.geometry.values)))
    return [shapely.Polygon(p.exterior) for p in shapely.get_parts(u) if p.geom_type=='Polygon' and shapely.Polygon(p.exterior).area>=20 and p.within(inner)]
def polys(m,n): return [shapely.Polygon(shape(s).exterior) for s,_ in shapes(m.astype('uint8'),mask=m,transform=tr(n))]
def f1(m,n,truth):
    b=T[n]['tile']; inner=shapely.box(b[0]+2,b[1]+2,b[2]-2,b[3]-2)
    F=[f for f in polys(m,n) if f.area>=20 and f.within(inner)]; t=shapely.STRtree(F); used=set(); hit=0; io=[]
    for p in truth:
        v,at=0,None
        for j in t.query(p):
            i=F[j].intersection(p).area; i=i/(F[j].area+p.area-i)
            if i>v: v,at=i,j
        io.append(v)
        if v>=.5: hit+=1; used.add(at)
    p,r=len(used)/max(1,len(F)),hit/max(1,len(truth)); return 2*p*r/max(1e-9,p+r),p,r,float(np.median(io)),len(F)
