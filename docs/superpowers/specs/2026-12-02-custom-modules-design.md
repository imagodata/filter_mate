# Onglets sur mesure et fabrique de widgets — note de conception

Date : 2026-12-02 · Taille : projet en quatre lots (ce document conçoit les lots 1 et 2, esquisse les lots 3 et 4)

## Évolution demandée le 3 décembre

Simon demande le même fonctionnement et la même mise en page que les sections existantes, avec les
pushbuttons d'origine du dock synchronisés et sans doublons. Cette demande remplace ci-dessous le choix
initial d'une barre d'actions propre à chaque onglet et la limitation concernant Comparer. Les onglets
empruntent les instances originales de Filtrer, Annuler, Rétablir, Défiltrer et Comparer ; le contexte actif
détermine leur cible, leur historique et leur emplacement, y compris dans les panneaux détachés. La fabrique,
les descriptions du projet et l'historique propre à chaque onglet restent communs à l'édition manuelle et à l'agent.

Simon précise ensuite : adapter l'affichage à la configuration du panneau, exiger un premier widget configuré
avant de créer manuellement un panneau, et déplacer onglets, panneaux et lignes avec leurs pushbuttons par
glisser-déposer. La création manuelle enregistre ensemble l'onglet et sa première ligne. Les déplacements
conservent les valeurs préparées ; ils n'appliquent aucun filtre et ne transfèrent pas la propriété d'un filtre
déjà appliqué. Un onglet détaché garde sa puce pour les déplacements ultérieurs. Ces choix remplacent les
propositions initiales de création manuelle vide et de dimensions fixes des boutons de lignes.

## Intention

L'auteur d'un projet veut des onglets faits pour son métier, à côté d'EXPLORING, FILTERING et EXPORTING : par
exemple un onglet « Zones » où l'on choisit une zone MRO ou POP et où tout le réseau se limite à cette zone. Ces
onglets doivent être simples pour celui qui s'en sert, faciles à configurer, à déplacer et à supprimer, et
voyager avec le projet.

Aujourd'hui ce besoin n'a pas de réponse :

- Les widgets que l'agent crée (`create_widget`) ont quatre types figés (`range`, `values`, `stat`, `chart`),
  écrits en dur à trois endroits (`core/agent/tool_catalog.py:411`, `core/agent/widgets.py:30-31`, le `if/elif` de
  `ui/widgets/agent_widgets_strip.py:204-217`). Ils ne filtrent que leur propre couche, par condition sur un champ,
  et ne vivent que dans le panneau AGENT.
- Pour filtrer d'autres couches par géométrie, l'agent règle EXPLORING et FILTERING à la place de l'utilisateur.
  Ce réglage n'est pas un objet qu'on retrouve, et le mode centroïde lui est refusé
  (`adapters/public_api/panel_options.py:232-235`).
- Les sections du dock sont cinq clés écrites en dur ; rien ne permet d'en ajouter une à l'exécution.

Dans ce document, « module » et « onglet sur mesure » désignent la même chose ; « ligne » désigne un widget posé
dans un onglet.

## Décidé par Simon

- Un système de création de widgets avec une fabrique.
- Les modules sont à voir comme les onglets existants : des onglets sur mesure pour les besoins métier du projet.
- Enregistrés dans le projet. Faciles à créer, à configurer, à déplacer et à supprimer.
- Création par l'agent et à la main, sur la même description ; l'agent d'abord.
- Un onglet peut être en haut ou en bas du dock.
- Les actions, dans les deux sens : un bouton d'action dans un onglet, et des actions de couche QGIS que l'agent
  crée.
- Les boutons réutilisent les icônes des boutons existants du plugin.

## Objectifs

- Un onglet sur mesure a sa puce à son nom, s'ouvre, se replie, se réordonne et se détache en panneau comme
  FILTERING ou EXPORTING.
- Dedans, des lignes comme celles de FILTERING : à gauche un bouton à icône qui se coche, à droite le contrôle.
- Sa barre d'actions (Filtrer, Annuler, Rétablir, Défiltrer) agit sur lui.
- On s'en sert, on le renomme, on le déplace et on le supprime sans l'agent : sans fournisseur d'IA, section AGENT
  désactivée.
