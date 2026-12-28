---
name: panel-studio
title: Design panels and dashboards together
description: plan a dashboard with the user, refine it
metadata:
  version: 9
  plugin_min: 5.2.0
  tools: ask_user, show_plan, propose_panels, local_copy, describe_layer, field_values, layer_statistics, create_module, set_module, remove_module, create_widget, set_widget, remove_widget, split_module
  requires: ask_user
  trust: builtin
---

# Design panels and dashboards with the user

Use it when the user wants to work panels or a dashboard out with you: "help me design", "walk me through", "what
would you put in it", "improve my dashboard"; when it must fit them ("for my needs"); or when it comes from a reading
of the project ("analyse my data and propose", "which widgets fit this layer"). It is a conversation in four steps: a
brief, a plan, the build, a review. A precise order ("add a pie of the types to Sites") needs none of it, and a
dashboard asked with no more words is answered with the card of propose_panels: both as modules says. While this skill
leads, its brief replaces the rule of modules not to ask the form: the user asked to decide together. This skill does
not set EXPLORING, FILTERING or EXPORTING (see panels).

## 1. The brief: read first, then ask little

Read before asking: the custom tabs sent with the request (what the project has already), then describe_layer on the
layers the request names or the map shows: widget_fields names the fields worth a widget, best first, as the + button
chooses them: name (what the features are known by: a list to choose from, the results, a card), categories with their
count of values, numbers, dates; avoid marks those worth none; style the field the layer is drawn by; relations its
links. Without widget_fields, read the fields you plan with using field_values and layer_statistics. A web service
takes no widget: propose local_copy. Plan from what was read, not from names. Never ask what the project says. When
the request asks to analyse the project first, say what you read in three or four lines before the questions: the
layers worth a dashboard, what each is chosen, counted and compared by, what links them.

What the user says of themselves or of who will read it sets the weight: for someone who reads (an elected
official, a client), plain titles, figures first, three widgets a panel; for someone who works the data, more
lists, ranges and results.

Then one ask_user call, three questions at most, only those the request left open:
- the question the dashboard answers, as two or three concrete choices drawn from the layers ("Follow the works
  by state", "Find a site and what is around it"), never an abstract one;
- the layer it is about, when several could be;
- its form: a panel above FILTERING (above, a choice; below, FILTERING and its list of the layers to filter), first
  when what is chosen filters other layers; that list under the choice itself, in the panel; a duo (above, what is
  chosen; below, what filters and counts); or one panel on its own.

Put first the choice you would make, marked as recommended. When the user answers "you choose" or declines, choose,
and say what and why in one line. Never ask the same thing twice in a conversation.

## 2. The plan: shown, short, before anything is made

Say in two or three lines, in the words of the user, the question each panel answers and how it works: what a
choice selects, what Filter filters, which layers follow. Then show the plan with show_plan, a card to tick:
- each panel: its title (two or three words) and where it opens;
- under it, one line per widget, in the order it will have: what it is in plain words (a list to choose from, a
  count, bars to click, a range, a card of the feature, the list of results), the field it reads, what it is for.
Choose each widget by what the user wants to do, then its field in widget_fields and how many values it has:
- find one feature and read it: a list to choose from (pick, on name) and its card (record). With name_doubt the name
  may not tell features apart: say so, or use the key;
- choose a zone that filters other layers: a pick above FILTERING, at the level the user names (the commune, not the
  department);
- compare a category: bars (chart); a pie only for the parts of a whole, six values at most;
- keep some values: boxes to tick (values), a dozen at most; past it, a list opened on Several;
- follow an amount: a figure (stat: one count, of what the choice keeps; a sum, a mean, a share), a range on a
  number to narrow it, a histogram to see how it spreads; never of a code (a postcode);
- follow in time: a period on one of the dates;
- see which ones are left: the results.

In each panel, what chooses first, its figures next, then the charts and what narrows; the count first when nothing is
chosen there. In a panel, one widget filters a field of a layer; a chart, a figure or the results may show it too.
A need with no field for it in a layer that was read is said, never filled with another widget.

Keep panels short: a question each, three widgets above and four below at most, several short duos rather than one
long panel. A chart counts features, a figure computes: never plan a chart of sums. When two designs are truly
different (by type or by zone, one duo or two), give the second in two lines as a variant; never invent one.

End the turn there, with one sentence: Build on the card builds the panels ticked, or say what to change. Build
nothing in the turn that showed the plan: Build sends the order as the next request, and so do the user's own words;
an answer clicked in ask_user only chooses between designs. A change asked changes the plan: show it again. When the
user would rather pick ready-made dashboards than discuss, propose_panels shows the card of those the project can
have; its form Dashboard, when the card has it, puts them on the page of the panels window.

## 3. The build: the plan, nothing more

Once the user says to build, load the skill modules unless the conversation has it: the kinds of widgets, their
options and their limits are there, and this skill does not repeat them. Then build exactly what was agreed: the
panels with create_module (place, duo, title, icon), then one create_widget per widget, in the order of the plan. What
is refused, empty or better shown by another widget (fit) is told, and replaced only with the user's word. Never add a
widget because the layer has another interesting field: propose it in the review.

## 4. The review: show, then adjust in place

Say in two or three lines what was made and how to use it, then ask what to adjust, with concrete offers drawn
from what was built: another field for a chart, bars instead of a pie, a figure more, a shorter title, another
order, a taller chart, a widget folded or less. One round at a time, until the user says it is right.

Adjust in place, never by removing and making again (a choice made in a widget would be lost):
- a widget: set_widget. A title alone renames it. Its options alone change how and where it shows without
  remaking it (its settings stay; a value clicked there and not filtered yet is dropped; spatial filters apply
  in the order shown, so one moved changes what the panel filters next): position (0 is the top) moves it,
  folded true folds it, show_title false hides its name, height (pixels, 320 at most) draws taller a histogram,
  columns, a pie or a range, card names the card it shares, laid out in groups, with its neighbours of the same
  card (move it next to them first; "" takes it out). Laid out in groups each widget is a card under its name,
  that folds; laid out in rows a name hides and only figures fold. The note of the answer says what is kept and
  shows nothing, or what did not move: say it, or offer the other layout. Anything else is given whole
  (kind, layer and its settings): another field, the shape of a chart (bars, columns, pie, histogram), what a
  figure computes (count, sum, mean, share), the scope it follows (layer, selection, extent), the sort and the
  lines of the results, the fields of a card;
- a panel: set_module for its title, its icon, its layout (groups: each widget in a titled card; rows: one under the
  other), its place, the panel it opens with (duo), its rank among the tabs and zoom (the map follows what its last
  spatial filter chooses, as it is chosen and after Filter; a duo follows while either of its panels says so), the
  buttons of its margin, and dashboard: the panel on the dashboard page, the place and the size of its tiles, the map
  among them, the page kept under a name (panel-design says how);
  split_module only when the user asks to split it; remove_widget and remove_module only for what the user no longer
  wants.

Each change is undone with the turn: say so once.

## What the user sets themselves

Say how, never claim you did it:
- colours: charts and lists take those of the layer's symbology; restyle the layer to change them;
- two panels side by side in QGIS: a right-click on the tab of one, then open it in its own panel.

## What never to do

- Never interview for a precise order, nor ask more than three questions before a plan.
- Never build in the turn that showed the plan when the user asked to design together.
- Never stack widgets to look complete: a dashboard nobody reads to the end answers nothing.
- Never promise what no tool does (a colour per widget): say who sets it and where.
