# Défiltrage intelligent — note de conception

Date : 2026-12-01 · Taille : petite évolution (dock + agent)

## Intention

En mode agent, le panneau FILTERING fermé, le bouton Unfilter agit sur des réglages que l'utilisateur ne
voit pas : la couche courante et ses « couches à filtrer » cochées, ou toutes les couches filtrées si aucune
n'est cochée (`filter_mate_app.py:2576`). Les filtres posés par l'agent touchent souvent d'autres couches :
Unfilter vide la mauvaise, ou une couche sans filtre, et annonce quand même « Layer(s) unfiltered ».
Le défiltrage doit regarder l'état réel des couches et laisser l'utilisateur choisir quand la cible n'est pas
évidente.

## Objectifs

- Unfilter ne vide jamais en aveugle une cible invisible ou sans filtre.
- Le choix reste à l'utilisateur, y compris pour les filtres écrits à la main dans QGIS (aucun tri par origine).
- Même bulle que les autres menus de FilterMate (`ui/widgets/bubble_menu.py`, `bubble(menu, button)`).
- Dans le chat, « défiltre » ne vide pas tout quand plusieurs ensembles sont possibles : l'agent demande.

## Non-objectifs

- Mémoriser qui a posé chaque filtre (FilterMate ou l'utilisateur).
- Changer Undo / Redo, ou faire d'Unfilter un « retour d'un cran ».
- Changer le comportement d'Unfilter dans FILTERING ouvert quand sa cible est filtrée.

## Anti-objectifs

- Un clic de plus pour l'usage courant dans FILTERING.
- Un menu qui s'ouvre alors qu'une seule action a du sens.

## Approches envisagées

- **A — menu seulement quand la cible n'est pas évidente (retenue par Simon).** Comportement actuel si
  FILTERING est ouvert et sa cible filtrée ; bulle sinon ; clic droit ouvre toujours la bulle.
- B — bulle à chaque clic : prévisible, mais un clic de plus pour l'usage principal.
- C — bulle au clic droit seulement : ne règle pas le cas du mode agent (le clic gauche vide toujours à l'aveugle).

## Conception

### Bouton Unfilter du dock

« Cible évidente » = FILTERING est la section ouverte (ou détachée et visible) **et** la couche courante ou
l'une de ses couches cochées a un filtre actif. Alors : comportement actuel, sans changement.

Sinon, selon les couches filtrées du projet (sous-chaîne non vide, plus les dérivés raster / nuage de
points que `filter_state` rapporte) :

| Couches filtrées | Clic gauche |
|---|---|
| 0 | bouton grisé, infobulle « Aucun filtre actif » |
| 1 | défiltre cette couche directement, message nommant la couche |
| ≥ 2 | ouvre la bulle accrochée au bouton |

Clic droit : ouvre toujours la bulle (comme Compare), même avec FILTERING ouvert.

Contenu de la bulle, dans cet ordre :

1. « Dernier tour de l'agent (Bâtiments, Routes) » — seulement si le dernier tour de l'agent encore appliqué
   a filtré des couches qui le sont toujours (source : l'historique des tours, `adapters/agent/turn_checkpoint.py`).
2. « Toutes les couches filtrées (N) ».
3. Séparateur, puis une case par couche filtrée (nom + aperçu court de l'expression en infobulle), toutes
   cochées au départ ; la bulle reste ouverte quand on coche.
4. « Défiltrer la sélection » (grisé si rien n'est coché).

Les filtres écrits à la main apparaissent comme les autres : l'utilisateur décide.

L'état grisé est recalculé sur `subsetStringChanged` des couches du projet, l'ajout / retrait de couches et
le changement de section ; aussi au moment du clic (jamais de confiance aveugle dans l'état mis en cache).

Le message de fin ne dit plus « Layer(s) unfiltered » quand rien n'a changé.

### Section FILTERING désactivée

Aujourd'hui Unfilter disparaît avec FILTERING (`ui/layout/dock_chrome.py:34`). Il reste désormais visible
quand la section est désactivée, avec le comportement « cible non évidente » ci-dessus. Filter, lui, reste caché.

### Agent

- Outil `clear_filters` : la description dit qu'avec plusieurs ensembles possibles et une demande vague
  (« défiltre », « enlève les filtres »), l'agent liste les couches filtrées (`filter_state`) et demande
  lesquelles avant d'agir ; une demande explicite (« tout », une couche nommée) agit directement.
- `ALL_WHEN_NONE` (`core/agent/permissions.py:96`) reste tel quel (corrigé après relecture, 2026-12-01) :
  ce n'est pas une contradiction mais une garde de protection — un appel sans couche (REST) est traité
  comme touchant toutes les couches, pour refuser les couches protégées (`tests/unit/agent/test_permissions.py:405`).
  « Tout » pour l'agent = la liste de `filter_state`.

## Laissé au constructeur

- Où brancher le clic droit et l'état grisé (`ui/layout/action_bar_manager.py`, `configuration_manager.py:244`).
- Comment passer la liste choisie à la tâche unfilter existante (`layers_to_filter` explicite plutôt que la
  configuration de FILTERING).
- Les chaînes nouvelles passent par le skill i18n-pipeline (34 catalogues).
- Tests : unitaires sur la décision « cible évidente / 0 / 1 / ≥ 2 » (pure, sans Qt) ; banc QGIS headless
  pour la bulle et le bouton.
