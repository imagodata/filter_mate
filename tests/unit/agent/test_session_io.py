# -*- coding: utf-8 -*-
"""Keep a conversation from one project session to the next, and take it up again (core/agent/session_io.py)."""
import json

import pytest

from core.agent.messages import (
    ROLE_ASSISTANT, ROLE_USER, STOP_END, STOP_TOOL_USE, Message, OpaquePart, TextPart, ToolCallPart, ToolResultPart,
    TurnComplete, Usage,
)
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import AgentLimits, AgentSession
from core.agent.session_io import MAX_STORED_CHARS, SavedSession, dump, parse, resumable
from core.agent.tool_catalog import ToolSpec

pytestmark = pytest.mark.unit

READ = ToolSpec("read", "Read something here.", {"type": "object", "properties": {}}, read_only=True)


def make_session():
    return AgentSession(AnthropicProvider(ProviderConfig("m")), [READ], "S", AgentLimits(12))


def user(text):
    return Message(ROLE_USER, (TextPart(text),))


def exchange():
    """A request, a tool call, its result and an answer: what a resumed conversation holds."""
    return [user("filter the communes"),
            Message(ROLE_ASSISTANT, (ToolCallPart("c1", "read", {"layer": "communes"}),)),
            Message(ROLE_USER, (ToolResultPart("c1", "3 features"),)),
            Message(ROLE_ASSISTANT, (TextPart("done"),))]


def accept(session, messages):
    for message in messages:
        if message.role == ROLE_ASSISTANT and message.tool_calls:
            session.accept_turn(TurnComplete(message, STOP_TOOL_USE))
        elif message.role == ROLE_ASSISTANT:
            session.accept_turn(TurnComplete(message, STOP_END))
        elif any(isinstance(part, ToolResultPart) for part in message.parts):
            session.add_tool_results([part for part in message.parts if isinstance(part, ToolResultPart)])
        else:
            session.add_user_text(message.text)


def test_round_trip_keeps_every_part_usage_and_counts():
    session = make_session()
    accept(session, exchange())
    saved = parse(dump(session.messages, session.usage + Usage(10, 20, 30, 40), 3, "anthropic", "m"))
    assert isinstance(saved, SavedSession)
    assert (saved.preset, saved.model, saved.summarized) == ("anthropic", "m", 3)
    assert saved.usage == Usage(10, 20, 30, 40)
    assert [message.text for message in saved.messages] == ["filter the communes", "", "", "done"]
    assert saved.messages[1].tool_calls == (ToolCallPart("c1", "read", {"layer": "communes"}),)
    assert isinstance(saved.messages[2].parts[0], ToolResultPart)


def test_opaque_blocks_and_call_details_survive():
    messages = [user("think about this"),
                Message(ROLE_ASSISTANT, (OpaquePart("anthropic", {"thinking": "hmm"}),
                                         ToolCallPart("c9", "read", {"a": [1, {"b": None}]}, "bad json"),))]
    saved = parse(dump(messages, preset="anthropic", model="m"))
    assert saved.messages[:-1] == tuple(messages)  # the last one answers the call left open


def test_images_are_never_stored():
    messages = [user("show me the map"),
                Message(ROLE_USER, (ToolResultPart("c1", "map", images=(("image/png", "aGVsbG8="),)),))]
    saved = parse(dump(messages))
    assert saved.messages[1].parts == (ToolResultPart("c1", "map"),)


def test_odd_input_is_dropped_never_raised():
    assert parse("") is None
    assert parse("not json") is None
    assert parse(json.dumps({"version": 999, "messages": []})) is None
    assert parse(json.dumps({"version": 1, "messages": "nope"})) is None
    assert parse(json.dumps({"version": 1, "messages": []})) is None
    assert parse(json.dumps({"version": 1, "messages": [{"role": "user", "parts": [{"type": "text"}]},
                                                        "odd", {"role": "evil", "parts": []}]})) is None


def test_resume_only_for_the_same_destination():
    text = dump(exchange(), preset="anthropic", model="m")
    assert resumable(text, "anthropic", "m")
    assert not resumable(text, "openai", "m")
    assert not resumable(text, "anthropic", "other")
    assert not resumable("not json", "anthropic", "m")
    assert not resumable(dump([]), "anthropic", "m")


