# Widget « Choisir » (Une · Plusieurs) — conception (lot 5)

Lot 5 de la proposition du 21/12 (`2026-12-21-panneaux-roles-tableau-de-bord-widgets-design.md`, § 5 et décision 5),
axe C et défaut M7 du rapport d'audit (`docs/audits/2026-12-21-panneaux-onglets-duos-ergonomie.md`). Option retenue
par Simon le 22/12 : « `pick` gagne `mode`, plusieurs choix rangés à part, une 5.1 voit une liste sans choix ».

## Pourquoi

Dans un panneau, passer d'une entité (ou d'une valeur) à plusieurs demandait une session de crayon et « Changer en »,
qui perdait le choix en cours (M7). EXPLORING le fait d'un clic, par ses segments « Une · Plusieurs ». Le widget
« Choix dans une liste » (`pick`) gagne ces segments, et le choix survit à la bascule.

## Ce qui existe

- `pick` choisit par sa clé (`key`) : l'identifiant d'une entité, ou le champ lui-même pour choisir une valeur. Son
  choix est `chosen`, une liste d'un élément au plus (`choosers._choice`), et `name`, le nom affiché du choix.
- Sa condition est déjà `key IN (…)` (`map_choice.condition_map_choice`) ; le calcul en mémoire des effectifs
  (`facet_rows.test_of`) lit déjà `chosen` comme un ensemble. Seule la lecture limite à un élément.
- Une 5.1 qui relit un `pick` repart de la ligne de base et ne garde que les clés qu'elle connaît, et un seul élément
  de `chosen`. Elle garde telle quelle une ligne d'un type qu'elle ne connaît pas.
- « Valeurs » (`values`) coche plusieurs valeurs d'un champ, au plus 50, avec leurs effectifs ; il code aussi les
  classes d'un raster ou d'un nuage (`coding`). Il ne peut pas choisir des entités par leur clé.
- Les graphiques cliquables écrivent leur choix sur la ligne du graphique (`picked`, `applied_pick`), jamais sur un
  `pick` : aucun croisement à régler.

## Approches pesées

1. `pick` gagne `mode`, et `chosen` garde tous les choix. Le plus simple ; une 5.1 filtre alors sans rien dire sur le
   seul premier choix : un filtre plus étroit que celui enregistré, invisible.
2. **Retenue.** `pick` gagne `mode`, et en mode « Plusieurs » les choix sont **enregistrés** sous une clé nouvelle,
   `several`, avec `chosen` vide. Une 5.1 montre la liste sur « Tout », sans rien de choisi, et ne filtre pas par
   elle : faux, mais visible. Elle efface `mode` et `several` en réenregistrant.
3. Aucun format nouveau : « Plusieurs » change la ligne en `values`. Compatible partout, mais limité aux champs de
   50 valeurs au plus, et impossible sur des entités.

## Format

- `mode` : absent pour « Une » (tous les `pick` existants ; `"single_selection"` reçu n'est pas écrit),
  `"multiple_selection"` pour « Plusieurs », `"custom_selection"` pour « Expression » (voir plus bas). Les mêmes mots que le `mode` du filtre spatial et les segments d'EXPLORING.
- En mémoire, `chosen` porte tous les choix, quel que soit le mode : le moteur (condition, effectifs, critères,
  remise à zéro) n'a qu'une lecture. `name` est le nom du premier choix, dans les deux modes.
- À l'écriture dans le projet (`model.dumps`, et l'ajout d'un panneau à une liste d'une version plus récente dans
  `adapters/modules/store.py`), un `pick` en mode « Plusieurs » ou « Expression » s'écrit `chosen: []`, `several: […]`. À la lecture
  (`choosers.clean_pick`), `several` revient dans `chosen`. Un seul couple de fonctions fait le passage
  (`choosers.stored_pick`, `choosers.clean_pick`) ; l'aller-retour est l'identité, ce que l'écriture contrôle déjà
  (`_read(project)[0] == wanted`).
