# -*- coding: utf-8 -*-
"""The conversation of the AGENT section, drawn as the mockup draws it.

Requests in a tinted bubble on the right, each change in a card (what, expression, kept / total, Undo), the
steps of a request while it runs, and escaped Markdown answers. Layer/file targets come from the project and
actual outputs; web links open only on a click. Nothing the model writes is interpreted as raw HTML.
"""
from __future__ import annotations

import html
import re
import sys
import time
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Sequence

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QFont, QFontMetrics, QKeyEvent, QTextOption
from qgis.PyQt.QtWidgets import (
    QAbstractSpinBox, QApplication, QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit,
    QPlainTextEdit, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QStyle, QStyleOptionButton, QTextEdit,
    QVBoxLayout, QWidget,
)

from ...core.agent.project_notes import MAX_NOTE_CHARS
from ...core.agent.questions import MAX_OTHER
from ...infrastructure.wording import labelled
from ..styles.mockup_design import TOKENS
from . import thread_style as look_of
from .wrapped_choice import WrappedCheckBox, WrappedRadioButton
from .agent_markdown import (CODE_SCHEME, FileReference, LayerReference, anchor_html, answer_html, code_blocks,
                             file_reference, layer_href, layer_of_link, layer_reference, table_columns, web_url)

if TYPE_CHECKING:
    from .agent_code import CodeCard  # imported for real inside add_code: that module imports this one

BUBBLE_SHARE = 0.88  # of the width of the thread
PROPOSALS_MIN_VIEW = 300  # px of thread under which a strip of proposals arrives folded
ANSWER_DELAY_MS = 80  # the answer being written is drawn again at most so often, whatever the number of fragments
ANSWER_CHARS_PER_MS = 40  # and less often as it grows: drawing it costs as much as its length
# The green of a step done: the token of the theme (thread_style.done_color), kept here for the panel that imports it.
DONE_COLOR = {"light": TOKENS["light"]["fm_strip_point_cloud_text"], "dark": TOKENS["dark"]["fm_strip_point_cloud_text"]}
# A label wraps between words only: one word longer than the thread (a path, an address, a key) made the whole
# thread wider than its frame, every line of it cut on the right. Such a word is given places to wrap.
LONG_WORD = 24  # characters
ZWSP = "\u200b"  # an invisible place to wrap; never copied (AgentThread._clean_clipboard)
_LINE_BREAKS = re.compile("\r\n|[\r\u2028\u2029\ufdd0\ufdd1]")
_LONG_WORD = re.compile(r"\S{%d,}" % (LONG_WORD + 1))
_WORD_SEPARATOR = re.compile(r"([/\\_.\-?&=,;:@#|+~])")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+")
_BULLET = re.compile(r"^(\s*)[-*+]\s+")
_EMPHASIS = re.compile(r"(\*\*|__)(.+?)\1")
_CODE = re.compile(r"`([^`\n]+)`")


def _as_copied(text: str) -> str:
    """``text`` as the clipboard holds the copy of a QLabel selection: every line or paragraph break as ``\\n``, the
    no-break space as a space (Qt's plain text of a selection does both; ``selectedText()`` does neither)."""
    return _LINE_BREAKS.sub("\n", text).replace("\u00a0", " ")


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentPanel", text)


_CODE_LINK = re.compile(re.escape(CODE_SCHEME) + r"(copy|save):(\d{1,4})")


def plain_markdown(text: str) -> str:
    """What a model writes in Markdown, as plain text: no ``**``, bullets as ``•``, no heading marks."""
    lines = []
    for line in text.split("\n"):
        line = _HEADING.sub("", line)
        line = _BULLET.sub(lambda match: f"{match.group(1)}• ", line)
        line = _EMPHASIS.sub(lambda match: match.group(2), line)
        lines.append(_CODE.sub(lambda match: match.group(1), line))
    return "\n".join(lines)


def strong_markup(text: str, strong: Sequence[str], layers: Sequence[LayerReference] = (), accent: str = '') -> str:
    """Bold layer names, linked when unambiguous; all other characters remain escaped text."""
    names = sorted({name for name in strong if name and name in text}, key=len, reverse=True)
    if not names:
        return html.escape(text)
    # Whole names only: a layer called "a" must not put every "a" of the sentence in bold.
    pattern = re.compile("|".join(rf"(?<!\w){re.escape(name)}(?!\w)" for name in names))
    out, start = [], 0
    for match in pattern.finditer(text):
        out.append(html.escape(breakable(text[start:match.start()])))
        shown = f"<b>{html.escape(breakable(match.group(0)))}</b>"
        matching = [layer for layer in layers if layer.name == match.group(0)]
        out.append(anchor_html(layer_href(matching[0].layer_id), shown, accent) if len(matching) == 1 else shown)
        start = match.end()
    out.append(html.escape(breakable(text[start:])))
    return "".join(out)


def breakable(text: str) -> str:
    """``text`` with an invisible place to wrap in each word longer than LONG_WORD: after its separators
    (``/``, ``\\``, ``_``, ``.``...), and every LONG_WORD characters in a piece still longer."""
    def split(match: "re.Match") -> str:
        pieces = _WORD_SEPARATOR.sub(lambda separator: separator.group(1) + ZWSP, match.group(0)).split(ZWSP)
        return ZWSP.join(ZWSP.join(piece[start:start + LONG_WORD] for start in range(0, len(piece), LONG_WORD))
                         for piece in pieces if piece)
    return _LONG_WORD.sub(split, text) if text else text


def plain_tooltip(text: str) -> str:
    """``text`` as a tooltip shows it word for word: a tooltip starting with a known tag is taken for rich text (an
    image it names is loaded); escaped in a paragraph that keeps spaces and line breaks, nothing of it is read."""
    return f'<p style="white-space: pre-wrap;">{html.escape(text)}</p>' if text else ""


def steps_summary(count: int, seconds: float, failed: bool = False) -> str:
    """The folded line of the steps of a request: how many, how long, and whether one failed."""
    words = _tr("Steps: {} · {} s").format(count, max(1, round(seconds)))
    return words + (" · " + _tr("one failed") if failed else "")


