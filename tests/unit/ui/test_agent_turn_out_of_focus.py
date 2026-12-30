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
from dataclasses import replace
from datetime import datetime
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple
from unittest.mock import MagicMock

import pytest

from core.domain.compare_states import together
from infrastructure.wording import REDO_KEYS, UNDO_KEYS, keys_said, labelled
from core.domain.history_timeline import (KIND_AGENT, KIND_COVERAGE, KIND_VECTOR, PANEL_KEY_PREFIX, TimelineItem,
                                          UndoFocus, agent_turns_next, back_first, changed_layers, cross_items,
                                          gone_back_over, holding, label_of, lost_for_redo, made_at, of_panels,
                                          of_unfilter, redo_marks, redoable, step_key, timeline, UNFILTER_KEY,
                                          vector_items,
                                          walkable, walked_together, went_back)

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_agent_turn_out_of_focus_test"
KEY = "agent-key"
_DOCK = ("agent_has_focus", "agent_turn_may_follow", "undo_walks_agent", "_agent_turn_walk", "show_agent_turn_state",
         "launchTaskEvent", "_step_agent_from_dock", "undo_refused", "_history_takes_first", "undo_walks",
         "show_panel_steps_state")
_HISTORY = ("focus", "_section_focus", "_panels_focus", "_unfilter_focus", "walks", "agent_walk", "_with_agent_turns",
            "_agent_focus", "agent_turns_left", "_memo", "_with_go_back", "_backs_first", "_api_items", "_unfrozen",
            "_refusal", "take_first", "_take_unfilter", "take_unfilter_of", "_reload_exploring", "redo_lost",
            "_note_steps", "_view", "_one_history", "_dock_redoes_lost", "_with_agent_in_view", "_coverage",
            "_click_words")
# The filters of the dock as the controller reads them, with ``World(read_dock=True)``: the vector history of the app
_DOCK_FOCUS = ("_dock_focus", "_vector_focus")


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


def left_as_is(left, undo=None):
    """``agent_card_texts.left_as_is`` in short: what is left, and which way it was asked (its words:
    test_agent_card_words.py)."""
    return f" Left ({undo}): {', '.join(left)}." if left else ""


_REFUSAL = ("refusal", "_undo_first", "_short")


def _refusal_globals():
    """What ``refusal`` and ``_undo_first`` of history_controller.py read."""
    return dict(gone_back_over=gone_back_over, changed_layers=changed_layers, holding=holding, label_of=label_of,
                history_name=_tips().history_name, KIND_AGENT=KIND_AGENT, KIND_COVERAGE=KIND_COVERAGE,
                PANEL_KEY_PREFIX=PANEL_KEY_PREFIX, LABEL_LENGTH=40, _tr=lambda text: text, List=List, Any=Any,
                FrozenSet=FrozenSet, Optional=Optional, TimelineItem=TimelineItem)


same_revision = _functions("ui/controllers/history_controller.py", "HistoryController", ("focus",),
                           extra=("same_revision",), Optional=Optional, UndoFocus=UndoFocus)["same_revision"]


@pytest.fixture
def api(monkeypatch):
    """The history of the agent (``_api_service().history``), under ``KEY``: the modules the controller imports."""
    holder = types.SimpleNamespace(undo=[], redo=[], unfiltered=[], unfiltered_redo=[], cross={}, gone=False, left=[])
    stacks = {KEY: ("undo", "redo"), UNFILTER_KEY: ("unfiltered", "unfiltered_redo")}
    history = types.SimpleNamespace(
        undo_stack=lambda key: list(getattr(holder, stacks[key][0])) if key in stacks else [],
        redo_stack=lambda key: list(getattr(holder, stacks[key][1])) if key in stacks else [],
        peek_undo=lambda key: (getattr(holder, stacks[key][0]) or [None])[-1],
        peek_redo=lambda key: (getattr(holder, stacks[key][1]) or [None])[-1])

    def unfilter_step(source, target):
        def step(key):  # CrossFilterService.undo / redo: the layers restored, none when they all went since
            assert key == UNFILTER_KEY
            operation = getattr(holder, source).pop()
            getattr(holder, target).append(operation)
            return [] if holder.gone else [before.layer_id for before, _after in operation.changes]
        return step
    service = types.SimpleNamespace(history=history, last_skipped=[], undo=unfilter_step("unfiltered", "unfiltered_redo"),
                                    redo=unfilter_step("unfiltered_redo", "unfiltered"))
    holder.service = service

    class TurnCheckpoint:  # the history of the agent alone, as without the chat (take_first)
        def undo(self):
            holder.redo.append(holder.undo.pop())
            return ["Roads"], holder.left

        def redo(self):
            holder.undo.append(holder.redo.pop())
            return ["Roads"], holder.left

        def back_to(self, targets, effects, description="", went_back_before=None):
            holder.backs.append((targets, effects, description, went_back_before))
            return ["Roads"], holder.left

    holder.backs = []

    # The custom panels and the raster / point cloud sources (``holder.cross``: key -> (undo stack, redo stack))
    cross = types.SimpleNamespace(undo_stack=lambda name: list(holder.cross.get(name, ((), ()))[0]),
                                  redo_stack=lambda name: list(holder.cross.get(name, ((), ()))[1]),
                                  sources=lambda: list(holder.cross))
    modules = {"": None, ".adapters": None, ".adapters.agent": None, ".adapters.public_api": None,
               ".adapters.agent.turn_checkpoint": {"HISTORY_KEY": KEY, "TurnCheckpoint": TurnCheckpoint},
               ".adapters.public_api.operations": {"_api_service": lambda: service},
               ".adapters.undo_redo_handler": {"_entry_in_scope": lambda entry, current_id, targets: (
                   entry is not None and current_id in entry.layer_ids)},
               ".core": None, ".core.services": None, ".core.services.cross_filter_service": {
                   "get_cross_filter_service": lambda: types.SimpleNamespace(history=cross)}}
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

    def __init__(self, api, open_above="exploring", tab=-1, apart=(), own=None, vector=(), busy=False,
                 read_dock=False):
        """``read_dock``: the filters of the dock read by the controller itself (``_dock_focus``), on the layer roads, from
        ``vector`` and ``vector_redo``; else ``own`` stands for them with FILTERING open, nothing with a panel."""
        self.api = api
        self.messages = []
        dock_ns = _functions("filter_mate_dockwidget.py", "FilterMateDockWidget", _DOCK, extra=("_apart",),
                             show_success=lambda text: self.messages.append(("success", text)),
                             show_warning=lambda text: self.messages.append(("warning", text)),
                             labelled=labelled)
        history_ns = _functions("ui/controllers/history_controller.py", "HistoryController", _HISTORY,
                                extra=_REFUSAL, **_refusal_globals(), UndoFocus=UndoFocus,
                                KIND_VECTOR=KIND_VECTOR, agent_turns_next=agent_turns_next,
                                same_revision=same_revision, back_first=back_first, went_back=went_back,
                                step_key=step_key, replace=replace, Tuple=Tuple, _agent_tr=lambda text: text,
                                of_panels=of_panels, walked_together=walked_together, PANELS="panels",
                                of_unfilter=of_unfilter, UNFILTER_KEY=UNFILTER_KEY, UNFILTER="unfilter",
                                lost_for_redo=lost_for_redo, made_at=made_at, redoable=redoable, walkable=walkable,
                                redo_marks=redo_marks, together=together, Dict=Dict, Sequence=Sequence,
                                labelled=labelled, left_as_is=left_as_is,
                                __package__=f"{_PKG}.ui.controllers")
        dock_focus_ns = _functions("ui/controllers/history_controller.py", "HistoryController", _DOCK_FOCUS,
                                   UndoFocus=UndoFocus, KIND_VECTOR=KIND_VECTOR, KIND_COVERAGE=KIND_COVERAGE,
                                   walkable=walkable, redoable=redoable, __package__=f"{_PKG}.ui.controllers")
        sections = types.SimpleNamespace(detached=set(apart), is_open=lambda key: key == open_above,
                                         bottom_key=lambda: {0: "filtering", 1: "exporting", 2: "configuration", 3: "module_m1"}.get(tab))
        self.chat = types.SimpleNamespace(_on_undo=MagicMock(), _on_redo=MagicMock(), undo_state=lambda: {
            "can_undo": bool(api.undo) and not busy, "can_redo": bool(api.redo) and not busy})
        self.dock = dock = types.SimpleNamespace(_fm_sections=sections, _agent_chat=self.chat,
                                                 tabTools_current_index=tab, widgets_initialized=True)
        self.vector = list(vector)
        self.vector_redo = []  # the filters of the dock undone, the next to redo last
        self.cross = api.cross  # the cross histories (a raster, a custom panel): key -> (undo stack, redo stack)
        self.elsewhere = []  # what the API recorded (an Unfilter of the bubble): not listed
        self.history = history = types.SimpleNamespace(_dock=dock, _chat=lambda: dock._agent_chat, _integration=None,
                                                       _seen=(0.0, 0), _marks={})
        # The vector history of the app (FilterMateApp.history_manager), the one the dock undoes
        self.app = types.SimpleNamespace(_undo_redo_handler=object(), history_manager=types.SimpleNamespace(
            get_undo_stack=lambda: list(self.vector), get_redo_stack=lambda: list(self.vector_redo),
            peek_redo=lambda: self.vector_redo[-1] if self.vector_redo else None))
        history._app = lambda: self.app
        if read_dock:
            self.dock.current_layer = types.SimpleNamespace(id=lambda: "roads")
            self.dock.PROJECT_LAYERS = {"roads": {}}
            for name in _DOCK_FOCUS:
                setattr(history, name, types.MethodType(dock_focus_ns[name], history))
            history._own_focus = lambda: own if own is not None else (history._dock_focus() if tab == 0
                                                                      else UndoFocus())
        else:
            history._own_focus = lambda: own if own is not None else UndoFocus(KIND_VECTOR if tab == 0 else "")
            history._dock_focus = lambda: UndoFocus(KIND_VECTOR)  # with a custom panel open: no filter of the dock
        self.reads = 0
        self.changed = 0

        def read():  # a step of a custom panel is a vector step, as HistoryController.read lists it
            self.reads += 1
            cross = [[replace(item, kind=KIND_VECTOR) if key.startswith(PANEL_KEY_PREFIX) else item
                      for item in cross_items(key, undo, redo, str)] for key, (undo, redo) in self.cross.items()]
            return timeline(vector_items(self.vector, self.vector_redo, lambda layer_id: layer_id), *cross,
                            cross_items(KEY, api.undo, api.redo, lambda layer_id: layer_id, agent=True))
        history.read = read
        history.stacks_revision = lambda: (("vector", *self.vector, "|", *self.vector_redo), (KEY, *api.undo),
                                           (KEY, *api.redo),
                                           *((key, *undo, "|", *redo) for key, (undo, redo) in self.cross.items()),
                                           ("elsewhere", *self.elsewhere))
        history._elsewhere = lambda: cross_items("api", self.elsewhere, (), str)
        history._name = lambda layer_id: ("Panel " + layer_id.rsplit(":", 1)[1] if layer_id.startswith(PANEL_KEY_PREFIX)
                                          else layer_id.capitalize())
        history._say = lambda text, warning=False: self.messages.append(("warning" if warning else "success", text))
        history._busy = lambda: ""
        history._after_change = lambda: setattr(self, "changed", self.changed + 1)
        history._turns_cache = None
        history._undone_with = {}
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
    state = types.SimpleNamespace(vector_undo=[], vector_redo=[], cross_undo=[], agent_undo=[], runs={}, api_undo=[])
    cross = types.SimpleNamespace(sources=lambda: ["dem"], undo_stack=lambda key: list(state.cross_undo),
                                  redo_stack=lambda key: [])
    agent = types.SimpleNamespace(sources=lambda: [KEY, "roads"], redo_stack=lambda key: [],
                                  undo_stack=lambda key: list(state.agent_undo if key == KEY else state.api_undo))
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
                           __package__=f"{_PKG}.ui.controllers", UNFILTER_KEY=UNFILTER_KEY)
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
                   lambda: state.api_undo.append(turn(400, "unfilter")),  # the API: an Unfilter of the bubble (H7)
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
    world.chat._on_undo = lambda: panel.set_status("Restored: buildings.", False, False) or True
    world.history.focus = lambda: UndoFocus(KIND_AGENT, undo=tuple(api.undo))
    world.dock.launchTaskEvent(None, "undo")
    assert world.messages == [("success", "filter the buildings: Restored: buildings.")]
    assert status == ["Restored: buildings."] and panel.set_status is own  # watched for the call only
    # A turn not undone whole, and a refusal (error), are a warning; with nothing said, nothing is shown.
    world.chat._on_undo = lambda: panel.set_status("Nothing to restore.") or False
    world.messages.clear()
    world.dock.launchTaskEvent(None, "undo")
    assert world.messages == [("warning", "filter the buildings: Nothing to restore.")]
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


