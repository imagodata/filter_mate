# FilterMate architecture

This page is a map of the source tree for a developer who has just cloned the repository. It describes FilterMate 5.1 (QGIS 3.22 to 4.x, Qt5 and Qt6). Paths are relative to the repository root, which is the plugin folder (`filter_mate/`).

Related documents: [AUTOMATION.md](AUTOMATION.md) (Processing, Python API), [AGENT_MODE.md](AGENT_MODE.md) (AGENT section), [SEGMENTATION.md](SEGMENTATION.md) (objects drawn by SAM), [../filtermate_core/README.md](../filtermate_core/README.md) (host-free core), [../extensions/README.md](../extensions/README.md) (extension system), [../adapters/backends/README.md](../adapters/backends/README.md) (backends, written for 4.1), [../CONTRIBUTING.md](../CONTRIBUTING.md).

## Layout

The code follows a hexagonal layout: `core/` holds the logic and the ports (abstract interfaces), `adapters/` implements them for QGIS and the data providers, `ui/` is the presentation layer. The layering is not strict. Much of `core/services/`, `core/tasks/` and `core/geometry/` imports `qgis.core`; most of `core/domain/` and `core/ports/` does not.

| Folder | Role |
|---|---|
| `filtermate_core/` | The filtering semantics free of any host (no QGIS, Qt nor GDAL): criteria, expression combination, the PostGIS and SpatiaLite SQL of the spatial filters, the geometric filter on shapely. |
| `core/` | Domain objects, ports, services, the filter task and its handlers; `core/agent/` for the AGENT section. |
| `adapters/` | Backends (PostgreSQL, Spatialite, OGR, memory), QGIS adapters, repositories, public API; `adapters/agent/` for the network and the history of AGENT. |
| `infrastructure/` | Cross-cutting code: caches, database helpers, logging, DI container, constants, utilities. |
| `ui/` | Controllers, managers, widgets, dialogs, styles and layout of the dock widget. |
| `processing/` | Processing provider, algorithms and shipped models. |
| `filtermate_api/` | The junction between the agent and QGIS: the tools of the chat (`agent_tools.py`) and the accessors they call. |
| `extensions/` | Optional modules discovered at startup (QFieldCloud, favorites sharing). |
| `config/` | Default configuration and configuration helpers. |
| `resources/` | Fonts and QSS style sheets. |
| `i18n/` | Translation sources (`.ts`) and compiled files (`.qm`) for 34 locales. |
| `tests/` | Unit tests, API tests, AST guards, headless QGIS smoke tests. |
| `scripts/` | Release, screenshot, site and QGIS check scripts. Not shipped in the zip. |

Other top-level items: `icons/` (button icons), `website/` (static site published to GitHub Pages by `.github/workflows/deploy-docs.yml`), `metadata.txt` (plugin metadata), `filter_mate_dockwidget_base.ui` (Qt Designer form of the dock).

## Entry point

```
__init__.py            classFactory(iface) -> FilterMate(iface)
filter_mate.py         FilterMate: initGui, menu and toolbar, extensions, Processing provider, unload
filter_mate_app.py     FilterMateApp: layer state, task management, dock lifecycle
filter_mate_dockwidget.py   FilterMateDockWidget: the panel (AGENT, EXPLORING, FILTERING, EXPORTING, configuration)
```

The dock has two stacks of sections on either side of a splitter (`ui/layout/dock_chrome.py`): AGENT and EXPLORING
above, FILTERING, EXPORTING and CONFIGURATION below, one section open at most in each. Opening AGENT folds EXPLORING
and FILTERING; opening FILTERING opens EXPLORING and folds AGENT. The splitter share is kept in the QGIS settings.

With the row of tabs (`APP.DOCKWIDGET.SECTION_HEADERS` = `rail`, the default), EXPLORING and FILTERING are laid out as
one pair (`ui/layout/native_duo.py`, `ui/layout/native_filtering.py`). The fields of the form are moved and dressed, never
made again: same objects, names and signals, which the agent, the favorites and the history drive, and they go back to
their rows with the rails, with the headers stacked and while a layout is edited. `NativeDuo.refresh` can be called at any
time. Two rules to keep:

