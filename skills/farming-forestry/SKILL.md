---
name: farming-forestry
title: Farming and forestry
description: fields, crops, stands, slopes, spreading areas
metadata:
  version: 1
  plugin_min: 5.2.0
  tools: list_layers, describe_layer, field_values, sample_features, layer_statistics, find_algorithms, describe_algorithm, run_algorithm, apply_filter, cross_filter, search_datasets, search_open_data, add_service_layer, add_elevation, contour_lines, set_layer_style
  trust: builtin
---

# Farming and forestry

## Start with the field question

Identify what is asked: crops and their areas, how a rotation changes, the parcels where spreading is allowed, the
stands of a forest and their access, or the slopes and aspects. A reading changes no layer. Say the crop year or
the date of the survey.

Use list_layers and describe_layer to find the parcels, stands, watercourses, roads, restrictions and elevation.
Read the schema first; field_values gives the crop or stand codes present. Read their meaning in the
documentation of the layer, never from memory.

## What the data can say

- A declared crop parcel (in France the RPG) holds what a farmer declared for aid, one crop year at a time: land
  not declared is missing, and it is neither a cadastral parcel nor an ownership. Ask for the farm identifier if
  one is needed; never guess who farms a parcel.
- A forest map (in France the BD Forêt) shows vegetation formations above a least mapped area, not a stand
  inventory: no volumes, no ages.
- copernicus_dem is a surface model at 30 m: under trees it gives the canopy. Say so for slopes in forest; a
  terrain model of LiDAR is better when the user has one.
- layer_statistics measures in metres and square metres; state hectares as square metres divided by 10,000.

## Carry out the study

- Areas by crop or stand type: layer_statistics with measure area grouped by the code. Over a zone, cut first
  (native:clip or native:intersection, after reprojecting a layer in degrees): a filter keeps whole parcels.
- Change between two years: native:intersection of the two, then the area per pair of codes. Parcel limits move
  between years: strips of a few square metres are drawing, not change.
- Slope and aspect: add_elevation, then native:slope or native:aspect (describe_algorithm first), and
  native:zonalstatisticsfb for the mean per parcel (a new layer). To keep parcels on slopes over a value,
  cross_filter with the elevation raster and raster_selection {"mode": "range", "derivative": "slope_percent",
  "minimum": 15}; a parcel is kept when any part matches, so prefer the mean for a threshold on the parcel.
- Where spreading is allowed: ask for the distances of the local rule (watercourses, dwellings, wells, slope) and
  never supply them from memory. Then native:buffer each with DISSOLVE true, native:mergevectorlayers,
  native:dissolve, and native:difference of the parcels and that area. Give the area left, per parcel, and the
  rules applied.
- Access to stands: native:joinbynearest to the roads gives the distance; a clip and layer_statistics with measure
  length gives the road length per stand. A road on the map does not say that trucks may use it.
- Restrictions (protected areas, water abstraction, nitrate zones): cross_filter from the parcels, one answer per
  layer; a layer missing is a rule not checked, never absent.

## Open data

search_open_data on ign_wfs for the crop parcels, the forest map and the watercourses (France), search_datasets for
restriction zones, add_elevation for heights anywhere. Never type a layer identifier from memory; say source and
year. Outside France, ask which national source the user holds.

## Panels for this trade

Above, the list of the crops or stand types to choose from; below, the count of parcels kept, their total recorded
area (a field) and their list. Areas computed on an overlay go in the answer, as a table.

## What never to do

- Never state a legal spreading distance, date or quantity as fact: the user's rules decide.
- Never call a shortlist of parcels allowed: it is a list of candidates to check in the field.
- Never edit the declared parcels to test a scenario: work on the output of an algorithm.

## Where to look

- French crop parcels and their fields: https://cartes.gouv.fr/rechercher-une-donnee/dataset/IGNF_RPG
- French forest map and its classes: https://cartes.gouv.fr/rechercher-une-donnee/dataset/IGNF_BD-FORET
- European Union farming and land data: https://agridata.ec.europa.eu/hub/