# --- after going back to before a step (H7, audit of 2026-12-08; rule of 2026-12-10) --------------------------------

def snap(layer_id):
    return types.SimpleNamespace(layer_id=layer_id, subset="", source="", provider="")


def gone_back(seconds, before="F1", layers=("roads",)):
    """A "go back to before this step" of the history panel (TurnCheckpoint.back_to, ``went_back_before``)."""
    return types.SimpleNamespace(timestamp=seconds, changes=tuple((snap(layer), snap(layer)) for layer in layers),
                                 description="Back to before: " + before, steps=(), effects=(), effects_reversed=True,
                                 went_back_before=before)


def filter_on(seconds, label, layer="roads"):
    """A filter of the dock (or its Unfilter: an entry too, H6) on ``layer``."""
    return types.SimpleNamespace(timestamp=datetime.fromtimestamp(seconds), layer_ids=(layer,),
                                 previous_filters=((layer, ""),), description=label, expression="",
                                 get_metadata_value=lambda key: None)


def step_on(seconds, label, layer, key=PANEL_KEY_PREFIX + "m1"):
    """A step of a custom panel that changed ``layer``."""
    return types.SimpleNamespace(timestamp=seconds, changes=((snap(layer), snap(layer)),), description=label,
                                 steps=(), effects=(), source_layer_id=key, op_id=int(seconds))


THREE = ("F1", "F2", "F3")


def three_filters(api, chat=True, **world):
    """Three filters of the dock on roads, then back to before the first: the go-back is the last step of the agent."""
    filters = [filter_on(100 * (rank + 1), label) for rank, label in enumerate(THREE)]
    api.undo, api.redo = [gone_back(400)], []
    world.setdefault("own", UndoFocus(KIND_VECTOR, undo=(filters[-1],), undo_left=3))
    world.setdefault("tab", 0)
    made = World(api, vector=filters, **world)
    if not chat:
        made.dock._agent_chat = None
    return made, filters


def took_back(world, api, undo=True):
    """Undo (``undo``) or Redo clicked: True when it took the go-back (through the chat, or its history without it)."""
    chat = world.dock._agent_chat
    before = (list(api.undo), list(api.redo))
    if chat is not None:
        for mock in (chat._on_undo, chat._on_redo):
            mock.reset_mock()
    world.dock._controller_integration.reset_mock()
    world.dock.launchTaskEvent(None, "undo" if undo else "redo")
    if chat is not None:
        taken = (chat._on_undo if undo else chat._on_redo).called
        if taken:  # what the chat did
            source, target = (api.undo, api.redo) if undo else (api.redo, api.undo)
            target.append(source.pop())
    else:
        taken = (list(api.undo), list(api.redo)) != before
    assert not (taken and world.dock._controller_integration.delegate_point_cloud_task.called)
    return taken


@pytest.mark.parametrize("chat", [True, False])
@pytest.mark.parametrize("apart", [(), ("filtering",), ("agent",)])
def test_three_filters_then_back_to_before_the_first_undo_with_filtering_open_undoes_the_go_back(api, chat, apart):
    """The case of the audit: Undo with FILTERING open took the third filter and applied the result of the second, a
    map nobody asked for. It undoes the go-back, with or without the chat, FILTERING or AGENT in its own panel or not;
    then the filters of the dock have the hand again, and Redo puts the go-back back first."""
    world, filters = three_filters(api, chat=chat, apart=apart)
    assert world.buttons() == (True, False)
    focus = world.history.focus()
    assert focus.history_of(True) == KIND_AGENT and focus.undo == (api.undo[-1],) and focus.undo_left == 1
    back = api.undo[-1]
    assert took_back(world, api) is True and api.redo == [back]
    if not chat:  # said in the message bar, as the chat says it
        assert world.messages[-1] == ("success", "Back to before: F1: Restored: Roads.") and world.changed == 1
    focus = world.history.focus()
    assert focus.history_of(True) == KIND_VECTOR and focus.undo == (filters[-1],) and focus.refused == ("", "")
    assert focus.history_of(False) == KIND_AGENT and focus.redo == (back,) and focus.redo_left == 1
    assert world.buttons() == (True, True)
    assert took_back(world, api, undo=False) is True and api.undo == [back] and api.redo == []
    assert world.history.focus().undo == (back,)


@pytest.mark.parametrize("chat", [True, False])
@pytest.mark.parametrize("tab, open_above", [(-1, "exploring"), (0, "exploring"), (1, "exploring"), (2, "exploring"),
                                             (-1, "agent")])
def test_whatever_section_is_open_undo_takes_the_go_back_first(api, chat, tab, open_above):
    """EXPLORING open, nothing or FILTERING below, EXPORTING or CONFIGURATION below (Undo and Redo are off there
    otherwise), AGENT open: the go-back first (AGENT open needs the chat)."""
    if open_above == "agent" and not chat:
        return
    world, _filters = three_filters(api, chat=chat, tab=tab, open_above=open_above, own=UndoFocus(
        KIND_VECTOR if tab == 0 else ""))
    assert world.buttons()[0] is True
    assert world.history.focus().undo == (api.undo[-1],)
    assert world.dock.undo_walks_agent() is True
    assert took_back(world, api) is True and not api.undo


def test_with_agent_open_the_count_is_that_of_its_history(api):
    """AGENT open walks the turns of the agent: the go-back on top is one of them, and Undo goes on with the turns."""
    world, _filters = three_filters(api, open_above="agent", tab=-1)
    api.undo.insert(0, turn(50, "an older turn"))
    focus = world.history.focus()
    assert focus.kind == KIND_AGENT and focus.undo == (api.undo[-1],) and focus.undo_left == 2


def test_two_go_backs_are_two_steps_to_undo_out_of_the_focus_of_the_agent(api):
    world, _filters = three_filters(api)
    api.undo.append(gone_back(450, "F2", layers=("towns",)))
    assert world.history.focus().undo_left == 2
    api.undo.insert(0, turn(50, "an older turn"))  # not a go-back: Undo goes back to FILTERING after the two
    assert world.history.focus().undo_left == 2


