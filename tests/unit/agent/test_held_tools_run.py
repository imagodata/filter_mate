# -*- coding: utf-8 -*-
"""A tool of the index called before use_tools offered it runs at once, under every barrier of a tool offered; and the
arguments a model writes as text where the schema wants an array or a number are read as such (2026-11-30).

Six takes of the Urumea video with a real model (claude-sonnet-5-5) showed five to seven failed lines a conversation:
find_place, search_open_data, add_elevation, remove_layers, sample_features "not offered yet", then called again at
once by the engine; and ``"limit": "5"``, ``"layers": "[\\"Elevation…\\"]"`` refused as "expected integer/array"."""
import json

import pytest

from core.agent import served
from core.agent.chat_engine import ChatEngine
from core.agent.filtered_zip import filtered_zip
from core.agent.json_schema import coerced, validate
from core.agent.messages import (
    ROLE_ASSISTANT, STOP_END, STOP_TOOL_USE, Message, TextPart, ToolCallPart, ToolResultPart, TurnComplete,
)
from core.agent.permissions import ADVISOR_REFUSAL, ASK, RUN, PermissionPolicy
from core.agent.postures import posture_level
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import AgentSession, run_exchange
from core.agent.tool_catalog import chat_tools
from core.agent.tool_executor import ToolExecutor

pytestmark = pytest.mark.unit

TOOLS = {tool.name: tool for tool in chat_tools()}
CORE = [TOOLS["describe_layer"], TOOLS["apply_filter"]]
HELD = ("sample_features", "remove_layers", "find_place")


def turn(stop, *parts):
    return TurnComplete(Message(ROLE_ASSISTANT, parts), stop)


class Transport:
    def __init__(self):
        self.starts = []

    def start(self, request, parser, on_event):
        self.starts.append((request, on_event))

        class Handle:
            def abort(self):
                pass
        return Handle()

    def emit(self, event):
        self.starts[-1][1](event)


class Listener:
    def __init__(self, accept=True):
        self.log = []
        self.outcomes = []
        self.accept = accept

    def on_text(self, text):
        pass

    def on_tool_start(self, call):
        self.log.append(("start", call.name))

    def on_tool_end(self, call, result):
        self.log.append(("end", call.name, result.is_error))

    def confirm(self, call):
        self.log.append(("confirm", call.name, json.dumps(call.arguments, sort_keys=True)))
        return self.accept

    def on_finished(self, outcome):
        self.outcomes.append(outcome)


class Checkpoint:
    def begin(self, call=None):
        pass

    def commit(self):
        return ()


class Protector:
    def __init__(self, *names):
        self._names = list(names)

    def name_of(self, reference):
        return reference if reference in self._names else None

    def names(self):
        return list(self._names)


def policy_of(posture, rules=None, protected=()):
    policy = PermissionPolicy(level=posture_level(posture), rules=rules,
                              protector=Protector(*protected) if protected else None)
    policy.set_posture(posture)
    policy.sources = {}
    return policy


def chat(policy, accept=True, pin=None):
    """The chat as the controller builds it: the core offered, the rest held; ``auto_offer`` as
    ``AgentChatController._auto_offer_held`` decides (never a tool turned off, never past use_tools set to ask)."""
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), CORE, "S",
                           core={tool.name for tool in CORE})
    ran = []
    handlers = {name: (lambda name: lambda arguments: ran.append((name, arguments)) or {"ok": True})(name)
                for name in TOOLS}
    executor = ToolExecutor(CORE, handlers, pin=pin)
    executor.hold({name: ["open-data"] for name in HELD})
    later = {name: TOOLS[name] for name in HELD}
    offered = []
    box = {}

    def auto_offer(name):
        offered.append(name)
        if policy.turned_off(name) or policy.turned_off("use_tools") or policy.rules.get("use_tools") == "ask":
            return False
        spec = later.pop(name, None)
        if spec is None:
            return False
        box["engine"].offer_tools([spec])
        return True

    transport, listener = Transport(), Listener(accept)
    engine = box["engine"] = ChatEngine(session, executor, transport, listener, Checkpoint(), policy=policy,
                                        auto_offer=auto_offer, respond_system="Read-only index")
    return engine, session, executor, transport, listener, ran, offered


