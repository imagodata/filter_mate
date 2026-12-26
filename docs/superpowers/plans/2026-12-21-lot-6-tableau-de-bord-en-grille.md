# Lot 6 — Tableau de bord en grille, « Modifier », tiroir, Relations : plan d'implémentation

Date : 2026-12-21 · Taille : projet (sept PR, un plan détaillé par PR au moment de la commencer) · Fait suite à la
proposition du même jour (`docs/superpowers/specs/2026-12-21-panneaux-roles-tableau-de-bord-widgets-design.md`, §4 et
§7) et à l'analyse de la fenêtre des panneaux faite le 21/12 sur `private/main` `93ad1e6d3`.

## Ce que Simon a décidé (2026-12-21 au soir)

Simon a validé le plan (« ok je valide plan ») et ajouté une demande : éditer un widget directement depuis Relations.
Les six points ci-dessous étaient proposés avec un avis ; sa validation est lue comme un accord sur chacun.

1. **Une page libre.** Les tuiles de tous les panneaux se placent n'importe où sur la page. Dans le tableau de bord,
   glisser une tuile change sa place et jamais son panneau : changer de panneau passe par « Déplacer vers ▸ », ou
   par Relations. C'est un écart voulu avec le §4 de la proposition, qui donnait la tuile au groupe où on la lâche.
2. **Déplacer et dimensionner seulement en « Modifier ».** Hors de ce mode, la page ne bouge pas.
3. **Une tuile peut être plus petite que son contenu**, qui défile alors dans la tuile.
4. **Les outils de carte dans l'en-tête du panneau** (Zoom, Choisir sur la carte, Clignoter, Suivre), pour chaque
   panneau qui choisit. Clôt la question reportée du lot 1.
5. **Relations par paliers** (voir plus bas) : palier A avec le tiroir, palier B ensuite, palier C hors lot.
6. **Pas de panneau en double** : un panneau reste dans le dock ou dans la fenêtre, pas dans les deux.
7. **Les colonnes restent** (décision 3 de la proposition) ; la grille remplace les zones.

## État de départ (`private/main` `93ad1e6d3`)

- La fenêtre est une rangée de blocs dans un `QSplitter` (`ui/layout/panels_window.py`) ; un bloc est un onglet du
  dock, un duo y est deux moitiés empilées. En zones (`ui/layout/panels_zones.py`), chaque moitié range ses widgets
  par type : chiffres, ce qui choisit, tuiles (`core/modules/panels_window.zone_of`).
- Seules les tuiles se dimensionnent (1 à 4 colonnes de leur moitié, hauteur par pas de 24 px, jamais sous le
  contenu). Seuls le graphique (hors barres) et la plage prennent la hauteur offerte (`offer_height`).
- Une session de mise en page renvoie la fenêtre en colonnes (`use_zones`) ; le formulaire d'un widget se pose dans
  sa ligne et cache son contrôle (`ModuleTab._attach_editor`).
- Les réglages d'une tuile sont rangés sous l'identifiant du widget ; un widget déplacé vers un autre panneau change
  d'identifiant (`model.moved_row`) et `pruned` jette ses réglages.
- Relations dessine et dit ; elle n'écrit qu'un lien deviné, comme relation du projet (`RelationsMap._confirm`). Elle
  reconstruit tout à chaque changement et relit le projet toutes les 1,5 s.

## La grille

**Le document.** Sous `window` de `FilterMate/ui_layout`, sans changer `VERSION` :

```json
"window": {
  "layout": "grid",
  "grid": {"columns": 12, "items": {"m1.w1": [0, 0, 3, 3], "map": [6, 0, 6, 14], "head:m1": [0, 3, 6, 2]}}
}
```

- Une tuile est `[x, y, largeur, hauteur]` en cases. Ses clés : l'identifiant d'un widget, `map` pour la carte,
  `head:<panneau>` pour l'en-tête d'un panneau (son nom, sa bande de critères, ses actions).
- Douze colonnes. Le pas horizontal est `(largeur de la page + GAP) / 12`, le pas vertical 24 px (`HEIGHT_STEP`).
  Une tuile occupe ses cases moins `GAP` à droite et en bas.
- `"layout": "zones"` se lit comme `"grid"`. `window.zones` reste dans le document tant qu'il y est, sans être mis à
  jour : une version d'avant le relit. Une version d'avant ignore `"grid"` et montre ses zones ; si elle réécrit la
  mise en page, la grille est perdue.

**Les règles** (`core/modules/window_grid.py`, sans Qt) :

- *Poser* : une tuile dimensionnée garde sa place, et celles qu'elle recouvre descendent sous elle ; une tuile
  déplacée garde ses colonnes et prend sa place parmi les autres ; puis tout remonte tant que rien ne gêne. Jamais
  deux tuiles l'une sur l'autre, jamais hors des colonnes.
- *Tuile neuve* : à la première place libre à côté de la dernière tuile de son panneau, sinon sous lui.
- *Rangement automatique* (pas de `grid`, ou « Rétablir la disposition ») : la carte en haut à droite quand elle est
  montrée ; puis, bloc après bloc, l'en-tête du panneau et ses widgets dans l'ordre des zones (chiffres, ce qui
  choisit, ce qui montre), chacun à la taille de son type, à la première place libre. Un widget neuf va après la
  dernière tuile de son panneau.
- *Reprise des zones* : l'ordre gardé donne l'ordre, une largeur en colonnes d'une moitié donne une largeur en
  cases, une hauteur en pixels des lignes de 24 px.
- *Fenêtre étroite* : six colonnes sous 1 100 px, une seule sous 700 px, dans l'ordre de lecture. Ces formes ne
  sont pas gardées ; on ne déplace ni ne dimensionne qu'à douze colonnes.
- *Identifiants* : un widget qui change de panneau garde sa tuile (l'entrée est reportée sous le nouvel
  identifiant) ; une tuile sans widget est jetée.

**Tailles par type** (cases, largeur × hauteur ; minimum entre parenthèses) : chiffre 3 × 4 (2 × 3) ; valeurs
3 × 12 (2 × 5) ; choix dans une liste 3 × 4 (2 × 3) ; plage 3 × 8 (3 × 4) ; période 3 × 4 (3 × 3) ; filtre spatial
4 × 8 (3 × 5) ; graphique 6 × 12 (3 × 6) ; statistiques 4 × 8 (3 × 4) ; fiche 4 × 12 (3 × 5) ; résultats 6 × 12
(4 × 5) ; les autres 4 × 8 (3 × 4) ; en-tête 6 × 2 (3 × 2) ; carte 6 × 16 (3 × 8). Les hauteurs sont des tiers de
la plus haute, pour que des tuiles voisines finissent sur la même ligne. À ajuster au 6c, les contrôles mesurés.

**Précisions faites en codant le 6a.**

- Une tuile lâchée sur la moitié haute d'une autre prend sa place ; sur sa moitié basse, ou sous elle, elle passe
  après. Une tuile agrandie ne bouge pas : tout ce qu'elle recouvre passe sous elle. Dans les deux cas, deux autres
  tuiles l'une au-dessus de l'autre le restent. À éprouver à la souris au 6d.
- Une tuile neuve se pose à côté de la dernière de son panneau, si elle y reste ; sinon sous son panneau, et le
  panneau suivant descend en entier. Elle ne prend la place d'aucune tuile qui commence plus haut qu'elle : ni la
  carte, ni une tuile haute posée à côté.
- Une tuile élargie jusque sur la carte fait descendre la carte : la carte est une tuile comme une autre. À éprouver
  à la souris au 6d, avec la règle du lâcher.
- Au clavier, haut et bas font passer la tuile avant celle du dessus ou après celle du dessous ; gauche et droite la
  déplacent d'une colonne sans changer sa ligne, et ce qu'elle recouvre passe sous elle.
- Une longueur qui n'est pas un nombre (vide, infinie, négative) donne quand même une page : rien ne lève.
- La page sans réglage se lit dans l'ordre : l'en-tête de chaque panneau, puis ses widgets dans l'ordre des zones.
  Une fenêtre étroite garde cet ordre.
- `grid.columns` est gardé : une page gardée pour un autre nombre de colonnes est ramenée à douze à la lecture.

## Relations : ce qui s'y édite

Relations est la seule vue qui montre le câblage. On y édite le câblage, pas la présentation ; la disposition des
nœuds reste automatique.

- **Palier A, au clic** (avec le tiroir, PR 6e) : cliquer un widget ouvre le tiroir ; menu ⋯ d'un widget (Modifier,
  Déplacer vers ▸, Retirer) et d'un panneau (Renommer, Duo avec ▸, Scinder, + Widget), sur les commandes qui existent
  (`ModulesController.rename`, `set_mate`, `split`, `create`, `edit_widget`, `move_row`) ; « + » sur un champ, avec
  le type déduit du champ ; « 12 sur 48 » sur les couches.
- **Palier B, au glisser** (PR 6g) : un widget d'un panneau à l'autre, un champ vers un panneau. Demande une vue
  mise à jour sur signal, par différence, qui ne se reconstruit plus sous un glisser.
- **Palier C, hors lot** : fils cliquables, recâblage au glisser, clés des liens. À décider après usage de A et B.
- Les relations du projet restent en lecture ; accepter et reprendre un lien deviné restent comme aujourd'hui.

## Les sept PR, dans l'ordre

Chaque PR est fusionnable seule. Les 6a et 6b ne touchent aucun fichier du lot 4. Le lot 4 modifie
`ui/widgets/record_control.py`, `ui/widgets/results_control.py`, `ui/dialogs/module_editor.py`,
`ui/widgets/module_tab.py` et `core/agent/tool_catalog.py` : la part du 6c qui touche la fiche et les résultats, et
tout le 6e, partent après sa fusion. Les `CHANGELOG` et les catalogues `.ts` / `.qm` sont les deux endroits où les
branches se croisent : fusionner `private/main` avant chaque PR.

### 6a — Les règles de la grille

- **But.** Tout ce qui est écrit sous « La grille », en fonctions pures. Aucun changement de comportement.
- **Où.** `core/modules/window_grid.py` (neuf), `tests/unit/core/modules/test_window_grid.py` (neuf).
- **Vérifier.** Tests unitaires ; propriétés tenues sur des dispositions tirées au hasard : pas de recouvrement, tout
  dans les colonnes, la tuile posée garde sa place et sa taille, poser deux fois ne change plus rien.

### 6b — La page, en lecture

- **But.** La page en grille à la place des zones : rangement automatique, en-têtes de panneau, carte en tuile, plus
  de « En haut » ni « En bas ». Rien ne se déplace encore. Sous 700 px, une colonne au lieu du retour aux colonnes
  du dock.
- **Où.** `ui/layout/panels_page.py` (neuf : la page, ses tuiles posées par géométrie) ; le prêt des contrôles et le
  bandeau sortent de `ui/layout/panels_zones.py`, dont les moitiés et les groupes disparaissent ;
  `ui/layout/panels_window.py` (la page au lieu du séparateur quand la disposition est la grille) ;
  `core/modules/panels_window.py` (`LAYOUTS`, `use_zones`) ; `core/modules/panel_layout.py` (`grid` gardé).
- **Tests.** `test_panels_zones_qt.py` et la partie « zones » de `check_panels_window.py` sont réécrits ; les règles
  de la carte, du plein écran et du bandeau gardent leurs tests.
- **Vérifier.** Bancs `check_panels_window`, `check_window_actions` sur `ltr` et `4.4.0-trixie` ; captures à
  1 600 × 900, 1 000 × 700 et 600 × 800 ; un projet enregistré en zones se rouvre avec ses réglages.

**Précisions faites en codant le 6b.**

- Le fichier de la page est `ui/layout/panels_board.py` (classe `Board`, `window.board`), pas `panels_page.py` :
  `window.page(clé)` nomme déjà la page d'un panneau venue du dock. Le bandeau est dans
  `ui/layout/panels_banner.py`, repris tel quel. `ui/layout/panels_zones.py` est supprimé.
- Le bouton de disposition « Zones » devient « Grille » ; « Colonnes » reste. Les blocs (un duo sous un titre) ne se
  voient plus qu'en colonnes.
- L'en-tête d'un panneau porte son nom, son crayon, son « ⋯ » et son retour au dock. La bande de critères d'un bloc
  va dans l'en-tête du panneau du bas d'un duo, celui qui filtre, comme elle est au-dessus de lui dans le bloc ; dans
  celui du panneau seul sinon. L'en-tête prend les lignes que demande ce qu'il contient.
- Sans réglage, une tuile a la largeur de son type et la hauteur de ce qu'elle montre (`grid.fitted_rows`,
  `Board.sizes`). Les hauteurs par type seules donnaient, aux premières captures, un chiffre coupé à mi-hauteur, une
  liste déroulante dans une tuile de douze rangées et un graphique de quatre barres dans une tuile à moitié vide.
  La règle : un chiffre est montré entier ; une liste, un choix, un résumé, des barres prennent les rangées qu'il
  leur faut, vingt au plus (`MOST_FITTED`), au-delà la tuile défile ; un camembert, un histogramme, les résultats
  gardent les rangées de leur type (plus s'il leur en faut plus) et y dessinent plus grand — les lignes des résultats
  vont et viennent à chaque filtre, et les tuiles du dessous monteraient et descendraient avec elles. Quand ce
  qu'elle montre demande une autre hauteur (une liste a d'autres lignes, une erreur se dit sous un graphique), la
  page se range à nouveau. Une hauteur réglée en zones reste celle réglée : ce qui dépasse défile (décision 3).
  Le 6c fera que chaque contrôle se serve de la place qu'on lui donne.
  Ce qu'un graphique a pris de la place offerte est retiré de sa mesure (`taken_height`) : un camembert lu avec plus
  de parts, l'histogramme d'une plage qui vient avec ses barres demandent leurs rangées. Les résultats gardent les
  rangées de leur type, quelles que soient les lignes du moment. La page cachée ne se remesure pas : elle le fait
  en se montrant.
- Le nombre de colonnes se décide sur la largeur de la page avec ou sans sa barre de défilement : une page plus
  haute en douze colonnes qu'en six aurait montré sa barre, perdu ses douze colonnes, puis sa barre, sans fin. Les
  tuiles sont posées sur la largeur qu'a la page quand sa barre se montre, qu'elle se montre ou non : sinon une
  tuile plus étroite d'une barre pouvait prendre une ligne de plus, et une page rangée à nouveau n'est pas toujours
  plus basse.
- Laissé tel quel, à revoir au 6d : une page sans réglage se range à nouveau quand une tuile change de hauteur (une
  fiche, un résumé), et une tuile plus bas peut alors changer de colonne. Une page gardée ne bouge pas ainsi.
- Les raccourcis (Ctrl+Z, Ctrl+Y, Ctrl+Maj+E) pris dans la bande d'un duo agissent sur le panneau du bas, qui la
  porte et qui filtre ; avant, sur aucun.
- Une tuile sans rien à montrer reste et dit pourquoi ; elle n'est plus repliée d'office. Repliée par l'utilisateur
  (« Replier » de son menu), elle fait deux lignes.
- La ligne « Annuler » d'une fusion de panneaux jumeaux se pose sur la page (`board.surface`) : posée sur les zones,
  qui ne s'affichaient jamais elles-mêmes, elle ne se voyait pas. Les raccourcis d'un panneau agissent aussi depuis
  son en-tête.
- À reprendre au 6d, avec la page gardée : élaguer `window.grid` sur les widgets et les en-têtes connus, comme
  `_known_adjustments` le fait pour les zones (un widget supprimé puis un autre créé reprend le même identifiant, et
  hériterait de sa tuile) ; un chiffre ne doit pas pouvoir être réglé plus bas que son nombre.
- Constats de la relecture, antérieurs à ce sous-lot et laissés tels quels : un panneau renvoyé au dock peut garder
  ses cartes séparées jusqu'à sa prochaine mise à jour ; une session de mise en page sur un panneau du dock qui prête
  une rangée à la fenêtre fait sortir puis rentrer la page.
- Rien ne se déplace ni ne se dimensionne entre le 6b et le 6d : les largeurs, les hauteurs et l'ordre réglés en
  zones sont repris, mais ne se changent plus à la souris ni au clavier d'ici « Modifier ».
- `window.grid` n'est écrit que s'il y a une page gardée ; au 6b rien ne l'écrit encore, mais il est lu, suivi, gardé
  à l'enregistrement et vidé par « Rétablir la disposition ».
- Les règles pures des zones que plus rien n'appelle (`flow`, `span_of`, `tile_columns`, `figure_columns`,
  `reordered`…) restent dans `core/modules/panels_window.py` jusqu'au 6d, qui dira ce qu'il en reprend.
- La carte affichée sur une page gardée qui ne l'avait pas va en haut à droite, comme sur une page que personne n'a
  réglée : ce qu'elle recouvre passe dessous, et l'en-tête d'un panneau qui courait jusque-là s'arrête à son bord.
  En bas de la page, elle ne se voyait pas sans défiler.
- La page a les ombres de défilement du dock, et le clic droit sur sa barre liste ses tuiles dans l'ordre de lecture.
  Une tuile prend le clavier au clic, comme la tuile d'une zone : les touches de son panneau agissent de là.
- Les commentaires de `ui/controllers/modules_controller.py` et de `ui/widgets/module_tab.py` qui citaient
  `panels_zones.py` sont corrigés, le lot 4 fusionné (n° 120).

### 6c — Les tailles des widgets

- **But.** Un contrôle prend la taille de sa tuile : il dessine plus grand, montre plus de lignes, ou défile. Une
  tuile peut être plus petite que son contenu. La hauteur gardée dans le widget (`height`, `lines`) reste celle du
  dock et ne s'ajoute plus à celle de la tuile.
- **Où.** `ui/widgets/row_controls.py` (un seul contrat à la place de `offer_height`), `ui/widgets/pick_control.py`,
  les contrôles des résultats et de la fiche, `core/modules/window_grid.py` (tailles par type).
- **Vérifier.** Chaque type à sa taille minimale, par défaut et au double, en capture ; le dock inchangé
  (`check_panel_rows`, `check_row_heights` ou leurs équivalents).

**Précisions faites en codant le 6c.**

- Le contrat reste `RowControl.offer_height(extra)` (un seul, celui du dock et des tuiles), étendu : moins de 0, la
  tuile est plus basse que ce que le contrôle demande. Un histogramme, des colonnes, un camembert et l'histogramme
  d'une plage dessinent alors plus petit, jusqu'à `LEAST_PLOT` (24 px de barres), `LEAST_PIE` (64 px, la légende
  entière) et `RANGE_LEAST_HEIGHT` ; au-delà, la tuile défile. Plus que 0, ils dessinent plus grand, comme au 6b.
