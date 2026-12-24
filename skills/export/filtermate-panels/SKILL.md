---
name: filtermate-panels
description: "Set up EXPLORING, FILTERING and EXPORTING through the MCP server of the FilterMate QGIS plugin: FilterMate panels: EXPLORING, filtering, export. Use when the user asks for it in QGIS with FilterMate."
---

<!-- Generated from skills/panels/SKILL.md by scripts/export_agent_skills.py: do not edit by hand. -->

Needs the MCP server of FilterMate: in QGIS, Settings (menu ⋯ of the AGENT panel), tab Integrations: turn it on and copy the configuration for this application. Its tools carry the names below.

# Set up the panels of FilterMate

This skill sets the sections FilterMate comes with. It does not make a custom panel nor its widgets (see modules), nor
arrange the custom panels there are (see panel-design).

FilterMate's panel keeps, for each vector layer, what EXPLORING shows (a field or an expression for the single,
multiple and custom selection) and its FILTERING options; and, for the project, the EXPORTING options. The user works
in the panel with them. layer_options and export_options read them; set_layer_options and set_export_options set
them, all or none, as the user would in the panel, undone with the turn. They need the panel open.

## Fields of EXPLORING

1. Read the layer with describe_layer, and its values with field_values when the user shares them; without values,
   start from the names of the fields and the display expression of QGIS.
2. Single selection: the most readable field, unique when possible (a name, a label). Never a technical id (fid,
   uuid, a numeric key) when a name exists. The panel keeps a field here, not an expression.
3. Multiple selection: a field too, short, that sorts and has few values (a status, a type, a zone), so that ticking
   several makes sense. Custom selection: any expression, such as a label made of two fields,
   `"nom" || ' (' || "code_insee" || ')'`.
4. The fields that link the layers (a zone id present in most layers) come first: they filter the whole network on
   one zone.
5. A real choice between two labels: in the chat, ask with ask_user. For the whole project: one set_layer_options
   call with every layer, never one question or one call per layer. Say what each layer now shows.

## Driving EXPLORING live

set_exploring does what a hand does on the panel: it shows a layer in EXPLORING, turns the buttons of its rail on or
off, presses zoom or identify. Use it when the user wants to look, pick or choose on the map themselves:

- "let me pick the buildings on the map": the layer in EXPLORING, current_exploring_groupbox multiple_selection
  (set_layer_options), then sync on to activate rectangle selection;
- "which pixels look like this field": the raster, pipette on: the next click on the map picks; detector for the
  object clicked, similar for the objects like it;
- "points of this class": the point cloud, identify on (class pipette), value_pipette for a value of an attribute;
- "follow what I choose": follow on.

The buttons of the rail, by kind of layer (tools: on or off; press: once):

- vector: sync (activates rectangle selection and synchronizes the map and the lists), follow (the map goes to
  what is chosen), link (single and multiple selections together); press zoom, identify;
- raster: preview (the pixels outside the selection hidden), pipette (pixels like the one clicked), detector (the
  object clicked), similar (objects like it), link (the style follows the range); press zoom;
- point cloud: preview (only the points kept shown), identify (class pipette), object, value_pipette, zone; press zoom.

What the panel keeps, set as the user sets it there, then moved by them:

- raster: band, quantity (value, or slope_degrees, slope_percent, aspect, hillshade, roughness of a DTM), minimum and
  maximum (null: no bound). The RANGE group becomes the active one (the pipette goes down). "Show the pixels above
  1,200 m": raster {"minimum": 1200, "maximum": null} with preview on;
- point cloud: classes (codes the cloud holds, from describe_layer), or ranges [{attribute, minimum, maximum}] on its
  attributes (Z, Intensity...), not both.

Features chosen in the lists of EXPLORING (to look at them, or as the source the user filters from): sync on, then
select_features with the expression. In Single, selecting several features opens Multiple. Multiple stays active
as the selection changes.

To filter other layers by them, cross_filter keeps its own arguments: the panel is for the user to look and adjust.

A tool on the map waits for the user's click: say in one sentence what to click. The map holds one tool at a time;
set_exploring puts the previous one down. follow, link, preview and the values change the layer itself: refused on a
layer the user protected. A button the user hid (refused with its setting) stays hidden: say they
show it again with a right-click on the rail, never change the setting for them. When in_view is false the panel is
folded behind the chat: say so; the thread offers a button that opens it. Pass show true only when the user asks to
see EXPLORING. layer_options says, in panel, what the rail shows now.

## Offering it

The user often does not know the panel can do it. Offer, never impose:

- when a request is about exploring, finding a threshold, comparing values or picking on the map, and EXPLORING or a
  widget would let the user do it themselves: in the chat, one ask_user with the choices, the recommended one first (set
  EXPLORING up for them, make a widget with a histogram to slide, or only filter now);
- after a filter on a threshold or a list of values the user may want to tune: one short line at the end of the
  answer offering that, changing nothing until they say yes;
- once per conversation and per layer; never when the user asked for a result only (a count, an export).

## Filtering options of a layer

layers_to_filter, geometric_predicates, the combine operators, buffer_value and buffer_type are what the FILTERING
panel uses when the user clicks Filter on that layer. Set them when the user asks to prepare a filter for later; to
filter now, use the filtering tools instead.

## A panel of widgets above FILTERING

When the user wants to filter other layers from what they choose in a chart, a list or a map of a panel (« filter the
schools within 300 m of the districts I pick »), the panel goes above FILTERING in the place of EXPLORING (the duo
filtering of the modules skill, which the agent makes by default). FILTERING is then the short one of the duo of the dock:
- no row for its source layer: the layer of what is chosen in the panel becomes the source;
- the relation and the distance sit on a line of the blue band of the panels;
- once something is chosen, the band says « → N matching » for the layers to filter;
- under the four words (Replace, Refine, Add, Exclude), it shows what each layer would keep.

Prepare it with set_layer_options on the layer the panel chooses in: layers_to_filter (the other layers),
geometric_predicates (Intersect unless asked) and buffer_value in metres. Never set the source layer for it. Then say
in one line what to do: choose in the panel, read the band, click Filter.

## Export options

Prepare the EXPORTING panel (layers, format, CRS, styles, folder, zip) when the user wants to export from it
themselves. When they ask for the export itself, export_layers does it: do not only prepare the panel.
