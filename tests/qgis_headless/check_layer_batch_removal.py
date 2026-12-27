"""A layer that leaves the project while FilterMate registers its batch costs only itself, in the complete plugin.

Same harness as check_count_distance.py (run by QGIS with --code, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

27/12/2026: the task that registers layers depends on all of them, so QGIS (``QgsTaskManager``) cancels it when one is
removed. A canceled registration gives no result, and nothing started it again when FilterMate already knew other
layers: the rest of the batch stayed unknown until F5. ``check_layer_registration_lifetime.py`` runs the task in a
plain thread, without the task manager, and cannot see it.

The project is open and its layers known. Layers are then added as a user does (``addMapLayers``); a barrier in the
worker holds the registration where the removal must fall, no sleep guesses it. What it holds, nothing asked of the user:

- QGIS cancels the registration of a batch when one of its layers is removed;
- the other layers of the batch end up known, the one removed does not, whether it was being registered, already
  registered or still to come;
- the same when several leave one after the other, when the task had not started, and when it had ended its work but
  not yet handed it over;
- the layers added meanwhile, which wait for the end of the batch, are registered too, also when nothing is left of it
  or when one of those waiting left in its turn;
- the registration starts again only when a layer left: canceled by hand it stops there, and the next layer added is
  registered;
- in a project of which nothing is known yet, an error that lasts is tried eleven times, no more, and F5 tries again.
"""
import faulthandler
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsTask,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, QThreadPool, QTimer
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
START = time.monotonic()
project = QgsProject.instance()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "a layer removed while its batch is registered",
              "results": RESULTS, "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def check(label, condition, detail=""):
    RESULTS.append({"label": label, "passed": bool(condition), "detail": str(detail)[:800]})
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(f"{'PASS' if condition else 'FAIL'} {label}" + (f": {str(detail)[:800]}" if not condition else "")
                     + "\n")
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


class Barrier:
    """Holds the worker of a registration when it reaches the layer named ``at``, until ``open``."""

    def __init__(self, task_class):
        self.tasks = []  # the registrations made since the last batch
        self.failing = False  # every registration raises, as on a file another program holds
        self.at(None)
        add, run, init = task_class.add_project_layer, task_class.run, task_class.__init__
        barrier = self

        def held_add(task, layer):
            if barrier.failing:
                raise sqlite3.OperationalError("database is locked")
            if barrier.name is not None and task.names.get(id(layer)) == barrier.name:
                barrier.name, opened = None, barrier.opened
                barrier.entered.set()
                if not opened.wait(30):
                    raise TimeoutError("the main thread did not open the barrier")
            return add(task, layer)

        def noted_run(task):
            task.started = True
            try:
                return run(task)
            finally:
                barrier.ended.set()

        def noted_init(task, description, action, parameters):
            init(task, description, action, parameters)
            task.names, task.started = {}, False
            if action == "add_layers":
                task.names = {id(layer): layer.name() for layer in parameters["task"]["layers"]}
                barrier.tasks.append(task)

        task_class.add_project_layer, task_class.run, task_class.__init__ = held_add, noted_run, noted_init

    def at(self, name):
        self.entered, self.opened, self.ended = threading.Event(), threading.Event(), threading.Event()
        self.name = name

    def open(self):
        self.opened.set()


