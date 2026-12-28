# -*- coding: utf-8 -*-
"""One argument under two names, and an argument no tool lists (2026-11-29).

apply_filter and preview_filter name their layer ``layer_name`` where the other tools say ``layer``: a call that
says ``layer`` cost a turn ("$.layer_name: required"). It runs now, handed under the documented name to everything
that reads it. ``source`` of apply_filter was the tag of a REST or stdio MCP caller, which the plugin no longer has: a
call that still gives one runs.
"""
import json

import pytest

from core.agent.chat_engine import ChatEngine
from core.agent.json_schema import validate
from core.agent.messages import ROLE_ASSISTANT, STOP_END, STOP_TOOL_USE, Message, TextPart, ToolCallPart, TurnComplete
from core.agent.permissions import AUTONOMOUS, PROTECTED, RUN, PermissionPolicy
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import AgentSession, run_exchange
from core.agent.tool_catalog import (
    ARGUMENT_ALIASES, alias_conflicts, chat_tools, documented_arguments, load_catalog,
)
from core.agent.tool_executor import ToolExecutor
from core.agent.tool_schema import for_model

from .test_chat_engine import Checkpoint, Listener, Transport
from .test_permissions import Protector

pytestmark = pytest.mark.unit

FILTERS = ("apply_filter", "preview_filter")
EXPRESSION = '"pop" > 3'


def chat_tool(name):
    return next(tool for tool in chat_tools() if tool.name == name)


def filter_tools():
    return [chat_tool(name) for name in FILTERS]


def turn(stop, *parts):
    return TurnComplete(Message(ROLE_ASSISTANT, parts), stop)


def executor(seen):
    return ToolExecutor(filter_tools(), {name: (lambda tool: lambda arguments: seen.append((tool, arguments)) or {
        "success": True})(name) for name in FILTERS})


def session():
    return AgentSession(AnthropicProvider(ProviderConfig("m")), filter_tools(), "S")


class FakeTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.bodies = []

    def send(self, request, _session):
        self.bodies.append(json.loads(request.body))
        return self.responses.pop(0)


class TestSourceOfApplyFilter:
    def test_apply_filter_takes_no_label_of_who_filters(self):
        """``source``: the label the REST API and the stdio server wrote on a filter; the chat never listed it."""
        offered = chat_tool("apply_filter")
        assert list(offered.input_schema["properties"]) == ["layer_name", "expression", "operator"]
        assert offered.input_schema["required"] == ["layer_name", "expression"]

    def test_the_other_tools_are_the_catalog_as_it_is(self):
        offered = {tool.name: tool for tool in chat_tools()}
        embedded = {tool.name: tool for tool in chat_tools(chat_descriptions=False)}
        for tool in load_catalog():
            actual = offered[tool.name].input_schema
            if tool.name == "export_layers":
                shared = embedded[tool.name].input_schema
                properties = dict(shared["properties"])
                raster = properties["raster_format"]
                chat_raster = actual["properties"]["raster_format"]
                assert chat_raster["enum"] == [*raster["enum"], "none"]
                assert dict(actual, properties=dict(actual["properties"], raster_format=raster)) == shared
                assert properties.pop("expected_subset")["type"] == "string"
                actual = dict(shared, properties=properties)
            assert actual == tool.input_schema, tool.name

    def test_a_call_that_still_gives_one_runs_and_none_is_made_up(self):
        seen = []
        given = {"layer_name": "communes", "expression": EXPRESSION, "source": "mcp"}
        assert not executor(seen).execute(ToolCallPart("c1", "apply_filter", given)).is_error
        assert not executor(seen).execute(ToolCallPart("c2", "apply_filter", {
            "layer_name": "communes", "expression": EXPRESSION})).is_error
        assert seen[0][1]["source"] == "mcp"  # passed on as given; the handler of the plugin does not read it
        assert seen[1][1] == {"layer_name": "communes", "expression": EXPRESSION, "operator": None}
        # Nothing checks a tag nobody reads any more: a null a model writes for it no longer costs a turn.
        assert validate(dict(given, source=None), chat_tool("apply_filter").input_schema) == []


