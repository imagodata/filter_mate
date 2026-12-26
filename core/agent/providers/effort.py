# -*- coding: utf-8 -*-
"""The reasoning controls of the models of FilterMate Cloud; an unknown model keeps its defaults.

Checked against the documentation of Anthropic on 2026-12-26:
https://platform.claude.com/docs/en/build-with-claude/effort
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

from ..haiku_optimization import DEFAULT_EFFORT

LEVELS = ('low', 'medium', 'high', 'xhigh', 'max')
_MODELS = {'claude-haiku-5-5', 'claude-sonnet-5-5', 'claude-sonnet-5-6'}  # filtermate_cloud/plans.py of the service
# The reasoning is counted in the output of an answer. From ``high`` on it can use up a small limit alone, and the
# answer comes cut or empty, and counted: these levels are for a limit of at least so many tokens (the examples of
# Anthropic at ``high`` hold 16,000; it asks to start at 64,000 for the two above).
_LEAST_OUTPUT = {'high': 16_000, 'xhigh': 64_000, 'max': 64_000}


def effort_levels(model: str, limit: Optional[int] = None) -> Tuple[str, ...]:
    """The selectable levels for this model, without the default (empty string). ``limit``: the longest answer the
    service gives with it, in tokens; None when it does not say (every level, as before it did)."""
    name = re.sub(r'-(?:\d{8}|latest)$', '', str(model or '').strip().lower())
    levels = LEVELS if name in _MODELS else ()
    return levels if limit is None else tuple(level for level in levels if _LEAST_OUTPUT.get(level, 0) <= limit)


def valid_effort(model: str, value: Optional[str], limit: Optional[int] = None) -> str:
    """A supported level, else the default of the model; stale choices never reach a new model. One too high for
    ``limit`` becomes the highest that holds in it."""
    if not isinstance(value, str) or value not in effort_levels(model):
        return ''
    levels = effort_levels(model, limit)
    return value if value in levels else levels[-1]


def effective_effort(model: str, value: Optional[str], *, haiku_optimized: bool, limit: Optional[int] = None) -> str:
    """Resolve a saved level, with the empty string representing an explicit Automatic choice."""
    fallback = DEFAULT_EFFORT if haiku_optimized and value != '' else ''
    return valid_effort(model, value, limit) or fallback