- `several` est borné comme un choix sur la carte (2 000 clés, valeurs simples). Au-delà, rien n'est coupé : la liste
  ne choisit rien (« Tout »), et dans le widget la case de trop n'est pas prise. Coupée, la liste filtrerait d'autres
  entités que celles cochées.
- `VERSION` ne bouge pas : une version plus ancienne relit le panneau.

## Comportement

- **Bascule.** « Une » → « Plusieurs » : le choix reste coché. « Plusieurs » → « Une » : le premier coché reste, avec
  son nom ; rien de coché reste rien. La bascule est un choix, pas une définition : elle passe par Annuler comme un
  choix (`model.with_choices` rend `mode` avec `chosen`), le widget n'est pas reconstruit (`take_row`), et deux
  `pick` du même champ qui ne diffèrent que par le mode sont le même widget (jumeaux). Une bascule qui ne change pas le
  filtre (« Une » → « Plusieurs », ou un seul coché) ne demande pas de passe.
- **Rien de coché en « Plusieurs »** veut dire « Tout », comme en « Une » : pas de condition. C'est la règle du `pick`
  et d'EXPLORING, et non celle de « Valeurs », où rien de coché ne garde rien.
- **Dans une carte de listes** (`choosers.under`) : les listes du dessous lisent tous les choix de celle du dessus ;
  un changement du dessus vide leur choix, comme aujourd'hui.
- **Des cases cochées pas encore envoyées** (le délai des widgets, 400 ms) restent quand une autre ligne du panneau
  change entre-temps, et partent.
- **Critère affiché** (bande, historique) : « Port » en « Une » ; en « Plusieurs », le premier nom et le compte des
  autres, « Port +2 ».
- **« Changer en »** (M7) : une liste à cocher (`values`) qui devient un `pick` garde ses cases cochées, en mode
  « Plusieurs » quand il y en a plusieurs (et aucune quand tout était coché, ou quand « sans valeur » l'était : une
  liste ne choisit pas NULL, elle garde tout plutôt qu'une part) ; un `pick` qui devient une liste à cocher garde son
  choix coché, et tout est coché sans choix ou quand aucun de ses choix n'est parmi les valeurs relues (aucune case
  ne garderait aucune entité).
- **Agent** : `create_widget` accepte `mode` dans les options d'un `pick` ; le résumé d'un panneau donne le mode et
  les choix (leur nombre quand les valeurs ne sont pas partagées).

## Le widget

Demandé par Simon le 22/12 sur une capture du dock : **le même widget que la carte « Choisir » d'EXPLORING**, en
trois lignes.

1. Les segments « Une · Plusieurs · Expression » sur toute la largeur, mêmes mots qu'EXPLORING (contexte
   `DockChrome`).
2. Selon le mode :
   - « Une » : la liste entre ses flèches, ◀ à gauche et ▶ à droite, les icônes de QGIS que porte la liste
     d'EXPLORING (`mActionArrowLeft`, `mActionArrowRight`) ;
   - « Plusieurs » : le champ à cases d'EXPLORING (`CheckField`), avec la recherche à partir de sept, qui dit
     « Tout (N) » sans rien de coché et « Port, Bar +2 » sinon. Son bouton « Tout » décoche tout (rien de coché
     garde tout) ; « Aucun », qui dirait la même chose, est masqué ;
   - « Expression » : le champ d'expression de QGIS (`QgsFieldExpressionWidget`), comme le groupe « Expression »
     d'EXPLORING et le filtre spatial. L'expression est rangée après la pause des widgets, si QGIS sait la lire (rien
     n'est envoyé pendant qu'elle se tape) et si elle tient en 1 000 caractères ; sinon celle d'avant filtre, et
     l'infobulle dit pourquoi. Changer de mode n'envoie qu'un changement ; revenir à « Expression » reprend celle
     que le champ garde, comme EXPLORING.
