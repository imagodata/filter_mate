# -*- coding: utf-8 -*-
"""The statistics of a point cloud end while FilterMate listens to them: QGIS goes on (2026-12-17).

``QgsPointCloudLayer.statisticsCalculationStateChanged`` hands over an enum that PyQt 5 cannot convert: with a Python
slot connected to it, QGIS 3.44 stopped (an assertion of siplib) and 3.28 raised in place of the call. ``StatisticsWatch``
puts a Qt timer in between. Needs the ``pdal`` command line tool (install_pdal.sh) for a COPC file: the statistics of an
EPT folder may be over before anything listens.

Run inside a qgis/qgis container, from the folder that holds the plugin (``filter_mate``):
    python3 filter_mate/tests/qgis_headless/check_point_cloud_statistics.py
"""
import os
import subprocess  # nosec B404 - the pdal of the container
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from qgis.core import QgsApplication, QgsPointCloudLayer  # noqa: E402

APP = QgsApplication([], True)
APP.initQgis()
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))
import make_fixtures  # noqa: E402
from filter_mate.adapters.qgis.point_cloud_layer_adapter import StatisticsWatch, read_point_cloud_summary  # noqa: E402

FAILURES = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f" : {detail}" if not condition else ""), flush=True)
    if not condition:
        FAILURES.append(name)


def wait(condition, seconds=20.0):
    end = time.time() + seconds
    while time.time() < end and not condition():
        QgsApplication.processEvents()
        time.sleep(0.01)
    return bool(condition())


def main():
    folder = tempfile.mkdtemp()
    cloud = os.path.join(folder, "cloud.copc.laz")
    make_fixtures.make_all(folder)
    subprocess.run(["pdal", "translate", os.path.join(folder, "cloud.las"), cloud, "--writer", "copc"],  # nosec
                   check=True, capture_output=True)
    layer, calls = QgsPointCloudLayer(cloud, "cloud", "copc"), []
    check("the cloud opens", layer.isValid())
    watch = StatisticsWatch(layer, lambda: calls.append([code for code, _count in read_point_cloud_summary(layer).classes]))
    check("told once the statistics are there", wait(lambda: calls and calls[-1] == [2, 5, 6]), calls)
    watch.stop()

    stopped, quiet = QgsPointCloudLayer(cloud, "stopped", "copc"), []
    StatisticsWatch(stopped, lambda: quiet.append(True)).stop()
    wait(lambda: [code for code, _count in read_point_cloud_summary(stopped).classes] == [2, 5, 6])
    wait(lambda: False, 0.3)
    check("a watch stopped is told nothing", not quiet, quiet)

    gone, late = QgsPointCloudLayer(cloud, "gone", "copc"), []
    watch = StatisticsWatch(gone, lambda: late.append(True))
    del gone
    wait(lambda: False, 1.0)
    watch.stop()
    check("a layer gone before its watch: no error", True)
    print(f"{'ALL PASSED' if not FAILURES else str(len(FAILURES)) + ' FAILED'}", flush=True)
    os._exit(1 if FAILURES else 0)


main()