- never connect a slot to the signals `manageSignal` disconnects (`currentIndexChanged`, `valueChanged`,
  `checkedItemsChanged`, `stateChanged`): it drops every receiver;
- `NativeDuo.selects` says whether EXPLORING may change the selection on the map: only once the user chose in it, until a
  choice is made elsewhere (`leave_map`, called by the panels of widgets and by the agent).

Several things to choose are one field (`ui/widgets/check_field.py`: layers, features, values).
`ui/controllers/target_counts.py` reads in the background how many features of the layers to filter the choice would
keep. Test bench: `tests/qgis_headless/check_native_duo.py`.

- `FilterMate.initGui` calls `_init_extensions()` and `initProcessing()`. `metadata.txt` declares `hasProcessingProvider=yes`, so `qgis_process` calls `initProcessing()` alone, with no `iface`.
- `FilterMate.run()` creates `FilterMateApp` and calls `FilterMateApp.run()`, which creates the dock widget (delegated to `AppInitializer` in `core/services/app_initializer.py` when available).
- `FilterMateApp` is a large legacy class being split into services. New logic belongs in `core/services/` or a handler, not in these three files.
- The dock widget owns the widgets. It delegates behaviour to the controllers of `ui/controllers/`, wired by `ControllerIntegration` (`ui/controllers/integration.py`).
- `FilterMateApp.PROJECT_LAYERS` (a dict keyed by layer id) holds the per-layer properties and filter state. The dock shares it.

## Folders

### `core/`

- `domain/`: what the domain keeps of the plugin: `favorites_manager.py`, `project_favorites.py`, `history_timeline.py`, `api_requests.py` (`OperationReport`). The dataclasses and enums that need no host (`filter_expression.py`, `layer_info.py`, `filter_state.py`, `layer_kind.py` with `LayerKind`, `cross_filter.py` with `CrossFilterRequest` and the predicate table, `raster_filter_criteria.py`, `point_cloud_filter_criteria.py`) are in `filtermate_core/domain/`.
- `ports/`: abstract interfaces (`public_api_port.py`, `qfieldcloud_port.py`, `layer_lifecycle_port.py`, `task_management_port.py`, `segmentation_port.py`) and the `BackendServices` facade (`backend_services.py`). The ports of the core (`backend_port.py`, `cache_port.py`, `filter_executor_port.py`, `geometric_filter_port.py`, `materialized_view_port.py`, `repository_port.py`, `qgis_port.py`) and `filter_optimizer.py` are in `filtermate_core/ports/`.
- `services/`: application services. `task_orchestrator.py`, `task_run_orchestrator.py`, `filter_application_service.py`, `history_service.py`, `favorites_service.py`, `cross_filter_service.py` (v5), `app_initializer.py`.
- `tasks/`: `filter_task.py` (`FilterEngineTask`, a `QgsTask`) and the handlers it delegates to (`filtering_orchestrator.py`, `finished_handler.py`, `export_handler.py`, `subset_management_handler.py`, ...), with sub-packages `dispatchers/`, `executors/`, `builders/`, `collectors/`, `connectors/`, `cache/`. `layer_management_task.py` and `expression_evaluation_task.py` are separate tasks.
- `filter/`: `filter_orchestrator.py` (per-layer backend choice and fallback), `expression_builder.py`, `filter_chain.py`. `expression_combiner.py` is in `filtermate_core/filter/`.
- `geometry/`, `optimization/`, `export/`: buffer and CRS helpers, query analysis and combined-query optimisation, layer exporters.
- `agent/`: the conversation of AGENT without QGIS, Qt nor network (FilterMate Cloud and its wire format in `providers/`, `session.py` with its 16-turn limit, `tool_catalog.json`, `tool_executor.py`, `sql_guard.py` the allowlist of filters, `project_summary.py` the map context, `open_data.py` and `sources.py`, `mcp_client.py` the remote MCP connectors). Details in [AGENT_MODE.md](AGENT_MODE.md).

Modules that need neither QGIS, Qt nor GDAL are in `filtermate_core/` since 5.1 and are imported from there: the aliases left at their former paths under `core/` and `adapters/backends/` are gone (2026-12-07). The plugin imports the core by a relative import, then by its top-level name where a module is loaded outside the plugin package (unit tests); an import that already sat in a `try` doing without the core, or under `TYPE_CHECKING`, is the relative line alone (`filtermate_core/README.md`). `tests/test_filtermate_core_is_host_free.py` keeps the core free of `qgis`, `PyQt`, `osgeo` and of the plugin's other packages.

