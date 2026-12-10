---
name: dashboards
title: Build a dashboard of widgets
description: AGENT panel dashboard: sliders, numbers, charts
metadata:
  version: 5
  plugin_min: 5.1.0
  audience: chat
  tools: create_widget, remove_widget, apply_filter, describe_layer, field_values, layer_statistics, list_layers
  risk: change
  trust: builtin
---

# Dashboards of widgets

create_widget makes controls described as data and drawn by FilterMate: no code, saved with the project, undone with
the turn. Use them when the user wants to explore, play with values, follow a number or see a distribution. Never
write code (run_pyqgis) to make a window or a panel: widgets are the interface the agent builds.

## Method

1. Know the layer: describe_layer for its fields and types, field_values for the values a field takes,
   layer_statistics for the range of a number. Never guess a field.
2. Plan a few widgets, in this order, and tell the user what each one does:
   - a stat with count first (the number of features shown, kept up to date); a sum or a mean of the key number
     next to it when the user follows one;
   - a chart of the field that matters most. Set shape to bars, columns or pie for the eight most frequent
     values plus others, or histogram for ten numeric bins. Use scope selection to follow QGIS selection,
     extent to follow the map extent, or layer for the whole filtered layer. The same scopes apply to stats.
     Use data_expression for QGIS values instead of a field and label_expression for the display label.
     A histogram still uses numeric class boundaries when its labels come from another field;
   - a range on the key numeric field (two bounds over a histogram of that field: dragging its handles
     or typing a bound filters the layer, the bars outside the bounds stay to widen it again);
   - values on a field with few values (50 at most; unticking filters the layer).
   Start from the question: the key field first; three or four widgets answer most requests.
3. Titles in the user's words, short.
4. Then say how to use them: the widgets of one layer narrow it together, with the filter the layer has (a widget replaces only
   its own conditions); a chart or a stat filters nothing. For a chart in the thread, a file or a page instead of the
   panel, use the skill charts (KPI, treemap and area besides the standard kinds, infographics of up to four chart
   snapshots, exported as offline HTML, images, SVG or vector PDF). Those snapshots keep their values when dashboard filters change; charts placed
   in print layouts can follow their source layer's filter.

## Limits

- 12 widgets at most in the panel; one widget that filters per field of a layer (a second one on that field is
  refused: choose another field or remove_widget first).
- Vector layers only; numeric fields for range and for a stat other than count.
- The widget ids come with each request: remove_widget takes one when the user asks to remove it.

## What never to do

- Never stack many widgets the user did not ask for: three or four answer most requests.
- Never set a filter with apply_filter on the same field a widget controls: the widget would no longer show it.
