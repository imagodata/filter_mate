# Audit des panneaux : onglets, duos, création, fenêtre et ergonomie

Le système de panneaux tient ses règles de fond (liens, enregistrement dans le projet, cycle de vie), mais **huit défauts font perdre quelque chose à l’utilisateur ou lui cachent l’interface**, dont une régression du 18 décembre sur les flèches de la rangée d’onglets. Sept sont reproduits dans QGIS, le huitième est lu dans le code. Le reste est surtout de l’ergonomie : des gestes qui défont un duo sans le dire, une création à la main longue, deux marges de boutons différentes entre EXPLORING et les panneaux, et aucun sélecteur « Une / Plusieurs » dans les panneaux.

## Périmètre et vérification

L’audit porte sur `private/main` à `37051aec9` (21 décembre 2026), en mode par défaut (`SECTION_HEADERS = rail`, la rangée d’onglets). Il couvre la rangée d’onglets et ses déplacements, les duos, le maillon et la fusion des jumeaux, la création et la vie d’un panneau, la fenêtre des panneaux, les sections sorties du dock, la poignée entre les deux moitiés et la session de mise en page. Simon a ajouté trois axes en cours de route : simplifier la création des panneaux, garder en haut les boutons d’EXPLORING, et donner aux widgets qui filtrent directement le même sélecteur « Une / Plusieurs » qu’EXPLORING.

| Moyen | Ce qui a été fait |
|---|---|
| Bancs existants | `check_panel_tabs` 137 sur 137, `check_panels_apart` 161 sur 161, `check_panel_duos` 63 sur 63, dans QGIS 3.44.16 (LTR). |
| Scènes d’audit | Quatre scènes jouées dans QGIS 3.44.16 sans écran, en français, sur quatre couches GeoPackage de 48 points. Elles enregistrent ce qu’elles voient, sans verdict. Elles sont dans [2026-12-21-scenes](2026-12-21-scenes/) avec leur lanceur. |
| Relecture du code | Six relectures indépendantes, une par zone, puis recoupement de chaque constat grave avec le code ou une scène. |

Chaque constat porte un statut. **Reproduit** : vu dans QGIS par une scène. **Lu** : établi par la lecture du code, pas joué. Ce qui n’a pas été fait : QGIS 4 (Qt 6), QGIS 3.22, les tests unitaires, les sept autres bancs des panneaux (`check_panel_twins`, `check_linked_duo`, `check_chain_undo`, `check_duo_edit`, `check_panel_gestures`, `check_layout_session`, `check_duo_walk`), PostgreSQL et un vrai pointeur de souris.

Les points déjà connus ou tranchés par les audits du duo et des panneaux hybrides (18 au 21 décembre) ne sont pas repris : onglet personnalisé sans icône, nom unique des deux moitiés d’un duo de « + », maillon verrouillé pendant une session, Défiltrer sur la seule couche active, lot d’accessibilité reporté.

## À corriger d’abord

