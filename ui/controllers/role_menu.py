# -*- coding: utf-8 -*-
"""« Role ▸ Explore · Filter · Read » in the menu of a custom panel.

Lot 3 of the proposal of 21/12/2026 (docs/superpowers/specs/2026-12-21-panneaux-roles-tableau-de-bord-widgets-design.md,
§ 1 and decision 2): with « Placement ▸ » (ui/controllers/placement_menu.py), in the place of « Move to the top /
bottom » and of « Open with FILTERING » / « Place above FILTERING ». The role the panel has (``core/modules/roles.py``)
is checked, and checked does nothing. A role that cannot be chosen is greyed, and its entry says why. « Explore » puts
a panel that only reads above FILTERING, « Read » takes it away from FILTERING when that link alone made it explore
(``roles.offers``); « Filter » is never written, it comes from the layers ticked in a spatial filter. Out of the dock
(the panels window, a panel of QGIS), an entry that would write waits for the panel to come back to it, and says so.
"""
from __future__ import annotations

from typing import Any, Optional

from qgis.PyQt.QtCore import QCoreApplication

try:
    from qgis.PyQt.QtGui import QActionGroup  # Qt 6
except ImportError:
    from qgis.PyQt.QtWidgets import QActionGroup  # Qt 5

from ...adapters.modules import store
from ...core.modules import roles


def _tr(text: str) -> str:
    return QCoreApplication.translate("Modules", text)


def names() -> dict:
    """The three roles in the words of the user."""
    return {roles.EXPLORE: _tr("Explore"), roles.FILTER: _tr("Filter"), roles.READ: _tr("Read")}


def reasons() -> dict:
    """Why a role cannot be chosen, with what to do in the panel: the text of its greyed entry."""
    return {
        roles.UNTICK: _tr("Explore: untick the layers of its spatial filter"),
        roles.NO_ROW: _tr("Explore: FILTERING does not open under a panel in this dock"),
        roles.NO_SPATIAL: _tr("Filter: add a spatial filter and tick its layers"),
        roles.NO_TARGETS: _tr("Filter: tick the layers of its spatial filter"),
        roles.FILTERS: _tr("Read: it filters other layers"),
        roles.CHOOSES: _tr("Read: one of its widgets chooses features"),
    }


def back_first(entry: str) -> str:
    """« Explore: bring it back to the dock first »: the text of the entry ``entry`` of a panel out of the dock (the
    panels window, a panel of QGIS), which waits for it to come back. A tip alone was read by nobody (audit of
    23/12/2026, B6)."""
    said = _tr("{entry}: bring it back to the dock first")
    if isinstance(said, str) and "{entry}" in said:
        return said.replace("{entry}", entry)
    return QCoreApplication.translate("SectionPanels", "Bring back to the dock")


def fill(panels: Any, menu: Any, module_id: str) -> Optional[Any]:
    """« Role ▸ » for the panel ``module_id`` of ``panels`` (a ``ModulesController``), added to ``menu``.

    Args:
        panels: The controller of the panels: what it writes, and where a refusal is said.
        menu: The menu of the panel.
        module_id: The panel.

    Returns:
        The submenu, or None for a panel the project no longer has.
    """
    modules = panels.modules()
    module = next((item for item in modules if item["id"] == module_id), None)
    if module is None:
        return None
    submenu = menu.addMenu(_tr("Role"))
    submenu.setObjectName("menu_panel_roles")
    submenu.menuAction().setObjectName("action_panel_roles")
    submenu.setToolTipsVisible(True)
    group = QActionGroup(submenu)
    group.setExclusive(True)
    current, words, why_words = roles.role(module), names(), reasons()
    possible = store.writable() and not panels.working()
    apart = panels.out_of_dock(module_id)
    for role, does, why in roles.offers(modules, module_id, panels._has_filtering()):
        text = why_words[why] if why else words[role]
        action = submenu.addAction(text)
        action.setObjectName("action_panel_role_" + role)
        action.setCheckable(True)
        action.setChecked(role == current)
        action.setActionGroup(group)
        back = apart and not why and does != roles.STAY  # it would come back to the dock: the entry says so first
        action.setEnabled(not why and not back and possible)
        if why:
            action.setToolTip(text)
        elif back:
            action.setText(back_first(words[role]))
            action.setToolTip(action.text())
        if action.isEnabled():  # Qt 5 says « triggered » of a greyed entry asked by code: it does nothing then
            action.triggered.connect(lambda _checked=False, does=does: _choose(panels, module_id, does))
    return submenu


def _choose(panels: Any, module_id: str, does: str) -> None:
    """What an entry of « Role ▸ » does, its refusal said where the panel says its errors (``_ask_mate``)."""
    if does == roles.ABOVE:
        panels._ask_mate(module_id, lambda: panels.above_filtering(module_id))
    elif does == roles.ALONE:
        panels._ask_mate(module_id, lambda: panels.set_mate(module_id))
