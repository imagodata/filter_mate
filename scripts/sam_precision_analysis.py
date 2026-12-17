# -*- coding: utf-8 -*-
"""Decides scripts/sam_precision_bench.py by its rule: python sam_precision_analysis.py out_tiny.json out_big.json ..."""
import json, sys
import numpy as np
rows = [r for p in sys.argv[1:] for r in json.load(open(p))]
by = {}
for r in rows: by.setdefault((r['model'], r['zoom']), {})[r['zone'], r['id']] = r
base = by['tiny_q', 1]
for key in ('point', 'box'):
    print(f'\n{key}: variant | n | A med | B med | B gain | B losers >0.05 | B shift med | B share>=0.8 | encode s | fallback | adoptable')
    for v, d in by.items():
        ks = {s: [k for k in d if d[k]['set'] == s and k in base] for s in 'AB'}
        if not ks['B']: continue
        m = {s: np.median([d[k][key] for k in ks[s]]) for s in 'AB'}; b0 = np.median([base[k][key] for k in ks['B']])
        lose = np.mean([d[k][key] < base[k][key]-.05 for k in ks['B']]); sh = np.median([d[k][key+'_shift'] for k in ks['B']])
        fb = np.mean([r['used'] < r['zoom'] for r in d.values()]); good = np.mean([d[k][key+'_shift'] >= .8 for k in ks['B']])
        print(f"{v[0]} z{v[1]} | {len(d)} | {m['A']:.3f} | {m['B']:.3f} | {m['B']-b0:+.3f} | {lose:.0%} | {sh:.3f} | {good:.0%} | {np.median([r['encode'] for r in d.values()]):.1f} | {fb:.0%} |", 'YES' if m['B']-b0 >= .02 and lose <= .10 else 'no')
for v, d in by.items(): print(v, 'point best of 3, B', round(float(np.median([r['point_best3'] for r in d.values() if r['set'] == 'B'])), 3))
for lo, hi in ((50, 150), (150, 400), (400, 2001)):
    print(lo, hi, {f'{v[0]} z{v[1]}': tuple(round(float(np.median([r[k+'_shift'] for r in d.values() if lo <= r['area'] < hi])), 3) for k in ('point', 'box')) for v, d in by.items()})
