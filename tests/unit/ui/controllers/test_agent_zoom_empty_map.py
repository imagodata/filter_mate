# -*- coding: utf-8 -*-
"""zoom_to and bookmark zoom in the chat on a project without any layer (2026-11-29, review of #672 on 2026-11-30).

QGIS draws nothing there and moves the map to the first layer added: the zoom was announced and lost. The chat adds
the default basemap of the sources the user enabled first when it would run without asking, as a step of its own
(card, journal, history, recipe); else zooms nothing and says what is needed. A project whose layers cannot be drawn
gets nothing added; a map with a layer zooms as before.
"""
import sys
import types

import pytest

from .test_agent_chat_lifecycle import _PKG, _module, controller, ctrl_module, dock  # noqa: F401 (fixtures)

pytestmark = pytest.mark.unit

WKT = "POLYGON((1.35 43.53, 1.52 43.53, 1.52 43.67, 1.35 43.67, 1.35 43.53))"
ZOOM = {"extent_wkt": WKT, "crs": "EPSG:4326"}


class Layer:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name


class Checkpoint:
    """The undo point of the turn: the calls a step was begun for, in order."""

    def __init__(self):
        self.begun, self.ended = [], 0

    def begin(self, call=None):
        self.begun.append(call.name)

    def end(self):
        self.ended += 1

    def end_call(self, call, result):
        self.end()

    def step_of(self, call):
        return None


@pytest.fixture
def chat(ctrl_module, controller, monkeypatch):  # noqa: F811
    module = sys.modules[f"{_PKG}.ui.controllers.agent_chat_controller"]
    project = sys.modules["qgis.core"].QgsProject.instance()
    state = types.SimpleNamespace(calls=[], add_fails="", zoom_fails=None, stop_during_add=False, map_crs="EPSG:4326",
                                  project_crs="EPSG:4326", bookmarks=[], project=project)
    project.layers = {}
    project.crs = lambda: types.SimpleNamespace(authid=lambda: state.project_crs)
    project.bookmarkManager = lambda: types.SimpleNamespace(
        bookmarks=lambda: [types.SimpleNamespace(name=lambda name=name: name) for name in state.bookmarks])
    _module(monkeypatch, ".adapters.public_api.project_control", NO_LAYER="the map has no layer, so nothing was zoomed",
            project_is_empty=lambda: not project.layers, map_crs=lambda: state.map_crs, _settle_canvas=lambda: None,
            zoom_problem=lambda wkt, crs: "the WKT could not be read" if wkt == "bad" else "")
    controller._checkpoint = Checkpoint()
    controller._tools = {tool.name: tool for tool in module.chat_tools()}

    def zoom(arguments):
        state.calls.append(("zoom", dict(arguments)))
        if state.zoom_fails is not None:
            raise state.zoom_fails
        if not project.layers:
            raise module.ToolFailure("the map has no layer, so nothing was zoomed")
        return {"extent_wkt": "POLYGON((...))", "scale": 50000.0}

    def add_basemap(arguments):
        state.calls.append(("add_basemap", dict(arguments)))
        if state.stop_during_add:
            module._test_bounded_http.abort_active()
        if state.add_fails:
            raise module.ToolFailure(state.add_fails)
        project.layers["osm1"] = Layer("OpenStreetMap")
        state.project_crs = "EPSG:3857"  # what QGIS gives a project with its first layer
        return {"layer_id": "osm1", "name": "OpenStreetMap", "provider_type": "wms", "feature_count": -1}

    spec = controller._tools["add_basemap"]

    def wrapped(tool="zoom_to", basemaps=("osm_tiles",), offered=True):
        return controller._basemap_first(tool, zoom, add_basemap if offered else None, spec if offered else None,
                                         list(basemaps))

    def allow():
        controller._policy.rules = {"add_basemap": "allow"}
    return types.SimpleNamespace(module=module, controller=controller, state=state, wrapped=wrapped, allow=allow,
                                 project=project)


def _refused(run, arguments=ZOOM):
    with pytest.raises(Exception) as caught:
        run(arguments)
    return str(caught.value)


