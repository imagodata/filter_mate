"""A group of EXPLORING chosen for the first time stays open, in the complete plugin, run by QGIS with --code.

Same harness as check_native_direct.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

QgsCollapsibleGroupBox reads the state it saved in the settings of QGIS the first time it is shown. With the row of
tabs, Several and Expression are first shown by the click that chooses them: the state of an earlier session, folded,
came back over the one the dock had just set (Simon, 21/12/2026). What it holds, with that state in the settings:

- Several, then Expression, clicked for the first time: the group is open, checked, its field is seen;
- one click configures the group once; back to One, then to Several again: open too;
- in a low dock too, a group opened is as high as its rows;
- nothing of these groups is saved in the settings of QGIS: the project keeps which one is in use.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import traceback

from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QDeadlineTimer, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
KEYS = ("single_selection", "multiple_selection", "custom_selection")


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(f"{'PASS' if condition else 'FAIL'} {label}" + (f": {str(detail)[:800]}" if not condition else "")
                     + "\n")
    return bool(condition)


def require(label, condition, detail=""):
    if not check(label, condition, detail):
        raise RuntimeError(label)


def exception(kind, value, tb, *_args, **_kwargs):
    ERRORS.append("".join(traceback.format_exception(kind, value, tb)))


def until(condition, seconds=60):
    deadline = QDeadlineTimer(seconds * 1000)
    while not deadline.hasExpired():
        QCoreApplication.processEvents()
        if condition():
            return True
        QTest.qWait(50)
    return False


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    for window in ("QgisApp", "FilterMateDockWidgetBase"):  # as a session closed on One left them
        for key in KEYS:
            settings.setValue(f"QgsCollapsibleGroupBox/{window}/mGroupBox_exploring_{key}/collapsed", key != "single_selection")
            settings.setValue(f"QgsCollapsibleGroupBox/{window}/mGroupBox_exploring_{key}/checked", key == "single_selection")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    layer = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=nom:string(30)", "Lieux", "memory")
    rows = []
    for index in range(5):
        row = QgsFeature(layer.fields())
        row.setAttributes([index + 1, f"Lieu {index + 1}"])
        row.setGeometry(QgsGeometry.fromWkt(f"POINT({650000 + index * 100} 6860000)"))
        rows.append(row)
    layer.dataProvider().addFeatures(rows)
    QgsProject.instance().addMapLayer(layer)
    qgis.utils.iface.setActiveLayer(layer)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                               and plugin.app.dockwidget.widgets_initialized
                                               and plugin.app.dockwidget.current_layer is not None))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    qgis.utils.iface.mainWindow().resize(1580, 960)
    QTest.qWait(600)
    choice = dock._fm_native.choice
    require("the row of tabs, One in use", choice.on and choice.current() == "single_selection", choice.current())
    asked, change = [], dock.exploring_groupbox_changed

    def changed(key):
        asked.append(key)
        change(key)
    dock.exploring_groupbox_changed = changed

    def choose(key, label):
        del asked[:]
        QTest.mouseClick(choice.segments(choice.current()).button(key), Qt.MouseButton.LeftButton)
        by_click = list(asked)  # the dock may read its layer again later, by itself
        QTest.qWait(600)
        group = choice.group(key)
        field = getattr(dock, "mFieldExpressionWidget_exploring_" + key)
        check(f"{label}: the group is open", not group.isCollapsed())
        check(f"{label}: it is the one in use, checked", choice.current() == key and group.isChecked())
        check(f"{label}: its field is seen", field.isVisible() and group.height() >= group.minimumSizeHint().height(),
              (group.height(), group.minimumSizeHint().height(), group.minimumHeight(), group.maximumHeight()))
        check(f"{label}: the others are folded away", all(choice.group(other).isHidden() for other in KEYS
                                                          if other != key))
        check(f"{label}: configured once", by_click == [key], by_click)
        dock.grab().save(str(WORK / f"{len(RESULTS):02d}_{key}.png"))

    choose("multiple_selection", "Several, first time")
    choose("custom_selection", "Expression, first time")
    choose("single_selection", "back to One")
    choose("multiple_selection", "Several again")
    choose("custom_selection", "Expression again")
    qgis.utils.iface.mainWindow().resize(1000, 560)  # a low dock: the rows scroll, a group is never squeezed
    QTest.qWait(600)
    dock.exploring_groupbox_changed("single_selection")  # the segments may be out of sight: no click there
    for key in ("multiple_selection", "single_selection", "custom_selection", "single_selection"):
        dock.exploring_groupbox_changed(key)
        QTest.qWait(600)
        group = choice.group(key)
        check(f"low dock, {key}: open, as high as its rows",
              not group.isCollapsed() and group.height() >= group.minimumSizeHint().height(),
              (group.height(), group.minimumSizeHint().height(), group.minimumHeight()))
    check("the settings of QGIS keep nothing of the groups",
          not any(choice.group(key).saveCollapsedState() or choice.group(key).saveCheckedState() for key in KEYS))
    check("no exception", not ERRORS, ERRORS[:2])


def run():
    try:
        main()
    except Exception:
        exception(*sys.exc_info())
        check("recipe completed", False, ERRORS[-1])
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if RESULTS and all(RESULTS) else 1)


def watchdog():
    check("watchdog", False, "The recipe exceeded three minutes")
    os._exit(2)


QTimer.singleShot(3 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
