# -*- coding: utf-8 -*-
"""Filter and Unfilter of the action bar say what a click acts on (audit of 2026-12-08, frictions 14 and 15).

The last panel focused keeps the buttons, even detached, and Unfilter acts on the source and its targets, on the one
filtered layer, or offers a choice (``UnfilterMenuController``): the tooltips said "Filter" and "Remove the filters"
whatever they did. The text is read when the tooltip is shown, from what the click would read then; the tooltip of
the button itself (its accessible name, and what shows when nothing can be read) is left as it is.
"""
from __future__ import annotations

import logging
from typing import Iterable, Optional

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, Qt
from qgis.PyQt.QtWidgets import QToolTip

from ...core.services.unfilter_choice import UnfilterMode

logger = logging.getLogger("FilterMate.action_tips")

FILTER_BUTTON = "pushButton_action_filter"
UNFILTER_BUTTON = "pushButton_action_unfilter"
NAMES_SHOWN = 3  # layers named in a tooltip, the others an ellipsis


def _tr(text: str) -> str:
    return QCoreApplication.translate("ActionTips", text)


def names_text(names: Iterable[str]) -> str:
    """``names`` once each, the first ``NAMES_SHOWN``, then an ellipsis."""
    names = [name for name in dict.fromkeys(names) if name]
    return ", ".join(names[:NAMES_SHOWN]) + (", …" if len(names) > NAMES_SHOWN else "")


def filter_tip(panel: Optional[str] = None, source: str = "", targets: Iterable[str] = (),
               panels: Iterable[str] = ()) -> str:
    """What Filter acts on: a custom panel, two ``panels``, or the source layer of FILTERING and the layers it
    filters."""
    panels = list(panels)
    if len(panels) > 1:
        return _tr("Filter the panels {}").format(names_text(panels))
    if panel is not None:
        return _tr("Filter the panel {}").format(panel)
    if not source:
        return ""
    targets = list(targets)
    if targets:
        return _tr("Filter {source} and the layers it filters: {targets}").format(source=source,
                                                                                 targets=names_text(targets))
    return _tr("Filter {}").format(source)


def unfilter_tip(panel: Optional[str] = None, mode: Optional[UnfilterMode] = None, names: Iterable[str] = (),
                 panels: Iterable[str] = ()) -> str:
    """What Unfilter does: a custom panel, or two ``panels``; FILTERING's task on the source and the layers it unfilters (LEGACY); the
    one filtered layer (DIRECT); the menu of the filtered layers (MENU); "" when nothing is filtered."""
    panels = list(panels)
    if len(panels) > 1:
        return _tr("Remove the filters of the panels {}").format(names_text(panels))
    if panel is not None:
        return _tr("Remove the filter of the panel {}").format(panel)
    if mode is UnfilterMode.LEGACY:
        return _tr("Remove the filters of {}").format(names_text(names))
    if mode is UnfilterMode.DIRECT:
        return _tr("Remove the filter of {}").format(names_text(names))
    if mode is UnfilterMode.MENU:
        return _tr("Choose the filters to remove: {}").format(names_text(names))
    return ""


COVERAGE_PROVIDERS = ("raster", "pointcloud")  # their Filter and Unfilter go to the coverage controller


def _checked_ids(dock) -> list:
    """The layers checked in "layers to filter", as ``get_layers_to_filter`` reads them for the click (the task
    syncs the combo box before it runs), without its side effect."""
    try:
        widget = dock.widgets["FILTERING"]["LAYERS_TO_FILTER"]["WIDGET"]
    except (AttributeError, KeyError, TypeError):
        return []
    ids = []
    for index in range(widget.count()):
        if widget.itemCheckState(index) == Qt.CheckState.Checked:
            data = widget.itemData(index, Qt.ItemDataRole.UserRole)
            ids.append(data.get("layer_id") if isinstance(data, dict) else data if isinstance(data, str) else None)
    return [layer_id for layer_id in ids if layer_id]


