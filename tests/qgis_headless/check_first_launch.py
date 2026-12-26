"""The very first launch of FilterMate in a profile of QGIS, in the complete plugin, run by QGIS with --code.

Same harness as check_agent_welcome_cloud.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE),
but nothing is dismissed beforehand and no config.json is written: the profile never had FilterMate.

What it holds (audit of the interface, 23/12/2026, lot « first launch »):

- QGIS starts without a notice of FilterMate in its message bar: an optional extension that waits for a dependency
  (QFieldCloud, Favorites Sharing) says so on its row of CONFIGURATION, in the tree only, never in config.json;
- the first opening shows no dialog: « What's new » is for an update (kept as seen as soon as QGIS starts: the start
  of the plugin already writes its configuration), the Discord invitation waits for the next opening;
- on an empty project the layer chooser says to add a layer, and the relation and the distance of FILTERING do not
  stand alone under its cards while the band that takes them is not there; with a layer the chooser says how to
  find one and the band has them;
- AGENT opens on its welcome, with the link of the setup: no card « Set up FilterMate? » in front of it; without an
  account its line is disabled, looks so, and its hint is drawn (QGIS 3 never drew it) and says what to do;
- no exception.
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
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QTreeView
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS, MODALS = [], [], []
START = time.monotonic()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the very first launch: no dialog, no notice, the welcome first",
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


def watch_modals():
    """A modal window that opens by itself is pictured, named, then closed: none is expected."""
    box = QApplication.activeModalWidget()
    if box is None or box.property("fm_bench_seen"):
        return
    box.setProperty("fm_bench_seen", True)
    MODALS.append(f"{type(box).__name__}: {box.windowTitle()}")
    try:
        box.grab().save(str(SHOTS / f"modal_{len(MODALS):02d}.png"))
    except Exception:  # noqa: BLE001 - its name is kept, that is what the check reads
        pass
    if isinstance(box, QDialog):
        box.reject()
    else:
        box.close()


def notices():
    """What the message bar of QGIS holds under the name of FilterMate."""
    bar = qgis.utils.iface.messageBar()
    items = list(bar.items()) if hasattr(bar, "items") else []
    current = bar.currentItem() if hasattr(bar, "currentItem") else None
    if current is not None and current not in items:
        items.insert(0, current)
    return [item.text() for item in items if "FilterMate" in (item.title() or "") or "FilterMate" in (item.text() or "")]


def places():
    """A GeoPackage of 48 places with a type."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)", "places", "memory")
    features = []
    for number in range(48):
        item = QgsFeature(memory.fields())
        item.setAttributes([number + 1, ("cafe", "bar", "museum", "atm")[number % 4]])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / "places.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, "places", "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def close_to(widget, colour, reach=40):
    """How many pixels of ``widget`` are drawn close to ``colour``."""
    image, wanted, count = widget.grab().toImage(), QColor(colour), 0
    for x in range(image.width()):
        for y in range(image.height()):
            pixel = image.pixelColor(x, y)
            if (abs(pixel.red() - wanted.red()) <= reach and abs(pixel.green() - wanted.green()) <= reach
                    and abs(pixel.blue() - wanted.blue()) <= reach):
                count += 1
    return count


