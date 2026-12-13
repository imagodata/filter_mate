# -*- coding: utf-8 -*-
"""Open data platforms: the allow list, the requests, what is kept of the answers."""
import pytest

from core.agent.open_data import (
    base_url, catalogue_year_findings, catalogue_year_search, display_source, extent_note, extent_relation,
    parse_extra_domains, parse_results, platforms_available, resolve_platform, search_url, source_problem,
    sweep_empty_data_dirs,
)

pytestmark = pytest.mark.unit


def test_catalogue_year_findings_keep_the_edition_found_in_the_fallback():
    findings = catalogue_year_findings({
        "platform": "datagouv", "requested_year": 2025, "primary": {"status": "unavailable"},
        "fallback": {"platform": "opendatasoft", "status": "declared_year", "returned_periods": ["2025"]},
    })
    assert len(findings) == 2
    assert "datagouv: The catalogue was unavailable" in findings[0]
    assert "opendatasoft: The returned results include a dataset whose declared period is in 2025" in findings[1]


@pytest.mark.parametrize("declared, requested, relation", [
    (None, [-2, 45, 1, 47], "unknown"),
    ([-2, 45, 1, 47], [0, 46, 2, 47], "partial"),
    ([-2, 45, 1, 47], [0, 49, 2, 50], "outside"),
    ([170, -10, -170, 10], [175, -5, -175, 5], "within"),
    ([170, -10, -170, 10], [165, -5, 175, 5], "partial"),
    ([170, -10, -170, 10], [-10, -5, 10, 5], "outside"),
])
def test_catalogue_extent_comparison_accepts_wrapped_longitudes(declared, requested, relation):
    assert extent_relation(declared, requested) == relation


def test_global_catalogue_bounds_leave_local_coverage_unverified_when_there_is_no_footprint():
    metadata = {"bbox": [-180, -90, 180, 90], "extent_relation": "within"}
    assert "Coverage of the requested area is unverified" in extent_note(metadata)
    assert "scene footprint covers" in extent_note(dict(metadata, footprint_relation="within"))


class TestAllowList:
    def test_built_in(self):
        assert resolve_platform("datagouv") == ("datagouv", "https://www.data.gouv.fr")
        assert resolve_platform("OpenDataSoft") == ("opendatasoft", "https://data.opendatasoft.com")

    def test_unknown_is_refused_with_the_way_out(self):
        with pytest.raises(ValueError, match="open_data_domains"):
            resolve_platform("evil.example")

    def test_user_platforms(self):
        extra = "data.toulouse-metropole.fr, data.example.org:ckan ,"
        assert parse_extra_domains(extra) == {"data.toulouse-metropole.fr": ("opendatasoft", "data.toulouse-metropole.fr"),
                                              "data.example.org": ("ckan", "data.example.org")}
        assert resolve_platform("data.example.org", extra) == ("ckan", "https://data.example.org")
        assert resolve_platform("https://data.toulouse-metropole.fr/", extra)[1] == "https://data.toulouse-metropole.fr"
        assert set(platforms_available(extra)) >= {"datagouv", "opendatasoft", "data.example.org"}

    def test_http_only_for_this_machine(self):
        assert base_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
        with pytest.raises(ValueError):
            base_url("http://data.example.org")
        with pytest.raises(ValueError):
            resolve_platform("data.example.org", "http://data.example.org:ckan")


class TestRequests:
    def test_urls(self):
        assert search_url("datagouv", "https://www.data.gouv.fr", "communes 31", 5) == \
            "https://www.data.gouv.fr/api/1/datasets/?q=communes%2031&page_size=5"
        assert search_url("ckan", "https://d.org", "a&b", 3) == "https://d.org/api/3/action/package_search?q=a%26b&rows=3"
        ods = search_url("opendatasoft", "https://d.org", 'x" or 1=1', 99)
        assert ods == "https://d.org/api/explore/v2.1/catalog/datasets?where=%22x%20or%201%3D1%22&limit=20"

    def test_unknown_kind(self):
        with pytest.raises(ValueError):
            search_url("nope", "https://d.org", "x", 1)