def _panel_open(world, monkeypatch, key="filtermate_module:m1"):
    """A custom panel open, which owns the buttons of the action bar (ModulesController.owns_actions), its steps under
    the key of its history in the cross filter service (``world.cross``); the click dispatched by
    ui/layout/action_context.py."""
    world.cross.setdefault(key, ([], []))
    cross = types.SimpleNamespace(undo_stack=lambda name: list(world.cross.get(name, ((), ()))[0]),
                                  redo_stack=lambda name: list(world.cross.get(name, ((), ()))[1]),
                                  sources=lambda: list(world.cross))
    modules = {".core": {}, ".core.modules": {},
               ".core.modules.model": {"history_key": lambda module_id: "filtermate_module:" + module_id},
               ".core.services": {}, ".core.services.cross_filter_service": {
                   "get_cross_filter_service": lambda: types.SimpleNamespace(history=cross)},
               ".infrastructure": {}, ".infrastructure.wording": {"labelled": labelled}}
    for suffix, names in modules.items():
        module = types.ModuleType(_PKG + suffix)
        module.__path__ = []
        module.__dict__.update(names)
        monkeypatch.setitem(sys.modules, _PKG + suffix, module)
    context = {}
    exec(compile((_ROOT / "ui/layout/action_context.py").read_text(encoding="utf-8"), "action_context.py", "exec"),
         context)
    run = MagicMock()

    def steps(anywhere=False):  # ModulesController.steps, of the only panel of the project
        undo, redo = world.cross.get(key, ((), ()))
        return tuple(undo[-1:]), tuple(redo[-1:]), len(undo), len(redo), "Panel"
    world.dock._fm_modules = types.SimpleNamespace(
        owns_actions=lambda: True, active_id=lambda: "m1", modules=lambda: [{"id": "m1", "title": "Panel"}], act=run,
        steps=steps, take_action=lambda command: context["take_module_action"](world.dock, command))
    return run


@pytest.mark.parametrize("chat", [True, False])
@pytest.mark.parametrize("steps", [(), ("towns",), ("roads",)])
def test_from_a_custom_panel_undo_takes_the_go_back_first_whatever_the_panel_holds(api, monkeypatch, chat, steps):
    """A custom panel open, empty or with a step older than the go-back (on another layer, or on roads): Undo takes
    the go-back, not the step of the panel; then the panel has its Undo back, and Redo puts the go-back back."""
    world, _filters = three_filters(api, chat=chat, tab=3, own=UndoFocus())
    run = _panel_open(world, monkeypatch)
    world.cross["filtermate_module:m1"][0].extend(step_on(350, "tab Panel", layer) for layer in steps)
    focus = world.history.focus()
    assert focus.history_of(True) == KIND_AGENT and focus.undo == (api.undo[-1],) and focus.undo_left == 1
    assert took_back(world, api) is True and not run.called
    focus = world.history.focus()
    assert focus.history_of(True) == KIND_VECTOR and focus.source == "Panel" and len(focus.undo) == len(steps)
    assert focus.history_of(False) == KIND_AGENT and focus.redo == (api.redo[-1],)
    world.dock.launchTaskEvent(None, "undo")
    assert run.call_args.args == ("m1", "undo")
    run.reset_mock()
    assert took_back(world, api, undo=False) is True and not run.called


def test_a_custom_panel_never_takes_an_ordinary_turn_nor_an_undo_back_to_here(api, monkeypatch):
    """Only a go-back of the history panel is taken from a panel: an ordinary turn of the agent is not, nor "undo
    back to here" of the agent (a step of its own history: the rules of its turns)."""
    back_to_here = turn(400, "Back to before: Filter roads")
    back_to_here.effects_reversed = True
    for top in (turn(400, "turn"), back_to_here):
        api.undo, api.redo = [top], []
        world = World(api, tab=3, own=UndoFocus())
        run = _panel_open(world, monkeypatch)
        world.cross["filtermate_module:m1"][0].append(step_on(300, "tab Panel", "roads"))
        focus = world.history.focus()
        assert focus.history_of(True) == KIND_VECTOR and focus.refused == ("", "")
        world.dock.launchTaskEvent(None, "undo")
        assert run.call_args.args == ("m1", "undo") and not world.chat._on_undo.called


def test_an_undo_back_to_here_leaves_the_filters_of_the_dock_the_hand(api):
    """It takes back steps of the last turn of the agent: an ordinary step of its history, nothing frozen."""
    world, filters = three_filters(api)
    api.undo[-1].went_back_before = None
    focus = world.history.focus()
    assert focus.history_of(True) == KIND_VECTOR and focus.undo == (filters[-1],) and focus.refused == ("", "")
    assert took_back(world, api) is False and world.dock._controller_integration.delegate_point_cloud_task.called


@pytest.mark.parametrize("later", ["filter", "unfilter", "panel", "bubble"])
def test_a_change_on_a_layer_of_the_go_back_gives_undo_back_to_the_section(api, monkeypatch, later):
    """Rule 4: a new filter, an Unfilter (of FILTERING, or of the bubble of the button: the API), a step of a panel on
    roads, after the go-back: it is no longer first. A filter of the dock is undone there, and the go-back is first
    again. The third filter, under the go-back, on roads, is refused, and the refusal names what to undo first: the
    step of the panel, which gives the go-back its place again once undone. Nothing on the dock undoes what the API
    recorded: the go-back is then the last turn of the agent, taken by the rules of its turns."""
    world, filters = three_filters(api)
    back = api.undo[-1]
    change = filter_on(500, "F4") if later in ("filter", "unfilter") else step_on(500, "after", "roads")
    if later in ("filter", "unfilter"):
        world.vector.append(change)
        world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(world.vector[-1],), undo_left=4)
    elif later == "panel":
        world.cross["filtermate_module:m1"] = ([change], [])
    else:
        world.elsewhere.append(change)
    focus = world.history.focus()
    if later in ("filter", "unfilter"):
        assert focus.history_of(True) == KIND_VECTOR and focus.undo == (change,) and took_back(world, api) is False
        world.vector.pop()  # what the dock did
        world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(filters[-1],), undo_left=3)
        assert world.history.focus().undo == (back,)
    elif later == "panel":
        assert focus.history_of(True) == KIND_VECTOR and focus.undo == () and focus.refused[0] == (
            "Undo refused: F3 changed Roads, set back since by the go-back to before: F1. Undo first: after "
            "(Panel m1).")
        assert took_back(world, api) is False and world.messages[-1] == ("warning", focus.refused[0])
        assert not world.dock._controller_integration.delegate_point_cloud_task.called
        world.cross["filtermate_module:m1"] = ([], [change])  # the step of the panel undone, from the panel
        focus = world.history.focus()
        assert focus.undo == (back,) and focus.first[0] and focus.refused == ("", "")
    else:
        assert focus.history_of(True) == KIND_AGENT and focus.undo == (back,) and focus.first == (False, False)
        assert focus.refused == ("", "") and took_back(world, api) is True


def test_a_change_on_another_layer_leaves_the_go_back_first(api):
    world, _filters = three_filters(api)
    world.vector.append(filter_on(500, "F4", "towns"))
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(world.vector[-1],), undo_left=4)
    assert world.history.focus().undo == (api.undo[-1],)
    assert took_back(world, api) is True


@pytest.mark.parametrize("layer, refused", [("towns", False), ("roads", True)])
def test_under_the_go_back_a_step_of_a_panel_is_frozen_only_on_its_layers(api, monkeypatch, layer, refused):
    """Rule 2. The go-back no longer first (a filter of roads after it, on the dock), a panel open with a step older
    than the go-back: on towns, Undo of the panel takes it; on roads, Undo refuses it and says why (the tooltip
    too), and Redo of a step of the panel undone before the go-back the same."""
    world, _filters = three_filters(api, tab=3, own=UndoFocus())
    world.vector.append(filter_on(500, "F4"))
    run = _panel_open(world, monkeypatch)
    world.cross["filtermate_module:m1"] = ([step_on(350, "tab Panel", layer)], [step_on(360, "tab Panel 2", layer)])
    focus = world.history.focus()
    assert focus.history_of(True) == focus.history_of(False) == KIND_VECTOR
    world.dock.launchTaskEvent(None, "undo")
    world.dock.launchTaskEvent(None, "redo")
    if refused:
        assert focus.undo == focus.redo == () and focus.undo_left == focus.redo_left == 0
        assert focus.refused == (
            "Undo refused: tab Panel changed Roads, set back since by the go-back to before: F1. Undo first: F4 "
            "(vector filters of the dock).", "Redo refused: tab Panel 2 changed Roads, set back since by the go-back "
                                             "to before: F1. It cannot be redone while the go-back stands.")
        assert not run.called and [kind for kind, _text in world.messages] == ["warning", "warning"]
        assert world.dock.undo_refused() == focus.refused[0] and world.dock.undo_refused(redo=True) == focus.refused[1]
    else:
        assert len(focus.undo) == len(focus.redo) == 1 and focus.refused == ("", "")
        assert [call.args for call in run.call_args_list] == [("m1", "undo"), ("m1", "redo")]
        assert world.dock.undo_refused() == ""


