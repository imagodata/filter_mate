# Prompt : suite des développements des panneaux (après le 21/12/2026)

Ce fichier est un prompt. Pour reprendre le travail, ouvrir une session Claude Code dans le dépôt et écrire :
« Lis `docs/superpowers/plans/2026-12-21-suite-des-developpements-prompt.md` et fais le lot N. » Le lot 6 est fait ;
pour ses suites : « … et reprends les suites du lot 6 » (voir sa section : la suite suivante y est nommée).
Un lot par session, sauf si Simon demande d'enchaîner (il l'a fait pour les lots 1 et 2) ; le mettre à jour à la
fin de chaque lot (section « État »).

**Prompt de reprise des suites du lot 6 (au 26/12/2026, après la #PRNUM)**, à coller tel
quel dans une session neuve :

```
Lis docs/superpowers/plans/2026-12-21-suite-des-developpements-prompt.md et reprends les suites du lot 6.

Le lot 6 est fait (6a à 6g, #117 à #151) et ses suites sont fusionnées de la #153 à la #160, puis la #162 (un
widget déplacé relance les passes), la #163 (« ≈ » devant ce que PostgreSQL estime), la #171 (l'outil set_widget
de l'agent), la #173 (les suites du 6f), la #176 (un widget retiré et une scission de l'agent relancent les
passes), la #178 (les comptes de PostgreSQL du bandeau et de la carte), la #180 (« ≈ » dans les cibles et
EXPORTING), la #181 (« ≈ » dans ce que lit l'agent), la #184 (un widget changé par son formulaire ou sa tuile
relance la passe), la #185 (un comptage raté sur un disque froid est refait), la #187 (un GeoPackage filtré ne dit
plus le compte de QGIS ; une grosse table en édition ajoute son tampon au compte de son fichier), la #188 (les
passes que demande l'agent attendent la fin de son tour, son Annuler les reprend), la #190 (un GeoPackage filtré
en édition dit son nombre), la #197 (un panneau scindé reprend la condition d'un panneau créé puis supprimé), la
#199 (l'ancien total d'un GeoPackage réécrit n'est plus dit), la #203 (l'Annuler d'un tour de l'agent garde le
choix fait juste avant), la #205 (l'objet attendu suit l'outil qui passe à l'autre moitié d'un duo), la #207
(une vue PostgreSQL sans filtre ne dit plus de nombre), la #208 (« ≈ » dans les chiffres des panneaux et dans
l'historique), la #210 (une limite de lecture ne se fie plus à ce que PostgreSQL devine), la #211 (une session
rend aussi les widgets prêtés à ses panneaux), la #218 (le total d'une couche filtrée, raté sur un disque froid,
est redemandé), la #220 (le compte d'une couche longue à lire revient quand son fichier a été réécrit), la #225
(un GeoPackage n'est lu par lots qu'à partir de GDAL 3.11.4), la #227 (« revenir avant ce pas » d'un tour de l'agent
rend aussi ce que les passes ont fait), la #228 (une entité que le filtre cache, supprimée, n'est plus ôtée du
compte d'un GeoPackage en édition), la #240 (le nombre manquant d'une grande table à filtrer revient seul), la #241 (le nombre d'une couche
à filtrer suit l'écriture de son fichier), la #243 (l'Annuler d'un tour de l'agent rend les onglets dans leur ordre)
et la #PRNUM (il garde les panneaux que l'utilisateur a faits pendant ce tour).
Il reste les suites listées à la fin du plan du lot 6,
docs/superpowers/plans/2026-12-21-lot-6-tableau-de-bord-en-grille.md, section « Suites du lot 6 », sous « Suites
encore à faire ». Une petite PR par suite, dans l'ordre de la liste, en commençant par ce que les relectures de
la #PRNUM ont laissé (un panneau neuf qui prend l'identifiant de celui que l'agent a supprimé), puis la #228 (ce que laissent la #171, la #173, la #176, la #178, la #180, la #181, la #184, la #185, la #187, la #188, la #190, la #197, la #207, la #218, la #220, la #227 et la #243 l'est avec ses raisons ; celles de la #163 ne laissent que l'API publique, gardée ainsi, et Oracle et MSSQL, sans serveur). Si un choix produit n'est pas tranché par le plan, pose-moi la question avant de
coder.

Ensuite, applique les règles de travail du prompt :
- ton propre worktree, depuis private/main, sur le dépôt privé uniquement ;
- une revue opus-reviewer avant chaque commit non trivial ;
- les 34 catalogues pour toute chaîne visible ;
- l'ensemble large de tests sous PyQt5 et PyQt6 ;
- le banc check_panels_window en LTR, seul sur la machine. Préviens l'autre session Claude avant et après chaque
  banc (ListAgents puis SendMessage) ;
- archive validée, puis fusion au fur et à mesure sans redemander.

À la fin, mets à jour la section « État » du prompt, la section des suites du plan du lot 6 et les notes de
mémoire, puis rends-moi compte en français, avec les points « À confirmer » à part.
```

---

## Ta mission

Tu reprends le chantier des panneaux de FilterMate (plugin QGIS, Python, QGIS 3.22 à 4.x) là où l'audit du
21/12/2026 l'a laissé. La conception est faite et décidée ; il reste à la coder, lot par lot, puis à traiter les
restes listés plus bas. Tu ne refais ni l'audit ni la conception : tu lis les documents, tu codes un lot, tu le
vérifies dans un vrai QGIS, tu le fusionnes, tu rends compte.

## À lire avant de toucher au code, dans cet ordre

1. `docs/superpowers/specs/2026-12-21-panneaux-roles-tableau-de-bord-widgets-design.md` : la proposition (rôles,
   dispositions, doublons, grille, catalogue), ses lots (§ 6) et **les sept décisions de Simon (§ 7)**.
2. `docs/audits/2026-12-21-panneaux-onglets-duos-ergonomie.md` : le rapport d'audit. Les axes A, B, C détaillent la
   création, la marge de boutons et le sélecteur « Une / Plusieurs » ; « Constats par zone » donne les défauts par
   leur code (O2, D3, F3, M2…) ; « Rejouer les scènes » dit comment relancer une reproduction.
3. Les notes de mémoire du projet (chargées à chaque session) : audit des panneaux du 21/12, journaux du 21/12,
   banc QGIS de la machine, dépôt privé, fusion au fur et à mesure, validation de l'archive.

## État au 26/12/2026 (`main` du dépôt privé, après la #PRNUM)

Fait et fusionné :

- Rapport d'audit (#78) et son lot 1, huit défauts graves (#81, #82, #85, #86).
- Proposition (#79) et ses décisions (#89). **Ses lots 1, 2, 4 et 3 sont codés (#99 ; #104, #106, #109, #110 ;
  #115, #116, #118, #120 ; #124), le lot 5 aussi (#132, #133), le lot 6 aussi (6a #117 à 6g #151), ses premières
  suites fusionnées (#153 à #188, #190, #197, #199, #203, #205, #207, #208, #210, #211, #218,
  #220, #225, #227, #228, #240, #241, #243, #PRNUM).**
- Journaux : `propose_panels` (#80), traces des refus PostgreSQL (#83), couche PostgreSQL mal enregistrée et faux
  « OGR (fallback) » (#91, #92), couleur de sélection (#88), tâche des couches hors du fil principal (#94).
- Clic sur une barre puis Filtrer sans effet quand deux relations joignent les deux mêmes couches (#95, test de
  suite #96) : les liens d'un même couple de couches sont maintenant une seule relation, suivie par l'un ou l'autre.
- Lot 1 de la proposition, la marge d'un panneau rangée comme celle d'EXPLORING (#99). Aucune chaîne nouvelle, aucun
  format changé ; ce qui a été tranché, vérifié et laissé est dans la section du lot 1.
- Lot 2 de la proposition, les rôles déduits, en trois PR et un suivi : le dock (#104), l'agent (#106), la marge
  d'un duo (#109, suivi #110). Aucun format changé, aucune chaîne nouvelle à traduire (deux textes neufs, en
  anglais, pour le modèle de l'agent) ; ce qui a été choisi, vérifié et laissé est dans la section du lot 2.

- Lot 4 de la proposition, le catalogue, en quatre PR : l'éditeur (#115), l'agent et D10 (#116), la bascule
  « Liste · Fiche » (#118), le filtre spatial qui lit la liste de sa couche (#120). Aucun format changé ; quatre
  chaînes nouvelles, dans les 34 catalogues ; ce qui a été choisi, vérifié et laissé est dans la section du lot 4.
- Lot 3 de la proposition, les menus « Rôle ▸ » et « Placement ▸ », en une PR (#124) après deux revues
  indépendantes. Aucun format changé ; seize chaînes nouvelles, dans les 34 catalogues ; ce qui a été choisi,
  vérifié et laissé est dans la section du lot 3.
- Lot 5 de la proposition, le widget « Choisir », en deux PR : le widget comme la carte d'EXPLORING (Une ·
  Plusieurs · Expression, « Affiché par ») avec son format lu par une 5.1 (#132), puis l'entrée unique de l'éditeur
  (#133). Aucune chaîne nouvelle ; ce qui a été choisi, vérifié et laissé est dans la section du lot 5. Suivi : le
  sélecteur « Une · Plusieurs · Expression » d'un panneau entier de nouveau (#142).
- Lot 6 de la proposition, le tableau de bord en grille : 6a à 6e fusionnés, puis Relations palier A en deux PR
  (#117, #125, #128, #131, #135, #138, #140, #143), puis le 6f (#146), puis le 6g, Relations palier B, au glisser,
  en deux PR : la carte mise à jour sur signal, par différence (#150), puis le glisser lui-même (#151). Suites en
  petites PR : #153 à #160, puis la #162 (un widget déplacé relance les passes des panneaux qui s'appliquent seuls)
  et la #163 (« ≈ » devant le nombre qu'une table PostgreSQL en estimatedmetadata ne fait qu'estimer), la #171, la #173 et la
  #176 (un widget retiré et une scission de l'agent relancent les passes), la #178 (les comptes de PostgreSQL du
  bandeau et de la carte), la #180 (« ≈ » dans les cibles de FILTERING et EXPORTING), la #181 (« ≈ » dans ce que lit l'agent), la #184 (un widget changé par son formulaire ou sa tuile relance la passe), la #185 (un comptage raté sur un disque froid est refait), la #187 (un GeoPackage filtré ne dit plus le compte de QGIS, une grosse table en édition ajoute son tampon), la #188 (les passes que demande l'agent attendent la fin de son tour) (voir la section du lot 6) ; les suivantes sont listées dans le plan du lot 6.
- Lot 4 du rapport (création simplifiée), mené dans une autre session : conception (#136, #137), PR 0, la recherche
  dans une couche trop grosse pour être lue (#139), PR 1, le « + » qui ouvre un menu de ce qu'on peut faire de la
  couche active (#141), PR 2 (#144), PR 3, la page des duos « Add panels » (#149), PR 4, « Autour » (#152). La
  suite est dans `docs/superpowers/specs/2026-12-22-creation-simplifiee-panneaux-design.md`
  et `docs/superpowers/plans/2026-12-22-choisir-grosse-couche.md`.

Le 21/12 au soir, Simon a demandé de reprendre le développement, puis d'enchaîner sur le lot 2 dans la même
session ; le lot 4 a suivi dans la nuit, puis le lot 3 le 22/12, en autonomie ; le lot 5 le 22/12, conception
approuvée par Simon (option « `mode` + `several` ») et widget refait sur sa capture de la carte d'EXPLORING : les
lots 1, 2, 4, 3 et 5 sont faits. Le lot 6 a avancé le 22/12 de 6d à Relations A2, Simon demandant de fusionner au fur
et à mesure ; le lot 4 du rapport avance dans une autre session, sa suite dans
`2026-12-22-creation-simplifiee-reprise-prompt.md`. Le 22/12 au soir et dans la nuit, en autonomie : le 6g (#150,
#151), après trois réponses de Simon (champs « autres » en repli, un lâcher dans le vide fait un panneau, réordonner
dans son panneau), puis les suites #153 à #157. Ensuite : les suites restantes du lot 6, puis les restes ci-dessous.
Simon a tranché le 23/12/2026 les choix « À confirmer » des lots 2 à 6 (relevé de la session « Qualité et sécurité
du codebase », `~/dev/fm-audit-2026-12-23/choix-a-confirmer.md`) : tous gardés, sauf « S'ouvre avec ▸ » qui devient
« Duo avec ▸ » (au lot du glossaire), la forme « Tableau de bord » à ajouter à la page « + », « Renommer… » au clic
droit d'un onglet hors session et l'info-bulle du lâcher dans le vide à corriger, pris par cette session-là. Ceux
qui sont venus après ce relevé (#162 et suivantes) attendent encore (« À confirmer »).

## Les lots, dans l'ordre décidé par Simon : 1, 2, 4, 3, 6, 5

Pour chaque lot : test qui échoue d'abord, code, contrôle dans un banc de `tests/qgis_headless/` (rouge sur un
export de `main`, vert avec le lot), QGIS LTR et QGIS 4.5, entrée de CHANGELOG, fusion. Un lot trop gros se coupe en
plusieurs PR ; chacune se fusionne dès qu'elle est vérifiée.

### Lot 1 — Marge de boutons alignée sur EXPLORING — fait (#99)

- **Fait.** Dans un panneau d'entités, la marge se range Zoom, Choisir sur la carte, Clignoter, Suivre (les rangs de
  Zoom, Sélection, Identifier, Suivre dans EXPLORING), puis Zone et Écrire dans une couche, et ⋯ au pied, qui ouvre
  le choix des boutons comme le clic droit. Zoom, Clignoter et Suivre portent les dessins d'EXPLORING ; Zoom et
  Suivre disent ses mots dans un panneau qui ne lit que des entités. Les marges d'un raster et d'un nuage gardent
  leur ordre et gagnent ⋯. Aucune chaîne nouvelle, aucun format changé (`margin` du projet, `MARGIN_TOOLS` de la
  configuration). La règle d'affichage de la marge (`ui/widgets/module_tab.py`) n'a pas bougé : c'est le lot 2.
- **Tranché par Simon le 21/12.** Au rang 2, « Choisir sur la carte » tient la place de « Sélection ». Pas de marge
  dans un bloc de la fenêtre des panneaux dans ce lot : à trancher avec la grille du lot 6.
- **Vérifié.** Tests unitaires sous PyQt5 et PyQt6 ; `check_panel_tabs.py` sous QGIS LTR (3.44), rouge sur un export
  de `main` d'avant, vert avec le lot, avec sept contrôles nouveaux qui comparent les deux marges (rangs, dessins,
  mots, menu de ⋯) ; `check_panels_window.py` sous QGIS LTR ; archive validée. Les autres bancs voisins et QGIS 4.4
  sont en commentaire de la #99. **Pas vérifié** : QGIS 3.28 ; un vrai pointeur de souris.
- **Points connus, laissés.** La marge d'un panneau d'entités est plus haute d'un bouton (236 px contre 202). Les
  rangs ne coïncident qu'avec la marge d'EXPLORING par défaut : un bouton masqué ou ajouté dans EXPLORING décale les
  deux. ⋯ n'est pas dessiné au pixel près comme celui d'EXPLORING, et son menu n'en a pas la bulle. Dans un duo
  mixte (entités et raster), les sous-menus par type de couche nomment Zoom et Suivre chacun à sa façon. Le menu
  d'une session de mise en page dit encore « Follow the choice ». Non vérifié : un clic sur ⋯ pendant que son menu
  est ouvert le rouvre peut-être.

### Lot 2 — Rôles déduits (Explorer · Filtrer · Lire) — fait (#104, #106, #109, #110)

- **Fait.** Le rôle d'un panneau se calcule à partir de `rows`, `place` et `duo` (`core/modules/roles.py`), sans
  changer le format du projet. Un panneau « Filtrer » (filtre spatial à cibles cochées) ne montre pas FILTERING sous
  lui ; un panneau qui choisit et filtre s'ouvre seul sur toute la hauteur ; dans un duo la marge est sur la moitié
  « Explorer », jamais en double. Trois PR et un suivi : le dock (#104), l'agent (#106), la marge d'un duo (#109,
  suivi #110).
- **Vérifié.** Tests unitaires sous PyQt5 et PyQt6 (1914 sur les fichiers touchés et leurs voisins, des deux côtés) ;
  `check_panel_roles.py` (nouveau, 37 contrôles) sous QGIS 3.28, 3.44 et 4.4.0, rouge sur un export de `main` d'avant
  la #104 (9 échecs), d'avant la #109 (2 échecs) et d'avant la #110 (1 échec) ; `check_panel_spatial_filter.py` sous
  QGIS 3.44 et 4.4.0 ; `check_panel_duos.py`, `check_duo_walk.py`, `check_panel_tabs.py` et `check_panels_window.py`
  sous QGIS 3.44 ; archive validée sur le lot entier ; une revue indépendante par partie, deux pour la marge,
  constats corrigés ou listés ci-dessous. La suite large avec `-n 4` échoue aux mêmes tests qu'un export de `main`
  d'avant le lot (voir « Suite unitaire »). Le détail est en commentaire des #104, #109 et #110. **Pas vérifié** :
  QGIS 4.5 (pas d'image) ; un vrai pointeur de souris ; un échange réel avec le modèle pour les deux textes de
  l'agent ; les correctifs de la #110 n'ont pas eu de revue indépendante à eux.
- **Points connus, laissés.** FILTERING replié à la main sous un panneau se rouvre après une couche cochée puis
  décochée. Trois libellés nomment encore le lien écrit et non ce qui s'ouvre (`duo_links.links`,
  `panel_twins._fill_menu`, le refus de fusion de `twins.py`). Un panneau dont toutes les couches cibles ont quitté
  le projet compte encore comme « filtre seul ». Dans le dock classique, sans rangée d'onglets, FILTERING reste
  visible sous un tel panneau ; le bouton Filtrer est le bon. Le résumé que lit l'agent ne dit pas le lien qui dort,
  rien ne lui dit que FILTERING revient quand il retire le filtre spatial, et ses skills n'ont pas été relus contre
  la règle. Un panneau du bas seul qui choisit n'a pas de marge ; « Résultats » et « Objet cliqué » ne comptent pas
  comme choisir pour la marge. Quand la marge change de moitié outil en main, un clic en cours de lecture est perdu,
  et un détourage déjà lancé continue. La marge voulue en haut, le haut replié ou avec sa propre colonne de boutons :
  aucune marge en vue, comme avant le lot. Pendant la session d'édition du panneau du bas qui tient la marge, pas de
  marge (voulu : elle ne saute pas en haut le temps de la session). Au premier affichage du dock, la marge passe
  peut-être un instant par le haut selon l'ordre d'apparition des moitiés (non vérifié dans le vrai dock).
- **Gardé par Simon le 23/12/2026** (vu pendant le lot 4). La règle vaut aussi pour un raster et un nuage : dans un duo
  « Valeurs de la zone » sur « Plage », ou « Coupe » sur la liste des classes, la marge (pipette, objet, zone,
  coupe) se tient maintenant en bas, à côté de la plage ou de la liste, et non plus en haut. `check_panel_raster.py`
  et `check_panel_cut.py` lisaient encore la marge du haut (7 et 6 échecs depuis la #109) : remis à jour dans la
  #122, qui suit le code tel qu'il est. Si la marge doit rester en haut pour ces duos, c'est `roles.margin` qui
  change, et ces lectures reviennent en arrière.

### Lot 4 — Catalogue : fusions à l'affichage — fait (#115, #116, #118, #120)

- **Fait.** Quatre PR.
  - *L'éditeur* (#115) liste 11 widgets au lieu de 14 : « Plage » (`range` + `period`, le champ choisi dit lequel),
    « Résultats » (`results` + `record`, « Liste · Fiche » sous la ligne), « Chiffres » (`stat` + `summary`). Le projet
    garde ses 14 types ; `core/modules/catalogue.py` fait la correspondance.
  - *L'agent* (#116) crée un filtre spatial sous son nom (`spatial`, avec les options du formulaire) ; `cross` reste
    compris. D10 corrigé : deux « Valeurs de la zone » du même raster, l'une en valeur et l'autre en pente, sont
    deux widgets.
  - *« Liste · Fiche » sur le widget* (#118) : les résultats deviennent la fiche de l'entité choisie et inversement,
    sans rien filtrer ; ce que chaque vue a en propre est gardé dans la ligne (`other_view`).
  - *Le filtre spatial lit la liste de sa couche* (#120) : avec un « Choisir » (`pick`) ou des valeurs à cocher
    (`values`) sur sa couche dans son panneau, il n'a plus de sélecteur, dit « Lit le choix de « … ». » et part
    de ce que la liste garde. Rien n'est écrit : `core/modules/shared_choice.py` donne la ligne telle qu'elle est
    lue (`read`, `as_read`), et tout lecteur du choix d'un filtre spatial doit passer par là.
- **Gardés par Simon le 23/12/2026** (choisis en autonomie).
  - 14 → 11 et non 8 : « Choisir » (`pick` + `values`) est le lot 5 ; « Objet cliqué » et « Objets similaires »
    restent séparés.
  - « Liste · Fiche » ne se montre qu'à la seule vue d'un choix parmi les panneaux qui travaillent ensemble (à côté de
    la fiche du même choix, elle ferait deux fiches).
  - Le filtre lit la liste dès qu'elle est là, quel que soit son mode. Une liste qui ne choisit rien (tout coché,
    ou rien de choisi) fait sauter le filtre : il ne retombe pas sur son propre choix. Un projet filtré par une
    version antérieure, dont un panneau porte une telle liste et un tel filtre, s'ouvre donc sur « Modifications à
    appliquer ».
  - Le choix propre du filtre reste dans sa ligne tant qu'il lit une liste : ni la croix de son critère, ni
    « Tout réinitialiser » ne le reprennent.
  - Dans un duo, ce qui est choisi sur la carte est gardé dans le panneau du filtre qui le lit, et non en haut.
- **Vérifié.** Tests unitaires sous PyQt5 et PyQt6 à chaque PR (2054 des deux côtés sur les fichiers touchés et
  leurs voisins pour la #120). Bancs sous QGIS 3.44 sur `main` fusionné : `check_panel_workflow` (98),
  `check_layout_editing_gui` (111), `check_panel_inline_edit` (74, avec les étapes nouvelles `s_catalogue` et
  `s_views`), `check_panel_spatial_filter` (125, avec l'étape nouvelle `s_reads_the_list`, `FM_ONLY=reads`),
  `check_modules_workflow` (88), `check_agent_chat` (669), `check_panel_cloud` (52). Une revue indépendante pour
  la #118 et une pour la #120, constats corrigés ou listés dans les PR ; chaque correction de la #120 a un test
  qui échoue sans elle. L'étape `s_reads_the_list` passe aussi sous QGIS 4.4.0 (11 sur 11). Archive validée sur
  le lot entier, une fois levé un faux positif du scan venu de la #114 (#121). **Pas vérifié** : QGIS 4.5 (pas
  d'image) ; un vrai pointeur de souris ; un échange réel avec le modèle pour l'outil de l'agent ; PostGIS et
  SpatiaLite pour l'étape `s_reads_the_list` ; les corrections des revues n'ont pas eu de seconde revue ; les #115
  et #116 n'ont pas eu de revue indépendante.
- **Points connus, laissés.** Le formulaire d'un filtre spatial propose encore son mode, son expression et la case
  qui filtre aussi la couche source, qui ne sont pas lus tant qu'une liste de sa couche est dans le panneau. Quand
  la liste ne choisit rien, la ligne dit qu'elle lit la liste, pas que le filtre est sauté. Le résumé donné à l'agent
  montre le choix propre de la ligne. Un filtre en mode expression (le duo « autour ») lit lui aussi une liste
  ajoutée sur sa couche dans son panneau. Un choix sur la carte fait pendant la lecture reste après le retrait de
  la liste. « Liste · Fiche » : une bascule pendant une opération, le focus après la bascule, `other_view` perdu
  quand le champ du titre change, deux « Résultats » du même choix cachent la bascule, la fenêtre des panneaux non
  testée. Le détail est dans les #118 et #120.

### Lot 3 — Menus « Rôle ▸ » et « Placement ▸ » — fait (#124)

- **Fait.** Une PR, cinq commits. « Rôle ▸ Explorer · Filtrer · Lire » et « Placement ▸ Seul · Sur FILTERING · Duo
  · Tableau de bord » sont les deux premières entrées du menu d'un panneau personnalisé : sur son onglet, sur sa puce
  pendant « Modifier tous les panneaux », dans la barre de sa session. L'entrée cochée est celle que le panneau a ;
  une entrée impossible est grisée et son texte dit pourquoi (`roles.offers`, `roles.placements`,
  `ui/controllers/role_menu.py`, `ui/controllers/placement_menu.py`). « Explorer » pose sur FILTERING un panneau qui
  ne fait que lire ; un panneau qui explore déjà reste où il est, et « Sur FILTERING » est le geste qui place. Les
  entrées de « Placement ▸ » et les quatre formes de la page « + » portent des dessins du dock
  (`ui/widgets/placement_icons.py`). « Déplacer en haut / en bas » et « Ouvrir avec FILTERING » sont retirés.
  « S'ouvre avec ▸ » propose aussi les panneaux de la même pile, avec « (passe en bas) » ou « (passe en haut) », et
  « (aujourd'hui avec « … ») » pour un panneau pris par un autre duo ; choisi, un tel panneau change de pile dans le
  même enregistrement que le duo (`_with_mate`). Hors du dock (fenêtre des panneaux, panneau de QGIS :
  `ModulesController.out_of_dock`), aucune entrée de ces trois menus ne change la pile d'un panneau : grisée, elle
  dit « Remettre dans le dock ». Rien ne change de pile pendant un filtrage ou une question. Seize chaînes
  nouvelles, dans les 34 catalogues ; aucun format changé.
- **Tranchés par Simon le 23/12/2026** (choisis en autonomie) : gardés, sauf la forme « Tableau de bord », à
  ajouter (prise par la session « Qualité et sécurité du codebase »).
  - « Placement ▸ » et non « Disposition ▸ » : en français, « Disposition » traduit déjà « Layout ▸ » (Groupes ·
    Rangées) dans la barre d'une session.
  - Le rôle et le placement sont séparés : « Explorer » coché ne déplace rien. C'est un écart avec la lettre de la
    décision 2 (« Rôle ▸ » à la place d'« Ouvrir avec FILTERING ») : un panneau « Liste » seul dans la pile du bas
    se pose sur FILTERING par « Placement ▸ Sur FILTERING », l'entrée juste en dessous. Pour l'inverse, rendre
    `ABOVE` dans `roles._explore` à un panneau seul qui choisit (une ligne et ses tests).
  - Le texte d'une entrée grisée de « Rôle ▸ » est la raison même, comme dans la citation de la proposition ; dans
    « Placement ▸ », la raison est dans l'info-bulle.
  - « S'ouvre avec ▸ » propose les panneaux de la même pile ; sans cela, deux panneaux du haut ne pouvaient plus
    faire un duo dans la rangée d'onglets unique.
  - Pas de forme « Tableau de bord » ajoutée à la page « + » (le lot 6 touche cette page) ; les quatre formes
    existantes gardent leur rôle et reçoivent leur dessin.
- **Vérifié.** Tests unitaires sous PyQt5 et PyQt6 sur la liste large des 26 fichiers voisins : 2598 et 2534 après
  la fusion de la #125. Deux échecs, qui ne viennent pas du lot : `test_module_tab_qt.py::test_empty_original_…`,
  qui dépend de l'ordre et échoue aussi sur `main` d'avant le lot ; `test_i18n_pro_sources.py`, qui réclame
  `panels_banner.py` et `panels_board.py` (#125) dans `i18n/FilterMate.pro`, signalé à la session du lot 6. Bancs :
  `check_panel_roles` (39, avec deux contrôles nouveaux du placement) et `check_panel_duos` (63) sous QGIS 3.44 et
  4.4.0 ; `check_panel_workflow` (98), `check_ready_duos` (56) et `check_panels_window` (292, après la fusion de la
  #125) sous QGIS 3.44. Deux revues indépendantes (les trois premiers commits, puis leurs corrections), constats
  corrigés dans les deux derniers commits ou listés ci-dessous. Archive validée. **Pas vérifié** : QGIS 4.5 (pas
  d'image) ; un vrai pointeur de souris ; `run_gui_smoke.py` (quinze échecs connus sur `main`), dont l'étape qui
  déplaçait un panneau par le menu passe maintenant par la puce glissée.
- **Points connus, laissés.** En mode empilé, ou avec la chaîne d'onglets, un panneau seul ne change plus de pile
  par le menu : il faut glisser sa puce, et « Lire » le laisse en haut. Un panneau du haut à la fois lié à FILTERING
  et moitié haute d'un duo perd son duo par « Lire » (rare). Sans la rangée d'onglets, le rôle affiché peut être
  inexact. Noms d'actions en double dans une session de duo. Une session ouverte sur un seul panneau ne suit pas le
  partenaire qui change de pile (même chemin que l'ancien « Déplacer »). Une puce glissée sur l'autre rail
  (`can_move_section`) n'attend qu'un filtrage, pas une question (déjà vrai avant le lot). Le refus « Not moved: …
  would lose its zone » parle d'un déplacement quand la zone se perd parce que le panneau quitte son propre duo.
  Pendant « Modifier tous les panneaux », un placement puis « Annuler » peut laisser seul un panneau qui était en
  duo : la session traite `duo` comme une modification immédiate et `place` comme une modification de session, comme
  l'ancien « Déplacer » de la puce. Sous QGIS 4.4, `check_panel_workflow` échoue à « the bar holds its buttons in
  its width » sur `main` d'avant le lot comme après.

### Lot 6 — Tableau de bord en grille, mode « Modifier », tiroir — fait (6a à 6g) ; suites en cours

- **Le plan fait foi** : `docs/superpowers/plans/2026-12-21-lot-6-tableau-de-bord-en-grille.md`, validé par Simon le
  21/12. Chaque PR y a sa section « Précisions faites en codant … » : ce qui a été choisi, corrigé après revue, laissé
  en suivi, et marqué **À confirmer par Simon** (tranchés le 23/12/2026 jusqu'à la #156, voir le plan). La lire
  avant de toucher à la fenêtre des panneaux.
- **Fait et fusionné.**
  - 6a, les règles de la grille, en fonctions pures (`core/modules/window_grid.py`) (#117).
  - 6b, la page en grille de 12 colonnes à la place des zones (`ui/layout/panels_board.py`, `Board`) (#125).
  - 6c, la taille des tuiles par type de widget (#128).
  - 6d, « Modifier la page » : poignées, bords, Alt+flèches, Réinitialiser, Terminé (#131).
  - 6e-1, une seule session de mise en page pour toute la fenêtre (décision de Simon du 22/12 : « Une session ») :
    `LayoutEditor.begin_window`, `WINDOW_SESSION`, les étapes de la page dans l'histoire de la session, « Changer en ▸ »,
    « Déplacer vers ▸ », « Retirer le widget » au menu d'une tuile, Abandonner dans le bandeau (#135).
  - 6e-2, le tiroir : le formulaire d'un widget à droite de la page (360 px, la page garde ses 12 colonnes), ouvert par
    un clic ou Entrée sur une tuile, « Modifier le widget » ou le « + » d'un en-tête (#138).
  - Relations A1 : le « ⋯ », le clic droit et le double clic d'un widget de la carte (Modifier, Déplacer vers ▸,
    Retirer) ; widget de la fenêtre dans la session de la page avec le tiroir, widget du dock dans la session de son
    panneau au dock (#140).
  - Relations A2 : le menu d'un panneau de la carte (Renommer, S'ouvre avec ▸, Scinder, Ajouter un widget), le « + »
    sur un champ lu (type par `rows.proposed_kind`, la règle du formulaire), « 12 of 48 » sur les couches. Le compte
    d'une table PostgreSQL filtrée en estimatedmetadata est lu une fois par filtre et gardé 30 s ; une lecture tardive
    garde son nombre pour ce filtre ; jamais l'estimation du planificateur (#130) (#143).
  - 6f, les outils de carte dans l'en-tête : la marge d'un panneau (`ActionMargin`) prêtée à l'en-tête de la page,
    en rangée d'icônes de 22 px à droite du nom (sous lui quand le nom garderait moins de 120 px), selon la règle de
    la marge du dock (`PanelActions.holder`) ; rendue au dock en colonnes, hors de la fenêtre et au déchargement ;
    grisée pendant l'édition de la page (#146).
  - 6g, Relations palier B, au glisser. D'abord la carte mise à jour sur signal, par différence, qui ne se
    reconstruit plus sous un glisser (#150). Puis le glisser (#151) : un widget glissé vers un autre panneau va
    après ses widgets ; dans son panneau, il prend la place que montre la ligne ; un widget du dock lâché dans le
    vide fait son panneau ; un champ glissé sur un panneau y fait le widget de son « + », lâché dans le vide un
    panneau ; les champs que nul widget ne lit sont sous un repli « 12 other fields » ; la carte défile près de ses
    bords. Le palier C (fils cliquables, recâblage, clés des liens) est hors lot.
  - Suites, une petite PR chacune : menus de la carte et ère du projet, refus dits sous la carte, « + » d'un en-tête
    plein (#153) ; une saisie incomplète gardée dans le tiroir (#154) ; relecture de la #153 (#155) ; le tiroir aussi
    large que ses réglages, jusqu'à 520 px (#156) ; plus de poignées sur la page cachée sous Relations (#157) ; un
    panneau « Lire » qui explore après un « + » le dit (#159) ; une session ouverte depuis la carte la laisse en vue
    (#160) ; un widget déplacé relance les passes des panneaux qui s'appliquent seuls, dans l'ordre (#162) ; « ≈ »
    devant le nombre qu'une table PostgreSQL en estimatedmetadata ne fait qu'estimer (#163) ; l'outil `set_widget`
    de l'agent, qui change un widget à sa place au lieu de le retirer puis le refaire (#171) ; les suites du 6f : les
    boutons d'un en-tête trop étroit sur plusieurs lignes, la marge placée dès que la page sort de la vue ou y revient
    (aussi quand la moitié du haut explore), grisée après « Terminé » tant qu'une opération tourne, et le contrôle
    rouge du banc réglé (#173) ; un widget retiré et une scission de l'agent relancent les passes, le panneau
    quitté d'abord, et un panneau supprimé en session puis rendu par Annuler garde la sienne (#176) ; une requête
    filtrée lue trop tard dit son nombre sur la carte, le `reltuples` noté reste, une table non estimée n'est plus
    redemandée à chaque tour (#178) ; « ≈ » devant ce que PostgreSQL estime dans les cibles de FILTERING, EXPORTING
    et le message après Défiltrer, un GeoPackage sans `gpkg_ogr_contents` compté dans les panneaux (#180) ; « ≈ »
    dans ce que lit l'agent : une clé `<…count>_estimated` dans les résultats d'outils, le résumé du projet, la carte
    du chat, les refus d'un graphique et d'un cartogramme (#181) ; un widget changé par son formulaire ou les réglages
    de sa tuile relance la passe de son panneau, à la fin de la session (#184) ; un GeoPackage dont le premier comptage
    a dépassé son budget sur un disque froid est compté une fois de plus une minute plus tard (#185) ; un GeoPackage
    filtré lu trop tard ne dit plus le `featureCount()` de QGIS, qui peut ignorer le filtre, et une table de 100 000
    lignes ou plus sans `gpkg_ogr_contents` en édition dit son fichier plus son tampon (#187) ; les passes que demande
    l'agent attendent la fin de son tour, son Annuler les reprend, `set_widget` en demande une (#188) ; un GeoPackage filtré en
    édition dit le compte de son fichier plus son tampon (#190) ; un panneau scindé en session
    reprend la condition d'un panneau créé puis supprimé (#197) ; le total noté d'un GeoPackage réécrit est oublié
    quand son nouveau comptage échoue (#199) ; un choix fait dans un panneau juste avant un tour de l'agent est gardé,
    par le tour et par son Annuler (#203) ; l'objet attendu de SAM ou d'un nuage distant suit l'outil qui passe à
    l'autre moitié d'un duo, et la marge quitte une fenêtre réduite en colonnes (#205) ; une vue PostgreSQL sans
    filtre, que PostgreSQL ne sait pas compter, ne dit plus de nombre (#207) ; un chiffre de panneau, et l'historique
    après Défiltrer, disent « ≈ » d'une table que PostgreSQL ne fait qu'estimer (#208) ; une limite de lecture
    compte elle-même ce que PostgreSQL ne fait que deviner (#210) ; Annuler et Abandonner rendent aussi un widget prêté
    au panneau édité, et la passe d'un panneau dont Abandonner rendrait quelque chose attend la fin de la session (#211) ;
    le total d'une couche filtrée que son premier comptage n'a pas donné à temps est redemandé une fois, et les tables
    qui ont échoué ensemble refont leur essai l'une après l'autre (#218) ; le compte d'une couche longue à lire revient une
    minute ou plus après une écriture de son fichier, et l'éditer ne relit plus ce fichier (#220) ;
    la lecture par lots d'un GeoPackage ne sert qu'à partir de GDAL 3.11.4 (#225) ; chaque passe d'un tour de l'agent
    compte pour le pas qui l'a demandée, et le chat dit qu'il les attend (#227) ;
    une entité que le filtre d'un GeoPackage cache, supprimée en édition, n'est plus ôtée de son compte (#228) ;
    le nombre manquant d'une grande table à filtrer revient seul, et une vue qui calcule une colonne avec `ST_…` redit son
    total (#240) ;
    le nombre d'une couche GeoPackage à filtrer suit l'écriture de son fichier, et un fichier écrit sans cesse ou un disque
    lent ne retiennent plus QGIS (#241) ;
    l'Annuler et le Rétablir d'un tour de l'agent rendent les onglets des panneaux dans leur ordre, et l'agent sait en
    déplacer un (#243) ; il garde les panneaux que l'utilisateur a faits pendant ce tour (#PRNUM).
- **Suites encore à faire** : la liste est à la fin du plan du lot 6 (section « Suites du lot 6 », sous « Suites
  encore à faire ») : ce que les relectures de la #163 ont laissé (l'API publique REST et MCP, gardée ainsi par Simon le 24/12/2026, puis Oracle et
  MSSQL, sans serveur) ; ce que celles de la #PRNUM (la suivante : un panneau neuf qui prend l'identifiant de celui que l'agent a supprimé), de la #228, de la #240 et de la #241 ont laissé.
- **Gardés par Simon le 23/12/2026** (le détail et le pourquoi sont dans le plan), sauf « S'ouvre avec », qui devient
  « Duo avec ▸ » au lot du glossaire, et l'info-bulle du lâcher dans le vide, à corriger (les deux pris par la session
  « Qualité et sécurité du codebase ») :
  - « Modifier » est dans le ⋯ de la fenêtre et non un bouton ; la première modification fige toute la page ; la carte
    cachée revient en haut à droite ; les changements de la page ne marquent pas le projet modifié ;
  - pendant la session de la page : Filtrer directement coupé, actions du dock gelées, un projet en lecture seule
    empêche l'édition ;
  - le tiroir est à côté de la page, pas par-dessus ; un clic sur une tuile ouvre ses réglages ; Échap dans un champ
    ne ferme pas le tiroir ;
  - Relations : changer d'onglet termine la session ; deux « Déplacer vers » de sens différents (Relations change le
    panneau du widget, la tuile ne change que l'endroit où il est montré) ; un widget du dock modifié depuis la carte
    laisse sa session ouverte au dock jusqu'à son « Terminé » ;
  - 6f : la rangée suit la règle de la marge du dock (pas le seul rôle « Explorer ») ; à droite du nom, sous lui
    au-dessous de 120 px ; grisée pendant l'édition de la page ; un outil tenu au début de l'édition est rangé et
    « Terminé » ne le rend pas ;
  - Relations A2 : le ⋯ d'un panneau toujours visible (celui d'un widget au survol) ; « S'ouvre avec » plutôt que
    « Duo avec » ; le « + » toujours visible, qui crée le widget sans ouvrir son formulaire ; le compte gardé 30 s ;
  - 6g : un widget du dock lâché dans le vide crée son panneau hors session (pas d'Annuler) ; un champ lâché dans le
    vide fait un panneau en haut sans partenaire FILTERING ; l'info-bulle d'un widget de la fenêtre parle encore du
    lâcher dans le vide, qu'elle refuse ; l'écart entre deux panneaux empilés ne fait pas de panneau ; le glisser
    refuse tout pendant un filtre, « Déplacer vers ▸ » restant actif ; les champs calculés restent dans le repli ; la
    clé n'est écartée des « autres champs » que si c'est un nombre ;
  - suites : le tiroir reste sur une saisie incomplète (#154) ; un widget déplacé ne reste en vue que s'il l'était
    (#155) ; le tiroir s'élargit plutôt que les formulaires changent (#156).
- **À confirmer par Simon** : les passes relâchées ensemble à la fin d'une session font un seul pas d'Annuler,
  scission comprise, et une passe due applique le panneau entier (#162) ; l'agent passe par `ask_moved` et ses
  passes partent pendant son tour, le panneau quitté passe d'abord plutôt que dans l'ordre du Filtrer de la barre, et
  un panneau supprimé puis rendu ne garde sa passe que dans une session de tous les panneaux (#176) ; le
  `reltuples` noté gardé plutôt que le plus grand nombre vu, et 30 s sans redemander une table non estimée (#178) ; aucun nombre pour une vue PostgreSQL sans filtre, même quand la supposition était juste, et une question de plus au serveur par relation (#207) ; un entier marqué (`Estimate`), un GeoPackage compté
  ou sans nombre, un `reltuples` 0 sans nombre partout (#180) ; une clé sœur `<clé>_estimated` pour l'agent plutôt
  qu'un texte « ≈ N » à la place du nombre, et l'API publique laissée (#181) ; `set_widget` de l'agent sans passe pour
  l'instant, et la passe en trop d'un Discard laissée plutôt que des empreintes (#184).
- **Vérifier un changement du lot 6.**
  - Banc : `check_panels_window.py` sous QGIS LTR, environ 12 minutes, 329 contrôles après la #176, tous verts (le
    rouge d'avant le 6g réglé par la #173) ; `check_relations_guess.py` pour Relations (40 contrôles après la #151) ; seul sur la machine (sous la charge d'autres tests, il dépasse son délai de 12
    minutes) (commande dans le
    skill `qgis-headless-bench`). Sous `qgis/qgis:4.4.0-trixie`, ajouter `-e QTWEBENGINE_DISABLE_SANDBOX=1 -e
    QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox` (sinon QGIS quitte sans écrire `checks.log`) ; ce banc y finit en
    segfault (139) à un endroit variable, sur `main` aussi : la LTR fait foi.
  - Tout `tests/unit/ui/widgets` aussi (`-n 4`, 75 s) : l'ensemble large n'en joue que onze fichiers, et la #203 en a
    laissé un rouge sans le voir.
  - Tests unitaires, « l'ensemble large » : `tests/unit/ui/widgets/test_{panels_board,panels_window,
    panel_duo_actions,duo_edit,module_tab,widget_edit_lock,panel_inline_edit,panel_workflow,panel_split,
    relations_view}_qt.py`, `tests/unit/core/modules`, `tests/unit/ui/layout`, `tests/unit/ui/controllers`, sous PyQt5
    et PyQt6 (`FILTERMATE_TEST_QT_BINDING=PyQt6`). Voir « Suite unitaire » pour les trois tests à désélectionner et
    les quatre échecs connus. Environ 4 200 tests, 4 à 6 minutes.
  - Une revue `opus-reviewer` par PR : elle a trouvé à chaque fois au moins un vrai défaut (perte de saisie, session
    ouverte pour rien, coût PostgreSQL sur le fil principal).

### Lot 5 — Widget « Choisir » (Une · Plusieurs · Expression) — fait (#132, #133)

- Conception : `docs/superpowers/specs/2026-12-22-widget-choisir-une-plusieurs-design.md`.
- Vérifié : bancs `check_pick_several` (27/27 sur LTR et QGIS 4), `check_panel_raster`, `check_panel_inline_edit` ;
  revue adversariale (14 points, ceux de filtre, de comptes et de confidentialité corrigés). Non lancés faute d'un
  `.copc.laz` sur la machine : `check_panel_cloud`, `check_panel_cut` (seul le nombre d'entrées y change).
- **Gardés** par Simon le 23/12/2026 : « Tout » décoche tout (rien de coché garde tout) ; les segments restent visibles sur
  une liste en « Plusieurs » ou « Expression » dans une carte de listes nommées ; un NULL coché élargit un passage
  valeurs → liste à « Plusieurs » ; « Liste · Valeurs » sous « Choisir » ; « Affiché par » ne prend qu'un champ, et
  il est grisé sur une liste de valeurs (changé dans le formulaire).
- Laissé : une expression ne mène ni les couches liées ni les listes sous elle dans une carte ; les effectifs dans
  la liste à cases ; la conversion des `values` existants.

## Restes, hors de ces lots

Petits lots indépendants, à prendre entre deux lots ou quand Simon le demande.

**Du rapport d'audit**

- Ses lots 2 (rangée d'onglets, O2 à O16), 3 (liens des duos, D3 à D15), 7 (fenêtre, F3 à F12, S2 à S9), 8 (session
  de mise en page, M2 à M14). Son lot 4 (création simplifiée, axe A) est conçu (#136, #137) et codé en partie (PR 0 à 2 : #139, #141, #142,
  #144) ; la suite (PR 3 et 4) a son propre prompt : `2026-12-22-creation-simplifiee-reprise-prompt.md`.
- Ses décisions de fin de rapport que la proposition n'a pas tranchées : ordre des onglets (O8), création (axe A),
  fusion des jumeaux (D9), Annuler après la suppression d'un panneau (C6).
- Restes du lot 1 : la garde de zone (D2) ne couvre ni `set_module` de l'agent ni un widget glissé vers un autre
  panneau ; le refus est dit après la fin de la session ; « Not linked » dit aussi un lien défait.
- `run_gui_smoke.py` : quinze contrôles en échec sur `main` avant comme après le lot 1 (six « sizing », « agent
  undo: EXPLORING open alone… », huit étapes « modules »). À trier : étapes en retard sur le code, ou défauts réels.

**Des journaux du 21/12**

- Refus en rafale de tous les filtres PostgreSQL (« connexion perdue » alors que la base répond) : cause inconnue.
  **Reproduire avant de toucher à la reprise** (terminer le backend sous QGIS dans le banc PostGIS) ; #83 journalise
  ce que dit le fournisseur.
- `uniqueValues` lève sur un champ de dictionnaires ou de listes (json, hstore, tableau) : corrigé pour
  `propose_panels` seulement ; restent `adapters/modules/rows.py`, `chooser_fields.py`, `chooser_rows.py`,
  `ready_duos.py`, les outils de description et de style.
- L'expression d'affichage d'EXPLORING oscille (`represent_value("status")` jugée invalide à chaque changement de
  couche, `ui/controllers/exploring_controller.py`).
- `core/geometry/spatial_index.py` journalise « Successfully created spatial index » quand rien n'est créé.
- Un filtre lancé avec des cibles cochées mais sans prédicat ne filtre que la source, sans rien dire.

**Du correctif #95 (deux relations entre les mêmes couches)**

- Quand le choix d'un panneau ne sélectionne rien, Filtrer de FILTERING répond « Le widget de sélection a perdu
  l'entité » : message trompeur, à remplacer par un mot sur le choix du panneau (34 catalogues).
- Vue Relations : deux liens entre les mêmes cartes se dessinent l'un sur l'autre ; `relations_map.reach` allume des
  couches que le filtrage ne touche pas quand les liens forment une boucle (déjà vrai avant #95).
- L'union « début ou fin » n'est pas réglable : deux relations aux rôles différents entre les mêmes couches sont
  toujours suivies ensemble. À décider avec Simon si le besoin se présente.
- `Reading._groups` n'a pas de test sans QGIS ; le contrôle de vitesse de `check_facets.py` dépasse son délai sous
  QGIS 4.5 chargé, sur `main` aussi.

**Suite unitaire**

- La suite entière (`tests/unit`, environ 9 650 tests) a donné le 21/12, sur `main` après #92, 17 échecs et une
  erreur de collecte. L'erreur est dans `tests/unit/adapters/qgis/test_raster_alpha_band.py` ; des échecs sont dans
  `tests/unit/infrastructure/parallel/test_sequential_no_pause.py` ; la liste complète n'a pas été gardée. Ces deux
  fichiers passent quand on les lance seuls sur `main` : des tests qui dépendent de l'ordre. La comparaison de la
  suite entière avec l'état d'avant #91 n'a pas abouti (plus de 55 minutes sur la machine chargée). À refaire en
  gardant la liste, puis isoler le test qui pollue les autres.
- Même cause sans doute pour les échecs vus le 21/12 avec `-n 4` sur `tests/unit/ui`, `tests/unit/core/modules`,
  `tests/unit/core/domain`, `tests/unit/adapters/modules` et `tests/unit/agent` : six sous PyQt5 et sept sous PyQt6,
  avec le lot 2 comme sur un export de `main` d'avant lui (#100), avec la même commande. Deux dans
  `tests/unit/ui/widgets/test_duo_edit_qt.py`, deux dans `tests/unit/ui/widgets/test_panel_inline_edit_qt.py`, un dans
  `tests/unit/ui/widgets/test_module_tab_qt.py` (PyQt5), un ou deux dans
  `tests/unit/ui/widgets/test_choice_follower_qt.py`. Ces fichiers passent quand on les lance seuls (258 tests, sous
  PyQt5 comme sous PyQt6). Les tests qui les polluent restent à isoler ; piste notée par la session des icônes :
  trois tests de contrôleurs faussent `qgis.core` pour les suivants.
- Dans l'ensemble large du lot 6 (voir sa section), lancé d'un seul bloc :
  - trois tests ne finissent pas (cent panneaux), sur `main` aussi ; les désélectionner :
    `test_panel_workflow_qt.py::test_the_bar_does_not_offer_a_copy_at_the_maximum_number_of_panels`,
    `test_panel_workflow_qt.py::test_the_chip_greys_what_cannot_succeed_during_a_session_of_every_panel`,
    `test_panel_split_qt.py::test_a_split_that_cannot_be_made_opens_no_session` ;
  - quatre échouent par l'ordre, sur `main` aussi, et passent seuls :
    `test_duo_edit_qt::test_the_menu_of_a_widget_passes_it_to_the_other_half`,
    `test_duo_edit_qt::test_a_height_given_in_a_session_is_kept_in_the_project_read_again_and_undone`,
    `test_panel_inline_edit_qt::test_widget_metadata_is_edited_from_its_header_and_is_undoable`,
    `test_panel_inline_edit_qt::test_a_count_has_neither_a_name_to_hide_nor_an_icon_to_choose` ;
  - quand plusieurs fichiers sont collectés, `qgis.core.QgsVectorLayer` est un Mock : un test qui passe par
    `LayoutEditor._numeric` le neutralise (`monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row:
    None))`).

**Bancs**

- `check_panel_scroll.py` : un échec sur 74 sous QGIS 3.44 (« alone in its tab, it has the height of the dock and
  no more »), sur un export de `main` d'avant le lot 1 comme après.
- `check_panel_cut.py` et `check_panel_cloud.py` rendent leurs contrôles par le lanceur qui monte le nuage
  (`bench_cloud_at.sh`, voir « Règles de travail ») ; `check_panel_cut.py` ne rendait rien par l'autre.
- `check_modules_workflow.py` et `check_agent_chat.py` se lancent par `python3`, pas par `qgis --code` (ils s'y
  arrêtent sur une demande du trousseau, sans contrôle réussi ni échec) : `bench_py_at.sh`.

## Règles de travail

- **Dépôt.** Tout se fait sur le dépôt privé (remote `private`, `gh … -R imagodata/filter_mate-private`), branches
  depuis `private/main`. Rien sur `origin` (public) sans demande de Simon. Pas de force-push.
- **Worktree.** Le checkout principal est partagé par plusieurs sessions : n'y lancer ni `checkout`, ni `pull`, ni
  `stash`, ni `reset`. Travailler dans son propre worktree, dans un dossier nommé `filter_mate`.
- **Vérifier.** La CI est coupée exprès : tout se vérifie en local. Tests unitaires (`python3 -m pytest -q tests/unit
  -p no:cacheprovider`), lint (`python3 -m flake8 --extend-exclude=tests,scripts,website,docs --count`), bancs QGIS
  sans écran (skill `qgis-headless-bench`, images `qgis/qgis:ltr` et `latest`). Une seule QGIS lourde à la fois sur
  cette machine ; un banc en échec sous charge se rejoue seul, et se compare à un export de `main` avant d'accuser
  le changement. Ne jamais lancer ni fermer le QGIS de Simon. Quand une autre session Claude travaille sur la machine
  (`ListAgents`), la prévenir avant chaque banc et après (`SendMessage` : « Machine libre ») ; ne pas lancer de banc
  pendant le sien.
- **Sur le poste WSL de Simon** (là où le lot 1 a été fait). Les notes de mémoire et les skills cités ici n'y sont
  pas tous. Pas de `pytest` nu (la mémoire sature) : `bash ~/dev/fm-audit-2026-12-18/finish/ut.sh <worktree> <5|6>
  <tests…>`. Bancs : `LG=en bash ~/dev/fm-audit-2026-12-18/finish/bench.sh <worktree> <nom> <ltr|4.4.0-trixie>
  <check_…>`, qui prend le verrou commun et copie le worktree à ce moment-là (ne pas y toucher tant qu'un banc
  attend). `bash ~/dev/fm-lots-2026-12-21/bench_at.sh <dépôt> <commit> <nom> <image> <check_…>` joue un banc sur
  l'export d'un commit, et `BENCH_FROM=<commit>` y pose les bancs d'un autre : le rouge sur `main` d'avant. Dans
  le même dossier, `bench_cloud_at.sh` (mêmes arguments) joue les bancs qui lisent un nuage de points, et
  `bench_py_at.sh <dépôt> <commit> <nom> <check_…>` ceux écrits pour `python3`. `ENVS="-e FM_ONLY=reads"` passe une
  variable au banc. Tous prennent le verrou commun eux-mêmes. Pas d'image QGIS 4.5 : `4.4.0-trixie` à la place,
  `latest` y est une 4.3 ; `release-3_28` y est.
- **Sur le poste P1160019** (23/12/2026) : ni `~/dev/fm-audit-2026-12-18` ni `~/dev/fm-lots-2026-12-21`. Tests par le
  venv `~/.cache/filter_mate/test-venv` (`QT_QPA_PLATFORM=offscreen … -m pytest`, `FILTERMATE_TEST_QT_BINDING=PyQt6`
  pour Qt6), bancs par `docker run` direct (commande en tête de `check_panels_window.py`, `-m 3g`) sur une copie
  gelée (`git archive`). Docker Desktop peut être arrêté : le démarrer (note de mémoire du banc).
- **Fusionner au fur et à mesure.** Dès qu'un lot ou une PR est vérifié : `bash scripts/prepare_plugin_zip.sh` puis
  `python3 scripts/publish_qgis.py dist/filter_mate_v*.zip --validate-only` (plus de cinq minutes, en arrière-plan),
  pousser, ouvrir la PR, fusionner dans une commande à part (`gh pr merge N -R … --merge`), sans redemander. Les
  constats non bloquants d'une revue partent dans une PR de suivi.
- **Revue.** Avant un commit non trivial, une revue de correction indépendante (sous-agent `opus-reviewer`) ;
  l'exploration de plusieurs fichiers va à `haiku-scout`.
- **Compatibilité.** Qt5 et Qt6 (skill `pyqgis-qt-pitfalls`) ; un projet enregistré par la 5.1 se relit ; toute
  chaîne visible passe par les 34 catalogues.
- **Bases de l'utilisateur.** FilterMate ne crée pas d'index dans la base PostgreSQL de l'utilisateur à
  l'enregistrement d'une couche (demande de Simon du 21/12). Ne pas se connecter à ses serveurs ; demander avant de
  lire une copie locale de ses données.
- **Profil QGIS 4 de Simon.** N'y installer un build que sur sa demande, QGIS fermé, en lisant d'abord ce qui y est
  installé (note de mémoire « Mettre à jour le profil QGIS 4 »).
- **Sobriété.** Réutiliser un mécanisme existant plutôt qu'ajouter une option ou un bouton ; pas de doublon de
  panneau, de duo ni de widget (directions de Simon du 21/12).

## Compte rendu attendu en fin de lot

En français, court : ce qui est fusionné (numéros de PR), ce qui a été vérifié et dans quel QGIS, ce qui ne l'a pas
été, ce qui reste, et les questions pour Simon dans un dernier paragraphe à part. Puis mettre à jour la section
« État » de ce fichier et les notes de mémoire.
