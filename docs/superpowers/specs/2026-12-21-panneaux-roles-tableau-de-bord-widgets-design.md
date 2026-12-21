# Panneaux : rôles, tableau de bord en grille, catalogue des widgets — proposition

Date : 2026-12-21 · Statut : **décisions prises par Simon le 21/12 (§ 7), rien n’est codé** · Taille : projet (six lots, un plan par lot) · Suite de
l’audit du même jour (`docs/audits/2026-12-21-panneaux-onglets-duos-ergonomie.md`, axes A, B, C) et des demandes de
Simon pendant le lot 1.

## Ce que Simon a demandé (21/12, dans l’ordre, orthographe rétablie)

1. « eviter repetitions features, simplification options et interface si besoin »
2. « gestion intelligente des panneaux custom, détection de filtres spatiaux programmés → donc pas de filtering en bas »
3. « par défaut panneaux haut avec boutons exploring »
4. « éviter doublons sur duos panneaux »
5. « faciliter création panels : si un panel porte des filtres relation spatiale alors panel duo si existant doit
   porter les icônes pushbuttons de exploring »
6. Tableau de bord : « boutons action en bas en doublon avec en haut », « redimensionnement et affichage grille,
   resize éléments et déplacement », « pas de notion haut et bas dans le dashboard », « édition widgets panels depuis
   tableau de bord et relations »
7. « promotion panel en mode exploring ou filtering, choix layout facile »
8. « analyser widgets proposés, fusionner ceux qui peuvent, simplifier si besoin » ; « pour widget relation spatiale, on
   peut avoir même widget que dans exploring », « simple / multi »

Le point « boutons d’action en double » est le défaut F2 de l’audit : il est corrigé dans le lot 1, pas ici.

## L’idée en une phrase

Un panneau n’a plus une **place** (haut, bas) que l’utilisateur règle par cinq gestes ; il a un **rôle**, déduit de
ses widgets, que l’utilisateur peut changer d’un clic. La place dans le dock, la marge de boutons, la présence de
FILTERING et l’allure dans le tableau de bord découlent du rôle.

## 1. Trois rôles au lieu de « haut / bas »

| Rôle | Ce que fait le panneau | Déduit quand il contient | Dans le dock |
|---|---|---|---|
| **Explorer** | Il choisit des entités. | Un widget qui choisit (Choisir, Plage, Graphique cliquable…) et aucun filtre spatial à cibles. | À la place d’EXPLORING, avec **la marge de boutons d’EXPLORING** (zoom, identifier, suivre…). FILTERING dessous, ou son panneau « Filtrer » s’il est en duo. |
| **Filtrer** | Il applique un filtre programmé à d’autres couches. | Un « Filtre spatial » dont des couches cibles sont cochées. | À la place de FILTERING. **FILTERING n’est pas affiché** sous lui ni à côté : il ferait doublon. |
| **Lire** | Il ne fait qu’afficher. | Seulement des chiffres, graphiques non cliqués, résultats. | Où il est rangé ; ni marge ni FILTERING imposés. |

Règles qui en découlent, et qui répondent aux demandes 2, 3 et 5 :

- **Un panneau qui choisit *et* porte un filtre spatial à cibles** s’ouvre seul sur toute la hauteur, avec la marge de
  boutons. Pas de FILTERING dessous.
- **Un duo** réunit un « Explorer » et un « Filtrer » : la moitié « Explorer » porte la marge de boutons, la moitié
  « Filtrer » tient lieu de FILTERING. La marge n’est jamais en double dans un duo.
- **Un panneau « Explorer » seul** s’ouvre au-dessus de FILTERING, comme le fait aujourd’hui « Ouvrir avec FILTERING ».
- La marge reprend l’ordre, les icônes et le bouton ⋯ d’EXPLORING (axe B du rapport).

**Promotion (demande 7).** Le menu d’un panneau gagne une seule entrée, « Rôle ▸ Explorer · Filtrer · Lire », cochée
sur le rôle déduit. Elle remplace « Déplacer en haut / en bas », « Ouvrir avec FILTERING » / « Placer au-dessus de
FILTERING » et la moitié de « S’ouvre avec ▸ ». Un rôle impossible est grisé avec sa raison (« Filtrer : ajoutez un
filtre spatial et cochez ses couches »).

**Format.** Rien ne change dans le projet au début : le rôle se calcule à partir de `rows`, `place` et `duo` ; la
promotion écrit `place` et `duo` comme le font aujourd’hui `above_filtering` et `set_mate`. Un projet de la 5.1 se
relit tel quel.

## 2. Choisir la disposition en un geste (demande 7)

La page « + » propose déjà quatre formes par boutons radio (au-dessus de FILTERING, duo, deux panneaux séparés, un seul
panneau). Proposition : les mêmes formes en **quatre vignettes dessinées**, au même endroit dans la page « + » *et*
dans le menu du panneau (« Disposition ▸ »), pour en changer après coup :

