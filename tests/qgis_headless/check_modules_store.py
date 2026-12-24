"""Custom tabs in real .qgz files, without the dock or an AI provider.

Run inside qgis/qgis:ltr or latest with the repository mounted at /src:
    python3 /src/tests/qgis_headless/check_modules_store.py
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_modules_store_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
ROOT = Path(__file__).resolve().parents[2]
(WORK / "filter_mate").symlink_to(ROOT, target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.dont_write_bytecode = True

from qgis.core import Qgis, QgsApplication, QgsProject, QgsVectorLayer  # noqa: E402

RESULTS = []


def check(label, condition):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} modules store: {label}", flush=True)


def main():
    from filter_mate.core.modules import kinds, model
    from filter_mate.adapters.modules import store

    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    project = QgsProject.instance()
    check("empty read leaves the project clean", store.read_modules(project) == [] and not project.isDirty())
    path = WORK / "points.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [0, 0]}, "properties": {"n": 1}}]}))
    layer = QgsVectorLayer(str(path), "Zones MRO", "ogr")
    project.addMapLayer(layer)
    check("fixture is a valid persistent vector layer", layer.isValid())
    module = model.make_module([], "Réseau · Zones", place="top", icon="layers.png")
    row = kinds.get("range").make({"id": "m1.w1", "kind": "range", "layer_id": layer.id(),
                                  "layer_name": layer.name(), "field": "n", "title": "Population"}, minimum=0, maximum=10)
    modules = model.with_row([module], "m1", dict(row, low=5, on=False))
    unknown = {"id": "m1.w2", "kind": "from_the_future", "extra": {"unicode": "é", "values": [1, False, None]}}
    modules = model.with_row(modules, "m1", unknown)
    modules[0]["applied"] = {layer.id(): {"print": "abc", "conditions": ['"n" >= 5']}}
    project.writeEntry("FilterMateAgent", "widgets", "[]")
    check("writing tabs marks the project dirty", store.write_modules(modules, project) and project.isDirty())
    project.setDirty(False)
    check("identical state does not mark the project dirty", not store.write_modules(modules, project) and not project.isDirty())
    filename = str(WORK / "tabs.qgz")
    check("project saved", project.write(filename))
    reopened = QgsProject()
    check("project reopened", reopened.read(filename))
    check("tabs, selection, metadata and applied filters persist", store.read_modules(reopened) == modules)
    check("unknown rows preserved exactly", store.read_modules(reopened)[0]["rows"][1] == unknown)
    reopened.setDirty(False)
    check("reading and rewriting equivalent data stays clean",
          not store.write_modules(store.read_modules(reopened), reopened) and not reopened.isDirty())
    reference = modules[0]["rows"][0]
    check("layer resolved after reopening by id", store.layer_of(reference, reopened).id() == layer.id())
    reopened.removeMapLayer(layer.id())
    replacement = QgsVectorLayer(str(path), layer.name(), "ogr")
    reopened.addMapLayer(replacement)
    check("replaced layer found by unique name", store.layer_of(reference, reopened) is replacement)
    duplicate = QgsVectorLayer(str(path), layer.name(), "ogr")
    reopened.addMapLayer(duplicate)
    check("ambiguous name is never resolved arbitrarily", store.layer_of(reference, reopened) is None)
    future = json.dumps({"version": model.VERSION + 1, "modules": [{"id": "m1", "future": {"data": [1, 2]}}]})
    reopened.writeEntry(store.SCOPE, store.KEY, future)
    reopened.setDirty(False)
    check("future version is not overwritten or cleared", not store.writable(reopened)
          and not store.write_modules(modules, reopened) and not store.write_modules([], reopened)
          and reopened.readEntry(store.SCOPE, store.KEY)[0] == future and not reopened.isDirty())
    check("clearing tabs removes their entry", store.write_modules([], project)
          and not project.readEntry(store.SCOPE, store.KEY)[1])
    check("agent widgets entry stays separate", project.readEntry("FilterMateAgent", "widgets")[0] == "[]")


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    try:
        main()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
