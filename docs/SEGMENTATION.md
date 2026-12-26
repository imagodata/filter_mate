# Objects drawn by SAM (experimental)

The two object targets of the PIPETTE group, on a raster, can use a segmentation model: SAM 2.1 tiny,
locally on the CPU.

- **Clicked object** draws the object under the click.
- **Similar objects** draws the clicked object, then every object like it in the visible map.

The objects are plain polygons. The filter applied to the other layers needs no model, and a saved filter
replays without one. Without SAM, both targets keep finding objects by their colour, as before.

FilterMate ships neither the model nor its runtime, so its package stays small and publishable on
plugins.qgis.org. Both are installed once, from the panel, after your confirmation.

## Set up

1. Select a raster and choose **Clicked object** or **Similar objects** in the PIPETTE group. A message
   offers to install SAM: onnxruntime (about 100 MB) and the model (62 MB). Nothing is installed before you
   agree, and nothing is installed at the start of QGIS. The question comes once a session; an
   **Install SAM…** button stays in the group.
2. Once you confirm, pip installs onnxruntime in the background, as a QGIS task, into your QGIS profile
   (`filtermate/python/py<version>`). The Python of QGIS is not modified, and pip keeps the numpy version QGIS
   has, so that the onnxruntime it picks loads with it. An install cut short (QGIS closed meanwhile) is noticed
   by its missing files, and the button offers it again. onnxruntime is declared by the `python_dependencies`
   key of `metadata.txt`.
