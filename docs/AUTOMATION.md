# Automating FilterMate 5 — Processing, Python API<!--private-->, REST API, MCP server<!--/private-->

FilterMate 5 filters vector, raster and point cloud layers in any direction. The same operations run without the dock
through these surfaces, which share one implementation (`adapters/public_api/operations.py`)<!--private-->; an
[MCP server](#mcp-server) then lets an AI assistant drive the REST API<!--/private-->:

| Surface | For | Entry point |
|---|---|---|
| Processing | models, batch processing, `qgis_process`, the Python console | `filtermate:*` algorithms and models |
| Python API | other plugins, console scripts | `plugins['filter_mate'].get_public_api()` |<!--private-->
| REST API | web clients, notebooks, other programs | `filtermate_api` (FastAPI), `X-API-Key` |<!--/private-->

<!--private-->
The REST API and both MCP servers are in this repository only: the published plugin, the zip of FilterMate Cloud
(`scripts/prepare_plugin_zip.sh --cloud`), leaves them out (`OUT_OF_CLOUD` of `scripts/served_stubs.py`). Processing
and the Python API are in it.
<!--/private-->

FilterMate 5.1.4 was the last version with a REST API and an MCP server:
[their documentation](https://github.com/imagodata/filter_mate/blob/v5.1.4/docs/AUTOMATION.md#rest-api) is the one of that version.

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
- **Main thread.** The operations run synchronously on the Qt main thread (`FlagNoThreading` in Processing<!--private-->; the REST
  API marshals every call that reads or changes QGIS, reads included<!--/private-->).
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

<!--private-->
`dock_objects` (in `raster_selection`, REST and MCP): `true` makes the objects the user drew on the source raster in
the dock the selection, read in QGIS when the call runs, without copying their WKT. `GET /map/context` lists the
rasters that have some as `drawn_objects` (`layer_id`, `name`, `crs_authid`, `count`, `area_m2`, `extent_wkt`).
Leave `segments` and the pixel values unset; nothing drawn on that raster answers 400. The Python API and Processing
do not take it: they get the polygons themselves (`segments`, `SEGMENTS`).

`POST /objects/segment` (`segment_objects` for MCP and the agent) runs *Draw objects on a raster with SAM from points or
polygons* on a raster of the project with a guide layer of the project: `raster`, `guide_layer`, `selected_only`
(default true: the selected features, or all the guide shows when none is), `limit` (50 by default, 200 at most: a guide
that gives more is refused, nothing is cut silently) and `name`. The objects are added to the project as a layer
written to a temporary GeoPackage, outlined, and the answer sums them up: `layer`, `guide_features`, `drawn`, `without_object`,
`sam_score` and, for polygons, `sam_iou` (`median`, `minimum`, `below_half`). It runs on the main thread like the
other routes: QGIS is held while SAM draws, about 2 s per window of 1024 pixels, and the run stops between two
windows past 20 s (`stopped_early`; `without_object` then counts the features never tried too), so that with the window
under way and the first load of the model it stays under the 45 s an MCP client waits. Other changes are refused
(503) while it runs. A guide whose features cannot be counted (a web service) needs a selection. Errors are told in
general words, their detail stays in the FilterMate log. SAM must be installed from the dock.

`POST /objects/similar` (`similar_objects`) finds on `raster` the objects that look like an example: `example_layer`
(a vector layer with exactly one feature selected) or `use_dock_object` (every object drawn on that raster in the
dock, each an example), one of them; `extent_wkt` and `extent_crs` (default: the visible map), `same_shape` (default true) and `name`.
The area is searched window by window (1024 pixels at the cell of the example, at most 64 windows, 20 s), by the
encoder features alone: it needs no values of the raster. The objects found are added as a temporary GeoPackage
with `appearance` and `area_m2`; the answer gives `layer` (null when nothing was found), `objects`, `examined`,
`windows`, `windows_planned`, `stopped_early`, `seconds`, `examples` and `appearance`. Measured on buildings of a 25 cm
orthophoto: about half of what it finds is right, and it finds about a fifth of what is there (`docs/SEGMENTATION.md`).

`POST /objects/detect` (`detect_objects`) finds on `raster` the objects of `classes` (`building`, `swimming_pool`, `greenhouse`,
`vineyard`... the 15 of FLAIR) with no example: `extent_wkt` and `extent_crs` (default: the visible map, 3 km² at most), `min_area` in
m² (20; the pools 8 at most) and `name`. The answer gives `layer` (null when nothing was found), `objects`, `by_class` (`count`,
`area_m2`), `area_km2`, `hidden_percent` (a site IGN hides, not read), `failed_tiles` and `seconds`. It runs in the background, 1 to
3 minutes a km²; the MCP client waits 600 s. The model file is put in the profile by hand (`docs/SEGMENTATION.md`).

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
<!--/private-->

<!--private-->
## REST API

**In the repository only.** The published plugin is the zip of FilterMate Cloud (`scripts/prepare_plugin_zip.sh --cloud`): it leaves out what `OUT_OF_CLOUD` of `scripts/served_stubs.py` lists: `filtermate_api/server`, `run_api.py` and `__main__.py` are not in it.

Start the API from QGIS with a `QGISFilterMateAccessor(plugin.get_public_api(), plugin)` (see
`filtermate_api/accessors/qgis.py`; `plugin` is `qgis.utils.plugins["filter_mate"]`). FilterMate 5 routes:

| Route | Body | Returns |
|---|---|---|
| `POST /filters/cross` | `source_layer` (any kind, id or name), `target_layers`, `predicates`, `buffer`, `coverage_min`, `operator`, `selected_only`, `raster_selection`, `point_cloud_criteria`, `filter_source` | `filtered` (targets), `failed`, `skipped` |
| `POST /filters/geometry` | `wkt`, `crs`, `target_layers`, predicates… | same |
| `POST /filters/point-cloud` | `layers`, `criteria`, `operator` | `done`, `failed`, `skipped` |
| `POST /filters/clear` | `layers` | same |
| `GET /filters/state` | — | filtered layers: name, kind, subset, derived |
| `POST /export` | `layers`, `subfolder`, `vector_format`, `raster_format`, `point_cloud_format`, `crs`, `styles` (`none`, `qml`, `sld`), `single_file`, `zip`, `package_name` | `done`, `outputs` (server paths; names in the zip with `zip`), `package`, `tables`, `styles` |
| `GET /layers` | — | layers with `layer_kind` |
| `POST /favorites/{id}/apply` | — | replays the favorite like the dock's menu: subsets (remote layers too), raster / point cloud clips |

Answers: `400` names what stopped the operation (`"Cross filter failed: <reason>"`; an unexpected error in QGIS is
reported as such, its details stay in the FilterMate log); `503` with `Retry-After` when QGIS
is busy (its main thread on a long task for 30 s, or a FilterMate operation or task running): nothing was changed,
retry later. A change that is done is never reported as failed: its `active_filters` snapshot is `{}` when QGIS was too
busy to read it back (`GET /filters/state` reads the state).

`POST /filters/undo` and `/filters/redo` are the dock's Undo / Redo for vector filters: the same history, whatever
added its last step. Nothing the API changes is recorded there: neither `POST /filters/apply` nor the FilterMate 5
operations (cross, geometry, point cloud, clear, favorites); revert those with `POST /filters/clear`.

`POST /processing/run` refuses a Processing script the agent of the chat wrote and the user installed from its card,
and a model with such a step (`400`: *"'script:…' is a script the agent wrote, or a model with such a step: it runs
only from the Processing toolbox of QGIS, or from the FilterMate chat, where the user is asked before each run."*).
Such a script is Python code that runs with the user's rights, and the API asks nobody: the chat asks before each run
of one, in every mode. When FilterMate cannot tell whether an algorithm is such a script, it refuses it too. The MCP
server built on the API (`python -m filtermate_api.mcp`) gets the same answer.

`POST /export` only writes below the export root of the server (`FILTERMATE_API_EXPORT_ROOT`, or `API.export_root`
in `config.json`; default: the user's selected agent export folder, otherwise `~/Documents/FilterMate/exports`).
The chat asks for a folder on its first actual export and remembers the choice; the agent settings (tab
**Permissions**, *Folder of the exports*) change it. Cancelling writes nothing. Exports into the active QGIS profile or sibling profiles are
refused, including configured destinations and resolved links. Clients give a sub-folder name, never a path.
New roots are created private (0700). Explicitly selected existing folders retain their permissions; other roots
are made private. A root
that is a symbolic link, a Windows junction, a file or (POSIX) a folder of another user is refused
(`500 Export root unavailable`, the reason in the log), and no output file that is a symbolic link is written over.
The API reads the `API` section of the `config.json` the plugin uses (QGIS profile); while that file has none, the
section of `config/config.json` in the plugin folder (4.x place, or outside QGIS) is used, with a warning in the log.

Web pages the user visits must not drive QGIS through the browser:

- **CORS is off by default**: no origin may call the API from a browser until it is listed in `API.cors_origins`
  (`config.json`, a list or a comma-separated string) or `FILTERMATE_API_CORS_ORIGINS` (comma-separated). `*` is
  refused without an API key.
- **No cross-site changes**: a request that is not a read (`POST`…) and comes from a web page — an `Origin` header,
  or `Sec-Fetch-Site: cross-site` — is refused (`403`) unless that origin is the API's own (`/docs`) or listed in
  `cors_origins`: a form post or a no-cors fetch needs no pre-flight, CORS alone does not stop it. A request body must
  be JSON (`Content-Type: application/json`, else `415`). Scripts and programs send no `Origin`: nothing changes
  for them.
- **Loopback host names only**: bound to `127.0.0.1`, `localhost` or `::1`, the API answers only requests whose `Host`
  is one of these names (a numeric port at most), which defeats DNS rebinding. A request with no `Host` (HTTP/1.0) is
  served. A reverse proxy in front must forward `Host: 127.0.0.1`. Bound to another address, an API key is required.
- **Limits**: request bodies over 1 MiB (`FILTERMATE_API_MAX_BODY_BYTES`) get 413, chunked or not; an expression is at
  most 500 000 characters, a request at most 1 000 layers of at most 1 000 characters each; NaN and Infinity are refused, a buffer is at most 10 000 000
  units (10 000 km in metres) in absolute value. Validation errors (422) say where and why, without echoing the value.

```bash
curl -s -X POST localhost:8000/filters/cross -H "X-API-Key: $KEY" -H "Content-Type: application/json" -d '{
  "source_layer": "lhd", "target_layers": ["batiment"], "predicates": ["Disjoint"],
  "point_cloud_criteria": {"classes": [6]}}'
curl -s -X POST localhost:8000/export -H "X-API-Key: $KEY" -H "Content-Type: application/json" -d '{
  "layers": ["batiment"], "subfolder": "controle/2026-10"}'
```

## MCP server

**In the repository only.** The published plugin is the zip of FilterMate Cloud (`scripts/prepare_plugin_zip.sh --cloud`): it leaves out what `OUT_OF_CLOUD` of `scripts/served_stubs.py` lists: neither MCP server is in it.

FilterMate has two MCP servers, with the same tool names:

| | Built into the plugin | stdio server |
|---|---|---|
| Where it runs | inside QGIS, `http://127.0.0.1:17823/mcp` (port configurable) | outside QGIS, started by the client |
| Needs | nothing: no Python package, no REST API | the REST API running in QGIS, `pip install mcp` on the client side |
| Turned on | AGENT settings, tab **Other applications** (off by default) | by the client's configuration |
| Access | Bearer token, loopback only | API key of the REST API |
| Rules | those of the chat: same tools and Sources ticks, same SQL allowlist, exports and added or removed layers confirmed in QGIS, each change a step of the AGENT history | those of the REST API |

The built-in server is described in [docs/AGENT_MODE.md](AGENT_MODE.md#other-applications-mcp-server-of-the-plugin): its
buttons copy the configuration for MCP clients, the Claude Desktop entry (through `mcp-remote`) and the `claude mcp add`
command. The rest of this section is about the stdio server.

`filtermate_api/mcp/` is a [Model Context Protocol](https://modelcontextprotocol.io) server that lets an AI assistant
(Claude Code, Claude Desktop, any MCP client) list, filter, undo and export layers of the open QGIS project. It does
not talk to QGIS itself: it speaks MCP over **stdio**, started by the client *outside* QGIS, and relays each tool call
to the [REST API](#rest-api) running inside QGIS (one tool per endpoint, the same validation, the same
main-thread safety, the same API key). It imports neither `qgis` nor `fastapi`, and the plugin never imports it:
without `mcp` installed, FilterMate is unchanged.

### Prerequisites

1. **The REST API is running in QGIS with an API key.** The plugin does not start it by itself. Install `fastapi` and
   `uvicorn` in the Python of QGIS (`requirements-api.txt`), set the key and serve the app from the Python console
   (in a thread, so QGIS stays usable):

   ```python
   import os, threading, uvicorn
   from qgis.utils import plugins
   from filter_mate.filtermate_api.config import APIConfig
   from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor
   from filter_mate.filtermate_api.server import create_app

   os.environ["FILTERMATE_API_KEY"] = "<a long random key>"   # or API.api_key_sha256 in config.json
   plugin = plugins["filter_mate"]
   config = APIConfig.load()
   app = create_app(config=config, accessor=QGISFilterMateAccessor(plugin.get_public_api(), plugin))
   server = uvicorn.Server(uvicorn.Config(app, host=config.host, port=config.port, log_level="warning"))
   threading.Thread(target=server.run, daemon=True).start()      # server.should_exit = True stops it
   ```

   The API listens on `http://127.0.0.1:8000` by default. On a loopback bind it accepts any request when no key is
   configured on the QGIS side: the MCP server refuses to start without a key, but only a key set in QGIS makes the API
   check it.
2. **Python 3.10 or later** on the machine of the MCP client, with the SDK: `pip install "mcp>=1.7,<3"` (`mcp` 1.x
   and 2.x both work; 1.7 is the oldest release tested, and with pydantic 2.12 or later `mcp` 1.22 or later is needed).
   This is the client's Python, not the one of QGIS. The plugin zip does not ship `requirements-mcp.txt`, hence the
   command above.

### Configuration

| Setting | Default | Meaning |
|---|---|---|
| `FILTERMATE_API_KEY` (environment) | none, required | the API key, sent as `X-API-Key`. `--api-key-env NAME` reads another variable. There is no option to give the key itself: it would show in the process list. |
| `--url` | `http://127.0.0.1:8000` | base URL of the REST API. A URL that is not on this machine is refused unless `--allow-remote` is given (the key then travels over the network: use `https`). |
| `--timeout` | 45 s | HTTP timeout per call, above the 30 s the API waits for the QGIS main thread. |

The server lives in the plugin folder, `filtermate_api/mcp/`. **Run its `__main__.py` file by path**: it works from any
directory with no `PYTHONPATH`, and a folder named `mcp/` in the client's working directory cannot hide the SDK. The
plugin folder is
`%APPDATA%/QGIS/QGIS3/profiles/default/python/plugins/filter_mate` on Windows (`%APPDATA%/QGIS/QGIS4/profiles/default/...`
for QGIS 4), `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/filter_mate` on Linux
(`.../QGIS/QGIS4/...` for QGIS 4); from a clone of the repository, the clone itself. `python -m filtermate_api.mcp`
also works once `PYTHONPATH` is that folder, but run from a directory that has its own `mcp/` folder it imports that one
instead of the SDK.

**Claude Code**

```bash
claude mcp add filtermate --env FILTERMATE_API_KEY=<key> -- python /path/to/filter_mate/filtermate_api/mcp/__main__.py
# or, as a module (PYTHONPATH = the plugin folder)
claude mcp add filtermate --env FILTERMATE_API_KEY=<key> --env PYTHONPATH=/path/to/filter_mate -- python -m filtermate_api.mcp
```

Put the name first, as above: `--env` takes several values. Use the Python that has `mcp` installed (a virtual
environment's `python`), and `--scope user` to have it in every project.

**Claude Desktop** (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "filtermate": {
      "command": "python",
      "args": ["/path/to/filter_mate/filtermate_api/mcp/__main__.py", "--url", "http://127.0.0.1:8000"],
      "env": { "FILTERMATE_API_KEY": "<key>" }
    }
  }
}
```

### Tools

One tool per REST endpoint. Layers are designated by id or name (list them with `list_layers`), except
`apply_filter`, which takes the name of a vector layer.

| Tool | Endpoint | Does |
|---|---|---|
| `list_layers` | `GET /layers` | layers with id, name, kind (vector / raster / point cloud), CRS, active filter |
| `filter_status` | `GET /filters/status` | vector filters active, last change, last error |
| `filter_state` | `GET /filters/state` | every layer filtered now, of any kind (subset, clipped source) |
| `apply_filter` | `POST /filters/apply` | sets the subset string (provider SQL `WHERE` clause) of one vector layer: plain conditions only, a subquery or a function outside the list answers 400. Without `operator` it replaces the current filter; `AND`, `OR` or `AND NOT` combine it with the current one (narrow, widen, remove). The answer gives the filter replaced and the filters active after the call |
| `describe_layer` | `GET /layers/details` | fields, bands (with the classes of a paletted band) or point attributes of a layer |
| `field_values` | `GET /layers/field-values` | distinct values of a vector field, minimum and maximum; refused on web services |
| `layer_statistics` | `POST /layers/statistics` | count, sum, mean, extremes of a field, or lengths and areas of the geometries, in all or by the values of a field; refused on web services and above 500 000 features |
| `sample_features` | `POST /layers/sample` | up to 20 features with their attributes, optionally matching a QGIS expression (plain conditions only) |
| `set_layer_style` | `POST /layers/style` | one symbol, categories, graduated classes, a raster pseudocolor ramp or gray stretch, opacity |
| `set_labels` | `POST /layers/labels` | labels a vector layer with a field, or turns its labels off |
| `find_algorithms` | `GET /processing/algorithms` | Processing algorithms the agent may run, by words (algorithms of QGIS that make layers or answer statistics) |
| `describe_algorithm` | `GET /processing/algorithm` | parameters and outputs of one, and how to give each |
| `run_algorithm` | `POST /processing/run` | runs it on layers of the project; each layer it makes is a temporary file added to the project |
| `identify_at` | `POST /map/identify` | features and raster values at a point, on the visible layers or the ones named |
| `preview_filter` | `POST /filters/preview` | tries an expression on a private copy of the layer and counts what it keeps |
| `map_context` | `GET /map/context` | CRS, visible extent as WKT, scale, active layer, layers with a selection, rasters with objects drawn in the dock |
| `undo_filter`, `redo_filter` | `POST /filters/undo`, `/redo` | the dock's vector history (not what the other tools record, see above) |
| `cross_filter` | `POST /filters/cross` | filters layers of any kind by the selection of a source layer of any kind (selected features, raster pixels, point cloud points) with spatial predicates, buffer, minimum coverage, combine operator |
| `geometry_filter` | `POST /filters/geometry` | same, by a WKT geometry in a given CRS |
| `point_cloud_filter` | `POST /filters/point-cloud` | keeps points by class, Z, intensity, return number or expression on several point clouds (one step of the dock's history of those layers) |
| `clear_filters` | `POST /filters/clear` | back to the original source, no filter (reverts all of the above except undo / redo); a web service layer added over a work area keeps the cut of that area (`notes`) |
| `list_favorites`, `apply_favorite` | `GET /favorites`, `POST /favorites/{id}/apply` | saved filters |
| `export_layers` | `POST /export` | writes the layers as filtered now below the export root of the QGIS machine |
| `zoom_to` | `POST /map/zoom` | zooms the map to a layer, its selection, a WKT extent or everything |
| `select_features` | `POST /layers/select` | selects by QGIS expression (not SQL), or clears the selection |
| `set_layers_visibility` | `POST /layers/visibility` | checks or unchecks layers in the layer tree |
| `add_layer` | `POST /layers/add` | adds a layer from a path, an https URL or a provider URI (http refused) |
| `remove_layers` | `POST /layers/remove` | removes layers from the project (files kept) |
| `search_open_data` | `GET /open-data/search` | datasets of an allowed open data platform, with their geo resources |
| `segment_objects` | `POST /objects/segment` | SAM draws on a raster the objects that the points or polygons of a guide layer point at, as a new layer |
| `similar_objects` | `POST /objects/similar` | SAM finds on a raster the objects that look like an example (a selected feature, or the objects drawn in the dock), as a new layer to check |
| `detect_objects` | `POST /objects/detect` | FLAIR finds the buildings, pools, greenhouses... of an orthophoto (3 km² at most), as a new layer to check |

The tools carry MCP annotations: the four readers are `readOnlyHint`; no filter tool is destructive (a filter changes
what a layer shows, never its data, and `clear_filters` reverts it); `export_layers` is the only one flagged
destructive, because it writes files and overwrites a file of the same name in its sub-folder. The server also exposes
two read-only resources, `filtermate://layers` and `filtermate://state`. Every tool answers one JSON object as text
(and as `structuredContent` with the SDK versions that produce it); the list tools wrap their rows
(`{"layers": [...]}`, `{"favorites": [...]}`) because an SDK sends a bare list as one text block per row.

Errors reach the assistant as readable tool errors: `503` becomes "QGIS is busy, nothing was changed, retry"; `401` /
`403` "the API key was rejected"; `422` says which field is invalid and why; an unreachable API says to start the REST
API in QGIS; a timeout, or a connection that breaks after a change was sent, tells the assistant to read `filter_state` before
retrying (the change may have been applied). `undo_filter` and `redo_filter` are not idempotent: the server's
instructions ask the assistant to read `filter_state` after one, rather than repeat it blindly.

### Tested

`tests/unit/api/` (a fake REST API on a socket, the MCP server over stdio) and `tests/api/test_mcp_against_real_api.py`
(the real FastAPI app) run without QGIS. `tests/qgis_headless/check_mcp_e2e.py` drives the whole chain in a real QGIS:
a real MCP client starts `filtermate_api/mcp/__main__.py` against the REST API served on the loaded plugin, and every
step is checked on the real layers (subset strings, clipped sources, exported files). Run it in the QGIS image:

```bash
docker run --rm -v "$PWD:/src:ro" qgis/qgis:ltr bash -ec '
  pip install -q --break-system-packages --ignore-installed typing_extensions fastapi uvicorn mcp
  python3 /src/tests/qgis_headless/make_fixtures.py /tmp/fm > /dev/null
  FM_FIXTURES=/tmp/fm xvfb-run -a qgis --nologo --noversioncheck --profiles-path /tmp/profiles \
    --code /src/tests/qgis_headless/check_mcp_e2e.py'
```

It passed on QGIS 3.44 and 4.2 with `mcp` 1.30 and 2.3. Known limit it records: with OGR (GeoPackage, Shapefile),
`apply_filter` with invalid SQL is accepted by the provider and the layer shows nothing; `list_layers` then reports
`feature_count` -1 and `clear_filters` recovers.

### Security

- **An assistant that can call these tools changes what your layers show**, and can write files below the export root.
  Give the key only to a client you trust, and prefer the client's per-tool approval for the tools that change things.
- The key travels in an environment variable of the server process, never on its command line, and is not written in
  any answer. `claude mcp add --env` and `claude_desktop_config.json` store it in the client's configuration file in
  clear text: protect that file.
- The server only talks to a loopback URL (`--allow-remote` to override), uses no proxy for it and follows no redirect,
  so the key goes nowhere else. The REST API's own protections apply to every call (loopback `Host`, size limits,
  export root, validation).
- `undo_filter` only undoes steps of the dock's vector history. What the tools do is not in it, except
  `point_cloud_filter`, which is one step of the dock's history of those point clouds (the dock's Undo on the layer
  reverts it, `undo_filter` does not): `clear_filters` is the way back.
<!--/private-->
