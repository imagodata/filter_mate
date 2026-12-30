# -*- coding: utf-8 -*-
"""The face of the dock: one row of tabs, one for each duo of panels, and a line above each half.

``APP.DOCKWIDGET.SECTION_HEADERS`` = ``rail`` (the default). The stacks stay those of ui/layout/dock_chrome.py: the same
pages above and below the splitter, opened by the same rules. What changes is what lists them. A rail for each stack
made the user put a pair together from two rows of icons, and the lower one stood in the middle of the dock; here a
click opens both halves, whatever the number of panels.

* AGENT is the first button of the row and never leaves it. Open, it always takes the whole dock (asked on
  21/12/2026): nothing below it, no band of criteria, and its line has its name only. Its button or a tab puts the
  panels back as they were. A panel that other code opens below meanwhile waits, and is what comes back.
* EXPORTING and CONFIGURATION take the whole dock: nothing above them helps to export.
* The chain of the splitter opens: each half then has its own row of tabs, and the panels above and below are chosen
  separately. The two that show do not work on the same choice, unless they make a duo; the bar serves both. Closed
  again on two panels that show, they stay, and open together from then on (``pull``): the chain links what is seen.
  The entry of the list, « Choose the upper and the lower panels separately », only opens or closes it: it links nothing
  (Simon, 18/12/2026).
* Each half of FilterMate's own duo has a line with its name, its menu and an arrow that folds it; folded, the line
  stays. The widgets of a custom panel name themselves in their cards: such a panel has no line while it is open.

The two rails stay as objects, hidden: they hold the order of the sections, which the project keeps.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QObject, QPoint, QSettings, Qt, QTimer
from qgis.PyQt.QtWidgets import QApplication, QSizePolicy, QToolTip, QVBoxLayout, QWidget

from ...core.modules import tabs as rules
from ...core.modules.duos import AGENT, EXPLORING, FILTERING
from .section_registry import REGISTRY

logger = logging.getLogger("FilterMate")
APART_KEY = "FilterMate/panels_apart"  # the chain of the splitter was left open


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def _band_said(criteria: Any, keys: List[str], found: Dict[str, list], only: bool = False) -> Tuple[list, Any]:
    """What a band says of the panels ``keys``: their criteria, then those of the other panels with the name of their
    panel, and what they keep (``PanelCriteria.figures``): the band of the dock. ``only``: theirs alone, and what they
    keep of their own layers (a block of the panels window: never the state of another block)."""
    said = [(key, criterion.row_id, criterion.text, "" if key in keys else criteria.title(key))
            for key in (keys if only else dict.fromkeys((*keys, *found))) for criterion in found.get(key, ())]
    return said, criteria.figures(keys, only=True) if only else criteria.figures(keys)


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
        self.unchained = str(QSettings().value(APART_KEY, "")).lower() in ("true", "1")
        self._rest = [EXPLORING, FILTERING]  # what each half shows, or comes back to
        self._unfolded = [True, True]  # whether it was open before AGENT, EXPORTING or CONFIGURATION took its place
        self._agent_whole = False
        self._held: Optional[tuple] = None  # (what the panels come back to, the panel that waits): see ``hold_above``
        self._told: tuple = ()  # what ``_tell_halves`` said last; nothing while the halves open together
        self.criteria: Any = None  # ui/controllers/panel_criteria.py: what the custom panels choose (``set_panels``)
        self.on_link: Any = None  # called with (the panel above, the one below or FILTERING) to make them a duo
        self.on_explorer: Any = None  # called with the custom panel a click of the row just put above FILTERING
        self._stood = ""  # what stood above FILTERING the last time a click found it below (``_say_explorer``)
        self.row, self.lower_row = (
            make_tabs(parent, accepts=lambda key, place=stack: self._takes(key, place), dark=sections._dark,
                      icons=getattr(sections._dock, "_icon_manager", None))
            for parent, stack in ((sections.top, "top"), (below, "bottom")))
        self.lower_row.setObjectName("widget_lower_tabs")
        self.lower_row.serve_half()
        self.row.on_theme = self._on_theme
        for row, stack in ((self.row, "top"), (self.lower_row, "bottom")):
            row.hide()
            row.chosen.connect(self.choose)
            row.reordered.connect(self._on_moved)
            row.dropped_in.connect(lambda key, index, place=stack: self._on_dropped_in(key, index, place))
            row.dropped_out.connect(self._on_dropped_out)
            row.menu_requested.connect(self._on_tab_menu)
            row.on_rename = getattr(sections, "_rename_from_chip", None)  # a double click renames a panel
        from ..widgets.chain_button import ChainButton
        self.chain = ChainButton(sections._splitter, sections._dark)
        self.chain.clicked.connect(lambda _checked=False: self._on_chain())
        # The entry of the list parts or joins the halves, never links: it needs no panel of the project to be there;
        # not during a layout session (``_apart_asked``)
        self.row.set_chain(lambda: self.unchained if self._has_custom() else None, self._apart_asked)
        self.upper_line, self.lower_line = HalfHeader(sections.top), HalfHeader(below)
        for line, fold in ((self.upper_line, self.fold_above), (self.lower_line, self.fold_below)):
            line.hide()
            line.fold_asked.connect(fold)
            line.menu_asked.connect(lambda place, asked=line: sections._on_chip_menu(asked.key(), place))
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
        self.export_band.emptied.connect(lambda _empty: self._sync_main())
        self._layers_timer = QTimer(self)  # once for all the layers of a project that opens
        self._layers_timer.setSingleShot(True)
        self._layers_timer.setInterval(0)
        self._layers_timer.timeout.connect(self._sync_main)
        try:  # Filter has its colour while there is a layer to filter (ui/layout/main_action.py)
            from qgis.core import QgsProject
            project = QgsProject.instance()
            for signal in (project.layersAdded, project.layersRemoved, project.cleared):
                signal.connect(self._layers_moved)
        except (ImportError, AttributeError, RuntimeError, TypeError):  # outside QGIS
            logger.debug("The project does not say when its layers change", exc_info=True)

    def set_panels(self, criteria: Any, create_button: Any, link: Any = None, open_at: Any = None) -> None:
        """What the custom panels choose, the button that creates one, hidden with the rail it is in, what makes
        a duo of two panels (``on_link``), and what « + » of the row opens under itself (``open_at``)."""
        self.criteria, self.on_link = criteria, link
        self.row.set_creator(create_button, open_at=open_at)
        self.row.set_history(self._show_history, lambda: self._project_history() is not None)
        self.row.set_layouts(self._layout_now, self.ask_layout)
        self._say_window()

    def _say_window(self) -> None:
        """The button of the panels window, at the end of the row: there while the project has panels of widgets,
        pressed while they are in the window."""
        panels = getattr(self._sections._dock, "_fm_panels", None)
        holds = getattr(panels, "window_holds_all", None)
        self.row.set_window(holds() if callable(holds) else None, getattr(panels, "toggle_window", None))

    def _layout_now(self) -> str:
        from .layout_preset import preset_now
        return preset_now(self._sections._dock)

    def ask_layout(self, name: str) -> None:
        """A layout of the list, « Layout ▸ », or of « Common settings » (ui/widgets/common_settings.py). Not during a layout session, as the chain:
        the panels edited stay in view, and it says why."""
        if self._editing():
            self._say_editing(_tr("Finish editing the widgets to change the layout of the panel."))
            return
        from .layout_preset import put_soon
        put_soon(self._sections._dock, name)

    def _show_history(self) -> None:
        """« Project history… » of the list: the steps of the panels and of the dock, where a right click on Undo
        shows them, over the bar."""
        controller = self._project_history()
        if controller is not None:
            controller.open()

    def _project_history(self) -> Any:
        history = getattr(self._sections._dock, "_history_controller", None)
        return history() if callable(history) else None

    # --- what it shows ------------------------------------------------------------------

    def set_on(self, on: bool) -> None:
        self.on = on
        self.row.setVisible(on)
        if not on:
            self._tell_halves()
            for widget in (self.upper_line, self.lower_line, self.band, self.slot, self.export_band, self.lower_row):
                widget.hide()
            self._hold_chain(False)
            self._sync_main()
            self._hold_handle(True)

    def _in_stacks(self) -> Tuple[List[str], List[str], set]:
        """The sections of each stack that are in the dock, in their order, and the custom ones."""
        sections = self._sections
        top, bottom = ([key for key in rail.sections() if key in sections._pages and key not in sections.detached
                        and sections.section_shown(key)] for rail in (sections.top_rail, sections.bottom_rail))
        return top, bottom, {key for key in top + bottom if sections._is_custom(key)}

    def halves(self) -> Tuple[List[rules.Tab], List[rules.Tab]]:
        """The tabs of each half, chosen separately."""
        return rules.apart(*self._in_stacks())

    def listed(self) -> List[rules.Tab]:
        if self.apart:
            above, below = self.halves()
            return above + below
        top, bottom, custom = self._in_stacks()
        return rules.tabs(top, bottom, self._sections._mates, custom, self._sections._explorers)

    # --- the two halves chosen separately ---------------------------------------------------

    @property
    def apart(self) -> bool:
        """Each half has its own tabs: the chain is open. Without a panel of widgets there is nothing to part."""
        return self.on and self.unchained and self._has_custom()

    def _has_custom(self) -> bool:
        return any(self._sections._is_custom(key) and key not in self._sections.detached
                   for key in self._sections._pages)

    def to_link(self) -> Optional[Tuple[str, str]]:
        """The panels that show above and below, when the chain can make them a duo: a panel of widgets above another
        one, or above FILTERING (it stands in the place of EXPLORING). None with one half alone, under AGENT, for
        EXPLORING, which goes with FILTERING whatever shows under it, and for FILTERING under a panel that filters by
        itself (core/modules/roles.py): written, that link would not hold, and the chain would offer it again."""
        editor = getattr(self._sections._dock, "_fm_layout_editor", None)
        if not self.on or (editor is not None and editor.editing):
            return None  # a session of the layout puts the panels back as they were when it is given up: no duo then
        top, bottom = self._open_keys()
        custom = self._sections._is_custom
        if top and bottom and custom(top) and (custom(bottom) or bottom == FILTERING):
            return None if bottom == FILTERING and top in self._sections._own else (top, bottom)
        return None

    def _is_duo(self, pair: Tuple[str, str]) -> bool:
        """The project says these two open together."""
        top, bottom = pair
        return top in self._sections._explorers if bottom == FILTERING else self._sections._mates.get(top) == bottom

    def _link(self, pair: Tuple[str, str]) -> bool:
        """The project is asked to make a duo of ``pair``. False when it cannot now (a panel at work, a project it
        cannot write): the reason is said in the panel above."""
        if self.on_link is None:
            return self._is_duo(pair)
        try:
            return bool(self.on_link(*pair))
        except RuntimeError:  # the dock went away
            return False

    def _on_chain(self) -> None:
        """A click on the chain. One row of tabs, and two panels in view that make no duo (one opened beside the
        other by the agent, or by the list): they are linked, the chain has nothing to open."""
        try:
            pair = self.to_link()
            if not self.unchained and pair is not None and not self._is_duo(pair):
                if self._link(pair):
                    self._last = pair[0]
                    self._sections.refresh_rails()
            else:
                self.pull(not self.unchained)
        finally:
            if self.chain.wanted:  # the button checks itself when clicked: it says what the dock shows, whatever
                self.chain.say(*self._chain_says())  # the click did, a refusal and an error included

    def _editing(self) -> bool:
        """A layout session is open: the panels stay as they are until it ends."""
        editor = getattr(self._sections._dock, "_fm_layout_editor", None)
        return editor is not None and editor.editing is True

    def editing_changed(self) -> None:
        """A layout session began or ended: the chain says again what a click on it does (``_chain_says``)."""
        if self.on and self.chain.wanted:
            self.chain.say(*self._chain_says())

    def _waits(self, *keys: str) -> bool:
        """A tab dragged waits for the session of a duo when it moves one of its two panels, and says so; any other
        session lets it go, as before 18/12/2026 (``sections_changed`` follows the order)."""
        edited = getattr(getattr(self._sections._dock, "_fm_layout_editor", None), "edited_duo", None)
        duo = edited() if callable(edited) and self._editing() else ()
        if not any(key in duo for key in keys if key):
            return False
        self._say_editing(_tr("Finish editing the layout to move the tabs."))
        return True

    def _say_editing(self, words: str) -> None:
        """Why the chain or a tab does nothing now, where the user looks: by the chain, else on the message bar."""
        try:
            if self.chain.isVisible():
                QToolTip.showText(self.chain.mapToGlobal(QPoint(0, self.chain.height())), words, self.chain)
                return
        except RuntimeError:  # the dock went away
            return
        from ...infrastructure.feedback import show_warning
        show_warning(words)

    def pull(self, apart: bool) -> None:
        """The chain opens or closes, by a click on it. Closed on two panels that show,
        they are a duo from now on (``on_link``), and stay: until 18/12/2026 the panel above brought the one the
        project gave it, or none, and the click on a link sent away what it was meant to hold. A duo the project
        cannot write now leaves the chain open. Not during a layout session: it parted the halves in silence, the
        panels edited out of view (asked on 18/12/2026); it says why instead."""
        if self._editing():
            self._say_editing(_tr("Finish editing the layout to link or part the panels."))
            return
        pair = None if apart or not self.apart else self.to_link()
        if pair is not None:
            if not self._link(pair):
                return
            self._told = (None,)  # the duos are others: said again, a panel above FILTERING shows the same two halves
        self.set_apart(apart)

    def _apart_asked(self, apart: bool) -> None:
        """The entry of the list, « Choose the upper and the lower panels separately » (``set_apart``). Not during a
        layout session, as the chain: the panels edited stay in view, and it says why."""
        if self._editing():
            self._say_editing(_tr("Finish editing the layout to link or part the panels."))
            return
        self.set_apart(apart)

    def set_apart(self, apart: bool) -> None:
        """Open or close the chain. Open, what shows stays; closed, the panel above brings the one it goes with, or
        the one below when nothing shows above (``pull`` makes a duo of the two that show first)."""
        if apart == self.unchained:
            return
        sections, (top, bottom) = self._sections, self._open_keys()
        self.unchained = apart
        QSettings().setValue(APART_KEY, apart)
        if not apart and self.on:
            below = bottom
            if top == AGENT:  # it has the whole dock: the panel it gives back below, if that half was open
                below = (self._rest[1] or None) if self._unfolded[1] else None
            under = top == AGENT and below is not None and below not in rules.ALONE
            folded = top is None and bottom is not None and bottom not in rules.ALONE
            # Under AGENT the panel below is the one that comes back: it stays. So does it under a half the user
            # folded: the panel that half would come back to brought its own, and sent away the only one in view
            tab = rules.current(self.listed(), None if under or folded else self._rest[0] or None,
                                self._rest[1] or None)
            if tab is not None:
                self._last = tab.key
                if bottom not in rules.ALONE and top != AGENT:
                    self.open_tab(tab.key)
        sections.refresh_rails()
        self._tell_halves()
        sections._told_open()

    def showing(self) -> Tuple[str, str]:
        """What each half shows, or comes back to once unfolded, or once AGENT or EXPORTING closes."""
        return self._rest[0], self._rest[1]

    def parted(self) -> bool:
        """EXPLORING and FILTERING do not show together: each one is as it is beside a panel of its own."""
        if self.apart:
            return self.showing() != (EXPLORING, FILTERING)
        return self.on and self._rest[1] == FILTERING and self._rest[0] in self._sections._explorers

    def explorer(self) -> str:
        """The custom panel in the place of EXPLORING, above FILTERING; "" without one. What is chosen in it selects,
        and the bar serves FILTERING, which filters from that selection. With FILTERING folded, the panel filters by
        itself. So does a panel whose spatial filter has layers ticked, though FILTERING shows under it (put there by
        hand with the halves chosen separately, or left there by a layout session): the bar is its own, and FILTERING
        there is as it is under EXPLORING (core/modules/roles.py; review of 21/12/2026)."""
        above = self._above_filtering()
        return above if self._sections._is_custom(above) and above not in self._sections._own else ""

    def _above_filtering(self) -> str:
        """What stands above FILTERING while it shows below: a custom panel or EXPLORING; "" when it does not."""
        if not self.on or self._open_keys()[1] != FILTERING:
            return ""
        top = self._open_keys()[0]
        return (top if top not in (None, AGENT) else self._rest[0] if self._rest[1] == FILTERING else "") or ""

    def working(self, mates: Dict[str, str]) -> Dict[str, str]:
        """The panels that work together, both ways: one Filter applies what both choose, and their choices on the
        same layer are crossed on the map. The duos of the project, ``mates``; chosen separately, the two custom
        panels that show, whatever the project says, and the duos of which one panel is out of the dock."""
        if not self.apart:
            return dict(mates)
        away = self._sections.detached
        found = {key: mate for key, mate in mates.items() if key in away or mate in away}
        top, bottom = self.showing()
        if all(self._sections._is_custom(key) and key not in found for key in (top, bottom)):
            found.update({top: bottom, bottom: top})
        return found

    def _tell_halves(self) -> None:
        """The controllers are told once what shows, and what works together, changed: another panel in a half, one
        taken out of the dock, the chain, the row of tabs left for the rails."""
        state = (*self._rest, *sorted(self._sections.detached)) if self.apart or self.parted() else ()
        if state != self._told:
            self._told = state
            self._sections.halves_changed()

    def beside(self, key: str) -> None:
        """Chosen separately, ``key`` has just opened: the other half stays as it is. EXPORTING and CONFIGURATION
        alone take the dock, and the other half comes back when they go."""
        sections, (top, bottom) = self._sections, self._open_keys()
        if key in rules.ALONE:
            if top not in (None, AGENT):
                sections._open_top(None, fold=True)
        elif key == top:
            if key != AGENT and self._unfolded[1] and (bottom in rules.ALONE or bottom is None and self._agent_whole):
                self._open_below(self._rest[1])
        elif top is None and self._rest[0] and self.below in rules.ALONE:  # what showed until now
            sections._open_top(self._rest[0])

    def _settle(self, top: Optional[str], bottom: Optional[str]) -> None:
        """What each half shows is what it comes back to; a panel that went leaves its place to none."""
        above, below = self.halves()
        self._agent_whole = top == AGENT and bottom is None
        if bottom not in rules.ALONE and not self._agent_whole:
            # A half folded by the user stays folded when AGENT, EXPORTING or CONFIGURATION gives the dock back
            self._unfolded = [self._unfolded[0] if top == AGENT else top is not None, bottom is not None]
        if top is not None and top != AGENT:
            self._rest[0] = top
        if bottom is not None and bottom not in rules.ALONE:
            self._rest[1] = bottom
        for index, listed in ((0, above), (1, below)):
            if self._rest[index] not in {tab.key for tab in listed}:
                self._rest[index] = ""

    def _refresh_apart(self, top: Optional[str], bottom: Optional[str]) -> None:
        sections, dark = self._sections, self._sections._dark()
        self._settle(top, bottom)
        above, below = self.halves()
        alone, whole = bottom in rules.ALONE, top == AGENT and bottom is None
        self.above = top or ("" if alone else self._rest[0])
        self.below = bottom or ("" if whole else self._rest[1])
        titles = {key: REGISTRY.get(key).title for key in sections._pages if REGISTRY.get(key) is not None}
        found = self._criteria()
        from ..widgets.duo_tabs import fixed_order
        for row, tabs, shown, resting in (
                (self.row, above, bottom if alone and top is None else top, self._rest[0]),
                (self.lower_row, below, None if alone else bottom, self._rest[1])):
            order = [tab.key for tab in tabs]
            row.set_tabs(fixed_order(self._fixed(), order) if row is self.row else order,
                         rules.labels(tabs, titles, ""), shown, self._counts(tabs, found), resting, halved=True)
        lower = bool(below) and not alone and not whole
        self.lower_row.setVisible(lower)
        # Without the row of the lower half, the list of the other one names its panels too
        names = {} if lower else rules.labels(below, titles, "")
        self.row.set_elsewhere([(tab.key, names[tab.key][0]) for tab in below if tab.key in names])
        for line, key, other in ((self.upper_line, top, bottom), (self.lower_line, bottom, top)):
            named = key is not None and not sections._is_custom(key)  # the rows of tabs name the others
            line.setVisible(named)
            if named:
                line.set_section(key, titles.get(key, key), True, other is not None, dark)
        self._say_criteria(self.listed(), found)

    def _choose_apart(self, key: str) -> None:
        """A click on a tab of either half: it opens there, and the other half stays. On the open tab, the half folds
        when the other one is open."""
        sections = self._sections
        if self._open_keys()[0] == AGENT:
            # It has the whole dock: the panels come back first (a panel opened below would wait, it is not a click),
            # and a tab of the half that has no row under AGENT, named by the list, opens in it
            self._back()
            if sections._open_in_stack(key):
                return
        if not sections._open_in_stack(key):
            sections.open_section(key, by_user=True)
        elif key == self._open_keys()[0]:
            if sections._may_fold_top():
                sections._open_top(None, fold=True)
        elif sections._may_fold_bottom():
            sections._toolbox.setCurrentWidget(sections._nothing)

    def _open_below(self, key: str) -> None:
        sections = self._sections
        sections._toolbox.setCurrentWidget(sections._pages.get(key, sections._nothing))

    def give_back(self) -> None:
        """AGENT, EXPORTING or CONFIGURATION leaves the dock to the panels it held, by other means than the click on its
        button of the row (AGENT moved to a panel of its own, a session of the layout, a click on a section). As that
        click does, a panel that waited above FILTERING says it (``_say_explorer``): it is the first time FILTERING
        shows under it."""
        above = self._above_filtering()
        self._back()
        self._say_explorer(above)

    def _back(self) -> None:
        """From AGENT, EXPORTING or CONFIGURATION, to the panels that were there."""
        if not self.apart:
            self.open_tab(self._last)
            return
        sections, (above, below) = self._sections, self.halves()
        top, bottom = self.showing()
        if not top and not bottom:
            top, bottom = (above[0].key if above else ""), (below[0].key if below and not above else "")
        elif self._unfolded == [True, False] and top:
            bottom = ""
        elif self._unfolded == [False, True] and bottom:
            top = ""
        agent = self._open_keys()[0] == AGENT  # above first: it gives the dock back, a panel opened under it waits
        if not agent:
            self._open_below(bottom)
        if top:
            sections._open_top(top)
        else:
            sections._open_top(None, fold=True)
        if agent:
            self._open_below(bottom)

    def _fixed(self) -> List[str]:
        sections = self._sections
        return [key for key in rules.FIXED if key in sections._pages and key not in sections.detached
                and sections.section_shown(key)]

    def _hold_chain(self, shown: bool) -> None:
        """The chain, and the height of the handle it stands on."""
        from ..widgets.chain_button import ROOM
        from .mockup_layout import BLOCK, set_handle_height, set_handle_lined
        splitter = self._sections._splitter
        height = ROOM if shown else BLOCK
        handle = splitter.handle(1) if splitter.count() > 1 else None
        # The chain stands on a line, with one half open too (the handle is off then, and drew nothing)
        set_handle_lined(splitter, shown)
        if handle is not None and (shown or self.chain.wanted) and handle.sizeHint().height() != height:
            set_handle_height(splitter, height)
        self.chain.set_wanted(shown)  # what it says waits for the end of ``refresh``: the tab open is known then

    def _chain_says(self) -> Tuple[bool, str]:
        """Whether the chain is drawn closed, and what a click on it does when it is not what it always says: it is
        closed over a duo, never between two panels that make none, nor beside a panel that has none."""
        def title(key: str) -> str:
            section = REGISTRY.get(key)
            return section.title if section is not None else key

        sections, pair = self._sections, self.to_link()
        if self._editing():
            return not self.unchained, _tr("Finish editing the layout to link or part the panels.")
        if pair is not None and not self._is_duo(pair):
            return False, _tr("Click to link “{above}” and “{below}”: they will open together.").format(
                above=title(pair[0]), below=title(pair[1]))
        if self.unchained:
            return False, ""
        top, bottom = self._open_keys()
        listed = self.listed()
        tab = None if bottom in rules.ALONE else rules.current(listed, None if top == AGENT else top, bottom,
                                                               self._last)
        if tab is None:
            tab = next((entry for entry in listed if entry.key == self._last), None)
        # A panel whose other one is out of the dock has a tab of its own, and a duo all the same
        if (tab is not None and sections._is_custom(tab.key) and not (tab.top and tab.bottom)
                and tab.key not in sections._mates and tab.key not in sections._explorers):
            return False, _tr("“{title}” opens alone. Click to choose the panel of the other half.").format(
                title=title(tab.key))
        return True, ""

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
        self._restore_held(top)
        self._hold_chain(self._has_custom() and bottom not in rules.ALONE
                         and not (top == AGENT and bottom is None))
        if self.apart:
            self._refresh_apart(top, bottom)
            self._refreshed(top, bottom)
            self._tell_halves()
            return
        self.lower_row.hide()
        self.row.set_elsewhere(())
        listed = self.listed()
        tab = rules.current(listed, top, bottom, self._last)
        if tab is not None and top != AGENT and bottom not in rules.ALONE:
            self._last, self._rest = tab.key, [tab.top, tab.bottom]
        self.above, self.below = rules.halves(tab, top, bottom)
        shown = AGENT if top == AGENT else bottom if bottom in rules.ALONE else tab.key if tab is not None else None
        from ..widgets.duo_tabs import fixed_order
        titles = {key: REGISTRY.get(key).title for key in sections._pages if REGISTRY.get(key) is not None}
        found = self._criteria()
        self.row.set_tabs(fixed_order(self._fixed(), [entry.key for entry in listed]),
                          rules.labels(listed, titles, _tr("Explore + filter")), shown, self._counts(listed, found),
                          self._last)
        dark = sections._dark()
        for line, key, opened, other in ((self.upper_line, self.above, top, bottom),
                                         (self.lower_line, self.below, bottom, top)):
            line.setVisible(bool(key) and not (key == opened and sections._is_custom(key)))
            if key:
                line.set_section(key, titles.get(key, key), key == opened, other is not None, dark)
        self._say_criteria(listed, found)
        self._refreshed(top, bottom)
        self._tell_halves()

    def _refreshed(self, top: Optional[str], bottom: Optional[str]) -> None:
        self._say_window()
        if self.chain.wanted:  # what shows is known now: the tab opened, the panel of each half
            self.chain.say(*self._chain_says())
        label = getattr(self._sections, "_agent_trailer", None)
        if label is not None:  # where the requests of AGENT go: on its line, not on the one of EXPLORING
            label.setVisible(self.above == AGENT)
        self.show_slot()
        self._sync_main()
        self._hold_handle(top is not None and bottom is not None)

    def show_slot(self) -> None:
        """The band that holds the relation is there while FILTERING or EXPLORING is, one of them folded included:
        what it filters by stays in view. Not under AGENT, which has the whole dock (21/12/2026)."""
        top, bottom = self._open_keys()
        self.slot.setVisible(self._holds_band() and bottom not in rules.ALONE and top != AGENT)
        native = getattr(self._sections._dock, "_fm_native", None)
        self.export_band.setVisible(self.on and bottom == "exporting" and top != AGENT
                                    and native is not None and native.cards)

    def _holds_band(self) -> bool:
        """The duo in use, or to come back to after AGENT, is EXPLORING and FILTERING, and their band is here."""
        if not self.on or self.slot.layout().count() == 0:
            return False
        if self.apart or self.parted():
            return self.showing() == (EXPLORING, FILTERING)
        tab = next((entry for entry in self.listed() if entry.key == self._last), None)
        return tab is not None and tab.bottom == "filtering"

    def filter_in_view(self) -> bool:
        """FILTERING is folded, and its band still says what Filter would keep: the button acts, as it does for the
        custom panels whose band is in view (``served``). Not under AGENT: no band, no Filter."""
        top, bottom = self._open_keys()
        return self._holds_band() and bottom is None and top != AGENT

    def _hold_handle(self, both: bool) -> None:
        """The handle is there while both halves are open: there is nothing to share with one."""
        splitter = self._sections._splitter
        handle = splitter.handle(1) if splitter.count() > 1 else None
        if handle is not None and handle.isEnabled() != both:
            handle.setEnabled(both)

    def _layers_moved(self, *_args: Any) -> None:
        if self.on:
            self._layers_timer.start()

    def _sync_main(self) -> None:
        manager = getattr(self._sections._dock, "_action_bar_manager", None)
        sync = getattr(manager, "sync_main", None)
        if callable(sync):
            sync()

    def _on_theme(self, dark: bool) -> None:
        if self.on:
            for line in (self.upper_line, self.lower_line, self.chain):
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
        if self.apart:
            return [key for key in self.showing() if self._sections._is_custom(key)]
        tab = rules.current(listed, None if top == AGENT else top, bottom, self._last)
        if tab is None:
            tab = next((entry for entry in listed if entry.key == self._last), None)
        return [key for key in (tab.top, tab.bottom) if key and self._sections._is_custom(key)] if tab else []

    def said(self) -> List[str]:
        """The panels whose choices the band says: their own line under their rows does not say it again. Those of a
        band hidden at rest too: it comes back with their first choice."""
        return self._said_by_band(self.listed()) if self.on and self.criteria is not None else []

    def served(self) -> List[str]:
        """The custom panels of the duo, one folded or both under AGENT included: the bar filters by their criteria,
        that the band keeps in view. None while one stands above FILTERING, which filters (``explorer``)."""
        return self._said_by_band(self.listed()) if self.on and not self.explorer() else []

    def under_agent(self) -> bool:
        return self.on and self._open_keys()[0] == AGENT

    def _say_criteria(self, listed: List[rules.Tab], found: Dict[str, list]) -> bool:
        """The band says the criteria of the duo, then those of the other panels: they share one choice, and what is
        chosen in a tab filters in all of them. True when it came, went or took another height."""
        # Under AGENT, which has the whole dock, no band: what is chosen stays chosen
        keys = self._said_by_band(listed) if self.criteria is not None and not self.under_agent() else []
        hidden = self.band.isHidden()
        if not keys:
            self.band.setVisible(False)
            return not hidden
        said, figures = _band_said(self.criteria, keys, found)
        # Hidden at rest, chosen by the user on 18/12/2026: no choice and no filter, nothing to say. It is told all
        # the same: what it holds is never that of before. Seen while it holds a relation and a distance, those of
        # FILTERING (a panel above it, ``NativeDuo._panel_band``) or of the spatial filter of the duo turned on
        offer = bool(said) or bool(getattr(figures, "filtered", False))
        relation = getattr(self.criteria, "relation", None)  # of the spatial filter of the duo, set in the band
        if relation is not None and hasattr(self.band, "set_relation"):
            # Off or proposed (« intersect par défaut et buffer », asked on 18/12/2026): with a choice, never at rest
            self.band.set_relation(relation(keys, propose=offer), self.criteria.set_relation, offer=offer)
        shown = offer or bool(getattr(self.band, "holds_relation", lambda: False)())
        self.band.setVisible(shown)
        moved = self.band.say(said, figures, self.criteria.is_busy())
        if hasattr(self.band, "set_matching"):
            # Under a panel, what FILTERING would keep of its layers to filter: « → 484 matching », once chosen
            native = getattr(self._sections._dock, "_fm_native", None)
            matching = getattr(native, "matching", None) if said else None
            counted = [layer.layer_id for layer in getattr(figures, "layers", ())]  # the source must be one of them
            self.band.set_matching(*(matching(counted) if matching is not None else ("", "")))
        return hidden == shown or shown and moved  # it came, went, or took another height

    def say_bands(self, bands: List[Tuple[List[str], Any]]) -> None:
        """The band of each duo of the panels window, ``(its panels, its band)`` (``PanelsWindow.bands``), said and set
        here as that of the dock, at the same time. Each says its block alone: its choices, what its layers keep, and
        its « Unfilter » and « Clear » take back theirs, never those of another block (``only``; its block sets them,
        PanelsWindow.unfilter_block). Its block shows it while it has something of its own to say or to set
        (``PanelsWindow.bands_told``, 23/12/2026), as the dock shows its own."""
        if self.criteria is None or not bands:
            return
        criteria, found = self.criteria, self._criteria()
        busy, relation = criteria.is_busy(), getattr(criteria, "relation", None)
        for keys, band in bands:
            said, figures = _band_said(criteria, keys, found, only=True)
            if relation is not None and hasattr(band, "set_relation"):  # its spatial filter, as in ``_say_criteria``
                offer = bool(said) or bool(getattr(figures, "filtered", False))
                band.set_relation(relation(keys, propose=offer), criteria.set_relation, offer=offer)
            band.say(said, figures, busy)

    def update_criteria(self) -> None:
        """A choice, a filter or a selection changed: the numbers of the tabs and the band are said again."""
        if not self.on:
            return
        listed, found = self.listed(), self._criteria()
        for row in (self.row, self.lower_row):
            row.set_counts(self._counts(listed, found))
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

    def lower_height(self, gap: int) -> int:
        shown = [widget.height() for widget in (self.lower_row, self.lower_line) if not widget.isHidden()]
        return sum(shown) + gap * max(0, len(shown) - 1)

    @property
    def keeps_below(self) -> bool:
        """The lower stack stays in the dock though nothing is open in it: the row of its tabs, the line of its
        folded section, or the chain of the splitter is there."""
        return bool(self.below) or not self.lower_row.isHidden() or self.chain.wanted

    # --- what it opens ----------------------------------------------------------------------

    def choose(self, key: str) -> None:
        """A click on a button of the row. On the one of AGENT, EXPORTING or CONFIGURATION while it is open, the
        panels come back; on the open tab, both its halves are open again. Under the page of « + » nothing is shown
        open (its button is not checked): a click shows what it names, the page closes (18/12/2026: AGENT clicked
        after « Build a duo by hand » brought the panels)."""
        sections, (top, bottom) = self._sections, self._open_keys()
        covered = bool(getattr(self.row, "_creating", False))
        above = self._above_filtering()
        if key == AGENT:
            if top == AGENT and not covered:
                self._back()
            else:
                sections.open_top(AGENT, by_user=True)
        elif key in rules.ALONE:
            if bottom == key and top != AGENT and not covered:
                self._back()
            else:
                sections.open_section(key, by_user=True)
                if self._open_keys()[0] is not None:  # a panel above: nothing above them helps to export or to set up
                    sections._open_top(None, fold=True)
        elif self.apart:
            self._choose_apart(key)
        else:
            self.open_tab(key)
        self._say_explorer(above)

    def _say_explorer(self, before: str) -> None:
        """The click put another custom panel above FILTERING than ``before``: said (``on_explorer``), so that
        FILTERING takes its layer at once, not at the first choice made in it (20/12/2026, « changing just the panel
        above »). A click only: what other code opens moves no layer under the hands of the user. Another panel
        than the last one FILTERING was seen under: back from AGENT, EXPORTING or CONFIGURATION to the same panel,
        the layer the user, the legend or the agent gave FILTERING meanwhile stays (third review of 20/12/2026)."""
        if before:
            self._stood = before
        above = self._above_filtering()
        if not above:
            return  # FILTERING is not below now: what stood above it last is still the last
        last, self._stood = self._stood, above
        if above == last or not self._sections._is_custom(above) or self.on_explorer is None:
            return
        try:
            self.on_explorer(above)
        except Exception:  # noqa: BLE001 - the tab is open: a source that does not follow is no failure of the click
            logger.warning("The panel put above FILTERING was not said", exc_info=True)

    def step(self, forth: bool) -> bool:
        """The next button of the row opens (``forth``), or the one before, round the row: Ctrl+PgDown and Ctrl+PgUp
        of the dock (18/12/2026: changing tab took the mouse). AGENT and EXPORTING are of that walk, as they are of
        the row; a tab the row has no room for too. With each half chosen separately, it is the walk of the half the
        keyboard is in. False when there is no other one to open."""
        row = self.row
        if self.apart and self.lower_row.isVisible():
            focus, below = QApplication.focusWidget(), self.lower_row.parentWidget()
            if focus is not None and below is not None and (focus is below or below.isAncestorOf(focus)):
                row = self.lower_row
        keys = row.walk()
        if not self.on or not row.isVisible() or len(keys) < 2:
            return False
        current = row.current()
        if current in keys:
            key = keys[(keys.index(current) + (1 if forth else -1)) % len(keys)]
        else:
            key = keys[0 if forth else -1]
        if key == current:
            return False
        self.choose(key)
        # The page that had the focus is hidden: Qt hands it to the next widget of the window, which may be the map
        # or the other half. The keys stay those of the dock, and of the half walked: the next step too.
        focus, home = QApplication.focusWidget(), row.parentWidget() if row is self.lower_row else self._sections._dock
        if focus is None or not focus.isVisible() or home is None or not (focus is home or home.isAncestorOf(focus)):
            row.setFocus(Qt.FocusReason.ShortcutFocusReason)
        return True

    def open_tab(self, key: str) -> bool:
        """Both halves of a tab, whatever was open; the first tab when this one has gone. Chosen separately, a panel
        in its half."""
        sections, listed = self._sections, self.listed()
        if self.apart:
            return bool(sections.open_section(key, by_user=True))
        tab = next((entry for entry in listed if entry.key == key), listed[0] if listed else None)
        if tab is None:
            return False
        self._last = tab.key
        if self._open_keys()[0] == AGENT:  # it gives the dock back first: a panel opened below it would wait
            sections._open_top(tab.top or None, fold=not tab.top)
        if tab.key in sections._explorers and not sections._open_in_stack(tab.top):
            sections._open_top(tab.top)  # first: FILTERING alone would bring EXPLORING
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

    def hold_below(self, key: str) -> None:
        """Other code opened ``key`` below while AGENT has the whole dock: it does not show, it is what the panels come
        back to, with the half above as it was (a half the user had folded stays folded, the halves chosen
        separately)."""
        self._keep_before_holding(key)
        if self.apart:
            self._rest[1] = key
            self._unfolded[1] = True
            return
        tab = next((entry for entry in self.listed() if entry.key == self._last and entry.bottom == key), None)
        tab = tab or next((entry for entry in self.listed() if entry.bottom == key), None)
        if tab is not None:
            self._last, self._rest = tab.key, [tab.top, tab.bottom]

    def hold_above(self, key: str) -> None:
        """Other code opened the custom panel ``key`` above while AGENT has the whole dock: it waits, as ``hold_below``
        says, with the half below as ``open_tab`` shows it (FILTERING below a panel put above it)."""
        self._keep_before_holding(key)
        if self.apart:
            self._rest[0] = key
            self._unfolded[0] = True
            if key in self._sections._explorers and FILTERING in self._in_stacks()[1]:
                self._rest[1] = FILTERING  # it opens with FILTERING, when the dock has it: they come back together
                self._unfolded[1] = True
        else:
            tab = next((entry for entry in self.listed() if entry.key == self._last and entry.top == key), None)
            tab = tab or next((entry for entry in self.listed() if entry.top == key), None)
            if tab is not None:
                self._last, self._rest = tab.key, [tab.top, tab.bottom]
        self.refresh()  # the row names what the panels come back to, and the controllers are told, as for a panel below

    def _keep_before_holding(self, key: str) -> None:
        """What the panels came back to before the first panel that waits, and the one that waits last: should that
        one go before AGENT leaves, the panels come back as they were (``_restore_held``)."""
        before = self._held[0] if self._held is not None else (self._last, list(self._rest), list(self._unfolded))
        self._held = (before, key)

    def _restore_held(self, top: Optional[str]) -> None:
        """Once AGENT has left, nothing waits. While it has the dock and the panel that waited is gone (removed, moved
        out of the dock), the panels come back as they were before it, not as that panel left them."""
        if self._held is None:
            return
        if top != AGENT:
            self._held = None
            return
        (last, rest, unfolded), key = self._held
        in_stacks = self._in_stacks()
        if key not in in_stacks[0] + in_stacks[1]:
            self._last, self._rest, self._unfolded = last, rest, unfolded
            self._held = None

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
        """A tab was dropped out of the dock: both its panels go, side by side with nothing left behind. Not one of the
        duo being edited (``_waits``)."""
        tab = self._tab(key)
        if self._waits(key, *((tab.top, tab.bottom) if tab is not None else ())):
            return
        self._sections._on_dropped_out(key, place)
        other = tab.bottom if tab is not None and key == tab.top else ""
        if other and key in self._sections.detached and self._sections.on_tab_out is not None:
            self._sections.on_tab_out(key, other)

    def _on_moved(self, move: list) -> None:
        """A tab was dragged among the others: the rails take that order, the project keeps it. Not one of the duo
        being edited (``_waits``)."""
        key, index = move
        tab = self._tab(key)
        if self._waits(key, *((tab.top, tab.bottom) if tab is not None else ())):
            return
        listed = self.listed()
        if self.apart:  # the place is one among the tabs of its half
            listed = next((half for half in self.halves() if any(tab.key == key for tab in half)), listed)
        order = rules.moved(listed, key, index)
        if not order:
            return
        sections = self._sections
        for rail in (sections.top_rail, sections.bottom_rail):
            own = [name for name in rail.sections() if not sections._is_custom(name)]
            custom = [name for name in rail.sections() if sections._is_custom(name)]
            rail.set_sections(own + sorted(custom, key=lambda name: order.index(name) if name in order else len(order)))
        sections._save_orders()
        sections.refresh_rails()

    def _takes(self, key: str, stack: str) -> bool:
        """A section in its own panel comes back by any row; chosen separately, a panel of widgets also goes from one
        half to the other."""
        if key in self._sections.detached:
            return True
        return self.apart and bool(self._sections._takes_section(key, stack))

    def _on_dropped_in(self, key: str, index: int, stack: str = "top") -> None:
        """The chip of a section apart was dropped on the row: it comes back. Not one of the duo being edited
        (``_waits``)."""
        if self._waits(key):
            return
        if self.apart:
            self._sections._on_dropped_in(key, index, stack)
            if key in self._in_stacks()[0 if stack == "top" else 1]:  # a section of FilterMate keeps its own half
                (self.row if stack == "top" else self.lower_row).move(key, index)
        elif self._sections.on_dropped is not None:
            self._sections.on_dropped(key, index)
