# Plan d’implémentation du catalogue Processing et des capacités de l’Agent

Les parcours, les skills, les sources et la bibliothèque de la prochaine version sont définis dans le [plan de version de l’Agent](2026-12-12-agent-next-release.md). Les lots ci-dessous détaillent le chantier Processing dont dépend cette version.

## Résultat attendu

Dans un projet QGIS ouvert, l’utilisateur peut chercher tous les algorithmes enregistrés, voir ceux qui correspondent à ses couches et obtenir une proposition avec ses entrées, ses unités et ses sorties. Si une capacité manque, l’Agent recommande une action fondée sur le QGIS courant et sur les métadonnées de la ressource. Après calcul, une couche produite par l’Agent donne accès à sa méthode, à ses paramètres et à ses entrées.

Le premier parcours livré va du **clic droit sur la carte** à une **aire de desserte piétonne traçable**. Une demande de polygones déclenche la recherche d’une méthode qui produit des polygones, avec vérification de la compatibilité du fournisseur avant toute proposition d’installation.

## Point de départ

- [Raccourci de la carte](../../../filter_mate.py#L1995) et [skill `processing-diagnostics`](../../../skills/processing-diagnostics/SKILL.md) déjà ajoutés. Le clic place un point et son SCR dans le brouillon. Le diagnostic inspecte le registre et les plugins Python connus. La recherche externe consulte le dépôt officiel, QGIS Hub et GitHub via [l’adaptateur de recherche](../../../adapters/agent/source_search.py#L138).
- [Processing](../../../adapters/public_api/processing_tools.py) fournit `find_algorithms`, `describe_algorithm` et `run_algorithm`. La recherche actuelle est plafonnée et sélectionne les algorithmes éligibles. Le registre local, la [politique Processing](../../../core/agent/processing_policy.py) et le moteur d’exécution constituent la base du catalogue et du calcul.
- [Recettes](../../../core/agent/recipes.py), [modèles](../../../adapters/public_api/processing_models.py), [installation de scripts et de modèles](../../../adapters/public_api/processing_install.py) et [skills de profil et de projet](../../../skills/README.md#skills-from-elsewhere) donnent les points d’intégration pour réutiliser et partager les capacités.

| Lot | Livrable utilisable | Dépend de |
|---|---|---|
| 1 | Catalogue local consultable et diagnostic par algorithme | Registre QGIS actuel |
| 2 | Proposition vérifiée et exécution de l’aire de desserte | Lot 1 |
| 3 | Détails de traitement sur la couche et réexécution | Lot 2 |
| 4 | Aide à l’activation ou l’installation et ajout de skills avec prérequis déclarés | Lots 1 et 2 |
| 5 | Modèles réutilisables et inventaires de référence par version | Lots 3 et 4 |

Les lots 1 à 3 constituent le premier parcours. Les lots 4 et 5 étendent la découverte aux ressources que le QGIS ouvert pourra acquérir ou partager.

## Lot 1 — Catalogue local consultable

- [x] Extraire un instantané de `QgsApplication.processingRegistry()` sur le thread QGIS. Pour chaque entrée, lire l’identifiant canonique, le fournisseur, le groupe, les libellés, les mots-clés, les drapeaux et les types d’entrée et de sortie. Inclure les algorithmes de plugins, de scripts et de modèles effectivement enregistrés, ainsi que les entrées masquées et obsolètes dans le filtre **Toutes les entrées**.
- [x] Conserver des valeurs Python simples dans l’index. Invalider les entrées sur ajout, retrait ou rechargement d’un fournisseur, sur changement de projet pour les modèles du projet, et via **Actualiser**. Vérifier la révision du catalogue pendant la pagination. Reprendre une recherche à la première page si elle a changé.
- [x] Présenter les états **Éligible**, **À vérifier**, **Indisponible** et **Obsolète**, avec des motifs précis. Lire `_why_not` pour une fiche ou une présélection courte, et de nouveau avant une exécution. Le catalogue peut ainsi couvrir tout le registre sans lancer la vérification d’exécution de chaque fournisseur à l’ouverture.
- [x] Ajouter une recherche paginée avec priorité à l’identifiant exact, gestion des accents, synonymes français et anglais et filtres fournisseur, disponibilité et géométrie de sortie. Commencer par `isochrone`, `aire de desserte`, `service area`, `iso-area` et `accessibilité`. Donner à l’Agent une liste courte et des fiches à la demande. Donner à l’utilisateur l’accès à toutes les pages depuis l’Agent.
- [x] Faire lire le même catalogue au diagnostic et à la nouvelle vue. Conserver les contrats actuels de `find_algorithms`, `describe_algorithm` et des routes [REST Processing](../../../filtermate_api/server/routers/processing.py) pour leurs appelants existants.

**Acceptation.** La somme des entrées paginées correspond au registre de la session sur une révision donnée. Un algorithme bloqué est trouvable par identifiant et affiche son motif. Le chargement puis le retrait d’un fournisseur de test modifient les résultats sans redémarrage. La recherche « isochrone » classe les outils d’accessibilité devant un outil de tampon.

## Lot 2 — Proposer un traitement depuis la carte

- [x] Ajouter un format de proposition structuré avec l’objectif, les entrées, les identifiants d’algorithme, les paramètres prévus, les unités, les hypothèses, les dépendances et la géométrie attendue. Lier les couches par identifiant. Représenter le point cliqué par ses coordonnées numériques et son SCR, en réutilisant le raccourci de saisie existant.
- [x] Ajouter une vérification avant exécution. Résoudre les couches, le périmètre et les sélections, vérifier les types et les paramètres obligatoires, et afficher les valeurs par défaut qui influencent le résultat. Séparer dans le code la résolution des entrées et la préparation des fichiers de travail. Réserver la matérialisation des entrées et le `checkParameterValues` qui en dépend au moteur d’exécution. Marquer explicitement ces vérifications différées sur la proposition.
- [x] Rendre la proposition modifiable depuis une carte de l’Agent avec choix des entrées, paramètres clés et libellé de la sortie. À la validation, relire le registre, les paramètres, les sélections et les autorisations du mode actif. Une proposition devenue incompatible demande une correction avant exécution. Appliquer la politique du mode et les contrôles du moteur existant lors du lancement.
- [x] Ajouter un skill d’analyse de réseau, chargé depuis les mots de la demande ou par commande. Pour une desserte à pied, vérifier que les lignes forment un réseau adapté et que le point peut être rattaché. Afficher la vitesse ou le champ de vitesse, les unités, la tolérance de rattachement et les hypothèses de sens de circulation. Si un paramètre change entre deux versions de QGIS, résoudre son nom et son unité à partir de la fiche du fournisseur et de la méthode testée sur cette version.
- [x] Proposer le résultat natif comme **tronçons accessibles**, avec points de limite lorsque demandés et disponibles. Pour des **polygones**, proposer une méthode dédiée documentée et afficher le rôle de l’interpolation lorsqu’elle intervient. [Analyse de réseau QGIS](https://docs.qgis.org/3.44/en/docs/user_manual/processing_algs/qgis/networkanalysis.html) · [Génération d’iso-aires avec QNEAT](https://root676.github.io/IsoAreaAlgs.html)
- [x] Si le projet ne possède pas de réseau approprié, proposer une couche à fournir ou un fournisseur de données déjà autorisé. Si le résultat repose sur un service de routage distant, afficher le service, le profil de déplacement et les coordonnées qui seraient transmises, puis appliquer les autorisations réseau existantes. [ORS Tools](https://plugins.qgis.org/plugins/ORStools/)

**Acceptation.** Depuis un point capturé en SCR projeté, l’Agent prépare 10 minutes à 4,5 km/h avec une vitesse explicitement choisie pour l’essai. Sur un réseau synthétique, il atteint un tronçon situé à 500 m, s’arrête avant un nœud à 1 km et laisse de côté une branche proche mais déconnectée. Les vérifications couvrent un point hors tolérance et une demande de polygones avec seulement le fournisseur natif chargé.

## Lot 3 — Tracer les traitements et les relancer

- [x] Enregistrer chaque tentative Processing lancée par l’Agent, juste autour de `run_algorithm`. Utiliser un identifiant unique, une version de schéma, la version de QGIS et les versions de fournisseur disponibles, les entrées réellement résolues, les paramètres effectivement transmis hors chemins et valeurs sensibles, les conversions de SCR et d’unités, les avertissements, les sorties et l’état final. Distinguer une tentative annulée ou échouée d’une sortie effectivement créée.
- [x] Garder le détail dans le projet et relier les couches de sortie à l’entrée du journal par une propriété personnalisée. Reprendre les conventions de [stockage projet des recettes](../../../adapters/agent/recipes_store.py) et vérifier la persistance du lien lorsque les sorties temporaires sont enregistrées par le [stockage de l’Agent](../../../adapters/agent/data_store.py). Borner les journaux et messages tout en conservant les références des couches présentes. Exposer uniquement un résumé maîtrisé au modèle.
- [x] Ajouter **Détails du traitement** sur une couche produite par l’Agent, et un lien depuis sa carte de résultat. Afficher la méthode, les unités et les avertissements au premier niveau. Afficher les paramètres et versions dans le détail. Indiquer quand les données ont changé ou quand leur version est inconnue.
- [x] Ajouter **Relancer avec d’autres entrées**. Repartir des paramètres conservés et refaire la vérification du lot 2, avec remappage explicite d’une couche absente. Créer une nouvelle entrée pour la relance. Relier une couche restaurée par le redo à son exécution d’origine. Pour les modèles, afficher dès ce lot la définition et les dépendances connues. Afficher ensuite les étapes effectivement observées lorsque le fournisseur les expose.

**Acceptation.** Après calcul, annulation et rétablissement, puis sauvegarde et réouverture du projet, la couche restaurée retrouve sa fiche. Une relance avec une autre couche a son propre identifiant. Un algorithme disparu, une sélection modifiée ou un paramètre devenu incompatible sont signalés avant la relance. Les traces d’annulation et d’échec ne déclarent aucune sortie non produite.

## Lot 4 — Trouver et ajouter une capacité manquante

- [x] Regrouper les preuves locales et les résultats des trois recherches existantes dans une proposition d’installation. Afficher le type d’artefact, l’éditeur, la source, la version, les bornes QGIS, les dépendances déclarées, la géométrie ou le résultat annoncé et l’action à effectuer. Une entrée du dépôt officiel établit sa présence dans le catalogue. Le chargement du fournisseur et la présence de l’identifiant établissent sa disponibilité dans cette session.
- [x] Pour un plugin QGIS, ouvrir le gestionnaire natif et préremplir son nom lorsque l’API le permet. Pour une dépendance, préciser s’il s’agit du Python de QGIS, d’un exécutable système ou d’un service et donner la vérification correspondante. Pour un modèle ou un script, réutiliser la carte de revue et l’installateur existants lorsque le format est pris en charge. La validation de la ressource, son installation et le lancement d’un calcul sont des actions distinctes dans l’interface.
- [x] Après installation ou activation par l’utilisateur, rafraîchir le catalogue et vérifier l’identifiant attendu. Afficher l’état constaté si l’extension est présente et que son fournisseur reste indisponible. Reprendre le calcul depuis la proposition mise à jour.
- [x] Ajouter aux dossiers de skills un manifeste facultatif de ressources, versionné et lisible sur la carte du skill. Le manifeste déclare des capacités, des identifiants ou des alternatives de fournisseurs, des contraintes de version et des liens de documentation. Le champ `requires` de `SKILL.md` continue d’exprimer les outils requis. Valider le manifeste avec les mêmes bornes, contrôles d’origine et règles de révision que le texte du skill. Faire porter l’approbation du skill sur les deux fichiers lorsqu’ils sont présents.
- [x] Fournir un exemple copiable dans `FilterMate/skills` ou `filtermate_skills`, avec une alternative native et une alternative fournie par un plugin. Le catalogue détecte l’ajout au rafraîchissement. Les outils et permissions du skill suivent les règles actuelles, selon son origine et le mode de l’Agent.

**Acceptation.** Une demande de polygones présente la branche QNEAT3 ou QNEAT adaptée à la version et rappelle la dépendance quand la version ciblée la déclare. Un second scénario simule un fournisseur SAGA présent avec un exécutable manquant et vérifie la reprise après configuration. Un profil de test séparé confirme le cas avec les composants réels. Un skill ajouté depuis un dossier apparaît et présente ses prérequis. Une modification de son manifeste déclenche une nouvelle revue. [QNEAT3](https://plugins.qgis.org/plugins/QNEAT3/) · [QNEAT 4](https://plugins.qgis.org/plugins/QNEAT/version/4.0/) · [SAGA NextGen](https://plugins.qgis.org/plugins/processing_saga_nextgen/)

## Lot 5 — Réutiliser et suivre les versions

- [x] Construire une définition de modèle à partir des étapes Processing réussies et de leurs liaisons de données. Soumettre cette définition au constructeur et à la carte d’installation existants. Pour une recette qui combine calculs, styles ou actions du projet, proposer la [recette FilterMate](../../../core/agent/recipes.py) avec les étapes qui lui correspondent.
- [x] Exporter en CI des instantanés `qgis_process --json list` pour les images QGIS du banc et compléter la vérification par le registre du bureau pour les fournisseurs propres au projet. Comparer les identifiants et les signatures des paramètres clés. Utiliser les écarts pour maintenir les synonymes et les règles de préparation. [QGIS Processing Executor](https://docs.qgis.org/3.44/en/docs/user_manual/processing/standalone.html) · [qgisprocess](https://github.com/r-spatial/qgisprocess)
- [x] Pour un plugin hors de la session courante, enrichir les fiches uniquement à partir de métadonnées déclarées ou d’un inventaire obtenu dans un profil de test. Afficher la version et la provenance de cet inventaire. Le dépôt officiel, QGIS Hub et GitHub restent des sources de candidats. Un projet d’équipe peut proposer ses propres skills et collections via les dossiers déjà pris en charge. [QGIS Hub Plugin](https://qgis.github.io/QGIS-Hub-Plugin/) · [QGIS Resource Sharing](https://qgis-contribution.github.io/QGIS-ResourceSharing/)

**Acceptation.** Le modèle généré pour une chaîne compatible est reconnu dans la boîte à outils QGIS, et sa réexécution sur les mêmes données de test reproduit la sortie attendue. Une différence de signature entre deux versions est détectée par le banc et donne lieu à une vérification explicite de la méthode.

## Validation et ordre de revue

### Extension aux sources bathymétriques

Le parcours propose des grilles numériques, des levés et des cartes par région. Vérifier les WMS Shom, EMODnet et GEBCO sur leurs capacités réelles. Tester une petite grille GMRT et son import comme raster avec la permission de lecture des données. Si les catalogues ne couvrent pas la zone ou l’usage, afficher des candidats Web et des références pertinentes via la recherche publique, Crossref ou les bibliothèques GitHub. L’utilisateur peut comparer les unités, la référence verticale, la résolution et la couverture produit par produit.

1. Rejouer le parcours isochrone sur QGIS 3.44 après les lots 1 et 2. Couvrir les modes Répondre, Proposer, Agir et Auto, une couche protégée, puis un fournisseur retiré entre proposition et exécution. Mesurer l’ouverture du catalogue et la taille d’une réponse après l’ajout d’un fournisseur volumineux.
2. Terminer le lot 3 sur QGIS 3.44 et un QGIS 4 avec les quatre cas de traçabilité, succès, échec, annulation et réouverture. Vérifier aussi les couches persistées et la restauration par Undo et Redo.
3. Vérifier le chargement à chaud et le repli du gestionnaire sur QGIS 3.22. Rejouer les recherches externes avec des réponses de référence, puis lancer un essai réel par source avec des termes publics. Couvrir les recherches désactivées et une ressource dont la compatibilité reste à établir.
4. Appliquer les traductions aux nouvelles cartes et aux actions du catalogue. Ajouter pour chaque skill ses cas d’évaluation, dont un piège qui exige une géométrie différente ou rencontre un fournisseur absent.

```bash
python3 -m pytest -q tests/unit/agent tests/unit/adapters/public_api tests/unit/ui/controllers -p no:cacheprovider
python3 scripts/agent_eval.py --families
python3 scripts/export_agent_skills.py --check
docker run --rm --init -v "$PWD:/src:ro" -e QT_QPA_PLATFORM=offscreen -e FM_DURABLE_DIR=/var/tmp \
  qgis/qgis:ltr python3 /src/tests/qgis_headless/check_agent_processing.py
```

### Résultats

| Image QGIS | Entrées du registre de test | Vérifications Processing |
| --- | ---: | ---: |
| 3.22.16 Białowieża | 1 026 | 107 réussies |
| 3.28.15 Firenze | 1 034 | 60 réussies lors du premier passage |
| 3.44.15 Solothurn | 732 | 108 réussies |
| 4.2.3 Belém do Pará | 774 | 108 réussies |
| 4.4.0 Auckland, image stable | 787 | 108 réussies |
| 4.4.0 Auckland, Debian Trixie | 467 | 108 réussies |
| 4.3.0 Master | 787 | 60 réussies lors du premier passage |

- Sur le réseau projeté, dix minutes à 4,5 km/h atteignent le tronçon à 500 m et excluent la branche déconnectée. Les tests couvrent le point hors tolérance, le changement de sélection et de filtre, le retrait d’un fournisseur, les quatre modes de l’Agent et la lecture d’une couche protégée.
- Sur QGIS 3.44, un fournisseur synthétique de 1 500 algorithmes donne une première réponse de 12 entrées en 66 ms dans le conteneur de test. La réponse JSON occupe 3 359 octets.
- Les traces de succès, échec et annulation sont vérifiées. Une sauvegarde et une réouverture restaurent le journal et les liens des couches, que le redo conserve aussi. Une chaîne tampon puis centroïdes reconstituée depuis les traces produit trois entités lors de sa réexécution.
- Dans un profil QGIS 3.44 isolé, SAGA NextGen 1.3.0 avec SAGA 9.9.3 produit un centroïde après rétablissement de `saga_cmd`. La version 1.3.1 appelle `QgsProcessingUtils.userFolder`, absent des images QGIS 3.44 et 4.2 du banc. Le diagnostic signale ce blocage avant exécution. La revue d’un skill couvre son manifeste. Sa modification exige une nouvelle approbation.
- Les inventaires CLI de QGIS 3.22 et 3.44 montrent 84 ajouts, 16 retraits et quatre changements de signature, dont les deux algorithmes d’aire de desserte.
- Les WMS EMODnet, GEBCO et Shom Litto3D ont été interrogés dans QGIS. Une grille GMRT en EPSG:4326 au large de Brest a été chargée, avec des échantillons de −75,46 à −8,56 m. Les recherches réelles ont couvert Crossref, GitHub, le dépôt d’extensions QGIS et QGIS Hub.
- Sur une emprise atlantique de 0,03° de côté, GMRT donne 3 465 pixels valides sur 3 520 avec `topo`, et zéro avec `topo-mask`. La trace donne la taille des pixels dans le SCR et les valeurs en mètres. La référence verticale reste inconnue. [GMRT GridServer](https://www.gmrt.org/services/gridserverinfo.php)
- Le banc Agent passe ses 354 scénarios scriptés en configuration standard et par familles d’outils. Les libellés de la bibliothèque, du NDVI, des chaînes et de la trace sont disponibles en français. Les 72 schémas du catalogue MCP publié correspondent à la génération actuelle.
- Les 68 tests HTTP et de transport vérifiés séparément sur la boucle locale passent. Les trois images QGIS rejouées couvrent la revue sans exécution en Répondre, la relance d’une chaîne, sa suspension au changement de mode, la couverture observée des sorties NDVI et la connexité par départ des aires de desserte.