- Ajouter un type de ligne, c'est ajouter une entrée à un registre.
- Un nouveau type : une liste des entités d'une couche, dont les entités cochées filtrent d'autres couches par
  intersection ou par centroïde.
- Le tableau de bord actuel du panneau AGENT ne change pas pour l'utilisateur.

## Non-objectifs

- Du code de l'utilisateur dans un onglet (ni Python, ni SQL) : un onglet n'est que des données.
- Des modèles d'onglets réutilisables d'un projet à l'autre (le bridge qui ouvre un nouveau projet à chaque
  fois). Les références de couches sont choisies pour ne pas l'empêcher, rien de plus.
- Combiner le filtre d'une liste avec le filtre précédent de ses cibles (AND, OR) : elle le remplace.
- Déplacer les widgets existants du panneau AGENT dans des onglets.
- Le bouton Comparer dans un onglet sur mesure.
- Faire tourner le moteur du dock (`FilterEngineTask`) hors du panneau.
- Mémoriser d'une session à l'autre qu'un onglet sur mesure était détaché en panneau.

## Anti-objectifs

- Un onglet qui affiche un état que ses couches n'ont plus.
- Un onglet qui a besoin de l'agent pour marcher.
- Un projet rouvert dans une version plus ancienne, ou plus récente, qui perd ses onglets ou ses widgets.
- Une régression des cinq sections du dock, de leur barre d'actions ou du tableau de bord AGENT.

## Contraintes

- QGIS 3.22 à 4.x, Qt5 et Qt6 (`pyqgis-qt-pitfalls`). Pas de Qt dans `core/`.
- Chaque texte montré à l'utilisateur dans les 34 catalogues (`i18n-pipeline`).
- Régime de tokens de l'agent : outils hors du noyau, descriptions courtes, taille mesurée avant et après.
- Le projet fait foi : une seule copie des onglets, dans le `.qgz`, écrite seulement quand elle change.
- La CI est coupée : vérifier en local, bancs QGIS compris (`qgis-headless-bench`), et
  `publish_qgis.py --validate-only` avant chaque fusion.

## Approches envisagées

**Où vivent les modules dans le dock**

- 1 — une section MODULES fixe qui héberge tous les modules. Peu de risque ; mais ce ne sont pas des onglets.
- **2 — une section par module (retenue).** Simon avait d'abord accepté « 1 puis 2 », puis a précisé que les
  modules sont des onglets au même titre que les autres : la section commune n'a plus de raison d'être. Le prix :
  ouvrir d'abord les listes de sections du dock, la partie la plus risquée.

**Qui crée un onglet** : l'agent seul, un formulaire seul, **les deux sur la même description (retenu par
Simon)**, l'agent d'abord.

**Quel moteur pour la liste qui filtre d'autres couches** (choix du concepteur)

- **Le filtre croisé de l'API publique (retenu)**, `cross_filter` (`adapters/public_api/operations.py:527`). Il ne
  lit rien dans le panneau, marche avec tous les fournisseurs, et c'est déjà le filtre de l'agent. Il sait tester
  une cible par son point sur la surface (`TargetSpec.use_centroids`, `filtermate_core/domain/cross_filter.py:220`).
  Limite : le test se fait dans QGIS et le résultat est une liste de clés écrite sur la cible
  (`VectorTargetJob._key_expression`, `adapters/qgis/coverage_layers/target_appliers.py:390`).
- Le moteur du dock (`FilterEngineTask`) : SQL spatial côté serveur pour PostGIS, mais ses paramètres sont lus dans
  les cases du panneau (`TaskParameterBuilder.build_filtering_config`, `adapters/task_builder.py:217`) et sa fin de
  tâche met à jour le panneau. Le sortir de là est un chantier sur le cœur du plugin. Écarté pour ce projet, sauf
  si la mesure des volumes l'impose (voir plus bas).
- Régler le panneau et cliquer Filter à la place de l'utilisateur : change sous lui la configuration de la couche.
  Écarté.

**Quelle barre d'actions pour un onglet sur mesure** (choix du concepteur)

