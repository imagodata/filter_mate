# -*- coding: utf-8 -*-
"""How FilterMate works, told in the AGENT thread with no model: a few steps of one sentence, each with a button that
opens what it speaks of.

It was a page of prose, nine views of the thread high, that hardly named the custom panels and said nothing of the duos,
of the panels window nor of its Relations (audit of 23/12/2026, A6).

Plain Python, no QGIS: from what the dock offers now (``DockFacts``), what is told and in which order. The words, and what
the buttons do, are in ui/controllers/welcome_tour.py. Nothing here is read by a model nor sent anywhere.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

MAY_BE_OFF = ("filtering", "exporting")  # APP.OPTIONS.<SECTION>.enabled; without AGENT there is no thread to tell it in
INTRO, STEP, NOTE, LINK = "intro", "step", "note", "link"
# The steps, in their order: choose and filter; make panels, or take a duo; see them on one page; write files; settings
CHOOSE, CHOOSE_ALONE, PANELS, WINDOW, EXPORT, SETTINGS = "choose", "choose_alone", "panels", "window", "export", "settings"


@dataclass(frozen=True)
class DockFacts:
    """What the dock offers now."""

    off: Tuple[str, ...] = ()  # the sections turned off, among MAY_BE_OFF
    panels: bool = False  # panels of widgets can be made (ui/controllers/modules_controller.py)
    made: bool = False  # the project has some: the panels window has something to show
    model_ready: bool = False  # an account is connected


def steps(facts: DockFacts) -> List[Tuple[str, str]]:
    """``(kind, key)`` in the order told. ``STEP``: a sentence, numbered, and the button that goes with it; the step of the
    panels window has none while there is no panel to put in it. A section turned off has no step: a ``NOTE`` names it
    before the settings, that bring it back."""
    told: List[Tuple[str, str]] = [(INTRO, INTRO), (STEP, CHOOSE_ALONE if "filtering" in facts.off else CHOOSE)]
    if facts.panels:
        told += [(STEP, PANELS), (STEP, WINDOW)]
    if "exporting" not in facts.off:
        told.append((STEP, EXPORT))
    if any(key in MAY_BE_OFF for key in facts.off):
        told.append((NOTE, "off"))
    told.append((STEP, SETTINGS))
    if not facts.model_ready:
        told.append((LINK, "connect"))
    return told


def has_button(key: str, facts: DockFacts) -> bool:
    return key != WINDOW or facts.made
