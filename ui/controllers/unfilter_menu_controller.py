# -*- coding: utf-8 -*-
"""The Unfilter button of the dock: what a click does, and the bubble menu that lets the user choose (2026-12-01).

With FILTERING closed, Unfilter acted on settings the user does not see (the current layer and its checked layers to
filter): in agent mode it emptied the wrong layer, or one without a filter, and said "unfiltered" all the same. The
button now reads the layers that really are filtered (``operations.filter_state``) and ``core.services.unfilter_choice``
decides:

* FILTERING open and its target filtered: the historical task, unchanged (``handle_click`` returns False);
* nothing filtered: the button is greyed, its tooltip says so;
* one filtered layer: that layer is unfiltered at once, and named in the message;
* several, or a right click: a bubble menu hung on the button (last request of the agent, every layer, one box per
  layer, the selection), the same bubble as the other menus of FilterMate.

The user clicked: the protection of the agent (layers it must not touch) does not apply here.
"""
from __future__ import annotations

import logging
from typing import List, Optional, Sequence

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QObject, Qt, QTimer
from qgis.PyQt.QtWidgets import QMenu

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
    """``kind`` is ``info``, ``success`` or ``warning``: the message bar of QGIS, as the rest of the dock."""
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

    def __init__(self, dock):
        super().__init__()
        self._dock = dock
        self._connections: list = []  # (signal, slot) of the button and the project, given back by ``teardown``
        self._layer_connections: dict = {}  # layer id -> [(signal, slot)]
        self._dock_enabled = True  # False while the dock disables all its widgets: the button stays off
        self._original_tip: Optional[str] = None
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

    def _target_filtered(self, rows: Optional[Sequence[FilteredLayerRow]] = None) -> bool:
        """The current layer, or a layer FILTERING would filter with it, has a filter now (``rows``: the filtered
        layers already read)."""
        current = getattr(self._dock, "current_layer", None)
        if current is None:
            return False
        subset = getattr(current, "subsetString", None)
        if callable(subset) and subset():
            return True
        filtered = {row.layer_id for row in (self._rows() if rows is None else rows)}
        try:
            if current.id() in filtered:  # a raster / point cloud on a derived source
                return True
            layers = self._dock.PROJECT_LAYERS[current.id()]["filtering"]["layers_to_filter"]
        except (KeyError, TypeError, AttributeError):
            return False
        return any(layer_id in filtered for layer_id in layers or [])

    def _filtering_open(self) -> bool:
        sections = getattr(self._dock, "_fm_sections", None)
        if sections is None:
            return False
        if not sections.section_shown("filtering"):
            return False
        # FILTERING is a page of the lower stack (``is_open`` knows the pages of the upper one only), or a panel of
        # its own that must be on screen.
        if "filtering" in getattr(sections, "detached", ()):
            page = getattr(self._dock, "FILTERING", None)
            return bool(page is not None and page.isVisible() and not page.visibleRegion().isEmpty())
        return sections.bottom_key() == "filtering"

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
        if active_module_id(self._dock) is not None:
            self._dock._fm_modules.update_actions()
            if not self._dock_enabled:
                button.setEnabled(False)
            return
        try:
            rows = self._rows()
            button.setEnabled(bool(rows) and self._dock_enabled)
            nothing = _tr("No active filter")
            shown = button.toolTip()
            if not rows and shown != nothing:
                self._original_tip = shown
                button.setToolTip(nothing)
            elif rows and shown == nothing and self._original_tip is not None:
                button.setToolTip(self._original_tip)
        except RuntimeError:  # the dock is being deleted
            return
        except Exception as exc:
            logger.debug(f"Unfilter button not refreshed: {exc}")

    def _decision(self):
        rows = self._rows()
        opened = self._filtering_open()
        return decide(opened, opened and self._target_filtered(rows), rows), rows

    def choice(self):
        """What a click would do now and the names of the filtered layers, nothing done (the tooltip of the button,
        friction 15)."""
        mode, rows = self._decision()
        return mode, [row.name for row in rows]

    def handle_click(self) -> bool:
        """True when the click is taken here; False leaves the historical Unfilter task to run."""
        try:
            mode, rows = self._decision()
        except Exception:  # never in the way of the historical path
            logger.warning("Unfilter choice not made, the historical path runs", exc_info=True)
            return False
        if mode is UnfilterMode.LEGACY:
            return False
        if mode is UnfilterMode.NONE:  # a button still on while nothing is filtered: say so, and grey it
            _say("info", _tr("No active filter"))
            self.refresh_enabled()
        elif mode is UnfilterMode.DIRECT:
            self._unfilter([rows[0].layer_id])
        else:
            self._popup(rows)
        return True

    def show_menu(self, pos=None) -> None:
        """The bubble, asked for by a right click: also when the target is obvious."""
        try:
            rows = self._rows()
        except Exception:
            logger.warning("Unfilter menu not opened", exc_info=True)
            return
        if decide(False, False, rows, right_click=True) is UnfilterMode.NONE:  # as a left click says it
            _say("info", _tr("No active filter"))
            self.refresh_enabled()
            return
        self._popup(rows)

    # --- the bubble -------------------------------------------------------------------------------------------

    def _popup(self, rows: Sequence[FilteredLayerRow]) -> None:
        from ..widgets.bubble_menu import bubble
        from .coverage_dock_extras import delete_when_closed
        button = self._button()
        menu = self._build_menu(rows, self._last_turn_ids(), parent=button)
        bubble(menu, button)  # the bubble of the menus of FilterMate, its tail toward the button
        delete_when_closed(menu)
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))  # PyQt5 and PyQt6 both spell it exec

    def _build_menu(self, rows: Sequence[FilteredLayerRow], last: Sequence[str], parent=None) -> QMenu:
        """The entries: last request of the agent (when still filtered), every layer, one box per layer, selection."""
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
            action.triggered.connect(lambda _checked=False, ids=ids: self._unfilter(ids))
        action = menu.addAction(_tr("All filtered layers ({count})").format(count=len(rows)))
        action.triggered.connect(lambda _checked=False: self._unfilter(every))
        menu.addSeparator()
        boxes = []
        for row in rows:
            box = menu.addAction(_label(row.name))
            box.setCheckable(True)
            box.setChecked(True)
            box.setData(row.layer_id)
            box.setToolTip(self._tooltip(row))
            boxes.append(box)
        selection = menu.addAction(_tr("Unfilter the selection"))

        def sync(*_args) -> None:
            selection.setEnabled(any(box.isChecked() for box in boxes))

        for box in boxes:
            box.toggled.connect(sync)
        selection.triggered.connect(
            lambda _checked=False: self._unfilter([box.data() for box in boxes if box.isChecked()]))
        sync()
        return menu

    @staticmethod
    def _tooltip(row: FilteredLayerRow) -> str:
        if row.subset:
            return row.subset if len(row.subset) <= TOOLTIP_LENGTH else row.subset[:TOOLTIP_LENGTH] + "…"
        return _tr("derived source") if row.derived else ""

    # --- the unfilter -----------------------------------------------------------------------------------------

    def _unfilter(self, layer_ids: Sequence[str]) -> None:
        """Put these layers back on their source with no filter, and say which ones changed."""
        operations = _operations()
        reason = operations.busy_reason()  # in English: the API answers scripts and the agent too
        if reason:
            _say("warning", _tr("Unfilter not done: {reason}").format(reason=reason))
            return
        try:
            report = operations.clear_filters(list(layer_ids))
        except Exception:  # a message and the log, not the Python error dialog of QGIS
            logger.warning("Unfilter failed", exc_info=True)
            _say("warning", _tr("Unfilter failed: see the FilterMate log"))
            return
        if report.done:
            _say("success", _tr("Unfiltered: {names}").format(names=", ".join(report.done.values())))
        elif getattr(report, "error", ""):  # refused (a task started since the check above), or the layers went
            _say("warning", _tr("Unfilter not done: {reason}").format(reason=report.error))
        else:
            _say("info", _tr("No active filter"))
