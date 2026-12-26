# -*- coding: utf-8 -*-
"""The texts of the agent that FilterMate Cloud holds, and the references a request carries in their place.

Decided by Simon on 21/12/2026: the instructions of the agent, the descriptions of its tools and of their arguments,
and the instructions of its skills are composed on the server, not shipped in the zip of the plugin. A request to
FilterMate Cloud names each of them ``{{fm:<key>}}``; the service puts the text it holds in its place before the model
reads it.

Every key ends with a digest of its text: a version of the plugin names its own texts, and the service, which keeps
the texts of the versions published, gives each the words it was made with (instructions that name tools an older
version lacks never reach it). The kinds:

- ``system.chat.<digest>``, ``system.haiku.<digest>``: the instructions of the chat (system_prompt.py,
  haiku_optimization.py);
- ``system.look.1.<digest>`` to ``system.look.3.<digest>``: those of the look at the map, around its two blanks;
- ``system.note.<digest>``: what joins the instructions of a turn that calls for it (notes.IN_INSTRUCTIONS);
- ``note.<digest>``: what the plugin tells the model beside the answers of its tools (notes.BESIDE_ANSWERS);
- ``skill.<name>.<digest>``: the instructions of a skill of FilterMate (skills/<name>/SKILL.md, after its header);
- ``t.<digest>``: a description of a tool, or of one of its arguments, named by its own text.

Where the service reads a reference, and nowhere else (the same rules on both sides):

- in the instructions (system), the ``system.*`` ones; they must open with one of ``openers()``;
- a description of a tool or of an argument that is a ``t.*`` reference whole;
- in the answer of load_skill, the ``skill.<name>.*`` of the skill that very call asked for (the latest call with the
  id of the answer);
- in a text of a message that holds answers of tools, the ``note.*`` ones (since 26/12/2026). The next request of the
  user may follow in that same message once it is sent (anthropic_messages._wire_messages): their words are broken too.

A ``{{fm:`` that is not one of ours (a name of the configuration, a skill of the user, what a connector says) leaves
broken (``neutral``): the service never puts a text, nor refuses a request, for words that are not the plugin's.

The plugin as published holds the references already (scripts/served_stubs.py writes them in the copy that is zipped),
and ``served_sizes.json`` says how long each text is: what a request weighs is counted as if the texts were there.
In a copy that holds the texts (one that is not the published zip), the provider of FilterMate Cloud puts the
references in their place itself (``tokenized``), so that what leaves is the same in both copies.

Plain Python, no QGIS.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

TOKEN = "{{fm:%s}}"  # nosec B105 - the mark of a reference to a served text, not a secret
TOKEN_PATTERN = re.compile(r"\{\{fm:([A-Za-z0-9_.-]{1,80})\}\}")
# Any "{{fm:", with what follows when it is a whole reference: what ``neutral`` looks at.
_OPENING = re.compile(r"\{\{fm:(?:([A-Za-z0-9_.-]{1,80})\}\})?")
BROKEN = "{{ fm:"
# The kinds of the instructions; a key is the kind, then the digest of the text.
SYSTEM_CHAT, SYSTEM_HAIKU = "system.chat", "system.haiku"
LOOK_KINDS = ("system.look.1", "system.look.2", "system.look.3")
# The blanks of the instructions of the look at the map, filled in the plugin (look_turn.look_prompt).
LOOK_BLANKS = ("@HOW@", "@LANGUAGE@")
# The instructions a request may start with.
OPENING_KINDS = (SYSTEM_CHAT, SYSTEM_HAIKU, LOOK_KINDS[0])
SYSTEM_PREFIX = "system."
SYSTEM_NOTE = "system.note"
NOTE_PREFIX = "note."
SKILL_PREFIX = "skill."
TEXT_PREFIX = "t."
# The format of the texts the server is given (``bundle``); a change of its form, not of a text, raises it.
FORMAT = 1
SIZES_PATH = Path(__file__).with_name("served_sizes.json")
# The plugin as published: the texts are references, their sizes written beside them.
STUBBED = SIZES_PATH.exists()
# The plugin as published goes with an account (decided on 18/12/2026): the recipes and the algorithms ask for it
# (adapters/agent/account_gate.py). A copy of the repository keeps them open.
CLOUD_ONLY = STUBBED
# The search by class on an orthophoto (FLAIR: filtermate:detect_classes, detect_objects, "Find in the view"). Its model
# is hosted nowhere yet (flair_model.BASE_URL): the published plugin does not offer what cannot run (26/12/2026).
CLASS_DETECTION = not CLOUD_ONLY
LOAD_SKILL = "load_skill"


def token(key: str) -> str:
    """The reference to the text ``key``."""
    return TOKEN % key


def _digest(text: str, size: int) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:size]


def text_key(text: str) -> str:
    """The key of a description: named by its own text, so that the same words are one text wherever they are."""
    return TEXT_PREFIX + _digest(text, 24)


def system_key(kind: str, text: str) -> str:
    return f"{kind}.{_digest(text, 16)}"


def skill_key(name: str, text: str) -> str:
    return f"{SKILL_PREFIX}{name}.{_digest(text, 16)}"


def note_key(text: str) -> str:
    return NOTE_PREFIX + _digest(text, 16)


def of_skill(key: str, name: str) -> bool:
    """Whether ``key`` names a version of the skill ``name`` (a name holds no dot: skills.NAME)."""
    return key.startswith(f"{SKILL_PREFIX}{name}.") and "." not in key[len(SKILL_PREFIX) + len(name) + 1:]


def skill_text(body: str) -> str:
    """The text of a skill's instructions: its body without the end of line skills.parse adds after it."""
    return body[:-1] if body.endswith("\n") else body


