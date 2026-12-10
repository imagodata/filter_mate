# Clickable charts — PR 1: a click selects Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A click on a bar of a panel chart (categories or histogram) selects the matching features in QGIS. Several charts of the same layer in one host cross their choices (AND).

**Architecture:**
- A pure module, `core/modules/chart_picks.py`, turns a chart's choice (`picked`) into a QGIS expression and crosses the choices of several charts.
- `ChartView` (QPainter, `ui/widgets/row_controls.py`) gains hit-testing, highlighting and mouse/keyboard picking. `ChartControl` holds `picked` and emits `picked_changed`.
- The two hosts (`ModuleTab`, the agent's `WidgetsStrip` via `DashboardWidgetsHost`) relay it as `picks_changed`. `WidgetsDriver` then composes the selection of that host's charts on the layer, and `adapters/modules/chart_selection.py` writes it with `selectByExpression`.
- PR 1 never filters, never writes history, never saves `picked`, and does not listen to `selectionChanged`. Those belong to PRs 2 and 3.

**Tech Stack:** Python 3.8+ syntax (archive check), PyQGIS 3.22–4.x, Qt5/Qt6 via `qgis.PyQt`, pytest (offscreen Qt), QGIS headless GUI bench (Docker `qgis/qgis:ltr`).

**Spec:** `docs/superpowers/specs/2026-12-08-interactive-charts-design.md`: § 1, § 1 bis, § 3 bis (the "others" list frozen at click time), Livraison PR 1. Approved by Simon on 2026-12-10.

## Global Constraints

- QGIS 3.22 to 4.x, Qt5 and Qt6: full enum paths (`Qt.MouseButton.LeftButton`, `Qt.KeyboardModifier.ControlModifier`, `Qt.Key.Key_Escape`, `QgsVectorLayer.SelectBehavior.SetSelection`). See the `pyqgis-qt-pitfalls` skill.
- Reads and selection run on the main thread only. Web services are refused as today: no bars, so nothing to click.
- Anti-goal: a click never **filters** the layer and never writes the history (option C, refused).
- In PR 1, `picked` lives only in the control. It is never part of the row (`changed` is not emitted for a pick), never saved, and never a condition.
- Visible strings are translated in the 34 catalogs, context `AgentWidgets` (the `_tr` of `row_controls.py`), through the `i18n-pipeline` skill.
- The selection is written with a **QGIS** expression: fields via `QgsExpression.quotedColumnRef`, strings via `QgsExpression.quotedValue`, numbers via `repr(float(x))`, so the bin edges round-trip exactly.
- Tests: `QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 /home/simon/.cache/filter_mate/test-venv/bin/python -m pytest <paths> -o addopts= -p no:cacheprovider -q`. Run `tests/unit/ui`, `tests/unit/core`, `tests/api` and `tests/unit/adapters` separately. Known failures: UI `test_exploring_unticked_choice[protection after the sync]`, `test_custom_selection_variables`; core 9 (`test_handlers` TestInitializationHandler ×7, `test_source_keeps_nothing` ×2).
- `python3 -m flake8 --extend-exclude=tests,scripts,website,docs --count` must print 0. Before merging, `scripts/publish_qgis.py --validate-only` must pass on the built zip.

## Review Focus

1. **Bars refreshed while a choice exists.** A filter or an edit makes the driver call `set_bars` again. The choice must survive: categories are matched **by value** (not by row index), and histogram bounds are kept as numbers. Only the highlight follows the new bars. Test in Task 2.
2. **Awkward category values.** NULL (`None`), a string with a quote (`O'Brien`), `True`, `3`, `2.5`. Each must give a valid expression that selects exactly those features. Test in Task 1.
3. **Degenerate charts.** No bars ("—"): a click does nothing. A single-bin histogram (`low == high`): a click selects `"f" >= low AND "f" <= low`. Test in Tasks 1 and 2.
4. **Host redrawn.** When a host rebuilds a chart control (`set_widgets`), its choice is gone. The next composition must ignore it, with no stale choice kept in the driver. Test in Task 3.
5. **Layer gone or invalid.** When `widget_layer(row)` is None while a choice exists: no exception, nothing selected. Test in Task 3.

---

### Task 1: Expressions of a choice, and crossed choices

**Files:**
- Create: `core/modules/chart_picks.py`
- Test: `tests/unit/core/modules/test_chart_picks.py`

**Interfaces:**
- Produces:
  - **A choice (`picked`).** Plain JSON, or `None` for no choice. Its form depends on the mode:
    - categories: `{"values": [v, ...], "others": bool, "named": [v, ...]}`. `values` holds the chosen named values (`None` = NULL). `others` is True when the "others" bar is chosen. `named` holds the values of the named bars at click time (spec § 3 bis), which the "others" bar needs.
    - histogram: `{"low": float, "high": float, "last": bool}`. `last` makes the upper bound inclusive (the last bin is closed on the right).
  - `pick_expression(field: str, picked: Optional[dict], quote_field: Callable[[str], str], quote_value: Callable[[Any], str]) -> str`: `""` when `picked` is None or empty.
  - `selection_expression(charts: Sequence[Tuple[str, Optional[dict]]], quote_field, quote_value) -> str`: `charts` is a list of `(field, picked)`. The result is the AND of the non-empty pick expressions, each wrapped in parentheses, or `""` when none is set.

- [x] **Step 1: Write the failing tests**

```python
QF = lambda name: '"' + name.replace('"', '""') + '"'
QV = lambda value: "'" + str(value).replace("'", "''") + "'"

def test_categories_values_and_null():
    picked = {"values": ["école", None], "others": False, "named": ["école", "collège", None]}
    assert pick_expression("type", picked, QF, QV) == "(\"type\" IN ('école') OR \"type\" IS NULL)"

def test_awkward_values_are_quoted():
    picked = {"values": ["O'Brien", True, 3, 2.5], "others": False, "named": []}
    assert pick_expression("v", picked, QF, QV) == "\"v\" IN ('O''Brien', 'True', '3', '2.5')"

def test_others_without_null_bar_takes_null():
    picked = {"values": [], "others": True, "named": ["a", "b"]}
    assert pick_expression("f", picked, QF, QV) == "(NOT (\"f\" IN ('a', 'b')) OR \"f\" IS NULL)"

def test_others_with_null_bar_leaves_null():
    picked = {"values": [], "others": True, "named": ["a", None]}
    assert pick_expression("f", picked, QF, QV) == "(NOT (\"f\" IN ('a')) AND \"f\" IS NOT NULL)"

def test_others_and_a_named_value():
    picked = {"values": ["a"], "others": True, "named": ["a", "b"]}
    assert pick_expression("f", picked, QF, QV) == \
        "(\"f\" IN ('a') OR (NOT (\"f\" IN ('a', 'b')) OR \"f\" IS NULL))"

def test_histogram_bin_and_last_bin():
    assert pick_expression("n", {"low": 0.1, "high": 0.30000000000000004, "last": False}, QF, QV) == \
        "\"n\" >= 0.1 AND \"n\" < 0.30000000000000004"
    assert pick_expression("n", {"low": 5.0, "high": 5.0, "last": True}, QF, QV) == "\"n\" >= 5.0 AND \"n\" <= 5.0"

def test_no_choice_is_empty():
    assert pick_expression("f", None, QF, QV) == ""
    assert pick_expression("f", {"values": [], "others": False, "named": ["a"]}, QF, QV) == ""

def test_two_charts_cross():
    charts = [("type", {"values": ["école"], "others": False, "named": ["école"]}),
              ("commune", {"values": ["Lyon"], "others": False, "named": ["Lyon"]}),
              ("pop", None)]
    assert selection_expression(charts, QF, QV) == "(\"type\" IN ('école')) AND (\"commune\" IN ('Lyon'))"
    assert selection_expression([("pop", None)], QF, QV) == ""
```

`QV` in the tests stringifies to show the quoting. The adapter passes `QgsExpression.quotedValue`, which writes numbers and booleans unquoted.

- [x] **Step 2: Run them, expect ImportError / FAIL**

Run: `... -m pytest tests/unit/core/modules/test_chart_picks.py -o addopts= -p no:cacheprovider -q`

- [x] **Step 3: Implement `pick_expression` and `selection_expression` in `core/modules/chart_picks.py`.** The module is QGIS-free (core). Histogram numbers are written with `repr(float(x))`. Category values go through `quote_value`. A single part is not wrapped in parentheses; an OR of several parts is.

- [x] **Step 4: Run, expect PASS**

- [x] **Step 5: Commit** `feat(charts): the expression of a chart's choice, and choices of a layer crossed (PR 1)`

---

### Task 2: A chart you can click

**Files:**
- Modify: `ui/widgets/row_controls.py`: `ChartView` (geometry, hit-test, highlight, mouse/keyboard) and `ChartControl` (`picked`, `picked_changed`).
- Test: `tests/unit/ui/widgets/test_chart_clicks_qt.py`

**Interfaces:**
- Consumes: the choice dicts of Task 1.
- Produces:
  - `ChartView.bar_rects() -> List[QRectF]`: the rectangle of each bar as drawn. A categories bar covers its whole row (label + bar + count), so a click on the label counts. Both `paintEvent` and the hit-test use it.
  - `ChartView.bar_at(pos: QPointF) -> Optional[int]`
  - `ChartView.picked: Optional[dict]`
  - `ChartView.picked_changed = pyqtSignal(object)`: emitted with the new choice or None, at once, on every user change.
  - `ChartView.set_picked(picked: Optional[dict]) -> None`: draws it and does not emit.
  - `ChartControl.picked` (property → `self.chart.picked`) and `ChartControl.picked_changed`, relayed from the view. `ChartControl` never emits `changed` for a pick.

**Behaviour (spec § 1):**
- **Click** on a bar:
  - categories: the choice becomes that value only, `named` = the named bar values;
  - histogram: that bin, `last` = it is the last bin.
  - A click on the only chosen value clears the choice.
- **Ctrl+click** (categories): adds or removes the value; the "others" bar toggles `others`. On a histogram it acts as a click.
- **Press, drag, release** across histogram bins: the interval from the lowest `low` to the highest `high` of the bins touched, with `last` if the last bin was touched. A release outside the widget clamps to the first or last bin.
- **Click on empty space**, or **Escape** while the chart has focus: clears the choice. The view sets `Qt.FocusPolicy.ClickFocus`.
- **Highlight:**
  - categories: a chosen bar is drawn in `accent` with a 1 px outline, and the others in `accent` at alpha 90 while a choice exists. A chosen value is matched **by value** against the current bars, with "others" matched by `others`.
  - histogram: the bins inside `[low, high]` are full, the others pale.
- **Tooltip** on the view: `_tr("Click: select on the map · Ctrl+click: add or remove · Esc: clear")` (categories), `_tr("Click or drag: select on the map · Esc: clear")` (histogram).
- No bars: clicks are ignored.

- [x] **Step 1: Write the failing tests** (real `QApplication`, offscreen; `QTest.mouseClick` / `mousePress` / `mouseMove` / `mouseRelease`, `QTest.keyClick`):
  - `test_a_click_picks_a_category_and_says_so`: the bars are a, b, and others. A click at the centre of `bar_rects()[1]` gives `picked == {"values": ["b"], "others": False, "named": ["a", "b"]}`, and one `picked_changed` is emitted.
  - `test_ctrl_click_adds_then_removes`: a, then Ctrl+b, then Ctrl+others gives values `["a", "b"]` and others True. Then Ctrl+a gives `["b"]`.
  - `test_clicking_the_only_choice_clears_it`, and `test_escape_and_empty_space_clear`: both give `picked is None`, each with one emission.
  - `test_histogram_click_and_brush`: 10 bins over 0..10. A click on bin 2 gives `{"low": 2.0, "high": 3.0, "last": False}`. Pressing on bin 7 and releasing at x = width + 50 gives `{"low": 7.0, "high": 10.0, "last": True}`.
  - `test_single_bin_histogram`: the bars are `[{"low": 5.0, "high": 5.0, "count": 3}]`. A click gives `{"low": 5.0, "high": 5.0, "last": True}`.
  - `test_no_bars_no_pick`: a click with `set_bars([])` gives `picked is None` and no emission.
  - `test_new_bars_keep_the_choice_by_value` (Review Focus 1): pick b, then `set_bars` with the order b, c, a. `picked` is unchanged, and the bar drawn highlighted is the one whose value is b. Check it through a helper `ChartView.highlighted() -> List[int]` that both the paint and the test use.
  - `test_the_control_relays_and_never_changes_the_row`: `ChartControl.picked_changed` fires and `changed` does not, after `APPLY_DELAY_MS` plus 100 ms.

- [x] **Step 2: Run, expect FAIL**

- [x] **Step 3: Implement in `row_controls.py`.** Refactor the geometry out of `paintEvent` into `bar_rects()` without changing the drawing when there is no choice. Use `QPointF` positions from `event.position()` when it exists (Qt6), else `event.pos()`.

- [x] **Step 4: Run, expect PASS.** Also run `tests/unit/ui/widgets` and `tests/unit/ui/controllers/test_widgets_driver*.py`: no regression in the drawing tests.

- [x] **Step 5: Commit** `feat(charts): a bar, a part of the others or a histogram interval picked by the mouse (PR 1)`

---

### Task 3: The host crosses its charts and selects

**Files:**
- Create: `adapters/modules/chart_selection.py`
- Modify:
  - `ui/widgets/module_tab.py`: signal `picks_changed = pyqtSignal(str)` (row id) and `picks() -> Dict[str, dict]`;
  - `ui/widgets/agent_widgets_strip.py`: `WidgetCard`/`WidgetsStrip` relay the same signal and `picks()`;
  - `ui/controllers/widgets_driver.py`: `DashboardWidgetsHost.picks_changed` / `picks()` pass through; the driver connects `picks_changed` of **every** host that has it, in `add_host`, and disconnects in `remove_host`.
- Test:
  - `tests/unit/adapters/test_chart_selection.py`
  - `tests/unit/ui/controllers/test_widgets_driver_picks.py`

**Interfaces:**
- Consumes: `selection_expression` (Task 1); `ChartControl.picked` / `picked_changed` (Task 2).
- Produces:
  - `chart_selection.select(layer, expression: str) -> bool`:
    - `""` → `layer.removeSelection()`;
    - otherwise → `layer.selectByExpression(expression, QgsVectorLayer.SelectBehavior.SetSelection)`.
    - Returns False, without raising, when the layer is None or invalid, or the expression has a parser error. It logs at debug level.
    - It also exposes `quote_field = QgsExpression.quotedColumnRef` and `quote_value = QgsExpression.quotedValue`.
  - `host.picks() -> Dict[str, dict]`: the choice of each chart control **currently built** that has one, read from the controls. The driver keeps no copy (Review Focus 4).
  - `WidgetsDriver._picks_changed(host_id: str, row_id: str) -> None`:
    1. Finds that row's `layer_id` in `host.widgets()`.
    2. Collects `(row["field"], picks[row_id])` for every chart row of the host with the same `layer_id`.
    3. Calls `chart_selection.select(widget_layer(row), selection_expression(...))`.
    4. Does nothing when the row or its layer is missing (Review Focus 5).

- [x] **Step 1: Write the failing tests.**
  - Adapter, with a fake layer object that records calls:
    - `test_select_sets_or_clears`;
    - `test_a_parser_error_selects_nothing` (expression `"f" IN (`);
    - `test_no_layer_is_false`.
  - Driver, with a fake host whose `widgets()` holds rows c1 (chart, layer L, field type), c2 (chart, layer L, field commune) and c3 (chart, layer M), and whose `picks()` is a dict the test sets; `chart_selection.select` is monkeypatched:
    - `test_two_charts_of_a_layer_cross`: picks c1 école and c2 Lyon, then emit for c2. `select` is called once, with layer L and `("type" IN ('école')) AND ("commune" IN ('Lyon'))` (with `quote_value` patched to the test's `QV`).
    - `test_another_layer_is_left_alone`: c3 has a choice. Emitting for c1 does not put c3 in the expression.
    - `test_a_rebuilt_control_has_no_choice` (Review Focus 4): after `picks()` drops c1, emitting for c2 gives only the commune part.
    - `test_last_choice_cleared_clears_the_selection`: `select(L, "")`.
    - `test_layer_gone` (Review Focus 5): `widget_layer` returns None, so `select` is called with None and returns False, and nothing raises.
  - ModuleTab, offscreen: `test_module_tab_relays_picks`. A tab with a chart row: a click on its first bar emits `picks_changed("m1.w1")`, and `picks()["m1.w1"]["values"]` is that bar's value.

- [x] **Step 2: Run, expect FAIL**

- [x] **Step 3: Implement.**
  - The hosts connect `control.picked_changed` in `_make_view` (ModuleTab) or in `WidgetCard.__init__` (strip) when the control has it.
  - The driver slot is a lambda bound to `host_id`, stored in `_host_slots` for teardown, like `changed`.

- [x] **Step 4: Run, expect PASS.** Also run the full `tests/unit/ui` and `tests/unit/adapters`.

- [x] **Step 5: Commit** `feat(charts): the charts of a layer in a panel select the features crossing their choices (PR 1)`

---

### Task 4: In a real QGIS, translated

**Files:**
- Modify: `tests/qgis_headless/run_gui_smoke.py`: steps `CHARTS_STEPS` and `FM_ONLY=charts`.
- Modify: `i18n/FilterMate_*.ts` / `.qm`: the two tooltip strings of Task 2.

**Interfaces:**
- Consumes: everything above.

**The `FM_ONLY=charts` bench:**
1. Build a panel on `zones` with a categories chart on `name` and a histogram on `fid`. Model it on `s_modules` (≈ line 9596): `model.make_module`, `kinds.get('chart').make(base, field=..., numeric=...)`, `controller.save`, then `sections.open_section`.
2. Click the bar `east_a` (`QTest.mouseClick` at the centre of `chart.bar_rects()[i]`, found by value). Check: `zones.selectedFeatureIds()` are the fids of `east_a`.
3. Ctrl+click the bar `east_b`. Check: the selection is the fids of `east_a` and `east_b`.
4. Click a histogram bin that contains only `east_b`'s fid. Check: the selection is `east_b` alone (crossed).
5. Escape on the categories chart. Check: the selection is that histogram bin alone.
6. Escape on the histogram. Check: the selection is empty.
7. Check: the subset of `zones` is unchanged throughout (`subsetString()` equals its value before), and the panel's Undo is still disabled. A click never filters, never records.
8. Leave the dock as found: remove the panel and restore the subset.

Run it in LTR and latest:

```bash
W=<worktree>; docker run --rm -m 3g -e FM_ONLY=charts -v "$W:/src:ro" qgis/qgis:ltr bash -c "python3 /src/tests/qgis_headless/make_fixtures.py /tmp/fm >/dev/null 2>&1; FM_FIXTURES=/tmp/fm timeout 900 dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --lang en --profiles-path /tmp/profiles --code /src/tests/qgis_headless/run_gui_smoke.py"
```

Expected: every `charts:` line PASS, in `ltr` and then `latest`, one at a time.

- [x] **Step 1: Write the bench steps.** Run them on `origin/main` (archive + this `run_gui_smoke.py`): they must FAIL, because there is no `bar_rects`.
- [x] **Step 2: Run them on the branch: PASS** (LTR, then latest).
- [x] **Step 3: Translate the two strings** (`i18n-pipeline`: messages.json, `i18n_add_message.py`, Docker `i18n_release.sh`). Then run `tests/unit/test_i18n_runtime_contexts.py` and `tests/unit/test_i18n_pro_sources.py`.
- [x] **Step 4: Final checks.** flake8 0; the four unit suites separately; `prepare_plugin_zip.sh` + `publish_qgis.py --validate-only`.
- [x] **Step 5: Commit** `test(charts): FM_ONLY=charts, a click selects in a real dock and never filters; i18n (PR 1)`
