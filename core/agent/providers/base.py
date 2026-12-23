# -*- coding: utf-8 -*-
"""What a provider adapter is, and what all of them share (SSE, errors, base URL rule)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Protocol, Sequence
from urllib.parse import urlsplit

from ..messages import (
    ERROR_AUTH, ERROR_BAD_REQUEST, ERROR_NETWORK, ERROR_QUOTA, ERROR_RATE_LIMIT, ERROR_SERVER, REASON_MODEL,
    REASON_NOT_FOUND, REASON_TOOL_SUPPORT, Message, ProviderError, StreamEvent,
)
from ..tool_catalog import ToolSpec

_LOOPBACK = ("localhost", "127.0.0.1", "::1")
_QUOTA_WORDS = ("credit balance", "insufficient_quota", "quota exceeded", "exceeded your current quota")
_MAX_ERROR_CHARS = 500


@dataclass(frozen=True)
class ProviderConfig:
    """Which model answers, and how to reach it. ``api_key`` never appears in a repr."""

    kind: str
    model: str
    base_url: str = ""
    api_key: str = field(default="", repr=False)
    max_tokens: int = 16000
    effort: Optional[str] = None  # None uses the profile's default; '' explicitly uses the provider default.
    # Extra headers a server asks for besides the key (a proxy's own token, for instance).
    extra_headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    haiku_optimized: bool = False


@dataclass(frozen=True)
class HttpRequest:
    """A POST to send; the headers hold the key, so they stay out of a repr."""

    url: str
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    body: bytes = field(default=b"", repr=False)


class StreamParser(Protocol):
    """Turns the bytes of one response into events."""

    def feed(self, data: bytes) -> List[StreamEvent]:
        """Events completed by ``data``."""

    def close(self) -> List[StreamEvent]:
        """The response is over: a failure when the turn never finished."""


class Provider(Protocol):
    """Translates the conversation for one API."""

    def build_request(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> HttpRequest:
        """The request for the next model turn."""

    def new_parser(self) -> StreamParser:
        """A parser for one streamed response."""


def check_base_url(url: str, secret: Any) -> None:
    """Refuse a URL that is not http(s), or that would send ``secret`` (key, token) in clear over a network.

    Raises:
        ValueError: With the reason.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"not an http(s) URL: {without_credentials(url)!r}")
    if parts.scheme == "http" and secret and parts.hostname not in _LOOPBACK:
        raise ValueError("an API key is only sent over https, or to this machine")


# A URL up to its last "@" before the query: a user:password typed in the address, which may hold "/" (a generated
# password), with or without "http://". A pattern, not urlsplit, which refuses an address it cannot parse (an IPv6
# left open) and would then have shown it whole. A path holding "@" loses what comes before it: shown, not used.
_CREDENTIALS = re.compile(r"^(?:([A-Za-z][A-Za-z0-9+.-]*:)?//)?[^?#]*@")


def native_base(url: str) -> str:
    """The address of a server, without the ``/v1`` of its OpenAI-compatible endpoint that settings may hold (an Ollama
    server is one server through either API). Here, not in ollama_chat.py: the settings read it in every copy."""
    base = url.rstrip("/")
    return base[:-3] if base.endswith("/v1") else base


def without_credentials(url: str) -> str:
    """``url`` as shown to the user (a tooltip, a message): a ``user:password@`` typed in the address is left out."""
    return _CREDENTIALS.sub(lambda match: (match.group(1) or "") + "//" if "//" in match.group(0) else "", url,
                            count=1)


MIN_SCRUBBED_KEY = 8  # a shorter key is no secret worth garbling a message for ("e" would eat every letter e)


def without_key(text: str, key: str) -> str:
    """``text`` with the API key ``key`` replaced by an ellipsis, when the key is long enough to be one."""
    return text.replace(key, "…") if len(key) >= MIN_SCRUBBED_KEY else text


def encode_json(body: Dict[str, Any]) -> bytes:
    """Compact and in insertion order: the same conversation gives the same bytes."""
    # "replace": a model can stream a lone surrogate, which must not make every later request fail.
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")


class SseDecoder:
    """Server-sent events from chunks of bytes, which may cut a line or a character anywhere."""

    def __init__(self) -> None:
        self._buffer = bytearray()
        self._event = ""
        self._data: List[str] = []

    def feed(self, chunk: bytes) -> List[tuple]:
        """Complete ``(event name, data)`` pairs."""
        self._buffer.extend(chunk)
        events: List[tuple] = []
        while True:
            end = self._buffer.find(b"\n")
            if end < 0:
                return events
            line = bytes(self._buffer[:end]).rstrip(b"\r").decode("utf-8", "replace")
            del self._buffer[:end + 1]
            if not line:
                if any(self._data):
                    events.append((self._event, "\n".join(self._data)))
                self._event, self._data = "", []
            elif line.startswith("event:"):
                self._event = line[6:].strip()
            elif line.startswith("data:"):
                self._data.append(line[5:].lstrip(" "))

    def flush(self) -> List[tuple]:
        """What is left at the end of the response (a server may omit the last blank line)."""
        events = self.feed(b"\n\n") if self._buffer or self._data else []
        return events