def _geometric_predicates_on(dock) -> bool:
    """Whether the task filters the targets: the geometric predicates on, with one predicate at least
    (FilteringOrchestrator: the source alone otherwise)."""
    button = getattr(dock, "pushButton_checkable_filtering_geometric_predicates", None)
    combo = getattr(dock, "comboBox_filtering_geometric_predicates", None)
    return bool(button is not None and button.isChecked() and combo is not None and combo.checkedItems())


class ActionTips(QObject):
    """Shows the tooltip of Filter and Unfilter from what a click would do now."""

    def __init__(self, dock):
        super().__init__(dock)
        self._dock = dock
        for name in (FILTER_BUTTON, UNFILTER_BUTTON):
            button = getattr(dock, name, None)
            if button is not None:
                button.installEventFilter(self)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt name
        if event.type() != QEvent.Type.ToolTip:
            return False
        try:
            text = self.text_for(watched.objectName()) if watched.isEnabled() else ""
        except Exception:  # whatever the dock holds now: the tooltip of the button shows
            logger.debug("Tooltip of an action not read", exc_info=True)
            return False
        if not text:
            return False
        QToolTip.showText(event.globalPos(), text, watched)
        return True

    def _panel(self) -> Optional[str]:
        """The title of the custom panel that has the buttons ("" when it has none), None for FILTERING."""
        modules = getattr(self._dock, "_fm_modules", None)
        module_id = modules.active_id() if modules is not None else None
        if module_id is None:
            return None
        module = next((item for item in modules.modules() if item.get("id") == module_id), None)
        return (module or {}).get("title") or ""  # never its internal id

    def _infos(self, layer_id) -> dict:
        return (getattr(self._dock, "PROJECT_LAYERS", None) or {}).get(layer_id, {}).get("infos", {}) or {}

    def _name(self, layer_id) -> str:
        return self._infos(layer_id).get("layer_name", "")

    def _filtered(self, layer_id) -> bool:
        project = getattr(self._dock, "PROJECT", None)
        layer = project.mapLayer(layer_id) if project is not None else None
        return bool(layer is not None and layer.subsetString())

    def text_for(self, name: str) -> str:
        """The tooltip of ``name`` from what a click would do now; "" for the tooltip of the button itself (the
        layout editor holds the click, a panel without a title, a raster or point cloud source)."""
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is not None and editor.blocks_action("filter" if name == FILTER_BUTTON else "unfilter") is True:
            return ""
        panel = self._panel()
        if panel is not None:
            if not panel:
                return ""
            served = getattr(self._dock._fm_modules, "served_titles", None)  # both, when they act as one
            if name == FILTER_BUTTON:
                return filter_tip(panel=panel, panels=served() if served is not None else ())
            filtered = served(applied=True) if served is not None else []
            return unfilter_tip(panel=filtered[0] if filtered else panel, panels=filtered)
        source = getattr(self._dock, "current_layer", None)
        if source is None or self._infos(source.id()).get("layer_provider_type") in COVERAGE_PROVIDERS:
            return ""
        if name == FILTER_BUTTON:
            ids = _checked_ids(self._dock) if _geometric_predicates_on(self._dock) else []
            return filter_tip(source=source.name(),
                              targets=[self._name(layer_id) for layer_id in ids if layer_id != source.id()])
        menu = getattr(self._dock, "_unfilter_menu", None)
        if menu is None:
            return ""
        mode, names = menu.choice()
        if mode is UnfilterMode.LEGACY:
            # The task: the source and its vector targets, or else every filtered vector layer; the names of those
            # that hold a filter
            ids = [layer_id for layer_id in _checked_ids(self._dock) if layer_id != source.id()
                   and self._infos(layer_id).get("layer_provider_type") not in COVERAGE_PROVIDERS
                   and self._name(layer_id)]
            if not ids:
                ids = [layer_id for layer_id, props in (getattr(self._dock, "PROJECT_LAYERS", None) or {}).items()
                       if layer_id != source.id()
                       and (props or {}).get("infos", {}).get("layer_provider_type") not in COVERAGE_PROVIDERS]
            names = [self._name(layer_id) for layer_id in [source.id()] + ids if self._filtered(layer_id)]
            if not names:
                return ""
        return unfilter_tip(mode=mode, names=names)