class TestLayerIsLayerName:
    def test_only_the_two_tools_that_say_layer_name(self):
        assert {name: ARGUMENT_ALIASES[name] for name in FILTERS} == {name: {"layer": "layer_name"} for name in FILTERS}
        assert set(ARGUMENT_ALIASES) == set(FILTERS) | {"create_widget"} | set(TestModuleIsModuleId.TOOLS)
        for name in FILTERS:  # the documented name is the only one a schema says: nothing more is sent
            properties = for_model(chat_tool(name).input_schema)["properties"]
            assert "layer_name" in properties and "layer" not in properties
            assert "layer_name" in chat_tool(name).input_schema["required"]

    @pytest.mark.parametrize("name", FILTERS)
    def test_layer_alone_is_read_as_layer_name(self, name):
        given = {"layer": "communes", "expression": EXPRESSION}
        assert validate(given, chat_tool(name).input_schema) == ["$.layer_name: required"]  # what cost a turn
        renamed = documented_arguments(name, given)
        assert renamed == {"layer_name": "communes", "expression": EXPRESSION}
        assert given == {"layer": "communes", "expression": EXPRESSION}  # the call of the model is not changed in place
        assert validate(renamed, chat_tool(name).input_schema) == []

    @pytest.mark.parametrize("name", FILTERS)
    def test_the_same_value_twice_is_one_argument(self, name):
        given = {"layer": "communes", "layer_name": "communes", "expression": EXPRESSION}
        assert alias_conflicts(name, given) == []
        assert documented_arguments(name, given) == {"layer_name": "communes", "expression": EXPRESSION}

    @pytest.mark.parametrize("name", FILTERS)
    @pytest.mark.parametrize("empty", [None, ""])
    def test_a_null_or_an_empty_text_is_a_name_not_given(self, name, empty):
        wanted = {"layer_name": "communes", "expression": EXPRESSION}
        for given in ({"layer": "communes", "layer_name": empty, "expression": EXPRESSION},
                      {"layer_name": empty, "layer": "communes", "expression": EXPRESSION},
                      {"layer": empty, "layer_name": "communes", "expression": EXPRESSION}):  # ran before, runs still
            assert alias_conflicts(name, given) == []
            assert documented_arguments(name, given) == wanted
        assert documented_arguments(name, {"layer": empty, "expression": EXPRESSION}) == {"expression": EXPRESSION}

    def test_the_arguments_keep_their_order(self):
        """What is written from them (a recipe, the words of a card) reads as the model wrote it."""
        assert list(documented_arguments("apply_filter", {"layer": "c", "expression": EXPRESSION, "operator": "AND"})) == [
            "layer_name", "expression", "operator"]
        assert list(documented_arguments("apply_filter", {"expression": EXPRESSION, "layer": "c"})) == [
            "expression", "layer_name"]

    @pytest.mark.parametrize("name", FILTERS)
    def test_a_value_of_another_type_is_still_refused_under_the_documented_name(self, name):
        renamed = documented_arguments(name, {"layer": ["communes"], "expression": EXPRESSION})
        assert validate(renamed, chat_tool(name).input_schema) == ["$.layer_name: expected string"]

    def test_the_other_tools_and_the_calls_without_an_alias_are_untouched(self):
        for name, given in (("describe_layer", {"layer": "communes"}), ("zoom_to", {"layer": "communes"}),
                            ("apply_filter", {"layer_name": "communes", "expression": EXPRESSION}),
                            ("apply_filter", "not an object"), ("apply_filter", None)):
            assert documented_arguments(name, given) is given
            assert alias_conflicts(name, given) == []

    @pytest.mark.parametrize("name", FILTERS)
    def test_two_names_that_disagree_are_answered_and_nothing_runs(self, name):
        seen = []
        given = {"layer": "routes", "layer_name": "communes", "expression": EXPRESSION}
        assert documented_arguments(name, given) is given  # never run on one of the two layers
        call = ToolCallPart("c1", name, given)
        result = executor(seen).execute(call)
        assert result.is_error and seen == []
        assert result.content == ("Invalid arguments: $.layer: the same argument as layer_name, with another value: "
                                  "give layer_name only")
        # Like any invalid call: it only answers its mistake, so nobody is asked about it nor told it is refused.
        assert executor(seen).verdict(call, PermissionPolicy()) == RUN
        assert executor(seen).verdict(call, PermissionPolicy(protector=Protector("communes", "routes"))) == RUN

    def test_the_executor_alone_still_asks_for_the_documented_name(self):
        """Renamed where the calls of a model turn are handed (the session), not in the executor: another way in (a
        recipe) that validates a call before its guards must not see it turn valid after them."""
        seen = []
        result = executor(seen).execute(ToolCallPart("c1", "apply_filter", {"layer": "communes", "expression": EXPRESSION}))
        assert result.is_error and "$.layer_name: required" in result.content and seen == []