def play(policy, *calls, accept=True, pin=None):
    engine, session, executor, transport, listener, ran, offered = chat(policy, accept, pin)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, *calls))
    answers = session.messages[2].parts
    return answers, ran, listener, offered, session, transport


def sample(limit="5", call_id="c1"):
    return ToolCallPart(call_id, "sample_features", {"layer": "Parcelles", "limit": limit})


def remove(layers, call_id="c1"):
    return ToolCallPart(call_id, "remove_layers", {"layers": layers})


# --- defect 1: the call is the request for its tool ----------------------------------------------------------------

def test_a_held_tool_runs_at_once_with_a_single_line_in_the_thread():
    answers, ran, listener, offered, session, transport = play(policy_of("act"), sample(5))
    assert not answers[0].is_error and ran == [("sample_features", {
        "layer": "Parcelles", "limit": 5, "fields": None, "expression": "", "selected_only": False, "geometry": False})]
    assert listener.log == [("start", "sample_features"), ("end", "sample_features", False)]
    assert offered == ["sample_features"]


def test_it_is_offered_for_the_rest_of_the_conversation_as_use_tools_does():
    """Same effect on the next request, same count of the token diet (``AgentSession.offer``)."""
    _answers, _ran, _listener, _offered, session, transport = play(policy_of("act"), sample(5))
    assert [tool.name for tool in session.tools] == ["describe_layer", "apply_filter", "sample_features"]
    assert b'"sample_features"' in session.next_request().body
    by_use_tools = AgentSession(AnthropicProvider(ProviderConfig("m")), CORE, "S",
                                core={tool.name for tool in CORE})
    by_use_tools.add_user_text("go")
    by_use_tools.offer([TOOLS["sample_features"]])
    assert session._added_at == by_use_tools._added_at == {"sample_features": 1}  # added in the first request


def test_the_same_tool_called_twice_in_a_turn_is_offered_once():
    answers, ran, _listener, offered, _session, _transport = play(policy_of("act"), sample(5), sample(3, "c2"))
    assert offered == ["sample_features"] and len(ran) == 2 and not any(answer.is_error for answer in answers)


def test_the_answer_mode_still_refuses_a_change():
    answers, ran, listener, _offered, _session, _transport = play(policy_of("respond"), remove(["Relief"]))
    assert answers[0].is_error and answers[0].content == ADVISOR_REFUSAL
    assert ran == [] and not [entry for entry in listener.log if entry[0] == "confirm"]


def test_the_answer_mode_still_reads():
    answers, ran, _listener, _offered, _session, _transport = play(policy_of("respond"), sample(5))
    assert not answers[0].is_error and ran


def test_a_mode_change_updates_the_schema_of_the_next_request():
    policy = policy_of("act")
    engine, session, _executor, transport, _listener, _ran, _offered = chat(policy)
    engine.send("Inspect the project")
    first = json.loads(transport.starts[0][0].body)
    assert {tool["name"] for tool in first["tools"]} == {"describe_layer", "apply_filter"}

    policy.set_posture("respond")
    policy.set_level(posture_level("respond"))
    engine.update_context("Respond to the same question")
    now = json.loads(transport.starts[-1][0].body)
    assert [tool["name"] for tool in now["tools"]] == ["describe_layer"]
    assert "Read-only index" in str(now["system"])
    assert "apply_filter" in session.tool_names

    policy.set_posture("propose")
    policy.set_level(posture_level("propose"))
    engine.update_context("Prepare a proposal")
    again = json.loads(transport.starts[-1][0].body)
    assert {tool["name"] for tool in again["tools"]} == {"describe_layer", "apply_filter"}
    assert "Read-only index" not in str(again["system"])


