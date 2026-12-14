# -*- coding: utf-8 -*-
"""The work area of the agent, as rules: what a request wrote, the order of the cascade, what a layer of a service
becomes (copy under the threshold, stream above, unknown when not counted), and the words said to the user."""
import pytest

from core.agent import work_area as w

pytestmark = pytest.mark.unit


class TestParseArea:
    @pytest.mark.parametrize("text", [None, "", "   ", 0, {}])
    def test_nothing_is_the_cascade(self, text):
        assert w.parse_area(text) == ("empty", None)

    def test_words_force_a_rung(self):
        assert w.parse_area("view") == ("word", w.VIEW)
        assert w.parse_area("Visible map") == ("word", w.VIEW)
        assert w.parse_area("project") == ("word", w.PROJECT)

    @pytest.mark.parametrize("value", ["1.2, 43.5, 2.0, 44", "[1.2,43.5,2.0,44]", [1.2, 43.5, 2, 44], (1.2, 43.5, 2, 44),
                                       "[1.2, 43.5, 2.0, 44]"])
    def test_a_box_is_four_numbers_in_degrees(self, value):
        assert w.parse_area(value) == ("box", (1.2, 43.5, 2.0, 44.0))

    def test_a_box_of_something_else_is_a_name(self):
        assert w.parse_area([1, 2, 3])[0] == "name"
        assert w.parse_area([1, 2, 3, float("inf")])[0] == "name"
        assert w.parse_area([True, False, 1, 2])[0] == "name"

    def test_a_wkt_and_its_srid(self):
        assert w.parse_area("POLYGON((0 0,1 0,1 1,0 0))") == ("wkt", ("POLYGON((0 0,1 0,1 1,0 0))", ""))
        kind, (wkt, authid) = w.parse_area("SRID=2154;MULTIPOLYGON(((0 0,1 0,1 1,0 0)))")
        assert (kind, authid) == ("wkt", "EPSG:2154") and wkt.startswith("MULTIPOLYGON")

    def test_a_ring_written_without_commas_is_put_right(self):
        """2026-12-14: read by QGIS as one point, refused as "a point or a line", and asked again by the model."""
        wkt, repaired, problem = w.repaired_wkt("POLYGON((14.45 35.86 14.58 35.86 14.58 35.94 14.45 35.94 14.45 35.86))")
        assert (wkt, repaired, problem) == (
            "POLYGON((14.45 35.86, 14.58 35.86, 14.58 35.94, 14.45 35.94, 14.45 35.86))", True, "")
        several, repaired, problem = w.repaired_wkt("MULTIPOLYGON(((0 0 1 0 1 1 0 0)),((5 5, 6 5, 6 6, 5 5)))")
        assert several == "MULTIPOLYGON(((0 0, 1 0, 1 1, 0 0)),((5 5, 6 5, 6 6, 5 5)))" and repaired and not problem
        # The first point written another way is the same point.
        assert w.repaired_wkt("POLYGON((1e2 2 3 4 5 6 100 2.0))")[:2] == ("POLYGON((1e2 2, 3 4, 5 6, 100 2.0))", True)
        # Numbers as people write them too.
        assert w.repaired_wkt("POLYGON((.5 -.5 1. 0 1 1 .5 -.5))")[:2] == ("POLYGON((.5 -.5, 1. 0, 1 1, .5 -.5))", True)

    @pytest.mark.parametrize("wkt", [
        "POLYGON((4.78 45.70, 4.92 45.70, 4.92 45.80, 4.78 45.80, 4.78 45.70))", "POLYGON((0 0,1 0,1 1,0 0))",
        "POINT(4.84 45.76)", "POINT Z (1 2 3)", "POINT ZM (1 2 3 4)", "MULTIPOINT((1 2),(3 4))", "POLYGON EMPTY",
        "LINESTRING(0 0, 1 1)", "GEOMETRYCOLLECTION(POINT(1 2),LINESTRING(0 0,1 1))", ""])
    def test_a_wkt_with_its_commas_is_left_as_it_is(self, wkt):
        assert w.repaired_wkt(wkt) == (wkt, False, "")

    @pytest.mark.parametrize("wkt,count", [
        ("POLYGON((1 2 3 4 5 6))", 6),  # three points that close: no area, and two points in three dimensions
        ("POLYGON((0 0 1 0 1 1 5 5))", 8),  # not closed
        ("POLYGON((1 2 3 4 5 6 7 8 9 1 2 3))", 12),  # closed in three dimensions: read two by two it does not
        ("POLYGON((0 0 1 0 1 1 0 0 9))", 9),  # an odd count
        # A ring in three dimensions that starts at 0 0 0 closes read two by two as well: two readings, none taken.
        ("POLYGON((0 0 0 1 0 0 1 1 0 0 0 0))", 12),
        ("POLYGON Z ((0 0 5 1 0 5 1 1 5 0 0))", 11),
        ("POLYGON Z ((0 0 1 0 1 1 0 0))", 8),  # it says Z: its points are not read two by two
        ("POLYGON M((0 0 1 0 1 1 0 0))", 8),
        ("POLYGON((0 0 1 1 0 0))", 6),  # closes, with two points that differ: no ring
        # Four numbers a point: closes read two by two, and does not read three by three. It says ZM, spaced or not.
        ("POLYGON ZM ((0 0 0 0 1 0 0 0 1 1 0 0 0 0 0 0))", 16),
        ("POLYGONZM((0 0 0 0 1 0 0 0 1 1 0 0 0 0 0 0))", 16),
        ("LINESTRING(1 2 3 4 5 6 7 8)", 8)])
    def test_a_row_with_more_than_one_reading_is_refused_with_what_to_write(self, wkt, count):
        text, repaired, problem = w.repaired_wkt(wkt)
        assert text == wkt and not repaired
        assert f"{count} numbers in a row" in problem and "no comma" in problem and "POLYGON((x1 y1, x2 y2" in problem

    def test_digits_qgis_does_not_read_are_not_put_right(self):
        """float() reads the digits of every script, QGIS those of ASCII: a ring "repaired" would be a null geometry."""
        wkt = "POLYGON((\u0661 \u0662 3 4 5 6 \u0661 \u0662))"
        assert w.repaired_wkt(wkt) == (wkt, False, "")

    def test_a_long_row_of_digits_is_read_once(self):
        """A second review of 2026-12-14: 8,000 digits and a letter took 1.35 s, every way to part them being tried,
        and the 100,000 characters an extent may have would have held QGIS for minutes."""
        import time
        started = time.perf_counter()
        wkt = "POLYGON((" + "1" * 100_000 + " x))"
        assert w.repaired_wkt(wkt) == (wkt, False, "")
        assert time.perf_counter() - started < 1.0

    def test_what_is_no_text_is_no_wkt(self):
        assert w.repaired_wkt(None) == ("", False, "")

    def test_a_name_is_a_layer(self):
        assert w.parse_area("Communes") == ("name", "Communes")
        assert w.parse_area("  Albi ") == ("name", "Albi")


