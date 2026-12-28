# -*- coding: utf-8 -*-
"""Runs a tool call of the model: validated first, and always answered."""
from __future__ import annotations

import importlib.util
import json
import logging
import time
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from . import served
from .families import SKILL_NOTE
from .json_schema import coerced, validate
from .mcp_client import PREFIX as CONNECTOR_TOOL_PREFIX
from .messages import ToolCallPart, ToolResultPart
from .permissions import ADVISOR_REFUSAL, ASK, CONNECTOR_DECLINED, PROTECTED, REFUSE, RUN, TURNED_OFF, PermissionPolicy
from .skills import CONNECTOR_PREFIX, MAX_BODY
from .tool_catalog import LOAD_SKILL, MAX_USE_TOOLS, ToolSpec, alias_conflicts

logger = logging.getLogger("FilterMate.agent")

Handler = Callable[[Dict[str, Any]], Any]

MAX_RESULT_CHARS = 8_000  # lot 3 of the token diet (20,000 before): the truncated mark says how to ask the rest
MAX_SKILL_RESULT_CHARS = 20_000  # a valid 9,000-character skill must fit, including JSON escaping and provenance
MAX_ALGORITHM_RESULT_CHARS = 20_000  # parameter descriptions cannot be requested in pages
DECLINED = "The user declined this action. Nothing was done; do not try again unless they ask."
# A tool of a connector the conversation has not loaded (the model remembers it from an earlier one, or guesses).
# A tool of the index not added yet (core/agent/families.py, token diet lot 1).
HELD = '{} is not offered yet: call use_tools with "{}" first'
NOT_LOADED = ("{} is a tool of an external connector that is not loaded in this conversation: call load_skill with "
              "its connector-… entry first (its list says which), then call it again.")
# Invalid arguments of a tool offered since the last request (by the call itself, use_tools or load_skill of the same
# turn): the model guessed them, it had never been sent the schema (2026-11-30: sample_features with "limit": "5"). The
# names, types and values only: the next request describes the tool, and the descriptions are references by then.
UNSEEN_SCHEMA = " ({} was not described to you before this call; its input schema: {})"


class ToolFailure(Exception):
    """A failure whose message is meant for the model (layer not found, rejected filter, QGIS busy)."""


@dataclass(frozen=True)
class WithImages:
    """What a handler answers when images go with it: ``answer`` as JSON, ``images`` as ``(mime type, base64)``."""

    answer: Any
    images: Tuple[Tuple[str, str], ...] = ()


def _problems(call: ToolCallPart, tool: ToolSpec) -> List[str]:
    """What is wrong with the arguments of ``call``: one argument given under two names that disagree, then what
    the schema of ``tool`` refuses."""
    return alias_conflicts(call.name, call.arguments) + validate(call.arguments, tool.input_schema)


def _with_defaults(arguments: Dict[str, Any], schema: Dict[str, Any]) -> Dict[str, Any]:
    filled = dict(arguments)
    for name, definition in schema.get("properties", {}).items():
        if name not in filled and "default" in definition:
            filled[name] = definition["default"]
    return filled


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _fewer_rows(value: Any, limit: int) -> Optional[str]:
    """A long list of a result loses its last rows, whole, and says how many: the rest stays valid JSON."""
    if not isinstance(value, dict):
        return None
    lists = [key for key, item in value.items() if isinstance(item, list) and len(item) > 1]
    if not lists:
        return None
    key = max(lists, key=lambda name: len(_dumps(value[name])))
    rows = value[key]
    low, high = 0, len(rows) - 1  # the most rows that fit, at least none
    best = None
    while low <= high:
        middle = (low + high) // 2
        text = _dumps({**value, key: rows[:middle], f"{key}_omitted": len(rows) - middle,
                       "note": f"{len(rows) - middle} of {len(rows)} {key} left out: ask for fewer (filters, limit)."})
        if len(text) <= limit:
            best, low = text, middle + 1
        else:
            high = middle - 1
    return best


