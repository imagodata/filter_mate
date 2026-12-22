# La page des duos — plan (lot 4, PR 3)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** la page « + » des duos s'appelle « Add panels », son bouton dit combien de panneaux il crée, un ajout se
reprend par une ligne « N panels added · Undo », « Empty panel… » n'a plus de choix d'icône et la page perd « Build one
by hand ».

**Architecture:** le nombre se calcule sans lire les couches (`core/modules/ready_duos.panel_count`) ; la page le
demande au contrôleur par une fonction (`ReadyDuosPage.counter`). `ReadyDuos.create` garde ce qu'il a fait (panneaux,
relations, réglages de FILTERING avant/après) dans un `Made` ; `_add` en tire la ligne Annuler (`offer_undo`, comme
`ui/controllers/link_undo.py`) au-dessus de l'onglet du premier panneau.

**Spec:** `docs/superpowers/specs/2026-12-22-creation-simplifiee-panneaux-design.md`, sections « Panneaux proposés pour
le projet… », « Panneau vide… », « Autour » (Annuler), « Découpage » 3.

## Global Constraints

- Chaînes en anglais dans le code, traduites dans les 34 catalogues (skill i18n-pipeline), guillemets français avec
  U+00A0.
- Annuler supprime les panneaux faits, les relations écrites et les réglages de FILTERING écrits, « tant que rien
  d'autre n'a changé depuis ».
- Le bouton de l'agent reste sur la page (« Inchangé »).
- Banc QGIS LTR et QGIS 4, archive validée, fusion sur le dépôt privé.

## Review Focus

- Un panneau fait puis modifié (un widget ajouté, renommé) : Annuler refuse et le dit, rien n'est supprimé.
- Un réglage de FILTERING changé par l'utilisateur après l'ajout : Annuler ne le récrit pas.
- Une relation écrite par l'ajout puis changée par l'utilisateur : Annuler ne la retire pas (`still_added`).
- Annuler pendant un filtrage ou une session d'édition : `Later`, la ligne garde « Undo ».
- Un duo de l'offre qui ne se fait pas (`whole` faux) : le bouton a annoncé plus que fait ; la ligne dit le vrai
  nombre.

---

### Task 1: le nombre de panneaux sur le bouton, le titre, sans « Build one by hand »

**Files:** `core/modules/ready_duos.py`, `ui/widgets/ready_duos_page.py`, `ui/controllers/ready_duos.py`,
tests `tests/unit/core/modules/test_ready_duos.py`, `tests/unit/ui/widgets/test_ready_duos_page_qt.py` (nouveau).

**Interfaces:**
- Produces: `ready_duos.panel_count(duos: Sequence[Duo], form: str) -> int` — `SINGLE` 1 par duo ; `ABOVE` 1 par duo
  dont `native_filter(duo)` n'est pas None, 2 sinon ; `DUO`, `APART` et toute autre forme 2 par duo.
- Produces: `ReadyDuosPage.counter: Optional[Callable[[int, bool, str], int]]` (rang, case cochée, forme) ; le bouton
  dit « Add {} panels », « Add the panel » pour 1, « Add » sans `counter` ou pour 0.

- [ ] Tests : `test_the_count_of_panels_follows_the_form` (core), `test_the_button_says_how_many_panels_it_adds`
  (change d'offre, de forme, de case), `test_the_page_is_add_panels_without_build_by_hand` (titre, pas de
  `pushButton_ready_duos_hand`, « Something else? » caché avec l'agent).
- [ ] RED, puis code : `panel_count` ; page : titre `_tr("Add panels")`, `self.hand` et `by_hand` retirés, le libellé
  « Something else? » suit la visibilité de l'agent, `_can_add` écrit le texte du bouton, les formes appellent
  `_can_add` ; contrôleur : `page.counter = lambda rank, confirmed, form: ready_duos.panel_count(
  self._offers[rank].made(confirmed), form)`, `_by_hand` retiré.
- [ ] GREEN, commit.

### Task 2: la ligne « N panels added · Undo »

**Files:** `ui/controllers/ready_duos.py`, `ui/controllers/choice_follower.py`, test
`tests/unit/ui/widgets/test_ready_duos_show_qt.py`.

**Interfaces:**
- Produces: `ReadyDuos.made(duos, found, form) -> Made` (ce que `create` faisait), `create` renvoie `made(...).uppers`
  (appelants inchangés : la carte de l'agent).
- `Made`: `uppers`, `new` (modules faits, tels que sauvés), `links` (`[(link, relation_id)]` écrits), `filtering`
  (`{layer_id: (avant, écrit, carried_avant)}` pour les clés écrites).
- Produces: `ChoiceFollower.carried(layer_id) -> dict` (copie) et `ChoiceFollower.carry(layer_id, took: dict)`.
- Produces: `ReadyDuos.undo(made: Made) -> str` (vide quand repris ; `Later` pendant un filtrage ou une session ;
  « Nothing to undo: the panels changed since. » quand un panneau fait n'est plus tel que sauvé).

- [ ] Tests : `test_undo_takes_back_the_panels_the_links_and_filtering`, `test_undo_refuses_once_a_panel_changed`,
  `test_undo_leaves_a_filtering_option_the_user_changed`, `test_undo_waits_for_a_filter`,
  `test_add_offers_undo_over_the_first_panel` (texte « 2 panels added », « Panel added » pour 1).
- [ ] RED, puis code ; GREEN, commit.

### Task 3: « Empty panel… » sans icône

**Files:** `ui/dialogs/module_editor.py`, `ui/controllers/modules_controller.py` (`edit_module`), test
`tests/unit/ui/widgets/test_panel_workflow_qt.py`.

- La grille reste un enfant caché (`self.icon`, la copie garde l'icône de son panneau) ; plus de rangée « Icon ».
- Un panneau neuf (pas une copie) prend l'icône de son sujet (`icon_choice.panel_icon`) une fois fait, comme les
  panneaux des duos et de l'agent.
- [ ] Tests : `test_the_dialog_of_a_panel_asks_no_icon`, `test_a_new_panel_takes_the_icon_of_its_subject`. RED,
  code, GREEN, commit.

### Task 4: chaînes, banc, CHANGELOG

- [ ] Chaînes : « Add panels » (contexte de la page), « Add {} panels », « Add the panel », « {} panels added »,
  « Panel added », « Nothing to undo: the panels changed since. » ; i18n compilé, tests i18n.
- [ ] Banc `tests/qgis_headless/check_ready_duos.py` : titre, « Add 2 panels », ligne et Undo (panneaux partis,
  FILTERING remis), « Build one by hand » remplacé par l'entrée « Empty panel… » du menu, sans grille d'icônes.
  LTR et latest.
- [ ] CHANGELOG, spec « Fait (PR 3) », archive validée.