| N° | Nature | Statut | Ce que voit l’utilisateur | Cause et piste |
|---|---|---|---|---|
| **S1** | Bug | Reproduit | Il tire la poignée entre les deux moitiés jusqu’en haut : **toute la rangée d’onglets disparaît**, et reste absente après un changement d’onglet. Il faut retrouver la poignée, tout en haut du dock, et la tirer ou la double-cliquer pour revoir les onglets. | Le profil compact (écran de moins de 1920×1080 ou de moins de 800 px de haut, cas courant sur un portable) rend les moitiés repliables, et la rangée d’onglets est dans la moitié du haut. Mesuré : tailles `[0, 675]`, puis `[414, 261]` après un double-clic. Piste : `setChildrenCollapsible(False)` dans tous les profils, ou sortir la rangée de la moitié. [config](../../ui/config/__init__.py#L231) |
| **O1** | Régression du 18/12 | Reproduit | Avec assez de panneaux pour faire apparaître « ‹ › », **« › » ne mène jamais au dernier onglet** à certaines largeurs. Le bouton reste actif et ne fait rien. | Avec 16 onglets, bloqué à 525, 540, 615, 630 et 705 px sur 17 largeurs à flèches. Le sondage « plus large » de `69113ec4c` modifie `_first` puis relance la mise en page avec cet état. Piste : sauver et rendre l’état de défilement autour du sondage. [duo_tabs](../../ui/widgets/duo_tabs.py#L353) |
| **C1** | Bug | Reproduit | Il crée un panneau à la main : la session s’ouvre et **le contenu du panneau est caché**. Ni « Ajoutez les widgets utiles à ce panneau » ni « Ajouter un widget » ne sont visibles : il reste au panneau 48 px de haut à faire défiler, jusqu’au clic sur « Terminer ». | À 400 et 520 px, la moitié du haut reçoit 194 px, dont 48 px pour le panneau sous la barre de session. Après « Terminer », 281 px et tout se voit. Piste : placer la poignée pour le panneau vide et sa barre dès l’ouverture de la session. |
| **M1** | Bug | Reproduit | Il remplit le formulaire d’un nouveau widget et appuie sur Échap pour renoncer : **la session se termine et le widget est ajouté**. Par défaut c’est une plage numérique sur `fid`. | La page du panneau termine la session sur Échap sans regarder si la touche vient d’un champ de saisie. Piste : la même garde `_typing` que le filtre du dock. [layout_editor](../../ui/controllers/layout_editor.py#L3218) |
| **F1** | Bug | Reproduit | Dans la fenêtre des panneaux, il change le choix d’un duo « autour » et clique Filtrer : **les couches autour gardent le filtre du choix précédent**, et la bande annonce « + 2 couches » comme si elles suivaient. | Dans le dock : 24, puis 12, puis 4 entités autour, justes. Dans la fenêtre : 8 aménités gardées, 12 entités autour au lieu de 8. Le bandeau lance `modules.run` panneau par panneau, sans la logique du duo (`DuoActions`). Piste : une entrée de file par bloc, lancée par `modules.act`. [panels_zones](../../ui/layout/panels_zones.py#L1438) |
| **F2** | Bug | Reproduit (état) | La fenêtre est en colonnes et le dock montre EXPLORING + FILTERING : **Filtrer, Défiltrer et Annuler du dock visent un panneau de la fenêtre**. | Chaque page qui se montre dans la fenêtre devient le panneau actif. Mesuré : le panneau actif du dock vaut `m8` après le passage en colonnes, `m1` après une réduction de la fenêtre ; le clic sur Filtrer lui-même n’a pas été joué. Piste : ignorer dans `section_opened` les panneaux de la fenêtre. [modules_controller](../../ui/controllers/modules_controller.py#L372) |
| **D1** | Bug | Reproduit | Avec « Filtrer directement », il fusionne deux panneaux jumeaux : **la ligne « Fusionnés… Annuler » disparaît en moins de deux secondes** et la fusion ne s’annule plus. | La ligne part pendant la passe automatique qui suit la fusion. La relecture annonçait un refus (« Nothing to undo ») ; la scène a vu la ligne s’effacer : la cause exacte reste à établir. Le banc `check_panel_twins` ne coche jamais « Filtrer directement ». Piste : ne pas relancer la passe tant que la ligne propose Annuler. [panel_twins](../../ui/controllers/panel_twins.py#L415) |
| **D2** | Bug | Lu, par deux relectures | Un panneau garde une zone dessinée pour le raster que lit son partenaire. « Déplacer en haut / en bas », « S’ouvre avec ▸ » ou « Nouveau panneau dessous… » **effacent la zone sans un mot ni annulation**. | `link()` et `above_filtering()` refusent ce cas (`_zone_left`), `move`, `set_mate` et `create(mate=…)` non. Piste : la même garde. [modules_controller](../../ui/controllers/modules_controller.py#L1491) |

Simon avait signalé des onglets qui disparaissent et des icônes absentes ou fausses, sans cause établie. S1, O1, O3 et O5 font chacun disparaître des onglets ; O16 rassemble ce qui peut faire paraître une icône fausse. Ce sont des candidats, pas une cause prouvée de ce qu’il a vu.

## Parcours

### Créer un premier panneau à la main

| Étape | Aujourd’hui | Frottement |
|---|---|---|
| 1 | « + » ouvre la page « Ajouter des duos », qui lit le projet (1,2 s sur quatre couches). | Le titre parle de duos alors que l’utilisateur veut un panneau. |
| 2 | « Monter un duo à la main », sous les offres. | Le bouton dit « duo » et crée un seul panneau. |
| 3 | Dialogue : Titre (obligatoire), Partir de, Icône. | « Groupes · EXPLORING » et « Lignes · FILTERING » sont des mots de structure interne. L’icône choisie n’apparaît ensuite ni dans la rangée ni dans sa liste. |
| 4 | « Enregistrer » : le panneau naît en haut, avec FILTERING dessous, en session. | Son contenu est caché (C1). Le titre de la barre, « MODIFIER LA DISPOSITION », tient sur trois lignes coupées à 400 px. |
| 5 | « Ajouter un widget », puis le formulaire : Couche, Champ, Widget (14 types), Encadré, Titre. | Le champ proposé est `fid`, le type « Plage numérique ». Les trois raccourcis de départ sont Valeurs, Plage numérique et Filtre spatial : pas de « Choix dans une liste », alors que le panneau prend la place d’EXPLORING. |
| 6 | « Terminer ». | Échap à l’étape 5 ajoute le widget (M1). |

Il faut au moins huit gestes et trois décisions de structure (modèle de départ, type de widget, encadré) avant de voir un premier widget.

### Ajouter un duo proposé

Trois gestes : « + », une offre, « Ajouter ». Les quatre formes (« Au-dessus de FILTERING », « Duo », « Haut et bas », « Panneau simple ») demandent de connaître le vocabulaire avant d’avoir vu un duo. Un seul « Ajouter » a créé six panneaux dans la scène (trois duos d’une offre à lien deviné), sans dire combien avant, et rien ne les reprend d’un coup (C5).

### Ranger ses onglets

Les onglets forment deux groupes invisibles : les panneaux du haut (avec leur partenaire), puis les panneaux du bas seuls. Un onglet déposé dans l’autre groupe est accepté et ne bouge pas, sans message. Aucun repère ne montre où l’onglet tombera, et les flèches ne défilent pas pendant le glisser (O8).

### Changer la moitié basse d’un duo

Le maillon ouvert donne deux rangées, on choisit un autre panneau en bas, on referme : les liens sont réécrits et « Duo défait : … Annuler » reste huit secondes. Ce parcours fonctionne. Les cinq autres gestes qui défont un duo n’offrent ni message ni annulation (D3), et le maillon se referme parfois sur autre chose que ce qu’il annonce (D5).

### Travailler sur un second écran

Le bouton de la fenêtre envoie tout, le clic droit envoie un panneau à la fois, y compris pour un duo (F7). Une fois un panneau parti, il n’est plus dans la rangée ni dans la liste « Tous les panneaux », et le bouton de la fenêtre envoie les autres au lieu de le ramener (O3). Dans la fenêtre en zones, un duo est un bloc lisible, mais sans les boutons de carte (zoom, suivi), et son Filtrer n’est pas celui du dock (F1).

### Renommer, dupliquer, supprimer

Renommer demande quatre gestes : clic droit, « Modifier la disposition… », menu de la barre de session, Renommer (C7). Dupliquer propose le même titre et déclenche aussitôt « Deux panneaux “X” en haut. Les fusionner ? » (C2). Supprimer est définitif et sa confirmation dit toujours que le filtre est retiré des couches, même sans filtre (C6).

## Les trois axes demandés

### A. Simplifier la création des panneaux

Proposition : que « + » réponde d’abord à trois intentions sur la couche active, et garde la page actuelle pour le reste.

| Entrée de « + » | Ce qu’elle crée, en un clic |
|---|---|
| **Explorer « Aménités »** | Un panneau en haut, FILTERING dessous, nommé d’après la couche, avec le sélecteur « Une / Plusieurs » de l’axe C sur le champ d’affichage de la couche et la marge d’EXPLORING (axe B). |
| **Filtrer « Aménités » par un champ…** | Un panneau avec une liste de valeurs ou une plage, selon le type du champ choisi. |
| **Chiffres et graphiques** | Un panneau de tableau de bord sur la couche. |
| **Duos lus dans le projet…** | La page d’aujourd’hui. |
| **Le demander à l’agent** | Inchangé. |

Ce qui disparaît du chemin :

- **Le dialogue.** Le titre vient de la couche (rendu unique : « Aménités 2 ») et se corrige par un double-clic sur l’onglet. « Partir de » se déduit de l’entrée choisie.
- **L’icône à la création.** Elle n’est pas montrée dans la rangée. Soit elle sort du formulaire, soit la liste « Tous les panneaux » la montre.
- **Le panneau vide.** Le premier widget est déjà là. Pour un panneau vide voulu, les raccourcis de départ restent en vue (C1) et proposent « Choisir » en premier.

Sur la page des duos : la renommer « Ajouter des panneaux », écrire le nombre de panneaux sur le bouton (« Ajouter 6 panneaux »), n’afficher que la forme conseillée avec « Autres formes… », et laisser une ligne « 6 panneaux ajoutés : Annuler » (C5). Renommer, Dupliquer (« X (copie) ») et Icône reviennent au clic droit de l’onglet (C7, C2).

Le chemin à la main passe de huit gestes à deux : « + », puis « Explorer “Aménités” ».

### B. Garder en haut les boutons d’EXPLORING

Aujourd’hui les deux marges ne se ressemblent pas, pour des fonctions proches :

| Rang | Marge d’EXPLORING (couche vecteur) | Marge d’un panneau du haut (entités) |
|---|---|---|
| 1 | Zoomer sur la sélection | Faire clignoter ce qui est choisi (icône d’Identifier) |
| 2 | Sélection : garder la carte et les widgets en phase | Zoomer sur ce qui est choisi |
| 3 | Identifier | Suivre le choix (une autre icône que le suivi d’EXPLORING) |
| 4 | Suivre les entités sur la carte | Choisir sur la carte (une icône proche de « Sélection ») |
| 5 | ⋯ : choix des boutons, lien, réinitialiser | Dessiner une zone |
| 6 |  | Écrire le choix dans une couche |

Passer de l’onglet EXPLORING à un panneau déplace donc Zoom, Identifier et Suivre d’un rang, change l’icône du suivi et retire le menu ⋯ : le choix des boutons d’un panneau ne s’ouvre que par un clic droit sur un bouton. La marge n’existe pas dans plusieurs cas : panneau en bas, panneau vide, panneau en lignes à boutons, session en cours, fenêtre des panneaux en zones (voulu et tenu par `check_panels_window`), et après un retour des zones (F3, un bug). [Règle d’affichage](../../ui/widgets/module_tab.py#L365) · [Boutons d’un panneau](../../core/modules/margin_tools.py#L21) · [Boutons d’EXPLORING](../../core/domain/exploring_tools.py#L34)

Proposition :

1. **Un seul ordre pour les quatre premiers boutons**, aux mêmes places que dans EXPLORING : Zoom, Sélection ou Choisir sur la carte, Identifier ou Clignoter, Suivre. Les boutons propres aux panneaux (Zone, Écrire dans une couche) viennent après.
2. **Les mêmes icônes et les mêmes mots** pour Zoom et Suivre des deux côtés.
3. **Le bouton ⋯ au pied de la marge du panneau**, comme dans EXPLORING.
4. **La marge suit le panneau qui choisit**, où qu’il soit : seul, en bas, et dans un bloc de la fenêtre (une rangée horizontale dans l’en-tête du bloc suffit).

À décider : dans un panneau, un choix sélectionne déjà sur la carte par défaut. Le bouton « Sélection » d’EXPLORING y serait donc soit absent, soit remplacé par « Choisir sur la carte » au même rang.

### C. Un sélecteur « Une / Plusieurs » dans les panneaux

EXPLORING a un seul groupe « Choisir » avec trois segments, « Une », « Plusieurs », « Expression », le champ « Affiché par » et les flèches. Les panneaux ont trois widgets séparés pour la même chose :

| Widget de panneau | Ce qu’il choisit | Écart avec EXPLORING |
|---|---|---|
| « Choix dans une liste » (`pick`) | Une entité ou une valeur, avec « ‹ › ». | Pas de bascule vers plusieurs. « Affiché par » se règle dans le formulaire du widget, en session. |
| « Valeurs » (`values`) | Plusieurs valeurs d’un champ, cochées. | Pas de bascule vers une seule, pas de flèches. |
| « Filtre spatial » (`spatial`) | Une entité, plusieurs ou une expression : les trois modes d’EXPLORING. | Le mode se règle dans le formulaire du widget, en session, pas dans le widget. |

Passer d’une à plusieurs demande aujourd’hui une session de crayon et « Changer en », qui perd le choix en cours (M7). Deux de ces widgets ne peuvent pas porter sur le même champ dans un panneau : la scène a reçu « A row of this panel already filters 'type' of this layer ».

Proposition : un widget « Choisir » qui reprend le groupe d’EXPLORING tel quel.

- **Les segments « Une | Plusieurs » dans le widget**, actionnables sans session. « Expression » reste une option du formulaire, masquée par défaut.
- **Le choix survit à la bascule** : d’une à plusieurs, l’entité choisie reste cochée ; de plusieurs à une, la première cochée reste.
- **Le même habillage** : flèches en mode « Une », liste cochée avec recherche et effectifs en mode « Plusieurs », « Affiché par » repris des réglages EXPLORING de la couche à la création.
- **« Filtrer directement » s’applique à chaque choix**, comme pour les autres widgets.
- **Modèle** : `pick` gagne un `mode` (`single` ou `multiple`), comme `spatial` en a déjà un. Sa condition passe de l’égalité à `IN (…)`. Les `pick` existants restent en mode simple ; « Valeurs » reste tel quel pour les champs qui ne sont pas une clé.

Ce widget serait le premier raccourci d’un panneau placé au-dessus de FILTERING et le contenu de « Explorer “couche” » (axe A). Il demande une conception avant le code : format enregistré, lecture par une 5.2 qui ne le connaît pas, croisement avec les graphiques cliquables.

## Constats par zone

P2 : gênant ou trompeur. P3 : mineur ou rare.

### Rangée d’onglets

| N° | P | Nature | Statut | Constat | Piste |
|---|---|---|---|---|---|
| O1 | P1 | Régression | Reproduit | Voir « À corriger d’abord ». | |
| O2 | P2 | Bug | Reproduit | Maillon ouvert : l’onglet ouvert a défilé hors de la rangée, on le choisit dans la liste pour le revoir, **sa moitié se replie**. | Un choix venu de la liste ne replie jamais. [duo_tabs](../../ui/widgets/duo_tabs.py#L585) |
| O3 | P2 | Ergonomie | Reproduit | Un panneau sorti du dock ou envoyé dans la fenêtre quitte la rangée **et la liste « Tous les panneaux »**. Avec un seul panneau dans la fenêtre, le bouton de la fenêtre y envoie les sept autres au lieu de le ramener. | Une section « Hors du dock » dans la liste, avec « Ramener » ; un bouton de fenêtre qui dit l’état mixte. [duo_view](../../ui/layout/duo_view.py#L155) |
| O4 | P2 | Ergonomie | Reproduit | De la place vide alors que des onglets sont cachés : 81 px libres et trois onglets cachés à 430 px, 100 px et deux cachés à 520 px. Seul le premier nom de la suite s’abrège ; un voisin long (« Tourisme et monuments », 150 px) bloque les suivants. | Abréger aussi les onglets au repos jusqu’à `NAME_LEAST`. |
| O5 | P2 | Bug | Reproduit | À 327 px, EXPORTING ouvert : **l’onglet EXPLORING + FILTERING quitte la rangée** alors que 53 px sont libres. La docstring le dit « toujours là, comme AGENT ». | Dans `_placed`, un onglet natif au repos prend la place d’une icône dès que son nom ne tient pas. [duo_tabs](../../ui/widgets/duo_tabs.py#L476) |
| O6 | P2 | Ergonomie | Reproduit | À 380 px, le bouton de la fenêtre est dans la rangée ou dans la liste selon l’onglet ouvert, et « ‹ › » vont et viennent : « + », la liste et EXPORTING se décalent de 36 px. Là où était « + » se trouve le bouton qui envoie tout dans la fenêtre. | Rejoint la recommandation en attente : bouton de fenêtre à place fixe, le dernier onglet cède sa place. |
| O7 | P2 | Ergonomie | Reproduit | Rien n’annonce les onglets cachés. À 327 et 380 px un seul panneau est visible, les autres ne sont que dans la liste, dont le bouton ne change pas. Sous 465 px, avec 16 onglets, il n’y a pas de flèches du tout. Les flèches font 16 px, sans bord. Onglets et boutons d’action ont le même dessin. | Un compteur sur le bouton de liste (« +3 ») ; des flèches de la taille des boutons ; un trait entre onglets et actions. |
| O8 | P2 | Ergonomie | Reproduit | Glisser un onglet : deux groupes invisibles, un dépôt accepté sans effet, pas de repère d’insertion, pas de défilement pendant le glisser. | Un repère limité aux places valides ; défiler au survol des flèches. [tabs](../../core/modules/tabs.py#L89) |
| O9 | P3 | Bug | Lu | Le bouton d’un panneau sorti, déposé à un endroit de la rangée, revient à son ancienne place. Maillon ouvert, l’index de la rangée est appliqué au rail caché : un ordre faux est enregistré puis corrigé. | Traduire l’index par `rules.moved` avant `attach`. |
| O10 | P3 | Ergonomie | Lu | « + » reste actif pendant un filtrage, dans un projet en lecture seule ou à 100 panneaux : le clic ne fait rien et ne dit rien. | Suivre l’état du bouton de création, ou dire pourquoi. |
| O11 | P3 | Bug | Lu | `_last`, `_rest`, `_unfolded`, `_stood` de la vue ne sont pas remis à zéro au changement de projet, et les clés `m1`, `m2` se réutilisent : revenir d’EXPORTING peut ouvrir le `m1` du nouveau projet. | Réinitialiser au changement de projet et à la suppression. |
| O12 | P3 | Bug | Lu | Sous AGENT, on fait défiler les noms puis on ferme AGENT : l’onglet rouvert reste hors de la rangée. | Remettre `_roamed` à faux quand l’onglet courant redevient un panneau. |
| O13 | P3 | Clavier | Lu | Maillon ouvert et EXPORTING ouvert : Ctrl+PgDown ne passe plus par les panneaux du bas. | Ajouter `_elsewhere` au parcours. |
| O14 | P3 | Bug | Lu | CONFIGURATION ouvert, dock de 300 à 320 px : la rangée déborde de 3 à 17 px. | Compter la largeur nommée dans `minimumSizeHint`. |
| O15 | P3 | Ergonomie | Reproduit | Après un aller-retour de tous les panneaux dans la fenêtre, le panneau ouvert avant n’est pas rouvert : le dock reste sur EXPLORING + FILTERING. | Retenir l’onglet ouvert au départ. |
| O16 | P3 | Icônes | Vu et lu | L’icône du duo natif change avec le maillon : entonnoir maillon fermé, loupe dans la rangée du haut maillon ouvert. Si le rendu d’une icône échoue, le bouton reste vide, sans texte. Les icônes suivent le thème du gestionnaire d’icônes, la pastille suit la feuille de style. | Une icône stable pour le duo natif ; un texte de repli ; une seule source pour le thème. |

### Duos, maillon et jumeaux

| N° | P | Nature | Statut | Constat | Piste |
|---|---|---|---|---|---|
| D1, D2 | P1 | Bug | | Voir « À corriger d’abord ». | |
| D3 | P2 | Ergonomie | Reproduit pour deux gestes | Seul le maillon offre « Duo défait : Annuler ». « Déplacer en haut / en bas », « S’ouvre avec ▸ un autre panneau », « Ouvrir avec FILTERING », « Placer au-dessus de FILTERING » et « Nouveau panneau dessus / dessous… » défont un duo sans message ni annulation. Remettre le panneau à sa place ne rend pas le lien. | Appeler `offer_link_undo` avec `duo_links.broken_by` après ces gestes. [modules_controller](../../ui/controllers/modules_controller.py#L1500) |
| D4 | P2 | Bug | Reproduit | « S’ouvre avec ▸ Aucun autre panneau » sur le panneau affiché au-dessus de FILTERING : le lien est retiré du projet, l’écran ne change pas, le panneau agit toujours comme explorateur, et le maillon propose « Cliquez pour lier “X” et “FILTERING” ». | Rouvrir le panneau seul quand son lien est retiré alors que la paire est affichée. |
| D5 | P2 | Ergonomie | Reproduit | Maillon ouvert, EXPLORING en haut, un panneau en bas. L’infobulle dit « Cliquez pour les ouvrir ensemble ». Au clic, FILTERING remplace le panneau, aucun lien n’est créé, rien n’est dit. | Une infobulle propre à ce cas (« FILTERING reviendra sous EXPLORING »), ou garder le panneau. [duo_view](../../ui/layout/duo_view.py#L287) |
| D6 | P3 | Bug | Reproduit | « S’ouvre avec ▸ » liste un panneau placé au-dessus de FILTERING sans « (aujourd’hui avec FILTERING) » : le choisir lui retire FILTERING sans prévenir. | Ajouter `explorers` aux panneaux déjà pris. |
| D7 | P3 | Bug | Lu | « S’ouvre avec ▸ FILTERING » est proposé même quand FILTERING est éteint, alors que « Ouvrir avec FILTERING » est masqué dans ce cas. | `_has_filtering()` pour les deux. |
| D8 | P2 | Ergonomie | Lu | Deux jumeaux, l’ancien en duo, l’autre au-dessus de FILTERING : la bande propose « Les fusionner ? », le clic est refusé, alors que la fusion dans l’autre sens réussit. Le refus ne le dit pas. | Proposer le sens qui marche, ou griser avec la raison. [twins](../../core/modules/twins.py#L172) |
| D9 | P2 | Ergonomie | Lu, figé par un test | Fusionner un panneau en duo dans un panneau sans partenaire laisse le partenaire orphelin et le panneau gardé seul. Le cas « au-dessus de FILTERING » fait l’inverse. | Le panneau gardé sans partenaire reprend celui du disparu. |
| D10 | P2 | Bug | Vérifié en Python par la relecture | Deux widgets « Valeurs de la zone » du même raster, l’un en valeur, l’autre en pente, sont jugés identiques : la fusion en perd un et le présente comme « déjà ici ». | Compter `quantity` dans l’identité de ce type. [twins](../../core/modules/twins.py#L222) |
| D11 | P3 | Ergonomie | Lu | Après l’annulation d’une fusion, la bande redemande aussitôt « Les fusionner ? ». | Mettre la paire de côté à l’annulation. |
| D12 | P3 | Ergonomie | Lu | L’annulation de « Duo défait » est refusée dès qu’un panneau quelconque est renommé ou créé, avec un message faux (« the duos changed since »). | Ne comparer que les panneaux concernés. |
| D13 | P3 | Bug | Lu | Annuler cliqué pendant un filtrage : la ligne relance son délai de 8 s puis part sans avoir annulé si le filtrage dure plus. | Suspendre le délai, ou rejouer à la fin de la passe. |
| D14 | P3 | Bug | Lu | Un onglet déposé sur l’autre rangée et refusé n’est signalé que dans le journal. | Le dire dans le panneau. |
| D15 | P3 | Bug | Lu | Dans la bande, le filtre d’un autre panneau placé au-dessus de FILTERING n’est plus attribué (« par … ») : `duo: "filtering"` est lu comme un identifiant de panneau. | Passer par `model.mate`. [panel_criteria](../../ui/controllers/panel_criteria.py#L192) |

### Création et vie d’un panneau

| N° | P | Nature | Statut | Constat | Piste |
|---|---|---|---|---|---|
| C1 | P1 | Bug | Reproduit | Voir « À corriger d’abord ». | |
| C2 | P2 | Ergonomie | Lu | « Dupliquer le panneau » propose le même titre dans la même pile : la bande des jumeaux propose aussitôt de fusionner la copie. | Proposer « X (copie) ». [module_editor](../../ui/dialogs/module_editor.py#L176) |
| C3 | P2 | Bug | Lu | FILTERING éteint : « + » coche quand même la forme « Au-dessus de FILTERING ». Le panneau du bas n’est pas créé et FILTERING n’est pas là pour le remplacer. | `forms(above=_has_filtering())` à chaque ouverture. [ready_duos](../../ui/controllers/ready_duos.py#L115) |
| C4 | P2 | Bug | Lu | « + » en forme « Au-dessus de FILTERING » remplace, pour la couche, le prédicat et la distance réglés dans FILTERING. Supprimer le panneau ne les rend pas. | Ne pas écraser un réglage déjà posé, ou le dire sur la carte de l’offre. |
| C5 | P2 | Ergonomie | Reproduit en partie | Un « Ajouter » a créé six panneaux. Il peut aussi écrire des relations et régler FILTERING. Rien n’annule l’ensemble ; la même offre faite par l’agent est une étape annulable. | Une ligne « N panneaux ajoutés : Annuler ». |
| C6 | P2 | Ergonomie | Lu | Supprimer est définitif. La confirmation dit toujours « Its filter is removed from the layers », même sans filtre, et ne dit pas que le partenaire s’ouvrira seul. | Un texte selon le cas, et une ligne Annuler. [modules_controller](../../ui/controllers/modules_controller.py#L1823) |
| C7 | P2 | Ergonomie | Reproduit | Hors session, le clic droit d’un onglet n’offre ni Renommer, ni Dupliquer, ni Icône. Dans le code, le bouton qui confirme le renommage s’appelle « Rename… », comme s’il ouvrait autre chose. | Remettre ces entrées au clic droit ; double-clic pour renommer. [section_panels](../../ui/layout/section_panels.py#L3074) |
| C8 | P2 | Ergonomie | Reproduit | Le menu d’un onglet emploie « Ouvrir » dans quatre sens (« Ouvrir X dans son propre panneau », « Ouvrir dans la fenêtre des panneaux », « Ouvrir avec FILTERING », « S’ouvre avec »), mêle « sections » et « panneaux », double « Ouvrir avec FILTERING » et « S’ouvre avec ▸ FILTERING », place « Supprimer » au milieu, et répète « Filtrer directement » dans chaque panneau alors que l’option vaut pour tout le dock. L’onglet d’un duo range tout cela dans deux sous-menus. | Un verbe par action (« Détacher », « Envoyer dans la fenêtre », « Associer à ») ; Supprimer en dernier ; une seule entrée « Filtrer directement (tout le dock) ». |
| C9 | P3 | Bug | Lu | Un titre avec « & » perd ce caractère dans « Open {} in its own panel » et « Group with {} ». | `.replace("&", "&&")`. |
| C10 | P3 | Ergonomie | Lu | Scinder une moitié de duo crée des parties sans lien, hors de l’onglet du duo ; la confirmation ne le dit pas. Une coupe par couches peut recréer un titre existant. | Le dire ; éviter un titre pris. |
| C11 | P3 | Bug | Lu | Pendant la session de son propre panneau qui filtre, « Supprimer ce panneau » est grisé au clic droit et actif dans la barre de session. | Le même test que `delete()`. |
| C12 | P3 | Ergonomie | Lu | Si la lecture des offres échoue, la page dit « Aucun duo à proposer… ou leurs duos sont déjà là ». Plusieurs messages d’échec de « + » restent en anglais. | Un texte d’échec distinct, traduit. |
| C13 | P3 | Ergonomie | Lu | Une couche retirée puis rajoutée garde son panneau (retrouvée par son nom), mais « + » repropose le duo, ce qui crée des jumeaux. | Résoudre les couches par `layer_of`. |
| C14 | P3 | Ergonomie | Lu | La forme « Haut et bas » de « + » ouvre le maillon de tout le dock et l’enregistre ; un ajout en « Duo » le referme. | Ne pas changer un mode global depuis « Ajouter ». |
| C15 | P3 | À mesurer | Non vérifié | « + » lit les relations, les profils et jusqu’à 100 000 valeurs par couche sur le fil principal. À essayer sur un projet de cinquante couches PostgreSQL distantes. | Tâche annulable. |

### Fenêtre des panneaux

| N° | P | Nature | Statut | Constat | Piste |
|---|---|---|---|---|---|
| F1, F2 | P1 | Bug | Reproduit | Voir « À corriger d’abord ». | |
| F3 | P2 | Bug | Lu | Un panneau ramené des zones garde l’état « lignes ailleurs » : ses cartes ne se rejoignent pas et sa marge d’actions reste cachée. | Retirer la clé de `members` avant `forget`, ou `_configure()` à la fin de `take`. [panels_window](../../ui/layout/panels_window.py#L1030) |
| F4 | P2 | Bug | Lu | « Plier » une tuile en zones ne plie rien : le contrôle prêté n’est plus enfant du groupe. | Cacher le contrôle quand la ligne est pliée. |
| F5 | P2 | Bug | Lu | Colonnes ou zones, ordre et largeurs des blocs, carte : ces réglages ne sont écrits qu’au prochain pas de mise en page ou à l’enregistrement. Un rechargement du plugin ou un plantage les perd. | Écrire sans marquer le projet modifié. |
| F6 | P2 | Ergonomie | Lu | Ctrl+Z a trois sens dans la fenêtre : le panneau du contrôle en zones, rien sur le bandeau, l’annulation globale du dock en colonnes. | En colonnes, viser le panneau de la colonne qui a le focus. |
| F7 | P2 | Ergonomie | Lu et vu au menu | Un duo s’envoie moitié par moitié par le clic droit, alors que « Ramener au dock » et le glisser emmènent les deux. | « Ouvrir le duo dans la fenêtre » au premier niveau. |
| F8 | P2 | Ergonomie | Lu | Un panneau placé au-dessus de FILTERING change de rôle dans la fenêtre : il filtre lui-même, EXPLORING reprend sa place dans le dock, et rien ne le dit. | L’interdire, ou une note dans le bloc. |
| F9 | P2 | Ergonomie | Lu | Fenêtre réduite avec tous les panneaux : le bouton du dock ne fait que tout ramener. Sous Windows, une fenêtre enfant n’a pas de bouton dans la barre des tâches. | Un premier clic la remet devant. |
| F10 | P3 | Ergonomie | Vérifié en Python par la relecture | Après un seul bloc déplacé, l’ordre des blocs ne suit plus celui des onglets, et un bloc dont le nom change (un partenaire arrive) saute à la fin. | Retrouver un bloc par n’importe lequel de ses panneaux. |
| F11 | P3 | Ergonomie | Reproduit | En colonnes, la bande des critères est en bas de la colonne d’un panneau du haut et en haut de celle d’un panneau du bas. Le bandeau affiche deux notes au même nom pour les deux moitiés d’un duo (« Aménités : Filtre appliqué · 1 couche(s) », « … 2 couche(s) »). | La bande au même endroit dans chaque colonne ; une note par bloc. |
| F12 | P3 | Divers | Lu | Échap quitte le plein écran depuis un champ de saisie. Chaque redimensionnement recalcule toutes les zones. Relations relit le projet toutes les 1,5 s. La carte reste branchée quand le dock se ferme. Une `RuntimeError` dans `window.add()` peut laisser un panneau sans attache. | À traiter avec le lot de la fenêtre. |

### Sections sorties du dock et poignée

| N° | P | Nature | Statut | Constat | Piste |
|---|---|---|---|---|---|
| S1 | P1 | Bug | Reproduit | Voir « À corriger d’abord ». | |
| S2 | P2 | Trou d’un correctif du 20/12 | Lu | Pendant la session d’un duo, la puce d’une moitié sortie, déposée sur le corps du dock, la ramène quand même. `6a7ecc2f6` a posé la garde `_waits` sur quatre chemins ; le filtre d’événements du dock et `_fuse_tabbed` ne l’ont pas. | La même garde. [section_panels](../../ui/layout/section_panels.py#L2808) |
| S3 | P2 | Bug | Lu, non obtenu dans les scènes | Pour les paires natives, une poignée tirée une fois enregistre une seule part pour tout le dock et tous les projets, et coupe le placement automatique jusqu’à un double-clic. Les paires personnalisées sont gardées par paire et par projet. Dans les scènes, AGENT occupait tout le dock et le cas n’a pas pu être joué. | Ranger les paires natives comme les autres. [stack_room](../../ui/layout/stack_room.py#L234) |
| S4 | P2 | Bug | Lu | Deux sources pour « section sortie » : QSettings et la mise en page du projet. Un projet sans mise en page ramène tout, puis activer EXPORTING ressort FILTERING d’après QSettings. | `remember_groups()` à la fin de `_restore_panels`. |
| S5 | P2 | Ergonomie | Lu | Décocher « FilterMate: FILTERING » dans Vue > Panneaux cache la section sans la ramener : elle n’est plus nulle part, et le dock ne propose rien pour la retrouver. Même famille que O3. | Traiter ce masquage comme une fermeture. |
| S6 | P2 | Bug | Lu, mode `stacked` | Deux panneaux du bas de même titre : le clic droit sur l’en-tête du premier ouvre le menu du second. | Associer chaque bouton à son index, pas à son texte. |
| S7 | P3 | Ergonomie | Lu | Une section ramenée revient repliée et son duo n’est pas reformé. | Rouvrir et reformer la paire si elle était ouverte dans son panneau. |
| S8 | P3 | Ergonomie | Lu | FILTERING dans son propre panneau et un panneau personnalisé ouvert dans le dock : Filtrer et Annuler passent dans la barre du dock et reviennent selon le focus. | Ne jamais retirer ses boutons à FILTERING sorti. |
| S9 | P3 | Ergonomie | Lu | Dock flottant : une section sortie par le menu s’ancre à droite de la fenêtre QGIS, loin du dock. Un duo déposé hors du dock pose sa moitié basse décalée d’une demi-largeur. Après la sortie de FILTERING, c’est EXPORTING qui s’ouvre plutôt qu’EXPLORING. Dans les cinq secondes après l’ouverture d’une paire, une liste qui se remplit déplace la poignée pendant qu’on lit. | À traiter ensemble. |

### Session de mise en page

| N° | P | Nature | Statut | Constat | Piste |
|---|---|---|---|---|---|
| M1 | P1 | Bug | Reproduit | Voir « À corriger d’abord ». | |
| M2 | P2 | Bug | Lu | « Terminer » pendant la passe d’un autre panneau affiche « The custom panels could not be saved in this project », avec Réessayer. La vraie raison (attendre la fin du filtrage) part avec le formulaire. | Ne pas compter un refus « occupé » comme un échec d’écriture. [module_editors](../../ui/controllers/module_editors.py#L229) |
| M3 | P2 | Ergonomie | Lu | Pendant une opération, Annuler, Rétablir, déplacer, redimensionner et « Changer en » échouent sans un mot ; seul Abandonner est grisé avec sa raison. | Un message commun, et griser Annuler et Rétablir. |
| M4 | P3 | Bug | Lu | Un simple clic sur la poignée de hauteur vide tous les formulaires à voix haute : « Incomplete widget settings… », formulaire déplié, vue qui saute. | Vider seulement si la hauteur change, en silence. |
| M5 | P3 | Ergonomie | Lu | Le premier glisser d’une poignée de hauteur ne montre rien avant le relâcher. | Allumer l’aperçu au premier mouvement. |
| M6 | P3 | Ergonomie | Lu | Les refus restent en rouge au pied du panneau jusqu’au prochain Filtrer. | Effacer au geste suivant et à la fin de la session. |
| M7 | P3 | Ergonomie | Lu | « Changer en » perd le choix, le tri et l’agrégat, même en revenant au type d’origine. | Garder le choix entre valeurs, liste et barres. Voir l’axe C. |
| M8 | P3 | Ergonomie | Lu | Le sous-menu des types disparaît sans raison quand la couche manque ; « Plage numérique » est proposé puis refusé ; Plus haut et Plus bas sont grisés sans infobulle. | Dire la raison. |
| M9 | P3 | Régression du 20/12, cas rare | Lu | Abandonner puis Annuler la question perd la hauteur réglée dans les 300 ms précédentes (`e136b6153`). | Oublier les flèches après la confirmation. |
| M10 | P3 | Ergonomie | Lu | Dock en onglet avec le panneau Couches de QGIS : regarder Couches termine la session. | Ne pas finir sur un simple changement d’onglet. |
| M11 | P3 | Ergonomie | Lu | Session d’un seul panneau : déposer une ligne ailleurs fait suivre la session, et le panneau d’origine en sort. Pendant « Modifier tous les panneaux », le menu d’une puce rétrécit la session à un panneau. Le crayon avec le maillon ouvert remplace la moitié choisie par le partenaire. | À traiter ensemble. |
| M12 | P3 | Ergonomie | Lu | Glisser-déposer : curseur interdit sans raison dans trois cas, repère affiché pour un dépôt qui sera refusé. | Dire la raison, cacher le repère. |
| M13 | P3 | Bug | Lu | Un widget passé à l’autre moitié garde son code d’encadré et peut fusionner avec une carte de même code. | Libérer le code à l’arrivée. |
| M14 | P3 | Ergonomie | Reproduit | À 400 px, le titre de la barre de session tient sur trois lignes et il est coupé. | Un titre court, ou une icône seule sous 450 px. |

## Lots proposés

| Lot | Contenu | Pourquoi dans cet ordre |
|---|---|---|
| 1. Pertes et régressions | S1, O1, C1, M1, F1, F2, D1, D2 | Chacun cache l’interface, perd un choix ou filtre faux. Huit correctifs courts, chacun avec son contrôle dans un banc. |
| 2. Rangée d’onglets | O2 à O8, puis O9 à O16 | La rangée est ce qu’on voit en premier ; O3 et O5 complètent S1 et O1 sur les onglets qui disparaissent. |
| 3. Liens des duos | D3 à D7, puis D8 à D15 | Une même réponse pour tous les gestes qui défont un duo : le dire, et offrir Annuler. |
| 4. Création simplifiée | Axe A, C2 à C8 | À concevoir avec Simon avant le code. |
| 5. Marge commune | Axe B, F3 | Petit lot une fois l’ordre des boutons décidé. |
| 6. Sélecteur « Une / Plusieurs » | Axe C, M7 | Demande une conception (format, compatibilité). |
| 7. Fenêtre des panneaux | F3 à F12, S2 à S9 | Après le lot 1, qui en règle les deux bugs graves. |
| 8. Session de mise en page | M2 à M14 | Surtout des refus à expliquer. |

## Décisions à prendre

1. **Poignée (S1).** Interdire le repli des moitiés dans tous les profils, ou sortir la rangée d’onglets de la moitié du haut ? La première option est un correctif d’une ligne.
2. **Ordre des onglets (O8).** Garder les deux groupes (hauts, puis bas seuls) en les montrant, ou laisser un panneau du bas se placer n’importe où ?
3. **Création (axe A).** Retirer le dialogue et l’icône de la création à la main ? Les trois entrées proposées sont-elles les bonnes ?
4. **Marge (axe B).** La marge doit-elle exister pour un panneau du bas qui choisit, et dans les blocs de la fenêtre, où un banc tient aujourd’hui son absence ?
5. **Sélecteur (axe C).** Un seul widget « Choisir » qui remplace « Choix dans une liste », ou un troisième type à côté ? « Expression » en fait-il partie ?
6. **Fusion des jumeaux (D9).** Le panneau gardé doit-il reprendre le partenaire du panneau disparu ? Un test fige aujourd’hui le contraire.
7. **Supprimer (C6).** Une ligne Annuler après la suppression d’un panneau, comme pour un duo défait ?

## Ce qui a été trouvé sain

- **Liens.** Lier par le maillon, défaire plusieurs duos d’un coup avec un seul texte, annuler : les liens reviennent tous. `settled` nettoie les liens morts et asymétriques.
- **Rangée.** L’onglet ouvert reste visible tant qu’on n’a pas fait défiler. Ctrl+PgDown passe par AGENT, EXPORTING et les onglets cachés. Le défilement arrière va jusqu’au premier nom. Un renommage se propage partout.
- **Fenêtre.** Aucun chemin normal ne laisse un panneau à la fois dans le dock et dans la fenêtre, ni dans aucun des deux. « Ramener » d’un bloc ramène les deux moitiés. La fenêtre est créée une seule fois, sans signal doublé.
- **Sections.** Sortie et retour simples, dernière section retenue dans le dock, déchargement du plugin sans panneau fantôme.
- **Session.** Ctrl+Z va dans la bonne pile, un pas par rafale de flèches, Annuler rend un widget supprimé avec ses réglages, le projet n’est pas marqué modifié sans changement.
- **Création.** Titre vide refusé, pas de doublon au second Ajouter, pas de demi-duo si une couche disparaît, panneaux d’un projet jamais passés dans un autre, aucun dialogue modal.

## Rejouer les scènes

```bash
docs/audits/2026-12-21-scenes/run_scene.sh scene_3_rows.py            # QGIS LTR, en français
FM_AUDIT_ONLY=N docs/audits/2026-12-21-scenes/run_scene.sh scene_4_last.py
```

| Scène | Ce qu’elle joue | Constats |
|---|---|---|
| `scene_1_tabs.py` | La rangée de 327 à 520 px avec cinq panneaux, le parcours clavier, les glisser, les menus, le maillon, les déplacements, la fenêtre. | O4 à O8, O15, D3, D6, C7, C8 |
| `scene_2_flows.py` | La page « + », le panneau à la main, Échap dans un formulaire, le sélecteur d’EXPLORING face à `pick`, les liens, la poignée, la fusion avec « Filtrer directement ». | C1, M1, M14, D1, D3, D4, D5, S1 |
| `scene_3_rows.py` | Seize onglets de 330 à 705 px, un panneau dans la fenêtre, le panneau actif du dock, le choix dans la liste maillon ouvert. | O1, O2, O3, F2, C5 |
| `scene_4_last.py` | Le panneau à la main mesuré, un duo « autour » filtré dans le dock puis dans la fenêtre. | C1, F1, F11 |

Chaque scène écrit `audit.json` (ce qu’elle a mesuré) et `shots/` (ses captures). Un correctif du lot 1 devrait reprendre le scénario de sa scène dans le banc de sa zone, avec un vrai contrôle.