class TestTheSessionHandsTheDocumentedName:
    def test_the_calls_handed_say_layer_name_and_the_history_keeps_what_the_model_wrote(self):
        chat = session()
        chat.add_user_text("go")
        written = ToolCallPart("c1", "apply_filter", {"layer": "communes", "expression": EXPRESSION})
        other = ToolCallPart("c2", "preview_filter", {"layer_name": "routes", "expression": EXPRESSION})
        decision = chat.accept_turn(turn(STOP_TOOL_USE, written, other))
        assert [call.call_id for call in decision.calls] == ["c1", "c2"]
        assert decision.calls[0].arguments == {"layer_name": "communes", "expression": EXPRESSION}
        assert decision.calls[1] is other  # nothing to rename: the same call
        assert chat.messages[-1].tool_calls == (written, other)  # the same bytes go back to the provider
        assert written.arguments == {"layer": "communes", "expression": EXPRESSION}

    def test_a_whole_exchange_filters_in_one_turn(self):
        seen = []
        chat = session()
        transport = FakeTransport(
            [turn(STOP_TOOL_USE,
                  ToolCallPart("c1", "preview_filter", {"layer": "communes", "expression": EXPRESSION}),
                  ToolCallPart("c2", "apply_filter", {"layer": "communes", "expression": EXPRESSION}))],
            [turn(STOP_END, TextPart("done"))])
        result = run_exchange(chat, "go", transport, executor(seen))
        assert [(tool, arguments["layer_name"]) for tool, arguments in seen] == [
            ("preview_filter", "communes"), ("apply_filter", "communes")]
        assert all("layer" not in arguments for _tool, arguments in seen)
        assert not any(part.is_error for part in chat.messages[2].parts)
        assert [call.arguments["layer_name"] for call in result.calls] == ["communes", "communes"]
        sent_back = transport.bodies[1]["messages"][1]["content"]  # the turn of the model, as it wrote it
        assert [block["input"] for block in sent_back if block["type"] == "tool_use"] == [
            {"layer": "communes", "expression": EXPRESSION}] * 2

    def test_a_protected_layer_is_protected_under_either_name(self):
        """permissions.CHANGED_LAYERS reads layer_name: the call reaches the policy under that name."""
        seen = []
        chat = session()
        transport, listener = Transport(), Listener(True)
        policy = PermissionPolicy(AUTONOMOUS, protector=Protector("cadastre"))
        engine = ChatEngine(chat, executor(seen), transport, listener, Checkpoint(), policy=policy)
        engine.send("go")
        transport.emit(turn(STOP_TOOL_USE,
                            ToolCallPart("c1", "apply_filter", {"layer": "cadastre", "expression": EXPRESSION}),
                            ToolCallPart("c2", "apply_filter", {"layer": "communes", "expression": EXPRESSION})))
        answers = chat.messages[-1].parts
        assert answers[0].is_error and "'cadastre'" in answers[0].content
        assert not answers[1].is_error
        assert seen == [("apply_filter", {"layer_name": "communes", "expression": EXPRESSION, "operator": None})]
        handed = ToolCallPart("c1", "apply_filter", {"layer_name": "cadastre", "expression": EXPRESSION})
        assert executor(seen).verdict(handed, policy) == PROTECTED

    def test_two_names_that_disagree_run_on_neither_layer_and_ask_nobody(self):
        seen = []
        chat = session()
        transport, listener = Transport(), Listener(True)
        engine = ChatEngine(chat, executor(seen), transport, listener, Checkpoint(),
                            policy=PermissionPolicy(protector=Protector("cadastre")))
        engine.send("go")
        transport.emit(turn(STOP_TOOL_USE, ToolCallPart("c1", "apply_filter", {
            "layer": "cadastre", "layer_name": "communes", "expression": EXPRESSION})))
        answer = chat.messages[-1].parts[0]
        assert answer.is_error and "give layer_name only" in answer.content
        assert seen == [] and not [entry for entry in listener.log if entry[0] == "confirm"]


