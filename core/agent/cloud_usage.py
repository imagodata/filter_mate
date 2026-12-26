# -*- coding: utf-8 -*-
"""What FilterMate Cloud says of the last request and of the units left (``GET /v1/usage``), and of what it gives
(``GET /v1/me``, its public document), read without trusting it.

Plain Python, no QGIS. The amounts of the service are micro-USD; the user sees units (``MICRO_USD_PER_UNIT``).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

USAGE_ROUTE = "/v1/usage"
MICRO_USD_PER_UNIT = 10_000
# The thresholds of the usage window of the account (adapters/agent/cloud_account.py).
WARNED, NEARLY_OUT = 0.7, 0.9


@dataclass(frozen=True)
class Balance:
    """The units of the period, or of the trial: ``limit`` in all, ``left`` now."""

    limit: float
    left: float
    renewing: bool = False  # the payment of the month is still to come: ``limit`` is the part of it already open

    @property
    def used(self) -> float:
        """The share used, from 0 to 1."""
        return min(1.0, max(0.0, 1 - self.left / self.limit))


@dataclass(frozen=True)
class RequestCost:
    """What the calls of a request of the user already counted cost together."""

    units: float
    settled: bool  # False: a call is still being counted
    confirmed: bool  # False: a part of it is an estimate


MOST_MICRO_USD = 10 ** 15  # past this an answer is no amount: a hostile one could not even be made a float


def _amount(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MOST_MICRO_USD else None


def balance(usage: Any) -> Optional[Balance]:
    """The units of the paid period, else those of the trial; None when the account has neither, or says nothing."""
    if not isinstance(usage, dict):
        return None
    for prefix in ("", "trial_"):
        limit, left = _amount(usage.get(prefix + "limit_micro_usd")), _amount(usage.get(prefix + "remaining_micro_usd"))
        if limit and left is not None:
            return Balance(limit / MICRO_USD_PER_UNIT, min(left, limit) / MICRO_USD_PER_UNIT,
                           not prefix and usage.get("renewal_pending") is True)
    return None


def gathers_requests(usage: Any) -> bool:
    """Whether the service counts by request; one of before gives the calls only."""
    return isinstance(usage, dict) and isinstance(usage.get("requests"), list)


def request_cost(usage: Any, request_id: str) -> Optional[RequestCost]:
    """What the request ``request_id`` cost; None when the service does not say."""
    if not request_id or not gathers_requests(usage):
        return None
    for row in usage["requests"]:
        if isinstance(row, dict) and row.get("id") == request_id:
            charged = _amount(row.get("charged_amount"))
            if charged is None:
                return None
            settled = row.get("state") == "settled"
            return RequestCost(charged / MICRO_USD_PER_UNIT, settled, settled and row.get("usage_confirmed") is True)
    return None


def output_limits(document: Any) -> Optional[Dict[str, int]]:
    """The longest answer the service gives with each model, in tokens; None when it does not say."""
    limits = document.get("max_output_tokens") if isinstance(document, dict) else None
    if not isinstance(limits, dict):
        return None
    return {model: limit for model, limit in limits.items() if isinstance(model, str) and _amount(limit)}


def sales_closed(status: Any) -> Optional[bool]:
    """Whether the service has no plan to sell to this account for now; None when it does not say so: an account that
    has a subscription, or whose payment is under way, is offered none either."""
    offered = status.get("checkout_available") if isinstance(status, dict) else None
    if offered is not False:
        return False if offered is True else None
    without = status.get("subscription_status") in ("none", "canceled", "incomplete_expired")
    return True if without and not status.get("checkout_pending") else None
