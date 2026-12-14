# -*- coding: utf-8 -*-
"""The OpenStreetMap tool of the agent in a real (headless) QGIS: features asked by tags, brought in as layers.

    docker run --rm -v "$PWD":/src -e QT_QPA_PLATFORM=offscreen qgis/qgis:ltr \\
        python3 /src/tests/qgis_headless/check_agent_osm.py

Without the network: an Overpass server of this machine answers with a small OpenStreetMap document, and can be
busy, stop short, send something else or go slow. With FM_NET=1 the real servers are asked too (the hospitals of
Lyon, from the first one that answers). Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsRectangle, QgsVectorLayer, QgsWkbTypes,
)
from qgis.PyQt.QtCore import QTimer  # noqa: E402

RESULTS = []
LYON = "POLYGON((4.78 45.70, 4.92 45.70, 4.92 45.80, 4.78 45.80, 4.78 45.70))"
HOSPITALS = [{"key": "amenity", "value": "hospital"}]


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} {label}" + (f" -- {str(detail)[:500]}" if not condition else ""), flush=True)


def refused(function, *args, **kwargs):
    """The message of the ValueError ``function`` raises, "" when it raises none."""
    try:
        function(*args, **kwargs)
    except ValueError as exc:
        return str(exc) or "refused"
    return ""


def square(first, west, south, size=0.001):
    """Four nodes of a square, the ids of its ring (closed)."""
    corners = [(west, south), (west + size, south), (west + size, south + size), (west, south + size)]
    nodes = "".join(f'  <node id="{first + index}" lat="{lat:.7f}" lon="{lon:.7f}"/>\n'
                    for index, (lon, lat) in enumerate(corners))
    ring = "".join(f'<nd ref="{first + index}"/>' for index in (0, 1, 2, 3, 0))
    return nodes, ring


def osm_document(remark=""):
    """A small town as OpenStreetMap writes it, in the order of its files: nodes, ways, relations.

    Two buildings (one a way, one a relation), a hospital mapped as an area and another as a node, a main road, a
    roundabout (a closed way that stays a line), a cafe with an address, and the door of a building: a node with a
    tag of its own, which carries none of the tags asked.
    """
    nodes_a, _ring_a = square(1, 4.80, 45.75)
    nodes_b, ring_b = square(11, 4.81, 45.75)
    nodes_c, ring_c = square(21, 4.82, 45.75)
    nodes_d, ring_d = square(31, 4.83, 45.75)
    door = '  <node id="5" lat="45.7500000" lon="4.8005000"><tag k="entrance" v="yes"/></node>\n'
    clinic = ('  <node id="40" lat="45.7600000" lon="4.8000000"><tag k="amenity" v="hospital"/>'
              '<tag k="name" v="Clinique du Parc"/><tag k="emergency" v="no"/></node>\n')
    cafe = ('  <node id="41" lat="45.7610000" lon="4.8010000"><tag k="amenity" v="cafe"/><tag k="name" v="Café &amp; Thé"/>'
            '<tag k="addr:street" v="Rue de la République"/></node>\n')
    road = ''.join(f'  <node id="{50 + index}" lat="45.7700000" lon="{4.80 + index * 0.01:.7f}"/>\n' for index in range(3))
    ways = (
        # The door (node 5) is on the wall of the first building, between its first two corners.
        '  <way id="100"><nd ref="1"/><nd ref="5"/><nd ref="2"/><nd ref="3"/><nd ref="4"/><nd ref="1"/>'
        '<tag k="building" v="yes"/></way>\n'
        + f'  <way id="101">{ring_b}<tag k="amenity" v="hospital"/><tag k="name" v="Hôpital Édouard Herriot"/>'
          '<tag k="building" v="hospital"/></way>\n'
        + f'  <way id="102">{ring_c}</way>\n'
        + f'  <way id="103">{ring_d}<tag k="highway" v="primary"/><tag k="junction" v="roundabout"/></way>\n'
        + '  <way id="104"><nd ref="50"/><nd ref="51"/><nd ref="52"/><tag k="highway" v="primary"/>'
          '<tag k="name" v="Avenue Berthelot"/></way>\n')
    relation = ('  <relation id="200"><member type="way" ref="102" role="outer"/><tag k="type" v="multipolygon"/>'
                '<tag k="building" v="apartments"/></relation>\n')
    tail = f"<remark> {remark} </remark>\n" if remark else ""
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<osm version="0.6" generator="check_agent_osm">\n'
            '<note>The data included in this document is from www.openstreetmap.org.</note>\n'
            + nodes_a + door + nodes_b + nodes_c + nodes_d + clinic + cafe + road + ways + relation + tail
            + "</osm>\n").encode("utf-8")


def odd_document():
    """Shapes that are none, as OpenStreetMap holds some: a bow tie, a ring left open, an inner ring far from its
    outer one, a member that is missing, a way without its nodes, a way of one node, a relation of nothing. GDAL
    makes what it can of them and tells no error: an answer that holds one is whole."""
    nodes = "".join(f'  <node id="{index}" lat="{45.75 + (index % 10) * 1e-4:.7f}" lon="{4.8 + (index // 10) * 1e-4:.7f}"/>\n'
                    for index in range(1, 60))
    ways = ('  <way id="1"><nd ref="1"/><nd ref="12"/><nd ref="2"/><nd ref="11"/><nd ref="1"/></way>\n'
            '  <way id="2"><nd ref="21"/><nd ref="22"/><nd ref="32"/></way>\n'
            '  <way id="3"><nd ref="41"/><nd ref="42"/><nd ref="52"/><nd ref="51"/><nd ref="41"/></way>\n'
            '  <way id="4"><nd ref="5"/><nd ref="6"/><nd ref="16"/><nd ref="15"/><nd ref="5"/></way>\n'
            '  <way id="5"><nd ref="900"/><nd ref="901"/><nd ref="902"/><nd ref="900"/><tag k="building" v="yes"/></way>\n'
            '  <way id="6"><nd ref="7"/><tag k="building" v="yes"/></way>\n'
            '  <way id="7"><nd ref="8"/><nd ref="9"/><nd ref="8"/><tag k="building" v="yes"/></way>\n'
            '  <way id="8"><nd ref="1"/><nd ref="12"/><nd ref="2"/><nd ref="11"/><nd ref="1"/><tag k="building" v="yes"/></way>\n'
            '  <way id="9"><nd ref="43"/><nd ref="44"/><nd ref="54"/><nd ref="53"/><nd ref="43"/><tag k="building" v="yes"/></way>\n')
    multipolygon = '<tag k="type" v="multipolygon"/><tag k="building" v="yes"/></relation>\n'
    relations = ('  <relation id="1"><member type="way" ref="1" role="outer"/>' + multipolygon
                 + '  <relation id="2"><member type="way" ref="2" role="outer"/>' + multipolygon
                 + '  <relation id="3"><member type="way" ref="3" role="outer"/><member type="way" ref="4" role="inner"/>'
                 + multipolygon
                 + '  <relation id="4"><member type="way" ref="777" role="outer"/>' + multipolygon
                 + '  <relation id="5">' + multipolygon)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<osm version="0.6" generator="check_agent_osm">\n'
            + nodes + ways + relations + "</osm>\n").encode("utf-8")


def closed_ways_document():
    """Closed ways of which OpenStreetMap makes areas for some values of a key only: a substation, a platform, a
    wastewater plant, a hedge, a wood, a pier (areas), a loop of street, a closed river, a power line, a substation
    with area=no, a fence, a row of trees, a taxiway (lines)."""
    cases = [("power", "substation", ""), ("railway", "platform", ""), ("man_made", "wastewater_plant", ""),
             ("barrier", "hedge", ""), ("highway", "residential", ""), ("waterway", "river", ""),
             ("power", "line", ""), ("power", "substation", '<tag k="area" v="no"/>'), ("barrier", "fence", ""),
             ("highway", "residential", '<tag k="area" v="yes"/>'), ("natural", "tree_row", ""), ("natural", "wood", ""),
             ("aeroway", "taxiway", ""), ("man_made", "pier", "")]
    nodes, ways = "", ""
    for index, (key, value, more) in enumerate(cases):
        first = 1000 + index * 10
        made, ring = square(first, 4.80 + index * 0.002, 45.75)
        nodes += made
        ways += f'  <way id="{300 + index}">{ring}<tag k="{key}" v="{value}"/>{more}</way>\n'
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<osm version="0.6" generator="check_agent_osm">\n'
            + nodes + ways + "</osm>\n").encode("utf-8")


def serve_overpass(state):
    """An Overpass server on this machine. ``state``: ``status`` (what it answers), ``body`` (its document),
    ``delay`` (seconds before it answers); what was asked is kept in ``state["asked"]``. ``first`` (optional): the
    statuses of its next answers, one per request, before ``status`` is answered again; ``retry_after``: the
    ``Retry-After`` it sends with a status that is not 200."""

    class Overpass(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_GET(self):
            """Where a redirect leads: a whole answer, so that following it would not go unseen."""
            state["asked"].append({"path": self.path, "query": "", "type": "GET"})
            self.send_response(200)
            self.send_header("Content-Type", "application/osm3s+xml")
            self.send_header("Content-Length", str(len(state["body"])))
            self.end_headers()
            self.wfile.write(state["body"])

        def do_POST(self):
            if self.path == "/elsewhere":
                return self.do_GET()
            length = int(self.headers.get("Content-Length") or 0)
            form = parse_qs(self.rfile.read(length).decode("utf-8"))
            state["asked"].append({"path": self.path, "query": (form.get("data") or [""])[0],
                                   "type": self.headers.get("Content-Type", ""), "at": time.monotonic()})
            counting = "out count" in (form.get("data") or [""])[0]
            if state["delay"] and not (counting and state.get("quick_count")):
                time.sleep(state["delay"])
            status = state["first"].pop(0) if state.get("first") else state["status"]
            body = state["body"] if status == 200 else b"<html>busy</html>"
            if counting and status == 200:
                # What an Overpass server answers to ``out count`` (2026-11-29): the total of what the tags match.
                body = state.get("count_body") or json.dumps({"elements": [{"type": "count", "id": 0, "tags": {
                    "nodes": "0", "ways": "0", "relations": "0", "total": str(state.get("count", 4))}}]}).encode()
            self.send_response(status)
            if status in (301, 302, 307, 308):
                self.send_header("Location", "/elsewhere")
            if status != 200 and state.get("retry_after"):
                self.send_header("Retry-After", str(state["retry_after"]))
            self.send_header("Content-Type", "application/json" if counting and status == 200 else
                             "application/osm3s+xml" if status == 200 else "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the request was stopped

    server = ThreadingHTTPServer(("127.0.0.1", 0), Overpass)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def kinds_of(project, made):
    """``{geometry: (feature count, geometry type, fields)}`` of the layers a call made, read in the project."""
    found = {}
    for row in made["layers"]:
        layer = project.mapLayer(row["layer_id"])
        found[row["geometry"]] = (layer.featureCount(), QgsWkbTypes.displayString(layer.wkbType()),
                                  [field.name() for field in layer.fields() if field.name() != "fid"])
    return found


REAL = {}  # the waits of the tool as the plugin ships them, kept by ``quick``


def quick(osm_features, osm):
    """The waits of the tool made short, for every check that is not about them: a busy server is asked again four
    times in a fraction of a second, and two requests follow each other at once."""
    REAL.setdefault("waits", (osm.WAITS_S, osm.RETRY_WINDOW_S, osm_features.SPACING_S))
    osm_features.SPACING_S = 0.0
    osm.WAITS_S = (0.02, 0.02, 0.02)


def check_busy(project, work):
    """Busy servers (2026-12-14): the tool waits and asks again, goes to another server the user enabled, spaces its
    requests, and what it says at the end tells a model to stop. A model that read "busy" asked again eight times."""
    from filter_mate.adapters.agent import bounded_http, data_store
    from filter_mate.adapters.public_api import operations, osm_features
    from filter_mate.core.agent import osm
    from filter_mate.core.agent.sources import make_source, platform_domains, platform_name

    quick(osm_features, osm)
    waits, window, spacing = REAL["waits"]
    states = [{"status": 200, "body": osm_document(), "delay": 0.0, "asked": []} for _ in range(2)]
    servers = [serve_overpass(state) for state in states]
    sources = [make_source(f"http://127.0.0.1:{server.server_address[1]}/api/interpreter", "overpass", f"Banc {index}")
               for index, server in enumerate(servers)]
    first, second = (platform_name(source) for source in sources)
    domains = platform_domains(sources)
    one, two = states
    root = data_store.store_for(project).root

    def kept():
        from osgeo import gdal
        return {name for name in (gdal.ReadDirRecursive(root) or []) if name.endswith("openstreetmap.gpkg")}

    def ask(fallbacks=(), platform=first):
        return osm_features.add_osm_features(platform, tags=HOSPITALS, extent_wkt=LYON, crs="EPSG:4326",
                                             geometry="points", extra_domains=domains, fallbacks=list(fallbacks))

    def sent(state):
        return ["count" if "out count;" in row["query"] else "features" for row in state["asked"]]

    def clear():
        for state in states:
            del state["asked"][:]
            state.update(status=200, first=[], retry_after=0, delay=0.0, quick_count=False, count_body=b"",
                         body=osm_document())
        project.removeAllMapLayers()

    try:
        files = kept()
        one["first"] = [429, 502]
        made = ask()
        check("busy: a server busy twice is asked again by the tool, and gives the features the third time",
              made["feature_count"] == 2 and made["platform"] == first and sent(one) == ["count", "count", "count", "features"]
              and "was busy at first" in made["note"] and "of waiting" in made["note"], (made, sent(one)))
        clear()
        one["first"] = [200, 504]  # counted, then busy for the features
        made = ask()
        check("busy: once counted, the features alone are asked again",
              made["feature_count"] == 2 and sent(one) == ["count", "features", "features"], sent(one))
        clear()
        one["first"], one["retry_after"] = [429], 1
        started = time.monotonic()
        made = ask()
        waited = time.monotonic() - started
        check("busy: a server that says for how long it wants to be left alone is not asked before",
              made["feature_count"] == 2 and 0.9 <= waited < 3.0
              and one["asked"][1]["at"] - one["asked"][0]["at"] >= 0.9, round(waited, 2))
        clear()
        one["status"] = 429
        started = time.monotonic()
        made = ask(fallbacks=[second])
        waited = time.monotonic() - started
        check("fallback: a busy server is left for the next one the user enabled, at once",
              made["feature_count"] == 2 and made["platform"] == second and sent(one) == ["count"]
              and sent(two) == ["count", "features"] and f"{first}: " in made["note"]
              and "too many requests (429)" in made["note"] and f"{second} answered in its place" in made["note"]
              and "of waiting" not in made["note"] and waited < 2.0, (made, sent(one), sent(two), round(waited, 1)))
        clear()
        one["first"] = [200, 503]
        one["status"] = 503
        made = ask(fallbacks=[second])
        check("fallback: counted by the first server, the features are asked of the second without counting again",
              made["platform"] == second and sent(one) == ["count", "features"] and sent(two) == ["features"],
              (sent(one), sent(two)))
        clear()
        check("fallback: a server that answers is the only one asked", ask(fallbacks=[second])["platform"] == first
              and sent(two) == [] and "busy" not in ask(fallbacks=[second])["note"], sent(two))
        clear()
        one["status"] = 429
        made = ask(fallbacks=[first, "overpass_nowhere", "datagouv", second])
        check("fallback: the server named twice, a name that is none and a source of another kind take no place",
              made["platform"] == second and sent(one) == ["count"], (made["platform"], sent(one)))
        clear()
        # A server that fails otherwise than busy is left for the next one too, and not asked again.
        one["status"], two["status"] = 500, 503
        said = refused(ask, fallbacks=[second])
        check("fallback: a server that answers an error is asked once, the busy one to the end; both are said",
              sent(one) == ["count"] and sent(two) == ["count"] * 4
              and f"{first}, asked once: the server answered with an error (500)" in said
              and f"{second}, asked 4 times: the server is busy (503)" in said and "Do not call add_osm_features again" in said
              and "try again" not in said and "another" not in said, (said, sent(one), sent(two)))
        clear()
        one["status"], two["body"] = 429, b"<html>Welcome</html>" * 50
        said = refused(ask, fallbacks=[second])
        two["body"] = osm_document()
        check("fallback: one that answers something else ends nothing: the busy server named is asked again",
              # Counted by the second server, which then answers something else: the first is asked the features.
              sent(one) == ["count"] + ["features"] * 3 and sent(two) == ["count", "features"]
              and f"{second}, asked once: answered with something that is not OpenStreetMap data" in said
              and f"{first}, asked 4 times: " in said
              and "too many requests (429)" in said and "Do not call add_osm_features again" in said
              and "try again" not in said, (said, sent(one), sent(two)))
        clear()
        margin = osm_features.COUNT_MARGIN_S
        osm_features.COUNT_MARGIN_S = 1 - osm.COUNT_TIMEOUT_S  # one second to count
        one["delay"] = 2.5
        made = ask(fallbacks=[second])
        one["delay"], osm_features.COUNT_MARGIN_S = 0.0, margin
        check("fallback: a server too slow to count is left for the next one, the area is not said too large",
              made["platform"] == second and made["feature_count"] == 2 and "could not even count" in made["note"]
              and f"{second} answered in its place" in made["note"], made)
        clear()
        osm_features.COUNT_MARGIN_S = 1 - osm.COUNT_TIMEOUT_S
        one["delay"] = 2.5
        said = refused(ask)
        one["delay"], osm_features.COUNT_MARGIN_S = 0.0, margin
        check("a server alone too slow to count says so as before, once", "could not even count" in said
              and "the area is too large for it" in said and sent(one) == ["count"], (said, sent(one)))
        clear()
        osm.WAITS_S = (0.2, 0.2, 0.2)
        one["status"], one["retry_after"], two["status"] = 429, 2, 503
        said = refused(ask, fallbacks=[second])
        quick(osm_features, osm)
        check("busy: a server that asked to be left alone is not asked before, while the other one is",
              sent(one) == ["count"] and sent(two) == ["count"] * 4 and f"{first}, asked once: " in said
              and f"{second}, asked 4 times: " in said and "after 1 s of waiting" in said, (said, sent(one), sent(two)))
        clear()
        layers, files = len(project.mapLayers()), kept()
        one["status"], two["status"] = 429, 502
        said = refused(ask, fallbacks=[second])
        check("busy to the end: every server is asked four times, then the model is told to stop",
              sent(one) == ["count"] * 4 and sent(two) == ["count"] * 4 and f"{first}, asked 4 times: " in said
              and f"{second}, asked 4 times: " in said and "too many requests (429)" in said and "busy (502)" in said
              and "Nothing was added" in said
              and "Do not call add_osm_features again in this request" in said and "tell the user" in said
              and "another" not in said and "try again" not in said
              and len(project.mapLayers()) == layers and kept() == files, (said, sent(one), sent(two)))
        clear()
        one["status"] = 504
        said = refused(ask)
        check("busy to the end, one server enabled: the Sources tab is where another one is ticked",
              sent(one) == ["count"] * 4 and "busy (504)" in said and "Do not call add_osm_features again" in said
              and "one OpenStreetMap server could be asked" in said and "is enabled in the Sources tab" in said, said)
        clear()
        one["status"] = 400
        said = refused(ask, fallbacks=[second])
        check("a query refused (400) is refused by every server: asked once, of the first one only",
              "refused the query (400)" in said and sent(one) == ["count"] and sent(two) == [], (said, sent(two)))
        clear()
        osm.WAITS_S, osm.RETRY_WINDOW_S = (1.0, 1.0, 1.0), 1.8
        one["status"] = 429
        said = refused(ask)
        osm.RETRY_WINDOW_S = window
        check("busy: past the time a call may wait, nothing more is asked", "asked 2 times" in said
              and sent(one) == ["count"] * 2, (said, sent(one)))
        clear()
        osm.WAITS_S = waits  # the real waits: 5 s before the second round
        one["status"] = 429
        busy = []
        stop = QTimer()
        stop.setSingleShot(True)
        stop.timeout.connect(lambda: (busy.append(operations.busy_reason()), bounded_http.abort_active()))
        stop.start(600)
        started = time.monotonic()
        said = refused(ask)
        waited = time.monotonic() - started
        stop.stop()
        check("busy: Stop ends the wait at once, nothing added, FilterMate free again",
              said == "stopped" and waited < 2.5 and sent(one) == ["count"] and busy and "add_osm_features" in busy[0]
              and operations.busy_reason() == "" and not bounded_http._ACTIVE and len(project.mapLayers()) == layers,
              (said, round(waited, 1), busy))
        clear()
        quick(osm_features, osm)
        osm_features.SPACING_S = 0.6
        one["delay"] = 0.4  # the time of an answer is not counted in what is left between two requests
        ask()
        ask()
        gaps = [later["at"] - sooner["at"] for sooner, later in zip(one["asked"], one["asked"][1:])]
        osm_features.SPACING_S, one["delay"] = 0.0, 0.0
        check("spacing: a server is left alone between the end of a request and the next, within a call or between two",
              len(gaps) == 3 and min(gaps) >= 0.95, [round(gap, 2) for gap in gaps])
        clear()
        ask()
        osm_features.SPACING_S = 5.0  # the next request waits for its turn
        stop.start(400)
        started = time.monotonic()
        said = refused(ask)
        waited = time.monotonic() - started
        stop.stop()
        osm_features.SPACING_S = 0.0
        check("spacing: Stop ends the wait for its turn too", said == "stopped" and waited < 2.5
              and operations.busy_reason() == "", (said, round(waited, 1)))
        clear()
        # The source a layer records is the server that gave its features, which is not always the one named.
        from filter_mate.adapters.agent.source_metadata import sources_of
        listed = osm_features.SERVERS
        osm_features.SERVERS = listed + (osm.OverpassServer("banc_two", "Banc", osm_features._server(second, domains), ""),)
        one["status"] = 429
        try:
            made = ask(fallbacks=[second])
        finally:
            osm_features.SERVERS = listed
        source, = sources_of(project.mapLayer(made["layers"][0]["layer_id"]))
        check("fallback: the layer records the server that gave its features, not the busy one named",
              made["platform"] == second and source["platform"] == "banc_two", source)
        clear()
        # The same server under another writing of its name is one server: asked once a round, and said as alone.
        one["status"] = 429
        said = refused(ask, fallbacks=[first.upper(), first + "/"])
        check("fallback: a server named again under another writing is not asked twice a round",
              sent(one) == ["count"] * 4 and said.count(", asked 4 times: ") == 1
              and "is enabled in the Sources tab" in said, (said, sent(one)))
        clear()
        # Two other servers at most: a list of ten sources ticked does not make ten servers asked in a row.
        more = [{"status": 429, "body": osm_document(), "delay": 0.0, "asked": []} for _ in range(2)]
        others = [serve_overpass(state) for state in more]
        try:
            added = [make_source(f"http://127.0.0.1:{server.server_address[1]}/api/interpreter", "overpass", "Banc")
                     for server in others]
            third, fourth = (platform_name(source) for source in added)
            more[1]["status"] = 200  # the fourth would answer: it is never asked
            one["status"], two["status"] = 429, 502
            said = refused(osm_features.add_osm_features, first, tags=HOSPITALS, extent_wkt=LYON, crs="EPSG:4326",
                           geometry="points", extra_domains=platform_domains(sources + added),
                           fallbacks=[second, third, fourth])
            check("fallback: two other servers at most are asked, whatever the user enabled",
                  osm_features.MAX_FALLBACKS == 2 and sent(more[1]) == [] and sent(more[0]) == ["count"] * 4
                  and said.count(", asked 4 times: ") == 3 and fourth not in said, (said, sent(more[0]), sent(more[1])))
        finally:
            for server in others:
                server.shutdown()
                server.server_close()
        clear()
        # --- what a second review found (2026-12-14) ---------------------------------------------------------------
        timed_out = json.dumps({"elements": [], "remark": 'runtime error: Query timed out in "query" at line 3 after '
                                                          '41 seconds.'}).encode()
        one["count_body"] = two["count_body"] = timed_out
        said = refused(ask, fallbacks=[second])
        check("two servers that cannot count the area: the area is what is wrong, a smaller one is what to ask",
              sent(one) == ["count"] and sent(two) == ["count"] and "the area is too large for them" in said
              and "Ask a smaller area" in said and "Do not call" not in said and "could not answer right now" not in said
              and f"{first}, asked once: could not count" in said, (said, sent(one), sent(two)))
        clear()
        one["count_body"], two["status"] = timed_out, 503
        said = refused(ask, fallbacks=[second])
        check("one too slow for the area, the other busy to the end: told to stop, and that a smaller area is lighter",
              sent(one) == ["count"] and sent(two) == ["count"] * 4 and "Do not call add_osm_features again" in said
              and "A smaller area, or fewer tags, is lighter" in said and "too large" not in said, (said, sent(one)))
        clear()
        one["count_body"] = json.dumps({"elements": [], "remark": "runtime error: open64: 0 Success /osm3s_osm_base "
                                        "Dispatcher_Client::request_read_and_idx::timeout. The server is probably too "
                                        "busy to handle your request."}).encode()
        made = ask(fallbacks=[second])
        check("a count that says the server too busy is a busy server, not an area too large",
              made["platform"] == second and "too busy" in made["note"], made["note"])
        clear()
        one["count_body"], one["status"] = b"<html>no count here</html>", 200
        one["first"] = [200, 429, 429]
        made = ask()
        check("a count that says nothing is not asked again of that server at every round",
              made["feature_count"] == 2 and sent(one) == ["count", "features", "features", "features"], sent(one))
        clear()
        one["body"] = osm_document()[:-40]  # cut before its end
        made = ask(fallbacks=[second])
        check("an answer cut before its end is left for the next server, and nothing says to try again",
              made["platform"] == second and f"{first}: the answer was cut before its end; " in made["note"]
              and "try again" not in made["note"] and "another server" not in made["note"], made["note"])
        clear()
        one["body"] = two["body"] = osm_document()[:-40]
        said = refused(ask, fallbacks=[second])
        check("every answer cut: the model is told to stop, never to try again",
              said.count("the answer was cut before its end") == 2 and "Do not call add_osm_features again" in said
              and "try again" not in said and "ask another" not in said, said)
        clear()
        one["body"] = osm_document(remark='runtime error: Query timed out in "query" at line 3 after 61 seconds.')
        said = refused(ask, fallbacks=[second])
        check("a query the server ran out of time on is said at once: another server has the same limits",
              "ran out of time" in said and sent(two) == [], (said, sent(two)))
        clear()
        one["body"] = osm_document(remark="runtime error: open64: 0 Success /osm3s_osm_base "
                                          "Dispatcher_Client::request_read_and_idx::timeout. The server is probably "
                                          "too busy to handle your request.")
        made = ask(fallbacks=[second])
        check("an answer that ends on a server too busy is a busy server: the next one is asked",
              made["platform"] == second and "too busy" in made["note"], made["note"])
        clear()
        one["status"], two["body"] = 429, b"<?xml version='1.0'?>\n<osm version='0.6'>\n</osm>\n"
        said = refused(ask, fallbacks=[second])
        check("another server that holds nothing there: the refusal says which server answered",
              "no feature with these tags" in said and f"{second} answered in its place" in said
              and "too many requests (429)" in said, said)
        clear()
        one["status"], one["retry_after"] = 429, 3600
        started = time.monotonic()
        said = refused(ask)
        check("a server that asks for an hour is not waited for, and the refusal says for how long it asked",
              time.monotonic() - started < 2.0 and sent(one) == ["count"]
              and "it asks to be left alone for 60 min" in said and "Do not call add_osm_features again" in said, said)
        clear()
        heavy = osm_features.MAX_BYTES
        osm_features.MAX_BYTES = 300
        said = refused(ask, fallbacks=[second])
        osm_features.MAX_BYTES = heavy
        check("an answer too large for the tool is said at once, no other server is asked for it",
              "weighs more than" in said and sent(two) == [], (said, sent(two)))
        clear()
        capacity = data_store.AgentDataStore.check_capacity

        def full(self, extra=0):
            if extra:
                raise ValueError("the disk of the temporary folder of QGIS would have less than 1 GB free")
        data_store.AgentDataStore.check_capacity = full
        try:
            said = refused(ask, fallbacks=[second])
        finally:
            data_store.AgentDataStore.check_capacity = capacity
        check("a full disk is no fault of a server: said as it is, at once, and no other server downloads it again",
              said == "the disk of the temporary folder of QGIS would have less than 1 GB free" and sent(two) == []
              and len(project.mapLayers()) == 0, (said, sent(two)))
        clear()
        one["delay"], one["quick_count"] = 1.0, True  # counted at once, slow to give the features
        stop.start(300)
        said = refused(ask, fallbacks=[second])
        stop.stop()
        check("Stop while the features come: stopped, and the next server is not asked",
              said == "stopped" and sent(one) == ["count", "features"] and sent(two) == [], (said, sent(two)))
        clear()
        time.sleep(1.1)  # the request stopped ends on its server
        clear()
        handover = osm_features.HANDOVER_WINDOW_S
        osm_features.HANDOVER_WINDOW_S = 0.3
        one["delay"], one["status"] = 0.5, 500
        said = refused(ask, fallbacks=[second])
        osm_features.HANDOVER_WINDOW_S = handover
        check("a server that took the whole time of a call is not followed by another, and is not said to be alone",
              sent(one) == ["count"] and sent(two) == [] and f"{first}, asked once: " in said
              and "Do not call add_osm_features again" in said and "could be asked" not in said, (said, sent(two)))
        clear()
        # A project closed while a server is waited for: said as such, and nothing more is asked of a server.
        osm.WAITS_S = (0.6, 0.6, 0.6)
        one["status"] = 429
        close = QTimer()
        close.setSingleShot(True)
        close.timeout.connect(project.clear)
        close.start(150)
        said = refused(ask)
        close.stop()
        quick(osm_features, osm)
        check("a project closed while a busy server is waited for: said as such, nothing more asked",
              said == "the project was closed" and sent(one) == ["count"] and operations.busy_reason() == "",
              (said, sent(one)))
        clear()
        one["delay"] = 0.5  # closed while the server counts: the features asked next have nowhere to go
        close.start(150)
        said = refused(ask)
        close.stop()
        one["delay"] = 0.0
        check("a project closed during a request: said as such, never as a full disk",
              said == "the project was closed" and len(project.mapLayers()) == 0, (said, sent(one)))
        clear()
        one["delay"], one["quick_count"] = 0.6, True  # closed while the features come
        close.start(200)
        said = refused(ask, fallbacks=[second])
        close.stop()
        check("a project closed while the features come: said as such, and no other server is asked",
              said == "the project was closed" and sent(two) == [] and len(project.mapLayers()) == 0, (said, sent(two)))
        clear()
        root = data_store.store_for(project).root  # the store of the project opened since
        servers[0].shutdown()
        servers[0].server_close()
        made = ask(fallbacks=[second])
        check("fallback: a server that does not answer at all is left for the next one too",
              made["platform"] == second and f"{first}: did not answer" in made["note"]
              and f"{second} answered in its place" in made["note"], made)
        clear()
        two["status"] = 503
        said = refused(ask, fallbacks=[second])
        check("a silent server and a busy one: both are said, and the model is told to stop",
              f"{first}, asked once: did not answer" in said and f"{second}, asked 4 times: the server is busy (503)" in said
              and "Do not call add_osm_features again" in said and sent(two) == ["count"] * 4, said)
        servers[1].shutdown()
        servers[1].server_close()
        said = refused(ask, fallbacks=[second])
        check("no server reached: each one is said, asked once, and the model is told to stop",
              said.count("did not answer") == 2 and said.count(", asked once: ") == 2 and "of waiting" not in said
              and "Do not call add_osm_features again in this request" in said and "try again" not in said, said)
    finally:
        osm.WAITS_S, osm.RETRY_WINDOW_S, osm_features.SPACING_S = waits, window, spacing
        for server in servers:
            server.shutdown()
            server.server_close()
        project.removeAllMapLayers()
        for name in kept():
            shutil.rmtree(os.path.join(root, name), ignore_errors=True)


def check_features(project, work):
    from filter_mate.adapters.agent import bounded_http, data_store
    from filter_mate.adapters.agent.turn_effects import EffectsRecorder, apply_effects
    from filter_mate.adapters.public_api import operations, osm_features
    from filter_mate.core.agent import osm
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.sources import make_source, platform_domains, platform_name

    quick(osm_features, osm)
    state = {"status": 200, "body": osm_document(), "delay": 0.0, "asked": []}
    server = serve_overpass(state)
    mine = make_source(f"http://127.0.0.1:{server.server_address[1]}/api/interpreter", "overpass", "Banc")
    platform, domains = platform_name(mine), platform_domains([mine])
    root = data_store.store_for(project).root

    def kept():
        from osgeo import gdal
        return {name for name in (gdal.ReadDirRecursive(root) or []) if name.endswith("openstreetmap.gpkg")}

    def temporary():
        return {name for name in os.listdir(tempfile.gettempdir()) if name.startswith("filtermate-osm-")}

    def ask(**arguments):
        arguments.setdefault("extent_wkt", LYON)
        arguments.setdefault("crs", "EPSG:4326")
        return osm_features.add_osm_features(platform, extra_domains=domains, **arguments)

    data = QgsVectorLayer("Point?crs=EPSG:4326", "data", "memory")
    project.addMapLayer(data)
    try:
        before, drafts = kept(), temporary()
        recorder = EffectsRecorder()
        recorder.before_call(ToolCallPart("o1", "add_osm_features", {"tags": HOSPITALS}))
        made = ask(tags=HOSPITALS + [{"key": "building"}], name="Ville")
        recorder.after_call()
        found = kinds_of(project, made)
        check("features: a layer per kind of geometry, the features that carry one of the tags",
              {kind: count for kind, (count, _shape, _fields) in found.items()} == {"points": 1, "polygons": 3}
              and made["feature_count"] is None and made["counts"] == "1 points, 3 polygons"
              and [row["feature_count"] for row in made["layers"]] == [1, 3]
              and made["tags"] == ["amenity=hospital", "building"], (made, found))
        check("features: areas are areas, a point is a point", found["polygons"][1] == "MultiPolygon"
              and found["points"][1] == "Point", found)
        check("features: named after what was asked, with their kind when there are several",
              [row["name"] for row in made["layers"]] == ["Ville (points)", "Ville (polygons)"], made["layers"])
        order = [node.layerId() for node in project.layerTreeRoot().findLayers()]
        # The rule of the map (core/agent/map_coherence.py): each layer goes by its kind, the newest of a kind over the
        # older ones: the points over the points of the project, the areas under all of them.
        check("features: points over the points of the project, the areas under both",
              order == [made["layers"][0]["layer_id"], data.id(), made["layers"][1]["layer_id"]], order)
        check("features: each layer says where it was put and how it starts",
              all(row.get("arranged") for row in made["layers"]) and "styled" in made["layers"][0]["arranged"], made["layers"])
        polygons = project.mapLayer(made["layers"][1]["layer_id"])
        rows = {feature["osm_id"]: (feature["osm_type"], feature["name"], feature["building"], feature["amenity"])
                for feature in polygons.getFeatures()}
        check("features: each with its id, its type, its name and a column per key asked",
              rows == {"100": ("way", None, "yes", None), "101": ("way", "Hôpital Édouard Herriot", "hospital", "hospital"),
                       "200": ("relation", None, "apartments", None)}
              or {key: tuple(value or None for value in row) for key, row in rows.items()} == {
                  "100": ("way", None, "yes", None), "101": ("way", "Hôpital Édouard Herriot", "hospital", "hospital"),
                  "200": ("relation", None, "apartments", None)}, rows)
        points = project.mapLayer(made["layers"][0]["layer_id"])
        check("features: a node that came with its way and carries no tag asked is left out (the door)",
              [feature["name"] for feature in points.getFeatures()] == ["Clinique du Parc"]
              and "other_tags" in found["points"][2], [feature.attributes() for feature in points.getFeatures()])
        check("features: a column no feature fills is not kept", "building" not in found["points"][2]
              and found["points"][2][:3] == ["osm_id", "osm_type", "name"], found["points"][2])
        check("features: in longitude and latitude, with the credit of OpenStreetMap",
              made["crs_authid"] == "EPSG:4326" and points.crs().authid() == "EPSG:4326"
              and points.metadata().rights() == [osm.ATTRIBUTION] and made["attribution"] == osm.ATTRIBUTION
              and abs(next(points.getFeatures()).geometry().asPoint().x() - 4.80) < 1e-6, made)
        from filter_mate.adapters.agent.source_metadata import sources_of

        source, = sources_of(points)
        check("acquisition: OSM layers from one request retain the same source, date, licence and bounds",
              [source] == sources_of(polygons) and source['id'] == 'openstreetmap' and source['accessed']
              and source['metadata']['licence'] == 'Open Database License 1.0'
              and source['metadata']['requested_bbox'] == [4.78, 45.70, 4.92, 45.80]
              and '127.0.0.1' not in json.dumps(source), source)
        sent = state["asked"][-1]
        check("features: the server is asked the query written from the tags and the area",
              made['requested_bbox'] == [4.78, 45.70, 4.92, 45.80]
              and sent["query"] == osm.overpass_query(osm.read_tags(HOSPITALS + [{"key": "building"}]), made['requested_bbox'])
              and sent["type"].startswith("application/x-www-form-urlencoded") and sent["path"] == "/api/interpreter",
              sent)
        check("features: data stay in the store, the answer and config are discarded",
              len(kept() - before) == 1 and temporary() == drafts
              and polygons.source().split("|")[0].endswith("openstreetmap.gpkg") and polygons.isTemporary(),
              (kept() - before, temporary() - drafts))
        json.dumps(made)
        check("features: FilterMate is free again", operations.busy_reason() == "", operations.busy_reason())
        effects = recorder.finish()
        apply_effects(effects, undo=True)
        check("features: undoing the turn removes the layers", all(project.mapLayer(row["layer_id"]) is None
                                                                  for row in made["layers"]))
        apply_effects(effects, undo=False)
        back = sorted(layer.name() for layer in project.mapLayers().values() if layer.name().startswith("Ville"))
        check("features: redoing opens them again", back == ["Ville (points)", "Ville (polygons)"], back)
        points = project.mapLayer(made["layers"][0]["layer_id"])
        polygons = project.mapLayer(made["layers"][1]["layer_id"])
        check("acquisition: redo retains the distinct bindings for both OSM tables",
              sources_of(points) == sources_of(polygons) == [source])
        points.setDataSource(polygons.source(), points.name(), 'ogr')
        check("acquisition: switching tables in the same GeoPackage does not keep the previous binding",
              points.isValid() and not sources_of(points) and sources_of(polygons) == [source])
        project.removeMapLayers([layer.id() for layer in project.mapLayers().values() if layer.id() != data.id()])

        made = ask(tags=HOSPITALS, geometry="points")
        found = kinds_of(project, made)
        layer = project.mapLayer(made["layers"][0]["layer_id"])
        inside = {feature["name"]: feature.geometry().asPoint() for feature in layer.getFeatures()}
        check("points: one layer of points, a point inside each area", list(found) == ["points"]
              and found["points"][0] == 2 and set(inside) == {"Clinique du Parc", "Hôpital Édouard Herriot"}
              and 4.81 < inside["Hôpital Édouard Herriot"].x() < 4.811 and made["layers"][0]["name"] == "OSM amenity=hospital",
              (made, inside))
        check("points: each keeps the type it has in OpenStreetMap",
              {feature["name"]: feature["osm_type"] for feature in layer.getFeatures()}
              == {"Clinique du Parc": "node", "Hôpital Édouard Herriot": "way"})
        project.removeMapLayer(layer.id())

        made = ask(tags=[{"key": "highway", "value": "primary"}])
        found = kinds_of(project, made)
        check("lines: a road is a line, and so is a roundabout, which closes", list(found) == ["lines"]
              and found["lines"][:2] == (2, "MultiLineString") and "highway" in found["lines"][2], found)
        project.removeMapLayer(made["layers"][0]["layer_id"])
        middle = ask(tags=[{"key": "highway"}], geometry="points")
        layer = project.mapLayer(middle["layers"][0]["layer_id"])
        spots = sorted(round(feature.geometry().asPoint().x(), 3) for feature in layer.getFeatures())
        check("points: the middle of a line", spots[0] == 4.81 and len(spots) == 2, spots)
        project.removeMapLayer(layer.id())
        made = ask(tags=HOSPITALS + [{"key": "building"}], geometry="polygons")
        check("polygons: that kind alone", [row["geometry"] for row in made["layers"]] == ["polygons"]
              and made["feature_count"] == 3, made)
        project.removeMapLayer(made["layers"][0]["layer_id"])
        made = ask(tags=[{"key": "addr:street"}])
        layer = project.mapLayer(made["layers"][0]["layer_id"])
        check("features: a key with a colon is a column with an underscore, a name keeps its letters",
              [(feature["addr_street"], feature["name"]) for feature in layer.getFeatures()]
              == [("Rue de la République", "Café & Thé")], [feature.attributes() for feature in layer.getFeatures()])
        project.removeMapLayer(layer.id())

        # Shapes that are none are no error of the answer: what can be drawn of them is kept, the sound ones with it.
        state["body"] = odd_document()
        for kind in ("as_mapped", "points"):
            said, made = "", {"layers": [], "feature_count": 0}
            try:
                made = ask(tags=[{"key": "building"}], geometry=kind)
            except ValueError as exc:
                said = str(exc)
            names = [feature["osm_id"] for row in made["layers"]
                     for feature in project.mapLayer(row["layer_id"]).getFeatures()]
            check(f"features: shapes that are none do not make a whole answer refused ({kind})",
                  not said and "9" in names and made["feature_count"] == len(names), (said, names))
            project.removeMapLayers([row["layer_id"] for row in made["layers"]])
        # A closed way is an area by the rules of OpenStreetMap, key by key: GDAL reads a whole key or nothing.
        state["body"] = closed_ways_document()
        wanted = [{"key": key} for key in ("power", "railway", "man_made", "barrier", "highway", "waterway", "natural",
                                           "aeroway")]
        made = ask(tags=wanted)
        shapes, seen = {}, []
        for row in made["layers"]:
            for feature in project.mapLayer(row["layer_id"]).getFeatures():
                shapes[feature["osm_id"]] = row["geometry"]
                seen.append(feature["osm_id"])
        check("closed ways: an area for some values of its key is an area (substation, platform, wastewater plant, "
              "hedge, a street with area=yes, a wood, a pier)",
              all(shapes.get(str(way)) == "polygons" for way in (300, 301, 302, 303, 309, 311, 313)), shapes)
        check("closed ways: a loop of street, a closed river, a power line, a fence, area=no, a row of trees and a "
              "taxiway stay lines", all(shapes.get(str(way)) == "lines" for way in (304, 305, 306, 307, 308, 310, 312)),
              shapes)
        check("closed ways: none is given twice (a line and an area)", len(seen) == len(set(seen)) == 14, seen)
        project.removeMapLayers([row["layer_id"] for row in made["layers"]])
        made = ask(tags=wanted, geometry="lines")
        lines = sorted(feature["osm_id"] for row in made["layers"]
                       for feature in project.mapLayer(row["layer_id"]).getFeatures())
        check("closed ways: lines asked, a hedge or a pier that closes comes back as the line it is mapped, none is "
              "turned into an area", [row["geometry"] for row in made["layers"]] == ["lines"]
              and {"303", "313"} <= set(lines) and "309" not in lines and len(lines) == 13, (lines, made))
        project.removeMapLayers([row["layer_id"] for row in made["layers"]])
        made = ask(tags=[{"key": "power", "value": "substation"}], geometry="polygons")
        check("closed ways: polygons of power=substation are found, not 'no feature' (area=no is left out)",
              made["feature_count"] == 1 and made["layers"][0]["geometry"] == "polygons", made)
        project.removeMapLayers([row["layer_id"] for row in made["layers"]])
        made = ask(tags=[{"key": "highway", "value": "residential"}], geometry="polygons")
        only = [feature["osm_id"] for feature in project.mapLayer(made["layers"][0]["layer_id"]).getFeatures()]
        check("closed ways: a closed highway=residential is no area, except with area=yes",
              made["feature_count"] == 1 and only == ["309"], (made, only))
        project.removeMapLayers([row["layer_id"] for row in made["layers"]])
        project.removeMapLayers([layer.id() for layer in project.mapLayers().values() if layer.id() != data.id()])
        state["body"] = osm_document()

        count, files = len(project.mapLayers()), kept()
        for label, arguments, needle in (
                ("tags no feature carries", {"tags": [{"key": "amenity", "value": "prison"}]}, "no feature with these tags"),
                ("a kind none of them has", {"tags": HOSPITALS, "geometry": "lines"}, "no feature with these tags in this area as lines"),
                ("a tag that is no tag", {"tags": [{"key": 'amenity"](1,2,3,4);node'}]}, "a key is written"),
                ("a value that would close the query", {"tags": [{"key": "amenity", "value": 'x"];out;'}]}, "plain text"),
                ("no tag", {"tags": []}, "tags is a list"),
                ("an unknown kind", {"tags": HOSPITALS, "geometry": "areas"}, "geometry is one of"),
                ("an area too large", {"tags": HOSPITALS, "extent_wkt": "POLYGON((4 45, 6 45, 6 47, 4 47, 4 45))"}, "10,000 at most"),
                ("a point", {"tags": HOSPITALS, "extent_wkt": "POINT(4.84 45.76)"}, "a point or a line"),
                # 2026-12-14: read as one point and refused as "a point or a line", which said nothing of the commas.
                ("an area whose points have no comma and do not close",
                 {"tags": HOSPITALS, "extent_wkt": "POLYGON((4.78 45.70 4.92 45.70 4.92 45.80 4.78 45.80))"},
                 "no comma between its points (8 numbers in a row)"),
                ("a CRS written as a definition", {"tags": HOSPITALS, "crs": "+proj=longlat +nadgrids=https://x.org/g"}, "unknown CRS"),
                # A GeoPackage tells no column from another by its case: these took the place of a column of the layer.
                ("a key that is a column of every layer, in capitals", {"tags": [{"key": "OSM_ID"}]}, "column every layer has"),
                ("a key that is the identifier of a GeoPackage", {"tags": [{"key": "FID"}]}, "column every layer has"),
                ("two keys that differ by their case", {"tags": [{"key": "Building"}, {"key": "building"}]}, "share a column"),
                ("a key that is the name in capitals", {"tags": [{"key": "NAME"}]}, "share a column")):
            said = refused(ask, **arguments)
            check(f"refused: {label}, nothing added nor kept", needle in said and len(project.mapLayers()) == count
                  and kept() == files and temporary() == drafts, said)
        made = ask(tags=HOSPITALS, geometry="points",
                   extent_wkt="POLYGON((4.78 45.70 4.92 45.70 4.92 45.80 4.78 45.80 4.78 45.70))")
        check("area: a closed ring written without commas is read two by two, and the answer says so",
              made["feature_count"] == 2 and [round(value, 2) for value in made["requested_bbox"]] == [4.78, 45.7, 4.92, 45.8]
              and "read two by two" in made["note"], made)
        project.removeMapLayers([row["layer_id"] for row in made["layers"]])
        files = kept()
        asked = len(state["asked"])
        said = refused(ask, tags=[{"key": 'a"]'}])
        check("refused: a tag that is none is never sent", said and len(state["asked"]) == asked, said)
        said = refused(ask, tags=[{"key": "Other_Tags"}])
        check("refused: nor a key that would take a column of the layer", said and len(state["asked"]) == asked, said)
        for label, kind, needle in (("a platform of another kind", "datagouv", "not an OpenStreetMap"),
                                    ("a platform that is not of the list", "overpass_nowhere", "not an OpenStreetMap server of the list")):
            said = refused(osm_features.add_osm_features, kind, HOSPITALS, extent_wkt=LYON, crs="EPSG:4326")
            check(f"refused: {label}", needle in said, said)

        address = f"127.0.0.1:{server.server_address[1]}"
        for label, change, needle in (
                ("a busy server", {"status": 504}, "is busy (504)"),
                ("a server that got too many requests", {"status": 429}, "too many requests (429)"),
                ("a query it refuses", {"status": 400}, "refused the query (400)"),
                ("an answer that is not OpenStreetMap", {"body": b"<html>Welcome</html>" * 50}, "not OpenStreetMap data"),
                ("an answer cut by the server for its time",
                 {"body": osm_document('runtime error: Query timed out in "query" at line 3 after 61 seconds.')},
                 "ran out of time"),
                ("an answer cut before its end", {"body": osm_document()[:-60]}, "cut before its end"),
                # Broken after its hospitals: GDAL reads them, and what it read is only a part of what was asked.
                ("an answer that cannot be read to its end",
                 {"body": osm_document().replace(b'<relation id="200">', b'<relation id="200"><<')},
                 "could not be read to its end"),
                ("an answer cut by the server for its size",
                 {"body": osm_document("runtime error: Query run out of memory using about 2048 MB of RAM.")},
                 "too large for the server")):
            saved = dict(state)
            state.update(change)
            said = refused(ask, tags=HOSPITALS)
            state.update(status=saved["status"], body=saved["body"])
            check(f"server: {label} is said so, nothing added nor kept", needle in said
                  and len(project.mapLayers()) == count and kept() == files and temporary() == drafts, said)
        # Another plugin may have turned the exceptions of GDAL on, for the whole of QGIS: the same is said and done.
        from osgeo import gdal
        raising = gdal.GetUseExceptions()
        gdal.UseExceptions()
        try:
            state["body"] = osm_document().replace(b'<relation id="200">', b'<relation id="200"><<')
            said = refused(ask, tags=HOSPITALS)
            check("server: with the exceptions of GDAL on, an answer that cannot be read to its end is said the same",
                  "could not be read to its end" in said and len(project.mapLayers()) == count and kept() == files
                  and temporary() == drafts, said)
            state["body"] = osm_document()
            made = ask(tags=HOSPITALS + [{"key": "building"}], geometry="points")
            check("server: with the exceptions of GDAL on, a whole answer is read as before",
                  made["feature_count"] == 4 and temporary() == drafts, made)
            project.removeMapLayers([row["layer_id"] for row in made["layers"]])
            files = kept()
        finally:
            if not raising:
                gdal.DontUseExceptions()
        for status in (301, 307):
            asked = len(state["asked"])
            state["status"] = status
            said = refused(ask, tags=HOSPITALS)
            state["status"] = 200
            check(f"server: a redirect ({status}) is not followed, and said as an address to correct",
                  f"another address ({status})" in said and "Sources tab" in said and "ask another" not in said
                  and [row["path"] for row in state["asked"][asked:]] == ["/api/interpreter"]
                  and len(project.mapLayers()) == count and kept() == files and temporary() == drafts,
                  (said, state["asked"][asked:]))
        limit = osm_features.MAX_BYTES
        osm_features.MAX_BYTES = 500
        said = refused(ask, tags=HOSPITALS)
        osm_features.MAX_BYTES = limit
        check("server: an answer too large is refused", "weighs more than" in said and kept() == files
              and temporary() == drafts, said)
        state["delay"] = 3.0
        busy = []
        stop = QTimer()
        stop.setSingleShot(True)
        stop.timeout.connect(lambda: (busy.append(operations.busy_reason()), bounded_http.abort_active()))
        stop.start(400)
        started = time.monotonic()
        said = refused(ask, tags=HOSPITALS)
        waited = time.monotonic() - started
        stop.stop()
        state["delay"] = 0.0
        check("server: Stop ends the request, nothing added nor kept", said == "stopped" and waited < 2.5
              and len(project.mapLayers()) == count and kept() == files and temporary() == drafts,
              (said, round(waited, 1)))
        check("server: FilterMate is busy during the request, and free again after the Stop",
              busy and "add_osm_features" in busy[0] and operations.busy_reason() == "", (busy, operations.busy_reason()))
        # Stop once the answer is on disk and GDAL reads it: enough features for the reading to last.
        state["body"] = ('<?xml version="1.0" encoding="UTF-8"?>\n<osm version="0.6" generator="check_agent_osm">\n'
                         + "".join(f'  <node id="{index}" lat="{45.70 + index * 1e-6:.7f}" lon="4.8000000">'
                                   '<tag k="amenity" v="hospital"/></node>\n' for index in range(1, 60001))
                         + "</osm>\n").encode("utf-8")
        reading = []

        def stop_the_reading():
            if kept() != files and not reading:
                reading.append(operations.busy_reason())
                bounded_http.abort_active()

        watch = QTimer()
        watch.setInterval(2)
        watch.timeout.connect(stop_the_reading)
        watch.start()
        said = refused(ask, tags=HOSPITALS, geometry="points")
        watch.stop()
        state["body"] = osm_document()
        check("server: Stop while the answer is read ends the reading, nothing added nor kept",
              said == "stopped" and reading and "add_osm_features" in reading[0] and operations.busy_reason() == ""
              and len(project.mapLayers()) == count and kept() == files and temporary() == drafts, (said, reading))
        check("server: the Test of the Sources tab", osm_features.check_osm(platform, extra_domains=domains)["status"] == 200)
        state["status"] = 503
        said = refused(osm_features.check_osm, platform, extra_domains=domains)
        state["status"] = 200
        check("server: a server that is down fails its Test", "busy (503)" in said, said)
        server.shutdown()
        server.server_close()
        said = refused(ask, tags=HOSPITALS)
        check("server: one that does not answer is said so", "did not answer" in said and kept() == files, said)
        return address
    finally:
        project.removeAllMapLayers()
        for name in kept():
            shutil.rmtree(os.path.join(root, name), ignore_errors=True)


def check_count(project, work):
    """The server is asked how many features the tags match in the area before the features are (2026-11-29): a
    metropolis of buildings is never asked whole."""
    from filter_mate.adapters.public_api import osm_features
    from filter_mate.core.agent import osm
    from filter_mate.core.agent.sources import make_source, platform_domains, platform_name
    state = {"status": 200, "body": osm_document(), "delay": 0.0, "asked": [], "count": 4}
    server = serve_overpass(state)
    mine = make_source(f"http://127.0.0.1:{server.server_address[1]}/api/interpreter", "overpass", "Banc")
    platform, domains = platform_name(mine), platform_domains([mine])

    def ask():
        return osm_features.add_osm_features(platform, tags=HOSPITALS, extent_wkt=LYON, crs="EPSG:4326",
                                             extra_domains=domains)

    def brought(answer):  # one count per layer: points, lines and polygons are no longer added into one total
        return sum(row["feature_count"] for row in answer["layers"])

    made = ask()
    queries = [entry["query"] for entry in state["asked"]]
    check("count: the server is asked to count first, then for the features, in that order",
          len(queries) == 2 and "out count;" in queries[0] and "out body;" in queries[1] and brought(made) > 0,
          queries)
    check("count: the query that counts is the one that is sent, in JSON, with a short time limit",
          queries[0] == osm.overpass_count_query(osm.read_tags(HOSPITALS), [4.78, 45.70, 4.92, 45.80])
          and "[out:json]" in queries[0] and f"[timeout:{osm.COUNT_TIMEOUT_S}]" in queries[0], queries[0])
    layers = len(project.mapLayers())
    del state["asked"][:]
    state["count"] = 400_000  # a metropolis
    said = refused(ask)
    check("count: more features than the agent brings in at once -> nothing is asked of the server but the count",
          "400,000" in said and "50,000" in said and "smaller area" in said and "Nothing was asked" in said
          and len(state["asked"]) == 1 and "out count;" in state["asked"][0]["query"]
          and len(project.mapLayers()) == layers, (said, len(state["asked"])))
    state["count"] = osm.MAX_FEATURES
    del state["asked"][:]
    check("count: exactly the limit is brought in", brought(ask()) > 0 and len(state["asked"]) == 2)
    # a server that does not say: the features are asked as before, bounded by the size and the time of the request
    state["count"] = -1
    check("count: a server that does not say how many: the features are asked as before", brought(ask()) > 0)
    server.shutdown()


def check_tools(project, work):
    """The chat tool, on the real accessor: what a model sends, what it reads back, and what it never reads."""
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.sources import make_source, model_name, platform_aliases, platform_domains
    from filter_mate.core.agent.tool_catalog import chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor
    from filter_mate.filtermate_api.agent_tools import build_handlers
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor

    class PublicApi:
        @staticmethod
        def get_active_filters():
            return {}

    state = {"status": 200, "body": osm_document(), "delay": 0.0, "asked": []}
    server = serve_overpass(state)
    mine = make_source(f"http://127.0.0.1:{server.server_address[1]}/api/interpreter?key=SECRET", "overpass", "Banc")
    name = model_name(mine)
    root = os.path.join(QgsApplication.qgisSettingsDirPath(), "filtermate", "open_data")
    accessor = QGISFilterMateAccessor(PublicApi(), None)

    def tools(platforms):
        executor = ToolExecutor(chat_tools(), build_handlers(
            accessor, os.path.join(work, "exports"), platforms=platforms, platform_aliases=platform_aliases([mine]),
            extra_domains=platform_domains([mine])))

        def tool(tool_name, /, **arguments):
            result = executor.execute(ToolCallPart("c", tool_name, arguments))
            return result.is_error, result.content
        return tool

    try:
        tool = tools([name])
        error, content = tool("add_osm_features", tags=HOSPITALS, extent_wkt=LYON, crs="EPSG:4326", geometry="points",
                              platform=name, name="Hôpitaux")
        answer = {} if error else json.loads(content)
        check("tool add_osm_features: a server the user added, named by its id", not error
              and answer["platform"] == name and answer["feature_count"] == 2
              and answer["layers"][0]["name"] == "Hôpitaux" and answer["layers"][0]["geometry"] == "points", content)
        check("tool add_osm_features: its address and its key are never in the answer",
              "SECRET" not in content and "127.0.0.1" not in content, content)
        error, content = tool("layer_statistics", layer="Hôpitaux")
        check("tool: the layer made is read like any other", not error and json.loads(content)["feature_count"] == 2, content)
        error, content = tool("preview_filter", layer_name="Hôpitaux", expression="\"osm_type\" = 'node'")
        check("tool: and a filter on a column of it keeps what it should", not error
              and json.loads(content)["feature_count"] == 1, content)
        state["status"] = 504
        error, content = tool("add_osm_features", tags=HOSPITALS, extent_wkt=LYON, crs="EPSG:4326", platform=name)
        state["status"] = 200
        check("tool add_osm_features: a busy server is named as the model named it, never by its address",
              error and "busy (504)" in content and name in content and "SECRET" not in content
              and "127.0.0.1" not in content and "another" in content, content)
        error, content = tool("add_osm_features", tags=HOSPITALS, extent_wkt=LYON, crs="EPSG:4326")
        check("tool add_osm_features: the server of the schema is refused when it is not ticked",
              error and "not enabled" in content and name in content and "SECRET" not in content, content)
        error, content = tools([])("add_osm_features", tags=HOSPITALS, extent_wkt=LYON, crs="EPSG:4326", platform=name)
        check("tool add_osm_features: refused when no OpenStreetMap server is ticked", error and "not enabled" in content,
              content)
        sent_before = len(state["asked"])
        error, content = tool("add_osm_features", tags=[{"key": 'a"];node(1);out;'}], extent_wkt=LYON, crs="EPSG:4326",
                              platform=name)
        check("tool add_osm_features: a tag that is none is refused, nothing sent",
              error and len(state["asked"]) == sent_before, content)
    finally:
        server.shutdown()
        server.server_close()
        project.removeAllMapLayers()
        for folder in (os.listdir(root) if os.path.isdir(root) else []):
            if folder.startswith("osm-"):
                shutil.rmtree(os.path.join(root, folder), ignore_errors=True)


def check_tools_busy(project, work):
    """The chat tool with two OpenStreetMap servers the user added, each with a key in its address: the second one
    answers when the first is busy, and neither address is ever read by a model (2026-12-14)."""
    from filter_mate.adapters.public_api import osm_features
    from filter_mate.core.agent import osm
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.sources import make_source, model_name, platform_aliases, platform_domains
    from filter_mate.core.agent.tool_catalog import chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor
    from filter_mate.filtermate_api.agent_tools import build_handlers
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor

    class PublicApi:
        @staticmethod
        def get_active_filters():
            return {}

    quick(osm_features, osm)
    states = [{"status": 200, "body": osm_document(), "delay": 0.0, "asked": []} for _ in range(2)]
    servers = [serve_overpass(state) for state in states]
    sources = [make_source(f"http://127.0.0.1:{server.server_address[1]}/api/interpreter?key=SECRET{index}", "overpass",
                           f"Banc {index}") for index, server in enumerate(servers)]
    first, second = (model_name(source) for source in sources)
    root = os.path.join(QgsApplication.qgisSettingsDirPath(), "filtermate", "open_data")

    def tool(platforms, **arguments):
        executor = ToolExecutor(chat_tools(), build_handlers(
            QGISFilterMateAccessor(PublicApi(), None), os.path.join(work, "exports"), platforms=platforms,
            platform_aliases=platform_aliases(sources), extra_domains=platform_domains(sources)))
        result = executor.execute(ToolCallPart("c", "add_osm_features", dict(
            arguments, tags=HOSPITALS, extent_wkt=LYON, crs="EPSG:4326", geometry="points")))
        return result.is_error, result.content

    def hidden(content):
        return "SECRET" not in content and "127.0.0.1" not in content

    try:
        states[0]["status"] = 429
        error, content = tool([first, second], platform=first)
        answer = {} if error else json.loads(content)
        check("tool: the other server the user enabled answers when the one named is busy, and the answer names it",
              not error and answer["platform"] == second and answer["feature_count"] == 2
              and answer["note"].startswith(f"{first}: ") and "too many requests (429)" in answer["note"]
              and f"{second} answered in its place" in answer["note"]
              and hidden(content), content)
        del states[1]["asked"][:]
        error, content = tool([first], platform=first)
        check("tool: a server that is not ticked is never asked, busy server or not",
              error and "too many requests (429)" in content and "Do not call add_osm_features again" in content
              and "is enabled in the Sources tab" in content and hidden(content), content)
        check("tool: nothing was sent to the server that is not ticked", states[1]["asked"] == [], states[1]["asked"])
        states[1]["status"] = 502
        error, content = tool([first, second], platform=first)
        check("tool: both busy to the end: both are named as the model knows them, and it is told to stop",
              error and f"{first}, asked 4 times: " in content and f"{second}, asked 4 times: " in content
              and "busy (502)" in content
              and "Do not call add_osm_features again in this request" in content and hidden(content), content)
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        project.removeAllMapLayers()
        for folder in (os.listdir(root) if os.path.isdir(root) else []):
            if folder.startswith("osm-"):
                shutil.rmtree(os.path.join(root, folder), ignore_errors=True)


def check_extents(project):
    """The other tools that take an extent as WKT (zoom_to, map_image, bookmark, the search of objects in an image) read
    a ring written without commas as the work area does (2026-12-14): two by two when one reading is possible, and a
    refusal that says what to write otherwise, where QGIS read the first numbers as one point."""
    from filter_mate.adapters.public_api import drawn_objects, layer_tree, map_images, project_control

    ring = "POLYGON((4.78 45.70 4.92 45.70 4.92 45.80 4.78 45.80 4.78 45.70))"
    opened = "POLYGON((4.78 45.70 4.92 45.70 4.92 45.80 4.78 45.80))"
    degrees = QgsCoordinateReferenceSystem("EPSG:4326")

    def box(rect):
        return [round(value, 2) for value in (rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum())]

    class Image:
        def crs(self):
            return degrees

        def extent(self):
            return QgsRectangle(0, 40, 10, 50)

    rect, _crs = project_control._asked_extent(ring, "EPSG:4326", None)
    check("zoom_to: a closed ring written without commas is read two by two", box(rect) == [4.78, 45.7, 4.92, 45.8], box(rect))
    check("zoom_to: a ring without commas that does not close says what to write",
          "no comma between its points (8 numbers in a row)" in project_control.zoom_problem(opened, "EPSG:4326")
          and project_control.zoom_problem(LYON, "EPSG:4326") == "", project_control.zoom_problem(opened, "EPSG:4326"))
    check("map_image: the same ring gives the same extent", box(map_images._extent_in(degrees, ring, "")) == [4.78, 45.7, 4.92, 45.8]
          and "no comma between its points" in refused(map_images._extent_in, degrees, opened, ""),
          refused(map_images._extent_in, degrees, opened, ""))
    found = drawn_objects._search_area(Image(), ring, "EPSG:4326", QgsRectangle(0, 40, 10, 50))
    check("objects of an image: the same ring gives the same area", box(found) == [4.78, 45.7, 4.92, 45.8]
          and "no comma between its points" in refused(drawn_objects._search_area, Image(), opened, "", None), box(found))
    made = layer_tree.bookmark("add", "Banc sans virgules", extent_wkt=ring, crs="EPSG:4326")
    kept = layer_tree._by_name("Banc sans virgules")
    check("bookmark: the same ring gives the same extent", kept is not None and box(kept.extent()) == [4.78, 45.7, 4.92, 45.8],
          made)
    said = refused(layer_tree.bookmark, "add", "Banc ouvert", extent_wkt=opened, crs="EPSG:4326")
    check("bookmark: a ring without commas that does not close makes no bookmark",
          "no comma between its points" in said and layer_tree._by_name("Banc ouvert") is None, said)
    layer_tree.bookmark("remove", "Banc sans virgules")


def check_live(project):
    """The real servers: the hospitals of Lyon, from the first of the list that answers."""
    from filter_mate.adapters.public_api import osm_features
    from filter_mate.core.agent.osm import SERVERS

    root = os.path.join(QgsApplication.qgisSettingsDirPath(), "filtermate", "open_data")
    said = []
    for server in SERVERS:
        started = time.monotonic()
        try:
            made = osm_features.add_osm_features(server.id, HOSPITALS, extent_wkt=LYON, crs="EPSG:4326", geometry="points")
        except ValueError as exc:
            said.append(f"{server.id}: {exc}")
            print(f"INFO live: {server.id} did not give them: {str(exc)[:200]}", flush=True)
            continue
        layer = project.mapLayer(made["layers"][0]["layer_id"])
        names = [feature["name"] for feature in layer.getFeatures() if feature["name"]]
        check("live: the hospitals of Lyon from OpenStreetMap, as points", made["feature_count"] >= 15
              and layer.featureCount() == made["feature_count"] and len(names) >= 10, made)
        print(f"INFO live: {made['feature_count']} hospitals from {server.id} in {time.monotonic() - started:.1f} s, "
              f"such as {', '.join(names[:3])}", flush=True)
        break
    else:
        check("live: the hospitals of Lyon from OpenStreetMap, as points", False, said)
    for server in SERVERS:
        try:
            osm_features.check_osm(server.id)
            print(f"INFO live: {server.id} passes its Test", flush=True)
        except ValueError as exc:
            print(f"INFO live: {server.id} fails its Test: {str(exc)[:160]}", flush=True)
    project.removeAllMapLayers()
    for folder in (os.listdir(root) if os.path.isdir(root) else []):
        if folder.startswith("osm-"):
            shutil.rmtree(os.path.join(root, folder), ignore_errors=True)


def main():
    from osgeo import gdal
    print(f"QGIS {Qgis.QGIS_VERSION}, GDAL {gdal.__version__}", flush=True)
    work = tempfile.mkdtemp()
    project = QgsProject.instance()
    check_features(project, work)
    check_count(project, work)
    check_tools(project, work)
    check_tools_busy(project, work)
    check_busy(project, work)
    check_extents(project)
    if os.environ.get("FM_NET") == "1":
        check_live(project)


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    package_root = tempfile.mkdtemp()
    os.symlink(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.dont_write_bytecode = True
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        RESULTS.append(False)
    print(f"{RESULTS.count(True)}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if RESULTS.count(False) else 0)
