# Onglets sur mesure et fabrique de widgets — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** L'auteur d'un projet QGIS crée, par l'agent, des onglets sur mesure dans le dock de FilterMate (une puce à leur nom, des lignes « bouton à icône + contrôle », leur barre Filtrer / Annuler / Rétablir / Défiltrer), enregistrés dans le `.qgz`, utilisables et supprimables sans l'agent, dont une ligne « liste d'entités qui filtre d'autres couches par intersection ou centroïde ».

**Architecture:** Les sections du dock passent de constantes à un registre vivant (`ui/layout/section_registry.py`), ce qui permet d'ajouter et de retirer une section à l'exécution. Les types de widget passent d'un `if/elif` à deux registres (sans Qt dans `core/modules/kinds.py`, Qt dans `ui/widgets/row_controls.py`). Un onglet est une description JSON (`core/modules/model.py`) écrite dans le projet (`adapters/modules/store.py`), dessinée par `ui/widgets/module_tab.py`, pilotée par `ui/controllers/modules_controller.py`, appliquée par `adapters/modules/runner.py` à travers le filtre croisé de l'API publique.

**Tech Stack:** Python 3.10+, PyQGIS, Qt5/Qt6 via `qgis.PyQt`, pytest, QGIS sans écran dans Docker.

**Spec:** `docs/superpowers/specs/2026-12-02-custom-modules-design.md` — à lire en entier avant la première tâche. Sa section « Choix du concepteur que Simon peut changer » liste ce que Simon n'a pas encore confirmé : s'il en corrige un, le plan suit le spec.

**Reprise du 2 décembre :** tâches 1–3 implémentées ; détail des vérifications et limites dans
[le suivi de reprise](2026-12-02-custom-tabs-progress.md). Les cases des bancs complets restent ouvertes.

## Global Constraints

- Un worktree et une branche par tâche, depuis `origin/main` (`claude/custom-tabs-<n>-<nom>`) ; jamais dans le checkout principal, que d'autres sessions partagent.
- Chaque tâche vérifiée se fusionne à part, sans redemander (règle de Simon), après `python3 scripts/publish_qgis.py --validate-only` ; la fusion dans une commande à part.
- La CI est coupée exprès : tout se vérifie en local. Tests unitaires : `python3 -m pytest -q tests/unit -p no:cacheprovider`. Bancs QGIS : compétence `qgis-headless-bench` (images `qgis/qgis:ltr` et `latest`, un seul QGIS à la fois sur cette machine).
- QGIS 3.22 à 4.x, Qt5 et Qt6 : enums Qt scopés, `menu.exec(...)` (compétence `pyqgis-qt-pitfalls`).
- `core/` reste sans Qt ni QGIS.
- Toute chaîne visible passe par `QCoreApplication.translate`, source en anglais, puis par la compétence `i18n-pipeline` (34 catalogues). Les titres d'onglet sont ceux de l'auteur, jamais traduits.
- Aucun nouveau fichier d'icône : uniquement les fichiers de `icons/`, posés par `set_button_icon` (`ui/styles/icon_manager.py:222`).
- Un onglet n'est que des données : aucun texte du modèle ou de l'utilisateur ne devient du SQL sans `quote_field` / `quote_value` (`adapters/agent/agent_widgets.py:44-49`).
- Entrée du projet : scope `FilterMate`, clé `modules`, `{"version": 1, "modules": [...]}`. `FilterMateAgent/widgets` ne change ni de forme ni de contenu possible (quatre types).
- Limites : 8 onglets par projet, 12 lignes par onglet, titre de 24 caractères, 200 entités cochées et 50 cibles par ligne `cross`.
- Régime de tokens : les nouveaux outils restent hors de `CORE` (`core/agent/families.py:26`), descriptions courtes.
- Le tableau de bord du panneau AGENT ne change pas pour l'utilisateur : `tests/unit/agent/test_widgets.py`, `tests/unit/ui/widgets/test_agent_widgets_qt.py` et `tests/qgis_headless/check_agent_chat.py` passent tels quels après chaque tâche.

## Review Focus

1. Projet fermé ou changé pendant qu'un onglet est détaché en panneau, ou pendant que son filtre tourne : pas de panneau orphelin, pas d'exception, le résultat du filtre en cours est jeté. → Tâche 6, étape 3 ; Tâche 9, étape 6.
2. Couche d'une ligne retirée du projet, ou rajoutée sous un autre identifiant : la ligne dit « Its layer is no longer in the project. », Filtrer l'ignore, l'onglet s'ouvre quand même ; une couche de même nom, unique, est retrouvée. → Tâche 5, étape 1 ; Tâche 9, étape 1.
3. Cible refiltrée à la main entre Filtrer et Annuler : Annuler laisse cette couche et la ligne d'état la nomme. → Tâche 9, étape 4.
4. Section AGENT désactivée (`APP.OPTIONS.AGENT.enabled` faux) : les onglets du projet apparaissent et filtrent. → Tâche 6, étape 3.
5. Le même `.qgz` rouvert par une version qui ne connaît pas un type de ligne, ou une version de fichier plus récente : rien n'est réécrit sans ce qu'elle ne comprend pas. → Tâche 5, étape 1.

---

## Lot 1 — les onglets

### Task 1: Le registre des sections, sans changement de comportement

**Files:**
- Create: `ui/layout/section_registry.py`
- Modify: `ui/layout/section_panels.py:40-44`, `ui/layout/dock_chrome.py:196-197`, `ui/widgets/section_rail.py:20-23`
- Test: `tests/unit/ui/layout/test_section_registry.py` ; chargeur de `tests/unit/ui/widgets/test_section_rail.py` (y déclarer aussi le paquet nu `.ui.layout`, comme `test_section_panels.py` le fait)

**Interfaces:**
- Produces (module sans Qt, importable seul) :

```python
@dataclass(frozen=True)
class Section:
    key: str
    title: str
    icon: str            # clé d'un dessin de section_rail.ICONS, ou nom de fichier de icons/ pour un onglet sur mesure
    stack: str           # "top" | "bottom"
    custom: bool = False

PLUGIN_SECTIONS: Tuple[Section, ...]   # agent, exploring (top) ; filtering, exporting, configuration (bottom)

class SectionRegistry:
    def __init__(self, sections: Iterable[Section]) -> None: ...
    def keys(self, stack: Optional[str] = None, custom: Optional[bool] = None) -> Tuple[str, ...]: ...
    def get(self, key: str) -> Optional[Section]: ...
    def add(self, section: Section) -> None: ...        # ValueError : clé connue, pile invalide
    def remove(self, key: str) -> None: ...             # ValueError pour une section du plugin ; clé inconnue ignorée
    def change(self, key: str, title: Optional[str] = None, stack: Optional[str] = None,
               icon: Optional[str] = None) -> None: ...  # ValueError pour une section du plugin
    def reorder(self, keys: Sequence[str]) -> None: ...  # l'ordre des sections sur mesure entre elles

REGISTRY: SectionRegistry                 # celui du dock
class KeysView(Sequence): ...             # KeysView(stack=None) : vue vivante des clés de REGISTRY
class FieldView(Mapping): ...             # FieldView("title") / FieldView("icon") : vue vivante clé -> champ
```

- Les sections du plugin gardent leur ordre ; les sections sur mesure viennent après celles du plugin dans leur pile, dans l'ordre d'ajout.
- `KeysView` se comporte comme le tuple qu'elle remplace pour tout ce que le code en fait : itération, `in`, `len`, index, tranche, `==` avec un tuple, `+` avec un tuple (rend un tuple).

- [x] **Step 1: Écrire les tests qui échouent**

```python
def test_the_five_plugin_sections_in_their_order():
    assert reg.REGISTRY.keys() == ("agent", "exploring", "filtering", "exporting", "configuration")
    assert reg.REGISTRY.keys(stack="top") == ("agent", "exploring")
    assert reg.REGISTRY.keys(stack="bottom") == ("filtering", "exporting", "configuration")
    assert reg.REGISTRY.get("filtering").title == "FILTERING"

def test_a_custom_tab_comes_after_the_plugin_sections_of_its_stack():
    registry = reg.SectionRegistry(reg.PLUGIN_SECTIONS)
    registry.add(reg.Section("module_m1", "Zones", "filter_multi.png", "bottom", custom=True))
    registry.add(reg.Section("module_m2", "Chantiers", "layers.png", "top", custom=True))
    assert registry.keys(stack="bottom") == ("filtering", "exporting", "configuration", "module_m1")
    assert registry.keys(stack="top") == ("agent", "exploring", "module_m2")
    assert registry.keys(custom=True) == ("module_m1", "module_m2")

def test_a_plugin_section_is_neither_removed_nor_changed():
    registry = reg.SectionRegistry(reg.PLUGIN_SECTIONS)
    with pytest.raises(ValueError):
        registry.remove("filtering")
    with pytest.raises(ValueError):
        registry.change("agent", title="X")

def test_a_key_is_added_once():
    registry = reg.SectionRegistry(reg.PLUGIN_SECTIONS)
    registry.add(reg.Section("module_m1", "Zones", "filter_multi.png", "bottom", custom=True))
    with pytest.raises(ValueError):
        registry.add(reg.Section("module_m1", "Autre", "filter_multi.png", "top", custom=True))

def test_a_view_follows_the_registry_and_behaves_as_a_tuple():
    registry = reg.SectionRegistry(reg.PLUGIN_SECTIONS)
    bottom = reg.KeysView("bottom", registry=registry)
    assert bottom == ("filtering", "exporting", "configuration") and bottom[0] == "filtering" and len(bottom) == 3
    registry.add(reg.Section("module_m1", "Zones", "filter_multi.png", "bottom", custom=True))
    assert "module_m1" in bottom and bottom[-1] == "module_m1"
    assert reg.FieldView("title", registry=registry)["module_m1"] == "Zones"
    registry.remove("module_m1")
    assert "module_m1" not in bottom
```

