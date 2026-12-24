"""Explicit skill commands at the beginning of a user request, never inside prose or a file path."""
from __future__ import annotations

import re
import unicodedata
from typing import List, Optional, Sequence

_COMMAND = re.compile(r'\A\s*/([a-z][a-z0-9-]{0,99})(?=\s|\Z)', re.IGNORECASE)
_PREFIX = re.compile(r'\A\s*/([\w-]{0,100})\Z')  # any letter: the titles of the skills are searched too, « /équi »
_WORDS = re.compile(r'[^\W_]+')


def requested_skill(text: str) -> Optional[str]:
    match = _COMMAND.match(text)
    return match.group(1).lower() if match else None


def completion_prefix(before_cursor: str) -> Optional[str]:
    match = _PREFIX.match(before_cursor)
    return match.group(1).lower() if match else None


def _folded(text: str) -> str:
    return ''.join(char for char in unicodedata.normalize('NFKD', text.casefold()) if not unicodedata.combining(char))


def matching(typed: str, rows: Sequence[tuple]) -> List[tuple]:
    """The rows (their label first, ``/name — what it is``) that ``typed`` calls for: those whose name starts with it,
    then those with a word that does, in the name or in the title, whatever its accents."""
    wanted = _folded(typed)
    named, said = [], []
    for row in rows:
        label = _folded(row[0]).lstrip('/')
        if label.startswith(wanted):
            named.append(row)
        elif any(word.startswith(wanted) for word in _WORDS.findall(label)):
            said.append(row)
    return named + said
