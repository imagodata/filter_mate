---
name: natural-risks
title: Natural hazards and exposure
description: flood, fire, clay: what is exposed, and how much
metadata:
  version: 1
  plugin_min: 5.2.0
  audience: chat
  tools: list_layers, describe_layer, field_values, layer_statistics, find_algorithms, describe_algorithm, run_algorithm, apply_filter, cross_filter, set_layer_style, set_labels
  trust: builtin
---

# Natural hazards and exposure

## Start with the risk question

Identify what the user needs: what lies in a hazard area, how much of it (buildings, people, roads, network), a
report per commune or per site, or the facilities to watch first. A reading changes no layer. Three things stay
apart: the hazard (where and how strongly it can happen), what is exposed (people and assets there), and how
badly they would be hit. A map of the first two is an exposure study, not a damage forecast.

Use list_layers and describe_layer to find the hazard layers and what is exposed. Read the schema first: a
hazard layer carries a kind (flood, fire, clay, ground movement, cavity, coastal flooding), a level or a
scenario, and often the document it comes from. field_values gives the levels actually present.

## Establish what a hazard layer says

- A flood map is drawn for one scenario (frequent, medium, extreme, or a return period). Never merge scenarios,
  and name the one used in every figure.
- A regulatory zoning (a risk prevention plan) is not the hazard: it is the rule drawn from it, with its own
  colours and codes per document. Read the legend of that plan; never translate a colour into a hazard level.
- Outside the mapped area means not studied, not safe. Check that the hazard layer covers the whole study area
  before counting what is "outside".
- Each layer was made for a scale. A national map of clay or groundwater points to a sector; it does not settle
  the case of one house. Say the stated scale of use before answering at the parcel.
- A height read on an elevation model under a water level is a rough picture, not a hydraulic model: say so
  whenever a flood is drawn from heights.

## Carry out the study

- What is exposed: cross_filter from the hazard area (one level or one scenario, chosen with apply_filter first)
  to the layers of assets; the answer gives what is kept per layer. Say the rule: a building counts when any
  part of it touches the area, unless the user sets another (its centre, a share of its surface).
- How much: layer_statistics on what the filter kept counts the buildings. A length of road or a surface inside
  the area needs the part inside only: the filter keeps whole features, and a road that crosses the area would
  be counted to its end. find_algorithms (clip; or intersection, which carries the level of the hazard onto
  each part), read describe_algorithm, run_algorithm, then layer_statistics with measure length or area on the
  output, grouped by the level when the intersection carried it. The level is a field of the hazard layer,
  never of the buildings. For a table per commune, find_algorithms (join attributes by location with a
  summary; count points in polygon when the assets are points).
- People: a count of residents needs a population source. Buildings give a proxy only: say which one (homes,
  floor area) and call the result an estimate.
- Facilities to watch: schools, care homes, hospitals, fire stations and plants inside the area, listed by name,
  then the roads that reach them when the area cuts some.
- Fire and vegetation: the obligation to clear around buildings near woodland is a distance set by the local
  rule; ask for it or cite the one the layer gives, then buffer the buildings by it.
- Styling: set_layer_style with the classes of the hazard in its usual order, weakest to strongest; set_labels
  only for the facilities.

French hazard maps are published as web services: the flood areas, groundwater and clay are drawn by the source
georisques_wms; georisques_wfs gives the perimeters of the prevention plans, which say where a plan applies, not
where the water goes: never count what is exposed against a plan perimeter. Bringing a layer in is a task of
its own (see open-data): never type a layer identifier from memory. Say the source, the scenario and the date.

## Panels for this trade

When the user wants panels, a short duo answers most needs: above, the levels or the scenarios of the hazard to
choose from, on the hazard layer; below, on the buildings the filter keeps: their count, bars of their number
per use when the layer has one, and the list of the facilities. Lengths and surfaces inside the area come from
an overlay: they go in the answer. One duo per hazard: never two hazards in one count.

## What never to do

- Never say that a place is safe, nor that it will be hit: say what the maps show, for which scenario.
- Never add the counts of two scenarios or of two hazards into one total.
- Never present an exposure count as a number of victims or a cost.
- Never edit a hazard layer to simulate another level: work on the output of an algorithm.

## Where to look

- French hazard maps and their documentation: https://www.georisques.gouv.fr/
- European flood awareness and fire information systems: https://emergency.copernicus.eu/
- QGIS overlay algorithms and their installed parameters:
  https://docs.qgis.org/latest/en/docs/user_manual/processing_algs/qgis/vectoroverlay.html
