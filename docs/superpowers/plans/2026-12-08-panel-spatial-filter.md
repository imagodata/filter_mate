# Panel spatial filter (PR 3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the panel's "spatial list" (`cross`) by a **spatial filter** widget that stores a choice and FILTERING's settings, and runs on FILTERING's native engine, in the order of the panel's widgets, replacing the panel's previous result.

**Architecture:** A new row kind `spatial` (pure model in `core/modules/spatial.py`), `cross` rows converted when read. A pass (`adapters/modules/panel_pass.py`) restores each touched layer to its state before the panel, then runs the active widgets in order: a field row writes its condition, a spatial filter reads its choice (`adapters/native_filter/choice.read_choice`) and launches one native task (`FilterMateApp.run_native_filter`, PR 2), tasks in series. The pass is one Undo step of the panel (`CrossOperation`, as today) and records, per layer, the state before the panel in the project.

**Tech Stack:** Python 3.10+, PyQGIS (QGIS 3.22 → 4.x, Qt5 and Qt6), pytest with the mocked QGIS of `tests/conftest.py`, headless benches in `qgis/qgis:ltr` and `qgis/qgis:latest`.

**Spec:** `docs/superpowers/specs/2026-12-07-panel-spatial-filtering-design.md` — sections 1, 2, 3, 4, 9 and « Livraison » point 3; sections 2 bis / 2 ter only for what this PR reserves (`by_layer`).

## Global Constraints

