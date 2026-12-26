---
name: panel-design
title: Arrange or split your custom panels
description: Order, group or split custom panels
metadata:
  version: 3
  plugin_min: 5.2.0
  tools: split_module, set_module, set_widget, ask_user
  trust: builtin
---

# Design custom panels that work together

This skill arranges the custom panels there are. It does not make a panel nor a widget (see modules), nor set EXPLORING,
FILTERING or EXPORTING (see panels).

Use it to lay out the custom panels of the project in the FilterMate dock: what goes in which panel, in which order,
and when a panel of many widgets becomes several. The custom tabs sent with the request list each panel and its
widgets by id (m1.w3): read them first, never guess an id.

## One panel, one question

- A panel answers one question: which zones, how many features, how a value spreads. A dock shows about six widgets
  without scrolling: past that, split the panel rather than stack more.
- Reading order, from the top: what chooses (lists of zones, values, ranges), then the numbers, then the charts.
  set_widget with options.position alone (0 is the top) moves a widget among those its panel shows; with
  options.folded true a card starts folded (any widget laid out in groups, a figure anywhere): what is read less
  often takes one line.
- Each widget is a card with its name, its layer and an arrow that folds it, in the order of the panel (layout groups,
  the default); layout rows shows them one under the other, without cards. No widget has a button to turn it on. place top or bottom says on which side of the splitter it opens. Titles short (24 characters at most), in the words
  of the user. set_module changes the layout, the place and the title.

## Panels that work together

Panels on the same layers work as one: each adds its own conditions to the filter of a layer, and the counts, lists
and charts of the others follow. A split loses nothing, as long as:
- a spatial list stays with the filters of its layers, its own and its targets: one pass chains them, two panels
  would not. FilterMate never proposes that cut; do not describe it in parts either. What only shows (numbers,
  charts) can go to another panel;
- a field of a layer keeps one widget that filters it across the panels: two would both narrow the layer, and the
  user would not see why.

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
