# -*- coding: utf-8 -*-
"""The site wears the identity of FilterMate: one sheet of tokens, one icon, one bar, one footer.

The tokens (``website/assets/fm-tokens.css``) are the same file, byte for byte, as in the service: the
sheet of the site reads them and names no colour and no family of its own. Every page links the two
sheets, shows the icon in the same bar and ends with the same footer. stdlib and pytest only.
"""
import hashlib
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEBSITE = ROOT / "website"
ASSETS = WEBSITE / "assets"
TOKENS = (ASSETS / "fm-tokens.css").read_text(encoding="utf-8")
CSS = (ASSETS / "fm.css").read_text(encoding="utf-8")
PAGES = sorted(WEBSITE.glob("*.html"))

# The sheet without its comments and without the declarations of the font files.
RULES = re.sub(r"@font-face\s*\{[^}]*\}", "", re.sub(r"/\*.*?\*/", "", CSS, flags=re.S))
NAMED_COLOURS = ("white|black|red|green|blue|yellow|orange|purple|violet|pink|gray|grey|silver|gold|navy|teal|"
                 "cyan|magenta|brown|beige|ivory|crimson|tomato|coral|salmon|indigo|olive|maroon|lime|aqua|fuchsia")


@pytest.mark.unit
def test_the_tokens_are_the_file_shared_with_the_service():
    """A change of the tokens is made in both repositories, or not at all: this hash is the appointment."""
    digest = hashlib.sha256((ASSETS / "fm-tokens.css").read_bytes()).hexdigest()
    assert digest == "a28a4c2fef457f09ea0259edc1ce4fcdbe515114beb6eed00848abdd9afb42b9"