- **Sa propre barre (retenue)** : ses propres boutons, mêmes icônes et même cadre que ceux de FILTERING. Le dock
  sait déjà donner à une section sa barre (`ACTION_BAR_POSITION = sections`, et toute section détachée,
  `ui/layout/section_bars.py:6` et `:170`).
- Prêter à l'onglet les boutons uniques du dock : le clic sur Filter part aujourd'hui vers le moteur du dock sans
  regarder l'onglet ouvert (`launchTaskEvent`, `filter_mate_dockwidget.py:7606`), et Annuler choisit sa pile par
  des règles de « focus » entre AGENT et FILTERING (`HistoryController.focus`,
  `ui/controllers/history_controller.py:481`). Y ajouter un troisième prétendant touche le chemin central du
  plugin. Écarté.

## Conception du lot 1 — les onglets

### Le modèle

Une entrée du projet, `FilterMate/modules` (JSON), à côté de `FilterMateAgent/widgets` qui ne change pas :

```json
{"version": 1, "modules": [
  {"id": "m1", "title": "Zones", "place": "bottom", "icon": "filter_multi.png",
   "rows": [ … ], "applied": {}}
]}
```

- `place` vaut `top` ou `bottom`. Défaut `bottom`, à côté de FILTERING et EXPORTING.
- `icon` est le nom d'une icône existante du plugin (voir « Les icônes »).
- L'ordre de la liste est l'ordre des puces. Les puces des onglets sur mesure viennent après celles des sections
  du plugin dans leur rail.
- Une ligne a la forme d'un widget d'aujourd'hui (`id`, `kind`, `layer_id`, `layer_name`, `title`, `field`, puis
  les clés de son type), plus `on` (le bouton de la ligne est coché) et `icon`. Les lignes d'un onglet portent
  l'identifiant de leur onglet (`m1.w1`, `m1.w2`…) ; les widgets du tableau de bord AGENT restent `w1`, `w2`…. Les
  deux séries ne se croisent jamais, même quand une version plus ancienne crée un `w1` sans voir les onglets.
- `applied` garde une empreinte du filtre que l'onglet a laissé sur chaque couche (vide tant que rien n'est
  appliqué).
- Une couche est retrouvée par son identifiant, sinon par son nom s'il est unique dans le projet.
- Limites : 8 onglets par projet, 12 lignes par onglet, titre de 24 caractères.
- Les nouveaux types ne vivent que dans un onglet. `FilterMateAgent/widgets` ne reçoit jamais que les quatre
  types d'aujourd'hui : une 5.1.x jette un type qu'elle ne connaît pas (`core/agent/widgets.py:77`) puis réécrit
  la clé sans lui.
- Une ligne d'un type que cette version ne connaît pas est gardée telle quelle dans le fichier et montrée comme
  « type inconnu de cette version », jamais jetée.
- Lecture à l'ouverture, à la création et à la fermeture d'un projet (les signaux que `filter_mate.py:828`,
  `:1115` et `:1119` suivent déjà) ; écriture à chaque changement, seulement si le contenu diffère (comme
  `write_widgets`, `adapters/agent/agent_widgets.py:33`).

### Un registre des sections

Les sections du dock sont aujourd'hui des constantes : `DETACHABLE`, `BOTTOM`, `STAYS`, `TITLES`
(`ui/layout/section_panels.py:40-44`), `TOP_KEYS`, `BOTTOM_KEYS`, `SECTION_PAGES`, `SECTION_ACTIONS`
(`ui/layout/dock_chrome.py:33-39` et `:196-197`), `TITLES`, `ICONS` (`ui/widgets/section_rail.py:20-23`),
`SECTION_BUTTONS`, `SECTION_PAGES` (`ui/layout/section_bars.py:30-36`). Une clé inconnue est écartée en silence
(`parse_groups`, `section_panels.py:56` ; `set_sections`, `section_rail.py:185`), et aucune section n'est jamais
retirée, seulement cachée.

- Un registre sans Qt décrit chaque section : clé, titre, icône, pile (haut ou bas), origine (du plugin ou sur
  mesure), et si sa disposition se mémorise par poste. Les cinq sections du plugin y sont déclarées une fois ;
  les constantes ci-dessus deviennent des lectures du registre, pour que le code qui les parcourt marche tel quel.
  Les cas propres à une section du plugin (`STAYS`, les règles de `BOTTOM`, AGENT) ne changent pas.