def holds_reference(text: Any) -> bool:
    return isinstance(text, str) and TOKEN_PATTERN.search(text) is not None


@lru_cache(maxsize=1)
def sizes() -> Dict[str, int]:
    """The ``weight`` of each text the published plugin names (``served_sizes.json``); empty in a copy that holds them."""
    if not STUBBED:
        return {}
    try:
        value = json.loads(SIZES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(key): int(size) for key, size in value.items() if isinstance(size, int)} if isinstance(value, dict) else {}


def weight(key: str, text: str) -> int:
    """Characters ``text`` takes where it stands: a skill in the JSON answer of load_skill and a description in the
    JSON of its tool, their quotes and line breaks escaped. What ``served_sizes.json`` says of each text, so that a
    conversation is shortened at the same turn in the published copy as in one that holds the words."""
    return len(escaped(text) if key.startswith((SKILL_PREFIX, TEXT_PREFIX)) else text)


def length(text: str) -> int:
    """Characters ``text`` weighs once its references are replaced by their texts (what the model reads)."""
    known = sizes()
    if not known or "{{fm:" not in text:
        return len(text)
    return len(text) + sum(known[match.group(1)] - len(match.group(0)) for match in TOKEN_PATTERN.finditer(text)
                           if match.group(1) in known)


def neutral(text: str, keep=lambda key: False) -> str:
    """``text`` with each "{{fm:" broken but those of the references ``keep`` accepts: the service reads no reference
    the plugin did not write (a name in the configuration, a skill of the user, what a connector answers)."""
    if "{{fm:" not in text:
        return text
    return _OPENING.sub(lambda match: match.group(0) if match.group(1) is not None and keep(match.group(1))
                        else BROKEN + match.group(0)[len("{{fm:"):], text)


def look_pieces(prompt: str) -> Tuple[str, ...]:
    """The three pieces of the instructions of the look at the map, around its blanks; () when it has not two."""
    first, how, rest = prompt.partition(LOOK_BLANKS[0])
    middle, language, last = rest.partition(LOOK_BLANKS[1])
    return (first, middle, last) if how and language else ()


# Keywords of a schema whose value is a value, never a schema (tool_schema._VALUES): a "description" there is data.
_VALUES = frozenset({"default", "enum", "const", "examples"})
# Keywords whose value maps names to schemas (tool_schema._NAMED): a property may be named "description" or "default".
_NAMED = frozenset({"properties", "patternProperties", "$defs", "definitions", "dependentSchemas"})