- Ce qui ne dessine pas garde sa hauteur : le surplus reste dessous, ce qui dépasse défile dans la tuile.
- Une liste de valeurs de plus de trois valeurs est un champ qui s'ouvre, d'une ligne, dans le dock comme dans une
  tuile : elle ne cache pas de lignes. La liste des classes d'un nuage (et des surfaces d'un raster) en cache au-delà
  de neuf : dans une tuile plus haute elle en montre plus, par lignes entières (`ClassRows.show_more`). Un nouveau
  `unseen_height()` dit ce qu'un contrôle cache ; la page sans réglage le compte dans la hauteur de la tuile (vingt
  rangées au plus).
- La page offre à tous les contrôles et retire de leur besoin ce qu'ils ont pris (`taken_height`, négatif quand ils
  dessinent plus petit) : aucune tuile ne grandit de ce qu'on lui a donné.
- Le dock ne change pas : il ne partage sa place libre que selon `more_height`, que rien ne rend (depuis le 17/12,
  les graphiques gardent la taille de la maquette dans le dock).
- La hauteur réglée d'une rangée (`height`, « Plus haut » du menu) reste dans la mesure de ce que le contrôle
  demande : dans une tuile réglée, elle ne s'y ajoute pas, la place offerte la compense.
- Reportés : les résultats montrent les lignes que leur widget demande (`lines`, « et N de plus ») ; en montrer
  plus dans une tuile plus haute demande de lire plus de lignes, à faire avec le tiroir du 6e. La fiche et le
  résumé défilent dans une tuile plus basse.

### 6d — « Modifier » la page

- **But.** Un bouton « Modifier » dans le bandeau : poignées dessinées, glisser pour placer, bords pour
  dimensionner, clavier (Alt + flèches), « Rétablir la disposition », Annuler et Rétablir. La page est gardée avec
  le projet. Un widget qui change de panneau garde sa tuile.
- **Où.** `ui/layout/panels_page.py`, `core/modules/panel_layout.py`, `adapters/modules/layout_store.py`,
  `ui/controllers/modules_controller.py` et `ui/controllers/layout_editor.py` (report de l'identifiant).
- **Vérifier.** Gestes à la souris par XTest dans le banc ; enregistrer, rouvrir ; un projet de la 5.1 se relit.

**Précisions faites en codant le 6d.**

- « Modifier la page » est la première entrée du « ⋯ » du bandeau, pas un bouton : un bouton de plus coupait les
  notes du bandeau (`test_a_note_without_room_is_cut…`). Pendant l'édition, le bandeau montre à la place des
  actions des panneaux et de son « ⋯ » les deux flèches d'Annuler et de Rétablir de la page, « Réinitialiser » et
  « Terminé ». Échap, « Terminé », « Relations » et « Colonnes » finissent l'édition. **Gardé par Simon le 23/12/2026.**
- Le code est dans `ui/layout/panels_board.py` (pas de `panels_page.py`) : une poignée (`_Grip`) couvre chaque
  tuile, chaque en-tête et la carte ; ses bords (`_Edge`) à droite, en bas et au coin. Un en-tête et une tuile
  repliée n'ont que le bord droit. Glisser suit `grid.moved` avec un cadre où la tuile se pose, les autres faisant
  place ; un bord suit `grid.sized` sans descendre sous le plus petit de la tuile (un chiffre jamais plus bas que
  son nombre) ; un double clic sur un bord rend la taille automatique ; Alt+flèches suivent `grid.stepped`,
  Alt+Maj+flèches `grid.sized`. Le clavier n'est jamais pris au reste de QGIS : Échap est un raccourci de la
  fenêtre, le temps d'un geste.
- Chaque changement est une étape (`panel_layout.History`) : la page, les réglages des zones et la largeur de la
  carte. Ctrl+Z et Ctrl+Y, le clavier dans la fenêtre pendant l'édition, sont des étapes de la page, pas d'un
  filtre (`SectionPanels.page_step`). Un changement venu d'ailleurs (un widget passé dans un autre panneau, un
  panneau supprimé) oublie les étapes d'avant.
- La page ne se modifie qu'à douze colonnes : plus étroite, le bandeau dit d'élargir la fenêtre.
- Le premier changement écrit toute la page affichée : les tuiles que l'utilisateur n'a pas touchées ne suivent plus
  leur contenu (une liste qui s'allonge défile). Les tuiles gardées et non montrées (un panneau rendu au dock, un
  widget dont le formulaire est ouvert) restent à leur place si elle est libre, sinon sous la page ; la carte
  masquée sort de la page et revient en haut à droite. **Gardé par Simon le 23/12/2026.**
- Un widget passé dans un autre panneau garde sa tuile et ce que les zones gardaient de lui
  (`model.renamed_rows`, `SectionPanels.follow_rows`, `panels_window.followed`) ; ce qu'un widget supprimé avait
  laissé sous le nouvel identifiant est oublié avant. La page écrite avec le projet est élaguée aux widgets, aux
  en-têtes et à la carte connus (`_known_tiles`), ce que le 6b avait laissé.
- Changer la page ne marque pas le projet modifié, comme les zones et les blocs.
- Une tuile repliée déplacée garde la hauteur qu'elle a dépliée (celle de la page gardée, sinon celle de son type).
- Laissés, pour un suivi : Tab atteint encore les contrôles sous les poignées ; le menu du clic droit d'une poignée
  est celui de la tuile (ses Annuler et Rétablir sont ceux des filtres) ; une passe en cours désactive les poignées
  de ses tuiles ; la page ne défile pas seule sous un pointeur immobile au bord ; le nom accessible d'une poignée
  ne suit pas un renommage. Les règles des zones que plus rien n'appelle (`flow`, `span_of`, `tile_columns`,
  `figure_columns`, `reordered`) ne sont pas reprises : à retirer dans un suivi.

### 6e — Le tiroir, dans le tableau de bord et dans Relations

- **But.** En « Modifier », la page reste en grille ; le formulaire d'un widget s'ouvre dans un tiroir à droite et
  le widget reste visible, redessiné 400 ms après la saisie. Menu ⋯ d'une tuile : Modifier, Changer en ▸, Déplacer
  vers ▸, Retirer ; « + Widget ». Le même tiroir s'ouvre depuis Relations (palier A).
- **Où.** `ui/controllers/module_editors.py`, `ui/widgets/module_tab.py`, `ui/controllers/layout_editor.py`,
  `core/modules/panels_window.py` (`use_zones` ne dépend plus de la session), `ui/layout/relations_view.py`,
  `ui/layout/panels_page.py`. Après la fusion du lot 4 (`ui/dialogs/module_editor.py`).
- **Suivi.** Un outil `set_widget` pour l'agent, qui retirait puis recréait : fait (#171, voir « Suites du lot 6 »).

**Précisions faites en codant le 6e-1** (décision de Simon le 22/12 : « Une session »).

- « Modifier la page » ouvre une seule session de mise en page sur les panneaux de la fenêtre
  (`LayoutEditor.begin_window`, `editing_host` = `WINDOW_SESSION`, ses panneaux dans `_window`) ; la page reste en
  grille (`Board._edited` ne compte pas cette session). Une session ouverte avant est terminée comme par « Terminé » ;
  une session qui ne peut pas s'ouvrir (une opération en cours, un projet en lecture seule) laisse la page telle
  quelle. Une autre session ouverte ensuite (le crayon d'un panneau du dock), un panneau qui entre dans la fenêtre ou
  en sort, le projet qui change terminent l'édition de la page.
- Une seule histoire : chaque étape de la page (déplacer, dimensionner, « Réinitialiser ») est une étape de la
  session (`step_page`, l'instantané gagne la page) ; Annuler, Rétablir, Ctrl+Z et Ctrl+Y du bandeau la parcourent ;
  « Abandonner » (nouveau bouton du bandeau, avec la question de la session) remet les widgets et la page.
  `Board.page_history` n'existe plus.
- Le menu d'une tuile, pendant l'édition, offre « Changer en ▸ », « Déplacer vers ▸ » (les autres panneaux de la
  fenêtre seulement : la tuile suit son widget) et « Retirer le widget ». Pas de barre de session dans le dock, ni de
  menu de panneau ; les rangées des panneaux ne passent pas en édition dans le dock.
- Un duo dont une moitié seulement est dans la fenêtre : seule celle-ci est éditée.
- Laissés au 6e-2, faute de tiroir : « Modifier » d'un widget et le « + » des en-têtes, cachés pendant l'édition.

**Précisions faites en codant le 6e-2.**

- Le tiroir (`panels_board.Drawer`, 360 px fixes, sans poignée) est **à côté** de la page, à droite de la fenêtre,
  pas superposé : la page garde le nombre de colonnes qu'elle aurait sans lui (`Board.place` compte sa largeur comme la
  sienne, `PanelsWindow.drawer_room`), ses tuiles plus étroites, aux mêmes cellules ; ses poignées restent. Une tuile
  dont le texte passe à la ligne peut prendre une rangée de plus. **Gardé par Simon le 23/12/2026.**
- L'ouvrent : « Modifier le widget » du ⋯ d'une tuile (`action_layout_row_edit`, en tête du menu), un clic sur sa
  poignée (relâché sans glisser), Entrée sur sa poignée ; le « + » de chaque en-tête pour un nouveau widget. Le ⋯ d'une
  tuile, le « + » et le ⋯ d'un en-tête restent au-dessus des poignées (`over_grip`) : cliquables pendant l'édition.
- Un formulaire à la fois (`ModuleEditors._drawn`) : en ouvrir un autre garde d'abord ce qui est tapé et valide. Les
  rangées du dock ne passent pas en édition ; le contrôle reste dans sa tuile, redessiné à chaque enregistrement
  (400 ms après la saisie), chacun une étape de la session. Un nouveau widget enregistré a sa tuile, et le tiroir
  garde son formulaire.
- Se ferme : sa croix, Échap hors d'un champ de saisie (dans un champ, Échap ne fait rien : ni le tiroir ni l'édition),
  « Terminé » et toute fin de la session, le widget retiré ou défait par Annuler ; ce qui est tapé et valide est gardé
  d'abord. Fermer le tiroir ne termine pas l'édition de la page.

**Précisions faites en codant Relations A1** (palier A, la partie « widgets » ; `ui/layout/relations_view.py`).

- Le « ⋯ » d'un widget (`_Row.more`) se montre au survol, quand le widget est mis en valeur ou a le clavier ; caché, il
  garde sa place : le nom est coupé au même endroit. Le clic droit et la touche menu ouvrent le même menu : « Modifier le
  widget », « Déplacer vers ▸ », « Retirer le widget ». Un clic reste la mise en valeur ; un double clic modifie le
  widget et le laisse en valeur. Une `RelationsPage` hors de la fenêtre des panneaux (sans `edit_with`) ne change pas.
- Un widget d'un panneau de la fenêtre (son panneau y est et l'y montre) : la session de la page (`begin_window`)
  s'ouvre sous Relations, sans changer d'onglet (`Board.set_editing` l'accepte sous Relations, en colonnes aussi) ; son
  formulaire va dans le tiroir, à droite de la carte (chemin du 6e-2). Le bandeau montre Annuler, Rétablir, Abandonner
  et « Terminé », pas « Réinitialiser » (la page n'est pas en vue). Échap et « Terminé » finissent comme sur le tableau
  de bord.
- **Changer d'onglet termine la session, dans les deux sens**, comme « Terminé » : ce qui est tapé et valide est gardé ;
  revenu sur le tableau de bord, la page n'est pas en édition. Écarté : garder la session et remettre la page en
  édition au retour — plus doux, mais il faut décider du cas des colonnes, où la page ne s'édite pas. **Gardé par Simon
  le 23/12/2026.**
- « Déplacer vers ▸ » de Relations change le panneau du widget (`ModulesController.move_row` : un nouvel identifiant, sa
  tuile le suit). Celui du menu d'une tuile (`page_row_actions`) ne change que l'endroit où il est montré, ce que
  Relations ne dessine pas : elle range chaque widget sous le panneau qui l'a. D'un panneau de la fenêtre, vers les
  autres panneaux de la fenêtre seulement, une étape de la session de la page (Annuler et Abandonner remettent les deux
  panneaux). D'un panneau du dock, vers tous les autres panneaux, hors session : une session qui édite l'un des deux se
  termine d'abord comme par « Terminé », sinon son Annuler remettrait le widget dans un panneau sans l'ôter de l'autre.
  Un panneau qui ne peut pas le prendre (plein, ou qui filtre déjà ce champ) est grisé. **Gardé par Simon le 23/12/2026.**
- « Modifier » et « Retirer » d'un widget d'un panneau du dock passent par la session de ce panneau dans le dock, comme
  son crayon (`ModulesController.edit_widget`, `widget_command("remove")`) : le formulaire dans sa rangée, le retrait
  annulable là ; la carte le dit sous elle (« Its panel is edited in the dock: Done, Undo and Discard are there. »).
  Cette session reste ouverte dans le dock jusqu'à son « Terminé ». **Gardé par Simon le 23/12/2026.**
- La carte se relit aussitôt après Déplacer, Retirer, et Annuler, Rétablir ou Abandonner du bandeau ; après un
  enregistrement du tiroir, au tour suivant de son minuteur (1,5 s).
- Après la revue : « Déplacer vers ▸ » garde d'abord ce qui est tapé et valide ; une saisie incomplète, ou que le projet
  a refusée, laisse le widget dans son panneau et le dit sous la carte (comme `_give_to_mate`). Une commande sur un
  widget parti (menu resté ouvert, double clic en attente, panneau qui ne le prend plus) n'ouvre aucune session : la
  carte se relit. Le dock caché est montré avant d'ouvrir la session d'un de ses panneaux. La carte ne dit « …in the
  dock » que si elle est encore en vue.
- Suivis de la revue, non faits : un widget d'un panneau du dock en duo avec un panneau de la fenêtre ouvre la session
  du duo, qui ramène au tableau de bord ; un type caché ouvre la session de la page sans rien dans le tiroir ; le menu
  ne vérifie pas l'ère du projet (un menu ouvert pendant un changement de projet) ; déplacer hors session depuis un
  panneau qui s'applique seul ne relance pas de passe (comme le glisser entre onglets) ; après un déplacement, le
  widget n'est plus mis en valeur ; sous Relations, la page cachée reçoit ses poignées.
- Laissés : un widget qu'un panneau du dock prête à un panneau de la fenêtre (une rangée placée ailleurs) suit le
  chemin du dock, dont la session d'un panneau de la fenêtre ramène sur le tableau de bord, en colonnes ; « Changer
  en ▸ » n'est pas dans le menu de Relations ; le reste du palier A (menu d'un panneau, « + » sur un champ, « 12 sur
  48 ») est à faire.

**Précisions faites en codant Relations A2** (palier A, la partie « panneaux et champs » ;
`ui/layout/relations_view.py`).

- Le « ⋯ » d'un panneau (`RelationsMap.band_more`) est toujours visible, à droite de son nom dans sa bande : le nom a
  la place, et l'en-tête d'un panneau sur la page montre aussi le sien. Le clic droit sur le nom et la touche menu
  ouvrent le même menu ; le nom prend le clavier par Tab (en couleur d'accent) et le garde quand la carte se redessine
  (un renommage). **Gardé par Simon le 23/12/2026.**
- Le menu (`RelationsPage.panel_menu`) reprend les libellés et les chemins existants : « Renommer… », « S’ouvre avec
  ▸ », « Scinder en panneaux… » (seulement si `split_proposal` en propose une), « Ajouter un widget ». « Duo avec ▸ » du
  plan est le sous-menu « Opens with » de la barre de session (`ModulesController.fill_mates`), tel quel : « Aucun autre
  panneau », les panneaux de l'autre pile, ceux de sa propre pile seulement quand les deux sont dans le dock (aucun
  panneau ne change de pile hors du dock), « Nouveau panneau en bas… » ; tout grisé quand le projet ne s'écrit pas ou
  qu'une passe tourne. **Tranché par Simon le 23/12/2026** : « Duo avec ▸ » (Duo with ▸), au lot du glossaire. Rôle, Placement, Icône,
  Dupliquer et Supprimer restent à la puce et à l'en-tête : Relations édite le câblage, pas la présentation.
- Renommer : la petite saisie du menu de la puce (`menu_command("rename")`), sous le pointeur, hors session, comme
  depuis la puce. Choisie parce que c'est l'édition de nom qui existe, non modale, avec ses règles (nom vide refusé,
  `MAX_TITLE`) ; une saisie sur la bande aurait été un second chemin pour la même chose, un `QInputDialog` une fenêtre
  modale, que le plugin évite. La carte se relit quand la saisie se ferme ; un refus se dit dans le panneau (sa
  `set_status`), pas sous la carte.
- « S’ouvre avec ▸ » et « Renommer » ne passent par aucune session, comme depuis la puce ; la carte se relit aussitôt
  (le duo fait ou défait est dessiné en une bande ; le sous-menu est grisé quand toutes ses entrées le sont).
  « Scinder » pose d'abord sa question, puis scinde dans une session de tous les panneaux du dock
  (`ModulesController.split`) ; le dock n'est montré qu'une fois la question fermée et cette session ouverte (refusée
  ou rangée : le dock reste comme il est) ; pour un panneau de la fenêtre, cette session ramène au tableau de bord,
  comme depuis sa puce (même suivi que celui de A1).
- « Ajouter un widget » : pour un panneau de la fenêtre, la session de la page et le formulaire d'un nouveau widget
  dans le tiroir, comme le « + » d'un en-tête (6e-2), sans quitter Relations ; pour un panneau du dock, sa session là
  et une nouvelle rangée, et la carte le dit sous elle (« Its panel is edited in the dock… »).
- La carte dessine, sous chaque couche, les champs que lit un widget et les clés de ses liens (pas tous ses champs).
  Chacun de ces champs qui est un champ d'une couche vecteur du projet, sous son nom exact (pas une expression qu'un
  widget lit, pas la bande d'un raster), a un « + » à droite de sa ligne, toujours visible, atteint au clavier ; frappé
  au clavier, le clavier passe au widget créé. **Gardé par Simon le 23/12/2026.** Pas de « + » sur la clé d'un lien (une liste
  de ses identifiants, lue sur toute la table, ne dit rien), ni sur une couche d'un service web (WFS, ArcGIS… :
  `capability_for_layer(...).is_remote_service`), dont le widget lirait ses valeurs sur le serveur et que `create_row`
  refuse ; `project_profile.field_refusal` ne servait pas ici (il juge un champ d'une seule couche pour l'agent).
  Les autres champs d'une couche ne sont pas montrés : les ajouter grandirait chaque carte, et c'est le glisser du
  palier B qui en a le plus besoin.
