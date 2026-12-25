# -*- coding: utf-8 -*-
"""One conversation with a model: what to send next, what to do with what came back.

:class:`AgentSession` holds no thread and waits for nothing, so a Qt transport can
drive it from signals. :func:`run_exchange` is the blocking way, for the evaluation bench.
"""
from __future__ import annotations

import json
import secrets
import string
import uuid
from dataclasses import dataclass, field, replace
from typing import Callable, Collection, Dict, List, Optional, Protocol, Sequence, Tuple, Union

from . import served
from .compaction import _size, compact, trim_results
from .filtered_zip import filtered_zip
from .mcp_client import PREFIX as CONNECTOR_TOOL_PREFIX
from .messages import (
    ROLE_ASSISTANT, ROLE_USER, STOP_MAX_TOKENS, STOP_REFUSAL, STOP_THINKING_ONLY, STOP_TOOL_USE, Message, OpaquePart,
    ProviderError, StreamFailure, TextPart, ToolCallPart, ToolResultPart, TurnComplete, Usage,
)
from .open_data import (
    catalogue_year_findings, file_availability_findings, layer_wfs_copy_findings,
    wfs_acquisition_findings, wfs_availability_findings,
)
from .preoffer import requested_read_tools, wants_filtered_zip
from .processing_policy import (
    local_catalogue_findings, local_diagnosis_findings, processing_run_findings, zonal_result_findings,
)
from .providers.base import HttpRequest, Provider
from .request_kind import QUESTION, first_kind, tool_kind
from .skills import loaded_skill_key, loaded_skills
from .source_search import qgis_plugin_findings
from .tool_catalog import (
    CHECK_DATASET_FILE, FILTER_AND_EXPORT_ZIP, SEARCH_DATASETS, SHOW_SETTINGS_LINK, ToolSpec, documented_arguments,
)
from .tool_executor import ToolExecutor, skill_noted
from .tool_schema import for_model

STATUS_DONE = "done"
STATUS_CONTINUE = "continue"
STATUS_RUN_TOOLS = "run_tools"
STATUS_STOPPED = "stopped"

REASON_TURN_LIMIT = "turn_limit"
REASON_TRUNCATED = "truncated"
REASON_REFUSED = "refused"
REASON_NO_ANSWER = "no_answer"

# Why a request broke off before its end, as the note left in the conversation says it.
CAUSE_FAILED = "failed"
CAUSE_STOPPED = "stopped"
CAUSE_REFUSED = "refused"

_READ_GUIDANCE = {
    SHOW_SETTINGS_LINK: ("For the user's request to see the Sources settings, call show_settings_link with "
                         'target "sources". The button completes this read-only navigation. The user controls it.'),
    "processing_history": ("Read the recorded run for the named output with processing_history. Base the reply on its "
                           "checks, exact source IDs and report availability."),
    SEARCH_DATASETS: ("Start with one search_datasets call to the primary catalogue. Set fallback.platform to the "
                      "requested alternative and fallback.year to the user's target year. The tool reuses the query "
                      "for the alternative when needed and returns separate observations for each catalogue."),
}

_REGISTRY_SCOPE = ("For a local capability check, report the catalogue result and its scope. "
                   "Name an exact algorithm ID only if a catalogue match or its signature verified it. "
                   "When the user only asked for a local check, conclude with the local observations. "
                   "When the current request also asked for official plugin candidates, cite the links returned "
                   "by that repository search. This registry result only describes the running QGIS session.")
_FILTERED_ZIP_GUIDANCE = (
    "For one filtered vector layer in a GeoPackage ZIP, make filter_and_export_zip your next write. "
    "Once you know the layer and its fields, pass the expression to that tool. Read the field type if needed and "
    "quote text codes as string literals, including administrative codes stored as text. The tool verifies and "
    "applies the filter before export with the usual permissions for both steps. Preview the expression separately "
    "when it is uncertain or the user requests a preview. Use styles qml for QGIS styles."
)

