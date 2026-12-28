# -*- coding: utf-8 -*-
"""The non-blocking conversation: order of the steps, stale events, cancelling, undo points, what a request that
breaks off keeps, new tries."""
import json
import math

import pytest

from core.agent.chat_engine import NO_RETRY_ABOVE, PUSH_NOT_RUN, ChatEngine
from core.agent.messages import (
    ROLE_ASSISTANT, ROLE_USER, STOP_END, STOP_MAX_TOKENS, STOP_REFUSAL, STOP_TOOL_USE, Message, ProviderError,
    StreamFailure, TextDelta, TextPart, ToolCallPart, TurnComplete,
)
from core.agent.permissions import PermissionPolicy
from core.agent.postures import posture_level
from core.agent.providers import create_provider
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import FORGOTTEN_NOTE, NOT_RUN, REASON_NO_ANSWER, AgentSession
from core.agent.tool_catalog import FILTER_AND_EXPORT_ZIP, ToolSpec, chat_tools, skill_tool
from core.agent.tool_executor import ToolExecutor, ToolFailure

pytestmark = pytest.mark.unit

READ = ToolSpec("read", "Read something here.", {"type": "object", "properties": {}}, read_only=True)
WRITE = ToolSpec("write", "Change something here.", {"type": "object", "properties": {}})
EXPORT = ToolSpec("export", "Write a file there.", {"type": "object", "properties": {}}, destructive=True)


def call(name, call_id="c1"):
    return ToolCallPart(call_id, name, {})


def turn(stop, *parts):
    return TurnComplete(Message(ROLE_ASSISTANT, parts), stop)


class Handle:
    def __init__(self):
        self.aborted = False

    def abort(self):
        self.aborted = True


class Transport:
    """Each ``start`` waits until the test feeds it."""

    def __init__(self):
        self.starts = []

    def start(self, request, parser, on_event):
        handle = Handle()
        self.starts.append((request, on_event, handle))
        return handle

    def emit(self, *events, index=-1):
        for event in events:
            self.starts[index][1](event)


class Listener:
    def __init__(self, accept=True):
        self.log = []
        self.outcomes = []
        self.accept = accept
        self.hook = None

    def on_text(self, text):
        self.log.append(("text", text))

    def on_tool_start(self, c):
        self.log.append(("start", c.name))
        if self.hook:
            self.hook()

    def on_tool_end(self, c, result):
        self.log.append(("end", c.name, result.is_error))

    def confirm(self, c):
        self.log.append(("confirm", c.name))
        return self.accept

    def on_finished(self, outcome):
        self.outcomes.append(outcome)


class Checkpoint:
    def __init__(self):
        self.begins = 0
        self.commits = 0
        self.fail = False

    def begin(self, call=None):
        if self.fail:
            raise RuntimeError("no")
        self.begins += 1

    def commit(self):
        self.commits += 1
        return ("layer",) if self.begins else ()


@pytest.fixture
def setup():
    tools = [READ, WRITE, EXPORT]
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    seen = []
    handlers = {tool.name: (lambda name: lambda a: seen.append(name) or {"ok": True})(tool.name) for tool in tools}
    transport, listener, checkpoint = Transport(), Listener(), Checkpoint()
    engine = ChatEngine(session, ToolExecutor(tools, handlers), transport, listener, checkpoint)
    return engine, session, transport, listener, checkpoint, seen


@pytest.mark.parametrize("rule, expected", [("", True), ("ask", False), ("never", False)])
def test_named_report_read_uses_permissions_after_loading_the_requested_skill(rule, expected):
    report = next(tool for tool in chat_tools() if tool.name == "processing_history")
    loader = skill_tool({tool.name for tool in chat_tools()})
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [loader], "S")
    read = []

    def load(_arguments):
        engine.offer_tools([report], {report.name: lambda args: read.append(args["layer"]) or {"run_id": "recorded"}})
        return {"name": "deliver", "instructions": "Read the recorded Processing report."}

    policy = PermissionPolicy(posture_level("respond"), rules={report.name: rule} if rule else {})
    policy.set_posture("respond")
    executor = ToolExecutor([loader], {loader.name: load})
    transport, listener, checkpoint = Transport(), Listener(), Checkpoint()
    engine = ChatEngine(session, executor, transport, listener, checkpoint, policy=policy,
                        layer_names=lambda: {"ndvi-id": "NDVI"})

    assert engine.send("/deliver Donne la source du rapport Markdown du traitement sur la couche NDVI.")
    assert read == (["ndvi-id"] if expected else [])
    assert len(transport.starts) == 1 and not checkpoint.begins
    assert (("start", "processing_history") in listener.log) == expected


@pytest.mark.parametrize("mode, refuse, rules, expected", [
    ("respond", "", {}, []),
    ("propose", "", {}, ["apply_filter", "export_layers"]),
    ("act", "", {}, ["export_layers"]),
    ("auto", "", {}, []),
    ("propose", "apply_filter", {}, ["apply_filter"]),
    ("act", "export_layers", {}, ["export_layers"]),
    ("auto", "", {"export_layers": "never"}, []),
    ("auto", "", {"apply_filter": "never"}, []),
    ("auto", "", {FILTER_AND_EXPORT_ZIP: "ask"}, [FILTER_AND_EXPORT_ZIP]),
    ("auto", "protected", {}, []),
    ("auto", "mode_changed", {}, []),
])
def test_filtered_zip_uses_each_actions_policy(mode, refuse, rules, expected):
    expression = '"dept" = \'31\''
    actions = []

    class DeliveryListener(Listener):
        def confirm(self, tool_call):
            self.log.append(("confirm", tool_call.name))
            return tool_call.name != refuse

        def on_tool_end(self, tool_call, result):
            super().on_tool_end(tool_call, result)
            if refuse == "mode_changed" and tool_call.name == "apply_filter":
                policy.set_posture("respond")
                engine.update_context("Mode changed to Respond.")

    class ProtectedLayer:
        def name_of(self, reference):
            return "Communes" if reference == "Communes" else None

    def apply(arguments):
        actions.append("apply_filter")
        assert arguments["layer_name"] == "Communes" and arguments["expression"] == expression
        return {"success": True, "layer_id": "layer-1", "layer_name": "Communes", "expression": expression}

    def export(arguments):
        actions.append("export_layers")
        assert arguments["layers"] == ["layer-1"] and arguments["expected_subset"] == expression
        assert arguments["zip"] is True and arguments["styles"] == "qml"
        return {"package": "communes_31.zip"}

    names = {FILTER_AND_EXPORT_ZIP, "apply_filter", "export_layers"}
    tools = tuple(tool for tool in chat_tools() if tool.name in names)
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    executor = ToolExecutor(tools, {"apply_filter": apply, "export_layers": export})
    policy = PermissionPolicy(posture_level(mode), rules=rules,
                              protector=ProtectedLayer() if refuse == "protected" else None)
    policy.set_posture(mode)
    transport, listener, checkpoint = Transport(), DeliveryListener(), Checkpoint()
    engine = ChatEngine(session, executor, transport, listener, checkpoint, policy=policy)
    assert engine.send("Filter and deliver a zip")
    transport.emit(turn(STOP_TOOL_USE, ToolCallPart("zip", FILTER_AND_EXPORT_ZIP, {
        "layer_name": "Communes", "expression": expression, "styles": "qml", "package_name": "communes_31",
    })))
    result = next(part for message in session.messages for part in message.parts
                  if getattr(part, "call_id", None) == "zip" and hasattr(part, "is_error"))
    transport.emit(turn(STOP_END, TextPart("Done")))
    assert [row[1] for row in listener.log if row[0] == "confirm"] == expected
    assert checkpoint.begins == len(actions)
    if mode == "respond" or "never" in rules.values() or refuse in ("apply_filter", "protected"):
        assert actions == [] and result.is_error
    elif refuse in ("export_layers", "mode_changed"):
        answer = json.loads(result.content)
        assert actions == ["apply_filter"] and not result.is_error and not answer["exported"]
        reason = "declined" if refuse == "export_layers" else "Answer mode"
        assert answer["filter"]["expression"] == expression and reason in answer["export_error"]
    else:
        answer = json.loads(result.content)
        assert actions == ["apply_filter", "export_layers"] and not result.is_error and answer["exported"]
        assert answer["package"] == "communes_31.zip"


