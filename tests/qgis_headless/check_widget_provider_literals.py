"""Widget text values on real subset providers: a 5.1 dashboard opened as a panel, panel passes and Unfilter (W12).

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr \
        python3 /src/tests/qgis_headless/check_widget_provider_literals.py

FM_PG_DSN optionally points to a disposable database; only a new uniquely named table is created.
"""
import copy
import os
from pathlib import Path
import sys
import tempfile
import traceback
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_widget_literals_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
os.environ["FILTERMATE_LOG_DIR"] = str(WORK / "logs")
ROOT = Path(os.environ.get("FM_REPO") or Path(__file__).resolve().parents[2])
(WORK / "filter_mate").symlink_to(ROOT, target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.dont_write_bytecode = True

from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsDataSourceUri, QgsFeature, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject,
    QgsVectorFileWriter, QgsVectorLayer,
)

TEXT = ["L'Isle", r"a\b", "a\nb", r"a\nb", "a\tb", "a\\'b", "été", "x') OR 1=1 --"]
RESULTS = []
BASE = '"id" >= 1'


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} widget literals: {label}" +
          (f" -- {str(detail)[:500]}" if not condition else ""), flush=True)


def ids(layer, request=None):
    return [int(item["id"]) for item in layer.getFeatures(request or QgsFeatureRequest())]


def layers(project):
    memory = QgsVectorLayer("Point?crs=EPSG:3857&field=id:integer&field=nom:string(160)", "memory", "memory")
    features = []
    for index, value in enumerate(TEXT + ["other"], 1):
        item = QgsFeature(memory.fields())
        item.setAttributes([index, value])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(index, 0)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    found = [("memory", memory)]
    for label, driver, suffix in (("GeoPackage", "GPKG", ".gpkg"), ("Shapefile", "ESRI Shapefile", ".shp")):
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName, options.fileEncoding = driver, "UTF-8"
        path = str(WORK / ("values" + suffix))
        result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, project.transformContext(), options)
        assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
        found.append((label, QgsVectorLayer(path, label, "ogr")))
    dsn = os.environ.get("FM_PG_DSN")
    if dsn:
        import psycopg2
        table = "widget_literals_" + uuid.uuid4().hex[:12]
        with psycopg2.connect(dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute("CREATE EXTENSION IF NOT EXISTS postgis")
                cursor.execute(f'CREATE TABLE "{table}" (id integer PRIMARY KEY, nom text, geom geometry(Point,3857))')
                cursor.executemany(f'INSERT INTO "{table}" VALUES (%s, %s, ST_SetSRID(ST_MakePoint(%s,0),3857))',
                                   [(index, value, index) for index, value in enumerate(TEXT + ["other"], 1)])
        uri = QgsDataSourceUri(dsn)
        uri.setDataSource("public", table, "geom", "", "id")
        found.append(("PostGIS", QgsVectorLayer(uri.uri(False), "PostGIS", "postgres")))
    else:
        print("INFO PostGIS not requested (FM_PG_DSN unset)", flush=True)
    return found


def main():
    from filter_mate.adapters.agent import agent_widgets as widgets
    from filter_mate.adapters.modules import dashboard, runner, store
    from filter_mate.adapters.modules.panel_pass import PanelPass
    from filter_mate.core.agent.widgets import dumps, layer_conditions, make, recomposed
    from filter_mate.core.modules import kinds, model

    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    project = QgsProject.instance()
    found = layers(project)
    for label, layer in found:
        check(f"{label}: fixture opens with all values", layer.isValid() and len(ids(layer)) == len(TEXT) + 1)
        assert layer.isValid(), layer.error().message()
        project.addMapLayer(layer)
        original = make([], "values", layer.id(), layer.name(), field="nom", values=TEXT + ["other"])
        for index, value in enumerate(TEXT, 1):
            # The dashboard of 5.1 as it left the project: its widget kept, its condition on the layer.
            picked = dict(original, chosen=[value])
            own = layer_conditions([picked], layer.id(), widgets.quote_field, widgets.value_quoter(layer))
            assert layer.setSubsetString(recomposed(BASE, (), own))
            held = layer.subsetString()
            store.write_modules([])  # the panel of the value before is not one of those it opened with
            project.writeEntry(dashboard.SCOPE, dashboard.KEY, dumps([picked]))
            converted = dashboard.convert(project)
            made = (store.read_modules(project) or [{}])[-1]
            conversion = (converted and not project.readEntry(dashboard.SCOPE, dashboard.KEY, "")[1]
                          and layer.subsetString() == held and ids(layer) == [index]
                          and [row.get("chosen") for row in made.get("rows", ())] == [[value]]
                          and runner.state_of(made, project) == "applied")
            undone = runner.unfilter(made, project) if made else None
            removed = undone is not None and not undone.error and layer.subsetString() == BASE
            runner.forget(made.get("id", ""))
            store.write_modules([])
            assert layer.setSubsetString(BASE)
            module = model.make_module([], "Values")
            row = kinds.get("values").make(dict(id="m1.w1", kind="values", layer_id=layer.id(),
                                                 layer_name=layer.name(), field="nom", title=""), values=TEXT + ["other"])
            row["chosen"] = [value]
            module = model.with_row([module], "m1", row)[0]
            reports = []

            def no_spatial(*args):
                raise AssertionError("A field-only pass must not start a spatial task")

            operation = PanelPass(module, project=project, launch=no_spatial, environment=lambda: {}, on_done=reports.append)
            assert operation.start() and len(reports) == 1
            report = reports[0]
            panel = not report.error and ids(layer) == [index]
            applied = dict(module, applied=report.applied, applied_settings=report.settings)
            store.write_modules([applied])
            owned = runner.state_of(applied, project) == "applied"
            unfiltered = runner.unfilter(applied, project)
            released = not unfiltered.error and not unfiltered.skipped and layer.subsetString() == BASE
            runner.forget("m1")
            # Feature requests always evaluate QGIS, including on an SQL provider.
            request = QgsFeatureRequest().setFilterExpression('"nom" = ' + widgets.quote_value(value))
            requested = ids(layer, request) == [index]
            checks = dict(conversion=conversion, remove=removed, panel=panel, ownership=owned, unfilter=released,
                          feature_request=requested)
            check(f"{label} value {index}: dashboard opened as a panel, its Unfilter, panel, Unfilter, feature request",
                  all(checks.values()), (checks, held, report.error))
            operation.close()
        assert layer.setSubsetString("")

    # A panel can contain both dialects: resolve quoting separately for each source.
    module = model.make_module([], "Mixed")
    for index, (_label, layer) in enumerate(found[:2], 1):
        assert layer.setSubsetString(BASE)
        row = kinds.get("values").make(dict(id=f"m1.w{index}", kind="values", layer_id=layer.id(), field="nom"),
                                       values=TEXT + ["other"])
        row["chosen"] = [TEXT[1]]
        module = model.with_row([module], "m1", row)[0]
    reports = []
    operation = PanelPass(copy.deepcopy(module), project=project, launch=lambda *_args: False,
                          environment=lambda: {}, on_done=reports.append)
    assert operation.start() and len(reports) == 1
    check("a mixed memory/GeoPackage panel filters both sources correctly",
          not reports[0].error and all(ids(layer) == [2] for _label, layer in found[:2]), reports[0].error)
    report = runner.unfilter(dict(module, applied=reports[0].applied), project)
    check("the mixed panel removes only its own conditions",
          not report.error and all(layer.subsetString() == BASE for _label, layer in found[:2]))
    runner.forget("m1")
    operation.close()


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
