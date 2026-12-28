"""Cloud credentials are bound to an origin and paid retries retain one request id."""
import base64
from dataclasses import replace
import hashlib
import json
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from core.agent import cloud_session, sign_in_page
from core.agent.cloud_session import (
    DEFAULT_URL, SIGN_IN_SECONDS, Discovery, Login, Session, SignInRefused, service_url,
)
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


@pytest.mark.parametrize('announced, asked', [
    ({}, 'openid profile email'), ({'scope': 'openid profile email'}, 'openid profile email'),
    ({'scope': 'openid profile email offline_access'}, 'openid profile email offline_access'),
    ({'scope': 'offline_access admin'}, 'openid profile email offline_access'),
    ({'scope': 'not_offline_access'}, 'openid profile email'), ({'scope': ['offline_access']}, 'openid profile email'),
    ({'scope': None}, 'openid profile email')])
def test_a_session_that_lasts_is_asked_for_only_where_the_service_says_it_gives_one(announced, asked):
    """Asked of an older service, the scope is refused with the whole sign-in; nothing else announced is asked for."""
    document = dict(discovery().__dict__, api_url=DEFAULT_URL)
    found = Discovery.read({**{key: value for key, value in document.items() if key != 'scope'}, **announced}, DEFAULT_URL)
    assert parse_qs(urlsplit(Login(found, 49123).authorization_url()).query)['scope'] == [asked]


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


HOST = '127.0.0.1:49123'


def _back(flow, **answer):
    return '/?' + urlencode({'state': flow.state, **answer})


def test_a_sign_in_holds_fifteen_minutes_for_one_return_with_its_own_state(monkeypatch):
    """Creating an account and confirming its e-mail took more than the 180 s of before."""
    clock = [1000.0]
    monkeypatch.setattr(cloud_session.time, 'monotonic', lambda: clock[0])
    flow, late = Login(discovery(), 49123), Login(discovery(), 49123)
    assert SIGN_IN_SECONDS == 900
    clock[0] += 899
    for target in ('/?state=wrong&code=x', '/?code=x', '/', '/?' + urlencode([('state', flow.state)] * 2 + [('code', 'x')])):
        with pytest.raises(ValueError) as refused:
            flow.token_form(target, HOST)
        assert not isinstance(refused.value, SignInRefused) and not flow.used  # still waited for
    assert flow.token_form(_back(flow, code='good'), HOST)['code'] == 'good'
    with pytest.raises(ValueError):
        flow.token_form(_back(flow, code='good'), HOST)
    clock[0] += 2
    with pytest.raises(ValueError):
        late.token_form(_back(late, code='good'), HOST)
    late.opened_again()  # its page opened once more in the browser: fifteen minutes again, for the same state
    assert late.token_form(_back(late, code='good'), HOST)['code'] == 'good'


@pytest.mark.parametrize('answer', [
    {'error': 'server_error'}, {'error': ''}, {'error': 'access_denied', 'code': 'x'},
    {'error': 'temporarily_unavailable', 'code': 'x'}, {}, {'code': ''}, {'code': 'x' * 4097}])
def test_an_error_of_the_identity_service_ends_the_sign_in_instead_of_being_waited_for(answer):
    flow = Login(discovery(), 49123)
    with pytest.raises(SignInRefused):
        flow.token_form(_back(flow, **answer), HOST)
    with pytest.raises(ValueError):  # over: a second return, even a good one, brings nothing
        flow.token_form(_back(flow, code='good'), HOST)


def test_a_page_the_identity_service_let_expire_leaves_the_sign_in_to_the_other_page():
    """The same sign-in opened twice in the browser: the older page says it is over, the other one still ends it."""
    flow = Login(discovery(), 49123)
    stale = _back(flow, error='temporarily_unavailable', error_description='authentication_expired')
    for _once_more in range(2):
        with pytest.raises(SignInRefused):
            flow.token_form(stale, HOST)
        assert not flow.used
    with pytest.raises(ValueError) as refused:
        flow.token_form('/?state=wrong&error=temporarily_unavailable', HOST)
    assert not isinstance(refused.value, SignInRefused)
    assert flow.token_form(_back(flow, code='good'), HOST)['code'] == 'good'


