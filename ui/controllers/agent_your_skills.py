# -*- coding: utf-8 -*-
"""« Your skills » of the library of the agent (27/12/2026): write a skill, read one from a file, change it, turn it off,
put it in the trash, open their folder.

Until then a skill of the user was a file to write by hand in a folder to know of. What the user types here is allowed
as it is saved; a text that comes from a file is asked for at its first use, as before (``skill_sources``).

The agent writes one from a conversation through the same form (``propose``, the tool ``propose_skill``): it fills the
fields, the user reads them and saves, or not. The entry of the menu sends that request.
"""
from __future__ import annotations

from contextlib import suppress

from pathlib import Path

from qgis.PyQt.QtCore import QCoreApplication, QEventLoop, QUrl, Qt
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QFileDialog, QMenu, QMessageBox, QPushButton

from ...adapters.agent import skill_sources
from ...core.agent import skill_files, skills
from ..dialogs.skill_editor import SkillEditor, edit_skill
from . import agent_skill_names


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentSkills", text)


def _heading(action: str) -> str:
    """The words of an action of the menu as a title: without the dots that announce a window."""
    return action.rstrip("… .")


def state(skill: skills.Skill) -> str:
    """What the library says of a skill from elsewhere, under its name."""
    if skill_sources.is_off(skill):
        return _tr("Turned off: the agent does not see it.")
    if skill_sources.approved(skill):
        return _tr("You allowed the agent to use it.")
    if skill_sources.declined(skill):
        return _tr("You said no: the agent does not use it, and asks again once QGIS has restarted.")
    return _tr("The agent will show it to you and ask before using it the first time.")


