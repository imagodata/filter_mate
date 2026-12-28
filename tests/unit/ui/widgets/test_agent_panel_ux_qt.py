# -*- coding: utf-8 -*-
"""The AGENT panel made easier to read (2026-11-24, the row under the line and the menu again in 5.1.4), on real Qt
widgets (PyQt5, offscreen): the steps of a request folded rather than taken away, the line to ask that says the mode,
the row (mode in words, History, New, the button of the menu), the menu in six entries.

Loaded under a private package with ``qgis.PyQt`` pointing at PyQt5 for the import only (the root conftest mocks Qt
for the other tests), and ``qgis.core`` mocked. Skipped without PyQt5 (run it in a qgis/qgis image).
"""
import importlib
import os
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

try:
    from PyQt6 import QtCore, QtGui, QtTest, QtWidgets
except ImportError:
    QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
    from PyQt5 import QtCore, QtGui, QtTest

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_panel_ux_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets, "qgis.PyQt.QtNetwork": MagicMock(), "qgis.PyQt.QtXml": MagicMock()}
    if "qgis.core" not in sys.modules:
        qt["qgis.core"] = MagicMock()
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                           (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent"),
                           (".ui", _ROOT / "ui"), (".ui.widgets", _ROOT / "ui" / "widgets"),
                           (".ui.styles", _ROOT / "ui" / "styles")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        return app, importlib.import_module(f"{_PKG}.ui.widgets.agent_panel")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, panel_module = _load()


@pytest.fixture(autouse=True)
def real_qt_icons(monkeypatch):
    """The icon renderer imports Qt lazily; use real Qt for each test, including QtSvg."""
    qt_svg = importlib.import_module(QtWidgets.__package__ + ".QtSvg")
    for name, module in (("QtCore", QtCore), ("QtGui", QtGui), ("QtWidgets", QtWidgets), ("QtSvg", qt_svg)):
        monkeypatch.setitem(sys.modules, "qgis.PyQt." + name, module)


def test_a_long_question_is_asked_in_a_dialog_that_scrolls(monkeypatch):
    """27/12/2026: whole in a box, a long expression pushed Yes and No off the screen."""
    asked, long = [], "x" * 5000 + " the end"
    monkeypatch.setattr(panel_module, "QMessageBox", MagicMock(side_effect=AssertionError("a box does not scroll")))
    monkeypatch.setattr(panel_module, "ask_code", lambda *arguments: asked.append(arguments) or True)
    assert panel_module.ask_plain(None, "Title", long) is True
    assert panel_module.ask_with_conversation(None, "Title", long, "scope") == panel_module.ANSWER_ONCE
    assert asked == [(None, "Title", "", long)] * 2
    monkeypatch.setattr(panel_module, "ask_code", lambda *arguments: False)
    assert panel_module.ask_with_conversation(None, "Title", long) == panel_module.ANSWER_NO


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    """The settings the panel keeps (Auto agreed, what Enter does) never touch those of the machine."""
    store = {}
    monkeypatch.setattr(panel_module, "QSettings", lambda: types.SimpleNamespace(
        value=lambda key, default="", **_kw: store.get(key, default), setValue=store.__setitem__))
    return store


@pytest.fixture(autouse=True)
def panels_deleted():
    """The panels of a test are deleted after it, whatever it closed. A panel left alive is only freed by a pass of
    the garbage collector, and its events not yet handled (its polish, then its look restyled) are handled by the
    next loop that runs: a 100 ms loop of a test of another file took over a second (2026-11-30, TestView of
    test_agent_widgets_qt), and its thread stopped before settling its view."""
    yield
    for widget in QtWidgets.QApplication.topLevelWidgets():
        if isinstance(widget, panel_module.AgentPanel):
            widget.close()
            widget.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _ready_panel():
    panel = panel_module.AgentPanel()
    panel.set_ready(True, "Claude")
    panel.ask_confirmation = lambda _title, _text: True  # a question of the panel is answered without a window
    return panel


def test_designer_commands_write_an_editable_request_without_sending():
    """The four buttons of the Designer workspace are commands of the line now: /ideas /styles /layout /themes."""
    panel = _ready_panel()
    sent = []
    panel.send_requested.connect(sent.append)
    assert not hasattr(panel, "designer_frame") and not hasattr(panel, "designer_buttons")
    assert [name for name, _detail, _text in panel.input.commands] == ["ideas", "styles", "layout", "themes"]
    for name, detail, text in panel.input.commands:
        assert detail.startswith("Insert an editable request") and len(text) > 40
        panel.input.setText("/" + name[:3])
        panel.input.moveCursor(QtGui.QTextCursor.MoveOperation.End)
        panel.input._insert_skill(("command", name))
        assert panel.input.text() == text
    assert not sent and not panel.designer_mode
    panel.set_designer_mode(True)
    assert panel.designer_mode
    panel.close()


def test_the_commands_are_offered_with_the_skills_in_the_same_list():
    panel = _ready_panel()
    panel.input.skill_rows = lambda: [("/brainstorm — Explore", "brainstorm")]
    rows = panel.input._command_rows()
    assert [label.split(" \u2014 ")[0] for label, _name in rows] == ["/ideas", "/styles", "/layout", "/themes"]
    panel.input.setText("/st")
    panel.input.moveCursor(QtGui.QTextCursor.MoveOperation.End)
    panel.input._insert_skill("styles")  # the skill of the same name as a command stays a skill
    assert panel.input.text() == "/styles "
    panel.close()


def test_network_icon_follows_drafts_voice_and_paused_queue_without_hiding_after_work():
    panel = _ready_panel()
    panel.show()
    _APP.processEvents()
    icon = panel.activity_icon
    assert icon.isVisible() and icon.display_phase == 'idle' and not icon.animated
    panel.input.setText('my request')
    assert icon.display_phase == 'drafting' and not icon.animated
    panel.set_working(True)
    panel.set_activity_phase('exporting')
    panel.input.setText('a correction while exporting')
    assert icon.display_phase == 'exporting'
    panel.queue_message('next request', 'respond')
    panel.pause_queued()
    panel.input.clear()
    panel.set_working(False)
    assert icon.display_phase == 'queued' and icon.isVisible() and not icon.animated
    panel.cancel_queued()
    assert icon.display_phase == 'drafting'
    panel.input.clear()
    panel.set_speech_state('recording')
    assert icon.display_phase == 'listening' and icon.animated
    panel.set_speech_state('transcribing')
    assert icon.display_phase == 'transcribing' and icon.animated
    panel.set_speech_state('idle')
    assert icon.display_phase == 'complete' and not icon.animated
    panel.close()


@pytest.mark.parametrize('paused', [False, True])
def test_native_interface_handoff_holds_automatic_followups_until_the_dialog_closes(paused):
    panel = _ready_panel()
    sent = []
    panel.queued_send_requested.connect(lambda text, posture: sent.append((text, posture)))
    panel.set_working(True)
    panel.queue_message('next request', 'respond')
    if paused:
        panel.pause_queued()
    with panel.hold_queued():
        panel.set_working(False)
        _APP.processEvents()
        with panel.hold_queued():
            panel._send_queued()
            assert not sent
        _APP.processEvents()
        assert not sent and panel.queued == 'next request'
    _APP.processEvents()
    assert sent == ([] if paused else [('next request', 'respond')])


def test_the_steps_fold_into_one_line_that_opens_them():
    panel = _ready_panel()
    panel.add_user("garde les communes")
    panel.add_step("Reading communes")
    panel.add_step("Filter on communes")
    panel.finish_steps(True)
    panel.clear_steps()
    thread = panel.thread
    toggle = thread.findChild(QtWidgets.QPushButton, "pushButton_agent_steps")
    assert toggle is not None and toggle.text().startswith("\u25b8") and "Steps: 2" in toggle.text()
    steps = [item.widget for item in thread._items if item.kind == "step_kept"]
    assert len(steps) == 2 and not any(widget.isVisibleTo(thread) for widget in steps)
    order = [item.kind for item in thread._items]
    assert order.index("steps") < order.index("step_kept")  # the line sits above the steps it folds
    toggle.click()
    assert all(widget.isVisibleTo(thread) for widget in steps) and toggle.text().startswith("\u25be")
    toggle.click()
    assert not any(widget.isVisibleTo(thread) for widget in steps)
    # A next request starts its own steps: the folded ones are not marked again, nor folded twice.
    panel.add_user("et les bâtiments")
    panel.add_step("Filter on batiments")
    panel.clear_steps()
    assert len(thread.findChildren(QtWidgets.QPushButton, "pushButton_agent_steps")) == 2
    panel.clear_thread()
    assert thread.is_empty()


def test_a_failed_step_is_said_on_the_folded_line():
    panel = _ready_panel()
    panel.add_step("Download")
    panel.finish_steps(False)
    panel.clear_steps()
    toggle = panel.thread.findChild(QtWidgets.QPushButton, "pushButton_agent_steps")
    assert "one failed" in toggle.text()


def test_no_step_no_line():
    panel = _ready_panel()
    panel.clear_steps()
    assert panel.thread.findChild(QtWidgets.QPushButton, "pushButton_agent_steps") is None


def test_the_line_to_ask_says_the_mode():
    panel = _ready_panel()
    panel.set_mode(panel_module.ACT)
    assert panel.input.placeholderText() == "Ask the agent…"
    panel.set_mode(panel_module.ASK)
    assert panel.input.placeholderText() == "Ask a question about the project…"
    panel.set_mode(panel_module.PLAN)
    # Propose plans nothing first since the postures: it asks as Act does, and says its name.
    assert panel.input.placeholderText() == "Propose · Ask the agent…"
    panel.set_mode("auto")  # Auto says its name the same way
    assert panel.input.placeholderText() == "Auto · Ask the agent…"
    panel.set_mode("propose")
    assert panel.input.placeholderText() == "Propose · Ask the agent…"
    panel.set_ready(False)
    assert panel.input.placeholderText() == "Connect to FilterMate Cloud to start"


def test_the_line_without_an_account_looks_off_and_says_what_to_do():
    """2026-12-23: disabled, it kept the look of a line that takes text, and read « Connect a provider to start »
    while the welcome above it speaks of a FilterMate Cloud account."""
    panel = _ready_panel()
    panel.set_ready(False)
    hint = "Connect to FilterMate Cloud to start"
    assert not panel.input.isEnabled()
    assert panel.input.toolTip() == hint and panel.input.accessibleDescription() == hint
    assert "QPlainTextEdit#lineEdit_agent_input:disabled" in panel.styleSheet()
    assert panel.input.hint_color == QtGui.QColor(panel._tokens()["fm_text_muted"])
    panel.set_ready(True, "Claude")
    assert panel.input.isEnabled() and "/" in panel.input.toolTip()  # the hint of « / » and « @ » is back
    panel.close()


def _drawn_in(widget, colour):
    """How many pixels of ``widget`` are drawn close to ``colour``."""
    image = widget.grab().toImage()
    wanted = QtGui.QColor(colour)
    count = 0
    for x in range(image.width()):
        for y in range(image.height()):
            pixel = image.pixelColor(x, y)
            if (abs(pixel.red() - wanted.red()) < 60 and abs(pixel.green() - wanted.green()) < 110
                    and abs(pixel.blue() - wanted.blue()) < 110):
                count += 1
    return count


def test_the_hint_of_the_empty_line_is_drawn_by_the_line_itself():
    """Qt 5.15 decides whether the placeholder of a QPlainTextEdit shows only when its text changes: set on a line
    that had changed while it had none, it was never drawn, and the line of the agent stayed blank under QGIS 3.44
    (2026-12-23). The line draws it, and leaves Qt without a placeholder so that it is never drawn twice."""
    line = panel_module.AgentInput()
    line.setStyleSheet("QPlainTextEdit { background: #ffffff; color: #000000; border: none; }")
    line.resize(320, 34)
    line.hint_color = QtGui.QColor("#ff0000")
    line.setPlainText("x")
    line.setPlainText("")  # its text changed without a hint: what hid the placeholder of Qt 5 for good
    assert _drawn_in(line, "#ff0000") == 0
    line.setPlaceholderText("Ask the agent")
    assert line.placeholderText() == "Ask the agent"
    assert QtWidgets.QPlainTextEdit.placeholderText(line) == ""
    assert _drawn_in(line, "#ff0000") > 10
    line.setPlainText("typed")
    assert _drawn_in(line, "#ff0000") == 0  # no hint over what is typed
    line.setPlainText("")
    assert _drawn_in(line, "#ff0000") > 10
    line.hint_color = None  # without the colour of the theme: the placeholder colour of the palette
    palette = line.palette()
    palette.setColor(QtGui.QPalette.ColorRole.PlaceholderText, QtGui.QColor("#ff0000"))
    line.setPalette(palette)
    assert _drawn_in(line, "#ff0000") > 10
    line.close()


def test_the_hint_of_a_line_that_takes_nothing_yet_is_written_on_two_lines():
    """25/12/2026: in a dock of 327 px, « Connectez-vous à FilterMate C… » did not say what to do."""
    line = panel_module.AgentInput()
    line.setStyleSheet("QPlainTextEdit { background: #ffffff; color: #000000; border: none; }")
    said = "Connectez-vous à FilterMate Cloud pour commencer"
    line.resize(line.fontMetrics().horizontalAdvance(said) * 2 // 3, 34)
    line.setPlaceholderText(said)
    line.show()
    one = line.height()
    assert len(line._hint_shown()) == 1 and line._hint_shown()[0].endswith("…")  # it takes a request: one line
    line.setEnabled(False)
    shown = line._hint_shown()
    assert len(shown) == 2 and " ".join(shown) == said
    assert line.height() >= 2 * line.fontMetrics().lineSpacing() and line.height() >= one
    line.resize(line.fontMetrics().horizontalAdvance(said) * 2, line.height())
    assert line._hint_shown() == [said] and line.height() == one  # wide enough: as before
    line.resize(line.fontMetrics().horizontalAdvance(said) // 4, line.height())
    shown = line._hint_shown()
    assert len(shown) == line.HINT_LINES and shown[-1].endswith("…")  # never more: the end is in its tooltip
    small, font = line.font(), line.font()
    font.setPointSize(font.pointSize() + 8)
    line.setFont(font)  # a larger text asked of QGIS
    assert line.height() >= line.HINT_LINES * line.fontMetrics().lineSpacing()
    line.setFont(small)
    line.setEnabled(True)
    assert line.height() == one
    line.close()


def test_a_hint_longer_than_the_line_is_cut_not_wrapped():
    """The line is as tall as its text: a hint that wrapped would lose its second line."""
    line = panel_module.AgentInput()
    line.setStyleSheet("QPlainTextEdit { background: #ffffff; color: #000000; border: none; }")
    line.hint_color = QtGui.QColor("#ff0000")
    line.setPlaceholderText("Propose · Ask the agent what it should do with the layers of this project " * 3)
    line.resize(160, 34)
    height = line.height()
    assert _drawn_in(line, "#ff0000") > 10 and line.height() == height
    image = line.grab().toImage()
    lowest = max((y for x in range(image.width()) for y in range(image.height())
                  if image.pixelColor(x, y).red() > 200 and image.pixelColor(x, y).green() < 110), default=0)
    assert lowest < 2 * line.fontMetrics().lineSpacing()  # one line of text, no second one under it
    line.close()


def test_the_hint_starts_where_the_text_is_typed_in_a_language_read_from_the_right():
    """QGIS in Arabic: the line is typed from its right edge. A QTextOption is read from the left unless told, and
    the hint stood at the other end of the line (review of 2026-12-23)."""
    def middle_of_the_hint(direction):
        line = panel_module.AgentInput()
        line.setLayoutDirection(direction)
        line.setStyleSheet("QPlainTextEdit { background: #ffffff; color: #000000; border: none; }")
        line.hint_color = QtGui.QColor("#ff0000")
        line.setPlaceholderText("Ask")
        line.resize(320, 34)
        image = line.grab().toImage()
        red = [x for x in range(image.width()) for y in range(image.height())
               if image.pixelColor(x, y).red() > 200 and image.pixelColor(x, y).green() < 110]
        line.close()
        assert red
        return sum(red) / len(red), image.width()

    at, width = middle_of_the_hint(QtCore.Qt.LayoutDirection.LeftToRight)
    assert at < width / 3
    at, width = middle_of_the_hint(QtCore.Qt.LayoutDirection.RightToLeft)
    assert at > 2 * width / 3


@pytest.mark.parametrize('dark', [False, True])
def test_modes_use_neutral_toolbar_colors(dark):
    panel = _ready_panel()
    panel._dark = lambda: dark
    sheets = []
    for mode in (panel_module.ASK, panel_module.PLAN, panel_module.ACT, "auto"):
        panel.set_mode(mode)
        sheets.append(panel.styleSheet())
        image = panel.mode_button.icon().pixmap(22, 22).toImage()
        colors = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())
                  if image.pixelColor(x, y).alpha()]
        assert colors and all(color.red() == color.green() == color.blue() for color in colors)
    assert len(set(sheets)) == 1
    panel.close()


def test_each_mode_has_its_own_icon_apart_from_history_and_new():
    """Respond, Propose, Act and Auto show four icons, none of them the one of Recipes, of Push or of Queue
    (2026-11-29: Propose wore the icon of Recipes and Act the one of Push). The button shows the icon of the entry
    ticked in its menu."""
    panel = _ready_panel()

    def drawn(icon):
        image = icon.pixmap(22, 22).toImage()
        return tuple(image.pixelColor(x, y).alpha() for x in range(image.width()) for y in range(image.height()))

    shown = {}
    for mode in (panel_module.ASK, panel_module.PLAN, panel_module.ACT, "auto"):
        panel.set_mode(mode)
        shown[mode] = drawn(panel.mode_button.icon())
        assert any(shown[mode]), mode
        assert shown[mode] == drawn(panel._mode_actions[panel._posture][0].icon())
    assert len(set(shown.values())) == 4
    others = {drawn(panel.history_button.icon()), drawn(panel.new_button.icon())}
    assert not others & set(shown.values())
    panel.close()


def test_four_modes_in_the_menu_and_auto_only_from_it():
    """One axis: Answer, Propose, Act, Auto, each with its words; the button, its tooltip and the line say the mode.
    Nothing but a click on Auto in the menu picks it (set_mode only shows what the controller restores)."""
    panel = _ready_panel()
    menu = panel.mode_button.menu()
    entries = [action.text() for action in menu.actions() if action.text()]
    assert [entry.split(" \u2014 ")[0] for entry in entries] == ["Answer", "Propose", "Act", "Auto"]
    assert "asks before code, settings, connectors, new sites and your files" in entries[3]
    assert "other addresses" in entries[2] and "follows the permissions saved" not in entries[2]
    picked, legacy = [], []
    panel.posture_changed.connect(picked.append)
    panel.mode_changed.connect(legacy.append)
    panel.set_mode("act")
    assert not picked
    panel._mode_actions["auto"][0].trigger()
    assert picked == ["auto"] and legacy == ["act"] and panel.posture() == "auto" and panel.mode() == "act"
    assert panel._mode_actions["auto"][0].isChecked() and not panel._mode_actions["act"][0].isChecked()
    tip = panel.mode_button.toolTip()
    assert tip.startswith("Auto\n") and "Auto asks only before code" in tip and "saved permissions" not in tip
    assert "an address for a new site" in panel.mode_button.toolTip()
    assert panel.mode_button.accessibleName().endswith(": Auto")
    assert panel.input.placeholderText() == "Auto · Ask the agent…"
    panel._mode_actions["auto"][0].trigger()  # the one already picked: nothing told again
    assert picked == ["auto"]
    panel._mode_actions["act"][0].trigger()
    assert picked == ["auto", "act"] and panel.input.placeholderText() == "Ask the agent…"
    panel.close()


def test_the_first_choice_of_auto_asks_what_it_does_and_a_refusal_changes_nothing(isolated_settings):
    panel = _ready_panel()
    asked = []
    panel.ask_confirmation = lambda title, text: asked.append((title, text)) or False
    picked = []
    panel.posture_changed.connect(picked.append)
    panel._mode_actions["auto"][0].trigger()
    assert len(asked) == 1 and asked[0][0] == "Auto mode"
    for words in ("reads the web", "exports", "removes layers", "deletes features", "code", "settings of FilterMate",
                  "connectors", "a site it does not know", "a file it did not write"):
        assert words in asked[0][1]
    assert picked == [] and panel.posture() == "act" and not panel._mode_actions["auto"][0].isChecked()
    assert panel._mode_actions["act"][0].isChecked()
    assert not isolated_settings  # a refusal is kept nowhere: it asks again next time
    panel.close()


def test_auto_agreed_once_is_not_asked_again_and_is_never_set_by_the_panel(isolated_settings):
    panel = _ready_panel()
    asked = []
    panel.ask_confirmation = lambda title, text: asked.append(title) or True
    panel._mode_actions["auto"][0].trigger()
    assert panel.posture() == "auto" and len(asked) == 1
    panel._mode_actions["act"][0].trigger()
    panel._mode_actions["auto"][0].trigger()
    assert panel.posture() == "auto" and len(asked) == 1  # agreed once: it stays agreed
    again = panel_module.AgentPanel()
    again.ask_confirmation = lambda *_a: asked.append("again") or True
    again.set_mode("auto")  # what the controller restores is only shown: no question, no change
    assert again.posture() == "auto" and asked == ["Auto mode"]
    fresh = panel_module.AgentPanel()
    assert fresh.posture() == "act"  # never by default
    panel.close()


def test_a_message_queued_in_auto_keeps_its_mode():
    panel = _ready_panel()
    sent = []
    panel.queued_send_requested.connect(lambda text, posture: sent.append((text, posture)))
    panel.set_mode("auto")
    panel.set_working(True)
    panel.input.setText("then export them")
    panel._on_send(alternate=panel._followup_mode == "push")  # queued, not pushed
    panel.set_mode("act")  # picked later: the queued message keeps Auto
    panel.input.setText("and then this")
    panel._on_send(alternate=panel._followup_mode == "push")
    assert [posture for _text, posture in panel._queue] == ["auto", "act"]
    panel.set_working(False)
    _APP.processEvents()
    assert sent[:1] == [("then export them", "auto")]
    panel.close()


def test_new_conversation_stays_in_place_and_follows_the_thread():
    panel = _ready_panel()
    seen = []
    panel.new_conversation_requested.connect(lambda: seen.append(True))
    assert panel.new_button.isVisibleTo(panel) and not panel.new_button.isEnabled()
    panel.add_user("garde les communes")
    assert panel.new_button.isVisibleTo(panel) and panel.new_button.isEnabled()
    panel.set_working(True)
    assert not panel.new_button.isEnabled()
    panel.set_working(False)
    panel.new_button.click()
    assert seen == [True]
    panel.clear_thread()
    assert panel.new_button.isVisibleTo(panel) and not panel.new_button.isEnabled()


def test_the_row_has_words_tooltips_and_accessible_names():
    panel = _ready_panel()
    panel.resize(420, 480)
    panel.show()
    _APP.processEvents()
    for button, word in ((panel.history_button, "History"), (panel.new_button, "New")):
        assert button.text() == word and not button.icon().isNull()
        assert button.toolTip() and button.accessibleName()
    assert panel.mode_button.text().startswith("Act") and not panel.mode_button.icon().isNull()
    assert panel.mode_button.toolTip().splitlines()[0] == "Act"
    assert "Act" in panel.mode_button.accessibleName()
    assert panel.more_button.text() == "⋯" and panel.more_button.accessibleName() == "More actions"
    panel.close()


def test_the_words_of_history_and_new_go_when_the_row_is_too_narrow_but_not_the_mode():
    panel = _ready_panel()
    panel.resize(250, 480)
    panel.show()
    _APP.processEvents()
    assert panel.history_button.text() == "" and panel.new_button.text() == ""
    assert panel.mode_button.text().startswith("Act")
    assert panel.history_button.accessibleName() and panel.new_button.accessibleName()
    panel.resize(420, 480)
    _APP.processEvents()
    assert panel.history_button.text() == "History"
    panel.close()


def test_history_state_follows_the_page_and_back_button():
    panel = _ready_panel()
    panel.history_requested.connect(panel.show_history)
    panel.history_button.click()
    assert panel.history_shown and panel.history_button.isChecked()
    panel.back_button.click()
    assert not panel.history_shown and not panel.history_button.isChecked()


def test_navigation_and_menu_icons_refresh_together_when_the_theme_changes():
    panel = _ready_panel()
    panel._dark = lambda: False
    panel._refresh_look()
    light = panel.history_button.icon().cacheKey()
    panel._dark = lambda: True
    panel._refresh_look()
    assert panel.history_button.icon().cacheKey() != light
    assert not panel.settings_action.icon().isNull() and not panel.save_project_action.icon().isNull()


def test_the_recipes_of_the_history_keep_their_words_and_icons():
    panel = _ready_panel()
    panel.set_recipes([{"id": "r1", "name": "Filter communes", "steps": [{"label": "Filter"}]}], True, "")
    assert panel.recipe_run_button.text() == "Run without the model" and not panel.recipe_run_button.icon().isNull()
    assert not panel.recipe_remove_button.icon().isNull() and not panel.save_recipe_button.icon().isNull()
    panel.select_recipe("r1")
    assert panel.recipe_run_button.isEnabled() and panel.recipe_steps_view.toPlainText() == "1. Filter"
    seen = []
    panel.recipe_run_requested.connect(seen.append)
    panel.recipe_run_button.click()
    assert seen == ["r1"]


def test_toolbar_fits_a_narrow_panel():
    panel = _ready_panel()
    panel.add_user("Filter the buildings")
    panel.resize(280, 480)
    panel.show()
    _APP.processEvents()
    assert panel.width() == 280
    for button in (panel.history_button, panel.new_button, panel.mode_button, panel.more_button):
        assert panel.rect().contains(button.geometry())
    panel.close()


def test_long_model_name_is_elided_but_stays_available_in_the_tooltip():
    panel = _ready_panel()
    model = "Claude · a very long model name that cannot fit beside the navigation"
    panel.set_ready(True, model)
    panel.resize(280, 480)
    panel.show()
    _APP.processEvents()
    assert panel.destination.text().endswith("…")
    assert model in panel.destination.toolTip()
    assert model in panel.destination.accessibleName()
    panel.close()


def test_effort_is_hidden_without_support_and_offers_only_supported_levels():
    panel = _ready_panel()
    assert not panel.effort_button.isVisibleTo(panel)
    seen = []
    panel.effort_changed.connect(seen.append)
    panel.set_effort_options(('low', 'medium', 'high'), 'medium')
    assert panel.effort_button.isVisibleTo(panel)
    assert not panel.effort_button.icon().isNull()
    assert list(panel._effort_actions) == ['', 'low', 'medium', 'high']
    assert panel._effort_action_group.isExclusive()
    assert panel._effort_actions['medium'].isChecked()
    assert 'Medium' in panel.effort_button.toolTip()
    assert seen == []  # displaying the control never sets a level
    panel._effort_actions['high'].trigger()
    assert seen == ['high'] and panel._effort_actions['high'].isChecked()
    assert sum(action.isChecked() for action in panel._effort_actions.values()) == 1
    panel._effort_actions[''].trigger()
    assert seen == ['high', '']
    panel.set_effort_options((), 'high')
    assert not panel.effort_button.isVisibleTo(panel) and panel._effort == ''


def test_effort_cannot_change_during_a_running_request():
    panel = _ready_panel()
    panel.set_effort_options(('low', 'medium', 'high'), 'low')
    seen = []
    panel.effort_changed.connect(seen.append)
    panel.set_working(True)
    assert not panel.effort_button.isEnabled()
    panel._effort_actions['high'].trigger()
    assert seen == [] and panel._effort == 'low'
    assert panel._effort_actions['low'].isChecked() and not panel._effort_actions['high'].isChecked()
    panel.set_working(False)
    assert panel.effort_button.isEnabled()


def test_push_mode_sends_to_the_active_request_without_touching_the_queue():
    panel = _ready_panel()
    panel.set_followup_mode("queue")
    pushed = []
    panel.push_requested.connect(pushed.append)
    panel.set_working(True)
    panel.input.setText("waiting")
    panel._on_send()
    panel.set_followup_mode("push")
    panel.input.setText("correction")
    panel.send_button.click()
    assert pushed == ["correction"] and panel.queued == "waiting"
    assert panel.input.text() == "correction"  # a rejected send must leave the draft intact
    panel.set_working(False)


def test_push_is_the_default_and_the_setting_keeps_queue_as_the_default(isolated_settings):
    panel = _ready_panel()
    assert panel.followup_mode == "push" and not hasattr(panel, "followup_button")
    panel.set_followup_mode("queue", persist=True)  # what the Model tab of the settings does on Save
    assert panel.followup_mode == "queue"
    restored = _ready_panel()
    assert restored.followup_mode == "queue"
    restored.set_followup_mode("nonsense")
    assert restored.followup_mode == "push"


def test_ctrl_shift_enter_inverts_the_followup_mode():
    panel = _ready_panel()
    pushed = []
    panel.push_requested.connect(pushed.append)
    qt_test = importlib.import_module(QtWidgets.__package__ + ".QtTest")
    qt = QtCore.Qt
    modifiers = qt.KeyboardModifier.ControlModifier | qt.KeyboardModifier.ShiftModifier
    panel.set_followup_mode("push")
    panel.set_working(True)
    panel.input.setText("wait until later")
    qt_test.QTest.keyClick(panel.input, qt.Key.Key_Return, modifiers)
    assert not pushed and panel.queued == "wait until later" and panel.input.text() == ""
    panel.set_followup_mode("queue")
    panel.input.setText("correct the active request")
    qt_test.QTest.keyClick(panel.input, qt.Key.Key_Return, modifiers)
    assert pushed == ["correct the active request"] and panel.queued == "wait until later"


def test_enter_and_send_button_push_with_a_draft_and_stop_without_one():
    panel = _ready_panel()
    pushed, stopped = [], []
    panel.push_requested.connect(pushed.append)
    panel.stop_requested.connect(lambda: stopped.append(True))
    qt_test = importlib.import_module(QtWidgets.__package__ + ".QtTest")
    panel.set_followup_mode("push")
    panel.set_working(True)
    assert panel._send_stops
    panel.input.setText("correction")
    assert not panel._send_stops and panel.send_button.toolTip() == "Send to the running agent (Enter)"
    qt_test.QTest.keyClick(panel.input, QtCore.Qt.Key.Key_Return)
    panel.send_button.click()
    assert pushed == ["correction", "correction"] and not stopped and not panel.queued
    panel.input.clear()
    panel.send_button.click()
    assert stopped == [True] and panel._send_stops


def test_send_now_promotes_a_queued_message_without_changing_the_draft():
    panel = _ready_panel()
    promoted = []
    panel.queued_push_requested.connect(lambda text, posture: promoted.append((text, posture)))
    panel.set_followup_mode("queue")
    panel.set_working(True)
    panel.input.setText("first")
    panel._on_send()
    panel.input.setText("second")
    panel._on_send()
    panel.input.setText("unfinished draft")
    panel.queue_push.click()
    assert promoted == [("first", "act")] and panel.queued == "second"
    assert panel.input.text() == "unfinished draft"


def test_ctrl_enter_pushes_while_enter_queues_and_shift_enter_adds_a_line():
    panel = _ready_panel()
    panel.set_followup_mode("queue")
    pushed, sent = [], []
    panel.push_requested.connect(pushed.append)
    panel.send_requested.connect(sent.append)
    qt_test = importlib.import_module(QtWidgets.__package__ + ".QtTest")
    qt = QtCore.Qt
    panel.set_working(True)
    panel.input.setText("correction")
    qt_test.QTest.keyClick(panel.input, qt.Key.Key_Return, qt.KeyboardModifier.ControlModifier)
    assert pushed == ["correction"] and not panel.queued and not sent
    qt_test.QTest.keyClick(panel.input, qt.Key.Key_Return)
    assert panel.queued == "correction" and panel.input.text() == ""
    qt_test.QTest.keyClick(panel.input, qt.Key.Key_Return, qt.KeyboardModifier.ShiftModifier)
    assert panel.input.text() == "\n" and pushed == ["correction"]
    panel.pause_queued()
    panel.set_working(False)
    panel.input.setText("new request")
    qt_test.QTest.keyClick(panel.input, qt.Key.Key_Return, qt.KeyboardModifier.ControlModifier)
    assert sent == ["new request"]


def test_push_respects_dictation_review():
    panel = _ready_panel()
    pushed = []
    panel.push_requested.connect(pushed.append)
    panel.set_working(True)
    panel.set_speech_state("transcribing")
    panel.input.setText("unreviewed")
    panel.send_button.click()
    assert not pushed and panel.input.text() == "unreviewed"
    panel.set_speech_state("idle")
    panel._on_push()
    assert pushed == ["unreviewed"]


def test_push_fits_a_narrow_panel_while_working():
    panel = _ready_panel()
    panel.set_working(True)
    panel.resize(280, 480)
    panel.show()
    _APP.processEvents()
    assert panel.width() == 280
    for widget in (panel.input, panel.mode_button, panel.send_button, panel.activity_icon, panel.more_button):
        assert panel.rect().contains(widget.geometry())
    panel.close()


def test_effort_control_keeps_a_narrow_panel_usable():
    panel = _ready_panel()
    panel.set_effort_options(('low', 'medium', 'high'), 'high')
    panel.resize(280, 480)
    panel.show()
    _APP.processEvents()
    assert panel.width() == 280
    assert panel.effort_button.text() == '' and panel.effort_button.accessibleName()
    for button in (panel.mode_button, panel.effort_button, panel.history_button,
                   panel.new_button, panel.more_button):
        assert panel.rect().contains(button.geometry())
    panel.close()


@pytest.mark.parametrize("offer, opened", [(True, ["first tab"]), ("cloud", ["cloud"]), ("provider", ["provider"])])
def test_open_the_settings_leads_to_the_tab_the_error_names(offer, opened):
    panel = _ready_panel()
    seen = []
    panel.settings_requested.connect(lambda: seen.append("first tab"))
    panel.settings_tab_requested.connect(seen.append)
    panel.set_status("Your Cloud session expired. Sign in again.", True, offer)
    assert panel.fix_button.isVisibleTo(panel)
    panel.fix_button.click()
    assert seen == opened
    panel.set_status("")
    assert not panel.fix_button.isVisibleTo(panel)
    panel.show_error("Your Cloud session expired. Sign in again.", "", offer)
    button = panel.thread.findChild(QtWidgets.QPushButton, "pushButton_agent_error_action")
    assert button.text() == "Open the settings"
    button.click()
    assert seen == opened * 2
    panel.close()


def test_the_menu_has_three_groups_settings_in_the_middle():
    panel = _ready_panel()
    menu = panel.more_button.menu()
    groups, current = [], []
    for action in menu.actions():
        if action.isSeparator():
            groups.append(current)
            current = []
        elif action.isVisible():
            current.append(action.text())
    groups.append(current)
    assert groups == [["Sources", "Model", "Area: …"], ["Save project and layers…", "Settings…", "Cloud account…"],
                      ["Help"]]


@pytest.mark.parametrize('keyboard', [False, True])
def test_the_menu_button_opens_the_actions_menu_with_mouse_or_keyboard_and_the_mark_has_none(keyboard):
    panel = _ready_panel()
    panel.show()
    _APP.processEvents()
    button = panel.more_button
    menu = button.menu()
    opened = []
    panel.options_requested.connect(lambda: opened.append(True))
    assert panel.activity_icon.menu() is None and panel.activity_menu is not menu  # opened by hand; the agent's is ⋯
    assert panel.activity_icon.focusPolicy() == QtCore.Qt.FocusPolicy.TabFocus
    assert panel.activity_icon.cursor().shape() == QtCore.Qt.CursorShape.PointingHandCursor
    assert panel.activity_icon.accessibleName() == 'Agent activity: suggested actions'
    button.setFocus()
    QtCore.QTimer.singleShot(50, menu.close)
    if keyboard:
        QtTest.QTest.keyClick(button, QtCore.Qt.Key.Key_Space)
    else:
        QtTest.QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton, pos=button.rect().center())
    assert opened == [True]
    panel.set_working(True)
    assert button.isEnabled() and panel.activity_icon.animated  # the menu stays usable during a turn
    panel.close()


