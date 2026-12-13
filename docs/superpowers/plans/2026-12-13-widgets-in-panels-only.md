# Les widgets vivent dans les panneaux — plan d'implémentation

Date : 2026-12-13 · Taille : projet (sept PR, un plan détaillé par PR au moment de la commencer) · Fait suite à la
réflexion du même jour (parcours, liaisons, moteur de graphiques) et aux audits du 8 et du 10 décembre
(`docs/audits/2026-12-08-panneaux-exploring-historique.md`, `docs/audits/2026-12-10-widgets-dashboard.md`).

## Ce que Simon a décidé (2026-12-13)

1. **Pas de mode « dashboard » lié à l'agent.** Le « + » et le bandeau « Dashboard » sous le tchat n'étaient pas
   attendus. Le dashboard disparaît comme lieu ; ce qu'il contient devient un panneau ordinaire.
2. **Widgets et panneaux sont des outils manuels**, utilisés « très facilement, de manière redondante », par exemple
   pour filtrer des zones sur un projet FTTH. Ils marchent sans l'agent.
3. **L'agent propose** des widgets à la demande de l'utilisateur ou d'un workflow, « si ça a vraiment un intérêt par
   rapport à ce qu'il y a sur la carte ». Il n'héberge rien.
4. **Les graphiques dans le fil du tchat restent** (cartes de `show_chart`, un histogramme en réponse à une
   question). Rien de ce plan ne les touche.
5. Pas de mode « applications sur mesure » ni de code généré par l'agent.
6. **Oui à la PR 7** (l'agent propose les panneaux du projet) et **oui à la règle de la PR 4** : `create_widget` sans
   `module` vise le panneau personnalisé ouvert, sinon un nouveau panneau au nom de la couche, application
   automatique cochée.
7. **Rien de nouveau n'est envoyé au dépôt public pour l'instant** : les PR 2 à 7 vivent sur des branches `claude/*`
   d'un dépôt de travail privé, tant que la part gratuite et la part réservée à l'abonnement ne sont pas tranchées.

## État de départ (origin/main `785cbb217`)

- Deux lieux pour les mêmes types de widgets (`core/modules/kinds.py`) : le dashboard de l'AGENT
  (`FilterMateAgent/widgets`, `ui/widgets/agent_widgets_strip.py`, hôte immédiat `DashboardWidgetsHost`) et les
  panneaux personnalisés (`FilterMate/modules`, `ui/widgets/module_tab.py`, Filtrer en une passe,
  `adapters/modules/panel_pass.py`).
- Depuis le 10/12 (`ed2cb6deb`, `5c18c77c5`, `41e82d067`), l'en-tête « Dashboard » et son « + » restaient affichés
  même sans widget, avec un dialogue de création (`ui/dialogs/dashboard_widget_creator.py`).
- `create_widget` sans `module` écrit dans le dashboard (`agent_chat_controller._create_widget_tool`) ; deux skills
  (`skills/dashboards`, `skills/modules`).
- Un panneau n'a ni application automatique, ni action carte ; son Filtrer ne reprend pas la barre choisie dans un
  graphique (pas de condition de graphique dans `core/modules`), alors que le dashboard a « Filter this choice ».

## Les sept PR, dans l'ordre

L'ordre tient à une dépendance : le dashboard ne peut être converti en panneau (PR 5) que lorsqu'un panneau sait
faire ce que le dashboard fait aujourd'hui (PR 2 et 3). Sinon la conversion retire des gestes à l'utilisateur.

| PR | Contenu | Fichiers principaux | Critères d'acceptation |
|---|---|---|---|
| **1. Plus de « + » ni de bandeau vide** | Retirer le « + » et le dialogue de création ; le bandeau ne s'affiche qu'avec un widget, ou tant que le dernier changement peut être annulé. L'édition d'un widget existant reste. | `agent_widgets_strip.py`, `widgets_driver.py`, `dashboard_widget_creator.py` (supprimé), `editor_style.py` | Projet sans widget : rien sous le fil. Widget créé par l'agent : bandeau affiché. Dernier widget retiré : « ↶ » encore offert, puis bandeau masqué. |
| **2. Application automatique d'un panneau** | Une option par panneau (`auto`, absente = comme aujourd'hui). Quand elle est cochée, un changement de ligne lance la passe après la pause de saisie ; le bouton Filtrer reste pour relancer. | `core/modules/model.py`, `modules_controller.py` (`_row_changed`, `_start_pass`), `module_tab.py`, éditeur de panneau | Choisir une zone filtre sans autre clic. Deux changements rapides : une seule passe, la dernière valeur gagne. Refusé pendant une session d'édition. Un Undo par changement. Un projet rouvert par une version plus ancienne garde le panneau. |
| **3. Filtrer reprend le choix d'un graphique** | `condition_chart` et le rôle « montre, filtre quand il a un choix » (PR 3 de la note du 8/12, § 3 et 3 bis). | `widget_types.py`, `kinds.py`, `apply_plan.py`, `rows.py`, `widgets_driver.py` | Clic sur une barre, Filtrer : la couche garde cette classe ; Undo la rend ; le graphique se lit « filtré par tout sauf lui ». « Autres », NULL et la dernière classe de l'histogramme couverts. |
| **4. L'agent crée dans un panneau** | `create_widget` sans `module` n'écrit plus dans le dashboard : il vise le panneau personnalisé ouvert, sinon un nouveau panneau au nom de la couche (appel du concepteur, à confirmer). Skills `dashboards` et `modules` fondues en une. | `agent_chat_controller.py`, `modules_tools.py`, `tool_catalog.py`, `preoffer.py`, `skills/`, évaluations | « Un curseur sur la population » crée une ligne de panneau, annulée avec le tour. Aucune écriture dans `FilterMateAgent/widgets`. Poids fixe d'une requête mesuré avant et après. |
| **5. Conversion et retrait du dashboard** | À l'ouverture d'un projet, les widgets de `FilterMateAgent/widgets` deviennent un panneau (application automatique cochée, conditions appliquées reprises, `applied_pick` → condition de graphique). Retrait du bandeau, de `DashboardWidgetsHost` et de l'effet `widgets` des tours. | `adapters/agent/agent_widgets.py`, `adapters/modules/store.py`, `widgets_driver.py`, `agent_panel.py`, `turn_effects.py`, `request_context.py` | Un projet de la 5.1.x avec trois widgets dont un filtre actif s'ouvre avec un panneau équivalent et le même filtre, sans double condition. Rejouée deux fois, la conversion ne duplique rien. L'annulation d'un ancien tour qui portait des widgets ne casse pas. |
| **6. Gestes de celui qui rejoue** | Précédent / suivant sur un choix simple ; zoom au résultat (option du panneau, premier type du rôle `action`) ; tout remettre en un geste ; le dernier choix retrouvé à la réouverture (à vérifier : `chosen` est déjà enregistré). | `spatial_row.py`, `module_tab.py`, `kinds.py`, `panel_pass.py` | Panneau « Zones » d'un projet FTTH : taper le nom d'une zone, Entrée, la carte y va ; « suivant » passe à la zone d'après ; un clic rend toutes les couches. |
| **7. L'agent propose les panneaux du projet** | Outil « un panneau en un appel » (la description du projet), carte de proposition à cocher dans le fil, profilage en lecture seule. **À trancher par Simon avant de commencer.** | `tool_catalog.py`, `modules_tools.py`, `agent_thread.py`, nouvelle skill | Une phrase, une carte, « Créer » : le panneau existe. Rien n'est créé avant l'accord. |

