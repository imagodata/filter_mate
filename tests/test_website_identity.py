# -*- coding: utf-8 -*-
"""The site wears the identity of FilterMate: one sheet of tokens, one icon, one bar, one footer.

The tokens (``website/assets/fm-tokens.css``) are the same file, byte for byte, as in the service: the
sheet of the site reads them and names no colour and no family of its own. Every page links the two
sheets, shows the icon in the same bar and ends with the same footer. stdlib and pytest only.
"""
import hashlib
import re
import struct
import zlib
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEBSITE = ROOT / "website"
ASSETS = WEBSITE / "assets"
TOKENS = (ASSETS / "fm-tokens.css").read_text(encoding="utf-8")
CSS = (ASSETS / "fm.css").read_text(encoding="utf-8")
PAGES = sorted(WEBSITE.glob("*.html"))
# The values of the first block of the tokens: the light theme, and the brand values that no theme changes.
LIGHT_TOKENS = dict(re.findall(r"--(fm-[\w-]+):\s*(#[0-9a-f]{6})", re.search(r"\n:root\s*\{([^}]*)\}", TOKENS).group(1)))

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
    # what the sheet adds is derived from the tokens: a family or a colour written there would hide from the above
    own = re.findall(r"(--site-[\w-]+)\s*:\s*([^;]+);", RULES)
    assert len(own) > 20
    for name, value in own:
        assert "var(--fm-" in value or "var(--site-" in value, (name, value)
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
    targets = [re.sub(r"(?<=/contact)\?lang=(?:fr|en)$", "", t) for t in targets]
    return [re.sub(r"\.(?:fr|de|es|it|ja|nl|pl|pt-br|ru|sv|zh-hant|zh-hans)\.html", ".html", t) for t in targets]


@pytest.mark.unit
def test_every_page_links_the_tokens_then_the_sheet():
    assert len(PAGES) == 35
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
                      "https://discord.gg/Z8hsCVndUd", "feedback.html?ref=site-footer", "https://filtermate.cloud/contact")}
    # each language leads to its own pages: French to French, a translated home to itself and to the English pages
    for page in PAGES:
        grid = re.search(r'<div class="footer-inner footer-grid">(.*?)</div>\n    <div class="footer-inner footer-note">',
                         page.read_text(encoding="utf-8"), re.S).group(1)
        local = [target for target in re.findall(r'href="([^"]+)"', grid) if not target.startswith("https://")]
        assert f'filtermate.cloud/contact?lang={"fr" if page.name.endswith(".fr.html") else "en"}"' in grid, page.name
        if page.name.endswith(".fr.html"):
            assert local == ["index.fr.html", "guide.fr.html", "stories.fr.html", "roadmap.fr.html", "cloud.fr.html",
                             "feedback.fr.html?ref=site-footer"], page.name
        else:
            home = page.name if page.name.startswith("index.") else "index.html"
            assert local == [home, "guide.html", "stories.html", "roadmap.html", "cloud.html",
                             "feedback.html?ref=site-footer"], page.name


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
    tokens = LIGHT_TOKENS
    fills = {element.get("id"): element.get("fill") for element in root.iter() if element.get("id")}
    assert fills["disc"] == tokens["fm-disc"]
    assert fills["roads-fill"] == tokens["fm-road-vivid"]
    assert fills["pin-fill"] == tokens["fm-pin-vivid"]
    assert fills["pin-eye"] == "#fff"  # the eye of the pin is filled, so that the icon holds on the ink of the bar


def _png_size(path):
    data = path.read_bytes()[:24]
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR"
    return struct.unpack(">II", data[16:24])


