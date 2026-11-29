# Trois garde-fous : la coupe du post LinkedIn (48 s, 4:5)

Première vidéo de la feuille de route : une phrase filtre les couches, un clic annule, un clic rétablit. Six plans,
sans narrateur, pour le fil LinkedIn. Le scénario plan par plan est dans le doc de l'article, onglet « Vidéos », section
« Coupe du post, 30 s : trois garde-fous » (le premier montage tenait en 30 s ; il a été allongé le 29/11, voir
« Le temps de lire » plus bas).

**État au 29/11/2026 : la chaîne est écrite et une coupe de répétition existe. Rien n'est publiable.** Dans la
répétition, le modèle est joué : un faux fournisseur local envoie des appels d'outils écrits d'avance. Tout le reste
est réel (QGIS 4.2.3, le plugin de `main`, les outils, les cartes d'autorisation, les comptes, Comparer, Annuler).
Chaque image de la répétition porte le bandeau « RÉPÉTITION · modèle joué · ne pas publier », et son nom de fichier
finit par `-repetition`.

## Les six plans

| Plan | Durée | À l'image | Légende |
| --- | --- | --- | --- |
| Accroche | 0 à 9 s | Projet vide, mode Agir. La phrase se tape, les couches arrivent | Une phrase filtre vos couches. Un clic annule, un clic rétablit. |
| 1, avant | 9 à 21 s | Menu des modes, « Proposer ». La demande de filtre, la carte « Autorisation », clic sur Oui | 1. Il demande avant d'agir. |
| 2, pendant | 21 à 27 s | La seconde carte et son Oui, puis les comptes des deux étapes | 2. Des filtres spatiaux enchaînés. Dessous : « Tampon de 500 m, puis intersection. », puis « Chaque étape donne son compte. » |
| 3, après | 27 à 38,5 s | Comparer : le trait glisse. Annuler, puis Rétablir | 3. Un historique : Annuler, Rétablir. Dessous : « Comparez avant et après. », « Annuler : retour à 2 995 bâtiments. », « Rétablir : de nouveau 108. » |
| Preuve | 38,5 à 43 s | Le compte final sur le total | 108 sur 2 995. Zonage officiel, crue centennale : une intersection, pas un diagnostic. |
| Signature | 43 à 47,5 s | Carton de fin | L'agent QGIS qu'on peut vérifier. Gratuit, open source. Quelle ville ensuite ? |

La légende d'un plan a deux lignes : son titre, puis une ligne bleue qui suit le geste à l'image. Les nombres de cette
ligne viennent de la prise (`proof.json`), et seulement ceux que le montage a vérifiés : Annuler a tout rendu,
Rétablir a rendu le même compte.

Les deux demandes tapées : « Ajoute les bâtiments, les voies et la rivière Urumea à Saint-Sébastien, avec la zone
inondable. », puis « Garde les bâtiments à moins de 500 m de la rivière, dans la zone inondable. »

## Ce que les légendes mettent en avant

La première accroche disait « Un agent IA dans QGIS ? À une condition : tout vérifier. » Retour du 29/11 : mettre en
avant l'historique Annuler / Rétablir et ce que le filtre sait faire. L'accroche nomme donc les deux, le plan 2 dit
les filtres spatiaux enchaînés (tampon, intersection), le plan 3 dit l'historique et donne les comptes d'Annuler et
de Rétablir, qui passent moins vite qu'avant (1,6 × au lieu de 2,3 ×).

## Le temps de lire

Le premier montage tenait en 30 s : la frappe passait en une seconde, dans la police du dock, et personne ne
pouvait lire les demandes. Depuis le 29/11 :

- **Chaque demande s'écrit en grand sur le bas de la carte**, lettre à lettre, calée sur la frappe réelle du dock
  (repères `ask:` et `typed:` de la prise). Le texte vient du fil de la prise, pas du script de montage.
- **Elle reste à l'écran après l'envoi** : la première 7 s en tout, la seconde 6,5 s.
- **La frappe et les cartes d'autorisation passent à vitesse réelle** (0,9 à 1,2 ×) ; seules les attentes sont
  raccourcies (l'arrivée des données, 5,9 ×).
- `--pace 1.2` allonge tous les plans d'un cinquième, `--pace 0.8` les resserre.

## Tourner et monter

```bash
# Une fois : le zonage officiel (URA, crue centennale de l'Urumea) dans $FM_WORK/data
#   https://www.geo.euskadi.eus/cartografia/DatosDescarga/Aguas_Interiores/INUNDABILIDAD/CARTOGRAFIA_PELIGROSIDAD/URA0501GInundabilidad_ETRS89.zip
#   ogr2ogr -f GPKG zone_inondable_urumea_t100.gpkg CT_0501GInundabilidad_2025.shp \
#     -where "RIO = 'Urumea' AND CODIGO = 'Q0100'" -nln zone_inondable_t100 -nlt PROMOTE_TO_MULTI

# Répétition (modèle joué), en français puis en anglais
scripts/guardrails_take.sh rep-fr fr
scripts/guardrails_take.sh rep-en en

# Prise avec un vrai modèle
FM_GUARD_PROVIDER=ollama FM_AGENT_MODEL=qwen3:8b FM_DOCKER_ARGS="--network host" scripts/guardrails_take.sh local-fr fr
FM_GUARD_PROVIDER=anthropic FM_AGENT_KEY=<clé révocable> FM_AGENT_MODEL=<id exact> scripts/guardrails_take.sh cle-fr fr

# Montage (PIL et ffmpeg sont dans l'image)
cp scripts/guardrails_render.py ~/dev/fm-video-guardrails/scripts/
docker run --rm --user "$(id -u):$(id -g)" -v ~/dev/fm-video-guardrails:/w fm-video-pdf-lot5 \
  python3 /w/scripts/guardrails_render.py --take /w/out/rep-fr/urumea
```

Rien ne s'ouvre à l'écran : QGIS tourne dans Docker sous Xvfb, sur un profil jetable. Une prise dure environ
1 min 30 ; le montage, une minute. Les sorties sont dans `$FM_WORK/out/<prise>/` : `urumea/` (images, `meta.json`,
`tools.jsonl`, `r1-observed.json`, `r2-observed.json`, `verified-observations.json`, `proof.json`) et `final/` (le
MP4, une planche de douze images, la couverture, `*.edl.json`).

| Fichier | Rôle |
| --- | --- |
| `scripts/guardrails_capture.py` | La scène, posée sur `scripts/site_videos.py` : frappe, clics, réponses aux cartes, repères |
| `scripts/guardrails_take.sh` | Lance une prise sans écran et écrit sa provenance |
| `scripts/guardrails_render.py` | Monte la coupe 4:5 : la carte, une loupe sur le dock, la légende |

## Ce que la répétition du 29/11 a vérifié

Prise `rep4`, plugin de `main` (5eeb0626), image `fm-video-pdf-lot5` (QGIS 4.2.3), données OpenStreetMap lues en
direct.

| Point | Observé |
| --- | --- |
| Bâtiments apportés | 2 995 emprises (OpenStreetMap, Overpass) |
| Après le tampon de 500 m autour de l'Urumea | 1 826 d'après la carte d'étape ; 1 827 au recomptage (un bâtiment à la limite du tampon) |
| Après l'intersection avec le zonage T100 | 108, les mêmes identifiants que le recomptage indépendant |
| Annuler, puis Rétablir | 2 995, puis 108, un clic chacun |
| Cartes d'autorisation du filtre | Deux, une par étape : « Filtre sur Bâtiments par Urumea », « Intersect · Tampon 500 · toute la couche » |

Le recomptage n'utilise aucun code du plugin : union de la rivière, tampon de 500 m, intersection avec le zonage, en
EPSG:25830, identifiants `osm_id` comparés. Le montage refuse de sortir un film si le recomptage ne donne pas les
mêmes entités que le filtre, ou si Annuler ne rend pas tout.

## Ce qui n'est pas réel, ou pas montrable

- **Le modèle est joué.** La répétition ne dit rien de ce qu'un vrai modèle appelle, ni dans quel ordre.
- **Entre les deux demandes, le script range la carte** : noms des couches, style, rivière réduite à l'Urumea,
  couches annexes masquées. Un vrai modèle devra le faire sur demande, ou la 5.1.4 d'elle-même.
- **Le fichier du zonage est préparé avant la prise.** La demande à l'écran ne le nomme pas ; avec un vrai modèle,
  une phrase de plus donne son chemin.
- **Une carte d'autorisation peut attendre hors du champ.** Quand le fil est déjà long, le fil ne défile pas
  jusqu'à la carte qui attend : dans `rep4`, les deux cartes du filtre n'étaient pas visibles d'elles-mêmes
  (`in_view_by_itself: false` dans `r2-observed.json`). Le script fait défiler pour la prise. À corriger dans le
  plugin avant une prise publiable.
- **La carte « Conserver ce travail ? » arrive après chaque demande** et pousse les comptes hors du fil. Le montage
  la coupe après le filtre (la loupe saute à la coupe, elle ne glisse pas dessus) ; on la voit encore passer dans
  l'accroche, le temps du clic sur « Continuer en mémoire ».
- **Les couches arrivent avec les couleurs aléatoires de QGIS**, visibles deux à trois secondes dans l'accroche.
- **Le carton de fin est dessiné.** Le plan du gestionnaire d'extensions reste à tourner, sur un profil sans le
  plugin.
- **Pas de son** : une piste muette. Musique et bruitages restent à choisir.

## Pour la prise publiable

1. La 5.1.4 : quatre modes au lieu de trois dans le menu, carte de sauvegarde retirée, style des couches ajoutées.
   La scène choisit le mode par son nom (`propose`) et répond à toute carte qui se présente : elle se rejoue telle
   quelle.
2. Un vrai modèle : une clé d'API ou un modèle local. Relire `tools.jsonl` et `verified-observations.json` avant de
   monter.
3. Une prise par langue, le même jour, puis la coupe de 55 s de l'article depuis les mêmes prises.
