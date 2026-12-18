"""Visual order and drag handles for the existing Exploring widgets."""
from qgis.PyQt.QtCore import QEvent, QMimeData, QObject, QPoint, QRect, Qt, QTimer
from qgis.PyQt.QtGui import QDrag
from qgis.PyQt.QtWidgets import QApplication, QFrame, QScrollArea, QWidget

from ..controllers.exploring_tool_choice import LAYOUT_BUTTONS

GROUPS = {
    "vector": ("mGroupBox_exploring_single_selection", "mGroupBox_exploring_multiple_selection",
               "mGroupBox_exploring_custom_selection"),
    "raster": ("mGroupBox_raster_bands", "mGroupBox_raster_pipette",
               "mGroupBox_raster_value_range", "mGroupBox_raster_expression"),
    "point_cloud": ("mGroupBox_point_cloud_classes", "mGroupBox_point_cloud_ranges",
                    "mGroupBox_point_cloud_height", "mGroupBox_point_cloud_expression"),
}

# Not a way to choose: the cards of the mockup show them after the choice.
BESIDE_THE_CHOICE = ("mGroupBox_raster_bands", "mGroupBox_point_cloud_height")

# Keys that would press a handle. The others pass: Tab leaves it, Escape reaches the session.
_PRESS_KEYS = (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Select)


def alt_alone(modifiers):
    """Alt, and no other key the user holds: the arrows carry the keypad flag on macOS and on a numeric pad."""
    held = Qt.KeyboardModifier
    return bool(modifiers & held.AltModifier) and not bool(
        modifiers & (held.ShiftModifier | held.ControlModifier | held.MetaModifier))


def arrange_groups(layout, order):
    """Keep the group instances, their stretch and the slots of other layout items."""
    slots, items = [], {}
    for index in range(layout.count()):
        item = layout.itemAt(index)
        widget = item.widget()
        if widget is not None and widget.objectName() in order:
            slots.append(index)
            items[widget.objectName()] = widget, layout.stretch(index), item.alignment()
    desired = [name for name in order if name in items]
    if desired == list(items):
        return
    for index in reversed(slots):
        layout.takeAt(index)
    for index, name in zip(slots, desired):
        layout.insertWidget(index, *items[name])


