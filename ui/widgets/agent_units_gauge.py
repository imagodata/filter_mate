# -*- coding: utf-8 -*-
"""The units left of a FilterMate Cloud account, beside the line that says how the last request went."""
from __future__ import annotations

import math
from typing import Optional

from qgis.PyQt.QtCore import QCoreApplication, QDateTime, QLocale, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from ...core.agent.cloud_usage import NEARLY_OUT, WARNED, Balance, RequestCost
from .agent_thread import plain_tooltip

BAR = QSize(44, 5)
# The languages of the plugin where a number below two is singular: « 1,3 unité ».
ONE_BELOW_TWO = ("fr", "pt")


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentPanel", text)


def _rounded(value: float) -> float:
    """Whole from ten on, else with the digits that count. Rounded first: 0.996 is « 1 », not « 1.00 »."""
    for over, digits in ((1, 2), (10, 1)):
        if round(value, digits) < over:
            return round(value, digits)
    return round(value)


def number(value: float) -> str:
    """Units as the user reads them, in the numbers of QGIS."""
    if value <= 0:
        return "0"
    if value < 0.01:
        return "< " + QLocale().toString(0.01, "f", 2)
    return _written(_rounded(value))


def number_left(value: float) -> str:
    """Units left, rounded down and with a decimal under a hundred: « 99.8 » of 100 after a request of 0.2, where the
    nearest whole number said that nothing was counted. Never more than there is."""
    if value < 0.01:
        return number(value)
    scale = 100 if value < 1 else 10 if value < 100 else 1
    # The service counts by 1/10,000 of a unit: rounded there first, as 0.29 * 100 is a little less than 29.
    return _written(math.floor(round(value * scale, 4)) / scale)


def number_needed(value: float) -> str:
    """Units a request needs, written like those left but rounded up: never read as no more than what is left."""
    if value < 0.01:
        return number(value)
    scale = 100 if value < 1 else 10 if value < 100 else 1
    return _written(math.ceil(round(value * scale, 4)) / scale)


def _written(shown: float) -> str:
    return QLocale().toString(float(shown), "f", 0 if shown == int(shown) else 1 if shown >= 1 else 2)


def cost_words(cost: Optional[RequestCost], language: str) -> str:
    """What a request cost: « 1.3 units », « ≈ 1.3 units » while a part of it is an estimate; "" when unknown."""
    if cost is None:
        return ""
    shown = _rounded(cost.units)
    single = shown < 2 if language[:2] in ONE_BELOW_TWO else shown == 1
    words = (_tr("{} unit") if single else _tr("{} units")).format(number(cost.units))
    return words if cost.confirmed else "≈ " + words


class _Bar(QWidget):
    """What is left, as a thin bar that empties."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.share = 1.0
        self.fill, self.track = QColor("#2f6db5"), QColor("#cccccc")
        self.setFixedSize(BAR)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt name
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        radius = self.height() / 2
        if self.share > 0:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.track)
            painter.drawRoundedRect(QRectF(self.rect()), radius, radius)
            # Never thinner than its rounded ends: something left is never drawn as nothing
            width = max(self.height(), self.width() * self.share)
            painter.setBrush(self.fill)
            painter.drawRoundedRect(QRectF(0, 0, width, self.height()), radius, radius)
        else:  # nothing left: an empty bar circled in the color of the alarm, not a grey one that says nothing
            painter.setPen(self.fill)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        painter.end()


class UnitsGauge(QWidget):
    """Hidden until the service said what is left."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("widget_agent_units")
        self._left: Optional[Balance] = None
        self._compact = False
        self._colors: dict = {}
        self.label = QLabel(self)
        self.label.setObjectName("label_agent_units")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.bar = _Bar(self)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.label)
        layout.addWidget(self.bar)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.setVisible(False)

    @property
    def left(self) -> Optional[Balance]:
        return self._left

    def tell(self, left: Optional[Balance], last: str = "", confirmed: bool = True,
             read_at: Optional[int] = None) -> None:
        """``left``: None hides the gauge. ``last``: the words of what the last request cost. ``read_at``: when the
        service said ``left``, in seconds since 1970, for units kept from an earlier reading."""
        self._left = left
        self.setVisible(left is not None)
        if left is None:
            return
        shown = _tr("{} left of {}").format(number_left(left.left), number(left.limit))
        self.label.setText(shown)
        lines = ["FilterMate Cloud · " + shown]
        if last:
            lines.append(_tr("Last request: {}").format(last) + ("" if confirmed else " · " + _tr("Estimated")))
        if read_at is not None:
            lines.append(_tr("Last reading: {}").format(QLocale().toString(
                QDateTime.fromSecsSinceEpoch(read_at), QLocale.FormatType.ShortFormat)))
        if left.renewing:  # how much of the part opened is used says nothing of the month (cloud_account.py)
            lines.append(_tr("Renewal under way: part of the units of the month are open, the rest follow once it is paid."))
        elif left.left <= 0:
            lines.append(_tr("The quota is currently exhausted."))
        elif left.used >= NEARLY_OUT:
            lines.append(_tr("You have used at least 90% of your quota."))
        elif left.used >= WARNED:
            lines.append(_tr("You have used at least 70% of your quota."))
        text = "\n".join(lines)
        self.setToolTip(plain_tooltip(text))
        self.setAccessibleName(shown)
        self.setAccessibleDescription(text)  # a tooltip is not read by a screen reader
        self.bar.share = 1 - left.used
        self._paint()

    def set_colors(self, palette: dict) -> None:
        self._colors = palette
        self.label.setStyleSheet(f"color: {palette['fm_text_muted']}; font-size: 11px;")
        self._paint()

    def set_compact(self, compact: bool) -> None:
        """In a narrow dock the bar stays, its words go in the tooltip."""
        if compact != self._compact:
            self._compact = compact
            self.label.setVisible(not compact)

    def _paint(self) -> None:
        if not self._colors:
            return
        used = self._left.used if self._left is not None and not self._left.renewing else 0
        # The amber of the rasters for the warning, as no color of the theme is one.
        key = "fm_danger" if used >= NEARLY_OUT else "fm_strip_raster_text" if used >= WARNED else "fm_accent"
        self.bar.fill, self.bar.track = QColor(self._colors[key]), QColor(self._colors["fm_group_border"])
        self.bar.update()
