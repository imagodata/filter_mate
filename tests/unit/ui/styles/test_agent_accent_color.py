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


class _Settings:
    """A QSettings of a dict: what the module stores and reads, without a Qt application."""
    store: dict = {}

    def value(self, key, default=None):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value


@pytest.fixture
def stored(monkeypatch):
    """The stored settings (a dict), the module's reads of them, and a clean state."""
    values: dict = {}
    monkeypatch.setattr(accent, "_stored", lambda key, default="": str(values.get(key, default) or default))
    accent.refresh()
    yield values
    accent.refresh()


def test_nothing_stored_is_the_automatic_mode(stored):
    assert accent.mode() == accent.AUTO


def test_the_former_option_is_not_read_so_a_plugin_written_by_a_save_does_not_stick(stored):
    # The settings dialog wrote accent_source at every save: "plugin" is what a user who never touched the combo has.
    stored[accent.LEGACY_KEY] = "plugin"
    assert accent.mode() == accent.AUTO
    accent.refresh()
    stored[accent.LEGACY_KEY] = "system"  # what it meant: the system accent, which auto follows
    assert accent.mode() == accent.AUTO


@pytest.mark.parametrize("value, expected", [("auto", "auto"), ("plugin", "plugin"), ("custom", "custom"),
                                             ("CUSTOM", "custom"), ("system", "auto"), ("nonsense", "auto"), ("", "auto")])
def test_the_stored_mode(stored, value, expected):
    stored[accent.SETTINGS_KEY] = value
    assert accent.mode() == expected


def test_the_mode_is_stored_with_the_custom_color_kept_across_modes(monkeypatch):
    _Settings.store = {}
    monkeypatch.setattr(accent, "_settings", _Settings)
    accent.refresh()
    accent.set_mode(accent.CUSTOM, "#E3008C")
    assert _Settings.store == {accent.SETTINGS_KEY: "custom", accent.CUSTOM_KEY: "#e3008c"}
    assert accent.mode() == accent.CUSTOM
    accent.set_mode(accent.PLUGIN)  # coming back to the custom mode finds the color
    accent.set_mode("nonsense", "not a color")
    assert _Settings.store == {accent.SETTINGS_KEY: "auto", accent.CUSTOM_KEY: "#e3008c"}
    accent.refresh()


def test_qgis_comes_first_in_the_automatic_mode_then_the_system(monkeypatch):
    monkeypatch.setattr(accent, "_qgis", lambda: "#112233")
    monkeypatch.setattr(accent, "_windows", lambda: "#0078d4")
    monkeypatch.setattr(accent, "_palette", lambda *roles: "#445566")
    assert accent.auto_accent() == ("#112233", "qgis")
    monkeypatch.setattr(accent, "_qgis", lambda: None)  # the default theme of QGIS: the system speaks
    assert accent.auto_accent() == ("#0078d4", "system")  # Windows: the registry before the palette
    monkeypatch.setattr(accent, "_windows", lambda: None)  # macOS, Linux: the palette
    assert accent.auto_accent() == ("#445566", "system")
    monkeypatch.setattr(accent, "_palette", lambda *roles: None)
    assert accent.auto_accent() is None


def test_a_reader_of_qgis_that_fails_leaves_the_system(monkeypatch):
    def broken():
        raise RuntimeError("qgis")
    monkeypatch.setattr(accent, "_qgis", broken)
    monkeypatch.setattr(accent, "_windows", lambda: None)
    monkeypatch.setattr(accent, "_palette", lambda *roles: "#445566")
    assert accent.qgis_accent() is None
    assert accent.auto_accent() == ("#445566", "system")


def test_the_theme_of_qgis_decides_whether_its_palette_is_read(monkeypatch):
    asked = []
    monkeypatch.setattr(accent, "_palette", lambda roles=("Accent", "Highlight"): asked.append(roles) or "#aa5500")
    monkeypatch.setattr(accent, "qgis_theme", lambda: "default")
    assert accent._qgis() is None and asked == []  # the palette is the system's, not QGIS's
    monkeypatch.setattr(accent, "qgis_theme", lambda: "Night Mapping")
    assert accent._qgis() == "#aa5500" and asked == [("Highlight", "Accent")]  # what the theme sets, first


