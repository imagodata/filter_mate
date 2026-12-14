# -*- coding: utf-8 -*-
"""OpenStreetMap features of the agent (``core/agent/osm.py``): the tags a model may ask, the query written from
them, how the answer is read."""
import pytest

from core.agent.open_data import KIND_OVERPASS, KINDS, NO_DATA_KINDS, NO_FILE_KINDS, parse_extra_domains, resolve_platform
from core.agent.osm import (
    DEFAULT_SERVER, GEOMETRIES, MAX_AREA_KM2, MAX_BYTES, MAX_TAGS, SERVERS, Tag, area_km2, area_problem, columns,
    closed_way_is_area, cut_problem, default_name, gdal_config, layer_title, matches, overpass_query, read_tags,
    remark_problem, status_problem, status_refusal, summary, way_tags,
)
from core.agent import osm
from core.agent.sources import BUILT_IN, describe_enabled, make_source, model_name, platform_aliases, platform_domains

pytestmark = pytest.mark.unit
LYON = [4.77, 45.70, 4.90, 45.81]


def test_every_overpass_server_is_a_source_and_a_platform_that_gives_no_file():
    sources = {source.id: source for source in BUILT_IN}
    assert len({server.id for server in SERVERS}) == len(SERVERS) >= 2 and DEFAULT_SERVER == SERVERS[0].id == "overpass_fr"
    for server in SERVERS:
        assert server.url.startswith("https://") and server.url.endswith("/api/interpreter") and server.note
        assert sources[server.id].kind == KIND_OVERPASS and sources[server.id].address == server.url
        assert resolve_platform(server.id) == (KIND_OVERPASS, server.url)
    # Ticked alone it opens neither search_open_data nor the web to add_layer; a user can add a server of their own.
    assert KIND_OVERPASS in NO_DATA_KINDS and KIND_OVERPASS in NO_FILE_KINDS and KIND_OVERPASS in KINDS


def test_a_server_the_user_added_is_named_to_the_model_by_its_id():
    mine = make_source("https://overpass.example.org/api/interpreter?key=SECRET", "overpass", "Mine")
    names = describe_enabled([mine, next(source for source in BUILT_IN if source.id == "overpass_fr")])
    assert names["osm"] == [f"{mine.id} (Mine)", "overpass_fr"] and names["platforms"] == []
    assert "SECRET" not in model_name(mine) and "example.org" not in str(names)
    assert platform_aliases([mine]) == {mine.id: "https://overpass.example.org/api/interpreter?key=secret"}
    assert parse_extra_domains(platform_domains([mine])) == {
        "https://overpass.example.org/api/interpreter?key=secret": (KIND_OVERPASS, mine.address)}


def test_tags_are_read_one_by_one():
    tags = read_tags([{"key": "amenity", "value": "hospital"}, {"key": "building"}, {"key": "addr:street", "value": ""},
                      {"key": "amenity", "value": "hospital"}])
    assert tags == [Tag("amenity", "hospital"), Tag("building"), Tag("addr:street")]
    assert [tag.column for tag in tags] == ["amenity", "building", "addr_street"]
    assert [tag.shown() for tag in tags] == ["amenity=hospital", "building", "addr:street"]
    assert read_tags([{"key": "name", "value": "Hôpital Édouard Herriot"}])[0].value == "Hôpital Édouard Herriot"
    assert len(read_tags([{"key": f"k{index}"} for index in range(MAX_TAGS)])) == MAX_TAGS


@pytest.mark.parametrize("tags", [
    [], None, "amenity=hospital", {"key": "amenity"}, [["amenity", "hospital"]], [{"value": "hospital"}],
    [{"key": 'amenity"]'}], [{"key": "amenity](1,2,3,4);node"}], [{"key": "a b"}], [{"key": "1a"}], [{"key": ""}],
    [{"key": "a\\b"}], [{"key": "k" * 61}], [{"key": "osm_id"}], [{"key": "other_tags"}], [{"key": "osm:type"}],
    [{"key": "amenity", "value": 'x"];node(1);out;'}], [{"key": "amenity", "value": "a\\"}],
    [{"key": "amenity", "value": "a\nb"}], [{"key": "amenity", "value": " hospital"}],
    [{"key": "amenity", "value": "v" * 81}], [{"key": "amenity", "value": 3}],
    [{"key": "addr:street"}, {"key": "addr_street"}], [{"key": f"k{index}"} for index in range(MAX_TAGS + 1)],
])
def test_what_is_no_tag_is_refused(tags):
    with pytest.raises(ValueError):
        read_tags(tags)


