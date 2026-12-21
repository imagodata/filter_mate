"""Audit scene 3 (exploratory, records what it sees): the claims on the row of tabs (the arrows that stop short of the
last tab, a panel out of the dock that leaves the list, a tab chosen from the list that folds) and on the panels window
(which panel the bar of the dock serves, a duo « around » filtered from the banner).

Same harness as scene_1_tabs.py. Writes FM_LAYOUT_GUI_WORK/audit.json and shots/.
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
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QRect, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(60, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
ONLY = [name for name in os.environ.get("FM_AUDIT_ONLY", "").split(",") if name]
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
    LOG.append({"scene": scene, "what": what, "t": round(time.monotonic() - START, 1), **data})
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
    """48 points a kilometre apart, at the same places in every layer: « within 150 m » of a point is the point of the
    same number in the other layers."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer"
                            "&field=name:string(20)", name, "memory")
    features, number = [], 0
    for kind, count in zip(TYPES, COUNTS):
        for _index in range(count):
            number += 1
            item = QgsFeature(memory.fields())
            item.setAttributes([number, kind, number, f"{kind} {number}"])
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number * 1000, 6860000)))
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
            out.append("---")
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
    for name, file in (("Aménités", "amenites"), ("Tourisme", "tourisme"), ("Bâtiments", "batiments"),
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
    modules, sections, panels = dock._fm_modules, dock._fm_sections, dock._fm_panels
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model
    from filter_mate.ui.layout.action_context import active_module_id
    view = sections.view
    window = qgis.utils.iface.mainWindow()
    window.resize(1580, 960)
    settle(600)
    qgis.utils.iface.setActiveLayer(layers["amenites"])
    settle(800)

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    def shown():
        above = [key for key in sections.top_rail.sections() if sections._open_in_stack(key)]
        return (above[0] if above else None), sections.bottom_key()

    def title(key):
        entry = view.row._names.get(key) or view.lower_row._names.get(key)
        return entry[0] if entry else key

    def click(key, row=None):
        row = row or (view.lower_row if view.lower_row.isVisible() and view.lower_row.chip(key) is not None
                      else view.row)
        chip = row.chip(key)
        if chip is not None and not chip.isHidden():
            QTest.mouseClick(chip, Qt.MouseButton.LeftButton)
        else:
            menu = row.more_menu()
            action = next((a for a in menu.actions() if a.objectName() == "action_duo_" + key), None)
            if action is not None:
                action.trigger()
            menu.deleteLater()
        settle(400)

    def held():
        return store.read_modules(project)

    def rows_of(module_id):
        return next(module for module in held() if module["id"] == module_id)["rows"]

    def width(pixels):
        window.resizeDocks([dock], [pixels], Qt.Orientation.Horizontal)
        settle(500)

    def visible(row):
        return [title(k) for k in row._order if row._is_tab(k) and row._chips[k].isVisible()]

    def scene(name, run):
        if ONLY and name not in ONLY:
            return
        try:
            run()
        except Exception:
            ERRORS.append(f"scene {name}: " + traceback.format_exc())
            note(name, "EXCEPTION", trace=traceback.format_exc()[-1800:])
        save()

    def left():
        return {layer.name(): layer.featureCount() for layer in layers.values()}

    def press(name):
        QTest.mouseClick(getattr(dock, f"pushButton_action_{name}"), Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running and not modules.working(), 60)
        settle(900)

    # ------------------------------------------------- W1. a duo « around », filtered in the dock then in the window
    made = {}

    def around():
        width(460)
        QTest.mouseClick(view.row._create, Qt.MouseButton.LeftButton)
        until(lambda: modules.ready.page is not None and (modules.ready.page.cards or not modules.ready.showing()), 15)
        settle(500)
        page = modules.ready.page
        from qgis.PyQt.QtWidgets import QLabel
        names = [[label.text() for label in card.findChildren(QLabel)] for card in page.cards]
        note("W1", "the offers of « + »", names=names, form=page.form(),
             forms=[(str(r.property("fm_form")), r.text(), r.isEnabled()) for r in page.forms])
        shot("W1_0_offers.png")
        if not page.cards:
            return
        QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
        forms = {str(radio.property("fm_form")): radio for radio in page.forms}
        QTest.mouseClick(forms["duo"], Qt.MouseButton.LeftButton, pos=QPoint(8, forms["duo"].height() // 2))
        settle(200)
        QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
        until(lambda: not page.isVisible(), 10)
        settle(1500)
        duos = model.duos(held())
        note("W1", "added", panels=[(m["title"], m["place"], [(r["kind"], r.get("title")) for r in m["rows"]])
                                    for m in held()], duos=duos, notice=page.notice.text())
        if not duos:
            return
        upper, lower = next(iter(duos.items()))
        made.update(upper=upper, lower=lower)
        spatial = next((row for row in rows_of(lower) if row["kind"] == "spatial"), None)
        if spatial is None:
            note("W1", "no spatial filter below", below=rows_of(lower))
            return
        listing = modules.tab(lower).control(spatial["id"]).targets
        listed = listing.model()
        names = [listed.item(n).text() for n in range(listed.rowCount())]
        listing.showPopup()
        settle(500)
        for each in (layers["tourisme"], layers["batiments"]):
            box = listing.view().visualRect(listed.index(names.index(each.name()), 0))
            QTest.mouseClick(listing.view().viewport(), Qt.MouseButton.LeftButton,
                             pos=QPoint(box.left() + 8, box.center().y()))
            settle(200)
        listing.hidePopup()
        settle(900)
        spatial = next(row for row in rows_of(lower) if row["kind"] == "spatial")
        note("W1", "the layers around ticked", targets=[t.get("layer_id") for t in spatial["targets"]],
             metres=spatial["settings"].get("buffer_value"), direct=modules.direct()[1])
        if modules.direct()[1]:
            modules.set_direct(False)
            settle(600)

        def bar(value):
            row = next(row for row in rows_of(upper) if row["kind"] == "chart")
            chart = modules.tab(upper).control(row["id"]).chart
            until(lambda: any(item["value"] == value for item in chart.bars), 10)
            index = next(index for index, item in enumerate(chart.bars) if item["value"] == value)
            QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[index].center().toPoint())
            settle(900)

        click(model.section_key(upper))
        bar("cafe")
        press("filter")
        first = left()
        shot("W1_1_dock_cafe.png")
        bar("bar")
        press("filter")
        second = left()
        note("W1", "in the dock: cafe then bar, Filter each time", cafe=first, bar=second,
             expected="24 then 12 in the layers around")
        # the same gesture in the window
        moved = [panels.to_window(model.section_key(name)) for name in (upper, lower)]
        settle(1500)
        holder = panels._panels_window
        holder.setGeometry(QRect(0, 0, 1500, 850))
        settle(1200)
        note("W1", "the duo in the window", moved=moved, windowed=panels.windowed(),
             zones=holder.zones.active, layout=holder.chosen_layout, active=active_module_id(dock))
        bar("museum")
        state = [(key, modules.panel_state(key[len("module_"):])) for key in panels.windowed()]
        shot("W1_2_window_museum_waits.png", holder)
        holder.action_buttons["filter"].click()
        settle(300)
        until(lambda: idle() and not modules._duos.running and not modules.working(), 60)
        settle(1500)
        third = left()
        note("W1", "in the window: museum, Filter of the banner", states=state, museum=third,
             expected="8 in the layers around", stale=third.get("Tourisme") != 8)
        shot("W1_3_window_filtered.png", holder)
        # and back in the dock, the same gesture again
        panels.attach_all()
        settle(1500)
        click(model.section_key(upper))
        bar("atm")
        press("filter")
        note("W1", "back in the dock: atm, Filter", atm=left(), expected="4 in the layers around")
        modules.act(upper, "unfilter")
        settle(300)
        until(lambda: idle() and not modules._duos.running and not modules.working(), 60)
        settle(900)
        note("W1", "unfiltered", left=left())
    scene("W1", around)

    # ------------------------------------------------- W2. which panel the bar of the dock serves, the window open
    def served():
        width(460)
        ids = [modules.create(f"Colonne {n}", place="top", widget=dict(
            kind="stat", layer=layers["routes"].id(), aggregate="count", title="Nombre")) for n in (1, 2)]
        settle(900)
        click("exploring")
        settle(500)
        before = (shown(), active_module_id(dock))
        panels.all_to_window()
        settle(1500)
        holder = panels._panels_window
        zones = (holder.zones.active, holder.chosen_layout, shown(), active_module_id(dock))
        holder.layout_buttons["columns"].click()
        settle(1200)
        columns = (holder.zones.active, holder.chosen_layout, shown(), active_module_id(dock))
        holder.showMinimized()
        settle(800)
        holder.showNormal()
        settle(1200)
        restored = (shown(), active_module_id(dock))
        note("W2", "the panel the bar of the dock serves", before=before, zones=zones, columns=columns,
             restored=restored, titles={m["id"]: m["title"] for m in held()},
             filter_tip=dock.pushButton_action_filter.toolTip())
        shot("W2_dock_with_window_in_columns.png")
        shot("W2_window_columns.png", holder)
        # T2: one panel alone left in the window, the others back
        holder.layout_buttons["zones"].click()
        settle(600)
        panels.attach_all()
        settle(1200)
        key = model.section_key(ids[0])
        panels.to_window(key)
        settle(1200)
        menu = view.row.more_menu()
        note("T2", "one panel in the window, the others in the dock", windowed=panels.windowed(),
             tabs=visible(view.row), listed=[e["text"] for e in dump_menu(menu) if isinstance(e, dict)],
             button_tip=view.row._window_button.toolTip(), holds_all=panels.window_holds_all())
        menu.deleteLater()
        shot("T2_one_in_window.png")
        panels.toggle_window()
        settle(1500)
        note("T2", "the window button clicked in that state", windowed=panels.windowed(),
             holds_all=panels.window_holds_all(), tabs=visible(view.row))
        panels.attach_all()
        settle(1200)
        made["columns"] = ids
    scene("W2", served)

    # ---------------------------------------------------------------- T1. the arrows up to the last tab, by width
    def arrows():
        for n in range(1, 11):
            modules.create(f"Panneau {n}", place="top", widget=dict(
                kind="stat", layer=layers["routes"].id(), aggregate="count", title="Nombre"))
        settle(1500)
        row = view.row
        tabs = [k for k in row._order if row._is_tab(k)]
        last = tabs[-1]
        note("T1", "the tabs", count=len(tabs), names=[title(k) for k in tabs],
             window_button=row._window_button.isVisible() or row._window_away)
        out = []
        for pixels in range(330, 720, 15):
            width(pixels)
            click("exploring")
            guard = 0
            while row.scroll(-1) and guard < 80:
                guard += 1
            steps = 0
            while row.scroll(1) and steps < 80:
                steps += 1
                QCoreApplication.processEvents()
            settle(120)
            chip = row._chips[last]
            out.append(dict(width=dock.width(), stepped=row._stepped, steps=steps, stuck=steps >= 80,
                            last_seen=chip.isVisible(), after=[title(k) for k in row._after],
                            shown=visible(row), window=("btn" if row._window_button.isVisible() else
                                                        "list" if row._window_away else "none")))
            if steps >= 80 or (row._stepped and not chip.isVisible()):
                shot(f"T1_{dock.width()}_end_of_scroll.png")
        note("T1", "« › » to the end, at each width", runs=out,
             short=[r["width"] for r in out if r["stepped"] and not r["last_seen"]])
        # by the wheel as a hand does: is the last one ever reached with real clicks on « › »?
        width(430)
        click("exploring")
        guard = 0
        while row.scroll(-1) and guard < 80:
            guard += 1
        forward = row._steps[1] if len(row._steps) > 1 else None
        clicks = 0
        while forward is not None and forward.isVisible() and forward.isEnabled() and clicks < 40:
            QTest.mouseClick(forward, Qt.MouseButton.LeftButton)
            settle(60)
            clicks += 1
        note("T1", "« › » clicked until it greys, at 430 px", clicks=clicks,
             still_on=bool(forward is not None and forward.isEnabled()), last_seen=row._chips[last].isVisible(),
             shown=visible(row), after=[title(k) for k in row._after])
        shot("T1_430_clicked.png")
        # T3: the chain open, the open upper tab scrolled out, then chosen from the list
        view._apart_asked(True)
        settle(700)
        click(tabs[1])
        settle(400)
        before = shown()
        guard = 0
        while row.scroll(1) and guard < 80:
            guard += 1
        settle(200)
        hidden = not row._chips[tabs[1]].isVisible()
        menu = row.more_menu()
        action = next((a for a in menu.actions() if a.objectName() == "action_duo_" + tabs[1]), None)
        if action is not None:
            action.trigger()
        menu.deleteLater()
        settle(600)
        note("T3", "chain open: the open tab scrolled out, then chosen from the list", open_before=before,
             scrolled_out=hidden, open_after=shown(), folded=shown()[0] != before[0])
        shot("T3_after_list.png")
        view._apart_asked(False)
        settle(500)
    scene("T1", arrows)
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
    ERRORS.append("watchdog: more than ten minutes")
    save()
    os._exit(2)


QTimer.singleShot(10 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