def test_repeated_tool_failures_get_one_summary_without_tools(setup):
    engine, session, transport, listener, checkpoint, seen = setup

    def missing(args):
        seen.append("read")
        raise ToolFailure("The requested source is unavailable.")

    engine._executor._handlers["read"] = missing
    engine.send("Change the layer and check the source")
    transport.emit(turn(STOP_TOOL_USE, call("write", "write1")))
    for index in range(3):
        assert json.loads(transport.starts[-1][0].body)["tools"]
        transport.emit(turn(STOP_TOOL_USE, call("read", f"read{index}")))
    summary = json.loads(transport.starts[-1][0].body)
    assert not summary.get("tools") and "Report which actions succeeded" in summary["system"][0]["text"]
    assert len(transport.starts) == 5
    transport.emit(turn(STOP_TOOL_USE, call("write", "ignored")))
    assert seen == ["write", "read", "read", "read"] and checkpoint.begins == 1
    assert listener.outcomes[-1].reason == REASON_NO_ANSWER
    assert listener.outcomes[-1].kept_steps == 1 and len(transport.starts) == 5
    assert session.messages[-1].parts[0].call_id == "read2"

    engine.send("Check again now")
    assert json.loads(transport.starts[-1][0].body)["tools"]


@pytest.mark.parametrize("progress", ["arguments", "new error", "partial success", "user correction"])
def test_changed_tool_batches_leave_room_for_a_correction(setup, progress):
    engine, session, transport, listener, checkpoint, seen = setup
    lookup = ToolSpec("lookup", "Read a source.", {"type": "object", "properties": {"name": {"type": "string"}}},
                      read_only=True)
    failure = "Source unavailable."

    def lookup_source(args):
        if args.get("name") == "available":
            return {"ok": True}
        raise ToolFailure(failure)

    engine.offer_tools([lookup], {"lookup": lookup_source})
    engine.send("Read the source")
    for index in range(3):
        name = "other" if index == 1 and progress == "arguments" else "requested"
        failure = "Source offline." if index == 1 and progress == "new error" else "Source unavailable."
        calls = [ToolCallPart(f"c{index}", "lookup", {"name": name})]
        if progress == "partial success":
            calls.append(ToolCallPart(f"ok{index}", "lookup", {"name": "available"}))
        transport.emit(turn(STOP_TOOL_USE, *calls))
        if index == 0 and progress == "user correction":
            engine.push("The source has just been connected")

    assert json.loads(transport.starts[-1][0].body)["tools"]
    transport.emit(turn(STOP_TOOL_USE, ToolCallPart("corrected", "lookup", {"name": "available"})))
    assert not session.messages[-1].parts[0].is_error
    transport.emit(turn(STOP_END, TextPart("Source available.")))
    assert listener.outcomes[-1].status == "done"


def _skill_setup(setup, handler=None):
    from core.agent.skills import load
    engine, session, transport, listener, checkpoint, seen = setup
    tool = skill_tool({'ask_user'})
    def loaded(args):
        seen.append(args['name'])
        return load(args['name'], {'ask_user'})
    engine.offer_tools([tool], {'load_skill': handler or loaded})
    return engine, session, transport, listener, checkpoint, seen


def test_explicit_skill_is_loaded_before_the_first_provider_request(setup):
    engine, session, transport, listener, checkpoint, seen = _skill_setup(setup)
    assert engine.send('/brainstorm compare two options')
    assert seen == ['brainstorm'] and len(transport.starts) == 1
    assert session.messages[0].text == '/brainstorm compare two options'
    assert session.messages[1].tool_calls[0].name == 'load_skill'
    result = json.loads(session.messages[2].parts[0].content)
    assert result['skill'] == 'brainstorm' and 'instructions' in result
    assert session._turns == 0 and checkpoint.begins == 0
    transport.emit(turn(STOP_END, TextPart('Two options.')))
    assert not engine.busy and listener.outcomes[-1].status == 'done'


@pytest.mark.parametrize('kind', ['unknown', 'disabled', 'declined', 'failed'])
def test_failed_skill_command_never_falls_back_to_a_plain_model_request(setup, kind):
    def unavailable(args):
        raise ValueError('skill changed or was refused')
    engine, session, transport, listener, checkpoint, seen = _skill_setup(
        setup, unavailable if kind == 'failed' else None)
    if kind == 'disabled':
        engine._policy.rules = {'load_skill': 'never'}
    elif kind == 'declined':
        engine._policy.rules = {'load_skill': 'ask'}
        listener.accept = False
    engine.send('/missing' if kind == 'unknown' else '/brainstorm choose')
    assert not transport.starts and not engine.busy and not seen
    assert listener.outcomes[-1].status == 'failed' and not session.messages


def test_repeated_user_skill_loads_recheck_the_handler_without_repeating_the_body(setup):
    engine, session, transport, listener, checkpoint, seen = _skill_setup(setup)
    engine.send('/brainstorm first')
    transport.emit(turn(STOP_END, TextPart('Options')))
    engine.send('/brainstorm refine')
    assert seen == ['brainstorm', 'brainstorm'] and len(transport.starts) == 2
    result = json.loads(session.messages[-1].parts[0].content)
    assert result['already_loaded'] and 'instructions' not in result


def test_cancel_before_a_scheduled_skill_load_runs_nothing(setup):
    engine, session, transport, listener, checkpoint, seen = _skill_setup(setup)
    pending = []
    engine._defer = pending.append
    engine.send('/brainstorm')
    engine.cancel()
    for callback in pending:
        callback()
    assert not seen and not transport.starts and not session.messages


def test_slash_connector_load_still_requires_its_normal_confirmation(setup):
    engine, session, transport, listener, checkpoint, seen = setup
    tool = skill_tool(set(), connectors=[('connector-data', 'External data')], with_skills=False)
    engine.offer_tools([tool], {'load_skill': lambda args: seen.append('connected') or {}})
    listener.accept = False
    engine.send('/connector-data find roads')
    assert not seen and not transport.starts and not engine.busy
    assert ('confirm', 'load_skill') in listener.log


def test_text_only(setup):
    engine, _, transport, listener, checkpoint, _ = setup
    assert engine.send("hello") and engine.busy
    transport.emit(TextDelta("Bon"), TextDelta("jour"), turn(STOP_END, TextPart("Bonjour")))
    assert not engine.busy
    assert listener.log == [("text", "Bon"), ("text", "jour")]
    assert listener.outcomes[0].status == "done" and listener.outcomes[0].changed_layers == ()
    assert checkpoint.begins == 0


def test_checkpoint_receives_the_call_result_when_it_supports_it(setup):
    engine, _session, transport, _listener, checkpoint, _seen = setup
    ended = []
    checkpoint.end_call = lambda call, result: ended.append((call.name, result.is_error))
    engine.send('go')
    transport.emit(turn(STOP_TOOL_USE, ToolCallPart('one', WRITE.name, {})))
    assert ended == [(WRITE.name, False)]


@pytest.mark.parametrize("text", ["", "   "])
def test_nothing_to_send(setup, text):
    assert setup[0].send(text) is False


def test_one_request_at_a_time(setup):
    engine, _, transport, _, _, _ = setup
    assert engine.send("a")
    assert engine.send("b") is False
    assert len(transport.starts) == 1


def test_push_during_streaming_continues_the_exchange_in_order(setup):
    engine, session, transport, listener, checkpoint, _ = setup
    deferred = []
    engine._defer = deferred.append
    assert not engine.push("idle")
    engine.send("go")
    transport.emit(TextDelta("starting"))
    assert not engine.push("  ")
    assert engine.push("first correction") and engine.push("second correction")
    assert len(transport.starts) == 1 and transport.starts[0][2].aborted
    transport.emit(turn(STOP_END, TextPart("old answer")))
    assert engine.busy and not listener.outcomes and checkpoint.commits == 0
    deferred.pop(0)()
    assert [message.text for message in session.messages][-2:] == ["first correction", "second correction"]
    assert session.messages[1].text == "starting"
    assert len(transport.starts) == 2
    transport.emit(turn(STOP_END, TextPart("updated answer")))
    assert not engine.busy and checkpoint.commits == 1 and listener.outcomes[0].status == "done"


def test_push_discards_tool_calls_from_the_aborted_provider_response(setup):
    engine, session, transport, _, checkpoint, seen = setup
    engine.send("go")
    engine.push("do not change the project")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1"), call("write", "2")), index=0)
    assert seen == [] and checkpoint.begins == 0
    assert [message.text for message in session.messages] == ["go", "do not change the project"]
    assert len(transport.starts) == 2


def test_push_between_the_tool_turn_and_its_deferred_execution(setup):
    engine, session, transport, _, checkpoint, seen = setup
    deferred = []
    engine._defer = deferred.append
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write")))
    assert engine.push("leave the layer alone")
    deferred.pop(0)()
    assert not seen and checkpoint.begins == 0
    deferred.pop(0)()
    assert session.messages[-1].text == "leave the layer alone" and len(transport.starts) == 2


def test_push_from_a_running_tool_keeps_its_result_and_skips_the_rest(setup):
    engine, session, transport, listener, checkpoint, seen = setup
    engine._executor._handlers["write"] = lambda args: seen.append("write") or engine.push("leave the rest alone")
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1"), call("write", "2")))
    assert seen == ["write"] and checkpoint.begins == 1
    results = session.messages[2].parts
    assert not results[0].is_error and results[1].content == PUSH_NOT_RUN
    assert session.messages[3].text == "leave the rest alone" and not listener.outcomes
    transport.emit(turn(STOP_END, TextPart("done")))
    assert checkpoint.commits == 1 and listener.outcomes[0].changed_layers == ("layer",)


