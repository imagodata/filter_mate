# -*- coding: utf-8 -*-
"""A click on the network mark at rest: the agent looks at the map, then proposes (5.1.4).

A small conversation of its own (``core/agent/look_turn.py``), run by a second ``ChatEngine`` beside the one of the chat:
its instructions, its reads and its one tool apart, the rules of the Answer mode whatever mode the user picked (nothing
changes, no card of permission), and nothing of it enters the conversation of the chat nor its transcript. The chat
engine is not touched: this turn does not offer the tools or skills the first request of the chat is offered, and takes no
part in what the chat sends. What it proposes comes out as the buttons the thread already has for the proposals of the
map (``panel.add_note`` and ``panel.add_link``).
"""
from __future__ import annotations

import logging
from typing import List, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QTimer

from ...adapters.agent.qt_transport import QtTransport
from ...adapters.agent.project_notes_store import read_notes
from ...core.agent import look_turn
from ...core.agent.chat_engine import OUTCOME_CANCELLED, OUTCOME_FAILED, ChatEngine, ChatOutcome
from ...core.agent.messages import ERROR_AUTH, ToolCallPart, ToolResultPart
from ...core.agent.permissions import PermissionPolicy
from ...core.agent.postures import RESPOND, posture_level
from ...core.agent.project_summary import project_summary
from ...core.agent.project_notes import notes_block
from ...core.agent.request_kind import SUGGESTIONS
from ...core.agent.session import AgentLimits, AgentSession
from ...core.agent.tool_catalog import chat_tools
from ...core.agent.tool_executor import ToolExecutor
from .agent_error_texts import ACCOUNT_TAB, SETTINGS

logger = logging.getLogger("FilterMate.agent")
MAX_LOOK_TURNS = 6  # model turns of the look: a view, a read, the proposals, an answer


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentChat", text)


class _NoUndoPoint:
    """The turn changes nothing: nothing to remember before a change, nothing changed to report."""

    def begin(self, call=None) -> None:  # noqa: D401 - the Checkpoint protocol
        return None

    def commit(self):
        return ()


