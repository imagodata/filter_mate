# -*- coding: utf-8 -*-
"""The reasoning blocks and what a request starts with (28/12/2026): a block is signed with the instructions, the tools
and the messages before it. When the instructions or the tools change in the middle of a conversation, every block
leaves it; when a message does, those after it; a refusal that still names them takes them out and asks the turn again."""
import json
from dataclasses import replace

import pytest

from core.agent.chat_engine import ChatEngine
from core.agent.messages import (
    ROLE_ASSISTANT, ROLE_USER, STOP_END, STOP_TOOL_USE, Message, OpaquePart, ProviderError, StreamFailure, TextPart,
    ToolCallPart, ToolResultPart,
)
from core.agent.permissions import PermissionPolicy
from core.agent.postures import posture_level
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig, error_from_response
from core.agent.providers.filtermate_cloud import FilterMateCloudProvider
from core.agent.session import CAUSE_FAILED, AgentLimits, AgentSession
from core.agent.session_io import dump, parse
from core.agent.tool_catalog import FILTER_AND_EXPORT_ZIP, ToolSpec
from core.agent.tool_executor import ToolExecutor

from .test_chat_engine import READ, WRITE, Checkpoint, Listener, Transport, turn

pytestmark = pytest.mark.unit

MORE = ToolSpec("more", "One more tool.", {"type": "object", "properties": {}}, read_only=True)
REPORT = ToolSpec("processing_history", "Read a run.", {"type": "object", "properties": {}}, read_only=True)
ZIP = ToolSpec(FILTER_AND_EXPORT_ZIP, "Filter and zip.", {"type": "object", "properties": {}})


def cloud(tools=(READ, WRITE), limits=AgentLimits(), **fields):
    provider = FilterMateCloudProvider(ProviderConfig("claude-haiku-5-5", "https://cloud.example", "token"))
    return AgentSession(provider, tools, "Instructions.", limits, **fields)


def thought(number):
    return OpaquePart("anthropic", {"type": "thinking", "thinking": "hmm", "signature": f"s{number}"})


def step(session, number, name="read", content="{}"):
    """The model thinks, calls a tool, and gets its answer."""
    session.accept_turn(turn(STOP_TOOL_USE, thought(number), ToolCallPart(f"c{number}", name, {"n": number})))
    session.add_tool_results([ToolResultPart(f"c{number}", content)])


def started(text="work", **fields):
    """A conversation whose first turn was asked and answered."""
    session = cloud(**fields)
    session.add_user_text(text)
    session.next_request()
    step(session, 1)
    return session


def sent(session, **fields):
    return json.loads(session.next_request(**fields).body)


def signatures(body):
    return [block["signature"] for message in body["messages"] for block in message["content"]
            if block["type"] == "thinking"]


def others(body):
    return [block for message in body["messages"] for block in message["content"] if block["type"] != "thinking"]


# --- the start stays the same ----------------------------------------------------------------------------------------

def test_the_blocks_stay_while_the_instructions_and_the_tools_do():
    session = started()
    before = sent(session)
    step(session, 2)
    session.accept_turn(turn(STOP_END, thought(3), TextPart("done")))
    session.add_user_text("again")
    after = sent(session)
    assert signatures(after) == ["s1", "s2", "s3"]
    assert after["messages"][:len(before["messages"])] == before["messages"]  # the cache reads them again


def test_a_tool_offered_again_or_a_bound_the_model_never_reads_is_no_change():
    """What is compared is what goes, not what the session holds: ``tool_schema.for_model`` drops such a bound."""
    checked = ToolSpec("checked", "A tool.", {"type": "object", "properties": {"a": {"type": "string"}}})
    session = started(tools=(READ, checked))
    session.offer([checked, READ])
    guarded = {"type": "object", "properties": {"a": {"type": "string", "maxLength": 5000}}}
    session._tools = tuple(replace(tool, input_schema=guarded) if tool is checked else tool for tool in session._tools)
    assert signatures(sent(session)) == ["s1"]


# --- it changes ------------------------------------------------------------------------------------------------------

def _offered(session):
    session.offer([MORE])
    return {}


def _taken_out(session):
    session._tools = session._tools[:1]  # as ``_drop_idle``
    return {}


