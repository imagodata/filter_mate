# Panneaux composites : des filtres enregistrés, assemblés des briques natives — note de conception

Date : 2026-12-07 · Taille : programme (sept PR, puis une huitième pour REST et MCP ; un plan par PR) · Chantier
B + C de l'audit « mode édition et widgets perso » (ordre décidé par Simon : A — fusionné, #794 —, puis B + C,
puis D).

Cette note remplace la première version du même jour (« la liste spatiale devient un FILTERING »). Les maquettes
validées par Simon le 2026-12-07 sont gardées dans `.superpowers/brainstorm/` du worktree (hors git) ; ce document
en reprend tout le contenu.

Révision du 2026-12-07 au soir : une relecture « constructeur » a posé cinq questions. Simon a répondu aux deux
qui lui revenaient (pas de mode « Toutes » ; pas de service web comme source pour l'instant) ; les autres sont
tranchées ici et marquées « appel du concepteur ». La PR 1 est fusionnée (#800).

Révision du 2026-12-08 : Simon a fixé trois règles en essayant les panneaux (fusionnées dans #806 pour ce qui
existait déjà) et demandé un **sélecteur de couche** qui pilote d'autres widgets du panneau ; ses réponses sont
dans « Ce que Simon a décidé », le sélecteur dans la section 2 bis, sa place dans la livraison en PR 4 bis. Une
question qu'elle posait est tranchée (« Décision du 2026-12-08 : des widgets d'option, pas d'option dans le
widget »), avec les widgets d'option de la section 2 ter.

## Intention

Simon filtre souvent avec les mêmes réglages : une couche source, une façon de choisir des éléments, des couches à
filtrer, des prédicats, un tampon. Aujourd'hui il reparamètre FILTERING à chaque fois, parce qu'une couche ne garde
qu'un seul jeu de réglages. Il veut des **filtres spécifiques, rejoués sans tout reparamétrer, pour lui et pour
d'autres** qui ouvrent le même projet.

Un panneau custom devient pour cela un **assemblage enregistré des briques natives** : la sélection de la couche
source et les réglages de FILTERING (le filtre paramétré), le choix des éléments d'EXPLORING (son modèle de
groupbox). FILTERING, EXPLORING et EXPORTING restent tels qu'ils sont.

Consigne de Simon : **pas de duplication de logique**. Aujourd'hui la liste spatiale d'un panneau passe par un autre
moteur (`operations.cross_filter`, prédicats évalués en Python) que FILTERING (SQL par backend, `FilterEngineTask`),
alors que l'architecture prévoit vecteur → vecteur sur le moteur natif (docstring de
`core/services/cross_filter_service.py`). Les libellés des prédicats sont recopiés dans une dizaine de fichiers.

## Ce que Simon a décidé

Au fil du 2026-12-07 :

- **Un panneau = un mix d'EXPLORING, de la sélection de la couche source et de FILTERING**, enregistré sous un
  nom. « Je veux garder FILTERING. »
- **Approche retenue** : le panneau a ses propres contrôles, identiques aux natifs, branchés sur le même moteur ;
  FILTERING n'est jamais touché par un panneau.
- **La source est toujours filtrée** par les éléments choisis (devenu une option cochée par défaut le 2026-12-08).
- **Relancer remplace** le résultat précédent du panneau ; **Undo / Redo / Unfilter sont ceux du panneau**
  (instantanés), pas la pile de FILTERING.
