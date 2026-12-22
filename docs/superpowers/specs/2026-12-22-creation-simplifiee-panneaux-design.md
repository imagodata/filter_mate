# Création simplifiée des panneaux — conception (lot 4 de l'audit, axe A)

État : approuvé par Simon le 22/12/2026 (« oui »), avec « choisir peut etre avec icones de exploring », précisé ensuite :
les boutons d'EXPLORING à côté du widget (sa lecture 1). Rapport d'origine : `docs/audits/2026-12-21-panneaux-onglets-duos-ergonomie.md`
(« A. Simplifier la création des panneaux », constats C2, C5, C7).

## Pourquoi

Simon, le 21/12 : « il faut aussi simplifier creation pannels », « par defaut panneaux haut avec boutons exploring »,
« faciliter creation pannels ». Aujourd'hui, créer un panneau à la main demande au moins huit gestes et trois
décisions de structure avant de voir un premier widget :

1. « + » ouvre la page « Ajouter des duos », qui lit tout le projet (1,2 s sur quatre couches) ;
2. « Monter un duo à la main » ;
3. un dialogue : titre, « Partir de » (« Groupes · EXPLORING », « Lignes · FILTERING »), icône ;
4. le panneau naît vide, en session de mise en page ;
5. « Ajouter un widget » et son formulaire : couche, champ, widget, encadré, titre ;
6. « Terminer ».

Le lot 5 (#132) a donné aux panneaux le widget « Choisir » d'EXPLORING : un panneau qui explore une couche peut
désormais naître complet, en un clic.

## Objectifs

- « + » répond d'abord à ce qu'on veut faire **de la couche active** : l'explorer, la filtrer par un champ, en lire
  les chiffres. Un clic (deux pour choisir un champ), un panneau utilisable aussitôt, sans dialogue ni session.
- Le reste reste accessible, une ligne plus bas : la page des duos proposés, le panneau vide, l'agent.
- Pas de panneau en double pour la même intention sur la même couche.

## Non-objectifs

- Pas de changement du format des projets : les panneaux créés sont ceux que `ModulesController.create` fait déjà.
- Pas de refonte de la page des duos au-delà de ses libellés, du nombre sur son bouton et de son Annuler (C5).
- Pas de création depuis un raster ou un nuage de points dans ce lot (leurs panneaux ont leurs propres widgets).
- Les menus d'onglet (C8 : un verbe par action), C3, C4, C6, C9 à C15 restent hors du lot.

## Anti-objectifs

- Un menu de plus qui demande de connaître le vocabulaire interne (« duo », « Groupes », « Lignes »).
- Un clic qui crée plusieurs panneaux sans le dire, ou rien sans le dire.
- Un panneau créé qui écrase un réglage de FILTERING (le défaut C4 de la page des duos ne doit pas se répéter).

## Approches pesées

- **A. « + » ouvre un petit menu d'intentions sur la couche active** (choisie par Simon le 22/12). Deux gestes ;
  plus de dialogue ni d'icône à la création. La page des duos devient une entrée du menu.
- **B. Garder la page des duos, avec « Explorer “couche” » en tête.** Changement plus petit, mais la page lit tout le
  projet avant d'afficher quoi que ce soit, et le vocabulaire des formes reste devant.
- Écartée : un assistant en plusieurs pages (couche, intention, widget) — plus de gestes que le chemin d'aujourd'hui
  pour le cas courant.

## Le menu de « + »

Les deux boutons « + » (celui de la rangée d'onglets, `pushButton_duo_create`, et celui du rail,
`pushButton_module_create`) ouvrent le même menu, sous le bouton. Ils gardent leurs états grisés d'aujourd'hui (projet
en lecture seule, 100 panneaux, filtrage en cours).

```
+ ▾  Explorer « Aménités »
     Filtrer « Aménités » par  ▸  nom
                                  type
                                  surface
                                  …
     Chiffres de « Aménités »
     ─────────────────────────
     Panneaux proposés pour le projet…
     Panneau vide…
     Le demander à l'agent
```

La couche est la couche courante du dock (`orchestrator.current_layer`, celle d'EXPLORING). Sans couche vecteur
courante, les trois premières entrées sont grisées, avec l'infobulle « Choisis une couche vecteur dans QGIS ». Une
couche d'un service web (WFS…) : les trois entrées sont grisées aussi, avec la phrase que les panneaux disent déjà
(`rows.WEB_SERVICE_SOURCE`), parce que `create_row` refuse tout widget sur une telle couche (règle partagée avec
l'agent, gardée). *Mon choix.*

### Explorer « couche »

- **Ce qu'il crée** : un panneau en haut (`place="top"`), FILTERING dessous quand FILTERING est allumé (comme le
  dialogue d'aujourd'hui avec « Groupes · EXPLORING »), avec un seul widget « Choisir » (`pick`) :
  - `key` : la clé de la couche (comme `ready_duos._pick` sans clé donnée) ;
  - `field` : le champ qu'EXPLORING affiche pour la couche (`single_selection_expression` de ses réglages) quand c'est
    un champ ; sinon le champ de libellé du profil de la couche (`profile` / `ready_duos._Layer.label`) ; sinon le
    premier champ texte ; sinon la clé ;
  - mode « Une ».
- Il prend le rôle Explorer (`roles.role` : un widget qui choisit) et donc la marge de boutons d'EXPLORING. **Exigence
  de Simon** (22/12) : le « Choisir » d'un tel panneau a les boutons d'EXPLORING à côté de lui (identifier, zoomer,
  sélectionner, suivre…, ceux de `ui/widgets/action_margin.py`), et ils agissent sur ce qu'il choisit. Le banc de la
  PR 1 le vérifie : marge présente, Zoomer va aux entités choisies, Sélectionner les sélectionne.
- Il s'ouvre hors session, utilisable aussitôt ; le crayon reste là pour l'arranger.
- **Titre** : le nom de la couche, tronqué à `MAX_TITLE` (24).
- **La couche a déjà son panneau d'exploration** (décidé le 22/12, sur la recommandation) : rien n'est créé, ce
  panneau s'ouvre (`open_section`) et la ligne d'état dit « “Aménités” est déjà là ». Est « son panneau
  d'exploration » le premier panneau, dans l'ordre de la rangée, qui porte un widget « Choisir » (`pick`) sur cette
  couche, la couche retrouvée par `layer_of` (une couche retirée puis rajoutée retrouve le sien, cf. C13). Pas le
  rôle : un graphique compte comme un widget qui choisit (`roles.CHOOSING`), et un panneau de chiffres, ou un panneau
  d'une seule plage, passerait pour lui. *Mon choix.*

### Ajouter « Choisir » de « couche » à « panneau ouvert » (demandé par Simon le 22/12)

« possibilité d'avoir plusieurs chosiir ds le panneau sur des couches différentes ». Un panneau porte déjà des widgets
de plusieurs couches (chaque widget a la sienne) ; ce qui manquait est le chemin court.

- L'entrée vient sous « Explorer », quand un panneau personnalisé est ouvert dans le dock (le dernier dont la
  section a été ouverte) et qu'il n'a pas de « Choisir » sur la couche active : « Ajouter “Choisir” de “Aménités” à
  “Zones” ».
- Elle ajoute à ce panneau, sous ses widgets, le « Choisir » qu'« Explorer » aurait créé (même champ, même clé, mode
  « Une »), hors session. Ce panneau devient alors le panneau d'exploration de la couche pour « Explorer » et
  « Filtrer par » (la règle du premier panneau qui porte un « Choisir » sur elle).
