# Native engine entry without the dock (PR 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A filter of the native engine (`FilterEngineTask`) can be built and launched from a source layer, a choice and FILTERING-shaped settings, without the dock: no read of the current layer or of the dock's widgets, no write to `PROJECT_LAYERS`; FILTERING keeps its behavior and uses the same construction.

**Architecture:** A package `adapters/native_filter/` holds the one construction of the task parameters (`parameters.py`) and the one reading of a choice (`choice.py`). FILTERING (`FilterMateApp.get_task_parameters`, `TaskParameterBuilder`, EXPLORING's `get_exploring_features`, the dock's `exploring_custom_selection`) calls them after reading its widgets. `FilterMateApp.run_native_filter` launches a task built that way behind the same guards as `manage_task('filter')`, and its completion runs only the parts of `FilterResultHandler` that hold for any filter (canvas refresh, zoom, expression cache).

**Tech Stack:** PyQGIS (QGIS 3.22 to 4.x, Qt5 and Qt6), pytest with the QGIS mocks of `tests/conftest.py`, headless QGIS benches in Docker (`qgis/qgis:ltr`, `qgis/qgis:latest`).

**Spec:** `docs/superpowers/specs/2026-12-07-panel-spatial-filtering-design.md`, section 9 « Entrée du moteur natif sans le dock (PR 2) » and « Vérification attendue ».

## Global Constraints

- « Une seule construction de ce dict » : FILTERING and the entry call the same functions; no second copy of the deduplication, expression validation, key-expression or target-validation logic.
- The entry « n'écrit pas `PROJECT_LAYERS` et ne lit ni la couche courante ni les widgets du dock ».
- Its inputs include the settings outside `FILTERING_KEYS`: `use_centroids_source_layer`, `use_centroids_distant_layers`, `centroid_layers`, `buffer_value_property`, `buffer_value_expression`, `simplify_tolerance`.
- FILTERING keeps its two « toutes les entités » states (multiple selection with nothing checked; empty or bare-field expression with `skip_source_filter`); the entry never asks for them (`skip_source_filter` always False there, an empty choice is not launched).
- The remote reading of a web-service choice (`exploring_controller._remote_features`) is not extracted; `read_choice` refuses a web-service source.
- The launch keeps the guards of `manage_task('filter')`: unloading, API operation running, server filter pending, layers being removed, layers in edit mode, backend registry context, dependent layer.
- « Aucun changement visible » : FILTERING's tests and benches give the same results before and after; the expressions EXPLORING builds are byte-identical.
- Python 3.8 syntax (archive validation), flake8 max line length 200, code and comments in English, Google docstrings.

## Review Focus

1. A FILTERING filter launched while an entry task runs, and the reverse: the second cancels the first (same task description), the dock's combo protection is never left set by an entry task, and the entry's `on_finished` receives `canceled`.
2. The source layer removed while an entry task runs: its results are ignored, `on_finished` receives `ignored`, no error message.
3. A source or target layer in edit mode: the same dialog as FILTERING; Cancel launches nothing and `run_native_filter` returns False.
4. A target whose `infos` miss keys: the entry auto-fills its own copy and leaves `PROJECT_LAYERS` untouched; FILTERING still writes the filled keys back as today.
5. A choice of more keys than the source's `in_list_max`, and text keys holding quotes: the expression is chunked into `( … OR … )` and the quotes doubled, byte-identical to what EXPLORING built before.

Each line has its test in the task that owns the code (Task 4 for 1–3, Task 1 for 4, Task 2 for 5).

---

### Task 1: One construction of the task parameters

**Files:**
- Create: `adapters/native_filter/__init__.py` (empty docstring module), `adapters/native_filter/parameters.py`
- Modify: `core/services/filter_config_builder.py:484-560` (`LayerFilterConfig`, `LayerFilterBuilder.build_layers_to_filter`, `_validate_and_build_layer_info`)
- Modify: `adapters/task_builder.py:392-520` (`build_common_task_params` delegates)
- Modify: `filter_mate_app.py:2570-2610` (`get_task_parameters` uses `build_filter_task_parameters`)
- Test: `tests/unit/adapters/native_filter/test_parameters.py`, existing `tests/unit/test_app_task_config.py`, `tests/unit/adapters/test_task_builder_*.py`