def main():
    profile = Path(QgsApplication.qgisSettingsDirPath())
    require("disposable QGIS profile", profile.is_relative_to(WORK))
    SHOTS.mkdir(parents=True, exist_ok=True)
    settings = QSettings()
    profile_config = profile / "FilterMate" / "config.json"
    require("the profile never had FilterMate", not profile_config.exists()
            and not [key for key in settings.allKeys() if key.startswith("FilterMate/")],
            [key for key in settings.allKeys() if key.startswith("FilterMate/")])
    watcher = QTimer()
    watcher.timeout.connect(watch_modals)
    watcher.start(300)
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    window = qgis.utils.iface.mainWindow()
    window.resize(1580, 960)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    settle(1500)
    # The start of the plugin writes its configuration: a first install is told before, by its constructor.
    check("the first install is noted when QGIS starts, the first opening kept as due",
          profile_config.exists() and settings.value(plugin.FIRST_OPENING_KEY, False, type=bool) is True
          and int(settings.value("FilterMate/whats_new_seen", 0) or 0) == plugin.WHATS_NEW_VERSION,
          (profile_config.exists(), settings.value(plugin.FIRST_OPENING_KEY), settings.value("FilterMate/whats_new_seen")))

    # --- QGIS started: the extensions said nothing --------------------------------------------------------------------
    registry = sys.modules["filter_mate.extensions"].get_extension_registry()
    waiting = registry.waiting()
    print("extensions that wait for a dependency:", json.dumps(waiting, ensure_ascii=False), flush=True)
    check("an optional extension waits for a dependency in this QGIS", bool(waiting), list(registry.extensions))
    check("QGIS starts without a notice of FilterMate in its message bar", notices() == [], notices())

    # --- the first opening, on an empty project ---------------------------------------------------------------------
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    check("the first opening shows no dialog", MODALS == [], MODALS)
    check("what is new is kept as seen, for the next update",
          int(settings.value("FilterMate/whats_new_seen", 0) or 0) == plugin.WHATS_NEW_VERSION
          and not settings.contains("FilterMate/discord_welcome_dismissed")
          and not settings.contains(plugin.FIRST_OPENING_KEY),
          (settings.value("FilterMate/whats_new_seen"), settings.contains("FilterMate/discord_welcome_dismissed"),
           settings.contains(plugin.FIRST_OPENING_KEY)))
    check("the configuration of the profile is there", profile_config.exists())
    check("still no notice of FilterMate once the panel is open", notices() == [], notices())

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    def tr(context, text):
        return QCoreApplication.translate(context, text)

    chooser = dock.comboBox_filtering_current_layer
    relation, distance = dock.comboBox_filtering_geometric_predicates, dock.mQgsDoubleSpinBox_filtering_buffer_value
    native = dock._fm_native
    editor = dock._fm_layout_editor
    rows = [editor.rows[name] for name in ("filtering.predicates", "filtering.buffer")]
    check("empty project: the layer chooser says to add a layer",
          chooser.lineEdit().placeholderText() == tr("FilterMateDockWidget", "Add a layer to the project to start")
          and chooser.currentText() == "", (chooser.lineEdit().placeholderText(), chooser.currentText()))
    check("empty project: FILTERING shows its cards", native.cards is True and native.filtering is not None
          and native.filtering.targets.isVisible() and native.filtering.combine.isVisible(),
          (native.cards, native.filtering is not None))
    check("empty project: the relation and the distance do not stand alone under the cards",
          not relation.isVisible() and not distance.isVisible() and not any(row.holder.isVisible() for row in rows)
          and native.lent_rows()[:2] == ("filtering.predicates", "filtering.buffer"),
          (relation.isVisible(), distance.isVisible(), [row.holder.isVisible() for row in rows], native.lent_rows()))
    act = dock.pushButton_action_filter
    check("empty project: Filter is written without its colour, and can be clicked", act.property("fm_main") == "idle"
          and act.isEnabled() and bool(act.text()), (act.property("fm_main"), act.isEnabled(), act.text()))
    shot("01_empty_project.png")

    # --- AGENT at first sight ---------------------------------------------------------------------------------------
    view = dock._fm_sections.view
    chat = getattr(dock, "_agent_chat", None)
    require("the dock has the agent", chat is not None and chat.panel is not None)
    panel = chat.panel
    panel_module = sys.modules["filter_mate.ui.widgets.agent_panel"]
    view.choose("agent")
    settle(800)
    chat._refresh_ready()
    settle(300)
    require("no provider is set up", not panel._ready)
    said = panel.thread.toPlainText() if hasattr(panel.thread, "toPlainText") else ""
    check("AGENT opens on its welcome, no card in front of it",
          panel.stack.currentIndex() == panel_module._WELCOME_PAGE and panel.thread.is_empty()
          and not chat._settings_cards and not hasattr(chat, "offer_setup_once"),
          (panel.stack.currentIndex(), said[:200], len(chat._settings_cards)))
    check("the welcome has the link of the setup", panel.setup_button.isVisible()
          and panel.setup_button.text() == tr("AgentPanel", "Set up FilterMate, no account needed"),
          (panel.setup_button.isVisible(), panel.setup_button.text()))
    hint = tr("AgentPanel", "Connect to FilterMate Cloud to start")
    check("without an account the line is disabled and says what to do", not panel.input.isEnabled()
          and panel.input.placeholderText() == hint and panel.input.toolTip() == hint
          and panel.input.accessibleDescription() == hint,
          (panel.input.isEnabled(), panel.input.placeholderText(), panel.input.toolTip()))
    tokens = panel._tokens()
    drawn = close_to(panel.input, tokens["fm_text_muted"])
    panel.input.setPlaceholderText("")
    settle(100)
    blank = close_to(panel.input, tokens["fm_text_muted"])
    panel._refresh_placeholder()
    settle(100)
    check("its hint is drawn in the line (QGIS 3 never drew it)", drawn > blank + 30 and
          close_to(panel.input, tokens["fm_text_muted"]) == drawn, (drawn, blank))
    image, grounds = panel.input.grab().toImage(), {}
    for x in range(image.width()):
        for y in range(image.height()):
            name = image.pixelColor(x, y).name()
            grounds[name] = grounds.get(name, 0) + 1
    ground = max(grounds, key=grounds.get)  # what most of the line is painted with
    check("the disabled line looks off: the ground of a header, not of a field",
          ground == QColor(tokens["fm_header"]).name() != QColor(tokens["fm_field"]).name(),
          (ground, tokens["fm_header"], tokens["fm_field"]))
    shot("02_agent_first_sight.png")
    shot("02b_agent_line.png", panel.input)

    # --- the setup still starts from its link -------------------------------------------------------------------------
    QTest.mouseClick(panel.setup_button, Qt.MouseButton.LeftButton)
    settle(600)
    check("the link of the welcome starts the setup, in the thread", chat._wizard.running
          and panel.stack.currentIndex() == panel_module._THREAD_PAGE, (chat._wizard.running, panel.stack.currentIndex()))
    chat.new_conversation()
    settle(400)
    check("a new conversation gives the welcome back", panel.stack.currentIndex() == panel_module._WELCOME_PAGE
          and not chat._wizard.running, (panel.stack.currentIndex(), chat._wizard.running))

    # --- a layer arrives --------------------------------------------------------------------------------------------
    view.choose(view.explorer() or "exploring")
    settle(400)
    project = QgsProject.instance()
    layer = places()
    project.addMapLayer(layer)
    qgis.utils.iface.setActiveLayer(layer)
    require("the dock takes the layer", until(lambda: dock.current_layer is not None and idle(), 60),
            dock.current_layer)
    QTest.qWait(2500)
    check("with a layer Filter has its colour", act.property("fm_main") == "on", act.property("fm_main"))
    check("with a layer the chooser says how to find one",
          chooser.lineEdit().placeholderText() == tr("FilterMateDockWidget", "Type to find a layer"),
          chooser.lineEdit().placeholderText())
    check("with a layer the band has the relation and the distance, their rows stay out of sight",
          native.filtering.holder() is not None and relation.parentWidget() is not rows[0].control
          and not any(row.holder.isVisible() for row in rows)
          and native.lent_rows()[:2] == ("filtering.predicates", "filtering.buffer"),
          (native.filtering.holder() is not None, [row.holder.isVisible() for row in rows], native.lent_rows()))
    shot("03_with_a_layer.png")
    project.removeMapLayer(layer.id())
    check("the layer gone, Filter loses its colour again", until(lambda: act.property("fm_main") == "idle", 10),
          act.property("fm_main"))

    # --- what is new, for who had FilterMate ------------------------------------------------------------------------
    said = {}

    def presented(dialog):
        dialog.show()
        settle(400)
        label = next(iter(dialog.findChildren(QLabel)))
        said.update(text=label.text(), size=(dialog.width(), dialog.height()),
                    buttons=[button.text() for button in dialog.findChildren(QPushButton)],
                    whole=label.height() >= label.heightForWidth(label.width()))
        dialog.grab().save(str(SHOTS / "04_what_is_new.png"))
        dialog.close()
        return 0

    before, QDialog.exec = QDialog.exec, presented
    try:
        settings.setValue("FilterMate/whats_new_seen", plugin.WHATS_NEW_VERSION - 1)
        shown_once, again = plugin._show_whats_new(), plugin._show_whats_new()
    finally:
        QDialog.exec = before
    check("an update says once what is new", shown_once is True and again is False, (shown_once, again))
    check("it speaks of the row of tabs, of the panels, of EXPORTING and of the account, not of the rail",
          said.get("text", "").count("<li") == 6 and "<b>EXPORTING</b>" in said["text"]
          and "FilterMate Cloud" in said["text"] and tr("WelcomeTour", "The row of tabs at the top of the FilterMate "
                                                        "panel opens the sections and your panels.") in said["text"],
          said.get("text"))
    check("its text shows whole, with its three buttons", said.get("whole") is True and len(said["buttons"]) == 3, said)
    settle(1500)
    check("the last layer removed: the chooser says to add a layer again",
          chooser.lineEdit().placeholderText() == tr("FilterMateDockWidget", "Add a layer to the project to start"),
          chooser.lineEdit().placeholderText())

    # --- CONFIGURATION says why an extension is off -----------------------------------------------------------------
    view.choose("configuration")
    settle(800)
    tree = dock.config_view

    def noted():
        """``{id: (what its row says, its tooltip)}`` for the rows of EXTENSIONS in the tree."""
        model = QTreeView.model(tree)
        root = model.invisibleRootItem()
        found = {}
        for at in range(root.rowCount()):
            section = root.child(at, 0)
            key = section.data(Qt.ItemDataRole.UserRole) or section.data(Qt.ItemDataRole.DisplayRole)
            if key != "EXTENSIONS":
                continue
            for row in range(section.rowCount()):
                name, value = section.child(row, 0), section.child(row, 1)
                found[name.data(Qt.ItemDataRole.UserRole) or name.data(Qt.ItemDataRole.DisplayRole)] = (
                    value.data(Qt.ItemDataRole.DisplayRole), value.data(Qt.ItemDataRole.ToolTipRole))
        return found

    rows_said = noted()
    check("CONFIGURATION: the row of each extension that waits says why, the whole sentence as its tooltip",
          bool(waiting) and all(rows_said.get(name) == note for name, note in waiting.items())
          and all(not said for name, (said, _tip) in rows_said.items() if name not in waiting),
          (rows_said, waiting))
    extensions = next((index for index in range(QTreeView.model(tree).rowCount())
                       if (QTreeView.model(tree).item(index, 0).data(Qt.ItemDataRole.UserRole)
                           or QTreeView.model(tree).item(index, 0).text()) == "EXTENSIONS"), None)
    if extensions is not None:
        tree.expand(QTreeView.model(tree).index(extensions, 0))
        tree.scrollTo(QTreeView.model(tree).index(extensions, 0))
    shot("04_configuration_extensions.png")
    manager = dock._config_model_manager
    manager._rebuild_tree()
    settle(300)
    check("the note comes back with a tree built again", noted() == rows_said, noted())
    manager.save_configuration_model()
    settle(300)
    saved = profile_config.read_text(encoding="utf-8")
    stored = json.loads(saved).get("EXTENSIONS", {})
    check("the note is of the tree only: config.json has none, nor the key that silenced the old notice",
          all(short not in saved and sentence not in saved for short, sentence in waiting.values())
          and all(isinstance(stored.get(name), dict) and "dismiss_missing_deps_warning" not in stored[name]
                  and "enabled" in stored[name] for name in waiting), list(stored))
    check("no dialog and no notice of FilterMate to the end", MODALS == [] and notices() == [], (MODALS, notices()))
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
