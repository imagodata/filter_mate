"""Audit scene (exploratory, records what it sees; no pass/fail): the row of tabs, drags, the chain, menus, moves.

Same harness as tests/qgis_headless/check_panel_tabs.py (FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).
Writes FM_LAYOUT_GUI_WORK/audit.json and shots/.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(60, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
LOG, ERRORS = [], []
START = time.monotonic()
TYPES = ("cafe", "bar", "museum", "atm")
COUNTS = (24, 12, 8, 4)


def save():
    (WORK / "audit.json").write_text(json.dumps(
        {"qgis": Qgis.QGIS_VERSION, "log": LOG, "errors": ERRORS,
         "elapsed": round(time.monotonic() - START, 1)}, indent=1, ensure_ascii=False, default=str), encoding="utf-8")


def note(scene, what, **data):
    LOG.append({"scene": scene, "what": what, **data})
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(f"PASS {scene}: {what}\n")
    save()


def exception(kind, value, tb, *_args, **_kwargs):
    ERRORS.append("".join(traceback.format_exception(kind, value, tb)))
    save()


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


def places(name, file):
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer"
                            "&field=old:integer", name, "memory")
    features, number = [], 0
    for kind, count in zip(TYPES, COUNTS):
        for index in range(count):
            number += 1
            item = QgsFeature(memory.fields())
            item.setAttributes([number, kind, number, index % 2])
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000)))
            features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / f"{file}.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def dump_menu(menu, depth=0):
    out = []
    for action in menu.actions():
        if action.isSeparator():
            out.append("-" * 3)
            continue
        entry = {"text": action.text(), "name": action.objectName(), "on": action.isEnabled()}
        if action.isCheckable():
            entry["checked"] = action.isChecked()
        if action.menu() is not None and depth < 2:
            entry["sub"] = dump_menu(action.menu(), depth + 1)
        out.append(entry)
    return out


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = True
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project = QgsProject.instance()
    layers = {}
    for name, file in (("Aménités", "amenites"), ("Tourisme et monuments", "tourisme"), ("Bâtiments", "batiments"),
                       ("Routes", "routes")):
        layers[file] = places(name, file)
        project.addMapLayer(layers[file])
    qgis.utils.updateAvailablePlugins()
    assert qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate")
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    assert until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                 and plugin.app.dockwidget.widgets_initialized and idle())
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model
    view = sections.view
    window = qgis.utils.iface.mainWindow()
    window.resize(1580, 960)
    settle(600)

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    def title(key):
        entry = view.row._names.get(key) or view.lower_row._names.get(key)
        return entry[0] if entry else key

    def row_state(row):
        chips = []
        for key in row._order:
            chip = row._chips[key]
            chips.append({"key": key, "name": title(key), "vis": chip.isVisible(), "text": chip.text(),
                          "w": chip.width(), "x": chip.x(), "checked": chip.isChecked(),
                          "icon": not chip.icon().isNull(), "count": chip.count() if hasattr(chip, "count") else 0,
                          "tip": chip.toolTip()})
        shown = [c for c in chips if c["vis"]]
        used = sum(c["w"] for c in shown) + 4 * max(0, len(shown) - 1)
        buttons = [b for b in (row._more, row._create, row._window_button, *row._steps) if b.isVisible()]
        used += sum(b.width() + 4 for b in buttons)
        return {"width": row.width(), "used": used, "free": row.width() - used, "chips": chips,
                "over": [title(k) for k in row._over], "stepped": row._stepped,
                "before": [title(k) for k in row._before], "after": [title(k) for k in row._after],
                "window_btn": row._window_button.isVisible(), "window_away": row._window_away,
                "more": row._more.isVisible(), "create": row._create.isVisible(), "current": row.current()}

    def brief(state):
        return " | ".join((("[" if c["checked"] else "") + (c["text"] or ("<icon>" if c["icon"] else "<EMPTY>"))
                           + ("]" if c["checked"] else "") + (f"({c['count']})" if c["count"] else ""))
                          for c in state["chips"] if c["vis"]) + (
            "  ‹›" if state["stepped"] else "") + (
            f"  hidden={state['over']} "
            f"win={'btn' if state['window_btn'] else 'list' if state['window_away'] else 'none'} free={state['free']}")

    def shown():
        above = [key for key in sections.top_rail.sections() if sections._open_in_stack(key)]
        return (above[0] if above else None), sections.bottom_key()

    def click(key, row=None):
        row = row or view.row
        chip = row.chip(key)
        if chip is not None and not chip.isHidden():
            QTest.mouseClick(chip, Qt.MouseButton.LeftButton)
        else:
            menu = row.more_menu()
            action = next((a for a in menu.actions() if a.objectName() == "action_duo_" + key), None)
            if action is not None:
                action.trigger()
            menu.deleteLater()
        settle(350)

    def links():
        saved = store.read_modules(project)
        titles = {m["id"]: m["title"] for m in saved}
        return {"duos": {titles[a]: titles[b] for a, b in model.duos(saved).items()},
                "explorers": [titles[i] for i in model.explorers(saved)],
                "places": {m["title"] + "#" + m["id"]: m["place"] for m in saved}}

    def tab_names(row=None):
        row = row or view.row
        return [title(k) for k in row._order if row._is_tab(k)]

    def undo_lines():
        from filter_mate.ui.widgets.undo_line import UndoLine
        return [line.text() for line in dock.findChildren(UndoLine) if line.isVisible()]

    def statuses():
        out = {}
        for module in store.read_modules(project):
            tab = modules.tab(module["id"])
            label = getattr(tab, "status", None) or getattr(tab, "_status", None)
            try:
                text = label.text() if label is not None and label.isVisible() else ""
            except Exception:
                text = ""
            if text:
                out[module["title"]] = text
        return out

    def scene(name, run):
        try:
            run()
        except Exception:
            ERRORS.append(f"scene {name}: " + traceback.format_exc())
            note(name, "EXCEPTION", trace=traceback.format_exc()[-1500:])
        save()

    # ---------------------------------------------------------------------------------------------------- the project
    ids = {}

    def build():
        am, to, ba, ro = (layers[k] for k in ("amenites", "tourisme", "batiments", "routes"))
        ids["amenites"] = modules.create("Aménités", place="top", mate="filtering", widget=dict(
            kind="chart", layer=am.id(), field="type", shape="bars", title="Types"))
        ids["resultats"] = modules.create("Résultats tourisme", widget=dict(
            kind="values", layer=to.id(), field="type", title="Types"))
        ids["tourisme"] = modules.create("Tourisme et monuments", place="top", mate=ids["resultats"], widget=dict(
            kind="stat", layer=to.id(), aggregate="count", title="Nombre"))
        ids["batiments"] = modules.create("Bâtiments", widget=dict(
            kind="values", layer=ba.id(), field="type", title="Types"))
        ids["routes"] = modules.create("Routes", place="top", widget=dict(
            kind="stat", layer=ro.id(), aggregate="count", title="Nombre"))
        settle(900)
        note("build", "panels", links=links(), tabs=tab_names())
    scene("build", build)
    key = {name: model.section_key(i) for name, i in ids.items()}

    # ------------------------------------------------------------------------------------- A. the row at real widths
    def widths():
        for width in (300, 380, 430, 520):
            window.resizeDocks([dock], [width], Qt.Orientation.Horizontal)
            settle(600)
            for name in ("exploring", "amenites", "tourisme", "batiments", "routes", "agent", "exporting"):
                target = key.get(name, name)
                click(target)
                state = row_state(view.row)
                note("A", f"{dock.width()}px open={name}", brief=brief(state), state=state, shown=shown())
                shot(f"A_{dock.width()}_{name}.png")
            click("exploring")
    scene("A", widths)

    # ---------------------------------------------------------------------------------------------- H. keyboard walk
    def walk():
        window.resizeDocks([dock], [380], Qt.Orientation.Horizontal)
        settle(500)
        click("exploring")
        seen = []
        for _ in range(9):
            moved = view.step(True)
            settle(300)
            seen.append((title(view.row.current() or ""), moved, shown()))
        note("H", "Ctrl+PgDown walk at 380", walk=seen, order=view.row.walk())
    scene("H", walk)

    # ------------------------------------------------------------------------------------------- B. dragging the tabs
    def drags():
        window.resizeDocks([dock], [640], Qt.Orientation.Horizontal)
        settle(600)
        click(key["tourisme"])
        row = view.row
        note("B", "before", tabs=tab_names(), state=brief(row_state(row)), links=links())
        shot("B_0_before.png")

        def drop(name, target, after=False):
            chip = row.chip(key[target])
            x = chip.geometry().right() - 2 if after else chip.geometry().left() + 2
            before = tab_names()
            taken = row.drop(key[name], x, row)
            settle(500)
            note("B", f"drop {name} {'after' if after else 'before'} {target}", taken=taken, before=before,
                 after=tab_names(), changed=before != tab_names(), statuses=statuses(), links=links())
        drop("batiments", "amenites")            # a lower panel alone, dropped before the first tab
        shot("B_1_lower_first.png")
        drop("amenites", "batiments", after=True)  # an upper panel dropped after the lower one alone
        shot("B_2_upper_last.png")
        drop("routes", "amenites")                # an upper panel alone before another upper one
        shot("B_3_routes_first.png")
        drop("tourisme", "routes")                # a duo before
        note("B", "after all", tabs=tab_names(), rails=(sections.top_rail.sections(), sections.bottom_rail.sections()))
    scene("B", drags)

    # ---------------------------------------------------------------------------------------------- D0. the menus
    def menus():
        panels = dock._fm_panels
        for name in ("amenites", "tourisme", "resultats", "batiments", "routes", "exploring", "filtering"):
            target = key.get(name, name)
            menu = panels.build_menu(target, dock)
            note("M", f"menu of {name}", entries=dump_menu(menu) if menu is not None else None)
            if menu is not None:
                menu.deleteLater()
    scene("M", menus)

    # ---------------------------------------------------------------------------------------------- C. the chain
    def chain():
        window.resizeDocks([dock], [380], Qt.Orientation.Horizontal)
        settle(500)
        click(key["tourisme"])
        note("C", "duo open", shown=shown(), chain_tip=view.chain.toolTip(), links=links(), tabs=tab_names())
        shot("C_0_duo.png")
        QTest.mouseClick(view.chain, Qt.MouseButton.LeftButton)
        settle(600)
        note("C", "chain opened", apart=view.apart, upper=brief(row_state(view.row)),
             lower=brief(row_state(view.lower_row)), chain_tip=view.chain.toolTip(), shown=shown())
        shot("C_1_apart.png")
        click(key["batiments"], view.lower_row)
        note("C", "lower tab Bâtiments chosen", shown=shown(), chain_tip=view.chain.toolTip(),
             lower=brief(row_state(view.lower_row)))
        shot("C_2_other_lower.png")
        QTest.mouseClick(view.chain, Qt.MouseButton.LeftButton)
        settle(700)
        note("C", "chain closed on Tourisme + Bâtiments", apart=view.apart, links=links(), tabs=tab_names(),
             undo=undo_lines(), statuses=statuses(), shown=shown(), row=brief(row_state(view.row)))
        shot("C_3_linked.png")
        QTest.qWait(9000)
        settle(300)
        note("C", "9 s later", undo=undo_lines(), tabs=tab_names(), row=brief(row_state(view.row)))
        shot("C_4_later.png")
        # the entry of the list: parts, a lower panel chosen, joined again
        before = links()
        view._apart_asked(True)
        settle(500)
        click(key["resultats"], view.lower_row)
        shot("C_5_list_apart.png")
        seen = shown()
        view._apart_asked(False)
        settle(600)
        note("C", "list entry: apart, Résultats chosen below, joined", seen_apart=seen, shown_after=shown(),
             links_same=before == links(), links=links(), row=brief(row_state(view.row)), undo=undo_lines())
        shot("C_6_list_joined.png")
    scene("C", chain)

    # --------------------------------------------------------------------------------- D. moved to the other stack
    def flip(name):
        """What « Move to the top / bottom » did, gone from the menu since lot 3 of the proposal: a chip dragged to the
        other rail still does it (``ModulesController.move``)."""
        place = next(item["place"] for item in modules.modules() if item["id"] == ids[name])
        try:
            modules.move(ids[name], "bottom" if place == "top" else "top")
        except Exception as exc:  # a refusal (ModuleError) is noted and the scene goes on, as the menu did
            note("D", "move of " + name + " refused", error=str(exc))

    def moves():
        click(key["tourisme"])
        before = links()
        flip("tourisme")
        settle(700)
        note("D", "upper half of a duo moved to the bottom", before=before, after=links(), tabs=tab_names(),
             undo=undo_lines(), statuses=statuses(), shown=shown(), row=brief(row_state(view.row)))
        shot("D_1_upper_moved_down.png")
        flip("tourisme")
        settle(700)
        note("D", "and moved back to the top", after=links(), tabs=tab_names(), undo=undo_lines(), shown=shown())
        shot("D_2_moved_back.png")
        before = links()
        flip("amenites")
        settle(700)
        note("D", "panel above FILTERING moved to the bottom", before=before, after=links(), tabs=tab_names(),
             undo=undo_lines(), statuses=statuses(), shown=shown())
        shot("D_3_explorer_moved_down.png")
        flip("amenites")
        settle(700)
        note("D", "and back", after=links(), tabs=tab_names(), shown=shown())
    scene("D", moves)

    # ------------------------------------------------------------------------------------------ G. apart and narrow
    def apart_narrow():
        window.resizeDocks([dock], [300], Qt.Orientation.Horizontal)
        settle(500)
        view._apart_asked(True)
        settle(600)
        note("G", "apart at the narrowest", upper=brief(row_state(view.row)), lower=brief(row_state(view.lower_row)),
             upper_state=row_state(view.row), lower_state=row_state(view.lower_row))
        shot("G_1_apart_narrow.png")
        menu = view.row.more_menu()
        note("G", "list of the upper row", entries=dump_menu(menu))
        menu.deleteLater()
        view._apart_asked(False)
        settle(500)
    scene("G", apart_narrow)

    # ------------------------------------------------------------------------------------------ F. the panels window
    def to_window():
        window.resizeDocks([dock], [380], Qt.Orientation.Horizontal)
        settle(500)
        click(key["tourisme"])
        before = (tab_names(), links(), shown())
        panels = dock._fm_panels
        panels.toggle_window()
        settle(1500)
        tops = [w for w in QApplication.topLevelWidgets() if w.isVisible() and w is not window]
        note("F", "all panels in the window", dock_row=brief(row_state(view.row)), shown=shown(),
             windows=[(w.objectName(), w.windowTitle(), w.width(), w.height()) for w in tops],
             holds_all=panels.window_holds_all())
        shot("F_1_dock_while_windowed.png")
        for index, top in enumerate(tops):
            if "anel" in top.windowTitle() or "anneau" in top.windowTitle() or "FilterMate" in top.windowTitle():
                shot(f"F_2_window_{index}.png", top)
        menu = view.row.more_menu()
        note("F", "list while windowed", entries=dump_menu(menu))
        menu.deleteLater()
        panels.toggle_window()
        settle(1500)
        after = (tab_names(), links(), shown())
        note("F", "back to the dock", same_tabs=before[0] == after[0], same_links=before[1] == after[1],
             shown_before=before[2], shown_after=after[2], row=brief(row_state(view.row)))
        shot("F_3_back.png")
    scene("F", to_window)
    note("end", "done", errors=len(ERRORS))


def run():
    try:
        main()
    except Exception:
        exception(*sys.exc_info())
    save()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


def watchdog():
    ERRORS.append("watchdog: more than eight minutes")
    save()
    os._exit(2)


QTimer.singleShot(8 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