def test_push_during_permission_question_prevents_the_call(setup):
    engine, session, transport, listener, checkpoint, seen = setup
    listener.confirm = lambda c: engine.push("cancel that export")
    engine.send("export")
    transport.emit(turn(STOP_TOOL_USE, call("export")))
    assert seen == [] and checkpoint.begins == 0
    assert session.messages[2].parts[0].content == PUSH_NOT_RUN
    assert session.messages[3].text == "cancel that export"


def test_stop_returns_undelivered_push_and_clears_it_for_next_exchange(setup):
    engine, session, transport, listener, _, _ = setup
    deferred = []
    engine._defer = deferred.append
    engine.send("go")
    engine.push("correction")
    engine.cancel()
    assert listener.outcomes[0].pending_messages == ("correction",)
    assert not session.messages
    engine.send("another request")
    deferred.pop(0)()  # the aborted request cannot consume the correction in the next exchange
    assert [message.text for message in session.messages] == ["another request"]


def test_failure_of_an_aborted_response_cannot_end_the_steered_request(setup):
    engine, session, transport, listener, _, _ = setup
    engine.send("go")
    engine.push("correction")
    transport.emit(StreamFailure(ProviderError("auth", "refused")), index=0)
    assert engine.busy and not listener.outcomes and session.messages[-1].text == "correction"
    transport.emit(turn(STOP_END, TextPart("updated answer")))
    assert listener.outcomes[0].status == "done"


def test_stop_keeps_delivered_corrections_after_completed_changes(setup):
    engine, session, transport, listener, _, _ = setup
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write")))
    engine.push("keep the current style")
    engine.cancel()
    assert listener.outcomes[0].kept_steps == 1
    assert session.messages[-1].text == "keep the current style"
    assert session.messages[-2].parts[0].call_id == "c1"


def test_push_does_not_reset_the_model_turn_limit(setup):
    from core.agent.session import AgentLimits
    engine, session, transport, listener, _, seen = setup
    session._limits = AgentLimits(max_model_turns=2)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    engine.push("correction")
    transport.emit(turn(STOP_TOOL_USE, call("write", "2")))
    assert seen == ["write"] and listener.outcomes[0].reason == "turn_limit"


def test_tools_then_answer_and_undo_point_before_the_first_write(setup):
    engine, session, transport, listener, checkpoint, seen = setup
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("read", "1"), call("write", "2"), call("write", "3")))
    assert seen == ["read", "write", "write"]
    assert checkpoint.begins == 2  # the checkpoint itself keeps only the first capture
    assert len(transport.starts) == 2
    assert len(session.messages[2].parts) == 3
    transport.emit(turn(STOP_END, TextPart("done")))
    assert listener.outcomes[0].changed_layers == ("layer",) and checkpoint.commits == 1


def test_no_undo_point_no_change(setup):
    engine, session, transport, _, checkpoint, seen = setup
    checkpoint.fail = True
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write")))
    assert seen == [] and session.messages[2].parts[0].is_error


@pytest.mark.parametrize("accept", [True, False])
def test_export_is_confirmed(setup, accept):
    engine, session, transport, listener, _, seen = setup
    listener.accept = accept
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("export")))
    assert ("confirm", "export") in listener.log
    assert bool(seen) is accept
    assert session.messages[2].parts[0].is_error is (not accept)


def test_stop_while_confirming_runs_no_action(setup):
    engine, _session, transport, listener, checkpoint, seen = setup

    def confirm(_call):
        engine.cancel()
        return True

    listener.confirm = confirm
    engine.send("export")
    transport.emit(turn(STOP_TOOL_USE, call("export")))
    assert seen == [] and checkpoint.begins == 0
    assert listener.outcomes[0].status == "cancelled"


def test_stop_before_a_tool_starts_runs_nothing(setup):
    engine, _session, transport, listener, _checkpoint, seen = setup
    listener.hook = engine.cancel
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write")))
    assert seen == []
    assert listener.outcomes[0].status == "cancelled"


@pytest.mark.parametrize("interrupt", ["stop", "push"])
def test_an_undo_point_begun_before_a_call_not_run_is_closed(setup, interrupt):
    # Left open, the recorder would take every layer loaded after it (the user's too) as the turn's (audit L13).
    engine, _session, transport, listener, checkpoint, seen = setup
    ended = []
    checkpoint.end_call = lambda call, result: ended.append((call.name, result.content))
    listener.hook = engine.cancel if interrupt == "stop" else (lambda: engine.push("not that"))
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write")))
    assert seen == [] and checkpoint.begins == 1
    assert ended == [("write", NOT_RUN if interrupt == "stop" else PUSH_NOT_RUN)]


def test_a_layer_protected_while_confirming_is_checked_again(setup):
    from core.agent.permissions import CAREFUL

    engine, session, transport, listener, checkpoint, seen = setup
    protected = []

    class Protection:
        def name_of(self, reference):
            return reference if reference in protected else None

    tool = ToolSpec("apply_filter", "Filter a layer", {"type": "object", "properties": {
        "layer_name": {"type": "string"}}})
    engine._executor.offer([tool], {tool.name: lambda arguments: seen.append(arguments) or {}})
    engine._policy.set_level(CAREFUL)
    engine._policy.protector = Protection()

    def confirm(_call):
        protected.append("roads")
        return True

    listener.confirm = confirm
    engine.send("filter roads")
    transport.emit(turn(STOP_TOOL_USE, ToolCallPart("c1", tool.name, {"layer_name": "roads"})))
    assert seen == [] and checkpoint.begins == 0
    assert session.messages[2].parts[0].is_error


def test_failure_forgets_the_request(setup):
    engine, session, transport, listener, _, _ = setup
    engine.send("go")
    transport.emit(StreamFailure(ProviderError("auth", "bad")))
    assert not engine.busy and session.messages == ()
    assert listener.outcomes[0].status == "failed" and listener.outcomes[0].error.kind == "auth"


def test_truncated_tool_calls_stop(setup):
    engine, _, transport, listener, _, seen = setup
    engine.send("go")
    transport.emit(turn(STOP_MAX_TOKENS, call("write")))
    assert seen == [] and listener.outcomes[0].status == "stopped" and listener.outcomes[0].reason == "truncated"


def test_cancel_while_streaming(setup):
    engine, session, transport, listener, _, _ = setup
    engine.send("go")
    engine.cancel()
    assert transport.starts[0][2].aborted and not engine.busy and session.messages == ()
    assert listener.outcomes[0].status == "cancelled"


def test_an_event_after_cancel_is_ignored(setup):
    engine, _, transport, listener, _, _ = setup
    engine.send("go")
    engine.cancel()
    transport.emit(TextDelta("late"), turn(STOP_END, TextPart("late")))
    assert listener.log == [] and len(listener.outcomes) == 1


def test_an_event_of_an_earlier_request_is_ignored(setup):
    engine, _, transport, listener, _, _ = setup
    engine.send("a")
    engine.cancel()
    engine.send("b")
    transport.emit(TextDelta("old"), index=0)
    assert listener.log == [] and engine.busy


def test_cancel_during_a_tool_waits_for_it_and_runs_no_other(setup):
    engine, session, transport, listener, _, seen = setup
    def write(arguments):
        seen.append("write")
        engine.cancel()
        return {"ok": True}

    engine._executor._handlers["write"] = write
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1"), call("write", "2")))
    assert seen == ["write"]
    assert not engine.busy and listener.outcomes[0].status == "cancelled"
    assert len(transport.starts) == 1
    # The call that ran stays, with its result; the other one is answered as not run, so the turn stays valid.
    assert [m.role for m in session.messages] == [ROLE_USER, ROLE_ASSISTANT, ROLE_USER]
    first, second, note = session.messages[2].parts
    assert (first.call_id, first.is_error) == ("1", False)
    assert (second.call_id, second.content, second.is_error) == ("2", NOT_RUN, True)
    assert "the user clicked Stop" in note.text
    assert listener.outcomes[0].kept_steps == 1


def test_what_changed_before_a_cancel_is_reported(setup):
    engine, _, transport, listener, _, _ = setup
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write")))
    engine.cancel()
    assert listener.outcomes[0].status == "cancelled" and listener.outcomes[0].changed_layers == ("layer",)


def test_a_request_that_cannot_be_sent_is_a_failure(setup):
    engine, session, transport, listener, _, _ = setup

    def broken(*args):
        raise RuntimeError("no")

    transport.start = broken
    assert engine.send("go")
    assert not engine.busy and listener.outcomes[0].status == "failed" and session.messages == ()


