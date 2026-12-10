# Graphiques cliquables, widgets liés par la sélection, camemberts — note de conception

Date : 2026-12-08, mise à jour le 2026-12-10 · Taille : projet (quatre PR, un plan par PR) · Demande de Simon du 2026-12-08 après-midi, après
l'audit du même jour (`docs/audits/2026-12-08-panneaux-exploring-historique.md`, § 8 « barres cliquables », « plage à
brosser »).

## Intention

Les graphiques d'un panneau (barres des catégories, histogramme) ne font qu'afficher. Simon veut s'en servir pour
**agir** : cliquer une barre pour sélectionner les entités de la couche, voir les autres widgets du même panneau se
recalculer sur cette sélection, puis filtrer s'il le décide. Il veut aussi d'autres formes de graphiques, comme les
camemberts. Le panneau devient un petit tableau de bord exploratoire : on regarde, on clique, on voit la répartition
de ce qu'on a choisi, et on filtre quand c'est le bon jeu.

## Ce que Simon a décidé (2026-12-08)

1. **Un clic sélectionne sur la carte** (réponse A) : les entités de la valeur cliquée passent en sélection QGIS tout
   de suite ; les autres widgets du panneau se recalculent sur cette sélection ; **Filtrer applique ensuite**. Un clic
   ne coche pas un critère en direct (B) et ne filtre pas la couche immédiatement (C).
2. **Le panneau suit la sélection QGIS de sa couche, quelle qu'en soit l'origine** : outil de sélection de la carte,
   EXPLORING, table attributaire, autre extension. Une sélection faite à la main fait réagir les graphiques.
3. **Construction** : étendre le dessin maison actuel (option 1). Pas de QtCharts (absent de certaines installations
   QGIS, Windows OSGeo4W et Qt6), pas de page web embarquée (QtWebEngine lourd, souvent absent).
4. Il a lu sans les corriger les propositions du concepteur jouées en retour (clic, lien, Filtrer, formes) ; elles
   sont reprises ci-dessous comme « appel du concepteur ».
5. **Deux graphiques de la même couche se croisent** (réponse B, 2026-12-10) : la sélection est ce qui satisfait le
   choix du premier **et** celui du second ; le dernier clic ne remplace pas le choix de l'autre graphique (§ 1 bis).

## Objectifs

- Cliquer une barre, une part ou une classe d'histogramme sélectionne ses entités dans QGIS.
- Les stats et les graphiques d'un panneau montrent la sélection de leur couche par-dessus le total.
- Filtrer écrit les valeurs cliquées comme conditions du panneau, composées par le lanceur avec les autres.
- Deux formes nouvelles pour les catégories : camembert et anneau, cliquables de la même façon.

## Non-objectifs

- Pas de courbe dans le temps pour les dates dans ce projet (pourrait suivre si Simon la veut).
- Pas de lien entre panneaux : c'est un chantier à part, décidé le 08/12, forme encore à concevoir avec Simon.
- Pas d'actions carte (zoom, clignotement) depuis un graphique : lot 7 de l'audit.
- Pas de sélection pour les services web (WFS, OGC API) : leurs valeurs ne sont déjà pas lues par les graphiques
  (`_refuse_web_service`), le graphique reste muet comme aujourd'hui.

## Anti-objectifs (ce qui en ferait un échec même si « ça marche »)

- Un clic qui **filtre** la couche ou écrit l'historique : c'est l'option C, refusée.
- Un panneau qui fige QGIS sur une grosse couche à chaque sélection.
- Une sélection écrasée sans que l'utilisateur l'ait demandé par un clic dans le graphique.
- Une boucle : la sélection écrite par le graphique, relue comme une sélection « d'ailleurs », qui efface son propre
  choix.

## Ce qui existe (main, 2026-12-08)

- Quatre sortes de widgets (`core/modules/widget_types.py`) : `range`, `values` (filtrent), `stat`, `chart`
  (montrent, `SHOWING`). Un graphique a deux modes : `categories` (barres horizontales, les 8 valeurs les plus
  fréquentes et une barre « autres », `MAX_BARS`) et `histogram` (10 classes, `HISTOGRAM_BINS`).
