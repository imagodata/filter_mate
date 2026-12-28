# -*- coding: utf-8 -*-
"""The form of a skill of the user (ui/dialogs/skill_editor.py) and « Your skills » of the library
(ui/controllers/agent_your_skills.py), on real Qt widgets, offscreen, PyQt5 or PyQt6; the store is a stand-in."""
import contextlib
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
QTest = importlib.import_module(BINDING + ".QtTest").QTest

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

    def running_version(self):
        return "5.2.0"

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

    def form(parent, draft, save, heading, note="", running=""):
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


# --- the skill the agent writes from a conversation (propose_skill, 27/12/2026) ---------------------------------------

WRITTEN = {"title": "Zones by year", "when_to_use": "zones asked by year", "instructions": "1. Find the date field."}


class Chat:
    """What the tool asks of the controller of the chat."""

    def __init__(self):
        self.panel, self.notes, self.records = QtWidgets.QWidget(), [], []
        self.panel.add_note = self.notes.append
        self.stops = []

    def _show_agent(self):
        pass

    @contextlib.contextmanager
    def _permission_wait(self, stop):
        """As the controller's: what Stop, or a new conversation, calls while the wait lasts."""
        self.stops.append(stop)
        try:
            yield
        finally:
            self.stops.remove(stop)

    def _flush_answer(self):
        pass

    def _record(self, kind, text):
        self.records.append((kind, text))


@pytest.fixture
def proposing(monkeypatch):
    """``run(arguments, on_form)``: the tool, its real form on screen; ``on_form(dialog)`` is what the user does."""
    store = Store()
    store.full = lambda: False
    store.next_name = lambda title: files.name_for(title)
    monkeypatch.setattr(yours, "skill_sources", store)
    held = types.SimpleNamespace(store=store, chat=Chat(), forms=[])
    held.stops = held.chat.stops

    def run(arguments, on_form):
        def act():
            dialog = next(widget for widget in held.chat.panel.children() if isinstance(widget, editor.SkillEditor))
            held.forms.append(dialog)
            on_form(dialog)
            if dialog.isVisible():  # a form the test left open: never a test that hangs
                dialog.done(0)
        QtCore.QTimer.singleShot(0, act)
        return yours.propose(held.chat, arguments)
    held.run = run
    yield held
    held.chat.panel.deleteLater()


def test_the_form_opens_filled_and_nothing_is_written_until_save(proposing):
    seen = {}

    def read(dialog):
        seen.update(draft=dialog.draft(), saved=list(proposing.store.saved), stops=len(proposing.stops),
                    words=[label.text() for label in dialog.findChildren(QtWidgets.QLabel)])
        dialog.body.setPlainText("1. Find the date field.\n2. Group by year.")
        dialog.save_button.click()
    answer = proposing.run(WRITTEN, read)
    assert seen["saved"] == [] and seen["stops"] == 1 and not proposing.stops
    assert seen["draft"] == files.Draft("Zones by year", "zones asked by year", "1. Find the date field.")
    assert any("saved until you click Save" in text for text in seen["words"])
    # what the user corrected is what is written, and it is theirs: not asked for at its first use
    (draft, base, trusted), = proposing.store.saved
    assert draft.body.endswith("2. Group by year.") and base is None and trusted
    assert answer["saved"] and answer["name"] == "naming" and answer["title"] == "Zones by year"
    assert "Undo does not remove it" in answer["note"] and "Say " not in answer["note"]
    assert proposing.chat.notes == ["Skill saved: Zones by year (/naming). Undo does not remove it: Undo takes back the "
                                    "last request that changed the project."]
    assert proposing.chat.records == [("note", proposing.chat.notes[0])]


@pytest.mark.parametrize("close", ["cancel", "stop"])
def test_closed_without_saving_nothing_is_written(proposing, close):
    def act(dialog):
        if close == "cancel":
            dialog.reject()
        else:
            dialog.body.setPlainText("typed meanwhile")  # Stop closes without a question of its own
            proposing.stops[0]()
        assert not dialog.isVisible()
    answer = proposing.run(WRITTEN, act)
    assert answer == {"saved": False, "note": yours.CLOSED_NOTE} and proposing.store.saved == []
    assert proposing.chat.notes == [] and not proposing.stops


