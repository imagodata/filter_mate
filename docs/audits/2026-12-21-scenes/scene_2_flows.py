"""Audit scene 2 (exploratory, records what it sees): the « + » page, a panel built by hand, the chooser of EXPLORING
beside the widgets of a panel, and the claims of the code review that only a QGIS can settle.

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
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPointF, QSettings, Qt, QTimer
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (QAbstractButton, QApplication, QComboBox, QDialog, QLabel, QLineEdit,
                                 QScrollArea)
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


def texts(widget):
    """What a widget says: its labels, buttons, radios, in the order found."""
    out = []
    for child in widget.findChildren((QLabel, QAbstractButton, QLineEdit, QComboBox)):
        if not child.isVisibleTo(widget):
            continue
        if isinstance(child, QComboBox):
            out.append({"combo": [child.itemText(i) for i in range(child.count())][:12], "current": child.currentText(),
                        "name": child.objectName()})
        elif isinstance(child, QLineEdit):
            out.append({"edit": child.text(), "placeholder": child.placeholderText(), "name": child.objectName()})
        else:
            text = child.text()
            if text or child.toolTip():
                out.append({type(child).__name__: text, "tip": child.toolTip(), "name": child.objectName(),
                            "on": child.isEnabled(),
                            **({"checked": child.isChecked()} if isinstance(child, QAbstractButton)
                               and child.isCheckable() else {})})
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
    from filter_mate.ui.widgets.undo_line import UndoLine, shown_line
    view = sections.view
    window = qgis.utils.iface.mainWindow()
    window.resize(1580, 960)
    settle(600)
    editor = getattr(dock, "_fm_layout_editor", None)

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    def shown():
        above = [key for key in sections.top_rail.sections() if sections._open_in_stack(key)]
        return (above[0] if above else None), sections.bottom_key()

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

    def titles():
        return sorted(module["title"] for module in held())

    def links():
        saved = held()
        names = {m["id"]: m["title"] for m in saved}
        return {"duos": {names[a]: names[b] for a, b in model.duos(saved).items()},
                "explorers": [names[i] for i in model.explorers(saved)],
                "places": {m["title"] + "#" + m["id"]: m["place"] for m in saved}}

    def undo_lines():
        return [(line.text(), line.button.isVisible()) for line in dock.findChildren(UndoLine) if line.isVisible()]

    def tab_names():
        return [(view.row._names.get(k) or ("?",))[0] for k in view.row._order if view.row._is_tab(k)]

    def scene(name, run):
        if ONLY and name not in ONLY:
            return
        try:
            run()
        except Exception:
            ERRORS.append(f"scene {name}: " + traceback.format_exc())
            note(name, "EXCEPTION", trace=traceback.format_exc()[-1800:])
        save()

    def width(pixels):
        window.resizeDocks([dock], [pixels], Qt.Orientation.Horizontal)
        settle(600)

    width(400)
    dock.current_layer_before = getattr(dock, "current_layer", None)
    qgis.utils.iface.setActiveLayer(layers["amenites"])
    settle(900)

    # ------------------------------------------------------------------------------------- P. « + » and a panel by hand
    made = {}

    def plus():
        started = time.monotonic()
        QTest.mouseClick(view.row._create, Qt.MouseButton.LeftButton)
        settle(200)
        page = modules.ready.page
        note("P", "« + » clicked", showing=modules.ready.showing(), intro=page.intro.text() if page else None)
        shot("P_0_reading.png")
        until(lambda: bool(page.cards) or "No duo" in page.intro.text() or time.monotonic() - started > 20, 25)
        settle(400)
        area = page.findChild(QScrollArea)
        bar = area.verticalScrollBar() if area is not None else None
        note("P", "the page of « + »", seconds=round(time.monotonic() - started, 1), said=texts(page),
             cards=len(page.cards), forms=[(r.text(), r.isEnabled(), r.isChecked()) for r in page.forms],
             scroll=(bar.maximum(), bar.pageStep()) if bar is not None else None,
             hand_in_view=not page.hand.visibleRegion().isEmpty(), page_size=(page.width(), page.height()))
        shot("P_1_plus_page.png")
        if bar is not None and bar.maximum():
            bar.setValue(bar.maximum())
            shot("P_1b_plus_page_bottom.png")
        # by hand
        QTest.mouseClick(page.hand, Qt.MouseButton.LeftButton)
        settle(600)
        dialog = next((d for d in dock.findChildren(QDialog, "dialog_module_editor") if d.isVisible()), None)
        note("P", "« Build one by hand »", dialog=dialog is not None,
             modal=dialog.isModal() if dialog else None, size=(dialog.width(), dialog.height()) if dialog else None,
             said=texts(dialog) if dialog else None, where=dialog.where.text() if dialog else None,
             save_on=dialog._save.isEnabled() if dialog else None)
        if dialog is None:
            return
        shot("P_2_dialog.png", dialog)
        dialog.title.setText("Commerces")
        settle(200)
        choices = []
        for index in range(dialog.source.count()):
            dialog.source.setCurrentIndex(index)
            settle(100)
            choices.append((dialog.source.itemText(index), dialog.where.text()))
        dialog.source.setCurrentIndex(0)
        note("P", "« Start with » and where it says the panel goes", choices=choices)
        before = [m["id"] for m in held()]
        dialog.submitted.emit()
        settle(1200)
        new = [m for m in held() if m["id"] not in before]
        made["hand"] = new[0]["id"] if new else ""
        tab = modules.tab(made["hand"]) if new else None
        note("P", "created", new=[(m["title"], m["place"], m.get("duo"), len(m["rows"])) for m in new],
             editing=getattr(editor, "editing", None), shown=shown(), tabs=tab_names(), links=links(),
             said=texts(tab) if tab is not None else None)
        shot("P_3_empty_panel.png")
        # the first widget: what the empty panel offers
        if tab is not None:
            QTest.mouseClick(tab.add_widget, Qt.MouseButton.LeftButton)
            settle(700)
            menus = [m for m in QApplication.topLevelWidgets() if m.inherits("QMenu") and m.isVisible()]
            note("P", "« add a widget » clicked", menus=[[a.text() for a in m.actions()] for m in menus],
                 draft=modules._inline.draft(made["hand"]) is not None)
            for index, menu in enumerate(menus):
                shot(f"P_4_add_menu_{index}.png", menu)
                menu.close()
            form = modules._inline.draft(made["hand"])
            if form is None:
                form = modules.edit_widget(made["hand"])
                settle(600)
            if form is not None:
                note("P", "the form of a new widget", said=texts(form), valid=form.is_valid(),
                     kinds=[form.kind.itemText(i) for i in range(form.kind.count())])
                shot("P_5_widget_form.png")
    scene("P", plus)

    # --------------------------------------------------------------------- M1. Escape in the form of a new widget
    def escape():
        module_id = made.get("hand")
        if not module_id:
            return
        form = modules._inline.draft(module_id)
        if form is None:
            form = modules.edit_widget(module_id)
            settle(600)
        rows = len(next(m for m in held() if m["id"] == module_id)["rows"])
        form.title.setFocus()
        settle(100)
        form.title.setText("Brouillon")
        state = (getattr(editor, "editing", None), form.is_valid(), QApplication.focusWidget() is form.title)
        QTest.keyClick(form.title, Qt.Key.Key_Escape)
        settle(800)
        after = next((m for m in held() if m["id"] == module_id), None)
        tab = modules.tab(module_id)
        note("M1", "Escape typed in the title of a new widget's form", before=state,
             editing_after=getattr(editor, "editing", None), rows_before=rows,
             rows_after=len(after["rows"]) if after else None,
             status=[lab.text() for lab in (tab.findChildren(QLabel) if tab else []) if lab.isVisible()
                     and ("ncomplete" in lab.text() or "ncomplet" in lab.text() or "saved" in lab.text())])
        shot("M1_after_escape.png")
        if getattr(editor, "editing", False):
            editor.finish()
            settle(600)
    scene("M1", escape)

    # ------------------------------------------------------- X. the chooser of EXPLORING beside the widgets of a panel
    def choosers():
        width(430)
        if getattr(editor, "editing", False):
            editor.finish()
            settle(500)
        click("exploring")
        settle(600)
        shot("X_1_exploring_one.png")
        segments = [s for s in dock.findChildren(QAbstractButton) if s.text() in ("Plusieurs", "Several")
                    and s.isVisible()]
        note("X", "EXPLORING, one", segments=len(segments))
        if segments:
            QTest.mouseClick(segments[0], Qt.MouseButton.LeftButton)
            settle(900)
            shot("X_2_exploring_several.png")
        am = layers["amenites"]
        made["pick"] = modules.create("Choisir (panneau)", place="top", mate="filtering", widget=dict(
            kind="pick", layer=am.id(), key="id", field="type", title="Aménité"))
        settle(600)
        try:
            modules.save_widget(made["pick"], dict(kind="values", layer=am.id(), field="type", title="Types"))
        except Exception as exc:
            note("X", "values refused", error=str(exc))
        settle(900)
        click(model.section_key(made["pick"]))
        settle(900)
        tab = modules.tab(made["pick"])
        note("X", "a panel with « pick » and « values »", rows=[(r["kind"], r.get("title")) for r in tab.widgets()],
             said=texts(tab)[:40], shown=shown())
        shot("X_3_panel_pick_values.png")
    scene("X", choosers)

    # ------------------------------------------------------------------------------------- V. duos: D10, D7, D3
    def duo_claims():
        width(430)
        am, to = layers["amenites"], layers["tourisme"]
        low = modules.create("Bas seul", widget=dict(kind="values", layer=to.id(), field="type", title="Types"))
        top = modules.create("Haut FILTERING", place="top", mate="filtering", widget=dict(
            kind="chart", layer=am.id(), field="type", shape="bars", title="Types"))
        settle(900)
        click(model.section_key(top))
        settle(500)
        before = (shown(), view.chain.toolTip(), links()["explorers"], getattr(view, "explorer", lambda: None)())
        shot("V_1_above_filtering.png")
        modules.set_mate(top, "")
        settle(800)
        note("D10", "« Opens with ▸ No other panel » on the panel shown above FILTERING", before=before,
             after=(shown(), view.chain.toolTip(), links()["explorers"], getattr(view, "explorer", lambda: None)()),
             undo=undo_lines())
        shot("V_2_mate_none.png")
        # D7: chain open, EXPLORING above, a custom panel below, then the chain clicked
        click("exploring")
        settle(400)
        view._apart_asked(True)
        settle(600)
        click(model.section_key(low), view.lower_row)
        settle(500)
        tip, seen = view.chain.toolTip(), shown()
        shot("V_3_exploring_over_custom.png")
        QTest.mouseClick(view.chain, Qt.MouseButton.LeftButton)
        settle(800)
        note("D7", "chain clicked with EXPLORING above and a custom panel below", tip=tip, shown_before=seen,
             shown_after=shown(), apart=view.apart, links=links(), undo=undo_lines())
        shot("V_4_chain_clicked.png")
        if view.apart:
            view._apart_asked(False)
            settle(400)
        # D3: « Opens with » another panel, on a panel already in a duo: is an undo offered?
        up = modules.create("Haut duo", place="top", mate=low, widget=dict(
            kind="stat", layer=to.id(), aggregate="count", title="Nombre"))
        other = modules.create("Autre bas", widget=dict(kind="values", layer=am.id(), field="type", title="Types"))
        settle(900)
        before = links()
        modules.set_mate(up, other)
        settle(800)
        note("D3", "« Opens with ▸ another panel » on a panel in a duo", before=before["duos"], after=links()["duos"],
             undo=undo_lines())
        made.update(low=low, top=top, up=up, other=other)
    scene("V", duo_claims)

    # ------------------------------------------------------------------------------------ S. the handle: S3, S2
    def handle_claims():
        from filter_mate.ui.config import UIConfig
        splitter = dock.splitter_main
        click("exploring")
        settle(600)
        try:
            profile = UIConfig.get_profile_name()
        except Exception as exc:
            profile = repr(exc)
        auto = splitter.sizes()
        note("S", "the splitter", profile=profile, collapsible=splitter.childrenCollapsible(), sizes=auto,
             screen=(QApplication.primaryScreen().size().width(), QApplication.primaryScreen().size().height()),
             fits=QSettings().value("FilterMate/splitter_fits"), row_in_top=splitter.isAncestorOf(view.row))

        def drag(to_y):
            grip = splitter.handle(1)
            start = QPointF(grip.width() / 2, grip.height() / 2)
            end = QPointF(grip.width() / 2, to_y)
            for kind, at, button, buttons in (
                    (QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton),
                    (QEvent.Type.MouseMove, end, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
                    (QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)):
                event = QMouseEvent(kind, at, QPointF(grip.mapToGlobal(at.toPoint())), button, buttons,
                                    Qt.KeyboardModifier.NoModifier)
                QApplication.sendEvent(grip, event)
                settle(120)
            settle(500)

        # S2: AGENT above FILTERING, the handle pulled once; back to EXPLORING + FILTERING
        click("agent")
        settle(600)
        seen = shown()
        agent_auto = splitter.sizes()
        drag(-120)
        agent_pulled = splitter.sizes()
        click("exploring")
        settle(900)
        note("S2", "the handle pulled once under AGENT, then back to EXPLORING + FILTERING", shown_agent=seen,
             agent_auto=agent_auto, agent_pulled=agent_pulled, exploring_before=auto, exploring_after=splitter.sizes(),
             fits=QSettings().value("FilterMate/splitter_fits"), shown=shown())
        shot("S2_back_to_exploring.png")
        # S3: the handle pulled far above the top
        drag(-2000)
        sizes = splitter.sizes()
        note("S3", "the handle pulled far above the top", sizes=sizes, row_visible=view.row.isVisible(),
             row_seen=not view.row.visibleRegion().isEmpty(), chain_seen=not view.chain.visibleRegion().isEmpty(),
             top_height=splitter.widget(0).height())
        shot("S3_pulled_up.png")
        click("exporting")
        settle(400)
        click("exploring")
        settle(700)
        note("S3", "after another tab and back", sizes=splitter.sizes(),
             row_seen=not view.row.visibleRegion().isEmpty())
        shot("S3_back.png")
        grip = splitter.handle(1)
        QTest.mouseDClick(grip, Qt.MouseButton.LeftButton)
        settle(700)
        note("S3", "after a double click on the handle", sizes=splitter.sizes(),
             fits=QSettings().value("FilterMate/splitter_fits"))
    scene("S", handle_claims)

    # ------------------------------------------------------------- D1. twins merged with « Filter directly », then Undo
    def twins_direct():
        width(430)
        shops, trees = layers["batiments"], layers["routes"]
        filter_button = dock.pushButton_action_filter

        def press_filter():
            QTest.mouseClick(filter_button, Qt.MouseButton.LeftButton)
            settle(200)
            until(lambda: idle() and not modules.working(), 30)
            settle(700)

        def low(module_id, layer, value):
            module = next(module for module in held() if module["id"] == module_id)
            row = next(row for row in module["rows"] if row["kind"] == "range" and row["layer_id"] == layer.id())
            ranged = modules.tab(module_id).control(row["id"])
            ranged.low.setValue(value)
            ranged.flush()
            settle(800)

        ids = {}
        for name, place, widget in (
                ("T Types", "bottom", dict(kind="values", layer=shops.id(), field="type", title="Types")),
                ("Jumeaux", "top", dict(kind="range", layer=shops.id(), field="stars", title="Stars")),
                ("T Quality", "bottom", dict(kind="stat", layer=trees.id(), aggregate="count", title="Count")),
                ("Jumeaux ", "top", dict(kind="range", layer=trees.id(), field="stars", title="Trees"))):
            mate = {"Jumeaux": ids.get("T Types", ""), "Jumeaux ": ids.get("T Quality", "")}.get(name, "")
            ids[name] = modules.create(name, place=place, mate=mate, widget=widget)
            settle(500)
        kept, gone = ids["Jumeaux"], ids["Jumeaux "]
        if view.apart:
            view.set_apart(False)
            settle(400)
        click(model.section_key(kept))
        low(kept, shops, 13)
        press_filter()
        click(model.section_key(gone))
        low(gone, trees, 40)
        press_filter()
        note("D1", "each twin filtered its layer", shops=(shops.featureCount(), shops.subsetString()),
             trees=(trees.featureCount(), trees.subsetString()))
        modules.set_direct(True)
        settle(1200)
        until(lambda: idle() and not modules.working(), 30)
        note("D1", "« Filter directly » on", direct=modules.direct()[1],
             shops=shops.featureCount(), trees=trees.featureCount())
        until(lambda: modules.twins.note(gone) is not None, 6)
        twin = modules.twins.note(gone)
        if twin is None:
            note("D1", "no twin note", notes=[modules.twins.note(n) is not None for n in (kept, gone)])
            return
        said = twin.text.text()
        count_before = len(held())
        QTest.mouseClick(twin.buttons["merge"], Qt.MouseButton.LeftButton)
        settle(300)
        line = shown_line(modules.tab(kept)) if modules.tab(kept) is not None else None
        first = (line.text(), line.button.isVisible()) if line is not None else None
        shot("D1_1_merged.png")
        QTest.qWait(1600)  # the pass a panel that filters directly starts by itself
        until(lambda: idle() and not modules.working(), 30)
        settle(600)
        line = shown_line(modules.tab(kept)) if modules.tab(kept) is not None else None
        waited = (line.text(), line.button.isVisible(), line.offers()) if line is not None else None
        trees_merged = (trees.featureCount(), trees.subsetString())
        if line is not None and line.button.isVisible():
            QTest.mouseClick(line.button, Qt.MouseButton.LeftButton)
            settle(1200)
            until(lambda: idle() and not modules.working(), 30)
        line = shown_line(modules.tab(kept)) if modules.tab(kept) is not None else None
        note("D1", "merge, 1.6 s, then Undo", asked=said, panels_before=count_before, after_merge=first,
             after_wait=waited, trees_after_merge=trees_merged,
             after_undo=(line.text(), line.button.isVisible()) if line is not None else None,
             panels_after=len(held()), titles=titles(),
             undone=len(held()) == count_before, trees=(trees.featureCount(), trees.subsetString()),
             shops=(shops.featureCount(), shops.subsetString()))
        shot("D1_2_after_undo.png")
    scene("D1", twins_direct)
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
    ERRORS.append("watchdog: more than nine minutes")
    save()
    os._exit(2)


QTimer.singleShot(9 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