def _plain_label(text: str, parent: QWidget, wrap: bool = True) -> QLabel:
    label = QLabel(parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    label.setText(breakable(text) if wrap else text)
    return label


# A question shows whole what it asks about: past this many characters, in a zone of so many lines that scrolls.
LONG_TEXT, LONG_LINES = 1200, 12


class LongText(QPlainTextEdit):
    """A text of a question too long for a label (an expression holds up to 500 000 characters): whole, read only, in a
    zone that scrolls. The buttons of its card stay in view."""

    def __init__(self, text: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setTabChangesFocus(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # read with the keyboard too
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setPlainText(text)
        self.setFixedHeight(LONG_LINES * self.fontMetrics().lineSpacing() + 2 * self.frameWidth())


def _question_text(text: str, parent: QWidget) -> QWidget:
    """``text`` of a question: a label, or ``LongText`` when it is long."""
    return LongText(text, parent) if len(text) > LONG_TEXT else _plain_label(text, parent)


def _style_question_text(part: QWidget, sheet: str, palette: dict) -> None:
    if isinstance(part, LongText):
        sheet = (f"QPlainTextEdit {{ {sheet} background: {palette['fm_field']};"
                 f" border: 1px solid {palette['fm_field_border']}; border-radius: 4px; }}")
    _sheet(part, sheet)


class ElidedButton(QPushButton):
    """A button whose text is cut with … when the thread is narrower than it; the whole text in its tooltip."""

    MINIMUM = 60  # px

    def __init__(self, text: str, parent: QWidget) -> None:
        super().__init__(text.replace("&", "&&"), parent)  # an "&" in a name is no mnemonic
        self._full = text
        self.setToolTip(plain_tooltip(text))
        self.setAccessibleName(text)  # the whole text, whatever is shown of it
        self.setMinimumWidth(self.MINIMUM)  # the layouts take it rather than the width of the whole text

    def set_full_text(self, text: str) -> None:
        """Another text (the one ``setText`` would set: it would be put back by the next resize)."""
        if self.toolTip() == plain_tooltip(self._full):
            self.setToolTip(plain_tooltip(text))
        self._full = text
        self.setAccessibleName(text)
        self.updateGeometry()
        self._reelide()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        """The size of the whole text, whatever is shown: the shown text must not shrink what the button asks."""
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = self._full
        metrics = self.fontMetrics()
        icon = self.iconSize().width() + 4 if not self.icon().isNull() else 0  # the icon takes room from the text
        content = QSize(metrics.horizontalAdvance(self._full) + icon, metrics.height())
        return self.style().sizeFromContents(QStyle.ContentsType.CT_PushButton, option, content, self)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._reelide()

    def _reelide(self) -> None:
        metrics = self.fontMetrics()
        hint = self.sizeHint().width()
        if self.width() >= hint:  # the whole text (elidedText at its exact width may still cut it, by rounding)
            shown = self._full
        else:
            room = self.width() - (hint - metrics.horizontalAdvance(self._full))
            shown = metrics.elidedText(self._full, Qt.TextElideMode.ElideRight, max(room, 10))
        shown = shown.replace("&", "&&")
        if self.text() != shown:
            self.setText(shown)


TYPING_GRACE_S = 1.5  # a key in the line of the agent this recently: the user is writing, a card does not interrupt


def types_a_character(text: str, ctrl: bool, alt: bool, meta: bool, mac: bool) -> bool:
    """Whether a key press writes ``text`` rather than calls a shortcut. AltGr reaches Qt as Ctrl+Alt on Windows (it
    types @ { [ € \\ on a French or a German keyboard), and Option on macOS as Alt alone: both write. Ctrl alone (Cmd on
    macOS), Meta, and Alt with a letter elsewhere (a mnemonic) do not."""
    if not text or not text.isprintable() or meta:
        return False
    if ctrl and alt:
        return True
    if alt:
        return mac
    return not ctrl


class ElidedLabel(QLabel):
    """One line, cut with … to the width it gets; the whole text in its tooltip."""

    def __init__(self, text: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self._full = text
        self.setToolTip(plain_tooltip(text))
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def full_text(self) -> str:
        """The text as given, whatever is shown of it."""
        return self._full

    def set_full_text(self, text: str) -> None:
        """Another text, cut to the width the label has now."""
        self._full = text
        self.setToolTip(plain_tooltip(text))
        self.setText(QFontMetrics(self.font()).elidedText(text, Qt.TextElideMode.ElideRight, max(self.width(), 10)))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self.setText(QFontMetrics(self.font()).elidedText(self._full, Qt.TextElideMode.ElideRight, max(self.width(), 10)))


def _sheet(widget: QWidget, text: str) -> None:
    """A style sheet set only when it changes: setting it again repolishes the widget."""
    if widget.styleSheet() != text:
        widget.setStyleSheet(text)


Look = Callable[[dict, bool], None]


class _Item:
    """One line of the thread, what it says in plain text, and how it takes the colors of the theme.

    Every item draws itself again on a theme change: one drawn before the dock had its theme (a conversation
    restored when a project opens) must not keep the colors of the other one.
    """

    def __init__(self, widget: QWidget, plain: str, kind: str, look: Optional[Look] = None) -> None:
        self.widget = widget
        self.plain = plain
        self.kind = kind
        self.look = look


class SettingsCard(QFrame):
    """A change of the settings of FilterMate proposed in the thread: each setting before and after, the reason, and
    two buttons. Nothing changes until Apply: the controller applies the change then (``apply_requested``) and closes
    the card with ``finish``."""

    apply_requested = pyqtSignal()
    cancel_requested = pyqtSignal()

    def __init__(self, texts: dict, lines: Sequence[str], reason: str, parent: Optional[QWidget] = None,
                 offer: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("frame_agent_settings")
        self._texts = texts
        self._done = False
        self._level = look_of.OFFER if offer else look_of.HOLD  # an offer of the panel, or a question of the agent
        column = QVBoxLayout(self)
        column.setContentsMargins(look_of.INSET, look_of.INSET, look_of.INSET, look_of.INSET)
        column.setSpacing(look_of.GAP)
        self.heading = _plain_label(texts["heading"], self)
        column.addWidget(self.heading)
        self.rows = [_plain_label(line, self) for line in lines]
        rows = QVBoxLayout()
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(look_of.GAP - 2)  # the lines of one list sit close
        for row in self.rows:
            row.setObjectName("label_agent_settings_row")
            rows.addWidget(row)
        column.addLayout(rows)
        self.reason = _plain_label(reason, self) if reason else None
        if self.reason is not None:
            column.addWidget(self.reason)
        self.note = _plain_label(texts["note"], self)
        column.addWidget(self.note)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        self.apply_button = QPushButton(texts["apply"], self)
        self.apply_button.setObjectName("pushButton_agent_settings_apply")
        self.cancel_button = QPushButton(texts["cancel"], self)
        self.cancel_button.setObjectName("pushButton_agent_settings_cancel")
        for button in (self.apply_button, self.cancel_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            buttons.addWidget(button)
        buttons.addStretch(1)
        column.addLayout(buttons)
        self.result = _plain_label("", self)
        self.result.setVisible(False)
        column.addWidget(self.result)
        self.apply_button.clicked.connect(lambda: None if self._done else self.apply_requested.emit())
        self.cancel_button.clicked.connect(lambda: None if self._done else self.cancel_requested.emit())

    @property
    def done(self) -> bool:
        return self._done

    def finish(self, accepted: bool) -> None:
        """Applied or not: the buttons go, the outcome stays."""
        if self._done:
            return
        self._done = True
        for button in (self.apply_button, self.cancel_button):
            button.setEnabled(False)
            button.setVisible(False)
        self.result.setText(self._texts["accepted" if accepted else "declined"])
        self.result.setVisible(True)

    def restyle(self, palette: dict, dark: bool) -> None:
        _sheet(self, look_of.frame(self._level, "frame_agent_settings", palette, dark))
        _sheet(self.heading, look_of.text("title", palette, dark))
        for row in self.rows:
            _sheet(row, look_of.text("body", palette, dark))
        for label in (self.reason, self.note, self.result):
            if label is not None:
                _sheet(label, look_of.text("consequence", palette, dark))
        _sheet(self.apply_button, look_of.button(look_of.PRIMARY, palette, dark))
        _sheet(self.cancel_button, look_of.button(look_of.REFUSE, palette, dark))


class PanelsCard(QFrame):
    """Custom panels proposed for the project (propose_panels): one per line, ticked, with its reason and its widgets
    under it, then Create and Dismiss. Nothing is made until Create: the controller makes the panels ticked
    (``create_requested``, their ranks) and freezes the card with ``finish``; ``say`` writes on the card and leaves it
    open (a refusal the user can lift, such as a request under way). ``proposals``: ``(title, reason, widgets)``;
    widgets given as a sequence, not as one line, are ticked one by one under their panel (``kept``: the plan of the
    agent, 27/12/2026): a panel left with none is unticked, and ticked again it takes them all back.
    ``texts["forms"]``, when given: ``(key, words)`` of what Create makes them as, one chosen (``form``)."""

    create_requested = pyqtSignal(list)
    dismiss_requested = pyqtSignal()

    def __init__(self, texts: dict, proposals: Sequence, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("frame_agent_panels")
        self._done = False
        column = QVBoxLayout(self)
        column.setContentsMargins(look_of.INSET, look_of.INSET, look_of.INSET, look_of.INSET)
        column.setSpacing(look_of.GAP)
        self.heading = _plain_label(texts["heading"], self)
        column.addWidget(self.heading)
        self.choices: List[QCheckBox] = []
        self.parts: List[List[QCheckBox]] = []  # the widgets of each panel; none when they are one line of words
        self._muted: List[QLabel] = []
        for rank, (title, reason, widgets) in enumerate(proposals):
            choice = WrappedCheckBox(title.replace("&", "&&"), self)  # a lone & would make a shortcut and vanish
            choice.setObjectName("checkBox_agent_panels_choice")
            choice.setCursor(Qt.CursorShape.PointingHandCursor)
            choice.setChecked(True)
            choice.toggled.connect(lambda checked, panel=rank: self._panel_ticked(panel, checked))
            self.choices.append(choice)
            column.addWidget(choice)
            lines = (reason, widgets) if isinstance(widgets, str) else (reason,)
            self.parts.append([])
            for line in lines:
                if line:
                    note = _plain_label(line, self)
                    note.setContentsMargins(22, 0, 0, 0)  # under the title of its panel, not under its box
                    self._muted.append(note)
                    column.addWidget(note)
            for line in () if isinstance(widgets, str) else widgets:
                part = WrappedCheckBox(line.replace("&", "&&"), self)
                part.setObjectName("checkBox_agent_panels_widget")
                part.setCursor(Qt.CursorShape.PointingHandCursor)
                part.setAccessibleName(labelled(title, line))  # read alone, a widget says whose it is
                part.setChecked(True)
                part.toggled.connect(lambda _checked, panel=rank: self._part_ticked(panel))
                self.parts[rank].append(part)
                row = QHBoxLayout()
                row.setContentsMargins(22, 0, 0, 0)  # under the title of its panel
                row.addWidget(part, 1)
                column.addLayout(row)
        self.forms: List[QRadioButton] = []
        self._forms = QButtonGroup(self)
        for key, words in texts.get("forms") or ():
            # A long sentence of another language wraps, it does not widen the dock (``wrapped_choice``)
            radio = WrappedRadioButton(words.replace("&", "&&"), self)
            radio.setObjectName("radioButton_agent_panels_form")
            radio.setProperty("fm_form", key)
            radio.setCursor(Qt.CursorShape.PointingHandCursor)
            radio.setChecked(not self.forms)
            self._forms.addButton(radio)
            self.forms.append(radio)
            column.addWidget(radio)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(look_of.GAP)
        self.create_button = QPushButton(texts["create"], self)
        self.create_button.setObjectName("pushButton_agent_panels_create")
        self.dismiss_button = QPushButton(texts["dismiss"], self)
        self.dismiss_button.setObjectName("pushButton_agent_panels_dismiss")
        for button in (self.create_button, self.dismiss_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            buttons.addWidget(button)
        buttons.addStretch(1)
        column.addLayout(buttons)
        self.result = _plain_label("", self)
        self.result.setVisible(False)
        column.addWidget(self.result)
        self.create_button.clicked.connect(
            lambda: None if self._done or not self.chosen() else self.create_requested.emit(self.chosen()))
        self.dismiss_button.clicked.connect(lambda: None if self._done else self.dismiss_requested.emit())

    @property
    def done(self) -> bool:
        return self._done

    def chosen(self) -> List[int]:
        """The ranks of the panels ticked."""
        return [rank for rank, choice in enumerate(self.choices) if choice.isChecked()]

    def kept(self) -> Dict[int, List[int]]:
        """The ranks of the widgets ticked of each panel ticked whose widgets are ticked one by one."""
        return {rank: [place for place, part in enumerate(self.parts[rank]) if part.isChecked()]
                for rank in self.chosen() if self.parts[rank]}

    def _panel_ticked(self, rank: int, checked: bool) -> None:
        parts = self.parts[rank]
        if checked and parts and not any(part.isChecked() for part in parts):
            for part in parts:
                part.setChecked(True)
        for part in parts:  # left as they were, for a panel ticked again
            part.setEnabled(checked and not self._done)
        self._refresh()

    def _part_ticked(self, rank: int) -> None:
        if self.choices[rank].isChecked() and not any(part.isChecked() for part in self.parts[rank]):
            self.choices[rank].setChecked(False)

    def form(self) -> str:
        """The key of the form chosen; "" when none was offered."""
        return next((str(radio.property("fm_form")) for radio in self.forms if radio.isChecked()), "")

    def _refresh(self) -> None:
        if not self._done:
            self.create_button.setEnabled(bool(self.chosen()))

    def say(self, text: str) -> None:
        """A line on the card, which stays open."""
        self.result.setText(text)
        self.result.setVisible(bool(text))

    def finish(self, text: str) -> None:
        """Made, dismissed or no longer valid: the boxes freeze as they were left, the buttons go, ``text`` stays."""
        self._done = True
        for choice in self.choices + self.forms + [part for parts in self.parts for part in parts]:
            choice.setEnabled(False)
        for button in (self.create_button, self.dismiss_button):
            button.setEnabled(False)
            button.setVisible(False)
        self.say(text)

    def restyle(self, palette: dict, dark: bool) -> None:
        _sheet(self, look_of.frame(look_of.OFFER, "frame_agent_panels", palette, dark))
        _sheet(self.heading, look_of.text("title", palette, dark))
        for choice in self.choices + self.forms:
            _sheet(choice, f"font-size: {look_of.FONT_BODY}px; color: {palette['fm_text']}; spacing: {look_of.GAP}px;")
        for part in (part for parts in self.parts for part in parts):  # quieter than the panel they are in
            _sheet(part, look_of.text("consequence", palette, dark) + f" spacing: {look_of.GAP}px;")
        for label in self._muted + [self.result]:
            _sheet(label, look_of.text("consequence", palette, dark))
        _sheet(self.create_button, look_of.button(look_of.PRIMARY, palette, dark))
        _sheet(self.dismiss_button, look_of.button(look_of.REFUSE, palette, dark))


# The answers of a card of the permissions, in the order they are offered. ``no`` and ``once`` are always there; the
# others only when the call can be allowed that way (core/agent/permissions.py, ``PermissionPolicy.answers_offered``).
ANSWER_NO, ANSWER_ONCE, ANSWER_REST, ANSWER_CONVERSATION, ANSWER_ALWAYS = "no", "once", "rest", "conversation", "always"
CONFIRM_OPTIONS = (ANSWER_REST, ANSWER_CONVERSATION, ANSWER_ALWAYS)


class ConfirmCard(QFrame):
    """A question of the permissions in the thread: what the agent wants to do, then No, Yes and, when the call can be
    allowed further, "Yes, and…" which opens the options: the rest of this request, this conversation, never ask again,
    each with what it covers written under it. The controller waits for ``answered`` (one of the ``ANSWER_*`` above);
    the card then freezes on the answer, and No is the answer of a card taken away.

    The logic (the answers, the focus, the keyboard) is apart from the drawing (``restyle`` and the layout built in
    ``__init__``). What the controller gives in ``texts``: ``chip``, ``heading``, ``layers`` (names), ``reversibility``,
    ``no``, ``yes``, ``more`` ("Yes, and…"), ``options`` (a list of ``{"key", "title", "note"}``, ``key`` one of the
    options above, in the order shown), and the words that freeze the card: ``allowed``, ``allowed_rest``,
    ``allowed_always``, ``allowed_standing``, ``refused``, ``unanswered``.

    Widgets: ``chip``, ``heading``, ``body``, ``reversibility``, ``no_button``, ``yes_button``, ``more_button`` (None
    without options), ``options_frame``, ``option_buttons`` and ``option_notes`` (by key), ``result``.
    """

    answered = pyqtSignal(str)
    finished = pyqtSignal(str)  # answered, or closed by the controller (Stop): what the transcription keeps

    _RESULT_WORDS = {ANSWER_ONCE: "allowed", ANSWER_REST: "allowed_rest", ANSWER_CONVERSATION: "allowed_always",
                     ANSWER_ALWAYS: "allowed_standing", "unanswered": "unanswered"}

    def __init__(self, texts: dict, text: str, with_conversation: bool, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("frame_agent_confirm")
        self._texts = texts
        self._done = False
        self._previous_focus = None
        self.answer = ""
        options = list(texts.get("options") or ())
        if not options and with_conversation and texts.get("always"):  # a card written before the options
            options = [{"key": ANSWER_CONVERSATION, "title": texts["always"], "note": texts.get("always_tip", "")}]
        column = QVBoxLayout(self)
        column.setContentsMargins(10, 10, 10, 10)
        column.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.chip = QLabel(texts["chip"], self)
        self.chip.setObjectName("label_agent_confirm_chip")
        self.chip.setTextFormat(Qt.TextFormat.PlainText)
        self.heading = _plain_label(texts["heading"], self)
        head.addWidget(self.chip, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.heading, 1)
        column.addLayout(head)
        self._layer_chips: List[QLabel] = []
        for name in list(texts.get("layers") or ()):
            layer_chip = QLabel(str(name), self)
            layer_chip.setObjectName("label_agent_confirm_layer")
            layer_chip.setTextFormat(Qt.TextFormat.PlainText)
            self._layer_chips.append(layer_chip)
        if self._layer_chips:
            chips_row = QHBoxLayout()
            chips_row.setContentsMargins(0, 0, 0, 0)
            chips_row.setSpacing(4)
            for layer_chip in self._layer_chips:
                chips_row.addWidget(layer_chip, 0, Qt.AlignmentFlag.AlignTop)
            chips_row.addStretch(1)
            column.addLayout(chips_row)
        self.body = _question_text(text, self)
        self.body.setObjectName("label_agent_confirm_text")
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        column.addWidget(self.body)
        self.reversibility = _plain_label(str(texts.get("reversibility") or ""), self)
        self.reversibility.setObjectName("label_agent_confirm_reversibility")
        self.reversibility.setVisible(bool(texts.get("reversibility")))
        column.addWidget(self.reversibility)
        # No, Yes and, when there is more to say yes to, the button that opens it: one row at 380 px.
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(6)
        self.no_button = QPushButton(texts["no"], self)
        self.no_button.setObjectName("pushButton_agent_confirm_no")
        self.yes_button = QPushButton(texts["yes"], self)
        self.yes_button.setObjectName("pushButton_agent_confirm_yes")
        # No is the answer of the card, whatever is pressed by accident: it has the focus and Enter on it says no; Esc
        # says no, Ctrl+Enter says yes, and no letter answers (a key typed for the next request must allow nothing).
        self.no_button.setDefault(True)
        self.no_button.setToolTip(texts["no"] + " (Esc)")
        self.yes_button.setToolTip(texts["yes"] + " (Ctrl+Enter)")
        self.more_button = None
        self.options_frame = None
        self.option_buttons: dict = {}
        self.option_notes: dict = {}
        for button, answer in ((self.no_button, ANSWER_NO), (self.yes_button, ANSWER_ONCE)):
            button.setAutoDefault(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, chosen=answer: self._choose(chosen))
            buttons.addWidget(button)
        if options:
            self._more_text = str(texts.get("more") or "")
            self.more_button = QPushButton(self._more_text + " \u25be", self)
            self.more_button.setObjectName("pushButton_agent_confirm_more")
            self.more_button.setCheckable(True)
            self.more_button.setAutoDefault(True)
            self.more_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.more_button.toggled.connect(self._fold_options)
            buttons.addWidget(self.more_button)
        buttons.addStretch(1)
        column.addLayout(buttons)
        if options:  # each option says what it covers under its name: the choice is made on what is written
            self.options_frame = QFrame(self)
            self.options_frame.setObjectName("frame_agent_confirm_options")
            rows = QVBoxLayout(self.options_frame)
            rows.setContentsMargins(0, 2, 0, 0)
            rows.setSpacing(6)
            for option in options:
                key = str(option["key"])
                button = QPushButton(str(option["title"]), self.options_frame)
                button.setObjectName(f"pushButton_agent_confirm_{key}")
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(lambda _checked=False, chosen=key: self._choose(chosen))
                note = _plain_label(str(option.get("note") or ""), self.options_frame)
                note.setObjectName(f"label_agent_confirm_note_{key}")
                rows.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
                rows.addWidget(note)
                self.option_buttons[key], self.option_notes[key] = button, note
            self.options_frame.setVisible(False)
            column.addWidget(self.options_frame)
        self.result = _plain_label("", self)
        self.result.setObjectName("label_agent_confirm_result")
        self.result.setVisible(False)
        column.addWidget(self.result)

    @property
    def done(self) -> bool:
        return self._done

    @property
    def options(self) -> tuple:
        """The keys of the answers offered beyond Yes and No, in the order shown."""
        return tuple(self.option_buttons)

    def _fold_options(self, opened: bool) -> None:
        self.options_frame.setVisible(bool(opened))
        self.more_button.setText(self._more_text + (" \u25b4" if opened else " \u25be"))

    def take_focus(self) -> None:
        """The focus goes to No when the card arrives, so that the keyboard answers it. Only from the agent: the empty
        line of the agent, or the thread itself. Never from a text field with something in it, an editor of QGIS (the
        Python console, the table of attributes), the map canvas, or when QGIS has no focus: a key typed for them must
        not answer a question. Where the focus was is given back once the card is answered."""
        if self._done:
            return
        focus = QApplication.focusWidget()
        if focus is None:
            return
        question = isinstance(focus, LongText)  # the text of a card, that nobody writes in
        if focus.textCursor().hasSelection() if question else isinstance(focus, QLabel) and focus.hasSelectedText():
            return  # an answer being read, part of it selected: the next Ctrl+C is for it, not for the No button
        if not question and isinstance(focus, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox, QComboBox)):
            draft = focus.toPlainText() if hasattr(focus, "toPlainText") else (
                focus.text() if hasattr(focus, "text") and callable(focus.text) else "x")
            if draft or focus.objectName() != "lineEdit_agent_input":
                return
            if time.monotonic() - float(getattr(focus, "last_key_time", 0.0) or 0.0) < TYPING_GRACE_S:
                return  # a request being typed, its line emptied an instant ago: the next letters are not for the card
        else:
            scroll = self.parentWidget()
            while scroll is not None and not isinstance(scroll, QScrollArea):
                scroll = scroll.parentWidget()
            if scroll is None or not (scroll is focus or scroll.isAncestorOf(focus)):
                return
        self._previous_focus = focus
        if focus.objectName() == "lineEdit_agent_input":
            # A request typed without looking at the card: its letters go back to the line, never to a button.
            for widget in self._answer_widgets():
                if widget is not None:
                    widget.installEventFilter(self)
        self.no_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt name
        """A letter typed on a button of the card that took the focus from the line of the agent goes back to that
        line, with the focus: the user was writing the next request. A space goes back too while they are writing
        (a key in the line within ``TYPING_GRACE_S``); otherwise it presses the button, as the keyboard expects."""
        line = self._previous_focus
        if (event.type() == QEvent.Type.KeyPress and not self._done and line is not None
                and line.objectName() == "lineEdit_agent_input"):
            text, modifiers = event.text(), event.modifiers()
            if types_a_character(text, bool(modifiers & Qt.KeyboardModifier.ControlModifier),
                                 bool(modifiers & Qt.KeyboardModifier.AltModifier),
                                 bool(modifiers & Qt.KeyboardModifier.MetaModifier), sys.platform == "darwin"):
                writing = time.monotonic() - float(getattr(line, "last_key_time", 0.0) or 0.0) < TYPING_GRACE_S
                if text != " " or writing:
                    try:
                        line.setFocus(Qt.FocusReason.OtherFocusReason)
                        QApplication.sendEvent(line, QKeyEvent(event.type(), event.key(), event.modifiers(), text))
                        line.last_key_time = time.monotonic()  # the user is writing: the next space is theirs too
                    except RuntimeError:  # the line went away meanwhile
                        return False
                    return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt name
        """Esc says No; Ctrl+Enter says Yes. No letter answers: a key typed for the next request, or in another field,
        must never allow an action; the options have no key."""
        if not self._done:
            modifiers = event.modifiers()
            chord = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
            if event.key() == Qt.Key.Key_Escape and not chord:
                self._choose(ANSWER_NO)
                return
            if chord and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._choose(ANSWER_ONCE)
                return
        super().keyPressEvent(event)

    def _choose(self, answer: str) -> None:
        if self._done:
            return
        self.finish(answer)
        self.answered.emit(answer)

    def _answer_widgets(self) -> list:
        return [self.no_button, self.yes_button, self.more_button, *self.option_buttons.values()]

    def finish(self, answer: str) -> None:
        """Answered, refused or taken away: the buttons go, the answer stays written."""
        if self._done:
            return
        self._done = True
        self.answer = answer
        widgets = [widget for widget in self._answer_widgets() if widget is not None]
        had_focus = any(widget.hasFocus() for widget in (self.body, *widgets))
        for widget in widgets:
            widget.setEnabled(False)
            widget.setVisible(False)
        for note in self.option_notes.values():
            note.setVisible(False)
        if self.options_frame is not None:
            self.options_frame.setVisible(False)
        if had_focus and self._previous_focus is not None:  # the line of the agent, where the user was
            try:
                self._previous_focus.setFocus(Qt.FocusReason.OtherFocusReason)
            except RuntimeError:  # it went away meanwhile
                pass
        self._previous_focus = None
        self.result.setText(self._texts.get(self._RESULT_WORDS.get(answer, "refused"), ""))
        self.result.setVisible(True)
        self.finished.emit(answer)

    def restyle(self, palette: dict, _dark: bool) -> None:
        _sheet(self, f"QFrame#frame_agent_confirm {{ background: {palette['fm_list']}; border: 1px solid"
                     f" {palette['fm_accent']}; border-radius: 6px; }} QFrame#frame_agent_confirm QLabel {{"
                     " background: transparent; border: none; padding: 0px; }")
        _sheet(self.chip, f"background: {palette['fm_active']}; color: {palette['fm_text']}; border-radius: 4px;"
                          " padding: 1px 6px; font-size: 11px; font-weight: 600;")
        _sheet(self.heading, f"font-size: 12px; font-weight: 600; color: {palette['fm_text']};")
        _style_question_text(self.body, f"font-size: 12px; color: {palette['fm_text']};", palette)
        for layer_chip in getattr(self, "_layer_chips", ()):
            _sheet(layer_chip, f"background: {palette['fm_group']}; color: {palette['fm_text']};"
                               f" border: 1px solid {palette['fm_group_border']}; border-radius: 4px;"
                               " padding: 1px 6px; font-size: 11px; font-weight: 600;")
        _sheet(self.reversibility, f"font-size: 11px; color: {palette['fm_text_muted']};")
        _sheet(self.result, f"font-size: 11px; color: {palette['fm_text_muted']};")
        _sheet(self.yes_button, f"QPushButton {{ font-size: 12px; font-weight: 600; padding: 4px 14px; border: none;"
                                f" border-radius: 6px; background: {palette['fm_accent']};"
                                f" color: {palette['fm_accent_text']}; }}")
        secondary = (f"QPushButton {{ font-size: 12px; padding: 4px 12px; border: 1px solid"
                     f" {palette['fm_group_border']}; border-radius: 6px; background: {palette['fm_list']};"
                     f" color: {palette['fm_text']}; }}")
        for button in (self.more_button, self.no_button, *self.option_buttons.values()):
            if button is not None:
                _sheet(button, secondary)
        for note in self.option_notes.values():
            _sheet(note, f"font-size: 11px; color: {palette['fm_text_muted']};")


class MemoryCard(QFrame):
    """A note the agent proposes to keep from one project to the next, or to forget (core/agent/memory.py, lot 2).

    Nothing is written until the user clicks: ``chosen`` gives the key of the button and the text as it stands (the
    user may correct it first when ``editable``); the controller writes it, then ``finish`` freezes the card with what
    was done and an Undo button (``undo_requested``). ``buttons``: ``(key, label, enabled)``, the proposed one first."""

    chosen = pyqtSignal(str, str)
    undo_requested = pyqtSignal()

    def __init__(self, texts: dict, text: str, editable: bool, buttons: Sequence, notes: Sequence[str] = (),
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("frame_agent_memory")
        self._texts = texts
        self._done = False
        column = QVBoxLayout(self)
        column.setContentsMargins(look_of.INSET, look_of.INSET, look_of.INSET, look_of.INSET)
        column.setSpacing(look_of.GAP)
        self.heading = _plain_label(texts["heading"], self)
        column.addWidget(self.heading)
        self.text = QLineEdit(text, self)
        self.text.setObjectName("lineEdit_agent_memory_card")
        self.text.setMaxLength(MAX_NOTE_CHARS)
        self.text.setReadOnly(not editable)
        self.text.setCursorPosition(0)
        column.addWidget(self.text)
        self.notes = [_plain_label(line, self) for line in notes if line]
        for label in self.notes:
            column.addWidget(label)
        self.buttons = {}
        row = None
        for rank, (key, label, enabled) in enumerate(buttons):
            if rank % 2 == 0:  # two buttons a row: a dock of 380 px holds them, whatever the language
                if row is not None:
                    row.addStretch(1)
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(look_of.GAP)
                column.addLayout(row)
            button = QPushButton(label, self)
            button.setObjectName("pushButton_agent_memory_" + key)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setEnabled(bool(enabled))
            button.setToolTip(label)
            button.clicked.connect(lambda _checked=False, key=key: self._choose(key))
            row.addWidget(button)
            self.buttons[key] = button
        if row is not None:
            row.addStretch(1)
        self.result = _plain_label("", self)
        self.result.setVisible(False)
        self.undo_button = QPushButton(texts["undo"], self)
        self.undo_button.setObjectName("pushButton_agent_memory_undo")
        self.undo_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.undo_button.setVisible(False)
        self.undo_button.clicked.connect(lambda: self.undo_requested.emit())
        result_row = QHBoxLayout()
        result_row.setContentsMargins(0, 0, 0, 0)
        result_row.addWidget(self.result, 1)
        result_row.addWidget(self.undo_button)
        column.addLayout(result_row)

    @property
    def done(self) -> bool:
        return self._done

    def current_text(self) -> str:
        return " ".join(self.text.text().split())

    # Their text is the one proposed, whatever the line says: they need none.
    TEXTLESS = ("decline", "forget", "keep")
    REFUSALS = ("decline", "keep")  # the buttons that say no (not to keep it; not to forget it): muted, not neutral

    def _choose(self, key: str) -> None:
        if not self._done and (self.current_text() or key in self.TEXTLESS):
            self.chosen.emit(key, self.current_text())

    def finish(self, result: str, can_undo: bool = False) -> None:
        """Decided (or left without an answer): the buttons go, the text is frozen, ``result`` says what was done."""
        self._done = True
        for button in self.buttons.values():
            button.setVisible(False)
        self.text.setReadOnly(True)
        self.result.setText(result)
        self.result.setVisible(True)
        self.undo_button.setVisible(can_undo)

    def restyle(self, palette: dict, dark: bool) -> None:
        """An offer (level OFFER): its first button is the one proposed, a "no" is a refusal, the rest are neutral."""
        _sheet(self, look_of.frame(look_of.OFFER, "frame_agent_memory", palette, dark))
        _sheet(self.heading, look_of.text("title", palette, dark))
        _sheet(self.text, look_of.field(palette))
        for label in self.notes + [self.result]:
            _sheet(label, look_of.text("consequence", palette, dark))
        for rank, (key, button) in enumerate(self.buttons.items()):
            role = (look_of.PRIMARY if rank == 0 else look_of.REFUSE if key in self.REFUSALS else look_of.NEUTRAL)
            _sheet(button, look_of.button(role, palette, dark))
        _sheet(self.undo_button, look_of.button(look_of.LINK, palette, dark))


class QuestionCard(QFrame):
    """The questions of ``ask_user`` in the thread: choices to click (one, or several when the question says so),
    a free "Other" the panel always adds, and Answer once each question has one. The controller waits for
    ``answered`` (the labels ticked and the free text, per question) or ``declined`` (the card closed); the card
    then freezes showing what was chosen. An answer changes nothing and authorizes nothing.

    ``free_other`` False (the setup, read by no model): no "Other", and a question of several choices may be left
    with none ticked."""

    answered = pyqtSignal(object)  # [(selected labels, free text), ...], one per question
    declined = pyqtSignal()

    def __init__(self, texts: dict, questions, parent: Optional[QWidget] = None, free_other: bool = True) -> None:
        super().__init__(parent)
        self._free_other = free_other
        self.setObjectName("frame_agent_questions")
        self._texts = texts
        self._questions = list(questions)
        self._done = False
        self._groups = []  # per question: ([(button, label)], other button, other field)
        self._chips: List[QLabel] = []
        self._headings: List[QLabel] = []
        self._muted: List[QWidget] = []
        self._choices = []  # every radio / check box, for the theme
        self._drawn = []  # those with a drawing beside their label (the layouts of the setup): (button, its key)
        self._fields: List[QLineEdit] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(look_of.INSET, look_of.INSET, look_of.INSET, look_of.INSET)
        outer.setSpacing(look_of.BLOCK)  # between two questions
        for question in self._questions:
            column = QVBoxLayout()  # one question: its heading, its choices, close together
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(look_of.GAP - 2)
            outer.addLayout(column)
            heading = QHBoxLayout()
            heading.setContentsMargins(0, 0, 0, 0)
            heading.setSpacing(look_of.GAP)
            chip = _plain_label(question.header, self, wrap=False)
            chip.setObjectName("label_agent_question_chip")
            self._chips.append(chip)
            heading.addWidget(chip, 0, Qt.AlignmentFlag.AlignTop)
            text = _plain_label(question.question, self)
            self._headings.append(text)
            heading.addWidget(text, 1)
            column.addLayout(heading)
            group = QButtonGroup(self)
            group.setExclusive(not question.multi_select)
            buttons = []
            for option in question.options:
                shown = option.shown(texts.get("recommended", "")).replace("&", "&&")  # a lone & would vanish ("R&D")
                # Its text goes to the next line: at 327 px a setting of the setup was cut flat (audit of 23/12/2026)
                button = WrappedCheckBox(shown, self) if question.multi_select else WrappedRadioButton(shown, self)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                group.addButton(button)
                self._choices.append(button)
                buttons.append((button, option.label))
                if option.drawing:
                    self._drawn.append((button, option.drawing))
                button.setChecked(bool(getattr(option, "selected", False)))
                column.addWidget(button)
                if option.description:
                    note = _question_text(option.description, self)
                    self._muted.append(note)
                    under = QHBoxLayout()
                    under.setContentsMargins(22, 0, 0, 0)  # under the text of its choice, not under its radio
                    under.addWidget(note)
                    column.addLayout(under)
            if not free_other:
                for button, _label in buttons:
                    button.toggled.connect(lambda _checked: self._refresh())
                self._groups.append((buttons, None, None))
                continue
            other_row = QHBoxLayout()
            other_row.setContentsMargins(0, 0, 0, 0)
            other_row.setSpacing(look_of.GAP)
            other = QCheckBox(texts["other"], self) if question.multi_select else QRadioButton(texts["other"], self)
            other.setObjectName("checkBox_agent_question_other" if question.multi_select
                                else "radioButton_agent_question_other")
            other.setCursor(Qt.CursorShape.PointingHandCursor)
            group.addButton(other)
            self._choices.append(other)
            other_row.addWidget(other)
            field = QLineEdit(self)
            field.setObjectName("lineEdit_agent_question_other")
            field.setMaxLength(MAX_OTHER)
            field.setEnabled(False)
            self._fields.append(field)
            other_row.addWidget(field, 1)
            column.addLayout(other_row)
            other.toggled.connect(lambda checked, box=field: self._other_toggled(box, checked))
            field.textChanged.connect(lambda _text: self._refresh())
            field.returnPressed.connect(self._submit)
            for button, _label in buttons:
                button.toggled.connect(lambda _checked: self._refresh())
            self._groups.append((buttons, other, field))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(look_of.GAP)
        self.answer_button = QPushButton(texts["answer"], self)
        self.answer_button.setObjectName("pushButton_agent_questions_answer")
        self.answer_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.answer_button.setEnabled(self._complete())
        self.answer_button.clicked.connect(self._submit)
        row.addWidget(self.answer_button)
        # In words, as a refusal: a lone ✕ beside Answer read as a mark of the card, not as "no answer".
        self.close_button = ElidedButton(texts["close"], self)
        self.close_button.setObjectName("pushButton_agent_questions_close")
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self._close)
        row.addWidget(self.close_button)
        row.addStretch(1)
        outer.addLayout(row)
        self.result = _plain_label("", self)
        self.result.setVisible(False)
        outer.addWidget(self.result)
        self._summary: List[str] = []

    @property
    def done(self) -> bool:
        return self._done

    def selections(self):
        """Per question: (the labels ticked, the free text of Other or "")."""
        chosen = []
        for buttons, other, field in self._groups:
            selected = [label for button, label in buttons if button.isChecked()]
            chosen.append((selected, field.text().strip() if other is not None and other.isChecked() else ""))
        return chosen

    def summary_lines(self) -> List[str]:
        """What the frozen card and the transcription say of the answers, once it is done."""
        return list(self._summary)

    def finish(self, with_answers: bool) -> None:
        """Answered or not: the choices freeze as they were left, and what was chosen stays written."""
        if self._done:
            return
        self._done = True
        if with_answers:
            mark = self._texts.get("recommended", "")
            self._summary = [
                labelled(question.header, ", ".join([
                    *(option.shown(mark) for option in question.options if option.label in selected),
                    *([other] if other else [])]))
                for question, (selected, other) in zip(self._questions, self.selections())]
            self.result.setText("\n".join(self._summary))
        else:
            self._summary = [self._texts["no_answer"]]
            self.result.setText(self._texts["no_answer"])
        for widget in (*self._choices, *self._fields):
            widget.setEnabled(False)
        for button in (self.answer_button, self.close_button):
            button.setEnabled(False)
            button.setVisible(False)
        self.result.setVisible(True)

    def restyle(self, palette: dict, dark: bool) -> None:
        _sheet(self, look_of.frame(look_of.HOLD, "frame_agent_questions", palette, dark))
        for chip in self._chips:
            _sheet(chip, look_of.chip(palette))
        for heading in self._headings:
            _sheet(heading, look_of.text("title", palette, dark))
        for note in self._muted:
            _style_question_text(note, look_of.text("consequence", palette, dark), palette)
        _sheet(self.result, look_of.text("consequence", palette, dark))
        for choice in self._choices:
            _sheet(choice, f"font-size: {look_of.FONT_BODY}px; color: {palette['fm_text']}; spacing: {look_of.GAP}px;")
        for button, key in self._drawn:  # in the colours of the theme, as the page « + » draws its forms
            from . import layout_icons
            button.setIconSize(layout_icons.SIZE)
            button.setIcon(layout_icons.icon(key, dark))
        for field in self._fields:
            _sheet(field, look_of.field(palette))
        _sheet(self.answer_button, look_of.button(look_of.PRIMARY, palette, dark))
        _sheet(self.close_button, look_of.button(look_of.REFUSE, palette, dark))

    def _other_toggled(self, field: QLineEdit, checked: bool) -> None:
        field.setEnabled(checked and not self._done)
        if checked:
            field.setFocus()
        self._refresh()

    def _complete(self) -> bool:
        for (buttons, other, field), question in zip(self._groups, self._questions):
            if other is None:  # no free answer: one choice of a single choice, any number of several
                if not question.multi_select and not any(button.isChecked() for button, _label in buttons):
                    return False
                continue
            if other.isChecked() and not field.text().strip():
                return False
            if not other.isChecked() and not any(button.isChecked() for button, _label in buttons):
                return False
        return True

    def _refresh(self) -> None:
        if not self._done:
            self.answer_button.setEnabled(self._complete())

    def _submit(self) -> None:
        if self._done or not self._complete():
            return
        chosen = self.selections()
        self.finish(True)
        self.answered.emit(chosen)

    def _close(self) -> None:
        if self._done:
            return
        self.finish(False)
        self.declined.emit()


def _same_words(first: str, second: str) -> bool:
    """Whether ``second`` (an expression) is already said by ``first`` (a title), quotes and spaces apart."""
    def squeeze(text: str) -> str:
        return re.sub(r"[\s\"'`]+", "", text)
    needle, hay = squeeze(second), squeeze(first)
    # Case and values kept; not said when the title goes on with the same word or number (``id = 1`` in ``id = 12``).
    return bool(needle) and re.search(re.escape(needle) + r"(?![\w.])", hay) is not None


class ChangeCard(QFrame):
    """A change made (level DONE): ✓ or ✗, what, how much was kept; under it the expression when the title does not say it,
    then Compare once the controller tells it which step of the history it is (``compare_key``) and that this step is on
    the map, and Undo while it is the last card of the last step. The small actions sit under the text, not beside it:
    the title keeps the whole width."""

    def __init__(self, text: str, succeeded: bool, detail: str, count: str, palette: dict, dark: bool,
                 on_undo: Callable[[], None], parent: QWidget, strong: Sequence[str] = (),
                 on_compare: Optional[Callable[[Any], None]] = None,
                 layers: Sequence[LayerReference] = ()) -> None:
        super().__init__(parent)
        self.setObjectName("frame_agent_card")
        self._succeeded = succeeded
        self._on_compare = on_compare
        self._title_text, self._strong, self._layers = text, tuple(strong), tuple(layers)
        self._undone = False  # the turn of the card was undone: the card says so, it does not read as applied
        self.compare_key: Any = None  # the step of the history the card shows (the controller sets it); None: none
        self.compare_available = False
        self._mark = mark = _plain_label("✓" if succeeded else "✗", self, wrap=False)
        mark.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._title = title = _plain_label(text, self)
        if strong:  # the layer names in bold, the rest escaped: a name can hold anything
            title.setTextFormat(Qt.TextFormat.RichText)
            title.setOpenExternalLinks(False)
            title.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                          | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
                                          | Qt.TextInteractionFlag.TextSelectableByMouse)
            title.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._muted: List[QLabel] = []
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(look_of.GAP)
        head.addWidget(title, 1)
        if count:
            kept = _plain_label(count, self, wrap=False)
            self._muted.append(kept)
            head.addWidget(kept, 0, Qt.AlignmentFlag.AlignTop)
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)  # the lines of one text block sit close
        column.addLayout(head)
        self._detail = None
        if detail and (not succeeded or not _same_words(text, detail)):
            expression = ElidedLabel(detail, self)
            mono = QFont("monospace")
            mono.setStyleHint(QFont.StyleHint.Monospace)
            expression.setFont(mono)
            self._muted.append(expression)
            self._detail = expression
            column.addWidget(expression)
        actions = QHBoxLayout()  # empty while both are hidden: it takes no room
        actions.setContentsMargins(0, look_of.GAP - 2, 0, 0)
        actions.setSpacing(look_of.INSET + look_of.GAP)
        self.compare_button = QPushButton(_tr("Compare"), self)
        self.compare_button.setObjectName("pushButton_agent_card_compare")
        self.compare_button.setFlat(True)
        self.compare_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.compare_button.clicked.connect(self._compare)
        self.compare_button.setVisible(False)
        self.compare_button.setAccessibleName(labelled(_tr('Compare'), text))
        actions.addWidget(self.compare_button)
        self.undo_button = QPushButton(_tr("Undo"), self)
        self.undo_button.setObjectName("pushButton_agent_card_undo")
        self.undo_button.setFlat(True)
        self.undo_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.undo_button.clicked.connect(on_undo)
        self.undo_button.setVisible(False)
        self.undo_button.setAccessibleDescription(text)  # it undoes the step, not this card alone
        actions.addWidget(self.undo_button)
        actions.addStretch(1)
        column.addLayout(actions)
        row = QHBoxLayout(self)
        row.setContentsMargins(look_of.INSET, look_of.GAP, look_of.INSET, look_of.GAP)
        row.setSpacing(look_of.INSET)
        row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(column, 1)
        self.restyle(palette, dark)

    @property
    def undone(self) -> bool:
        return self._undone

    def set_undone(self, undone: bool) -> None:
        """The turn this card belongs to was undone (or applied again): ↶ in place of ✓, the title dimmed, and the words
        for a screen reader. A card of a step that failed says nothing of it."""
        undone = bool(undone) and self._succeeded
        if undone == self._undone:
            return
        self._undone = undone
        self._mark.setText("\u21b6" if undone else "\u2713" if self._succeeded else "\u2717")
        self._mark.setToolTip(_tr("Undone: this change is no longer on the map") if undone else "")
        self.setAccessibleName((_tr("Undone: {}") if undone else "{}").format(self._title_text))
        if undone:  # applied again: the thread shows them anew (``_refresh_undo``, ``refresh_compare``)
            self.undo_button.setVisible(False)
            self.compare_button.setVisible(False)
        self.restyle(self._palette_cache[0], self._palette_cache[1])

    def set_compare(self, available: bool, exact: bool = True) -> None:
        """Whether its step can be compared now (applied, the map changed by it); ``exact``: with the map before this
        step, otherwise before its whole request (a step of an earlier request). Shown by the thread
        (``AgentThread.set_compare_possible``)."""
        self.compare_available = bool(available) and self.compare_key is not None
        self.compare_button.setToolTip(plain_tooltip(
            _tr("The map before this step left of a line, the map now on its right") if exact else
            _tr("The map before the whole request left of a line, the map now on its right: only the steps of the "
                "last request are compared one by one")))

    def _compare(self) -> None:
        if self._on_compare is not None and self.compare_key is not None and self.compare_available:
            self._on_compare(self.compare_key)

    def restyle(self, palette: dict, dark: bool) -> None:
        """The colors of the theme; every text has its own, so none falls back on a palette of the other theme."""
        self._palette_cache = (palette, dark)
        _sheet(self, look_of.frame(look_of.DONE, "frame_agent_card", palette, dark))
        mark = look_of.done_color(palette) if self._succeeded else palette["fm_danger"]
        if self._undone:
            mark = palette["fm_text_muted"]
        _sheet(self._mark, f"color: {mark}; font-weight: 600;")
        color = (palette["fm_danger"] if not self._succeeded else
                 palette["fm_text_muted"] if self._undone else palette["fm_text"])
        _sheet(self._title, f"font-size: {look_of.FONT_BODY}px; color: {color};")
        if self._strong:
            self._title.setText(strong_markup(self._title_text, self._strong, self._layers, palette['fm_accent']))
        for label in self._muted:
            _sheet(label, look_of.text("muted", palette))
        for button in (self.compare_button, self.undo_button):
            _sheet(button, look_of.button(look_of.LINK, palette, dark))


class ProposalStrip(QFrame):
    """What the agent offers after a request (level OFFER): a dashed frame, a heading that folds it, a way to hide it,
    one line saying nothing changes until a click, and one neutral button per proposal. Compact (a few lines), and
    folded to its heading when the next request starts: it is about the map as the last request left it.

    ``items``: ``(label, on_click)`` or ``(label, on_click, tooltip)``, the tooltip being the request the button sends
    when the label says less. The clicks are the controller's: it sends the request of the proposal."""

    def __init__(self, texts: dict, items: Sequence, palette: dict, dark: bool, parent: QWidget,
                 *, guidance=None, refresh=None) -> None:
        super().__init__(parent)
        self.setObjectName("frame_agent_proposals")
        self._texts = texts
        self._count = len(items)
        column = QVBoxLayout(self)
        column.setContentsMargins(look_of.INSET, look_of.GAP, look_of.INSET, look_of.INSET)
        column.setSpacing(look_of.GAP)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(look_of.GAP)
        self.toggle = QPushButton(self)
        self.toggle.setObjectName("pushButton_agent_proposals_toggle")
        self.toggle.setFlat(True)
        self.toggle.setCheckable(True)
        self.toggle.setChecked(True)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.setAccessibleName(texts["heading"])
        self.toggle.toggled.connect(self._show_body)
        self.dismiss = QPushButton("\u2715", self)
        self.dismiss.setObjectName("pushButton_agent_proposals_dismiss")
        self.dismiss.setFlat(True)
        self.dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dismiss.setToolTip(plain_tooltip(texts["dismiss"]))
        self.dismiss.setAccessibleName(texts["dismiss"])
        head.addWidget(self.toggle, 1)
        head.addWidget(self.dismiss, 0)
        column.addLayout(head)
        self.body = QWidget(self)
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(look_of.GAP)
        self.note = _plain_label(texts["note"], self.body)
        body.addWidget(self.note)
        self.guidance = None
        if guidance is not None:
            label, tooltip, checked, on_change = guidance
            self.guidance = WrappedCheckBox(label, self.body)
            self.guidance.setObjectName("checkBox_agent_suggestion_guidance")
            self.guidance.setToolTip(plain_tooltip(tooltip))
            self.guidance.setChecked(checked)
            self.guidance.toggled.connect(on_change)
            body.addWidget(self.guidance)
        self.buttons: List[ElidedButton] = []
        for item in items:
            label, on_click = item[0], item[1]
            button = ElidedButton(label, self.body)
            button.setObjectName("pushButton_agent_proposal")
            if len(item) > 2 and item[2]:
                button.setToolTip(plain_tooltip(item[2]))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(on_click)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(button)
            row.addStretch(1)
            body.addLayout(row)
            self.buttons.append(button)
        self.refresh = None
        if refresh is not None:
            label, tooltip, on_refresh = refresh
            self.refresh = QPushButton(label, self.body)
            self.refresh.setObjectName("pushButton_agent_suggestions_refresh")
            self.refresh.setToolTip(plain_tooltip(tooltip))
            self.refresh.setCursor(Qt.CursorShape.PointingHandCursor)

            def again(_checked=False):
                if on_refresh():
                    self.refresh.setEnabled(False)
                    self.set_folded(True)

            self.refresh.clicked.connect(again)
            body.addWidget(self.refresh, 0, Qt.AlignmentFlag.AlignLeft)
        column.addWidget(self.body)
        self._show_body(True)
        self.restyle(palette, dark)

    def set_folded(self, folded: bool) -> None:
        """Folded to its heading (the next request started), or open again."""
        self.toggle.setChecked(not folded)

    @property
    def folded(self) -> bool:
        return not self.toggle.isChecked()

    def _show_body(self, opened: bool) -> None:
        heading = self._texts["heading"]
        shown = heading if opened else f"{heading} \u00b7 {self._count}"
        self.toggle.setText(("\u25be  " if opened else "\u25b8  ") + shown)
        self.toggle.setAccessibleName(shown)
        self.body.setVisible(opened)
        parent = self.parentWidget()
        if parent is not None and parent.layout() is not None:
            parent.layout().invalidate()

    def restyle(self, palette: dict, dark: bool) -> None:
        _sheet(self, look_of.frame(look_of.OFFER, "frame_agent_proposals", palette, dark))
        _sheet(self.toggle, f"QPushButton {{ {look_of.text('kind', palette, dark, look_of.OFFER)} text-align: left;"
                            f" border: none; background: transparent; padding: 0; min-height: 0; }}"
                            f" QPushButton:hover {{ color: {palette['fm_accent']}; }}")
        _sheet(self.dismiss, look_of.button(look_of.LINK, palette, dark).replace(palette["fm_accent"],
                                                                                 palette["fm_text_muted"], 1))
        _sheet(self.note, look_of.text("muted", palette, dark))
        if self.guidance is not None:
            _sheet(self.guidance, look_of.text("muted", palette, dark))
        if self.refresh is not None:
            _sheet(self.refresh, look_of.button(look_of.LINK, palette, dark))
        for button in self.buttons:
            _sheet(button, look_of.button(look_of.NEUTRAL, palette, dark).replace("padding: 4px 12px", "padding: 3px 10px"))


class ChartView(QWidget):
    """A chart of the agent (its SVG), as wide as the thread allows and never wider than drawn, its proportions kept."""

    def __init__(self, svg: str, parent: QWidget) -> None:
        super().__init__(parent)
        from qgis.PyQt.QtCore import QByteArray
        from qgis.PyQt.QtSvg import QSvgRenderer
        self._renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")), self)
        size = self._renderer.defaultSize() if self._renderer.isValid() else QSize(640, 400)
        self._natural = QSize(max(1, size.width()), max(1, size.height()))
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMinimumWidth(60)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt name
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt name
        shown = min(width, self._natural.width())
        return max(1, round(shown * self._natural.height() / self._natural.width()))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return self._natural

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt name
        from qgis.PyQt.QtCore import QRectF
        from qgis.PyQt.QtGui import QPainter
        if not self._renderer.isValid():
            return
        width = min(self.width(), self._natural.width())
        height = width * self._natural.height() / self._natural.width()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._renderer.render(painter, QRectF(0, 0, width, height))
        painter.end()


class ChartCard(QFrame):
    """A chart the agent drew (level DONE): its title, the chart, where its data comes from, and under it the user's own
    actions: *Save as* PNG, JPG, SVG or PDF, then *Add to a layout* under them (links, so they do not read as the next step of
    the request)."""

    def __init__(self, title: str, svg: str, caption: str, palette: dict, dark: bool, parent: QWidget,
                 on_save: Optional[Callable[[str], None]] = None,
                 on_layout: Optional[Callable[[QWidget], None]] = None) -> None:
        super().__init__(parent)
        self.setObjectName("frame_agent_chart")
        column = QVBoxLayout(self)
        column.setContentsMargins(look_of.INSET, look_of.GAP, look_of.INSET, look_of.GAP)
        column.setSpacing(look_of.GAP)
        self._view = ChartView(svg, self)
        column.addWidget(self._view)
        self._caption = _plain_label(caption, self)
        column.addWidget(self._caption)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(look_of.INSET + look_of.GAP)
        self._buttons: List[QPushButton] = []
        self._save_label = None
        if on_save is not None:
            self._save_label = _plain_label(_tr("Save as"), self, wrap=False)
            row.addWidget(self._save_label)
        for label, file_format in (("PNG", "png"), ("JPG", "jpg"), ("SVG", "svg"), ("PDF", "pdf")):
            button = QPushButton(label, self)
            button.setObjectName("pushButton_agent_chart_" + file_format)
            button.setToolTip(plain_tooltip(_tr("Save the chart as {}").format(label)))
            button.setAccessibleName(_tr("Save the chart as {}").format(label))
            if on_save is not None:
                button.clicked.connect(lambda _checked=False, file_format=file_format: on_save(file_format))
            else:
                button.setVisible(False)
            self._buttons.append(button)
            row.addWidget(button)
        row.addStretch(1)
        layout_row = QHBoxLayout()  # a row of its own: the longest translations (French, German) do not fit beside the formats
        layout_row.setContentsMargins(0, 0, 0, 0)
        layout_button = QPushButton(_tr("Add to a layout"), self)
        layout_button.setObjectName("pushButton_agent_chart_layout")
        layout_button.setToolTip(plain_tooltip(_tr("Put the chart in a print layout of the project; it is drawn again "
                                                   "when the filter of its layer changes")))
        if on_layout is not None:
            layout_button.clicked.connect(lambda _checked=False: on_layout(layout_button))
        else:
            layout_button.setVisible(False)
        self._buttons.append(layout_button)
        layout_row.addWidget(layout_button)
        layout_row.addStretch(1)
        column.addLayout(row)
        column.addLayout(layout_row)
        self.restyle(palette, dark)

    def restyle(self, palette: dict, dark: bool) -> None:
        _sheet(self, look_of.frame(look_of.DONE, "frame_agent_chart", palette, dark))
        _sheet(self._caption, look_of.text("consequence", palette, dark))
        if self._save_label is not None:
            _sheet(self._save_label, look_of.text("consequence", palette, dark))
        for button in self._buttons:
            button.setFlat(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            _sheet(button, look_of.button(look_of.LINK, palette, dark))


class AgentThread(QScrollArea):
    """The thread: bubbles, cards, steps and text, oldest first; it follows the end while the reader is there."""

    def __init__(self, palette_of: Callable[[], dict], is_dark: Callable[[], bool], on_undo: Callable[[], None],
                 parent: Optional[QWidget] = None, on_compare: Optional[Callable[[Any], None]] = None) -> None:
        super().__init__(parent)
        self.setObjectName("scrollArea_agent_thread")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._palette_of = palette_of
        self._is_dark = is_dark
        self._on_undo = on_undo
        self._on_compare = on_compare  # given the compare_key of a card whose Compare was clicked
        self._items: List[_Item] = []
        self._answer: Optional[_Item] = None
        self._answer_raw = ""
        self._step_cards: List[ChangeCard] = []  # the cards of the last step of the history
        # Snapshot the targets when each answer/card starts: links keep their ids through a rename or reorder.
        # layer_names is the fallback for callers without a project catalogue.
        self.layer_names: Callable[[], Sequence[str]] = lambda: ()
        self.layer_references: Callable[[], Sequence[LayerReference]] = lambda: ()
        self.file_references: Callable[[], Sequence[FileReference]] = lambda: ()
        self.on_layer: Optional[Callable[[str], None]] = None
        self.on_file: Optional[Callable[[str], None]] = None
        # on_code(action, language, code): "copy" or "save" for a code block of an answer (its Copy / Save as links)
        self.on_code: Optional[Callable[[str, str, str], None]] = None
        self.on_web: Callable[[str], None] = self._open_web
        self._undo_possible = False
        self._compare_possible = False  # Compare on the cards: the dock can compare, and the agent does not work
        self._content = QWidget(self)
        self._content.setObjectName("widget_agent_thread")
        self._layout = QVBoxLayout(self._content)
        # As wide as the frame, never more: a line that cannot be narrower is cut, the others still wrap. Its height
        # is set by _fit_height. (The horizontal scroll bar is off: a wider content was cut on the right, all of it.)
        self._layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._layout.setContentsMargins(look_of.INSET, look_of.INSET, look_of.INSET, look_of.INSET)
        self._layout.setSpacing(look_of.BLOCK)
        self._layout.addStretch(1)
        self._hint = QLabel(self._content)
        self._hint.setObjectName("label_agent_thread_hint")
        self._hint.setTextFormat(Qt.TextFormat.PlainText)
        self._hint.setWordWrap(True)
        self._hint.setVisible(False)
        self._layout.addWidget(self._hint)
        self.setWidget(self._content)
        # The scroll area sizes its widget from the size hints, which a wrapped label computes for a width of its
        # own: at the real width, the labels need more height than that. The content asks for it (see _fit_height).
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(0)
        self._fit_timer.timeout.connect(self._fit_height)
        # The answer arrives in fragments of a few characters: drawing it again for each one lays out all its text
        # each time, which grows with the answer. The fragments that come meanwhile are drawn at once (add_text).
        self._answer_timer = QTimer(self)
        self._answer_timer.setSingleShot(True)
        self._answer_timer.timeout.connect(self._show_answer)
        # Timers of the thread, not QTimer.singleShot: they never fire for a thread deleted meanwhile (unloading).
        self._end_timer = QTimer(self)
        self._end_timer.setSingleShot(True)
        self._end_timer.setInterval(0)
        self._end_timer.timeout.connect(self._settle_view)
        # Where the view is, kept apart from where the bar is: the thread grows (a label wraps, a card is fitted)
        # after the item is added, in steps no one orders, and a bar read at one of them says nothing of where the
        # user left the view. ``_stick``: the user is at the end, what grows is followed. ``_reveal``: a card that
        # holds the turn waits for them, it is brought into view whatever ``_stick`` says, until they scroll.
        self._stick = True
        self._moving = False  # the bar is moved by this thread, not by the user
        self._reveal: Optional[QWidget] = None
        bar = self.verticalScrollBar()
        bar.valueChanged.connect(self._on_scrolled)
        bar.rangeChanged.connect(self._on_range)
        bar.actionTriggered.connect(self._on_user_action)
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.dataChanged.connect(self._clean_clipboard)
        self.refresh_look()

    # --- what the panel asks ---------------------------------------------------------

    def refresh_look(self) -> None:
        palette = self._palette_of()
        sheet = (
            f"QScrollArea#scrollArea_agent_thread {{ background: {palette['fm_list']}; border: 1px solid "
            f"{palette['fm_group_border']}; border-radius: 6px; }}"
            # The frame alone paints the background: a viewport or a content with one of its own is a square laid
            # over the rounded corners.
            " QScrollArea#scrollArea_agent_thread > QWidget#qt_scrollarea_viewport,"
            " QWidget#widget_agent_thread { background: transparent; }"
            " QWidget#widget_agent_thread QLabel { padding: 0px; }")
        _sheet(self, sheet)
        dark = self._is_dark()
        for item in self._items:
            if item.look is not None:
                try:
                    item.look(palette, dark)
                except RuntimeError:  # dropped meanwhile
                    pass
        _sheet(self._hint, look_of.text("consequence", palette))

    def is_empty(self) -> bool:
        return not self._items

    def toPlainText(self) -> str:  # noqa: N802 - the name of the QTextEdit it replaced
        return "\n".join(item.plain for item in self._items)

    def clear(self) -> None:
        for item in self._items:
            self._drop(item.widget)
        self._items = []
        self._answer_timer.stop()
        self._answer = None
        self._answer_raw = ""
        self._step_cards = []
        self._stick = True
        self._reveal = None
        self._fit_timer.start()

    def end_answer(self) -> None:
        if self._answer_timer.isActive():  # the answer as it ended, before what follows it
            self._show_answer()
        self._answer = None
        self._answer_raw = ""

    def add_user(self, text: str) -> None:
        row = QWidget(self._content)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch(1)
        bubble = _plain_label(text, row)
        bubble.setObjectName("label_agent_request")
        bubble.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        def look(palette: dict, _dark: bool) -> None:
            _sheet(bubble, look_of.bubble(palette))
        layout.addWidget(bubble)
        self._fit_bubble(bubble)
        self._step_cards = []  # a new turn: the cards of the previous one are no longer its last step
        self._refresh_undo()
        for item in self._items:  # the proposals were about the map as the last request left it
            if item.kind == "proposals":
                item.widget.set_folded(True)
        # The user just acted: they want to see what follows, wherever the view was.
        self._append(_Item(row, text, "user", look), to_end=True)
        self.end_answer()

    def begin_step(self) -> None:
        """A change made outside a turn of the chat (a settings card applied, a panel made from the gallery) starts a step of its own."""
        self._step_cards = []
        self._refresh_undo()

    def add_card(self, text: str, succeeded: bool, detail: str, count: str, strong: Sequence[str] = (),
                 undone: bool = False) -> ChangeCard:
        try:
            layers = tuple(self.layer_references())
        except Exception:
            layers = ()
        card = ChangeCard(text, succeeded, detail, count, self._palette_of(), self._is_dark(), self._on_undo,
                          self._content, strong, self._on_compare, layers)
        undone = bool(undone) and succeeded  # a card restored from a turn undone: nothing of it to undo again
        if succeeded and not undone:
            self._step_cards.append(card)
        mark = "↶" if undone else "✓" if succeeded else "✗"
        plain = f"{mark} {text}" + (f"  ·  {count}" if count else "") + (f"\n   {detail}" if detail else "")
        card.set_undone(undone)
        item = _Item(card, plain, "card", card.restyle)
        item.layers, item.names = layers, ()
        card._title.linkActivated.connect(lambda link: self._layer_clicked(link, (), layers))
        card._title.linkHovered.connect(lambda link: self._link_hovered(link, item))
        self._append(item)
        self._refresh_undo()
        self.end_answer()
        return card

    def add_chart(self, title: str, svg: str, caption: str, on_save: Optional[Callable[[str], None]] = None,
                  on_layout: Optional[Callable[[QWidget], None]] = None) -> ChartCard:
        """A chart the agent drew, in a card of its own."""
        card = ChartCard(title, svg, caption, self._palette_of(), self._is_dark(), self._content, on_save, on_layout)
        self._append(_Item(card, "▦ " + (title or _tr("Chart")) + (f"\n   {caption}" if caption else ""), "chart",
                           card.restyle))
        self.end_answer()
        return card

    def add_code(self, title: str, kind: str, summary: str, code: str, outline: Sequence[Any],
                 on_install: Optional[Callable[[], None]], on_save: Callable[[], None],
                 on_copy: Callable[[], None]) -> "CodeCard":
        """A script or a Processing model the agent wrote, in a card of its own (returned: it shows the install)."""
        from .agent_code import CodeCard, kind_words  # imported here: that module imports this one
        card = CodeCard(title, kind, summary, code, outline, self._palette_of(), self._is_dark(), self._content,
                        on_install, on_save, on_copy)
        self._append(_Item(card, f"</> {title} ({kind_words(kind)})", "code", card.restyle))
        self.end_answer()
        return card

    def add_note(self, text: str) -> None:
        label = _plain_label(text, self._content)
        self._append(_Item(label, text, "note",
                           lambda palette, _dark: _sheet(label, f"font-size: 12px; color: {palette['fm_text_muted']};")))
        self.end_answer()

    def add_error(self, title: str, detail: str, action: str = "", on_action: Optional[Callable[[], None]] = None,
                  second: str = "", on_second: Optional[Callable[[], None]] = None) -> None:
        """A request that failed (level ERROR): what went wrong, what to do, and the way out in the card itself: a neutral
        button for the action that can work, a link for the second (the settings)."""
        card = QFrame(self._content)
        card.setObjectName("frame_agent_error")
        mark = _plain_label("!", card, wrap=False)
        mark.setObjectName("label_agent_error_mark")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFixedSize(18, 18)
        heading = _plain_label(title, card)
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(look_of.GAP)
        column.addWidget(heading)
        text = None
        if detail:
            text = _plain_label(detail, card)
            column.addWidget(text)
        button = link = None
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(look_of.INSET + look_of.GAP)
        if action and on_action is not None:
            button = ElidedButton(action, card)
            button.setObjectName("pushButton_agent_error_action")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(on_action)
            actions.addWidget(button)
        if second and on_second is not None:
            link = ElidedButton(second, card)
            link.setObjectName("pushButton_agent_error_second")
            link.setFlat(True)
            link.setCursor(Qt.CursorShape.PointingHandCursor)
            link.clicked.connect(on_second)
            actions.addWidget(link)
        actions.addStretch(1)
        column.addLayout(actions)
        row = QHBoxLayout(card)
        row.setContentsMargins(look_of.INSET, look_of.INSET, look_of.INSET, look_of.INSET)
        row.setSpacing(look_of.INSET)
        row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(column, 1)

        def look(palette: dict, dark: bool) -> None:
            _sheet(card, look_of.frame(look_of.ERROR, "frame_agent_error", palette, dark))
            _sheet(mark, f"QLabel#label_agent_error_mark {{ color: {palette['fm_danger']}; border: 2px solid"
                         f" {palette['fm_danger']}; border-radius: 9px; font-weight: 700; font-size: 11px; padding: 0; }}")
            _sheet(heading, look_of.text("title", palette, dark, look_of.ERROR))
            if text is not None:
                _sheet(text, look_of.text("body", palette, dark))
            if button is not None:
                _sheet(button, look_of.button(look_of.NEUTRAL, palette, dark, danger=True))
            if link is not None:
                _sheet(link, look_of.button(look_of.LINK, palette, dark))
        plain = f"! {title}" + (f"\n   {detail}" if detail else "")
        self._append(_Item(card, plain, "error", look))
        self.end_answer()

    def add_proposals(self, texts: dict, items: Sequence, *, guidance=None, refresh=None) -> ProposalStrip:
        """What the agent offers after a request, in one strip (ProposalStrip), folded to its heading when the thread is
        too short to hold it beside the end of the answer (a dock squeezed to a few lines)."""
        strip = ProposalStrip(texts, items, self._palette_of(), self._is_dark(), self._content,
                              guidance=guidance, refresh=refresh)
        strip.toggle.toggled.connect(lambda _opened: self._fit_timer.start())
        if self.viewport().height() < PROPOSALS_MIN_VIEW:
            strip.set_folded(True)
        plain = "\n".join([labelled(texts['heading'], texts['note']), *(f"→ {item[0]}" for item in items)])
        item = _Item(strip, plain, "proposals", strip.restyle)
        strip.dismiss.clicked.connect(lambda: self._remove(item))
        self._append(item)
        self.end_answer()
        return strip

    def _remove(self, item: "_Item") -> None:
        """A line the user hid (the proposals): out of the thread and of its text."""
        if item in self._items:
            self._items.remove(item)
            self._drop(item.widget)
            self._fit_timer.start()

    def add_settings_card(self, texts: dict, lines: Sequence[str], reason: str, offer: bool = False) -> "SettingsCard":
        """A change of the settings asked in the thread (SettingsCard); the caller waits for ``answered``. ``offer``: an
        offer of the panel (the sources to start with), not a question of the agent that holds its turn."""
        card = SettingsCard(texts, lines, reason, self._content, offer)
        plain = "\n".join([texts["heading"], *(f"   {line}" for line in lines)] + ([f"   {reason}"] if reason else []))
        self._append(_Item(card, plain, "settings", card.restyle))
        self.end_answer()
        return card

    def add_panels_card(self, texts: dict, proposals) -> "PanelsCard":
        """Custom panels proposed for the project, to create (PanelsCard); the caller listens to its signals."""
        card = PanelsCard(texts, proposals, self._content)
        plain = "\n".join([texts["heading"], *("   " + labelled(title, reason) for title, reason, _widgets in proposals)])
        self._append(_Item(card, plain, "panels", card.restyle))
        self.end_answer()
        return card

    def add_memory_card(self, texts: dict, text: str, editable: bool, buttons, notes=()) -> "MemoryCard":
        """A note proposed to keep from one project to the next, or to forget (MemoryCard)."""
        card = MemoryCard(texts, text, editable, buttons, notes, self._content)
        self._append(_Item(card, "\n".join([texts["heading"], f"   {text}"]), "memory", card.restyle))
        self.end_answer()
        return card

    def add_question_card(self, texts: dict, questions, free_other: bool = True) -> "QuestionCard":
        """The questions of ask_user in the thread (QuestionCard); the caller waits for ``answered``/``declined``,
        and the transcription keeps the questions with what was chosen."""
        card = QuestionCard(texts, questions, self._content, free_other=free_other)
        plain = "\n".join(f"? {question.question}" for question in questions)
        item = _Item(card, plain, "questions", card.restyle)
        card.answered.connect(lambda _chosen: self._close_question_item(item, card))
        card.declined.connect(lambda: self._close_question_item(item, card))
        self._append(item, reveal=True)  # the turn waits for the answer
        self.end_answer()
        return card

    def add_confirm_card(self, texts: dict, text: str, with_conversation: bool) -> "ConfirmCard":
        """A question of the permissions in the thread (ConfirmCard); the caller waits for ``answered``, and the
        transcription keeps the question with its answer."""
        card = ConfirmCard(texts, text, with_conversation, self._content)
        QTimer.singleShot(0, card.take_focus)  # once it is laid out and shown
        # How reversible the call is has a line of its own on the card: the text copied from the thread says it too.
        reversibility = str(texts.get("reversibility") or "")
        plain = f"? {text}" + (f"\n   {reversibility}" if reversibility and reversibility not in text else "")
        item = _Item(card, plain, "confirm", card.restyle)
        card.finished.connect(lambda _answer: setattr(item, "plain", f"{item.plain}\n   {card.result.text()}"))
        self._append(item, reveal=True)  # the turn waits for the answer
        self.end_answer()
        return card

    @staticmethod
    def _close_question_item(item: "_Item", card: "QuestionCard") -> None:
        item.plain += "".join(f"\n   {line}" for line in card.summary_lines())

    def add_link(self, label: str, on_click: Callable[[], None], tooltip: str = "") -> None:
        """A button of the agent that takes the user somewhere (a tab of the settings, a setting); ``tooltip``: what a
        click sends or does, when the label says less."""
        row = QWidget(self._content)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        button = ElidedButton(label, row)
        button.setObjectName("pushButton_agent_link")
        if tooltip:
            button.setToolTip(plain_tooltip(tooltip))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(on_click)
        layout.addWidget(button)
        layout.addStretch(1)

        def look(palette: dict, _dark: bool) -> None:
            _sheet(button, f"QPushButton#pushButton_agent_link {{ font-size: 12px; font-weight: 500; padding: 4px 12px;"
                           f" border: 1px solid {palette['fm_accent']}; border-radius: 6px;"
                           f" background: {palette['fm_list']}; color: {palette['fm_accent']}; }}")
        self._append(_Item(row, f"→ {label}", "link", look))
        self.end_answer()

    def set_hint(self, text: str, tooltip: str = "") -> None:
        """A muted line at the foot of the thread (while the agent works: the next request can be typed); ``tooltip``:
        the whole of it for who wants more than the line says."""
        self._hint.setText(text)
        self._hint.setToolTip(plain_tooltip(tooltip))
        self._hint.setAccessibleDescription(tooltip)
        _sheet(self._hint, look_of.text("consequence", self._palette_of()))
        self._hint.setVisible(bool(text))
        self._fit_timer.start()

    def add_output(self, path: str, name: str, is_dir: bool = False) -> None:
        """A generated output, with a direct open action and its containing folder."""
        import os
        row = QWidget(self._content)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        opened = ElidedButton(name, row)
        opened.setObjectName('pushButton_agent_output')
        opened.setToolTip(plain_tooltip((_tr('Open folder: {}') if is_dir else _tr('Open file: {}')).format(path)))
        opened.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon if is_dir
                                                 else QStyle.StandardPixmap.SP_FileIcon))
        opened.clicked.connect(lambda: self.on_file(path) if self.on_file else None)
        layout.addWidget(opened, 1)
        buttons = [opened]
        if not is_dir:
            folder = ElidedButton(_tr('Open folder'), row)
            folder.setObjectName('pushButton_agent_output_folder')
            folder.setToolTip(plain_tooltip(os.path.dirname(path)))
            folder.clicked.connect(lambda: self.on_file(os.path.dirname(path)) if self.on_file else None)
            layout.addWidget(folder)
            buttons.append(folder)

        def look(palette: dict, _dark: bool):
            for button in buttons:
                button.setFlat(True)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                _sheet(button, f"QPushButton {{ color: {palette['fm_accent']}; background: transparent;"
                               f" border: none; padding: 3px 0; text-align: left; font-size: {look_of.FONT_BODY}px; }}"
                               " QPushButton:hover { text-decoration: underline; }")
        self._append(_Item(row, name, 'output', look))
        self.end_answer()

    def add_text(self, text: str) -> None:
        """More of the answer being written: one label per answer, its Markdown marks taken out.

        Drawn a moment later with the fragments that came meanwhile: within ANSWER_DELAY_MS, more as it grows (a
        tenth of a second for 4 000 characters, 0.3 s for 12 000), so that the panel keeps answering; at once when the
        answer ends.
        """
        self._answer_raw += text
        if self._answer is None:
            label = QLabel(self._content)
            label.setWordWrap(True)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            label.setMinimumWidth(0)
            # Rich text whose only markup is ours (agent_markdown): every character the model wrote is escaped.
            label.setTextFormat(Qt.TextFormat.RichText)
            label.setOpenExternalLinks(False)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                          | Qt.TextInteractionFlag.LinksAccessibleByMouse
                                          | Qt.TextInteractionFlag.TextSelectableByKeyboard
                                          | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
            label.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            item = _Item(label, "", "text")
            try:
                item.names = tuple(self.layer_names())  # type: ignore[attr-defined]
                item.layers = tuple(self.layer_references())  # type: ignore[attr-defined]
                item.files = tuple(self.file_references())  # type: ignore[attr-defined]
            except Exception:  # a project closing: no link this time
                item.names = ()  # type: ignore[attr-defined]
                item.layers = ()  # type: ignore[attr-defined]
                item.files = ()  # type: ignore[attr-defined]
            label.linkActivated.connect(lambda link, shown=item: self._layer_clicked(link, shown.names, shown.layers,
                                                                                   shown.files, shown.plain))
            label.linkHovered.connect(lambda link, shown=item: self._link_hovered(link, shown))

            def look(palette: dict, _dark: bool, shown=item) -> None:
                _sheet(shown.widget, f"font-size: {look_of.FONT_CONVERSATION}px; color: {palette['fm_text']};")
                if shown.plain:  # its links and its code take the colors of the theme
                    self._render_answer(shown)

            item.look = look
            self._answer = item
            self._append(self._answer)
        self._answer.plain = self._answer_raw
        if not self._answer_timer.isActive():
            self._answer_timer.start(max(ANSWER_DELAY_MS, len(self._answer_raw) // ANSWER_CHARS_PER_MS))

    def _show_answer(self) -> None:
        self._answer_timer.stop()
        self._render_answer(self._answer)
        self._fit_timer.start()
        self._follow_end()  # only if the view is at the end (_settle_view)

    def _render_answer(self, item: _Item) -> None:
        """An answer drawn from its Markdown: bold, lists, code, tables, the names of the layers as links."""
        palette = self._palette_of()
        colors = {"accent": palette["fm_accent"], "code_bg": palette["fm_group"], "rule": palette["fm_group_border"],
                  "muted": palette['fm_text_muted'], "table_header": palette['fm_group'], "table_alt": palette['fm_group']}
        margins = self._layout.contentsMargins()
        width = max(120, self.viewport().width() - margins.left() - margins.right())
        try:
            try:
                shown = answer_html(item.plain.strip("\n"), getattr(item, "names", ()), colors, breakable,
                                    layers=getattr(item, 'layers', ()), files=getattr(item, 'files', ()), width=width,
                                    code_labels=(_tr("Copy"), _tr("Save as…")))
            except RecursionError:  # never expected (MAX_DEPTH): the answer is shown whole, as plain text
                shown = f'<p style="white-space: pre-wrap;">{html.escape(breakable(item.plain))}</p>'
            item.widget.setText(shown)
            item.markdown_columns = table_columns(width)
        except RuntimeError:  # cleared meanwhile
            pass

    def _layer_clicked(self, link: str, names: Sequence[str], layers: Sequence[LayerReference] = (),
                       files: Sequence[FileReference] = (), answer: str = '') -> None:
        if link.startswith(CODE_SCHEME):
            self._code_clicked(link, answer)
            return
        reference = layer_reference(link, layers)
        file = file_reference(link, files)
        target = reference.layer_id if reference is not None else (layer_of_link(link, names) if not layers else '')
        if target and self.on_layer is not None:
            self.on_layer(target)
        elif file is not None and self.on_file is not None:
            self.on_file(file.path)
        elif web_url(link):
            self.on_web(link)

    def _code_clicked(self, link: str, answer: str) -> None:
        """Copy or Save as of a code block: only ``fm-code:copy:<n>`` / ``fm-code:save:<n>``, n a block of the answer."""
        match = _CODE_LINK.fullmatch(link)
        blocks = code_blocks(answer.strip("\n")) if match and self.on_code is not None else []
        number = int(match[2]) if match else -1
        if 0 <= number < len(blocks):
            language, code = blocks[number]
            self.on_code(match[1], language, code)

    def _link_hovered(self, link: str, item: _Item) -> None:
        match = _CODE_LINK.fullmatch(link)
        if match:
            item.widget.setToolTip(plain_tooltip(_tr("Copy the code") if match[1] == "copy" else
                                                 _tr("Save the code in a file")))
            return
        reference = layer_reference(link, getattr(item, 'layers', ()))
        file = file_reference(link, getattr(item, 'files', ()))
        if reference is not None:
            text = _tr("Show in the Layers panel: {}").format(reference.name)
            if reference.group:
                text += '\n' + reference.group
        elif file is not None:
            text = (_tr('Open folder: {}') if file.is_dir else _tr('Open file: {}')).format(file.path)
        elif web_url(link):
            text = _tr("Open in browser: {}").format(link)
        else:
            name = layer_of_link(link, getattr(item, 'names', ()))
            text = _tr("Show in the Layers panel: {}").format(name) if name else ''
        item.widget.setToolTip(plain_tooltip(text))

    @staticmethod
    def _open_web(link: str) -> None:
        from qgis.PyQt.QtCore import QUrl
        from qgis.PyQt.QtGui import QDesktopServices
        if web_url(link):
            QDesktopServices.openUrl(QUrl(link))

    def add_step(self, text: str) -> None:
        """A step of the running request; the previous one is marked done. A mark in a column of its own, so a long step
        wraps under its words, not under its mark."""
        self.finish_steps()
        row = QWidget(self._content)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(look_of.GAP)
        mark = QLabel("\u25cc", row)
        mark.setFixedWidth(14)
        mark.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        label = _plain_label(f"{text}\u2026", row)  # breakable, as every wrapped label
        layout.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(label, 1)
        item = _Item(row, "", "step")
        item.step_text = text  # type: ignore[attr-defined]
        item.mark, item.label = mark, label  # type: ignore[attr-defined]
        item.started = time.monotonic()  # type: ignore[attr-defined]
        item.look = lambda palette, dark: self._look_step(item, palette, dark)
        self._append(item)

    def _look_step(self, item: _Item, palette: dict, dark: bool) -> None:
        mark, label = item.mark, item.label  # type: ignore[attr-defined]
        if item.kind == "step":
            _sheet(mark, f"font-size: {look_of.FONT_BODY}px; color: {palette['fm_accent']};")
            _sheet(label, f"font-size: {look_of.FONT_BODY}px; color: {palette['fm_accent']};")
            return
        succeeded = getattr(item, "step_ok", True)
        mark.setText("\u2713" if succeeded else "\u2717")
        label.setText(breakable(getattr(item, "step_text", "")))
        _sheet(mark, f"font-size: {look_of.FONT_BODY}px; color: "
                     f"{look_of.done_color(palette) if succeeded else palette['fm_danger']};")
        _sheet(label, f"font-size: {look_of.FONT_BODY}px; color: {palette['fm_text_muted']};")

    def finish_steps(self, succeeded: bool = True) -> None:
        palette, dark = self._palette_of(), self._is_dark()
        for item in self._items:
            if item.kind == "step":
                item.kind = "step_done"
                item.step_ok = succeeded  # type: ignore[attr-defined]
                self._look_step(item, palette, dark)

    def clear_steps(self) -> None:
        """The request is over: its steps fold into one line above them, which opens them again.

        They were taken out of the thread until 2026-11-24: what the agent did to reach its answer was gone with
        them, and only its cards and its answer said it. Folded, they leave the cards and the answer in view.
        """
        steps = [item for item in self._items if item.kind in ("step", "step_done")]
        if not steps:
            return
        self.finish_steps()  # the one still running is done: the request is over
        failed = any(not getattr(item, "step_ok", True) for item in steps)
        seconds = max(0.0, time.monotonic() - getattr(steps[0], "started", time.monotonic()))
        for item in steps:
            item.kind = "step_kept"
            item.widget.setVisible(False)
        button = QPushButton(self._content)
        button.setObjectName("pushButton_agent_steps")
        button.setFlat(True)
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        words = steps_summary(len(steps), seconds, failed)

        def show(opened: bool) -> None:
            button.setText(("▾  " if opened else "▸  ") + words)
            for step in steps:
                try:
                    step.widget.setVisible(opened)
                except RuntimeError:  # cleared meanwhile
                    pass
            self._fit_timer.start()

        def look(palette: dict, dark: bool) -> None:
            color = palette["fm_danger"] if failed else palette["fm_text_muted"]
            _sheet(button, f"QPushButton#pushButton_agent_steps {{ font-size: 12px; text-align: left; border: none;"
                           f" background: transparent; padding: 0; color: {color}; }}"
                           f"QPushButton#pushButton_agent_steps:hover {{ color: {palette['fm_accent']}; }}")

        button.toggled.connect(show)
        show(False)
        summary = _Item(button, "", "steps", look)
        look(self._palette_of(), self._is_dark())
        self._items.insert(self._items.index(steps[0]), summary)
        self._layout.insertWidget(self._layout.indexOf(steps[0].widget), button)
        self._fit_timer.start()

    def set_undo_possible(self, possible: bool) -> bool:
        """Undo on the cards of the last step; False when no card can offer it."""
        self._undo_possible = possible
        self._refresh_undo()
        return bool(possible and self._undo_card() is not None)

    def _undo_card(self) -> Optional[ChangeCard]:
        """The card of the last step that carries its Undo: the last one not undone (the history can undo the later
        cards of a step only); None when the step has none."""
        return next((card for card in reversed(self._step_cards) if not card.undone), None)

    def compare_cards(self) -> List[ChangeCard]:
        """The cards that know their step of the history (``ChangeCard.compare_key``)."""
        return [item.widget for item in self._items
                if isinstance(item.widget, ChangeCard) and item.widget.compare_key is not None]

    def set_compare_possible(self, possible: bool) -> None:
        """Compare on the cards whose step is on the map (``ChangeCard.set_compare``), or on none of them."""
        self._compare_possible = bool(possible)
        self.refresh_compare()

    def refresh_compare(self) -> None:
        for card in self.compare_cards():
            try:
                card.compare_button.setVisible(self._compare_possible and card.compare_available and not card.undone)
            except RuntimeError:  # cleared meanwhile
                pass

    # --- inside ------------------------------------------------------------------

    @staticmethod
    def _drop(widget: QWidget) -> None:
        """Out of the thread at once (``deleteLater`` alone leaves it a child until the next event loop turn)."""
        widget.hide()
        widget.setParent(None)
        widget.deleteLater()

    def _refresh_undo(self) -> None:
        for item in self._items:
            if isinstance(item.widget, ChangeCard):
                item.widget.undo_button.setVisible(False)
        # One Undo for the step, on its last card: every card of a step took the same one (it undoes the step).
        card = self._undo_card()
        if card is not None:
            try:
                card.undo_button.setVisible(self._undo_possible)
            except RuntimeError:  # cleared meanwhile
                pass

    def _append(self, item: _Item, reveal: bool = False, to_end: bool = False) -> None:
        """Add a line at the foot of the thread.

        What arrives follows the view only when the user is at the end (``_stick``): a user who went up to read
        keeps their place. Two things bring the view to them whatever it was: ``reveal``, a card that holds the turn
        until they answer, and ``to_end``, the request they have just sent.
        """
        if reveal:
            self._reveal = item.widget
        elif to_end:
            self._reveal = None
            self._stick = True
        self._items.append(item)
        if item.look is not None:
            item.look(self._palette_of(), self._is_dark())
        self._layout.insertWidget(self._layout.count() - 2, item.widget)  # above the stretch and the hint
        item.widget.ensurePolished()
        self._fit_timer.start()
        self._follow_end()

    def _fit_height(self) -> None:
        """Room for every wrapped line at the width the thread has now."""
        layout = self._content.layout()
        layout.invalidate()
        width = self.viewport().width()
        margins = self._layout.contentsMargins()
        columns = table_columns(max(120, width - margins.left() - margins.right()))
        for item in self._items:
            if item.kind == 'text' and '|' in item.plain and getattr(item, 'markdown_columns', None) != columns:
                self._render_answer(item)
        self._content.setMinimumHeight(layout.heightForWidth(width) if layout.hasHeightForWidth() else 0)
        self._follow_end()

    def _at_end(self) -> bool:
        bar = self.verticalScrollBar()
        return bar.value() >= bar.maximum() - 4

    def _on_scrolled(self, _value: int) -> None:
        """The bar moved: where it stops is where the user is, unless this thread moved it."""
        if not self._moving:
            self._stick = self._at_end()

    def _on_user_action(self, _action: int) -> None:
        """The user scrolls (wheel, keys, bar): the view is theirs, a card that waits no longer pulls it."""
        self._reveal = None

    def _on_range(self, _minimum: int, _maximum: int) -> None:
        """The thread got taller or shorter, a moment after the line that did it."""
        self._follow_end()

    def _follow_end(self) -> None:
        """Ask for the view to be settled once the thread is laid out (``_settle_view``)."""
        self._end_timer.start()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        self._fit_timer.start()  # a thread that grew while hidden settles its view when it shows

    def _settle_view(self) -> None:
        """Bring a card that waits into view, else follow the end when the user is there; else leave the view.

        Folded or hidden (the section closed, the dock hidden): nothing is moved, the next resize or show settles
        it; the card that waits is still pending then.
        """
        if not self.isVisible():
            return
        card = self._reveal
        try:
            if card is not None and getattr(card, "done", False):
                # Answered: they acted, they want to see what follows.
                self._reveal = card = None
                self._stick = True
            if self._fit_timer.isActive():  # the height of what was added is fitted before the view is read
                self._fit_timer.stop()
                self._fit_height()
            self._moving = True
            try:
                if card is not None:
                    self._scroll_to_card(card)
                elif self._stick:
                    self._scroll_to_end()
            finally:
                self._moving = False
            if card is not None or self._stick:
                self._stick = self._at_end()
        except RuntimeError:  # the card or the thread went away meanwhile
            self._reveal = None

    def _scroll_to_end(self) -> None:
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _scroll_to_card(self, card: QWidget) -> None:
        """The whole card in the area, with the margin of the thread around it; its top when it is taller."""
        self._content.layout().activate()
        bar = self.verticalScrollBar()
        margin = self._layout.contentsMargins().bottom()
        top = card.mapTo(self._content, QPoint(0, 0)).y()
        bottom = top + card.height()
        area = self.viewport().height()
        value = bar.value()
        if bottom - top + 2 * margin > area:  # taller than the area: its top, which says what is asked
            if not value <= top < value + area:
                bar.setValue(top - margin)
        elif top - margin < value:
            bar.setValue(top - margin)
        elif bottom + margin > value + area:
            bar.setValue(bottom + margin - area)

    def _clean_clipboard(self) -> None:
        """Text copied from the thread without the places to wrap its long words (ZWSP): a path pasted elsewhere
        must be the path. Only a copy of a selection of this thread is changed: a text of another origin keeps its
        ZWSP. A QLabel gives its line breaks as U+2029 in ``selectedText()`` and as ``\\n`` on the clipboard."""
        try:
            # Looked at before the clipboard is read: it changes at every copy, anywhere on the desktop, and reading
            # it is synchronous (under X11 an owner that does not answer blocks QGIS).
            selected = [label for label in self._content.findChildren(QLabel) if label.hasSelectedText()]
            clipboard = QApplication.clipboard() if selected else None
            text = clipboard.text() if clipboard is not None else ""
            if ZWSP not in text:
                return
            copied = _as_copied(text)
            for label in selected:
                if _as_copied(label.selectedText()) == copied:
                    clipboard.setText(text.replace(ZWSP, ""))
                    return
        except RuntimeError:  # the thread went away
            pass

    def _fit_bubble(self, bubble: QLabel) -> None:
        bubble.setMaximumWidth(max(80, int(self.viewport().width() * BUBBLE_SHARE)))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._fit_timer.start()
        for item in self._items:
            if item.kind == "user":
                bubble = item.widget.findChild(QLabel, "label_agent_request")
                if bubble is not None:
                    self._fit_bubble(bubble)