def test_the_filters_of_the_dock_are_frozen_on_the_layers_of_the_go_back_only(api):
    """Rule 2 in FILTERING, the go-back no longer first (a step of a panel on roads after it): the third filter, on
    roads, is refused; a filter on towns older than the go-back is undone."""
    world, filters = three_filters(api)
    world.cross["filtermate_module:m1"] = ([step_on(500, "after", "roads")], [])
    assert world.history.focus().refused[0].startswith("Undo refused: F3 changed Roads")
    towns = filter_on(350, "T1", "towns")
    world.vector.append(towns)
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(towns,), undo_left=1)
    focus = world.history.focus()
    assert focus.undo == (towns,) and focus.refused == ("", "")
    assert took_back(world, api) is False and world.dock._controller_integration.delegate_point_cloud_task.called


@pytest.mark.parametrize("panel", [False, True])
def test_while_the_agent_works_the_go_back_waits_as_its_turns_do(api, monkeypatch, panel):
    """Nothing to take while the agent works, as with AGENT open: the button is off, and a click (Ctrl+Z through
    another way) takes nothing, neither the go-back nor the step of the section under it."""
    world, _filters = three_filters(api, busy=True, **({"tab": 3, "own": UndoFocus()} if panel else {}))
    run = _panel_open(world, monkeypatch) if panel else None
    if panel:
        world.cross["filtermate_module:m1"] = ([step_on(350, "tab Panel", "towns")], [])
    focus = world.history.focus()
    assert focus.history_of(True) == KIND_AGENT and focus.undo == () and focus.undo_left == 0
    assert world.buttons()[0] is False
    assert took_back(world, api) is False and len(api.undo) == 1
    assert not world.dock._controller_integration.delegate_point_cloud_task.called
    assert world.messages[-1] == ("warning", "The agent is working: wait until it is done.")
    if panel:
        assert not run.called


def _tips():
    """history_tips alone, in a package of its own (the package ui.controllers imports Qt classes)."""
    import importlib.util
    package = "fm_h7_tips"
    for name, path in ((package, None), (f"{package}.ui", None), (f"{package}.ui.controllers", None),
                       (f"{package}.core", _ROOT / "core")):
        module = types.ModuleType(name)
        module.__path__ = [str(path)] if path else []
        sys.modules.setdefault(name, module)
    spec = importlib.util.spec_from_file_location(f"{package}.ui.controllers.history_tips",
                                                  _ROOT / "ui" / "controllers" / "history_tips.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module._tr = lambda text: text
    return module


@pytest.mark.parametrize("chat", [True, False])
@pytest.mark.parametrize("case", ["first", "undone", "after on roads", "after elsewhere", "panel on roads",
                                  "panel elsewhere"])
def test_the_tooltips_say_what_the_click_does(api, monkeypatch, chat, case):
    """What the tooltip of Undo names is what the click takes: the go-back, the step of the section, or a refusal
    that the click says too. The step count is what Undo can take in a row."""
    tips = _tips()
    tab = 3 if case.startswith("panel") else 0
    world, filters = three_filters(api, chat=chat, tab=tab, **({"own": UndoFocus()} if tab == 3 else {}))
    if tab == 3:
        run = _panel_open(world, monkeypatch)
        world.cross["filtermate_module:m1"] = ([step_on(350, "tab Panel", "roads" if "roads" in case else "towns")],
                                               [])
        world.vector.append(filter_on(500, "F4"))  # the go-back no longer first
    if case == "undone":
        api.redo, api.undo = api.undo, []
    elif case.startswith("after"):
        world.cross["filtermate_module:m2"] = ([step_on(500, "after", "roads" if "roads" in case else "towns")], [])
    shown = []
    button = types.SimpleNamespace(setToolTip=shown.append)
    world.dock.pushButton_action_undo_filter, world.dock.pushButton_action_redo_filter = button, button
    namespace = _functions("ui/controllers/history_controller.py", "HistoryController", ("_show_tips",),
                           UndoFocus=UndoFocus, KIND_AGENT=KIND_AGENT, UNDO_BUTTON="pushButton_action_undo_filter",
                           REDO_BUTTON="pushButton_action_redo_filter", button_tip=tips.button_tip,
                           label_of=label_of, went_back=went_back, of_panels=of_panels, together=together,
                           of_unfilter=of_unfilter, keys_said=keys_said, UNDO_KEYS=UNDO_KEYS, REDO_KEYS=REDO_KEYS,
                           labelled=labelled)
    focus = world.history.focus()
    namespace["_show_tips"](world.history, focus)
    tip = shown[0].split("\n")
    stacks = (list(api.undo), list(api.redo))
    taken = took_back(world, api)
    if tip[0].startswith("Undo the go-back to before: F1"):
        assert taken and case in ("first", "after elsewhere") and tip[2] == "Steps to undo: 1"
    elif tip[0].startswith("Undo refused"):
        assert not taken and (list(api.undo), list(api.redo)) == stacks and world.messages[-1] == ("warning", tip[0])
        assert case in ("after on roads", "panel on roads")  # the third filter, the step of the panel, on roads
    else:
        assert not taken and case in ("undone", "panel elsewhere")
        assert tip[0] in ("Undo: F3 (Ctrl+Z)", "Undo: tab Panel (Ctrl+Z)") and "Steps to undo: " in tip[2]
    if tab == 3:
        assert run.called is (case == "panel elsewhere")


def test_compare_shows_the_map_undo_brings_back(api, monkeypatch):
    """Compare draws the map before what Undo takes: the go-back, also from a custom panel; nothing when Undo
    refuses the step of its history."""
    from core.domain.compare_states import BeforeMap, map_from_operation, map_from_operations
    world, _filters = three_filters(api, tab=3, own=UndoFocus())
    _panel_open(world, monkeypatch)
    world.cross["filtermate_module:m1"] = ([step_on(350, "tab Panel", "roads")], [])
    namespace = _functions("ui/controllers/compare_controller.py", "CompareController", ("last_operation",),
                           BeforeMap=BeforeMap, map_from_operation=map_from_operation,
                           map_from_operations=map_from_operations,
                           __package__=f"{_PKG}.ui.controllers")
    dock_ns = _functions("filter_mate_dockwidget.py", "FilterMateDockWidget", ("undo_refused",))
    world.dock.undo_refused = types.MethodType(dock_ns["undo_refused"], world.dock)
    controller = types.SimpleNamespace(_dock=world.dock, _integration=None)
    assert namespace["last_operation"](controller) == map_from_operation(api.undo[-1])
    world.vector.append(filter_on(500, "F4"))  # the go-back no longer first: the step of the panel is refused
    assert namespace["last_operation"](controller) == BeforeMap()
    world.cross["filtermate_module:m1"] = ([step_on(350, "tab Panel", "towns")], [])
    assert namespace["last_operation"](controller) == map_from_operation(world.cross["filtermate_module:m1"][0][-1])


def _unfilter_on(seconds, label="Unfilter: Roads", layer="roads"):
    """A click on Unfilter, of a filter no custom panel holds (UnfilterMenuController)."""
    return step_on(seconds, label, layer, key=UNFILTER_KEY)


@pytest.mark.parametrize("tab", [-1, 0, 3])
def test_undo_takes_back_a_click_on_unfilter_from_any_section(api, monkeypatch, tab):
    """2026-12-18: what the Unfilter button took off a layer no panel held could not be put back: nothing listed it,
    and Undo took the filter before it. EXPLORING, FILTERING or a custom panel open, it is a step like the others."""
    older = filter_on(100, "F1")
    world = World(api, tab=tab, vector=[older], own=UndoFocus() if tab == 3 else UndoFocus(
        KIND_VECTOR, undo=(older,), undo_left=1))
    if tab == 3:
        _panel_open(world, monkeypatch)
    click = _unfilter_on(200)
    api.unfiltered = [click]
    assert world.history.walks()[0] == ("unfilter", True)
    assert world.history.focus().undo == (click,)
    world.dock.launchTaskEvent(None, "undo")
    assert api.unfiltered_redo == [click] and api.unfiltered == [] and world.changed == 1
    assert world.messages[-1] == ("success", "Undone: Unfilter: Roads")
    assert not world.dock._controller_integration.delegate_point_cloud_task.called
    assert world.history.walks()[1] == ("unfilter", True)
    world.dock.launchTaskEvent(None, "redo")
    assert api.unfiltered == [click] and world.messages[-1] == ("success", "Done again: Unfilter: Roads")


def test_a_filter_after_the_click_on_unfilter_is_undone_first(api):
    later = filter_on(300, "F2")
    world = World(api, tab=0, vector=[later], own=UndoFocus(KIND_VECTOR, undo=(later,), undo_left=1))
    api.unfiltered = [_unfilter_on(200)]
    assert world.history.focus().undo == (later,) and world.history.focus().undo_left == 2
    assert world.history.walks()[0] == (KIND_VECTOR, True)


def test_undo_of_an_unfilter_waits_while_the_agent_works_and_names_what_changed_since(api):
    world = World(api, tab=0, own=UndoFocus(KIND_VECTOR))
    api.unfiltered = [_unfilter_on(200)]
    world.history._busy = lambda: "The agent is working: wait until it is done."
    world.dock.launchTaskEvent(None, "undo")
    assert api.unfiltered and world.messages == [("warning", "The agent is working: wait until it is done.")]
    world.history._busy = lambda: ""
    api.service.last_skipped = ["Roads"]
    world.dock.launchTaskEvent(None, "undo")
    assert world.messages[-1] == ("warning", "Undone: Unfilter: Roads Changed since, left as is: Roads.")


def test_the_history_panel_records_what_it_went_back_before_and_refuses_a_panel_step_under_a_go_back(api, monkeypatch):
    """"Go back to before this step" keeps the step on its operation (``went_back_before``), which tells it from
    "undo back to here"; going back before the last step of a panel is its Undo (H10), refused under a go-back that
    set back one of its layers, said why (rule 2)."""
    from core.domain.history_timeline import effects_before, states_before
    world, filters = three_filters(api)
    run = _panel_open(world, monkeypatch)
    world.cross["filtermate_module:m1"] = ([step_on(350, "tab Panel", "roads")], [])
    for suffix in (".adapters.public_api", ".adapters.public_api.operations"):
        sys.modules[_PKG + suffix].__dict__.setdefault("layer_kind",
                                                       lambda layer: types.SimpleNamespace(value="vector"))
    namespace = _functions("ui/controllers/history_controller.py", "HistoryController", ("go_back_selected",),
                           extra=("_short",), QgsProject=MagicMock(), states_before=states_before,
                           effects_before=effects_before, label_of=label_of, LABEL_LENGTH=40,
                           _agent_tr=lambda text: text, left_as_is=left_as_is, __package__=f"{_PKG}.ui.controllers")
    items = world.history.read()
    world.history.panel = types.SimpleNamespace(items=items)
    world.history._selected = lambda: next(item for item in items if item.key == "filtermate_module:m1")
    go_back = types.MethodType(namespace["go_back_selected"], world.history)
    assert go_back() is None and not run.called
    assert world.messages[-1] == ("warning", "Undo refused: tab Panel changed Roads, set back since by the go-back "
                                             "to before: F1. Undo the go-back first.")
    world.history._selected = lambda: next(item for item in items if item.label == "F2")
    world.history.close_panel = lambda: None
    assert go_back() == (["Roads"], [])
    assert api.backs[-1][2:] == ("Back to before: F2", "F2")
    api.left = ["Towns"]
    assert go_back() == (["Roads"], ["Towns"])
    assert world.messages[-1] == ("warning", "Back to before: F2 Left (None): Towns.")


def test_undo_and_redo_without_the_chat_say_what_they_left(api):
    """From the action bar and from the history panel, in the words of the chat: which way, for how to try again."""
    world, _filters = three_filters(api, chat=False)
    api.left = ["Towns"]
    assert took_back(world, api) is True
    assert world.messages[-1][1].endswith("Restored: Roads. Left (True): Towns.")
    world.history._own_focus = lambda: UndoFocus()
    assert took_back(world, api, undo=False) is True
    assert world.messages[-1][1].endswith("Applied again: Roads. Left (False): Towns.")
    namespace = _functions("ui/controllers/history_controller.py", "HistoryController", ("undo_latest_agent",),
                           _agent_tr=lambda text: text, left_as_is=left_as_is, __package__=f"{_PKG}.ui.controllers")
    assert types.MethodType(namespace["undo_latest_agent"], world.history)() is True
    assert world.messages[-1] == ("warning", "Restored: Roads. Left (True): Towns.")


@pytest.mark.parametrize("whole", [True, False])
def test_undo_of_the_history_panel_with_agent_folded_says_what_the_chat_did_in_the_bar(api, whole):
    """The status line of AGENT is folded: from the history panel, the click seemed to do nothing (30/12/2026). Not
    after the words of the step the buttons take next: this Undo takes the one of the agent."""
    world, _filters = three_filters(api)
    panel = world.chat.panel = types.SimpleNamespace(set_status=lambda _text, _error=False: None)

    def undone():
        panel.set_status("Restored: Roads.")
        return whole
    world.chat._on_undo = undone
    namespace = _functions("ui/controllers/history_controller.py", "HistoryController", ("undo_latest_agent",),
                           _agent_tr=lambda text: text, left_as_is=left_as_is, __package__=f"{_PKG}.ui.controllers")
    assert types.MethodType(namespace["undo_latest_agent"], world.history)() is True
    assert world.messages == [("success" if whole else "warning", "Restored: Roads.")] and world.changed == 1


@pytest.mark.parametrize("chat", [True, False])
def test_redo_puts_back_first_what_undo_took_last(api, chat):
    """Rule 3, a mirror: Undo takes the go-back, then the third filter (FILTERING open); Redo puts the third filter
    back first, then the go-back, then the filters of the dock have the hand."""
    world, filters = three_filters(api, chat=chat)
    back = api.undo[-1]
    assert took_back(world, api) is True  # the go-back
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(filters[-1],), undo_left=3)
    assert took_back(world, api) is False  # the third filter: the dock takes it
    assert world.dock._controller_integration.delegate_point_cloud_task.called
    world.vector_redo.append(world.vector.pop())  # what the dock did
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(filters[1],), redo=(filters[-1],), undo_left=2,
                                                 redo_left=1)
    focus = world.history.focus()
    assert focus.history_of(False) == KIND_VECTOR and focus.redo == (filters[-1],) and focus.refused == ("", "")
    assert took_back(world, api, undo=False) is False  # the third filter again, from the dock
    world.vector.append(world.vector_redo.pop())
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(filters[-1],), undo_left=3)
    focus = world.history.focus()
    assert focus.history_of(False) == KIND_AGENT and focus.redo == (back,)
    assert took_back(world, api, undo=False) is True and api.undo == [back]


