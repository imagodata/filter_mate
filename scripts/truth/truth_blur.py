import json, numpy as np
from PIL import Image
m=json.load(open('truth/crops.json')); out={}
for k in m:
    a=np.asarray(Image.open(f'truth/crops/{k}_raw.png').convert('L').resize((180,180)),float)[50:130,50:130]
    g=np.abs(np.diff(a,axis=0))[:,:-1]+np.abs(np.diff(a,axis=1))[:-1]
    out[k]=float((g<3).mean())
b=sorted([k for k in out if out[k]>.7]); print(len(b),b); print(sorted((round(v,2),k) for k,v in out.items() if .35<v)[:40])
for f in ('out_tiny','out_big','out_sam3_stmedard'):
    r=[x for x in json.load(open(f+'.json')) if x['zone']=='stmedard' and x['zoom']==1]
    ids={m[k]['id'] for k in b}
    for mod in dict.fromkeys(x['model'] for x in r):
        q=[x for x in r if x['model']==mod]; print(mod,len(q),'flou',sum(x['id'] in ids for x in q),'clic/boite net',[round(float(np.median([x[c] for x in q if x['id'] not in ids])),3) for c in('point','box')])