def steps(app, barrier):
    own = set(app.tasks_descriptions.values())

    def waiting():
        return len(app._add_layers_queue)  # another list after F5

    def idle():
        return not app._pending_add_layers_tasks and not waiting() and not [
            task for task in QgsApplication.taskManager().activeTasks() if task.description() in own]

    def names():
        """The layers FilterMate knows, by the name they were registered with."""
        return sorted(entry["infos"]["layer_name"] for entry in app.PROJECT_LAYERS.values())

    def start(held, *wanted):
        """Add the layers ``wanted``; the worker waits before the layer ``held``."""
        barrier.tasks.clear()
        barrier.at(held)
        project.addMapLayers([points(name) for name in wanted])
        require(f"the batch {wanted[0]}... is being registered", until(barrier.entered.is_set),
                (len(barrier.tasks), app._pending_add_layers_tasks, waiting()))
        return barrier.tasks[0]

    def add_meanwhile(name):
        before = waiting()
        project.addMapLayers([points(name)])
        require(f"{name}, added meanwhile, waits", until(lambda: waiting() == before + 1), waiting())

    def remove(name):
        project.removeMapLayer(project.mapLayersByName(name)[0].id())

    known = names()

    def ends_with(label, *more, launched):
        """Without an action of the user FilterMate knows the layers ``more`` too, in ``launched`` registrations."""
        expected = sorted(known + list(more))
        until(lambda: names() == expected and idle(), 12)
        QTest.qWait(1500)  # what starts again does it within 500 ms
        check(f"{label}: the layers left are known, and only they", names() == expected,
              {"known": names(), "expected": expected})
        check(f"{label}: {launched} registration(s) started", len(barrier.tasks) == launched, len(barrier.tasks))
        check(f"{label}: nothing is left waiting", idle(), (app._pending_add_layers_tasks, waiting()))
        known[:] = names()

    require("the two layers of the project are known", known == ["Base 1", "Base 2"], known)

    # --- a layer still to come, the one being registered, one already read by the worker ---
    task = start("A1", "A1", "A2", "A3", "A4")
    remove("A3")
    check("QGIS cancels the registration of the batch when one of its layers is removed", task.isCanceled())
    barrier.open()
    ends_with("one still to come", "A1", "A2", "A4", launched=2)
    start("B1", "B1", "B2", "B3")
    remove("B1")
    barrier.open()
    ends_with("the one being registered", "B2", "B3", launched=2)
    start("C3", "C1", "C2", "C3")
    remove("C1")
    barrier.open()
    ends_with("one already read", "C2", "C3", launched=2)

    # --- two leave one after the other, the second while the rest is registered again ---
    start("D1", "D1", "D2", "D3", "D4")
    remove("D2")
    first = barrier.opened
    barrier.at("D3")  # the canceled worker stops before it: this holds the registration that follows
    first.set()
    if check("two, one after the other: the rest is registered again", until(barrier.entered.is_set, 8)):
        remove("D4")
        barrier.open()
        ends_with("two, one after the other", "D1", "D3", launched=3)

    # --- the second one leaves after the first registration ended, before the next one starts ---
    def remove_two(first, second):
        remove(first)
        barrier.open()
        require(f"the registration that had {first} ended", until(lambda: not app._pending_add_layers_tasks), barrier.tasks)
        remove(second)

    start("E1", "E1", "E2", "E3", "E4")
    remove_two("E2", "E3")
    ends_with("two, the second between two registrations", "E1", "E4", launched=2)

    # --- the task did not start: every thread of QGIS is busy ---
    gate = threading.Event()
    manager = QgsApplication.taskManager()
    pool = manager.threadPool() if hasattr(manager, "threadPool") else QThreadPool.globalInstance()
    busy = [QgsTask.fromFunction(f"busy {number}", lambda _task: gate.wait(60) and None)
            for number in range(pool.maxThreadCount() + 1)]
    for blocker in busy:
        manager.addTask(blocker)
    barrier.tasks.clear()
    barrier.at(None)
    project.addMapLayers([points(name) for name in ("F1", "F2", "F3")])
    require("the batch F1... is given to QGIS", until(lambda: barrier.tasks), barrier.tasks)
    QTest.qWait(300)
    check("a batch not started: its worker waits for a thread", not barrier.tasks[0].started)
    remove("F2")
    QTest.qWait(300)
    gate.set()
    ends_with("a batch not started", "F1", "F3", launched=2)

    # --- layers added meanwhile wait for the end of the batch, of which something is left, then nothing ---
    start("G1", "G1", "G2")
    add_meanwhile("G3")
    remove("G2")
    barrier.open()
    ends_with("a layer waiting", "G1", "G3", launched=3)
    start("H1", "H1")
    add_meanwhile("H2")
    remove("H1")
    barrier.open()
    ends_with("a layer waiting, nothing left of the batch", "H2", launched=2)
    start("H3", "H3")
    add_meanwhile("H4")
    add_meanwhile("H5")
    remove("H4")
    barrier.open()
    ends_with("a waiting layer removed, another behind it", "H3", "H5", launched=2)
    start("I1", "I1")
    remove("I1")
    barrier.open()
    ends_with("a batch of one layer", launched=1)

    # --- canceled by hand, no layer left: it does not start again by itself ---
    task = start("J1", "J1", "J2")
    task.cancel()
    barrier.open()
    ends_with("canceled by hand", launched=1)

    # --- the worker ended its work, the main thread did not hear of it yet ---
    task = start("K3", "K1", "K2", "K3")
    completed = []
    task.taskCompleted.connect(lambda: completed.append(True))
    barrier.open()
    barrier.ended.wait(20)
    time.sleep(0.5)  # run() returned, in the worker: QGIS notes it there
    remove("K2")
    canceled = task.isCanceled()
    until(lambda: completed, 5)
    check("QGIS says completed a task it canceled once its work was done", canceled and completed,
          (canceled, completed))
    ends_with("the work ended, not yet handed over", "K1", "K3", launched=2)
    barrier.tasks.clear()
    barrier.at(None)
    project.addMapLayers([points("L1")])
    ends_with("the next layer added", "L1", launched=1)

    # --- a project of which nothing is known yet: all its layers are tried again, but not for ever ---
    def empty_project():
        project.removeAllMapLayers()
        require("the project is empty", until(lambda: not app.PROJECT_LAYERS and idle()), names())
        known.clear()

    empty_project()
    start("M1", "M1", "M2", "M3")
    remove("M2")
    barrier.open()
    ends_with("nothing known yet", "M1", "M3", launched=2)
    empty_project()
    start("M4", "M4", "M5", "M6", "M7")
    remove_two("M5", "M6")
    ends_with("nothing known yet, two layers removed", "M4", "M7", launched=2)
    empty_project()
    barrier.tasks.clear()
    barrier.failing = True
    project.addMapLayers([points("N1"), points("N2")])
    until(lambda: len(barrier.tasks) > 11, 25)
    check("an error that lasts: tried eleven times in a row, then far apart", len(barrier.tasks) == 11,
          len(barrier.tasks))
    barrier.failing = False
    barrier.tasks.clear()
    until(lambda: len(barrier.tasks) > 0, 20)  # the next try comes 30 s after the eleventh
    ends_with("the error over, without F5", "N1", "N2", launched=1)
    empty_project()
    barrier.tasks.clear()
    barrier.failing = True
    project.addMapLayers([points("O1"), points("O2")])
    until(lambda: len(barrier.tasks) > 11, 15)
    check("another error that lasts: eleven times in a row again", len(barrier.tasks) == 11, len(barrier.tasks))
    barrier.failing = False
    barrier.tasks.clear()
    app.force_reload_layers()
    ends_with("F5 once the error is over", "O1", "O2", launched=1)
    QTest.qWait(32000)  # the try far apart that was waiting finds everything registered
    check("the try that waited starts nothing more", len(barrier.tasks) == 1 and idle(), len(barrier.tasks))


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    project.addMapLayers([points("Base 1"), points("Base 2")])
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
    steps(plugin.app, barrier)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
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
    check("watchdog", False, "The recipe exceeded ten minutes")
    os._exit(2)


QTimer.singleShot(10 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
