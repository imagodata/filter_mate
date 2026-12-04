# Mode Édition des panneaux — plan d’implémentation

## Objectif validé

Intégrer dans FilterMate le mode Édition approuvé dans la maquette locale
`work/mockups/filtermate-localhost`, avec les composants Qt existants.

Une ligne est une unité composée de son pushbutton, son libellé et tous ses
contrôles. Le tampon inclut notamment la valeur, le type, les segments et
l’expression. Le déplacement conserve les objets, les signaux et le contexte
fonctionnel d’origine.

## Architecture

- Modèle Python pur, versionné : ordre complet des onglets des deux rails,
  regroupement des sections détachées et emplacement des lignes.
- Entrée indépendante `FilterMate/ui_layout` du projet QGIS. Les onglets métier
  gardent leur stockage `FilterMate/modules` et leurs historiques existants.
- Contrôleur Qt de disposition : mode Édition commun, barre Annuler / Rétablir /
  Abandonner / Terminer, poignées, déplacements et restauration du projet.
- Adaptateurs des lignes natives : déplacer les widgets et layouts existants,
  sans reconstruire les contrôles ni recopier leurs paramètres.
- Les lignes empruntées gardent leur propriétaire fonctionnel. Un panneau mixte
  expose des actions nommées pour les contextes empruntés ; déplacer une ligne ne
  fusionne pas implicitement deux analyses indépendantes.
- Les sections natives conservent leurs zones historiques ; les onglets métier
  peuvent changer de zone comme aujourd’hui. Dans chaque rail, les onglets natifs
  et personnalisés peuvent être intercalés et leur ordre est conservé.
- Ajout demandé pendant l’implémentation : choix des pushbuttons d’EXPLORING,
  avec leur ordre et leur visibilité par type de couche, enregistrés dans le
  projet. Les modes de liaison/suivi gardent leur état quand leur bouton est
  masqué. Un outil interactif déjà posé sur la carte est rangé avant de masquer
  son bouton, comme dans le comportement existant du plugin.

## Étapes

- [x] 1. Modèle et stockage : validation, normalisation, déplacements, format futur
  protégé et restauration des éléments encore présents.
- [x] 2. Mode commun : commandes, historique de disposition, verrouillage des
  gestes hors édition, garde des traitements et annulation de la session.
- [x] 3. Lignes natives et métier : déplacements des blocs complets au sein d’un
  onglet et entre onglets, indication d’insertion, survol des onglets et défilement.
- [x] 4. Rails et panneaux : ordre intercalé, détachement/regroupement existants,
  sauvegarde dans le projet et adaptation aux onglets créés ou supprimés.
- [x] 5. Cycle de vie : rechargement sans traitement, restauration des widgets avant
  suppression de leur hôte, arrêt des gestes et des timers au changement de projet.
- [x] 6. Tests ciblés Python et Qt : identité des widgets, signaux, valeurs,
  annulation/rétablissement, format futur, rechargement, projets indépendants et
  absence de filtre/export déclenché par la disposition.
- [x] 7. Revue du diff et compte rendu des vérifications et limites.

## Contraintes de validation

- Qt5 et Qt6 via `qgis.PyQt`, énumérations scopées, dialogues non modaux.
- Chaînes visibles traduisibles ; conserver le style et les dimensions du plugin.
- Aucun lancement de filtre/export pendant l’édition ; aucune écriture de filtre
  lors de la restauration de la disposition.
- Ne pas écraser une disposition enregistrée dans un format plus récent.
- Ne pas mélanger l’historique de disposition avec celui des filtres.
- Ne pas modifier le plugin installé dans QGIS ni déployer sans demande.
- La maquette localhost reste indépendante et disponible.

## Environnement constaté au début de la reprise