# --- review of H7 (2026-12-10): no dead end, the layers a go-back really changed, keys that last ---------------------

@pytest.mark.parametrize("chat", [True, False])
def test_a_turn_over_the_go_back_is_undone_before_the_step_it_froze(api, chat):
    """An ordinary turn of the agent over the go-back, FILTERING open: the third filter is refused, and Undo takes
    the turn instead of nothing (the rules of the turns: it is the newest change). Without the chat no turn is taken
    out of the focus of the agent (``agent_turn_may_follow``): the refusal names the turn to undo first, and where.
    Undone, the go-back is first."""
    world, _filters = three_filters(api, chat=chat)
    back = api.undo[-1]
    later = turn(500, "turn")
    api.undo.append(later)
    focus = world.history.focus()
    assert focus.first == (False, False)
    if chat:
        assert focus.history_of(True) == KIND_AGENT and focus.undo == (later,) and focus.refused == ("", "")
        assert took_back(world, api) is True and api.redo == [later]
    else:
        assert focus.undo == () and focus.refused[0] == (
            "Undo refused: F3 changed Roads, set back since by the go-back to before: F1. Undo first: turn, in the "
            "history of the project (right-click on Undo).")
        api.redo.append(api.undo.pop())  # the turn undone from the agent
    focus = world.history.focus()
    assert focus.undo == (back,) and focus.first == (True, False)


def test_from_a_panel_the_refusal_names_the_turn_over_the_go_back(api, monkeypatch):
    """A custom panel open, its step older than the go-back on roads, a turn of the agent over the go-back: the panel
    takes no turn; the refusal says to undo that turn first, from the history of the project (its Undo reaches the
    last step of the agent from any section)."""
    world, _filters = three_filters(api, tab=3, own=UndoFocus())
    _panel_open(world, monkeypatch)
    world.cross["filtermate_module:m1"] = ([step_on(350, "tab Panel", "roads")], [])
    api.undo.append(turn(500, "turn"))
    assert world.history.focus().refused[0] == (
        "Undo refused: tab Panel changed Roads, set back since by the go-back to before: F1. Undo first: turn, in the "
        "history of the project (right-click on Undo).")


def test_a_go_back_that_changed_no_layer_gives_way_to_the_next_change(api):
    """Back before a step that only changed the layer tree: Undo takes it first until any other change is made, on
    whatever layer; a step older than it is never refused (no layer of it was set back)."""
    world, filters = three_filters(api)
    back = api.undo[-1]
    back.changes, back.effects = (), (("tree", "", "after", "before"),)
    assert world.history.focus().undo == (back,)
    towns = filter_on(500, "T", "towns")
    world.vector.append(towns)
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(towns,), undo_left=4)
    focus = world.history.focus()
    assert focus.history_of(True) == KIND_VECTOR and focus.undo == (towns,) and focus.first == (False, False)
    world.vector.pop()
    world.cross["filtermate_module:m1"] = ([step_on(500, "after", "towns")], [])
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(filters[-1],), undo_left=3)
    focus = world.history.focus()
    assert focus.undo == (filters[-1],) and focus.refused == ("", "")


@pytest.mark.parametrize("seconds, first", [(480, True), (520, False)])
def test_what_a_turn_recorded_through_the_api_is_that_turns(api, seconds, first):
    """A turn of the agent after the go-back filtered roads through the API (a vector source: recorded apart, and
    left there once the turn is undone): undone, the turn set it back, and the go-back is first again. A change the
    API recorded out of any turn (the bubble of Unfilter) ends its place."""
    world, _filters = three_filters(api)
    back = api.undo[-1]
    later = turn(500, "turn")
    later.started = 450
    api.redo.append(later)
    world.elsewhere.append(step_on(seconds, "cross filter", "roads"))
    focus = world.history.focus()
    assert focus.first[0] is first and focus.undo == (back,)


@pytest.mark.parametrize("parts, refused", [(frozenset({"towns"}), False), (frozenset({"roads"}), True),
                                            (frozenset(), True)])