3. « Affiché par » et le champ qui nomme les entités de la liste (`field`), en « Une » et en « Plusieurs ». Sur une
   liste d'entités (sa clé est celle de la couche), un autre champ choisi change les noms de la liste, comme dans
   EXPLORING : rien de ce qui filtre ne change, le choix, tenu par la clé, reste (son nom part, la liste donne le
   nouveau). Il est pris à la fin de la saisie, pas à chaque touche. Seul un champ est pris : une expression tapée là
   est refusée (le champ revient). Sur une liste de valeurs (sa clé est son champ), le champ est ce qui filtre : il
   est grisé et se change dans le formulaire du widget, avec ses contrôles (un widget par champ, session d'édition).

Les effectifs ne sont pas affichés dans ce lot. Dans une carte de listes nommées, chaque liste porte son nom à gauche :
la carte garde une ligne par liste, sans segments ni « Affiché par » (une liste en « Plusieurs » ou en « Expression »
y garde ses segments, pour revenir à « Une »).

## Expression

- `mode: "custom_selection"`, `expression` : le texte, au plus 1 000 caractères (`spatial.MAX_EXPRESSION`). La
  condition est l'expression ; vide, aucune condition. Un champ seul, ou une fonction d'affichage, ne filtre pas :
  la règle d'EXPLORING (`spatial.is_display_expression`, `choosers.filters_by_expression`) ; l'infobulle le dit avec
  la phrase du filtre spatial.
- L'expression est du QGIS ; le filtre d'une couche est dans la langue de son fournisseur. La passe l'écrit dans
  cette langue (`adapters/modules/pick_expression.py`) : traduite quand chaque partie l'est
  (`native_filter_translation.subset_for_layer`, avec les clés que QGIS garde pour le reste sur SQLite et
  PostgreSQL) ; sinon QGIS lit les entités qu'elle garde, avec les variables de la couche, et le filtre garde leurs
  clés. Une couche mémoire lit l'expression telle quelle. Elle ne garde rien, la couche n'a pas de clé, ou trop
  d'entités : la passe le dit, avec les phrases déjà traduites, et ne filtre pas.
- Les choix de « Une » et « Plusieurs » restent dans la ligne (`chosen`, écrit sous `several`) : revenir à
  « Plusieurs » les retrouve, à « Une » le premier.
- Le mode et l'expression sont des choix (Annuler, jumeaux, `take_row`) ; « Tout réinitialiser » vide l'expression.
- Le compte en mémoire des autres widgets (`facet_rows`) ne sait pas lire une expression : il ne la suit pas
  (`told` faux) jusqu'à Filtrer. Un autre panneau ne la retire pas de ce qu'il lit : il compte avec elle.
- L'agent ne reçoit pas l'expression quand les valeurs ne sont pas partagées (comme le filtre spatial). Il ne peut
  créer qu'une liste `custom_selection` avec une expression qui filtre, et une expression qu'avec ce mode.
- Une 5.1 lit `chosen: []` : la liste sur « Tout », sans filtre par elle, comme pour « Plusieurs ».
- L'agent passe `options.mode` `custom_selection` et `options.expression`.

## Catalogue

« Choisir » devient l'entrée unique de `pick` et de `values` (11 entrées → 10) :

- sur une couche d'entités, l'entrée crée un `pick`, et le mode se choisit dans le widget ;
- sur un raster ou un nuage, elle crée un `values` (des classes, toujours à cocher), comme aujourd'hui ;
- un `values` existant sur une couche d'entités reste un `values` et garde son formulaire : rien n'est converti, et
  « Changer en » le fait sans perdre le choix.

## Découpage

1. **Cœur** : format, lecture par une 5.1, condition, critère, Annuler, jumeaux, « Changer en », agent. Tests
   unitaires seulement.
2. **Widget** : segments et liste à cases dans `PickControl`, banc QGIS (`check_panel_workflow` ou un banc nouveau),
   chaînes dans les 34 catalogues si de nouvelles sont nécessaires.
3. **Catalogue** : une entrée « Choisir », banc de l'éditeur.

## Hors de ce lot

Les effectifs dans la liste à cases ; la conversion des `values` existants. Une expression ne mène pas les couches
liées ni les listes en dessous d'elle dans une carte (seuls les choix d'« Une » et « Plusieurs » le font). « Choisir sur la carte » n'est pas touché :
il écrit dans le filtre spatial du duo ou dans un choix caché du panneau (`map_choice`), jamais dans un `pick`.
