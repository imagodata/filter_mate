---
name: modules
title: Create custom tabs
description: Project tabs with spatial lists and shared controls
metadata:
  version: 1
  plugin_min: 5.1.4
  audience: chat
  tools: create_module, set_module, remove_module, create_widget, remove_widget, describe_layer, field_values, layer_statistics
  risk: change
  trust: builtin
---

# Custom tabs of a project

Use a custom tab when the user wants a reusable control panel for their project, especially a zone list that
filters other layers. It is saved with the QGIS project and works with AGENT turned off. Never use Python to
build it, and never configure EXPLORING or FILTERING for this request.

1. Read the actual layers and fields with describe_layer. Never guess a field or target layer.
2. create_module with a short title, bottom by default. Keep its returned id.
3. create_widget with module set to that id. Available rows:
   - cross: layer is the source, targets are vector layers, display is a field or a valid QGIS display expression.
     Features are identified by their stable unique key. centroid_targets are among targets: use a target's point
     on surface for lines or polygons crossing zone boundaries; displayed geometries stay unchanged.
   - range, values, stat, chart: the same controls as the dashboard, within this tab. Choose numeric fields for
     range and numeric aggregates, and at most 50 categories for values.
4. For nested zones, add one cross row per level from widest to narrowest. Include each lower zone layer among
   the higher row's targets, then the network layers in the appropriate targets. Rows run from top to bottom.
5. Tell the user to select their zones, set bounds, and click Filter in this tab. Creation filters nothing.
   The tab has its own Undo, Redo and Unfilter, and may be renamed, moved or deleted from its chip menu.

At most 8 tabs and 12 rows per tab. Make at most three tabs unless explicitly asked for more. remove_widget
accepts a tab row's scoped id (m1.w1); remove_module releases the filters that tab still owns. Editing a tab
and creating it are undone with the agent turn. Existing dashboard widgets remain in AGENT.