def test_a_transport_answering_at_once(setup):
    engine, session, transport, listener, _, _ = setup

    def immediate(request, parser, on_event):
        on_event(turn(STOP_END, TextPart("now")))
        return Handle()

    transport.start = immediate
    engine.send("go")
    assert not engine.busy and listener.outcomes[0].status == "done"
    engine.cancel()
    assert len(listener.outcomes) == 1


def _deferred_engine():
    tools = [READ, WRITE]
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    executor = ToolExecutor(tools, {"read": lambda a: 1, "write": lambda a: 1})
    transport, listener, pending = Transport(), Listener(), []
    return ChatEngine(session, executor, transport, listener, Checkpoint(), defer=pending.append), transport, pending, listener


def test_no_request_leaves_after_stop():
    engine, transport, pending, listener = _deferred_engine()
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("read")))
    pending.pop(0)()  # the tools ran; the next request waits for the event loop
    engine.cancel()   # the click on Stop was queued before it
    pending.pop(0)()
    assert len(transport.starts) == 1 and listener.outcomes[0].status == "cancelled"


def test_stop_then_send_makes_one_request():
    engine, transport, pending, _ = _deferred_engine()
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("read")))
    pending.pop(0)()
    engine.cancel()
    engine.send("again")
    pending.pop(0)()  # the step of the first request
    assert len(transport.starts) == 2


@pytest.mark.parametrize("method", ["on_text", "on_tool_start", "on_tool_end", "on_finished", "confirm"])
def test_a_broken_interface_never_leaves_it_stuck(setup, method):
    engine, _, transport, listener, checkpoint, _ = setup

    def broken(*args):
        raise RuntimeError("widget deleted")

    setattr(listener, method, broken)
    engine.send("go")
    transport.emit(TextDelta("a"), turn(STOP_TOOL_USE, call("export", "1"), call("write", "2")))
    transport.emit(turn(STOP_END, TextPart("done")))
    assert not engine.busy and checkpoint.commits == 1


def test_defer_is_used_between_steps():
    tools = [READ]
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    executor = ToolExecutor(tools, {"read": lambda a: 1})
    transport, listener = Transport(), Listener()
    pending = []
    engine = ChatEngine(session, executor, transport, listener, Checkpoint(), defer=pending.append)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("read")))
    assert listener.log == []  # the tools wait for the event loop
    pending.pop(0)()
    assert listener.log and len(transport.starts) == 1
    pending.pop(0)()
    assert len(transport.starts) == 2


# --- a request that breaks off keeps what it ran ------------------------------------------------------------------

def _engine(provider=None, delays=None):
    """An engine with the three tools; ``delays`` gets ``(seconds, step)`` of each new try instead of running it."""
    tools = [READ, WRITE, EXPORT]
    session = AgentSession(provider or AnthropicProvider(ProviderConfig("m")), tools, "S")
    seen = []
    handlers = {tool.name: (lambda name: lambda a: seen.append(name) or {"ok": True})(tool.name) for tool in tools}
    transport, listener = Transport(), RetryListener()
    delay = (lambda seconds, step: delays.append((seconds, step))) if delays is not None else (
        lambda seconds, step: step())
    engine = ChatEngine(session, ToolExecutor(tools, handlers), transport, listener, Checkpoint(), delay=delay)
    return engine, session, transport, listener, seen


class RetryListener(Listener):
    def __init__(self):
        super().__init__()
        self.retries = []

    def on_retry(self, seconds, error):
        self.retries.append((seconds, error.kind))


def _cloud():
    """The provider of the agent, with its own rule of the new tries."""
    return create_provider(ProviderConfig("claude-haiku-5-5", api_key="personal-access"))


def check_wire(body):
    """The request is one the service takes: every call answered right after it, no empty message, and roles that
    alternate. Returns the end of the last message of the user."""
    messages = body["messages"]
    roles = [message["role"] for message in messages]
    assert roles[0] == "user" and all(a != b for a, b in zip(roles, roles[1:]))
    for position, message in enumerate(messages):
        assert message["content"]
        uses = [block["id"] for block in message["content"] if block["type"] == "tool_use"]
        if uses:
            following = messages[position + 1]["content"]
            assert [block.get("tool_use_id") for block in following[:len(uses)]] == uses
    return messages[-1]["content"][-1]["text"]


def test_a_failure_at_the_second_turn_keeps_the_first_and_the_next_request_is_valid():
    engine, session, transport, listener, seen = _engine(_cloud())
    engine.send("add the parks")
    transport.emit(turn(STOP_TOOL_USE, TextPart("Adding."), call("read", "1"), call("write", "2")))
    transport.emit(StreamFailure(ProviderError("stream", "The response was cut before its end.")))
    outcome = listener.outcomes[0]
    assert outcome.status == "failed" and outcome.kept_steps == 1 and seen == ["read", "write"]  # a reading is no step
    assert [m.role for m in session.messages] == [ROLE_USER, ROLE_ASSISTANT, ROLE_USER]
    assert "the request to the model failed" in session.messages[-1].text
    engine.send("go on")
    body = json.loads(transport.starts[-1][0].body)
    assert check_wire(body).endswith("go on")
    assert "broke off here" in json.dumps(body)


def test_a_stop_during_a_tool_leaves_a_valid_conversation():
    engine, session, transport, listener, seen = _engine(_cloud())
    def write(arguments):
        seen.append("write")
        engine.cancel()
        return {"ok": True}

    engine._executor._handlers["write"] = write
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1"), call("export", "2"), call("read", "3")))
    assert seen == ["write"] and listener.outcomes[0].kept_steps == 1
    engine.send("go on")
    assert check_wire(json.loads(transport.starts[-1][0].body)).endswith("go on")


def test_the_note_replaces_the_turns_left_note():
    engine, session, transport, listener, _ = _engine()
    session._limits = type(session._limits)(max_model_turns=3, warn_turns_left=2)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    assert "model turns left" in session.messages[-1].text
    engine.cancel()
    texts = [part.text for part in session.messages[-1].parts if isinstance(part, TextPart)]
    assert len(texts) == 1 and "broke off here" in texts[0]


def test_a_stop_before_the_tools_of_a_turn_ran_drops_that_turn_and_keeps_the_ones_before():
    pending = []
    tools = [READ, WRITE]
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    executor = ToolExecutor(tools, {"read": lambda a: 1, "write": lambda a: 1})
    transport, listener = Transport(), Listener()
    engine = ChatEngine(session, executor, transport, listener, Checkpoint(), defer=pending.append)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    pending.pop(0)()  # the tools ran
    pending.pop(0)()  # the next request left
    transport.emit(turn(STOP_TOOL_USE, call("write", "2")))  # its tools wait for the event loop: Stop comes first
    engine.cancel()
    pending.pop(0)()
    assert [m.role for m in session.messages] == [ROLE_USER, ROLE_ASSISTANT, ROLE_USER]
    assert session.messages[-1].parts[0].call_id == "1" and listener.outcomes[0].kept_steps == 1


def test_a_stop_while_streaming_after_tools_keeps_them(setup):
    engine, session, transport, listener, _, _ = setup
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    transport.emit(TextDelta("And now"))
    engine.cancel()
    assert transport.starts[1][2].aborted and listener.outcomes[0].status == "cancelled"
    assert listener.outcomes[0].kept_steps == 1 and len(session.messages) == 3


def test_a_refusal_after_tools_keeps_them(setup):
    engine, session, transport, listener, _, _ = setup
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    transport.emit(turn(STOP_REFUSAL, TextPart("No.")))
    outcome = listener.outcomes[0]
    assert outcome.status == "stopped" and outcome.reason == "refused" and outcome.kept_steps == 1
    assert "the model declined to go on" in session.messages[-1].text and len(session.messages) == 3


def test_failed_steps_forget_the_request(setup):
    engine, session, transport, listener, checkpoint, _ = setup
    checkpoint.fail = True  # the write is refused before it runs
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    transport.emit(StreamFailure(ProviderError("auth", "bad")))
    assert listener.outcomes[0].kept_steps == 0 and session.messages == ()


def test_declined_steps_forget_the_request(setup):
    engine, session, transport, listener, _, seen = setup
    listener.accept = False  # the export is refused by the user
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("export", "1")))
    transport.emit(StreamFailure(ProviderError("auth", "bad")))
    assert seen == [] and listener.outcomes[0].kept_steps == 0 and session.messages == ()


def test_a_failure_after_readings_only_forgets_the_request(setup):
    engine, session, transport, listener, _, seen = setup
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("read", "1"), call("read", "2")))
    transport.emit(StreamFailure(ProviderError("auth", "bad")))
    assert seen == ["read", "read"]
    assert listener.outcomes[0].status == "failed" and listener.outcomes[0].kept_steps == 0
    assert session.messages == ()
    engine.send("again")  # the request is sent again whole: the conversation starts clean
    assert [m.role for m in session.messages] == [ROLE_USER]


