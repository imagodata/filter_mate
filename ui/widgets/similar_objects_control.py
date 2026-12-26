# -*- coding: utf-8 -*-
"""« Similar objects »: the objects of an orthophoto like the one clicked, in squares of the picture around each, kept or
rejected with a click, and the least likeness of those shown (the duo « Objets » of the mockup of 16/12/2026). « Keep
nearby » chooses the features of the duo within 10, 25 or 50 m of them. The host draws the pictures
(``WidgetsDriver._show_alike``); the margin says which layers of features the duo reads (``set_near_layers``)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from qgis.PyQt.QtCore import QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen
from qgis.PyQt.QtWidgets import QAbstractButton, QCheckBox, QGridLayout, QHBoxLayout, QLabel, QSlider, QWidget

from ...core.modules.similar_objects import (
    LEAST, MOST, NEAR, NEAR_FIRST, STEP, print_of, rejected, shown, toggled, with_likeness, with_near,
)
from .raster_controls import area_words
from .row_controls import RowControl, _tr
from .segments import Segments
from .tab_chain import names_joined

COLUMNS, SHOWN_AT_MOST = 4, 12  # the grid of the mockup: three lines of four


class Tile(QAbstractButton):
    """An object found: the square of the picture around it, a tick when it is kept, a cross and a veil when not."""

    SIDE = 72

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("button_similar_object")
        self.setFixedSize(self.SIDE, self.SIDE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)  # checked: kept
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
        colours = tokens(plugin_is_dark(self))
        kept = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        room = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colours["fm_field"]))
        painter.drawRoundedRect(room, 4, 4)
        if self._image is not None and not self._image.isNull():
            painter.drawImage(room, self._image)
        if not kept:
            veil = QColor(colours["fm_bg"])
            veil.setAlphaF(0.72)
            painter.setBrush(veil)
            painter.drawRoundedRect(room, 4, 4)
        edge = QColor(colours["fm_accent"] if kept else colours["fm_text_disabled"])
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(edge, 2.0 if self.hasFocus() else 1.0))
        painter.drawRoundedRect(room, 4, 4)
        tag = QRectF(room.right() - 20, room.top() + 2, 18, 18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colours["fm_accent"]) if kept else QColor("#6b6b6b"))
        painter.drawEllipse(tag)
        font = QFont(self.font())
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(colours["fm_accent_text"]) if kept else QColor("#ffffff"))
        painter.drawText(tag, int(Qt.AlignmentFlag.AlignCenter), "✓" if kept else "✕")
        painter.end()


class SimilarObjectsControl(RowControl):
    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        self._prints: List[str] = []  # the object of each tile, by its print
        self._pictures: Dict[str, QImage] = {}
        self._name = ""  # the title of the widget, for a screen reader (``name_fields``)
        column = self._column()
        column.setSpacing(8)
        line = QHBoxLayout()
        line.setSpacing(8)
        said = QLabel(_tr("Likeness"), self)
        said.setTextFormat(Qt.TextFormat.PlainText)
        line.addWidget(said)
        self.likeness = QSlider(Qt.Orientation.Horizontal, self)
        self.likeness.setObjectName("slider_similar_likeness")
        self.likeness.setRange(LEAST, MOST)
        self.likeness.setSingleStep(STEP)
        self.likeness.setPageStep(2 * STEP)
        self.likeness.setAccessibleName(_tr("Least likeness"))
        self.likeness.valueChanged.connect(self._slide)
        line.addWidget(self.likeness, 1)
        self.least = QLabel("", self)
        self.least.setObjectName("label_similar_likeness")
        self.least.setTextFormat(Qt.TextFormat.PlainText)
        self.least.setMinimumWidth(self.least.fontMetrics().horizontalAdvance("≥ 92 %") + 4)
        self.least.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(self.least)
        column.addLayout(line)
        grid = QGridLayout()
        grid.setSpacing(4)
        self.tiles: List[Tile] = []
        for index in range(SHOWN_AT_MOST):
            tile = Tile(self)
            tile.clicked.connect(lambda _checked=False, at=index: self._toggle(at))
            tile.hide()
            grid.addWidget(tile, index // COLUMNS, index % COLUMNS)
            self.tiles.append(tile)
        grid.setColumnStretch(COLUMNS, 1)
        column.addLayout(grid)
        self.counts = QLabel("", self)
        self.counts.setObjectName("label_similar_counts")
        self.counts.setTextFormat(Qt.TextFormat.PlainText)
        column.addWidget(self.counts)
        self._near_layers: List[str] = []  # the layers of features of the duo (``set_near_layers``)
        self.near_box = QCheckBox("", self)
        self.near_box.setObjectName("checkBox_similar_near")
        self.near_box.clicked.connect(self._keep_near)
        column.addWidget(self.near_box)
        self.near = Segments(tuple((str(metres), _tr("{0} m").format(metres),
                                    _tr("The features within {0} m of the objects kept").format(metres))
                                   for metres in NEAR), self)
        self.near.setObjectName("frame_similar_near")
        self.near.chosen.connect(self._near_chosen)
        column.addWidget(self.near)
        self._selection_note(column)
        self._draw()

    def name_fields(self, name: str) -> None:
        self.likeness.setAccessibleName(names_joined(_tr("Least likeness"), name))
        self.near.name_fields(name)
        self._name = name
        self._name_tiles()

    def _name_tiles(self) -> None:
        for tile in self.tiles:
            tile.setAccessibleName(names_joined(tile.toolTip(), self._name))
        self.near_box.setAccessibleName(names_joined(self.near_box.text(), self._name))

    def set_near_layers(self, names: List[str]) -> None:
        """The layers of features of the duo: « Keep nearby » chooses there."""
        if list(names) != self._near_layers:
            self._near_layers = list(names)
            self._draw()

    def _keep_near(self, on: bool) -> None:
        self.widget = with_near(self.widget, NEAR_FIRST if on else 0)
        self._draw()
        self._emit()

    def _near_chosen(self, key: str) -> None:
        if int(key) == self.widget.get("near"):
            return
        self.widget = with_near(self.widget, int(key))
        self._draw()
        self._emit()

    def _slide(self, value: int) -> None:
        stepped = LEAST + STEP * round((value - LEAST) / STEP)
        if stepped != value:
            self.likeness.setValue(stepped)  # comes back here
            return
        if stepped == self.widget.get("likeness"):
            return
        self.widget = with_likeness(self.widget, stepped)
        self._draw()
        self._timer.start()  # once the handle rests

    def _toggle(self, index: int) -> None:
        if not 0 <= index < len(self._prints):
            return
        found = self.widget.get("found") or []
        at = next((number for number, item in enumerate(found) if print_of(item["wkt"]) == self._prints[index]), -1)
        if at < 0:
            return
        self.widget = toggled(self.widget, at)
        self._draw()
        self._emit()

    def take_row(self, row: Dict[str, Any]) -> None:
        """Another search, or a choice made in the other panel: shown as it is, the card stays. The pictures of
        objects no longer found go."""
        prints = {print_of(item["wkt"]) for item in row.get("found") or ()}
        self._pictures = {mark: image for mark, image in self._pictures.items() if mark in prints}
        self.widget, self.applied = dict(row), dict(row)
        self._draw()

    def set_pictures(self, pictures: Dict[str, Optional[QImage]]) -> None:
        """The squares of the orthophoto around the objects shown, by their print; those still drawn are not there."""
        self._pictures.update({mark: image for mark, image in pictures.items() if image is not None})
        for mark, tile in zip(self._prints, self.tiles):
            tile.set_image(self._pictures.get(mark))

    def _draw(self) -> None:
        row = self.widget
        found, listed = row.get("found") or [], shown(row)
        scored = any(item.get("score") is not None for item in found)
        self.likeness.blockSignals(True)
        self.likeness.setValue(int(row.get("likeness") or LEAST))
        self.likeness.blockSignals(False)
        self.likeness.setEnabled(scored or not found)
        self.likeness.setToolTip("" if scored or not found else
                                 _tr("The colour does not score the likeness: all it found is shown"))
        self.least.setText(_tr("≥ {0} %").format(row.get("likeness") or LEAST))
        self._prints = [print_of(item["wkt"]) for _index, item in listed[:SHOWN_AT_MOST]]
        for at, tile in enumerate(self.tiles):
            if at >= len(self._prints):
                tile.hide()
                continue
            item = listed[at][1]
            kept = not rejected(row, item)
            tile.setChecked(kept)
            words = (_tr("Kept") if kept else _tr("Rejected")) + ", " + area_words(item.get("area"))
            if item.get("score") is not None:
                words += ", " + _tr("{0} % alike").format(round(100 * item["score"]))
            tile.setToolTip(words.rstrip(", "))
            tile.set_image(self._pictures.get(self._prints[at]))
            tile.show()
        taken = sum(1 for _index, item in listed if not rejected(row, item))
        self.counts.setText(_tr("Kept: {0}, rejected: {1}").format(taken, len(listed) - taken) if listed else "")
        if len(listed) > SHOWN_AT_MOST:
            self.counts.setText(self.counts.text() + " · " + _tr("Not shown: {0}").format(len(listed) - SHOWN_AT_MOST))
        self.counts.setVisible(bool(listed))
        near, layers = int(row.get("near") or 0), ", ".join(self._near_layers)
        self.near_box.setChecked(bool(near))
        self.near_box.setEnabled(bool(layers) or bool(near))  # ticked, it can always be unticked
        self.near_box.setText(_tr("Keep within {0} m: {1}").format(near, layers) if near and layers
                              else _tr("Keep nearby: {0}").format(layers) if layers else _tr("Keep nearby"))
        self.near_box.setToolTip(
            _tr("The features of {0} near the objects kept and the one clicked are chosen: Filter keeps them").format(
                layers) if layers else
            _tr("A widget of a layer of features in this duo: those near the objects kept are chosen there"))
        self._name_tiles()
        self.near.setVisible(bool(near))
        if near:
            self.near.set_current(str(near))
        if not row.get("searched_from"):
            note = _tr("Click an object with “Outline an object”, in the margin: the objects like it are looked for "
                       "in the map.")
        elif not found:
            note = _tr("No object like it in the map.")
        elif not listed:
            note = _tr("None is this alike: lower the likeness.")
        else:
            note = ""
        self.note.setText(note)
        self.note.setVisible(bool(note))
