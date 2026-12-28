# -*- coding: utf-8 -*-
"""A skill of the user as a file (27/12/2026): what the form of the library writes, and what it reads of a file someone
gave them.

Plain Python. The form asks three things: a title, when to use the skill, its instructions. The rest of the header
(the name of its folder, the version) is written here, by the standard of ``skills/README.md``, and what is written is
checked as a skill read from the profile is (``checked``): nothing is saved that the agent would then leave out.

``draft`` reads a file loosely, since it fills a form the user reads before anything is saved: a SKILL.md of another
tool has no title, or keys FilterMate does not know; a page of notes has no header at all.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Collection, Dict, List, Optional, Tuple

from . import skills

FALLBACK_NAME = "my-skill"  # a title with no Latin letter gives no name of folder
PLUGIN_MIN = "5.1.0"  # the first version that reads a skill of the profile
# Names Windows keeps for its devices: no folder is made under them (nor under « con.txt », which no name here is)
_DEVICES = {"con", "prn", "aux", "nul", *(f"{port}{number}" for port in ("com", "lpt") for number in range(1, 10))}
_KEY = re.compile(r"[A-Za-z][\w.-]*[ \t]*:(?=\s|$)")
# A line of a header that says nothing here: a key written otherwise (« date created: … », « étiquettes: … »), the end of
# a list. A sentence is none: the text between two rules of a page of notes is kept.
_OTHER_LINE = re.compile(r"[^\s:][^:]*:(?=\s|$)|[\]})]+\s*$")


@dataclass(frozen=True)
class Draft:
    """What the form shows: the title, when to use the skill, its instructions. Then what it does not show and keeps:
    the other keys of the header of the skill it changes, or of the file it reads."""

    title: str = ""
    summary: str = ""
    body: str = ""
    version: int = 0
    plugin_min: str = PLUGIN_MIN
    tools: Tuple[str, ...] = ()
    requires: Tuple[str, ...] = ()


def of(skill: skills.Skill) -> Draft:
    """The draft of a skill as its file holds it."""
    return Draft(skill.title, skill.summary, skill.body.strip(), skill.version, skill.plugin_min, skill.tools,
                 skill.requires)


def proposed(title: str, summary: str, body: str) -> Draft:
    """The draft the agent writes from a conversation (the tool ``propose_skill``), checked as the form's saving checks
    it, before the user is shown anything.

    Raises:
        skills.SkillError: It could not be saved as it is.
    """
    found = Draft(_one_line(title), _one_line(summary), body.replace("\r\n", "\n").strip())
    name = name_for(found.title)
    skill = checked(written(found, name), Path(name))
    # The body as the checks read it, which is what the model will receive: nothing pushed out of sight by blank lines
    # or spaces in the form the user reads before saving.
    return replace(found, body=skill.body.strip())


def name_for(title: str, taken: Collection[str] = ()) -> str:
    """The name of the folder of a new skill, from its title: what is typed after « / ». Never one of ``taken`` (the
    folders already there), of FilterMate, or kept for the connectors."""
    text = title.lower().replace("œ", "oe").replace("æ", "ae").replace("ß", "ss")
    text = "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))
    base = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    base = re.sub(r"^[^a-z]+", "", base)[:36].rstrip("-")  # room for a number after it
    if not skills.NAME.fullmatch(base):
        base = FALLBACK_NAME
    if f"{base}-".startswith(skills.CONNECTOR_PREFIX) or base in _DEVICES:  # « connector » alone: a second one is -2
        base = f"my-{base}"[:36].rstrip("-")
    used = {name.casefold() for name in taken} | skills.RESERVED
    name, number = base, 1
    while name in used:
        number += 1
        name = f"{base}-{number}"
    return name


def _one_line(text: str) -> str:
    return " ".join(text.split())


def written(draft: Draft, name: str) -> str:
    """The text of the SKILL.md of ``draft``, one version after the one it was read at."""
    lines = ["---", f"name: {name}", f"title: {_one_line(draft.title)}", f"description: {_one_line(draft.summary)}",
             "metadata:", f"  version: {draft.version + 1}", f"  plugin_min: {draft.plugin_min}"]
    if draft.tools:
        lines.append(f"  tools: {', '.join(draft.tools)}")
    if draft.requires:
        lines.append(f"  requires: {', '.join(draft.requires)}")
    body = draft.body.replace("\r\n", "\n").strip()
    return "\n".join([*lines, "---", "", body, ""])


def checked(text: str, folder: Path) -> skills.Skill:
    """The skill ``text`` makes in ``folder`` of the profile, by the rules of a skill read there.

    Raises:
        skills.SkillError: The agent would leave it out, with the reason.
    """
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError as exc:  # half of a character, as some editors paste one
        raise skills.SkillError("a character that is not whole", skills.HIDDEN,
                                where=f"U+{ord(text[exc.start]):04X}") from None
    if size > skills.MAX_FILE:
        raise skills.SkillError("SKILL.md is too big", skills.TOO_BIG, file="SKILL.md", limit=skills.MAX_FILE // 1024)
    try:
        skill = skills.check_text(text, folder, "user")
    except skills.SkillError as exc:
        where = re.fullmatch(r"(U\+[0-9A-F]+) at line (\d+)", str(exc.values.get("where", "")))
        lines = text.split("\n")
        # the line of the instructions, which the form shows, not of the file: the header and its blank line off
        above = lines.index("---", 1) + 2 if "---" in lines[1:] else 0
        if exc.code != skills.HIDDEN or where is None or int(where.group(2)) <= above:
            raise
        there = f"{where.group(1)} at line {int(where.group(2)) - above}"
        raise skills.SkillError(f"the instructions hold a character that does not show ({there})", skills.HIDDEN,
                                where=there) from None
    if not skill.body.strip():
        raise skills.SkillError("the skill has no instructions", skills.EMPTY)
    return skill


def _unquoted(value: str) -> str:
    """A value of a header without the quotes around the whole of it (YAML)."""
    if len(value) > 1 and value[0] == value[-1] == '"' and not re.search(r'(?<!\\)"', value[1:-1]):
        return value[1:-1].replace('\\"', '"')
    if len(value) > 1 and value[0] == value[-1] == "'" and "'" not in value[1:-1].replace("''", ""):
        return value[1:-1].replace("''", "'")
    return value


def _header(lines: List[str]) -> Optional[Tuple[Dict[str, str], int]]:
    """The keys of the header a text starts with, and the number of its first line after it; None when it has none:
    a page may start with a rule too, and what is between two of them is its text."""
    if not lines or lines[0].strip() != "---":
        return None
    end = next((number for number, line in enumerate(lines[1:], 1) if line.rstrip() == "---"), None)
    if end is None:
        return None
    top: Dict[str, str] = {}
    key = ""
    for line in lines[1:end]:
        if not line.strip() or line.startswith("#"):
            continue
        if line[0] in " \t-":  # the lines of a value written on several (YAML: « description: > »), or a list
            if key:
                top[key] = f"{top[key]} {line.strip()}"
                inner, colon, value = line.strip().partition(":")
                if colon and not inner.startswith("#"):  # « metadata: » and its keys, each under « metadata.<key> »
                    top[f"{key}.{inner.strip()}"] = value.strip()
            continue
        if not _KEY.match(line):
            if not _OTHER_LINE.match(line):
                return None
            key = ""
            continue
        key, _colon, value = line.partition(":")
        key, value = key.strip(), value.strip()
        top[key] = "" if re.fullmatch(r"[>|][+\-0-9]{0,2}", value) else value
    if not {"name", "title", "description"} & set(top):
        return None
    return {name: _unquoted(_one_line(value)) for name, value in top.items()}, end + 1


def _heading(body: str) -> str:
    """The first heading of a text, outside its blocks of code; "" without one."""
    code = False
    for line in body.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            code = not code
        elif not code and re.match(r"#{1,3}[ \t]", line):
            text = line.lstrip("#").strip()
            bare = text.rstrip("#")
            if bare != text and (not bare or bare[-1] in " \t"):  # « ## Steps ## », and « C# » as it is
                text = bare.strip()
            if text:
                return text
    return ""


def _asked_version(top: Dict[str, str]) -> str:
    """The version of FilterMate a header read by ``_header`` asks for, when it is above ``PLUGIN_MIN``; written under
    ``metadata``, between braces or as a key of its own, « 9.1 » and « v9.1.0 » too."""
    value = top.get("plugin_min") or top.get("metadata.plugin_min") or ""
    if not value and top.get("metadata", "").startswith("{"):
        found = re.search(r"""[{,]\s*["']?plugin_min["']?\s*:\s*([^,}]+)""", top["metadata"])
        value = found.group(1) if found else ""
    found = re.match(r"""\s*["']?v?(\d+)\.(\d+)(?:\.(\d+))?""", value)
    if found is None:
        return PLUGIN_MIN
    version = ".".join(part or "0" for part in found.groups())
    return version if newer(version, PLUGIN_MIN) else PLUGIN_MIN


def newer(version: str, than: str) -> bool:
    """Whether ``version`` comes after ``than``; False when ``than`` is unknown ("")."""
    return bool(than) and skills._numbers(version) > skills._numbers(than)


def draft(text: str, name: str = "") -> Draft:
    """What the form shows of a file: a skill of FilterMate as it is, with the keys the form does not show; else its
    header when it has one, whatever its keys, and its first heading as the title. ``name``: that of the file or of
    its folder, the title of a text that has none."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    try:
        found = of(skills.check_text(text, Path(name or FALLBACK_NAME), "user"))
        return replace(found, title=_unquoted(found.title), summary=_unquoted(found.summary), version=0)
    except skills.SkillError:
        pass
    lines = text.split("\n")
    top, start = _header(lines) or ({}, 0)
    body = "\n".join(lines[start:]).strip()
    title = top.get("title") or _heading(body)
    if not title:
        title = (top.get("name") or name).replace("-", " ").replace("_", " ").strip().capitalize()
    return Draft(_one_line(title), top.get("description") or "", body, plugin_min=_asked_version(top))
