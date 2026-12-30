"""Owned cursor lifetimes and plugin-only cursor policy on real Qt widgets."""
import importlib

import pytest

from .widgets.test_agent_panel_ux_qt import QtCore, QtWidgets, _APP, _PKG, real_qt_icons  # noqa: F401

cursors = importlib.import_module(_PKG + '.ui.cursors')
Qt = QtCore.Qt
pytestmark = pytest.mark.unit


@pytest.fixture
def controls(real_qt_icons):
    root = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(root)
    button, edit = QtWidgets.QPushButton('Run', root), QtWidgets.QLineEdit(root)
    text, combo = QtWidgets.QPlainTextEdit(root), QtWidgets.QComboBox(root)
    drag = QtWidgets.QWidget(root)
    drag.setCursor(Qt.CursorShape.SizeHorCursor)
    for widget in (button, edit, text, combo, drag):
        layout.addWidget(widget)
    policy = cursors.install_cursor_policy(root)
    root.show()
    _APP.processEvents()
    yield root, policy, button, edit, text, combo, drag
    policy.close()
    root.close()
    root.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_buttons_text_and_special_controls_have_the_right_cursor(controls):
    root, policy, button, edit, text, combo, drag = controls
    assert button.cursor().shape() == Qt.CursorShape.PointingHandCursor
    button.setEnabled(False)
    assert button.cursor().shape() == Qt.CursorShape.ArrowCursor
    button.setEnabled(True)
    assert button.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert edit.cursor().shape() == Qt.CursorShape.IBeamCursor
    assert text.viewport().cursor().shape() == Qt.CursorShape.IBeamCursor
    assert combo.cursor().shape() == Qt.CursorShape.PointingHandCursor
    combo.setEditable(True)
    policy.apply(combo)
    assert combo.lineEdit().cursor().shape() == Qt.CursorShape.IBeamCursor
    assert drag.cursor().shape() == Qt.CursorShape.SizeHorCursor


def test_late_controls_are_covered_without_changing_other_windows(controls):
    root, policy, *_ = controls
    later = QtWidgets.QPushButton('Late', root)
    later.show()
    _APP.processEvents()
    assert later.cursor().shape() == Qt.CursorShape.PointingHandCursor
    foreign = QtWidgets.QPushButton('Other plugin')
    foreign.setCursor(Qt.CursorShape.CrossCursor)
    foreign.show()
    _APP.processEvents()
    assert foreign.cursor().shape() == Qt.CursorShape.CrossCursor
    foreign.close()
    foreign.deleteLater()


@pytest.mark.parametrize('reverse', [False, True])
def test_overlapping_cursors_can_finish_in_either_order(controls, reverse):
    button = controls[2]
    first = cursors.CursorLease([button])
    second = cursors.CursorLease([button], Qt.CursorShape.WaitCursor)
    assert button.cursor().shape() == Qt.CursorShape.WaitCursor
    if reverse:
        second.close()
        assert button.cursor().shape() == Qt.CursorShape.BusyCursor
        first.close()
    else:
        first.close()
        assert button.cursor().shape() == Qt.CursorShape.WaitCursor
        second.close()
    assert button.cursor().shape() == Qt.CursorShape.PointingHandCursor
    first.close()
    second.close()


def test_another_owners_explicit_cursor_wins_and_inherited_cursors_follow_the_current_parent(controls):
    root, _, *rest = controls
    child = QtWidgets.QWidget(root)
    root.setCursor(Qt.CursorShape.CrossCursor)
    assert not child.testAttribute(Qt.WidgetAttribute.WA_SetCursor)
    lease = cursors.CursorLease([child])
    root.setCursor(Qt.CursorShape.SizeAllCursor)
    lease.close()
    assert not child.testAttribute(Qt.WidgetAttribute.WA_SetCursor)
    assert child.cursor().shape() == Qt.CursorShape.SizeAllCursor
    lease = cursors.CursorLease([child])
    child.setCursor(Qt.CursorShape.CrossCursor)
    lease.close()
    assert child.cursor().shape() == Qt.CursorShape.CrossCursor


def test_errors_and_plugin_busy_states_do_not_pop_another_plugins_global_override(controls):
    root, _, button, *_ = controls
    _APP.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        with pytest.raises(ValueError):
            with cursors.CursorLease([root, button]):
                assert _APP.overrideCursor().shape() == Qt.CursorShape.WaitCursor
                raise ValueError('failed read')
        assert _APP.overrideCursor().shape() == Qt.CursorShape.WaitCursor
        assert button.cursor().shape() == Qt.CursorShape.PointingHandCursor
    finally:
        _APP.restoreOverrideCursor()


