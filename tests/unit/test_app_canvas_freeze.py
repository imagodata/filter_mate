# -*- coding: utf-8 -*-
"""
PERF 2026-09-12: the canvas is frozen while a filter task runs and thawed once
at the end (taskCompleted / taskTerminated / watchdog). The two methods are
extracted from filter_mate_app.py with ast, like the other app tests, so the
plugin module itself is never imported.
"""
import ast
import gc
import types
import weakref
from pathlib import Path
from unittest.mock import MagicMock

import pytest

_APP = Path(__file__).resolve().parents[2] / "filter_mate_app.py"


def _extract(names, namespace):
    tree = ast.parse(_APP.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef))
    methods = [node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert len(methods) == len(names)
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(_APP), "exec"), namespace)
    return namespace


class _App:
    """Weak-referenceable stand-in for FilterMateApp."""
    TASK_BUTTONS = {'filter': 'pushButton_action_filter', 'unfilter': 'pushButton_action_unfilter'}
    dockwidget = None


def _app():
    fake_iface = MagicMock()
    canvas = fake_iface.mapCanvas.return_value
    canvas.isFrozen.return_value = False
    canvas.freeze.side_effect = lambda flag: setattr(canvas.isFrozen, "return_value", flag)
    timer = MagicMock()
    namespace = _extract(
        ["_freeze_canvas_for_task", "_unfreeze_canvas_after_task", "_set_task_button_down"],
        {"iface": fake_iface, "QTimer": timer, "logger": MagicMock(), "weakref": weakref,
         "CANVAS_FREEZE_WATCHDOG_MS": 600000},
    )
    app = _App()
    for name in ("_freeze_canvas_for_task", "_unfreeze_canvas_after_task", "_set_task_button_down"):
        setattr(app, name, types.MethodType(namespace[name], app))
    return app, canvas, timer


@pytest.mark.unit
class TestCanvasFreezeDuringTask:

    def test_freeze_then_thaw_refreshes_once(self):
        app, canvas, timer = _app()

        token = app._freeze_canvas_for_task("filter")

        canvas.stopRendering.assert_called_once()
        canvas.freeze.assert_called_once_with(True)
        timer.singleShot.assert_called_once()
        assert timer.singleShot.call_args.args[0] == 600000

        app._unfreeze_canvas_after_task(token)
        app._unfreeze_canvas_after_task(token)  # taskCompleted and taskTerminated both fire at most once each

        assert canvas.freeze.call_args_list[-1].args == (False,)
        canvas.refresh.assert_called_once()

    def test_stale_token_does_not_thaw_a_newer_freeze(self):
        app, canvas, timer = _app()
        first = app._freeze_canvas_for_task("filter")
        second = app._freeze_canvas_for_task("filter")

        app._unfreeze_canvas_after_task(first)

        assert canvas.isFrozen() is True
        app._unfreeze_canvas_after_task(second)
        assert canvas.isFrozen() is False

    def test_already_thawed_canvas_is_not_refreshed_again(self):
        app, canvas, timer = _app()
        token = app._freeze_canvas_for_task("filter")
        canvas.freeze(False)  # apply_pending_subset_requests thawed it already

        app._unfreeze_canvas_after_task(token)

        canvas.refresh.assert_not_called()

    def test_watchdog_thaws_and_warns(self):
        app, canvas, timer = _app()
        token = app._freeze_canvas_for_task("filter")
        watchdog = timer.singleShot.call_args.args[1]

        watchdog()

        assert canvas.isFrozen() is False
        canvas.refresh.assert_called_once()
        app._unfreeze_canvas_after_task(token)
        canvas.refresh.assert_called_once()

    def test_failed_thaw_keeps_the_token_for_a_retry(self):
        app, canvas, timer = _app()
        token = app._freeze_canvas_for_task("filter")
        canvas.freeze.side_effect = [RuntimeError("wrapped C/C++ object has been deleted")]

        app._unfreeze_canvas_after_task(token)
        assert app._canvas_frozen_token == token

        canvas.freeze.side_effect = lambda flag: setattr(canvas.isFrozen, "return_value", flag)
        app._unfreeze_canvas_after_task(token)
        assert app._canvas_frozen_token is None
        canvas.refresh.assert_called_once()

    def test_watchdog_does_not_keep_the_app_alive(self):
        app, canvas, timer = _app()
        app._freeze_canvas_for_task("filter")
        watchdog = timer.singleShot.call_args.args[1]
        ref = weakref.ref(app)
        del app
        gc.collect()  # the bound methods stored on the stand-in form a cycle

        assert ref() is None
        watchdog()  # nothing to thaw any more, must not raise


