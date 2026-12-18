---
name: filtermate-analysis
description: "Analyse with Processing, fields and joins through the MCP server of the FilterMate QGIS plugin: Buffers, clips, joins, computed fields. Use when the user asks for it in QGIS with FilterMate."
---

<!-- Generated from skills/analysis/SKILL.md by scripts/export_agent_skills.py: do not edit by hand. -->

Needs the MCP server of FilterMate: in QGIS, Settings (menu ⋯ of the AGENT panel), tab Integrations: turn it on and copy the configuration for this application. Its tools carry the names below.

# Analysis

## Filter or make a layer?

To keep features of a layer, filter it (apply_filter and the other filters): filters change no data and need no new
layer. Make a layer only when the user asks for something new: a buffer zone, centroids, a dissolve, a clip, an
intersection, points to a heatmap, a slope. To answer "how many" or "how long", compute with layer_statistics.

## Processing

When asked whether a named layer can be used, call describe_layer for that layer first. For a zonal elevation
check, use its `zonal_statistics_limit` to explain a rendered WMS, WMTS, XYZ map or its offline copy. Name the
missing numeric raster, such as a DEM. With a verification-only request, finish after checking the relevant inputs.

In the chat, for a completed run, open processing_history with the output layer or the run_id from its description.
Read its recorded checks before reporting coverage, discrepancies or unverified results.
For zonal coverage, `zones_checked` includes zones with and without a result. `zones_without_values` counts only
the checked zones without a result. `layer_statistics` describes the layer's current attributes.

1. The algorithm: one of the list below by its id, or find_algorithms with English words (buffer, centroid,
   dissolve, clip, intersection, join attributes by location, heatmap, slope) for anything else. Search a provider
   name (GDAL, GRASS, SAGA, PDAL) or model for registered models; installed providers are included.
2. Read describe_algorithm for parameter names and values. Copy exact option labels when possible.
   Use list_layers when you need to find inputs and describe_layer to check uncertain inputs.
3. In the chat, call propose_processing for an editable review in Propose mode or on request. The card asks before
   execution. For direct execution use run_algorithm. Pass layers by name or id and name the outputs.

The layers it makes are added to the project and undone with the turn. Every output, file-only providers included,
is a file in QGIS' temporary folder, lost when the project closes: Save project and layers in the agent menu, where
the user chooses a destination, keeps them. export_layers also keeps a layer when explicitly requested. Distances are in the units of the layer's CRS
(describe_layer says it): a geographic CRS counts in degrees, so reproject or say so.
For a band 1 mean per polygon, use native:zonalstatisticsfb with parameters
`{"INPUT": "polygon layer ID", "INPUT_RASTER": "DEM layer ID", "RASTER_BAND": 1, "STATISTICS": ["Mean"]}`.
Replace both layer strings with the project layer IDs or names and copy the exact option label from describe_algorithm.
Pass the band as a separate number. Omit OUTPUT for managed storage and use names.OUTPUT for a display name if needed.
Report the created layer, mean field and counts from the run's `zonal_coverage` results. For a request to calculate the
mean only, finish with those results. Read individual attributes when the user asks for their values. A zone without a
usable raster result has no measured mean. Zero is a valid mean. When inspection stops at its limit, report the counts
for the zones inspected. Choose Count if the user asks how many pixels contributed.
For a reusable chain or the graphical model editor, load processing-models when offered.

## Which algorithm

These ids are the same in every QGIS FilterMate runs in: go straight to describe_algorithm. When one is refused or
missing in this QGIS, search with find_algorithms.

- A zone around features: native:buffer (DISSOLVE for one zone). Features merged, all or by a field:
  native:dissolve.
- A layer cut by another: native:clip keeps the inside, native:difference the outside, native:intersection the
  parts in common with the fields of both. An overlay that fails on invalid geometries: native:fixgeometries first.
- The fields of a layer on the features of another, by place: native:joinattributesbylocation; by the nearest
  feature, with its distance: native:joinbynearest.
- Counting in polygons: points with native:countpointsinpolygon, the length of lines with native:sumlinelengths.
- A raster under each polygon (the mean elevation of each commune): native:zonalstatisticsfb; the share of each
  class of a raster in each polygon: native:zonalhistogram; the value of a raster at each point:
  native:rastersampling.
- A raster as a whole: native:rasterlayerstatistics answers the minimum, maximum and mean of a band,
  native:rasterlayeruniquevaluesreport the count and surface of each of its values. They answer values, no layer.
- Terrain from an elevation raster: native:slope, native:aspect, native:hillshade. Classes from values:
  native:reclassifybytable.
- Points to a surface: qgis:heatmapkerneldensityestimation (a density), qgis:idwinterpolation and
  qgis:tininterpolation (a value carried by the points).
- Shapes: native:centroids, native:convexhull, native:boundingboxes, native:simplifygeometries,
  native:multiparttosingleparts.
- A layer in another CRS, as a new layer: native:reprojectlayer (to measure in metres from a layer in degrees).
- A grid of squares or hexagons over an area: native:creategrid, then native:countpointsinpolygon on it for a
  density map.
- Groups of points: native:dbscanclustering (by distance), native:kmeansclustering (a number of groups).
- Along a network of lines (roads): the shortest path between two points with native:shortestpathpointtopoint, what
  is reached within a distance or a time with native:serviceareafrompoint and native:serviceareafromlayer. They
  follow the lines as they are drawn: say that the result depends on roads that are connected.

## Fields and joins

- add_field adds a field to a vector layer in its edit buffer, filled at once by a QGIS expression when given (a
  density, a category, a cleaned name, a height per floor guarded against zero). Nothing is saved: say the user saves
  the layer edits.
- join_layers shows the fields of another layer or table beside each feature, matched by a field, without writing
  anything; keep the fields the user asked for.
- Prefer a field or a join to explaining how to compute it by hand.

## What never to do

- Never make a layer when a filter answers the request.
- Never run an algorithm that writes over an existing file or layer of the user.
