"""The usage of FilterMate Cloud by request: one identifier and one kind for all the calls of a request, never its words."""
import json
import uuid
from types import SimpleNamespace

import pytest

from core.agent.chat_engine import ChatEngine
from core.agent.cloud_usage import Balance, balance, gathers_requests, request_cost
from core.agent.messages import (ROLE_ASSISTANT, STOP_END, STOP_TOOL_USE, Message, TextPart, ToolCallPart, ToolResultPart,
                                 TurnComplete)
from core.agent.providers import create_provider
from core.agent.providers.base import ProviderConfig
from core.agent.request_kind import (ANALYSIS, DATA, DICTATION, FILTER, KINDS, NEUTRAL, OTHER, OUTPUT, QUESTION, STYLE,
                                     SUGGESTIONS, TOOL_KINDS, first_kind, tool_kind)
from core.agent.session import AgentSession
from core.agent.speech import cloud_transcription_request
from core.agent.tool_catalog import USE_TOOLS, chat_tools

pytestmark = pytest.mark.unit


def cloud(kind=""):
    provider = create_provider(ProviderConfig('filtermate_cloud', 'claude-haiku-5-5', 'https://cloud.example', 'token'))
    return AgentSession(provider, (), "system", kind=kind)


def said(session):
    headers = session.next_request().headers
    return headers['X-Agent-Request'], headers['X-Agent-Request-Kind']


def run(session, *names, error=False):
    calls = tuple(ToolCallPart(f"c{rank}", name, {}) for rank, name in enumerate(names))
    session.accept_turn(TurnComplete(Message(ROLE_ASSISTANT, calls), STOP_TOOL_USE))
    session.add_tool_results([ToolResultPart(call.call_id, "{}", is_error=error) for call in calls])


def test_every_tool_that_changes_something_has_its_kind():
    """A tool added to the catalogue is put in a kind on purpose, never read as an analysis by default."""
    changing = {tool.name for tool in chat_tools() if not tool.read_only}
    assert changing - set(TOOL_KINDS) - NEUTRAL == set()
    known = {tool.name for tool in chat_tools()} | {USE_TOOLS, "contact_sheet"}
    assert (set(TOOL_KINDS) | NEUTRAL) - known == set()  # and no name of a tool that is gone
    assert not set(TOOL_KINDS) & NEUTRAL


def test_the_list_is_the_one_of_the_service():
    # filtermate_cloud/kinds.py holds the reference, in the order that decides: change both.
    assert KINDS == ('output', 'panel', 'processing', 'data', 'filter', 'style', 'settings', 'analysis', 'question',
                     'suggestions', 'dictation', 'other')
    assert set(TOOL_KINDS.values()) <= set(KINDS) - {QUESTION, SUGGESTIONS, DICTATION, OTHER}


def test_a_tool_that_reads_or_one_of_a_connector_is_an_analysis():
    assert tool_kind("describe_layer") == tool_kind("mcp_notes_write") == ANALYSIS
    assert tool_kind("load_skill") == QUESTION
    assert first_kind(STYLE, DATA) == first_kind(DATA, STYLE) == DATA


def test_all_the_calls_of_a_request_share_an_identifier_and_the_kind_only_moves_up():
    session = cloud()
    session.add_user_text("Add the buildings of Toulouse, secretly")
    first, kind = said(session)
    assert str(uuid.UUID(first)) == first and kind == QUESTION
    seen = []
    for names in (("load_skill",), ("describe_layer",), ("set_layer_style",), ("add_osm_features",),
                  ("set_layer_style", "zoom_to")):
        run(session, *names)
        seen.append(said(session))
    assert seen == [(first, QUESTION), (first, ANALYSIS), (first, STYLE), (first, DATA), (first, DATA)]
    assert "secretly" not in json.dumps(dict(session.next_request().headers))


def test_the_calls_keep_an_identifier_of_their_own():
    session = cloud()
    session.add_user_text("Hello there")
    before = session.next_request().headers
    run(session, "describe_layer")
    after = session.next_request().headers
    assert before['X-Request-ID'] != after['X-Request-ID'] and before['X-Agent-Request'] == after['X-Agent-Request']


def test_a_tool_that_failed_or_was_refused_says_nothing_of_the_request():
    session = cloud()
    session.add_user_text("Export the roads")
    run(session, "export_layers", error=True)
    assert said(session)[1] == QUESTION
    run(session, "export_layers")
    assert said(session)[1] == OUTPUT