Les environnements PyQt5 et PyQt6 sont disponibles dans
`~/.cache/filter_mate/test-venv`. Les démons Docker local et Desktop sont absents
dans cette session : les tests d’intégration PyQGIS seront exécutés si un runtime
devient disponible ; leur absence sera signalée séparément des tests Qt réussis.
La poursuite décrite en fin de document a ensuite trouvé un runtime Windows
existant et exécuté une recette PyQGIS isolée, sans installation du plugin.

## Fonctionnement livré dans le dépôt

« Modifier la disposition » dans le titre du dock, ou `Ctrl+Maj+E`, ouvre le mode
commun. Une ligne complète se déplace depuis son pushbutton ou sa poignée,
directement dans une page ou via le sélecteur de destination. Les onglets se
réordonnent sur les rails et peuvent être détachés ou regroupés avec leurs menus.
Le bouton de création permet aussi de commencer par un onglet vide.

« EXPLORING… » ouvre une liste non modale : cases à cocher pour la visibilité,
glisser-déposer pour l’ordre et choix du type de couche. Le bouton « Autres
outils » peut être masqué, puisque la commande d’édition du titre reste
disponible. Annuler / Rétablir synchronisent aussi la liste ouverte.

Les gestes mettent à jour l’entrée du projet et le marquent modifié. « Terminer »
ferme le mode édition ; enregistrer ensuite le projet QGIS pour conserver les
changements sur disque. « Abandonner » restaure le début de la session.

## Vérifications consignées dans le WIP avant la reprise

Ces résultats sont ceux du WIP retrouvé ; ils sont conservés comme historique.
Les exécutions de la reprise sont détaillées ci-dessous, avec leur périmètre.

- Suite ciblée modèle, stockage, disposition, contrôleurs, hooks du dock et i18n :
  **617 tests réussis** sous Qt5.
- Dernière vérification des composants Qt, incluant la synchronisation du
  sélecteur Exploring lors d’Annuler : **58 tests réussis** sous Qt5.
- Même vérification avec modèles et contrôleurs associés sous Qt6 :
  **207 tests réussis**.
- Les **34 catalogues `.qm`** chargent correctement sous Qt5 et Qt6 ; les
  **30 nouveaux messages** correspondent aux traductions attendues dans chacun.
- Ruff sur les nouveaux modules et les tests concernés ; `git diff --check`.
- Parcours navigateur de la maquette : visibilité et ordre Exploring, récupération
  après masquage complet, lignes et boutons déplacés ensemble, transferts,
  historique, rechargement, panneaux détachés, thèmes et largeur 390 px. Résultats
  et captures dans `work/mockups/filtermate-localhost/validation/`.

La validation Qt utilise des widgets réels avec les services QGIS simulés. Le
chargement du plugin complet dans QGIS et les traitements sur des couches réelles
restent à vérifier dans un runtime PyQGIS. Le plugin installé n’a pas été modifié.

## Bilan de la reprise du 4 décembre 2026

Le WIP a été repris dans son répertoire initial, sans réinitialisation, déplacement
de branche, installation ou publication. Les fichiers de `work/`, dont la maquette
et les anciens artefacts de déploiement, n’ont pas été modifiés. Le diff de livraison
comprend le WIP du mode Édition et les corrections ci-dessous, sans `work/`.

Corrections complémentaires :

- Un geste de rail est annulé au changement de projet. Sa génération empêche une
  fin de glissement tardive de détacher un onglet homonyme du projet suivant.
  Les timers de survol sont arrêtés et l’objet `QDrag` est libéré.
- « Abandonner » conserve le mode ouvert avec son erreur visible si l’écriture de
  la disposition restaurée échoue ; « Terminer » peut ensuite retenter l’écriture.
- Un projet vide retrouve l’ordre natif initial de la session ; il n’hérite plus
  de l’ordre des rails du projet précédent. Cette restauration n’écrit pas le projet.
- Les espacements des lignes personnalisées sont recalculés après leur déplacement,
  même lorsque le mode de hauteur reste identique.
