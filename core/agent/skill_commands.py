"""Explicit skill commands at the beginning of a user request, never inside prose or a file path."""
from __future__ import annotations

import re
import unicodedata
from typing import Callable, List, Optional, Sequence

_COMMAND = re.compile(r'\A\s*/([a-z][a-z0-9-]{0,99})(?=\s|\Z)', re.IGNORECASE)
# Any sign but a space or a second slash: the titles of the skills are searched too, in every script (« /équi »,
# « /l'é », the vowel signs of Hindi and Thai, which are no letters)
_PREFIX = re.compile(r'\A\s*/([^\s/]{0,100})\Z')
# The scripts written with no space between the words: Thai, Lao, Burmese, Khmer, Japanese, Chinese
_UNSPACED = re.compile('[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]')


def requested_skill(text: str) -> Optional[str]:
    match = _COMMAND.match(text)
    return match.group(1).lower() if match else None


def completion_prefix(before_cursor: str) -> Optional[str]:
    match = _PREFIX.match(before_cursor)
    return match.group(1).lower() if match else None


def _folded(text: str) -> str:
    text = unicodedata.normalize('NFKD', text.casefold().replace('\u2019', "'"))
    return ''.join(char for char in text if not unicodedata.combining(char))


def matching(typed: str, rows: Sequence[tuple], titled: Callable[[object], bool] = lambda chosen: True) -> List[tuple]:
    """The rows (their label first, ``/name — what it is``, then what they choose) that ``typed`` calls for: those
    whose name starts with it, then those with a word that does, in the name or in the title, whatever its accents;
    anywhere in the title in a script that writes no space between the words. ``titled``: whether what follows the
    name says what this one is, not a sentence every skill of the user has: that one is not searched."""
    wanted = _folded(typed)
    word = re.compile(('' if _UNSPACED.search(wanted) else r'(?<![^\W_])') + re.escape(wanted))
    named, said = [], []
    for row in rows:
        label = row[0] if titled(row[1]) else row[0].split(' ', 1)[0]
        label = _folded(label).lstrip('/')
        if label.startswith(wanted):
            named.append(row)
        elif word.search(label):
            said.append(row)
    return named + said