def test_resume_requires_the_same_server_account_and_sharing_context():
    text = dump(exchange(), preset="anthropic", model="m", context="server-a/account-a/values-on")
    assert resumable(text, "anthropic", "m", context="server-a/account-a/values-on")
    for context in ("server-b/account-a/values-on", "server-a/account-b/values-on",
                    "server-a/account-a/values-off"):
        assert not resumable(text, "anthropic", "m", context=context)
    # Older sessions cannot prove which server/account received their contents.
    assert not resumable(dump(exchange(), preset="anthropic", model="m"), "anthropic", "m",
                         context="server-a/account-a/values-on")


def test_storage_limit_includes_unicode_and_session_metadata(monkeypatch):
    from core.agent import session_io
    messages = [user("old request"), Message(ROLE_ASSISTANT, (TextPart("ancienne réponse"),)),
                user("dernière demande éà漢字"), Message(ROLE_ASSISTANT, (TextPart("réponse finale"),))]
    full = dump(messages, preset="anthropic", model="m", context="adresse/compte/partage")
    monkeypatch.setattr(session_io, "MAX_STORED_CHARS", len(full) - 1)
    text = dump(messages, preset="anthropic", model="m", context="adresse/compte/partage")
    saved = parse(text)
    assert len(text) <= session_io.MAX_STORED_CHARS
    assert saved.messages == tuple(messages[-2:])
    assert saved.context == "adresse/compte/partage"


def test_a_resumed_session_goes_on_like_the_original():
    first = make_session()
    accept(first, exchange())
    text = dump(first.messages, first.usage, first.summarized, "anthropic", "m")

    second = make_session()
    saved = parse(text)
    assert second.restore_history(saved.messages, saved.usage, saved.summarized)
    assert second.messages == first.messages
    assert second.usage == first.usage
    # The project may have changed meanwhile: the next request carries the whole state again.
    assert second.rewritten is True
    second.add_user_text("and now export them", "full state")
    assert second.messages[-1].text == "and now export themfull state"
    assert second.messages[-2:] != first.messages[-2:]


def test_resume_never_mixes_two_conversations():
    session = make_session()
    session.add_user_text("hello")
    assert session.restore_history(exchange()) is False
    assert [message.text for message in session.messages] == ["hello"]
    assert session.restore_history([]) is False


def test_a_resumed_session_refreshes_context_once_even_without_compaction():
    session = make_session()
    session.restore_history(exchange())
    full_flags = []

    def context(full):
        full_flags.append(full)
        return "current shared memory and project state" if full else "changes"

    session.add_user_text("continue", context)
    session.add_user_text("next", context)
    assert full_flags == [True, False]


def test_dump_keeps_the_newest_requests_whole_when_too_long():
    messages = []
    for number in range(30):
        messages += [user(f"request {number} " + "x" * 20000),
                     Message(ROLE_USER, (ToolResultPart(f"c{number}", "y" * 20000),))]
    text = dump(messages, preset="anthropic", model="m")
    assert len(text) <= MAX_STORED_CHARS
    saved = parse(text)
    assert saved is not None
    from core.agent.compaction import is_request
    requests = [message.text for message in saved.messages if is_request(message)]
    assert len(requests) >= 2 and requests[0].startswith("request ")
    assert requests[-1].startswith("request 29 ")
    assert resumable(text, "anthropic", "m")


def test_dump_of_nothing_keeps_nothing():
    assert dump([]) == ""
    assert parse("") is None


def test_dump_parse_resume_dump_is_stable():
    """Keep, take up again, keep: the second dump holds the same conversation (minus nothing)."""
    first = make_session()
    accept(first, exchange())
    saved = parse(dump(first.messages, first.usage, first.summarized, "anthropic", "m"))
    second = make_session()
    assert second.restore_history(saved.messages, saved.usage, saved.summarized)
    again = parse(dump(second.messages, second.usage, second.summarized, "anthropic", "m"))
    assert again.messages == saved.messages and again.usage == saved.usage


def test_a_slice_starting_mid_request_is_not_kept():
    """A provider wants alternating roles from a request: a dangling result resumes nothing."""
    assert dump([Message(ROLE_USER, (ToolResultPart("c1", "orphan"),))]) == ""


def long_request(turns=12, size=8000, name="read"):
    """A last request of ``turns`` model turns whose results, together, are past what is kept."""
    messages = [user("compare the communes")]
    for turn in range(turns):
        messages.append(Message(ROLE_ASSISTANT, (OpaquePart("anthropic", {"thinking": "hmm"}),) + tuple(
            ToolCallPart(f"c{turn}.{rank}", name, {"layer": f"l{rank}"}) for rank in range(3))))
        messages.append(Message(ROLE_USER, tuple(
            ToolResultPart(f"c{turn}.{rank}", "y" * size) for rank in range(3))))
    return messages + [Message(ROLE_ASSISTANT, (TextPart("the third is the largest"),))]