- Le dessin : `ChartView` (QPainter, `ui/widgets/row_controls.py`), dans `ChartControl`, sans aucun gestionnaire de
  souris. Les barres viennent de l'hôte (`set_bars`), jamais lues par le contrôle.
- Les barres et les stats sont lues sur la couche **telle que filtrée** (`adapters/agent/agent_widgets.py` :
  `stat_value`, `_field_values`, `chart_bars`, plafond `MAX_STAT_FEATURES`, services web refusés).
- Le recalcul : `ui/controllers/widgets_driver.py`, un minuteur (`refresh_stats`) relancé par `subsetStringChanged`
  et les signaux de modification des couches (`CHANGES`) ; un hôte n'est relu que s'il est visible.
- Deux sortes d'hôtes partagent les contrôles : les onglets de panneau (`ModuleTab`, non immédiats : leurs
  modifications attendent Filtrer) et le tableau de bord de l'AGENT (`DashboardWidgetsHost`, immédiat).
- Le lanceur des panneaux compose les conditions des lignes qui en ont une ; les lignes `SHOWING` sont sautées.
  Depuis #837 (2026-12-10), Filtrer d'un panneau est une passe asynchrone (`adapters/modules/panel_pass.py`,
  `core/modules/apply_plan.py`) ; `runner.apply` n'existe plus ; le widget `cross` s'appelle `spatial` ; Filtrer,
  Unfilter et Reset de FILTERING sont refusés pendant une passe de panneau.

## Approches considérées

1. **Étendre `ChartView` (QPainter)** — retenue. Détection du clic par géométrie des barres déjà calculée au dessin ;
   formes nouvelles dans la même classe ; aucune dépendance ; même rendu Qt5 et Qt6 ; les bancs existants
   (`run_gui_smoke.py`, `check_modules_workflow.py`) s'étendent.
2. **QtCharts** — rejetée : le module n'est pas livré partout ; une part des utilisateurs verrait un panneau cassé.
3. **Page web embarquée (QtWebEngine + bibliothèque JS)** — rejetée : lourde, lente à l'ouverture, absente de
   nombreuses installations, et un pont JS ↔ Python de plus à maintenir.

## Conception

### 1. Le clic sélectionne (appel du concepteur)

- **Clic** sur une barre, une part ou une classe : la sélection QGIS de la couche du graphique devient les entités de
  cette valeur (remplace la sélection précédente). **Ctrl+clic** ajoute ou retire la valeur. **Clic dans le vide**
  ou **Échap** (le graphique ayant le focus) : sélection vidée. Un clic simple sur la seule valeur déjà choisie la
  retire.
- **Barre « autres »** : sélectionne les entités dont la valeur n'est aucune des barres nommées (NULL compris quand
  NULL n'a pas sa barre).
- **Histogramme** : un clic sélectionne la classe (`low <= x < high`, la dernière classe fermée à droite) ; un
  **glisser** sélectionne l'intervalle couvert (brossage), arrondi aux bords des classes touchées.
- **Écriture** : `layer.selectByExpression(expr, Qgis.SelectBehavior.SetSelection)` (ou `AddToSelection` /
  `RemoveFromSelection` pour Ctrl), avec une expression **QGIS** construite par `QgsExpression.quotedColumnRef` /
  `quotedValue`. Pas l'expression SQL du fournisseur : la sélection passe par le moteur d'expressions de QGIS.
- **Le choix du graphique** (`picked`) : la liste des valeurs cliquées (catégories, `None` pour NULL, un marqueur pour
  « autres ») ou l'intervalle `[low, high]` (histogramme), tenue par le contrôle et mise en évidence au dessin
  (contour, couleur pleine ; les autres barres un ton plus pâle tant qu'un choix existe). Avec plusieurs
  graphiques de la même couche dans l'hôte, la sélection écrite est le croisement de leurs choix (§ 1 bis).
- Le contrôle émet `changed` avec `picked` comme toute ligne, après la pause habituelle (`APPLY_DELAY_MS`) ; la
  sélection, elle, est écrite **tout de suite** au clic (retour visuel sur la carte sans attendre).

### 1 bis. Deux graphiques de la même couche : choix croisés (décision 5)

- **Portée** : les graphiques d'un même hôte (un onglet de panneau, ou le tableau de bord de l'AGENT) sur la même
  couche. Chaque graphique garde son propre `picked`.
