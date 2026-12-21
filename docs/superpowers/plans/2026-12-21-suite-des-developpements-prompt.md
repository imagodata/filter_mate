# Prompt : suite des développements des panneaux (après le 21/12/2026)

Ce fichier est un prompt. Pour reprendre le travail, ouvrir une session Claude Code dans le dépôt et écrire :
« Lis `docs/superpowers/plans/2026-12-21-suite-des-developpements-prompt.md` et fais le lot N. »
Un lot par session ; le mettre à jour à la fin de chaque lot (section « État »).

---

## Ta mission

Tu reprends le chantier des panneaux de FilterMate (plugin QGIS, Python, QGIS 3.22 à 4.x) là où l'audit du
21/12/2026 l'a laissé. La conception est faite et décidée ; il reste à la coder, lot par lot, puis à traiter les
restes listés plus bas. Tu ne refais ni l'audit ni la conception : tu lis les documents, tu codes un lot, tu le
vérifies dans un vrai QGIS, tu le fusionnes, tu rends compte.

## À lire avant de toucher au code, dans cet ordre

1. `docs/superpowers/specs/2026-12-21-panneaux-roles-tableau-de-bord-widgets-design.md` : la proposition (rôles,
   dispositions, doublons, grille, catalogue), ses lots (§ 6) et **les sept décisions de Simon (§ 7)**.
2. `docs/audits/2026-12-21-panneaux-onglets-duos-ergonomie.md` : le rapport d'audit. Les axes A, B, C détaillent la
   création, la marge de boutons et le sélecteur « Une / Plusieurs » ; « Constats par zone » donne les défauts par
   leur code (O2, D3, F3, M2…) ; « Rejouer les scènes » dit comment relancer une reproduction.
3. Les notes de mémoire du projet (chargées à chaque session) : audit des panneaux du 21/12, journaux du 21/12,
   banc QGIS de la machine, dépôt privé, fusion au fur et à mesure, validation de l'archive.

## État au 21/12/2026 au soir (`main` du dépôt privé)

Fait et fusionné :

