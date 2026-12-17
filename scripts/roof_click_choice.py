# -*- coding: utf-8 -*-
"""Which of the three masks of a click to show first: the rule chosen on zones A, read once on zones B.

    python scripts/roof_click_choice.py out_click.json A|B      (table of scripts/roof_click_table.py)

Today: the mask of the highest score. Rule tried: the highest sum of
  same       IoU between the mask and the one its own bounding box gives back (second pass, same click)
  stability  cells above a logit of 1 over cells above a logit of -1
  again      score of that second pass
"""
import json
import sys

import numpy as np

rows = [r for r in json.load(open(sys.argv[1])) if r['set'] == sys.argv[2]]


def total(mask):
    again = mask.get('again') or {}
    return again.get('same', 0) + mask['stability'] + again.get('score', 0)


def read(name, part):
    now, new = (np.array([max(r['masks'], key=f)['iou'] for r in part]) for f in (lambda m: m['score'], total))
    best, d = np.array([max(m['iou'] for m in r['masks']) for r in part]), new - now
    print(f"{name:13s} n={len(part):3d} | now {np.median(now):.3f} rule {np.median(new):.3f} best {np.median(best):.3f}"
          f" | gain {np.median(new) - np.median(now):+.3f} mean {d.mean():+.3f} | lose {(d < -.05).mean():.0%}"
          f" win {(d > .05).mean():.0%} | under 0.5: {(now < .5).mean():.0%} -> {(new < .5).mean():.0%}")


read('all clicks', rows)
read('centre', [r for r in rows if r['click'] == 0])
read('elsewhere', [r for r in rows if r['click'] > 0])
for zone in sorted({r['zone'] for r in rows}):
    read(zone, [r for r in rows if r['zone'] == zone])
