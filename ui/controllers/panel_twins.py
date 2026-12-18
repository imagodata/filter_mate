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
  did with « Undo » for a few seconds (ui/widgets/undo_line.py), which puts both panels back as they were, and what
  their layers held.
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
from ..widgets.twin_note import TwinNote
from ..widgets.undo_line import offer_undo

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


class _Refused(Exception):
    """What was asked cannot be done now; the reason, in the words of the user, is its text."""


class PanelTwins(QObject):
    """The notes of the twins of one ``ModulesController``, the entries of their menus, and their merge."""

    def __init__(self, panels: Any) -> None:
        super().__init__(panels)
        self._panels = panels
        self._notes: Dict[str, TwinNote] = {}  # panel id -> the note at its top
        self._offers: Dict[str, twins.Proposal] = {}  # panel id -> what its note offers
        self._refused: Optional[Tuple[Any, Any, str]] = None  # (the panels, the pairs, why Merge was refused)
        self._editor: Any = None
        self._seen = None  # the project of the panels read last (``ModulesController._generation``)
        self._closed = False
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
            # Not on the first look at a project: it is not marked changed for what it kept
            first = self._seen != panels._generation
            self._seen = panels._generation
            apart = self._apart(None if first or not writable else modules)
            offers = twins.proposals(modules, apart) if writable and not self._editing() else []
            refused = self._refused if self._refused is not None and self._refused[0] == modules else None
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
        if name == "keep":
            self.keep_both(offer)
            return
        refusal = self.merge(offer.kept, offer.gone)
        if refusal:
            self._refused = (self._panels.modules(), offer.pairs(), refusal)
            self._refresh()

    # --- Keep both, Merge ---------------------------------------------------------------------------------------

    def keep_both(self, offer: twins.Proposal) -> None:
        """The pairs of ``offer`` are kept apart in the project: not offered again."""
        if not store.writable():
            return
        twins_store.write_apart(self._apart() | offer.pairs(), self._panels._project)
        self._refused = None
        self._refresh()

    def _refusal(self) -> str:
        """Why no merge, nor its Undo, can be made now; "" when it can."""
        panels = self._panels
        if not store.writable():
            return _said("This project uses a newer custom panel format.")
        if panels._closed or panels._loading or panels.working():
            return _said("Wait for filtering to finish.")
        if self._editing():
            return _tr("Finish editing the layout (Done), then merge these panels.")
        return ""

    def merge(self, kept: str, gone: str) -> str:
        """``gone`` merged into ``kept``, two panels of one title in one stack, their duos with them when their mates
        are twins too (``twins.proposal``). The filter of a panel gone is taken off its layers first. The panel kept
        opens and says what was done, with Undo.

        Returns:
            "" when it is done; else why not, in the words of the user.
        """
        panels = self._panels
        refusal = self._refusal()
        if refusal:
            return refusal
        panels._flush_tabs()
        before = panels.modules()
        try:
            offer = twins.proposal(before, kept, gone, self._apart())
            after, report = twins.merged(before, offer)
        except twins.TooMany as exc:
            return _tr("Not merged: “{title}” would hold {count} widgets, {most} at most.").format(
                title=exc.title, count=exc.count, most=model.MAX_ROWS)
        except model.ModuleError:
            return _tr("These panels changed meanwhile: nothing was merged.")
        try:
            layers = self._take_filters(before, offer)
        except _Refused as exc:
            return str(exc)
        try:
            panels.save(after)
        except (ValueError, RuntimeError) as exc:  # a ModuleError: the project could not be written
            self._put_back(layers)
            return str(exc)
        saved = panels.modules()
        self._refused = None
        self._open(offer.kept)
        self._offer_undo(offer, before, saved, layers, self.done_words(offer, report, before, bool(layers)))
        self._refresh()
        return ""

    def done_words(self, offer: twins.Proposal, report: twins.Merged, before, unfiltered: bool) -> str:
        """What the panel kept says once merged."""
        held = {module["id"]: module for module in before}
        said = [_tr("Merged: {added} widget(s) added, {same} already here.").format(
            added=report.added, same=len(report.left_out)) if report.left_out else
            _tr("Merged: {added} widget(s) added.").format(added=report.added)]
        if report.lost:
            said.append(_tr("Not kept, the choice made in the other panel for: {names}.").format(
                names=", ".join(dict.fromkeys(report.lost))))
        if unfiltered:
            said.append(_tr("The filter of the other panel was taken off the layers: Filter applies it here."))
        said += [_tr("“{panel}” opens alone now.").format(panel=held[name]["title"]) for name in offer.alone]
        return " ".join(said)

    def _take_filters(self, modules, offer: twins.Proposal) -> Dict[str, Any]:
        """The filters of the panels ``offer`` takes away off their layers, as a deletion takes them off.

        Returns:
            ``{layer id: (what it held before, what it holds now)}``, for Undo.

        Raises:
            _Refused: A layer cannot be unfiltered now (edited, FilterMate busy): nothing was taken off.
        """
        from ...adapters.modules import runner
        panels, gone = self._panels, {name for _kept, name in offer.merges}
        held = [module for module in modules if module["id"] in gone and module.get("applied")]
        if not held:
            return {}
        project = panels._project
        for module in held:
            refusal = runner.unfilter_refusal(module, project)
            if refusal:
                raise _Refused(panels._words(refusal))
        taken = {}
        for module in held:
            for layer_id in module["applied"]:
                layer = project.mapLayer(layer_id)
                if layer is not None and layer_id not in taken:
                    taken[layer_id] = runner.snapshot(layer)
        for module in held:
            panels.leave_preview(module["id"])
            result = runner.unfilter(module)
            if result.error:
                self._put_back({key: (snapshot, None) for key, snapshot in taken.items()})
                raise _Refused(panels._words(result.error, result.reason))
        return {key: (snapshot, runner.snapshot(project.mapLayer(key))) for key, snapshot in taken.items()
                if project.mapLayer(key) is not None}

    def _put_back(self, layers: Dict[str, Any]) -> None:
        if not layers:
            return
        from ...adapters.qgis.coverage_layers.snapshots import restore_snapshot
        project = self._panels._project
        for key, (snapshot, _left) in layers.items():
            layer = project.mapLayer(key)
            if layer is not None:
                restore_snapshot(layer, snapshot)

    def _as_left(self, layers: Dict[str, Any]) -> bool:
        """Whether the layers hold what the merge left on them."""
        from ...adapters.modules import runner
        project = self._panels._project
        return all(project.mapLayer(key) is not None and left.same_state(runner.snapshot(project.mapLayer(key)))
                   for key, (_snapshot, left) in layers.items())

    def _open(self, module_id: str) -> None:
        panels, key = self._panels, model.section_key(module_id)
        try:  # merged and saved: a panel that does not open is no failure of the merge
            panels._dock._fm_sections.open_section(key)
            panels.section_opened(key)
        except Exception:  # noqa: BLE001
            logger.exception("Twin panels: the panel %s could not be opened", module_id)

    def undo_of(self, offer: twins.Proposal, before, after, layers: Dict[str, Any]):
        """What Undo of the merge ``offer`` does: both panels back as they were ``before`` it (``twins.unmerged``),
        then what their layers held. It returns "" when done, else why not."""
        panels, generation = self._panels, self._panels._generation

        def undo() -> str:
            refusal = self._refusal()
            if refusal:
                return refusal
            panels._flush_tabs()
            try:
                if generation != panels._generation:
                    raise model.ModuleError("Another project.")
                wanted = twins.unmerged(panels.modules(), before, after, offer)
            except model.ModuleError:
                return _tr("Nothing to undo: these panels changed since.")
            # A panel kept with no stamp of what it applied waited for no Filter: ``save`` would stamp it with the
            # widgets of the merge, and it would wait for Filter once back
            kept = {name for name, _gone in offer.merges}
            wanted = [dict(module, applied_settings=settings(module))
                      if module["id"] in kept and "applied_settings" not in module else module for module in wanted]
            if not self._as_left(layers):
                return _tr("Nothing to undo: a layer changed since.")
            try:
                panels.save(wanted)
            except (ValueError, RuntimeError) as exc:
                return str(exc)
            self._put_back(layers)
            return ""
        return undo

    def _offer_undo(self, offer, before, after, layers, text: str) -> None:
        tab = self._panels.tab(offer.kept)
        if tab is not None:
            offer_undo(tab, text, self.undo_of(offer, before, after, layers))

    # --- the menu of a panel ------------------------------------------------------------------------------------

    def fill_menu(self, menu: Any, module_id: str) -> None:
        """« Merge with “Aménités” (duo with “Restaurants”) » in ``menu``, the menu of the panel ``module_id``, for
        each panel of its title in its stack; greyed, with the reason as its tooltip, while no merge can be made."""
        modules = self._panels.modules()
        others = twins.twins_of(modules, module_id)
        if not others:
            return
        held = {module["id"]: module for module in modules}
        refusal, apart = self._refusal(), self._apart()

        def named(name: str) -> str:
            if name == FILTERING:
                section = REGISTRY.get(FILTERING)
                return section.title if section is not None else FILTERING
            return held[name]["title"]

        menu.addSeparator()
        for other in others:
            mate = model.mate(modules, other)
            text = (_tr("Merge with “{title}” (duo with “{mate}”)").format(title=held[other]["title"], mate=named(mate))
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
        refusal = self.merge(module_id, other)
        tab = self._panels.tab(module_id)  # looked up when asked: the menu may outlive the panel
        if refusal and tab is not None:
            tab.set_status(refusal, error=True)

    def shutdown(self) -> None:
        self._closed = True
        self._timer.stop()
        for module_id in list(self._notes):
            self._drop(module_id)
        self._offers.clear()
