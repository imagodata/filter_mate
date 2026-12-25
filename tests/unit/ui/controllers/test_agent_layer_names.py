# -*- coding: utf-8 -*-
"""The cards and the steps of the agent name a layer by its name, whatever the model passed (2026-12-25)."""
import sys
import types

import pytest

from .test_agent_chat_lifecycle import (  # noqa: F401 (fixtures)
    _PKG, FakeCheckpoint, FakeProject, FakeQgsProject, _load, _module, controller, ctrl_module, dock)

pytestmark = pytest.mark.unit

RELIEF, PARCELS, TWIN = "Relief__ada11928_5545", "Parcelles_0b1c2d3e", "Parcelles_9f8e7d6c"


class Node:
    def __init__(self, name="", parent=None):
        self._name, self._parent = name, parent

    def name(self):
        return self._name

    def parent(self):
        return self._parent


class Layer:
    def __init__(self, layer_id, name):
        self.layer_id, self.shown_name, self.modified = layer_id, name, False

    id = lambda self: self.layer_id  # noqa: E731
    name = lambda self: self.shown_name  # noqa: E731
    providerType = lambda self: "memory"  # noqa: E731
    isEditable = isModified = lambda self: self.modified  # noqa: E731


class Project(FakeProject):
    """``layers``: ``{id: (name, "Group/Group in it")}``, '' at the top of the tree."""

    def __init__(self, layers):
        super().__init__()
        root = Node()
        self.layers = {layer_id: Layer(layer_id, name) for layer_id, (name, _path) in layers.items()}
        nodes = {}
        for layer_id, (name, path) in layers.items():
            parent = root
            for group in filter(None, path.split("/")):
                parent = Node(group, parent)
            nodes[layer_id] = Node(name, parent)
        self.tree = types.SimpleNamespace(findLayer=nodes.get)

    def layerTreeRoot(self):
        return self.tree


@pytest.fixture
def layer_names(ctrl_module):  # noqa: F811
    """The module the controller reads, on the project of the test."""
    return sys.modules[f"{_PKG}.adapters.agent.layer_names"]


@pytest.fixture
def project(monkeypatch, ctrl_module):  # noqa: F811
    def fill(layers):
        held = Project(layers)
        monkeypatch.setattr(FakeQgsProject, "project", held)
        return held

    def resolve_layer(reference):
        held = FakeQgsProject.project
        return held.mapLayer(reference) or next(iter(held.mapLayersByName(reference)), None)
    _module(monkeypatch, ".adapters.public_api.operations", resolve_layer=resolve_layer)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsVectorLayer", Layer, raising=False)
    fill({RELIEF: ("Relief", ""), PARCELS: ("Parcelles", ""), "Routes_1": ("Routes", "")})
    return fill


def _call(name, call_id="c1", /, **arguments):
    return sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart(call_id, name, arguments)


def _result(call_id="c1", content="{}"):
    return sys.modules[f"{_PKG}.core.agent.messages"].ToolResultPart(call_id, content)


def test_a_layer_by_its_name_and_any_other_text_as_it_is(project, layer_names):
    assert layer_names.shown(RELIEF) == "Relief"
    assert [layer_names.shown(text) for text in ("Relief", "gone_123", "", None)] == ["Relief", "gone_123", "", ""]


def test_the_layers_of_a_call_and_nothing_else(project, layer_names):
    arguments = {"source_layer": RELIEF, "target_layers": [PARCELS, "Routes"], "buffer": 5, "selected_only": False,
                 "title": RELIEF, "expression": f"overlay_within('{RELIEF}')", "area": RELIEF,
                 "layers": [{"layer": PARCELS, "abstract": PARCELS}]}
    assert layer_names.named(arguments) == {
        "source_layer": "Relief", "target_layers": ["Parcelles", "Routes"], "buffer": 5, "selected_only": False,
        "title": RELIEF, "expression": f"overlay_within('{RELIEF}')", "area": "Relief",
        "layers": [{"layer": "Parcelles", "abstract": PARCELS}]}
    assert arguments["source_layer"] == RELIEF, "the tool runs with the arguments of the model"


def test_the_values_of_an_algorithm_whatever_its_parameters_are_called(project, layer_names):
    values = {"parameters": {"INPUT": RELIEF, "LAYERS": [PARCELS], "SOME": {"INPUT": PARCELS}, "SIZE": 5}, "algorithm_id": RELIEF}
    assert layer_names.named(values, "run_algorithm") == {
        "parameters": {"INPUT": "Relief", "LAYERS": ["Parcelles"], "SOME": {"INPUT": "Parcelles"}, "SIZE": 5},
        "algorithm_id": RELIEF}
    assert layer_names.named(values, "other") == values and layer_names.named(None) == {}