**Interfaces:**
- Produces:
  - `task_section(features, expression: str, layers_to_filter: List[Dict], *, is_selecting: bool, options: Mapping, session_id: str = "", db_file_path: str = "", project_uuid: str = "", forced_backends: Optional[Mapping] = None, history_manager: Any = None) -> Dict[str, Any]` — the `task` section exactly as `build_common_task_params` builds it today (features deduplicated by id, display expression without comparison operator → `''`, `feature_fids`, keys `features, feature_fids, is_selecting, expression, options, layers, db_file_path, project_uuid, session_id`, plus `history_manager` when given and `forced_backends` when not None).
  - `build_filter_task_parameters(layer_entry: Mapping, task: Dict[str, Any], *, config_data: Any, skip_source_filter: bool, forced_backends: Optional[Mapping] = None, filtering: Optional[Mapping] = None, source_subset: Optional[str] = None) -> Dict[str, Any]` — `dict(layer_entry)` with `task` = `dict(task, config_data=config_data, skip_source_filter=skip_source_filter)` and root `forced_backends` when not None. With `filtering` None (FILTERING) the sections stay the live dicts of the entry, as today. With `filtering` given (the entry) `infos`, `exploring` and `filtering` are new dicts: `filtering = {**layer_entry["filtering"], **filtering}`, `infos["is_already_subset"] = bool(source_subset)`.
  - `LayerFilterConfig.update_project_layers: bool = True`; `LayerFilterBuilder.build_layers_to_filter(source_layer, layer_ids: Optional[Sequence[str]] = None)` — `layer_ids` None reads `PROJECT_LAYERS[source]["filtering"]["layers_to_filter"]` as today.

