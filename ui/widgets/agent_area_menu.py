# -*- coding: utf-8 -*-
"""The work area submenu of the button "⋯" of the AGENT panel (5.1.4; it replaces a chip on the row under the line).

It says which area the agent works in when a request names no place (``adapters/public_api/work_area.py``): the data
of the project, else the visible map, or the one the user chose here: the data of the project, the map, or one layer.
The choice is kept with the project; the tools that take an area (a service layer added, a copy, the elevation, the
population, OpenStreetMap, the imagery) read it after what the request names and before the cascade.

Automatic is the default and needs no place on the row: the title of the submenu says what it resolves to now. The
entries are made again each time the submenu opens, so it follows the project (layers added or removed, another
project) by itself. The panel puts it in the menu with ``AreaMenu(parent_menu)`` and calls ``refresh_title`` when the
parent menu opens.
"""
from __future__ import annotations

from typing import List, Tuple

from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtWidgets import QMenu

try:
    from qgis.PyQt.QtGui import QActionGroup  # Qt 6
except ImportError:
    from qgis.PyQt.QtWidgets import QActionGroup  # Qt 5

from ...core.agent import work_area as rules

NAME_CHARS = 24  # a layer name longer than this is cut in the title of the submenu


def _tr(text: str) -> str:
    # The context of the 5.1.4 chip: the strings it had are the ones of the menu, translated in the 34 catalogs.
    return QCoreApplication.translate("AgentAreaChip", text)


class AreaMenu(QMenu):
    """The submenu of the area in force: its title says it, its entries change it."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("menu_agent_area")
        self._made = []
        self.aboutToShow.connect(self._fill)
        # The area is read when the parent menu opens, not here: building the panel asks nothing of the project.
        self.setTitle(_tr("Area: {0}").format("\u2026"))

    # --- what it says ---------------------------------------------------------------------------------------------

    def state(self) -> Tuple[str, str, bool]:
        """``(kind, name, chosen)`` of the area in force now: ``kind`` a rung of the cascade (``given`` for a layer
        chosen), ``name`` the layer when there is one, ``chosen`` when the user picked it; ``('', '', False)`` when no
        area can be taken (no data, no map)."""
        from ...adapters.public_api import work_area
        try:
            found = work_area.resolve()
        except Exception:  # no data and no map (ValueError), no project here (RuntimeError, a project that is not one)
            return "", "", False
        name = found.label[len("layer '"):-1] if found.kind == rules.GIVEN and found.label.startswith("layer '") else ""
        return found.kind, name, found.chosen

    @staticmethod
    def _short(kind: str, name: str) -> str:
        """The area in a word: the layer (cut when long), ``Project``, ``Map`` or ``None``."""
        if kind == rules.GIVEN and name:
            return name if len(name) <= NAME_CHARS else name[:NAME_CHARS - 1] + "…"
        if kind == rules.PROJECT:
            return _tr("Project")
        if kind == rules.VIEW:
            return _tr("Map")
        return _tr("None")

    def refresh_title(self) -> None:
        """Say the area in force now, and that it is the automatic one when the user chose none (read when the parent
        menu opens: the extent of every layer is not asked at each change of the project)."""
        kind, name, chosen = self.state()
        short = self._short(kind, name)
        if not chosen:
            short = _tr("{0} (automatic)").format(short)
        self.setTitle(_tr("Area: {0}").format(short).replace("&", "&&"))  # a layer name is no shortcut

    # --- the entries -----------------------------------------------------------------------------------------------

    def _fill(self) -> None:
        from ...adapters.public_api import work_area
        for old in self._made:  # what the last opening made: clear() leaves the group and the submenu alive
            old.deleteLater()
        self._made = []
        self.clear()
        kind, value = rules.parse_choice(work_area.choice())
        group = QActionGroup(self)
        group.setExclusive(True)
        self._made.append(group)

        def add(title: str, chosen: bool, kind_: str, value_: str = "", parent=None) -> None:
            action = (parent or self).addAction(title.replace("&", "&&"))  # a name is no shortcut
            action.setCheckable(True)
            action.setChecked(chosen)
            group.addAction(action)
            action.triggered.connect(lambda _checked=False, k=kind_, v=value_: self._choose(k, v))

        add(_tr("Automatic (the project, else the map)"), kind == rules.CHOSEN_AUTO, rules.CHOSEN_AUTO)
        add(_tr("Data of the project"), kind == rules.CHOSEN_PROJECT, rules.CHOSEN_PROJECT)
        add(_tr("Visible map"), kind == rules.CHOSEN_VIEW, rules.CHOSEN_VIEW)
        layers: List[Tuple[str, str]] = work_area.layer_choices(chosen=value if kind == rules.CHOSEN_LAYER else "")
        submenu = self.addMenu(_tr("A layer of the project"))
        self._made.append(submenu)
        if not layers:
            submenu.addAction(_tr("No layer has an extent here")).setEnabled(False)
        for layer_id, name in layers:
            add(name, kind == rules.CHOSEN_LAYER and value == layer_id, rules.CHOSEN_LAYER, layer_id, submenu)

    def _choose(self, kind: str, value: str = "") -> None:
        from ...adapters.public_api import work_area
        work_area.set_choice(kind, value)
        self.refresh_title()
