# -*- coding: utf-8 -*-
"""The work area chip of the AGENT panel, on the row under the line, next to the mode and the effort (5.1.4).

It says which area the agent works in when a request names no place (``adapters/public_api/work_area.py``): the
data of the project, else the visible map, or the one the user chose here: the data of the project, the map, or one
layer. The choice is kept with the project; the tools that take an area (a service layer added, a copy, the
elevation, the population, OpenStreetMap, the imagery) read it after what the request names and before the cascade.

One line puts it on the row (``agent_panel.py``): ``install(self, under)``. It keeps its own look from the color tokens
of the plugin theme (``ui/styles/mockup_design.py``), as the mode does, and follows the project by itself.
"""
from __future__ import annotations

from typing import List, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSize, Qt, QTimer
from qgis.PyQt.QtWidgets import QMenu, QSizePolicy, QToolButton

try:
    from qgis.PyQt.QtGui import QActionGroup  # Qt 6
except ImportError:
    from qgis.PyQt.QtWidgets import QActionGroup  # Qt 5

from ...core.agent import work_area as rules
from ..styles.mockup_design import plugin_is_dark, tokens
from .agent_thread import plain_tooltip

CHIP_HEIGHT = 30  # as the mode chip, next to it
SETTLE_MS = 300  # a burst of layers loading is read once, after it
NAME_CHARS = 24  # a layer name longer than this is cut in the chip (the tooltip says all of it)
EDGES = 18  # the padding and the border of the chip, on both sides: its width is that of its words plus these


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentAreaChip", text)