- Le type vient de la règle du formulaire, sortie de `ModuleEditor._propose_kind` dans `rows.proposed_kind` : une
  plage pour un nombre, une période pour des jours, une liste de valeurs sinon (la règle propre d'un nuage ou d'un
  raster). Le widget est créé aussitôt, sans formulaire (`ModulesController.save_widget`), une étape de session
  qu'Annuler reprend, puis mis en valeur sur la carte. **Gardé par Simon le 23/12/2026** (plutôt qu'ouvrir son formulaire,
  prérempli). Comme l'enregistrement du formulaire, la création lit le minimum et le maximum d'un nombre, ou au plus 51
  valeurs distinctes, sur le fil principal ; un refus du projet est dit sous la carte.
- Le panneau : celui du widget en valeur, s'il le prend ; sinon un petit menu de tous les panneaux
  (`RelationsPage.field_menu`), grisés ceux qui ne le prennent pas : pleins (`MAX_ROWS`), qui filtrent déjà ce champ
  (un widget qui filtre de la même couche et du même champ, que `create_row` refuserait), quand le projet ne s'écrit
  pas, ou pendant qu'un projet se lit (`controller._loading`) ou se ferme : refusé avant qu'une session s'ouvre. Le
  menu aussi quand le panneau du widget en valeur n'a plus d'onglet. Un panneau de la fenêtre : une étape de la session
  de la page ; un panneau du dock : de sa session là, que la carte dit, comme « Modifier » de A1.
- « 12 sur 48 » : `PanelCriteria.counted` compte les couches de la carte comme le bandeau du dock compte les siennes,
  avec son état (la même instance, `controller._view.criteria`) : ce que la couche montre (`_showing` : jamais un
  service web, qui n'a plus aucun chiffre ; un GeoPackage filtré ou une table PostgreSQL filtrée en estimatedmetadata
  comptés exactement en 0,3 s au plus, voir plus bas au-delà), sur ce qu'elle a sans son filtre quand on le
  sait (noté tant qu'elle n'avait pas de filtre, ou son fichier local relu une fois sans filtre ; jamais une base
  relue). Sans filtre, ou sans total connu, le chiffre seul, comme avant. A1 appelait `featureCount()` de chaque couche
  vecteur, service web compris, toutes les 1,5 s. Le chiffre dit le filtre, pas une sélection en attente de Filtrer.
  `counted` repart de `_fresh()` (un autre projet oublie ce qui était compté).
- Le coût de ce compte sur le fil principal (revue du 22/12) : pour une table PostgreSQL filtrée en estimatedmetadata,
  ce que montre son filtre, lu en 0,3 s au plus, est gardé 30 s (`SHOWN_LIFE`) par (couche, source) et pour ce filtre,
  jamais pendant qu'elle est éditée ; vidé par `_fresh()`, repris au changement de filtre. Le cache vaut pour le
  bandeau du dock aussi (même chemin, `_showing`). Une lecture qui finit après son budget (un filtre qui ne garde
  rien, lu sur toute la table) n'est plus relancée pour ce filtre (`_unread`) ; le nombre exact qu'elle a donné est
  gardé pour ce filtre, sans durée, plutôt que l'estimation du planificateur (#130). `_read_ids` est inchangé : ses
  autres appelants (comptes des cibles, agent, API) gardent un nombre exact arrivé tard. Une lecture qui n'a rien
  donné : la carte ne montre pas de chiffre pour une telle couche, le bandeau montre `featureCount()` comme avant, sans
  relire à chaque tour. Un GeoPackage
  garde le cache de son fichier (`feature_count`), sans le cache de 30 s. **Gardé par Simon le 23/12/2026** (la durée de 30 s).
- Restes : le palier B (6g) ; le refus d'un renommage ou d'un duo se dit dans le panneau, pas sous la carte ; le
  « + » d'un champ d'un panneau du dock en duo avec un panneau de la fenêtre suit le suivi de A1 (la session du duo
  ramène au tableau de bord). Laissés en suivi à la revue du 22/12 : un menu resté ouvert pendant un changement de
  projet ; le rôle LIRE → EXPLORER d'un panneau après un « + » ; le total (`reltuples`) d'une table PostgreSQL non
  filtrée (marqué « ≈ », #163) ; la couche virtuelle. Les « + » d'une carte sont ceux de son dernier dessin : une couche qui perd un champ
  garde son « + » tant que la carte n'a pas changé (le menu ne s'ouvre pas, la création est refusée).

### 6f — Les outils de carte dans l'en-tête

- **But.** Dans l'en-tête de chaque panneau qui choisit, les boutons de sa marge (`ui/controllers/panel_actions.py`)
  en rangée d'icônes. Le contrôle « in zones, no column of buttons in a block » est remplacé.

**Précisions faites en codant le 6f.**

- La rangée est la marge elle-même, prêtée à l'en-tête comme le crayon et la bande, jamais copiée
  (`ActionMargin.seat`, `_PanelHead.hold_margin`, `Board._lend_margin`) : les mêmes boutons, les mêmes signaux, les
  mêmes infobulles et le même état pressé, tenus par `PanelActions._say` comme dans le dock. Dans l'en-tête ils font
  22 px (icône de 16), comme le crayon et le retour au dock (`fm_margin="head"` dans `mockup.qss`) ; More reste au
  bout de la rangée. En colonnes, au retour au dock ou au déchargement, la marge revient à côté des rangées de son
  panneau, en colonne de 32 px. Aucune chaîne nouvelle.
- Le panneau qui la montre suit la règle de la marge du dock (`PanelActions.holder`) : dans un duo la moitié qui
  explore (`roles.margin`), sinon un panneau du haut. Pas le seul rôle EXPLORE : un panneau du haut qui ne fait que
  lire a sa marge dans le dock et l'a dans son en-tête ; un panneau du bas seul n'en a ni dans l'un ni dans l'autre.
  Dans l'en-tête, la marge se montre même à côté d'une colonne de boutons du panneau (un filtre spatial éteint), qui
  ne se voit pas sur la page ; un en-tête a la place tant que la page est en vue (`ModuleTab.margin_room` rend
  `in_view()` pour une marge assise) : un duo dont une moitié est au dock et l'autre sur la page garde la marge dans
  la moitié qui explore ; page cachée ou Relations montrées, elle va à la moitié du dock, au prochain
  `PanelActions.place` (voir les suites). **Gardé par Simon le 23/12/2026.**
- Elle se place à droite du nom, avant le crayon. À côté du nom, ses boutons de 22 px ne grandissent pas
  l'en-tête : la ligne du nom est plus haute qu'eux. Quand elle laisserait au nom moins de 120 px (`NAME_ROOM`),
  elle passe sur une ligne à elle sous le nom, à `BELOW_GAP` (2 px) de lui : 22 + 2 = 24 px, une rangée de la page
  exactement, l'en-tête a alors une rangée de plus qu'il n'aurait sans elle, quelle que soit sa hauteur (sans cet
  écart, 22 px donnaient tantôt une rangée de plus, tantôt aucune). Sa hauteur est mesurée (`_PanelHead.need`,
  `Board._measured`), la règle pure (`HEAD_SIZE`, 2 rangées au moins) ne change pas. Le « + »
  de l'édition compte toujours, montré ou non : la rangée ne change pas de ligne en entrant dans « Modifier ».
  À 1 600 px, un en-tête de six colonnes et plus (celui que la page range seule) la garde à côté du nom ; un en-tête
  réduit à trois colonnes la met dessous. **Gardé par Simon le 23/12/2026** (le côté, les 120 px). Un en-tête plus
  étroit que la rangée entière (trois colonnes réduites à deux sur six, un nuage de points et ses dix boutons) la met
  sur autant de lignes qu'il faut sous le nom, une rangée de la page chacune (#173).
- Pendant l'édition de la page, les boutons sont **grisés, pas cachés** : la session gèle les contrôles des tuiles
  (`LayoutEditor._freeze`), la marge de chaque panneau de la page est gelée avec eux, par le même garde (une opération
  qui finit ne la rallume pas) ; « Terminé » et toute fin de session la rendent. Cachée, elle aurait rendu sa place
  au nom et pu changer la hauteur de l'en-tête sous la main de qui le déplace ; active, elle aurait choisi sur la carte
  pour un panneau en session, ce que le dock refuse (`PanelActions._edited`). Elle reste sous la poignée de l'en-tête
  (pas dans `over_grip`). Un outil tenu quand l'édition commence est rangé au tour suivant du statut, son bouton grisé
  (règle de `_say`, non éprouvée par un test). **Gardé par Simon le 23/12/2026.**
- Les zones dessinées pour un panneau de la page se voient sur la carte (`PanelActions.refresh` compte les panneaux
  dont la marge est dans un en-tête de la page en vue) : avant, la page de ces panneaux ne se montrant pas, une zone
  tracée depuis la fenêtre disparaissait de la carte. Sous Relations ou la fenêtre cachée, elles ne se voient pas,
  comme celles d'un onglet du dock caché.
- Un panneau qui quitte la fenêtre (`PanelsWindow.take`) refait ce qu'il montre une fois sorti : sa marge revient à
  côté de ses rangées dans le dock (elle restait cachée jusqu'au changement suivant).
- Le banc : « on its page, no column of buttons in view » devient « the buttons of the margin of each duo in a row in
  the head of its panel above, beside its name, the head no higher; none below », plus « the buttons of a head say
  what they do » ; dans `edit_checks`, les boutons des en-têtes grisés pendant l'édition (une marge au moins en vue)
  et, après « Done », encore assis dans leur en-tête, visibles et actifs.
- Le banc LTR du 22/12 (284 PASS, 2 FAIL) : à 1 600 px, la rangée à côté du nom mais l'en-tête de 3 rangées et non
  `least_of(HEAD)` (2). Cause : pas le 6f. Avec les feuilles de style du dock (`StyleLoader.load_stylesheet`), le nom
  fait 27 px et les cadres ont leur marge : sur `main` sans le 6f, l'en-tête d'un duo mesure déjà 47 px, 3 rangées ;
  avec la rangée de boutons à côté du nom, 47 px aussi. C'est le contrôle qui supposait 2 rangées. Il compare
  maintenant à la hauteur de l'en-tête sans ses boutons (`bare_rows` : la même à côté du nom, une rangée de plus
  au plus dessous), sans dépendre de la largeur choisie par la page. Test unitaire sous les mêmes feuilles :
  `test_with_the_sheets_of_the_dock_the_buttons_beside_the_name_add_no_row_and_under_it_one` (il passe aussi sans
  correctif, faute de régression : il fixe la cause ; sa dernière assertion tient avec ou sans `BELOW_GAP` à cette
  hauteur-là).
