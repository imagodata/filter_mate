# -*- coding: utf-8 -*-
"""The menu of « + »: what to do with the active layer, then the paths of before (docs/superpowers/specs/2026-12-22-
creation-simplifiee-panneaux-design.md)."""
import importlib
import types
from unittest.mock import Mock

import pytest

from ..widgets import test_module_tab_qt as support

real_qt = support.real_qt
pytestmark = pytest.mark.unit
QtWidgets, PKG = support.QtWidgets, support.PKG


class Field:
    def __init__(self, name, kind="String"):
        self._name, self._kind = name, kind

    def name(self):
        return self._name

    def typeName(self):  # noqa: N802 - QGIS name
        return self._kind


class Layer:
    def __init__(self, name="Aménités", layer_id="L"):
        self._name, self._id = name, layer_id

    def id(self):
        return self._id

    def name(self):
        return self._name

    def fields(self):
        return [Field("id", "Integer"), Field("nom"), Field("type")]

    def displayField(self):  # noqa: N802 - QGIS name
        return "type"


def _module():
    return importlib.import_module(PKG + ".ui.controllers.create_menu")


@pytest.fixture
def menu(monkeypatch):
    module = _module()
    layer = Layer()
    monkeypatch.setattr(module, "vector_layer", lambda candidate: candidate is not None and candidate.name() != "Raster")
    monkeypatch.setattr(module, "is_web_service", lambda candidate: candidate.name() == "WFS")
    monkeypatch.setattr(module, "key_of", lambda candidate: "id")
    monkeypatch.setattr(module, "layer_of", lambda row: layer if row.get("layer_id") == "L" else None)
    tab = types.SimpleNamespace(set_status=Mock())
    panels = types.SimpleNamespace(
        _dock=types.SimpleNamespace(current_layer=layer, _fm_layout_editor=None, _fm_sections=types.SimpleNamespace(
            open_section=Mock(return_value=True), _pages={"agent": object(), "filtering": object()})),
        _closed=False, _loading=False, _feedback=None,
        modules=lambda: list(state.modules), create=Mock(return_value="m9"), save_widget=Mock(return_value={}),
        active_id=lambda: state.active, tab=lambda module_id: tab, section_opened=Mock(), tell=Mock(),
        _view=types.SimpleNamespace(explorer=lambda: state.explorer),
        _exploring_of=lambda layer_id: {"single_selection_expression": '"nom"'}, _has_filtering=lambda: True,
        add_panels=Mock(), edit_module=Mock(), ready=types.SimpleNamespace(_to_agent=Mock()))
    state = types.SimpleNamespace(modules=[], active=None, explorer="", layer=layer, panels=panels, tab=tab)
    state.menu = module.CreateMenu(panels)
    return state


def _built(state):
    menu = QtWidgets.QMenu()
    state.menu.build(menu)
    return menu


def _entries(menu):
    return ["—" if action.isSeparator() else action.text() for action in menu.actions()]


def _action(menu, name):
    return next(action for action in menu.actions() if action.objectName() == name)


def test_the_menu_says_the_active_layer(menu):
    assert _entries(_built(menu)) == ["Explore “Aménités”", "—", "Panels proposed for the project…",
                                      "Empty panel…", "Ask the agent"]


def test_without_a_vector_layer_its_entries_are_off(menu):
    for layer, tip in ((None, "Choose a vector layer in QGIS"), (Layer("Raster"), "Choose a vector layer in QGIS"),
                       (Layer("WFS"), "The panels do not read a layer of a web service: make a local copy of it "
                                      "first.")):
        menu.panels._dock.current_layer = layer
        built = _built(menu)
        explore = _action(built, "action_create_explore")
        assert not explore.isEnabled() and explore.toolTip() == tip
        assert all(_action(built, name).isEnabled() for name in ("action_create_proposed", "action_create_empty",
                                                                    "action_create_agent"))


