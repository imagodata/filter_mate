# -*- coding: utf-8 -*-
"""Inside one request: the results already read are shortened, a tool that keeps failing stops the steps, and a
request the service refuses for what it holds leaves a note of what it changed."""
import json

import pytest

from core.agent import session as agent_session
from core.agent.compaction import _line, compact, is_request, trim_read_results
from core.agent.messages import (
    ROLE_ASSISTANT, ROLE_USER, STOP_END, STOP_TOOL_USE, Message, OpaquePart, TextPart, ToolCallPart, ToolResultPart,
)
from core.agent.permissions import CONNECTOR_DECLINED
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import FORGOTTEN_NOTE, SAME_ANSWERS, SIMILAR_FAILURES, AgentLimits, AgentSession
from core.agent.session_io import dump
from core.agent.tool_executor import DECLINED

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
    rewritten, before = [], []
    for number in range(30):
        _step(session, number)
        if list(session.messages)[:len(before)] != before:
            rewritten.append(number)
        before = list(session.messages)
    results = _results(session)
    assert results[-3:] == ["x" * 4000] * 3  # the one not read yet, and the two before
    assert len(results[0]) < 300 and sum(map(len, results)) < 80_000
    # Each time, at least twice what is written again is freed: far fewer than one rewrite every other step.
    assert rewritten and len(rewritten) <= 4 and all(late - early >= 6 for early, late in zip(rewritten, rewritten[1:]))
    assert [message.tool_calls[0].call_id for message in session.messages if message.tool_calls] == [
        part.call_id for message in session.messages for part in message.parts if isinstance(part, ToolResultPart)]


@pytest.mark.parametrize("gain, share", [(0, 0.25), (2, 0.0)])
def test_each_bound_of_a_rewrite_holds_on_its_own(monkeypatch, gain, share):
    """Without the other, each of the two still keeps the request from being written again at every step."""
    def steps():
        session, changed, before = _session(), [], []
        for number in range(6):  # what stays whole keeps the request past the budget from here on
            _step(session, 100 + number, "write")
        for number in range(30):
            _step(session, number, content="x" * 1500)
            if list(session.messages)[:len(before)] != before:
                changed.append(number)
            before = list(session.messages)
        return changed
    monkeypatch.setattr(agent_session, "LIVE_TRIM_GAIN", gain)
    monkeypatch.setattr(agent_session, "LIVE_TRIM_SHARE", share)
    with_one = steps()
    monkeypatch.setattr(agent_session, "LIVE_TRIM_GAIN", 0)
    monkeypatch.setattr(agent_session, "LIVE_TRIM_SHARE", 0.0)
    assert len(with_one) < len(steps())


@pytest.mark.parametrize("size, shortened", [(3000, False), (9000, True)])
def test_a_rewrite_must_free_a_quarter_of_the_budget(size, shortened):
    session = _session()
    for number in range(3):  # stays whole: the request is past the budget with little to free
        _step(session, 100 + number, "write", "w" * 7000)
    _step(session, 0, content="x" * size)
    for number in range(1, 4):
        _step(session, number, content="ok")
    assert (len(_results(session)[3]) < size) is shortened


def test_the_requests_before_this_one_neither_count_nor_change():
    session = _session()
    session.accept_turn(turn(STOP_END, TextPart("h" * 19_000)))
    session.add_user_text("second")
    for number in range(4):
        _step(session, number)
    assert _results(session) == ["x" * 4000] * 4  # the request alone is under the budget
    first = AgentSession(AnthropicProvider(ProviderConfig("m")), [READ], "S",
                         limits=AgentLimits(max_history_chars=1_000_000))
    first.add_user_text("work")
    _step(first, 0)
    session = _session_without_a_request()
    session._limits = AgentLimits(max_history_chars=20_000, max_model_turns=60)
    assert session.restore_history(first.messages)
    session.add_user_text("second")
    for number in range(1, 30):
        _step(session, number)
    assert _results(session)[0] == "x" * 4000