def _described(node: Any, swap, names: bool = False) -> Any:
    """``node`` with each of its descriptions given to ``swap`` (left out when it returns None): a new object, ``node``
    unchanged. ``names``: ``node`` maps names to schemas."""
    if isinstance(node, dict):
        if names:
            return {key: _described(value, swap) for key, value in node.items()}
        out = {key: swap(value) if key == "description" and isinstance(value, str)
               else value if key in _VALUES else _described(value, swap, key in _NAMED) for key, value in node.items()}
        return {key: value for key, value in out.items() if key != "description" or value is not None}
    if isinstance(node, list):
        return [_described(value, swap) for value in node]
    return node


def descriptions(node: Any) -> List[str]:
    """Every description in a schema of a tool (``description`` keys holding text), in their order."""
    found: List[str] = []
    _described(node, lambda text: found.append(text) or text)
    return found


def undescribed(node: Any) -> Any:
    """A schema without its descriptions, for the answer of a tool: the service puts no text back there, the model would
    read the references."""
    return _described(node, lambda text: None)


def static_tools() -> List[Any]:
    """The tools whose descriptions are written in the plugin: the catalogue, the chat, the settings, use_tools and
    the one of the look at the map. load_skill is left out: it lists the skills at run
    time (tool_catalog.skill_tool)."""
    from . import look_turn
    from .tool_catalog import USE_TOOLS_TOOL, chat_tools, load_catalog
    found = list(load_catalog()) + list(chat_tools()) + [USE_TOOLS_TOOL] + [look_turn.propose_tool()]
    return [tool for tool in found if tool.name != LOAD_SKILL]


def _system_texts() -> Dict[str, str]:
    """The instructions of this copy, by kind."""
    from . import haiku_optimization, look_turn, system_prompt
    texts = {SYSTEM_CHAT: system_prompt.SYSTEM_PROMPT, SYSTEM_HAIKU: haiku_optimization.SYSTEM_PROMPT}
    texts.update(zip(LOOK_KINDS, look_pieces(look_turn.LOOK_PROMPT)))
    return {kind: text for kind, text in texts.items() if text and not holds_reference(text)}


@lru_cache(maxsize=1)
def _note_texts() -> Dict[str, str]:
    """The notes of the chat this copy holds (notes.py), by key."""
    from . import notes
    found = [(system_key(SYSTEM_NOTE, text), text) for text in notes.IN_INSTRUCTIONS]
    found += [(note_key(text), text) for text in notes.BESIDE_ANSWERS]
    return {key: text for key, text in found if not holds_reference(text)}


@lru_cache(maxsize=1)
def _skill_texts() -> Dict[str, str]:
    """The instructions of the skills of FilterMate this copy holds, by name."""
    from . import skills
    found = {name: skill_text(skill.body) for name, skill in skills.SKILLS.items() if skill.trust == "builtin"}
    return {name: text for name, text in found.items() if text and not holds_reference(text)}


@lru_cache(maxsize=1)
def local_texts() -> Dict[str, str]:
    """The texts this copy holds, by key; empty in the published plugin, whose texts are references already."""
    texts = {system_key(kind, text): text for kind, text in _system_texts().items()}
    texts.update(_note_texts())
    texts.update((skill_key(name, text), text) for name, text in _skill_texts().items())
    for tool in static_tools():
        for text in (tool.description, *descriptions(tool.input_schema)):
            if text and not holds_reference(text):
                texts[text_key(text)] = text
    return texts


def openers() -> Tuple[str, ...]:
    """The keys of the instructions a request of this copy may open with."""
    texts = _system_texts()
    return tuple(system_key(kind, texts[kind]) for kind in OPENING_KINDS if kind in texts)


@lru_cache(maxsize=1)
def _named_by_text() -> Dict[str, str]:
    return {text: key for key, text in local_texts().items() if key.startswith(TEXT_PREFIX)}


def _system_swaps() -> List[Tuple[str, str]]:
    found = [(text, token(system_key(kind, text))) for kind, text in _system_texts().items()]
    found += [(text, token(key)) for key, text in _note_texts().items() if key.startswith(SYSTEM_PREFIX)]
    return sorted(found, key=lambda pair: -len(pair[0]))  # the longest first: no text is cut by a shorter one


