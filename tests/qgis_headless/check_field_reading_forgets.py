"""The reading of the fields of a layer kept for the agent is forgotten when the layer changes, on real QGIS signals.

    docker run --rm --init -m 3g -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_field_reading_forgets.py

On a GeoPackage layer and a memory layer (adapters/modules/project_profile._read_layer): read, an edit saved, a filter,
a field renamed, a field added, the layer removed then added again under its id: each is read again; a second call
with nothing changed reads nothing. A GeoPackage and a Shapefile another program wrote, with as many features: read again.
"""
import os
from pathlib import Path
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_field_reading_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
os.environ["FILTERMATE_LOG_DIR"] = str(WORK / "logs")
(WORK / "filter_mate").symlink_to(Path(__file__).resolve().parents[2], target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.dont_write_bytecode = True

from qgis.core import (Qgis, QgsApplication, QgsFeature, QgsField, QgsProject, QgsReadWriteContext,  # noqa: E402
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QMetaType, QVariant  # noqa: E402
from qgis.PyQt.QtXml import QDomDocument  # noqa: E402

RESULTS = []
KINDS = ("fort", "tower", "gate", "wall")


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} field reading: {label}"
          + (f"  -- {str(detail)[:300]}" if not condition and detail != "" else ""), flush=True)


def string_field(name):
    try:
        return QgsField(name, QMetaType.Type.QString)
    except TypeError:  # QGIS before 3.38
        return QgsField(name, QVariant.String)


def filled(layer, values=KINDS):
    features = []
    for number in range(40):
        feature = QgsFeature(layer.fields())
        feature["name"], feature["kind"] = f"Fort {number}", values[number % len(values)]
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    return layer


def memory_layer(name="forts"):
    return filled(QgsVectorLayer("Point?crs=EPSG:2154&field=name:string&field=kind:string", name, "memory"))


def geopackage_layer():
    path = str(WORK / "forts.gpkg")
    source = memory_layer()
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", "forts"
    QgsVectorFileWriter.writeAsVectorFormatV3(source, path, QgsProject.instance().transformContext(), options)
    return QgsVectorLayer(f"{path}|layername=forts", "forts_gpkg", "ogr")


def removed_and_added_again(project, layer):
    """The layer as a project brings it back: another object, the same id and source."""
    document = QDomDocument("layer")
    element = document.createElement("maplayer")
    context = QgsReadWriteContext()
    layer.writeLayerXml(element, document, context)
    project.removeMapLayer(layer.id())
    again = QgsVectorLayer()
    again.readLayerXml(element, context)
    project.addMapLayer(again)
    return again


