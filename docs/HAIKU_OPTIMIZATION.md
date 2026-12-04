# Haiku optimisé pour FilterMate

Date : 4 décembre 2026.

## Activation

Dans **AGENT → Réglages → Fournisseur**, choisir Anthropic et `claude-haiku-5-5`, puis cocher **Haiku optimisé pour FilterMate** et enregistrer.

Le profil est facultatif et désactivé par défaut. Il s'applique à Haiku 5.5, y compris ses identifiants datés et `-latest`. Un autre modèle ou fournisseur conserve son fonctionnement habituel, même si le choix du profil reste mémorisé. Le changement de profil reconstruit le moteur de conversation.

Ce profil spécialise les requêtes envoyées à un modèle existant ; il ne modifie pas les poids du modèle et ne réalise pas de fine-tuning.

## Optimisations

- Consignes spécialisées dans les opérations SIG de FilterMate, plus courtes que les consignes générales.
- Index des capacités réduit aux noms exacts des outils disponibles ; leurs schémas complets sont conservés lorsqu'ils sont proposés au modèle.
- Conservation du chargement des outils et des skills par tâche et du préchargement local existant, sans appel supplémentaire à un modèle de classement.
- Historique limité à 24 000 caractères avant la compaction entre demandes, contre 60 000 pour le profil distant habituel. La compaction préserve les échanges complets les plus récents et renvoie l'état actuel du projet.
- Suppression des espaces JSON inutiles dans les résultats d'outils envoyés à l'API, sans réécrire les chaînes, les nombres, les images ou les signatures. L'historique original n'est pas modifié.
- Effort `low` par défaut, avec priorité à un niveau explicitement choisi par l'utilisateur.
- Sortie plafonnée à 4 096 tokens par appel, ou moins si la configuration impose déjà une limite plus basse.
- Réutilisation des points de cache existants pour les instructions et les outils.

Les outils de filtrage courants restent proposés dès le départ. Réduire ce noyau peut ajouter des allers-retours et invalider le cache ; ce profil conserve donc le noyau mesuré du projet.

La limite d'historique s'applique entre les demandes utilisateur, pas comme un plafond dur de contexte pendant une mission. Les longs résultats et les skills d'une demande en cours peuvent dépasser cette taille. Le plafond de sortie peut également interrompre la génération d'un script long ; le moteur signale une réponse tronquée, et le profil peut être désactivé pour ce travail.

## Protections

Les schémas de validation et les permissions sont inchangés. Le mode d'autonomie, les couches protégées, les restrictions de sources, le choix de partager les valeurs et les confirmations restent appliqués par le code.

Les consignes spécialisées conservent notamment les règles de vérification des filtres, de lecture des valeurs réelles, de modification des données uniquement sur demande, de sauvegarde explicite et de traitement des contenus externes comme des données non fiables.

Le profil ne change pas de modèle, n'active pas de source et ne contourne pas le consentement au fournisseur. Il ne met pas en place le serveur d'abonnement ou les quotas commerciaux décrits dans l'étude économique.

## Mesures hors ligne

Mesures du 4 décembre 2026, sur le banc à réponses simulées, sans appel API payant :

| Mesure | Profil habituel | Haiku optimisé |
|---|---:|---:|
| Cas réussis | 336 / 336 | 336 / 336 |
| Appels au modèle simulé | 799 | 799 |
| Caractères cumulés des requêtes HTTP | 21 732 965 | 18 729 183 |
| Plus grande requête HTTP | 42 387 | 38 424 |

Réduction des caractères cumulés : **13,8 %**, sans appel supplémentaire sur ces cas.

Sur la conversation de référence de treize demandes : 28 appels dans les deux profils, 832 339 → 732 357 caractères de contenu envoyés, soit **12,0 % de moins**. L'estimation pondérée des entrées avec cache baisse de 195 541 à 173 040 unités de caractères, soit **11,5 %**. Ces unités ne sont ni des tokens mesurés ni des dollars.

Le banc rejoue des appels prédéfinis : ces résultats vérifient les chemins d'exécution et le volume des requêtes, pas la qualité des décisions d'un vrai Haiku. Un test API réel reste nécessaire pour mesurer la réussite, les tokens facturés, les effets de l'effort faible et la qualité de découverte des outils avec l'index raccourci. Aucune baisse de facture ou de latence n'est garantie par ces chiffres.

## Reproduire les vérifications

```bash
python3 scripts/agent_eval.py --families --model claude-haiku-5-5 --json /tmp/filtermate-agent-default.json
python3 scripts/agent_eval.py --haiku-optimized --json /tmp/filtermate-agent-haiku.json
python3 scripts/agent_request_weight.py --conversation --haiku-optimized
python3 scripts/agent_request_weight.py --conversation --memory --haiku-optimized
python3 -m pytest tests/unit/agent/test_haiku_optimization.py tests/unit/agent/test_agent_request_weight.py
```

Pour un essai API réel, le banc existant lit la clé dans `FILTERMATE_AGENT_API_KEY`. Les options suivantes consomment des crédits :

```bash
python3 scripts/agent_eval.py --live --provider anthropic --model claude-haiku-5-5 --haiku-optimized --repeat 3 --json /tmp/filtermate-agent-haiku-live.json
```

Comparer avec une exécution sans `--haiku-optimized`, avec `--families`, sur les mêmes cas et avec le même nombre de répétitions. Une facture inférieure ne suffit pas si le taux de réussite ou le temps de support se dégrade.

## Offre d'appel étudiée

L'étude économique retient désormais **9 € HT par mois, avec 2 $ de budget API et 200 unités** par client. À coûts de mission inchangés, cela représente environ 200 demandes simples ou 40 missions standards ; les gains du profil ne sont pas ajoutés à cette promesse avant mesure réelle.

Avec 160 $ réservés aux clients, la capacité budgétaire est de 80 comptes Essentiel consommant entièrement leur quota. La contribution estimée à 9 € est de 3,43 € par client après 2 € d'API, 0,57 € de paiement, 1 € d'hébergement alloué et 2 € de support valorisé, avant les autres dépenses et sans compter les crédits inclus.

## Références API

- [Paramètre d'effort Claude](https://platform.claude.com/docs/en/build-with-claude/effort).
- [Cache des requêtes Claude](https://platform.claude.com/docs/en/build-with-claude/prompt-caching).
- [Tarification des modèles et du contexte long](https://platform.claude.com/docs/en/about-claude/pricing).
