import sys; sys.path.insert(0,'chain'); from common import *
G=gpd.read_file('lidar/lyon_trees.json'); G=G[G.geometry.notna()&~G.geometry.is_empty]; G=G[G.geometry.x.notna()]
def inv(n):
    b=T[n]['tile']; g=G.cx[b[0]+5:b[2]-5,b[1]+5:b[3]-5]; y=g.datereleve.astype(str).str[:4]; pl=g.dateplantation.astype(str).str[:4]
    g=g[(g.hauteurtotale_m>=5)&(g.diametrecouronne_m>=2)&(y>='2016')&(y<='2026')&~((pl>='2019')&(pl<'2030'))]; return g
def score(n,lab,H,g=None):
    """lab: crown id per cell (0 none); H height. one-to-one by distance between trunk and summit"""
    g=inv(n) if g is None else g; b=T[n]['tile']; l=lab.ravel(); ids=np.unique(l[l>0]); 
    h=H.ravel(); o=np.lexsort((h,l)); last=np.searchsorted(l[o],ids,side='right')-1; top=o[last]; ty=b[3]-(top//2000+.5)*.5; tx=b[0]+(top%2000+.5)*.5
    X,Y=g.geometry.x.values,g.geometry.y.values; rad=g.diametrecouronne_m.values/2
    from scipy.spatial import cKDTree
    k=cKDTree(np.c_[tx,ty]); P_=[]; lim=np.maximum(2.,np.minimum(rad,4.))
    for i in range(len(X)):
        for j in k.query_ball_point((X[i],Y[i]),lim[i]): P_.append((np.hypot(tx[j]-X[i],ty[j]-Y[i]),i,j))
        c,r=int((X[i]-b[0])*2),int((b[3]-Y[i])*2); q=lab[r,c]
        if q>0:
            j=np.searchsorted(ids,q); dd=np.hypot(tx[j]-X[i],ty[j]-Y[i])
            if dd<=max(lim[i],rad[i]+1): P_.append((dd,i,j))
    P_.sort(); ui,uj={},set()
    for d,i,j in P_:
        if i not in ui and j not in uj: ui[i]=j; uj.add(j)
    # extra summits inside 70 % of an inventoried crown
    near=cKDTree(np.c_[X,Y]); d,i=near.query(np.c_[tx,ty]); ins=(d<=.7*rad[i]); extra=sum(1 for j in np.flatnonzero(ins) if j not in uj)
    r=len(ui)/len(X); p=len(ui)/max(1,len(ui)+extra); I=list(ui); J=[ui[i] for i in I]; dh=h[top[J]]-g.hauteurtotale_m.values[I]
    area=np.bincount(l)[ids]*.25; dd=2*np.sqrt(area[J]/np.pi)-2*rad[I]
    return dict(f=2*p*r/(p+r),p=p,r=r,n=len(X),crowns=len(ids),dh=float(np.median(dh)),adh=float(np.median(abs(dh))),ddiam=float(np.median(dd)))