Hors de ce plan, décrits dans la réflexion du 13/12 et à planifier ensuite : ce que chaque widget écoute (liens
visibles, fil des filtres actifs), relations entre couches par clé, lien entre panneaux, moteur de graphiques unique.

## Risques et coordination

- **Deux dépôts de vérité pendant la transition** (PR 4 puis 5) : entre les deux, d'anciens widgets vivent encore
  dans le dashboard pendant que l'agent crée dans les panneaux. Faire suivre la PR 5 sans attendre.
- **Versions plus anciennes** : après la conversion, un projet rouvert en 5.1.x ne montre plus ses widgets de
  dashboard (ils sont dans un panneau, que la 5.1.5 et suivantes lisent). À dire dans les notes de version.
- **Catalogues de traduction** : les chaînes du dialogue supprimé (contexte `AgentWidgets`) restent dans les 34
  catalogues jusqu'au prochain passage de la chaîne i18n ; elles ne sont plus appelées.
- **`main` local en avance sur `origin/main`** (188 commits d'une autre session le 13/12, dont
  `agent_chat_controller.py`) : chaque PR part d'`origin/main`, garde ses touches à ce fichier aussi petites que
  possible, et se refusionne sur `origin/main` avant sa vérification.
- **Mode édition** : toute écriture nouvelle (application automatique, création par l'agent) passe par les gardes
  existantes (`ModuleTools.run`, `layout_editor`).

## Vérification, pour chaque PR

- Tests unitaires hors Qt : `python3 -m pytest tests/unit/core/modules tests/unit/ui/controllers/test_widgets_driver.py`.
- Tests Qt dans l'image : copier le dépôt dans un dossier nommé `filter_mate`, puis
  `python3 -m pytest tests/unit/ui/widgets -q -p no:cacheprovider` sous `qgis/qgis:ltr` (`QT_QPA_PLATFORM=offscreen`).
- Bancs QGIS, 3.44 LTR et 4.x : `check_agent_chat.py`, `check_panel_workflow.py`, `check_modules_workflow.py`,
  `run_gui_smoke.py` avec `FM_ONLY=charts`.
- La CI GitHub est coupée : ces vérifications locales font foi avant fusion.

## État

- PR 1 : faite sur `claude/panels-only-widgets` (voir sa description pour les résultats des bancs).
- PR 2 : faite sur `claude/panel-auto-apply` (« Apply automatically » dans le menu « ⋯ » de la session du panneau ;
  la ligne d'état dit « Applies automatically » ; cibles lentes : pas de passe ni de dialogue, la ligne d'état dit de
  cliquer Filtrer).
- PR 2, corrections après relecture : la valeur choisie pendant une passe n'est jamais écrasée, une passe annulée
  n'est pas relancée, Undo et Redo remettent les choix sur les lignes, essais bornés quand FILTERING est occupé.
- PR 3 : faite sur `claude/panel-chart-filter` (`condition_chart`, rôle `SHOWS_PICKS`).
- `claude/panels-local` : branche d'intégration, PR 2 puis PR 3 fusionnées ; les PR suivantes partent d'elle.
- PR 4 et 5 : faites sur `claude/agent-widgets-in-panels` (locale, non poussée). `create_widget` sans `module` vise
  le panneau ouvert, sinon un nouveau panneau au nom de la couche qui s'applique tout seul ; la réponse dit lequel.
  `remove_widget` reste, avec un identifiant de panneau (`m1.w1`). Skill `dashboards` fondue dans `modules`. À
  l'ouverture, `FilterMateAgent/widgets` devient un panneau (`adapters/modules/dashboard.py`, appelé par
  `ModulesController.reload`) ; un panneau fait à la main avec les mêmes widgets n'est pas pris pour lui. Bandeau,
  `DashboardWidgetsHost`, effet `widgets` et contexte des widgets retirés ; un ancien effet `widgets` est ignoré à
  l'annulation. Nouveau banc : `check_dashboard_conversion.py`. Reste : notes de version, chaînes `AgentWidgets`
  inutilisées dans les catalogues.
