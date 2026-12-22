# « Filtrer par » et « Chiffres » (PR 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** le menu de « + » gagne « Filtrer “couche” par ▸ champ » et « Chiffres de “couche” ».

**Architecture:** règles pures dans `core/modules/creation.py` (le widget d'un champ, le panneau de chiffres d'une
couche) ; `ui/controllers/create_menu.py` lit le profil de la couche active au clic (`project_profile.read_project(
only={id})`, sous budget) et crée par `ModulesController.create` / `save_widget`, avec les garde-fous de la PR 1.

**Tech Stack:** Python 3.10+, PyQt5/PyQt6 (`qgis.PyQt`), PyQGIS 3.22 à 4.x.

**Spec:** `docs/superpowers/specs/2026-12-22-creation-simplifiee-panneaux-design.md` (« Filtrer « couche » par ▸
champ », « Chiffres de « couche » », découpage point 2).

## Global Constraints

- Pas de changement du format des projets : les panneaux sont ceux que `ModulesController.create` fait déjà.
- Les entrées de couche sont grisées comme « Explorer » (pas de couche vecteur, service web), avec la même infobulle.
- Rien n'est créé pendant un filtrage, un rechargement, ou quand la mise en page ne peut pas changer
  (`CreateMenu._may_create`).
- Titres uniques (`unique_title`), `MAX_TITLE` = 24.
- Chaînes dans les 34 catalogues, contexte « Modules », guillemets français avec espace insécable.

## Review Focus

1. Une couche dont le profil n'a pas pu lire les valeurs (grosse couche, PostgreSQL en `estimatedmetadata`, budget
   dépassé) : « Filtrer par » crée quand même un widget utilisable (un texte sans compte → « Choisir » sur la clé).
2. Un champ qui a déjà son widget dans le panneau d'exploration : rien d'ajouté, le panneau s'ouvre et le dit.
3. « Filtrer par » sans panneau d'exploration : « Explorer » le crée d'abord, puis le widget s'ajoute dessous ; si
   « Explorer » est refusé, rien n'est ajouté ailleurs.
4. « Chiffres » sur une couche sans catégorie ni nombre : le panneau n'a que le nombre d'entités.
5. Plus de 30 champs : les 30 premiers, puis « Other fields… » qui ouvre le formulaire du widget sur le panneau
   d'exploration.

---

### Task 1: règles pures

**Files:**
- Modify: `core/modules/creation.py`
- Test: `tests/unit/core/modules/test_creation.py`

**Interfaces:**
- Produces:
  - `field_widget(layer_id: str, field: profile.FieldProfile | None, name: str, key: str) -> dict` : le widget
    d'un champ (kwargs de `create_row`) ;
  - `figures_panel(modules: list, layer_id: str, same_layer: Callable[[dict], bool]) -> str | None` ;
  - `MOST_FIELDS = 30`.

- [ ] **Step 1: tests qui échouent**
  - `test_a_field_gets_the_widget_of_its_kind` :
    - DATE → `dict(kind="period", layer="L", field="jour")` ;
    - INTEGER ou REAL → `kind="range"` ;
    - TEXT de 4 valeurs lues (`distinct=4`, `values` non None, `capped=False`) → `kind="values"` ;
    - BOOLEAN lu → `"values"` ;
    - TEXT de 300 valeurs, ou sans compte (`distinct=None`), ou `field=None` → `dict(kind="pick", layer="L",
      field="nom", key="id", mode="single_selection")` (la clé donnée, sinon le champ).
  - `test_the_figures_panel_of_a_layer` : le premier panneau `place="bottom"` sans `pick` qui a un `stat`
    `aggregate="count"` sur la couche ; un panneau du haut, ou avec un `pick`, ne compte pas.
- [ ] **Step 2:** `python3 -m pytest -q -p no:cacheprovider tests/unit/core/modules/test_creation.py` → FAIL.
- [ ] **Step 3:** implémenter. « Peu de valeurs » = `profile._choosable(field)` (2 à `profile.MAX_VALUES`), sans
  exiger qu'il ne soit pas identifiant.
- [ ] **Step 4:** même commande → PASS. **Step 5:** commit `feat(panels): the widget of a field, the figures panel of
  a layer`.

### Task 2: le menu

**Files:**
- Modify: `ui/controllers/create_menu.py`, `i18n/*` (34 catalogues + `.qm`)
- Test: `tests/unit/ui/controllers/test_create_menu_qt.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `CreateMenu.filter_by(name: str) -> str | None` (id du panneau) ;
  - `CreateMenu.figures() -> str | None` ;
  - fonctions de module (remplacées dans les tests) `layer_profile(layer) -> profile.LayerProfile | None` et
    `figure_widgets(layer, own) -> list[dict]` ;
  - objectNames `menu_create_filter_by`, `action_create_filter_by_<champ>`, `action_create_other_fields`,
    `action_create_figures`.

- [ ] **Step 1: tests qui échouent**
  - l'ordre des entrées : « Explore “Aménités” », « Filter “Aménités” by », « Figures of “Aménités” », —, …
  - le sous-menu : les champs dans l'ordre, par leur alias ; 31 champs → 30 puis « Other fields… » ;
  - `filter_by("type")` avec un panneau d'exploration `m2` → `save_widget("m2", dict(kind="values", …))` ;
  - sans panneau → `create(...)` d'« Explorer » puis `save_widget("m9", …)` ;
  - le champ déjà là → rien d'ajouté, `open_section("module_m2", by_user=True)`, `tell("m2", "“type” is already
    there")` ;
  - « Other fields… » → `edit_widget(id_du_panneau)` ;
  - `figures()` → `create("Aménités · figures", place="bottom", by_user=True, widget=compte)` puis
    `save_widget("m9", graphique)` ; avec un panneau de chiffres → rouvert, rien de créé ;
  - les trois entrées de couche grisées comme « Explorer » ;
  - rien de créé pendant un filtrage.
- [ ] **Step 2:** FAIL. **Step 3:** implémenter :
  - `layer_profile` : `project_profile.read_project(only={layer.id()})`, sa couche ;
  - `figure_widgets` : `ready_duos._Layer(own, frozenset(), adapters ready_duos._hints(layer))`, puis
    `[_count(l)] + _chart(l)`, sans la clé `card` ;
  - le titre « {} · figures » passe par `unique_title`.
- [ ] **Step 4:** PASS, PyQt5 et PyQt6. **Step 5:** chaînes « Filter “{}” by », « Figures of “{}” »,
  « {} · figures », « Other fields… » ; commit `feat(panels): filter the active layer by a field, its figures, from
  +`.

### Task 3: banc et notes

**Files:**
- Modify: `tests/qgis_headless/check_create_menu.py`, `CHANGELOG.md`, la conception (point 2 « fait »)

- [ ] **Step 1:** étapes ajoutées au banc :
  - « filter by type adds its values to the exploration panel » ;
  - « filter by id adds a range » ;
  - « filter by nom again: already there » ;
  - « figures make a bottom panel with the count and a chart » ;
  - « figures again open it ».
- [ ] **Step 2:** LTR puis latest, en prévenant l'autre session avant et après.
- [ ] **Step 3:** CHANGELOG, conception marquée. **Step 4:** archive validée, revue `opus-reviewer`, PR, fusion
  dans une commande à part.
