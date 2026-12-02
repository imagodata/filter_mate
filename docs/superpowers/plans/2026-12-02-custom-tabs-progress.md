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
- Tâches 3–17 : non implémentées. Le worktree `codex-custom-tabs-3/filter_mate` a été préparé,
  sans changement de code ; ne pas le considérer comme une fabrique fonctionnelle.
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

## Suite

1. Reprendre les échecs du banc graphique complet et sa limite de douze minutes, puis achever cette vérification
   sur LTR et latest. Les deux PR restent en brouillon jusque-là ; aucune fusion effectuée par cette reprise.
2. Reprendre la tâche 3 (registres des types et des contrôles), puis le pilote indépendant de l'agent.
   Mettre le worktree préparé pour cette tâche à jour depuis la branche de tâche 2 avant de l'utiliser.
3. Mettre à jour ce suivi et les cases du plan avec les résultats effectifs avant toute fusion.
4. Conserver la barrière de volume de la tâche 7 : aucune ligne `cross` avant la mesure PostGIS/GeoPackage.