- Lorsqu’une destination enregistrée n’existe plus, une ligne revenue chez son
  propriétaire peut être déplacée à nouveau. L’ancienne référence est retirée avant
  déduplication ; les lignes d’extensions absentes restent conservées.

Les régressions d’annulation sur erreur, de changement de projet pendant un geste,
d’ordre natif hérité et de destination absente ont été reproduites en échec avant
correction, puis vérifiées avec succès.

### Exécutions de cette reprise

Environnement existant : Python 3.12.3, pytest 9.1.1,
`/home/simon/.cache/filter_mate/test-venv/bin/python`, Qt hors écran. Aucun paquet
n’a été installé.

| Vérification | Qt5 | Qt6 |
| --- | ---: | ---: |
| Suite ciblée modèle, stockage, disposition, contrôleurs, hooks du dock et i18n | 429 PASS | 429 PASS |
| Dernier passage après les ajouts et corrections : modèle de disposition, stockage des modules/dispositions et fichier Qt des onglets | 97 PASS | 97 PASS |
| Catalogues `.qm` chargés et 30 nouveaux messages comparés au manifeste | 34/34 | 34/34 |

Ces suites se recouvrent : leurs nombres ne s’additionnent pas. Le passage Qt6 de
429 cas a émis un avertissement de nettoyage d’un répertoire temporaire pytest,
sans échec de test. Le dernier passage vérifie notamment l’identité des contrôles,
leurs signaux et valeurs, la conservation de leur propriétaire, le retour des
lignes natives et personnalisées avant suppression de leur hôte, l’historique,
les formats futurs, l’indépendance des projets et les choix EXPLORING des trois
types de couche. Le rangement d’un outil de carte avant masquage et la conservation
des modes liaison/suivi sont vérifiés avec les services de carte simulés.

Commande du dernier passage, exécutée pour chacune des valeurs `PyQt5` et `PyQt6` :

```bash
FILTERMATE_TEST_QT_BINDING=PyQt5 /home/simon/.cache/filter_mate/test-venv/bin/python -m pytest -q \
  tests/unit/core/modules/test_panel_layout.py \
  tests/unit/adapters/modules/test_store.py \
  tests/unit/ui/widgets/test_module_tab_qt.py
```

Ruff sur les modules et tests concernés et contrôle du diff sans espaces fautifs.
Les modifications de disposition n’appellent pas les mocks de filtre/export ; les
hooks du dock bloquent les tâches avant lecture des contextes métier pendant
l’édition. Le magasin vérifie le format futur à chaque écriture et ne touche ni
`FilterMate/modules` ni les widgets de l’agent.

### État PyQGIS à la fin de la première reprise

`importlib.util.find_spec("qgis")` avec le Python système renvoie `None`.
Les sockets Docker local et Desktop sont absents. Les contrôles Qt utilisent de
vrais widgets Qt avec les services QGIS simulés : ils ne valident pas un fichier
`.qgz` réel, le dock complet dans QGIS ou un traitement sur des couches réelles.
Les captures de la maquette déjà présentes n’ont pas été refaites et ne constituent
pas une validation PyQGIS.

Recettes restant à exécuter dans un runtime QGIS isolé avec le source de ce dépôt :

1. Sur une couche vectorielle, régler tampon, type, segments et expression QGIS ;
   déplacer la ligne complète vers un onglet mixte puis un panneau détaché. Vérifier
   identité des objets, valeurs, signaux et action explicitement nommée du contexte natif.
2. Intercaler onglets natifs et métier sur les deux rails ; détacher et regrouper ;
   Annuler/Rétablir puis Abandonner. Vérifier aussi la suppression d’un onglet qui
   héberge des lignes empruntées, sans destruction des widgets conservés.
3. Enregistrer un projet A en `.qgz`, fermer et rouvrir ; ouvrir un projet B vide,
   puis revenir à A. Vérifier disposition, rails et boutons EXPLORING indépendants.
