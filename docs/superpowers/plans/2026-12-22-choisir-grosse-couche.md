# « Choisir » sur une grosse couche — plan de la PR 0

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** en mode « Une », le widget « Choisir » d'un panneau cherche dans une couche que les panneaux ne lisent pas
(plus de 20 000 entités, ou un compte que le fournisseur ne connaît pas), comme la liste d'une entité d'EXPLORING.

**Architecture:** le pilote des widgets (`ui/controllers/widgets_driver.py`) dit aujourd'hui `set_unread` à une liste
dont la couche n'est pas lue ; pour un `pick` en « Une » sur une couche vecteur lisible, il dit `set_searched`.
`PickControl` (`ui/widgets/pick_control.py`) remplace alors sa liste et ses flèches par un `QgsFeaturePickerWidget`
sur la couche, qui cherche en tapant, et garde la clé de l'entité choisie dans `chosen`, comme avant.

**Tech Stack:** Python 3, PyQGIS (`QgsFeaturePickerWidget`, `QgsFeatureRequest`), PyQt5/PyQt6, pytest, bancs QGIS en
Docker (`qgis/qgis:ltr`, `qgis/qgis:latest`).

**Spec:** `docs/superpowers/specs/2026-12-22-creation-simplifiee-panneaux-design.md`, section « Une grosse couche ».

## Global Constraints

- Aucun changement de format : `chosen` reste `[clé]`, `name` le texte du champ affiché.
- QGIS 3.22 à 4.x, Qt5 et Qt6 ; `QgsFeaturePickerWidget` importé tard (dans la méthode), comme
  `QgsFieldExpressionWidget` dans `PickControl`, pour que les tests donnent le leur.
- Pas de chaîne nouvelle : l'infobulle d'une liste de plusieurs non lue reste « This layer has too many features to
  list them. » (contexte `AgentWidgets`).
- `apply_feature_picker_fetch_limit` (`ui/widgets/custom_widgets.py`) avant `setLayer`, comme EXPLORING et le filtre
  spatial.
- Pas de lecture de toute la couche sur le fil principal : seules la requête d'une entité par sa clé
  (`setLimit(1)`, sans géométrie) et le modèle du sélecteur, qui lit en tâche, touchent la couche.

## Review Focus

1. Le sélecteur recharge son modèle quand il veut (source lente) et redit une entité vide : ce n'est pas un choix de
   l'utilisateur, le choix ne doit pas partir (le filtre spatial a le même garde, `spatial_row._picked`).