- `DockSections` gagne l'ajout et le retrait d'une section à l'exécution, en généralisant `add_agent`
  (`dock_chrome.py:656`). En haut : les dictionnaires `_pages` et `_headers`, et `_lay_top` (`:507`). En bas : une
  page de plus dans la boîte à outils, après les trois du `.ui` et la page « rien d'ouvert » (`:344-346`) ; la
  page se retrouve par le registre, plus par `getattr(dock, KEY.upper())` (`:371`, `:590`, `:621`).
- « La section ouverte en bas » devient une clé, plus un index. `_section_index` rend -1 pour toute page autre
  que les trois du `.ui` (`filter_mate_dockwidget.py:3588-3590`) et -1 est lu comme « rien d'ouvert »
  (`agent_turn_may_follow`, `:7477`) : un onglet sur mesure ouvert doit se distinguer de « rien ». Les autres
  endroits qui supposent les index 0 à 2 sont à relire un par un : `filter_mate_dockwidget.py:3635`, `:778-780`,
  `filter_mate_app.py:2687-2691`, `ui/controllers/history_controller.py:508`,
  `ui/controllers/coverage_mode_controller.py:3748`. Avec un onglet sur mesure ouvert en bas, les boutons du dock
  se comportent comme avec CONFIGURATION ouverte.
- `SectionPanels` détache un onglet sur mesure comme une autre section. Sa hauteur est élastique. Sa disposition
  ne se mémorise pas par poste : sa place et son ordre sont dans le projet, et un onglet détaché revient dans son
  rail à l'ouverture suivante.
- Au changement de projet : les onglets sur mesure du projet quitté sont retirés (un panneau détaché est fermé
  d'abord), ceux du projet ouvert sont ajoutés.
- Première étape sans changement de comportement : le registre avec les cinq sections seules, tous les tests des
  sections et le banc `run_gui_smoke.py` passant comme avant.

### L'onglet

```
[▽] [⇧] [≡] [Zones]                          les puces du bas ; « Zones » est un onglet sur mesure
 [couches]  [ Zone MRO : MRO_WOLUWE_02   ▾]
 [couches]  [ Zone POP : 2 cochées       ▾]
 [filtre ]  [ État : En travaux          ▾]
 ──────────────────────────────────────────
 [Filtrer] [Annuler] [Rétablir] [Défiltrer]   sa barre d'actions
 Filtre appliqué · 8 couches
```

- **Les lignes** reprennent le rendu de FILTERING : une colonne de boutons à icône à gauche, les contrôles à
  droite. Le style des boutons vient du conteneur de la colonne, pas du bouton (`#dockWidgetContents
  #widget_filtering_keys QPushButton`, `resources/styles/panel_buttons.qss:3-31` et `mockup.qss:64-106`) : la
  colonne d'un onglet sur mesure porte son propre nom, ajouté à ces règles. Les deux colonnes s'alignent comme
  `_ColumnAligner` le fait (`ui/layout/mockup_layout.py:740`). Le rendu doit tenir aussi quand l'onglet est
  détaché en panneau.
- **Le bouton d'une ligne se coche.** Décoché, la ligne est grisée et ignorée par Filtrer, comme une option de
  FILTERING (`_setup_conditional_widget_states`, `filter_mate_dockwidget.py:3383`). Son infobulle est le titre de
  la ligne.
- **Rien ne s'applique avant Filtrer.** On règle ses lignes, puis on clique. (Dans le tableau de bord AGENT, les
  widgets continuent de s'appliquer au fil des réglages, comme aujourd'hui.)
- **Filtrer** applique les lignes cochées, de haut en bas :
  1. les listes `cross`, chacune remplaçant le filtre de ses cibles ;
  2. puis, pour chaque couche, les conditions des lignes de champ, qui remplacent celles que l'onglet y avait
     posées et gardent le reste du filtre (`recomposed`, `core/agent/widgets.py:371`).
  Une ligne sans rien à dire (liste sans case cochée, recherche vide) est ignorée. Une ligne MRO suivie d'une
  ligne POP donne donc le résultat le plus étroit sur leurs cibles communes.
