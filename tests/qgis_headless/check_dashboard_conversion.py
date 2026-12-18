"""A project of 5.1 with its dashboard, saved and opened again: it becomes one custom panel (2026-12-13).

Three widgets of the dashboard, a range and a chart of which filter their GeoPackage layer over a filter of the user,
are written to a project file as 5.1 kept them. Read again, the conversion makes one panel that applies by itself and
holds what they applied: the filter of the layer is the same, read as applied, without a condition twice; its next
pass and Unfilter take out its own conditions alone. Saved and read once more, nothing is made twice.

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr \
        python3 /src/tests/qgis_headless/check_dashboard_conversion.py
"""
import os
from pathlib import Path
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_dashboard_conversion_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
os.environ["FILTERMATE_LOG_DIR"] = str(WORK / "logs")
ROOT = Path(os.environ.get("FM_REPO") or Path(__file__).resolve().parents[2])
(WORK / "filter_mate").symlink_to(ROOT, target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.dont_write_bytecode = True

from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)

RESULTS = []
USER = '"pop" < 5000'
TYPES = ("urban", "rural", "coast")


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} dashboard conversion: {label}" +
          (f" -- {str(detail)[:500]}" if not condition else ""), flush=True)


def communes(project):
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=pop:integer&field=type:string(20)",
                            "communes", "memory")
    features = []
    for index in range(60):
        item = QgsFeature(memory.fields())
        item.setAttributes([index + 1, 100 * (index + 1), TYPES[index % 3]])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + index, 6860000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / "communes.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, project.transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, "communes", "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def count(layer):
    return sum(1 for _ in layer.getFeatures())


def main():
    from filter_mate.adapters.agent.agent_widgets import quote_field, value_quoter
    from filter_mate.adapters.modules import dashboard, runner, store
    from filter_mate.adapters.modules.panel_pass import PanelPass
    from filter_mate.core.agent.widgets import conjuncts, dumps, layer_conditions, parse, recomposed
    from filter_mate.core.modules import kinds

    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    project = QgsProject.instance()
    layer = communes(project)
    project.addMapLayer(layer)
    # The dashboard as 5.1 left it: its widgets in the project, their conditions after the filter of the user.
    population = dict(kinds.get("range").make(dict(id="w1", kind="range", layer_id=layer.id(), layer_name="communes",
                                                   field="pop", title="Population"), minimum=100, maximum=6000,
                                              integer=True), low=1000)
    number = kinds.get("stat").make(dict(id="w2", kind="stat", layer_id=layer.id(), layer_name="communes", field=""),
                                    aggregate="count")
    kind = dict(kinds.get("chart").make(dict(id="w3", kind="chart", layer_id=layer.id(), layer_name="communes",
                                             field="type"), numeric=False),
                applied_pick=dict(values=["urban"], named=list(TYPES), others=False))
    widgets = parse(dumps([population, number, kind]))
    own = layer_conditions(widgets, layer.id(), quote_field, value_quoter(layer))
    check("the fixture: two widgets filter, after the filter of the user", len(own) >= 2, own)
    assert layer.setSubsetString(recomposed(USER, (), own))
    subset, shown = layer.subsetString(), count(layer)
    expected = sum(1 for index in range(60) if 1000 <= 100 * (index + 1) < 5000 and index % 3 == 0)
    check("the fixture: the layer shows what the user and the widgets kept", shown == expected and shown > 0,
          (shown, expected, subset))
    project.writeEntry(dashboard.SCOPE, dashboard.KEY, dumps(widgets))
    path = str(WORK / "dashboard_5_1.qgz")
    check("the project of 5.1 is written", project.write(path))

    project.clear()
    check("the project is read again", project.read(path))
    layer = project.mapLayersByName("communes")[0]
    check("the filter of the layer is kept in the file", layer.subsetString() == subset and count(layer) == shown,
          layer.subsetString())
    check("it is converted once", dashboard.convert(project) is not None)
    panels = store.read_modules(project)
    panel = panels[0] if len(panels) == 1 else {}
    check("one panel, named after its layer, that applies by itself", panel.get("title") == "communes"
          and panel.get("auto") is True, panels)
    check("its rows are the widgets, the choice of the chart kept", [row.get("kind") for row in panel.get("rows", ())]
          == ["range", "stat", "chart"] and panel["rows"][0]["low"] == 1000
          and panel["rows"][2].get("applied_pick", {}).get("values") == ["urban"], panel.get("rows"))
    check("the old entry is gone", not project.readEntry(dashboard.SCOPE, dashboard.KEY, "")[1])
    check("the filter of the layer is the same, nothing written to it", layer.subsetString() == subset
          and count(layer) == shown, layer.subsetString())
    check("the panel reads applied", runner.state_of(panel, project) == "applied", runner.state_of(panel, project))
    check("what it holds is the conditions of the widgets, after the filter of the user",
          panel.get("applied", {}).get(layer.id(), {}).get("conditions") == own
          and panel["applied"][layer.id()].get("base") == USER, panel.get("applied"))

    # Its next pass, the choices unchanged: its own conditions replaced by themselves, none written twice.
    reports = []

    def no_spatial(*_args):
        raise AssertionError("A field-only pass must not start a spatial task")

    operation = PanelPass(panel, project=project, launch=no_spatial, environment=lambda: {}, on_done=reports.append)
    started = operation.start()
    report = reports[0] if reports else None
    parts = conjuncts(layer.subsetString())
    check("its next pass writes each condition once, the layer shows the same features", started and report is not None
          and not report.error and len(parts) == len(set(parts)) and count(layer) == shown,
          (getattr(report, "error", None), layer.subsetString()))
    operation.close()
    if report is not None and not report.error:
        store.write_modules([dict(panel, applied=report.applied, applied_settings=report.settings)], project)

    saved = str(WORK / "converted.qgz")
    check("the converted project is saved", project.write(saved))
    project.clear()
    check("and read again", project.read(saved))
    layer = project.mapLayersByName("communes")[0]
    check("read again, nothing is converted twice", dashboard.convert(project) is None
          and len(store.read_modules(project)) == 1, store.read_modules(project))
    panel = store.read_modules(project)[0]
    check("the panel still reads applied", runner.state_of(panel, project) == "applied")
    done = runner.unfilter(panel, project)
    check("Unfilter takes out its conditions alone: the filter of the user stays", not done.error
          and layer.subsetString() == USER, (done.error, layer.subsetString()))
    project.clear()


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
