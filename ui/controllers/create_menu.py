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
from ...core.modules.creation import (
    MOST_FIELDS, explore_widget, exploration_panel, field_widget, figures_panel, readable_first, shown_field,
    unique_title,
)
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


FIELD_KINDS = ("pick", "values", "range", "period")  # a widget of one field: one per field of a layer in a panel


def layer_profile(layer: Any) -> Any:
    """What the profile reads of ``layer`` alone, within its budget (``project_profile.read_project``); None unread."""
    try:
        from ...adapters.modules.project_profile import read_project
        read = read_project(only={layer.id()})
        return next((item for item in read.layers if item.layer_id == layer.id()), None)
    except Exception:  # noqa: BLE001 - a field not read is chosen one by one (``field_widget``)
        logger.debug("The profile of a layer to filter by was not read", exc_info=True)
        return None


def field_facts(layer: Any, name: str) -> Any:
    """What ``field_widget`` needs of field ``name``, read in it alone (review of 22/12/2026: the profile of the whole
    layer read every field, within a budget, for one): its kind, its values when few, its span when a number. None
    when it is not read."""
    from ...core.modules import profile
    try:
        from ...adapters.modules.chooser_rows import holds_days
        fields = layer.fields()
        index = fields.lookupField(name)
        if index < 0:
            return None
        field = fields.at(index)
        kind = int(getattr(field.type(), "value", field.type()))
        if holds_days(field):  # a time alone is no day: a period refuses it
            return profile.FieldProfile(name, kind=profile.DATE)
        if field.isNumeric():
            low, high = layer.minimumValue(index), layer.maximumValue(index)
            return profile.FieldProfile(name, kind=profile.REAL, minimum=_number(low), maximum=_number(high))
        if kind not in (1, 10):  # a boolean, a text: values to tick when few; anything else is chosen one by one
            return profile.FieldProfile(name, kind=profile.OTHER)
        read = list(layer.uniqueValues(index, profile.MAX_VALUES + 1))
        values = tuple(value for value in read if not _blank(value))
        capped = len(read) > profile.MAX_VALUES
        return profile.FieldProfile(name, kind=profile.BOOLEAN if kind == 1 else profile.TEXT, distinct=len(values),
                                    capped=capped, values=None if capped else values, null_share=0.0)
    except Exception:  # noqa: BLE001 - a field not read is chosen one by one (``field_widget``)
        logger.debug("The field %s to filter by was not read", name, exc_info=True)
        return None


def _blank(value: Any) -> bool:
    return value is None or callable(getattr(value, "isNull", None)) and value.isNull() or not str(value).strip()


def _number(value: Any) -> Optional[float]:
    try:
        return None if _blank(value) else float(value)
    except (TypeError, ValueError):
        return None


