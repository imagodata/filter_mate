"""The sections apart and the order of the tabs, from one project to the next, in the complete plugin, run by QGIS
with --code.

Same harness as check_panels_apart.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds:

- a project without a layout of its own (every new one, every one saved by 5.1.4) shows the sections apart of the
  profile, as QGIS starts with them: they stay where they are from one such project to the next, and in a new project,
  the same panels at the same place, with the section that was open;
- a project that has a layout keeps it: its own sections apart, or none; the profile is not changed by it, and is what
  the next project without a layout shows; from one with a layout to another, nothing moves but what differs (QGIS
  clears the project, and runs its events, before it reads the next one);
- no project is marked modified, nor given a layout, by that; a project given one later (a tool of the rail) keeps the
  sections apart with it, and one given by a session has none again once that session is discarded;
- a custom panel goes with its project, out of the panel it shared with a section, which stays;
- the order the chips of the sections were dragged into is that of the projects without a layout too, AGENT included at
  the start; the one a project keeps for itself comes first there;
- a section moved, a chip dragged, a tool ticked by the right-click of the rail in a project without a layout writes
  nothing in it and does not mark it modified; the tools ticked so are kept in the configuration, for every project
  without a choice of its own (as 5.1.4 kept them), and a project with its own keeps it;
- a floating panel is where it was again after a project that had its section in the dock;
- in a project that has a layout, the profile changes with the sections of FilterMate the user moves only: not with its
  custom panels, nor a section turned off and on, nor its other sections. What Undo and Discard take back, they take back
  in the profile too. « Everything in FilterMate » is for every project;
- a project saved in a layout session, then left without Done, says the order of the widgets it shows, and the session
  goes on as it was after the save;
- the dock is never left empty: EXPLORING comes back when the custom panel that held it goes with its project or is
  deleted, or when the last section is turned off, and nothing is kept of that;
- the plugin unloads with sections apart, after all these projects;
- AGENT, turned on after the chips were dragged without it, comes first.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import Qgis, QgsApplication, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QEventLoop, QSettings, QTimer
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
START = time.monotonic()
DETACHED = "FilterMate/panels/detached"
TOP_ORDER, BOTTOM_ORDER = "FilterMate/sections/top_order", "FilterMate/sections/bottom_order"
APART = (("agent",), ("filtering", "exporting"))


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the sections apart from one project to the next",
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


def saved_project(name, layout=None, files=0):
    """A project of one layer, saved without a word of FilterMate, or with a ``layout`` of the panels. ``files``: layers
    of files too, which QGIS may read together, in a loop of events."""
    project = QgsProject()
    project.addMapLayer(QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer", name, "memory"))
    for number in range(files):
        source = WORK / f"{name}_{number}.geojson"
        source.write_text(json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"id": one}, "geometry": {"type": "Point", "coordinates": [one, 45]}}
            for one in range(20)]}), encoding="utf-8")
        project.addMapLayer(QgsVectorLayer(str(source), f"{name} {number}", "ogr"))
    if layout is not None:
        project.writeEntry("FilterMate", "ui_layout", json.dumps(dict(
            {"rails": {"top": [], "bottom": []}, "panels": [], "rows": {}}, version=1, **layout)))
    path = str(WORK / (name + ".qgz"))
    require(f"the project « {name} » is saved", project.write(path))
    return path


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    settings.setValue(DETACHED, "agent,filtering+exporting")  # as 5.1.4 kept them
    settings.setValue(TOP_ORDER, "exploring,agent")
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = True
    config["APP"]["DOCKWIDGET"]["SECTION_HEADERS"]["value"] = "rails"  # the chips of the sections can be dragged
    config["APP"]["DOCKWIDGET"]["LAYOUT_PRESET"]["value"] = "custom"
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    first, second = saved_project("first"), saved_project("second")
    layout = {"panels": [["configuration"]], "rails": {"top": ["agent", "exploring"],
                                                       "bottom": ["exporting", "filtering", "configuration"]}}
    own, own_too = saved_project("own", layout), saved_project("own_too", layout, files=6)
    layout = {"rails": {"top": ["agent", "exploring"], "bottom": ["filtering", "exporting", "configuration"]}}
    together, together_too = saved_project("together", layout), saved_project("together_too", layout, files=6)
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project, iface = QgsProject.instance(), qgis.utils.iface
    iface.mainWindow().resize(1580, 960)
    project.addMapLayer(QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer", "start", "memory"))
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    from filter_mate.adapters.modules import layout_store, store
    from filter_mate.adapters.modules.rows import create_row
    from filter_mate.core.modules import model
    from filter_mate.ui.layout.dock_chrome import apply_section_options
    panels, sections, editor = dock._fm_panels, dock._fm_sections, dock._fm_layout_editor

    def visible():
        """The sections apart, each with its page in its panel, in view."""
        return all(panels.panel(key).isVisible() and panels.panel(key).isAncestorOf(sections._pages[key])
                   for group in panels.groups() for key in group)

    def untouched(name):
        check(f"{name}: not marked modified, no layout written in it",
              not project.isDirty() and layout_store.read(project)[1] == 0,
              (project.isDirty(), layout_store.read(project)))

    def opened(path):
        require(f"{Path(path).stem}: the project opens", iface.addProject(path))
        settle(1500)
        until(idle, 30)
        settle(400)

    check("at the start, the sections apart of the profile", panels.groups() == APART and visible(), panels.groups())
    editor.sync()
    check("and the order of the profile, AGENT included", sections.top_rail.sections() == ["exploring", "agent"],
          sections.top_rail.sections())

    # --- no layout in the project: the panels of the profile ---------------------------------------------------------
    held = [panels.panel("agent"), panels.panel("filtering")]
    held[0].setFloating(True)
    held[0].setGeometry(120, 140, 420, 520)
    held[1].open("exporting")
    settle(600)
    place = held[0].geometry()
    moves = []
    for signal in ("attach", "detach", "move"):
        real = getattr(panels, signal)
        setattr(panels, signal, lambda key, *args, _real=real, _name=signal, **kwargs: (
            moves.append((_name, key)), _real(key, *args, **kwargs))[1])

    def stay(name):
        check(f"{name}: the sections of the profile are still apart", panels.groups() == APART and visible(),
              panels.groups())
        check(f"{name}: the same panels, nothing moved", not moves
              and [panels.panel("agent"), panels.panel("filtering")] == held, moves)
        check(f"{name}: the one floating stands where it was, the open section stays open",
              held[0] in panels._panels and held[0].isFloating() and held[0].geometry() == place
              and held[1] in panels._panels and held[1].current() == "exporting", (place, panels.groups()))
        check(f"{name}: the profile is as it was", QSettings().value(DETACHED) == "agent,filtering+exporting",
              QSettings().value(DETACHED))
        untouched(name)
        moves.clear()

    for path in (first, second):
        opened(path)
        stay(Path(path).stem)
    require("a new project is made", iface.newProject(False) is not False)
    settle(1500)
    stay("a new project")
    opened(first)
    stay("the first project again")
    check("the order of the profile there too", sections.top_rail.sections() == ["exploring", "agent"],
          sections.top_rail.sections())
    check("a tool of the rail is hidden", editor.change_exploring_tools("vector", ["identify"]))
    check("the project keeps it with its sections apart", layout_store.read(project)[1] == 1
          and layout_store.read(project)[0]["panels"] == [list(group) for group in APART], layout_store.read(project))
    project.setDirty(False)

    # --- a custom panel goes with its project --------------------------------------------------------------------------
    custom = model.make_module([], "Work sites")
    key = model.section_key(custom["id"])
    dock._fm_modules.save([custom])
    settle(400)
    moves.clear()
    check("a custom panel joins the panel of FILTERING", panels.move(key, held[1])
          and panels.groups() == (("agent",), ("filtering", "exporting", key)), panels.groups())
    held[1].open("exporting")
    settle(400)
    moves.clear()
    project.setDirty(False)
    opened(second)
    check("it leaves with its project, and moves alone", moves == [("attach", key)] and key not in sections._pages, moves)
    moves.clear()
    stay("the project after it")

    # --- a layout in the project: its own ------------------------------------------------------------------------------
    opened(own)
    check("a project with a layout shows its own sections apart, those only", panels.groups() == (("configuration",),)
          and visible(), panels.groups())
    check("not marked modified by it", not project.isDirty())
    check("and its order", sections.bottom_rail.sections() == ["exporting", "filtering", "configuration"],
          sections.bottom_rail.sections())
    check("the profile is not that of the project", QSettings().value(DETACHED) == "agent,filtering+exporting",
          QSettings().value(DETACHED))
    for path in (own_too, own):
        moves.clear()
        opened(path)
        check(f"{Path(path).stem}, with the same sections apart: nothing moves", not moves
              and panels.groups() == (("configuration",),) and visible(), (moves, panels.groups()))
    iface.newProject(False)
    settle(1500)
    check("a new project after it has the sections of the profile", panels.groups() == APART and visible(),
          panels.groups())
    untouched("a new project after one with a layout")
    opened(own)
    project.clear()  # by a script: QGIS does not say that it is a new one
    settle(1800)
    check("a project cleared has them too", panels.groups() == APART and visible(), panels.groups())
    opened(own)
    check("a session of its layout begins", editor.begin_panel("exploring")
          and editor.set_exploring_tools("vector", ["identify"]))
    editor.undo()
    editor.finish()
    settle(400)
    check("Undo there does not give its sections to the profile", panels.groups() == (("configuration",),)
          and QSettings().value(DETACHED) == "agent,filtering+exporting"
          and QSettings().value(BOTTOM_ORDER) is None, (QSettings().value(DETACHED), QSettings().value(BOTTOM_ORDER)))

    # --- and gives them to no other: the moves of a custom panel, a section turned off, Undo ------------------------------
    def profile():
        return QSettings().value(DETACHED), QSettings().value(BOTTOM_ORDER)

    kept = ("agent,filtering+exporting", None)
    custom = model.make_module([], "Parcels")
    key = model.section_key(custom["id"])
    dock._fm_modules.save([custom])
    settle(400)
    check("a custom panel is taken out, and put back", panels.detach(key)
          and panels.groups() == (("configuration",), (key,)) and panels.attach(key), panels.groups())
    settle(300)
    check("the profile is as it was", profile() == kept, profile())
    sections.bottom_rail.move(key, 0)
    settle(300)
    check("its chip dragged: the order is that of the project alone",
          layout_store.read(project)[0]["rails"]["bottom"] == [key, "exporting", "filtering", "configuration"]
          and profile() == kept, (layout_store.read(project)[0]["rails"], profile()))
    panels.to_window(key)
    settle(600)
    check("in the panels window, then back", panels.windowed() == (key,) and panels.attach(key) and profile() == kept,
          (panels.windowed(), profile()))
    settle(400)

    def turn(name, shown):
        options = dock.CONFIG_DATA["APP"]["OPTIONS"].setdefault(name.upper(), {})
        options["enabled"] = dict(options.get("enabled") or {}, value=shown)
        apply_section_options(dock)
        settle(400)

    for shown in (False, True):
        turn("exporting", shown)
        check(f"EXPORTING turned {'on' if shown else 'off'}: the sections apart are those of the project",
              panels.groups() == (("configuration",),) and profile() == kept, (panels.groups(), profile()))
    for way in ("undo", "abandon"):
        require("a session of every panel begins", editor.begin())
        editor.section_drag_started()
        moved = (("configuration",), ("filtering",)), ("agent,exporting,filtering", None)
        check("a section is taken out: the profile follows it, not the others", panels.detach("filtering")
              and (panels.groups(), profile()) == moved, (panels.groups(), profile()))
        editor.section_drag_finished()
        getattr(editor, way)()
        settle(300)
        check(f"« {way} »: the section is in the dock again, the profile holds what it held",
              panels.groups() == (("configuration",),) and visible() and profile() == kept, (panels.groups(), profile()))
        if way == "undo":
            editor.redo()
            settle(300)
            check("Redo: what the move had written", (panels.groups(), profile()) == moved, (panels.groups(), profile()))
            editor.undo()
            editor.finish()
            settle(300)
    check("nothing of this project in the profile", profile() == kept, profile())
    check("CONFIGURATION put back there: the sections apart in the other projects stay so", panels.attach("configuration")
          and panels.groups() == () and layout_store.read(project)[0]["panels"] == [] and profile() == kept,
          (panels.groups(), layout_store.read(project), profile()))
    project.setDirty(False)
    opened(second)
    check("back to one without a layout: the sections of the profile, those only", panels.groups() == APART
          and visible(), panels.groups())
    check("and the usual order", sections.bottom_rail.sections() == ["filtering", "exporting", "configuration"],
          sections.bottom_rail.sections())
    untouched("after a project with a layout")
    opened(together)
    check("a project whose layout has no section apart shows them all in the dock", panels.groups() == (),
          panels.groups())
    moves.clear()
    opened(together_too)
    check("from it to another one, nothing moves", panels.groups() == () and not moves, (moves, panels.groups()))
    opened(first)
    check("and the next one the sections of the profile", panels.groups() == APART and visible(), panels.groups())
    untouched("after a project all in the dock")

    # --- a section turned off when the project opens ---------------------------------------------------------------------
    turn("exporting", False)
    opened(second)
    check("EXPORTING off: the others are apart", panels.groups() == (("agent",), ("filtering",)) and visible(),
          panels.groups())
    check("a tool of the rail is hidden there", editor.change_exploring_tools("vector", ["identify"]))
    check("the project keeps EXPORTING apart, for the day it is on",
          layout_store.read(project)[0]["panels"] == [list(group) for group in APART], layout_store.read(project))
    turn("exporting", True)
    check("turned on, it is apart again", panels.groups() == APART and visible(), panels.groups())
    project.setDirty(False)
    opened(first)

    # --- the user moves a section: that project keeps it, and the profile -------------------------------------------------
    panels.attach("agent")
    settle(400)
    check("moved by the user, it is kept in the profile", QSettings().value(DETACHED) == "filtering+exporting",
          QSettings().value(DETACHED))
    untouched("after a section moved there")
    opened(second)
    check("the next project without a layout follows", panels.groups() == (("filtering", "exporting"),) and visible(),
          panels.groups())
    untouched("after a section moved elsewhere")
    require("a session of every panel begins there", editor.begin())
    editor.section_drag_started()
    panels.detach("agent")
    editor.section_drag_finished()
    check("a section taken out: the project has a layout, the profile follows", layout_store.read(project)[1] == 1
          and profile() == ("filtering+exporting,agent", None), (layout_store.read(project), profile()))
    check("Discard: the section is in the dock again, in the profile too", editor.abandon()
          and panels.groups() == (("filtering", "exporting"),) and profile() == ("filtering+exporting", None),
          (panels.groups(), profile()))
    settle(300)
    untouched("after Discard")

    # --- the order of the chips ---------------------------------------------------------------------------------------
    panels.attach_all()
    opened(first)
    check("every section back in the dock, so is it in the next project", panels.groups() == (), panels.groups())
    sections.bottom_rail.move("configuration", 0)  # what a chip dragged there ends with
    settle(400)
    dragged = ["configuration", "filtering", "exporting"]
    check("a chip dragged: the order is kept in the profile", QSettings().value(BOTTOM_ORDER) == ",".join(dragged)
          and sections.bottom_rail.sections() == dragged, QSettings().value(BOTTOM_ORDER))
    untouched("after a chip dragged there")
    opened(second)
    check("the next project without a layout has that order", sections.bottom_rail.sections() == dragged,
          sections.bottom_rail.sections())
    untouched("after a chip dragged elsewhere")
    opened(own)
    check("a project with a layout keeps its own order",
          sections.bottom_rail.sections() == ["exporting", "filtering", "configuration"],
          sections.bottom_rail.sections())
    check("the order of the profile is not that of the project", QSettings().value(BOTTOM_ORDER) == ",".join(dragged),
          QSettings().value(BOTTOM_ORDER))
    iface.newProject(False)
    settle(1500)
    check("a new project has the order of the profile", sections.bottom_rail.sections() == dragged,
          sections.bottom_rail.sections())

    # --- the tools of the rail ticked by the right-click ----------------------------------------------------------------
    coverage = dock._controller_integration.coverage_controller

    def rail():
        require("the rail of a vector layer is shown", until(lambda: coverage.rail().rail_kind() == "vector", 20))
        return coverage.rail()

    def configured():
        node = json.loads(profile_config.read_text(encoding="utf-8"))
        return node["APP"]["DOCKWIDGET"]["EXPLORING_TOOLS"]["vector_hidden"]["value"]

    def button():
        return dock.pushButton_exploring_identify

    opened(second)
    before = configured()
    project.setDirty(False)
    check("a tool unticked on the rail leaves it", rail().set_tool_shown("vector", "identify", False)
          and button().isHidden(), before)
    settle(400)
    check("it is kept in the configuration", "identify" in configured(), configured())
    untouched("after a tool unticked")
    opened(first)
    check("so it is in the next project without a layout", button().isHidden() and "identify" in configured(),
          configured())
    opened(own)
    check("and in one whose layout chose none", button().isHidden())
    project.setDirty(False)
    check("ticked there, the project keeps it too", rail().set_tool_shown("vector", "identify", True)
          and not button().isHidden() and "identify" not in configured() and project.isDirty()
          and "identify" not in layout_store.read(project)[0]["exploring"]["vector"]["hidden"],
          (configured(), layout_store.read(project)))
    rail().set_tool_shown("vector", "identify", False)
    project.write(own)
    opened(first)
    rail().set_tool_shown("vector", "identify", True)
    settle(400)
    opened(own)
    check("its own choice wins over the one made elsewhere afterwards", button().isHidden()
          and "identify" not in configured(), configured())
    iface.newProject(False)
    settle(1500)
    project.addMapLayer(QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer", "new", "memory"))
    until(idle, 30)
    settle(1200)
    check("a new project follows the configuration", not button().isHidden(), configured())

    # --- a floating panel after a project that had its section in the dock -----------------------------------------------
    opened(first)
    panels.detach("agent")
    floating = panels.panel("agent")
    floating.setFloating(True)
    floating.setGeometry(160, 180, 420, 520)
    settle(600)
    place = floating.geometry()
    opened(together)
    check("its section is in the dock in this one", panels.groups() == (), panels.groups())
    opened(second)
    again = panels.panel("agent")
    check("back in a project without a layout, it floats where it was",
          again is not None and again.isFloating() and again.geometry() == place,
          (place, again and (again.isFloating(), again.geometry())))
    panels.attach_all()
    settle(400)
    project.setDirty(False)

    # --- the dock is never left empty -----------------------------------------------------------------------------------
    opened(second)
    custom = model.make_module([], "Alone")
    key = model.section_key(custom["id"])
    for path in (first, None):
        dock._fm_modules.save([custom])
        settle(400)
        panels.detach("exploring")
        panels.detach_all()
        settle(600)
        check("every section is taken out, a custom panel holds the dock", panels.in_dock() == (key,), panels.in_dock())
        kept = QSettings().value(DETACHED)
        check("the profile has the five of them", len(kept.replace("+", ",").split(",")) == 5, kept)
        project.setDirty(False)
        if path is not None:
            opened(path)
        else:
            iface.newProject(False)
            settle(1500)
        name = "a new project" if path is None else Path(path).stem
        check(f"{name}: EXPLORING holds the dock, the others are apart", panels.in_dock() == ("exploring",)
              and len(panels.detached()) == 4 and visible() and sections._pages["exploring"].isVisible()
              and dock.isAncestorOf(sections._pages["exploring"]), (panels.in_dock(), panels.groups()))
        check(f"{name}: the profile is as it was", QSettings().value(DETACHED) == kept, QSettings().value(DETACHED))
        untouched(name)
    dock._fm_modules.save([custom])
    settle(400)
    check("a custom panel holds the dock of this project", panels.detach("exploring") and panels.in_dock() == (key,),
          panels.in_dock())
    settle(400)
    kept = QSettings().value(DETACHED)
    dock._fm_modules.save([])
    settle(600)
    check("deleted: EXPLORING holds the dock, and the project keeps it there", panels.in_dock() == ("exploring",)
          and len(panels.detached()) == 4 and visible() and sections._pages["exploring"].isVisible()
          and layout_store.read(project)[0]["panels"] == [list(group) for group in panels.groups()],
          (panels.in_dock(), panels.groups(), layout_store.read(project)))
    check("the profile is as it was, EXPLORING apart", QSettings().value(DETACHED) == kept and "exploring" in kept,
          (kept, QSettings().value(DETACHED)))
    check("EXPORTING alone in the dock", panels.attach("exporting") and panels.detach("exploring")
          and panels.in_dock() == ("exporting",), panels.in_dock())
    settle(400)
    kept, own_panels = QSettings().value(DETACHED), layout_store.read(project)[0]["panels"]
    for shown, holds in ((False, "exploring"), (True, "exporting")):
        turn("exporting", shown)
        check(f"turned {'on again, it is alone there again' if shown else 'off: EXPLORING holds it meanwhile'}",
              panels.in_dock() == (holds,) and visible(), (panels.in_dock(), panels.groups()))
        check(f"{'on' if shown else 'off'}: nothing is kept of it", QSettings().value(DETACHED) == kept
              and layout_store.read(project)[0]["panels"] == own_panels, (kept, QSettings().value(DETACHED), own_panels,
                                                                          layout_store.read(project)))
    project.setDirty(False)
    opened(together)
    dock._fm_modules.save([custom])
    settle(400)
    check("a custom panel alone is apart", panels.detach(key) and panels.groups() == ((key,),)
          and QSettings().value(DETACHED) == kept, (panels.groups(), QSettings().value(DETACHED)))
    panels.attach_all()
    settle(400)
    check("« Everything in FilterMate » there is for every project", panels.groups() == ()
          and QSettings().value(DETACHED) == "", (panels.groups(), QSettings().value(DETACHED)))
    project.setDirty(False)

    # --- a project saved in a layout session, then left without Done ----------------------------------------------------
    opened(own)
    layer = next(iter(project.mapLayers().values()))
    made = [model.make_module([], "Two counts")]
    name, key = made[0]["id"], model.section_key(made[0]["id"])
    for _number in range(2):
        made = model.with_row(made, name, create_row(made, name, "stat", layer=layer.id()))
    dock._fm_modules.save(made)
    settle(600)

    def rows():
        """The widgets of the panel (in the project, on the screen)."""
        held = next(item for item in store.read_modules() if item["id"] == name)
        return [row["id"] for row in held["rows"]], [one for one in editor.positions()[key] if one.startswith(name)]
    (one, two), _shown = rows()
    check("saved in a session: two widgets, as made", rows() == ([one, two], [one, two]), rows())
    check("saved in a session: the session opens and moves one", editor.begin_panel(key) and editor._step_row(one, 1)
          and rows() == ([one, two], [two, one]), rows())
    boxes = []

    def box(*_document):
        """What AGENT does with its layers as a project is saved: a question, before QGIS writes the panels."""
        loop = QEventLoop()
        QTimer.singleShot(400, loop.quit)
        loop.exec() if hasattr(loop, "exec") else loop.exec_()
        boxes.append(rows())
    project.writeProject.connect(box)
    check("saved in a session: the project is saved, a box open before its file is written", project.write(own)
          and boxes == [([two, one], [two, one])], boxes)
    project.writeProject.disconnect(box)
    check("saved in a session: the rows are back as soon as it is", rows() == ([one, two], [two, one]), rows())
    settle(400)
    check("saved in a session: it goes on as it was, nothing more to save", editor.editing and not project.isDirty()
          and rows() == ([one, two], [two, one]), (editor.editing, project.isDirty(), rows()))
    opened(first)
    opened(own)
    check("left without Done and opened again: the project says the order it shows", rows() == ([two, one], [two, one]),
          rows())
    check("and it is not marked modified", not project.isDirty())
    dock._fm_modules.save([])
    settle(400)
    project.setDirty(False)

    # --- the plugin goes, with sections apart -------------------------------------------------------------------------
    opened(first)
    check("the next project without a layout has them all in the dock", panels.groups() == (), panels.groups())
    panels.detach("agent")
    panels.detach("filtering")
    opened(second)
    check("two sections apart in the last project", panels.groups() == (("agent",), ("filtering",)), panels.groups())
    kept = QSettings().value(DETACHED)
    check("the plugin unloads", qgis.utils.unloadPlugin("filter_mate"))
    settle(1500)
    check("what was apart stays saved for the next start", QSettings().value(DETACHED) == kept == "agent,filtering",
          (kept, QSettings().value(DETACHED)))

    # --- AGENT turned on after the chips were dragged without it --------------------------------------------------------
    settings.remove(TOP_ORDER)
    settings.remove(BOTTOM_ORDER)
    settings.setValue(DETACHED, "")
    config = json.loads(profile_config.read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = False
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    require("the plugin loads again, without AGENT", qgis.utils.loadPlugin("filter_mate")
            and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("its dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                          and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    sections = dock._fm_sections
    check("EXPLORING alone above", sections.top_rail.sections() == ["exploring"], sections.top_rail.sections())
    sections.bottom_rail.move("configuration", 0)
    settle(400)
    check("a chip of the lower rail dragged gives no order to the upper one", QSettings().value(TOP_ORDER) is None
          and QSettings().value(BOTTOM_ORDER) == ",".join(dragged),
          (QSettings().value(TOP_ORDER), QSettings().value(BOTTOM_ORDER)))
    settings.setValue(TOP_ORDER, "exploring")  # what 5.1.4 wrote then
    dock.CONFIG_DATA["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = True
    dock.install_agent_panel(plugin)
    settle(800)
    check("AGENT turned on comes first", sections.top_rail.sections() == ["agent", "exploring"],
          sections.top_rail.sections())
    project.setDirty(False)
    opened(second)
    check("and in the next project", sections.top_rail.sections() == ["agent", "exploring"]
          and sections.bottom_rail.sections() == dragged, (sections.top_rail.sections(), sections.bottom_rail.sections()))
    check("the plugin unloads again", qgis.utils.unloadPlugin("filter_mate"))
    settle(1500)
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
