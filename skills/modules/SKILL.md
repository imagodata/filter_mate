---
name: modules
title: Create custom panels and their widgets
description: Panels, sliders, values, numbers, charts
metadata:
  version: 14
  plugin_min: 5.1.5
  audience: chat
  tools: propose_panels, create_module, set_module, remove_module, create_widget, remove_widget, split_module, set_layer_options, apply_filter, describe_layer, field_values, layer_statistics
  risk: change
  trust: builtin
---

# Custom panels and their widgets

A custom panel (the user may say panneau, onglet, tab, module, widget, slider or dashboard) is a control panel
saved with the QGIS project: lists of zones that filter other layers, ranges, values, numbers and charts, drawn by
FilterMate from a description, never code. It works with AGENT turned off. Use it when the user wants to explore,
play with values, follow a number or see a distribution. Never use Python to build a window or a panel, and never
configure EXPLORING or FILTERING for this request.

When the user asks for a dashboard or panels for their project without saying what they must show ("make me a
dashboard", "set up my project"), build nothing yet: call propose_panels (never
unasked, nor for a panel the project already has). The user
sees a card of the dashboards this project can have, those of the + button (pairs of panels: above what
is chosen, below what filters), ticks the ones they want, chooses their form on it (a duo, a panel above and one
below, a single panel) and creates them with its Create button. After the card, one sentence that asks which one
they want. Build with the tools below only what the user describes (a layer, a field,
a question), or to adjust what the card made; Create is undone like a turn.

## Method

1. Read the actual layers and fields with describe_layer, field_values for the values a field takes,
   layer_statistics for the range of a number. Never guess a field or a target layer. A field marked avoid gets no
   widget unless the user names it (technical: never); a url goes only in the options.fields of a record.
2. One widget per create_widget call. Without module it goes to the custom panel open, else to a new panel named
   after its layer, above FILTERING: the answer says which (module.id, module.title). For a panel of several layers or
   a title of the user, create_module first (a short title), then give its id (m1) as module. When the user did not
   say the form of a dashboard, do not ask: one panel above FILTERING (create_module without place nor duo makes it),
   then prepare FILTERING as the answer of its first widget says. The other forms when asked. A duo: a
   panel with place top for what is chosen (bars of the best category of the layer asked about, its results, its
   record; no pick unless a key links the two layers), then one at the bottom with duo set to the id of the first, for
   what filters and counts (values, range, period, stats, charts); they open and filter together under one tab, so
   both bear the same title, their subject in two or three words ("Sites", never "Sites: list"). A panel above and
   one below: the same two, each with its place and no duo, for two subjects (other layers above and below). A panel
   on its own: give place; five widgets at most. Never one long panel. A choice selects the features on the map and
   Filter filters by them (module.auto false, the default: leave it); auto true only
   when the user says that each choice must filter at once. The answer names the widget (widget.id, m1.w1); position
   (0 is the top) places it, else last.
3. Start from the question: the key field first; three or four widgets answer most requests, in this order:
   - a stat with count first (the features shown, kept up to date); a sum or a mean of the key number next to it
     when the user follows one. aggregate share is the part of some values of field (options.among: the values),
     per the count for each feature of another layer (options.per: that layer); options.look compare sets the
     choice against the whole layer. Figures of the same options.card stand side by side: its text is the
     title the user reads over them ("Key figures"), never a letter;
   - a chart of the field that matters most: shape bars, columns or pie for the eight most frequent values plus
     others, histogram for ten numeric bins. Scope selection follows the QGIS selection, extent the map extent,
     layer the whole filtered layer (stats too). data_expression gives QGIS values instead of a field,
     label_expression the label shown; a histogram keeps numeric class boundaries with labels from another field;
   - a range on the key numeric field (two bounds over a histogram of that field);
   - values on a field with few values (50 at most).
   - pick: one thing chosen in a list, with a search (a district, then a place). key defaults to the unique key of
     the layer, or to the values of the field when they are few. Two picks of the same options.card, the widest
     first, are one cascade: a district chosen, the list under it keeps the places of it;
   - period: two dates on a field of dates, with shortcuts (30 days, 12 months);
   - record: the card of the feature chosen. field is its title; options.fields the fields it shows,
     options.subtitle a field or an expression, options.related {layer, fields, field, among} what it tells of a
     linked layer. It follows the pick and the results of its layer;
   - results: the features left, one line each, a click chooses one. options.fields (3 columns), options.related
     {layer, title} their count in a linked layer, options.sort (title, related or a field), descending, lines;
   - on a raster of one band: range, values (its classes) and zone_values, the lowest,
     median and highest value of its pixels (options.above: a value, for the part from it up; options.quantity
     slope for the slope). The user draws the zone with the Zone button;
   - on a point cloud: range and values on an attribute (Z, Classification), and cloud_cut, a strip of the cloud
     seen from the side (options.width in metres, options.at from 0, north, to 1, south);
   - on a photo: clicked_object (options.engine sam, colour), objects_alike (options.likeness %;
     options.near 10, 25 or 50 chooses the features of the duo within that many metres);
   - spatial: a list of the features of layer that filters targets (vector layers). display: a field or
     expression for its labels. predicates (default Intersect) and buffer (metres around the chosen features)
     say which target features are kept. centroid_targets, among targets, are tested by their point on
     surface, for shapes crossing the zones. options.mode single_selection: one feature.
   Titles in the user's words, short.
4. Nested zones: one spatial per level, widest first. Each lower zone layer is among the targets of the list above it,
   then the network layers. The widgets run from the top down.
5. Then say how to use it, as module.auto says: choose the zones, set the bounds, tick the values or click a bar:
   the map selects them, then Filter filters (auto false), or the panel filters at each choice (auto true); creating
   filters nothing. The widgets of one layer narrow it together, with the filter it has; a stat filters nothing.
   Charts and lists take the colours of the layer's symbology (restyle the layer to change them) on the field the
   layer is drawn by (describe_layer: style.field, else the first of style.fields); on another field the bars are
   grey: with no field named, start with that one. The panel has its own Filter, Undo, Redo and Unfilter, and is renamed,
   moved or deleted from its menu. For a chart in the thread, a
   file or a page, use the skill charts.

## Statistics of one field

A summary is a table of statistics of one field or data_expression, as the Statistical Summary of QGIS, kept
up to date with the filter, the selection (scope as a chart) or the extent; any field type. Choose it over several
stats when the user wants to describe a field (spread, median, quartiles, missing values); a stat stays the one
number kept in view. statistics lists the rows in order: numbers count sum mean median stdev stdev_sample min max
range minority majority variety q1 q3 iqr missing; text count distinct missing min max min_length max_length
mean_length minority majority; dates count distinct missing min max range. Without it, a short set for the type.

## Limits

At most 12 widgets per panel; one widget that filters a field of a layer per panel. Make at most three panels unless
asked for more. Counts, charts, lists and cards need a vector layer: a raster and a point cloud take the widgets
named for them only. Numeric fields for range and for a stat other than count.
related, per and the cascade need a link: a relation of the project, or a field with the same values in both layers.
set_module renames a panel, moves it (place), changes its icon, its layout or auto. remove_widget takes the scoped id of a
widget (m1.w1). remove_module also takes back the filters the panel still holds. A panel of more widgets than a
dock shows (about six) becomes several with split_module, when the user asks. What you create or change is undone
with the turn.

## What never to do

- Never stack widgets the user did not ask for.
- Never set a filter with apply_filter on a field a widget of a panel controls: the panel would no longer show it.
