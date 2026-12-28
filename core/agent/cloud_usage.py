# -*- coding: utf-8 -*-
"""What FilterMate Cloud says of the last request and of the units left (``GET /v1/usage``), and of what it gives
(``GET /v1/me``, its public document), read without trusting it.

Plain Python, no QGIS. The amounts of the service are micro-USD; the user sees units (``MICRO_USD_PER_UNIT``).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

USAGE_ROUTE = "/v1/usage"
MICRO_USD_PER_UNIT = 10_000
# The thresholds of the usage window of the account (adapters/agent/cloud_account.py).
WARNED, NEARLY_OUT = 0.7, 0.9
# A request that cost this share of the units left is large: said before the next one of its conversation.
LARGE_SHARE = 0.25
# What is kept of an account from one reading to the next: what ``balance_kept`` and ``account_models`` read, and the state
# of its subscription and of a first payment for the words of a refusal, whether the service can choose the model, and
# whether it takes more power asked for one request.
# docs/AI_AND_DATA.md says each (tests/unit/agent/test_what_leaves.py).
KEPT = ("limit_micro_usd", "remaining_micro_usd", "trial_limit_micro_usd", "trial_remaining_micro_usd", "renewal_pending",
        "period_ends_at", "models", "subscription_status", "checkout_pending", "checkout_processing", "model_by_request",
        "power_more")
# The choice of the model left to the service (``X-Agent-Model``), when the account says it can be (``model_by_request``).
AUTOMATIC_MODEL = "auto"
# Why it chose the one it names (``X-FilterMate-Model-Why``): nothing asks for more than the smaller model, a skill or a
# tool of the request does, the level of effort or more power the user asked, the smaller one failing again and again, the
# units or the budget of the month that do not cover the larger one.
MODEL_REASONS = ("simple", "skill", "tool", "level", "more", "stuck", "balance", "budget")
# A model the service still takes under its name of before, and the one it goes by now: never proposed beside it.
RENAMED = {"claude-sonnet-5-5": "claude-sonnet-5-6"}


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


def balance_kept(kept: Any, now: float) -> Optional[Balance]:
    """``balance`` of an earlier reading (``KEPT``); None once the period it was read in is over, and its units with it.
    The units of a trial have no end."""
    ends = _amount(kept.get("period_ends_at")) if isinstance(kept, dict) else None
    return balance(kept) if ends is None or ends > now else None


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


def large_request(last: Optional[RequestCost], left: Optional[Balance]) -> bool:
    """Whether the request ``last`` of the conversation took a large share of the units ``left``: the next one, which
    carries it, may too. No estimate of a cost the service alone computes; nothing said when either is unknown."""
    return last is not None and left is not None and left.left > 0 and last.units >= left.left * LARGE_SHARE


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


def offers_full(status: Any) -> bool:
    """Whether every plan the service lists has no place left (``full``, which one of before does not say): it sells, but
    none can be taken now."""
    plans = status.get("plans") if isinstance(status, dict) else None
    plans = [plan for plan in plans if isinstance(plan, dict)] if isinstance(plans, list) else []
    return bool(plans) and all(plan.get("full") is True for plan in plans)


def account_models(status: Any) -> Tuple[str, ...]:
    """The models the service answers this account with, in its order. () when it does not say, and for an account without
    a plan nor a trial now: it lacks more than a model, and the refusal of a request says what."""
    models = status.get("models") if isinstance(status, dict) else None
    return tuple(model for model in models if isinstance(model, str) and model) if isinstance(models, list) else ()


def plan_of_models(document: Any) -> Dict[str, str]:
    """The name of the first plan, in the order of the service, that gives each model; {} when it names no plan."""
    plans = document.get("plans") if isinstance(document, dict) else None
    found: Dict[str, str] = {}
    for plan in plans if isinstance(plans, list) else ():
        name = plan.get("name") if isinstance(plan, dict) else None
        if isinstance(name, str) and name:
            for model in account_models(plan):
                found.setdefault(model, name[:32])
    return found


def model_choices(models: Sequence[str], plans: Dict[str, str], suggested: Sequence[str],
                  current: str) -> Tuple[List[str], List[Tuple[str, str]]]:
    """The models to propose, and those only another plan gives, as ``(model, plan)``.

    ``models``: those of the account, () when they are not known: then ``suggested``, as before the service said them.
    ``current``: the one in use, always proposed: typed in the settings, or saved under a name of before."""
    offered = [model for model in models or suggested if model == current or RENAMED.get(model) not in models]
    if current and current not in offered:
        offered.append(current)
    return offered, [(model, plans[model]) for model in suggested if model not in offered and model in plans]