@pytest.mark.parametrize("paths, said", [
    (("2023", "2024"), ["2023", "2024"]),
    (("Lyon/Cadastre", "Nice/Cadastre"), ["Lyon / Cadastre", "Nice / Cadastre"]),  # a group of one name: the way to it
    (("Cadastre", "Cadastre"), [PARCELS[-6:], TWIN[-6:]]),
    (("Cadastre", ""), ["Cadastre", TWIN[-6:]]),  # each by its own place: one out of any group does not hide the other
])
def test_two_layers_of_one_name_are_told_apart(project, layer_names, paths, said):
    project({PARCELS: ("Parcelles", paths[0]), TWIN: ("Parcelles", paths[1])})
    assert [layer_names.shown(layer_id) for layer_id in (PARCELS, TWIN)] == [f"Parcelles ({place})" for place in said]


def test_ids_that_end_alike_are_told_apart_all_the_same(project, layer_names):
    first, second = "Parcelles_a_12345678", "Parcelles_b_12345678"
    project({first: ("Parcelles", ""), second: ("Parcelles", "")})
    assert [layer_names.shown(item) for item in (first, second)] == ["Parcelles (a_12345678)", "Parcelles (b_12345678)"]


@pytest.mark.parametrize("name, arguments, words", [
    ("cross_filter", dict(source_layer=RELIEF, target_layers=[PARCELS, "Routes_1"]), "Filter on Parcelles, Routes by Relief"),
    ("geometry_filter", dict(target_layers=[PARCELS]), "Filter on Parcelles by an area"),
    ("clear_filters", dict(layers=[PARCELS, "Routes"]), "Filters removed from Parcelles, Routes"),
    ("remove_layers", dict(layers=[PARCELS]), "Layers removed: Parcelles"),
    ("join_layers", dict(join_layer=RELIEF, layer=PARCELS), "Relief joined to Parcelles"),
    ("apply_filter", dict(layer_name=PARCELS), "Filter on Parcelles"),
])
def test_the_step_of_a_call(controller, project, name, arguments, words):  # noqa: F811
    assert controller._describe(_call(name, **arguments)) == words


def test_the_question_its_chips_and_what_a_yes_covers(controller, project):  # noqa: F811
    remove = _call("remove_layers", layers=[PARCELS, RELIEF])
    assert controller._confirm_layers(remove) == ["Parcelles", "Relief"]
    question = controller._confirm_text_of(remove)
    assert "Parcelles" in question and PARCELS not in question
    delete = _call("delete_features", layer=PARCELS, expression="a = 1")
    assert PARCELS not in controller._confirm_text_of(delete) and PARCELS not in controller._scope_line(delete)
    assert "Parcelles" in controller._scope_line(delete)
    options = _call("set_layer_options", layers=[{"layer": PARCELS, "opacity": 50}, {"layer": "Routes"}])
    assert controller._confirm_layers(options) == ["Parcelles", "Routes"]


@pytest.mark.parametrize("name, arguments", [
    ("remove_layers", dict(layers=["Parcelles"])), ("export_layers", dict(layers=["Parcelles"], subfolder="x")),
    ("delete_features", dict(layer="Parcelles", expression="a = 1"))])
def test_a_name_two_layers_have_is_asked_about_the_one_the_tool_takes(controller, project, name, arguments):  # noqa: F811
    """« Parcelles » alone: the tool takes the first of that name, and the question did not say which."""
    held = project({PARCELS: ("Parcelles", "2023"), TWIN: ("Parcelles", "2024")})
    first = next(iter(held.mapLayersByName("Parcelles")))
    assert first.id() == PARCELS
    call = _call(name, **arguments)
    assert "Parcelles (2023)" in controller._confirm_text_of(call)
    assert controller._confirm_layers(call) == ["Parcelles (2023)"]
    # A tool that chooses in another way (a vector layer first): what the model wrote, not a guess.
    assert controller._describe(_call("apply_filter", layer_name="Parcelles")) == "Filter on Parcelles"


def test_the_facts_of_a_removal_tell_two_layers_of_one_name_apart(project):
    project({PARCELS: ("Parcelles", "2023"), TWIN: ("Parcelles", "2024")})
    card_facts = sys.modules[f"{_PKG}.adapters.agent.card_facts"]
    assert card_facts.removal_facts([PARCELS, TWIN]) == (["Parcelles (2023)", "Parcelles (2024)"], [], 2)
    for layer in FakeQgsProject.project.layers.values():
        layer.modified = True
    assert card_facts.removal_facts([PARCELS, TWIN]) == ([], ["Parcelles (2023)", "Parcelles (2024)"], 0)


