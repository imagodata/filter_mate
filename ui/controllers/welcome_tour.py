# -*- coding: utf-8 -*-
"""How FilterMate works, in the AGENT thread, with no model: a few steps of one sentence, each with a button that opens
what it speaks of.

What is told and in which order is plain Python (core/agent/tour.py); here are the words, and what the buttons do.
Nothing is sent anywhere and nothing is kept in the conversation: a model never reads it.
"""
from __future__ import annotations

import html
import logging
import re
from typing import Any, Callable, Dict

from qgis.PyQt.QtCore import QCoreApplication

from ...core.agent import tour
from .agent_error_texts import missing_words

logger = logging.getLogger("FilterMate")


def _tr(text: str) -> str:
    return QCoreApplication.translate("WelcomeTour", text)


def title() -> str:
    """The name of the tour: on the welcome of AGENT, in its menu, in Vector > FilterMate, after the setup."""
    return _tr("How FilterMate works")


def _texts(off: str) -> Dict[str, str]:
    return {
        tour.INTRO: _tr("FilterMate in a few steps: the button under each one opens what it speaks of. AGENT, where you "
                        "read this, does them from a sentence too."),
        tour.CHOOSE: _tr("Choose features in EXPLORING: Filter keeps on the map what they touch in the layers ticked in "
                         "FILTERING."),
        tour.CHOOSE_ALONE: _tr("Choose features in EXPLORING: Filter keeps only them on the map."),
        tour.PANELS: _tr("With “+”, make panels of lists, sliders and charts, or take a ready duo: two panels, where "
                         "what you choose in one filters the other."),
        tour.WINDOW: _tr("The panels window shows all your panels on one page with a map; its Relations tab draws which "
                         "one filters which."),
        tour.EXPORT: _tr("EXPORTING writes the layers as they are filtered: GeoPackage, Shapefile, KML, GeoTIFF, "
                         "LAZ..."),
        tour.SETTINGS: _tr("CONFIGURATION starts with the language, the theme, the layout and the sections; Set up "
                           "FilterMate asks the other settings, a few choices at a time."),
        "off": _tr("Turned off in your settings: {}. Set up FilterMate brings a section back.").format(off),
    }


_SECTION = re.compile(r"(?<![A-Z])(EXPLORING|FILTERING|EXPORTING|CONFIGURATION|AGENT)(?![A-Z])")


def whats_new(agent: bool = True, tabs: bool = True, exporting: bool = True) -> str:
    """What changed for who had FilterMate, as the rich text of the window that says it once (filter_mate.py,
    ``_show_whats_new``): one sentence for each thing, those of the tour where it says the same. ``agent``: the
    section AGENT is on; without it, neither it nor the setup it asks is told. ``tabs``: the sections are listed by the
    row of tabs; without it there is no « + » with the ready duos, nor the list of the layouts. ``exporting``:
    EXPORTING is on."""
    told = _texts("")
    lines = [told[tour.WINDOW]]
    if tabs:
        lines = [_tr("The list button of that row chooses the layout: everything in the FilterMate panel, or sections "
                     "in panels of QGIS. A tab dropped on the map opens in a panel of its own."),
                 told[tour.PANELS], *lines]
    if exporting:
        lines.append(_tr("EXPORTING writes the lines you tick, and nothing else: the projection and the styles count "
                         "once their line is ticked. The format always counts."))
    if agent:
        lines += [told[tour.SETTINGS],
                  _tr("AGENT filters, styles and brings in data from a sentence, with a FilterMate Cloud account. "
                      "The Processing algorithms of FilterMate need it too. Filtering, exploring, exporting and your panels "
                      "work without an account."),
                  _tr("An API key of your own and Ollama no longer work with AGENT: the account takes their place.")]
    else:
        lines.append(_tr("CONFIGURATION starts with the language, the theme, the layout and the sections."))
    first = "" if not tabs else _tr(
        "The row of tabs at the top of the FilterMate panel opens the sections and your panels.")

    def said(text: str) -> str:
        return _SECTION.sub(r"<b>\1</b>", html.escape(text, quote=False))

    items = "".join(f"<li style='margin-bottom:6px;'>{said(line)}</li>" for line in lines)
    head = f"<p style='font-size:13px;'><b>{html.escape(first, quote=False)}</b></p>" if first else ""
    return f"{head}<ul style='margin-left:10px; font-size:12px;'>{items}</ul>"


