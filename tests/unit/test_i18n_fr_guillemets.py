# -*- coding: utf-8 -*-
"""The French translations keep « and » on their word: a non-breaking space inside the guillemets, never a plain
one, so a line never breaks just after « or just before » (Simon, 20/12/2026: « Oui, espaces insécables »)."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import pytest

pytestmark = pytest.mark.unit

_TS = Path(__file__).resolve().parents[2] / "i18n" / "FilterMate_fr.ts"
_PLAIN = re.compile(r"«[ \u202f]|«(?=[^\s\u00a0])|[ \u202f]»|(?<=[^\s\u00a0])»")


def test_french_guillemets_hold_a_non_breaking_space():
    wrong = []
    for message in ET.parse(_TS).getroot().iter("message"):
        translation = message.find("translation")
        if translation is None:
            continue
        for text in [translation.text] + [form.text for form in translation.iter("numerusform")]:
            if text and _PLAIN.search(text):
                wrong.append(text[:80])
    assert not wrong, f"{len(wrong)} French translations with a plain space at « », as {wrong[:3]}"