def play(label, layer, project, profile_module, reads):
    def told():
        before = len(reads)
        read, whole = profile_module._read_layer(layer, project)
        fields = {item.name: item for item in read.fields}
        return fields, whole, len(reads) - before

    project.addMapLayer(layer)
    fields, whole, count = told()
    check(f"{label}: the first call reads every field", whole and count == len(fields) and fields["kind"].distinct == 4,
          (whole, count, fields.get("kind")))
    check(f"{label}: nothing changed, nothing read again", told()[2] == 0)

    index = layer.fields().lookupField("kind")
    ids = [feature.id() for feature in layer.getFeatures()]
    check(f"{label}: editing starts", layer.startEditing())
    layer.changeAttributeValue(ids[0], index, "keep")
    check(f"{label}: an edit saved", layer.commitChanges(), layer.commitErrors())
    fields, _whole, count = told()  # no call while it was edited: the signals alone say it changed
    check(f"{label}: read again after an edit saved", count > 0 and fields["kind"].distinct == 5,
          (count, fields["kind"].distinct))
    check(f"{label}: then kept again", told()[2] == 0)

    layer.startEditing()
    layer.changeAttributeValue(ids[0], index, "fort")
    check(f"{label}: read while edited", told()[2] > 0)
    check(f"{label}: and read again while edited", told()[2] > 0)
    layer.rollBack()
    check(f"{label}: read again after a roll back", told()[0]["kind"].distinct == 5)

    check(f"{label}: a filter every feature passes", layer.setSubsetString("\"name\" LIKE 'Fort%'")
          and layer.featureCount() == 40, (layer.subsetString(), layer.featureCount()))
    check(f"{label}: read again under a filter alone", told()[2] > 0)
    layer.setSubsetString("")
    check(f"{label}: read again once the filter is gone", told()[2] > 0)

    layer.dataProvider().renameAttributes({layer.fields().lookupField("kind"): "category"})
    layer.updateFields()
    fields, _whole, count = told()
    check(f"{label}: read again after a field is renamed", count > 0 and "category" in fields and "kind" not in fields,
          (count, list(fields)))
    layer.dataProvider().addAttributes([string_field("state")])
    layer.updateFields()
    fields, _whole, count = told()
    check(f"{label}: read again after a field is added", count > 0 and "state" in fields, (count, list(fields)))

    told()
    old_id = layer.id()
    again = removed_and_added_again(project, layer)
    check(f"{label}: added again under its id", again.isValid() and again.id() == old_id, (again.isValid(), old_id))
    check(f"{label}: the removed layer is forgotten", old_id not in profile_module._READ
          and old_id not in profile_module._WATCHED)
    if again.providerType() == "memory":  # its features are not in the XML of a project
        again.dataProvider().deleteAttributes(list(range(again.fields().count())))
        again.dataProvider().addAttributes([string_field("name"), string_field("category"), string_field("state")])
        again.updateFields()
        features = []
        for number in range(40):
            feature = QgsFeature(again.fields())
            feature["name"], feature["category"] = f"Fort {number}", "other"
            features.append(feature)
        again.dataProvider().addFeatures(features)
    layer = again
    fields, _whole, count = told()
    check(f"{label}: read again once added again", count > 0, count)
    check(f"{label}: and watched again", again.id() in profile_module._WATCHED)
    project.removeMapLayer(again.id())


def play_outside(driver, project, profile_module, reads):
    """Another program (GDAL here) changes a value: QGIS says nothing, the file does."""
    from osgeo import ogr
    suffix = "gpkg" if driver == "GPKG" else "shp"
    path, options = str(WORK / f"outside.{suffix}"), QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = driver, "outside"
    QgsVectorFileWriter.writeAsVectorFormatV3(memory_layer(), path, project.transformContext(), options)
    layer = QgsVectorLayer(path, "outside", "ogr")
    project.addMapLayer(layer)

    def told():
        before = len(reads)
        fields = {item.name: item for item in profile_module._read_layer(layer, project)[0].fields}
        return fields["kind"].distinct, len(reads) - before
    first = told()
    check(f"{driver}: read once, then kept", first[0] == 4 and first[1] > 0 and told() == (4, 0), first)
    source = ogr.Open(path, 1)
    table = source.GetLayer(0)
    feature = table.GetNextFeature()
    feature.SetField("kind", "keep")
    table.SetFeature(feature)
    feature = table = source = None
    found = told()
    check(f"{driver}: a value changed by another program is read at once", found[0] == 5 and found[1] > 0, found)
    check(f"{driver}: then kept again", told() == (5, 0))
    project.removeMapLayer(layer.id())


def main():
    from filter_mate.adapters.modules import project_profile

    reads = []
    real = project_profile._read_values

    def counted(layer, index, facts):
        reads.append(facts["name"])
        return real(layer, index, facts)

    project_profile._read_values = counted
    project = QgsProject.instance()
    for label, layer in (("memory", memory_layer()), ("GeoPackage", geopackage_layer())):
        try:
            play(label, layer, project, project_profile, reads)
        except Exception:
            traceback.print_exc()
            check(f"{label}: played to the end", False)
    for driver in ("GPKG", "ESRI Shapefile"):
        try:
            play_outside(driver, project, project_profile, reads)
        except Exception:
            traceback.print_exc()
            check(f"{driver}, outside: played to the end", False)


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    print("QGIS " + Qgis.QGIS_VERSION, flush=True)
    try:
        main()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