- **Sélection écrite** : à chaque clic, le contrôle ne sélectionne plus seul ; l'hôte recompose la sélection de la
  couche comme le **ET** des expressions de tous ses graphiques de cette couche qui ont un choix (dans un graphique,
  Ctrl+clic ajoute des valeurs : **OU** entre ses valeurs). `selectByExpression(..., SetSelection)` avec cette
  expression composée ; un graphique sans choix ne contraint rien ; plus aucun choix → sélection vidée.
- **Exemple** : « type » clique *école*, puis « commune » clique *Lyon* → les écoles de Lyon sont sélectionnées ; un
  clic sur *collège* dans « type » donne les collèges de Lyon (le choix de « commune » reste).
- **Affichage** : chaque graphique montre ses valeurs choisies en évidence (§ 1) et, en calque, la part de la
  sélection croisée (§ 2) : « commune » montre combien d'écoles par commune, ce qui guide le clic suivant.
- **Vider** : clic dans le vide ou Échap dans un graphique retire **son** choix seulement ; la sélection se recompose
  avec les autres. Une sélection d'ailleurs (outil carte, table, EXPLORING) efface les `picked` **en attente** de tous
  les graphiques de la couche dans l'hôte (règle du § 3, étendue à l'ensemble).
- **Boucle** : l'hôte garde l'ensemble d'identifiants qu'il vient d'écrire (comme le § 3 bis le prévoit pour un
  graphique seul).
- **Filtrer** : chaque `picked` appliqué devient une condition de ligne (§ 3) ; le lanceur les compose déjà par ET,
  ce qui donne le même jeu que la sélection croisée.
- **Hors portée** : deux panneaux différents sur la même couche ne se croisent pas (chacun réécrit la sélection
  QGIS par son clic ; les graphiques de l'autre panneau la montrent, § 2). Le lien explicite entre panneaux reste un
  chantier à part.
- **Où** : `ChartControl` émet son `picked` ; la composition vit dans l'hôte (`ModuleTab`, `DashboardWidgetsHost`)
  ou dans une fonction pure partagée (`core/modules/chart_picks.py` : `selection_expression(charts)`), testée seule.

### 2. Le lien des widgets par la sélection (décision 2)

- Le pilote (`widgets_driver`) se connecte aussi à `selectionChanged` de chaque couche affichée, **sur une fente à
  part** : elle relance le minuteur avec un délai court (150 ms, anti-rafale), sans compter un changement de données
  (`_layer_changes` ne bouge pas : les lectures des plages restent valides).
- **Stats** : quand la couche a une sélection, la stat se calcule sur les entités sélectionnées *visibles* (dans le
  filtre courant) et s'affiche « valeur sélection / valeur totale » (ex. « 42 / 310 » pour un compte, « 12,5 / 9,8 »
  pour une moyenne). Sans sélection, comme aujourd'hui.
- **Graphiques** : deux jeux de barres, le total (pâle) et la part sélectionnée (pleine) par-dessus, mêmes classes,
  mêmes catégories que le total (les catégories ne se réordonnent pas quand on sélectionne). Un camembert montre la
  sélection en parts pleines et le reste pâle.
