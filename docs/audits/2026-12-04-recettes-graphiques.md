# Recettes graphiques : correction de la durée de vie des couches et des assertions EXPLORING

Référence : `f5ccd932fbf2a18c3d0e77f3e5527c01084b25ab` (4 décembre 2026).
Le diagnostic précédent est conservé localement sous
`/tmp/filtermate-recettes-D-20261204/RAPPORT.md` avec ses sources figées et ses journaux.

## Comportement corrigé

Un changement de projet pouvait détruire une couche alors que `add_layers` finissait de l'enregistrer.
Le dernier `id_of(layer)` appelait le wrapper C++ détruit et interrompait le reste du lot avec une erreur critique.

Le parcours d'enregistrement intercepte désormais cette erreur uniquement si `is_sip_deleted` confirme
la destruction. Il retire le résultat partiel, les variables différées et les questions de cette couche,
puis laisse les autres couches se traiter si la tâche n'est pas annulée. Une erreur sur une couche vivante
reste une erreur et conserve son signalement normal.

Une tâche annulée s'arrête avant la couche suivante. Dans `finished`, elle libère ses captures mais ne
rejoue ni variables, ni avertissements, ni questions, et ne publie pas ses anciens résultats.
Le chemin existant `taskTerminated` libère le compteur des tâches qui n'ont pas livré de résultats.

## EXPLORING : préconditions et menu

Le test de restauration exigeait un sélecteur masqué juste après avoir laissé CONFIGURATION ouverte.
Or le sélecteur d'EXPLORING est volontairement visible lorsque FILTERING est replié.
La recette vérifie maintenant cet état, puis vérifie explicitement le masquage en ouvrant FILTERING
et le retour du sélecteur en la repliant.

Les deux assertions de menu vérifient l'entrée « Edit panel layout… » lorsque le contrôleur d'Édition
est présent et inactif. Les anciens menus restent attendus dans le contexte sans ce contrôleur.
Aucun fichier d'implémentation du mode Édition n'est modifié.

Un essai de focus/attente du popup après Undo n'a pas supprimé le clic ignoré par Xvfb et a été retiré.
Les sources du moteur et du banc retenues sont identiques par SHA-256 à celles des premiers passages GUI ci-dessous.

## Validation ciblée

| Contrôle | Résultat |
| --- | --- |
| Tâches, faits des couches, fusion des résultats et câblage de terminaison | **81 PASS** |
| Six régressions nouvelles | Couche déjà détruite, destruction au dernier accès, résultat partiel retiré, erreur vivante conservée, arrêt avant la couche suivante, completion annulée sans effet |
| Contrôle négatif sur l'ancien code | Les scénarios de destruction échouent ; le test isolé de completion prouve l'émission indue de l'ancien résultat |
| PyQGIS 3.22.16 / Qt 5.15.3 | **12/12 PASS** ; même recette sur référence : **8/12**, échec attendu |
| PyQGIS 3.44.15 / Qt 5.15.18 | **12/12 PASS** |
| PyQGIS 4.3.0 / Qt 6.10.2 | **12/12 PASS** |
| EXPLORING, plugin complet sous QGIS 3.44.15 LTR | **36 PASS, 0 FAIL, 1 SKIP** |
| EXPLORING, plugin complet sous QGIS 4.3.0 / Qt6 | **37 PASS, 0 FAIL, 0 SKIP** |
| Grammaire Python 3.8 et flake8 selon `.flake8`, moteur et nouveaux tests | PASS |
| Archive 5.1.4 : structure, métadonnées, Python 3.8, enums Qt, Bandit, detect-secrets et flake8 | PASS ; source du moteur empaquetée identique au source testé |

Les tests PyQGIS utilisent les vraies méthodes `run`, `add_project_layer` et `finished`, de vraies couches
C++, et une barrière entre worker et thread principal. Les propriétés, la persistance et la barre de messages
sont des fixtures : cela ne constitue pas un test de l'intégralité de SQLite, de QGIS ou de son gestionnaire de tâches.

La barrière impose la destruction au dernier accès et vérifie aussi le contrôle sans destruction, la poursuite
sur une couche survivante et l'annulation après fermeture du projet. Elle évite une validation fondée sur
la chance de rencontrer la course pendant une temporisation.

Les conteneurs officiels sont jetables, sans réseau ni profil utilisateur. Les identifiants immuables des images,
les commandes et les empreintes des sources sont conservés dans
`/tmp/filtermate-fix-D-20261204/runs/*/run.json`. Les journaux, JUnit et synthèses restent dans le même dossier.

## Rejouer

```sh
python3 -m pytest -q tests/unit/core/tasks/test_layer_registration_lifetime.py \
  tests/unit/core/tasks/test_point_cloud_registration_guards.py \
  tests/unit/core/tasks/test_layer_management_log.py \
  tests/unit/core/tasks/test_layer_facts_in_tasks.py \
  tests/unit/core/domain/test_layer_facts.py \
  tests/unit/adapters/test_layer_task_completion_handler.py \
  tests/unit/test_app_layer_task_wiring.py -p no:cacheprovider

docker run --rm --network none -v "$PWD:/src:ro" -e FM_REPO=/src \
  -e PYTHONDONTWRITEBYTECODE=1 -e QT_QPA_PLATFORM=offscreen qgis/qgis:release-3_22 \
  python3 /src/tests/qgis_headless/check_layer_registration_lifetime.py
```

Le même contrôle PyQGIS se rejoue sur `qgis/qgis:ltr` et `qgis/qgis:latest`.
Pour le parcours GUI, exécuter `run_gui_smoke.py` avec `FM_ONLY=exploring`, les fixtures générées,
D-Bus et Xvfb 1600×1000, selon `.claude/skills/qgis-headless-bench/SKILL.md`.

## Limites conservées

Le clic réel après Undo reste intermittent : ignoré dans le passage LTR, réussi dans celui sous Qt6.
Le banc ne compte pas sa sélection de repli comme un geste validé. Aucun résultat global vert n'est annoncé.

L'ancien défaut du menu « Save project and layers » n'a pas été reproduit pendant le diagnostic : les contrôles
du menu passaient. Le chat complet restait à 654/655, son échec étant le défilement d'une question.
Ces sujets ne sont pas déclarés corrigés par le présent changement.

Les autres recettes de menus historiques, notamment le parcours complet des onglets personnalisés,
ne sont pas réécrites dans ce lot. Elles peuvent encore exiger une adaptation au mode Édition.
