# -*- coding: utf-8 -*-
"""The code card of the AGENT thread: a script or a Processing model the agent wrote, to install, save or copy.

A script is shown read only, in a monospace font, with Python highlighting; beyond ``FOLD_LINES`` lines only the first
ones are put in the view until the user asks for all of them (a long script must not make the thread heavy to build).
A model is shown as its outline (inputs, steps, outputs), never as its JSON.
"""
from __future__ import annotations

import builtins
import keyword
import re
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from . import thread_style as look_of
from .agent_thread import _plain_label, _sheet, _tr, plain_tooltip

FOLD_LINES = 20  # a script longer than this is folded
EXPANDED_LINES = 40  # the lines of the view once all of it is shown; more of it scrolls
MAX_HIGHLIGHTED = 1000  # characters: a longer line is left plain (a minified or generated line would be slow to read)

MONOSPACE_FAMILIES = ["Consolas", "Menlo", "Source Code Pro", "DejaVu Sans Mono", "Courier New", "monospace"]
_KEYWORDS = frozenset(keyword.kwlist) | {"self", "cls"}
_BUILTINS = frozenset(name for name in dir(builtins) if not name.startswith("_")) - _KEYWORDS
_DEFINITIONS = frozenset({"def", "class"})  # the word after one of these is the name being defined
_TOKEN = re.compile(
    r"""(?P<comment>\#.*)
    |(?P<triple>[rRbBuUfF]{0,2}(?:\"\"\"|\'\'\'))
    |(?P<string>[rRbBuUfF]{0,2}(?:"[^"\\\n]*(?:\\.[^"\\\n]*)*"?|'[^'\\\n]*(?:\\.[^'\\\n]*)*'?))
    |(?P<number>\b\d[\d_]*(?:\.\d*)?(?:[eE][+-]?\d+)?\b)
    |(?P<decorator>@[A-Za-z_][\w.]*)
    |(?P<word>[A-Za-z_]\w*)""",
    re.VERBOSE)
_OUTSIDE, _IN_SINGLE, _IN_DOUBLE = 0, 1, 2  # the state of a line: inside a ''' string, inside a \"\"\" string
_QUOTES = {_IN_SINGLE: "'''", _IN_DOUBLE: '"""'}

# One color for each part of the code, readable (4.5:1) on the field color of each theme.
_SYNTAX = {
    False: {"keyword": "#0b4fa8", "string": "#0a6b33", "comment": "#6b6b6b", "number": "#a34a00", "name": "#7a2e9a"},
    True: {"keyword": "#8fc3f5", "string": "#8fd19e", "comment": "#a9a9a9", "number": "#f0b35a", "name": "#d6a8f0"},
}


def syntax_colors(dark: bool) -> Dict[str, str]:
    """The colors of the parts of the code (keyword, string, comment, number, name) in the light or the dark theme."""
    return dict(_SYNTAX[bool(dark)])


class PythonHighlighter(QSyntaxHighlighter):
    """Python colors for a read only view: keywords, built-ins, names being defined, strings, comments, numbers."""

    def __init__(self, document, dark: bool = False) -> None:
        super().__init__(document)
        self._formats: Dict[str, QTextCharFormat] = {}
        self._dark = dark
        self._load(dark)

    def _load(self, dark: bool) -> None:
        self._dark = dark
        self._formats = {}
        for name, color in syntax_colors(dark).items():
            shape = QTextCharFormat()
            shape.setForeground(QColor(color))
            if name == "comment":
                shape.setFontItalic(True)
            self._formats[name] = shape

    def set_dark(self, dark: bool) -> None:
        """Take the colors of the other theme and draw the whole text again."""
        if dark == self._dark:
            return
        self._load(dark)
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:  # noqa: N802 - the name Qt calls
        state = max(self.previousBlockState(), _OUTSIDE)
        self.setCurrentBlockState(state)
        if len(text) > MAX_HIGHLIGHTED:
            return
        position = 0
        if state != _OUTSIDE:  # this line goes on with a string opened above
            end = text.find(_QUOTES[state])
            if end < 0:
                self.setFormat(0, len(text), self._formats["string"])
                return
            position = end + 3
            self.setFormat(0, position, self._formats["string"])
            self.setCurrentBlockState(_OUTSIDE)
        defining = False
        while True:
            found = _TOKEN.search(text, position)
            if found is None:
                return
            kind, start, position = found.lastgroup, found.start(), found.end()
            if kind == "triple":
                quotes = found.group()[-3:]
                close = text.find(quotes, position)
                if close < 0:  # the string goes on in the next lines
                    self.setFormat(start, len(text) - start, self._formats["string"])
                    self.setCurrentBlockState(_IN_SINGLE if quotes == "'''" else _IN_DOUBLE)
                    return
                position = close + 3
                self._token(start, position - start, "string")
            elif kind == "word":
                word = found.group()
                kind = "name" if defining or word in _BUILTINS else "keyword" if word in _KEYWORDS else ""
                if kind:
                    self._token(start, position - start, kind)
                defining = word in _DEFINITIONS
            else:
                self._token(start, position - start, "name" if kind == "decorator" else kind)
                defining = False

    def _token(self, start: int, length: int, kind: str) -> None:
        self.setFormat(start, length, self._formats[kind])


