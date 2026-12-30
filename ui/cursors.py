"""Cursor intent and owned busy states for FilterMate widgets; never alter QGIS' override stack."""
import weakref

_STATE_CLASS = None
_POLICY_CLASS = None
_STATES = weakref.WeakSet()  # the live busy states, for the unload: no walk over every widget of the application
# QGIS widgets the dock sets a cursor on (``ConfigurationManager.configure_other_widgets``); found by class name, as
# ``qgis.gui`` need not be loaded here.
_HAND_CLASSES = frozenset(('QgsFieldExpressionWidget', 'QgsProjectionSelectionWidget'))
_TEXT_CLASSES = frozenset(('QgsDoubleSpinBox',))


def _is_one_of(widget, names):
    return any(cls.__name__ in names for cls in type(widget).__mro__)


def _state(widget):
    state = getattr(widget, '_filtermate_cursor_state', None)
    return state if getattr(state, '_filtermate_cursor_state_marker', False) is True else None


def _state_class():
    global _STATE_CLASS
    if _STATE_CLASS is not None:
        return _STATE_CLASS
    from qgis.PyQt.QtCore import QObject, QEvent, Qt
    from qgis.PyQt.QtGui import QCursor

    class CursorState(QObject):
        _filtermate_cursor_state_marker = True

        def __init__(self, widget):
            super().__init__(widget)
            self.widget = weakref.ref(widget)
            self.baseline = (widget.testAttribute(Qt.WidgetAttribute.WA_SetCursor), QCursor(widget.cursor()))
            self.leases = {}
            self.writing, self.external = False, False
            widget.installEventFilter(self)
            _STATES.add(self)

        def eventFilter(self, watched, event):  # noqa: N802 - Qt name
            if event.type() == QEvent.Type.CursorChange and not self.writing and self.leases:
                self.external = True  # a map tool, user or another owner changed this widget's cursor
            return False

        def acquire(self, token, shape):
            widget = self.widget()
            if self.external:
                self.leases.clear()  # an older busy request must not regain ownership after a newer one ends
                self.baseline = (widget.testAttribute(Qt.WidgetAttribute.WA_SetCursor), QCursor(widget.cursor()))
                self.external = False
            self.leases[token] = QCursor(shape)
            self._write(self.leases[token])

        def _write(self, cursor):
            self.writing = True
            try:
                widget = self.widget()
                widget.unsetCursor() if cursor is None else widget.setCursor(cursor)
            finally:
                self.writing = False

        def release(self, token):
            if token not in self.leases:
                return
            self.leases.pop(token)
            if self.leases:
                if not self.external:
                    self._write(next(reversed(self.leases.values())))
                return
            widget = self.widget()
            if not self.external:
                explicit, cursor = self.baseline
                self._write(cursor if explicit else None)
            widget.removeEventFilter(self)
            widget._filtermate_cursor_state = None
            self.deleteLater()

    _STATE_CLASS = CursorState
    return _STATE_CLASS


class CursorLease:
    """A widget-scoped busy cursor, safe for overlapping operations and out-of-order completion."""

    def __init__(self, widgets=(), shape=None):
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtWidgets import QWidget
        self.handles = []
        shape = Qt.CursorShape.BusyCursor if shape is None else shape
        for widget in widgets:
            try:
                native = isinstance(widget, QWidget)
            except TypeError:  # lightweight hosts without Qt widgets
                native = False
            if not native:
                continue
            token = object()
            try:
                state = _state(widget)
                if state is None:
                    state = _state_class()(widget)
                    widget._filtermate_cursor_state = state
                state.acquire(token, shape)
            except RuntimeError:  # deleted: the others are busy all the same, and ``close`` gives them back
                continue
            self.handles.append((widget, token))  # retain the Python wrapper until restoration; Qt still owns deletion

    def close(self):
        handles, self.handles = self.handles, []
        for widget, token in handles:
            try:
                state = _state(widget)
                if state is not None:
                    state.release(token)
            except RuntimeError:  # the owning widget was deleted while its operation ended
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def canvas_viewport():
    """The viewport of the QGIS map canvas, None without one (headless, teardown). A click on the map starts a
    synchronous read on the main thread: its busy cursor has to show over the map, where the user clicked, not only
    over the dock."""
    try:
        from qgis.utils import iface
        return iface.mapCanvas().viewport()
    except (ImportError, AttributeError, RuntimeError):
        return None