- PR 7 : faite sur `claude/panel-profile` (profilage sans modèle, outil `propose_panels`, carte de proposition dans
  le fil), fusionnée dans `claude/panels-local`.
- PR 6 : faite sur `claude/panel-gestures`, fusionnée dans `claude/panels-local`.
- Relecture des PR 4 à 6 (13/12, deux relecteurs, sondes dans de vrais QGIS) et corrections, fusionnées dans
  `claude/panels-local` :
  - `claude/agent-widgets-in-panels-fixes` : on ne retire de `FilterMateAgent/widgets` que ce qu'un panneau tient à
    l'identique (couche invalide, introuvable ou ambiguë, widget illisible : la part concernée reste et se retente à
    l'ouverture suivante) ; les deux écritures des valeurs (5.1 et actuelle) sont reconnues ; le panneau converti
    porte une marque `dashboard` ; les widgets d'une même demande de l'agent vont dans un seul panneau, montré ;
    Undo de la première passe d'un panneau rouvert rend ses choix ; un message prévient de la conversion. Nouveau
    banc : `check_dashboard_panel_gui.py` (vrai contrôleur).
  - `claude/panel-gestures-fixes` : le champ, le sélecteur, `chosen` et la passe désignent la même entité ; Entrée,
    Échap et clic sont entendus au popup de complétion ; précédent / suivant vont par nom (puis identifiant), même
    ordre sous Qt5 et Qt6, hors de la liste du sélecteur (`ordered_features`, lecture unique ; pas de pas au-delà
    de 300 000 entités, 50 000 pour une couche de base de données, qui n'est pas lue à l'ouverture) ; « Reset all »
    est toujours une étape (« choix seuls » quand aucune couche ne change) ; le zoom ajoute le tampon en mètres.
    Nouveaux bancs : `check_panel_gestures.py` (vrai `QgsFeaturePickerWidget`), `check_result_zoom.py`.
- Restes connus : notes de version (projet converti rouvert en 5.1.x) ; chaînes `AgentWidgets` et « Previous / Next
  in the list » inutilisées dans les catalogues ; la conversion n'est pas retentée en cours de session quand une
  couche redevient valide ; le premier pas et le plafond ne sont pas mesurés sur une vraie base distante ;
  `check_panel_spatial_filter.py` plante par intermittence sous QGIS 4.3 dans « a project changed during a pass »
  (#833, déjà là avant ce plan : `CRASHES_833` ne vise que la 4.5) ; rien n'a été essayé dans un QGIS avec écran.
