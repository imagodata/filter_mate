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


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    """The settings the panel keeps (Auto agreed, what Enter does) never touch those of the machine."""
    store = {}
    monkeypatch.setattr(panel_module, "QSettings", lambda: types.SimpleNamespace(
        value=lambda key, default="", **_kw: store.get(key, default), setValue=store.__setitem__))
    return store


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
    assert icon.isVisible() and icon.display_phase == 'idle' and not icon._renderer.animated()
    panel.input.setText('my request')
    assert icon.display_phase == 'drafting' and not icon._renderer.animated()
    panel.set_working(True)
    panel.set_activity_phase('exporting')
    panel.input.setText('a correction while exporting')
    assert icon.display_phase == 'exporting'
    panel.queue_message('next request', 'respond')
    panel.pause_queued()
    panel.input.clear()
    panel.set_working(False)
    assert icon.display_phase == 'queued' and icon.isVisible() and not icon._renderer.animated()
    panel.cancel_queued()
    assert icon.display_phase == 'drafting'
    panel.input.clear()
    panel.set_speech_state('recording')
    assert icon.display_phase == 'listening' and icon._renderer.animated()
    panel.set_speech_state('transcribing')
    assert icon.display_phase == 'transcribing' and icon._renderer.animated()
    panel.set_speech_state('idle')
    assert icon.display_phase == 'complete' and not icon._renderer.animated()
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
    assert panel.input.placeholderText() == "Connect a provider to start"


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
    assert "asks only before code, settings and connectors" in entries[3]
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
    for words in ("any address", "exports", "removes layers", "deletes features", "code", "settings of FilterMate",
                  "connectors"):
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
    panel.set_followup_mode("queue", persist=True)  # what the Provider tab of the settings does on Save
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


def test_the_menu_has_three_groups_settings_in_the_middle():
    panel = _ready_panel()
    menu = panel.more_button.menu()
    groups, current = [], []
    for action in menu.actions():
        if action.isSeparator():
            groups.append(current)
            current = []
        else:
            current.append(action.text())
    groups.append(current)
    assert groups == [["Sources", "Model"], ["Save project and layers…", "Settings…"], ["Help"]]


@pytest.mark.parametrize('keyboard', [False, True])
def test_the_menu_button_opens_the_actions_menu_with_mouse_or_keyboard_and_the_mark_has_none(keyboard):
    panel = _ready_panel()
    panel.show()
    _APP.processEvents()
    button = panel.more_button
    menu = button.menu()
    opened = []
    panel.options_requested.connect(lambda: opened.append(True))
    assert panel.activity_icon.menu() is None and panel.activity_icon.focusPolicy() == QtCore.Qt.FocusPolicy.NoFocus
    assert panel.activity_icon.accessibleName() == 'Agent activity'
    button.setFocus()
    QtCore.QTimer.singleShot(50, menu.close)
    if keyboard:
        QtTest.QTest.keyClick(button, QtCore.Qt.Key.Key_Space)
    else:
        QtTest.QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton, pos=button.rect().center())
    assert opened == [True]
    panel.set_working(True)
    assert button.isEnabled() and panel.activity_icon._renderer.animated()  # the menu stays usable during a turn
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


def test_a_local_model_is_said_on_the_welcome():
    panel = panel_module.AgentPanel()
    panel.set_ready(True, "Ollama (local) · qwen3:8b", local=True)
    assert panel.welcome_local.isVisibleTo(panel) and "this computer" in panel.welcome_local.text()
    panel.set_ready(True, "Claude · haiku-5-5")
    assert not panel.welcome_local.isVisibleTo(panel)
    panel.set_ready(False, "", local=True)  # no provider set up: nothing to say yet
    assert not panel.welcome_local.isVisibleTo(panel)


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
