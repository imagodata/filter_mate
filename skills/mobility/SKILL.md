---
name: mobility
title: Mobility and transport
description: access, transit stops, road accidents
metadata:
  version: 1
  plugin_min: 5.2.0
  tools: list_layers, describe_layer, field_values, sample_features, layer_statistics, find_algorithms, describe_algorithm, run_algorithm, apply_filter, cross_filter, propose_service_area, search_datasets, add_layer, add_osm_features, add_population, join_layers
  trust: builtin
---

# Mobility and transport

## Start with the travel question

Identify which one: what can be reached from a place (walking, cycling, driving), who is near a public transport
stop and how often it runs, or where and when accidents happen. A reading changes no layer. Fix the mode, the
time of day or the years, and the territory.

Use list_layers and describe_layer to find the stops, lines, road network, population and accidents. Read the
schema first; sample_features to see how times, dates and coordinates are written.

## Reach

- A travel time along a network is not a circle: propose_service_area draws the streets reachable from a point, in
  minutes at a stated speed. It gives lines, not polygons, and a buffer of them is not an isochrone.
- A straight-line radius (native:buffer, metres; reproject a layer in degrees first) is a first reading only. State
  the radius: around 300 m for a bus stop and 500 m or more for a station are common choices, not rules.

## Public transport

- A GTFS feed is a zip of text tables (stops, routes, trips, stop_times, calendar). add_layer does not read text
  files: the user extracts them and renames the ones needed to .csv, or adds them in QGIS as delimited text. Then
  make the stops points with native:createpointslayerfromtable (stop_lon, stop_lat, TARGET_CRS EPSG:4326).
- Without a feed, add_osm_features for highway=bus_stop or railway=station: where stops are, never how often.
- Frequency is departures at a stop for one type of day: keep the trips whose calendar runs that day, then count
  their stop_times per stop. layer_statistics is refused above 500000 features: filter first. join_layers shows
  trips beside stop_times. Several stop points of one station (parent_station) count as one.
- People served: buffer the stops with DISSOLVE true, then sum a population raster inside it
  (native:zonalstatisticsfb) or cross_filter the buildings. Say estimate, and compare with the whole territory.

## Accidents

- Read one record as what it is: in France BAAC counts accidents with someone injured, as recorded by the police,
  one file per year, with vehicles and people in separate tables joined by the accident identifier. Coordinates may
  use a decimal comma: make number fields with native:fieldcalculator, to_real(replace("lat", ',', '.')), then
  native:createpointslayerfromtable.
- Read the meaning of every code in the documentation of the year, never from memory. Do not count one accident
  once per person or vehicle.
- Count over several years, by severity and by kind of user. Small numbers move by chance: say the count behind
  each figure. A busy road has more accidents: without traffic volumes, a count is not a risk.
- Where they concentrate: qgis:heatmapkerneldensityestimation or native:countpointsinpolygon on a grid. Neither is
  a test of clustering: say so.

## Open data

search_datasets for the GTFS of the network and for BAAC (France), add_osm_features for stops, stations and
cycleways anywhere. Say the source, its date and the period.

## Panels for this trade

Above, the list of the years, severities or lines to choose from; below, the count of accidents or stops kept, bars
of their number per kind of user and their list. Rates and distances go in the answer.

## What never to do

- Never call a straight-line radius a walking time.
- Never give a stop a service it does not have: no timetable, no frequency.
- Never publish anything that identifies a person in an accident record.

## Where to look

- French road accident files and their documentation:
  https://www.data.gouv.fr/datasets/bases-de-donnees-annuelles-des-accidents-corporels-de-la-circulation-routiere-annees-de-2005-a-2025/
- GTFS reference: https://gtfs.org/
- French public transport data: https://transport.data.gouv.fr/
