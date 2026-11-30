# -*- coding: utf-8 -*-
"""The accent color of the AGENT section (ui/styles/accent_color.py): derived to hold its contrast whatever it is."""
import importlib
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3 + 1]
_PKG = "fm_accent_color_test"


def _load():
    for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.styles", _ROOT / "ui" / "styles")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return (importlib.import_module(f"{_PKG}.ui.styles.accent_color"),
            importlib.import_module(f"{_PKG}.ui.styles.mockup_design"))


accent, design = _load()

# Typical accent colors: the palette of Windows 10 and 11, the accent colors of macOS, and the extremes.
WINDOWS = ["#0078d4", "#0063b1", "#8e8cd8", "#8764b8", "#b146c2", "#e3008c", "#ea005e", "#e81123", "#ff8c00",
           "#f7630c", "#ffb900", "#fce100", "#00cc6a", "#10893e", "#00b7c3", "#7a7574", "#767676", "#4c4a48"]
MACOS = ["#007aff", "#9a57a3", "#f74f9e", "#ff5257", "#f7821b", "#ffc600", "#62ba46", "#8c8c8c"]
EXTREMES = ["#ffffff", "#000000", "#ffff00", "#00ffff", "#808080", "#123456"]


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("color", WINDOWS + MACOS + EXTREMES)
def test_every_color_holds_its_contrast_on_the_surfaces_of_the_theme(color, dark):
    base = design.tokens(dark)
    derived = accent.derive(color, base, dark)
    for surface in ("fm_list", "fm_group", "fm_bg"):
        assert accent.contrast(derived["fm_accent"], base[surface]) >= accent.MIN_TEXT, (color, surface)
    assert accent.contrast(derived["fm_accent_text"], derived["fm_accent"]) >= accent.MIN_TEXT  # a primary button
    assert accent.contrast(base["fm_text"], derived["fm_active"]) >= accent.MIN_BODY  # the bubble
    assert accent.contrast(base["fm_text_muted"], derived["fm_active"]) >= accent.MIN_TEXT  # a selected row's subtitle
    assert accent.contrast(derived["fm_accent"], derived["fm_active"]) >= 3  # the accent as the border of a chip


@pytest.mark.parametrize("dark", [False, True])
def test_a_color_that_holds_is_kept_and_a_color_that_does_not_keeps_its_hue(dark):
    import colorsys
    base = design.tokens(dark)
    kept = base["fm_accent"]  # the color of the plugin holds
    assert accent.derive(kept, base, dark)["fm_accent"] == kept
    yellow = accent.derive("#ffb900", base, dark)["fm_accent"]
    hue = lambda color: colorsys.rgb_to_hls(*(v / 255 for v in accent._channels(color)))[0]  # noqa: E731
    assert abs(hue(yellow) - hue("#ffb900")) < 0.03


def test_only_the_accent_tokens_change():
    base = design.tokens(False)
    changed = {key for key, value in accent.derive("#e3008c", base, False).items() if base[key] != value}
    assert changed <= {"fm_accent", "fm_accent_text", "fm_active", "fm_active_border"}


def test_the_dwords_of_the_registry():
    assert accent.from_dword(0xFFD47800, "abgr") == "#0078d4"  # DWM\AccentColor: 0xAABBGGRR
    assert accent.from_dword(0xC40078D4, "argb") == "#0078d4"  # ColorizationColor: 0xAARRGGBB
    assert accent.from_dword("not a number") is None and accent.from_dword(None) is None


def test_a_color_is_read_only_as_rrggbb():
    assert accent.valid("#ABCDEF") == "#abcdef"
    assert accent.valid("red") is None and accent.valid("#abc") is None and accent.valid("#gggggg") is None
    assert accent.valid(None) is None


def test_nothing_is_read_for_the_default_option(monkeypatch):
    reads = []
    monkeypatch.setattr(accent, "system_accent", lambda: reads.append(1) or "#e3008c")
    accent.refresh()
    monkeypatch.setitem(accent._state, "source", accent.PLUGIN)
    accent.agent_tokens(False)
    accent.refresh()
    assert reads == []
    monkeypatch.setattr(accent, "source", lambda: accent.SYSTEM)
    accent.agent_tokens(False)
    accent.agent_tokens(True)
    assert reads == [1]  # read once, whatever the number of calls


def test_the_color_of_the_plugin_by_default_and_whenever_nothing_can_be_read(monkeypatch):
    plugin = design.tokens(False)
    monkeypatch.setitem(accent._state, "source", accent.PLUGIN)
    monkeypatch.setattr(accent, "current_system", lambda: "#e3008c")
    assert accent.agent_tokens(False) == plugin  # the default: nobody's look changes
    monkeypatch.setitem(accent._state, "source", accent.SYSTEM)
    assert accent.agent_tokens(False)["fm_accent"] != plugin["fm_accent"]
    monkeypatch.setattr(accent, "current_system", lambda: None)  # no color to read
    assert accent.agent_tokens(False) == plugin


def test_a_reader_that_fails_gives_none_not_an_error(monkeypatch):
    def broken():
        raise OSError("registry")
    monkeypatch.setattr(accent, "_windows", broken)
    monkeypatch.setattr(accent, "_palette", broken)
    assert accent.system_accent() is None
    monkeypatch.setattr(accent, "_palette", lambda: "#12ab34")
    assert accent.system_accent() == "#12ab34"


def test_a_derivation_that_fails_falls_back_on_the_plugin(monkeypatch):
    monkeypatch.setitem(accent._state, "source", accent.SYSTEM)
    monkeypatch.setattr(accent, "current_system", lambda: "#e3008c")
    monkeypatch.setattr(accent, "_derived", {})
    monkeypatch.setattr(accent, "derive", lambda *args: 1 / 0)
    assert accent.agent_tokens(True) == design.tokens(True)