def test_dictation_offers_an_explicit_stop_then_a_cancellable_transcription_without_sending():
    panel = _ready_panel()
    panel.resize(280, 560)
    panel.show()
    panel.input.setText('Keep this draft')
    stopped, cancelled, sent = [], [], []
    panel.microphone_requested.connect(lambda: stopped.append(True))
    panel.microphone_cancel_requested.connect(lambda: cancelled.append(True))
    panel.send_requested.connect(sent.append)
    panel.set_speech_state('recording', 'Requesting microphone access…', can_transcribe=False)
    assert not panel.speech_finish.isEnabled() and not panel.microphone_button.isEnabled()
    panel.speech_finish.click()
    assert not stopped
    panel.set_speech_state('recording', 'Recording… 0:02 / 5:00 · Local service')
    _APP.processEvents()
    assert panel.speech_finish.isVisible() and panel.speech_finish.isEnabled()
    assert panel.speech_finish.accessibleName() == 'Stop recording and transcribe'
    assert not panel.speech_progress.isVisible() and not panel.send_button.isEnabled()
    assert panel.width() == 280 and panel.rect().contains(panel.speech_row.geometry())
    panel.speech_finish.click()
    assert stopped == [True]
    panel.set_speech_state('transcribing', 'Transcribing…')
    _APP.processEvents()
    assert not panel.speech_finish.isVisible() and panel.speech_progress.isVisible()
    assert panel.speech_label.text().startswith('Transcribing')
    assert panel.speech_cancel.text() == 'Cancel' and panel.speech_cancel.toolTip() == 'Cancel transcription'
    panel._on_send()
    assert not sent and panel.input.text() == 'Keep this draft'
    panel.speech_cancel.click()
    assert cancelled == [True]
    panel.set_speech_state('idle')
    assert not panel.speech_row.isVisible() and panel.send_button.isEnabled()
    assert panel.input.text() == 'Keep this draft'
    panel.close()