def test_an_answer_of_a_tool_that_changes_something_stays_whole():
    session = _session()
    _step(session, 0, "write", json.dumps({"layer_id": "Buffer_1234", "fields": "f" * 3000}))
    for number in range(1, 30):
        _step(session, number)
    assert "Buffer_1234" in _results(session)[0] and len(_results(session)[1]) < 300


def test_a_result_read_again_is_not_taken_out_again():
    session = _session()
    for number in range(30):
        _step(session, number)
    assert len(_results(session)[0]) < 300
    _step(session, 100, arguments={"n": 0})  # the call of the first step, made again
    for number in range(101, 130):
        _step(session, number)
    assert _results(session)[30] == "x" * 4000


def test_errors_and_short_answers_stay():
    messages = [Message(ROLE_USER, ())]
    for number, content in enumerate(["e" * 5000, "s" * 900, "l" * 5000, "a", "b", "c"]):
        messages.append(Message(ROLE_ASSISTANT, (ToolCallPart(str(number), "read", {}),)))
        messages.append(Message(ROLE_USER, (ToolResultPart(str(number), content, is_error=number == 0),)))
    shortened, count = trim_read_results(messages, 0)
    contents = [message.parts[0].content for message in shortened if message.parts
                and isinstance(message.parts[0], ToolResultPart)]
    assert contents[-3:] == ["a", "b", "c"]
    assert count == 1 and contents[:2] == ["e" * 5000, "s" * 900] and len(contents[2]) < 300


def _fail(session, number, name="write", error=None):
    field = f"f{number}"
    _step(session, number, name, error if error is not None else f"no field '{field}' in the layer", True,
          arguments={"field": field})


def test_a_tool_that_fails_the_same_way_with_new_arguments_ends_the_steps():
    session = _session()
    for number in range(SIMILAR_FAILURES - 1):
        _fail(session, number)
    assert not session._summary_only
    _fail(session, 50)
    assert session._summary_only


@pytest.mark.parametrize("tool", ["write", "read"])
def test_a_call_that_works_in_between_starts_the_count_again(tool):
    session = _session()
    for number in range(3 * SIMILAR_FAILURES):
        _fail(session, number)
        _step(session, 100 + number, tool, "done")
    assert not session._summary_only


@pytest.mark.parametrize("errors", [
    [f"the server said {code}" for code in (404, 404, 403, 500, 404, 403)],
    [f"Invalid arguments: {name!r} is required" for name in "abcdef"],
    ["x" * 300 + cause for cause in ("no memory", "bad geometry", "unknown field", "no CRS", "disk full", "no data")],
    [DECLINED] * 6,
    [CONNECTOR_DECLINED.format("'c'")] * 6,
])
def test_what_is_not_the_same_failure(errors):
    session = _session()
    for number, error in enumerate(errors):
        _fail(session, number, error=error)
    assert not session._summary_only


@pytest.mark.parametrize("error", ["layer {} not found", "The layer {} can't be read: it isn't a vector layer"])
def test_the_same_failure_that_says_back_the_values_of_its_call(error):
    session = _session()
    for number, name in enumerate(("roads", "parks", "lakes", "zones", "towns")):
        _step(session, number, "write", error.format(name), True, arguments={"layers": [name], "size": number + 1})
    assert session._summary_only


def test_a_new_request_or_a_word_of_the_user_starts_the_count_again():
    for again in (AgentSession.add_user_text, AgentSession.add_followup_text):
        session = _session()
        for number in range(SIMILAR_FAILURES - 1):
            _fail(session, number)
        again(session, "again")
        _fail(session, 9)
        assert not session._summary_only, again.__name__


def _again(session, number, content="the same answer", name="read"):
    """The same call each time (its arguments do not follow ``number``), as a model that goes round in circles."""
    _step(session, number, name, content, arguments={"layer": "roads"})