class TestAnswers:
    def test_datagouv(self):
        payload = {"data": [{"id": "1", "title": "Communes", "description": "x" * 400, "organization": {"name": "IGN"},
                             "license": "etalab-2.0", "last_modified": "2026-03-01T10:00:00",
                             "temporal_coverage": {"start": "2025-01-01", "end": "2025-12-31"},
                             "page": "https://www.data.gouv.fr/datasets/1", "resources": [
                                 {"title": "GeoJSON", "format": "geojson", "url": "https://static.data.gouv.fr/c.geojson"},
                                 {"title": "PDF", "format": "pdf", "url": "https://static.data.gouv.fr/n.pdf"},
                                 {"title": "insecure", "format": "gpkg", "url": "http://static.data.gouv.fr/c.gpkg"},
                                 "junk"]}, "junk"]}
        found = parse_results("datagouv", payload, "https://www.data.gouv.fr")
        assert len(found) == 1 and found[0]["publisher"] == "IGN" and len(found[0]["description"]) == 300
        assert found[0]["metadata"] == {"licence": "etalab-2.0", "updated": "2026-03-01T10:00:00",
                                          "start": "2025-01-01", "end": "2025-12-31"}
        assert found[0]["resources"] == [{"title": "GeoJSON", "format": "geojson", "url": "https://static.data.gouv.fr/c.geojson"}]

    def test_datagouv_exports_of_a_harvested_portal(self):
        """data.gouv.fr lists the GeoJSON export of an Opendatasoft portal as "json": the only one read at once."""
        exports = "https://zabal.example.org/api/explore/v2.1/catalog/datasets/communes-france/exports/"
        payload = {"data": [{"id": "1", "title": "Communes - France", "resources": [
            {"title": "communes-france.csv", "format": "csv", "url": exports + "csv?use_labels=true"},
            {"title": "communes-france.json", "format": "json", "url": exports + "json"},
            {"title": "communes-france.geojson", "format": "json", "url": exports + "geojson"},
            {"title": "communes-france.zip", "format": "zip", "url": exports + "shp"},
            {"title": "records", "format": "json", "url": "https://zabal.example.org/records.json"},
            {"title": "odd", "format": "json", "url": "https://[bad/exports/geojson"},
            {"title": "named by its file", "format": None, "url": "https://static.data.gouv.fr/a/limites.gpkg"},
            {"title": "a page", "format": "html", "url": "https://zabal.example.org/page/shp"},
            {"title": "a notice", "format": "pdf", "url": "https://zabal.example.org/notice.zip"}]}]}
        found = parse_results("datagouv", payload, "https://www.data.gouv.fr")[0]["resources"]
        assert [(r["format"], r["url"].rsplit("/", 1)[-1]) for r in found] == [
            ("csv", "csv?use_labels=true"), ("geojson", "geojson"), ("zip", "shp"), ("gpkg", "limites.gpkg")]

    def test_opendatasoft_exports(self):
        payload = {"results": [{"dataset_id": "communes-31", "features": ["analyze", "geo"],
                                "metas": {"default": {"title": "Communes", "publisher": "Toulouse"}}},
                               {"dataset_id": "budget", "features": ["analyze"], "metas": {"default": {"title": "Budget"}}},
                               {"no": "id"}]}
        found = parse_results("opendatasoft", payload, "https://data.example.org")
        assert len(found) == 2 and found[0]["has_geometry"] is True
        assert [r["format"] for r in found[1]["resources"]] == ["csv"] and found[1]["has_geometry"] is False
        assert found[0]["resources"][0]["url"] == "https://data.example.org/api/explore/v2.1/catalog/datasets/communes-31/exports/geojson"
        assert found[0]["page"] == "https://data.example.org/explore/dataset/communes-31/"

    def test_ckan(self):
        payload = {"result": {"results": [{"name": "parcs", "title": "Parcs", "notes": "n", "organization": {"title": "Ville"},
                                           "resources": [{"name": "zip", "format": "SHP", "url": "https://d.org/p.zip"}]}]}}
        found = parse_results("ckan", payload, "https://d.org")
        assert found[0]["page"] == "https://d.org/dataset/parcs" and found[0]["resources"][0]["format"] == "shp"

    @pytest.mark.parametrize("fields, expected, periods", [
        ({"temporal_coverage": [{"start": "2025-02", "end": "2025-10"}]}, "declared_year", ["2025"]),
        ({"temporal_coverage": [{"start": "2025", "end": "2025"}]}, "declared_year", ["2025"]),
        ({"temporal_start": "2025-01-01", "temporal_end": "2025-12-31"}, "declared_year", ["2025"]),
        ({"extras": [{"key": "temporal_start", "value": "2025-01-01"},
                     {"key": "temporal_end", "value": "2025-12-31"}]}, "declared_year", ["2025"]),
        ({"temporal_coverage": [{"start": "2023", "end": "2023"}, {"start": "2026", "end": "2026"}]},
         "no_match_in_results", ["2023", "2026"]),
        ({"temporal_coverage": [{"start": "2023", "end": "2023"}, {"start": "2025", "end": "2025"}]},
         "year_unverified", ["2023", "2025"]),
        ({"temporal_coverage": [{"start": "2025-02", "end": "2025-02"}, {"start": "2025-12", "end": "2025-12"}]},
         "declared_year", ["2025"]),
        ({"temporal_coverage": [{"start": "2023", "end": "2023"}, {"start": "2024"}]},
         "year_unverified", ["2023"]),
        ({"temporal_coverage": [{"start": "2025-10", "end": "2025-02"}]}, "year_unverified", []),
        ({"temporal_coverage": [{"start": "2023", "end": "2023"}] * 24 + [{"start": "2025", "end": "2025"}]},
         "year_unverified", ["2023"]),
        ({"metadata_modified": "2025-07-14"}, "year_unverified", []),
    ])
    def test_ckan_year_search_uses_closed_declared_periods(self, fields, expected, periods):
        body = {"result": {"results": [{"name": "parcs", "title": "Parcs", **fields}]}}
        rows = parse_results("ckan", body, "https://catalogue.example.org")
        result = catalogue_year_search(lambda platform, query: {"datasets": rows} if platform == "ckan" else None,
                                       query="parcs", platform="ckan", fallback={"platform": "datagouv", "year": 2025})
        assert result["primary"]["status"] == expected
        assert result["primary"].get("returned_periods", []) == periods
        assert result["fallback"]["status"] == ("not_needed" if expected == "declared_year" else "unavailable")

    @pytest.mark.parametrize("payload", [None, [], "x", {"data": "x"}, {"results": None}, {"result": []}])
    def test_odd_answers_give_nothing(self, payload):
        for kind in ("datagouv", "opendatasoft", "ckan"):
            assert parse_results(kind, payload, "https://d.org") == []