def test_a_part_of_a_filter_is_refused_on_the_layers_it_restores(api, parts, refused):
    """Without layers to filter, Undo of a filter of roads and towns restores the part of the current layer alone:
    with towns current, a go-back on roads (no longer first) does not freeze it."""
    world, _filters = three_filters(api)
    world.cross["filtermate_module:m1"] = ([step_on(500, "after", "roads")], [])  # the go-back no longer first
    both = filter_on(300, "F3")
    both.layer_ids, both.previous_filters = ("roads", "towns"), (("roads", ""), ("towns", ""))
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(both,), undo_left=1, parts=(parts, frozenset()))
    focus = world.history.focus()
    assert bool(focus.refused[0]) is refused and (focus.undo == ()) is refused
    if refused:
        assert focus.refused[0].startswith("Undo refused: F3 changed Roads,")


@pytest.mark.parametrize("chat", [True, False])
@pytest.mark.parametrize("seconds", [300, 500])
def test_redo_puts_back_first_what_undo_took_last_on_another_layer(api, chat, seconds):
    """The go-back on roads, a filter of the dock on towns before it or after it (first all the same: another
    layer): Undo takes the go-back, then the filter; Redo puts the filter back first, then the go-back."""
    towns = filter_on(seconds, "T", "towns")
    api.undo, api.redo = [gone_back(400)], []
    back = api.undo[-1]
    world = World(api, tab=0, vector=[towns], own=UndoFocus(KIND_VECTOR, undo=(towns,), undo_left=1))
    if not chat:
        world.dock._agent_chat = None
    assert took_back(world, api) is True and api.redo == [back]
    assert took_back(world, api) is False  # the filter on towns: the dock takes it
    world.vector_redo.append(world.vector.pop())
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, redo=(towns,), redo_left=1)
    focus = world.history.focus()
    assert focus.history_of(False) == KIND_VECTOR and focus.redo == (towns,)
    assert took_back(world, api, undo=False) is False
    world.vector.append(world.vector_redo.pop())
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(towns,), undo_left=1)
    focus = world.history.focus()
    assert focus.history_of(False) == KIND_AGENT and focus.redo == (back,) and focus.first[1]
    assert took_back(world, api, undo=False) is True and api.undo == [back]


@pytest.mark.parametrize("held", [False, True])
def test_with_agent_open_the_tooltip_says_the_go_back_comes_first_only_when_it_does(api, held):
    """AGENT open, the go-back on top of its history: Undo takes it either way; once a filter of roads made after it
    holds it, it is one of the steps of the agent, and the tooltip no longer says it comes first."""
    tips = _tips()
    world, _filters = three_filters(api, open_above="agent", tab=-1)
    if held:
        world.vector.append(filter_on(500, "F4"))
    shown = []
    button = types.SimpleNamespace(setToolTip=shown.append)
    world.dock.pushButton_action_undo_filter, world.dock.pushButton_action_redo_filter = button, button
    namespace = _functions("ui/controllers/history_controller.py", "HistoryController", ("_show_tips",),
                           UndoFocus=UndoFocus, KIND_AGENT=KIND_AGENT, UNDO_BUTTON="pushButton_action_undo_filter",
                           REDO_BUTTON="pushButton_action_redo_filter", button_tip=tips.button_tip,
                           label_of=label_of, went_back=went_back, of_panels=of_panels, together=together,
                           of_unfilter=of_unfilter, keys_said=keys_said, UNDO_KEYS=UNDO_KEYS, REDO_KEYS=REDO_KEYS,
                           labelled=labelled)
    focus = world.history.focus()
    assert focus.undo == (api.undo[-1],)
    namespace["_show_tips"](world.history, focus)
    tip = shown[0].split("\n")
    assert tip[0] == "Undo the go-back to before: F1 (Ctrl+Z)"
    assert (tip[1] == "A go-back comes first, whatever section is open.") is not held
    assert (tip[1] == "History: turns of the agent") is held


@pytest.mark.parametrize("flag", ["", "_initializing_project", "_loading_new_project", "widgets"])
def test_the_go_back_is_not_taken_first_while_a_project_is_set_up(api, flag):
    """The guards of launchTaskEvent: no history read while the dock or a project is being set up."""
    world, _filters = three_filters(api)
    take_first = MagicMock(return_value=True)
    world.history.take_first = take_first
    world.dock.app = types.SimpleNamespace(_initializing_project=flag == "_initializing_project",
                                           _loading_new_project=flag == "_loading_new_project")
    world.dock.widgets_initialized = flag != "widgets"
    assert world.dock._history_takes_first("undo") is (flag == "")
    assert take_first.called is (flag == "")
    assert world.dock._history_takes_first("filter") is False


# --- second review of H7 (2026-12-10): no hint that leads nowhere -------------------------------------------------

BUBBLE_REFUSAL = ("Undo refused: {} changed Roads, set back since by the go-back to before: F1. Undo first: Back to "
                  "before: F1, in the history of the project (right-click on Undo).")


@pytest.mark.parametrize("where", ["no chat", "filtering apart", "agent apart", "panel"])
def test_what_the_api_recorded_over_the_go_back_points_to_the_history_panel(api, monkeypatch, where):
    """The Unfilter of the bubble on roads after the go-back (recorded by the API, which the dock does not undo): the
    go-back is no longer first, and the action bar does not reach it from here. The refusal names the way that does:
    Undo of the history panel (``undo_latest_agent``); once it is undone, the step is no longer refused."""
    panel = where == "panel"
    world, filters = three_filters(api, chat=where != "no chat", apart={"filtering apart": ("filtering",),
                                                                        "agent apart": ("agent",)}.get(where, ()),
                                   **({"tab": 3, "own": UndoFocus()} if panel else {}))
    if panel:
        _panel_open(world, monkeypatch)
        world.cross["filtermate_module:m1"] = ([step_on(350, "tab Panel", "roads")], [])
    world.elsewhere.append(step_on(500, "Unfilter", "roads"))
    focus = world.history.focus()
    label = "tab Panel" if panel else "F3"
    assert focus.undo == () and focus.refused[0] == BUBBLE_REFUSAL.format(label)
    assert took_back(world, api) is False and world.messages[-1] == ("warning", BUBBLE_REFUSAL.format(label))
    namespace = _functions("ui/controllers/history_controller.py", "HistoryController", ("undo_latest_agent",),
                           _agent_tr=lambda text: text, left_as_is=left_as_is, __package__=f"{_PKG}.ui.controllers")
    world.dock._agent_chat = None  # its Undo without the chat: through the history of the agent
    assert types.MethodType(namespace["undo_latest_agent"], world.history)() is True and not api.undo
    focus = world.history.focus()
    assert focus.refused == ("", "") and len(focus.undo) == 1


def test_a_step_undone_before_the_go_back_is_said_lost_for_redo_not_sent_round(api):
    """F3 undone, then back to before F1: Redo of F3 is refused, and says it cannot be redone while the go-back stands.
    "Undo the go-back first" led round: the go-back undone, Redo puts it back first (F3 was undone before it was),
    and refuses F3 again."""
    filters = [filter_on(100 * (rank + 1), label) for rank, label in enumerate(THREE)]
    api.undo, api.redo = [gone_back(400)], []
    world = World(api, vector=filters[:2], tab=0)
    world.vector_redo = [filters[2]]
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(world.vector[-1],), redo=(world.vector_redo[-1],),
                                                 undo_left=2, redo_left=1)
    lost = ("Redo refused: F3 changed Roads, set back since by the go-back to before: F1. It cannot be redone while "
            "the go-back stands.")
    assert world.history.focus().refused[1] == lost
    assert took_back(world, api) is True  # the go-back undone all the same
    assert world.history.focus().redo == (api.redo[-1],)  # Redo puts it back first
    assert took_back(world, api, undo=False) is True
    assert world.history.focus().refused[1] == lost


def test_the_count_of_steps_stops_at_the_first_step_a_go_back_freezes(api):
    """A filter of towns after the go-back, over the three filters of roads it froze (no longer first: a step of a
    panel on roads after it): Undo takes the filter of towns, one step, not four."""
    world, filters = three_filters(api)
    world.cross["filtermate_module:m1"] = ([step_on(500, "after", "roads")], [])
    towns = filter_on(450, "T", "towns")
    world.vector.append(towns)
    world.history._own_focus = lambda: UndoFocus(KIND_VECTOR, undo=(towns,), undo_left=4)
    focus = world.history.focus()
    assert focus.undo == (towns,) and focus.undo_left == 1


def test_a_task_under_way_is_said_before_the_refusal(api):
    world, _filters = three_filters(api)
    world.cross["filtermate_module:m1"] = ([step_on(500, "after", "roads")], [])
    world.history._busy = lambda: "A filter is running."
    assert took_back(world, api) is False and world.messages[-1] == ("warning", "A filter is running.")


# --- AGENT open over custom panels (the row of tabs): both are in view, one history ------------------------------

def step(number):
    return types.SimpleNamespace(op_id=number, timestamp=number, changes=(), description=f"step {number}", steps=(),
                                 effects=())


@pytest.fixture
def over_panels(api):
    """``focus(undo, redo, agent_undo, agent_redo)``: what Undo and Redo take, AGENT open over a duo of panels."""
    with_agent = _functions("ui/controllers/history_controller.py", "HistoryController", ("_with_agent_in_view",),
                            UndoFocus=UndoFocus, KIND_AGENT=KIND_AGENT, replace=replace,
                            made_at=made_at)["_with_agent_in_view"]

    def focus(undo=(), redo=(), agent_undo=(), agent_redo=()):
        own = UndoFocus(KIND_VECTOR, tuple(map(step, undo)), tuple(map(step, redo)), len(undo), len(redo), "A · B")
        agent = UndoFocus(KIND_AGENT, tuple(map(step, agent_undo)), tuple(map(step, agent_redo)), len(agent_undo),
                          len(agent_redo))
        found = with_agent(types.SimpleNamespace(_agent_focus=lambda: agent), own)
        return ((found.history_of(True), [operation.op_id for operation in found.undo]),
                (found.history_of(False), [operation.op_id for operation in found.redo]))
    return focus