def test_a_stop_after_readings_only_forgets_the_request(setup):
    engine, session, transport, listener, _, _ = setup
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("read", "1")))
    engine.cancel()
    assert listener.outcomes[0].status == "cancelled" and listener.outcomes[0].kept_steps == 0
    assert session.messages == ()


def test_a_reading_beside_a_change_is_kept_but_not_counted(setup):
    engine, session, transport, listener, _, _ = setup
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("read", "1"), call("write", "2")))
    transport.emit(StreamFailure(ProviderError("auth", "bad")))
    assert listener.outcomes[0].kept_steps == 1 and len(session.messages) == 3


def test_a_bad_request_after_a_change_forgets_the_request_but_counts_the_step():
    engine, session, transport, listener, seen = _engine(_cloud())
    engine.send("add the parks")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    transport.emit(StreamFailure(ProviderError("bad_request", "Too long for the model.", status=400)))
    outcome = listener.outcomes[0]
    assert outcome.status == "failed" and outcome.error.kind == "bad_request"
    assert seen == ["write"] and outcome.kept_steps == 1
    note = FORGOTTEN_NOTE.format(1, "write")
    assert [m.text for m in session.messages] == [note]  # nothing of it stays: it would be refused again
    engine.send("go on")
    assert [m.role for m in session.messages] == [ROLE_USER, ROLE_USER]
    assert check_wire(json.loads(transport.starts[-1][0].body)) == "go on"


def test_another_failure_after_a_change_keeps_the_request(setup):
    engine, session, transport, listener, _, _ = setup
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    transport.emit(StreamFailure(ProviderError("auth", "bad")))
    assert listener.outcomes[0].kept_steps == 1 and len(session.messages) == 3


def test_the_roles_alternate_for_the_user_after_a_request_that_broke_off():
    engine, session, transport, listener, _ = _engine(_cloud())
    engine.send("add the parks")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    transport.emit(StreamFailure(ProviderError("auth", "bad")))  # the step stays, with the note
    engine.send("go on")
    body = json.loads(transport.starts[-1][0].body)
    assert check_wire(body) == "go on"  # also checks that no two messages of the user follow each other
    assert [message["role"] for message in body["messages"]] == ["user", "assistant", "user"]
    result, note, _request = body["messages"][-1]["content"]
    assert result["type"] == "tool_result" and note["text"].startswith("This request broke off here")


# --- a provider busy for a moment is asked again ------------------------------------------------------------------


def test_a_busy_provider_is_asked_again_without_showing_anything_twice():
    delays = []
    engine, session, transport, listener, _ = _engine(delays=delays)
    engine.send("hello")
    transport.emit(StreamFailure(ProviderError("server", "Overloaded", status=529)))
    assert engine.busy and listener.outcomes == [] and listener.retries == [(2.0, "server")]
    seconds, step = delays.pop(0)
    step()
    assert len(transport.starts) == 2
    transport.emit(TextDelta("Bonjour"), turn(STOP_END, TextPart("Bonjour")))
    assert listener.outcomes[0].status == "done"
    assert listener.log == [("text", "Bonjour")]
    assert [m.role for m in session.messages] == [ROLE_USER, ROLE_ASSISTANT]


def test_a_late_event_of_the_failed_response_is_ignored():
    delays = []
    engine, _, transport, listener, _ = _engine(delays=delays)
    engine.send("hello")
    transport.emit(StreamFailure(ProviderError("rate_limit", "slow down", status=429)))
    transport.emit(TextDelta("stale"), index=0)
    assert listener.log == []


def test_two_new_tries_at_most_then_the_failure_keeps_the_tools_run():
    delays = []
    engine, session, transport, listener, _ = _engine(delays=delays)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    for _ in range(2):
        transport.emit(StreamFailure(ProviderError("server", "Overloaded")))
        delays.pop(0)[1]()
    transport.emit(StreamFailure(ProviderError("server", "Overloaded")))
    assert [seconds for seconds, _kind in listener.retries] == [2.0, 6.0] and delays == []
    assert listener.outcomes[0].status == "failed" and listener.outcomes[0].kept_steps == 1
    assert len(transport.starts) == 4 and len(session.messages) == 3


def test_each_model_turn_has_its_own_tries():
    delays = []
    engine, _, transport, listener, _ = _engine(delays=delays)
    engine.send("go")
    transport.emit(StreamFailure(ProviderError("server", "Overloaded")))
    delays.pop(0)[1]()
    transport.emit(turn(STOP_TOOL_USE, call("read", "1")))
    transport.emit(StreamFailure(ProviderError("server", "Overloaded")))
    assert [seconds for seconds, _kind in listener.retries] == [2.0, 2.0]


@pytest.mark.parametrize("status,kind", [(400, "bad_request"), (401, "auth"), (403, "auth"), (404, "bad_request"),
                                         (402, "quota")])
def test_no_new_try_for_what_waiting_does_not_fix(status, kind):
    delays = []
    engine, _, transport, listener, _ = _engine(delays=delays)
    engine.send("hello")
    transport.emit(StreamFailure(ProviderError(kind, "no", status=status)))
    assert delays == [] and listener.retries == [] and listener.outcomes[0].status == "failed"


def test_no_new_try_once_text_was_shown():
    delays = []
    engine, _, transport, listener, _ = _engine(delays=delays)
    engine.send("hello")
    transport.emit(TextDelta("Bon"), StreamFailure(ProviderError("server", "Overloaded")))
    assert delays == [] and listener.outcomes[0].status == "failed"


@pytest.mark.parametrize("transient", [True, False])
def test_a_network_failure_is_tried_again_when_it_may_pass(transient):
    delays = []
    engine, _, transport, listener, _ = _engine(delays=delays)
    engine.send("hello")
    transport.emit(StreamFailure(ProviderError("network", "reset", transient=transient)))
    assert bool(delays) is transient and (listener.outcomes == []) is transient


@pytest.mark.parametrize("retry_after,wait", [(12.0, 12.0), (60.0, 60.0), (NO_RETRY_ABOVE, NO_RETRY_ABOVE), (0.0, 0.0),
                                              (-3.0, 2.0), (math.nan, 2.0)])
def test_the_wait_follows_retry_after_up_to_a_bound(retry_after, wait):
    """The service counts by minute: cut to 30 s, the new try was refused again (audit of 2026-12-26)."""
    delays = []
    engine, _, transport, listener, _ = _engine(delays=delays)
    engine.send("hello")
    transport.emit(StreamFailure(ProviderError("rate_limit", "slow down", status=429, retry_after=retry_after)))
    assert delays[0][0] == wait and listener.retries == [(wait, "rate_limit")]


@pytest.mark.parametrize("retry_after", [NO_RETRY_ABOVE + 1, 3600.0, math.inf])
@pytest.mark.parametrize("kind", ["rate_limit", "server"])
def test_no_new_try_when_the_provider_asks_to_come_back_much_later(kind, retry_after):
    delays = []
    engine, _, transport, listener, _ = _engine(delays=delays)
    engine.send("hello")
    transport.emit(StreamFailure(ProviderError(kind, "come back tomorrow", status=429, retry_after=retry_after)))
    assert delays == [] and listener.retries == []
    assert not engine.busy and listener.outcomes[0].status == "failed" and listener.outcomes[0].error.kind == kind


def test_stop_during_the_wait_cancels_the_new_try():
    delays = []
    engine, session, transport, listener, _ = _engine(delays=delays)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    transport.emit(StreamFailure(ProviderError("server", "Overloaded")))
    engine.cancel()
    assert not engine.busy and listener.outcomes[0].status == "cancelled" and listener.outcomes[0].kept_steps == 1
    delays.pop(0)[1]()  # the timer fires anyway
    assert len(transport.starts) == 2 and len(listener.outcomes) == 1


def test_a_request_the_provider_cannot_send_shows_its_reason_not_a_generic_failure():
    """A session of the paid service expired in the middle of a conversation: the panel said only "The request could
    not be sent." (audit of 2026-12-06)."""
    from core.agent.messages import RequestNotSent
    engine, session, transport, listener, _ = _engine()
    reason = ProviderError("auth", "Your Cloud session expired. Sign in again.", reason="session")

    def refused():
        raise RequestNotSent(reason)
    session.next_request = refused
    engine.send("hello")
    assert transport.starts == [] and not engine.busy
    assert listener.outcomes[0].status == "failed" and listener.outcomes[0].error is reason


def test_stop_while_the_request_is_built_ends_it_once_and_sends_nothing():
    """A provider renewing its session runs an event loop for seconds: Stop during it ended the request, then the
    failure of the renewal ended it a second time (a failure shown after Stop); a renewal that succeeded sent the
    paid request after Stop."""
    from core.agent.messages import RequestNotSent
    for fails in (True, False):
        engine, session, transport, listener, _ = _engine()
        build = session.next_request

        def stopped_meanwhile(fails=fails, engine=engine, build=build):
            engine.cancel()
            if fails:
                raise RequestNotSent(ProviderError("auth", "expired", reason="session"))
            return build()
        session.next_request = stopped_meanwhile
        engine.send("hello")
        assert [outcome.status for outcome in listener.outcomes] == ["cancelled"]
        assert transport.starts == [] and not engine.busy


