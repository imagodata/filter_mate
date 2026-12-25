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
    assert arguments["source_layer"] == RELIEF, "what the tool runs with is not touched"
    more = {"centroid_targets": [PARCELS], "layers_to_filter": [PARCELS], "layers_to_export": [PARCELS], "targets": [PARCELS]}
    assert layer_names.named(more) == {key: ["Parcelles"] for key in more}
    assert layer_names.named({"crs": RELIEF}, "set_project_crs") == {"crs": "Relief"}
    assert layer_names.named({"crs": RELIEF}, "geometry_filter") == {"crs": RELIEF}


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
    (("Cadastre", "Lyon/Cadastre"), [PARCELS[-6:], "Lyon / Cadastre"]),  # « Cadastre » alone would be either of the two
    (("A/2023/Cadastre", "A/2024/Cadastre"), ["2023 / Cadastre", "2024 / Cadastre"]),  # no more of the way than needed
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
    ("delete_features", dict(layer="Parcelles", expression="a = 1")), ("local_copy", dict(layer="Parcelles", action="back"))])
def test_a_name_two_layers_have_is_asked_about_the_one_the_tool_takes(controller, project, name, arguments):  # noqa: F811
    """« Parcelles » alone: the tool takes the first of that name, and the question did not say which."""
    held = project({PARCELS: ("Parcelles", "2023"), TWIN: ("Parcelles", "2024")})
    first = next(iter(held.mapLayersByName("Parcelles")))
    assert first.id() == PARCELS
    call = _call(name, **controller.pin_layers(name, arguments))
    assert "Parcelles (2023)" in controller._confirm_text_of(call)
    assert controller._confirm_layers(call) == ["Parcelles (2023)"]
    # Not fixed (another tool, a call refused for a protected layer of that name): what the model wrote, not a guess.
    assert controller._describe(_call("apply_filter", layer_name="Parcelles")) == "Filter on Parcelles"
    assert controller._describe(_call("remove_layers", layers=["Parcelles"])) == "Layers removed: Parcelles"


def test_what_tells_two_long_names_apart_is_not_cut(controller, project):  # noqa: F811
    long, group = "Parcelles cadastrales " * 5, "Un groupe au nom interminable, qui ne tient pas dans la question"
    project({PARCELS: (long, "2023"), TWIN: (long, "2024")})
    first, second = (controller._confirm_text_of(_call("remove_layers", layers=[layer_id])) for layer_id in (PARCELS, TWIN))
    assert "… (2023)" in first and "… (2024)" in second
    project({PARCELS: (long, group), TWIN: (long, "2024")})
    assert f"… ({PARCELS[-6:]})" in controller._confirm_text_of(_call("remove_layers", layers=[PARCELS]))


def test_the_layers_a_call_removes_empties_or_writes_are_fixed(project, layer_names, monkeypatch):
    twins = {TWIN: ("Parcelles", "2024"), PARCELS: ("Parcelles", "2023"), RELIEF: ("Relief", "")}
    held = project(twins)
    assert layer_names.pinned({"layers": ["Parcelles", "Parcelles", TWIN, RELIEF]}, "remove_layers") == {"layers": [TWIN, RELIEF]}
    assert layer_names.pinned({"layer": "Relief", "expression": "Relief"}, "delete_features") == {
        "layer": RELIEF, "expression": "Relief"}, "one layer has the name now: another may take it before the call runs"
    assert layer_names.pinned({"layers": ["Relief", "Parcelles"], "subfolder": "Parcelles"}, "export_layers") == {
        "layers": [RELIEF, TWIN], "subfolder": "Parcelles"}
    assert layer_names.pinned({"layer": "Relief", "area": "Parcelles"}, "local_copy") == {"layer": RELIEF, "area": "Parcelles"}
    # An export of vector layers alone takes the first vector layer of the name, not the first one.
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsVectorLayer", type("Vector", (Layer,), {}), raising=False)
    held.layers[PARCELS].__class__ = sys.modules["qgis.core"].QgsVectorLayer
    assert layer_names.pinned({"layers": ["Parcelles"], "raster_format": "none"}, "export_layers")["layers"] == [PARCELS]
    assert layer_names.pinned({"layers": ["Parcelles"], "raster_format": "COG"}, "export_layers")["layers"] == [TWIN]


