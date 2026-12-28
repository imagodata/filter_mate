# -*- coding: utf-8 -*-
"""The layers to filter or to export, in the list their field opens: a box, a name, and at the right what is said of each.

A view on the model of a combo box of the form (``QgsCheckableComboBoxLayer``), which stays the one the dock, the
agent and the favorites fill and read: nothing is kept twice.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QFrame, QLineEdit, QListView, QMenu, QSizePolicy, QStyledItemDelegate, QToolTip, QVBoxLayout,
    QWidget,
)

from .check_field import CheckField
from ...infrastructure.wording import labelled
from .custom_widgets import CENTROID_ROLE, TARGET_HINT_ROLE, ItemDelegate

ROW = 26  # px, as the mockup; more with a larger font
BOX = 15  # px, the side of the check boxes of the dock (mockup.qss)
ICON = 16
MOST = 12  # the layers shown at once: more are scrolled in the list
SEARCHED = 8  # with more layers than this, a line to find one
WIDEST = 420  # px, of a list wider than its field for a long name
EDGE, GAP = 1, 8


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


class _LayerDelegate(QStyledItemDelegate):
    def __init__(self, view: Any) -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, _option: Any, _index: Any) -> QSize:  # noqa: N802 - Qt name
        return QSize(80, self._view.row_height())

    def editorEvent(self, *_args: Any) -> bool:  # noqa: N802 - Qt name
        return False  # the view checks the whole row, and tells the dock

    def helpEvent(self, event: Any, view: Any, option: Any, index: Any) -> bool:  # noqa: N802 - Qt name
        why = self._view.reason(index)
        if event.type() != QEvent.Type.ToolTip or not why:
            return super().helpEvent(event, view, option, index)
        QToolTip.showText(event.globalPos(), "\n".join(
            text for text in (index.data(Qt.ItemDataRole.ToolTipRole), why) if text), view)
        return True

    def paint(self, painter: QPainter, option: Any, index: Any) -> None:
        view, rect = self._view, option.rect
        colors = view.colors()
        enabled = bool(index.flags() & Qt.ItemFlag.ItemIsEnabled)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setFont(view.font())
        if not enabled or not view.in_use():
            painter.setOpacity(0.55)
        if enabled and index == view.hovered():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors["fm_group"]))
            painter.drawRoundedRect(QRectF(rect), 4, 4)
        box = QRectF(rect.x() + EDGE + 0.5, rect.y() + (rect.height() - BOX) // 2 + 0.5, BOX - 1, BOX - 1)
        if index.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            self._paint_box(painter, box, index.data(Qt.ItemDataRole.CheckStateRole), index == view.hovered(), colors)
        metrics = painter.fontMetrics()
        right = rect.right() - EDGE
        said = view.figure(index)
        if said:
            width = metrics.horizontalAdvance(said)
            painter.setPen(QColor(colors["fm_text_muted"]))
            painter.drawText(QRect(right - width - 1, rect.y(), width + 2, rect.height()),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), said)
            right -= width + GAP
        if index.data(CENTROID_ROLE):  # tested by its centroids: said by its drawing, as in the list of before
            square = QRect(right - 16, rect.y() + (rect.height() - 16) // 2, 16, 16)
            ItemDelegate.paint_centroid_toggle(painter, square, True, QColor(colors["fm_text"]))
            right -= 16 + GAP
        left = rect.x() + EDGE + BOX + GAP
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            icon.paint(painter, QRect(left, rect.y() + (rect.height() - ICON) // 2, ICON, ICON))
            left += ICON + 6
        painter.setPen(QColor(colors["fm_text"]))
        painter.drawText(QRect(left, rect.y(), max(0, right - left), rect.height()),
                         int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                         metrics.elidedText(view.said(index),
                                            Qt.TextElideMode.ElideRight, max(0, right - left)))
        if view.hasFocus() and index == view.currentIndex():
            painter.setOpacity(1.0)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(colors["fm_accent"]), 1))
            painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        painter.restore()

    @staticmethod
    def _paint_box(painter: QPainter, box: QRectF, state: Any, hovered: bool, colors: Dict[str, str]) -> None:
        checked = state in (Qt.CheckState.Checked, getattr(Qt.CheckState.Checked, "value", 2))
        painter.setPen(QPen(QColor(colors["fm_accent" if checked or hovered else "fm_field_hover"]), 1))
        painter.setBrush(QColor(colors["fm_accent" if checked else "fm_field"]))
        painter.drawRoundedRect(box, 3, 3)
        if checked:
            tick = QPainterPath(QPointF(box.x() + 3.2, box.y() + 7.4))
            tick.lineTo(box.x() + 6.0, box.y() + 10.2)
            tick.lineTo(box.x() + 11.0, box.y() + 4.2)
            pen = QPen(QColor(colors["fm_accent_text"]), 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(tick)


class LayerList(QListView):
    """``combo``: the list of the form. ``used`` comes before a row is checked by the user, ``checked`` after."""

    used = pyqtSignal()
    checked = pyqtSignal()
    changed = pyqtSignal()  # other rows, other boxes checked or other figures: what the field says of them

    def __init__(self, combo: Any, parent: Any = None) -> None:
        super().__init__(parent)
        self._combo = combo
        self._figures: Dict[str, str] = {}
        self._reasons: Dict[str, str] = {}
        self._same_crs = ""  # « [EPSG:2154] », said of none of the layers when it is said of all
        self._in_use = True
        self._hovered: Any = None
        self._pressed: Any = None
        self._searched = ""
        self._refit = False
        self._timer = QTimer(self)  # once for a list filled or checked row by row
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._settle)
        self.setObjectName("listView_layers")
        self.setModel(combo.model())
        self.setItemDelegate(_LayerDelegate(self))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        model = combo.model()
        for signal in (model.rowsInserted, model.rowsRemoved, model.modelReset):
            signal.connect(self._rows_changed)
        model.dataChanged.connect(self._said_again)
        self._fit()

    # --- what it says -------------------------------------------------------------------------

    def colors(self) -> Dict[str, str]:
        from ..styles.mockup_design import plugin_is_dark, tokens
        return tokens(plugin_is_dark(self))

    def in_use(self) -> bool:
        return self._in_use

    def set_in_use(self, in_use: bool) -> None:
        """False: the key of the list is off, what is checked does not count (drawn pale)."""
        if in_use != self._in_use:
            self._in_use = in_use
            self._said_again()

    def set_figures(self, figures: Dict[str, str], reasons: Optional[Dict[str, str]] = None) -> None:
        """``{layer id: what is said at the right of its row}``. ``reasons``: ``{layer id: why it is not exact}``, under
        the mouse."""
        if (figures, reasons or {}) != (self._figures, self._reasons):
            self._figures, self._reasons = dict(figures), dict(reasons or {})
            self._said_again()

    def reason(self, index: Any) -> str:
        data = index.data(Qt.ItemDataRole.UserRole)
        return self._reasons.get(data.get("layer_id"), "") if isinstance(data, dict) else ""

    def figure(self, index: Any) -> str:
        data = index.data(Qt.ItemDataRole.UserRole)
        layer_id = data.get("layer_id") if isinstance(data, dict) else None
        if layer_id in self._figures:
            return self._figures[layer_id]
        kind = str(data.get("layer_geometry_type") or "") if isinstance(data, dict) else ""
        if layer_id is None or kind in ("GeometryType.Raster", "GeometryType.PointCloud"):
            return str(index.data(TARGET_HINT_ROLE) or "")  # not filterable, pixels in the zone, points in the zone
        return ""

    def hovered(self) -> Any:
        return self._hovered

    def _said_again(self, *_args: Any) -> None:
        self.viewport().update()
        self._timer.start()

    def _rows_changed(self, *_args: Any) -> None:
        self._hovered = self._pressed = None
        self._refit = True
        self._timer.start()

    def _settle(self) -> None:
        if self._refit:
            self._fit()
        self.changed.emit()

    def layer_ids(self) -> List[Optional[str]]:
        """The ids of the layers listed."""
        return [self._layer_id(self.model().index(row, 0)) for row in range(self.model().rowCount())]

    def checked_rows(self) -> List[Any]:
        self._read_crs()
        rows = [self.model().index(row, 0) for row in range(self.model().rowCount())]
        return [index for index in rows if self.model().itemFromIndex(index).checkState() == Qt.CheckState.Checked]

    # --- its size -----------------------------------------------------------------------------

    def row_height(self) -> int:
        return max(ROW, self.fontMetrics().height() + 8)

    def _fit(self) -> None:
        self._refit = False
        self.setFixedHeight(self.row_height() * max(1, min(MOST, self.model().rowCount())))
        self.search(self._searched)
        self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        """As wide as its longest row, so that a name is not cut in a list that has the room for it."""
        self._read_crs()
        metrics, widest = self.fontMetrics(), 120
        for row in range(self.model().rowCount()):
            index = self.model().index(row, 0)
            widest = max(widest, metrics.horizontalAdvance(self.said(index) + self.figure(index)))
        return QSize(min(WIDEST, widest + 2 * EDGE + BOX + ICON + 4 * GAP), self.maximumHeight())

    def search(self, text: str) -> None:
        """The rows whose name holds ``text`` alone."""
        self._searched = text.strip()
        needle = self._searched.casefold()
        for row in range(self.model().rowCount()):
            self.setRowHidden(row, needle not in self.said(self.model().index(row, 0)).casefold())

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() in (event.Type.FontChange, event.Type.StyleChange) and self.model() is not None:
            self._fit()

    def said(self, index: Any) -> str:
        """The name of the layer; its coordinate system only when those of the list are not all the same."""
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        return text[:-len(self._same_crs)].rstrip() if self._same_crs and text.endswith(self._same_crs) else text

    def _read_crs(self) -> None:
        found = set()
        for row in range(self.model().rowCount()):
            text = str(self.model().index(row, 0).data(Qt.ItemDataRole.DisplayRole) or "")
            found.add(text[text.rfind(" ["):] if text.endswith("]") and " [" in text else "")
        self._same_crs = found.pop() if len(found) == 1 else ""

    def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._read_crs()
        super().paintEvent(event)
        if not self.model().rowCount():
            painter = QPainter(self.viewport())
            painter.setPen(QColor(self.colors()["fm_text_muted"]))
            painter.drawText(self.viewport().rect().adjusted(EDGE, 0, 0, 0), int(Qt.AlignmentFlag.AlignVCenter),
                             _tr("No other layer in the project"))
            painter.end()

    # --- what the user does -------------------------------------------------------------------

    def toggle(self, index: Any) -> None:
        """By its layer: turning the key of the list on fills the list again."""
        layer_id = self._layer_id(index)
        item = self.model().itemFromIndex(index)
        if layer_id is None or not self._combo._checkable(item):
            return
        wanted = Qt.CheckState.Unchecked if item.checkState() == Qt.CheckState.Checked and self._in_use \
            else Qt.CheckState.Checked
        self.used.emit()
        item = next((entry for entry in self._combo._items() if self._combo._item_layer_id(entry) == layer_id), None)
        if item is None:
            return
        item.setCheckState(wanted)
        self.setCurrentIndex(item.index())
        self._combo.checkedItemsChangedEvent()  # saved for the source layer, as from the menu of the list
        self.checked.emit()

    def check_all(self, on: bool) -> None:
        """Every row listed now: those of the search alone."""
        wanted = {layer_id for row, layer_id in enumerate(self.layer_ids())
                  if layer_id is not None and not self.isRowHidden(row)}
        if not wanted:
            return
        if on:
            self.used.emit()
        for item in list(self._combo._items()):
            if self._combo._item_layer_id(item) in wanted and self._combo._checkable(item):
                item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self._combo.checkedItemsChangedEvent()
        self.checked.emit()

    @staticmethod
    def _layer_id(index: Any) -> Optional[str]:
        data = index.data(Qt.ItemDataRole.UserRole) if index is not None and index.isValid() else None
        return data.get("layer_id") if isinstance(data, dict) else None

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        index = self.indexAt(event.pos())
        self._pressed = self._layer_id(index) if event.button() == Qt.MouseButton.LeftButton else None
        if index.isValid() and index.flags() & Qt.ItemFlag.ItemIsEnabled:
            self.setCurrentIndex(index)
        event.accept()

    def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self.mousePressEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        pressed, self._pressed = self._pressed, None
        index = self.indexAt(event.pos())
        if event.button() == Qt.MouseButton.LeftButton and pressed is not None and self._layer_id(index) == pressed:
            self.toggle(index)
        event.accept()

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._hover(self.indexAt(event.pos()))

    def leaveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().leaveEvent(event)
        self._hover(None)

    def _hover(self, index: Any) -> None:
        index = index if index is not None and index.isValid() else None
        if index != self._hovered:
            self._hovered = index
            checkable = index is not None and index.flags() & Qt.ItemFlag.ItemIsUserCheckable
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if checkable else Qt.CursorShape.ArrowCursor)
            self.viewport().update()

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.currentIndex().isValid() and not event.isAutoRepeat():
                self.toggle(self.currentIndex())
            event.accept()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().focusInEvent(event)
        if not self.currentIndex().isValid() and self.model().rowCount():
            self.setCurrentIndex(self.model().index(0, 0))
        self.viewport().update()

    def focusOutEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().focusOutEvent(event)
        self.viewport().update()

    def contextMenuEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        menu = self.menu(self.indexAt(event.pos()) if event.reason() == event.Reason.Mouse else self.currentIndex())
        menu.exec(event.globalPos())
        menu.deleteLater()

    def menu(self, index: Any) -> QMenu:
        """Of a line or polygon layer: by its centroids. Then what the list of before checked at once."""
        from .bubble_menu import CURSOR, bubble
        menu = QMenu(self)
        bubble(menu, CURSOR)
        if index is not None and index.isValid() and index.data(CENTROID_ROLE) is not None:
            layer_id = self._layer_id(index)
            action = menu.addAction(_tr("Test “{layer}” by its centroids").format(
                layer=str(index.data(Qt.ItemDataRole.DisplayRole) or "").replace("&", "&&")))
            action.setObjectName("action_target_centroids")
            action.setCheckable(True)
            action.setChecked(bool(index.data(CENTROID_ROLE)))
            action.triggered.connect(lambda on=False, which=layer_id: self._set_centroids(which, on))
            menu.addSeparator()
        self._combo._sync_kind_actions()
        for action in self._combo.context_menu.actions():
            menu.addAction(action)
        for action in (self._combo.action_check_all, self._combo.action_uncheck_all):
            action.setEnabled(bool(self.model().rowCount()))
        menu.triggered.connect(self._after_menu)
        return menu

    def _set_centroids(self, layer_id: str, on: bool) -> None:
        wanted = [other for other in self._combo.centroid_layer_ids() if other != layer_id] + ([layer_id] if on else [])
        self._combo.set_centroid_layer_ids(wanted, emit=True)

    def _after_menu(self, action: Any) -> None:
        if action.objectName() != "action_target_centroids" and self._combo.checkedItems():
            self.used.emit()
            self.checked.emit()


class LayersField(CheckField):
    """The field of the layers checked in ``combo``, a combo box of the form: it opens their list."""

    def __init__(self, combo: Any, parent: Any, name: str, label: str) -> None:
        super().__init__(parent, name, label)
        box = QWidget(self.popup)
        box.setObjectName("widget_check_popup_box")
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        self.find = QLineEdit(box)
        self.find.setObjectName("lineEdit_check_popup_find")
        self.find.setPlaceholderText(QCoreApplication.translate("QgsCheckableComboBoxFeaturesListPickerWidget",
                                                                "Type to filter..."))
        self.find.setAccessibleName(self.find.placeholderText())
        self.find.setClearButtonEnabled(True)
        self.list = LayerList(combo, box)
        self.list.setAccessibleName(label)
        self.find.textChanged.connect(self.list.search)
        column.addWidget(self.find)
        column.addWidget(self.list)
        self.set_content(box, self.list)
        self.list.changed.connect(self._say)
        self.all_wanted.connect(self.list.check_all)
        self.opening.connect(self._fresh)
        self._say()

    def _fresh(self) -> None:
        many = self.list.model().rowCount() > SEARCHED
        self.find.clear()
        self.find.setVisible(many)
        self._focus = self.find if many else self.list
        for button in self.popup.buttons:
            button.setEnabled(bool(self.list.model().rowCount()))

    def _say(self) -> None:
        rows = self.list.checked_rows()
        figures = [(self.list.said(index), self.list.figure(index)) for index in rows]
        lines = [labelled(name, figure) if figure else name for name, figure in figures]
        lines += dict.fromkeys(why for why in map(self.list.reason, rows) if why)
        self.set_names([name for name, _figure in figures], lines, self.list.in_use())
