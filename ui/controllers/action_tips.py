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

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject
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


def filter_tip(panel: Optional[str] = None, source: str = "", targets: Iterable[str] = ()) -> str:
    """What Filter acts on: a custom panel, or the source layer of FILTERING and the layers it filters."""
    if panel is not None:
        return _tr("Filter the panel {}").format(panel)
    if not source:
        return ""
    targets = list(targets)
    if targets:
        return _tr("Filter {source} and the layers it filters: {targets}").format(source=source,
                                                                                 targets=names_text(targets))
    return _tr("Filter {}").format(source)


def unfilter_tip(panel: Optional[str] = None, mode: Optional[UnfilterMode] = None, names: Iterable[str] = ()) -> str:
    """What Unfilter does: a custom panel; FILTERING's task on the source and the layers it unfilters (LEGACY); the
    one filtered layer (DIRECT); the menu of the filtered layers (MENU); "" when nothing is filtered."""
    if panel is not None:
        return _tr("Remove the filter of the panel {}").format(panel)
    if mode is UnfilterMode.LEGACY:
        return _tr("Remove the filters of {}").format(names_text(names))
    if mode is UnfilterMode.DIRECT:
        return _tr("Remove the filter of {}").format(names_text(names))
    if mode is UnfilterMode.MENU:
        return _tr("Choose the filters to remove: {}").format(names_text(names))
    return ""


def _layer_names(infos) -> list:
    return [info.get("layer_name", "") for info in infos or () if isinstance(info, dict)]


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
        """The title of the custom panel that has the buttons, None for FILTERING."""
        modules = getattr(self._dock, "_fm_modules", None)
        module_id = modules.active_id() if modules is not None else None
        if module_id is None:
            return None
        module = next((item for item in modules.modules() if item.get("id") == module_id), None)
        return (module or {}).get("title") or module_id

    def text_for(self, name: str) -> str:
        panel = self._panel()
        if panel is not None:
            return filter_tip(panel=panel) if name == FILTER_BUTTON else unfilter_tip(panel=panel)
        source = getattr(self._dock, "current_layer", None)
        app = getattr(self._dock, "filter_mate_app", None) or getattr(self._dock, "app", None)
        if name == FILTER_BUTTON:
            if source is None or app is None:
                return ""
            return filter_tip(source=source.name(), targets=_layer_names(app._build_layers_to_filter(source)))
        menu = getattr(self._dock, "_unfilter_menu", None)
        if menu is None:
            return ""
        mode, names = menu.choice()
        if mode is UnfilterMode.LEGACY:  # the task: the source, its targets, or else every filtered layer
            if source is None or app is None:
                return ""
            targets = app._build_layers_to_filter(source) or app._build_all_filtered_layers(source)
            names = [source.name()] + _layer_names(targets)
        return unfilter_tip(mode=mode, names=names)
