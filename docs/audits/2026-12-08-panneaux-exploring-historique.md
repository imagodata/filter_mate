# Audit du 8 décembre 2026 : panneaux sur mesure, mode édition, EXPLORING, historique et boutons d'action

Périmètre demandé : le mode édition des panneaux, les widgets de filtre des panneaux sur mesure, EXPLORING,
les liens entre eux et entre panneaux, l'historique et la barre d'actions (Filtrer, Undo, Redo, Unfilter), les
boutons d'action d'EXPLORING (zoom, suivi, clignotement, synchronisation), ce que l'agent sait construire,
puis des propositions : interface, parcours de travail, nouveaux widgets.

## Comment lire ce document

- **Référence du code** : `main` à `66b7370a9` (matin du 8 décembre). Les numéros de ligne sont ceux de ce
  commit (`git show 66b7370a9:<fichier>`). Trois fusions sont arrivées pendant l'audit : #806 (réglages d'un
  widget en session d'édition seulement, source filtrée, « Afficher le nom »), puis #807 et #808 (note de
  conception révisée : sélecteur de couche, widgets d'option). Deux autres ont suivi l'après-midi : #810
  (lot 1 de la PR 3 : type `spatial`, état d'avant le panneau) et #811 ; les correctifs du § 2 sont posés
  dessus. Pour les fichiers que #806 a changés
  (`layout_editor.py`, `modules_controller.py`, `module_editor.py`, `cross_row.py`, `module_tab.py`,
  `apply_plan.py`, `cross.py`, `model.py`), je cite la fonction quand la ligne a bougé.
- **« La note de conception »** désigne `docs/superpowers/specs/2026-12-07-panel-spatial-filtering-design.md`
  (panneaux composites, huit PR dont les deux premières sont fusionnées), dans sa révision du 8 décembre.
- **Méthode** : six lectures indépendantes, chacune de bout en bout sur ses chemins de code ; les constats les
  plus graves rejoués par des scripts de test jetables contre le code réel ; quatre comportements de QGIS
  sondés dans l'image `qgis/qgis:ltr` (3.44) ; le correctif de l'audit vérifié au banc dans QGIS.
- **Preuve** : *prouvé* = reproduit par un script ou un banc ; *sondé* = le comportement de QGIS dont dépend
  le constat a été observé dans QGIS 3.44 ; *lu* = établi par la lecture du code, non exécuté.
- **Gravité** : **P1** = un filtre perdu ou faux sans que l'utilisateur le voie, ou un plantage ; **P2** =
  résultat faux ou action impossible dans un cas courant ; **P3** = gêne, incohérence ou cas rare.
- Les constats portent un identifiant par domaine : `W` widgets et panneaux, `L` liens entre auteurs de
  filtres, `E` EXPLORING, `H` historique et barre d'actions, `M` mode édition, `A` agent. Le plan (§ 9) les
  reprend.

## 1. En bref

Environ 110 constats, dont 7 P1. Cinq P1 et une douzaine de P2 et P3 ont été corrigés pendant l'audit, en
cinq PR fusionnées le jour même (§ 2) ; deux P1 restent (§ 3). Six causes expliquent la plupart des autres.

1. **Le filtre d'une couche a neuf auteurs et trois règles d'écriture.** FILTERING remplace, les widgets de
   champ ajoutent leur condition, la liste spatiale d'un panneau remplace, Undo de FILTERING restaure sans
   regarder, un favori écrit sans historique. Tant que chaque auteur n'a pas la même règle (« je retire ce
   qui est à moi, je garde le reste »), deux panneaux, ou un panneau et FILTERING, se marchent dessus. C'est
   la racine des problèmes de lien (§ 4).
2. **EXPLORING agit sur des choix que l'écran ne montre plus.** Une liste entièrement décochée, un
   sélecteur vidé ou une sélection effacée sur la carte laissent l'ancien choix en mémoire : Zoom, Identify
   et Filtrer s'en servent (§ 5.2). La liste décochée (#812) et le sélecteur vidé (#816) sont corrigés.
3. **Cinq piles d'historique derrière un seul jeu de boutons.** Undo vise tantôt le panneau qui a eu le
   focus en dernier, tantôt l'agent, tantôt FILTERING ; Unfilter suit une sixième mémoire (SQLite) que Undo
   ne connaît pas ; l'historique de FILTERING survit au changement de projet (§ 5.3).
4. **Le mode édition sort proprement depuis #794, mais Discard a des angles morts** : il efface des réglages
   faits dans un panneau que la session avait quitté, et laisse le projet marqué modifié (§ 5.4).
5. **L'agent sait construire un panneau, pas s'en servir.** Il crée panneaux et widgets, mais ne peut ni
   régler leurs valeurs, ni lancer Filtrer, ni modifier un widget, ni relire ce qu'il a construit. Le mot
   « panneau », celui de l'interface, ne lui donnait pas ses outils : corrigé pendant l'audit (§ 2, § 5.5).
6. **Un panneau n'a aucune action sur la carte.** Pas de zoom après Filtrer, pas de clignotement des
   éléments choisis, alors que les briques existent et ne dépendent pas du dock (§ 5.2, § 8).

## 2. Corrigé pendant l'audit

Cinq PR, fusionnées le 8 décembre au fil de l'audit. Chacune a été vue échouer puis passer, en test unitaire
et dans QGIS 3.44.

**#814 — un panneau remplace ses propres conditions et laisse ce que les autres ont filtré**
(`adapters/modules/runner.py`). Quatre défauts qui avaient la même cause : le lanceur ne reconnaissait ce qu'un
panneau avait écrit que par l'empreinte du filtre entier et par le texte entier de chaque condition.

| Constat | Avant | Après |
|---|---|---|
| **P1, prouvé.** Les conditions d'un panneau s'accumulaient. | Une plage 10–20 élargie à 5–50 donnait `10–20 AND 5–50` : on ne pouvait jamais élargir, et Unfilter laissait la condition sur la couche en affichant « rien d'appliqué ». Même chose pour des valeurs avec NULL coché. | Le panneau relit ses conditions comme le filtre les rend (coupées à chaque `AND`) : il les remplace et les reprend. Les projets enregistrés avant sont lus de la même façon. |
| **P1, prouvé.** Une liste spatiale qui n'avait jamais filtré effaçait le filtre des autres. | Il suffisait qu'une liste nomme une couche cible, sans rien de coché : au deuxième Filtrer ou à Unfilter, le filtre posé là par FILTERING ou un autre panneau était perdu. | Seule une couche qu'une liste a vraiment filtrée est tenue pour « au panneau seul ». |
| **P2, prouvé.** Deux panneaux sur une même couche se bloquaient. | Après le panneau B, le panneau A affichait « The layers no longer carry this filter », et son Unfilter ne retirait rien. | Là où le filtre a changé depuis, Unfilter reprend celles de ses conditions qui tiennent encore, laisse le reste, et lâche la couche. La ligne d'état suit la même règle. |
| **P2, lu puis testé.** Undo et Redo oubliaient une couche laissée telle quelle. | La couche « changée depuis » était sautée puis oubliée, et deux couches de même nom étaient confondues. | L'entrée est gardée, repérée par l'identifiant de la couche. |

Ce correctif a été relu deux fois par un relecteur indépendant. La première relecture a trouvé deux régressions,
corrigées avant fusion : l'état des panneaux, lu deux fois par seconde, redécoupait le filtre à chaque fois
(2 s pour 100 000 identifiants), et un panneau ne lâchait plus une couche vidée par ailleurs. La seconde a
trouvé qu'après un Filtrer sur une couche changée depuis, Unfilter remettait les anciennes conditions du
panneau : corrigé aussi. Il a été rebasé sur le lot 1 de la PR 3 (#810, « état d'avant le panneau »), fusionné
entre-temps.

**#809 — un widget survit à un champ renommé, écrit autrement ou de dates** (W1, W2, W4).

- W1 (P1) : une liste spatiale dont le champ clé avait disparu levait `KeyError` à l'ouverture des panneaux.
  Elle s'ouvre, dit qu'elle ne peut pas filtrer, et le reste quand sa couche change.
- W4 : un widget garde le nom du champ tel que la couche l'écrit (`name` tapé pour `Name`).
- W2 : un widget de valeurs sur une date proposait `PyQt5.QtCore.QDate(2020, 1, 1)` et filtrait avec. Les dates
  et les heures sont leur texte ISO.

**#812 — EXPLORING : des entités décochées ne sont plus le choix** (E1, P1). Tout décocher dans la liste
multiple, ligne par ligne ou par « De-select All », laissait l'ancien choix en mémoire : Zoom, Identify et
Filtrer s'en servaient, et le rechargement après le filtre les recochait. Une liste vide annoncée par le widget
vide maintenant cette mémoire ; les listes que le programme vide lui-même (rechargement, synchronisation depuis
la carte) ne sont jamais annoncées et gardent le choix.

**#816 — EXPLORING : un sélecteur simple vidé à la main n'est plus le choix** (E2, P1). Le sélecteur
du choix simple a une ligne vide en tête de liste. La choisir annonçait « aucune entité », que le dock
abandonnait : l'entité mémorisée pour survivre à un rechargement restait le choix. Zoom, Identify et Filtrer
allaient à l'entité que l'utilisateur venait de lâcher, le garde-fou « No entity selected » ne se déclenchait
jamais, et le rechargement après le filtre la réaffichait (prouvé dans QGIS 3.44). Le dock prévient maintenant
son contrôleur, qui oublie l'entité mémorisée et vide le cache. Le programme vide aussi ce sélecteur à un
changement de couche : il le fait désormais sans signal, pour que seul un geste soit annoncé.

Relu par un relecteur indépendant, qui a vérifié le comportement du sélecteur dans les sources de QGIS 3.44 :
deux défauts de la première version ont été corrigés avant fusion (une lecture tardive sur un service web, une
entité pas encore lue prise pour un sélecteur vide). Reste à trancher : une recherche tapée qui ne trouve rien,
ou un filtre qui vide la couche, ne vide pas le choix.

**#813 — l'agent : le mot « panneau » atteint ses outils, et leurs réponses en disent plus** (A3, A5, A6,
A7, A8, A13, A14, une partie de A9).

