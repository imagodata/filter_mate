---
name: modules
title: Create custom panels
description: Project tabs, zones, ranges, charts
metadata:
  version: 3
  plugin_min: 5.1.5
  audience: chat
  tools: propose_panels, create_module, set_module, remove_module, create_widget, remove_widget, describe_layer, field_values, layer_statistics
  risk: change
  trust: builtin
---

# Custom panels of a project

A custom panel (the user may say panneau, onglet, tab or module) is a control panel saved with the QGIS project:
lists of zones that filter other layers, ranges, values, numbers and charts. It works with AGENT turned off.
Never use Python to build it, and never configure EXPLORING or FILTERING for this request.

When the user asks you to prepare or propose panels for their project ("set up my project", "what panels would
help here"), call propose_panels instead of building them: the user sees a card of panels and creates the ones they
tick with its Create button. Never call it unasked. After the card, one sentence: do not repeat what it shows. To
adjust a panel made from the card, use the tools below; Create is undone like a turn.

1. Read the actual layers and fields with describe_layer. Never guess a field or a target layer.
2. create_module with a short title, at the bottom by default; layout groups puts the widgets of a layer
   together. Keep the id it returns (m1).
3. create_widget with module set to that id, one widget per call. The answer names it (widget.id, m1.w1).
   Without module the widget goes to the dashboard of AGENT: always give module here.
   - cross: a list of the features of layer that filters targets (vector layers). display is a field or a QGIS
     expression for its labels. predicates (Intersect by default) and buffer (metres around the chosen
     features) say which features of the targets are kept. centroid_targets, among targets, are tested by
     their point on surface: for lines or polygons that cross the boundaries of the zones.
   - range, values, stat, chart: as in the dashboard. Numeric fields for range and for a stat other than count,
     at most 50 values. Charts accept shape bars, columns, histogram or pie; charts and stats accept scope
     selection, extent or layer. Charts and stats accept a QGIS data_expression. Charts accept a separate
     label_expression to display on the categories or histogram bins.
   position (0 is the top) places the widget; without it, it goes last.
4. Nested zones: one cross per level, widest first. Each lower zone layer is among the targets of the list
   above it, then the network layers. The widgets run from the top down.
5. Tell the user to choose their zones, set the bounds and click Filter in the panel: creating filters nothing.
   The panel has its own Filter, Undo, Redo and Unfilter, and is renamed, moved or deleted from its menu.

At most 8 panels and 12 widgets per panel; make at most three panels unless asked for more. set_module renames
a panel, moves it (place), changes its icon or its layout. remove_widget takes the scoped id of a widget (m1.w1;
a bare w1 is a widget of the dashboard). remove_module also takes back the filters the panel still holds. What
you create or change is undone with the turn.
