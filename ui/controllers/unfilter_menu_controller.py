# -*- coding: utf-8 -*-
"""The Unfilter button of the dock: the active layer, and the bubble menu that lets the user choose others.

Asked on 17/12/2026: « unfilter by default unfilters the active layer, a right click to change the layers ». Before, it
put back the source of FILTERING with every layer it filters, or every layer of a custom panel. The button reads the
layers that really are filtered (``operations.filter_state``) and ``core.services.unfilter_choice`` decides:

* nothing filtered: the button is greyed, its tooltip says so;
* the active layer filtered: it alone is unfiltered. Over a custom panel, every panel that filters it takes back its
  own conditions, in a step of Undo; what is left of the filter was there before them, and goes with another click;
* only other layers filtered, or a right click: a bubble menu hung on the button (last request of the agent, every
  layer, one box per layer, the active one alone ticked), the same bubble as the other menus of FilterMate. A layer
  chosen there is left without any filter.

Whatever it did, Undo takes it back in one step: what the panels held in their history, the rest in the one of the
button (``history_timeline.UNFILTER_KEY``), both taken together (``DuoActions.together_since``).

The user clicked: the protection of the agent (layers it must not touch) does not apply here.
"""
from __future__ import annotations

import logging
from typing import List, Optional, Sequence

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QObject, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QMenu

from ...core.domain.history_timeline import UNFILTER_KEY
from ...core.services.unfilter_choice import FilteredLayerRow, UnfilterMode, decide, last_turn_rows

logger = logging.getLogger("FilterMate.unfilter_menu")

BUTTON_NAME = "pushButton_action_unfilter"
TOOLTIP_LENGTH = 200  # characters of an expression shown in the tooltip of a layer
LAST_TURN_NAMES = 3  # layers named in "Last agent request (...)", the others an ellipsis
REFRESH_DELAY_MS = 150  # subset strings change in bursts (a filter on many layers): the button is read once after
# What tells that a layer got, or lost, a filter: a subset string (vector), a new data source (a raster or a point
# cloud is clipped with setDataSource on the same layer), the style rules (a vector tile filter lives there).
LAYER_SIGNALS = ("subsetStringChanged", "dataSourceChanged")
VECTOR_TILE_SIGNALS = ("styleChanged",)


def _tr(text: str) -> str:
    return QCoreApplication.translate("UnfilterMenuController", text)


def _operations():
    from ...adapters.public_api import operations
    return operations


def _turn_checkpoint():
    from ...adapters.agent.turn_checkpoint import TurnCheckpoint
    return TurnCheckpoint


def _label(name: str) -> str:
    """A layer name as the text of a menu entry: a single ``&`` would make the letter after it a shortcut."""
    return (name or "").replace("&", "&&")


def _say(kind: str, text: str) -> None:
    """``kind`` is ``success`` or ``warning``: the message bar of QGIS, as the rest of the dock (an ``info`` is not seen
    at the default level of messages)."""
    from ...infrastructure import feedback
    getattr(feedback, f"show_{kind}")(text)


class _KeepOpenMenu(QMenu):
    """A menu whose checkable entries toggle without closing it (a click, or Return / Space on the one in focus)."""

    def _box(self, action):
        return action if action is not None and action.isCheckable() and action.isEnabled() else None

    def mouseReleaseEvent(self, event):
        box = self._box(self.actionAt(event.pos())) if event.button() == Qt.MouseButton.LeftButton else None
        if box is None:
            super().mouseReleaseEvent(event)
            return
        box.toggle()
        event.accept()

    def keyPressEvent(self, event):
        keys = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)
        box = self._box(self.activeAction()) if event.key() in keys else None
        if box is None:
            super().keyPressEvent(event)
            return
        box.toggle()
        event.accept()


