# -*- coding: utf-8 -*-
"""« Clicked object »: the object last clicked in an orthophoto, in a square of the picture around it with its outline,
what outlines the next one (SAM 2.1 or the colour) and its area (the mockup of 16/12/2026). The host draws the
picture (``WidgetsDriver._show_object``)."""
from __future__ import annotations

from typing import Any, Dict, Optional

from qgis.PyQt.QtCore import QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QImage, QPainter
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ...core.modules.clicked_object import COLOUR, ENGINES, SAM
from .raster_controls import area_words
from .row_controls import RowControl, _tr
from .segments import Segments


class Picture(QWidget):
    """The square of the picture around the object, or a quiet ground before one is clicked."""

    SIDE = 96

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("widget_clicked_object_picture")
        self.setFixedSize(self.SIDE, self.SIDE)
        self._image: Optional[QImage] = None

    def image(self) -> Optional[QImage]:
        return self._image

    def set_image(self, image: Optional[QImage]) -> None:
        if image is not self._image:
            self._image = image
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(self.SIDE, self.SIDE)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        from ..styles.mockup_design import plugin_is_dark, tokens
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        room = QRectF(self.rect())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens(plugin_is_dark(self))["fm_bg"]))
        painter.drawRoundedRect(room, 4, 4)
        if self._image is not None and not self._image.isNull():
            painter.drawImage(room, self._image)
        painter.end()


class ClickedObjectControl(RowControl):
    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        self._sam = True  # SAM 2.1 can outline here (``set_engines``)
        column = self._column()
        column.setSpacing(8)
        line = QHBoxLayout()
        line.setSpacing(10)
        self.picture = Picture(self)
        line.addWidget(self.picture, 0, Qt.AlignmentFlag.AlignTop)
        side = QVBoxLayout()
        side.setSpacing(6)
        self.engines = Segments(((SAM, "SAM 2.1", _tr("SAM 2.1 outlines the next object clicked")),
                                 (COLOUR, _tr("Colour"), _tr("The colour outlines the next object clicked: the pixels "
                                                             "like the one clicked, around it"))), self)
        self.engines.chosen.connect(self._choose)
        side.addWidget(self.engines)
        self.area = QLabel("", self)
        self.area.setObjectName("label_clicked_object_area")
        self.area.setTextFormat(Qt.TextFormat.PlainText)
        self.area.setStyleSheet("font-weight: 600;")
        side.addWidget(self.area)
        side.addStretch(1)
        line.addLayout(side, 1)
        column.addLayout(line)
        self._selection_note(column)
        self._draw()

    def _engine(self) -> str:
        """What outlines the next click: the colour when SAM cannot run here, whatever was chosen."""
        engine = self.widget.get("engine")
        return engine if engine in ENGINES and (self._sam or engine != SAM) else COLOUR

    def _choose(self, engine: str) -> None:
        if engine == self.widget.get("engine") or engine == SAM and not self._sam:
            self._draw()  # a greyed SAM gives way to the colour it shows
            return
        self.widget["engine"] = engine
        self._draw()
        self._emit()

    def take_row(self, row: Dict[str, Any]) -> None:
        """Another object clicked, or the engine chosen in the other panel: shown as it is, the card stays. The picture
        of another object goes until its own is drawn."""
        if row.get("object_wkt") != self.widget.get("object_wkt"):
            self.picture.set_image(None)
        self.widget, self.applied = dict(row), dict(row)
        self._draw()

    def set_engines(self, sam: bool) -> None:
        """Whether SAM 2.1 can outline here: greyed else, the colour outlines then."""
        if sam != self._sam:
            self._sam = bool(sam)
            self._draw()

    def set_picture(self, image: Optional[QImage]) -> None:
        """The square of the orthophoto around the object, with its outline; None without one."""
        self.picture.set_image(image)

    def _draw(self) -> None:
        sam = self.engines.button(SAM)
        sam.setEnabled(self._sam)
        sam.setToolTip(_tr("SAM 2.1 outlines the next object clicked") if self._sam else
                       _tr("SAM 2.1 is not installed: install it in EXPLORING, the colour outlines the objects"))
        self.engines.set_current(self._engine())
        has = bool(self.widget.get("object_wkt"))
        self.area.setText(area_words(self.widget.get("object_area")) if has else "")
        self.area.setVisible(bool(self.area.text()))
        self.note.setText("" if has else _tr("Click an object on the map with “Outline an object”, in the margin."))
        self.note.setVisible(bool(self.note.text()))
        if not has:
            self.picture.set_image(None)