class TestModuleIdIsModule:
    """set_module and remove_module say ``module_id``, create_widget says ``module``: a model that had just called one
    of the two wrote ``create_widget(module_id=...)`` and was answered an unknown argument (2026-12-08)."""

    GIVEN = {"kind": "range", "layer": "communes", "field": "pop", "module_id": "m1"}

    def test_module_id_is_read_as_module(self):
        schema = chat_tool("create_widget").input_schema
        assert validate(self.GIVEN, schema) == ["$.module_id: unknown argument"]  # what cost a turn
        renamed = documented_arguments("create_widget", self.GIVEN)
        assert renamed == {"kind": "range", "layer": "communes", "field": "pop", "module": "m1"}
        assert validate(renamed, schema) == []

    def test_the_schema_still_says_one_name(self):
        properties = for_model(chat_tool("create_widget").input_schema)["properties"]
        assert "module" in properties and "module_id" not in properties

    def test_two_panels_in_one_call_are_refused(self):
        given = dict(self.GIVEN, module="m2")
        assert alias_conflicts("create_widget", given) == [
            "$.module_id: the same argument as module, with another value: give module only"]


class TestModuleIsModuleId:
    """The other way round (26/12/2026): create_widget says ``module``, the tools of a panel say ``module_id``. In a
    conversation of Simon, after create_widget(module=...), six remove_module(module="m1") ... (module="m6") of one
    turn were each answered "$.module_id: required", and made again the turn after."""

    TOOLS = ("set_module", "remove_module", "split_module", "describe_module")

    def test_every_tool_that_says_module_id_takes_module(self):
        says = {tool.name for tool in chat_tools() if "module_id" in tool.input_schema.get("properties", {})}
        assert says == set(self.TOOLS)
        assert {name: ARGUMENT_ALIASES[name] for name in self.TOOLS} == {name: {"module": "module_id"} for name in self.TOOLS}

    @pytest.mark.parametrize("name", TOOLS)
    def test_module_is_read_as_module_id(self, name):
        schema = chat_tool(name).input_schema
        assert "$.module_id: required" in validate({"module": "m1"}, schema)  # what cost a turn
        renamed = documented_arguments(name, {"module": "m1"})
        assert renamed == {"module_id": "m1"} and validate(renamed, schema) == []

    @pytest.mark.parametrize("name", TOOLS)
    def test_the_schema_still_says_one_name(self, name):
        properties = for_model(chat_tool(name).input_schema)["properties"]
        assert "module_id" in properties and "module" not in properties

    def test_the_other_arguments_keep_their_place_and_their_values(self):
        given = {"module": "m2", "title": "Zones", "place": "top"}
        assert list(documented_arguments("set_module", given).items()) == [
            ("module_id", "m2"), ("title", "Zones"), ("place", "top")]
        same = {"module_id": "m2", "module": "m2", "title": "Zones"}
        assert documented_arguments("set_module", same) == {"module_id": "m2", "title": "Zones"}

    def test_two_panels_in_one_call_are_refused(self):
        given = {"module": "m1", "module_id": "m2"}
        assert alias_conflicts("remove_module", given) == [
            "$.module: the same argument as module_id, with another value: give module_id only"]
        assert documented_arguments("remove_module", given) is given  # answered its mistake, run on neither panel

    def test_six_panels_removed_in_one_turn_run_at_once(self):
        """The turn of the conversation: the calls are handed under the documented name, and each runs."""
        from core.agent.session import _documented
        seen = []
        tool = chat_tool("remove_module")
        runner = ToolExecutor([tool], {"remove_module": lambda arguments: seen.append(arguments) or {"removed": True}})
        for rank in range(1, 7):
            handed = _documented(ToolCallPart(f"c{rank}", "remove_module", {"module": f"m{rank}"}))
            assert not runner.execute(handed).is_error
        assert seen == [{"module_id": f"m{rank}"} for rank in range(1, 7)]


