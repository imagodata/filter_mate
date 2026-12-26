# -*- coding: utf-8 -*-
"""« Section »: the points of a strip across a point cloud, seen from the south and coloured by class, with the handle
that moves the strip from the north to the south (the mockup of 16/12/2026). The host reads them."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from qgis.PyQt.QtCore import QPointF, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QPainter, QPen, QPolygonF
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QSlider, QWidget

from ...core.modules.cloud_cut import STEPS, heights
from .row_controls import RowControl, _tr, number_text
from .tab_chain import names_joined

LOOK_MS = 50  # between two readings while the handle moves
RULE = "#8a8f98"
DIMMED = {False: "#dcdcdc", True: "#565b63"}  # the points the panel does not keep
OTHER = "#9678aa"  # a class the map gives no colour
DOT = 1.7


def metres_text(value: float) -> str:
    """« 150 m », « 2.5 m »: a length said short."""
    return f"{number_text(round(value, 1 if value < 10 else 0))} m"


class CutView(QWidget):
    """The points, west on the left; the ground they stand on is the rule under them."""

    HEIGHT = 96

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("widget_cloud_cut_view")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(_tr("Section of the cloud, from west to east"))
        self._cut: Any = None
        self._colors: Mapping[int, str] = {}
        self._drawn: Tuple[Any, ...] = ()
        self._groups: List[Tuple[str, QPolygonF]] = []

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(120, self.HEIGHT)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(40, self.HEIGHT)

    def set_points(self, cut: Any, colors: Mapping[int, str]) -> None:
        if cut is not self._cut or colors != self._colors:
            self._cut, self._colors = cut, dict(colors)
            self.update()

    def groups(self) -> List[Tuple[str, QPolygonF]]:
        """The points to draw, by colour ("" for those the panel does not keep), in the order they are drawn."""
        cut, size = self._cut, (self.width(), self.height())
        if self._drawn and self._drawn[0] is cut and self._drawn[1:] == (size, self._colors):
            return self._groups
        self._groups = []
        if cut is not None and len(cut.along) and cut.length > 0:
            import numpy as np
            low, high = heights(float(cut.heights.min()), float(cut.heights.max()),
                                *(float(value) for value in np.percentile(cut.heights, (0.5, 99.5))))
            seen = (cut.heights >= low) & (cut.heights <= high)
            across = 1 + cut.along / cut.length * (size[0] - 2)
            up = size[1] - 2 - (cut.heights - low) / (high - low) * (size[1] - 4)
            for name, chosen in [("", ~cut.kept)] + [
                    (self._colors.get(int(code), OTHER), cut.kept & (cut.codes == code)) for code in np.unique(cut.codes)]:
                chosen &= seen
                if chosen.any():
                    self._groups.append((name, QPolygonF(
                        [QPointF(float(x), float(y)) for x, y in zip(across[chosen], up[chosen])])))
        self._drawn = (cut, size, dict(self._colors))
        return self._groups

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        from ..styles.mockup_design import plugin_is_dark
        dark = plugin_is_dark(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for name, points in self.groups():
            pen = QPen(QColor(name or DIMMED[dark]), DOT)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawPoints(points)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(QPen(QColor(RULE), 1))
        painter.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        painter.end()


class _Handle(QSlider):
    """Moved by the wheel once it is used only: a panel scrolled under the pointer leaves the section where it is."""

    def wheelEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class CutControl(RowControl):
    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        self._reader: Optional[Callable[[float], Optional[Mapping[str, Any]]]] = None
        self._shown: Optional[Mapping[str, Any]] = None
        column = self._column()
        column.setSpacing(8)
        self.view = CutView(self)
        column.addWidget(self.view)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.start, self.said, self.end = (self._label("label_cut_" + name) for name in ("start", "said", "end"))
        self.said.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.said.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        line.addWidget(self.start)
        line.addWidget(self.said, 1)
        line.addWidget(self.end)
        column.addLayout(line)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.handle = _Handle(Qt.Orientation.Horizontal, self)
        self.handle.setObjectName("slider_cloud_cut")
        self.handle.setRange(0, STEPS)
        self.handle.setPageStep(max(1, STEPS // 10))
        self.handle.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.handle.setAccessibleName(_tr("Position of the section"))
        self.handle.setToolTip(_tr("Position of the section"))
        self.handle.setValue(round(widget.get("at", 0.5) * STEPS))
        self.handle.valueChanged.connect(self._moved)
        line.addWidget(self._label("label_cut_north", _tr("North"), muted=False))
        line.addWidget(self.handle, 1)
        line.addWidget(self._label("label_cut_south", _tr("South"), muted=False))
        column.addLayout(line)
        self._selection_note(column)
        self._look = QTimer(self)
        self._look.setSingleShot(True)
        self._look.setInterval(LOOK_MS)
        self._look.timeout.connect(self.read)
        self._draw()

    def name_fields(self, name: str) -> None:
        self.handle.setAccessibleName(names_joined(_tr("Position of the section"), name))

    def _label(self, name: str, text: str = "", muted: bool = True) -> QLabel:
        label = QLabel(text, self)
        label.setObjectName(name)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setIndent(0)
        label.setStyleSheet("padding: 0px;")
        if muted:
            label.setProperty("fm_muted", True)
        return label

    def _moved(self, step: int) -> None:
        at = step / STEPS
        if at == self.widget.get("at"):
            return
        self.widget["at"] = at
        if not self._look.isActive():  # the section follows the handle, a reading at a time
            self._look.start()
        self._timer.start()  # where it is left is kept after a pause

    def flush(self) -> bool:
        if self._look.isActive():
            self._look.stop()
            self.read()
        return super().flush()

    def set_reader(self, reader: Optional[Callable[[float], Optional[Mapping[str, Any]]]]) -> None:
        """What gives the section at a place between the north (0) and the south (1) of the cloud: ``{"cut", "colors",
        "width", "reading"}``, or ``{"refusal"}`` for a cloud that cannot be read; None once its layer is gone."""
        self._reader = reader
        self.read()

    def read(self) -> None:
        """Ask the section where the handle is: again once it is read."""
        if self._reader is not None:
            self.set_cut(self._reader(self.widget.get("at", 0.5)))

    def set_cut(self, shown: Optional[Mapping[str, Any]]) -> None:
        self._shown = shown
        self._draw()

    def _draw(self) -> None:
        shown = self._shown or {}
        cut, reading, refusal = shown.get("cut"), bool(shown.get("reading")), shown.get("refusal") or ""
        if cut is not None or not reading:  # while a section is read, the last one stays
            self.view.set_points(cut, shown.get("colors") or {})
        width = metres_text(shown["width"]) if "width" in shown else ""
        if cut is None:
            said = _tr("Reading the points…") if reading else ""
        elif not len(cut.along):
            said = _tr("No point over {width} wide").format(width=width)
        elif cut.thinned:
            said = _tr("{count} points drawn, not all, over {width} wide").format(
                count=number_text(len(cut.along)), width=width)
        elif len(cut.along) == 1:
            said = _tr("1 point over {width} wide").format(width=width)
        else:
            said = _tr("{count} points over {width} wide").format(count=number_text(len(cut.along)), width=width)
        self.said.setText(said)
        self.said.setToolTip(said)
        self.start.setText("0 m" if cut is not None else "")
        self.end.setText(metres_text(cut.length) if cut is not None else "")
        note = refusal or (_tr("The points of this cloud could not be read.")
                           if shown and cut is None and not reading else "")
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self.handle.setEnabled(not refusal)