- Le chien de garde (plus de 12 min après les contrôles d'Unfilter) : rien trouvé dans le 6f qui boucle. Le
  placement de la rangée dépend de la seule largeur (`_fits`), le même dans `need` et `resizeEvent` ; `_lend_margin`
  ne refait le panneau que si la marge change ; `set_tools` à taille égale ne redimensionne rien. Le coût ajouté :
  `PanelActions.refresh` dit l'état des boutons (`_say`, zones, objets) des panneaux de la page à chaque tour du
  statut, plus seulement de l'onglet du dock en vue. Non reproduit hors QGIS ; à relancer seul (banc chargé).
- Corrections de la revue du 22/12 : `ActionMargin.say` compare l'état propre du bouton
  (`WA_ForceDisabled`), pas `isEnabled()` que le gel de la marge fausse : un bouton dit éteint pendant la session
  l'est encore après. `LayoutEditor._freeze` ne gèle que de vraies marges (`hasattr(margin, "seat")`), pas la
  méthode `QWidget.actions` d'une page qui n'en a pas. `Board._lend_margin` ne touche ni un en-tête ni une marge
  détruits et rattrape un `_configure` qui échoue ; `_drop_head` aussi : un en-tête qui échoue n'empêche pas
  `release_all` de rendre les autres.
- Suites : le gel qui ne suivait pas `set_busy` pendant la session et la page qui sortait de la vue sans
  `PanelActions.place` sont faits (#173). Non faites : une marge tenue par deux en-têtes (ping-pong, injoignable
  aujourd'hui) ; un onglet détruit sans `take` ; un en-tête détruit par Qt sans `_drop_head` (la marge resterait son
  enfant).
- **Gardé par Simon le 23/12/2026** : un outil tenu (Choisir sur la carte, une zone) quand l'édition commence est rangé ;
  « Terminé » ne le rend pas, il faut le reprendre.

### 6g — Relations, palier B

- **But.** La vue mise à jour sur signal et par différence ; glisser un widget d'un panneau à l'autre, un champ vers
  un panneau.
- **Où.** `ui/layout/relations_view.py`, `core/modules/relations_map.py`.

**Plan détaillé du 6g (écrit le 22/12 au soir, après lecture du code de la #146).** Deux PR.

*6g-1 — la carte sur signal, par différence* (rien de visible, sauf une carte à jour plus tôt et qui ne clignote
plus).

- Aujourd'hui `RelationsPage` relit tout (`read_project`) toutes les 1,5 s (`POLL_MS`) tant qu'elle se montre, et
  `RelationsMap.show_map` détruit et refait toutes ses lignes, cartes, bandes et clés dès que la carte change. Un
  glisser (`QDrag.exec`, une boucle d'événements à lui) verrait sa source détruite sous lui.
- Le minuteur part. La carte se relit, une fois, 150 ms après le dernier de ces signaux (`READ_AFTER_MS`) :
  - `ModulesController.changed` (nouveau signal, émis à la fin de `_sync`, par où passent tout enregistrement, un
    projet relu, Annuler et Abandonner d'une session) : les panneaux, leurs widgets, leurs titres et leurs duos ;
  - `QgsProject.layersAdded` / `layersRemoved`, `relationManager().changed` : les couches et les liens ;
  - de chaque couche vecteur : `nameChanged` (son nom), `subsetStringChanged` et `dataChanged` (ses chiffres,
    « 12 sur 48 »), `attributeAdded` / `attributeDeleted` (ses champs, le « + ») ;
  - et comme avant : à son affichage, après chacune de ses commandes (Déplacer, Retirer, un « + »…), après
    Annuler, Rétablir, Abandonner du bandeau.
  Cachée, la carte ne lit rien : un signal la marque « à relire », son affichage la relit.
- `show_map` ne refait que ce qui a changé : une ligne de widget est gardée si son widget (`Node`) et le nom de sa
  couche n'ont pas changé ; une carte de couche si sa `Card` et ses « + » n'ont pas changé (son chiffre se récrit) ;
  le nom et le « ⋯ » d'un panneau si son titre et son côté n'ont pas changé ; une clé de lien si son lien, son état
  (deviné, ajouté d'ici) et les noms qu'elle dit n'ont pas changé. Le reste est refait, puis tout est replacé. Le
  clavier et la mise en valeur restent où ils étaient.
- Une carte qui ne peut pas se dessiner le dit une fois et ne se relit plus jusqu'à son prochain affichage (comme le
  minuteur arrêté d'avant).
- Tests : un signal de chaque source relit la carte une fois (150 ms, plusieurs signaux = une lecture) ; cachée, rien
  n'est lu, et l'affichage relit ; un panneau changé garde les lignes, cartes et clés des autres ; une carte cassée
  ne relit plus. Banc : `check_panels_window` (LTR) ; ses contrôles de Relations attendaient le tour du minuteur.

**Précisions faites en codant le 6g-1.**

- Suivis : les panneaux (`PanelsWindow.follow_panels`, appelé à la fin de chaque `ModulesController._sync`, relu 150 ms
  après) ; les couches ajoutées ou retirées et les relations du projet (150 ms) ; le nom et la source de chaque couche,
  raster et nuage compris (150 ms) ; pour une couche vecteur dessinée sur la carte seulement, son filtre, ses entités
  (`dataChanged` ne vient que d'un filtre ou d'un `reload` : aussi `featureAdded`, `featureDeleted`,
  `afterCommitChanges`, `afterRollBack`) et ses champs (`attributeAdded`, `attributeDeleted`, `updatedFields`), relus
  une fois 500 ms après le dernier (un filtre de plusieurs couches, un collage de mille entités). Les liens devinés qui
  ont échoué sont relus à leur échéance (`ready_duos.next_retry`), aucun signal ne le dit.
- Non suivi (la relecture périodique le rattrapait) : une table changée hors de QGIS (une autre session PostgreSQL) ;
  le cache de 30 s des comptes PostgreSQL n'est relu qu'au signal suivant. Le chiffre se met à jour au prochain
  affichage de l'onglet.
- Gardés au redessin : une ligne si son widget, le nom de sa couche et l'état « éditable » de la carte n'ont pas
  changé ; une carte si ses champs et ses « + » n'ont pas changé ; un nom de panneau, une clé de lien de même. L'ordre
  de Tab est refait dans l'ordre du dessin. Une erreur au milieu du dessin vide la carte (aucun widget orphelin), qui
  se redessine entière à la lecture suivante.
- Revue du 22/12 : tous ses constats importants corrigés (entités éditées, ordre de Tab, dessin interrompu, raster
  renommé, liens devinés en échec, « + » qui changent, `editable`). Le banc `check_relations_guess` relit lui-même la
  carte là où aucun signal ne dit la modification (`changeAttributeValues` du fournisseur).
- Banc LTR : `check_relations_guess` 33/33 ; `check_panels_window` 315/316, l'échec (« edited, the buttons of any
  margin in the heads greyed… (4, []) ») est le même sur `private/main` 2b9864987.

*6g-2 — le glisser* (palier B).

- Un widget glissé de sa ligne vers la bande d'un autre panneau : « Déplacer vers ▸ » ce panneau
  (`RelationsPage.move`, mêmes règles : un panneau de la fenêtre vers un autre de la fenêtre, une étape de la
  session de la page ; un panneau du dock hors session). Un champ glissé de sa ligne sur une carte vers la bande d'un
  panneau : le « + » vers ce panneau (`add_on_field`). Une bande qui ne le prend pas (`destinations`, `_takes`) ne
  s'allume pas et refuse le lâcher ; celle qui le prend s'allume sous le pointeur. Échap ou un lâcher ailleurs : rien.
- `QDrag` avec un type MIME propre à la carte (`application/x-filtermate-relations`), qu'aucune autre fenêtre ne
  prend ; le glisser commence après `startDragDistance`, un clic reste un clic, un double clic reste « Modifier ».
- Pendant le glisser, la carte ne se relit pas : un signal la marque « à relire », relue au lâcher.
- Choix de produit non tranchés par le plan : posés à Simon avant de coder la 6g-2.

**Réponses de Simon (22/12) et précisions faites en codant le 6g-2.**

- Champs : les champs qu'aucun widget ne lit sont sous un repli « 12 autres champs » de leur carte, chacun avec son
  « + » et glissable. Pas dans ce repli : la clé primaire, un blob ou des octets, une géométrie ou une géographie, une
  table, une liste, un document JSON (par nom de type et par type `QVariant`/`QMetaType` 8, 9, 11, 12).
- Lâcher dans le vide : un nouveau panneau (choix de Simon), du côté du panneau du widget, nommé d'après lui, avec
  l'icône de son sujet ; pour un champ, un panneau en haut nommé d'après sa couche, avec le widget de son « + ». Un
  lâcher à moins de 12 px d'une bande ou d'une carte ne fait rien : il l'a manquée.
- Réordonner dans son panneau : oui (choix de Simon). Le trait d'accent montre la place ; une étape de la session de
  la page pour un panneau de la fenêtre, de la session du panneau dans le dock sinon.
- Vers un autre panneau, le widget va **après** ses widgets, comme « Déplacer vers ▸ » : dès qu'une session a rangé un
  panneau, sa liste est explicite et un widget nouveau la rejoint en dernier (`panel_layout.placements`). La place
  du lâcher n'y est donc pas montrée (pas de trait), seulement le cadre du panneau.
- Refusés : un widget prêté à un autre hôte (FILTERING, un autre panneau) réordonné dans le sien, qui rangerait
  l'hôte qui le montre ; un widget d'un panneau de la fenêtre lâché dans le vide, dont le nouveau panneau naîtrait
  dans le dock, hors de la session de la page (sans Annuler ni Abandonner) ; tout, pendant un filtre.
- `can_drop` est demandé une fois par place pendant un glisser (cache remis à zéro à l'entrée), une erreur y est
  dite une fois au journal et ne prend rien. Près d'un bord de la carte visible, elle défile (24 px, 16 px toutes les
  40 ms). Seul ce que la carte glisse est pris (`dragging`), pas un glisser d'une autre carte ni d'une autre application.
- Revue du 22/12 : ses constats importants corrigés (place du lâcher, widget prêté, panneau de la fenêtre dans le
  vide, coût de `can_drop`, traductions) et les mineurs aussi (ordre de Tab après un repli, défilement, lâcher à côté,
  `move_row` refusé, panneau vide retiré si le déplacement échoue, `drag_ended` après le lâcher).
- Seconde revue (22/12) : la raison d'un refus est dite sous la carte (le panneau fait est retiré, et son onglet
  avec le message) ; le panneau fait prend l'icône de son widget ; un verdict de `can_drop` vaut 0,5 s ; la place
  montrée suit la carte qui défile sous un pointeur immobile ; un frère lâché après un widget prêté est refusé ; un
  double clic sur une ligne de champ ne glisse plus ; la clé n'est écartée que si c'est un nombre (un code INSEE reste).
- **Gardés par Simon le 23/12/2026** : un widget d'un panneau du dock lâché dans le vide crée son panneau hors session (deux
  enregistrements, pas d'Annuler, comme « + » de la barre) ; un champ lâché dans le vide fait un panneau en haut sans
  partenaire FILTERING ; l'info-bulle d'un widget de la fenêtre parle encore du lâcher dans le vide, qu'elle refuse
  (sans un mot : curseur interdit) ; l'écart entre deux panneaux empilés (12 px) ne fait pas de panneau ; le glisser
  refuse tout pendant un filtre, alors que « Déplacer vers ▸ » du menu reste actif ; les champs calculés (expressions)
  restent dans le repli. L'info-bulle est à corriger (demandé par Simon le 23/12/2026, prise par la session
  « Qualité et sécurité du codebase »).

## Suites du lot 6, faites du 22 au 23/12/2026

Une petite PR par suite, chacune avec l'ensemble large sous PyQt5 et PyQt6 (seuls les quatre échecs connus) et
l'archive validée, fusionnées au fur et à mesure.

- **#153** : un menu de la carte resté ouvert pendant qu'un autre projet est lu ne fait rien (`_in_era`, sur toutes
  les entrées des menus d'un widget, d'un panneau et d'un champ) ; le refus de Renommer, Scinder ou « S'ouvre avec ▸ »
  est dit sous la carte (`_answered`) ; le widget déplacé reste en vue ; le « + » d'un en-tête ne se montre plus sur
  un panneau plein.
- **#154** : changer de tuile avec une saisie incomplète dans le tiroir ne la perd plus. Le tiroir reste dessus, la
  tuile demandée attend, et un avertissement dit de compléter ou de fermer le tiroir (une chaîne nouvelle, dans les
  34 catalogues). **Gardé par Simon le 23/12/2026** : garder le tiroir plutôt que perdre la saisie (fermer le tiroir reste
  le moyen de l'abandonner).
- **#155** (relecture Opus de la #153, quatre défauts prouvés par sonde) : un refus de « S'ouvre avec ▸ » dit une
  deuxième fois est redit sous la carte (`ModuleTab.errors_said`) ; un nom refusé puis accepté n'en laisse plus le
  refus dans le panneau ; « S'ouvre avec ▸ » d'un menu d'un autre projet ne fait rien (`_ask_mate` et son époque) ;
  un refus de dernier moment de « Déplacer vers ▸ » est dit sous la carte ; `_say("", texte)` garde le texte.
  **Gardé par Simon le 23/12/2026** : le widget déplacé ne reste en vue que s'il l'était ; la carte entière, ou un autre
  widget en vue, reste comme elle était. Laissé : l'état du panneau est relevé à la construction du menu (une erreur
  sans rapport, apparue menu ouvert, serait dite sous la carte) ; rien ne refuse deux panneaux du même nom.
- **#156** : le tiroir prend la largeur de ses réglages, de 360 à 520 px (`Drawer.fit`, `DRAWER_MAX_WIDTH`) ; ceux
  d'un summary (465 px) et d'un filtre spatial (450 px) étaient coupés. La page garde ses colonnes. **Gardé par Simon le
  23/12/2026** : élargir le tiroir plutôt que changer les formulaires (une colonne de statistiques, des cases repliées).
- **#157** : sous Relations, la page cachée ne reçoit plus de poignées.
- **Non reproduit** : « un type caché ouvre la session de la page sans rien dans le tiroir ». Les types cachés ne
  sont pas dessinés sur la carte (`relations_map`, ligne 111) ; peut-être un type montré seulement au tableau de bord.

- **#159** : après un « + » de Relations (ou un champ lâché sur un panneau), un panneau qui ne faisait que lire et qui
  explore désormais le dit sous la carte (« This panel explores now: its new widget chooses features. », une chaîne
  nouvelle dans les 34 catalogues) : après les mots de la session du dock, après ce que la carte dit du widget fait
  dans la fenêtre, sous le nom de son panneau quand le widget n'est pas dessiné. Contrôle ajouté au banc
  `check_panels_window` (le « + » de `type` sur le compte) : rouge sur `main`, vert avec la PR. Laissé : « Déplacer
  vers ▸ » change aussi les rôles des deux panneaux sans le dire.
- **#160** (« rester sur Relations », décision de Simon du 23/12/2026) : un widget d'un panneau du dock en duo
  avec un panneau de la fenêtre, modifié depuis la carte (Modifier, Retirer, Ajouter un widget, « + », lâcher dans
  son panneau), ouvre la session du duo sans quitter Relations (`PanelsWindow.show_session`,
  `RelationsPage.keeps_map`) ; la carte dit « Its panel is edited with the other one of its duo: Done, Undo and
  Discard are on the dashboard. » (une chaîne nouvelle). « Scinder » un panneau de la fenêtre depuis la carte garde
  aussi la carte, de la question à sa réponse (`RelationsPage.splitting`, relâché aussi quand la question est
  détruite). Une session d'un panneau de la fenêtre seul (un widget du dock qui lui est prêté) ou ouverte ailleurs
  ramène toujours au tableau de bord. Pas de contrôle de banc pour ce cas (aucun duo dock / fenêtre dans le banc) :
  tests unitaires seulement.
- **#162** : avec « Filtrer directement », un widget qui choisit donné à un autre panneau (« Déplacer vers ▸ » de la
  carte, lâché dans le vide de la carte, donné à l'autre moitié d'un duo en session) laissait sa condition sur les
  couches du panneau quitté. Comme après une scission, celui-ci la reprend, puis celui d'arrivée l'écrit
  (`ModulesController.ask_moved`), en un pas d'Annuler, et seulement si le déplacement a changé ce qu'il écrit. En
  session, les deux attendent sa fin, dans cet ordre, même quand un autre panneau est en session (un widget prêté) ou
  qu'un choix est fait entre-temps dans le panneau d'arrivée ; annulé ou abandonné, rien n'est réécrit. Les passes
  dues (`_owed`) attendent une session ouverte avant elles ; une passe refusée « pas prête » repart en tête. Corrigé
  au passage : une `KeyError` quand une passe est refusée tout de suite (couche en édition) avec un suiveur déjà
  demandé (sur `main` aussi) ; une scission ou une fusion de jumeaux en session n'efface plus ce qu'un déplacement
  a demandé. Contrôle ajouté au banc `check_panels_window` (une liste de « stars » déplacée entre deux panneaux du
  dock) : rouge sur `main`, vert avec la PR. Deux relectures Opus, seize constats prouvés par sonde, corrigés.
  **À confirmer par Simon** : les passes relâchées ensemble à la fin d'une session (celles d'une scission comprises)
  font un seul pas d'Annuler ; une passe due applique le panneau entier, valeurs changées dans sa session comprises. **Gardé par Simon le 24/12/2026.**
- **#163** (décision de Simon du 23/12/2026 : le total d'une table PostgreSQL non filtrée en estimatedmetadata reste
  l'estimation, marquée « ≈ », sans requête de plus sur la base) : la carte de Relations (« 57 of ≈ 300 ») et le
  bandeau des panneaux (« 57 of ≈ 300 places kept ») mettent « ≈ » et une espace insécable devant tout nombre qui vient
  de l'estimation de PostgreSQL : `reltuples` sans filtre, et dans le bandeau seulement, la supposition du planificateur
  pour un filtre qui n'a pas pu être lu à temps (« ≈ 1 of ≈ 300 »). Ce qu'un filtre garde, lu sur le serveur, reste
  exact. `feature_count.estimated_count` lit la table de la source comme QGIS (une requête n'a pas de schéma et tient
  entre parenthèses, comptée par `count(*)` : pas de « ≈ ») et `estimatedmetadata` avant elle seulement, jamais dans la
  requête ni dans le filtre ; `PanelCriteria._shows` (derrière `_showing`) et `_of` disent si leur nombre est cette
  estimation. Un `reltuples` à 0 (une table jamais analysée, PostgreSQL 13 et avant ; le planificateur ne dit jamais 0)
  ne donne aucun chiffre plutôt que « ≈ 0 ». Aucune chaîne nouvelle : « ≈ » est un symbole, comme dans `area_words`.
  Banc `check_pg_estimated_count` sur PostGIS : 9/9 sous QGIS LTR et 3.22 (`reltuples` 195 pour 200 lignes, une
  requête comptée 200 sans « ≈ » ; 3.22 donne déjà la supposition du planificateur pour une table filtrée). Deux
  relectures Opus (onze constats, puis trois sur les corrections), corrigés ou laissés ci-dessous.