@pytest.mark.parametrize("posture", ["propose", "act"])
def test_a_removal_still_shows_its_card_and_a_no_stays_a_no(posture):
    answers, ran, listener, _offered, _session, _transport = play(policy_of(posture), remove(["Relief"]), accept=False)
    assert ("confirm", "remove_layers", '{"layers": ["Relief"]}') in listener.log
    assert answers[0].is_error and "declined" in answers[0].content and ran == []


def test_a_change_held_is_asked_in_propose_and_runs_on_a_yes():
    answers, ran, listener, _offered, _session, _transport = play(policy_of("propose"), remove(["Relief"]))
    assert ("confirm", "remove_layers", '{"layers": ["Relief"]}') in listener.log
    assert not answers[0].is_error and [name for name, _ in ran] == ["remove_layers"]


def test_a_tool_set_to_always_ask_is_asked_even_for_a_read():
    answers, ran, listener, _offered, _session, _transport = play(
        policy_of("act", rules={"sample_features": "ask"}), sample(5), accept=False)
    assert [entry[:2] for entry in listener.log if entry[0] == "confirm"] == [("confirm", "sample_features")]
    assert answers[0].is_error and ran == []


def test_a_tool_turned_off_is_neither_offered_nor_run():
    answers, ran, _listener, offered, session, _transport = play(policy_of("act", rules={"sample_features": "never"}),
                                                                 sample(5))
    assert offered == ["sample_features"] and "sample_features" not in [tool.name for tool in session.tools]
    assert answers[0].is_error and "turned the tool 'sample_features' off" in answers[0].content and ran == []


def test_while_use_tools_is_set_to_ask_the_call_keeps_its_answer():
    """Audit of 2026-11-30, L11: what use_tools brings is brought by its question only."""
    answers, ran, _listener, _offered, session, _transport = play(policy_of("act", rules={"use_tools": "ask"}),
                                                                  sample(5))
    assert answers[0].is_error and 'call use_tools with "sample_features" first' in answers[0].content
    assert ran == [] and "sample_features" not in [tool.name for tool in session.tools]


def test_a_protected_layer_is_still_refused():
    answers, ran, listener, _offered, _session, _transport = play(policy_of("auto", protected=("Relief",)),
                                                                  remove(["Relief"]))
    assert answers[0].is_error and "protected 'Relief'" in answers[0].content and ran == []
    assert not [entry for entry in listener.log if entry[0] == "confirm"]


def test_invalid_arguments_of_a_tool_never_described_give_its_schema():
    """The model guessed them: the answer says what is wrong and the schema it was never sent; nothing runs."""
    answers, ran, _listener, _offered, _session, _transport = play(policy_of("act"), sample("lots"))
    assert answers[0].is_error and ran == []
    content = answers[0].content
    assert content.startswith("Invalid arguments: $.limit: expected integer")
    assert "sample_features was not described to you before this call; its input schema: " in content
    schema = json.loads(content.split("its input schema: ", 1)[1][:-1])
    known = TOOLS["sample_features"].input_schema
    assert schema == served.undescribed(known) and list(schema["properties"]) == list(known["properties"])
    assert served.descriptions(known) and not served.descriptions(schema)  # references in the published copy


def test_once_sent_the_schema_is_no_longer_repeated():
    engine, session, executor, transport, listener, ran, _offered = chat(policy_of("act"))
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, sample(5)))
    transport.emit(turn(STOP_TOOL_USE, sample("lots", "c2")))  # the second request carried the tool
    answer = session.messages[4].parts[0]
    assert answer.is_error and answer.content == "Invalid arguments: $.limit: expected integer"
    transport.emit(turn(STOP_END, TextPart("done")))
    assert listener.outcomes[0].status == "done"


def test_run_exchange_offers_before_running_too():
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), CORE, "S")
    ran = []
    executor = ToolExecutor(CORE, {"sample_features": lambda arguments: ran.append(arguments) or {"ok": True}})
    executor.hold({"sample_features": ["open-data"]})

    class Scripted:
        def __init__(self):
            self.turns = [turn(STOP_TOOL_USE, sample("5")), turn(STOP_END, TextPart("done"))]

        def send(self, request, session):
            yield self.turns.pop(0)

    def auto_offer(name):
        session.offer([TOOLS[name]])
        executor.offer([TOOLS[name]])
        return True
    result = run_exchange(session, "go", Scripted(), executor, auto_offer=auto_offer)
    assert [call.arguments["limit"] for call in result.calls] == [5] and ran[0]["limit"] == 5
    assert not session.messages[2].parts[0].is_error


