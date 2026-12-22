# -*- coding: utf-8 -*-
"""The menu of « + »: what to do with the active layer, one click away, then the paths of before (docs/superpowers/
specs/2026-12-22-creation-simplifiee-panneaux-design.md).

    Explore “Aménités”                       a panel above FILTERING with one list to choose a feature from,
                                              or the one the layer is explored in already
    Add “Choose” of “Aménités” to “Zones”    that list, in the panel open, when it has none on the layer
    ──────────────
    Panels proposed for the project…         the page of the duos (``ReadyDuos``)
    Empty panel…                             the dialog (``ModuleEditor``)
    Ask the agent
"""
from __future__ import annotations

import logging
from typing import Any, List, Optional

from qgis.PyQt.QtCore import QCoreApplication, QPoint
from qgis.PyQt.QtWidgets import QMenu

from ...core.modules import model
from ...core.modules.creation import explore_widget, exploration_panel, shown_field, unique_title
from ...core.modules.duos import AGENT, FILTERING
from ...core.modules.ready_duos import MOST_PICKED
from .widgets_driver import is_web_service

logger = logging.getLogger(__name__)

TEXTS = ("text", "string", "varchar", "char", "character varying", "nvarchar")  # the type names of text fields


def _tr(text: str) -> str:
    return QCoreApplication.translate("Modules", text)


def vector_layer(layer: Any) -> bool:
    """Whether ``layer`` is a layer of features (not a raster, nor a point cloud)."""
    if layer is None or not callable(getattr(layer, "fields", None)):
        return False
    try:
        from ...adapters.qgis.point_cloud_capability import is_point_cloud_layer, is_raster_layer
        return not is_raster_layer(layer) and not is_point_cloud_layer(layer)
    except (ImportError, AttributeError, RuntimeError, TypeError):
        return False


def key_of(layer: Any) -> str:
    """The unique key field of ``layer``, proved by reading it when it is small; "" without one."""
    try:
        from ...adapters.qgis.source_capability_probe import feature_count_or_none, stable_key_for_layer
        count = feature_count_or_none(layer)
        key = stable_key_for_layer(layer, scan=count is not None and 0 < count <= MOST_PICKED)
        return key.name if key.is_field else ""
    except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
        logger.debug("The key of a layer to explore was not read", exc_info=True)
        return ""


def _warn_text(text: str) -> None:
    from ...infrastructure.feedback import show_warning
    show_warning(text)


def layer_of(row: dict) -> Any:
    from ...adapters.modules.store import layer_of as found
    return found(row)