class CodeCard(QFrame):
    """A script or a Processing model the agent wrote (level DONE): its title, its kind and what it does, the code (or
    the outline of a model), and the user's own actions: *Install in the toolbox* (when it can be), *Save as…*, *Copy*.

    ``outline`` is the model as ``[(section, [lines])]`` (read by ``model_outline``); ``code`` is shown for a script
    and for nothing else. The card only draws and calls back: what installing or saving does is the caller's.
    """

    def __init__(self, title: str, kind: str, summary: str, code: str, outline: Sequence[Tuple[str, Sequence[str]]],
                 palette: dict, dark: bool, parent: Optional[QWidget],
                 on_install: Optional[Callable[[], None]], on_save: Callable[[], None],
                 on_copy: Callable[[], None]) -> None:
        super().__init__(parent)
        self.setObjectName("frame_agent_code")
        code = code.rstrip("\n")  # the empty last line of a file is no line of the code
        self._code = code
        self._palette, self._dark = palette, dark
        self._status_danger = False
        self._folded = True
        self.code_view: Optional[QPlainTextEdit] = None
        self._highlighter: Optional[PythonHighlighter] = None
        self._lines = code.count("\n") + 1 if code else 0
        column = QVBoxLayout(self)
        column.setContentsMargins(look_of.INSET, look_of.GAP, look_of.INSET, look_of.GAP)
        column.setSpacing(look_of.GAP)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(look_of.GAP)
        self._title = _plain_label(title, self)
        self._kind = _plain_label(kind_words(kind), self, wrap=False)
        head.addWidget(self._title, 1)
        head.addWidget(self._kind, 0, Qt.AlignmentFlag.AlignTop)
        column.addLayout(head)
        self._summary = _plain_label(summary, self)
        self._summary.setVisible(bool(summary))
        column.addWidget(self._summary)
        self._muted: List[QLabel] = []
        self._outline: List[QLabel] = []
        is_model = kind == "model"  # a model is shown as its outline, whatever else it was given; a script as its code
        if not is_model:
            self._add_code_view(column, dark)
        for section, lines in (outline if is_model else ()):
            heading = _plain_label(_section_words(section), self)
            body = _plain_label("\n".join(lines), self)
            self._muted.append(heading)
            self._outline.append(body)
            column.addWidget(heading)
            column.addWidget(body)
        self.fold_button = QPushButton(self)
        self.fold_button.setObjectName("pushButton_agent_code_fold")
        self.fold_button.clicked.connect(self._toggle_fold)
        self.fold_button.setVisible(self.code_view is not None and self._lines > FOLD_LINES)
        column.addWidget(self.fold_button, 0, Qt.AlignmentFlag.AlignLeft)
        self._status = _plain_label("", self)
        self._status.setVisible(False)
        column.addWidget(self._status)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(look_of.GAP)
        self.install_button: Optional[QPushButton] = None
        if on_install is not None:
            self.install_button = self._button("install", _tr("Install in the toolbox"),
                                               _tr("Add it to the Processing toolbox, to run it from there"),
                                               on_install, row)
        self._buttons = [self._button("save", _tr("Save as…"), _tr("Save it as a file, in a folder you choose"),
                                      on_save, row),
                         self._button("copy", _tr("Copy"), _tr("Copy it to the clipboard"), on_copy, row)]
        row.addStretch(1)
        column.addLayout(row)
        self._refresh_fold()
        self.restyle(palette, dark)

    def _button(self, name: str, label: str, tip: str, callback: Callable[[], None], row: QHBoxLayout) -> QPushButton:
        button = QPushButton(label, self)
        button.setObjectName("pushButton_agent_code_" + name)
        button.setToolTip(plain_tooltip(tip))
        button.setAccessibleName(label)
        button.clicked.connect(lambda _checked=False: callback())
        row.addWidget(button)
        return button

    def _add_code_view(self, column: QVBoxLayout, dark: bool) -> None:
        view = QPlainTextEdit(self)
        view.setObjectName("plainTextEdit_agent_code")
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QFont()
        if hasattr(mono, "setFamilies"):  # Qt 5.13: the first one installed
            mono.setFamilies(MONOSPACE_FAMILIES)
        else:  # Qt 5.12 (some builds of QGIS 3.22)
            mono.setFamily("monospace")
        mono.setStyleHint(QFont.StyleHint.Monospace)  # a real monospace when none of the families is installed
        view.setFont(mono)
        view.setTabStopDistance(view.fontMetrics().horizontalAdvance(" ") * 4)
        self._highlighter = PythonHighlighter(view.document(), dark)
        self.code_view = view
        column.addWidget(view)

    def _refresh_fold(self) -> None:
        """Put in the view the part of the code that is shown now, and size the view to it."""
        view = self.code_view
        if view is None:
            return
        folded = self._folded and self._lines > FOLD_LINES
        text = "\n".join(self._code.split("\n", FOLD_LINES)[:FOLD_LINES]) if folded else self._code
        if view.toPlainText() != text:
            view.setPlainText(text)
        shown = min(FOLD_LINES if folded else EXPANDED_LINES, max(1, self._lines))
        bar = view.horizontalScrollBar().sizeHint().height()
        margin = int(view.document().documentMargin() * 2) + 2 * view.frameWidth()
        view.setFixedHeight(shown * view.fontMetrics().lineSpacing() + margin + bar)
        self.fold_button.setText(_tr("Show all ({} lines)").format(self._lines) if self._folded else _tr("Fold"))

    def _toggle_fold(self) -> None:
        self._folded = not self._folded
        self._refresh_fold()

    def _state(self, text: str, danger: bool) -> None:
        self._status.setText(text)
        self._status.setVisible(bool(text))
        self._status_danger = danger
        self._style_status(self._palette, self._dark)

    def set_installed(self, text: str) -> None:
        """It is in the toolbox: ``text`` takes the place of the Install button."""
        if self.install_button is not None:
            self.install_button.setVisible(False)
        self._state(text, False)

    def set_failed(self, text: str) -> None:
        """It did not install: ``text`` says why, under the code; the Install button stays, to try again."""
        self._state(text, True)

    def _style_status(self, palette: dict, dark: bool) -> None:
        color = palette["fm_danger"] if self._status_danger else look_of.done_color(palette)
        _sheet(self._status, f"font-size: {look_of.FONT_BODY}px; color: {color};")

    def restyle(self, palette: dict, dark: bool) -> None:
        self._palette, self._dark = palette, dark
        _sheet(self, look_of.frame(look_of.DONE, "frame_agent_code", palette, dark))
        _sheet(self._title, look_of.text("title", palette, dark))
        _sheet(self._kind, look_of.text("kind", palette, dark))
        _sheet(self._summary, look_of.text("consequence", palette, dark))
        for label in self._muted:
            _sheet(label, look_of.text("kind", palette, dark))
        for label in self._outline:
            _sheet(label, look_of.text("body", palette, dark))
        self._style_status(palette, dark)
        if self.code_view is not None:
            _sheet(self.code_view, f"QPlainTextEdit#plainTextEdit_agent_code {{ color: {palette['fm_text']};"
                                   f" background: {palette['fm_field']}; border: 1px solid {palette['fm_field_border']};"
                                   " border-radius: 4px; }")
            if self._highlighter is not None:
                self._highlighter.set_dark(dark)
        if self.install_button is not None:
            self.install_button.setCursor(Qt.CursorShape.PointingHandCursor)
            _sheet(self.install_button, look_of.button(look_of.PRIMARY, palette, dark))
        for button in self._buttons:
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            _sheet(button, look_of.button(look_of.NEUTRAL, palette, dark))
        self.fold_button.setFlat(True)
        self.fold_button.setCursor(Qt.CursorShape.PointingHandCursor)
        _sheet(self.fold_button, look_of.button(look_of.LINK, palette, dark))


def kind_words(kind: str) -> str:
    """The name of a kind of code (``pyqgis``, ``processing_script``, ``model``) as the user reads it."""
    return {"pyqgis": _tr("PyQGIS script"), "processing_script": _tr("Processing script"),
            "model": _tr("Processing model")}.get(kind, kind)


def _section_words(section: str) -> str:
    """The title of a section of the outline of a model, as the user reads it (any other title as it came)."""
    return {"Inputs": _tr("Inputs"), "Steps": _tr("Steps"), "Outputs": _tr("Outputs")}.get(section, section)