class TestCrossIsSpatial:
    """create_widget made a spatial filter under the name "cross" (the spatial list of 5.1.5) until 21/12/2026. The
    schema says ``spatial`` only; a call that still says ``cross`` (a model that read an older conversation) is handed
    by its turn as ``spatial``, and judged and run so."""

    GIVEN = {"kind": "cross", "layer": "zones", "targets": ["cables"], "display": "nom"}

    def test_the_schema_says_spatial_and_takes_the_arguments_the_list_had(self):
        schema = chat_tool("create_widget").input_schema
        assert validate(self.GIVEN, schema) and validate(dict(self.GIVEN, kind="spatial"), schema) == []
        said = for_model(schema)["properties"]
        assert "spatial" in said["kind"]["enum"] and "cross" not in said["kind"]["enum"]
        assert not [name for name, about in said.items() if "cross" in str(about.get("description", ""))]

    def test_a_turn_hands_it_as_spatial(self):
        assert documented_arguments("create_widget", self.GIVEN) == dict(self.GIVEN, kind="spatial")
        assert self.GIVEN["kind"] == "cross"  # a new object: what the model wrote is not changed

    def test_what_is_judged_is_what_runs(self):
        """The call is renamed where a turn hands it, before the policy reads it: under a level that refuses or asks
        for create_widget, « cross » is refused or asked as « spatial » is, not run as a call its schema refuses."""
        from core.agent.permissions import LEVELS
        from core.agent.session import _documented
        seen = []
        tool = chat_tool("create_widget")
        runner = ToolExecutor([tool], {"create_widget": lambda arguments: seen.append(arguments) or {"made": True}})
        handed = _documented(ToolCallPart("c1", "create_widget", dict(self.GIVEN)))
        spatial = ToolCallPart("c1", "create_widget", dict(self.GIVEN, kind="spatial"))
        assert handed == spatial
        for level in LEVELS:
            assert runner.verdict(handed, PermissionPolicy(level)) == runner.verdict(spatial, PermissionPolicy(level))
        answer = runner.execute(handed)
        assert not answer.is_error, answer.content
        assert [(given["kind"], given["targets"], given["display"]) for given in seen] == [
            ("spatial", ["cables"], "nom")]
        # No recipe replays create_widget (recipes.NOT_KEPT): the executor alone takes no former value
        refused = runner.execute(ToolCallPart("c2", "create_widget", dict(self.GIVEN)))
        assert refused.is_error and "$.kind" in refused.content and len(seen) == 1
        from core.agent.recipes import NOT_KEPT
        assert "create_widget" in NOT_KEPT


