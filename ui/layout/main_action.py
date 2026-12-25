# -*- coding: utf-8 -*-
"""The bar of actions with its main button: Filter, written and in colour at the left, the others at the right.

With the row of tabs (ui/layout/duo_view.py) the dock shows one thing at a time, and the bar says what it does:
Filter, or Export while EXPORTING is open; Undo, Redo, Compare and Unfilter stay beside it. In a vertical bar, or with
the sections listed another way, the buttons are the icons they were, evenly spread.

The button that does not serve keeps no width rather than being hidden: other code reads which buttons are hidden to
know which sections are turned off (ui/layout/section_bars.py).
"""
from __future__ import annotations

import logging
from typing import Any, List

from qgis.PyQt.QtCore import QCoreApplication, QSize, Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QHBoxLayout, QSizePolicy, QSpacerItem

from .section_bars import ACTION_ORDER

logger = logging.getLogger("FilterMate")
MAIN = "fm_main"  # "on" for the written button, "away" for the one that does not serve
IDLE = "idle"  # MAIN of the written button with nothing to act on: written still, without its colour
FILTER, EXPORT = "pushButton_action_filter", "pushButton_action_export"
BESIDE = ("pushButton_action_undo_filter", "pushButton_action_redo_filter", "pushButton_action_compare",
          "pushButton_action_unfilter")
LEAST_WIDTH = 116
GAP = 6  # px between two buttons: a bar built again on another side comes back without any
SPACING = "fm_spacing"  # the spacing the bar had before its main button
ICONS = {FILTER: "filter", EXPORT: "export"}


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def nothing_to_filter() -> bool:
    """The project has no layer a filter could be for: none at all, or web maps alone. False when it cannot be read."""
    try:
        from qgis.core import QgsProject
        from ...adapters.qgis.point_cloud_capability import is_non_analysis_raster, layer_kind_by_class
        from ...filtermate_core.domain.layer_kind import LayerKind
        for layer in QgsProject.instance().mapLayers().values():
            kind = layer_kind_by_class(layer)
            if kind in (LayerKind.VECTOR, LayerKind.POINT_CLOUD) or (
                    kind is LayerKind.RASTER and not is_non_analysis_raster(layer)):
                return False
        return True
    except Exception:  # outside QGIS, or a layer deleted meanwhile: Filter as it always was
        logger.debug("The layers of the project were not read", exc_info=True)
        return False


def has_main(layout: Any) -> bool:
    return any(_role(layout.itemAt(index).widget()) for index in range(layout.count()))


def _role(widget: Any) -> str:
    return str(widget.property(MAIN) or "") if widget is not None else ""


def arrange(layout: Any) -> None:
    """The main button at the left, the room left, then the others in the order of ``BESIDE``."""
    widgets: List[Any] = []
    while layout.count():
        widget = layout.takeAt(0).widget()
        if widget is not None:
            widgets.append(widget)

    def rank(widget):
        name = widget.objectName()
        return BESIDE.index(name) if name in BESIDE else len(BESIDE)

    for widget in [item for item in widgets if _role(item)]:
        layout.addWidget(widget)
    if layout.property(SPACING) is None:
        layout.setProperty(SPACING, layout.spacing())
    layout.setSpacing(GAP)
    layout.addSpacerItem(QSpacerItem(8, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum))
    for widget in sorted((item for item in widgets if not _role(item)), key=rank):
        layout.addWidget(widget)


