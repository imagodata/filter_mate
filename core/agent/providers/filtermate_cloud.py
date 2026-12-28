# -*- coding: utf-8 -*-
"""The paid FilterMate service: native personal token, never the owner's Claude key.

Its requests go to ``AGENT_ROUTE``: the instructions, the descriptions of the tools and the instructions of the skills
are named there, and the service puts its own texts in their place (core/agent/served.py, decided on 21/12/2026).
"""
from dataclasses import replace
import hashlib
import uuid

from .anthropic_messages import AnthropicProvider
from .base import HttpRequest, header, served_model, served_why
from .. import served
from ..cloud_session import DEFAULT_URL as CLOUD_URL
from ..cloud_usage import AUTOMATIC_MODEL
from ..messages import (
    ERROR_AUTH, ERROR_BAD_REQUEST, ERROR_NETWORK, REASON_IDENTITY, REASON_SESSION, ProviderError, RequestNotSent,
    Served, TurnComplete,
)

# Where the Messages API of the Anthropic format would be (``AnthropicProvider``), and where the service composes.
MESSAGES_ROUTE = "/v1/messages"
AGENT_ROUTE = "/v1/agent/messages"
# The request of the user a call belongs to, and its kind (core/agent/request_kind.py): for the usage of the account.
REQUEST_HEADER = "X-Agent-Request"
KIND_HEADER = "X-Agent-Request-Kind"
# The conversation with the model a call belongs to, so that the service keeps to one level of effort along it: another
# level writes its whole cache again.
CONVERSATION_HEADER = "X-Agent-Conversation"
# « Automatic »: the service chooses the model. It names the one it chose in X-FilterMate-Model.
MODEL_HEADER = "X-Agent-Model"
# ... and the user asked for more power for this request: all its calls say it.
POWER_HEADER = "X-Agent-Power"
MORE_POWER = "more"
# The service reads no larger request (``max_body_bytes`` of the service, and of the web server before it).
MAX_REQUEST_BYTES = 2_000_000
# The largest image of the map it is sent, in characters of base64: three of them leave room for the text of a request.
MAX_IMAGE_CHARS = 500_000
REQUEST_TOO_LARGE = "request_body_too_large"