def test_a_layer_fixed_before_is_kept_while_it_has_the_name(project, layer_names):
    held = project({PARCELS: ("Parcelles", "2023"), TWIN: ("Parcelles", "2024"), RELIEF: ("Relief", "")})
    names, before = {"layers": ["Parcelles", "Relief"]}, {"layers": [TWIN, RELIEF]}
    assert layer_names.pinned(names, "remove_layers")["layers"] == [PARCELS, RELIEF]
    assert layer_names.pinned(names, "remove_layers", before) == before
    held.layers[TWIN].shown_name = "Parcelles 2024"
    assert layer_names.pinned(names, "remove_layers", before)["layers"] == [PARCELS, RELIEF]
    del held.layers[PARCELS], held.layers[RELIEF]
    assert layer_names.pinned(names, "remove_layers", before) is names


def test_the_layer_the_agent_just_made_under_the_name_is_the_one_exported_or_emptied(controller, project):  # noqa: F811
    """« Recompute Parcelles, export Parcelles »: the old one went out, its id noted when the turn began."""
    held = project({TWIN: ("Parcelles", ""), RELIEF: ("Relief", "")})
    names, before = {"layers": ["Parcelles"]}, {"layers": [TWIN]}
    assert controller.pin_layers("export_layers", names, before) == before
    made = _call("run_algorithm", "c0", algorithm_id="native:buffer")
    controller.on_tool_start(made)
    for layer_id in (PARCELS, "Parcelles_zz"):
        held.layers[layer_id] = Layer(layer_id, "Parcelles")
    controller.on_tool_end(made, _result("c0"))
    assert controller.pin_layers("export_layers", names, before) == {"layers": ["Parcelles_zz"]}  # the last one made
    assert controller.pin_layers("delete_features", {"layer": "Parcelles"}) == {"layer": "Parcelles_zz"}
    assert controller.pin_layers("export_layers", {"layers": ["Relief"]}) == {"layers": [RELIEF]}
    # « Add the fresh one, remove Parcelles »: the removal is of the one that was there.
    assert controller.pin_layers("remove_layers", names, before) == before


@pytest.mark.parametrize("name, arguments", [
    ("apply_filter", {"layer_name": "Parcelles"}), ("rename_layer", {"layer": "Parcelles", "name": "x"}),
    ("remove_layers", {"layers": [PARCELS]}), ("remove_layers", {"layers": ["gone"]}), ("remove_layers", {"layers": 5}),
    ("remove_layers", {"layers": [{"layer": 1}, 2]}), ("export_layers", {"layers": [RELIEF]}), ("remove_layers", {}),
    ("remove_layers", None), ("delete_features", {"layer": ""})])
def test_the_other_calls_stay_the_very_same(project, layer_names, name, arguments):
    project({PARCELS: ("Parcelles", "2023"), TWIN: ("Parcelles", "2024"), RELIEF: ("Relief", "")})
    assert layer_names.pinned(arguments, name) is arguments


def test_a_layer_without_a_name_is_fixed_too(controller, project):  # noqa: F811
    """The tool takes it for "": the question showed an empty line."""
    project({"_0b1c2d3e": ("", ""), RELIEF: ("Relief", "")})
    call = _call("remove_layers", **controller.pin_layers("remove_layers", {"layers": [""]}))
    assert call.arguments == {"layers": ["_0b1c2d3e"]} and "_0b1c2d3e" in controller._confirm_text_of(call)


