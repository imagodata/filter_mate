---
name: panel-design
title: Arrange or split your custom panels
description: Lay out or split custom panels
metadata:
  version: 5
  plugin_min: 5.2.0
  tools: split_module, set_module, set_widget, ask_user
  trust: builtin
---

# Lay out custom panels that work together

This skill arranges the custom panels there are. It does not make a panel nor a widget (see modules), nor set EXPLORING,
FILTERING or EXPORTING (see panels).

Use it to lay out the custom panels of the project in the FilterMate dock: where each opens, what goes in which panel,
in which order, in cards or in rows, and when a panel of many widgets becomes several. The custom tabs sent with the
request list each panel and its widgets by id (m1.w3): read them first, never guess an id.

An order that says what to change ("put the chart last", "in rows") is made at once. An open one ("tidy my panel",
"which layout?") starts with what you would change, in one or two lines, and ask_user.

## Where a panel opens

By what a choice in it does:
- it filters other layers (a commune, then its buildings and roads): above FILTERING (set_module, place top and duo
  "filtering" in one call), with its choice alone or with its card; FILTERING below lists the layers to filter. A
  spatial that has its own layers to filter does it by itself: its panel opens on its own, never with FILTERING;
- it filters and counts its own layer: up to six widgets, one panel on its own (duo "", place top or bottom), or
  where it is, above FILTERING; more, propose a duo (a split, see below): what is chosen above (three widgets at
  most), what narrows and counts below (four at most). One is place top, the other place bottom with duo set to the
  id of the first; same title. A panel that reads well stays where it is;
- figures and charts to read beside the map, not to choose with: the dashboard page (below).

## One panel, one question

- A panel answers one question: which zones, how many features, how a value spreads. A dock shows about six widgets
  without scrolling: past that, fold or split rather than stack more.
- Reading order, from the top: what chooses (lists of zones, names), its figures right under it, then the charts and
  what narrows (values, ranges, dates), then the results and the card of the one clicked. Without anything to choose
  from, the count comes first. The user may want another order: theirs wins. set_widget with options.position alone
  (0 is the top) moves a widget among those its panel shows. Spatial filters apply in the order shown: say it before moving one.
- Titles short (24 characters at most), in the words of the user; the same subject never named twice in a panel.

## Cards or rows

- layout groups, the default: each widget is a card under its name, with its layer and an arrow that folds it. For
  three widgets or more, and for a panel read by someone else.
- layout rows: one under the other, without cards; a name can be hidden (show_title false; not that of a figure), only
  figures fold. For one or two widgets, or a panel to keep low.
- In groups, neighbours of the same options.card share one card: two or three figures stand side by side in it
  ("Key figures"), and two lists of linked layers become a cascade, widest first. Move them next to each other
  first; "" takes one out. The card folds with its first widget.
- options.folded true: what is read less often takes one line. options.height (pixels beyond its own, 320 at most,
  40 is one step): only a histogram, columns, a pie or a range with its histogram; the results take options.lines
  (3 to 50, 5 by default).
- The note of the answer says what is kept and shows nothing where the widget stands: change the layout or say it.
- options.icon, a word of the icons of a panel, "" for its own: only the button of a spatial filter shows it.
- set_module also sets the title, the icon, the rank among the tabs and zoom (the map follows the last spatial filter).
  margin shows (true) or hides (false) the buttons beside an upper panel or a duo: zoom, pick, flash, follow, zone,
  layer, and for a raster or a point cloud drop, object, alike, cut; {} is as every panel of its layers.

## The dashboard page

A window of its own that shows the widgets of its panels as tiles. set_module sets it with dashboard, an object:
- on true sends the panel there, false back to the dock. The panel it opens with stays: send it too;
- tiles {"m1.w2": {"column": 0, "row": 2, "wide": 6, "high": 12}}: only what changes, for a widget, for the head of a
  panel (m1) or for the map. The page is 12 columns wide (0 to 11), a row is 24 pixels high; a chart reads well at 6
  by 12, a figure at 3 by 4;
- map true puts the map of the project among the tiles, false takes it out;
- save keeps the page in the project under a name (24 characters, 12 pages at most), use shows that page again, forget
  drops it, rename is {"old name": "new name"}; the names kept come with the custom tabs of the project;
- show "relations" opens the other tab of that window, "dashboard" the page again. The answer reads it: links the panels
  follow, guessed ones they do not, follows: the layers that follow the choice of a widget. Nothing is changed there.

The page arranges its tiles itself, none on another and none with room above it: leave it so unless the user says where
or how large. The answer gives them as they stand, [column, row, wide, high]; when the note says one is not where it was
asked, say where it is.

## Panels that work together

Panels on the same layers work as one: each adds its own conditions to the filter of a layer, and the counts, lists
and charts of the others follow. A split loses nothing, as long as:
- a spatial list stays with the filters of its layers, its own and its targets: one pass chains them, two panels
  would not. FilterMate never proposes that cut; do not describe it in parts either. What only shows (numbers,
  charts) can go to another panel;
- in a panel, one widget filters a field of a layer; a chart, a figure or the results may show it too. Two panels
  may each filter it: both conditions hold, so different choices can leave nothing. Give it to one panel unless the
  user wants both.

## Splitting a panel

1. Split only when the user asks. When the request is open ("my panel is too long", "tidy my panels"), say first
   what you would do (how many widgets, which panels, what goes where) and ask with ask_user.
2. split_module without parts makes the split FilterMate proposes, from seven widgets: the layers nothing links
   apart; else what chooses apart from what shows; else the numbers apart from the charts; else the spatial lists
   apart from the values; else equal parts. Its answer gives created and how. When it refuses a long panel whose
   filters a spatial list chains, move what only shows with parts.
3. With parts, when the user says what goes where: each part is a new panel, a title and the ids of its widgets;
   the widgets not named stay in the panel, which keeps at least one. The new panels come right after it, with its
   place, its icon, its layout and the way it applies.
4. A panel of six widgets or fewer fits a dock: say so, and offer another order instead. Split it only
   with the parts the user gives.
5. Then one sentence: which panel holds what now. The filters already set stay on the layers until each panel
   filters again; the split is undone with the turn.

## What only the user does

- Two panels side by side: the user opens one in a QGIS panel of its own, with a right-click on its tab, then
  Open … in its own panel. No tool does it: say how, never claim you did it.
- A widget to another panel that already exists: the user edits the layout (the pencil) and drags it there. Never
  remove a widget and make it again to move it: its choices would be lost.
- The menu of a long panel (the button in the line above it) offers the same split (Split into panels…).
