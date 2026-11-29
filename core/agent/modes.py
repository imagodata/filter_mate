# -*- coding: utf-8 -*-
"""The legacy modes of the agent: Ask, Plan, Act (2026-11-22).

The modes the user picks are the postures (core/agent/postures.py): Respond runs as Ask, Propose as Plan, Act and
Auto as Act. These strings are still what the settings hold, beside the level, so an older version reads the same
key; and the note of Ask is what the model is told of Respond. Pure: no QGIS.
"""
from __future__ import annotations

ASK = "ask"
PLAN = "plan"
ACT = "act"
MODES = (ASK, PLAN, ACT)
DEFAULT_MODE = ACT

_NOTES = {
    # What Answer runs as (core/agent/postures.py): the model knows the modes by the names the user reads.
    ASK: ("Mode chosen by the user for this request: Answer. Answer; read the project with the reading tools when "
          "the answer needs it; change nothing (every change is refused in this mode). When the user asks for a "
          "change, say how it would be done and that the Act mode does it."),
}


def mode_or_default(mode) -> str:
    """``mode`` when it is one of ``MODES``, else ``DEFAULT_MODE`` (a value of an older or damaged setting)."""
    text = str(mode or "").strip().lower()
    return text if text in MODES else DEFAULT_MODE


def mode_note(mode: str) -> str:
    """What the model is told of the mode of the request; "" for Act, the way it always worked."""
    return _NOTES.get(mode_or_default(mode), "")