def test_busy_keys_are_idempotent_and_restore_the_latest_enabled_state(controls):
    button = controls[2]
    cursors.set_widget_busy(button, True)
    cursors.set_widget_busy(button, True)
    assert len(button._filtermate_cursor_state.leases) == 1
    button.setEnabled(False)
    assert button.cursor().shape() == Qt.CursorShape.BusyCursor
    cursors.set_cursor_intent(button, Qt.CursorShape.PointingHandCursor)  # a theme refresh during the operation
    assert button.cursor().shape() == Qt.CursorShape.BusyCursor
    cursors.set_widget_busy(button, False)
    assert button.cursor().shape() == Qt.CursorShape.ArrowCursor
    button.setEnabled(True)
    assert button.cursor().shape() == Qt.CursorShape.PointingHandCursor


def test_compound_expression_loading_covers_children_and_restores_editor_intent(controls):
    root, _, _, edit, *_ = controls
    cursors.set_widget_busy(root, True)
    assert edit.cursor().shape() == Qt.CursorShape.BusyCursor
    cursors.set_widget_busy(root, False)
    assert edit.cursor().shape() == Qt.CursorShape.IBeamCursor


def test_plugin_dialogs_outside_the_dock_receive_the_policy(controls):
    root, policy, *_ = controls
    dialog_class = type('PluginDialog', (QtWidgets.QDialog,), {'__module__': _PKG + '.ui.dialogs.example'})
    dialog = dialog_class()
    button = QtWidgets.QPushButton('Apply', dialog)
    dialog.show()
    _APP.processEvents()
    assert button.cursor().shape() == Qt.CursorShape.PointingHandCursor
    dialog.close()
    dialog.deleteLater()


def test_the_policy_watches_its_widgets_not_the_application(controls, monkeypatch):
    """A filter of the application has sip convert the receiver of every event: the timers of QtWebKit (a QObject
    without RTTI) made that conversion crash QGIS 3.22 and 3.28 on signal 11 once the dock was open (2026-11-29)."""
    root, policy, button, *_ = controls
    seen = []
    original = type(policy).eventFilter

    def spy(self, watched, event):
        seen.append(watched)
        return original(self, watched, event)
    monkeypatch.setattr(type(policy), 'eventFilter', spy)
    foreign = QtCore.QObject()
    foreign.startTimer(0)
    button.setEnabled(False)
    button.setEnabled(True)
    for _ in range(5):
        _APP.processEvents()
    assert any(watched is button for watched in seen)  # the spy sees what the policy is given
    assert not any(watched is foreign for watched in seen)


def test_unload_restores_owned_cursors_and_completion_after_widget_deletion_is_safe(controls):
    root, policy, button, *_ = controls
    lease = cursors.CursorLease([button])
    policy.close()
    assert button.cursor().shape() == Qt.CursorShape.PointingHandCursor
    lease.close()
    orphan = QtWidgets.QPushButton('Removed', root)
    lease = cursors.CursorLease([orphan])
    orphan.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    lease.close()


def test_a_busy_list_deleted_with_its_layer_does_not_stop_the_unload(controls):
    """2026-12-30: the list of a layer in « Several » is a class of the plugin, so ``owns`` says yes without asking Qt; removed
    with its layer while its cursor was busy, it raised in ``close``, and the dock left the rest of its teardown undone."""
    root, policy, button, edit, text, combo, drag = controls
    kept = type('ListWidgetWrapper', (QtWidgets.QListWidget,), {'__module__': _PKG + '.ui.widgets.custom_widgets'})
    shapes = {widget: widget.cursor().shape() for widget in (button, edit, combo, drag, root, text)}
    # Several of each, one after the other: the states are a set without an order, and one deleted list must not keep
    # any of the others busy, whichever comes first.
    lists = [kept(root) for _ in shapes]
    held = [cursors.CursorLease([widget]) for pair in zip(lists, shapes) for widget in pair]
    for listed in lists:
        listed.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    with pytest.raises(RuntimeError):
        lists[0].cursor()  # the wrapper of Python is still held, Qt's list is gone
    assert policy.owns(lists[0]) and button.cursor().shape() == Qt.CursorShape.BusyCursor
    policy.close()
    assert not policy.active
    assert {widget: widget.cursor().shape() for widget in shapes} == shapes
    for lease in held:
        lease.close()