def _described(session):
    session._tools = (replace(READ, description="Other words."),) + session._tools[1:]
    return {}


def _reshaped(session):
    schema = {"type": "object", "properties": {"layer": {"type": "string"}}}
    session._tools = (replace(READ, input_schema=schema),) + session._tools[1:]
    return {}


def _filtered(_session):
    return {"allows_tool": lambda tool: tool.read_only}


def _instructed(_session):
    return {"system": "The instructions of another mode."}


def _in_other_units(session):
    session.other_units = True
    return {}


def _summed_up(session):
    session._summary_only = True
    return {}


@pytest.mark.parametrize("change", [_offered, _taken_out, _described, _reshaped, _filtered, _instructed, _in_other_units,
                                    _summed_up])
def test_every_block_leaves_when_the_instructions_or_the_tools_change(change):
    session = started()
    step(session, 2)
    before = sent(session)
    assert signatures(before) == ["s1", "s2"]
    fields = change(session)
    after = sent(session, **fields)
    assert (after.get("tools"), after["system"]) != (before["tools"], before["system"])
    assert signatures(after) == [] and others(after) == others(before)
    # From the conversation itself: what the model thinks from now on goes with the new start, and stays.
    assert not any(isinstance(part, OpaquePart) for message in session.messages for part in message.parts)
    session.accept_turn(turn(STOP_END, thought(3), TextPart("done")))
    assert signatures(sent(session, **fields)) == ["s3"]


def test_the_instructions_that_come_back_take_the_blocks_of_the_mode_between():
    session = started()
    sent(session, system="Another mode.")
    step(session, 2)
    assert signatures(sent(session, system="Another mode.")) == ["s2"]
    assert signatures(sent(session)) == []


@pytest.mark.parametrize("text, tool", [
    ("Give the source in the report of the processing run on the layer NDVI.", REPORT),
    ("Filter the parks over 2 ha and export the result as a ZIP", ZIP)])
def test_a_note_joined_to_the_instructions_or_gone_from_them_counts(text, tool):
    """The notes of a request (``next_request``) are in the instructions that leave, not in those of the session."""
    session = cloud(tools=(READ, tool))
    session.add_user_text("hello")
    plain = sent(session)
    session.accept_turn(turn(STOP_END, thought(1), TextPart("hello")))
    session.add_user_text(text)
    noted = sent(session)
    assert noted["system"] != plain["system"] and session.system in noted["system"][0]["text"]
    assert signatures(noted) == []
    step(session, 2, tool.name)  # the note goes once the tool answered
    assert sent(session)["system"] == plain["system"] and signatures(sent(session)) == []


# --- a message before them changes -----------------------------------------------------------------------------------

def test_the_image_of_the_request_before_takes_the_blocks_after_it():
    """It goes with its request only (``_without_request_parts``): the answer that held it is another message now. The
    blocks before it still follow what they followed, and the cache reads them again."""
    session = started()
    session.accept_turn(turn(STOP_TOOL_USE, thought(2), ToolCallPart("c2", "read", {})))
    session.add_tool_results([ToolResultPart("c2", "{}", images=(("image/jpeg", "AA"),))])
    step(session, 3)
    session.accept_turn(turn(STOP_END, thought(4), TextPart("done")))
    before = sent(session)
    assert signatures(before) == ["s1", "s2", "s3", "s4"]
    session.add_user_text("again")
    after = sent(session)
    assert signatures(after) == ["s1", "s2"] and after["messages"][:4] == before["messages"][:4]
    step(session, 5)
    session.accept_turn(turn(STOP_END, thought(6), TextPart("done")))
    session.add_user_text("and again")  # no image left to take out: nothing changes any more
    assert signatures(sent(session)) == ["s1", "s2", "s5", "s6"]


def test_old_results_shortened_take_the_blocks_after_them():
    session = started(limits=AgentLimits(max_history_chars=4_000))
    step(session, 2, content="x" * 3_000)  # the first result is short: it stays, and so does what follows it
    session.accept_turn(turn(STOP_END, thought(3), TextPart("done")))
    for number, size in ((4, 200), (6, 1_000)):  # past the budget with the last one only
        session.add_user_text("again")
        step(session, number, content="y" * size)
        session.accept_turn(turn(STOP_END, thought(number + 1), TextPart("done")))
    assert signatures(sent(session)) == ["s1", "s2", "s3", "s4", "s5", "s6", "s7"]
    session.add_user_text("go on")
    assert session.rewritten and not session.summarized
    assert signatures(sent(session)) == ["s1", "s2"]


