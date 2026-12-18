import json, sys, numpy as np
r=[x for f in sys.argv[1:] for x in json.load(open(f))]; base={x['key']:x for x in r if x['model']=='tiny_q'}
for s in 'AB':
    for m in dict.fromkeys(x['model'] for x in r):
        q=[x for x in r if x['set']==s and x['model']==m]; o=f'{s} {m:11s} n={len(q)} {np.median([x["encode"] for x in q]):5.1f}s'
        for k in ('click','box','loose','boxonly'):
            d=np.array([x[k]-base[x['key']][k] for x in q]); o+=f' | {k} {np.median([x[k] for x in q]):.3f} best {np.median([max(x[k+"_all"]) for x in q]):.3f} lose {(d<-.05).mean():.0%} win {(d>.05).mean():.0%}'
        print(o)