- **Lecture de la sélection** : `QgsFeatureRequest().setFilterFids(layer.selectedFeatureIds())`, sans géométrie, un
  seul attribut, sur la couche filtrée ; même plafond `MAX_STAT_FEATURES` que le total (au-delà, la part sélectionnée
  n'est pas montrée et le graphique le dit en note). Services web refusés comme aujourd'hui.
- **Origine indifférente** : le pilote ne distingue pas qui a sélectionné. Les widgets d'**autres** panneaux sur la
  même couche réagissent aussi (c'est la même sélection QGIS) ; le lien *explicite* entre panneaux reste un chantier
  à part.
- **Les listes de valeurs et les plages ne changent pas** dans ce projet (pas de compteur par valeur, pas de calque
  sélection sur l'histogramme des plages) : appel du concepteur, pour tenir la taille ; candidat à une suite.

### 3. Filtrer écrit les valeurs cliquées (appel du concepteur)

- Un graphique avec un `picked` non vide **a une condition** : catégories → `champ IN (…)` (avec `IS NULL` et le cas
  « autres » → `NOT (champ IN (…nommées…))` et la gestion de NULL), écrite comme `condition_values` ; histogramme →
  `champ >= low AND champ < high` (dernière classe `<=`), écrite comme `condition_range`. Une nouvelle fonction
  `condition_chart` dans `widget_types.py`, et `kinds.py` donne au graphique le rôle « montre et filtre quand il a un
  choix ».
- Le lanceur la compose avec les autres conditions du panneau (`recomposed`, `fingerprint`, `state_of` : rien de
  nouveau, une condition de ligne de plus). L'historique, Undo, les favoris et le défiltrage la voient comme celle
  d'une liste de valeurs.
- **`picked` est enregistré** dans la description du panneau (dans le `.qgz`, comme `chosen` d'une liste) : après
  Filtrer, le graphique montre quelles valeurs filtrent la couche. La **sélection**, elle, n'est jamais enregistrée
  (QGIS ne l'enregistre pas).
- **Choix en attente et sélection d'ailleurs** : un `picked` **pas encore appliqué** est effacé quand la sélection de
  la couche change sans venir du graphique (sinon Filtrer appliquerait des valeurs que la carte ne montre plus). Un
  `picked` **appliqué** (il filtre la couche) n'est pas touché par une sélection : c'est un critère, plus un choix
  exploratoire. Le contrôle ignore la sélection qu'il vient d'écrire lui-même (drapeau posé autour de
  `selectByExpression`).
- **Tableau de bord de l'AGENT** (hôte immédiat, sans bouton Filtrer) : le clic sélectionne et le lien fonctionne,
  mais `picked` n'y devient **jamais** une condition (sinon un clic filtrerait aussitôt : l'option C refusée).
- Après Filtrer, la sélection reste celle de QGIS (les entités sélectionnées encore visibles le restent).

### 3 bis. Réponses à la relecture « constructeur » (appels du concepteur, 2026-12-08)

- **Ce que montre un graphique dont le choix filtre la couche** : il se lit « filtré par tout sauf lui-même »,
  comme une plage (`_range_bars`, `other_filters`, lectures gardées en cache). Après Filtrer sur « A, B », toutes
  les catégories restent, A et B pleines, les autres pâles ; on élargit ou change le choix sans défiltrer. La PR 3
  reprend ce mécanisme (c'est elle qui grossit).
- **`picked` fige les catégories nommées** au moment du clic : pour « autres », il garde la liste des valeurs
  nommées alors (`others_of`), et la condition `NOT (champ IN (…))` se rejoue telle quelle depuis le `.qgz` ;
  pour l'histogramme, il garde les bornes exactes `[low, high]`, pas un numéro de classe. L'empreinte (`settings`)
  et l'historique voient donc une condition stable.
- **Rôle** : un rôle nouveau, « montre, filtre quand il a un choix » (`SHOWS_PICKS`), enregistré dans
  `kinds.register` et lu par `apply_plan.plan`. Il **échappe** à la règle « une seule ligne filtre ce champ »
  (`rows.py`, `model.moved_row`) : un graphique et une liste de valeurs sur le même champ composent leurs
  conditions par ET. Les panneaux enregistrés ne changent pas (un graphique sans `picked` ne filtre rien).
- **Choix en attente et enregistrement** : seul un `picked` **appliqué** est gardé. Au chargement (`clean_chart`),
  un `picked` qui n'est pas dans les conditions appliquées de sa couche est retiré : il serait revenu sans la
  sélection qui le montrait.
- **EXPLORING** réagit à une sélection écrite par un graphique comme à toute sélection (décision 2 : c'est la même
  sélection QGIS ; s'il suit la sélection et zoome, c'est le réglage de l'utilisateur). Contre la boucle : le
  graphique garde l'ensemble des identifiants qu'il vient de sélectionner ; un `selectionChanged` qui laisse la
  sélection égale à cet ensemble ne compte pas comme « d'ailleurs ». Un test du banc couvre EXPLORING en mode
  sélection (le sélecteur d'entité ne doit pas effacer le choix du graphique).
- **Tableau de bord de l'AGENT** : `picked` y reste en mémoire, jamais enregistré ; `condition` et `reflected` de
  `core/agent/widgets.py` l'ignorent.

### 4. Formes nouvelles : camembert, anneau (appel du concepteur)

- Un champ `shape` sur les graphiques en catégories : `bars` (défaut, l'existant), `pie`, `donut`. Les histogrammes
  restent en barres.
- Même données (`category_bars`, 8 parts et « autres »), même clic, même calque sélection ; légende à droite (libellé
  et compte), élidée comme les barres ; hauteur fixe raisonnable (≈ 120 px) pour ne pas allonger le panneau.
- L'agent peut les créer : `make_chart(..., shape=)`, `clean_chart` (une forme inconnue → `bars`), `summary_chart`,
  le schéma de l'outil de widget, la skill `modules` et ses évaluations.
- Le choix de la forme dans le mode édition des panneaux : une option de la ligne graphique. **À coordonner** avec la
  session des panneaux composites (PR 3, lot 2), qui modifie l'éditeur.

## Livraison (quatre PR, dans l'ordre)

1. **Le clic sélectionne** : hit-test dans `ChartView`, `picked` et sa mise en évidence, écriture de la sélection
   croisée des graphiques de l'hôte (§ 1 bis), Ctrl, Échap, « autres », brossage de l'histogramme. Tests unitaires du hit-test et des expressions ; un jeu
   `FM_ONLY=charts` dans `run_gui_smoke.py` (clic simulé → sélection de la couche).
2. **Le lien par la sélection** : fente `selectionChanged` du pilote, lecture des entités sélectionnées, calque
   sélection des graphiques, stats « sélection / total », effacement du `picked` en attente sur une sélection
   d'ailleurs.
3. **Filtrer écrit les valeurs cliquées** : `condition_chart`, rôle de `kinds.py`, lanceur, enregistrement de
   `picked`, exclusion du tableau de bord de l'AGENT ; `check_modules_workflow.py` étendu (clic → Filtrer → filtre →
   Undo).
4. **Camembert et anneau** : `shape`, dessin, légende, agent (outil, skill, évaluations), option dans l'éditeur
   (après accord avec la session PR 3).

## Contraintes

- QGIS 3.22 à 4.x, Qt5 et Qt6 (enums complets, `pyqgis-qt-pitfalls`) ; `Qgis.SelectBehavior` n'existe qu'à partir de
  3.22 : vérifier, sinon `QgsVectorLayer.SetSelection`.
- Thread principal seulement pour la lecture ; plafond `MAX_STAT_FEATURES` ; pas de lecture des services web.
- Chaînes visibles traduites dans les 34 catalogues (contexte `AgentWidgets` des contrôles).
- Coordination : la session des panneaux composites (PR 3) prend L1, W3, W7, L6, L8, W6, A1 et modifie le lanceur et
  l'éditeur ; ce projet touche `row_controls.py`, `widgets_driver.py`, `widget_types.py`, `kinds.py`. Son lot 2 est
  fusionné (#837) : la PR 3 de ce projet part de la passe asynchrone (`panel_pass.py`) et l'option de forme de la
  PR 4 se coordonne encore avec elle pour l'éditeur.

## Laissé au constructeur

- La géométrie exacte (marges, épaisseur du contour, couleurs pâles en thème sombre) dans l'esprit du dessin actuel.
- Le nom du marqueur « autres » dans `picked` (une valeur sentinelle sérialisable en JSON).
- La forme exacte de la note quand la sélection dépasse le plafond.
- Les noms des tests et des étapes du banc.