- **Pas de duplication** : converger sur ce que le chantier touche (catalogue d'options unique, un modèle
  d'options, une construction des paramètres du moteur natif). L'unification complète des deux moteurs n'est pas
  dans ce chantier.
- **BBOX partout** (FILTERING, panneaux, API, REST, MCP, agent).
- **Deux filtres spatiaux ou plus dans un même panneau** (exemple : une liste MRO et une liste POP).
- **Créer depuis FILTERING**, puis **modifier en édition** : ajouter d'autres widgets, régler, ordonner.
- **Disposition** : un panneau se place en haut ou en bas ; le bouton + est revu.
- **Widgets revus**, dont un histogramme qui filtre, comme le curseur à histogramme que l'agent crée déjà.
- **L'agent configure lui-même** un panneau et ses widgets.
- **Maquettes validées** : le + sur chaque rail (choix A) ; le panneau à l'usage ; le panneau en édition ; la
  liste des widgets ; l'agent.
- Affichage : option **« Afficher le nom »** par widget, désactivée par défaut dans un panneau en lignes, toujours
  active dans un panneau en groupes ; hauteurs et contrôles des natifs.

Le 2026-12-08 :

- **Les réglages d'un widget ne changent qu'en mode édition.** Hors session, on ne touche plus à ses paramètres :
  il faut rentrer en édition (fusionné, #806 : plus de « Configure » à l'usage, l'éditeur d'un widget ouvre la
  session de son panneau et se ferme avec elle).
- **Filtrer aussi la source sur les éléments choisis** devient une **option du filtre spatial**, cochée par défaut
  (y compris pour un widget enregistré avant) ; elle remplace « la source est toujours filtrée » (fusionné, #806,
  pour le type `cross`).
- **« Afficher le nom »** est une option de chaque widget, décochée pour un nouveau widget (fusionné, #806) ; un
  widget enregistré avant garde son nom affiché.
- **Sélecteur de couche** (section 2 bis), réponses de Simon : la liste des couches proposées est **fixée en
  édition** et on en choisit **une** à l'usage ; seuls les widgets **qu'on relie** le suivent ; chaque widget relié
  a **un jeu de réglages par couche, deviné d'abord** puis corrigé en édition ; le sélecteur **ne filtre rien
  lui-même**, il choisit la source des widgets reliés. « Les widgets d'un même panneau fonctionnent ensemble. »

Réponses du 2026-12-07 aux questions de la relecture :

- **Pas de mode « Toutes »** : un filtre spatial de panneau part toujours d'éléments choisis, par liste ou par
  expression. Pour filtrer par toute une couche, on reste dans FILTERING.
- **Une couche de service web n'est pas la source d'un filtre de panneau dans cette livraison** : refus expliqué ;
  elle reste possible comme cible ; un lot dédié viendra ensuite.

## Objectifs

1. Un filtre spatial enregistré dans un panneau donne le résultat de FILTERING avec le même choix et les mêmes
   réglages : mêmes couches, mêmes entités, même filtre sur la source, même zoom.
2. Celui qui utilise le panneau fait des choix (éléments, couche d'un sélecteur, valeurs, bornes) et ne règle que
   les options que l'auteur a mises en widgets d'option ; il sait quand même ce que fait le filtre.
3. Un panneau se crée d'un geste depuis les réglages courants de FILTERING, et se modifie entièrement en mode
   édition, sans fenêtre par widget.
4. Chaque option (prédicat, type de tampon, opérateur) n'a qu'une définition ; BBOX est exécuté partout.
5. Un widget de panneau s'affiche comme une ligne native ou un groupe d'EXPLORING.
6. L'agent peut créer et régler tout ce que le mode édition règle.

## Non-objectifs

- Une étape Export dans un panneau ; d'autres façons de choisir (sélection QGIS, vue courante, pipette) ; widgets
  dates, texte, oui/non, raster, nuage de points ; échange de panneaux entre projets : chantier D.
- Cibles raster ou nuage de points dans un filtre spatial de panneau (vecteur seulement, comme aujourd'hui).
- Un mode « toutes les entités de la source » dans un panneau ; une couche de service web (WFS, OGC API, ArcGIS)
  comme source d'un filtre de panneau (lot dédié ensuite).
- Unifier l'évaluation des prédicats, la combinaison ou l'historique entre moteur natif et moteur cross au-delà de
  ce que le chantier touche.
- Déplacer les widgets du `.ui` de FILTERING dans un composant construit en code ; « ouvrir un panneau dans
  FILTERING ».

## Anti-objectifs

- **Un panneau qui change l'état de FILTERING** : ses widgets, la couche courante du dock, l'entrée
  `PROJECT_LAYERS[couche]["filtering"]` ou `["exploring"]`.
- **Une régression du FILTERING natif** : résultats, performances, backends, messages.
- **Une deuxième implémentation** d'une option ou d'une étape que le chantier touche.
- Un filtre de panneau que son Undo / Unfilter ne peut pas défaire en entier.
- Un utilisateur qui ne peut plus rechoisir parce que la liste ne montre que ce qu'il a déjà choisi.

## Approches considérées

1. **Retenue : le panneau a ses contrôles, identiques aux natifs, et ses réglages enregistrés.** Mêmes classes de
   contrôle, remplies par le catalogue, même moteur. Plusieurs panneaux coexistent ; FILTERING intact.
2. Le panneau charge ses réglages dans FILTERING et lance : très peu de code, mais chaque usage change la couche
   courante et les réglages de FILTERING, et rien ne se règle dans le panneau.
3. Déplacer les vraies lignes de FILTERING dans le panneau (la disposition sait le faire, `ui/layout/widget_rows.py`) :
   un seul exemplaire de chaque ligne, donc un seul panneau, et FILTERING se vide. Écartée.

## Conception

### 1. Le modèle

Un panneau (`core/modules/model.py`) garde son titre (24 caractères), son icône, sa place (`top` / `bottom`), sa
disposition (`rows` / `groups`) et jusqu'à 12 widgets ; il y a jusqu'à 8 panneaux, enregistrés dans le projet
(`FilterMate/modules`). S'y ajoute une option de panneau : **appliquer automatiquement** (faux par défaut).

Les types de widgets, tels que l'utilisateur les voit :

| Nom affiché | Rôle | Type interne | Affichages |
|---|---|---|---|
| **Couche** | choisit | nouveau type (section 2 bis) | liste déroulante des couches retenues |
| **Tampon**, **Prédicats**, **Cibles**, **Combinaison** | règle | nouveaux types (section 2 ter) | le contrôle de la ligne de FILTERING |
| **Filtre spatial** | filtre | nouveau type (remplace `cross`) | choix simple, multiple ou par expression |
| **Catégories** | filtre | `values` | liste à cocher · barres cliquables |
| **Plage** | filtre | `range` | curseurs · histogramme à brosser |
| **Statistique** | affiche | `stat` | — |
| **Graphique** | affiche | `chart` | barres, histogramme (ne filtre pas) |

### 2. Le filtre spatial

Il enregistre, pour **une couche source** :

- **le choix** : un mode — `single_selection`, `multiple_selection` ou `custom_selection`, les trois groupbox
  d'EXPLORING — avec son expression d'affichage ou de sélection, et les éléments choisis (leurs clés, 200 au plus
  comme aujourd'hui) ;
- **le filtre paramétré** : les réglages de FILTERING, sous **la forme que le projet garde déjà par couche**
  (`FILTERING_KEYS` de `core/agent/panel_options.py` : `layers_to_filter`, `geometric_predicates`,
  `source_layer_combine_operator`, `other_layers_combine_operator`, `buffer_value`, `buffer_type`,
  `buffer_segments` et leurs `has_*`), validés par le même contrôle (`check_layer_changes`) ;
- **les réglages que FILTERING garde hors de cette liste** (appel du concepteur) : centroïdes
  (`use_centroids_source_layer`, `use_centroids_distant_layers`, `centroid_layers` par cible), tampon par expression
  (`buffer_value_property`, `buffer_value_expression`) et `simplify_tolerance`. Ils sont enregistrés avec le filtre
  et appliqués : sans eux le panneau ne donnerait pas le résultat de FILTERING (objectif 1). La validation partagée
  les accepte pour un filtre de panneau (elle les refuse aujourd'hui aux changements de l'agent). En édition ils se
  règlent dans l'option dont ils dépendent : centroïdes avec la couche source et les couches à filtrer, tampon par
  expression et simplification avec le tampon ;

Règles :

- **Le filtre ne montre à l'usage que son choix** (décision du 2026-12-08, remplace « visible ou fixée, option par
  option ») : couche source, couches à filtrer, combinaison, prédicats, tampon se règlent en édition et
  n'apparaissent à l'usage que dans le **résumé** (une ligne 🔒 : « filtre Bâtiments, PBO · Intersect · AND »,
  détail en infobulle). Pour qu'une option se règle à l'usage, l'auteur ajoute un **widget d'option** qui la
  pilote (section 2 ter) ; pour changer de source, un **sélecteur de couche** (section 2 bis).
- **Les `has_*` se déduisent des valeurs** (appel du concepteur) : tampon 0 = pas de tampon ; aucun prédicat coché
  = Intersect ; combinaison « — » = remplacer le filtre d'avant ; aucune couche à filtrer = ne filtrer que la
  source. Il n'y a donc pas de case à cocher en plus de la valeur.
- **Changer la couche source en édition** (appel du concepteur) : vide le choix, prend pour l'affichage
  l'expression que le projet garde pour cette couche dans EXPLORING, et retire la couche des cibles.
- **Choix vide = filtre ignoré** ; le bouton-clé du widget l'active ou le désactive (champ `on`), comme une ligne de
  FILTERING. Il n'y a pas de mode « toutes les entités de la source » (réponse de Simon) : là où FILTERING filtre
  par toute la source (sélection multiple sans rien de coché, expression vide), le panneau ne filtre rien.
- **Choix vide en mode expression** (appel du concepteur) : une expression vide, ou réduite à un champ, est un
  choix vide. Une expression qui ne garde aucune entité n'en est pas un : le passage est refusé et le dit, rien
  n'est filtré (comme FILTERING, qui refuse une source qui ne garde rien plutôt que de vider les cibles).
- **Couche source de service web** (réponse de Simon) : refusée, avec la raison, à la création du filtre, dans
  « Depuis FILTERING » et quand on change la couche source d'un filtre. Une cible de service web reste possible.
- **Compatibilité** (appel du concepteur) : le filtre spatial est un **nouveau type**. Un widget `cross` existant
  est converti à la lecture (cibles, centroïde par cible, prédicats, tampon, expression d'affichage, éléments
  choisis → mode multiple)
  et écrit sous le nouveau type à l'enregistrement suivant du panneau. Une version plus ancienne du plugin garde un
  type inconnu tel quel (`model.py` : « preserve unknown row kinds verbatim »), elle ne le détruit pas.

### 2 bis. Le sélecteur de couche (révision du 2026-12-08)

Un widget **Couche** ne filtre rien : il dit sur quelle couche travaillent les widgets qui le **suivent**.

```
[◉] Réseau     [ MRO Lyon                ▾ ]     Couche : MRO Lyon, MRO Villeurbanne, POP Lyon
[◉] Éléments   [ ☑ MRO-012, MRO-015      ▾ ]     filtre spatial qui suit « Réseau » : sa source = MRO Lyon
    🔒 filtre Bâtiments, PBO · Intersect
[▥] Longueur   [ 120 – 450 ]                     Plage qui suit « Réseau » : champ « longueur » de MRO Lyon
[Σ] Bâtiments  1 204 filtrés                     ne suit rien : sa couche reste Bâtiments
```

**Ce qu'il enregistre** : la liste des couches proposées (vectorielles, 1 à 20, réglée en édition, appel du
concepteur pour la borne) et la couche choisie à l'usage, gardée dans le panneau comme les éléments choisis d'un
filtre. À l'usage c'est une liste déroulante qui n'offre que ces couches.

**Qui le suit** : en édition, un widget a l'option **« Suit : — / <nom d'un sélecteur> »** (« — » par défaut :
sa couche reste fixe). Peuvent suivre : Filtre spatial (sa couche source), Catégories, Plage, Statistique,
Graphique. Un panneau peut avoir plusieurs sélecteurs ; un widget en suit un au plus (cas MRO / POP : deux
sélecteurs, deux filtres).

**Un jeu de réglages par couche** : ce qui dépend des champs d'une couche est gardé **par couche proposée**, dans le
widget qui suit ; le reste est commun au widget (appel du concepteur pour le partage) :

| Widget qui suit | Par couche | Commun |
|---|---|---|
| Filtre spatial | expression d'affichage ou de sélection, clé, éléments choisis | mode de choix, cibles, prédicats, tampon, combinaison, filtrer aussi la source |
| Catégories, Plage | champ, valeurs ou bornes choisies | affichage |
| Statistique, Graphique | champ | agrégat, affichage |

- **Deviné d'abord** : quand une couche entre dans la liste d'un sélecteur, chaque widget qui le suit reçoit un jeu
  pré-rempli — l'expression que le projet garde pour cette couche dans EXPLORING, sinon le premier champ texte ;
  la clé stable de la couche ; pour un champ, celui **du même nom** que sur la première couche du sélecteur, sinon
  le premier champ du bon type. En édition, chaque couche se corrige dans le widget (une ligne par couche
  proposée) ; une couche pour laquelle rien n'a pu être deviné est marquée **« à régler »**.
- **Les éléments choisis restent par couche** : revenir à une couche retrouve son choix.
- **Les cibles d'un filtre spatial** ne contiennent jamais sa source : la couche choisie est retirée des cibles le
  temps qu'elle est source, et ce retrait est dit dans le résumé.

**À l'usage** :

- changer de couche **ne lance rien** (sauf « appliquer automatiquement ») : les widgets qui suivent montrent la
  couche choisie, avec son jeu de réglages et ses éléments choisis ;
- **Filtrer** applique le panneau sur la couche choisie ; **relancer remplace**, donc le filtre laissé par le
  panneau sur la couche d'avant est retiré au passage suivant (section 3, état d'avant le panneau) ;
- une couche **« à régler »** grise les widgets qui la suivent, avec la raison ; une couche retirée du projet
  disparaît de la liste, et si c'était la couche choisie, le sélecteur passe à la première qui reste et le dit.

**L'agent** (section 8) crée un sélecteur, règle sa liste, relie un widget et corrige un jeu par couche, comme
l'édition.

### 2 ter. Les widgets d'option (révision du 2026-12-08)

Une option du filtre spatial se règle à l'usage par **un widget à part**, comme la ligne du tampon dans FILTERING :
bouton-clé à gauche, contrôle natif à droite. Quatre types, un par option de FILTERING :

| Widget | Contrôle (celui de FILTERING) | Ce qu'il règle à l'usage |
|---|---|---|
| **Tampon** | `QgsDoubleSpinBox` du tampon, type et segments | la distance du tampon |
| **Prédicats** | `QgsCheckableComboBox` des prédicats du catalogue | les prédicats cochés |
| **Cibles** | liste à cocher des couches | les couches à filtrer, parmi celles que l'auteur propose |
| **Combinaison** | combos d'opérateurs (source, autres couches) | comment le filtre se combine au filtre d'avant |

```
[◉] Réseau     [ MRO Lyon          ▾ ]   Couche
[◉] Éléments   [ ☑ MRO-012, MRO-015 ▾ ]   Filtre spatial
    🔒 Intersect · AND · tampon ← Tampon · cibles ← Cibles
[◎] Tampon     [ 50 m        ][ ▾ ]     pilote « Éléments »
[◈] Cibles     [ ☑ Bâtiments, PBO ▾ ]     pilote « Éléments »
[Filtrer] [Undo] [Redo] [Unfilter]
```

- **Relier** : en édition, un widget d'option a l'option **« Pilote : »**, une case par filtre spatial du panneau ;
  il peut en piloter plusieurs (un seul tampon pour les filtres MRO et POP). Une option d'un filtre est pilotée par
  un widget au plus.
- **La valeur** est celle du widget d'option, réglée à l'usage et gardée dans le panneau comme un choix ; l'auteur
  en donne la valeur de départ en édition. Tant qu'un filtre est piloté, sa propre valeur de cette option est
  ignorée et gardée : elle revient s'il n'est plus relié. Le résumé du filtre dit quelle option est pilotée
  (« tampon ← Tampon »).
- **Bornes fixées en édition** (appel du concepteur) : le Tampon a une plage (0 à 10 000 m par défaut), les Cibles
  la liste des couches proposées (vectorielles), les Prédicats tous ceux du catalogue, BBOX compris. Une cible qui
  est la source d'un filtre piloté (sélecteur de couche compris) n'est pas appliquée à ce filtre, et c'est dit.
- **À l'usage**, changer une valeur ne lance rien, sauf « appliquer automatiquement » ; elle compte dans les critères
  du panneau (le panneau dit qu'il n'est plus à jour tant qu'on n'a pas relancé). Un widget d'option qui ne pilote
  rien est grisé, avec la raison.
- **Même mécanisme que le sélecteur de couche** : un widget qui en règle d'autres, relié en édition ; le moteur
  reçoit, pour chaque filtre, ses réglages où les valeurs pilotées ont remplacé les siennes.
- **L'agent** crée un widget d'option, le relie et en règle la valeur, comme l'édition.

### 3. Lancer un panneau

**Filtrer** applique tout le panneau, en un passage :

1. On part de l'état que chaque couche touchée avait **avant le panneau** (instantané pris à la première
   application). Cet état — le filtre d'avant de chaque couche — est **écrit dans le projet** (appel du
   concepteur) : Unfilter remet un filtre FILTERING antérieur même après réouverture du projet. Aujourd'hui
   l'Unfilter d'un panneau rouvert vide le filtre de ses cibles spatiales.