_RESULT_FINDINGS = {
    SEARCH_DATASETS: (catalogue_year_findings,
                      "Report each portal separately and say what the returned results establish. "
                      "For an unavailable portal, keep availability of the requested year unknown. "
                      "End a completed comparison with the separate findings for each portal."),
    "search_open_data": (wfs_availability_findings,
                         "In your answer give the exact counts from the WFS check and distinguish the server's count "
                         "from QGIS's read. Keep sample results and full coverage separate."),
    CHECK_DATASET_FILE: (file_availability_findings,
                         "State how many features or pixels QGIS sampled, the bounds relation and the limits of the sample. "
                         "For one vector feature, state that QGIS sampled one feature and the total feature count in "
                         "the area is unknown. Use entité vectorielle in French."),
    "add_service_layer": (wfs_acquisition_findings,
                          "If the request is only to add this layer, finish with the layer name, the area used and the "
                          "confirmed acquisition mode. Inspect, zoom or filter only when needed for a requested step."),
    "describe_layer": (layer_wfs_copy_findings,
                       "Distinguish the reported count from the copied count. Describe bounds exclusions only when "
                       "the checks recorded them. When the cause is unverified, report the counts and the uncertainty."),
    "run_algorithm": (zonal_result_findings,
                       "Report the created layer and recorded coverage. Name the mean field if the result has one. "
                       "When the user only asked for the calculation, finish with those facts."),
    "processing_history": (processing_run_findings,
                           "Quote recorded source identifiers exactly and report any discrepancy requested by the user. "
                           "Use recorded page URLs exactly. Use the observations in the trace to explain the scope "
                           "of a coverage check and the effect of missing values."),
    "processing_catalogue": (local_catalogue_findings, _REGISTRY_SCOPE),
    "diagnose_processing": (local_diagnosis_findings, _REGISTRY_SCOPE),
    "search_processing_extensions": (qgis_plugin_findings,
                                     "Cite the official QGIS link for each candidate you discuss. "
                                     "Report the observed local state. Treat repository entries as candidates. "
                                     "Report algorithm IDs and output geometries only when verified for that plugin."),
}


_ID_LETTERS = string.ascii_letters + string.digits


def _call_id(prefix: str) -> str:
    """The id of a call the plugin writes itself: ``prefix`` and 7 letters or digits, 9 in all, the form every
    provider accepts (Mistral asks for 9 letters and digits). 41 bits of chance rather than the 28 of 7 hex digits:
    FilterMate Cloud keeps the ids of the calls it served for 30 days, and two calls of an account under one id would
    read as one."""
    return prefix + "".join(secrets.choice(_ID_LETTERS) for _ in range(7))


@dataclass(frozen=True)
class AgentLimits:
    """Bounds of one user request."""

    # 2026-11-22: 16 cut a map made from a sentence (elevation, contours, natural areas, roads, a filter, styles, a
    # layout) at its last step. Reaching it is no failure: the thread offers to go on (agent_chat_controller).
    max_model_turns: int = 24
    # This many model turns before the end, the tool results say so: the model finishes instead of being cut.
    warn_turns_left: int = 2
    # Past this many characters (about a quarter as many tokens), the oldest requests are summed up in a few lines
    # (core/agent/compaction.py) before a new one is sent.
    max_history_chars: int = 120_000
    # ``max_history_chars`` was worked out for the tools the session starts with (``history_budget``): every
    # character the tools offered since add to the request is taken off it, so the compaction steps in before the
    # request needs a larger context (Ollama: a larger ``num_ctx`` loads the model again).
    shrinks_with_tools: bool = False


# Token diet, lot 1: a tool added and not called during this many requests leaves the request at a compaction.
MAX_IDLE_REQUESTS = 3

# Lot 3 of the token diet: the history a provider gets before the compaction steps in. Remote providers: half of the
# 120,000 characters of before. Ollama: what the 32k step leaves once the instructions and the tools are in (a larger
# step loads the model again), 20,000 at least.
REMOTE_HISTORY = 60_000
MIN_LOCAL_HISTORY = 20_000
# Leave room after rewriting: each rewrite loses the history cache and resends the full project context.
REWRITE_TARGET = 0.7


def history_budget(provider_kind: str, fixed_chars: int) -> int:
    """Characters of history for ``provider_kind``, the instructions and tools taking ``fixed_chars``."""
    if provider_kind != "ollama":
        return REMOTE_HISTORY
    from .providers.ollama_chat import ANSWER_ROOM, CHARS_PER_TOKEN, CONTEXT_STEPS
    return max(MIN_LOCAL_HISTORY, int((CONTEXT_STEPS[1] - ANSWER_ROOM) * CHARS_PER_TOKEN) - fixed_chars)


def tool_weight(tool: ToolSpec) -> int:
    """Characters a tool adds to a request, in the form the providers send (a separator included)."""
    return served.length(json.dumps([tool.name, tool.description, for_model(tool.input_schema)], ensure_ascii=False)) + 2