@pytest.mark.parametrize("tags, word", [
    ([{"key": "Name"}], "share a column"), ([{"key": "NAME"}], "share a column"),
    ([{"key": "OSM_ID"}], "column every layer has"), ([{"key": "Osm_Type"}], "column every layer has"),
    ([{"key": "Other_Tags"}], "column every layer has"), ([{"key": "fid"}], "column every layer has"),
    ([{"key": "FID"}], "column every layer has"), ([{"key": "geom"}], "column every layer has"),
    ([{"key": "osm:id"}], "column every layer has"),
    ([{"key": "Building"}, {"key": "building"}], "share a column"),
    ([{"key": "addr:street"}, {"key": "Addr_Street"}], "share a column"),
])
def test_a_key_that_would_take_the_column_of_another_is_refused_whatever_its_case(tags, word):
    """A GeoPackage tells no column from another by its case: OSM_ID replaced the identifier of every feature,
    and with GDAL 3.4 the layer could not be opened (2026-11-15)."""
    with pytest.raises(ValueError, match=word):
        read_tags(tags)


def test_keys_that_only_look_alike_are_kept():
    tags = read_tags([{"key": "name"}, {"key": "name:fr"}, {"key": "FIXME"}, {"key": "building", "value": "yes"},
                      {"key": "building", "value": "house"}])
    assert [tag.column for tag in tags] == ["name", "name_fr", "FIXME", "building", "building"]
    assert columns(tags) == ["name", "name_fr", "FIXME", "building"]


def test_the_query_is_written_from_the_tags_and_the_bounds_alone():
    query = overpass_query(read_tags([{"key": "amenity", "value": "hospital"}, {"key": "building"}]), LYON)
    assert query == ("[out:xml][timeout:60][maxsize:67108864];\n(\n"
                     '  nwr["amenity"="hospital"](45.7000000,4.7700000,45.8100000,4.9000000);\n'
                     '  nwr["building"](45.7000000,4.7700000,45.8100000,4.9000000);\n'
                     ");\n(._;>;);\nout body;\n")
    assert f"[maxsize:{MAX_BYTES}]" in query
    # The nodes of the ways, and everything in the order of an OpenStreetMap file: GDAL builds no area otherwise.
    assert query.index("(._;>;);") < query.index("out body;") and "out skel" not in query


def test_the_keys_asked_are_columns_of_every_layer():
    config = gdal_config(read_tags([{"key": "healthcare"}, {"key": "highway", "value": "primary"}, {"key": "addr:street"}]))
    assert "[general]" not in config  # GDAL 3.4 does not know the section
    assert config.splitlines()[1] == "attribute_name_laundering=yes"
    for layer in ("points", "lines", "multipolygons", "multilinestrings", "other_relations"):
        assert f"[{layer}]\nosm_id=yes" in config
    assert config.count("attributes=name,healthcare,highway,addr:street") == 5
    areas = config.splitlines()[0].split("=", 1)[1].split(",")
    # A closed way that carries a key asked is an area, but not what is drawn as a line even when it closes.
    assert "healthcare" in areas and "addr:street" in areas and "building" in areas and "highway" not in areas
    assert "highway=platform" in areas
    assert columns(read_tags([{"key": "addr:street"}, {"key": "name"}])) == ["name", "addr_street"]


def test_a_feature_is_kept_when_it_carries_one_of_the_tags():
    tags = read_tags([{"key": "amenity", "value": "hospital"}, {"key": "building"}])
    assert matches(tags, {"amenity": "hospital", "building": None})
    assert matches(tags, {"amenity": "school", "building": "yes"})
    assert not matches(tags, {"amenity": "school", "building": None})
    assert not matches(tags, {"amenity": "", "building": ""})
    assert not matches(tags, {"name": "Entrée", "other_tags": '"entrance"=>"yes"'})  # a node that came with its way