- Deux couches liées par une relation : la seconde liste suit le premier choix, comme dans une carte de listes
  (rien de nouveau à coder).

### Une grosse couche (décidé par Simon le 22/12 : « C »)

Au-delà de `ready_duos.MOST_PICKED` (20 000 entités), ou quand le fournisseur ne connaît pas le compte (PostgreSQL en
`estimatedmetadata`, comme le projet wyre), la liste « Choisir » ne se remplit pas aujourd'hui : le panneau dit
« This layer has too many features to list them. ». « Explorer » doit servir sur ces couches.

- En mode « Une », la liste cherche dans la couche comme celle d'EXPLORING : on tape, QGIS cherche les entités dont le
  champ affiché contient le texte, et la liste montre les premières trouvées, ◀ ▶ allant de l'une à l'autre. La
  référence est `QgsFeaturePickerWidget`, qu'EXPLORING emploie : le réutiliser dans `PickControl` pour ces couches est
  le premier essai (le constructeur juge s'il tient dans une carte de panneau ; sinon une recherche à la manière du
  sien, dans une tâche).
- Ce qui est choisi reste une clé (`chosen`), comme pour une petite couche : rien ne change dans le format.
- Ce que les autres choix du panneau laissent n'est pas lu pour une telle couche (pas de compte en mémoire) : la
  recherche porte sur la couche telle qu'elle est filtrée.
- « Plusieurs » sur une grosse couche dit toujours qu'il y a trop d'entités à lister ; « Expression » marche. *Mon
  choix : la recherche ne vient qu'en « Une », comme dans EXPLORING où la liste cochée a aussi sa limite.*
