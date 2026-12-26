---
name: panel-review
title: Review a custom panel
description: Read a custom panel, say what to fix
metadata:
  version: 1
  plugin_min: 5.2.0
  tools: describe_module, describe_layer, set_widget, set_module, remove_widget, create_widget, split_module, ask_user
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
  panel it opens with (mate), and remarks, what FilterMate counted and compared. Call it again only after a change.
- describe_layer on its layer only when a finding needs a field you have not read (a field that would name a
  widget better, what the layer is drawn by). Never read every layer of the project.

## 2. Say it short

Answer in the words of the user. Name a widget by its title, its id after it; never by its id alone.
- One sentence first: what the panel is for, as read.
- Then three findings at most, the gravest first: what shows nothing (a layer gone, a filter turned off), what
  misleads (two filters of one field, two widgets of one name), then what reads badly (order, length, names).
- A remark is a fact: say it as the user sees it ("the list of usages stands under the chart it changes"), with
  what it costs them. Add a finding of your own only when what you read supports it: a list of forty values, a
  chart of a field of one value, a figure nobody can relate to a choice. Colours, icons and the words the user
  chose are theirs: no finding of taste.
- No remark and nothing you would change: say the panel reads well in one line. Propose nothing.

## 3. One change at a time

Propose the first change with ask_user: what changes, in one line, with the choices to make it, to skip it, or
to stop there. Make only what was accepted, in its place, then go to the next finding. Never several changes in
one turn the user did not see one by one. When ask_user is not there, ask in words and wait for the answer.

- Order: what chooses first, then the figures, then the charts and the lists. set_widget with options.position
  alone (0 is the top) moves a widget; nothing else of it changes.
- Too long for a dock, which shows about six widgets without scrolling: fold what is read less often
  (set_widget, options.folded true), or split the panel. split_module without parts makes the split FilterMate
  proposes, from seven widgets; with parts when the user says what goes where. A spatial list stays with the
  filters of its layers.
- Two filters of one field: one is enough, each narrows the layer and the user does not see why it empties. Ask
  which one they use; remove_widget on the other only once they said so. Across two panels, the field keeps one
  widget: say which panel should hold it.
- A title twice, or a widget named by its field: set_widget with title alone, in the words of the user, 24
  characters at most. Propose the title, never impose it.
- Nothing says how many features the choices leave: propose a count, or the list of results. To make it, load the
  skill modules unless the conversation has it, then create_widget in this panel.
- A layer gone, a filter turned off: say it. The user puts the layer back or turns the filter on; change nothing.
- Never remove a widget and make it again to move or rename it: its choices would be lost.

After each change, one sentence: what changed. A change is undone with its turn. End with what was left as it
is, in one line.
