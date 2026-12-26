# -*- coding: utf-8 -*-
"""Pictures of the thread of the AGENT section, scene by scene, without a screen (2026-11-29).

One scene is a realistic piece of conversation: a request with its steps and its change cards, a question of the
permissions, a failure, the suggestions that follow a request, a question, the cards of the settings and of the
memory, a chart. Each is drawn at the widths, in the themes and in the languages asked, so that a redesign of the
thread can be seen as a whole and compared with what it replaces. The thread is the real one, driven by the real
controller where the controller writes the text (the suggestions, the error words, the permission texts); no
model is called.

Run inside a qgis/qgis image, on a writable copy of the repository (see check_agent_cards.py):

    docker run --rm --user 1000:1000 --network none -v "$PWD:/src:ro" -v "$OUT:/shots" -e FM_SHOTS=/shots \\
        -e FM_REPO=/tmp/copy -e HOME=/tmp/home -e QT_QPA_PLATFORM=offscreen qgis/qgis:ltr bash -c \\
        'mkdir -p /tmp/home /tmp/copy; cp -r /src/. /tmp/copy; python3 /tmp/copy/tests/qgis_headless/capture_agent_thread.py'

``FM_WIDTHS`` (default ``380,700``), ``FM_THEMES`` (``light,dark``), ``FM_LANG`` (``fr``: the catalog of that language),
``FM_SCENES`` (names, comma separated; default all), ``FM_TAG`` (added to the file names). Writes
``<scene>_<width>_<theme><tag>.png`` into ``FM_SHOTS``.
"""
import os
import sys
import tempfile

import check_agent_chat as base  # noqa: E402  (sets the QGIS profile before QGIS starts)
import cloud_fixture  # noqa: E402
from check_agent_chat import wait  # noqa: E402