def test_an_area_is_bounded():
    assert 100 < area_km2(LYON) < 130
    assert area_problem(LYON) == ""
    problem = area_problem([4.0, 45.0, 6.0, 47.0])
    assert f"{MAX_AREA_KM2:,.0f}" in problem and "smaller" in problem


@pytest.mark.parametrize("tail, word", [
    (b'</way><remark> runtime error: Query timed out in "query" at line 3 after 61 seconds. </remark></osm>', "time"),
    (b"<remark> runtime error: Query run out of memory using about 2048 MB of RAM. </remark>\n</osm>", "too large"),
    (b"<remark> runtime error: something else </remark></osm>", "before its answer was whole"),
])
def test_an_answer_cut_short_by_its_server_is_said_so(tail, word):
    assert word in remark_problem(tail)


def test_a_whole_answer_has_no_remark():
    assert remark_problem(b"</relation>\n\n</osm>\n") == "" and remark_problem(b"") == ""


def test_an_answer_without_its_end_is_not_whole():
    assert cut_problem(b"</relation>\n\n</osm>\n") == ""
    assert "cut before its end" in cut_problem(b'<way id="1"><nd ref="2"/>') and cut_problem(b"")


def test_what_a_status_means():
    assert status_problem(200) == ""
    for moved in (301, 302, 307, 308):
        assert "another address" in status_problem(moved) and "its address has changed" in status_problem(moved)
    assert "too many requests (429)" in status_problem(429)
    assert "busy" in status_problem(504) and "busy" in status_problem(502)
    assert "refused the query" in status_problem(400) and "(500)" in status_problem(500)


def test_what_can_be_done_about_a_status():
    mine = "https://overpass.example.org/api/interpreter"
    # A query refused is refused by every server; a busy one has others.
    assert status_refusal("overpass_fr", 400) == "overpass_fr: the server refused the query (400)"
    assert status_refusal("overpass_fr", 504).endswith("ask another OpenStreetMap server of the list when one is "
                                                       "enabled, or try again in a minute")
    # The address of a server of the list is not the user's to correct: the other one is asked. One they added is.
    moved = status_refusal("overpass_fr", 301)
    assert "another address (301)" in moved and "Sources tab" not in moved and "ask another" in moved
    moved = status_refusal(mine, 308)
    assert "another address (308)" in moved and moved.endswith("it is corrected in the Sources tab")
    assert "ask another" not in moved


def test_names_of_the_layers_made():
    tags = read_tags([{"key": "amenity", "value": "hospital"}, {"key": "building"}])
    assert default_name(tags) == "OSM amenity=hospital, building"
    assert default_name(read_tags([{"key": f"k{index}"} for index in range(5)])) == "OSM k0, k1, k2..."
    assert layer_title("Hôpitaux", "points", several=True) == "Hôpitaux (points)"
    assert layer_title("Hôpitaux", "points", several=False) == "Hôpitaux"
    assert summary({"points": 3, "lines": 0, "polygons": 29}) == {"points": 3, "polygons": 29}
    assert GEOMETRIES[0] == "as_mapped"


@pytest.mark.parametrize("tags", [
    {"power": "substation"}, {"power": "plant"}, {"power": "generator"}, {"man_made": "wastewater_plant"},
    {"man_made": "tower"}, {"railway": "platform"}, {"railway": "station"}, {"waterway": "dam"},
    {"waterway": "riverbank"}, {"waterway": "dock"}, {"highway": "services"}, {"highway": "rest_area"},
    {"barrier": "hedge"}, {"barrier": "wall"}, {"natural": "wood"}, {"building": "yes"}, {"landuse": "forest"},
    {"public_transport": "station"}, {"highway": "residential", "area": "yes"},
    {"healthcare": "hospital", "amenity": "hospital"},
])
def test_a_closed_way_that_osm_draws_as_an_area_is_one(tags):
    """The regression of 2026-11-18: these came out as rings, and ``polygons`` answered "no feature"."""
    assert closed_way_is_area(tags)


