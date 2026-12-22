# Menu « + » et « Explorer » — plan (PR 1 de la création simplifiée)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** les deux « + » ouvrent un menu d'intentions sur la couche active ; « Explorer » crée en un clic un panneau
« Choisir » (ou rouvre celui de la couche) ; « Ajouter “Choisir” de “couche” à “panneau” » l'ajoute au panneau ouvert.

**Architecture:** les règles pures (champ affiché, panneau d'exploration d'une couche, titre unique, widget à créer)
dans `core/modules/creation.py` ; le menu et ses actions dans un contrôleur `ui/controllers/create_menu.py`, branché
sur le « + » du rail et celui de la rangée d'onglets ; la création passe par `ModulesController.create` et
`save_widget`, comme aujourd'hui.

**Tech Stack:** Python 3.10+, PyQt5/PyQt6 (`qgis.PyQt`), PyQGIS 3.22 à 4.x.

**Spec:** `docs/superpowers/specs/2026-12-22-creation-simplifiee-panneaux-design.md` (« Le menu de « + » »,
« Explorer « couche » », « Ajouter « Choisir »… », « Chaînes », « Découpage » point 1).

## Global Constraints

- Pas de changement du format des projets : `ModulesController.create(title, place, widget, mate)` et `save_widget`.
- Les deux « + » gardent leurs états grisés (projet en lecture seule, `MAX_MODULES` = 100, filtrage en cours) :
  `modules_controller.py:821`, `:2332`, `:2397`.
- Couche active : `getattr(dock, "current_layer", None)` (celle d'EXPLORING).
- Titres : `model.MAX_TITLE` = 24 ; un titre pris devient « X 2 », « X 3 »… (tronqué pour tenir dans 24).
- Chaînes nouvelles dans les 34 catalogues (skill i18n-pipeline), contexte « Modules » ; réutiliser une chaîne
  existante qui dit la même chose.
- Merge au fil de l'eau sur `imagodata/filter_mate-private` ; archive validée avant fusion.

## Review Focus

1. Pas de couche active, ou une couche raster / nuage / service web : les entrées de couche sont grisées avec leur
   infobulle, le reste du menu marche.
2. La couche active n'a ni champ texte ni clé stable : « Explorer » crée quand même un « Choisir » utilisable (sur la
   clé, ou les valeurs de son champ).
3. Un panneau d'exploration dont la couche a été retirée puis rajoutée (autre id, même nom) : retrouvé par `layer_of`.
4. Le menu ouvert depuis le « + » de la rangée quand le rail est caché : il s'ouvre sous le bouton cliqué.
5. Un clic pendant un filtrage ou sur un projet en lecture seule : rien n'est créé, comme aujourd'hui.

---

### Task 1: les règles de création (pur)

**Files:**
- Create: `core/modules/creation.py`
- Test: `tests/unit/core/modules/test_creation.py`

**Interfaces:**
- Produces:
  - `shown_field(exploring: dict, fields: Sequence[str], label: str, texts: Sequence[str], key: str) -> str` : le champ
    d'un « Choisir » neuf. `exploring["single_selection_expression"]` s'il nomme un champ de `fields` (nu ou entre
    guillemets doubles) ; sinon `label` (champ de libellé du profil) ; sinon le premier de `texts` ; sinon `key`.
  - `exploration_panel(modules: list, layer_id: str, same_layer: Callable[[dict], bool]) -> Optional[str]` : l'id du
    premier panneau, dans l'ordre de `modules`, qui porte une ligne `kind == "pick"` dont `same_layer(row)` est vrai.
  - `unique_title(modules: list, title: str) -> str` : `title` tronqué à `MAX_TITLE` ; s'il est pris (comparaison
    sans casse ni espaces de bord), « title 2 », « title 3 »… le titre raccourci pour que le suffixe tienne.
  - `explore_widget(layer_id: str, field: str, key: str) -> dict` : `dict(kind="pick", layer=layer_id, field=field,
    key=key or field, mode="single_selection")`.

