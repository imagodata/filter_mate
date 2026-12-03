# Reprise des onglets sur mesure — 2 décembre 2026

Plan : [2026-12-02-custom-tabs.md](2026-12-02-custom-tabs.md).
Conception : [2026-12-02-custom-modules-design.md](../specs/2026-12-02-custom-modules-design.md).

## État

### 3 décembre — création complète, configuration et glisser-déposer

- La création manuelle demande la configuration du premier widget dans le même formulaire, défilant pour
  rester utilisable sur un petit écran. Enregistrer reste désactivé tant que le titre et le widget ne sont pas
  valides ; la création et la première ligne sont enregistrées ensemble. Annuler ou une erreur de validation
  laisse le projet intact. Copier un onglet non vide reste possible.
- Les dimensions et icônes des boutons suivent la référence FILTERING et le profil actif, même dans un panneau
  détaché. Les lignes gardent leur hauteur naturelle, leurs titres peuvent se répartir sur plusieurs lignes et
  le réglage fit/fill reste commun. Le stylage général respecte les rails personnalisés.
- Les lignes se déplacent par leur bouton de rail ou leur titre. Bouton, widget, valeurs et état activé restent
  ensemble. Un indicateur marque la destination et le défilement accompagne les déplacements près des bords.
  Un survol de puce ouvre l'onglet destinataire ; déposer sur sa puce ajoute la ligne à la fin.
- Un transfert entre onglets attribue un identifiant du destinataire. Il refuse un panneau plein ou un champ
  déjà filtré dans ce panneau. Il conserve la propriété des filtres appliqués dans le panneau d'origine ; il ne
  filtre pas. Les retours d'un ancien projet, les opérations en cours et les projets non modifiables sont refusés.
  Les widgets source ne sont retirés qu'après la fin de la boucle Qt du glisser-déposer.
- Les puces d'onglets passent entre les rails supérieur et inférieur et les panneaux. Un panneau personnalisé
  conserve sa puce avec un seul onglet. Le banc de souris ajuste sa fenêtre à l'écran virtuel : une fenêtre de
  1 600 px sur Xvfb 1 280 px faisait atteindre une autre puce par la souris, sans défaut du dépôt de l'application.
- Validation : **1 346 tests ciblés PASS**, puis **171/171** après les tests supplémentaires des dépôts sur les
  puces et entre piles. Lint du plugin et grammaire Python 3.8 vérifiés. Parcours création, souris réelle et
  boutons partagés : **63/63 sous QGIS 3.44.15 LTR** et **63/63 sous QGIS 4.3.0/Qt6**. Le contrôle distinct des
  profils utilise également le changement de profil du contrôleur CONFIGURATION.

### 3 décembre — boutons d'origine et présentation commune

- À la demande de Simon, les onglets empruntent les instances d'origine de Filtrer, Annuler, Rétablir,
  Défiltrer et Comparer. Il n'y a plus de barre d'actions propre à chaque onglet ni de titre répété dans la page.
  Le contexte suit l'ouverture d'une section, le focus dans ses widgets et l'activation d'un panneau détaché.
- Le gestionnaire de barre existant place ces mêmes boutons en haut, en bas, à gauche, à droite ou sous la
  section active. Les panneaux détachés se les passent ; ils ne les copient pas. Les connexions existantes,
  les menus d'historique et Ctrl+Z/Ctrl+Y utilisent l'historique de l'onglet actif, ainsi que Comparer.
- Le rail, ses marges, son écart aux valeurs et le réglage fit/fill suivent FILTERING. Le défilement est celui
  du conteneur de section existant. Configurer reste accessible depuis le menu de la puce.
- Un déplacement haut/bas libère explicitement la page de son ancien QScrollArea avant le retrait de l'item :
  QToolBox conserve sinon ce conteneur jusqu'à DeferredDelete. Un aller-retour immédiat pouvait laisser deux
  conteneurs redimensionner la même page récursivement et faire tomber Qt. Un test Qt couvre cette libération.
  Une barre vide reste un layout à retirer, même si sa conversion en booléen par PyQt vaut False.