class FilterMateCloudProvider:
    # A second load_skill of a skill gets its instructions again, not "already loaded" (AgentSession.add_tool_results):
    # the service expands a text only for a call it knows, and sends each text once a request.
    repeats_skills = True

    def __init__(self, config):
        self._namespace = uuid.uuid4()
        # A provider is made with each conversation (a new one, one taken up again, the engine started again). Drawn at
        # random: never made from what is said, the account or the project.
        self._conversation = str(uuid.uuid4())
        self._access_token_source = None
        self._answering = False  # the answer of the try under way has started to arrive
        self._try = None  # the last try: one before it may still wait for its session, and end after
        self._sent_token = ''  # nosec B105 - its access token, empty until a try
        self._refused_token = ''  # nosec B105 - the one the service refused, to renew before the next try (``renew_session``)
        self._renewed = False  # done once for the request of the user under way
        self._belongs = {}  # the headers that say the request of the user (``belongs_to``)
        self._chooses = config.model_by_service
        self._more_power = False  # asked by the user for the request under way (``begin_request``)
        # Never the address AnthropicProvider goes to without one: the session of the account is for the service alone.
        self._provider = AnthropicProvider(replace(config, base_url=config.base_url or CLOUD_URL, api_key='',
                                                   extra_headers={'Authorization': 'Bearer ' + config.api_key}))

    def set_access_token_source(self, source):
        self._access_token_source = source

    def begin_request(self, more_power=False):
        # A deliberate new user request is distinct from an automatic transport retry.
        self._namespace = uuid.uuid4()
        self._refused_token, self._renewed = '', False
        self._more_power = more_power

    def belongs_to(self, request_id, kind):
        """The request of the user the next calls are part of, and its kind so far. Never a word of it."""
        self._belongs = {REQUEST_HEADER: request_id, KIND_HEADER: kind}

    def build_request(self, system, messages, tools):
        request = self._provider.build_request(*served.tokenized(system, messages, tools))
        if len(request.body) > MAX_REQUEST_BYTES:
            # Said as the service would, before anything leaves: the session takes images out (``AgentSession._build``).
            raise RequestNotSent(ProviderError(ERROR_BAD_REQUEST, REQUEST_TOO_LARGE, status=413, code=REQUEST_TOO_LARGE))
        # A transport retry of the same serialized request must not run a second paid generation.
        request_id = str(uuid.uuid5(self._namespace, hashlib.sha256(request.body).hexdigest()))
        headers = dict(request.headers, **{'X-Request-ID': request_id, CONVERSATION_HEADER: self._conversation},
                       **self._belongs)
        if self._chooses:
            headers[MODEL_HEADER] = AUTOMATIC_MODEL
            if self._more_power:  # the model the user chose by name answers, whatever is asked beside it
                headers[POWER_HEADER] = MORE_POWER
        if self._access_token_source is not None:
            headers['Authorization'] = 'Bearer ' + self._access_token()
        url = request.url
        if url.endswith(MESSAGES_ROUTE):
            url = url[:-len(MESSAGES_ROUTE)] + AGENT_ROUTE
        return HttpRequest(url, headers, request.body)

    def _access_token(self):
        refused, self._refused_token = self._refused_token, ''
        self._try = this = object()
        try:
            token = self._access_token_source(refused) if refused else self._access_token_source()
            if self._try is this:
                self._sent_token = token
            return token
        except ValueError as exc:
            # What the account says is for its user: without this the chat only knows that "the request could not
            # be sent". ``sign_in_again``: the session is over (expired, changed, unreadable). Anything else may
            # pass by itself (the identity service silent or failing).
            again = bool(getattr(exc, 'sign_in_again', False))
            raise RequestNotSent(ProviderError(ERROR_AUTH if again else ERROR_NETWORK, str(exc),
                                               reason=REASON_SESSION if again else REASON_IDENTITY)) from exc

    def retry_request(self, error):
        """Whether the try that failed with ``error`` may be asked again by itself, under the same identifier.

        The service refuses an identifier it has already run (409 request_already_submitted), and it settles a request
        that reached the model even when the model failed (an upstream failure, an error inside the stream): a new try
        would be refused, or, under a new identifier, charged a second time. A request it refused before any model was
        called did not run, and its identifier may be sent again (a service of before kept it for the refusals that
        came after its admission). So only what passes by itself is asked again: no answer at all (if the request did
        arrive, the same identifier keeps it from running twice), a 429, and a 503 that says when to come back (the
        identity service down). A 503 without Retry-After (the budget of the month, the paused trials, a model not set
        up) does not pass within seconds. Anything else goes back to the user, who decides to send it again: that is a
        new request, with a new identifier.
        """
        if self._answering:
            return False
        status = getattr(error, 'status', None)
        return status is None or status == 429 or (status == 503 and getattr(error, 'retry_after', None) is not None)

    def renew_session(self, error):
        """Whether the try the service refused with ``error`` is asked again at once, its session renewed first.

        Only a 401, which the service answers at its door, before it takes the identifier: the same one is sent again.
        Once for a request of the user, whatever its number of turns: refused again with the session renewed, it is the
        account the service no longer knows, and only signing in again helps.
        """
        if getattr(error, 'status', None) != 401 or self._renewed or not self._sent_token:
            return False
        self._renewed, self._refused_token = True, self._sent_token
        return True

    def new_parser(self):
        parent = self
        parser = self._provider.new_parser()
        self._answering = False
        effort, tokens = self._provider.asked

        class Parser:
            def served(self, headers):
                """What the service says it asked of the model; nothing from one that says nothing."""
                level, longest = header(headers, 'x-filtermate-effort'), header(headers, 'x-filtermate-max-tokens')
                model = served_model(headers)
                longest = int(longest) if longest.isascii() and longest.isdigit() and len(longest) < 10 else None
                # Left to choose, a service that names no model has that said too: the name shown before goes.
                if not level and not model and longest is None and not parent._chooses:
                    return []
                return [Served(model, level, longest, effort, tokens, served_why(headers))]

            def feed(self, chunk):
                if chunk:
                    parent._answering = True
                events = parser.feed(chunk)
                if any(isinstance(event, TurnComplete) for event in events):
                    parent._namespace = uuid.uuid4()
                return events

            def close(self):
                return parser.close()
        return Parser()