- Rapport d'audit (#78) et son lot 1, huit défauts graves (#81, #82, #85, #86).
- Proposition (#79) et ses décisions (#89). **Rien n'en est codé.**
- Journaux : `propose_panels` (#80), traces des refus PostgreSQL (#83), couche PostgreSQL mal enregistrée et faux
  « OGR (fallback) » (#91, #92), couleur de sélection (#88), tâche des couches hors du fil principal (#94).
- Clic sur une barre puis Filtrer sans effet quand deux relations joignent les deux mêmes couches (#95, test de
  suite #96) : les liens d'un même couple de couches sont maintenant une seule relation, suivie par l'un ou l'autre.

Simon n'a **pas encore dit de commencer** le premier lot de la proposition : sa demande de ce prompt vaut
préparation, pas départ. Demande-lui le feu vert en ouvrant la session, sauf s'il te donne le lot dans son message.

## Les lots, dans l'ordre décidé par Simon : 1, 2, 4, 3, 6, 5

Pour chaque lot : test qui échoue d'abord, code, contrôle dans un banc de `tests/qgis_headless/` (rouge sur un
export de `main`, vert avec le lot), QGIS LTR et QGIS 4.5, entrée de CHANGELOG, fusion. Un lot trop gros se coupe en
plusieurs PR ; chacune se fusionne dès qu'elle est vérifiée.

### Lot 1 — Marge de boutons alignée sur EXPLORING

- **But.** Un panneau « Explorer » porte la marge d'EXPLORING : mêmes quatre premiers boutons aux mêmes rangs (Zoom,
  Choisir sur la carte, Identifier ou Clignoter, Suivre), mêmes icônes et mêmes mots, bouton ⋯ au pied ; les boutons
  propres aux panneaux (Zone, Écrire dans une couche) viennent après. Axe B du rapport, § 1 de la proposition.
- **Où.** `core/modules/margin_tools.py` (boutons d'un panneau), `core/domain/exploring_tools.py` (ceux
  d'EXPLORING), `ui/widgets/module_tab.py` (règle d'affichage de la marge), `ui/controllers/panel_actions.py`.
- **À demander à Simon avant de coder** (non tranché) : le bouton « Sélection » d'EXPLORING est-il absent d'un
  panneau, ou remplacé par « Choisir sur la carte » au même rang ? La marge existe-t-elle dans un bloc de la fenêtre
  des panneaux (aujourd'hui absente, et tenue par `check_panels_window.py`) ?
- **Vérifier.** `check_panel_tabs.py`, `check_panels_window.py`, `check_window_actions.py` ; un contrôle nouveau qui
  compare l'ordre et les icônes des deux marges. Chaîne visible changée : 34 catalogues (skill `i18n-pipeline`).

### Lot 2 — Rôles déduits (Explorer · Filtrer · Lire)

- **But.** Le rôle se calcule à partir de `rows`, `place` et `duo`, sans changer le format du projet. Un panneau
  « Filtrer » (filtre spatial à cibles cochées) ne montre pas FILTERING sous lui ; un panneau qui choisit et filtre
  s'ouvre seul sur toute la hauteur ; dans un duo la marge est sur la moitié « Explorer », jamais en double.
- **Où.** Un module pur pour la règle (dans `core/modules/`, testé sans QGIS), puis `ui/layout/duo_view.py`,
  `ui/layout/native_duo.py`, `ui/controllers/modules_controller.py` (`above_filtering`, `set_mate`),
  `ui/layout/action_context.py` (à qui va le bouton Filtrer).
- **Attention.** Le bouton Filtrer sert le panneau qui possède la barre, sinon FILTERING, qui filtre depuis ce qui est
  choisi au-dessus (`ui/controllers/choice_follower.py`). Un projet de la 5.1 doit se relire tel quel.
- **Vérifier.** `check_panel_duos.py`, `check_duo_walk.py`, `check_panel_spatial_filter.py`, plus un contrôle par
  règle de la table des rôles.

### Lot 4 — Catalogue : fusions à l'affichage

- **But.** L'éditeur passe de 14 entrées à 8 : « Plage » (`range` + `period`), « Résultats » (`record` + `results`,
  bascule Liste · Fiche), « Chiffres » (`stat` + `summary`). Le projet garde les types actuels. Le « Filtre spatial »
  lit le choix du widget qui choisit déjà sur la même couche dans le panneau, sans second sélecteur. « Objet cliqué »
  et « Objets similaires » restent séparés.
- **Où.** `core/modules/kinds.py`, `ui/dialogs/module_editor.py`, `adapters/modules/rows.py`,
  `adapters/modules/chooser_rows.py`, `ui/widgets/spatial_row.py`, `adapters/agent/modules_tools.py` (l'agent crée
  encore un filtre spatial sous l'ancien nom `cross` : à finir ici).
- **Au passage** (relevé par la proposition) : deux « Valeurs de la zone » du même raster, l'une en valeur et l'autre
  en pente, sont jugées identiques (D10) ; `check_panel_inline_edit.py` attend « six types », sans doute périmé.

### Lot 3 — Menu « Rôle ▸ » et vignettes « Disposition ▸ »

- **But.** Une entrée « Rôle ▸ Explorer · Filtrer · Lire » cochée sur le rôle déduit, un rôle impossible grisé avec
  sa raison. Elle remplace « Déplacer en haut / en bas » et « Ouvrir avec FILTERING » ; « S'ouvre avec ▸ » ne garde
  que le choix du partenaire. Quatre vignettes (Seul, Sur FILTERING, Duo, Tableau de bord) dans la page « + » et
  dans le menu du panneau.
- **Dépend du lot 2.** La promotion écrit `place` et `duo` comme le font `above_filtering` et `set_mate`.

### Lot 6 — Tableau de bord en grille, mode « Modifier », tiroir

- **But.** La grille remplace les « zones » ; **les colonnes restent** (décision 3, contre la recommandation de n'en
  garder qu'une). Tuiles par widget, groupes au nom des panneaux sans « Haut / Bas », déplacement entre groupes,
  redimensionnement repris des zones, une seule barre d'actions. « Modifier » met toute la fenêtre en édition ; le
  formulaire d'un widget s'ouvre dans un tiroir à droite. Ensuite seulement : édition depuis la vue Relations.
- **Où.** La fenêtre des panneaux (`tests/unit/ui/widgets/test_panels_window_qt.py` en donne les entrées),
  `ui/layout/relations_view.py`. Un plan écrit (`docs/superpowers/plans/`) avant le code : c'est le plus gros lot.

### Lot 5 — Widget « Choisir » (Une · Plusieurs)

- **Conception d'abord**, à faire approuver par Simon : format (`pick` gagne un `mode`), lecture par une version qui
  ne le connaît pas, croisement avec les graphiques cliquables, sort de « Valeurs ». Axe C du rapport. Pas de code
  avant son accord.

## Restes, hors de ces lots

Petits lots indépendants, à prendre entre deux lots ou quand Simon le demande.

**Du rapport d'audit**

- Ses lots 2 (rangée d'onglets, O2 à O16), 3 (liens des duos, D3 à D15), 7 (fenêtre, F3 à F12, S2 à S9), 8 (session
  de mise en page, M2 à M14). Son lot 4 (création simplifiée, axe A) est à concevoir avec Simon avant le code.
- Ses décisions de fin de rapport que la proposition n'a pas tranchées : ordre des onglets (O8), création (axe A),
  fusion des jumeaux (D9), Annuler après la suppression d'un panneau (C6).
- Restes du lot 1 : la garde de zone (D2) ne couvre ni `set_module` de l'agent ni un widget glissé vers un autre
  panneau ; le refus est dit après la fin de la session ; « Not linked » dit aussi un lien défait.
- `run_gui_smoke.py` : quinze contrôles en échec sur `main` avant comme après le lot 1 (six « sizing », « agent
  undo: EXPLORING open alone… », huit étapes « modules »). À trier : étapes en retard sur le code, ou défauts réels.

**Des journaux du 21/12**

- Refus en rafale de tous les filtres PostgreSQL (« connexion perdue » alors que la base répond) : cause inconnue.
  **Reproduire avant de toucher à la reprise** (terminer le backend sous QGIS dans le banc PostGIS) ; #83 journalise
  ce que dit le fournisseur.
- `uniqueValues` lève sur un champ de dictionnaires ou de listes (json, hstore, tableau) : corrigé pour
  `propose_panels` seulement ; restent `adapters/modules/rows.py`, `chooser_fields.py`, `chooser_rows.py`,
  `ready_duos.py`, les outils de description et de style.
- L'expression d'affichage d'EXPLORING oscille (`represent_value("status")` jugée invalide à chaque changement de
  couche, `ui/controllers/exploring_controller.py`).
- `core/geometry/spatial_index.py` journalise « Successfully created spatial index » quand rien n'est créé.
- Un filtre lancé avec des cibles cochées mais sans prédicat ne filtre que la source, sans rien dire.

**Du correctif #95 (deux relations entre les mêmes couches)**

- Quand le choix d'un panneau ne sélectionne rien, Filtrer de FILTERING répond « Le widget de sélection a perdu
  l'entité » : message trompeur, à remplacer par un mot sur le choix du panneau (34 catalogues).
- Vue Relations : deux liens entre les mêmes cartes se dessinent l'un sur l'autre ; `relations_map.reach` allume des
  couches que le filtrage ne touche pas quand les liens forment une boucle (déjà vrai avant #95).
- L'union « début ou fin » n'est pas réglable : deux relations aux rôles différents entre les mêmes couches sont
  toujours suivies ensemble. À décider avec Simon si le besoin se présente.
- `Reading._groups` n'a pas de test sans QGIS ; le contrôle de vitesse de `check_facets.py` dépasse son délai sous
  QGIS 4.5 chargé, sur `main` aussi.

**Suite unitaire**

- La suite entière (`tests/unit`, environ 9 650 tests) a donné le 21/12, sur `main` après #92, 17 échecs et une
  erreur de collecte. L'erreur est dans `tests/unit/adapters/qgis/test_raster_alpha_band.py` ; des échecs sont dans
  `tests/unit/infrastructure/parallel/test_sequential_no_pause.py` ; la liste complète n'a pas été gardée. Ces deux
  fichiers passent quand on les lance seuls sur `main` : des tests qui dépendent de l'ordre. La comparaison de la
  suite entière avec l'état d'avant #91 n'a pas abouti (plus de 55 minutes sur la machine chargée). À refaire en
  gardant la liste, puis isoler le test qui pollue les autres.

## Règles de travail

- **Dépôt.** Tout se fait sur le dépôt privé (remote `private`, `gh … -R imagodata/filter_mate-private`), branches
  depuis `private/main`. Rien sur `origin` (public) sans demande de Simon. Pas de force-push.
- **Worktree.** Le checkout principal est partagé par plusieurs sessions : n'y lancer ni `checkout`, ni `pull`, ni
  `stash`, ni `reset`. Travailler dans son propre worktree, dans un dossier nommé `filter_mate`.
- **Vérifier.** La CI est coupée exprès : tout se vérifie en local. Tests unitaires (`python3 -m pytest -q tests/unit
  -p no:cacheprovider`), lint (`python3 -m flake8 --extend-exclude=tests,scripts,website,docs --count`), bancs QGIS
  sans écran (skill `qgis-headless-bench`, images `qgis/qgis:ltr` et `latest`). Une seule QGIS lourde à la fois sur
  cette machine ; un banc en échec sous charge se rejoue seul, et se compare à un export de `main` avant d'accuser
  le changement. Ne jamais lancer ni fermer le QGIS de Simon.
- **Fusionner au fur et à mesure.** Dès qu'un lot ou une PR est vérifié : `bash scripts/prepare_plugin_zip.sh` puis
  `python3 scripts/publish_qgis.py dist/filter_mate_v*.zip --validate-only` (plus de cinq minutes, en arrière-plan),
  pousser, ouvrir la PR, fusionner dans une commande à part (`gh pr merge N -R … --merge`), sans redemander. Les
  constats non bloquants d'une revue partent dans une PR de suivi.
- **Revue.** Avant un commit non trivial, une revue de correction indépendante (sous-agent `opus-reviewer`) ;
  l'exploration de plusieurs fichiers va à `haiku-scout`.
- **Compatibilité.** Qt5 et Qt6 (skill `pyqgis-qt-pitfalls`) ; un projet enregistré par la 5.1 se relit ; toute
  chaîne visible passe par les 34 catalogues.
- **Bases de l'utilisateur.** FilterMate ne crée pas d'index dans la base PostgreSQL de l'utilisateur à
  l'enregistrement d'une couche (demande de Simon du 21/12). Ne pas se connecter à ses serveurs ; demander avant de
  lire une copie locale de ses données.
- **Profil QGIS 4 de Simon.** N'y installer un build que sur sa demande, QGIS fermé, en lisant d'abord ce qui y est
  installé (note de mémoire « Mettre à jour le profil QGIS 4 »).
- **Sobriété.** Réutiliser un mécanisme existant plutôt qu'ajouter une option ou un bouton ; pas de doublon de
  panneau, de duo ni de widget (directions de Simon du 21/12).

## Compte rendu attendu en fin de lot

En français, court : ce qui est fusionné (numéros de PR), ce qui a été vérifié et dans quel QGIS, ce qui ne l'a pas
été, ce qui reste, et les questions pour Simon dans un dernier paragraphe à part. Puis mettre à jour la section
« État » de ce fichier et les notes de mémoire.
