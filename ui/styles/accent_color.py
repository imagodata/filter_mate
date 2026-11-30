# -*- coding: utf-8 -*-
"""The accent color of the AGENT section: followed from QGIS then the system by default, FilterMate's blue or a color of
the user's own on request.

An option of the settings of the agent (Provider tab, ``filter_mate/agent/accent_mode``), three modes:

* ``auto`` (the default): follow QGIS first, then the system. Where the color comes from, most faithful first (every
  reader may fail; the color of FilterMate is then kept, silently):

  1. QGIS, when the user runs a UI theme of QGIS other than ``default`` (Night Mapping, Blend of Gray...): such a theme
     imposes its own palette on the application, so the ``Highlight`` of the palette is its color (the ``Accent`` role of
     Qt 6.6 and later is only a fallback there: the themes set the highlight, not the accent, which then stays the
     system's).
  2. Windows: the accent the user picked in the settings of Windows, in the registry (``DWM\\AccentColor``,
     ``Explorer\\Accent\\AccentColorMenu``, ``DWM\\ColorizationColor``). The palette of Qt 5 does not give it (its
     ``Highlight`` is the classic selection blue).
  3. Elsewhere, and on Windows when the registry says nothing: the ``Accent`` role of the palette (Qt 6.6 and later,
     which macOS and the Linux desktops that expose one fill), else its ``Highlight``.
* ``plugin``: the blue of FilterMate, always.
* ``custom``: the color the user picked (``filter_mate/agent/accent_custom``, ``#rrggbb``); FilterMate's blue while there
  is none or it is unreadable.

Whatever the mode, the color goes through the same ``derive``/``bound`` rules: it is made to hold the contrast the grammar
needs (``docs/AGENT_THREAD_GRAMMAR.md``) on the surfaces of the theme, whatever it is (a bright yellow, a gray, a pink).

Migration: the option used to be ``filter_mate/agent/accent_source`` (``plugin`` or ``system``) and the settings
dialog wrote it at every save, ``plugin`` included, even when the user never touched the combo: ``plugin`` stored cannot
be told from "never chosen". The old key is therefore not read: with no ``accent_mode`` stored, the mode is ``auto``
(which is what ``system`` meant, and what a user who merely saved the settings should have).

Pure Python but for the readers, which import Qt only when they run.
"""
from __future__ import annotations

import colorsys
import logging
import sys
from typing import Dict, Optional, Tuple

from .mockup_design import tokens

logger = logging.getLogger(__name__)

AUTO, PLUGIN, CUSTOM = "auto", "plugin", "custom"
MODES = (AUTO, PLUGIN, CUSTOM)
SETTINGS_KEY = "filter_mate/agent/accent_mode"
CUSTOM_KEY = "filter_mate/agent/accent_custom"
LEGACY_KEY = "filter_mate/agent/accent_source"  # plugin | system, written at every save: not read (see above)
QGIS, OPERATING_SYSTEM = "qgis", "system"  # where the color of the automatic mode came from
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


def _palette(roles: Tuple[str, ...] = ("Accent", "Highlight")) -> Optional[str]:
    """The first of ``roles`` the application palette gives as a color (``Accent`` exists in Qt 6.6 and later only)."""
    from qgis.PyQt.QtGui import QGuiApplication, QPalette
    application = QGuiApplication.instance()
    if application is None:
        return None
    palette = QGuiApplication.palette()
    for name in roles:
        candidate = getattr(QPalette.ColorRole, name, None)
        if candidate is None:
            continue
        color = valid(palette.color(candidate).name())
        if color:
            return color
    return None


def qgis_theme() -> str:
    """The UI theme of QGIS in use (``default`` when it cannot be read): ``QgsApplication.themeName()``, the theme as
    applied, else the ``UI/UITheme`` setting."""
    try:
        from qgis.core import QgsApplication
        name = str(QgsApplication.themeName() or "").strip()
        if name:
            return name
    except Exception:  # noqa: BLE001 - an older or a missing QGIS: the setting
        logger.debug("Accent color: theme of QGIS not read from the application", exc_info=True)
    try:
        from qgis.core import QgsSettings
        return str(QgsSettings().value("UI/UITheme", "default") or "default").strip() or "default"
    except Exception:  # noqa: BLE001
        return "default"


