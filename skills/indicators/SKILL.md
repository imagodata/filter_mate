---
name: indicators
title: Build indicators per area
description: rates, densities, shares per area
metadata:
  version: 1
  plugin_min: 5.2.0
  tools: describe_layer, sample_features, layer_statistics, join_layers, add_field, find_algorithms, describe_algorithm, run_algorithm, set_layer_style
  trust: builtin
---

# Build indicators per area

## Start with what is compared

An indicator makes areas of different sizes comparable: a count divided by something. Say the three things it
needs before computing: the numerator (what is counted), the denominator (per what: residents, households,
square kilometres, the total), and the areas (which geography, of which year). A table of counts is not an
indicator yet.

- A density: per unit of surface. The surface comes from the geometry (layer_statistics and $area answer in
  square metres) or from the official field when the layer has one; say which.
- A rate: per 1,000 or 100,000 of a population that can be concerned (children for schools, not all residents).
- A share: per hundred of a total; say of what total.
- A change: between two dates, on the same areas and the same definition. A change in percent of a small number
  is large and means little: give the two values beside it.

## Read the tables before joining them

describe_layer on the areas and on the table of figures; sample_features to see how the codes are written. Most
failed joins are a code of two kinds: a number against a text ("1001" and "01001"), a code with its prefix, a
name with another spelling. Join on codes, never on names. Check the year of the geography: areas merge and
split, and a table of one year does not fit the areas of another without a table of changes.

join_layers shows the figures beside each area, writing nothing. Count the areas with no match and the rows of
the table that matched no area: both are said in the answer. Several rows per area (one per year, one per
category) need a rule first: one year, or a sum.

## Compute it

- add_field with the formula, guarded against an empty or zero denominator: such an area gets no value, never a
  zero. Round to what the data bears: one decimal for a rate, none for a count. The layer stays in editing
  until the user saves, and FilterMate does not filter a layer being edited: an indicator to filter on at once
  is made in a new layer instead (find_algorithms: field calculator).
- A figure withheld by the producer (statistical secrecy, a small count) is missing, not zero: keep it missing
  and count those areas apart.
- To move up a level (communes to a district), add the numerators and the denominators, then divide. Never
  average the rates of the parts: a small commune would weigh as much as a city. find_algorithms (statistics by
  categories) gives the sums per larger area in a table, to join_layers to its shape; a dissolve alone keeps the
  figures of one part only.
- Counts from another layer (shops per district): find_algorithms (count points in polygon, join by
  location summary), read describe_algorithm, then run_algorithm; then the division.
- A rate on a small denominator jumps from one year to the next. Under a threshold the user accepts (often a
  few tens), mark the value as fragile instead of mapping it like the others.
- layer_statistics gives the total and the mean to quote; the value of the whole territory is the sum of the
  numerators over the sum of the denominators, not the mean of the areas.

## Map it

- A rate, a share or a density fills the areas with graded colours; a count is drawn as a symbol sized by the
  number. Never fill areas by a raw count: large areas would look important.
- A change or a gap to a reference (the national value) takes two colours that part at that reference.
- To compare two maps or two years, the same classes on both.
set_layer_style draws the field; say the classes used and how many areas have no value.

## Say what it means

Give the definition in one line with the result (what over what, year, source), the areas left out and why. An
indicator per area describes the area, not each person in it. Two areas of different sizes or shapes give
different pictures of the same data: say the geography used.

## What never to do

- Never compare counts of areas of different sizes as if they were rates.
- Never fill a missing value with zero, nor with the mean, without saying it.
- Never mix two years, two definitions or two geographies in one indicator.
- Never write a computed field over a field of the user: add a new one, named for what it is.

## Where to look

- French statistics by area, definitions and geography of each year: https://www.insee.fr/fr/statistiques
- European statistics by region: https://ec.europa.eu/eurostat/web/regions
- QGIS expressions for computed fields: https://docs.qgis.org/latest/en/docs/user_manual/expressions/index.html
