# -*- coding: utf-8 -*-
"""What the last request cost and the units left, said under the thread once FilterMate Cloud has counted them.

Decided on 25/12/2026: the user reads the usage by request, where the agent answers. The service settles a request at
the end of its answer, a moment after the panel has it: the reading waits a little, and is made again while a call is
still being counted (a request stopped on the way). It never holds the panel, and a reading that fails leaves the line
with how long the request took and its tokens.
"""
from __future__ import annotations

import logging
from typing import Optional, Tuple

from qgis.PyQt.QtCore import QTimer

from ...core.agent.cloud_usage import Balance, RequestCost, balance, large_request, request_cost

logger = logging.getLogger("FilterMate.agent")
# Before each reading of the same request, in milliseconds.
DELAYS = (400, 2000, 8000)


def _read(values, done):
    from ...adapters.agent.cloud_usage_reader import read_usage
    return read_usage(values, done)


class CloudCost:
    """The reading of one request at a time: a new one replaces the one before."""

    def __init__(self, panel, read=None, later=None) -> None:
        self._panel = panel
        self._ask = read or _read
        self._later = later or (lambda milliseconds, step: QTimer.singleShot(milliseconds, step))
        self._turn = 0
        self._stop = None
        self._closed = False
        self._last: Optional[RequestCost] = None  # the last request of the conversation the service has counted
        self._warned = False
        self._conversation = self._read_of = 0

    def new_conversation(self) -> None:
        """Another conversation: what its last request cost says nothing of the next one. A reading under way goes to
        its end, for the units left."""
        self._conversation += 1
        self._last, self._warned = None, False

    def large_next(self) -> Optional[Tuple[RequestCost, Balance]]:
        """``(cost of the last request, units left)`` when the next one may take a large part of what is left, once a
        conversation; None otherwise."""
        left = self._panel.units_gauge.left if self._last is not None else None
        if self._warned or not large_request(self._last, left):
            return None
        self._warned = True
        return self._last, left

    def ended(self, values, request_id: str, took: Optional[str] = None, tokens: str = "") -> None:
        """The request ``request_id`` ended, sent with ``values`` (the settings of the agent). ``took``: the words the
        status line holds for it, completed with the cost, or with ``tokens`` without one; None when the line says
        something else (a stop, a failure): only the units left are told."""
        self.stop()
        if self._closed or not request_id:
            return
        self._read_of = self._conversation
        self._follow(self._turn, values, request_id, took, tokens, 0)

    def stop(self) -> None:
        """Forget the reading under way: the account changes, or another request starts."""
        self._turn += 1
        stop, self._stop = self._stop, None
        if stop is not None:
            stop()

    def close(self) -> None:
        """The plugin unloads: nothing is read any more, even for a request that ends after this."""
        self._closed = True
        self.stop()

    def _follow(self, turn, values, request_id, took, tokens, tries) -> None:
        def told(usage) -> None:
            if turn != self._turn:
                return
            self._stop = None
            # Called by an event of Qt, and the panel may be gone with its dock: nothing may leave this.
            try:
                self._tell(turn, values, request_id, took, tokens, tries, usage)
            except Exception:
                logger.debug("Agent: the cost of the request was not told", exc_info=True)

        def ask() -> None:
            if turn != self._turn:
                return
            try:
                stop = self._ask(values, told)
            except Exception:
                logger.debug("Agent: the usage of the account was not asked", exc_info=True)
                return told(None)
            if turn == self._turn:
                self._stop = stop
        self._later(DELAYS[tries], ask)

    def _tell(self, turn, values, request_id, took, tokens, tries, usage) -> None:
        cost, left = request_cost(usage, request_id), balance(usage)
        again = cost is not None and not cost.settled and tries + 1 < len(DELAYS)
        if cost is not None and not cost.settled:
            cost = None  # what a call under way holds is far over what it will cost: it is not said
        if cost is not None and self._read_of == self._conversation:
            self._last = cost
        words = self._panel.set_units(left, cost) if usage is not None else ""
        # Another request, a message: the line is no longer the one of this request
        if took is not None and not again and self._panel.status.text() == took:
            self._panel.set_status(" \u00b7 ".join(part for part in (took, words or tokens) if part),
                                   tooltip=self._panel.status.accessibleDescription())
        if again:
            self._follow(turn, values, request_id, took, tokens, tries + 1)