class TestSources:
    @pytest.mark.parametrize("source", [
        "/data/communes.gpkg", "C:\\data\\a.shp", "C:/data/a.geojson", "/data/a.gpkg|layername=communes", "relative/a.tif",
    ])
    def test_plain_local_files(self, source):
        assert source_problem(source, False) == ""

    @pytest.mark.parametrize("source", [
        # Each of these opened something over the network or read what it should not, in a real QGIS.
        "\\\\evil\\share\\x.gpkg", "//evil/share/x.gpkg", "\\\\?\\UNC\\evil\\x.gpkg",
        "PG:host=evil dbname=x", "MySQL:x", "MSSQL:server=evil", "host=evil dbname=x.gpkg",
        "type=xyz&u%72l=http%3A%2F%2F127.0.0.1%2Fa.gpkg", "<GDAL_WMS><ServerUrl>http://x</ServerUrl></GDAL_WMS>",
        "/vsicurl/http://x/a.gpkg", "/vsicurl?url=http%3A%2F%2Fx%2Fa.geojson", "/vsizip//vsis3/b/a.gpkg", "/vsiaz/a.gpkg",
        "CSV:/tmp/secret.txt", "<OGRVRTDataSource><OGRVRTLayer/></OGRVRTDataSource>", "/data/a.gpkg|subset=1=1",
        "file:///etc/passwd", "file:///a.gpkg", "ftp://x/a.gpkg", "http://x.org/a.geojson", "/tmp/secret.txt", "/data/noextension",
        "ftp://evil/a.geojson?https://", "/data/a\nb.gpkg", "url='https://evil/wfs' authcfg=abc1234 typename='a.gpkg'",
    ])
    @pytest.mark.parametrize("remote", [False, True])
    def test_anything_else_is_refused(self, source, remote):
        assert source_problem(source, remote)

    @pytest.mark.parametrize("url", ["https://static.data.gouv.fr/c.geojson", "https://d.org:443/a?x=1", "https://8.8.8.8/a.gpkg"])
    def test_public_https(self, url):
        assert source_problem(url, True) == ""
        assert "open data" in source_problem(url, False)

    @pytest.mark.parametrize("url", [
        "https://localhost/a", "https://127.0.0.1/a", "https://10.0.0.5/a", "https://192.168.1.1/a", "https://169.254.169.254/a",
        "https://[::1]/a", "https://intranet/a", "https://nas.local/a", "https://user:pw@x.org/a", "https://x.org:8443/a",
        "https://x.org/a b", "https://x.org|y",
    ])
    def test_private_or_odd_urls(self, url):
        assert source_problem(url, True)

    @pytest.mark.parametrize("url", ["https://localhost./a", "https://foo.local./a", "https://169.254.169.254./a", "https://127.1/a",
                                     "https://0x7f.0.0.1/a", "https://0177.0.0.1/a"])
    def test_disguised_private_hosts(self, url):
        assert source_problem(url, True)

    def test_too_long(self):
        assert source_problem("https://x.org/" + "a" * 3000, True)

    def test_what_the_user_reads_starts_with_the_host(self):
        shown = display_source("https://static.example.org/" + "p" * 200 + "?secret=1")
        assert shown.startswith("static.example.org\n")
        assert shown.endswith("p" * 200 + "?secret=1")  # what would leave with the request is shown, whole

    def test_what_is_not_shown_is_said(self):
        shown = display_source("https://static.example.org/a.gpkg?d=" + "x" * 2000 + "&leak=clients")
        assert "leak=clients" not in shown and "more characters are not shown" in shown

    @pytest.mark.parametrize("source", ["/\\evil.example\\share\\a.gpkg", "\\/evil.example/share/a.gpkg",
                                        "\\\\evil.example\\share\\a.gpkg", "//evil.example/share/a.gpkg"])
    def test_a_share_of_another_machine_is_refused_however_it_is_written(self, source):
        assert source_problem(source, False) and source_problem(source, True)