class MainAction:
    """Dresses the buttons of the one bar of ``manager`` (``ActionBarManager``)."""

    def __init__(self, manager: Any) -> None:
        self._manager = manager
        self._dock = manager.dockwidget
        self._state: Any = None

    def _wanted(self) -> bool:
        sections = getattr(self._dock, "_fm_sections", None)
        view = getattr(sections, "view", None)
        return bool(view is not None and view.on and self._manager.get_position() in ("top", "bottom"))

    def sync(self, again: bool = False) -> None:
        """The written button is the one that serves. ``again``: sizes or icons were set anew by other code."""
        dock, on = self._dock, self._wanted()
        filtering, export = getattr(dock, FILTER, None), getattr(dock, EXPORT, None)
        if filtering is None or (not on and not self._state):
            return
        sections = getattr(dock, "_fm_sections", None)
        exporting = on and sections.bottom_key() == "exporting" and not sections._open_in_stack("agent")
        one_bar = getattr(dock, "frame_actions", None)
        layout = one_bar.layout() if one_bar is not None else None
        inside = [button for button in (filtering, export) if button is not None and layout is not None
                  and layout.indexOf(button) >= 0]  # a section in its own panel took its buttons there
        dark = bool(getattr(getattr(dock, "_icon_manager", None), "is_dark_mode", False))
        # « No layer to export », says the band above: Export does not call for a click in its colour (A13). Nor does
        # Filter in a project without a layer to filter (``DuoView`` asks again when layers come or go)
        idle = on and (bool(getattr(getattr(sections.view, "export_band", None), "empty", False)) if exporting
                       else nothing_to_filter())
        state = (on, exporting, idle, tuple(button.objectName() for button in inside), dark) if on else None
        if state == self._state and not again:
            return
        self._state = state
        for button, serves in ((filtering, not exporting), (export, exporting)):
            if button is not None:
                self._dress(button, "" if not on or button not in inside else "away" if not serves
                            else IDLE if idle else "on", dark)
        if isinstance(layout, QHBoxLayout):
            if on:
                arrange(layout)
            else:
                self._as_before(layout)

    def _dress(self, button: Any, role: str, dark: bool) -> None:
        height, size = self._manager._get_button_height(), self._manager._get_icon_size()
        name, written = button.objectName(), role in ("on", IDLE)
        if _role(button) != role:
            button.setProperty(MAIN, role)
            button.style().unpolish(button)
            button.style().polish(button)
        if written:
            from ..styles.mockup_design import content_font
            button.setFont(content_font(self._dock))  # as the tabs: the form writes Filter in 12 points
        button.setText({FILTER: _tr("Filter"), EXPORT: _tr("Export")}[name] if written else "")
        button.setIconSize(QSize(size, size) if not written else QSize(16, 16))
        button.setLayoutDirection(self._dock.layoutDirection())  # the form has Export the other way round
        from ..styles.mockup_design import render_icon, tokens
        colors = tokens(dark)
        icon = render_icon(ICONS[name], dark, colors[{"on": "fm_accent_text", IDLE: "fm_text_muted"}[role]]
                           if written else None)
        if icon is not None:
            icon = QIcon(icon)  # the one given is kept for the next who asks: not changed here
            if written:
                off = render_icon(ICONS[name], dark, colors["fm_text_disabled"])
                icon.addPixmap(off.pixmap(QSize(32, 32)), QIcon.Mode.Disabled)
            button.setIcon(icon)
        if written:
            text = button.fontMetrics().horizontalAdvance(button.text())
            button.setFixedSize(max(LEAST_WIDTH, text + 16 + 44), height)
        elif role == "away":
            button.setFixedSize(0, height)
        else:
            button.setFixedSize(height, height)

    @staticmethod
    def _as_before(layout: Any) -> None:
        """The icons in the order of the bar, evenly spread."""
        widgets = [layout.itemAt(index).widget() for index in range(layout.count())]
        order = {name: rank for rank, name in enumerate(ACTION_ORDER)}
        while layout.count():
            layout.takeAt(0)
        for widget in sorted((item for item in widgets if item is not None),
                             key=lambda item: order.get(item.objectName(), len(order))):
            layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        before = layout.property(SPACING)
        if before is not None:
            layout.setSpacing(int(before))
            layout.setProperty(SPACING, None)
        from .action_bar_manager import even_action_spacing
        even_action_spacing(layout)