class AreaChip(QToolButton):
    """A chip with the area in force and a menu to change it."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("toolButton_agent_area")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.setMinimumHeight(CHIP_HEIGHT)
        # Its width is what the row has left, as the destination beside it (``install``): a size it asked for would be
        # taken from the buttons of the row in a narrow dock. Its sheet bounds it, from a few letters to its words.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._full = ""  # the text of the chip before it is cut to the room it has
        self._sheet = ""
        self._connected = False
        self._made = []
        self._stale = False
        self._watched = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(SETTLE_MS)
        self._timer.timeout.connect(self.refresh)
        self._menu = QMenu(self)
        self._menu.setObjectName("menu_agent_area")
        self._menu.aboutToShow.connect(self._fill_menu)
        self.setMenu(self._menu)
        self._restyle()
        self.refresh()
        self._follow_project()

    # --- what it says ---------------------------------------------------------------------------------------------

    def state(self) -> Tuple[str, str, bool]:
        """``(kind, name, chosen)`` of the area in force now: ``kind`` a rung of the cascade (``given`` for a layer
        chosen), ``name`` the layer when there is one, ``chosen`` when the user picked it; ``('', '', False)`` when no
        area can be taken (no data, no map)."""
        from ...adapters.public_api import work_area
        try:
            found = work_area.resolve()
        except (ValueError, RuntimeError):  # no area to take now (no data, no map), or a project closing
            return "", "", False
        except Exception:  # a project that cannot be read: the chip says none, the panel that holds it still draws
            import logging
            logging.getLogger(__name__).debug("Agent: the work area could not be read for the chip", exc_info=True)
            return "", "", False
        name = found.label[len("layer '"):-1] if found.kind == rules.GIVEN and found.label.startswith("layer '") else ""
        return found.kind, name, found.chosen

    def _words(self, kind: str, name: str) -> Tuple[str, str]:
        """``(short, long)``: the area for the chip, and for the tooltip."""
        if kind == rules.GIVEN and name:
            return name if len(name) <= NAME_CHARS else name[:NAME_CHARS - 1] + "…", _tr("the layer '{0}'").format(name)
        if kind == rules.PROJECT:
            return _tr("Project"), _tr("the data of the project")
        if kind == rules.VIEW:
            return _tr("Map"), _tr("the visible map")
        return _tr("None"), _tr("none yet: the project holds no data and the map shows nothing")

    def refresh(self) -> None:
        """Say the area in force now (read again when the project changes; a chip nobody sees waits to be shown)."""
        if not self.isVisible() and self._full:
            self._stale = True
            return
        self._stale = False
        kind, name, chosen = self.state()
        short, _long = self._words(kind, name)
        self._full = _tr("Area: {0}").format(short)
        self._restyle()  # the widest it may be: its words
        self._fit_text()
        if self.property("fm_chosen") != bool(chosen):
            self.setProperty("fm_chosen", bool(chosen))
            self.style().unpolish(self)  # the border of a choice is a rule on the property
            self.style().polish(self)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        if self._stale:
            self.refresh()

    def event(self, event) -> bool:  # noqa: N802 - Qt name
        if event.type() == QEvent.Type.ToolTip:
            # Read when it is wanted: the extent of every layer is not asked at each change of the project.
            kind, name, chosen = self.state()
            short, long = self._words(kind, name)
            how = _tr("{0} (chosen)") if chosen else _tr("{0} (automatic)")
            self.setToolTip(plain_tooltip(_tr("Work area of the agent: {0}.\nIt is where the agent adds or copies data when "
                                              "the request names no place. Click to change it.").format(how.format(long))))
        return super().event(event)

    # --- the menu --------------------------------------------------------------------------------------------------

    def _fill_menu(self) -> None:
        from ...adapters.public_api import work_area
        menu = self._menu
        for old in self._made:  # what the last opening made: menu.clear() leaves the group and the submenu alive
            old.deleteLater()
        self._made = []
        menu.clear()
        kind, value = rules.parse_choice(work_area.choice())
        group = QActionGroup(menu)
        group.setExclusive(True)
        self._made.append(group)

        def add(title: str, chosen: bool, kind_: str, value_: str = "", parent=None) -> None:
            action = (parent or menu).addAction(title.replace("&", "&&"))  # a name is no shortcut
            action.setCheckable(True)
            action.setChecked(chosen)
            group.addAction(action)
            action.triggered.connect(lambda _checked=False, k=kind_, v=value_: self._choose(k, v))

        add(_tr("Automatic (the project, else the map)"), kind == rules.CHOSEN_AUTO, rules.CHOSEN_AUTO)
        add(_tr("Data of the project"), kind == rules.CHOSEN_PROJECT, rules.CHOSEN_PROJECT)
        add(_tr("Visible map"), kind == rules.CHOSEN_VIEW, rules.CHOSEN_VIEW)
        layers: List[Tuple[str, str]] = work_area.layer_choices(chosen=value if kind == rules.CHOSEN_LAYER else "")
        submenu = menu.addMenu(_tr("A layer of the project"))
        self._made.append(submenu)
        if not layers:
            submenu.addAction(_tr("No layer has an extent here")).setEnabled(False)
        for layer_id, name in layers:
            add(name, kind == rules.CHOSEN_LAYER and value == layer_id, rules.CHOSEN_LAYER, layer_id, submenu)

    def _choose(self, kind: str, value: str = "") -> None:
        from ...adapters.public_api import work_area
        work_area.set_choice(kind, value)
        self.refresh()

    # --- it follows the project ------------------------------------------------------------------------------------

    def _follow_project(self) -> None:
        if self._connected:
            return
        try:
            from qgis.core import QgsProject
            project = QgsProject.instance()
            for signal in (project.layersRemoved, project.readProject, project.cleared):
                signal.connect(self._later)
            project.layersAdded.connect(self._watch)
            self._watch(list(project.mapLayers().values()))
            self._connected = True
        except Exception:  # no project here (a test of the widget alone): the chip says it when it is opened
            self._connected = False

    def _watch(self, layers) -> None:
        """A layer added changes the area now and again when it is copied or cut (its source or its filter changes)."""
        for layer in layers:
            try:
                if layer.id() not in self._watched:
                    self._watched.add(layer.id())
                    layer.dataSourceChanged.connect(self._later)
                    if hasattr(layer, "subsetStringChanged"):
                        layer.subsetStringChanged.connect(self._later)
            except (RuntimeError, AttributeError):
                continue
        self._later()

    def _later(self, *_args) -> None:
        self._timer.start()

    # --- its look ---------------------------------------------------------------------------------------------------

    def _restyle(self) -> None:
        palette = tokens(bool(plugin_is_dark(self)))
        # The bounds of the width are in the sheet: a sheet sets them again each time the chip is polished.
        widest = self.fontMetrics().horizontalAdvance(self._full) + 8 if self._full else 4000
        sheet = (
            f"QToolButton#toolButton_agent_area {{ min-width: {CHIP_HEIGHT - EDGES}px; max-width: {widest}px;"
            f" min-height: {CHIP_HEIGHT}px;"
            f" max-height: {CHIP_HEIGHT}px; padding: 0 8px; font-size: 12px; font-weight: 500;"
            f" color: {palette['fm_text']}; border: 1px solid {palette['fm_group_border']}; border-radius: 6px;"
            f" background: transparent; }}"
            f"QToolButton#toolButton_agent_area:hover {{ background: {palette['fm_hover']}; }}"
            f"QToolButton#toolButton_agent_area:focus {{ border-color: {palette['fm_accent']}; }}"
            f"QToolButton#toolButton_agent_area[fm_chosen=\"true\"] {{ border-color: {palette['fm_accent']}; }}"
            "QToolButton#toolButton_agent_area::menu-indicator { image: none; }")
        if sheet != self._sheet:
            self._sheet = sheet
            self.setStyleSheet(sheet)

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange, QEvent.Type.FontChange):
            # After the sheet of the panel is in place (and the font of its own, by which its widest is measured); a
            # same sheet is not set again.
            QTimer.singleShot(0, self._restyle)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._fit_text()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        if not self._full:
            return super().sizeHint()
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + 8 + EDGES, CHIP_HEIGHT)  # a little room

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(CHIP_HEIGHT, CHIP_HEIGHT)  # in a narrow row it shrinks to a few letters, never pushes the others out

    def _fit_text(self) -> None:
        room = max(0, self.width() - EDGES)
        text = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, room) if self.width() > 0 else self._full
        if text != self.text():
            self.setText(text)
        self.updateGeometry()


def install(panel, layout) -> AreaChip:
    """Put the chip in ``layout`` (the row under the line, after the mode and the effort, before the destination) and
    keep it as ``panel.area_chip``. It shares what the row has left with the destination, up to its words."""
    chip = AreaChip(panel)
    layout.addWidget(chip, 1)
    panel.area_chip = chip
    return chip
