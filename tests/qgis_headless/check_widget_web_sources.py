"""Panel widget creation against a real local WFS: refuse sources without reading features (audit W8).

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr \
        python3 /src/tests/qgis_headless/check_widget_web_sources.py

Reuses the deterministic WFS fixture of check_agent_wfs_sample; no external service or user profile is used.
"""
import copy
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import sys
import tempfile
import threading
import traceback
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_widget_web_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
os.environ["FILTERMATE_LOG_DIR"] = str(WORK / "logs")
ROOT = Path(os.environ.get("FM_REPO") or Path(__file__).resolve().parents[2])
(WORK / "filter_mate").symlink_to(ROOT, target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.path.insert(0, str(ROOT / "tests" / "qgis_headless"))
sys.dont_write_bytecode = True

from qgis.core import Qgis, QgsApplication, QgsDataSourceUri, QgsFeature, QgsProject, QgsVectorLayer  # noqa: E402

import check_agent_wfs_sample as wfs  # noqa: E402

RESULTS = []


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} web widgets: {label}" +
          (f" -- {detail}" if not condition else ""), flush=True)


def main():
    from filter_mate.adapters.agent.modules_tools import ModuleTools
    from filter_mate.adapters.modules import rows, store
    from filter_mate.core.agent.tool_executor import ToolFailure
    from filter_mate.core.modules import model

    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    wfs.TOTAL = 12
    server = ThreadingHTTPServer(("127.0.0.1", 0), wfs.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    uri = QgsDataSourceUri()
    for key, value in (("url", f"http://127.0.0.1:{server.server_port}/wfs"), ("typename", "fm:points"),
                       ("version", "auto"), ("pagingEnabled", "true"), ("restrictToRequestBBOX", "1"),
                       ("srsname", "EPSG:3857")):
        uri.setParam(key, value)
    remote = QgsVectorLayer(uri.uri(False), "Web points", "WFS")
    check("the WFS provider opens against the fixture", remote.isValid())
    assert remote.isValid(), remote.error().message()
    local = QgsVectorLayer("Point?crs=EPSG:3857&field=id:integer&field=num:integer&field=nom:string", "Local", "memory")
    features = []
    for index in (1, 2):
        feature = QgsFeature(local.fields())
        feature.setAttributes([index, index * 10, f"p{index}"])
        features.append(feature)
    local.dataProvider().addFeatures(features)
    project = QgsProject.instance()
    project.addMapLayer(remote)
    project.addMapLayer(local)
    app.processEvents()
    modules = [model.make_module([], "Zones")]
    store.write_modules(modules)
    saves = []

    def save(changed):
        saves.append(copy.deepcopy(changed))
        store.write_modules(changed)
        return changed

    tools = ModuleTools(SimpleNamespace(_fm_modules=SimpleNamespace(save=save)), SimpleNamespace(name_of=lambda _: None))
    for kind in ("range", "values", "stat", "chart", "cross", "spatial"):
        project.setDirty(False)
        before = project.readEntry(store.SCOPE, store.KEY, "")
        wfs.ASKED.clear()
        error = ""
        try:
            tools.run("create_widget", dict(module="m1", kind=kind, layer=remote.id(), field="num",
                                             display="nom", targets=[local.id()]))
        except ToolFailure as exc:
            error = str(exc)
        check(f"{kind}: the agent receives the service refusal and local_copy hint",
              "web service" in error and "local_copy" in error, error)
        check(f"{kind}: the provider issues no GetFeature", not wfs.ASKED, wfs.ASKED)
        check(f"{kind}: refusal leaves panel storage and project state untouched",
              not saves and store.read_modules() == modules and before == project.readEntry(store.SCOPE, store.KEY, "")
              and not project.isDirty())

    for kind in ("range", "values", "stat", "chart", "spatial"):
        made = tools.run("create_widget", dict(module="m1", kind=kind, layer=local.id(), field="num", targets=[remote.id()]))
        check(f"{kind}: a local source still creates a persisted widget", made["widget"]["kind"] == kind
              and store.read_modules()[0]["rows"][-1]["kind"] == kind)
        # A panel has at most one filtering row per field; isolate each creation.
        store.write_modules(modules)

    wfs.ASKED.clear()
    for kind in ("cross", "spatial"):
        spatial = rows.create_row(modules, "m1", kind, layer=local.id(), field="num", display="nom",
                                  targets=[remote.id()], project=project)
        check(f"{kind}: a web service remains an accepted spatial target",
              spatial["targets"] == [dict(layer_id=remote.id(), layer_name=remote.name(), centroid=False)])
    check("accepting the target does not request its features", not wfs.ASKED, wfs.ASKED)
    server.shutdown()


if __name__ == "__main__":
    app = QgsApplication([], True)
    app.initQgis()
    try:
        main()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    print(f"{RESULTS.count(True)}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if RESULTS.count(False) else 0)
