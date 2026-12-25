# -*- coding: utf-8 -*-
"""The card of a widget in a custom panel: a band with its arrow, its name and, on the right, the layer it reads.

The band folds the card, wherever it is clicked. What turns into a plain row (a panel in « Rows », a panel being
edited) is the same group box, flat and without its band (``ModuleTab._style_rows``).
"""
from __future__ import annotations

from typing import Any, Mapping

from qgis.PyQt.QtCore import QCoreApplication, QPointF, QRect, QSize, Qt
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import QGroupBox, QWidget

try:
    from qgis.gui import QgsCollapsibleGroupBox
except ImportError:
    QgsCollapsibleGroupBox = None

from ..layout.mockup_layout import _collapse_button

_NativeGroupBox = QgsCollapsibleGroupBox if isinstance(QgsCollapsibleGroupBox, type) else QGroupBox

BAND = 32  # px: the height of the band, as in mockup.qss ({fm_band_padding})
TITLE_LEFT = 24  # px: where the title starts, after the arrow (mockup.qss)
EDGE = 10  # px kept on the right of the name of the layer
ICON, GAP = 14, 4
LEAST = 40  # px: under that, the name of a layer says nothing any more


def layer_icon(layer: Any) -> str:
    """The drawing of a layer (``mockup_design.ICON_BODIES``): what it holds, as in the list of QGIS."""
    try:
        from qgis.core import QgsWkbTypes
        family = type(layer).__name__
        if "Raster" in family:
            return "layer_raster"
        if "PointCloud" in family:
            return "layer_cloud"
        geometry = layer.geometryType()
        for name, kind in (("PointGeometry", "layer_point"), ("LineGeometry", "layer_line"),
                           ("PolygonGeometry", "layer_polygon")):
            if geometry == getattr(QgsWkbTypes, name, None):
                return kind
        return "layer_table"
    except (AttributeError, ImportError, RuntimeError, TypeError):
        return "layer_table"


def layer_name(layer: Any, row: Mapping[str, Any]) -> str:
    """The name the layer has now, else the one it had when the widget was made."""
    try:
        return str(layer.name())
    except (AttributeError, RuntimeError):
        return str(row.get("layer_name") or "")


class LayerTag(QWidget):
    """A small drawing of the layer and its name, in the colour of a secondary text; the clicks go to the card."""

    def __init__(self, parent: Any) -> None:
        super().__init__(parent)
        self.setObjectName("widget_module_row_layer")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._name, self._icon = "", ""

    def name(self) -> str:
        return self._name

    def say(self, name: str, icon: str) -> bool:
        if (name, icon) == (self._name, self._icon):
            return False
        self._name, self._icon = name, icon
        self.setAccessibleName(name)
        self.update()
        return True

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        metrics = self.fontMetrics()
        return QSize(ICON + GAP + metrics.horizontalAdvance(self._name) + 2, max(ICON, metrics.height()))

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        from ..styles.mockup_design import plugin_is_dark, render_icon, tokens
        dark = plugin_is_dark(self)
        color = tokens(dark)["fm_text_muted"]
        painter = QPainter(self)
        icon = render_icon(self._icon, dark, color)
        if icon is not None:
            painter.drawPixmap(QPointF(0, (self.height() - ICON) / 2), icon.pixmap(QSize(ICON, ICON)))
        painter.setPen(QColor(color))
        room = QRect(ICON + GAP, 0, self.width() - ICON - GAP, self.height())
        painter.drawText(room, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                         self.fontMetrics().elidedText(self._name, Qt.TextElideMode.ElideRight, room.width()))
        painter.end()


class RowCard(_NativeGroupBox):
    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._pressed_band = False
        self.layer_tag = LayerTag(self)
        self.layer_tag.hide()
        # The group of QGIS takes the keyboard from its making: Tab stopped on it, where nothing shows. It goes to its
        # arrow, that folds it, then to its fields. Not NoFocus: a group box then hands the keyboard « Go to » gives it
        # to its first field, and the wheel with it.
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._arrow = _collapse_button(self)
        if self._arrow is not None:
            self.collapsedStateChanged.connect(lambda _folded: self._say_arrow())

    def is_card(self) -> bool:
        return bool(self.property("fm_row_group"))

    def say_name(self, name: str) -> None:
        """What a screen reader says of the card, and of its arrow, which only has a drawing."""
        self.setAccessibleName(name)
        self._say_arrow()

    def _say_arrow(self) -> None:
        if self._arrow is not None:
            words = "Unfold “{}”" if self.isCollapsed() else "Fold “{}”"  # as the menu of a tile (panels_board.py)
            self._arrow.setAccessibleName(
                QCoreApplication.translate("SectionPanels", words).format(self.accessibleName()))

    def say_layer(self, name: str, icon: str) -> None:
        """The layer named at the right of the band; "" for none."""
        self.layer_tag.say(name, icon)
        self._place_tag()

    def _place_tag(self) -> None:
        tag = self.layer_tag
        room = 0
        if tag.name() and self.is_card():
            font = self.font()
            font.setBold(True)
            from qgis.PyQt.QtGui import QFontMetrics
            title = QFontMetrics(font).horizontalAdvance(self.title())
            room = min(tag.sizeHint().width(), self.width() - TITLE_LEFT - title - 2 * EDGE)
        shown = room >= LEAST
        if shown:
            height = tag.sizeHint().height()
            tag.setGeometry(self.width() - EDGE - room, (BAND - height) // 2 + 1, room, height)
        if shown == tag.isHidden():
            tag.setVisible(shown)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._place_tag()

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        style = self.styleSheet()
        super().showEvent(event)
        if hasattr(self, "isCollapsed") and self.styleSheet() != style:
            # QGIS adds a local title rule on its first show. The dock stylesheet owns the title band.
            self.setStyleSheet(style)
            if self.isCollapsed():
                self.setCollapsed(True)
        self._place_tag()

    # --- the band folds the card -------------------------------------------------------

    def _on_band(self, event: Any) -> bool:
        return (event.button() == Qt.MouseButton.LeftButton and self.is_card() and hasattr(self, "setCollapsed")
                and event.pos().y() <= BAND and self.rect().contains(event.pos()))

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._pressed_band = self._on_band(event)
        super().mousePressEvent(event)
        if self._pressed_band:
            event.accept()  # else the release goes to what is under the card

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        pressed, self._pressed_band = self._pressed_band, False
        before = self.isCollapsed() if hasattr(self, "isCollapsed") else None
        super().mouseReleaseEvent(event)
        if pressed and self._on_band(event) and self.isCollapsed() == before:  # QGIS folds on the title alone
            self.setCollapsed(not before)
