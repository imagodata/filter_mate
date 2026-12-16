# -*- coding: utf-8 -*-
"""The face of the dock: one row of tabs, one for each duo of panels, and a line above each half.

``APP.DOCKWIDGET.SECTION_HEADERS`` = ``rail`` (the default). The stacks stay those of ui/layout/dock_chrome.py: the same
pages above and below the splitter, opened by the same rules. What changes is what lists them. A rail for each stack
made the user put a pair together from two rows of icons, and the lower one stood in the middle of the dock; here a
click opens both halves, whatever the number of panels.

* AGENT is the first button of the row and never leaves it. Open, it stands above the lower panel of the duo, or takes
  the whole dock; its cross, its button or a tab puts the panels back.
* EXPORTING and CONFIGURATION take the whole dock: nothing above them helps to export.
* Each half of FilterMate's own duo has a line with its name, its menu and an arrow that folds it; folded, the line
  stays. The widgets of a custom panel name themselves in their cards: such a panel has no line while it is open.

The two rails stay as objects, hidden: they hold the order of the sections, which the project keeps.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List

from qgis.PyQt.QtCore import QCoreApplication, QObject
from qgis.PyQt.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from ...core.modules import tabs as rules
from ...core.modules.duos import AGENT, EXPLORING
from .section_registry import REGISTRY

logger = logging.getLogger("FilterMate")


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


class DuoView(QObject):
    """The row of tabs and the two lines of one ``DockSections``; idle while the sections are listed another way."""

    def __init__(self, sections: Any, below: Any) -> None:
        """``below``: the widget that holds the lower stack, where the line of the lower half goes."""
        super().__init__(sections)
        from ..widgets.duo_tabs import make_tabs
        from ..widgets.half_header import HalfHeader
        self._sections = sections
        self.on = False
        self.above, self.below = "", ""  # the sections each half names, open or folded
        self._last = EXPLORING  # the tab to come back to from AGENT, EXPORTING or CONFIGURATION
        self.criteria: Any = None  # ui/controllers/panel_criteria.py: what the custom panels choose (``set_panels``)
        self.row = make_tabs(sections.top, accepts=lambda key: key in sections.detached, dark=sections._dark,
                             icons=getattr(sections._dock, "_icon_manager", None))
        self.row.hide()
        self.row.on_theme = self._on_theme
        self.row.chosen.connect(self.choose)
        self.row.reordered.connect(self._on_moved)
        self.row.dropped_in.connect(self._on_dropped_in)
        self.row.dropped_out.connect(self._on_dropped_out)
        self.row.menu_requested.connect(self._on_tab_menu)
        self.upper_line, self.lower_line = HalfHeader(sections.top), HalfHeader(below)
        for line, fold in ((self.upper_line, self.fold_above), (self.lower_line, self.fold_below)):
            line.hide()
            line.fold_asked.connect(fold)
            line.menu_asked.connect(lambda place, asked=line: sections._on_chip_menu(asked.key(), place))
            line.agent_asked.connect(self.place_agent)
        from ..widgets.criteria_band import CriteriaBand
        self.band = CriteriaBand(sections.top)
        self.band.hide()
        self.band.dropped.connect(lambda key, widget: self.criteria.drop(key, widget))
        self.band.cleared.connect(self._clear_criteria)
        self.slot = QWidget(sections.top)  # the band of EXPLORING and FILTERING, lent by ``NativeDuo``
        self.slot.setObjectName("widget_duo_band")
        slot = QVBoxLayout(self.slot)
        slot.setContentsMargins(0, 0, 0, 0)
        slot.setSpacing(0)
        self.slot.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.slot.hide()
        from ..widgets.export_band import ExportBand
        self.export_band = ExportBand(sections._dock, sections.top)

    def set_panels(self, criteria: Any, create_button: Any) -> None:
        """What the custom panels choose, and the button that creates one, hidden with the rail it is in."""
        self.criteria = criteria
        self.row.set_creator(create_button)

    # --- what it shows ------------------------------------------------------------------

    def set_on(self, on: bool) -> None:
        self.on = on
        self.row.setVisible(on)
        if not on:
            for widget in (self.upper_line, self.lower_line, self.band, self.slot, self.export_band):
                widget.hide()
            self._sync_main()
            self._hold_handle(True)

    def listed(self) -> List[rules.Tab]:
        sections = self._sections
        top, bottom = ([key for key in rail.sections() if key in sections._pages and key not in sections.detached
                        and sections.section_shown(key)] for rail in (sections.top_rail, sections.bottom_rail))
        return rules.tabs(top, bottom, sections._mates, {key for key in top + bottom if sections._is_custom(key)})

    def _open_keys(self) -> tuple:
        sections = self._sections
        top = next((key for key in sections.top_rail.sections() if sections._open_in_stack(key)), None)
        bottom = sections.bottom_key()
        return top, None if bottom in sections.detached else bottom

    def refresh(self) -> None:
        """The row and the lines say what the stacks show."""
        if not self.on:
            return
        sections, (top, bottom) = self._sections, self._open_keys()
        listed = self.listed()
        tab = rules.current(listed, top, bottom, self._last)
        if tab is not None and top != AGENT and bottom not in rules.ALONE:
            self._last = tab.key
        self.above, self.below = rules.halves(tab, top, bottom)
        shown = AGENT if top == AGENT else bottom if bottom in rules.ALONE else tab.key if tab is not None else None
        from ..widgets.duo_tabs import fixed_order
        fixed = [key for key in rules.FIXED if key in sections._pages and key not in sections.detached
                 and sections.section_shown(key)]
        titles = {key: REGISTRY.get(key).title for key in sections._pages if REGISTRY.get(key) is not None}
        found = self._criteria()
        self.row.set_tabs(fixed_order(fixed, [entry.key for entry in listed]),
                          rules.labels(listed, titles, _tr("Explore + filter")), shown, self._counts(listed, found),
                          self._last)
        dark = sections._dark()
        for line, key, opened, other in ((self.upper_line, self.above, top, bottom),
                                         (self.lower_line, self.below, bottom, top)):
            line.setVisible(bool(key) and not (key == opened and sections._is_custom(key)))
            if key:
                line.set_section(key, titles.get(key, key), key == opened, other is not None, dark)
        last = next((entry for entry in listed if entry.key == self._last), None)
        label = getattr(sections, "_agent_trailer", None)
        if label is not None:  # where the requests of AGENT go: on its line, not on the one of EXPLORING
            label.setVisible(self.above == AGENT)
        self.upper_line.set_agent_place(whole=not self.below)
        self.upper_line.above.setEnabled(last is not None and bool(last.bottom))
        self._say_criteria(listed, found)
        self.show_slot()
        self._sync_main()
        self._hold_handle(top is not None and bottom is not None)

    def show_slot(self) -> None:
        """The band that holds the relation is there while FILTERING or EXPLORING is, one of them folded or AGENT over
        FILTERING included: what it filters by stays in view."""
        top, bottom = self._open_keys()
        self.slot.setVisible(self._holds_band() and bottom not in rules.ALONE)
        native = getattr(self._sections._dock, "_fm_native", None)
        self.export_band.setVisible(self.on and bottom == "exporting" and top != AGENT
                                    and native is not None and native.cards)

    def _holds_band(self) -> bool:
        """The duo in use, or to come back to after AGENT, is EXPLORING and FILTERING, and their band is here."""
        if not self.on or self.slot.layout().count() == 0:
            return False
        tab = next((entry for entry in self.listed() if entry.key == self._last), None)
        return tab is not None and tab.bottom == "filtering"

    def filter_in_view(self) -> bool:
        """FILTERING is folded or under AGENT, and its band still says what Filter would keep: the button acts, as it
        does for the custom panels whose band is in view (``served``)."""
        return self._holds_band() and self._open_keys()[1] is None

    def _hold_handle(self, both: bool) -> None:
        """The handle is there while both halves are open: there is nothing to share with one."""
        splitter = self._sections._splitter
        handle = splitter.handle(1) if splitter.count() > 1 else None
        if handle is not None and handle.isEnabled() != both:
            handle.setEnabled(both)

    def _sync_main(self) -> None:
        manager = getattr(self._sections._dock, "_action_bar_manager", None)
        sync = getattr(manager, "sync_main", None)
        if callable(sync):
            sync()

    def _on_theme(self, dark: bool) -> None:
        if self.on:
            for line in (self.upper_line, self.lower_line):
                line.refresh_icons(dark)
            manager = getattr(self._sections._dock, "_action_bar_manager", None)
            if callable(getattr(manager, "sync_main", None)):
                manager.sync_main(again=True)

    # --- the criteria of the panels -------------------------------------------------------

    def _criteria(self) -> Dict[str, list]:
        """``{section: its criteria}``: empty while no controller of panels is there (the plugin starts, or ends)."""
        if self.criteria is None:
            return {}
        try:
            return self.criteria.every()
        except Exception:  # a panel half made or a layer gone: the tabs are there all the same
            logger.debug("The criteria of the panels were not read", exc_info=True)
            return {}

    @staticmethod
    def _counts(listed: List[rules.Tab], found: Dict[str, list]) -> Dict[str, int]:
        """How many criteria the panels of each tab hold."""
        return {tab.key: len(found.get(tab.top, ())) + len(found.get(tab.bottom, ())) for tab in listed}

    def _said_by_band(self, listed: List[rules.Tab]) -> List[str]:
        """The custom panels whose criteria the band says: those of the open duo, a folded one included, and beside
        AGENT those of the duo to come back to. None for EXPLORING and FILTERING, that have a strip of their own, nor
        under EXPORTING."""
        top, bottom = self._open_keys()
        if bottom in rules.ALONE:
            return []
        tab = rules.current(listed, None if top == AGENT else top, bottom, self._last)
        if tab is None:
            tab = next((entry for entry in listed if entry.key == self._last), None)
        return [key for key in (tab.top, tab.bottom) if key and self._sections._is_custom(key)] if tab else []

    def said(self) -> List[str]:
        """The panels whose choices the band says: their own line under their rows does not say it again."""
        return self._said_by_band(self.listed()) if self.on and not self.band.isHidden() else []

    def served(self) -> List[str]:
        """The custom panels of the duo, one folded or both under AGENT included: the bar filters by their criteria,
        that the band keeps in view."""
        return self._said_by_band(self.listed()) if self.on else []

    def under_agent(self) -> bool:
        return self.on and self._open_keys()[0] == AGENT

    def _say_criteria(self, listed: List[rules.Tab], found: Dict[str, list]) -> bool:
        """The band says the criteria of the duo. True when it came, went or took another height."""
        keys = self._said_by_band(listed) if self.criteria is not None else []
        hidden = self.band.isHidden()
        self.band.setVisible(bool(keys))
        if not keys:
            return not hidden
        said = [(key, criterion.row_id, criterion.text) for key in keys for criterion in found.get(key, ())]
        return self.band.say(said, self.criteria.figures(keys), self.criteria.is_busy()) or hidden

    def update_criteria(self) -> None:
        """A choice, a filter or a selection changed: the numbers of the tabs and the band are said again."""
        if not self.on:
            return
        listed, found = self.listed(), self._criteria()
        self.row.set_counts(self._counts(listed, found))
        if self._say_criteria(listed, found):
            self._sections._fit()

    def _clear_criteria(self) -> None:
        keys = self._said_by_band(self.listed())
        if keys:
            self.criteria.clear(keys[0])

    # --- heights, for the stacks ----------------------------------------------------------

    def upper_height(self, gap: int) -> int:
        """What the upper stack shows besides its open section."""
        band = 0 if self.band.isHidden() else gap + self.band.maximumHeight()
        if not self.slot.isHidden():
            band += gap + self.slot.sizeHint().height()
        if not self.export_band.isHidden():
            band += gap + self.export_band.maximumHeight()
        return self.row.height() + (0 if self.upper_line.isHidden() else gap + self.upper_line.height()) + band

    def lower_height(self) -> int:
        return 0 if self.lower_line.isHidden() else self.lower_line.height()

    # --- what it opens ----------------------------------------------------------------------

    def choose(self, key: str) -> None:
        """A click on a button of the row. On the one of AGENT, EXPORTING or CONFIGURATION while it is open, the
        panels come back; on the open tab, both its halves are open again."""
        sections, (top, bottom) = self._sections, self._open_keys()
        if key == AGENT:
            if top == AGENT:
                self.open_tab(self._last)
            else:
                sections.open_top(AGENT, by_user=True)
        elif key in rules.ALONE:
            if bottom == key and top != AGENT:
                self.open_tab(self._last)
            else:
                sections.open_section(key, by_user=True)
                if self._open_keys()[0] is not None:  # AGENT stays above what other code opens, not above a click
                    sections._open_top(None, fold=True)
        else:
            self.open_tab(key)

    def open_tab(self, key: str) -> bool:
        """Both halves of a tab, whatever was open; the first tab when this one has gone."""
        sections, listed = self._sections, self.listed()
        tab = next((entry for entry in listed if entry.key == key), listed[0] if listed else None)
        if tab is None:
            return False
        self._last = tab.key
        if tab.bottom and not sections._open_in_stack(tab.bottom):
            sections.open_section(tab.bottom, by_user=True)
        if tab.top:
            if not sections._open_in_stack(tab.top):
                sections._open_top(tab.top)
        elif self._open_keys()[0] is not None:
            sections._open_top(None, fold=True)
        if not tab.bottom and self._open_keys()[1] is not None:
            sections._toolbox.setCurrentWidget(sections._nothing)
        return True

    def fold_above(self) -> None:
        sections = self._sections
        if self._open_keys()[0] is None and self.above:
            sections.open_top(self.above, by_user=True)
        elif sections._may_fold_top():
            sections._open_top(None, fold=True)

    def fold_below(self) -> None:
        sections = self._sections
        if self._open_keys()[1] is None and self.below in sections._pages:
            sections._toolbox.setCurrentWidget(sections._pages[self.below])
        elif sections._may_fold_bottom():
            sections._toolbox.setCurrentWidget(sections._nothing)

    def place_agent(self, place: str) -> None:
        """``above`` the lower panel of the last duo, on the ``whole`` dock, or away (``close``)."""
        sections = self._sections
        if place == "close":
            self.open_tab(self._last)
        elif place == "whole":
            sections._toolbox.setCurrentWidget(sections._nothing)
        else:
            tab = next((entry for entry in self.listed() if entry.key == self._last), None)
            if tab is not None and tab.bottom:
                sections._toolbox.setCurrentWidget(sections._pages[tab.bottom])
        self.refresh()  # the button clicked stays pressed or not as the dock is

    # --- the menu of a tab --------------------------------------------------------------------

    def _tab(self, key: str) -> Any:
        return next((entry for entry in self.listed() if entry.key == key), None)

    def _on_tab_menu(self, key: str, place: Any) -> None:
        """A right click on a tab: the menu of each of its panels, and what folds or opens one of its halves."""
        sections, tab = self._sections, self._tab(key)
        if tab is None or not (tab.top and tab.bottom) or sections.on_tab_menu is None:
            sections._on_chip_menu(key, place)
            return
        folds = []
        if self._last == key and AGENT != self._open_keys()[0]:
            titles = {name: REGISTRY.get(name).title for name in (tab.top, tab.bottom) if REGISTRY.get(name)}
            for name, opened, able, run in ((tab.top, self._open_keys()[0] is not None, sections._may_fold_top(),
                                             self.fold_above),
                                            (tab.bottom, self._open_keys()[1] is not None, sections._may_fold_bottom(),
                                             self.fold_below)):
                text = (_tr("Fold {title}") if opened else _tr("Open {title}")).format(title=titles.get(name, name))
                folds.append((text, run, able or not opened))
        sections.on_tab_menu([tab.top, tab.bottom], folds, place)

    # --- moved ------------------------------------------------------------------------------

    def _on_dropped_out(self, key: str, place: Any) -> None:
        """A tab was dropped out of the dock: both its panels go, side by side with nothing left behind."""
        tab = self._tab(key)
        self._sections._on_dropped_out(key, place)
        other = tab.bottom if tab is not None and key == tab.top else ""
        if other and key in self._sections.detached and self._sections.on_tab_out is not None:
            self._sections.on_tab_out(key, other)

    def _on_moved(self, move: list) -> None:
        """A tab was dragged among the others: the rails take that order, the project keeps it."""
        key, index = move
        order = rules.moved(self.listed(), key, index)
        if not order:
            return
        sections = self._sections
        for rail in (sections.top_rail, sections.bottom_rail):
            own = [name for name in rail.sections() if not sections._is_custom(name)]
            custom = [name for name in rail.sections() if sections._is_custom(name)]
            rail.set_sections(own + sorted(custom, key=lambda name: order.index(name) if name in order else len(order)))
        sections._save_orders()
        sections.refresh_rails()

    def _on_dropped_in(self, key: str, index: int) -> None:
        """The chip of a section apart was dropped on the row: it comes back."""
        if self._sections.on_dropped is not None:
            self._sections.on_dropped(key, index)
