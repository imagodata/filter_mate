---
name: workflows
title: Chain the steps of a request
description: Multi-step tasks and recipes
metadata:
  version: 14
  plugin_min: 5.1.1
  audience: chat, mcp
  tools: list_layers, describe_layer, field_values, layer_statistics, sample_features, map_context, preview_filter, apply_filter, cross_filter, geometry_filter, clear_filters, select_features, zoom_to, set_layers_visibility, export_layers, save_favorite, find_place, search_datasets, search_open_data, add_layer, add_service_layer, add_osm_features, add_population, set_layer_style, add_field, set_labels, create_layout, export_layout, run_algorithm, describe_algorithm, propose_processing, propose_processing_chain, processing_history, run_recipe
  risk: change
  trust: builtin
---

# Workflows

A request of several steps is done in one turn, each step with the tool made for it. Take the chain below that fits;
leave out the steps the project already answers.

## Fewer calls

- Read once: what list_layers, describe_layer or map_context answered in this conversation holds until you or the
  user change it. Readings that do not depend on each other go in the same turn.
- A distance, an area or a relation between layers is a cross_filter or a geometry_filter, which make no layer.
  run_algorithm is for what the user wants to keep as a layer (a buffer zone drawn on the map, a dissolve, a clip).
- One call for several layers: target_layers of cross_filter and geometry_filter, layers of clear_filters,
  set_layers_visibility and export_layers take a list.
- preview_filter only for an expression you wrote; not for a condition already tested here, nor a spatial filter.
- Report once, at the end: what was kept on each layer, with the numbers the tools answered.

## Review a Processing chain

In the chat, when a user asks to review consecutive Processing steps, use `describe_algorithm` to check the parameter
and output names, then call `propose_processing_chain` with `steps` to open the review card before answering. In the
chat, use `propose_processing` with `steps` and `layout_name` when the request includes a print layout. A buffer uses `native:buffer`
with `INPUT` and `DISTANCE`. Centroids use `native:centroids`. Give each step an `id` and `algorithm_id`.
Use `{"step":"buffer","output":"OUTPUT"}` to bind a downstream parameter to the corresponding output. Check named
input layers and required fields first. If one is missing, identify its role so the user can supply it. Report
which layers were made if an input or provider changes or the user declines a later step.
In the chat, use processing_history to inspect completed outputs and their checks, and run_recipe when the user
asks to replay a saved project recipe. Use the recipe's recorded inputs and the active mode's review.

`native:intersection` returns the shared geometry and both layers' fields. `native:clip` keeps the input's fields.
In the chat, use `propose_processing` to review an intersection and its print layout:
`{"algorithm_id":"native:intersection","parameters":{"INPUT":"Parcels","OVERLAY":"Flood zones"},"layout_name":"Exposed parcels"}`.
Copy the exact layer names and requested title. The layout uses the intersection output.
Extraction by location keeps whole geometries for a spatial selection.

For example, to review centroids of buffers along rivers, pass
`{"steps":[{"id":"buffer","algorithm_id":"native:buffer","parameters":{"INPUT":"rivers","DISTANCE":40}},{"id":"centroids","algorithm_id":"native:centroids","parameters":{"INPUT":{"step":"buffer","output":"OUTPUT"}}}]}`.

## What lies near, inside or along

"The buildings within 200 m of the rivers", "the parcels the road crosses".

1. The source: select_features when the user means some of its features (one river, the communes of a department);
   nothing when its filter already keeps them; selected_only false for every feature of an unfiltered source.
2. One cross_filter: predicate Intersect for near or crossing, Are within for inside; buffer for a distance.
3. Report kept for each target. A warning that nothing was kept points at the call: check the direction of the
   predicate and the source selection before saying "none".
4. Say the other warnings as they are: a WFS layer cut by the extent of the source (a rectangle: features beside the
   source stay; a smaller source or a selection gives the exact cut), a web map (WMS, WMTS, tiles) turned into a
   still image at one resolution, with holes where its service did not answer.

## Around a place

"Show the schools around Albi", "what is within 1 km of this address".

1. find_place, then zoom_to the place.
2. geometry_filter with its extent_wkt and crs EPSG:4326 on the target layers, buffer for a distance around it.
   A place that is a feature of a project layer (a commune, a district) is better taken there: select_features, then
   cross_filter.

