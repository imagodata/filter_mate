"""Two custom panels of one title in one stack, offered to be merged (asked on 18/12/2026), in the complete plugin, run
by QGIS with --code.

Same harness as check_chain_undo.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Two duos
whose upper panels are both « Aménités »: « Aménités » over « Types » (a range of the stars of the shops) and
« Aménités » over « Quality » (a range of the stars of the trees).

What it holds:

- once the second duo is made, both upper panels say at their top « Two “Aménités” panels at the top. Merge them? »,
  that « Quality » would then open alone, with Keep both and Merge;
- the filters made before the merge: the one of the panel kept stays on its layer, the one of the panel merged away
  is taken off, as its deletion takes it off; the widgets come with their choices, the bar a chart filtered by too,
  and Filter applies them in the panel kept;
- Merge leaves one « Aménités » with the widgets of both, says what it did with « Undo », which gives back the two
  panels, their duos and the filter of the trees; while a layer it puts back is edited, or a filtering runs, Undo
  says why and stays, and takes the merge back once it can;
- the menu of a panel says « Merge with “Aménités” (duo with “Quality”) » while its twin stands;
- Keep both is kept in the project: two panels « Notes » kept apart are not offered again once the project is read
  again; the entry of their menu stays;
- merged while « Filter directly » is on, the panel kept waits for the line that offers Undo before it filters by
  itself: Undo gives both panels back, and the line closed, the filter that came with the merge is applied.

Every text is compared through QCoreApplication.translate: the bench passes in French and in English.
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
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "two panels of one title in one stack, merged or kept (18/12/2026)",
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


def places(name, kinds):
    """A GeoPackage of 48 points: a type (the names of ``kinds``, 24, 12, 8 and 4 of each), stars 1 to 48."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer", name,
                            "memory")
    features, number = [], 0
    for kind, count in zip(kinds, (24, 12, 8, 4)):
        for _index in range(count):
            number += 1
            item = QgsFeature(memory.fields())
            item.setAttributes([number, kind, number])
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000)))
            features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / f"{name}.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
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
    shops, trees = places("shops", ("cafe", "bar", "museum", "atm")), places("trees", ("oak", "pine", "elm", "ash"))
    project.addMapLayers([shops, trees])
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections, panels = dock._fm_modules, dock._fm_sections, dock._fm_panels
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model
    from filter_mate.ui.widgets.undo_line import shown_line
    view = sections.view
    # QGIS started with --lang fr shows the plugin in French; with --lang en the texts are those of the code
    translated = QCoreApplication.translate("UndoLine", "Undo") != "Undo"
    print("a catalogue of another language is loaded:", translated, flush=True)

    def tr(context, text):
        return QCoreApplication.translate(context, text)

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
            next(action for action in menu.actions() if action.objectName() == "action_duo_" + key).trigger()
            menu.deleteLater()
        settle(500)

    def held():
        return store.read_modules(project)

    def titles():
        return sorted(module["title"] for module in held())

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    filter_button = dock.pushButton_action_filter

    def press_filter():
        QTest.mouseClick(filter_button, Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules.working(), 30)
        settle(700)

    def bar(module_id, title, value):
        """The bar ``value`` of the chart ``title`` of ``module_id`` clicked."""
        row = next(row for row in modules.tab(module_id).widgets() if row["title"] == title)
        chart = modules.tab(module_id).control(row["id"]).chart
        require(f"the bars of {title}", until(lambda: any(item["value"] == value for item in chart.bars), 10),
                chart.bars)
        index = next(index for index, item in enumerate(chart.bars) if item["value"] == value)
        QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[index].center().toPoint())
        settle(1200)

    def low(module_id, layer, value):
        """The lower bound of the range of ``module_id`` on ``layer``."""
        module = next(module for module in held() if module["id"] == module_id)
        row = next(row for row in module["rows"] if row["kind"] == "range" and row["layer_id"] == layer.id())
        ranged = modules.tab(module_id).control(row["id"])
        ranged.low.setValue(value)
        ranged.flush()
        settle(800)

    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)

    # --- two duos whose upper panels have one title -----------------------------------------------------------------
    ids = {}
    for name, place, made in (
            ("Types", "bottom", dict(kind="values", layer=shops.id(), field="type", title="Types")),
            ("Aménités", "top", dict(kind="range", layer=shops.id(), field="stars", title="Stars")),
            ("Quality", "bottom", dict(kind="stat", layer=trees.id(), aggregate="count", title="Count")),
            ("Aménités ", "top", dict(kind="range", layer=trees.id(), field="stars", title="Trees"))):
        mate = {"Aménités": ids.get("Types", ""), "Aménités ": ids.get("Quality", "")}.get(name, "")
        ids[name] = modules.create(name, place=place, mate=mate, widget=made)
        settle(500)
    kept, gone = ids["Aménités"], ids["Aménités "]
    modules.save_widget(gone, dict(kind="chart", layer=trees.id(), field="type", shape="bars", title="Kinds"))
    settle(800)
    if view.apart:
        view.set_apart(False)
        settle(400)
    require("two duos", model.duos(held()) == {kept: ids["Types"], gone: ids["Quality"]}, model.duos(held()))

    # The filters made before: the stars of the shops from 13 in the first duo, of the trees from 40 in the other one
    click(model.section_key(kept))
    low(kept, shops, 13)
    press_filter()
    click(model.section_key(gone))
    low(gone, trees, 40)
    press_filter()
    require("each duo filtered its layer", shops.featureCount() == 36 and trees.featureCount() == 9,
            (shops.subsetString(), trees.subsetString()))
    bar(gone, "Kinds", "ash")  # the trees of stars 45 to 48
    press_filter()
    picked = next(row for module in held() if module["id"] == gone for row in module["rows"] if row["kind"] == "chart")
    require("a bar clicked filters too", trees.featureCount() == 4 and bool(picked.get("applied_pick")),
            (trees.subsetString(), picked.get("applied_pick")))

    asked = " ".join((tr("PanelTwins", "Two “{title}” panels at the top. Merge them?").format(title="Aménités"),
                      tr("PanelTwins", "“{panel}” would then open alone.").format(panel="Quality")))
    check("both upper panels say it", until(lambda: modules.twins.note(kept) is not None
                                            and modules.twins.note(gone) is not None, 5)
          and modules.twins.note(kept).text.text() == asked and modules.twins.note(gone).text.text() == asked,
          [modules.twins.note(name) and modules.twins.note(name).text.text() for name in (kept, gone)])
    print("the note:", asked, flush=True)
    note = modules.twins.note(gone)
    check("at their top, where their widgets are looked at, with Keep both and Merge",
          note is not None and note.isVisible() and modules.tab(gone).layout().indexOf(note) == 0
          and [note.buttons[name].text() for name in note.shown()] == [tr("PanelTwins", "Keep both"),
                                                                       tr("PanelTwins", "Merge")],
          note and (note.isVisible(), note.shown()))
    shot("01_the_offer.png")
    menu = panels.build_menu(model.section_key(kept), dock)
    entry = next((action for action in menu.actions() if action.objectName() == "action_panel_merge_" + gone), None)
    said = tr("PanelTwins", "Merge with “{title}” (duo with “{mate}”)").format(title="Aménités ".strip(),
                                                                               mate="Quality")
    check("the menu of the panel has « Merge with “Aménités” (duo with “Quality”) »",
          entry is not None and entry.isEnabled() and entry.text().replace("&&", "&") == said,
          entry.text() if entry is not None else [action.objectName() for action in menu.actions()])
    menu.ensurePolished()
    menu.adjustSize()
    shot("02_the_menu.png", menu)
    menu.deleteLater()

    # --- Merge, then Undo -------------------------------------------------------------------------------------------
    QTest.mouseClick(note.buttons["merge"], Qt.MouseButton.LeftButton)  # from the panel merged away: the older is kept
    settle(900)
    after = held()
    merged = next((module for module in after if module["id"] == kept), None)
    check("one « Aménités » left, the older one, with the widgets of both",
          titles() == ["Aménités", "Quality", "Types"] and merged is not None
          and [(row["layer_id"], row["field"]) for row in merged["rows"]] == [
              (shops.id(), "stars"), (trees.id(), "stars"), (trees.id(), "type")], titles())
    check("the chart keeps the bar its panel filtered by", merged is not None and [
        row.get("applied_pick") for row in merged["rows"] if row["kind"] == "chart"] == [picked["applied_pick"]],
          merged and merged["rows"])
    check("its duo stays, the mate of the other opens alone", model.duos(after) == {kept: ids["Types"]}, after)
    check("the filter of the panel kept stays, the one of the panel merged away is taken off",
          shops.featureCount() == 36 and trees.subsetString() == "", (shops.subsetString(), trees.subsetString()))
    check("no note any more", modules.twins.note(kept) is None and modules.twins.note(gone) is None)
    line = shown_line(modules.tab(kept)) if modules.tab(kept) is not None else None
    done = " ".join((tr("PanelTwins", "Merged: {added} widget(s) added.").format(added=2),
                     tr("PanelTwins", "The filter of the other panel was taken off the layers: Filter applies it "
                                      "here."),
                     tr("PanelTwins", "“{panel}” opens alone now.").format(panel="Quality")))
    check("the panel kept, open, says what was done, with « Undo »", line is not None and line.isVisible()
          and line.text() == done and line.button.text() == tr("UndoLine", "Undo")
          and shown()[0] == model.section_key(kept), (line.text() if line is not None else None, shown()))
    shot("03_merged.png")
    # Undo while the trees, whose filter it puts back, are edited: said, and « Undo » stays
    from filter_mate.adapters.modules import runner
    trees.startEditing()
    QTest.mouseClick(line.button, Qt.MouseButton.LeftButton)
    settle(600)
    check("Undo while a layer it puts back is edited says why, and stays", line.offers() and line.button.isVisible()
          and line.text() == modules._words(runner.EDITS_FIRST) and len(held()) == 3, (line.text(), titles()))
    trees.rollBack()
    working = modules.working
    modules.working = lambda: True  # what the bar reads while a filtering runs
    QTest.mouseClick(line.button, Qt.MouseButton.LeftButton)
    settle(600)
    check("Undo while a filtering runs says why, and stays", line.offers() and line.button.isVisible()
          and line.text() == tr("Modules", "Wait for filtering to finish.") and len(held()) == 3,
          (line.text(), titles()))
    shot("03b_undo_waits.png")
    modules.working = working
    QTest.mouseClick(line.button, Qt.MouseButton.LeftButton)
    settle(900)
    check("Undo gives back both panels and their duos", titles() == ["Aménités", "Aménités ".strip(), "Quality",
                                                                     "Types"]
          and model.duos(held()) == {kept: ids["Types"], gone: ids["Quality"]}, (titles(), model.duos(held())))
    check("and the filter of the trees, its bar with it", trees.featureCount() == 4 and shops.featureCount() == 36,
          (shops.subsetString(), trees.subsetString()))
    check("twins again, they say it again", until(lambda: modules.twins.note(kept) is not None, 5))
    shot("04_undone.png")

    # --- Merge from the menu, then Filter ---------------------------------------------------------------------------
    menu = panels.build_menu(model.section_key(kept), dock)
    next(action for action in menu.actions() if action.objectName() == "action_panel_merge_" + gone).trigger()
    menu.deleteLater()
    settle(900)
    require("merged from the menu", titles() == ["Aménités", "Quality", "Types"], titles())
    press_filter()
    check("Filter in the panel kept applies the choices that came with the widgets, the bar too, and keeps its own",
          shops.featureCount() == 36 and trees.featureCount() == 4, (shops.subsetString(), trees.subsetString()))
    low(kept, trees, 44)
    press_filter()
    print("the trees after the merge:", trees.subsetString(), flush=True)
    check("and a choice made after the merge filters too, with the bar that came", trees.featureCount() == 4
          and ">= 44" in trees.subsetString() and "'ash'" in trees.subsetString(), trees.subsetString())
    shot("05_merged_and_filtered.png")

    # --- Keep both, kept in the project -----------------------------------------------------------------------------
    notes = [modules.create("Notes", place="bottom", widget=dict(kind="stat", layer=shops.id(), aggregate="count",
                                                                title="Count")) for _turn in range(2)]
    settle(800)
    check("two panels « Notes » below say it", until(lambda: modules.twins.note(notes[0]) is not None, 5)
          and modules.twins.note(notes[0]).text.text()
          == tr("PanelTwins", "Two “{title}” panels at the bottom. Merge them?").format(title="Notes"))
    click(model.section_key(notes[1]))
    note = modules.twins.note(notes[1])
    shot("06_two_notes.png")
    QTest.mouseClick(note.buttons["keep"], Qt.MouseButton.LeftButton)
    settle(500)
    kept_apart = project.readEntry("FilterMate", "panel_twins_apart", "")[0]
    check("Keep both: no note, the pair kept in the project", modules.twins.note(notes[0]) is None
          and modules.twins.note(notes[1]) is None
          and kept_apart == json.dumps(["|".join(sorted(notes, key=lambda name: int(name[1:])))]), (notes, kept_apart))
    path = WORK / "twins.qgz"
    require("the project is written", project.write(str(path)))
    project.clear()
    settle(800)
    require("the project is read again", project.read(str(path)))
    check("read again, its panels are back", until(lambda: modules.tab(notes[0]) is not None
                                                  and modules.tab(notes[1]) is not None and not modules._loading, 20)
          and titles() == ["Aménités", "Notes", "Notes", "Quality", "Types"], titles())
    settle(800)
    check("the two « Notes » are not offered again", modules.twins.note(notes[0]) is None
          and modules.twins.note(notes[1]) is None)
    menu = panels.build_menu(model.section_key(notes[0]), dock)
    check("their menu still offers to merge them", any(action.objectName() == "action_panel_merge_" + notes[1]
                                                     for action in menu.actions()))
    menu.deleteLater()
    click(model.section_key(notes[0]))
    shot("07_kept_apart_after_reading_again.png")

    # --- Merged while « Filter directly » is on (audit of 21/12/2026) ------------------------------------------------
    # The panel kept filters by itself what came with the merge. Its pass started 400 ms after it, stamped the panel
    # and filtered the layers again: « Undo », offered for eight seconds, answered « Nothing to undo: these panels
    # changed since ». The pass waits for the line.
    shops = project.mapLayersByName("shops")[0]  # the project was read again: its layers are others
    stars = shops.featureCount()
    older = ids["Quality"]
    newer = modules.create("Quality", place="bottom", widget=dict(kind="range", layer=shops.id(), field="stars",
                                                                 title="More stars"))
    settle(800)
    editor = dock._fm_layout_editor
    if editor.editing:
        editor.finish()
        settle(400)
    click(model.section_key(newer))
    low(newer, shops, 20)
    press_filter()
    fewer = shops.featureCount()
    require("a second « Quality » filters the shops further", 0 < fewer < stars, (stars, fewer, shops.subsetString()))
    direct = modules.direct()[1]
    modules.set_direct(True)
    settle(1200)
    until(lambda: idle() and not modules.working(), 30)
    require("« Filter directly » on, the twins say it", modules.direct()[1] and until(
        lambda: modules.twins.note(newer) is not None, 6) and shops.featureCount() == fewer, shops.subsetString())

    def merged():
        QTest.mouseClick(modules.twins.note(newer).buttons["merge"], Qt.MouseButton.LeftButton)
        settle(2500)  # well past the 400 ms a pass waits for
        until(lambda: idle() and not modules.working(), 30)
        return shown_line(modules.tab(older)) if modules.tab(older) is not None else None

    count = len(held())
    line = merged()
    check("merged while « Filter directly » is on: its line offers Undo, the layers stay as the merge left them",
          line is not None and line.offers() and line.button.isVisible() and len(held()) == count - 1
          and shops.featureCount() == stars, (line and line.text(), len(held()), shops.subsetString()))
    shot("08_merged_directly.png")
    QTest.mouseClick(line.button, Qt.MouseButton.LeftButton)
    settle(900)
    until(lambda: idle() and not modules.working(), 30)
    check("Undo gives back both panels and the filter of the one merged away", len(held()) == count
          and shops.featureCount() == fewer and modules.tab(newer) is not None,
          (titles(), shops.subsetString(), shown_line(modules.tab(older)) and shown_line(modules.tab(older)).text()))
    require("twins again, they say it again", until(lambda: modules.twins.note(newer) is not None, 6))
    line = merged()
    require("merged again", line is not None and len(held()) == count - 1 and shops.featureCount() == stars,
            (len(held()), shops.subsetString()))
    QTest.mouseClick(line.close_button, Qt.MouseButton.LeftButton)
    check("its line closed, the panel kept filters by itself what came with the merge", until(
        lambda: idle() and not modules.working() and shops.featureCount() == fewer, 30), shops.subsetString())
    shot("09_merged_directly_applied.png")
    modules.set_direct(direct)
    settle(600)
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
