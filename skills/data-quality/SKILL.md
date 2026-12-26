---
name: data-quality
title: Check and repair the quality of data
description: invalid geometries, duplicates, gaps
metadata:
  version: 1
  plugin_min: 5.2.0
  audience: chat
  tools: describe_layer, field_values, sample_features, layer_statistics, preview_filter, select_features, find_algorithms, describe_algorithm, run_algorithm, join_layers, add_field, export_layers
  trust: builtin
---

# Check and repair the quality of data

## Say what quality means here

Quality is fitness for a use. Ask or read which one: a delivery to a client or a standard, a network that must
connect, a layer of zones that must cover without overlap, a table that must join. Check what that use needs,
not everything. A check changes no layer; a repair is a second step, on request.

## Profile the layer first

describe_layer gives the fields, their types, the count, the geometry type and the CRS. From it, say at once
what is odd: a number stored as text, a date stored as text, a field that repeats another, a CRS in degrees for
a layer measured in metres, a layer of mixed geometry types. layer_statistics gives the range of a number
(a negative length, a year 1900, a zero that means unknown); field_values the spellings of a category (two
cases, a trailing space, an accent missing, "N/A" beside empty); sample_features shows rows as they are.

## Run the checks the use needs

Each check is a rule, a count and the features found. Use preview_filter to count the features an expression
keeps without changing anything, then select_features to show them on the map when the user wants to see them.
A layer preview_filter refuses (one held in memory) is counted with select_features and layer_statistics on
the selection.

- Missing values: a field that the use requires, tested empty. Empty, zero and "unknown" are three things: count
  them apart.
- Out of domain: a category outside the list the user or the standard gives, a number outside its range, an end
  date before its start.
- Keys: an identifier must be filled and unique. layer_statistics grouped by the key shows first the values
  met more than once. For the features themselves, find_algorithms (duplicates by attribute), read
  describe_algorithm, then run_algorithm with its output of duplicates asked for: it lists the features beyond
  the first of each value, the surplus rows, not every row concerned.
- Links: a key that points to another layer with no match there. join_layers shows the fields of the other
  layer beside each feature, writing nothing: the orphans are the features whose joined field is empty.
- Geometries: empty or missing shapes; invalid shapes (find_algorithms: check validity, which sorts valid,
  invalid and the reason); shapes drawn twice (delete duplicate geometries answers how many it found and a
  cleaned layer, not their list); parts that should be single features.
- Zones that must tile: overlaps (find_algorithms: union, run on the layer alone, which cuts out the parts
  covered twice; an intersection of the layer with itself would return every polygon) and gaps (the dissolved
  layer against the area it must cover). Lines that must connect: ends near a line without touching it. Say the
  tolerance used: under it, a gap is a drawing gap.

A layer too large for a tool (its refusal says the limit) is checked on a filter or a selection: say which part
was checked. A web service is read over its area only.

## Report before repairing

One line per check: the rule, how many features fail out of how many, and where to see them. Order by what
blocks the use first. Say what was not checked and why. Offer the report as a table only when the user asks
for a file (export_layers of the features found, or of the output of an algorithm).

## Repair on request, never in place

- A repair makes a new layer: the output of an algorithm, which the turn undoes. Fixing geometries changes
  shapes: it can drop a sliver, split a polygon or change a type; compare the counts and the total area before
  and after and say the difference.
- Removing duplicates keeps one of each: say which rule keeps it (the first met), and that the attributes of the
  others are lost unless they are identical.
- Snapping moves vertices by up to the tolerance: state it, in the units of the CRS.
- Correcting values (a spelling, a type) is an edit of the data of the user: propose the rule and the count it
  touches; add_field can hold the corrected value beside the original, in the edit buffer, until they save.
  The layer is in editing meanwhile, and FilterMate does not filter a layer being edited.

For a standard, ask for its data dictionary (fields, types, lists of values) or the reference layer: check
against what is supplied, never against a version recalled from memory.

## What never to do

- Never repair what was only asked to be checked.
- Never overwrite a source layer or file; never delete features to make a count come right.
- Never call a layer valid because one check passed: name the checks made.
- Never hide a tolerance: a result depends on it.

## Where to look

- QGIS vector geometry algorithms and their installed parameters:
  https://docs.qgis.org/latest/en/docs/user_manual/processing_algs/qgis/vectorgeometry.html
- What makes a geometry valid: https://postgis.net/docs/using_postgis_dbmanagement.html#OGC_Validity
- ISO 19157 names the elements of data quality (completeness, consistency, accuracy): use its words in a report.