# --- defect 2: a text that writes exactly the array or the number the schema wants ---------------------------------

def test_a_limit_written_as_text_runs_as_a_number():
    answers, ran, _listener, _offered, _session, _transport = play(policy_of("act"), sample("5"))
    assert not answers[0].is_error and ran[0][1]["limit"] == 5


def test_a_list_written_as_json_text_is_the_list_on_the_card_and_in_the_handler():
    answers, ran, listener, _offered, _session, _transport = play(policy_of("act"), remove('["Elevation_759a"]'))
    assert ("confirm", "remove_layers", '{"layers": ["Elevation_759a"]}') in listener.log
    assert not answers[0].is_error and ran == [("remove_layers", {"layers": ["Elevation_759a"]})]


def test_a_list_written_as_text_still_meets_the_protection():
    """What the policy reads is what runs: the text of the list named a layer no protection knew."""
    answers, ran, _listener, _offered, _session, _transport = play(policy_of("auto", protected=("Relief",)),
                                                                   remove('["Relief"]'))
    assert answers[0].is_error and "protected 'Relief'" in answers[0].content and ran == []


# --- the layer of the question is the layer of the tool (2026-12-25) --------------------------------------------------

class Project:
    """The layers by their id, and what the chat gives as ``pin``: the first of a name, else the one it gave before."""

    def __init__(self, **layers):
        self.layers, self.read = layers, []

    def __call__(self, tool, arguments, before):
        self.read.append(tool)
        key = {"remove_layers": "layers", "export_layers": "layers", "delete_features": "layer"}.get(tool)
        if key is None:
            return arguments
        held = before[key] if before else ()

        def taken(name):
            same = [layer_id for layer_id, layer_name in sorted(self.layers.items()) if layer_name == name]
            return next(iter([layer_id for layer_id in same if layer_id in held] or same), name)
        given = arguments[key]
        found = [taken(name) for name in given] if isinstance(given, list) else taken(given)
        return arguments if found == given else {**arguments, key: found}


FILTER = ToolCallPart("c0", "apply_filter", {"layer_name": "x", "expression": "1"})  # what a call before the others does


def turn_of(project, *calls, posture="act", change=None, answer=None):
    """What ran and what was asked in a turn of ``calls``; ``change``: what the apply_filter of the turn does to the project,
    ``answer``: what a question does to it."""
    engine, session, executor, transport, listener, ran, _offered = chat(policy_of(posture), pin=project)
    asked = []
    executor._handlers["apply_filter"] = lambda arguments: change() or {}

    def remove_layers(arguments):
        ran.append(arguments["layers"])
        for layer_id in arguments["layers"]:
            project.layers.pop(layer_id)
        return {"ok": True}
    executor._handlers["remove_layers"] = remove_layers
    executor._handlers["export_layers"] = lambda arguments: ran.append(("export", arguments["layers"])) or {}
    engine.offer_tools([TOOLS["remove_layers"], TOOLS["export_layers"]])

    def confirm(call):
        asked.append(call.arguments["layers"])
        if answer is not None:
            answer()
        return True
    listener.confirm = confirm
    listener.confirm_each = lambda calls: asked.append([call.arguments["layers"] for call in calls]) or dict.fromkeys(
        range(len(calls)), True)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, *calls))
    return ran, asked, session


def export(layers, call_id="c1"):
    return ToolCallPart(call_id, "export_layers", {"layers": layers, "subfolder": "out"})


