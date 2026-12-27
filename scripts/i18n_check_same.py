#!/usr/bin/env python3
"""Say which messages are still shown in English in most languages, though the catalogues mark them translated.

A message added with its French translation alone keeps its English text in the 32 other catalogues, finished: no count
of unfinished messages shows it (the texts of the Cloud account, of the widgets and of dictation, December 2026). This
reads ``i18n/FilterMate_*.ts`` and lists every message that French translates and that ``MOST`` other languages or more
leave as the source. A text made of tokens, of a figure or of an acronym (``RGB``, ``URL: {0}``) is the same everywhere
by right and is not counted.

    python3 scripts/i18n_check_same.py [folder of the .ts]

Exit status 1 when a message is listed. The words one language shares with English (« Status », « Filter ») stay below
the count.
"""
from __future__ import annotations

import glob
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from typing import Dict, List, Tuple

I18N = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "i18n")
MOST = 20
_WORD = re.compile(r"[a-z]{4,}")
_TOKEN = re.compile(r"\{[^{}]*\}|%[0-9n]")


def catalogues(folder: str = I18N) -> Dict[str, Dict[Tuple[str, str], str]]:
    """{language: {(context, source): translation}} of every FilterMate_<language>.ts of ``folder``."""
    found = {}
    for path in sorted(glob.glob(os.path.join(folder, "FilterMate_*.ts"))):
        messages = {}
        for context in ET.parse(path).getroot().iter("context"):
            name = context.findtext("name") or ""
            for message in context.iter("message"):
                messages[(name, message.findtext("source") or "")] = message.findtext("translation") or ""
        found[os.path.basename(path)[len("FilterMate_"):-len(".ts")]] = messages
    return found


def says_something(source: str) -> bool:
    """Whether ``source`` holds a word to translate, once its tokens are taken out."""
    return bool(_WORD.search(_TOKEN.sub(" ", source)))


def left_in_english(found: Dict[str, Dict[Tuple[str, str], str]], most: int = MOST) -> List[Tuple[int, str, str]]:
    """[(languages, context, source)] of the messages French translates and ``most`` other languages or more do not."""
    french = found.get("fr", {})
    same = Counter()
    for language, messages in found.items():
        if language in ("en", "fr"):
            continue
        for key, translation in messages.items():
            if translation == key[1] and french.get(key, key[1]) != key[1] and says_something(key[1]):
                same[key] += 1
    return sorted(((count, context, source) for (context, source), count in same.items() if count >= most), reverse=True)


def main(argv: List[str]) -> int:
    left = left_in_english(catalogues(argv[1] if len(argv) > 1 else I18N))
    for count, context, source in left:
        print(f"{count:3} languages  {context}: {source!r}")
    print(f"{len(left)} message(s) shown in English in {MOST} languages or more")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
