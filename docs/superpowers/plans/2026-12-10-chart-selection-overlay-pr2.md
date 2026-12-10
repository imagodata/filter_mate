# Charts PR 2 — widgets follow QGIS selection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stats show selected / total and charts overlay selected counts on their unchanged total bars; an external selection silently clears transient chart choices.

**Architecture:** Keep total summaries and range caches. Read bounded selected values with QGIS feature requests and project them onto the existing category/bin layout. A separate selection generation and 150 ms timer slot invalidates only selected summaries; live hosts relay overlay updates and silent choice clearing. Preserve choices written by the originating host, including duplicate notifications with the same feature IDs.

**Tech Stack:** Python 3.8 syntax, PyQGIS 3.22–4.x, Qt5/Qt6 via qgis.PyQt, pytest and real QGIS Docker docks.

**Spec:** `docs/superpowers/specs/2026-12-08-interactive-charts-design.md`, Livraison PR2, §2, §1 bis external choices, §3 bis loop guard. PR1 #845 is baseline.

## Global Constraints

- Main-thread reads only; `MAX_STAT_FEATURES = 500_000`, no service reads, no geometry, only the requested attribute; selected features still obey the current subset.
- Clicks select only; never filter, save rows or write history. PR3 owns applied choices and persistence; all current choices remain transient.
- Selection signals leave `_layer_changes`, range readings and total summary generations unchanged. Hidden hosts are not read and resume when shown.
- Categories and histogram edges always come from the total; selection never reranks categories or rebuilds histogram boundaries. NULL and “others” use the same total membership.
- Stat text is `selected / total` while QGIS has a selection, plain total otherwise. An empty visible selection has count0, even when selected IDs exist outside the subset.
- Fully scoped Qt enums, no QtCharts/web dependency; use current number formatting. Translate new visible copy in all34 .ts/.qm catalogs, AgentWidgets context.
- One QGIS Docker bench at a time across parallel sessions; inspect docker ps before every launch. No system QGIS config changes or paid model calls.
- Implement in existing owned isolated worktree on branch codex/chart-selection-overlay; main/user work/ and other sessions remain untouched. Merge validated result progressively per user instruction.
- Relevant tests and real docks must pass; known baseline core9/UI2 and full-run activity/markdown timing failures from PR1 must be reported honestly if encountered, without changing unrelated thresholds.

## Review Focus

1. Selected IDs hidden by the subset: selected stats/overlays include visible selected features only; prove with actual memory and GeoPackage layers.
2. A small selection on a layer above the total reading cap: selected reads stay bounded by selected count, never ask featureCount or read all attributes/geometries. Oversized selection shows a translated note and leaves the total usable.
3. Own selection feedback and another panel: original chart choices survive same-ID echo notifications; other hosts clear choices; a subsequent external selection clears all choices silently without rewriting QGIS selection.
4. Selected histogram boundaries: exact decimal and coincident subnormal edges match displayed total intervals, including the closed last bin; NULL/others categories keep total order.
5. Selection/data changes during a read or a layer/host disappearing: stale selected cache entries cannot be reused, signals disconnect, hidden hosts do no provider reads and project reset forgets provenance.

---

### Task 1: Selected readings projected onto the total

**Files:** create `core/modules/selection_summary.py`, `adapters/modules/selection_summary.py`; modify `adapters/agent/agent_widgets.py`; tests `tests/unit/core/modules/test_selection_summary.py`, `tests/unit/adapters/test_selection_summary.py`, existing `tests/unit/agent/test_widget_charts_reading.py`.

**Interfaces:**
- Pure `selected_counts(bars, mode, values) -> List[int]`, same length/order as bars, exact low-inclusive/high-exclusive bins except last closed, others excludes every named total category. Non-finite histogram values ignored.
- Adapter `read(row, bars=None) -> Optional[dict]`: None means no active selection/unavailable layer; otherwise `{"value": Optional[float], "counts": Optional[List[int]], "limited": bool}`. Counts apply to charts, value to stats; limited True refuses reads above cap before enumerating IDs.
- `agent_widgets._field_values(widget, selected_only=False)` and `stat_value(widget, selected_only=False)` preserve default behavior. Selected requests use setFilterFids, NoGeometry, one field (none for count), current subset and bounded iteration. Reuse public layer_statistics for matching numeric-stat semantics.

- [x] **Step 1: Add failing pure projection tests**: a,b,NULL,others total keeps order and projects b/NULL/unknown to [0,1,1,1]; histogram [-10,-9.9,-9] gives [1,1,0…1], endpoints and subnormal duplicates count exactly once; empty/no bins returns appropriate zeros/empty list.
- [x] **Step 2: Run** `pytest -q -o addopts= tests/unit/core/modules/test_selection_summary.py -p no:cacheprovider`; expected missing module FAIL.
- [x] **Step 3: Add failing adapter tests**: no selection means no request; selection request fids+single attribute+NoGeometry+limit; small selection bypasses full count; oversized selection returns limited without getFeatures/selected IDs; web service/missing field/deleted layer safe; stats count0 and mean/min/max/sum route selected_only correctly.
- [x] **Step 4: Implement interfaces, then run all three named test files** using the test venv/offscreen/no bytecode; expect PASS.
- [x] **Step 5: Commit** `feat(charts): bounded selected summaries on the total chart layout`.

### Task 2: Selection overlays and silent host choice clearing

**Files:** modify `ui/widgets/row_controls.py`, `ui/widgets/module_tab.py`, `ui/widgets/agent_widgets_strip.py`, DashboardWidgetsHost in `ui/controllers/widgets_driver.py`; create `tests/unit/ui/widgets/test_chart_selection_overlay_qt.py`; extend host Qt tests.

