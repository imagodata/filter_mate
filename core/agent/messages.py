# -*- coding: utf-8 -*-
"""The conversation model and the stream events of the agent, apart from the format they travel in."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple, Union

ROLE_USER = "user"
ROLE_ASSISTANT = "assistant"

STOP_END = "end"
STOP_TOOL_USE = "tool_use"
STOP_MAX_TOKENS = "max_tokens"
STOP_REFUSAL = "refusal"
STOP_OTHER = "other"

ERROR_AUTH = "auth"
ERROR_QUOTA = "quota"
ERROR_RATE_LIMIT = "rate_limit"
ERROR_BAD_REQUEST = "bad_request"
ERROR_SERVER = "server"
ERROR_NETWORK = "network"
ERROR_STREAM = "stream"

# Why a failure happened, when ``kind`` is too wide for the panel to word it (ProviderError.reason): what to do is not
# the same for a server not started, an address that does not exist and a model that is slow.
REASON_TIMEOUT = "timeout"  # nothing came back in time (``waited`` seconds)
REASON_REFUSED = "refused"  # nothing listens at the address (a service not started)
REASON_HOST = "host"  # the name of the host is not known
REASON_TLS = "tls"  # the secure connection could not be made
REASON_MODEL = "model"  # the server does not know the model
REASON_NOT_FOUND = "not_found"  # 404 from the address, the model not named
REASON_REDIRECT = "redirect"
REASON_CUT = "cut"  # the answer stopped before its end
REASON_UNREADABLE = "unreadable"  # an answer no parser expected
REASON_SESSION = "session"  # the personal session of the service must be opened again (``message`` says why)
REASON_IDENTITY = "identity"  # the session could not be renewed for now (``message`` says why)

# The provider of the model refused a request for what it holds (ProviderError.code), and why, when FilterMate Cloud says
# it (ProviderError.because): a reasoning block sent back no longer fits the conversation (``AgentSession.rethinking``).
INFERENCE_REFUSED = "inference_refused"
BECAUSE_THINKING = "thinking"


@dataclass(frozen=True)
class TextPart:
    """Text written by the user or the model."""

    text: str


@dataclass(frozen=True)
class ToolCallPart:
    """A tool the model asks to run. ``parse_error`` is set when its arguments were not valid JSON.

    ``written``: the arguments with the names of the layers, when ``arguments`` has their ids (``ToolExecutor.pinned``): what
    a recipe keeps, to find the layer of that name another day. Never empty when it is there."""

    call_id: str
    name: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    parse_error: Optional[str] = None
    written: Optional[Dict[str, Any]] = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ToolResultPart:
    """What a tool answered, in a user message."""

    call_id: str
    content: str
    is_error: bool = False
    # ``(mime type, base64 data)`` of images that go with the answer (view_map), with the request it was taken in only.
    images: Tuple[Tuple[str, str], ...] = ()


@dataclass(frozen=True)
class OpaquePart:
    """A block only the format named by ``provider`` understands (reasoning...), sent back unchanged in that format."""

    provider: str
    data: Dict[str, Any] = field(default_factory=dict, repr=False)


Part = Union[TextPart, ToolCallPart, ToolResultPart, OpaquePart]


@dataclass(frozen=True)
class Message:
    """One turn of the conversation."""

    role: str
    parts: Tuple[Part, ...] = ()

    @property
    def text(self) -> str:
        return "".join(part.text for part in self.parts if isinstance(part, TextPart))

    @property
    def tool_calls(self) -> Tuple[ToolCallPart, ...]:
        return tuple(part for part in self.parts if isinstance(part, ToolCallPart))


@dataclass(frozen=True)
class Usage:
    """Tokens of a model turn, or of a whole conversation once added up."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens,
                     self.cache_read_tokens + other.cache_read_tokens,
                     self.cache_write_tokens + other.cache_write_tokens)


def request_usage(before: Optional["Usage"], after: "Usage") -> Optional[Tuple[int, int, int]]:
    """Tokens one request added to a conversation: read (the cache included), read from the cache, written.

    None when the service counted nothing, so nothing is shown rather than zeros. ``input_tokens`` leaves the cache out.
    """
    before = before or Usage()
    cached = after.cache_read_tokens - before.cache_read_tokens
    read = (after.input_tokens - before.input_tokens) + cached + (after.cache_write_tokens - before.cache_write_tokens)
    written = after.output_tokens - before.output_tokens
    if read <= 0 and written <= 0:
        return None
    return max(read, 0), max(cached, 0), max(written, 0)


@dataclass(frozen=True)
class ProviderError:
    """A failure a user can act on: ``kind`` is one of the ``ERROR_*`` constants."""

    kind: str
    message: str
    status: Optional[int] = None
    retry_after: Optional[float] = None
    # A failure of the network that may pass by itself (a connection reset, a timeout): the chat tries again.
    transient: bool = False
    # One of the ``REASON_*`` above, "" when the kind says enough; ``waited``: seconds a request waited in vain.
    reason: str = ""
    waited: Optional[float] = None
    # The code a service gave with its refusal (``{"error": {"code": ...}}``), "" when it gave none: what the panel
    # recognizes even when a sentence came with it.
    code: str = ""
    # The model a refusal of FilterMate Cloud names (``X-FilterMate-Model``), when the service chose it; "" otherwise.
    model: str = ""
    # What FilterMate Cloud says of units that do not cover a request: what is left of the period, and the smallest
    # reservation that would have passed, in micro-USD; None when it does not say.
    left_micro_usd: Optional[int] = None
    needed_micro_usd: Optional[int] = None
    # Why the service chose ``model`` (cloud_usage.MODEL_REASONS), and why the provider of the model refused
    # (``BECAUSE_THINKING``); "" when it does not say.
    model_why: str = ""
    because: str = ""

    @property
    def short_of_units(self) -> bool:
        """Units are left and do not cover this request: a lighter one may pass (``AgentSession.shorten``)."""
        return (self.code in ("quota_exhausted", "trial_exhausted") and self.left_micro_usd is not None
                and self.needed_micro_usd is not None and 0 < self.left_micro_usd < self.needed_micro_usd)

    @property
    def about_content(self) -> bool:
        """The service refuses the request for what it holds: every later one, which holds it too, would be refused as
        well. Not one it has already (409), nor a version it no longer serves (410), nor one too large (413): that
        one is made shorter (``AgentSession.shorten``)."""
        return self.kind == ERROR_BAD_REQUEST and self.status not in (409, 410, 413)


class RequestNotSent(Exception):
    """A request that cannot leave, for a reason its user can act on: ``error`` is what the panel shows."""

    def __init__(self, error: "ProviderError"):
        super().__init__(error.message)
        self.error = error


@dataclass(frozen=True)
class TextDelta:
    """More text of the answer being written."""

    text: str


@dataclass(frozen=True)
class TurnComplete:
    """The model finished a turn."""

    message: Message
    stop_reason: str
    usage: Usage = Usage()


@dataclass(frozen=True)
class StreamFailure:
    """The turn failed; nothing of it may be kept."""

    error: ProviderError


@dataclass(frozen=True)
class Served:
    """What the service says it asked of the model for the answer that begins (the headers of FilterMate Cloud)."""

    model: str = ""  # named only when the service chose it
    effort: str = ""
    max_tokens: Optional[int] = None
    asked_effort: str = ""  # what the request asked, "" when it named no level
    asked_tokens: int = 0
    why: str = ""  # why it chose ``model`` (cloud_usage.MODEL_REASONS), "" when it does not say


StreamEvent = Union[TextDelta, TurnComplete, StreamFailure, Served]
