# Prompt : reprise de la création simplifiée des panneaux (après la PR 4, 22/12/2026)

Ce fichier est un prompt. Les cinq PR du découpage (0 à 4) sont faites : il ne reste que les mineurs reportés plus
bas et les décisions « à confirmer par Simon ». Pour reprendre l'un d'eux, ouvrir une session Claude Code dans le dépôt
et écrire : « Lis `docs/superpowers/plans/2026-12-22-creation-simplifiee-reprise-prompt.md` et traite <le point> ».

---

## Ta mission

Le lot 4 de l'audit des panneaux du 21/12 (axe A : créer un panneau en un clic) est fait : la page des duos (PR 3)
et « Autour » (PR 4) sont fusionnées. La conception est approuvée par Simon : tu ne la refais pas. Pour un mineur
repris : test qui échoue d'abord, code, banc QGIS (LTR et QGIS 4), archive validée, CHANGELOG, fusion sur le dépôt
privé sans redemander.

## À lire avant le code, dans cet ordre

1. `docs/superpowers/specs/2026-12-22-creation-simplifiee-panneaux-design.md` : le menu « + », ses entrées, « Autour »,
   les chaînes, le découpage (chaque PR faite y porte une ligne « Fait »).
2. `docs/superpowers/plans/2026-12-22-page-des-duos.md` : le plan de la PR 3, écrit après lecture du code.
3. Les notes de mémoire du projet : audit des panneaux du 21/12, dépôt privé, fusion au fur et à mesure, un worktree
   par lot, validation de l'archive, banc QGIS de la machine, profil QGIS 4.

## État au 22/12/2026 (`main` du dépôt privé)

Fait et fusionné :