**Interfaces:**
- `ChartView.selected` is None or aligned counts, `set_selection(counts)` silent; `selection_rects()` returns overlay fill rectangles using total scale and layout. Paint uses these rectangles; an active selection makes totals pale and selected fills full accent. Existing picked outline remains separate.
- `RowControl.set_selection(counts=None, note="")` forwards overlay and note; chart/stat controls provide a note label. Stat value formatting stays in driver.
- `ChartView.clear_pick()` cancels an active brush and silently sets picked None; ChartControl delegates. Hosts expose `clear_picks(layer_id)` and `set_selection(row_id, counts=None, note="")`, forwarding only to current live controls. Never emit changed/picked_changed when silently clearing.

- [x] **Step 1: Add failing real Qt tests**: total rows/order/geometry unchanged with overlay [1,0,…]; selected rect widths/heights scale to total; old no-overlay rendering restored by None; picked outline survives overlay refresh; silent clearing emits neither signal, cancels brush and leaves rows unchanged; ModuleTab and strip relay updates to rebuilt controls only.
- [x] **Step 2: Run new Qt/host tests**, expect missing APIs FAIL.
- [x] **Step 3: Implement controls/hosts**, keeping range/value behavior intact and no row storage.
- [x] **Step 4: Run new tests plus existing chart click/host tests and widgets regression**, expect PASS; translation catalog test intentionally completed in Task4.
- [x] **Step 5: Commit** `feat(charts): draw selected shares and clear exploratory choices silently`.

### Task 3: The driver follows selection without refreshing totals

**Files:** modify `ui/controllers/widgets_driver.py`; create `tests/unit/ui/controllers/test_widgets_driver_selection.py`; retain PR1 pick tests and existing summary-cache tests.

**Interfaces:**
- One selectionChanged subscription per layer, separate `_on_selection_changed(layer_id)`; a 150 ms selection refresh schedules selected summaries without touching total/range generations.
- `_selection_summaries` caches small read results shared across hosts by layer/kind/field/aggregate/mode/subset/data-generation/selection-generation and total chart layout. No cache of selected feature values. None/unavailable is retried.
- `_picks_changed` marks the originating host around selection writes, retaining the actual selected-ID set for echo comparison. Same-ID echoes preserve the originating host; a genuinely different external selection silently clears all host choices on that layer. Another host is external to the origin and clears. Handle a nested selection during the write by distinguishing the first result from a later different result.
- Refresh stats writes selected / total or total alone and sends chart selected counts/note. Hidden hosts skipped. Lifecycle teardown/reset/layer removal clears selection caches/provenance and disconnects selection signal.

- [ ] **Step 1: Add failing tests**: one signal subscription across two hosts; external signal clears choices without select/apply/save; own click and same-ID echo preserve origin and clear another host; external new IDs clear all; nested different selection is not mistaken for own echo; no selection resets plain total/overlay; selected reads cached across hosts, selection change rereads only selected, data change rereads both, mid-read signal invalidates result, virtual fields not cached; hidden host not read and teardown/layer deletion safe.
- [ ] **Step 2: Run** new driver tests; expected missing APIs/behavior FAIL.
- [ ] **Step 3: Implement selection slot/cache/provenance** with existing total cache intact and compatibility for optional host methods.
- [ ] **Step 4: Run** all widgets_driver tests and new adapter/core/Qt tests; expect PASS and no filter/save/history side effects.
- [ ] **Step 5: Commit** `feat(charts): follow QGIS selections across visible widget hosts`.

### Task 4: Real QGIS, translations, verification and merge

**Files:** extend `tests/qgis_headless/run_gui_smoke.py` with `CHART_SELECTION_STEPS` / `FM_ONLY=chart_selection`; all34 i18n catalogs; this plan checkboxes.

- [ ] **Step 1: Add real dock checks**: module with category/histogram/count/sum; QTest click produces overlays/stat selected/total and retains picks; QGIS selectByIds changes overlay, clears picks, leaves selection unchanged; second panel on same layer also follows; clearing selection restores plain totals. Subset hides one selected ID (memory + GPKG), exact decimal histogram projection, oversized read guard in unit tests. Verify unchanged subset, saved rows and disabled Undo; restore previous modules/subset/selection/open sections. EXPLORING selection mode must not erase the graph’s own choice on echo.
- [ ] **Step 2: Run the new bench on archived PR1 main plus new smoke**, expect missing overlay APIs FAIL; then branch LTR followed by latest, one QGIS bench at a time; expected all chart_selection lines PASS and no Python/critical errors.
- [ ] **Step 3: Translate** `Selection is too large to display.` and any necessary unavailable-note copy with messages.json/i18n_add_message.py and Docker i18n_release.sh. All34 catalogs required. Run i18n runtime/pro sources tests, expect PASS.
- [ ] **Step 4: Verify** relevant complete unit suites separately (ui/widgets+driver, core/modules, agent, adapters/API as impacted); compare any old failures to baseline. Global flake8 0 plus strict archive prepare_plugin_zip.sh/publish_qgis.py --validate-only must PASS, packaged bytes identical. Reuse unchanged broad PR1 suite evidence rather than repeating unrelated19min UI without a new concern.
- [ ] **Step 5: Commit** `test(charts): real selection overlays in QGIS Qt5 and Qt6; i18n`.

After all tasks: one fresh whole-branch review on the most capable available model as executing-plans requires. Fix Important/Critical in one RED→GREEN pass; report Minor rather than silently bundling. Sync parallel main changes, recompile merged catalogs if needed, validate affected integration, create/update PR and merge exact validated head once checks succeed. User already authorizes progressive merges; no new execution/merge approval is required for this continuation of the approved design.
