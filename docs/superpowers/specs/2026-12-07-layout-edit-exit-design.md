# Sortie fiable du mode édition des panneaux — note de conception

Date : 2026-12-07 · Taille : évolution moyenne (une PR, `ui/controllers/layout_editor.py` et voisins)
Chantier A de l'audit « mode édition et widgets perso » (ordre décidé par Simon : A, puis B + C, puis D).

## Intention

Simon ne peut pas toujours sortir du mode édition des panneaux. L'audit du 2026-12-07 (worktree à jour de
`main`, f7deca4a9) a trouvé des sorties dispersées dans une dizaine de chemins, dont plusieurs peuvent échouer
ou laisser le dock à moitié gelé :

1. Discard refusé sans message quand une opération tourne ou que le projet a un format plus récent
   (`abandon`, `layout_editor.py:1515-1517`).
2. Done refusé tant que l'écriture de la disposition dans le projet échoue (`finish`, 1427-1432).
3. Escape consommé même quand la sortie échoue, sans message (`eventFilter` 1972-1975, `_row_key` 2073-2077).
4. Fermeture du dock : l'échec de `finish()` est ignoré ; le dock se ferme, la session reste et les boutons
   restent gelés (1962-1963).
5. Dock masqué (pas fermé) : la session reste ouverte.
6. `_set_editing(False)` sans garde : une RuntimeError sur un widget détruit saute `_thaw()` ; la session est
   finie mais Filter, Export, Undo… restent grisés (1261-1290).
7. Escape sans effet depuis les puces du rail et le crayon.
8. EXPLORING détaché pendant la session : la barre Done/Discard n'est pas replacée (seule une page dans une
   QScrollArea est suivie, `_pinned_page`).

Côté panneaux custom : un bouton « Configure / Edit layout » en tête de chaque panneau double le crayon
(`module_tab.py:62-67`) et n'existe pas sur les panneaux natifs ; supprimer un panneau en session ou lancer
Filter sur un panneau en session se fait sans un mot.

## Objectifs

- **Sortir réussit toujours.** Done, Escape, la fermeture et le masquage du dock, un changement de projet,
  la suppression du panneau édité et le déchargement du plugin mettent fin à la session, dock dégelé.
- **Rien n'échoue en silence.** Un refus ou un échec dit pourquoi, dans la barre de messages de QGIS ou sur
  le bouton concerné.
- **Une seule entrée visible par panneau, comme les natifs.** Le crayon, Ctrl+Shift+E et le menu de la puce
  ouvrent la session ; Done et Discard la ferment.

## Non-objectifs

- Les widgets des panneaux custom (bouton « Configure » sous la liste spatiale, options FILTERING, titres) :
  chantiers B + C.
- Les nouveaux widgets : chantier D.
- La hauteur du crayon : corrigée par #788 (`button_styler._sizes_itself`), à confirmer par Simon après
  redémarrage de QGIS.

## Anti-objectifs

- Perdre une modification faite pendant la session parce que l'écriture a échoué.
- Sortir en annulant (Discard) quand l'utilisateur a demandé de garder (Done, Escape, fermeture).

## Approches considérées

1. Corriger chaque chemin un par un : petit diff, mais les sorties restent dispersées et chaque nouvelle PR
   de panneaux peut en recréer une qui bloque.
2. **Retenue (choix de Simon) : une seule fin de session qui réussit toujours**, par laquelle passent toutes
   les sorties, et l'écriture séparée de la sortie.
3. Supprimer la notion de session (poignées toujours actives) : refonte, Discard perd son sens, risque de
   déplacements accidentels. Écartée.

## Conception

### Une seule fin de session

`end_session(reason)` remplace les fins dispersées. `finish()` (Done, Escape, crayon, fermeture/masquage du
dock, suppression du panneau) et la fin d'`abandon()` y aboutissent ; `before_project_change`,
`project_reloaded`, `modules_changed` et `teardown` aussi, avec leur raison.

- Le retour à l'état « hors session » (`editing`, `editing_host`, barre et inspecteur rangés, poignées
  retirées, `_thaw()`) est fait dans un `try/finally` : chaque étape d'interface est protégée
  (RuntimeError, widget détruit) et `_thaw()` est toujours exécuté.
- `end_session` ne renvoie jamais « échec » à un appelant qui sort : la session est finie quoi qu'il arrive.

