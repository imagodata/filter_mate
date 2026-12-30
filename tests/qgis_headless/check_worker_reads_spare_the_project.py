# -*- coding: utf-8 -*-
"""The features a worker reads, while the main thread adds and removes layers (2026-12-30).

Since QGIS 4.4 all that reads a layer (QgsVectorLayerFeatureSource) takes the variables of the project, which the main
thread throws away each time a layer is added or removed: QGIS crashed when both did so at once, whatever the layer
read. A worker reads through ``layer_facts.layer_features`` and takes the variables through ``layer_context``: what the
main thread makes. Run inside a qgis/qgis image:

    docker run --rm -v "$PWD":/src:ro qgis/qgis:4.4 python3 /src/tests/qgis_headless/check_worker_reads_spare_the_project.py

``READS=direct`` reads with ``layer.getFeatures()`` in the worker, as before: QGIS 4.4 dies. ``READS=processing`` runs a
selection by location of QGIS there, which reads layers by itself: not covered. Prints PASS lines, or dies.
"""
import faulthandler
import os
import sys
import tempfile
import threading
import time

faulthandler.enable()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransformContext, QgsFeature, QgsFeatureRequest,
    QgsField, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorFileWriter, QgsVectorLayer,
    QgsVectorLayerJoinInfo,
)
from qgis.PyQt.QtCore import QCoreApplication  # noqa: E402

READS = os.environ.get("READS", "")
SECONDS = float(os.environ.get("SECONDS", "20"))
FAILED = []


def check(said, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'} {said}{f' :: {detail}' if detail else ''}", flush=True)
    if not ok:
        FAILED.append(said)


def points(name, count, project=None):
    layer = QgsVectorLayer("Point?crs=EPSG:2154&field=a:integer&field=name:string", name, "memory")
    features = []
    for index in range(count):
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(700000 + index, 6600000 + index)))
        feature.setAttributes([index, f"n{index % 7}"])
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    if project is not None:
        project.addMapLayer(layer)
    return layer


def in_a_worker(function):
    """``function()`` in a thread, while the main one turns its loop as QGIS does."""
    outcome = {}

    def run():
        try:
            outcome["result"] = function()
        except BaseException as error:  # noqa: B902 - handed back below
            outcome["error"] = error

    thread = threading.Thread(target=run)
    thread.start()
    while thread.is_alive():
        QCoreApplication.processEvents()
        time.sleep(0.0005)
    if "error" in outcome:
        raise outcome["error"]
    return outcome["result"]


def same_features(folder):
    from filter_mate.filtermate_core.domain.layer_facts import layer_features
    project = QgsProject.instance()
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", "points"
    path = os.path.join(folder, "points.gpkg")
    QgsVectorFileWriter.writeAsVectorFormatV3(points("points", 500), path, QgsCoordinateTransformContext(), options)
    file = project.addMapLayer(QgsVectorLayer(f"{path}|layername=points", "file", "ogr"))
    file.setSubsetString('"a" > 20')
    towns = project.addMapLayer(QgsVectorLayer(f"{path}|layername=points", "towns", "ogr"))
    join = QgsVectorLayerJoinInfo()
    join.setJoinLayer(towns)
    join.setJoinFieldName("a")
    join.setTargetFieldName("a")
    join.setPrefix("town_")
    file.addJoin(join)
    file.addExpressionField('"a" * 2', QgsField("double", file.fields().field("a").type()))

    def requests():
        rectangle = QgsRectangle(700050, 6600050, 700090, 6600090)
        return {
            "none": None, "every feature": QgsFeatureRequest(),
            "ids": QgsFeatureRequest().setFilterFids([30, 60, 90]).setNoAttributes(),
            "an expression": QgsFeatureRequest().setFilterExpression("\"name\" = 'n3' and \"town_name\" = 'n3'"),
            "a rectangle, another CRS": QgsFeatureRequest().setDestinationCrs(
                QgsCoordinateReferenceSystem("EPSG:4326"), QgsCoordinateTransformContext()),
            "a rectangle": QgsFeatureRequest().setFilterRect(rectangle).setLimit(10),
        }

    def read(features):
        return [(f.id(), [str(value) for value in f.attributes()], f.geometry().asWkt(4)) for f in features]

    for name in requests():
        here = read(layer_features(file, requests()[name]))
        there = in_a_worker(lambda: read(layer_features(file, requests()[name])))
        check(f"a worker reads the same features: {name}", here and here == there, f"{len(here)} and {len(there)}")
    # given up: the next reading, and the saving of the file, are not held back
    first = in_a_worker(lambda: next(iter(layer_features(file))).id())
    check("a worker takes one feature and leaves the rest", first == next(file.getFeatures()).id())
    return file


def reads_while_layers_come_and_go(file):
    from filter_mate.adapters.backends.source_refusal import layer_context
    from filter_mate.filtermate_core.domain.layer_facts import layer_features
    project, done, count = QgsProject.instance(), threading.Event(), {"reads": 0, "changes": 0, "features": 0}

    def direct(layer, request=None):
        return layer.getFeatures(*([request] if request is not None else []))

    def select(own):
        from qgis import processing
        from filter_mate.infrastructure.utils.processing_context import worker_processing_context
        processing.run("native:selectbylocation", {
            "INPUT": own, "PREDICATE": [0], "INTERSECT": own, "METHOD": 0}, context=worker_processing_context())
        return own.selectedFeatureCount()

    def work():
        own = points("own", 50)  # the worker's: no layer of the project
        read = direct if READS == "direct" else layer_features
        while not done.is_set():
            if READS == "processing":
                count["features"] += select(own)
            else:
                count["features"] += sum(1 for _ in read(own))
                count["features"] += sum(1 for _ in read(file, QgsFeatureRequest().setNoAttributes().setLimit(5)))
                if READS != "direct":
                    assert layer_context(file).variable("layer_name") == "file"
            count["reads"] += 1

    thread = threading.Thread(target=work)
    end = time.time() + SECONDS
    thread.start()
    while time.time() < end and thread.is_alive():
        for _ in range(20):
            layer = points("comes and goes", 1, project)
            project.removeMapLayer(layer.id())
            count["changes"] += 1
        QCoreApplication.processEvents()
    done.set()
    while thread.is_alive():
        QCoreApplication.processEvents()
    check("a worker reads while layers come and go", count["reads"] > 50 and count["changes"] > 500, str(count))


def main():
    with tempfile.TemporaryDirectory() as folder:
        file = same_features(folder)
        reads_while_layers_come_and_go(file)
        QgsProject.instance().clear()
    return not FAILED


if __name__ == "__main__":
    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    plugins = tempfile.mkdtemp()
    os.symlink(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
               os.path.join(plugins, "filter_mate"))
    sys.path.insert(0, plugins)
    sys.path.insert(0, "/usr/share/qgis/python/plugins")
    app = QgsApplication([], False)
    app.initQgis()
    if READS == "processing":
        from processing.core.Processing import Processing
        Processing.initialize()
    ok = main()
    sys.stdout.flush()
    os._exit(0 if ok else 1)  # what is left of QGIS is not the matter
