# Défiltrage intelligent — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Unfilter du dock ne vide plus en aveugle : comportement actuel quand FILTERING est ouvert et sa cible filtrée, sinon grisé / direct / bulle de choix selon les couches réellement filtrées ; l'agent demande avant de vider sur une demande vague.

**Architecture:** une décision pure (sans Qt) dans `core/services/unfilter_choice.py` ; un contrôleur Qt `ui/controllers/unfilter_menu_controller.py` qui intercepte le clic dans `launchTaskEvent`, construit la bulle (`ui/widgets/bubble_menu.py`) et défiltre la liste choisie via `adapters/public_api/operations.clear_filters` (le chemin de l'agent, tous types de couches, annulable par `CrossFilterService`). Le chemin historique (tâche unfilter) reste celui du cas « cible évidente ».

**Tech Stack:** Python 3.10+, PyQGIS, Qt5/Qt6 via `qgis.PyQt`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-smart-unfilter-design.md`

## Global Constraints

- Worktree `/home/simon/projects/filter_mate-wt/smart-unfilter`, branche `claude/smart-unfilter` ; jamais dans le checkout principal.
- `core/` reste sans Qt ni QGIS (`tests/test_filtermate_core_is_host_free.py`).
- Enums Qt scopés (`Qt.ContextMenuPolicy.CustomContextMenu`), `menu.exec(...)` (skill pyqgis-qt-pitfalls).
- Toute chaîne visible passe par `QCoreApplication.translate` puis le skill i18n-pipeline (34 catalogues).
- Filtres écrits à la main dans QGIS : listés comme les autres, aucun tri par origine.
- Libellés exacts (anglais source, traduits ensuite) : `"Last agent request ({names})"`, `"All filtered layers ({count})"`, `"Unfilter the selection"`, `"No active filter"`, `"Unfiltered: {names}"`.
- `ALL_WHEN_NONE` et la garde de protection de `clear_filters` restent inchangés.
- Avant fusion : `publish_qgis.py --validate-only` (flake8 strict), fusion dans une commande à part.

## Review Focus

1. Couche filtrée retirée du projet entre l'ouverture de la bulle et le clic → ignorée, pas d'exception ; message ne nomme que ce qui a été défiltré.
2. Opération FilterMate en cours (`busy_reason()` non vide) → rien n'est lancé, le message dit pourquoi (pas de bulle muette).
3. Dernier tour de l'agent annulé (Undo) ou dont les couches ne sont plus filtrées → l'entrée « Last agent request » n'apparaît pas.
4. Couche raster / nuage de points avec source dérivée (sans sous-chaîne) → comptée comme filtrée et défiltrée.
5. Couche protégée de l'agent (Protector) → le défiltrage depuis le dock n'est pas concerné par la protection (c'est l'utilisateur qui clique) ; ne pas appeler `_refuse_protected`.

---

### Task 1: Décision pure

**Files:**
- Create: `core/services/unfilter_choice.py`
- Test: `tests/unit/core/services/test_unfilter_choice.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class FilteredLayerRow: layer_id: str; name: str; subset: str; derived: bool`
  - `class UnfilterMode(str, Enum): LEGACY = "legacy"; NONE = "none"; DIRECT = "direct"; MENU = "menu"`
  - `def decide(filtering_open: bool, target_filtered: bool, filtered: Sequence[FilteredLayerRow], right_click: bool = False) -> UnfilterMode`
  - `def last_turn_rows(filtered: Sequence[FilteredLayerRow], last_turn_ids: Iterable[str]) -> List[FilteredLayerRow]` — rangs de `filtered` dont l'id est dans le dernier tour, dans l'ordre de `filtered`.

- [ ] **Step 1: tests**

```python
ROW = lambda i: FilteredLayerRow(f"id{i}", f"L{i}", "x=1", False)

def test_filtering_open_with_filtered_target_keeps_today():
    assert decide(True, True, [ROW(1), ROW(2)]) is UnfilterMode.LEGACY

def test_right_click_always_menu_when_something_filtered():
    assert decide(True, True, [ROW(1)], right_click=True) is UnfilterMode.MENU

def test_nothing_filtered_is_none_even_on_right_click():
    assert decide(False, False, []) is UnfilterMode.NONE
    assert decide(True, False, [], right_click=True) is UnfilterMode.NONE

def test_one_filtered_layer_goes_direct():
    assert decide(False, False, [ROW(1)]) is UnfilterMode.DIRECT
    assert decide(True, False, [ROW(1)]) is UnfilterMode.DIRECT  # FILTERING open, target not filtered

def test_several_filtered_layers_open_the_menu():
    assert decide(False, True, [ROW(1), ROW(2)]) is UnfilterMode.MENU  # FILTERING closed: target not trusted

def test_last_turn_rows_keeps_only_still_filtered_in_order():
    rows = [ROW(1), ROW(2), ROW(3)]
    assert last_turn_rows(rows, ["id3", "gone", "id1"]) == [ROW(1), ROW(3)]
```

- [ ] **Step 2:** `pytest tests/unit/core/services/test_unfilter_choice.py -v` → FAIL (module absent).
- [ ] **Step 3:** implémenter dans `core/services/unfilter_choice.py` (Python pur). Ordre de `decide` : rien de filtré → NONE ; right_click → MENU ; FILTERING ouvert et cible filtrée → LEGACY ; une seule → DIRECT ; sinon MENU.
- [ ] **Step 4:** même commande → PASS ; `pytest tests/test_filtermate_core_is_host_free.py -q` → PASS.
- [ ] **Step 5:** commit `feat(unfilter): pure decision for the unfilter button`.

### Task 2: Contrôleur du bouton et bulle

**Files:**
- Create: `ui/controllers/unfilter_menu_controller.py`
- Modify: `filter_mate_dockwidget.py:840` (installer le contrôleur juste après `install_dock_chrome(self)`, `self._unfilter_menu = UnfilterMenuController(self)`), `filter_mate_dockwidget.py:7559` (`launchTaskEvent`: en tête, `if task_name == 'unfilter' and self._unfilter_menu is not None and self._unfilter_menu.handle_click(): return`)
- Modify: `i18n/FilterMate_*.ts|.qm` via skill i18n-pipeline
- Test: `tests/unit/ui/controllers/test_unfilter_menu_controller.py`

**Interfaces:**
- Consumes: Task 1 (`decide`, `last_turn_rows`, `FilteredLayerRow`, `UnfilterMode`).
- Produces:
  - `class UnfilterMenuController(QObject)`, `__init__(self, dock)` : met `CustomContextMenu` sur `dock.pushButton_action_unfilter`, relie `customContextMenuRequested` → `show_menu`, et `QgsProject.instance().layersAdded/layersRemoved` + `subsetStringChanged` de chaque couche (via `layersAdded`) → `refresh_enabled`.
  - `handle_click(self) -> bool` — True quand il a pris le clic (NONE, DIRECT, MENU), False pour LEGACY (le chemin historique continue).
  - `show_menu(self, pos=None) -> None` — bulle forcée (`right_click=True`).
  - `refresh_enabled(self) -> None` — `setEnabled(bool(rows))`, infobulle `"No active filter"` quand vide, infobulle d'origine sinon.
  - `_rows(self) -> List[FilteredLayerRow]` — depuis `adapters.public_api.operations.filter_state()` (rangs `id`, `name`, `subset`, `derived`).
  - `_target_filtered(self) -> bool` — `dock.current_layer.subsetString()` non vide, ou un id de `dock.PROJECT_LAYERS[current.id()]["filtering"]["layers_to_filter"]` présent dans `_rows()`.
  - `_filtering_open(self) -> bool` — `dock._fm_sections.section_shown("filtering") and dock._fm_sections.is_open("filtering")` (absent → False).
  - `_last_turn_ids(self) -> List[str]` — `TurnCheckpoint.applied()[-1].changes` → `before.layer_id` ; toute exception ou pile vide → `[]`.
  - `_unfilter(self, layer_ids: Sequence[str]) -> None` — si `operations.busy_reason()` non vide : message d'avertissement avec la raison, rien d'autre ; sinon `operations.clear_filters(ids)` puis message de succès `"Unfiltered: {names}"` avec `report.done.values()` (rien si `report.done` vide : message d'info `"No active filter"`).

Bulle (dans `show_menu` / cas MENU) : `QMenu(button)`, `bubble(menu, button)`, `delete_when_closed(menu)` (importé de `ui/controllers/coverage_dock_extras.py:102`, comme `coverage_dock_extras.py:1556-1560`), `menu.exec(button.mapToGlobal(button.rect().bottomLeft()))`. Entrées : « Last agent request (L1, L3) » si `last_turn_rows` non vide → `_unfilter` de ces ids ; « All filtered layers (N) » → tous ; séparateur ; une action cochable par couche (cochée, infobulle = `subset` tronqué à 200 car. ou « derived source »), qui ne ferme pas le menu (sous-classe ou `QWidgetAction` + `QCheckBox`, au choix de l'implémenteur) ; « Unfilter the selection » → ids cochés, grisé si aucun.

- [ ] **Step 1: tests** (dock et `operations` simulés par `MagicMock`, `monkeypatch` sur `_rows`, `_last_turn_ids`, `_filtering_open`, `_target_filtered`, et sur `operations.clear_filters` / `busy_reason`)

```python
def test_legacy_case_lets_the_task_run(ctrl):          # FILTERING ouvert, cible filtrée, 2 couches
    assert ctrl.handle_click() is False

def test_single_layer_unfilters_directly(ctrl, ops):   # 1 couche, FILTERING fermé
    assert ctrl.handle_click() is True
    ops.clear_filters.assert_called_once_with(["id1"])

def test_busy_unfilters_nothing_and_says_why(ctrl, ops, bar):
    ops.busy_reason.return_value = "export running"
    ctrl._unfilter(["id1"])
    ops.clear_filters.assert_not_called()
    assert "export running" in bar.last_text

def test_nothing_filtered_disables_with_tooltip(ctrl, dock):
    ctrl.refresh_enabled()
    dock.pushButton_action_unfilter.setEnabled.assert_called_with(False)
    dock.pushButton_action_unfilter.setToolTip.assert_called_with("No active filter")

def test_menu_lists_last_turn_only_when_still_filtered(ctrl):   # entries via a _build_menu(rows) helper
    labels = [a.text() for a in ctrl._build_menu(rows=[ROW1, ROW2], last=["gone"]).actions() if a.text()]
    assert not any(l.startswith("Last agent request") for l in labels)

def test_menu_raster_derived_row_is_listed(ctrl):      # derived=True, subset=""
    ...  # une action par rang, y compris le dérivé
```

- [ ] **Step 2:** `pytest tests/unit/ui/controllers/test_unfilter_menu_controller.py -v` → FAIL.
- [ ] **Step 3:** implémenter le contrôleur et les deux points d'accroche du dock ; `_build_menu(rows, last) -> QMenu` séparé de `show_menu` pour le test.
- [ ] **Step 4:** même commande → PASS ; `pytest tests/unit/test_app_canvas_freeze.py tests/unit/ui -q` → PASS.
- [ ] **Step 5:** skill i18n-pipeline pour les 5 libellés (contexte `UnfilterMenuController`) ; `.qm` compilés.
- [ ] **Step 6:** commit `feat(unfilter): bubble menu when the unfilter target is not obvious`.

### Task 3: Unfilter visible sans FILTERING

**Files:**
- Modify: `ui/layout/dock_chrome.py:34-37` — `"filtering": ("pushButton_action_filter",)`, commentaire : Unfilter reste, il choisit ses couches lui-même sans FILTERING.
- Modify: `tests/qgis_headless/run_gui_smoke.py:799-803` — attendre `not d.pushButton_action_unfilter.isHidden()` ; ajouter un check : FILTERING off, deux couches filtrées (`setSubsetString`), `d._unfilter_menu._build_menu(...)` a 2 cases + « All filtered layers (2) ».

- [ ] **Step 1:** modifier le check du smoke (il doit échouer avant le changement de `SECTION_ACTIONS`).
- [ ] **Step 2:** skill qgis-headless-bench : lancer le smoke GUI sur `ltr` → le check FILTERING off FAIL.
- [ ] **Step 3:** changer `SECTION_ACTIONS`.
- [ ] **Step 4:** smoke GUI `ltr` puis `latest` → PASS (un seul QGIS à la fois ; lire un FAIL avec `grep -A`).
- [ ] **Step 5:** commit `feat(unfilter): keep Unfilter with FILTERING turned off`.

### Task 4: L'agent demande avant de vider

**Files:**
- Modify: `core/agent/tool_catalog.json:1069` (description de `clear_filters`)
- Test: `tests/unit/agent/test_tool_catalog_clear_filters.py` (nouveau, court)

Nouvelle description (exacte) : `"Put layers back on their source with no filter (the dock's Unfilter): reverts cross_filter, geometry_filter, point_cloud_filter and apply_favorite. For a vague request with several filtered layers, list them (filter_state) and ask which first; \"all\" or named layers: act."`

- [ ] **Step 1:** test : la description de `clear_filters` contient `"filter_state"` et `"ask which"`.
- [ ] **Step 2:** `pytest tests/unit/agent/test_tool_catalog_clear_filters.py -v` → FAIL.
- [ ] **Step 3:** changer la description.
- [ ] **Step 4:** `pytest tests/unit/agent -q` → PASS (dont `test_agent_request_weight.py`, hausse < 5 %).
- [ ] **Step 5:** skill qgis-headless-bench : `check_agent_chat` passe entier.
- [ ] **Step 6:** commit `feat(agent): ask which layers before a vague unfilter`.

### Task 5: Vérification finale et fusion

- [ ] `pytest tests/unit -q` → PASS.
- [ ] `python scripts/publish_qgis.py --validate-only` → OK.
- [ ] Push, PR, puis fusion dans une commande à part (règle « merger au fur et à mesure »).