4. Répéter visibilité et ordre EXPLORING sur vecteur, raster et nuage de points,
   masquer tous les boutons puis les récupérer depuis le titre du dock. Vérifier
   liaison/suivi inchangés et rangement effectif d’un outil interactif sur la carte.
5. Répéter avec `FilterMate/ui_layout` en version future ; vérifier le refus
   d’édition et la conservation exacte de l’entrée après sauvegarde du projet.
6. Observer les tâches, sous-ensembles des couches, sélections et fichiers de sortie
   pendant déplacements, historique et restauration : aucun filtre/export spontané.
   Les actions métier ne doivent partir que sur commande explicite après « Terminer ».

Ces recettes restent nécessaires pour valider l’intégration réelle sous Qt5/Qt6 ;
aucun résultat QGIS réel n’est revendiqué pour cette reprise.

## Poursuite : recette PyQGIS et garde avant effacement du projet

Une installation Windows QGIS **3.44.6-Solothurn**, Python **3.12.12**, a été
trouvée dans `C:\Program Files\QGIS 3.44.6`. L’interopérabilité WSL a été utilisée
après autorisation pour lancer le Python existant. Aucun paquet ni plugin n’a été
installé, aucun fichier du plugin installé n’a été modifié, aucune publication
n’a été effectuée. Le source est importé directement depuis ce dépôt.

### Défauts reproduits et corrigés

Le retrait des couches, pendant `QgsProject.clear()`, peut rafraîchir les anciens
hôtes avant l’arrivée de `cleared`. Le contrôleur de disposition pouvait alors
réécrire les choix EXPLORING et une partie de l’ancienne disposition dans le
projet venant d’être vidé. Ce défaut a été observé dans le runtime réel, puis
reproduit en échec dans un test Qt avant correction.

