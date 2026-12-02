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
  est extrait à la tâche 4.
- Tâche 4 : implémentée dans `codex/custom-tabs-4-driver`, worktree `codex-custom-tabs-4/filter_mate`,
  commit `e8e823f36`, livrée par la [PR #762](https://github.com/imagodata/filter_mate/pull/762)
  après la [PR #761](https://github.com/imagodata/filter_mate/pull/761), toutes deux fusionnées.
  `WidgetsDriver` gère les hôtes, les connexions aux couches et les lectures ;
  `DashboardWidgetsHost` conserve le magasin et la bande AGENT existants.
- Tâche 5 : implémentée dans `codex/custom-tabs-5-model`, worktree `codex-custom-tabs-5/filter_mate`,
  depuis `main` après fusion des quatre lots précédents. Modèle pur dans `core/modules/model.py`,
  magasin indépendant dans `adapters/modules/store.py`.
- Tâches 6–17 : non implémentées.
- À la demande de Simon du 2 décembre (« continuer et merger au fur et à mesure »), les quatre PR validées
  sont fusionnées dans `main`, dans l'ordre : [#759](https://github.com/imagodata/filter_mate/pull/759),
  [#760](https://github.com/imagodata/filter_mate/pull/760), [#761](https://github.com/imagodata/filter_mate/pull/761),
  [#762](https://github.com/imagodata/filter_mate/pull/762). Référence obtenue : `0ef87eb89`.
  Chaque PR dépendante a été reciblée sur `main`, sans squash pour conserver l'ascendance de la pile.
  La CI ne fournit aucun contrôle ; les validations locales sont les résultats consignés ci-dessous.
  Les limites du banc graphique global restent ouvertes, indépendamment de ces fusions.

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

## Pilotage partagé — tâche 4

- Un pilote par dock, installé même avec AGENT désactivé ; l'API du plugin lui est transmise avant le panneau.
  Le chat inscrit son hôte seulement après une initialisation réussie et le désinscrit à sa fermeture.
  Le déchargement du dock nettoie le pilote entier, même sans panneau AGENT.
- Une seule série de connexions par couche, jusqu'au départ du dernier hôte. Les lectures des mêmes données
  sont partagées ; les plages lues entièrement restent propres à chaque couple hôte/widget.
  Les couches remplacées à identifiant égal, les projets ouverts et les éditions invalident les caches concernés.
- Les hôtes différés reçoivent les nombres et les barres, sans sauvegarde, filtrage ni réinterprétation de leurs
  réglages lors d'un changement externe du filtre. La bande historique continue d'appliquer immédiatement.
- Premier passage QGIS : un nettoyage via des `pyqtBoundSignal` conservés d'une couche déjà détruite provoquait
  un SIGSEGV. Le pilote conserve maintenant le propriétaire et le nom du signal ; il accède à nouveau au wrapper
  sip avant de déconnecter, ce qui lève une exception Python sûre si la couche est détruite. Même règle pour les
  signaux de la bande Qt. Un test de régression couvre ce cas ; le banc widgets LTR corrigé passe **136/136**.
- Les 14 tests dédiés couvrent le partage des connexions, les hôtes immédiats et différés, les caches,
  les couches détruites/remplacées, les projets et le nettoyage idempotent. Les tests de cycle de vie du chat
  et du dock vérifient aussi l'initialisation échouée, l'absence d'AGENT et la fermeture d'un seul hôte.
- Suite finale prévue par le plan, augmentée du fichier de déchargement du dock : **8 709 PASS, 11 SKIP**
  (267 s). Les serveurs locaux des tests sont exécutés hors du bac à sable.
- Chat QGIS LTR final : **655/655**, même compte que la branche précédente, sans erreur de couche supprimée.
  Un premier passage avait aussi échoué sur le défilement d'une question ; la relance complète passe et le
  contrôle isolé de la branche précédente passe **96/96**. Ce défilement n'a pas été modifié dans ce lot.
- QGIS latest/Qt6 final : widgets **136/136**, puis dock réel **18/18** en `FM_ONLY=custom_sections`
  (17 s, QGIS 4.3.0-Master), sans erreur Python ni message critique du plugin.
- Le texte d'erreur de couche conserve le contexte traduit `AgentChat` ; `widgets_driver.py` est déclaré dans
  `FilterMate.pro`. Aucun nouveau libellé à traduire ni format de projet modifié ; présence de la chaîne
  vérifiée dans les 34 catalogues.
- Archive vérifiée : le pilote empaqueté est identique au source ; `publish_qgis.py --validate-only` passe,
  avec grammaire Python 3.8, enums Qt, Bandit, detect-secrets et flake8.

## Modèle et magasin du projet — tâche 5

- Schéma `FilterMate/modules` version 1 : huit onglets, douze lignes par onglet, titres de 24 caractères,
  positions haut/bas, identifiants `mN` et `mN.wN`, icônes PNG existantes dans une liste explicite.
- Les lignes connues passent par le nettoyeur de leur type et reçoivent `on` et `icon`. Les lignes inconnues
  sont conservées sans ajouter ni retirer de clés, y compris leurs données imbriquées. Les éditions copient
  les données JSON ; aucune liste ni métadonnée partagée avec leur entrée n'est modifiée.
- Le magasin vérifie la version à chaque écriture ou suppression. Un format futur reste intact et en lecture
  seule ; un état identique ne réécrit pas le projet. Le magasin du tableau de bord AGENT est indépendant.
  Les références de couches utilisent l'identifiant, puis le nom seulement s'il est unique et valide.
- 37 nouveaux tests unitaires couvrent le modèle et le magasin (28 + 9) ; avec le registre existant,
  les deux répertoires prévus par le plan passent **50/50**. Les widgets historiques passent aussi **114/114**.
- Le banc `tests/qgis_headless/check_modules_store.py` passe **15/15** dans chacune des images QGIS 3.22,
  LTR (3.44.15) et latest/Qt6 (4.3.0-Master). Il vérifie de vrais fichiers `.qgz`, les réglages,
  les empreintes des filtres, les lignes inconnues, l'état propre du projet et le remplacement d'une couche.
- Suite élargie finale : **4 115 PASS** (modèle, magasin, agent, pilote partagé et contrôles Qt),
  avec les deux tests de serveur local exécutés hors du bac à sable qui bloque leur socket.
- Archive validée par `publish_qgis.py --validate-only`, y compris syntaxe Python 3.8, enums Qt, Bandit,
  detect-secrets et flake8. Les trois nouveaux modules empaquetés sont identiques au source.
- Ce lot ne branche pas encore d'onglet dans le dock et n'applique aucun filtre ; cela commence à la tâche 6.

## Suite

1. Conserver le suivi des échecs préexistants du banc graphique complet et de sa limite de douze minutes.
   Les fusions autorisées s'appuient sur les vérifications ciblées documentées ; le banc global n'est pas déclaré vert.
2. Reprendre la tâche 6 : pages des onglets, lignes, puces et menus, depuis `main` après la tâche 5.
3. Valider chaque nouveau lot, mettre à jour ce suivi et les cases du plan, puis fusionner au fur et à mesure.
4. Conserver la barrière de volume de la tâche 7 : aucune ligne `cross` avant la mesure PostGIS/GeoPackage.
