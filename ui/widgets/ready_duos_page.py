# -*- coding: utf-8 -*-
"""« Add panels », the page of « Panels proposed for the project… » in the menu of « + » (the mockup of 16/12/2026,
named so on 22/12/2026): two or three duos read in the links of the project, one of them chosen, what stands above and
below in it, then « Add 6 panels », the number of panels Add makes. It covers the panels of the dock, under the row of
tabs, and leaves them as they are: a tab, Escape or its cross puts them back.

A link only guessed is written on its duo with a box left unticked: nothing is added to the project without it.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (QButtonGroup, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                                 QRadioButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ...core.modules.ready_duos import ABOVE
from . import placement_icons
from .wrapped_choice import WrappedRadioButton

NAME_MOST = 96  # px: the name of a duo beside what it holds; longer ones wrap


def _tr(text: str) -> str:
    return QCoreApplication.translate("ReadyDuos", text)


def _label(text: str, parent: QWidget, muted: bool = False, strong: bool = False) -> QLabel:
    label = QLabel(text, parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    if muted:
        label.setProperty("fm_muted", "true")
    if strong:
        label.setProperty("fm_strong", "true")
    return label


class OfferCard(QFrame):
    """One offer: its name, why it is offered, and once chosen what each of its duos holds."""

    chosen = pyqtSignal()
    changed = pyqtSignal()  # what « Add » would make
    native = ""  # what FILTERING does under its upper panel made above it; "" when it cannot stand for the lower one

    def __init__(self, name: str, why: str, duos: Sequence[Sequence[str]], link: str, parent: Any = None,
                 plain: Sequence[Sequence[str]] = ()) -> None:
        """``duos``: ``(name, above, below)`` of each. ``link``: the link to confirm, "" for none; ``plain``: the duos
        made while it is not confirmed, the only ones listed until its box is ticked."""
        super().__init__(parent)
        self.setObjectName("frame_duo_offer")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(8)
        self.radio = QRadioButton(self)
        self.radio.setAccessibleName(name)
        self.radio.setAccessibleDescription(why)
        row.addWidget(self.radio, 0, Qt.AlignmentFlag.AlignTop)
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        row.addLayout(column, 1)
        column.addWidget(_label(name, self, strong=True))
        column.addWidget(_label(why, self, muted=True))
        self.details = QWidget(self)
        grid = QGridLayout(self.details)
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(1, 1)
        self._linked, self._plain = bool(link), bool(plain)
        self._lines: List[Any] = []  # (the labels of a duo, whether it is one of the link)
        rank = 0
        for with_link, listed in ((True, duos), (False, plain if link else ())):
            for title, above, below in listed:
                named = _label(title, self.details, muted=True)
                named.setMaximumWidth(NAME_MOST)
                named.setMinimumWidth(48)
                said = _label(above + "\n" + below, self.details)
                grid.addWidget(named, rank, 0, Qt.AlignmentFlag.AlignTop)
                grid.addWidget(said, rank, 1)
                self._lines.append(((named, said), with_link))
                rank += 1
        self.confirm = QCheckBox(_tr("Add this link to the project"), self.details)
        self.confirm.setObjectName("checkBox_duo_link")
        self.confirm.setVisible(bool(link))
        if link:
            grid.addWidget(_label(link, self.details), rank, 0, 1, 2)
            grid.addWidget(self.confirm, rank + 1, 0, 1, 2)
            grid.addWidget(_label(_tr("Unticked, the duo keeps to its own layer."), self.details, muted=True),
                           rank + 2, 0, 1, 2)
            self.confirm.toggled.connect(self._on_confirmed)
        self._on_confirmed(False)
        column.addWidget(self.details)
        self.details.hide()
        self.radio.toggled.connect(self._on_toggled)

    def addable(self) -> bool:
        """Whether « Add » has something to make: without the link, only what the layer says by itself."""
        return not self._linked or self._plain or self.confirm.isChecked()

    def _on_confirmed(self, confirmed: bool) -> None:
        for labels, with_link in self._lines:
            for label in labels:
                label.setVisible(with_link == (confirmed or not self._linked))
        self.changed.emit()

    def _on_toggled(self, on: bool) -> None:
        self.details.setVisible(on)
        self.setProperty("fm_on", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        if on:
            self.chosen.emit()

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        point = event.position().toPoint() if hasattr(event, "position") else event.pos()  # Qt 6, then Qt 5
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(point):
            self.radio.setChecked(True)
            self.radio.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mouseReleaseEvent(event)


class ReadyDuosPage(QFrame):
    """The page, over the panels of ``host``, from under ``row`` to the bottom."""

    added = pyqtSignal(int, bool)  # the offer, whether its link is confirmed
    to_agent = pyqtSignal()
    closed = pyqtSignal()

    def __init__(self, host: QWidget, row: QWidget) -> None:
        super().__init__(host)
        self.setObjectName("frame_ready_duos")
        self._host, self._under = host, row
        # How many panels Add makes of an offer: (its rank, its link confirmed, the form) -> panels; None: not said
        self.counter: Optional[Callable[[int, bool, str], int]] = None
        self.cards: List[OfferCard] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setObjectName("scroll_ready_duos")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        self._body = QWidget(scroll)
        self._body.setObjectName("widget_ready_duos")
        scroll.setWidget(self._body)
        column = QVBoxLayout(self._body)
        column.setContentsMargins(12, 8, 12, 12)
        column.setSpacing(10)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        title = _label(_tr("Add panels"), self._body, strong=True)
        title.setObjectName("label_ready_duos_title")
        head.addWidget(title, 1)
        self.cross = QPushButton("×", self._body)
        self.cross.setObjectName("pushButton_ready_duos_close")
        self.cross.setFixedSize(24, 24)
        self.cross.setToolTip(_tr("Back to the panels"))
        self.cross.setAccessibleName(self.cross.toolTip())
        self.cross.clicked.connect(lambda _checked=False: self.close_page())
        head.addWidget(self.cross)
        column.addLayout(head)
        self.intro = _label("", self._body)
        column.addWidget(self.intro)
        self._group = QButtonGroup(self)
        self._offers = QVBoxLayout()
        self._offers.setContentsMargins(0, 0, 0, 0)
        self._offers.setSpacing(8)
        column.addLayout(self._offers)
        # What the panels of the duo chosen are made as (``set_forms``): together, each on its own, or one panel
        self.forms: List[QRadioButton] = []
        self.unavailable: Dict[str, str] = {}  # a form that cannot be chosen now -> why, said in its tip
        self._forms = QButtonGroup(self)
        self._form_lines = QVBoxLayout()
        self._form_lines.setContentsMargins(0, 0, 0, 0)
        self._form_lines.setSpacing(4)
        column.addLayout(self._form_lines)
        self._form_picked = False  # a form clicked stays, whatever the offer chosen after
        # What FILTERING does under the panel, while « Above FILTERING » is the form
        self.form_note = _label("", self._body, muted=True)
        self.form_note.setObjectName("label_ready_duos_form_note")
        self.form_note.hide()
        column.addWidget(self.form_note)
        self.add = QPushButton(_tr("Add"), self._body)
        self.add.setObjectName("pushButton_ready_duos_add")
        self.add.setProperty("fm_main", "true")
        self.add.clicked.connect(lambda _checked=False: self._on_add())
        column.addWidget(self.add, 0, Qt.AlignmentFlag.AlignLeft)
        self.notice = _label("", self._body)
        self.notice.setObjectName("label_ready_duos_notice")
        self.notice.hide()
        column.addWidget(self.notice)
        line = QFrame(self._body)
        line.setObjectName("line_ready_duos")
        line.setFixedHeight(1)
        column.addWidget(line)
        # A panel built by hand is « Empty panel… » of the menu of « + » (22/12/2026): the agent stays here
        self.other = _label(_tr("Something else?"), self._body)
        self.other.setObjectName("label_ready_duos_other")
        column.addWidget(self.other)
        self.agent = QPushButton(_tr("Ask the agent"), self._body)
        self.agent.setObjectName("pushButton_ready_duos_agent")
        self.agent.clicked.connect(lambda _checked=False: self.to_agent.emit())
        self.agent.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        column.addWidget(self.agent, 0, Qt.AlignmentFlag.AlignLeft)
        column.addStretch(1)
        host.installEventFilter(self)
        row.installEventFilter(self)
        self.hide()

    # --- what it says -----------------------------------------------------------------------------------------

    def open_page(self, agent: bool) -> None:
        """Shown at once, the offers to come: reading the layers of a project takes a moment."""
        self._restyle()
        self.agent.setVisible(agent)
        self.other.setVisible(agent)  # the words that ask go with the only thing they offer
        self.set_offers((), reading=True)
        self._place()
        self.show()
        self.raise_()
        self.cross.setFocus(Qt.FocusReason.OtherFocusReason)

    def set_forms(self, forms: Sequence[Sequence[str]]) -> None:
        """``forms``: ``(key, words)`` of what « Add » makes of a duo, the first one chosen. Said once."""
        if self.forms:
            return
        for key, text in forms:
            # A long sentence wraps under itself and does not widen the dock: « Tableau de bord : sur la page de la
            # fenêtre des pannea » was read at 380 px (audit of 23/12/2026, B4)
            radio = WrappedRadioButton(text.replace("&", "&&"), self._body)
            radio.setObjectName("radioButton_ready_duos_form")
            radio.setProperty("fm_form", key)
            radio.setCursor(Qt.CursorShape.PointingHandCursor)
            if key in placement_icons.FORMS:  # drawn as in « Placement ▸ » of a panel (lot 3 of 21/12/2026)
                radio.setIcon(placement_icons.icon(placement_icons.FORMS[key], self._dark()))
                radio.setIconSize(placement_icons.SIZE)
            radio.clicked.connect(lambda _checked=False: self._form_clicked())
            radio.toggled.connect(lambda _on=False: self._say_form())
            radio.toggled.connect(lambda _on=False: self._can_add())  # the number of panels follows the form
            self._forms.addButton(radio)
            self._form_lines.addWidget(radio)
            self.forms.append(radio)
        self._fit_forms()

    def _form_clicked(self) -> None:
        self._form_picked = True

    def _native(self) -> str:
        """What FILTERING does under the upper panel of the offer chosen; "" when it cannot stand for its lower one."""
        return next((card.native for card in self.cards if card.radio.isChecked()), "")

    def set_unavailable(self, why: Dict[str, str]) -> None:
        """``why``: the forms that cannot be chosen now (``{form: the reason}``), greyed with the reason in their tip;
        those not named are free again."""
        self.unavailable = dict(why)
        self._fit_forms()

    def _fit_forms(self) -> None:
        """« Above FILTERING » is offered for the offer FILTERING can stand for, and is then the form checked, until
        the user clicks another one; the first form left otherwise. A form ``unavailable`` is greyed with its reason."""
        native = self._native()
        free = [radio for radio in self.forms if (radio.property("fm_form") != ABOVE or native)
                and not self.unavailable.get(str(radio.property("fm_form")))]
        for radio in self.forms:
            radio.setEnabled(radio in free)
            radio.setToolTip(self.unavailable.get(str(radio.property("fm_form")), ""))
        checked = next((radio for radio in self.forms if radio.isChecked()), None)
        if free and (checked not in free or not self._form_picked):
            free[0].setChecked(True)
        self._say_form()

    def _say_form(self) -> None:
        native = self._native() if self.form() == ABOVE else ""
        self.form_note.setText(native)
        self.form_note.setVisible(bool(native) and bool(self.cards))

    def form(self) -> str:
        """The key of the form chosen; "" when none was offered."""
        return next((str(radio.property("fm_form")) for radio in self.forms if radio.isChecked()), "")

    def set_offers(self, offers: Sequence[Sequence[Any]], reading: bool = False) -> None:
        """``offers``: ``(name, why, [(duo, above, below)], link to confirm, the duos without it)``, the first one
        chosen."""
        for card in self.cards:
            self._group.removeButton(card.radio)
            self._offers.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.cards = []
        self.say("")
        for name, why, duos, link, *plain in offers:
            card = OfferCard(name, why, duos, link, self._body, plain[0] if plain else ())
            card.native = str(plain[1]) if len(plain) > 1 else ""
            card.chosen.connect(lambda: self.say(""))
            card.chosen.connect(self._fit_forms)
            card.chosen.connect(self._can_add)
            card.changed.connect(self._can_add)
            self._group.addButton(card.radio)
            self._offers.addWidget(card)
            card.show()  # added to a page already shown
            self.cards.append(card)
        self.add.setVisible(bool(self.cards))
        for radio in self.forms:
            radio.setVisible(bool(self.cards))
        self.intro.setText(
            _tr("Reading the layers of the project…") if reading else
            _tr("Read in the links of the project. Above, what you choose; below, what filters.") if self.cards else
            _tr("No duo to offer: the layers of this project have no field to choose by nor to filter with, or their "
                "duos are already there."))
        if self.cards:
            self.cards[0].radio.setChecked(True)
            if self.isVisible():
                self.cards[0].radio.setFocus(Qt.FocusReason.OtherFocusReason)
        self._fit_forms()

    def say(self, text: str) -> None:
        """What went wrong, under Add; "" for nothing."""
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def close_page(self) -> None:
        if not self.isHidden():
            self.hide()
            self.closed.emit()

    def _can_add(self) -> None:
        """« Add » is on while the offer chosen has something to make: a link alone needs its box ticked. It says how
        many panels it makes, « Add 6 panels », « Add the panel » for one (C5 of the audit of 21/12/2026)."""
        rank = next((index for index, card in enumerate(self.cards) if card.radio.isChecked()), -1)
        self.add.setEnabled(rank >= 0 and self.cards[rank].addable())
        count = 0
        if rank >= 0 and self.counter is not None:
            try:
                count = int(self.counter(rank, self.cards[rank].confirm.isChecked(), self.form()))
            except Exception:  # noqa: BLE001 - a slot of Qt: the button says Add, as before
                count = 0
        self.add.setText(_tr("Add the panel") if count == 1 else _tr("Add {} panels").format(count) if count > 1
                         else _tr("Add"))

    def _on_add(self) -> None:
        rank = next((index for index, card in enumerate(self.cards) if card.radio.isChecked()), -1)
        if rank >= 0:
            self.added.emit(rank, self.cards[rank].confirm.isChecked())

    # --- where it stands ---------------------------------------------------------------------------------------

    def _place(self) -> None:
        top = self._under.mapTo(self._host, QPoint(0, self._under.height())).y()
        self.setGeometry(0, top, self._host.width(), max(0, self._host.height() - top))

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.LayoutRequest) and not self.isHidden():
            self._place()
        elif watched is self._under and event.type() == QEvent.Type.Hide and not self.isHidden() \
                and self._under.isHidden():
            self.close_page()  # the sections are listed another way
        return False

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if event.key() == Qt.Key.Key_Escape:
            self.close_page()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _dark(self) -> bool:
        from ..styles.mockup_design import plugin_is_dark
        return bool(plugin_is_dark(self._host))

    def _restyle(self) -> None:
        from ..styles.ready_duos_style import sheet
        self.setProperty("fm_own_style", True)
        dark = self._dark()
        self.setStyleSheet(sheet(dark))
        for radio in self.forms:  # the thumbnails in the colours of the dock, as the page
            form = str(radio.property("fm_form"))
            if form in placement_icons.FORMS:
                radio.setIcon(placement_icons.icon(placement_icons.FORMS[form], dark))