- **#171** (l'outil `set_widget` de l'agent, la suite du 6e) : l'agent change un widget d'un panneau à sa place,
  comme son formulaire, au lieu de le retirer puis de le refaire en bas de son panneau, sans rien de choisi. Un
  `title` seul le renomme (rien n'est relu ni redit) ; le reste le refait depuis tout ce que prend `create_widget`
  (`kind` et `layer` requis, un refus dit ce qui manque), par l'enregistrement du formulaire
  (`ModulesController.save_widget(..., worth, said)`) : l'id, la place, la taille, le pli, l'icône, la carte (sauf
  `options.card`), le titre affiché ou non, son allure (« List » ou côte à côte) tant que le type reste et, sur le
  même champ, ce qu'il a choisi restent ; ce que l'agent donne
  gagne sur ce que le widget gardait (`said` : le mode et l'expression d'une liste ensemble, une ressemblance, la
  place d'une coupe) ; le titre reste tant que le widget montre la même chose (le champ tel que la couche l'écrit, le
  type, l'agrégat, les expressions) ; un champ déjà lu n'est pas redemandé (`worth`), un autre, ou un widget sans
  champ, est refusé comme par `create_widget`. Le choix dessiné sur la carte n'est pas un widget à changer ; un dock
  qui n'enregistrerait pas fait échouer l'appel. Câblé comme les autres outils des panneaux : catalogue (propriétés
  partagées avec `create_widget`, aucune valeur par défaut, sinon un titre seul ne renommerait plus), famille, index
  (borne relevée à 5 750), recettes, annulation du tour, préoffre (une règle `widget_change` qui lit les mots entre
  le verbe et « widget », ni « et », ni « crée », ni « into a widget » ; plus dans `panel_widget`, où son poids chassait
  le style d'une demande de création), libellé « Widget: {} » réutilisé
  (aucune chaîne nouvelle), skill modules (resserré sous les 9 000 caractères : à 9 187 il était écarté), AGENT_MODE,
  simulation du banc d'évaluation, banc `check_modules_workflow` (6 contrôles). Corrigé au passage, pour le
  formulaire aussi : une liste « Expression » modifiée gardait son mode sans son expression (elle ne filtrait plus
  rien) ; des valeurs relues perdaient « segments ». Trois relectures Opus, leurs constats corrigés ou laissés
  ci-dessous. **À confirmer par Simon** (pris par défaut en autopilot) : un outil à part plutôt qu'un `create_widget`
  étendu (1 999 caractères sur 2 000) ; « titre seul = renommer, sinon le widget entier » plutôt qu'un changement
  partiel ; le titre gardé seulement quand le widget montre la même chose. **Gardé par Simon le 24/12/2026.**
- **#173** (les quatre suites du 6f, et le contrôle rouge de `check_panels_window`) : sous le nom d'un en-tête trop
  étroit, les boutons de la marge passent sur autant de lignes qu'il faut (`ActionMargin.wrap`, une rangée de la page
  chacune, 22 + 2 px ; sur une ligne, son layout comme avant, sinon placés à la main, en miroir à droite à gauche) ;
  aucun n'est plus coupé. La page qui sort de la vue ou y revient (Relations, la fenêtre cachée, réduite, rendue) place
  les marges aussitôt (`PanelsWindow._seen`, `ModulesController.view_changed`), avant la remise en page, et non plus au
  tour suivant du statut, qui attend la fin d'une opération ; `PanelActions.holder` donne aussi la marge d'un duo à la
  moitié du dock quand c'est la moitié du haut qui explore et que la fenêtre la tient sans la montrer
  (`ModuleTab.hidden_by_window`, sur la page comme en colonnes, jamais à une moitié sans widget). Une opération
  commencée pendant l'édition de la page garde la marge grisée après « Terminé » (`ActionMargin.set_busy` / `busy`,
  `LayoutEditor._release` : le gel ne voyait pas un `setEnabled(False)` sur ce qu'il avait déjà grisé). Le banc : le
  contrôle rouge (« (4, []) », rouge aussi avant le 6g) comptait les marges cachées des panneaux qui n'en tiennent pas
  (chaque en-tête garde celle de son panneau) ; il ne compte plus que celles qu'un panneau tient, et la session de la
  page est éprouvée là où des panneaux du haut en tiennent (les duos de `blocks_checks` : grisées, en vue, l'en-tête
  aussi haut, puis actives après « Terminé ») ; `cut()` voit les boutons d'un en-tête hors de ses bords. Aucune chaîne
  nouvelle. Trois relectures Opus : un layout réactivé sur une ligne qui ne replaçait rien (More hors de la marge),
  `_fit` non réentrant, `holder` à sens unique et pas en colonnes, `wrap(0)`, l'ordre des minuteries au retour d'une
  fenêtre réduite, corrigés ; le reste ci-dessous. **À confirmer par Simon** (pris par défaut en autopilot) : plusieurs
  lignes sous le nom plutôt que des boutons repliés dans More ou plus petits, ou une largeur minimale d'en-tête dans
  les règles de la grille ; la marge qui passe au dock quand la moitié du haut est cachée par la fenêtre, comme celle
  du bas le faisait déjà ; la session de la page éprouvée sur la page des duos plutôt qu'un panneau du haut ajouté à
  la page de la grille du banc (il en aurait changé la plupart des contrôles). **Gardé par Simon le 24/12/2026.**
- **#176** (ce que les relectures de la #162 avaient laissé) : avec « Filtrer directement », un widget qui choisit
  retiré de son panneau (au dock, ou par l'outil `remove_widget` de l'agent) et une scission faite par l'agent
  (`split_module`) passent par `ask_moved`, comme un déplacement : le panneau qui perd le widget reprend sa condition
  aux couches, ceux qui le reçoivent l'écrivent, en un pas d'Annuler ; avant, elle restait sur les couches. L'ordre
  reste « le panneau quitté d'abord », prouvé par des passes réelles (`test_panel_pass.py`, dans les deux ordres, et
  à côté d'un « — » spatial) : l'ordre du Filtrer de la barre (`apply_plan.pass_order`, celui d'arrivée d'abord)
  perdait la condition déplacée, car il écrit le texte que le panneau quitté tient encore, et la reprise de celui-ci
  l'enlève ; une seconde passe (quitté, arrivée, quitté) a été essayée puis retirée après la deuxième relecture
  (quatorze constats : seconde passe perdue au nouvel essai, deux pas d'Annuler, gestes croisés ou empilés). Un
  panneau qui attend déjà garde sa place dans la file (`_queue`) : le panneau quitté ne repasse plus en fin. Deux
  déplacements croisés dans une même session finissent avec chaque condition sur son panneau (prouvé, sans code). Un
  panneau supprimé dans une session de tous les panneaux puis rendu par son Annuler garde la passe qu'il attendait
  (`_gone`, une pile par id, reconnue au panneau tel qu'il était) ; dans la session d'un seul panneau, ou la session
  finie, l'entrée est jetée. `_remove` oublie aussi le panneau dans `_following`. Aucune chaîne nouvelle, aucune
  description d'outil changée. Trois relectures Opus ; une validation de l'archive (E501, et un F401 de la #174
  retiré ici). **À confirmer par Simon** (pris par défaut en autopilot) : l'agent passe par `ask_moved`, ses passes
  partent donc pendant son tour ; le panneau quitté d'abord plutôt que l'ordre du Filtrer de la barre ; la passe d'un
  panneau supprimé puis rendu n'est gardée que dans une session de tous les panneaux. **Tranché par Simon le
  24/12/2026** : les passes de l'agent attendent la fin de son tour (#188) ; le reste gardé.
- **#178** (ce que les relectures de la #163 avaient laissé, première partie : les comptes de PostgreSQL du bandeau et de
  la carte de Relations, `PanelCriteria`) : une requête SQL filtrée lue trop tard dit son nombre sur la carte comme
  dans le bandeau (son `count(*)` est exact, pas la supposition du planificateur). Le `reltuples` noté d'une table en
  estimatedmetadata reste quand un filtre montre plus (statistiques plus vieilles que ses lignes) et pendant ses
  éditions : aucun total pour ce filtre, « of ≈ N » pour les autres (un fichier exact relit toujours son total). Une
  table que PostgreSQL ne sait pas estimer (`reltuples` -1 depuis PostgreSQL 14 : jamais analysée, vidée par
  TRUNCATE, partitionnée) n'est plus redemandée à chaque tour du bandeau (QGIS ne garde pas -1 ; `_provider_count` :
  30 s sous le même filtre) ; en édition, ses ajouts comptés sur ce -1, ou sur le 0 de PostgreSQL 13, ne font aucun
  nombre ni aucun total noté. Deux contrôles de plus au banc `check_pg_estimated_count` : 11/11 sous LTR et 3.22 (QGIS
  rend -1 deux fois, puis 20 après un `ANALYZE` : il redemande). Aucune chaîne nouvelle. Une relecture Opus et un
  contrôle court : corrigés ou laissés ci-dessous. **À confirmer par Simon** (pris par défaut en autopilot) : garder
  le `reltuples` noté plutôt que le plus grand nombre vu (« 57 of ≈ 300 » après un filtre qui en a montré 310) ;
  30 s sans redemander une table non estimée. **Gardé par Simon le 24/12/2026.**
- **#180** (ce que les relectures de la #163 avaient laissé, deuxième partie : le « ≈ » ailleurs) :
  `feature_count.Estimate`, un entier marqué, que donne `exact_feature_count` pour le `reltuples` d'une table en
  estimatedmetadata sans filtre (aucun nombre pour un `reltuples` 0, ni pour des éditions ajoutées au -1 ou au 0 du
  fournisseur). « ≈ » devant lui dans les couches à filtrer de FILTERING (« ≈ 1 200 shown », « ≈ 1 200 → 12 », le
  total), la bande et la liste d'EXPORTING, le message après Défiltrer ou Rétablir ; `target_matches.left` ne compare
  rien à une estimation (la ligne d'un choix qui garde plus que des statistiques périmées était jetée) et marque ce
  qu'il en tire. Les panneaux comptent un GeoPackage de 100 000 lignes ou plus sans `gpkg_ogr_contents`, ou ne disent
  rien, comme les couches à filtrer (pas un fichier `/vsimem/`) ; la ligne de `gpkg_ogr_contents` est gardée avec le
  fichier, plus relue à chaque compte. Banc `check_pg_estimated_count` 12/12 sous LTR. Aucune chaîne nouvelle. Une
  relecture Opus : le message écrit dans du code mort (`_show_task_completion_message` de l'application n'a pas
  d'appelant ; c'est `FilterResultHandler._count_text`), la bande d'EXPORTING, le fichier rouvert deux fois par
  seconde, `/vsimem/`, une `OSError` corrigés ; le reste ci-dessous. **À confirmer par Simon** (pris par défaut en
  autopilot) : un entier marqué plutôt qu'un drapeau à côté de chaque nombre ; un GeoPackage compté ou sans nombre
  plutôt que « ≈ » devant `MAX(fid) - MIN(fid) + 1` ; un `reltuples` 0 sans nombre partout, comme les panneaux, même
  si depuis PostgreSQL 14 il dit une table analysée et vide. **Gardé par Simon le 24/12/2026.** Le `reltuples` 0 de PostgreSQL 14 seulement si
  des bases le montrent.
- **#181** (ce que les relectures de la #163 avaient laissé, troisième partie : le « ≈ » dans ce que lit l'agent) :
  JSON écrit un `Estimate` comme un nombre ; `tool_executor.bounded_json`, par où passe tout résultat d'outil, met
  `"<clé>_estimated": true` à côté de toute clé finissant par `count` qui en tient un (`feature_count`, `count`…),
  jamais par-dessus une clé du même nom posée par l'outil, sans copier un résultat qui n'en a pas, à 32 niveaux au
  plus. Le résumé du projet écrit « ≈ 1200 features », la carte du chat après `apply_filter` « 12 / ≈ 1,200 », les
  refus d'un graphique et d'un cartogramme « ≈ N » ; le repli `featureCount()` de `features_to_read` est marqué.
  Aucune description d'outil, aucun skill, aucune consigne ne change (l'archive `--cloud` passe sans réexport des
  textes). Aucune chaîne nouvelle à traduire. Une relecture Opus : la clé posée par l'outil écrasée, une copie de
  chaque résultat, la profondeur, la branche morte de `project_summary` corrigés ; le reste ci-dessous. **À confirmer
  par Simon** (pris par défaut en autopilot) : une clé sœur `<clé>_estimated` plutôt qu'un texte « ≈ 1200 » à la
  place du nombre (le modèle compare et additionne des nombres) ; l'API publique REST et MCP laissée (son contrat
  pydantic changerait pour des clients extérieurs). **Gardé par Simon le 24/12/2026.** L'API publique reste ainsi tant que son avenir n'est
  pas fixé.
- **#184** (ce que les relectures de la #176 avaient laissé : `set_widget` et le formulaire ne demandaient pas de
  passe) : avec « Filtrer directement », un widget changé à sa place par son formulaire (`module_editors.commit`) ou
  par les réglages de sa tuile (`save_widget`, `retype_row`) demande la passe de son panneau par `ask_moved`, à la fin
  de la session, comme un widget déplacé ou retiré ; un nom changé ne demande rien (`settings` ne lit que les
  conditions). La demande suit la sauvegarde (`ask_after_save`) : une passe qui ne peut être demandée est journalisée,
  jamais dite comme une sauvegarde ratée. Un panneau n'est qu'une fois dans `_deferred` (le formulaire redemande à
  chaque pause). L'outil `set_widget` de l'agent n'en demande pas (`ask=False`) : elle partirait entre deux appels du
  tour et ferait refuser le suivant (« Wait for the filtering operation… »), tant que les passes de l'agent
  n'attendent pas la fin de son tour (le choix de Simon ci-dessous, au reste de la #176). Aucune chaîne nouvelle,
  aucune description d'outil changée. Trois relectures Opus : des empreintes de « ce que le panneau était avant »
  (au début de la session et avant le premier geste) ont été essayées pour qu'un Discard n'applique pas une valeur
  laissée non appliquée avant la session, puis retirées : la fusion de jumeaux, une passe due hors session, une
  session suivie dans un autre panneau et un id repris devaient chacun les tenir à jour, et chaque oubli rendait une
  passe muette (une condition périmée qui reste sans rien dire, pire qu'une passe en trop). **À confirmer par Simon**
  (pris par défaut en autopilot) : `set_widget` de l'agent sans passe pour l'instant ; la passe en trop laissée plutôt
  que les empreintes. **Tranché par Simon le 24/12/2026** : `set_widget` demande sa passe, retenue jusqu'à la fin du
  tour (#188) ; la passe en trop gardée.
- **#185** (ce que les relectures de la #180 avaient laissé : un premier comptage raté sur un disque froid) : un
  GeoPackage de 100 000 lignes ou plus sans `gpkg_ogr_contents` dont le premier comptage dépasse son budget est compté
  une fois de plus 60 s plus tard (`RETRY_AFTER`, `_Failed(at, tries)`), puis plus tant que le fichier est le même ;
  une table qu'un second essai ne compte pas non plus n'a qu'un essai dans les états suivants de son fichier (`_SLOW`) ;
  `ShownCounts.of` redemande une fois, au même délai, un nombre qui lui manquait (il le gardait par état de la
  couche). Avant, la couche restait sans nombre toute la séance, hors du bandeau, de la carte et des couches à filtrer.
  Une relecture Opus. Aucune chaîne nouvelle.
- **#187** (ce que les relectures de la #178 et de la #180 avaient laissé : un GeoPackage filtré lu trop tard, un gros
  GeoPackage en édition) : un GeoPackage filtré ne dit plus jamais le `featureCount()` de QGIS, qui peut ignorer le
  filtre (le total de la table dit comme ce que garde le filtre). Après une lecture en retard ou coupée, le bandeau et
  la carte de Relations disent le compte fait pour son fichier tel qu'il est (`feature_count.counted_before` : cette
  lecture, ou celle des cibles de FILTERING), sinon aucun nombre ; en édition aucun nombre (changé par la #190), puis il est relu une fois
  enregistré (`_unread` retiré). Une table de 100 000 lignes ou plus sans `gpkg_ogr_contents` en édition dit le compte
  de son fichier plus son tampon (`featureCount()` de la couche moins celui du fournisseur), partout où elle est
  comptée ; aucun nombre en transaction ; le compte de QGIS quand son fournisseur dit moins de 100 000 (il a compté la
  table) ; les gardes d'`exact_feature_count` et de `_provider_count` y envoient toute couche en édition (des
  suppressions sous le seuil). Une couche d'un type de géométrie d'une table mélangée garde le compte de QGIS, qui la
  lit filtre compris (`read_by_qgis`), désormais aussi dans les cibles et pour l'agent ; les options d'une source OGR
  sont lues sans la casse, comme QGIS. Vérifié dans QGIS 3.28, 3.44 et 4.4 (`check_gpkg_feature_count.py`, 62 sur
  62 : en édition QGIS dit 150 001, 130 001 entités ; une table mélangée filtrée, 25 et 25). Deux relectures Opus.
  Aucune chaîne nouvelle.
- **#188** (le choix de Simon du 24/12/2026 sur les passes de l'agent, la voie 1) : avec « Filtrer directement », les
  passes que demandent les outils de l'agent attendent la fin de son tour : un widget retiré, déplacé ou scindé
  (`_ask_passes`), un widget changé à sa place (`set_widget`, qui demande maintenant sa passe), « Filtrer directement »
  allumé (`set_direct`). Le contrôleur les garde dans sa file (`ModulesController._turn_held`) tant qu'un tour est
  ouvert (`begin_turn`, appelé par `TurnCheckpoint.begin` ; hors tour, un banc ou un script qui lance les outils seuls,
  elles partent aussitôt) ; à la fin de la réponse, le moteur ne commite pas tout de suite
  (`ChatEngine._finish` → `TurnCheckpoint.settle`) : les passes partent (`release_turn`), une minuterie regarde
  `passes_pending()` toutes les 100 ms, puis le tour est enregistré avec elles, une minute au plus ; une requête arrêtée
  (Stop, extension déchargée) est enregistrée aussitôt, ses passes partent après. Son Annuler reprend donc leurs filtres et ce que les panneaux ont appliqué. Pendant l'attente le moteur
  reste occupé : un message tapé va dans la file du panneau (`ChatEngine.settling`) et part ensuite. Une passe que
  demande l'utilisateur (un choix, un geste, « Filtrer directement » au dock) part aussitôt, même retenue par l'agent,
  avec celles retenues qui la précèdent dans la file (`_let_go` : l'ordre « le panneau quitté d'abord » tient) ; annuler
  une passe laisse celles de l'agent ; les suiveuses d'une passe qui part partent avec elle. Les recettes, les panneaux proposés, le pont MCP et la carte des
  réglages commitent sans attendre : `commit` relâche ce qui reste (filet), comme avant ; `discard` (le projet se
  ferme) le jette. Scénario ajouté au banc `check_panel_spatial_filter` (`FM_ONLY=turn`, de vraies passes : retenues entre
  deux appels, jouées à la fin, reprises par l'Annuler du tour, rendues par son Rétablir, pour un widget retiré et un
  widget changé). Une relecture Opus, dix-sept constats, corrigés ou laissés ci-dessous. Aucune chaîne nouvelle, aucune
  description d'outil, aucun skill changé.
- **#190** (Q12 du 24/12/2026 : le nombre d'un GeoPackage filtré en édition) : il disait « aucun nombre », il dit le
  compte de son fichier sous le filtre plus son tampon (`feature_count._buffered`, `layer.featureCount()` moins celui
  du fournisseur), partout où il est compté : bandeau, carte de Relations, couches à filtrer, agent. Mesuré dans QGIS
  avant d'être codé (sonde `~/dev/fm-audit-2026-12-23/q12/`) : QGIS montre une entité ajoutée, dans le filtre ou non, et
  encore celle modifiée pour en sortir, jusqu'à l'enregistrement. Aucun nombre en transaction, ni quand le tampon
  enlève plus que le filtre ne garde. Le compte est gardé sans le tampon ; le bandeau relit une fois en entrant en
  édition et une fois par état du fichier (`edited_state`), jamais à chaque tour ; un filtre trop lent pour son budget
  n'est pas relu à chaque entité dessinée (`_SPENT`). Une relecture Opus : le nombre perdu après l'enregistrement quand
  une lecture en retard précédait l'édition, la relecture à chaque édition, un nombre périmé dans `ShownCounts`,
  corrigés. Laissés : une entité cachée par le filtre et supprimée par son id (un script) est ôtée du compte, comme
  dans celui de QGIS ; un GeoPackage `/vsimem/` filtré est relu à chaque tour ; une entité supprimée à la fois dans le
  tampon et par un autre logiciel compte deux fois. Aucune chaîne nouvelle, aucune description d'outil changée.
