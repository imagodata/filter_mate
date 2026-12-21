"""The icon of a custom panel on its tab of the row (Simon, 21/12/2026), in the complete plugin, run by QGIS with --code.

What it holds: a panel alone, then in a duo, shows its icon on its tab, the open tab its name beside it, a closed one
its icon alone, its name in the tooltip; an icon chosen in the menu of the panel shows at once, on a duo too.
"""
_OLD_DOC = """A group of EXPLORING chosen for the first time stays open, in the complete plugin, run by QGIS with --code.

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
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    layer = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(30)", "Lieux", "memory")
    rows = []
    for index in range(6):
        row = QgsFeature(layer.fields())
        row.setAttributes([index + 1, ("cafe", "bar", "museum")[index % 3]])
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
                                               and plugin.app.dockwidget.widgets_initialized))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    qgis.utils.iface.mainWindow().resize(1580, 960)
    QTest.qWait(600)
    from filter_mate.core.modules import model
    from filter_mate.ui.layout.section_registry import REGISTRY
    modules, sections = dock._fm_modules, dock._fm_sections
    view = sections.view
    from qgis.PyQt.QtWidgets import QLabel, QAbstractButton

    def chip(module_id):
        return view.row.chip(model.section_key(module_id))

    def icon_key(module_id):
        return chip(module_id).icon().cacheKey() if not chip(module_id).icon().isNull() else None

    def shot(name):
        QTest.qWait(500)
        dock.grab().save(str(WORK / f"{name}.png"))

    above = modules.create("Places", place="top", icon="layer.png", widget=dict(kind="stat", layer=layer.id(),
                                                                             aggregate="count", title="Count"))
    QTest.qWait(700)
    check("a panel alone: its tab has its icon", icon_key(above) is not None)
    check("and its name, open", chip(above).text() == "Places", chip(above).text())
    shot("1_alone")
    below = modules.create("Quality", mate=above, widget=dict(kind="values", layer=layer.id(), field="type",
                                                              title="Types"))
    QTest.qWait(700)
    first = icon_key(above)
    check("a duo: one tab, with the icon of its upper panel", first is not None and view.row.chip(model.section_key(below)) is None)
    shot("2_duo")
    modules.set_icon(above, "zoom.png")
    QTest.qWait(700)
    check("another icon chosen for the duo: its tab shows it at once", icon_key(above) not in (None, first),
          (first, icon_key(above)))
    shot("3_duo_new_icon")
    alone = modules.create("Zones", place="top", widget=dict(kind="values", layer=layer.id(), field="type",
                                                              title="Kinds"))
    QTest.qWait(900)
    require("the other panel has its own tab", chip(alone) is not None, view.row.sections())
    QTest.mouseClick(chip(alone), Qt.MouseButton.LeftButton)  # opened as the user opens it
    QTest.qWait(900)
    check("in a dock of 306 px, the duo is a square in the row or a name in the list",
          (chip(above).isVisible() and chip(above).text() == "") or model.section_key(above) in view.row._over,
          (chip(above).isVisible(), chip(above).text(), view.row._over))
    qgis.utils.iface.mainWindow().resizeDocks([dock], [460], Qt.Orientation.Horizontal)
    QTest.qWait(900)
    check("another panel open: the duo is its icon, its name in the tooltip",
          chip(above).isVisible() and chip(above).text() == "" and icon_key(above) is not None
          and "Places" in chip(above).toolTip(), (chip(above).text(), chip(above).toolTip()))
    check("the open one has icon and name", chip(alone).text() == "Zones" and icon_key(alone) is not None,
          chip(alone).text())
    shot("4_other_open")
    native = view.row.chip("exploring")
    check("the duo of FilterMate keeps its icon", native is not None and not native.icon().isNull())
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
