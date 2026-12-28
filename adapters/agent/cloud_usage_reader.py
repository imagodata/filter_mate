# -*- coding: utf-8 -*-
"""``GET /v1/usage`` read after an answer, from the event loop: nothing waits for it and nothing is asked of the user.

The access token is the one the request that ended was sent with. It is never renewed here: a renewal is waited for
(``cloud_account.refreshed_secret``), and nothing waits for this reading. One that expired meanwhile means no reading
this time.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, Optional

from ...core.agent.cloud_session import Session, service_url
from ...core.agent.cloud_usage import USAGE_ROUTE, output_limits
from .bounded_http import HttpFailure, fetch_later
from .settings import KeyStoreError, cloud_ref, read_key, remember_service

logger = logging.getLogger("FilterMate.agent")
MAX_BYTES = 100_000
TIMEOUT_MS = 10_000
DOCUMENT_ROUTE = "/.well-known/filtermate-agent"
_documents = set()  # the services whose public document was asked since QGIS started


def _nothing() -> None:
    return None


def read_usage(values, done: Callable[[Optional[dict]], Any]) -> Callable[[], None]:
    """Ask the usage of the account of ``values`` (the settings of the agent); ``done`` gets it once, later, or None
    when it cannot be read. Returns what stops the reading: ``done`` is not called after it."""
    try:
        if not values.authcfg or cloud_ref(values.target) != values.authcfg:
            return _later(done)
        session = Session.load(read_key(values.authcfg), values.target)
    except (ValueError, KeyStoreError):
        return _later(done)
    if session.expires_at <= time.time():
        return _later(done)

    def read(outcome) -> None:
        usage = _usage(outcome)
        if usage is not None:
            remember_service(session.origin, usage, values.authcfg)
            if output_limits(usage) is None:
                read_document(session.origin)
        done(usage)
    return fetch_later(read, session.origin + USAGE_ROUTE, headers={"Authorization": "Bearer " + session.access_token},
                       max_bytes=MAX_BYTES, timeout_ms=TIMEOUT_MS)


def read_document(origin: str, then: Callable[[], None] = _nothing) -> None:
    """The public document of the service, read once since QGIS started: an account signed in before the service said
    its limits, or its legal pages, there never read it again. ``then``: once what it says is kept."""
    if origin in _documents:
        return
    _documents.add(origin)

    def read(outcome) -> None:
        remember_service(origin, _usage(outcome))
        then()
    fetch_later(read, origin + DOCUMENT_ROUTE, max_bytes=MAX_BYTES, timeout_ms=TIMEOUT_MS)


def read_legal(origin: str, done: Callable[[bool], Any]) -> None:
    """The public document of the service at ``origin``, asked by the click of the link under the agreement: no account,
    nothing of the project. ``done`` gets whether it was read and kept, once, later."""
    try:
        address = service_url(origin) + DOCUMENT_ROUTE
    except ValueError:
        done(False)
        return

    def read(outcome) -> None:
        document = _usage(outcome)
        if document is not None:
            remember_service(origin, document)
        done(document is not None)
    fetch_later(read, address, max_bytes=MAX_BYTES, timeout_ms=TIMEOUT_MS)


def _later(done) -> Callable[[], None]:
    done(None)
    return _nothing


def _usage(outcome) -> Optional[dict]:
    if isinstance(outcome, HttpFailure) or outcome.status != 200:
        logger.debug("Agent: usage of the account not read (%s)", getattr(outcome, "status", outcome))
        return None
    try:
        value = json.loads(outcome.content)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None
