# -*- coding: utf-8 -*-
"""
FilterMate 5 selection strip between EXPLORING and FILTERING (mockup): the
pure text builders of ``ui/widgets/selection_strip.py``.

Loaded by path under a private synthetic package, like the coverage widget
tests: Qt / QGIS resolve to the root mocks.
"""
import importlib
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_selection_strip_test"


def _load():
    for name, path in (
        ("", _ROOT),
        (".core", _ROOT / "core"),
        (".core.domain", _ROOT / "core" / "domain"),
        (".ui", _ROOT / "ui"),
        (".ui.widgets", _ROOT / "ui" / "widgets"),
        (".ui.widgets.coverage_panels", _ROOT / "ui" / "widgets" / "coverage_panels"),
    ):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        package.__package__ = _PKG + name
        sys.modules[_PKG + name] = package
    return (importlib.import_module(f"{_PKG}.ui.widgets.selection_strip"),
            importlib.import_module(f"{_PKG}.filtermate_core.domain.raster_filter_criteria"))


strip, criteria = _load()
RasterSelection, Mode, Derivative = criteria.RasterSelection, criteria.RasterSelectionMode, criteria.RasterDerivative


class TestVectorValue:
    def test_counted_features(self):
        assert strip.vector_strip_value("multiple_selection", 3) == "3 feature(s)"
        assert strip.vector_strip_value("custom_selection", 12438) == "12 438 feature(s)"

    def test_single_selection_without_feature_stops_the_filter(self):
        assert strip.vector_strip_value("single_selection", 0) == "no feature selected"

    def test_multiple_selection_without_feature_stops_the_filter(self):
        # FilteringOrchestrator: « No valid selection », not the whole layer
        assert strip.vector_strip_value("multiple_selection", 0) == "no feature selected"
        assert strip.vector_strip_value("multiple_selection", None) == "no feature selected"

    def test_custom_selection_without_expression_uses_the_whole_layer(self):
        assert strip.vector_strip_value("custom_selection", None) == "whole layer"

    def test_custom_expression_matching_nothing(self):
        assert strip.vector_strip_value("custom_selection", 0, has_expression=True) == "0 feature(s)"

    def test_custom_expression_not_evaluated_yet(self):
        assert strip.vector_strip_value("custom_selection", None, has_expression=True) == "expression"

    def test_translation_function_is_used(self):
        assert strip.vector_strip_value("multiple_selection", 2, translate=lambda t: t.replace("feature(s)", "entité(s)")) \
            == "2 entité(s)"


class TestRasterValue:
    def test_range_with_kept_share(self):
        selection = RasterSelection(minimum=200.0, maximum=260.0)
        assert strip.raster_strip_value(selection, 0.389) == "200 – 260 · 38.9 %"

    def test_a_few_pixels_are_not_shown_as_none(self):
        # 2026-10-18: the pools a pipette click selects are 0.012 % of an orthophoto, "0.0 %" read as nothing.
        selection = RasterSelection(mode=Mode.EXPRESSION, expression='abs("ortho@1" - 98) <= 28')
        assert strip.raster_strip_value(selection, 0.00012) == "raster expression · 0.012 %"
        assert strip.percent_text(0.0) == "0.0 %"
        assert strip.percent_text(1e-7) == "0.00001 %"
        assert strip.percent_text(0.0001) == "0.01 %"  # no trailing zero

    def test_the_two_notations_meet_at_a_tenth_of_a_percent(self):
        assert [strip.percent_text(r) for r in (0.0005, 0.00099, 0.001, 0.00104)] == ["0.05 %", "0.099 %", "0.1 %", "0.1 %"]

    def test_nan_and_negative(self):
        assert strip.percent_text(float("nan")) == "–"
        assert strip.percent_text(-0.2) == "0.0 %"

    def test_open_ranges(self):
        assert strip.raster_strip_value(RasterSelection(minimum=2.5), None) == "≥ 2.5"
        assert strip.raster_strip_value(RasterSelection(maximum=10.0), None) == "≤ 10"

    def test_terrain_derivative_keeps_its_unit(self):
        selection = RasterSelection(minimum=0.0, maximum=15.0, derivative=Derivative.SLOPE_PERCENT)
        assert strip.raster_strip_value(selection, 0.5) == "0 – 15 % · 50.0 %"

    def test_classes(self):
        selection = RasterSelection(mode=Mode.CLASSES, classes=frozenset({1, 4, 7}))
        assert strip.raster_strip_value(selection, 0.12) == "3 class(es) · 12.0 %"

    def test_expression_has_no_share(self):
        selection = RasterSelection(mode=Mode.EXPRESSION, expression='"mnt@1" > 200')
        assert strip.raster_strip_value(selection, None) == "raster expression"

    def test_no_selection(self):
        assert strip.raster_strip_value(None, None) == "no constraint"