def _note_swaps() -> List[Tuple[str, str]]:
    found = [(text, token(key)) for key, text in _note_texts().items() if key.startswith(NOTE_PREFIX)]
    return sorted(found, key=lambda pair: -len(pair[0]))


def _ours(prefix_test) -> Any:
    """Which references of the published plugin to keep in a text: those ``served_sizes.json`` lists, of a kind."""
    known = sizes()
    return lambda key: key in known and prefix_test(key)


def tokenized_system(system: str) -> str:
    system = neutral(system, _ours(lambda key: key.startswith(SYSTEM_PREFIX)))
    for text, reference in _system_swaps():
        system = system.replace(text, reference)
    return system


def tokenized_note(text: str) -> str:
    """A text the plugin wrote beside answers of tools: its notes named, every other "{{fm:" broken. A note only an
    earlier version had (a conversation of then, opened again) is taken out: the finding it went with stays. One the
    published plugin named, opened again in a copy that holds the words, stays."""
    known = {key for key in (*sizes(), *_note_texts()) if key.startswith(NOTE_PREFIX)}
    text = TOKEN_PATTERN.sub(lambda match: "" if match.group(1).startswith(NOTE_PREFIX) and match.group(1) not in known
                             else match.group(0), text)
    text = neutral(text, known.__contains__)
    for words, reference in _note_swaps():
        text = text.replace(words, reference)
    return text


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


def _asked_skill(call: Any) -> Optional[str]:
    name = call.arguments.get("name") if isinstance(call.arguments, dict) else None
    return name if isinstance(name, str) else None


def tokenized_messages(messages: Sequence[Any]) -> List[Any]:
    """``messages`` with the instructions of a skill of FilterMate named in each answer of load_skill that asked for
    it, and the notes beside answers of tools (``tokenized_note``); every other "{{fm:" of the answers of load_skill
    and of the texts of the user's side broken. An answer is the one of the latest call with its id: an id may come
    back in a later turn."""
    from .messages import ROLE_USER, Message, TextPart, ToolCallPart, ToolResultPart
    skills = _skill_texts()
    latest: Dict[str, Any] = {}
    out = []
    for message in messages:
        parts, changed = [], False
        beside_answers = any(isinstance(part, ToolResultPart) for part in message.parts)
        for part in message.parts:
            if isinstance(part, TextPart) and message.role == ROLE_USER:
                text = tokenized_note(part.text) if beside_answers else neutral(part.text)
                if text != part.text:
                    part, changed = replace(part, text=text), True
            elif isinstance(part, ToolCallPart):
                latest[part.call_id] = part
            elif isinstance(part, ToolResultPart):
                call = latest.get(part.call_id)
                name = _asked_skill(call) if call is not None and call.name == LOAD_SKILL else None
                if name is not None:
                    content = neutral(part.content, _ours(lambda key, name=name: of_skill(key, name)))
                    if name in skills:
                        content = content.replace(escaped(skills[name]), token(skill_key(name, skills[name])))
                    if content != part.content:
                        part, changed = replace(part, content=content), True
            parts.append(part)
        out.append(Message(message.role, tuple(parts)) if changed else message)
    return out


def tokenized(system: str, messages: Sequence[Any], tools: Sequence[Any]):
    """What a request to FilterMate Cloud sends: the texts of this copy replaced by their references, and no
    reference the plugin did not write."""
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


def bundle(texts: Mapping[str, str], opening: Sequence[str], earlier: Optional[Mapping[str, Any]] = None
           ) -> Dict[str, Any]:
    """The texts the server is given (agent_texts.json): ``texts`` and ``opening`` (the keys of
    instructions that open a request), with those of ``earlier`` (the file the service holds now), which the plugins
    already published still name."""
    earlier = earlier or {}
    held = earlier.get("texts", {}) if isinstance(earlier.get("texts"), dict) else {}
    merged = dict(sorted({**held, **texts}.items()))
    opened = sorted({*(key for key in earlier.get("openers", ()) if key in merged), *opening})
    version = hashlib.sha256(json.dumps([merged, opened], ensure_ascii=False, sort_keys=True).encode("utf-8")
                             ).hexdigest()[:16]
    return {"format": FORMAT, "version": version, "openers": opened, "texts": merged}