def test_another_request_starts_over_and_one_that_goes_on_keeps_its_identifier():
    session = cloud()
    session.add_user_text("Filter")
    run(session, "apply_filter")
    first, kind = said(session)
    assert kind == FILTER
    session.accept_turn(TurnComplete(Message(ROLE_ASSISTANT, (TextPart("Done."),)), STOP_END))
    session.add_user_text("And now?")
    second, kind = said(session)
    assert second != first and kind == QUESTION
    session.add_user_text("Go on", request_id=first)
    assert said(session) == (first, QUESTION)


def test_the_look_at_the_map_is_always_a_suggestion():
    session = cloud(kind=SUGGESTIONS)
    session.add_user_text("Look")
    run(session, "describe_layer", "view_map")
    assert said(session)[1] == SUGGESTIONS


@pytest.mark.parametrize('kind, base', [('anthropic', 'https://api.anthropic.com'), ('openai_compatible', 'https://api.openai.com/v1'),
                                        ('ollama', 'http://localhost:11434')])
def test_no_other_provider_gets_them(kind, base):
    session = AgentSession(create_provider(ProviderConfig(kind, 'm', base, 'k')), (), "system")
    session.add_user_text("Filter")
    assert not [name for name in session.next_request().headers if name.lower().startswith('x-')
                and 'agent' in name.lower()]


def test_the_engine_hands_the_identifier_of_the_request():
    sent = []
    transport = SimpleNamespace(start=lambda request, _parser, _event: sent.append(request) or SimpleNamespace(
        abort=lambda: None))
    engine = ChatEngine(cloud(), SimpleNamespace(sent=lambda: None, spec=lambda name: None), transport,
                        SimpleNamespace(), SimpleNamespace())
    assert engine.send("Filter", request_id="11111111-1111-4111-8111-111111111111")
    assert sent[0].headers['X-Agent-Request'] == "11111111-1111-4111-8111-111111111111"


def test_a_dictation_says_the_request_it_opens():
    wav = b'RIFF' + b'\0' * 4 + b'WAVE' + b'\0' * 100
    request = cloud_transcription_request('https://cloud.example', wav, 'token', opens='abc')
    assert (request.headers['X-Agent-Request'], request.headers['X-Agent-Request-Kind']) == ('abc', DICTATION)
    assert 'X-Agent-Request' not in cloud_transcription_request('https://cloud.example', wav, 'token').headers


USAGE = {'limit_micro_usd': 15_000_000, 'remaining_micro_usd': 4_120_000, 'requests': [
    {'id': 'b', 'state': 'pending', 'charged_amount': 5000, 'reserved_amount': 9000, 'usage_confirmed': False},
    {'id': 'a', 'state': 'settled', 'charged_amount': 13_000, 'reserved_amount': 0, 'usage_confirmed': True}]}


def test_the_usage_gives_the_cost_of_a_request_and_what_is_left():
    left = balance(USAGE)
    assert (left.limit, left.left) == (1500, 412) and left.used == pytest.approx(0.72533, abs=1e-4)
    settled, pending = request_cost(USAGE, 'a'), request_cost(USAGE, 'b')
    assert (settled.units, settled.settled, settled.confirmed) == (1.3, True, True)
    assert (pending.units, pending.settled, pending.confirmed) == (0.5, False, False)
    assert request_cost(USAGE, 'c') is None and request_cost(USAGE, '') is None


def test_a_trial_has_its_own_units():
    assert balance({'limit_micro_usd': 0, 'remaining_micro_usd': 0, 'trial_limit_micro_usd': 250_000,
                    'trial_remaining_micro_usd': 100_000}) == Balance(25, 10)


def test_the_part_of_a_month_opened_before_its_payment_is_said_so():
    assert balance({'limit_micro_usd': 200_000, 'remaining_micro_usd': 10_000, 'renewal_pending': True}) == Balance(20, 1, True)


@pytest.mark.parametrize('usage', [None, [], {}, {'calls': []}, {'requests': None}, {'requests': ['a', {'id': 'a'}]},
                                   {'requests': [{'id': 'a', 'charged_amount': '1', 'reserved_amount': 0}]},
                                   {'limit_micro_usd': True, 'remaining_micro_usd': 1},
                                   {'limit_micro_usd': -5, 'remaining_micro_usd': 1},
                                   {'limit_micro_usd': 10 ** 400, 'remaining_micro_usd': 1}, {'limit_micro_usd': 5}])
def test_an_older_service_or_an_odd_answer_says_nothing(usage):
    assert request_cost(usage, 'a') is None and balance(usage) is None
    assert gathers_requests(usage) is (isinstance(usage, dict) and isinstance(usage.get('requests'), list))