class TestOddAnswers:
    @pytest.mark.parametrize("payload", [{"metas": 1}, {"results": [{"dataset_id": "a", "metas": {"default": "x"}}]},
                                         {"data": 5}, {"data": [{"resources": 5}]}, {"results": 7}])
    def test_nothing_raises(self, payload):
        for kind in ("datagouv", "opendatasoft", "ckan"):
            assert isinstance(parse_results(kind, payload, "https://d.org"), list)

    def test_a_page_full_of_whitespace_is_dropped(self):
        found = parse_results("datagouv", {"data": [{"id": "1", "page": "https://x\n" + "y" * 10}]}, "https://d.org")
        assert found[0]["page"] == ""


class TestExtraDomains:
    def test_a_typo_is_not_part_of_the_address(self):
        assert parse_extra_domains("x.org:KIND, y.org:ckan") == {"y.org": ("ckan", "y.org")}


# --- the address a name resolves to (audit of 12/11/2026: the name only was judged) --------------------------------

def _resolver(*addresses):
    """socket.getaddrinfo answering ``addresses`` (and recording the names asked)."""
    asked = []

    def resolve(host, port):
        asked.append(host)
        return [(2 if ":" not in address else 10, 1, 6, "", (address, 0)) for address in addresses]
    resolve.asked = asked
    return resolve


@pytest.mark.parametrize("addresses", [
    ("127.0.0.1",), ("10.0.0.7",), ("192.168.1.20",), ("172.16.5.4",), ("169.254.169.254",),  # metadata of a cloud
    ("100.64.0.1",), ("0.0.0.0",), ("::1",), ("fe80::1%eth0",), ("fd00::5",), ("::ffff:127.0.0.1",),
    ("93.184.215.14", "10.0.0.7"),  # one address of the local network among public ones is enough
])
def test_a_public_name_resolving_to_a_local_address_is_refused(addresses):
    from core.agent.open_data import resolved_problem
    assert resolved_problem("https://data.example.org/a.gpkg", resolve=_resolver(*addresses)) \
        == "only a public address can be read"


def test_a_name_resolving_to_public_addresses_is_read():
    from core.agent.open_data import resolved_problem
    resolve = _resolver("93.184.215.14", "2606:2800:21f:cb07:6820:80da:af6b:8b2c")
    assert resolved_problem("https://data.example.org/a.gpkg", resolve=resolve) == ""
    assert resolve.asked == ["data.example.org"]