def test_nothing_is_read_for_the_plugin_mode(monkeypatch):
    reads = []
    monkeypatch.setattr(accent, "auto_accent", lambda: reads.append(1) or ("#e3008c", "system"))
    monkeypatch.setattr(accent, "custom_color", lambda: reads.append(2) or "#e3008c")
    accent.refresh()
    monkeypatch.setitem(accent._state, "mode", accent.PLUGIN)
    accent.agent_tokens(False)
    assert reads == []
    accent.refresh()
    monkeypatch.setattr(accent, "mode", lambda: accent.AUTO)
    accent.agent_tokens(False)
    accent.agent_tokens(True)
    assert reads == [1]  # read once, whatever the number of calls
    accent.refresh()
    monkeypatch.setattr(accent, "mode", lambda: accent.CUSTOM)
    accent.agent_tokens(False)
    assert reads == [1, 2]


def test_the_plugin_color_when_chosen_and_whenever_nothing_can_be_read(monkeypatch):
    plugin = design.tokens(False)
    monkeypatch.setattr(accent, "current_color", lambda: "#e3008c")
    monkeypatch.setattr(accent, "mode", lambda: accent.PLUGIN)
    assert accent.agent_tokens(False) == plugin  # explicit: whatever the system gives
    monkeypatch.setattr(accent, "mode", lambda: accent.AUTO)
    assert accent.agent_tokens(False)["fm_accent"] != plugin["fm_accent"]
    monkeypatch.setattr(accent, "current_color", lambda: None)  # no color to read
    assert accent.agent_tokens(False) == plugin


@pytest.mark.parametrize("dark", [False, True])
def test_the_custom_color_goes_through_the_same_contrast_rules(monkeypatch, dark):
    monkeypatch.setattr(accent, "mode", lambda: accent.CUSTOM)
    monkeypatch.setattr(accent, "current_color", lambda: "#ffff00")  # a yellow no light surface carries
    tokens = accent.agent_tokens(dark)
    assert tokens == {**design.tokens(dark), **accent.derive("#ffff00", design.tokens(dark), dark)}
    for surface in ("fm_list", "fm_group", "fm_bg"):
        assert accent.contrast(tokens["fm_accent"], tokens[surface]) >= accent.MIN_TEXT


def test_the_custom_mode_reads_its_color_and_falls_back_on_the_plugin_when_there_is_none(stored):
    stored[accent.SETTINGS_KEY] = "custom"
    assert accent.current_color() is None  # no color picked yet
    assert accent.agent_tokens(False) == design.tokens(False)
    accent.refresh()
    stored[accent.CUSTOM_KEY] = "#E3008C"
    assert accent.current_color() == "#e3008c"
    accent.refresh()
    stored[accent.CUSTOM_KEY] = "pink"  # unreadable: FilterMate's blue, silently
    assert accent.current_color() is None and accent.agent_tokens(True) == design.tokens(True)


def test_a_change_of_palette_or_theme_is_seen_after_a_refresh(monkeypatch, stored):
    colors = iter(["#112233", "#445566"])
    monkeypatch.setattr(accent, "auto_accent", lambda: (next(colors), "qgis"))
    assert accent.current_color() == "#112233"
    assert accent.current_color() == "#112233"  # not read again until the next refresh
    accent.refresh()
    assert accent.current_color() == "#445566"


def test_a_reader_that_fails_gives_none_not_an_error(monkeypatch):
    def broken():
        raise OSError("registry")
    monkeypatch.setattr(accent, "_windows", broken)
    monkeypatch.setattr(accent, "_palette", broken)
    assert accent.system_accent() is None
    monkeypatch.setattr(accent, "_palette", lambda: "#12ab34")
    assert accent.system_accent() == "#12ab34"


def test_a_derivation_that_fails_falls_back_on_the_plugin(monkeypatch):
    monkeypatch.setattr(accent, "mode", lambda: accent.AUTO)
    monkeypatch.setattr(accent, "current_color", lambda: "#e3008c")
    monkeypatch.setattr(accent, "_derived", {})
    monkeypatch.setattr(accent, "derive", lambda *args: 1 / 0)
    assert accent.agent_tokens(True) == design.tokens(True)