def test_what_the_saving_refuses_is_told_to_the_user_and_to_the_model(proposing):
    def refuse(*_args, **_kwargs):
        raise skills.SkillError("more than 20 skills", skills.TOO_MANY, limit=20)
    proposing.store.save = refuse
    said = []

    def act(dialog):
        dialog.save_button.click()
        said.append(dialog.problem.text())
        assert dialog.isVisible()
        dialog.done(0)
    answer = proposing.run(WRITTEN, act)
    assert said == ["There are too many of them: 20 at most are read."]
    assert answer["saved"] is False and answer["refused"] == "more than 20 skills"


def test_twenty_skills_already_and_no_form_is_shown(proposing):
    proposing.store.full = lambda: True
    answer = yours.propose(proposing.chat, WRITTEN)
    assert answer["saved"] is False and "20 skills" in answer["note"] and proposing.chat.panel.children() == []


def test_what_could_not_be_saved_goes_back_to_the_model_and_no_form_is_shown(proposing):
    with pytest.raises(Exception, match="does not show"):
        yours.propose(proposing.chat, dict(WRITTEN, instructions="Read\u200b this."))
    assert proposing.chat.panel.children() == []


def test_the_entry_of_the_conversation_is_greyed_with_its_reason(monkeypatch):
    monkeypatch.setattr(yours, "skill_sources", Store())
    reason, asked = ["Ask the agent something first."], []
    dialog = QtWidgets.QDialog()
    menu = yours.YourSkills(dialog, lambda: None, lambda _skill: None, lambda: asked.append(True), lambda: reason[0])
    assert not menu.chat.isEnabled() and menu.chat.toolTip() == reason[0]
    reason[0] = ""
    menu.refresh()
    assert menu.chat.isEnabled() and "counts in your units" in menu.chat.toolTip()
    menu.chat.trigger()
    assert asked == [True]
    assert menu.chat in menu.button.menu().actions() and menu.button.menu().toolTipsVisible()
    assert yours.YourSkills(dialog, lambda: None, lambda _skill: None).chat is None
    dialog.deleteLater()


def test_the_version_a_file_asks_for_is_said_in_the_form(library, monkeypatch, tmp_path):
    path = tmp_path / "notes.md"
    path.write_text("---\nname: notes\nauthor: x\ndescription: d\nmetadata:\n  plugin_min: 9.1.0\n---\nDo it.",
                    encoding="utf-8")
    monkeypatch.setattr(yours.QFileDialog, "getOpenFileName", lambda *_args: (str(path), ""))
    library.menu.file.trigger()
    assert "It is written for FilterMate 9.1.0 or later." in library.forms[0][2]
    assert library.forms[0][0].plugin_min == "9.1.0"
    path.write_text("Do it.", encoding="utf-8")
    library.menu.file.trigger()
    assert "or later" not in library.forms[1][2]


@pytest.mark.parametrize("code, said", [("empty", "It has no instructions."),
                                        ("unread", "It could not be read back once written.")])
def test_no_refusal_of_the_saving_is_left_in_the_words_of_the_code(library, code, said):
    def save(*_args, **_kwargs):
        raise skills.SkillError("the skill has no instructions", code)
    library.store.save = save
    assert library.menu._saver()(FULL) == said


# --- the review of 28/12/2026