class TestPointCloudValue:
    def test_counted_classes(self):
        assert strip.point_cloud_strip_value(18_900_000, 38_400_000) == "18.9 M / 38.4 M (49.2 %)"

    def test_height_above_the_dtm_makes_it_an_upper_bound(self):
        assert strip.point_cloud_strip_value(9_800_000, 38_400_000, at_most=True).startswith("≤ 9.8 M")

    def test_uncounted_criteria_show_the_expression(self):
        assert strip.point_cloud_strip_value(None, 38_400_000, " Z >= 200 ") == "Z >= 200"

    def test_no_criteria_keeps_every_point(self):
        assert strip.point_cloud_strip_value(None, 38_400_000, "") == "all points · 38.4 M"
        assert strip.point_cloud_strip_value(None, None, "") == "all points"


class TestBand:
    """What is chosen, then what it keeps: the band over FILTERING with the cards."""

    def test_names(self):
        assert strip.names_text(["Ground", "Water"]) == "Ground, Water"
        assert strip.names_text(["Ground", "Water", "Building", "Rail", "Noise"]) == "Ground, Water, Building + 2"
        assert strip.names_text([]) == ""

    def test_a_range_and_its_share(self):
        selection = RasterSelection(mode=Mode.RANGE, minimum=3, maximum=8)
        assert strip.raster_band(selection, 0.12) == ("3 – 8", "12.0 %")
        assert strip.raster_band(selection, None) == ("3 – 8", "")
        assert strip.raster_band(None, 0.5) == ("", "")

    def test_classes_are_named(self):
        selection = RasterSelection(mode=Mode.CLASSES, classes=(1, 3))
        assert strip.raster_band(selection, 0.333, names=["Water", "Forest"]) == ("Water, Forest", "33.3 %")

    def test_the_pipette_is_not_a_formula(self):
        selection = RasterSelection(mode=Mode.EXPRESSION, expression='"r@1"  >\n 3')
        assert strip.raster_band(selection, None, picks=2) == ("2 colour(s) picked", "")
        assert strip.raster_band(selection, None) == ('"r@1" > 3', "")

    def test_objects_of_a_raster(self):
        selection = RasterSelection(mode=Mode.RANGE, minimum=3, maximum=8)
        assert strip.raster_band(selection, 0.1, detected=(4, 125.0, False)) == ("4 object(s)", "125 m²")

    def test_a_whole_cloud(self):
        assert strip.point_cloud_band([], None, 146_906) == ("", "146.9 k points")
        assert strip.point_cloud_band([], None, None) == ("", "")

    def test_the_classes_of_a_cloud(self):
        assert strip.point_cloud_band(["Building"], 89_000, 1_000_000) == ("Building", "89.0 k points · 8.9 %")
        assert strip.point_cloud_band(["Building"], None, None) == ("Building", "")

    def test_a_height_above_the_ground_is_an_upper_bound(self):
        assert strip.point_cloud_band(["Building"], 100, 1000, height=2.5) == ("Building · height ≥ 2.5 m",
                                                                              "≤ 100 points · 10.0 %")
        assert strip.point_cloud_band([], None, 1000, height=2.0) == ("height ≥ 2 m", "")

    def test_an_expression_of_a_cloud(self):
        assert strip.point_cloud_band([], None, 1000, "Z > 3  AND\n Z < 8") == ("Z > 3 AND Z < 8", "")

    def test_objects_of_a_cloud(self):
        assert strip.point_cloud_band(["Building"], 10, 100, detected=(1, 120.0, False)) == ("1 object(s)", "120 m²")


