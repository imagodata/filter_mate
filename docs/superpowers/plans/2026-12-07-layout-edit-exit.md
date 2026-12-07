# Sortie fiable du mode édition — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Une session d'édition des panneaux se termine toujours, dock dégelé, et aucun refus ni échec n'est muet.

**Architecture:** Toutes les sorties de `LayoutEditor` (`ui/controllers/layout_editor.py`) passent par une seule
fin de session protégée (`_end_session`). L'écriture de la disposition est séparée de la sortie : un échec
d'écriture laisse sortir et pose un message avec **Retry**, retenté avant l'enregistrement du projet. Le crayon
n'est plus une sortie ; Escape, Close et Hide du dock en sont.

**Tech Stack:** Python 3.8+ (archive), PyQGIS, Qt5/Qt6 via `qgis.PyQt`, pytest (Qt réel, `tests/unit/ui/widgets`),
bancs headless `tests/qgis_headless` (skill qgis-headless-bench).

**Spec:** `docs/superpowers/specs/2026-12-07-layout-edit-exit-design.md`

## Global Constraints

- Les chaînes visibles passent par `tr()` du module (contexte `LayoutEditor`) ou `_tr()` (contexte `Modules`) ; toute
  nouvelle chaîne est ajoutée aux 34 catalogues (skill i18n-pipeline) dans la tâche 7.
- Message d'échec d'écriture : réutiliser la chaîne existante « The panel layout could not be saved in this
  project. » ; bouton : « Retry ».
- Refus pendant une opération : réutiliser « Wait for the current operation to finish, or open a supported project. »
- Compatibilité QGIS 3.22 → 4.x, Qt5 et Qt6 (enums qualifiés `Qt.Key.Key_Escape`, `QEvent.Type.Hide`) ; skill
  pyqgis-qt-pitfalls.
- `flake8` strict de l'archive : `python3 scripts/publish_qgis.py <zip> --validate-only` doit valider.
- Aucune modification ne doit annuler ce que l'utilisateur a fait quand il a demandé de garder (Done, Escape,
  fermeture, masquage).

## Review Focus

1. Une écriture qui échoue puis réussit au **Retry** : le message disparaît, `_save_error` est vide, une sortie
   suivante ne remontre pas le message (tâche 2).
2. Une session finie pendant que la question de Discard est ouverte (fermeture du dock, changement de projet) :
   aucune restauration après coup (les tests existants `test_a_session_ended_while_discard_was_asked…` et
   `test_a_project_that_left_while_discard_was_asked…` doivent rester verts, tâche 3).
3. Escape dans un éditeur de texte ou une liste déroulante ouverte du panneau : il ferme la liste ou annule la
   saisie, sans terminer la session (tâche 4).
4. Dock masqué puis réaffiché : plus aucune session ouverte, boutons dégelés, Filter actif selon ses règles
   (tâche 4).
5. Panneau custom supprimé par l'agent pendant la session : session finie, message dit, aucune exception (tâche 6).

---

### Task 1: Une fin de session qui réussit toujours

**Files:**
- Modify: `ui/controllers/layout_editor.py` (`_set_editing` 1261-1290, `_park_edit_ui` 1125-1134, `finish` 1427-1434,
  `modules_changed` 604-610, `project_reloaded` 702-720)
- Test: `tests/unit/ui/widgets/test_layout_session_qt.py`

