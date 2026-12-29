"""Layers removed from the project one right after the other, in the complete plugin.

Same harness as check_layer_batch_removal.py (run by QGIS with --code, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

29/12/2026: « Remove Layer » of QGIS on several selected layers killed it. It removes them one by one, the second while
FilterMate still unregisters the first: that layer is kept for the running task, and what kept it was held by the task
alone. The task of the second removal took the place of the first in the plugin, Python dropped the first, and the layer
was deleted under QGIS, in the middle of its removal.

Two layers stay in the project, and one of them is current in QGIS and in FilterMate, or the last one removed, as a click
then Ctrl and a click leave it. When the first one removed is current, or one layer alone is left, FilterMate shows a
layer again and folds its group boxes, for which QGIS processes events: the first task has its end told before the second
removal, by luck.

Each scene is played three times and writes a NOTE before each: when QGIS dies, the last one of checks.log names it.
FM_SCENES=name,name plays only those. After each scene:

- the layers left the project, are deleted, and each was deleted on the main thread;
- FilterMate has forgotten all of them, not only the last one, and still knows the two layers left.
"""
import faulthandler
import gc
import json
import os
from pathlib import Path
import sys
import threading
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsSettings,
    QgsVectorLayer,
)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QItemSelectionModel, QObject, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
ONLY = [name for name in os.environ.get("FM_SCENES", "").split(",") if name]
START = time.monotonic()
project = QgsProject.instance()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "layers removed one right after the other",
              "results": RESULTS, "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def log(line):
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")


def check(label, condition, detail=""):
    RESULTS.append({"label": label, "passed": bool(condition), "detail": str(detail)[:800]})
    log(f"{'PASS' if condition else 'FAIL'} {label}" + (f": {str(detail)[:800]}" if not condition else ""))
    save_report()
    return bool(condition)


def require(label, condition, detail=""):
    if not check(label, condition, detail):
        raise RuntimeError(label)


def exception(kind, value, tb, *_args, **_kwargs):
    ERRORS.append("".join(traceback.format_exception(kind, value, tb)))
    save_report()


def until(condition, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        QTest.qWait(50)
    return False


def points(name):
    layer = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=name:string(30)", name, "memory")
    item = QgsFeature(layer.fields())
    item.setAttributes([1, name])
    item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000, 6860000)))
    layer.dataProvider().addFeatures([item])
    layer.updateExtents()
    return layer


def table(name):
    layer = QgsVectorLayer("None?field=code:string(5)&field=nom:string(20)", name, "memory")
    item = QgsFeature(layer.fields())
    item.setAttributes(["1", name])
    layer.dataProvider().addFeatures([item])
    return layer


class Barrier:
    """Holds the worker of the next removal in run() until ``opened``; ``left``: the run() of a removal is over."""

    def __init__(self, task_class):
        self.holds, self.entered, self.opened, self.left = False, threading.Event(), threading.Event(), threading.Event()
        manage, run = task_class.manage_project_layers, task_class.run

        def held_manage(task):
            if self.holds and task.task_action == "remove_layers":
                self.holds = False
                self.entered.set()
                if not self.opened.wait(30):
                    raise TimeoutError("the main thread did not open the barrier")
            return manage(task)

        def noted_run(task):
            try:
                return run(task)
            finally:
                if task.task_action == "remove_layers":
                    self.left.set()

        task_class.manage_project_layers, task_class.run = held_manage, noted_run

    def reset(self, holds=False):
        for event in (self.entered, self.opened, self.left):
            event.clear()
        self.holds = holds


