# -*- coding: utf-8 -*-
"""Native OAuth/PKCE state and cloud credentials; pure Python, never written to QGIS settings."""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import hashlib
import json
import math
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

DEFAULT_URL = 'https://filtermate.cloud'
# How long the browser is waited for: an account to create and its e-mail to confirm take more than a few minutes.
SIGN_IN_SECONDS = 900
LASTING = 'offline_access'  # the scope of a session that outlives the one of the browser


def service_url(value: str) -> str:
    value = str(value).strip().rstrip('/')
    parsed = urlsplit(value)
    if (not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment
            or (parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', '::1')))):
        raise ValueError('FilterMate Cloud needs an HTTPS service address')
    return value


def _origin(value):
    parsed = urlsplit(value)
    return parsed.scheme, parsed.hostname, parsed.port


@dataclass(frozen=True)
class Discovery:
    origin: str
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    client_id: str
    scope: str = 'openid profile email'

    @classmethod
    def read(cls, value, origin):
        origin = service_url(origin)
        if not isinstance(value, dict) or value.get('api_url') != origin:
            raise ValueError('The service identity does not match its address')
        urls = [value.get(name, '') for name in ('issuer', 'authorization_endpoint', 'token_endpoint')]
        for url in urls:
            parsed = urlsplit(url)
            if _origin(url) != _origin(origin) or parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError('The identity service must use the same secure origin')
        client_id = value.get('client_id')
        if not isinstance(client_id, str) or not 1 <= len(client_id) <= 200:
            raise ValueError('Invalid native application identity')
        if urls[1:] != [urls[0] + '/protocol/openid-connect/auth', urls[0] + '/protocol/openid-connect/token']:
            raise ValueError('Unexpected identity endpoints')
        # A session that lasts for weeks, asked for only where the service says it gives one: an older one refuses the
        # whole sign-in (invalid_scope). Nothing else it says is asked for.
        announced = value.get('scope')
        lasting = isinstance(announced, str) and LASTING in announced.split()
        return cls(origin, *urls, client_id, cls.scope + ' ' + LASTING if lasting else cls.scope)


def _claims(token):
    """What a token of the identity service says of itself; {} when it cannot be read. Read, never checked: it came from
    the service itself (``Discovery``), and nothing is granted on it."""
    try:
        payload = token.split('.')[1]
        value = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
    except (IndexError, ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def _claim(token, name):
    value = _claims(token).get(name)
    return value if isinstance(value, str) else ''


def _end(token):
    """When ``token`` ends, by the clock of the service; None when it does not say."""
    value = _claims(token).get('exp')
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 1 << 40 else None


@dataclass(frozen=True)
class Session:
    origin: str
    issuer: str
    token_endpoint: str
    client_id: str
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_at: float

    @classmethod
    def from_tokens(cls, discovery, value, previous_refresh='', now=None):
        lifetime = value.get('expires_in')
        if (value.get('token_type', '').lower() != 'bearer' or not isinstance(lifetime, int)
                or isinstance(lifetime, bool) or not 0 < lifetime <= 3600
                or not isinstance(value.get('access_token'), str) or not value['access_token']):
            raise ValueError('The identity provider returned an invalid session')
        refresh = value.get('refresh_token', previous_refresh)
        if not isinstance(refresh, str) or not refresh:
            raise ValueError('A renewable session is required')
        return cls(discovery.origin, discovery.issuer, discovery.token_endpoint, discovery.client_id,
                   value['access_token'], refresh, (time.time() if now is None else now) + lifetime)

    @classmethod
    def load(cls, text, origin):
        try:
            value = json.loads(text)
            session = cls(**value)
            if service_url(session.origin) != service_url(origin):
                raise ValueError('Wrong service address')
            if _origin(session.token_endpoint) != _origin(session.origin) or _origin(session.issuer) != _origin(session.origin):
                raise ValueError('Invalid identity endpoint')
            if session.token_endpoint != session.issuer + '/protocol/openid-connect/token':
                raise ValueError('Invalid token endpoint')
            for url in (session.token_endpoint, session.issuer):
                parsed = urlsplit(url)
                if parsed.username or parsed.password or parsed.query or parsed.fragment:
                    raise ValueError('Invalid identity endpoint')
            if (not isinstance(session.access_token, str) or not session.access_token or not isinstance(session.refresh_token, str)
                    or not session.refresh_token or not isinstance(session.client_id, str) or not 1 <= len(session.client_id) <= 200
                    or not isinstance(session.expires_at, (int, float)) or isinstance(session.expires_at, bool)
                    or not math.isfinite(session.expires_at)):
                raise ValueError('Invalid session')
            return session
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            raise ValueError('Sign in to FilterMate Cloud again') from exc

    def serialize(self):
        return json.dumps(self.__dict__, separators=(',', ':'))

    def expired(self, now=None):
        return self.expires_at <= (time.time() if now is None else now) + 30

    def over(self, now=None):
        """Whether it can no longer be renewed, by its own dates; False when they do not say. The service dates its tokens
        by its own clock: ``expires_at``, the end of the access token by the clock of this computer, tells the two
        apart."""
        access, refresh = _end(self.access_token), _end(self.refresh_token)
        if access is None or refresh is None:
            return False
        return self.expires_at + refresh - access <= (time.time() if now is None else now)

    def same_account(self, other):
        """Whether both are of the same account of the service (``sub``); False when one of them does not say."""
        account = _claim(self.access_token, 'sub')
        return bool(account) and self.issuer == other.issuer and account == _claim(other.access_token, 'sub')

    def apart_from(self, other):
        """Whether the service holds them as two sessions (``sid``), so that one can be closed without the other. Two
        sign-ins of an account in the same browser are one session for it."""
        mine, theirs = _claim(self.access_token, 'sid'), _claim(other.access_token, 'sid')
        return bool(mine) and bool(theirs) and mine != theirs

    def discovery(self):
        return Discovery(self.origin, self.issuer, self.issuer + '/protocol/openid-connect/auth', self.token_endpoint, self.client_id)


class SignInRefused(ValueError):
    """The browser came back for this very sign-in (its ``state``) without what ends it: it is over, not waited for,
    unless another of its pages may still end it (``Login.used`` is then False)."""


class Login:
    def __init__(self, discovery: Discovery, port: int):
        if not 1 <= port <= 65535:
            raise ValueError('Invalid loopback port')
        self.discovery = discovery
        self.redirect_uri = 'http://127.0.0.1:' + str(port)
        self.state = secrets.token_urlsafe(32)
        self.verifier = secrets.token_urlsafe(64)
        self.created_at = time.monotonic()
        self.used = False

    def authorization_url(self, prompt=''):
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
        query = {
            'response_type': 'code', 'client_id': self.discovery.client_id, 'redirect_uri': self.redirect_uri,
            'scope': self.discovery.scope, 'state': self.state, 'code_challenge': challenge, 'code_challenge_method': 'S256'}
        if prompt in ('create', 'login'):
            query['prompt'] = prompt
        return self.discovery.authorization_endpoint + '?' + urlencode(query)

    def opened_again(self):
        """Its page was opened once more in the browser: the wait starts again, for either page."""
        self.created_at = time.monotonic()

    def token_form(self, target: str, host: str):
        """Return the token exchange form, or None for a valid authorization denial.

        Raises:
            SignInRefused: Its own return, with another error or without a usable code: the sign-in is over, but after
                ``temporarily_unavailable``, what the identity service says of a page it let expire.
            ValueError: Not its return (or a second one): the sign-in is still waited for.
        """
        if self.used or time.monotonic() - self.created_at > SIGN_IN_SECONDS:
            raise ValueError('Sign-in attempt expired')
        parsed = urlsplit(target)
        if parsed.scheme or parsed.netloc or parsed.path not in ('', '/') or host != urlsplit(self.redirect_uri).netloc:
            raise ValueError('Invalid callback address')
        query = parse_qs(parsed.query, max_num_fields=12)
        states = query.get('state', [])
        if len(states) != 1 or not states[0].isascii() or not secrets.compare_digest(states[0], self.state):
            raise ValueError('Invalid sign-in state')
        if query.get('error') == ['temporarily_unavailable'] and 'code' not in query:
            raise SignInRefused('This page expired')
        self.used = True
        if query.get('error') == ['access_denied'] and 'code' not in query:
            return None
        if 'error' in query or len(query.get('code', [])) != 1 or not 1 <= len(query['code'][0]) <= 4096:
            raise SignInRefused('Sign-in was not completed')
        return {'grant_type': 'authorization_code', 'client_id': self.discovery.client_id,
                'redirect_uri': self.redirect_uri, 'code': query['code'][0], 'code_verifier': self.verifier}


def trial_units(value):
    """The units of the trial the service says it offers, in a JSON object it sent; 0 when it offers none.

    The contract with FilterMate Cloud (2026-12-20; the service has no trial yet, nothing promises one before it says
    so). The trial is a credit of units given when the account is created, never a period:

    - ``trial_units`` is optional, in the public document ``/.well-known/filtermate-agent`` read when a sign-in
      starts (the units an account gets when it is created) and in the profile ``GET /v1/me`` (the units of the trial
      this account still has; 0 or absent once spent or never given).
    - A JSON number above 0 (an integer or a decimal; not a boolean, not a string) offers the trial: the welcome of
      AGENT says « One analysis and one duo free. », and in the profile the account can be used for the agent
      (``account_usable``) while its subscription is in good standing: none, or ``active`` / ``trialing``, and no
      ``checkout_pending`` (``trial_usable``); the welcome promises it only then. A payment to check (``past_due``,
      ``unpaid``, ``incomplete``…) or a state this plugin does not know comes first: the trial never covers it.
    - Absent, null, 0, negative, a string, a boolean, or a number that is not finite: no trial, nothing promised.
    """
    units = value.get('trial_units') if isinstance(value, dict) else None
    if isinstance(units, bool) or not isinstance(units, (int, float)):
        return 0
    try:
        return units if math.isfinite(units) and units > 0 else 0
    except OverflowError:  # an integer too large for a float: no reading to promise anything on
        return 0


def opens_no_agent(document):
    """Whether an account created now could not use the agent, by the public document read when a sign-in starts: no trial
    (``trial_units``), and ``sales_open`` false. ``sales_open``, optional, is true while any account can take a
    subscription; absent, or not a boolean, nothing is known, and nothing is said."""
    return isinstance(document, dict) and document.get('sales_open') is False and trial_units(document) == 0


def remaining_units(status):
    """The units of the subscription left in the profile ``GET /v1/me`` (``remaining_units``, as the account page
    reads it); None when it says none or nothing readable."""
    units = status.get('remaining_units') if isinstance(status, dict) else None
    if isinstance(units, bool):
        return None
    try:
        units = float(units)
    except (TypeError, ValueError, OverflowError):
        return None
    return units if math.isfinite(units) else None


# The states of a subscription the hosted agent answers for: Stripe's « trialing » (a subscription in its trial
# period) counts as active.
SUBSCRIBED = ('active', 'trialing')
# Those whose payment is to be settled in the billing portal before the agent answers again.
PAYMENT_DUE = ('incomplete', 'past_due', 'unpaid', 'paused')  # paused: time offered ended without a card


def trial_usable(status):
    """Whether units of a trial left (``trial_units``) are enough for the hosted agent to answer for ``status``, a
    profile ``GET /v1/me`` or the public document read when a sign-in starts: no subscription or a sound one
    (``SUBSCRIBED``), and no payment being confirmed. The welcome promises the trial only then."""
    if not isinstance(status, dict):
        return False
    state = status.get('subscription_status')
    return bool(trial_units(status)) and state in (None, 'none') + SUBSCRIBED and not status.get('checkout_pending')


def account_usable(status):
    """Whether the hosted agent answers for the profile ``status`` (``GET /v1/me``): a subscription to a plan
    (``SUBSCRIBED``) with units left, or units of a trial left with no subscription or a sound one
    (``trial_usable``). Not with no subscription and no trial, a payment to check or being confirmed, sales closed or
    the quota reached."""
    if not isinstance(status, dict):
        return False
    units = remaining_units(status)
    if status.get('subscription_status') in SUBSCRIBED and status.get('plan') and units is not None and units > 0:
        return True
    return trial_usable(status)
