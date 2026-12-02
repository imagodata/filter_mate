"""A project's custom tab: shared row controls, a key column and its own action bar."""
from qgis.PyQt.QtCore import QEvent, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ...core.modules import kinds, model
from ...core.modules.model import _copy
from ..layout.mockup_layout import _ColumnAligner
from . import row_controls

KEYS_NAME = "widget_module_keys"
ROW_BUTTON_PREFIX = "pushButton_checkable_module_"
BAR_NAME = "frame_actions"


class ModuleTab(QWidget):
    changed = pyqtSignal(dict)
    shown = pyqtSignal()
    command = pyqtSignal(str)
    cancel_requested = pyqtSignal()

    def __init__(self, module, icons, parent=None):
        super().__init__(parent)
        self.setObjectName("widget_module_" + module["id"])
        self._icons, self._module, self._rows, self._views = icons, {}, {}, {}
        self.layer_resolver = None
        self._look_timer = QTimer(self)
        self._look_timer.setSingleShot(True)
        self._look_timer.setInterval(0)
        self._look_timer.timeout.connect(self.refresh_look)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(6)
        self._area = QScrollArea(self)
        self._area.setFrameShape(QFrame.Shape.NoFrame)
        self._area.setWidgetResizable(True)
        self._area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget(self._area)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        columns = QHBoxLayout()
        columns.setSpacing(6)
        self.keys = QWidget(body)
        self.keys.setObjectName(KEYS_NAME)
        self.keys.setFixedWidth(44)
        self._keys = QVBoxLayout(self.keys)
        self._keys.setContentsMargins(0, 0, 0, 0)
        self._keys.setSpacing(0)
        self._keys.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.values = QWidget(body)
        self._values = QVBoxLayout(self.values)
        self._values.setContentsMargins(0, 0, 0, 0)
        self._values.setSpacing(6)
        columns.addWidget(self.keys)
        columns.addWidget(self.values, 1)
        body_layout.addLayout(columns)
        body_layout.addStretch(1)
        self._area.setWidget(body)
        layout.addWidget(self._area, 1)
        self._status = QLabel(self)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        self._status.hide()
        layout.addWidget(self._status)
        self._bar = QFrame(self)
        self._bar.setObjectName(BAR_NAME)
        actions = QHBoxLayout(self._bar)
        actions.setContentsMargins(0, 0, 0, 0)
        self.buttons = {}
        from qgis.PyQt.QtCore import QCoreApplication
        for name, icon, text in (("filter", "filter.png", "Filter"), ("undo", "undo.png", "Undo"),
                                 ("redo", "redo.png", "Redo"), ("unfilter", "unfilter.png", "Unfilter")):
            button = QPushButton(self._bar)
            button.setObjectName("pushButton_module_" + name)
            button.setToolTip(QCoreApplication.translate("Modules" if name == "unfilter" else "FilterMateDockWidget", text))
            if icons is not None:
                icons.set_button_icon(button, icon)
            button.clicked.connect(lambda _checked=False, key=name: self.command.emit(key))
            actions.addWidget(button)
            self.buttons[name] = button
        self.progress = QProgressBar(self._bar)
        self.progress.hide()
        actions.addWidget(self.progress)
        self.cancel = QPushButton(QCoreApplication.translate("Modules", "Cancel"), self._bar)
        self.cancel.clicked.connect(self.cancel_requested)
        self.cancel.hide()
        actions.addWidget(self.cancel)
        layout.addWidget(self._bar)
        self._aligner = _ColumnAligner(self, self._keys, [], self._values)
        self.set_module(module)

    def module_id(self):
        return self._module["id"]

    def host_id(self):
        return model.section_key(self.module_id())

    def immediate(self):
        return False

    def in_view(self):
        return self.isVisible() and not self.visibleRegion().isEmpty()

    def widgets(self):
        rows = _copy(self._module["rows"])
        if self.layer_resolver is not None:
            for row in rows:
                if kinds.get(row.get("kind")) is not None:
                    layer = self.layer_resolver(row)
                    if layer is not None:
                        row["layer_id"] = layer.id()
        return rows

    def set_module(self, module):
        self._module = _copy(module)
        self.set_widgets(self.widgets())

    def bar(self):
        return self._bar

    def set_status(self, text, error=False):
        self._status.setText(text)
        self._status.setProperty("error", bool(error))
        self._status.setVisible(bool(text))

    def set_busy(self, busy):
        self.keys.setEnabled(not busy)
        self.values.setEnabled(not busy)
        for button in self.buttons.values():
            button.setEnabled(not busy)
        self.progress.setVisible(busy)
        self.cancel.setVisible(busy)
        if busy:
            self.progress.setValue(0)

    def control(self, row_id):
        return self._views[row_id][1]

    def row_error(self, row_id):
        return self._views[row_id][2]

    def _emit_row(self, row):
        row = _copy(row)
        self._rows[row["id"]] = row
        self._module["rows"] = [_copy(row) if old["id"] == row["id"] else old for old in self._module["rows"]]
        self.changed.emit(_copy(row))

    def _changed(self, row_id, row):
        current = self._rows[row_id]
        self._emit_row(dict(row, on=current.get("on", True), icon=current.get("icon", model.DEFAULT_ICON)))

    def _toggled(self, row_id, on):
        control = self.control(row_id)
        if hasattr(control, "flush"):
            control.flush()
        row = dict(self._rows[row_id], on=on)
        if hasattr(control, "widget"):
            control.widget["on"] = on
            control.applied["on"] = on
        control.setEnabled(on)
        self._emit_row(row)

    def _make_view(self, row):
        row_id = row["id"]
        suffix = row_id.replace(".", "_")
        button = QPushButton(self.keys)
        button.setObjectName(ROW_BUTTON_PREFIX + suffix)
        button.setCheckable(True)
        button.setFlat(True)
        button.setFixedSize(32, 32)
        button.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        holder = QWidget(self.values)
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        title = QLabel(str(row.get("title") or row.get("field") or row.get("layer_name") or ""), holder)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setWordWrap(True)
        title.setVisible(bool(title.text()))
        column.addWidget(title)
        control = row_controls.build(row, holder)
        control.setObjectName(("widget_module_row_" if kinds.get(row.get("kind")) else "label_module_row_") + suffix)
        column.addWidget(control)
        error = QLabel(holder)
        error.setObjectName("label_module_error_" + suffix)
        error.setTextFormat(Qt.TextFormat.PlainText)
        error.setWordWrap(True)
        error.hide()
        column.addWidget(error)
        if kinds.get(row.get("kind")) is not None:
            control.changed.connect(lambda value, key=row_id: self._changed(key, value))
        button.toggled.connect(lambda on, key=row_id: self._toggled(key, on))
        return button, control, error, holder

    def _drop_view(self, row_id):
        button, control, error, holder = self._views.pop(row_id)
        button.blockSignals(True)
        control.blockSignals(True)
        timer = getattr(control, "_timer", None)
        if timer is not None:
            timer.stop()
        self._keys.removeWidget(button)
        self._values.removeWidget(holder)
        button.hide()
        holder.hide()
        button.deleteLater()
        holder.deleteLater()

    def set_widgets(self, rows):
        wanted = {row["id"]: row for row in rows}
        for row_id in list(self._views):
            control = self.control(row_id)
            incoming = wanted.get(row_id)
            if incoming is None or (incoming != self._rows.get(row_id) and incoming != getattr(control, "applied", None)):
                self._drop_view(row_id)
        self._rows = _copy(wanted)
        # Spacers of the old order belong to the aligner; remove them before rebuilding that order.
        while self._keys.count():
            self._keys.takeAt(0)
        while self._values.count():
            self._values.takeAt(0)
        for row in rows:
            row_id = row["id"]
            if row_id not in self._views:
                self._views[row_id] = self._make_view(row)
            button, control, error, holder = self._views[row_id]
            known = kinds.get(row.get("kind"))
            button.blockSignals(True)
            button.setChecked(bool(row.get("on", True)))
            button.blockSignals(False)
            button.setToolTip(str(row.get("title") or row.get("field") or row.get("layer_name") or ""))
            icon = row.get("icon") if row.get("icon") in model.ICONS else (known.icon if known else model.DEFAULT_ICON)
            if self._icons is not None:
                self._icons.set_button_icon(button, icon)
            available = self.layer_resolver is None or known is None or self.layer_resolver(row) is not None
            button.setEnabled(known is not None and available)
            control.setEnabled(known is not None and available and bool(row.get("on", True)))
            if not available:
                from qgis.PyQt.QtCore import QCoreApplication
                self.set_error(row_id, QCoreApplication.translate("AgentChat", "Its layer is no longer in the project."))
            else:
                self.set_error(row_id, "")
            self._keys.addSpacing(0)
            self._keys.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
            self._values.addWidget(holder)
            button.show()
            holder.show()
        self._aligner._pairs = [(view[0], view[3]) for view in self._views.values()]
        self._aligner._top_spacer()
        self._aligner.reset()

    def set_error(self, row_id, text):
        if row_id in self._views:
            label = self.row_error(row_id)
            label.setText(text)
            label.setVisible(bool(text))
            self._aligner.reset()

    def set_value(self, row_id, value):
        if row_id in self._views and hasattr(self.control(row_id), "set_value"):
            self.control(row_id).set_value(value)

    def set_bars(self, row_id, bars):
        if row_id in self._views and hasattr(self.control(row_id), "set_bars"):
            self.control(row_id).set_bars(bars)
            self._aligner.reset()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self.refresh_look()
        self.shown.emit()

    def refresh_look(self):
        # Detached tabs are no longer descendants of the dock: its global icon scan cannot reach their buttons.
        if self._icons is not None:
            for row_id, view in self._views.items():
                row = self._rows[row_id]
                descriptor = kinds.get(row.get("kind"))
                icon = row.get("icon") if row.get("icon") in model.ICONS else (descriptor.icon if descriptor else model.DEFAULT_ICON)
                self._icons.set_button_icon(view[0], icon)
        reference = getattr(getattr(self._icons, "dockwidget", None), "widget_filtering_keys", None)
        if reference is not None:
            self.keys.setFixedWidth(reference.width())

    def changeEvent(self, event):  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange) and hasattr(self, "_look_timer"):
            self._look_timer.start()  # the icon manager finishes changing its theme after the stylesheet's event
