# Réconciliation de la revue du contexte agent — 4 décembre 2026

Le correctif reprend uniquement les écarts encore pertinents des 16 fichiers de
`/home/simon/projects/filter_mate-wt/lot3-review`. Il est préparé dans
`/tmp/filtermate-lot3-reconciliation/filter_mate`, branche
`codex/lot3-context-reconciliation`, sans changer le worktree source.

Base de la revue : `28b5ae5c01c527d7c877aa0e0618095ebc516752`.
Comparaison initiale avec `main` et `origin/main`, identiques après `git fetch origin main` :
`6f1f2e07ed88399819da5c5506882019a6babf34`. Le `main` local a ensuite avancé sur
`350298c9b6a83b3b9ab387d1d81103112a13cab8` (cartes de code, caractère U+061C et
test d'enregistrement). Ce commit sans chevauchement a été intégré par avance
rapide dans le worktree isolé : c'est la base finale du correctif. Aucun des 16
fichiers à réconcilier ni aucun fichier des bancs de mesure n'y a changé.
La revue initiale représente 260 insertions et 35 suppressions non commitées.

## Décision pour chacun des 16 fichiers

Les chemins ci-dessous sont relatifs à la racine du dépôt. « Livré » désigne un
comportement présent dans le `main` comparé, pas nécessairement le même code.

| Fichier initialement modifié | Comparaison et décision |
| --- | --- |
| `adapters/public_api/introspection.py` | **Encore utile.** Le raccourcissement des champs se fait toujours dans l'accessor partagé. Rétablir `alias` et `filterable` dans ses réponses et déplacer la compression vers le handler agent. |
| `core/agent/chat_engine.py` | **Livré autrement.** `kept_steps`, les erreurs `bad_request` et `_request_dropped` du contrôleur déterminent déjà si la requête est retirée. Ne pas ajouter le second état `forgotten`. |
| `core/agent/compaction.py` | **Partiellement utile.** Distinguer une écriture réussie d'une lecture à refaire et conserver les réponses `ask_user`. **Livré/supplanté :** les corps des skills récents sont déjà conservés avec une limite `MAX_ACTIVE_SKILLS`; garder cette limite et la correspondance des résultats par id unique, sinon par position. |
| `core/agent/project_summary.py` | **Partiellement utile.** Transmettre les lignes de couches nouvelles ou modifiées, avec nombre, groupe et expression du filtre, ainsi que l'ajout ou la disparition des objets dessinés. **Livré :** renommages, SCR, coordonnées, couche active et champs. Ne pas réintroduire la comparaison brute de toute la ligne de carte, qui contournerait la tolérance aux petits mouvements. Écarter le seul changement de formulation de `UNCHANGED`, sans effet fonctionnel. |
| `core/agent/request_context.py` | **Livré et ancienne formulation obsolète.** Le retour au mode Act est déjà annoncé une seule fois. L'ancien texte de « niveau habituel » ne correspond plus aux quatre modes actuels. `ContextMemory.drop()` préserve aussi les retraits à transmettre après une annulation. Aucun changement. |
| `core/agent/session.py` | **Partiellement utile.** Après dépassement du budget, viser 70 % pour espacer les réécritures. Conserver le retrait préalable des outils inactifs, le budget dynamique Ollama et la mémoire de tous les outils d'écriture. **Obsolète :** `request_forgotten` redouble le cycle actuel; avaler une erreur du contexte puis envoyer la requête sans ce contexte contredit la gestion d'échec récupérable déjà livrée dans `ChatEngine.send`. |
| `core/agent/tool_executor.py` | **Partiellement utile.** Porter à 20 000 caractères la description non paginable d'un algorithme. **Livré :** les instructions de skill valides disposent déjà de 20 000 caractères. Ne pas remplacer leurs vérifications actuelles ni élargir les résultats des connecteurs. Les données ordinaires restent à 8 000. |
| `filtermate_api/accessor.py` | **Encore utile.** Documenter les lignes de champs complètes de l'accessor et la compression réservée à l'agent. |
| `filtermate_api/agent_tools.py` | **Encore utile.** Compresser les champs dans `describe_layer` destiné au modèle, en conservant les alias non vides et `filterable: false`. |
| `tests/qgis_headless/check_agent_chat.py` | **Non repris.** Le seul changement suit la formulation écartée de `UNCHANGED`; pas de changement fonctionnel à reporter. |
| `tests/unit/agent/test_chat_engine.py` | **Livré/supplanté.** La suite actuelle couvre les interruptions et un contexte défaillant qui libère le moteur, restitue la requête et autorise l'envoi suivant. Ne pas imposer l'ancien attribut `forgotten` ni l'envoi sans contexte. |
| `tests/unit/agent/test_compaction.py` | **À adapter.** Tester les réponses utilisateur conservées, les ids redémarrant à chaque tour, les écritures réussies et les erreurs, l'idempotence du raccourcissement et la marge après réécriture. Renforcer le scénario initial de marge, qui passait aussi sans la cible de 70 %. |
| `tests/unit/agent/test_reading_tools.py` | **Partiellement à adapter.** Reprendre la séparation accessor/agent; ajouter les descriptions d'algorithmes entre 8 000 et 20 000 caractères et leur troncature au-delà. **Livré :** `test_skill_context.py` teste déjà un skill maximal avec échappement JSON. |
| `tests/unit/agent/test_request_context.py` | **Partiellement à adapter.** Tester nouvelles valeurs des couches, objets dessinés, nombre de lignes borné et tolérance aux mouvements de carte. Le retour à Act est déjà couvert; conserver les tests de renommage/SCR actuels. |
| `tests/unit/ui/controllers/test_agent_chat_lifecycle.py` | **Livré, couverture plus précise.** Arrêt/refus/échec sans changement, interruption après écriture, cartes rendues à la prochaine requête et contexte complet après compaction sont déjà testés. Aucun changement. |
| `ui/controllers/agent_chat_controller.py` | **Livré autrement.** `_outcomes_sent`, `_request_dropped`, `_take_back_request` et `ContextMemory.drop()` rendent déjà les décisions et le contexte aux requêtes suivantes, sans oublier les retraits. Aucun changement UI. |

Les principaux jalons de `main` sont `411911ee3` et `ac499ff24` pour les requêtes
retirées, `0861f30e0`, `0721ec0fb`, `93d5d53b0`, `dc38d69ce` pour l'état du projet,
`4d51e298a`, `a5ade98f4`, `6e5b4406a`, `818f5283d` pour les budgets et résultats,
et `f4c7cfc4b` pour le contexte des skills.

## Correctif et validations

Le code modifié reste limité à sept fichiers : introspection, accessor, handler
agent, compaction, session, résumé du projet et exécuteur. Six fichiers de tests
accompagnent ces changements, dont deux ajouts de couverture au niveau adapter
et REST. Aucun fichier sous `ui/`, catalogue, style ou chantier de disposition
n'est modifié.

Six tests reproduisaient les écarts sur `main` avant les corrections (40 autres
passaient dans cette première sélection). La sélection finale couvre :

- Compaction, contexte de requête, lectures, résumé du projet, skills, session,
  moteur, persistance, introspection et cycle du contrôleur : **563 réussis** dans
  le sandbox; le test de transport HTTP local échouait à créer une socket
  (`PermissionError: Operation not permitted`). Sa reprise hors sandbox a réussi.
- Tests API de `test_agent_tools.py` et reprise du transport local hors sandbox :
  **164 réussis, 1 ignoré**, puis le nouveau test REST des clés par défaut :
  **1 réussi**. Le blocage du client Starlette/AnyIO dans le sandbox disparaît
  aussi dans cette exécution.
- Lecture des algorithmes et suites de poids/cache/configuration par défaut :
  **46 réussis**, incluant la troncature au-delà de 20 000 caractères.
- Ruff sur les 13 fichiers Python modifiés et `git diff --check` : réussis.
- Après actualisation sur le dernier `main` local, les suites des cartes de code
  (`test_code_checks.py`, `test_agent_show_code.py`) donnent **119 réussis**; la
  mesure standard produit exactement la même sortie qu'avant cette actualisation.

Commandes de la sélection principale, depuis le nouveau worktree :

```sh
python3 -m pytest -q -o addopts= \
  tests/unit/agent/test_compaction.py \
  tests/unit/agent/test_request_context.py \
  tests/unit/agent/test_reading_tools.py \
  tests/unit/agent/test_project_summary.py \
  tests/unit/agent/test_skill_context.py \
  tests/unit/agent/test_session_and_tools.py \
  tests/unit/agent/test_chat_engine.py \
  tests/unit/agent/test_session_io.py \
  tests/unit/adapters/public_api/test_introspection_answers.py \
  tests/unit/ui/controllers/test_agent_chat_lifecycle.py
python3 -m pytest -q -o addopts= \
  tests/unit/agent/test_session_and_tools.py::TestBench::test_live_transport_against_a_local_server \
  tests/api/test_agent_tools.py
python3 -m pytest -q -o addopts= \
  tests/unit/agent/test_reading_tools.py \
  tests/unit/agent/test_agent_request_weight.py \
  tests/unit/agent/test_cache_order.py \
  tests/unit/ui/controllers/test_agent_request_weight_default.py
```

Pas de validation dans un véritable QGIS ni d'appel à un modèle externe : les
tests du contrôleur utilisent les doubles existants et les mesures sont locales.

## Budget de contexte

Même interpréteur, mêmes scénarios avant/après, aucune référence réécrite.

| Mesure standard | `main` | Correctif |
| --- | ---: | ---: |
| Appels modèle, conversation scriptée | 28 | 28 |
| Caractères envoyés | 832 339 | 832 339 |
| Plus grosse requête, caractères | 37 376 | 37 376 |
| Coût estimé, unités caractères d'entrée non cachée | 195 541 | 195 541 |
| Requêtes résumées | 0 | 0 |
| Mémoire pleine, bloc / plafond caractères | 2 798 / 3 000 | 2 798 / 3 000 |
| Mémoire pleine, caractères envoyés | 911 747 | 911 747 |

`python3 scripts/agent_request_weight.py --conversation` échoue déjà sur `main` :
coût **+5,4 %** contre la référence du 16 novembre, au-delà du seuil de 5 %;
plus grosse requête **+4,7 %**. Le correctif n'ajoute aucune hausse. L'empreinte du
scénario reste `16efd34dcb03`.

`python3 scripts/agent_request_weight.py --conversation --memory` réussit : mémoire
pleine **+9,5 %** de volume, **+7,6 %** au maximum et **+9,1 %** de coût, identiques
avant/après. Le mode statique sans familles (`python3 scripts/agent_request_weight.py`)
échoue également avant/après : 113 outils, **115 017 caractères**, palier Ollama
**65 536**, contre une capacité de **100 352 caractères** au palier 32k. Ces deux
dépassements préexistants restent visibles et ne sont pas corrigés dans ce lot.

La conversation standard ne déclenche aucune compaction. Une sonde complémentaire
fait donc 60 requêtes, chacune avec une lecture de 3 000 caractères, une réponse
de 1 400 caractères et un contexte de 1 500 caractères lors d'un envoi complet,
sinon une ligne. Elle mesure les corps réellement sérialisés par le fournisseur
Anthropic, sans réseau ni modèle :

| Sonde longue | `main` | Correctif | Évolution |
| --- | ---: | ---: | ---: |
| Budget 60 000 : réécritures | 34 | 13 | −61,8 % |
| Budget 60 000 : contextes complets | 35 | 14 | −60,0 % |
| Budget 60 000 : caractères envoyés | 7 231 470 | 6 384 726 | −11,7 % |
| Budget 60 000 : plus grosse requête | 77 239 | 70 952 | −8,1 % |
| Budget 20 000 : réécritures | 55 | 51 | −7,3 % |
| Budget 20 000 : caractères envoyés | 3 431 440 | 2 773 828 | −19,2 % |

La cible de 70 % n'est pas un plafond garanti. Le compacteur conserve au moins
le dernier échange et peut accumuler jusqu'à 30 lignes de résumé. Sous la pression
de la sonde à 20 000 caractères, l'historique après réécriture et nouveau contexte
atteint encore **23 485 caractères** (contre **29 473** avant). Corriger cette
limite du compacteur est un travail distinct; le correctif réduit la pression,
sans annoncer une borne stricte ni une amélioration de qualité ou de latence.

## Préservation et pièces de travail

Sauvegarde et preuves : `/tmp/filtermate-lot3-review-backup-20261204/`.
`original.patch` et `manifest.json` conservent le diff binaire initial et les SHA-256
des 16 fichiers. Leur vérification finale confirme les mêmes fichiers, les mêmes
octets et le même HEAD dans `lot3-review`.

Les journaux de tests, mesures standard, sonde reproductible `measure_history.py`
et JSON avant/après sont dans ce même dossier. Pour rejouer la sonde :

```sh
python3 /tmp/filtermate-lot3-review-backup-20261204/measure_history.py "$PWD" --baseline --budget 60000
python3 /tmp/filtermate-lot3-review-backup-20261204/measure_history.py "$PWD" --budget 60000
```

Le chantier UI de la racine a évolué parallèlement pendant cette revue (notamment
`ui/widgets/section_rail.py` et `tests/unit/ui/widgets/test_module_tab_qt.py`); aucun de ces fichiers
n'a été écrit ni restauré par cette intervention. L'isolation du correctif ne
dépend pas de leur état.