def test_requests_summed_up_take_every_block():
    session = started(limits=AgentLimits(max_history_chars=4_000))
    session.accept_turn(turn(STOP_END, thought(2), TextPart("z" * 3_000)))
    session.add_user_text("again")
    step(session, 3)
    session.accept_turn(turn(STOP_END, thought(4), TextPart("z" * 900)))
    assert signatures(sent(session)) == ["s1", "s2", "s3", "s4"]
    session.add_user_text("go on")
    assert session.summarized == 1
    body = sent(session)
    assert signatures(body) == [] and [message["role"] for message in body["messages"]] == [
        "user", "assistant", "user", "assistant", "user"]


# --- the same turn asked again ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [lambda session: None, _offered, _summed_up])
def test_the_same_turn_asked_again_is_the_same_request_to_the_byte(change):
    session = started()
    step(session, 2)
    change(session)
    first, again, last = (session.next_request() for _try in range(3))
    assert first.body == again.body == last.body
    assert first.headers == again.headers == last.headers and first.headers["X-Request-ID"]


def test_an_image_left_out_is_no_change_of_the_start():
    """The request too large is built again without its oldest image (``_build``): the blocks before that image stay."""
    session = started()
    for number in (2, 3, 4, 5):
        session.accept_turn(turn(STOP_TOOL_USE, thought(number), ToolCallPart(f"c{number}", "read", {})))
        session.add_tool_results([ToolResultPart(f"c{number}", "{}", images=(("image/jpeg", str(number) * 600_000),))])
    first = session.next_request()
    assert session.images_left_out == 1
    assert signatures(json.loads(first.body)) == ["s1", "s2"]
    assert session.next_request().body == first.body


# --- what else holds ---------------------------------------------------------------------------------------------------

def test_a_conversation_without_a_block_is_left_as_it_is():
    """A provider that signs nothing: whatever changes, the messages are the very ones they were."""
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [READ], "Instructions.")
    session.add_user_text("work")
    session.next_request()
    session.accept_turn(turn(STOP_TOOL_USE, TextPart("I read."), ToolCallPart("c1", "read", {})))
    session.add_tool_results([ToolResultPart("c1", "{}")])
    before = session.messages
    session.offer([MORE])
    session.next_request(system="Another mode.")
    assert len(session.messages) == len(before) and all(now is was for now, was in zip(session.messages, before))
    assert session.forget_thoughts() is False


def test_the_request_under_way_is_still_the_one_forgotten():
    """An answer cut in its reasoning left a message of blocks alone, which goes with them: the messages after it move
    up, and a request that fails must take its own away, neither more nor less."""
    session = started()
    session.accept_turn(turn(STOP_END, thought(2)))
    session.add_user_text("second")
    count = len(session.messages)
    session.offer([MORE])
    session.next_request()
    assert len(session.messages) == count - 1
    session.interrupt_request(CAUSE_FAILED)
    assert [message.text for message in session.messages if message.role == ROLE_USER] == ["work", ""]


def test_a_conversation_taken_up_again_sends_none():
    """What its last request started with is not kept with it, and what is kept of its messages may have changed (the
    oldest left out, an image gone, a skill withdrawn): its blocks go nowhere."""
    first = started()
    first.accept_turn(turn(STOP_END, thought(2), TextPart("done")))
    session = cloud()
    assert session.restore_history(parse(dump(first.messages)).messages)
    session.add_user_text("again")
    body = sent(session)
    assert signatures(body) == [] and [block["type"] for block in others(body)] == [
        "text", "tool_use", "tool_result", "text", "text"]
    step(session, 3)
    assert signatures(sent(session)) == ["s3"]


# --- a refusal that names them ---------------------------------------------------------------------------------------

BODY = b'{"error": {"code": "inference_refused", "because": "thinking"}}'
MISMATCH = error_from_response(422, BODY)


