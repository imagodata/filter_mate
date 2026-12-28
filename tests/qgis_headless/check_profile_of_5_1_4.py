"""A profile of FilterMate 5.1.4 opened by this version, in the complete plugin: the options, the project, its favorites.

Same harness as check_count_distance.py (run by QGIS with --code, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

The profile is the one of tests/fixtures/profile_5_1_4, written by 5.1.4 in QGIS (tests/unit/test_profile_of_5_1_4.py says
what is in it and checks its files): FilterMate updated, QGIS started again, the project opened.

What it holds (2026-12-27, before 5.2.0):

- FilterMate starts without a question or an error, and keeps the options changed in 5.1.4;
- the project is the one known: its favorites with their usage, the settings of its layers, its export options are those
  the panel of 5.1.4 showed;
- the filters set before are still on, and Unfilter takes them off;
- saved, closed and opened again, it is the same.
"""
import faulthandler
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsRectangle, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(60, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()
FIXTURE = SOURCE / "filter_mate" / "tests" / "fixtures" / "profile_5_1_4"
OPTIONS = {"APP.DOCKWIDGET.LANGUAGE": "en", "APP.DOCKWIDGET.ACTION_BAR_POSITION": "top",
           "APP.DOCKWIDGET.FEEDBACK_LEVEL": "verbose", "APP.DOCKWIDGET.COLORS.ACTIVE_THEME": "dark",
           "APP.DOCKWIDGET.EXPLORING_TOOLS.vector_hidden": "identify", "APP.OPTIONS.HISTORY.max_history_size": 40,
           "APP.OPTIONS.EXPLORATION.zoom_transition_ms": 0, "APP.OPTIONS.CROSS_FILTER.raster_export_format": "GTiff",
           "APP.OPTIONS.FAVORITES.recent_favorites_limit": 5}  # those the user of 5.1.4 changed
# What the panel shows otherwise than when the project was saved, once it is opened. 5.1.4 opened again shows the same: the
# text its base has; a filtered layer that becomes the active one combines.
OPENED = {("quarters", "exploring"): {"multiple_selection_expression": '"nom"'},
          ("buildings", "filtering"): {"has_combine_operator": True}}
# The segments of a round buffer when « Buffer type » is off, 5 in 5.1.4 (24/12/2026). They are no setting of the user: the
# spin box is out of reach, and a filter used 5 whatever it held (adapters/task_builder.py of 5.1.4, « Default value when
# not checked »). It uses 8 now, which the panel says. With « Buffer type » on, the number is the one of the user: kept.
SEGMENTS_WHEN_OFF = 8
ASKED = []


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "a profile of 5.1.4", "results": RESULTS,
              "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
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


def until(condition, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        QTest.qWait(50)
    return False


def idle():
    return not [task for task in QgsApplication.taskManager().activeTasks()
                if task.description().startswith("FilterMate")]


def settle(wait=150):
    QTest.qWait(wait)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


def written(name, fields, rows):
    memory = QgsVectorLayer(f"Polygon?crs=EPSG:2154&{fields}", name, "memory")
    features = []
    for (west, south, side), values in rows:
        feature = QgsFeature(memory.fields())
        feature.setGeometry(QgsGeometry.fromRect(QgsRectangle(west, south, west + side, south + side)))
        feature.setAttributes(list(values))
        features.append(feature)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", name
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, str(WORK / f"{name}.gpkg"),
                                                       QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result


def installed(profile):
    """The files of 5.1.4 put back where they were, and the data of the project beside it."""
    written("quarters", "field=nom:string&field=rank:integer",
            [((650000 + index * 1000, 6860000, 900), (f"q{index}", index)) for index in range(6)])
    written("buildings", "field=code:string", [
        ((650000 + index * 250, 6860000 + (index % 4) * 200, 20), (f"b{index}",)) for index in range(24)])

    def of(name):
        return (FIXTURE / name).read_text(encoding="utf-8").replace("{WORK}", str(WORK))
    profile.mkdir(parents=True, exist_ok=True)
    (profile / "config.json").write_text(of("config.json"), encoding="utf-8")
    base = sqlite3.connect(profile / "filterMate_db.sqlite")
    base.executescript(of("base.sql"))
    base.close()
    (WORK / "town.qgs").write_text(of("town.qgs"), encoding="utf-8")


def answer_questions():
    """Nothing is to be asked: a dialog is noted, then closed."""
    dialog = QApplication.activeModalWidget()
    if dialog is not None:
        ASKED.append((dialog.objectName(), dialog.windowTitle(), getattr(dialog, "text", str)()))
        dialog.close()


def option(config, path):
    for key in path.split("."):
        config = config[key]
    return config["value"]


def lost(then, now):
    """What ``then`` held that ``now`` does not. A key added is no loss: the name of a layer, as its favorite is read."""
    return {key: value for key, value in then.items() if key not in now
            or (lost(value, now[key]) if isinstance(value, dict) and isinstance(now[key], dict) else value != now[key])}


def same_as_held(label, plugin, held):
    """What the panel shows now, beside what the one of 5.1.4 showed."""
    from filter_mate.adapters.public_api.panel_options import export_options, layer_options
    app, dock = plugin.app, plugin.app.dockwidget
    check(f"{label}: it is the project known", str(app.project_uuid) == held["project_uuid"], app.project_uuid)
    for name, then in held["layers"].items():
        now = layer_options(dock, name)
        chosen = then["filtering"]["has_buffer_type"]
        check(f"{label}: {name}, its segments are " + ("those chosen in 5.1.4" if chosen else "those a filter uses"),
              now["filtering"].get("has_buffer_type") is chosen and now["filtering"].get("buffer_segments")
              == (then["filtering"]["buffer_segments"] if chosen else SEGMENTS_WHEN_OFF), now["filtering"])
        for group in ("exploring", "filtering"):
            kept = dict(then[group], **OPENED.get((name, group), {}))
            if group == "filtering" and not chosen:
                kept["buffer_segments"] = SEGMENTS_WHEN_OFF
            apart = {key: (value, now[group].get(key)) for key, value in kept.items() if now[group].get(key) != value}
            check(f"{label}: {name} has its {len(kept)} settings of {group.upper()}", then[group] and not apart, apart)
    now = export_options(dock)
    kept = {key: value for key, value in held["exporting"].items() if key not in ("formats", "styles", "saved")}
    apart = {key: (value, now.get(key)) for key, value in kept.items() if now.get(key) != value}
    check(f"{label}: the {len(kept)} options of EXPORTING", kept and not apart, apart)
    for kind, found in (("favorites", app.favorites_manager.get_all_favorites()),
                        ("global_favorites", app.favorites_manager.get_global_favorites())):
        now = sorted((json.loads(json.dumps(favorite.to_dict(), default=str)) for favorite in found),
                     key=lambda one: one["name"])
        then = sorted(held[kind], key=lambda one: one["name"])
        apart = [lost(*pair) for pair in zip(then, now)]
        check(f"{label}: its {len(then)} {kind}, with their usage", then and len(now) == len(then) and not any(apart),
              (apart, now))


def shown():
    return {layer.name(): (layer.subsetString(), sum(1 for _feature in layer.getFeatures()))
            for layer in QgsProject.instance().mapLayers().values()}


def main():
    profile = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate"
    require("disposable QGIS profile", profile.is_relative_to(WORK))
    SHOTS.mkdir(parents=True, exist_ok=True)
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("qgis/digitizing/validate_geometries", 0)  # FilterMate asks about it otherwise
    held = json.loads((FIXTURE / "held.json").read_text(encoding="utf-8").replace("{WORK}", str(WORK)))
    require("a layer has its buffer type on, the other off", {then["filtering"]["has_buffer_type"]
                                                              for then in held["layers"].values()} == {True, False})
    installed(profile)
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    watch = QTimer()
    watch.timeout.connect(answer_questions)
    watch.start(300)
    project = QgsProject.instance()
    require("the project opens", project.read(str(WORK / "town.qgs")), project.error())
    require("with its layers", all(layer.isValid() for layer in project.mapLayers().values())
            and len(project.mapLayers()) == 2, project.mapLayers())
    qgis.utils.updateAvailablePlugins()
    require("this version loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()

    def ready():
        return until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                     and plugin.app.dockwidget.widgets_initialized and plugin.app.dockwidget.current_layer is not None
                     and len(plugin.app.PROJECT_LAYERS) == 2 and idle())

    require("the panel opens with the project", ready())
    QTest.qWait(3000)
    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)
    from filter_mate.config.config import ENV_VARS
    on_disk = json.loads((profile / "config.json").read_text(encoding="utf-8"))
    for where, config in (("in use", ENV_VARS["CONFIG_DATA"]), ("on disk", on_disk)):
        now = {path: option(config, path) for path in OPTIONS}
        check(f"the options changed in 5.1.4 are kept, {where}", now == OPTIONS, now)
    print("the address of the site:", option(on_disk, "APP.OPTIONS.GITHUB_PAGE"), flush=True)
    check("the files of 5.1.4 were read", not [path.name for path in profile.iterdir() if ".corrupt" in path.name],
          sorted(path.name for path in profile.iterdir()))
    check("nothing is asked", not ASKED, ASKED)
    same_as_held("opened", plugin, held)
    print("without a change to save:", not project.isDirty(), flush=True)
    now = shown()
    check("the filters of 5.1.4 are still on", {name: subset for name, (subset, _count) in now.items()} == held["subsets"]
          and {name: count for name, (_subset, count) in now.items()} == held["shown"], (now, held["subsets"], held["shown"]))
    plugin.app.dockwidget.grab().save(str(SHOTS / "01_opened.png"))
    qgis.utils.iface.actionSaveProject().trigger()
    settle(1500)
    project.clear()
    settle(1500)
    require("it opens again", project.read(str(WORK / "town.qgs")), project.error())
    require("with the panel", ready())
    QTest.qWait(3000)
    same_as_held("saved and opened again", plugin, held)
    plugin.app.dockwidget._unfilter_menu._unfilter(list(project.mapLayers()), None, whole=True)
    until(lambda: not any(subset for subset, _count in shown().values()) and idle(), 60)
    settle(800)
    check("Unfilter takes the filters of 5.1.4 off", {name: count for name, (_subset, count) in shown().items()}
          == {"quarters": 6, "buildings": 24}, shown())
    check("nothing is asked later either", not ASKED, ASKED)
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
    check("watchdog", False, "The recipe exceeded five minutes")
    os._exit(2)


QTimer.singleShot(5 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