def _qgis() -> Optional[str]:
    """The color of the palette that a UI theme of QGIS imposes: None under the ``default`` theme, which leaves the
    palette to the system."""
    if qgis_theme().lower() == "default":
        return None
    return _palette(("Highlight", "Accent"))  # the themes set the highlight; the accent role stays the system's


def qgis_accent() -> Optional[str]:
    """The accent color QGIS imposes through its UI theme as ``#rrggbb``, None under the default theme or when unreadable."""
    try:
        return valid(_qgis())
    except Exception:  # noqa: BLE001 - a color is never worth an error
        logger.debug("Accent color: QGIS failed", exc_info=True)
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


def auto_accent() -> Optional[Tuple[str, str]]:
    """What the automatic mode follows: ``(color, origin)`` with ``origin`` ``qgis`` or ``system``, QGIS first; None when
    nothing can be read."""
    found = qgis_accent()
    if found:
        return found, QGIS
    found = system_accent()
    return (found, OPERATING_SYSTEM) if found else None


# --- the option -------------------------------------------------------------------------------------------------------

_derived: Dict[Tuple[str, bool], Dict[str, str]] = {}  # (accent, dark) -> derived tokens: the same many times
_state = {"color": None, "read": False, "mode": None}


def _settings():
    from qgis.PyQt.QtCore import QSettings
    return QSettings()


def _stored(key: str, default: str = "") -> str:
    try:
        return str(_settings().value(key, default) or default)
    except Exception:  # noqa: BLE001 - settings that cannot be read are settings that say nothing
        return default


def mode() -> str:
    """``auto``, ``plugin`` or ``custom``: what the user chose. ``auto`` by default, when nothing is stored (which is
    what a stored ``system`` of the former option meant) and whenever the setting is unreadable or unknown."""
    if _state["mode"] is None:
        stored = _stored(SETTINGS_KEY, AUTO).strip().lower()
        _state["mode"] = stored if stored in MODES else AUTO
    return _state["mode"]


def custom_color() -> Optional[str]:
    """The color the user picked for the ``custom`` mode, None when there is none or it is unreadable."""
    return valid(_stored(CUSTOM_KEY))


def set_mode(value: str, custom: Optional[str] = None) -> None:
    """Store the mode and, when ``custom`` is a ``#rrggbb`` color, the color of the custom mode (kept while another mode
    is chosen, so that coming back finds it)."""
    settings = _settings()
    chosen = value if value in MODES else AUTO
    settings.setValue(SETTINGS_KEY, chosen)
    color = valid(custom)
    if color:
        settings.setValue(CUSTOM_KEY, color)
    _state["mode"] = chosen
    _state["read"] = False


def refresh() -> None:
    """Forget what was read (a palette or a theme changed, the panel was shown, the option changed): the color the mode
    follows and the option are read again the next time they are needed, so nothing is read for the ``plugin`` mode."""
    _state["color"], _state["read"], _state["mode"] = None, False, None


def current_color() -> Optional[str]:
    """The color the mode asks for as read since the last ``refresh`` (read when first needed): the one followed by
    ``auto``, the one picked for ``custom``; None for ``plugin`` and when there is none (the blue of FilterMate then)."""
    if not _state["read"]:
        chosen = mode()
        if chosen == CUSTOM:
            found = custom_color()
        elif chosen == AUTO:
            found = (auto_accent() or (None,))[0]
        else:
            found = None
        _state["color"], _state["read"] = found, True
    return _state["color"]


def agent_tokens(dark: bool) -> Dict[str, str]:
    """The tokens of the theme for the AGENT section: those of the plugin, with the accent of the mode (followed from QGIS
    and the system, or picked) when there is one to use."""
    base = tokens(dark)
    if mode() == PLUGIN:
        return base
    accent = current_color()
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