- **Une seule étape d'historique par clic.** L'état de toutes les couches touchées est pris avant et après
  (`take_snapshot`, `adapters/qgis/coverage_layers/snapshots.py:569`) et poussé comme une `CrossOperation` sous la
  clé de l'onglet dans l'historique du service du dock (`get_cross_filter_service()`,
  `core/services/cross_filter_service.py:460`). Les appels au filtre croisé passent par un service à part, pour ne
  pas pousser une étape par ligne. La chronologie du dock lit déjà toutes les clés de ce service
  (`history_controller.py:420-423`) ; il lui faut seulement le titre de l'onglet à la place d'un nom de couche.
- **Annuler et Rétablir** de l'onglet parcourent cette clé (`CrossFilterService.undo` et `redo`,
  `cross_filter_service.py:171-182`), qui ne remet une couche que si elle est encore dans l'état laissé.
- **Défiltrer** retire ce que l'onglet a posé sur les couches qui le portent encore : le filtre des cibles des
  listes, les conditions des lignes de champ. Les réglages des lignes restent. C'est une étape d'historique.
- **L'état suit les couches.** À l'ouverture du projet et à chaque changement de filtre d'une couche de l'onglet,
  l'empreinte est comparée : la ligne d'état dit « Filtre appliqué » ou « Les couches ne portent plus ce filtre ».
- **Refus dits sur la ligne d'état** : un filtre déjà en cours (`busy_reason`, `operations.py:236`), une couche en
  édition, une cible sans clé unique, une couche qui n'est plus dans le projet. Progression et annulation pendant
  le calcul.
- **Le menu de la puce** (clic droit, la bulle de `ui/widgets/bubble_menu.py`) ajoute aux entrées des sections :
  Renommer, Mettre en haut ou Mettre en bas, Supprimer. Supprimer demande une confirmation dans la bulle, retire
  d'abord le filtre que l'onglet a posé, et le dit. Les puces des onglets sur mesure se réordonnent entre elles en
  les glissant.

### La fabrique

