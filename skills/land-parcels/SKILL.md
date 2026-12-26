---
name: land-parcels
title: Land and cadastral parcels
description: parcels, built share, land reserves, sale prices
metadata:
  version: 1
  plugin_min: 5.2.0
  audience: chat
  tools: list_layers, describe_layer, field_values, sample_features, layer_statistics, find_algorithms, describe_algorithm, run_algorithm, apply_filter, cross_filter
  trust: builtin
---

# Land and cadastral parcels

## Start with the land question

Identify what the user needs: find parcels by their reference, describe a parcel or a holding, measure how built
it is, shortlist land for a project, or read sale prices. A reading changes no layer. Keep the date of the
cadastre in view: parcels are divided and merged, and a reference of last year may no longer exist.

Use list_layers and describe_layer to find the parcels, the buildings, the owners' table and the sales. Read the
schema first. A French parcel is named by its commune code, its section and its number, joined in one identifier
(often idu or id); contenance is the area of the tax record, in square metres. Use field_values for the sections
or the communes present, sample_features to see how references are written (leading zeros, prefix) before
filtering on them.

## Establish what the cadastre can say

- The cadastral plan is a tax document: its lines are not surveyed boundaries. Never present a distance to a
  parcel edge as a legal limit; a surveyor's boundary plan does that.
- contenance and the area of the drawn shape differ, by a few percent on old sheets. Say which one a figure uses;
  use the recorded one for a deed, the drawn one for a comparison with other layers.
- A holding is the adjoining parcels of one owner. It needs an owner key in the data: never rebuild it from
  proximity, from a shared address or from a similar name.
- Names of private owners are personal data. Use them only when the layer of the user holds them, keep them out
  of titles, labels and exports unless the user asks, and never look them up elsewhere.
- A building drawn on the plan may be gone, and a new one may be missing: the built share is as old as the plan.

## Carry out the study

- Find parcels: apply_filter on the commune, the section and the number as they are spelled; for parcels under a
  drawn area or along a road, cross_filter from that layer.
- Parcel sheet: reference, recorded and drawn area, the zone and constraints it lies in when those layers are in
  the project, the buildings it holds. One answer per parcel, the unknown said as unknown.
- Built share: find_algorithms (overlap analysis: for each parcel, the area and the percentage that a second
  layer covers), read describe_algorithm, then run_algorithm on the parcels with the buildings as the overlay.
  A parcel without a building keeps a share of zero: an intersection would drop it, and it is the one a search
  for reserves looks for. A building across two parcels counts in each for its part. The output is a new
  layer, which filters; a field added to the parcels themselves would put them in editing, and FilterMate does
  not filter a layer being edited.
- Land reserves: on that output, parcels with no building or a low built share, above a least area, inside the zones
  that allow the project. State each threshold. Shape, access, slope, ownership and occupation are not checked
  by this shortlist: say so, it is a list of candidates.
- Sale prices: a recorded sale can cover several parcels and several units, with one price for all. Work per
  sale, never per parcel: keep ordinary sales, one kind of property at a time, and compare medians, with the
  count of sales behind each (find_algorithms: statistics by categories; layer_statistics has no median, and
  its mean is not one). A median over fewer than about ten sales is an indication only. Never estimate the
  value of one property from them. The French file of recorded sales leaves out Alsace, Moselle and Mayotte.

When parcels or buildings are missing, say which layer the study needs and where it is published (below). Bringing it in
is a task of its own (see open-data): never type a layer identifier from memory. Say the source and its date
in the answer.

## Panels for this trade

When the user wants panels, a short duo answers most needs: above, the list of the communes then of the sections
to choose from; below, the count of parcels, their total recorded area, a range on the area and the list of the
parcels kept with their reference. For sales, bars of the number of sales per year and a range on the price: a
chart of a panel counts features, so medians go in the answer, as a table.

## What never to do

- Never join owners to parcels by anything but a key the data documents.
- Never sum the price of a sale once per parcel it covers.
- Never write a shortlist as land that is available: nobody asked the owner.
- Never edit the parcels to merge or split them: work on the output of an algorithm.

## Where to look

- French cadastre, formats and fields: https://cadastre.data.gouv.fr/
- Recorded property sales (how a sale, its parcels and its units relate):
  https://www.data.gouv.fr/datasets/demandes-de-valeurs-foncieres/
- QGIS overlay algorithms and their installed parameters:
  https://docs.qgis.org/latest/en/docs/user_manual/processing_algs/qgis/vectoroverlay.html
