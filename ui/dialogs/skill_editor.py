# -*- coding: utf-8 -*-
"""The form of a skill of the user (27/12/2026): a title, when to use it, its instructions. New, read from a file, or
one of the profile changed; the file is written by ``adapters/agent/skill_sources.save``, given as ``save``.

What the agent would leave out is said here, before anything is written, and the form stays open with the text.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Callable, Optional

from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QPlainTextEdit, QVBoxLayout,
)

from ...core.agent.skill_files import PLUGIN_MIN, Draft, newer
from ...core.agent.skills import MAX_BODY, MAX_DESCRIPTION, MAX_TITLE

MOST = MAX_BODY - 1  # the instructions of a file end with a line break


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentSkills", text)


class SkillEditor(QDialog):
    """``save(draft)`` writes the skill and returns "" or, in the words of the user, why it could not.

    ``by_agent``: the agent wrote it: no Enter saves it, and its line « when to use it » is shown whole. ``name_of``:
    the name a title gives, said before anything is written. ``running``: the version of FilterMate, for a new skill
    that asks for a later one.
    """

    def __init__(self, draft: Draft, save: Callable[[Draft], str], heading: str, note: str = "", parent=None,
                 by_agent: bool = False, name_of: Optional[Callable[[str], str]] = None, running: str = "") -> None:
        super().__init__(parent)
        self._save, self._given = save, draft
        self._name_of = name_of
        self._closed = False
        self.setWindowTitle(heading)
        self.resize(620, 560)
        column = QVBoxLayout(self)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        column.addLayout(form, 1)
        self.title = QLineEdit(draft.title, self)
        self.summary = QLineEdit(draft.summary, self)
        self.summary.setPlaceholderText(_tr("One line: the agent reads it to know when this skill is of use"))
        self.body = QPlainTextEdit(self)
        self.body.setPlainText(draft.body)
        self.body.setTabChangesFocus(True)
        self.body.setPlaceholderText(_tr(
            "What to do, step by step: the layers and the fields by their names, the order of the steps, what to check at "
            "the end."))
        self._names = (QCoreApplication.translate("Modules", "Title"), _tr("When to use it"))
        self.whole, self.called = None, None
        for label, widget in zip((*self._names, _tr("Instructions")), (self.title, self.summary, self.body)):
            form.addRow(label, widget)
            widget.setAccessibleName(label)
            if widget is self.summary and by_agent:
                self.whole = self._words("")  # a line longer than its field is approved whole, not by its start
                form.addRow("", self.whole)
            if widget is self.title and name_of is not None:
                self.called = self._words("")
                form.addRow("", self.called)
        for line in (self.title, self.summary):
            line.setCursorPosition(0)  # a long line is read from its start
        self.count = self._words("")
        self.count.setWordWrap(False)
        form.addRow("", self.count)
        column.addWidget(self._words("\n".join(line for line in (note, _tr(
            "The agent reads it when a request calls for it, or when you type / and its name; its text then goes to "
            "FilterMate Cloud with the request. It gives the agent no new right.")) if line)))
        self.drop = None
        if newer(draft.plugin_min, running):
            column.addWidget(self._words(_tr("It asks for FilterMate {version} or later, and this is {running}: it cannot "
                                             "be saved as it is.").format(version=draft.plugin_min, running=running)))
            self.drop = QCheckBox(_tr("Save it for this version all the same, without that requirement"), self)
            self.drop.toggled.connect(self._refresh)
            column.addWidget(self.drop)
        self.problem = self._words("")
        self.problem.setVisible(False)
        column.addWidget(self.problem)
        self.buttons = QDialogButtonBox(self)
        self.save_button = self.buttons.addButton(_tr("Save"), QDialogButtonBox.ButtonRole.AcceptRole)
        cancel = self.buttons.addButton(QCoreApplication.translate("AgentPanel", "Cancel"),
                                        QDialogButtonBox.ButtonRole.RejectRole)
        if by_agent:
            # A form that opens while the user types must not be saved by the Enter meant for something else.
            self.save_button.setAutoDefault(False)
            self.save_button.setDefault(False)
            cancel.setDefault(True)
            self.body.setFocus()
        self.buttons.accepted.connect(self._write)
        self.buttons.rejected.connect(self.reject)
        column.addWidget(self.buttons)
        self.title.textChanged.connect(self._refresh)
        self.summary.textChanged.connect(self._refresh)
        self.body.textChanged.connect(self._refresh)
        self._before = self.draft()
        self._refresh()

    def _words(self, text: str) -> QLabel:
        label = QLabel(text, self)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        return label

    def draft(self) -> Draft:
        """What the form holds, with the keys of the skill it does not show. The text as typed: ``toPlainText`` writes a
        plain space where the user typed one that holds two words together (French punctuation)."""
        typed = self.body.document().toRawText().replace("\u2029", "\n").replace("\u2028", "\n")
        dropped = self.drop is not None and self.drop.isChecked()
        return replace(self._given, title=self.title.text().strip(), summary=self.summary.text().strip(), body=typed,
                       plugin_min=PLUGIN_MIN if dropped else self._given.plugin_min)

    def _refresh(self) -> None:
        now = self.draft()
        size = len(now.body.strip())
        said = _tr("{used} of {limit} characters").format(used=size, limit=MOST)
        # A line read from a file can be longer than a skill takes: said, never cut without a word
        for text, limit, label in zip((now.title, now.summary), (MAX_TITLE, MAX_DESCRIPTION), self._names):
            if len(text) > limit:
                said += f"\n{label}: " + _tr("{used} of {limit} characters").format(used=len(text), limit=limit)
        self.count.setText(said)
        if self.whole is not None:
            self.whole.setText(now.summary)
        if self.called is not None:
            self.called.setText(_tr("Saved, you call it with /{name}.").format(name=self._name_of(now.title)))
        self.save_button.setEnabled(bool(now.title and now.summary and size) and size <= MOST
                                    and len(now.title) <= MAX_TITLE and len(now.summary) <= MAX_DESCRIPTION
                                    and (self.drop is None or self.drop.isChecked()))

    def _write(self) -> None:
        problem = self._save(self.draft())
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        if not problem:
            self.accept()

    def reject(self) -> None:
        """Escape, Cancel or the cross: a text typed is not lost without a question."""
        if self.draft() != self._before:
            from qgis.PyQt.QtWidgets import QMessageBox
            yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
            if QMessageBox.question(self, self.windowTitle(), _tr("Close without saving what you wrote?"), yes | no,
                                    no) != yes:
                return
            if self._closed:
                return  # closed under the question: Stop, the panel taken away
        super().reject()

    def done(self, result: int) -> None:
        self._closed = True
        super().done(result)


def edit_skill(parent, draft: Draft, save: Callable[[Draft], str], heading: str, note: str = "",
               running: str = "") -> Optional[Draft]:
    """The form on screen; what was saved, or None."""
    dialog = SkillEditor(draft, save, heading, note, parent, running=running)
    try:
        return dialog.draft() if dialog.exec() else None
    finally:
        dialog.deleteLater()