def test_a_name_another_layer_takes_while_the_question_waits_keeps_its_layer():
    project = Project(P5="Parcelles")
    ran, asked, session = turn_of(project, remove(["Parcelles"]), answer=lambda: project.layers.update(P1="Parcelles"))
    assert asked == [["P5"]] and ran == [["P5"]] and project.layers == {"P1": "Parcelles"}
    # What the conversation keeps, and sends back to the model, is the call as the model wrote it.
    [kept] = [part for part in session.messages[1].parts if isinstance(part, ToolCallPart)]
    assert kept.arguments == {"layers": ["Parcelles"]}


@pytest.mark.parametrize("posture, asked", [("auto", []), ("act", [["P5"]])])
def test_the_layer_added_under_the_name_of_the_one_to_remove_stays(posture, asked):
    """« Add the fresh Parcelles, remove Parcelles »: the first of the two by its id went, the new one as well as the other."""
    project = Project(P5="Parcelles")
    ran, questions, _session = turn_of(project, FILTER, remove(["Parcelles"]), posture=posture,
                                       change=lambda: project.layers.update(P1="Parcelles"))
    assert questions == asked and ran == [["P5"]] and project.layers == {"P1": "Parcelles"}


def test_a_layer_renamed_before_its_call_gives_its_place_to_the_one_of_that_name():
    """« Rename Parcelles, add the fresh one, remove Parcelles », in Auto: no question says which."""
    project = Project(P1="Parcelles")
    ran, _asked, _session = turn_of(project, FILTER, remove(["Parcelles"]), posture="auto",
                                    change=lambda: project.layers.update(P1="Parcelles 2023", P2="Parcelles"))
    assert ran == [["P2"]] and project.layers == {"P1": "Parcelles 2023"}


def test_a_yes_for_a_layer_gone_since_is_asked_again_for_the_one_that_has_its_name():
    """« Remove Parcelles, add the fresh one, export Parcelles »: one question for the removal and the export, and the export
    is of the new layer."""
    project = Project(P1="Parcelles")
    ran, asked, _session = turn_of(project, remove(["Parcelles"]), FILTER, export(["Parcelles"], "c2"),
                                   change=lambda: project.layers.update(P2="Parcelles"))
    assert asked == [[["P1"], ["P1"]], ["P2"]] and ran == [["P1"], ("export", ["P2"])]


def test_the_yes_for_several_actions_holds_while_their_layers_are_there():
    project = Project(P5="Parcelles", R="Relief")
    ran, asked, _session = turn_of(project, FILTER, export(["Parcelles"]), remove(["Relief"], "c2"),
                                   change=lambda: project.layers.update(P1="Parcelles"))
    assert asked == [[["P5"], ["R"]]] and ran == [("export", ["P5"]), ["R"]]


def test_layers_that_cannot_be_fixed_do_not_stop_the_call():
    def broken(_tool, _arguments, _before):
        raise RuntimeError("deleted")
    answers, ran, _listener, _offered, _session, _transport = play(policy_of("act"), remove(["Relief"]), pin=broken)
    assert not answers[0].is_error and ran == [("remove_layers", {"layers": ["Relief"]})]


def test_only_a_call_that_can_run_has_its_layers_fixed():
    project = Project(P1="Parcelles", N="")
    executor = ToolExecutor([TOOLS["remove_layers"], TOOLS["delete_features"]], {"delete_features": lambda arguments: {}},
                            pin=project)
    broken = ToolCallPart("c", "remove_layers", {"layers": ["Parcelles"]}, parse_error="bad")
    unknown = ToolCallPart("c", "export_layers", {"layers": ["Parcelles"]})
    # Its schema refuses a layer without a name: fixed first, the call emptied the one that has none.
    unnamed = ToolCallPart("c", "delete_features", {"layer": "", "expression": "true"})
    assert all(executor.pinned(call) is call for call in (broken, unknown, unnamed)) and project.read == []
    assert "too short" in executor.execute(executor.pinned(unnamed)).content