def test_an_address_is_not_resolved_and_an_unknown_name_is_left_to_the_request():
    from core.agent.open_data import resolved_problem
    resolve = _resolver("127.0.0.1")
    assert resolved_problem("https://93.184.215.14/a.gpkg", resolve=resolve) == "" and resolve.asked == []

    def unknown(host, port):
        raise OSError("Name or service not known")
    assert resolved_problem("https://nowhere.example.org/a.gpkg", resolve=unknown) == ""


def test_a_resolver_that_does_not_answer_never_holds_qgis():
    import time
    from core.agent.open_data import resolved_problem

    def slow(host, port):
        time.sleep(2)
        return [(2, 1, 6, "", ("93.184.215.14", 0))]
    started = time.monotonic()
    assert resolved_problem("https://data.example.org/a.gpkg", resolve=slow, timeout=0.1) \
        == "the address of this server could not be checked in time"
    assert time.monotonic() - started < 1


def test_a_name_is_resolved_once_per_tool_call():
    """Each resolution may hold QGIS up to 3 s: a link, its redirects and its download share one (audit of 13/11)."""
    from core.agent.open_data import resolved_problem
    resolve, checked = _resolver("93.184.215.14"), {}
    for url in ("https://data.example.org/a.gpkg", "https://data.example.org/b.gpkg", "https://cdn.example.org/a.gpkg",
                "https://data.example.org/a.gpkg"):
        assert resolved_problem(url, resolve=resolve, checked=checked) == ""
    assert resolve.asked == ["data.example.org", "cdn.example.org"]
    refused = _resolver("10.0.0.7")
    assert resolved_problem("https://inside.example.org/a", resolve=refused, checked=checked) \
        == resolved_problem("https://inside.example.org/b", resolve=refused, checked=checked) \
        == "only a public address can be read"
    assert refused.asked == ["inside.example.org"]
    alone = _resolver("93.184.215.14")  # without the memory of a call, nothing is kept
    resolved_problem("https://data.example.org/a.gpkg", resolve=alone)
    resolved_problem("https://data.example.org/a.gpkg", resolve=alone)
    assert alone.asked == ["data.example.org"] * 2


@pytest.mark.parametrize("address", [
    "64:ff9b::a00:1", "64:ff9b::a9fe:a9fe", "64:ff9b::7f00:1",  # NAT64: the gateway reaches 10.0.0.1, the metadata, itself
    "64:ff9b:1::a00:1", "64:ff9b:1:a00:1::",  # a NAT64 of the local network
    "2002:a00:1::1", "2002:a9fe:a9fe::",  # 6to4
    "2001:0:4136:e378:8000:63bf:f5ff:fffe",  # Teredo
    "::ffff:10.0.0.1", "::ffff:169.254.169.254",  # mapped
])
def test_a_local_ipv4_carried_in_an_ipv6_address_is_refused(address):
    from core.agent.open_data import resolved_problem
    assert resolved_problem("https://data.example.org/a.gpkg", resolve=_resolver(address)) \
        == "only a public address can be read"


def test_a_public_ipv4_carried_by_nat64_is_read():
    """An IPv6 only network (DNS64) gives every IPv4 server an address in 64:ff9b::/96."""
    from core.agent.open_data import resolved_problem
    assert resolved_problem("https://data.example.org/a.gpkg", resolve=_resolver("64:ff9b::5db8:d70e")) == ""
    assert source_problem("https://[64:ff9b::93.184.215.14]/a.gpkg", True) == ""


@pytest.mark.parametrize("url", ["https://[64:ff9b::10.0.0.1]/a.gpkg", "https://[64:ff9b::169.254.169.254]/a.gpkg",
                                 "https://[::ffff:10.0.0.1]/a.gpkg"])
def test_a_local_ipv4_carried_in_an_ipv6_url_is_refused(url):
    assert source_problem(url, True) == "only a public address can be read"


@pytest.mark.parametrize("url", [
    # Python resolves the IDNA 2003 form (fass, xn--4xa), Qt 6 the IDNA 2008 one (xn--fa-hia, xn--3xa), curl its own.
    "https://faß.example.org/a.gpkg", "https://ς.example.org/a.gpkg", "https://a‍b.example.org/a.gpkg",
    "https://ｅｘａｍｐｌｅ.org/a.gpkg", "https://données.example.org/a.gpkg",
    # Qt decodes a host written in percent-encoding (fass.example.org); Python resolves it as written, and fails.
    "https://fa%73s.example.org/a.gpkg", "https://fa%C3%9F.example.org/a.gpkg",
])
def test_a_host_name_that_is_not_plain_ascii_is_refused(url):
    problem = source_problem(url, True)
    assert "plain ASCII" in problem and "xn--" in problem


