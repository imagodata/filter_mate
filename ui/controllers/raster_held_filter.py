# -*- coding: utf-8 -*-
"""EXPLORING shows the filter a raster holds when something else wrote it: a custom panel, the agent, the project.

Its groups hold what the user asks there, kept for each raster. A range written elsewhere is shown in them as long as the
user asked nothing there; changed or taken away elsewhere, they follow. What the user asked stays. EXPLORING has no group
of classes: those a panel keeps are said by its strip and its histogram alone.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, Callable, Dict, Optional, Tuple

from qgis.PyQt.QtCore import QObject, QTimer

from ...adapters.modules import layer_filter
from ...core.modules import raster_filter

logger = logging.getLogger("FilterMate.Modules")


class HeldFilter(QObject):
    """Args: ``panel`` gives the raster panel of EXPLORING, ``shown`` is called with the raster after it changed."""

    def __init__(self, panel: Callable[[], Any], shown: Callable[[Any], None], parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._panel, self._said = panel, shown
        self._layer: Any = None
        # by raster, the filter last followed (its text) and what the groups then held, that the user did not ask
        self._shown: Dict[str, Tuple[str, Any]] = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(100)  # a pass puts the source back, then filters it: read once, after both
        self._timer.timeout.connect(self.show)

    def watch(self, layer: Any) -> None:
        """``layer`` is the raster EXPLORING shows from now on."""
        self.leave()
        self._layer = layer
        layer.dataSourceChanged.connect(self._timer.start)
        self.show()

    def leave(self) -> None:
        self._timer.stop()
        layer, self._layer = self._layer, None
        if layer is not None:
            try:
                layer.dataSourceChanged.disconnect(self._timer.start)
            except (RuntimeError, TypeError):  # deleted, or already disconnected
                pass

    def forget(self) -> None:
        """Another project: the same ids come back with it."""
        self._shown.clear()

    def show(self) -> None:
        layer, panel = self._layer, self._panel()
        if layer is None or panel is None:
            return
        try:
            key, asked = layer.id(), panel.selection()
            followed, given = self._shown.get(key, ("", None))
            if asked is not None and asked != given:
                self._shown.pop(key, None)
                return  # the user asked it
            held = raster_filter.selection(layer_filter.read(layer))
            if held is not None and held.zones:  # drawn for the panel: the groups of EXPLORING hold values
                held = replace(held, zones=())
                held = None if held.is_empty and held.mode.value != "classes" else held
            text = raster_filter.text(held)
            if text == followed:
                return
            if held is not None and held.mode.value != "classes":
                panel.set_selection(held)
            elif given is not None:  # its range alone goes: the band, the tools and the expression stay as they are
                panel.set_selection(replace(given, minimum=None, maximum=None))
            self._shown[key] = (text, panel.selection())
            self._said(layer)
        except RuntimeError:  # the raster, or the dock, is going
            logger.debug("The filter of a raster was not shown in EXPLORING", exc_info=True)