| Vignette | Ce que ça donne |
|---|---|
| Seul | Le panneau sur toute la hauteur. |
| Sur FILTERING | Le panneau en haut avec sa marge, FILTERING dessous. |
| Duo | « Explorer » en haut, « Filtrer » en bas. |
| Tableau de bord | Le panneau part dans la fenêtre des panneaux. |

La vignette conseillée pour le rôle déduit est présélectionnée ; les autres restent disponibles.

## 3. Pas de doublons (demandes 1 et 4)

Ce que je comprends par « doublons », et la règle proposée pour chacun. Simon a vu le premier, le troisième, le
quatrième et le cinquième (21/12) ; le deuxième est le défaut F2, corrigé par le lot 1 de l’audit.

| Doublon | Règle |
|---|---|
| FILTERING sous un panneau qui filtre déjà par relation spatiale | Réglé par les rôles (§ 1). |
| La marge de boutons dans les deux moitiés d’un duo, ou la barre d’actions en haut et en bas de la fenêtre | Une marge par duo, sur la moitié « Explorer » ; une barre d’actions par fenêtre (F2, lot 1). |
| Deux panneaux du même titre, ou deux duos sur la même couche | La note « Deux panneaux … Les fusionner ? » existe ; « + » ne propose déjà plus un duo présent. À étendre : « + » ne propose pas non plus un duo dont la couche a déjà un panneau « Explorer ». |
| Le même widget (même couche, même champ) dans les deux moitiés d’un duo | À l’ajout : « Déjà dans “Réseau” : le déplacer ici ? » plutôt qu’un second exemplaire. |
| Le sélecteur d’entités présent deux fois (un « Choix dans une liste » et le sélecteur du « Filtre spatial ») | Réglé par le catalogue (§ 5) : le filtre spatial lit le choix du widget « Choisir » du panneau. |

## 4. Le tableau de bord devient une grille (demande 6)

Aujourd’hui la fenêtre a deux dispositions, « colonnes » et « zones ». En zones, chaque duo est un bloc avec ses deux
moitiés intitulées « Haut · ce que vous choisissez » et « Bas · ce qui filtre » ; un widget ne bouge qu’à l’intérieur
de sa zone, dans sa moitié.

Proposition :

- **Une grille, à côté des colonnes** (décision du 21/12 : les deux dispositions restent, la bascule du bandeau
  aussi ; la grille prend la place des « zones »). Chaque widget est une tuile. Les tuiles d’un panneau sont dans un groupe à
  son nom, repliable. Un duo est un groupe à deux sous-titres, les **noms des panneaux**, sans « Haut » ni « Bas ».
- **Déplacer** : on tire une tuile par son titre, n’importe où dans son groupe (aujourd’hui : seulement parmi les
  widgets de sa zone, dans sa moitié) ; la lâcher dans un autre groupe la donne à ce panneau (même règle que dans une
  session du dock). On tire un groupe par son titre (existe).
- **Redimensionner** : les bords d’une tuile règlent sa largeur en colonnes et sa hauteur par crans, le bord d’un
  groupe sa largeur. Tout cela existe déjà en zones (souris et Alt+Maj+flèches) : la grille le garde tel quel.
- **Mémoire** : avec le projet, comme l’ordre et les largeurs d’aujourd’hui.
- **Une seule barre d’actions**, celle du bandeau.
- La disposition « colonnes » reste telle qu’elle est.

**Éditer depuis le tableau de bord.** Un bouton « Modifier » dans le bandeau met *toute* la fenêtre en édition (au lieu
d’une session par panneau, qui repasse aujourd’hui la fenêtre en colonnes) :

- chaque tuile montre sa poignée et un menu ⋯ : Modifier, Changer en ▸, Déplacer vers ▸, Retirer ;
- « + Widget » au bout de chaque groupe, « + Panneau » au bout de la grille ;
- le formulaire d’un widget s’ouvre dans **un tiroir à droite**, pas dans la tuile : la grille ne saute pas, et le
  widget se met à jour pendant qu’on règle (l’application automatique existe déjà, 400 ms après la saisie) ;
- Échap ou « Terminé » ferme ; Annuler dans une ligne en pied, comme pour les fusions.

**Éditer depuis Relations.** La vue Relations dessine et explique ; elle ne modifie qu’un lien deviné. Proposition :

- cliquer **un widget** ouvre le même tiroir (son formulaire) ;
- cliquer **le fil** d’un widget vers une couche propose de changer la couche ou le champ lu ;
- cliquer **un lien entre deux couches** montre sa clé (relation du projet) ou sa relation spatiale (prédicat,
  distance), modifiable sur place pour un filtre spatial ;
- tirer d’un panneau vers une couche ajoute un widget « Choisir » ou une cible de filtre spatial, selon le rôle.

## 5. Catalogue des widgets : de 14 entrées à 8 (demande 8)

Relevé : l’éditeur propose 14 types dans une liste à plat, sans catégories. Plusieurs font la même chose à une option
près. Le code en traite déjà certains comme une famille (`record` et `results` partagent leur choix ; `cross` est
converti en `spatial`).