`LayoutEditor` se protège maintenant dès `aboutToBeCleared`, avant le retrait des
couches. Pour les anciennes API, il se branche sur `removeAll`, dont l’émission
précède les signaux de retrait des couches dans
[l’API QGIS 3.22](https://api.qgis.org/api/3.22/classQgsProject.html).
Le repli libère sa garde au tour Qt suivant lorsqu’il s’agit seulement de supprimer
toutes les couches du même projet. Les callbacks différés vérifient la génération
et la fermeture du contrôleur ; le signal est déconnecté au nettoyage en passant
par son propriétaire, sans conserver un signal lié à un objet C++ détruit.

Le déplacement d’un onglet détaché vers l’autre rail le rattache au dock. La
disposition conservait cependant son ancien groupe détaché, ce qui pouvait le
faire réapparaître en panneau après relecture. Le contrôleur enregistre désormais
les groupes résultant effectivement de la modification des modules, en même temps
que les rails. Le défaut a été reproduit en test Qt avant correction ; déplacement
haut/bas, Annuler/Rétablir et second détachement passent ensuite en PyQGIS avec les
mêmes contrôles natifs et personnalisés.

### Vérifications réellement exécutées pendant la poursuite

| Vérification finale | Résultat |
| --- | ---: |
| Qt5 : onglets/disposition, pilote, stockage et modèle | 115 PASS |
| Qt6 : mêmes tests | 115 PASS |
| PyQGIS Windows 3.44.6 : recette des composants natifs et des projets `.qgz` | 31/31 PASS |
| Empreintes des fichiers de production exécutés, comparées au source final | 6/6 identiques |
| Intégrité ZIP des deux projets `.qgz` produits | 2/2 |

Les suites Qt recouvrent celles de la première reprise et ne s’additionnent pas.
Commande finale exécutée sous chacune des deux valeurs de liaison Qt :

```bash
FILTERMATE_TEST_QT_BINDING=PyQt5 /home/simon/.cache/filter_mate/test-venv/bin/python -m pytest -q \
  tests/unit/ui/widgets/test_module_tab_qt.py \
  tests/unit/ui/controllers/test_widgets_driver.py \
  tests/unit/adapters/modules/test_store.py \
  tests/unit/core/modules/test_panel_layout.py
```

La recette reproductible est
`tests/qgis_headless/check_layout_editing.py --work-dir <dossier-isolé>`, à lancer
avec un Python QGIS directement, hors pytest. Elle utilise le formulaire `.ui`
du dépôt, les vrais widgets QGIS, les contrôleurs de sections/panneaux/modules,
le pilote partagé et de vrais `QgsProject`, sur une couche GeoJSON synthétique.
Le dock qui les entoure est un hôte de test ; le plugin complet et son moteur de
traitement ne sont pas démarrés.

Les contrôles réussis couvrent notamment :

- déplacement du tampon avec les mêmes objets valeur, type, segments et
  `QgsPropertyOverrideButton`, et conservation de son expression QGIS ;
- lignes personnalisées avec leur contrôle et leur propriétaire d’origine ;
- détachement, changement de rail, Annuler/Rétablir, second détachement et
  restauration avec les mêmes widgets natifs et personnalisés ;
- absence de modification du sous-ensemble et de la sélection de la vraie couche
  pendant les opérations de disposition, absence de tâche demandée à l’hôte ;
- sauvegarde et relecture réelle des rails intercalés, panneaux, lignes et choix
  EXPLORING des trois types de couche dans `layout-a.qgz` ;
- entrée métier indépendante, réécriture identique sans marquer le projet modifié,
  changement de projet et projet vide sans héritage de disposition ;
- refus du format futur après relecture de `layout-future.qgz`, sans altération de
  son entrée ;
- repli `removeAll` essayé avec les vrais signaux de QGIS 3.44.6 en sélectionnant
  explicitement ce chemin, pour la suppression des couches et l’effacement du projet.
  Ce dernier contrôle ne constitue pas une exécution sous QGIS 3.22.

Les réglages, journaux et projets du passage réussi restent isolés dans
`C:\Temp\filtermate-layout-editing-20261204`. Une copie des résultats JSON, des
deux projets et de leur couche synthétique est disponible dans
`/tmp/filtermate-layout-editing-20261204/pyqgis-final/`. Le JSON inclut les
empreintes SHA-256 des six modules de production testés.

Les tentatives initiales sont distinguées du résultat final : un assemblage erroné
du splitter dans l’hôte de test a d’abord causé un arrêt natif, puis a été corrigé.
L’écriture des fichiers temporaires `.qgz` via le chemin UNC WSL a ensuite échoué
(`Unable to write temporary qgs file`) ; le même test a réussi dans le répertoire
temporaire Windows natif autorisé. Aucun contournement de ce chemin de test n’a
été introduit dans le code de production.

Ruff et `git diff --check` passent. Le diff final inclut la recette, le test de
régression et la garde précoce ; `work/` reste inchangé.

### Limites avant la recette du plugin complet

Le chargement du plugin complet avec `iface`, les gestes avec un pointeur réel,
les outils de carte interactifs sur vecteur/raster/nuage de points et l’exécution
du moteur de filtre/export restent à recetter. Les choix EXPLORING des trois types
ont été relus sur disque ; cette recette ne charge qu’une couche vectorielle et
ne vérifie pas leur rendu ni leurs outils sur de vrais rasters/nuages de points.
Le runtime PyQGIS Qt6 et un vrai QGIS 3.22 n’ont pas été exécutés. Les tests Qt6
restent des tests avec services QGIS simulés.

## Fusion et poursuite avec le plugin complet

Le lot du mode Édition a été fusionné dans `main` par la
[PR #767](https://github.com/imagodata/filter_mate/pull/767), commit de merge
`b0440c7cd`, depuis `55951bd7e`. Le contrôle GitGuardian a réussi ; aucun autre
contrôle GitHub n’était exposé. Les 94 fichiers du lot excluent `work/`.

La recette supplémentaire `tests/qgis_headless/check_layout_editing_gui.py`
a été exécutée dans le **QGIS Windows 3.44.6 complet, avec le vrai `iface`** :
**32/32 contrôles réussis, aucune exception Python non gérée**. Les six empreintes
de production du résultat correspondent au source fusionné. Aucune modification
de production supplémentaire n’a été nécessaire pour ce parcours.

Contrairement à la recette de composants, celle-ci charge le plugin via les API
natives de QGIS, ouvre son véritable dock et exécute le moteur du module via le
bouton Filtrer d’origine. Un filtre `"fid" >= 3.0` conserve trois des cinq entités
synthétiques ; Défiltrer en restitue cinq. Pendant le mode Édition, les appels aux
commandes filtre/export/défiltrage/historique ne déclenchent aucune tâche métier,
et les déplacements conservent le sous-ensemble et la sélection de la couche.

Le parcours vérifie aussi :

- objets et valeurs du tampon, type, segments et expression QGIS après déplacement,
  détachement et Annuler/Rétablir ;
- contrôle et propriétaire fonctionnel de la ligne personnalisée empruntée ;
- activation d’un véritable outil de zone sur le canevas, puis rangement effectif
  de cet outil quand son bouton est masqué ;
- conservation des états de liaison/suivi masqués et restauration de visibilité
  par Abandonner ;
- rails EXPLORING et masquage des boutons sur un vrai raster GeoTIFF et un vrai
  nuage de points LAS/EPT, avec les contrôleurs complets du plugin ;
- sauvegarde et relecture réelle de `full-plugin.qgz`, restauration de la ligne
  empruntée, remise à zéro indépendante du projet et déchargement du plugin.

Le profil est temporaire, AGENT est désactivé et aucune source réseau ni aucun
modèle n’est utilisé. La copie de source est extraite d’une archive Git du commit
fusionné, avec les paquets `filtermate_core`, `filtermate_api`, `processing`, les
ressources et extensions. Aucun fichier du plugin installé ni du profil utilisateur
n’est modifié. Les données proviennent de `tests/qgis_headless/make_fixtures.py`.

Pour reproduire le parcours dans un environnement QGIS déjà présent, préparer ces
fixtures et une copie du source, puis définir `FM_LAYOUT_GUI_WORK` (scratch),
`FM_LAYOUT_GUI_SOURCE` (parent du dossier `filter_mate`) et `FM_FIXTURES` (fixtures).
Lancer QGIS avec `--noplugins --profiles-path <scratch>/profiles --profile layout-editing
--code <dépôt>/tests/qgis_headless/check_layout_editing_gui.py`. La recette refuse
un profil situé hors du scratch. Sur Windows, utiliser l’environnement du lanceur
QGIS habituel et un scratch natif pour les temporaires `.qgz`.

Résultats et journaux :
`C:\Temp\filtermate-layout-editing-20261204\full-plugin`, avec copie de `results.json`,
`checks.log`, `process.log` et `full-plugin.qgz` dans
`/tmp/filtermate-layout-editing-20261204/full-plugin-final/`.
Le source de la recette passe Ruff et la compilation Python ; `git diff --check`
passe. Les premiers échecs du banc (archive sans `filtermate_core`, puis accès à un
bouton dynamique par attribut au lieu du registre du rail) ont été corrigés dans
la préparation/recette, sans modification de production.

Les suites ne s’additionnent pas : les 115 tests Qt5/Qt6 et les 31 contrôles PyQGIS
de composants restent distincts de ces 32 contrôles du plugin complet. Ce parcours
ne constitue pas un banc global de tout le plugin. Les gestes par pointeur réel,
un vrai runtime QGIS 3.22 et un vrai runtime PyQGIS Qt6 restent à recetter, ainsi
que l’export effectif par l’interface et le mode Édition avec AGENT activé.
