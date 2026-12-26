# -*- coding: utf-8 -*-
"""
Website contrast + theme-switch regression tests.

The colours of the site are the identity tokens of FilterMate
(``website/assets/fm-tokens.css``, the same file as in the service). The sheet
of the site, ``fm.css``, reads them and names no colour of its own. These tests
resolve the foreground/background pairs the site actually uses, in the light
and in the dark theme, and check their contrast ratios (4.5:1 for text, 3:1
for a focus ring or a mark) -- plus the JS/CSS wiring of the theme switch and
the always-light frame of the Tally forms. stdlib only, no browser needed.
"""
import re
from pathlib import Path

import pytest

WEBSITE = Path(__file__).resolve().parent.parent / "website" / "assets"
TOKENS = (WEBSITE / "fm-tokens.css").read_text(encoding="utf-8")
CSS = (WEBSITE / "fm.css").read_text(encoding="utf-8")
FM_JS = (WEBSITE / "fm.js").read_text(encoding="utf-8")
FM_FORMS_JS = (WEBSITE / "fm-forms.js").read_text(encoding="utf-8")


def _block_vars(css, selector_pattern):
    """Return {var: value} for the first block matching selector_pattern."""
    match = re.search(selector_pattern + r"\s*\{([^}]*)\}", css)
    assert match, f"CSS block not found: {selector_pattern}"
    return {name: value.strip() for name, value in re.findall(r"--([\w-]+)\s*:\s*([^;]+);", match.group(1))}


def _channel(value):
    value /= 255.0
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _rgb(hex_color):
    hex_color = hex_color.strip().lstrip("#")
    if len(hex_color) == 3:
        hex_color = "".join(c * 2 for c in hex_color)
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def _luminance(rgb):
    red, green, blue = rgb
    return 0.2126 * _channel(red) + 0.7152 * _channel(green) + 0.0722 * _channel(blue)