Un registre « type de ligne » remplace les listes en dur. Chaque type déclare, sans Qt : son nom, son rôle
(montre seulement, filtre sa couche par un champ, filtre d'autres couches, lance une opération), sa construction
vérifiée (aujourd'hui dans `make`, `core/agent/widgets.py:146`), sa relecture (`_clean`, `:72`), son résumé pour
l'agent (`summary`), sa condition s'il filtre sa couche (`condition`, `:225`), son icône par défaut, et le fragment
de schéma de `create_widget` qui le concerne. Côté interface, un second registre associe chaque type à ce qui
dessine son contrôle.

- Les quatre types actuels deviennent quatre entrées, sans changement de comportement : leurs tests passent tels
  quels (`tests/unit/agent/test_widgets.py`, `tests/unit/ui/widgets/test_agent_widgets_qt.py`). Le même contrôle
  sert dans une carte du tableau de bord AGENT et dans une ligne d'onglet.
- Un test vérifie que les deux registres et l'énumération du schéma de l'outil portent les mêmes types.

### Le pilotage des widgets sort du contrôleur de l'agent

Aujourd'hui la lecture, l'écriture, le suivi des couches et le calcul des nombres vivent dans
`AgentChatController` (`_refresh_widgets`, `_refresh_stats`, `_range_bars`, `_on_subset_changed`,
`_on_widget_changed`, `_on_widget_removed`, `ui/controllers/agent_chat_controller.py:3339-3505`), qui n'existe pas
quand AGENT est désactivé. Ce pilotage devient un objet à part, créé avec le dock, qui sert plusieurs hôtes : la
bande du panneau AGENT et les onglets sur mesure. Le contrôleur de l'agent s'en sert au lieu de le contenir. Aucun
changement visible dans le panneau AGENT ; `check_agent_chat` passe entier avant et après.

### Le type `cross`, une liste qui filtre d'autres couches

Ce que la ligne garde : la couche source, `display` (le champ ou l'expression affichée), `key` (le champ de clé
unique qui désigne les entités cochées), `chosen` (les clés cochées, 200 au plus), `targets` (1 à 50 couches
vecteur, chacune avec `centroid` vrai ou faux), `predicates` (défaut `Intersect`), `buffer` en mètres (défaut 0).
Les réglages techniques (cibles, prédicat, centroïde, tampon) ne se montrent pas à celui qui se sert de l'onglet
(choix du concepteur) : ils se règlent à la création et, au lot 3, en mode édition.

- **La liste** est celle d'EXPLORING, réutilisée hors du panneau (`QgsCheckableComboBoxFeaturesListPickerWidget`,
  `ui/widgets/custom_widgets.py:913`) : recherche, et au-delà de 1000 entités la recherche se fait sur toute la
  couche. Repliée, la ligne montre les entités cochées sur une ligne ; la liste s'ouvre à la demande. Trois choses
  sont à faire, que le dock fait aujourd'hui à sa place : lui donner le dictionnaire de couche qu'elle attend
  (`setLayer(layer, layer_props)`, `:1102` ; clés `infos` et `exploring.multiple_selection_expression`), la
  repeupler quand le filtre de sa couche change (elle n'écoute pas `subsetStringChanged`), et réduire sa hauteur
  minimale de 283 px (`:961-965`).
- Repeuplée, elle ne lit que les entités que le filtre de sa couche laisse : après un premier Filtrer sur une
  zone MRO, la liste des POP ne montre que ceux de cette zone, si Zones POP est une cible de la ligne MRO.
- Au clic sur Filtrer, les entités cochées sont lues par leur clé, sans toucher à la sélection QGIS de
  l'utilisateur.

Ce que cela demande à l'API publique, sans changer les appels existants :

- `cross_filter` accepte les entités source explicitement (`source_features`), à la place de la sélection. C'est
  ce que `VectorSourceJob(layer, features)` reçoit déjà (`operations.py:639-660`).
- `cross_filter` accepte `centroid_targets`, les cibles à tester par leur point sur la surface, posé dans
  `TargetSpec.use_centroids` par `_project_targets` (`operations.py:105`).
  Précision de Simon du 2 décembre : cette option appartient à chaque couche distante. Avec `Intersect`,
  l'entité est retenue si son point représentatif se trouve dans la zone source ; une géométrie qui touche
  ou traverse la zone avec son point à l'extérieur est exclue. La géométrie d'origine reste affichée.
  Cela autorise une géométrie traversant la limite si son point est dans la zone ; ce n'est pas un test de
  contenance de la géométrie entière. Pour une cible de points, le point lui-même est testé.
- L'outil d'agent `cross_filter` (`filtermate_api/agent_tools.py:382`) reçoit aussi `centroid_targets` : « filtre
  par centroïde » marche alors dans le chat, sans passer par le panneau.

**Risque à mesurer d'abord**, avant de construire le type : la liste de clés écrite sur une grande cible
PostgreSQL. Le banc PostGIS (Docker) mesure le temps du filtre et d'un redessin pour une cible qui garde 10 000,
50 000 et 100 000 entités. Seuil proposé : au-delà de 5 s pour le filtre ou de 2 s pour un redessin à 50 000
entités gardées, s'arrêter et rendre la mesure à Simon avant de construire le type, car le moteur serait à
revoir. En dessous, l'onglet prévient avant de lancer quand une cible a plus d'entités que le volume mesuré
comme lent.

### Le type `action`, un bouton

Une ligne dont le contrôle est un bouton, qui lance une opération connue sur des couches du projet. La ligne ne
garde que des données : le nom de l'opération et ses paramètres. La liste des opérations est fermée, dans un
registre à côté de celui des types ; chacune passe par l'API publique :

| Opération | Paramètres | Appelle |
|---|---|---|
| Défiltrer | les couches | `clear_filters` (`operations.py:865`) |
| Zoomer | les couches | l'emprise des entités montrées |
| Appliquer un favori | le favori | `apply_favorite` (`operations.py:1435`) |
| Exporter | les couches, le format, le dossier (demandé au clic s'il est vide) | `export_layers` (`operations.py:963`) |

Un refus (opération en cours, couche absente, favori supprimé) se dit sur la ligne d'état. Ce registre
d'opérations servira aussi aux actions de couche du lot 4.

### Les icônes

Aucun nouveau fichier d'icône : boutons de ligne, puces et barres prennent les icônes des boutons du plugin
(`icons/`, associées dans `config/config.default.json:249-281`, clé `ICONS`), posées par le gestionnaire qui suit
le thème clair ou sombre (`set_button_icon`, `ui/styles/icon_manager.py:222`).

| Bouton | Icône existante |
|---|---|
| Ligne `cross` | `layers.png` |
| Lignes `range`, `values` | `filter.png` |
| Lignes `stat`, `chart` | `identify_alt.png` |
| Ligne `action` | celle de son opération : `unfilter.png`, `zoom.png`, `export.png` ; un favori reprend le repère du gestionnaire de favoris |
| Barre de l'onglet | `filter.png`, `undo.png`, `redo.png`, `unfilter.png` (groupe `ACTION`) |
| Puce de l'onglet | `filter_multi.png` par défaut, ou une autre icône existante choisie à la création |

Les puces des rails sont aujourd'hui des dessins par clé (`ui/styles/mockup_design.py:128-146`) : celle d'un
onglet sur mesure passe par le gestionnaire d'icônes, à brancher dans ce mécanisme.

### L'agent

- `create_module(title, place, icon)` rend l'identifiant de l'onglet ; `set_module(module_id, title, place, icon,
  position)` le renomme ou le déplace ; `remove_module(module_id)` le retire.
- `create_widget` gagne `module` (absent : le tableau de bord AGENT, comme aujourd'hui, pour les quatre types
  actuels seulement ; un nouveau type sans `module` est refusé avec « crée un onglet d'abord »), le type `cross`
  avec `display`, `targets`, `centroid_targets`, `predicates`, `buffer`, et le type `action` avec `operation` et
  ses paramètres. `remove_widget` ne change pas.
- Créer ne filtre rien : c'est l'utilisateur qui coche et clique.
- Les onglets sont listés avec chaque demande, sous une forme courte (`core/agent/request_context.py:34`).
- Annulés avec le tour, comme les widgets (`adapters/agent/turn_effects.py:947-950` et `:1301-1320`).
- Une compétence `modules` : connaître les couches, créer l'onglet, une ligne `cross` par niveau de zone, du plus
  large au plus étroit, dire comment s'en servir ; ne jamais régler EXPLORING pour ce besoin.
- À aligner : `core/agent/preoffer.py`, `tool_index.py`, `recipes.py`, `example_prompts.py`,
  `tests/unit/agent/data/tool_constraints.json`, les `evals.json` des compétences.

### Vérification

- Tests unitaires du registre des sections, du modèle, de la fabrique et du type `cross` (sans Qt) ; tests Qt des
  lignes et de la barre.
- Banc sans écran : `run_gui_smoke.py` entier avant et après chaque tâche qui touche le dock, puis des étapes
  `FM_ONLY=modules` sur le vrai dock (ltr et latest) : créer, filtrer, annuler, défiltrer, déplacer en haut,
  détacher, renommer, supprimer, changer de projet, avec AGENT activé puis désactivé.
- `check_agent_chat` : un onglet créé par l'agent, puis annulé avec le tour.
- Deux profils sur le même `.qgz` (comme `check_favorites_travel.sh`) : l'onglet voyage, une suppression aussi.
- Le banc PostGIS pour les volumes.

### Ordre des tâches du lot 1

1. Le registre des sections, avec les cinq sections seules, sans changement de comportement.
2. Ajouter et retirer une section à l'exécution, en haut puis en bas ; la section ouverte en bas par clé.
3. Le registre des types de ligne, sans changement de comportement.
4. Le pilotage des widgets hors du contrôleur de l'agent, sans changement de comportement.
5. Le modèle des onglets et son enregistrement dans le projet.
6. L'onglet : sa page, ses lignes pour les quatre types actuels, sa puce, le menu de la puce.
7. `source_features` et `centroid_targets` dans `cross_filter`, `centroid_targets` dans l'outil d'agent, puis la
   mesure des volumes.
8. Le type `cross`.
9. La barre de l'onglet : Filtrer, Défiltrer, l'historique, Annuler et Rétablir, la ligne d'état.
10. Le type `action` et le registre des opérations.
11. Les outils d'agent, la compétence, l'annulation avec le tour.
12. Traductions, bancs, page du guide.

Chaque tâche vérifiée se fusionne à part.

## Conception du lot 2 — des types de ligne en plus

Un type par tâche, chacun une entrée des deux registres, ses tests, ses traductions. Tous filtrent ou montrent
la couche de la ligne ; aucun n'écrit de SQL à partir d'un texte libre (noms et valeurs passent par
`quote_field` et `quote_value`, `adapters/agent/agent_widgets.py:44-49`).

| Type | Contrôle | Condition posée | Icône |
|---|---|---|---|
| `search` | une zone de texte | le champ contient le texte, sans tenir compte de la casse | `identify_alt.png` |
| `period` | deux dates et des raccourcis (aujourd'hui, 7 jours, ce mois) | le champ date est entre les deux | `filter.png` |
| `choice` | une liste déroulante avec recherche, sans la limite de 50 valeurs | le champ vaut la valeur choisie | `filter.png` |
| `summary` | une ligne par couche : entités montrées sur le total | aucune | `layers.png` |
| `note` | un texte fixe, le mode d'emploi de l'onglet | aucune | `identify_alt.png` |

## Esquisse des lots suivants

- **Lot 3 — configurer à la main.** Un mode édition dans l'onglet : ajouter une ligne en choisissant son type,
  régler une ligne (couche, champ, cibles, intersection ou centroïde par cible, tampon), réordonner et supprimer
  les lignes. Créer un onglet sans l'agent : où vit le « + » est à décider dans ce lot.
- **Lot 4 — des actions de couche créées par l'agent.** L'agent ajoute à une couche une action que l'utilisateur
  lance sur une entité, depuis la table d'attributs, le formulaire ou l'identification. Sans Python dans le
  projet : QGIS range les actions dans le « code embarqué » d'un projet et demande par défaut à l'utilisateur
  s'il lui fait confiance (manuel 4.2), et une action Python écrite par l'agent tournerait chez toute personne qui
  ouvre le projet. Donc deux formes : l'ouverture d'une URL en action QGIS native, et les opérations du registre
  (filtrer d'autres couches par cette entité, défiltrer…) décrites comme des données dans le projet et branchées
  par FilterMate à l'ouverture. Il réutilise le registre des opérations et `source_features`.
- **Idées gardées pour plus tard** : des boutons d'état nommés, une cascade de zones dans une seule ligne, le
  filtre par l'emprise de la carte ou une zone dessinée, la légende cliquable, un indicateur avec objectif, le
  parcours entité par entité, un tampon réglable sur une liste, des modèles d'onglets réutilisables.

## Choix du concepteur que Simon peut changer

Simon a dit de continuer sans répondre à trois questions ; voici ce qui a été choisi à sa place.

- **Annulation** : un clic sur Filtrer s'annule, par la barre de l'onglet et dans la chronologie du dock.
- **La barre** : chaque onglet a ses propres boutons, plutôt que de se faire prêter ceux du dock.
- **Rien ne s'applique avant Filtrer**, et les lignes s'appliquent de haut en bas.
- **Les réglages techniques d'une liste restent cachés** à celui qui se sert de l'onglet.
- **Place par défaut : en bas.** Les puces sur mesure viennent après celles du plugin.
- **Un onglet détaché n'est pas mémorisé** d'une session à l'autre.
- **Les types en plus retenus** : `search`, `period`, `choice`, `summary`, `note`.
- **Les volumes** : inconnus ; le seuil proposé plus haut décide s'il faut revoir le moteur.
- **Lot 4** : pas d'action Python écrite par l'agent.

## Laissé au constructeur

- Le nom et l'emplacement des nouveaux fichiers (les registres et le modèle sans Qt ; `core/agent/widgets.py`
  peut rester la façade des appelants actuels).
- La forme de la clé de section d'un onglet et de sa clé d'historique.
- La fonction d'empreinte du filtre d'une couche, lue sur la couche après application.
- La mise en page exacte des lignes et de la barre, dans le style du dock ; les textes exacts.
- La forme courte des onglets dans le contexte de l'agent.
