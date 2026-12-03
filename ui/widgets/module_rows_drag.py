"""Move a widget row and its rail button together, without dragging its input controls."""
from qgis.PyQt.QtCore import QEvent, QMimeData, QObject, QPoint, QRect, Qt, QTimer
from qgis.PyQt.QtGui import QCursor, QDrag
from qgis.PyQt.QtWidgets import QApplication, QFrame, QScrollArea

ROW_MIME = "application/x-filtermate-widget-row"


class RowDrag(QObject):
    def __init__(self, tab):
        super().__init__(tab)
        self.tab, self._press, self.running = tab, None, False
        self._retire = None
        self._hover = None
        self._pending = None
        self._handoff = None
        self._drop = QTimer(self)
        self._drop.setSingleShot(True)
        self._drop.timeout.connect(self._commit)
        self._scroll = QTimer(self)
        self._scroll.setInterval(60)
        self._scroll.timeout.connect(self._autoscroll)
        self.line = QFrame(tab)
        self.line.setFrameShape(QFrame.Shape.HLine)
        self.line.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.line.hide()
        tab.setAcceptDrops(True)
        tab.installEventFilter(self)

    def watch(self, widget, row_id):
        widget.setProperty("fm_row_id", row_id)
        widget.installEventFilter(self)

    def retire(self, callback):
        if self.running:
            self._retire = callback
            QDrag.cancel()
        else:
            callback()

    def eventFilter(self, watched, event):  # noqa: N802
        kind = event.type()
        if watched is self.tab:
            if kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
                source, row_id = event.source(), self.row_id(event.mimeData())
                if not self.tab.accepts_row(source, row_id):
                    self.clear()
                    return False
                point = event.position().toPoint() if hasattr(event, "position") else event.pos()
                index = self.index(source, row_id, point.y())
                if kind == QEvent.Type.Drop:
                    self.clear()
                    # The source button may leave the project with this edit. Wait for QDrag's loop to return.
                    if source._row_drag.running:
                        source._row_drag._handoff = self, row_id, index
                    else:
                        self.queue(source, row_id, index)
                else:
                    self._hover = source, row_id
                    self.indicate(source, row_id, index)
                    self._scroll.start()
                event.setDropAction(Qt.DropAction.MoveAction)
                event.accept()
                return True
            if kind in (QEvent.Type.DragLeave, QEvent.Type.Hide):
                self.clear()
            return False
        row_id = watched.property("fm_row_id")
        if not row_id:
            return False
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._press = watched, event.pos()
        elif kind == QEvent.Type.MouseButtonRelease:
            self._press = None
        elif kind == QEvent.Type.MouseMove and self._press is not None and self._press[0] is watched:
            if (event.pos() - self._press[1]).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                self.start(row_id)
                return True
        return False

    def _commit(self):
        pending, self._pending = self._pending, None
        if pending is not None:
            self.tab.row_dropped.emit(*pending)

    def queue(self, source, row_id, index):
        self._pending = source, row_id, index
        self._drop.start(0)

    @staticmethod
    def row_id(mime):
        if mime is None or not mime.hasFormat(ROW_MIME):
            return ""
        try:
            return bytes(mime.data(ROW_MIME)).decode("utf-8")
        except UnicodeError:
            return ""

    def start(self, row_id):
        if not self.tab.accepts_row(self.tab, row_id):
            return
        self.tab.flush()
        button, _control, _error, holder = self.tab._views[row_id]
        button.setDown(False)
        data = QMimeData()
        data.setData(ROW_MIME, row_id.encode("utf-8"))
        drag = QDrag(self.tab)
        drag.setMimeData(data)
        top = holder.mapTo(self.tab, QPoint()).y()
        drag.setPixmap(self.tab.grab(QRect(0, top, self.tab.width(), holder.height())))
        self.running = True
        try:
            run = getattr(drag, "exec", None) or drag.exec_
            run(Qt.DropAction.MoveAction)
        finally:
            self.running = False
            self.clear()
            drag.deleteLater()
            if self._retire is not None:
                QTimer.singleShot(0, self._retire)
                self._retire = None
            elif self._handoff is not None:
                target, row_id, index = self._handoff
                try:
                    target.queue(self.tab, row_id, index)
                except RuntimeError:  # the destination was closed during the drag
                    pass
            self._handoff = None

    def rows(self, source, row_id):
        return [self.tab._views[key][3] for key in self.tab._row_order
                if source is not self.tab or key != row_id]

    def index(self, source, row_id, y):
        rows = self.rows(source, row_id)
        return sum(row.mapTo(self.tab, row.rect().center()).y() < y for row in rows)

    def indicate(self, source, row_id, index):
        rows = self.rows(source, row_id)
        y = (rows[index].mapTo(self.tab, QPoint()).y() if index < len(rows) else
             rows[-1].mapTo(self.tab, rows[-1].rect().bottomLeft()).y() + 2 if rows else 2)
        self.line.setGeometry(0, max(0, y - 2), self.tab.width(), 3)
        self.line.show()
        self.line.raise_()

    def clear(self):
        self._scroll.stop()
        self._hover = None
        self.line.hide()

    def _autoscroll(self):
        if self._hover is None:
            return
        area = self.tab.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is None:
            return
        point = area.viewport().mapFromGlobal(QCursor.pos())
        delta = -1 if point.y() < 24 else 1 if point.y() > area.viewport().height() - 24 else 0
        if delta:
            bar = area.verticalScrollBar()
            bar.setValue(bar.value() + delta * bar.singleStep())
            source, row_id = self._hover
            self.indicate(source, row_id, self.index(source, row_id, self.tab.mapFromGlobal(QCursor.pos()).y()))