def test_a_recipe_kept_from_the_thread_names_the_layer_as_the_model_did(ctrl_module, controller, project, logged):  # noqa: F811
    """« Replace Parcelles by the fresh one », saved as a recipe: the id of the first time is gone at the second."""
    executor = sys.modules[f"{_PKG}.core.agent.tool_executor"].ToolExecutor(
        _catalogue("remove_layers"), {}, pin=controller.pin_layers)
    call = executor.pinned(_call("remove_layers", layers=["Parcelles"]))
    assert call.arguments == {"layers": [PARCELS]} and executor.pinned(call) is call
    controller.on_tool_start(call)
    controller.on_tool_end(call, _result())
    [(name, arguments, *_rest)] = controller._request_calls
    assert (name, arguments) == ("remove_layers", {"layers": ["Parcelles"]})


def test_a_name_a_protected_layer_has_too_is_left_to_the_protection(controller, project, monkeypatch):  # noqa: F811
    """« Parcelles » may be the protected one: the call is refused as before, not turned to the other layer."""
    project({PARCELS: ("Parcelles", "2023"), TWIN: ("Parcelles", "2024")})
    arguments = {"layers": ["Parcelles"]}
    assert controller.pin_layers("remove_layers", arguments) == {"layers": [PARCELS]}
    asked = []
    monkeypatch.setattr(controller, "protection_refusal", lambda call: asked.append((call.name, call.arguments)) or "protected")
    assert controller.pin_layers("remove_layers", arguments) is arguments and asked == [("remove_layers", arguments)]


def test_arguments_that_are_not_what_the_tool_expects_are_said_as_written(controller, project):  # noqa: F811
    assert controller._describe(_call("remove_layers", layers=5)) == "Layers removed: 5"
    assert controller._describe(_call("clear_filters", layers="Parcelles")) == "Filters removed from Parcelles"
    assert controller._confirm_layers(_call("remove_layers", layers=5)) == []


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


def _catalogue(*names):
    catalog = sys.modules[f"{_PKG}.core.agent.tool_catalog"]
    return [tool for tool in catalog.chat_tools() if tool.name in names]


def test_the_steps_a_recipe_asks_together_run_on_the_layers_of_the_question(ctrl_module, controller, project, logged,  # noqa: F811
                                                                            monkeypatch):
    """The first « Parcelles » once removed, the second has its name in the next step: the yes was not for it."""
    held = project({PARCELS: ("Parcelles", "2023"), TWIN: ("Parcelles", "2024")})
    ran, asked = [], []

    def remove(arguments):
        ran.append(("remove", arguments["layers"]))
        for layer_id in arguments["layers"]:
            held.layers.pop(layer_id)
        return {"done": ["Parcelles"]}
    monkeypatch.setattr(controller, "tools_and_handlers", lambda values, for_chat=True: (
        _catalogue("remove_layers", "export_layers"),
        {"remove_layers": remove, "export_layers": lambda arguments: ran.append(("export", arguments["layers"])) or {}}, []))
    controller._ask_user = lambda title, text: asked.append(text) or True
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "remove_layers", "arguments": {"layers": ["Parcelles"]}, "label": "one"},
        {"tool": "export_layers", "arguments": {"layers": ["Parcelles"]}, "label": "two"}]}]
    controller.run_recipe("r1")
    [question, again] = asked
    assert "Layers removed: Parcelles (2023)" in question and "Export of Parcelles (2023)" in question
    assert "2024" not in question and "Parcelles" in again and "remove" not in again
    assert ran == [("remove", [PARCELS]), ("export", [TWIN])] and list(held.layers) == [TWIN]


def test_a_step_whose_layer_is_gone_and_has_no_other_is_not_asked_twice(ctrl_module, controller, project, logged,  # noqa: F811
                                                                        monkeypatch):
    project({PARCELS: ("Parcelles", "")})
    asked = []

    def remove(_arguments):
        project({RELIEF: ("Relief", "")})
        return {"done": []}
    monkeypatch.setattr(controller, "tools_and_handlers",
                        lambda values, for_chat=True: (_catalogue("remove_layers"), {"remove_layers": remove}, []))
    controller._ask_user = lambda title, text: asked.append(text) or True
    step = {"tool": "remove_layers", "arguments": {"layers": ["Parcelles"]}, "label": "one"}
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [step, dict(step)]}]
    controller.run_recipe("r1")
    assert len(asked) == 1 and len(logged) == 2