@pytest.mark.parametrize("tags", [
    {"highway": "residential"}, {"highway": "primary"}, {"railway": "rail"}, {"waterway": "river"},
    {"barrier": "fence"}, {"power": "line"}, {"power": "minor_line"}, {"man_made": "pipeline"},
    {"man_made": "embankment"}, {"natural": "cliff"}, {"natural": "coastline"}, {"aeroway": "taxiway"},
    {"route": "bus"}, {"name": "Place Bellecour"}, {}, {"building": "no"},
    # area=no wins over everything: a fenced yard drawn as a line, a building that is a wall.
    {"building": "yes", "area": "no"}, {"power": "substation", "area": "no"}, {"leisure": "pitch", "area": "no"},
])
def test_a_closed_way_that_osm_draws_as_a_line_is_one(tags):
    """A closed highway=residential is a loop of street, not a surface: asking for the key must not make an area."""
    assert not closed_way_is_area(tags)


def test_one_tag_of_the_table_is_enough_and_the_others_do_not_forbid_it():
    assert closed_way_is_area({"highway": "residential", "leisure": "park"})
    assert closed_way_is_area({"power": "line", "landuse": "industrial"})
    assert closed_way_is_area({"waterway": "river", "natural": "water"})
    assert not closed_way_is_area({"highway": "residential", "name": "Rue X", "surface": "asphalt"})


def test_the_tags_of_a_feature_are_its_columns_and_its_other_tags():
    asked = read_tags([{"key": "power", "value": "substation"}, {"key": "addr:street"}])
    values = {"name": "Poste", "power": "substation", "addr_street": "Rue X",
              "other_tags": '"area"=>"no","note"=>"a \\"quoted\\" word","operator"=>"RTE"'}
    found = way_tags(values, asked)
    assert found == {"area": "no", "note": 'a "quoted" word', "operator": "RTE", "power": "substation",
                     "addr:street": "Rue X"}
    assert not closed_way_is_area(found)  # area=no, read from other_tags
    assert way_tags({"power": None, "other_tags": None}, asked) == {}


def test_a_key_that_is_an_area_for_some_values_only_is_not_made_one_for_all_by_the_config():
    config = gdal_config(read_tags([{"key": "power", "value": "substation"}, {"key": "highway", "value": "residential"},
                                    {"key": "railway"}, {"key": "man_made"}, {"key": "area"}, {"key": "healthcare"}]))
    areas = config.splitlines()[0].split("=", 1)[1].split(",")
    for key in ("power", "highway", "railway", "man_made", "waterway", "barrier", "area"):
        assert key not in areas, key
    assert "healthcare" in areas and "amenity" in areas


def test_a_key_the_table_decides_by_value_is_not_an_area_for_all_its_values_in_gdal():
    """GDAL ranks a closed way of its keys as an area: natural=tree_row, cliff or coastline and aeroway=taxiway came out
    as polygons whatever the table says (measured with GDAL 3.4.1), and a request for lines lost them."""
    areas = gdal_config(read_tags([{"key": "natural"}])).splitlines()[0].split("=", 1)[1].split(",")
    assert "natural" not in areas and "aeroway" not in areas
    assert {"amenity", "building", "landuse", "leisure", "highway=platform", "public_transport=platform"} <= set(areas)
    assert not any("=" in key and key not in ("highway=platform", "public_transport=platform") for key in areas)
    # What the table says of them is decided from the tags of the feature.
    assert closed_way_is_area({"natural": "wood"}) and not closed_way_is_area({"natural": "tree_row"})
    assert closed_way_is_area({"aeroway": "runway"}) and not closed_way_is_area({"aeroway": "taxiway"})


