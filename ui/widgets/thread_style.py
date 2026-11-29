# -*- coding: utf-8 -*-
"""The look of the lines of the AGENT thread, in one place (grammar: docs/AGENT_THREAD_GRAMMAR.md).

Pure functions on the color tokens of the plugin theme (``ui/styles/mockup_design.TOKENS``) and on its spacing scale
(``SPACING``): no Qt here, so the contrast of every pair can be tested for both themes. A card asks this module for
its frame (one of three levels), its texts (kind, title, body, consequence) and its buttons (one of four roles); it
never writes a color of its own.

Levels (how much a line asks of the user):

* ``HOLD``: the turn waits for an answer (permission, question). Accent border, raised.
* ``DONE``: a change made, which can be undone. Quiet grey frame.
* ``OFFER``: an optional proposal. Dashed border, no fill: it reads as not yet part of the conversation.
* ``ERROR``: a request that failed. Tinted with the danger color of the theme.

Roles of a button: ``PRIMARY`` (the action the card is about, one per card), ``NEUTRAL`` (another action),
``REFUSE`` (no, not now: same shape as neutral, muted text), ``LINK`` (flat, accent text: a small action on a done
line, or a way out to the settings).
"""
from __future__ import annotations

from typing import Dict

from ..styles.mockup_design import SPACING, TOKENS

HOLD, DONE, OFFER, ERROR = "hold", "done", "offer", "error"
PRIMARY, NEUTRAL, REFUSE, LINK = "primary", "neutral", "refuse", "link"

GAP = SPACING["fm_gap"]  # between two widgets of a card
INSET = SPACING["fm_inset"]  # the frame of a card -> its widgets
BLOCK = SPACING["fm_block"]  # between two lines of the thread
RADIUS = 6  # px, every frame and every button

FONT_TITLE, FONT_BODY, FONT_SMALL = 12, 12, 11  # px, the cards
FONT_CONVERSATION = 13  # px, what is said in the conversation: the bubble of the user and the answer


def _whole(palette: Dict[str, str]) -> Dict[str, str]:
    """``palette`` with the tokens it lacks (a partial palette: a test, a caller with a few colors) from the light theme."""
    return palette if all(key in palette for key in TOKENS["light"]) else {**TOKENS["light"], **palette}


def _channels(color: str):
    color = color.lstrip("#")
    return tuple(int(color[index:index + 2], 16) for index in (0, 2, 4))


def mix(first: str, second: str, share: float) -> str:
    """``first`` with ``share`` (0 to 1) of ``second`` blended in, as ``#rrggbb``."""
    a, b = _channels(first), _channels(second)
    return "#" + "".join(f"{round(x + (y - x) * share):02x}" for x, y in zip(a, b))