- « Crée un panneau Zones… » offre les outils des panneaux et joint leur skill ; un widget demandé « dans le
  panneau Zones » ne part plus dans le tableau de bord d'AGENT. Un panneau de QGIS ou une section de FilterMate
  n'en est pas un.
- `create_widget(module_id=…)` est lu comme `module` ; un panneau se désigne par son identifiant ou par son
  titre ; un panneau inconnu reçoit la liste des panneaux.
- La disposition (`layout`) est dans les schémas de `create_module` et `set_module`, et dans leur réponse.
- `create_widget` dans un panneau nomme le widget créé.
- Les descriptions disent où va un widget sans `module`, ce que sont les arguments d'une liste spatiale, et
  qu'un identifiant `m1.w1` est un widget de panneau ; la skill `modules` parle de panneaux.
- **Preuve que l'agent construit** : le banc `check_modules_workflow.py` crée dans QGIS, par les outils seuls,
  un panneau, un widget de chaque type (liste spatiale avec ses options, plage, valeurs, statistique,
  graphique), place un widget en tête, change la disposition, puis Filtre et Unfilter (10 contrôles).

**Vérification.** Tests unitaires nouveaux dans `tests/unit/adapters/modules/test_runner_filters.py` (17),
`tests/unit/ui/controllers/test_exploring_unticked_choice.py` (9), `tests/unit/ui/test_single_picker_emptied.py`
(9), `tests/unit/adapters/test_modules_tools.py` (11 cas) et les fichiers de l'agent ; banc `check_modules_workflow.py` dans QGIS LTR, 61 contrôles passés sur
61 le soir du 8 décembre ; jeux `FM_ONLY=untick` et `FM_ONLY=clear` du banc GUI ; flake8 et archive validée pour chaque PR. La
suite unitaire entière n'a pas été rejouée sur l'arbre final (la machine manquait de mémoire, plusieurs
sessions y travaillaient) : chaque PR a passé les tests de tous les fichiers qui nomment le code touché. Le
banc GUI entier garde six échecs déjà présents sur `main` (menus de section, ordre du rail, chien de garde de
12 minutes).

**Reste de ce côté.** Supprimer un panneau ignore encore les couches sautées (W5). Ce que la relecture a
trouvé dans le chemin spatial du lanceur est transmis à la PR 3, qui le remplace : une liste qui ne tourne plus
fait repartir sa cible de rien au lieu de l'état d'avant le panneau ; une cible spatiale changée depuis garde
l'ancienne liste du panneau dans cet état. Un fournisseur qui réécrit le filtre, modifié ensuite par un autre
auteur, laisse les conditions du panneau sur la couche (« Changed since »), comme avant.

**Lot 4 — l'historique de FILTERING** (#819 à #822, fusionnées le 8 décembre au soir, lancé par Simon le même
jour). Chaque PR a son banc dans QGIS LTR, vu échouer sur `main` puis passer.

| Constat | Correctif | Ce qui change |
|---|---|---|
| **L2** (P1) et **H17** | #819 | Une couche filtrée depuis l'étape (panneau, agent, favori) est laissée telle quelle, garde son étape et l'utilisateur est prévenu ; une cible qui refuse son filtre aussi. Un second Undo sur la même étape passe outre (sinon une couche laissée pour de bon bloquait toute la pile). Une couche sans filtre (après Unfilter) est restaurée. L'étape enregistre le filtre de plus de 1 Mo posé en différé. Deux relectures indépendantes. Banc `tests/qgis_headless/check_filtering_undo.py`. |
| **H3**, **H4** | #820 | Un filtre est une seule étape (plus d'« Initial state » ni de « Pre-filter state ») ; un Filtrer refusé, annulé ou en échec ne vide plus Redo. Sur `main`, deux filtres faisaient six entrées. |
| **H6**, **H12** | #821 | Unfilter est une étape qu'Undo défait (décision de Simon : Unfilter retire tout, Undo est le pas en arrière) ; sur `main`, Undo après Unfilter laissait la couche vide. Sans cible cochée, Unfilter et Reset trouvent les autres couches filtrées. Jeu GUI `FM_ONLY=unfilter_undo`. |
| **H5** | — | **Non reproduit.** La tâche Unfilter vide toutes ses couches (`filtering_orchestrator.execute_unfiltering`) ; le chemin SQLite qui « reculait d'un pas » (`subset_management_handler.unfilter_action`) n'est plus atteint par elle. Le libellé « All filters cleared » est donc juste. |
| **H1**, **H8**, **H11** | #822 | L'historique est vidé quand le projet est fermé ou remplacé. Undo et Redo sont grisés et refusés pendant une tâche de filtre. Comparer s'arrête de nouveau sur Filtrer, Undo et Unfilter après le premier filtre (il écoute `launchingTask`). |

Limites notées dans #819 : un filtre différé refusé plus tard laisse son texte dans l'étape en mémoire ; une
restauration que le fournisseur réécrit (cast PostgreSQL) peut passer pour « changée depuis » (un clic de plus) ;
Undo et Redo de l'API REST / MCP restaurent encore tout ; deux barres de message pour un refus.

## 3. Le P1 qui reste

**L2 — Undo et Redo de FILTERING restauraient sans regarder ce que porte la couche** : **corrigé par #819**
(§ 2, lot 4).

