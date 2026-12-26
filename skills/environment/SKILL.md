---
name: environment
title: Environment and protected areas
description: protected areas, wetlands, impact of a project
metadata:
  version: 1
  plugin_min: 5.2.0
  audience: chat
  tools: list_layers, describe_layer, field_values, layer_statistics, find_algorithms, describe_algorithm, run_algorithm, cross_filter
  trust: builtin
---

# Environment and protected areas

## Start with the environmental question

Identify what the user needs: the areas a project footprint touches, the stakes within a distance, the surface
of each habitat or land cover under a site, or the places to avoid when choosing a site. A screening changes no
layer. Keep the footprint, the study distance and the date of each layer explicit.

Use list_layers and describe_layer to find the footprint, the protected and inventoried areas, the wetlands, the
watercourses, the land cover and the species records. Read the schema first: the kind of area, its name, its
identifier and its date are in fields, and field_values gives the kinds actually present.

## Establish what each layer means

- A protection and an inventory are not the same. A reserve, a biotope order, the core of a national park or a
  listed site carry rules; an inventory of natural interest signals a stake and carries none by itself. A
  wetland inventory says where to look: a wetland is protected by the water law where it truly is, mapped or
  not. A European site asks for an assessment of the effects of a project that may affect it, inside
  or outside its perimeter. Report each kind under its own name, never as one "protected" total.
- Areas of different kinds overlap. Summing their surfaces counts the same ground several times: give the
  surface per kind, and a total only after merging them.
- The distance of a screening is a choice of the study, not a rule: say the one used and who set it. Being
  outside a perimeter does not mean no effect: water flows and animals move.
- A species record says the species was seen there, at that date, by someone who looked. No record is not an
  absence. Sensitive species are published blurred to a grid or a commune: never read a blurred point as a
  precise place.
- A land cover map has a least mapped unit (25 hectares for the European one, far less for a national
  large-scale one): say the one of the layer before measuring a small site on it.
- layer_statistics measures in metres and square metres whatever the CRS. An algorithm counts in the units of
  the CRS of its layers (describe_layer says it): reproject a layer in degrees before an overlay or a buffer.

## Carry out the study

- Areas touched by a footprint: cross_filter from the footprint to each layer of areas, one answer per layer,
  with the names and kinds found. A layer missing from the project is a stake not checked, never a stake absent.
- Stakes within a distance: the same with a buffer in metres; give the distance to the nearest area of each
  kind when the user asks (find_algorithms: join by nearest, which measures between the shapes; a distance
  between centres would put a site that lies inside a large area kilometres away from it).
- Surface under the footprint: find_algorithms (intersection), read describe_algorithm, then run_algorithm on the
  footprint and the layer; layer_statistics with measure area grouped by kind or habitat, and the share of the
  footprint each takes.
- Choosing a site: the places to avoid first (the areas with rules, then the stakes the user names), each with
  its distance, then what is left. Avoid comes before reduce, reduce before offset: never present an offset
  surface as a way to keep a site that could be moved.
- Continuity: reservoirs and corridors of a regional scheme are drawn at a regional scale; a corridor is a
  direction to keep open, not a strip with a width.

When a reference layer is missing, say which layer the study needs and where it is published (below). Bringing it in
is a task of its own (see open-data): never type a layer identifier from memory. Say the source and its date
in the answer.

## Panels for this trade

When the user wants panels, a short duo answers most needs: above, the list of the project sites to choose from;
below, the count of areas within the distance, bars of their number per kind and the list of the areas with
their name and kind. A chart of a panel counts features: surfaces per kind go in the answer, as a table. A
second duo for the land cover under the site.

## What never to do

- Never conclude that a project has no effect: the screening lists what is touched, the assessment belongs to
  the study and to the authority.
- Never present an inventoried area as forbidden to build, nor a regulated one as a mere stake.
- Never publish or export the precise place of a sensitive species.
- Never edit the perimeters: work on the output of an algorithm.

## Where to look

- French natural heritage inventory (areas, species, how records are blurred): https://inpn.mnhn.fr/
- European protected sites and their data: https://www.eea.europa.eu/en/datahub
- World database of protected areas: https://www.protectedplanet.net/