def _png_pixel(path, x, y):
    """One pixel of an 8-bit, non-interlaced RGB or RGBA PNG, read with the standard library."""
    data = path.read_bytes()
    width, height, depth, kind, _, _, interlace = struct.unpack(">IIBBBBB", data[16:29])
    assert depth == 8 and kind in (2, 6) and interlace == 0, path.name
    step = 4 if kind == 6 else 3
    packed, at = b"", 8
    while at < len(data):
        length, name = struct.unpack(">I4s", data[at:at + 8])
        if name == b"IDAT":
            packed += data[at + 8:at + 8 + length]
        at += 12 + length
    raw, stride, before, row = zlib.decompress(packed), width * step, bytes(width * step), b""
    for line in range(y + 1):
        kind_of_filter, row = raw[line * (stride + 1)], bytearray(raw[line * (stride + 1) + 1:(line + 1) * (stride + 1)])
        for i in range(stride):
            left = row[i - step] if i >= step else 0
            up, corner = before[i], (before[i - step] if i >= step else 0)
            if kind_of_filter == 1:
                row[i] = (row[i] + left) & 255
            elif kind_of_filter == 2:
                row[i] = (row[i] + up) & 255
            elif kind_of_filter == 3:
                row[i] = (row[i] + (left + up) // 2) & 255
            elif kind_of_filter == 4:
                nearest = min((left, up, corner), key=lambda v: abs(left + up - corner - v))
                row[i] = (row[i] + nearest) & 255
        before = bytes(row)
    return tuple(row[x * step:(x + 1) * step])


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
    # they are renders of the vector icon: the eye of the pin is filled with white, the corners are empty
    # (the files they replace had the transparent eye of icon.png)
    for name, size in (("favicon.png", 192), ("logo.png", 400)):
        eye = _png_pixel(WEBSITE / name, size // 2, round(size * 82 / 200))
        assert eye[3] == 255 and min(eye[:3]) >= 250, (name, eye)
        assert _png_pixel(WEBSITE / name, 1, 1)[3] == 0, name
        disc = _png_pixel(WEBSITE / name, size // 8, size // 2)
        assert disc == (0x2e, 0x2d, 0x2c, 255), (name, disc)
    # the icon of the plugin itself is not one of them, and keeps its transparent eye
    assert _png_size(ROOT / "icon.png") == (200, 200)
    assert _png_pixel(ROOT / "icon.png", 100, 82)[3] == 0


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
    # the faces are those of the site, word for word but for the path
    for face in re.findall(r"@font-face \{.*?\n\}", fonts, re.S):
        assert face.replace("url('../../website/assets/fonts/", "url('fonts/") in CSS
    named = set(re.findall(r"url\('\.\./\.\./website/assets/fonts/([^']+)'\)", fonts))
    assert len(named) == 10 and all((ASSETS / "fonts" / name).is_file() for name in named)
    assert "//" not in re.sub(r"/\*.*?\*/", "", fonts, flags=re.S).replace("../", "")


@pytest.mark.unit
def test_the_diagrams_copy_the_values_of_the_tokens():
    """An SVG shown as an image cannot read the tokens: scripts/build_combination_diagrams.py copies them."""
    script = (ROOT / "scripts" / "build_combination_diagrams.py").read_text(encoding="utf-8")
    copied = dict(re.findall(r"^([A-Z_]+) = '(#[0-9a-f]{6})'", script, re.M))
    tokens = LIGHT_TOKENS
    assert copied["PAPER"] == tokens["fm-paper"] and copied["INK"] == tokens["fm-disc"]
    assert copied["ON_INK"] == tokens["fm-on-disc"] and copied["ROAD"] == tokens["fm-road-vivid"]
    assert copied["LINE"] == tokens["fm-line"]
    share = int(re.search(r"--site-on-disc-muted: color-mix\(in srgb, var\(--fm-on-disc\) (\d+)%", CSS).group(1))
    light, dark = (tuple(int(tokens[name][i:i + 2], 16) for i in (1, 3, 5)) for name in ("fm-on-disc", "fm-disc"))
    quiet = "#" + "".join(format(round(a * share / 100 + b * (100 - share) / 100), "02x") for a, b in zip(light, dark))
    assert copied["QUIET"] == quiet
    # the files in the site are those the script builds: the old night blue and its paper are gone
    for diagram in sorted((WEBSITE / "img" / "combinations").glob("*.svg")):
        source = diagram.read_text(encoding="utf-8")
        assert copied["INK"] in source and "#16232b" not in source and "#f3f4ef" not in source, diagram.name
