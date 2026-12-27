# -*- coding: utf-8 -*-
"""« Your skills » of the library of the agent (27/12/2026): write a skill, read one from a file, change it, turn it off,
put it in the trash, open their folder.

Until then a skill of the user was a file to write by hand in a folder to know of. What the user types here is allowed
as it is saved; a text that comes from a file is asked for at its first use, as before (``skill_sources``).
"""
from __future__ import annotations

from pathlib import Path

from qgis.PyQt.QtCore import QCoreApplication, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QFileDialog, QMenu, QMessageBox, QPushButton

from ...adapters.agent import skill_sources
from ...core.agent import skill_files, skills
from ..dialogs.skill_editor import edit_skill
from . import agent_skill_names


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentSkills", text)


def _heading(action: str) -> str:
    """The words of an action of the menu as a title: without the dots that announce a window."""
    return action.rstrip("… .")


def state(skill: skills.Skill) -> str:
    """What the library says of a skill from elsewhere, under its name."""
    if skill.name in skill_sources.OFF and skill_sources.OFF[skill.name] == skill:
        return _tr("Turned off: the agent does not see it.")
    if skill_sources.approved(skill):
        return _tr("You allowed the agent to use it.")
    return _tr("The agent will show it to you and ask before using it the first time.")


class YourSkills:
    """The button of the library and its menu. ``current()``: the skill of the row chosen, None for another row;
    ``changed(name)``: what the library does once the skills changed, ``name`` the one to show."""

    def __init__(self, dialog, current, changed) -> None:
        self._dialog, self._current, self._changed = dialog, current, changed
        self.button = QPushButton(_tr("Your skills"), dialog)
        menu = QMenu(self.button)
        self.new = menu.addAction(_tr("New skill…"))
        self.file = menu.addAction(_tr("Import a skill…"))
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
        self.switch.setText(_tr("Turn on") if elsewhere and self._off(skill) else _tr("Turn off"))

    @staticmethod
    def _off(skill) -> bool:
        return skill_sources.OFF.get(skill.name) == skill

    def _say(self, text: str) -> None:
        QMessageBox.warning(self._dialog, self._dialog.windowTitle(), text)

    def _saver(self, base=None, trusted=False):
        """What the form calls to write: "" or, in the words of the user, why it could not."""
        def save(draft) -> str:
            try:
                self._made = skill_sources.save(draft, base, trusted=trusted)
                return ""
            except skills.SkillError as exc:
                return agent_skill_names.left_out(skills.LeftOut("", str(exc), exc.code, "user", **exc.values))
            except OSError as exc:
                return _tr("The skill could not be written: {}").format(exc.strerror or type(exc).__name__)
        return save

    def _form(self, draft, heading, note="", **saving) -> None:
        if edit_skill(self._dialog, draft, self._saver(**saving), heading, note) is not None:
            self._changed(self._made.name)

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
            text = data.decode("utf-8")
        except (OSError, ValueError):
            self._say(_tr("This file cannot be read as a skill: a text file, {} KB at most.").format(
                skills.MAX_FILE // 1024))
            return
        name = source.parent.name if source.stem.lower() == "skill" else source.stem
        self._form(skill_files.draft(text, name), _heading(_tr("New skill…")),
                   _tr("This text comes from a file: read it whole. The agent will ask you again before using it the "
                       "first time."))

    def _edit(self) -> None:
        skill = self._current()
        if skill is None or skill.trust != "user":
            return
        self._form(skill_files.Draft(skill.title, skill.summary, skill.body.strip()), skill.title,
                   base=skill, trusted=skill_sources.approved(skill))

    def _switch(self) -> None:
        skill = self._current()
        if skill is None or skill.trust == "builtin":
            return
        skill_sources.turn(skill, self._off(skill))
        self._changed(skill.name)

    def _remove(self) -> None:
        skill = self._current()
        if skill is None or skill.trust != "user":
            return
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        asked = _tr("Put the skill “{}” in the trash?").format(skill.title)
        if QMessageBox.question(self._dialog, self._dialog.windowTitle(), asked, yes | no, no) != yes:
            return
        if skill_sources.remove(skill):
            self._changed("")
        else:
            self._say(_tr("It could not be put in the trash, and nothing was deleted: remove its folder yourself."))
            self._open()

    def _open(self) -> None:
        try:
            folder = skill_sources.own_folder()
        except (OSError, skills.SkillError):
            self._say(_tr("The folder of your skills cannot be opened."))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
