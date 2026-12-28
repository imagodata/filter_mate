# -*- coding: utf-8 -*-
"""Streams a provider response through ``QgsNetworkAccessManager``.

It follows the proxy and SSL settings of QGIS, and never blocks the interface.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Callable, Optional

from qgis.core import QgsNetworkAccessManager, QgsSettings
from qgis.PyQt.QtCore import QByteArray, QObject, QTimer, QUrl
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest

from ...core.agent.messages import (
    ERROR_NETWORK, ERROR_STREAM, REASON_CUT, REASON_HOST, REASON_REDIRECT, REASON_REFUSED, REASON_TIMEOUT, REASON_TLS,
    REASON_UNREADABLE, ProviderError, StreamEvent, StreamFailure, TurnComplete,
)
from ...core.agent.providers.base import HttpRequest, error_from_response

logger = logging.getLogger("FilterMate.agent")
MAX_ERROR_BODY = 64 * 1024
# FilterMate Cloud gives an answer 800 s by default, 900 s at most (STREAM_SECONDS), and all of it may be one silence: the
# input of a tool comes once a whole parameter is written. Shorter, this would cut an answer that is coming, and counted.
IDLE_TIMEOUT_MS = 920_000
# Failures of the network that may pass by themselves: the chat sends the request again (core/agent/chat_engine.py).
# Not a refused connection (a local server not started), an unknown host or a TLS error: those wait for the user. By
# name, so that one missing from a build of Qt is left out rather than breaking the import.
_TRANSIENT_ERRORS = ("RemoteHostClosedError", "TimeoutError", "TemporaryNetworkFailureError",
                     "NetworkSessionFailedError", "ProxyConnectionClosedError", "ProxyTimeoutError",
                     "UnknownNetworkError")


def _transient(error) -> bool:
    return any(error == getattr(QNetworkReply.NetworkError, name, None) for name in _TRANSIENT_ERRORS)


def _is(error, *names: str) -> bool:
    """Whether ``error`` is one of the errors of Qt called ``names``; one missing from a build of Qt is left out."""
    return any(error == getattr(QNetworkReply.NetworkError, name, None) for name in names)


def network_reason(error) -> str:
    """The ``REASON_*`` of a failure of the network of Qt, "" when none tells the user more than its text."""
    if _is(error, "ConnectionRefusedError"):
        return REASON_REFUSED
    if _is(error, "HostNotFoundError"):
        return REASON_HOST
    if _is(error, "SslHandshakeFailedError", "SslInternalError", "SslInvalidUserDataError"):
        return REASON_TLS
    return ""  # a timeout to connect, a proxy: the text of Qt says it, and the panel says "could not be reached"


# Where QGIS keeps its network timeout: ``network/network-timeout`` since 3.30, the second before.
_TIMEOUT_KEYS = ("network/network-timeout", "qgis/networkAndProxy/networkTimeout")


@contextmanager
def _patience(at_least_ms: int):
    """Yields the timeout in force for the request about to be made, in ms (0: none).

    QGIS gives each request the network timeout of its options (60 s by default) at the moment it is made, and
    overrides the one of the request itself: a model that is slow to say its first word was cut before the timer of
    this plugin (``IDLE_TIMEOUT_MS``) could. Only while the request is made, the timeout QGIS holds is raised to
    ``at_least_ms``, then put back. What the user set higher (or 0, no limit) stays. ``setTimeout`` writes the option
    too: the options that were not in the profile are removed again, so that the profile of the user is as it was."""
    manager = QgsNetworkAccessManager
    previous = manager.timeout() if hasattr(manager, "timeout") and hasattr(manager, "setTimeout") else None
    raised = previous is not None and 0 < previous < at_least_ms
    if not raised:
        yield previous or 0
        return
    settings = QgsSettings()
    absent = [key for key in _TIMEOUT_KEYS if not settings.contains(key)]
    manager.setTimeout(at_least_ms)
    try:
        yield at_least_ms
    finally:
        manager.setTimeout(previous)
        cleaner = QgsSettings()
        for key in absent:
            if cleaner.contains(key):
                cleaner.remove(key)


class QtStreamingRequest(QObject):
    """One POST; ``on_event`` gets the events and exactly one final event, then this object goes away."""

    def __init__(self, request: HttpRequest, parser, on_event: Callable[[StreamEvent], None],
                 idle_timeout_ms: int = IDLE_TIMEOUT_MS, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._parser = parser
        self._on_event = on_event
        self._over = False
        self._idle_timeout_ms = idle_timeout_ms
        self._qgis_wait_s = 0.0  # the timeout QGIS gave the request (``_patience``)
        self._disposed = False
        self._announced = False  # what the headers of the answer say of it was given to the parser
        self._error_body = bytearray()
        self._idle = QTimer(self)
        self._idle.setSingleShot(True)
        self._idle.setInterval(idle_timeout_ms)
        self._idle.timeout.connect(self._on_idle)

        network_request = QNetworkRequest(QUrl(request.url))
        for name, value in request.headers.items():
            network_request.setRawHeader(name.encode("ascii"), value.encode("utf-8"))
        # The key is in the headers: it never follows a redirection.
        network_request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                                     QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        with _patience(idle_timeout_ms) as in_force:
            self._qgis_wait_s = in_force / 1000
            self._reply = QgsNetworkAccessManager.instance().post(network_request, QByteArray(request.body))
        self._reply.readyRead.connect(self._on_ready_read)
        self._reply.finished.connect(self._on_finished)
        self._idle.start()

    def abort(self) -> None:
        """Stop now; no event comes afterwards."""
        if self._disposed:
            return
        self._over = True
        self._idle.stop()
        self._reply.abort()
        self._dispose()

    def _dispose(self) -> None:
        """Nothing keeps the engine, the session or the key alive once the response is over."""
        if self._disposed:
            return
        self._disposed = True
        self._idle.stop()
        self._on_event = lambda event: None
        self._parser = None
        self._reply.deleteLater()
        self.deleteLater()

    def _status(self) -> Optional[int]:
        status = self._reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        return int(status) if isinstance(status, int) else None

    def _deliver(self, events) -> None:
        for event in events:
            if self._over:
                return
            if isinstance(event, (StreamFailure, TurnComplete)):
                self._over = True
                self._idle.stop()
            self._on_event(event)

    def _headers(self) -> dict:
        return {bytes(name).decode("latin-1"): bytes(value).decode("latin-1")
                for name, value in self._reply.rawHeaderPairs()}

    def _announce(self) -> None:
        """Before the first bytes of an answer: what its headers say of it, when the parser reads them."""
        if self._announced:
            return
        self._announced = True
        served = getattr(self._parser, "served", None)
        if served is None or self._status() != 200:
            return
        try:
            events = served(self._headers())
        except Exception:  # what is only said must not cost the answer
            logger.exception("Agent response headers could not be read")
            return
        self._deliver(events)

    def _feed(self, data: bytes, closing: bool = False) -> None:
        try:
            events = self._parser.feed(data)
            if closing:
                events = events + self._parser.close()
        except Exception:  # a response no parser expected
            logger.exception("Agent response could not be read")
            self._fail(ProviderError(ERROR_STREAM, "The response could not be read.", reason=REASON_UNREADABLE))
            return
        self._deliver(events)

    def _on_ready_read(self) -> None:
        if self._over:
            return
        self._idle.start()
        data = bytes(self._reply.readAll())
        status = self._status()
        if status is not None and status >= 300:
            self._error_body.extend(data[:MAX_ERROR_BODY - len(self._error_body)])
            return
        self._announce()
        if not self._over:
            self._feed(data)

    def _on_idle(self) -> None:
        if not self._over:
            self._fail(ProviderError(ERROR_NETWORK, "The provider stopped answering.", reason=REASON_TIMEOUT,
                                     waited=self._idle_timeout_ms / 1000))
            self._reply.abort()

    def _fail(self, error: ProviderError) -> None:
        if self._over:
            return
        self._over = True
        self._idle.stop()
        self._on_event(StreamFailure(error))

    def _on_finished(self) -> None:
        if not self._over:
            self._conclude()
        self._dispose()

    def _conclude(self) -> None:
        status = self._status()
        if status is not None and 300 <= status < 400:
            self._fail(ProviderError(ERROR_NETWORK, "The provider answered with a redirection, which is not followed.",
                                     reason=REASON_REDIRECT))
        elif status is not None and status >= 400:
            self._error_body.extend(bytes(self._reply.readAll())[:MAX_ERROR_BODY - len(self._error_body)])
            self._fail(error_from_response(status, bytes(self._error_body), self._headers()))
        elif self._reply.error() == QNetworkReply.NetworkError.OperationCanceledError:
            # Nobody here aborted: QGIS (or Qt) gave up, after a timeout of its own.
            self._fail(ProviderError(ERROR_NETWORK, "QGIS stopped waiting for the provider.", reason=REASON_TIMEOUT,
                                     waited=self._qgis_wait_s or None))
        elif self._reply.error() != QNetworkReply.NetworkError.NoError and status is None:
            self._fail(ProviderError(ERROR_NETWORK, self._reply.errorString(),
                                     transient=_transient(self._reply.error()),
                                     reason=network_reason(self._reply.error())))
        else:
            self._announce()
            self._feed(bytes(self._reply.readAll()), closing=True)
            self._fail(ProviderError(ERROR_STREAM, "The response ended without a complete turn.", reason=REASON_CUT))


class QtTransport:
    """Starts one :class:`QtStreamingRequest` per model turn."""

    def __init__(self, parent: Optional[QObject] = None, idle_timeout_ms: int = IDLE_TIMEOUT_MS) -> None:
        self._parent = parent
        self._idle_timeout_ms = idle_timeout_ms

    def start(self, request: HttpRequest, parser, on_event: Callable[[StreamEvent], None]) -> QtStreamingRequest:
        return QtStreamingRequest(request, parser, on_event, self._idle_timeout_ms, self._parent)