def test_a_session_that_refuses_a_new_try_gets_none():
    delays = []
    engine, session, transport, listener, _ = _engine(delays=delays)
    asked = []
    session.retrying = lambda error: asked.append(error) or False
    engine.send("hello")
    failure = ProviderError("server", "inference_unavailable", status=502)
    transport.emit(StreamFailure(failure))
    assert asked == [failure] and delays == [] and listener.retries == [] and len(transport.starts) == 1
    assert listener.outcomes[0].status == "failed" and listener.outcomes[0].error is failure


def test_the_paid_service_is_not_asked_again_after_a_failure_it_may_have_charged():
    """The whole path with the real provider of FilterMate Cloud: 502 ends the request; 429 is asked again under
    the same identifier."""
    engine, _, transport, listener, _ = _engine(_cloud())
    engine.send("hello")
    transport.emit(StreamFailure(ProviderError("server", "inference_unavailable", status=502)))
    assert len(transport.starts) == 1 and listener.outcomes[0].status == "failed"

    engine, _, transport, listener, _ = _engine(_cloud())
    engine.send("hello")
    transport.emit(StreamFailure(ProviderError("rate_limit", "service_busy", status=429)))
    assert len(transport.starts) == 2 and listener.outcomes == []
    assert transport.starts[0][0].headers["X-Request-ID"] == transport.starts[1][0].headers["X-Request-ID"]


def _signed_in_cloud():
    """The real provider of FilterMate Cloud, and what its session is asked for."""
    provider, asked = _cloud(), []
    provider.set_access_token_source(lambda *refused: asked.append(refused) or ("renewed" if refused else "token"))
    return provider, asked


REFUSED = ProviderError("auth", "Session expired or invalid", status=401)


def test_a_session_refused_is_renewed_and_the_turn_asked_once_more_without_a_word():
    provider, asked = _signed_in_cloud()
    delays = []
    engine, _, transport, listener, _ = _engine(provider, delays=delays)
    engine.send("hello")
    transport.emit(StreamFailure(REFUSED))
    assert asked == [(), ("token",)] and len(transport.starts) == 2 and listener.outcomes == []
    assert delays == [] and listener.retries == []  # nothing to wait for, nothing to tell
    assert transport.starts[1][0].headers["Authorization"] == "Bearer renewed"
    transport.emit(StreamFailure(REFUSED), index=0)  # what the first try still says is stale
    assert listener.outcomes == []
    transport.emit(turn(STOP_END, TextPart("Hello")))
    assert listener.outcomes[0].status == "done"


def test_a_session_refused_again_once_renewed_ends_the_request():
    provider, asked = _signed_in_cloud()
    engine, _, transport, listener, _ = _engine(provider)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    transport.emit(StreamFailure(REFUSED))
    transport.emit(StreamFailure(REFUSED))
    assert len(transport.starts) == 3 and len(asked) == 3
    assert listener.outcomes[0].status == "failed" and listener.outcomes[0].error is REFUSED
    assert listener.outcomes[0].kept_steps == 1 and not engine.busy


def test_stop_before_the_new_try_of_a_session_renewed_sends_nothing():
    provider, asked = _signed_in_cloud()
    engine, _, transport, listener, _ = _engine(provider)
    steps = []
    engine._defer = steps.append
    engine.send("hello")
    transport.emit(StreamFailure(REFUSED))
    engine.cancel()
    for step in steps:
        step()
    assert len(transport.starts) == 1 and asked == [()]
    assert [outcome.status for outcome in listener.outcomes] == ["cancelled"]


@pytest.mark.parametrize("status, code", [(409, "request_already_submitted"), (410, "plugin_update_required"),
                                          (413, "request_body_too_large"), (413, "agent_request_too_large")])
def test_a_refusal_that_is_not_about_the_content_keeps_what_the_steps_changed(status, code):
    """A new try refused because the first one had arrived made the conversation forget the steps before it: "go on"
    did them a second time (audit of 2026-12-26)."""
    engine, session, transport, listener, _ = _engine(_cloud())
    engine.send("add the parks")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    transport.emit(StreamFailure(ProviderError("bad_request", code, status=status, code=code)))
    assert listener.outcomes[0].kept_steps == 1 and "broke off here" in session.messages[-1].text
    engine.send("go on")
    assert check_wire(json.loads(transport.starts[-1][0].body)).endswith("go on")


@pytest.mark.parametrize("status", [400, 422, None])
def test_a_request_refused_for_what_it_holds_is_still_forgotten(status):
    engine, session, transport, listener, _ = _engine(_cloud())
    engine.send("add the parks")
    transport.emit(turn(STOP_TOOL_USE, call("write", "1")))
    transport.emit(StreamFailure(ProviderError("bad_request", "invalid_messages", status=status)))
    assert listener.outcomes[0].kept_steps == 1
    assert [m.text for m in session.messages] == [FORGOTTEN_NOTE.format(1, "write")]  # the note, nothing of it


def test_a_request_too_large_does_not_block_the_ones_after_it():
    """Kept for what it changed, a request the service found too large made every later one too large as well."""
    engine, session, transport, listener, _ = _engine(_cloud())
    engine._executor._handlers["read"] = lambda a: {"rows": "r" * 5000}
    engine.send("add the parks")
    transport.emit(turn(STOP_TOOL_USE, call("read", "1"), call("write", "2")))
    transport.emit(StreamFailure(ProviderError("bad_request", "agent_request_too_large", status=413)))
    engine.send("go on")
    body = transport.starts[-1][0].body.decode()
    assert "rrrr" not in body and "taken out to save room: call read again" in body


def _short(code="quota_exhausted"):
    return StreamFailure(ProviderError("quota", code, status=402, code=code, left_micro_usd=42_000,
                                       needed_micro_usd=188_000))


def _read_then_ask(engine, transport):
    """A first request that leaves a long result in the conversation."""
    engine._executor._handlers["read"] = lambda a: {"rows": "r" * 5000}
    engine.send("list the parks")
    transport.emit(turn(STOP_TOOL_USE, call("read", "1")))
    transport.emit(turn(STOP_END, TextPart("There they are.")))


@pytest.mark.parametrize("steps", [0, 1])
def test_units_that_do_not_cover_a_request_make_the_conversation_lighter(steps):
    """Forgotten or kept for its steps, the next request carries what came before: that is what gets lighter."""
    engine, session, transport, listener, _ = _engine(_cloud())
    shortened = []
    session.shorten = lambda: shortened.append(True) or AgentSession.shorten(session)
    _read_then_ask(engine, transport)
    engine.send("add the parks")
    if steps:
        transport.emit(turn(STOP_TOOL_USE, call("write", "2")))
    transport.emit(_short())
    outcome = listener.outcomes[-1]
    assert (outcome.kept_steps, outcome.lightened, shortened) == (steps, True, [True])
    engine.send("go on")
    body = transport.starts[-1][0].body.decode()
    assert "rrrr" not in body and "list the parks" in body and "There they are." in body


def test_a_conversation_with_nothing_to_leave_is_not_said_lighter():
    engine, session, transport, listener, _ = _engine(_cloud())
    engine.send("add the parks")
    transport.emit(_short())
    assert listener.outcomes[-1].lightened is False and session.messages == ()


def test_units_used_up_leave_the_conversation_as_it_was():
    engine, session, transport, listener, _ = _engine(_cloud())
    _read_then_ask(engine, transport)
    before = session.messages
    engine.send("add the parks")
    transport.emit(StreamFailure(ProviderError("quota", "quota_exhausted", status=402, code="quota_exhausted")))
    assert listener.outcomes[-1].lightened is False and session.messages == before


def _large_images(engine, size):
    """The reading tool answers with an image of ``size`` characters, another one each time."""
    from core.agent.tool_executor import WithImages
    seen = []

    def look(arguments):
        seen.append(chr(ord("A") + len(seen)) * size)
        return WithImages({"width": 1024}, (("image/jpeg", seen[-1]),))
    engine._executor._handlers["read"] = look
    return seen


