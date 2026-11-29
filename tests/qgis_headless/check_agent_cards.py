# -*- coding: utf-8 -*-
"""The cards that ask before a tool runs, in a real QGIS: what each says is true of this call (2026-11-29).

A fake provider calls the tools; the chat is the real one, so the cards are those of the thread. Checked, case by
case: a file of the computer is no remote source; what Undo really gives back of a layer removed (its style, its
filter, not a layer in memory); an export says its folder, its format and whether a file is replaced, and the files
written are what it said (a layout export never replaces); the arguments of a filter and of a connector are words;
"Yes for this conversation" says what it covers. Run inside a qgis/qgis image on a writable copy of the repository:

    docker run --rm --network none -v "$PWD:/src:ro" -e FM_REPO=/tmp/copy qgis/qgis:ltr bash -c \\
        'mkdir /tmp/copy; cp -r /src/. /tmp/copy; python3 /tmp/copy/tests/qgis_headless/check_agent_cards.py'

``FM_SHOTS=<folder>``: a picture of each card (380 px wide, light theme; ``FM_LANG=fr`` for the French ones).
Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import os
import sys
import tempfile

import check_agent_chat as base  # noqa: E402  (sets the QGIS profile before QGIS starts)
from check_agent_chat import Provider, check, text_turn, tool_turn, wait  # noqa: E402

from qgis.core import (  # noqa: E402
    QgsApplication, QgsCategorizedSymbolRenderer, QgsFeature, QgsMarkerSymbol, QgsRendererCategory, QgsGeometry, QgsPointXY, QgsPrintLayout, QgsProject,
    QgsSettings, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QTimer  # noqa: E402
from qgis.PyQt.QtWidgets import QLabel, QToolBox  # noqa: E402

SHOTS = os.environ.get("FM_SHOTS", "")
LANG = os.environ.get("FM_LANG", "")


def main():
    from filter_mate.adapters.agent.settings import AgentSettings, save_settings, target_of
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.filtermate_api.config import EXPORT_FOLDER_KEY
    from filter_mate.ui.controllers import agent_chat_controller as controller_module
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController
    from filter_mate.ui.widgets.agent_thread import ConfirmCard

    authcfg = base.check_key_store()
    provider = Provider()
    api = FilterMatePublicAPI(None)

    class Plugin:
        def get_public_api(self):
            return api

    if SHOTS:  # the light theme, whatever the palette of the display
        from filter_mate.ui.widgets import agent_panel
        agent_panel.plugin_is_dark = lambda widget: False
    translator = None
    if LANG:
        from qgis.PyQt.QtCore import QCoreApplication, QTranslator
        translator = QTranslator()
        translator.load(os.path.join(os.environ.get("FM_REPO", "/src"), "i18n", f"FilterMate_{LANG}.qm"))
        QCoreApplication.installTranslator(translator)
    controller_module.ask_plain = lambda *args: False  # a dialog would hold the bench
    controller_module.ask_with_conversation = lambda *args: "no"
    host = QToolBox()
    host.addItem(QLabel("filtering"), "FILTERING")
    chat = AgentChatController(lambda page: host.insertItem(0, page, "AGENT"), Plugin(), host)
    host.resize(380, 740)
    host.show()
    panel = chat.panel
    host.setCurrentWidget(panel)
    wait(lambda: panel.isVisible(), 2)
    work = tempfile.mkdtemp()
    exports = os.path.join(work, "exports")
    os.makedirs(exports)
    QgsSettings().setValue(EXPORT_FOLDER_KEY, exports)

    def settings(posture="act"):
        url = provider.url
        save_settings(AgentSettings(preset="anthropic", model="test-model", base_url=url, consent=True, authcfg=authcfg,
                                    consent_target=target_of("anthropic", url), key_target=target_of("anthropic", url),
                                    tool_families=False))
        panel.set_mode(posture)
        chat._on_posture_changed(posture)
        chat._refresh_ready()
        chat.new_conversation()

    def ask(text="la demande", seconds=15.0):
        panel.input.setText(text)
        panel.input.returnPressed.emit()
        return wait(lambda: not panel._working, seconds)

    cards, seen = [], []

    def thread_cards():
        """The permission cards really in the thread (answered or not)."""
        return sum(isinstance(item.widget, ConfirmCard) for item in panel.thread._items)

    def when_card(action, tries=400):
        card = next((item.widget for item in reversed(panel.thread._items)
                     if isinstance(item.widget, ConfirmCard) and not item.widget.done and item.widget.isVisible()), None)
        if card is not None:
            wait(lambda: False, 0.2)
            cards.append(card)
            seen.append((card.scope.text().replace("\u200b", ""), card.scope.isVisible()))  # before its answer hides it
            if SHOTS:
                os.makedirs(SHOTS, exist_ok=True)
                panel.grab().save(os.path.join(SHOTS, f"card_{len(cards):02d}_{when_card.name}{LANG and '_' + LANG}.png"))
            action(card)
        elif tries:
            QTimer.singleShot(20, lambda: when_card(action, tries - 1))
        else:
            panel.stop_requested.emit()

    when_card.name = ""

    def run(name, tool, arguments, answer, then="Fait."):
        """Asks the model, which calls ``tool``; ``answer(card)`` clicks. Returns the card."""
        when_card.name = name
        provider.reset((200, {}, tool_turn(tool, arguments)), (200, {}, text_turn(then)))
        before = len(cards)
        if answer is not None:  # None: no card is expected, nothing waits for one
            when_card(answer)
        ask(f"demande {name}")
        return cards[-1] if len(cards) > before else None

    settings()
    provider.reset((200, {}, text_turn("ok")))
    ask("salut")  # the tools of the conversation exist from here
    words = lambda name, arguments: chat._confirm_text(ToolCallPart("c1", name, arguments))  # noqa: E731
    undo_line = lambda name, arguments: chat._reversibility_text(ToolCallPart("c1", name, arguments))  # noqa: E731

    # --- a layer or two to remove, a gpkg to export -------------------------------------------------------------------
    project = QgsProject.instance()
    communes = base.make_layer(os.path.join(work, "communes.gpkg"))
    project.addMapLayer(communes)
    rivers = base.make_layer(os.path.join(work, "rivieres.gpkg"))
    rivers.setName("rivieres")
    rivers.setSubsetString('"pop" > 1000')
    rivers.setRenderer(QgsCategorizedSymbolRenderer("pop", [
        QgsRendererCategory(1100, QgsMarkerSymbol.createSimple({"color": "255,0,0"}), "red"),
        QgsRendererCategory(2200, QgsMarkerSymbol.createSimple({"color": "0,0,255"}), "blue")]))
    project.addMapLayer(rivers)
    scratch = QgsVectorLayer("Point?crs=EPSG:2154&field=a:integer", "scratch", "memory")
    project.addMapLayer(scratch)
    edited = base.make_layer(os.path.join(work, "editee.gpkg"))
    edited.setName("editee")
    project.addMapLayer(edited)
    edited.startEditing()
    feature = QgsFeature(edited.fields())
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650001, 6860001)))
    edited.addFeature(feature)

    # --- add_layer ----------------------------------------------------------------------------------------------------
    local = os.path.join(work, "communes.gpkg")
    body = words("add_layer", {"source": local})
    check("add_layer, a file of the computer: no word of a remote source or a server, the provider is told",
          local in body and "remote" not in body.lower() and "server" not in body
          and "can be sent to the provider of the agent" in body, body)
    check("add_layer, a file: Undo takes it back, no warning", "Undoable: Undo this turn takes it back" in body
          and "Reaches outside" not in body and "⚠" not in body, body)
    spec = chat._tools["add_layer"]
    chat._policy.sources = {"datagouv": "ckan"}
    chat._policy.hosts = frozenset({("data.example.org", None)})
    enabled = words("add_layer", {"source": "https://data.example.org/files/a.gpkg"})
    check("add_layer, an address of a source ticked: says so, the request is not taken back, no alarm",
          "source you enabled" in enabled and "data.example.org" in enabled and "cannot be taken back" in enabled
          and "⚠" not in enabled, enabled)
    other = words("add_layer", {"source": "https://elsewhere.example.net/a.gpkg"})
    check("add_layer, any other address: says it is none of the sources, and warns",
          "none of your enabled sources" in other and "⚠ Not one of your sources" in other, other)
    check("add_layer: the card of an address kind is told apart by the policy", chat._add_layer_kind(ToolCallPart(
        "c", "add_layer", {"source": "https://data.example.org/x"})) == "enabled" and spec is not None)

    # --- remove_layers: what Undo really gives back -------------------------------------------------------------------
    body = words("remove_layers", {"layers": ["rivieres"]})
    check("remove_layers, a file layer: Undo brings it back with its style and filter, files stay",
          "brings them back, with their style and filter" in body and "data files are not deleted" in body
          and "lost for good" not in body and "Final" not in body, body)
    body = words("remove_layers", {"layers": ["rivieres", "scratch"]})
    check("remove_layers, with a layer in memory: says it is lost for good and Undo does not bring it back",
          "Held in memory only, lost for good: scratch" in body
          and "Undo brings back the other layers, not scratch" in body, body)
    body = words("remove_layers", {"layers": ["editee"]})
    check("remove_layers, unsaved edits: says the layer is not removed (the tool refuses it), not that it is lost",
          "Not removed, they have unsaved edits: editee" in body and "lost" not in body, body)
    edited_id = edited.id()
    settings()
    before = thread_cards()
    run("remove_edited", "remove_layers", {"layers": ["editee"]}, None)
    check("remove_layers: a layer with unsaved edits is not removed, and nothing is asked: the answer says why",
          project.mapLayer(edited_id) is not None and edited.isModified() and thread_cards() == before
          and "has unsaved edits" in "".join(block.get("content", "") for message in provider.requests[-1]["body"]["messages"]
                                              for block in (message.get("content") or ()) if isinstance(block, dict)
                                              and block.get("type") == "tool_result"))
    edited.rollBack()
    project.removeMapLayer(edited.id())

    settings()
    rivers_id = rivers.id()
    card = run("remove", "remove_layers", {"layers": ["rivieres", "scratch"]}, lambda c: c.always_button.click())
    shown, visible = seen[-1] if seen else ("", False)
    check("remove_layers: the card asks, with its scope under the buttons", card is not None and visible
          and card.always_button is not None, (shown, visible))
    if not LANG:
        check("Yes for this conversation says what it covers and when it ends", (
            "Yes for this conversation covers the removal of any layer from the project, until a new conversation, "
            "another project or another mode.") in shown, shown)
    check("both layers are gone", project.mapLayersByName("rivieres") == [] and project.mapLayersByName("scratch") == [])
    panel.undo_requested.emit()
    wait(lambda: False, 0.5)
    back = project.mapLayer(rivers_id)
    check("Undo brings the file layer back, same id", back is not None, back)
    if back is not None:
        check("with its filter", back.subsetString() == '"pop" > 1000', back.subsetString())
        check("and its style", back.renderer() is not None and back.renderer().type() == "categorizedSymbol",
              back.renderer() and back.renderer().type())
    check("the layer in memory is not back, as the card said", project.mapLayersByName("scratch") == [])

    # --- exports ------------------------------------------------------------------------------------------------------
    settings()
    folder = os.path.join(exports, "export")
    body = words("export_layers", {"layers": ["communes"]})
    check("export_layers: the folder, the format, nothing replaced yet", folder in body and "GPKG for vector layers" in body
          and "No file of this folder is replaced." in body, body)
    body = words("export_layers", {"layers": ["communes"], "styles": "qml"})
    check("export_layers, with style files: the rule, not a list that may be incomplete", "with a qml style file" in body
          and "A file of the same name already in this folder is replaced." in body, body)
    body = words("export_layers", {"layers": ["communes"], "vector_format": "CSV", "styles": "qml"})
    check("export_layers, CSV has no style file: not said", "style file" not in body, body)
    body = words("export_layers", {"layers": ["communes"], "zip": True, "package_name": "data.zip"})
    check("export_layers, the name of the package as the tool writes it", "packed in data.zip" in body
          and "data.zip.zip" not in body, body)
    check("export_layers: files written, Undo does not delete them", "⚠ Writes files: Undo this turn does not delete them."
          in body, body)
    run("export1", "export_layers", {"layers": ["communes"]}, lambda c: c.yes_button.click())
    written = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    check("export_layers: the file is where the card said", written == ["communes.gpkg"], written)
    body = words("export_layers", {"layers": ["communes"]})
    check("export_layers: the second card names the file it replaces", "These files are replaced: communes.gpkg" in body, body)
    run("export2", "export_layers", {"layers": ["communes"]}, lambda c: c.yes_button.click())
    check("export_layers: the file was replaced, no copy", sorted(os.listdir(folder)) == ["communes.gpkg"],
          sorted(os.listdir(folder)))
    body = words("export_layers", {"layers": ["communes"], "zip": True, "vector_format": "GeoJSON"})
    check("export_layers, a zip: says what it packs and that it replaces nothing", "GeoJSON for vector layers" in body
          and "packed in export.zip" in body and "replaces nothing" in body, body)
    body = words("export_layers", {"layers": ["communes"], "subfolder": "../evil"})
    check("export_layers, a bad sub-folder: no path is made up for it", "inside the export folder you choose next" in body
          and "evil" in body and exports not in body, body)

    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.setName("Plan")
    project.layoutManager().addLayout(layout)
    layouts = os.path.join(exports, "layouts")
    body = words("export_layout", {"name": "Plan"})
    check("export_layout: the folder, the format, and that an existing file is kept", layouts in body and "PDF file" in body
          and "kept" in body and "replaced" not in body and "Writes a file" in body, body)
    run("layout1", "export_layout", {"name": "Plan"}, lambda c: c.yes_button.click())
    run("layout2", "export_layout", {"name": "Plan"}, lambda c: c.yes_button.click())
    pdfs = sorted(name for name in os.listdir(layouts) if name.endswith(".pdf")) if os.path.isdir(layouts) else []
    check("export_layout: the second export took another name, as the card said", len(pdfs) == 2
          and any(name.endswith("_2.pdf") for name in pdfs), pdfs)

    # --- a connector, the arguments of a filter -----------------------------------------------------------------------
    chat._connector_labels["mcp_hub_search"] = "Hub: Search"
    body = words("mcp_hub_search", {"query": "pipes", "limit": 5, "deep": True, "tags": ["a", "b"]})
    check("a connector action: its arguments are words", "query pipes · limit 5 · deep Yes · tags a, b" in body
          and "{" not in body and '"' not in body, body)
    check("a connector action: Undo does not reach it", undo_line("mcp_hub_search", {}).startswith("⚠ Acts outside QGIS"))

    def detail(name, arguments):
        return chat._call_detail(ToolCallPart("c2", name, arguments))

    said = detail("cross_filter", {"source_layer": "mnt", "target_layers": ["Bâtiments"], "predicates": ["Intersect"],
                                   "raster_selection": {"mode": "range", "derivative": "slope_percent", "maximum": 10},
                                   "coverage_min": 50})
    check("cross_filter, a raster source: the slope and the coverage in words", "Slope ≤ 10 %" in said
          and "at least 50 % of the area of the feature" in said and "{" not in said and "coverage min" not in said, said)
    said = detail("cross_filter", {"source_layer": "mnt", "target_layers": ["Bâtiments"],
                                   "raster_selection": {"mode": "range", "derivative": "aspect", "minimum": 135,
                                                        "maximum": 225}, "filter_source": True})
    check("cross_filter, aspect and a masked source", "Aspect from 135° to 225°" in said
          and "masked outside the selection" in said and "{" not in said, said)
    said = detail("cross_filter", {"source_layer": "mnt", "target_layers": ["Bâtiments"],
                                   "raster_selection": {"mode": "classes", "classes": [1, 3]}})
    check("cross_filter, classes", "Pixel classes 1, 3" in said and "[" not in said, said)
    said = detail("cross_filter", {"source_layer": "lidar", "target_layers": ["Bâtiments"],
                                   "point_cloud_criteria": {"classes": [2, 6], "z_min": 100}})
    check("cross_filter, a point cloud source", "Classes 2 (Ground), 6 (Building)" in said
          and "Elevation (Z) ≥ 100" in said and "{" not in said, said)
    said = detail("point_cloud_filter", {"layers": ["lidar"], "criteria": {"classes": [6], "return_number": 1}})
    check("point_cloud_filter: its criteria in words", "Classes 6 (Building)" in said and "Return number 1" in said
          and "{" not in said, said)

    # --- the keyboard: No by default, Esc, the initials; the focus is not taken from someone who types --------------------
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QApplication, QLineEdit, QPlainTextEdit
    texts_of_card = {"chip": "Permission", "heading": "H", "layers": [], "reversibility": "", "yes": "Yes", "no": "No",
                     "always": "Yes for this conversation", "always_tip": "tip", "scope": "scope", "allowed": "A",
                     "allowed_always": "AA", "refused": "R"}

    def keyboard_card():
        card = ConfirmCard(texts_of_card, "Question?", True, host)
        card.show()
        answers = []
        card.answered.connect(answers.append)
        return card, answers

    host.activateWindow()
    agent_line = QPlainTextEdit(host)
    agent_line.setObjectName("lineEdit_agent_input")
    agent_line.show()
    agent_line.setFocus()
    wait(lambda: False, 0.1)
    card, answers = keyboard_card()
    card.take_focus()
    check("keyboard: the card takes the focus from the empty line of the agent, on No", card.no_button.hasFocus(),
          QApplication.focusWidget())
    check("keyboard: No is the default button, Yes is not", card.no_button.isDefault() and not card.yes_button.isDefault())
    QTest.keyClick(card.no_button, Qt.Key.Key_Return)
    check("keyboard: Enter on the card says No", answers == ["no"], answers)
    check("keyboard: the focus goes back to the line of the agent once answered", agent_line.hasFocus(),
          QApplication.focusWidget())
    card.deleteLater()
    for label, key, modifier, expected in (("Esc", Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier, "no"),
                                           ("Ctrl+Enter", Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier, "once")):
        card, answers = keyboard_card()
        QTest.keyClick(card.yes_button, key, modifier)
        check(f"keyboard: {label} says {expected}", answers == [expected], answers)
        QTest.keyClick(card.yes_button, Qt.Key.Key_Escape)
        check(f"keyboard: a card answered answers no more ({label})", len(answers) == 1, answers)
        card.deleteLater()
    card, answers = keyboard_card()
    for letter in (Qt.Key.Key_Y, Qt.Key.Key_N, Qt.Key.Key_O, Qt.Key.Key_A):
        QTest.keyClick(card.no_button, letter)
    QTest.keyClick(card.yes_button, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    check("keyboard: no letter answers (a key typed for the next request must not allow anything), Ctrl+Y neither",
          answers == [], answers)
    card.deleteLater()

    typing = QLineEdit("brouillon", host)
    typing.show()
    typing.setFocus()
    wait(lambda: False, 0.1)
    card, answers = keyboard_card()
    card.take_focus()
    check("focus: not taken from a text field with something in it", not card.no_button.hasFocus() and typing.hasFocus(),
          QApplication.focusWidget())
    card.deleteLater()
    from qgis.PyQt.QtWidgets import QTableWidget
    table = QTableWidget(2, 2, host)  # the table of attributes, an editor of QGIS: not the agent's
    table.show()
    table.setFocus()
    wait(lambda: False, 0.1)
    card, answers = keyboard_card()
    card.take_focus()
    check("focus: not taken from another widget of QGIS (a table, the canvas, a console)", not card.no_button.hasFocus()
          and table.hasFocus(), QApplication.focusWidget())
    card.deleteLater()
    other_line = QPlainTextEdit(host)  # an empty field that is not the line of the agent
    other_line.show()
    other_line.setFocus()
    wait(lambda: False, 0.1)
    card, answers = keyboard_card()
    card.take_focus()
    check("focus: not taken from an empty field that is not the line of the agent", not card.no_button.hasFocus(),
          QApplication.focusWidget())
    card.deleteLater()
    for widget in (typing, table, other_line, agent_line):
        widget.deleteLater()

    # --- no card before an error that is certain --------------------------------------------------------------------------
    from filter_mate.ui.controllers import agent_exports
    dialogs = []
    agent_exports.choose_export_folder = lambda *args: dialogs.append(args) or None
    QgsSettings().remove(EXPORT_FOLDER_KEY)  # no export folder chosen: the first export would open the dialog
    settings()

    def result_of():
        """The answer the model got for its last call."""
        for message in reversed(provider.requests[-1]["body"]["messages"]):
            for block in message.get("content") or ():
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    return block.get("content", "")
        return ""

    for name, tool, arguments, expected in (
            ("no_layout", "export_layout", {"name": "Absent"}, "no layout 'Absent'"),
            ("evil_layout", "export_layout", {"name": "Plan", "subfolder": "../evil"}, "Invalid subfolder."),
            ("evil_layers", "export_layers", {"layers": ["communes"], "subfolder": "../evil"}, "Invalid subfolder."),
            ("no_match", "delete_features", {"layer": "communes", "expression": '"pop" > 99999999'}, "matches: nothing to delete"),
            ("no_file", "add_layer", {"source": "/nowhere/absent.gpkg"}, "this file does not exist"),
            ("bad_scheme", "add_layer", {"source": "ftp://x.example/a.gpkg"}, "only a local file or an https URL"),
            ("no_layer", "remove_layers", {"layers": ["no_such_layer"]}, "Nothing is removed: no_such_layer: layer not found")):
        before = thread_cards()
        run(name, tool, arguments, None)
        got = result_of()
        check(f"no card before a certain error: {name} (answered at once, the reason said)",
              thread_cards() == before and expected in got, (thread_cards() - before, got))
    check("no card, no folder dialog: an export with a bad sub-folder opens nothing", dialogs == [], dialogs)

    before = thread_cards()
    card = run("a_match", "delete_features", {"layer": "communes", "expression": '"pop" < 700'}, lambda c: c.no_button.click())
    check("a deletion that matches asks, and says how many", thread_cards() == before + 1 and card is not None
          and "Matching features: 6" in card.body.text().replace("\u200b", ""), card and card.body.text())
    QgsSettings().setValue(EXPORT_FOLDER_KEY, exports)

    # --- the cards of a cross filter on a raster, as the film shows them (Propose asks for every change) -----------------
    from osgeo import gdal
    from qgis.core import QgsRasterLayer
    dem_path = os.path.join(work, "mnt.tif")
    dataset = gdal.GetDriverByName("GTiff").Create(dem_path, 10, 10, 1, gdal.GDT_Float32)
    dataset.SetGeoTransform((650000, 10, 0, 6860000, 0, -10))
    dataset.GetRasterBand(1).Fill(100)
    dataset = None
    project.addMapLayer(QgsRasterLayer(dem_path, "MNT"))
    settings("propose")
    for name, selection, extra in (
            ("slope", {"mode": "range", "derivative": "slope_percent", "maximum": 10}, {"coverage_min": 50}),
            ("aspect", {"mode": "range", "derivative": "aspect", "minimum": 135, "maximum": 225}, {"filter_source": True}),
            ("classes", {"mode": "classes", "classes": [1, 3, 5]}, {})):
        arguments = {"source_layer": "MNT", "target_layers": ["communes"], "raster_selection": selection, **extra}
        card = run(f"cross_{name}", "cross_filter", arguments, lambda c: c.no_button.click())
        body = card.body.text().replace("\u200b", "") if card is not None else ""
        check(f"cross_filter card, {name}: in words, no JSON", card is not None and "{" not in body and '"' not in body
              and "raster selection" not in body, body)
        if not LANG and name == "slope":
            check("the slope card reads as the film shows it", "Slope ≤ 10 %" in body
                  and "at least 50 % of the area of the feature" in body, body)
    settings()

    if translator is not None:
        QCoreApplication.removeTranslator(translator)
    host.close()


if __name__ == "__main__":
    app = QgsApplication([], True)
    app.initQgis()
    package_root = tempfile.mkdtemp()
    base._link(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.dont_write_bytecode = True
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        base.RESULTS.append(False)
    failed = base.RESULTS.count(False)
    print(f"{len(base.RESULTS) - failed}/{len(base.RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
