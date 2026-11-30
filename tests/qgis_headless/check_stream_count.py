# -*- coding: utf-8 -*-
"""Count before copying, one layer per service, a copy that does not finish is not kept, in a real (headless) QGIS, with no
network.

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr \\
        python3 /src/tests/qgis_headless/check_stream_count.py

2026-11-29. A user asked for the buildings of a metropolis: ``local_copy`` read the service for 605 s ("not complete"), then
the model added the same layer eight times to copy it by pieces (nine layers of buildings). The servers are those of
check_stream_extent_clip.py (a WFS 2.0 of 5000 points, a row of 100 by 50, 10 m apart, that counts what it is asked);
every count of a check is compared to a truth computed from the position of the points, apart from QGIS.

* the server is asked how many features it holds in the area (resultType=hits) before a copy: over the limit of the
  chat nothing is copied, the layer stays on its service and the refusal says what to do; under it the copy is made;
* add_service_layer of a service and a name the project already holds answers that layer (existing), adds nothing;
* Stop gives the hand back within seconds, a service that hangs is waited for the bound of the chat only, and a copy
  that did not finish is not kept (the layer reads its service again);
* the refusal of an area with action again says what to call instead.

Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import os
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import check_stream_extent_clip as fixture  # noqa: E402  (the servers and the plugin link)
from qgis.core import Qgis, QgsApplication, QgsProject  # noqa: E402
from qgis.PyQt.QtCore import QTimer  # noqa: E402

RESULTS = fixture.RESULTS
check = fixture.check
SLOW = {"seconds": 0.0}  # a GetFeature the server answers after this long (a service that hangs)


class Handler(fixture.WfsHandler):
    def do_GET(self):
        query = {key.lower(): value[0] for key, value in parse_qs(urlsplit(self.path).query).items()}
        asked = int(query.get("count", query.get("maxfeatures", 1000)))
        # The probe of one feature QGIS sends when it opens a layer, and the count, answer at once: a service that hangs
        # is one that never ends the reading of its features.
        if (SLOW["seconds"] and query.get("request", "").lower() == "getfeature" and query.get("resulttype") != "hits"
                and asked > 1):
            end = time.monotonic() + SLOW["seconds"]
            while time.monotonic() < end:
                time.sleep(0.05)
        return super().do_GET()


def box(x1, y1, x2, y2):
    return f"POLYGON(({x1} {y1}, {x2} {y1}, {x2} {y2}, {x1} {y2}, {x1} {y1}))"


def wait_for(condition, seconds=60.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QgsApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return False


def setup_catalog(port):
    """add_service_layer on the local server: its platform, and the catalog it would read from the capabilities."""
    from filter_mate.adapters.public_api import project_control, wfs_catalog
    from filter_mate.core.agent.open_data import KIND_WFS
    base = f"http://127.0.0.1:{port}/wfs"
    project_control.resolve_platform = lambda platform, extra='': (KIND_WFS, base)
    wfs_catalog.catalog = lambda url: [
        {"name": f"fm:{name}", "title": name, "abstract": "", "crs": "EPSG:3857"} for name in ("keyed", "keyless")]
    wfs_catalog.drawn_from = lambda url, typename: None
    return project_control


def clean(project):
    for layer_id in list(project.mapLayers()):
        project.removeMapLayer(layer_id)
    fixture.REMOVED.clear()


def check_count_gate(tool, port):
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    from filter_mate.config.config import ENV_VARS
    project = QgsProject.instance()
    if not supports_reply_validation():
        layer = fixture.wfs_layer(port, "keyed")
        try:
            tool.local_copy("keyed", extent_wkt=box(-5, -5, 1000, 500), crs="EPSG:3857")
            said = ""
        except ValueError as exc:
            said = str(exc)
        check("a QGIS that cannot check a service: the copy is refused with its reason", "3.26" in said, said)
        clean(project)
        return
    options = ENV_VARS["CONFIG_DATA"]["APP"]["OPTIONS"]["STREAM_COPY"]
    options["auto_features"] = {"value": 1000}
    layer = fixture.wfs_layer(port, "keyed")
    layer.setName("Bâtiments")
    large = box(-5, -5, 1000, 500)  # 5000 points: a metropolis for a limit of 1000
    small = box(-5, -5, 405, 205)  # 861 points
    del fixture.ASKED[:]
    try:
        tool.local_copy("Bâtiments", extent_wkt=large, crs="EPSG:3857")
        said = ""
    except ValueError as exc:
        said = str(exc)
    sent = sum(entry["sent"] for entry in fixture.ASKED)
    counted = [entry for entry in fixture.ASKED if entry["hits"]]
    check("a metropolis: over the limit nothing is copied, and the server was asked how many (resultType=hits, in the area)",
          "5,000 features" in said and "1,000 at most" in said and counted and counted[0]["matched"] == 5000
          and all("<fes:BBOX>" in entry["filter"] for entry in counted), (said, counted[:1]))
    check("a metropolis: the refusal says what to do, and not to add the layer again",
          "smaller extent_wkt" in said and "apply_filter" in said and "Never add the layer again" in said, said)
    check("a metropolis: no feature was read to decide (the count only), the layer is on its service, no file",
          sent < 5 and layer.providerType() == "WFS" and "intersects_bbox" not in layer.subsetString(), (sent, layer.providerType()))
    del fixture.ASKED[:]
    answer = tool.local_copy("Bâtiments", extent_wkt=small, crs="EPSG:3857")
    truth = fixture.inside(-5, -5, 405, 205)
    check("a commune: under the limit the copy is made, every feature of the area",
          answer["reads"] == "local copy" and answer["feature_count"] == len(truth) == 861 and answer["complete"]
          and "advice" not in answer and sorted(f["num"] for f in layer.getFeatures()) == truth, answer)
    tool.local_copy("Bâtiments", action="back")
    options["auto_features"] = {"value": 861}
    answer = tool.local_copy("Bâtiments", extent_wkt=small, crs="EPSG:3857")
    check("the limit itself is copied", answer["feature_count"] == 861, answer)
    tool.local_copy("Bâtiments", action="back")
    options["auto_features"] = {"value": 860}
    try:
        tool.local_copy("Bâtiments", extent_wkt=small, crs="EPSG:3857")
        said = ""
    except ValueError as exc:
        said = str(exc)
    check("one over the limit is not", "861 features" in said and layer.providerType() == "WFS", said)
    options["auto_features"] = {"value": 1000}
    # A copy again of an area already copied is not counted again: it can go over what the layer holds now.
    tool.local_copy("Bâtiments", extent_wkt=small, crs="EPSG:3857")
    again = tool.local_copy("Bâtiments", action="again")
    check("a copy again keeps its area and is made", again["reads"] == "local copy", again)
    tool.local_copy("Bâtiments", action="back")
    clean(project)


def check_dedupe(control, port):
    project = QgsProject.instance()
    first = control.add_service_layer("ign_wfs", "fm:keyed", name="Bâtiments")
    second = control.add_service_layer("ign_wfs", "fm:keyed", name="Bât_t2")
    third = control.add_service_layer("ign_wfs", "fm:keyed", name="Bât_t3")
    layers = [layer for layer in project.mapLayers().values() if layer.providerType() == "WFS"]
    check("the same service layer asked three times: one layer in the project", len(layers) == 1, len(layers))
    check("the answer is the existing layer, says so, and what to do instead",
          second["layer_id"] == first["layer_id"] == third["layer_id"] and second.get("existing") is True
          and "already reads" in second["note"] and "never add it again" in second["note"] and "existing" not in first, second)
    check("the existing layer keeps its name", layers[0].name() == "Bâtiments", layers[0].name())
    other = control.add_service_layer("ign_wfs", "fm:keyless", name="Autre")
    check("another layer of the same service is added", other.get("existing") is not True
          and len([l for l in project.mapLayers().values() if l.providerType() == "WFS"]) == 2, other)
    # A layer that reads its local copy is still that layer.
    from filter_mate.adapters.public_api import stream_copy as tool
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    if supports_reply_validation():
        tool.local_copy("Bâtiments", extent_wkt=box(-5, -5, 405, 205), crs="EPSG:3857")
        again = control.add_service_layer("ign_wfs", "fm:keyed", name="Encore")
        check("a layer that reads its copy is the one answered too", again.get("existing") is True
              and again["layer_id"] == first["layer_id"], again)
    clean(project)


def check_not_kept(tool, port):
    """A copy that stops at its bound is not kept: the layer reads its service, and the refusal says what to do."""
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    from filter_mate.config.config import ENV_VARS
    project = QgsProject.instance()
    if not supports_reply_validation():
        return
    options = ENV_VARS["CONFIG_DATA"]["APP"]["OPTIONS"]["STREAM_COPY"]
    layer = fixture.wfs_layer(port, "capped")  # a service that cuts its answer short but announces it all
    layer.setName("Coupée")
    options["auto_features"] = {"value": 5000}
    try:
        tool.local_copy("Coupée", extent_wkt=box(-5, -5, 405, 205), crs="EPSG:3857")
        said = ""
    except ValueError as exc:
        said = str(exc)
    check("a copy that did not finish is not kept: the layer reads its service, the refusal says so and what to do",
          "not copied completely" in said and "reads its service again" in said and "Never add the layer again" in said
          and layer.providerType() == "WFS" and not layer.customProperty("filtermate/local_copy"), (said, layer.providerType()))
    options["auto_features"] = {"value": 1000}
    clean(project)
    # A copy again that stops at its bound keeps what it made (the previous copy is gone by then) and says it is not
    # complete: only a first copy is taken back.
    keyed = fixture.wfs_layer(port, "keyed")
    keyed.setName("Encore")
    tool.local_copy("Encore", extent_wkt=box(-5, -5, 405, 205), crs="EPSG:3857")
    options["max_features"] = {"value": 100}
    try:
        answer = tool.local_copy("Encore", action="again")
        said = ""
    except ValueError as exc:
        answer, said = {}, str(exc)
    check("a copy again that does not finish keeps the copy it made and says it is not complete",
          not said and answer.get("complete") is False and "advice" in answer and keyed.providerType() == "ogr",
          (answer, said, keyed.providerType()))
    options["max_features"] = {"value": 200000}
    clean(project)


# --- local_copy: the bound of time, Stop --------------------------------------------------------------------------------

def check_copy_time(tool, port, actions):
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    from filter_mate.config.config import ENV_VARS
    from filter_mate.adapters.agent import bounded_http
    project = QgsProject.instance()
    if not supports_reply_validation():
        return
    options = ENV_VARS["CONFIG_DATA"]["APP"]["OPTIONS"]
    options["STREAM_COPY"]["auto_features"] = {"value": 10000}  # the count is not what these checks are about
    layer = fixture.wfs_layer(port, "keyed")
    layer.setName("Lente")
    area = box(-5, -5, 1000, 500)
    # Stop gives the hand back at once, whatever the server does: while the server is asked to count (1.5 s: the layer is
    # being opened), and while it is read (6 s).
    SLOW["seconds"] = 60.0
    for moment in (1500, 6000):
        QTimer.singleShot(moment, lambda: bounded_http.abort_active())
        started = time.monotonic()
        try:
            tool.local_copy("Lente", extent_wkt=area, crs="EPSG:3857")
            said = "copied"
        except ValueError as exc:
            said = str(exc)
        waited = time.monotonic() - started
        check(f"Stop after {moment / 1000:.1f} s of a copy: the hand back within seconds, the layer on its service",
              waited < moment / 1000 + 6 and "canceled" in said and layer.providerType() == "WFS",
              (round(waited, 1), said))
        wound_down = time.monotonic()
        wait_for(lambda: not actions._tasks, 100.0)
        print(f"   the task of the copy ended {time.monotonic() - wound_down:.1f} s after the hand was given back",
              flush=True)
    SLOW["seconds"] = 0.0
    wait_for(lambda: False, 2.0)
    # The bound of the chat: a service that hangs is not waited for 600 s.
    options["STREAM_COPY"]["chat_timeout_seconds"] = {"value": 10}
    SLOW["seconds"] = 60.0
    started = time.monotonic()
    try:
        answer = tool.local_copy("Lente", extent_wkt=area, crs="EPSG:3857")
        said = f"copied {answer}"
    except ValueError as exc:
        said = str(exc)
    waited = time.monotonic() - started
    check("a service that hangs: the chat waits its own bound (10 s here) and not the 600 s of the dock",
          waited < 40 and layer.providerType() in ("WFS", "ogr"), (round(waited, 1), said[:200]))
    SLOW["seconds"] = 0.0
    wait_for(lambda: False, 3.0)
    options["STREAM_COPY"]["chat_timeout_seconds"] = {"value": 120}
    if layer.providerType() == "ogr":
        tool.local_copy("Lente", action="back")
    try:
        tool.local_copy("Lente", action="again", extent_wkt=box(0, 0, 10, 10), crs="EPSG:3857")
        said = ""
    except ValueError as exc:
        said = str(exc)
    check("an area with action again is refused, and says what to call instead (back, then copy)",
          "action back" in said and "never add the layer again" in said, said)
    clean(project)


def main():
    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    from filter_mate.adapters.public_api import stream_copy as tool
    from filter_mate.config.config import ENV_VARS
    from filter_mate.ui.controllers.stream_copy_actions import StreamCopyActions
    from filter_mate.adapters.qgis.coverage_layers import cache
    options = ENV_VARS.setdefault("CONFIG_DATA", {}).setdefault("APP", {}).setdefault("OPTIONS", {})
    options["STREAM_COPY"] = {"max_pixels": {"value": 1000000}, "max_features": {"value": 200000},
                              "timeout_seconds": {"value": 60}, "auto_features": {"value": 1000},
                              "chat_timeout_seconds": {"value": 120},
                              # No copy in pieces here (check_stream_copy.py checks it): over auto_features, a refusal.
                              "chat_max_features": {"value": 1}}
    cache.set_cache_root(tempfile.mkdtemp())
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    QgsProject.instance().setFileName(os.path.join(tempfile.mkdtemp(), "etude.qgz"))
    actions = StreamCopyActions(None)
    actions.start()
    control = setup_catalog(server.server_port)
    check_count_gate(tool, server.server_port)
    check_dedupe(control, server.server_port)
    check_not_kept(tool, server.server_port)
    check_copy_time(tool, server.server_port, actions)
    check("the server refused no request", not fixture.REFUSED, fixture.REFUSED)
    actions.stop()


if __name__ == "__main__":
    import logging
    logging.raiseExceptions = False
    app = QgsApplication([], True)
    app.initQgis()
    package_root = tempfile.mkdtemp()
    fixture._link(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.dont_write_bytecode = True
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
