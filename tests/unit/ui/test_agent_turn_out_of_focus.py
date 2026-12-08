# -*- coding: utf-8 -*-
"""Undo and Redo of the action bar take the last turn of the agent out of its focus, while it is the newest change.

2026-11-29, QGIS 4.2.3: a filter of the agent (one turn, two cross filters, 198 then 110 then 60 buildings), then
EXPLORING opened by hand to look at it (AGENT folds): Undo was off, "Nothing to undo.", the history of the filters of
the dock being empty; the same with FILTERING open below. Only reopening AGENT gave the turn back to Undo.

One rule for what the buttons show, what their tooltip names and what a click does
(``FilterMateDockWidget.undo_walks_agent``, ``HistoryController.focus``): the history of the dock keeps the hand while
it has something to take; else the last turn of the agent, when nothing applied elsewhere is newer.
"""
import ast
import pathlib
import sys
import types
from datetime import datetime
from typing import Optional
from unittest.mock import MagicMock

import pytest

from core.domain.history_timeline import (KIND_AGENT, KIND_VECTOR, UndoFocus, agent_turns_next, cross_items, timeline,
                                          vector_items)

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_agent_turn_out_of_focus_test"
KEY = "agent-key"
_DOCK = ("agent_has_focus", "agent_turn_may_follow", "undo_walks_agent", "_agent_turn_walk", "show_agent_turn_state",
         "launchTaskEvent", "_step_agent_from_dock")
_HISTORY = ("focus", "agent_walk", "_with_agent_turns", "_agent_focus", "agent_turns_left")