def test_a_last_request_too_long_is_kept_with_its_long_results_taken_out():
    """Review of 27/12/2026: 12 turns of 3 results of 8,000 characters left nothing at all."""
    messages = exchange() + long_request()
    saved = parse(dump(messages, preset="anthropic", model="m"))
    assert saved is not None and len(dump(messages)) <= MAX_STORED_CHARS
    assert saved.messages[:4] == tuple(messages[:4])  # the requests before it, whole: they fit again
    kept = saved.messages[4:]
    assert kept[0].text == "compare the communes" and kept[-1].text == "the third is the largest"
    for asked, answered in zip(kept[1:-1:2], kept[2:-1:2]):  # every call still has its result
        assert [call.call_id for call in asked.tool_calls] == [part.call_id for part in answered.parts]
        assert all("8000 characters" in part.content and "call read again" in part.content for part in answered.parts)
        # The provider takes its reasoning back only after the very messages it followed: these changed.
        assert not any(isinstance(part, OpaquePart) for part in asked.parts)


def test_a_result_taken_out_does_not_ask_for_a_change_again():
    saved = parse(dump(long_request(name="add_layer"), writes=("add_layer",)))
    results = [part.content for message in saved.messages for part in message.parts if isinstance(part, ToolResultPart)]
    assert len(results) == 36 and all("add_layer ran, its change is made" in result for result in results)


def test_a_request_too_long_for_its_own_words_is_kept_as_its_summary():
    messages = [user("x" * 300_000), Message(ROLE_ASSISTANT, (ToolCallPart("c1", "add_layer", {"layer": "roads"}),)),
                Message(ROLE_USER, (ToolResultPart("c1", "ok"),)), Message(ROLE_ASSISTANT, (TextPart("roads added"),))]
    text = dump(exchange() + messages, preset="anthropic", model="m", writes=("add_layer",))
    saved = parse(text)
    assert len(text) <= MAX_STORED_CHARS and len(saved.messages) == 1 and len(saved.messages[0].parts) == 1
    lines = saved.messages[0].text.splitlines()[1:]  # one line a request, under the header of a summary
    assert len(lines) == 2 and "asked: xxx" in lines[1] and "changed: add_layer roads" in lines[1]
    assert "answered: roads added" in lines[1]


def test_a_conversation_kept_while_its_tools_run_has_an_answer_for_each_call():
    """The project closed, or the plugin turned off, in the middle of a tool: a call without its result makes every
    later request invalid."""
    calls = tuple(ToolCallPart(f"c{rank}", "read", {}) for rank in range(2))
    saved = parse(dump(exchange() + [user("and the roads"), Message(ROLE_ASSISTANT, calls)]))
    assert saved.messages[-2].tool_calls == calls
    answers = saved.messages[-1].parts
    assert [part.call_id for part in answers] == ["c0", "c1"] and all(part.is_error for part in answers)
    assert "Check the project" in answers[0].content


def test_a_conversation_kept_by_a_version_before_gets_the_results_it_misses():
    """Kept in the middle of a tool: the service refuses every request that takes it up again."""
    call = {"type": "call", "call_id": "c1", "name": "read", "arguments": {}, "parse_error": None}
    question = {"role": "user", "parts": [{"type": "text", "text": "q"}]}
    result = {"type": "result", "call_id": "c2", "content": "r", "is_error": False}

    def read(*messages):
        saved = parse(json.dumps({"version": 1, "messages": list(messages)}))
        return [[getattr(part, "call_id", "") for part in message.parts] for message in saved.messages]
    assert read(question, {"role": "assistant", "parts": [call]}) == [[""], ["c1"], ["c1"]]
    assert read(question, {"role": "assistant", "parts": [call]}, question) == [[""], ["c1"], ["c1"], [""]]
    both = {"role": "assistant", "parts": [call, dict(call, call_id="c2")]}
    assert read(question, both, {"role": "user", "parts": [result]}, question) == [[""], ["c1", "c2"], ["c1", "c2"], [""]]


def test_the_session_says_which_tools_change_something():
    write = ToolSpec("add_layer", "Add a layer here.", {"type": "object", "properties": {}})
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [READ, write], "S", AgentLimits(12))
    assert session.writes == ("add_layer",)
