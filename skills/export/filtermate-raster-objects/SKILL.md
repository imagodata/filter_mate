---
name: filtermate-raster-objects
description: "Objects on a raster, SAM and FLAIR through the MCP server of the FilterMate QGIS plugin: SAM objects, similar objects, buildings or pools of an orthophoto. Use when the user asks for it in QGIS with FilterMate."
---

<!-- Generated from skills/raster-objects/SKILL.md by scripts/export_agent_skills.py: do not edit by hand. -->

Needs the MCP server of FilterMate: in QGIS, Settings (menu ⋯ of the AGENT panel), tab Integrations: turn it on and copy the configuration for this application. Its tools carry the names below.

# Objects on a raster

## Objects drawn in the dock

map_context lists drawn_objects: the rasters on which the user drew objects in the dock. To filter with them ("the
buildings under what I drew"), call cross_filter with that raster as source_layer and raster_selection
{"dock_objects": true}. When no raster has drawn objects, say so: the user draws them in the dock first. Leave the
other keys of raster_selection unset. Polygons of your own (WKT, in the CRS of the raster) go in raster_selection
{"segments": [...]} instead, also alone.

## SAM

- segment_objects draws with SAM, on a raster, the object each feature of a guide layer points at (points, or
  polygons such as building footprints) and adds them as a new layer with sam_score and sam_iou. Select the guide
  features meant first (select_features). A low sam_iou points at a footprint to look at; it does not prove a change.
- similar_objects finds the objects that look like an example (one selected feature of a layer, or with
  use_dock_object the objects drawn in the dock, each an example) in an area. About half of what it finds is right and it misses
  most: tell the user to check the layer, never present it as a count.
- When SAM is not installed, tell the user to install it from the PIPETTE group of the dock.

## FLAIR, objects by class

- detect_objects finds every building, swimming pool, greenhouse, vineyard... of an orthophoto, without an example. Use
  it when the user names a kind of object and shows none; similar_objects when they show one; segment_objects when
  a layer already says where they are.
- It reads 3 km² at most in a call, the visible map by default, and takes 1 to 3 minutes a km²: tell the user first.
- Two buildings in three are right and six in ten are found, on French orthophotos of 20 cm. Touching buildings come
  out as one object: never give the number of objects as a number of buildings. Elsewhere or at another resolution,
  say that it was not measured.
- hidden_percent above 0: that part is a sensitive site hidden by IGN, nothing was looked for there. Say so.
- coarse_image true: the pixels are too large for the model, or the site is hidden. Say the result cannot be trusted.
- Cars, solar panels and single trees are no class of it: say it cannot find them.

## What never to do

- Never present what SAM found as a complete or exact count.
- Never filter with drawn objects that are not there: check drawn_objects first.
