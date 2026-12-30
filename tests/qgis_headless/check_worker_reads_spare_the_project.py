# -*- coding: utf-8 -*-
"""The features a worker reads, while the main thread adds and removes layers (2026-12-30).

Since QGIS 4.4 all that reads a layer (QgsVectorLayerFeatureSource) takes the variables of the project, which the main
thread throws away each time a layer is added or removed: QGIS crashed when both did so at once, whatever the layer
read. In every version the subset of a memory layer, and the context of an expression, take them too. A worker reads
through ``layer_facts.layer_features``, ``own_reading`` and ``layer_context``: what the main thread makes. Run inside a
qgis/qgis image:

    docker run --rm -v "$PWD":/src:ro qgis/qgis:4.4 \\
        python3 /src/tests/qgis_headless/check_worker_reads_spare_the_project.py

Prints PASS lines, or dies. To see it die: ``READS=direct`` reads with ``layer.getFeatures()`` in the worker, as before
(QGIS 4.4), ``READS=subset`` a memory layer with a subset from a source nobody read on the main thread (every version),
``READS=processing`` runs a selection by location of QGIS there, which reads layers by itself and is not covered.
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
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransformContext, QgsExpressionContextUtils,
    QgsFeature, QgsFeatureRequest, QgsField, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorFileWriter,
    QgsVectorLayer, QgsVectorLayerFeatureSource, QgsVectorLayerJoinInfo,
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


def in_a_worker(function, meanwhile=lambda: time.sleep(0.0005)):
    """``function()`` in a thread, while the main one turns its loop as QGIS does, and ``meanwhile()`` each time."""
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
        meanwhile()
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


def filtered_in_memory():
    """A memory layer of the project with a subset: its features, read by a worker as a filter does."""
    from filter_mate.adapters.backends.source_refusal import own_reading
    from filter_mate.filtermate_core.domain.layer_facts import layer_features
    shops = points("shops", 50, QgsProject.instance())
    QgsExpressionContextUtils.setProjectVariable(QgsProject.instance(), "least", 10)
    shops.setSubsetString('"a" >= @least')
    here = [f.id() for f in shops.getFeatures()]
    there = in_a_worker(lambda: [f.id() for f in layer_features(own_reading(shops))])
    check("a worker reads the features the subset of a memory layer keeps", len(here) == 40 and here == there,
          f"{len(here)} and {len(there)}")
    return shops


def reads_while_layers_come_and_go(file, shops):
    from filter_mate.adapters.backends.source_refusal import layer_context, own_reading
    from filter_mate.filtermate_core.domain.layer_facts import layer_features
    project, end = QgsProject.instance(), time.time() + SECONDS
    count = {"reads": 0, "changes": 0, "features": 0}

    def as_we_do(own):
        yield from layer_features(own)
        yield from layer_features(file, QgsFeatureRequest().setNoAttributes().setLimit(5))
        yield from layer_features(own_reading(shops))
        assert layer_context(file).variable("layer_name") == "file"

    def direct(own):
        yield from own.getFeatures()
        yield from file.getFeatures(QgsFeatureRequest().setNoAttributes().setLimit(5))

    def subset(_own):
        from filter_mate.infrastructure.utils.layer_facts import on_main_thread
        source = on_main_thread(QgsVectorLayerFeatureSource, shops)
        yield from source.getFeatures()

    def processing(own):
        from qgis import processing as tools
        from filter_mate.infrastructure.utils.processing_context import worker_processing_context
        tools.run("native:selectbylocation", {
            "INPUT": own, "PREDICATE": [0], "INTERSECT": own, "METHOD": 0}, context=worker_processing_context())
        yield from own.selectedFeatureIds()

    read = {"direct": direct, "subset": subset, "processing": processing}.get(READS, as_we_do)

    def work():
        own = points("own", 50)  # the worker's: no layer of the project
        while time.time() < end:
            count["features"] += sum(1 for _ in read(own))
            count["reads"] += 1

    def come_and_go():
        for _ in range(20):
            project.removeMapLayer(points("comes and goes", 1, project).id())
            count["changes"] += 1

    in_a_worker(work, come_and_go)
    check("a worker reads while layers come and go", count["reads"] > 50 and count["changes"] > 500, str(count))


def main():
    with tempfile.TemporaryDirectory() as folder:
        file = same_features(folder)
        shops = filtered_in_memory()
        reads_while_layers_come_and_go(file, shops)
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
