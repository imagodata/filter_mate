"""plugin module on the grids, in the image: masks and crowns saved. final.py tag file|raw tile..."""
import sys,types,importlib,time,numpy as np
from osgeo import gdal
gdal.UseExceptions()
R='/r'; 
for part in ('','adapters','adapters.qgis','adapters.qgis.coverage_layers'):
    m=types.ModuleType('fm'+('.'+part if part else '')); m.__path__=[R+'/'+part.replace('.','/')]; sys.modules[m.__name__]=m
P=importlib.import_module('fm.adapters.qgis.coverage_layers.point_cloud_terrain')
def band(p):
    a=gdal.Open(p).ReadAsArray().astype('float32'); a[a==-9999]=np.nan; return a
tag,mode=sys.argv[1:3]
for n in sys.argv[3:]:
    g={k:band(f'/s/chain/{n}_{tag}_{k}.tif') for k in ('ground','top','n','multi')}; t=time.time(); d=P.filled(g['ground']); h=g['top']-d; t1=time.time()
    if mode=='raw':
        b=P.roofs(h,g['top'],g['n'],g['multi'],.5); t2=time.time(); hv=h; c=P.trees(h,~b,.5,points=np.nan_to_num(g['n']),several=np.nan_to_num(g['multi']),buildings=b)
    else:
        b=band(f'/s/chain/{n}_file_b6.tif')>0; t2=time.time(); hv=band(f'/s/chain/{n}_file_vegtop.tif')-d; c=P.trees(hv,np.isfinite(hv),.5)
    t3=time.time(); np.savez(f'/s/chain/{n}_{tag}_out.npz',b=b,c=c,h=np.nan_to_num(hv),d=d); print(n,tag,'sol %.1f bati %.1f arbres %.1f s'%(t1-t,t2-t1,t3-t2),int(c.max()),'houppiers',flush=True)