def test_undo_moves_to_the_bottom_when_the_cards_of_the_last_turn_are_undone_and_comes_back_on_redo():
    """The cards of a turn undone keep neither Undo nor Compare; an earlier turn is still undoable, from the bar below,
    and the cards applied again get their Undo back."""
    panel = _ready_panel()
    card = panel.add_action("Filter", True, "x = 1", "3 / 9", ())
    panel.set_can_undo(True)
    assert panel.undo_button.isHidden() and not card.undo_button.isHidden()  # on the card
    card.set_undone(True)
    assert card.undone and card._mark.text() == "↶"
    panel.set_can_undo(True)  # an earlier turn waits to be undone
    assert not panel.undo_button.isHidden() and card.undo_button.isHidden()
    card.set_undone(False)
    panel.set_can_undo(True)
    assert panel.undo_button.isHidden() and not card.undo_button.isHidden() and card._mark.text() == "✓"
    panel.close()


def test_a_card_restored_as_undone_says_so_and_offers_nothing():
    panel = _ready_panel()
    card = panel.add_action("Filter", True, "", "", (), True)
    panel.set_can_undo(True)
    assert card.undone and card.undo_button.isHidden() and not panel.undo_button.isHidden()
    assert "Undone" in card.accessibleName()
    failed = panel.add_action("Filter", False, "", "", (), True)  # a step that failed is no undone change
    assert not failed.undone and failed._mark.text() == "✗"
    panel.close()