- Conception (#136, #137).
- **PR 0** (#139) : en mode « Une », « Choisir » cherche dans une couche de plus de 20 000 entités, ou au compte
  inconnu, comme la liste d'une entité d'EXPLORING.
- **PR 1** (#141) : le menu des deux « + » (rangée et rail), `ui/controllers/create_menu.py` (`CreateMenu`),
  « Explorer “couche” », « Ajouter “Choisir” », titres uniques, état sans couche, `ModulesController.open_create` et
  `tell` (l'état « déjà là » tenu 4 s). Correctif d'affichage des segments « Une · Plusieurs · Expression » (#142) :
  la règle du QSS passe par la propriété `fm_segments`.
- **PR 2** (#144) : « Filtrer “couche” par ▸ champ » (widget selon le type du champ : période, plage, valeurs, sinon
  « Choisir ») et « Chiffres de “couche” » (panneau du bas, compte et graphique). Le profil de la seule couche active
  est lu au clic.
- **PR 3** (#149, la page des duos, voir « PR 3 » plus bas) : la page s'appelle « Add panels », son bouton dit combien de
  panneaux il crée (`ready_duos.panel_count`, « Add 6 panels », « Add the panel »), la ligne « N panels added · Undo »
  au-dessus du premier panneau reprend panneaux, relations et options de FILTERING écrits (`ReadyDuos.made` / `undo`,
  `ChoiceFollower.carried` / `carry`), « Build one by hand » est parti (« Empty panel… » du menu), `ModuleEditor` ne
  demande plus d'icône (un panneau neuf prend celle de son sujet). Bancs `check_ready_duos` (63 PASS) et
  `check_smart_duos` (49 PASS) verts en LTR et QGIS 4.4, rouges sur `main` (7 et 6 FAIL).
- **PR 4** (#152, « Autour », voir « PR 4 » plus bas) : un double-clic sur l'onglet d'un panneau perso (rangée, rails,
  rail d'un panneau QGIS) ouvre « Rename… » sous le pointeur ; « Icon ▸ » au clic droit d'un panneau perso hors de
  sa session (`ModulesController.fill_icon`, la grille de la barre partagée) ; « Duplicate panel » propose
  « X (copy) » (`creation.copy_title`). Banc `check_around_tabs` vert en LTR et QGIS 4.4 (23 PASS), rouge sur `main`
  (6 FAIL). `check_panel_workflow`, arrêté sur `main` depuis la PR 1 (« + » ouvre un menu) et faux depuis la PR 3
  (plus d'icône au dialogue), remis d'aplomb : 97 PASS en LTR ; en QGIS 4.4, 96 PASS et 1 FAIL, « the bar holds its
  buttons in its width » (barre de 282 px, taille minimale 300 px), qui échoue aussi sur `main` en QGIS 4.4.
- Le profil QGIS 4 de Simon a `main` jusqu'à #142 (sauvegarde `fm_backups/filter_mate_20261222-174844`, ligne dans
  `CURRENT.txt`). Ni la PR 3 ni la PR 4 n'y sont : à copier seulement sur demande de Simon.

## PR 3 — la page des duos (faite)

Plan : `2026-12-22-page-des-duos.md`, quatre tâches. Ce que la lecture du code a appris :

- Page : `ui/widgets/ready_duos_page.py`. Titre « Add duos » (`_label` vers la ligne 152). Bouton `self.add`
  (`pushButton_ready_duos_add`, texte « Add »). « Something else? » puis `self.hand` (`pushButton_ready_duos_hand`,
  signal `by_hand`) et `self.agent`. `_can_add` active le bouton.
- Contrôleur : `ui/controllers/ready_duos.py`. `_add(rank, confirmed)` appelle `create(duos, found, form)`, qui écrit
  les relations (`adapter.add_links`), sauve les panneaux (`adapter.panels` puis `panels.save`), règle FILTERING
  pour la forme « Above FILTERING » (`_ready_filtering` : `set_layer_options` puis `follower.set_otherwise`), puis
  ouvre le premier. `create` sert aussi la carte de l'agent (`ui/controllers/agent_panels.py`) : garder sa
  signature et son retour (les `uppers`).
- Annuler : sur le modèle de `ui/controllers/link_undo.py`, avec `ui/widgets/undo_line.offer_undo(host, text, undo)`.
  `undo` renvoie "" quand c'est repris, un `Later` pour « pas maintenant » (filtrage, session d'édition), un texte
  pour un refus. Supprimer les panneaux : `panels.save(model.without_module(...))` pour chacun (c'est ce que fait
  `ModulesController.delete` pour un panneau qui ne filtre pas). Relations : `adapter.drop_links`, seulement celles
  que `adapter.still_added(link, [id])` dit intactes. L'id d'une relation écrite est
  `filtermate_{parent}_{child}_{child_field}`. FILTERING : les options d'une couche sont dans
  `dock.PROJECT_LAYERS[layer_id]["filtering"]`. Les remettre par `set_layer_options` avec les valeurs d'avant,
  seulement pour les clés encore égales à ce que l'ajout a écrit. `ChoiceFollower._carried` (ce que FILTERING a
  repris d'un autre panneau) est vidé par `set_otherwise` : le garder avant, le remettre à l'Annuler.
- Le nombre du bouton se calcule sans lire les couches. Un duo qui ne se fait pas (`whole` faux dans
  `adapter.panels`) rend le nombre annoncé trop grand : la ligne d'après dit le vrai nombre.
- « Empty panel… » : `ui/dialogs/module_editor.py` (`ModuleEditor`). La grille d'icônes (`self.icon`, rangée
  « Icon ») est lue par plusieurs tests de `test_panel_workflow_qt.py` : la garder comme enfant caché, retirer
  seulement sa rangée. `ModulesController.create` ne choisit pas d'icône : un panneau neuf prend celle de son sujet
  (`core/modules/icon_choice.panel_icon`), comme les panneaux des duos et de l'agent.
- Le banc `tests/qgis_headless/check_ready_duos.py` passe par le menu depuis la PR 1. Son étape « Build one by
  hand » (vers la ligne 464, capture `15_by_hand.png`) clique `page.hand` : la faire passer par l'entrée
  `action_create_empty` du menu (`modules.create_menu._menu`).
- « Add panels » existe déjà dans le contexte `Modules` des catalogues : reprendre ses traductions pour le contexte
  de la page.

Décisions prises, à porter au ledger de la PR (`Ruling:`) :

- L'entrée du menu reste « Panels proposed for the project… » ; seul le titre de la page devient « Add panels ».
- Le bouton de l'agent reste sur la page (« Inchangé » dans la conception). « Something else? » se cache avec lui.
- Pour un seul panneau : « Add the panel » et « Panel added », plutôt que « Add 1 panels ».
- Annuler refuse dès qu'un panneau fait n'est plus tel que sauvé (un choix fait dedans compte comme un changement).
  Une option de FILTERING changée depuis par l'utilisateur reste la sienne.

## PR 4 — Autour (faite)

Plan : `2026-12-22-autour.md` (ce que la lecture du code a appris, les décisions). En bref :

- `SectionRail.on_rename` : le filtre des puces prend `MouseButtonDblClick` (et `mouseDoubleClickEvent` du rail, le
  second appui tombé à côté des puces) et renomme la puce du premier appui (`_pressed` : clé, ouverte ou non, quand).
  Une puce ouverte que le premier clic a repliée est rouverte (`chosen` émis de nouveau). Câblé par `dock_chrome`
  (deux rails), `DuoView` (deux rangées) et `SectionPanels._new_panel` (rail d'un panneau QGIS), vers
  `ModulesController.rename_from_tab`.
- `ModulesController.fill_icon(menu, module_id, root)` : la grille de « Icon » sortie du menu de la barre
  (`LayoutEditor`), servie aussi par `SectionPanels.build_menu` après « Role ▸ » et « Placement ▸ »
  (`action_panel_icon`), hors de la session du panneau.
- `creation.copy_title` : « {} (copy) » traduit, le titre raccourci, le nombre après « (copy) » ; une traduction sans
  sa place, avec d'autres accolades ou trop longue retombe sur l'anglais.

Décisions prises seul (`Ruling:`, à confirmer par Simon) :

- Le double-clic ouvre le petit formulaire de « Rename… » sous le pointeur, pas une édition dans l'onglet ; sur un
  onglet de duo, il renomme le panneau que l'onglet nomme (celui du haut) ; sur EXPLORING, FILTERING, AGENT… il reste
  deux clics.
- Il renomme l'onglet du premier appui, même si le second tombe ailleurs (le premier clic déplace les onglets), et
  rouvre un onglet que le premier clic a replié.
- « Icon ▸ » après « Role ▸ » et « Placement ▸ », hors de la session du panneau seulement ; pas de « Rename… » ajouté au
  clic droit hors session (la conception disait « en plus de Renommer… » : au clavier, renommer demande une session).
- « X (copy) » puis « X (copy) 2 » : le titre raccourci pour « (copy) » et le nombre, jamais « (copy) ».

## Restes connus (mineurs reportés par les revues)

PR 1 :

- une couche clée par `$id` seule n'a pas de clé ;
- `key_of` lit jusqu'à 20 000 entités dans le fil principal ;
- les types bpchar, citext et name manquent à `TEXTS` (`QgsField.isString` serait mieux) ;
- « Ajouter “Choisir” » est offert sur un panneau plein ;
- un titre vide n'est pas traduit ;
- un « & » dans un nom est lu comme raccourci ;
- un QMenu est gardé par clic ;
- « premier panneau » suit l'ordre de stockage ;
- `_same` compare des enveloppes Python.

PR 3 (revue Opus du 22/12, corrigés : un pli ou un tri d'un panneau fait ne bloque plus Annuler, seules les options
qu'une offre écrit reviennent, une option apportée par l'ajout sort aussi des variables enregistrées, Annuler attend
pendant le chargement d'un projet) :

- `still_added` ne compare que couches et paires de champs : une relation renommée ou dont la force a changé par
  l'utilisateur est retirée quand même ; un panneau fait après l'ajout et qui s'appuie sur la relation ne l'empêche
  pas ;
- l'état de `ChoiceFollower` (`_above`, `_host`, `_given_host`) n'est pas remis par Annuler (comme pour `delete`) : un
  panneau créé ensuite sous le même id peut être pris pour « le panneau d'avant » ;
- Annuler retire les panneaux avant de remettre FILTERING : un `look()` du suiveur entre les deux pourrait lire les
  options de l'ajout (non vérifié qu'il en ait l'occasion) ;
- la remise de FILTERING sur la couche courante recharge EXPLORING (`_show`), comme l'ajout ;
- une clé absente avant l'ajout, retirée sans autre option à remettre, n'est pas montrée de nouveau dans FILTERING
  pour la couche courante (cas rare : les options par défaut ont toutes les clés) ;
- un panneau vide ne prend l'icône de son sujet que d'après son titre, jamais recalculée quand ses widgets viennent ;
- le nombre du bouton ignore `MAX_MODULES` / `MAX_ROWS` : près de la limite, « Add 6 panels » puis un refus ;
- une page sans offre et sans AGENT n'offre plus que sa croix (« Empty panel… » est dans le menu de « + ») ;
- trou du banc : Annuler d'une relation écrite (offre devinée cochée) n'est vérifié qu'en test unitaire.

PR 2 :

- un panneau de chiffres à moitié fait reste en compte seul ;
- un nom de couche long perd « · figures » ;
- « Filtrer par » le champ de la liste d'exploration dit « déjà là » ;
- un texte surtout NULL donne « Choisir » ;
- le sous-menu liste tous les champs (blobs, JSON, champs virtuels) ;
- une couche sans champ donne un sous-menu vide ;
- un « & » dans les nouvelles entrées ;
- un champ cliqué agit sur la couche courante à ce moment-là ;
- « Explorer » d'abord, puis un widget refusé, laisse le panneau d'exploration ;
- trous du banc : le chemin « Explorer d'abord », « Autres champs… », une date, une grosse couche.

PR 4 (revue Opus du 22/12, corrigés : un onglet ouvert double-cliqué n'est plus replié, l'onglet renommé est celui du
premier appui, le rail d'un panneau QGIS renomme aussi, « (copy) » n'est plus coupé par le nombre, une traduction aux
accolades en trop ne casse plus le dialogue, le titre proposé est retenu tel que le champ le tient) :

- un titre avec des emoji, à 24 caractères, est coupé par le champ (qui compte en UTF-16) : « (copy) » peut perdre sa
  fin à l'affichage ;
- `copy_title` et `unique_title` comparent sans NFC ni resserrement des espaces, `twins` avec : un titre proposé libre
  peut être le jumeau d'un autre (« Merge them? » juste après) ;
- « Icon ▸ » n'est jamais grisé (projet non inscriptible, filtrage en cours) : l'erreur est dite dans la ligne d'état
  du panneau ; hors session, un changement d'icône ou un renommage n'a pas d'Annuler ;
- chaque clic droit d'un panneau perso bâtit la grille de 80 icônes (deux pour un onglet de duo) ; la remplir sur
  `aboutToShow` demanderait de revoir les bancs qui la lisent sans l'ouvrir ;
- un second appui tombé sur un autre bouton de la rangée (« + », fenêtre, flèches) reste un clic sur ce bouton ;
- trous du banc : les événements sont envoyés à la puce (`sendEvent`), sans le choix du widget sous le pointeur par
  Qt ; les moitiés séparées et le rail du bas ne sont vérifiés qu'en tests unitaires (`test_panels_apart_qt.py`, vrai
  `DockSections`).

Échecs déjà présents sur `main`, à ne pas attribuer à une PR :

- dans `tests/unit/ui` (18) :
  - `test_agent_panel_shortcuts` ×10 ;
  - le graphique de `test_check_field_qt` ;
  - `test_module_tab_qt::test_empty_original_action_bar_can_be_rebuilt_after_lending_all_its_buttons` ;
  - des tests qui dépendent de l'ordre : `test_choice_follower_qt` ×2, `test_duo_edit_qt` ×2,
    `test_panel_inline_edit_qt` ×2 ;
- `tests/unit/core/tasks` ×9.

Un passage de tout `tests/unit/ui` d'un coup sous PyQt5 s'est arrêté net le 22/12 (« Fatal Python error: Aborted »
dans le démontage de la fixture `real_qt`, vers 52 %) ; en deux morceaux (`tests/unit/ui/widgets`, puis le reste) il
va au bout. Non rejoué sur `main`.

## Règles de travail

- Dépôt privé `imagodata/filter_mate-private` (remote `private`, `gh ... -R imagodata/filter_mate-private`) ; rien sur
  `origin` sans le go de Simon. Pas de force-push.
- Une branche par PR depuis `private/main`, dans son propre worktree (d'autres sessions partagent le checkout
  principal). Fusionner `private/main` dans la branche avant de pousser : les conflits attendus sont le CHANGELOG
  (garder les deux entrées) et les `.qm`. Pour ceux-ci, `git checkout --theirs -- i18n/*.qm`, recompiler, puis
  `git add i18n/`.
- Chaînes : skill i18n-pipeline (34 catalogues). Un module qui traduit doit être listé dans `i18n/FilterMate.pro`
  (`test_i18n_pro_sources`). Les guillemets français prennent U+00A0 (`test_i18n_fr_guillemets`).
- Archive : `bash scripts/prepare_plugin_zip.sh` puis
  `python3 scripts/publish_qgis.py $(ls -t dist/filter_mate_v*.zip | head -1) --validate-only`, avant chaque fusion.
  Fusionner dans une commande à part (`gh pr merge N -R imagodata/filter_mate-private --merge`).
- Bancs : Docker (`qgis/qgis:ltr` et `qgis/qgis:latest`), un seul QGIS à la fois sur la machine. Prévenir la session
  « Reprise des travaux en cours » avant et après un banc, attendre son message de fin quand elle en lance un.
  Commande d'un banc à harnais de mise en page (`check_create_menu.py`, `check_ready_duos.py`), depuis le worktree :

  ```bash
  docker run --rm --init -m 3g --network none -e QTWEBENGINE_DISABLE_SANDBOX=1 -v "$PWD:/src:ro" -v "$OUT:/out" \
    qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate /tmp/work && cp -r /src/. /tmp/s/filter_mate && \
    FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s timeout 400 dbus-run-session -- xvfb-run -a \
    -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins --lang en --profiles-path \
    /tmp/work/profiles --profile bench --code /tmp/s/filter_mate/tests/qgis_headless/check_ready_duos.py \
    > /out/qgis.log 2>&1; cp -r /tmp/work/checks.log /tmp/work/results.json /tmp/work/shots /out/; chmod -R a+rwX /out"
  grep -c ^PASS "$OUT/checks.log"; grep -v ^PASS "$OUT/checks.log"
  ```

- Revue de toute la branche par un sous-agent Opus avant la fusion. Corriger les points graves et importants, chacun
  avec un test qui échoue d'abord. Reporter les mineurs ici.
- Profil QGIS 4 de Simon : jamais fermer son QGIS soi-même ; lire `CURRENT.txt` d'abord ; copier fichier par
  fichier, avec une sauvegarde dans `python/fm_backups`.

## Compte rendu attendu en fin de PR

Numéro de la PR fusionnée, ce qui a changé pour l'utilisateur, ce qui a été vérifié (tests, bancs LTR et QGIS 4,
archive), les décisions prises seul (`Ruling:`), les mineurs reportés. Mettre à jour la section « État » de ce
fichier, la ligne « Fait » du découpage dans la conception, et la note de mémoire de l'audit des panneaux.