def test_the_names_stay_beside_the_ids():
    """For the recipe, also once the arguments were typed or read again; and for the tool, once no layer has the name."""
    project = Project(P1="Parcelles", P9="Autre")
    executor = ToolExecutor([TOOLS["remove_layers"]], {}, pin=project)
    same, names = remove(["P9"]), {"layers": ["Parcelles"]}
    fixed = executor.pinned(remove(["Parcelles"]))
    assert executor.pinned(same) is same and same.written is None
    assert fixed.arguments == {"layers": ["P1"]} and fixed.written == names
    assert executor.pinned(executor.typed(fixed)) is fixed
    project.layers = {"P2": "Parcelles"}
    assert (executor.pinned(fixed).arguments, executor.pinned(fixed).written) == ({"layers": ["P2"]}, names)
    project.layers = {}
    assert (executor.pinned(fixed).arguments, executor.pinned(fixed).written) == (names, None)


def test_the_export_of_a_combined_delivery_keeps_the_name_of_its_layer():
    """The export runs on the layer the filter was put on; a recipe kept from it finds the layer by its name."""
    calls = []

    def run(call):
        calls.append(call)
        return ToolResultPart(call.call_id, json.dumps({"success": True, "layer_id": "P1", "layer_name": "Parcelles",
                                                        "expression": "a = 1", "package": "x.zip"}))
    filtered_zip("c", {"layer_name": "P1", "expression": "a = 1", "styles": "none", "subfolder": "out", "package_name": "x"}, run)
    export_call = calls[1]
    assert export_call.arguments["layers"] == ["P1"] and export_call.written == {**export_call.arguments, "layers": ["Parcelles"]}
    # Another layer of that name, the first by its id: the delivery is still of the filtered one.
    project = Project(P0="Parcelles", P1="Parcelles")
    executor = ToolExecutor([TOOLS["export_layers"]], {}, pin=project)
    assert executor.pinned(export_call) is export_call


def test_a_yes_for_the_conversation_is_for_the_layer_not_for_its_name():
    policy, project = policy_of("act"), Project(P1="Parcelles")
    executor = ToolExecutor([TOOLS["delete_features"]], {}, pin=project)
    call = ToolCallPart("c", "delete_features", {"layer": "Parcelles", "expression": "a = 1"})
    first = executor.pinned(call)
    assert executor.verdict(first, policy) == ASK
    policy.grant(first.name, first.arguments)
    assert executor.verdict(executor.pinned(call), policy) == RUN
    project.layers = {"P1": "Parcelles 2023", "P2": "Parcelles"}
    assert executor.verdict(executor.pinned(call), policy) == ASK