2. Les widgets actifs s'appliquent **dans leur ordre** :
   - un filtre spatial au choix non vide filtre **sa couche source** sur les éléments choisis (opérateur
     « source » ; option « filtrer aussi la source », révision du 2026-12-08), puis **ses cibles** par ses prédicats et son tampon (opérateur « autres couches ») ; chaque couche
     se combine à l'état où le passage l'a laissée jusque-là ;
   - Catégories et Plage ajoutent leur condition à leur couche, comme aujourd'hui (`runner.apply`,
     `widgets.recomposed`).
3. Le passage entier est **un seul pas** d'Undo, tout-ou-rien (une étape qui échoue défait les précédentes), et se
   termine par le zoom de FILTERING (`auto_zoom_to_filtered`, réglage
   `APP.OPTIONS.EXPLORATION.auto_zoom_on_filter`) sur la source du dernier filtre spatial appliqué.

- **Relancer remplace** : un nouveau Filtrer repart de l'état d'avant le panneau, pas de son propre résultat.
  **Unfilter** remet chaque couche dans cet état (un filtre FILTERING antérieur reste). **Undo / Redo** sont ceux du
  panneau (`adapters/modules/runner.py`, une `CrossOperation` par passage) ; rien n'entre dans `HistoryService`.
- **Couche changée depuis** (appel du concepteur) : quand une couche ne porte plus ce que le panneau y a laissé
  (FILTERING, un autre panneau, l'agent ou l'utilisateur l'a changée), **Unfilter la laisse telle quelle** et le dit
  (la règle actuelle, « Changed since, left as is ») ; **Relancer** repart de son état actuel, qui devient son état
  d'avant le panneau. Un panneau n'écrase donc jamais ce qu'un autre geste a fait après lui.
- **Cascade** : un filtre spatial dont les cibles contiennent la couche source d'un autre, placé avant lui, réduit
  ce que cet autre propose (le POP choisi ne laisse que ses MRO). 
- **Ce que propose un choix** (appel du concepteur, anti-objectif 5) : les éléments de sa couche source **dans l'état
  d'avant son propre filtre** — état d'avant le panneau, plus l'effet des widgets placés avant lui — et non la
  couche telle que le panneau l'a laissée. On peut donc toujours rechoisir. Un élément choisi qui n'est plus
  proposé est décoché.
- **Quand la cascade se met à jour** (appel du concepteur) : quand le filtre en amont est appliqué. Avec « appliquer
  automatiquement », c'est à chaque changement de choix.
- **Appliquer automatiquement** : tout changement d'un choix (éléments, couche d'un sélecteur) ou d'un widget
  d'option relance Filtrer ; jamais deux
  passages à la fois, le dernier changement gagne.