def test_a_name_with_an_ampersand_is_no_mnemonic_in_a_link_or_a_tab():
    panel = _ready_panel()
    panel.thread.add_link("Open the settings: Memory & history", lambda: None)
    button = panel.thread.findChild(QtWidgets.QPushButton, "pushButton_agent_link")
    assert button.text() == "Open the settings: Memory && history"  # shown as one "&"
    panel.close()


LADDER = ("low", "medium", "high", "xhigh", "max")


def _alpha(icon):
    image = icon.pixmap(24, 24).toImage()
    return tuple(image.pixelColor(x, y).alpha() for x in range(image.width()) for y in range(image.height()))


@pytest.mark.parametrize("dark", [False, True])
def test_the_effort_icon_shows_the_level_chosen_in_both_themes(dark):
    """The gauge fills up to the level; the default of the model has its own dashed drawing; the menu shows the same."""
    panel = _ready_panel()
    panel._dark = lambda: dark
    panel.set_effort_options(LADDER, "")
    panel._refresh_look()
    drawn = {}
    for level in ("",) + LADDER:
        panel._effort_actions[level].trigger()
        drawn[level] = _alpha(panel.effort_button.icon())
        assert any(drawn[level]), level
        assert _alpha(panel._effort_actions[level].icon()) == drawn[level]  # the menu of the chip draws the same
        label = panel._effort_label(level)
        assert panel.effort_button.accessibleName() == f"Reasoning effort: {label}"
        assert panel.effort_button.toolTip().startswith(f"Reasoning effort: {label}")
    assert len(set(drawn.values())) == len(drawn)  # six levels, six drawings, "Automatic" included
    panel.close()