- **#197** (ce que les relectures de la #176 avaient laissé) : avec « Filtrer directement », un panneau scindé en
  session dont le panneau créé est supprimé avant « Terminé » reprend sa condition aux couches ; elle y restait, sans
  panneau pour la retirer (sa passe n'attendait que les panneaux créés). `split` note dans `_deferred` l'id des
  widgets partis, parmi ceux que le panneau avait au début de la session, et la passe part à la fin si l'un d'eux n'a
  pas été rendu par Annuler ou Abandonner. Un widget qui revient autrement (rendu à la main, ou un neuf qui reprend
  l'id) laisse la passe demandée, sauf si le panneau tient de nouveau ce qu'il a appliqué ou finit la session avec les
  réglages du début ; un widget rendu puis retiré n'est plus de la scission (`_rows_changed`). Une passe due avant la
  session n'est plus perdue quand le panneau est scindé avant qu'elle parte. Versions écartées par trois relectures
  Opus et un tirage de gestes au hasard (320 parcours comparés à `main`) : élargir la garde à la suppression faisait
  filtrer Abandonner quand le panneau tenait une valeur non appliquée ; reconnaître le widget à son id, son genre, sa
  couche et son champ prenait un widget neuf semblable pour celui qui était parti ; comparer toujours aux réglages du
  début perdait la passe d'un choix effacé dans une session d'avant. **Laissés** : un widget déplacé ou rendu à la
  main, puis Abandonner, applique une valeur qu'une session d'avant avait laissée non appliquée (comme avant,
  `ask_moved` : la passe en trop gardée par Simon le 24/12/2026, #184) ; après une scission, un widget neuf avec le
  même id, tout annulé, puis une valeur changée dans la même session : elle est appliquée. Le garde
  `"applied_settings" not in module` d'`ask_moved`, qui ne servait plus, est retiré. Aucune chaîne nouvelle, aucune
  description d'outil changée.
- **#199** (ce que les relectures de la #180 avaient laissé) : le total noté d'un gros GeoPackage est oublié quand son
  fichier, réécrit depuis, n'est plus compté dans son budget (« 57 of 120 000 » pour un fichier qui en tient plus) ;
  pas le `reltuples` noté d'une table PostgreSQL, dit « ≈ ». La branche « Ajouter » de `target_matches.left` sur une
  estimation a son test. Aucune chaîne nouvelle.
- **#203** (ce que les relectures de la #171 avaient laissé) : un choix que l'utilisateur vient de faire dans un
  panneau, encore dans sa pause (400 ms) quand l'agent change un panneau, n'est plus repris par l'Annuler du tour. Il
  était écrit après la photo des panneaux, par sa minuterie ou par l'outil lui-même (`set_widget` vide les tampons des
  onglets). `TurnCheckpoint.begin` le fait maintenant écrire avant (`ModulesController.settle_choices`), pour tous les
  outils des panneaux, et avant de clore l'étape d'avant (écrit entre deux étapes, il n'était dans aucune, et « Revenir
  avant ce pas » laissait le panneau). Seulement ce que retient une minuterie (`RowControl.settle`, à côté de `flush`,
  et le bandeau, dont la distance attend 400 ms aussi) : ni une valeur tapée sans Entrée, ni une poignée d'histogramme
  tenue, ni une liste ouverte, qu'un appel même refusé aurait sinon validées. Trouvé par la relecture et corrigé : ce
  choix se perdait tout de suite, sans aucun Annuler, quand l'agent renommait ce widget, refaisait un filtre spatial
  dont la distance attendait dans le bandeau, ou réglait « Filtrer directement » (`create_module` et `set_module` avec
  `auto` réécrivaient les panneaux lus avant) ; `set_direct(hold=True)` ne vide plus les tampons. Quand le dernier
  widget qui filtrait par lui-même s'en va (`remove_widget`, `set_widget`, `split_module`), la réponse dit que le
  panneau s'ouvre de nouveau avec FILTERING (`UNDER_AGAIN`), comme elle disait l'inverse, sauf là où FILTERING est
  coupé. Au passage, `test_sql_templates_are_formatted` (la garde des modèles SQL sans leur `f`) était rouge sur `main`,
  hors de l'ensemble large, pour des phrases bien remplies ailleurs, dont deux de la #171 : elle est de nouveau verte ;
  et la partie « panneaux » de `check_agent_chat`, jouée seulement avec `FM_ONLY=modules`, l'est aussi dans le banc
  entier.
- **#205** (ce que les relectures de la #173 avaient laissé) : l'outil tenu passe à l'autre moitié du duo avec la
  marge (un panneau replié, la fenêtre cachée ou réduite), et ce qui était attendu le suit maintenant
  (`PanelActions._holds`, le bouton tenu par l'une ou l'autre moitié du duo). L'objet que SAM détoure en quelques
  secondes laissait la marque du clic sur la carte ; un objet d'un nuage distant lu pendant le passage était jeté sans
  un mot, avec le clic qui attendait derrière. Il n'est jeté que si aucune moitié n'est en vue. Ce que dit un clic,
  une zone ou SAM va à la moitié en vue, et part au clic suivant où qu'il soit (`_tell`) : une erreur restait dans la
  moitié cachée, à la place de « Changes to apply ». L'outil passé pendant une opération, toutes les marges grisées,
  n'est plus rangé (`_say` ; un bouton grisé hors opération, ou une session ouverte, le range toujours). Un panneau du
  dock qui prête une ligne à la page n'est plus « hors de vue » quand la fenêtre est cachée (`Board.in_view`) : ses
  chiffres sont lus et sa marge sert. En colonnes, une fenêtre des panneaux réduite est encore « visible » pour Qt et
  gardait la marge du duo : `margin_room` la voit, et la marge passe à la moitié du dock, comme en grille.
  `PanelsWindow._seen_now` ne tait plus que la `RuntimeError` d'un panneau qui s'en va ; le reste est un avertissement
  du journal. Aucune chaîne nouvelle. Au passage, `test_panels_blocks_qt.py` était rouge depuis la #203 (son faux
  contrôleur n'avait pas `_flush_bands`) : l'ensemble large ne le jouait pas, tout `tests/unit/ui/widgets` est à jouer.
- **#207** (ce que les relectures de la #178 avaient laissé) : une vue PostgreSQL en estimatedmetadata et sans filtre
  ne dit plus de nombre (`feature_count.may_be_view`), sur la carte de Relations, dans le bandeau et son « of ≈ N »,
  les couches à filtrer, EXPORTING, un chiffre qui compte dans un panneau, et ce que lit l'agent. PostgreSQL ne garde
  aucun nombre pour une vue : QGIS dit alors le « Plan Rows » d'un `EXPLAIN`, comme pour un filtre. Mesuré sur un
  PostGIS jetable le 25/12/2026 : 125 pour 168 099 entités (un `EXISTS` spatial), 1 500 pour 100 000 (une fonction sur
  une colonne), 1 270 pour une table vide jamais analysée ; juste seulement pour une vue qui reprend une table telle
  quelle. `pg_class` est interrogée une fois par relation et par session, par la connexion de QGIS (comme
  `server_encoding`), jamais pour une couche invalide ; une connexion qui ne répond pas n'est réessayée que 60 s plus
  tard, quelles que soient ses couches, et rien n'y a de nombre entre-temps (la supposition dite une fois restait dans
  le « of ≈ N » et dans les couches à filtrer). Une table et une vue
  matérialisée gardent leur `reltuples` ; une vue filtrée est lue dans son budget, comme une table. La limite de lecture
  d'un graphique ou d'un cartogramme garde la supposition, dite « ≈ » (`features_to_read`). Aucune chaîne nouvelle,
  aucune description d'outil changée. **À confirmer par Simon** (pris par défaut en autopilot) : aucun nombre plutôt
  que « ≈ N », même pour les vues simples où il était juste ; une petite question de plus au serveur par relation.
- **#208** (ce que les relectures de la #181 avaient laissé) : un chiffre de panneau qui compte une table PostgreSQL
  en estimatedmetadata dit « ≈ 300 000 ». `agent_widgets._cheap_count` en faisait un `float`, qui perdait la marque.
  Ce chiffre se montre quand la lecture commune du duo (`facets`) ne compte pas la table : trop grosse (500 000
  entités pour la première couche, 300 000 en tout ensuite), portée « Entire filtered layer », ou filtre spatial actif
  dans le duo ; une petite table peut donc dire « 200 », puis « ≈ 195 ». `row_controls.number_text`, par où passe tout
  chiffre des panneaux, écrit le « ≈ » d'un nombre marqué ; un chiffre « par » fait d'une estimation l'est aussi
  (`feature_count.EstimatedRatio`). La marque reste dans le chiffre gardé d'un regard à l'autre. L'historique la dit
  aussi, après Défiltrer (`history_timeline._entry_count`). Deux contrôles de plus au banc `check_pg_estimated_count`.
  Aucune chaîne nouvelle, aucune description d'outil changée.
- **#210** (ce que la relecture de la #207 avait trouvé) : une limite de lecture ne se fie plus à ce que PostgreSQL
  devine (125 pour les 168 099 entités d'une vue). `feature_count.count_up_to(couche, limite)` lit les identifiants
  jusqu'à la limite plus un, pour une vue, un filtre, une table jamais analysée ou qui a grandi depuis ; une table dont
  `reltuples` dépasse déjà la limite n'est pas lue. Il garde les lectures du fil de l'interface que rien d'autre ne
  borne : les classes graduées, la source de l'agent gardée en mémoire, la copie en mémoire de la marge, la sélection
  (« Select ») d'une expression d'EXPLORING qui lit toute sa couche, le guide de `segment_objects`, un lien deviné
  relu avant d'être écrit. La liste par nom d'un filtre spatial et les valeurs d'un lien deviné bornent leur lecture
  elle-même (`setLimit`, `uniqueValues`). Une supposition trop haute n'y refuse plus un filtre qui garde peu, et la source
  de l'agent, la copie de la marge et le guide ne prennent plus un GeoPackage filtré pour sa table entière (compté en
  une seconde au plus ; pour la source et la copie, seulement quand sa table dépasse la limite). Les nombres dits sans
  lire la couche (info-bulle du badge du moteur, historique) passent par `feature_count.told_count` : « ≈ » pour une
  table estimée, aucun nombre pour une supposition. « {count} features are too many » dit « > 100 000 » quand le
  compte s'est arrêté à la limite. Onze contrôles de plus au banc `check_pg_estimated_count`. Aucune chaîne nouvelle,
  aucune description d'outil changée.
- **#211** (ce que les relectures de la #184 avaient laissé) : une session rend aussi les widgets que d'autres
  panneaux prêtent à ceux qu'elle édite. Annuler, Rétablir et Abandonner remettent leurs réglages, ou le widget
  retiré, à sa place avec la zone dessinée partie avec lui (`LayoutEditor._lent_back`), et `changed()` les compte
  (`_session_lent`) : Abandonner demande. Le reste du panneau qui prête est vivant et garde ce qui y change
  (`_carry_live_changes`), y compris le choix qu'un de ses graphiques applique pendant la session. Ouvrir la session à
  tous les panneaux (`widen`) ou la suivre dans le panneau qui prête (`_follow_editing`) ne prend plus ces changements
  pour l'état de départ. La passe due par un panneau dont Abandonner rendrait quelque chose attend la fin de la
  session (`LayoutEditor.gives_back`, `ModulesController._in_session`) : panneau édité, panneau quitté par une session
  qui a suivi un widget, ou prêteur d'un widget, même retiré depuis. Elle partait tout de suite, et après Abandonner
  les couches ne correspondaient plus au panneau. Celles demandées après elle attendent derrière elle. Contrôles
  ajoutés au banc `check_panel_inline_edit`. Aucune chaîne nouvelle, aucune description d'outil changée.
- **#218** (ce que la relecture de la #185 avait laissé) : le total d'une couche GeoPackage filtrée (« 57 sur 280 »)
  est compté dans son fichier, ouvert en lecture seule (`feature_count.count_table`, `PanelCriteria._total`), et non
  plus par une seconde couche ouverte dessus en écriture. Raté sur un disque froid, il est redemandé une minute plus tard, ou dit dès qu'une autre couche a
  fait compter la même table ; il restait absent tant que la couche gardait ce filtre. Les tables qui ont échoué
  ensemble ne refont plus leur essai au même tour du bandeau : compter des tables y prend `TABLE_BUDGET` par seconde
  au plus, à une table près (`PanelCriteria._may_try`). Un échec a sa place à part (`_FAILED`, une par table, à la
  place de `_SLOW`) : les comptes des filtres ne l'évincent plus. Une table trop longue même sur un disque chaud n'est
  relue que si son fichier change, une minute après l'essai d'avant au plus tôt (seul le premier changement après un
  premier échec la fait relire tout de suite) : un fichier écrit sans cesse par un autre programme la faisait relire à
  chaque tour. Coupée, une table de moins de 100 000 lignes dit le nombre que GDAL tient dans `gpkg_ogr_contents`.
  Un journal `-wal` vide ne compte plus comme un autre état du fichier : notre lecture en crée un. Contrôles ajoutés au banc `check_gpkg_feature_count`. Aucune chaîne nouvelle, aucune
  description d'outil changée.
- **#220** (ce que les relectures de la #187 avaient laissé) : une couche GeoPackage filtrée dont la lecture dépasse
  0,3 s mais aboutit retrouve son nombre après une écriture de son fichier par une autre couche ou un autre programme. Il
  disparaissait jusqu'au changement de son filtre. Elle est relue une minute après la lecture d'avant
  (`PanelCriteria._left`) ; ces relectures, que personne n'attend, se font une par une, la couche qui attend depuis le
  plus longtemps d'abord, et laissent passer entre elles 30 fois le temps qu'elles prennent (`_turn`, `LATE_SHARE`) :
  dix couches d'un même fichier ne sont pas relues au même tour. Commencer à éditer,
  ou revenir à l'état d'avant sans enregistrer, ne relit plus le fichier : son état n'a pas changé, le compte gardé et
  les éditions suffisent (`feature_count.file_state`, `was_read`). Un enregistrement que le bandeau a vu venir (la couche
  était en édition au tour d'avant) fait relire tout de suite, comme avant. Mesuré dans QGIS 3.44 et 4.4, deux couches du
  fichier étant ouvertes : ni ces éditions, ni un filtre posé sur l'autre couche ne changent le fichier, contrairement à
  ce que la #187 craignait. Un GeoPackage de `/vsimem/` de 100 000 lignes ou plus dit le compte de GDAL
  (`feature_count._count_in_memory`), au lieu de `MAX(fid) - MIN(fid) + 1` ; filtré ou non, son nombre est gardé 30 s, dix
  minutes s'il est long à lire, ses éditions ajoutées (`PanelCriteria._memory_count`), au lieu d'être relu à chaque tour :
  écrit par une autre couche entre-temps, il dit encore l'ancien. Contrôles ajoutés
  au banc `check_gpkg_feature_count`. Aucune chaîne nouvelle, aucune description d'outil changée.
- **#225** (vue par le banc de la #220, déjà sur `main`) : la lecture par lots d'un GeoPackage filtré
  (`feature_count`, `ARROW_FROM`) ne sert qu'à partir de GDAL 3.11.4. Avant, `GetNextArrowArrayAsynchronous()` peut rendre
  un lot qu'un fil remplit encore : 18 comptes faux sur 1 887 sous GDAL 3.10.3 (image QGIS 4.4), et un plantage de QGIS ;
  0 sur 4 004 sous 3.12.2. En dessous, les objets sont lus un par un : juste, plus lent, donc parfois sans nombre.
- **#227** (ce que la relecture de la #188 avait laissé) : dans un tour de plusieurs pas, les passes jouées à sa fin
  comptaient pour le dernier. « Revenir avant ce pas » rendait à une couche le filtre d'un widget qu'un pas d'avant avait
  retiré, sans aucun panneau pour le reprendre. Chaque passe est maintenant rangée au dernier pas qui a changé ce que son
  panneau demande, ou qui a allumé « Filtrer directement » (`adapters/agent/turn_passes.py`, `in_their_steps`) : les pas
  d'après trouvent les couches et les panneaux comme elle les a laissés, lignes qu'elle a écrites comprises. Les panneaux
  dont les passes ont écrit une même couche vont ensemble au dernier de leurs pas ; si un pas suivant a changé cette
  couche aussi, l'a ajoutée ou retirée, au dernier du tour, comme avant. Une passe qu'aucun pas n'a demandée va avec celle
  du panneau que le sien suit (`follows`), sinon avec la dernière de celles qui l'ont été. La page historique revient et
  compare de la même façon : les passes d'un tour, qu'elle trouve aussi dans l'historique de leur panneau, n'ajoutent rien
  à ses pas (`history_timeline._done_since`). `TurnCheckpoint` note pour cela les panneaux et les couches quand les passes
  partent (`_before_passes`), et range au `commit` (`_place_passes`) ; un échec laisse tout au dernier pas, et l'Annuler
  du tour entier ne change pas. L'état du chat dit « Filtrer directement… » pendant l'attente
  (`ChatListener.on_settling`), au lieu de « Réflexion… » sous une réponse déjà lue. Contrôles ajoutés au banc
  `check_panel_spatial_filter` (retour avant le second pas, puis retour en avant). Deux relectures Opus. Aucune chaîne
  nouvelle (celle du bouton, déjà traduite), aucune description d'outil changée.
- **#228** (ce que la #190 avait laissé) : dans un GeoPackage filtré en édition, une entité supprimée que le fichier ne
  donne pas sous le filtre n'est plus ôtée du compte : cachée par le filtre et supprimée par son identifiant (un script,
  une autre extension, une sélection faite par identifiants), ou supprimée aussi du fichier par une autre couche.
  Mesuré sous QGIS 3.28, 3.44 et 4.4 : poser un filtre vide la sélection, donc « Supprimer la sélection » n'y mène pas
  tout seul, comme la #190 le disait. Le fichier est lu par les identifiants supprimés, une fois
  pour eux et pour son état (`feature_count._not_given`, un quart de seconde au plus), et seulement une fois son compte
  connu. « Exact ou rien » : une lecture ratée, trop longue, ou plus de 50 000 entités supprimées ne donnent pas de
  nombre, et l'essai est refait une minute plus tard. Une petite table, que QGIS compte sous son filtre, disait un nombre
  négatif, donc rien, dès que les cachées supprimées dépassaient celles que le filtre garde : elle dit le sien. Les
  couches à filtrer (`edited_state`) retiennent quelles entités sont supprimées, plus seulement combien ; une limite de
  lecture (`count_up_to`) ne passe plus grâce à elles. La couche `/vsimem/`, troisième point laissé, était faite par la
  #220. Contrôles ajoutés au banc `check_gpkg_feature_count`. Une relecture Opus, dix-sept constats, corrigés ou laissés
  plus bas. Aucune chaîne nouvelle, aucune description d'outil changée.
- **#240** (ce que les relectures de la #218 avaient laissé) : le nombre manquant d'une table entière de GeoPackage est
  redemandé par les couches à filtrer à leurs regards, une fois par seconde au plus (`feature_count.counts_table`), et
  `count_table` décide seul quand la table est relue. `ShownCounts` ne le redemandait qu'une fois, une minute après son essai : si le bandeau en avait fait
  un autre entre-temps, parce que le fichier avait été écrit, c'était trop tôt, et la couche restait sans nombre alors
  que le bandeau en disait un. Les nouveaux essais des tables qui ont échoué ont un seul temps pour tous, un quart de
  seconde par seconde (`feature_count.may_try`, à la place de `PanelCriteria._may_try`) : bandeau, carte de Relations,
  couches à filtrer, liste des couches de l'agent et de l'API. Une vue de GeoPackage dont une colonne appelle une
  fonction de GDAL (`ST_Area(geom)`) redit son total : sqlite3 reçoit cette fonction, qui échoue si elle est appelée
  (`feature_count._count_of`). Un compte n'appelle pas celle d'une colonne, il est donc exact ; une vue qui choisit ses
  lignes avec elle n'a pas de nombre. Liste fermée de fonctions simples (`_PLAIN_FUNCTIONS`) : un agrégat
  (`ST_Union(geom)` sans GROUP BY) pris pour une fonction simple compterait 40 lignes pour une. Lire ces vues par GDAL
  a été écarté : l'attente de la première entité ne s'interrompt pas. Contrôles ajoutés au banc
  `check_gpkg_feature_count`. Une relecture Opus : aucun nombre faux sur 85 vues et sept versions de SQLite ; elle a
  trouvé qu'à partir de 65 tables en échec chacune chassait l'échec d'une autre, et toutes étaient relues sans fin
  (`FAILED_KEPT`), et qu'une interruption tombée entre deux requêtes se perdait. Seul le temps des nouveaux essais
  compte dans `may_try` : celui des comptes réussis pouvait ne rien laisser à une table en échec. Aucune chaîne nouvelle,
  aucune description d'outil changée.
- **#241** (ce que la relecture de la #220 avait laissé) : quatre points.
  - Le nombre d'une couche GeoPackage à filtrer est recompté quand son fichier a été écrit par une autre couche ou un
    autre programme (`feature_count.shown_state`, `ShownCounts._written`) ; il restait celui d'avant jusqu'au changement
    du filtre. Personne n'attend ces relectures : la couche comptée depuis le plus longtemps passe d'abord, aucune n'est
    commencée après 0,3 s de comptes dans un regard, chacune a le temps entier d'un premier compte (1 s), et rien n'est relu ensuite
    pendant 30 fois le temps pris. D'ici là l'ancien nombre est dit (choisi : le plus souvent c'est une autre table du
    fichier qui a changé). Le bandeau, pour qui certaines de ces couches sont trop longues à lire, retrouve ainsi leur
    nombre.
  - Une lecture du bandeau qui n'a pas donné de nombre (disque froid, fichier verrouillé) est refaite une fois, une
    minute plus tard, à son tour (`_Late.again`), sauf si le nombre a été compté entre-temps.
  - Un GeoPackage filtré lu à temps, dans un fichier écrit sans cesse, était relu à chaque tour : jusqu'à 0,3 s de chaque
    demi-seconde. Son nombre est gardé 30 fois la durée de sa lecture, 9 s au plus, comme celui de PostgreSQL l'est 30 s
    (choisi) ; pas pendant ses propres éditions, ni après elles : le nombre est oublié quand celui que QGIS compte change
    ou quand la couche passe sans filtre.
  - L'état d'un fichier est demandé une fois par regard (`feature_count.one_look`, `_file_times`), et non trois fois par
    couche : dix couches d'un même fichier sur un disque lent (`/mnt/c`) prenaient 220 ms de chaque demi-seconde, 2,5 ms
    maintenant.
  Contrôles ajoutés au banc `check_gpkg_feature_count`. La relecture a trouvé cinq défauts dans le premier code,
  corrigés avant la fusion, un test pour chacun : un nombre perdu pour de bon après deux essais sur un fichier verrouillé ;
  une relecture écourtée par celles d'avant, qui effaçait un bon nombre ; l'ancien nombre dit jusqu'à 9 s après les
  éditions de la couche ; le second essai dépensé pendant une édition, où rien n'est lu ; l'état d'un fichier partagé avec
  un autre fil. Une seconde relecture, du code ainsi corrigé, en a trouvé cinq autres, corrigés aussi avec leurs tests :
  le compte de QGIS demandé à chaque regard aux couches WFS et aux bases sans filtre (une requête) ; le nombre exact
  d'une couche PostgreSQL longue à lire perdu une fois son filtre annulé puis rétabli (et, défaut plus ancien, ses
  éditions enregistrées) ; des relectures jamais faites quand l'état de nombreux fichiers prend à lui seul 0,3 s ; le
  nombre exact d'une grande table remplacé par celui de ses `fid` quand son fichier n'est plus là ; le second essai
  dépensé par une transaction. Aucune chaîne nouvelle, aucune description d'outil changée.