def _token(**claims):
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b'=').decode()
    return part({'alg': 'RS256'}) + '.' + part(claims) + '.signature'


def _session(now=1000, origin=DEFAULT_URL, access=None, refresh='opaque', expires_in=300):
    return Session.from_tokens(discovery(origin), {
        'access_token': access or _token(sub='anna', sid='s1', exp=1300), 'refresh_token': refresh,
        'token_type': 'Bearer', 'expires_in': expires_in}, now=now)


def test_two_sessions_are_of_the_same_account_by_its_identifier_alone():
    mine = _session()
    again = _session(access=_token(sub='anna', sid='s2', exp=9000))
    other = _session(access=_token(sub='bernard', sid='s3', exp=9000))
    assert mine.same_account(again) and again.same_account(mine)
    assert not mine.same_account(other)
    assert not mine.same_account(_session(origin='https://other.example'))  # the same name at another service
    for unreadable in ('opaque-token', 'a.b', 'a.%%%.c', 'a.' + base64.urlsafe_b64encode(b'[1]').decode() + '.c',
                       _token(sub=''), _token(sub=7), _token()):
        unknown = _session(access=unreadable)
        assert not unknown.same_account(unknown) and not mine.same_account(unknown), unreadable
    # Closing one closes the other when the service holds them as one session: said only when both are known
    assert mine.apart_from(again) and not mine.apart_from(_session())
    assert not mine.apart_from(_session(access='opaque-token')) and not _session(access='opaque-token').apart_from(mine)


def test_a_session_is_over_when_its_refresh_token_is_by_the_clock_of_this_computer():
    refresh = _token(exp=2800)  # half an hour after 1000, by the clock of the service
    session = _session(refresh=refresh)
    assert session.expired(now=1500) and not session.over(now=1500)  # renewed at the next request
    assert not session.over(now=2799) and session.over(now=2800)
    # A computer an hour late, then an hour early: the same half hour
    for skew in (-3600, 3600):
        skewed = _session(now=1000 + skew, refresh=refresh)
        assert not skewed.over(now=2799 + skew) and skewed.over(now=2800 + skew)
    for silent in ('opaque', _token(), _token(exp='soon'), _token(exp=True), _token(exp=-1), _token(exp=1 << 60)):
        assert not _session(refresh=silent).over(now=1e12), silent
    assert not _session(access='opaque', refresh=refresh).over(now=1e12)


def test_the_page_of_the_browser_loads_nothing_and_says_its_words_as_text():
    raw = sign_in_page.answer('Connecté <b>', ['a & b', '"<script>alert(1)</script>"'], mark='done', language='pt_BR')
    head, _, body = raw.partition(b'\r\n\r\n')
    lines = head.decode('ascii').split('\r\n')
    headers = dict(line.split(': ', 1) for line in lines[1:])
    assert lines[0] == 'HTTP/1.1 200 OK' and headers['Content-Length'] == str(len(body))
    assert headers['Cache-Control'] == 'no-store' and headers['Connection'] == 'close'
    page = body.decode('utf-8')
    assert '<html lang="pt-BR">' in page and 'class="done"' in page
    assert 'Connecté &lt;b&gt;' in page and 'a &amp; b' in page and '<script' not in page
    # Nothing from anywhere: no address, no script, and the browser is told to load none
    assert not [word for word in ('http:', 'https:', '//', 'url(', '@import', 'src=') if word in page]
    style = page.split('<style>')[1].split('</style>')[0]
    digest = base64.b64encode(hashlib.sha256(style.encode('utf-8')).digest()).decode()
    policy = headers['Content-Security-Policy']
    assert policy.startswith("default-src 'none'; style-src 'sha256-" + digest + "'") and 'unsafe' not in policy
    assert '<style' not in page.replace('<style>', '', 1) and ' style=' not in page  # only the one allowed


