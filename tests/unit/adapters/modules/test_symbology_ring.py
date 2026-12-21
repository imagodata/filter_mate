# -*- coding: utf-8 -*-
"""A symbol with a white fill ringed in a colour is seen in the colour of the ring (asked on 21/12/2026).

The product owner draws his layers by status with rules: most symbols are a white fill and a dashed outline of the
colour of the status, and a chart of such a layer gave white bars. A white fill ringed in grey or black is an ink
drawing: no colour code, it stays white. The module is loaded for real under a synthetic package; the symbol layers and
their colours are small stand-ins (the real symbols are read by tests/qgis_headless/check_panel_map_colors.py).
"""
import colorsys
import importlib
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_symbology_ring_test"


def _load():
    for name, path in (("", _ROOT), (".adapters", _ROOT / "adapters"), (".adapters.modules", _ROOT / "adapters" / "modules")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return importlib.import_module(f"{_PKG}.adapters.modules.symbology")


symbology = _load()
NO_PEN, SOLID, DASH, NO_BRUSH, BRUSH = "NoPen", "SolidLine", "DashLine", "NoBrush", "SolidPattern"


class Color:
    """The QColor of the symbol layers: ``#rrggbb`` and an alpha."""

    def __init__(self, text, alpha=255):
        self._text, self._alpha = text.lower(), alpha

    def isValid(self):
        return True

    def alpha(self):
        return self._alpha

    def name(self):
        return self._text

    def _hsv(self):
        return colorsys.rgb_to_hsv(*(int(self._text[index:index + 2], 16) / 255 for index in (1, 3, 5)))

    def hsvSaturationF(self):
        return self._hsv()[1]

    def valueF(self):
        return self._hsv()[2]


class Part:
    """A symbol layer with a fill and a stroke (a simple marker or a simple fill)."""

    def __init__(self, fill, ring, brush=BRUSH, stroke=DASH, fill_alpha=255, ring_alpha=255):
        self._fill, self._ring = Color(fill, fill_alpha), Color(ring, ring_alpha)
        self._brush, self._stroke = brush, stroke

    def brushStyle(self):
        return self._brush

    def strokeStyle(self):
        return self._stroke

    def color(self):
        return self._fill

    def fillColor(self):
        return self._fill

    def strokeColor(self):
        return self._ring


class Line:
    def __init__(self, color, pen=SOLID):
        self._color, self._pen = Color(color), pen

    def penStyle(self):
        return self._pen

    def color(self):
        return self._color


@pytest.fixture(autouse=True)
def pens(monkeypatch):
    monkeypatch.setattr(symbology, "Qt", types.SimpleNamespace(
        PenStyle=types.SimpleNamespace(NoPen=NO_PEN), BrushStyle=types.SimpleNamespace(NoBrush=NO_BRUSH)))


@pytest.mark.parametrize("fill, ring, seen", [
    ("#ffffff", "#fb6a4a", "#fb6a4a"),  # the layer of the product owner: white, ringed in a colour of status
    ("#fefefe", "#2a9d9f", "#2a9d9f"),  # near white
    ("#ffffff", "#808080", "#ffffff"),  # a grey ring: ink, no colour code
    ("#ffffff", "#000000", "#ffffff"),
    ("#ffffff", "#232323", "#ffffff"),  # the default outline of QGIS
    ("#ffffff", "#e0b0b0", "#ffffff"),  # a ring too pale to be a colour (saturation 0.22)
    ("#ffe0e0", "#fb6a4a", "#ffe0e0"),  # a pale fill that is a colour: the fill, as ever
    ("#d9783e", "#2a9d9f", "#d9783e"),  # a coloured fill: the fill, whatever the ring
    ("#cccccc", "#fb6a4a", "#cccccc"),  # a grey fill is not blank
])
def test_a_white_fill_ringed_in_a_colour_is_seen_in_that_colour(fill, ring, seen):
    assert symbology._part_color(Part(fill, ring)) == seen


def test_the_ring_counts_only_where_it_is_drawn():
    assert symbology._part_color(Part("#ffffff", "#fb6a4a", stroke=NO_PEN)) == "#ffffff"
    assert symbology._part_color(Part("#ffffff", "#fb6a4a", ring_alpha=10)) == "#ffffff"
    assert symbology._part_color(Part("#ffffff", "#fb6a4a", brush=NO_BRUSH)) == "#fb6a4a"  # an outline only, as ever
    assert symbology._part_color(Part("#ffffff", "#fb6a4a", fill_alpha=0)) == "#fb6a4a"  # a transparent fill, as ever
    assert symbology._part_color(Part("#ffffff", "#fb6a4a", brush=NO_BRUSH, stroke=NO_PEN)) is None


def test_a_line_is_its_colour_whatever_it_is():
    assert symbology._part_color(Line("#ffffff")) == "#ffffff"
    assert symbology._part_color(Line("#fb6a4a")) == "#fb6a4a"
    assert symbology._part_color(Line("#fb6a4a", pen=NO_PEN)) is None


def test_a_symbol_takes_the_ring_of_its_first_layer_that_draws():
    class Symbol:
        def __init__(self, *parts):
            self._parts = parts

        def symbolLayerCount(self):
            return len(self._parts)

        def symbolLayer(self, index):
            return self._parts[index]

    class Enabled(Part):
        def enabled(self):
            return True
    assert symbology.symbol_color(Symbol(Enabled("#ffffff", "#fb6a4a"), Enabled("#2a9d9f", "#000000"))) == "#fb6a4a"