class UnfilterMenuController(QObject):
    """Decides what the Unfilter button does and offers the bubble menu of the choice."""

    read = pyqtSignal()  # the filtered layers were read again: the banner of the panels window says the same

    def __init__(self, dock):
        super().__init__()
        self._dock = dock
        self._connections: list = []  # (signal, slot) of the button and the project, given back by ``teardown``
        self._layer_connections: dict = {}  # layer id -> [(signal, slot)]
        self._dock_enabled = True  # False while the dock disables all its widgets: the button stays off
        self._original_tip: Optional[str] = None
        self.filtered = False  # whether a layer was, when last read: what turns the button on over a custom panel
        self._torn_down = False  # the plugin unloads: no more reading of the layers (``teardown``)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REFRESH_DELAY_MS)
        self._timer.timeout.connect(self.refresh_enabled)
        button = self._button()
        if button is None:
            return
        button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._connect(button.customContextMenuRequested, self.show_menu)
        project = QgsProject.instance()
        self._connect(project.layersAdded, self._on_layers_added)
        self._connect(project.layersWillBeRemoved, self._on_layers_will_be_removed)
        self._connect(project.layersRemoved, self._on_layers_removed)
        self._on_layers_added(list(project.mapLayers().values()))

    # --- plumbing ---------------------------------------------------------------------------------------------

    def _button(self):
        return getattr(self._dock, BUTTON_NAME, None)

    def _connect(self, signal, slot) -> None:
        signal.connect(slot)
        self._connections.append((signal, slot))

    def _on_layers_added(self, layers) -> None:
        for layer in layers or []:
            names = LAYER_SIGNALS + (VECTOR_TILE_SIGNALS if type(layer).__name__ == "QgsVectorTileLayer" else ())
            made = []
            try:
                layer_id = layer.id()
                if layer_id in self._layer_connections:
                    continue
                for name in names:
                    signal = getattr(layer, name, None)  # not every kind of layer has every signal
                    if signal is not None:
                        signal.connect(self._schedule_refresh)
                        made.append((signal, self._schedule_refresh))
            except RuntimeError:  # the layer is going
                pass
            if made:
                self._layer_connections[layer_id] = made
        self._schedule_refresh()

    def _on_layers_will_be_removed(self, layer_ids) -> None:
        """The layers still live: their connections are given back here (``layersRemoved`` comes too late)."""
        for layer_id in layer_ids or []:
            self._disconnect(self._layer_connections.pop(layer_id, ()))

    def _on_layers_removed(self, layer_ids) -> None:
        for layer_id in layer_ids or []:
            # ``layersRemoved`` comes after QGIS deleted the layers: touching their signals (even to disconnect them)
            # crashes QGIS 3.x. Qt drops the connections of a deleted sender, so only the bookkeeping is released.
            self._layer_connections.pop(layer_id, None)
        self._schedule_refresh()

    @staticmethod
    def _disconnect(pairs) -> None:
        for signal, slot in pairs:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):  # already disconnected, or the layer is deleted
                pass

    def set_dock_enabled(self, enabled: bool) -> None:
        """The dock enables or disables all its widgets (no layer, project loading): the button follows it, and is
        read again when they are enabled, which turned it on whatever the layers hold."""
        self._dock_enabled = bool(enabled)
        self.refresh_enabled()

    def refresh_later(self) -> None:
        """Read the button again soon (a section opened or closed)."""
        self._schedule_refresh()

    def _schedule_refresh(self, *_args) -> None:
        if self._torn_down:
            return
        try:
            self._timer.start()
        except RuntimeError:  # being deleted
            pass

    def teardown(self) -> None:
        """Give back every connection to the button and the project (the plugin unloads). Safe to call again: the
        controller integration and the dock (``release_qgis_connections``) both call it."""
        self._torn_down = True
        try:
            self._timer.stop()
        except RuntimeError:
            pass
        self._disconnect(self._connections)
        for pairs in self._layer_connections.values():
            self._disconnect(pairs)
        self._connections, self._layer_connections = [], {}

    # --- what is filtered -------------------------------------------------------------------------------------

    def _rows(self) -> List[FilteredLayerRow]:
        """Every filtered layer of the project, vector subsets and derived raster / point cloud sources."""
        return [FilteredLayerRow(row["id"], row["name"], row.get("subset") or "", bool(row.get("derived")))
                for row in _operations().filter_state()]

    def _active_id(self, panels=None) -> str:
        """The active layer: the one EXPLORING and FILTERING show, else (custom panels) the one of QGIS."""
        from ..layout.action_context import active_module_id, section_open
        own = panels is None and active_module_id(self._dock) is None and any(
            section_open(self._dock, key) for key in ("exploring", "filtering"))
        iface = getattr(self._dock, "iface", None)
        active = iface.activeLayer() if iface is not None and hasattr(iface, "activeLayer") else None
        layers = [getattr(self._dock, "current_layer", None), active]
        for layer in layers if own else reversed(layers):
            try:
                if layer is not None:
                    return layer.id()
            except RuntimeError:  # removed since
                continue
        return ""

    def _last_turn_ids(self) -> List[str]:
        """The layers the last turn of the agent still applied left filtered; ``[]`` when there is none. A layer the
        turn unfiltered is not one "filtered by the last request", even when something else filters it since."""
        try:
            turns = _turn_checkpoint().applied()
            if not turns:
                return []
            ids: List[str] = []
            for before, after in turns[-1].changes:
                filtered = after is not None and (
                    after.subset or after.derived or getattr(after, "tile_filter", ""))
                if filtered and before.layer_id not in ids:
                    ids.append(before.layer_id)
            return ids
        except Exception as exc:  # the history is a help: the menu goes without
            logger.debug(f"last turn of the agent not read: {exc}")
            return []

    # --- the button -------------------------------------------------------------------------------------------

    def refresh_enabled(self) -> None:
        """Greyed, with a tooltip that says why, while no layer is filtered."""
        button = self._button()
        if button is None or self._torn_down:
            return
        from ..layout.action_context import active_module_id
        try:
            rows = self._rows()
            self.filtered = bool(rows)
            panel = active_module_id(self._dock) is not None
            if panel:
                self._dock._fm_modules.update_actions()
                if not self._dock_enabled:
                    button.setEnabled(False)
            else:
                button.setEnabled(bool(rows) and self._dock_enabled)
            # Over a panel too: a filter made there left the tooltip of before, "No active filter"; with something to
            # give back, the panel does not say « no filter »
            nothing = _tr("No active filter")
            shown = button.toolTip()
            if not rows and not (panel and button.isEnabled()) and shown != nothing:
                self._original_tip = shown
                button.setToolTip(nothing)
            elif (rows or panel and button.isEnabled()) and shown == nothing and self._original_tip is not None:
                button.setToolTip(self._original_tip)
        except RuntimeError:  # the dock is being deleted
            return
        except Exception as exc:
            logger.debug(f"Unfilter button not refreshed: {exc}")
        finally:
            if not self._torn_down:
                self.read.emit()

    def _decision(self, panels=None):
        rows, active = self._rows(), self._active_id(panels)
        mode = decide(active, rows)
        return mode, rows, [row for row in rows if row.layer_id == active]

    def choice(self, panels=None):
        """What a click would do now, nothing done (the tooltip of the button, friction 15): the mode, the names of
        the layers it unfilters or offers, whether others are filtered too."""
        mode, rows, active = self._decision(panels)
        told = active if mode is UnfilterMode.ACTIVE else rows
        return mode, [row.name for row in told], len(told) < len(rows)

    def handle_click(self, button=None, panels=None) -> bool:
        """True when the click is taken here; False leaves the historical Unfilter task to run.

        Args:
            button: The button clicked; None for the one of the dock.
            panels: The custom panels it acts on; None for those the dock shows.
        """
        try:
            mode, rows, active = self._decision(panels)
        except Exception:  # never in the way of the historical path
            logger.warning("Unfilter choice not made, the historical path runs", exc_info=True)
            return False
        if mode is UnfilterMode.NONE and self._panels_hold(panels):
            return False  # their layers were emptied elsewhere: the panels let go of them, and say it
        if mode is UnfilterMode.NONE:  # a button still on while nothing is filtered: say so, and grey it
            _say("warning", _tr("No active filter"))
            self.refresh_enabled()
        elif mode is UnfilterMode.ACTIVE:
            self._unfilter([active[0].layer_id], panels)
        else:
            self._popup(rows, button, panels)
        return True

    def show_menu(self, pos=None, button=None, panels=None) -> None:
        """The bubble, asked for by a right click: also when the active layer is filtered."""
        try:
            rows = self._rows()
        except Exception:
            logger.warning("Unfilter menu not opened", exc_info=True)
            return
        if decide("", rows, right_click=True) is UnfilterMode.NONE:  # as a left click says it
            _say("warning", _tr("No active filter"))
            self.refresh_enabled()
            return
        self._popup(rows, button, panels)

    # --- the bubble -------------------------------------------------------------------------------------------

    def _popup(self, rows: Sequence[FilteredLayerRow], button=None, panels=None) -> None:
        from ..widgets.bubble_menu import bubble
        from .coverage_dock_extras import delete_when_closed
        button = button if button is not None else self._button()
        menu = self._build_menu(rows, self._last_turn_ids(), parent=button, panels=panels)
        bubble(menu, button)  # the bubble of the menus of FilterMate, its tail toward the button
        delete_when_closed(menu)
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))  # PyQt5 and PyQt6 both spell it exec

    def _build_menu(self, rows: Sequence[FilteredLayerRow], last: Sequence[str], parent=None, panels=None) -> QMenu:
        """The entries: last request of the agent (when still filtered), every layer, one box per layer, selection.
        The active layer comes first, alone ticked; when it has no filter, they all are."""
        active = self._active_id(panels)
        rows = sorted(rows, key=lambda row: row.layer_id != active)
        alone = rows[0].layer_id == active

        def unfilter(ids) -> None:
            self._unfilter(ids, panels, whole=True)

        menu = _KeepOpenMenu(parent)
        menu.setToolTipsVisible(True)
        recent = last_turn_rows(rows, last)
        every = [row.layer_id for row in rows]
        if recent and len(recent) < len(rows):  # every filtered layer: "All filtered layers" says the same
            names = ", ".join(_label(row.name) for row in recent[:LAST_TURN_NAMES])
            if len(recent) > LAST_TURN_NAMES:
                names += ", …"
            action = menu.addAction(_tr("Last agent request ({names})").format(names=names))
            ids = [row.layer_id for row in recent]
            action.triggered.connect(lambda _checked=False, ids=ids: unfilter(ids))
        action = menu.addAction(_tr("All filtered layers ({count})").format(count=len(rows)))
        action.triggered.connect(lambda _checked=False: unfilter(every))
        menu.addSeparator()
        boxes = []
        for row in rows:
            name = _label(row.name)
            box = menu.addAction(_tr("{layer} (active layer)").format(layer=name) if row.layer_id == active else name)
            box.setCheckable(True)
            box.setChecked(not alone or row.layer_id == active)
            box.setData(row.layer_id)
            box.setToolTip(self._tooltip(row))
            boxes.append(box)
        selection = menu.addAction(_tr("Unfilter the selection"))

        def sync(*_args) -> None:
            selection.setEnabled(any(box.isChecked() for box in boxes))

        for box in boxes:
            box.toggled.connect(sync)
        selection.triggered.connect(
            lambda _checked=False: unfilter([box.data() for box in boxes if box.isChecked()]))
        sync()
        return menu

    @staticmethod
    def _tooltip(row: FilteredLayerRow) -> str:
        if row.subset:
            return row.subset if len(row.subset) <= TOOLTIP_LENGTH else row.subset[:TOOLTIP_LENGTH] + "…"
        return _tr("derived source") if row.derived else ""

    # --- the unfilter -----------------------------------------------------------------------------------------

    def _served(self, panels) -> bool:
        """Custom panels are asked: those named, or the dock shows some."""
        from ..layout.action_context import active_module_id
        return getattr(self._dock, "_fm_modules", None) is not None and (
            bool(panels) or panels is None and active_module_id(self._dock) is not None)

    def _panels_hold(self, panels) -> bool:
        return self._served(panels) and bool(self._dock._fm_modules.filtering(panels))

    def _release(self, layer_ids: Sequence[str], panels, whole: bool, kept: Sequence[str] = ()) -> set:
        """What the custom panels wrote on these layers, taken back by them; the ids of those they held. The panels
        named, else every one that filters one of them, open or not: the open one alone left the filter of another
        on, its layer gone from under it. With EXPLORING and FILTERING open, nothing is left on the layers.

        ``kept``: those of them where the panels named take back what they wrote, and no other panel: the filter of
        another block of the panels window stays there; the others lose their whole filter, given back by every panel
        that holds one (« Unfilter » of a block answered « Keep », PanelsWindow.unfilter_block). Each panel makes one
        step, put with the others as one click."""
        modules = getattr(self._dock, "_fm_modules", None)
        if modules is None:
            return set()
        if kept and modules.working():
            return set(modules.release(layer_ids, False, list(panels)))  # nothing taken: said once, by the panels
        if kept:
            cleared = [layer_id for layer_id in layer_ids if layer_id not in kept]
            marks = modules.marks()
            done = set(modules.release(layer_ids, cleared, list(panels)))
            others = [name for name in modules.holding(cleared) if name not in panels] if cleared else []
            if others:
                done |= set(modules.release(cleared, True, others))
                modules.together_since(marks)
            return done
        names = list(panels) if panels else modules.holding(layer_ids)
        return set(modules.release(layer_ids, whole or not self._served(panels), names)) if names else set()

    def _ask_bar(self) -> None:
        """Undo and Redo of the action bar are read again (FilterMateApp.update_undo_redo_buttons)."""
        request = getattr(self._dock, "undoRedoStateRequested", None)
        try:
            if request is not None:
                request.emit()
        except Exception:  # the layers are unfiltered: the buttons are a help
            logger.debug("Unfilter: state of Undo not asked again", exc_info=True)

    def _step(self):
        """The last click the history of the button holds (its operation), None with none."""
        try:
            return _operations()._api_service().history.peek_undo(UNFILTER_KEY)
        except Exception:  # the history is a help: the layers are unfiltered without it
            logger.debug("Unfilter: history not read", exc_info=True)
            return None

    def _one_step(self, marks, before) -> None:
        """What the panels took back since ``marks`` and what the button just cleared are one click: one step of Undo
        (2026-12-18: several layers chosen in the menu, one of them held by a panel, made two)."""
        modules, made = getattr(self._dock, "_fm_modules", None), self._step()
        op_id = getattr(made, "op_id", None)
        if marks is None or op_id is None or op_id == getattr(before, "op_id", None):
            return
        try:
            modules.together_since(marks, {UNFILTER_KEY: op_id})
        except Exception:  # the layers are unfiltered: Undo takes them back in two steps
            logger.debug("Unfilter: steps not put together", exc_info=True)

    def unfilter(self, layer_ids: Sequence[str], kept: Sequence[str] = (), panels: Sequence[str] = ()) -> None:
        """These layers lose their whole filter, as when they are chosen in the menu: asked from elsewhere than the
        button (the link of the band of the panels, ui/widgets/criteria_band.py). ``kept``: those of them where the
        panels ``panels`` alone take back what they wrote (``_release``), left with the rest of their filter."""
        self._unfilter(layer_ids, list(panels) if kept else None, whole=True, kept=kept)

    def busy(self) -> bool:
        """FilterMate runs an operation or a task: no filter is given back meanwhile."""
        try:
            return bool(_operations().busy_reason())
        except Exception:  # noqa: BLE001 - not told: as busy
            return True

    def give_back(self, filters) -> List[str]:
        """These layers get back the filter each held, ``{layer id: its filter}`` ("" for none), in one step of Undo,
        as a click on Unfilter: asked when the choice a filter of FILTERING was made from changes in its panel
        (``NativeDuo.give_back``). Not a word in the message bar: the band says what is chosen now. What a panel
        wrote by itself is not asked of it: it is part of the filters given back.

        Returns:
            The layers that changed; none while FilterMate is busy.
        """
        operations = _operations()
        try:
            if not filters or operations.busy_reason():
                return []
            known = {row.layer_id: row.name for row in self._rows()}
            names = [known[layer_id] for layer_id in filters if layer_id in known]
            report = operations.clear_filters(list(filters), history_key=UNFILTER_KEY, subsets=dict(filters),
                                              said=_tr("Unfilter: {names}").format(names=", ".join(names)))
        except Exception:  # the layers keep their filter: the choice waits under it
            logger.warning("The filter of a choice was not taken back", exc_info=True)
            return []
        if report.done:
            self._ask_bar()
            self._schedule_refresh()
        return list(report.done)

    def _unfilter(self, layer_ids: Sequence[str], panels=None, whole: bool = False, kept: Sequence[str] = ()) -> None:
        """Put these layers back on their source with no filter, and say which ones changed. A layer a custom panel
        served filters is given back by the panel, that says it: its own conditions, or with ``whole`` all of them.
        The rest is cleared here, in the same step of Undo (``_one_step``); not ``kept`` (``_release``)."""
        operations = _operations()
        reason = operations.busy_reason()  # in English: the API answers scripts and the agent too
        if reason:
            _say("warning", _tr("Unfilter not done: {reason}").format(reason=reason))
            return
        try:
            modules = getattr(self._dock, "_fm_modules", None)
            marks = modules.marks() if callable(getattr(modules, "marks", None)) else None
            before = self._step()
            released = self._release(layer_ids, panels, whole, kept)
            layer_ids = [layer_id for layer_id in layer_ids if layer_id not in released and layer_id not in kept]
            if not layer_ids:
                self._schedule_refresh()
                return
            known = {row.layer_id: row.name for row in self._rows()}  # the names the menu shows
            names = [known[layer_id] for layer_id in layer_ids if layer_id in known]
            report = operations.clear_filters(layer_ids, history_key=UNFILTER_KEY,
                                              said=_tr("Unfilter: {names}").format(names=", ".join(names)))
        except Exception:  # a message and the log, not the Python error dialog of QGIS
            logger.warning("Unfilter failed", exc_info=True)
            _say("warning", _tr("Unfilter failed: see the FilterMate log"))
            return
        failed = getattr(report, "failed", None) or {}
        if report.done:  # with what a panel made before it failed too: no layer released, a step all the same
            self._one_step(marks, before)
        if report.done:
            _say("success", _tr("Unfiltered: {names}").format(names=", ".join(report.done.values())))
            self._ask_bar()  # a step Undo takes back: the buttons say it at once, with no panel open too
        elif getattr(report, "error", ""):  # refused (a task started since the check above), or the layers went
            _say("warning", _tr("Unfilter not done: {reason}").format(reason=report.error))
        elif not failed:
            _say("warning", _tr("No active filter"))
        if failed:  # still filtered: their source did not open again
            from ...infrastructure.wording import labelled
            _say("warning", _tr("Unfilter not done: {reason}").format(
                reason="; ".join(labelled(name, why) for name, why in failed.items())))