- Validation : **446 tests ciblés PASS**, puis **28/28** dans le fichier Qt après le dernier ajustement des
  lignes compactes ; lint, diff et grammaire Python 3.8 vérifiés. **88/88** dans le parcours complet des onglets
  sous **3.44.15 LTR** et **4.3.0/Qt6**. Les sections d'origine passent **128/128** sous LTR.
  Après le dernier ajustement, le parcours manuel et celui des boutons partagés passent **51/51 sous Qt6** ;
  le parcours manuel passe **20/20 sous LTR**, captures contrôlées dans `work/validation/custom-tabs/shared-*`.
- Le parcours complet sous QGIS 3.22 a rencontré une course de l'ancien moteur d'ajout de couches lors du
  changement de projet : la couche disparaît avant son dernier `id_of(layer)` dans `layer_management_task.py`.
  Ses 86 contrôles fonctionnels passent, mais le contrôle final des journaux échoue ; ce parcours n'est pas
  déclaré réussi. Le scénario isolé des actions partagées passe 36/36 sous 3.22, LTR et Qt6.

### 3 décembre — création et édition manuelles

- Le bouton `+` du rail inférieur crée un onglet vide ou une copie d'un onglet du projet, avec son nom,
  son icône et sa position. La création fonctionne sans AGENT. Une copie reçoit de nouveaux identifiants,
  sans filtre appliqué ni historique hérité.
- Configurer permet d'ajouter, modifier, monter, descendre et retirer les cinq types disponibles : plage,
  valeurs, liste spatiale, statistique et graphique. Le formulaire utilise les couches et les champs réels ;
  les listes spatiales règlent les cibles, les points représentatifs, les prédicats et le tampon.
- Le rail conserve les boutons et l'alignement de FILTERING. L'édition garde les bornes, les valeurs et
  les choix d'un widget dont la couche et le champ ne changent pas. Les conditions retirées restent suivies
  jusqu'au prochain Filtrer ou Défiltrer.
- Une empreinte optionnelle `applied_settings` du format 1 distingue les critères préparés des critères
  appliqués et suit Annuler/Rétablir. Retirer un onglet retire son historique, pour qu'un identifiant réutilisé
  n'hérite pas des anciennes opérations. Un changement de projet ferme les formulaires et refuse leurs retours.
- Fermer un éditeur relance les lectures : une fenêtre qui recouvrait le panneau pouvait laisser les
  indicateurs sur « — », car le panneau découvert ne reçoit pas de nouvel événement Show.
- Validation finale : **395 tests ciblés PASS**, lint sans constat, syntaxe Python 3.8 et diff vérifiés.
  **38 messages dans 34 langues**, soit **1 292 traductions compilées vérifiées avec QTranslator**.
  Parcours manuel du dock réel : **19/19** sous QGIS **3.22.16 sans AGENT**, **3.44.15 LTR** et
  **4.3.0/Qt6**. Les compteurs suivent le filtrage et le défiltrage d'un autre onglet.
  Le banc `check_modules_workflow.py` passe **36/36** sous LTR.
- Journaux finaux et captures dans `work/validation/custom-tabs/`. Les limitations historiques des bancs
  graphiques globaux décrites plus bas restent distinctes de ces validations ciblées.