def parse_tool_arguments(text: str):
    """``(arguments, error)`` from the JSON a model streamed; an object, or the reason it is not one."""
    if not text.strip():
        return {}, None
    try:
        value = json.loads(text)
    except (ValueError, RecursionError) as exc:
        return {}, str(exc)
    if not isinstance(value, dict):
        return {}, "expected a JSON object"
    return value, None


def _error_text(body: bytes) -> str:
    text = body.decode("utf-8", "replace")
    try:
        data = json.loads(text)
    except ValueError:
        return text[:_MAX_ERROR_CHARS]
    if isinstance(data, dict):
        for candidate in (data.get("error"), data.get("detail"), data.get("message")):
            if isinstance(candidate, dict):
                candidate = candidate.get("message") or candidate.get("type")
            if isinstance(candidate, str) and candidate:
                return candidate[:_MAX_ERROR_CHARS]
        # A service that gives a code and no sentence ({"error": {"code": "..."}}): the code, not the JSON.
        code = data["error"].get("code") if isinstance(data.get("error"), dict) else None
        if isinstance(code, str) and code:
            return code[:_MAX_ERROR_CHARS]
    return text[:_MAX_ERROR_CHARS]


def _error_code(body: bytes) -> str:
    """The code of a refusal (``{"error": {"code": "quota_exhausted"}}``), "" when the body gives none."""
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        return ""
    error = data.get("error") if isinstance(data, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return code[:_MAX_ERROR_CHARS] if isinstance(code, str) else ""


# What a server says of a model that is not there, and nothing else: Ollama ``model "x" not found, try pulling it
# first``, OpenAI ``The model `x` does not exist``, a gateway ``models/x is not found``. Not an error met while loading
# a model that is there (``unknown model architecture``, ``model: unexpected EOF``, ``invalid API key for this model``).
_MISSING_MODEL = re.compile(r"\bmodels?\b[^.\n]{0,80}?\b(not found|does not exist|is not installed|not available)\b"
                            r"|\bno such model\b|\bunknown model\b(?!\s+(architecture|type|format))|try pulling it",
                            re.IGNORECASE)
_MODEL_FIELD = re.compile(r"^\s*model\s*:\s*\S", re.IGNORECASE)


def names_missing_model(message: str, answered_404: bool = False) -> bool:
    """Whether a message of a server says that the model asked for is not there. ``answered_404``: the server
    answered "not found", where Anthropic names the model alone (``model: claude-x``)."""
    message = message or ""
    return bool(_MISSING_MODEL.search(message) or (answered_404 and _MODEL_FIELD.match(message)))


def refuses_tool_calls(message: str) -> bool:
    lowered = message.lower()
    return ("tools param requires --jinja flag" in lowered
            or bool(re.search(r"\bmodel\b[^.\n]{0,80}\bdoes not support (?:tool calls|tool calling|tools)\b", lowered)))


def error_from_response(status: int, body: bytes = b"", headers: Optional[Mapping[str, str]] = None) -> ProviderError:
    """Classify an HTTP failure, so the panel can offer the right way out (own key, wait, settings)."""
    message = _error_text(body) or f"HTTP {status}"
    lowered = message.lower()
    retry_after = None
    for name, value in (headers or {}).items():
        if name.lower() == "retry-after":
            try:
                retry_after = float(value)
            except (TypeError, ValueError):
                retry_after = None
    if status == 402 or any(word in lowered for word in _QUOTA_WORDS):
        kind = ERROR_QUOTA
    elif status in (401, 403):
        kind = ERROR_AUTH
    elif status == 429:
        kind = ERROR_RATE_LIMIT
    elif status >= 500:
        kind = ERROR_SERVER
    elif status >= 400:
        kind = ERROR_BAD_REQUEST
    else:
        kind = ERROR_NETWORK
    reason = ""
    if kind in (ERROR_BAD_REQUEST, ERROR_SERVER) and refuses_tool_calls(message):
        reason = REASON_TOOL_SUPPORT
    elif status == 404:
        reason = REASON_MODEL if names_missing_model(message, answered_404=True) else REASON_NOT_FOUND
    return ProviderError(kind, message, status=status, retry_after=retry_after, reason=reason, code=_error_code(body))