- **Moteur** : le moteur natif, par l'entrée de la section 9 ; un filtre spatial = une tâche native, les tâches d'un
  passage en série. `modules_controller.run` devient asynchrone ; le panneau dit qu'il travaille, comme FILTERING.

### 4. À l'usage

```
[◉] POP        [ POP Lyon-Est            ▾ ]     choix simple
    🔒 filtre MRO, Bâtiments, PBO · Intersect
[◉] MRO        [ ☑ MRO-012, MRO-015      ▾ ]     choix multiple, réduit au POP choisi
    🔒 filtre Bâtiments, PBO, Routes · Intersect · AND · tampon 50 m
[▥] Surface m² [ ▁▃▇█▆▃▂▁  120 – 450 ]           Plage, affichage histogramme
[Σ] Bâtiments  1 204 filtrés
[Filtrer] [Undo] [Redo] [Unfilter]               barre d'actions du panneau, existante
```

- **Panneau en lignes** (comme FILTERING) : chaque widget est une ligne native — bouton-clé à gauche, contrôle à
  droite — ; le résumé 🔒 d'un filtre spatial est en retrait sous son choix.
  Le nom du widget ne s'affiche que si **« Afficher le nom »** est coché pour lui (`show_title`, faux par défaut).
- **Panneau en groupes** (comme EXPLORING) : chaque widget est un groupe repliable, titré, toujours nommé.
- Contrôles : les classes de FILTERING et d'EXPLORING (`QgsFeaturePickerWidget`, la liste à cocher d'éléments,
  `QgsFieldExpressionWidget`, `QgsCheckableComboBox` des prédicats, combos d'opérateurs, `QgsDoubleSpinBox` du
  tampon, combo du type, `QgsSpinBox` des segments), remplies par le catalogue ; hauteurs, marges et espacements des
  constantes natives (`ui/layout/mockup_layout.py`).