- **#243** (ce que les relectures de la #227 avaient laissé) : l'Annuler et le Rétablir d'un tour de l'agent rendent les
  panneaux dans leur ordre, onglets compris.
  - L'ordre des onglets est celui de la disposition (`rails` de `ui_layout`), pas celui de la liste des panneaux : un
    glisser d'onglet n'écrit que lui. Un panneau rendu par Annuler revenait donc en dernier onglet, quel que soit son
    rang dans le projet. Le tour note maintenant l'ordre des onglets autour de chacun de ses appels (effet `("tabs", …)`
    de `turn_effects`, `LayoutEditor.tab_order`) et le remet après les panneaux, tous ses pas à la fois (`tabs_back`).
  - Dans la liste, les panneaux étaient remis à leur rang un par un : deux d'entre eux échangeaient leurs places quand un
    troisième manquait encore ou n'était pas encore parti. Ils le sont d'un coup (`panel_layout.back_in_order`, le même
    calcul pour la liste et pour les onglets).
  - Les onglets que l'utilisateur a glissés, pendant le tour ou depuis, gardent leur ordre, et celui qui revient se place
    après celui qu'il suivait ; un panneau qu'il a créé depuis, même sous l'identifiant libéré par une suppression, reste
    à sa place. Rétablir juste après rend les onglets tels qu'Annuler les avait trouvés (`turn_effects._TABS_FOUND`).
  - `set_module` avec `position` déplace l'onglet (il ne changeait que la liste). L'agent lit les panneaux d'un rail dans
    l'ordre de leurs onglets, dans la requête et dans les réponses, et `position` compte dans cette liste
    (`modules_tools.as_shown`) ; ceux de FilterMate ne bougent pas. Les panneaux que `split_module` détache vont après
    celui qu'il scinde, comme sa description le dit : leurs onglets allaient en dernier.
  Contrôles ajoutés au banc `check_panel_spatial_filter` (`FM_ONLY=turn`). Aucune chaîne nouvelle, aucune description
  d'outil changée.
- **#246** (la perte de travail relevée par la #243) : l'Annuler d'un tour de l'agent garde les panneaux que l'utilisateur
  a faits pendant ce tour.
  - Le tour comparait les panneaux de son premier appel à sa fin : ce que l'utilisateur créait, remplissait ou fusionnait
    entre deux appels comptait pour lui, et son Annuler le supprimait sans rien dire. L'enregistreur coupe maintenant à
    chaque intervalle où l'utilisateur a construit quelque chose (`core/modules/turn_panels.py`) : l'effet `("modules", …)`
    en devient plusieurs. À l'Annuler, un panneau qui n'est plus comme l'un d'eux l'avait laissé est à l'utilisateur.
  - Comptent encore pour le tour, comme avant : ce qu'une passe écrit, un choix dans un widget et tout clic dans le panneau
    (replier une carte, trier, « Liste · Carte », la relation, la distance et l'expression d'un filtre spatial, « Shown
    by », les lignes des résultats, un bouton de la marge) ; une clé qu'un clic et un formulaire écrivent tous deux compte
    comme un clic. Les filtres des couches sont repris en bloc : un panneau qui garderait son choix dirait un autre filtre
    que celui de ses couches. Est à l'utilisateur ce qui se fait par un formulaire, un menu ou en édition de la
    disposition.
  - Un panneau changé par les deux reste comme l'utilisateur l'a, et il est nommé (« Changed since, left as is »), une
    seule fois. Changé encore par l'agent ensuite, il revient à ce que l'utilisateur en avait fait.
  - Un widget que l'agent a fait passer d'un panneau à un autre (`split_module`) n'est jamais dans les deux, ni dans aucun :
    quand l'un des deux est à l'utilisateur, ou qu'il a rangé le widget ailleurs, l'autre reste aussi
    (`turn_panels.tied`). Avant, le panneau scindé revenait entier à côté de l'autre. En retour, un panneau que l'agent a
    créé part même si l'utilisateur en a changé un autre, quand aucun widget n'est passé entre eux ; deux panneaux qui ont
    reçu chacun le même compte ne sont pas pris pour une scission.
  - Un lien de duo remis par l'Annuler tombe si l'autre panneau est parti, si l'utilisateur en a fait le duo d'un
    troisième ou s'il l'a mis au-dessus de FILTERING (`turn_panels.linked`) ; et le panneau dont l'utilisateur a supprimé
    le compagnon n'est pas pris pour changé.
  - Rétablir rend les panneaux tels que l'Annuler les avait trouvés, comme il le fait des onglets depuis la #243
    (`turn_effects._panels_back`) : ces règles ne jugent plus que ce qui a changé entre les deux. Rejouées à l'envers,
    elles doublaient un widget que l'agent avait ajouté puis séparé, ou que l'utilisateur avait rangé ailleurs après le
    tour, et changeaient l'ordre des panneaux. De même, ce que l'utilisateur a refait à la main entre Annuler et Rétablir
    est à lui : l'Annuler suivant le garde. La mémoire dit aussi si ces effets sont annulés : après un mouvement refusé
    (disposition en édition, écriture impossible) ou sans effet, l'historique avance quand même, le mouvement inverse n'a
    rien à faire et le suivant fait son travail.
  - Les panneaux sont écrits et le dock rechargé une seule fois par Annuler, quel que soit le nombre de pas ; et
    « Panneaux personnalisés » n'est dit annulé que si le projet a changé.
  - Les passes de fin de tour sont placées dans les pas panneau par panneau (`turn_passes`) : ce que l'utilisateur
    construit pendant qu'elles tournent n'est d'aucun pas.
  Aucune chaîne nouvelle, aucune description d'outil changée.
- **#PRNUM** (la perte relevée par la #246) : un panneau neuf ne prend plus l'identifiant d'un panneau parti.
  - Il prenait le premier libre, donc celui du panneau que l'agent venait de supprimer : l'Annuler du tour gardait le
    neuf, le nommait, et l'autre ne revenait pas. Même perte quand l'agent supprimait un panneau puis en créait un que
    l'utilisateur changeait.
  - Le magasin (`adapters/modules/store.py`) retient les identifiants des panneaux que chaque écriture retire (`retire`,
    `retired`), jusqu'à ce que QGIS s'arrête ou que l'extension soit rechargée. Tout ce qui crée un panneau les passe à
    `model.make_module(…, retired=…)` : « + », la copie, la scission, les duos prêts, les outils de l'agent, sa carte,
    et le tableau de bord de la 5.1 repris en panneau. Un test lit les appels de `adapters/`, `core/` et `ui/` et refuse
    celui qui les oublie (`test_retired_ids_guard.py`) ; un appel détourné (`functools.partial`,
    un autre nom, `retired=()`) lui échapperait.
  - Écartés : un compteur rangé dans le projet (il en changerait le format), et lire l'historique de l'agent depuis la
    création d'un panneau (elle n'a pas à le connaître).
  - Trouvé par la relecture, corrigé ici : un tableau de bord de la 5.1 dont la couche est retrouvée après l'ouverture
    devient un panneau à l'Annuler suivant, qui relit les panneaux ; le Rétablir de la #246 prenait ce panneau pour un
    de ceux du tour et le supprimait, avec son ancienne entrée déjà partie (`turn_effects._panels_back`).
  - De même, l'onglet de ce panneau suffisait à faire dire à l'Annuler qu'il avait remis les onglets, alors qu'il
    laissait ceux de l'utilisateur.
  - Corrigé aussi, plus ancien : l'Annuler laisse dans le projet la place des widgets qu'il retire, pour que le Rétablir
    la retrouve. Le widget ou le panneau que l'utilisateur ajoutait ensuite prenait le même identifiant, et s'affichait
    là où il avait mis celui de l'agent (dans FILTERING, dans un autre panneau). Il s'affiche maintenant dans son
    panneau (`LayoutEditor.modules_changed`).
  - Ce qui change à l'usage : les numéros (`m4`, `m5`), que seul l'agent lit, ont des trous. Les places laissées par un
    Annuler restent dans la disposition du projet jusqu'à ce que leur numéro serve de nouveau : celle du panneau et de
    ses widgets, et seulement si l'utilisateur en a déplacé un entre-temps.
  Aucune chaîne nouvelle, aucune description d'outil changée.
- Réponses de Simon du 23/12/2026 aux « À confirmer » de ce plan jusqu'à la #156 (relevé de la session « Qualité et
  sécurité du codebase », `~/dev/fm-audit-2026-12-23/choix-a-confirmer.md`) : tous gardés, marqués « Gardé par Simon
  le 23/12/2026 » plus haut, sauf « S'ouvre avec ▸ », qui devient « Duo avec ▸ » (au lot du glossaire, avec « réglages »,
  « encart », « tampon », « nuage de points » puis « nuage »), et l'info-bulle d'un widget de la fenêtre qui parle du
  lâcher dans le vide, à corriger. À faire aussi : « Renommer… » au clic droit d'un onglet hors session, la forme
  « Tableau de bord » sur la page « + ». Ces quatre-là sont pris par la session « Qualité et sécurité du codebase »,
  hors des suites ci-dessous.

Suites encore à faire :

- relevés par les relectures de la #176, relus un à un le 24/12/2026 (la #197 en fait deux) et **laissés pour ces
  raisons** : une condition que le panneau quitté garde sur une couche que le « — » de celui d'arrivée remplace est
  perdue jusqu'à sa prochaine passe (« — » remplace le filtre par définition, à toute passe) ; un geste annulé en
  session puis une valeur changée relâche la passe (elle applique une valeur choisie par l'utilisateur ; retirer
  l'entrée à l'Annuler la perdrait au Rétablir) ; `_found_again` compare au panneau tel qu'il était rendu à la
  suppression : un panneau modifié, supprimé, puis Abandonner perd une passe demandée avant la session (il faut ouvrir
  la session dans la seconde qui suit le geste), un id repris remet l'entrée en fin de file ; `follows` / `_filtered`
  et les couches liées (aucun cas concret noté ni trouvé). `remove_widget` par le préfixe de l'id : sans défaut.
- relevés par les relectures de la #163, laissés : l'API publique REST et MCP écrit encore une estimation sans « ≈ »
  (contrat pydantic) ; Oracle et MSSQL en métadonnées estimées (pas de serveur pour vérifier ce que QGIS en dit).
  Pris par défaut en autopilot le 24/12/2026, rien codé, **à confirmer par Simon** : l'API publique reste ainsi.
  **Gardé par Simon le 24/12/2026**, tant que son avenir n'est pas fixé ; Oracle et MSSQL laissés sauf signalement.
  `LayerSummary` et `LayerDetails` (`filtermate_api/accessors/results.py`) sont aussi ce que lit l'agent (`asdict`) :
  un champ `feature_count_estimated` y mettrait une clé de plus sur chaque couche de chaque liste, contre le régime
  de tokens, et un champ posé seulement quand il est vrai changerait le contrat des clients REST et MCP (le serveur
  MCP relaie la réponse REST). Oracle et MSSQL attendent un serveur.
  Faits par la #178 : la requête filtrée lue trop tard, le total noté perdu, `reltuples` -1 redemandé à chaque tour ;
  par la #180 : les cibles de FILTERING, EXPORTING, le message après Défiltrer, le GeoPackage sans
  `gpkg_ogr_contents` ; par la #181 : ce que lit le modèle (résultats d'outils, résumé du projet), la carte du chat,
  les refus d'un graphique et d'un cartogramme.
