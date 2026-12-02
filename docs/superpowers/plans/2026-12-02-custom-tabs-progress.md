# Reprise des onglets sur mesure — 2 décembre 2026

Plan : [2026-12-02-custom-tabs.md](2026-12-02-custom-tabs.md).
Conception : [2026-12-02-custom-modules-design.md](../specs/2026-12-02-custom-modules-design.md).

## État

- La conception et le plan ont été retrouvés dans `claude/custom-modules-design`, commit `f23228313`.
- Tâche 1 : implémentée dans `codex/custom-tabs-1-registry`, commit `c506aadc1`.
  Les sections du plugin sont définies une fois ; les anciennes constantes sont des vues vivantes.
  `parse_groups` accepte les séquences, car un appel existant lui transmet la nouvelle vue.
- Tâche 2 : implémentation dans `codex/custom-tabs-2-dynamic`, commits `f91924b22`, `6b3021581` et `87b1379fe`.
  Pages des deux piles dans `_pages`, ajout/retrait/déplacement, identité de la section ouverte par clé,
  icônes existantes, disposition des onglets personnalisés exclue des réglages du poste.
  Le scénario QGIS `FM_ONLY=custom_sections` vérifie le cycle complet.
- Tâche 3 : implémentée dans `codex/custom-tabs-3-factory`, worktree `codex-custom-tabs-3/filter_mate`,
  commit `04ac658e4`, depuis la dernière version de la tâche 2.
  `core/modules/kinds.py` décrit les types et `ui/widgets/row_controls.py` construit les contrôles.
  Les quatre types historiques sont partagés entre les cartes et les lignes autonomes ; le pilote des données
  reste dans le contrôleur de l'agent jusqu'à la tâche 4.
- Tâches 4–17 : non implémentées.
- Le registre est poussé et proposé en [PR #759](https://github.com/imagodata/filter_mate/pull/759),
  en brouillon tant que la vérification graphique complète reste ouverte. Aucune fusion à ce stade.

## Vérifications et limites

- Référence `main` (`f4dbce1f8`) : 3 069 tests passent dans `tests/unit/ui` et `tests/unit/test_dock_*.py`.
- Tâche 1 : 148 tests ciblés passent ; archive validée par `publish_qgis.py --validate-only`,
  y compris Bandit, detect-secrets, flake8, grammaire Python 3.8 et enums Qt.
  Suite d'interface : 3 076 passent et un test temporisé d'accueil échoue ; les 17 tests du fichier
  `test_agent_panel_welcome_facts_qt.py` passent à la relance isolée, sans modification.
- Référence QGIS LTR complète : 414 PASS, deux échecs du sélecteur d'EXPLORING après Undo/restauration,
  puis interruption par le watchdog de douze minutes. Ne pas présenter ce banc comme réussi.
- Tâche 2 : 388 tests ciblés passent, dont ceux du contrôleur de couverture.
  Son faux dock déclare maintenant explicitement l'absence de gestionnaire de sections ; un test
  couvre un onglet personnalisé avec un ancien index de FILTERING devenu obsolète.
- Banc des onglets personnalisés : une recherche de page encore limitée aux sections du plugin dans
  `_page_area` a été corrigée. Le second détachement après un déplacement haut/bas tentait de restaurer
  l'ancien emplacement du panneau Qt ; les panneaux personnalisés utilisent maintenant un emplacement neuf,
  conformément au choix de ne pas mémoriser leur disposition. `_share_room` résiste également à un Resize
  synchrone. Les deux règles ont des tests unitaires. L'instrumentation temporaire a été retirée.
- QGIS LTR et latest (Qt6) : les sections historiques et personnalisées passent ensemble,
  140 PASS, zéro échec sur chaque image.
- Archive de la tâche 2 validée, scans de sécurité compris ; lint du plugin : zéro constat.
- Un renommage pendant que l'onglet est détaché actualise aussi le titre du panneau et sa puce.
  Le cycle final étendu passe sur LTR et latest : 18 PASS, zéro échec sur chaque image.
- Suite d'interface finale : **3 082 PASS**, zéro échec (509 s), dans `tests/unit/ui`
  et `tests/unit/test_dock_*.py`.
- Archive finale validée par `publish_qgis.py --validate-only`, scans de sécurité compris.
- Les cases des bancs graphiques complets restent ouvertes : les succès ciblés ci-dessus ne les remplacent pas.

## Vérification de la fabrique — tâche 3

- Les 205 tests historiques de `test_widgets.py` et `test_agent_widgets_qt.py` passent sans modifier ces fichiers.
  20 tests supplémentaires couvrent les registres, les contrôles autonomes, leur réutilisation par les cartes,
  les descriptions invalides, la confidentialité des valeurs et le chargement de l'agent sans Qt ni QGIS.
- Les constructeurs sont aussi vérifiés lorsqu'ils sont appelés directement pour une ligne d'onglet.
  Les callbacks de validation, résumé et condition sont ceux du registre ; les quatre types de la sauvegarde
  `FilterMateAgent/widgets` et leurs signatures publiques sont conservés.
- Pour les bancs autonomes qui chargent `agent` comme paquet racine depuis `core/`, les deux façades utilisent
  le paquet voisin `modules`. Dans le plugin, les imports restent relatifs. Cette exception explicite conserve
  les scripts d'évaluation existants sans charger le `core/__init__.py` historique, qui dépend de QGIS.
- Schémas d'outils du chat : **75 914 octets avant et après, identiques** ; aucun budget augmenté.
- La nouvelle indication « Unknown kind in this version » est traduite dans les 34 catalogues,
  compilée et vérifiée avec QTranslator. Le contexte `AgentWidgets` conserve les traductions existantes.
  `row_controls.py` est déclaré dans `FilterMate.pro` pour les extractions futures.
- Suite élargie : **4 706 PASS, un échec temporisé déjà connu** dans
  `test_agent_panel_welcome_facts_qt.py::test_a_project_opening_does_not_redraw_the_requests_until_it_settles`.
  Le fichier repasse intégralement, **17/17**, en relance isolée sans modification.
  Les deux tests de serveur local sont exécutés hors du bac à sable, qui interdit l'ouverture de leur socket.
- Chat QGIS LTR : **655/655 avant et après**.
- Chat QGIS latest/Qt6 : **653/655** ; seuls deux contrôles du défilement des cartes échouent.
  La branche précédente, sans la fabrique, reproduit ces échecs en `FM_ONLY=card_view` (**93/96**).
  Le scénario ciblé des widgets sur la fabrique passe sous Qt6 : **136/136**.
  Ces erreurs de défilement ne sont pas déclarées corrigées par cette tâche.
- Lint du plugin : zéro constat. Archive finale validée par `publish_qgis.py --validate-only`,
  y compris grammaire Python 3.8, enums Qt, Bandit, detect-secrets et flake8.

## Suite

1. Reprendre les échecs du banc graphique complet et sa limite de douze minutes, puis achever cette vérification
   sur LTR et latest. Les deux PR restent en brouillon jusque-là ; aucune fusion effectuée par cette reprise.
2. Reprendre la tâche 4 : extraire le pilote des widgets hors du contrôleur de l'agent, avec plusieurs hôtes
   et un seul suivi de chaque couche. Partir de la branche `codex/custom-tabs-3-factory`.
3. Mettre à jour ce suivi et les cases du plan avec les résultats effectifs avant toute fusion.
4. Conserver la barrière de volume de la tâche 7 : aucune ligne `cross` avant la mesure PostGIS/GeoPackage.
