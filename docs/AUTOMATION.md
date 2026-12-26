# Automating FilterMate 5 — Processing, Python API

FilterMate 5 filters vector, raster and point cloud layers in any direction. The same operations run without the dock
through these surfaces, which share one implementation (`adapters/public_api/operations.py`):

| Surface | For | Entry point |
|---|---|---|
| Processing | models, batch processing, `qgis_process`, the Python console | `filtermate:*` algorithms and models |
| Python API | other plugins, console scripts | `plugins['filter_mate'].get_public_api()` |

FilterMate 5.1 had a REST API and an MCP server; this version has neither
([their documentation in 5.1.4](https://github.com/imagodata/filter_mate/blob/v5.1.4/docs/AUTOMATION.md#rest-api)).

**Account.** The `filtermate:*` algorithms and models run with a FilterMate Cloud account, wherever they are started: the
toolbox, a model, `processing.run`, `qgis_process`. Sign in once in the AGENT section, in the same QGIS profile: the
sign-in kept there is enough, no plan is needed, nothing is sent and it works without a network. Signed out, the algorithm
stops before it does anything and says so; in a model, the steps before it have run. The Python API needs no account.<!--private--> The rule is
`adapters/agent/account_gate.py`; a copy of this repository asks for nothing.<!--/private-->

Shared rules:

- **In place.** Filters change the project layers, like the dock: a subset string for vector and point cloud layers,
  a derived source (clipped VRT, COPC) for rasters and clipped point clouds. The project file always keeps the
  original sources.
- **Undo.** An operation whose source is a raster or point cloud layer of the project, and `filter_point_cloud`, go to
  the dock's history: the dock's Undo on that layer reverts them. The others (vector source, geometry, unfilter) are
  kept in a separate history so they never interleave with the dock's vector history: revert them with
  `clear_filters` or the dock's Unfilter.
- **One at a time.** An operation is refused while another one runs, and while a task of the dock that changes or
  reads the filters still runs in the background (vector filter, cross filter, export, height above ground; not an
  expression evaluation): the error says so, try again when it ends.
- **Project layers only.** A layer loaded from a path by Processing is a temporary copy: filtering it would be lost,
  so it is skipped with a warning. A *source* can be a temporary layer (a model output such as a slope raster): it is
  only read.
- **Main thread.** The operations run synchronously on the Qt main thread (`FlagNoThreading` in Processing).
- **Cache.** After each filter, the derived files nothing refers to any more are removed and the cache is kept under
  `CROSS_FILTER.cache_max_gb` (oldest undo steps holding a file forgotten first), as after a dock run.

## Processing algorithms

| Algorithm | Does | Main parameters | Outputs |
|---|---|---|---|
| `filtermate:cross_filter` | filters any layers by the features of a vector layer | `SOURCE`, `SELECTED_ONLY`, `TARGETS`, `PREDICATES`, `BUFFER`, `COVERAGE`, `OPERATOR` | `OUTPUT` |
| `filtermate:cross_filter_from_raster` | … by the pixels of a raster: value range, classes or raster calculator expression, or objects (polygons) drawn on it | `SOURCE`, `BAND`, `MODE`, `DERIVATIVE`, `MINIMUM`, `MAXIMUM`, `CLASSES`, `EXPRESSION`, `SEGMENTS`, `FILTER_SOURCE` + targets | `OUTPUT` |
| `filtermate:cross_filter_from_point_cloud` | … by the footprint of the points kept on a point cloud | `SOURCE`, `CLASSES`, `Z_MIN`/`Z_MAX`, `INTENSITY_MIN`/`MAX`, `RETURN_NUMBER`, `EXPRESSION`, `SOURCE_OPERATOR` + targets | `OUTPUT` |
| `filtermate:cross_filter_from_geometry` | … by an extent or a WKT geometry | `EXTENT`, `GEOMETRY` + targets | `OUTPUT` |
| `filtermate:filter_point_cloud` | applies the same criteria to several point clouds (LiDAR HD tiles) | `LAYERS`, criteria, `OPERATOR` | `OUTPUT` |
| `filtermate:clear_filters` | back to the original source, no filter | `LAYERS` | `OUTPUT` |
| `filtermate:apply_favorite` | replays a favorite (subsets, raster / point cloud clips) | `FAVORITE` (name or id) | `OUTPUT` |
| `filtermate:export_filtered_layers` | writes each layer as filtered now: GPKG / GeoJSON / SHP / FlatGeobuf / CSV / KML / XLSX / GeoParquet (the last three where GDAL has the driver), COG / GeoTIFF, LAZ / COPC / LAS / GPKG / CSV | `LAYERS`, `VECTOR_FORMAT`, `RASTER_FORMAT`, `POINT_CLOUD_FORMAT`, `CRS`, `OUTPUT_FOLDER` | `OUTPUT_FILES`, `OUTPUT_FOLDER` |
| `filtermate:segment_from_features` | SAM draws on a raster one object per point or polygon of a guide layer (runs in the background, changes no layer) | `RASTER`, `FEATURES` | `OUTPUT` (polygons, `sam_score`, `sam_iou`) |<!--private-->
| `filtermate:detect_classes` | FLAIR finds the buildings, pools, greenhouses... of an orthophoto, without a click (runs in the background, changes no layer; the model file is put in the profile by hand) | `RASTER`, `CLASSES`, `EXTENT`, `MIN_AREA` | `OUTPUT` (polygons, `class`, `class_code`, `area_m2`) |<!--/private-->
| `filtermate:terrain_buildings_trees` | the terrain, the heights, the buildings and the trees of a LiDAR cloud, without a model (runs in the background, changes no layer) | `CLOUD`, `WAY` (0 the classes when the file has them, 1 the classes only, 2 without them), `EXTENT`, `MIN_BUILDING`, `MIN_TREE` | `TERRAIN`, `HEIGHTS` (rasters of 0.5 m), `BUILDINGS`, `TREES` (polygons), `BUILDING_COUNT`, `TREE_COUNT`, `CLASSES_USED` |
| `filtermate:ndvi` | the vegetation index of a scene, (NIR − red) / (NIR + red), on aligned bands of one acquisition | `RED`, `NIR`, their `_BAND`, `_SCALE` and `_OFFSET`, `EXTENT` | `OUTPUT` (raster) |
| `filtermate:batch_filter` | one expression on several vector layers (4.8) | `INPUT_LAYERS`, `EXPRESSION` | counts |

Target parameters, shared by the four cross filters: `TARGETS` (any kind), `PREDICATES` (indexes of `Intersect`,
`Contain`, `Disjoint`, `Equal`, `Touch`, `Overlap`, `Are within`, `Cross`, `BBOX`: the bounding box of the target
meets the box of one source element; rasters and point clouds keep the inside, or the outside with `Disjoint`), `BUFFER` (source units), `COVERAGE` (minimum share of a polygon target inside the source,
%), `OPERATOR` (0 replace, 1 AND, 2 OR, 3 AND NOT with the previous filter of each target).

`OUTPUT` lists the target layers handled (not the source, even when its criteria filter it), so a filter chains into
the next step of a model: plug the `OUTPUT` of a filter into the `LAYERS` of *Export filtered layers*. Without any
target, a raster source with `FILTER_SOURCE` (or a point cloud source with criteria) filters itself and `OUTPUT` is
that source.

`LAYERS_FILTERED` and `LAYERS_FAILED` give the names of the layers handled and failed (declared outputs from QGIS
3.28; returned by `processing.run` on every version).

Notes: the buffer of `cross_filter_from_geometry` is in the units of the first target's CRS; on a target with no
filter yet, `AND`, `OR` and `AND NOT` keep the new selection, like the vector engine; `filter_point_cloud` and point
cloud source criteria refuse `AND NOT` without an existing filter (they would keep only the excluded points);
`FILTER_SOURCE` is off by default (the dock masks a raster source, automation leaves it untouched unless asked);
`MAX_PIXELS` and `RESOLUTION` left empty use the FilterMate settings (`CROSS_FILTER.raster_source_max_pixels`,
`point_cloud_footprint_resolution`). The progress bar follows the targets and *Cancel* stops a cross filter between
two steps, a point cloud filter or an export before the next layer (`error`: `canceled`); the raster / point cloud
clips of `apply_favorite` and a point cloud being written cannot be interrupted.

### Shipped models (`processing/models/`)

| Model | Chain |
|---|---|
| `filtermate:extraction_par_emprise` | area layer → `cross_filter` (any layers) → `export_filtered_layers` (GPKG, COG, LAZ). Iterate over the area features in batch mode for one package per commune. |
| `filtermate:vegetation_pres_des_lignes` | `filter_point_cloud` (classes 4, 5) → `cross_filter` (lines + corridor buffer) → export COPC |
| `filtermate:parcelles_en_pente_faible` | `native:slope` → `cross_filter_from_raster` (0 – max slope, minimum coverage) → export GPKG |
| `filtermate:batiments_absents_du_lidar` | `cross_filter_from_point_cloud` (class 6, `Disjoint`) → export of the buildings with no building point |

Their output folder parameter is `dossier_de_sortie`. <!--private-->They are generated by `scripts/build_processing_models.py` (QGIS Python). <!--/private-->Open one in the modeler (*Model → Open
Model*) to adapt it and save your own copy.

### From the Python console

```python
import processing

result = processing.run("filtermate:cross_filter_from_raster", {
    "SOURCE": "mnt", "BAND": 1, "MODE": 0, "MINIMUM": 1200, "MAXIMUM": 1300,
    "TARGETS": ["parcelle", "lhd"], "PREDICATES": [0], "COVERAGE": 50})
processing.run("filtermate:export_filtered_layers", {
    "LAYERS": result["OUTPUT"], "RASTER_FORMAT": 0, "POINT_CLOUD_FORMAT": 1, "OUTPUT_FOLDER": "C:/exports/zone"})
```

### From the command line (`qgis_process`)

The plugin declares `hasProcessingProvider=yes` and implements `initProcessing()`, so `qgis_process` loads its
algorithms and models without the GUI (the plugin must be enabled in the profile). Layers are the project's ones:

```bat
qgis_process run filtermate:extraction_par_emprise --PROJECT_PATH=C:/data/chantier.qgz -- ^
    emprise=communes selection_seule=false couches=bdtopo_batiment couches=mnt tampon=0 ^
    dossier_de_sortie=C:/exports/communes
```

`qgis_process` does not save the project: a filter only matters for the steps that follow it in the same run, and the
derived files of the run are removed when it exits. To replay a favorite and export the result, chain
`apply_favorite` → `export_filtered_layers` in a model and run the model. Without the dock, `apply_favorite` reads the
favorites saved in the project file.

## Python API (other plugins, scripts)

```python
from qgis.utils import plugins

api = plugins["filter_mate"].get_public_api()
report = api.cross_filter("mnt", ["parcelle", "lhd"], coverage_min=50,
                          raster_selection={"band": 1, "mode": "range", "minimum": 1200, "maximum": 1300})
report = api.cross_filter("lhd", ["batiment"], predicates=["Disjoint"], point_cloud_criteria={"classes": [6]})
report = api.cross_filter_by_geometry("POLYGON((...))", "EPSG:2154", ["mnt", "lhd"], buffer=10)
report = api.filter_point_clouds(["dalle_1", "dalle_2"], {"classes": [3, 4, 5], "z_min": 1200})
report = api.export_layers(["parcelle", "mnt", "lhd"], "C:/exports/zone", point_cloud_format="COPC")
report = api.apply_favorite("Zone humide")
report = api.clear_filters(["parcelle", "mnt", "lhd"])
state = api.get_filter_state()      # [{"id", "name", "kind", "subset", "derived", "source"}]
```

Every operation returns a report: `{"ok", "done", "failed", "skipped", "error", "outputs", "details"}`;
`details["source_filtered"]` tells whether a cross filter also changed its source. Invalid
arguments (NaN or infinite numbers, a buffer beyond 10 000 000 units, a coverage outside 0-100) give `ok = False` with a
message, never an exception; so does an operation refused while FilterMate is busy (`details["busy"]`). Two exported
layers with the same name are reported as `name` and `name (layer id)`. Signals: `operation_completed(name, report)`,
`error_occurred(operation, message)`, plus the 4.7 ones (`filter_applied`, `filter_cleared`).

Exports refuse to overwrite files still needed by a project layer, its original source before filtering or
enrichment, or an undo step. Raster and point cloud writers use private temporary files until the export completes;
cancellation leaves the previous destination intact. COPC output requires a compatible PDAL executable: when it
is unavailable the export fails with a message asking for LAZ, without writing a different filename automatically.

The operations also honor an explicitly supplied `project`. A filter computed in the background is refused for
layers whose source or filter changed while it was running, so newer changes stay intact.

`raster_selection`: `band`, `mode` (`range`, `classes`, `expression`), `minimum`, `maximum`, `classes`,
`expression`, `derivative`. `derivative` (range mode only) says what the bounds apply to when the band is a DTM:
`value` (default), `slope_degrees`, `slope_percent`, `aspect`, `hillshade` (0-255), `roughness` (Wilson TRI, mean
absolute difference with the 8 neighbours). In the `DERIVATIVE` parameter of the Processing algorithm they are
indexes 0 to 5, in this order. Slope, aspect and hillshade use the Horn 3 x 3 kernel; degrees and Web Mercator
cells are converted to ground metres; a pixel next to a NoData has no derivative, nor does a flat pixel have an
aspect. No `north` exposure: a range cannot wrap around 0 / 360 (use two filters, `OR`ed).

`segments` (in `raster_selection`): objects drawn on the raster, such as those of the SAM targets of the dock, as a
list of `POLYGON` or `MULTIPOLYGON` WKT in the CRS of the raster (10 000 at most). They are the selection: leave
`minimum`, `maximum`, `classes`, `expression` and `derivative` unset. The source is clipped by the polygons, as in
the dock; the model is not needed. In Processing, the optional `SEGMENTS` parameter takes a polygon layer, in any
CRS, instead of the pixel values (*To layer*, under the objects of the dock, makes that layer):

```python
processing.run("filtermate:cross_filter_from_raster", {
    "SOURCE": ortho, "SEGMENTS": roofs, "TARGETS": [buildings], "PREDICATES": [0], "OPERATOR": 0})
```

`point_cloud_criteria`: an expression string, or `classes`, `z_min`, `z_max`, `intensity_min`,
`intensity_max`, `return_number`, `expression`.

### Script: one extraction per commune

```python
import processing
from qgis.core import QgsProject

project = QgsProject.instance()
communes = project.mapLayersByName("commune")[0]
for feature in communes.getFeatures():
    communes.selectByIds([feature.id()])
    filtered = processing.run("filtermate:cross_filter", {
        "SOURCE": communes, "SELECTED_ONLY": True, "TARGETS": ["batiment", "mnt", "lhd"], "PREDICATES": [0]})
    processing.run("filtermate:export_filtered_layers", {
        "LAYERS": filtered["OUTPUT"], "OUTPUT_FOLDER": f"C:/exports/{feature['code_insee']}"})
processing.run("filtermate:clear_filters", {"LAYERS": ["batiment", "mnt", "lhd"]})
communes.removeSelection()
```