def set_cursor_intent(widget, shape):
    """Set the normal cursor while preserving an active, owned busy cursor."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QCursor
    if not widget.isEnabled():
        shape = Qt.CursorShape.ArrowCursor
    state = _state(widget)
    if state is not None and state.leases:
        if not state.external:
            state.baseline = (True, QCursor(shape))
    else:
        widget.setCursor(QCursor(shape))


def set_widget_busy(widget, active, key='expression'):
    leases = getattr(widget, '_filtermate_busy_leases', None)
    if not isinstance(leases, dict):
        leases = {}
        widget._filtermate_busy_leases = leases
    if active and key not in leases:
        from qgis.PyQt.QtWidgets import QWidget
        leases[key] = CursorLease([widget, *widget.findChildren(QWidget)])
    elif not active:
        lease = leases.pop(key, None)
        if lease is not None:
            lease.close()


def install_cursor_policy(root):
    """Cover existing/dynamic plugin controls and plugin dialogs, preserving native map/resize cursors.

    The policy watches the widgets it covers, never the whole application. An event filter of the application in
    Python has sip convert the receiver of every event, and the timers of QtWebKit (``WebCore::SharedTimerQt``, a
    QObject built without RTTI) make that conversion read a null ``type_info`` in ``dynamic_cast``: QGIS 3.22 and
    3.28 built with QtWebKit died on signal 11 a few seconds after the dock opened (2026-11-29). So: the widgets
    under ``root``, those that come later under a watched widget (``ChildPolished``), the windows of the plugin
    parented to the window of ``root`` (watched for that), and those without a parent when a window takes the focus.
    """
    global _POLICY_CLASS
    from qgis.PyQt.QtCore import QObject, QEvent, Qt
    from qgis.PyQt.QtWidgets import (QApplication, QAbstractButton, QComboBox, QLabel, QLineEdit,
                                    QPlainTextEdit, QTextEdit, QWidget)
    try:
        if not isinstance(root, QWidget):
            return None
    except TypeError:
        return None
    current = getattr(root, '_filtermate_cursor_policy', None)
    if current is not None and current.active:
        return current
    if _POLICY_CLASS is None:
        class CursorPolicy(QObject):
            ADOPTED = '_filtermate_cursor_policy_id'  # dynamic property: a window without a parent already watched

            def __init__(self, owner):
                super().__init__(owner)
                self.root = weakref.ref(owner)
                self.package = __name__.rsplit('.ui.', 1)[0]
                self.active = True
                self.adopt(owner)
                self.watch_host()
                QApplication.instance().focusWindowChanged.connect(self.adopt_windows)

            def adopt(self, widget):
                """Watch ``widget`` and every widget under it (once polished, its children were not yet watched)."""
                for one in (widget, *widget.findChildren(QWidget)):
                    one.installEventFilter(self)  # installed again: Qt keeps one
                    self.apply(one)

            def watch_host(self):
                """The top window that holds ``root``: the plugin parents its panels and dialogs to it."""
                top = self.root()
                while top is not None and top.parentWidget() is not None:
                    top = top.parentWidget()
                if top is not None and top is not self.root():
                    top.installEventFilter(self)

            def adopt_windows(self, *_):
                """The plugin window made without a parent that takes the focus: no parent sends a ``ChildPolished``
                about it. Only that window is looked at: converting every top-level widget of the application at each
                change of focus is the walk that made sip read a null ``type_info`` (see above)."""
                if not self.active:
                    return
                window = QApplication.activeWindow()
                if (window is not None and window.parentWidget() is None
                        and window.property(self.ADOPTED) != id(self) and self.owns(window)):
                    window.setProperty(self.ADOPTED, id(self))
                    self.adopt(window)

            def owns(self, widget):
                owner = self.root()
                while widget is not None:
                    if widget is owner or type(widget).__module__.startswith(self.package + '.'):
                        return True
                    widget = widget.parentWidget()
                return False

            def apply(self, widget):
                if not self.active or not isinstance(widget, QWidget) or not self.owns(widget):
                    return
                if isinstance(widget, QAbstractButton):
                    shape = Qt.CursorShape.PointingHandCursor if widget.isEnabled() else Qt.CursorShape.ArrowCursor
                elif isinstance(widget, QLineEdit):
                    shape = Qt.CursorShape.IBeamCursor if widget.isEnabled() else Qt.CursorShape.ArrowCursor
                elif isinstance(widget, (QPlainTextEdit, QTextEdit)):
                    self.apply_text_viewport(widget)
                    return
                elif isinstance(widget, QComboBox):
                    shape = (Qt.CursorShape.PointingHandCursor if widget.isEnabled() and not widget.isEditable()
                             else Qt.CursorShape.ArrowCursor)
                elif isinstance(widget, QLabel) and '<a ' in widget.text().lower() and bool(
                        widget.textInteractionFlags() & Qt.TextInteractionFlag.LinksAccessibleByMouse):
                    shape = Qt.CursorShape.PointingHandCursor if widget.isEnabled() else Qt.CursorShape.ArrowCursor
                elif _is_one_of(widget, _HAND_CLASSES):
                    # Set at set-up, disabled or not: without this they kept the arrow once enabled.
                    shape = Qt.CursorShape.PointingHandCursor if widget.isEnabled() else Qt.CursorShape.ArrowCursor
                elif _is_one_of(widget, _TEXT_CLASSES):
                    shape = Qt.CursorShape.IBeamCursor if widget.isEnabled() else Qt.CursorShape.ArrowCursor
                else:
                    return  # sliders, drag handles, splitters and map tools keep their native cursors
                set_cursor_intent(widget, shape)

            @staticmethod
            def apply_text_viewport(widget):
                set_cursor_intent(widget.viewport(), Qt.CursorShape.IBeamCursor if widget.isEnabled()
                                  else Qt.CursorShape.ArrowCursor)

            def eventFilter(self, watched, event):  # noqa: N802 - Qt name
                if not self.active:
                    return False
                if event.type() in (QEvent.Type.Show, QEvent.Type.EnabledChange, QEvent.Type.Enter, QEvent.Type.StyleChange):
                    self.apply(watched)
                elif event.type() == QEvent.Type.ChildPolished:
                    child = event.child()
                    if isinstance(child, QWidget) and self.owns(child):
                        self.adopt(child)
                elif event.type() == QEvent.Type.ParentChange and watched is self.root():
                    self.watch_host()  # the dock is added to the main window after it is made
                return False

            def close(self):
                if not self.active:
                    return
                self.active = False  # the widgets still watched ignore it until it is deleted
                application = QApplication.instance()
                if application is not None:
                    try:
                        application.focusWindowChanged.disconnect(self.adopt_windows)
                    except (TypeError, RuntimeError):
                        pass
                for state in list(_STATES):
                    widget = state.widget()
                    try:
                        if widget is not None and self.owns(widget):
                            for token in list(state.leases):
                                state.release(token)
                    except RuntimeError:  # deleted, its busy state with it: the list of a layer that was removed, which
                        pass  # ``owns`` knows by its class alone, without asking Qt (2026-12-30)
                self.deleteLater()

        _POLICY_CLASS = CursorPolicy
    policy = _POLICY_CLASS(root)
    root._filtermate_cursor_policy = policy
    return policy
