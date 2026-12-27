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
from dataclasses import dataclass
from pathlib import Path
from typing import Collection, Optional

from . import skills

FALLBACK_NAME = "my-skill"  # a title with no Latin letter gives no name of folder
PLUGIN_MIN = "5.1.0"  # the first version that reads a skill of the profile
_HEADING = re.compile(r"^#{1,3}[ \t]+(\S.*?)[ \t#]*$", re.MULTILINE)


@dataclass(frozen=True)
class Draft:
    """What the form shows: the title, when to use the skill, its instructions."""

    title: str = ""
    summary: str = ""
    body: str = ""


def name_for(title: str, taken: Collection[str] = ()) -> str:
    """The name of the folder of a new skill, from its title: what is typed after « / ». Never one of ``taken`` (the
    folders already there), of FilterMate, or kept for the connectors."""
    text = title.lower().replace("œ", "oe").replace("æ", "ae").replace("ß", "ss")
    text = "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))
    base = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    base = re.sub(r"^[^a-z]+", "", base)[:36].rstrip("-")  # room for a number after it
    if not skills.NAME.fullmatch(base):
        base = FALLBACK_NAME
    if base.startswith(skills.CONNECTOR_PREFIX):
        base = f"my-{base}"[:36].rstrip("-")
    used = {name.casefold() for name in taken} | skills.RESERVED
    name, number = base, 1
    while name in used:
        number += 1
        name = f"{base}-{number}"
    return name


def _one_line(text: str) -> str:
    return " ".join(text.split())


def written(draft: Draft, name: str, base: Optional[skills.Skill] = None) -> str:
    """The text of the SKILL.md of ``draft``. ``base``: the skill it changes, whose other keys stay."""
    lines = ["---", f"name: {name}", f"title: {_one_line(draft.title)}", f"description: {_one_line(draft.summary)}",
             "metadata:", f"  version: {base.version + 1 if base is not None else 1}",
             f"  plugin_min: {base.plugin_min if base is not None else PLUGIN_MIN}"]
    if base is not None and base.tools:
        lines.append(f"  tools: {', '.join(base.tools)}")
    if base is not None and base.requires:
        lines.append(f"  requires: {', '.join(base.requires)}")
    body = draft.body.replace("\r\n", "\n").strip()
    return "\n".join([*lines, "---", "", body, ""])


def checked(text: str, folder: Path) -> skills.Skill:
    """The skill ``text`` makes in ``folder`` of the profile, by the rules of a skill read there.

    Raises:
        skills.SkillError: The agent would leave it out, with the reason.
    """
    if len(text.encode("utf-8")) > skills.MAX_FILE:
        raise skills.SkillError("SKILL.md is too big", skills.TOO_BIG, file="SKILL.md", limit=skills.MAX_FILE // 1024)
    skill = skills.check_text(text, folder, "user")
    if not skill.body.strip():
        raise skills.SkillError("the skill has no instructions")
    return skill


def _unquoted(value: str) -> str:
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value


def draft(text: str, name: str = "") -> Draft:
    """What the form shows of a file: its header when it has one, whatever its keys, else its first heading as the
    title. ``name``: that of the file or of its folder, the title of a text that has none."""
    lines = text.lstrip("\ufeff").replace("\r\n", "\n").split("\n")
    top = {}
    if lines and lines[0].strip() == "---":
        end = next((number for number, line in enumerate(lines[1:], 1) if line.rstrip() == "---"), None)
        if end is not None:
            key = ""
            for line in lines[1:end]:
                if line[:1] in (" ", "\t"):  # the lines of a value written on several (YAML: « description: > »)
                    if key and top[key] is not None:
                        top[key] = _one_line(f"{top[key]} {line}")
                    continue
                key, colon, value = line.partition(":")
                key, value = key.strip(), value.strip()
                if not colon or not key:
                    key = ""
                    continue
                top[key] = "" if re.fullmatch(r"[>|][+-]?", value) else _unquoted(value)
            lines = lines[end + 1:]
    body = "\n".join(lines).strip()
    title = top.get("title") or ""
    if not title:
        heading = _HEADING.search(body)
        label = top.get("name") or name
        title = heading.group(1) if heading is not None else label.replace("-", " ").replace("_", " ").strip().capitalize()
    return Draft(_one_line(title), _one_line(top.get("description") or ""), body)