- relevés par les relectures de la #180, relus un à un le 24/12/2026 (la #199 en fait deux) et **laissés pour ces
  raisons** : « Exclure » qui ne dit rien, ou écrit « ≈ 5 → 400 » avec un `rest` exact (`left` ne compare rien à une
  estimation, gardé par Simon le 24/12/2026) ; depuis PostgreSQL 14, un `reltuples` 0 dit une table analysée et vide,
  laissée sans nombre (seulement si des bases le montrent) ; un `reltuples` 0 suivi d'ajouts enregistrés donne « ≈ 3 »
  (rien ne le distingue d'une table analysée à 3 lignes) ; un `Estimate` dans un `QVariant` de PyQt5 (aucun appelant) ;
  `ShownCounts.of` redemande `pg_class` pour une table à -1 : à un changement du dock seulement (`figures`, la bande
  d'EXPORTING), sauf sous un panneau au-dessus de FILTERING quand une couche à filtrer l'est déjà et qu'une autre, à -1,
  ne l'est pas : deux fois par seconde (`total`), une requête légère. Faits ailleurs : le disque froid (#185), le
  GeoPackage en édition (#187).
- relevés par les relectures de la #197, relus un à un le 26/12/2026 (les deux derniers rejoués) et **laissés pour ces
  raisons** : un widget déplacé ou rendu à la main en session, puis Abandonner ou tout annulé, applique une valeur
  qu'une session d'avant avait laissée non appliquée (`ask_moved` ; **gardé par Simon le 24/12/2026**, #184 : une passe
  en trop plutôt qu'une passe muette) ; après une scission et un widget neuf avec le même id, tout annulé puis une
  valeur changée dans la même session, cette valeur est appliquée à la fin (la même passe en trop) ; un choix effacé
  dans une session d'avant, son widget scindé puis un neuf semblable ajouté avec le même id, ne demande pas de passe :
  le panneau fini est, champ pour champ, celui du début de la session, donc rien ne le distingue d'un panneau où tout
  a été annulé, et là une passe serait de trop. Il dit « Changes to apply · click Filter » avant comme après, et sa
  prochaine passe retire l'ancienne condition ; sans widget neuf, ou avec un neuf d'un autre id, la passe est bien
  demandée. La règle de `split` qui compare aux réglages du début ne vaut que pour un id repris : ne pas l'étendre aux
  déplacements sans rejouer le tirage de gestes au hasard et les passes dues avant la session
  (`~/dev/fm-finish-2026-12-23/q1bench/`, `review_176` et `compare.py`).
- relevés par la relecture de la #199, laissés : l'oubli n'a lieu que si le bandeau voit la couche sans filtre ; un
  fichier réécrit pendant qu'elle est filtrée, ou filtré avant le regard suivant, garde l'ancien total (le lier à
  l'état du fichier le ferait recompter à chaque filtre posé, qui réécrit l'en-tête du GeoPackage) ; pour la même
  raison, un filtre posé sur une autre grosse table du fichier peut faire oublier un total encore juste (un nombre
  manque, aucun n'est faux) ; une fois oublié, chaque filtre différent recompte la table (0,25 s au plus), comme pour
  une couche rencontrée filtrée ; `/vsimem/` note `MAX(fid) - MIN(fid) + 1` ; `_key` ne retire pas un `|subset=` suivi
  de `|geometrytype=` (ordre non vérifié dans QGIS).
- relevés par les relectures de la #178, relus un à un le 25/12/2026 (la #207 en fait un, la #187 un autre, le
  GeoPackage filtré lu trop tard) et **laissés pour ces raisons** : le `count(*)` sans budget d'une requête filtrée lue
  trop tard, et la lecture de ses ids alors que son `featureCount()` est exact (0,3 s au plus mesuré, une fois par
  filtre, QGIS garde le nombre ; toute couche PostgreSQL sans estimatedmetadata est comptée ainsi, et la lecture des ids
  est bornée par le budget là où `count(*)` ne l'est pas) ; jusqu'à 30 s après un `ANALYZE`, un filtre posé entre-temps
  ne dit pas « of ≈ N », et le `reltuples` gardé est trop bas quand un filtre a montré plus (**gardés par Simon le
  24/12/2026**) ; des suppressions enregistrées (300 vers 10) gardent « of ≈ 300 » jusqu'au retrait du filtre (c'est ce
  que dit PostgreSQL jusqu'à son `ANALYZE`, et le « ≈ » le dit) ; `_no_estimate` n'est vidé qu'au changement de projet
  (une entrée ne sert plus après 30 s : aucun effet).
- relevés par les relectures de la #171, laissés pour ces raisons (le choix en attente repris par l'Annuler du tour
  et le panneau qui redevient explorateur sont faits, #203) : un « Objet cliqué » dont l'agent change le moteur
  garde l'objet tracé par l'ancien, comme sur la carte du widget, où le moteur ne vaut que pour le prochain clic
  (« SAM 2.1 outlines the next object clicked ») : à ne pas « corriger » ; un argument vide n'est « non donné » que là
  où le schéma le laisse passer (`kind: ""`, `layer: ""`, `targets: []` restent refusés, le refus dit pourquoi) ; une
  carte nommée qui existe ailleurs ne rapproche pas le widget (comme le formulaire). Attendent un lot qui touche aux
  textes de l'agent, donc un redéploiement du serveur : la simulation du banc d'évaluation, qui remplit toujours
  `display`, ne refuse pas une ligne cachée, ne modélise ni `said` ni le mode, et aucun cas d'évaluation n'appelle
  `set_widget` ; un graphique ou une liste changés dans un panneau sans le mot « widget » trouvent `set_widget` dans
  l'index (use_tools), un tour de plus ; une demande qui change un widget et colore une couche peut perdre le style
  (`create_widget` et `set_widget` offerts ensemble) ; marges serrées : `set_widget` pèse 1 997 caractères sur 2 000
  (ses propriétés sont celles de `create_widget` : un mot de plus dans l'un pèse dans l'autre), le skill modules 8 978
  sur 9 000, l'index des outils 5 721 sur 5 750.
- relevés par la relecture de la #203, laissés : avec « Filtrer directement », la passe d'un choix fait juste avant le
  tour part pendant le tour, dont l'Annuler reprend le filtre et garde le choix : le panneau dit « Changes to apply ·
  click Filter » (de même avant la #203 pour un choix déjà écrit ; relancer la passe après l'Annuler du tour est à
  trancher par Simon) ; l'Annuler d'un tour reprend aussi ce que l'utilisateur choisit **pendant** ce tour dans les
  panneaux (la photo est prise une fois, au premier outil, même refusé), comme les filtres posés pendant le tour ;
  `set_widget` valide encore une valeur en train d'être tapée quand il refait un widget (`_prepared_widget`) ; la clé
  `duo: filtering` des réponses reste là où FILTERING est coupé ; un choix fait pendant une étape qui ne touche pas aux
  panneaux (une note, un style), entre deux qui y touchent, fait laisser le panneau par « Revenir avant ce pas » ; les
  poignées de la coupe d'un nuage et de la ressemblance s'écrivent tenues (leur minuterie le fait déjà).
- relevés par les relectures de la #173, relus un à un le 25/12/2026 (la #205 en fait trois) et **laissés pour ces
  raisons** : le bas voulu, sans place, donne la marge à une moitié du haut même vide (aucun bouton ne se voit dans un
  cas ni dans l'autre, mais l'outil tenu continue de choisir pour le duo : le garder au bas, hors de vue, le ferait
  ranger au clic suivant) ; deux moitiés en colonnes dans une fenêtre réduite gardent l'outil, que la page range au
  premier clic (`_seen`) : réduire la fenêtre pour cliquer sur la carte est un geste qui marche, l'aligner sur la page
  l'ôterait (l'inverse, le permettre aussi sur la page, est à trancher par Simon) ; `_seen` n'est pas appelé quand la
  marge change de place pendant que la page est hors de vue (`Board._enter` / `_leave`, `add` / `take`) : le tour du
  statut la place une fois l'opération finie, et rien n'est à cliquer là d'ici là ; les mesures transitoires (`need()`
  à la largeur supposée d'un en-tête jamais placé, caches des layouts imbriqués) se refont à la mise en page suivante,
  et invalider dans `need()` relancerait la page, qui se refait à chaque LayoutRequest d'un en-tête ; le RTL changé à
  chaud sur plusieurs lignes : rien dans FilterMate ne change le sens de lecture, qui est celui de QGIS, pris à son
  démarrage ; le tiroir ouvert en édition rétrécit les en-têtes, dont la rangée peut gagner une ligne : c'est la règle
  gardée par Simon (plusieurs lignes sous le nom).
- relevés par les relectures de la #205, laissés : fenêtre cachée, la ligne qu'un panneau du dock en vue prête à la page
  est relue avec les siennes, sans être vue (et la coupe d'un nuage prêtée trace sa ligne sur la carte), comme en
  colonnes ; un clic qui attend est encore rejoué quand un outil de QGIS est pris juste avant la fin de la lecture ; un
  objet qui arrive tard efface l'erreur que son panneau disait de lui-même, comme une zone tracée.
- relevés par la relecture de la #207 (la #210 fait les limites, le badge et l'historique), **laissés** : une vue
  recréée en table, ou l'inverse, sous le même nom, garde sa première réponse jusqu'à la fin de la session ; la question
  prend une connexion du même pool que le dessin de la carte, et peut l'attendre une fois ; une relation dont la question
  échoue toujours, sur un serveur qui répond (aucun cas trouvé pour une couche valide), passe la première à chaque essai
  et prive les autres de leur nombre ; dans les couches à filtrer, l'attente du serveur mange la seconde commune, et les
  couches suivantes sont comptées au regard d'après.
- vus en faisant la #210, **laissés** : le zoom sur une couche filtrée (`get_filtered_layer_extent`) et la projection
  proposée par l'agent (`_bounds_in_degrees`) s'arrêtent aux premières entités d'un filtre deviné trop petit ; prendre
  alors l'emprise de la couche serait pire, car avec les métadonnées estimées PostgreSQL donne celle de toute la table,
  sans le filtre (essayé et retiré à la relecture ; une table filtrée au-dessus de 10 000 entités, bien devinée, a déjà
  ce défaut) ; la sélection sur la carte à chaque choix d'un panneau
  (`choice_selection.too_many`, 300 000) se fie encore à la supposition, car compter coûterait à chaque nouveau filtre
  plus que la sélection, que PostgreSQL fait en général lui-même ; le filtre natif qui évalue une expression dans QGIS
  (`native_filter_translation`, un million) le fait dans une tâche, qui s'arrête ; l'avertissement des cibles lentes
  (`_slow_targets`) peut manquer pour une vue ; Zoom et Filtrer d'une expression d'EXPLORING lisent toutes les entités
  qu'elle garde sur le fil de l'interface, quel que soit le format (`exploring_custom_selection`, `features_matching`),
  comme un nom tapé dans la liste d'une très grande couche (`matching_features`) : aucune limite n'y était, en mettre une
  est un choix à faire ; `should_use_async_expression`, écrite pour cela, n'est jamais atteinte (aucun appel ne passe
  `custom_expression`) ; une lecture qui échoue côté serveur ne rend aucune entité, sans erreur, et compte donc 0 : la
  lecture qui suit n'en rend pas non plus ; la preuve d'une clé (`_keys`, `_facts`, `key_of`) se fie à la supposition,
  mais sa lecture est bornée et ne sert qu'à une couche sans clé déclarée ; un graphique, une liste ou des statistiques
  refusent encore une vue sans filtre devinée trop haut (`features_to_read`), leurs lectures étant bornées.
- relevés par les relectures de la #181, relus un à un le 25/12/2026 (la #208 fait le chiffre des panneaux) et
  **laissés pour ces raisons** : un `Estimate` posé seul dans une liste, sans clé, n'est pas marqué (aucun outil n'en
  rend) ; le zip filtré (`filtered_zip`) ne reprend que le compte fait après le filtre, lu sur le serveur ou absent,
  jamais une estimation ; `max(estimation, 0)` reste une estimation, comme il faut ; une conversation d'avant la #181
  garde ce que l'outil avait dit alors ; le serveur MCP autonome et l'API REST (**gardé ainsi par Simon le
  24/12/2026**, voir la #163).

- relevés par les relectures de la #184, relus un à un le 25/12/2026 (la #211 fait la passe relâchée en pleine
  session et le widget prêté) et **laissés pour ces raisons** : un Discard, ou un Done qui rend le panneau tel qu'il
  était, applique une valeur que le panneau tenait sans l'avoir appliquée avant la session (un choix dont une session
  ouverte pendant la pause a jeté la passe, une passe annulée), de même après une scission puis le formulaire du panneau
  scindé (**gardé par Simon le 24/12/2026** : une passe en trop plutôt qu'une passe muette) ; pour un filtre spatial,
  `settings` compte l'`expression` d'étiquette et le `mode`, donc une passe peut réécrire le même filtre, sans effet
  visible (cette empreinte est rangée dans les projets, `applied_settings` : la changer y ferait passer pour modifiés des
  panneaux déjà appliqués) ; `ModulesController.move_row` de A vers B dans une session de B : inatteignable (un onglet
  que l'éditeur de disposition tient refuse le glisser, `ModuleTab.accepts_row`, le rail passe par l'éditeur, et la
  carte des relations finit d'abord la session). **À trancher par Simon** : un widget neuf qui porte déjà une condition
  à sa première sauvegarde (un filtre spatial par expression, un widget que l'agent crée avec un choix) ne demande pas
  de passe dans un panneau qui filtre directement ; il attend le prochain choix.
- vus en faisant la #211, **laissés** : pendant une session, un choix fait dans un panneau vivant qui doit déjà une
  passe (quitté par la session, ou prêteur) attend la fin avec elle ; fait dans un prêteur qui n'en doit pas, il est
  gardé sans être appliqué, comme avant : cliquer Filtrer, ou choisir encore ; un choix fait dans le panneau quitté,
  qui ne doit rien, écrit tout le panneau, donc aussi une valeur changée pendant la session, qu'Abandonner reprend
  ensuite ; le panneau qui prête un widget peut filtrer, annuler ou rétablir son filtre par ses boutons pendant la
  session de celui qui le montre : après Abandonner, la valeur du widget prêté est celle du début, et les couches
  gardent le filtre demandé jusqu'à la prochaine passe ; retirer un « Objets semblables » prêté efface le choix que
  « Garder ceux d'à côté » avait fait dans un autre widget du panneau qui prête, et Abandonner ne rend pas ce choix ; un
  choix sur la carte ou une zone, fait pendant la session dans un panneau vivant dont un widget vient d'être retiré,
  prend l'identifiant libéré (`new_row_id`), et Abandonner ne rend plus ce widget ; le type et la hauteur d'un widget
  prêté ne changent toujours pas depuis le panneau qui le montre (`_edited_row`), alors que la session saurait
  maintenant les rendre.

- relevés par la relecture de la #185, relus un à un le 25/12/2026 (la #218 en fait trois) et **laissés pour ces
  raisons** : `ShownCounts.BUDGET` peut être dépassé d'un `TABLE_BUDGET` (un quart de seconde au plus, une fois par
  regard, plutôt que laisser la table sans nombre jusqu'au regard suivant ; écrit dans le code) ; `_CACHE`, `_FAILED`
  et `_table_seconds` ne sont pas protégés pour plusieurs fils (aucun appelant hors du fil principal trouvé) ; les
  premiers essais de plusieurs tables froides restent faits au même tour (une fois par fichier : les espacer ferait
  venir les nombres l'un après l'autre à l'ouverture d'un projet).
- relevés par les relectures de la #218, relus un à un le 26/12/2026 (la #240 en fait trois) et **laissés pour ces
  raisons** : après deux échecs, un nouvel état du fichier attend jusqu'à une minute, même si l'utilisateur vient de
  retirer son filtre (c'est ce qui borne un fichier écrit sans cesse ; depuis la #240, le nombre vient ensuite tout seul) ;
  les autres lectures sans le filtre (moteurs, `target_counts`) ouvrent encore une seconde couche en écriture
  (`source_refusal.unfiltered_copy`) : mesuré le 25/12/2026 dans QGIS, la couche du projet étant ouverte, cela ne change
  pas le fichier, et ces lectures ont besoin des entités, pas d'un nombre ; le nombre manquant d'une couche **filtrée**
  n'est toujours redemandé qu'une fois (chaque essai peut prendre une seconde de l'interface).
- relevés par la relecture de la #240, relus un à un le 26/12/2026 et **laissés pour ces raisons** : la liste des
  couches de l'agent et celle de l'API ne refont qu'un quart de seconde de nouveaux essais par appel, les autres tables
  en échec y restent sans nombre jusqu'à l'appel suivant (choisi : elles n'en avaient pas avant, et `describe_layer`
  compte la sienne) ; dans une transaction, la table est lue alors que le nombre n'est pas dit (il faut savoir si GDAL
  le tient, et c'est fait une fois par état du fichier) ; une grande couche dont le fichier a disparu garde le compte de
  QGIS, `MAX(fid) - MIN(fid) + 1` (rien ne peut plus être lu pour dire mieux) ; une vue dont la colonne calculée est lue
  quand même (GROUP BY ; LIMIT et UNION ALL avant SQLite 3.42) n'a pas de nombre (« exact ou rien »).
- relevés par la relecture de la #188, relus un à un le 25/12/2026 (la #227 en fait deux) et **laissés pour ces
  raisons** : l'agent lit et annonce l'état d'avant ses passes, et un filtre qu'il pose après la demande passe avant la
  passe (c'est la voie 1 choisie par Simon ; le lui signaler dans le résultat de l'outil est à confirmer) ; un Stop, ou la
  minute écoulée, pendant qu'une passe tourne enregistre le tour au milieu d'elle, son Annuler dit alors « changé
  depuis » (attendre après un Stop serait ne pas s'arrêter) ; un Stop pendant l'attente finit la requête comme faite
  (elle l'est : la réponse est arrivée) ; une passe que l'utilisateur demande pendant l'attente la prolonge et entre dans
  le tour (la séparer demanderait d'enregistrer le tour avant ses propres passes) ; un seul `_turn_open` pour tous les
  `TurnCheckpoint` (jamais deux à la fois : `chat_busy`, `_mcp.busy`).
- relevés par les relectures de la #227, relus un à un le 26/12/2026 (la #243 en fait un) et **laissés pour ces
  raisons** : quand deux pas ont changé ce que demande un même panneau, sa passe compte pour le second : « revenir
  avant » celui-ci rend le panneau comme le premier l'avait laissé, avec son ancien filtre et « à appliquer », jusqu'à sa
  prochaine passe, et il en va de même des panneaux qui écrivent une même couche, et d'une couche qu'un pas suivant a
  filtrée aussi (relancer la passe tout seul est **à confirmer** par Simon) ; une opération du dock au milieu du tour ne
  connaît pas les passes (il faut agir au dock pendant la réponse ; panneaux et couches restent d'accord entre eux, sauf
  si cette opération a écrit la même couche) ; un panneau créé par une scission puis supprimé avant sa passe ne la joue
  pas : il n'en a pas besoin, celle du panneau scindé retire la condition (vérifié, un test) ; une couche que l'agent
  défiltre (`clear_filters`) n'est plus annoncée filtrée par son panneau, qui dit « Les couches ne portent plus ce
  filtre » (vérifié au banc) : seul son bouton Défiltrer reste allumé, et il sert, il remet le panneau au net.
- relevés par les relectures de la #243 (la #246 fait le premier, le panneau créé pendant un tour), laissés : un glisser
  d'onglet dans une rangée garde toute cette rangée comme l'utilisateur l'a mise, même les onglets qu'il n'a pas touchés
  (deviner lesquels remettre déplacerait les siens) ; quand le tour a aussi changé un panneau, l'ordre gardé n'est pas dit
  à part (il y faudrait une phrase nouvelle, pour ce que l'utilisateur vient de faire) ; `position` n'agit ni sur l'ordre
  dans un dock détaché, ni dans la fenêtre des panneaux, ni sur la moitié du bas d'un duo, que la rangée place selon celle
  du haut ; un panneau détaché que l'agent supprime revient dans le dock (`panels`, `rows` et `window` de la disposition ne
  sont pas remis) ; une scission ou une fusion faite dans le dock met l'onglet nouveau en dernier.
- relevés par la #246 (la #PRNUM fait le premier, l'identifiant repris), laissés : est nommé pour rien un panneau où
  l'utilisateur a fait un choix puis changé le titre sans que l'agent y touche (rien ne dit qui a fait un choix). Une
  couche revenue sous un autre identifiant est réécrite par le premier clic (`ModuleTab.choices`) : son panneau passe
  pour changé par l'utilisateur, et il est nommé. Un choix fait dans un panneau pendant une étape qui n'en écrit aucun
  (un zoom) n'est d'aucune étape : « revenir avant » laisse ce panneau et le nomme, là où l'Annuler du tour le reprend.
  Une suite met un widget en double, comme avant : le tour supprime un panneau, « revenir avant l'étape » le rend,
  l'utilisateur le fusionne dans un autre, annule le retour puis le tour (la mémoire est par opération, celle du tour ne
  sait rien de la fusion). Deux suites très rares, lues par la relecture : un « revenir avant l'étape » dont l'Annuler
  est refusé, puis un nouveau tour qui le sort de l'historique : le panneau de cette étape ne revient plus par l'Annuler
  puis le Rétablir du premier tour ; et un « revenir avant l'étape » qui n'a changé que l'ordre des panneaux n'est pas
  rangé dans l'historique, le demander de nouveau ne fait alors rien.
- relevés par la relecture de la #PRNUM, laissés : dans un projet qui a déjà ses 100 panneaux, un tour qui en supprime
  un et change un autre, puis un panneau créé par l'utilisateur : l'Annuler ne rend rien, faute de place, et le dit (il
  défaisait au moins le changement) ; la place de la poignée du dock d'un panneau que l'Annuler retire reste dans les
  réglages de QGIS (`stack_room`) ; un tableau de bord de la 5.1 converti à l'ouverture d'un projet peut encore prendre
  une place laissée sous son identifiant (il faut un projet de la 5.1, sa couche retrouvée plus tard et cette place) ;
  un script qui efface l'entrée des panneaux du projet n'est pas vu par le magasin.
- relevés par les relectures de la #187, relus un à un le 25/12/2026 (la #220 en fait quatre) et **laissés pour ces
  raisons** : un filtre `SELECT` / `WITH`, `UNION` ou `random()` ne dit pas de nombre dans le bandeau (comme dans les
  couches à filtrer : le compter comme QGIS le lit n'est pas sûr) ; un GeoPackage non local (`/vsizip/`, `/vsicurl/`)
  dit le compte de QGIS sans filtre, et rien avec ; en transaction, une table de 100 000 lignes ou plus ouvre son
  fichier pour savoir si `gpkg_ogr_contents` la compte (une fois par état du fichier, un échec étant retenu depuis la
  #185) ; `ShownCounts.of` ne prolonge pas son budget de `table_seconds()` (un quart de seconde au plus, comme pour la
  #185) ; un comptage fait pendant `commitChanges` verrait les suppressions deux fois (aucun chemin trouvé : le bandeau
  passe par une minuterie).
- relevés par la relecture de la #220, relus un à un le 26/12/2026 (la #241 en fait quatre) et **laissés pour ces
  raisons** : une édition commencée et enregistrée entre deux tours (une demi-seconde, donc un script) attend la minute
  dans le bandeau quand la couche est longue à lire : rien ne la distingue de l'écriture d'un autre programme ; un compte
  chassé du cache par 64 autres entre deux tours n'est pas refait pour une telle couche : il faudrait plus de 64 couches
  filtrées comptées à la fois, et une clé tient tout le texte du filtre, donc un cache plus grand peut peser lourd.
- relevés par la relecture de la #241, relus un à un le 26/12/2026 et **laissés pour ces raisons** : aucun regard n'est
  programmé pour les couches à filtrer, il s'en fait un quand la liste s'ouvre et à chaque changement qu'elle suit ;
  avec plusieurs couches longues d'un même fichier, certaines gardent donc l'ancien nombre jusqu'au regard suivant (un
  minuteur relirait des fichiers que personne ne regarde, et la première couche attend un regard elle aussi) ;
  `ShownCounts._next` n'est pas remis à zéro au changement de projet, sans effet : une couche nouvelle est comptée sans
  l'attendre ; des attributs changés et enregistrés par un script entre deux tours, sans que le compte de QGIS change,
  laissent l'ancien nombre 9 s au plus dans le bandeau (rien ne les distingue d'une écriture d'un autre programme) ; une
  grande table sans filtre dont le GeoPackage tient le compte (`gpkg_ogr_contents`) dit celui de QGIS, comme sa liste
  des couches, pas celui relu ; un regard peut durer 1,3 s, une relecture commencée à 0,29 s ayant sa seconde entière
  (voulu : écourtée, elle perdait un bon nombre).
- relevés par la relecture de la #228, relus un à un le 26/12/2026 et **laissés pour ces raisons** : les couches que
  QGIS compte lui-même (une géométrie d'une table qui en mêle, Shapefile, SpatiaLite, PostgreSQL filtrés) ôtent encore
  une entité cachée supprimée, comme QGIS (il faut un script ou une autre extension : poser un filtre vide la sélection)
  ; une table entière de 100 000 lignes ou plus dont une autre couche a supprimé la même entité la compte encore deux
  fois (deux couches de cette table, toutes deux en édition, la même entité supprimée dans chacune) ; dans `/vsimem/`,
  dont l'état ne se lit pas, ce cas attend que QGIS dise un autre nombre (un fichier en mémoire, fait par un script) ;
  chaque suppression vue rouvre le fichier une fois (quelques millisecondes sur un disque local, à revoir si un disque
  réseau s'en ressent).

## Hors de ce lot

- Le palier C de Relations ; la modification des relations du projet.
- Des outils de l'agent pour ranger la fenêtre (décision du 13/12 : pas de mode « dashboard » de l'agent).
- Plusieurs pages de tableau de bord ; un même panneau dans le dock et dans la fenêtre.

## Vérification, pour chaque PR

Règles de travail du prompt (`2026-12-21-suite-des-developpements-prompt.md`) : tests unitaires par
`finish/ut.sh` sous Qt5 et Qt6, `flake8`, bancs sans écran sous le verrou commun, puis le zip validé avant la
fusion. Toute chaîne visible passe par les 34 catalogues ; Qt5 et Qt6.