def test_a_name_in_its_ascii_form_is_read():
    """Qt 5, Qt 6, curl and Python all ask for an ASCII name as it is written."""
    assert source_problem("https://xn--fa-hia.example.org/a.gpkg", True) == ""
    assert source_problem("https://open-data_2.example.org/a.gpkg", True) == ""


def test_a_redirect_to_a_name_that_is_not_plain_ascii_is_not_followed():
    from core.agent.open_data import follow_redirects
    with pytest.raises(ValueError, match="plain ASCII"):
        follow_redirects("https://data.example.org/a.gpkg", lambda url: (302, "https://faß.example.org/a.gpkg"))


# --- point clouds and the formats added on 2026-11-14 ---------------------------------------------------------------

@pytest.mark.parametrize("path", ["/data/cloud.las", "/data/cloud.laz", "/data/cloud.copc.laz", "C:/data/Tile.LAZ",
                                  "/data/track.gpx", "/data/table.xlsx", "/data/roads.parquet"])
def test_a_local_point_cloud_and_the_other_local_formats_are_accepted(path):
    from core.agent.open_data import source_problem
    assert source_problem(path, allow_remote=False) == ""


def test_a_point_cloud_is_told_by_its_extension():
    from core.agent.open_data import is_point_cloud
    assert is_point_cloud("/data/cloud.copc.laz") and is_point_cloud("C:/data/Tile.LAS")
    assert is_point_cloud("https://example.org/tiles/a.laz?download=1")
    assert not is_point_cloud("/data/las.gpkg") and not is_point_cloud("https://example.org/laz/a.geojson")
    assert not is_point_cloud("/data/a.gpkg|layername=cloud.laz")


# --- places: what a geocoder answers --------------------------------------------------------------------------------

def test_a_geocoder_is_asked_with_q_and_limit():
    from core.agent.open_data import geocode_url
    assert geocode_url("https://data.geopf.fr/geocodage/search", "12 rue de la Paix, Paris", 3) == (
        "https://data.geopf.fr/geocodage/search?q=12%20rue%20de%20la%20Paix%2C%20Paris&limit=3")
    assert geocode_url("https://g.example.org/api?lang=fr", "a&b=c", 99).endswith("?lang=fr&q=a%26b%3Dc&limit=10")


def test_places_of_the_geoplateforme_and_of_photon():
    from core.agent.open_data import parse_places
    ign = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [1.433805, 43.604082]},
           "properties": {"label": "Toulouse", "type": "municipality", "name": "Toulouse", "context": "31, Haute-Garonne, Occitanie"}}]}
    place, = parse_places(ign)
    assert place["name"] == "Toulouse" and place["label"] == "Toulouse (31, Haute-Garonne, Occitanie)"
    assert place["kind"] == "municipality" and (place["longitude"], place["latitude"]) == (1.433805, 43.604082)
    assert place["extent_wkt"].startswith("POLYGON((1.383805 43.554082, 1.483805 43.554082,")  # a town: 0.05 degree around
    photon = {"features": [{"properties": {"osm_value": "city", "type": "city", "name": "Toulouse", "state": "Occitanie",
                                           "country": "France", "extent": [1.3503311, 43.6687119, 1.5153356, 43.5326969]},
                            "geometry": {"type": "Point", "coordinates": [1.4442433, 43.6044638]}}]}
    place, = parse_places(photon)
    assert place["label"] == "Toulouse, Occitanie, France" and place["kind"] == "city"
    assert place["extent_wkt"] == ("POLYGON((1.350331 43.532697, 1.515336 43.532697, 1.515336 43.668712, "
                                   "1.350331 43.668712, 1.350331 43.532697))")  # the extent of the place itself


def test_what_is_no_place_is_left_out():
    from core.agent.open_data import MAX_PLACES, parse_places
    point = {"geometry": {"type": "Point", "coordinates": [2.0, 48.0]}, "properties": {"name": "x"}}
    assert parse_places(None) == [] and parse_places({"features": "no"}) == [] and parse_places([point]) == []
    odd = [None, {"geometry": {"type": "Polygon", "coordinates": []}}, {"geometry": {"type": "Point", "coordinates": ["a", 1]}},
           {"geometry": {"type": "Point", "coordinates": [600000.0, 6200000.0]}}, {"geometry": None, "properties": None},
           dict(point, properties={"name": "y", "extent": ["w", 1, 2, 3]})]
    assert [place["name"] for place in parse_places({"features": odd})] == ["y"]
    assert len(parse_places({"features": [point] * 50})) == MAX_PLACES


