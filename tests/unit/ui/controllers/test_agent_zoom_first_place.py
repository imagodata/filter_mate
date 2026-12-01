# -*- coding: utf-8 -*-
"""A layer added for a place zooms the map on it (2026-12-01).

The chat adds the buildings of a town, then its roads, then its rivers: the map moved only at the end, or never, and
the user saw nothing come in. Once the first layer of a place is there, the map is zoomed on that place when it does
not show it yet (``project_control.show_place``), and the model is told it needs no zoom_to. The tool zooms nothing
when the user turned zoom_to off or has it asked, nor for a layer the project already held; a zoom that fails leaves
the layer and its answer as they are.
"""
import sys
import types

import pytest

from .test_agent_chat_lifecycle import _PKG, _module, controller, ctrl_module, dock  # noqa: F401 (fixtures)

pytestmark = pytest.mark.unit

WKT = "POLYGON((1.35 43.53, 1.52 43.53, 1.52 43.67, 1.35 43.67, 1.35 43.53))"


@pytest.fixture
def chat(ctrl_module, controller, monkeypatch):  # noqa: F811
    module = sys.modules[f"{_PKG}.ui.controllers.agent_chat_controller"]
    state = types.SimpleNamespace(shown=[], place="the area given", fails=None,
                                  answer={"layer_id": "b1", "name": "batiment", "mode": "copy"})

    def show_place(area, extent_wkt, crs):
        state.shown.append((area, extent_wkt, crs))
        if state.fails is not None:
            raise state.fails
        return state.place
    _module(monkeypatch, ".adapters.public_api.project_control", show_place=show_place)
    controller._tools = {tool.name: tool for tool in module.chat_tools()}

    def add(arguments):
        return dict(state.answer)

    def wrapped(tool="add_service_layer"):
        return controller._showing_place(tool, add, controller._tools["zoom_to"])
    return types.SimpleNamespace(module=module, controller=controller, state=state, wrapped=wrapped)


def test_the_place_tools_are_those_that_take_an_area(chat):
    assert set(chat.module.PLACE_TOOLS) == {"add_service_layer", "add_osm_features", "add_elevation", "add_population"}
    for name in chat.module.PLACE_TOOLS:
        assert "area" in chat.controller._tools[name].input_schema["properties"]


def test_the_map_is_zoomed_on_the_place_and_the_model_told(chat):
    answer = chat.wrapped()({"platform": "ign", "typename": "BDTOPO:batiment", "area": WKT})
    assert chat.state.shown == [(WKT, "", "")]
    assert answer["layer_id"] == "b1"
    assert answer["note"] == ("The map was zoomed on the area given so the user sees the layers come in: no zoom_to is "
                              "needed for it.")


def test_the_note_of_the_tool_is_kept_before_the_zoom(chat):
    chat.state.answer["note"] = "500 features in the area given: copied."
    note = chat.wrapped("add_osm_features")({"extent_wkt": WKT, "crs": "EPSG:4326"})["note"]
    assert note.startswith("500 features in the area given: copied. The map was zoomed on the area given")
    assert chat.state.shown == [(None, WKT, "EPSG:4326")]


def test_a_map_that_shows_the_place_already_is_not_moved_nor_told(chat):
    chat.state.place = ""
    answer = chat.wrapped()({"area": WKT})
    assert answer == chat.state.answer


def test_a_layer_the_project_held_zooms_nothing(chat):
    chat.state.answer["existing"] = True
    chat.wrapped()({"area": WKT})
    assert chat.state.shown == []


@pytest.mark.parametrize("posture", ["propose", "respond"])
def test_without_running_zoom_to_nothing_is_zoomed(chat, posture):
    chat.controller._policy.set_posture(posture)
    chat.wrapped()({"area": WKT})
    assert chat.state.shown == []


@pytest.mark.parametrize("rule", ["never", "ask"])
def test_zoom_to_turned_off_or_asked_zooms_nothing(chat, rule):
    chat.controller._policy.rules = {"zoom_to": rule}
    chat.wrapped()({"area": WKT})
    assert chat.state.shown == []


@pytest.mark.parametrize("failure", [ValueError("QGIS has no map canvas here (no window)"),
                                     RuntimeError("wrapped C/C++ object has been deleted")])
def test_a_zoom_that_fails_leaves_the_answer_of_the_layer(chat, failure):
    chat.state.fails = failure
    assert chat.wrapped()({"area": WKT}) == chat.state.answer


def test_a_layer_that_was_not_added_zooms_nothing(chat):
    def refused(arguments):
        raise chat.module.ToolFailure("BDTOPO:nothing could not be opened")
    run = chat.controller._showing_place("add_service_layer", refused, chat.controller._tools["zoom_to"])
    with pytest.raises(chat.module.ToolFailure):
        run({"area": WKT})
    assert chat.state.shown == []