| Aujourd’hui | Proposé | Ce qui change pour l’utilisateur | Format |
|---|---|---|---|
| « Choix dans une liste » (`pick`), « Valeurs » (`values`) | **Choisir**, avec les segments « Une · Plusieurs » dans le widget, comme le groupe d’EXPLORING | Passer d’une à plusieurs sans session, le choix conservé (axe C du rapport) | `pick` gagne un `mode` ; **à concevoir** |
| « Filtre spatial » (`spatial`) | **Relation spatiale** : cibles, prédicats, distance. Son sélecteur d’entités est *le même contrôle* que « Choisir » (Une · Plusieurs · Expression). S’il y a déjà un « Choisir » sur la couche dans le panneau, il lit ce choix et n’affiche pas de second sélecteur | Un seul sélecteur à l’écran ; le même qu’EXPLORING | Inchangé (`mode` existe déjà) |
| « Plage numérique » (`range`), « Période » (`period`) | **Plage** : curseurs pour un nombre, dates et raccourcis pour une date, selon le champ | Une entrée au lieu de deux | Inchangé : fusion à l’affichage |
| « Fiche » (`record`), « Résultats » (`results`) | **Résultats**, avec la bascule « Liste · Fiche » | Une entrée ; basculer sans perdre l’entité choisie | Inchangé : fusion à l’affichage |
| « Statistique » (`stat`), « Statistiques » (`summary`) | **Chiffres** : un chiffre (compte, somme, part, comparaison) ou le tableau des statistiques d’un champ | Deux noms presque identiques deviennent un | Inchangé : fusion à l’affichage |
| « Graphique » (`chart`) | **Graphique** | Rien | Inchangé |
| « Valeurs de la zone », « Coupe » | Inchangés, proposés seulement pour un raster ou un nuage de points (déjà le cas) | Rien | Inchangé |
| « Objet cliqué », « Objets similaires » | Inchangés, gardés séparés (décision du 21/12) | Rien | Inchangé |

« Fusion à l’affichage » : l’éditeur ne montre qu’une entrée, le widget porte la bascule, et le projet garde les types
actuels. Une 5.1 relit donc le projet. Seul « Choisir » demande une évolution du format.

Au passage, trois points relevés pendant l’analyse :

- l’agent crée encore un filtre spatial sous l’ancien nom `cross`, converti ensuite (voulu, en attente de la PR 7 du
  filtre spatial) : à finir avec le lot 4 ;
- deux « Valeurs de la zone » du même raster, l’une en valeur et l’autre en pente, sont jugées identiques (D10) ;
- le banc `check_panel_inline_edit` attend « six types » dans le formulaire : sans doute périmé, je ne l’ai pas
  relancé.

## 6. Lots proposés

| Lot | Contenu | Dépend de |
|---|---|---|
| 1 | Marge de boutons alignée sur EXPLORING, présente sur tout panneau « Explorer » (axe B) | — |
| 2 | Rôles déduits : pas de FILTERING sous un panneau « Filtrer », marge sur la bonne moitié d’un duo | 1 |
| 3 | Menu « Rôle ▸ » et vignettes « Disposition ▸ » ; retrait des entrées qu’ils remplacent | 2 |
| 4 | Catalogue : fusions à l’affichage (Plage, Résultats, Chiffres), sélecteur partagé du filtre spatial | — |
| 5 | Widget « Choisir » Une · Plusieurs (format) | 4, conception à part |
| 6 | Tableau de bord en grille, mode « Modifier », tiroir ; puis édition depuis Relations | 2 |

Chaque lot : test d’abord, contrôle dans un banc QGIS, fusion sur le dépôt privé dès qu’il est vérifié.

## 7. Décisions prises (Simon, 21/12/2026)

1. **Rôles** : « Explorer · Filtrer · Lire ».
2. **Entrées de menu** : « Déplacer en haut / en bas » et « Ouvrir avec FILTERING » sont retirées au profit de
   « Rôle ▸ » ; « S’ouvre avec ▸ » ne garde que le choix du partenaire.
3. **Tableau de bord** : les deux dispositions restent, colonnes et grille. La grille remplace les « zones », pas les
   colonnes.
4. **Doublons vus** : FILTERING sous un panneau qui filtre déjà par relation spatiale ; deux panneaux ou deux duos
   pour la même chose ; le même widget, ou le sélecteur d’entités, présent deux fois.
5. **Catalogue** : les quatre fusions sont acceptées. Plage, Résultats et Chiffres sans changement de format ;
   « Choisir » (Une · Plusieurs) avec l’évolution du format, après sa note de conception.
6. **Objets de l’image** : « Objet cliqué » et « Objets similaires » restent deux widgets.
7. **Ordre des lots** : 1, 2, 4, 3, 6, 5 (marge de boutons, rôles déduits, catalogue, menu « Rôle ▸ » et vignettes,
   tableau de bord en grille, widget « Choisir »).