def test_the_menu_reasoning_effort_under_model_has_the_same_icons():
    panel = _ready_panel()
    panel.set_effort_options(LADDER, "high")
    panel.fill_options([], [])
    effort = next(action.menu() for action in panel.models_menu.actions() if action.text() == "Reasoning effort")
    for level, action in zip(("",) + LADDER, effort.actions()):
        assert _alpha(action.icon()) == _alpha(panel._effort_actions[level].icon()), level
    panel.close()


def test_a_theme_change_redraws_the_effort_icon():
    panel = _ready_panel()
    panel.set_effort_options(LADDER, "medium")
    panel._dark = lambda: False
    panel._refresh_look()
    light = panel.effort_button.icon().cacheKey()
    panel._dark = lambda: True
    panel._refresh_look()
    assert panel.effort_button.icon().cacheKey() != light
    panel.close()


def test_the_activity_mark_turns_faster_the_higher_the_effort():
    """0.6 at the lowest level of the model, 1.8 at the highest, the default of the model and a model without an effort
    as ever."""
    panel = _ready_panel()
    assert panel.activity_icon.speed == 1.0  # no effort to choose: as ever
    panel.set_effort_options(LADDER, "")
    assert panel.activity_icon.speed == 1.0  # Automatic
    speeds = []
    for level in LADDER:
        panel._effort_actions[level].trigger()
        speeds.append(panel.activity_icon.speed)
    assert speeds[0] == 0.6 and speeds[-1] == 1.8 and speeds == sorted(speeds) and len(set(speeds)) == 5
    assert 0.9 < speeds[2] < 1.15  # the middle of the ladder is about today's pace
    panel._effort_actions[""].trigger()
    assert panel.activity_icon.speed == 1.0
    panel.set_effort_options(("low", "high"), "low")
    assert panel.activity_icon.speed == 0.6
    panel.set_effort_options((), "")
    assert panel.activity_icon.speed == 1.0  # the model has no effort any more
    panel.close()


