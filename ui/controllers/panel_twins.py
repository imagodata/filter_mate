# -*- coding: utf-8 -*-
"""Two custom panels of one title in one stack: FilterMate offers to merge them (core/modules/twins.py).

Asked on 18/12/2026, after a project where duos made again (« + », the agent, by hand) left two upper panels
« Aménités » side by side:

* The two panels say it at their top, where their widgets are looked at (``TwinNote``): « Two “Aménités” panels at
  the top. Merge them? », with Keep both and Merge. The dock shows one of them at a time. Said once the panels are
  made, the project read, a panel renamed; not while the layout is edited, once its session is over.
* Keep both is kept in the project for the pair (adapters/modules/twins_store.py): not asked again while both are
  twins. The menu of a panel offers « Merge with “Aménités” » as long as it has a twin: that panel is the one kept.
* The filter a panel merged away left on its layers is taken off, as its deletion takes it off
  (ModulesController.delete): its widgets come with their choices, and Filter applies them in the panel kept.
* No history of the panels holds what changes them outside an editing session: the panel kept says what the merge
  did with « Undo » for a few seconds (ui/widgets/undo_line.py), which puts both panels back as they were, at their
  places, and what their layers held. The history of Undo of the panel merged away goes with it, as with its deletion
  (``runner.forget``): it comes back without one. In the panels window in zones, which lends the widgets of the
  panels and hides the panels themselves, the line stands over the zones, and the menu of a panel offers the merge
  (no note there).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QObject, QTimer

from ...adapters.modules import store, twins_store
from ...core.modules import model, twins
from ...core.modules.apply_plan import settings
from ...core.modules.duos import FILTERING
from ..layout.section_registry import REGISTRY
from ..widgets.row_controls import APPLY_DELAY_MS
from ..widgets.twin_note import TwinNote
from ..widgets.undo_line import Later, not_undone, offer_undo

logger = logging.getLogger("FilterMate.Modules")


def _tr(text: str) -> str:
    return QCoreApplication.translate("PanelTwins", text)


def _said(text: str) -> str:
    """A text the panels say already (context « Modules »)."""
    return QCoreApplication.translate("Modules", text)


def _alive(widget: Any) -> bool:
    if widget is None:
        return False
    try:
        widget.objectName()
        return True
    except RuntimeError:
        return False


def _named(name: str, held: Dict[str, Any]) -> str:
    """A panel by its title; FILTERING by the title of its section."""
    if name == FILTERING:
        section = REGISTRY.get(FILTERING)
        return section.title if section is not None else FILTERING
    return held[name]["title"]


class _Refused(Exception):
    """What was asked cannot be done now; the reason, in the words of the user, is its text."""


class PanelTwins(QObject):
    """The notes of the twins of one ``ModulesController``, the entries of their menus, and their merge."""

    def __init__(self, panels: Any) -> None:
        super().__init__(panels)
        self._panels = panels
        self._notes: Dict[str, TwinNote] = {}  # panel id -> the note at its top
        self._offers: Dict[str, twins.Proposal] = {}  # panel id -> what its note offers
        # (the panels, the pairs, why Merge was refused, why nothing could be merged then): said until one changes
        self._refused: Optional[Tuple[Any, Any, str, str]] = None
        self._editor: Any = None
        self._seen = None  # the project of the panels read last (``ModulesController._generation``)
        self._closed = False
        self._passes: Dict[str, Any] = {}  # panel kept -> the last merge whose pass waits for its line
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._refresh)

    # --- what the panels say ------------------------------------------------------------------------------------

    def changed(self) -> None:
        """The panels changed (``ModulesController._sync``): their notes are said again, once Qt is idle."""
        if not self._closed:
            self._timer.start()

    def _watch_editor(self) -> None:
        """A session that begins or ends: the notes go while the layout is edited, and come back."""
        editor = getattr(self._panels._dock, "_fm_layout_editor", None)
        if editor is not self._editor and editor is not None and hasattr(editor, "session_changed"):
            editor.session_changed.connect(self.changed)
            self._editor = editor

    def _editing(self) -> bool:
        editor = getattr(self._panels._dock, "_fm_layout_editor", None)
        return editor is not None and editor.editing is True

    def _apart(self, modules=None) -> frozenset:
        """The pairs kept apart in this project; with ``modules``, those still twins alone, the others forgotten in the
        project (a panel deleted or renamed since: one made later under its id is asked about)."""
        project = self._panels._project
        apart = twins_store.read_apart(project)
        if modules is not None and apart:
            still = twins.still_apart(modules, apart)
            if still != apart:
                twins_store.write_apart(still, project)
            return still
        return apart

    def _refresh(self) -> None:
        panels = self._panels
        if self._closed or panels._closed or panels._loading:
            return
        try:
            self._watch_editor()
            modules = panels.modules()
            writable = store.writable()
            # Not on the first look at a project: it is not marked changed for what it kept; nor in a session, whose
            # Discard may put a panel back: once it is over
            first = self._seen != panels._generation
            self._seen = panels._generation
            editing = self._editing()
            apart = self._apart(None if first or not writable or editing else modules)
            offers = twins.proposals(modules, apart) if writable and not editing else []
            refused = self._refused
            if refused is not None and (refused[0] != modules or refused[3] != self._refusal()):
                refused = None  # the panels or the state changed since: the note asks again
            self._refused = refused
            wanted, self._offers = {}, {}
            for offer in offers:
                error = refused is not None and refused[1] == offer.pairs()
                text = refused[2] if error else self.offer_words(offer, modules)
                for name in offer.merges[0]:
                    wanted[name] = (text, error)
                    self._offers[name] = offer
            self._show(wanted)
        except Exception:  # noqa: BLE001 - an offer: a project it cannot read is offered nothing
            logger.warning("The twin panels were not looked for", exc_info=True)

    def _show(self, wanted: Dict[str, Tuple[str, bool]]) -> None:
        panels = self._panels
        for module_id in [name for name in self._notes if name not in wanted]:
            self._drop(module_id)
        for module_id, (text, error) in wanted.items():
            tab = panels.tab(module_id)
            if tab is None:
                continue
            note = self._notes.get(module_id)
            changed = not _alive(note) or note.parentWidget() is not tab
            if changed:
                note = TwinNote(tab)
                note.asked.connect(lambda name, key=module_id: self._asked(key, name))
                tab.layout().insertWidget(0, note)  # above its widgets, where the panel is looked at first
                self._notes[module_id] = note
            changed = changed or note.text.text() != text
            note.say(text, ("keep", "merge"), error)
            note.show()
            if changed:
                self._tell(tab)

    def _drop(self, module_id: str) -> None:
        note = self._notes.pop(module_id, None)
        if not _alive(note):
            return
        tab = note.parentWidget()
        note.hide()
        if tab is not None and tab.layout() is not None:
            tab.layout().removeWidget(note)
        note.deleteLater()
        if tab is not None and not self._closed and tab is self._panels.tab(module_id):
            self._tell(tab)

    def _tell(self, tab: Any) -> None:
        """The panel needs another height: the splitter of the dock shares it again."""
        try:
            self._panels._need_changed(tab.host_id(), False)
        except RuntimeError:  # the dock goes
            pass

    def note(self, module_id: str) -> Optional[TwinNote]:
        """The note of the panel ``module_id``, None without one."""
        note = self._notes.get(module_id)
        return note if _alive(note) else None

    def offer_words(self, offer: twins.Proposal, modules) -> str:
        """« Two “Aménités” panels at the top. Merge them? », and the panel it would leave alone."""
        held = {module["id"]: module for module in modules}
        kept = held[offer.kept]
        if offer.whole:
            text = _tr("Two “{title}” duos. Merge them, top with top and bottom with bottom?")
        elif kept["place"] == "top":
            text = _tr("Two “{title}” panels at the top. Merge them?")
        else:
            text = _tr("Two “{title}” panels at the bottom. Merge them?")
        said = [text.format(title=kept["title"])]
        said += [_tr("“{panel}” would then open alone.").format(panel=held[name]["title"]) for name in offer.alone]
        return " ".join(said)

    def _asked(self, module_id: str, name: str) -> None:
        offer = self._offers.get(module_id)
        if offer is None:
            return
        try:  # a slot: said, never raised into the event loop
            if name == "keep":
                self.keep_both(offer)
                return
            refusal = self.merge(offer.kept, offer.gone)
        except Exception:  # noqa: BLE001
            logger.warning("Twin panels: %s was not merged into %s", offer.gone, offer.kept, exc_info=True)
            refusal = _tr("These panels changed meanwhile: nothing was merged.")
        if refusal:
            modules = self._panels.modules()
            try:  # the offer as the panels hold it now: the note it is said in
                pairs = twins.proposal(modules, offer.kept, offer.gone, self._apart()).pairs()
            except Exception:  # noqa: BLE001
                pairs = offer.pairs()
            self._refused = (modules, pairs, refusal, self._refusal())
            self._refresh()

    # --- Keep both, Merge ---------------------------------------------------------------------------------------

    def keep_both(self, offer: twins.Proposal) -> None:
        """The pairs of ``offer`` are kept apart in the project: not offered again."""
        if not store.writable():
            return
        twins_store.write_apart(self._apart() | offer.pairs(), self._panels._project)
        self._refused = None
        self._refresh()

    def _refusal(self, layers: Optional[Dict[str, Any]] = None) -> str:
        """Why no merge, nor its Undo, can be made now; "" when it can. A ``Later`` when it can in a moment.

        Args:
            layers: The layers an Undo puts back (``_take_filters``): one edited, or FilterMate busy, holds it back.
        """
        panels = self._panels
        if not store.writable():
            return _said("This project uses a newer custom panel format.")
        if panels._closed or panels._loading or panels.working():
            return Later(_said("Wait for filtering to finish."))
        if self._editing():
            return Later(_tr("Finish editing the layout (Done), then merge these panels."))
        if layers:
            from ...adapters.modules import runner
            refusal = runner.unfilter_refusal({"applied": dict.fromkeys(layers, {})}, panels._project)
            if refusal:
                return Later(panels._words(refusal))
        return ""

    def merge(self, kept: str, gone: str) -> str:
        """``gone`` merged into ``kept``, two panels of one title in one stack, their duos with them when their mates
        are twins too (``twins.proposal``). The filter of a panel gone is taken off its layers first; a panel kept that
        applies by itself applies it again, once Undo is no longer offered. The panel kept opens and says what was
        done, with Undo.

        Returns:
            "" when it is done; else why not, in the words of the user.
        """
        panels = self._panels
        refusal = self._refusal()
        if refusal:
            return refusal
        panels._flush_tabs()
        before, apart = panels.modules(), self._apart()
        try:
            offer = twins.proposal(before, kept, gone, apart)
            orders = {name: panels._shown_order(name) for _kept, name in offer.merges}
            after, report = twins.merged(before, offer, orders)
        except twins.TooMany as exc:
            text = (_tr("Not merged: “{title}” would hold {count} choices made on the map, {most} at most.")
                    if exc.on_map else _tr("Not merged: “{title}” would hold {count} widgets, {most} at most."))
            return text.format(title=exc.title, count=exc.count, most=model.MAX_ROWS)
        except twins.Explorer as exc:
            return _tr("Not merged: one of them opens with {filtering}, the other with “{mate}”.").format(
                filtering=_named(FILTERING, {}), mate=exc.mate)
        except model.ModuleError:
            return _tr("These panels changed meanwhile: nothing was merged.")
        try:
            layers, steps = self._take_filters(before, offer)
        except _Refused as exc:
            return str(exc)
        words = self.done_words(offer, report, before, bool(layers))
        try:
            panels.save(after)
        except (ValueError, RuntimeError) as exc:  # a ModuleError: the project could not be written
            said = self._put_back(layers)
            self._drop_steps(steps)
            return " ".join(text for text in (str(exc), said) if text)
        saved = panels.modules()
        self._refused = None
        self._open(offer.kept)
        apply, line = self._apply_again(offer), None  # asked first: this line takes the place of one of before
        try:
            line = self._offer_undo(offer, before, saved, layers, words, apart)
        finally:
            if line is None:
                apply()
            else:
                line.gone.connect(apply)
        self._refresh()
        return ""

    def done_words(self, offer: twins.Proposal, report: twins.Merged, before, unfiltered: bool) -> str:
        """What the panel kept says once merged."""
        held = {module["id"]: module for module in before}
        said = [_tr("Merged: {added} widget(s) added, {same} already here.").format(
            added=report.added, same=len(report.left_out)) if report.left_out else
            _tr("Merged: {added} widget(s) added.").format(added=report.added)]
        if report.lost:
            said.append(_tr("Not kept, the choice made for: {names}.").format(
                names=", ".join(dict.fromkeys(report.lost))))
        if unfiltered:
            said.append(_tr("The filter of the other panel was taken off the layers: Filter applies it here."))
        if report.explorer:
            said.append(_tr("“{panel}” now opens with {filtering}.").format(
                panel=held[report.explorer]["title"], filtering=_named(FILTERING, held)))
        said += [_tr("“{panel}” opens alone now.").format(panel=held[name]["title"]) for name in offer.alone]
        return " ".join(said)

    def _take_filters(self, modules, offer: twins.Proposal) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """The filters of the panels ``offer`` takes away off their layers, as a deletion takes them off.

        Returns:
            ``{layer id: (what it held before, what it holds now)}``, for Undo; and the history of each panel
            unfiltered as it was before (``_drop_steps``).

        Raises:
            _Refused: A layer cannot be unfiltered now (edited, FilterMate busy): nothing was taken off.
        """
        from ...adapters.modules import runner
        panels, gone = self._panels, {name for _kept, name in offer.merges}
        held = [module for module in modules if module["id"] in gone and module.get("applied")]
        if not held:
            return {}, {}
        project = panels._project
        for module in held:
            refusal = runner.unfilter_refusal(module, project)
            if refusal:
                raise _Refused(panels._words(refusal))
        for module in held:
            # The preview of EXPLORING goes first: taken with the layers, Undo would put it back as a filter
            panels.leave_preview(module["id"])
        taken, steps = {}, {module["id"]: runner.stacks(module["id"]) for module in held}
        for module in held:
            for layer_id in module["applied"]:
                layer = project.mapLayer(layer_id)
                if layer is not None and layer_id not in taken:
                    taken[layer_id] = runner.snapshot(layer)
        for module in held:
            # One merge: what the others held goes with them, whichever goes first
            result = runner.unfilter(module, released={other["id"]: other["applied"] for other in held
                                                       if other is not module})
            if result.error:
                self._put_back({key: (snapshot, None) for key, snapshot in taken.items()})
                self._drop_steps(steps)
                raise _Refused(panels._words(result.error, result.reason))
        return {key: (snapshot, runner.snapshot(project.mapLayer(key))) for key, snapshot in taken.items()
                if project.mapLayer(key) is not None}, steps

    def _put_back(self, layers: Dict[str, Any], side: int = 0) -> str:
        """The layers of ``layers`` as one side of the merge left them: 0 before it, 1 after it. One that cannot be is
        said, and those put back before it go back to the other side.

        Returns:
            "" when each holds it now; else why not, in the words of the user.
        """
        from ...adapters.modules import runner
        from ...adapters.qgis.coverage_layers.snapshots import restore_snapshot
        project, done = self._panels._project, []
        for key, pair in layers.items():
            layer = project.mapLayer(key)
            if layer is None:
                continue
            try:
                restore_snapshot(layer, pair[side])
                held = pair[side].same_state(runner.snapshot(layer))
            except Exception:  # noqa: BLE001 - a source that opens no more: said, never raised into a slot
                logger.warning("Twin panels: the layer %s was not put back", key, exc_info=True)
                held = False
            if not held:
                for other, left in done:
                    try:
                        restore_snapshot(other, left)
                    except Exception:  # noqa: BLE001
                        logger.warning("Twin panels: the layer %s was not taken back", other.id(), exc_info=True)
                return _tr("The filter of “{layer}” could not be put back.").format(layer=layer.name())
            if pair[1 - side] is not None:
                done.append((layer, pair[1 - side]))
        return ""

    @staticmethod
    def _drop_steps(steps: Dict[str, Any]) -> None:
        """The history of Undo of each panel of ``steps`` as it was (``runner.stacks``): a step of an Unfilter whose
        layers were put back would take back what they hold."""
        from ...adapters.modules import runner
        from ...core.services.cross_filter_service import get_cross_filter_service
        history = get_cross_filter_service().history
        for module_id, (undo, redo) in steps.items():
            if runner.stacks(module_id) == (undo, redo):
                continue
            key = model.history_key(module_id)
            history.clear_source(key)
            for operation in undo + tuple(reversed(redo)):
                history.push(operation)
            for _operation in redo:
                history.undo(key)  # back on the stack of Redo, as it was: nothing is replayed

    def _as_left(self, layers: Dict[str, Any]) -> bool:
        """Whether the layers hold what the merge left on them."""
        from ...adapters.modules import runner
        project = self._panels._project
        return all(project.mapLayer(key) is not None and left.same_state(runner.snapshot(project.mapLayer(key)))
                   for key, (_snapshot, left) in layers.items())

    def _apply_again(self, offer: twins.Proposal) -> Any:
        """What makes a panel kept that applies by itself apply what came with the merge, as after a split
        (``ModulesController.split``): the filter taken off the layers of the panel gone comes back.

        To call once the line that offers Undo is gone, not before: its pass stamps the panel and filters the layers,
        and Undo, which takes back nothing changed since the merge, then answered « Nothing to undo: these panels
        changed since » for the rest of its eight seconds (audit of 21/12/2026). Undone, there is nothing left to
        apply.

        The last merge of a panel asks for it: the line of a second one takes the place of the first, which goes,
        and the pass waits for the second. In the layout session of the panel no pass starts
        (``ModulesController._auto_apply``): it waits for its end, as those of a split."""
        panels, kept, generation = self._panels, {name for name, _gone in offer.merges}, self._panels._generation
        asked = object()
        for name in kept:
            self._passes[name] = asked

        def apply() -> None:
            try:
                mine = {name for name in kept if self._passes.get(name) is asked}
                for name in mine:
                    del self._passes[name]
                if self._closed or panels._closed or panels._loading or generation != panels._generation:
                    return
                waiting = [module for module in panels.modules() if module["id"] in mine and module.get("auto")
                           and "applied_settings" in module and module["applied_settings"] != settings(module)]
                queued = False
                for module in waiting:
                    module_id = module["id"]
                    hosts = {model.section_key(module_id)} | {
                        panels._widget_host(module_id, row["id"]) for row in module["rows"]}
                    if any(panels._panel_editing(host) for host in hosts):
                        # With what a move or a split of the session asked first, in its place
                        panels._deferred[module_id] = (*panels._deferred.get(module_id, ()), module_id)
                        continue
                    panels._tries.pop(module_id, None)
                    panels._auto.setdefault(module_id, None)  # a pass waiting keeps its place and its gesture
                    panels._owed.add(module_id)  # a session opened before it: at its end (``_auto_apply``)
                    queued = True
                if queued:
                    panels._auto_timer.start(APPLY_DELAY_MS)
            except RuntimeError:  # the dock went with the line
                pass
        return apply

    def _open(self, module_id: str) -> None:
        panels, key = self._panels, model.section_key(module_id)
        try:  # merged and saved: a panel that does not open is no failure of the merge
            # A merge is a click (the menu of a tab, the button of a note): the panel kept takes the dock from AGENT
            if panels._dock._fm_sections.open_section(key, by_user=True):
                panels.section_opened(key)
        except Exception:  # noqa: BLE001
            logger.exception("Twin panels: the panel %s could not be opened", module_id)

    def undo_of(self, offer: twins.Proposal, before, after, layers: Dict[str, Any], apart=frozenset()):
        """What Undo of the merge ``offer`` does: both panels back as they were ``before`` it (``twins.unmerged``),
        what their layers held first, and the pairs kept apart (``apart``) that are twins again. It returns "" when
        done, else why not (a ``Later`` when it can be in a moment)."""
        panels, generation = self._panels, self._panels._generation

        def undo() -> str:
            refusal = self._refusal(layers)
            if refusal:
                return refusal
            panels._flush_tabs()
            try:
                if generation != panels._generation:
                    raise model.ModuleError("Another project.")
                wanted = twins.unmerged(panels.modules(), before, after, offer)
            except model.ModuleError:
                return _tr("Nothing to undo: these panels changed since.")
            if not self._as_left(layers):
                return _tr("Nothing to undo: a layer changed since.")
            said = self._put_back(layers)
            if said:
                return said
            for name, _gone in offer.merges:
                panels._auto.pop(name, None)  # a pass asked by the merge, not started yet
                panels._owed.discard(name)
            try:
                saved = panels.save(wanted, exact=True)  # as they were: no stamp of what they applied added
            except (ValueError, RuntimeError) as exc:
                saved, said = None, str(exc)
            if saved is None:
                self._put_back(layers, 1)  # the panels stay merged: their layers as the merge left them
                return said or not_undone()
            back = apart & twins.still_apart(saved, apart)
            if back:
                twins_store.write_apart(self._apart() | back, panels._project)
            return ""
        return undo

    def _host(self, module_id: str) -> Any:
        """Where the panel ``module_id`` is seen: itself, or the page of the panels window, which shows its widgets
        and hides it."""
        tab = self._panels.tab(module_id)
        sections = getattr(self._panels._dock, "_fm_sections", None)
        window = getattr(sections, "_panels_window", None)
        try:
            if tab is not None and window is not None and sections.in_window(model.section_key(module_id)) \
                    and window.board.active:
                return window.board.surface  # the page itself: the board that lays it out is never shown
        except (AttributeError, RuntimeError):  # a window going
            pass
        return tab

    def _offer_undo(self, offer, before, after, layers, text: str, apart=frozenset()) -> Any:
        """The line that says the merge and offers its Undo, None when the panel kept shows nowhere."""
        host = self._host(offer.kept)
        if host is None:
            return None
        return offer_undo(host, text, self.undo_of(offer, before, after, layers, apart))

    # --- the menu of a panel ------------------------------------------------------------------------------------

    def fill_menu(self, menu: Any, module_id: str) -> None:
        """« Merge with “Aménités” (duo with “Restaurants”) » in ``menu``, the menu of the panel ``module_id``, for
        each panel of its title in its stack; greyed, with the reason as its tooltip, while no merge can be made."""
        try:  # a menu: what cannot be read offers nothing, never raised into the click that opens it
            self._fill_menu(menu, module_id)
        except Exception:  # noqa: BLE001
            logger.warning("Twin panels: the menu of %s was not filled", module_id, exc_info=True)

    def _fill_menu(self, menu: Any, module_id: str) -> None:
        modules = self._panels.modules()
        others = twins.twins_of(modules, module_id)
        if not others:
            return
        held = {module["id"]: module for module in modules}
        refusal, apart, above = self._refusal(), self._apart(), model.explorers(modules)
        menu.addSeparator()
        for other in others:
            mate = FILTERING if other in above else model.mate(modules, other)
            text = (_tr("Merge with “{title}” (duo with “{mate}”)").format(title=held[other]["title"],
                                                                          mate=_named(mate, held))
                    if mate else _tr("Merge with “{title}” (alone)").format(title=held[other]["title"]))
            action = menu.addAction(text.replace("&", "&&"))
            action.setObjectName("action_panel_merge_" + other)
            action.setEnabled(not refusal)
            offer = twins.proposal(modules, module_id, other, apart)
            consequence = (_tr("Both duos become one: top with top, bottom with bottom.") if offer.whole else
                           " ".join(_tr("“{panel}” would then open alone.").format(panel=held[name]["title"])
                                    for name in offer.alone))
            action.setToolTip(refusal or consequence or text)
            action.triggered.connect(lambda _checked=False, name=other: self._merge_asked(module_id, name))
        menu.setToolTipsVisible(True)

    def _merge_asked(self, module_id: str, other: str) -> None:
        """An entry of the menu: ``other`` merged into ``module_id``; a refusal said where the panel says its errors."""
        try:
            refusal = self.merge(module_id, other)
        except Exception:  # noqa: BLE001 - a slot: said, never raised into the event loop
            logger.warning("Twin panels: %s was not merged into %s", other, module_id, exc_info=True)
            refusal = _tr("These panels changed meanwhile: nothing was merged.")
        tab = self._panels.tab(module_id)  # looked up when asked: the menu may outlive the panel
        if refusal and tab is not None:
            tab.set_status(refusal, error=True)

    def shutdown(self) -> None:
        self._closed = True
        self._timer.stop()
        for module_id in list(self._notes):
            self._drop(module_id)
        self._offers.clear()
