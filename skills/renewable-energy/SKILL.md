---
name: renewable-energy
title: Solar and wind site studies
description: solar and wind sites: exclusions, slopes, grid
metadata:
  version: 1
  plugin_min: 5.2.0
  audience: chat
  tools: list_layers, describe_layer, find_algorithms, describe_algorithm, run_algorithm, apply_filter
  trust: builtin
---

# Solar and wind site studies

## Start with the project

Identify the technology and the stage: ground-mounted solar, solar on roofs or car parks, or wind; a first
screening of a territory, a shortlist of sites, or the sheet of one site. A screening changes no layer. Ask for
the thresholds that are the user's to set (least surface, greatest slope, distances) when they are not given;
propose usual values only as such, and state every threshold used with the result.

Use list_layers and describe_layer to find the study area, the parcels, the buildings, the land cover, the
protected areas, the hazard areas, the roads, the grid (substations, lines) and an elevation raster. Read the
schema first.

## Establish what can be measured

- A screening removes what is excluded, then ranks what is left. It does not prove that a site is feasible:
  ownership, grid capacity, planning rules, the ecological study and the neighbours decide later.
- The distance to a substation is not the capacity to connect. Capacity is published by the grid operator per
  substation: use it when the layer holds it, else say it is unknown.
- A slope needs an elevation model finer than the site: a 30 m grid describes a hillside, not a parcel. Say the
  resolution of the raster used. The slope algorithm answers in degrees: a threshold in percent is converted
  first (percent = 100 x tan of the angle: 8 % is 4.6 degrees), and the unit is said with each figure.
- Energy yield depends on the place, the tilt and the equipment. Never give a production in kWh from a surface
  alone: give the surface and, when the user supplies a yield or a power density, the product with that
  figure named.
- Wind: the distance to homes is set by law in many countries (500 metres at least in France, from homes and
  from the zones a plan destines to housing) and the local plan
  may ask more; aviation, radar and heritage perimeters come as layers or not at all. A missing layer is a
  constraint not checked.
- Roofs: the footprint of a building is not its usable roof. Orientation, tilt and shade need a surface model;
  from footprints alone give a gross surface and say what share is assumed usable.

## Carry out the study

1. Exclusions: for each constraint layer, the distance asked, then one mask. find_algorithms (buffer, dissolve),
   read describe_algorithm, then run_algorithm; the masks merged are the excluded ground. List each layer with
   its distance, and the constraints with no layer.
2. Candidate ground: the study area or the parcels minus the mask (find_algorithms: difference), split into
   single parts. A site may span several parcels: dissolve the parts that touch before measuring, or say that
   surfaces are per parcel. The surface as a field of a new layer (find_algorithms: field calculator), then
   apply_filter on it for the least surface: a field added in place would put the layer in editing, which
   FilterMate does not filter.
3. Slope: from the elevation raster (find_algorithms: slope, then zonal statistics), the mean and the greatest
   slope per candidate, in degrees; filter on the threshold in the same unit. A raster in degrees of longitude
   is reprojected first. An aspect is a direction: its mean means nothing (350 and 10 degrees average to 180).
4. Grid and access: the distance to the nearest substation and road (find_algorithms: join by nearest), kept as
   fields, never as a verdict.
5. Ranking: when the user wants one, a score from the fields above with the weights they give; show the fields
   beside the score so that a rank can be checked.
6. Site sheet: surface, slope, distances, the constraints within the study distance, the parcels and their
   count. Unknowns said as unknown.

Car parks and brownfields: filter the land cover or the parcels by their recorded use and surface; a legal
obligation by surface applies to a car park as the law defines it, not as a polygon is drawn.

When a constraint or a reference layer is missing, say which layer the study needs and where it is published (below). Bringing it in
is a task of its own (see open-data): never type a layer identifier from memory. Say the source and its date
in the answer.

## Panels for this trade

When the user wants panels, a short duo answers most needs: above, the list of the communes to choose from and
the candidates as results; below, on the layer of candidates the study made: their count, their total surface
(a figure that sums the field), a range on the surface and one on the mean slope. One duo per technology.

## What never to do

- Never present a candidate as a site available or authorised.
- Never hide a threshold in a result: each exclusion is listed with its layer and its distance.
- Never infer grid capacity, wind speed or sunshine from the layers of the project when none holds it.
- Never edit the parcels or the constraints: work on the outputs of the algorithms.

## Where to look

- Solar radiation and yield per place (figures the user can supply): https://re.jrc.ec.europa.eu/pvg_tools/
- Global wind resource: https://globalwindatlas.info/
- QGIS terrain and overlay algorithms with their installed parameters:
  https://docs.qgis.org/latest/en/docs/user_manual/processing_algs/qgis/index.html
