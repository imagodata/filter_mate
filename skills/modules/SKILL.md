---
name: modules
title: Create custom panels and their widgets
description: Panels, sliders, values, numbers, charts
metadata:
  version: 24
  plugin_min: 5.2.0
  tools: propose_panels, create_module, set_module, remove_module, create_widget, remove_widget, set_widget, split_module, set_layer_options, apply_filter, describe_layer, field_values, layer_statistics
  trust: builtin
---

# Custom panels and their widgets

A custom panel (panneau, onglet, tab, module, slider, dashboard) is a control panel saved with the QGIS project,
drawn by FilterMate from a description, never code. It works with AGENT turned off. Never use Python to build a window
or a panel, and never set EXPLORING in its place: a choice "like EXPLORING" is a pick.

This skill does not set EXPLORING, FILTERING or EXPORTING (see panels), nor lay out or split a panel that is there
(see panel-design). The widgets of a raster, a point cloud or a photo, and the table of statistics of one field
(summary), are in panel-widgets.

When the user asks for a dashboard or panels for their project without saying what they must show ("make me a
dashboard", "set up my project"), build nothing yet: call propose_panels (never unasked, nor for a panel the project
already has). The user sees a card of the dashboards this project can have, those of the + button, ticks the ones they
want, chooses their form (a duo, a panel above and one below, a single panel, or Dashboard when the card has it:
single panels on the page of the panels window) and creates them with its Create button. After it, one sentence that
asks which one they want. Build with the tools below only what the user describes (a layer, a field, a question), or
to adjust what the card made.

## Method

1. Read the layers with describe_layer (widget_fields, best first: name, categories with their count of values,
   numbers, dates; none: read them; name_doubt: say so or use the key), field_values for the values of a field,
   layer_statistics for the range of a number. Never guess a field or a target layer. A field marked avoid gets no
   widget unless the user names it (technical: never); a url goes only in the options.fields of a record.
2. One widget per create_widget call. Without module it goes to the custom panel open, else to a new panel named after
   its layer, above FILTERING: the answer says which (module.id, module.title). For a panel of several layers or a
   title of the user, create_module first (a short title), then give its id (m1) as module. When the user did not say
   the form of a dashboard, do not ask: one panel above FILTERING (create_module without place nor duo makes it), then
   prepare FILTERING as the answer of its first widget says. What the user chooses to filter other layers (a commune,
   a zone) is a pick there, and FILTERING below lists the layers to filter; say that this list can go under the choice
   instead (a spatial, only when asked). The other forms when asked. A duo: a panel with place top for what is chosen
   (bars of the best category of the layer asked about, its results, its record; no pick unless a key links the two
   layers), then one at the bottom with duo set to the id of the first, for what filters and counts (values, range,
   period, stats, charts); they open and filter together under one tab, so both bear the same title, their subject in
   two or three words ("Sites", never "Sites: list"). A panel above and one below: the same two, each with its place
   and no duo, for two subjects (other layers above and below). A panel on its own: give place; six widgets at most.
   A choice selects the features on the map and Filter filters by them (module.auto false, the default: leave it);
   auto true only when the user says each choice must filter at once. The answer names the widget (widget.id, m1.w1).
3. Start from the question, then the field: one widget for each thing the user wants, three or four in all.
   Order: what chooses, its figures, then the charts and what narrows; with nothing to choose from, the count first.
   By the need, then by the field and how many values it has:
   - choose a feature or a zone: pick, on name. pick: the Choose of EXPLORING, a list where the user switches One,
     Several, Expression. options.mode multiple_selection opens it on Several, custom_selection filters by
     options.expression. key: the layer's key, or the field's values when few. Two picks of one options.card, widest
     first, are a cascade: the list under a district keeps its places;
   - read one: record. field is its title; options.fields the fields it shows, options.subtitle a field or
     an expression, options.related {layer, fields, field, among} what it tells of a linked layer. It follows the
     pick and the results of its layer;
   - see those left: results, one line each, a click chooses one. options.fields (3 columns), options.related
     {layer, title} their count in a linked layer, options.sort (title, related or a field), descending, lines;
   - compare a category: chart, shape bars (the eight most frequent values first, the others in one bar), columns for
     a few short names, pie only for the parts of a whole, six values at most;
   - keep some values: values, boxes to tick, a dozen read well (50 at most); past it, a pick on Several;
   - narrow a number: range, two bounds over its histogram. See how it spreads: chart, shape histogram.
     A code (postcode) is no number;
   - follow an amount: stat. One count, of what the choice keeps, not one for each layer unless asked; a sum or a mean
     of a number; aggregate share, the part of some values of field (options.among), per, the count for each feature of
     another layer (options.per). options.look compare sets the choice against the whole layer. Figures of one
     options.card stand side by side under its text, a title the user reads ("Key figures"), never a letter;
   - follow in time: period, two dates on a field of dates, with shortcuts;
   - spatial: a choice with its targets (the vector layers to filter) ticked under it. It filters them by
     itself, and its panel leaves FILTERING: only when asked, or when the user says what each list filters.
     display: a field or expression for its labels. predicates (default Intersect) and buffer (metres around
     what is chosen) say which target features are kept; options.settings.buffer_value_expression takes the distance
     from a field ("width" / 2 + 5). centroid_targets, among targets, are tested by their
     point on surface, for shapes crossing the zones. options.mode single_selection: one feature.
   Charts and stats: scope selection follows the QGIS selection, extent the map extent, layer the whole filtered
   layer. data_expression gives QGIS values instead of a field, label_expression the label shown; a click on a chart
   of an expression or of the extent selects, Filter leaves it out. fit in an answer says another widget reads
   better: take it, unless the user named this one or accepted it in a plan. Titles in the user's words, short.
4. Nested zones, each list with its own layers: one spatial per level, widest first, each lower zone layer among
   the targets of the list above it, then the network layers.
5. Then say how to use it, as module.auto says: choose, set the bounds, tick or click a bar: the map selects them,
   then Filter filters (auto false), or the panel filters at each choice (auto true); creating filters nothing. The
   widgets of one layer narrow it together, with the filter it has; a stat filters nothing. Charts and lists take the
   colours of the layer's symbology (restyle the layer to change them) on the field it is drawn by (describe_layer:
   style.field, else the first of style.fields), grey on another: with no field named, start with that one. A chart in
   the thread, a file or a page: skill charts.
6. How a widget shows goes in its options too: folded, show_title false (no name), height (pixels beyond its own, 320
   at most, 0 for none; a histogram, columns, a pie or a range), card ("" takes it out). set_widget with these alone,
   or with position (0 is the top), restyles or moves it: its settings stay; a value clicked and not filtered yet is
   dropped. Spatial filters apply in the order shown. The note of the answer says what shows nothing, or did not
   move: tell the user. set_module zoom true: the map follows the last spatial filter of the panel, or of either
   panel of a duo; dashboard: its place on the dashboard page (panel-design).

## Limits

At most 12 widgets per panel. In a panel, one widget filters a field of a layer; a chart, a figure or the results may
show it too. At most three panels unless asked for more. Counts, charts, lists and cards need a vector layer: a raster
and a point cloud take the widgets of panel-widgets only. related, per and the cascade need a link: a relation of the
project, or a field with the same values in both layers. set_module changes a panel, set_widget a widget, in place:
never remove and remake one. remove_module also takes back the filters the panel still holds. A panel of more than
about six widgets becomes several with split_module, when the user asks. All of it is undone with the turn.

## What never to do

- Never stack widgets the user did not ask for.
- Never set a filter with apply_filter on a field a widget of a panel controls: the panel would no longer show it.