def test_explore_makes_a_panel_above_filtering_with_a_list_of_one(menu):
    menu.modules = [{"id": "m1", "title": "Aménités", "rows": []}]
    assert menu.menu.explore() == "m9"
    menu.panels.create.assert_called_once_with(
        "Aménités 2", place="top", mate="filtering", by_user=True,
        widget=dict(kind="pick", layer="L", field="nom", key="id", mode="single_selection"))
    menu.panels._has_filtering = lambda: False
    menu.menu.explore()
    assert menu.panels.create.call_args.kwargs["mate"] == "" and menu.panels.create.call_args.kwargs["place"] == "top"


def test_explore_opens_the_panel_the_layer_has(menu):
    menu.modules = [{"id": "m1", "title": "Zones", "rows": [dict(id="m1.w1", kind="range", layer_id="L")]},
                    {"id": "m2", "title": "Lieux", "rows": [dict(id="m2.w1", kind="pick", layer_id="L")]}]
    assert menu.menu.explore() == "m2"
    menu.panels.create.assert_not_called()
    menu.panels._dock._fm_sections.open_section.assert_called_once_with("module_m2", by_user=True)
    menu.panels.tell.assert_called_once_with("m2", "“Aménités” is already there")


def test_add_choose_of_the_layer_to_the_open_panel(menu):
    menu.modules = [{"id": "m3", "title": "Zones", "rows": [dict(id="m3.w1", kind="range", layer_id="Z")]}]
    menu.active = "m3"
    built = _built(menu)
    assert _entries(built)[1] == "Add “Choose” of “Aménités” to “Zones”"
    _action(built, "action_create_add_choose").trigger()
    menu.panels.save_widget.assert_called_once_with(
        "m3", dict(kind="pick", layer="L", field="nom", key="id", mode="single_selection"))
    menu.modules = [{"id": "m3", "title": "Zones", "rows": [dict(id="m3.w1", kind="pick", layer_id="L")]}]
    again = _built(menu)
    assert "action_create_add_choose" not in [action.objectName() for action in again.actions()]


def test_proposed_empty_and_agent_are_the_paths_of_before(menu):
    built = _built(menu)
    for name, called in (("action_create_proposed", menu.panels.add_panels),
                         ("action_create_empty", menu.panels.edit_module),
                         ("action_create_agent", menu.panels.ready._to_agent)):
        _action(built, name).trigger()
        called.assert_called_once_with()


def test_the_panel_open_in_the_place_of_exploring_takes_the_choose_too(menu):
    """A panel above FILTERING is not the active one (it serves FILTERING): it is still the panel open."""
    menu.modules = [{"id": "m3", "title": "Zones", "rows": [dict(id="m3.w1", kind="pick", layer_id="Z")]}]
    menu.explorer = "module_m3"
    built = _built(menu)
    assert _entries(built)[1] == "Add “Choose” of “Aménités” to “Zones”"


def test_nothing_is_made_while_a_filter_runs_or_the_layout_cannot_change(menu, monkeypatch):
    """Review of 22/12/2026: what the dialog and the page of proposed panels refuse, the menu refuses too; a layout
    session is finished first, or its Discard would take away what was made."""
    warned = []
    monkeypatch.setattr(_module(), "_warn_text", warned.append)
    menu.modules = [{"id": "m3", "title": "Zones", "rows": []}]
    menu.panels._feedback = object()
    assert menu.menu.explore() is None and menu.menu.add_choose("m3") is None
    assert warned == ["Wait for filtering to finish.", "Wait for filtering to finish."]
    menu.panels._feedback = None
    layout = types.SimpleNamespace(may_edit=lambda: False, editing=False, finish=Mock(return_value=True))
    menu.panels._dock._fm_layout_editor = layout
    assert menu.menu.explore() is None
    layout.may_edit = lambda: True
    layout.editing = True
    layout.finish.return_value = False  # a session that does not end: nothing made
    assert menu.menu.explore() is None
    layout.finish.return_value = True
    assert menu.menu.explore() == "m9"
    layout.finish.assert_called_with(say=True)
    menu.panels._closed = True
    assert menu.menu.explore() is None and menu.menu.add_choose("m3") is None
    assert menu.panels.create.call_count == 1 and menu.panels.save_widget.call_count == 0


def test_ask_the_agent_is_off_without_the_agent(menu):
    del menu.panels._dock._fm_sections._pages["agent"]
    assert not _action(_built(menu), "action_create_agent").isEnabled()
