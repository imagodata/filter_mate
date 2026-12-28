---
name: spatial-statistics
title: Hot spots, clusters and scores
description: hot spots, clusters, multi-criteria scores
metadata:
  version: 1
  plugin_min: 5.2.0
  tools: describe_layer, layer_statistics, find_algorithms, describe_algorithm, propose_processing, run_algorithm, set_layer_style
  trust: builtin
---

# Hot spots, clusters and scores

## Name the question

Four questions look alike and are not: where are the features dense (a density), do they form groups (clusters),
is their pattern more grouped than chance would make it (a test), which places score best on several criteria
(a score). Say which one the request asks, in one sentence, before choosing a method. A map of points already
shows the pattern: a method is worth running when it adds a number or a boundary.

Read describe_layer for the geometry type, the count, the CRS and the fields. Distances need a metric CRS: a
layer in degrees is reprojected first (find_algorithms: reproject), or the result is said to be in degrees.

## Density

- A kernel density (find_algorithms: heatmap) spreads each point over a radius. The radius decides the picture:
  small, it shows each cluster of houses; large, it shows the town. State the radius and its unit, and offer a
  second one when the user hesitates. A weight field turns a density of points into a density of what they
  carry (people, sales).
- Counts in a grid of squares or hexagons, or in the zones of the user, give a number per cell that can be
  filtered and charted. The size of the cell decides the picture as the radius does.
- A density of events mostly redraws where people are. For a question about risk or performance, divide by what
  is exposed (residents, vehicles, customers) and map the rate. Say which one the map shows.
- A heatmap has no test behind it: call its red areas dense, never significant.

## Clusters

- By distance (find_algorithms: dbscan): two settings, the greatest distance between neighbours and the least
  size of a group. Points in no group are noise, kept as such. A change of distance changes the groups: state
  both settings, and what share of the points is noise.
- By number (find_algorithms: kmeans): the user gives the number of groups; every point gets one, even a lone
  one. Groups follow coordinates only, not attributes. Use it to split a territory into a given number of
  sectors, not to find whether groups exist.
- After a run, layer_statistics grouped by the cluster field gives the size of each group; set_layer_style
  draws them by category.

## More grouped than chance?

The nearest neighbour index (Nearest neighbour analysis in the Processing toolbox: it makes no layer, so the user
runs it, not you) compares the mean distance to the
nearest point with the one a random scatter would give: under 1 grouped, over 1 spread, with a z-score. The
scatter it compares with may fall anywhere in the rectangle around the points: events that can only happen
along roads or where people live come out grouped whatever they are. Say so, and compare a rate per exposed
unit instead when the question is a risk. Statistical hot spots and spatial
autocorrelation (Getis-Ord, Moran) come only from a provider installed in this QGIS: search it, and when none
answers say that the test is not available here. Never compute one by hand from a formula.

## Scores from several criteria

1. The criteria, each a numeric field of the same features, with its direction: more is better, or less is.
   Missing values stay missing: a feature without a criterion gets no score, never a zero.
2. The same scale for all: each rescaled from 0 to 1 between its minimum and maximum (layer_statistics gives
   them), reversed when less is better. A few extreme values squeeze the others: say so, or rank instead.
3. The weights are the user's, and add up to 1. With none given, equal weights, said as a choice.
4. The score as a field of a new layer (find_algorithms: field calculator), the rescaled criteria kept beside
   it so that a rank can be checked: it filters and styles like any layer. A field added to the layer of the
   user would put it in editing, and FilterMate does not filter a layer being edited.
5. Say how stable the result is: change the main weight by a tenth and say whether the first places move.

## Running it

Find the algorithm with find_algorithms, read describe_algorithm for its parameters and units, then
run_algorithm; propose_processing shows an editable card first when the user wants to review the settings. The
output is a new layer, undone with the turn.

## What never to do

- Never report a pattern without the settings that made it (radius, distance, cell size, weights).
- Never compare two densities drawn with different settings or colour scales.
- Never read a score to more digits than its criteria have: a difference of a hundredth is no difference.
- Never present a cluster or a score as a cause: it says where, not why.

## Where to look

- QGIS vector analysis algorithms and their installed parameters:
  https://docs.qgis.org/latest/en/docs/user_manual/processing_algs/qgis/vectoranalysis.html
- QGIS interpolation and heatmap: https://docs.qgis.org/latest/en/docs/user_manual/processing_algs/qgis/interpolation.html