def test_the_steps_asked_together_keep_the_layer_of_the_list(ctrl_module, controller, project, logged, monkeypatch):  # noqa: F811
    """A step that gives the name to another layer, without the recipe saying so, before the step of the list."""
    held = project({TWIN: ("Parcelles", ""), RELIEF: ("Relief", "")})
    ran, asked = [], []

    def remove(arguments):
        ran.append(("remove", arguments["layers"]))
        held.layers = {PARCELS: Layer(PARCELS, "Parcelles"), TWIN: held.layers[TWIN]}
        return {"done": ["Relief"]}
    monkeypatch.setattr(controller, "tools_and_handlers", lambda values, for_chat=True: (
        _catalogue("remove_layers", "export_layers"),
        {"remove_layers": remove, "export_layers": lambda arguments: ran.append(("export", arguments["layers"])) or {}}, []))
    controller._ask_user = lambda title, text: asked.append(text) or True
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "remove_layers", "arguments": {"layers": ["Relief"]}, "label": "one"},
        {"tool": "export_layers", "arguments": {"layers": ["Parcelles"]}, "label": "two"}]}]
    controller.run_recipe("r1")
    assert len(asked) == 1 and ran == [("remove", [RELIEF]), ("export", [TWIN])]


@pytest.fixture
def bridge_module(ctrl_module, monkeypatch):  # noqa: F811
    _module(monkeypatch, ".adapters.agent.native_mcp")
    _module(monkeypatch, ".adapters.public_api.map_images", handlers=lambda: {})
    module = _load(monkeypatch, "ui.controllers.real_agent_mcp_bridge", "ui/controllers/agent_mcp_bridge.py")
    monkeypatch.setattr(module, "TurnCheckpoint", FakeCheckpoint)
    return module


def test_another_application_removes_the_layer_of_the_question(controller, project, logged, monkeypatch, bridge_module):  # noqa: F811
    """From the call to its line in the thread: the question, the tool and the line are about one layer."""
    held = project({PARCELS: ("Parcelles", "2023"), TWIN: ("Parcelles", "2024")})
    ran, asked = [], []

    def remove(arguments):
        ran.append(list(arguments["layers"]))
        for layer_id in arguments["layers"]:
            held.layers.pop(layer_id)
        return {"done": ["Parcelles"]}
    [tool] = _catalogue("remove_layers")
    monkeypatch.setattr(controller, "tools_and_handlers",
                        lambda values, for_chat=True: ([tool], {"remove_layers": remove}, []))
    monkeypatch.setattr(controller, "_ask_user", lambda title, text: asked.append(text) or True)
    values = types.SimpleNamespace(mcp_enabled=True, mcp_port=1, mcp_token="t", rules={})
    monkeypatch.setattr(bridge_module, "load_settings", lambda: values)
    monkeypatch.setattr(bridge_module, "QApplication", types.SimpleNamespace(activeModalWidget=lambda: None))
    bridge = bridge_module.AgentMcpBridge(controller, None)
    bridge._server = types.SimpleNamespace(serves=lambda port, token: True, client_still_there=lambda: True)
    bridge.sync()
    answer = bridge._run(tool, {"layers": ["Parcelles", "Parcelles"]}, "Claude Desktop")
    assert not answer.is_error and ran == [[PARCELS]] and list(held.layers) == [TWIN]
    [question] = asked
    assert "from the project:\nParcelles (2023)\n\n" in question and "2024" not in question
    [(line, names)] = logged
    assert "Layers removed: Parcelles (2023)" in line and names == ("Parcelles (2023)",)


def test_another_application_too_even_when_the_thread_waits(controller, project, logged, monkeypatch, bridge_module):  # noqa: F811
    """The line of a change of another application is read before it runs, and kept as read while the chat works."""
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


def test_a_line_that_cannot_be_read_does_not_stop_the_other_application(bridge_module):
    def broken(_call, _client):
        raise RuntimeError("deleted")
    assert bridge_module.AgentMcpBridge(types.SimpleNamespace(said_of=broken), None)._said(None, "x") is None
