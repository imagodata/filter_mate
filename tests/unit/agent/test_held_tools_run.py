# -*- coding: utf-8 -*-
"""A tool of the index called before use_tools offered it runs at once, under every barrier of a tool offered; and the
arguments a model writes as text where the schema wants an array or a number are read as such (2026-11-30).

Six takes of the Urumea video with a real model (claude-sonnet-5-5) showed five to seven failed lines a conversation:
find_place, search_open_data, add_elevation, remove_layers, sample_features "not offered yet", then called again at
once by the engine; and ``"limit": "5"``, ``"layers": "[\\"Elevation…\\"]"`` refused as "expected integer/array"."""
import json

import pytest

from core.agent.chat_engine import ChatEngine
from core.agent.json_schema import coerced, validate
from core.agent.messages import ROLE_ASSISTANT, STOP_END, STOP_TOOL_USE, Message, TextPart, ToolCallPart, TurnComplete
from core.agent.permissions import ADVISOR_REFUSAL, PermissionPolicy
from core.agent.postures import posture_level
from core.agent.providers import create_provider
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


def chat(policy, accept=True):
    """The chat as the controller builds it: the core offered, the rest held; ``auto_offer`` as
    ``AgentChatController._auto_offer_held`` decides (never a tool turned off, never past use_tools set to ask)."""
    session = AgentSession(create_provider(ProviderConfig("anthropic", "m")), CORE, "S",
                           core={tool.name for tool in CORE})
    ran = []
    handlers = {name: (lambda name: lambda arguments: ran.append((name, arguments)) or {"ok": True})(name)
                for name in TOOLS}
    executor = ToolExecutor(CORE, handlers)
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
                                        auto_offer=auto_offer)
    return engine, session, executor, transport, listener, ran, offered


def play(policy, *calls, accept=True):
    engine, session, executor, transport, listener, ran, offered = chat(policy, accept)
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
    by_use_tools = AgentSession(create_provider(ProviderConfig("anthropic", "m")), CORE, "S",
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
    assert schema == TOOLS["sample_features"].input_schema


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
    session = AgentSession(create_provider(ProviderConfig("anthropic", "m")), CORE, "S")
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
