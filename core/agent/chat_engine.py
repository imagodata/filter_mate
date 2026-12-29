# -*- coding: utf-8 -*-
"""Runs one user request at a time, without blocking: the event-driven twin of ``run_exchange``.

Transport, undo point and user interface are injected, so this module stays free of Qt.
Everything happens on the caller's thread; ``defer`` lets its event loop breathe between steps, and ``delay`` waits
without blocking it before a request is sent again to a provider that was busy.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, Mapping, Optional, Protocol, Sequence, Tuple, Union

from .filtered_zip import filtered_zip
from .messages import (
    ERROR_BAD_REQUEST, ERROR_NETWORK, ERROR_RATE_LIMIT, ERROR_SERVER, ERROR_STREAM, ProviderError, RequestNotSent, Served,
    StreamEvent, StreamFailure, TextDelta, ToolCallPart, ToolResultPart, TurnComplete,
)
from .preoffer import requested_read_tools, requested_report_layer
from .providers.base import HttpRequest
from .session import (CAUSE_FAILED, CAUSE_STOPPED, NOT_RUN, STATUS_DONE, STATUS_RUN_TOOLS,
                      AgentSession, TurnDecision)
from .permissions import ASK, MAX_ASKED_TOGETHER, PROTECTED, REFUSE, RULE_ASK, RUN, TURNED_OFF, PermissionPolicy, asked_alone
from .shown_text import NO_UNDO_POINT
from .tool_catalog import FILTER_AND_EXPORT_ZIP
from .tool_executor import Handler, ToolExecutor, connector_gate, skill_noted
from .skill_commands import requested_skill

logger = logging.getLogger("FilterMate.agent")

OUTCOME_DONE = "done"
OUTCOME_STOPPED = "stopped"
OUTCOME_FAILED = "failed"
OUTCOME_CANCELLED = "cancelled"

# A model turn that failed for a reason that may pass (the provider busy or rate limited, a network failure that may
# pass) is asked again, once after each of these waits in seconds, unless the provider said how long (Retry-After):
# then that long.
RETRY_WAITS = (2.0, 6.0)
# A Retry-After beyond this is not a busy moment: the failure is shown at once. FilterMate Cloud counts the requests by
# minute, and then never says more than 60 s; the rest is a margin. It can count those of a trial by the hour and say up
# to an hour: that one is shown, with its minutes. Up to the margin the wait is the one said, whole: sent again sooner,
# the request is refused again.
NO_RETRY_ABOVE = 90.0
# A tool that took this long writes its time in the log, as the other timings of FilterMate (core/agent/performance.py
# reads them for diagnose_performance). 2026-11-23: a freeze of 15 s in a cross filter of the agent showed only in
# the timing of set_subset; a slow tool elsewhere left nothing.
SLOW_TOOL_MS = 250
PUSH_NOT_RUN = "Not run: a new user message arrived. Reconsider this call using the latest instructions."
CONTEXT_NOT_RUN = "Not run: the request's mode changed. Reconsider this call using the new mode."


def worth_retrying(error: ProviderError) -> bool:
    """A failure that may be over in a few seconds; never a refused key, a bad request or a used-up quota."""
    wait = error.retry_after
    if wait is not None and wait > NO_RETRY_ABOVE:  # asked to come back much later (a quota of the day): not now
        return False
    return error.kind in (ERROR_RATE_LIMIT, ERROR_SERVER) or (error.kind == ERROR_NETWORK and error.transient)


def retry_wait(error: ProviderError, tries: int) -> float:
    """Seconds before the new try that follows ``tries`` earlier ones."""
    wait = error.retry_after
    if wait is None or not wait >= 0:  # NaN as well
        wait = RETRY_WAITS[min(tries, len(RETRY_WAITS) - 1)]
    return wait


@dataclass(frozen=True)
class ChatOutcome:
    """How a user request ended."""

    status: str
    reason: str = ""
    error: Optional[ProviderError] = None
    changed_layers: Tuple[str, ...] = ()
    # A request that broke off (failed, stopped, refused): the steps it had done, kept in the conversation. They stay
    # in QGIS and the model knows them, so the request is not to be sent again whole.
    kept_steps: int = 0
    # Accepted while working, but not yet included in a request to the model. Return them if the request stops.
    pending_messages: Tuple[str, ...] = ()
    # Refused for want of units while some are left: the conversation lost its images or long results, so that the
    # next request asks for fewer.
    lightened: bool = False
    # Failed before the service took any call of it: none could be sent (``RequestNotSent``), or its session was refused.
    unsent: bool = False


class StreamHandle(Protocol):
    def abort(self) -> None:
        """Stop the request; no event comes afterwards."""


class AsyncTransport(Protocol):
    def start(self, request: HttpRequest, parser: Any, on_event: Callable[[StreamEvent], None]) -> StreamHandle:
        """Send ``request``; ``on_event`` gets the events, ending with one TurnComplete or StreamFailure."""


class Checkpoint(Protocol):
    def begin(self, call: Optional[ToolCallPart] = None) -> None:
        """Remember the state of the layers before a change: ``call`` names the step."""

    def commit(self) -> Sequence[str]:
        """Close the request; names of the layers it really changed."""

    # Optional: ``settle(done)``, called before ``commit`` at the end of a request, calls ``done`` once what the turn
    # still owes is over (the passes of the panels its calls asked); the request stays busy meanwhile.


class ChatListener(Protocol):
    def on_text(self, text: str) -> None:
        """More of the answer."""

    def on_tool_start(self, call: ToolCallPart) -> None:
        """A tool is about to run."""

    def on_tool_end(self, call: ToolCallPart, result: ToolResultPart) -> None:
        """A tool has answered."""

    def confirm(self, call: ToolCallPart) -> bool:
        """Does the user accept this call?"""

    # Optional: ``confirm_many(calls) -> bool``, one question for several calls of a turn, all or none.
    # Optional: ``on_retry(seconds, error)``, the provider failed for a moment: the turn is asked again after this wait.
    # Optional: ``on_served(served)``, what the service says it asked of the model for the answer that begins.
    # Optional: ``on_images_left_out()``, the request was too large with all its images: its oldest ones no longer go.
    # Optional: ``on_settling()``, the answer is in and the request waits for what its turn owes (``Checkpoint.settle``).

    def on_finished(self, outcome: ChatOutcome) -> None:
        """The request is over."""


class ChatEngine:
    """The state of one conversation in the dock: idle, or working on a single request."""

    def __init__(self, session: AgentSession, executor: ToolExecutor, transport: AsyncTransport,
                 listener: ChatListener, checkpoint: Checkpoint,
                 defer: Callable[[Callable[[], None]], None] = lambda step: step(),
                 policy: Optional[PermissionPolicy] = None,
                 delay: Callable[[float, Callable[[], None]], None] = lambda seconds, step: step(),
                 released: Callable[[Sequence[str]], None] = lambda names: None,
                 auto_offer: Optional[Callable[[str], bool]] = None,
                 preloader: Optional[Callable[[str], Optional[str]]] = None,
                 respond_system: Optional[str] = None,
                 layer_names: Optional[Callable[[], Mapping[str, str]]] = None) -> None:
        self._session = session
        # The text a skill joined to a request answers with (core/agent/preoffer.py): None, or an error, for one that
        # cannot be loaded now. Without it ``send`` joins nothing.
        self._preloader = preloader
        self._respond_system = respond_system
        self._layer_names = layer_names
        self._history_layer = ""
        # Offers a tool the model called before it was offered (held for the token diet), True when offered:
        # the call runs in this turn instead of waiting for the model to load its tools first (``offer_called``).
        self._auto_offer = auto_offer
        # Told the tools a compaction took out of the request (token diet, lot 1): use_tools may add them again.
        self._released = released
        # Read at each call: the user may change the level, or allow a tool, while the conversation goes on.
        self._policy = policy if policy is not None else PermissionPolicy()
        self._executor = executor
        self._transport = transport
        self._listener = listener
        self._checkpoint = checkpoint
        self._defer = defer
        self._delay = delay
        self._busy = False
        # The end of a request that waits for what its turn owes (``_finish``, ``Checkpoint.settle``): ends the wait
        self._settling: Optional[Callable[[], None]] = None
        self._running_tools = False
        self._cancelled = False
        self._generation = 0  # an event of an earlier request, or of a response tried again, is stale
        self._handle: Optional[StreamHandle] = None
        self._tries = 0  # new tries of the current model turn
        self._reached = False  # the service took a call of the request under way, or may have (``ChatOutcome.unsent``)
        self._streamed = False  # text of the current model turn was shown
        self._pushed: list[str] = []
        self._context_update = ""
        self._partial_answer: list[str] = []

    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def settling(self) -> bool:
        """The answer is in and the request waits for what its turn owes (``Checkpoint.settle``): it takes no message
        more, and is busy until then."""
        return self._settling is not None

    def offer_tools(self, tools, handlers: Optional[Mapping[str, Handler]] = None) -> None:
        """A family of tools, or the tools of a connector with their ``handlers``, offered from the next turn on, to
        the model and to the executor."""
        self._session.offer(tools)
        self._executor.offer(tools, handlers)

    @property
    def session(self) -> AgentSession:
        """The conversation, to keep it from one project session to the next (``core/agent/session_io.py``)."""
        return self._session

    @property
    def usage(self):
        """Tokens of the conversation so far, as the providers counted them."""
        return self._session.usage

    @property
    def rewritten(self) -> bool:
        """The history was rewritten (summed up, trimmed) when the last request began."""
        return bool(getattr(self._session, "rewritten", True))

    @property
    def summarized(self) -> int:
        """Requests of this conversation summed up so far, to keep what is sent short."""
        return self._session.summarized

    def send(self, text: str, context: Union[str, Callable[[bool], str]] = "", preload: Sequence[str] = (),
             request_id: str = "", more_power: bool = False) -> bool:
        """Start a request; False when one is running or there is nothing to send. ``context`` goes with it.

        ``preload``: skills whose instructions the words of the request call for (core/agent/preoffer.py), joined to it
        as a load_skill the model made: no turn of the model, no permission (a skill reads).
        ``request_id``, ``more_power``: see ``AgentSession.add_user_text``."""
        if self._busy or not text.strip():
            return False
        self._busy, self._cancelled = True, False
        self._tries, self._reached = 0, False
        self._generation += 1
        self._history_layer = ""
        try:
            self._session.add_user_text(text, context, **({"request_id": request_id} if request_id else {}),
                                        **({"more_power": True} if more_power else {}))
        except Exception:
            # The context is computed in there, from the project: an error must not leave the engine busy, which
            # would refuse every later request. Nothing was added to the conversation (the message goes in last), so
            # it ends as a request that could not be sent, and the interface gives it back.
            logger.exception("Agent request could not be prepared")
            self._finish(ChatOutcome(OUTCOME_FAILED, error=ProviderError(ERROR_STREAM, "The request could not be sent."),
                                     unsent=True))
            return True
        if self._layer_names is not None and "processing_history" in requested_read_tools(text):
            try:
                self._history_layer = requested_report_layer(text, self._layer_names())
            except Exception:
                logger.debug("Could not resolve the named Processing output", exc_info=True)
        dropped = tuple(getattr(self._session, "dropped", ()) or ())
        if dropped:
            self._executor.withdraw(dropped)
            self._released(dropped)
        skill = requested_skill(text)
        if skill is not None:
            call = self._session.request_skill(skill)
            generation = self._generation
            self._defer(lambda: self._run_tools(generation, (call,), requested=True))
        else:
            self._join_skills(preload)
            self._request_model(self._generation)
        return True

    def _join_skills(self, names: Sequence[str]) -> None:
        """The instructions of ``names`` in the history before the first turn of the model; the panel shows each load as
        the one the model would have made."""
        if not names or self._preloader is None:
            return
        seen = []
        for call, result in self._session.preload_skills(names, self._preloader):
            seen.append((call, result))
        for call, result in seen:  # told after the history holds them: a listener that fails leaves them
            self._notify(self._listener.on_tool_start, call)
            self._notify(self._listener.on_tool_end, call, result)

    def cancel(self) -> None:
        """Stop the current request. What already changed stays, and can be undone."""
        if not self._busy:
            return
        if self._settling is not None:  # the request is over and waits for the passes of its turn: no more
            self._settling()
            return
        self._cancelled = True
        if self._running_tools:  # a tool may spin the event loop: it finishes first, see _run_tools
            return
        handle, self._handle = self._handle, None
        if handle is not None:
            handle.abort()
        self._interrupt(OUTCOME_CANCELLED, CAUSE_STOPPED)  # a new try that waited is stale once it is over

    def push(self, text: str) -> bool:
        """Steer the running request at its next model turn, after any tool already executing finishes.

        Calls not started yet are answered as not run so the model can reconsider them with the new message.
        A provider still streaming its old answer is aborted and asked again with the text already shown and the
        correction. The undo point stays open; no second exchange is started alongside this one.
        """
        if not self._busy or self._cancelled or self._settling is not None or not text.strip():
            return False
        self._pushed.append(text.strip())
        self._steer_model()
        return True

    def update_context(self, note: str) -> bool:
        """Send the latest mode to the next model turn and reconsider calls from the earlier mode."""
        if not self._busy or self._cancelled or self._settling is not None or not note:
            return False
        self._context_update = note
        self._steer_model()
        return True

    def _steering_reason(self) -> str:
        if self._context_update:
            return CONTEXT_NOT_RUN
        return PUSH_NOT_RUN if self._pushed else ""

    def _steer_model(self) -> None:
        if self._handle is not None and not self._running_tools:
            handle, self._handle = self._handle, None
            self._generation += 1  # abort may emit a final event: it belongs to the old answer
            generation = self._generation
            self._tries = 0
            self._session.keep_partial_answer("".join(self._partial_answer))
            self._partial_answer = []
            handle.abort()
            self._defer(lambda: self._request_model(generation))

    def _notify(self, callback: Callable[..., None], *args: Any) -> None:
        """What the interface does with an event must not stop the request."""
        try:
            callback(*args)
        except Exception:
            logger.exception("Agent listener failed")

    def _request_model(self, generation: int) -> None:
        if not self._busy or generation != self._generation:  # stopped while this step waited for the event loop
            return
        pushed, self._pushed = self._pushed, []
        if pushed or self._context_update:
            self._history_layer = ""
        for text in pushed:
            self._session.add_followup_text(text)
        if self._context_update:
            note, self._context_update = self._context_update, ""
            self._session.add_followup_text(note)
        if self._history_layer and (spec := self._executor.spec("processing_history")) is not None:
            arguments = {"layer": self._history_layer}
            self._history_layer = ""
            if spec.read_only and self._policy.verdict(spec, arguments) == RUN:
                call = self._session.request_tool(spec.name, arguments)
                self._defer(lambda: self._run_tools(generation, (call,)))
                return
        self._streamed = False
        self._partial_answer = []
        self._executor.sent()
        # Building the request may run an event loop (a provider renewing its session over the network): Stop, or
        # another request, can arrive meanwhile. Then nothing leaves and nothing more is reported: the request was
        # already ended, and a second end would show a failure after Stop, or end the request that followed.
        error, left_out = None, self._session.images_left_out
        try:
            if self._policy.posture == "respond":
                request = self._session.next_request(allows_tool=self._policy.offers_tool, system=self._respond_system)
            else:
                request = self._session.next_request()
        except RequestNotSent as refused:  # the provider says why, in words for the user (a session to open again)
            logger.info("Agent request not sent (%s)", refused.error.reason or refused.error.kind)
            error = refused.error
        except Exception:
            logger.exception("Agent request could not be built")
            error = ProviderError(ERROR_STREAM, "The request could not be sent.")
        if not self._busy or generation != self._generation:
            return
        if self._context_update:  # the provider opened an event loop while building the old request
            self._defer(lambda: self._request_model(generation))
            return
        if error is not None:
            self._interrupt(OUTCOME_FAILED, CAUSE_FAILED, error=error)
            return
        told = getattr(self._listener, "on_images_left_out", None)
        if told is not None and self._session.images_left_out and not left_out:  # once a request
            self._notify(told)
        try:
            handle = self._transport.start(request, self._session.new_parser(),
                                           lambda event: self._on_event(generation, event))
        except Exception:
            logger.exception("Agent request could not be started")
            self._interrupt(OUTCOME_FAILED, CAUSE_FAILED,
                            error=ProviderError(ERROR_STREAM, "The request could not be sent."))
            return
        if self._busy and generation == self._generation:
            self._handle = handle
            if self._context_update:
                self._steer_model()

    def _on_event(self, generation: int, event: StreamEvent) -> None:
        if not self._busy or generation != self._generation or self._context_update:
            return
        if not isinstance(event, StreamFailure) or event.error.status != 401:  # a session is refused at the door
            self._reached = True
        if isinstance(event, TextDelta):
            self._streamed = True
            self._partial_answer.append(event.text)
            self._notify(self._listener.on_text, event.text)
        elif isinstance(event, Served):
            told = getattr(self._listener, "on_served", None)
            if told is not None:
                self._notify(told, event)
        elif isinstance(event, StreamFailure):
            self._handle = None
            if not self._retry(event.error):
                self._interrupt(OUTCOME_FAILED, CAUSE_FAILED, error=event.error)
        elif isinstance(event, TurnComplete):
            self._handle = None
            self._tries = 0
            self._after_turn(generation, self._session.accept_turn(event))

    def _retry(self, error: ProviderError) -> bool:
        """Ask the model again, after a wait, for a failure that may pass; False when it is not worth it.

        Only while nothing of the turn was shown: sent again, its text would show twice. Its tool calls come with the
        end of the turn only, so none was taken yet. A Stop during the wait makes the new try stale.
        """
        if self._streamed:
            return False
        renewing = getattr(self._session, "renewing", None)
        if renewing is not None and renewing(error) is True:  # a session refused: nothing to wait for, nor to tell
            logger.info("Agent session refused by the provider: renewed, then the turn is asked again")
            return self._ask_again()
        rethinking = getattr(self._session, "rethinking", None)
        if rethinking is not None and rethinking(error) is True:  # nothing to wait for, nor to tell, either
            logger.info("Agent reasoning refused by the provider: taken out, then the turn is asked again")
            return self._ask_again()
        if self._tries >= len(RETRY_WAITS) or not worth_retrying(error):
            return False
        allowed = getattr(self._session, "retrying", None)
        if allowed is not None and not allowed(error):  # a provider that bills its requests: see its retry_request
            return False
        wait = retry_wait(error, self._tries)
        self._tries += 1
        self._generation += 1  # an event the failed response would still send is stale
        generation = self._generation
        on_retry = getattr(self._listener, "on_retry", None)
        if on_retry is not None:
            self._notify(on_retry, wait, error)
        logger.info("Agent provider failed (%s), trying again in %.0f s", error.kind, wait)
        self._delay(wait, lambda: self._request_model(generation))
        return True

    def _ask_again(self) -> bool:
        """The turn asked again at once; what the refused response would still send is stale."""
        self._generation += 1
        generation = self._generation
        self._defer(lambda: self._request_model(generation))
        return True

    def _after_turn(self, generation: int, decision: TurnDecision) -> None:
        if decision.status == STATUS_RUN_TOOLS:
            self._defer(lambda: self._run_tools(generation, decision.calls))
        elif decision.status == STATUS_DONE:
            if self._steering_reason():
                self._defer(lambda: self._request_model(generation))
            else:
                self._finish(ChatOutcome(OUTCOME_DONE))
        else:
            self._finish(ChatOutcome(OUTCOME_STOPPED, reason=decision.reason, kept_steps=decision.kept))

    def _run_tools(self, generation: int, calls: Sequence[ToolCallPart], *, requested: bool = False) -> None:
        if not self._busy or generation != self._generation:
            return
        if self._history_layer and any(call.name == "processing_history" for call in calls):
            self._history_layer = ""
        offered = (self._executor.offer_called(calls, self._auto_offer)
                   if self._auto_offer is not None and not self._steering_reason() else {})
        # Typed now for the question of the turn; again by _run_one, for a tool use_tools or load_skill of this turn offers.
        # Their layers are read now too: « add the fresh Parcels, remove Parcels » is about the one there at this moment.
        calls = tuple(self._executor.pinned(self._executor.typed(call)) for call in calls)
        self._running_tools = True
        answers = []
        try:
            answered = {} if self._steering_reason() else self._confirm_together(calls)
            for position, call in enumerate(calls):
                if self._cancelled:
                    break
                reason = self._steering_reason()
                answer = (ToolResultPart(call.call_id, reason, is_error=True) if reason
                          else self._run_one(call, answered.get(position)))
                if call.name in offered and not answer.is_error:  # what use_tools would have said of it, once
                    answer = skill_noted(answer, offered.pop(call.name))
                answers.append(answer)
        finally:
            self._running_tools = False
        if self._cancelled:  # the calls that ran stay, with their results; the others are answered as not run
            self._interrupt(OUTCOME_CANCELLED, CAUSE_STOPPED, answers)
            return
        self._session.add_tool_results(answers)
        if requested and not self._context_update and any(answer.is_error for answer in answers):
            self._interrupt(OUTCOME_FAILED, CAUSE_FAILED,
                            error=ProviderError(ERROR_BAD_REQUEST, 'The requested skill could not be loaded.'))
            return
        self._defer(lambda: self._request_model(generation))

    def _confirm_together(self, calls: Sequence[ToolCallPart]) -> Dict[int, bool]:
        """One question for the calls of a turn the user is asked about, when there are several.

        ``{position in calls: yes}``, by position and not by call id: a server may give two calls the same id, and
        the answer to the listed ones then reached a call that was not listed (code, run without its dialog).
        Code, the other tools asked alone (``asked_alone``) and a run of a script the agent wrote are left out: each
        is read in a question of its own; so are the actions past ``MAX_ASKED_TOGETHER``, which the question would not
        list. Loading a connector is judged as the connector (``connector_gate``): it reaches outside, so it is always
        asked alone.
        A listener without ``confirm_many`` is asked call by call, as before.
        """
        asked = [(position, call) for position, call in enumerate(calls)
                 if self._executor.verdict(call, self._policy) == ASK
                 and not asked_alone(call.name, connector_gate(call) or self._executor.spec(call.name))
                 and not self._runs_agent_script(call)][:MAX_ASKED_TOGETHER]
        # One tick per action when the listener offers it (the thread asks Allow or Refuse of each):
        # None means it could not ask, and the grouped question below takes over; {} refuses everything.
        confirm_each = getattr(self._listener, "confirm_each", None)
        if len(asked) >= 2 and confirm_each is not None:
            try:
                each = confirm_each([call for _position, call in asked])
            except Exception:
                logger.exception("Agent confirmation failed")
                each = {}
            if each is not None:
                if not isinstance(each, dict):
                    each = {}
                return {position: each.get(index) is True for index, (position, _call) in enumerate(asked)}
        confirm_many = getattr(self._listener, "confirm_many", None)
        if len(asked) < 2 or confirm_many is None:
            return {}
        try:
            yes = bool(confirm_many([call for _position, call in asked]))
        except Exception:
            logger.exception("Agent confirmation failed")
            yes = False
        return {position: yes for position, _call in asked}

    def _runs_agent_script(self, call: ToolCallPart) -> bool:
        """A run of a script the agent wrote: its question says so, so it is asked alone (core/agent/permissions.py)."""
        check = getattr(self._policy, "runs_agent_script", None)
        return bool(check is not None and check(call.name, call.arguments))

    def _run_one(self, call: ToolCallPart, answered: Optional[bool] = None) -> ToolResultPart:
        generation = self._generation
        asked, call = call, self._executor.pinned(self._executor.typed(call))  # before anything reads it: what is judged runs
        if answered and asked.written and call.written and call.arguments != asked.arguments:
            answered = None  # a call before this one gave the name to another layer: the yes was not for that one
        verdict = self._executor.verdict(call, self._policy)
        if verdict in (REFUSE, PROTECTED, TURNED_OFF):
            return self._executor.refused(call, self._policy)
        if answered and self._runs_agent_script(call):
            # A script the agent wrote, installed since the question for several actions (Install clicked while it
            # waited): that yes did not show what it is, so it is asked alone, in its own words.
            answered = None
        # A No given on the card of the batch stays a No: "allow the rest of this request", answered since on the card
        # of another call, turns the verdict of this one into RUN, and its answer was then never read (5.1.4).
        delegates = call.name == FILTER_AND_EXPORT_ZIP
        # A combined delivery uses each action's own card. An explicit Ask rule on the combined tool also applies.
        ask = verdict == ASK and (not delegates or self._policy.rules.get(call.name) == RULE_ASK)
        if ask and answered is None:
            answered = self._confirmed_as_it_runs(call)
        if self._cancelled or generation != self._generation:
            return ToolResultPart(call.call_id, NOT_RUN, is_error=True)
        reason = self._steering_reason()
        if reason:
            return ToolResultPart(call.call_id, reason, is_error=True)
        if answered is False:
            refuse = getattr(self._policy, "refuse", None)
            if refuse is not None:
                refuse(call.name, call.arguments)
            return self._executor.declined(call, self._policy)
        if answered:
            accept = getattr(self._policy, "accept", None)
            if accept is not None:
                accept(call.name, call.arguments)
        verdict_now = self._executor.verdict(call, self._policy)
        if verdict_now in (REFUSE, PROTECTED, TURNED_OFF):
            return self._executor.refused(call, self._policy)
        if delegates:
            return self._executor.execute(call, handler=lambda args: filtered_zip(call.call_id, args, self._run_one))
        spec = self._executor.spec(call.name)
        began = spec is not None and not spec.read_only and not spec.manages_history
        if began:
            try:
                self._checkpoint.begin(call)
            except Exception:
                logger.exception("Agent undo point failed")
                return ToolResultPart(call.call_id, NO_UNDO_POINT, is_error=True)
        self._notify(self._listener.on_tool_start, call)
        stale = self._cancelled or generation != self._generation
        reason = NOT_RUN if stale else self._steering_reason()
        if reason:
            # Stopped or steered while the card appeared: the undo point begun is closed all the same, or the layers
            # loaded from now on (the user's) would be taken as the turn's and removed by its undo (audit L13).
            result = ToolResultPart(call.call_id, reason, is_error=True)
            if began:
                self._end_call(call, result)
            return result
        started = time.monotonic()
        result = self._executor.execute(call)
        spent = (time.monotonic() - started) * 1000
        if spent >= SLOW_TOOL_MS:
            logger.info(f"⏱ agent {call.name}: {spent:.0f} ms" + (" (failed)" if result.is_error else ""))
        if began:
            self._end_call(call, result)
        gate = connector_gate(call) if verdict == ASK else None
        if gate is not None and not result.is_error and generation == self._generation and not self._cancelled:
            # Granted once loaded only: a connector that did not answer keeps nothing, and is asked again. Nor when
            # the conversation ended while it loaded: the policy outlives it, and the yes would go to the next one.
            self._policy.grant(gate.name)
        self._notify(self._listener.on_tool_end, call, result)
        return result

    def _end_call(self, call: ToolCallPart, result: ToolResultPart) -> None:
        """Close the step ``begin`` opened for ``call``: what the user does next is not the turn's."""
        end = getattr(self._checkpoint, "end", None)  # optional
        end_call = getattr(self._checkpoint, 'end_call', None)
        if end_call is None and end is None:
            return
        try:
            end_call(call, result) if end_call is not None else end()
        except Exception:
            logger.exception("Agent undo point could not close its step")

    def _confirmed_as_it_runs(self, call: ToolCallPart) -> bool:
        """The answer to the question of ``call``, asked again when it turned into a run of a script the agent wrote
        while it waited (Install clicked meanwhile): that yes was given to a question without its warning."""
        before = self._runs_agent_script(call)
        yes = self._confirmed(call)
        if yes and not self._steering_reason() and not before and self._runs_agent_script(call):
            yes = self._confirmed(call)
        return yes

    def _confirmed(self, call: ToolCallPart) -> bool:
        try:
            return bool(self._listener.confirm(call))
        except Exception:
            logger.exception("Agent confirmation failed")
            return False

    def _interrupt(self, status: str, cause: str, ran: Sequence[ToolResultPart] = (),
                   error: Optional[ProviderError] = None) -> None:
        """End a request before its end: what it ran stays in the conversation (``interrupt_request``)."""
        # A request the server refuses for what it holds would be refused again with every later one: forgotten.
        kept = self._session.interrupt_request(cause, ran, forget=error is not None and error.about_content)
        lightened = False
        if error is not None and error.short_of_units:  # kept or forgotten, the next request carries what came before
            lightened = self._session.shorten() is True
        elif kept and error is not None and error.status == 413:
            self._session.shorten()
        self._finish(ChatOutcome(status, error=error, kept_steps=kept, lightened=lightened,
                                 unsent=error is not None and not self._reached))

    def _finish(self, outcome: ChatOutcome) -> None:
        """End the request. With a checkpoint that settles (``Checkpoint.settle``), what its turn owes runs first and
        the request stays busy until it is over (the passes of the panels its calls asked, which waited for its end:
        decision of Simon of 24/12/2026); then the turn is recorded with it, and the listener told."""
        if self._settling is not None:
            return  # already ended, waiting for what its turn owes
        pending, self._pushed = tuple(self._pushed), []
        self._context_update = ""
        self._handle = None
        self._generation += 1
        # Optional, read on its class: a stand-in that makes up any attribute (a MagicMock) has none
        # A request stopped ends at once, the plugin unloaded among them: its passes start after its record
        if outcome.status == OUTCOME_CANCELLED or not callable(getattr(type(self._checkpoint), "settle", None)):
            self._close(outcome, pending)
            return
        over = []

        def close():
            if not over:  # once: called by the checkpoint, or by a Stop meanwhile
                over.append(True)
                self._settling = None
                self._close(outcome, pending)
        self._settling = close
        try:
            self._checkpoint.settle(close)
        except Exception:
            logger.exception("Agent: what the turn owes was not waited for")
            close()
        if self._settling is close and callable(getattr(type(self._listener), "on_settling", None)):
            self._notify(self._listener.on_settling)

    def _close(self, outcome: ChatOutcome, pending: Tuple[str, ...]) -> None:
        self._busy = False
        try:
            changed = tuple(self._checkpoint.commit())
        except Exception:
            logger.exception("Agent undo point could not be closed")
            changed = ()
        self._notify(self._listener.on_finished, replace(outcome, changed_layers=changed, pending_messages=pending))