- Cette recherche est une PR à part, avant celles du menu (PR 0 ci-dessous).
- **Fait (PR 0, 22/12).** Écarts trouvés au banc : le panneau lit jusqu'à 500 000 entités en mémoire, la liste
  était donc remplie au-delà de 20 000 mais coupée à 20 000 : la recherche vient dès que la lecture donne plus de
  20 000 entrées, et quand le compte est inconnu. Elle lit une copie de la couche sans ce que son panneau y a écrit
  (sinon, après un choix, elle ne trouverait plus que l'entité choisie). ◀ ▶ sont ceux de la liste et vont au nom
  suivant dans toute la couche : ceux de QGIS s'arrêtent aux 1 000 premières entités chargées puis effacent le choix.
  L'entrée vide dit « Tout » en gris, pas « NULL ».

### Filtrer « couche » par ▸ champ

- Le sous-menu liste les champs lisibles de la couche (ceux que le formulaire du widget propose), dans leur ordre,
  avec leur alias ; au-delà de 30, les 30 premiers puis « Autres champs… » qui ouvre le formulaire du widget.
- **Ce qu'il crée** : le widget que le catalogue donne pour le champ (`catalogue.for_field` : des valeurs à cocher
  pour un texte de peu de valeurs, une plage pour un nombre, une période pour une date, « Choisir » sinon).
- **Où** : dans le panneau d'exploration de la couche s'il existe, à la suite de ses widgets ; sinon « Explorer »
  le crée d'abord (avec son « Choisir »), et le widget du champ s'ajoute dessous. Raison : un panneau par couche
  plutôt qu'un panneau par champ, ce qui évite la multiplication et les jumeaux, et « Explorer » le retrouve ensuite.
  *Mon choix.*
- Un champ qui a déjà son widget dans ce panneau : rien n'est ajouté, le widget est montré (la règle « un widget par
  champ » de `adapters/modules/rows.py` le refuserait de toute façon).

### Chiffres de « couche »

- **Ce qu'il crée** : un panneau « Lire » en bas (`place="bottom"`), titré « Aménités · chiffres », avec le nombre
  d'entités (`ready_duos._count`) et le graphique que la page des duos choisit déjà (`ready_duos._chart` : les barres
  de la meilleure catégorie, sinon l'histogramme du meilleur nombre).
- La couche a déjà un tel panneau : il s'ouvre, rien n'est créé. Est « son panneau de chiffres » un panneau en bas
  (`place="bottom"`) sans « Choisir », qui porte un nombre d'entités (`stat`, `aggregate="count"`) sur la couche.
- Son rôle : le graphique est cliquable (les graphiques choisissent, `roles.CHOOSING`) ; le code le compte donc comme
  un panneau qui explore, avec la marge de boutons d'EXPLORING, puisqu'il est seul en bas. C'est la règle des rôles
  du lot 2, gardée telle quelle ; le mot « Lire » ci-dessus dit son intention, pas son rôle calculé. *Mon choix.*

### Panneaux proposés pour le projet…

La page d'aujourd'hui, renommée « Ajouter des panneaux » (son titre et son entrée). Deux changements (C5) :

- le bouton dit combien de panneaux il crée : « Ajouter 6 panneaux » ;
- après l'ajout, une ligne d'état « 6 panneaux ajoutés · Annuler » ; Annuler supprime ces panneaux, les relations
  et les réglages de FILTERING que l'ajout a écrits, tant que rien d'autre n'a changé depuis.

### Panneau vide…

Le dialogue d'aujourd'hui (`ModuleEditor`), pour partir de zéro ou copier un panneau, **sans le choix d'icône**. Son
bouton « Monter un duo à la main » disparaît de la page des duos : l'entrée du menu le remplace.

### Le demander à l'agent

Inchangé (le bouton de la page des duos, devenu une entrée du menu).

## Autour

- **Titres uniques** : un titre pris reçoit « 2 », « 3 »… (« Aménités 2 »), pour toutes les créations du menu, et
  « Dupliquer » propose « X (copie) » (C2).
- **Renommer** : double-clic sur l'onglet d'un panneau (la rangée et le rail), en plus de « Renommer… » du clic droit.
- **Icône** : une entrée « Icône ▸ » au clic droit d'un onglet, hors session aussi (C7), la grille d'icônes
  d'aujourd'hui en sous-menu.
- **Annuler** : une création du menu se reprend en supprimant le panneau, comme aujourd'hui ; seule la page des duos
  gagne sa ligne Annuler, parce qu'elle crée plusieurs panneaux et des relations d'un coup.

## Chaînes

