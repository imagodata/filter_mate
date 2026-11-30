# -*- coding: utf-8 -*-
"""The accent color of the AGENT section: FilterMate's blue, or the accent color of the system when the user asks.

An option of the settings of the agent (Provider tab, ``filter_mate/agent/accent_source``): ``plugin`` (the
default, so an update changes the look of nobody) or ``system``. With ``system`` the tokens of the thread and of the
panel (``agent_tokens``) take the accent of the system, made to hold the contrast the grammar needs
(``docs/AGENT_THREAD_GRAMMAR.md``) on the surfaces of the theme, whatever the color is (a bright yellow, a gray, a pink).

Where the color comes from, by system, most faithful first (every reader may fail; the color of FilterMate is then kept,
silently):

* Windows: the accent the user picked in the settings of Windows, in the registry (``DWM\\AccentColor``,
  ``Explorer\\Accent\\AccentColorMenu``, ``DWM\\ColorizationColor``). The palette of Qt 5 does not give it (its
  ``Highlight`` is the classic selection blue), and QGIS may impose its own palette.
* Elsewhere, and on Windows when the registry says nothing: the ``Accent`` role of the palette (Qt 6.6 and later, which
  macOS and the Linux desktops that expose one fill), else its ``Highlight``.

Pure Python but for the two readers, which import Qt only when they run.
"""
from __future__ import annotations

import colorsys
import logging
import sys
from typing import Dict, Optional, Tuple

from .mockup_design import tokens

logger = logging.getLogger(__name__)

PLUGIN, SYSTEM = "plugin", "system"
SETTINGS_KEY = "filter_mate/agent/accent_source"
MIN_TEXT = 4.5  # WCAG: small text against its surface
MIN_BODY = 7.0  # the text of the theme against a surface tinted by the accent

_DARK_TEXT, _LIGHT_TEXT = "#141414", "#ffffff"  # the two texts a button of the accent can carry


# --- colors ------------------------------------------------------------------------------------------------------------

def _channels(color: str) -> Tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def _hex(red: float, green: float, blue: float) -> str:
    return "#" + "".join(f"{max(0, min(255, round(value))):02x}" for value in (red, green, blue))