class TestCountBeforeAsking:
    """2026-11-29: a metropolis of buildings was asked of Overpass whole and ended on its time limit. The server is asked
    to count first (``out count``), and nothing is downloaded above the limit of the agent."""

    BOX = [4.78, 45.70, 4.92, 45.80]

    def test_the_count_query_asks_for_what_the_features_query_asks(self):
        from core.agent.osm import COUNT_TIMEOUT_S, overpass_count_query, overpass_query, read_tags
        tags = read_tags([{"key": "amenity", "value": "hospital"}, {"key": "building"}])
        count, features = overpass_count_query(tags, self.BOX), overpass_query(tags, self.BOX)
        assert count.startswith(f"[out:json][timeout:{COUNT_TIMEOUT_S}];") and count.endswith("out count;\n")
        for line in ('nwr["amenity"="hospital"](45.7000000,4.7800000,45.8000000,4.9200000);',
                     'nwr["building"](45.7000000,4.7800000,45.8000000,4.9200000);'):
            assert line in count and line in features

    def test_the_total_is_read_from_the_answer(self):
        from core.agent.osm import parse_count
        answer = b'{"version":0.6,"elements":[{"type":"count","id":0,"tags":{"nodes":"3","ways":"9","relations":"0","total":"12"}}]}'
        assert parse_count(answer) == 12

    @pytest.mark.parametrize("answer", [b"", b"<html>busy</html>", b'{"elements":[]}', b'{"remark":"runtime error"}',
                                        b'{"elements":[{"type":"count","tags":{"total":"-1"}}]}', b"[1,2]"])
    def test_an_answer_with_no_total_is_none(self, answer):
        from core.agent.osm import parse_count
        assert parse_count(answer) is None

    def test_over_the_limit_nothing_is_asked_and_the_way_out_is_said(self):
        from core.agent.osm import count_problem
        said = count_problem(400_000, 10_000, 1_800.0)
        assert "400,000" in said and "10,000" in said and "1,800 km2" in said and "Nothing was asked" in said
        assert "smaller area" in said and "stays on its service" in said

    def test_up_to_the_limit_or_not_counted_it_goes(self):
        from core.agent.osm import count_problem
        assert count_problem(10_000, 10_000, 5.0) == "" and count_problem(0, 10_000, 5.0) == ""
        assert count_problem(None, 10_000, 5.0) == ""


# --- busy servers (2026-12-14) ---------------------------------------------------------------------------------------
# A model read "busy" and asked again at once, eight times in one request. The tool waits and asks again itself, goes
# to another server the user enabled, and what it says at the end tells the model to stop.

def test_a_busy_server_is_told_from_a_wrong_request():
    assert all(osm.is_busy(status) for status in (429, 502, 503, 504))
    assert not any(osm.is_busy(status) for status in (200, 301, 400, 403, 404, 500))


