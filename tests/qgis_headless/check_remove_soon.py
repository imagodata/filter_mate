"""Layers removed from the project one right after the other, and the tasks of FilterMate that follow each other so.

Same harness as check_layer_batch_removal.py (run by QGIS with --code, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

29/12/2026: « Remove Layer » of QGIS on several selected layers killed it. It removes them one by one, the second while
FilterMate still unregisters the first: that layer is kept for the running task, and what kept it was held by the task
alone. The task of the second removal took the place of the first in the plugin, Python dropped the first, and the layer
was deleted under QGIS, in the middle of its removal.

Two layers stay in the project, and one of them is current in QGIS and in FilterMate, or the last one removed, as a click
then Ctrl and a click leave it. When the first one removed is current, or one layer alone is left, FilterMate shows a
layer again and folds its group boxes, for which QGIS processes events: the first task has its end told before the second
removal, by luck.

The same day: the layers removed in one turn of the event loop have one task, no longer one each. A layer is kept only
when it leaves while a task works or has not been told its end: « after » and « during » say so. In « id », « object »,
« tables » and « soon » no task runs yet: QGIS deletes each layer at once, and one task forgets them all. « turn » is a
witness: it passed before any of these corrections.

With one task for all of them, the crash itself no longer has a way through this recipe: without any hold of the tasks,
QGIS lives, and « during », « kind », « deferred » and « exports » fail. The unit test that keeps that way is
test_a_task_the_next_one_replaces_still_keeps_its_layer (tests/unit/core/services/test_layers_outlive_running_tasks.py).

Each scene of removals is played three times and writes a NOTE before each: when QGIS dies, the last one of checks.log
names it. FM_SCENES=name,name plays only those. After each scene:

- the layers left the project, are deleted, and each was deleted on the main thread;
- FilterMate has forgotten all of them, not only the last one, still knows the two layers left, and shows one of them.

Then:

- « many »: 30 and 100 layers from the Layers panel hold the interface less than HOLD seconds at once, the median of
  three turns, and never HOLD_ONCE (4.5 s for 100 layers with one task each); the dock is not reloaded, nor config.json
  written, once per layer;
- « turning »: the layer the dock is turning to leaves meanwhile (folding a group box processes events): the dock, its
  widgets disconnected by the removal, shows a layer of the project in the end, and still hears the next ones;
- « back »: a layer back under its id while its removal lasts is registered in the end, another object read again (a turn
  of the agent undone) or the same one, taken from the project and given back;
- « slow »: a layer QGIS is still removing when its task ends (a slot of another extension runs the event loop) is not
  taken for one that is back: it stayed known for good;
- « canceled »: the layers of a removal canceled in the task list of QGIS are forgotten all the same, by no other task;
- « marked »: a scratch layer of FilterMate removed costs no task and no reload of the dock;
- « kind », « deferred », « exports »: a task that takes the place of another in the plugin, with no layer to keep, does
  not cost the other its end: the rasters turned off during a removal, two removals before the dock is ready, two exports
  waiting for a thread (the first wrote no file and said nothing);
- « unload »: a layer removed after the unload lives as long as the work of the task the plugin left behind.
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
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer,
    QgsReadWriteContext, QgsSettings, QgsTask, QgsVectorLayer,
)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QItemSelectionModel, QObject, QSettings, Qt, QThreadPool, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtXml import QDomDocument
import qgis.utils

faulthandler.enable()
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
ONLY = [name for name in os.environ.get("FM_SCENES", "").split(",") if name]
START = time.monotonic()
# The longest the interface may be held at once, whatever the number of layers removed: the median of three turns, and any
# of them. QGIS alone takes 110 to 173 ms of it to remove 100 layers; the whole was measured up to 247 ms (30/12/2026).
HOLD, HOLD_ONCE = 0.25, 0.5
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


def raster(name):
    from osgeo import gdal
    path = str(WORK / f"{name}.tif")
    data = gdal.GetDriverByName("GTiff").Create(path, 4, 4, 1, gdal.GDT_Float32)
    data.SetGeoTransform((650000, 20, 0, 6860000, 0, -20))
    data.SetProjection(QgsCoordinateReferenceSystem("EPSG:2154").toWkt())
    data = None  # written
    return QgsRasterLayer(path, name)


class Barrier:
    """Holds the worker of the next removal in run() until ``opened``; ``left``: the run() of a removal is over; ``runs``:
    the removal tasks that ran."""

    def __init__(self, task_class):
        self.holds, self.entered, self.opened, self.left = False, threading.Event(), threading.Event(), threading.Event()
        self.runs = 0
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
                    self.runs += 1
                    self.left.set()

        task_class.manage_project_layers, task_class.run = held_manage, noted_run

    def reset(self, holds=False):
        for event in (self.entered, self.opened, self.left):
            event.clear()
        self.holds, self.runs = holds, 0


class Work:
    """What the removals cost on the main thread: ``held``, the longest time between two ticks of a 5 ms timer;
    ``reloads`` of the dock; ``writes`` of config.json."""

    def __init__(self, dock):
        self.held = self.reloads = self.writes = 0
        self.last, self.timer = time.perf_counter(), QTimer()
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        reload, replace = type(dock).get_project_layers_from_app, os.replace

        def counted_reload(*args, **kwargs):
            self.reloads += 1
            return reload(*args, **kwargs)

        def counted_replace(source, target, *args, **kwargs):
            self.writes += str(target).endswith("config.json")
            return replace(source, target, *args, **kwargs)

        type(dock).get_project_layers_from_app, os.replace = counted_reload, counted_replace

    def tick(self):
        now = time.perf_counter()
        self.held, self.last = max(self.held, now - self.last), now

    def start(self):
        self.last = time.perf_counter()
        self.timer.start(5)
        self.held = self.reloads = self.writes = 0


def layers_panel(layers, selected=lambda: None):
    """A click on the first layer, Ctrl and a click on the others, ``selected()``, « Remove Layer » of QGIS."""
    view = qgis.utils.iface.layerTreeView()
    flags = QItemSelectionModel.SelectionFlag
    for _attempt in range(10):  # FilterMate may still put the layer it followed before back in the panel
        for layer in layers:  # the last one is the current layer
            view.selectionModel().setCurrentIndex(
                view.node2index(project.layerTreeRoot().findLayer(layer.id())),
                flags.Rows | (flags.ClearAndSelect if layer is layers[0] else flags.Select))
        QTest.qWait(500)
        names = {node.name() for node in view.selectedNodes()}
        if names == {layer.name() for layer in layers}:
            break
    else:
        require("the layers are selected in the Layers panel", False, names)
    selected()
    qgis.utils.iface.mainWindow().findChild(QObject, "mActionRemoveLayer").trigger()


def scenes(app, barrier, at_once, lived):
    """{key: (what is said of it, how the layers are removed, how many, their kind, known by FilterMate first)}

    ``at_once``: for each turn, whether the layers were deleted by their removal and one task alone forgets them;
    ``lived``: whether the layer removed during a task lived until its end."""

    def by_id(layers):
        for layer_id in [layer.id() for layer in layers]:
            project.removeMapLayer(layer_id)
        at_once.append(all(sip.isdeleted(layer) for layer in layers))

    def by_object(layers):
        for layer in layers:
            project.removeMapLayer(layer)
        at_once.append(all(sip.isdeleted(layer) for layer in layers))

    def first_at_work(layers):
        project.removeMapLayer(layers[0].id())
        require("the first removal is at work", until(barrier.entered.is_set, 20))

    def second(layers):
        project.removeMapLayer(layers[1].id())
        gc.collect()
        lived.append(not sip.isdeleted(layers[1]))

    def a_turn_between(layers):
        for layer_id in [layer.id() for layer in layers]:
            project.removeMapLayer(layer_id)
            QCoreApplication.processEvents()

    def after_the_work(layers):
        """The run() of the first removal is over, and the main thread, busy, has not heard of it."""
        first_at_work(layers)
        barrier.opened.set()
        require("the first removal ended its work", barrier.left.wait(20))
        time.sleep(0.2)
        second(layers)

    def during_the_work(layers):
        """The worker of the first removal is held in run() from before the second one until after it."""
        first_at_work(layers)
        second(layers)
        barrier.opened.set()
        barrier.left.wait(20)
        time.sleep(0.2)

    return {
        "panel": ("three layers, from the Layers panel", layers_panel, 3, points, True),
        "pair": ("two layers, from the Layers panel", layers_panel, 2, points, True),
        "id": ("one by one, by identifier", by_id, 2, points, True),
        "object": ("one by one, by object", by_object, 2, points, True),
        "turn": ("a witness, one by one, a turn of the event loop between", a_turn_between, 2, points, True),
        "after": ("the second once the first ended its work", after_the_work, 2, points, True),
        "during": ("the second during the work of the first", during_the_work, 2, points, True),
        "tables": ("two tables without geometry", by_id, 2, table, False),
        "soon": ("right after they were added", by_id, 2, points, False),
    }


def shown(app):
    """The layer the dock shows, when it is one of the project."""
    layer = app.dockwidget.current_layer
    return layer if layer is not None and not sip.isdeleted(layer) and project.mapLayer(layer.id()) is layer else None


def play(app, barrier, idle):
    (base,) = project.mapLayersByName("Base")
    left = set(project.mapLayers())
    at_once, lived = [], []
    for key, (label, remove, count, kind, known) in scenes(app, barrier, at_once, lived).items():
        if ONLY and key not in ONLY:
            continue
        del at_once[:], lived[:]
        gone, alive, elsewhere, kept, shows = True, [], [], [], []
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
            barrier.reset(holds=key in ("after", "during"))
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
            shows.append(until(lambda: shown(app) is not None, 5))
            if at_once:
                at_once[-1] = (at_once[-1], barrier.runs)
        check(f"{label}: QGIS lives, the layers left the project, and only they", gone, project.mapLayers())
        check(f"{label}: every layer is deleted, on the main thread", not alive and not elsewhere, (alive, elsewhere))
        check(f"{label}: FilterMate forgets every one of them", not kept, kept)
        check(f"{label}: the dock shows a layer of the project", all(shows), shows)
        if at_once:
            check(f"{label}: QGIS deletes each at once, and one task forgets them all", at_once == [(True, 1)] * 3, at_once)
        if lived:
            check(f"{label}: the second layer lives until the end of the first removal", lived == [True] * 3, lived)


def known(app, idle, *layers):
    """Put ``layers`` in the project, and wait until FilterMate knows them. Returns their ids."""
    ids = [layer.id() for layer in layers]
    project.addMapLayers(layers)
    require(f"FilterMate knows « {layers[0].name()} »", until(lambda: set(ids) <= set(app.PROJECT_LAYERS) and idle(), 90))
    QTest.qWait(500)
    return ids


def many(app, barrier, idle):
    (base,) = project.mapLayersByName("Base")
    work = Work(app.dockwidget)
    for count in (30, 100):
        measured, kept = [], []
        for turn in range(1, 4):
            layers = [points(f"many {count} {turn}.{number}") for number in range(count)]
            ids = known(app, idle, *layers)
            QTest.qWait(1000)
            qgis.utils.iface.setActiveLayer(base)
            app.dockwidget.comboBox_filtering_current_layer.setLayer(base)
            QTest.qWait(500)
            layers_panel(layers, work.start)
            until(lambda: not set(ids) & set(app.PROJECT_LAYERS) and idle(), 20)
            QTest.qWait(1000)
            work.timer.stop()
            kept += set(ids) & set(app.PROJECT_LAYERS)
            kept += [number for number, layer in enumerate(layers) if not sip.isdeleted(layer)]
            measured.append((round(1000 * work.held), work.reloads, work.writes))
        log(f"NOTE {count} layers, three turns: (longest hold in ms, reloads of the dock, writes of config.json) {measured}")
        check(f"{count} layers from the Layers panel: all of them deleted and forgotten", not kept, len(kept))
        holds = sorted(held for held, _reloads, _writes in measured)
        check(f"{count} layers from the Layers panel: the interface is held less than {1000 * HOLD:.0f} ms at once, "
              f"{1000 * HOLD_ONCE:.0f} at worst", holds[1] < 1000 * HOLD and holds[-1] < 1000 * HOLD_ONCE, measured)
        check(f"{count} layers from the Layers panel: a few reloads of the dock and writes of config.json, not one a layer",
              all(0 < reloads <= 4 and writes <= 16 for _held, reloads, writes in measured), measured)


def turning(app, barrier, idle):
    (base,) = project.mapLayersByName("Base")
    dock, combo, leaving = type(app.dockwidget), app.dockwidget.comboBox_filtering_current_layer, []
    fold = dock.exploring_groupbox_init

    def fold_while_layers_leave(*args, **kwargs):
        while leaving:
            project.removeMapLayer(leaving.pop())
        QTest.qWait(400)
        return fold(*args, **kwargs)

    for alone in (False, True):
        ids = known(app, idle, points("another"), points("turned to"))
        combo.setLayer(base)
        QTest.qWait(700)
        leaving += ids[alone:]
        dock.exploring_groupbox_init = fold_while_layers_leave
        combo.setLayer(project.mapLayer(ids[1]))
        until(lambda: not leaving, 5)
        dock.exploring_groupbox_init = fold
        until(lambda: shown(app) is not None and not set(ids[alone:]) & set(app.PROJECT_LAYERS) and idle(), 10)
        check(f"the layer the dock turns to leaves{' alone' if alone else ' with another'}: forgotten, a layer of the "
              "project is shown", shown(app) is not None and not set(ids[alone:]) & set(app.PROJECT_LAYERS),
              list(app.PROJECT_LAYERS))
        following = next(layer for layer in project.mapLayers().values() if layer is not shown(app))
        combo.setLayer(following)
        check(f"the layer the dock turns to leaves{' alone' if alone else ' with another'}: the dock hears the next choice",
              until(lambda: shown(app) is following, 5), shown(app))
    project.removeMapLayer(ids[0])
    until(lambda: ids[0] not in app.PROJECT_LAYERS and idle(), 10)


def back(app, barrier, idle):
    layer_id, other_id, taken_id = known(app, idle, points("back"), points("not back"), points("taken"))
    # none of them current: the dock would process events between two removals, and each would have its own task
    app.dockwidget.comboBox_filtering_current_layer.setLayer(project.mapLayersByName("Base")[0])
    QTest.qWait(700)
    kept = QDomDocument()
    kept.appendChild(kept.createElement("maplayer"))
    project.mapLayer(layer_id).writeLayerXml(kept.documentElement(), kept, QgsReadWriteContext())
    barrier.reset(holds=True)
    project.removeMapLayer(layer_id)
    project.removeMapLayer(other_id)
    taken = project.takeMapLayer(project.mapLayer(taken_id))
    require("the removal is at work", until(barrier.entered.is_set, 20))
    project.readLayer(kept.documentElement())
    project.addMapLayer(taken)
    require("both layers are back under their ids",
            until(lambda: project.mapLayer(layer_id) is not None and project.mapLayer(taken_id) is taken, 5))
    QTest.qWait(2000)  # the addition is over, and found the layer still registered
    barrier.opened.set()
    until(lambda: other_id not in app.PROJECT_LAYERS, 10)
    until(lambda: {layer_id, taken_id} <= set(app.PROJECT_LAYERS) and idle(), 5)
    QTest.qWait(1000)
    check("a layer back under its id during its removal is registered, the other forgotten",
          layer_id in app.PROJECT_LAYERS and other_id not in app.PROJECT_LAYERS, list(app.PROJECT_LAYERS))
    check("a layer taken from the project and given back during its removal is registered, one task for the three",
          taken_id in app.PROJECT_LAYERS and barrier.runs == 1, (list(app.PROJECT_LAYERS), barrier.runs))
    taken = None
    for back_id in (layer_id, taken_id):
        project.removeMapLayer(back_id)
    until(lambda: not {layer_id, taken_id} & set(app.PROJECT_LAYERS) and idle())


def slow(app, barrier, idle):
    (base,) = project.mapLayersByName("Base")
    for current in (False, True):
        (layer_id,) = known(app, idle, points("slow"))
        app.dockwidget.comboBox_filtering_current_layer.setLayer(project.mapLayer(layer_id) if current else base)
        QTest.qWait(700)
        barrier.reset()
        ended = []

        def last(_layer_id):
            QTest.qWait(2500)
            ended.append((barrier.runs, project.mapLayer(layer_id) is not None))

        project.layerWillBeRemoved[str].connect(last)
        project.removeMapLayer(layer_id)
        project.layerWillBeRemoved[str].disconnect(last)
        QTest.qWait(1500)  # an addition would have started
        until(idle, 10)
        QTest.qWait(500)
        what = f"a layer QGIS is still removing when its task ends{', the current one' if current else ''}"
        check(f"{what}: forgotten once removed", ended and project.mapLayer(layer_id) is None
              and layer_id not in app.PROJECT_LAYERS and layer_id not in app.dockwidget.PROJECT_LAYERS,
              (ended, list(app.PROJECT_LAYERS)))
        check(f"{what}: the dock shows a layer of the project", until(lambda: shown(app) is not None, 5),
              list(app.PROJECT_LAYERS))
        log(f"NOTE {what}: (tasks that ran during its removal, still in the project) {ended}")
        app.PROJECT_LAYERS.pop(layer_id, None)  # not in the way of the next one


def canceled(app, barrier, idle):
    (base,) = project.mapLayersByName("Base")
    for over in (False, True):
        ids = known(app, idle, *(points(f"canceled {number}") for number in range(5)))
        app.dockwidget.comboBox_filtering_current_layer.setLayer(base)
        QTest.qWait(700)
        barrier.reset(holds=True)
        for layer_id in ids:
            project.removeMapLayer(layer_id)
        require("the removal is at work", until(barrier.entered.is_set, 20))
        (task,) = [task for task in QgsApplication.taskManager().activeTasks()
                   if task.description() == app.tasks_descriptions["remove_layers"]]
        if over:
            barrier.opened.set()
            require("the removal ended its work", barrier.left.wait(20))
            time.sleep(0.2)  # and the main thread, busy, has not heard of it
        task.cancel()
        del task
        barrier.opened.set()
        until(lambda: not set(ids) & set(app.PROJECT_LAYERS) and idle(), 10)
        QTest.qWait(1000)
        left = set(ids) & set(app.PROJECT_LAYERS)
        check(f"a removal of five layers canceled {'once its work was over' if over else 'at work'}: all are forgotten, "
              "by no other task", not left and barrier.runs == 1, (len(left), barrier.runs))
        check(f"a removal of five layers canceled {'once its work was over' if over else 'at work'}: the dock shows a layer",
              shown(app) is not None, list(app.PROJECT_LAYERS))
        for layer_id in left:
            del app.PROJECT_LAYERS[layer_id]


def marked(app, barrier, idle):
    layer = points("scratch")
    layer.setCustomProperty("filterMate/internal_temp", True)
    project.addMapLayer(layer, False)
    QTest.qWait(1500)
    barrier.reset()
    work = Work(app.dockwidget)
    work.start()
    project.removeMapLayer(layer.id())
    QTest.qWait(1500)
    work.timer.stop()
    check("a scratch layer of FilterMate removed: no task, no reload of the dock", (barrier.runs, work.reloads) == (0, 0),
          (barrier.runs, work.reloads))


def kind(app, barrier, idle):
    from filter_mate.adapters.agent.plugin_settings import apply_values
    removed_id, raster_id = known(app, idle, points("removed"), raster("heights"))
    # Not the raster next: its panel, built during a removal, keeps the layer that leaves in its list of terrain models,
    # and QGIS dies at a later removal. A defect of its own, there before (29/12/2026).
    app.dockwidget.comboBox_filtering_current_layer.setLayer(project.mapLayersByName("Base")[0])
    QTest.qWait(700)
    barrier.reset(holds=True)
    project.removeMapLayer(removed_id)
    require("the removal is at work", until(barrier.entered.is_set, 20))
    apply_values({"APP.OPTIONS.RASTER.enabled": False})  # the task of the raster takes the place of the first
    require("the raster is unregistered meanwhile", until(barrier.left.is_set, 20))
    gc.collect()
    barrier.opened.set()
    until(lambda: barrier.runs == 2 and idle(), 10)
    QTest.qWait(1500)
    check("the rasters turned off during a removal: both layers are forgotten, the raster stays in the project",
          not {removed_id, raster_id} & set(app.PROJECT_LAYERS) and project.mapLayer(raster_id), list(app.PROJECT_LAYERS))
    apply_values({"APP.OPTIONS.RASTER.enabled": True})
    until(lambda: raster_id in app.PROJECT_LAYERS and idle(), 10)
    project.removeMapLayer(raster_id)
    until(lambda: raster_id not in app.PROJECT_LAYERS and idle(), 10)


def deferred(app, barrier, idle):
    ids = known(app, idle, *(points(f"deferred {number}") for number in range(3)))
    app.dockwidget.widgets_initialized = False
    for layer_id in ids:
        project.removeMapLayer(layer_id)
        QCoreApplication.processEvents()
    app.dockwidget.widgets_initialized = True
    until(lambda: not set(ids) & set(app.PROJECT_LAYERS) and idle(), 10)
    check("layers removed before the dock is ready are all forgotten", not set(ids) & set(app.PROJECT_LAYERS),
          list(app.PROJECT_LAYERS))


def exports(app, barrier, idle):
    """Two clicks on Export, the choices changed between, while other tasks keep every thread of QGIS: both wait."""
    dock, bar = app.dockwidget, qgis.utils.iface.messageBar()
    (base,) = project.mapLayersByName("Base")
    before = dock.project_props["EXPORTING"]

    def told():
        return [item.text() for item in bar.items() if item.text().startswith("Export task")]

    bar.clearWidgets()
    opened = threading.Event()
    others = [QgsTask.fromFunction(f"other {number}", lambda _task: opened.wait(60))
              for number in range(QThreadPool.globalInstance().maxThreadCount() + 1)]
    for other in others:  # the manager is not kept in a variable: its Python object would hold every task it was given
        QgsApplication.taskManager().addTask(other)
    folders = [WORK / f"export {number}" for number in (1, 2)]
    for folder in folders:
        folder.mkdir()
        dock.project_props["EXPORTING"] = dict(
            before, HAS_LAYERS_TO_EXPORT=True, LAYERS_TO_EXPORT=[base.id()], HAS_DATATYPE_TO_EXPORT=True,
            DATATYPE_TO_EXPORT="GeoJSON", HAS_OUTPUT_FOLDER_TO_EXPORT=True, OUTPUT_FOLDER_TO_EXPORT=str(folder))
        app.manage_task("export")
    QTest.qWait(500)
    waited = app.appTasks["export"].status() == QgsTask.TaskStatus.Queued
    gc.collect()  # as Python does by itself, sooner or later
    opened.set()
    until(lambda: len(told()) == 2 and idle(), 10)
    dock.project_props["EXPORTING"] = before
    written = [[file.name for file in folder.iterdir()] for folder in folders]
    check("two exports launched one after the other wait for a thread: both write their file", waited and all(written),
          (waited, written))
    check("two exports launched one after the other: both say their end", len(told()) == 2, told())


def unload(app, barrier, idle):
    elsewhere = []
    layers = [points("before the unload"), points("after the unload")]
    layers[1].willBeDeleted.connect(
        lambda: elsewhere.append(1) if threading.current_thread() is not threading.main_thread() else None,
        Qt.ConnectionType.DirectConnection)
    ids = known(app, idle, *layers)
    barrier.reset(holds=True)
    project.removeMapLayer(ids[0])
    require("the removal is at work", until(barrier.entered.is_set, 20))
    require("the plugin is unloaded", qgis.utils.unloadPlugin("filter_mate"))
    QTest.qWait(300)
    project.removeMapLayer(ids[1])
    gc.collect()
    QTest.qWait(300)
    check("a layer removed after the unload lives as long as the work of a task",
          project.mapLayer(ids[1]) is None and not sip.isdeleted(layers[1]))
    barrier.opened.set()
    until(lambda: sip.isdeleted(layers[1]), 10)
    check("a layer removed after the unload is deleted in the end, on the main thread",
          sip.isdeleted(layers[1]) and not elsewhere, elsewhere)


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

    def idle():
        return not app._pending_add_layers_tasks and not [
            task for task in QgsApplication.taskManager().activeTasks() if task.description() in own]

    play(app, barrier, idle)
    for scene in (many, turning, back, slow, canceled, marked, kind, deferred, exports, unload):
        if not ONLY or scene.__name__ in ONLY:
            log(f"NOTE {scene.__name__}")
            scene(app, barrier, idle)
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