def test_the_pace_of_a_request_is_the_effort_in_force_as_it_begins():
    panel = _ready_panel()
    panel.set_effort_options(LADDER, "max")
    assert panel.activity_icon.speed == 1.8
    panel.set_working(True)
    panel._effort_actions["low"].trigger()  # refused while a request runs (the button is off too)
    assert panel._effort == "max" and panel.activity_icon.speed == 1.8
    panel._effort = "low"  # whatever changed it, the request under way keeps its pace
    panel._refresh_effort_button()
    assert panel.activity_icon.speed == 1.8
    panel.set_working(False)
    panel._refresh_effort_button()
    assert panel.activity_icon.speed == 0.6
    panel.close()


def _entries(panel):
    return [text for text, _tip, _run in panel.activity_entries()]


ALWAYS = ["Processing catalogue", "Agent library"]  # at rest, after what the mark proposes of the project


def test_the_mark_proposes_the_requests_of_the_welcome_at_rest_and_writes_one_in_the_line():
    panel = _ready_panel()
    panel.facts_provider = lambda: panel_module.Facts(known=True, layers=2, vectors=2, active="vector",
                                                      active_name="communes", vector_names=("communes", "routes"))
    panel.refresh_examples()
    entries = panel.activity_entries()
    texts = [text for text, _tip, _run in entries]
    assert 3 <= len(texts) <= 4 and texts[-2:] == ALWAYS
    drawn = [button.request() for button in panel.example_buttons if button.property("fm_example_drawn")]
    assert texts[:-2] == drawn[:len(texts) - 2]  # the very requests of the welcome, the first ones
    text, _tip, run = entries[0]
    sent = []
    panel.send_requested.connect(sent.append)
    run()
    assert panel.input.text() == text and not sent  # written in the line, as a click on the welcome does
    panel.close()