def _luminance(color: str) -> float:
    def linear(value: int) -> float:
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    r, g, b = (linear(v) for v in _channels(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(first: str, second: str) -> float:
    """WCAG contrast ratio of two colors (1 to 21)."""
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def done_color(palette: Dict[str, str]) -> str:
    """The green of a step or a change that went well (the point cloud text of the theme: dark on light, light on dark)."""
    palette = _whole(palette)
    return palette["fm_strip_point_cloud_text"]


def edge(palette: Dict[str, str]) -> str:
    """The line of a dashed frame and of a neutral button: most of the way between the border of a group and the muted text, so it
    keeps 3:1 against the surface (the borders of the groups, made to be quiet, do not)."""
    palette = _whole(palette)
    return mix(palette["fm_group_border_on"], palette["fm_text_muted"], 0.6)


def error_colors(palette: Dict[str, str], dark: bool):
    """``(background, border, text)`` of an error line: the danger color of the theme blended into the list color."""
    palette = _whole(palette)
    background = mix(palette["fm_list"], palette["fm_danger"], 0.20 if dark else 0.07)
    border = mix(palette["fm_group_border"], palette["fm_danger"], 0.55)
    text = mix(palette["fm_text"], palette["fm_danger"], 0.18 if dark else 0.35)
    return background, border, text


def frame(level: str, name: str, palette: Dict[str, str], dark: bool) -> str:
    """The stylesheet of the frame ``name`` of a line of this level (its labels get no frame of their own)."""
    palette = _whole(palette)
    if level == HOLD:
        look = f"background: {palette['fm_list']}; border: 1px solid {palette['fm_accent']};"
    elif level == OFFER:
        look = f"background: transparent; border: 1px dashed {edge(palette)};"
    elif level == ERROR:
        background, border, _text = error_colors(palette, dark)
        look = f"background: {background}; border: 1px solid {border};"
    else:
        look = f"background: {palette['fm_group']}; border: 1px solid {palette['fm_group_border']};"
    return (f"QFrame#{name} {{ {look} border-radius: {RADIUS}px; }} QFrame#{name} QLabel {{ background: transparent;"
            " border: none; padding: 0px; }")


def text(kind: str, palette: Dict[str, str], dark: bool = False, level: str = DONE) -> str:
    """The stylesheet of a text of a card: ``kind`` (the nature of the card, small and bold), ``title``, ``body``,
    ``consequence`` (what happens next, muted) or ``muted``."""
    palette = _whole(palette)
    if kind == "kind":
        color = palette["fm_accent"] if level == HOLD else palette["fm_text_muted"]
        return f"font-size: {FONT_SMALL}px; font-weight: 600; color: {color};"
    if kind == "title":
        color = error_colors(palette, dark)[2] if level == ERROR else palette["fm_text"]
        return f"font-size: {FONT_TITLE}px; font-weight: 600; color: {color};"
    if kind == "body":
        return f"font-size: {FONT_BODY}px; color: {palette['fm_text']};"
    return f"font-size: {FONT_SMALL}px; color: {palette['fm_text_muted']};"


def chip(palette: Dict[str, str]) -> str:
    """A small label on a card that names what the next line is (a question's header, the kind of a permission)."""
    palette = _whole(palette)
    return (f"background: {palette['fm_active']}; color: {palette['fm_text']}; border-radius: 4px; padding: 1px 6px;"
            f" font-size: {FONT_SMALL}px; font-weight: 600;")


def bubble(palette: Dict[str, str]) -> str:
    """The bubble of a request of the user."""
    palette = _whole(palette)
    return (f"QLabel#label_agent_request {{ background: {palette['fm_active']}; color: {palette['fm_text']};"
            f" font-size: {FONT_CONVERSATION}px; border-top-left-radius: 10px; border-top-right-radius: 10px;"
            f" border-bottom-left-radius: 10px; border-bottom-right-radius: 2px; padding: {GAP}px {INSET + 2}px; }}")


def field(palette: Dict[str, str]) -> str:
    """A line edit on a card."""
    palette = _whole(palette)
    return (f"QLineEdit {{ font-size: {FONT_BODY}px; color: {palette['fm_text']}; background: {palette['fm_field']};"
            f" border: 1px solid {palette['fm_field_border']}; border-radius: 4px; padding: 2px {GAP}px; }}")


def button(role: str, palette: Dict[str, str], dark: bool = False, danger: bool = False) -> str:
    """The stylesheet of a button of this role. ``danger``: a neutral button of an error card takes its colors."""
    palette = _whole(palette)
    disabled = (f" QPushButton:disabled {{ color: {palette['fm_text_disabled']}; border-color:"
                f" {palette['fm_group_border']}; }}")
    if role == PRIMARY:
        return (f"QPushButton {{ font-size: {FONT_BODY}px; font-weight: 600; padding: 4px 14px; border: none;"
                f" border-radius: {RADIUS}px; background: {palette['fm_accent']}; color: {palette['fm_accent_text']}; }}"
                f" QPushButton:hover {{ background: {mix(palette['fm_accent'], palette['fm_text'], 0.12)}; }}"
                f" QPushButton:disabled {{ background: {palette['fm_group_border']}; color:"
                f" {palette['fm_text_disabled']}; }}")
    if role == LINK:
        return (f"QPushButton {{ color: {palette['fm_accent']}; background: none; border: none; padding: 0;"
                f" font-size: {FONT_SMALL}px; min-height: 0; }} QPushButton:hover {{ text-decoration: underline; }}"
                f" QPushButton:disabled {{ color: {palette['fm_text_disabled']}; }}")
    color = palette["fm_text_muted"] if role == REFUSE else palette["fm_text"]
    border = error_colors(palette, dark)[1] if danger else edge(palette)
    return (f"QPushButton {{ font-size: {FONT_BODY}px; padding: 4px 12px; border: 1px solid {border};"
            f" border-radius: {RADIUS}px; background: transparent; color: {color}; }}"
            f" QPushButton:hover {{ border-color: {palette['fm_accent']}; color: {palette['fm_text']}; }}" + disabled)