- [ ] **Step 1: Write the failing tests** in `tests/unit/adapters/native_filter/test_parameters.py` (load the module inside a package as `tests/unit/adapters/test_filter_result_zoom_source.py::_load` does):
  - `test_task_section_matches_the_dock_section`: two features with the same id and one other, expression `'"pop" > 5'` → `features` has 2 items, `feature_fids == [1, 2]`, `expression == '"pop" > 5'`; expression `'"nom"'` → `''`; `options`, `is_selecting`, `session_id`, `forced_backends` passed through.
  - `test_filtering_given_detaches_every_section`: entry `{"infos": {"layer_id": "a"}, "exploring": {"is_selecting": True}, "filtering": {"buffer_value": 0.0, "geometric_predicates": ["Intersect"]}}`, `filtering={"buffer_value": 200.0, "use_centroids_source_layer": True}`, `source_subset='"x" = 1'` → result `filtering == {"buffer_value": 200.0, "geometric_predicates": ["Intersect"], "use_centroids_source_layer": True}`, `infos["is_already_subset"] is True`, and `result[k] is not entry[k]` for `infos`, `exploring`, `filtering`; `entry` deep-equal to its `copy.deepcopy` taken before.
  - `test_filtering_none_keeps_the_live_sections`: `result["filtering"] is entry["filtering"]` (FILTERING as today), `result["task"]["skip_source_filter"] is True` when passed True, `result["task"]["config_data"] is config`.
  - `test_targets_auto_filled_in_a_copy_only` (Review Focus 4): `LayerFilterBuilder` with `LayerFilterConfig(update_project_layers=False, log_diagnostics=False)`, a target whose `infos` lack `primary_key_name` → returned info holds it, `PROJECT_LAYERS[target]["infos"]` does not; with the default config it does (today's behavior).
  - `test_targets_from_given_ids`: `build_layers_to_filter(source, layer_ids=["t2"])` returns `t2` although `PROJECT_LAYERS[source]["filtering"]["layers_to_filter"] == ["t1"]`.

- [ ] **Step 2: Run them to verify they fail**
  Run: `python3 -m pytest tests/unit/adapters/native_filter/test_parameters.py -q -o addopts= -p no:cacheprovider`
  Expected: FAIL (module `adapters.native_filter.parameters` not found; `layer_ids` / `update_project_layers` unknown).

- [ ] **Step 3: Implement** `task_section` and `build_filter_task_parameters` in `adapters/native_filter/parameters.py` (stdlib only; logging as `build_common_task_params` does, at DEBUG). Move the body of `TaskParameterBuilder.build_common_task_params` into `task_section`; the method keeps its signature and calls it with `is_selecting=self._is_selecting_active()`, `options=self._dockwidget.project_props.get("OPTIONS", {}) if self._dockwidget else {}`, `forced_backends=getattr(self._dockwidget, 'forced_backends', None)`. Add `layer_ids` and `update_project_layers` to `LayerFilterBuilder` (the `.update(update_info)` at line 623 only when the flag is on). In `get_task_parameters`, replace the assembly of lines 2586-2608 by `build_filter_task_parameters(task_parameters, task, config_data=self.CONFIG_DATA, skip_source_filter=…, forced_backends=getattr(self.dockwidget, 'forced_backends', None))`, keeping `determine_skip_source_filter` (it reads `task_parameters["task"]`: set `task_parameters["task"] = task` first, as today) and `_initialize_filter_history` (filter only, after the assembly, it writes `before_run` into the returned `task`).

- [ ] **Step 4: Run the new and the existing tests**
  Run: `python3 -m pytest tests/unit/adapters/native_filter tests/unit/test_app_task_config.py tests/unit/adapters/test_task_builder_skip_source.py tests/unit/adapters/test_task_builder_is_selecting.py -q -o addopts= -p no:cacheprovider`
  Expected: all PASS.

- [ ] **Step 5: Commit**
  `git add adapters/native_filter core/services/filter_config_builder.py adapters/task_builder.py filter_mate_app.py tests/unit/adapters/native_filter`
  `git commit -m "refactor(filter): one construction of the native task parameters, FILTERING uses it"`

### Task 2: One reading of a choice

**Files:**
- Create: `adapters/native_filter/choice.py`
- Modify: `ui/controllers/exploring_controller.py:2238-2543` (`get_exploring_features`: single, list and custom paths)
- Modify: `filter_mate_dockwidget.py:5118-5178` (`exploring_custom_selection` loads through `features_matching`)
- Test: `tests/unit/adapters/native_filter/test_choice.py`

**Interfaces:**
- Produces:
  - `SINGLE, MULTIPLE, CUSTOM = "single_selection", "multiple_selection", "custom_selection"`
  - `key_expression(pk_name: Optional[str], keys: Sequence, pk_is_numeric: bool, *, single: bool = False, in_list_max: Optional[int] = None) -> Optional[str]` — `"pk" = lit` when `single`, else `"pk" IN (a, b)`, chunked by `in_list_max` into `("pk" IN (…) OR "pk" IN (…))`; `pk_name` None → `$id = n` / `$id IN (n, m)`; literals by `core.filter.pk_formatter.format_key_literal(value, numeric, QGIS_EXPRESSION)`; None when `keys` is empty.
  - `features_matching(layer, expression: str) -> list` — `layer.getFeatures(with_layer_context(QgsFeatureRequest().setFilterExpression(expression), layer))` as a list.
  - `@dataclass(frozen=True) class ChoiceReading: features: list; expression: str; empty: bool; refusal: Optional[str] = None`
  - `read_choice(layer, infos: Mapping, mode: str, expression: str = "", keys: Sequence = ()) -> ChoiceReading` — web-service source (`classify_layer(layer).is_remote_service`) → refusal; custom: empty or bare-field expression (`should_skip_expression_for_filtering`) → `empty=True`; single / multiple: no key → `empty=True`; otherwise the features of `features_matching` with the key expression (`single=True` in single mode, the source's `in_list_max`) or the custom expression; none → refusal « keeps no feature »; an unknown mode → `ValueError`. Key field not in the layer → `$id`, as EXPLORING does.

- [ ] **Step 1: Write the failing tests** in `tests/unit/adapters/native_filter/test_choice.py`:
  - `test_key_expression_strings` (Review Focus 5): `("code", [1, 2], True)` → `'"code" IN (1, 2)'`; `single=True, keys=[7]` → `'"code" = 7'`; text key `"l'Isle"` non-numeric → `'"nom" IN (\'l\'\'Isle\')'`; `in_list_max=2, keys=[1, 2, 3]` → `'("code" IN (1, 2) OR "code" IN (3))'`; `pk_name=None, keys=[4, 5]` → `'$id IN (4, 5)'`; `pk_name=None, single=True` → `'$id = 4'`; `keys=[]` → None.
  - `test_read_choice_empty_and_refused`: custom `""` and `'"nom"'` → `empty is True`, `features == []`; multiple `keys=()` → `empty`; custom `'"pop" > 1e9'` on a fake layer returning no feature → `refusal` set, `empty is False`; remote layer → `refusal` set; mode `"all"` → `ValueError`.
  - `test_read_choice_keys_read_the_features`: fake layer whose `getFeatures` records the request expression → multiple `keys=[1, 2]` asks `'"code" IN (1, 2)'`, single `keys=[1]` asks `'"code" = 1'`.

- [ ] **Step 2: Run them to verify they fail**
  Run: `python3 -m pytest tests/unit/adapters/native_filter/test_choice.py -q -o addopts= -p no:cacheprovider`
  Expected: FAIL (module not found).

- [ ] **Step 3: Implement** `choice.py`, then make EXPLORING read through it: the single path's key expression (lines 2369-2380) and its `$id` fallback (2303) call `key_expression(..., single=True)`; the list path (2482-2518) calls `key_expression(pk_name, values, bool(pk_is_numeric), in_list_max=capability.in_list_max)` after its web-service limit warning, which stays in the controller; the custom path (2283-2293) and the list reload (2524-2532) call `features_matching`; `exploring_custom_selection` loads with `features_matching`. The OGR `"fid" = n` fallback of the single path (2402-2407) stays where it is (it is EXPLORING's, not a key expression).

- [ ] **Step 4: Run the tests of the reading and of EXPLORING**
  Run: `python3 -m pytest tests/unit/adapters/native_filter -q -o addopts= -p no:cacheprovider` then `python3 -m pytest tests/unit/ui/controllers -q -o addopts= -p no:cacheprovider`
  Expected: all PASS (ui/controllers: 1598 passed, as before the change).

- [ ] **Step 5: Commit**
  `git commit -m "refactor(exploring): one reading of a choice, shared with the native entry"`

### Task 3: The parameters of a filter built without the dock

**Files:**
- Modify: `adapters/native_filter/parameters.py`
- Test: `tests/unit/adapters/native_filter/test_parameters.py`

**Interfaces:**
- Consumes: `task_section`, `build_filter_task_parameters`, `LayerFilterBuilder(…, LayerFilterConfig(update_project_layers=False))` (Task 1); `ChoiceReading` (Task 2).
- Produces: `native_filter_parameters(source_layer, choice: ChoiceReading, filtering: Mapping, *, project_layers: Mapping, project, config_data: Any, options: Mapping, session_id: str = "", db_file_path: str = "", project_uuid: str = "", forced_backends: Optional[Mapping] = None) -> Dict[str, Any]` — raises `ValueError` when the source is not in `project_layers`, when `choice.empty` or `choice.refusal`; targets from `filtering.get("layers_to_filter", [])`; `is_selecting=False`; `skip_source_filter=False`; `source_subset=source_layer.subsetString()`.

- [ ] **Step 1: Write the failing tests:**
  - `test_entry_parameters_equal_the_dock_parameters`: a fake `PROJECT_LAYERS` with source `s` and target `t`, FILTERING settings `F` (predicates `["Intersect", "BBOX"]`, buffer 200, combine `AND`, centroids on, `buffer_value_property` True with an expression, `simplify_tolerance` 2.0); the dock parameters built as FILTERING does (`build_filter_task_parameters(entry_with_F, task_section(features, expr, targets, is_selecting=False, …), skip_source_filter=False, …)`) and `native_filter_parameters(layer, ChoiceReading(features, expr, False), F, project_layers=pl_with_other_settings, …)` → equal `filtering`, equal `task` (all keys), equal `infos` but `is_already_subset`.
  - `test_entry_writes_nothing`: `copy.deepcopy(project_layers)` before == `project_layers` after.
  - `test_entry_refuses_an_empty_or_refused_choice`: `ChoiceReading([], "", True)` and `ChoiceReading([], "x", False, "keeps no feature")` → `ValueError`.

- [ ] **Step 2: Run to verify they fail** — same command as Task 1 Step 2. Expected: FAIL (`native_filter_parameters` not defined).
- [ ] **Step 3: Implement `native_filter_parameters`.**
- [ ] **Step 4: Run** `python3 -m pytest tests/unit/adapters/native_filter -q -o addopts= -p no:cacheprovider`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "feat(filter): the parameters of a native filter from a choice and settings, without the dock"`

### Task 4: Launch without the dock, and its completion

**Files:**
- Modify: `filter_mate_app.py` (new `run_native_filter`, `_native_filter_succeeded`, `_native_filter_terminated`; `_get_edit_mode_layers_for_filter` delegates to a new `_edit_mode_layers(source_layer, target_ids)`)
- Modify: `adapters/filter_result_handler.py` (new `handle_entry_completion`; docstring of `handle_task_completion` names its dock-only parts)
- Test: `tests/unit/test_app_native_filter_entry.py` (ast extraction and fakes as `tests/unit/test_app_filter_task_terminated.py`), `tests/unit/adapters/test_filter_result_entry_completion.py`

**Interfaces:**
- Consumes: the dict of `native_filter_parameters` (Task 3).
- Produces:
  - `FilterMateApp.run_native_filter(self, task_parameters: dict, on_finished: Optional[Callable[[Dict[str, Any]], None]] = None) -> bool` — False (with the same message bar warning as FILTERING) when unloading, layers being removed, `_api_operation_running()`, `server_filter_pending()`, the source not in the project, or the edit-mode dialog canceled; else creates `FilterEngineTask(self.tasks_descriptions['filter'], 'filter', task_parameters, backend_registry=…)` under `self.appTasks['native_filter']`, `update_project_context(targets)`, `setDependentLayers([source])`, `_cancel_conflicting_tasks()`, `_freeze_canvas_for_task('native_filter')` and its unfreeze on both ends, `addTask`; True.
  - `on_finished` receives `{"status": "completed" | "failed" | "canceled" | "ignored", "source_layer_id": str, "feature_count": Optional[int], "refused": list, "task_parameters": dict}`.
  - `FilterResultHandler.handle_entry_completion(self, source_layer, task_parameters) -> Optional[int]` — `_refresh_layers_and_canvas`, the feature count, `_handle_auto_zoom`, `_invalidate_expression_cache`, the perf span `task_native_filter`; never the history, the buttons, the messages, the backend indicator, `PROJECT_LAYERS` sync, the current layer or the dock's widgets. Returns the count.

- [ ] **Step 1: Write the failing tests:**
  - `test_entry_launches_behind_the_guards`: each of `_unloading`, `_removing_all_layers`, API running, server filter pending, source not in project → False and no task added; edit-mode dialog returning False → False (Review Focus 3).
  - `test_entry_launch_leaves_the_dock_alone`: a launched entry task → `addTask` called once, dependent layers `[source]`, `dockwidget._combo_protection_gen` and `_filtering_in_progress` unchanged, `_current_layer_id_before_filter` unchanged, `appTasks['filter']` untouched.
  - `test_entry_completion_calls_the_entry_handler`: completed → `handle_entry_completion` called with the task's parameters, never `handle_task_completion`; `on_finished` status `completed` with the count and `_apply_failures`.
  - `test_entry_task_canceled_or_replaced` (Review Focus 1): a canceled task, or one a newer entry launch replaced → `on_finished` status `canceled`, no handler call; a terminated task → `failed`; dock protection untouched in both.
  - `test_entry_source_removed_meanwhile` (Review Focus 2): source no longer in the project at completion → `ignored`, no message.
  - `tests/unit/adapters/test_filter_result_entry_completion.py::test_entry_completion_runs_only_the_parts_of_any_filter`: callbacks for history, buttons, dockwidget as `MagicMock` → after `handle_entry_completion`, refresh and zoom called; `push_filter_to_history`, `update_undo_redo_buttons` and every dockwidget attribute untouched (`dockwidget.method_calls == []`, except reads by `auto_zoom_to_filtered`, patched).

- [ ] **Step 2: Run to verify they fail**
  Run: `python3 -m pytest tests/unit/test_app_native_filter_entry.py tests/unit/adapters/test_filter_result_entry_completion.py -q -o addopts= -p no:cacheprovider`
  Expected: FAIL (methods not defined).
- [ ] **Step 3: Implement** the methods above; the completion check mirrors `_filter_engine_task_succeeded` with its own generation counter `self._native_filter_gen` instead of the dock's `_combo_protection_gen`.
- [ ] **Step 4: Run** the two files, then `python3 -m pytest tests/unit/test_app_filter_task_terminated.py tests/unit/test_app_api_running_check.py tests/unit/adapters/test_filter_result_handler_refused.py tests/unit/adapters/test_filter_result_zoom_source.py tests/unit/adapters/test_post_filter_window_user_pick.py -q -o addopts= -p no:cacheprovider`. Expected: all PASS.
- [ ] **Step 5: Commit** `git commit -m "feat(filter): launch a native filter without the dock, behind the guards of FILTERING"`

### Task 5: Bench of parity, and FILTERING unchanged

**Files:**
- Create: `tests/qgis_headless/check_native_entry.py` (harness of `check_bbox_predicate.py`: stores GeoPackage, SpatiaLite, PostGIS when `FM_PG` is set)

**Interfaces:**
- Consumes: `read_choice`, `native_filter_parameters` (Tasks 2–3), `FilterMateApp.run_native_filter` (Task 4).

- [ ] **Step 1: Write the check.** Per store, a polygon source with two elements and a point target: (a) FILTERING through the dock — multiple selection of one element, target checked, predicates Intersect, buffer 200 m on — then record the ids kept on the source and the target, check `PROJECT_LAYERS[source]["filtering"]["buffer_value"] == 200.0` (the reading seen at 0.0 in PR 1's bench), then Unfilter; (b) snapshot `copy.deepcopy` of every `PROJECT_LAYERS[*]["filtering"]` and `["exploring"]` and the values of the FILTERING widgets (predicates checked, buffer value and button, layers to filter, combine operators); (c) the same choice and settings through `read_choice` + `native_filter_parameters` + `run_native_filter` → same ids on source and target, `on_finished` status `completed`; snapshot unchanged; (d) settings different from the dock (Disjoint, no buffer) through the entry → the ids Disjoint gives, the dock's settings unchanged; (e) a custom expression keeping nothing → `read_choice` refusal, nothing launched.
- [ ] **Step 2: Run it on main's code to see it fail** (`run_native_filter` missing): `bash $BENCH/run.sh qgis/qgis:ltr check_native_entry.py ne_main` on a checkout of `origin/main` plus the new check. Expected: FAIL at (c).
- [ ] **Step 3: Run it on the branch,** LTR and latest: `bash $BENCH/run.sh qgis/qgis:ltr check_native_entry.py ne_ltr` and `… qgis/qgis:latest … ne_latest`. Expected: every check PASS.
- [ ] **Step 4: FILTERING unchanged:** `check_bbox_predicate.py` on LTR and latest. Expected: 79/79 PASS, as before the PR.
- [ ] **Step 5: Commit** `git commit -m "test(bench): a native filter launched without the dock filters as FILTERING and leaves it alone"`