@pytest.mark.parametrize("steps, undo, redo", [
    (dict(undo=(4, 5), agent_undo=(3,)), (KIND_VECTOR, [4, 5]), (KIND_VECTOR, [])),
    (dict(undo=(4, 5), agent_undo=(6,)), (KIND_AGENT, [6]), (KIND_VECTOR, [])),
    (dict(agent_undo=(6,)), (KIND_AGENT, [6]), (KIND_VECTOR, [])),
    (dict(undo=(4,)), (KIND_VECTOR, [4]), (KIND_VECTOR, [])),
    (dict(undo=(4,), redo=(5,), agent_redo=(6,)), (KIND_VECTOR, [4]), (KIND_VECTOR, [5])),
    (dict(undo=(4,), redo=(6,), agent_redo=(5,)), (KIND_VECTOR, [4]), (KIND_AGENT, [5])),
    (dict(undo=(4,), agent_redo=(5,)), (KIND_VECTOR, [4]), (KIND_AGENT, [5])),
    (dict(undo=(6,), agent_redo=(5,)), (KIND_VECTOR, [6]), (KIND_VECTOR, [])),
])
def test_under_the_agent_undo_takes_the_newest_change_and_redo_the_first_one_undone(over_panels, steps, undo, redo):
    assert over_panels(**steps) == (undo, redo)


@pytest.mark.parametrize("turn_at, taken", [(500, KIND_VECTOR), (700, KIND_AGENT)])
def test_under_the_agent_a_filter_of_the_dock_has_no_op_id_and_is_ordered_by_its_time(api, turn_at, taken):
    """2026-12-18: the steps AGENT stands over hold the filters of the dock too (one history), whose entries have no
    ``op_id``: ``max(operation.op_id ...)`` raised at every refresh, and the click went to the panels."""
    with_agent = _functions("ui/controllers/history_controller.py", "HistoryController", ("_with_agent_in_view",),
                            UndoFocus=UndoFocus, KIND_AGENT=KIND_AGENT, replace=replace,
                            made_at=made_at)["_with_agent_in_view"]
    made, undone = filter_on(600, "D"), filter_on(650, "D2")
    own = UndoFocus(KIND_VECTOR, (made,), (undone,), 1, 1)
    agent = UndoFocus(KIND_AGENT, (turn(turn_at, "turn"),), (), 1, 0)
    found = with_agent(types.SimpleNamespace(_agent_focus=lambda: agent), own)
    assert found.history_of(True) == taken and found.undo == (agent.undo if taken == KIND_AGENT else (made,))
    assert found.history_of(False) == KIND_VECTOR and found.redo == (undone,)


# --- one history for the panels, the filters of the dock and Unfilter: what Redo lost ----------------------------

PANEL = PANEL_KEY_PREFIX + "m1"


def _one_history(api, monkeypatch, panel):
    """The filters of the dock read by the controller itself (the layer roads), a custom panel beside them: open
    (``panel``), it owns the bar; else FILTERING is open. The steps of the panel leave out what Redo lost, as
    ``DuoActions._stacks`` does."""
    world = World(api, tab=3 if panel else 0, read_dock=True)
    _panel_open(world, monkeypatch)

    def steps(anywhere=False):
        undo, redo = world.cross[PANEL]
        lost = world.history.redo_lost()
        redo = [operation for operation in redo if step_key(operation) not in lost]
        return tuple(undo[-1:]), tuple(redo[-1:]), len(undo), len(redo), "Panel"
    world.dock._fm_modules.steps = steps
    world.dock._fm_modules.owns_actions = lambda: panel
    return world


def _undo(world, step):
    """``step`` undone by its own history: off its stack of steps applied, the next one to redo."""
    for done, undone in ((world.vector, world.vector_redo), world.cross[PANEL],
                         (world.api.unfiltered, world.api.unfiltered_redo)):
        if step in done:
            done.remove(step)
            undone.append(step)
            return
    raise AssertionError("not applied")


@pytest.mark.parametrize("panel", [True, False])
def test_a_step_of_a_panel_undone_before_a_filter_of_the_dock_is_lost_whatever_section_is_open(api, monkeypatch,
                                                                                               panel):
    """2026-12-18: from a panel Redo offered the step of the panel undone before the filter of the dock, from
    FILTERING nothing (the rule looked at one side only). Case A: the filter undone in its turn, Redo puts it back,
    and not the step lost before it."""
    world = _one_history(api, monkeypatch, panel)
    lost = step_on(100, "P", "roads")
    world.cross[PANEL][1].append(lost)
    assert world.history.focus().redo == (lost,)
    made = filter_on(200, "D")
    world.vector.append(made)
    focus = world.history.focus()
    assert focus.undo == (made,) and focus.redo == () and focus.redo_left == 0
    assert world.history.walks() == ((KIND_VECTOR, True), (KIND_VECTOR, False))
    _undo(world, made)
    focus = world.history.focus()
    assert focus.undo == () and focus.redo == (made,) and focus.redo_left == 1


@pytest.mark.parametrize("panel", [True, False])
def test_two_steps_undone_one_after_the_other_are_redone_the_other_way_round(api, monkeypatch, panel):
    """Case B: a step of a panel then a filter of the dock, both undone (the filter first): Redo takes the step of the
    panel, then the filter. Nothing is lost: no step was made since."""
    world = _one_history(api, monkeypatch, panel)
    first, second = step_on(100, "P", "roads"), filter_on(200, "D")
    world.cross[PANEL][0].append(first)
    world.vector.append(second)
    focus = world.history.focus()
    assert focus.undo == (second,) and focus.undo_left == 2
    _undo(world, second)
    focus = world.history.focus()
    assert focus.undo == (first,) and focus.redo == (second,)
    _undo(world, first)
    focus = world.history.focus()
    assert focus.undo == () and focus.redo == (first,) and focus.redo_left == 2
    assert world.history.walks()[1] == ("panels", True)


@pytest.mark.parametrize("panel", [True, False])
def test_a_filter_of_the_dock_undone_before_a_step_of_a_panel_is_lost_and_a_click_says_so(api, monkeypatch, panel):
    """From FILTERING, Redo offered the filter of the dock undone before the step of the panel: out of date. The
    button is off (``show_panel_steps_state``); Ctrl+Y says there is nothing, and the dock redoes nothing."""
    world = _one_history(api, monkeypatch, panel)
    lost = filter_on(200, "D")
    world.vector_redo.append(lost)
    assert world.history.focus().redo == (lost,) and world.history._dock_redoes_lost() is False
    made = step_on(300, "P2", "roads")
    world.cross[PANEL][0].append(made)
    focus = world.history.focus()
    assert focus.undo == (made,) and focus.redo == () and focus.redo_left == 0
    assert world.history._dock_redoes_lost() is True
    world.dock._controller_integration.reset_mock()
    world.dock.launchTaskEvent(None, "redo")
    assert world.messages[-1] == ("warning", "Nothing to redo.")
    assert not world.dock._controller_integration.delegate_point_cloud_task.called
    assert not world.dock._fm_modules.act.called


@pytest.mark.parametrize("panel", [True, False])
def test_a_click_on_unfilter_takes_redo_from_the_panels_and_from_the_dock(api, monkeypatch, panel):
    """A click on Unfilter is a step made: what waited to be redone, in a panel or in the dock, is lost; undone in its
    turn, it alone is put back."""
    world = _one_history(api, monkeypatch, panel)
    step, entered = step_on(100, "P", "roads"), filter_on(150, "D")
    world.cross[PANEL][1].append(step)
    world.vector_redo.append(entered)
    focus = world.history.focus()
    assert focus.redo == (step,) and focus.redo_left == 2  # the oldest one first
    click = _unfilter_on(300)
    api.unfiltered = [click]
    focus = world.history.focus()
    assert focus.undo == (click,) and focus.redo == () and focus.redo_left == 0
    _undo(world, click)
    focus = world.history.focus()
    assert focus.redo == (click,) and focus.redo_left == 1 and world.history.walks()[1] == ("unfilter", True)


def test_agent_open_over_a_panel_the_newest_of_a_filter_of_the_dock_and_a_turn_is_taken(api, monkeypatch):
    """AGENT open over a custom panel: the filter of the dock, newer than the turn, is what Undo takes (it raised,
    the entry having no ``op_id``); a turn newer than it is."""
    world = _one_history(api, monkeypatch, True)
    world.dock._fm_modules.under_agent = lambda: True
    made = filter_on(200, "D")
    world.vector.append(made)
    api.undo = [turn(150, "turn")]
    focus = world.history.focus()
    assert focus.history_of(True) == KIND_VECTOR and focus.undo == (made,)
    api.undo = [turn(250, "turn")]
    focus = world.history.focus()
    assert focus.history_of(True) == KIND_AGENT and tuple(focus.undo) == (api.undo[-1],)


# --- what each view walks; a click on Unfilter that panels took a part of ---------------------------------------

