# -*- coding: utf-8 -*-
"""A symbol with a white fill ringed in a colour is seen in the colour of the ring (asked on 21/12/2026).

The product owner draws his layers by status with rules: most symbols are a white fill and a dashed outline of the
colour of the status, and a chart of such a layer gave white bars. A white fill ringed in black or dark grey is an
ink drawing: no colour code, it stays white; a ring of a lighter grey is a code as a colour is (his status « to do » is
a grey dashed ring: review of 21/12/2026). The ring may be another layer of the symbol. The module is loaded for real
under a synthetic package; the symbol layers and their colours are small stand-ins (the real symbols are read by
tests/qgis_headless/check_panel_map_colors.py).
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

    def enabled(self):
        return True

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


class Picture:
    """A marker without a pen style (an SVG, a font marker): its stroke is drawn only with a width."""

    def __init__(self, fill, ring, width):
        self._fill, self._ring, self._width = Color(fill), Color(ring), width

    def enabled(self):
        return True

    def color(self):
        return self._fill

    def fillColor(self):
        return self._fill

    def strokeColor(self):
        return self._ring

    def strokeWidth(self):
        return self._width


class Line:
    def __init__(self, color, pen=SOLID):
        self._color, self._pen = Color(color), pen

    def enabled(self):
        return True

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
    ("#ffffff", "#9e9e9e", "#9e9e9e"),  # his status « to do »: a grey ring is a code too
    ("#ffffff", "#808080", "#808080"),
    ("#ffffff", "#e0b0b0", "#e0b0b0"),  # a pale ring that is not white
    ("#ffffff", "#500000", "#500000"),  # dark, but a colour
    ("#ffffff", "#000000", "#ffffff"),  # ink: black
    ("#ffffff", "#232323", "#ffffff"),  # ink: the default outline of QGIS
    ("#ffffff", "#595959", "#ffffff"),  # ink: a dark grey (value 0.35)
    ("#ffffff", "#fafafa", "#ffffff"),  # a white ring rings nothing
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


class Symbol:
    def __init__(self, *parts):
        self._parts = parts

    def symbolLayerCount(self):
        return len(self._parts)

    def symbolLayer(self, index):
        return self._parts[index]


def test_a_symbol_takes_the_ring_of_its_first_layer_that_draws():
    assert symbology.symbol_color(Symbol(Part("#ffffff", "#fb6a4a"), Part("#2a9d9f", "#000000"))) == "#fb6a4a"


def test_a_stroke_without_a_pen_style_rings_only_with_a_width():
    """An SVG or a font marker has no pen style: a stroke of no width draws nothing, its colour is no ring."""
    assert symbology._part_color(Picture("#ffffff", "#fb6a4a", 0.4)) == "#fb6a4a"
    assert symbology._part_color(Picture("#ffffff", "#fb6a4a", 0)) == "#ffffff"
    assert symbology._part_color(Part("#ffffff", "#fb6a4a", stroke=SOLID)) == "#fb6a4a"  # a hairline is drawn


@pytest.mark.parametrize("parts, seen", [
    # a white fill without a stroke, outlined by a line layer of the symbol: a common way to ring a polygon
    ((Part("#ffffff", "#000000", stroke=NO_PEN), Line("#fb6a4a")), "#fb6a4a"),
    ((Part("#ffffff", "#000000", stroke=NO_PEN), Line("#9e9e9e")), "#9e9e9e"),
    ((Part("#ffffff", "#000000", stroke=NO_PEN), Line("#000000")), "#ffffff"),  # an ink outline: white, as ever
    ((Part("#ffffff", "#232323", stroke=SOLID), Part("#2a9d9f", "#2a9d9f")), "#2a9d9f"),  # a white disc, a dot in it
    ((Part("#ffffff", "#232323", stroke=SOLID), Part("#ffffff", "#ffffff")), "#ffffff"),  # white all through
    ((Part("#ffffff", "#232323", stroke=SOLID), Line("#fb6a4a", pen=NO_PEN)), "#ffffff"),  # a layer that draws nothing
    ((Part("#d9783e", "#232323"), Part("#ffffff", "#2a9d9f")), "#d9783e"),  # a colour first: that colour, as ever
])
def test_a_blank_first_layer_takes_the_colour_another_layer_rings_it_with(parts, seen):
    assert symbology.symbol_color(Symbol(*parts)) == seen