class TestOsmTagsWrittenAsText:
    """A model that had not read the schema of add_osm_features wrote its tags as a text and was answered
    "$.tags: expected array": a turn lost (measured in the conversations, 2026-12-28)."""

    @staticmethod
    def handed(text):
        return documented_arguments("add_osm_features", {"tags": text, "area": "communes"})

    @pytest.mark.parametrize("text, tags", [
        ("highway", [{"key": "highway"}]),
        ("building=school", [{"key": "building", "value": "school"}]),
        ("building=school OR amenity=school", [{"key": "building", "value": "school"},
                                               {"key": "amenity", "value": "school"}]),
        ("shop, craft", [{"key": "shop"}, {"key": "craft"}]),
        ("highway|railway", [{"key": "highway"}, {"key": "railway"}]),
        (" amenity = school ; addr:street ", None),  # a key alone after a value: a second value, or a key
        ("addr:street ; amenity = school ", [{"key": "addr:street"}, {"key": "amenity", "value": "school"}]),
        ('"amenity"="hospital"', [{"key": "amenity", "value": "hospital"}]),
    ])
    def test_a_text_that_writes_its_tags_is_their_list(self, text, tags):
        given = {"tags": text, "area": "communes"}
        handed = documented_arguments("add_osm_features", given)
        if tags is None:
            assert handed is given
            return
        assert handed == {"tags": tags, "area": "communes"} and given["tags"] == text
        assert validate(handed, chat_tool("add_osm_features").input_schema) == []

    @pytest.mark.parametrize("text", [
        "", "  ", "highway,", "highway=primary|secondary", "highway=primary,secondary", "highway=primary;secondary",
        "building=school AND amenity=school", "building AND amenity", "not building", "(amenity=school)",
        '[{"key": "amenity"}]', "amenity!=school", "amenity~school", "building=*", "amenity=", "=school", "a=b=c",
        'amenity="school', "amenity=school'", "schools in Paris", "amenity=place of worship",
        ",".join(f"k{rank}" for rank in range(11)),
    ])
    def test_a_text_that_would_be_guessed_is_refused_as_before(self, text):
        given = {"tags": text}
        assert documented_arguments("add_osm_features", given) is given
        assert "$.tags: expected array" in validate(given, chat_tool("add_osm_features").input_schema)

    def test_ten_tags_are_read(self):
        assert len(self.handed(",".join(f"k{rank}" for rank in range(10)))["tags"]) == 10

    def test_a_list_and_the_other_tools_are_as_they_were(self):
        given = {"tags": [{"key": "building"}]}
        assert documented_arguments("add_osm_features", given) is given
        other = {"tags": "highway"}
        assert documented_arguments("save_favorite", other) is other

    def test_the_turn_hands_the_list_that_the_card_the_question_and_the_tool_read(self):
        seen = []
        tool = chat_tool("add_osm_features")
        runner = ToolExecutor([tool], {"add_osm_features": lambda arguments: seen.append(arguments) or {"layers": []}})
        chat = AgentSession(AnthropicProvider(ProviderConfig("m")), [tool], "S")
        chat.add_user_text("go")
        written = ToolCallPart("c1", "add_osm_features", {"tags": "highway"})
        handed = chat.accept_turn(turn(STOP_TOOL_USE, written)).calls[0]
        assert handed.arguments == {"tags": [{"key": "highway"}]}
        assert chat.messages[-1].tool_calls == (written,) and written.arguments == {"tags": "highway"}
        listed = ToolCallPart("c1", "add_osm_features", {"tags": [{"key": "highway"}]})
        assert runner.verdict(handed, PermissionPolicy()) == runner.verdict(listed, PermissionPolicy()) != RUN
        assert not runner.execute(handed).is_error and seen[0]["tags"] == [{"key": "highway"}]