2. Une couche servie par un service web (WFS) : pas de recherche, `set_unread` comme aujourd'hui.
3. La couche devient lisible (un autre choix du panneau l'a réduite sous 20 000) : `set_options` rend la liste
   ordinaire, avec le choix.
4. « Plusieurs » sur une grosse couche : le champ de plusieurs dit qu'elle a trop d'entités, et « Une » retrouve la
   recherche.
5. La clé choisie n'est plus dans la couche : la recherche s'ouvre vide, le choix reste (le bandeau le dit), comme une
   liste ordinaire garde un choix laissé de côté.

---

### Task 1: le pilote dit `set_searched`

**Files:**
- Modify: `ui/controllers/widgets_driver.py` (`_show_chooser`, ~l. 892)
- Test: `tests/unit/ui/controllers/test_widgets_driver.py`

**Interfaces:**
- Produces: l'appel `host.show_read(row_id, "set_searched")` (sans valeur) pour un `pick` en mode « Une »
  (`choosers.mode_of(row) == choosers.SINGLE`) dont la lecture est `None` et dont la couche
  (`agent_widgets.widget_layer(row)`) n'est pas un service web (`classify_layer(layer).is_remote_service` faux) ;
  `set_unread` sinon, inchangé.

- [ ] **Step 1: tests qui échouent** — `test_a_list_of_one_on_a_layer_not_read_searches_it` : un hôte avec un
  `pick` (`key="id"`, `field="name"`), `facets.alone` qui rend `None` ; après `refresh_stats()`,
  `("m1.w1", "set_searched") in shown`. `test_a_list_of_several_or_a_web_service_is_still_not_read` : même chose
  avec `mode="multiple_selection"`, puis avec une couche distante → `set_unread`.
- [ ] **Step 2:** `python3 -m pytest -q -p no:cacheprovider tests/unit/ui/controllers/test_widgets_driver.py -k "searches or still_not_read"` → FAIL.
- [ ] **Step 3:** dans `_show_chooser`, avant `set_unread`, la branche ci-dessus (`show(row["id"], "set_searched")`).
- [ ] **Step 4:** même commande → PASS ; tout `test_widgets_driver.py` passe.
- [ ] **Step 5:** commit `feat(panels): a list of one on a layer too large to read searches it`.

### Task 2: `PickControl` cherche dans la couche

**Files:**
- Modify: `ui/widgets/pick_control.py`
- Test: `tests/unit/ui/widgets/test_chooser_controls_qt.py` (un faux `QgsFeaturePickerWidget` dans le module de test,
  sur le modèle de `FakeFeaturePicker` de `test_spatial_row_qt.py` : `featureChanged(object)`, `setLayer`,
  `setDisplayExpression`, `setAllowNull`, `setFeature`, `feature()`, une `QLineEdit` et un `QComboBox` enfants, et
  `pick(fid)` / `defer(feature)` pour simuler la main et le modèle)

**Interfaces:**
- Consumes: `show_read(row_id, "set_searched")` (Task 1).
- Produces:
  - `PickControl.set_searched() -> None` : passe en recherche ; `PickControl.searching: bool`.
  - `PickControl.picker` : le `QgsFeaturePickerWidget` (`None` avant la première recherche), objectName
    `mFeaturePickerWidget_widget_pick`, sur `layer_of(self.widget)`, `setDisplayExpression` du champ (`field` cité
    par `QgsExpression.quotedColumnRef`), `setAllowNull(True)`.
  - `set_options` et `set_unread` sortent de la recherche (liste ordinaire), `take_row` y reste.

- [ ] **Step 1: tests qui échouent**
  - `test_a_layer_too_large_is_searched_in_place_of_the_list` : `set_searched()` → `control.searching`,
    `control.picker` visible, `control.list`, `control.previous`, `control.next` cachés, les segments et « Affiché
    par » toujours là.
  - `test_a_feature_found_is_chosen_by_its_key_and_its_name` : la main (`picker.pick(fid)` après un press sur sa
    `QLineEdit`) → `told[-1]["chosen"] == [clé]`, `told[-1]["name"] == nom` (la clé et le nom lus sur l'entité
    entière, `layer.getFeature(fid)`).
  - `test_what_the_picker_says_by_itself_is_no_choice` : `picker.defer(None)` sans geste → `told == []`, `chosen`
    inchangé.
  - `test_the_list_comes_back_once_the_layer_is_read` : `set_searched()` puis `set_options(PLACES)` → plus de
    recherche, `list.currentText()` sur le choix.
  - `test_several_on_a_layer_too_large_says_so_and_one_searches_again` : en recherche, « Plusieurs » → le champ de
    plusieurs grisé, infobulle « This layer has too many features to list them. » ; retour à « Une » → recherche.
  - `test_the_chosen_feature_is_shown_in_the_search` : `chosen=[3]` à la construction, `set_searched()` →
    `picker.fid` est l'entité de clé 3 (requête par `key_expression`, `setLimit(1)`) ; clé absente → `picker` sans
    entité, `chosen` gardé.
- [ ] **Step 2:** `python3 -m pytest -q -p no:cacheprovider tests/unit/ui/widgets/test_chooser_controls_qt.py -k "searched or picker or layer_is_read or too_large or chosen_feature"` → FAIL.
- [ ] **Step 3:** implémenter dans `pick_control.py` :
  - `set_searched()`, `_build_picker()` (une fois), `_show_searched()` (l'entité de la clé choisie), `_found(feature)`
    (le choix, par `choose(self.widget, key, name)` puis `_emit`), `_touched()` (le garde de la main) ;
  - le garde : `_user_acted` passe à vrai sur un press ou une touche dans le sélecteur ou ses enfants (filtre
    d'événements), sur `activated` de son `QComboBox` et `textEdited` de sa `QLineEdit` ; `_found` ne prend rien
    sans lui, ni pendant `_loading`, puis le remet à faux ; une entité vide de la main vaut « Tout » ;
  - les flèches : celles du sélecteur (`QToolButton`), la précédente mise à gauche comme EXPLORING
    (`native_duo.ChoiceCard._arrows_around`) ;
  - `_fill` : en recherche et en « Une », le sélecteur seul sur la ligne du milieu ; en « Plusieurs », le champ de
    plusieurs grisé avec l'infobulle ; en « Expression », inchangé.
- [ ] **Step 4:** même commande → PASS ; tout `test_chooser_controls_qt.py` et `test_module_tab_qt.py` passent, sous
  PyQt5 et sous PyQt6 (`FILTERMATE_TEST_QT_BINDING=PyQt6` dans `qgis/qgis:latest`).
- [ ] **Step 5:** commit `feat(panels): a list of one searches a layer too large to read, as EXPLORING`.

### Task 3: banc QGIS et notes

**Files:**
- Create: `tests/qgis_headless/check_pick_search.py` (même harnais que `check_pick_several.py`)
- Modify: `CHANGELOG.md` (Unreleased), `docs/superpowers/specs/2026-12-22-creation-simplifiee-panneaux-design.md`
  (« fait (#…) » dans la section)

- [ ] **Step 1: le banc** — un GeoPackage de 25 000 points (`id`, `name` = `Place 00001`…), un panneau qui filtre à
  chaque choix, un `pick` (`key="id"`, `field="name"`) :
  1. « the list searches a layer too large to read » : `listed.searching` et `listed.picker.isVisible()` ;
  2. « a feature typed and chosen filters by it » : texte `Place 12345` tapé dans la ligne du sélecteur, l'entité
     choisie dans sa liste → `layer.featureCount() == 1`, `chosen == [12345]` ;
  3. « the arrows go to the next feature » : ▶ → une autre entité, une seule ;
  4. « another choice that leaves few features brings the list back » : une plage `id` 1–100 ajoutée → liste
     ordinaire, le choix gardé s'il y est ;
  5. « several says the layer is too large » ; 6. « no exception ».
  Avec `FM_PG` (comme `check_bbox_predicate.py`), la même chose sur une table PostgreSQL en `estimatedmetadata`.
- [ ] **Step 2:** lancer sur `qgis/qgis:ltr` puis `qgis/qgis:latest` (commande du docstring de
  `check_pick_several.py`, `QTWEBENGINE_DISABLE_SANDBOX=1` pour latest) → tous PASS. Prévenir l'autre session avant
  et après (un seul QGIS à la fois sur la machine).
- [ ] **Step 3:** CHANGELOG : « A list to choose one from searches a layer too large to read, as EXPLORING: type a
  name, the arrows go from one feature to the next. » ; la section de la conception marquée faite.
- [ ] **Step 4:** archive validée (`bash scripts/prepare_plugin_zip.sh` puis
  `python3 scripts/publish_qgis.py dist/filter_mate_v*.zip --validate-only`), revue `opus-reviewer` du diff, PR sur
  `imagodata/filter_mate-private`, fusion dans une commande à part.
