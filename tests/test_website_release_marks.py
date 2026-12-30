# -*- coding: utf-8 -*-
"""What is not ready to publish on the site is marked, counted, and kept away from search engines.

stdlib and pytest only, no browser needed.
"""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEBSITE = ROOT / "website"
_spec = importlib.util.spec_from_file_location("site_release_check", ROOT / "scripts" / "site_release_check.py")
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


def _page(name):
    return (WEBSITE / name).read_text(encoding="utf-8")


def test_the_check_counts_each_mark_and_only_marks(tmp_path):
    (tmp_path / "a.html").write_text(
        '<p data-draft>x</p><span data-provisional>1</span><span data-provisional>2</span>'
        '<mark data-todo="">[y]</mark><p>data-draft said in a text</p><p class="data-todo-like">z</p>', encoding="utf-8")
    (tmp_path / "b.html").write_text("<p>ready</p>", encoding="utf-8")
    (tmp_path / "notes.md").write_text("<p data-draft>", encoding="utf-8")
    assert check.pending(tmp_path) == [("a.html", "data-draft", 1), ("a.html", "data-provisional", 2),
                                       ("a.html", "data-todo", 1)]


def test_a_draft_page_is_kept_from_search_engines_and_from_the_sitemap():
    sitemap = _page("sitemap.xml") if (WEBSITE / "sitemap.xml").exists() else ""
    drafts = {page for page, mark, _ in check.pending() if mark == "data-draft"}
    for name in drafts:
        source = _page(name)
        assert '<meta name="robots" content="noindex">' in source, name
        assert "/" + name + "<" not in sitemap, name
        # A reader who lands on it is told, in the page itself.
        assert re.search(r'class="draft-banner" data-draft>', source), name
    # The other way round: a page that shows the banner of a draft is one the check counts.
    assert {path.name for path in WEBSITE.glob("*.html") if 'class="draft-banner"' in _page(path.name)} <= drafts
    # A blank to fill only ever sits in a draft. None of the above asks for a draft to exist: once the last one is
    # validated, what remains is that no blank and no banner stays behind.
    assert {page for page, mark, _ in check.pending() if mark == "data-todo"} <= drafts


def test_the_two_pricing_pages_say_the_same_offer():
    french, english = _page("cloud.fr.html"), _page("cloud.html")
    # Every figure of « what a unit buys »: the table, and the note that says where they come from.
    units = lambda source: source[source.index('id="units"'):source.index('id="change"')]
    figures = lambda source: [re.sub(r"[^0-9]", "", value) for value in
                              re.findall(r"\d+(?:[.,\u00a0\u202f ]\d+)*", re.sub(r"<[^>]*>", "|", units(source)))]
    assert figures(french) == figures(english) and len(figures(french)) >= 12
    for source, thousand in ((french, "1 500"), (english, "1,500")):
        assert f"{thousand} " in source and "data-provisional" not in source
        assert source.count('class="tier-price"') == 3
        assert len(re.findall(r"<details[^>]*><summary>", source)) == 8
    later = '<span data-only="sales-closed">{}</span></small>'
    for price in ("9", "29"):
        assert f'{price} € <small><span data-only="vat-charged">HT </span>par mois' + later.format(", à l’ouverture des ventes") in french
        assert f'€{price} <small>per month<span data-only="vat-charged"> excl. VAT</span>' + later.format(", once sales open") in english


@pytest.mark.parametrize("french_name, english_name, sections", [
    ("confidentialite.fr.html", "privacy.html", 11), ("cgv.fr.html", "terms.html", 16),
    ("mentions-legales.fr.html", "legal-notice.html", 4)])
def test_a_legal_page_says_the_same_in_french_and_in_english(french_name, english_name, sections):
    french, english = _page(french_name), _page(english_name)
    body = lambda source: source[source.index('<div class="container legal">'):source.index("</main>")]
    # The same sections, each with as many paragraphs, the same blanks and figures: a change to one is due to the other.
    shape = lambda source: [(part.count("<p>"), re.findall(r'<mark data-todo="(\w+)">', part), re.findall(r"\d+", part))
                            for part in body(source).split("<h2>")[1:]]
    assert shape(french) == shape(english) and len(shape(french)) == sections
    assert f'href="{english_name}" hreflang="en"' in french and f'href="{french_name}" hreflang="fr"' in english


def test_every_local_link_of_the_new_pages_leads_to_a_page():
    for name in ("cloud.html", "cloud.fr.html", "teams.html", "equipes.fr.html", "cgv.fr.html",
                 "mentions-legales.fr.html", "confidentialite.fr.html", "privacy.html", "terms.html",
                 "legal-notice.html"):
        for target in re.findall(r'href="([^"#?:]+\.(?:html|png|ico|css))[#?"]', _page(name)):
            assert (WEBSITE / target).exists(), (name, target)
