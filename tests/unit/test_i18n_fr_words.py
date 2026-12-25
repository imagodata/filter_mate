# -*- coding: utf-8 -*-
"""The words of the French catalogue, checked as the audit of 23/12/2026 asked (A9): a colon never glued the English
way, the words of the glossary of the same day, the names of the sections left as they are, and no count that
agrees with a noun it does not say (the user on 23/12/2026: counts without agreement, « 28 sur 48 »)."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import pytest

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[2]
_I18N = _ROOT / "i18n"
_FR = _I18N / "FilterMate_fr.ts"

# « Places: Défiltrer »: a colon after a word, without the space French puts before it. Not the colon of an
# address (« https://… ») or of a time (« 12:30 »).
_GLUED = re.compile(r"[^\s\u00a0\u202f:/\d](?<!https)(?<!http):(?=\s|$)")
# « {count} concernées », « {count} {layer} choisis »: a participle right after a figure or a name the sentence
# does not know the gender of. « {0} cible(s) filtrée(s) » says its noun; « {0} trouvé(s) » writes both.
_AGREED = re.compile(r"\}\s(?:concerné|gardé|choisi|affiché|sélectionné|retenu|filtré|trouvé|coché)e?s?(?![\w(])",
                     re.IGNORECASE)
# The noun is said just before, in the same line of the table of the standalone application: « 300 entités, 12
# sélectionnées ».
_NOUN_SAID_BEFORE = {("FilterMateStandalone", ", {0} selected")}
# The glossary of 23/12/2026: « tampon » and never « buffer », « rétablir » and never « refaire », « Duo avec ▸ ».
_OLD_WORDS = ("buffer", "refaire", "s'ouvre avec ▸", "s’ouvre avec ▸")


def _french():
    for context in ET.parse(_FR).getroot().iter("context"):
        name = context.findtext("name")
        for message in context.iter("message"):
            translation = message.find("translation")
            if translation is None:
                continue
            for text in [translation.text] + [form.text for form in translation.iter("numerusform")]:
                if text:
                    yield name, message.findtext("source") or "", text


def test_no_french_colon_is_glued_to_its_word():
    wrong = [text[:80] for _context, _source, text in _french() if _GLUED.search(text)]
    assert not wrong, f"{len(wrong)} French translations with a colon glued to its word, as {wrong[:3]}"


def test_no_french_count_agrees_with_a_noun_it_does_not_say():
    wrong = [text[:80] for context, source, text in _french()
             if _AGREED.search(text) and (context, source) not in _NOUN_SAID_BEFORE]
    assert not wrong, f"{len(wrong)} French counts agree with a noun they do not say, as {wrong[:3]}"


def test_the_words_the_glossary_replaced_are_not_back():
    wrong = [(word, text[:80]) for _context, _source, text in _french() for word in _OLD_WORDS
             if word in text.lower()]
    assert not wrong, f"{len(wrong)} French translations with a word the glossary replaced, as {wrong[:3]}"


def test_the_sentences_of_the_band_count_without_a_participle():
    """« 36 places choisis sur 48 » was read (audit of 23/12/2026): the sign and the colour of the band say whether
    it is chosen or kept, as its short form already did."""
    said = {source: text for context, source, text in _french() if context == "DockChrome"}
    assert said["{count} of {total} {layer} chosen"] == said["{count} of {total} {layer} kept"] \
        == said["{count} of {total} {layer}"] == "{count} {layer} sur {total}"
    assert said["{count} {layer} chosen"] == said["{count} {layer} kept"] == said["{count} {layer}"]
    assert said["{count} matching"] == said["{count} kept"] == "{count} entités"
    assert said["{count} shown"] == "{count} visibles"


def test_the_names_of_the_sections_are_not_translated():
    """« FILTRAGE » and « EXPORT » headed the sections of the stacked dock, beside EXPLORING and AGENT that no
    language translates: the two labels are no longer read by the translator, and no catalogue keeps them."""
    form = (_ROOT / "filter_mate_dockwidget_base.ui").read_text(encoding="utf-8")
    for name in ("FILTERING", "EXPORTING"):
        assert f'<string notr="true">{name}</string>' in form
        assert f"<string>{name}</string>" not in form
    kept = []
    for catalogue in sorted(_I18N.glob("FilterMate_*.ts")):
        for context in ET.parse(catalogue).getroot().iter("context"):
            if context.findtext("name") != "FilterMateDockWidgetBase":
                continue
            kept += [(catalogue.name, message.findtext("source")) for message in context.iter("message")
                     if message.findtext("source") in ("FILTERING", "EXPORTING")]
    assert not kept, kept
