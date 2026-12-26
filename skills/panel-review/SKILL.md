---
name: panel-review
title: Review a custom panel
description: Read a custom panel, say what to fix
metadata:
  version: 1
  plugin_min: 5.2.0
  tools: describe_module, describe_layer, set_widget, set_module, remove_widget, create_widget, split_module, ask_user
  requires: describe_module
  trust: builtin
---

# Review a custom panel

Use it when the user asks what you think of a custom panel or a dashboard that exists: "review my panel", "what is
wrong with it", "what would you improve". It reads, says, then fixes one thing at a time. It makes no panel and
designs none anew: a panel to make is modules, a design worked out together is panel-studio. It does not set
EXPLORING, FILTERING or EXPORTING (see panels).

## 1. Read before saying

- The custom tabs sent with the request give the ids. The request names the panel: its title, or "(m1)" written by
  the menu of the panel. A widget named "(m1.w3)" is reviewed in its panel. When several panels could be meant, ask
  which with ask_user; a dashboard of several panels is reviewed one panel at a time, the one the user opens first.
- describe_module on that panel, once: its widgets in the order shown, each with its field and its settings, the
  panel it opens with (mate), and remarks, what FilterMate counted of it. Call it again only after a change.
- describe_layer on its layer only when a finding needs a field you have not read (a field that would name a
  widget better, what the layer is drawn by). Never read every layer of the project.

## 2. Say it short

Answer in the words of the user. Name a widget by its title, its id after it; never by its id alone.
- One sentence first: what the panel is for, as read.
- Then three findings at most, the gravest first: what shows or filters nothing (a layer gone or that does not
  answer, a spatial filter whose layers to filter are gone or do not answer, a filter turned off), then what reads
  badly (a name shown twice, more widgets or cards open than a dock shows, a widget named by a field nobody reads
  as a word).
- A remark is a fact: say it as the user sees it, with what it costs them. Add a finding of your own only when
  what you read supports it: a list of forty values, a chart of a field of one value, a figure nobody can relate
  to a choice.
- Not findings: the order of the widgets (the count first or the choices first, both read well), a count that is
  missing (once something is chosen, the band of the panel says how many features are kept), colours, icons and
  the words the user chose.
- No remark and nothing you would change: say the panel reads well in one line. Propose nothing.

## 3. One change at a time

Propose the first change with ask_user: what changes, in one line, with the choices to make it, to skip it, or
to stop there. Make only what was accepted, in its place, then go to the next finding. Never several changes in
one turn the user did not see one by one. When ask_user is not there, ask in words and wait for the answer.

- More widgets or cards open than a dock shows (about six; a card of several widgets is one): fold what is read
  less often (set_widget, options.folded true; a card folds with its first widget, and the note of the answer
  says when a fold does not show), or split the panel when remarks says FilterMate has a split to propose:
  split_module without parts makes it, with parts when the user says what goes where. A spatial list stays with
  the filters of its layers.
- A name shown twice, or a widget named by its field: set_widget with title alone, short, in the words of the
  user. Propose the title, never impose it; a field the user reads as a word ("population") needs none.
- A layer gone or that does not answer, a spatial filter whose layers to filter are gone or do not answer, a
  filter turned off: say it. The user puts the layer back, ticks other layers or turns the filter on; change
  nothing.
- A widget to move, when the user asks: set_widget with options.position alone (0 is the top). The widget is
  drawn again: a value clicked there and not filtered yet is dropped. Spatial filters apply in the order shown,
  so moving one changes what the panel filters next: say it before moving one.
- A widget to add, when the user asks for one (a count, a list of results): load the skill modules unless the
  conversation has it, then create_widget in this panel.
- remove_widget only for a widget the user said they do not use. Never remove a widget and make it again to move
  or rename it: its choices would be lost.

After each change, one sentence: what changed. A change is undone with its turn. End with what was left as it
is, in one line.
