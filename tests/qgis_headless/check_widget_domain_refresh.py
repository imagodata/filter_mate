"""Edit-save range/value widgets after real data edits, using memory and GeoPackage providers (audit W11).

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr \
        python3 /src/tests/qgis_headless/check_widget_domain_refresh.py

Calls the real controller save method on a small persistence host, the real factory and row controls; not the full dock.
"""
import os
from pathlib import Path
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_widget_domains_"))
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
from qgis.PyQt.QtCore import Qt  # noqa: E402

RESULTS = []


def check(label, condition):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} widget domains: {label}", flush=True)


def feature(layer, number, category):
    item = QgsFeature(layer.fields())
    item["num"], item["category"] = number, category
    item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(number, 0)))
    return item


def main():
    from filter_mate.adapters.modules import rows, store
    from filter_mate.core.modules import kinds, model
    from filter_mate.core.modules.apply_plan import settings
    from filter_mate.ui.controllers.modules_controller import ModulesController
    from filter_mate.ui.widgets.row_controls import RangeControl, ValuesControl

    class SaveHost:
        save_widget = ModulesController.save_widget

        def _flush_tabs(self):
            pass

        def modules(self):
            return store.read_modules()

        def save(self, modules):
            store.write_modules(modules)

    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    project = QgsProject.instance()
    host = SaveHost()
    for provider in ("memory", "ogr"):
        memory = QgsVectorLayer("Point?crs=EPSG:3857&field=num:double&field=category:string", provider, "memory")
        memory.dataProvider().addFeatures([feature(memory, 0, "a"), feature(memory, 5, "b"), feature(memory, 10, "a")])
        layer = memory
        if provider == "ogr":
            options = QgsVectorFileWriter.SaveVectorOptions()
            options.driverName, options.layerName = "GPKG", "readings"
            path = str(WORK / "readings.gpkg")
            written = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, project.transformContext(), options)
            assert written[0] == QgsVectorFileWriter.WriterError.NoError, written
            layer = QgsVectorLayer(path + "|layername=readings", "GeoPackage", "ogr")
        assert layer.isValid()
        project.addMapLayer(layer)
        modules = [model.make_module([], "Zones")]
        for kind, field in (("range", "num"), ("values", "category")):
            row = rows.create_row(modules, "m1", kind, layer=layer.id(), field=field)
            if kind == "range":
                row.update(low=3, high=8, on=False)
            else:
                row["chosen"] = ["a"]
            modules = model.with_row(modules, "m1", row)
        modules[0]["applied_settings"] = settings(modules[0])
        stamp = modules[0]["applied_settings"]
        store.write_modules(modules)
        assert layer.startEditing()
        assert layer.addFeature(feature(layer, -5.25, "c"))
        assert layer.addFeature(feature(layer, 20.5, "d"))
        assert layer.commitChanges(), layer.commitErrors()
        before = layer.subsetString()
        for kind, field, row_id in (("range", "num", "m1.w1"), ("values", "category", "m1.w2")):
            host.save_widget("m1", dict(kind=kind, layer=layer.id(), field=field, title="Refreshed"), row_id)
        saved = store.read_modules()[0]
        number, categories = saved["rows"]
        check(f"{provider}: new numeric extrema are persisted", (number["minimum"], number["maximum"]) == (-5.25, 20.5))
        check(f"{provider}: selected bounds and disabled state survive", (number["low"], number["high"], number["on"]) == (3, 8, False))
        check(f"{provider}: new categories are persisted without selecting them",
              categories["values"] == ["a", "b", "c", "d"] and categories["chosen"] == ["a"])
        check(f"{provider}: row order, ids, title and applied criteria stamp survive",
              [r["id"] for r in saved["rows"]] == ["m1.w1", "m1.w2"]
              and all(r["title"] == "Refreshed" for r in saved["rows"]) and saved["applied_settings"] == stamp)
        check(f"{provider}: editing the widget does not change the layer filter", layer.subsetString() == before)
        range_control, values_control = RangeControl(number), ValuesControl(categories)
        check(f"{provider}: the real range control offers the enlarged domain",
              range_control.low.minimum() == -5.25 and range_control.high.maximum() == 20.5
              and range_control.low.value() == 3 and range_control.high.value() == 8)
        check(f"{provider}: the real values control shows four categories with only the old choice checked",
              values_control.values.count() == 4 and [values_control.values.item(i).checkState() for i in range(4)]
              == [Qt.CheckState.Checked] + [Qt.CheckState.Unchecked] * 3)
        range_control.close()
        values_control.close()
        assert layer.setSubsetString('"category" = \'a\'')
        condition = kinds.get("values").condition(categories, repr, repr)
        for kind, field, row_id in (("range", "num", "m1.w1"), ("values", "category", "m1.w2")):
            host.save_widget("m1", dict(kind=kind, layer=layer.id(), field=field), row_id)
        number, categories = store.read_modules()[0]["rows"]
        check(f"{provider}: a narrowed reading does not shrink the known domain",
              (number["minimum"], number["maximum"]) == (-5.25, 20.5) and categories["values"] == ["a", "b", "c", "d"])
        check(f"{provider}: a reading of only the chosen category does not free its criterion",
              kinds.get("values").condition(categories, repr, repr) == condition and bool(condition))
        check(f"{provider}: the existing subset is left intact", layer.subsetString() == '"category" = \'a\'')
        assert layer.setSubsetString("")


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