- [ ] **Step 1: tests qui échouent**
  - `test_the_field_exploring_shows_is_the_field_of_the_list` : `shown_field({"single_selection_expression":
    '"nom"'}, ["id", "nom"], "type", ["nom", "type"], "id") == "nom"` ; une expression (`"nom" || ' ' || "id"`) n'est
    pas un champ → `"type"` (le libellé).
  - `test_without_a_label_the_first_text_then_the_key` : `shown_field({}, ["id", "a"], "", ["a"], "id") == "a"` ;
    `shown_field({}, ["id"], "", [], "id") == "id"`.
  - `test_the_exploration_panel_is_the_first_with_a_choice_on_the_layer` : trois panneaux (m1 : une plage sur L ;
    m2 : un pick sur L ; m3 : un pick sur L) → `"m2"` ; aucun → `None`.
  - `test_a_title_taken_is_numbered` : titres existants « Aménités », « Aménités 2 » → `unique_title(..., "aménités")
    == "aménités 3"` ; un titre de 24 caractères pris → 22 caractères + « 2 » d'un espace, longueur ≤ 24.
  - `test_the_widget_of_explore_is_a_list_of_one` : `explore_widget("L", "nom", "")["key"] == "nom"`, mode « Une ».
- [ ] **Step 2:** `python3 -m pytest -q -p no:cacheprovider tests/unit/core/modules/test_creation.py` → FAIL (module
  absent).