Nouvelles, à mettre dans les 34 catalogues (pipeline i18n) : « Explore “{}” », « Filter “{}” by », « Figures of “{}” »,
« {} · figures », « Panels proposed for the project… », « Empty panel… », « Ask the agent » (si elle n'existe pas
déjà dans ce contexte), « Choose a vector layer in QGIS », « “{}” is already there », « Add {} panels », « {} panels
added », « Undo », « Icon », « Other fields… ». Réutiliser une chaîne existante dès qu'elle dit la même chose.

## Découpage

0. **La recherche dans une grosse couche** (mode « Une » de « Choisir »). Banc QGIS sur une couche de plus de 20 000
   entités (GeoPackage) et sur PostgreSQL en `estimatedmetadata` (banc PostGIS de Docker).
1. **Le menu et « Explorer »** : le menu sur les deux « + », « Explorer », la règle du panneau existant, les titres
   uniques, l'état sans couche. Tests unitaires du choix du champ et de la règle ; banc QGIS (un projet à deux
   couches : Explorer crée, Explorer rouvre, couche changée).
   **Fait (PR 1, 22/12).** Écarts trouvés au banc : la ligne d'état est récrite deux fois par seconde, le
   « déjà là » y reste quatre secondes (`ModulesController.tell`) ; le panneau à la place d'EXPLORING n'est pas le
   panneau actif (la barre sert FILTERING) mais compte pour « Ajouter “Choisir” » ; quand la page des panneaux
   proposés est ouverte, « + » la ferme, comme avant ; la clé d'un GeoPackage est son `fid`.
2. **« Filtrer par » et « Chiffres »**, avec leurs bancs.
   **Fait (PR 2, 22/12).** Le profil de la seule couche active est lu au clic (`read_project(only=…)`, sous
   budget) ; un champ dont les valeurs ne sont pas lues devient « Choisir » par la clé. La liste des champs est celle
   de la couche (le formulaire n'en écarte aucun), par alias.
3. **La page des duos** : nom, nombre sur le bouton, ligne Annuler (C5) ; « Panneau vide… » sans icône.
   **Fait (PR 3, 22/12).** Le nombre du bouton est lu dans les duos seuls (`ready_duos.panel_count`), sans relire
   les couches ; la ligne dit le vrai nombre (un duo que ses couches ne font pas en est retiré). Annuler suit la
   ligne de `offer_undo` : « Panel added » / « N panels added » au-dessus du premier panneau ; il refuse dès qu'un
   panneau fait n'est plus tel que sauvé, laisse une relation ou une option de FILTERING changée depuis par
   l'utilisateur, et attend pendant un filtrage ou une session (`Later`). Une option de FILTERING revient avec sa case
   (`has_…`), ou pas du tout. Ce que la couche avait repris d'un autre panneau (`ChoiceFollower`) lui est rendu.
   « Panneau vide… » : la grille d'icônes reste un enfant caché du dialogue (la copie garde l'icône de son panneau),
   un panneau neuf prend l'icône de son sujet (`ModulesController.create(subject_icon=True)`).
4. **Autour** : double-clic pour renommer, « Icône ▸ » au clic droit, « X (copie) ».
   **Fait (PR 4, 22/12).** Le double-clic ouvre le petit formulaire de « Rename… » existant (pas d'édition dans
   l'onglet), sur les puces des rails, de la rangée d'onglets (les deux rangées en moitiés séparées) et du rail d'un
   panneau QGIS ; il renomme l'onglet du premier appui (le premier clic déplace les onglets) et rouvre un onglet ouvert
   que ce clic a replié. Sur une section qui n'est pas un panneau perso, il reste deux clics. « Icon ▸ » vient après
   « Role ▸ » et « Placement ▸ », hors de la session du panneau (la barre a la sienne) ; la grille est celle de la
   barre (`ModulesController.fill_icon`, partagée). Pas de « Rename… » ajouté au clic droit hors session : le
   double-clic le donne (à confirmer par Simon). « X (copy) » : `creation.copy_title`, le nombre après « (copy) ».

Chaque PR : tests unitaires, banc QGIS LTR et QGIS 4, archive validée, fusion sur le dépôt privé.

## Laissé au constructeur

- Le widget Qt du menu (QMenu sous le bouton) et la place exacte de l'infobulle de l'état grisé.
- La lecture du profil de la couche pour « Chiffres » : synchrone pour une couche, comme la page des duos aujourd'hui,
  ou dans une tâche si elle dépasse une seconde sur une couche PostgreSQL distante (C15).
- Les noms des fonctions et l'endroit du code (`ui/controllers/ready_duos.py` ou un contrôleur nouveau).