def test_a_hostile_geocoder_answers_no_place_that_breaks_the_map():
    """Review of 2026-11-14: a number of 400 digits raised, NaN went into the extent, a point with no name was kept."""
    import json as _json
    from core.agent.open_data import geocode_url, parse_places

    def place(coordinates, **properties):
        return {"geometry": {"type": "Point", "coordinates": coordinates}, "properties": properties}
    huge = _json.loads('{"features": [{"geometry": {"type": "Point", "coordinates": [1' + "0" * 400 + ', 1]}, "properties": {"name": "x"}}]}')
    assert parse_places(huge) == []
    answer = {"features": [place([1.0, 43.0]), place([1.0, 43.0], name={"a": 1}, label=["x"]),
                           place([float("nan"), 43.0], name="nan"),
                           place([1.0, 43.0], name="far", extent=[100.0, 80.0, 170.0, -80.0]),
                           place([1.0, 43.0], name="inf", extent=[float("-inf"), 44.0, float("inf"), 42.0]),
                           place([1.0, 43.0], name="nanbox", extent=[float("nan"), 44.0, 2.0, 42.0]),
                           place([1.0, 43.0], name="good\nname  here", extent=[0.5, 44.0, 2.0, 42.0])]}
    places = parse_places(answer)
    assert [item["name"] for item in places] == ["far", "inf", "nanbox", "good name here"]
    around = "POLYGON((0.990000 42.990000, 1.010000 42.990000, 1.010000 43.010000, 0.990000 43.010000, 0.990000 42.990000))"
    assert [item["extent_wkt"] for item in places[:3]] == [around] * 3  # an extent that is not around the point is not kept
    assert places[3]["extent_wkt"].startswith("POLYGON((0.500000 42.000000, 2.000000 42.000000,")
    assert geocode_url("https://h.example.org/search?key=1#frag", "a", 1) == "https://h.example.org/search?key=1&q=a&limit=1"


def test_sweep_removes_only_empty_data_dirs(tmp_path):
    """Audit of 2026-11-24: the folders were never cleaned (failures already go; what succeeded may be read by
    a saved project, so an age would break it)."""
    import os
    (tmp_path / "elevation-empty").mkdir()
    full = tmp_path / "population-full"
    full.mkdir()
    (full / "grid.tif").write_bytes(b"0")
    (tmp_path / "something-else").mkdir()
    assert sweep_empty_data_dirs(str(tmp_path)) == 1
    assert sorted(path.name for path in tmp_path.iterdir()) == ["population-full", "something-else"]
    assert sweep_empty_data_dirs(str(tmp_path / "missing")) == 0


class TestGzippedText:
    """The cadastre of Etalab is a text file compressed whole: cadastre-31555-parcelles.json.gz (2026-11-29)."""

    URL = "https://cadastre.data.gouv.fr/data/etalab-cadastre/latest/geojson/communes/31/31555/cadastre-31555-parcelles.json.gz"

    @pytest.mark.parametrize("headers", [{"content-type": "application/gzip", "content-length": "7800000"},
                                         {"content-type": "application/octet-stream"}])
    def test_it_keeps_both_extensions(self, headers):
        from core.agent.open_data import remote_file
        found = remote_file(self.URL, 200, headers)
        assert found.name == "cadastre-31555-parcelles.json.gz" and not found.by_parts

    def test_a_server_that_gives_parts_does_not_make_it_read_in_place(self):
        from core.agent.open_data import remote_file, reads_in_place
        found = remote_file(self.URL, 206, {"content-range": "bytes 0-0/7796918"})
        assert found.by_parts and found.name.endswith(".json.gz")
        assert not reads_in_place(self.URL, "vector", found)

    def test_a_gzip_of_a_binary_is_not_taken_for_text(self):
        from core.agent.open_data import remote_file
        found = remote_file("https://example.org/data.tar.gz", 200, {"content-type": "application/gzip"})
        assert ".gz" not in found.name
