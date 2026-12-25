# -*- coding: utf-8 -*-
"""The layout of the panel by name (core/domain/layout_presets.py): the one there is, written in
``APP.DOCKWIDGET.LAYOUT_PRESET``, and the one chosen, put in place.

The name follows what is there, never a wish: after a setting changed (the configuration tree, the agent, the
setup), after a section left the dock or came back (ui/layout/section_panels.py), when the panels of the last time
are back. A section taken out by hand makes it ``custom``; put back, it is the layout it was again (the tour, which
takes every section out and puts them back, leaves the name as it found it).

A layout chosen (the configuration tree, the agent) sets its settings and then moves the sections, after the edit
that chose it and not inside it: CONFIGURATION leaves the dock with Separate panels, the tree that holds the editor
with it.

The settings of the layouts (``TREE_KEYS``) show in the configuration tree only while the layout is ``custom``: the
values outside the three layouts are still read, the interface no longer offers them (decided on 23/12/2026).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

from ...core.domain import layout_presets as presets

logger = logging.getLogger("FilterMate")

# The rows of APP.DOCKWIDGET shown only with a custom layout.
TREE_KEYS = frozenset({"ACTION_BAR_POSITION", "ACTION_BAR_VERTICAL_ALIGNMENT", "SECTION_HEADERS", "SECTION_HEIGHT",
                       "PANEL_SIZING"})
_SECTION = ("APP", "DOCKWIDGET")

# The panel is writing the name itself (an edit of the tree like any other): no choice to put in place.
_naming = False
# A layout is being put in place: its settings and its sections change one after the other, the name waits.
_putting = False


def _tr(text: str) -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("SetupWizard", text)


def words() -> Dict[str, Tuple[str, str]]:
    """Each layout as it is offered: ``(its name, what it is)``. The setup and « Layout ▸ », in the list of the row of
    tabs, say the same (their drawings: ui/widgets/layout_icons.py)."""
    return {
        presets.CLASSIC: (_tr("Classic"),
                          _tr("The default: one panel, where a click on a tab opens two sections; the buttons in one bar "
                              "under them.")),
        presets.HYBRID: (_tr("Hybrid"),
                         _tr("The same panel; each section has its own buttons in its margin, as EXPLORING.")),
        presets.PANELS: (_tr("Separate panels"),
                         _tr("AGENT in its own panel, FILTERING, EXPORTING and CONFIGURATION together in another one, "
                             "beside the map or floating, each with its own buttons; EXPLORING stays in FilterMate. On "
                             "a small screen, AGENT is one of their tabs.")),
    }


def naming() -> bool:
    """The edit of ``LAYOUT_PRESET`` running now is the panel naming the layout, not a choice."""
    return _naming


def values_of(config_data: Any) -> Dict[str, Any]:
    """The settings of the layouts and the name, as the configuration holds them (a wrapped leaf read as its value);
    a setting it does not hold is left out."""
    from ...core.agent.settings_reference import leaf_values
    return leaf_values(config_data if isinstance(config_data, dict) else {}, (*presets.PATHS, presets.PATH))


def chosen(config_data: Any) -> str:
    """The name ``LAYOUT_PRESET`` holds: one of ``presets.CHOICES``, ``custom`` for anything else."""
    return presets.read_preset(values_of(config_data).get(presets.PATH))


def place_of(panels: Any) -> str:
    """Where the sections are: all in the dock (``IN_DOCK``), every one that can leave it apart (``IN_PANELS``),
    some of each (``AS_NOW``); "" when none can move. The panels window is no layout: what it holds counts as in the
    dock."""
    if panels is None:
        return ""
    try:
        from .section_panels import DETACHABLE
        in_window = getattr(panels, "in_window", lambda _key: False)
        apart = [key for key in panels.detached() if not in_window(key)]
        movable = any(panels.can_detach(key) for key in DETACHABLE)
    except Exception:
        logger.debug("Layout: the panels of the sections were not read", exc_info=True)
        return ""
    if not apart:
        return presets.IN_DOCK if movable else ""
    return presets.AS_NOW if movable else presets.IN_PANELS


def preset_now(dock: Any) -> str:
    """The layout the settings and the sections of ``dock`` make now."""
    return presets.preset_of(values_of(getattr(dock, "CONFIG_DATA", None)), place_of(getattr(dock, "_fm_panels", None)))


def refresh(dock: Any) -> Optional[str]:
    """Write the name of the layout there is, when another one is written; the name written, None otherwise (it
    was already, a layout is being put in place, or the panel is not ready)."""
    global _naming
    if _putting or _naming:
        return None
    data = getattr(dock, "CONFIG_DATA", None)
    manager = getattr(dock, "_config_model_manager", None)
    if not isinstance(data, dict) or manager is None or not getattr(dock, "widgets_initialized", False):
        return None
    name = preset_now(dock)
    written = None
    if values_of(data).get(presets.PATH) != name:
        _naming = True
        try:
            manager.apply_settings({presets.PATH: name})
            written = name
        except RuntimeError as exc:  # not ready, or the configuration put back: named at the next change
            logger.debug(f"Layout not named: {exc}")
        finally:
            _naming = False
    hide_in_tree(dock)
    return written


def refresh_soon(dock: Any) -> None:
    """``refresh`` once the event loop is back: the changes of a move or of an edit come together."""
    if dock is None or getattr(dock, "_fm_layout_naming_soon", False):
        return
    try:
        from qgis.PyQt.QtCore import QTimer
    except ImportError:
        return

    def run() -> None:
        try:
            dock._fm_layout_naming_soon = False
            refresh(dock)
        except Exception:  # the dock went away meanwhile
            logger.debug("Layout not named", exc_info=True)

    dock._fm_layout_naming_soon = True
    QTimer.singleShot(0, run)


def put(dock: Any, name: str) -> Optional[str]:
    """Put the layout ``name`` in place: its settings, then the sections where it has them; the name written then
    (the layout there is: Hybrid when Separate panels has no section that can leave the dock). Separate panels chosen
    where the sections are already apart puts AGENT with them when their column is too short. ``custom`` is no
    layout to put: the name is written again as it is."""
    global _putting
    if name in presets.PRESETS:
        values = values_of(getattr(dock, "CONFIG_DATA", None))
        settings = {path: value for path, value in presets.changes_for(name, values).items() if path != presets.PATH}
        _putting = True
        try:
            if settings:
                dock._config_model_manager.apply_settings(settings)
            panels = getattr(dock, "_fm_panels", None)
            place, wanted = place_of(panels), presets.PLACES[name]
            if place and place != wanted:
                if wanted == presets.IN_PANELS:
                    panels.detach_all()
                else:  # the panels window stays: it is no layout
                    panels.attach_all(window=False)
            elif wanted == presets.IN_PANELS and place == wanted:  # asked again: as it lays them out now
                panels.stack_short()
        except Exception:
            logger.exception(f"The layout {name} could not be put in place")
        finally:
            _putting = False
    return refresh(dock)


def put_soon(dock: Any, name: str) -> None:
    """``put`` once the edit that chose ``name`` is over."""
    try:
        from qgis.PyQt.QtCore import QTimer
    except ImportError:
        return

    def run() -> None:
        try:
            put(dock, name)
        except Exception:
            logger.debug("Layout not put in place", exc_info=True)

    QTimer.singleShot(0, run)


# --- the rows of the configuration tree ------------------------------------------------------------------------------


def _json_key(item: Any) -> str:
    from qgis.PyQt.QtCore import Qt
    original = item.data(Qt.ItemDataRole.UserRole)  # a section shown under its _display_name keeps its key here
    return original if isinstance(original, str) else str(item.data(Qt.ItemDataRole.DisplayRole) or "")


def _section_item(model: Any) -> Any:
    item = model.invisibleRootItem()
    for key in _SECTION:
        item = next((item.child(row, 0) for row in range(item.rowCount())
                     if item.child(row, 0) is not None and _json_key(item.child(row, 0)) == key), None)
        if item is None:
            return None
    return item


def hide_rows(view: Any, config_data: Any) -> None:
    """Show the rows of ``TREE_KEYS`` in ``view`` (the configuration tree) only while the layout is ``custom``."""
    from qgis.PyQt.QtWidgets import QTreeView
    model = QTreeView.model(view)  # the view keeps an attribute ``model`` that hides the method
    if model is None or not hasattr(model, "invisibleRootItem"):
        return
    section = _section_item(model)
    if section is None:
        return
    hidden = chosen(config_data) != presets.CUSTOM
    for row in range(section.rowCount()):
        key_item = section.child(row, 0)
        if key_item is not None and _json_key(key_item) in TREE_KEYS:
            view.setRowHidden(row, section.index(), hidden)


def hide_in_tree(dock: Any) -> None:
    """``hide_rows`` in the configuration tree of ``dock``, when it has one."""
    view = getattr(dock, "config_view", None)
    hider = getattr(view, "hide_rows", None)
    if callable(hider):
        try:
            hider()
        except RuntimeError:  # the tree went away
            pass


def install(dock: Any) -> None:
    """The configuration tree of ``dock`` hides the rows of ``TREE_KEYS`` with each model it is given."""
    view = getattr(dock, "config_view", None)
    if view is None:
        return
    view.row_hider = lambda tree, dock=dock: hide_rows(tree, getattr(dock, "CONFIG_DATA", None))
    hide_in_tree(dock)
