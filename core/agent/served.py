# -*- coding: utf-8 -*-
"""The texts of the agent that FilterMate Cloud holds, and the references a request carries in their place.

Decided by Simon on 21/12/2026: the instructions of the agent, the descriptions of its tools and of their arguments,
and the instructions of its skills are composed on the server, not shipped in the zip of the plugin. A request to
FilterMate Cloud names each of them ``{{fm:<key>}}``; the service puts the text it holds in its place before the model
reads it (filtermate_cloud/agent_texts.py on the server).

- ``system.chat``, ``system.haiku``: the instructions of the chat (system_prompt.py, haiku_optimization.py);
- ``system.look.1`` to ``system.look.3``: those of the look at the map, around its two blanks (look_turn.py);
- ``skill.<name>``: the instructions of a skill of FilterMate (skills/<name>/SKILL.md, after its header);
- ``t.<hash>``: a description of a tool, or of one of its arguments, named by its own text.

A request starts with the instructions of FilterMate (``OPENERS``): the service refuses one that does not.

The plugin as published holds the references already (scripts/served_stubs.py writes them in the copy that is zipped),
and ``served_sizes.json`` says how long each text is: what a request weighs is counted as if the texts were there.
A copy that holds the texts (the private repository, a QGIS profile set up from it) sends them to the other providers
as they are; the provider of FilterMate Cloud puts the references in their place itself (``tokenized``), so that what
leaves is the same in both copies.

Plain Python, no QGIS.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

TOKEN = "{{fm:%s}}"
TOKEN_PATTERN = re.compile(r"\{\{fm:([A-Za-z0-9_.-]{1,80})\}\}")
SYSTEM_CHAT, SYSTEM_HAIKU = "system.chat", "system.haiku"
LOOK_KEYS = ("system.look.1", "system.look.2", "system.look.3")
# The blanks of the instructions of the look at the map, filled in the plugin (look_turn.look_prompt).
LOOK_BLANKS = ("@HOW@", "@LANGUAGE@")
# What the instructions of a request may start with.
OPENERS = (SYSTEM_CHAT, SYSTEM_HAIKU, LOOK_KEYS[0])
SKILL_PREFIX = "skill."
TEXT_PREFIX = "t."
# The format of the texts the server is given (``bundle``); a change of its form, not of a text, raises it.
FORMAT = 1
SIZES_PATH = Path(__file__).with_name("served_sizes.json")
# The plugin as published: the texts are references, their sizes written beside them.
STUBBED = SIZES_PATH.exists()
LOAD_SKILL = "load_skill"


def token(key: str) -> str:
    """The reference to the text ``key``."""
    return TOKEN % key


def text_key(text: str) -> str:
    """The key of a description: named by its own text, so that the same words are one text wherever they are."""
    return TEXT_PREFIX + hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def skill_key(name: str) -> str:
    return SKILL_PREFIX + name


def skill_text(body: str) -> str:
    """The text of a skill's instructions: its body without the end of line skills.parse adds after it."""
    return body[:-1] if body.endswith("\n") else body


def holds_reference(text: Any) -> bool:
    return isinstance(text, str) and TOKEN_PATTERN.search(text) is not None


@lru_cache(maxsize=1)
def sizes() -> Dict[str, int]:
    """The length of each text the published plugin names (``served_sizes.json``); empty in a copy that holds them."""
    if not STUBBED:
        return {}
    try:
        value = json.loads(SIZES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(key): int(size) for key, size in value.items() if isinstance(size, int)} if isinstance(value, dict) else {}


def length(text: str) -> int:
    """Characters ``text`` weighs once its references are replaced by their texts (what the model reads)."""
    known = sizes()
    if not known or "{{fm:" not in text:
        return len(text)
    return len(text) + sum(known.get(match.group(1), 0) - len(match.group(0)) for match in TOKEN_PATTERN.finditer(text))


def look_pieces(prompt: str) -> Tuple[str, ...]:
    """The three pieces of the instructions of the look at the map, around its blanks; () when it has not two."""
    first, how, rest = prompt.partition(LOOK_BLANKS[0])
    middle, language, last = rest.partition(LOOK_BLANKS[1])
    return (first, middle, last) if how and language else ()


# Keywords of a schema whose value is a value, never a schema (tool_schema._VALUES): a "description" there is data.
_VALUES = frozenset({"default", "enum", "const", "examples"})


