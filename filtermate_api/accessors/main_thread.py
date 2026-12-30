"""Safe Qt main-thread dispatch.

QGIS layer mutations (``setSubsetString`` and the ``PublicAPI.apply_filter`` chain it sits behind) are **not
thread-safe** outside the Qt main thread (audit 2026-04-29): from another thread, they range from silent state
corruption to a crash of QGIS.

This module exposes :func:`run_on_main_thread` which:

* runs the call inline when invoked **from** the main thread (the
  usual case: the chat lives there);
* otherwise marshals the call via ``QMetaObject.invokeMethod`` to a
  hidden ``QObject`` living on the main thread, and waits via a
  :class:`threading.Event` for the result. Exceptions raised on the
  main thread re-raise on the caller's thread.

The timeout bounds the wait for the main thread to *start* the call. A
call still queued then is abandoned — it never runs, not even late and out
of order — and :class:`QGISBusy` is raised (retry later). A call
the main thread already started is waited for until it ends, so the caller
reports what really happened rather than an error for a change that lands
anyway.

When QGIS / Qt is not importable (the headless test harness), the
function runs the callable inline and emits a one-time warning so the
lack of true main-thread enforcement is not invisible.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Optional

logger = logging.getLogger("filtermate_api.accessors.main_thread")

_DEFAULT_TIMEOUT_SECONDS = 30.0
HELD_SECONDS = 10.0  # hold_main_thread: past them the main thread goes on, whatever the caller does


class QGISBusy(TimeoutError):
    """QGIS could not take the call now: nothing was changed, retry later.

    Raised when the main thread did not start a dispatched call in time
    (the call is dropped), and by the accessor while a FilterMate
    operation or filter task runs.
    """


# One-time guard so the headless-mode warning doesn't spam the log when
# the API is exercised in tests.
_HEADLESS_WARNED = False

try:  # pragma: no cover - exercised in QGIS, not in headless tests
    from qgis.PyQt.QtCore import (
        QCoreApplication,
        QMetaObject,
        QObject,
        Qt,
        QThread,
        Q_ARG,
        pyqtSlot,
    )

    # Headless test conftests install MagicMock objects in place of
    # ``qgis.PyQt.QtCore.*`` — the import succeeds but the symbols are
    # not real classes. Detect that and treat as headless so the
    # ``BlockingQueuedConnection`` path doesn't deadlock on a fake
    # ``QMetaObject.invokeMethod``.
    _HAS_QT = isinstance(QCoreApplication, type) and isinstance(QObject, type)
except Exception:  # pragma: no cover - headless path (no qgis at all)
    _HAS_QT = False


if _HAS_QT:  # pragma: no cover - QGIS-only

    class _MainThreadDispatcher(QObject):
        """QObject living on the main thread; runs invoked callables."""

        @pyqtSlot(object)
        def _run(self, fn: Callable[[], None]) -> None:
            # fn is a zero-arg wrapper (built in run_on_main_thread)
            # that captures the original args/kwargs and stores result
            # / exception in shared holders.
            fn()

    _dispatcher: Optional["_MainThreadDispatcher"] = None
    _dispatcher_lock = threading.Lock()

    def _get_dispatcher() -> "_MainThreadDispatcher":
        global _dispatcher
        with _dispatcher_lock:
            if _dispatcher is None:
                app = QCoreApplication.instance()
                if app is None:
                    raise RuntimeError(
                        "No QCoreApplication — cannot dispatch to main thread"
                    )
                _dispatcher = _MainThreadDispatcher()
                _dispatcher.moveToThread(app.thread())
            return _dispatcher

    def _post(wrapper: Callable[[], None]) -> None:
        QMetaObject.invokeMethod(
            _get_dispatcher(), "_run", Qt.ConnectionType.QueuedConnection, Q_ARG(object, wrapper)
        )


def run_on_main_thread(
    fn: Callable[..., Any],
    *args: Any,
    timeout: float = _DEFAULT_TIMEOUT_SECONDS,
    **kwargs: Any,
) -> Any:
    """Run ``fn(*args, **kwargs)`` on the Qt main thread.

    When already on the main thread the call runs inline (no Qt event
    queue trip). Otherwise the call is marshalled to a QObject living
    on the main thread and the worker blocks until it completes. When
    the main thread has not started it after ``timeout`` seconds, the
    call is dropped and :class:`QGISBusy` raised (see the module doc).

    Re-raises any exception raised by ``fn`` so the caller sees the
    original traceback (just on its own thread).

    Headless harness: when QGIS is not importable, runs inline and
    emits a one-time warning so production-vs-test divergence is
    visible in logs.
    """
    global _HEADLESS_WARNED

    if not _HAS_QT:
        if not _HEADLESS_WARNED:
            logger.warning(
                "filtermate_api.accessors.main_thread: QGIS/Qt not importable — "
                "running callable inline. Production deployments must "
                "run inside QGIS so the dispatcher can enforce main-thread."
            )
            _HEADLESS_WARNED = True
        return fn(*args, **kwargs)

    # QGIS path — exercised at runtime, not under unit tests.
    if QThread.currentThread() is _get_dispatcher().thread():  # pragma: no cover
        return fn(*args, **kwargs)
    return _dispatch(_post, fn, args, kwargs, timeout)  # pragma: no cover


def hold_main_thread(timeout: float = _DEFAULT_TIMEOUT_SECONDS) -> Callable[[], None]:
    """Have the main thread wait, for what another thread does with objects of its own that read the project.

    Call what is returned as soon as it is done, and ask nothing of the main thread before: it would answer only after
    ``HELD_SECONDS``. On the main thread, and without Qt, nothing waits.

    Raises:
        QGISBusy: The main thread was not there after ``timeout`` seconds: it will not wait, not even later.
    """
    if not _HAS_QT:
        return lambda: None
    if QThread.currentThread() is _get_dispatcher().thread():  # pragma: no cover
        return lambda: None
    return _hold(_post, timeout)  # pragma: no cover


def _hold(post: Callable[[Callable[[], None]], None], timeout: float) -> Callable[[], None]:
    lock = threading.Lock()
    state = {"abandoned": False}
    held, over = threading.Event(), threading.Event()

    def _wait() -> None:
        with lock:
            if state["abandoned"]:
                return
            held.set()
        if not over.wait(HELD_SECONDS):
            logger.warning("The main thread was held %.0f s, and goes on", HELD_SECONDS)

    post(_wait)
    if not held.wait(timeout):
        with lock:
            if not held.is_set():
                state["abandoned"] = True
                raise QGISBusy(f"the QGIS main thread was not there within {timeout:.0f}s")
    return over.set


def _dispatch(
    post: Callable[[Callable[[], None]], None],
    fn: Callable[..., Any],
    args: tuple,
    kwargs: dict,
    timeout: float,
) -> Any:
    """Hand ``fn(*args, **kwargs)`` to ``post`` (main thread queue) and wait for it.

    ``timeout`` bounds the wait for the call to START: a call still queued
    then is marked abandoned — its wrapper returns without calling ``fn``
    when the main thread reaches it — and :class:`QGISBusy` is raised. A
    call already running is waited for until it ends.
    """
    lock = threading.Lock()
    call = [fn, args, kwargs]
    del fn, args, kwargs  # what is given up holds nothing: a layer of the worker is not to go on the main thread
    state = {"started": False, "abandoned": False}
    result_holder: list = []
    error_holder: list = []
    done = threading.Event()

    def _wrapper() -> None:
        with lock:
            if state["abandoned"]:
                return  # the caller gave up: running now would apply a change reported as failed
            state["started"] = True
            function, given, named = call
            call.clear()
        try:
            result_holder.append(function(*given, **named))
        except Exception as exc:  # noqa: BLE001 - re-raised below
            error_holder.append(exc)
        finally:
            done.set()

    post(_wrapper)
    if not done.wait(timeout=timeout):
        with lock:
            if not state["started"]:
                state["abandoned"] = True
                call.clear()
                raise QGISBusy(
                    f"the QGIS main thread did not take the call within {timeout:.0f}s "
                    f"(busy with a long task): nothing was changed, retry later"
                )
        done.wait()  # running on the main thread: report its real outcome
    if error_holder:
        raise error_holder[0]
    return result_holder[0] if result_holder else None


def reset_for_tests() -> None:
    """Reset module state — used by tests that monkeypatch ``_HAS_QT``."""
    global _HEADLESS_WARNED
    _HEADLESS_WARNED = False
