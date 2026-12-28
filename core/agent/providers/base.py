# -*- coding: utf-8 -*-
"""What the adapter of the agent is, and what it is made of (SSE, errors, base URL rule)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Protocol, Sequence
from urllib.parse import urlsplit

from ..cloud_usage import MODEL_REASONS, MOST_MICRO_USD
from ..messages import (
    BECAUSE_THINKING, ERROR_AUTH, ERROR_BAD_REQUEST, ERROR_NETWORK, ERROR_QUOTA, ERROR_RATE_LIMIT, ERROR_SERVER,
    INFERENCE_REFUSED, REASON_MODEL, REASON_NOT_FOUND, Message, ProviderError, StreamEvent,
)
from ..tool_catalog import ToolSpec

_LOOPBACK = ("localhost", "127.0.0.1", "::1")
_QUOTA_WORDS = ("credit balance", "insufficient_quota", "quota exceeded", "exceeded your current quota")
_MAX_ERROR_CHARS = 500


@dataclass(frozen=True)
class ProviderConfig:
    """Which model answers, and how to reach it. ``api_key`` never appears in a repr."""

    model: str
    base_url: str = ""
    api_key: str = field(default="", repr=False)
    max_tokens: int = 16000
    effort: Optional[str] = None  # None uses the profile's default; '' explicitly uses the provider default.
    # Extra headers a server asks for besides the key (a proxy's own token, for instance).
    extra_headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    haiku_optimized: bool = False
    # FilterMate Cloud is left to choose the model; ``model`` is still a real name, which answers when it does not.
    model_by_service: bool = False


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


def without_credentials(url: str) -> str:
    """``url`` as shown to the user (a tooltip, a message): a ``user:password@`` typed in the address is left out."""
    return _CREDENTIALS.sub(lambda match: (match.group(1) or "") + "//" if "//" in match.group(0) else "", url,
                            count=1)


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
    except (ValueError, RecursionError):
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


def _error_word(body: bytes, name: str) -> str:
    """The word ``name`` of a refusal, its ``code`` above all (``{"error": {"code": "quota_exhausted"}}``), "" when the
    body gives none."""
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        return ""
    error = data.get("error") if isinstance(data, dict) else None
    word = error.get(name) if isinstance(error, dict) else None
    return word[:_MAX_ERROR_CHARS] if isinstance(word, str) else ""


def _error_amount(body: bytes, name: str) -> Optional[int]:
    """The amount ``name`` of a refusal, in micro-USD; None without one, or for what is no amount."""
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        return None
    error = data.get("error") if isinstance(data, dict) else None
    value = error.get(name) if isinstance(error, dict) else None
    return value if type(value) is int and 0 <= value <= MOST_MICRO_USD else None


# What a service says of a model that is not there, and nothing else: ``The model `x` does not exist``, ``models/x is not
# found``. Not another trouble with a model (``invalid API key for this model``).
_MISSING_MODEL = re.compile(r"\bmodels?\b[^.\n]{0,80}?\b(not found|does not exist|not available)\b"
                            r"|\bno such model\b|\bunknown model\b", re.IGNORECASE)
_MODEL_FIELD = re.compile(r"^\s*model\s*:\s*\S", re.IGNORECASE)


def names_missing_model(message: str) -> bool:
    """Whether the message of a "not found" says that it is the model that is not there. Anthropic names it alone
    (``model: claude-x``)."""
    return bool(_MISSING_MODEL.search(message) or _MODEL_FIELD.match(message))


_MODEL_NAME = re.compile(r"[A-Za-z0-9._-]{1,80}")


def header(headers: Optional[Mapping[str, str]], name: str) -> str:
    """The value of the header ``name`` (in lower case) of an answer, "" without it: their case is the server's."""
    for key, value in (headers or {}).items():
        if key.lower() == name:
            return str(value).strip()
    return ""


def served_model(headers: Optional[Mapping[str, str]]) -> str:
    """The model FilterMate Cloud says it chose (``X-FilterMate-Model``), "" without one or for what is no name."""
    name = header(headers, "x-filtermate-model")
    return name if _MODEL_NAME.fullmatch(name) else ""


def served_why(headers: Optional[Mapping[str, str]]) -> str:
    """Why FilterMate Cloud chose the model it names (``X-FilterMate-Model-Why``), "" without a model or for a reason that
    is none of ``MODEL_REASONS``."""
    why = header(headers, "x-filtermate-model-why")
    return why if why in MODEL_REASONS and served_model(headers) else ""


def error_from_response(status: int, body: bytes = b"", headers: Optional[Mapping[str, str]] = None) -> ProviderError:
    """Classify an HTTP failure, so the panel can offer the right way out (the account, wait, the settings)."""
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
    if status == 404:
        reason = REASON_MODEL if names_missing_model(message) else REASON_NOT_FOUND
    code, because = _error_word(body, "code"), _error_word(body, "because")
    return ProviderError(kind, message, status=status, retry_after=retry_after, reason=reason,
                         code=code, model=served_model(headers), model_why=served_why(headers),
                         left_micro_usd=_error_amount(body, "left_micro_usd"),
                         needed_micro_usd=_error_amount(body, "needed_micro_usd"),
                         because=because if code == INFERENCE_REFUSED and because == BECAUSE_THINKING else "")
