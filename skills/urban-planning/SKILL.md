---
name: urban-planning
title: Urban planning and zoning
description: zoning, easements, land take of a plan
metadata:
  version: 1
  plugin_min: 5.2.0
  audience: chat
  tools: list_layers, describe_layer, field_values, layer_statistics, find_algorithms, describe_algorithm, run_algorithm, apply_filter, cross_filter
  trust: builtin
---

# Urban planning and zoning

## Start with the planning question

Identify what the user must decide: the zoning of some parcels, the constraints on a site, the land a plan still
offers, or the land taken between two dates. A reading changes no layer. Use the words of the plan in force: a
French PLU or PLUi has zones U, AU, A and N, prescriptions, information perimeters and public easements (SUP);
another country has its own districts. A commune under the national rules alone has no zoning to read: say so,
never draw one. A French municipal map (carte communale) has sectors where building is allowed or not, and no
zones.

Use list_layers and describe_layer to find the zoning, the prescriptions, the easements, the parcels and the
buildings. Read the schema before choosing fields. In the French standard a zone carries a standard type
(typezone: U, AUc, AUs, A, N), a local label (libelle), a long label and the date of validity of its document;
the local label differs from one commune to the next, the standard type does not. AUc is open to building under
conditions; AUs stays closed until the plan is changed. Use field_values for the codes
actually present. Record which document each layer comes from, its date and whether it is in force or a draft.

## Establish what the map can say

- A zone tells which chapter of the written rules applies. Heights, setbacks, floor area and uses are in that
  text, not in the geometry: never state a rule from a zone code alone.
- Parcels and zones are drawn by different sources and do not align to the metre. A parcel across two zones is a
  real case; a strip of a few square metres is usually a drawing gap. Measure the share of each parcel per zone
  and state the threshold under which a strip is ignored.
- A prescription or an easement applies where its perimeter lies, whatever the zone. List them separately, with
  their type and the act that created them when the layer says it.
- layer_statistics measures in metres and square metres whatever the CRS. An algorithm counts in the units of
  the CRS of its layers (describe_layer says it): reproject a layer in degrees before an overlay or a buffer.
- Zoning says what is allowed, not what is built or natural today. Land take is measured on land cover or
  land use at two dates, never deduced from the zoning.

## Carry out the study

- Zoning of parcels: for "which zone is this parcel in", cross_filter from the chosen parcel to the zones with a
  small negative buffer (the parcel shrunk by a metre): a neighbouring zone that only shares its edge is not
  kept. For "the parcels of this zone", cross_filter from the zone to the parcels with coverage_min, the least
  share of a parcel inside the zone. For a table of every parcel, find_algorithms (intersection), read
  describe_algorithm, then run_algorithm on the parcels and the zones: each part keeps the fields of its parcel
  and of its zone. The area of a part is no longer the area of its parcel: its share is its area over the
  recorded area the parcel carries. Report parcels across several zones as such.
- A value computed to filter on (a share, a surface) is made by an algorithm, in a new layer (find_algorithms:
  field calculator, extract by expression). A field added to a layer of the project puts it in editing, and
  FilterMate does not filter a layer being edited.
- Constraints on a site: cross_filter from the site to the prescriptions, the easements and the risk or heritage
  perimeters, one answer per layer, with the features found and their type. A layer that is missing is a
  constraint not checked, never a constraint absent.
- Land still offered: apply_filter on the zones open to building (U and AUc in the French standard, never AUs
  as it stands), then the parcels inside them with coverage_min; a parcel with no building,
  or with a low built share, is a candidate only. Access, slope, ownership, servitudes and the rules of the zone
  decide: list what was not checked.
- Area per zone type: layer_statistics with measure area grouped by the standard type; overlapping documents are
  counted once only after choosing which one applies.
- Land take between two dates: compare the same land cover source at both dates with the same classes; a change
  of method between editions is not a change on the ground.

When the zoning or the parcels are missing, say which layer the study needs and where it is published (below). Bringing it in
is a task of its own (see open-data): never type a layer identifier from memory. Say the source and its date
in the answer.

## Panels for this trade

When the user wants panels, a short duo answers most needs: above, a list of the zone types to choose from, on
the zoning; below, on the parcels the filter keeps: their count, their total recorded area (a figure that sums
the field) and their list. A chart of a panel counts features: areas per zone type go in the answer, as a
table. One question per duo: zoning, constraints, land offered.

## What never to do

- Never present a map reading as a planning certificate or a legal opinion: the document in force and the
  authority decide.
- Never merge a draft plan with the plan in force, nor two documents of different dates, without saying it.
- Never conclude that a site is free of constraints because the layers of the project show none.
- Never edit the zoning or the parcels to test a scenario: work on the output of an algorithm.

## Where to look

- French standard for planning documents (zones, prescriptions, fields):
  https://cnig.gouv.fr/
- National portal of the planning documents in force: https://www.geoportail-urbanisme.gouv.fr/
- QGIS overlay algorithms and their installed parameters:
  https://docs.qgis.org/latest/en/docs/user_manual/processing_algs/qgis/vectoroverlay.html
