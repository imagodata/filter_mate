# -*- coding: utf-8 -*-
"""« + »: the duos read in the links of the project, and the panels they make (``core/modules/ready_duos.py``).

Nothing is created, nor any link added to the project, before Add; the panels come in one save, and the first duo opens.
Then « 6 panels added · Undo » over it (C5 of the audit of 21/12/2026): Undo takes back the panels, the links and the
options of FILTERING Add wrote, as long as nothing else changed them since (``ReadyDuos.undo``).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QObject, QTimer

from ...core.modules import model, ready_duos
from ...core.modules.duos import AGENT, FILTERING
from ...core.modules.kept_filtering import KEPT
from ..widgets.undo_line import Later, not_undone, offer_undo

logger = logging.getLogger("FilterMate.Modules")


def _tr(text: str) -> str:
    return QCoreApplication.translate("ReadyDuos", text)


def _link_line(link: Any, project: Any) -> str:
    """« Stops.district → Districts.name »."""
    child, parent = (layer.name() if layer is not None else "" for layer in (
        project.mapLayer(link.child), project.mapLayer(link.parent)))
    return f"{child}.{link.child_field} → {parent}.{link.parent_field}"


@dataclass
class Made:
    """What one Add made, for its Undo: ``uppers`` the first panel of each duo (what ``create`` returns); ``new`` the
    panels made, as saved; ``links`` the relations written, ``(link, its id)``; ``filtering`` for each layer FILTERING
    was set for, ``(its options before, after, what it had taken under another panel and Add made its own)``."""

    uppers: List[str]
    new: List[Dict[str, Any]] = field(default_factory=list)
    links: List[Tuple[Any, str]] = field(default_factory=list)
    filtering: Dict[str, Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]] = field(default_factory=dict)


# What only shows a panel made (a group folded, a list sorted, the height of a row) and what « Filter directly » of the
# dock says for every panel (``store.with_direct``): no change of the panel for its Undo (review of 22/12/2026)
_LOOKS = ("collapsed", "sort", "descending", "lines", "quantity", "at", "height", "other_view", "show_title")
_DOCK_SAYS = ("auto",)
# What an offer sets of FILTERING (``adapter.native_settings``): its layers to filter, its relation, its distance, and
# the box of each; the only options its Undo writes back
_SET = frozenset(name for pair in KEPT for name in pair)


def _held(module: Any) -> Any:
    """What a panel holds, without what only shows it (``_LOOKS``) nor what the dock says for every panel."""
    if not isinstance(module, dict):
        return module
    rows = [{key: value for key, value in row.items() if key not in _LOOKS} if isinstance(row, dict) else row
            for row in module.get("rows") or ()]
    return dict({key: value for key, value in module.items() if key not in _DOCK_SAYS + ("rows",)}, rows=rows)


def _option_group(key: str) -> Tuple[str, ...]:
    """An option of FILTERING with its box (``has_…``): the two go back together, or neither."""
    for option, box in KEPT:
        if key in (option, box):
            return option, box
    return (key,)


def _filtering_of(dock: Any, layer_id: str) -> Dict[str, Any]:
    """A copy of the options of FILTERING the dock keeps for the layer; empty when it keeps none."""
    found = ((getattr(dock, "PROJECT_LAYERS", None) or {}).get(layer_id) or {}).get("filtering")
    return copy.deepcopy(found) if isinstance(found, dict) else {}


def words(message: str) -> str:
    """A message of ``core/modules/ready_duos.py`` in the words of the user; itself when it is not one."""
    return {
        ready_duos.CHOOSE: _tr("Choose"),
        ready_duos.FIGURES: _tr("In figures"),
        ready_duos.COMPARED: _tr("Against the whole"),
        ready_duos.CARD: _tr("Card"),
        ready_duos.LIST: _tr("Results"),
        ready_duos.COUNT: _tr("{} (count)"),
        ready_duos.MEAN: _tr("{} (average)"),
        ready_duos.PER: _tr("{} per {}"),
        ready_duos.WHY_KEYS: _tr("Keys {}"),
        ready_duos.WHY_KEY: _tr("Key {}"),
        ready_duos.WHY_NEAR: _tr("No key: by the distance"),
        ready_duos.WHY_GUESSED: _tr("Guessed link: {}"),
        ready_duos.WHY_GUESSES: _tr("Guessed links: {}"),
        ready_duos.WHY_STATED["form"]: _tr("Linked by a form: {}"),
        ready_duos.WHY_STATED["join"]: _tr("Linked by a join: {}"),
        ready_duos.WHY_ALONE: _tr("No link with another layer"),
        ready_duos.WHY_AROUND: _tr("Tick the layers to filter"),
        ready_duos.NAME_MANY: _tr("{}, in {} duos"),
        ready_duos.NAME_NEAR: _tr("{} around what is kept in {}"),
        ready_duos.NAME_AROUND: _tr("{} and the layers around"),
        ready_duos.CARDS: _tr("{}: cards"),
        ready_duos.NEARBY: _tr("{} nearby"),
        ready_duos.WITHIN: _tr("Within {} m"),
        "choice": _tr("choice"),
        "figures": _tr("figures"),
        "comparison": _tr("comparison"),
        "card": _tr("card"),
        "results": _tr("results"),
        "distance": _tr("distance"),
    }.get(message, message)


def forms(above: bool = True, dashboard: Optional[bool] = None) -> List[Tuple[str, str]]:
    """What the panels of an offer are made as, in the words of the user (``ready_duos.FORMS``): above FILTERING
    first, which the page checks for an offer FILTERING can stand for, then the duo. ``above`` False: without that
    form, where nothing sets FILTERING for it (the card of the agent, ui/controllers/agent_panels.py).

    ``dashboard``: with « Dashboard » last, the panels put on the page of the panels window; as ``above`` when not
    said (the page of « + », which greys the form with its reason). The card of the agent says it: it offers the
    form where the window can take the panels (asked on 26/12/2026, « et dashboard aussi »), and not otherwise:
    a card has no greyed choice to explain."""
    made = [(ready_duos.DUO, _tr("Duo: opens and filters together")),
            (ready_duos.APART, _tr("Top and bottom: each chosen on its own")),
            (ready_duos.SINGLE, _tr("Single panel"))]
    if above:  # the page of « + » only: it sets FILTERING for the panel
        made = [(ready_duos.ABOVE, _tr("Above FILTERING: it filters the layers around"))] + made
    if above if dashboard is None else dashboard:
        made = made + [(ready_duos.DASHBOARD, _tr("Dashboard: on the page of the panels window"))]
    return made


def show_made(panels: Any, made: Sequence[Dict[str, Any]], uppers: Sequence[str], form: str = ready_duos.DUO,
              by_user: bool = False) -> None:
    """Open what was just made (``adapter.panels``): the first pair by its upper panel, which brings the lower one;
    made apart, each of the two in its half, the chain of the dock open; or the one panel. ``by_user``: made by the page
    of « + », they take the dock from AGENT; made from a card of the agent, they wait there (21/12/2026)."""
    sections, view = panels._dock._fm_sections, getattr(panels, "_view", None)
    keys = [model.section_key(uppers[0])]
    if form == ready_duos.APART:
        if view is not None and view.on:
            view.set_apart(True)  # each half has its own tabs: what was asked for
        lower = next((module["id"] for module in made if module["place"] == "bottom"), "")
        keys = [model.section_key(lower)] * bool(lower) + keys
    elif form in (ready_duos.DUO, ready_duos.ABOVE) and view is not None and view.on and view.unchained:
        view.set_apart(False)  # left open by panels made apart, the chain would open the upper panel without its duo
    for key in keys:
        if sections.open_section(key, by_user=by_user):  # False: it waits, AGENT keeps the dock
            panels.section_opened(key)


def to_dashboard(panels: Any, new: Sequence[Dict[str, Any]]) -> List[str]:
    """The panels ``new`` on the page of the panels window, as « Placement ▸ Dashboard » does for a panel that exists
    (``SectionPanels.to_window``), and the window shown on its Dashboard tab with the first of them open and in view:
    not in edit mode, as the menu leaves it. A panel the window cannot take stays in the dock.

    Returns:
        The ids of the panels that stayed in the dock.
    """
    sections = getattr(panels._dock, "_fm_panels", None)
    left = [module["id"] for module in new]
    moved: List[str] = []
    if sections is not None:
        for module in new:
            try:
                if sections.to_window(model.section_key(module["id"])):
                    moved.append(module["id"])
            except Exception:  # noqa: BLE001 - the panels are made and saved: one that does not move is no failure of Add
                logger.exception("Ready duos: the panel %s did not go to the panels window", module["id"])
    if moved:
        try:  # the window on the Dashboard tab, the first panel of the ones just made open in it
            sections.raise_panel(model.section_key(moved[0]), by_user=True)
        except Exception:  # noqa: BLE001
            logger.exception("Ready duos: the panels window could not be brought forward")
    return [module_id for module_id in left if module_id not in moved]


def told_stayed(panels: Any, stayed: Sequence[str]) -> None:
    """The panels ``stayed`` say, where a panel says what went wrong, that the window did not take them."""
    for module_id in stayed:
        tab = panels.tab(module_id)
        if tab is not None:
            tab.set_status(_tr("This panel could not be put on the dashboard: it stays in the dock."), error=True)


def placed(panels: Any, made: Sequence[Dict[str, Any]], uppers: Sequence[str], form: str
           ) -> Tuple[List[str], List[str]]:
    """Where the panels a card of the agent just made go (ui/controllers/agent_panels.py, 26/12/2026): made as
    « Dashboard », on the page of the panels window (``to_dashboard``), those it does not take saying so; in any
    other form, all in the dock.

    Returns:
        (the ids of the panels that are in the dock, those among ``uppers`` to open there).
    """
    stayed = [module["id"] for module in made]
    if form == ready_duos.DASHBOARD:
        stayed = to_dashboard(panels, made)
        try:  # the panels are made and placed: one that cannot say why it stayed is no failure of Create
            told_stayed(panels, stayed)
        except Exception:  # noqa: BLE001
            logger.exception("Ready duos: a panel left in the dock could not say so")
    return stayed, [upper for upper in uppers if upper in stayed]


class ReadyDuos(QObject):
    """The page of « + » over the panels of the dock, for one ``ModulesController``."""

    def __init__(self, panels: Any) -> None:
        super().__init__(panels)
        self._panels = panels
        self.page: Any = None
        self._offers: List[ready_duos.Offer] = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._read)

    def _view(self) -> Any:
        view = getattr(self._panels, "_view", None)
        return view if view is not None and view.on else None

    def showing(self) -> bool:
        return self.page is not None and not self.page.isHidden()

    def toggle(self) -> bool:
        """« + » pressed: the page, or the panels back. False when the dock has no row of tabs to put it under."""
        view = self._view()
        if view is None:
            return False
        if self.showing():
            self.close()
            return True
        if self.page is None:
            from ..widgets.ready_duos_page import ReadyDuosPage
            host = self._panels._dock.widget()
            self.page = ReadyDuosPage(host, view.row)
            self.page.set_forms(forms())
            self.page.added.connect(self._add)
            # The number of panels on Add, read in the duos alone (no layer is read again)
            self.page.counter = lambda rank, confirmed, form: ready_duos.panel_count(
                self._offers[rank].made(confirmed), form) if 0 <= rank < len(self._offers) else 0
            self.page.to_agent.connect(self._to_agent)
            self.page.closed.connect(lambda: self._told(False))
            for row in (view.row, view.lower_row):
                row.chosen.connect(lambda _key: self.close())  # a tab, or AGENT: the panels are back
            view.row.left_creating = self.close  # a section opened by the agent, or the chain undone
        self._panels._flush_tabs()
        self.page.open_page(agent=AGENT in self._panels._dock._fm_sections._pages)
        self._told(True)
        self._timer.start()
        return True

    def _told(self, shown: bool) -> None:
        """« + » is pressed while its page is there, and the tab under it is not."""
        view = getattr(self._panels, "_view", None)
        if view is not None:
            view.row.set_creating(shown)

    def close(self) -> None:
        self._timer.stop()
        if self.page is not None:
            self.page.close_page()

    def _read(self) -> None:
        if not self.showing():
            return
        from ...adapters.modules import ready_duos as adapter
        project, layer = self._panels._project or QgsProject.instance(), getattr(self._panels._dock, "current_layer", None)
        try:
            current = layer.id() if layer is not None else ""
            self._offers = adapter.offers(project, current, modules=self._panels.modules())
        except Exception:  # the page still says there is nothing to offer, and asks the agent
            logger.warning("The duos of the project were not read", exc_info=True)
            self._offers = []

        # « Dashboard » greyed, with its reason, where « Placement ▸ Dashboard » of a panel would be refused
        self.page.set_unavailable({ready_duos.DASHBOARD: self._dashboard_refusal()})

        def told(duos: Sequence[ready_duos.Duo]) -> List[Tuple[str, str, str]]:
            return [(duo.named(words), *duo.said(words)) for duo in duos]

        # A link to confirm: the card says what « Add » makes without it, then with it once its box is ticked.
        self.page.set_offers([(offer.named(words), offer.reason(words), told(offer.duos),
                               self._link_text(offer, project), told(offer.plain), self._native_text(offer, project))
                              for offer in self._offers])

    def _dashboard_refusal(self) -> str:
        """Why the panels made now cannot go to the panels window, "" when they can: what « Placement ▸ Dashboard »
        refuses to a panel (greyed when the project cannot be written, a filter runs, or the window cannot take it).
        A new panel is in no duo, in no panel of QGIS nor in the window yet, and is not the last one of the dock, so no
        other refusal of ``roles.placements`` applies to it."""
        from ...adapters.modules import store
        if not store.writable():
            return _tr("This project uses a newer custom panel format.")
        if self._panels.working():
            return _tr("Wait for filtering to finish.")
        sections = getattr(self._panels._dock, "_fm_panels", None)
        if sections is None or not sections.can_open_window():
            return _tr("The panels window cannot open here.")
        return ""

    @staticmethod
    def _native_text(offer: ready_duos.Offer, project: Any) -> str:
        """« FILTERING filters the layers you tick »: what FILTERING does under the upper panel of the offer made above
        it, with no distance nor count of layers, as its card (asked on 20/12/2026; the lower panel of the offer is
        named after the distance, « Within 150 m »). « FILTERING filters Roads, Buildings within 150 m » for a duo
        that names its layers; "" for an offer it cannot stand for (a key followed), which is not made so."""
        natives = [ready_duos.native_filter(duo) for duo in offer.duos]
        if not natives or any(native is None for native in natives) or offer.links:
            return ""
        lines, told = [], set()
        for native in natives:
            if native["layer"] in told:
                continue  # FILTERING keeps one setting for a layer: the one of its first duo (``native_settings``)
            told.add(native["layer"])
            names = [project.mapLayer(layer_id).name() for layer_id in native["targets"]
                     if project.mapLayer(layer_id) is not None]
            metres = int(round(native["metres"]))
            # None named: the offer ticks no layer for the user (decided on 20/12/2026, « Celles que je coche »)
            lines.append(_tr("FILTERING filters {layers} within {metres} m").format(
                layers=", ".join(names), metres=metres) if names
                else _tr("FILTERING filters the layers you tick"))
        return "\n".join(dict.fromkeys(lines))

    @staticmethod
    def _link_text(offer: ready_duos.Offer, project: Any) -> str:
        """The links to confirm, one a line (``_link_line``)."""
        return "\n".join(_link_line(link, project) for link in offer.links)

    def _add(self, rank: int, confirmed: bool) -> None:
        if not 0 <= rank < len(self._offers):
            return
        offer = self._offers[rank]
        try:
            made = self.made(offer.made(confirmed), offer.links if confirmed else (),
                             self.page.form() or ready_duos.DUO)
        except (model.ModuleError, ValueError, RuntimeError) as error:
            self.page.say(_tr("These panels could not be added: {}").format(error))
            return
        except Exception as error:  # a slot of Qt: nothing goes up to the error box of QGIS
            logger.warning("Ready duos: not added", exc_info=True)
            self.page.say(_tr("These panels could not be added: {}").format(error))
            return
        self.close()
        # What was made, said over the first panel with Undo: the true number, a duo its layers could not make left out
        count = len(made.new)
        tab = self._panels.tab(made.uppers[0]) if made.uppers and count else None
        if tab is None:
            return
        try:
            offer_undo(tab, _tr("Panel added") if count == 1 else _tr("{} panels added").format(count),
                       lambda: self.undo(made))
        except Exception:  # noqa: BLE001 - the panels are made: a line not shown is no failure of Add
            logger.warning("Ready duos: the line Undo was not shown", exc_info=True)

    def _ready_filtering(self, layers: Sequence[Dict[str, Any]], project: Any,
                         kept: Any = None) -> List[str]:
        """FILTERING made ready under the panels just made above it: its layers to filter, the relation and the
        distance, kept for the layer chosen in each panel. Each layer by itself: one that cannot be set leaves the
        others set, and the panels as made (FILTERING is then set by hand, as under any panel).

        Args:
            kept: Filled, when given, with what Undo needs for each layer (``Made.filtering``).

        Returns:
            The layers that were not set.
        """
        from ...adapters.public_api.panel_options import set_layer_options
        failed = []
        follower = getattr(self._panels, "_follower", None)
        carried = getattr(follower, "carried", None)
        dock = self._panels._dock
        for layer in layers:
            layer_id = layer.get("layer")
            before = _filtering_of(dock, layer_id) if kept is not None else {}
            took = carried(layer_id) if kept is not None and callable(carried) else {}
            try:
                set_layer_options(self._panels._dock, [layer], project)
                if follower is not None:
                    # What the offer says is the layer's own: not what FILTERING kept under another panel
                    follower.set_otherwise(layer.get("layer"), [
                        name[4:] if name.startswith("has_") else name for name in layer.get("filtering") or ()])
            except Exception:  # noqa: BLE001 - the panels are made and saved
                logger.warning("Ready duos: FILTERING was not set for %s", layer.get("layer"), exc_info=True)
                failed.append(layer.get("layer"))
            if kept is not None:
                after, left = _filtering_of(dock, layer_id), carried(layer_id) if callable(carried) else {}
                made_own = {key: value for key, value in took.items() if key not in left}
                if after != before or made_own:
                    kept[layer_id] = (before, after, made_own)
        return failed

    def create(self, duos: Sequence[ready_duos.Duo], found: Sequence[Any] = (),
               form: str = ready_duos.DUO) -> List[str]:
        """The panels of ``duos`` in one save, the first ones open (``made``).

        Returns:
            The id of the first panel of each: the upper one, or the only one.

        Raises:
            model.ModuleError: The project cannot take them, or a filter runs.
        """
        return self.made(duos, found, form).uppers

    def made(self, duos: Sequence[ready_duos.Duo], found: Sequence[Any] = (),
             form: str = ready_duos.DUO) -> Made:
        """The panels of ``duos`` in one save, the first ones open; ``found``: the links to add to the project first;
        ``form``: a duo, the two panels apart, one panel, or the upper panel above FILTERING, which is then set to
        filter what the lower one would have (``ready_duos.FORMS``).

        Returns:
            What was made, for its Undo (``Made``).

        Raises:
            model.ModuleError: The project cannot take them, a filter runs, or the values of the two layers of a link,
                read again, no longer tell it: its offer may be older than an edit.
        """
        from ...adapters.modules import ready_duos as adapter, store
        panels = self._panels
        project = panels._project or QgsProject.instance()
        if not store.writable(project):
            raise model.ModuleError(_tr("This project uses a newer custom panel format."))
        if panels._feedback is not None:
            raise model.ModuleError(_tr("Wait for filtering to finish."))
        if panels._closed or panels._loading:  # ``save`` would do nothing, and say nothing
            raise model.ModuleError(_tr("The panels are being rearranged."))
        layout = getattr(panels._dock, "_fm_layout_editor", None)
        if layout is not None and layout.editing and not layout.finish(say=True):
            raise model.ModuleError(_tr("The panels are being rearranged."))
        for link in found:
            if not adapter.still_holds(link, project):  # as the map of the relations, and in its words
                raise model.ModuleError(f"{_link_line(link, project)}: " + QCoreApplication.translate(
                    "SectionPanels", "The values of its two layers no longer tell it."))
        panels._flush_tabs()
        made = adapter.add_links(found, project)
        before = {module["id"] for module in panels.modules()}
        try:
            modules, uppers = adapter.panels(panels.modules(), duos, words, project, form)
            panels.save(modules)
        except Exception:
            adapter.drop_links(made, project)  # a link is written with its panels, or not at all
            raise
        new = [module for module in modules if module["id"] not in before]
        above = [module for module in new if module.get("duo") == FILTERING]
        unset: List[str] = []
        kept: Dict[str, Any] = {}
        if above:
            try:  # the panels are made and saved: FILTERING that cannot be set is no failure of Add
                unset = self._ready_filtering(adapter.native_settings(duos, new, project), project, kept)
            except Exception:  # noqa: BLE001
                logger.exception("Ready duos: what FILTERING is set to could not be read")
                unset = [row["layer_id"] for module in above for row in model.widget_rows(module["rows"])
                         if row.get("layer_id")]
        stayed: List[str] = []
        shown = list(uppers)
        if form == ready_duos.DASHBOARD:  # on the page of the panels window, which opens on it instead of the dock
            stayed = shown = to_dashboard(panels, new)  # those it did not take open in the dock
        try:  # the panels are made and saved: one that does not open is no failure of Add
            if shown:
                show_made(panels, new, shown, form, by_user=True)
        except Exception:  # noqa: BLE001
            logger.exception("Ready duos: the panel %s could not be opened", shown[0])
        told_stayed(panels, stayed)
        if above and uppers[0] == above[0]["id"]:
            try:  # FILTERING takes its short form under the panel at once, and shows what was just set for its layer
                panels.open_pair(uppers[0], FILTERING, by_user=True)
            except Exception:  # noqa: BLE001
                logger.exception("Ready duos: FILTERING did not open under the panel %s", uppers[0])
        for module in above:  # the page said what FILTERING would filter: said where the panel says what went wrong
            tab = panels.tab(module["id"])
            if tab is not None and any(row.get("layer_id") in unset for row in model.widget_rows(module["rows"])):
                tab.set_status(_tr("FILTERING could not be set for this panel: choose its layers to filter."),
                               error=True)
        # The panels as they are once open, what Undo compares them with: a panel changed since is the user's
        now = {module["id"]: module for module in panels.modules()}
        written = {f"filtermate_{link.parent}_{link.child}_{link.child_field}": link for link in found}
        return Made(uppers=list(uppers), new=[copy.deepcopy(now.get(module["id"], module)) for module in new],
                    links=[(written[name], name) for name in made if name in written], filtering=kept)

    def undo(self, made: Made) -> str:
        """« Undo » of the line Add left: the panels it made go, then the relations it wrote, then the options of
        FILTERING it set, each only as Add left it. "" when done; a ``Later`` while a filter runs or the panels are
        rearranged; why not otherwise: a panel changed since (a widget, its title, a choice made in it) is the user's,
        and nothing is taken back."""
        panels = self._panels
        if panels.working():
            return Later(_tr("Wait for filtering to finish."))
        editor = getattr(panels._dock, "_fm_layout_editor", None)
        if panels._closed or panels._loading or (editor is not None and editor.editing):
            return Later(_tr("The panels are being rearranged."))
        panels._flush_tabs()  # a choice not written yet is a change too
        current = panels.modules()
        now = {module["id"]: module for module in current}
        if any(_held(now.get(module["id"])) != _held(module) for module in made.new):
            return _tr("Nothing to undo: the panels changed since.")
        left = current
        for module in made.new:
            left = model.without_module(left, module["id"])
        try:
            saved = panels.save(left)
        except model.ModuleError as error:
            return str(error)
        if saved is None:  # the project loads or closes: nothing was written
            return not_undone()
        from ...adapters.modules import ready_duos as adapter
        project = panels._project or QgsProject.instance()
        for link, name in made.links:
            try:
                if adapter.still_added(link, [name], project):  # one the user changed since is theirs
                    adapter.drop_links([name], project)
            except Exception:  # noqa: BLE001 - the panels are gone: a relation left is no failed Undo
                logger.warning("Ready duos: the relation %s was not taken back", name, exc_info=True)
        for layer_id, (before, after, made_own) in made.filtering.items():
            try:
                self._put_back(layer_id, before, after, made_own, project)
            except Exception:  # noqa: BLE001 - the panels are gone: FILTERING is set by hand, as under any panel
                logger.warning("Ready duos: FILTERING was not put back for %s", layer_id, exc_info=True)
        return ""

    def _put_back(self, layer_id: str, before: Dict[str, Any], after: Dict[str, Any], made_own: Dict[str, Any],
                  project: Any) -> None:
        """The options of FILTERING Add changed for the layer, as they were before it: each with its box, and only
        where both are still as Add left them (one the user changed since is theirs). What the layer had taken under
        another panel, and Add made its own, is taken again on the same terms."""
        from ...adapters.public_api.panel_options import set_layer_options
        dock = self._panels._dock
        now = _filtering_of(dock, layer_id)
        # Only what an offer sets: another option the dock put in order meanwhile (``_show``) is not Add's
        changed = {key for key in _SET if before.get(key) != after.get(key)}

        def as_left(key: str) -> bool:
            return all(now.get(name) == after.get(name) for name in _option_group(key))
        back = {key for key in changed if as_left(key)}
        values = {key: copy.deepcopy(before[key]) for key in back if before.get(key) is not None}
        for option, box in KEPT:  # an option written back without its box would tick it (``set_layer_options``)
            if option in values and box not in values and now.get(box) is not None:
                values[box] = now[box]
        gone = sorted(key for key in back if before.get(key) is None)
        options = ((getattr(dock, "PROJECT_LAYERS", None) or {}).get(layer_id) or {}).get("filtering")
        if gone and isinstance(options, dict):  # not there before Add: taken out again, before the layer is shown
            for key in gone:
                options.pop(key, None)
            layer = project.mapLayer(layer_id) if project is not None else None
            if layer is not None:  # out of its saved variables too: kept, they would come back with the project
                dock.resettingLayerVariable.emit(layer, [("filtering", key) for key in gone])
        if values:
            try:
                set_layer_options(dock, [dict(layer=layer_id, filtering=values)], project)
            except Exception:  # noqa: BLE001 - one option refused (a layer to filter gone): the others by themselves
                logger.info("Ready duos: FILTERING put back option by option for %s", layer_id, exc_info=True)
                for group in dict.fromkeys(_option_group(key) for key in values):
                    part = {key: values[key] for key in group if key in values}
                    try:
                        set_layer_options(dock, [dict(layer=layer_id, filtering=part)], project)
                    except Exception:  # noqa: BLE001 - this one stays as Add set it
                        logger.info("Ready duos: FILTERING kept %s for %s", list(part), layer_id, exc_info=True)
        follower = getattr(self._panels, "_follower", None)
        took = {key: value for key, value in made_own.items() if as_left(key)}
        if took and follower is not None:
            follower.carry(layer_id, took)

    def _to_agent(self) -> None:
        """AGENT opens with the request written, not sent: a request costs the user something."""
        self.close()
        dock = self._panels._dock
        dock._fm_sections.open_top(AGENT, by_user=True)
        field = getattr(getattr(getattr(dock, "_agent_chat", None), "panel", None), "input", None)
        if field is not None and not field.text().strip():
            field.setText(_tr("Offer me duos of panels for this project: "))
            field.setFocus()

    def shutdown(self) -> None:
        self._timer.stop()
        view = getattr(self._panels, "_view", None)
        if view is not None:
            view.row.left_creating = None
        if self.page is not None:
            self._told(False)
            self.page.hide()
            self.page.deleteLater()
            self.page = None
