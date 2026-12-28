---
name: local-government
title: Local authority services
description: facilities, reach, roads, addresses, people by district
metadata:
  version: 1
  plugin_min: 5.2.0
  tools: list_layers, describe_layer, field_values, sample_features, layer_statistics, find_algorithms, describe_algorithm, run_algorithm, apply_filter, cross_filter, search_datasets, search_open_data, add_service_layer, add_layer, add_osm_features, add_population, set_layer_style
  trust: builtin
---

# Local authority services

## Start with the question of the service

Identify what the commune or the group of communes must decide or hand over: where a facility is missing, who
lives near one, an inventory of roads, public spaces or public buildings, a check of the addresses, or figures
per district. A reading changes no layer. Say which territory (the commune, the district) and which date.

Use list_layers and describe_layer to find the boundaries, districts, facilities, roads, buildings, addresses and
population. Read the schema first: field_values gives the kinds actually present, sample_features how they are
written. The layers of the authority come before any public one: it knows what is open, closed or private.

## Facilities and who they serve

- State what counts as a facility of the kind (a public school, any school, a pharmacy on duty). A point on a map
  says nothing about capacity or opening hours.
- Near means a rule the user sets. A radius is the distance as the crow flies, not a walk and
  not a travel time along the streets: say so.
- Served buildings or people: reproject layers in degrees, run_algorithm native:buffer on the facilities with the
  radius in metres and DISSOLVE true, so that a home near two facilities counts once. Then cross_filter from that
  area to the buildings or addresses, or native:zonalstatisticsfb to sum a raster of people inside it. The
  complement (native:difference of the district and the area) is what is not served.
- Distance of each building to the nearest one: native:joinbynearest, NEIGHBORS 1; it measures between shapes.
- People per district: a population layer of the project, else add_population (a model of 30 m pixels, say it) or
  the census grid the user brings. Count facilities per district with native:countpointsinpolygon; a ratio per
  1,000 residents is a rate: divide the sums, never average the rates.

## Roads, public spaces, buildings, addresses

- Length of roads per district: find_algorithms (clip, or intersection), so that a road crossing two districts is
  cut at the limit; then layer_statistics with measure length grouped by the kind of road. Say which kinds count
  (private ways, paths) and that a drawn centre line is not the surface to maintain.
- Areas of public spaces: layer_statistics with measure area grouped by kind, after checking they do not overlap.
- Public buildings: list them with their use, area and condition fields, and what each field leaves empty. A
  building outline does not say who owns it.
- Addresses: the commune names the streets and numbers. Check duplicates (same number on the same street) by
  filtering or with native:removeduplicatesbyattribute on a copy, and buildings far from any address with
  native:joinbynearest. A table of addresses with no position is never sent to a service: in QGIS, join it to an
  address base the user has (native:joinattributestable on number, street and town written the same way) and give
  the lines left without a match.

## Open data

When a layer is missing, search_datasets for the national equipment base (BPE, France), the census grid or the
address base (BAN, France), search_open_data on ign_wfs for the IGN layers (BD TOPO, France), add_osm_features for
facilities and addresses anywhere. Never type a layer identifier from memory; say the source and its date.

## Panels for this trade

Above, the list of the districts or of the kinds of facility to choose from; below, the count of what the filter
keeps, bars of its number per kind and the list with name and address. A length or a rate goes in the answer, as a
table. One question per duo.

## What never to do

- Never say a district is served because a point lies close: say the distance rule.
- Never publish the names or addresses of residents, or a count so small that it singles a household out.
- Never edit the layers of the authority to test a scenario: work on the output of an algorithm.

## Where to look

- French national base of facilities and services: https://www.insee.fr/fr/metadonnees/source/serie/s1161
- French national address base: https://adresse.data.gouv.fr/
- French census and grid figures: https://www.insee.fr/fr/statistiques
