"""Cloud credentials are bound to an origin and paid retries retain one request id."""
import base64
from dataclasses import replace
import hashlib
import json
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from core.agent.cloud_session import DEFAULT_URL, Discovery, Login, Session, service_url
from core.agent.providers import create_provider
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig

pytestmark = pytest.mark.unit


def discovery(origin=DEFAULT_URL):
    issuer = origin + '/auth/realms/filtermate'
    return Discovery.read({'api_url': origin, 'issuer': issuer, 'client_id': 'filtermate-plugin',
        'authorization_endpoint': issuer + '/protocol/openid-connect/auth',
        'token_endpoint': issuer + '/protocol/openid-connect/token'}, origin)


@pytest.mark.parametrize('url', [
    'http://example.org', 'https://user:password@example.org', DEFAULT_URL + '/v1',
    DEFAULT_URL + '?token=x', DEFAULT_URL + '#x',
])
def test_service_address_cannot_redirect_credentials(url):
    with pytest.raises(ValueError):
        service_url(url)


def test_discovery_cannot_send_code_verifier_to_a_different_origin():
    data = discovery().__dict__.copy()
    data['api_url'] = data.pop('origin')
    data['token_endpoint'] = 'https://attacker.invalid/token'
    with pytest.raises(ValueError):
        Discovery.read(data, DEFAULT_URL)


def test_pkce_uses_random_state_s256_and_single_use_callback():
    flow = Login(discovery(), 49123)
    other = Login(discovery(), 49123)
    assert flow.state != other.state and flow.verifier != other.verifier
    query = parse_qs(urlsplit(flow.authorization_url()).query)
    expected = base64.urlsafe_b64encode(hashlib.sha256(flow.verifier.encode()).digest()).rstrip(b'=').decode()
    assert query['code_challenge'] == [expected] and query['code_challenge_method'] == ['S256']
    assert flow.verifier not in flow.authorization_url()
    assert parse_qs(urlsplit(flow.authorization_url('create')).query)['prompt'] == ['create']
    assert parse_qs(urlsplit(flow.authorization_url('login')).query)['prompt'] == ['login']
    callback = '/?' + urlencode({'state': flow.state, 'code': 'code-only'})
    for target, host in [(callback, 'attacker.invalid'), ('https://attacker.invalid' + callback, '127.0.0.1:49123'),
                         ('/?state=wrong&code=x', '127.0.0.1:49123')]:
        with pytest.raises(ValueError):
            flow.token_form(target, host)
    form = flow.token_form(callback, '127.0.0.1:49123')
    assert form['code_verifier'] == flow.verifier and form['redirect_uri'] == 'http://127.0.0.1:49123'
    with pytest.raises(ValueError):
        flow.token_form(callback, '127.0.0.1:49123')


def test_authorization_denial_consumes_only_a_callback_for_the_current_sign_in():
    flow = Login(discovery(), 49123)
    host = '127.0.0.1:49123'
    denial = '/?' + urlencode({'state': flow.state, 'error': 'access_denied'})
    with pytest.raises(ValueError):
        flow.token_form('/?state=other-request&error=access_denied', host)
    assert not flow.used
    assert flow.token_form(denial, host) is None
    with pytest.raises(ValueError):
        flow.token_form(denial, host)


def test_sessions_hide_secrets_and_refuse_another_service_or_token_destination():
    session = Session.from_tokens(discovery(), {'access_token': 'personal-access', 'refresh_token': 'personal-refresh',
        'token_type': 'Bearer', 'expires_in': 300}, now=1000)
    assert 'personal' not in repr(session)
    assert Session.load(session.serialize(), DEFAULT_URL) == session
    assert not session.expired(now=1269) and session.expired(now=1270)
    with pytest.raises(ValueError):
        Session.load(session.serialize(), 'https://other.invalid')
    with pytest.raises(ValueError):
        Session.load(replace(session, token_endpoint='https://other.invalid/token').serialize(), DEFAULT_URL)
    with pytest.raises(ValueError):
        Session.load(replace(session, expires_at=float('nan')).serialize(), DEFAULT_URL)


