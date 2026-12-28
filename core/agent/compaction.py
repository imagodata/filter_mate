# -*- coding: utf-8 -*-
"""A long conversation made shorter: its oldest requests become a few lines of text.

Each request of the user sends the whole conversation again. Past a budget, the oldest exchanges (a request of the
user and every turn and tool result after it) are dropped, whole, and replaced by a summary written here, without
asking a model: what was asked, what changed the project, how the answer ended. A cut falls only before a request of
the user, so no tool call is ever left without its result. The summary goes at the start of the first request kept:
roles keep alternating, as every provider wants.
"""
from __future__ import annotations

import json
from typing import Any, Collection, List, Mapping, Sequence, Tuple

from . import served
from .messages import ROLE_ASSISTANT, ROLE_USER, Message, TextPart, ToolCallPart, ToolResultPart
from .skills import MAX_ACTIVE_SKILLS, Skill, answer, loaded_skill_key, loaded_skills

SUMMARY_HEADER = ("Earlier in this conversation, shortened to keep it short (the project state sent with the "
                  "request below is what holds now):")
MAX_SUMMARY_LINES = 30
MAX_REQUEST_CHARS = 200
MAX_ANSWER_CHARS = 300
MAX_CHANGES = 6


def _size(message: Message) -> int:
    total = 0
    for part in message.parts:
        if isinstance(part, TextPart):
            total += served.length(part.text)  # a note of FilterMate is named in the published plugin (notes.py)
        elif isinstance(part, ToolResultPart):
            total += served.length(part.content)  # and a skill of FilterMate
        elif isinstance(part, ToolCallPart):
            total += len(part.name) + len(json.dumps(part.arguments, ensure_ascii=False, default=str))
        else:
            total += len(json.dumps(getattr(part, "data", {}), default=str))
    return total


def is_request(message: Message) -> bool:
    """A request of the user, not the results of tools."""
    return message.role == ROLE_USER and bool(message.parts) and isinstance(message.parts[0], TextPart) \
        and not any(isinstance(part, ToolResultPart) for part in message.parts) and not is_note(message)


# How the note of a request refused for what it holds starts (session.FORGOTTEN_NOTE): the plugin wrote it, not the user.
_NOTE_START = "A request of the user was refused"
MAX_NOTE_CHARS = 400


def is_note(message: Message) -> bool:
    """The note a forgotten request leaves (``AgentSession.interrupt_request``): no request of the user."""
    return message.role == ROLE_USER and bool(message.parts) and isinstance(message.parts[0], TextPart) \
        and message.parts[0].text.startswith(_NOTE_START)