from qgis.core import (  # noqa: E402
    QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsSettings,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication  # noqa: E402
from qgis.PyQt.QtWidgets import QLabel, QToolBox  # noqa: E402

SHOTS = os.environ.get("FM_SHOTS", "/tmp/shots")
LANG = os.environ.get("FM_LANG", "")
TAG = os.environ.get("FM_TAG", "")
WIDTHS = [int(w) for w in os.environ.get("FM_WIDTHS", "380,700").split(",")]
THEMES = os.environ.get("FM_THEMES", "light,dark").split(",")
ONLY = [name for name in os.environ.get("FM_SCENES", "").split(",") if name]
HEIGHT = int(os.environ.get("FM_HEIGHT", "900"))

REQUEST = "Keep the communes of more than 10,000 people, then the buildings inside them"


ACCENTS = {"windows-blue": "#0078d4", "pink": "#e3008c", "yellow": "#ffb900", "gray": "#767676", "mac-purple": "#9a57a3"}


def paint_panel(panel, palette):
    """The dock gives the panel its background and its text color; here the panel gets them itself, so the line under the
    thread (a plain label) is read in the theme as it is in the dock."""
    from qgis.PyQt.QtGui import QColor, QPalette
    colors = QPalette(panel.palette())
    colors.setColor(QPalette.ColorRole.Window, QColor(palette["fm_bg"]))
    colors.setColor(QPalette.ColorRole.WindowText, QColor(palette["fm_text"]))
    colors.setColor(QPalette.ColorRole.Text, QColor(palette["fm_text"]))
    panel.setAutoFillBackground(True)
    panel.setPalette(colors)


def shoot_accents(panel, host, dark, tokens, build_scenes, reset):
    """The thread in several accent colors of the system, both themes, and the option in the settings dialog."""
    from filter_mate.ui.styles import accent_color as accents
    from filter_mate.adapters.agent.settings import load_settings, target_of
    from filter_mate.ui.widgets import agent_panel as module
    accents.set_mode(accents.AUTO)
    wanted = [name for name in ("turn", "confirm", "question", "cards") if name in build_scenes]
    for label, color in ACCENTS.items():
        accents.current_color = lambda color=color: color
        for theme in THEMES:
            dark["on"] = theme == "dark"
            host.resize(380, HEIGHT)
            for name in wanted:
                reset()
                host.setStyleSheet(f"QToolBox {{ background: {tokens(dark['on'])['fm_bg']}; }}")
                paint_panel(panel, tokens(dark["on"]))
                panel._refresh_look()
                build_scenes[name]()
                panel._refresh_look()
                wait(lambda: False, 0.5)
                panel.thread._fit_height()
                wait(lambda: False, 0.3)
                path = os.path.join(SHOTS, f"accent_{label}_{name}_380_{theme}{TAG}.png")
                panel.grab().save(path)
                print("CAP", path, flush=True)
    # the option, in the Model tab of the settings (Advanced)
    accents.current_color = lambda: "#e3008c"
    for theme in THEMES:
        dark["on"] = theme == "dark"
        values = load_settings()
        dialog = module.AgentSettingsDialog(values, target_of, None, accent="auto", auto_accent=("#e3008c", "system"))
        dialog.resize(520, 700)
        dialog.show()
        wait(lambda: False, 0.5)
        dialog.select_tab("provider")
        wait(lambda: False, 0.4)
        dialog.grab().save(os.path.join(SHOTS, f"accent_option_{theme}{TAG}.png"))
        dialog.close()


def main():
    from filter_mate.adapters.agent.settings import AgentSettings, save_settings, target_of
    from filter_mate.core.agent.messages import (ERROR_AUTH, ERROR_NETWORK, REASON_REFUSED, REASON_SESSION, ProviderError,
                                                 ToolCallPart)
    from filter_mate.ui.controllers import agent_chat_controller as controller_module
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController
    from filter_mate.ui.controllers.agent_error_texts import error_words
    from filter_mate.ui.styles.mockup_design import tokens
    from filter_mate.ui.widgets import agent_panel

    base.check_key_store()
    provider = base.Provider()
    cloud_fixture.open_session(provider.url, base.SECRET)
    from qgis.PyQt.QtGui import QFont
    from qgis.PyQt.QtWidgets import QApplication
    font = QFont(QApplication.font())
    font.setPointSizeF(9.0)  # the size QGIS gives the interface by default: a label without a size of its own is 12 px
    QApplication.setFont(font)
    dark = {"on": False}
    agent_panel.plugin_is_dark = lambda widget: dark["on"]
    translator = None
    if LANG:
        from qgis.PyQt.QtCore import QTranslator
        translator = QTranslator()
        translator.load(os.path.join(os.environ.get("FM_REPO", "/src"), "i18n", f"FilterMate_{LANG}.qm"))
        QCoreApplication.installTranslator(translator)
    controller_module.ask_plain = lambda *args: False
    controller_module.ask_with_conversation = lambda *args: "no"

    class Plugin:
        def get_public_api(self):
            from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
            return FilterMatePublicAPI(None)

    host = QToolBox()
    host.addItem(QLabel("filtering"), "FILTERING")
    chat = AgentChatController(lambda page: host.insertItem(0, page, "AGENT"), Plugin(), host)
    panel = chat.panel
    host.resize(380, HEIGHT)
    host.show()
    host.setCurrentWidget(panel)
    wait(lambda: panel.isVisible(), 2)
    url = provider.url
    save_settings(AgentSettings(model="claude-sonnet-5-5", base_url=url, consent=True, consent_target=target_of(url),
                                tool_families=False))
    panel.set_mode("act")
    chat._on_posture_changed("act")
    chat._refresh_ready()
    QgsSettings().setValue(chat.STARTER_OFFERED_KEY, "1")
    chat.new_conversation()

    # --- a project in which the suggestions have something to say ---------------------------------------------------
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))

    def make(kind, name, rows, fields="field=nom:string"):
        layer = QgsVectorLayer(f"{kind}?crs=EPSG:2154&{fields}", name, "memory")
        features = []
        for geometry, attributes in rows:
            feature = QgsFeature(layer.fields())
            feature.setGeometry(geometry)
            feature.setAttributes(attributes)
            features.append(feature)
        layer.dataProvider().addFeatures(features)
        return layer

    points = make("Point", "batiments", [(QgsGeometry.fromPointXY(QgsPointXY(570500 + i * 300, 6280500)), [f"B{i}"])
                                          for i in range(12)])
    squares = make("Polygon", "communes", [(QgsGeometry.fromRect(__import__("qgis.core").core.QgsRectangle(
        570000 + i * 6000, 6280000, 575500 + i * 6000, 6285500)), [f"C{i}"]) for i in range(4)])
    project.addMapLayer(points)
    project.addMapLayer(squares)  # polygons over points: not in the order of their kinds

    def words_of(name, arguments):
        call = ToolCallPart("c1", name, arguments)
        text = chat._confirm_text(call)
        return call, text

    def confirm_texts(call, text, with_conversation=True):
        reversibility = chat._reversibility_text(call)
        scope = chat._scope_line(call) if with_conversation else ""
        shown = text[:-len(reversibility)].rstrip() if reversibility and text.endswith(reversibility) else text
        QCoreApplication.translate("AgentPanel", "x")
        tr = lambda s: QCoreApplication.translate("AgentChat", s)  # noqa: E731
        return {"chip": tr("Permission"), "heading": tr("The agent asks before it acts"),
                "layers": chat._confirm_layers(call), "reversibility": reversibility,
                "yes": tr("Yes"), "no": tr("No"),
                "always": QCoreApplication.translate("AgentPanel", "Yes for this conversation"),
                "always_tip": scope, "scope": scope, "allowed": tr("Allowed"),
                "allowed_always": tr("Allowed for this conversation"), "refused": tr("Refused")}, shown

    def reset():
        chat.new_conversation()
        panel.set_working(False)
        panel.set_status("")
        panel.thread.set_hint("")
        panel.set_can_compare(False) if hasattr(panel, "set_can_compare") else None
        wait(lambda: False, 0.05)

    def steps(done, running=None, fold=False):
        for text in done:
            panel.add_step(text)
        if running:
            panel.add_step(running)
        else:
            panel.finish_steps()
        if fold:
            panel.clear_steps()

    def change(text, detail, count, layers, ok=True, undone=False):
        card = panel.add_action(text, ok, detail, count, layers, undone)
        if ok and not undone:  # the steps of the last request can be compared one by one
            card.compare_key = ("step", text)
            card.set_compare(True)
        return card

    def answer(text):
        panel.add_text(text)
        panel.end_answer()

    ANSWER = ("Nine communes of the twelve have **more than 10,000 people**. I kept them on the map, then the "
              "40 buildings that sit inside them.")

    # --- the scenes ------------------------------------------------------------------------------------------------

    def scene_turn():
        """A request that changed the map: folded steps, two cards (Undo, Compare), the answer, the suggestions."""
        panel.add_user(REQUEST)
        skill = chat._describe(ToolCallPart("c0", "load_skill", {"name": "filtering"}))  # a skill joined at once (5.1.4)
        steps([skill, "Read the layers of the project", "Filter on communes", "Filter on batiments by communes"],
              fold=True)
        change("Filter on communes: population > 10000", "\"population\" > 10000", "9 / 12", ("communes",))
        change("Filter on batiments by communes", "intersects", "40 / 60", ("batiments",))
        answer(ANSWER)
        panel.set_can_compare(True)
        panel.thread.set_undo_possible(True)
        chat._request_posture = "act"
        chat._layers_before_request = set()
        chat._suggested = set()
        chat._offer_map_suggestions()
        if hasattr(chat, "_usage_details"):  # the line says how long, the tooltip what it weighed (5.1.4)
            import time
            chat._request_started = time.monotonic() - 14
            chat._usage_spent = lambda: (12430, 9800, 310)
            panel.set_status(chat._took_words(), tooltip=chat._usage_details())
        else:
            chat._say("This request: 12,430 tokens read (9,800 from the cache), 310 written")

    def scene_working():
        """Mid-request: the steps open, the one running, the help line under the thread."""
        panel.add_user(REQUEST)
        steps(["Read the layers of the project", "Filter on communes"], "Filter on batiments by communes")
        change("Filter on communes: population > 10000", "\"population\" > 10000", "9 / 12", ("communes",))
        panel.set_working(True)

    def scene_confirm():
        """A question of the permissions holds the turn."""
        panel.add_user("Remove the layer batiments and export the communes to GeoPackage")
        steps(["Read the layers of the project"], "Remove the layer batiments")
        call, text = words_of("remove_layers", {"layer_names": ["batiments"]})
        texts, shown = confirm_texts(call, text)
        panel.add_confirm_card(texts, shown, True)
        panel.set_working(True)

    def scene_error():
        """A request that failed, then another failure: connection refused, session ended."""
        panel.add_user(REQUEST)
        steps([], "Read the layers of the project")
        panel.finish_steps(False)
        panel.clear_steps()
        error = ProviderError(ERROR_NETWORK, "Connection refused", reason=REASON_REFUSED)
        words = error_words(error, model="claude-sonnet-5-5", address=url)
        settings = QCoreApplication.translate("AgentPanel", "Open the settings")
        again = QCoreApplication.translate("AgentPanel", "Send it again")
        try:  # the card holds its second action (5.1.4); before, a button under the card
            panel.show_error(words.title, words.advice, False, again, lambda: None,
                             settings if words.settings_too else "", (lambda: None) if words.settings_too else None)
        except TypeError:
            panel.show_error(words.title, words.advice, False, again, lambda: None)
            if words.settings_too:
                panel.add_link(settings, lambda: None)
        panel.add_user("Show me the roads longer than 2 km")
        expired = QCoreApplication.translate("AgentPanel", "Your Cloud session expired. Sign in again.")
        panel.show_error(error_words(ProviderError(ERROR_AUTH, expired, reason=REASON_SESSION)).title, "", True)

    def scene_question():
        """ask_user: two questions with choices and a free answer."""
        from filter_mate.core.agent.questions import parse_questions
        panel.add_user("Show the hospitals near the river")
        steps(["Read the layers of the project"], fold=True)
        questions = parse_questions([
            {"header": "Source", "question": "Which source should I search for the hospitals?", "multiSelect": False,
             "options": [{"label": "IGN BD TOPO", "description": "Roads, buildings and services of France, WFS"},
                         {"label": "OpenStreetMap", "description": "Worldwide, by tags; less regular"},
                         {"label": "Cadastre", "description": "Parcels only"}]},
            {"header": "Distance", "question": "How near is near?", "multiSelect": False,
             "options": [{"label": "200 m", "description": ""}, {"label": "1 km", "description": ""}]}])
        panel.add_question_card({"other": QCoreApplication.translate("AgentPanel", "Other"),
                                 "answer": QCoreApplication.translate("AgentPanel", "Answer"),
                                 "close": QCoreApplication.translate("AgentPanel", "Close the question"),
                                 "no_answer": QCoreApplication.translate("AgentPanel", "No answer")}, questions)
        panel.set_working(True)

    def scene_cards():
        """The starter sources, a note to keep in memory, a change of the settings, a chart, a file."""
        QgsSettings().setValue(chat.STARTER_OFFERED_KEY, "")
        panel.add_user("What can you do with this project?")
        chat.offer_starter_sources_once()
        tr = lambda s: QCoreApplication.translate("AgentChat", s)  # noqa: E731
        panel.add_memory_card({"heading": tr("Keep this in memory for the next projects?"),
                               "undo": tr("Undo")},
                              "The communes of the Haute-Garonne are in EPSG:2154", True,
                              [("keep", tr("Keep"), True), ("decline", tr("No"), True)], ())
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="480" height="260"><rect width="480" height="260" '
               'fill="#fff"/><rect x="30" y="140" width="50" height="90" fill="#4a7ab5"/><rect x="110" y="90" '
               'width="50" height="140" fill="#4a7ab5"/><rect x="190" y="40" width="50" height="190" '
               'fill="#4a7ab5"/><rect x="270" y="110" width="50" height="120" fill="#4a7ab5"/></svg>')
        panel.add_chart("Population per commune", svg, "Source: communes, field population", lambda f: None,
                        lambda b: None)
        panel.add_output("/home/user/exports/communes.gpkg", "communes.gpkg")

    def scene_undone():
        """After an Undo: the cards of the turn grayed, the note, the next request."""
        panel.add_user(REQUEST)
        steps(["Filter on communes", "Filter on batiments by communes"], fold=True)
        change("Filter on communes: population > 10000", "\"population\" > 10000", "9 / 12", ("communes",), undone=True)
        change("Filter on batiments by communes", "intersects", "40 / 60", ("batiments",), undone=True)
        panel.add_note(QCoreApplication.translate("AgentChat", "Undone: {}").format("Filter on communes"))
        panel.add_user("Do it again but with 20,000")
        steps(["Filter on communes"], fold=True)
        change("Filter on communes: population > 20000", "\"population\" > 20000", "4 / 12", ("communes",))
        change("Filter on roads", "The layer roads has no field named nature", "", (), ok=False)
        panel.set_can_compare(True)
        panel.thread.set_undo_possible(True)

    def scene_full():
        """A conversation as a user lives it: a question, a permission, a change, a failure, suggestions."""
        panel.add_user("What layers does this project hold?")
        answer("The project holds **2 layers**: `communes` (polygons, 12) and `batiments` (points, 60).")
        panel.add_user(REQUEST)
        steps(["Filter on communes", "Filter on batiments by communes"], fold=True)
        change("Filter on communes: population > 10000", "\"population\" > 10000", "9 / 12", ("communes",))
        change("Filter on batiments by communes", "intersects", "40 / 60", ("batiments",))
        answer(ANSWER)
        panel.set_can_compare(True)
        panel.thread.set_undo_possible(True)
        chat._request_posture = "act"
        chat._layers_before_request = set()
        chat._suggested = set()
        chat._offer_map_suggestions()
        panel.add_user("Remove the layer batiments")
        steps([], "Remove the layer batiments")
        call, text = words_of("remove_layers", {"layer_names": ["batiments"]})
        texts, shown = confirm_texts(call, text)
        panel.add_confirm_card(texts, shown, True)

    scenes = [("turn", scene_turn), ("working", scene_working), ("confirm", scene_confirm), ("error", scene_error),
              ("question", scene_question), ("cards", scene_cards), ("undone", scene_undone), ("full", scene_full)]
    os.makedirs(SHOTS, exist_ok=True)
    if os.environ.get("FM_ACCENTS"):
        shoot_accents(panel, host, dark, tokens, dict(scenes), reset)
        host.close()
        return
    for theme in THEMES:
        dark["on"] = theme == "dark"
        for width in WIDTHS:
            host.resize(width, HEIGHT)
            for name, build in scenes:
                if ONLY and name not in ONLY:
                    continue
                reset()
                host.setStyleSheet(f"QToolBox {{ background: {tokens(dark['on'])['fm_bg']}; }}")
                paint_panel(panel, tokens(dark["on"]))
                panel._refresh_look()
                build()
                panel._refresh_look()
                wait(lambda: False, 0.4)
                panel.thread._fit_height()
                wait(lambda: False, 0.3)
                path = os.path.join(SHOTS, f"{name}_{width}_{theme}{TAG}.png")
                panel.grab().save(path)
                print("CAP", path, flush=True)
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
    os._exit(0)
