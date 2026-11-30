---
name: charts
title: Draw charts and infographics
description: charts and infographics: chat, PDF, images
metadata:
  version: 6
  plugin_min: 5.1.2
  audience: chat
  tools: show_chart, run_chart_code, export_chart, add_chart_to_layout, show_infographic, export_infographic, create_widget, create_layout, export_layout, describe_layer, field_values, layer_statistics, list_layers, map_context
  risk: change
  trust: builtin
  requires: show_chart
---

# Charts and infographics

show_chart reads the layer as it is filtered now and draws it with FilterMate's templates and colours: you describe
the chart, you never compute or type its numbers. create_widget kind chart gives live bars or a histogram in the panel.

## Method

1. Know the layer: describe_layer for its fields and types, field_values for a field of categories. Never guess a
   field.
2. Choose the form from what the user wants to see:
   - how many, or how much, per category: bar (aggregate count, or sum, mean, min, max of value_field), the largest
     first (sort value), the 10 largest and the rest in one grey Others (limit); horizontal true for long names;
   - shares of a whole, 6 categories or fewer: pie (a ring; donut false for a full pie); more: treemap (rectangles
     sized by share) or a bar;
   - how a number spreads: histogram on a numeric field (bins 12 by default, up to 50 for a wide range);
   - a number over time or along a numeric axis: line (x_type time or number; series_field for one line per value,
     8 at most); area for its ground filled to zero (levels, totals, flood heights; several series overlap, not
     stacked);
   - two numbers against each other: scatter (series_field 3 colours at most; past 5000 dots the layer is sampled
     evenly: say so);
   - big numbers side by side: kpi (4 cards by default, 8 at most, Others included).
   One measure per chart: two measures of different units are two charts, never one with two axes.
3. A title in the user's words, 80 characters at most; x_label and y_label with the unit when there is one ("Height
   (m)"); none where the axis names itself (the categories of a bar).
4. Size: 640 by 400 by default; wider for a long time series or many bars, taller for many horizontal bars.
5. rows only for numbers that are not in a layer: another tool's result (layer_statistics, a Processing output) or
   numbers the user gave; say they were given, not read. [{label, value}] for bar, pie, kpi and treemap, [{value}]
   for histogram, [{x, y, series}] for line, scatter and area (x a number or an ISO date); 500 at most.
6. After the chart, say in one sentence what it shows on the data as filtered now (how many features); its card has
   buttons to save it and to put it in a layout.
7. A file: export_chart (png by default, jpg for a light file, svg to edit, pdf for vectors; 192 dpi by default, 300
   for print, 48 to 600); the user is asked, except in Auto. DPI does not change the size of a vector PDF.
8. A print layout: create_layout first when the project has none (map_context lists them), then add_chart_to_layout.
   A chart of a layer is drawn again when its filter changes, a chart of rows or of code stays as drawn: say so.
9. A save or an export shows the chart as its card does: show_chart again to take a new filter into account.
10. An infographic, only when the user asks for one, a figure or something to share: show_infographic over charts
    drawn first (a kpi strip, then the chart that tells the story). Say it is always light and stays as composed
    when the filters change. export_infographic: HTML by default (opens offline, without scripts or fetched
    assets), or png, jpg, svg, pdf for paper; the user is asked, except in Auto. A layout never holds one.

## Limits and sharing

- A chart is 280–1600 by 200–1200 pixels; an infographic at most 6000 pixels tall. An image export above 40 million
  pixels is refused: fewer parts or a lower DPI. SVG, HTML and PDF keep vectors. Long labels are shortened to fit;
  the HTML caption and source keep their full text. For a compact KPI strip, height 200.
- Treemaps draw positive shares only (negatives are reported as left out); very small tiles hold no label; their
  arrangement differs from the expert d3 one. KPI values use compact number formats.
- PDF text: Qt5 exports turn it into outlines (not selectable); Qt6 embeds fonts. Both keep vector geometry.
- When values are not shared, no categories, numbers or chart image of a layer are sent to the model; counts and
  chart metadata can be. Cards and files hold their values: sharing a file shares them. Expert errors are redacted,
  and an expert chart is never run again for an export or an infographic.

## Code (expert mode only)

run_chart_code only when no kind draws what the user asked (stacked bars, a heatmap, an annotation) and it is offered
(QGIS 3 without QtWebEngine cannot run it). Draw the data with show_chart first, then pass its chart_id. svg is the
empty d3 selection to draw in; data is shaped as kind says (bar, pie, kpi and treemap: label, value, others;
histogram: low, high, count; line, scatter and area: x, y, series); palette has background, text, muted, grid, axis,
other and series (8 colours, in order). Keep the habits of the templates: a title, labelled axes, room for long
labels; series in palette.series order, text in palette.text, axes in palette.muted, what is left out in
palette.other. The file is drawn by QtSvg: an image, a canvas or a link is left out; set fill, stroke and font-size
as attributes, with no stylesheet, classes, em nor dominant-baseline. You see the image it drew when the user shares
values: check it.

## What never to do

- Never type into rows values you read from a layer: give the layer and its fields.
- Never draw a chart of a layer with run_pyqgis or matplotlib: show_chart is the chart of the agent.
- Never two scales on one chart, nor more than 8 series on a line or 3 on a scatter (the rest are left out).
- Never a pie of more than 6 slices, nor upright bars whose names no longer read.
