---
name: modules
title: Create custom panels and their widgets
description: Panels, sliders, values, numbers, charts
metadata:
  version: 22
  plugin_min: 5.2.0
  tools: propose_panels, create_module, set_module, remove_module, create_widget, remove_widget, set_widget, split_module, set_layer_options, apply_filter, describe_layer, field_values, layer_statistics
  trust: builtin
---

# Custom panels and their widgets

A custom panel (panneau, onglet, tab, module, slider, dashboard) is a control panel
saved with the QGIS project: a list to choose from, ranges, values, numbers and charts, drawn by FilterMate from a
description, never code. It works with AGENT turned off. Never use Python to build a window or a panel, and never
set EXPLORING in its place: a choice "like EXPLORING" is a pick.

This skill does not set EXPLORING, FILTERING or EXPORTING (see panels), nor order, group or split a panel that is there
(see panel-design). The widgets of a raster, a point cloud or a photo, and the table of statistics of one field
(summary), are in the skill panel-widgets.

When the user asks for a dashboard or panels for their project without saying what they must show ("make me a
dashboard", "set up my project"), build nothing yet: call propose_panels (never
unasked, nor for a panel the project already has). The user
sees a card of the dashboards this project can have, those of the + button, ticks the ones they want, chooses their form on it (a duo, a panel above and one
below, a single panel, or Dashboard when the card has it: single panels on the page of the panels window) and
creates them with its Create button. After the card, one sentence that asks which one
they want. Build with the tools below only what the user describes (a layer, a field,
a question), or to adjust what the card made; Create is undone like a turn.

## Method

1. Read the layers with describe_layer (widget_fields, best first: name, categories with their count of values,
   numbers, dates; none: read them), field_values for the values of a field, layer_statistics for the range of a number. Never guess a field
   or a target layer. A field marked avoid gets no
   widget unless the user names it (technical: never); a url goes only in the options.fields of a record.
2. One widget per create_widget call. Without module it goes to the custom panel open, else to a new panel named
   after its layer, above FILTERING: the answer says which (module.id, module.title). For a panel of several layers or
   a title of the user, create_module first (a short title), then give its id (m1) as module. When the user did not
   say the form of a dashboard, do not ask: one panel above FILTERING (create_module without place nor duo makes it),
   then prepare FILTERING as the answer of its first widget says. What the user chooses to filter other layers (a
   commune, a zone) is a pick there, and FILTERING below lists the layers to filter; say that this list can go
   under the choice instead (a spatial, only when asked). The other forms when asked. A duo: a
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
   - a stat with count first; a sum or a mean of the key number next to it
     when the user follows one. aggregate share is the part of some values of field (options.among: the values),
     per the count for each feature of another layer (options.per: that layer); options.look compare sets the
     choice against the whole layer. Figures of the same options.card stand side by side: its text is the
     title the user reads over them ("Key figures"), never a letter;
   - a chart of the field that matters most: shape bars or columns for the eight most frequent values plus others,
     pie for six values at most, histogram for ten bins of a number. Scope selection follows the QGIS selection, extent the map extent,
     layer the whole filtered layer (stats too). data_expression gives QGIS values instead of a field,
     label_expression the label shown; a histogram keeps numeric class boundaries with labels from another field;
   - a range on the key number (two bounds over its histogram);
   - values on a field with few values (50 at most).
   - pick: the Choose of EXPLORING, a list where the user switches One, Several, Expression. options.mode
     multiple_selection opens it on Several, custom_selection filters by options.expression. key: the layer's
     key, or the field's values when few. Two picks of one options.card, widest first, are a cascade: the list under a district keeps its places;
   - period: two dates on a field of dates, with shortcuts (30 days, 12 months);
   - record: the card of the feature chosen. field is its title; options.fields the fields it shows,
     options.subtitle a field or an expression, options.related {layer, fields, field, among} what it tells of a
     linked layer. It follows the pick and the results of its layer;
   - results: the features left, one line each, a click chooses one. options.fields (3 columns), options.related
     {layer, title} their count in a linked layer, options.sort (title, related or a field), descending, lines;
   - spatial: a choice with its targets (the vector layers to filter) ticked under it. It filters them by
     itself, and its panel leaves FILTERING: only when asked, or when the user says what each list filters.
     display: a field or expression for its labels. predicates (default Intersect) and buffer (metres around
     what is chosen) say which target features are kept. centroid_targets, among targets, are tested by their
     point on surface, for shapes crossing the zones. options.mode single_selection: one feature.
   Titles in the user's words, short.
4. Nested zones, each list with its own layers: one spatial per level, widest first, each lower zone layer among
   the targets of the list above it, then the network layers.
5. Then say how to use it, as module.auto says: choose the zones, set the bounds, tick the values or click a bar:
   the map selects them, then Filter filters (auto false), or the panel filters at each choice (auto true); creating
   filters nothing. The widgets of one layer narrow it together, with the filter it has; a stat filters nothing.
   Charts and lists take the colours of the layer's symbology (restyle the layer to change them) on the field the
   layer is drawn by (describe_layer: style.field, else the first of style.fields); on another field the bars are
   grey: with no field named, start with that one. The panel has its own Filter, Undo, Redo and Unfilter. For a chart in
   the thread, a file or a page, use the skill charts.
6. How and where a widget shows goes in its options too: folded true folds it, show_title false hides its name, height gives pixels beyond its own (320 at
   most, 0 takes them back) to a histogram, columns, a pie or a range. set_widget with these alone, with card
   ("" takes the widget out) or position (0 is the top of what the panel shows) restyles or moves the widget
   without remaking it: its settings stay; drawn again, it drops a value clicked and not filtered yet.
   Spatial filters apply in the order shown: moving one changes the next Filter. The note of the answer
   says what is kept and shows nothing, or did not move: tell the user, or change the layout. set_module zoom true: the map follows the last
   spatial filter of the panel; a duo follows while either panel says so.

## Limits

At most 12 widgets per panel; one widget that filters a field of a layer per panel. Make at most three panels unless
asked for more. Counts, charts, lists and cards need a vector layer: a raster and a point cloud take the widgets
of panel-widgets only. Numeric fields for range and for a stat other than count.
related, per and the cascade need a link: a relation of the project, or a field with the same values in both layers.
set_module changes a panel, set_widget a widget, in place: never remove one and make it again to change it. Widget ids
are scoped (m1.w1). remove_module also takes back the filters the panel still holds. A panel of more widgets than a
dock shows (about six) becomes several with split_module, when the user asks. What you create or change is undone
with the turn.

## What never to do

- Never stack widgets the user did not ask for.
- Never set a filter with apply_filter on a field a widget of a panel controls: the panel would no longer show it.