def _luminance(color: str) -> float:
    def linear(value: int) -> float:
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    r, g, b = (linear(v) for v in _channels(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(first: str, second: str) -> float:
    """WCAG contrast ratio of two ``#rrggbb`` colors."""
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def mix(first: str, second: str, share: float) -> str:
    a, b = _channels(first), _channels(second)
    return _hex(*(x + (y - x) * share for x, y in zip(a, b)))


def valid(color: object) -> Optional[str]:
    """``color`` as ``#rrggbb`` (lowercase) when it is one, else None."""
    text = str(color or "").strip().lower()
    if len(text) == 7 and text[0] == "#":
        try:
            int(text[1:], 16)
            return text
        except ValueError:
            return None
    return None


def bound(color: str, surfaces: Tuple[str, ...], dark: bool, minimum: float = MIN_TEXT) -> str:
    """``color`` kept at ``minimum`` contrast against every surface by moving its lightness only (its hue and its
    saturation stay): darker on a light theme, lighter on a dark one. A color that already holds is returned as it is."""
    def worst(candidate: str) -> float:
        return min(contrast(candidate, surface) for surface in surfaces)
    if worst(color) >= minimum:
        return color
    hue, lightness, saturation = colorsys.rgb_to_hls(*(value / 255 for value in _channels(color)))
    step = 0.01
    for _ in range(100):
        lightness = max(0.0, lightness - step) if not dark else min(1.0, lightness + step)
        candidate = _hex(*(value * 255 for value in colorsys.hls_to_rgb(hue, lightness, saturation)))
        if worst(candidate) >= minimum:
            return candidate
    return "#000000" if not dark else "#ffffff"  # no hue holds: the extreme that does


def derive(accent: str, base: Dict[str, str], dark: bool) -> Dict[str, str]:
    """The tokens that follow the accent, from ``base`` (the tokens of the theme): the accent itself, bounded; the text of
    a button of the accent; the tint of the bubble and of the chips (the text of the theme stays readable on it) and its
    border. Nothing else of the theme changes."""
    surfaces = (base["fm_list"], base["fm_group"], base["fm_bg"])
    chosen = bound(accent, surfaces, dark)
    text = max((_LIGHT_TEXT, _DARK_TEXT), key=lambda candidate: contrast(candidate, chosen))
    share = 0.30 if dark else 0.20
    tint = mix(base["fm_list"], chosen, share)
    while share > 0.04 and (contrast(base["fm_text"], tint) < MIN_BODY or contrast(base["fm_text_muted"], tint) < MIN_TEXT
                            or contrast(chosen, tint) < 3):  # text, muted text on selected rows, accent as a border
        share -= 0.02
        tint = mix(base["fm_list"], chosen, share)
    return {"fm_accent": chosen, "fm_accent_text": text, "fm_active": tint,
            "fm_active_border": mix(base["fm_group_border"], chosen, 0.5)}


# --- where the color of the system comes from -------------------------------------------------------------------------

def from_dword(value: int, order: str = "abgr") -> Optional[str]:
    """The color of a registry DWORD: ``abgr`` (DWM\\AccentColor, AccentColorMenu: 0xAABBGGRR) or ``argb``
    (ColorizationColor: 0xAARRGGBB)."""
    try:
        value = int(value) & 0xFFFFFFFF
    except (TypeError, ValueError):
        return None
    low, mid, high = value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF
    return _hex(low, mid, high) if order == "abgr" else _hex(high, mid, low)


def _windows() -> Optional[str]:
    if sys.platform != "win32":
        return None
    import winreg
    for path, name, order in (
            (r"Software\Microsoft\Windows\DWM", "AccentColor", "abgr"),
            (r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent", "AccentColorMenu", "abgr"),
            (r"Software\Microsoft\Windows\DWM", "ColorizationColor", "argb")):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                found = from_dword(winreg.QueryValueEx(key, name)[0], order)
        except OSError:
            continue
        if found:
            return found
    return None


def _palette() -> Optional[str]:
    from qgis.PyQt.QtGui import QGuiApplication, QPalette
    application = QGuiApplication.instance()
    if application is None:
        return None
    palette = QGuiApplication.palette()
    role = getattr(QPalette.ColorRole, "Accent", None)  # Qt 6.6 and later
    for candidate in (role, QPalette.ColorRole.Highlight):
        if candidate is None:
            continue
        color = valid(palette.color(candidate).name())
        if color:
            return color
    return None


def system_accent() -> Optional[str]:
    """The accent color of the system as ``#rrggbb``, None when none can be read (never an error)."""
    for reader in (_windows, _palette):
        try:
            found = valid(reader())
        except Exception:  # noqa: BLE001 - a color of the system is never worth an error
            logger.debug("Accent color: %s failed", getattr(reader, "__name__", reader), exc_info=True)
            continue
        if found:
            return found
    return None


# --- the option -------------------------------------------------------------------------------------------------------

_derived: Dict[Tuple[str, bool], Dict[str, str]] = {}  # (accent, dark) -> derived tokens: the same many times
_state = {"system": None, "read": False, "source": None}


def source() -> str:
    """``plugin`` or ``system``: what the user chose (``plugin`` by default and whenever the setting is unreadable)."""
    if _state["source"] is None:
        try:
            from qgis.PyQt.QtCore import QSettings
            _state["source"] = SYSTEM if str(QSettings().value(SETTINGS_KEY, PLUGIN)) == SYSTEM else PLUGIN
        except Exception:  # noqa: BLE001
            return PLUGIN
    return _state["source"]


def set_source(value: str) -> None:
    from qgis.PyQt.QtCore import QSettings
    _state["source"] = SYSTEM if value == SYSTEM else PLUGIN
    QSettings().setValue(SETTINGS_KEY, _state["source"])


def refresh() -> None:
    """Forget what was read (a palette or a theme changed, the panel was shown, the option changed): the color of the
    system and the option are read again the next time they are needed, so nothing is read for the default option."""
    _state["system"], _state["read"], _state["source"] = None, False, None


def current_system() -> Optional[str]:
    """The color of the system as read since the last ``refresh`` (read when first needed)."""
    if not _state["read"]:
        _state["system"], _state["read"] = system_accent(), True
    return _state["system"]


def agent_tokens(dark: bool) -> Dict[str, str]:
    """The tokens of the theme for the AGENT section: those of the plugin, with the accent of the system when the user
    chose it and one can be read."""
    base = tokens(dark)
    if source() != SYSTEM:
        return base
    accent = current_system()
    if not accent:
        return base
    try:
        key = (accent, dark)
        if key not in _derived:
            if len(_derived) > 64:
                _derived.clear()
            _derived[key] = derive(accent, base, dark)
        base.update(_derived[key])
    except Exception:  # noqa: BLE001 - the color of the plugin, never an error
        logger.debug("Accent color: not derived", exc_info=True)
        return tokens(dark)
    return base