def tools_weight(tools: Sequence[ToolSpec]) -> int:
    """Characters ``tools`` add to a request: the ``fixed_chars`` of ``history_budget``, instructions apart."""
    return sum(tool_weight(tool) for tool in tools)


TURNS_LEFT_NOTE = ("{} model turns left for this request: finish what is under way and answer now. If something "
                   "cannot be done in time, say what is left.")


@dataclass(frozen=True)
class TurnDecision:
    """What the caller does after a model turn."""

    status: str
    text: str = ""
    calls: Tuple[ToolCallPart, ...] = ()
    reason: str = ""
    # A refused request: the steps it had done that stay in the conversation (``AgentSession.interrupt_request``).
    kept: int = 0


def _documented(call: ToolCallPart) -> ToolCallPart:
    """``call`` with each argument under its documented name; ``call`` itself when it already is."""
    arguments = documented_arguments(call.name, call.arguments)
    return call if arguments is call.arguments else replace(call, arguments=arguments)


INTERRUPTED_NOTE = ("This request broke off here: {}. The tool calls above ran, and what they changed is in place in "
                    "QGIS (the user can undo it). Do not run them again without checking the project first: when the "
                    "user asks to go on, continue from this point.")
_CAUSES = {CAUSE_FAILED: "the request to the model failed", CAUSE_STOPPED: "the user clicked Stop",
           CAUSE_REFUSED: "the model declined to go on"}
NOT_RUN = "Not run: the request was stopped before this call."

IMAGE_GONE = " (An image of the map came with this answer; it is no longer sent: call the tool again to see it.)"


def _without_request_parts(message: Message) -> Message:
    """Keep request-only images and provider blocks out of subsequent requests."""
    parts = tuple(
        ToolResultPart(part.call_id, part.content + IMAGE_GONE, part.is_error)
        if isinstance(part, ToolResultPart) and part.images else part
        for part in message.parts if not (isinstance(part, OpaquePart) and part.transient))
    return message if parts == message.parts else Message(message.role, parts)


def _holds_results(message: Message) -> bool:
    return message.role == ROLE_USER and any(isinstance(part, ToolResultPart) for part in message.parts)


def _failed_batch(asked: Message, answered: Message):
    calls = asked.tool_calls
    results = [part for part in answered.parts if isinstance(part, ToolResultPart)]
    if not calls or len(calls) != len(results) or any(not part.is_error for part in results):
        return None
    # Provider call IDs change on each retry. Arguments and the actual errors describe the attempted work.
    return [(replace(_documented(call), call_id=""), result.content) for call, result in zip(calls, results)]


