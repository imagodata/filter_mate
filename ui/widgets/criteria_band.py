# -*- coding: utf-8 -*-
"""The band over the splitter: the criteria of the panels, each with its cross, and what they keep.

One line of criteria and one of figures, always both: the first choice does not move what is under the pointer. The
criteria without room are counted at the end, named in the tooltip.
"""
from __future__ import annotations

from typing import Any, List, Sequence, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout

HEIGHT = 62  # px, as the mockup; more with a larger font
CHIP_MOST = 170  # px: a criterion longer is elided
GAP = 4


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


class CriteriaBand(QFrame):
    dropped = pyqtSignal(str, str)  # the cross of a criterion: (panel, widget)
    cleared = pyqtSignal()

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setObjectName("frame_criteria_band")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(HEIGHT)
        self._said: Any = None
        self._chips: List[QPushButton] = []
        column = QVBoxLayout(self)
        column.setContentsMargins(8, 6, 6, 6)
        column.setSpacing(6)
        self._line = QHBoxLayout()
        self._line.setContentsMargins(0, 0, 0, 0)
        self._line.setSpacing(GAP)
        self._none = QLabel(_tr("No criterion"), self)
        self._none.setObjectName("label_criteria_none")
        self._none.setProperty("fm_muted", True)
        self._line.addWidget(self._none)
        self._more = QLabel(self)
        self._more.setObjectName("label_criteria_more")
        self._clear = QPushButton(_tr("Clear"), self)
        self._clear.setObjectName("pushButton_criteria_clear")
        self._clear.setProperty("fm_criterion", "true")
        self._clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear.setToolTip(_tr("Take back every choice of the panels"))
        self._clear.clicked.connect(lambda _checked=False: self.cleared.emit())
        self._line.addWidget(self._more)
        self._line.addWidget(self._clear)
        self._line.addStretch(1)
        column.addLayout(self._line)
        self.figures = QLabel(self)
        self.figures.setObjectName("label_criteria_figures")
        self.figures.setTextFormat(Qt.TextFormat.PlainText)
        self.figures.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        column.addWidget(self.figures)
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(0)
        self._fit_timer.timeout.connect(self._fit)

    def criteria(self) -> List[Tuple[str, str, str]]:
        return [item[:3] for item in self._said[0]] if self._said is not None else []

    def say(self, criteria: Sequence[Tuple[str, ...]], figures: str, busy: bool = False) -> bool:
        """``criteria``: ``(panel, widget, text, the name of the panel when its tab is not the one open)``. ``figures``: what they keep, "" when no layer tells. True when
        the band is shown for the first time, or takes another height."""
        said = (tuple(tuple(item) for item in criteria), figures, busy)
        if said == self._said:
            return False
        before, self._said = self._said, said
        if before is None or before[0] != said[0]:
            self._draw(said[0])
        for chip in self._chips:
            chip.setEnabled(not busy)
        self._clear.setEnabled(not busy)
        self.figures.setText(figures or ("" if said[0] else _tr("Nothing chosen: everything is shown")))
        self.figures.setToolTip(self.figures.text())
        return self._take_height() or before is None

    def _take_height(self) -> bool:
        """From the fonts alone, whatever is said: the first choice moves nothing under the pointer."""
        self._clear.ensurePolished()
        self.figures.ensurePolished()
        margins, spacing = self.layout().contentsMargins(), self.layout().spacing()
        height = max(HEIGHT, margins.top() + self._clear.sizeHint().height() + spacing
                     + self.figures.fontMetrics().height() + margins.bottom())
        if height == self.maximumHeight():
            return False
        self.setFixedHeight(height)
        return True

    def _draw(self, criteria: Sequence[Tuple[str, ...]]) -> None:
        for chip in self._chips:
            self._line.removeWidget(chip)
            chip.hide()
            chip.deleteLater()
        self._chips = []
        for index, (panel, widget, text, *elsewhere) in enumerate(criteria):
            chip = QPushButton(self)
            chip.setObjectName("pushButton_criterion")
            chip.setProperty("fm_criterion", "true")
            chip.setProperty("fm_text", text)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setToolTip(_tr("Take back: {criterion}").format(criterion=text) if not any(elsewhere) else _tr(
                "Take back: {criterion} (chosen in « {panel} »)").format(criterion=text, panel=elsewhere[0]))
            chip.setAccessibleName(chip.toolTip())
            chip.clicked.connect(lambda _checked=False, where=panel, which=widget: self.dropped.emit(where, which))
            self._line.insertWidget(index, chip)
            self._chips.append(chip)
        self._clear.setVisible(bool(criteria))
        self._none.setVisible(not criteria)
        self._fit()

    def _fit(self) -> None:
        """As many criteria as the line has room for, in their order; the others are counted."""
        clear = self._clear.sizeHint().width() + GAP
        margins = self.layout().contentsMargins()
        room = self.width() - margins.left() - margins.right() - clear
        left = []
        for index, chip in enumerate(self._chips):
            chip.ensurePolished()
            metrics = chip.fontMetrics()
            text = str(chip.property("fm_text"))
            frame = metrics.horizontalAdvance("  ×") + 20
            width = min(CHIP_MOST, metrics.horizontalAdvance(text) + 2 + frame)  # + 2: Qt elides at the integer advance
            kept = 0 if index == len(self._chips) - 1 else metrics.horizontalAdvance("+99") + GAP
            if left or (width > room - kept and index):
                left.append(text)
                chip.hide()
                continue
            width = max(40, min(width, room - kept))
            shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, width - frame)
            chip.setText(shown.replace("&", "&&") + "  ×")  # a lone & would make a shortcut and vanish
            chip.setFixedWidth(width)
            chip.show()
            room -= width + GAP
        self._more.setText(f"+{len(left)}" if left else "")
        self._more.setToolTip("\n".join(left))
        self._more.setVisible(bool(left))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._fit_timer.start()

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange) and hasattr(self, "_fit_timer"):
            self._fit_timer.start()