def engine_of(session, **fields):
    transport, listener, delays = Transport(), Listener(), []
    listener.on_retry = lambda seconds, error: listener.log.append(("retry", seconds))
    executor = ToolExecutor([READ, WRITE], {"read": lambda arguments: {}, "write": lambda arguments: {}})
    engine = ChatEngine(session, executor, transport, listener, Checkpoint(),
                        delay=lambda seconds, again: delays.append(seconds) or again(), **fields)
    return engine, transport, listener, delays


def asked(transport, index=-1):
    return json.loads(transport.starts[index][0].body)


def thinking_turn(number, name="read"):
    return turn(STOP_TOOL_USE, thought(number), ToolCallPart(f"c{number}", name, {}))


@pytest.mark.parametrize("body, because", [
    (BODY, "thinking"),
    (b'{"error": {"code": "inference_refused"}}', ""),
    (b'{"error": {"code": "inference_refused", "because": "the weather"}}', ""),
    (b'{"error": {"code": "inference_refused", "because": ["thinking"]}}', ""),
    (b'{"error": {"code": "invalid_request", "because": "thinking"}}', ""), (b'{"error": {"because": "thinking"}}', ""),
    (b'{"because": "thinking"}', ""), (b"thinking", "")])
def test_why_the_model_refused_is_read_from_a_closed_list(body, because):
    error = error_from_response(422, body)
    assert (error.because, error.about_content) == (because, True)


def test_a_refusal_of_the_reasoning_takes_it_out_and_asks_the_turn_again_without_a_word():
    session = cloud()
    engine, transport, listener, delays = engine_of(session)
    engine.send("hello")
    transport.emit(thinking_turn(1))
    transport.emit(thinking_turn(2, "write"))
    said = list(listener.log)
    transport.emit(StreamFailure(MISMATCH))
    assert len(transport.starts) == 4 and listener.outcomes == [] and listener.log == said and delays == []
    assert signatures(asked(transport, 2)) == ["s1", "s2"] and signatures(asked(transport)) == []
    assert others(asked(transport)) == others(asked(transport, 2))
    refused, again = transport.starts[2][0].headers, transport.starts[3][0].headers
    assert refused["X-Request-ID"] != again["X-Request-ID"]  # another request, not the one refused
    assert refused["X-Agent-Request"] == again["X-Agent-Request"]
    transport.emit(StreamFailure(MISMATCH), index=2)  # what the first try still says is stale
    transport.emit(turn(STOP_END, TextPart("Done")))
    assert [outcome.status for outcome in listener.outcomes] == ["done"]


def test_a_second_refusal_of_the_same_turn_ends_the_request_as_before():
    engine, transport, listener, _delays = engine_of(cloud())
    engine.send("hello")
    transport.emit(thinking_turn(1, "write"))
    transport.emit(StreamFailure(MISMATCH))
    transport.emit(StreamFailure(MISMATCH))
    assert len(transport.starts) == 3 and not engine.busy
    assert listener.outcomes[0].status == "failed" and listener.outcomes[0].error is MISMATCH


def test_a_later_turn_refused_for_its_own_new_block_is_asked_again_too_twice_a_request():
    """Whatever has every new block refused, a request pays two refusals, not one at each of its turns."""
    engine, transport, listener, _delays = engine_of(cloud())
    for count in (1, 2):  # the next request has its own two
        engine.send("hello")
        starts = len(transport.starts)
        for number, name in ((1, "read"), (2, "write")):  # three reads alike in a row would end it for another reason
            transport.emit(thinking_turn(number, name))
            transport.emit(StreamFailure(MISMATCH))
        assert len(transport.starts) == starts + 4 and len(listener.outcomes) == count - 1
        assert signatures(asked(transport)) == []
        transport.emit(thinking_turn(3))
        transport.emit(StreamFailure(MISMATCH))
        assert len(transport.starts) == starts + 5 and not engine.busy
        assert listener.outcomes[-1].status == "failed" and listener.outcomes[-1].error is MISMATCH


def test_asked_again_for_its_reasoning_a_turn_keeps_its_tries_for_a_busy_service():
    engine, transport, listener, delays = engine_of(cloud())
    engine.send("hello")
    transport.emit(thinking_turn(1))
    transport.emit(StreamFailure(MISMATCH))
    for _try in range(2):
        transport.emit(StreamFailure(ProviderError("rate_limit", "service_busy", status=429)))
    assert delays == [2.0, 6.0] and listener.outcomes == []
    transport.emit(turn(STOP_END, TextPart("Done")))
    assert [outcome.status for outcome in listener.outcomes] == ["done"]