def test_a_map_with_a_layer_zooms_as_before(chat):
    chat.project.layers["roads"] = Layer("roads")
    assert chat.wrapped()(ZOOM) == {"extent_wkt": "POLYGON((...))", "scale": 50000.0}
    assert chat.state.calls == [("zoom", ZOOM)]


@pytest.mark.parametrize("arguments", [{"layer": "roads"}, {"extent_wkt": "bad"}])
def test_what_the_zoom_refuses_by_itself_adds_nothing(chat, arguments):
    chat.allow()
    _refused(chat.wrapped(), arguments)
    assert chat.state.calls == [("zoom", arguments)]


def test_layers_that_cannot_be_drawn_get_no_basemap_and_their_own_answer(chat):
    """2026-11-30: only a project without any layer gets a basemap; the zoom names broken layers itself."""
    chat.allow()
    chat.project.layers["broken"] = Layer("broken")
    chat.state.zoom_fails = chat.module.ToolFailure("no layer of the project can be drawn: 'broken' cannot be opened")
    assert "'broken' cannot be opened" in _refused(chat.wrapped())
    assert chat.state.calls == [("zoom", ZOOM)]


def test_asked_at_the_usual_level_nothing_is_added_and_the_basemap_to_add_is_named(chat):
    text = _refused(chat.wrapped())
    assert text.startswith("The map has no layer, so nothing was zoomed.")
    assert "add_basemap with platform osm_tiles first (the user is asked)" in text
    assert chat.state.calls == []


def test_allowed_the_basemap_is_a_step_of_its_own_then_the_zoom_says_so(chat):
    chat.allow()
    answer = chat.wrapped(basemaps=("esri_imagery", "osm_tiles"))(ZOOM)
    assert chat.state.calls == [("add_basemap", {"platform": "osm_tiles", "name": ""}), ("zoom", ZOOM)]
    assert answer["note"].startswith("The map had no layer: the basemap OpenStreetMap (© OpenStreetMap contributors) "
                                     "was added first; undoing the turn removes it.")
    # its own step of the history, its own card and line in the journal
    assert chat.controller._checkpoint.begun == ["add_basemap"]
    labels = [call.args[0] for call in chat.controller.panel.add_action.call_args_list]
    assert labels == ["Basemap added: OpenStreetMap"]


def test_the_crs_the_basemap_gives_the_project_is_told(chat):
    chat.allow()
    chat.state.project_crs = "EPSG:2154"
    note = chat.wrapped()(ZOOM)["note"]
    assert "The project CRS changed from EPSG:2154 to EPSG:3857 with it; undoing the turn puts EPSG:2154 back." in note


def test_an_extent_without_crs_keeps_the_crs_of_the_map_before_the_basemap_and_the_recipe_keeps_it(chat):
    chat.allow()
    asked = {"extent_wkt": WKT}
    chat.wrapped()(asked)
    assert chat.state.calls[-1] == ("zoom", {"extent_wkt": WKT, "crs": "EPSG:4326"})
    # the engine ends the zoom's call: the recipe holds the basemap, then the zoom with its CRS
    call = chat.module.ToolCallPart("toolu_1", "zoom_to", asked)
    chat.controller.on_tool_end(call, chat.module.ToolResultPart("toolu_1", "{}"))
    steps = chat.module.recipe_steps(chat.controller._request_calls, chat.controller._tools)
    assert [step["tool"] for step in steps] == ["add_basemap", "zoom_to"]
    assert steps[0]["made"] == [{"id": "osm1", "name": "OpenStreetMap"}] and steps[0]["arguments"]["platform"] == \
        "osm_tiles"
    assert steps[1]["arguments"] == {"extent_wkt": WKT, "crs": "EPSG:4326"} and "made" not in steps[1]


def test_allowed_for_the_conversation_the_basemap_is_added(chat):
    chat.controller._policy.grant("add_basemap")
    assert "note" in chat.wrapped()(ZOOM)
    assert [name for name, _ in chat.state.calls] == ["add_basemap", "zoom"]


