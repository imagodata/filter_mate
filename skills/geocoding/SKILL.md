---
name: geocoding
title: Geocode addresses
description: addresses, both ways
metadata:
  version: 1
  plugin_min: 5.2.0
  tools: list_layers, describe_layer, sample_features, layer_statistics, field_values, find_algorithms, describe_algorithm, run_algorithm, find_place, zoom_to, search_datasets, search_open_data, add_service_layer, add_layer, add_osm_features, cross_filter
  trust: builtin
---

# Geocode addresses

## Which case

- A place or an address the user writes in the chat: find_place, then zoom_to. The query goes to the geocoder:
  send only what the user gave, one place at a time.
- A table or a layer of addresses: never send its addresses to find_place or any other service one by one, and
  never ask a service to geocode the file: that sends the data of the project out. Join it with an open address
  base, inside QGIS, as below.
- Points to addresses (reverse): the same base, by distance.

## Read the two tables

describe_layer and sample_features on the table and on the base: which fields hold the number, the street, the
postcode or commune code, and how they are written (bis, ter, abbreviations, capitals, accents). The base is the
address layer of the project, else OpenStreetMap for a town (add_osm_features, addr:housenumber), else an address
file (BAN, France: the user downloads the file of their department and unpacks it; add_layer reads the .csv, not a
.csv.gz of the disk) or a service layer found by search_datasets or search_open_data. Never type a layer identifier from memory. Keep only the
communes of the table, so the join reads less.

## Addresses to points

1. Make the same key on both with native:fieldcalculator (FIELD_TYPE text), a new layer: commune code or postcode,
   number with its suffix, street in lower case without accents and punctuation. array() and regexp are refused
   there: nest replace(), one per character, for example
   trim(replace(replace(replace(replace(lower("nom_voie"), 'é', 'e'), 'è', 'e'), '-', ' '), '''', ' ')).
   Write the abbreviations of the table out (av to avenue, bd to boulevard) the same way.
2. Check the base for several rows with one key (layer_statistics grouped by the key): the join takes the first.
3. native:joinattributestable with INPUT the table, INPUT_2 the base, METHOD 1 (first match only),
   DISCARD_NONMATCHING true and NON_MATCHING true: one output holds the addresses found, the other the ones not
   found.
4. When the base has coordinate columns, native:createpointslayerfromtable on the output (XFIELD lon, YFIELD lat,
   TARGET_CRS EPSG:4326, or the projected columns with their CRS). When the base is a point layer, take the base as
   INPUT and the table as INPUT_2, METHOD 0: each row gets the point of its address.
5. For the addresses not found, a second pass on the street and commune only, kept apart and marked approximate.

## Check and report

- The rate found: rows matched over rows of the table, and the count of each case (exact, approximate, not found).
- Sample a few pairs; check the points fall in the expected commune with cross_filter from the boundaries.
- An exact key says nothing about the position: it is the one of the base, often the parcel or the entrance, not
  the building.

## Points to addresses

Reproject both layers to metres (native:reprojectlayer), then native:joinbynearest with INPUT the points, INPUT_2
the addresses, NEIGHBORS 1 and MAX_DISTANCE (ask: often 25 to 100 m). The field distance says how far; a point
with none within the limit keeps no address. The nearest address is not the address of the object.

## What never to do

- Never invent an address or a coordinate for a row that was not found.
- Never show a match without its kind (exact or approximate).
- Never publish the addresses of people, and never add them to a title or a label unless asked.

## Where to look

- French national address base, files by department: https://adresse.data.gouv.fr/
- OpenStreetMap address tags: https://wiki.openstreetmap.org/wiki/Addresses