### Lots précédents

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
- Tâche 5 fusionnée par la [PR #763](https://github.com/imagodata/filter_mate/pull/763), commit de fusion
  `b19ef640d`, après les quatre PR précédentes.
- Tâche 6 : implémentée dans `codex/custom-tabs-6-ui`, worktree `codex-custom-tabs-6/filter_mate`,
  depuis `main` (`b19ef640d`), commit `caf9ed6c2`, [PR #764](https://github.com/imagodata/filter_mate/pull/764).
  `ModuleTab` et `ModulesController` branchent les descriptions du projet sur les sections dynamiques
  et les contrôles partagés.
- Tâche 6 fusionnée dans `main` (`697d62e12`) par la PR #764.
- Tâche 7 : implémentée dans `codex/custom-tabs-7-volumes`, worktree `codex-custom-tabs-7/filter_mate`,
  depuis `main` (`697d62e12`), commit `b2e6a939e`, [PR #765](https://github.com/imagodata/filter_mate/pull/765).
  API de source explicite et point représentatif par cible, barrière de volume franchie.
- Tâches 8 et 9 : implémentées dans `codex/custom-tabs-cross-agent` ; validations ci-dessous.
- Tâche 11 : parcours agent implémenté pour `cross` et les quatre types historiques. Le type `action` et ses
  paramètres restent attachés à la tâche 10, non incluse dans cette reprise (ordre demandé : 8 → 9 → 11).
- Tâches 10 et 12–17 : restent à faire ; les validations globales ouvertes ne sont pas déclarées réussies.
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

## Pages, lignes et menus des onglets — tâche 6

- Un onglet par module, chargé sans AGENT, avec sa puce, son icône, son placement et sa page. Les menus
  de puce permettent de renommer, déplacer et supprimer avec confirmation, dans des bulles non modales.
  Les commandes des sections et le détachement restent disponibles.
- Colonne des boutons cochables de 32 px, même bande et mêmes couleurs que FILTERING ; contrôles construits
  par la fabrique et colonnes alignées par le même calcul. Le contenu défile dans un petit panneau, jusqu'à
  douze lignes. Décocher enregistre aussi la valeur encore en attente, puis désactive le contrôle.
- Les éditions sauvegardent le projet et gardent les contrôles inchangés en place. Elles n'appliquent aucun
  filtre à ce stade. Une couche absente désactive sa ligne ; un type inconnu reste affiché et conservé.
- Les références par nom sont résolues avant de fournir les lignes au pilote ; une couche retrouvée réactive
  sa ligne. Les noms ambigus ne sont jamais choisis arbitrairement.
- Un projet ouvert remplace les pages et les hôtes du précédent ; ses panneaux détachés et ses confirmations
  sont fermés. Une génération et l'identité de la page empêchent une ancienne édition de toucher le nouveau
  projet, même s'il réutilise `m1`. Le déchargement du dock nettoie le contrôleur avant le pilote.
- Les puces glissées dans un rail du dock ou d'un panneau écrivent leur ordre dans le projet. Un renommage
  garde la page et la saisie en cours ; un échec d'écriture restaure la description sauvegardée et montre l'erreur.
- Un test a révélé que le scan d'icônes du dock n'atteint pas les boutons d'une page détachée. Chaque onglet
  rafraîchit maintenant ses propres icônes à l'affichage et après un changement de style ou de palette,
  avec un timer Qt enfant de la page. Aucun filtre d'événements global n'est ajouté.
- Tests : les premiers échecs ont été vus avant les nouveaux modules. **177 tests ciblés** passent ;
  la suite d'interface/dock/i18n passe **3 220/3 220**. Les derniers cas de défilement et de thème sont
  vérifiés dans la suite finale dédiée : **14 tests de page/contrôleur**, plus les catalogues et les menus.
- LTR : les sections et lignes historiques, les sections dynamiques et les nouveaux onglets passent ensemble,
  **188/188**, puis le scénario sans AGENT passe **34/34**. Le helper de thème du banc dépendait de l'agent :
  le nouveau scénario utilise l'éditeur réel de CONFIGURATION, qui fonctionne aussi avec AGENT désactivé.
- Scénario final avec les icônes détachées : LTR **36/36 sans AGENT**, QGIS 3.22 **36/36 sans AGENT** ;
  Qt6 **35/35 avec AGENT, 36/36 sans AGENT**. Aucun échec, aucune erreur Python ni message critique du plugin.
- Les derniers contrôles ciblés passent **124/124** (page/contrôleur, catalogues, menus et pilote partagé) ;
  le fichier des pages et celui des catalogues repassent **23/23** après la dernière retouche du formulaire.
- Neuf chaînes nouvelles dans le contexte `Modules`, traduites et compilées dans les 34 catalogues ;
  **306 traductions compilées vérifiées avec QTranslator**. Les termes Renommer, Annuler et Supprimer
  reprennent ceux des catalogues existants. La chaîne de couche absente conserve son contexte `AgentChat`.
- Archive finale validée par `publish_qgis.py --validate-only`, y compris syntaxe Python 3.8, enums Qt,
  Bandit, detect-secrets et flake8. Les nouveaux fichiers et l'intégration empaquetés sont identiques au source.
- La vérification graphique globale déjà limitée par EXPLORING et le watchdog n'est pas déclarée réussie ;
  ces succès ciblés ne la remplacent pas. La fusion suit l'autorisation de Simon de livrer chaque lot validé.

## Sources explicites, point représentatif et volumes — tâche 7

- `operations.cross_filter` et l'API Python publique acceptent `source_features` (entités ou géométries) :
  elles remplacent la sélection sans la lire ni la modifier. Une liste vide est refusée avant le filtrage.
  Les paramètres sont ajoutés après les paramètres existants pour conserver les appels positionnels.
  L'API Python transmet aussi le service fourni par l'appelant, nécessaire à l'historique du futur runner.
- `centroid_targets` résout objets, identifiants et noms parmi les cibles effectives, puis active
  `TargetSpec.use_centroids` pour ces seules couches vectorielles. Une cible hors de la liste est refusée
  avant toute application. Les points sont acceptés et gardent leur géométrie.
- Précision de Simon : avec `Intersect`, tester le point représentatif de chaque cible distante dans la zone.
  Les géométries traversantes dont le point est dehors sont exclues ; celles dont le point est dedans
  peuvent rester traversantes. Les géométries affichées sont conservées. Les cas de lignes et de polygones
  sont vérifiés dans QGIS, ainsi que les sélections et l'API Python publique : **15/15** sur QGIS **3.22.16**,
  **3.44.15 LTR** et **4.3.0/Qt6**.
- Transmission de l'option par agent, MCP, REST et accesseur QGIS ; schéma borné à 50 références.
  La reprise dans FILTERING est omise pour cette option : son ancien transfert de réglages ne représente
  pas les choix par cible et montrerait des réglages différents de l'opération exécutée.
- Suite API publique/agent et tous les tests `tests/api` : **5 106 PASS** ; les trois nouveaux contrôles
  de transmission passent ensuite avec leurs fichiers et les contraintes de schéma : **262 PASS**.
  Le poids de `cross_filter` reste à **3 486 caractères**, sous sa limite inchangée de 3 500,
  grâce à une description raccourcie ; aucune contrainte historique n'est supprimée.
- Outils dans QGIS LTR, mêmes fixtures et même image avant/après : **359/362**, avec les trois mêmes
  échecs préexistants : refus `gdal:buffervectors`, chemin d'une archive Shapefile téléchargée et nombre
  de copies de ce téléchargement. Aucun nouveau contrôle en échec ; ce banc n'est pas annoncé vert.

Mesures du 2 décembre, `bench_cross_filter_volumes.py`, QGIS **3.44.15**, Python **3.14.4**.
PostGIS **16/3.4** jetable, sans port hôte, limité à 768 Mio ; aucune base utilisateur ouverte.
200 000 points EPSG:2154 dans chaque fournisseur, copie GeoPackage identique préparée avant filtrage.
Source explicite, sélection QGIS volontairement différente ; nouveau service par mesure, filtre remplacé.
Redessin complet par `QgsMapRendererSequentialJob`, 1 000 × 1 000, emprise fixe couvrant tous les points,
symbole cercle 2 mm, sans étiquettes. Chronométrage sans décompte préalable qui chaufferait le redessin.
La lecture exacte après les deux mesures vérifie les objets gardés : le comptage des métadonnées OGR
peut encore indiquer 200 000 après un filtre JSON alors que l'itération ne retourne que les objets filtrés.

| Fournisseur | Gardés | Filtre (s) | Redessin (s) |
| --- | ---: | ---: | ---: |
| PostGIS | 10 000 | 0,250023 | 0,071189 |
| PostGIS | 50 000 | 0,825631 | 0,245699 |
| PostGIS | 100 000 | 1,974554 | 0,332732 |
| GeoPackage | 10 000 | 0,169101 | 0,044143 |
| GeoPackage | 50 000 | 0,865927 | 0,192081 |
| GeoPackage | 100 000 | 1,269296 | 0,314851 |

**Barrière franchie** : PostGIS à 50 000 reste sous 5 s / 2 s. **`SLOW_KEPT = 100000`** pour la tâche 9 :
les deux fournisseurs restent sous les seuils à tous les volumes mesurés. Ce résultat local avec un symbole
simple ne garantit pas les mêmes délais avec d'autres machines, sources, étiquettes ou styles complexes.
Le script imprime les six lignes `VOLUME` et `GATE status=pass slow_kept=100000` ; il sort avec le code 2
si la barrière PostGIS échoue. Chaque exécution supprime son schéma aléatoire dans la base dédiée.
Le conteneur PostGIS jetable a été arrêté après les mesures. Archive validée par
`publish_qgis.py --validate-only` : grammaire Python 3.8, enums Qt, Bandit, detect-secrets et flake8.
Les neuf fichiers de production modifiés dans l'archive sont identiques au source vérifié.

## Suite

1. Conserver le suivi des échecs préexistants du banc graphique complet et de sa limite de douze minutes.
   Les fusions autorisées s'appuient sur les vérifications ciblées documentées ; le banc global n'est pas déclaré vert.
2. Le parcours 8 → 9 → 11 est livré pour `cross` et les quatre types historiques. Reprendre la tâche 10
   pour les boutons métier, puis les types supplémentaires et le guide de la tâche 12.
3. Valider chaque nouveau lot, mettre à jour ce suivi et les cases du plan, puis fusionner au fur et à mesure.
4. Réutiliser `SLOW_KEPT = 100000` pour l'avertissement de la tâche 9, en conservant le banc reproductible.

## Reprise : listes spatiales, barre et agent — tâches 8, 9 et 11

- `cross` est inscrit dans les registres de données et de contrôles, hors du tableau de bord historique.
  Une ligne conserve jusqu’à 200 clés et 50 cibles ; résolution par identifiant puis nom unique, validation
  des champs, de l’expression d’affichage, des prédicats et du tampon. La sélection QGIS reste intacte.
- Le contrôle réutilise le sélecteur d’EXPLORING et sa recherche au-delà des 1 000 premières lignes. Il se
  replie sur une ligne ; ses coches survivent aux recherches et aux changements du filtre source.
- Le lanceur applique les listes de haut en bas puis les conditions attributaires. Une opération produit
  une seule étape d’historique ; les boutons de l’onglet filtrent, défiltrent, annulent et rétablissent.
  Les couches en édition bloquent l’application ; une couche absente est nommée et ignorée.
- Les empreintes sont calculées sur les filtres effectivement lus après application. Annuler et Défiltrer
  laissent les couches modifiées depuis ; la ligne d’état les nomme. Supprimer l’onglet retire son filtre.
- Calcul spatial dans les workers existants, progression et annulation. Un changement de projet invalide
  les références et le retour du calcul. Les pages du projet suivant ne reçoivent aucun résultat ancien.
- `create_module`, `set_module`, `remove_module` et `create_widget(module=...)` créent les descriptions
  du projet, sans appliquer de filtre. Les suppressions respectent les couches protégées. Le contexte
  de l’agent décrit les lignes sans transmettre les valeurs cochées ; ses tours enregistrent les onglets
  pour Annuler/Rétablir et préservent les onglets modifiés depuis à la main.
- Compétence `modules`, trois cas d’évaluation dont un piège Python ; outils hors du noyau. Index mesuré :
  **5 532 → 5 589 caractères**, limite inchangée de 5 600. Schémas JSON : **76 079 → 79 110 octets** ;
  les limites de poids par outil restent inchangées. Les contraintes des anciens outils sont conservées.
- Six messages d’interface ajoutés dans les 34 langues, catalogues compilés. Vérification des contextes
  et du nombre de cas du banc : **49/49**. Le banc compte désormais 336 cas, dont 177 avec les compétences.
- Banc natif `check_modules_workflow.py` final : **33/33 sur QGIS 3.22, LTR et Qt6**, dont recherche complète, état du projet,
  filtre spatial et attributaire combiné, cascade de deux listes, annulation et fermeture pendant le calcul.
- Dock réel ciblé : **43/43 LTR**, **44/44 Qt6 avec AGENT désactivé**. Le parcours du chat avec fournisseur
  simulé passe sous Qt6 : **99/99**, création d’une ligne spatiale et conservation d’une édition manuelle comprises.
  Le passage LTR final passe également **99/99**, avec les libellés des nouveaux appels traduits.
  Aucun service d’IA payant sollicité.
- Suite unitaire : **14 608 PASS, 73 SKIP**, un avertissement de dépréciation existant ; contrôles Qt, modèle,
  pilote et poids des outils : **96/96**. Archive validée avec syntaxe Python 3.8, enums Qt, Bandit,
  detect-secrets et flake8.
- Banc graphique complet LTR comparé au même commit de départ `df31b0775`, mêmes image et fixtures :
  nouvelle version **555 PASS, 7 FAIL d’interface, 4 SKIP**, puis watchdog de douze minutes ; référence
  **538 PASS, les mêmes 7 FAIL, 4 SKIP**, puis le même watchdog. Aucun nouveau contrôle en échec.
  Les échecs concernent le sélecteur d’EXPLORING, les déplacements aléatoires et les mesures de panneaux ;
  la différence des comptes PASS dépend aussi du point atteint avant la limite. Le banc global reste rouge.
- Le champ optionnel `applied.spatial` conserve la nature du filtre après retrait d’une ligne : Défiltrer
  retire encore la partie spatiale, y compris si des conditions attributaires l’accompagnaient. Le schéma
  de projet reste en version 1 ; les données existantes se relisent sans ce champ. L’empreinte est un SHA-256
  tronqué à 16 caractères, calculé sur le filtre réellement tenu par la couche.
- Installation de l’archive vérifiée dans le profil Windows QGIS 4 `default`, sauvegarde horodatée à côté
  du profil ; configuration inchangée. Les **1 053 fichiers** sont vérifiés par empreinte. Les **33/33**
  contrôles du banc natif passent aussi avec le **QGIS 4.2.2 / Qt6 Windows** du poste, depuis le plugin installé.
  Le journal ouvert par la session QGIS existante reste en place ; aucun redémarrage forcé.

- Banc complet du chat : **654/655 sur LTR et Qt6**. Le contrôle du menu « Save project and layers » échoue
  sur les deux ; le même banc sur la référence `df31b0775` LTR reproduit exactement cet échec (**654/655**).
  Ce contrôle reste ouvert ; les scénarios ciblés des nouveaux onglets passent.
- Dernière retouche des libellés du chat : **21/21** tests de libellés, poids des outils et traductions,
  puis **99/99** du parcours agent ciblé LTR.