class AgentSession:
    """The conversation and its rules, without any transport."""

    def __init__(self, provider: Provider, tools: Sequence[ToolSpec], system: str,
                 limits: AgentLimits = AgentLimits(), core: Collection[str] = (), kind: str = "") -> None:
        self._provider = provider
        # The request of the user under way and its kind (core/agent/request_kind.py). ``kind``: the one of every
        # request of this conversation whatever it calls (the look at the map), "" to read it from the tools.
        self.request_id = ""
        self._fixed_kind = kind
        self.kind = kind or QUESTION
        self._tools = tuple(tools)
        # Token diet, lot 1: the tools offered at once (never taken out), and for each tool added since, the request
        # it was added in and the last one that called it. None of this without a core (the option off).
        self._core = frozenset(core)
        self._requests = 0
        self._added_at: Dict[str, int] = {}
        self._used_at: Dict[str, int] = {}
        # The tools the last compaction took out of the request, for the executor and use_tools to hold again.
        self.dropped: Tuple[str, ...] = ()
        self._system = system
        self._limits = limits
        self._weights: Dict[str, int] = {}
        # Every tool that changes the project offered at any time of the conversation, even one taken out since:
        # the summary of a compaction names what it changed in requests that ran before it left.
        self._writers: Dict[str, None] = dict.fromkeys(tool.name for tool in self._tools if not tool.read_only)
        self._start_weight = self._tools_weight() if limits.shrinks_with_tools else 0
        self._messages: List[Message] = []
        self._turns = 0
        self._request_start = 0
        self._summary_only = False
        self._zip_pending = False
        self._requested_reads: set[str] = set()
        self.usage = Usage()
        # Requests summed up so far, to say so in the interface.
        self.summarized = 0
        self.rewritten = False
        self._restored = False

    @property
    def messages(self) -> Tuple[Message, ...]:
        return tuple(self._messages)

    def restore_history(self, messages: Sequence[Message], usage: Optional[Usage] = None,
                        summarized: int = 0) -> bool:
        """Take up a conversation kept earlier (``core/agent/session_io.py``); False when there is nothing to take up.

        Only into a session that sent nothing yet: resuming never mixes two conversations. The next request carries
        the whole project state again (``rewritten``): the project may have changed while the conversation was kept.
        """
        from .compaction import is_request
        kept = [message for message in messages if isinstance(message, Message) and message.parts]
        if self._messages or not kept:
            return False
        self._messages = list(kept)
        self.usage = usage if isinstance(usage, Usage) else Usage()
        self.summarized = summarized if isinstance(summarized, int) and summarized >= 0 else 0
        self._requests = sum(1 for message in kept if is_request(message))
        self._request_start = len(kept)
        self._turns = 0
        self.rewritten = True
        self._restored = True
        return True

    @property
    def system(self) -> str:
        """The instructions ``next_request`` sends."""
        return self._system

    @property
    def tools(self) -> Tuple[ToolSpec, ...]:
        """The tools ``next_request`` offers, in their order."""
        return self._tools

    def _tools_weight(self) -> int:
        total = 0
        for tool in self._tools:
            if tool.name not in self._weights:
                self._weights[tool.name] = tool_weight(tool)
            total += self._weights[tool.name]
        return total

    def weight(self) -> int:
        """Characters a request weighs now: the instructions, the tools offered and the history."""
        return served.length(self._system) + self._tools_weight() + sum(_size(message) for message in self._messages)

    def history_limit(self) -> int:
        """Characters of history before the compaction: ``max_history_chars``, less what the tools offered since the
        start add to the request when the limits say so (``shrinks_with_tools``), ``MIN_LOCAL_HISTORY`` at least."""
        limit = self._limits.max_history_chars
        if not self._limits.shrinks_with_tools:
            return limit
        grown = max(0, self._tools_weight() - self._start_weight)
        return max(min(limit, MIN_LOCAL_HISTORY), limit - grown)

    def add_user_text(self, text: str, context: Union[str, Callable[[bool], str]] = "", request_id: str = "") -> None:
        """Start a new request of the user; ``context`` (the state of the project) follows it in the same message.
        ``request_id``: the identifier it already has (its dictation, the request it goes on with), else a new one.

        A conversation past ``max_history_chars`` first loses its oldest requests, summed up in their place.
        """
        first = not self._messages or self._restored
        self._messages = [_without_request_parts(message) for message in self._messages]
        writes = list(self._writers)
        trimmed = 0
        size = sum(_size(message) for message in self._messages)
        dropped: Tuple[str, ...] = ()
        if size > self.history_limit():
            # The tools nobody calls go first: they make the budget smaller (Ollama), and a history summed up with
            # loss only because of tools that leave at once would have been kept (review 2026-11-18).
            dropped = self._drop_idle(self._requests + 1)
        budget = self.history_limit()
        summarized = 0
        if size > budget:
            # Lot 3: the results of old requests go first; requests are summed up only if that is not enough.
            self._messages, trimmed = trim_results(self._messages, writes=writes)
            self._messages, summarized = compact(self._messages, int(budget * REWRITE_TARGET), writes)
        self.summarized += summarized
        # Lot 3: the history was rewritten; the next context carries the whole state again.
        self.rewritten = bool(summarized or trimmed)
        if callable(context):  # the whole state at the first request and after a rewrite, what changed otherwise
            context = context(first or self.rewritten)
        self._requests += 1
        self.dropped = dropped
        self._request_start = len(self._messages)
        parts = (TextPart(text),) + ((TextPart(context),) if context else ())
        self._messages.append(Message(ROLE_USER, parts))
        self._restored = False
        self._turns = 0
        self._summary_only = False
        self._zip_pending = wants_filtered_zip(text)
        self._requested_reads = requested_read_tools(text)
        self.request_id = request_id or str(uuid.uuid4())
        self.kind = self._fixed_kind or QUESTION
        begin = getattr(self._provider, 'begin_request', None)
        if callable(begin):
            begin()

    def request_skill(self, name: str) -> ToolCallPart:
        """Record an explicit user skill request before the first model turn, with its normal tool result.

        This only builds the call: the executor still validates availability, permissions and user-skill review.
        It costs no model turn and grants no permission.
        """
        return self.request_tool('load_skill', {'name': name})

    def request_tool(self, name: str, arguments: dict) -> ToolCallPart:
        """Record an explicit request as a normal tool exchange before calling the model."""
        # 9 letters and digits, as preload_skills: Mistral refuses any other form of id.
        call = ToolCallPart(_call_id('us'), name, arguments)
        self._messages.append(Message(ROLE_ASSISTANT, (call,)))
        return call

    def preload_skills(self, names: Sequence[str], load: Callable[[str], Optional[str]]) -> List[Tuple[ToolCallPart, ToolResultPart]]:
        """The instructions of ``names`` put in the request the way ``load_skill`` puts them, with no turn of the model.

        What ``core/agent/preoffer.py`` decided for the words of the request, after ``add_user_text`` and before the first
        ``next_request``: one assistant message with the calls of load_skill, one message with their results, as if the
        model had asked (the history, the compaction and the "already loaded" of a second load know them as such).
        ``load(name)`` gives the text of the result, None for a skill that cannot be loaded now: it is left out, and nothing
        is recorded when none is left. Returns the ``(call, result)`` pairs recorded."""
        pairs = []
        for name in names:
            try:
                content = load(name)
            except Exception:  # the model loads it itself when it needs it
                content = None
            if content is None:
                continue
            # 9 letters and digits, the form every provider accepts (Mistral asks for it), and not one of an earlier request
            call = ToolCallPart(_call_id("pl"), "load_skill", {"name": name})
            pairs.append((call, ToolResultPart(call.call_id, content)))
        if pairs:
            self._messages.append(Message(ROLE_ASSISTANT, tuple(call for call, _result in pairs)))
            self.add_tool_results([result for _call, result in pairs])
        return pairs

    def add_followup_text(self, text: str) -> None:
        """A user correction within the active request, after every tool call has its result.

        Keep the request's undo boundary, history budget and turn limit: this continues the same exchange.
        """
        self._messages.append(Message(ROLE_USER, (TextPart(text),)))
        self._summary_only = False
        self._zip_pending = False
        self._requested_reads = requested_read_tools(text)

    def keep_partial_answer(self, text: str) -> None:
        """Keep the text already shown before a user correction interrupts the provider stream."""
        if text:
            self._messages.append(Message(ROLE_ASSISTANT, (TextPart(text),)))

    def offer(self, tools: Sequence[ToolSpec]) -> None:
        """More tools from the next request on (a family of tools, once its skill is loaded), after those offered:
        the start of the list stays the same for the prompt cache."""
        known = {tool.name for tool in self._tools}
        added = tuple(tool for tool in tools if tool.name not in known)
        self._tools = self._tools + added
        self._writers.update(dict.fromkeys(tool.name for tool in added if not tool.read_only))
        if self._core:
            for tool in added:
                if tool.name not in self._core and not tool.name.startswith(CONNECTOR_TOOL_PREFIX):
                    self._added_at[tool.name] = self._requests

    def _drop_idle(self, requests: int) -> Tuple[str, ...]:
        """Take out of the request the tools added and not called in the last ``MAX_IDLE_REQUESTS`` requests (this one
        being the ``requests``-th): when the history is past its budget only, before it is cut. Since lot 4 the tools
        and the instructions are read again from the cache after a compaction, unless a tool is taken out here: the
        tools come first, so the cache of the request then starts over from that tool (Anthropic: from the start).
        Kept, to keep a long conversation light (lot 1), at the price of one write of the cache."""
        idle = sorted(name for name, added in self._added_at.items()
                      if max(added, self._used_at.get(name, 0)) < requests - MAX_IDLE_REQUESTS)
        for name in idle:
            self._added_at.pop(name, None)
            self._used_at.pop(name, None)
        self._tools = tuple(tool for tool in self._tools if tool.name not in idle)
        return tuple(idle)

    @property
    def tool_names(self) -> Tuple[str, ...]:
        return tuple(tool.name for tool in self._tools)

    def interrupt_request(self, cause: str, ran: Sequence[ToolResultPart] = (), forget: bool = False) -> int:
        """End the current request where it broke off (a failure, Stop, a refusal), keeping the changes it made.

        What its tools changed stays in QGIS: forgotten, the request sent again would do it twice. So when a tool
        that changes something ran, the conversation is cut after the last message of tool results (every call kept
        has its result, no turn of the model is left without its answer) and that message ends with a note saying
        why the request stopped there (``cause``, one of the ``CAUSE_*`` constants). It stays a message of results:
        the next request follows it as a message of its own, as after the turn limit.

        When nothing was changed (nothing ran, only readings, only refused or failed calls), the request is
        forgotten, as if never sent: the user sends it again whole. So it is with ``forget``, whatever ran: a
        request the server refuses for what it holds (too long for the model) would fail again with every later one.

        Args:
            cause: Why the request stopped.
            ran: The results of the first calls of the last turn, run before Stop came in the middle of the turn:
                the other calls are answered as not run. Without any, that turn is dropped.
            forget: Forget the request even when it changed something.

        Returns:
            How many calls of tools that change something ran without an error, kept or not.
        """
        last = self._messages[-1] if len(self._messages) > self._request_start else None
        if ran and last is not None and last.role == ROLE_ASSISTANT and len(ran) <= len(last.tool_calls):
            # By position, like the answers of the engine: a server may give two calls the same id.
            not_run = tuple(ToolResultPart(call.call_id, NOT_RUN, is_error=True)
                            for call in last.tool_calls[len(ran):])
            self._messages.append(Message(ROLE_USER, tuple(ran) + not_run))
        end = self._request_start
        for index in range(len(self._messages) - 1, self._request_start, -1):
            if _holds_results(self._messages[index]):
                end = index + 1
                break
        # Corrections delivered after the last tool result remain known when the changes are kept. Dropping
        # them here would let a later "continue" resume a plan the user had already corrected.
        followups = [message for message in self._messages[end:]
                     if message.role == ROLE_USER and not _holds_results(message)]
        del self._messages[end:]
        changes = self._changes_done()
        if forget or not changes:
            del self._messages[self._request_start:]
            return changes
        # The note of the turns left, if any, is no longer true.
        results = tuple(part for part in self._messages[-1].parts if not isinstance(part, TextPart))
        self._messages[-1] = Message(ROLE_USER, results + (TextPart(INTERRUPTED_NOTE.format(_CAUSES[cause])),))
        self._messages.extend(followups)
        return changes

    def _changes_done(self) -> int:
        """Calls of the current request that ran without an error, of tools that change something."""
        reads = {tool.name for tool in self._tools if tool.read_only}
        changes, calls = 0, ()
        for message in self._messages[self._request_start:]:
            if message.role == ROLE_ASSISTANT:
                calls = message.tool_calls
                continue
            results = [part for part in message.parts if isinstance(part, ToolResultPart)]
            # By position: a result answers the call of the same rank in the turn before it.
            changes += sum(1 for call, result in zip(calls, results) if not result.is_error and call.name not in reads)
            calls = ()
        return changes

    def retrying(self, error) -> bool:
        """Whether the turn that failed with ``error`` may be asked again by itself.

        Yes for most providers. One that names and bills its requests (FilterMate Cloud) says no when a new try
        would be refused or charged twice.
        """
        hook = getattr(self._provider, 'retry_request', None)
        return hook(error) is not False if callable(hook) else True

    def next_request(self, *, allows_tool: Optional[Callable[[ToolSpec], bool]] = None,
                     system: Optional[str] = None) -> HttpRequest:
        """Build this turn's request while keeping the conversation's tools and history."""
        instructions = self._system if system is None else system
        belongs_to = getattr(self._provider, 'belongs_to', None)
        if callable(belongs_to) and self.request_id:
            belongs_to(self.request_id, self.kind)
        if self._summary_only:
            instructions += ("\n\nGive a short answer in the user's language using the tool results already returned. "
                             "Report which actions succeeded, which failed, and what remains pending.")
            return self._provider.build_request(instructions, self._messages, ())
        tools = tuple(tool for tool in self._tools if allows_tool(tool)) if allows_tool is not None else self._tools
        hints = [_READ_GUIDANCE[tool.name] for tool in tools if tool.name in self._requested_reads]
        if self._zip_pending and any(tool.name == FILTER_AND_EXPORT_ZIP for tool in tools):
            hints.append(_FILTERED_ZIP_GUIDANCE)
        if hints:
            instructions += "\n\n" + "\n".join(hints)
        return self._provider.build_request(instructions, self._messages, tools)

    def new_parser(self):
        return self._provider.new_parser()

    def accept_turn(self, turn: TurnComplete) -> TurnDecision:
        """Record a finished model turn and say what comes next.

        Only a turn that says it stopped to use its tools gets them run. Any other turn
        holding tool calls stays out of the history, like a refused one: a tool call with
        no result would make every later request invalid. So does an empty turn.
        """
        self.usage = self.usage + turn.usage
        self._turns += 1
        calls = turn.message.tool_calls
        if turn.stop_reason == STOP_REFUSAL:
            return TurnDecision(STATUS_STOPPED, reason=REASON_REFUSED, kept=self.interrupt_request(CAUSE_REFUSED))
        if self._summary_only and calls:
            return TurnDecision(STATUS_STOPPED, reason=REASON_NO_ANSWER, kept=self._changes_done())
        if turn.stop_reason == STOP_THINKING_ONLY:
            if not self._summary_only and self._turns < self._limits.max_model_turns:
                # After an attempted write, ask only for a report. A model repeating its last call cannot run it again.
                self._summary_only = any(call.name in self._writers for message in self._messages[self._request_start:]
                                         for call in message.tool_calls)
                resume = getattr(self._provider, "continue_after_thinking", None)
                lower_effort = callable(resume) and resume()
                if self._summary_only or lower_effort:
                    return TurnDecision(STATUS_CONTINUE)
            return TurnDecision(STATUS_STOPPED, reason=REASON_NO_ANSWER, kept=self._changes_done())
        if calls and turn.stop_reason != STOP_TOOL_USE:
            return TurnDecision(STATUS_STOPPED, text=turn.message.text, reason=REASON_TRUNCATED)
        if calls:
            for call in calls:
                if call.name in self._added_at:
                    self._used_at[call.name] = self._requests
            if self._turns >= self._limits.max_model_turns:
                return TurnDecision(STATUS_STOPPED, text=turn.message.text, reason=REASON_TURN_LIMIT)
            self._messages.append(turn.message)
            # The history keeps the calls as the model wrote them (the same bytes go back to its provider); what runs
            # and what reads them gets each argument under its documented name (tool_catalog.ARGUMENT_ALIASES).
            calls = tuple(_documented(call) for call in calls)
            return TurnDecision(STATUS_RUN_TOOLS, text=turn.message.text, calls=calls)
        if turn.message.parts:
            self._messages.append(turn.message)
        reason = REASON_TRUNCATED if turn.stop_reason == STOP_MAX_TOKENS else ""
        return TurnDecision(STATUS_STOPPED if reason else STATUS_DONE, text=turn.message.text, reason=reason)

    def add_tool_results(self, results: Sequence[ToolResultPart]) -> None:
        """Answer every call of the last turn, in one message; near the limit, with a note saying so."""
        calls = self._messages[-1].tool_calls if self._messages else ()
        if any(call.name == "load_skill" for call in calls):
            # The handler still runs and checks approval. Only identical instructions already visible to the model
            # are omitted; after trimming, compaction or restart the history itself remains the source of truth.
            seen = {name: key for name, (_position, key) in loaded_skills(self._messages).items()}
            # FilterMate Cloud puts the text of a skill only where it knows the call of load_skill: one it served, or
            # the last one of the request. An earlier load it does not know (a conversation resumed after its 30 days,
            # a record it could not write) tells the model to load the skill again, and "already loaded" would never
            # give the text back. Its provider asks for the instructions again; the service sends each text once a
            # request (filtermate_cloud: agent_texts.compose).
            repeats = bool(getattr(self._provider, "repeats_skills", False))
            ids = [call.call_id for call in calls]
            shortened = []
            for rank, result in enumerate(results):
                call = calls[ids.index(result.call_id)] if ids.count(result.call_id) == 1 else (
                    calls[rank] if rank < len(calls) else None)
                key = loaded_skill_key(call, result) if call is not None else None
                if key is not None:
                    if seen.get(key[0]) == key and not repeats:
                        answer = json.loads(result.content)
                        answer.pop("instructions")
                        answer.update(already_loaded=True, note="The instructions are already in this conversation.")
                        result = replace(result, content=json.dumps(answer, ensure_ascii=False))
                    seen[key[0]] = key
                shortened.append(result)
            results = shortened
        parts = tuple(results)
        for call, result in zip(calls, results):
            if not self._fixed_kind and not result.is_error:
                self.kind = first_kind(self.kind, tool_kind(call.name))
            self._requested_reads.discard(call.name)
            if result.is_error or call.name not in _RESULT_FINDINGS:
                continue
            report, instruction = _RESULT_FINDINGS[call.name]
            try:
                findings = report(json.loads(result.content))
            except ValueError:
                continue
            if findings:
                parts += (TextPart(f"Use these findings in the user's language. {instruction}\n" + "\n".join(findings)),)
        if self._zip_pending:
            if any(call.name in ("export_layers", FILTER_AND_EXPORT_ZIP) for call in calls):
                self._zip_pending = False
            elif any(call.name == "apply_filter" and not result.is_error for call, result in zip(calls, results)):
                self._zip_pending = False
                parts += (TextPart("The filter succeeded. If the requested ZIP is still due, call export_layers "
                                   "for the filtered layer with zip true and the requested style. "
                                   "Use the applied filter as expected_subset. Then report the actual delivery."),)
        left = self._limits.max_model_turns - self._turns
        if 0 < left <= self._limits.warn_turns_left:
            parts += (TextPart(TURNS_LEFT_NOTE.format(left)),)
        self._messages.append(Message(ROLE_USER, parts))
        if self._turns >= 3 and results and all(result.is_error for result in results):
            recent = self._messages[max(self._request_start + 1, len(self._messages) - 6):]
            if len(recent) == 6 and (last := _failed_batch(*recent[4:])) is not None:
                # Give the model chances to correct an error, then let it explain an unchanged failure.
                if last == _failed_batch(*recent[:2]) == _failed_batch(*recent[2:4]):
                    self._summary_only = True

    def assistant_text(self) -> str:
        """Text of the last answer of the model."""
        for message in reversed(self._messages):
            if message.role == ROLE_ASSISTANT:
                return message.text
        return ""