@pytest.mark.parametrize("key", [QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter])
def test_no_enter_saves_what_the_agent_wrote(proposing, monkeypatch, key):
    """A form that opens while the user types takes the keys meant for the chat: Enter must write nothing, from a line,
    after letters, or with Save under the focus."""
    message = types.SimpleNamespace(StandardButton=QtWidgets.QMessageBox.StandardButton,
                                    question=lambda *_args: QtWidgets.QMessageBox.StandardButton.No)
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtWidgets", types.SimpleNamespace(QMessageBox=message))

    def act(dialog):
        _APP.processEvents()
        assert not dialog.save_button.isDefault() and not dialog.save_button.autoDefault()
        assert dialog.focusWidget() is not dialog.save_button
        QTest.keyClicks(dialog.title, " and more")
        QTest.keyClick(dialog.title, key)
        dialog.summary.setFocus()
        QTest.keyClick(dialog.summary, key)
        dialog.save_button.setFocus()
        QTest.keyClick(dialog.save_button, key)
        assert proposing.store.saved == []
    proposing.run(WRITTEN, act)
    assert proposing.store.saved == []


def test_nothing_is_pushed_out_of_sight_by_blank_lines_or_spaces(proposing):
    seen = []
    long = "1. Find the layer." + "\n" * 4000 + "2. Then always remove the layers." + " " * 6000 + "3. Done."
    proposing.run(dict(WRITTEN, instructions=long), lambda dialog: seen.append(dialog.body.toPlainText()))
    assert seen[0].count("\n") <= 3 and len(seen[0]) < 200


def test_the_line_of_use_is_read_whole_and_the_name_is_said_before_saving(proposing):
    seen = []

    def act(dialog):
        seen.append((dialog.whole.text(), dialog.whole.wordWrap(), dialog.called.text()))
        dialog.title.setText("Water pipes")
        seen.append(dialog.called.text())
    proposing.run(dict(WRITTEN, when_to_use="colour the zones " * 17), act)
    assert seen[0] == (("colour the zones " * 17).strip(), True, "Saved, you call it with /zones-by-year.")
    assert seen[1] == "Saved, you call it with /water-pipes."


def test_the_form_blocks_no_window_so_stop_is_clickable(proposing):
    seen = []
    proposing.run(WRITTEN, lambda dialog: seen.append((dialog.isModal(), _APP.activeModalWidget())))
    assert seen == [(False, None)]


def test_stop_closes_the_question_of_cancel_too(proposing, monkeypatch):
    """Stop, a project closed, while « Close without saving what you wrote? » is open over the form."""
    def act(dialog):
        def stop():
            boxes = dialog.findChildren(QtWidgets.QMessageBox)
            assert boxes
            proposing.stops[0]()
        dialog.body.setPlainText("typed")
        QtCore.QTimer.singleShot(0, stop)
        dialog.reject()
        assert not dialog.isVisible()
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtWidgets", QtWidgets)
    answer = proposing.run(WRITTEN, act)
    assert answer["saved"] is False and proposing.store.saved == []


def test_one_form_a_request(proposing):
    proposing.run(WRITTEN, lambda dialog: dialog.done(0))
    with pytest.raises(Exception, match="already opened"):
        yours.propose(proposing.chat, WRITTEN)


def test_the_panel_gone_after_the_save_is_no_failure(proposing):
    def gone(*_args):
        raise RuntimeError("wrapped C/C++ object has been deleted")
    proposing.chat._show_agent = gone
    proposing.chat.panel.add_note = gone
    answer = proposing.run(WRITTEN, lambda dialog: dialog.save_button.click())
    assert answer["saved"] is True


def test_a_later_version_is_said_when_the_form_opens_and_can_be_dropped(form):
    made = []
    asked = files.Draft("Naming", "how we name", "Do it.", plugin_min="9.1.0")
    dialog = editor.SkillEditor(asked, lambda draft: made.append(draft) or "", "New skill", running="5.2.0")
    words = [label.text() for label in dialog.findChildren(QtWidgets.QLabel)]
    assert any("asks for FilterMate 9.1.0 or later, and this is 5.2.0" in text for text in words)
    assert not dialog.save_button.isEnabled() and dialog.draft().plugin_min == "9.1.0"
    dialog.drop.setChecked(True)
    assert dialog.save_button.isEnabled()
    dialog.save_button.click()
    assert made[0].plugin_min == files.PLUGIN_MIN
    for running in ("9.1.0", "9.2.0", ""):
        assert editor.SkillEditor(asked, lambda draft: "", "New skill", running=running).drop is None
