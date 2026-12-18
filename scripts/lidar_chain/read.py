"""verdict: read.py tag,tag tile... (README.md for the rule)"""
import sys; sys.path.insert(0,'chain'); from trees import *
for n in sys.argv[2:]:
    o=band(f'chain/{n}_file_b6.tif')>0; b6=ndi.binary_erosion(ndi.binary_dilation(o),border_value=1)|o; tb=blocks(n)
    veg=np.nan_to_num(band(f'chain/{n}_file_vegtop.tif')-fill(band(f'chain/{n}_file_ground.tif')))>2
    for tag in sys.argv[1].split(','):
        z=np.load(f'chain/{n}_{tag}_out.npz'); c=z['c']; s=f'{n} {tag}'
        if n!='cerdagne': e=abs(z['d']-ref(n,'mnt')); s+=' | sol med %.3f moy %.3f p95 %.2f >1m %.2f%%'%(np.nanmedian(e),np.nanmean(e),np.nanpercentile(e,95),100*np.nanmean(e>1))
        b=z['b'] if tag!='file' else b6; s+=' | bati F1 %.3f p %.3f r %.3f iou %.3f n %d'%f1(b,n,tb)+' iou6 %.3f'%((b&b6).sum()/(b|b6).sum())
        k=np.bincount(c.ravel()); v=np.bincount(c.ravel(),veg.ravel())/np.maximum(k,1); s+=' | houppiers %d sur vegetation %.3f'%(len(k)-1,(v[1:]>.5).mean())
        if len(inv(n))>50: s+=' | arbres '+str({a:round(x,3) for a,x in score(n,c,z['h']).items()})
        print(s,flush=True)