class Transport(Protocol):
    """Sends a request and blocks until the response is over, for :func:`run_exchange`."""

    def send(self, request: HttpRequest, session: AgentSession):
        """The events of the response, read with ``session.new_parser()``."""


@dataclass
class ExchangeResult:
    """How one user request ended."""

    decision: Optional[TurnDecision] = None
    error: Optional[ProviderError] = None
    calls: List[ToolCallPart] = field(default_factory=list)
    confirmations: List[ToolCallPart] = field(default_factory=list)


def run_exchange(session: AgentSession, text: str, transport: Transport, executor: ToolExecutor,
                 confirm: Callable[[ToolCallPart], bool] = lambda call: False, context: str = "",
                 auto_offer: Optional[Callable[[str], bool]] = None, preload: Sequence[str] = (),
                 preloader: Optional[Callable[[str], Optional[str]]] = None) -> ExchangeResult:
    """Run one user request to its end, tools included, blocking; ``context`` goes with the request.

    ``auto_offer`` offers a tool the model called before it was offered (held for the token diet), True when
    offered: the call runs in this turn, once, instead of waiting for the model to load its tools first. ``preload``: skills
    joined to the request before the first turn, loaded by ``preloader`` (``AgentSession.preload_skills``).
    """
    result = ExchangeResult()
    session.add_user_text(text, context)
    if preload and preloader is not None:
        session.preload_skills(preload, preloader)
    while True:
        turn = None
        executor.sent()
        for event in transport.send(session.next_request(), session):
            if isinstance(event, StreamFailure):
                result.error = event.error
                session.interrupt_request(CAUSE_FAILED)
                return result
            if isinstance(event, TurnComplete):
                turn = event
        if turn is None:
            result.error = ProviderError("stream", "The response ended without a complete turn.", reason="cut")
            session.interrupt_request(CAUSE_FAILED)
            return result
        decision = session.accept_turn(turn)
        result.decision = decision
        if decision.status == STATUS_CONTINUE:
            continue
        if decision.status != STATUS_RUN_TOOLS:
            return result

        def run(call: ToolCallPart) -> ToolResultPart:
            if call.name == FILTER_AND_EXPORT_ZIP:
                return executor.execute(call, handler=lambda args: filtered_zip(call.call_id, args, run))
            if executor.needs_confirmation(call):
                result.confirmations.append(call)
                if not confirm(call):
                    return executor.declined(call)
            return executor.execute(call)

        # Offered before any call runs, as ChatEngine does: the call asks for its tool.
        offered = executor.offer_called(decision.calls, auto_offer) if auto_offer is not None else {}
        answers = []
        for call in decision.calls:
            call = executor.typed(call)
            result.calls.append(call)
            answer = run(call)
            if call.name in offered and not answer.is_error:
                answer = skill_noted(answer, offered.pop(call.name))
            answers.append(answer)
        session.add_tool_results(answers)