def test_the_oldest_images_leave_a_request_the_service_would_refuse():
    from core.agent.providers.filtermate_cloud import MAX_REQUEST_BYTES
    engine, session, transport, listener, _ = _engine(_cloud())
    told = []
    listener.on_images_left_out = lambda: told.append(len(transport.starts))
    images = _large_images(engine, 600_000)
    engine.send("compare the four maps")
    for rank in range(5):
        transport.emit(turn(STOP_TOOL_USE, call("read", str(rank))))
    sent = [request.body for request, _event, _handle in transport.starts]
    assert len(sent) == 6 and all(len(body) <= MAX_REQUEST_BYTES for body in sent)
    assert [[image.encode() in body for image in images].count(True) for body in sent] == [0, 1, 2, 3, 3, 3]
    assert images[-1].encode() in sent[-1] and images[1].encode() not in sent[-1]
    assert "call the tool again to see it" in session.messages[2].text or "no longer sent" in sent[-1].decode()
    assert told == [4]  # before the request that leaves without it, and once for the whole request
    check = json.loads(sent[-1])["messages"]
    assert [message["role"] for message in check] == ["user"] + ["assistant", "user"] * 5
    transport.emit(turn(STOP_END, TextPart("done")))
    engine.send("again")
    for rank in range(4):
        transport.emit(turn(STOP_TOOL_USE, call("read", str(rank))))
    assert len(told) == 2  # said again for another request


def test_a_new_try_of_a_request_without_its_oldest_images_is_the_same_request():
    """The identifier comes from the bytes: an image taken out for one try and put back for the next would make a
    second request of it, counted twice."""
    engine, _session, transport, _listener, _ = _engine(_cloud())
    _large_images(engine, 900_000)
    engine.send("compare the maps")
    for rank in range(3):
        transport.emit(turn(STOP_TOOL_USE, call("read", str(rank))))
    transport.emit(StreamFailure(ProviderError("network", "reset", transient=True)))
    first, again = transport.starts[-2][0], transport.starts[-1][0]
    assert len(transport.starts) == 5 and first.body == again.body
    assert first.headers["X-Request-ID"] == again.headers["X-Request-ID"]


def test_a_request_too_large_without_images_does_not_leave():
    engine, session, transport, listener, _ = _engine(_cloud())
    assert engine.send("x" * 2_000_001)
    assert transport.starts == [] and not engine.busy
    error = listener.outcomes[0].error
    assert (error.status, error.code) == (413, "request_body_too_large") and session.messages == ()


def test_the_last_image_alone_too_large_ends_the_request_instead_of_asking_for_it_again():
    """Left out, the last image would be asked for again by the model, turn after turn, each one paid."""
    engine, _session, transport, listener, _ = _engine(_cloud())
    _large_images(engine, 2_100_000)
    engine.send("look")
    transport.emit(turn(STOP_TOOL_USE, call("read", "1")))
    assert len(transport.starts) == 1 and listener.outcomes[0].error.status == 413


def test_a_listener_without_on_retry_is_fine():
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [READ], "S")
    transport, listener = Transport(), Listener()
    engine = ChatEngine(session, ToolExecutor([READ], {"read": lambda a: 1}), transport, listener, Checkpoint())
    engine.send("hello")
    transport.emit(StreamFailure(ProviderError("server", "Overloaded")))
    transport.emit(turn(STOP_END, TextPart("ok")))
    assert listener.outcomes[0].status == "done" and len(transport.starts) == 2


def test_a_tool_dropped_at_a_compaction_is_held_again():
    """Token diet, lot 1: the executor answers "call use_tools first" for it, and use_tools may add it again."""
    from core.agent.tool_catalog import ToolSpec
    zoom = ToolSpec("zoom", "Zoom.", {"type": "object"})
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [READ], "S", core={READ.name})
    executor = ToolExecutor([READ], {READ.name: lambda a: {}, "zoom": lambda a: {}})
    executor.hold({"zoom": ["cartography"]})
    released = []
    engine = ChatEngine(session, executor, Transport(), Listener(), Checkpoint(), released=released.extend)
    engine.offer_tools([zoom])
    start = session.add_user_text

    def compacted(text, context=""):
        start(text, context)
        session.dropped = ("zoom",)
    session.add_user_text = compacted
    engine.send("hello")
    assert released == ["zoom"]
    answer = executor.execute(call("zoom")).content
    assert 'call use_tools with "zoom" first' in answer and '"cartography"' in answer


def test_a_context_that_fails_does_not_leave_the_engine_busy(setup):
    """The context is a deferred call run inside send() once the engine is busy: its error refused every later request."""
    engine, session, transport, listener, _checkpoint, _seen = setup
    assert engine.send("first")
    transport.emit(turn(STOP_END, TextPart("ok")))
    before = list(session._messages)

    def broken(full):
        raise RuntimeError("project unreadable")

    assert engine.send("second", broken) is True
    assert not engine.busy
    assert listener.outcomes[-1].status == "failed" and listener.outcomes[-1].kept_steps == 0
    assert session._messages == before  # nothing of the failed request, and the earlier one stays
    assert engine.send("third")  # the next request goes
    assert engine.busy and len(transport.starts) == 2


# --- a slow tool says how long it took (2026-11-23) ----------------------------------------------------------------

@pytest.mark.parametrize("spent, logged", [(0.3, True), (0.1, False)])
def test_a_slow_tool_writes_its_time_in_the_log(monkeypatch, caplog, spent, logged):
    import logging
    from core.agent import chat_engine as engine_module
    clock = iter([100.0, 100.0 + spent])
    monkeypatch.setattr(engine_module.time, "monotonic", lambda: next(clock, 200.0))
    engine, _session, transport, _listener, seen = _engine()
    with caplog.at_level(logging.INFO, logger="FilterMate.agent"):
        engine.send("go")
        transport.emit(turn(STOP_TOOL_USE, call("read")))
    lines = [record.getMessage() for record in caplog.records if record.getMessage().startswith("⏱ agent")]
    assert seen == ["read"]
    assert lines == (["⏱ agent read: 300 ms"] if logged else [])


# --- a tool called before use_tools offered it runs in the same turn (2026-11-25) -------------------------------
# A small model called add_elevation first, was told to call use_tools first, then answered the layer was added.

def _held_engine(auto_offer):
    from core.agent.tool_catalog import ToolSpec
    elev = ToolSpec("elev", "Add elevation.", {"type": "object"})
    seen = []
    run_elev = lambda a: seen.append("elev") or {"ok": True}
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [READ], "S")
    executor = ToolExecutor([READ], {READ.name: lambda a: {}, "elev": run_elev})
    executor.hold({"elev": ["terrain"]})
    transport, listener = Transport(), Listener()
    box = {}

    def offer(name):
        box["offered"].append(name)
        if auto_offer:
            box["engine"].offer_tools([elev], {"elev": run_elev})
        return auto_offer

    box["offered"] = []
    engine = ChatEngine(session, executor, transport, listener, Checkpoint(), auto_offer=offer)
    box["engine"] = engine
    return engine, session, transport, listener, seen, box["offered"]


def test_a_held_tool_is_offered_and_runs_in_the_same_turn():
    engine, session, transport, listener, seen, offered = _held_engine(True)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("elev")))
    assert seen == ["elev"] and offered == ["elev"]
    answers = session.messages[2].parts
    assert len(answers) == 1 and not answers[0].is_error
    # Offered before it runs (2026-11-30): one line, the run; the failure shown first was five to seven failed lines
    # a conversation in the takes of the video.
    assert listener.log.count(("start", "elev")) == 1
    transport.emit(turn(STOP_END, TextPart("done")))
    assert listener.outcomes[0].status == "done" and len(transport.starts) == 2


def test_a_held_tool_declined_by_the_resolver_keeps_its_failure():
    engine, session, transport, _listener, seen, offered = _held_engine(False)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("elev")))
    assert seen == [] and offered == ["elev"]
    assert session.messages[2].parts[0].is_error
    transport.emit(turn(STOP_END, TextPart("done")))


def test_each_action_is_allowed_or_refused_on_its_own():
    """confirm_each ticks every action of a turn one by one: the allowed one runs, the refused one declines."""

    class EachListener(Listener):
        def confirm_each(self, calls):
            assert [call.name for call in calls] == ["export", "write"]
            return {0: True}  # the export only; refusing is the default

    from core.agent.permissions import PermissionPolicy

    tools = [READ, WRITE, EXPORT]
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    seen = []
    handlers = {tool.name: (lambda name: lambda a: seen.append(name) or {"ok": True})(tool.name) for tool in tools}
    transport, listener = Transport(), EachListener()
    engine = ChatEngine(session, ToolExecutor(tools, handlers), transport, listener, Checkpoint(),
                        policy=PermissionPolicy(level="careful"))
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("export"), call("write", "c2")))
    assert seen == ["export"]
    declined = session.messages[2].parts[1]
    assert declined.is_error and "export" not in declined.content
    transport.emit(turn(STOP_END, TextPart("done")))