def test_how_long_a_server_asks_to_be_left_alone():
    assert osm.retry_after({"retry-after": "12"}) == 12.0 and osm.retry_after({"retry-after": " 3 "}) == 3.0
    # Not said, a date, or anything else: the wait of the tool is taken.
    for headers in ({}, {"retry-after": ""}, {"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}, {"retry-after": "-5"},
                    {"retry-after": "1.5"}, {"retry-after": "9" * 7}):
        assert osm.retry_after(headers) is None


def test_the_waits_grow_and_end_within_the_window():
    assert [osm.next_wait(done, 0.0) for done in (1, 2, 3)] == [5.0, 15.0, 30.0]
    assert osm.next_wait(4, 0.0) is None and osm.next_wait(0, 0.0) is None
    assert sum(osm.WAITS_S) <= osm.RETRY_WINDOW_S  # every wait fits when the servers answer at once
    # A server that asks to be left alone longer is not asked before; past the window nothing more is waited for.
    assert osm.next_wait(1, 0.0, soonest_s=20.0) == 20.0 and osm.next_wait(1, 0.0, soonest_s=2.0) == 5.0
    assert osm.next_wait(1, 0.0, soonest_s=osm.RETRY_WINDOW_S + 1) is None
    assert osm.next_wait(3, osm.RETRY_WINDOW_S - 29.0) is None and osm.next_wait(3, osm.RETRY_WINDOW_S - 30.0) == 30.0


def test_what_a_model_reads_when_no_server_answered_tells_it_to_stop():
    busy = [("overpass_fr", status_problem(429)), ("overpass_de", status_problem(502))]
    said = osm.busy_refusal([(name, words, 4) for name, words in busy], 50.0)
    assert "overpass_fr, asked 4 times: the server answers that it got too many requests (429)" in said
    assert "overpass_de, asked 4 times: the server is busy (502)" in said
    assert "Nothing was added after 50 s of waiting." in said
    assert "Do not call add_osm_features again in this request" in said and "tell the user" in said
    # Every server enabled was asked: nothing sends the model to another one, nor to try again.
    assert "another" not in said and "try again" not in said
    alone = osm.busy_refusal([("overpass_fr", status_problem(504), 4)], 50.0, alone=True)
    assert "busy (504)" in alone and "Do not call add_osm_features again" in alone
    # True for another application too (MCP, REST), which names its server itself: only the chat goes to another one.
    assert "when another one is enabled in the Sources tab, the chat asks it in its place" in alone
    # What each server was asked is its own: one that failed at once is not said to have been asked four times.
    silent = osm.busy_refusal([("overpass_fr", "did not answer: no route", 1), ("overpass_de", status_problem(503), 4)],
                              0.2)
    assert silent.startswith("overpass_fr, asked once: did not answer: no route; overpass_de, asked 4 times: the server "
                             "is busy (503). Nothing was added. Do not call")


def test_one_server_said_of_several_enabled_is_not_said_to_be_alone():
    """A second review of 2026-12-14: the first server took the whole time of the call, the others were never asked,
    and the refusal said that one server only was enabled."""
    said = osm.busy_refusal([("overpass_fr", "had not finished after 90 s", 1)], 0.0, smaller=True)
    assert "could be asked" not in said and "Sources tab" not in said
    assert said.endswith("A smaller area, or fewer tags, is lighter for these servers.")


def test_servers_too_slow_for_an_area_say_to_ask_a_smaller_one_and_never_that_they_are_busy():
    one = osm.slow_refusal([("overpass_fr", "could not even count what is there in 55 s", 1)])
    assert one == ("overpass_fr, asked once: could not even count what is there in 55 s. Nothing was added: the area is "
                   "too large for it in the time allowed. Ask a smaller area (a district, one commune), or fewer tags")
    two = osm.slow_refusal([("overpass_fr", "x", 1), ("overpass_de", "y", 1)])
    assert "too large for them" in two and "Do not call" not in two and "could not answer right now" not in two


def test_what_a_failure_is_said_as_never_tells_to_try_again():
    assert cut_problem(b"<way/>") == "the answer was cut before its end"
    assert osm.failure_words("overpass_fr", 500) == "the server answered with an error (500)"
    assert osm.failure_words("overpass_fr", 301).endswith("its address has changed")  # not the user's to correct
    assert osm.failure_words("https://mine.example.org/api", 308).endswith("; it is corrected in the Sources tab")
    assert osm.busy_words(429) == status_problem(429) == osm.busy_words(429, 30.0)
    assert osm.busy_words(429, 3600.0) == status_problem(429) + "; it asks to be left alone for 60 min"


@pytest.mark.parametrize("remark, busy", [
    (b"<remark> runtime error: open64: 0 Success /osm3s_osm_base Dispatcher_Client::request_read_and_idx::timeout. "
     b"The server is probably too busy to handle your request. </remark></osm>", True),
    (b'<remark> runtime error: Query timed out in "query" at line 3 after 61 seconds. </remark></osm>', False),
    (b"</osm>", False), (b"", False),
])
def test_a_remark_of_a_server_too_busy_is_not_a_query_too_heavy(remark, busy):
    assert osm.remark_busy(remark) is busy


def test_the_answer_says_which_server_gave_the_features():
    assert osm.busy_note("overpass_fr", "overpass_fr", {}, 0.0) == ""
    said = osm.busy_note("overpass_fr", "overpass_de", {"overpass_fr": status_problem(429)}, 0.0)
    assert said == ("overpass_fr: the server answers that it got too many requests (429); overpass_de answered in its "
                    "place. ")
    late = osm.busy_note("overpass_fr", "overpass_de", {"overpass_fr": "did not answer: x", "overpass_de": "busy"}, 5.0)
    assert late == "overpass_fr: did not answer: x; overpass_de answered in its place after 5 s of waiting. "
    assert osm.busy_note("overpass_fr", "overpass_fr", {"overpass_fr": status_problem(502)}, 5.0) == (
        "overpass_fr was busy at first: it answered after 5 s of waiting. ")
    # The server named answered at once: what another one said on the way is not worth a word.
    assert osm.busy_note("overpass_fr", "overpass_fr", {"overpass_de": "busy"}, 0.0) == ""


def test_a_call_ends_whatever_the_servers_do():
    assert osm.RETRY_WINDOW_S < osm.HANDOVER_WINDOW_S and osm.SPACING_S < min(osm.WAITS_S)