def _links(missing: str) -> Dict[str, str]:
    """The words of the button of each step; ``missing``: what the agent lacks once the account is connected."""
    return {
        tour.CHOOSE: _tr("Open {}").format("EXPLORING + FILTERING"),
        tour.CHOOSE_ALONE: _tr("Open {}").format("EXPLORING"),
        tour.PANELS: _tr("See the ready duos"),
        # The words of the menu of a panel (ui/layout/section_panels.py): one translation for both.
        tour.WINDOW: QCoreApplication.translate("SectionPanels", "Open all panels in the panels window"),
        tour.EXPORT: _tr("Open {}").format("EXPORTING"),
        tour.SETTINGS: _tr("Set up FilterMate"),
        "connect": missing or _tr("Connect to FilterMate Cloud"),
    }


class WelcomeTour:
    """The tour, in the thread of ``chat`` (the AgentChatController)."""

    def __init__(self, chat: Any) -> None:
        self._chat = chat

    def _dock(self) -> Any:
        return getattr(self._chat, "_parent_widget", None)

    def _modules(self) -> Any:
        """The panels of widgets of the dock (ui/controllers/modules_controller.py)."""
        return getattr(self._dock(), "_fm_modules", None)

    def facts(self) -> tour.DockFacts:
        """What the dock offers now; a dock that cannot be read is told as it comes, every section on."""
        from ...adapters.agent.settings import load_settings
        shown = getattr(getattr(self._dock(), "_fm_sections", None), "section_shown", None)
        modules = self._modules()
        off, made = (), False
        try:
            if callable(shown):
                off = tuple(key for key in tour.MAY_BE_OFF if shown(key) is False)
            made = modules is not None and bool(modules.modules())
        except Exception:
            logger.debug("Tour: the sections of the panel were not read", exc_info=True)
        try:
            ready = bool(load_settings().ready)
        except Exception:
            ready = False
        return tour.DockFacts(off=off, panels=modules is not None, made=made, model_ready=ready)

    @staticmethod
    def _missing() -> str:
        from ...adapters.agent.settings import load_settings
        try:
            values = load_settings()
            return missing_words(values) if values.has_key else ""
        except Exception:
            return ""

    def show(self) -> bool:
        """Tell it in the thread. False while a request runs: its answer is being written there."""
        from .setup_wizard import wait_for_chat
        chat = self._chat
        if wait_for_chat(chat):
            return False
        facts = self.facts()
        texts, labels = _texts(", ".join(key.upper() for key in facts.off)), _links(self._missing())
        runs: Dict[str, Callable[[], Any]] = {
            tour.CHOOSE: lambda: self._open("exploring", "filtering"), tour.CHOOSE_ALONE: lambda: self._open("exploring"),
            tour.PANELS: self._ready_duos, tour.WINDOW: self._window, tour.EXPORT: lambda: self._open("exporting"),
            tour.SETTINGS: chat.start_setup, "connect": lambda: chat.open_settings(tab="connect"),
        }
        panel, number = chat.panel, 0
        for kind, key in tour.steps(facts):
            if kind != tour.LINK:
                number += kind == tour.STEP
                panel.add_text(f"**{number}.** {texts[key]}" if kind == tour.STEP else texts[key])
                panel.end_answer()  # each one on its own
            if kind == tour.LINK or (kind == tour.STEP and tour.has_button(key, facts)):
                panel.add_link(labels[key], runs[key])
        return True

    # --- what the buttons open: as a click on its tab would, AGENT gives way and its thread stays as it is ----------

    def _open(self, *keys: str) -> bool:
        """The sections ``keys``, wherever they are: in the dock or in a panel of their own."""
        sections = getattr(self._dock(), "_fm_sections", None)
        opened = False
        try:
            for key in keys:
                opened = bool(sections.open_section(key, by_user=True)) or opened
        except Exception:
            logger.warning("Tour: %s was not opened", ", ".join(keys), exc_info=True)
        off = [key.upper() for key in self.facts().off if key in keys] if not opened else []
        if off and not self._chat.chat_busy():  # turned off since the tour was told: said, rather than nothing
            self._chat.panel.add_text(_texts(", ".join(off))["off"])
            self._chat.panel.end_answer()
        return opened

    def _ready_duos(self) -> bool:
        """The page of « + » with the duos of the project; the dialog of a panel where the dock has no row of tabs."""
        modules = self._modules()
        try:
            if not modules.ready.showing():  # shown already: it stays, a second click does not close it
                modules.add_panels()
            return True
        except Exception:
            logger.warning("Tour: the ready duos were not opened", exc_info=True)
            return False

    def _window(self) -> bool:
        """The panels window, in front, with every panel of the project in it, as the button at the end of the row.
        No panel can be there (they were deleted since): the page that makes some."""
        panels = getattr(self._dock(), "_fm_panels", None)
        try:
            if panels.window_holds_all() is None:
                return self._ready_duos()
            panels.show_all_in_window()
            return True
        except Exception:
            logger.warning("Tour: the panels window was not opened", exc_info=True)
            return False