- FILTERING is never touched by a panel: not its widgets, not the dock's current layer, not `PROJECT_LAYERS[*]["filtering"]` / `["exploring"]` (anti-goal 1). The PR 2 entry already guarantees it; nothing here may write `PROJECT_LAYERS`.
- No second implementation: predicates, combine operators and buffer types come from `filtermate_core/domain/filter_options.py`; a choice is read by `read_choice`; the task parameters by `native_filter_parameters`; the history by `CrossOperation` as `adapters/modules/runner.py` does.
- Chosen keys: 200 at most (`core/modules/cross.MAX_CHOSEN`); targets: 1–50 vector layers, never the source.
- No "every feature of the source" mode: an empty choice skips the filter (spec 2). A custom expression that is empty or only a field is an empty choice; one that keeps nothing refuses the pass and says so.
- A web service layer is refused as the **source** of a spatial filter, with the reason (`REFUSED_WEB_SERVICE`); it stays possible as a target.
- At use time the widget shows its **choice** and its 🔒 summary only; every setting changes in edit mode only (decisions of 2026-12-08, #806). No visible/fixed toggle.
- `filter_source` (#806) is kept: true by default, false = the source keeps the filter it had before this step.
- Every user-facing string in the 34 catalogs (skill i18n-pipeline); `scripts/publish_qgis.py --validate-only` passes; flake8 as the CI runs it.
- Merge in groups as tasks are reviewed (merge-as-you-go), Simon's go asked before each `gh pr merge` (the auto-mode classifier refuses it otherwise).

## Review Focus

1. **Re-choosing after Filtrer** — after a pass, the list of a filter must still propose the features of its source *as they were before its own step*, not only those it kept (anti-goal 5; #806 broke it for `cross`). Test in Task 7.
2. **A layer changed by someone else since the pass** (FILTERING, another panel, the agent) — Unfilter leaves it as is and says so; Filtrer starts from its current state, which becomes its state before the panel. Tests in Task 3.
3. **A native task that fails or is cancelled midway through a pass** of three steps — every layer touched by the pass goes back to its state before the pass, no Undo step is recorded, the panel says why. Test in Task 5.
4. **The project closed or another project opened while a pass runs** — the pass stops, nothing is written into the new project, no callback touches a deleted layer. Test in Task 5.
5. **A 5.1.5 project with a `cross` row** — opens converted (same targets, centroids, predicates, buffer, display, chosen keys → multiple selection), filters the same entities, and a 5.1.5 plugin reopening the saved project keeps the `spatial` row verbatim. Tests in Task 2 and the bench of Task 9.

---

### Task 1: The `spatial` row kind

**Files:**
- Create: `core/modules/spatial.py`
- Modify: `core/modules/kinds.py` (register `spatial`, role `SPATIAL = "spatial"`), `core/modules/apply_plan.py` (`settings()` fingerprints spatial rows)
- Test: `tests/unit/core/modules/test_spatial.py`

**Interfaces:**
- Produces:
  - `MODES = ("single_selection", "multiple_selection", "custom_selection")`, `SINGLE, MULTIPLE, CUSTOM`; equal to `adapters/native_filter/choice.MODES` (a test pins it).
  - `SETTING_KEYS = ("geometric_predicates", "source_layer_combine_operator", "other_layers_combine_operator", "buffer_value", "buffer_type", "buffer_segments", "buffer_value_expression", "use_centroids_source_layer", "simplify_tolerance")` — the stored part of FILTERING's settings; `layers_to_filter`, `centroid_layers`, `use_centroids_distant_layers` and every `has_*` are derived (Task 4).
  - Row fields: `id, kind="spatial", layer_id, layer_name, title, field="", on, icon, mode, expression, key, key_numeric: bool, chosen: list, targets: [{layer_id, layer_name, centroid: bool}], settings: {SETTING_KEYS}, filter_source: bool, by_layer: dict`. `show_title`, `collapsed` stay the model's (`core/modules/model.py`).
  - `make_spatial(entry, *, mode=MULTIPLE, expression="", key="", key_numeric=True, targets=(), settings=None, filter_source=True, **_args) -> dict` (raises `WidgetError`), `clean_spatial(stored, base) -> Optional[dict]`, `summary_spatial(row, share_values) -> dict`.
- Defaults of `settings`: predicates `["Intersect"]`, both operators `""` (replace), buffer `0.0`, type `"Round"`, segments `5`, expression `""`, centroids `False`, simplify `0.0`.

- [ ] **Step 1: Write the failing tests** — `test_a_spatial_row_keeps_its_choice_targets_and_settings` (make → clean round trip equal); `test_clean_refuses` parametrized on: unknown mode, a predicate not in `filter_options.PREDICATE_LABELS`, an operator not in `("",) + COMBINE_OPERATORS`, a buffer type not in `BUFFER_TYPES`, `buffer_segments` outside 1–100, `abs(buffer_value) > core.agent.panel_options.MAX_BUFFER`, 0 or 51 targets, a target equal to the source, `filter_source` not a bool → `None`; `test_chosen_keys_are_bounded_and_unique` (250 keys with duplicates → 200 unique, order kept); `test_by_layer_is_kept_verbatim` (`{"L2": {"expression": "\"name\"", "chosen": [1]}}` survives clean; a non-dict → `{}`); `test_modes_are_those_of_the_native_choice`; `test_settings_fingerprint_ignores_display_only` (`title`, `show_title`, `collapsed`, `icon` changes keep `settings(module)`; a predicate change changes it).
- [ ] **Step 2: Run** `~/.cache/filter_mate/test-venv/bin/python -m pytest -q tests/unit/core/modules/test_spatial.py` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `core/modules/spatial.py` (pure Python, imports only `filtermate_core.domain.filter_options`, `core.agent.panel_options.MAX_BUFFER`, `.errors`, `.cross.MAX_CHOSEN/MAX_TARGETS`, with the dual import pattern of `core/modules/cross.py`), register it in `kinds.py`, and make `apply_plan.settings()` fingerprint spatial rows like `cross` ones (without `display`-only keys).
- [ ] **Step 4: Run** the same command and `tests/unit/core/modules` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(panels): the spatial filter row kind`.

### Task 2: `cross` rows read as spatial filters

**Files:**
- Modify: `core/modules/cross.py` (the `cross` kind's `clean` returns the converted row), `core/modules/kinds.py`, `adapters/modules/rows.py` (`create_row(..., kind="cross")` makes a `spatial` row: the agent's `create_widget` keeps working), `core/modules/model.py` only if `_clean_row` overwrites `kind`
- Test: `tests/unit/core/modules/test_spatial_conversion.py`, `tests/unit/adapters/modules/test_rows.py` (extend)

**Interfaces:**
- Consumes: Task 1.
- Produces: `convert_cross(stored: dict, base: dict) -> Optional[dict]` in `core/modules/spatial.py`: `mode=MULTIPLE`, `expression=display`, `key`, `chosen`, `targets` (centroid kept), `settings.geometric_predicates = predicates`, `settings.buffer_value = buffer`, operators `""`, `filter_source` kept (default True), `kind="spatial"`, same `id`, `on`, `icon`, `title`, `show_title`, `collapsed`.

- [ ] **Step 1: Write the failing tests** — `test_a_cross_row_is_read_as_a_spatial_filter` (a 5.1.5 `cross` row, through `model.clean_modules` or the reader the store uses → one `spatial` row with the values above); `test_a_converted_row_is_written_as_spatial` (`store.write_modules` output has `"kind": "spatial"`); `test_an_unknown_kind_is_still_kept_verbatim` (unchanged rule of `model.py`); `test_create_row_cross_makes_a_spatial_row` (mocked layers as the existing `test_rows.py` does).
- [ ] **Step 2: Run** them — Expected: FAIL.
- [ ] **Step 3: Implement** the conversion; keep `cross` registered only as a reader (its `make` builds a `spatial` row).
- [ ] **Step 4: Run** `tests/unit/core/modules tests/unit/adapters/modules` (separately from `tests/unit/core` as a whole: known collection clash) — Expected: PASS.
- [ ] **Step 5: Commit** `feat(panels): a spatial list of 5.1.5 opens as a spatial filter`.

### Task 3: The state before the panel

**Files:**
- Create: `core/modules/pass_state.py`
- Modify: `adapters/modules/runner.py` (`unfilter` uses it; `applied` entries keep `base`), `core/modules/model.py` (`_applied` keeps `base: str`)
- Test: `tests/unit/core/modules/test_pass_state.py`, `tests/unit/adapters/modules/test_runner_unfilter.py` (create if absent)

**Interfaces:**
- Produces:
  - `applied[layer_id] = {"print": str, "conditions": list, "spatial": bool?, "base": str}` — `base`: the subset the layer had before the panel; written in the project with the module.
  - `starting_subset(current: str, entry: Optional[Mapping]) -> Tuple[str, bool]` — `(subset to start the pass from, changed_since)`: no entry → `(current, False)`; `fingerprint(current) == entry["print"]` → `(entry["base"], False)`, or for an entry of 5.1.5 without `base`: `""` if `entry.get("spatial")` else `widgets.recomposed(current, entry["conditions"], ())`; print differs → `(current, True)`.
  - `unfilter_subset(current: str, entry: Mapping) -> Optional[str]` — the subset Unfilter writes, None when changed since (left as is, « Changed since, left as is. »).

- [ ] **Step 1: Write the failing tests** — the three branches of `starting_subset` and of `unfilter_subset`, the two legacy forms; `test_unfilter_after_reopening_puts_back_the_filter_of_before` (runner.unfilter on a module whose entry has `base='"a" = 1'` and whose layer still has the printed subset → the layer's `setSubsetString('"a" = 1')`); `test_model_keeps_the_base_of_applied` (clean round trip).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** `pass_state.py` (pure; `recomposed` from `core/agent/widgets.py`, `fingerprint` from `core/modules/cross.py`) and use `unfilter_subset` in `runner.unfilter`.
- [ ] **Step 4: Run** `tests/unit/core/modules tests/unit/adapters/modules` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(panels): a panel remembers each layer as it was before it`.

### Task 4: The steps of a pass

**Files:**
- Modify: `core/modules/apply_plan.py`
- Test: `tests/unit/core/modules/test_apply_plan.py` (extend)

**Interfaces:**
- Consumes: Tasks 1, 3.
- Produces:
  - `FieldStep(layer_id: str, condition: str)` and `SpatialStep(row: dict)` (frozen dataclasses).
  - `steps(module, quote_field, quote_value) -> Tuple[Union[FieldStep, SpatialStep], ...]` — active rows in the panel's order; a `range` / `values` row with a condition → `FieldStep`; a `spatial` row whose choice is not empty (`chosen` for single/multiple, an expression that is not only a field for custom — reuse the rule of `choice._is_display_expression`, moved to `core/modules/spatial.is_display_expression` and imported back by `choice.py`) → `SpatialStep`.
  - `filtering_settings(row: Mapping, target_ids: Sequence[str]) -> dict` in `core/modules/spatial.py` — the form `native_filter_parameters` reads: `SETTING_KEYS` values, `layers_to_filter=list(target_ids)`, `centroid_layers` = the ids whose target has `centroid`, `use_centroids_distant_layers=bool(centroid_layers)`, and the `has_*` deduced (spec 2): `has_layers_to_filter=bool(target_ids)`, `has_geometric_predicates=True` (none checked = `["Intersect"]`), `has_combine_operator=bool(source op or other op)`, `has_buffer_value=buffer_value != 0 or bool(buffer_value_expression)`, `buffer_value_property=bool(buffer_value_expression)`, `has_buffer_type=has_buffer_value`.
  - `plan()` keeps its signature for `settings()`; its `cross` branch reads `SpatialStep`s.

- [ ] **Step 1: Write the failing tests** — `test_steps_follow_the_order_of_the_widgets` (range, spatial, values → FieldStep, SpatialStep, FieldStep); `test_an_empty_choice_is_no_step` (multiple with `chosen=[]`; custom `"name"`; custom `""`); `test_an_inactive_widget_is_no_step`; `test_filtering_settings_deduce_has_keys` (buffer 0 → `has_buffer_value False`; buffer expression → `True` and `buffer_value_property True`; operators `""` → `has_combine_operator False`; centroid on one target → `centroid_layers == [that id]`).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/unit/core/modules` and `tests/unit/adapters/native_filter` (choice import) — Expected: PASS.
- [ ] **Step 5: Commit** `feat(panels): a pass is the panel's widgets in their order`.

### Task 5: The pass on the native engine

**Files:**
- Create: `adapters/modules/panel_pass.py`
- Modify: `adapters/modules/runner.py` (`apply` removed; `_record` and `_snapshot` reused, made public as `record_pass` / `snapshot`)
- Test: `tests/unit/adapters/modules/test_panel_pass.py`

**Interfaces:**
- Consumes: Tasks 3, 4; `read_choice`, `native_filter_parameters` (PR 2); a `launch(task_parameters, on_finished) -> bool` callable (in the plugin: `FilterMateApp.run_native_filter`).
- Produces: `class PanelPass` with
  - `__init__(self, module: dict, *, project, launch: Callable, environment: Callable[[], Mapping], on_done: Callable[[RunReport], None])` — `environment()` returns the keyword arguments of `native_filter_parameters` other than source, choice and settings (`project_layers, config_data, options, session_id, db_file_path, project_uuid, forced_backends`), read when each step starts.
  - `start() -> bool` (False and `on_done` not called when busy: `runner._ACTIVE` or `operations.busy_reason()`), `cancel() -> None`, `running: bool`.
  - `stages: Dict[str, str]` — row id → the subset its source had just before its step (Task 7 reads it); returned in `RunReport.stages` and kept in memory by the controller (not in the project).
- Behaviour:
  1. Touched layers = the layers of every step (field layer; spatial source and resolved targets) plus `module["applied"]`. Refuse before touching anything when one is in edit mode (message of today's `runner.apply`), when a spatial source is a web service (`REFUSED_WEB_SERVICE`, its words), or a target / source is gone (named in `report.skipped`, the step left out; a spatial step with no target left is left out).
  2. Snapshot every touched layer (`runner.snapshot`), then write `starting_subset` to each; layers changed since are reported (`report.skipped[name] = "Changed since, left as is."`) and their current subset becomes their base.
  3. Steps in order. `FieldStep`: `setSubsetString(recomposed(current, (), [condition]))`. `SpatialStep`: `read_choice(source, PROJECT_LAYERS[source]["infos"], mode, expression, chosen)`; `empty` → next step; `refusal` → fail the pass with it; else `native_filter_parameters(source, choice, filtering_settings(row, target ids), **environment())` and `launch(...)`; the next step starts from `on_finished` with status `completed`; `filter_source=False` → after completion the source gets back its subset from `stages[row id]`.
  4. Failure (launch returned False, status `failed` / `canceled` / `ignored`, an exception, `cancel()`, `project.cleared` / `readProject`): every touched layer back to its snapshot (only when the project is the same one), `report.error` set, nothing recorded.
  5. Success: `applied[layer] = {print, conditions (field conditions of that layer), spatial (layer was a source or target of a step), base}` for every layer the pass left with a subset different from its base; `runner.record_pass(...)` pushes one `CrossOperation`; `report.settings = settings(module)`.
  6. `on_done(report)` exactly once.
  7. Zoom: each native task ends with PR 2's `handle_entry_completion` (FILTERING's auto zoom), so the zoom of the
     last spatial step is the one left (spec 3); nothing to add.

- [ ] **Step 1: Write the failing tests** with a fake `launch` that records parameters and calls `on_finished` synchronously (or later through a list the test drains) and fake layers (`subsetString` / `setSubsetString` / `id` / `name` / `isEditable`): `test_steps_run_in_order_one_task_at_a_time`; `test_relaunching_starts_from_the_state_before_the_panel`; `test_a_failed_second_step_puts_every_layer_back` (Review Focus 3); `test_a_project_change_stops_the_pass_and_writes_nothing` (Review Focus 4); `test_an_empty_choice_is_skipped_and_a_choice_keeping_nothing_refuses`; `test_filter_source_off_gives_the_source_its_subset_back`; `test_a_web_service_source_is_refused_with_its_reason`; `test_one_pass_is_one_undo_step` (`CrossOperation` stack length 1, Undo through `runner.undo` restores every layer); `test_stages_hold_the_source_before_each_step`.
- [ ] **Step 2: Run** `pytest -q tests/unit/adapters/modules/test_panel_pass.py` — Expected: FAIL.
- [ ] **Step 3: Implement** `PanelPass` (Qt-free apart from the project's signals; no `QgsTask` of its own: the native tasks are the work).
- [ ] **Step 4: Run** `tests/unit/adapters/modules` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(panels): Filtrer runs the panel on FILTERING's engine, in one undoable pass`.

### Task 6: The controller runs passes

**Files:**
- Modify: `ui/controllers/modules_controller.py` (`run("filter")`, the slow-target confirmation, busy state), `adapters/agent/modules_tools.py` only if it calls `runner.apply`
- Test: `tests/unit/ui/widgets/test_panel_workflow_qt.py` or a new `tests/unit/ui/controllers/test_panel_pass_controller.py`

**Interfaces:**
- Consumes: Task 5. `launch = self._dock`'s app `run_native_filter` (find how the controller reaches `FilterMateApp`; the PR 2 bench `tests/qgis_headless/check_native_filter_entry.py` shows the call); `environment` from the app (`PROJECT_LAYERS`, `CONFIG_DATA`, `project_props["OPTIONS"]`, session / db path / project uuid, `dockwidget.forced_backends`).
- Produces: `run(module_id, "filter")` returns at once; the panel stays busy (`set_busy(True)`, actions disabled, `_feedback` set) until `on_done`, which applies the result as today's synchronous branch does (status, `applied`, `applied_settings`, messages) and keeps `report.stages` in `self._stages[module_id]`. The `QgsProxyProgressTask` of today goes (the native tasks show in QGIS's task manager); Cancel of the panel calls `PanelPass.cancel()`.
- The slow-target confirmation counts the targets of active spatial rows (`runner.SLOW_KEPT`).

- [ ] **Step 1: Write the failing tests** — `test_filter_returns_at_once_and_the_panel_is_busy_until_done` (fake launch holding `on_finished`); `test_a_second_filter_while_busy_does_nothing`; `test_done_writes_applied_and_the_stages`; `test_editing_session_still_refuses_filter` (today's rule).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/unit/ui` — Expected: PASS except the known `test_custom_selection_variables`.
- [ ] **Step 5: Commit** `feat(panels): a panel filters in the background, as FILTERING`.

### Task 7: The spatial filter at use time

**Files:**
- Create: `ui/widgets/spatial_row.py` (replaces `ui/widgets/cross_row.py`, deleted)
- Modify: `ui/widgets/row_controls.py` (register `spatial`), `ui/widgets/module_tab.py` (hand the stages to the control), `resources/styles/mockup.qss` (selectors of the removed widgets)
- Test: `tests/unit/ui/widgets/test_spatial_row_qt.py`, `tests/qgis_headless/check_modules_workflow.py` (adapt the `CrossRow` part)

**Interfaces:**
- Consumes: Tasks 1, 5 (`stages`), 6.
- Produces: `SpatialRow(row, parent=None)` with `changed(dict)`, `validity_changed(bool)`, `widget`, `applied`, `is_valid()`, `set_widget(row)`, `set_stage(subset: Optional[str])` (the source as it was before this filter's step in the last pass; None: the live layer).
- Controls, by mode (spec 4): single → `QgsFeaturePickerWidget` with the display expression; multiple → the checkable list of today's `CrossRow` (`QgsCheckableComboBoxFeaturesListPickerWidget`, 3–8 rows as #806); custom → `QgsFieldExpressionWidget` on the source, the typed expression is the choice. Under it the 🔒 summary: one line `"{targets} · {predicates} · {operator} · {buffer}"` built with the catalog's labels, elided, the full text as tooltip; « source kept » when `filter_source` is off.
- Re-choosing (Review Focus 1, anti-goal 5): the list reads a **clone of the source with the stage subset** (`layer.clone()`, `setSubsetString(stage)`, deleted when the stage or the widget goes) — never the source as the panel left it; a chosen key no longer proposed is unchecked and `changed` emitted.
- Validity: false when the source or every target is gone (the rule of #806), when the source is a web service; the reason in the row's error label.

- [ ] **Step 1: Write the failing tests** — `test_each_mode_shows_its_control`; `test_the_summary_names_targets_predicates_operator_and_buffer`; `test_after_a_pass_the_list_proposes_the_source_before_its_step` (stage `'"id" < 10'` on a clone, the live layer filtered to `'"id" IN (3)'` → the list has the 9 features); `test_a_key_no_longer_proposed_is_unchecked`; `test_no_setting_is_offered_at_use_time` (no child named `*options*`, `*configure*`).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**; delete `cross_row.py` and its references.
- [ ] **Step 4: Run** `tests/unit/ui/widgets` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(panels): the spatial filter shows its choice and what it filters`.

### Task 8: Setting a spatial filter in edit mode

**Files:**
- Modify: `ui/dialogs/module_editor.py` (`WidgetEditor`: the `spatial` kind replaces « Spatial list »), `adapters/modules/rows.py` (`create_row(kind="spatial", ...)` validates with `core.agent.panel_options.check_layer_changes` the way the agent's panel options do), `ui/controllers/modules_controller.py` (`save_widget` keeps `chosen` / `by_layer` when source and key are unchanged)
- Test: `tests/unit/ui/widgets/test_widget_edit_lock_qt.py` and `test_panel_workflow_qt.py` (extend), `tests/unit/adapters/modules/test_rows.py`

**Interfaces:**
- Consumes: Tasks 1, 4.
- Produces: `WidgetEditor.description()` for `spatial`: `kind, layer, title, show_title, mode, expression, targets, centroid_targets, settings: {SETTING_KEYS}, filter_source`. Form rows (spatial only, in this order): choice mode (the three EXPLORING words already translated in `ui/`), display / selection expression, target layers (+ representative point, the list of #806), predicates (catalog), source operator, other layers operator (`""` shown as « — »), buffer value, buffer type, segments, buffer expression, centroids of the source, simplify tolerance, « Also filter the source layer on the chosen features » (#806).
- Changing the source in the editor empties the choice, takes the display expression EXPLORING keeps for that layer (`PROJECT_LAYERS[id]["exploring"]["multiple_selection_expression"]` or the single one by mode) and removes the layer from the targets (spec 2).
- A web service source: Save disabled, the reason shown (`REFUSED_WEB_SERVICE` words).

- [ ] **Step 1: Write the failing tests** — `test_the_editor_of_a_spatial_filter_asks_its_settings_in_order`; `test_changing_the_source_empties_the_choice_and_drops_it_from_the_targets`; `test_description_round_trips_through_create_row`; `test_a_web_service_source_cannot_be_saved`; `test_save_keeps_the_choice_when_source_and_key_stay`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**; new strings through the i18n pipeline (34 catalogs, `lrelease` in Docker), `tests/unit/test_i18n_runtime_contexts.py` green.
- [ ] **Step 4: Run** `tests/unit/ui/widgets tests/unit/adapters/modules tests/unit/test_i18n_runtime_contexts.py` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(panels): a spatial filter is set in edit mode with FILTERING's settings`.

### Task 9: Benches

**Files:**
- Create: `tests/qgis_headless/check_panel_spatial_filter.py` (same harness as `check_native_filter_entry.py` of PR 2)
- Modify: `tests/qgis_headless/check_layout_editing_gui.py`, `check_modules_workflow.py`, `run_gui_smoke.py` where they drove `cross`

- [ ] **Step 1: Write the bench** — per store (GeoPackage/OGR, SpatiaLite; PostGIS by the Docker bench when it runs): (a) **parity**: the same choice and settings through FILTERING (dock) and through a panel → same ids on source and targets, FILTERING's widgets and `PROJECT_LAYERS` unchanged (snapshot before/after); (b) **cascade**: filter POP then MRO, MRO's list proposes only the MRO of the chosen POP, re-choosing after Filtrer still possible (Review Focus 1); (c) Undo, Redo, Unfilter put back every layer; (d) a FILTERING filter on a target before the panel, project saved and reopened → Unfilter puts it back; a layer changed since → left as is and said; (e) a 5.1.5 project with a `cross` panel opens converted and filters the same features (Review Focus 5); (f) a failing step (target made editable meanwhile) → every layer back (Review Focus 3).
- [ ] **Step 2: Run** on `qgis/qgis:ltr` then `qgis/qgis:latest`, one container at a time (`docker run --rm -m 3g --init`), on a frozen copy (`git archive HEAD | tar -x -C <dir>/filter_mate`). Expected: every check PASS; the GUI smoke and `check_panel_workflow` FAIL only where they fail on `origin/main` (compare with a copy of main before blaming).
- [ ] **Step 3: Validate** `bash scripts/prepare_plugin_zip.sh && python3 scripts/publish_qgis.py dist/filter_mate_v*.zip --validate-only` — Expected: « Validated … flake8 ».
- [ ] **Step 4: Commit** `test(panels): the spatial filter of a panel filters as FILTERING`.

## Order and merging

Tasks 1 and 3 are pure and change nothing a user sees: they merge as a group once reviewed. Tasks 2 and 4–9 go
together: once rows are converted (2) and `plan()` speaks in steps (4), only the pass (5) can run them, and the
use-time widget (7) and the editor (8) follow; they merge with Task 9's benches green.