def test_the_proposals_of_the_map_come_first_and_are_at_most_two():
    panel = _ready_panel()
    done = []
    panel.activity_proposals = lambda: [("Use RGF93 for the map", lambda: done.append(1)),
                                        ("Put the layers in order", lambda: done.append(2)),
                                        ("Label communes", lambda: done.append(3))]
    entries = panel.activity_entries()
    assert [text for text, _tip, _run in entries[:2]] == ["Use RGF93 for the map", "Put the layers in order"]
    assert len(entries) <= 4 and "Label communes" not in [text for text, _tip, _run in entries]
    entries[0][2]()
    assert done == [1]
    panel.activity_proposals = lambda: (_ for _ in ()).throw(RuntimeError("a layer went"))
    assert panel.activity_entries()  # a failing proposal never empties the menu
    panel.close()


def test_without_a_layer_the_mark_proposes_to_add_a_basemap_and_to_choose_sources():
    panel = _ready_panel()
    panel.facts_provider = lambda: panel_module.Facts(known=True)
    panel.refresh_examples()
    texts = _entries(panel)
    assert texts[-3:] == ALWAYS + ["Choose sources…"] and len(texts) == 4
    tabs = []
    panel.settings_tab_requested.connect(tabs.append)
    panel.activity_entries()[-1][2]()
    assert tabs == ["sources"]
    drawn = [button.request() for button in panel.example_buttons if button.property("fm_example_drawn")]
    assert texts[:-3] == drawn[:1]  # the first request of the welcome of an empty project
    panel.close()


def test_without_an_account_the_mark_proposes_to_connect_set_up_or_learn():
    panel = panel_module.AgentPanel()
    seen = []
    panel.settings_tab_requested.connect(seen.append)  # the controller opens the account, then the consent
    panel.setup_requested.connect(lambda: seen.append("setup"))
    panel.tour_requested.connect(lambda: seen.append("tour"))
    panel.processing_catalogue_requested.connect(lambda: seen.append("processing"))
    panel.library_requested.connect(lambda: seen.append("library"))
    entries = panel.activity_entries()
    assert [text for text, _tip, _run in entries] == [
        "Connect to FilterMate Cloud", "Set up FilterMate, no account needed", "How FilterMate works"] + ALWAYS
    for _text, _tip, run in entries:
        run()
    assert seen == ["connect", "setup", "tour", "processing", "library"]
    panel.close()


def test_during_a_request_the_mark_proposes_to_stop_and_never_a_second_request():
    panel = _ready_panel()
    stopped = []
    panel.stop_requested.connect(lambda: stopped.append(True))
    panel.set_working(True)
    assert _entries(panel) == ["Stop the agent"]
    panel.queue_message("then export them", "act")
    assert _entries(panel) == ["Stop the agent", "Send now", "Take the waiting requests back to the line"]
    pushed = []
    panel.queued_push_requested.connect(lambda text, posture: pushed.append((text, posture)))
    panel.activity_entries()[1][2]()
    assert pushed == [("then export them", "act")] and not panel.queued
    panel.queue_message("another", "act")
    panel.activity_entries()[2][2]()
    assert "another" in panel.input.text() and not panel.queued
    panel.activity_entries()[0][2]()
    assert stopped == [True]
    panel.close()


def test_the_menu_of_the_mark_is_filled_when_it_opens_and_cuts_a_long_request():
    panel = _ready_panel()
    long_request = "Describe the fields of the layer " + "and then some more " * 12
    panel.activity_proposals = lambda: [(long_request, lambda: None)]
    panel.activity_menu.aboutToShow.emit()
    actions = panel.activity_menu.actions()
    assert actions and actions[0].text().endswith("…") and long_request in actions[0].toolTip()
    panel.set_working(True)
    panel.activity_menu.aboutToShow.emit()
    assert [action.text() for action in panel.activity_menu.actions()] == ["Stop the agent"]  # rebuilt, not piled up
    panel.close()


def test_the_speed_ladder_is_geometric_between_a_slow_and_a_fast_end():
    speed = panel_module.effort_speed
    assert speed(LADDER, "low") == 0.6 and speed(LADDER, "max") == 1.8
    assert speed(("low", "high"), "low") == 0.6 and speed(("low", "high"), "high") == 1.8
    assert speed(("low", "medium", "high"), "medium") == round((0.6 * 1.8) ** 0.5, 3)
    assert speed(LADDER, "") == 1.0 and speed((), "") == 1.0 and speed(("low",), "low") == 1.0
    assert speed(LADDER, "none") == 1.0  # a level the model does not have: as ever


def test_a_request_of_the_mark_keeps_the_draft_already_in_the_line():
    panel = _ready_panel()
    panel.input.setText("my draft")
    panel._write_proposal("Describe the fields of the active layer")
    assert panel.input.text() == "my draft\nDescribe the fields of the active layer"
    panel.input.clear()
    panel._write_proposal("Describe the fields of the active layer")
    assert panel.input.text() == "Describe the fields of the active layer"
    panel.close()


def test_the_menu_of_the_mark_is_never_empty():
    panel = _ready_panel()
    for button in panel.example_buttons:
        button.setProperty("fm_example_drawn", False)
    panel.activity_proposals = lambda: []
    assert [text for text, _tip, _run in panel.activity_entries()] == ALWAYS  # with nothing to propose of the project
    panel.close()


def test_the_pace_after_a_request_is_the_effort_then_and_a_static_mark_is_not_reloaded_for_it():
    panel = _ready_panel()
    panel.set_effort_options(LADDER, "max")
    panel.set_working(True)
    panel.set_effort_options(LADDER, "low")  # the settings changed under a request
    assert panel.activity_icon.speed == 1.8
    panel.set_working(False)
    assert panel.activity_icon.speed == 0.6
    loads = []
    real = panel.activity_icon._renderer.load
    panel.activity_icon._renderer.load = lambda data: loads.append(1) or real(data)
    panel.set_effort_options(LADDER, "high")  # idle: the mark is static, its drawing does not depend on the pace
    assert not loads
    panel.close()


def test_the_followed_accent_colors_the_thread_at_once_and_the_plugin_color_comes_back(monkeypatch):
    accent = panel_module.accent_color
    monkeypatch.setattr(accent, "mode", lambda: accent.PLUGIN)  # not the settings of this computer
    monkeypatch.setattr(accent, "refresh", lambda: None)
    monkeypatch.setattr(accent, "current_color", lambda: None)
    panel = _ready_panel()
    panel.add_user("une demande")
    panel.refresh_accent()
    bubble = panel.thread.findChild(QtWidgets.QLabel, "label_agent_request")
    plugin_sheet = bubble.styleSheet()
    monkeypatch.setattr(accent, "mode", lambda: accent.AUTO)
    monkeypatch.setattr(accent, "current_color", lambda: "#e3008c")  # what the system gives now
    panel.refresh_accent()
    derived = accent.derive("#e3008c", panel._tokens(), panel._dark())["fm_active"]
    assert bubble.styleSheet() != plugin_sheet and derived in bubble.styleSheet()
    assert panel._tokens()["fm_accent"] != panel_module.tokens(panel._dark())["fm_accent"]
    monkeypatch.setattr(accent, "current_color", lambda: None)  # a color that cannot be read: FilterMate's, no error
    panel.refresh_accent()
    assert bubble.styleSheet() == plugin_sheet
    panel.close()