@pytest.mark.parametrize("posture", ["propose", "respond"])
def test_propose_and_respond_never_add_it_behind_the_user(chat, posture):
    chat.allow()
    chat.controller._policy.set_posture(posture)
    text = _refused(chat.wrapped())
    assert ("add_basemap with platform osm_tiles" in text) is (posture == "propose")
    assert chat.state.calls == []
    zoom_spec = chat.controller._tools["zoom_to"]
    # Respond does not even run the zoom: a view changes, which Respond never does.
    assert (chat.controller._policy.verdict(zoom_spec, ZOOM) == chat.module.REFUSE) is (posture == "respond")


def test_no_basemap_source_enabled_points_to_the_sources(chat):
    text = _refused(chat.wrapped(basemaps=(), offered=False))
    assert "No basemap source is enabled" in text and "show_settings_link" in text
    assert chat.state.calls == []


def test_add_basemap_not_offered_asks_for_a_layer(chat):
    text = _refused(chat.wrapped(offered=False))
    assert text.endswith("Ask the user to add a layer.") and "add_basemap" not in text


@pytest.mark.parametrize("enabled", [("ign_plan",), ("carto_light",), ("mytiles",)])
def test_no_worldwide_basemap_without_a_key_is_never_added_by_itself(chat, enabled):
    chat.allow()
    text = _refused(chat.wrapped(basemaps=enabled))
    assert "No worldwide basemap without a key is enabled" in text and enabled[0] in text
    assert chat.state.calls == []


def test_a_basemap_that_cannot_be_added_says_why_and_zooms_nothing(chat):
    chat.allow()
    chat.state.add_fails = "the server of this basemap did not answer"
    text = _refused(chat.wrapped())
    assert "The basemap osm_tiles could not be added first: the server of this basemap did not answer" in text
    assert [name for name, _ in chat.state.calls] == ["add_basemap"]


def test_the_key_of_a_basemap_that_fails_stays_at_home(chat):
    """2026-12-28: the failure of the server quotes its address."""
    chat.allow()
    chat.state.add_fails = "no answer from https://h/tiles?key=ZZsecret9ZZ"
    text = _refused(chat.wrapped())
    assert "no answer from https://h/tiles?key=***" in text and "ZZsecret9ZZ" not in text


def test_stop_while_the_basemap_comes_zooms_nothing(chat):
    chat.allow()
    chat.state.stop_during_add = True
    text = _refused(chat.wrapped())
    assert text.startswith("Stopped: the basemap OpenStreetMap") and "nothing was zoomed" in text
    assert [name for name, _ in chat.state.calls] == ["add_basemap"]


@pytest.mark.parametrize("failure", ["tool", "unexpected"])
def test_a_zoom_that_fails_after_the_basemap_still_tells_it_was_added(chat, failure):
    chat.allow()
    chat.state.zoom_fails = (chat.module.ToolFailure("this area is out of range") if failure == "tool"
                             else RuntimeError("wrapped C/C++ object has been deleted"))
    text = _refused(chat.wrapped())
    assert ("this area is out of range" if failure == "tool" else "Unexpected error in QGIS") in text
    assert "the basemap OpenStreetMap" in text and "undoing the turn" in text
    assert "deleted" not in text  # the text of an unexpected error stays in the log


def test_a_bookmark_zoom_on_an_empty_project_gets_the_basemap_first(chat):
    chat.allow()
    chat.state.bookmarks = ["Capitole"]
    run = chat.wrapped("bookmark")
    assert "note" in run({"action": "zoom", "name": "capitole"})
    assert [name for name, _ in chat.state.calls] == ["add_basemap", "zoom"]


@pytest.mark.parametrize("arguments", [{"action": "zoom", "name": "nowhere"}, {"action": "list"},
                                       {"action": "add", "name": "here"}])
def test_other_bookmark_calls_are_left_to_the_tool(chat, arguments):
    chat.allow()
    chat.state.bookmarks = ["Capitole"]
    try:
        chat.wrapped("bookmark")(arguments)
    except Exception:  # noqa: BLE001 - the stand-in zoom refuses an empty map
        pass
    assert chat.state.calls == [("zoom", arguments)]


def test_a_bookmark_zoom_asked_names_the_basemap_and_bookmark_again(chat):
    chat.state.bookmarks = ["Capitole"]
    text = _refused(chat.wrapped("bookmark"), {"action": "zoom", "name": "Capitole"})
    assert "add_basemap with platform osm_tiles first (the user is asked), then bookmark again" in text
