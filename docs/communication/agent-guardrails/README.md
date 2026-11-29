# Trois garde-fous : la coupe du post LinkedIn (48 s, 16:9)

Première vidéo de la feuille de route : une phrase filtre les couches, un clic annule, un clic rétablit. Sans
narrateur, pour le fil LinkedIn. Le scénario plan par plan est dans le doc de l'article, onglet « Vidéos », section
« Coupe du post, 30 s : trois garde-fous » ; le montage a changé trois fois le 29/11, voir « Le cadre » plus bas.

**État au 29/11/2026 : la chaîne est écrite et une coupe de répétition existe. Rien n'est publiable.** Dans la
répétition, le modèle est joué : un faux fournisseur local envoie des appels d'outils écrits d'avance. Tout le reste
est réel (QGIS 4.2.3, le plugin de `main`, les outils, les cartes d'autorisation, les comptes, Comparer, Annuler).
Chaque image de la répétition porte le bandeau « RÉPÉTITION · modèle joué · ne pas publier », et son nom de fichier
finit par `-repetition`.

## Les plans

| Plan | Durée | Où est la caméra | Étiquette |
| --- | --- | --- | --- |
| Ouverture | 0 à 2 s | La fenêtre de QGIS, entière | Une phrase filtre vos couches. Un clic annule, un clic rétablit. |
| Accroche | 2 à 11 s | Le champ de saisie du dock, puis la fenêtre entière : les couches arrivent | |
| 1, avant | 11 à 23 s | Le menu des modes, le champ de saisie, la carte « Autorisation » | 1 · Il demande avant d'agir |
| 2, pendant | 23 à 29 s | La seconde carte, le compte de l'étape, puis la fenêtre entière | 2 · Filtres spatiaux enchaînés : tampon 500 m, puis intersection. Puis : 2 · Chaque étape donne son compte |
| 3, après | 29 à 40 s | La fenêtre entière pour Comparer, puis le bas du dock et la carte | 3 · Historique : comparez avant et après. Puis : 3 · Annuler : retour à 2 995 bâtiments. Puis : 3 · Rétablir : de nouveau 108 |
| Preuve | 40 à 44 s | La fenêtre entière | 108 bâtiments sur 2 995. Dessus : Zonage officiel, crue centennale : une intersection, pas un diagnostic |
| Signature | 44 à 47,5 s | Carton de fin | L'agent QGIS qu'on peut vérifier. Gratuit, open source. Quelle ville ensuite ? |

Les nombres des étiquettes viennent de la prise (`proof.json`), et seulement ceux que le montage a vérifiés : Annuler a
tout rendu, Rétablir a rendu le même compte.

Les deux demandes tapées : « Ajoute les bâtiments, les voies et la rivière Urumea à Saint-Sébastien, avec la zone
inondable. », puis « Garde les bâtiments à moins de 500 m de la rivière, dans la zone inondable. »

## Le cadre

L'image est la fenêtre de QGIS, entière, et une caméra qui va à ce qui compte, comme dans les vidéos du site : le
montage reprend la caméra, le curseur et les étiquettes de `scripts/site_video_render.py`. Trois retours du 29/11 y ont
mené :

- **« On n'a pas le temps de voir les prompts. »** La frappe et les cartes d'autorisation passent à vitesse réelle
  (0,9 à 1,2 ×). Seules les attentes sont raccourcies, et l'image le dit pendant qu'elle le fait (« Attente
  raccourcie », en bas à droite). `--pace 1.2` allonge tous les plans d'un cinquième.
- **« Mettre en valeur l'historique Annuler / Rétablir, les capacités de filtre. »** La phrase d'ouverture nomme les
  deux ; les étiquettes disent les filtres enchaînés et donnent le compte d'Annuler et de Rétablir, qui passent à
  1,6 × au lieu de 2,3 ×.
- **« On voit deux fois le prompt », « vision QGIS globale et zoom comme sur les vidéos précédentes ».** Le premier
  montage empilait la carte, une loupe sur le dock et la demande réécrite en grand (format 4:5). Il est remplacé :
  la demande se lit là où elle est tapée, dans le dock, la caméra sur son champ (zoom 4 ×). Rien ne l'écrit une
  seconde fois.

Ce que le 16:9 coûte : sur un téléphone, la vidéo occupe moins de hauteur dans le fil qu'un 4:5, et le texte du dock
y est petit hors des plans serrés.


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
docker run --rm --user "$(id -u):$(id -g)" -v ~/dev/fm-video-guardrails:/w -v "$PWD:/src:ro" fm-video-pdf-lot5 \
  python3 /src/scripts/guardrails_render.py --take /w/out/rep-fr/urumea
```

Rien ne s'ouvre à l'écran : QGIS tourne dans Docker sous Xvfb, sur un profil jetable. Une prise dure environ
1 min 30 ; le montage, une minute. Les sorties sont dans `$FM_WORK/out/<prise>/` : `urumea/` (images, `meta.json`,
`tools.jsonl`, `r1-observed.json`, `r2-observed.json`, `verified-observations.json`, `proof.json`) et `final/` (le
MP4, une planche de douze images, la couverture, `*.edl.json`).

| Fichier | Rôle |
| --- | --- |
| `scripts/guardrails_capture.py` | La scène, posée sur `scripts/site_videos.py` : frappe, clics, réponses aux cartes, repères |
| `scripts/guardrails_take.sh` | Lance une prise sans écran et écrit sa provenance |
| `scripts/guardrails_render.py` | Monte la coupe 16:9 : la fenêtre entière, la caméra, les étiquettes (avec `scripts/site_video_render.py` et les polices de `resources/fonts/`) |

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
  la coupe après le filtre ; elle reste dans le dock, petite, dans les plans où la fenêtre est entière.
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