ESTIMATES_DEPTH = 32  # levels of a result looked into for a count; a count is never deeper than a few


def _estimates_said(value: Any, depth: int = 0) -> Any:
    """``value`` with ``"<key>_estimated": true`` next to each count PostgreSQL only estimates (``Estimate`` of
    adapters/qgis/feature_count.py: an int with ``estimated``, the ``reltuples`` of a table opened with estimated
    metadata, without a filter), which JSON writes as a plain number (decision of Simon of 23/12/2026: « ≈ »). Only
    beside a key that names a count (``…count``): not in a dict whose keys are names of layers, where it would be one
    more layer; never over a key already there. ``value`` itself, not a copy, when it holds no such count."""
    if depth > ESTIMATES_DEPTH:
        return value
    if isinstance(value, dict):
        said, changed = {}, False
        for key, item in value.items():
            said[key] = _estimates_said(item, depth + 1)
            changed = changed or said[key] is not item
            mark = f"{key}_estimated" if isinstance(key, str) and key.endswith("count") else None
            if mark is not None and getattr(item, "estimated", False) is True and mark not in value:
                said[mark], changed = True, True
        return said if changed else value
    if isinstance(value, (list, tuple)):
        items = [_estimates_said(item, depth + 1) for item in value]
        return items if any(new is not old for new, old in zip(items, value)) else value
    return value


