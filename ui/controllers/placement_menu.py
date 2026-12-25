# -*- coding: utf-8 -*-
"""« Placement ▸ Alone · Above FILTERING · Duo · Dashboard » in the menu of a custom panel.

Lot 3 of the proposal of 21/12/2026 (docs/superpowers/specs/2026-12-21-panneaux-roles-tableau-de-bord-widgets-design.md,
§ 2, « Disposition ▸ »): where a panel opens, chosen in one gesture after it was made, with the drawn thumbnails of
the page « + » (ui/widgets/placement_icons.py). Named « Placement » because « Layout ▸ » already names the
presentation of its widgets (Groups · EXPLORING, Rows · FILTERING) in the bar of its session.

The placement the panel has (``roles.placement``) is checked; one that cannot be chosen is greyed, and its entry says
why (``roles.placements``), as a greyed role does: a tip alone was read by nobody, and a panel of the dashboard showed
three greyed placements without a word (audit of 23/12/2026, B6). Chosen, a placement does what the gesture it stands for does: « Opens with ▸ No other
panel », the removed « Open with FILTERING » (``above_filtering``), the dialog of a panel that opens with it, « Open
in the panels window ».
"""
from __future__ import annotations

from typing import Any, Optional

from qgis.PyQt.QtCore import QCoreApplication

try:
    from qgis.PyQt.QtGui import QActionGroup  # Qt 6
except ImportError:
    from qgis.PyQt.QtWidgets import QActionGroup  # Qt 5

from ...adapters.modules import store
from ...core.modules import model, roles
from ..widgets import placement_icons
from . import role_menu


def _tr(text: str) -> str:
    return QCoreApplication.translate("Modules", text)


def names() -> dict:
    """The four placements in the words of the user."""
    return {roles.ALONE: _tr("Alone"), roles.ABOVE: _tr("Above FILTERING"), roles.DUO: _tr("Duo"),
            roles.WINDOW: QCoreApplication.translate("SectionPanels", "Dashboard")}


def _why(why: str, placement: str = "") -> str:
    """Why the placement named ``placement`` cannot be chosen, with what to do first: the text of its greyed entry."""
    if why == roles.IN_WINDOW:  # what to do first: the entry of the same menu that does it
        return role_menu.back_first(placement)
    if why == roles.UNTICK:
        return _tr("Above FILTERING: untick the layers of its spatial filter")
    if why == roles.NO_ROW:
        return _tr("Above FILTERING: FILTERING does not open under a panel in this dock")
    return role_menu.reasons().get(why, "")


def _dark(panels: Any) -> bool:
    try:
        from ..styles.mockup_design import plugin_is_dark
        return bool(plugin_is_dark(panels._dock))
    except Exception:  # a drawing in the colours of the light dock is no reason for a menu to fail
        return False


def fill(panels: Any, menu: Any, module_id: str) -> Optional[Any]:
    """« Placement ▸ » for the panel ``module_id`` of ``panels`` (a ``ModulesController``), added to ``menu``.

    Args:
        panels: The controller of the panels.
        menu: The menu of the panel.
        module_id: The panel.

    Returns:
        The submenu, or None for a panel the project no longer has.
    """
    modules = panels.modules()
    if not any(item["id"] == module_id for item in modules):
        return None
    key = model.section_key(module_id)
    sections = getattr(panels._dock, "_fm_panels", None)
    windowed = bool(sections is not None and sections.in_window(key))
    submenu = menu.addMenu(_tr("Placement"))
    submenu.setObjectName("menu_panel_placement")
    submenu.menuAction().setObjectName("action_panel_placement")
    submenu.setToolTipsVisible(True)
    group = QActionGroup(submenu)
    group.setExclusive(True)
    current, words, dark = roles.placement(modules, module_id, windowed), names(), _dark(panels)
    possible, apart = store.writable() and not panels.working(), panels.out_of_dock(module_id)
    for place, why in roles.placements(modules, module_id, panels._has_filtering(), windowed):
        if apart and place != roles.WINDOW and not why:  # in a panel of QGIS: as in the window, back to the dock first
            why = roles.IN_WINDOW
        said = _why(why, words[place]) if why else ""
        # The placement the panel has keeps its name: checked, it says where the panel is, not what to do
        action = submenu.addAction(placement_icons.icon(place, dark), words[place] if place == current else
                                   said or words[place])
        action.setObjectName("action_panel_place_" + place)
        action.setCheckable(True)
        action.setChecked(place == current)
        action.setActionGroup(group)
        # The panels window takes a panel the dock can let go (not its last section), and there is one to go to
        movable = place != roles.WINDOW or windowed or (sections is not None and sections.can_detach(key))
        action.setEnabled(not why and possible and movable)
        if said:
            action.setToolTip(said)
        if action.isEnabled():  # Qt 5 says « triggered » of a greyed entry asked by code: it does nothing then
            action.triggered.connect(
                lambda _checked=False, place=place: _choose(panels, module_id, place, current))
    return submenu


def _choose(panels: Any, module_id: str, place: str, current: str) -> None:
    """What an entry of « Placement ▸ » does; nothing for the placement the panel has. A refusal is said where the
    panel says its errors (``_ask_mate``)."""
    if place == current:
        return
    if place == roles.ALONE:
        panels._ask_mate(module_id, lambda: panels.set_mate(module_id))
    elif place == roles.ABOVE:
        panels._ask_mate(module_id, lambda: panels.above_filtering(module_id))
    elif place == roles.DUO:  # its other half is made by the dialog, as « Opens with ▸ New panel below… » does
        panels.edit_module(mate=module_id)
    elif place == roles.WINDOW:
        sections = getattr(panels._dock, "_fm_panels", None)
        if sections is not None:
            sections.to_window(model.section_key(module_id))
