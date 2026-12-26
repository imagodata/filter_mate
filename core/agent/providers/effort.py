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


def effort_levels(model: str) -> Tuple[str, ...]:
    """The selectable levels for this model, without the default (empty string)."""
    name = re.sub(r'-(?:\d{8}|latest)$', '', str(model or '').strip().lower())
    return LEVELS if name in _MODELS else ()


def valid_effort(model: str, value: Optional[str]) -> str:
    """A supported level, else the default of the model; stale choices never reach a new model."""
    return value if isinstance(value, str) and value in effort_levels(model) else ''


def effective_effort(model: str, value: Optional[str], *, haiku_optimized: bool) -> str:
    """Resolve a saved level, with the empty string representing an explicit Automatic choice."""
    fallback = DEFAULT_EFFORT if haiku_optimized and value != '' else ''
    return valid_effort(model, value) or fallback