def figure_widgets(layer: Any, own: Any) -> List[dict]:
    """The count of ``layer``, then the chart the page of proposed panels gives it (``ready_duos._chart``)."""
    count = dict(kind="stat", layer=layer.id(), aggregate="count", title=layer.name())
    if own is None:
        return [count]
    try:
        from ...adapters.modules.ready_duos import _hints
        from ...core.modules import ready_duos
        read = ready_duos._Layer(own, frozenset(), _hints(layer))
        found = [ready_duos._count(read)] + ready_duos._chart(read)
    except Exception:  # noqa: BLE001 - the count stands alone
        logger.debug("The chart of the figures of a layer was not chosen", exc_info=True)
        return [count]
    from .ready_duos import words
    said = [{name: value for name, value in widget.items() if name != "card"} for widget in found]
    for widget in said:  # « {} (count) » and the name of the layer, as the page of proposed panels says it
        if isinstance(widget.get("title"), tuple):
            widget["title"] = ready_duos.said(widget["title"], words)
    return said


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
        self._filter_menu(menu, layer, name, refusal)
        figures = menu.addAction(_tr("Figures of “{}”").format(name) if name else _tr("Figures"))
        figures.setObjectName("action_create_figures")
        figures.setEnabled(not refusal)
        figures.setToolTip(refusal)
        figures.triggered.connect(lambda _checked=False: self.figures())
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

    def _filter_menu(self, menu: QMenu, layer: Any, name: str, refusal: str) -> None:
        """« Filter “layer” by ▸ » its fields, by their alias: those one reads in their order, then, under a line, those
        named like a key (``readable_first``); past ``MOST_FIELDS``, the form."""
        sub = menu.addMenu(_tr("Filter “{}” by").format(name) if name else _tr("Filter by"))
        sub.setObjectName("menu_create_filter_by_list")
        sub.menuAction().setObjectName("menu_create_filter_by")
        sub.menuAction().setEnabled(not refusal)
        sub.menuAction().setToolTip(refusal)
        sub.setToolTipsVisible(True)
        if refusal:
            return
        fields = list(layer.fields())
        order, keys_at = readable_first([field.name() for field in fields])
        for rank, index in enumerate(order[:MOST_FIELDS]):
            field = fields[index]
            if rank and rank == keys_at:
                sub.addSeparator()
            said = layer.attributeDisplayName(index) if callable(getattr(layer, "attributeDisplayName", None)) else ""
            action = sub.addAction((said or field.name()).replace("&", "&&"))
            action.setObjectName("action_create_filter_by_" + field.name())
            action.triggered.connect(lambda _checked=False, field_name=field.name(): self.filter_by(field_name))
        if len(fields) > MOST_FIELDS:
            sub.addSeparator()
            other = sub.addAction(_tr("Other fields…"))
            other.setObjectName("action_create_other_fields")
            other.triggered.connect(lambda _checked=False: self.other_fields())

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
            return self._show(found, _tr("“{}” is already there").format(layer.name()))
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

    def _show(self, module_id: str, said: str = "") -> str:
        """Panel ``module_id`` opened, saying ``said`` when there is something to say."""
        panels = self._panels
        key = model.section_key(module_id)
        if panels._dock._fm_sections.open_section(key, by_user=True):
            panels.section_opened(key)
        if said:
            panels.tell(module_id, said)
        return module_id

    def _explored(self, layer: Any) -> Optional[str]:
        """The exploration panel of ``layer``, made by « Explore » when it has none."""
        found = exploration_panel(self._panels.modules(), layer.id(), self._same(layer))
        return found if found is not None else self.explore()

    def filter_by(self, name: str) -> Optional[str]:
        """The widget of field ``name`` (``field_widget``) under the others of the exploration panel of the layer."""
        layer = self._layer()
        if self._refusal(layer) or not self._may_create():
            return None
        found = self._explored(layer)
        if found is None:
            return None
        same = self._same(layer)
        module = next((item for item in self._panels.modules() if item["id"] == found), {"rows": []})
        if any(row.get("kind") in FIELD_KINDS and row.get("field") == name and same(row)
               for row in module.get("rows") or []):
            return self._show(found, _tr("“{}” is already there").format(self._alias(layer, name)))
        try:
            self._panels.save_widget(found, field_widget(layer.id(), field_facts(layer, name), name))
        except Exception as exc:  # noqa: BLE001 - said to the user
            self._warn(exc)
        return self._show(found)  # a panel out of view: the widget added where it is seen

    @staticmethod
    def _alias(layer: Any, name: str) -> str:
        """Field ``name`` as the submenu says it."""
        index = layer.fields().lookupField(name) if callable(getattr(layer.fields(), "lookupField", None)) else next(
            (number for number, field in enumerate(layer.fields()) if field.name() == name), -1)
        said = layer.attributeDisplayName(index) if index >= 0 and callable(
            getattr(layer, "attributeDisplayName", None)) else ""
        return said or name

    def other_fields(self) -> Optional[str]:
        """The form of a widget, on the exploration panel of the layer: for a field past the first ``MOST_FIELDS``."""
        layer = self._layer()
        if self._refusal(layer) or not self._may_create():
            return None
        found = self._explored(layer)
        if found is not None:
            self._panels.edit_widget(found)
        return found

    def figures(self) -> Optional[str]:
        """A panel below that counts the features of the layer, with the chart of its best category or number; the one
        it has, opened."""
        layer = self._layer()
        if self._refusal(layer) or not self._may_create():
            return None
        panels = self._panels
        modules: List[dict] = panels.modules()
        found = figures_panel(modules, layer.id(), self._same(layer))
        if found is not None:
            return self._show(found, _tr("“{}” is already there").format(layer.name()))
        widgets = figure_widgets(layer, layer_profile(layer))
        try:
            made = panels.create(unique_title(modules, _tr("{} · figures").format(layer.name())), place="bottom",
                                 by_user=True, widget=widgets[0])
            for widget in widgets[1:]:
                panels.save_widget(made, widget)
        except Exception as exc:  # noqa: BLE001 - said to the user
            self._warn(exc)
            return None
        return made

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
