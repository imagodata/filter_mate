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