def test_the_same_call_with_the_same_answer_ends_the_steps():
    """2026-12-28: only calls that failed ended the steps; one that worked, asked again and again, went on to the
    limit of the turns, each one paid for."""
    session = _session()
    for number in range(SAME_ANSWERS - 1):
        _again(session, number)
    assert not session._summary_only
    _again(session, 50)
    assert session._summary_only


def test_an_answer_that_changed_or_another_call_in_between_is_progress():
    session = _session()
    for number in range(3 * SAME_ANSWERS):  # a state read again after each change: another answer each time
        _again(session, number, content=f"{number} features")
    assert not session._summary_only
    session = _session()
    for number in range(3 * SAME_ANSWERS):
        _again(session, number)
        _step(session, 100 + number, "write", "done", arguments={"layer": "roads"})
    assert not session._summary_only


def test_a_turn_in_which_a_call_fails_is_left_to_the_rules_of_the_failures():
    """Those rules leave room for a correction: a success next to a failure is progress for them."""
    session = _session()
    for number in range(2):
        _step(session, number, "read", "no such layer", True, arguments={"layer": "roads"})
    assert not session._summary_only and session._same == (None, 0)
    session = _session()
    for number in range(2 * SAME_ANSWERS):
        calls = [ToolCallPart(f"a{number}", "read", {"layer": "missing"}),
                 ToolCallPart(f"b{number}", "read", {"layer": "roads"})]
        session.accept_turn(turn(STOP_TOOL_USE, *calls))
        session.add_tool_results([ToolResultPart(f"a{number}", f"no such layer ({number})", True),
                                  ToolResultPart(f"b{number}", "the same answer")])
    assert not session._summary_only and session._same == (None, 0)


def test_the_same_words_with_another_image_are_another_answer():
    session = _session()
    for number in range(2 * SAME_ANSWERS):  # the map looked at after each change
        session.accept_turn(turn(STOP_TOOL_USE, ToolCallPart(f"c{number}", "view_map", {})))
        session.add_tool_results([ToolResultPart(f"c{number}", "width 1024", images=(("image/jpeg", str(number)),))])
    assert not session._summary_only
    session = _session()
    for number in range(SAME_ANSWERS):
        session.accept_turn(turn(STOP_TOOL_USE, ToolCallPart(f"c{number}", "view_map", {})))
        session.add_tool_results([ToolResultPart(f"c{number}", "width 1024", images=(("image/jpeg", "same"),))])
    assert session._summary_only


def test_a_new_request_or_a_word_of_the_user_starts_the_same_answers_again():
    for again in (AgentSession.add_user_text, AgentSession.add_followup_text):
        session = _session()
        for number in range(SAME_ANSWERS - 1):
            _again(session, number)
        again(session, "again")
        _again(session, 9)
        assert not session._summary_only, again.__name__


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


def test_the_note_is_no_request_of_the_user():
    session = _session()
    session.accept_turn(turn(STOP_END, TextPart("answer")))
    session.add_user_text("second")
    _step(session, 1, "write", "done")
    session.interrupt_request("x", forget=True)
    note = session.messages[-1]
    assert [is_request(message) for message in session.messages] == [True, False, False]
    assert FORGOTTEN_NOTE.format(1, "write")[:60] in _line(list(session.messages), ["write"])
    summed, _count = compact([note] + list(session.messages[:2])
                             + [Message(ROLE_USER, (TextPart("third " + "y" * 3000),))], 100, ["write"])
    assert "are still in place" in summed[0].parts[0].text


def test_a_conversation_of_the_note_alone_is_not_taken_up_and_the_whole_state_follows_it():
    session = _session()
    _step(session, 1, "write", "done")
    session.interrupt_request("x", forget=True)
    assert not dump(session.messages)
    assert not _session_without_a_request().restore_history(session.messages)
    asked = []
    session.add_user_text("go on", lambda full: asked.append(full) or "state")
    assert asked == [True]


def _session_without_a_request():
    return AgentSession(AnthropicProvider(ProviderConfig("m")), [READ, WRITE], "S")