def test_cloud_wire_contains_only_personal_access_and_no_provider_or_refresh_key():
    provider = create_provider(ProviderConfig('claude-haiku-5-5',
        api_key='personal-access', base_url=DEFAULT_URL, max_tokens=4096, haiku_optimized=True))
    request = provider.build_request('Specialized prompt', [], [])
    assert request.url == DEFAULT_URL + '/v1/agent/messages'  # the service composes FilterMate's agent there
    assert request.headers['Authorization'] == 'Bearer personal-access'
    assert 'x-api-key' not in {name.lower() for name in request.headers}
    assert 'personal' not in request.body.decode()
    assert provider.build_request('Specialized prompt', [], []).headers['X-Request-ID'] == request.headers['X-Request-ID']
    assert provider.build_request('Different request', [], []).headers['X-Request-ID'] != request.headers['X-Request-ID']
    assert json.loads(request.body)['max_tokens'] == 4096
    provider.set_access_token_source(lambda: 'renewed-personal-access')
    renewed = provider.build_request('Specialized prompt', [], [])
    assert renewed.headers['Authorization'] == 'Bearer renewed-personal-access'
    assert renewed.headers['X-Request-ID'] == request.headers['X-Request-ID']
    parser = provider.new_parser()
    parser.feed(b'event: message_stop\ndata: {"type":"message_stop"}\n\n')
    assert provider.build_request('Specialized prompt', [], []).headers['X-Request-ID'] != request.headers['X-Request-ID']


def test_a_deliberate_new_request_can_follow_a_failed_identical_one():
    from core.agent.session import AgentSession, CAUSE_FAILED
    provider = create_provider(ProviderConfig('claude-haiku-5-5',
        api_key='personal-access', base_url=DEFAULT_URL))
    session = AgentSession(provider, [], 'prompt')
    session.add_user_text('Same question')
    first = session.next_request()
    assert session.next_request().headers['X-Request-ID'] == first.headers['X-Request-ID']
    session.interrupt_request(CAUSE_FAILED, forget=True)
    session.add_user_text('Same question')
    second = session.next_request()
    assert first.body == second.body
    assert first.headers['X-Request-ID'] != second.headers['X-Request-ID']


def _cloud_session():
    from core.agent.session import AgentSession
    provider = create_provider(ProviderConfig('claude-haiku-5-5',
        api_key='personal-access', base_url=DEFAULT_URL))
    session = AgentSession(provider, [], 'prompt')
    session.add_user_text('Same question')
    return provider, session


@pytest.mark.parametrize('status,retry_after,again', [
    (502, None, False), (500, None, False), (529, None, False), (409, None, False),
    (503, None, False),  # service_budget_exhausted: found out after the identifier was taken
    (503, 20.0, True),  # the identity service down: refused at the door, with when to come back
    (429, None, True), (None, None, True)])
def test_only_what_the_service_cannot_have_taken_is_asked_again_by_itself(status, retry_after, again):
    """The service settles a request it took even when the model failed (502): a new try under the same identifier
    is refused (409 request_already_submitted, shown raw before the audit of 2026-12-06), under a new one it is
    charged a second time. 429 is a refusal at the door; no status at all is no answer."""
    from core.agent.messages import ProviderError
    _, session = _cloud_session()
    first = session.next_request().headers['X-Request-ID']
    session.new_parser()
    assert session.retrying(ProviderError('server', 'x', status=status, retry_after=retry_after)) is again
    assert session.next_request().headers['X-Request-ID'] == first  # never a new identifier without the user


def test_a_try_whose_answer_had_started_is_not_asked_again_by_itself():
    """An error inside the stream, or a connection cut in the middle: the request ran, and is settled."""
    from core.agent.messages import ProviderError
    _, session = _cloud_session()
    session.next_request()
    parser = session.new_parser()
    parser.feed(b'event: message_start\ndata: {"type":"message_start","message":{"usage":{"input_tokens":3}}}\n\n')
    assert session.retrying(ProviderError('server', 'Overloaded', status=529)) is False
    assert session.retrying(ProviderError('network', 'reset', transient=True)) is False
    session.new_parser()  # the next try starts clean
    assert session.retrying(ProviderError('network', 'reset', transient=True)) is True


def test_a_provider_that_does_not_bill_its_requests_is_asked_again_as_before():
    from core.agent.messages import ProviderError
    from core.agent.session import AgentSession
    session = AgentSession(AnthropicProvider(ProviderConfig('m', api_key='k')), [], 'prompt')
    session.add_user_text('hello')
    assert session.retrying(ProviderError('server', 'Overloaded', status=529)) is True


class _SignInAgain(ValueError):
    sign_in_again = True  # as adapters/agent/cloud_account.py ReconnectRequired


class _AccountSays(ValueError):
    cloud_public = True  # as CloudAccountError: words for the user, but not a session to open again