## Several criteria

"The industrial buildings over 10 m, in the communes of more than 5 000 inhabitants, outside the flood zone."

1. The conditions on the layer's own fields first, in one apply_filter (one expression with AND).
2. Then one cross_filter per spatial condition, operator AND so that it narrows what is left; Disjoint keeps what lies
   outside the source. Never copy the current filter into a new expression: operator AND adds the new condition alone.

## How many, by what

"How many buildings per usage", "the total length of roads by nature".

One layer_statistics: group_by for the categories, field for a sum or a mean, measure for lengths and areas. It
counts what the layer shows now: filter first when the question is about a part of it. No new layer, no field.

## A thematic map

"A map of the communes by population, with their names, to print."

1. Filters, then zoom_to the layer.
2. set_layer_style on the field: categorized for a text or a code with few values; for a number, graduated colors for
   a rate or a density, circles (proportional) for a count (inhabitants, jobs), or colors when the user asks for
   colors, with one sentence that circles or a density read better; rules for thresholds the user gives.
3. set_labels when names are asked.
4. For map layers already in the project, use create_layout with a clear title. Use export_layout if the user asks
   for a file.

## A relief map

"A terrain map of Lyon with contour lines over a satellite basemap": load the terrain skill, which gives the chain and
the values to choose when the user gives none.

## Data that is not in the project

"Add the cycle paths of Toulouse and keep those over 2 km."

1. In the chat, search_datasets on an enabled platform. In MCP, use search_open_data. Then add_layer (the user confirms it unless the chat is in Auto) or
   add_service_layer.
2. describe_layer on the new layer: its fields and values are not those you expect. Then filter it as any layer.

## What a place holds, when no layer has it

"The hospitals of Pune", "a heatmap of the restaurants".

1. find_place, then zoom_to the place.
2. add_osm_features with the tags of what is asked (amenity hospital, building, highway...) and that extent: geometry
   points to count, measure from or make a heatmap, polygons for buildings, lines for roads.
3. Then as any layer: cross_filter with buffer, layer_statistics, a style, a heatmap or a buffer zone (run_algorithm).

## How many people

"How many people live in Pune", "the people more than 2 km from a hospital".

1. find_place, then add_population with its extent_wkt and crs EPSG:4326, at the default resolution. Its total is the
   people of that rectangle: "about" how many live in and around the place.
2. The people of each polygon (districts, communes, the zones of step 3): run_algorithm native:zonalstatisticsfb
   with INPUT the polygons, INPUT_RASTER the population layer, STATISTICS [1] (sum), COLUMN_PREFIX pop_: the layer
   made has pop_sum. A density: add_field on it, decimal, formula "pop_sum" / ($area / 1000000) (people per km2;
   $area is in square metres whatever the CRS).
3. Around places (hospitals, stations): add_osm_features with geometry points on the same extent, then run_algorithm
   native:reprojectlayer to the UTM zone of the place: zone = floor((longitude + 180) / 6) + 1, EPSG:32600 + zone
   north of the equator (zone 4: EPSG:32604), EPSG:32700 + zone south; then native:buffer with DISTANCE in metres and
   DISSOLVE true. Step 2 on the buffer gives the people within that distance; those beyond are the total of step 1
   minus them (places just outside the extent are not counted: say so).
4. Say that the numbers are estimates of a model, not a census, and round them (about 1.2 million).

## Start again, or keep

- "Start again", "show everything": clear_filters on the layers you filtered, in one call.
- "Keep the result": export_layers writes the layers as filtered now, only when the user asks for files.
- "Keep this filter": save_favorite keeps the applied vector filters and raster or point-cloud clips together, only
  on request. It refuses an empty state and a name taken: ask for another name, never replace silently. A favorite is
  not replayed as a recipe step.
- "Keep the chain": when two or more run_algorithm steps worked in this session and load_skill lists
  processing-models, propose once, as an option, to open them as a reusable Processing model; load that skill on a
  yes. Never build it unasked. The chat opens a draft; the user saves it in the editor, with no expert mode.

## What never to do

- Never make a layer with run_algorithm when a filter answers the request.
- Never repeat a step that failed with the same arguments: read what the tool answered and change the call.
- Never go on with the next steps of a chain when one was refused or declined: say where it stopped.