- [x] **Step 2: Lancer, voir l'échec** — `python3 -m pytest -q tests/unit/ui/layout/test_section_registry.py -p no:cacheprovider` ; attendu : erreur d'import.
- [x] **Step 3: Écrire `ui/layout/section_registry.py`** selon les interfaces ci-dessus (`KeysView` et `FieldView` prennent `registry=REGISTRY` par défaut).
- [x] **Step 4: Remplacer les constantes par des vues.** `section_panels.py` : `DETACHABLE = KeysView()`, `BOTTOM = KeysView("bottom")`, `TITLES = FieldView("title")`, `STAYS` inchangé. `dock_chrome.py` : `TOP_KEYS = KeysView("top")`, `BOTTOM_KEYS = KeysView("bottom")`. `section_rail.py` : `TITLES = FieldView("title")`, `ICONS = FieldView("icon")`. `section_panels.py` importe aussi `REGISTRY` et `Section` par leur nom (les tests de la Tâche 2 les lisent là). Ne rien changer d'autre.
- [x] **Step 5: Tous les tests des sections passent tels quels** — `python3 -m pytest -q tests/unit/ui tests/unit/test_dock_*.py -p no:cacheprovider` ; attendu : aucun échec nouveau par rapport à `origin/main` (noter le compte avant de commencer).
- [ ] **Step 6: Le banc du dock est inchangé** — `run_gui_smoke.py` entier sur `ltr` et `latest` (compétence `qgis-headless-bench`) ; attendu : les mêmes comptes PASS / FAIL que sur `origin/main`, mesurés d'abord.
- [x] **Step 7: Commit** — `refactor(dock): the sections of the dock are read from a registry`

### Task 2: Ajouter et retirer une section à l'exécution

**Files:**
- Modify: `ui/layout/dock_chrome.py` (`DockSections` : `add_agent` `:656`, `_lay_top` `:507`, `_refresh_headers` `:578`, les `getattr(dock, key.upper())` de `:371`, `:590`, `:621`, `set_section_shown` `:786`), `ui/layout/section_panels.py` (`parse_groups` `:56`, `_page` `:830`, `_present` `:2091`, `_remember` `:2101`, `_measure` `:1864`), `ui/widgets/section_rail.py` (`set_sections` `:183`, `_make_chip` `:262`, `refresh_icons` `:230`), `ui/layout/section_bars.py` (`open_key` `:330`), `filter_mate_dockwidget.py` (`_section_index` `:3588`, `section_active` `:3632`, `agent_turn_may_follow` `:7469`, `_fix_toolbox_icons` `:776`), `filter_mate_app.py:2687-2691`, `ui/controllers/history_controller.py:508`, `ui/controllers/coverage_mode_controller.py:3748`
- Test: `tests/unit/ui/layout/test_section_panels.py` (ajouts), `tests/qgis_headless/run_gui_smoke.py` (nouvel ensemble `FM_ONLY=custom_sections`)

**Interfaces:**
- Consumes: `Section`, `REGISTRY` (Tâche 1).
- Produces :

```python
class DockSections:
    def add_section(self, section: Section, page: QWidget) -> None: ...   # inscrit dans REGISTRY, pose la page, la puce, l'en-tête
    def remove_section(self, key: str) -> None: ...                       # ramène du panneau s'il est détaché, retire page, puce, en-tête, REGISTRY
    def change_section(self, key: str, title: Optional[str] = None, stack: Optional[str] = None,
                       icon: Optional[str] = None) -> None: ...           # changer de pile = retirer puis reposer la même page
    def open_bottom_key(self) -> Optional[str]: ...                       # clé de la section ouverte en bas, None si rien
    def open_section(self, key: str) -> bool: ...                         # ouvre une section de l'une ou l'autre pile
# filter_mate_dockwidget.py
def open_bottom_key(self) -> Optional[str]: ...                           # délègue à DockSections ; None sans les sections
```

- La page d'une section se retrouve par `DockSections._pages[key]` pour les deux piles ; les trois pages du `.ui` y sont inscrites au démarrage.
- `add_agent(page)` reste, et appelle le même chemin que `add_section`.
- Une section sur mesure : hauteur élastique dans `SectionPanels`, jamais écrite dans `FilterMate/panels/detached` ni dans `FilterMate/sections/top_order` / `bottom_order`.
- La puce d'une section sur mesure prend son icône d'un fichier de `icons/` par le gestionnaire d'icônes ; les sections du plugin gardent leurs dessins.
- Avec une section sur mesure ouverte en bas : `section_active('filtering')` est faux, les boutons du dock sont dans l'état qu'ils ont avec CONFIGURATION ouverte, et `agent_turn_may_follow()` rend ce qu'il rend avec CONFIGURATION ouverte (une section sur mesure ouverte n'est pas « rien d'ouvert »).

- [x] **Step 1: Tests purs qui échouent** (dans `test_section_panels.py`)

```python
def test_a_custom_section_is_never_kept_in_the_settings():
    panels.REGISTRY.add(panels.Section("module_m1", "Zones", "filter_multi.png", "bottom", custom=True))
    try:
        kept = panels.remembered((("module_m1",), ("filtering", "exporting")), (),
                                 ["module_m1", "filtering", "exporting"])
        assert kept == (("filtering", "exporting"),)          # ce que _remember écrit dans les réglages
    finally:
        panels.REGISTRY.remove("module_m1")
```

- [x] **Step 2: Lancer, voir l'échec.**
- [x] **Step 3: Écrire les étapes du banc** dans `run_gui_smoke.py`, ensemble `custom_sections`, avec une page d'essai (`QLabel`) ; elles laissent le dock comme elles l'ont trouvé :
  - `custom section: its chip is in the bottom rail, after the plugin's` — après `add_section(Section("module_t1", "Zones", "filter_multi.png", "bottom", custom=True), page)`.
  - `custom section: opening it folds FILTERING` — `open_section("module_t1")`, puis `dock.open_bottom_key() == "module_t1"` et `not dock.section_active('filtering')`.
  - `custom section: the dock's Filter is disabled as with CONFIGURATION open` — même état activé des boutons `pushButton_action_filter`, `_undo_filter`, `_redo_filter` que juste après l'ouverture de CONFIGURATION.
  - `custom section: it goes to its own panel and comes back` — par la commande `detach` du menu, puis `attach`.
  - `custom section: nothing of it in the settings` — ni `FilterMate/panels/detached` ni les deux clés d'ordre ne contiennent `module_`.
  - `custom section: moved to the top stack` — `change_section("module_t1", stack="top")`, la puce est dans le rail du haut, après EXPLORING.
  - `custom section: removed while in its own panel` — détachée puis `remove_section` : plus de panneau, plus de puce, `"module_t1" not in REGISTRY.keys()`.
  - `custom section: the five sections are as before` — les deux rails listent exactement les sections d'avant l'ensemble.
- [x] **Step 4: Implémenter** `add_section`, `remove_section`, `change_section`, `open_bottom_key`, `open_section`, puis relire un par un les endroits à index fixe listés dans **Files** et les faire passer par `open_bottom_key()`.
- [ ] **Step 5: Vérifier** — tests unitaires de `tests/unit/ui` ; `FM_ONLY=custom_sections` sur `ltr` et `latest` : tout PASS ; puis `run_gui_smoke.py` entier : mêmes comptes que `origin/main`.
- [x] **Step 6: Commit** — `feat(dock): a section can be added to and removed from the dock while it runs`

### Task 3: Le registre des types de ligne, sans changement de comportement

**Files:**
- Create: `core/modules/__init__.py`, `core/modules/kinds.py`, `ui/widgets/row_controls.py`
- Modify: `core/agent/widgets.py` (`make` `:146`, `_clean` `:72`, `condition` `:225`, `summary` `:450`), `ui/widgets/agent_widgets_strip.py:156-219`, `core/agent/tool_catalog.py:411`
- Test: `tests/unit/core/modules/test_kinds.py`, `tests/unit/ui/widgets/test_row_controls_qt.py`

**Interfaces:**
- Produces :

```python
# core/modules/kinds.py
SHOWS, FIELD, CROSS, ACTION = "shows", "field", "cross", "action"
class WidgetError(ValueError): ...            # déplacée ici ; core/agent/widgets.py la réexporte

@dataclass(frozen=True)
class Kind:
    name: str
    role: str
    icon: str                                                    # fichier de icons/
    make: Callable[..., Dict[str, Any]]                          # make(entry, **args) -> ligne ; WidgetError
    clean: Callable[[Dict[str, Any], Dict[str, Any]], Optional[Dict[str, Any]]]   # clean(stored, base) -> ligne ou None
    summary: Callable[[Dict[str, Any], bool], Dict[str, Any]]    # ce que le modèle voit d'une ligne
    condition: Optional[Callable[[Dict[str, Any], Quote, Quote], str]] = None
    schema: Mapping[str, Any] = field(default_factory=dict)      # propriétés que ce type ajoute à create_widget
    dashboard: bool = False                                      # peut vivre dans FilterMateAgent/widgets

def register(kind: Kind) -> None: ...          # ValueError si le nom existe
def get(name: str) -> Optional[Kind]: ...
def names(dashboard: Optional[bool] = None) -> Tuple[str, ...]: ...

# ui/widgets/row_controls.py
def register(kind: str, builder: Callable[[Dict[str, Any], QWidget], QWidget]) -> None: ...
def build(widget: Dict[str, Any], parent: QWidget) -> QWidget: ...   # type inconnu : un QLabel « Unknown kind in this version »
def kinds() -> Tuple[str, ...]: ...
```

- `range`, `values`, `stat`, `chart` : `dashboard=True`, rôles `FIELD`, `FIELD`, `SHOWS`, `SHOWS`, icônes `filter.png`, `filter.png`, `identify_alt.png`, `identify_alt.png`. `core/agent/widgets.KINDS` reste ces quatre noms.
- `make`, `_clean`, `condition`, `summary` de `core/agent/widgets.py` gardent leur signature et aiguillent par `kinds.get(kind)`.
- `WidgetCard` prend le corps de sa carte par `row_controls.build` et garde ses méthodes publiques.
- L'énumération `kind` du schéma de `create_widget` est `list(kinds.names(dashboard=True))` à cette tâche.

- [x] **Step 1: Tests qui échouent**

```python
def test_the_four_kinds_of_the_dashboard():
    assert kinds.names(dashboard=True) == ("range", "values", "stat", "chart")
    assert kinds.get("range").role == kinds.FIELD and kinds.get("chart").role == kinds.SHOWS
    assert kinds.get("values").condition is not None and kinds.get("stat").condition is None

def test_a_name_is_registered_once():
    with pytest.raises(ValueError):
        kinds.register(kinds.get("range"))

def test_an_unknown_kind_is_none():
    assert kinds.get("from_the_future") is None

# test_row_controls_qt.py
def test_the_kinds_are_the_same_in_the_three_places():
    enum = next(spec for spec in tool_catalog.TOOLS if spec.name == "create_widget").input_schema["properties"]["kind"]["enum"]
    assert set(kinds.names(dashboard=True)) == set(enum)
    assert set(kinds.names()) == set(row_controls.kinds())
```