**Interfaces:**
- Produces: `LayoutEditor._end_session(self, reason: str) -> None` — met fin à la session quoi qu'il arrive ;
  `reason` ∈ `"done"`, `"discard"`, `"escape"`, `"dock"`, `"project"`, `"panel_removed"`, `"teardown"` (journalisé en
  debug, lu par la tâche 6 pour le message `"panel_removed"`). Ne lève jamais.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_widget_of_the_session_deleted_does_not_keep_the_dock_frozen(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    assert editor._frozen  # the actions of the dock are held during the session
    monkeypatch.setattr(editor.exploring_button, "setVisible", Mock(side_effect=RuntimeError("deleted")))
    editor._end_session("done")
    assert not editor.editing and editor.editing_host is None
    assert not editor._frozen  # _thaw ran


def test_end_session_never_raises(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    monkeypatch.setattr(editor, "_park_edit_ui", Mock(side_effect=RuntimeError("deleted")))
    editor._end_session("dock")
    assert not editor.editing and not editor.toolbar.isVisible()
```

- [ ] **Step 2: Run them to verify they fail**

Run: `python3 -m pytest tests/unit/ui/widgets/test_layout_session_qt.py -k "deleted_does_not_keep or never_raises" -q`
Expected: FAIL (`AttributeError: ... '_end_session'`)

- [ ] **Step 3: Implement `_end_session(self, reason: str) -> None`**

Sets `editing = False` and `editing_host = None` first, then runs each step of today's `_set_editing(False)` branch
(`_edited_hosts.clear()`, flags, `_park_edit_ui`, `_exploring_drag.clear_handles`, `toggle.setChecked(False)`, tooltip,
`exploring_button`/`panel_button`/`toolbar`/`inspector` hidden, `_tool_dialog.close`, `_place_edit_ui`,
`_refresh_handles`) each in its own `try/except (RuntimeError, AttributeError)` with `logger.warning`, and `_thaw()`
in a `finally`. `_set_editing(False)` delegates to `_end_session("done")`; `_set_editing(True)` is unchanged.
`modules_changed` (host gone) calls `_end_session("panel_removed")`; `project_reloaded` calls
`_end_session("project")`. `before_project_change` and `teardown` keep their own sequence (they already thaw
and must not show any message), unchanged.

- [ ] **Step 4: Run the whole session file**

Run: `python3 -m pytest tests/unit/ui/widgets/test_layout_session_qt.py tests/unit/ui/widgets/test_module_tab_qt.py -q`
Expected: PASS

- [ ] **Step 5: Commit** — `fix(ui): a session of panel editing always ends, the dock thawed`

### Task 2: Sortir malgré un échec d'écriture, avec Retry

**Files:**
- Modify: `infrastructure/feedback/__init__.py` (nouvelle fonction), `ui/controllers/layout_editor.py` (`finish`,
  `_write` 552-563, `__init__` pour la connexion au projet, `teardown` pour la déconnexion)
- Test: `tests/unit/ui/widgets/test_layout_session_qt.py`, `tests/unit/infrastructure/test_feedback_action.py` (créer)

**Interfaces:**
- Consumes: `_end_session` (tâche 1).
- Produces:
  - `infrastructure.feedback.show_warning_with_action(message: str, action_text: str, callback: Callable[[], None],
    title: str = "FilterMate") -> Optional[object]` — pousse dans `iface.messageBar()` un item
    `createMessage(title, message)` avec un `QPushButton(action_text)` qui appelle `callback` ; renvoie l'item (ou
    None sans iface). Même modèle que `infrastructure/feedback_forms.py:96-108`.
  - `LayoutEditor.retry_save(self) -> bool` — relance `_write()` ; en cas de succès retire l'item (`messageBar().popWidget(item)`
    protégé par `try/except RuntimeError`) et renvoie True.
  - `LayoutEditor._save_message` : l'item affiché, ou None.

- [ ] **Step 1: Write the failing tests**

```python
def test_done_ends_the_session_when_the_layout_cannot_be_saved(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    shown = []
    monkeypatch.setattr(feedback, "show_warning_with_action",
                        lambda words, action, callback, *_: shown.append((words, action, callback)) or object())
    assert editor.begin_panel("filtering")
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    names = move_first_row_down(editor)
    assert editor.finish() is True and not editor.editing
    assert editor.positions()["filtering"][1] == names[0]  # what was done stays on screen
    assert len(shown) == 1 and shown[0][1] == "Retry"


def test_retry_writes_the_layout_and_clears_the_error(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    shown = []
    monkeypatch.setattr(feedback, "show_warning_with_action",
                        lambda words, action, callback, *_: shown.append(callback) or object())
    assert editor.begin_panel("filtering")
    write = project.writeEntry
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    move_first_row_down(editor)
    editor.finish()
    monkeypatch.setattr(project, "writeEntry", write)
    shown[0]()
    assert not editor._save_error and editor._save_message is None


def test_the_layout_is_written_again_before_the_project_is_saved(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    monkeypatch.setattr(importlib.import_module(PKG + ".infrastructure.feedback"), "show_warning_with_action",
                        lambda *_: object())
    assert editor.begin_panel("filtering")
    write = project.writeEntry
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    move_first_row_down(editor)
    editor.finish()
    monkeypatch.setattr(project, "writeEntry", write)
    editor._before_project_write()
    assert not editor._save_error
```

Plus, in `test_feedback_action.py`: with a fake iface whose `messageBar()` records `pushWidget`, the item holds one
`QPushButton` with the action text, and clicking it calls the callback once.

- [ ] **Step 2: Run them to verify they fail**

Run: `python3 -m pytest tests/unit/ui/widgets/test_layout_session_qt.py -k "cannot_be_saved or retry or before_the_project" tests/unit/infrastructure/test_feedback_action.py -q`
Expected: FAIL

- [ ] **Step 3: Implement**

- `show_warning_with_action` in `infrastructure/feedback/__init__.py` (level `Qgis.MessageLevel.Warning`, no timeout).
- `finish()`: `_stop_drag()`; if `_save_error` and `_write()` fails → `_say_not_saved()`; then always
  `_end_session("done")` and return True.
- `_say_not_saved(self) -> None`: shows the message once (does nothing when `_save_message` is still shown).
- `_before_project_write(self) -> None`: connected to `self.project.writeProject` in `__init__`, disconnected in
  `teardown`; calls `retry_save()` when `_save_error`. The builder checks in the headless bench (task 7) that the
  entry written there reaches the saved `.qgz`; if not, connect it to `projectSaved` and write again plus
  `project.setDirty(False)` — decide from the bench and say which in the commit.
- `_write()` success clears `_save_message` through `retry_save`'s pop logic (one helper `_drop_save_message()`).

- [ ] **Step 4: Run tests** — same command, expected PASS; then the full session and module tab files.

- [ ] **Step 5: Commit** — `fix(ui): leaving a session never waits for the save; Retry writes the layout again`

### Task 3: Discard grisé pendant une opération, et un seul Discard

**Files:**
- Modify: `ui/controllers/layout_editor.py` (`abandon` 1506-1539, `_buttons`, création du toolbar 343-349, `_set_editing(True)`)
- Modify: `ui/layout/section_panels.py:2415-2421` (entrée Discard du menu de la puce)
- Test: `tests/unit/ui/widgets/test_layout_session_qt.py` (réécrire `test_a_second_discard_leaves_a_session_whose_layout_cannot_be_saved`
  et `test_a_second_discard_leaves_even_when_nothing_could_be_put_back`)

**Interfaces:**
- Consumes: `_end_session`, `_say_not_saved` (tâches 1-2).
- Produces: `LayoutEditor._busy_timer` (QTimer 500 ms, actif pendant une session seulement) ;
  `LayoutEditor.can_discard(self) -> bool` (= `not self._busy() and layout_store.writable(self.project)`), lu par le
  menu de la puce pour griser son entrée.

- [ ] **Step 1: Write the failing tests**

```python
def test_discard_is_greyed_while_an_operation_runs_and_done_is_not(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    ctrl._feedback = types.SimpleNamespace(cancel=Mock())
    try:
        editor._busy_timer.timeout.emit()
        assert not editor.abandon_button.isEnabled() and editor.finish_button.isEnabled()
        assert editor.abandon_button.toolTip() == "Wait for the current operation to finish, or open a supported project."
    finally:
        ctrl._feedback = None
    editor._busy_timer.timeout.emit()
    assert editor.abandon_button.isEnabled()


def test_a_discard_asked_while_busy_says_why_and_keeps_the_session(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = said_warnings(monkeypatch)
    assert editor.begin_panel("filtering")
    move_first_row_down(editor)
    ctrl._feedback = types.SimpleNamespace(cancel=Mock())
    try:
        assert editor.abandon() is False and editor.editing and len(said) == 1
    finally:
        ctrl._feedback = None


def test_one_discard_ends_a_session_whose_layout_cannot_be_saved(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = []
    monkeypatch.setattr(importlib.import_module(PKG + ".infrastructure.feedback"), "show_warning_with_action",
                        lambda *args: shown.append(args) or object())
    assert editor.begin_panel("filtering")
    names = move_first_row_down(editor)
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    assert editor.abandon() is True and not editor.editing
    assert editor.positions()["filtering"] == names  # the start of the session is back on screen
    assert len(shown) == 1
```

The second existing test becomes: one `abandon()` returns True, session ended, the Retry message shown once.

- [ ] **Step 2: Run to verify they fail** — `python3 -m pytest tests/unit/ui/widgets/test_layout_session_qt.py -k discard -q`

- [ ] **Step 3: Implement**

`abandon()`: when `changed()` and not `can_discard()` → `show_warning(<refusal words>)`, return False (only refusal
that keeps the session). Otherwise confirm (if asked), `_restore_snapshot(baseline)`; on `_save_error` or
`_restore_failed` → `_say_not_saved()`; then `_end_session("discard")`, return True. Remove `_discard_tried` and the
"second Discard" branch. `_busy_timer` started in `_set_editing(True)`, stopped in `_end_session`; its slot sets
`abandon_button` enabled and tooltip (`""` when enabled). The chip menu entry Discard is `setEnabled(editor.can_discard())`.

- [ ] **Step 4: Run** — the session file and `tests/unit/ui/layout/test_section_panels.py`, expected PASS.

- [ ] **Step 5: Commit** — `fix(ui): Discard is greyed during an operation, and one Discard always ends the session`

### Task 4: Escape partout, dock fermé ou masqué, crayon qui montre la sortie

**Files:**
- Modify: `ui/controllers/layout_editor.py` (`eventFilter` 1957-1976, `_row_key` 2060-2085, `_build_ui` 298-316,
  `toggle_editing` 860-866, `_may_edit` 892-905), `filter_mate_dockwidget.py:8256-8259` (raccourci)
- Test: `tests/unit/ui/widgets/test_layout_session_qt.py`

**Interfaces:**
- Consumes: `_end_session`, `finish` (tâches 1-2).
- Produces: `LayoutEditor.pencil_clicked(self) -> None` (connecté à `toggle.clicked`) ; `toggle_editing()` reste
  la bascule du raccourci ; `LayoutEditor.show_exit(self) -> None` (clignotement de la barre + focus sur Done).

- [ ] **Step 1: Write the failing tests**

```python
def test_escape_on_a_chip_of_a_rail_ends_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    chip = dock._fm_sections.top_rail.findChildren(QtWidgets.QAbstractButton)[0]
    QTest.keyClick(chip, QtCore.Qt.Key.Key_Escape)
    assert not editor.editing


def test_escape_on_the_pencil_ends_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    QTest.keyClick(editor.toggle, QtCore.Qt.Key.Key_Escape)
    assert not editor.editing


def test_escape_in_an_open_combo_box_closes_it_and_keeps_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("exporting")
    combo = dock.EXPORTING.findChild(QtWidgets.QComboBox)
    combo.showPopup()
    QTest.keyClick(combo.view(), QtCore.Qt.Key.Key_Escape)
    assert editor.is_editing("exporting")


def test_hiding_the_dock_ends_the_session_as_done(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    names = move_first_row_down(editor)
    QtWidgets.QApplication.sendEvent(dock, QtGui.QHideEvent())
    assert not editor.editing and editor.positions()["filtering"][1] == names[0]


def test_the_pencil_in_a_session_shows_the_way_out_and_does_not_leave(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    editor.toggle.click()
    assert editor.editing and editor.toggle.isChecked()
    assert QtWidgets.QApplication.focusWidget() in (editor.finish_button, None)  # None without an active window


def test_the_shortcut_still_ends_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    editor.toggle_editing()
    assert not editor.editing


def test_a_refused_entry_leaves_the_tooltip_of_the_pencil_alone(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl._feedback = types.SimpleNamespace(cancel=Mock())
    try:
        editor.toggle.click()
    finally:
        ctrl._feedback = None
    assert editor.toggle.toolTip() == "Edit panel layout"
```

(If `exporting` has no combo box in the fixture, the builder adds one `QComboBox` with two items to the fixture page.)

- [ ] **Step 2: Run to verify they fail** — `python3 -m pytest tests/unit/ui/widgets/test_layout_session_qt.py -k "escape or hiding or pencil or shortcut or tooltip" -q`

- [ ] **Step 3: Implement**

- `eventFilter`: on `watched is self.dock`, `QEvent.Type.Close` and `QEvent.Type.Hide` → `_end_session("dock")`
  (via `finish()`); `KeyPress` Escape reaching the dock while editing → `finish()`, return True. Keep the page
  filters as they are; install the filter on the rails (`dock._fm_sections.top_rail`, `.bottom_rail`), the toggle
  and each detached panel of `dock._fm_panels` when a session begins, removed at its end (`_watched`). A key event
  accepted by a child (open popup, line edit) never reaches the dock: that is what keeps Escape for them.
- `_row_key` and the page branch: `finish()` now always returns True, nothing else to change but the comment.
- `toggle.clicked` → `pencil_clicked`: editing → `toggle.setChecked(True)` and `show_exit()`; else
  `begin_panel(panel_to_edit())`. `show_exit()`: `finish_button.setFocus()` and the bar's `fm_flash` property set
  for 600 ms (QTimer.singleShot) with a stylesheet rule on `#widget_layout_edit_bar[fm_flash="true"]` using the
  accent colour already used by the bar.
- `_may_edit()`: stop writing the refusal into the pencil tooltip (lines 900-902); the message bar keeps it.

- [ ] **Step 4: Run** — the session file, `test_module_tab_qt.py`, expected PASS.

- [ ] **Step 5: Commit** — `fix(ui): Escape ends a session from anywhere, hiding the dock ends it, the pencil shows the way out`

### Task 5: La barre suit sa page, épinglée ou non

**Files:**
- Modify: `ui/controllers/layout_editor.py` (`_place_edit_ui` 1220-1259, `eventFilter` branche `ParentChange`)
- Test: `tests/unit/ui/widgets/test_layout_session_qt.py`; banc `tests/qgis_headless/check_layout_session.py`

**Interfaces:**
- Produces: `LayoutEditor._session_page` — la page de la session, épinglée ou non (remplace l'usage de
  `_pinned_page` comme déclencheur de suivi ; `_pinned_page` reste pour l'épinglage).

- [ ] **Step 1: Write the failing test**

```python
def test_the_bar_follows_exploring_moved_to_another_parent(exploring_editor):
    editor, ctrl, state, project, dock, entries = exploring_editor
    assert editor.begin_panel("exploring")
    page = dock._fm_sections._pages["exploring"]
    other = QtWidgets.QWidget()
    QtWidgets.QVBoxLayout(other).addWidget(page)
    editor._follow_timer.timeout.emit()
    assert editor.toolbar.parentWidget() is page or page.isAncestorOf(editor.toolbar)
```

(the fixture tuple of `exploring_editor` is the same as `layout_editor`; adjust the unpacking to what it returns.)

- [ ] **Step 2: Run to verify it fails**
- [ ] **Step 3: Implement** — `_place_edit_ui` sets `_session_page = page` in both branches and watches it;
  `eventFilter` handles `ParentChange` for `_session_page` (unpin when pinned, then `_follow_timer.start()`).
- [ ] **Step 4: Run** — session file PASS; add to `check_layout_session.py` a case that detaches EXPLORING during
  a session and checks the bar is visible in its QGIS panel, then Done ends it.
- [ ] **Step 5: Commit** — `fix(ui): the bar of the session follows its page out of the dock, EXPLORING included`

### Task 6: Panneaux custom — plus de bouton d'en-tête, et rien de muet

**Files:**
- Modify: `ui/widgets/module_tab.py` (retirer `_edit_header`, `configure`, `_configure_toggled`, `_edit_requested`,
  et leurs usages 62-67, 184-200, 221-224, 298, 398), `ui/controllers/modules_controller.py` (commande `configure`
  670-677, `run` 543-545, `_remove` 195+)
- Modify tests: `tests/unit/ui/widgets/test_module_tab_qt.py` (299, 311, 834-838, 1464, 1542),
  `tests/qgis_headless/run_gui_smoke.py:9468`
- Test: `tests/unit/ui/widgets/test_module_tab_qt.py`

**Interfaces:**
- Consumes: `_end_session(reason="panel_removed")` (tâche 1).
- Produces: `ModuleTab.tools_visible(self, editing: bool) -> None` remplace la lecture de `configure.isChecked()`
  pour montrer les outils de rangée (l'éditeur l'appelle depuis `_style_rows`/`_configure`).

- [ ] **Step 1: Write the failing tests**

```python
def test_a_custom_panel_has_no_edit_button_of_its_own(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    tab = ctrl.tab("m1")
    assert tab.findChild(QtWidgets.QPushButton, "pushButton_module_configure") is None


def test_filter_asked_on_a_panel_being_edited_says_why(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = said_warnings(monkeypatch)
    assert editor.begin_panel("module_m1")
    assert ctrl.run("m1", "filter") is None and len(said) == 1


def test_removing_the_edited_panel_ends_the_session_and_says_so(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = said_warnings(monkeypatch)
    assert editor.begin_panel("module_m1")
    ctrl.save([module for module in ctrl.modules() if module["id"] != "m1"])
    assert not editor.editing and len(said) == 1
```

(`said_warnings` and `move_first_row_down` are imported from `test_layout_session_qt.py` or the tests go there.)

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement** — remove the header button; the « configure » command of the chip menu calls
  `editor.begin_panel(tab.host_id())` and, on False, leaves the section closed. `run()` on a panel being edited
  calls `show_warning(_tr("This panel is being edited: click Done first."))` and returns None. `_end_session`
  with `"panel_removed"` calls `show_warning(tr("The panel being edited was removed: its editing has ended."))`.
- [ ] **Step 4: Run** — `python3 -m pytest tests/unit/ui/widgets tests/unit/ui/controllers -q -o addopts=`, expected PASS.
- [ ] **Step 5: Commit** — `fix(ui): a custom panel is edited from the pencil and its chip only, and is never silent while edited`

### Task 7: Traductions, bancs QGIS et archive

**Files:**
- Modify: `i18n/FilterMate_*.ts` / `.qm` (34 catalogues), `CHANGELOG.md` (`[Unreleased]`, une entrée)
- Modify: `tests/qgis_headless/check_layout_session.py`, `check_layout_keyboard.py`, `check_layout_guards.py`

- [ ] **Step 1:** Add the new strings with the i18n-pipeline skill: « Retry », « This panel is being edited: click Done
  first. », « The panel being edited was removed: its editing has ended. » (plus any string a task added).
- [ ] **Step 2:** Bench cases (skill qgis-headless-bench), LTR and latest: Done after a failing write (session ended,
  message with Retry, Retry writes), the layout written again on project save reaches the `.qgz` (decides task 2's
  hook), Discard greyed during a running custom-panel filter, Escape from a rail chip, dock hidden then shown (no
  session, Filter enabled by its rules), EXPLORING detached during a session (bar visible, Done ends).
  Run: per the skill; Expected: every new check PASS, no new FAIL against `main`.
- [ ] **Step 3:** `bash scripts/prepare_plugin_zip.sh && python3 scripts/publish_qgis.py dist/filter_mate_v*.zip --validate-only`
  Expected: `Validated FilterMate …`
- [ ] **Step 4:** CHANGELOG entry under `[Unreleased]`: a session of panel editing always ends (Done, Escape from
  anywhere, closing or hiding the dock); a layout that cannot be saved leaves the session with Retry; Discard is
  greyed during an operation; the pencil shows the way out; custom panels lose their own edit button.
- [ ] **Step 5: Commit** — `i18n, benches and changelog: the session of panel editing always ends`