3. The model then downloads from a pinned revision of
   [onnx-community/sam2.1-hiera-tiny-ONNX](https://huggingface.co/onnx-community/sam2.1-hiera-tiny-ONNX)
   into `filtermate/models/sam2.1-hiera-tiny-q`. Each file is checked against its SHA-256 before it replaces
   anything. The download can be canceled and uses the HTTP proxy set in the QGIS options.
4. If pip fails (no network, no pip), the reason is in the FilterMate log and the group shows the command to
   run by hand in a terminal (the OSGeo4W Shell on Windows): the same install, into the same folder. If the model files turn out to be damaged, a
   **Repair the model…** button replaces the bad ones.

Nothing else leaves your computer: the model runs on your CPU.

## Use

Turn the object detector or the similar objects tool of the rail on, or choose the target in the PIPETTE
group. The **Engine** list of the group switches between SAM and the colour engine.

| Gesture | Effect |
|---|---|
| Move the mouse | Outline of the object under it, once the area is prepared |
| Click | A new object, added at once |
| Shift+click | The last object, extended |
| Right click | The last object, trimmed |
| Drag a box | A new object inside the box |
| G (or Tab when QGIS lets it through) | The last object at the next granularity: a part, the object, a group |
| Escape | Rejects the proposals; otherwise removes the last object, or the last search with its clicked object |
| *Clear* | Forgets every object drawn by SAM |
| *To layer* | Adds the objects to the project as a polygon layer (memory layer, area in m² on the project ellipsoid) |

The first click of an area prepares it: about 3 s under QGIS for Windows, then about 0.1 s per gesture.

SAM proposes three outlines for each click. For a single click FilterMate shows first the one with the sharpest edge that
SAM draws again from its own bounding box; with a box, or several points, the one SAM rates best. G shows the others.
Measured 2026-12-16 on roofs drawn on the 20 cm BD ORTHO, the rule chosen on 38 roofs and read once on 53 others, three
clicks each: median overlap 0.76 with the one rated best, 0.79 with the one shown now, 0.83 with the best of the three; 8 % of
the clicks lose more than 0.05, 15 % gain as much. The gain differs by place: 0.09 in Mougins, none in Luynes and Saint-Médard.
The points of a layer (Processing, API) and *Similar objects*, where it was not measured, keep the one rated best.
A box stays the surer gesture: 0.86. The step takes about 0.1 s instead of 0.04 s.

**Similar objects** first draws the clicked object. The patches of a similar colour in the visible map, at
most 120 of them, are then proposed to SAM, followed by the 10 places of the visible map whose encoder features
look most like the clicked object's; SAM redraws each one in the background, on the window prepared for the click
when the candidate lies well inside it (no second encoding, as the search was measured). An object is kept when its area,
and its shape with *same shape*, are within the ratios of the group compared with the clicked one, and when it
looks like it: the encoder features of SAM under the two objects must point the same way (cosine at least 0.68).

The objects found are **proposals**, outlined in dashes, outside the selection: click one to keep it, right
click to reject it, Enter (or *Keep*) keeps them all, Escape (or *Reject*) rejects them all. From the third
proposal kept or rejected on, the proposals left that look more like the rejected ones than like the kept ones
(and the clicked object) are taken away, and the status says how many.

The objects are polygons in the CRS of the raster, stored with the filter like any other raster selection.
Processing (the `SEGMENTS` parameter of *Filter layers of any type by the pixels of a raster*, a polygon layer)<!--private-->,
the REST API and the MCP tools of the repository (`segments` in `raster_selection`)<!--/private--> accepts them too: see `docs/AUTOMATION.md`.
*To layer* turns them into a memory layer of the project, numbered, with their area in m²: the layer to give
Processing, to export or to edit. It is not saved with the project: *Make Permanent* in QGIS keeps it.

## From a vector layer (Processing)

*Draw objects on a raster with SAM from points or polygons* (`filtermate:segment_from_features`) draws one object
per feature of a guide layer, with no click: a point is a click on the object, a polygon gives its bounding box and
a point inside it. The output is a polygon layer in the CRS of the raster, with the attributes of the feature,
`sam_score` (the score SAM gives its mask) and, for a polygon, `sam_iou` (overlap of the footprint with the drawn
object, from 0 to 1). It runs in the background and changes no layer of the project; it can be a step of a
model, for example before *Filter layers of any type by the pixels of a raster* with its `SEGMENTS`.

A multipoint gives all its points to one object. A multipolygon is prompted by its largest part. An invalid
footprint is made valid before `sam_iou` is computed. A footprint under a pixel is prompted by its point. Source
fields named `sam_score` or `sam_iou` (any case) are replaced. A window that cannot be drawn, such as a tile of a
service, is reported and loses its objects only; the run fails only when no window could be drawn.

Nearby objects of one size share a window of 1024 pixels, encoded once. The cell is the native one, doubled as
often as needed for a box to fill at most two thirds of the window. A point sees at least 150 m of ground.

Measured 2026-11-10 on 40 buildings of the BD TOPO (50 to 2000 m²) on the 25 cm Cerdagne orthophoto, median
overlap with the footprint (<!--private-->`scripts/sam_feature_bench.py`, <!--/private-->rule set before the run):

| Prompt | Median IoU |
|---|---|
| Box of the footprint and a point inside it (kept) | 0.81 |
| Box only | 0.80 |
| Box grown by 10 % and the point | 0.78 |
| Point only (a point layer) | 0.73 |

Neither other prompt met the rule (+0.02, at most 4 of 40 buildings losing more than 0.05). The 40 buildings
took 8 windows of about 1.8 s each under QGIS for Windows. The BD TOPO footprint is not the roof seen from above:
a low `sam_iou` points at a building to look at, it does not prove a change.

The algorithms of FilterMate run with a FilterMate Cloud account, signed in once in AGENT ([AUTOMATION.md](AUTOMATION.md)):

```python
processing.run("filtermate:segment_from_features", {
    "RASTER": ortho, "FEATURES": footprints, "OUTPUT": "memory:"})
```

<!--private-->
## Classes of an orthophoto, without a click

*Find the buildings, pools or other classes of an orthophoto (FLAIR)* (`filtermate:detect_classes`) reads a raster, or an
extent of it, with FLAIR-HUB (IGN, Etalab 2.0) and draws the objects of the classes asked: building, greenhouse, swimming
pool, impervious or pervious surface, bare soil, water, snow, herbaceous vegetation, agricultural or plowed land, vineyard,
deciduous or coniferous trees, brushwood. The output is a polygon layer in the CRS of the raster, with `object`, `class`,
`class_code` and `area_m2`. It runs in the background, on the CPU, and changes no layer of the project.

**The model file is not downloaded yet**: it is hosted nowhere. Everything else is ready: once `flair_model.BASE_URL` holds the HTTPS
folder of the file, the panel offers *Install FLAIR (125 MB)…*, asks first, checks the SHA-256 and keeps the file in the profile. Until
then, put `flair-hub-rgb-15cl-swintiny-upernet.onnx` (125 MB, made by
`scripts/flair_hub_export_onnx.py` from FLAIR-HUB) in `<QGIS settings>/filtermate/models/flair-hub-rgb-15cl-swintiny-upernet/`. `onnxruntime`
is the one of SAM.

The raster is drawn as on the map, in tiles of 512 pixels of 20 cm whose middle 384 are kept. One run takes 16 km² at most. Touching
buildings come out as one object. A raster in degrees is refused. Past 0.5 m a pixel the run warns: the model was trained at 0.2 m.

Measured 2026-12-16 (`scripts/flair_weights_bench.py`, rule written before the run), three zones of 1 km² of the BD ORTHO:

| | FLAIR-INC (U-Net) | FLAIR-HUB (kept) |
|---|---|---|
| Buildings of at least 20 m² at an IoU of 0.5 with BD TOPO: precision / recall | 0.61 / 0.58 | 0.67 / 0.61 |
| Median IoU with 53 roofs drawn on the image | 0.49 | 0.52 |
| Pools against OpenStreetMap (incomplete), F1 | 0.40 | 0.47 |
| Time for 1 km², 4 threads | 40 s | 59 s |

In QGIS 4.2.3 for Windows the algorithm gives the same objects within 0.01 of F1 on two of these zones, in 76 and 158 s for 1 km².

**In the dock.** With the SAM engine and the model file there, the PIPETTE group has a list of classes and *Find in the view*: the
objects found in the visible map (3 km² at most) are proposals, as those of *Similar objects*: a click keeps one, a right click
rejects one, Enter keeps them all. Escape stops the search, and so does a click that draws an object with SAM. At most 3,000 objects are proposed, the largest first.
A raster filtered by FilterMate is read from its original source there, as with SAM; Processing and the agent read it filtered.

**Hidden sites.** IGN hides the sensitive sites of its orthophotos under a mosaic, which the model takes for buildings: 44 ha of one
zone. These areas are found (plain blocks whose colours jump, at least 1 ha) and left out, and the run says which share. On the six
zones it finds that site and nothing else. A service does not say the size of its pixels: when all of it is made of plain blocks,
nothing is called hidden, and the run warns that the objects are not reliable. A view that shows only the edge of a site may miss it.

**Holes.** The holes of buildings, greenhouses and pools are filled, as in the measure above. Those of the other classes are kept
from the least area on. Where the raster has no data there is no class.

```python
processing.run("filtermate:detect_classes", {
    "RASTER": ortho, "CLASSES": [0, 2], "EXTENT": None, "MIN_AREA": 20, "OUTPUT": "memory:"})
```

The published plugin leaves this search out while its model is hosted nowhere (`CLASS_DETECTION` of
`core/agent/served.py`): no algorithm, no `detect_objects`, no list of classes in the dock.
<!--/private-->

## Terrain, buildings and trees of a point cloud, without a model

*Terrain, buildings and trees of a point cloud* (`filtermate:terrain_buildings_trees`) reads a LAS, LAZ, COPC or EPT file with the
PDAL shipped with QGIS, and writes what is asked of these four:

| Output | Content |
|---|---|
| `TERRAIN` | altitude of the terrain, raster of 0.5 m |
| `HEIGHTS` | height of the highest point above the terrain, raster of 0.5 m (not written unless asked) |
| `BUILDINGS` | one polygon per block: `building`, `area_m2`, `height_m` (the middle height, an antenna does not count) |
| `TREES` | one polygon per crown: `tree`, `crown_m2`, `height_m`, `crown_diameter_m` |

The classes are used when the points of the area read have them; otherwise the ground, the roofs and the crowns are found by their shape,
after a second read of the file. `WAY` forces one or the other. The log says which outputs were found without classes: in an area without
a building of the class 6, the buildings are looked for by their shape.

Measured 2026-12-16 on five tiles of 1 km² of LiDAR HD, with a rule written before the run<!--private--> (`scripts/lidar_chain/README.md`)<!--/private-->:

| | With the classes of IGN | Without any class |
|---|---|---|
| Terrain against the one of IGN, median error | 2 to 4 cm | 2 to 5 cm |
| Buildings of at least 20 m² at an IoU of 0.5 with BD TOPO, F1 (three tiles) | 0.73 | 0.72 |
| Trees of Lyon of at least 5 m, F1 (two tiles) | 0.85 and 0.92 | 0.85 and 0.91 |

**Limits.** Without classes, the terrain is several metres off under some very large halls (8 % of a tile with shopping and industrial
halls): their roof is taken for ground, the hall is then missing from the buildings, and what stands on the roof may come out as trees.
Crowns were checked in streets and parks, not in woods, where they merge more. Touching buildings come out as one. A cloud made
from photographs is refused when its points have no return number; written as laser points, it is read, with a warning. The coordinates
and the heights must be in true metres (Web Mercator is refused). One run takes 4 km² at most, and 60 million points at most without
classes: PDAL takes 5.5 GB of memory then, and QGIS up to 3 GB after it. The cells are on the multiples of 0.5 m; those of the MNT of IGN
are half a cell away. PDAL 2.4 or later is needed. The filter of the layer is not used: every point of the file is read.

This algorithm needs the account too:

```python
processing.run("filtermate:terrain_buildings_trees", {
    "CLOUD": cloud, "WAY": 0, "EXTENT": None, "TERRAIN": "terrain.tif", "BUILDINGS": "buildings.gpkg", "TREES": "trees.gpkg"})
```

The Agent finds it (`find_algorithms`) and runs it (`run_algorithm`) like any algorithm of Processing; give it an extent in a large cloud.

## With the agent

The AGENT section<!--private-->, and in the repository the REST API and the MCP servers (`docs/AUTOMATION.md`)<!--/private--> reaches these objects too:

- **Objects drawn in the dock.** `map_context` lists the rasters that have some (`drawn_objects`: count, area, extent),
  and the project summary sent with each request says so. "The buildings under what I drew" becomes a `cross_filter`
  from that raster with `raster_selection: {"dock_objects": true}`: the polygons are read in QGIS, they never go to the
  model.
- **Drawn from a guide layer.** `segment_objects` runs *Draw objects on a raster with SAM from points or polygons* on a
  raster and a guide layer of the project, the selected features of the guide by default, at most 200 in one call,
  and adds the objects as a layer with `sam_score` and `sam_iou`, written to a temporary GeoPackage (*Make Permanent*
  keeps it). "Which footprints no longer match the orthophoto?" is that call, then `select_features` on
  `"sam_iou" < 0.5`.
- **Like an example.** `similar_objects` takes examples (one selected feature of a layer, or every object drawn
  in the dock), has SAM draw them, then looks window by window over the area searched (the extent given, or the visible
  map) for the places whose encoder features look like one of them, draws them, and keeps those of 0.5 to 2 times
  their area and shape whose features look like the nearest of them (cosine at least 0.8). No colour is read, so it
  needs no values of the raster.
  That is the *feature peaks only* setting measured below: on buildings of the 25 cm Cerdagne orthophoto, about half
  of what it finds is right and it finds about a fifth of what is there. The layer is to be checked, not counted; the
  agent is told so. Until 2026-11-13 the dock gave its last object only: on the pools of the same orthophoto
  (27 to 90 m², two to six cells of the coarsest feature map against five to twenty-five for the buildings of the
  calibration), a small pool drawn last left `examined` at 0 to 2 over the whole kilometre and nothing was found,
  while a mid-sized one found three of the other six pools. With every drawn object as an example (best cosine of
  them, at the same 0.7 and 0.8), four of the seven pools are found in turn, held out one by one, for about one
  bright roof kept beside them; lowering the thresholds to 0.6 and 0.75 found no more pools and kept three times
  as many roofs, so the thresholds stayed.

<!--private-->
- **By class.** `detect_objects` runs `filtermate:detect_classes` on the area given or the visible map, 3 km² at most in one
  call, and adds the objects as a layer, one colour a class. It runs in the background: QGIS stays usable, Stop ends it.
<!--/private-->

SAM holds QGIS while it draws (about 2 s for each window of 1024 pixels): the run stops between two windows past 20 s
and says how far it went<!--private-->, and other changes from the API are refused meanwhile<!--/private-->. Only the objects that select in the
dock are listed: with the colour engine, the objects SAM drew wait in the panel and are not offered. Undo of the turn
removes the layer, Redo opens its file again. The agent never installs SAM: it tells the user to do it from the
PIPETTE group.

## What it is good at

**Buildings and other well delimited objects.** Measured with this model on a 25 cm orthophoto, 2026-11-09,
median overlap with the reference outlines (IoU, 1 is a perfect match):

| Gesture | 100 buildings | 18 parcels | Colour engine, 3 clicks |
|---|---|---|---|
| 1 click | 0.65 | 0.21 | |
| 3 corrective clicks | 0.76 | 0.27 | buildings 0.52, parcels 0.26 |
| Box | 0.82 | 0.44 | |

Parcels did not reach the improvement we required: a cadastral limit is often invisible on the image.
Trees were not validated either: hedges tend to merge. Use the colour engine or a vector layer for them.

**Similar objects: a start, not a finished tool.** Measured on the 25 cm orthophoto of the test project
(Cerdagne), 2026-11-10, <!--private-->with `scripts/sam_similar_bench.py` <!--/private-->under QGIS 4.2.3 for Windows. Ten reference
buildings of 80 to 400 m² were each clicked in a 150 m view, with the default ratios (0.5 to 2, same shape).
A found object counts when it overlaps a BD TOPO building with an IoU of at least 0.5. Medians:

| | SAM | Colour engine |
|---|---|---|
| Precision (found objects that are buildings) | 0.36 | 0.00 |
| Recall (buildings of the same size found) | 0.46 | 0.00 |
| Time per search | 5.2 s | 2.4 s, 24 s on two views |
| Overlap of the clicked object | 0.78 | |

These were the numbers before the appearance filter. On ten other buildings of the same orthophoto<!--private-->
(`scripts/sam_similar_features.py`)<!--/private-->, SAM did less well: median precision 0.24, recall 0.31.

**Appearance filter, adopted** (2026-11-10, rule set before the run: a threshold chosen on the first ten
buildings, judged on the ten others, adopted if the median precision gains at least 0.10 for a recall loss of
at most 0.05). The cosine of the encoder features of SAM separates the classes (median 0.80 for the buildings
found, 0.69 for the rest). With the threshold of 0.68 chosen on the first ten<!--private--> (`scripts/sam_similar_appearance.py`)<!--/private-->:

| Median | First ten, before | First ten, after | Ten others, before | Ten others, after |
|---|---|---|---|---|
| Precision | 0.36 | 0.49 | 0.24 | 0.35 |
| Recall | 0.46 | 0.43 | 0.31 | 0.26 |

About half of the objects proposed are buildings: keep or reject them before filtering with them.

**Candidates from the features, and sorting by keep / reject, adopted** (2026-11-11,
<!--private-->`scripts/sam_similar_candidates.py`, decided by `scripts/sam_similar_candidates_analysis.py` <!--/private-->by rules written
before the run). Same 20 buildings and sets; every candidate was drawn on the window of the click, the current
search measured the same way. The colour patches gave about 40 candidates per search; the cosine between the
features of the clicked object and each cell of the coarsest feature map peaks at about 90 places of a 150 m view.

| Median, ten others | Precision | Recall | Prompts |
|---|---|---|---|
| Colour patches (as before) | 0.37 | 0.20 | 34 |
| Colour patches, then the 10 best feature peaks (adopted) | 0.36 | 0.32 | 41 |
| Feature peaks only (cosine at least 0.7, 40 at most, appearance at least 0.8) | 0.55 | 0.20 | 14 |

The union was adopted: recall +0.12 for precision -0.01 (the rule asked +0.10 and at most -0.05). The feature
peaks alone are more precise for a third of the prompts, but they did not raise the recall the rule asked for;
they are a lead for a search that needs no colour, on a raster that is only drawn.

Sorting, measured on the proposals of the current search: once the first three are kept or rejected (by whether
they are a building), the proposals left closer to the rejected ones than to the kept ones and the clicked
object are taken away. Median precision of the proposals left 0.21 to 0.33 on the ten others (0.43 to 0.63 on
the first ten), none of the buildings they held lost.

<!--private-->
**Sorting by a model that looks, not adopted** (2026-11-11, `scripts/sam_vision_judge.py`, rule set before any
call). The proposals of the search above were shown to Claude Haiku 5.5 as contact sheets made by the
`contact_sheet` tool of the MCP server (tile E the clicked object, then the proposals), with the question "which are
the same kind of object as the example?". It kept almost all of them: on the ten others, precision 0.36 for all the
proposals, 0.34 for those it kept (the rule asked +0.10). What SAM gets wrong here is mostly the outline, a part of a
roof or two roofs in one, not the kind of object: a judge of the kind cannot see it.

**The mask nearest the size of the clicked object, not adopted** (2026-11-11, `scripts/sam_similar_granularity.py`,
rule set before the run). SAM proposes three masks for a point, roughly a part, the object and a group; drawing each
candidate with the one whose area is nearest the clicked object's, instead of the one SAM scores best, should have
fixed the outlines the judge above could not see. On the ten others the rule passed (recall 0.32 to 0.52, precision
0.36 to 0.33), but on the first ten the precision fell from 0.56 to 0.38, so a confirmation on 14 buildings never used
(40 to 80 and 400 to 2000 m²) was set before running it: precision 0.50 to 0.21 for a recall of 0.13 to 0.25. Over
the 20 first searches it added 90 proposals, 78 of them not buildings. The search keeps the mask SAM scores best.

**Sorting the proposals by the LiDAR, not adopted** (2026-11-11, `scripts/sam_similar_lidar.py` and
`scripts/sam_similar_lidar_analysis.py`, explored on the first ten buildings only). Where a point cloud covers the
orthophoto, a proposal could have been kept when the footprint of the LiDAR class under the clicked object covers
it. On the test project every clicked roof lies on class 6, and so do the proposals: a median share of 0.96 of the
right ones on class 6, 0.99 of the wrong ones, a precision of 0.47 to 0.49 at best. As for the judge that looks,
the proposals are wrong by their outline, not by their kind. Where a point cloud covers the area, its own similar
objects (CLASSES) do better on buildings: see the guide.

**Tried and not adopted.** A score and colour filter (precision 0.24 to 0.31 on the ten others, short of the
0.10 required, `scripts/sam_similar_analysis.py`), and a second, framed pass of SAM after the click (median
overlap 0.711 to 0.713 on 20 buildings, short of the 0.02 required).
<!--/private-->

**Colour engine.** Its similar objects took up to 34 s on this orthophoto: the patches of the whole raster
were simplified to a vertex budget they did not need. They are now only measured, and the budget applies to
the objects kept: 5.5 s at most, median precision 0.06 and recall 0.11 instead of 0 and 0, as the patches and
the clicked object are now measured alike.

<!--private-->
**Larger models, finer windows and a detector, measured on six zones** (2026-12-16, BD ORTHO at 20 cm, BD TOPO as reference,
rules written before each run, outside QGIS). `scripts/sam_precision_bench.py`: 150 buildings, decided on 75 of three zones.
Nothing was adopted. **These first figures are those of the reference more than of the models** (see below): median IoU of a click and of a box 0.48 and 0.68 for the shipped tiny int8, 0.48 and 0.68 for tiny fp32,
0.49 and 0.62 for base+, 0.48 and 0.67 for large, 0.54 and 0.67 for SAM 3 (11 % of the clicks lose more than 0.05, 10 % allowed,
12 s a window). An image enlarged two or three times gains nothing with a box and loses 0.08 with a click. Every earlier
setting on this page was chosen on the Cerdagne orthophoto, the easiest of the six zones (box, best shift of 3 m: 0.87 against
0.71 to 0.76). The reference limits the bench: BD TOPO cuts the rows of houses and lies off the roofs.

**Read again on roofs drawn on the image** (`scripts/truth/`, `scripts/roof_bench.py`, same day): 91 roofs outlined by Claude on
the image, 53 of them deciding. It is not a human reference yet. BD TOPO itself overlaps them at 0.57 only; two drawings of the
same roof at 0.92. On the 53, median IoU of a click and of a box: shipped tiny int8 0.73 and 0.86, tiny fp32 0.75 and 0.86,
base+ 0.77 and 0.76, large 0.77 and 0.81, SAM 3 0.83 and 0.84. The shipped model is the best with a box. The larger ones gain
at the click and lose more than 0.05 on too many roofs (15 % for base+, 23 % for large, 11 % for SAM 3, 10 % allowed); SAM 3
takes 9 s a window. What a click lacked was the choice among the three masks, not a larger model.

`scripts/flair_bench.py`: FLAIR (IGN, Etalab 2.0, 15 classes, exported by `scripts/flair_export_onnx.py`) over 1 km2 in about
45 s on the CPU, buildings of at least 20 m2 found at an IoU of 0.5: precision 0.61, recall 0.58 on the three deciding zones (rule:
0.50 each), 0.75 and 0.71 on the others. Four flips or a second drawing by SAM add nothing. It takes the areas IGN pixelates for
a building: a guard was needed, see *Classes of an orthophoto*. `scripts/flair_guided_click_bench.py`: FLAIR choosing the mask or giving the box of a click, not adopted.
<!--/private-->

## Model

SAM 2.1 hiera tiny (Meta, Apache 2.0), quantized ONNX export of
[onnx-community/sam2.1-hiera-tiny-ONNX](https://huggingface.co/onnx-community/sam2.1-hiera-tiny-ONNX),
run by onnxruntime with the CPU execution provider, 4 threads at most (more was slower).

Code: `adapters/qgis/coverage_layers/sam_model.py` (files, checksums, download, provider),
`adapters/qgis/coverage_layers/segmentation.py` (windows, session, encoding, similar objects and download
tasks), `ui/controllers/segmentation_controller.py` and `ui/tools/segmentation_tool.py` (the gestures on the
map), `core/ports/segmentation_port.py` (what FilterMate asks of a model).