def _with_layers(panel, layers=2):
    panel.facts_provider = lambda: panel_module.Facts(known=True, layers=layers, vectors=layers, active="vector",
                                                      active_name="communes", vector_names=("communes",))
    panel.refresh_examples()


@pytest.mark.parametrize("keyboard", [False, True])
def test_a_click_on_the_mark_at_rest_with_a_map_starts_the_look_and_opens_no_menu(keyboard):
    panel = _ready_panel()
    panel.show()
    _with_layers(panel)
    started = []
    panel.look_starter = lambda: started.append(True) or True
    icon = panel.activity_icon
    icon.setFocus()
    if keyboard:
        QtTest.QTest.keyClick(icon, QtCore.Qt.Key.Key_Space)
    else:
        QtTest.QTest.mouseClick(icon, QtCore.Qt.MouseButton.LeftButton, pos=icon.rect().center())
    assert started == [True] and not panel.activity_menu.isVisible()
    panel.close()


def test_the_menu_opens_when_the_look_cannot_start_or_there_is_nothing_to_look_at():
    panel = _ready_panel()
    panel.show()
    _with_layers(panel)
    asked = []
    panel.look_starter = lambda: asked.append(True) or False  # the controller says no (a request runs...)
    panel._on_activity_clicked()
    assert asked == [True] and panel.activity_menu.isVisible()
    panel.activity_menu.hide()
    panel.facts_provider = lambda: panel_module.Facts(known=True)  # no layer: nothing to look at
    asked.clear()
    panel._on_activity_clicked()
    assert not asked and panel.activity_menu.isVisible()
    panel.activity_menu.hide()
    panel.close()


def test_during_a_request_and_without_an_account_a_click_opens_the_menu_not_the_look():
    panel = _ready_panel()
    panel.show()
    _with_layers(panel)
    panel.look_starter = lambda: pytest.fail("no look while a request runs")
    panel.set_working(True)
    panel._on_activity_clicked()
    assert panel.activity_menu.isVisible() and [a.text() for a in panel.activity_menu.actions()] == ["Stop the agent"]
    panel.activity_menu.hide()
    panel.set_working(False)
    panel.set_ready(False)
    panel._on_activity_clicked()
    assert panel.activity_menu.isVisible()
    panel.activity_menu.hide()
    panel.close()


def test_the_tooltip_and_the_description_say_what_the_click_costs_only_when_it_looks():
    panel = _ready_panel()
    _with_layers(panel)
    assert "a few requests go to the model" in panel.activity_icon.hint_provider()
    assert "an image of the map when attribute values may be sent" in panel.activity_icon.hint_provider()
    panel.set_working(True)
    assert panel.activity_icon.hint_provider() == ""  # a click then opens the menu (Stop): no cost to announce
    panel.set_working(False)
    panel.facts_provider = lambda: panel_module.Facts(known=True)
    assert panel.activity_icon.hint_provider() == ""
    panel.close()


def test_a_proposal_button_shows_the_request_it_will_send():
    panel = _ready_panel()
    sent = []
    panel.add_link("Use RGF93", lambda: sent.append(1), "Set the project CRS to RGF93, the best fit for the area in view.")
    button = panel.thread.findChild(QtWidgets.QPushButton, "pushButton_agent_link")
    assert "Set the project CRS to RGF93" in button.toolTip() and button.text() == "Use RGF93"
    button.click()
    assert sent == [1]
    panel.close()


def test_the_proposals_of_the_look_go_in_the_strip_and_each_button_shows_the_request_it_sends():
    panel = _ready_panel()
    clicked = []
    panel.add_proposals({"heading": "Suggestions", "note": "Nothing changes until you click one.",
                         "dismiss": "Hide the suggestions"},
                        [("Label the communes", lambda: clicked.append(1), "Label the layer communes with its field nom."),
                         ("Zoom", lambda: clicked.append(2))])
    buttons = panel.thread.findChildren(QtWidgets.QPushButton, "pushButton_agent_proposal")
    assert [button.text() for button in buttons] == ["Label the communes", "Zoom"]
    assert "Label the layer communes with its field nom." in buttons[0].toolTip()
    buttons[0].click()
    buttons[1].click()
    assert clicked == [1, 2]
    assert "Suggestions" in panel.thread.toPlainText() and "→ Zoom" in panel.thread.toPlainText()
    panel.close()


def test_suggestion_guidance_is_opt_in_and_remembered_for_the_next_batch():
    panel = _ready_panel()
    assert panel.suggestion_guidance is False
    panel.add_proposals({"heading": "Suggestions", "note": "Choose an idea.", "dismiss": "Hide"},
                        [("Explore roads", lambda: None)],
                        guidance=("Guide me step by step", "Explain each change.", panel.suggestion_guidance,
                                  panel.set_suggestion_guidance))
    option = panel.thread.findChild(QtWidgets.QCheckBox, "checkBox_agent_suggestion_guidance")
    assert not option.isChecked() and "Explain" in option.toolTip()
    option.click()
    assert panel.suggestion_guidance is True
    other = _ready_panel()
    assert other.suggestion_guidance is True
    option.click()
    assert other.suggestion_guidance is False
    panel.close()
    other.close()


def test_other_ideas_can_be_retried_if_busy_and_fold_the_previous_batch_when_started():
    panel = _ready_panel()
    started, available = [], [False]

    def refresh():
        started.append(True)
        return available[0]

    panel.add_proposals({"heading": "Suggestions", "note": "Choose an idea.", "dismiss": "Hide"},
                        [("Explore roads", lambda: None)], refresh=("Other ideas", "Ask the model again.", refresh))
    button = panel.thread.findChild(QtWidgets.QPushButton, "pushButton_agent_suggestions_refresh")
    button.click()
    assert button.isEnabled() and started == [True]
    available[0] = True
    button.click()
    assert not button.isEnabled() and started == [True, True]
    assert button.parentWidget().parentWidget().folded
    panel.close()


def test_the_state_of_send_and_of_the_microphone_restyles_those_buttons_only():
    """The colour of Send (Stop while the agent works and the line is empty) and of the microphone were written in
    the sheet of the whole panel: a first letter typed while the agent works, the start and the end of every request
    and of a dictation restyled every answer of the thread (5 s of freeze with 20 answers, audit of 2026-11-30)."""
    panel = _ready_panel()
    panel._refresh_look()
    sheet = panel.styleSheet()
    idle = panel.send_button.styleSheet()
    panel.set_working(True)
    stopping = panel.send_button.styleSheet()
    assert stopping != idle  # Stop is not Send
    panel.input.setPlainText("a")  # a request being typed: the button sends again
    assert panel.send_button.styleSheet() == idle
    panel.input.setPlainText("")
    assert panel.send_button.styleSheet() == stopping
    panel.set_working(False)
    assert panel.send_button.styleSheet() == idle
    quiet = panel.microphone_button.styleSheet()
    panel.set_speech_state("recording", "Recording…")
    recording = panel.microphone_button.styleSheet()
    assert recording != quiet and ":focus" in recording  # its own sheet wins over the panel's: the focus ring is in it
    assert panel.speech_label.styleSheet() != ""
    panel.set_speech_state("idle")
    assert panel.microphone_button.styleSheet() == quiet
    assert panel.styleSheet() == sheet  # never the panel itself
    panel.close()