@lru_cache(maxsize=None)
def _mask_for_model() -> Callable[[str], str]:
    """``redaction.mask_for_model``: the one masking of what an error says to the model."""
    try:
        from ...infrastructure.logging.redaction import mask_for_model
    except (ImportError, ValueError):  # loaded as core.agent or agent, outside the plugin package (tests, scripts)
        # The file alone (standard library): the package infrastructure needs Qt.
        path = Path(__file__).resolve().parents[2] / "infrastructure" / "logging" / "redaction.py"
        spec = importlib.util.spec_from_file_location("filtermate_redaction", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.mask_for_model
    return mask_for_model


def bounded_json(value: Any, limit: int = MAX_RESULT_CHARS) -> str:
    """``value`` as JSON text; a long answer is cut and says so, it never fills the conversation. A number PostgreSQL
    only estimates is said so (``_estimates_said``)."""
    value = _estimates_said(value)
    text = _dumps(value)
    if len(text) <= limit:
        return text
    fewer = _fewer_rows(value, limit)
    if fewer is not None:
        return fewer
    # Half: the quotes of the JSON text are escaped when it is quoted again.
    return json.dumps({"truncated": True, "total_characters": len(text), "start_of_result": text[:limit // 2]},
                      ensure_ascii=False)


def skill_noted(result: ToolResultPart, skills: Sequence[str]) -> ToolResultPart:
    """``result`` of the first call that ran of a tool its call offered (``ToolExecutor.offer_called``), with what
    use_tools answers when it adds a tool: the skills that bring it and ``SKILL_NOTE`` (their rules are not in the
    index). ``result`` itself for an error, no skill, or an answer that is not a JSON object."""
    if result.is_error or not skills:
        return result
    try:
        answer = json.loads(result.content)
    except ValueError:
        return result
    if not isinstance(answer, dict):
        return result
    answer["how_to_use_it"] = {"skills": list(skills), "note": SKILL_NOTE}
    return replace(result, content=_dumps(answer))


def connector_gate(call: ToolCallPart) -> Optional[ToolSpec]:
    """What the policy judges for a call of load_skill that loads a connector: the connector itself, under its own
    name, so a yes or a no holds for that connector alone. None for any other call."""
    name = call.arguments.get("name") if call.name == LOAD_SKILL and isinstance(call.arguments, dict) else None
    if not isinstance(name, str) or not name.startswith(CONNECTOR_PREFIX):
        return None
    return ToolSpec(name=name, description="Connect an external connector and offer its tools.", open_world=True)


# How long what was read of a call (why it fails for sure) is trusted: the questions the engine asks about one call
# come within a moment of each other; a call that waited for an answer is read again.
READ_VALID_SECONDS = 5.0


class ToolExecutor:
    """Calls the handler of each tool, whatever the model sent."""

    def __init__(self, tools: Sequence[ToolSpec], handlers: Mapping[str, Handler],
                 checks: Optional[Callable[[ToolCallPart], str]] = None,
                 pin: Optional[Callable[[str, Dict[str, Any], Optional[Dict[str, Any]]], Dict[str, Any]]] = None) -> None:
        """``checks``: a function that says why a call is certain to fail ("" when it may work), read without changing
        anything: such a call is never asked about (the user would say yes to a failure), and ``execute`` answers the
        reason at once. It answers the same for the same call until the call ran (one reading, however many questions
        the engine asks about it).

        ``pin``: ``(tool, arguments, fixed before)`` to the arguments with the layers of the call fixed (``pinned``), or the
        same ones."""
        self._tools = {tool.name: tool for tool in tools}
        self._checks = checks
        self._pin = pin
        self._read: Dict[Tuple[str, str], Tuple[float, str]] = {}
        self._handlers = dict(handlers)
        self._held: Dict[str, Tuple[str, ...]] = {}
        self._skills: Dict[str, Tuple[str, ...]] = {}  # the skills of every tool held once, for a tool held again
        self._unseen: Set[str] = set()  # offered since the last request: the model has not been sent their schema

    def offer(self, tools: Sequence[ToolSpec], handlers: Optional[Mapping[str, Handler]] = None) -> None:
        """Tools run from now on: a family of tools once its skill is loaded (its handlers were given already), or
        the tools of a connector once loaded, with ``handlers``. A handler given already is never replaced."""
        for name, handler in (handlers or {}).items():
            self._handlers.setdefault(name, handler)
        for tool in tools:
            if tool.name not in self._tools:
                self._unseen.add(tool.name)
            self._tools.setdefault(tool.name, tool)
            self._held.pop(tool.name, None)

    def offer_called(self, calls: Sequence[ToolCallPart], auto_offer: Callable[[str], bool]) -> Dict[str, Tuple[str, ...]]:
        """Offer the tools held for the token diet that ``calls`` name, before any of them runs: the call asks for its
        tool, as use_tools would, and as many in one turn (``MAX_USE_TOOLS``; a call past them keeps its answer "call
        use_tools first"). 2026-11-30: five to seven failed lines a conversation, each called again at once.

        ``auto_offer`` offers one, True when it did; it says no to a tool turned off, and while use_tools is set to ask.
        An offered call then goes the way of any other, from the start: its verdict (the mode, the rules, the protected
        layers), its card, its arguments checked. Returns the skills that bring each tool offered, for ``skill_noted``."""
        offered: Dict[str, Tuple[str, ...]] = {}
        names = [name for name in dict.fromkeys(call.name for call in calls) if name in self._held][:MAX_USE_TOOLS]
        for name in names:
            skills = self._held[name]
            if auto_offer(name) and name not in self._held:
                offered[name] = skills
        return offered

    def sent(self) -> None:
        """A request leaves with every tool offered so far: the model knows their schemas from now on."""
        self._unseen.clear()

    def typed(self, call: ToolCallPart) -> ToolCallPart:
        """``call`` with the texts its schema expects as an array or a number made one (``json_schema.coerced``):
        ``"limit": "5"`` is 5. ``call`` itself when nothing changes, or its tool is not offered.

        Made before anything reads the call (the policy, the protected layers, the cards, the undo point), as the
        aliases are (``tool_catalog.ARGUMENT_ALIASES``): what is judged is what runs."""
        tool = self._tools.get(call.name)
        if tool is None or call.parse_error or not isinstance(call.arguments, dict):
            return call
        arguments = coerced(call.arguments, tool.input_schema)
        return call if arguments is call.arguments else replace(call, arguments=arguments)

    def pinned(self, call: ToolCallPart) -> ToolCallPart:
        """``call`` with each layer it would remove, empty or write named by its id, where the model gave a name: the layer
        the question names, the one a yes was given for and the one the tool takes are then the same (2026-12-25: two
        layers of one name, or a layer that takes the name while the question waits).

        Asked again of a call fixed before, when it runs: the same layer while it is there under that name, whatever other
        layer has it too; else (a call before it removed or renamed it) the one that has the name now. A call its schema
        refuses is left as it is, to be refused."""
        tool = self._tools.get(call.name)
        if self._pin is None or tool is None or call.parse_error or not isinstance(call.arguments, dict):
            return call
        names = call.written or call.arguments
        try:
            if call.written is None and _problems(call, tool):
                return call
            arguments = self._pin(call.name, names, call.arguments if call.written else None)
        except Exception:  # the names of the model then: the tool takes the layer it finds
            logger.exception("Agent tool %s: its layers could not be fixed", call.name)
            return call
        if arguments == call.arguments:
            return call
        return replace(call, arguments=arguments, written=None if arguments is names else names)

    def hold(self, names) -> None:
        """Tools offered later, with the skill of their task: a call of one says so instead of "unknown". ``names``
        maps each tool to the skills that bring it (``families.bringing``), which that answer names."""
        self._held = {name: tuple(names[name]) if isinstance(names, dict) else () for name in names}
        self._skills.update(self._held)

    def withdraw(self, names: Sequence[str]) -> None:
        """Tools no longer offered (taken out of the request at a compaction): held again, with their skills."""
        for name in names:
            self._tools.pop(name, None)
            self._held[name] = self._skills.get(name, ())

    def is_held(self, name: str) -> bool:
        """A call the model may make valid by loading its tools first (held for the token diet)."""
        return name in self._held

    def spec(self, name: str) -> Optional[ToolSpec]:
        return self._tools.get(name)

    def needs_confirmation(self, call: ToolCallPart) -> bool:
        """At the usual level (``standard``), without the rules of the Tools tab: what the bench is asked to confirm."""
        return self.verdict(call, PermissionPolicy()) == ASK

    def verdict(self, call: ToolCallPart, policy: PermissionPolicy) -> str:
        """``RUN``, ``ASK`` or ``REFUSE`` under ``policy``. An invalid call runs: it only answers its mistake, and
        nobody is asked to confirm, or told they may not, what would not run anyway."""
        tool = self._tools.get(call.name)
        if tool is None and policy.turned_off(call.name):
            return TURNED_OFF  # left out of the tools offered, and still called: say why, not "unknown"
        if tool is None or call.parse_error or _problems(call, tool):
            return RUN  # a connector out of the list of load_skill too: it answers its mistake
        gate = connector_gate(call)
        if gate is not None:
            return policy.verdict(gate, call.arguments)
        if policy.protection_refusal(call.name, call.arguments):
            return PROTECTED
        verdict = policy.verdict(tool, call.arguments)
        if verdict == ASK and self.certain_failure(call):
            return RUN  # nothing to decide: it runs to answer why it cannot be done
        return verdict

    def certain_failure(self, call: ToolCallPart) -> str:
        """Why ``call`` is certain to fail, "" when it may work or nothing can be told without running it."""
        if self._checks is None or call.parse_error:
            return ""
        key = (call.call_id, json.dumps(call.arguments, sort_keys=True, default=str))
        now = time.monotonic()
        read = self._read.get(key)
        if read is None or now - read[0] > READ_VALID_SECONDS:  # a reading older than that is made again: the user
            try:  # may have answered a card, the project may have changed meanwhile
                reason = str(self._checks(call) or "")
            except Exception:  # a reading that fails says nothing: the call goes its way
                logger.exception("Agent tool %s: its failure could not be told beforehand", call.name)
                reason = ""
            read = self._read[key] = (time.monotonic(), reason)
        return read[1]

    @staticmethod
    def declined(call: ToolCallPart, policy: Optional[PermissionPolicy] = None) -> ToolResultPart:
        """The user said no. To a connector, with ``policy``: it is refused without a question for the rest of the
        conversation, and the model is told not to ask again."""
        gate = connector_gate(call) if policy is not None else None
        if gate is None:
            return ToolResultPart(call.call_id, DECLINED, is_error=True)
        policy.decline(gate.name)
        return ToolResultPart(call.call_id, CONNECTOR_DECLINED.format(repr(gate.name)), is_error=True)

    @staticmethod
    def refused(call: ToolCallPart, policy: Optional[PermissionPolicy] = None) -> ToolResultPart:
        """Not run, because of a connector declined, a layer the user protected, a tool turned off, or the level of
        autonomy."""
        if policy is None:
            return ToolResultPart(call.call_id, ADVISOR_REFUSAL, is_error=True)
        gate = connector_gate(call)
        # A connector is refused only once declined; load_skill itself may be turned off (Tools tab), and says so.
        refused_as_connector = gate is not None and policy.verdict(gate, call.arguments) == REFUSE
        name = gate.name if refused_as_connector else call.name
        return ToolResultPart(call.call_id, policy.refusal_text(name, call.arguments), is_error=True)

    def execute(self, call: ToolCallPart, *, handler: Optional[Handler] = None) -> ToolResultPart:
        """Result of ``call``; never raises, a model reads its mistakes and corrects them."""
        def failure(message: str) -> ToolResultPart:
            return ToolResultPart(call.call_id, message, is_error=True)

        tool = self._tools.get(call.name)
        if handler is None:
            handler = self._handlers.get(call.name)
        if tool is None and call.name in self._held:
            # The skills by name: the list of load_skill does not say which tool comes with which (2026-11-13).
            skills = " or ".join(f'"{name}"' for name in self._held[call.name])
            return failure(HELD.format(call.name, call.name) + (f", or load_skill with {skills}" if skills else "")
                           + f", then call {call.name} again.")
        if tool is None and call.name.startswith(CONNECTOR_TOOL_PREFIX):
            return failure(NOT_LOADED.format(call.name))
        if tool is None or handler is None:
            return failure(f"Unknown tool {call.name!r}.")
        if call.parse_error:
            return failure(f"The arguments were not valid JSON: {call.parse_error}")
        problems = _problems(call, tool)
        if problems:
            text = "Invalid arguments: " + "; ".join(problems)
            if call.name in self._unseen:  # once a request: a second call of the turn has the first answer to read
                unseen = UNSEEN_SCHEMA.format(call.name, _dumps(served.undescribed(tool.input_schema)))
                if len(text) + len(unseen) <= MAX_RESULT_CHARS:
                    text += unseen
                    self._unseen.discard(call.name)
            return failure(text[:MAX_RESULT_CHARS])
        certain = self.certain_failure(call)
        self._read.clear()  # the call runs now (or is answered): what was read for it is not read again
        if certain:
            return failure(_mask_for_model()(certain))
        try:
            value = handler(_with_defaults(call.arguments, tool.input_schema))
            if isinstance(value, WithImages):
                return ToolResultPart(call.call_id, bounded_json(value.answer), images=tuple(value.images))
            limit = MAX_ALGORITHM_RESULT_CHARS if call.name == "describe_algorithm" else MAX_RESULT_CHARS
            if (call.name == LOAD_SKILL and not str(call.arguments.get("name", "")).startswith(CONNECTOR_PREFIX)
                    and isinstance(value, dict) and isinstance(value.get("instructions"), str)
                    and len(value["instructions"]) <= MAX_BODY + 1000):
                limit = MAX_SKILL_RESULT_CHARS
            return ToolResultPart(call.call_id, bounded_json(value, limit))
        except ToolFailure as exc:
            return failure(_mask_for_model()(str(exc)))
        except Exception:  # the text of an unexpected exception may hold paths or SQL: it stays in the log
            logger.exception("Agent tool %s failed", call.name)
            return failure("Unexpected error in QGIS: see the FilterMate log.")