class CreateMenu:
    """The menu the « + » of the rail and of the row of tabs open, under the one clicked."""

    def __init__(self, panels: Any) -> None:
        self._panels = panels
        self._menu: Optional[QMenu] = None

    # --- the layer ----------------------------------------------------------------------------------

    def _layer(self) -> Any:
        return getattr(self._panels._dock, "current_layer", None)

    @staticmethod
    def _refusal(layer: Any) -> str:
        """Why nothing can be made of ``layer``, translated; "" when it can."""
        if not vector_layer(layer):
            return _tr("Choose a vector layer in QGIS")
        if is_web_service(layer):
            return _tr("The panels do not read a layer of a web service: make a local copy of it first.")
        return ""

    def _widget(self, layer: Any) -> dict:
        """The list of « Explore » for ``layer``: written with the field EXPLORING shows, chosen by its key."""
        fields = layer.fields()
        names = [field.name() for field in fields]
        texts = [field.name() for field in fields if str(field.typeName()).lower() in TEXTS]
        label = layer.displayField() if callable(getattr(layer, "displayField", None)) else ""
        key = key_of(layer)
        field = shown_field(self._panels._exploring_of(layer.id()), names, label if label in texts else "", texts,
                            key or (names[0] if names else ""))
        return explore_widget(layer.id(), field, key)

    @staticmethod
    def _same(layer: Any):
        return lambda row: row.get("layer_id") == layer.id() or layer_of(row) is layer

    # --- the menu ----------------------------------------------------------------------------------

    def build(self, menu: QMenu) -> None:
        menu.clear()
        layer = self._layer()
        refusal = self._refusal(layer)
        name = layer.name() if vector_layer(layer) else ""
        explore = menu.addAction(_tr("Explore “{}”").format(name) if name else _tr("Explore"))
        explore.setObjectName("action_create_explore")
        explore.setEnabled(not refusal)
        explore.setToolTip(refusal)
        explore.triggered.connect(lambda _checked=False: self.explore())
        target = self._open_panel(layer) if not refusal else None
        if target is not None:
            add = menu.addAction(_tr("Add “Choose” of “{}” to “{}”").format(name, target["title"]))
            add.setObjectName("action_create_add_choose")
            add.triggered.connect(lambda _checked=False, module_id=target["id"]: self.add_choose(module_id))
        menu.addSeparator()
        for name_, text, slot in (("action_create_proposed", _tr("Panels proposed for the project…"), self._proposed),
                                  ("action_create_empty", _tr("Empty panel…"), self._empty),
                                  ("action_create_agent", _tr("Ask the agent"), self._agent)):
            action = menu.addAction(text)
            action.setObjectName(name_)
            action.triggered.connect(lambda _checked=False, call=slot: call())
            if name_ == "action_create_agent":  # the agent turned off: no section to ask it in
                action.setEnabled(AGENT in getattr(self._panels._dock._fm_sections, "_pages", {}))
        menu.setToolTipsVisible(True)  # why an entry is off

    def popup(self, anchor: Any) -> None:
        """The menu under ``anchor``, the « + » clicked."""
        self._menu = QMenu(anchor)
        self._menu.setObjectName("menu_create")
        self.build(self._menu)
        self._menu.popup(anchor.mapToGlobal(QPoint(0, anchor.height())))

    def _explorer(self) -> str:
        """The panel in the place of EXPLORING, above FILTERING: open, though the bar serves FILTERING."""
        view = getattr(self._panels, "_view", None)
        key = view.explorer() if view is not None and callable(getattr(view, "explorer", None)) else ""
        return key[len("module_"):] if key.startswith("module_") else ""  # model.section_key

    def _open_panel(self, layer: Any) -> Optional[dict]:
        """The panel open in the dock, when it has no list to choose from on ``layer``."""
        active = self._panels.active_id() or self._explorer()
        module = next((item for item in self._panels.modules() if item["id"] == active), None) if active else None
        if module is None or exploration_panel([module], layer.id(), self._same(layer)) is not None:
            return None
        return module

    # --- what it does -------------------------------------------------------------------------------

    def _may_create(self) -> bool:
        """What the dialog and the page of proposed panels refuse (``ReadyDuos.create``, ``edit_module``): a filter
        running, the panels reloading, a layout that cannot change now; a layout session is finished first, or its
        Discard would take away what is made here."""
        panels = self._panels
        if panels._closed or panels._loading:
            return False
        if panels._feedback is not None:
            _warn_text(QCoreApplication.translate("ReadyDuos", "Wait for filtering to finish."))
            return False
        layout = getattr(panels._dock, "_fm_layout_editor", None)
        if layout is not None and (not layout.may_edit() or layout.editing and not layout.finish(say=True)):
            return False  # may_edit and finish say why where it is read
        return True

    def explore(self) -> Optional[str]:
        """The panel the active layer is explored in: opened when it has one, made else, above FILTERING."""
        layer = self._layer()
        if self._refusal(layer) or not self._may_create():
            return None
        panels = self._panels
        modules: List[dict] = panels.modules()
        found = exploration_panel(modules, layer.id(), self._same(layer))
        if found is not None:
            key = model.section_key(found)
            if panels._dock._fm_sections.open_section(key, by_user=True):
                panels.section_opened(key)
            panels.tell(found, _tr("“{}” is already there").format(layer.name()))
            return found
        try:
            return panels.create(unique_title(modules, layer.name()), place="top",
                                 mate=FILTERING if panels._has_filtering() else "", by_user=True,
                                 widget=self._widget(layer))
        except Exception as exc:  # noqa: BLE001 - said to the user, as the dialog says it
            self._warn(exc)
            return None

    def add_choose(self, module_id: str) -> Optional[dict]:
        """The list « Explore » would make, added to the panel ``module_id``."""
        layer = self._layer()
        if self._refusal(layer) or not self._may_create():
            return None
        try:
            return self._panels.save_widget(module_id, self._widget(layer))
        except Exception as exc:  # noqa: BLE001 - said to the user
            self._warn(exc)
            return None

    @staticmethod
    def _warn(exc: Exception) -> None:
        logger.debug("A panel was not made from the menu of +", exc_info=True)
        _warn_text(str(exc))

    def _proposed(self) -> None:
        self._panels.add_panels()

    def _empty(self) -> None:
        self._panels.edit_module()

    def _agent(self) -> None:
        self._panels.ready._to_agent()
