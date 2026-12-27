# -*- coding: utf-8 -*-
"""The form of a skill of the user (ui/dialogs/skill_editor.py) and « Your skills » of the library
(ui/controllers/agent_your_skills.py), on real Qt widgets, offscreen, PyQt5 or PyQt6; the store is a stand-in."""
import importlib
import os
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore = importlib.import_module(BINDING + ".QtCore")
QtGui = importlib.import_module(BINDING + ".QtGui")

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_skill_editor_qt_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                           (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent"),
                           (".ui", _ROOT / "ui"), (".ui.dialogs", _ROOT / "ui" / "dialogs"),
                           (".ui.controllers", _ROOT / "ui" / "controllers")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        return (app, *(importlib.import_module(f"{_PKG}.{name}") for name in (
            "ui.dialogs.skill_editor", "ui.controllers.agent_your_skills", "core.agent.skills", "core.agent.skill_files")))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, editor, yours, skills, files = _load()
FULL = files.Draft("Naming", "how we name", "The theme first.")


@pytest.fixture
def form():
    made = []

    def build(draft=files.Draft(), save=lambda draft: "", note=""):
        made.append(editor.SkillEditor(draft, save, "New skill", note))
        made[-1].show()
        _APP.processEvents()
        return made[-1]
    yield build
    for dialog in made:
        dialog.hide()
        dialog.deleteLater()


def test_save_waits_for_the_three_fields(form):
    dialog = form()
    assert not dialog.save_button.isEnabled()
    dialog.title.setText("Naming")
    dialog.summary.setText("how we name")
    assert not dialog.save_button.isEnabled()
    dialog.body.setPlainText("The theme first.")
    assert dialog.save_button.isEnabled() and dialog.count.text() == "16 of 8999 characters"
    dialog.title.setText("  ")
    assert not dialog.save_button.isEnabled()


def test_a_field_too_long_is_said_not_cut(form):
    dialog = form(files.Draft("Naming", "s" * 301, "x" * 9000))
    assert not dialog.save_button.isEnabled()
    assert "When to use it: 301 of 300 characters" in dialog.count.text() and len(dialog.summary.text()) == 301
    dialog.summary.setText("short")
    dialog.body.setPlainText("x" * 8999)
    assert dialog.save_button.isEnabled()


def test_what_could_not_be_written_is_said_and_the_text_stays(form):
    answers = ["It holds a character that does not show on screen (U+200B at line 3).", ""]
    dialog = form(FULL, save=lambda draft: answers.pop(0))
    dialog.save_button.click()
    assert dialog.isVisible() and dialog.problem.isVisible() and "U+200B" in dialog.problem.text()
    assert dialog.draft() == FULL
    dialog.save_button.click()
    assert not dialog.isVisible() and dialog.result() == 1


def test_a_text_typed_is_not_lost_without_a_question(form, monkeypatch):
    asked = []
    no, yes = QtWidgets.QMessageBox.StandardButton.No, QtWidgets.QMessageBox.StandardButton.Yes
    message = types.SimpleNamespace(StandardButton=QtWidgets.QMessageBox.StandardButton,
                                    question=lambda *args: asked.append(args[2]) or answers.pop(0))
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtWidgets", types.SimpleNamespace(QMessageBox=message))
    answers = [no, yes]
    untouched = form(FULL)
    untouched.reject()
    assert not untouched.isVisible() and asked == []
    dialog = form(FULL)
    dialog.body.setPlainText("The year first.")
    dialog.reject()
    assert dialog.isVisible() and len(asked) == 1
    dialog.reject()
    assert not dialog.isVisible()


class Store:
    """adapters/agent/skill_sources, in memory."""

    CHANGED = "changed"

    def __init__(self):
        self.OFF, self.saved, self.removed, self.trash, self.allowed, self.refused = {}, [], [], True, set(), set()

    def save(self, draft, base=None, trusted=False):
        self.saved.append((draft, base, trusted))
        return skills.Skill(base.name if base else "naming", draft.title, draft.summary, draft.body, trust="user")

    def approved(self, skill):
        return skill.name in self.allowed

    def declined(self, skill):
        return skill.name in self.refused

    def is_off(self, skill):
        return skill.name in self.OFF

    def turn(self, skill, on):
        self.OFF.pop(skill.name, None) if on else self.OFF.update({skill.name: skill})

    def remove(self, skill):
        self.removed.append(skill.name)
        return self.trash


@pytest.fixture
def library(monkeypatch):
    store, shown, said = Store(), [], []
    monkeypatch.setattr(yours, "skill_sources", store)
    held = types.SimpleNamespace(store=store, shown=shown, said=said, skill=None, forms=[],
                                 fill=lambda draft: draft)

    def form(parent, draft, save, heading, note=""):
        held.forms.append((draft, heading, note))
        filled = held.fill(draft)
        return filled if save(filled) == "" else None
    monkeypatch.setattr(yours, "edit_skill", form)
    dialog = QtWidgets.QDialog()
    held.menu = yours.YourSkills(dialog, lambda: held.skill, shown.append)
    monkeypatch.setattr(held.menu, "_say", said.append)
    held.dialog = dialog
    yield held
    dialog.deleteLater()


def _choose(held, skill):
    """The row chosen in the library, then the menu opened: an action greyed is not triggered."""
    held.skill = skill
    held.menu.refresh()


MINE = skills.Skill("naming", "Naming", "how we name", "The theme first.\n", trust="user")


def _enabled(held):
    held.menu.refresh()
    return [action.isEnabled() for action in (held.menu.edit, held.menu.switch, held.menu.gone)]


def test_the_menu_offers_what_the_row_allows(library):
    assert _enabled(library) == [False, False, False] and library.menu.new.isEnabled() and library.menu.file.isEnabled()
    library.skill = skills.SKILLS["cartography"]
    assert _enabled(library) == [False, False, False]
    library.skill = skills.Skill("theirs", "Theirs", "s", "b", trust="project")
    assert _enabled(library) == [False, True, False]
    library.skill = MINE
    assert _enabled(library) == [True, True, True] and library.menu.switch.text() == "Turn off"


def test_new_is_allowed_as_it_is_saved_and_shown(library):
    library.fill = lambda draft: FULL
    library.menu.new.trigger()
    assert library.store.saved == [(FULL, None, True)] and [skill.name for skill in library.shown] == ["naming"]


def test_a_skill_changed_is_allowed_only_if_it_was(library):
    _choose(library, MINE)
    library.menu.edit.trigger()
    library.store.allowed = {"naming"}
    library.menu.edit.trigger()
    assert [(base, trusted) for _draft, base, trusted in library.store.saved] == [(MINE, False), (MINE, True)]
    assert library.forms[0][0] == files.of(MINE)


def test_a_skill_is_read_again_before_it_is_changed(library, monkeypatch):
    """The file may have been changed in another window since the library opened."""
    from dataclasses import replace
    now = replace(MINE, body="Their words.\n")
    _choose(library, MINE)
    monkeypatch.setattr(library.menu, "_changed", lambda _skill: setattr(library, "skill", now))
    library.menu.edit.trigger()
    assert library.forms[0][0].body == "Their words." and library.store.saved[0][1] == now
    _choose(library, MINE)
    monkeypatch.setattr(library.menu, "_changed", lambda _skill: setattr(library, "skill", None))
    library.menu.edit.trigger()  # its folder is there no more
    assert len(library.forms) == 1
    _choose(library, MINE)
    other = replace(MINE, name="other", title="Other")
    monkeypatch.setattr(library.menu, "_changed", lambda _skill: setattr(library, "skill", other))
    library.menu.edit.trigger()  # ... and the list stands on its first row, another skill of the user
    assert len(library.forms) == 1


def test_a_file_fills_the_form_and_is_not_allowed_by_its_saving(library, monkeypatch, tmp_path):
    folder = tmp_path / "field-notes"
    folder.mkdir()
    path = folder / "SKILL.md"
    path.write_text("---\nname: field-notes\ndescription: how we take notes\n---\nWrite the date.", encoding="utf-8")
    chosen = [str(path), "", str(tmp_path / "absent.md")]
    monkeypatch.setattr(yours.QFileDialog, "getOpenFileName", lambda *_args: (chosen.pop(0), ""))
    library.menu.file.trigger()
    draft = files.Draft("Field notes", "how we take notes", "Write the date.")
    assert library.store.saved == [(draft, None, False)] and "comes from a file" in library.forms[0][2]
    library.menu.file.trigger()  # nothing chosen
    library.menu.file.trigger()  # a file that is not there
    assert len(library.store.saved) == 1 and len(library.said) == 1 and "64 KB" in library.said[0]
    binary = tmp_path / "binary.md"
    binary.write_bytes(b"\x89PNG\x00\x00")
    chosen.append(str(binary))
    library.menu.file.trigger()
    assert len(library.store.saved) == 1 and len(library.said) == 2


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_a_file_is_read_whatever_windows_wrote_it_in(library, monkeypatch, tmp_path, encoding):
    path = tmp_path / "relevé.md"
    path.write_bytes("# Relevé d'été\n\nNoter l'heure.".encode(encoding))
    monkeypatch.setattr(yours.QFileDialog, "getOpenFileName", lambda *_args: (str(path), ""))
    library.menu.file.trigger()
    assert library.forms[0][0].title == "Relevé d'été" and library.said == []


def test_turned_off_then_on_again(library):
    _choose(library, MINE)
    library.menu.switch.trigger()
    assert library.store.OFF == {"naming": MINE} and "does not see it" in yours.state(MINE)
    library.menu.refresh()
    assert library.menu.switch.text() == "Turn on"
    library.menu.switch.trigger()
    assert library.store.OFF == {} and library.shown == [MINE, MINE]
    library.store.refused = {"naming"}
    assert "You said no" in yours.state(MINE)


def test_removed_only_after_a_yes_and_never_deleted_without_a_trash(library, monkeypatch):
    answers = [False, True, True]
    monkeypatch.setattr(library.menu, "_asked", lambda _text: answers.pop(0))
    opened = []
    monkeypatch.setattr(library.menu, "_open", lambda: opened.append(True))
    _choose(library, MINE)
    library.menu.gone.trigger()
    assert library.store.removed == []
    library.menu.gone.trigger()
    assert library.store.removed == ["naming"] and library.shown == [None] and opened == []
    library.store.trash = False
    library.menu.gone.trigger()
    assert opened == [True] and "nothing was deleted" in library.said[0]


def test_what_the_store_refuses_is_said_in_the_words_of_the_user(library):
    def refuse(error):
        def save(*_args, **_kwargs):
            raise error
        library.store.save = save
        return library.menu._saver()(FULL)
    assert refuse(skills.SkillError("full", skills.TOO_MANY, limit=20)) == (
        "There are too many of them: 20 at most are read.")
    assert "could not be written" in refuse(PermissionError(13, "Permission denied"))
    assert "not written over" in refuse(skills.SkillError("changed", "changed"))


def test_a_title_from_a_file_is_never_read_as_a_page(library, monkeypatch):
    boxes = []
    monkeypatch.setattr(yours.QMessageBox, "exec", lambda box: boxes.append((box.textFormat(), box.text()))
                        or QtWidgets.QMessageBox.StandardButton.No)
    title = "<img src='file:///x.png'><b>Naming</b>"
    _choose(library, skills.Skill("naming", title, "s", "b", trust="user"))
    library.menu.gone.trigger()
    assert boxes == [(QtCore.Qt.TextFormat.PlainText, f"Put the skill “{title}” in the trash?")]
    assert library.store.removed == []


def test_the_text_keeps_its_spaces_that_hold(form):
    """toPlainText writes a plain space for the one that comes before a French colon."""
    from dataclasses import replace
    kept = replace(FULL, body="Zones\u00a0:\nune, « deux\u202f»", tools=("list_layers",))
    dialog = form(kept)
    assert dialog.draft() == kept