OF_BEFORE = error_from_response(422, b'{"error": {"code": "inference_refused"}}')


def test_a_refusal_without_a_reason_ends_the_request_and_not_the_conversation():
    """The service of before: the block refused, kept, would have every later request refused in its turn."""
    engine, transport, listener, _delays = engine_of(cloud())
    engine.send("hello")
    transport.emit(turn(STOP_END, thought(1), TextPart("done")))
    engine.send("and now?")
    assert signatures(asked(transport)) == ["s1"]
    transport.emit(StreamFailure(OF_BEFORE))
    assert len(transport.starts) == 2 and listener.outcomes[-1].error is OF_BEFORE  # not asked again
    engine.send("and now?")
    body = asked(transport)
    assert signatures(body) == [] and [message["role"] for message in body["messages"]] == ["user", "assistant", "user"]


@pytest.mark.parametrize("status, body", [
    (413, b'{"error": {"code": "inference_refused"}}'),  # too long for the model: the request is made shorter
    (402, b'{"error": {"code": "quota_exhausted", "because": "thinking"}}'), (400, b'{"error": {"code": "invalid"}}'),
    (502, b'{"error": {"code": "inference_unavailable", "because": "thinking"}}')])
def test_a_refusal_for_anything_else_leaves_the_reasoning_where_it_is(status, body):
    engine, transport, listener, _delays = engine_of(cloud())
    engine.send("hello")
    transport.emit(turn(STOP_END, thought(1), TextPart("done")))
    engine.send("and now?")
    transport.emit(StreamFailure(error_from_response(status, body)))
    assert len(transport.starts) == 2 and listener.outcomes[-1].status == "failed"
    engine.send("and now?")
    assert signatures(asked(transport)) == ["s1"]


@pytest.mark.parametrize("error", [MISMATCH, OF_BEFORE])
def test_without_a_block_or_a_reason_the_refusal_ends_the_request(error):
    engine, transport, listener, _delays = engine_of(cloud())
    engine.send("hello")
    if not error.because:
        transport.emit(thinking_turn(1))
    count = len(transport.starts)
    transport.emit(StreamFailure(error))
    assert len(transport.starts) == count and listener.outcomes[0].error is error


def test_stop_before_the_new_try_sends_nothing():
    engine, transport, listener, _delays = engine_of(cloud())
    engine.send("hello")
    transport.emit(thinking_turn(1))
    steps = []
    engine._defer = steps.append
    transport.emit(StreamFailure(MISMATCH))
    engine.cancel()
    for step_ in steps:
        step_()
    assert len(transport.starts) == 2 and [outcome.status for outcome in listener.outcomes] == ["cancelled"]


def test_a_mode_picked_between_two_requests_takes_the_blocks_out():
    """The whole path: « Answer » sends its own instructions and the tools that read, whatever the session holds."""
    policy = PermissionPolicy(posture_level("act"))
    policy.set_posture("act")
    engine, transport, _listener, _delays = engine_of(cloud(), policy=policy, respond_system="Answer only.")
    engine.send("hello")
    transport.emit(thinking_turn(1))
    transport.emit(turn(STOP_END, thought(2), TextPart("done")))
    assert engine.send("and now?")
    assert signatures(asked(transport)) == ["s1", "s2"]
    transport.emit(turn(STOP_END, thought(3), TextPart("done")))
    policy.set_level(posture_level("respond"))
    policy.set_posture("respond")
    assert engine.send("only tell me")
    assert signatures(asked(transport)) == [] and asked(transport)["system"][0]["text"].startswith("Answer only.")


def test_the_messages_of_a_user_are_never_taken_out():
    session = cloud()
    session._messages = [Message(ROLE_USER, (TextPart("q"),)), Message(ROLE_ASSISTANT, (thought(1),)),
                         Message(ROLE_USER, (TextPart("r"),))]
    assert session.forget_thoughts() is True
    assert [message.text for message in session.messages] == ["q", "r"]
