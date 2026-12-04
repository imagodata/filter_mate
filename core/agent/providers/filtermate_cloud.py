# -*- coding: utf-8 -*-
"""The paid FilterMate service: native personal token, never the owner's Claude key."""
from dataclasses import replace
import hashlib
import uuid

from .anthropic_messages import AnthropicProvider
from .base import HttpRequest
from ..messages import TurnComplete


class FilterMateCloudProvider:
    def __init__(self, config):
        self._namespace = uuid.uuid4()
        self._access_token_source = None
        self._provider = AnthropicProvider(replace(config, api_key='', extra_headers={'Authorization': 'Bearer ' + config.api_key}))

    def set_access_token_source(self, source):
        self._access_token_source = source

    def begin_request(self):
        # A deliberate new user request is distinct from an automatic transport retry.
        self._namespace = uuid.uuid4()

    def build_request(self, system, messages, tools):
        request = self._provider.build_request(system, messages, tools)
        # A transport retry of the same serialized request must not run a second paid generation.
        request_id = str(uuid.uuid5(self._namespace, hashlib.sha256(request.body).hexdigest()))
        headers = dict(request.headers, **{'X-Request-ID': request_id})
        if self._access_token_source is not None:
            headers['Authorization'] = 'Bearer ' + self._access_token_source()
        return HttpRequest(request.url, headers, request.body)

    def new_parser(self):
        parent = self
        parser = self._provider.new_parser()

        class Parser:
            def feed(self, chunk):
                events = parser.feed(chunk)
                if any(isinstance(event, TurnComplete) for event in events):
                    parent._namespace = uuid.uuid4()
                return events

            def close(self):
                return parser.close()
        return Parser()