SCHEMA = {"type": "object", "properties": {
    "limit": {"type": "integer", "minimum": 1, "maximum": 20},
    "ratio": {"type": "number"},
    "layers": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
    "fields": {"anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "null"}]},
    "name": {"type": "string"},
    "either": {"type": ["integer", "string"]},
    "flag": {"type": "boolean"},
    "rows": {"type": "array", "items": {"type": "object", "properties": {"size": {"type": "integer"}}}},
}}


@pytest.mark.parametrize("given, expected", [
    ({"limit": "5"}, {"limit": 5}),
    ({"limit": "-3"}, {"limit": -3}),  # converted, then refused by its minimum: the answer says why
    ({"ratio": "0.5"}, {"ratio": 0.5}),
    ({"ratio": "2"}, {"ratio": 2}),
    ({"ratio": "1e3"}, {"ratio": 1000.0}),
    ({"layers": '["a", "b"]'}, {"layers": ["a", "b"]}),
    ({"layers": '["a", "b", "c"]'}, {"layers": ["a", "b", "c"]}),  # then "at most 2 item(s)", not "expected array"
    ({"fields": '["x"]'}, {"fields": ["x"]}),
    ({"rows": [{"size": "4"}]}, {"rows": [{"size": 4}]}),
])
def test_what_is_converted(given, expected):
    assert coerced(given, SCHEMA) == expected


@pytest.mark.parametrize("given", [
    {"limit": ""}, {"limit": " 5"}, {"limit": "5 "}, {"limit": "05"}, {"limit": "5.0"}, {"limit": "five"},
    {"limit": "5m"}, {"limit": "1" * 40}, {"ratio": "nan"}, {"ratio": "inf"}, {"ratio": "1e999"}, {"ratio": ".5"},
    {"layers": "a"}, {"layers": "a, b"}, {"layers": "[1, 2]"}, {"layers": "[\"a\""}, {"layers": "{}"}, {"layers": ""},
    {"name": "5"}, {"name": '["a"]'}, {"either": "5"}, {"flag": "true"}, {"flag": "yes"}, {"limit": True},
    {"unknown": "5"}, {"limit": 5},
])
def test_nothing_else_is_guessed(given):
    assert coerced(given, SCHEMA) is given


def test_the_value_given_is_never_modified():
    given = {"rows": [{"size": "4"}], "limit": "5"}
    assert coerced(given, SCHEMA) == {"rows": [{"size": 4}], "limit": 5}
    assert given == {"rows": [{"size": "4"}], "limit": "5"}


def test_a_converted_value_that_breaks_a_bound_is_refused_with_the_bound():
    assert validate(coerced({"limit": "50"}, SCHEMA), SCHEMA) == ["$.limit: above the maximum 20"]
    assert validate(coerced({"layers": '["a", "b", "c"]'}, SCHEMA), SCHEMA) == ["$.layers: at most 2 item(s)"]


def test_a_schema_that_makes_no_sense_leaves_the_value_as_it_is():
    given = {"limit": "5"}
    assert coerced(given, {"type": "object", "properties": {"limit": {"anyOf": 3}}}) is given
    assert coerced(given, {"type": "object", "properties": []}) is given


def test_the_executor_types_a_call_and_keeps_the_same_call_when_nothing_changes():
    executor = ToolExecutor([TOOLS["sample_features"]], {})
    same = sample(5)
    assert executor.typed(same) is same
    assert executor.typed(sample("5")).arguments["limit"] == 5
    held = ToolCallPart("c", "remove_layers", {"layers": '["a"]'})
    assert executor.typed(held) is held  # not offered: no schema to read it by
    broken = ToolCallPart("c", "sample_features", {}, parse_error="bad")
    assert executor.typed(broken) is broken


# --- review of 5445d8562 ----------------------------------------------------------------------------------------------

def test_a_tool_use_tools_offers_in_the_same_turn_is_typed_too():
    """use_tools set to ask: the gate leaves the tool held, use_tools of the same turn offers it once allowed, and its
    call, typed when it is handled, runs with 5 and not "5"."""
    from core.agent.families import use_tools_handler
    from core.agent.tool_catalog import USE_TOOLS_TOOL
    policy = policy_of("act", rules={"use_tools": "ask"})
    engine, session, executor, transport, listener, ran, _offered = chat(policy)
    later = {name: TOOLS[name] for name in HELD}
    executor.offer([USE_TOOLS_TOOL], {"use_tools": use_tools_handler(later, engine.offer_tools, known=set(later))})
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, ToolCallPart("c0", "use_tools", {"names": ["sample_features"]}), sample("5")))
    answers = session.messages[2].parts
    assert [entry[:2] for entry in listener.log if entry[0] == "confirm"] == [("confirm", "use_tools")]
    assert not answers[1].is_error and ran[0] == ("sample_features", {
        "layer": "Parcelles", "limit": 5, "fields": None, "expression": "", "selected_only": False, "geometry": False})


def test_the_first_answer_of_a_tool_offered_by_its_call_says_its_skills_as_use_tools_does():
    from core.agent.families import SKILL_NOTE
    answers, _ran, _listener, _offered, _session, _transport = play(policy_of("act"), sample(5), sample(3, "c2"))
    first, second = json.loads(answers[0].content), json.loads(answers[1].content)
    assert first["how_to_use_it"] == {"skills": ["open-data"], "note": SKILL_NOTE}
    assert "how_to_use_it" not in second  # once
    # What it adds, once a conversation for each tool offered this way, with one skill (2026-11-30): 197 characters.
    assert len(answers[0].content) - len(json.dumps({"ok": True})) == 197


def test_no_skill_note_on_an_error():
    answers, _ran, _listener, _offered, _session, _transport = play(policy_of("respond"), remove(["Relief"]))
    assert answers[0].content == ADVISOR_REFUSAL


