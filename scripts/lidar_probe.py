import time, laspy, numpy as np, geopandas as gpd, shapely
from scipy import ndimage as ndi
from rasterio.features import shapes
from rasterio.transform import from_origin
from shapely.geometry import shape
t=time.time(); las=laspy.read('lidar/c.copc.laz'); x,y,z,c=np.asarray(las.x),np.asarray(las.y),np.asarray(las.z),np.asarray(las.classification); print('points',len(x),'read s',round(time.time()-t,1))
u,n=np.unique(c,return_counts=True); print(dict(zip(u.tolist(),n.tolist())))
X0,Y1=np.floor(x.min()),np.ceil(y.max())
g=gpd.read_file('/mnt/c/Users/Simon/Documents/FilterMate_test_v5/data/batiment_spatialite.sqlite',layer='batiment_sl'); g['geometry']=shapely.force_2d(g.geometry.values)
box=shapely.box(x.min()+5,y.min()+5,x.max()-5,y.max()-5); T=[p for p in shapely.get_parts(shapely.union_all(g.geometry.values)) if p.area>=20 and p.within(box)]
def grid(m,cell):
    H=np.zeros((int(np.ceil((Y1-y.min())/cell))+1,int(np.ceil((x.max()-X0)/cell))+1),bool); H[((Y1-y[m])/cell).astype(int),((x[m]-X0)/cell).astype(int)]=True; return H
for cell in (2.,1.,.5):
    t=time.time(); H=grid(c==6,cell); H=ndi.binary_closing(np.pad(H,2),iterations=1)[2:-2,2:-2]; H=ndi.binary_fill_holes(H)
    F=[shape(s) for s,_ in shapes(H.astype('uint8'),mask=H,transform=from_origin(X0,Y1,cell,cell))]; F=[f for f in F if f.area>=20]; s=time.time()-t
    tree=shapely.STRtree(F); best=[]
    for p in T:
        v=[F[j].intersection(p).area/F[j].union(p).area for j in tree.query(p)]; best.append(max(v,default=0))
    best=np.array(best); print(f'class 6 at {cell} m: {s:.1f}s found {len(F)} truth {len(T)} recall@.5 {np.mean(best>=.5):.2f} precision@.5 {sum(best>=.5)/len(F):.2f} median IoU {np.median(best):.3f}')
t=time.time(); H=grid(c==5,1.); print('class 5 footprint 1 m, s',round(time.time()-t,2),'cells',H.sum())
# canopy: height over the ground (class 2, nearest filled), local maxima
t=time.time(); cell=.5; sh=grid(c==2,cell).shape; r,k=((Y1-y)/cell).astype(int),((x-X0)/cell).astype(int); G=np.full(sh,np.inf); m=c==2; np.minimum.at(G,(r[m],k[m]),z[m])
i=ndi.distance_transform_edt(np.isinf(G),return_distances=False,return_indices=True); G=G[tuple(i)]; S=np.full(sh,-np.inf); m=c==5; np.maximum.at(S,(r[m],k[m]),z[m]); C=np.where(np.isinf(S),0,S-G); C=ndi.gaussian_filter(C,1)
top=(C==ndi.maximum_filter(C,size=7))&(C>3)
from skimage.segmentation import watershed
L=watershed(-C,ndi.label(top)[0],mask=C>2); print('trees (local maxima + watershed) s',round(time.time()-t,1),'crowns',L.max(),'median crown m2',float(np.median(np.bincount(L.ravel())[1:]))*cell*cell)
