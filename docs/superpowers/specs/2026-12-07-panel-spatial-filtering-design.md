# La liste spatiale des panneaux custom devient un FILTERING — note de conception

Date : 2026-12-07 · Taille : projet (trois PR) · Chantier B + C de l'audit « mode édition et widgets perso »
(ordre décidé par Simon : A — fusionné, #794 —, puis B + C, puis D).

## Intention

Dans un panneau custom, la liste spatiale (widget `cross`, `ui/widgets/cross_row.py`) sert à choisir des éléments
d'une couche source pour filtrer d'autres couches. Simon veut qu'elle se comporte et s'affiche comme le FILTERING
natif : l'élément choisi filtre aussi la couche source, les options (combinaison, prédicats, tampon) sont là comme
dans FILTERING, le résultat est zoomé, Undo et Unfilter valent pour la source et les cibles, et il n'y a plus de
bouton « Configure » sous la liste. Les widgets custom doivent aussi s'afficher comme les natifs, avec le nom du
widget en option.

Consigne de Simon : **pas de duplication de logique**. Aujourd'hui le widget custom passe par un autre moteur
(`operations.cross_filter`, prédicats évalués en Python) que FILTERING (SQL par backend, `FilterEngineTask`), alors
que l'architecture prévoit vecteur → vecteur sur le moteur natif et réserve le moteur cross aux rasters et nuages
de points (docstring de `core/services/cross_filter_service.py`). Les deux dupliquent prédicats, tampon,
combinaison, filtre de la source et historique ; les libellés des prédicats sont recopiés dans une dizaine de
fichiers (inventaire du 2026-12-07 : `core/domain/api_requests.py:28`, `ui/controllers/filtering_controller.py:1315`,
`ui/managers/combobox_population_manager.py:83-92`, `core/tasks/filter_task.py:430`,
`core/tasks/initialization_handler.py:353`, `adapters/backends/ogr/filter_executor.py:1597`,
`adapters/backends/ogr/expression_builder.py:406`, `filtermate_api/routers/filters.py:246`,
`core/agent/panel_options.py:17-18`, `adapters/public_api/panel_options.py:176`).

## Ce que Simon a décidé

- **Approche « mini-FILTERING »** dans la liste spatiale (et non une copie de la section native ni un panneau
  qui pilote les widgets du dock).
- **Options en direct**, comme FILTERING : celui qui utilise le panneau change prédicats, tampon et combinaison à
  la volée ; le panneau garde les dernières valeurs.
- **La source est toujours filtrée** par les éléments choisis.
- **Portée de la refactorisation : converger sur ce que B touche** (choix « A » du 2026-12-07) : un seul catalogue
  d'options, un seul modèle d'options, une seule construction des paramètres du moteur natif ; vecteur → vecteur du
  panneau sur le moteur natif. L'unification complète des deux moteurs (une seule évaluation des prédicats, une
  seule combinaison, un seul historique pour tout le plugin) n'est pas dans ce chantier.
- **BBOX partout** : FILTERING, panneaux custom, API publique, REST, MCP et agent. Aujourd'hui BBOX n'existe que
  dans l'enum `PredicateType` (`filtering_controller.py:46`), sans libellé ni exécution.
- Affichage (C) : option **« Afficher le nom »** par widget, désactivée par défaut dans un panneau en lignes,
  toujours active dans un panneau en groupes ; hauteurs et contrôles des natifs.

## Objectifs

1. Une liste spatiale de panneau custom fait ce que fait FILTERING avec la même sélection et les mêmes options :
   mêmes couches filtrées, mêmes entités, même filtre sur la source, même zoom.
2. Chaque option (prédicat, type de tampon, opérateur de combinaison) a une seule définition — libellé, ordre,
   traduction, correspondance SQL / code QGIS / méthode `QgsGeometry` — que tous les appelants lisent.
3. BBOX est proposé et exécuté partout où un prédicat l'est.
4. Plus de bouton « Configure » sous la liste ; les options sont visibles comme dans FILTERING.
5. Un widget custom s'affiche comme une ligne native (bouton-clé + contrôle, mêmes hauteurs), avec son nom en
   option.

## Non-objectifs

- Unifier l'évaluation des prédicats, la combinaison ou l'historique entre le moteur natif et le moteur cross au-delà
  de ce que B touche (les quatre implémentations de la combinaison restent, sauf celles que B remplace).
- Les nouveaux types de widgets (histogramme raster, classes de nuage de points, expression, dates, texte, booléen,
  vue courante, pipette) : chantier D.