@pytest.fixture
def logged(controller, monkeypatch):  # noqa: F811
    lines = []
    monkeypatch.setattr(controller, "_log_action",
                        lambda call, result, label, keep=True, strong=None: lines.append((label, strong)))
    return lines


def test_a_layer_the_call_removed_or_renamed_keeps_the_name_it_had(controller, project, logged):  # noqa: F811
    remove = _call("remove_layers", layers=[PARCELS])
    controller.on_tool_start(remove)
    project({RELIEF: ("Relief", "")})
    controller.on_tool_end(remove, _result())
    assert logged == [("Layers removed: Parcelles", ("Parcelles",))]
    assert controller._request_calls[-1][3] == "Layers removed: Parcelles"
    # A later question never gives that name to an id the project does not hold any more: another « Parcelles » may be there.
    assert controller._confirm_layers(_call("remove_layers", "c2", layers=[PARCELS])) == [PARCELS]
    rename = _call("rename_layer", "c3", layer=RELIEF, name="MNT")
    controller.on_tool_start(rename)
    project({RELIEF: ("MNT", "")})
    controller.on_tool_end(rename, _result("c3"))
    assert logged[-1][0] == "Relief renamed MNT"


def _write(name):
    catalog = sys.modules[f"{_PKG}.core.agent.tool_catalog"]
    return catalog.ToolSpec(name, "Change something here.", {"type": "object", "properties": {}})


def test_a_recipe_names_the_layer_a_step_removes(ctrl_module, controller, project, logged, monkeypatch):  # noqa: F811
    def remove(arguments):
        project({RELIEF: ("Relief", "")})
        return {"done": ["Parcelles"]}
    monkeypatch.setattr(controller, "tools_and_handlers",
                        lambda values, for_chat=True: ([_write("remove_layers")], {"remove_layers": remove}, []))
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "remove_layers", "arguments": {"layers": [PARCELS]}, "label": "one"}]}]
    controller.run_recipe("r1")
    assert logged == [("Layers removed: Parcelles", ("Parcelles",))]


def test_another_application_too_even_when_the_thread_waits(ctrl_module, controller, project, logged, monkeypatch):  # noqa: F811
    """The line of a change of another application is read before it runs, and kept as read while the chat works."""
    _module(monkeypatch, ".adapters.agent.native_mcp")
    _module(monkeypatch, ".adapters.public_api.map_images", handlers=lambda: {})
    bridge_module = _load(monkeypatch, "ui.controllers.real_agent_mcp_bridge", "ui/controllers/agent_mcp_bridge.py")
    monkeypatch.setattr(bridge_module, "TurnCheckpoint", FakeCheckpoint)
    bridge = bridge_module.AgentMcpBridge(controller, None)
    call = _call("remove_layers", layers=[PARCELS])
    busy = {"now": True}
    monkeypatch.setattr(controller, "chat_busy", lambda: busy["now"])
    said = bridge._said(call, "Claude Desktop")
    project({RELIEF: ("Relief", "")})
    bridge._journal(call, _result(), "Claude Desktop", said)
    assert logged == [] and len(controller._journal_later) == 1
    busy["now"] = False
    controller._flush_journal()
    [(line, names)] = logged
    assert "Layers removed: Parcelles" in line and "Claude Desktop" in line and names == ("Parcelles",)
    # Refused, or « No »: the call did not run, its line is read when it is written, and kept so while the chat works.
    project({PARCELS: ("Parcelles", "")})
    busy["now"] = True
    bridge._journal(call, _result(), "Claude Desktop")
    project({})
    busy["now"] = False
    controller._flush_journal()
    assert logged[-1] == (line, names)


def test_a_line_that_cannot_be_read_does_not_stop_the_other_application(ctrl_module, monkeypatch):  # noqa: F811
    _module(monkeypatch, ".adapters.agent.native_mcp")
    _module(monkeypatch, ".adapters.public_api.map_images", handlers=lambda: {})
    bridge_module = _load(monkeypatch, "ui.controllers.real_agent_mcp_bridge", "ui/controllers/agent_mcp_bridge.py")

    def broken(_call, _client):
        raise RuntimeError("deleted")
    assert bridge_module.AgentMcpBridge(types.SimpleNamespace(said_of=broken), None)._said(None, "x") is None
