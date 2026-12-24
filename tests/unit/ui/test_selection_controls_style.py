# -*- coding: utf-8 -*-
"""FilterMate 5 design: one indicator for check boxes, radios and groups, in every theme (mockup.qss)."""
import importlib
import pathlib
import re
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_STYLES = _ROOT / "resources" / "styles"
_PKG = "fm_selection_controls_test"


def _design():
    for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.styles", _ROOT / "ui" / "styles")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return importlib.import_module(f"{_PKG}.ui.styles.mockup_design")


def _rules(qss):
    """``(selectors, body)`` of every rule, comments removed."""
    qss = re.sub(r"/\*.*?\*/", "", qss, flags=re.S)
    qss = re.sub(r"\{([a-z_]+)\}", r"<\1>", qss)  # {fm_*} tokens are not rule braces
    return [(sel.strip(), body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", qss)]


def _mockup():
    return (_STYLES / "mockup.qss").read_text(encoding="utf-8")


def test_indicators_keep_one_size_in_every_state():
    """default.qss widened the border to 2 px on hover / checked: the label moved when a box was ticked."""
    indicator_rules = [(sel, body) for sel, body in _rules(_mockup())
                       if "::indicator" in sel and "#checkBox_filtering_use_centroids" not in sel
                       and 'fm_choice="true"' not in sel]  # « Choose » has no box: its segments say it
    assert indicator_rules
    for selectors, body in indicator_rules:
        for width in re.findall(r"border(?:-width)?\s*:\s*(\d+)px", body):
            assert width == "1", selectors
        for size in re.findall(r"(?:^|[;\s])(?:width|height)\s*:\s*(\d+)px", body):
            assert size == "15", selectors


@pytest.mark.parametrize("widget", ["QCheckBox", "QRadioButton", "QgsCollapsibleGroupBox", "QListWidget"])
def test_every_indicator_has_the_hover_and_checked_states(widget):
    selectors = " ".join(sel for sel, _body in _rules(_mockup()))
    assert f"{widget}::indicator:hover" in selectors
    assert f"{widget}::indicator:checked" in selectors


def test_radio_and_check_glyphs_follow_the_theme():
    qss = _mockup()
    assert "{control_radio_glyph}" in qss and "{control_check_glyph}" in qss
    loader = (_ROOT / "ui" / "styles" / "style_loader.py").read_text(encoding="utf-8")
    for name in ("check_dark.svg", "check_white.svg", "radio_dot_dark.svg", "radio_dot_white.svg"):
        assert (_STYLES / name).exists()
        assert name in loader
    # The glyph is fm_accent_text on fm_accent: dark on the light blue accent of the dark theme.
    design = _design()
    assert design.tokens(True)["fm_accent_text"].lower() == "#141414"
    assert "#141414" in (_STYLES / "check_dark.svg").read_text(encoding="utf-8")
    assert "#141414" in (_STYLES / "radio_dot_dark.svg").read_text(encoding="utf-8")


def test_raster_band_rows_use_no_qgis_palette_colours():
    """palette() kept the QGIS colours when the plugin theme differed (black radios, white toggles)."""
    source = (_ROOT / "ui" / "widgets" / "coverage_panels" / "raster_exploring_panel.py").read_text(encoding="utf-8")
    assert not re.search(r"palette\((?:mid|midlight|base|highlight|window|text)\)", source)
    assert "RADIO_STYLE" not in source
    qss = _mockup()
    assert 'QCheckBox::indicator:checked' in qss
    assert 'QToolButton[fm_band_chip="empty"]' in qss


def test_combo_arrow_is_the_spin_box_chevron():
    bodies = {one.strip(): body for sel, body in _rules(_mockup()) for one in sel.split(",")}
    assert "<spin_down_icon>" in bodies["#dockWidgetContents QComboBox::down-arrow"]
    assert "transparent" in bodies["#dockWidgetContents QComboBox::drop-down"]


def test_group_arrow_icons_render_in_the_muted_text_colour():
    design = _design()
    for key in ("group_expand", "group_collapse"):
        svg = design.svg_document(key, design.tokens(True)["fm_text_muted"])
        assert design.tokens(True)["fm_text_muted"] in svg and "currentColor" not in svg


class _Widget:
    def __init__(self, parent=None, manager=None, dark_palette=False, sheet=None):
        self._parent = parent
        if sheet is not None:
            self.styleSheet = lambda: sheet
        if manager is not None:
            self._icon_manager = manager
        self._dark_palette = dark_palette

    def parentWidget(self):  # noqa: N802 - Qt name
        return self._parent

    def palette(self):
        lightness = 30 if self._dark_palette else 240
        color = types.SimpleNamespace(lightness=lambda: lightness)
        return types.SimpleNamespace(window=lambda: types.SimpleNamespace(color=lambda: color))


@pytest.mark.parametrize("dark", [True, False])
def test_plugin_theme_wins_over_the_qgis_palette(dark):
    design = _design()
    dock = _Widget(manager=types.SimpleNamespace(is_dark_mode=dark))
    child = _Widget(parent=_Widget(parent=dock), dark_palette=not dark)
    assert design.plugin_is_dark(child) is dark


def test_plugin_theme_falls_back_to_the_palette_outside_the_dock():
    design = _design()
    assert design.plugin_is_dark(_Widget(dark_palette=True)) is True
    assert design.plugin_is_dark(_Widget(dark_palette=False)) is False


@pytest.mark.parametrize("glyph, dark", [("radio_dot_dark.svg", True), ("radio_dot_white.svg", False)])
def test_the_applied_stylesheet_wins_over_the_managers(glyph, dark):
    """The managers can lag behind (theme set from the configuration, startup): the drawn sheet decides."""
    design = _design()
    contents = _Widget(parent=_Widget(manager=types.SimpleNamespace(is_dark_mode=not dark)),
                       sheet=f'QRadioButton::indicator:checked {{ image: url("C:/p/{glyph}"); }}')
    assert design.stylesheet_is_dark(_Widget(parent=contents)) is dark
    assert design.plugin_is_dark(_Widget(parent=contents, dark_palette=not dark)) is dark


def test_no_stylesheet_yet_means_unknown():
    design = _design()
    assert design.stylesheet_is_dark(_Widget(parent=_Widget(sheet=""))) is None


def test_field_boxes_do_not_grow_on_hover_or_focus():
    bodies = {sel: body for sel, body in _rules(_mockup())}
    hover = next(body for sel, body in bodies.items() if "QComboBox:hover" in sel and "border-width" in body)
    assert "border-width: 1px" in hover and "padding: 4px 8px" in hover
    line = next(body for sel, body in bodies.items() if "QLineEdit:focus" in sel and "border-width" in body)
    assert "border-width: 1px" in line and "padding: 3px 5px" in line


def test_stylesheet_urls_are_quoted():
    """An unquoted url() with a space in the profile path breaks the whole dock stylesheet."""
    assert not re.search(r"url\(\{", _mockup())


def test_done_of_the_panels_window_is_the_only_plain_button_of_its_banner():
    """23/12/2026: « Done » had the ground of the checked « Grid » beside it, a state and an action read the same. It
    is plain accent, as the Done of a layout session of the dock, in every state; « Grid » keeps the ground of a
    chosen chip."""
    def grounds(name, state=""):
        found = [re.search(r"background-color\s*:\s*<(\w+)>", body) for sel, body in _rules(_mockup())
                 if any(part.strip().endswith(f"QPushButton#{name}{state}") for part in sel.split(","))]
        return [match.group(1) for match in found if match]
    assert grounds("pushButton_panels_window_done") == ["fm_accent"]
    assert grounds("pushButton_panels_window_done", ":hover") == []  # hovered, its ground stays: only its edge
    assert grounds("pushButton_panels_window_grid", ":checked") == ["fm_active"]
    assert grounds("pushButton_layout_done") == ["fm_accent"]
    done = [body for sel, body in _rules(_mockup()) if sel.strip().endswith("QPushButton#pushButton_panels_window_done")]
    assert any("<fm_accent_text>" in body for body in done)