- Covers / CoveredBy côté cross (natif seulement aujourd'hui) : pas demandé.
- Déplacer les widgets du fichier `.ui` de FILTERING dans un composant construit en code.

## Anti-objectifs

- **Un filtre lancé depuis un panneau qui change l'état de FILTERING** : ses widgets, ses options, l'entrée
  `PROJECT_LAYERS[couche]["filtering"]` de la couche source, la couche courante du dock.
- **Une régression du FILTERING natif** : résultats, performances, backends, messages.
- **Une deuxième implémentation** d'une option ou d'une étape que B touche.
- Un panneau qui filtre sans que Undo / Unfilter du panneau puisse le défaire.

## Approches considérées

1. **Retenue (choix de Simon) : mini-FILTERING dans la liste, sur le moteur natif pour vecteur → vecteur.** Le widget
   reprend la colonne de boutons-clés et les contrôles de FILTERING ; ses options forment le même modèle que
   celles du dock ; le moteur natif reçoit ce modèle par une entrée qui ne lit pas le dock.
2. Étendre le moteur cross (BBOX, type de tampon, segments, filtre de la source, zoom) : rapide, mais ajoute une
   deuxième implémentation de chaque option — contraire à la consigne.
3. Copier la section FILTERING du `.ui` dans le panneau : widgets uniques liés à leurs contrôleurs, la duplication la
   plus coûteuse et la plus fragile. Écartée.

## Conception

### 1. Un catalogue d'options (PR 1)

Un module pur Python de `filtermate_core` (à côté de `filtermate_core/domain/cross_filter.py`, qui contient déjà
`PREDICATE_METHODS`) définit une fois :

- **Prédicats** : clé stable, libellé affiché (traduit), ordre, et pour chacun la forme SQL (PostGIS, Spatialite),
  le code QGIS (`selectbylocation`), la méthode `QgsGeometry` et le côté de couverture raster / nuage
  (`coverage_side_for_predicates`). Les libellés existants restent les clés acceptées par l'API (« Intersect »,
  « Contain », « Disjoint », « Equal », « Touch », « Overlap », « Are within », « Cross ») ; s'y ajoute **« BBOX »**.
- **Types de tampon** : Round / Flat / Square, avec leur entier (`buffer_processor`) et leur `Qgis.EndCapStyle`.
- **Opérateurs de combinaison** : AND / AND NOT / OR, avec leur index de combo et leur forme SQL.