@pytest.mark.unit
def test_the_sheet_of_the_site_names_no_colour():
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", RULES)
    assert not re.findall(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(", RULES)
    for value in re.findall(r":\s*([^;{}]+)[;}]", RULES):
        assert not re.search(r"(?<![\w-])(?:" + NAMED_COLOURS + r")(?![\w-])", value), value


@pytest.mark.unit
def test_the_sheet_of_the_site_names_no_family():
    assert "font-family" not in RULES
    faces = ("var(--fm-display)", "var(--fm-body)", "var(--fm-mono)", "var(--site-display)")
    shorthands = re.findall(r"(?<![\w-])font:\s*([^;}]+)", RULES)
    assert len(shorthands) > 40
    for value in shorthands:
        assert value.strip() == "inherit" or value.strip().endswith(faces), value
    # the two families the font files declare are those of the tokens
    assert set(re.findall(r"font-family: '([^']+)'", CSS)) == {"Barlow", "Barlow Condensed"}
    assert "'Barlow Condensed'" in TOKENS and "'Barlow'" in TOKENS


@pytest.mark.unit
def test_every_variable_the_sheet_reads_exists():
    """A token misspelt or an old variable of the site left behind would paint nothing."""
    defined = set(re.findall(r"(--[\w-]+)\s*:", TOKENS)) | set(re.findall(r"(--[\w-]+)\s*:", RULES))
    set_by_script = {"--reveal-delay"}
    assert "'--reveal-delay'" in (ASSETS / "fm.js").read_text(encoding="utf-8")
    read = set(re.findall(r"var\((--[\w-]+)", RULES))
    assert read - defined - set_by_script == set()
    # what the sheet adds to the tokens is its own, and derived from them
    own = set(re.findall(r"(--[\w-]+)\s*:", RULES))
    assert not {name for name in own if name.startswith("--fm-")}
    old = {"--ink", "--select", "--select-deep", "--water", "--qgis", "--icon-purple", "--bg", "--bg-2", "--text",
           "--text-2", "--link", "--rule", "--display", "--body", "--on-ink", "--on-ink-2"}
    assert not (own | read) & old


@pytest.mark.unit
def test_no_gradient_and_no_shadow():
    assert not re.search(r"box-shadow|text-shadow|drop-shadow", RULES)
    gradients = re.findall(r"[\w-]*gradient\([^;]*", RULES)
    # the only one is a rule with a hard stop: a short road, then the line
    assert gradients and all(
        re.fullmatch(r"linear-gradient\(90deg, var\(--[\w-]+\) 0 ([\d.]+rem), var\(--[\w-]+\) \1\)", g) for g in gradients
    ), gradients


def _nav(source):
    return re.search(r"<nav class=\"nav\".*?</nav>", source, re.S)


def _hrefs(block):
    """The targets of a block, without what a language changes."""
    targets = re.findall(r'href="([^"]+)"', block)
    return [re.sub(r"\.(?:fr|de|es|it|ja|nl|pl|pt-br|ru|sv|zh-hant|zh-hans)\.html", ".html", t) for t in targets]


@pytest.mark.unit
def test_every_page_links_the_tokens_then_the_sheet():
    assert len(PAGES) == 31
    for page in PAGES:
        source = page.read_text(encoding="utf-8")
        assert ('    <link rel="stylesheet" href="assets/fm-tokens.css">\n'
                '    <link rel="stylesheet" href="assets/fm.css">\n') in source, page.name
        assert source.count('rel="stylesheet"') == 2, page.name
        assert '<link rel="icon" type="image/svg+xml" href="assets/filtermate-icon.svg" sizes="any">' in source, page.name


@pytest.mark.unit
def test_every_page_wears_the_same_bar():
    brand = '<img src="assets/filtermate-icon.svg" alt="" width="32" height="32">FilterMate</a>'
    for page in PAGES:
        source = page.read_text(encoding="utf-8")
        assert source.count("<nav ") == 1 and _nav(source), page.name
        nav = _nav(source).group(0)
        assert re.search(r'<a href="index[^"]*\.html" class="nav-brand"[^>]*>' + re.escape(brand), nav), page.name
        assert 'class="nav-toggle"' in nav and '<ul class="nav-links" id="navLinks">' in nav, page.name
        links = re.sub(r'<(details class="language-menu"|span class="lang").*?</(?:details|span)>', "", nav, flags=re.S)
        assert _hrefs(links)[1:] == ["guide.html", "stories.html", "roadmap.html", "cloud.html",
                                     "https://github.com/imagodata/filter_mate",
                                     "https://plugins.qgis.org/plugins/filter_mate/"], page.name
        assert re.search(r'class="(?:language-menu|lang)"', nav), page.name
        # the one full button of the bar is the installation
        assert nav.count("btn-primary") == 1, page.name
        assert '<a class="btn btn-primary" href="https://plugins.qgis.org/plugins/filter_mate/">' in nav, page.name
        # nothing of the old bar: the raster logo, the state over a video
        assert "logo.png" not in source and "on-video" not in source, page.name


@pytest.mark.unit
def test_every_page_ends_with_the_same_footer():
    grids = set()
    for page in PAGES:
        source = page.read_text(encoding="utf-8")
        assert source.count("<footer") == 1, page.name
        footer = re.search(r'<footer class="site-footer">.*?</footer>', source, re.S)
        assert footer, page.name
        grid = re.search(r'<div class="footer-inner footer-grid">(.*?)</div>\n    <div class="footer-inner footer-note">',
                         footer.group(0), re.S)
        assert grid, page.name
        assert 'class="nav-brand"><img src="assets/filtermate-icon.svg" alt="" width="32" height="32">FilterMate</a>' in grid.group(1), page.name
        grids.add(tuple(_hrefs(grid.group(1))))
        # the footer spans the page: it is not inside the column of the text
        assert source.index("</main>") < footer.start(), page.name
        assert "home-footer" not in source and "doc-foot" not in source, page.name
    assert grids == {("index.html", "guide.html", "stories.html", "roadmap.html", "cloud.html",
                      "https://github.com/imagodata/filter_mate", "https://github.com/imagodata/filter_mate/issues",
                      "https://discord.gg/9DNbuVYQ", "feedback.html?ref=site-footer")}


@pytest.mark.unit
def test_the_icon_is_a_small_hand_written_vector():
    path = ASSETS / "filtermate-icon.svg"
    assert path.stat().st_size < 4096
    source = path.read_text(encoding="utf-8")
    root = ET.fromstring(source)
    svg = "{http://www.w3.org/2000/svg}"
    assert root.tag == svg + "svg" and root.get("viewBox") == "0 0 200 200"
    # shapes that every reader draws the same way: no clip, no reference, no style sheet, no tool namespace
    assert {element.tag for element in root.iter()} == {svg + name for name in ("svg", "title", "g", "circle", "path")}
    assert not re.search(r"href|style=|xmlns:|<metadata|<defs", source)
    ids = {element.get("id") for element in root.iter() if element.get("id")}
    assert {"disc", "roads", "pin", "pin-eye"} <= ids
    tokens = dict(re.findall(r"--(fm-[\w-]+):\s*(#[0-9a-f]{6})", TOKENS))
    fills = {element.get("id"): element.get("fill") for element in root.iter() if element.get("id")}
    assert fills["disc"] == tokens["fm-disc"]
    assert fills["roads-fill"] == tokens["fm-road-vivid"]
    assert fills["pin-fill"] == tokens["fm-pin-vivid"]
    assert fills["pin-eye"] == "#fff"  # the eye of the pin is filled, so that the icon holds on the ink of the bar


def _png_size(path):
    data = path.read_bytes()[:24]
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR"
    return struct.unpack(">II", data[16:24])


@pytest.mark.unit
def test_the_icon_files_of_the_site_keep_their_paths_and_sizes():
    """Written by scripts/build_site_icons.py from the vector icon; other pages and the service link them."""
    assert _png_size(WEBSITE / "favicon.png") == (192, 192)
    assert _png_size(WEBSITE / "apple-touch-icon.png") == (180, 180)
    assert _png_size(WEBSITE / "logo.png") == (400, 400)
    data = (WEBSITE / "favicon.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1)
    sizes = {data[6 + 16 * i] or 256 for i in range(count)}
    assert sizes == {16, 32, 48}
    # the icon of the plugin itself is not one of them
    assert _png_size(ROOT / "icon.png") == (200, 200)


@pytest.mark.unit
def test_the_share_images_read_the_tokens_and_the_fonts_of_the_site():
    folder = ROOT / "scripts" / "share_images"
    for name in ("directions.html", "directions-4x5.html", "directions-4x5.fr.html"):
        source = (folder / name).read_text(encoding="utf-8")
        style = source.split("</style>")[0]
        assert '<link rel="stylesheet" href="../../website/assets/fm-tokens.css">' in source, name
        assert 'data-theme="light"' in source, name  # a link preview is never dark
        assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", style), name
        assert not re.search(r"""(?:href|src|url\()\s*=?\s*['"]?(?:https?:)?//""", source), name
    fonts = (folder / "fonts.css").read_text(encoding="utf-8")
    named = set(re.findall(r"url\('\.\./\.\./website/assets/fonts/([^']+)'\)", fonts))
    assert len(named) == 10 and all((ASSETS / "fonts" / name).is_file() for name in named)
    assert "//" not in re.sub(r"/\*.*?\*/", "", fonts, flags=re.S).replace("../", "")