- [ ] **Step 3:** implémenter `core/modules/creation.py` (pur, pas d'import Qt/QGIS ; `MAX_TITLE` de `model`).
- [ ] **Step 4:** même commande → PASS.
- [ ] **Step 5:** commit `feat(panels): the rules of a panel made from the menu of +`.

### Task 2: le menu et ses actions

**Files:**
- Create: `ui/controllers/create_menu.py`
- Modify: `ui/controllers/modules_controller.py:124-127` (le rail ouvre le menu), `ui/widgets/duo_tabs.py:260-269`
  (`set_creator(button, open_at=None)` : le « + » de la rangée ouvre le menu sous lui-même), `ui/layout/duo_view.py:118`
- Test: `tests/unit/ui/controllers/test_create_menu_qt.py` (couche et contrôleur factices, QMenu inspecté sans
  `exec`)

**Interfaces:**
- Consumes: Task 1 (`shown_field`, `exploration_panel`, `unique_title`, `explore_widget`).
- Produces:
  - `CreateMenu(panels: ModulesController)` ; `CreateMenu.build(menu: QMenu) -> None` (remplit) ;
    `CreateMenu.popup(anchor: QWidget) -> None` (sous le bouton) ; `CreateMenu.explore() -> Optional[str]` (id du
    panneau créé ou rouvert) ; `CreateMenu.add_choose(module_id: str) -> Optional[str]` (id de la ligne).
  - objectNames des actions : `action_create_explore`, `action_create_add_choose`, `action_create_proposed`,
    `action_create_empty`, `action_create_agent`.

- [ ] **Step 1: tests qui échouent**
  - `test_the_menu_says_the_active_layer` : entrées dans l'ordre « Explore “Aménités” », (pas d'« Add » sans panneau
    ouvert), séparateur, « Panels proposed for the project… », « Empty panel… », « Ask the agent ».
  - `test_without_a_vector_layer_its_entries_are_off` : couche None, puis raster → `action_create_explore` grisée,
    infobulle « Choose a vector layer in QGIS » ; couche de service web → grisée, infobulle « The panels do not read a
    layer of a web service: make a local copy of it first. » ; les trois dernières entrées actives.
  - `test_explore_makes_a_panel_above_filtering_with_a_list_of_one` : `explore()` → `create` appelé avec le titre de
    la couche (unique), `place="top"`, `mate=duos.FILTERING` quand FILTERING est là (sinon `place="top"`, `mate=""`),
    `widget=explore_widget(...)` ; `by_user=True`.
  - `test_explore_opens_the_panel_the_layer_has` : un panneau avec un pick sur la couche → rien de créé,
    `open_section(section_key(id), by_user=True)`, statut « “Aménités” is already there ».
  - `test_add_choose_of_the_layer_to_the_open_panel` : panneau actif `m3` (`panels.active_id()`) sans pick sur la
    couche → entrée « Add “Choose” of “Aménités” to “Zones” » ; `add_choose("m3")` → `save_widget("m3",
    explore_widget(...))` ; un panneau actif qui a déjà un pick sur la couche → pas d'entrée.
  - `test_proposed_empty_and_agent_are_the_paths_of_before` : « Panels proposed… » → `panels.ready.toggle()` (ou
    `edit_module()` s'il rend False), « Empty panel… » → `edit_module()`, « Ask the agent » → `ready._to_agent()`
    (même effet que le bouton de la page).
  - `test_the_plus_of_the_row_opens_the_menu_under_itself` (`duo_tabs`) : `set_creator(button, open_at=f)` → un clic
    sur le « + » de la rangée appelle `f(le_bouton_de_la_rangée)`, pas `button.click()` ; sans `open_at`, comme avant.
- [ ] **Step 2:** `python3 -m pytest -q -p no:cacheprovider tests/unit/ui/controllers/test_create_menu_qt.py
  tests/unit/ui/widgets/test_duo_tabs*.py` → FAIL.
- [ ] **Step 3:** implémenter :
  - le champ : `panels._exploring_of(layer.id())`, les noms des champs, le libellé du profil
    (`core/modules/profile._label` sur la lecture que fait déjà `ready_duos` pour une couche, ou `layer.displayField()`
    quand c'est un champ texte), les champs texte ; la clé : `stable_key_for_layer(layer, scan=compte connu ≤ 20 000)`
    (`adapters/qgis/source_capability_probe.py:157`), son nom si `is_field`, sinon "" ;
  - la couche du panneau existant : `exploration_panel(modules, layer.id(), lambda row: layer_of(row) is layer)` ;
  - service web : `classify_layer(layer).is_remote_service` (comme `widgets_driver.is_web_service`) ;
  - rail : `create_button.clicked` → `self.create_menu.popup(self.create_button)` ; `add_panels()` reste (la page des
    duos) et sert l'entrée « Panels proposed… » ; `duo_view.py:118` passe `open_at=controller.create_menu.popup`.
- [ ] **Step 4:** même commande → PASS ; `test_module_tab_qt.py`, `test_widgets_driver*.py`, tests de `duo_tabs`
  et des contrôleurs passent, PyQt5 et PyQt6 (`FILTERMATE_TEST_QT_BINDING=PyQt6` dans `qgis/qgis:latest`).
- [ ] **Step 5:** chaînes dans les 34 catalogues (skill i18n-pipeline) ; commit `feat(panels): + opens a menu of what
  to do with the active layer`.

### Task 3: banc QGIS et notes

**Files:**
- Create: `tests/qgis_headless/check_create_menu.py` (harnais de `check_pick_search.py`)
- Modify: `CHANGELOG.md`, la conception (« fait (#…) » au point 1 du découpage)

- [ ] **Step 1: le banc** — un GeoPackage « Aménités » (40 points, `id`, `nom`, `type`) et « Zones » (4 polygones),
  « Aménités » courante dans EXPLORING :
  1. « the menu of + says the active layer » ; 2. « explore makes a panel above FILTERING with a list of one » (pick
  sur `nom`, clé `id`, place top) ; 3. « the margin of EXPLORING stands beside it » (`modules.tab(id).actions`
  visible) ; 4. « zoom goes to the feature chosen » (choix d'une entité, `modules._margin.act(id, "zoom", False)` →
  l'emprise du canevas contient l'entité) ; 5. « select selects it » (`"pick"` → `layer.selectedFeatureIds()`) ;
  6. « explore again opens it, nothing made » (nombre de panneaux inchangé, statut) ; 7. « another layer, another
  panel » (« Zones » courante → nouveau panneau) ; 8. « add choose of Aménités to Zones » (le panneau « Zones » ouvert,
  l'entrée présente, la ligne ajoutée) ; 9. « the + of the row opens the same menu » ; 10. « no exception ».
- [ ] **Step 2:** LTR puis latest (`QTWEBENGINE_DISABLE_SANDBOX=1`), prévenir l'autre session avant et après → tous PASS.
- [ ] **Step 3:** CHANGELOG (Unreleased) : « + opens a menu: Explore “layer” makes a panel that chooses one of its
  features, with the buttons of EXPLORING beside it, or opens the one it has; “Add Choose of layer to panel” adds one
  to the panel open. The page of proposed panels, an empty panel and the agent are a line below. » ; conception
  marquée.
- [ ] **Step 4:** archive validée, revue `opus-reviewer`, PR, fusion dans une commande à part.