def test_no_more_tools_offered_in_a_turn_than_use_tools_takes():
    from core.agent.tool_catalog import MAX_USE_TOOLS, ToolSpec
    names = [f"t{index}" for index in range(MAX_USE_TOOLS + 1)]
    executor = ToolExecutor([], {})
    executor.hold({name: [] for name in names})

    def offer(name):
        executor.offer([ToolSpec(name, "A tool.", {"type": "object"})])
        return True
    assert list(executor.offer_called([ToolCallPart(name, name, {}) for name in names], offer)) == names[:MAX_USE_TOOLS]
    assert executor.is_held(names[-1])


def test_the_schema_is_given_once_a_request_and_the_answer_stays_bounded():
    from core.agent.tool_catalog import ToolSpec
    from core.agent.tool_executor import MAX_RESULT_CHARS
    answers, _ran, _listener, _offered, _session, _transport = play(policy_of("act"), sample("lots"),
                                                                    sample("many", "c2"))
    assert "its input schema" in answers[0].content
    assert answers[1].content == "Invalid arguments: $.limit: expected integer"
    letters = "bcdefghijklmnopqrstuvwxyzBCDEFGHIJKLMNOPQRSTUVWXYZ"
    huge = ToolSpec("huge", "A tool.", {"type": "object", "required": ["a"], "properties": {
        name: {"type": "string", "enum": ["x" * 200]} for name in letters}})
    executor = ToolExecutor([], {"huge": lambda arguments: {}})
    executor.offer([huge])
    content = executor.execute(ToolCallPart("c", "huge", {})).content
    assert content == "Invalid arguments: $.a: required"  # a schema past the bound is left out, not cut
    many = ToolSpec("many", "A tool.", {"type": "object", "properties": {
        name: {"enum": ["v" * 1000]} for name in "abcdefghij"}})
    executor.offer([many], {"many": lambda arguments: {}})
    long = executor.execute(ToolCallPart("c", "many", {name: "w" for name in "abcdefghij"})).content
    assert long.startswith("Invalid arguments: $.a: expected one of") and len(long) == MAX_RESULT_CHARS


def test_an_object_or_array_branch_of_any_of_is_typed():
    raster = coerced({"source_layer": "Relief", "target_layers": ["P"], "raster_selection": {"minimum": "100"}},
                     TOOLS["cross_filter"].input_schema)
    assert raster["raster_selection"] == {"minimum": 100}
    rules = coerced({"layer": "P", "mode": "rules", "rules": [{"color": "#f00", "width": "0.5"}]},
                    TOOLS["set_layer_style"].input_schema)
    assert rules["rules"] == [{"color": "#f00", "width": 0.5}]
    assert coerced({"raster_selection": None}, TOOLS["cross_filter"].input_schema)["raster_selection"] is None


def test_a_text_a_branch_of_any_of_takes_as_text_is_never_converted():
    """A schema of a connector: "4053" refused by the minLength of its text branch is still a text, not 4053."""
    schema = {"type": "object", "properties": {
        "code": {"anyOf": [{"type": "string", "minLength": 5}, {"type": "integer"}]},
        "both": {"type": ["string", "integer"], "maxLength": 2}}}
    given = {"code": "4053", "both": "4053"}
    assert coerced(given, schema) is given


def test_the_summary_of_a_compaction_reads_a_list_written_as_text():
    from core.agent.compaction import _line
    from core.agent.messages import ROLE_USER
    exchange = [Message(ROLE_USER, (TextPart("enlève le relief"),)),
                Message(ROLE_ASSISTANT, (ToolCallPart("c1", "remove_layers", {"layers": '["Relief", "Pente"]'}),
                                         ToolCallPart("c2", "remove_layers", {"layers": "Ombrage"}),
                                         ToolCallPart("c3", "remove_layers", {"layers": ["Fond"]})))]
    line = _line(exchange, ["remove_layers"])
    assert "changed: remove_layers Relief, Pente; remove_layers Ombrage; remove_layers Fond" in line