def _decoded(data: bytes) -> str:
    """The text of a file: UTF-8, UTF-16 when it says so, else the code page of Windows (the user reads it whole
    before it is saved). ``ValueError`` for what is no text."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("cp1252")
    if "\0" in text:
        raise ValueError("not a text")
    return text


def _saver(made: dict, base=None, trusted=False):
    """What the form calls to write: "" or, in the words of the user, why it could not. ``made``: the skill written
    ("skill"), or why the last try was refused ("refused", the words of the code, for the model)."""
    def save(draft) -> str:
        try:
            made["skill"] = skill_sources.save(draft, base, trusted=trusted)
            return ""
        except skills.SkillError as exc:
            made["refused"] = str(exc)
            if exc.code == skill_sources.CHANGED:
                return _tr("Its file was changed elsewhere since you opened it, and was not written over. Copy your "
                           "text, close this window, then open the skill again.")
            return agent_skill_names.left_out(skills.LeftOut("", str(exc), exc.code, "user", **exc.values))
        except OSError as exc:
            made["refused"] = type(exc).__name__
            return _tr("The skill could not be written: {}").format(exc.strerror or type(exc).__name__)
    return save


# What the model reads of the form: what happened, never how to answer (those words would be read in the published zip).
SAVED_NOTE = ("Saved in the QGIS profile of the user. Undo does not remove it (it takes back the last request that changed "
              "the project); « Your skills » in the library of the agent does.")
CLOSED_NOTE = "The form was closed without saving: nothing was written."
FULL_NOTE = ("Nothing was shown: the profile holds {} skills, the most that are read. « Your skills » in the library of the "
             "agent removes one.")
ONE_FORM = "A form was already opened in this request: one request, one form."


def propose(chat, arguments) -> dict:
    """propose_skill: the form of « Your skills » filled with what the model wrote. The tool writes nothing: the user
    does, with Save, and what they saved is theirs (not asked for at its first use). The form blocks nothing: the thread
    is read and Stop clicked while it waits, and Stop, or the panel taken away, closes it.

    Raises:
        ToolFailure: What the model wrote could not be saved as it is, or the request had its form.
    """
    from ...core.agent.tool_executor import ToolFailure

    if getattr(chat, "_skill_form", ""):
        raise ToolFailure(ONE_FORM)
    try:
        draft = skill_files.proposed(arguments.get("title", ""), arguments.get("when_to_use", ""),
                                     arguments.get("instructions", ""))
    except skills.SkillError as exc:
        raise ToolFailure(f"Nothing was shown: {exc}.") from None
    try:
        if skill_sources.full():
            return {"saved": False, "refused": "too many skills", "note": FULL_NOTE.format(skills.MAX_EXTRA)}
    except OSError as exc:
        return {"saved": False, "refused": type(exc).__name__,
                "note": "Nothing was shown: the folder of the skills cannot be read."}
    made: dict = {}
    with suppress(RuntimeError):
        chat._show_agent()  # the form says it comes from the conversation: that one in view
    dialog = SkillEditor(draft, _saver(made, trusted=True), _heading(_tr("New skill…")),
                         _tr("The agent wrote this from your conversation. Read it all and change what you want: nothing "
                             "is saved until you click Save. Saved, it is your skill, used without asking you again."),
                         chat.panel, by_agent=True, name_of=skill_sources.next_name)
    chat._skill_form = "opened"
    _wait_for(chat, dialog)
    skill = made.get("skill")
    if skill is None:
        answer = {"saved": False, "note": CLOSED_NOTE}
        if "refused" in made:
            answer["refused"] = made["refused"]
        return answer
    chat._skill_form = "saved"
    words = _tr("Skill saved: {title} (/{name}). Undo does not remove it: Undo takes back the last request that changed "
                "the project.").format(title=skill.title, name=skill.name)
    try:
        chat._flush_answer()
        chat.panel.add_note(words)
        chat._record("note", words)
    except RuntimeError:  # the panel went while the form was open: the file is written all the same
        pass
    return {"saved": True, "name": skill.name, "title": skill.title, "note": SAVED_NOTE}


def _wait_for(chat, dialog) -> None:
    """The form on screen until it is closed, as a card of the thread is waited for: no window of QGIS is blocked."""
    loop = QEventLoop()

    def close(*_args) -> None:
        with suppress(RuntimeError):  # the form went with the panel
            for box in dialog.findChildren(QMessageBox):  # « Close without saving? », open over it
                box.done(0)
            dialog.done(0)  # not reject(): it would ask a question of its own
        loop.quit()

    try:
        dialog.finished.connect(lambda *_args: loop.quit())
        dialog.destroyed.connect(lambda *_args: loop.quit())
        with chat._permission_wait(close):
            dialog.setModal(False)
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
            if dialog.isVisible():
                loop.exec()
    finally:
        with suppress(RuntimeError):
            dialog.deleteLater()


class YourSkills:
    """The button of the library and its menu. ``current()``: the skill of the row chosen, None for another row;
    ``changed(skill)``: the library reads the skills again and stands on this one (None: on the first). ``from_chat``:
    what the entry « Save this conversation as a skill… » does; ``why_not()``: why it cannot now, "" when it can (no
    such entry without them)."""

    def __init__(self, dialog, current, changed, from_chat=None, why_not=None) -> None:
        self._dialog, self._current, self._changed = dialog, current, changed
        self._why_not = why_not
        self.button = QPushButton(_tr("Your skills"), dialog)
        menu = QMenu(self.button)
        self.new = menu.addAction(_tr("New skill…"))
        self.file = menu.addAction(_tr("Import a skill…"))
        self.chat = None
        if from_chat is not None:
            self.chat = menu.addAction(_tr("Save this conversation as a skill…"))
            self.chat.triggered.connect(lambda _checked=False: from_chat())
            menu.setToolTipsVisible(True)
        menu.addSeparator()
        self.edit = menu.addAction(QCoreApplication.translate("FilterMateRepoManager", "Edit…"))
        self.switch = menu.addAction(_tr("Turn off"))
        self.gone = menu.addAction(_tr("Remove…"))
        menu.addSeparator()
        self.folder = menu.addAction(QCoreApplication.translate("AgentPanel", "Open folder"))
        for action, slot in ((self.new, self._new), (self.file, self._import), (self.edit, self._edit),
                             (self.switch, self._switch), (self.gone, self._remove), (self.folder, self._open)):
            action.triggered.connect(lambda _checked=False, run=slot: run())
        menu.aboutToShow.connect(self.refresh)
        self.button.setMenu(menu)
        self.refresh()

    def refresh(self) -> None:
        skill = self._current()
        elsewhere = skill is not None and skill.trust != "builtin"
        own = elsewhere and skill.trust == "user"
        self.edit.setEnabled(own)
        self.gone.setEnabled(own)
        self.switch.setEnabled(elsewhere)
        self.switch.setText(_tr("Turn on") if elsewhere and skill_sources.is_off(skill) else _tr("Turn off"))
        if self.chat is not None:
            reason = self._why_not() if self._why_not is not None else ""
            self.chat.setEnabled(not reason)
            self.chat.setToolTip(reason or _tr("The agent writes the method of this conversation and opens the form: you "
                                               "read it, then save it. This sends a request to the agent, which counts in "
                                               "your units."))

    def _box(self, icon, text: str, buttons) -> int:
        """A question or a word about a skill. Plain text: its title may come from a file, and Qt would read a page in
        it, its images with it."""
        box = QMessageBox(icon, self._dialog.windowTitle(), "", buttons, self._dialog)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        try:
            return box.exec()
        finally:
            box.deleteLater()

    def _say(self, text: str) -> None:
        self._box(QMessageBox.Icon.Warning, text, QMessageBox.StandardButton.Ok)

    def _asked(self, text: str) -> bool:
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        return self._box(QMessageBox.Icon.Question, text, yes | no) == yes

    def _saver(self, base=None, trusted=False):
        self._made = {}
        return _saver(self._made, base, trusted)

    def _form(self, draft, heading, note="", running="", **saving) -> None:
        if edit_skill(self._dialog, draft, self._saver(**saving), heading, note, running) is not None:
            self._changed(self._made["skill"])

    def _new(self) -> None:
        self._form(skill_files.Draft(), _heading(_tr("New skill…")), trusted=True)

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self._dialog, _heading(_tr("Import a skill…")), "", "Markdown (*.md)")
        if not path:
            return
        source = Path(path)
        try:
            with open(source, "rb") as stream:
                data = stream.read(skills.MAX_FILE + 1)
            if len(data) > skills.MAX_FILE:
                raise ValueError
            text = _decoded(data)
        except (OSError, ValueError):
            self._say(_tr("This file cannot be read as a skill: a text file, {} KB at most.").format(
                skills.MAX_FILE // 1024))
            return
        name = source.parent.name if source.stem.lower() == "skill" else source.stem
        draft = skill_files.draft(text, name)
        note = _tr("This text comes from a file: read it whole. The agent will ask you again before using it the "
                   "first time.")
        if skill_files.newer(draft.plugin_min, skill_files.PLUGIN_MIN):  # the form has no field for it: said, and kept as it is saved
            note += "\n" + _tr("It is written for FilterMate {version} or later.").format(version=draft.plugin_min)
        self._form(draft, _heading(_tr("New skill…")), note, skill_sources.running_version())

    def _edit(self) -> None:
        skill = self._current()
        if skill is None or skill.trust != "user":
            return
        chosen = (skill.name, skill.trust)
        self._changed(skill)  # read again: the file may have been changed since the library opened
        skill = self._current()
        if skill is None or (skill.name, skill.trust) != chosen:  # gone meanwhile: the list stands on another one
            return
        self._form(skill_files.of(skill), skill.title, base=skill, trusted=skill_sources.approved(skill))

    def _switch(self) -> None:
        skill = self._current()
        if skill is None or skill.trust == "builtin":
            return
        skill_sources.turn(skill, skill_sources.is_off(skill))
        self._changed(skill)

    def _remove(self) -> None:
        skill = self._current()
        if skill is None or skill.trust != "user":
            return
        if not self._asked(_tr("Put the skill “{}” in the trash?").format(skill.title)):
            return
        if skill_sources.remove(skill):
            self._changed(None)
        else:
            self._say(_tr("It could not be put in the trash, and nothing was deleted: remove its folder yourself."))
            self._open()

    def _open(self) -> None:
        """The folder of the skill chosen, among those of the project; else that of the profile."""
        skill = self._current()
        try:
            folder = (Path(skill.folder).parent if skill is not None and skill.trust == "project" and skill.folder
                      else skill_sources.own_folder())
        except (OSError, skills.SkillError):
            self._say(_tr("The folder of your skills cannot be opened."))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