### L'écriture séparée de la sortie (choix de Simon : sortir quand même, avec Réessayer)

- Si l'écriture de la disposition échoue au moment de sortir (`_save_error` et `_write()` en échec), la
  session se termine quand même. La disposition reste à l'écran et en mémoire (`_state`).
- Un message de la barre de messages de QGIS dit « La disposition des panneaux n'a pas pu être enregistrée
  dans ce projet. » avec un bouton **Réessayer** qui relance `_write()` ; le message se retire après une
  écriture réussie.
- Tant que `_save_error` reste posé, une nouvelle tentative est faite avant l'enregistrement du projet
  (`QgsProject.writeProject`), pour que la disposition affichée parte avec le fichier.

### Discard

- Pendant une opération (ou projet non inscriptible), le bouton Discard de la barre et l'entrée du menu de
  la puce sont grisés, avec l'infobulle qui dit pourquoi ; ils se réactivent à la fin de l'opération. Done
  reste toujours actif.
- Un Discard demandé malgré tout (raccourci, appel) dit pourquoi dans la barre de messages et laisse la
  session ouverte : c'est le seul refus qui garde la session, et il n'est jamais muet.
- Après une restauration dont l'écriture échoue, la session se termine (disposition de départ à l'écran) avec
  le même message Réessayer ; le double Discard actuel (`_discard_tried`) disparaît.

### Escape

- Escape termine la session depuis tout widget du dock et de ses panneaux détachés pendant une session,
  puces des rails et crayon compris, sauf quand un éditeur de texte ou une liste déroulante ouverte le
  consomme d'abord (comportement Qt habituel).
- Puisque la fin de session réussit toujours, Escape n'est plus consommé sans effet.

### Le crayon

- Hors session : il ouvre la session du panneau en usage (comportement actuel).
- En session : il reste enfoncé ; un clic ne termine plus la session mais fait clignoter brièvement la barre
  Done/Discard et y met le focus, pour montrer la sortie. Ctrl+Shift+E garde son rôle de bascule (entrer /
  Done) pour le clavier.
- Son infobulle n'est plus remplacée durablement par un message de refus : le refus passe par la barre de
  messages (déjà le cas) et l'infobulle reste « Modifier la disposition du panneau ».

### Dock fermé ou masqué

- Fermer ou masquer le dock (événements Close et Hide du dock) termine la session comme Done.

### Barre de session qui suit sa page

- La barre suit le changement de parent de sa page dans tous les cas (page dans une QScrollArea ou non) :
  EXPLORING détaché, rattaché, fusionné ou déplacé garde sa barre visible.

### Panneaux custom

- Le bouton « Configure / Edit layout » et son en-tête (`module_tab._edit_header`) sont retirés. Les entrées
  restent le crayon, Ctrl+Shift+E, le menu de la puce et « Configurer » du menu de la puce/de l'onglet.
- Supprimer le panneau édité (par un autre chemin que le menu de la puce, qui finit déjà la session) termine
  la session et le dit dans la barre de messages.
- Filter, Undo, Redo et Unfilter demandés sur un panneau en session disent pourquoi ils attendent (comme
  les opérations natives depuis #787), au lieu de ne rien faire.

## Vérification attendue

- Tests unitaires Qt (`tests/unit/ui/widgets/test_layout_session_qt.py` et voisins) pour chaque sortie :
  Done et Escape après une écriture en échec (session finie, message Réessayer, écriture au Réessayer et à
  l'enregistrement du projet), Discard grisé pendant une opération, exception dans la mise hors session
  (dock dégelé), Escape depuis une puce et depuis le crayon, crayon en session (pas de sortie), dock masqué.
- Bancs QGIS headless (`check_layout_session.py`, `check_layout_keyboard.py`, `check_layout_guards.py`) en
  LTR et latest, avec EXPLORING détaché pendant une session et dock masqué puis réaffiché.
- `publish_qgis.py --validate-only` sur l'archive ; nouvelles chaînes dans les 34 catalogues (skill
  i18n-pipeline).

## Laissé au constructeur

- Le nom exact de la fonction et sa signature ; la durée et la forme du clignotement de la barre.
- Le point d'accroche de la nouvelle tentative avant l'enregistrement du projet (`writeProject` ou
  `projectSaved` selon ce qui laisse écrire la propriété à temps).