@pytest.mark.parametrize("panel", [True, False])
def test_an_operation_on_a_raster_takes_nothing_from_redo_of_the_vector_filters(api, monkeypatch, panel):
    """2026-12-18 (review): every raster and point cloud source was read as one history with the vector filters, though
    the buttons walk the current source only: a filter of a raster took Redo from a vector filter undone before it."""
    world = _one_history(api, monkeypatch, panel)
    undone = filter_on(200, "D")
    world.vector_redo.append(undone)
    assert world.history.focus().redo == (undone,)
    world.cross["dem"] = ([step_on(300, "R", "dem", key="dem")], [])  # not walked from the vector layer
    focus = world.history.focus()
    assert focus.redo == (undone,) and focus.redo_left == 1 and world.history._dock_redoes_lost() is False
    world.cross[PANEL][0].append(step_on(400, "P2", "roads"))  # a step of a panel is walked from everywhere
    assert world.history.focus().redo == () and world.history._dock_redoes_lost() is True


@pytest.mark.parametrize("panel", [True, False])
def test_an_operation_on_a_raster_that_filters_the_vector_layer_takes_redo_of_its_filter(api, monkeypatch, panel):
    """2026-12-18 (second review): an operation of a raster filters its vector targets too. Redo of the filter of
    roads undone before it would write over what it left there: lost, though the raster is not walked from here."""
    world = _one_history(api, monkeypatch, panel)
    undone = filter_on(200, "D")
    world.vector_redo.append(undone)
    assert world.history.focus().redo == (undone,)
    world.cross["dem"] = ([step_on(300, "R", "roads", key="dem")], [])
    focus = world.history.focus()
    assert focus.redo == () and focus.redo_left == 0 and world.history._dock_redoes_lost() is True


def test_a_raster_as_the_current_source_walks_its_own_operations_with_the_panels(api, monkeypatch):
    """The other way round: with the raster current, its operations are what the vector filters are elsewhere. A
    step of a panel undone before one of them is lost there, and there only."""
    world = _one_history(api, monkeypatch, True)
    lost = step_on(100, "P", "roads")
    world.cross[PANEL][1].append(lost)
    assert world.history.redo_lost() == frozenset()
    world.cross["dem"] = ([step_on(300, "R", "dem", key="dem")], [])
    assert world.history.redo_lost() == frozenset()  # the vector layer is current: the raster is not walked
    world.history._view = lambda: "dem"
    assert world.history.redo_lost() == {step_key(lost)}
    world.history._view = lambda: None  # a source that went: what is walked from everywhere only
    assert world.history.redo_lost() == frozenset()


def _click_with_a_panel(world, api):
    """A click on Unfilter in the menu, two layers: the panel gave back Roads, the button cleared Towns. The panels
    know both as one click (``DuoActions.together_since``)."""
    held, click = step_on(100, "Places: Unfilter Roads", "roads"), _unfilter_on(101, "Unfilter: Towns", "towns")
    world.cross[PANEL][0].append(held)
    api.unfiltered = [click]
    modules, asked = world.dock._fm_modules, []

    def take_with(key, op_id, undo):
        asked.append((key, op_id, undo))
        done, undone = world.cross[PANEL]
        (undone if undo else done).append((done if undo else undone).pop())
        return [(held.op_id, held.description)]
    modules.take_with = take_with
    modules.ready_with = lambda key, op_id: True
    modules.joined = lambda key: tuple({click.op_id} if held in stack else set() for stack in world.cross[PANEL])
    modules.said_with = lambda key, op_id, undo: (
        [held.description] if op_id == click.op_id and held in world.cross[PANEL][not undo] else [])
    modules.click_of = lambda key, op_ids: click.op_id if held.op_id in op_ids else None
    return held, click, asked


def test_a_click_on_unfilter_that_a_panel_took_a_part_of_is_one_step_of_undo(api, monkeypatch):
    """2026-12-18 (review): several layers chosen in the menu of Unfilter, one of them held by a panel: two steps of
    Undo. One click, one step: Undo takes the click first, the newest, and the step of the panel follows."""
    world = _one_history(api, monkeypatch, True)
    held, click, asked = _click_with_a_panel(world, api)
    focus = world.history.focus()
    assert focus.undo == (click,) and focus.undo_left == 1  # counted once, with the step of the panel
    world.dock.launchTaskEvent(None, "undo")
    assert asked == [(UNFILTER_KEY, click.op_id, True)]
    assert api.unfiltered == [] and world.cross[PANEL] == ([], [held])
    assert world.messages[-1] == ("success", "Undone: Places: Unfilter Roads · Unfilter: Towns")
    focus = world.history.focus()
    assert focus.redo == (held,) and focus.redo_left == 1 and world.history.walks()[1] == ("panels", True)


def test_redo_of_the_step_of_the_panel_brings_the_click_on_unfilter_made_with_it(api, monkeypatch):
    """Redo takes the oldest step undone, the one of the panel (``DuoActions.act``), which asks for the click that
    was made with it: said together, and only when it is the next one of its history."""
    world = _one_history(api, monkeypatch, True)
    click = _unfilter_on(101, "Unfilter: Towns", "towns")
    api.unfiltered_redo = [click]
    assert world.history.take_unfilter_of(999, False) is False and api.unfiltered == []  # the click of other steps
    assert world.history.take_unfilter_of(click.op_id, True) is False  # undone already: nothing to undo
    assert world.history.take_unfilter_of(click.op_id, False, ("Places: Unfilter Roads",)) is True
    assert api.unfiltered == [click]
    assert world.messages[-1] == ("success", "Done again: Places: Unfilter Roads · Unfilter: Towns")


def test_the_click_on_unfilter_lost_for_redo_does_not_follow_the_panels(api, monkeypatch):
    world = _one_history(api, monkeypatch, True)
    click = _unfilter_on(101, "Unfilter: Towns", "towns")
    api.unfiltered_redo = [click]
    world.history.redo_lost()  # seen undone
    world.vector.append(filter_on(300, "D"))  # a filter made since
    assert world.history.take_unfilter_of(click.op_id, False) is False and api.unfiltered == []


def test_undo_of_the_click_waits_for_the_panel_that_took_a_part_of_it(api, monkeypatch):
    """A panel of the click at work: nothing is undone, half a click would be (``DuoActions.ready_with`` says why)."""
    world = _one_history(api, monkeypatch, True)
    held, click, asked = _click_with_a_panel(world, api)
    world.dock._fm_modules.ready_with = lambda key, op_id: False
    world.dock.launchTaskEvent(None, "undo")
    assert api.unfiltered == [click] and world.cross[PANEL] == ([held], []) and asked == []


def test_a_step_undone_is_marked_whatever_section_is_open(api, monkeypatch):
    """2026-12-18 (review): AGENT open, or EXPORTING, nothing read the stacks: a step undone then, and a filter made
    before FILTERING showed again, left Redo with the step. Any ask of the bar marks it."""
    world = _one_history(api, monkeypatch, False)
    filtering, world.history._own_focus = world.history._own_focus, lambda: UndoFocus()  # EXPORTING: nothing walked
    lost = step_on(100, "P", "roads")
    world.cross[PANEL][1].append(lost)  # undone from the banner of the panels window
    assert world.history.focus().redo == ()
    world.vector.append(filter_on(300, "D"))
    world.history._own_focus = filtering
    focus = world.history.focus()
    assert focus.redo == () and step_key(lost) in world.history.redo_lost()


def test_the_tooltips_say_the_whole_click_on_unfilter_a_panel_took_a_part_of(api, monkeypatch):
    """One click, one step, one tooltip: Undo enters by the click of the button and Redo by the step of the panel,
    and each named its own half only."""
    world = _one_history(api, monkeypatch, True)
    held, click, _asked = _click_with_a_panel(world, api)
    shown = []
    button = types.SimpleNamespace(setToolTip=shown.append)
    world.dock.pushButton_action_undo_filter, world.dock.pushButton_action_redo_filter = button, button
    show = _functions("ui/controllers/history_controller.py", "HistoryController", ("_show_tips",),
                      UndoFocus=UndoFocus, KIND_AGENT=KIND_AGENT, UNDO_BUTTON="pushButton_action_undo_filter",
                      REDO_BUTTON="pushButton_action_redo_filter", button_tip=_tips().button_tip, label_of=label_of,
                      went_back=went_back, of_panels=of_panels, together=together,
                      of_unfilter=of_unfilter, keys_said=keys_said, UNDO_KEYS=UNDO_KEYS, REDO_KEYS=REDO_KEYS,
                           labelled=labelled)["_show_tips"]
    show(world.history, world.history.focus())
    assert shown[0].split("\n")[0] == "Undo: Places: Unfilter Roads · Unfilter: Towns (Ctrl+Z)"
    said_with, world.dock._fm_modules.said_with = world.dock._fm_modules.said_with, MagicMock(side_effect=RuntimeError)
    del shown[:]
    show(world.history, world.history.focus())
    assert shown[0].split("\n")[0] == "Undo: Unfilter: Towns (Ctrl+Z)"  # a help: the click says its own words
    world.dock._fm_modules.said_with = said_with
    world.dock.launchTaskEvent(None, "undo")
    api.unfiltered_redo = [click]
    del shown[:]
    focus = world.history.focus()
    assert focus.redo == (held,)
    show(world.history, focus)
    assert shown[1].split("\n")[0] == "Redo: Places: Unfilter Roads · Unfilter: Towns (Ctrl+Y)"
    world.vector.append(filter_on(300, "D"))  # a filter made since: Redo lost the step of the panel and the click
    del shown[:]
    show(world.history, world.history.focus())
    assert shown[1].split("\n")[0] == "Nothing to redo."