@pytest.mark.parametrize("text, parts", [
    ("28 entités", ["28", "entités"]),
    ("36 lieux sur 48", ["36", "lieux", "sur", "48"]),
    ("89.0 k points · 1.2 %", ["89.0 k", "points", "·", "1.2 %"]),
    ("≤ 89.0 k points", ["≤ 89.0 k", "points"]),
    ("200 – 260 · 38.9 %", ["200 – 260", "·", "38.9 %"]),
    ("3.4 ha", ["3.4 ha"]),
    ("12.3 M points", ["12.3 M", "points"]),
    ("Slope 10 – 25 ° · 4.0 %", ["Slope", "10 – 25 °", "·", "4.0 %"]),
    ("all points · 1.2 M", ["all", "points", "·", "1.2 M"]),
    ("Zone M 12", ["Zone", "M", "12"]),  # a letter is a unit after a figure only
    ("", [""]),
])
def test_a_cut_never_parts_a_figure_from_its_unit_nor_a_range_from_its_end(text, parts):
    """« 89.0 … » read 89 where 89 000 points were kept, « 200 – … » lost the end of its range (review of 24/12/2026)."""
    assert strip.whole_parts(text) == parts
    assert " ".join(strip.whole_parts(text)) == text


def test_what_is_kept_is_cut_between_two_of_its_parts():
    def up_to(count):
        return lambda said: len(said) <= count
    assert strip.cut_at_a_part("89.0 k points · 1.2 %", up_to(16)) == "89.0 k points …"  # never « points · … »
    assert strip.cut_at_a_part("89.0 k points · 1.2 %", up_to(13)) == "89.0 k …"
    assert strip.cut_at_a_part("89.0 k points · 1.2 %", up_to(7)) is None  # « 89.0 … » is never said
    assert strip.cut_at_a_part("200 – 260 · 38.9 %", up_to(12)) == "200 – 260 …"
    assert strip.cut_at_a_part("200 – 260 · 38.9 %", up_to(9)) is None
    assert strip.cut_at_a_part("≤ 89.0 k points", up_to(12)) == "≤ 89.0 k …"
    assert strip.cut_at_a_part("28 entités", up_to(5)) == "28 …"
    assert strip.cut_at_a_part("3.4 ha", up_to(3)) is None


def test_names_match_the_dock_style_selectors():
    qss = (_ROOT / "resources" / "styles" / "mockup.qss").read_text(encoding="utf-8")
    for name in (strip.STRIP_NAME, strip.VALUE_NAME):
        assert f"#{name}" in qss
    for kind in ("raster", "point_cloud"):
        assert f'{strip.KIND_PROPERTY}="{kind}"' in qss


def test_every_strip_token_has_a_light_and_a_dark_value():
    qss = (_ROOT / "resources" / "styles" / "mockup.qss").read_text(encoding="utf-8")
    design = (_ROOT / "ui" / "styles" / "mockup_design.py").read_text(encoding="utf-8")
    for kind in ("vector", "raster", "point_cloud"):
        for part in ("bg", "border", "text"):
            token = f"fm_strip_{kind}_{part}"
            assert "{" + token + "}" in qss
            assert design.count(f"'{token}'") == 2  # dark and light