def _functions(file_name, class_name, names, extra=(), **globals_):
    tree = ast.parse((_ROOT / file_name).read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    wanted = [node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert {node.name for node in wanted} == set(names)
    module_level = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in extra]
    namespace = {"logger": MagicMock(), **globals_}
    exec(compile(ast.fix_missing_locations(ast.Module(body=module_level + wanted, type_ignores=[])), file_name,
                 "exec"), namespace)
    return namespace


same_revision = _functions("ui/controllers/history_controller.py", "HistoryController", ("focus",),
                           extra=("same_revision",), Optional=Optional, UndoFocus=UndoFocus)["same_revision"]


@pytest.fixture
def api(monkeypatch):
    """The history of the agent (``_api_service().history``), under ``KEY``: the modules the controller imports."""
    holder = types.SimpleNamespace(undo=[], redo=[])
    history = types.SimpleNamespace(undo_stack=lambda key: list(holder.undo) if key == KEY else [],
                                    redo_stack=lambda key: list(holder.redo) if key == KEY else [])
    modules = {"": None, ".adapters": None, ".adapters.agent": None, ".adapters.public_api": None,
               ".adapters.agent.turn_checkpoint": {"HISTORY_KEY": KEY},
               ".adapters.public_api.operations": {"_api_service": lambda: types.SimpleNamespace(history=history)}}
    for suffix, names in modules.items():
        module = types.ModuleType(_PKG + suffix)
        module.__path__ = []
        module.__dict__.update(names or {})
        monkeypatch.setitem(sys.modules, _PKG + suffix, module)
    return holder


def turn(seconds, label):
    return types.SimpleNamespace(timestamp=seconds, changes=(), description=label, steps=(), effects=())


def entry(seconds, label):
    return types.SimpleNamespace(timestamp=datetime.fromtimestamp(seconds), layer_ids=("roads",),
                                 previous_filters=(("roads", ""),), description=label, expression="",
                                 get_metadata_value=lambda key: None)


class World:
    """A dock, its history controller and the chat, compiled from the plugin: AGENT folded, EXPLORING open above."""

    def __init__(self, api, open_above="exploring", tab=-1, apart=(), own=None, vector=(), busy=False):
        self.api = api
        self.messages = []
        dock_ns = _functions("filter_mate_dockwidget.py", "FilterMateDockWidget", _DOCK, extra=("_apart",),
                             show_info=lambda text: self.messages.append(("info", text)),
                             show_warning=lambda text: self.messages.append(("warning", text)))
        history_ns = _functions("ui/controllers/history_controller.py", "HistoryController", _HISTORY,
                                UndoFocus=UndoFocus, KIND_AGENT=KIND_AGENT, agent_turns_next=agent_turns_next,
                                same_revision=same_revision, __package__=f"{_PKG}.ui.controllers")
        sections = types.SimpleNamespace(detached=set(apart), is_open=lambda key: key == open_above,
                                         bottom_key=lambda: {0: "filtering", 1: "exporting", 2: "configuration", 3: "module_m1"}.get(tab))
        self.chat = types.SimpleNamespace(_on_undo=MagicMock(), _on_redo=MagicMock(), undo_state=lambda: {
            "can_undo": bool(api.undo) and not busy, "can_redo": bool(api.redo) and not busy})
        self.dock = dock = types.SimpleNamespace(_fm_sections=sections, _agent_chat=self.chat,
                                                 tabTools_current_index=tab)
        self.vector = list(vector)
        self.history = history = types.SimpleNamespace(_dock=dock, _chat=lambda: self.chat)
        history._own_focus = lambda: own if own is not None else UndoFocus(KIND_VECTOR if tab == 0 else "")
        self.reads = 0

        def read():
            self.reads += 1
            return timeline(vector_items(self.vector, [], lambda layer_id: layer_id),
                            cross_items(KEY, api.undo, api.redo, lambda layer_id: layer_id, agent=True))
        history.read = read
        history.stacks_revision = lambda: (("vector", *self.vector), (KEY, *api.undo), (KEY, *api.redo))
        history._turns_cache = None
        for name in _HISTORY:
            setattr(history, name, types.MethodType(history_ns[name], history))
        for name in _DOCK:
            setattr(dock, name, types.MethodType(dock_ns[name], dock))
        dock._history_controller = lambda: history
        dock._controller_integration = MagicMock()  # the history of the dock: the first thing asked ends the call
        dock._controller_integration.delegate_point_cloud_task.return_value = True

    def buttons(self):
        """The state the app gives Undo and Redo (FilterMateApp.update_undo_redo_buttons)."""
        undo, redo = MagicMock(), MagicMock()
        if self.dock.agent_has_focus():
            state = self.chat.undo_state()
            return state["can_undo"], state["can_redo"]
        own = self.history._own_focus()
        undo.isEnabled.return_value, redo.isEnabled.return_value = bool(own.undo), bool(own.redo)
        shown = [bool(own.undo), bool(own.redo)]
        undo.setEnabled.side_effect = lambda on: shown.__setitem__(0, on)
        redo.setEnabled.side_effect = lambda on: shown.__setitem__(1, on)
        self.dock.show_agent_turn_state(undo, redo)
        return tuple(shown)

    def click(self, task):
        """What a click does: True for a step of the agent, False for the history of the dock."""
        for mock in (self.chat._on_undo, self.chat._on_redo, self.dock._controller_integration):
            mock.reset_mock()
        self.dock.launchTaskEvent(None, task)
        to_agent = (self.chat._on_undo if task == "undo" else self.chat._on_redo).called
        assert to_agent is not self.dock._controller_integration.delegate_point_cloud_task.called
        return to_agent


def test_exploring_opened_on_a_filter_of_the_agent_undo_takes_its_turn_and_redo_puts_it_back(api):
    """The case of the user, EXPLORING open with no section below, then with FILTERING below."""
    for tab in (-1, 0):
        api.undo, api.redo = [turn(100, "filtre en un tour")], []
        world = World(api, tab=tab)
        assert world.buttons() == (True, False)
        focus = world.history.focus()
        assert focus.history_of(True) == KIND_AGENT and focus.undo == (api.undo[-1],)  # the tooltip names it
        assert world.click("undo") is True
        api.redo, api.undo = api.undo, []  # what chat._on_undo did
        assert world.buttons() == (False, True)
        assert world.history.focus().history_of(False) == KIND_AGENT
        assert world.click("redo") is True


def test_the_filters_of_the_dock_keep_the_hand_while_they_have_something_to_take(api):
    api.undo = [turn(100, "turn")]
    own = UndoFocus(KIND_VECTOR, undo=("entry",), undo_left=1)
    world = World(api, tab=0, own=own)
    assert world.buttons() == (True, False)
    assert world.history.focus().history_of(True) == KIND_VECTOR
    assert world.click("undo") is False


def test_a_filter_of_the_dock_newer_than_the_turn_stops_it(api):
    """Out of the scope of the current layer, the filter of the dock leaves Undo nothing; the turn under it is not
    the newest change: Undo stays off, as before."""
    api.undo = [turn(100, "turn")]
    world = World(api, tab=0, vector=[entry(200, "manual")])
    assert world.buttons() == (False, False)
    assert world.click("undo") is False


def test_undo_and_redo_can_walk_two_histories(api):
    """The turn undone out of the focus of the agent, a filter of the dock undone before it: Redo redoes the filter
    first (the dock keeps the hand), Undo has the turn when it is applied again."""
    api.undo, api.redo = [turn(300, "turn")], []
    own = UndoFocus(KIND_VECTOR, redo=("entry",), redo_left=1)
    world = World(api, tab=0, own=own)
    assert world.buttons() == (True, True)
    focus = world.history.focus()
    assert (focus.history_of(True), focus.history_of(False)) == (KIND_AGENT, KIND_VECTOR)
    assert world.click("undo") is True and world.click("redo") is False


def test_while_the_agent_works_the_buttons_walk_its_turns_with_nothing_to_take(api):
    """As with AGENT open: the click goes to the chat, which does nothing while it works (chat._on_undo)."""
    api.undo = [turn(100, "turn")]
    world = World(api, tab=-1, busy=True)
    assert world.buttons() == (False, False)
    assert world.dock.undo_walks_agent() is True and world.history.focus().undo == ()
    assert world.click("undo") is True


@pytest.mark.parametrize("tab, apart", [(1, ()), (2, ()), (3, ()), (-1, ("agent",)), (0, ("filtering",)),
                                        (-1, ("agent", "exploring"))])
def test_exporting_configuration_or_a_section_in_its_own_panel_keep_their_rule(api, tab, apart):
    """EXPORTING or CONFIGURATION open below: Undo and Redo stay off. AGENT or FILTERING in its own panel: the
    buttons sit with FILTERING, the steps of the agent are undone from its own panel."""
    api.undo = [turn(100, "turn")]
    world = World(api, tab=tab, apart=apart)
    assert world.dock.agent_turn_may_follow() is False
    assert world.buttons() == (False, False)
    assert world.click("undo") is False


def test_agent_open_is_unchanged(api):
    api.undo = [turn(100, "turn")]
    world = World(api, open_above="agent", tab=-1, own=UndoFocus(KIND_VECTOR, undo=("entry",)))
    assert world.buttons() == (True, False) and world.click("undo") is True
    assert world.history.focus().kind == KIND_AGENT


def test_without_the_history_or_the_chat_nothing_changes(api):
    api.undo = [turn(100, "turn")]
    world = World(api, tab=-1)
    world.dock._history_controller = lambda: None
    assert world.buttons() == (False, False) and world.click("undo") is False
    world = World(api, tab=-1)
    world.dock._agent_chat = None
    assert world.dock.agent_turn_may_follow() is False
    assert world.history.focus() == UndoFocus("")


def test_a_history_that_cannot_be_read_leaves_the_buttons_and_the_click_to_the_dock(api):
    api.undo = [turn(100, "turn")]
    world = World(api, tab=-1)

    def broken():
        raise RuntimeError("deleted")
    world.history.read = broken
    assert world.buttons() == (False, False) and world.click("undo") is False


@pytest.mark.parametrize("open_above", ["agent", "exploring"])
@pytest.mark.parametrize("tab", [-1, 0, 1])
@pytest.mark.parametrize("apart", [(), ("agent",), ("filtering",), ("exploring",)])
@pytest.mark.parametrize("own_undo", [False, True])
@pytest.mark.parametrize("dock_newer", [False, True])
@pytest.mark.parametrize("busy", [False, True])
def test_a_click_does_what_the_buttons_show(api, open_above, tab, apart, own_undo, dock_newer, busy):
    """Whatever is open: an Undo on undoes what its tooltip names, from the history it names."""
    api.undo, api.redo = [turn(100, "turn")], []
    own = UndoFocus(KIND_VECTOR if tab == 0 else "", undo=("entry",) if own_undo else ())
    world = World(api, open_above=open_above, tab=tab, apart=apart, own=own,
                  vector=[entry(200, "manual")] if dock_newer else [], busy=busy)
    undo_on, _redo_on = world.buttons()
    to_agent = world.click("undo")
    assert to_agent is world.dock.undo_walks_agent()
    focus = world.dock.agent_has_focus()
    follows = tab in (-1, 0) and not {"agent", "filtering"} & set(apart)
    assert to_agent is (focus or (follows and not own_undo and not dock_newer))  # the rule itself
    assert undo_on is ((focus or follows and not dock_newer or own_undo) and (own_undo and not focus or not busy))
    if undo_on and not world.dock.agent_has_focus():
        assert (world.history.focus().history_of(True) == KIND_AGENT) is to_agent


class _Button:
    def __init__(self):
        self.enabled = None

    def setEnabled(self, on):  # noqa: N802 - Qt name
        self.enabled = on

    def isEnabled(self):  # noqa: N802 - Qt name
        return bool(self.enabled)


@pytest.mark.parametrize("tab, expected", [(-1, True), (0, True), (1, False)])
def test_the_app_turns_undo_on_for_the_turn_after_the_history_of_the_dock(api, tab, expected):
    """FilterMateApp.update_undo_redo_buttons: the history of the dock first (nothing out of FILTERING, nothing for
    the current layer), then the last turn of the agent, for the button left with nothing."""
    api.undo = [turn(100, "turn")]
    world = World(api, tab=tab)
    namespace = _functions("filter_mate_app.py", "FilterMateApp", ("update_undo_redo_buttons",))
    dock = world.dock
    dock.pushButton_action_undo_filter, dock.pushButton_action_redo_filter = _Button(), _Button()
    dock.refresh_undo_tips = lambda *buttons: None
    dock.current_layer = None
    dock._controller_integration.coverage_controller = None  # a vector current layer
    app = types.SimpleNamespace(dockwidget=dock, _undo_redo_handler=MagicMock(), _filter_task_running=lambda: False)
    app._undo_redo_handler.update_button_states.side_effect = (
        lambda current_layer, layers_to_filter, undo_button, redo_button: (undo_button.setEnabled(False),
                                                                           redo_button.setEnabled(False)))
    namespace["update_undo_redo_buttons"](app)
    assert dock.pushButton_action_undo_filter.enabled is expected
    assert dock.pushButton_action_redo_filter.enabled is False
    assert world.click("undo") is expected


def test_the_timeline_is_read_again_only_when_a_stack_changed(api):
    """update_undo_redo_buttons asks twice per click and Compare at every ``last_operation``: the three histories were
    rebuilt each time. The answer is kept until a stack of any history changes."""
    api.undo, api.redo = [turn(100, "turn")], []
    world = World(api, tab=-1)
    for _ in range(5):
        assert world.buttons() == (True, False)
    assert world.reads == 1
    world.vector.append(entry(200, "manual"))  # a filter of the dock, newer than the turn
    assert world.buttons() == (False, False) and world.reads == 2
    world.buttons()
    assert world.reads == 2
    api.redo, api.undo = api.undo, []  # Undo took the turn
    world.vector.clear()
    assert world.buttons() == (False, True) and world.reads == 3


def test_a_revision_follows_the_stacks_of_every_history(monkeypatch):
    """``stacks_revision`` of the real controller: the entries by identity, the keys and the linked runs by value."""
    first, second = turn(100, "one"), turn(200, "two")
    state = types.SimpleNamespace(vector_undo=[], vector_redo=[], cross_undo=[], agent_undo=[], runs={})
    cross = types.SimpleNamespace(sources=lambda: ["dem"], undo_stack=lambda key: list(state.cross_undo),
                                  redo_stack=lambda key: [])
    agent = types.SimpleNamespace(undo_stack=lambda key: list(state.agent_undo), redo_stack=lambda key: [])
    modules = {"": {}, ".core": {}, ".core.services": {},
               ".core.services.cross_filter_service": {"get_cross_filter_service": lambda: types.SimpleNamespace(
                   history=cross)},
               ".adapters": {}, ".adapters.agent": {}, ".adapters.public_api": {},
               ".adapters.agent.turn_checkpoint": {"HISTORY_KEY": KEY},
               ".adapters.public_api.operations": {"_api_service": lambda: types.SimpleNamespace(history=agent)}}
    for suffix, names in modules.items():
        module = types.ModuleType(_PKG + suffix)
        module.__path__ = []
        module.__dict__.update(names)
        monkeypatch.setitem(sys.modules, _PKG + suffix, module)
    namespace = _functions("ui/controllers/history_controller.py", "HistoryController", ("stacks_revision",),
                           __package__=f"{_PKG}.ui.controllers")
    manager = types.SimpleNamespace(get_undo_stack=lambda: list(state.vector_undo),
                                    get_redo_stack=lambda: list(state.vector_redo))
    controller = types.SimpleNamespace(
        _app=lambda: types.SimpleNamespace(history_manager=manager),
        _coverage=lambda: types.SimpleNamespace(_linked_runs=state.runs, _linked_redo={}))
    revision = types.MethodType(namespace["stacks_revision"], controller)
    start = revision()
    assert same_revision(start, revision())
    for change in (lambda: state.agent_undo.append(first), lambda: state.cross_undo.append(second),
                   lambda: state.vector_redo.append(entry(300, "v")),
                   lambda: state.runs.update(roads=[types.SimpleNamespace(op_id=7)])):
        before = revision()
        change()
        assert not same_revision(before, revision())
    # Another object with the same content is another entry (identity), the same one is the same revision.
    replaced = revision()
    state.agent_undo[:] = [turn(100, "one")]
    assert not same_revision(replaced, revision())


def test_a_turn_undone_from_the_dock_says_so_in_the_message_bar_of_qgis(api):
    """AGENT folded: the chat says "Restored: ..." in the status line of its panel, which nobody sees. The same words
    go to the message bar, after the turn; the status line keeps them for when AGENT opens."""
    api.undo = [turn(100, "filter the buildings")]
    world = World(api, tab=-1)
    status = []
    panel = types.SimpleNamespace(set_status=lambda text, error=False, offer=False: status.append(text))
    own = panel.set_status
    world.chat.panel = panel
    world.chat._on_undo = lambda: panel.set_status("Restored: buildings.", False, False)
    world.history.focus = lambda: UndoFocus(KIND_AGENT, undo=tuple(api.undo))
    world.dock.launchTaskEvent(None, "undo")
    assert world.messages == [("info", "filter the buildings: Restored: buildings.")]
    assert status == ["Restored: buildings."] and panel.set_status is own  # watched for the call only
    # A refusal (error) is a warning; with nothing said, nothing is shown.
    world.chat._on_undo = lambda: panel.set_status("Busy.", True)
    world.messages.clear()
    world.dock.launchTaskEvent(None, "undo")
    assert world.messages == [("warning", "filter the buildings: Busy.")]
    world.chat._on_undo = lambda: None
    world.messages.clear()
    world.dock.launchTaskEvent(None, "undo")
    assert world.messages == []


def test_with_agent_open_its_own_status_line_is_enough(api):
    api.undo = [turn(100, "turn")]
    world = World(api, open_above="agent", tab=-1)
    panel = types.SimpleNamespace(set_status=lambda *args: None)
    world.chat.panel = panel
    world.chat._on_undo = lambda: panel.set_status("Restored: x.")
    world.dock.launchTaskEvent(None, "undo")
    assert world.messages == []