### `adapters/`

- `backends/`: `factory.py` (`BackendFactory`, `BackendSelector`), then one package per backend: `postgresql/`, `spatialite/`, `ogr/`, `memory/`. Each has a `backend.py`; PostgreSQL also has `mv_manager.py` (materialized views). The R-tree index and the temporary tables of Spatialite are managed in `filtermate_core/sql/spatialite/` (`index_manager.py`, `temp_table_manager.py`).
- `backend_registry.py`: `BackendRegistry` returns the executor for a layer's provider type. It is created in `filter_mate_app.py` and injected into `FilterEngineTask`.
- `qgis/`: QGIS adapters (layers, expressions, signals in `signals/`, `tasks/`) and `coverage_layers/` for rasters and point clouds (see below).
- `repositories/`: layer and history storage.
- `public_api/`: `operations.py` and `filter_mate_public_api.py`; `introspection.py` (fields, values, statistics, samples, identify, map state), `project_control.py` (zoom, selection, visibility, adding and removing layers) and `processing_tools.py` (the Processing algorithms AGENT may find, describe and run, under `core/agent/processing_policy.py`) serve the chat.
- `agent/`: `qt_transport.py` (streamed requests), `bounded_http.py` (every network read of the agent: no redirect, time and size capped), `turn_checkpoint.py` and `turn_effects.py` (undo of a turn and of its steps), `transcript_store.py`.
- `task_builder.py` (`TaskParameterBuilder`), `filter_result_handler.py`, `undo_redo_handler.py`, `database_manager.py`, `app_bridge.py` (service locator used by the legacy app).

### `infrastructure/`

`cache/` (query, geometry, WKT, Spatialite caches), `database/` (connection pool, PostgreSQL and Spatialite helpers, `sql_utils.py`), `di/` (`Container`, `providers.py`), `logging/`, `parallel/`, `streaming/`, `state/`, `feedback/` (message bar helpers), `utils/` (layer, thread, validation helpers), `constants.py` (provider names), `perf_timer.py`, `config/config_migration.py`.

### `ui/`

- `controllers/`: `BaseController` and one controller per area: `exploring_controller.py`, `filtering_controller.py`, `exporting_controller.py`, `favorites_controller.py`, `config_controller.py`, `backend_controller.py`, `layer_sync_controller.py`, `coverage_mode_controller.py` (v5). `registry.py` holds `ControllerRegistry` and `TabIndex`.
- `managers/`: widget configuration, combobox population, config model, export dialogs.
- `widgets/`: custom widgets, `json_view/` (configuration tree), `coverage_panels/` (raster and point cloud EXPLORING panels).
- `dialogs/`, `layout/` (spacing and layout managers), `styles/` (themes, icons, QSS loading), `tools/` (raster pixel picker map tool).

### `processing/` and `filtermate_api/`

- `processing/provider.py`: `FilterMateProcessingProvider` (id `filtermate`). `algorithms/` has the algorithm classes, `models/` the four shipped `.model3` files.
- `filtermate_api/`: `accessors/` (the seam to QGIS: `protocol.py`, `results.py`, `errors.py`, `qgis.py` the bridge to the running plugin, `main_thread.py` which runs QGIS calls on the Qt main thread), `agent_tools.py` (the tools of the chat), and the rules they use (`export_root.py`, `filter_combine.py`, `layer_listing.py`). The layout and its rules are in [filtermate_api/README.md](../filtermate_api/README.md).

### `config/`, `resources/`, `i18n/`

See the sections below.

## Path of a vector filter