class LookTurn:
    """The turn, started by the chat controller (``host``) and told its end by its engine."""

    def __init__(self, host) -> None:
        self._host = host
        self._engine: Optional[ChatEngine] = None
        self._renewing = None  # the click whose account session is being read or renewed: nothing has left yet
        self._proposed: List[dict] = []
        self._seen_proposals = False
        self._generation = None
        self._running_generation = None
        self._recent: List[Tuple[str, str]] = []
        self._round = 0

    @property
    def busy(self) -> bool:
        return self._engine is not None or self._renewing is not None

    @property
    def recent(self) -> Tuple[Tuple[str, str], ...]:
        """Suggestions belong to the conversation and project they were shown in."""
        generation = self._host._memory_generation
        if generation != self._generation:
            self._generation, self._recent, self._round = generation, [], 0
        return tuple(self._recent)

    def remember(self, pairs) -> None:
        self._recent = [*self.recent, *pairs][-look_turn.MAX_RECENT_ACTIONS:]

    def _context(self, read, values) -> str:
        """Read context without consuming the chat's deltas, pending outcomes or recap."""
        host = self._host
        recent = self.recent
        parts = [look_turn.look_context(host._transcript, recent, values.send_values, self._round)]
        try:
            parts.append(notes_block(read_notes()[-8:]))
        except Exception:
            logger.debug("Agent: project notes not read for suggestions", exc_info=True)
        parts.append(host._memory_part(read, query=host._last_request))
        parts.append("Current user mode: {}. Enabled data sources: {}.".format(
            host._posture, ", ".join(values.enabled_sources) or "none"))
        return "\n\n".join(part for part in parts if part)

    # -- what the turn has -----------------------------------------------------------------------------------------

    def _tools(self, values, handlers) -> Tuple[list, dict, bool]:
        """The reads of the turn that the settings leave on (a tool turned off in the settings stays off), ``view_map``
        when the settings share what an image shows (every model of FilterMate Cloud reads one), and
        ``propose_actions``."""
        by_name = {tool.name: tool for tool in chat_tools()}
        names = list(look_turn.LOOK_TOOLS)
        with_image = bool(values.send_values and look_turn.VIEW_MAP in handlers)
        if with_image:
            names.insert(0, look_turn.VIEW_MAP)
        picked = [name for name in names if name in by_name and name in handlers
                  and values.rules.get(name) != "never"]
        specs = [by_name[name] for name in picked]
        wired = {name: handlers[name] for name in picked}
        with_image = with_image and look_turn.VIEW_MAP in picked
        specs.append(look_turn.propose_tool())
        wired[look_turn.PROPOSE_ACTIONS] = self._take_proposals
        return specs, wired, with_image

    def _take_proposals(self, arguments) -> dict:
        """propose_actions: kept for the end of the turn; the plugin turns them into buttons, none is run."""
        actions = arguments.get("actions") if isinstance(arguments, dict) else None
        self._proposed = list(actions or [])
        self._seen_proposals = True
        return {"shown": len(self._proposed), "note": "Shown to the user. Write nothing more."}

    # -- start and stop ----------------------------------------------------------------------------------------------

    def start(self, values, language: str = "") -> bool:
        """Begin the turn; False when it cannot (the chat then does nothing, and the menu opens). True too when the
        click got its answer another way: why the session could not be renewed is said, or the turn was stopped
        meanwhile (``busy`` tells a turn that runs)."""
        if self.busy:
            return False
        started = False
        try:
            started = self._begin(values, language)
        except Exception:  # nothing may leave the panel busy, nor reach the user as an error of Python
            logger.exception("Agent: the look at the map could not start")
        if not started and self.busy:
            self._end()
        return started

    def _show_working(self) -> None:
        panel = self._host.panel
        panel.show_thread()
        panel.set_running_posture(RESPOND)
        panel.set_working(True)
        panel.set_status(_tr("Looking at the map") + "\u2026")
        self._host._set_activity("reading")

    def _begin(self, values, language: str) -> bool:
        host = self._host
        from ...adapters.agent.cloud_account import access_token_source, refreshed_secret
        from ...adapters.agent.settings import KeyStoreError, load_settings, provider_config, read_key
        from ...core.agent.providers import create_provider
        from ...filtermate_api.agent_tools import build_handlers
        turn, refused = None, ""
        try:
            key = read_key(values.authcfg) if values.has_key else ""
            if not key:
                return False
            # The session lives a few minutes: renewed here as before a request of the chat, it waits for the network in
            # an event loop. ``busy`` and the panel say from now on that a request runs: a second click, a message or
            # a recipe starts nothing beside it, and Stop is there.
            self._renewing = turn = object()
            self._show_working()
            provider = create_provider(provider_config(values, refreshed_secret(values, key)))
            provider.set_access_token_source(access_token_source(values))
        except (KeyStoreError, ValueError) as exc:
            refused = str(exc)
        if self._renewing is not turn:  # stopped, or its project closed, meanwhile: the panel may be gone too
            return True
        if refused:  # the session is over, or the service is silent: said as the chat says it
            if self.busy:
                self._end()
            host._say(refused, error=True, offer_settings=ACCOUNT_TAB)
            return True
        if load_settings() != values:  # saved meanwhile: what they share, and the model, may not be the same
            self._end()
            return True
        read = host._read_project()
        summary = project_summary(*read) if read is not None else ""
        if not summary or not read[0]:  # nothing on the map: there is nothing to look at
            return False
        context = "\n\n".join((summary, self._context(read, values)))
        self._round += 1
        # The reads only, made here: the handlers of the chat are not asked for (building them sets what the chat's own
        # conversation was built with: the local copy, the sources its policy recognizes).
        handlers = build_handlers(host._accessor(), host._agent_export_root, share_values=values.send_values)
        handlers[look_turn.VIEW_MAP] = host._view_map_tool
        specs, wired, with_image = self._tools(values, handlers)
        policy = PermissionPolicy(posture_level(RESPOND), protector=host._protection, rules=values.rules)
        policy.set_posture(RESPOND)  # the rules of the Answer mode for this turn: the mode of the user is not touched
        session = AgentSession(provider, specs, look_turn.look_prompt(language, with_image),
                               AgentLimits(max_model_turns=MAX_LOOK_TURNS, warn_turns_left=1), kind=SUGGESTIONS)
        session.other_units = bool(read[2].get("project_units"))
        executor = ToolExecutor(specs, host._chat_owned(wired))
        self._proposed, self._seen_proposals = [], False
        engine = ChatEngine(session, executor, QtTransport(host), self, _NoUndoPoint(),
                            defer=lambda step: QTimer.singleShot(0, step), policy=policy,
                            delay=lambda seconds, step: QTimer.singleShot(int(seconds * 1000), host._again(step)))
        self._engine, self._renewing = engine, None
        self._running_generation = host._memory_generation
        # What the click costs: a short exchange with the model, the state of the project with it, an image when the
        # tool is there.
        return bool(engine.send(look_turn.LOOK_MESSAGE, context, preload=()))  # no skill is pre-offered to this turn

    def cancel(self) -> None:
        """Stop the turn (the Stop button, a project closing): nothing is shown of it.

        A renewal under way goes to its end (a few seconds): cut, the service may have spent the key that renews the
        session, and the user would have to sign in again. Nothing is sent after it."""
        engine = self._engine
        if engine is not None:
            engine.cancel()
        elif self._renewing is not None:
            try:
                self._end()
            except RuntimeError:  # the panel is gone
                pass

    def _unloaded(self) -> bool:
        """The plugin was turned off while a read of the turn waited: its panel is gone."""
        return getattr(self._host, "_unloaded", False) is True

    def _end(self) -> None:
        self._engine = self._renewing = None
        host = self._host
        if self._unloaded():
            return
        host.panel.set_working(False)
        host.panel.clear_steps()
        host.panel.set_status("")
        host._set_activity("complete")
        host._look_ended()

    # -- ChatListener: what the engine tells ------------------------------------------------------------------------

    def on_text(self, text: str) -> None:  # the model's words are not shown: only its proposals are
        return None

    def on_tool_start(self, call: ToolCallPart) -> None:
        if call.name == look_turn.PROPOSE_ACTIONS or self._unloaded():
            return
        host = self._host
        label = host.describe_call(call)
        host.panel.set_status(_tr("Looking at the map") + "…")
        host.panel.add_step(label)

    def on_tool_end(self, call: ToolCallPart, result: ToolResultPart) -> None:
        if call.name != look_turn.PROPOSE_ACTIONS and not self._unloaded():
            self._host.panel.finish_steps(not result.is_error)

    def confirm(self, call: ToolCallPart) -> bool:
        return False  # the turn asks nothing and changes nothing: a call that would need a yes is refused

    def on_retry(self, seconds: float, error) -> None:
        self._host.count_down(error, max(1, round(seconds)))

    def on_finished(self, outcome: ChatOutcome) -> None:
        host = self._host
        generation = self._running_generation
        request_id = getattr(getattr(self._engine, "session", None), "request_id", "")
        self._end()
        if generation == host._memory_generation and getattr(outcome.error, "kind", "") != ERROR_AUTH:
            host.read_cost(request_id)
        if outcome.status == OUTCOME_CANCELLED or generation != host._memory_generation:
            return
        if outcome.status == OUTCOME_FAILED and outcome.error is not None:
            words = host._error_words(outcome.error)
            host.panel.show_error(words.title, words.advice or "", words.tab if words.action == SETTINGS else False)
            host._set_activity("error")
            return
        host._show_look_proposals(self._proposed)  # a turn that proposed nothing says so