(Si la liste des outils de `core/agent/tool_catalog.py` ne s'appelle pas `TOOLS`, prendre son nom réel.)

- [x] **Step 2: Lancer, voir l'échec.**
- [x] **Step 3: Implémenter** les deux registres et déplacer chaque branche par type dans une fonction du type, inscrite à l'import.
- [x] **Step 4: Rien n'a changé** — `python3 -m pytest -q tests/unit/agent tests/unit/ui/widgets -p no:cacheprovider` ; attendu : aucun échec nouveau, `test_widgets.py` et `test_agent_widgets_qt.py` sans une ligne modifiée. Puis `check_agent_chat.py` : même compte PASS qu'avant.
- [x] **Step 5: Commit** — `refactor(agent): the kinds of widgets are entries of a registry`

### Task 4: Le pilotage des widgets hors du contrôleur de l'agent

**Files:**
- Create: `ui/controllers/widgets_driver.py`
- Modify: `ui/controllers/agent_chat_controller.py:3339-3505` (`_refresh_widgets`, `_on_subset_changed`, `_widgets_in_view`, `_refresh_stats`, `_range_bars`, `_range_shown`, `_on_widget_changed`, `_on_widget_removed`, et leurs états `_stat_layers`, `_readings`, `_opened`, `_stat_timer`, `_widget_writing`, `_follow`), `filter_mate_dockwidget.py` (créer le pilote dans l'init, avant `install_agent_panel` `:7281`)
- Test: `tests/unit/ui/controllers/test_widgets_driver.py`

**Interfaces:**
- Produces :

```python
class WidgetsDriver(QObject):
    layer_changed = pyqtSignal(str)                    # le filtre d'une couche suivie a changé (identifiant)
    def __init__(self, dock, public_api: Callable[[], Any]) -> None: ...
    def add_host(self, host) -> None: ...              # host : voir ci-dessous
    def remove_host(self, host_id: str) -> None: ...
    def refresh(self, host_id: Optional[str] = None) -> None: ...   # ce que _refresh_widgets faisait
# dock._fm_widgets_driver : l'unique pilote du dock

# Un hôte (la bande du panneau AGENT, un onglet sur mesure) offre :
#   host_id() -> str ; widgets() -> List[dict] ; in_view() -> bool ; immediate() -> bool
#   et les méthodes par lesquelles le pilote lui rend nombres, barres et erreurs : celles que le contrôleur
#   appelle aujourd'hui sur panel.widgets_strip (set_widgets, set_error, et celles de _refresh_stats).
```

- `immediate()` vrai : un réglage s'applique au fil de l'eau (la bande AGENT, comportement actuel). Faux : le pilote ne filtre rien, il ne fait que lire (un onglet sur mesure, qui s'applique par sa barre).
- Une couche suivie par plusieurs hôtes est suivie une fois, et lâchée quand le dernier hôte la quitte.
- Détail du contrat implémenté : les hôtes immédiats exposent aussi `changed`, `remove_requested`,
  `save_widgets(rows)` et `report_error(text)`. Les hôtes différés gardent leurs propres connexions d'édition ;
  le pilote ne leur écrit rien. `destroyed` est facultatif. `host_shown(host_id)` reprend une lecture différée.
- Le dock installe le pilote avant le panneau optionnel de l'agent ; son déchargement appelle `teardown()`.
  Fermer le contrôleur du chat désinscrit seulement son hôte. Les caches des plages ouvertes sont indexés
  par `(host_id, widget_id)` ; les lectures identiques sont partagées entre hôtes.
- Le contrôleur de l'agent garde `_create_widget_tool` et `_remove_widget_tool`, qui appellent le pilote.

- [x] **Step 1: Test qui échoue** (hôtes et couches factices, à la manière de `tests/unit/ui/controllers/test_agent_guards.py`)

```python
def test_a_layer_two_hosts_show_is_followed_once_and_left_with_the_last():
    driver, followed = a_driver()
    driver.add_host(a_host("agent", [a_stat("w1", layer_id="L")]))
    driver.add_host(a_host("module_m1", [a_stat("m1.w1", layer_id="L")]))
    assert followed == ["+L"]
    driver.remove_host("agent")
    assert followed == ["+L"]
    driver.remove_host("module_m1")
    assert followed == ["+L", "-L"]

def test_a_host_that_is_not_immediate_filters_nothing():
    driver, applied = a_driver_that_records_filters()
    host = a_host("module_m1", [a_range("m1.w1", layer_id="L")], immediate=False)
    driver.add_host(host)
    host.user_changes(a_range("m1.w1", layer_id="L", low=5))
    assert applied == []
```

- [x] **Step 2: Lancer, voir l'échec.**
- [x] **Step 3: Déplacer** les méthodes telles qu'elles sont dans `WidgetsDriver` ; chaque appel à `self.panel.widgets_strip` devient un appel à l'hôte ; le contrôleur de l'agent inscrit sa bande comme hôte `"agent"`, `immediate()` vrai.
- [x] **Step 4: Rien n'a changé** — `python3 -m pytest -q tests/unit/ui/controllers tests/unit/agent tests/unit/adapters -p no:cacheprovider` : aucun échec nouveau. `check_agent_chat.py` sur `ltr` : même compte PASS qu'avant (646 le 30/11), en particulier ses scénarios `create_widget`.
- [x] **Step 5: Commit** — `refactor(agent): the widgets are driven outside the chat controller`

### Task 5: Le modèle des onglets et son enregistrement

**Files:**
- Create: `core/modules/model.py`, `adapters/modules/__init__.py`, `adapters/modules/store.py`
- Test: `tests/unit/core/modules/test_model.py`, `tests/unit/adapters/modules/test_store.py`

**Interfaces:**
- Consumes: `kinds.get`, `Kind.clean` (Tâche 3).
- Produces :

```python
# core/modules/model.py
VERSION = 1
MAX_MODULES, MAX_ROWS, MAX_TITLE = 8, 12, 24
PLACES = ("top", "bottom")
DEFAULT_ICON = "filter_multi.png"
ICONS: Tuple[str, ...]        # les fichiers .png de icons/ qu'une puce ou une ligne peut prendre (liste écrite en dur, triée)
class ModuleError(ValueError): ...
def parse(text: str) -> Tuple[List[Dict[str, Any]], int]: ...     # (onglets, version lue) ; ([], 0) si vide ou illisible
def dumps(modules: Sequence[Dict[str, Any]]) -> str: ...          # {"version": 1, "modules": [...]}, sort_keys=True
def make_module(modules, title: str, place: str = "bottom", icon: str = DEFAULT_ICON) -> Dict[str, Any]: ...
def with_module(modules, module) -> List[Dict[str, Any]]: ...     # ajouté, ou remplacé par son id
def without_module(modules, module_id: str) -> List[Dict[str, Any]]: ...
def changed_module(modules, module_id: str, title=None, place=None, icon=None, position=None) -> List[Dict[str, Any]]: ...
def new_row_id(module: Dict[str, Any]) -> str: ...                # "m1.w1" : le premier numéro libre
def with_row(modules, module_id: str, row: Dict[str, Any], position: Optional[int] = None) -> List[Dict[str, Any]]: ...
def replaced_row(modules, row: Dict[str, Any]) -> List[Dict[str, Any]]: ...
def without_row(modules, row_id: str) -> List[Dict[str, Any]]: ...
def find_row(modules, row_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]: ...   # (onglet, ligne) ; ModuleError
def section_key(module_id: str) -> str: ...                       # "module_m1"
def history_key(module_id: str) -> str: ...                       # "filtermate_module:m1"

# adapters/modules/store.py
SCOPE, KEY = "FilterMate", "modules"
def read_modules(project=None) -> List[Dict[str, Any]]: ...
def writable(project=None) -> bool: ...        # faux quand la version écrite dans le projet dépasse VERSION
def write_modules(modules, project=None) -> bool: ...   # n'écrit que si le contenu diffère et writable() ; removeEntry si vide
def layer_of(row_or_target: Dict[str, Any], project=None): ...   # par layer_id, sinon par layer_name s'il est unique ; None
```

- Un onglet : `{"id", "title", "place", "icon", "rows": [...], "applied": {}}`. `applied` : `{layer_id: {"print": str, "conditions": [str, ...]}}`.
- Une ligne de type connu passe par `Kind.clean` (une ligne qu'il refuse est jetée) et reçoit `on` (défaut `True`) et `icon` (défaut celle du type). Une ligne de type inconnu est gardée telle qu'elle est écrite.
- Toutes les fonctions rendent de nouvelles listes ; aucune ne modifie son argument.

- [x] **Step 1: Tests qui échouent**

```python
def test_a_new_module_gets_the_first_free_id_and_the_defaults():
    assert make_module([], "Zones") == {
        "id": "m1", "title": "Zones", "place": "bottom", "icon": "filter_multi.png", "rows": [], "applied": {}}
    assert make_module([{"id": "m1"}, {"id": "m3"}], "B")["id"] == "m2"

def test_what_a_module_refuses():
    eight = [{"id": f"m{n}"} for n in range(1, 9)]
    with pytest.raises(ModuleError, match="8"):
        make_module(eight, "Neuf")
    with pytest.raises(ModuleError):
        make_module([], "  ")
    with pytest.raises(ModuleError):
        make_module([], "Zones", place="left")
    with pytest.raises(ModuleError):
        make_module([], "Zones", icon="../secret.png")
    assert make_module([], "x" * 40)["title"] == "x" * 24

def test_the_rows_carry_the_id_of_their_module():
    assert new_row_id({"id": "m2", "rows": [{"id": "m2.w1"}, {"id": "m2.w3"}]}) == "m2.w2"
    assert section_key("m2") == "module_m2" and history_key("m2") == "filtermate_module:m2"

def test_a_thirteenth_row_is_refused():
    module = dict(make_module([], "Zones"), rows=[{"id": f"m1.w{n}", "kind": "stat"} for n in range(1, 13)])
    with pytest.raises(ModuleError, match="12"):
        with_row([module], "m1", {"id": "m1.w13", "kind": "stat"})

def test_a_row_of_an_unknown_kind_survives_a_round_trip():
    stored = {"version": 1, "modules": [{"id": "m1", "title": "Z", "place": "top", "icon": "filter_multi.png",
              "rows": [{"id": "m1.w1", "kind": "from_the_future", "x": 1}], "applied": {}}]}
    modules, version = parse(json.dumps(stored))
    assert version == 1 and json.loads(dumps(modules))["modules"][0]["rows"] == stored["modules"][0]["rows"]

def test_a_move_changes_place_and_position():
    modules = [make_module([], "A")]
    modules.append(make_module(modules, "B"))
    moved = changed_module(modules, "m2", place="top", position=0)
    assert [(m["id"], m["place"]) for m in moved] == [("m2", "top"), ("m1", "bottom")]

# test_store.py — un faux projet : un dict derrière readEntry / writeEntry / removeEntry
def test_nothing_is_written_when_nothing_changed():
    project = FakeProject()
    assert write_modules([make_module([], "Zones")], project) is True
    assert write_modules(read_modules(project), project) is False and project.writes == 1

def test_a_newer_file_is_never_written_over():
    project = FakeProject({("FilterMate", "modules"): json.dumps({"version": 2, "modules": [{"id": "m1"}]})})
    assert read_modules(project) == [] and writable(project) is False
    assert write_modules([make_module([], "Zones")], project) is False and project.writes == 0

def test_the_two_stores_do_not_touch_each_other():
    project = FakeProject({("FilterMateAgent", "widgets"): "[]"})
    write_modules([make_module([], "Zones")], project)
    assert project.entries[("FilterMateAgent", "widgets")] == "[]"

def test_a_layer_is_found_by_its_id_then_by_its_name_when_unique():
    project = FakeProject(layers=[FakeLayer("id2", "Zones MRO"), FakeLayer("id3", "Cables"), FakeLayer("id4", "Cables")])
    assert layer_of({"layer_id": "gone", "layer_name": "Zones MRO"}, project).id() == "id2"
    assert layer_of({"layer_id": "gone", "layer_name": "Cables"}, project) is None
```

- [x] **Step 2: Lancer, voir l'échec.**
- [x] **Step 3: Implémenter** `model.py` puis `store.py`.
- [x] **Step 4: Lancer** — `python3 -m pytest -q tests/unit/core/modules tests/unit/adapters/modules -p no:cacheprovider` : PASS.
- [x] **Step 5: Commit** — `feat(modules): the custom tabs of a project, kept in its file`

### Task 6: L'onglet — sa page, ses lignes, sa puce, le menu de la puce

**Files:**
- Create: `ui/widgets/module_tab.py`, `ui/controllers/modules_controller.py`
- Modify: `filter_mate_dockwidget.py:842-843` (créer le contrôleur après `install_section_panels`), `ui/layout/section_panels.py` (`menu_entries` `:315` et l'exécution des commandes du menu), `resources/styles/panel_buttons.qss:3-31`, `resources/styles/mockup.qss:64-106`, `resources/styles/control_surfaces.qss:23-26`, `resources/styles/default.qss:888-890` et `:974-1012` (ajouter `#widget_module_keys` partout où `#widget_filtering_keys` est nommé)
- Test: `tests/unit/ui/widgets/test_module_tab_qt.py`, `tests/unit/ui/layout/test_section_panels.py` (menu), `tests/qgis_headless/run_gui_smoke.py` (ensemble `FM_ONLY=modules`)

**Interfaces:**
- Consumes: `add_section`, `remove_section`, `change_section` (Tâche 2) ; `row_controls.build` (Tâche 3) ; `WidgetsDriver` (Tâche 4) ; `model`, `store` (Tâche 5).
- Produces :

```python
# ui/widgets/module_tab.py
KEYS_NAME = "widget_module_keys"                 # la colonne des boutons
ROW_BUTTON_PREFIX = "pushButton_checkable_module_"   # + l'id de la ligne, points remplacés par des soulignés
BAR_NAME = "frame_actions"                       # le cadre de la barre, vide à cette tâche
class ModuleTab(QWidget):                        # un hôte du pilote : host_id() == section_key(id), immediate() faux
    changed = pyqtSignal(dict)                   # une ligne que l'utilisateur a réglée ou cochée : sa nouvelle description
    def __init__(self, module: Dict[str, Any], icons, parent=None) -> None: ...   # icons : le gestionnaire d'icônes du dock
    def set_module(self, module: Dict[str, Any]) -> None: ...
    def module_id(self) -> str: ...
    def bar(self) -> QFrame: ...
    def set_status(self, text: str, error: bool = False) -> None: ...

# ui/controllers/modules_controller.py
class ModulesController(QObject):                # dock._fm_modules
    def __init__(self, dock, driver: WidgetsDriver) -> None: ...
    def reload(self) -> None: ...                # les onglets du projet ouvert : sections retirées puis ajoutées
    def modules(self) -> List[Dict[str, Any]]: ...
    def save(self, modules: Sequence[Dict[str, Any]]) -> None: ...   # écrit, puis ne redessine que ce qui a changé
    def tab(self, module_id: str) -> Optional[ModuleTab]: ...
    def rename(self, module_id: str, title: str) -> None: ...
    def move(self, module_id: str, place: str) -> None: ...
    def delete(self, module_id: str) -> None: ...
```

- Bouton de ligne : cochable, plat, 32×32 fixe, `Qt.FocusPolicy.ClickFocus`, curseur main, infobulle = titre de la ligne, icône par `icons.set_button_icon(button, row["icon"])`. Décoché : le contrôle est désactivé et `on` passe à faux dans la description émise par `changed`.
- Les deux colonnes s'alignent ligne à ligne, y compris pour un contrôle haut (l'histogramme d'un `range`) ; reprendre la façon de `_ColumnAligner` (`ui/layout/mockup_layout.py:740`).
- Une ligne de type inconnu : le `QLabel` que `row_controls.build` rend, nommé `label_module_row_<id>` (points remplacés par des soulignés), bouton de gauche désactivé.
- Une ligne dont la couche n'est plus là : contrôle désactivé et texte `"Its layer is no longer in the project."` (chaîne déjà traduite, `agent_chat_controller.py:3352`).
- `reload()` est appelé à la création, et sur les signaux de projet que `filter_mate.py:828`, `:1115` et `:1119` suivent déjà.
- Menu de la puce d'un onglet sur mesure : les commandes des sections, puis `rename` (`"Rename…"`), `move` (`"Move to the top"` ou `"Move to the bottom"`), `delete` (`"Delete this tab"`). Supprimer ouvre une bulle : `"Delete “{title}”? Its filter is removed from the layers."` avec `"Delete"` et `"Cancel"`. Les puces sur mesure d'un rail se réordonnent en les glissant ; l'ordre va dans le projet.
- À cette tâche, les lignes sont celles des quatre types existants ; elles se règlent et se cochent, l'état est enregistré, rien ne filtre.

- [x] **Step 1: Tests qui échouent**

```python
# test_section_panels.py
def test_the_menu_of_a_custom_tab_ends_with_rename_move_delete():
    panels.REGISTRY.add(panels.Section("module_m1", "Zones", "filter_multi.png", "bottom", custom=True))
    try:
        commands = [command for command, _name in panels.menu_entries("module_m1", ())]
        assert commands[-3:] == ["rename", "move", "delete"]
        assert "rename" not in [command for command, _name in panels.menu_entries("filtering", ())]
    finally:
        panels.REGISTRY.remove("module_m1")

# test_module_tab_qt.py
def test_a_row_is_a_checkable_button_in_front_of_its_control(qtbot_or_app):
    tab = ModuleTab(a_module(rows=[a_stat_row("m1.w1"), a_range_row("m1.w2")]), FakeIcons())
    buttons = tab.findChild(QWidget, "widget_module_keys").findChildren(QPushButton)
    assert [b.objectName() for b in buttons] == ["pushButton_checkable_module_m1_w1", "pushButton_checkable_module_m1_w2"]
    assert all(b.isCheckable() and b.isChecked() and b.size() == QSize(32, 32) for b in buttons)

def test_unticking_a_row_disables_its_control_and_says_so(qtbot_or_app):
    tab = ModuleTab(a_module(rows=[a_range_row("m1.w1")]), FakeIcons())
    said = []
    tab.changed.connect(said.append)
    tab.findChild(QPushButton, "pushButton_checkable_module_m1_w1").click()
    assert said[-1]["id"] == "m1.w1" and said[-1]["on"] is False

def test_a_row_of_an_unknown_kind_is_shown_and_not_lost(qtbot_or_app):
    tab = ModuleTab(a_module(rows=[{"id": "m1.w1", "kind": "from_the_future"}]), FakeIcons())
    assert "Unknown kind" in tab.findChild(QLabel, "label_module_row_m1_w1").text()
```

- [x] **Step 2: Lancer, voir l'échec.**
- [x] **Step 3: Écrire les étapes du banc**, ensemble `modules`, sur un projet des fixtures dont on écrit l'entrée `FilterMate/modules` avant d'appeler `dock._fm_modules.reload()` :
  - `modules: a tab of the project has its chip, with its title`
  - `modules: its rows look as the rows of FILTERING` — même largeur de colonne de boutons et même fond calculé que `widget_filtering_keys`, en thème clair puis sombre.
  - `modules: a row unticked is kept in the project` — relire `QgsProject.instance().readEntry("FilterMate", "modules")`.
  - `modules: renamed from the menu of its chip`, `modules: moved to the top`, `modules: deleted after the confirmation`
  - `modules: its chip put before another custom tab, the order is in the project` — par le signal que le rail émet au dépôt d'une puce (les glissers au vrai pointeur sont ceux de `FM_ONLY=mouse`).
  - `modules: another project opened, its tabs replace the others` — puis un projet sans onglet : cinq puces.
  - `modules: a tab in its own panel, the project is closed` — pas de panneau restant, pas d'exception dans le journal. *(Review Focus 1)*
  - `modules: with AGENT turned off` — relancer l'ensemble avec `APP.OPTIONS.AGENT.enabled` faux : mêmes PASS. *(Review Focus 4)*
- [x] **Step 4: Implémenter** `ModuleTab`, `ModulesController`, les règles QSS, le menu.
- [ ] **Step 5: Vérifier** — tests unitaires ; `FM_ONLY=modules` sur `ltr` et `latest` ; `run_gui_smoke.py` entier : mêmes comptes pour le reste.
- [x] **Step 6: Traduire** les chaînes nouvelles (compétence `i18n-pipeline`).
- [x] **Step 7: Commit** — `feat(modules): a custom tab in the dock, its rows, the menu of its chip`

Les tests unitaires et les scénarios ciblés LTR/Qt6 sont validés ; la partie « banc entier » du step 5
reste ouverte avec les limites déjà documentées de la référence. Voir le suivi pour les comptes exacts.

### Task 7: Le filtre croisé reçoit ses entités et le centroïde ; la mesure des volumes

**Files:**
- Modify: `adapters/public_api/operations.py` (`_project_targets` `:105`, `cross_filter` `:527`, `_source_job` `:639`), `adapters/public_api/filter_mate_public_api.py:339`, `filtermate_api/agent_tools.py:382-394`, `filtermate_api/qgis_accessor.py:849-873`, le schéma de `cross_filter` dans `core/agent/tool_catalog.py`, `tests/unit/agent/data/tool_constraints.json`
- Create: `tests/qgis_headless/bench_cross_filter_volumes.py`
- Test: `tests/unit/adapters/public_api/test_operations.py`

**Interfaces:**
- Produces :

```python
def cross_filter(source, targets, predicates=("Intersect",), buffer=0.0, coverage_min=0.0, operator=None,
                 selected_only=True, raster_selection=None, point_cloud_criteria=None, source_operator=None,
                 filter_source=False, footprint_resolution=None, max_pixels=None,
                 project=None, service=None, feedback=None,
                 source_features: Optional[Sequence] = None, centroid_targets: Sequence = ()) -> OperationReport: ...
```

- `source_features` : des `QgsFeature` ou des `QgsGeometry` d'une source vecteur. Donné, `selected_only` est ignoré et la sélection QGIS n'est ni lue ni changée. Liste vide : `report.error == "'<nom>' has no feature to use"`. Source non vecteur : `report.error == "source_features needs a vector source"`.
- `centroid_targets` : des couches (objets, identifiants ou noms) parmi `targets` ; chacune reçoit `TargetSpec(..., use_centroids=True)`. Une couche hors de `targets` : `report.error == "centroid target not among the targets: <nom>"`. Une cible de points est acceptée et testée par sa géométrie.
- L'outil d'agent `cross_filter` gagne `centroid_targets` : tableau de chaînes, 50 au plus.

Implémentation : nouveaux paramètres ajoutés après les paramètres existants pour préserver les appels
positionnels. Mesures et compatibilité consignées dans le suivi, section « Sources explicites, point
représentatif et volumes — tâche 7 ». Barrière franchie ; `SLOW_KEPT = 100000`.

- [x] **Step 1: Tests qui échouent** (avec les couches et le service factices de `test_operations.py`)

```python
def test_the_features_given_are_the_source_and_the_selection_is_left_alone():
    source = a_vector_layer("Zones", features=[f1, f2, f3], selected=[f3])
    report = operations.cross_filter(source, [target], source_features=[f1], service=recording)
    assert report.ok and recording.source_geometries == [f1.geometry()]
    assert source.selectedFeatureIds() == [f3.id()]

def test_no_feature_given_is_an_error_not_the_whole_layer():
    report = operations.cross_filter(source, [target], source_features=[], service=recording)
    assert report.error == "'Zones' has no feature to use" and recording.requests == []

def test_the_centroid_targets_ask_for_the_point_on_surface():
    operations.cross_filter(source, [cables, structures], source_features=[f1], centroid_targets=[cables], service=recording)
    assert {spec.layer_id: spec.use_centroids for spec in recording.requests[0].targets} == {
        cables.id(): True, structures.id(): False}

def test_a_centroid_target_must_be_a_target():
    report = operations.cross_filter(source, [cables], source_features=[f1], centroid_targets=[structures], service=recording)
    assert report.error == "centroid target not among the targets: Structures"
```

- [x] **Step 2: Lancer, voir l'échec.**
- [x] **Step 3: Implémenter** les deux paramètres jusqu'à l'API publique et l'outil d'agent.
- [x] **Step 4: Lancer** — `python3 -m pytest -q tests/unit/adapters/public_api tests/unit/agent -p no:cacheprovider` : PASS ; `check_agent_tools.py` : même compte qu'avant.
- [x] **Step 5: Mesurer les volumes.** Écrire `bench_cross_filter_volumes.py` : dans le PostGIS du banc Docker (voir la mémoire du projet sur les tests PostGIS), une table de 200 000 points et trois polygones source qui en gardent 10 000, 50 000 et 100 000 ; pour chacun, chronométrer `cross_filter(..., source_features=[polygone])` puis un redessin complet de la couche filtrée ; imprimer une ligne `VOLUME kept=<n> filter=<s> redraw=<s>`. Même mesure sur un GeoPackage.
- [x] **Step 6: La barrière.** Si à 50 000 entités gardées le filtre dépasse 5 s ou le redessin 2 s sur PostGIS : **s'arrêter ici**, rendre les trois lignes `VOLUME` à Simon et ne pas commencer la Tâche 8, car le moteur serait à revoir. Sinon, noter dans le message de commit le plus grand volume resté sous ces seuils : c'est `SLOW_KEPT` de la Tâche 9.
- [x] **Step 7: Commit** — `feat(api): cross_filter takes its source features and the targets tested by their centroid` (`b2e6a939e`, PR #765).

### Task 8: Le type `cross`, une liste qui filtre d'autres couches

**Files:**
- Create: `core/modules/cross.py`, `adapters/modules/rows.py`, `ui/widgets/cross_row.py`
- Modify: `core/modules/kinds.py` (inscription), `ui/widgets/row_controls.py` (inscription)
- Test: `tests/unit/core/modules/test_cross.py`, `tests/unit/adapters/modules/test_rows.py`, `tests/unit/ui/widgets/test_cross_row_qt.py`, `run_gui_smoke.py` (ensemble `modules`)

**Interfaces:**
- Consumes: `Kind`, `register` (Tâche 3) ; `layer_of` (Tâche 5).
- Produces :

```python
# core/modules/cross.py
CROSS = "cross"
MAX_CHOSEN, MAX_TARGETS = 200, 50
def make_cross(entry: Dict[str, Any], display: str = "", key: str = "", targets: Sequence[Dict[str, Any]] = (),
               predicates: Sequence[str] = ("Intersect",), buffer: float = 0.0) -> Dict[str, Any]: ...
def clean_cross(stored: Dict[str, Any], base: Dict[str, Any]) -> Optional[Dict[str, Any]]: ...
def summary_cross(row: Dict[str, Any], share_values: bool) -> Dict[str, Any]: ...
def fingerprint(subset: str) -> str: ...     # "" pour un filtre vide, sinon les 16 premiers caractères hexadécimaux de son sha1

# adapters/modules/rows.py
def create_row(modules, module_id: str, kind: str, layer: str = "", title: str = "", project=None,
               **args) -> Dict[str, Any]: ...    # résout les couches, lit dans la couche ce que le type demande, puis Kind.make
def chosen_features(row: Dict[str, Any], project=None) -> List[QgsFeature]: ...   # par la clé, 200 au plus, sélection intacte

# ui/widgets/cross_row.py
class CrossRow(QWidget):
    changed = pyqtSignal(dict)                 # la ligne avec son nouveau « chosen »
    def set_widget(self, row: Dict[str, Any]) -> None: ...
    def refill(self) -> None: ...              # relit la liste ; appelé quand le filtre de la couche source change
```

- Une ligne `cross` : `{"id", "kind": "cross", "layer_id", "layer_name", "title", "field": "", "on": True, "icon": "layers.png", "display", "key", "chosen": [], "targets": [{"layer_id", "layer_name", "centroid": False}], "predicates": ["Intersect"], "buffer": 0.0}`.
- `make_cross` refuse : aucune cible (`"A cross list needs at least one target layer."`), plus de 50 cibles, la couche source parmi ses cibles, un prédicat hors de `core.domain.api_requests.PREDICATES`, un tampon hors de `0..1_000_000`, pas de `key`.
- `create_row` pour `cross` : `key` est la clé primaire de la couche (refus `"<nom> has no unique key field: its features cannot be listed."` sinon) ; `display` vide prend le premier champ texte ; une expression `display` est vérifiée par `QgsExpression(...).hasParserError()` ; les cibles sont des couches vecteur du projet.
- `create_row` refuse, pour tout type de rôle `FIELD`, une seconde ligne sur le même champ de la même couche dans le même onglet : `"A row of this tab already filters {field!r} of this layer."`.
- `CrossRow` réutilise `QgsCheckableComboBoxFeaturesListPickerWidget` (`ui/widgets/custom_widgets.py:913`) : lui donner un `layer_props` minimal (`infos`, `exploring.multiple_selection_expression = display`), afficher repliée les libellés cochés sur une ligne et ouvrir la liste à la demande, sans sa hauteur minimale de 283 px (`:961-965`). L'onglet appelle `refill()` sur `WidgetsDriver.layer_changed` de la couche source.

- [x] **Step 1: Tests qui échouent**

```python
def test_a_cross_list_as_it_is_kept():
    row = make_cross({"id": "m1.w1", "kind": "cross", "layer_id": "zones", "layer_name": "Zones MRO", "title": "Zone MRO",
                      "field": ""}, display="name", key="id",
                     targets=[{"layer_id": "cables", "layer_name": "Cables", "centroid": True}])
    assert row["chosen"] == [] and row["predicates"] == ["Intersect"] and row["buffer"] == 0.0
    assert row["targets"] == [{"layer_id": "cables", "layer_name": "Cables", "centroid": True}]

@pytest.mark.parametrize("changes, said", [
    ({"targets": []}, "at least one target"),
    ({"targets": [{"layer_id": "zones", "layer_name": "Zones MRO", "centroid": False}]}, "own target"),
    ({"predicates": ["Near"]}, "predicate"),
    ({"buffer": -1}, "buffer"),
    ({"key": ""}, "key"),
])
def test_what_a_cross_list_refuses(changes, said):
    with pytest.raises(WidgetError, match=said):
        make_cross(BASE, **{**GOOD, **changes})

def test_more_than_200_chosen_are_cut_when_read_again():
    stored = dict(GOOD_ROW, chosen=list(range(300)))
    assert len(clean_cross(stored, BASE)["chosen"]) == 200

def test_the_fingerprint_of_a_filter():
    assert fingerprint("") == "" and len(fingerprint('"id" IN (1, 2)')) == 16
    assert fingerprint('"id" IN (1, 2)') != fingerprint('"id" IN (1, 3)')

def test_the_model_sees_what_a_cross_list_does_not_every_key():
    seen = summary_cross(dict(GOOD_ROW, chosen=[1, 2, 3]), share_values=False)
    assert seen["chosen"] == 3 and seen["targets"] == ["Cables"]

# test_rows.py (couches factices)
def test_one_filtering_row_per_field_of_a_layer_in_a_tab():
    modules = [a_module(rows=[a_range("m1.w1", layer_id="cables", field="longueur")])]
    with pytest.raises(WidgetError, match="already filters"):
        create_row(modules, "m1", "values", layer="Cables", field="longueur", project=a_project(cables))

def test_the_chosen_features_are_read_by_their_key_and_the_selection_stays():
    layer = a_vector_layer("Zones MRO", key="id", features=[{"id": 7}, {"id": 8}, {"id": 9}], selected=[9])
    features = chosen_features(dict(GOOD_ROW, layer_id=layer.id(), chosen=[7, 8]), a_project(layer))
    assert sorted(f["id"] for f in features) == [7, 8] and layer.selectedFeatureIds() == [9]
```

- [x] **Step 2: Lancer, voir l'échec.**
- [x] **Step 3: Implémenter** `cross.py`, `rows.py`, `cross_row.py`, les deux inscriptions.
- [x] **Step 4: Étapes du banc** (ensemble `modules`) : `modules: a cross list shows the features of its layer`, `modules: a search past 1000 features reads the whole layer`, `modules: ticking keeps the keys in the project`, `modules: the list follows the filter of its layer` (poser un filtre à la main sur la couche source : la liste ne montre plus que ce qu'il laisse), `modules: folded, the row is one line high`.
- [x] **Step 5: Vérifier** — tests unitaires ; `FM_ONLY=modules` sur `ltr` et `latest`.
- [x] **Step 6: Traduire**, puis **Commit** — `feat(modules): the cross list, features of a layer that filter other layers`

### Task 9: La barre de l'onglet — Filtrer, Défiltrer, l'historique, la ligne d'état

**Files:**
- Create: `core/modules/apply_plan.py`, `adapters/modules/runner.py`
- Modify: `ui/widgets/module_tab.py` (les boutons de `bar()`), `ui/controllers/modules_controller.py`, `ui/controllers/history_controller.py` (le nom d'une clé d'onglet dans la chronologie, autour de `:419-423`)
- Test: `tests/unit/core/modules/test_apply_plan.py`, `tests/unit/adapters/modules/test_runner.py`, `run_gui_smoke.py` (ensemble `modules`)

**Interfaces:**
- Consumes: `cross_filter(..., source_features, centroid_targets, service)` (Tâche 7) ; `chosen_features`, `fingerprint` (Tâche 8) ; `recomposed` (`core/agent/widgets.py:371`) ; `take_snapshot` (`adapters/qgis/coverage_layers/snapshots.py:569`) ; `CrossOperation`, `CrossFilterService` (`filtermate_core/domain/filter_state.py:113`, `core/services/cross_filter_service.py:52`) ; `get_cross_filter_service()` (`:460`).
- Produces :

```python
# core/modules/apply_plan.py
@dataclass(frozen=True)
class Plan:
    cross: Tuple[Dict[str, Any], ...]             # les listes à lancer, dans l'ordre des lignes
    conditions: Mapping[str, Tuple[str, ...]]     # identifiant de couche -> conditions des lignes de champ de l'onglet
    layers: Tuple[str, ...]                       # toute couche que le clic peut changer
def plan(module: Dict[str, Any], quote_field: Quote, quote_value: Quote) -> Plan: ...
def status(module: Dict[str, Any], subsets: Mapping[str, str]) -> str: ...   # "none" | "applied" | "changed"

# adapters/modules/runner.py
SLOW_KEPT: int                                    # le volume mesuré à la Tâche 7
@dataclass
class RunReport:
    done: Dict[str, str]                          # identifiant -> nom des couches changées
    skipped: Dict[str, str]                       # nom -> raison
    error: str
    applied: Dict[str, Dict[str, Any]]            # le nouvel « applied » de l'onglet
def apply(module: Dict[str, Any], project=None, feedback=None) -> RunReport: ...
def unfilter(module: Dict[str, Any], project=None) -> RunReport: ...
def undo(module_id: str, project=None) -> RunReport: ...
def redo(module_id: str, project=None) -> RunReport: ...
def can_undo(module_id: str) -> bool: ...
def can_redo(module_id: str) -> bool: ...
```

- `plan` : une ligne compte si `on` est vrai, que son type est connu et qu'elle a quelque chose à dire (une liste `cross` avec au moins une clé cochée ; une ligne de champ dont `condition` n'est pas vide). `layers` = cibles des listes ∪ couches des lignes de champ ∪ couches de `applied`.
- `apply`, dans l'ordre : refuser si `busy_reason()` (`operations.py:236`) ou si une couche de `plan.layers` est en édition (rien n'est alors appliqué) ; instantané de chaque couche ; chaque liste `cross` par `cross_filter(..., operator=None, service=<un CrossFilterService() à part>)` ; puis pour chaque couche `recomposed(filtre courant, before=applied[couche]["conditions"], after=plan.conditions[couche])`, écrit comme `apply_layer` l'écrit (`adapters/agent/agent_widgets.py:136-166`) ; instantané de chaque couche ; une seule `CrossOperation(history_key(id), changes=…, description="tab " + titre)` poussée dans `get_cross_filter_service().history` ; `applied` = `{couche: {"print": fingerprint(filtre lu sur la couche), "conditions": [...]}}` pour toute couche que l'onglet filtre maintenant.
- `unfilter` : pour chaque couche de `applied` dont l'empreinte tient encore : filtre vidé si elle était la cible d'une liste, sinon `recomposed(courant, before=conditions, after=())`. Une étape d'historique, `applied` vide. Les réglages des lignes ne changent pas.
- `undo` / `redo` : `get_cross_filter_service().undo(history_key(id))` / `.redo(...)` ; les couches que le service a laissées (`last_skipped`) vont dans `skipped`.
- Barre : quatre boutons, icônes `filter.png`, `undo.png`, `redo.png`, `unfilter.png`, infobulles `"Filter"`, `"Undo"`, `"Redo"`, `"Unfilter"` ; noms d'objet `pushButton_module_filter`, `_undo`, `_redo`, `_unfilter`. Annuler et Rétablir activés selon `can_undo` / `can_redo`.
- Ligne d'état : `"Filter applied · {count} layer(s)"`, `"The layers no longer carry this filter"`, rien pour `"none"` ; un refus ou un échec en erreur ; après Annuler avec des couches laissées : `"Left as they are: {names}"`.
- Avant de lancer, si une cible a plus de `SLOW_KEPT` entités : une bulle `"This may take a while on {names}. Filter?"` avec `"Filter"` et `"Cancel"`.
- Le calcul tourne sans figer l'interface, avec progression et annulation, comme `_run_task` (`operations.py:305`).
- Dans la chronologie du dock, une clé `filtermate_module:<id>` porte le titre de l'onglet. Un clic sur cette entrée annule l'étape de l'onglet ou ne fait rien, sans lever d'exception.

- [x] **Step 1: Tests purs qui échouent**

```python
def test_the_rows_that_count_in_their_order():
    module = a_module(rows=[
        a_cross("m1.w1", chosen=[7], targets=["zones_pop", "cables"]),
        a_cross("m1.w2", layer_id="zones_pop", chosen=[], targets=["cables"]),      # rien de coché : ignorée
        a_range("m1.w3", layer_id="cables", field="longueur", low=10, high=50),
        a_values("m1.w4", layer_id="cables", field="etat", on=False),                # décochée : ignorée
        {"id": "m1.w5", "kind": "from_the_future"},                                   # inconnue : ignorée
    ])
    made = plan(module, qf, qv)
    assert [row["id"] for row in made.cross] == ["m1.w1"]
    wanted = condition(module["rows"][2], qf, qv)            # core.agent.widgets.condition, inchangée
    assert wanted and made.conditions == {"cables": (wanted,)}
    assert set(made.layers) == {"zones_pop", "cables"}

def test_the_layers_filtered_before_are_still_looked_at():
    module = a_module(rows=[], applied={"structures": {"print": "abc", "conditions": []}})
    assert plan(module, qf, qv).layers == ("structures",)

def test_the_status_follows_the_layers():
    module = a_module(applied={"cables": {"print": fingerprint('"id" IN (1)'), "conditions": []}})
    assert status(a_module(), {}) == "none"
    assert status(module, {"cables": '"id" IN (1)'}) == "applied"
    assert status(module, {"cables": ""}) == "changed"
    assert status(module, {}) == "changed"            # la couche n'est plus dans le projet
```

- [x] **Step 2: Lancer, voir l'échec ; implémenter `apply_plan.py` ; relancer : PASS.**
- [x] **Step 3: Tests du lanceur qui échouent** (couches, service et historique factices)

```python
def test_one_click_is_one_step_of_history():
    report = runner.apply(a_module(rows=[a_cross("m1.w1", chosen=[7], targets=["cables", "structures"]),
                                         a_range("m1.w2", layer_id="cables", field="longueur", low=10, high=50)]), project)
    assert set(report.done) == {"cables", "structures"}
    assert [op.source_layer_id for op in dock_history.undo_stack("filtermate_module:m1")] == ["filtermate_module:m1"]
    assert set(report.applied) == {"cables", "structures"}

def test_a_layer_being_edited_stops_everything():
    cables.startEditing()
    report = runner.apply(module, project)
    assert "Cables" in report.error and report.done == {} and cables.subsetString() == ""

def test_a_row_whose_layer_is_gone_is_skipped_and_named():        # Review Focus 2
    report = runner.apply(a_module(rows=[a_cross("m1.w1", layer_id="gone", layer_name="Zones", chosen=[7],
                                                 targets=["cables"])]), project)
    assert report.skipped == {"Zones": "Its layer is no longer in the project."} and report.done == {}

def test_unfilter_leaves_what_the_tab_no_longer_owns():
    applied = runner.apply(module, project).applied
    cables.setSubsetString('"etat" = 1')                            # refiltrée à la main
    report = runner.unfilter(dict(module, applied=applied), project)
    assert cables.subsetString() == '"etat" = 1' and structures.subsetString() == ""
    assert report.applied == {}
```

- [x] **Step 4: Implémenter `runner.py`, la barre et la ligne d'état ; ajouter au banc :**
  - `modules: Filter narrows the targets of a cross list`, `modules: a target asked by its centroid keeps what its point on surface says`
  - `modules: a range row of a target holds after the cross list` (la condition est dans le filtre de la cible avec la liste de clés)
  - `modules: two cross lists, the lower one narrows the targets they share` (une ligne MRO puis une ligne POP : les cibles communes gardent ce que la POP garde)
  - `modules: one step in the timeline of the dock, named after the tab`
  - `modules: Undo puts every layer back, Redo applies again`
  - `modules: a target filtered by hand is left by Undo and named` *(Review Focus 3)*
  - `modules: Unfilter clears the targets, the rows keep their settings`
  - `modules: the status says the layers no longer carry the filter` (après un filtre posé à la main)
  - `modules: reopened, the tab says its filter is applied` (enregistrer, rouvrir le projet)
  - `modules: deleting a tab removes its filter`
- [ ] **Step 5: Vérifier** — tests unitaires ; `FM_ONLY=modules` sur `ltr` et `latest` ; `run_gui_smoke.py` entier : mêmes comptes pour le reste.
- [x] **Step 6: Étape du banc `modules: the project is closed while a filter runs`** — fermer le projet pendant le calcul : pas d'exception dans le journal, aucune couche du nouveau projet touchée. *(Review Focus 1)*
- [x] **Step 7: Traduire**, puis **Commit** — `feat(modules): the bar of a custom tab filters, unfilters and undoes`


Validation globale : les mêmes sept contrôles d’interface échouent sur la référence et sur cette reprise,
avec le même watchdog de douze minutes ; voir le suivi. L’étape 5 reste ouverte.

### Task 10: Le type `action` et le registre des opérations

**Files:**
- Create: `core/modules/operations.py`, `adapters/modules/run_operation.py`, `ui/widgets/action_row.py`
- Modify: `core/modules/kinds.py`, `ui/widgets/row_controls.py` (inscriptions)
- Test: `tests/unit/core/modules/test_operations.py`, `tests/unit/adapters/modules/test_run_operation.py`, `run_gui_smoke.py` (ensemble `modules`)

**Interfaces:**
- Produces :

```python
# core/modules/operations.py
@dataclass(frozen=True)
class Operation:
    name: str
    icon: str
    label: str                                   # texte du bouton, source anglaise
    needs: Tuple[str, ...]                       # paramètres exigés parmi "layers", "favorite", "format", "folder"
OPERATIONS: Mapping[str, Operation]
def make_action(entry: Dict[str, Any], operation: str = "", layers: Sequence[Dict[str, Any]] = (),
                favorite: str = "", format: str = "GPKG", folder: str = "") -> Dict[str, Any]: ...
def clean_action(stored: Dict[str, Any], base: Dict[str, Any]) -> Optional[Dict[str, Any]]: ...
def summary_action(row: Dict[str, Any], share_values: bool) -> Dict[str, Any]: ...

# adapters/modules/run_operation.py
def run(row: Dict[str, Any], project=None, ask_folder: Optional[Callable[[], str]] = None) -> OperationReport: ...
```

| `name` | `icon` | `label` | `needs` | appelle |
|---|---|---|---|---|
| `clear_filters` | `unfilter.png` | `"Unfilter"` | `layers` | `operations.clear_filters` (`:865`) |
| `zoom` | `zoom.png` | `"Zoom"` | `layers` | l'emprise réunie des entités montrées, reprojetée dans le SCR de la carte |
| `apply_favorite` | `save.png` | `"Apply the favorite"` | `favorite` | `operations.apply_favorite` (`:1435`) |
| `export` | `export.png` | `"Export"` | `layers` | `operations.export_layers` (`:963`) ; dossier vide : `ask_folder()` au clic, annulé = rien |

- Une ligne `action` : `{"id", "kind": "action", "layer_id": "", "layer_name": "", "title", "field": "", "on": True, "icon", "operation", "layers": [{"layer_id", "layer_name"}], "favorite": "", "format": "GPKG", "folder": ""}`. Le bouton de gauche d'une ligne `action` n'est pas cochable ; `plan()` ignore ce type.
- `make_action` refuse une opération hors de `OPERATIONS`, un paramètre exigé absent, plus de 50 couches, un `format` hors de ceux de `export_layers`.
- Le résultat (ou le refus) va sur la ligne d'état de l'onglet.

- [ ] **Step 1: Tests qui échouent**

```python
def test_the_closed_list_of_operations():
    assert tuple(OPERATIONS) == ("clear_filters", "zoom", "apply_favorite", "export")

@pytest.mark.parametrize("args, said", [
    ({"operation": "run_python"}, "operation"),
    ({"operation": "zoom", "layers": []}, "layer"),
    ({"operation": "apply_favorite"}, "favorite"),
    ({"operation": "export", "layers": [L], "format": "EXE"}, "format"),
])
def test_what_an_action_refuses(args, said):
    with pytest.raises(WidgetError, match=said):
        make_action(BASE, **args)

def test_an_action_never_counts_in_a_filter():
    module = a_module(rows=[make_action(BASE, operation="zoom", layers=[L])])
    assert plan(module, qf, qv) == Plan(cross=(), conditions={}, layers=())

# test_run_operation.py
def test_an_export_with_no_folder_asks_and_a_cancel_does_nothing():
    report = run(make_action(BASE, operation="export", layers=[L]), project, ask_folder=lambda: "")
    assert report.done == {} and exported == []
```

- [ ] **Step 2: Lancer, voir l'échec.**
- [ ] **Step 3: Implémenter** le registre des opérations, `run`, `ActionRow` et les deux inscriptions.
- [ ] **Step 4: Relancer** les tests unitaires : PASS ; ajouter au banc `modules: an action button unfilters its layers` et `modules: an action button zooms to what its layers show` ; `FM_ONLY=modules` sur `ltr` et `latest`.
- [ ] **Step 5: Traduire**, puis **Commit** — `feat(modules): action buttons in a custom tab, from a closed list of operations`

### Task 11: L'agent crée, règle et retire des onglets

Reprise livrée pour `cross` et les quatre types historiques. Les paramètres du type `action`
restent à raccorder après la tâche 10 ; cette tâche ne doit pas être déclarée intégralement terminée.

**Files:**
- Modify: `core/agent/tool_catalog.py` (trois outils, schéma de `create_widget` `:402-419`), `ui/controllers/agent_chat_controller.py` (`_create_widget_tool` `:2775`, `_remove_widget_tool` `:2787`, inscription des handlers `:2105-2107`, libellés des appels `:4616-4618`), `adapters/agent/turn_effects.py` (`:947-950`, `:1301-1320`), `core/agent/request_context.py:34`, `core/agent/preoffer.py`, `core/agent/tool_index.py:117`, `core/agent/recipes.py:51`, `core/agent/example_prompts.py:154`, `tests/unit/agent/data/tool_constraints.json`
- Create: `skills/modules/SKILL.md`, `skills/modules/evals.json`
- Test: `tests/unit/agent/test_request_context.py`, `tests/unit/agent/test_modules_tools.py`, `tests/unit/adapters/test_agent_turn_lifecycle.py`, `tests/qgis_headless/check_agent_chat.py`

**Interfaces:**
- Consumes: `model`, `store`, `create_row`, `ModulesController.save`.
- Produces :

| Outil | Paramètres (`additionalProperties: false`) | Rend |
|---|---|---|
| `create_module` | `title` (1..24, requis), `place` (`top` \| `bottom`, défaut `bottom`), `icon` (un de `model.ICONS`) | `module`, `modules` |
| `set_module` | `module_id` (requis), `title`, `place`, `icon`, `position` (entier ≥ 0) | `module`, `modules` |
| `remove_module` | `module_id` (requis) | `modules` |
| `create_widget` | l'existant, plus `module`, les types `cross` et `action`, `display`, `targets` (1..50 noms), `centroid_targets`, `predicates`, `buffer`, `operation`, `layers`, `favorite`, `format`, `folder`, `position` | `widget`, `widgets` ou `module` |

```python
# core/agent/request_context.py
def modules_part(modules: Sequence[Any]) -> str: ...
# "Custom tabs of the project (data, made with create_module and create_widget): " + JSON court, "" sans onglet.
# Par onglet : id, title, place ; par ligne : id, kind, title, layer_name, on.
```

- `create_widget` sans `module` : comme aujourd'hui pour les quatre types ; pour un autre type, refus `"This kind lives in a custom tab: create one first (create_module), then pass its id as module."`.
- Les trois nouveaux outils et les paramètres ajoutés restent hors de `CORE` ; `chat_only=True` comme `create_widget`.
- Créer, régler ou retirer ne filtre aucune couche. `remove_module` sur un onglet dont le filtre est appliqué le retire d'abord, avec la garde des couches protégées que `_remove_widget_tool` applique déjà.
- Un tour qui a touché les onglets enregistre un effet `("modules", "", before, after)` et l'annulation du tour le remet, comme pour `"widgets"`.
- `skills/modules/SKILL.md` (même en-tête que `skills/dashboards/SKILL.md`, `plugin_min` = la version qui livrera ce lot) enseigne : connaître les couches (`describe_layer`), `create_module`, une ligne `cross` par niveau de zone du plus large au plus étroit, chaque niveau inférieur parmi les cibles du niveau supérieur, les couches du réseau en cibles, `centroid_targets` pour les lignes et polygones qui chevauchent deux zones, puis dire à l'utilisateur de cocher et de cliquer Filtrer. Ne jamais régler EXPLORING ni FILTERING pour ce besoin. Trois onglets au plus sans demande explicite.

- [ ] **Step 1: Tests qui échouent**

```python
def test_the_tabs_as_the_model_sees_them():
    text = modules_part([a_module(id="m1", title="Zones", rows=[a_cross("m1.w1", title="Zone MRO", layer_name="Zones MRO")])])
    assert text.startswith("Custom tabs of the project (data, made with create_module and create_widget): ")
    assert json.loads(text.split(": ", 1)[1]) == [{"id": "m1", "title": "Zones", "place": "bottom", "rows": [
        {"id": "m1.w1", "kind": "cross", "title": "Zone MRO", "layer_name": "Zones MRO", "on": True}]}]
    assert modules_part([]) == ""

def test_a_new_kind_without_a_module_is_refused_with_what_to_do():
    with pytest.raises(ToolFailure, match="create_module"):
        controller._create_widget_tool({"kind": "cross", "layer": "Zones MRO", "targets": ["Cables"]})

def test_the_new_tools_stay_out_of_the_core():
    assert not {"create_module", "set_module", "remove_module"} & families.CORE

def test_a_turn_that_made_a_tab_is_undone_with_it():
    recorder = a_turn_recorder(project)                        # comme le test des widgets du même fichier
    store.write_modules([make_module([], "Zones")], project)   # ce que create_module fait pendant le tour
    effects = recorder.finish()
    assert ("modules", "", "", dumps([make_module([], "Zones")])) in [effect[:4] for effect in effects]
    recorder.undo()
    assert store.read_modules(project) == []
```

(`a_turn_recorder` est la mise en place du test des widgets de `tests/unit/adapters/test_agent_turn_lifecycle.py`, qui vérifie déjà l'effet `("widgets", "", before, after)` : reprendre ses noms réels.)

- [ ] **Step 2: Lancer, voir l'échec ; implémenter ; relancer.**
- [ ] **Step 3: Mesurer le catalogue** — taille en octets des schémas d'outils avant et après (les tests de `tests/unit/agent` qui fixent le budget le disent) ; raccourcir les descriptions jusqu'à tenir dans le budget, sans le relever.
- [ ] **Step 4: `check_agent_chat.py`** — nouveaux scénarios : `create_module` puis `create_widget` `cross` ; l'onglet apparaît dans le dock ; rien n'est filtré ; annulation du tour : l'onglet disparaît. Même compte PASS pour le reste.
- [ ] **Step 5: Traduire**, puis **Commit** — `feat(agent): the agent makes custom tabs and their rows`

### Task 12: Guide, journal des changements, vérification d'ensemble

**Files:**
- Modify: `CHANGELOG.md`, la page du guide du site qui décrit les sections et les panneaux (`website/`, celle qui montre `img/guide/panels-*.png`), `docs/AGENT_MODE.md`
- Test: tous les bancs

- [ ] **Step 1:** `python3 -m pytest -q tests/unit -p no:cacheprovider` : aucun échec nouveau par rapport à `origin/main` d'avant le lot.
- [ ] **Step 2:** `run_gui_smoke.py` entier sur `release-3_22`, `ltr` et `latest` ; `check_agent_chat.py` et `check_agent_tools.py` sur `ltr`.
- [ ] **Step 3:** Un script sur le modèle de `tests/qgis_headless/check_favorites_travel.sh` : deux profils ouvrent le même `.qgz` ; un onglet créé par l'un est là chez l'autre ; une suppression aussi ; un onglet détaché chez l'un ne l'est pas chez l'autre.
- [ ] **Step 4:** Écrire la page du guide (créer un onglet par l'agent, s'en servir, le renommer, le déplacer, le supprimer) et l'entrée du `CHANGELOG.md` ; captures prises par le banc (`FM_GRAB_DIR`), jamais dans le QGIS de l'utilisateur.
- [ ] **Step 5:** `python3 scripts/i18n_check_qm.py`, puis `python3 scripts/publish_qgis.py --validate-only`.
- [ ] **Step 6: Commit** — `docs: custom tabs in the guide and the changelog`

---

## Lot 2 — des types de ligne en plus

Chaque tâche suit le même cycle : tests du type (sans Qt) qui échouent, implémentation dans un fichier du type sous `core/modules/`, contrôle sous `ui/widgets/`, les deux inscriptions, le fragment de schéma de `create_widget` et une ligne dans `skills/modules/SKILL.md`, une étape du banc `modules`, traductions, commit. Les conditions s'écrivent avec `quote_field` / `quote_value` et passent par `plan()` sans qu'il change.

### Task 13: `search`, une zone de texte

**Files:** Create `core/modules/search.py` (`make_search`, `clean_search`, `summary_search`, `condition_search`), `ui/widgets/search_row.py` ; Modify `core/modules/kinds.py`, `ui/widgets/row_controls.py`, `adapters/modules/rows.py`, le schéma de `create_widget`, `skills/modules/SKILL.md` ; Test `tests/unit/core/modules/test_search.py`, `run_gui_smoke.py` (ensemble `modules`).

- Ligne : `{…, "kind": "search", "field", "text": ""}` ; rôle `FIELD` ; icône `identify_alt.png` ; texte de 100 caractères au plus.
- Condition : rien si `text.strip()` est vide ; sinon l'expression QGIS `"<champ>" ILIKE '%<texte>%'`, le texte passé par `quote_value` après ajout des deux `%`.
- À vérifier au banc sur un GeoPackage, une table PostgreSQL et un Shapefile : la recherche de `woluwe` garde `MRO_WOLUWE_02`. Si un fournisseur refuse `ILIKE` dans son filtre, ce type écrit `LIKE` pour lui (le choix se fait dans l'adaptateur, pas dans `core/`).

```python
def test_a_search_says_nothing_when_empty_and_quotes_what_is_typed():
    assert condition_search(a_search(text="  "), qf, qv) == ""
    assert condition_search(a_search(field="code", text="wol'uwe"), qf, qv) == "\"code\" ILIKE '%wol''uwe%'"
```

### Task 14: `period`, deux dates

**Files:** Create `core/modules/period.py` (`make_period`, `clean_period`, `summary_period`, `condition_period`), `ui/widgets/period_row.py` ; Modify `core/modules/kinds.py`, `ui/widgets/row_controls.py`, `adapters/modules/rows.py`, le schéma de `create_widget`, `skills/modules/SKILL.md` ; Test `tests/unit/core/modules/test_period.py`, `run_gui_smoke.py` (ensemble `modules`).

- Ligne : `{…, "kind": "period", "field", "start": None, "end": None}` (dates ISO `AAAA-MM-JJ`) ; champ de type date ou date-heure exigé à la création ; icône `filter.png`.
- Condition : `"<champ>" >= '<start>'` et `"<champ>" < '<end + 1 jour>'`, l'une, l'autre ou les deux ; rien si les deux sont vides ; `start > end` : les deux sont échangées.
- Raccourcis du contrôle, qui écrivent des dates explicites : `"Today"`, `"Last 7 days"`, `"This month"`.

```python
def test_a_period_keeps_the_whole_last_day():
    row = a_period(field="date_pose", start="2026-01-01", end="2026-01-31")
    assert condition_period(row, qf, qv) == "\"date_pose\" >= '2026-01-01' AND \"date_pose\" < '2026-02-01'"
    assert condition_period(a_period(start=None, end=None), qf, qv) == ""
    assert condition_period(a_period(field="d", start="2026-03-01", end=None), qf, qv) == "\"d\" >= '2026-03-01'"
```

### Task 15: `choice`, une valeur parmi beaucoup

**Files:** Create `core/modules/choice.py` (`make_choice`, `clean_choice`, `summary_choice`, `condition_choice`), `ui/widgets/choice_row.py` ; Modify `core/modules/kinds.py`, `ui/widgets/row_controls.py`, `adapters/modules/rows.py`, le schéma de `create_widget`, `skills/modules/SKILL.md` ; Test `tests/unit/core/modules/test_choice.py`, `run_gui_smoke.py` (ensemble `modules`).

- Ligne : `{…, "kind": "choice", "field", "value": None, "chosen": False}` ; icône `filter.png`.
- Condition : rien tant que `chosen` est faux ; `"<champ>" = <valeur>` ; `"<champ>" IS NULL` pour la valeur nulle.
- Contrôle : une liste déroulante éditable avec complétion ; les valeurs se lisent sur la couche telle qu'elle est filtrée, 1000 au plus, et une saisie relance la lecture sur toute la couche, comme la liste d'EXPLORING. Une entrée `"(all)"` remet `chosen` à faux.

```python
def test_a_choice_filters_only_once_something_is_chosen():
    assert condition_choice(a_choice(field="commune", value="x", chosen=False), qf, qv) == ""
    assert condition_choice(a_choice(field="commune", value="Woluwe", chosen=True), qf, qv) == "\"commune\" = 'Woluwe'"
    assert condition_choice(a_choice(field="commune", value=None, chosen=True), qf, qv) == '"commune" IS NULL'
```

### Task 16: `summary`, les couches en un coup d'œil

**Files:** Create `core/modules/summary.py` (`make_summary`, `clean_summary`, `summary_summary`), `ui/widgets/summary_row.py` ; Modify `core/modules/kinds.py`, `ui/widgets/row_controls.py`, `adapters/modules/rows.py`, le schéma de `create_widget`, `skills/modules/SKILL.md` ; Test `tests/unit/core/modules/test_summary.py`, `run_gui_smoke.py` (ensemble `modules`).

- Ligne : `{…, "kind": "summary", "layers": [{"layer_id", "layer_name"}]}`, 1 à 12 couches ; rôle `SHOWS` ; icône `layers.png` ; bouton de gauche non cochable.
- Contrôle : une ligne par couche, `<nom>  <montrées> / <total>`. Le total se lit une fois par couche, filtre mis de côté, et se relit quand la source de la couche change ; « montrées » suit `WidgetsDriver.layer_changed`. Une couche absente : son nom et `—`.

```python
def test_a_summary_needs_layers_and_keeps_twelve():
    with pytest.raises(WidgetError, match="layer"):
        make_summary(BASE, layers=[])
    with pytest.raises(WidgetError, match="12"):
        make_summary(BASE, layers=[L] * 13)
```

### Task 17: `note`, le mode d'emploi de l'onglet

**Files:** Create `core/modules/note.py` (`make_note`, `clean_note`, `summary_note`), `ui/widgets/note_row.py` ; Modify `core/modules/kinds.py`, `ui/widgets/row_controls.py`, `adapters/modules/rows.py`, le schéma de `create_widget`, `skills/modules/SKILL.md` ; Test `tests/unit/core/modules/test_note.py`, `run_gui_smoke.py` (ensemble `modules`).

- Ligne : `{…, "kind": "note", "layer_id": "", "layer_name": "", "text"}` ; texte de 1 à 500 caractères, montré tel quel (texte brut, jamais interprété comme du HTML), avec retour à la ligne ; rôle `SHOWS` ; icône `identify_alt.png` ; bouton de gauche non cochable.

```python
def test_a_note_is_plain_text_within_500_characters():
    assert make_note(BASE, text="1. Choisissez la zone")["text"] == "1. Choisissez la zone"
    assert len(make_note(BASE, text="x" * 900)["text"]) == 500
    with pytest.raises(WidgetError):
        make_note(BASE, text="   ")
```

---

## Hors de ce plan

Le lot 3 (configurer un onglet à la main, créer un onglet sans l'agent) et le lot 4 (actions de couche QGIS créées par l'agent) sont esquissés dans le spec. Chacun demande son design court, approuvé par Simon, avant d'avoir son plan.