def test_a_deleted_widget_does_not_leave_the_others_of_its_lease_busy(controls):
    """2026-12-30: ``with CursorLease([dock, viewport])`` raised on the deleted one, and never gave the first back."""
    root, policy, button, *_ = controls
    gone = QtWidgets.QWidget(root)
    gone.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    with cursors.CursorLease([button, gone]):
        assert button.cursor().shape() == Qt.CursorShape.BusyCursor
    assert button.cursor().shape() == Qt.CursorShape.PointingHandCursor


@pytest.mark.parametrize('name, enabled_shape', [('QgsFieldExpressionWidget', Qt.CursorShape.PointingHandCursor),
                                                 ('QgsProjectionSelectionWidget', Qt.CursorShape.PointingHandCursor),
                                                 ('QgsDoubleSpinBox', Qt.CursorShape.IBeamCursor)])
def test_qgis_widgets_set_disabled_get_their_cursor_back_once_enabled(controls, name, enabled_shape):
    """The dock sets their cursor at set-up (``configure_other_widgets``), forcing the arrow on a disabled one; the
    policy did not follow them, so they kept the arrow once enabled."""
    root, *_ = controls
    base = QtWidgets.QDoubleSpinBox if name == 'QgsDoubleSpinBox' else QtWidgets.QWidget
    widget = type(name, (base,), {})(root)
    widget.setEnabled(False)
    widget.show()
    _APP.processEvents()
    cursors.set_cursor_intent(widget, enabled_shape)
    assert widget.cursor().shape() == Qt.CursorShape.ArrowCursor
    widget.setEnabled(True)
    _APP.processEvents()
    assert widget.cursor().shape() == enabled_shape


def test_only_the_window_taking_the_focus_is_looked_at(controls, monkeypatch):
    root, policy, *_ = controls
    asked = []
    monkeypatch.setattr(QtWidgets.QApplication, 'topLevelWidgets', staticmethod(lambda: asked.append(1) or []))
    policy.adopt_windows()
    assert asked == []  # the walk over every top-level widget is gone
    dialog_class = type('PluginDialog', (QtWidgets.QDialog,), {'__module__': _PKG + '.ui.dialogs.example'})
    dialog = dialog_class()
    button = QtWidgets.QPushButton('Apply', dialog)
    dialog.show()
    dialog.activateWindow()
    _APP.processEvents()
    policy.adopt_windows()
    assert button.cursor().shape() == Qt.CursorShape.PointingHandCursor
    dialog.close()
    dialog.deleteLater()


def test_the_busy_cursor_of_a_read_after_a_click_on_the_map_shows_over_the_canvas(controls, monkeypatch):
    """A synchronous read started by a click on the canvas (a point cloud object, a quick publish): the lease covers
    the viewport of the canvas, taken from ``iface``, and gives its cursor back."""
    import ast
    import contextlib
    import pathlib
    import sys
    import types
    root, *_ = controls
    viewport = QtWidgets.QWidget(root)
    canvas = types.SimpleNamespace(viewport=lambda: viewport)
    monkeypatch.setitem(sys.modules, 'qgis.utils', types.SimpleNamespace(
        iface=types.SimpleNamespace(mapCanvas=lambda: canvas)))
    assert cursors.canvas_viewport() is viewport
    source = pathlib.Path(cursors.__file__).parents[1].joinpath('ui', 'controllers', 'coverage_mode_controller.py')
    tree = ast.parse(source.read_text(encoding='utf-8'))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == '_wait_cursor')
    function.decorator_list = []  # contextlib is applied below, the relative import is pointed at the private package
    namespace = {'__package__': _PKG + '.ui.controllers'}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])), 'wait', 'exec'), namespace)
    wait_cursor = contextlib.contextmanager(namespace['_wait_cursor'])
    with wait_cursor(root):
        assert viewport.cursor().shape() == Qt.CursorShape.BusyCursor
        assert root.cursor().shape() == Qt.CursorShape.BusyCursor
    assert not viewport.testAttribute(Qt.WidgetAttribute.WA_SetCursor)


def test_without_iface_there_is_no_canvas_viewport(monkeypatch):
    import sys
    import types
    monkeypatch.setitem(sys.modules, 'qgis.utils', types.SimpleNamespace(iface=None))
    assert cursors.canvas_viewport() is None
