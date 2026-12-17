# Roofs drawn on the image

BD TOPO is a map of the buildings, not an outline of what the orthophoto shows: it cuts rows of houses and lies 1 to 2 m
off the roofs. This set is the outline seen on BD ORTHO 20 cm (IGN, Etalab 2.0). Written 2026-12-16, before drawing.

**What is drawn.** For each of the 150 buildings of `sam_precision_bench.py`, the crop is centred on the point of the bench.
The roof that holds the point, seen from above: everything covered in one piece, up to a gap, a step of height marked by a
shadow, or a clear change of roof. Shadows, walls seen because of the lean, terraces and pools are out. An edge hidden by a
tree is carried on straight when the hidden part is short; otherwise the visible roof is drawn and the case is marked `tree`.

**What is left out**, with its reason: `blurred` (pixelated by IGN), `no_roof` (no roof under the point), `unclear` (the limit
cannot be told). Left out before any model is run on this set.

**Who draws.** Claude, by eye, on the crop enlarged, without seeing BD TOPO or the outline of any model. Every outline is
then laid over the image and corrected by eye. 15 of them are drawn a second time without looking at the first: the median
IoU between the two drawings is the ceiling under which two variants cannot be told apart. It is not a human reference:
Simon is to check a sample.

**The reading, fixed now.** Same variants as `sam_precision_bench.py`, at their native cell; click at the pole of the drawn
roof, box = the bounds of the drawn roof, loose box = each side moved by a uniform draw in -0.5..+1.5 m outwards (seed 0).
Same rule: on B, median IoU at least 0.02 better than the shipped model and at most 10 % of the roofs losing more than 0.05.
The variants were already seen on B against BD TOPO: this is a second reading of the same roofs, not a fresh sample.

**Amended while drawing, before any run on this set.** The exploration zones stop at their first 16 buildings (they never
decide). A roof cut by the edge of its crop is `unclear`. The second drawing is made on the crop mirrored, moved and renamed.

**What came out.** 123 buildings looked at, 91 roofs drawn (A 38, B 53). On B, 22 of the 75 buildings have no roof one can
outline: 2 pixelated, 5 with nothing but trees, shade or a building site, 15 whose limit cannot be told (old village centre,
roofs joined). Two drawings of the same roof: median IoU 0.92 (15 roofs, lowest tenth 0.84): that is the ceiling. BD TOPO
against the drawn roofs: 0.72 on A, 0.57 on B. No figure measured against BD TOPO says how good an outline is.

## The mask shown first at a click (written 2026-12-16, before reading zones B)

On the drawn roofs the click picks a poor mask more often than it lacks a good one. Some fifteen ways to
choose were compared **on zones A only** (114 clicks, 38 roofs: the centre and two places drawn at random in
each roof). Kept: the highest sum of *same* (IoU of the mask with the one its own box gives back),
*stability* and the score of that second pass. On A: median 0.748 -> 0.835, 4 % of the clicks lose more than 0.05.

It is adopted only if, on **all the clicks of zones B**, read once (`roof_click_choice.py`), the median gains at least
0.02, the mean does not fall, and 10 % of the clicks at most lose more than 0.05. No other rule is tried on B if it fails.

**Read once on B** (159 clicks, 53 roofs): median 0.755 -> 0.796, mean +0.032, 6 % lose more than 0.05: adopted. By zone the
median gains 0.09 in Mougins, nothing in Luynes (15 % lose, 15 % win) and in Saint-Médard. The plugin compares the masks
at low resolution, which is faster: same mask as the rule 97 times in 100, 0.793, 8 % lose (`roof_click_plugin.py`).

**SAM models on B** (click, box): tiny int8 shipped 0.734, 0.859; tiny fp32 0.750, 0.858; base+ 0.771, 0.763; large 0.769,
0.814; SAM 3 0.826, 0.836 (11 % lose at the click, 15 % at the box). None meets the rule.
