# -*- coding: utf-8 -*-
"""The layouts of the panel offered by name: Classic, Hybrid, Separate panels (decided on 23/12/2026).

Plain Python, no Qt. A layout is several settings of ``APP.DOCKWIDGET`` and where the sections are: all in the
FilterMate dock, or every section that can leave it in panels of QGIS, as « Take every section out of FilterMate »
puts them (ui/layout/section_panels.py, ``detach_all``; EXPLORING always stays in the dock).

* Classic: the sections in the dock, one row of tabs, one bar of buttons under them (the default of a new install).
* Hybrid: the same dock, each section with its own buttons in its margin, as EXPLORING (``ACTION_BAR_POSITION`` =
  ``sections``).
* Separate panels: every section that can leave the dock in a panel of QGIS, each with its own buttons, the panels
  sized by FilterMate.

``APP.DOCKWIDGET.LAYOUT_PRESET`` names the one the settings and the sections make now, ``custom`` when they make
none. It is what they make, not a wish: a section taken out by hand, a bar put at the top, and the layout is
``custom``; the settings put back as a layout has them, and it is that layout again. The values outside the layouts
(the bar at the top or on a side, the rails of chips, the headers one above the other, the rows packed at the top,
the heights left as set) are still read; the interface no longer offers them by name.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping

PATH = "APP.DOCKWIDGET.LAYOUT_PRESET"
ACTION_BAR = "APP.DOCKWIDGET.ACTION_BAR_POSITION"
SECTION_HEADERS = "APP.DOCKWIDGET.SECTION_HEADERS"
SECTION_HEIGHT = "APP.DOCKWIDGET.SECTION_HEIGHT"
PANEL_SIZING = "APP.DOCKWIDGET.PANEL_SIZING"

CLASSIC, HYBRID, PANELS, CUSTOM = "classic", "hybrid", "panels", "custom"
PRESETS = (CLASSIC, HYBRID, PANELS)
CHOICES = (*PRESETS, CUSTOM)

# Where the sections are (the words of core/agent/setup_wizard.py): all in the dock, every one that can leave it
# apart, some of each. "" when none can move (no panel of QGIS can take one): where they are then is no choice.
IN_DOCK, IN_PANELS, AS_NOW = "dock", "panels", "as_now"

# The settings each layout sets. PANEL_SIZING is no part of a layout in the dock: the dock in one piece is never
# resized, whatever it says.
SETTINGS: Dict[str, Dict[str, str]] = {
    CLASSIC: {ACTION_BAR: "bottom", SECTION_HEADERS: "rail", SECTION_HEIGHT: "fill"},
    HYBRID: {ACTION_BAR: "sections", SECTION_HEADERS: "rail", SECTION_HEIGHT: "fill"},
    PANELS: {ACTION_BAR: "sections", SECTION_HEADERS: "rail", SECTION_HEIGHT: "fill", PANEL_SIZING: "auto"},
}
PLACES: Dict[str, str] = {CLASSIC: IN_DOCK, HYBRID: IN_DOCK, PANELS: IN_PANELS}
# What a setting reads as when the configuration does not hold it (config.default.json): a configuration from
# before the rails, the height of the rows or the sizing of panels is in a layout as much as a new one.
DEFAULTS: Dict[str, str] = {ACTION_BAR: "bottom", SECTION_HEADERS: "rail", SECTION_HEIGHT: "fill",
                            PANEL_SIZING: "auto"}
PATHS = tuple(DEFAULTS)


def _read(values: Mapping[str, Any], path: str) -> str:
    """The value of ``path`` as the panel reads it: text, any case, its default when absent or not text."""
    value = values.get(path)
    if isinstance(value, str) and value.strip():
        return value.strip().lower()
    return DEFAULTS[path]


def preset_of(values: Mapping[str, Any], place: str) -> str:
    """The layout that ``values`` (``{path: value}``, the settings as config.json holds them) and ``place`` (where
    the sections are: ``IN_DOCK``, ``IN_PANELS``, ``AS_NOW``, or "" when none can move) make; ``CUSTOM`` when they
    make none."""
    if place == AS_NOW:
        return CUSTOM
    for name in PRESETS:
        if place and PLACES[name] != place:
            continue
        if not place and PLACES[name] != IN_DOCK:  # none can move: no section is apart, a layout in the dock
            continue
        if all(_read(values, path) == value for path, value in SETTINGS[name].items()):
            return name
    return CUSTOM


def read_preset(value: Any) -> str:
    """The value of ``LAYOUT_PRESET`` as a name of ``CHOICES``: ``CUSTOM`` for anything else."""
    text = value.strip().lower() if isinstance(value, str) else ""
    return text if text in CHOICES else CUSTOM


def changes_for(name: str, values: Mapping[str, Any]) -> Dict[str, str]:
    """The settings that choosing ``name`` changes: ``{path: value}``, only those that do not read so already, and
    ``LAYOUT_PRESET`` itself. Nothing for ``CUSTOM``, which is no layout to put."""
    if name not in PRESETS:
        return {}
    wanted = {path: value for path, value in SETTINGS[name].items() if _read(values, path) != value}
    if values.get(PATH) != name:
        wanted[PATH] = name
    return wanted
