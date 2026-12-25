# -*- coding: utf-8 -*-
"""``GET /v1/usage`` read after an answer, from the event loop: nothing waits for it and nothing is asked of the user.

The access token is the one the request that ended was sent with. It is never renewed here: the next request may start
at any moment, and a session being renewed refuses a second renewal (``cloud_account.refreshed_secret``). One that
expired meanwhile means no reading this time.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, Optional

from ...core.agent.cloud_session import Session
from ...core.agent.cloud_usage import USAGE_ROUTE
from .bounded_http import HttpFailure, fetch_later
from .settings import KeyStoreError, cloud_ref, read_key

logger = logging.getLogger("FilterMate.agent")
MAX_BYTES = 100_000
TIMEOUT_MS = 10_000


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
        done(_usage(outcome))
    return fetch_later(read, session.origin + USAGE_ROUTE, headers={"Authorization": "Bearer " + session.access_token},
                       max_bytes=MAX_BYTES, timeout_ms=TIMEOUT_MS)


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