def _cut(text: str, size: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= size else text[:size] + "…"


def _earlier_lines(message: Message) -> List[str]:
    """The lines of a summary this request already starts with."""
    first = message.parts[0]
    if isinstance(first, TextPart) and first.text.startswith(SUMMARY_HEADER):
        return [line for line in first.text.splitlines()[1:] if line.strip()]
    return []


def _own_text(message: Message) -> str:
    """The words of the user: neither an earlier summary nor the project state that follows them."""
    texts = [part.text for part in message.parts if isinstance(part, TextPart)]
    if texts and texts[0].startswith(SUMMARY_HEADER):
        texts = texts[1:]
    return texts[0] if texts else ""


def _listed(value: Any) -> Sequence[Any]:
    """A list argument as the call ran: the history keeps it as the model wrote it, sometimes the JSON text of the
    list (``ToolExecutor.typed`` read ``'["Relief"]'`` as ``["Relief"]``); a lone text is one item, never its letters."""
    if isinstance(value, str):
        try:
            parsed = json.loads(value) if value.startswith("[") else None
        except (ValueError, RecursionError):
            parsed = None
        return parsed if isinstance(parsed, list) else [value] if value else []
    return value if isinstance(value, (list, tuple)) else []


def _line(exchange: Sequence[Message], writes: Sequence[str]) -> str:
    request = _cut(_own_text(exchange[0]), MAX_REQUEST_CHARS)
    changes: List[str] = []
    skills: List[str] = []
    answer = ""
    after = ""
    for message in exchange[1:]:
        if is_note(message):
            after = _cut(message.text, MAX_NOTE_CHARS)
        if message.role == ROLE_ASSISTANT:
            for call in message.tool_calls:
                if call.name == "load_skill" and isinstance(call.arguments.get("name"), str):
                    skills.append(_cut(call.arguments["name"], 40))
                if call.name in writes:
                    target = call.arguments.get("layer_name") or call.arguments.get("layer") or \
                        call.arguments.get("algorithm_id") or ", ".join(map(str, _listed(call.arguments.get("layers"))))
                    changes.append(f"{call.name} {target}".strip())
            if message.text.strip():
                answer = message.text
    line = f"- asked: {request}"
    if changes:
        shown = changes[:MAX_CHANGES] + ([f"and {len(changes) - MAX_CHANGES} more"] if len(changes) > MAX_CHANGES else [])
        line += f" | changed: {'; '.join(shown)}"
    if answer:
        line += f" | answered: {_cut(answer, MAX_ANSWER_CHARS)}"
    if skills:
        line += f" | skills requested (reload if needed): {', '.join(dict.fromkeys(skills))}"
    if after:
        line += f" | then: {after}"
    return line


def compact(messages: Sequence[Message], budget: int, writes: Sequence[str] = ()) -> Tuple[List[Message], int]:
    """``messages`` within ``budget`` characters when it can be done, and how many requests were summed up.

    The most recent requests are kept whole, as many as fit; at least the last one always is. ``writes`` are the
    names of the tools that change the project: the summary names what they changed.
    """
    messages = list(messages)
    if sum(_size(message) for message in messages) <= budget:
        return messages, 0
    starts = [index for index, message in enumerate(messages) if is_request(message)]
    if len(starts) < 2:
        return messages, 0
    keep_from = starts[-1]
    kept_size = sum(_size(message) for message in messages[keep_from:])
    for start in reversed(starts[:-1]):
        size = sum(_size(message) for message in messages[start:keep_from])
        if kept_size + size + 2000 > budget:  # room for the summary
            break
        keep_from, kept_size = start, kept_size + size
    if keep_from == starts[0]:
        return messages, 0
    # A note that came before any request of the user goes with them into the summary.
    lines: List[str] = [f"- {_cut(message.text, MAX_NOTE_CHARS)}" for message in messages[:starts[0]] if is_note(message)]
    dropped = [start for start in starts if start < keep_from]
    for position, start in enumerate(dropped):
        end = dropped[position + 1] if position + 1 < len(dropped) else keep_from
        lines.extend(_earlier_lines(messages[start]))
        lines.append(_line(messages[start:end], writes))
    lines = lines[-MAX_SUMMARY_LINES:]
    summary = TextPart("\n".join([SUMMARY_HEADER] + lines))
    # Only the first request can hold a summary, and it is among the dropped ones: the request kept has none.
    return [Message(ROLE_USER, (summary,) + messages[keep_from].parts)] + messages[keep_from + 1:], len(dropped)


WITHDRAWN = ("(The user changed, turned off or removed the skill {!r} since it was loaded: its instructions no longer hold. "
             "Load it again when load_skill lists it.)")


def withdraw_skills(messages: Sequence[Message], held: Mapping[str, Skill]) -> List[Message]:
    """``messages``, of a conversation taken up again, without the instructions of the skills of the user or of the
    project that no longer stand among ``held`` as they were loaded: changed, turned off or removed since.

    The library says « Turned off: the agent does not see it » (review of 27/12/2026: the conversation started again
    listed the skill no more, and still sent its text, which the trimming of the results keeps on purpose). The skills
    of FilterMate stay: they change with the plugin only."""
    messages = list(messages)
    for index, message in enumerate(messages):
        if not index or messages[index - 1].role != ROLE_ASSISTANT:
            continue
        calls = messages[index - 1].tool_calls
        if not any(call.name == "load_skill" for call in calls):
            continue
        ids, rank, parts = [call.call_id for call in calls], 0, []
        for part in message.parts:
            if isinstance(part, ToolResultPart):  # the call it answers, as ``loaded_skills`` finds it
                call = calls[ids.index(part.call_id)] if ids.count(part.call_id) == 1 else (
                    calls[rank] if rank < len(calls) else None)
                rank += 1
                key = loaded_skill_key(call, part) if call is not None else None
                if key is not None and key[2] != "builtin":
                    skill = held.get(key[0])
                    now = answer(skill) if skill is not None else {}
                    if (now.get("from"), now.get("instructions")) != (key[2], key[3]):
                        part = ToolResultPart(part.call_id, WITHDRAWN.format(key[0]), part.is_error)
            parts.append(part)
        messages[index] = Message(message.role, tuple(parts))
    return messages


# --- Token diet, lot 3: the first stage, before any request is summed up ---------------------------------------------
TRIMMED = "(Result of {} characters taken out to save room: call {} again if needed.)"
TRIMMED_DONE = "(Result of {} characters taken out to save room: {} ran, its change is made.)"
_TRIMMED_START = "(Result of "
MIN_TRIMMED = 300  # a shorter result costs about what its line would


def trim_results(messages: Sequence[Message], keep: int = 2, writes: Sequence[str] = ()) -> Tuple[List[Message], int]:
    """The results of the tools of the requests before the last ``keep`` (0: of every request) replaced by a line that
    says how long they were and which read to call again, or which change already ran. User answers and recent skill
    instructions stay with their calls. Also the number of results taken out."""
    messages = list(messages)
    starts = [index for index, message in enumerate(messages) if is_request(message)]
    if len(starts) <= keep:
        return messages, 0
    limit = starts[-keep] if keep else len(messages)
    return _shorten(messages, range(limit), writes, MIN_TRIMMED)


# The same stage inside a request under way (28/12/2026: 24 turns sent every result of the turns before, each time).
KEPT_RESULTS = 3  # the newest answers of tools stay whole: the one not read yet, and the two the model read last
MIN_TRIMMED_LIVE = 1000  # a shorter result stays: the ids a change just made are in such answers


def trim_read_results(messages: Sequence[Message], start: int,
                      writes: Sequence[str] = ()) -> Tuple[List[Message], int]:
    """The request under way, from ``start``: the long results the model read, but for the ``KEPT_RESULTS`` newest
    answers, replaced by the line of ``trim_results``. Stay whole: an error, the answer of a tool that changes
    something (the ids of what it made are nowhere else), and the answer of a call the model made again after its
    result was taken out. Also the number of results taken out."""
    messages = list(messages)
    answered = [index for index in range(start, len(messages))
                if any(isinstance(part, ToolResultPart) for part in messages[index].parts)]
    again = set()
    for index in answered:
        calls = messages[index - 1].tool_calls if index and messages[index - 1].role == ROLE_ASSISTANT else ()
        results = [part for part in messages[index].parts if isinstance(part, ToolResultPart)]
        again.update(_same_call(call) for call, part in zip(calls, results) if part.content.startswith(_TRIMMED_START))
    return _shorten(messages, answered[:-KEPT_RESULTS], writes, MIN_TRIMMED_LIVE, live=True, again=again)


def _same_call(call: ToolCallPart) -> Tuple[str, str]:
    return call.name, json.dumps(call.arguments, sort_keys=True, default=str)


def _shorten(messages: List[Message], indexes: Sequence[int], writes: Sequence[str], minimum: int,
             live: bool = False, again: Collection[Tuple[str, str]] = ()) -> Tuple[List[Message], int]:
    """The results of the messages ``indexes`` longer than ``minimum`` replaced by their line, in ``messages``."""
    retained = {position for position, _key in list(loaded_skills(messages).values())[-MAX_ACTIVE_SKILLS:]}
    count = 0
    for index in indexes:
        message = messages[index]
        if message.role != ROLE_USER or not any(isinstance(part, ToolResultPart) for part in message.parts):
            continue
        # By id when it is the only one of its turn, else by position, like the answers of the engine. Turn by turn: an
        # id may come back in another turn, and a table of ids for the whole conversation would name the last one.
        calls = messages[index - 1].tool_calls if index and messages[index - 1].role == ROLE_ASSISTANT else ()
        ids = [call.call_id for call in calls]
        parts = []
        rank = 0
        for position, part in enumerate(message.parts):
            if isinstance(part, ToolResultPart):
                if ids.count(part.call_id) == 1:
                    call = calls[ids.index(part.call_id)]
                else:
                    call = calls[rank] if rank < len(calls) else None
                name = call.name if call is not None else "the tool"
                rank += 1
                spared = live and (part.is_error or name in writes or call is not None and _same_call(call) in again)
                if (name != "ask_user" and (index, position) not in retained
                        and served.length(part.content) > minimum and not spared
                        and not part.content.startswith(_TRIMMED_START)):
                    line = TRIMMED_DONE if name in writes and not part.is_error else TRIMMED
                    part = ToolResultPart(part.call_id, line.format(served.length(part.content), name), part.is_error)
                    count += 1
            parts.append(part)
        messages[index] = Message(message.role, tuple(parts))
    return messages, count