@pytest.mark.parametrize('language', ['', 'x', 'fr"><script>', '<MagicMock>', 'é'])
def test_a_language_that_is_none_gives_a_page_in_english(language):
    raw = sign_in_page.answer('Sign-in cancelled', [], language=language, status='400 Bad Request')
    assert raw.startswith(b'HTTP/1.1 400 Bad Request\r\n') and b'<html lang="en">' in raw and b'class="stopped"' in raw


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


def _refused(status=401):
    from core.agent.messages import ProviderError
    return ProviderError('auth', 'Session expired or invalid', status=status)


def test_a_session_the_service_refuses_is_renewed_once_for_a_request_of_the_user():
    """The clock of the computer put back after the sign-in: the token was over for the service and good for QGIS, which
    asked to sign in again while the session could be renewed (audit of 27/12/2026)."""
    provider, session = _cloud_session()
    asked = []

    def source(*refused):
        asked.append(refused)
        return 'renewed' if refused else 'token'
    provider.set_access_token_source(source)
    first = session.next_request()
    assert session.renewing(_refused()) is True
    second = session.next_request()
    assert asked == [(), ('token',)] and second.headers['Authorization'] == 'Bearer renewed'
    assert second.headers['X-Request-ID'] == first.headers['X-Request-ID']  # refused at the door: it was not taken
    session.next_request()
    assert asked[-1] == ()  # what was refused is renewed once, not at each turn that follows
    assert session.renewing(_refused()) is False  # the same request: no loop
    session.add_user_text('Another question')
    session.next_request()
    assert session.renewing(_refused()) is True


def test_a_request_stopped_while_its_session_is_renewed_says_nothing_of_the_next_one():
    """Stop, then another request, before the session of the first one is renewed: the first try ended last, and its token
    passed for the one just refused, so that a good one was renewed (review of 28/12/2026)."""
    provider, session = _cloud_session()
    asked = []

    def source(*refused):
        asked.append(refused)
        if refused == ('token',) and len(asked) == 2:  # its answer waited for in an event loop, where the user goes on
            session.add_user_text('Another question')
            session.next_request()
            return 'renewed'
        return 'token'
    provider.set_access_token_source(source)
    session.next_request()
    assert session.renewing(_refused()) is True
    session.next_request()
    assert session.renewing(_refused()) is True  # the refusal of the other question, sent with ``token``
    session.next_request()
    assert asked == [(), ('token',), (), ('token',)]


@pytest.mark.parametrize('status', [None, 403, 429, 502])
def test_only_a_refusal_of_the_session_renews_it(status):
    provider, session = _cloud_session()
    provider.set_access_token_source(lambda *_refused: 'token')
    session.next_request()
    assert session.renewing(_refused(status)) is False


def test_a_provider_without_a_session_to_renew_renews_nothing():
    from core.agent.session import AgentSession
    session = AgentSession(AnthropicProvider(ProviderConfig('m', api_key='k')), [], 'prompt')
    session.add_user_text('hello')
    assert session.renewing(_refused()) is False
    _, cloud = _cloud_session()  # the token given with its configuration, and nothing to renew it with
    cloud.next_request()
    assert cloud.renewing(_refused()) is False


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


@pytest.mark.parametrize('document, closed', [
    ({'sales_open': False}, True), ({'sales_open': False, 'trial_units': 0}, True),
    ({'sales_open': False, 'trial_units': 25}, False),  # its trial opens the agent
    ({'sales_open': True}, False), ({'sales_open': True, 'trial_units': 0}, False),
    ({}, False), ({'trial_units': 0}, False),  # a service that does not say: nothing is said
    ({'sales_open': None}, False), ({'sales_open': 0}, False), ({'sales_open': 'false'}, False),
    (None, False), (['sales_open'], False),
])
def test_an_account_opens_no_agent_only_where_the_service_says_so(document, closed):
    from core.agent.cloud_session import opens_no_agent
    assert opens_no_agent(document) is closed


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