class ExploringDrag(QObject):
    MIME = "application/x-filtermate-exploring-order"

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.page = editor.dock._fm_sections._pages.get("exploring")
        self._handles = {}
        self._names = {}  # of the groups, for the words that stand for them
        self._cursors = {}
        self._press = None
        self._moving = None
        self._drop = None
        self._point = QPoint()
        self._scroll = QTimer(self)
        self._scroll.setInterval(60)
        self._scroll.timeout.connect(self._autoscroll)
        if self.page is not None:
            self.page.installEventFilter(self)
            self.page.setAcceptDrops(True)
            self._line = QFrame(self.page)
            self._line.setObjectName("frame_layout_drop_indicator")
            self._line.setFrameShape(QFrame.Shape.HLine)
            self._line.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self._line.hide()

    def _words(self, kind):
        """With the cards, the order of the groups is the one of the words « One », « Several », « Expression »: one
        group only is shown, and its words are what is moved."""
        native = getattr(self.editor.dock, "_fm_native", None)
        return native.words(kind) if native is not None and native.cards is True else None

    def _widgets(self, category, kind):
        dock = self.editor.dock
        words = self._words(kind) if category == "groups" else None
        if words is not None:
            return list(words)
        if category == "buttons":
            layout = getattr(dock, "verticalLayout_exploring_content", None)
            names = LAYOUT_BUTTONS[kind].values()
        else:
            layout = self.editor.exploring_group_layout(kind)
            names = GROUPS[kind]
        widgets = [layout.itemAt(index).widget() for index in range(layout.count())] if layout is not None else []
        return [widget for widget in widgets if widget is not None and widget.objectName() in names]

    def _scroll_area(self, category):
        if category == "buttons":
            rail = self.page.findChild(QScrollArea, "scrollArea_exploring_rail")
            if rail is not None:
                return rail
        return getattr(self.editor.dock, "scrollArea_frame_exploring", None)

    def frozen_widgets(self, toolbar, inspector):
        """Leave the two sets of drag handles and the scroll bars operable."""
        if self.page is None:
            return []
        self._handles = {widget: category for category in ("buttons", "groups") for kind in GROUPS
                         for widget in self._widgets(category, kind) if self.page.isAncestorOf(widget)}
        self._names = {widget: name for kind in GROUPS for widget, name in (self._words(kind) or {}).items()}
        for widget in self._handles:
            if widget not in self._cursors:
                self._cursors[widget] = (widget.cursor()
                                         if widget.testAttribute(Qt.WidgetAttribute.WA_SetCursor) else None)
                widget.installEventFilter(self)
                widget.setCursor(Qt.CursorShape.OpenHandCursor)
        keep = set(self._handles) | {self._line}
        keep.update(widget for widget in (toolbar, inspector) if self.page.isAncestorOf(widget))
        for area in {self._scroll_area(category) for category in ("buttons", "groups")}:
            if area is not None and self.page.isAncestorOf(area):
                keep.update((area.verticalScrollBar(), area.horizontalScrollBar()))
        containers = {self.page}
        for widget in keep:
            parent = widget.parentWidget()
            while parent is not None and parent is not self.page:
                containers.add(parent)
                parent = parent.parentWidget()
        parents = (containers - keep) | self._handles.keys()
        return [child for parent in parents
                for child in parent.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
                if child not in keep and child not in containers]

    def stop(self):
        self._press = self._drop = None
        if self._moving is not None:
            self._moving = None
            QDrag.cancel()
        self._clear_indicator()

    def clear_handles(self):
        for widget, cursor in self._cursors.items():
            try:
                widget.removeEventFilter(self)
                widget.unsetCursor() if cursor is None else widget.setCursor(cursor)
            except RuntimeError:  # a coverage panel was rebuilt
                pass
        self._handles.clear()
        self._cursors.clear()

    def eventFilter(self, watched, event):  # noqa: N802
        if not self.editor.is_editing("exploring"):
            return False
        kind = event.type()
        if watched is self.page and self._moving is not None:
            if kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
                if event.source() is not self.page or not event.mimeData().hasFormat(self.MIME):
                    return False
                self._point = event.position().toPoint() if hasattr(event, "position") else event.pos()
                before = self._indicate()
                if kind == QEvent.Type.Drop:
                    self._drop = before
                    self._clear_indicator()
                elif not self._scroll.isActive():
                    self._scroll.start()
                event.setDropAction(Qt.DropAction.MoveAction)
                event.accept()
                return True
            if kind in (QEvent.Type.DragLeave, QEvent.Type.Hide):
                self._clear_indicator()
        if watched not in self._handles:
            return False
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._press = watched, event.pos()
            return True
        if kind == QEvent.Type.MouseMove and self._press is not None and self._press[0] is watched:
            if (event.pos() - self._press[1]).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                self._start(watched)
            return True
        if kind == QEvent.Type.MouseButtonRelease:
            self._press = None
        if kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            # Alt+Up and Alt+Down move a handle by one place, as they move a row of the other panels: the
            # pointer was the only way to order the rail and the groups.
            # The words of the groups are side by side: Left and Right move them too.
            steps = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}
            if watched in self._names:
                after = -1 if watched.isRightToLeft() else 1
                steps.update({Qt.Key.Key_Left: -after, Qt.Key.Key_Right: after})
            if event.key() in steps and alt_alone(event.modifiers()):
                if kind == QEvent.Type.KeyPress:
                    self.step(watched, steps[event.key()])
                return True
            # A handle is a button or a group of the panel: it must not run, but it must not hold the keyboard.
            return event.key() in _PRESS_KEYS
        return kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick,
                        QEvent.Type.ContextMenu)

    def step(self, widget, delta):
        """Move the handle ``widget`` one place up (-1) or down (1) among those shown; True when it moved."""
        category = self._handles.get(widget)
        if category is None or self._moving is not None or self.editor._busy():
            return False
        kind = self.editor.exploring_kind()
        shown = [self._name(item) for item in self._widgets(category, kind) if item.isVisibleTo(self.page)]
        name = self._name(widget)
        if name not in shown:
            return False
        index = shown.index(name) + delta
        if not 0 <= index < len(shown):
            return False
        others = [item for item in shown if item != name]
        before = others[index] if index < len(others) else None
        if not self.editor.move_exploring_item(category, kind, name, before, shown):
            return False
        QTimer.singleShot(0, lambda: self._keep_keyboard(widget))  # the rail laid out again may have taken it
        return True

    def _name(self, widget):
        return self._names.get(widget) or widget.objectName()

    def _keep_keyboard(self, widget):
        try:
            if widget in self._handles and self.editor.is_editing("exploring") and widget.isVisibleTo(self.page):
                widget.setFocus(Qt.FocusReason.OtherFocusReason)
        except RuntimeError:  # a coverage panel was rebuilt meanwhile
            pass

    def _start(self, widget):
        if self.editor._busy():
            return
        category, kind = self._handles[widget], self.editor.exploring_kind()
        name = self._name(widget)
        if widget not in self._widgets(category, kind):
            return
        mime = QMimeData()
        mime.setData(self.MIME, b"")
        drag = QDrag(self.page)
        drag.setMimeData(mime)
        height = min(36, widget.height()) if category == "groups" else widget.height()  # the title of a group
        drag.setPixmap(widget.grab(QRect(0, 0, widget.width(), height)))
        self._moving = category, kind, name
        try:
            run = getattr(drag, "exec", None) or drag.exec_
            action = run(Qt.DropAction.MoveAction)
            if action == Qt.DropAction.MoveAction and self._moving is not None and self._drop is not None:
                before, visible = self._drop
                self.editor.move_exploring_item(category, kind, name, before, visible)
        finally:
            self._moving = self._drop = None
            self._clear_indicator()
            drag.deleteLater()

    def _indicate(self):
        category, kind, moving = self._moving
        widgets = [widget for widget in self._widgets(category, kind) if widget.isVisibleTo(self.page)]
        shown = [self._name(widget) for widget in widgets]
        remaining = [widget for widget in widgets if self._name(widget) != moving]
        beside = bool(remaining) and remaining[0] in self._names  # words, side by side; else one under the other
        mirrored = beside and remaining[0].isRightToLeft()

        def comes_after(widget):
            centre = widget.mapTo(self.page, widget.rect().center())
            if not beside:
                return centre.y() >= self._point.y()
            return centre.x() <= self._point.x() if mirrored else centre.x() >= self._point.x()
        before = next((widget for widget in remaining if comes_after(widget)), None)
        if remaining:
            anchor = before or remaining[-1]
            at, first = anchor.mapTo(self.page, QPoint(0, 0)), before is not None
            if beside:
                x = at.x() if first != mirrored else at.x() + anchor.width()
                self._line.setGeometry(x - 2, at.y(), 3, anchor.height())
            else:
                self._line.setGeometry(at.x(), at.y() - 1 + (0 if first else anchor.height() - 1), anchor.width(), 3)
            self._line.show()
            self._line.raise_()
        return self._name(before) if before is not None else None, shown

    def _autoscroll(self):
        if self._moving is None:
            return
        area = self._scroll_area(self._moving[0])
        if area is not None:
            viewport = area.viewport()
            y = viewport.mapFrom(self.page, self._point).y()
            edge = min(24, viewport.height() // 4)
            direction = -1 if y < edge else 1 if y > viewport.height() - edge else 0
            if direction:
                bar = area.verticalScrollBar()
                previous = bar.value()
                bar.setValue(previous + direction * bar.singleStep())
                if bar.value() != previous:
                    self._indicate()

    def _clear_indicator(self):
        self._scroll.stop()
        if self.page is not None:
            self._line.hide()