1. The user clicks Filter (`pushButton_action_filter`). The button's `clicked` handler calls `launchTaskEvent(state, 'filter')` in `filter_mate_dockwidget.py`. It first offers the task to `ControllerIntegration.delegate_point_cloud_task`, which returns True only when the current layer is a raster or a point cloud (see the next section).
2. For a vector source, `launchTaskEvent` stores the checked target layers in `PROJECT_LAYERS`, splits off raster and point cloud targets (`delegate_split_coverage_targets`) and emits `launchingTask('filter')`.
3. `FilterMateApp.manage_task` receives it (connected in `filter_mate_app.py`). It checks that the dock is ready (it retries every 500 ms, up to 10 times), deals with layers in edit mode, then calls `TaskOrchestrator.dispatch_task` (`core/services/task_orchestrator.py`). If that raises, `_legacy_dispatch_task` is used instead.
4. The orchestrator calls back `FilterMateApp.get_task_parameters`, which validates the current layer and builds the parameter dict with `TaskParameterBuilder` (`adapters/task_builder.py`): a `task` section (layers to filter, expression, `skip_source_filter`), a `filtering` section (buffer, predicates) and `forced_backends`.
5. `FilterMateApp._execute_filter_task` (the orchestrator's filter callback) creates `FilterEngineTask(description, task_name, task_parameters, backend_registry=...)` (`core/tasks/filter_task.py`), connects the completion handlers, freezes the canvas and adds the task to `QgsApplication.taskManager()`.
6. In the worker thread, `FilterEngineTask.run` goes through `TaskRunOrchestrator`, then `ActionDispatcher` (`core/tasks/dispatchers/action_dispatcher.py`) routes the action (`filter`, `unfilter`, `reset`, `export`). For a filter, `FilteringOrchestrator.execute_filtering` (`core/tasks/filtering_orchestrator.py`) filters the source layer, then the target layers, in parallel (`infrastructure/parallel/`) or sequentially.
7. For each target layer, `FilterOrchestrator.orchestrate_geometric_filter` (`core/filter/filter_orchestrator.py`) calls `BackendFactory.get_backend` (`adapters/backends/factory.py`) and builds the expression through the backend's `expression_builder.py`. `postgresql/` writes SQL for PostGIS, `spatialite/` SQL for Spatialite and GeoPackage, `ogr/` serves file formats without a SQL subset, `memory/` memory layers. A forced backend (`forced_backends` in the parameters) is honoured, and a failing backend falls back to another.
8. The worker thread never calls `setSubsetString`. It queues `(layer, expression)` pairs (`FilterEngineTask.queue_subset_request`). Nor does it read a memory layer of the project, which the main thread writes in as edits are saved: `capture_layer_facts` (`infrastructure/utils/layer_facts.py`) takes its features when the task is created, `own_reading` / `own_layer` / `read_features` (`adapters/backends/source_refusal.py`) give the worker what stands for it (`FeatureReading`, `infrastructure/utils/layer_reading.py`), and what QGIS looks for in it by itself (an expression, a calculated field, a subset, the query of a virtual layer) is read on the main thread, a slice at a time (`adapters/qgis/main_thread_reads.py`). An export writes a memory layer of its own (`layer_to_export`); its style is written by the layer of the project, on the main thread.
9. `FilterEngineTask.finished` runs on the main thread. `FinishedHandler` (`core/tasks/finished_handler.py`) applies the queued subsets with `apply_pending_subset_requests`, which calls `safe_set_subset_string` (`infrastructure/utils`), then schedules one canvas refresh.
10. `taskCompleted` triggers `FilterMateApp.filter_engine_task_completed`, which calls `FilterResultHandler.handle_task_completion` (`adapters/filter_result_handler.py`): history push, cache clearing, auto-zoom, backend indicator, completion message. Undo and redo are handled by `adapters/undo_redo_handler.py` with `core/services/history_service.py`.

`FilteringController.execute_filter` (`ui/controllers/filtering_controller.py`) validates the configuration but returns False, so the path above is the one that runs. The controller still builds the `FilterConfiguration` and receives the task-started and task-completed callbacks.

## Coverage mode: rasters and point clouds (v5)

When the current layer is a raster or a point cloud, EXPLORING shows a panel of that kind and the dock's buttons run a cross filter instead of the vector task.

- `ui/controllers/coverage_mode_controller.py` (`CoverageModeController`) swaps the EXPLORING groups, owns the panels of `ui/widgets/coverage_panels/` (`raster_exploring_panel.py`, `point_cloud_exploring_panel.py`, `histogram_widget.py`) and implements `handle_task` for `filter`, `unfilter`, `reset`, `undo`, `redo` and `export`. `ui/controllers/coverage_dock_extras.py` adds the layer card and the tool rail buttons of the layer kind; `ui/tools/pixel_picker_tool.py` is the map tool.
- `core/services/cross_filter_service.py` (`CrossFilterService`) handles every source/target pair except vector to vector. It keeps the cross operation history per source layer so Undo, Redo and Unfilter can restore derived sources. The model is in `filtermate_core/domain/cross_filter.py`; snapshots and history are in `filtermate_core/domain/filter_state.py`.
- `adapters/qgis/coverage_layers/` does the QGIS work:
  - `source_jobs.py`: turns the EXPLORING selection into a source geometry (`VectorSourceJob`, `RasterSourceJob`, `PointCloudSourceJob`).
  - `target_appliers.py`: applies it to a target (`VectorTargetJob`, `RasterTargetJob`, `PointCloudTargetJob`). A job runs `prepare` on the main thread, `compute` in the task, `apply` on the main thread again.
  - `cross_filter_task.py`: the `QgsTask` that runs the jobs.
  - `raster_adapter.py`, `point_cloud_footprint.py`, `geometry_tools.py`: raster statistics and pixel selection, footprint of selected points, geometry helpers.
  - `gdal_warp.py`, `pdal_cli.py`, `hag_task.py`: `gdal.Warp` wrapper, the `pdal` executable, height above ground.
  - `exporters.py`, `favorites_bridge.py`.
  - `sam_model.py`, `segmentation.py`: the SAM 2.1 model (downloaded on request, checked against its SHA-256) run with `onnxruntime`, and the objects it draws. `ui/controllers/segmentation_controller.py` drives the pipette; `processing/algorithms/segmentation_algorithm.py` is `filtermate:segment_from_features`. `onnxruntime` is declared by `python_dependencies` in `metadata.txt` and installed into the QGIS profile after a confirmation. See [SEGMENTATION.md](SEGMENTATION.md).
  - `flair_model.py`, `class_detection.py`: the FLAIR-HUB model (its file is put there by the user), the tiles, the mosaic of IGN left out and the objects of a class. `processing/algorithms/class_detection_algorithm.py` is `filtermate:detect_classes`, `class_detection_task.py` the same search for the PIPETTE group, `adapters/public_api/detected_objects.py` for the agent. The published plugin leaves all of it out while the model is hosted nowhere (`served.CLASS_DETECTION`).
  - `point_cloud_terrain.py`, `point_cloud_chain.py`: the ground, the roofs and the crowns of a point cloud found by their shape (numpy and GDAL; its constants were measured, see `scripts/lidar_chain/README.md`), and the read by PDAL that feeds it. `processing/algorithms/point_cloud_terrain_algorithm.py` is `filtermate:terrain_buildings_trees`.
- Derived sources: a raster is clipped to a VRT, a point cloud to a COPC file. The layer keeps its id and style; its data source is swapped (`setDataSource`). `snapshots.py` keeps the registry of swapped layers (`DerivedSourceRegistry`): it writes the original source back into the saved project XML and restores every layer when the plugin unloads.
- Cache: `cache.py` manages the folder of derived files, `<QGIS profile>/filtermate/cache/<session>/` unless `APP.OPTIONS.CROSS_FILTER.cache_dir` is set. `collect_garbage` removes files that no layer or undo step uses. `cache_max_gb` caps the size. A lock file protects a live session from other QGIS instances.
- When the source is a vector layer, raster and point cloud targets are removed from the vector task and clipped by the same source geometry after it is launched (`delegate_vector_source_coverage_task`).

## Streaming sources: web services and remote files (5.0)

A layer whose data is read over the network (WFS, OGC API Features, ArcGIS Feature / Map Server, WMS / WMTS / XYZ, WCS, vector tiles, remote EPT / COPC, `/vsicurl/` files, MSSQL / Oracle / HANA) follows the same paths as a local one, with three rules: no network read on the main thread, every read bounded, and no result that is wrong or partial without saying so. The plan and its history are in [internal/plans/V5_STREAMING/](internal/plans/V5_STREAMING/README.md).

- **Classification.** `filtermate_core/domain/source_capability.py` (`classify`, pure Python) tells from the provider key and the source string where the data lives (local file, database, web service, remote file), the filter language of the server (`ServerFilter`: OGC Filter, CQL2, SQL `where`, provider SQL), whether raster pixels are values or a rendered image (`ValueKind`), whether a count goes over the network (`NetworkCost`) and the longest key list sent to a service (500). `adapters/qgis/source_capability_probe.py` caches it per layer (`capability_for_layer`, `counts_cheaply`, `feature_count_or_none`).
- **Keys and literals.** `filtermate_core/domain/stable_key.py` chooses a key proven unique (declared key, then `gml_id` / `cleabs` / `objectid`-like fields checked in the task); a web service without one refuses a key list (a WFS is then cut by the extent of the source, see below). `filtermate_core/filter/pk_formatter.py` is the only formatter of key literals. Past 1,000 keys the filter of a GeoPackage, source or target, lists them as one JSON literal (`json_key_clause`); a layer QGIS compares with each key (in memory, delimited text, Shapefile, GeoJSON) lists 5,000 at most, and says so past them; as a source, one of 10,000 rows or fewer in memory lists them all.
- **Attribute filters sent to a server.** `filtermate_core/filter/server_dialect.py` says whether an expression translates completely (`FULL`), in part (`PARTIAL`: AND-split, the rest evaluated locally) or not at all (`NONE`) for a dialect; `adapters/qgis/server_filter_translation.py` walks the real `QgsExpression` tree (WFS: `QgsOgcUtils`). Only a `FULL` translation is set as a subset. `adapters/qgis/server_subset_job.py` prepares the new provider (and a rollback provider) in a task and installs it on the main thread; `filtermate_core/filter/server_transfer_policy.py` (`transfer_mode`) decides per QGIS version: asynchronous from 3.32, synchronous WFS from 3.24 to 3.31, refused before (the 3.22 setter crashes).
- **Spatial filters and bounded copies.** For a web service target, `adapters/qgis/remote_materializer.py` reads the features of the source extent only (server BBOX), evaluates the exact predicate locally and returns the keys; it also evaluates a `PARTIAL` residual on a bounded copy (`APP.OPTIONS.REMOTE_MATERIALIZATION`: 20,000 features / 90 s by default). A result cut by the limit is reported as partial, never as complete. Where the keys cannot be listed (more than 500 of them, a list longer than the address a server reads — `source_capability.key_list_fits`, 8,000 bytes by default, `REMOTE_MATERIALIZATION.max_request_bytes` —, no stable key, or a QGIS on which no service read is checked) a WFS target is cut by the extent of the source instead: its subset is `intersects_bbox($geometry, geom_from_wkt('POLYGON((...))'))` (`source_capability.extent_subset`), the one function call the WFS dialect validates (`server_dialect`, node `extent`) and QGIS sends as `<fes:BBOX>`; the outcome says it is a cut by extent (`by_extent`), never an exact one. A service may also refuse a list of keys far under 500 (their address is too long for it: read on a real WFS at about 100 keys): the exact filter leaves its cut by extent in `adapters/qgis/extent_fallback.py`, and whoever sets the filter and sees it refused sets that one instead (`VectorTargetJob.apply`, `apply_pending_subset_requests`). Not for AND NOT nor Disjoint (negations), nor for OGC API Features and ArcGIS. Where QGIS cannot report a protocol error (before 3.26, or QGIS < 3.36 under Python 3.12, #197) a service read is refused.
- **Exploration.** `adapters/qgis/async_query.py` runs value lists, feature lists, zooms and filtered extents of a non-cheap layer in cancellable `QgsTask`s (`submit_query`, one `QuerySlot` per widget, generation tokens drop stale results); expressions evaluated in a worker are checked first (`remote_expression_is_safe`). The panels read a layer past 50 000 features the same way, local or not (`adapters/modules/long_reads.py`; `to_read`: those its filter leaves, once they are counted, so that 48 000 left of 480 000 are read at once): their widgets keep the figures of before until the task is over (`WidgetsDriver.read_over`); Filter reads at once. What only the GUI thread can read (a joined field, an aggregate, a variable that holds a layer) goes through the same `submit_query`, `in_slices=True`: a generator advanced 30 ms at a time between two turns of the event loop (`SlicedRead`), once a task had QGIS open the file when it is a long one (`open_first`, which holds what it opened until that read takes it; no other task opens it before), and given up when QGIS is about to write in that file, for its layer or for another one of the project (`long_reads.beside`): the panels start it again after the edit, « Several » reads its rows at once. « Several » of EXPLORING ticks a selection of more than 5 000 features the same way (`tickSelected`), those its filter hides chosen without being ticked, as OGR gives them too; whoever uses what is ticked reads it at once. On a long file, « One » is limited to what is ticked once a task read it (`ExploringController._link_read`); « Several » still reads such a file on the main thread, for its list and for what « Exclude » hides (`WholeChoices.hidden_choice`). The source a task reads is made by `task_source`: read on the main thread when QGIS looks into a memory layer for it (`main_thread_reads.worker_source`), and one of its own for each reading that evaluates a virtual field, or a field joined by one (`calculated_fields`), which QGIS 4.3 and 4.4 crash on twice from the same source. `SnapshotQueryTask.features` copies the request, refuses a field a worker cannot evaluate, and holds the lock of the task while the iterator of such a reading is made: before QGIS 4.3 it reads the project then, and `safe_cancel_all_tasks(wait=True)` waits for it before the project is cleared (`reads_the_project`), as it does for the filters. One task at a time opens a long file (`long_reads.opening`); one given up leaves the queue.
- **Rasters.** Remote COG / WCS / PostgreSQL rasters are value rasters: statistics and previews run in workers (`raster_statistics_task.py`, `raster_surface_task.py`) on a bounded capture, and a WCS used as a source or target is copied to a GeoTIFF of the session cache, bounded to the kept zone (`raster_materialization.py`). WMS / WMTS / XYZ / ArcGIS MapServer layers are rendered images: colour selection on a bounded render (`rendered_raster.py`). A WMS, a WMTS or XYZ tiles (provider `wms`) are filter targets all the same: the worker captures the image over the area kept (`materialize_web_map`), on the finest grid a pixel budget affords (`CROSS_FILTER.web_map_target_max_pixels`, a level of the tiles when the service has levels: `web_map_grid`), then cuts it as a local raster; the outcome says it is a still image and its resolution (`captured`), and how many requests the service did not answer. Unfilter puts the live service back. An ArcGIS MapServer and a GDAL description of a WMS stay refused.
- **Vector tiles** are targets only: the filter is written into the `filterExpression` of the basic renderer and labeling rules (`vector_tile_filters.py`, `vector_tile_target.py`) and restored by the snapshots.
- **Remote point clouds** (EPT, COPC over http) are read through the PDAL readers with the useful extent (`pdal_cli.py`), never as a whole.
- The dock, Processing, the Python API and the chat of AGENT share these paths: a public API cross filter to a WFS takes the same bounded path as the dock.

## Public API and automation

`adapters/public_api/operations.py` implements the operations without the dock: `cross_filter`, `cross_filter_by_geometry`, `filter_point_clouds`, `clear_filters`, `export_layers`, `apply_favorite`, `list_favorites`, `filter_state`. They run synchronously on the main thread, one at a time (`busy_reason`), and record their changes in the cross filter history.

Three surfaces share it:

| Surface | Code |
|---|---|
| Processing, `qgis_process`, models | `processing/` |
| Python API | `adapters/public_api/filter_mate_public_api.py`, returned by `FilterMate.get_public_api()` |
| Chat of AGENT | `filtermate_api/agent_tools.py`, on `QGISFilterMateAccessor` |

Parameters and examples are in [AUTOMATION.md](AUTOMATION.md). Add a new operation in `operations.py` first, then expose it on each surface.

## Extensions

`extensions/` holds optional modules. `ExtensionRegistry` (`extensions/registry.py`) discovers every sub-package that exposes an `Extension` class deriving from `BaseExtension` (`extensions/base.py`), then runs `check_dependencies`, `initialize(iface)`, `create_ui` and, on unload, `teardown`. `FilterMate._init_extensions` drives this from `initGui`. An extension whose dependencies are missing disables itself and FilterMate runs unchanged.

- `extensions/qfieldcloud/`: export of filtered layers to QFieldCloud (needs `qfieldcloud-sdk`).
- `extensions/favorites_sharing/`: share favorites through git repositories; has its own [README](../extensions/favorites_sharing/README.md).

An extension declares its configuration keys in `config_schema()`; they appear under `EXTENSIONS.<id>` in `config.json`. The full tree and the extension guide are in [../extensions/README.md](../extensions/README.md).

## Configuration

- `config/config.default.json`: the reference. Each setting is `{"value": ..., "description": ..., "choices"/"min"/"max": ...}`; keys starting with `_` (`_display_name`, `_hidden`) drive the Configuration tab. Top-level sections: `APP`, `CURRENT_PROJECT`, `EXTENSIONS`.
- At start, `config/config.py` (`init_env_vars`) loads `config.json` from the `FilterMate` folder of the QGIS profile, creating it from the default when missing. It merges new keys, refreshes the metadata of existing keys and keeps user values (`_migrate_config`). `ENV_VARS` holds paths and the loaded data.
- Other modules: `feedback_config.py` (message verbosity), `theme_helpers.py`, `config_metadata.py`. See [../config/README_CONFIG.md](../config/README_CONFIG.md).
- The Configuration tab is a JSON tree (`ui/widgets/json_view/`) managed by `ui/managers/config_model_manager.py`.
- Plugin metadata is in `metadata.txt` (version, QGIS 3.22 to 4.99: QGIS 4 compatibility comes from `qgisMaximumVersion`).

## Internationalization

User strings go through `tr()` or `QCoreApplication.translate`. `i18n/FilterMate.pro` lists the source files and the 34 `FilterMate_<locale>.ts` files; the compiled `.qm` files are tracked in git and shipped. Update the catalogs with `pylupdate5 FilterMate.pro` (in `i18n/`), then `scripts/i18n_processing_context.py` and `scripts/i18n_runtime_contexts.py` (strings translated through helpers such as `_tr('...')`, `self._tr('...')` or `dw.tr('...')`, which pylupdate5 misses or files under the wrong context), translate, and compile with `lrelease`; `tests/unit/test_i18n_runtime_contexts.py` fails if the second script was skipped. `FilterMate` loads `i18n/FilterMate_<locale>.qm` with a `QTranslator` and can reload it when the language is changed in the Configuration tab. The zip script leaves out `.ts` and `.pro` files.

## Tests and CI

- `tests/unit/` mirrors the plugin layout (`core`, `adapters`, `infrastructure`, `ui`, `processing`, `extensions`). `tests/api/` tests the tools of the chat and the accessor. `tests/conftest.py` mocks `qgis.*` so these run without QGIS.
- AST guards at the top of `tests/`: `test_no_unscoped_qt_enums.py`, `test_no_qtwidgets_relocated_symbols.py`, `test_no_unguarded_sip_import.py`, `test_no_bare_disconnect_on_qgis_signals.py`, `test_no_clear_on_map_layer_combobox.py`, `test_no_layout_insert_item_temporaries.py`, plus `test_package_import_exports.py` and `test_backend_services_facade_calls.py`. Each walks the plugin source and fails on a pattern that broke in a real QGIS.
- `tests/qgis_headless/`: scripts run inside QGIS Docker images (fixtures, engine smoke test, dock smoke test under Xvfb). They are not pytest modules. The `check_stream_*.py` scripts check the streaming sources against loopback HTTP fixtures (WFS, OGC API, ArcGIS, COG, MBTiles, COPC / EPT); `FM_STREAM_PUBLIC=1` also runs them, and `check_stream_e2e.py`, against public services.
- `.github/workflows/test.yml`: flake8, then pytest on Python 3.10 and 3.12.
- `.github/workflows/qgis-headless.yml`: the headless scripts on `qgis/qgis` images from QGIS 3.22 to nightly.
- These two workflows are turned off on GitHub since 2026-11-06: run `python -m pytest tests/ -o "addopts="` and the headless scripts in Docker locally before a merge (see [CONTRIBUTING.md](../CONTRIBUTING.md)).
- `.github/workflows/release.yml`: on a `v*.*.*` tag, runs the tests, checks the tag against `metadata.txt`, builds the zip of FilterMate Cloud (`scripts/prepare_plugin_zip.sh --cloud`), checks that the service holds its texts, creates the GitHub release and publishes to plugins.qgis.org.
- `.github/workflows/deploy-docs.yml`: publishes `website/` to GitHub Pages.