class TestCascade:
    def test_the_order_is_named_then_project_then_view(self):
        assert w.CASCADE == (w.GIVEN, w.PROJECT, w.VIEW)

    def test_the_first_with_a_value_wins_whatever_the_order_given(self):
        assert w.first_available([(w.VIEW, "v"), (w.PROJECT, "p"), (w.GIVEN, "g")]) == (w.GIVEN, "g")
        assert w.first_available([(w.VIEW, "v"), (w.PROJECT, "p"), (w.GIVEN, None)]) == (w.PROJECT, "p")
        assert w.first_available([(w.VIEW, "v"), (w.PROJECT, None)]) == (w.VIEW, "v")
        assert w.first_available([(w.VIEW, None)]) == ("", None)

    def test_the_words_say_which_rung(self):
        assert w.describe(w.GIVEN, "layer 'Communes'") == "the extent of layer 'Communes'"
        assert "data of the project (3 layer(s))" in w.describe(w.PROJECT, "3 layer(s)")
        assert w.describe(w.VIEW) == "the visible map"


class TestDecide:
    def test_a_commune_is_a_copy_a_region_is_a_stream(self):
        assert w.decide(2_300) == w.COPY      # the parcels of a commune
        assert w.decide(480_000) == w.STREAM  # those of a region

    def test_the_threshold_is_included(self):
        assert w.decide(w.DEFAULT_AUTO_FEATURES) == w.COPY
        assert w.decide(w.DEFAULT_AUTO_FEATURES + 1) == w.STREAM

    def test_not_counted_stays_on_the_service(self):
        assert w.decide(None) == w.UNKNOWN
        assert w.decide(-1) == w.UNKNOWN

    def test_the_threshold_never_passes_what_a_copy_holds(self):
        assert w.decide(300_000, auto_features=1_000_000, max_features=200_000) == w.STREAM
        assert w.decide(0, auto_features=0) == w.COPY and w.decide(1, auto_features=0) == w.STREAM