@pytest.mark.parametrize('raised,kind,reason', [
    (_SignInAgain('Your Cloud session expired. Sign in again.'), 'auth', 'session'),
    (ValueError('The identity service did not answer.'), 'network', 'identity'),
    (_AccountSays('The service could not complete this request.'), 'network', 'identity'),  # the identity in 5xx
])
def test_a_session_that_cannot_be_used_says_so_instead_of_request_not_sent(raised, kind, reason):
    from core.agent.messages import RequestNotSent
    provider, session = _cloud_session()

    def source():
        raise raised
    provider.set_access_token_source(source)
    with pytest.raises(RequestNotSent) as refused:
        session.next_request()
    error = refused.value.error
    assert (error.kind, error.reason, error.message) == (kind, reason, str(raised))


def test_an_unexpected_failure_of_the_token_source_is_not_dressed_as_a_session_problem():
    provider, session = _cloud_session()

    def source():
        raise RuntimeError('a bug, not a session')
    provider.set_access_token_source(source)
    with pytest.raises(RuntimeError):
        session.next_request()


@pytest.mark.parametrize('value, units', [
    ({'trial_units': 25}, 25), ({'trial_units': 0.5}, 0.5), ({}, 0), ({'trial_units': None}, 0),
    ({'trial_units': 0}, 0), ({'trial_units': -3}, 0), ({'trial_units': '25'}, 0), ({'trial_units': True}, 0),
    ({'trial_units': float('nan')}, 0), ({'trial_units': float('inf')}, 0), ({'trial_units': 10 ** 400}, 0),
    (None, 0), (['trial_units'], 0),
])
def test_a_trial_is_offered_only_by_a_finite_number_above_zero(value, units):
    from core.agent.cloud_session import trial_units
    assert trial_units(value) == units


@pytest.mark.parametrize('status, usable', [
    ({'subscription_status': 'active', 'plan': 'essential', 'remaining_units': 12.5}, True),
    ({'subscription_status': 'active', 'plan': 'essential', 'remaining_units': '3'}, True),
    ({'subscription_status': 'active', 'plan': 'essential', 'remaining_units': 0}, False),  # the quota reached
    ({'subscription_status': 'active', 'plan': 'essential'}, False),  # nothing readable left
    ({'subscription_status': 'active', 'remaining_units': 12}, False),  # no plan
    ({'subscription_status': 'past_due', 'plan': 'pro', 'remaining_units': 40}, False),  # a payment to check
    ({'subscription_status': 'none', 'checkout_available': True}, False),  # no subscription
    ({'subscription_status': 'none', 'checkout_available': False}, False),  # sales closed
    ({'subscription_status': 'none', 'trial_units': 25}, True),  # the credit given with the account
    ({'trial_units': 25}, True),  # no subscription said
    ({'subscription_status': 'none', 'trial_units': 0}, False),  # spent
    # Stripe's « trialing »: a subscription in its trial period, as active
    ({'subscription_status': 'trialing', 'plan': 'essential', 'remaining_units': 5}, True),
    ({'subscription_status': 'active', 'plan': 'essential', 'remaining_units': 0, 'trial_units': 3}, True),
    # A trial never covers a payment to check, a payment being confirmed, or a state the plugin does not know
    ({'subscription_status': 'past_due', 'trial_units': 25}, False),
    ({'subscription_status': 'unpaid', 'trial_units': 25}, False),
    ({'subscription_status': 'incomplete', 'trial_units': 25}, False),
    ({'subscription_status': 'none', 'checkout_pending': True, 'trial_units': 25}, False),
    ({'subscription_status': 'suspended', 'trial_units': 25}, False),
    ({}, False), (None, False),
])
def test_the_account_can_be_used_with_units_of_a_trial_or_of_an_active_plan(status, usable):
    from core.agent.cloud_session import account_usable
    assert account_usable(status) is usable


@pytest.mark.parametrize('status, promised', [
    ({'trial_units': 25}, True),  # the public document read when a sign-in starts
    ({'subscription_status': 'none', 'trial_units': 25}, True),
    ({'subscription_status': 'trialing', 'trial_units': 25}, True),
    ({'subscription_status': 'none', 'trial_units': 0}, False),
    # A trial that cannot be used is never promised
    ({'subscription_status': 'past_due', 'trial_units': 25}, False),
    ({'subscription_status': 'none', 'checkout_pending': True, 'trial_units': 25}, False),
    ({'subscription_status': 'canceled', 'trial_units': 25}, False),
    ({}, False), (None, False),
])
def test_a_trial_is_promised_only_when_it_makes_the_account_usable(status, promised):
    from core.agent.cloud_session import trial_usable
    assert trial_usable(status) is promised
