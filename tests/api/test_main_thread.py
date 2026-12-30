"""Tests for ``filtermate_api.accessors.main_thread.run_on_main_thread`` — P0-B.

The helper has two paths:

1. **Headless** — QGIS / Qt is not importable (or only mocked). The
   function runs the callable inline and emits a one-time warning.
2. **QGIS-loaded** — exercised at runtime, not under the headless test
   harness (``pragma: no cover`` markers in the source).

Tests below cover (1) and the wiring on the accessor side: that
``QGISFilterMateAccessor.apply_filter``
goes through the helper rather than calling ``setSubsetString``
straight from a worker thread.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from filtermate_api.accessors import main_thread
from filtermate_api.accessors.main_thread import run_on_main_thread


# ---------------------------------------------------------------------------
# Headless path — what the unit-test harness actually exercises
# ---------------------------------------------------------------------------


class TestHeadlessInline:
    def setup_method(self) -> None:
        main_thread.reset_for_tests()

    def test_runs_callable_inline_and_returns_result(self):
        # _HAS_QT is False under conftest mocks (QCoreApplication is a
        # MagicMock instance, not a class). The call should run inline.
        captured = []

        def _fn(a, b, *, c):
            captured.append((a, b, c))
            return a + b + c

        result = run_on_main_thread(_fn, 1, 2, c=3)
        assert result == 6
        assert captured == [(1, 2, 3)]

    def test_propagates_exception_from_callable(self):
        def _explode():
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            run_on_main_thread(_explode)

    def test_one_time_headless_warning(self, caplog):
        with caplog.at_level("WARNING", logger="filtermate_api.accessors.main_thread"):
            run_on_main_thread(lambda: None)
            run_on_main_thread(lambda: None)
            run_on_main_thread(lambda: None)
        warnings = [r for r in caplog.records if "QGIS/Qt not importable" in r.message]
        # Exactly one warning across three calls — gate via _HEADLESS_WARNED.
        assert len(warnings) == 1, (
            f"Expected one headless warning, got {len(warnings)}"
        )

    def test_zero_args_callable(self):
        # The wrapper used by QMetaObject.invokeMethod expects a no-arg
        # closure; verify the inline path handles a no-arg callable.
        called = []
        run_on_main_thread(lambda: called.append("x"))
        assert called == ["x"]


# ---------------------------------------------------------------------------
# Wiring: ``QGISFilterMateAccessor`` routes via run_on_main_thread
# ---------------------------------------------------------------------------


class TestAccessorRoutesThroughDispatcher:
    def setup_method(self) -> None:
        main_thread.reset_for_tests()

    def _make_accessor(self):
        # Lazy import — avoids picking up Qt mocks before conftest runs.
        from filtermate_api.accessors.qgis import QGISFilterMateAccessor

        public_api = MagicMock()
        public_api.apply_filter.return_value = True
        plugin = MagicMock()
        return QGISFilterMateAccessor(public_api=public_api, plugin=plugin), public_api

    def test_apply_filter_dispatches_via_main_thread_helper(self):
        accessor, public_api = self._make_accessor()

        from filtermate_api.accessors.qgis import _unless_busy
        with patch(
            "filtermate_api.accessors.qgis.run_on_main_thread",
            wraps=run_on_main_thread,
        ) as spy, patch("filtermate_api.accessors.qgis._unless_busy", wraps=_unless_busy) as guard:
            ok = accessor.apply_filter("Layer", "expr", "test")

        assert ok is True
        # Helper was called exactly once for apply_filter.
        assert spy.call_count == 1
        # One callable is dispatched (NOT the result of calling anything): the
        # protected layers check, the busy guard and the public_api method all
        # run inside it, on the main thread.
        assert len(spy.call_args.args) == 1 and not spy.call_args.kwargs
        assert guard.call_count == 1
        assert guard.call_args.args == (public_api.apply_filter,)
        # Original kwargs preserved.
        assert guard.call_args.kwargs == {
            "layer_name": "Layer",
            "filter_expr": "expr",
            "source_plugin": "test",
        }
        # Public API was actually invoked downstream.
        public_api.apply_filter.assert_called_once_with(
            layer_name="Layer", filter_expr="expr", source_plugin="test"
        )

    def test_apply_filter_returns_false_on_public_api_false(self):
        accessor, public_api = self._make_accessor()
        public_api.apply_filter.return_value = False

        ok = accessor.apply_filter("Layer", "expr", "test")
        assert ok is False

# ---------------------------------------------------------------------------
# Queued call past its timeout (audit 2026-10): dropped, never run late
# ---------------------------------------------------------------------------


class TestDispatchTimeout:
    """``_dispatch`` is the Qt path minus Qt: ``post`` stands for the main thread queue."""

    def test_call_not_started_in_time_is_dropped_and_reported_busy(self):
        queued = []
        calls = []
        with pytest.raises(main_thread.QGISBusy):
            main_thread._dispatch(queued.append, calls.append, ("change",), {}, 0.05)
        # The main thread reaches the queued call later: it must not run.
        queued[0]()
        assert calls == []

    def test_a_dropped_call_holds_nothing_of_what_it_was_given(self):
        """2026-12-30: a layer of the worker held by the queued call was deleted on the main thread."""
        import weakref

        class Layer:
            pass

        def ask(queue, seen):
            layer = Layer()
            seen.append(weakref.ref(layer))
            try:
                main_thread._dispatch(queue.append, lambda *given, **named: None, (layer,), {"other": layer}, 0.05)
            except main_thread.QGISBusy:
                return True
            return False

        queued, seen = [], []
        busy = ask(queued, seen)
        gone = seen[0]() is None  # before the main thread reaches the call
        assert (busy, len(queued), gone) == (True, 1, True)

    def test_busy_is_a_timeout_error(self):
        # Callers catching TimeoutError keep working.
        assert issubclass(main_thread.QGISBusy, TimeoutError)

    def test_call_started_before_the_timeout_is_waited_for(self):
        import threading
        import time

        def post(wrapper):
            threading.Thread(target=wrapper).start()

        def slow():
            time.sleep(0.3)
            return "done"

        # The main thread took the call in time and it outlives the timeout:
        # its real outcome is returned, not an error for a landed change.
        assert main_thread._dispatch(post, slow, (), {}, 0.05) == "done"

    def test_exception_of_the_call_is_reraised(self):
        def explode():
            raise ValueError("bad layer")

        with pytest.raises(ValueError, match="bad layer"):
            main_thread._dispatch(lambda wrapper: wrapper(), explode, (), {}, 1.0)

    def test_result_and_arguments_go_through(self):
        result = main_thread._dispatch(lambda wrapper: wrapper(), lambda a, b=0: a + b, (2,), {"b": 3}, 1.0)
        assert result == 5


class TestHeld:
    """``_hold`` is the Qt path of hold_main_thread minus Qt: ``post`` stands for the main thread queue."""

    def test_the_main_thread_waits_until_it_is_let_go(self):
        import threading
        seen = []

        def post(wrapper):
            def main():
                wrapper()
                seen.append("goes on")
            threads.append(threading.Thread(target=main))
            threads[-1].start()

        threads = []
        let_go = main_thread._hold(post, 5.0)
        threads[0].join(0.05)
        seen.append("done")
        let_go()
        threads[0].join(5.0)
        assert seen == ["done", "goes on"]

    def test_a_main_thread_that_comes_too_late_does_not_wait(self):
        queued = []
        with pytest.raises(main_thread.QGISBusy):
            main_thread._hold(queued.append, 0.05)
        queued[0]()  # returns at once

    def test_the_main_thread_goes_on_whatever_the_caller_does(self, monkeypatch):
        import threading
        monkeypatch.setattr(main_thread, "HELD_SECONDS", 0.05)
        threads = []

        def post(wrapper):
            threads.append(threading.Thread(target=wrapper))
            threads[-1].start()

        main_thread._hold(post, 5.0)
        threads[0].join(5.0)
        assert not threads[0].is_alive()

    def test_without_qt_nothing_waits(self, monkeypatch):
        monkeypatch.setattr(main_thread, "_HAS_QT", False)
        assert main_thread.hold_main_thread(timeout=0.05)() is None