class TestWords:
    def test_each_mode_says_what_the_layer_is_and_why(self):
        copy = w.zone_words("Parcelles", w.COPY, 2300, "layer 'Albi'", 10_000)
        stream = w.zone_words("Parcelles", w.STREAM, 480_000, "the visible map", 10_000)
        unknown = w.zone_words("Parcelles", w.UNKNOWN, None, "the visible map", 10_000)
        assert "temporary files" in copy and "2 300" in copy
        assert "stays on its service" in stream and "480 000" in stream and "10 000" in stream
        assert "did not say" in unknown and "cut to that area" in unknown


class TestTheAreaTheUserChose:
    """The chip under the line of the panel keeps a choice with the project: parse_choice / choice_text."""

    @pytest.mark.parametrize("kind, value, text", [
        ("", "", ""), ("project", "", "project"), ("view", "", "view"), ("layer", "communes_1a2b", "layer:communes_1a2b"),
    ])
    def test_it_is_written_and_read_back(self, kind, value, text):
        assert w.choice_text(kind, value) == text
        assert w.parse_choice(text) == (kind, value)

    @pytest.mark.parametrize("text", [None, 12, "", "  ", "layer:", "layer", "somewhere", "layer:" + "x" * 400, ["view"]])
    def test_what_cannot_be_read_is_automatic(self, text):
        assert w.parse_choice(text) == ("", "")

    def test_a_kind_it_does_not_know_is_not_kept(self):
        assert w.choice_text("given", "x") == "" and w.choice_text("layer", "") == ""


class TestAWktWithNoCrs:
    """find_place answers its extent in degrees, as a WKT with no SRID; given as ``area`` on a map in Lambert 93 or in
    Web Mercator it was read in metres: an empty copy, or the wrong area (audit of 2026-11-30)."""

    def test_the_extent_of_a_place_reads_as_degrees(self):
        assert w.reads_as_degrees(1.35, 43.53, 1.52, 43.67)       # Toulouse, as find_place gives it
        assert w.reads_as_degrees(-180, -90, 180, 90)
        assert w.reads_as_degrees(2.35, 48.85, 2.35, 48.85)       # a point: the tool that needs an area says so

    @pytest.mark.parametrize("box", [
        (570000.0, 6270000.0, 580000.0, 6285000.0),               # the same city in EPSG:2154
        (150000.0, 5400000.0, 170000.0, 5420000.0),               # in EPSG:3857
        (1.52, 43.53, 1.35, 43.67), (1.35, 43.67, 1.52, 43.53),   # not a rectangle
        (-181.0, 0.0, 0.0, 1.0), (0.0, 0.0, 1.0, 90.5),
        (float("nan"), 0.0, 1.0, 1.0), (0.0, 0.0, float("inf"), 1.0),
    ])
    def test_anything_else_does_not(self, box):
        assert not w.reads_as_degrees(*box)

    @pytest.mark.parametrize("named, map_valid, map_geographic, box, expected", [
        ("", True, False, (1.35, 43.53, 1.52, 43.67), "EPSG:4326"),   # a projected map: the place, in degrees
        ("", False, False, (1.35, 43.53, 1.52, 43.67), "EPSG:4326"),  # an empty project has no CRS yet
        ("", True, True, (1.35, 43.53, 1.52, 43.67), ""),             # a map in degrees: its own CRS, as before
        ("", True, False, (570000.0, 6270000.0, 580000.0, 6285000.0), ""),  # the view of map_context
        ("EPSG:2154", True, False, (1.0, 43.0, 2.0, 44.0), "EPSG:2154"),    # what the request says is never guessed
    ])
    def test_the_crs_a_wkt_is_read_in(self, named, map_valid, map_geographic, box, expected):
        assert w.wkt_crs(named, box, map_valid, map_geographic) == expected
