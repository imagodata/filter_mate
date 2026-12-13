# -*- coding: utf-8 -*-
"""Ollama's own ``/api/chat`` format: the one that lets the request say how much context the model needs.

Ollama loads a model with 4096 tokens of context unless told otherwise, and its OpenAI-compatible endpoint ignores
any attempt to say more (measured with Ollama 0.30.10, 2026-11-11). A request of the agent carries about 18,000 tokens
of system prompt and tool definitions before the conversation: through ``/v1`` the model never saw the tools nor the
request, and answered nothing useful. Here ``options.num_ctx`` grows with the request, in three steps only: each
new size makes Ollama load the model again, which takes seconds.

The response is newline-delimited JSON, one object per line, the last one with ``done``. Tool turns send the
accumulated ``message.thinking`` back to Ollama during this request, alongside the tool results. The chat
displays ``message.content``. If a model stops after thinking without producing either a call or an answer,
the session can ask once more with reduced reasoning after checking what has already run.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from ..messages import (
    ERROR_STREAM, REASON_CUT, REASON_EMPTY, REASON_MODEL, REASON_TOOL_SUPPORT, REASON_UNREADABLE, ROLE_ASSISTANT,
    ROLE_USER, STOP_END, STOP_MAX_TOKENS, STOP_OTHER, STOP_THINKING_ONLY, STOP_TOOL_USE, Message, OpaquePart,
    ProviderError, StreamEvent, StreamFailure, TextDelta, TextPart, ToolCallPart, ToolResultPart, TurnComplete, Usage,
)
from ..tool_catalog import ToolSpec
from ..tool_schema import for_model
from .base import HttpRequest, ProviderConfig, check_base_url, encode_json, names_missing_model, refuses_tool_calls

# Context sizes asked of Ollama, the smallest that holds the request and an answer: 16k for the filtering tools of a
# local model (core/agent/tool_catalog.FILTERING_TOOLS) and a short conversation, 32k with every tool, then 64k;
# beyond, the compaction of the history keeps it short. The KV cache of an 8-billion model takes about 4.5 GB at 32k.
CONTEXT_STEPS = (16_384, 32_768, 65_536)
CHARS_PER_TOKEN = 3.5  # measured 4.15 to 4.8 with qwen3.5 and qwen3 (2026-11-11): a margin of 15 %
ANSWER_ROOM = 4_096  # tokens left for the answer of the model
_STOP_REASONS = {"stop": STOP_END, "length": STOP_MAX_TOKENS}
# What only checks an argument: the plugin checks every call against the whole schema of the catalog
# (core/agent/tool_executor.py), so a local model is not sent these. 2026-11-15: 6,600 characters of 100,000 with
# every tool, the room the next tools needed under the 32k step.
_MAX_LINE = 4_000_000  # a line longer than this is not a chunk of a chat answer


def context_for(body_chars: int) -> int:
    """The ``num_ctx`` a request of ``body_chars`` characters asks for."""
    needed = int(body_chars / CHARS_PER_TOKEN) + ANSWER_ROOM
    for size in CONTEXT_STEPS:
        if needed <= size:
            return size
    return CONTEXT_STEPS[-1]


wire_schema = for_model  # the name tests and docs used before lot 2 of the token diet


def native_base(url: str) -> str:
    """The address of the server, without the ``/v1`` of its OpenAI-compatible endpoint that settings may hold."""
    base = url.rstrip("/")
    return base[:-3] if base.endswith("/v1") else base


def _wire_messages(system: str, messages: Sequence[Message]) -> List[Dict[str, Any]]:
    wire: List[Dict[str, Any]] = [{"role": "system", "content": system}]
    names: Dict[str, str] = {}  # call id -> tool name: a tool message names its tool, it has no id here
    for message in messages:
        if message.role == ROLE_USER:
            images = []
            for part in message.parts:
                if isinstance(part, ToolResultPart):
                    wire.append({"role": "tool", "tool_name": names.get(part.call_id, ""), "content": part.content})
                    images.extend(data for _mime, data in part.images)
            text = message.text
            if images:  # a tool message holds text only: its images follow, in a message of the user
                wire.append({"role": "user", "content": "Images answered by the tool calls above.", "images": images})
            if text:
                last = wire[-1]
                if last["role"] == "user" and isinstance(last["content"], str) and "images" not in last:
                    # Two messages of the user in a row (a request after one that broke off, after the turn
                    # limit) go as one: some chat templates refuse roles that do not alternate.
                    last["content"] += "\n\n" + text
                else:
                    wire.append({"role": "user", "content": text})
            continue
        entry: Dict[str, Any] = {"role": "assistant", "content": message.text}
        calls = []
        for call in message.tool_calls:
            names[call.call_id] = call.name
            calls.append({"function": {"name": call.name, "arguments": call.arguments}})
        if calls:
            entry["tool_calls"] = calls
            for part in message.parts:
                if isinstance(part, OpaquePart) and part.transient and part.provider == "ollama":
                    entry["thinking"] = part.data["thinking"]
        wire.append(entry)
    return wire


class OllamaChatProvider:
    """Requests and streamed responses of a local Ollama server."""

    def __init__(self, config: ProviderConfig) -> None:
        if not config.base_url:
            raise ValueError("Ollama needs the address of its server")
        self._config = config
        self._base_url = native_base(config.base_url)
        check_base_url(self._base_url, config.api_key or config.extra_headers)
        # The context a request never goes under: a provider serves one conversation, and a smaller num_ctx after a
        # compaction would make Ollama load the model again, its cache lost, then again when the history grows back
        # (lot 4 of the token diet). Raised by what the text of a request needs, images left out (the session drops
        # an image after the request that carries it), and never past the step the compaction keeps a conversation
        # in: a request that needs more still gets it, the next ones come back down (review of lot 4).
        self._floor = 0
        self._continuation_effort: Optional[Union[bool, str]] = None

    def begin_request(self) -> None:
        self._continuation_effort = None

    def continue_after_thinking(self) -> bool:
        """Use a lower effort for the rest of the current request, once."""
        if self._continuation_effort is not None:
            return False
        from .effort import valid_effort
        low = valid_effort("ollama", self._config.model, "low")
        if low and self._config.effort == low:
            return False
        self._continuation_effort = low or False
        return True

    def build_request(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> HttpRequest:
        config = self._config
        body: Dict[str, Any] = {
            "model": config.model,
            "stream": True,
            "messages": _wire_messages(system, messages),
        }
        from .effort import valid_effort
        effort = valid_effort('ollama', config.model, config.effort)
        if self._continuation_effort is not None:
            body['think'] = self._continuation_effort
        elif effort:
            body['think'] = effort
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": tool.name, "description": tool.description, "parameters": wire_schema(tool.input_schema)}}
                for tool in tools]
        size = len(encode_json(body))
        images = sum(len(image) for message in body["messages"] for image in message.get("images", ()))
        self._floor = max(self._floor, min(context_for(size - images), CONTEXT_STEPS[1]))
        body["options"] = {"num_ctx": max(context_for(size), self._floor)}
        headers = {"content-type": "application/json", "accept": "application/x-ndjson"}
        if config.api_key:  # a server behind a proxy that asks for one
            headers["authorization"] = f"Bearer {config.api_key}"
        headers.update(config.extra_headers)
        return HttpRequest(f"{self._base_url}/api/chat", headers, encode_json(body))

    def new_parser(self) -> "OllamaStreamParser":
        return OllamaStreamParser()


class OllamaStreamParser:
    """Rebuilds the assistant turn from the lines of JSON Ollama streams."""

    def __init__(self) -> None:
        self._buffer = b""
        self._text: List[str] = []
        self._calls: List[ToolCallPart] = []
        self._done_reason: Optional[str] = None
        self._usage = Usage()
        self._finished = False
        self._thinking: List[str] = []

    def feed(self, data: bytes) -> List[StreamEvent]:
        if self._finished:
            return []
        self._buffer += data
        lines = self._buffer.split(b"\n")
        self._buffer = lines.pop()
        if len(self._buffer) > _MAX_LINE:
            self._finished = True
            return [StreamFailure(ProviderError(ERROR_STREAM, "The response could not be read.", reason=REASON_UNREADABLE))]
        return self._handle(lines)

    def close(self) -> List[StreamEvent]:
        events = self._handle([self._buffer]) if self._buffer.strip() else []
        self._buffer = b""
        if self._finished:
            return events
        self._finished = True
        events.append(StreamFailure(ProviderError(ERROR_STREAM, "The response was cut before its end.", reason=REASON_CUT)))
        return events

    def _handle(self, lines: Sequence[bytes]) -> List[StreamEvent]:
        events: List[StreamEvent] = []
        for line in lines:
            if self._finished:
                break
            if not line.strip():
                continue
            try:
                payload = json.loads(line.decode("utf-8", "replace"))
            except (ValueError, RecursionError):
                payload = None
            if not isinstance(payload, dict):
                self._finished = True
                events.append(StreamFailure(ProviderError(ERROR_STREAM, "The response could not be read.", reason=REASON_UNREADABLE)))
                break
            events.extend(self._on_chunk(payload))
        return events

    def _on_chunk(self, payload: Dict[str, Any]) -> List[StreamEvent]:
        if payload.get("error"):
            self._finished = True
            message = str(payload["error"])[:500]
            reason = REASON_TOOL_SUPPORT if refuses_tool_calls(message) else ""
            if not reason and names_missing_model(message):
                reason = REASON_MODEL
            return [StreamFailure(ProviderError(ERROR_STREAM, message, reason=reason))]
        events: List[StreamEvent] = []
        message = payload.get("message") or {}
        if isinstance(message, dict):
            text = message.get("content")
            if isinstance(text, str) and text:
                self._text.append(text)
                events.append(TextDelta(text))
            thought = message.get("thinking")
            if isinstance(thought, str) and thought:
                self._thinking.append(thought)
            for call in message.get("tool_calls") or ():
                self._on_tool_call(call)
        if payload.get("done"):
            self._finished = True
            self._done_reason = str(payload.get("done_reason") or "stop")
            self._usage = Usage(int(payload.get("prompt_eval_count") or 0), int(payload.get("eval_count") or 0))
            if not self._text and not self._calls and not self._thinking:
                events.append(StreamFailure(ProviderError(ERROR_STREAM, "The response was empty.", reason=REASON_EMPTY)))
            else:
                events.append(self._turn())
        return events

    def _on_tool_call(self, call: Any) -> None:
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict) or not isinstance(function.get("name"), str) or not function["name"]:
            return  # sent back as is, it would make the next request invalid
        arguments = function.get("arguments")
        error = None
        if isinstance(arguments, str):  # some models write the arguments as a JSON text
            try:
                arguments = json.loads(arguments) if arguments.strip() else {}
            except (ValueError, RecursionError) as exc:
                arguments, error = {}, str(exc)
        if not isinstance(arguments, dict):
            arguments, error = {}, error or "the arguments are not a JSON object"
        call_id = f"call_{len(self._calls)}"
        self._calls.append(ToolCallPart(call_id, function["name"], arguments, error))

    def _turn(self) -> TurnComplete:
        parts: List[Any] = []
        text = "".join(self._text)
        if text:
            parts.append(TextPart(text))
        parts.extend(self._calls)
        reason = _STOP_REASONS.get(self._done_reason or "stop", STOP_OTHER)
        if self._calls and reason in (STOP_END, STOP_OTHER):
            reason = STOP_TOOL_USE  # Ollama says "stop" after complete calls
            if self._thinking:
                parts.append(OpaquePart("ollama", {"thinking": "".join(self._thinking)}, transient=True))
        elif reason == STOP_END and self._thinking and not text.strip():
            return TurnComplete(Message(ROLE_ASSISTANT), STOP_THINKING_ONLY, self._usage)
        return TurnComplete(Message(ROLE_ASSISTANT, tuple(parts)), reason, self._usage)


TAGS_PATH = "/api/tags"
PULL_PATH = "/api/pull"
MAX_LISTED_MODELS = 50
# The one local model measured on the bench (docs/AGENT_MODE.md): it fits a GPU of 8 GB with every tool.
RECOMMENDED_LOCAL_MODEL = "qwen3.5:4b"
OLLAMA_DOWNLOAD_PAGE = "https://ollama.com/download"
_MAX_PULL_ERROR = 500


def tags_url(base_url: str) -> str:
    """Where Ollama lists the models it has installed."""
    return native_base(base_url or "http://localhost:11434") + TAGS_PATH


def canonical_model(name: str) -> str:
    """``name`` as Ollama names it: without a tag, the model is its ``:latest`` (``llama3`` is ``llama3:latest``)."""
    name = name.strip()
    return name if ":" in name.rsplit("/", 1)[-1] else name + ":latest"


def installed_models(payload: Any, limit: Optional[int] = MAX_LISTED_MODELS) -> List[str]:
    """The names of the chat models of an answer of ``/api/tags``, in its order; embedding models left out.

    Args:
        payload: The decoded answer.
        limit: At most this many names (a list to show); ``None`` for all of them (is this one installed?).
    """
    models = payload.get("models") if isinstance(payload, dict) else None
    names: List[str] = []
    for model in models if isinstance(models, list) else ():
        name = model.get("name") or model.get("model") if isinstance(model, dict) else None
        name = name.strip() if isinstance(name, str) else ""
        if not name or name in names:
            continue
        details = model.get("details") if isinstance(model.get("details"), dict) else {}
        # A list of families, one family as a text, or anything else a server may answer: never an error here,
        # this runs in a slot of the settings dialog.
        listed = details.get("families")
        if not isinstance(listed, (list, tuple)) or not listed:  # [] said nothing: the family says it
            listed = [listed if isinstance(listed, str) else details.get("family") or ""]
        families = " ".join(str(item) for item in listed)
        if "embed" in name.lower() or "bert" in families.lower():  # nomic-embed-text, mxbai-embed…: no chat
            continue
        names.append(name)
        if limit is not None and len(names) >= limit:
            break
    return names


class PullError(Exception):
    """Ollama said, in a line of the stream of ``/api/pull``, that the download failed: ``error`` holds its words.

    ``ProviderError`` is a record of the events of a chat, not an exception: it travels in this one."""

    def __init__(self, error: ProviderError) -> None:
        super().__init__(error.message)
        self.error = error


def pull_url(base_url: str) -> str:
    """Where Ollama downloads a model: the same server as the list of its models."""
    return native_base(base_url or "http://localhost:11434") + PULL_PATH


def pull_body(model: str) -> bytes:
    """The request of a download: a stream of lines of progress, one per chunk."""
    return encode_json({"model": model, "stream": True})


def _bytes_count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def pull_progress(line: bytes) -> Optional[Tuple[str, int, int]]:
    """(status, bytes received, bytes in all) of a line of the stream of a download; None for a line not readable.

    The sizes are those of the layer being downloaded (0 while it is not known: the manifest, the check at the end).
    Raises ``PullError`` for a line that carries an error."""
    try:
        payload = json.loads(bytes(line).decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("error"):
        raise PullError(ProviderError(ERROR_STREAM, str(payload["error"])[:_MAX_PULL_ERROR]))
    status = payload.get("status")
    if not isinstance(status, str):
        return None
    total, completed = _bytes_count(payload.get("total")), _bytes_count(payload.get("completed"))
    return status, min(completed, total) if total else 0, total