def scenes(app, barrier):
    """{key: (what is said of it, how the layers are removed, how many, their kind, known by FilterMate first)}"""

    def by_id(layers):
        for layer_id in [layer.id() for layer in layers]:
            project.removeMapLayer(layer_id)

    def by_object(layers):
        for layer in layers:
            project.removeMapLayer(layer)

    def a_turn_between(layers):
        for layer_id in [layer.id() for layer in layers]:
            project.removeMapLayer(layer_id)
            QCoreApplication.processEvents()

    def after_the_work(layers):
        """The run() of the first removal is over, and the main thread, busy, has not heard of it."""
        project.removeMapLayer(layers[0].id())
        require("the first removal ended its work", barrier.left.wait(20))
        time.sleep(0.2)
        project.removeMapLayer(layers[1].id())

    def during_the_work(layers):
        """The worker of the first removal is held in run() from before the second one until after it."""
        project.removeMapLayer(layers[0].id())
        require("the first removal is at work", barrier.entered.wait(20))
        project.removeMapLayer(layers[1].id())
        gc.collect()
        check("the layer removed meanwhile lives as long as the work of the first removal", not sip.isdeleted(layers[1]))
        barrier.opened.set()
        barrier.left.wait(20)
        time.sleep(0.2)

    def layers_panel(layers):
        """A click on the first layer, Ctrl and a click on the others, « Remove Layer » of QGIS."""
        view = qgis.utils.iface.layerTreeView()
        flags = QItemSelectionModel.SelectionFlag
        for _attempt in range(10):  # FilterMate may still put the layer it followed before back in the panel
            for layer in layers:  # the last one is the current layer
                view.selectionModel().setCurrentIndex(
                    view.node2index(project.layerTreeRoot().findLayer(layer.id())),
                    flags.Rows | (flags.ClearAndSelect if layer is layers[0] else flags.Select))
            QTest.qWait(500)
            selected = {node.layerId() for node in view.selectedNodes()}
            if selected == {layer.id() for layer in layers}:
                break
        else:
            require("the layers are selected in the Layers panel", False, selected)
        qgis.utils.iface.mainWindow().findChild(QObject, "mActionRemoveLayer").trigger()

    return {
        "panel": ("three layers, from the Layers panel", layers_panel, 3, points, True),
        "pair": ("two layers, from the Layers panel", layers_panel, 2, points, True),
        "id": ("one by one, by identifier", by_id, 2, points, True),
        "object": ("one by one, by object", by_object, 2, points, True),
        "turn": ("one by one, a turn of the event loop between", a_turn_between, 2, points, True),
        "after": ("the second once the first ended its work", after_the_work, 2, points, True),
        "during": ("the second during the work of the first", during_the_work, 2, points, True),
        "tables": ("two tables without geometry", by_id, 2, table, False),
        "soon": ("right after they were added", by_id, 2, points, False),
    }


def play(app, barrier, idle):
    (base,) = project.mapLayersByName("Base")
    left = set(project.mapLayers())
    for key, (label, remove, count, kind, known) in scenes(app, barrier).items():
        if ONLY and key not in ONLY:
            continue
        gone, alive, elsewhere, kept = True, [], [], []
        for turn in range(1, 4):
            layers = [kind(f"{key} {turn}.{number}") for number in range(1, count + 1)]
            ids = {layer.id() for layer in layers}
            for layer in layers:
                layer.willBeDeleted.connect(
                    lambda: elsewhere.append(turn) if threading.current_thread() is not threading.main_thread() else None,
                    Qt.ConnectionType.DirectConnection)
            project.addMapLayers(layers)
            if known:
                require(f"{label}, turn {turn}: FilterMate knows the layers",
                        until(lambda: ids <= set(app.PROJECT_LAYERS) and idle()), ids - set(app.PROJECT_LAYERS))
                QTest.qWait(300)
            qgis.utils.iface.setActiveLayer(base)
            app.dockwidget.comboBox_filtering_current_layer.setLayer(base)
            QTest.qWait(500 if known else 0)
            barrier.reset(holds=key == "during")
            log(f"NOTE {label}, turn {turn}: QGIS removes {count} layers")
            remove(layers)
            until(lambda: project.count() == len(left) and idle())
            QTest.qWait(300)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            gone = gone and set(project.mapLayers()) == left
            alive += [layer.name() for layer in layers if not sip.isdeleted(layer)]
            until(lambda: set(app.PROJECT_LAYERS) == left, 5)
            if set(app.PROJECT_LAYERS) != left:
                kept.append([entry["infos"]["layer_name"] for entry in app.PROJECT_LAYERS.values()])
        check(f"{label}: QGIS lives, the layers left the project, and only they", gone, project.mapLayers())
        check(f"{label}: every layer is deleted, on the main thread", not alive and not elsewhere, (alive, elsewhere))
        check(f"{label}: FilterMate forgets every one of them", not kept, kept)


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    QgsSettings().setValue("qgis/askToDeleteLayers", False)  # « Remove 2 legend entries? »
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    project.addMapLayers([points("Base"), points("Other")])
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    from filter_mate.core.tasks import LayersManagementEngineTask
    barrier = Barrier(LayersManagementEngineTask)
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized
                                                 and len(plugin.app.PROJECT_LAYERS) == 2, 60))
    QTest.qWait(2500)
    app = plugin.app
    own = set(app.tasks_descriptions.values())
    play(app, barrier, lambda: not app._pending_add_layers_tasks and not [
        task for task in QgsApplication.taskManager().activeTasks() if task.description() in own])
    check("no exception", not ERRORS, ERRORS[:2])


def run():
    try:
        main()
    except Exception:
        exception(*sys.exc_info())
        check("recipe completed", False, ERRORS[-1])
    save_report()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if RESULTS and all(item["passed"] for item in RESULTS) and not ERRORS else 1)


def watchdog():
    check("watchdog", False, "The recipe exceeded eight minutes")
    os._exit(2)


QTimer.singleShot(8 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