def ratio(foreground, background):
    """WCAG contrast ratio of two (r, g, b) colours."""
    lighter = max(_luminance(foreground), _luminance(background))
    darker = min(_luminance(foreground), _luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


def mix(first, share, second):
    """``color-mix(in srgb, first share%, second)`` of two (r, g, b) colours."""
    return tuple(a * share / 100 + b * (100 - share) / 100 for a, b in zip(first, second))


LIGHT = _block_vars(TOKENS, r"\n:root")
DARK_SWITCH = _block_vars(TOKENS, r":root\[data-theme=\"dark\"\]")
DARK_SYSTEM = _block_vars(TOKENS, r":root:not\(\[data-theme=\"light\"\]\)")
THEMES = {"light": LIGHT, "dark": {**LIGHT, **DARK_SWITCH}}
SITE = _block_vars(CSS, r"\n:root")


def _share(name):
    """The percentage of the first colour in a ``color-mix`` variable of fm.css."""
    return int(re.search(r"(\d+)%", SITE[name]).group(1))


def colour(theme, name):
    """A token as (r, g, b), or one of the colours fm.css derives from the tokens."""
    tokens = THEMES[theme]
    if name in ("site-on-disc-muted", "site-disc-line"):
        return mix(_rgb(tokens["fm-on-disc"]), _share(name), _rgb(tokens["fm-disc"]))
    if name == "veil-on-white-footage":  # the worst a video can put behind the text of the hero
        return mix(_rgb(tokens["fm-disc"]), _share("site-disc-veil"), (255, 255, 255))
    if name == "plate-on-white-footage":
        return mix(_rgb(tokens["fm-disc"]), _share("site-disc-plate"), (255, 255, 255))
    return _rgb(tokens[name])


# (foreground, background, minimum ratio): what the sheet of the site puts on what.
PAIRS = [
    ("fm-ink", "fm-paper", 4.5),  # body text
    ("fm-ink", "fm-card", 4.5),  # text on cards and card bands
    ("fm-muted", "fm-paper", 4.5),  # secondary text, kickers, step numbers
    ("fm-muted", "fm-card", 4.5),
    ("fm-road", "fm-paper", 4.5),  # links
    ("fm-road", "fm-card", 4.5),
    ("fm-road", "fm-road-soft", 4.5),  # a link in a tip
    ("fm-ink", "fm-road-soft", 4.5),  # badges, tips, the result of a recipe
    ("fm-ink", "fm-info-soft", 4.5),  # the text of a note
    ("fm-ink", "fm-wait-soft", 4.5),  # the text of a warning and of the draft banner
    ("fm-wait", "fm-wait-soft", 4.5),  # what is left to write on a draft page
    ("fm-done", "fm-done-soft", 4.5),  # a milestone reached
    ("fm-info", "fm-info-soft", 4.5),  # the first words of a note
    ("fm-road", "fm-info-soft", 4.5),  # a link in a note, in a warning
    ("fm-road", "fm-wait-soft", 4.5),
    ("fm-muted", "fm-road-soft", 4.5),  # secondary text in a tip, a note, a warning
    ("fm-muted", "fm-info-soft", 4.5),
    ("fm-muted", "fm-wait-soft", 4.5),
    ("fm-paper", "fm-ink", 4.5),  # numbers and labels on a plate of ink
    ("fm-on-action", "fm-action", 4.5),  # the one full button
    ("fm-on-action", "fm-action-hover", 4.5),
    ("fm-on-disc", "fm-disc", 4.5),  # the bar, the footer, the dark bands, code
    ("site-on-disc-muted", "fm-disc", 4.5),  # their secondary text
    ("fm-road-vivid", "fm-disc", 4.5),  # their links
    ("fm-on-disc", "site-disc-line", 4.5),  # the language in use, in the menu of the bar
    ("fm-disc", "fm-on-disc", 4.5),  # the same without color-mix, and the light plate of a form
    ("fm-pin-vivid", "fm-disc", 3.0),  # the mark under the current link of the bar
    ("fm-on-disc", "veil-on-white-footage", 4.5),  # the hero over its video
    ("fm-on-disc", "plate-on-white-footage", 4.5),  # a credit or a label over footage
    ("fm-road", "fm-paper", 3.0),  # the focus ring
    ("fm-road", "fm-card", 3.0),
    ("fm-road-vivid", "fm-disc", 3.0),  # the focus ring on the disc
]


@pytest.mark.unit
@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("fg,bg,minimum", PAIRS)
def test_contrast_of_what_the_site_uses(theme, fg, bg, minimum):
    value = ratio(colour(theme, fg), colour(theme, bg))
    assert value >= minimum, f"{theme}: {fg} on {bg} is {value:.2f}, under {minimum}"


@pytest.mark.unit
def test_a_block_of_ink_keeps_a_visible_focus_ring():
    """A zone of ink changes the cyan of links and focus to the vivid one, which does not show on paper. A zone
    that takes the focus itself draws its ring outside, on the page: it must say where the ring goes."""
    zone = re.search(r"\n([^{}]+)\{[^}]*--site-link: var\(--fm-road-vivid\)", re.sub(r"/\*.*?\*/", "", CSS, flags=re.S))
    blocks = {selector.strip() for selector in zone.group(1).split(",")}
    assert {".nav", ".site-footer", ".example-media", ".back-to-top", "pre"} <= blocks
    # the three a keyboard can reach as a whole
    assert ".example-media:focus-visible { outline-color: var(--fm-road); }" in CSS
    assert ".back-to-top:focus-visible, pre:focus-visible { outline-offset: -4px; }" in CSS
    # and a card does not cut the ring of its picture
    card = re.search(r"\.example-card\s*\{([^}]*)\}", CSS).group(1)
    assert "overflow" not in card
    # light theme: the vivid cyan on paper is what the rules above avoid
    assert ratio(colour("light", "fm-road-vivid"), colour("light", "fm-paper")) < 3.0


@pytest.mark.unit
def test_dark_theme_is_the_same_by_the_switch_and_by_the_system():
    """The switch of the bar and ``prefers-color-scheme`` give the same dark colours."""
    assert DARK_SWITCH == DARK_SYSTEM and len(DARK_SWITCH) >= 18
    assert "@media (prefers-color-scheme: dark)" in TOKENS
    assert len(re.findall(r"color-scheme: dark;", TOKENS)) == 2 and len(re.findall(r"color-scheme: light;", TOKENS)) == 1


@pytest.mark.unit
def test_pin_never_carries_white_text():
    """The vivid red of the pin is a mark: the full button uses the action colour, which holds 4.5:1."""
    assert ratio((255, 255, 255), colour("light", "fm-pin-vivid")) < 4.5
    for selector in (r"\.btn-primary", r"\.btn-primary:hover"):
        block = re.search(selector + r"\s*\{([^}]*)\}", CSS)
        assert block and "--fm-pin-vivid" not in block.group(1)
    primary = re.search(r"\.btn-primary\s*\{([^}]*)\}", CSS).group(1)
    assert "background: var(--fm-action)" in primary and "color: var(--fm-on-action)" in primary
    # elsewhere the pin is a stroke or a border; its only fill is a dot of 11 px that holds no text
    filled = [selector.strip() for selector, block in re.findall(r"([^{}]+)\{([^}]*--fm-pin-vivid[^}]*)\}", CSS)
              if "background" in block]
    assert filled == [".scroll-rail a.active"]
    dot = re.search(r"\.scroll-rail a\s*\{([^}]*)\}", CSS).group(1)
    assert "width: 11px" in dot and "height: 11px" in dot


@pytest.mark.unit
def test_step_number_is_readable_text():
    """``.step-number`` once used the colour of a rule (≈1.4:1); it reads as secondary text."""
    match = re.search(r"\.step-number\s*\{([^}]*)\}", CSS)
    assert match and "var(--site-muted)" in match.group(1)
    assert SITE["site-muted"] == "var(--fm-muted)"


@pytest.mark.unit
def test_tally_embeds_always_framed_light():
    """Feedback forms: Tally renders LIGHT (dashboard theme, no URL override),
    so the embed URL carries no theme= and the box is always light."""
    assert "theme=" not in FM_FORMS_JS.replace("data-tally-theme", "")
    assert 'setAttribute(\'data-tally-theme\', \'light\')' in FM_FORMS_JS
    frame = re.search(r"\.cloud-form\[data-tally-theme=\"light\"\]\s*\{([^}]*)\}", CSS)
    assert frame and "background: var(--site-light)" in frame.group(1) and "color-scheme: light" in frame.group(1)
    # on that plate the roles are the ink of the disc, whatever the theme of the site
    for role in ("--site-text", "--site-muted", "--site-link"):
        assert role + ": var(--fm-disc);" in frame.group(1)
    # the light surface is a brand value, the same in both themes
    assert SITE["site-light"] == "var(--fm-on-disc)" and "fm-on-disc" not in DARK_SWITCH
    assert ratio(colour("light", "fm-disc"), colour("light", "fm-on-disc")) >= 4.5


@pytest.mark.unit
def test_theme_switch_wiring():
    """Nav switch: persisted choice, data-theme, no reload of answered forms."""
    assert "filtermate-theme" in FM_JS  # localStorage key
    assert "dataset.theme" in FM_JS  # drives CSS + footage + forms
    assert "theme-toggle" in FM_JS and ".theme-toggle" in CSS
    assert "aria-pressed" in FM_JS
    assert "prefers-color-scheme" in FM_JS  # OS fallback
    # Loaded Tally iframes keep their src (switching never wipes an answer):
    # fm.js only tags the box, it never rewrites an embed URL.
    assert "setAttribute('data-tally-src'" not in FM_JS
    assert 'setAttribute(\'data-tally-theme\', \'light\')' in FM_JS