- Aucun bouton « Configure », aucun menu par widget à l'usage.

### 5. En édition

La session d'édition est celle de #794 (crayon, Ctrl+Shift+E, Done, Discard). Dans la session :

- chaque widget montre **toutes** ses options, réglables en place ; son en-tête porte la poignée ⠿ (l'ordre des widgets est l'ordre d'application), **⋯** (nom, « Afficher
  le nom », icône) et ✕ ;
- le formulaire d'un widget (couche, champ, agrégat, affichage) est en place, dans le panneau : il n'y a plus de
  fenêtre par widget ni de bouton « Configure » (`WidgetEditor` sait déjà s'afficher embarqué) ;
- **« + Ajouter un widget »** reste en bas du panneau tant qu'on édite, avec les cinq types ; le widget arrive en
  place avec la couche courante du dock par défaut ;
- **⋯ du panneau** (barre de session, « Panel options ») : nom, icône, lignes ou groupes, en haut ou en bas,
  appliquer automatiquement.

### 6. Créer un panneau : le bouton +

- **Un + à la fin de chaque rail** (haut et bas) ; le panneau naît sur le rail du + cliqué.
- Le + ouvre un **menu**, plus de fenêtre à remplir d'abord :
  - **Depuis FILTERING** : copie la couche courante, son choix d'EXPLORING (mode, expression, éléments) et ses
    réglages de FILTERING (centroïdes, tampon par expression et simplification compris) dans un filtre spatial ;
    indisponible, avec la raison, quand la couche courante n'est pas vectorielle ou est un service web. Appels du
    concepteur : **sans rien de choisi** dans EXPLORING, le filtre est créé avec un choix vide et ne filtre rien
    tant qu'on n'a pas choisi d'éléments dans le panneau (FILTERING, lui, filtrerait par toute la source) ;
    **au-delà de 200 éléments cochés**, le mode et l'expression d'affichage sont copiés, pas les éléments, et le
    panneau le dit ;
  - **Panneau vide** ;
  - **Copie de ▸** un panneau existant.
- Le panneau est créé tout de suite, nommé d'après sa couche source (ou « Panneau N »), en lignes, et s'ouvre en
  édition ; nom, icône, disposition et place se règlent dans la session.
- Déplacer un panneau en haut ou en bas existe (glisser sa puce sur l'autre rail, menu de la puce) et s'ajoute aux
  options du panneau.
- Le + reste grisé avec sa raison à 8 panneaux, pendant une opération, ou sur un projet d'un format plus récent.

### 7. Catégories et Plage

- **Catégories** (`values`) reçoit un affichage : liste à cocher (actuel) ou **barres cliquables** (un clic coche ou
  décoche la catégorie ; la barre montre le nombre d'entités).
- **Plage** (`range`) reçoit un affichage : curseurs (actuel) ou **histogramme à brosser** (on tire une plage sur
  l'histogramme du champ).
- Les deux affichages d'un widget sont deux vues de la même valeur ; l'affichage est une option du widget, réglée en
  édition. Le tableau de bord de l'agent, qui partage ces types, accepte l'option.
- **Graphique** reste une vue qui ne filtre pas.

### 8. L'agent

L'agent a déjà `create_module`, `set_module`, `remove_module`, `create_widget`, `remove_widget`
(`adapters/agent/modules_tools.py`). Il reçoit de quoi faire tout ce que l'édition fait :

- créer un filtre spatial (mêmes réglages, même validation `check_layer_changes`) ;
- **régler un widget existant**, **l'ordre** des widgets, les **options du panneau** (disposition, place,
  automatique) ;
- **lancer** un panneau (filtrer, unfilter, undo, redo).

Ce qu'il change reste annulé avec son tour, et il n'intervient pas pendant une session d'édition (comportement
actuel).

REST et MCP n'ont aujourd'hui aucun outil de panneau (pas même `create_module` ou `create_widget`, branchés dans
le chat seulement). Ils reçoivent les mêmes capacités **dans une PR à part, après la 7** (appel du concepteur) :
elle double à peu près la surface (accesseur, routes, outils MCP) et doit dire ce qui remplace « annulé avec son
tour » hors du chat.

### 9. Le socle sans duplication

**Catalogue d'options et BBOX (PR 1, fusionnée le 2026-12-07, #800 — plan
`2026-12-07-filter-options-catalog-bbox.md`).** Un module
`filtermate_core/domain/filter_options.py` définit une fois prédicats (libellés, alias, forme SQL par dialecte,
code QGIS, fonction d'expression, méthode `QgsGeometry`), opérateurs de combinaison et types de tampon ; toutes les
listes du plugin le lisent. BBOX : la boîte de la cible intersecte la boîte d'**au moins un** élément source (après
tampon), élément par élément, jamais celle de leur union ; `&&` en PostGIS ; SpatiaLite et GeoPackage passent la
main au moteur OGR, qui compare les boîtes entité par entité ; `boundingBoxIntersects` dans le moteur cross ;
ajouté en dernier (index 8). Un fichier lu par OGR (GeoPackage, Shapefile…) est alors lu en entier par une
expression sur ses bornes : son filtre par rectangle teste la forme des entités, pas leur boîte (vu au banc le
07/12, revue finale). Sur un service web, seules les entités que le service renvoie pour le rectangle de la
source sont comparées. Suite prévue, hors des sept PR : BBOX écrit en SQL sur l'index spatial pour GeoPackage et
SpatiaLite (1,5 s aujourd'hui pour lire 400 000 entités d'un GeoPackage).

**Entrée du moteur natif sans le dock (PR 2).** Aujourd'hui FILTERING donne à `FilterEngineTask` un dict au format
de `PROJECT_LAYERS` (`infos` / `filtering` / `task`), construit depuis les widgets du dock et la couche courante
(`get_task_parameters`, `sync_ui_to_project_layers`).

- **Une seule construction** de ce dict à partir de : couche source, éléments choisis (ou expression), réglages
  `filtering` (la forme de la section 2), filtre précédent à combiner. FILTERING l'emploie après avoir lu ses
  widgets ; un panneau l'emploie directement. Elle n'écrit pas `PROJECT_LAYERS` et ne lit ni la couche courante ni
  les widgets du dock.
- **La lecture d'un choix** (mode + expression + éléments → entités et expression de sélection) est partagée de
  même entre EXPLORING et le panneau.
- Ses entrées comprennent les réglages hors `FILTERING_KEYS` (centroïdes, tampon par expression, simplification).
- FILTERING garde ses deux états « toutes les entités de la source » (sélection multiple sans rien de coché ;
  expression vide ou réduite à un champ, où la source n'est pas filtrée, `skip_source_filter`) : la construction
  les porte pour lui, un panneau ne les demande jamais.
- La lecture distante du choix d'une source de service web (`exploring_controller._remote_features`) n'est pas
  extraite : un panneau refuse ces sources.
- Le lancement garde les gardes de `manage_task('filter')` (déchargement, opération d'API en cours, couches
  dépendantes, registre des backends).
- La fin de tâche (`adapters/filter_result_handler.py`) sépare ce qui vaut pour tout filtre (zoom) de ce qui ne
  vaut que pour le dock (historique de FILTERING, rafraîchir ses widgets).
- Aucun changement visible : bancs et tests de FILTERING identiques avant et après.

## Livraison

Sept PR, puis une huitième pour REST et MCP, chacune avec son plan, fusionnée quand elle est verte (tests, bancs
LTR et latest, archive validée) :

1. Catalogue d'options + BBOX partout (fusionnée, #800).
2. Entrée du moteur natif sans le dock.
3. Le filtre spatial : type, conversion de `cross`, choix (simple, multiple, expression), résumé, lancement (ordre, cascade, remplacer, historique du panneau, zoom).
4. L'édition en place (plus de fenêtre par widget, « Ajouter un widget », options du panneau) et
   l'affichage natif (lignes, groupes, hauteurs). Déjà fait par #806 : plus de « Configure » à l'usage, réglages
   en session seulement, « Afficher le nom ».
4 bis. Les widgets qui en pilotent d'autres : le sélecteur de couche (section 2 bis : le type Couche, « Suit »,
   les jeux par couche devinés puis corrigés en place, le passage d'une couche à l'autre) et les widgets d'option
   (section 2 ter : Tampon, Prédicats, Cibles, Combinaison, « Pilote »), sur le même mécanisme de liaison. Appel du concepteur : après la 4, parce que les jeux par
   couche se corrigent dans le formulaire en place ; la PR 3 réserve déjà dans le modèle du filtre spatial la
   place des jeux par couche, pour ne pas le convertir deux fois.
5. Le + en menu sur chaque rail, « Depuis FILTERING », appliquer automatiquement.
6. Catégories en barres cliquables, Plage en histogramme à brosser.
7. L'agent.
8. REST et MCP (PR à part).

## Vérification attendue

- Tests unitaires par PR (catalogue ; construction des paramètres identique depuis le dock et depuis des réglages
  équivalents ; modèle et conversion du filtre spatial ; ordre, cascade, remplacer ; menu du +).
- **Parité** au banc headless : pour un même choix et les mêmes réglages, FILTERING et un filtre spatial de panneau
  filtrent les mêmes entités sur la source et les cibles (GeoPackage/OGR, Spatialite ; PostGIS par le banc Docker
  existant s'il tourne).
- Banc d'un panneau à deux filtres en cascade : rechoisir reste possible après Filtrer ; Undo, Redo et Unfilter
  remettent toutes les couches.
- Unfilter après réouverture du projet remet le filtre FILTERING d'avant ; une couche changée depuis est laissée
  telle quelle et c'est dit.
- « Depuis FILTERING » sans rien de choisi (choix vide), avec plus de 200 éléments (éléments non copiés, c'est
  dit), avec des centroïdes et un tampon par expression (copiés, même résultat que FILTERING) ; une source de
  service web est refusée avec sa raison.
- **FILTERING inchangé** : un Filtrer de panneau ne modifie ni les widgets ni `PROJECT_LAYERS` de FILTERING ; bancs
  de FILTERING identiques avant et après la PR 2.
- Un projet avec un panneau `cross` de la 5.1.5 s'ouvre converti ; rouvert dans la 5.1.5, le nouveau type est gardé
  tel quel.
- Nouvelles chaînes dans les 34 catalogues ; `publish_qgis.py --validate-only`.

## Décision du 2026-12-08 : des widgets d'option, pas d'option dans le widget

La version du 07/12 laissait l'auteur rendre une option (tampon, prédicats, cibles…) « visible » dans le filtre
spatial, en ligne en retrait sous son choix. Avec la règle du 08/12 (« une fois le mode édition désactivé on ne
touche plus les paramètres du widget »), Simon a d'abord retiré toute option réglable à l'usage, puis s'est ravisé :
une option peut se régler à l'usage, **par un widget spécifique, comme le tampon dans FILTERING** (section 2 ter),
qu'on relie en édition aux filtres qu'il pilote. Le filtre spatial lui-même ne montre que son choix et son résumé
🔒 ; la bascule 👁 / 🔒 sort du design.

## Laissé au constructeur

- Les noms internes (type du filtre spatial, champs enregistrés, outils de l'agent) et l'emplacement des modules.
- Comment un choix lit sa couche dans l'état d'avant son filtre (copie de la couche avec ce filtre, ou expression).
- La forme SQL / expression de BBOX par backend, tant que le sens est tenu.
- Le dessin exact du résumé, de « Pilote : » et « Suit : » en édition, des barres cliquables et de la brosse de l'histogramme.
- Le découpage en tâches de chaque PR.
- Le dessin de la liste des couches d'un sélecteur en édition et des lignes « par couche » d'un widget qui suit.