def test_no_per_action_answer_falls_back_to_the_grouped_question():
    """confirm_each answering None (no card could ask) asks the grouped question instead."""

    class SilentListener(Listener):
        def confirm_each(self, calls):
            return None

        def confirm_many(self, calls):
            self.log.append(("many", len(calls)))
            return True

    from core.agent.permissions import PermissionPolicy

    tools = [READ, WRITE, EXPORT]
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    seen = []
    handlers = {tool.name: (lambda name: lambda a: seen.append(name) or {"ok": True})(tool.name) for tool in tools}
    transport, listener = Transport(), SilentListener()
    engine = ChatEngine(session, ToolExecutor(tools, handlers), transport, listener, Checkpoint(),
                        policy=PermissionPolicy(level="careful"))
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("export"), call("write", "c2")))
    assert ("many", 2) in listener.log and seen == ["export", "write"]
    transport.emit(turn(STOP_END, TextPart("done")))


def test_a_tool_still_held_after_the_offer_keeps_its_failure():
    """The resolver said yes but offered nothing: one run only, no loop, the failure stays."""
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [READ], "S")
    executor = ToolExecutor([READ], {READ.name: lambda a: {}})
    executor.hold({"elev": ["terrain"]})
    transport, listener = Transport(), Listener()
    calls = []
    engine = ChatEngine(session, executor, transport, listener, Checkpoint(),
                        auto_offer=lambda name: calls.append(name) or True)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("elev")))
    assert calls == ["elev"]
    answer = session.messages[2].parts[0]
    assert answer.is_error and 'use_tools with "elev" first' in answer.content
    transport.emit(turn(STOP_END, TextPart("done")))


# --- a No stays a No, whatever is allowed afterwards (audit of 2026-11-30) ---------------------------------------------

def _rest_engine(listener, policy):
    basemap = ToolSpec("add_basemap", "Add a basemap.", {"type": "object", "properties": {}}, open_world=True)
    remove = ToolSpec("remove_layers", "Remove layers.", {"type": "object", "properties": {}}, destructive=True)
    export = ToolSpec("export_layers", "Export.", {"type": "object", "properties": {}}, destructive=True)
    tools = [basemap, remove, export]
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    seen = []
    handlers = {tool.name: (lambda name: lambda a: seen.append(name) or {"ok": True})(tool.name) for tool in tools}
    transport = Transport()
    engine = ChatEngine(session, ToolExecutor(tools, handlers), transport, listener, Checkpoint(), policy=policy)
    return engine, session, transport, seen


def _act_policy():
    from core.agent.permissions import PermissionPolicy

    policy = PermissionPolicy(level="standard")
    policy.set_posture("act")
    policy.sources = {}
    return policy


def test_a_no_on_the_card_of_the_batch_is_not_undone_by_the_rest_allowed_on_a_later_card():
    """The cards of a turn are answered together, then the calls asked alone one by one. "Allow the rest of this
    request" on one of those made the verdict of the refused calls RUN, and their No was never read (5.1.4, f4c5f99d2)."""
    policy = _act_policy()

    class RestListener(Listener):
        def confirm_each(self, calls):
            self.log.append(("each", [c.name for c in calls]))
            return {}  # No to every action of the batch

        def confirm(self, c):
            self.log.append(("confirm", c.name))
            policy.allow_rest(c.name, c.arguments)  # "Yes, and allow the rest of this request" on the basemap
            return True

    listener = RestListener()
    engine, session, transport, seen = _rest_engine(listener, policy)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("add_basemap"), call("remove_layers", "c2"), call("export_layers", "c3")))
    assert ("each", ["remove_layers", "export_layers"]) in listener.log
    assert seen == ["add_basemap"]
    results = session.messages[2].parts
    assert [part.is_error for part in results] == [False, True, True]


def test_a_call_refused_is_asked_again_when_the_model_comes_back_to_it_under_the_rest():
    """The model sends the refused call again in the same request: the rest, allowed meanwhile, does not cover it."""
    policy = _act_policy()
    asked = []

    class RestListener(Listener):
        def confirm(self, c):
            asked.append(c.name)
            if c.name == "add_basemap":
                policy.allow_rest(c.name, c.arguments)
                return True
            return False  # No to the removal, each time

    engine, session, transport, seen = _rest_engine(RestListener(), policy)
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("remove_layers")))
    transport.emit(turn(STOP_TOOL_USE, call("add_basemap", "c2")))
    transport.emit(turn(STOP_TOOL_USE, call("remove_layers", "c3"), call("export_layers", "c4")))
    assert asked == ["remove_layers", "add_basemap", "remove_layers"]
    assert seen == ["add_basemap", "export_layers"]  # the rest covers what was never refused


def test_the_call_of_a_skill_the_user_asked_for_has_an_id_every_provider_accepts(setup):
    """Mistral answers 400 to an id that is not 9 letters and digits: "/skill" lost the request there."""
    import re

    _engine, session, *_ = setup
    first, second = session.request_skill("cartography"), session.request_skill("export")
    assert re.fullmatch(r"[A-Za-z0-9]{9}", first.call_id) and first.call_id != second.call_id


# --- the passes of the panels a turn asked, at its end (decision of Simon of 24/12/2026) -----------------------------

class SettlingCheckpoint(Checkpoint):
    """``settle`` keeps the continuation: what the turn owes runs until the test calls it."""

    def __init__(self):
        super().__init__()
        self.settled = []

    def settle(self, done):
        self.settled.append(done)


@pytest.fixture
def settling():
    tools = [READ, WRITE]
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), tools, "S")
    transport, listener, checkpoint = Transport(), Listener(), SettlingCheckpoint()
    engine = ChatEngine(session, ToolExecutor(tools, {"read": lambda a: 1, "write": lambda a: {"ok": True}}),
                        transport, listener, checkpoint)
    return engine, transport, listener, checkpoint


def _answered(engine, transport):
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write")))
    transport.emit(turn(STOP_END, TextPart("done")))


def test_a_turn_is_recorded_once_what_it_owes_is_over(settling):
    """The passes its calls asked run after its answer: the turn records them, so its Undo takes them back. Recorded
    before (a pass started between two calls, or after the record), its Undo left the panel as the pass wrote it."""
    engine, transport, listener, checkpoint = settling
    _answered(engine, transport)
    assert len(checkpoint.settled) == 1 and checkpoint.commits == 0 and not listener.outcomes
    assert engine.busy and engine.settling
    assert engine.send("next") is False and engine.push("more") is False  # no message more meanwhile
    assert engine.update_context("Act") is False
    checkpoint.settled[0]()
    assert not engine.busy and not engine.settling
    assert checkpoint.commits == 1 and listener.outcomes[0].status == "done"
    assert listener.outcomes[0].changed_layers == ("layer",)
    checkpoint.settled[0]()  # called again (a late timer): nothing more
    assert checkpoint.commits == 1 and len(listener.outcomes) == 1


def test_the_listener_that_can_say_it_is_told_the_wait_for_what_a_turn_owes(settling):
    engine, transport, listener, checkpoint = settling
    told = []

    class Telling(Listener):
        def on_settling(self):
            told.append(engine.settling)
    engine._listener = Telling()
    _answered(engine, transport)
    assert told == [True]
    checkpoint.settled[0]()
    checkpoint.settle = lambda done: done()  # nothing owed: over at once, no wait to say
    engine.send("again")
    transport.emit(turn(STOP_END, TextPart("done")))
    assert told == [True] and not engine.busy


def test_stop_while_a_turn_settles_records_it_at_once(settling):
    engine, transport, listener, checkpoint = settling
    _answered(engine, transport)
    engine.cancel()
    assert not engine.busy and checkpoint.commits == 1 and listener.outcomes[0].status == "done"
    checkpoint.settled[0]()  # the passes end later: the turn is not recorded twice
    assert checkpoint.commits == 1 and len(listener.outcomes) == 1


def test_a_request_stopped_does_not_wait_for_its_passes(settling):
    """One Stop is enough, and the plugin unloaded leaves nothing behind it."""
    engine, transport, listener, checkpoint = settling
    engine.send("go")
    transport.emit(turn(STOP_TOOL_USE, call("write")))
    engine.cancel()
    assert not engine.busy and checkpoint.settled == [] and checkpoint.commits == 1
    assert listener.outcomes[0].status == "cancelled"


def test_a_settle_that_fails_still_records_the_turn(settling):
    engine, transport, listener, checkpoint = settling

    def broken(done):
        raise RuntimeError("no dock")
    checkpoint.settle = broken  # the class has one, which the engine looks for
    _answered(engine, transport)
    assert not engine.busy and checkpoint.commits == 1 and len(listener.outcomes) == 1


def test_a_stand_in_that_makes_up_settle_is_not_waited_for(setup):
    """Read on the class: a MagicMock answers any attribute, and the request would never end."""
    from unittest.mock import MagicMock
    _engine, session, transport, listener, _checkpoint, _seen = setup
    checkpoint = MagicMock()
    checkpoint.commit.return_value = ()
    engine = ChatEngine(session, ToolExecutor([READ], {"read": lambda a: 1}), transport, listener, checkpoint)
    engine.send("hello")
    transport.emit(turn(STOP_END, TextPart("Bonjour")))
    assert not engine.busy and checkpoint.commit.call_count == 1 and not checkpoint.settle.called
