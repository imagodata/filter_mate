# -*- coding: utf-8 -*-
"""Inside one request: the results already read are shortened, a tool that keeps failing stops the steps, and a
request the service refuses for what it holds leaves a note of what it changed."""
import json

import pytest

from core.agent.compaction import KEPT_RESULTS, trim_read_results
from core.agent.messages import (
    ROLE_ASSISTANT, ROLE_USER, STOP_TOOL_USE, Message, OpaquePart, ToolCallPart, ToolResultPart,
)
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import FORGOTTEN_NOTE, SIMILAR_FAILURES, AgentLimits, AgentSession

from .test_chat_engine import READ, WRITE, turn

pytestmark = pytest.mark.unit


def _session(budget=20_000):
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [READ, WRITE], "S",
                           limits=AgentLimits(max_history_chars=budget, max_model_turns=60))
    session.add_user_text("work")
    return session


def _step(session, number, name="read", content=None, error=False, arguments=None, thought=False):
    parts = (OpaquePart("anthropic", {"type": "thinking", "n": number}),) if thought else ()
    session.accept_turn(turn(STOP_TOOL_USE, *parts, ToolCallPart(f"c{number}", name, arguments or {"n": number})))
    session.add_tool_results([ToolResultPart(f"c{number}", content if content is not None else "x" * 4000, error)])


def _results(session):
    return [part.content for message in session.messages for part in message.parts
            if isinstance(part, ToolResultPart)]


def test_past_the_budget_the_old_results_of_the_request_under_way_are_shortened_in_batches():
    session = _session()
    sizes = []
    for number in range(12):
        _step(session, number)
        sizes.append(sum(len(content) for content in _results(session)))
    results = _results(session)
    assert results[-KEPT_RESULTS:] == ["x" * 4000] * KEPT_RESULTS  # the one not read yet, and the two before
    assert len(results[0]) < 300 and sizes[-1] < 30_000
    rewritten = [number for number in range(1, 12) if sizes[number] <= sizes[number - 1]]
    assert rewritten and all(late - early >= 2 for early, late in zip(rewritten, rewritten[1:]))  # in batches
    assert [message.tool_calls[0].call_id for message in session.messages if message.tool_calls] == [
        part.call_id for message in session.messages for part in message.parts if isinstance(part, ToolResultPart)]


def test_under_the_budget_nothing_changes():
    session = _session(budget=1_000_000)
    for number in range(8):
        _step(session, number)
    assert _results(session) == ["x" * 4000] * 8


def test_what_comes_before_the_first_shortened_result_is_sent_as_it_was_and_later_reasoning_goes():
    session = _session()
    before = []
    for number in range(12):
        before = list(session.messages)
        _step(session, number, thought=True)
        if len(_results(session)[0]) < 4000:
            break
    after = list(session.messages)
    first = next(index for index, (old, new) in enumerate(zip(before, after)) if old != new)
    assert after[:first] == before[:first] and first >= 2
    assert not any(isinstance(part, OpaquePart) for message in after[first + 1:] for part in message.parts)
    assert any(isinstance(part, OpaquePart) for message in after[:first] for part in message.parts)


def test_errors_and_short_answers_stay():
    messages = [Message(ROLE_USER, ())]
    for number, content in enumerate(["e" * 5000, "s" * 900, "l" * 5000, "a", "b", "c"]):
        messages.append(Message(ROLE_ASSISTANT, (ToolCallPart(str(number), "read", {}),)))
        messages.append(Message(ROLE_USER, (ToolResultPart(str(number), content, is_error=number == 0),)))
    shortened, count = trim_read_results(messages, 0)
    contents = [message.parts[0].content for message in shortened if message.parts
                and isinstance(message.parts[0], ToolResultPart)]
    assert count == 1 and contents[:2] == ["e" * 5000, "s" * 900] and len(contents[2]) < 300


def _fail(session, number, name="write", error=None):
    _step(session, number, name, error if error is not None else f"no field 'f{number}' in layer {number}", True)


def test_a_tool_that_fails_the_same_way_with_new_arguments_ends_the_steps():
    session = _session()
    for number in range(SIMILAR_FAILURES - 1):
        _fail(session, number)
        _step(session, 100 + number, "read", "fine")  # another tool succeeding forgives nothing
    assert not session._summary_only
    _fail(session, 50)
    assert session._summary_only


def test_a_tool_that_succeeds_in_between_is_not_stopped():
    session = _session()
    for number in range(3 * SIMILAR_FAILURES):
        _fail(session, number)
        _step(session, 100 + number, "write", "done")
    assert not session._summary_only


def test_different_errors_are_not_the_same_failure():
    session = _session()
    for number, error in enumerate(["no layer", "no field", "bad value", "empty result", "no crs", "not a number"]):
        _fail(session, number, error=error)
    assert not session._summary_only


def test_a_new_request_starts_the_count_again():
    session = _session()
    for number in range(SIMILAR_FAILURES - 1):
        _fail(session, number)
    session.add_user_text("again")
    _fail(session, 9)
    assert not session._summary_only


def test_a_forgotten_request_leaves_the_names_of_what_changed_and_nothing_else():
    session = _session()
    _step(session, 1, "write", json.dumps({"secret": "kept out"}), arguments={"value": "private"})
    _step(session, 2, "read", "private too")
    assert session.interrupt_request("x", forget=True) == 1
    assert [message.text for message in session.messages] == [FORGOTTEN_NOTE.format(1, "write")]
    assert not any(message.tool_calls for message in session.messages)


def test_a_forgotten_request_that_changed_nothing_leaves_nothing():
    session = _session()
    _step(session, 1)
    assert session.interrupt_request("x", forget=True) == 0 and not session.messages
