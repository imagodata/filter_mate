# -*- coding: utf-8 -*-
"""zoom_to in the chat on a map without any layer (2026-11-29).

QGIS draws nothing there and moves the map to the first layer added: the zoom was announced and lost. The chat adds
the default basemap of the sources the user enabled first when it would run without asking, else zooms nothing and
says what is needed; a map with a layer zooms as before.
"""
import sys
import types

import pytest

from .test_agent_chat_lifecycle import _PKG, _module, controller, ctrl_module, dock  # noqa: F401 (fixtures)

pytestmark = pytest.mark.unit

ZOOM = {"extent_wkt": "POLYGON((1.35 43.53, 1.52 43.53, 1.52 43.67, 1.35 43.67, 1.35 43.53))", "crs": "EPSG:4326"}


@pytest.fixture
def chat(ctrl_module, controller, monkeypatch):  # noqa: F811
    module = sys.modules[f"{_PKG}.ui.controllers.agent_chat_controller"]
    state = types.SimpleNamespace(layer=False, calls=[], add_fails="", zoom_fails="")
    _module(monkeypatch, ".adapters.public_api.project_control", NO_LAYER="the map has no layer, so nothing was zoomed",
            map_has_layer=lambda: state.layer)

    def zoom(arguments):
        state.calls.append(("zoom_to", dict(arguments)))
        if state.zoom_fails:
            raise module.ToolFailure(state.zoom_fails)
        return {"extent_wkt": "POLYGON((...))", "scale": 50000.0}

    def add_basemap(arguments):
        state.calls.append(("add_basemap", dict(arguments)))
        if state.add_fails:
            raise module.ToolFailure(state.add_fails)
        state.layer = True
        return {"layer_id": "osm1", "name": "OpenStreetMap", "provider_type": "wms", "feature_count": -1}

    spec = next(tool for tool in module.chat_tools() if tool.name == "add_basemap")

    def wrapped(basemaps=("osm_tiles",), offered=True):
        return controller._basemap_first(zoom, add_basemap if offered else None, spec if offered else None,
                                         list(basemaps))
    return types.SimpleNamespace(module=module, controller=controller, state=state, wrapped=wrapped, spec=spec)


def _refused(run, arguments=ZOOM):
    with pytest.raises(Exception) as caught:
        run(arguments)
    return str(caught.value)


def test_a_map_with_a_layer_zooms_as_before(chat):
    chat.state.layer = True
    assert chat.wrapped()(ZOOM) == {"extent_wkt": "POLYGON((...))", "scale": 50000.0}
    assert chat.state.calls == [("zoom_to", ZOOM)]


def test_a_zoom_to_a_layer_is_left_to_the_tool(chat):
    chat.wrapped()({"layer": "roads"})
    assert chat.state.calls == [("zoom_to", {"layer": "roads"})]


def test_asked_at_the_usual_level_nothing_is_added_and_the_basemap_to_add_is_named(chat):
    text = _refused(chat.wrapped())
    assert text.startswith("The map has no layer, so nothing was zoomed.")
    assert "add_basemap with platform osm_tiles first (the user is asked)" in text
    assert chat.state.calls == []


def test_allowed_in_the_tools_tab_the_basemap_is_added_then_the_zoom_says_so(chat):
    chat.controller._policy.rules = {"add_basemap": "allow"}
    answer = chat.wrapped(("esri_imagery", "osm_tiles"))(ZOOM)
    assert chat.state.calls == [("add_basemap", {"platform": "osm_tiles", "name": ""}), ("zoom_to", ZOOM)]
    assert answer["scale"] == 50000.0
    assert answer["note"] == ("The map had no layer: the basemap OpenStreetMap (© OpenStreetMap contributors) was "
                              "added first; undoing the turn removes it.")


def test_allowed_for_the_conversation_the_basemap_is_added(chat):
    chat.controller._policy.grant("add_basemap")
    assert "note" in chat.wrapped()(ZOOM)
    assert [name for name, _ in chat.state.calls] == ["add_basemap", "zoom_to"]


@pytest.mark.parametrize("posture", ["propose", "respond"])
def test_propose_and_respond_never_add_it_behind_the_user(chat, posture):
    chat.controller._policy.rules = {"add_basemap": "allow"}
    chat.controller._policy.set_posture(posture)
    text = _refused(chat.wrapped())
    assert ("add_basemap with platform osm_tiles" in text) is (posture == "propose")
    assert chat.state.calls == []
    zoom_spec = next(tool for tool in chat.module.chat_tools() if tool.name == "zoom_to")
    # Respond does not even run the zoom: a view changes, which Respond never does.
    assert (chat.controller._policy.verdict(zoom_spec, ZOOM) == chat.module.REFUSE) is (posture == "respond")


def test_no_basemap_source_enabled_points_to_the_sources(chat):
    text = _refused(chat.wrapped((), offered=False))
    assert "No basemap source is enabled" in text and "show_settings_link" in text
    assert chat.state.calls == []


def test_add_basemap_not_offered_asks_for_a_layer(chat):
    text = _refused(chat.wrapped(("osm_tiles",), offered=False))
    assert text.endswith("Ask the user to add a layer.") and "add_basemap" not in text


@pytest.mark.parametrize("enabled", [("ign_plan",), ("carto_light",), ("mytiles",)])
def test_no_worldwide_basemap_without_a_key_is_never_added_by_itself(chat, enabled):
    chat.controller._policy.rules = {"add_basemap": "allow"}
    text = _refused(chat.wrapped(enabled))
    assert "No worldwide basemap without a key is enabled" in text and enabled[0] in text
    assert chat.state.calls == []


def test_a_basemap_that_cannot_be_added_says_why_and_zooms_nothing(chat):
    chat.controller._policy.rules = {"add_basemap": "allow"}
    chat.state.add_fails = "the server of this basemap did not answer: stopped"
    text = _refused(chat.wrapped())
    assert "The basemap osm_tiles could not be added first: the server of this basemap did not answer" in text
    assert chat.state.calls == [("add_basemap", {"platform": "osm_tiles", "name": ""})]


def test_a_zoom_that_fails_after_the_basemap_still_tells_it_was_added(chat):
    chat.controller._policy.rules = {"add_basemap": "allow"}
    chat.state.zoom_fails = "this area is out of range"
    text = _refused(chat.wrapped())
    assert text.startswith("this area is out of range") and "OpenStreetMap" in text and "undoing the turn" in text