def descriptions(node: Any) -> Iterable[str]:
    """Every description in a schema of a tool (``description`` keys holding text), in their order."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "description" and isinstance(value, str):
                yield value
            elif key not in _VALUES:
                yield from descriptions(value)
    elif isinstance(node, list):
        for value in node:
            yield from descriptions(value)


def _described(node: Any, swap) -> Any:
    """``node`` with each of its descriptions given to ``swap``: a new object, ``node`` unchanged."""
    if isinstance(node, dict):
        return {key: swap(value) if key == "description" and isinstance(value, str)
                else value if key in _VALUES else _described(value, swap) for key, value in node.items()}
    if isinstance(node, list):
        return [_described(value, swap) for value in node]
    return node


def static_tools() -> List[Any]:
    """The tools whose descriptions are written in the plugin: the catalogue, the chat, the settings, use_tools, the
    tools of the MCP server and the one of the look at the map. load_skill is left out: it lists the skills at run
    time (tool_catalog.skill_tool)."""
    from . import look_turn
    from .tool_catalog import MCP_ONLY, USE_TOOLS_TOOL, chat_tools, load_catalog
    found = list(load_catalog()) + list(chat_tools()) + [USE_TOOLS_TOOL] + list(MCP_ONLY) + [look_turn.propose_tool()]
    return [tool for tool in found if tool.name != LOAD_SKILL]


def _system_texts() -> Dict[str, str]:
    from . import haiku_optimization, look_turn, system_prompt
    texts = {SYSTEM_CHAT: system_prompt.SYSTEM_PROMPT, SYSTEM_HAIKU: haiku_optimization.SYSTEM_PROMPT}
    texts.update(zip(LOOK_KEYS, look_pieces(look_turn.LOOK_PROMPT)))
    return texts


@lru_cache(maxsize=1)
def local_texts() -> Dict[str, str]:
    """The texts this copy holds, by key; empty in the published plugin, whose texts are references already."""
    from . import skills
    texts = dict(_system_texts())
    for name, skill in skills.SKILLS.items():
        if skill.trust == "builtin":
            texts[skill_key(name)] = skill_text(skill.body)
    for tool in static_tools():
        for text in (tool.description, *descriptions(tool.input_schema)):
            if text:
                texts[text_key(text)] = text
    return {key: text for key, text in texts.items() if text and not holds_reference(text)}


@lru_cache(maxsize=1)
def _named_by_text() -> Dict[str, str]:
    return {text: key for key, text in local_texts().items() if key.startswith(TEXT_PREFIX)}


def _system_swaps() -> List[Tuple[str, str]]:
    texts = local_texts()
    found = [(texts[key], token(key)) for key in (SYSTEM_CHAT, SYSTEM_HAIKU, *LOOK_KEYS) if key in texts]
    return sorted(found, key=lambda pair: -len(pair[0]))  # the longest first: no text is cut by a shorter one


def tokenized_system(system: str) -> str:
    for text, reference in _system_swaps():
        system = system.replace(text, reference)
    return system


def _tokenized_text(text: str) -> str:
    key = _named_by_text().get(text)
    return token(key) if key is not None else text


def tokenized_tool(tool):
    """``tool`` (a ``ToolSpec``) with its descriptions named; the tool itself when it holds none of this copy."""
    if not _named_by_text():
        return tool
    return replace(tool, description=_tokenized_text(tool.description),
                   input_schema=_described(tool.input_schema, _tokenized_text))


def escaped(text: str) -> str:
    """``text`` as it is written inside a JSON string of a tool result (tool_executor writes them so)."""
    return json.dumps(text, ensure_ascii=False)[1:-1]


def tokenized_messages(messages: Sequence[Any]) -> List[Any]:
    """``messages`` with the instructions of a skill of FilterMate named in each answer of load_skill."""
    from .messages import Message, ToolCallPart, ToolResultPart
    texts = local_texts()
    loaded: Dict[str, str] = {}
    out = []
    for message in messages:
        parts, changed = [], False
        for part in message.parts:
            if isinstance(part, ToolCallPart) and part.name == LOAD_SKILL and isinstance(part.arguments, dict):
                name = part.arguments.get("name")
                if isinstance(name, str) and skill_key(name) in texts:
                    loaded[part.call_id] = skill_key(name)
            elif isinstance(part, ToolResultPart) and part.call_id in loaded:
                key = loaded[part.call_id]
                content = part.content.replace(escaped(texts[key]), token(key))
                if content != part.content:
                    part, changed = replace(part, content=content), True
            parts.append(part)
        out.append(Message(message.role, tuple(parts)) if changed else message)
    return out


def tokenized(system: str, messages: Sequence[Any], tools: Sequence[Any]):
    """What a request to FilterMate Cloud sends: the texts of this copy replaced by their references."""
    if not local_texts():
        return system, list(messages), list(tools)
    return tokenized_system(system), tokenized_messages(messages), [tokenized_tool(tool) for tool in tools]


def expand(text: str, texts: Mapping[str, str], in_json: bool = False) -> str:
    """``text`` with its references replaced by ``texts`` (escaped for a JSON string when ``in_json``).

    Raises:
        KeyError: A reference to a text ``texts`` does not hold.
    """
    def put(match):
        found = texts[match.group(1)]
        return escaped(found) if in_json else found
    return TOKEN_PATTERN.sub(put, text)


def bundle(texts: Mapping[str, str], earlier: Mapping[str, str] = ()) -> Dict[str, Any]:
    """The texts the server is given (filtermate_cloud/agent_texts.json): ``texts``, and the descriptions of
    ``earlier`` this copy no longer holds, for the plugins already published that still name them."""
    kept = {key: text for key, text in dict(earlier).items() if key.startswith(TEXT_PREFIX) and key not in texts}
    merged = dict(sorted({**kept, **texts}.items()))
    version = hashlib.sha256(json.dumps(merged, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return {"format": FORMAT, "version": version, "openers": list(OPENERS), "texts": merged}