def _app_with_cursor():
    """Same stand-in, with owned widget cursor leases instead of the global application stack."""
    fake_iface = MagicMock()
    canvas = fake_iface.mapCanvas.return_value
    canvas.isFrozen.return_value = False
    canvas.freeze.side_effect = lambda flag: setattr(canvas.isFrozen, "return_value", flag)
    leases = []
    def create(widgets):
        lease = MagicMock()
        leases.append(lease)
        return lease
    cursors = types.SimpleNamespace(create=MagicMock(side_effect=create), leases=leases)
    namespace = _extract(
        ["_freeze_canvas_for_task", "_unfreeze_canvas_after_task", "_set_task_button_down"],
        {"iface": fake_iface, "QTimer": MagicMock(), "logger": MagicMock(), "weakref": weakref,
         "CANVAS_FREEZE_WATCHDOG_MS": 600000, 'CursorLease': cursors.create},
    )
    app = _App()
    for name in ("_freeze_canvas_for_task", "_unfreeze_canvas_after_task", "_set_task_button_down"):
        setattr(app, name, types.MethodType(namespace[name], app))
    return app, cursors


@pytest.mark.unit
class TestBusyCursorDuringTask:

    def test_cursor_set_on_freeze_and_restored_once_on_thaw(self):
        app, cursors = _app_with_cursor()
        token = app._freeze_canvas_for_task("filter")
        cursors.create.assert_called_once()

        app._unfreeze_canvas_after_task(token)
        app._unfreeze_canvas_after_task(token)
        cursors.leases[0].close.assert_called_once()

    def test_superseding_task_restores_the_previous_cursor_first(self):
        app, cursors = _app_with_cursor()
        app._freeze_canvas_for_task("filter")
        second = app._freeze_canvas_for_task("unfilter")
        # one restore for the superseded freeze, two sets in total, never a stacked override
        assert cursors.create.call_count == 2
        cursors.leases[0].close.assert_called_once()
        cursors.leases[1].close.assert_not_called()

        app._unfreeze_canvas_after_task(second)
        cursors.leases[1].close.assert_called_once()

    def test_stale_token_does_not_restore_the_cursor(self):
        app, cursors = _app_with_cursor()
        first = app._freeze_canvas_for_task("filter")
        app._freeze_canvas_for_task("filter")
        app._unfreeze_canvas_after_task(first)
        cursors.leases[1].close.assert_not_called()


@pytest.mark.unit
class TestTaskButtonPressedDuringTask:

    def test_filter_button_is_down_from_freeze_to_thaw(self):
        app, qapp = _app_with_cursor()
        app.dockwidget = MagicMock()
        token = app._freeze_canvas_for_task("filter")
        app.dockwidget.pushButton_action_filter.setDown.assert_called_once_with(True)
        app.dockwidget.pushButton_action_unfilter.setDown.assert_not_called()

        app._unfreeze_canvas_after_task(token)
        assert app.dockwidget.pushButton_action_filter.setDown.call_args_list[-1].args == (False,)

    def test_reset_task_has_no_button_and_the_watchdog_still_restores(self):
        app, qapp = _app_with_cursor()
        app.dockwidget = MagicMock()
        token = app._freeze_canvas_for_task("reset")
        app.dockwidget.pushButton_action_filter.setDown.assert_not_called()
        app._unfreeze_canvas_after_task(token, watchdog_task="reset")
        app.dockwidget.pushButton_action_filter.setDown.assert_not_called()

    @pytest.mark.parametrize("next_task", ["native_filter", "unfilter"])
    def test_superseding_task_releases_the_previous_button(self, next_task):
        """A filter canceled by a newer task thaws with a stale token: its button is released when superseded."""
        app, _ = _app_with_cursor()
        app.dockwidget = MagicMock()
        first = app._freeze_canvas_for_task("filter")
        second = app._freeze_canvas_for_task(next_task)
        app._unfreeze_canvas_after_task(first)  # the canceled filter: stale, a no-op
        assert app.dockwidget.pushButton_action_filter.setDown.call_args_list[-1].args == (False,)
        app._unfreeze_canvas_after_task(second)
        assert app.dockwidget.pushButton_action_filter.setDown.call_args_list[-1].args == (False,)

    def test_missing_dockwidget_is_harmless(self):
        app, qapp = _app_with_cursor()
        app.dockwidget = None
        token = app._freeze_canvas_for_task("unfilter")
        app._unfreeze_canvas_after_task(token)
