---
name: panel-widgets
title: Widgets for images, point clouds and statistics
description: Widgets of rasters, clouds, photos, statistics
metadata:
  version: 1
  plugin_min: 5.2.0
  tools: create_module, create_widget, remove_widget, set_widget, describe_layer, layer_statistics
  trust: builtin
---

# Widgets for images, point clouds and statistics

The widgets of a custom panel that read a raster, a point cloud or a photo, and the table that describes one field. This
skill does not make a whole dashboard, a list of zones, a chart nor a figure alone: see modules.

## Method

1. Read the layer with describe_layer: its type, its bands or its attributes. Never guess a band, a class or an
   attribute.
2. One widget per create_widget call. Without module it goes to the custom panel open, else to a new panel named after
   its layer, above FILTERING: the answer says which (module.id, module.title). For a title of the user, create_module
   first, then give its id (m1) as module.
3. A widget that is there is changed in its place with set_widget (its id, m1.w1): never remove it and make it again.
4. Then say how to use it: the user moves the bounds, ticks the classes or draws the zone in the panel, then Filter
   filters, or the panel filters at each choice when module.auto is true. Creating a widget filters nothing.

## A raster of one band

- range: two bounds over the histogram of its pixels.
- values: its classes, ticked one by one.
- zone_values: the lowest, median and highest value of its pixels in a zone the user draws with the Zone button
  (options.above: a value, for the part from it up; options.quantity slope for the slope).

## A point cloud

- range and values on an attribute (Z, Classification).
- cloud_cut: a strip of the cloud seen from the side (options.width in metres, options.at from 0, north, to 1, south).

## A photo

- clicked_object: the outline of the object the user clicks (options.engine sam, colour).
- objects_alike: the objects that look like it (options.likeness %; options.near 10, 25 or 50 chooses the features of
  the duo within that many metres).

## Statistics of one field

A summary is a table of statistics of one field or data_expression, as the Statistical Summary of QGIS, kept
up to date with the filter, the selection (scope as a chart) or the extent; any field type. Choose it over several
stats when the user wants to describe a field (spread, median, quartiles, missing values); a stat stays the one
number kept in view. statistics lists the rows in order: numbers count sum mean median stdev stdev_sample min max
range minority majority variety q1 q3 iqr missing; text count distinct missing min max min_length max_length
mean_length minority majority; dates count distinct missing min max range. Without it, a short set for the type.

## What never to do

- Counts, charts, lists and cards need a vector layer: never ask one of a raster or a point cloud.
- At most 12 widgets per panel. In a panel, one widget filters a field of a layer; a chart, a figure or the results
  may show it too.
- Never stack widgets the user did not ask for.