**L1 — La liste spatiale d'un panneau remplace tout le filtre de ses cibles** (*prouvé au niveau du
combinateur*). `runner.apply` appelle le filtre spatial avec `operator=None`, qui veut dire « remplacer ».
Ce que FILTERING, un autre panneau, un widget du tableau de bord ou l'agent avait posé sur la cible est
perdu, et la cible peut même s'élargir. Deux listes d'un même panneau vers une même cible : la seconde
gagne, on n'obtient pas l'intersection (W7). **Limite connue du lot 1**, que la PR 3 des panneaux composites
règle par construction (moteur natif, combinaison, « état d'avant le panneau ») : à ne pas corriger à part.

## 4. Les liens : qui écrit le filtre d'une couche

### 4.1 Neuf auteurs, trois règles

| Auteur | Ce qu'il écrit dans `subsetString` | Ce qu'il fait du filtre des autres | Historique, annulation |
|---|---|---|---|
| FILTERING, Filtrer | Par défaut il remplace ; avec un opérateur, `(ancien) OP (nouveau)` | Par défaut : effacé | Pile vecteur du dock ; Undo restaure sans regarder (L2) |
| FILTERING, Unfilter | Recule d'une ligne dans `fm_subset_history` (SQLite) | Effacé | Aucune pile ; non annulable (H5, H6) |
| Panneau, plage ou valeurs | Ses conditions, jointes par `AND` | Gardé (depuis le correctif du § 2) | Pile du panneau |
| Panneau, liste spatiale | `clé IN (…)` sur chaque cible ; depuis #806, `clé IN (choisis)` sur la source aussi | **Effacé sur les cibles** (L1) | Pile du panneau |
| Panneau, Unfilter, Undo, Redo | Retire ses conditions ; remet à vide une cible spatiale si elle est intacte à la lettre | Gardé ; couche changée = laissée et dite | Pile du panneau |
| Tableau de bord AGENT | Ses conditions, jointes par `AND` | Gardé ; relâche ses widgets si leur condition disparaît | Tour d'agent |
| Outils de l'agent | Remplace (`operator` absent) | Effacé | Pile des tours ; Undo saute les couches changées depuis |
| Favori | Écrit source et cibles directement | Effacé | **Aucun** (L4) |
| Unfilter intelligent (bulle) | Remet le filtre de base | Effacé, y compris les conditions des panneaux, sans mettre à jour ce qu'ils croient tenir | Pile que personne ne lit (L3) |

Les cas où le résultat surprend :

- FILTERING puis liste spatiale d'un panneau sur la même cible : le filtre de FILTERING est écrasé (L1).
- Panneau puis FILTERING sans opérateur : la condition du panneau est écrasée ; le panneau l'affiche
  (« no longer carry »), ce qui est juste.
- Panneau puis Undo de FILTERING : la condition du panneau disparaît en silence (L2).
- Panneau puis Unfilter « toutes les couches filtrées » : tout est effacé, sans Undo (L3).
- Tableau de bord puis liste spatiale : écrasé (L1).

### 4.2 Constats

| Id | Gravité | Preuve | Constat | Piste |
|---|---|---|---|---|
| L1 | P1 | prouvé | Voir § 3. | PR 3 des panneaux composites |
| L2 | P1 | lu | Voir § 3. | Vérifier avant de restaurer |
| L3 | P2 | lu | L'Unfilter intelligent n'est pas annulable : `unfilter_menu_controller.py:366-386` écrit dans une pile (`_api_service()`, clé de couche) qu'aucun bouton ni la page Historique ne lit (`history_controller.py:431-435`). Il efface aussi les conditions des panneaux sans les prévenir. | L'enregistrer sous la clé que la barre lit ; prévenir les panneaux |
| L4 | P2 | lu | Appliquer un favori écrit les filtres sans historique et sans vérifier qu'une opération est en cours (`favorites_spatial_handler.py:707-760`, `favorites_controller.py:318-362`). | Passer par une opération enregistrée |
| L5 | P2 | lu | La liste multiple d'EXPLORING n'est pas rechargée quand un autre que FILTERING change le filtre de la couche courante ; seul le sélecteur simple l'est (`filter_mate_dockwidget.py:436-438`, `487-525`). Cocher une entité masquée fait retomber sur `setFilterFids(valeurs de clé)` (`:4628-4631`), faux quand la clé n'est pas le fid. | Recharger sur `subsetStringChanged` |
| L6 | P2 | lu | Depuis #806 (décision du 08/12, option cochée par défaut), une liste spatiale filtre aussi sa source sur les éléments choisis. Après Filtrer, la liste ne propose plus que ceux-là : pour en choisir d'autres il faut Unfilter d'abord. C'est l'anti-objectif 5 de la note de conception (« ne plus pouvoir rechoisir »), qu'elle règle en proposant « l'état d'avant son propre filtre » : tant que la PR 3 n'est pas là, l'option est livrée sans son garde-fou. Cas voisin : si les éléments choisis ne sont plus visibles, la ligne est sautée mais `clé IN (…)` est quand même écrit sur la source, qui peut se retrouver vide. | PR 3 ; d'ici là, ne pas écrire la condition d'une ligne sautée |
| L7 | P2 | lu | Des éléments choisis mais invisibles (source filtrée ailleurs) sont perdus au clic suivant, et le libellé de la liste compte faux (`CrossRow._changed`, `_caption`). | Les décocher explicitement et le dire, comme le prévoit la note |
| L8 | P2 latent | lu | `run_native_filter` (PR 2, sans appelant) annule la tâche FILTERING en cours et inversement, n'a pas d'historique, et complète ses réglages par ceux de FILTERING pour la couche (`adapters/native_filter/parameters.py:143`) : son résultat dépend de l'état de FILTERING. Une fois branché il écrira aussi `fm_subset_history`, la mémoire d'Unfilter. | À traiter dans la PR 3 |
| L9 | P3 | lu | Clé d'une source distante : le sélecteur prend `stable_key_for_layer(scan=False)` ou `$id` (`custom_widgets.py:2488-2494`), la création fait une lecture complète (`rows.py:53-54`). `chosen` peut contenir des fid interrogés comme des valeurs de clé. | Une seule résolution de clé |
| L10 | P3 | lu | Cocher au clavier (Espace) n'émet pas le signal du sélecteur : seuls les clics souris sont interceptés (`custom_widgets.py:2188-2223`). L'anti-rebond de 50 ms jette le second changement au lieu de le différer (`:2325-2330`). | Intercepter le clavier ; différer |
| L11 | P3 | lu | La liste spatiale se recharge à chaque entité ajoutée ou attribut modifié dans la source, panneau caché compris (`modules_controller.py`, `widgets_driver.py:83-84`, `238-240`). | Recharger à l'affichage |

### 4.3 Ce qui relie déjà les panneaux, et ce qui manque

Ce qui existe :

- **Une cascade par le filtre de couche.** Le pilote suit `subsetStringChanged` des couches de chaque ligne
  et recharge listes et histogrammes (`widgets_driver.py:171-236`) : filtrer une couche dans un panneau
  réduit ce que propose une liste d'un autre panneau sur cette couche.
- **Dans un panneau, les lignes s'exécutent dans l'ordre** : une liste lit sa source après les lignes
  précédentes. C'est ce qui permet « le POP choisi ne laisse que ses MRO ».
- **Aucun état partagé entre la liste d'un panneau et EXPLORING** : même classe de widget, instances
  séparées. C'est voulu (un panneau ne change pas l'état d'EXPLORING).

Ce qui manque :

- Une règle d'écriture commune (§ 4.1). C'est le préalable à tout lien fiable.
- « L'état d'avant son propre filtre » pour ce que propose une liste (L6) : prévu par la note, à la PR 3.
- Un seul ordre des widgets. La note pose que « l'ordre des widgets est l'ordre d'application » ; aujourd'hui
  l'ordre affiché vit dans la disposition, l'ordre d'exécution dans le panneau, et ils divergent dès qu'on a
  déplacé une ligne une fois (A1).
- Des valeurs vivantes : la liste d'un widget « valeurs » et les bornes d'une plage sont figées à la
  création (W11).
- Une passerelle avec EXPLORING et la carte : rien ne permet de remplir une liste depuis le choix
  d'EXPLORING ou la sélection QGIS, ni de voir sur la carte ce qu'on a coché (§ 8).

**Entre widgets d'un même panneau**, le lien explicite est décidé depuis le 8 décembre : un sélecteur de
couche que d'autres widgets « suivent », et des widgets d'option (tampon, prédicats, cibles, combinaison) qui
« pilotent » un filtre spatial (note, § 2 bis et 2 ter, PR 4 bis). Ces liens reposent sur trois choses que
cet audit trouve fragiles : l'ordre (A1), les champs résolus par couche (W4, W10) et les valeurs relues (W11).
Les régler avant la PR 4 bis évite de bâtir dessus.

**Entre panneaux**, je ne recommande pas de lien explicite maître → esclave : avec la règle commune, deux
panneaux sur les mêmes couches se composent par `AND`, et la cascade par le filtre de couche fait le reste.

## 5. Constats par domaine

### 5.1 Panneaux et widgets

Types existants : `range` et `values` (rôle champ), `stat` et `chart` (rôle affichage, partagés avec le
tableau de bord AGENT), `cross` (liste spatiale). Le rôle « action » est déclaré (`core/modules/kinds.py:11`)
sans aucun type.

| Id | Gravité | Preuve | Constat | Piste |
|---|---|---|---|---|
| W1 | P1, corrigé #809 | sondé | Une liste spatiale dont le champ clé a disparu faisait échouer l'ouverture des panneaux (`KeyError` de `QgsFields.field`). | `lookupField` |
| W2 | P2, corrigé #809 | sondé | Les dates sont enregistrées sous leur forme Python : `uniqueValues` rend des `QDate`, `agent_widgets._plain` fait `str(valeur)` → `"PyQt5.QtCore.QDate(2020, 1, 1)"` (`agent_widgets.py:57-66`). Un widget « valeurs » sur un champ date filtre avec cette chaîne (refus sur PostGIS, couche vide sur GeoPackage), et les graphiques l'affichent. Le tableau de bord AGENT est touché aussi. | Réutiliser `introspection._json_value` (ISO) |
| W3 | P2 | lu | Voir L1 et W7 : la liste spatiale remplace. | PR 3 |
| W4 | P2, corrigé #809 | lu | Le champ enregistré est celui qu'on a tapé, pas son vrai nom : `lookupField` accepte une autre casse ou l'alias, puis `"Population" >= …` est refusé par PostGIS (`rows.py:28`, `:74`). Le contrôle de doublon est contourné. Le tableau de bord, lui, enregistre `definition.name()`. | `field = definition.name()` |
| W5 | P2 | lu | Supprimer un panneau ignore les couches sautées par son Unfilter (`ModulesController.delete`, `adapters/agent/modules_tools.py:41-43`) : la condition reste sur la couche, sans panneau, après un dialogue qui annonçait « Its filter is removed from the layers ». | Refuser, ou retirer par conditions et le dire |
| W6 | P2 | lu | Une version plus ancienne efface les clés qu'elle ne connaît pas : `model._row` reconstruit la ligne depuis les seules clés connues, et tout Filtrer réécrit le projet. #806 a ajouté `show_title` et `filter_source` sans monter `VERSION` : un projet touché par une 5.1.4 perd `filter_source=False`, et la source est de nouveau filtrée au retour. | Garder les clés inconnues des types connus, ou monter `VERSION` |
| W7 | P2 | lu | Deux listes spatiales vers une même cible : la seconde remplace la première (même cause que L1). Le test « lower cross row narrows » ne départage pas, sa petite zone étant incluse dans la grande. | PR 3 |
| W8 | P2, corrigé le 10/12 | prouvé au banc | Une source de service web pouvait être lue sur le fil de l'interface pendant la création d'un widget de panneau. | Même refus que le tableau de bord, avant toute lecture de champs ou de valeurs. L'erreur conserve l'indication `local_copy` ; les services restent acceptés comme cibles spatiales. |
| W9 | P2 | lu | Une liste spatiale cassée (source ou toutes ses cibles absentes) bloque tout le panneau : sa case est désactivée, donc on ne peut pas la décocher, et `ModulesController.run` sort sans rien dire. | Laisser décocher ; dire quelle ligne bloque |
| W10 | P2 | lu | Champ supprimé, renommé ou retypé : rien n'est vérifié avant d'écrire. PostGIS et OGR refusent et tout le panneau échoue avec « The filter was refused by <couche> », sans nommer le widget ; une couche mémoire accepte et se vide sans message. | Vérifier les champs dans `_prepared` |
| W11 | P2, corrigé le 10/12 | prouvé au banc | L'enregistrement de l'éditeur jetait les catégories et extrêmes qu'il venait de relire. | Le domaine connu est étendu par la relecture des entités visibles, sans perdre les choix ni libérer un critère si la couche est déjà filtrée. Les bornes libres suivent les nouveaux extrêmes ; une sélection partielle ne coche pas les nouvelles catégories. |
| W12 | P2, corrigé le 10/12 | prouvé au banc | Les littéraux QGIS des widgets ajoutaient des échappements lus à la lettre dans les subsets SQL. | Le tableau de bord et les étapes de panneau utilisent le dialecte du fournisseur, selon la politique existante des backends. Le formateur SQL existant conserve antislashs, sauts de ligne et tabulations ; les subsets QGIS et les requêtes d'entités gardent leur quotage QGIS. |
| W13 | P2/P3, corrigé le 10/12 | prouvé au banc | Chaque case cochée ou borne déplacée (sans Filtrer) relançait toutes les statistiques et tous les graphiques visibles, sans cache, jusqu’à 500 000 entités lues sur le fil de l’interface. | Lectures des petits résultats partagées par couche, filtre, champ et agrégat/mode ; invalidation aux changements de données et de projet. Champs joints et virtuels relus, car leur contexte peut changer sans signal de la couche. |
| W14 | P3 | lu | Faux « Changes to apply » : `ModuleTab.widgets()` réécrit `layer_id` après une résolution par nom, et `settings()` l'inclut. | Exclure `layer_id` résolu |
| W15 | P3 | lu | Un message d'erreur reste collé : « Left as they are: … » est posé en erreur et `refresh_status` n'écrase jamais une erreur. | L'effacer au changement d'état |
| W16 | P3 | lu | Les messages du lanceur et de la fabrique ne sont pas traduits (`runner.py`, `WidgetError` de `rows.py`) ; la note de conception exige les 34 catalogues. | Les passer par `tr` |
| W17 | P3 | lu | L'histogramme d'une plage est calculé sur les bornes en attente, non appliquées : des barres sont hachurées « inconnues » alors que la couche n'est pas filtrée par elles (`widgets_driver.py:301-308`). | Calculer sur le filtre appliqué |
| W18 | P3 | lu | 200 éléments au plus dans une liste spatiale : le 201ᵉ se décoche sans message (`CrossRow._changed`) ; « Select All » sur une grande couche décoche le reste. | Le dire |
| W19 | P3 | lu | Des avertissements « couche absente » pour des listes cochées mais sans élément choisi ; `_prepared` connaît les types par une liste en dur `("cross", "range", "values")` (`runner.py:45`). | Passer par le registre |

**W8, vérification du 10 décembre.** `check_widget_web_sources.py` passe **27/27** sous QGIS **3.44.16 LTR**
et **4.5.0/Qt6** avec un vrai fournisseur WFS et un serveur local instrumenté, sans réseau externe.
Pour les six entrées de création (dont `spatial` et l’ancien `cross`), l'outil de l'agent reçoit le refus sans requête `GetFeature`, sans sauvegarde
et sans rendre le projet modifié. Les créations locales et le WFS comme cible restent possibles.
**637 tests ciblés** passent après intégration du lot spatial, dont **47 cas de fabrique** : WFS, OAPIF, ArcGIS Feature Service et leurs URI OGR
sont refusés avant même `fields()` ; mémoire, GeoPackage et PostGIS restent acceptés. Les **25 cas de refus**
échouaient avant la correction. Les services OAPIF et ArcGIS sont couverts par le classificateur réel en test
unitaire, pas par un serveur réel dans ce banc.

**W11, vérification du 10 décembre.** `check_widget_domain_refresh.py` passe **20/20** sous QGIS **3.44.16 LTR**
et **4.5.0/Qt6**, sur couches mémoire et GeoPackage. Le même banc sur le code précédent passe **10/20**.
Le banc appelle la vraie méthode `save_widget` sur un petit hôte de persistance, la vraie fabrique, le stockage
projet et les contrôles Qt ; il ne charge pas le dock complet. Des éditions réelles ajoutent des catégories et
des nombres fractionnaires : le domaine proposé s'étend, les bornes choisies, cases, identifiants, ordre et
empreinte des critères appliqués restent conservés. Une lecture sous filtre garde les options déjà connues
et le critère choisi. Aucun filtre de couche n'est réécrit pendant ces enregistrements.
**635 tests ciblés** passent, dont **21 cas de rafraîchissement** ; **12 échouaient** avant la correction.
Le domaine de valeurs conserve la limite de 50 : un dépassement refuse l'enregistrement avant toute écriture,
sans tronquer les choix. Le rafraîchissement a lieu à l'enregistrement de l'éditeur ; il lit les entités visibles.

**W12, vérification du 10 décembre.** `check_widget_provider_literals.py` passe **38/38** sous QGIS **3.44.16 LTR**
et **4.5.0/Qt6** : couches mémoire, GeoPackage, Shapefile et PostGIS réel dans une base éphémère isolée.
Le même banc sur le code précédent passe **22/38**. Les huit valeurs comprennent apostrophe, antislash,
saut de ligne, texte `\\n`, tabulation, combinaison antislash/apostrophe, accent et texte ressemblant à du SQL.
Chaque cas vérifie le tableau de bord via la vraie API, la conservation de son choix, le retrait du widget,
une passe de panneau, son état appliqué, Unfilter et une `QgsFeatureRequest` toujours en dialecte QGIS.
Une passe unique mélange aussi mémoire et GeoPackage. Le banc utilise des passes de champs, sans lancer
le moteur spatial ni charger le dock complet. **716 tests ciblés** passent après intégration de H7 (#842),
dont les dialectes du formateur, la compilation par couche et la réflexion du driver ; **21 écarts** étaient
reproduits avant correction. Les filtres testés sont nouvellement écrits à partir des valeurs des widgets.

**W13, vérification du 10 décembre.** `check_widget_summary_cache.py` passe **14/14** sous QGIS **3.44.16 LTR**
et **4.5.0/Qt6** : deux hôtes partagent une lecture, vingt rafraîchissements ne relisent pas les données inchangées ;
filtre, édition, champ renommé, rollback, notification de rechargement et champ virtuel restent à jour. Le même
banc sur le code précédent passe **10/14**, les quatre écarts portant sur les nombres de lectures partagées ;
les valeurs y étaient correctes. **237 tests ciblés** passent, dont les cas de couches remplacées ou détruites
et de signaux pendant une lecture. Les résultats absents sont réessayés, les champs joints/virtuels ne sont pas
mis en cache et `dataChanged` ne fait pas perdre les lectures ouvertes des plages.

**Le registre des types n'est pas la seule source.** Ajouter un type demande aujourd'hui de toucher sept
endroits : `Kind.schema` n'est jamais lu et ne correspond pas au schéma de l'outil, écrit à la main ;
listes en dur dans l'éditeur (`module_editor.py`), les boutons de départ (`STARTERS`), `runner._prepared`,
`ModulesController.action_states`, `widgets_driver.refresh_stats`, la lecture des options dans
`rows.create_row`, la reprise d'état de `save_widget`, les clés exclues de `settings()`. Les tests de
`rows.create_row` ajoutés pour W8 couvrent la politique des sources ; le registre reste à unifier avant
un nouveau widget (§ 8).

### 5.2 EXPLORING : le choix et les boutons d'action

| Id | Gravité | Preuve | Constat | Piste |
|---|---|---|---|---|
| E1 | P1, corrigé #812 | prouvé | Choix multiple : tout décocher ne vidait pas le choix (`_last_multiple_selection_fids` gardé). | Vider la mémoire sur liste vide |
| E2 | P1 pour Filtrer, corrigé #816 | prouvé | Choix simple : vider le sélecteur (ligne vide de sa liste) gardait l'ancienne entité (`_last_single_selection_fid`). | Transmettre l'état vide |
| E3 | P2 | lu | Deuxième clic sur Zoom (ou Zoom après Identify) sur une couche en degrés : la carte dézoome d'environ 10°. La boîte en cache est élargie d'au moins 5 unités de la couche (`filter_mate_dockwidget.py:4716-4737`), alors que le premier zoom compte en mètres (`exploring_controller.py:1888-1935`). Même défaut dans `_compute_zoom_extent_for_mode` (`:1768-1771`). | Un seul calcul de marge, en mètres ou en pixels |
| E4 | P2 | sondé | Le tampon de zoom des points (`point_buffer_distance_m`, 50 m) est ignoré : le test `str(geometry().type()) == 'GeometryType.Point'` (`exploring_controller.py:1907`) est faux dans QGIS 3.44, où `str()` rend `'0'`. Le zoom sur un point se fait sur la boîte minimale. | Comparer aux énumérations, pas à leur texte |
| E5 | P2 | lu | Le cache d'EXPLORING (entités, emprise, 300 s) n'est jamais vidé par une édition ni par un filtre venu d'ailleurs que FILTERING (`infrastructure/cache/exploring_cache.py`, `exploring_controller.py:1979-1994`). Déplacer une entité puis Zoom : ancienne position. | Vider sur `dataChanged`, `geometryChanged`, `subsetStringChanged` |
| E6 | P2 | lu | La synchronisation est à sens unique pour l'effacement : sélection de la carte vidée (« Clear the selection »), EXPLORING garde son choix (`exploring_controller.py:3807`, `:3856`) et Zoom, Identify, Filtrer l'utilisent encore. | Vider le choix du groupe actif |
| E7 | P2 | prouvé | L'agent ne peut pas couper un mode masqué mais actif (suivi, synchronisation, lien grisé mais coché) et répond quand même succès : `coverage_dock_extras.py:1225-1226` rend `hidden` quel que soit l'état, `core/agent/exploring_drive.py:123-126` le lit comme « déjà coupé ». | Rendre l'état réel en plus de `hidden` |
| E8 | P2 | lu | La sélection QGIS est modifiée avec les signaux de la couche bloqués (`exploring_controller.py:2849-2852`, `filter_mate_dockwidget.py:5193-5195`, `5234-5236`) : table attributaire, compteur de la barre d'état et autres extensions ne voient pas le changement. | Ne pas bloquer ; ignorer l'écho avec le compteur qui existe |
| E9 | P2 | lu | Identify et Zoom sur une expression ou une grande liste lisent toutes les entités avec leur géométrie sur le fil de l'interface, sans plafond (`adapters/native_filter/choice.py:105-108`). | Plafond de 500 comme `gui_control.MAX_FLASH` ; emprise en tâche |
| E10 | P3 | lu | Le suivi zoome deux fois quand on sélectionne sur la carte (`exploring_controller.py:3681-3690` puis `:2862-2871`), et à chaque case cochée. | Un seul zoom par changement |
| E11 | P3 | lu | Couper la synchronisation efface la sélection QGIS de l'utilisateur ; l'activer l'écrase. « Select by expression… » l'active d'abord (`coverage_dock_extras.py:1637-1638`). | Ne pas toucher à la sélection en coupant |
| E12 | P3 | lu | Reset remet aussi FILTERING à zéro (couches à filtrer, prédicats, tampon) sans confirmation, alors que l'infobulle dit « Reset all layer exploring properties » (`filter_mate_dockwidget.py:7147-7165`). Il ne vide ni les choix mémorisés ni les caches. | Confirmer ; dire ce qui est remis |
| E13 | P3 | lu | Les modes ne sont pas enregistrés de la même façon : le lien l'est dans la couche et le projet, suivi et synchronisation ne le sont pas au clic, mais le suivi l'est quand l'agent le règle (`core/agent/panel_options.py:47`). | Une règle pour les trois |
| E14 | P3 | lu | Zoom sans rien de choisi : silence sur une couche locale, zoom sur toute la couche pour un service ; Identify, lui, avertit. Son message est faux en mode expression (« Select a feature from the dropdown list », `filter_mate_dockwidget.py:4368`). | Même message partout |
| E15 | P3 | lu | Le zoom raster lit jusqu'à un million de pixels sur le fil de l'interface (`raster_adapter.py:1732-1745`). | En tâche |
| E16 | P3 | lu | Activer la synchronisation par l'agent pose l'outil de sélection rectangle et remplace celui de l'utilisateur (`coverage_dock_extras.py:1547`). | Ne pas changer l'outil de carte |
| E17 | P3 | lu | Trois aides de zoom sans appelant sont fausses (`delegate_zoom_to_extent` ignore l'emprise, `zoom_to_selected` ne reprojette pas, `zoom_to_feature` pose une boîte vide pour un point). | Les retirer |

Ce que fait chaque bouton aujourd'hui (couche vecteur) :

| Bouton | Action | Si rien n'est choisi | État enregistré | L'agent le pilote |
|---|---|---|---|---|
| Zoom | Emprise du choix, marge en mètres, 50 m autour d'un point (E4) ; 2ᵉ clic depuis le cache (E3) | Ancien choix (E1, E2), puis sélection QGIS, puis silence | Non | Oui |
| Identify | Clignotement rouge → orange, 6 fois 400 ms, en dur ; pas de formulaire | Mêmes replis, puis avertissement | Non | Oui |
| Synchronisation | Choix → sélection de la carte, et retour si au moins une entité | Carte vidée : choix gardé (E6) | En mémoire | Oui ; pas de « off » si masqué (E7) |
| Suivi | Zoom à chaque changement de choix, de sélection QGIS, de couche ; impose le zoom après Filtrer | Rien | En mémoire, sauf réglé par l'agent (E13) | Oui ; pas de « off » si masqué |
| Lien | Filtre les deux listes par l'expression, limite le sélecteur simple aux cases cochées | Grisé en mode expression | Couche et projet | Oui |
| Reset | Remet EXPLORING et FILTERING à zéro (E12) | — | Écrit les défauts | Non |

**Réutilisable hors d'EXPLORING**, sans dépendre du dock : `navigate_extent` (`adapters/qgis/navigation.py:136`),
`auto_zoom_to_filtered` (`adapters/auto_zoom.py:182`), `flash_features` plafonné à 500
(`adapters/public_api/gui_control.py:87`), `chosen_features` (`adapters/modules/rows.py:79`),
`features_matching` et `read_choice` (`adapters/native_filter/choice.py`). Les gestionnaires de clic
d'EXPLORING, eux, lisent la couche courante, le groupe actif et le cache du dock : inutilisables tels quels.
**Dans un panneau sur mesure il n'y a aucune action carte**, et `runner.apply` ne zoome jamais : le réglage
`auto_zoom_on_filter` ne s'applique pas à un Filtrer de panneau.

### 5.3 Historique et barre d'actions

Les piles, et qui a la main sur Undo et Redo (`history_controller.py:488-514`) :

1. **Un panneau a la main** : pile du panneau (clé `filtermate_module:<id>`). Le dernier panneau qui a reçu
   le focus la garde, même détaché, même si on regarde autre chose.
2. **AGENT ouvert** : pile des tours de l'agent.
3. **Sinon FILTERING ouvert** : pile vecteur du dock si la couche courante est dans la portée de l'étape,
   ou pile raster / nuage (une par couche).
4. **Repli** : le dernier tour de l'agent.
5. Hors de tout bouton : les opérations REST / MCP et l'Unfilter intelligent (pile de l'API, clés de couche).

Unfilter de FILTERING suit une sixième mémoire, la table SQLite `fm_subset_history`.

| Id | Gravité | Preuve | Constat | Piste |
|---|---|---|---|---|
| H1 | P2 | lu | L'historique vecteur survit au changement de projet (`filter_mate.py:1156-1239` ne vide rien ; `coverage_mode_controller.py:268-273` ne vide que les piles croisées). Rouvrir un projet, ou une copie « Enregistrer sous » (mêmes id) : Undo est actif et réécrit le filtre d'une autre session. La chronologie du nouveau projet liste l'ancien. | Vider sur `QgsProject.cleared` |
| H2 | P2 | lu | Undo / Redo de l'API REST / MCP n'annulent pas ce que l'API a fait : ils parcourent la pile vecteur du dock (`filtermate_api/accessors/qgis.py:1231-1293`), alors que `apply_filter` écrit dans celle de l'API. Un client qui annule son filtre défait le dernier filtre FILTERING d'une autre couche, et les boutons du dock ne sont pas rafraîchis. | Faire parcourir à l'API sa propre pile |
| H3 | P2 | prouvé | Chaque filtre ajoute des étapes vides : une « Initial state » par couche jamais vue et une « Pre-filter state » par filtre à cibles, dont l'avant égale l'après (`undo_redo_handler.py:1003-1067`). Deux filtres donnent six entrées ; un clic Undo sur deux ne change rien ; la profondeur de 100 vaut 25 à 50 filtres. | Ne garder que l'état d'avant de l'étape réelle |
| H4 | P2 | prouvé | Un Filtrer refusé, annulé ou en échec efface Redo : « Pre-filter state » est poussée dès la construction des paramètres (`filter_mate_app.py:2744-2745`), avant les gardes et l'issue de la tâche, et pousser vide tout Redo (`history_service.py:338`). | Pousser à la fin de la tâche seulement |
| H5 | P2 | lu | Unfilter de FILTERING suit SQLite, pas Undo / Redo (`subset_management_handler.py:628-725`). Filtrer X, Filtrer Y, Undo (la couche porte X), Unfilter : la ligne Y est supprimée et X réappliqué, rien ne change. Après réouverture, Unfilter remonte des filtres d'anciennes sessions. | Une seule mémoire, ou lire l'état réel |
| H6 | P2 | lu | Le message d'Unfilter annonce « All filters cleared » alors que la tâche recule d'un pas (`filter_mate_app.py:3038`), et Unfilter vecteur n'entre dans aucune pile (`filter_result_handler.py:192-199`) : Undo ne le défait pas. Un Unfilter raster, lui, est annulable. | Libellé exact ; enregistrer une entrée |
| H7 | P2 | lu | « Revenir avant cette étape » laisse les piles d'origine intactes (`history_controller.py:854-908`) : avec trois filtres puis « revenir avant le premier », l'Undo de la barre reprend le troisième et réapplique le résultat du deuxième. | Marquer ces entrées comme dépassées |
| H8 | P2 | lu | Undo et Redo restent cliquables pendant une tâche Filtrer (`filter_mate_dockwidget.py:7769-7772`). Undo pendant la tâche, puis la tâche écrit son filtre et enregistre un « avant » lu trop tôt. | Griser Undo, Redo, Unfilter pendant une tâche |
| H9 | P2 | lu | Supprimer le panneau actif placé en haut ne rend pas les boutons : `ModulesController._remove` oublie le panneau actif sans relancer la synchronisation. En position « sections », un clic part alors vers FILTERING, même fermé. | Resynchroniser dans `_remove` |
| H10 | P3 | lu | « Revenir avant cette étape » d'un panneau n'agit que pour la dernière étape (`history_controller.py:865-873`) ; ailleurs le bouton est actif et ne fait rien. | Griser, ou défaire en boucle |
| H11 | P3 | lu | Chaque fin de tâche FILTERING coupe les connexions de Comparer : `clicked.disconnect()` sans argument (`filter_mate_dockwidget.py:3007`). Après le premier filtre, une comparaison ne s'arrête plus sur un clic Filtrer, Undo ou Unfilter. | Déconnecter son seul gestionnaire |
| H12 | P3 | lu | Unfilter et Reset sans cible cochée ne voient pas les autres couches filtrées : `_build_all_filtered_layers` lit une clé absente (`filter_mate_app.py:2598`), sa liste est toujours vide. | `QgsProject.mapLayer(id)` |
| H13 | P3 | lu | Redo n'est pas tronqué de la même façon : un filtre de la couche B efface le Redo de A en vecteur (`history_service.py:338`), pas en raster ni dans les panneaux. | Redo par couche |
| H14 | P3 | lu | La chronologie « History of the project » omet REST / MCP hors tour d'agent, l'Unfilter de FILTERING, les favoris et les exports, et nomme les étapes de panneau « vector filters of the dock » (`history_controller.py:296-297`, `417-437`). | Dire qu'elle est partielle ; nommer le panneau |
| H15 | P3 | lu | Le bouton Undo s'appelle « Reset » pour un lecteur d'écran (infobulle du `.ui` reprise comme nom accessible, `filter_mate_dockwidget.py:958-972`). | Corriger le `.ui` |
| H16 | P3 | lu | Ctrl+Y ne fait rien sous Linux : `QKeySequence.StandardKey.Redo` y vaut Ctrl+Maj+Z (`filter_mate_dockwidget.py:8246-8247`), les infobulles annoncent Ctrl+Y. | Ajouter Ctrl+Y explicitement |
| H17 | P3 | lu | Une cible qui échoue pendant un Undo : l'entrée est déplacée quand même, la cible garde son filtre et perd son pas (`undo_redo_handler.py:463-487`). Le résultat est ignoré : aucun retour après un Undo vecteur. | Ne déplacer que ce qui a réussi ; dire le résultat |
| H18 | P3 | lu | Reset vecteur vide l'historique de toutes les couches (`undo_redo_handler.py:767-781`) ; sans déclencheur dans le dock aujourd'hui. Fuites et chemins morts : `LayerHistory._states`, `runner._METADATA`, `_legacy_handle_undo_redo`, `HistoryWidget`. | Nettoyage |

### 5.4 Mode édition

Neuf de ces constats ont été rejoués par des tests jetables sur les fixtures réelles de l'éditeur.

| Id | Gravité | Preuve | Constat | Piste |
|---|---|---|---|---|
| M1 | P2 | prouvé | Discard efface ce qu'on a changé dans le panneau d'origine après en avoir sorti une ligne. Session du panneau A, déplacer une ligne vers FILTERING : la session suit, A redevient vivant ; on y change une valeur ; Discard remet A à son état de début de session (`_follow_editing`, `_restore_snapshot`). | En quittant un panneau, recopier son état courant dans la référence, comme `widen()` |
| M2 | P2 | lu | Une ligne de panneau placée dans FILTERING ou EXPORTING devient invisible quand la section est désactivée, mais pèse toujours sur le Filtrer de son panneau (`layout_editor.py:503-511`, `772-800`). | La renvoyer chez son propriétaire |
| M3 | P2 | corrigé par #806 | L'éditeur d'un widget restait ouvert après Done ou Discard. À vérifier dans la version fusionnée : « Edit widget » sur une ligne de panneau posée dans FILTERING, pendant une session de FILTERING, ouvre la session du panneau et termine celle de FILTERING comme Done. | Banc |
| M4 | P3 | prouvé | Ce qui change dans un autre panneau pendant une session crée des pas d'Undo vides, un par valeur changée, et fait clignoter la barre (`_record`). | Ne pas enregistrer un panneau hors session |
| M5 | P3 | prouvé | Le gel de Filtrer, Undo, Redo, Unfilter suit le panneau ouvert au dernier gel : en session de `m1`, ouvrir FILTERING (vivant) laisse son Filtrer grisé sans raison (`_freeze`). | Regeler à l'ouverture d'une section |
| M6 | P3 | lu | Discard ou Undo d'un détachement ne remet pas QSettings : le panneau ressort détaché au prochain démarrage (`section_panels.py:453-456`, `2111-2115`). | Réenregistrer après la restauration |
| M7 | P3 | prouvé | Le projet reste marqué modifié après une session annulée (`layout_store.py:28-30`) : QGIS demande d'enregistrer un projet identique au fichier. | Remettre l'état du début de session |
| M8 | P3 | prouvé | Mineurs de #794 toujours là : Retry qui échoue ne dit rien (`retry_save`) ; le libellé du mode garde l'erreur après un Retry réussi ; l'entrée Discard du menu est grisée sans raison (`section_panels.py:2421-2422`) ; re-dock à la souris non testé au banc ; sélecteur qss mort (`mockup.qss:28`) ; lecture du projet toutes les 500 ms. | — |
| M9 | P3 | prouvé | La sélection de ligne déborde d'une session à l'autre : l'inspecteur montre une ligne d'un autre panneau (`begin`). | La vider à l'ouverture |
| M10 | P3 | lu | Dupliquer un panneau perd l'ordre des lignes réglé en édition et montre les lignes prêtées à d'autres (`model.copy_module`). Discard d'une suppression de panneau perd son historique de filtre (`runner.forget` appelé tout de suite). | Recopier l'ordre ; différer `forget` |

### 5.5 Ce que l'agent sait faire des panneaux

| Geste | À la main | Outil de l'agent |
|---|---|---|
| Créer un panneau (titre, place, icône) | Oui | `create_module` |
| Renommer, déplacer en haut ou en bas, changer l'icône | Oui | `set_module` |
| Disposition en lignes ou en groupes | Oui | **Aucun** : le traitement sait, le schéma ne l'expose pas (A6) |
| Réordonner les panneaux | Glisser la puce | `set_module(position)`, **sans effet visible** (A4) |
| Supprimer | Oui, avec confirmation | `remove_module`, sans confirmation en mode Act |
| Dupliquer | Oui | Aucun |
| Ajouter plage, valeurs, statistique, graphique, liste spatiale | Oui | `create_widget(module=…)` |
| Modifier un widget en gardant son état | Oui | **Aucun** : supprimer puis recréer |
| Réordonner les widgets, en déplacer un vers un autre panneau | Oui | À la création seulement (`position`) |
| Cocher ou décocher un widget, choisir des valeurs ou des éléments | Oui | **Aucun** |
| Filtrer, Undo, Redo, Unfilter d'un panneau | Oui | **Aucun** (seul `remove_module` retire le filtre) |
| Lire un panneau (champ, cibles, tampon, état filtré) | — | **Aucun** ; le contexte ne donne que titre, type et couche de chaque ligne |
| REST / MCP | — | Rien (prévu dans une PR à part) |

| Id | Gravité | Preuve | Constat | Piste |
|---|---|---|---|---|
| A1 | P2 | lu | L'ordre affiché des widgets (disposition) et l'ordre exécuté (`module["rows"]`) divergent dès qu'une ligne a été déplacée une fois : `create_widget(position=0)` apparaît en dernier et s'exécute en premier. Pour deux listes en cascade l'ordre change le résultat. La skill affirme « Rows run from top to bottom ». | Un seul ordre |
| A2 | P2 | lu | Après l'annulation d'un tour, un nouveau widget peut apparaître dans un autre panneau : `project_reloaded` n'élague pas les lignes disparues, et `new_row_id` réutilise le plus petit numéro libre. | Élaguer, ou ne jamais réutiliser un id |
| A3 | P2, corrigé #813 | prouvé | Le mot « panneau » n'atteint pas les outils : la règle de pré-offre (`core/agent/preoffer.py:202`) exige « onglet », « panneau personnalisé », « custom panel » ou « module ». « Crée un panneau Zones avec une liste MRO… » n'offre rien ; « Ajoute un widget plage dans le panneau Zones » offre la skill du tableau de bord. | Règle sur « panneau » / « panel » avec un verbe de création ; `modules` gagne quand un panneau est nommé |
| A4 | P2 | lu | `set_module(position)` ne change pas l'ordre des puces : l'ordre enregistré des rails gagne (`modules_changed`). L'agent reçoit le nouvel ordre, l'utilisateur voit l'ancien. | Passer par l'état des rails |
| A5 | P2, corrigé #813 | prouvé | `create_widget` prend `module`, `set_module` et `remove_module` prennent `module_id` ; `create_widget(module_id=…)` est refusé par « unknown argument » sans dire lequel utiliser. | Alias |
| A6 | P2, corrigé #813 | prouvé | La disposition (`layout`) est acceptée par le traitement mais absente des schémas de `create_module` et `set_module` (`tool_catalog.py:459-465`). | L'ajouter |
| A7 | P2, corrigé #813 | prouvé | `create_widget` sans `module` part en silence dans le tableau de bord AGENT ; sa description commence par « stays in the AGENT panel » (`tool_catalog.py:413`). Avec A3, c'est le chemin le plus probable d'un petit modèle. | Dire les deux destinations ; demander quand un panneau est nommé |
| A8 | P3, corrigé #813 | prouvé | La réponse de `create_widget(module=…)` ne désigne pas le widget créé (`modules_tools.py:80-84`) ; avec `position`, le modèle doit deviner son id. | Rendre `widget` |
| A9 | P3, en partie #813 | lu | Des erreurs qui ne disent pas quoi corriger : un titre passé pour `module` donne « No such custom panel. » ; une liste spatiale invalide, un seul message générique ; une couche ambiguë, « No unambiguous vector layer » sans les candidates. | Nommer la cause et les id valides |
| A10 | P3 | lu | Une expression d'affichage invalide est acceptée : seul `hasParserError` est vérifié (`rows.py:59`) ; un nom de champ mal tapé donne une liste aux libellés vides. | `prepare` sur la couche |
| A11 | P3 | lu | `remove_module` tourne sans confirmation en mode Act alors qu'il retire le filtre des couches ; il peut aussi retirer le filtre sans retirer le panneau si l'enregistrement est refusé ensuite (`modules_tools.py:62-64`). L'annulation d'un `remove_module` rend le panneau sans son historique. | Vérifier avant de relâcher ; classer destructif |
| A12 | P3 | lu | Les outils n'attendent pas les réglages temporisés des widgets avant d'écrire : une valeur en attente peut être écrasée (pas de `_flush_tabs`). | L'appeler |
| A13 | P3, corrigé #813 | lu | `remove_widget("w1")` vise le tableau de bord AGENT ; un modèle qui abrège `m1.w1` supprime le mauvais widget. | Le dire dans la description ; refuser un id ambigu |
| A14 | P3, corrigé #813 | lu | La skill `modules` est en retard : elle dit « tabs » et « chip menu », ne parle ni de `position`, ni de `predicates`, ni de `buffer` (en mètres), ni de la disposition, ni de `show_title` et `filter_source` (#806) ; le schéma ne décrit pas ces paramètres. | La réécrire avec le schéma |
| A15 | P3, corrigé le 10/12 | prouvé au banc | Les options d'export n'avaient pas de garde d'édition ; recharger les options de la couche courante ne vérifiait qu'EXPLORING. L'annulation d'un tour pouvait aussi réécrire ces options pendant une session. | Même règle que les opérations, appliquée avant les écritures et les restaurations : EXPORTING pour l'export ; EXPLORING et FILTERING pour le rechargement courant. Les autres panneaux et les couches non affichées restent indépendants. |

**A15, vérification du 10 décembre.** **309 tests ciblés** passent, dont les réponses REST occupées
(HTTP 503 avec Retry-After) et la reprise de l'annulation après la fin de session. La recette
`check_layout_editing.py` passe **49/49** sous QGIS **3.44.16 LTR** et **4.5.0/Qt6**, sans exception :
contrôles natifs et vrai éditeur de disposition, hôte de test pour la persistance des options. Elle vérifie
le refus sans écriture ni sauvegarde, l'annulation laissée de côté, l'autre panneau encore utilisable,
les lectures toujours possibles et la reprise après Terminer. La règle commune conserve aussi le cas du
dock masqué ; ce dernier et les sessions globales sont couverts par les tests unitaires.

**Ce que le banc prouve depuis #813** : l'agent crée dans QGIS, par ses outils seuls, un panneau et un
widget de chaque type, avec les options d'une liste spatiale (affichage, centroïdes, prédicats, tampon),
`position` et la disposition ; ce panneau filtre puis rend ses couches. **Ce qui n'est prouvé par aucun
banc** : `set_module(icon, position)` et l'interaction avec le vrai contrôleur (le banc `check_agent_chat.py`
en utilise un faux). Le harnais d'évaluation ne peut pas jouer le cas type : il n'a aucun traitement pour les
outils de panneau, et les trois évaluations de la skill utilisent toutes le mot « onglet ».

**Coût pour un petit modèle** (mesuré avant #813, qui allonge les descriptions) : 4 764 octets de schémas pour les cinq outils (dont 1 124 pour la liste des
45 icônes), 2 145 pour la skill. Le cas type « panneau Zones, liste MRO puis liste POP qui filtrent le
réseau, plus une plage sur la surface » demande 7 à 8 appels, puis l'utilisateur doit encore cocher et
cliquer Filtrer.

## 6. Interface : frictions et propositions

Créer et régler un panneau :

1. **Enregistrer reste grisé sans dire pourquoi** (liste spatiale sans cible cochée, plage sur une couche
   sans champ numérique). → Écrire ce qui manque sous le formulaire.
2. **« Valeurs » est proposé pour tout champ texte, puis refusé au-delà de 50 valeurs** avec le conseil
   « use a range widget », impossible sur du texte. → Compter avant ; proposer une recherche de texte (§ 8).
3. **Le 12ᵉ widget est refusé après avoir rempli le formulaire.** → Griser « Add widget » et dire la limite.
4. **Filtrer ne fait rien, sans message, quand une ligne est invalide.** → Nommer la ligne, la laisser
   décocher (W9).
5. **Statistique et Graphique n'ont pas de bouton de départ** dans un panneau vide.
6. **Environ huit actions pour un premier widget filtrant** (« + », titre, Enregistrer, type, couche,
   champ, Enregistrer, Terminé, régler, Filtrer). → § 7.

En session d'édition :

7. **Supprimer et réordonner ne se voient pas** : `×`, `↑` et `↓` sont cachés en session, il reste le clic
   droit et Alt+↑/↓, dits nulle part. → Les montrer, ou les écrire dans l'inspecteur.
8. **Une session se termine sans le dire** : créer un panneau, éditer une autre puce, cliquer l'onglet d'un
   autre dock de QGIS. → Un message court « Session de X terminée, changements gardés ».
9. **Le « + » n'existe que sur le rail du bas** (prévu sur chaque rail dans la PR 5).
10. **Pas de crayon dans un panneau détaché** ; avec AGENT ou CONFIGURATION ouvert, le crayon édite
    EXPLORING sans le dire.
11. **La question de Discard dit « this panel »** même en session de tout le dock. → Nommer les panneaux.
12. **Undo et Redo de la barre d'édition sont cachés puis affichés** : les boutons se déplacent au premier
    changement. → Les griser.
13. **Supprimer un panneau filtré en session** : le refus dit « Unfilter this panel before deleting it »
    alors que Unfilter est bloqué par cette même session.

Barre d'actions :

14. **Filtrer ne dit pas sa cible.** Le dernier panneau focalisé garde la main, même détaché. → Infobulle
    et libellé dynamiques : « Filtrer — panneau Zones », « Filtrer — communes et 3 cibles ».
15. **Un bouton Unfilter, trois sens** (reculer d'un pas, tout vider, retirer le filtre d'un panneau), et un
    message faux (H6). → Libellé selon le cas : « Retirer le dernier filtre de L », « Retirer 3 filtres ».
16. **Étapes vides visibles** dans les infobulles (« Undo: Pre-filter state (3 layers) ») (H3).
17. **Aucun retour après un Undo vecteur réussi**, contrairement aux panneaux et à l'agent.
18. **L'historique ne se découvre que par clic droit** sur Undo ou par le menu de Comparer. → Une entrée
    visible et le nombre d'étapes sur Undo.

EXPLORING :

19. **Les modes masqués restent actifs sans signe** (suivi, synchronisation, lien). → Un point sur le
    bouton « Plus », comme pour les outils de zone.
20. **« Identify » ne fait que clignoter**, sans recentrer quand l'entité est hors de la vue, et le
    clignotement n'est pas réglable.
21. **Le suivi suit aussi la sélection faite ailleurs** (table attributaire, agent) et le changement de
    couche. → Ne suivre que le choix d'EXPLORING, ou le dire.
22. **« Select All (subset / non subset) » ne servent à rien** : toutes les lignes sont marquées de la même
    façon (`custom_widgets.py:2173`).

## 7. Réflexion sur les parcours de travail

Un panneau sur mesure est, dans les mots du 7 décembre, « un filtre enregistré, rejoué souvent, pour soi et
pour d'autres ». Trois personnes s'en servent donc, et aucune n'est bien servie de bout en bout aujourd'hui.

**Celui qui rejoue** ouvre le panneau, choisit, filtre, regarde la carte, ajuste, retire. Ce qui le gêne :
après Filtrer il ne peut plus rechoisir sans Unfilter (L6) ; la carte ne bouge pas (pas de zoom, § 5.2) ;
Filtrer ne dit pas sur quoi il agit (friction 14) ; un filtre posé ailleurs entre-temps est écrasé (L1) ou
rend le panneau muet. Pour lui, les quatre règles suivantes comptent plus que tout nouveau widget.

**Celui qui construit** part de zéro (huit actions), bientôt de FILTERING (« Depuis FILTERING », PR 5), ou
de l'agent. Ce qui le gêne : les refus sans raison (frictions 1 à 4), l'impossibilité de relire les valeurs
(W11), deux ordres de widgets (A1), une session qui se ferme seule (friction 8).

**Celui qui reçoit le projet** n'a pas forcément les mêmes couches ni la même version. Ce qui le gêne : une
liste dont la colonne a disparu fait échouer l'ouverture (W1) ; une ligne cassée bloque tout le panneau
(W9) ; une version plus ancienne efface des réglages (W6) ; un champ retypé vide la couche sans message
(W10).

Quatre règles à tenir, dans cet ordre :

1. **Chacun retire ce qui est à lui et garde le reste.** La règle que le correctif du § 2 applique aux
   widgets de champ, étendue aux listes spatiales (PR 3), à l'Undo de FILTERING (L2), aux favoris (L4) et à
   l'Unfilter intelligent (L3). C'est ce qui rend « le lien entre panneaux » fiable sans rien ajouter.
2. **Ce que l'écran montre est ce qui agit.** Un choix décoché n'agit plus (E1, E2, E6) ; un mode masqué
   se voit (E7, friction 19) ; une ligne cachée ne filtre pas (M2) ; l'ordre affiché est l'ordre exécuté
   (A1) ; ce que propose une liste est à jour (W11, L5).
3. **Un bouton dit sa cible et son effet.** Filtrer, Unfilter et Undo nomment ce sur quoi ils agissent
   (frictions 14 à 18) ; une session d'édition qui se ferme le dit.
4. **De la carte au panneau, et retour.** Après Filtrer, la carte va au résultat si `auto_zoom_on_filter`
   le demande (prévu par la note à la PR 3) ; une liste peut clignoter ou zoomer sur ses éléments ; elle peut
   se remplir depuis le choix d'EXPLORING ou la sélection de la carte (ces deux derniers points ne sont dans
   aucun plan).

