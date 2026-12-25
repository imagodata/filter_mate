# -*- coding: utf-8 -*-
"""The site tells no third party of a visit, but for the audience measure the privacy page names.

stdlib and pytest only, no browser needed. What the forms do on a click: scripts/tests/site_forms.test.cjs.
"""
import re
from pathlib import Path

WEBSITE = Path(__file__).resolve().parent.parent / "website"
MEASURE = "https://static.cloudflareinsights.com/beacon.min.js"
# What a browser fetches by itself when it opens the page; a link to follow is not in it.
FETCHED = re.compile(r'<(?:script|img|iframe|source|video|audio|embed|input|track)\b[^>]*?\s(?:src|srcset|poster)="((?:https?:)?//[^"]+)"')
LINKED = re.compile(r"<link\b[^>]*>")
PASSIVE = ("canonical", "alternate")


def test_no_page_loads_anything_from_a_third_party_but_the_audience_measure():
    pages = sorted(WEBSITE.glob("*.html"))
    assert len(pages) > 25
    for page in pages:
        source = page.read_text(encoding="utf-8")
        assert set(FETCHED.findall(source)) <= {MEASURE}, page.name
        for link in LINKED.findall(source):
            if re.search(r'href="(?:https?:)?//', link):
                assert re.search(r'rel="([^"]+)"', link) and re.search(r'rel="([^"]+)"', link)[1] in PASSIVE, (page.name, link)


def test_the_style_sheet_brings_its_own_fonts():
    source = (WEBSITE / "assets/fm.css").read_text(encoding="utf-8")
    assert not re.search(r"""@import|url\(\s*['"]?(?:https?:)?//""", source)
    named = set(re.findall(r"url\('fonts/([^']+)'\)", source))
    kept = {path.name for path in (WEBSITE / "assets/fonts").glob("*.woff2")}
    assert named == kept and len(kept) == 14
    assert all((WEBSITE / "assets/fonts" / name).read_bytes()[:4] == b"wOF2" for name in kept)
    # The Open Font License travels with the files.
    assert "SIL Open Font License, Version 1.1" in (WEBSITE / "assets/fonts/OFL.txt").read_text(encoding="utf-8")


def test_the_privacy_page_and_the_forms_say_what_tally_keeps():
    page = lambda name: (WEBSITE / name).read_text(encoding="utf-8")
    script = page("assets/fm-forms.js")
    for button, names in (("Afficher le formulaire", ("confidentialite.fr.html",)), ("Show the form", ("privacy.html",))):
        assert f"show: '{button}'" in script and all(button in page(name) for name in names)
    for name in ("confidentialite.fr.html", "privacy.html", "feedback.fr.html", "feedback.html"):
        assert "Tally" in page(name) and "Sentry" in page(name), name