Toutes les listes recensées plus haut lisent ce catalogue (remplissage des combos du dock, éditeur de widget,
`api_requests.PREDICATES` et `normalize_predicates`, tables du moteur natif et du backend OGR, REST, outils de
l'agent). Un test vérifie qu'aucun de ces fichiers ne garde sa propre liste.

### 2. BBOX partout (PR 1)

- Sens : la boîte englobante de l'entité cible intersecte la boîte englobante d'**au moins un** élément source
  (après tampon), **élément par élément, jamais celle de leur union** (appel du concepteur : avec Paris et Lyon,
  la boîte de l'union couvrirait toute la région entre les deux). Un backend qui fusionne la source
  (`unaryUnion`, `ST_Union`) ne le fait pas pour BBOX ; la parité entre backends et moteurs est vérifiée au banc.
- Natif : PostGIS `&&` ; Spatialite `MbrIntersects` (avec l'index spatial comme les autres prédicats) ; OGR et chemin
  QGIS : un filtre par rectangle (`QgsFeatureRequest.setFilterRect`) ou une expression équivalente, au choix du
  constructeur, `selectbylocation` n'ayant pas de code BBOX.
- Cross : `QgsGeometry.boundingBoxIntersects` ; raster et nuage de points : même côté de couverture qu'Intersect,
  sur le rectangle.
- Combo des prédicats de FILTERING, éditeur et liste spatiale des panneaux, API publique, REST, MCP et outils de
  l'agent l'acceptent ; nouvelles chaînes dans les 34 catalogues.

### 3. Un modèle d'options et une entrée du moteur natif sans le dock (PR 2)

- Attention (contrôle du constructeur) : `FilteringConfig` / `build_filtering_config` ne sont **pas** sur le chemin
  réel de FILTERING. Ce chemin passe par `sync_ui_to_project_layers` et donne à `FilterEngineTask` un dict au format
  de `PROJECT_LAYERS` (`infos` / `filtering` / `task`). Le modèle d'options doit donc décrire tout ce que ce dict
  porte pour un filtre (dont `has_buffer_value`, le tampon par expression, `has_combine_operator`) : soit
  `FilteringConfig` complété, soit un autre modèle unique, au choix du constructeur — mais un seul, et le dict est
  construit depuis lui, pour le dock comme pour le panneau.
- Le dock produit ce modèle à partir de ses widgets ; la liste spatiale le produit à partir des siens et de ses
  valeurs enregistrées.
- **Une seule construction des paramètres de `FilterEngineTask`** à partir de (couche source, entités choisies,
  modèle, couches cibles). FILTERING l'emploie après avoir lu ses widgets ; le panneau l'emploie directement. Elle
  n'écrit pas `PROJECT_LAYERS[source]["filtering"]` et ne lit ni la couche courante ni les widgets du dock
  (anti-objectif 1). Aujourd'hui ce chemin passe par `get_task_parameters` (`filter_mate_app.py:2514`, couche
  courante obligatoire) et `sync_ui_to_project_layers` : c'est ce couplage que la PR 2 retire.
- Le lancement garde les gardes de `manage_task('filter')` (déchargement, opération d'API en cours, couches
  dépendantes, registre des backends) : une demande explicite y entre au lieu d'être reconstruite depuis le dock.
- La fin de tâche (`adapters/filter_result_handler.py`) sépare ce qui vaut pour tout filtre (historique, zoom) de ce
  qui ne vaut que pour le dock (rafraîchir FILTERING, sa couche courante, ses boutons).
- La PR 2 ne change aucun comportement de FILTERING : bancs headless et tests de FILTERING identiques avant/après.

### 4. La liste spatiale en mini-FILTERING (PR 3)

À quoi elle ressemble, en usage (panneau en lignes) :

```
[◉] Communes      [ Paris, Lyon ▾ ]                 ← choix ; filtre aussi la source
[◉] Couches       Bâtiments, Routes ▾
[◎] Combinaison   source AND ▾   autres AND ▾
[◎] Prédicats     Intersect, BBOX ▾
[◎] Tampon        50 m   Round ▾   5 segments
                  [Filtrer] [Undo] [Redo] [Unfilter]     (barre d'actions du panneau, existante)
```

- **Boutons-clés et contrôles de FILTERING** : mêmes icônes, même ordre (source, couches, combinaison, prédicats,
  tampon — `NATIVE_KEYS["filtering"]`), mêmes classes de contrôle (`QgsCheckableComboBox` des prédicats, combos
  d'opérateurs, `QgsDoubleSpinBox` du tampon, combo du type, `QgsSpinBox` des segments), remplis par le catalogue.
  Un bouton-clé replié masque sa ligne et neutralise l'option, comme dans FILTERING (prédicats décochés =
  Intersect, tampon décoché = 0, etc. — la règle de FILTERING, lue dans son code, pas réécrite).
- **Options en direct** : un changement d'option est enregistré dans le widget (le JSON du panneau dans le projet)
  sans session d'édition ; il ne relance pas le filtre (Filtrer le fait, comme dans FILTERING).
- **Plus de bouton « Configure »** : l'éditeur embarqué (`WidgetEditor(embedded=True)`) disparaît de la liste.
  L'identité du widget — couche source, expression d'affichage — se règle en mode édition (session du panneau),
  comme le reste de la disposition.
- **La source est toujours filtrée** par les éléments choisis, combinée à son filtre précédent par l'opérateur
  « source », comme FILTERING.
- **Zoom** : sur les entités filtrées de la source, par la même fonction (`auto_zoom_to_filtered`) et le même
  réglage (`APP.OPTIONS.EXPLORATION.auto_zoom_on_filter`) que FILTERING.
- **Cibles** : vecteur seulement, comme aujourd'hui (`make_cross`, éditeur limité aux `QgsVectorLayer`). Les cibles
  raster et nuage de points dans un panneau ne font pas partie de B (appel du concepteur ; candidat pour D). Le
  panneau passe donc entièrement par le moteur natif.
- **Couches cibles en direct**, comme dans FILTERING (appel du concepteur, d'après « comme filtering avec les
  options ») : l'utilisateur du panneau les choisit à la volée ; le bouton-clé « Couches » replié veut dire « ne
  filtrer que la source », comme FILTERING. `clean_cross` accepte donc 0 à 50 cibles ; un panneau existant garde
  ses cibles. La couche source et l'expression d'affichage restent l'identité du widget (mode édition).
- **Plusieurs listes spatiales dans un panneau** (appel du concepteur) : elles s'exécutent en série, dans l'ordre des
  lignes, une tâche native après l'autre ; un Filtrer reste **un seul pas** d'Undo et reste tout-ou-rien (une tâche
  qui échoue défait celles du même Filtrer, comme `runner.apply` aujourd'hui). Deux listes qui visent la même
  cible gardent la règle actuelle du runner. `modules_controller.run` devient asynchrone en conséquence (le
  panneau dit qu'il travaille, comme FILTERING).
- **Undo / Redo / Unfilter** du panneau défont son **exécution entière** (source et cibles) par l'historique du
  panneau, le mécanisme existant : instantané de chaque couche avant et après, une `CrossOperation` par Filtrer
  (`adapters/modules/runner.py`, `_record`). Le filtre d'un panneau **n'entre pas** dans la pile de FILTERING
  (`HistoryService`, une seule pile pour toutes les couches) : la fin de tâche partagée n'y inscrit rien pour un
  filtre de panneau. Décision de Simon du 2026-12-07, après le contrôle du constructeur (une entrée de panneau dans
  la pile générale effaçait le Redo de FILTERING et permettait un Undo partiel).
- **Relancer remplace** (décision de Simon du 2026-12-07, comportement actuel) : un nouveau Filtrer remplace le
  résultat précédent du panneau, combiné — par les opérateurs du widget — au filtre que la couche avait **avant le
  panneau**, pas à son propre résultat ; le moteur natif reçoit ce filtre d'avant comme filtre précédent. Unfilter
  remet chaque couche dans son état d'avant le panneau (un filtre FILTERING antérieur reste).
- **Lignes de champ du même panneau** (`range`, `values`) : elles se combinent avec le résultat spatial comme
  aujourd'hui (`runner.apply`, `widgets.recomposed`, empreinte de `apply_plan`) ; les tests existants le fixent.
- **Agent, REST, MCP** : les options nouvelles d'un widget `cross` (combinaison, type de tampon, segments) passent
  dans le schéma du type (`core/modules/kinds.py`, `core/modules/cross.py`) ; un panneau ancien sans ces champs
  prend les valeurs par défaut de FILTERING (format `model.VERSION` inchangé si les champs sont optionnels).

### 5. Affichage comme les natifs (PR 3)

- **Panneau en lignes** (`layout: "rows"`) : chaque widget est une ligne native — bouton-clé à gauche (colonne des
  clés), contrôle à droite — sans cadre de groupe ni en-tête, sauf si **« Afficher le nom »** est coché pour ce
  widget (nouveau booléen `show_title`, faux par défaut) : le nom (`title`, à défaut champ ou couche) s'affiche
  alors au-dessus du contrôle.
- **Panneau en groupes** (`layout: "groups"`) : groupe repliable avec son titre, toujours affiché (comme les groupes
  d'EXPLORING) ; l'option n'est pas proposée.
- Hauteurs, marges et espacements : les constantes natives (`ui/layout/mockup_layout.py` : `BAND`, `ROW_GAP`,
  `FIELD_GAP`, `GROUP_GAP`…), pas de tailles propres aux panneaux custom.
- L'option se règle dans l'éditeur du widget (mode édition).

## Livraison

Trois PR, chacune fusionnée quand elle est verte (tests, bancs LTR et latest, archive validée) :

1. Catalogue d'options + BBOX partout.
2. Entrée du moteur natif sans le dock (aucun changement visible).
3. Liste spatiale en mini-FILTERING + affichage comme les natifs.

## Vérification attendue

- Tests unitaires : le catalogue (chaque appelant le lit ; BBOX dans chaque table) ; la construction des paramètres
  (mêmes paramètres depuis le dock et depuis un modèle équivalent) ; le widget (options en direct enregistrées,
  plus de Configure, `show_title`).
- **Parité** au banc headless (`tests/qgis_headless/`) : pour une même sélection et les mêmes options, FILTERING et
  la liste spatiale filtrent les mêmes entités sur la source et les cibles, en GeoPackage/OGR et Spatialite ;
  PostGIS par le banc Docker existant (`pg-e2e`) si disponible.
- BBOX exécuté sur chaque backend au banc.
- Undo / Redo / Unfilter d'un panneau avec cibles vecteur et raster.
- FILTERING inchangé : bancs existants identiques avant et après la PR 2.
- Nouvelles chaînes dans les 34 catalogues ; `publish_qgis.py --validate-only`.

## Laissé au constructeur

- Nom et emplacement exacts du catalogue et de l'entrée du moteur ; forme de la demande explicite passée à
  `manage_task`.
- Forme SQL / expression de BBOX par backend, tant que le sens ci-dessus est tenu.
- Comment le panneau mémorise les deux parties d'une exécution pour Undo.
- Libellé affiché de BBOX (« BBOX » ou « Bounding box ») et sa traduction.