Deux raccourcis de construction, déjà dans le plan des panneaux composites, répondent aux « huit
actions » : **« Depuis FILTERING »** (un clic enregistre le filtre courant comme panneau) et **l'application
automatique**. Un troisième vient de cet audit : que l'agent puisse **régler et lancer** ce qu'il a
construit, sinon « construis-moi un panneau » se termine toujours par « maintenant cochez et cliquez
Filtrer ».

## 8. Nouveaux widgets : proposition

**Préalable**, sans lequel chaque type coûte sept endroits à modifier : faire du registre la seule source
(§ 5.1), garder les clés inconnues (W6), tester `rows.create_row`. La note de conception ajoute à elle seule
six types (ci-dessous) : ce préalable vaut d'être fait avant la PR 3.

Déjà décidés dans la note de conception, pour mémoire :

| Widget | Rôle | Où |
|---|---|---|
| Filtre spatial (remplace `cross` : choix simple, multiple ou par expression, résumé 🔒) | filtre | PR 3 |
| Couche (sélecteur que d'autres widgets suivent) | choisit | PR 4 bis |
| Tampon, Prédicats, Cibles, Combinaison (widgets d'option qui pilotent un filtre spatial) | règle | PR 4 bis |
| Catégories en barres cliquables, Plage en histogramme à brosser | filtre | PR 6 |

Proposés par cet audit, du plus utile au moins urgent :

| Widget | Rôle | À quoi il sert | Ce qu'il réutilise | Avis |
|---|---|---|---|---|
| **Actions carte** : zoom sur le résultat, zoom et clignotement des éléments cochés | action | Voir ce qu'on a filtré ou coché, sans passer par EXPLORING | `auto_zoom_to_filtered`, `flash_features`, `chosen_features`, `navigate_extent` | **Premier** : petit, attendu par « celui qui rejoue », et il remplit le rôle « action » déclaré et vide. Ne touche pas au modèle des filtres |
| **Recherche de texte** | filtre | « contient », « commence par » sur un champ texte | Traduction native des expressions (#389) | **Premier** : c'est l'issue du refus des « valeurs » au-delà de 50 (friction 2) |
| **Période** (deux dates) | filtre | Plage sur un champ date ou date-heure | Le contrôle de plage ; demande de corriger W2 | **Premier** : les dates sont cassées aujourd'hui |
| **Choix unique** (liste déroulante) | filtre | Une valeur parmi celles de la couche, relues à l'ouverture | Le sélecteur simple d'EXPLORING | Deuxième : « listes déroulantes de sélection comme FILTERING » (08/12) |
| **Bascule** | filtre | Une case = une condition (champ booléen, ou expression enregistrée) | — | Deuxième |
| **Note** et **résumé du panneau** | affiche | Consigne pour celui qui reçoit le projet ; « 124 sur 3 000, filtré aussi par FILTERING » | La ligne d'état du panneau | Deuxième ; le résumé rend visible la règle 1 du § 7 |
| **Expression** | filtre | Une expression QGIS enregistrée, avec marche / arrêt | Traduction native | Troisième |
| **Vue courante** | filtre | Filtrer par l'emprise de la carte | BBOX partout (#800) | Troisième |
| **Pipette** | choisit | Cocher dans un filtre spatial en cliquant sur la carte ; « prendre le choix d'EXPLORING » | L'outil de carte de la synchronisation | Troisième ; c'est la passerelle EXPLORING ↔ panneau |
| **Histogramme raster**, **classes de nuage** | filtre | Les briques du mode raster / nuage dans un panneau | Le même service d'historique que les panneaux | Après le reste |

L'ordre fixé le 7 décembre met ces widgets (« D ») après les panneaux composites. Ma recommandation le
garde, avec une exception : **les actions carte**, qui ne touchent pas au modèle des filtres et peuvent se
faire en parallèle de la PR 3.

## 9. Plan de correction proposé

| Lot | Contenu | Constats | Dépend de |
|---|---|---|---|
| 1. EXPLORING : le choix affiché est le choix utilisé | Vider les choix mémorisés, zoom cohérent, tampon des points, cache | E1, E2, E6, E3, E4, E5, E14 | Rien |
| 2. Surface de l'agent | « panneau » atteint les outils, alias, disposition, réponses et descriptions, skill, évaluations, banc qui prouve chaque type | A3, A5, A6, A7, A8, A9, A13, A14 | Rien |
| 3. Robustesse des panneaux | Champ clé disparu, dates, nom de champ, ligne cassée, champ retypé, valeurs relues, suppression, clés inconnues, messages traduits | W1, W2, W4, W5, W6, W8, W9, W10, W11, W12, W16 | À faire entre deux PR des panneaux composites (mêmes fichiers) |
| 4. Historique de FILTERING | Vidé au changement de projet, plus d'étapes vides, Redo préservé, Undo qui vérifie, boutons grisés pendant une tâche, Unfilter annulable et bien libellé | H1, H3, H4, L2, H8, H5, H6, H11, H12 | Rien |
| 5. Mode édition | Discard, ligne dans une section désactivée, pas vides, gel, mineurs de #794, frictions 7 à 13 | M1, M2, M4 à M10 | Rien |
| 6. Barre d'actions | Cible dite, un sens par libellé d'Unfilter, panneau supprimé, API | H2, H7, H9, H10, H14 à H17, frictions 14 à 18 | Lot 4 |
| 7. Actions carte dans les panneaux | Widget « actions » (le zoom après Filtrer vient avec la PR 3) | § 8 | Accord sur le § 8 |
| 8. Agent : régler, lancer, lire, modifier | Ce que la note prévoit à la PR 7 (régler un widget, l'ordre, lancer), plus ce que l'audit ajoute : lire un panneau, choisir valeurs et éléments, un seul ordre | A1, A2, A4, A10 à A12, A15 | PR 7 des panneaux composites |
| 9. Nouveaux widgets | Registre seule source, puis recherche, période, choix, bascule, note | § 5.1, § 8 | Après les panneaux composites, sauf accord |

Pris par la PR 3 des panneaux composites (partage confirmé le 8 décembre avec la session qui la livre), à ne
pas corriger à part : L1, W3, W7, L6, L8, W6 (montée de `VERSION`) et A1 (un seul ordre). L'effet de bord de
#806 sur « Edit widget » (M3) part dans une petite PR de la même session. W1, W2 et W4 ont été corrigés à part
(#809) : `cross_row.py` vit jusqu'à la tâche 7 de la PR 3 et un plantage au chargement n'attend pas.

**État au soir du 8 décembre.** Lot 1 : E1 et E2 faits (#812, #816).
Lot 2 : fait (#813), sauf les évaluations de la skill et, pour A9, le message d'une liste
spatiale invalide et les couches candidates. Lot 3 : W1, W2 et W4 faits (#809). Lot 4 : fait (#819 à #822),
H5 non reproduit. Le lanceur (§ 2, #814)
n'était dans aucun lot : il a été corrigé dès que ses défauts ont été prouvés. Les autres lots attendent un
accord (§ 10).

## 10. Décisions

Prises par Simon le 8 décembre au soir :

1. **Nouveaux widgets** : après les panneaux composites (PR 3 à 7), dans le lot 9.
2. **Actions carte dans les panneaux** (lot 7) : oui, après la PR 3.
3. **Unfilter de FILTERING** (H5, H6) : il retire tout le filtre, comme l'annonce son message ; Undo reste le
   pas en arrière.
4. **Reset d'EXPLORING** (E12) : il ne remet qu'EXPLORING à zéro, pas FILTERING ; l'infobulle le dira.
5. **Lien explicite entre panneaux** : oui, contre ma recommandation (§ 4.3). Sa forme reste à concevoir avec
   Simon.
6. **Ordre des lots** : 4 (historique de FILTERING), puis 5 (mode édition), puis 6 (barre d'actions). Le lot 4
   est lancé.
7. **Choix simple d'EXPLORING** : une recherche tapée sans résultat, ou un filtre qui vide la couche, ne vide
   pas le choix (comportement de #816 gardé).

Réglé entre sessions, à connaître : le correctif du § 2 laisse un panneau reprendre ses conditions de champ
tant qu'elles sont dans le filtre, même si un autre y a ajouté les siennes, là où la note disait « Unfilter
la laisse telle quelle » dès que la couche a changé. La PR 3 reprend cette règle pour les couches non
spatiales.

## 11. Non vérifié

- Rien n'a été cliqué dans QGIS hors du banc des panneaux : les constats *lus* d'EXPLORING, de l'historique
  et du mode édition restent à rejouer à l'écran, en particulier E3, E6, E8, H8, H9 et M2.
- Le comportement réel de deux listes vers une même cible (W7) et l'effet de l'ordre de deux listes en
  cascade (A1) sont déduits du code.
- Les mesures de performance d'EXPLORING (E9, E15), le rendu en groupes et le panneau détaché.
  Les bancs W8 et W13 couvrent désormais leur périmètre sous Qt6, sans valider toute l'interface.
- La réouverture d'un projet par une version plus ancienne (W6), au-delà de la lecture de `model._row`.
- Le comportement d'un petit modèle (Haiku, qwen) sur les schémas de panneau : aucune évaluation n'est
  jouable aujourd'hui (§ 5.5).
- Les interactions raster et nuage de points avec les panneaux ; les filtres différés rejoués sur une autre
  couche courante ; la priorité de Ctrl+Z dans un champ de saisie du dock.
