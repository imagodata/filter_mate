# -*- coding: utf-8 -*-
"""
AgentChatController across the life of a request: settings, another project, recipes, Stop, shutdown.

The controller is loaded by path under a private package: the pure modules of ``core`` are the real ones (the
conversation engine and its session included), ``bounded_http`` is the real one, and everything that needs QGIS or
Qt (panel, settings store, turn checkpoint) is a stand-in.
"""
import importlib
import importlib.util
import json
import pathlib
import sqlite3
import subprocess
import sys
import time
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_chat_lifecycle_test"


class _Stub(types.ModuleType):
    """A module whose names not set are mocks."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = MagicMock(name=f"{self.__name__}.{name}")
        setattr(self, name, value)
        return value


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        if slot not in self.slots:
            raise TypeError("not connected")
        self.slots.remove(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class FakeProject:
    def __init__(self):
        self.cleared, self.readProject, self.fileNameChanged = FakeSignal(), FakeSignal(), FakeSignal()
        self.layersAdded, self.layersRemoved = FakeSignal(), FakeSignal()  # followed for the live recipes
        self.layers = {}

    def fileName(self):
        return ""

    def mapLayers(self):
        return dict(self.layers)

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)

    def mapLayersByName(self, name):
        return [layer for layer in self.layers.values() if getattr(layer, "name", lambda: "")() == name]


class FakeQgsProject:
    project = None

    @classmethod
    def instance(cls):
        return cls.project


class QObject:
    def __init__(self, parent=None):
        pass


class FakeCheckpoint:
    """The undo point of a turn: what was committed, and whether it was discarded."""

    def pending_edit_commits(self):
        return ()

    def __init__(self):
        self.label, self.describe, self.on_open, self.recorded = "", None, None, None
        self.open, self.committed, self.discarded = False, 0, 0

    def begin(self, call=None):
        self.open = True

    def step_of(self, call):
        return None

    def commit(self):
        if self.open:
            self.committed += 1
        self.open = False
        return ()

    def discard(self):
        self.discarded += 1
        self.open = False

    can_undo = staticmethod(lambda: True)
    can_redo = staticmethod(lambda: False)
    turns = staticmethod(lambda: [])
    applied = staticmethod(lambda: ())
    undone_ids = staticmethod(lambda: frozenset())
    busy = staticmethod(lambda: "")


class EmptyArchive:
    """An archive of the conversations that answers, and keeps nothing."""

    rewritten = True
    project = staticmethod(lambda alias="": "project")
    save = staticmethod(lambda identifier, project, transcript, **kept: project)
    adopt = staticmethod(lambda alias, project: None)
    head = get = staticmethod(lambda identifier: None)
    list = staticmethod(lambda: [])
    copies = staticmethod(lambda identifier: [])
    deleted = staticmethod(lambda identifier: False)


SETTINGS = types.SimpleNamespace(rules={}, model="m", target="https://filtermate.cloud", ready=True,
                                 has_consent=True, send_values=True, expert_python=False, custom_sources="[]",
                                 enabled_sources=[], memory=True, haiku_optimized=False, optimized_haiku=False,
                                 has_key=True)


def _module(monkeypatch, name, **attrs):
    module = _Stub(f"{_PKG}{name}")
    module.__path__ = []
    for key, value in attrs.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    parent, _, child = module.__name__.rpartition(".")
    if parent in sys.modules:
        monkeypatch.setattr(sys.modules[parent], child, module, raising=False)
    return module


def _load(monkeypatch, name, rel):
    spec = importlib.util.spec_from_file_location(f"{_PKG}.{name}", _ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


class FakeCharts:
    """The d3 charts of the chat: none drawn, no layout followed."""

    def __init__(self, is_dark, parent=None):
        self.pending = None

    def watch_layers(self):
        pass

    def unwatch_all(self):
        pass

    def forget(self):
        pass


@pytest.fixture
def ctrl_module(monkeypatch):
    for name in ("qgis.PyQt.QtCore", "qgis.PyQt.QtWidgets", "qgis.PyQt.QtNetwork"):
        monkeypatch.setitem(sys.modules, name, _Stub(name))
    qtcore = sys.modules["qgis.PyQt.QtCore"]
    qtcore.QObject = QObject
    qtcore.QCoreApplication = types.SimpleNamespace(translate=lambda context, text: text)
    FakeQgsProject.project = FakeProject()
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", FakeQgsProject, raising=False)
    # Its own for each test: that of the session keeps every panel connected to it, and 5 MB with each. With a name, or
    # the mock it is put in keeps its calls too.
    monkeypatch.setattr(sys.modules["qgis.utils"], "iface", MagicMock(name="iface"), raising=False)
    _module(monkeypatch, "")
    core = types.ModuleType(f"{_PKG}.core")
    core.__path__ = [str(_ROOT / "core")]  # pure Python: the real modules
    monkeypatch.setitem(sys.modules, core.__name__, core)
    for name in (".adapters", ".adapters.agent", ".adapters.public_api", ".adapters.qgis",
                 ".adapters.qgis.coverage_layers", ".filtermate_api", ".ui", ".ui.controllers", ".ui.widgets"):
        _module(monkeypatch, name)
    _module(monkeypatch, ".adapters.agent.settings", load_settings=lambda: SETTINGS, CLOUD_PRESET="filtermate_cloud",
            KeyStoreError=type("KeyStoreError", (Exception,), {}), sales_are_closed=lambda origin: False,
            offers_are_full=lambda origin: False, account_state=lambda values: '', output_limit=lambda values: None,
            account_units=lambda values: (None, None), models_offered=lambda values, suggested: (list(suggested), []))
    _module(monkeypatch, '.adapters.agent.conversation_store', open_store=EmptyArchive, copied=lambda key: "")
    _module(monkeypatch, '.adapters.agent.session_store', load=lambda key: "", save=lambda key, text: None)
    _module(monkeypatch, '.adapters.public_api.qgis_interface', chat_handlers=lambda schedule=None: {
        'qgis_capabilities': lambda arguments: {'available': False},
        'control_qgis': lambda arguments: {'requested': True},
    })
    store = _module(monkeypatch, ".adapters.agent.transcript_store", project_key=lambda: "key", load=lambda key: [])
    store.saved = []
    store.save = lambda key, transcript: store.saved.append((key, list(transcript)))
    _module(monkeypatch, ".adapters.agent.project_notes_store", read_notes=lambda project=None: [])
    # The notes kept from one project to the next: none, unless a test gives some (``memory.held``).
    memory = _module(monkeypatch, ".adapters.agent.memory_store", held=None, sources=([], ""), changed=[],
                     memory_path=lambda: None)
    memory.read_memory = lambda path=None: memory.held if memory.held is not None else types.SimpleNamespace(notes=())
    memory.project_sources = lambda layer_ids=None, active_id="", project=None: memory.sources
    memory.change_memory = lambda changes, path=None, today="": memory.changed.append(list(changes))
    recipes = _module(monkeypatch, ".adapters.agent.recipes_store", recipes=[])
    recipes.read_recipes = lambda project=None: list(recipes.recipes)
    _module(monkeypatch, ".adapters.agent.turn_checkpoint", TurnCheckpoint=FakeCheckpoint)
    _module(monkeypatch, ".adapters.agent.plugin_settings", settings_handlers=lambda offered=None, approve=None: {}, set_applier=lambda applier: None,
            clear_applier=lambda applier: None,
            planned=lambda arguments: [])
    protection = types.SimpleNamespace(name_of=lambda reference: None, names=lambda: [],
                                       favorite_layers=lambda favorite_id: [])
    _module(monkeypatch, ".adapters.agent.protected_layers", ProjectProtection=lambda: protection,
            read_ids=lambda: [])
    _module(monkeypatch, ".adapters.agent.mcp_connection")
    _module(monkeypatch, ".adapters.agent.qt_transport")
    _module(monkeypatch, ".filtermate_api.agent_tools", build_handlers=lambda *args, **kwargs: {})
    _module(monkeypatch, ".filtermate_api.accessors", FilterRejected=type("FilterRejected", (Exception,), {}))
    _module(monkeypatch, ".filtermate_api.accessors.main_thread", QGISBusy=type("QGISBusy", (Exception,), {}))
    _module(monkeypatch, ".filtermate_api.config", _qgis_profile_dir=lambda: '')
    _load(monkeypatch, 'filtermate_api.export_root', 'filtermate_api/export_root.py')
    _module(monkeypatch, ".filtermate_api.accessors.qgis")
    _module(monkeypatch, ".ui.controllers.agent_charts", AgentCharts=FakeCharts, file_stem=str)
    _module(monkeypatch, ".ui.controllers.agent_data", AgentDataController=MagicMock())
    _module(monkeypatch, ".ui.controllers.agent_look", LookTurn=lambda host: types.SimpleNamespace(
        busy=False, recent=(), remember=lambda pairs: None, cancel=lambda: None,
        start=lambda values, language="": False))
    _module(monkeypatch, ".ui.controllers.agent_outputs", AgentOutputsController=MagicMock())
    _module(monkeypatch, ".ui.widgets.agent_panel", ANSWER_CONVERSATION="conversation", ANSWER_NO="no",
            ANSWER_ONCE="once", AgentPanel=lambda parent: MagicMock(), level_short=str)
    bounded_http = _load(monkeypatch, "adapters.agent.bounded_http", "adapters/agent/bounded_http.py")
    # What joins a label to its text and writes the keys of a tooltip: the real module, it imports Qt alone.
    _module(monkeypatch, ".infrastructure")
    wording = _load(monkeypatch, "infrastructure.wording", "infrastructure/wording.py")
    monkeypatch.setattr(sys.modules[f"{_PKG}.infrastructure"], "wording", wording, raising=False)
    _load(monkeypatch, "ui.controllers.history_tips", "ui/controllers/history_tips.py")
    _load(monkeypatch, "ui.controllers.agent_error_texts", "ui/controllers/agent_error_texts.py")
    _module(monkeypatch, ".ui.controllers.agent_former_keys")
    _load(monkeypatch, "ui.controllers.agent_cloud_cost", "ui/controllers/agent_cloud_cost.py")
    # The words of the cards and the facts they read are the real modules: a stub package would answer a mock.
    skill_names = _load(monkeypatch, "ui.controllers.agent_skill_names", "ui/controllers/agent_skill_names.py")
    monkeypatch.setattr(sys.modules[f"{_PKG}.ui.controllers"], "agent_skill_names", skill_names, raising=False)
    card_texts = _load(monkeypatch, "ui.controllers.agent_card_texts", "ui/controllers/agent_card_texts.py")
    monkeypatch.setattr(sys.modules[f"{_PKG}.ui.controllers"], "agent_card_texts", card_texts, raising=False)
    _load(monkeypatch, "adapters.agent.account_gate", "adapters/agent/account_gate.py")  # the real one: open, off the Cloud zip
    layer_names = _load(monkeypatch, "adapters.agent.layer_names", "adapters/agent/layer_names.py")
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.agent"], "layer_names", layer_names, raising=False)
    card_facts = _load(monkeypatch, "adapters.agent.card_facts", "adapters/agent/card_facts.py")
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.agent"], "card_facts", card_facts, raising=False)
    _load(monkeypatch, "adapters.agent.call_checks", "adapters/agent/call_checks.py")
    _load(monkeypatch, "ui.controllers.setup_wizard", "ui/controllers/setup_wizard.py")
    _load(monkeypatch, "ui.controllers.welcome_tour", "ui/controllers/welcome_tour.py")
    module = _load(monkeypatch, "ui.controllers.agent_chat_controller", "ui/controllers/agent_chat_controller.py")
    module._test_bounded_http = bounded_http
    module._test_store = store
    module._test_recipes = recipes
    return module


@pytest.fixture
def dock():
    return types.SimpleNamespace(undoRedoStateRequested=FakeSignal())


@pytest.fixture
def controller(ctrl_module, dock):
    return ctrl_module.AgentChatController(lambda page: None, MagicMock(), dock, ask_user=lambda title, text: True)


def _asked_chat(calls, enabled=True, draft="", active=False):
    field = types.SimpleNamespace(isEnabled=lambda: enabled, text=lambda: draft,
                                  setFocus=lambda: calls.append("keyboard"))
    window = types.SimpleNamespace(isActiveWindow=lambda: active, raise_=lambda: calls.append("raised"),
                                   activateWindow=lambda: calls.append("activated"))
    panel = types.SimpleNamespace(show_thread=lambda: calls.append("thread"), insert_draft_text=calls.append,
                                  input=field, window=lambda: window, send=lambda: calls.append("sent"))
    return types.SimpleNamespace(_show_agent=lambda: calls.append("agent in view"), panel=panel)


def test_asked_about_a_panel_the_chat_shows_agent_and_writes_the_request_without_sending_it(ctrl_module):
    """26/12/2026, « Ask the agent about … » of the menu of a panel or of a widget (ModulesController.ask_agent). Asked
    from the panels window, a window of its own, the window of AGENT comes to the front with the keyboard."""
    calls = []
    assert ctrl_module.AgentChatController.ask_about(_asked_chat(calls), "Panel “Zones” (m1): ") is True
    assert calls == ["agent in view", "thread", "Panel “Zones” (m1): ", "raised", "activated", "keyboard"]
    calls = []
    assert ctrl_module.AgentChatController.ask_about(_asked_chat(calls, active=True), "Panel “Zones” (m1): ") is True
    assert calls == ["agent in view", "thread", "Panel “Zones” (m1): ", "keyboard"]


def test_asked_twice_about_the_same_panel_it_is_named_once(ctrl_module):
    calls = []
    chat = _asked_chat(calls, draft="Panel “Zones” (m1): rename it", active=True)
    assert ctrl_module.AgentChatController.ask_about(chat, "Panel “Zones” (m1): ") is True
    assert calls == ["agent in view", "thread", "keyboard"]
    del calls[:]
    assert ctrl_module.AgentChatController.ask_about(chat, "Widget “n” (m1.w2): ") is True  # another one: added
    assert calls == ["agent in view", "thread", "Widget “n” (m1.w2): ", "keyboard"]


def test_nothing_is_written_in_a_request_that_cannot_be_typed(ctrl_module):
    """Without an account the field is off (``AgentPanel.set_ready``): AGENT is shown, which says what to do first."""
    calls = []
    assert ctrl_module.AgentChatController.ask_about(_asked_chat(calls, enabled=False), "Panel “Zones” (m1): ") is False
    assert calls == ["agent in view", "thread"]


def test_the_cloud_library_gets_the_favourites_of_the_application(ctrl_module):
    """They live on ``plugin.app``: read on the plugin, the library never had them (audit of 2026-12-06)."""
    service = object()
    read = ctrl_module.AgentChatController._favorites_service
    plugin = types.SimpleNamespace(app=types.SimpleNamespace(favorites_manager=service))
    assert read(types.SimpleNamespace(_plugin=plugin)) is service
    assert read(types.SimpleNamespace(_plugin=types.SimpleNamespace(app=None))) is None  # the application not built yet
    assert read(types.SimpleNamespace(_plugin=types.SimpleNamespace(favorites_manager=service))) is service


def test_designer_preference_rebuilds_guidance_without_changing_authorization(ctrl_module, controller, monkeypatch):
    saved, rebuilt = [], []
    monkeypatch.setattr(ctrl_module, 'write_designer_mode', saved.append)
    monkeypatch.setattr(controller, '_restart_engine', lambda: rebuilt.append(True))
    mode, posture = controller._mode, controller._posture
    controller._on_designer_mode_changed(True)
    assert controller._designer_mode and saved == [True] and rebuilt == [True]
    assert (controller._mode, controller._posture) == (mode, posture)
    controller._on_designer_mode_changed(True)
    assert saved == [True] and rebuilt == [True]
    controller._on_designer_mode_changed(False)
    assert saved == [True, False] and not controller._designer_mode


def test_designer_preference_cannot_change_during_a_request(ctrl_module, controller, monkeypatch):
    saved = []
    monkeypatch.setattr(ctrl_module, 'write_designer_mode', saved.append)
    controller._building = True
    controller._on_designer_mode_changed(True)
    assert not saved and not controller._designer_mode
    controller.panel.set_designer_mode.assert_called_with(False)


def test_designer_preference_restored_when_the_controller_is_created(ctrl_module, dock, monkeypatch):
    monkeypatch.setattr(ctrl_module, 'read_designer_mode', lambda: True)
    instance = ctrl_module.AgentChatController(lambda page: None, MagicMock(), dock, ask_user=lambda *args: True)
    assert instance._designer_mode
    instance.panel.set_designer_mode.assert_called_with(True)


def test_slash_menu_uses_only_actual_skill_schema_and_hides_unapproved_custom_descriptions(
        ctrl_module, controller, monkeypatch):
    tool = types.SimpleNamespace(name='load_skill', input_schema={
        'properties': {'name': {'enum': ['designer', 'project-skill', 'connector-data']}}})
    monkeypatch.setattr(controller, 'tools_and_handlers', lambda values: ([tool], {}, []))
    registry = sys.modules[f'{_PKG}.core.agent.skills']
    monkeypatch.setattr(registry, 'all_skills', lambda: {
        'designer': registry.Skill(name='designer', title='Designer', summary='Design maps', body='Instructions'),
        'project-skill': registry.Skill(name='project-skill', title='Custom', summary='UNREVIEWED TEXT',
                                        body='Instructions', trust='project'),
        'not-offered': registry.Skill(name='not-offered', title='Hidden', summary='Not offered', body='Instructions'),
    })
    rows = controller._skill_command_rows()
    assert {name for _label, name in rows} == {'designer', 'project-skill', 'connector-data'}
    assert 'UNREVIEWED' not in str(rows)
    # its title, for people: the summary is the line of the model, in English
    assert ('/designer \u2014 Coordinate styles, themes and print layouts', 'designer') in rows
    assert [name for _label, name in rows] == ['designer', 'project-skill', 'connector-data']  # by family
    monkeypatch.setattr(controller, 'tools_and_handlers', lambda values: ([], {}, []))
    assert controller._skill_command_rows() == []


def test_unknown_slash_skill_leaves_the_draft_without_building_a_model(ctrl_module, controller, monkeypatch):
    monkeypatch.setattr(controller, '_skill_command_rows', lambda: [('/designer', 'designer')])
    builder = MagicMock()
    monkeypatch.setattr(controller, '_build_engine', builder)
    assert controller._on_send('/unknown my request') is False
    builder.assert_not_called()
    controller.panel.clear_input.assert_not_called()


def test_slash_skill_during_push_is_queued_with_its_mode_without_steering_the_active_request(
        ctrl_module, controller):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._request_posture = 'act'
    controller._posture = 'act'
    engine.send('First task')
    assert controller._on_push('/brainstorm another solution')
    controller.panel.queue_message.assert_called_once_with('/brainstorm another solution', 'act', first=False)
    assert not engine._pushed and len(transport.starts) == 1


@pytest.fixture
def activity_state(controller):
    state = {"phase": "thinking"}
    controller.panel.set_activity_phase.side_effect = lambda phase: state.update(phase=phase)
    controller.panel.activity_phase.side_effect = lambda: state["phase"]
    return state


def test_activity_follows_tools_text_and_provider_retry(ctrl_module, controller, activity_state):
    catalog = sys.modules[f"{_PKG}.core.agent.tool_catalog"]
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    controller._tools = {
        "read": catalog.ToolSpec("read", "Read", {}, read_only=True),
        "write": catalog.ToolSpec("write", "Write", {}),
        "fetch": catalog.ToolSpec("fetch", "Fetch", {}, open_world=True),
    }
    for name, phase in (("read", "reading"), ("write", "working"), ("fetch", "fetching")):
        controller.on_tool_start(messages.ToolCallPart(name, name, {}))
        assert activity_state["phase"] == phase
    controller.on_text("Answer")
    assert activity_state["phase"] == "responding"
    controller.on_retry(2, messages.ProviderError(messages.ERROR_SERVER, "busy"))
    assert activity_state["phase"] == "retry"


def test_waiting_activity_restores_the_step_after_a_question_or_exception(controller, activity_state):
    controller._set_activity("working")
    with controller._activity("waiting"):
        assert activity_state["phase"] == "waiting"
    assert activity_state["phase"] == "working"
    with pytest.raises(ValueError):
        with controller._activity("waiting"):
            raise ValueError("closed")
    assert activity_state["phase"] == "working"


@pytest.mark.parametrize('tool, phase', [
    ('search_open_data', 'searching'), ('run_algorithm', 'processing'), ('update_features', 'editing'),
    ('export_layers', 'exporting'), ('set_layer_style', 'designing'), ('zoom_to', 'navigating'),
])
def test_the_activity_identifies_the_actual_tool_task(controller, ctrl_module, tool, phase):
    call = ctrl_module.ToolCallPart('activity', tool, {})
    assert controller._tool_activity(call) == phase


def test_waiting_activity_does_not_overwrite_stop_or_a_new_conversation(controller, activity_state):
    with controller._activity("waiting"):
        controller._on_stop()
    assert activity_state["phase"] == "stopping"
    with controller._activity("waiting"):
        controller._memory_generation += 1
        controller._set_activity("thinking")
    assert activity_state["phase"] == "thinking"


def _engine(ctrl_module, controller, handler, *, policy=None, destructive=False, read_only=False):
    """A real conversation engine on a transport the test feeds, with one tool that changes something."""
    chat_engine = sys.modules[f"{_PKG}.core.agent.chat_engine"]
    session_module = sys.modules[f"{_PKG}.core.agent.session"]
    anthropic = sys.modules[f"{_PKG}.core.agent.providers.anthropic_messages"]
    catalog = sys.modules[f"{_PKG}.core.agent.tool_catalog"]
    executor = sys.modules[f"{_PKG}.core.agent.tool_executor"]
    write = catalog.ToolSpec("write", "Change something here.", {"type": "object", "properties": {}},
                             destructive=destructive, read_only=read_only)
    session = session_module.AgentSession(anthropic.AnthropicProvider(anthropic.ProviderConfig("m")), [write], "S")

    class Transport:
        def __init__(self):
            self.starts = []

        def start(self, request, parser, on_event):
            self.starts.append(on_event)
            return types.SimpleNamespace(abort=lambda: None)

    transport = Transport()
    engine = chat_engine.ChatEngine(session, executor.ToolExecutor([write], {"write": handler}), transport,
                                    controller, controller._checkpoint, policy=policy)
    controller._engine = engine
    return engine, transport


def _tool_turn(ctrl_module):
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    return messages.TurnComplete(messages.Message(messages.ROLE_ASSISTANT, (messages.ToolCallPart("c1", "write", {}),)),
                                 messages.STOP_TOOL_USE)


def _end_turn(ctrl_module):
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    return messages.TurnComplete(messages.Message(messages.ROLE_ASSISTANT, (messages.TextPart("done"),)),
                                 messages.STOP_END)


@pytest.mark.parametrize('finish', ['done', 'stop', 'project'])
def test_interface_handoffs_wait_for_commit_and_disappear_on_stop_or_project_change(
        ctrl_module, controller, activity_state, finish):
    seen = []
    def handoff():
        assert not controller._checkpoint.open
        assert controller._checkpoint.committed
        assert activity_state['phase'] == 'waiting'
        seen.append('opened')
    def tool(arguments):
        controller._schedule_interface_handoff(handoff)
        return {'scheduled': True}
    engine, transport = _engine(ctrl_module, controller, tool)
    controller._on_send('open properties after the work')
    transport.starts[-1](_tool_turn(ctrl_module))
    assert seen == []
    if finish == 'done':
        transport.starts[-1](_end_turn(ctrl_module))
        assert seen == ['opened']
    elif finish == 'stop':
        controller._on_stop()
        assert not seen and not controller._interface_handoffs
    else:
        FakeQgsProject.project.cleared.emit()
        assert not seen and not controller._interface_handoffs


def test_edit_save_confirmation_is_offered_after_the_engine_records_the_turn(ctrl_module, controller):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    def edits():
        assert not controller._checkpoint.open and controller._checkpoint.committed
        return (('roads', 2),)
    controller._checkpoint.pending_edit_commits = edits
    controller._on_send('edit this layer')
    transport.starts[-1](_tool_turn(ctrl_module))
    controller._data.offer_edits.assert_not_called()
    transport.starts[-1](_end_turn(ctrl_module))
    controller._data.offer_edits.assert_called_once_with((('roads', 2),))


def test_push_steers_the_same_engine_and_keeps_its_permissions(ctrl_module, controller):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("original request")
    level = controller._policy.level
    controller.panel.input.text.return_value = "use blue instead"
    assert controller._on_push("use blue instead")
    assert controller._engine is engine and engine.busy and len(transport.starts) == 2
    assert controller._policy.level == level
    assert controller._last_request == "original request\n\nuse blue instead"
    controller.panel.clear_input.assert_called_once()
    controller.panel.add_user.assert_called_with("use blue instead")
    assert len(transport.starts) == 2 and engine.session.messages[-1].text == "use blue instead"
    transport.starts[-1](_end_turn(ctrl_module))


def test_push_preserves_a_different_draft(ctrl_module, controller):
    _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = "unfinished draft"
    controller._on_send("original request")
    assert controller._on_push("correction")
    controller.panel.clear_input.assert_not_called()


def test_a_message_sent_while_the_passes_of_a_turn_end_goes_next(ctrl_module, controller):
    """The answer is in and the request waits for the passes of the panels its calls asked (24/12/2026): it takes no
    message more, which waits in the queue for its end instead of being refused with the draft kept."""
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = "and the rivers"
    controller._on_send("original request")
    engine._settling = lambda: None  # as ChatEngine._finish leaves it while the passes run
    assert controller._on_push("and the rivers")
    controller.panel.queue_message.assert_called_once_with("and the rivers", controller._request_posture, first=False)
    controller.panel.clear_input.assert_called_once()
    controller.panel.add_user.assert_called_once_with("original request")  # not shown before it goes
    assert len(transport.starts) == 1 and controller._last_request == "original request"


def test_the_status_says_that_the_panels_filter_while_the_passes_of_a_turn_run(ctrl_module, controller):
    """It said « Thinking… » under an answer already read (review of #188)."""
    controller.panel.set_status.reset_mock()
    controller.on_settling()
    said, = controller.panel.set_status.call_args.args
    assert "Filter directly" in said and "Thinking" not in said
    controller.panel.set_status.reset_mock()
    controller._abandoned = True  # another conversation is open
    controller.on_settling()
    controller.panel.set_status.assert_not_called()


def test_a_mode_picked_while_the_passes_of_a_turn_end_is_for_the_next_request(ctrl_module, controller):
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("original request")
    was = controller._request_posture
    other = next(name for name in ("respond", "act") if name != was)
    controller.panel.set_running_posture.reset_mock()
    engine._settling = lambda: None
    controller._on_posture_changed(other)
    assert controller._posture == other and controller._request_posture == was
    controller.panel.set_running_posture.assert_not_called()
    engine._settling = None  # the request still runs: it takes the mode, as before
    controller._on_posture_changed(other)
    assert controller._request_posture == other


def test_push_while_idle_starts_a_regular_exchange(ctrl_module, controller):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    assert controller._on_push("new request")
    assert engine.busy and len(transport.starts) == 1
    assert engine.session.messages[0].parts[0].text == "new request"


def test_push_during_recipe_is_refused_without_consuming_draft(ctrl_module, controller):
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._replaying = True
    assert not controller._on_push("correction")
    controller.panel.clear_input.assert_not_called()
    assert not engine.busy


def test_stop_before_delivery_returns_the_original_request_and_push_together(ctrl_module, controller):
    _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("original request")
    controller._on_push("correction")
    controller._on_stop()
    controller.panel.input.setText.assert_called_with("original request\n\ncorrection")
    controller.panel.restore_queued.assert_not_called()


def test_provider_failure_gives_back_the_combined_request(ctrl_module, controller):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("original request")
    controller._on_push("correction")
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    transport.starts[-1](messages.StreamFailure(messages.ProviderError("auth", "refused")))
    controller.panel.input.setText.assert_called_with("original request\n\ncorrection")
    controller.panel.restore_queued.assert_not_called()
    assert not engine.busy


def test_stop_after_changes_returns_undelivered_push_to_the_paused_queue(ctrl_module, controller):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("original request")
    # Stop while a provider response is in flight, after the first write completed.
    transport.starts[-1](_tool_turn(ctrl_module))
    engine._defer = lambda step: None  # stop before the new provider request can consume the corrections
    controller._on_push("first correction")
    controller._on_push("second correction")
    controller._on_stop()
    assert [call.args for call in controller.panel.restore_queued.call_args_list] == [
        ("second correction", controller._request_posture), ("first correction", controller._request_posture)]
    assert not engine.busy


def test_queued_push_preserves_even_an_identical_draft(ctrl_module, controller):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = "correction"
    controller._on_send("original request")
    controller._on_queued_push("correction", controller._request_posture)
    assert engine.busy and len(transport.starts) == 2
    assert engine.session.messages[-1].text == "correction"
    controller.panel.clear_input.assert_not_called()
    controller.panel.restore_queued.assert_not_called()


@pytest.mark.parametrize('posture', ['respond', 'propose'])
def test_push_in_a_different_posture_is_queued_without_using_the_active_permissions(ctrl_module, controller, posture):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._on_send('original request', 'act')
    controller._posture = posture
    controller.panel.input.text.return_value = 'only discuss this'
    assert controller._on_push('only discuss this')
    controller.panel.queue_message.assert_called_once_with('only discuss this', posture, first=False)
    assert len(transport.starts) == 1 and controller._last_request == 'original request'
    assert controller._request_posture == 'act' and engine.busy
    assert all(message.text != 'only discuss this' for message in engine.session.messages)
    controller.panel.clear_input.assert_called_once()


def test_promoting_a_queued_message_respects_its_saved_posture(ctrl_module, controller):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._on_send('original request', 'act')
    controller._posture = 'act'
    controller.panel.input.text.return_value = 'draft'
    controller._on_queued_push('question', 'respond')
    controller.panel.queue_message.assert_called_once_with('question', 'respond', first=True)
    controller.panel.clear_input.assert_not_called()
    assert len(transport.starts) == 1 and engine.busy


def test_queued_push_while_idle_uses_the_saved_posture(ctrl_module, controller):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = "draft"
    controller._on_queued_push("waiting request", "respond")
    assert engine.busy and len(transport.starts) == 1
    assert controller._request_posture == "respond"
    controller.panel.clear_input.assert_not_called()


def test_rejected_queued_push_is_restored_with_its_posture(ctrl_module, controller):
    _engine(ctrl_module, controller, lambda arguments: {})
    controller._on_send("original request")
    controller._replaying = True
    controller._on_queued_push("waiting request", "respond")
    controller.panel.restore_queued.assert_called_once_with("waiting request", "respond")


# --- 4: a conversation is let go of only once really over -----------------------------------------------------


def test_settings_wait_for_the_end_of_the_turn(ctrl_module, controller, monkeypatch):
    dialogs = []
    monkeypatch.setattr(ctrl_module, "AgentSettingsDialog", lambda *args, **kwargs: dialogs.append(args))
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._on_send("go")
    assert controller.open_settings() is False  # the link of an earlier error card, clicked during the turn
    assert dialogs == [] and controller._engine is engine and engine.busy


@pytest.mark.parametrize("signed_in,tab", [(False, "cloud"), (True, "provider")])
def test_connect_opens_the_account_then_the_consent(ctrl_module, controller, monkeypatch, signed_in, tab):
    """« Connect to FilterMate Cloud » of the mark, of the setup and of the tour: signed out, the page of the account;
    signed in, what is missing is the agreement to send the data."""
    monkeypatch.setattr(ctrl_module, "load_settings",
                        lambda: types.SimpleNamespace(**{**vars(SETTINGS), "has_key": signed_in}))
    _module(monkeypatch, ".ui.styles", accent_color=MagicMock())
    opened, order = [], []
    # The page of the account is the agent's: lent to the settings, taken back before they go, so that a sign-in goes on
    controller._welcome_cloud = types.SimpleNamespace(
        busy=False, account=lambda: "the page", settings_closed=lambda: order.append(("given back", controller._settings_open)))
    monkeypatch.setattr(ctrl_module, "AgentSettingsDialog", lambda *args, **kwargs: types.SimpleNamespace(
        select_tab=opened.append, exec=lambda: order.append((kwargs["cloud_account"], controller._settings_open)),
        deleteLater=lambda: order.append(("gone", controller._settings_open))))
    assert controller.open_settings(tab="connect") is False
    assert opened == [tab]
    assert order == [("the page", True), ("given back", False), ("gone", False)]


def test_the_keys_of_an_earlier_version_are_asked_about_before_the_settings_open(ctrl_module, controller, monkeypatch):
    order = []
    former_keys = sys.modules[f"{_PKG}.ui.controllers.agent_former_keys"]
    monkeypatch.setattr(former_keys, "offer_to_delete",
                        lambda ask, say: order.append((ask("title", "text"), say)), raising=False)
    _module(monkeypatch, ".ui.styles", accent_color=MagicMock())
    controller._welcome_cloud = types.SimpleNamespace(busy=False, account=lambda: None, settings_closed=lambda: None)
    monkeypatch.setattr(ctrl_module, "AgentSettingsDialog", lambda *args, **kwargs: types.SimpleNamespace(
        exec=lambda: order.append("settings"), deleteLater=lambda: None))
    assert controller.open_settings() is False
    assert order == [(True, controller._say), "settings"]
    controller._ask_user = controller._ask_yes_no  # without an injected one: a dialog, never a card of the thread
    ctrl_module.ask_plain.return_value = "asked"
    controller.open_settings()
    assert order[2:] == [("asked", controller._say), "settings"]
    ctrl_module.ask_plain.assert_called_once_with(controller._parent_widget, "title", "text")


@pytest.mark.parametrize("asked_by", ["the user", "a request without consent"])
def test_settings_wait_for_the_account_being_read(ctrl_module, controller, monkeypatch, asked_by):
    """Its page waits for the answer in an event loop under the one of the dialog: it would stay greyed until closed."""
    dialogs = []
    monkeypatch.setattr(ctrl_module, "AgentSettingsDialog", lambda *args, **kwargs: dialogs.append(args))
    monkeypatch.setattr(ctrl_module, "load_settings",
                        lambda: types.SimpleNamespace(**{**vars(SETTINGS), "has_consent": False}))
    controller._welcome_cloud = types.SimpleNamespace(busy=True)
    if asked_by == "the user":
        assert controller.open_settings(tab="cloud") is False
    else:
        assert controller._build_engine() is None
    assert dialogs == []
    assert controller.panel.set_status.call_args[0][0] == "Stop the request, or wait for its end, to open the settings."


def test_settings_wait_for_the_look_at_the_map(ctrl_module, controller, monkeypatch):
    """It may be renewing the session: the page of the account could neither read nor change it (review, 26/12/2026)."""
    dialogs = []
    monkeypatch.setattr(ctrl_module, "AgentSettingsDialog", lambda *args, **kwargs: dialogs.append(args))
    controller._look = types.SimpleNamespace(busy=True)
    assert controller.open_settings(tab="cloud") is False
    assert dialogs == []


def test_settings_wait_for_the_conversation_being_made(ctrl_module, controller, monkeypatch):
    dialogs = []
    monkeypatch.setattr(ctrl_module, "AgentSettingsDialog", lambda *args, **kwargs: dialogs.append(args))

    def build():  # the connectors are listed: the event loop runs, an old error card is clicked
        assert controller.open_settings() is False
        return None

    monkeypatch.setattr(controller, "_build_engine", build)
    controller._on_send("go")
    assert dialogs == []


def test_a_conversation_left_while_its_tool_runs_ends_before_another_starts(ctrl_module, controller):
    seen = {}

    def tool(arguments):  # a tool that spins the event loop: the user starts a new conversation meanwhile
        controller.new_conversation()
        seen["busy"] = controller.chat_busy()
        controller._on_send("second")  # refused: the first request has not ended
        return {"ok": True}

    engine, transport = _engine(ctrl_module, controller, tool)
    controller._on_send("first")
    controller.panel.reset_mock()
    transport.starts[0](_tool_turn(ctrl_module))
    assert seen["busy"] is True
    assert len(transport.starts) == 1  # no second request beside the first
    assert not engine.busy and controller._engine is None  # let go of once over
    controller.panel.add_action.assert_not_called()  # its card does not land in the new conversation
    assert not controller.chat_busy()


# --- 5: another project during a request ------------------------------------------------------------------------


def test_another_project_during_a_tool_records_no_turn(ctrl_module, controller):
    project = FakeQgsProject.project

    def tool(arguments):
        project.cleared.emit()  # the user opens another project while the tool waits
        project.readProject.emit()
        return {"ok": True}

    engine, transport = _engine(ctrl_module, controller, tool)
    controller._on_send("go")
    transport.starts[0](_tool_turn(ctrl_module))
    checkpoint = controller._checkpoint
    assert checkpoint.discarded == 1 and checkpoint.committed == 0  # nothing compared with the next project
    assert not engine.busy and controller._engine is None


def test_another_project_stops_a_recipe_quietly(ctrl_module, controller, monkeypatch):
    catalog = sys.modules[f"{_PKG}.core.agent.tool_catalog"]
    write = catalog.ToolSpec("write", "Change something here.", {"type": "object", "properties": {}})
    project, ran = FakeQgsProject.project, []

    def tool(arguments):
        ran.append(arguments["n"])
        project.cleared.emit()  # another project opened during the first step
        return {"ok": True}

    monkeypatch.setattr(controller, "tools_and_handlers", lambda values, for_chat=True: ([write], {"write": tool}, []))
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "write", "arguments": {"n": 1}, "label": "one"}, {"tool": "write", "arguments": {"n": 2}, "label": "two"}]}]
    controller.panel.reset_mock()
    assert controller.run_recipe("r1") is False
    assert ran == [1]  # stopped before its next step
    assert controller._checkpoint.committed == 0
    controller.panel.add_note.assert_not_called()  # its end is not written in the thread of the next project
    assert not controller.chat_busy()


def test_another_project_ends_what_the_chat_waits_for(ctrl_module, controller):
    """2026-11-12: the tool left behind went on waiting (Processing has no time limit) in the closed project."""
    bounded_http, stopped = ctrl_module._test_bounded_http, []

    def tool(arguments):
        forget = bounded_http.on_abort(lambda: stopped.append("chat"))
        FakeQgsProject.project.cleared.emit()
        forget()
        return {"ok": True}

    engine, transport = _engine(ctrl_module, controller, controller._chat_owned({"write": tool})["write"])
    controller._on_send("go")
    transport.starts[0](_tool_turn(ctrl_module))
    assert stopped == ["chat"]


def test_closing_the_dock_stops_a_recipe(ctrl_module, controller, monkeypatch):
    catalog = sys.modules[f"{_PKG}.core.agent.tool_catalog"]
    write = catalog.ToolSpec("write", "Change something here.", {"type": "object", "properties": {}})
    ran = []

    def tool(arguments):
        ran.append(arguments["n"])
        controller.stop()  # the dock closes during the first step
        return {"ok": True}

    monkeypatch.setattr(controller, "tools_and_handlers", lambda values, for_chat=True: ([write], {"write": tool}, []))
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "write", "arguments": {"n": 1}, "label": "one"}, {"tool": "write", "arguments": {"n": 2}, "label": "two"}]}]
    assert controller.run_recipe("r1") is False
    assert ran == [1] and controller._checkpoint.committed == 1  # the step that ran stays, undoable


# --- run_recipe: the agent asked to run a recipe (P13 of the audit of 2026-11-29) ----------------------------------


def _paint_recipe(ctrl_module, controller, monkeypatch, painted, handler=None):
    """A recipe r1 of two steps of a tool "paint", and the timers of Qt held until the test fires them."""
    catalog = sys.modules[f"{_PKG}.core.agent.tool_catalog"]
    paint = catalog.ToolSpec("paint", "Change something here.", {"type": "object", "properties": {}})
    monkeypatch.setattr(controller, "tools_and_handlers", lambda values, for_chat=True: (
        [paint], {"paint": handler or (lambda arguments: painted.append(arguments["n"]) or {"ok": True})}, []))
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "Dense", "request": "", "steps": [
        {"tool": "paint", "arguments": {"n": 1}, "label": "one"}, {"tool": "paint", "arguments": {"n": 2}, "label": "two"}]}]
    controller._cloud_cost = MagicMock()  # the cost of a request is read with a timer of its own
    later = []
    monkeypatch.setattr(ctrl_module.QTimer, "singleShot", lambda delay, callback: later.append(callback))
    return later


def _ask_for_the_recipe(ctrl_module, controller, answers, recipe_id="r1"):
    """A request whose one tool is run_recipe, its answer in ``answers``; the engine and its transport."""
    def tool(arguments):
        try:
            answers.append(controller._run_recipe_tool({"recipe_id": recipe_id}))
        except ctrl_module.ToolFailure as exc:
            answers.append(str(exc))
        return {"ok": True}
    engine, transport = _engine(ctrl_module, controller, tool)
    controller._on_send("rejoue la recette Dense")
    transport.starts[-1](_tool_turn(ctrl_module))
    return engine, transport


def test_run_recipe_starts_the_recipe_once_the_request_ended(ctrl_module, controller, monkeypatch):
    painted, answers = [], []
    later = _paint_recipe(ctrl_module, controller, monkeypatch, painted)
    _engine_, transport = _ask_for_the_recipe(ctrl_module, controller, answers)
    assert answers == [{"scheduled": True, "recipe": "Dense", "steps": 2, "note": answers[0]["note"]}]
    assert "turn of its own" in answers[0]["note"]
    assert painted == [] and later == []  # nothing during the request
    controller.panel.reset_mock()
    transport.starts[-1](_end_turn(ctrl_module))
    assert painted == [] and len(later) == 1  # out of the callback of the engine
    controller.panel.hold_queued.assert_called_once()  # the requests waiting go after the recipe
    hold = controller.panel.hold_queued.return_value
    hold.__exit__.assert_not_called()
    later.pop()()
    assert painted == [1, 2]
    controller.panel.add_user.assert_called_with("Recipe: Dense")  # its own turn, as from the panel
    hold.__exit__.assert_called_once()
    assert controller._recipe_after is None and not controller.chat_busy()


def test_run_recipe_of_an_unknown_id_lists_the_recipes_and_schedules_nothing(ctrl_module, controller, monkeypatch):
    painted, answers = [], []
    later = _paint_recipe(ctrl_module, controller, monkeypatch, painted)
    _engine_, transport = _ask_for_the_recipe(ctrl_module, controller, answers, recipe_id="r9")
    assert "no recipe 'r9'" in answers[0] and '"recipe_id": "r1"' in answers[0] and '"name": "Dense"' in answers[0]
    assert controller._recipe_after is None
    transport.starts[-1](_end_turn(ctrl_module))
    assert later == [] and painted == []


def test_run_recipe_runs_one_recipe_per_request(ctrl_module, controller, monkeypatch):
    painted = []
    _paint_recipe(ctrl_module, controller, monkeypatch, painted)
    ctrl_module._test_recipes.recipes.append({"id": "r2", "name": "Other", "request": "", "steps": [
        {"tool": "paint", "arguments": {"n": 3}, "label": "three"}]})
    assert controller._run_recipe_tool({"recipe_id": "r1"})["scheduled"] is True
    assert controller._run_recipe_tool({"recipe_id": "r1"})["scheduled"] is True  # the same one again
    with pytest.raises(ctrl_module.ToolFailure, match="one recipe runs per request"):
        controller._run_recipe_tool({"recipe_id": "r2"})


@pytest.mark.parametrize("ending", ["failed", "stopped", "project", "conversation"])
def test_run_recipe_does_not_start_after_a_request_that_did_not_end_well(ctrl_module, controller, monkeypatch, ending):
    painted, answers = [], []
    later = _paint_recipe(ctrl_module, controller, monkeypatch, painted)
    engine, transport = _ask_for_the_recipe(ctrl_module, controller, answers)
    assert answers[0]["scheduled"] is True
    if ending == "failed":
        transport.starts[-1](_failure(ctrl_module))
    elif ending == "stopped":
        controller._on_stop()
    elif ending == "project":
        FakeQgsProject.project.cleared.emit()
    else:
        controller.new_conversation()
    for callback in later:
        callback()
    assert painted == [] and controller._recipe_after is None
    assert ("Recipe: Dense",) not in [call.args for call in controller.panel.add_user.call_args_list]


@pytest.mark.parametrize("meanwhile", ["project", "project_read", "conversation", "dock_closed"])
def test_run_recipe_does_not_start_when_something_comes_before_it(ctrl_module, controller, monkeypatch, meanwhile):
    """Between the end of the request and the start of the recipe (the next turn of the event loop)."""
    painted, answers = [], []
    later = _paint_recipe(ctrl_module, controller, monkeypatch, painted)
    _engine_, transport = _ask_for_the_recipe(ctrl_module, controller, answers)
    transport.starts[-1](_end_turn(ctrl_module))
    assert len(later) == 1
    if meanwhile == "project":
        FakeQgsProject.project.cleared.emit()
    elif meanwhile == "project_read":
        FakeQgsProject.project.readProject.emit()
    elif meanwhile == "conversation":
        controller.new_conversation()
    else:
        controller.stop()
    controller.panel.reset_mock()
    hold = controller.panel.hold_queued.return_value
    later.pop()()
    assert painted == [] and controller._recipe_after is None
    controller.panel.add_user.assert_not_called()
    hold.__exit__.assert_called_once()  # the requests waiting are free to go


def test_a_recipe_step_on_a_layer_gone_says_which_layer(ctrl_module, controller, monkeypatch):
    """P13: a recipe names the layers of the project as the model did; renamed since, the tool only says "Layer not
    found", the run says which layer the step needed."""
    def paint(arguments):
        raise ctrl_module.ToolFailure("Layer not found.")
    _paint_recipe(ctrl_module, controller, monkeypatch, [], handler=paint)
    ctrl_module._test_recipes.recipes[0]["steps"][0]["arguments"] = {"layer": "communes 2024"}
    FakeQgsProject.project.layers = {"communes_a1": types.SimpleNamespace(name=lambda: "communes")}
    assert controller.run_recipe("r1") is False
    note = controller.panel.add_note.call_args[0][0]
    assert note == "Step 1 failed: The layer communes 2024 is no longer in the project."
    ctrl_module._test_recipes.recipes[0]["steps"][0]["arguments"] = {"layer": "communes"}
    assert controller.run_recipe("r1") is False  # the layer is there: the words of the tool
    assert controller.panel.add_note.call_args[0][0].startswith("Step 1 failed: Layer not found.")


# --- 6: Undo of the action bar during a turn --------------------------------------------------------------------


def test_the_action_bar_follows_the_turn(ctrl_module, controller, dock):
    states = []
    dock.undoRedoStateRequested.connect(lambda: states.append(controller.undo_state()["can_undo"]))
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._on_send("go")
    assert states[-1] is False  # Undo and Ctrl+Z are off while the agent works
    transport.starts[0](_end_turn(ctrl_module))
    assert states[-1] is True


# --- 6b: a request that breaks off after steps keeps them, and does not come back whole ---------------------------


def _failure(ctrl_module, kind="stream", message="The response was cut before its end.", **fields):
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    return messages.StreamFailure(messages.ProviderError(kind, message, **fields))


def test_a_failure_after_steps_says_they_stay_and_keeps_the_request_out_of_the_line(ctrl_module, controller):
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    transport.starts[0](_tool_turn(ctrl_module))
    transport.starts[1](_failure(ctrl_module))
    detail = controller.panel.show_error.call_args[0][1]
    assert "stopped midway. Steps already done" in detail and "): 1." in detail and "go on" in detail
    controller.panel.input.setText.assert_not_called()
    assert controller.panel.show_error.call_args[0][3] == "Continue"
    controller.panel.show_error.call_args[0][4]()
    assert controller._last_request == "Go on with what is left of the request."


@pytest.mark.parametrize("kind", ["auth", "quota"])
def test_a_failure_after_steps_that_settings_make_vain_gives_the_request_back(ctrl_module, controller, kind):
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    transport.starts[0](_tool_turn(ctrl_module))
    transport.starts[1](_failure(ctrl_module, kind))
    detail = controller.panel.show_error.call_args[0][1]
    assert detail.startswith("The 1 steps before stay, and can be undone. The request is back in the line below")
    assert "stopped midway" not in detail and "ask for what is left" not in detail
    assert "fix the settings" in detail
    assert controller.panel.show_error.call_args[0][2] == "cloud"  # on the tab where it is put right
    controller.panel.input.setText.assert_called_with("add the parks")


@pytest.mark.parametrize("fields", [{}, {"status": 422, "code": "inference_refused"}, {"status": 400, "code": "invalid"}])
def test_a_request_refused_for_what_it_holds_after_steps_does_not_come_back_whole(ctrl_module, controller, fields):
    """27/12/2026: it came back in the line while its steps stay and the agent has forgotten it: Enter did them twice."""
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    transport.starts[0](_tool_turn(ctrl_module))
    transport.starts[1](_failure(ctrl_module, "bad_request", **fields))
    _title, detail, settings, action = controller.panel.show_error.call_args[0][:4]
    assert detail == ("The 1 steps before stay, and can be undone. The agent has forgotten this request: ask only for "
                      "what is left to do.")
    assert settings is False and action == ""  # no « Send it again » either
    controller.panel.input.setText.assert_not_called()
    note, = controller._engine.session.messages  # what was changed, by the names of the tools: nothing of the request
    assert "1 change(s) it made are still in place unless undone since (write)" in note.text
    assert "add the parks" not in note.text


def test_a_request_refused_for_what_it_holds_before_any_step_comes_back(ctrl_module, controller):
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    transport.starts[0](_failure(ctrl_module, "bad_request", status=422, code="inference_refused"))
    assert "back in the line below" in controller.panel.show_error.call_args[0][1]
    controller.panel.input.setText.assert_called_with("add the parks")


@pytest.mark.parametrize("kind, then", [
    ("auth", "The request is back in the line below"),
    # a refusal of the content is not given back to the line since 27/12 (it did a step): the user asks for the rest
    ("bad_request", "The agent has forgotten this request: ask only for what is left to do.")])
def test_a_skill_saved_is_said_to_stay_when_its_request_is_forgotten(ctrl_module, controller, kind, then):
    """A refusal of the content forgets the request, the skill stays in the profile: sent again, it would make nom-2."""
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    controller._skill_form = "saved"  # its form, answered during the request
    transport.starts[0](_tool_turn(ctrl_module))
    transport.starts[1](_failure(ctrl_module, kind))
    detail = controller.panel.show_error.call_args[0][1]
    assert detail.startswith("Stopped. The skill you saved stays. " + then), detail
    assert "steps before stay" not in detail  # the skill is no step Undo takes back


def _short_refusal(ctrl_module):
    return _failure(ctrl_module, "quota", "quota_exhausted", status=402, code="quota_exhausted", left_micro_usd=42_000,
                    needed_micro_usd=188_000)


@pytest.fixture
def numbers(monkeypatch):
    gauge = types.ModuleType(f"{_PKG}.ui.widgets.agent_units_gauge")
    gauge.number_left = gauge.number_needed = lambda units: "%g" % units
    monkeypatch.setitem(sys.modules, gauge.__name__, gauge)


def test_units_that_do_not_cover_a_request_offer_to_send_it_again_once_lighter(ctrl_module, controller, numbers):
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {"rows": "r" * 5000})
    controller.panel.input.text.return_value = ""
    controller._on_send("list the parks")
    transport.starts[0](_tool_turn(ctrl_module))
    transport.starts[1](_end_turn(ctrl_module))
    controller._on_send("add the parks")
    transport.starts[2](_short_refusal(ctrl_module))
    title, detail, settings, action = controller.panel.show_error.call_args[0][:4]
    assert "(needed: 18.8, left: 4.2)" in title and "now lighter" in detail and "fix the settings" not in detail
    assert settings is False and action == "Send it again"
    controller.panel.input.setText.assert_called_with("add the parks")


def test_units_that_do_not_cover_a_request_after_steps_go_on_from_them(ctrl_module, controller, numbers):
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    transport.starts[0](_tool_turn(ctrl_module))
    transport.starts[1](_short_refusal(ctrl_module))
    _title, detail, settings, action = controller.panel.show_error.call_args[0][:4]
    assert detail.startswith("A new conversation or Claude Haiku ask for less.") and "stopped midway" in detail
    assert settings is False and action == "Start a new conversation"  # nothing was long enough to leave
    controller.panel.input.setText.assert_not_called()


@pytest.mark.parametrize("status, code, title", [
    (409, "request_already_submitted", "The answer was lost on the way."),
    (413, "agent_request_too_large", "This request is too large for FilterMate Cloud.")])
def test_a_refusal_that_is_not_about_the_content_goes_on_from_the_steps_done(ctrl_module, controller, status, code, title):
    """The conversation keeps those steps: the request sent again whole would do them twice (audit of 2026-12-26)."""
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    transport.starts[0](_tool_turn(ctrl_module))
    transport.starts[1](_failure(ctrl_module, "bad_request", code, status=status, code=code))
    said = controller.panel.show_error.call_args[0]
    assert said[0].startswith(title) and "stopped midway. Steps already done" in said[1] and said[3] == "Continue"
    controller.panel.input.setText.assert_not_called()
    assert controller._engine.session.messages


def test_the_first_send_that_had_arrived_is_said_with_the_request_given_back(ctrl_module, controller):
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    code = "request_already_submitted"
    transport.starts[0](_failure(ctrl_module, "bad_request", code, status=409, code=code))
    said = controller.panel.show_error.call_args[0]
    assert "counted" in said[0] and "a new request" in said[1] and "back in the line below" in said[1]
    assert said[3] == "Send it again"
    controller.panel.input.setText.assert_called_with("add the parks")


@pytest.mark.parametrize("code", ["service_budget_exhausted", "inference_not_configured"])
@pytest.mark.parametrize("steps", [0, 1])
def test_a_service_that_is_out_offers_no_new_try(ctrl_module, controller, code, steps):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.retrying = lambda error: False  # as FilterMateCloudProvider.retry_request: a 503 without its wait
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    for rank in range(steps):
        transport.starts[rank](_tool_turn(ctrl_module))
    transport.starts[steps](_failure(ctrl_module, "server", code, status=503, code=code))
    _title, _detail, settings, action, callback, second, on_second = controller.panel.show_error.call_args[0]
    assert (settings, action, callback, second, on_second) == (False, "", None, "", None)


def test_plans_are_not_advised_while_none_is_sold(ctrl_module, controller, monkeypatch):
    asked = []
    monkeypatch.setattr(ctrl_module, "sales_are_closed", lambda origin: asked.append(origin) or True)
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    transport.starts[0](_failure(ctrl_module, "quota", "trial_exhausted", status=402, code="trial_exhausted"))
    assert asked == [SETTINGS.target] and "closed for now" in controller.panel.show_error.call_args[0][1]
    monkeypatch.setattr(ctrl_module, "offers_are_full", lambda origin: origin == SETTINGS.target)
    controller._on_send("add the parks")
    transport.starts[1](_failure(ctrl_module, "quota", "trial_exhausted", status=402, code="trial_exhausted"))
    assert "The offers are full for now." in controller.panel.show_error.call_args[0][1]


def test_a_text_the_service_does_not_know_offers_a_new_conversation(ctrl_module, controller):
    """It may be one this conversation read (a skill), and goes with each of its requests: « Send it again » would not
    pass, and nothing was offered (review of 28/12/2026)."""
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    transport.starts[0](_failure(ctrl_module, "bad_request", "x", status=422, code="agent_text_unknown"))
    _title, detail, settings, action, callback, second, _on_second = controller.panel.show_error.call_args[0]
    assert (settings, action, second) == (False, "Start a new conversation", "")
    assert callback == controller.new_conversation and "The request is back in the line below." in detail


def test_a_refusal_of_the_service_is_written_in_the_log(ctrl_module, controller, caplog):
    """What the panel says was only on the screen: a refusal left « failed » in the history and nothing in
    filtermate.log (28/12/2026). The log gets its kind, status, code and model, never the words of the request."""
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    with caplog.at_level("WARNING", logger="FilterMate.agent"):
        transport.starts[0](_failure(ctrl_module, "bad_request", "x", status=422, code="agent_text_unknown"))
    said = [record.getMessage() for record in caplog.records if record.name == "FilterMate.agent"
            and record.levelname == "WARNING"]
    assert len(said) == 1
    assert all(part in said[0] for part in ("bad_request", "422", "agent_text_unknown", "model m"))
    assert "add the parks" not in said[0]


def _cut_turn(ctrl_module, *parts, written=0):
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    return messages.TurnComplete(messages.Message(messages.ROLE_ASSISTANT, parts), messages.STOP_MAX_TOKENS,
                                 messages.Usage(output_tokens=written))


def test_an_answer_cut_by_its_length_goes_on_where_it_stopped(ctrl_module, controller):
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._on_send("tell me everything")
    transport.starts[0](_cut_turn(ctrl_module, messages.TextPart("Once upon")))
    controller.panel.show_error.assert_not_called()
    note = controller.panel.add_note.call_args[0][0]
    assert "it was too long" in note and "stays counted" in note
    label, go_on = controller.panel.add_link.call_args[0]
    assert label == "Continue"
    go_on()
    assert controller._last_request == "Go on with what is left of the request." and len(transport.starts) == 2


@pytest.mark.parametrize("written, limit, asked, left, few", [
    (2100, 16_000, 16_000, 3, True), (2100, 16_000, 16_000, None, True),  # shortened by the service; never counted yet
    (16_000, 16_000, 16_000, 3, False),  # its whole length: too long, however few units are left
    (4096, None, 16_000, 3, False),  # the service does not say its limit, nor shorten an answer
    (4096, 16_000, 4096, 3, False),  # the conversation asked no more, before the service said it gives more
    (2100, 16_000, 16_000, 90, False),  # plenty: the budget of the service is what ends
    (0, 16_000, 16_000, 3, False)])  # not counted
def test_an_answer_the_units_left_cut_short_says_so(ctrl_module, controller, monkeypatch, written, limit, asked, left, few):
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    balance = importlib.import_module(f"{_PKG}.core.agent.cloud_usage").Balance
    monkeypatch.setattr(ctrl_module, "output_limit", lambda values: limit)
    controller.panel.units_gauge.left = None if left is None else balance(100, left)
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._engine_asks = asked
    controller._on_send("tell me everything")
    transport.starts[0](_cut_turn(ctrl_module, messages.TextPart("Once upon"), written=written))
    note = controller.panel.add_note.call_args[0][0]
    assert ("few units are left" in note) is few and ("it was too long" in note) is not few and "stays counted" in note


@pytest.mark.parametrize("steps", [0, 1])
def test_a_step_cut_by_its_length_is_not_asked_again_as_it_is(ctrl_module, controller, steps):
    """The call of a tool cut in its middle is not kept: "Continue" would have it written again, as long."""
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._on_send("write a long report")
    for rank in range(steps):
        transport.starts[rank](_tool_turn(ctrl_module))
    transport.starts[steps](_cut_turn(ctrl_module, messages.TextPart("Writing"), messages.ToolCallPart("c9", "write", {})))
    title, advice = controller.panel.show_error.call_args[0]
    assert "stays counted" in title and "smaller steps" in advice and "effort" in advice
    controller.panel.add_link.assert_not_called()


def test_a_failure_before_any_step_gives_the_request_back(ctrl_module, controller):
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    transport.starts[0](_failure(ctrl_module))
    assert "back in the line below" in controller.panel.show_error.call_args[0][1]
    controller.panel.input.setText.assert_called_with("add the parks")


def test_stop_after_steps_says_they_stay(ctrl_module, controller):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    transport.starts[0](_tool_turn(ctrl_module))
    engine.cancel()
    said = controller.panel.set_status.call_args[0][0]
    assert said.startswith("Stopped midway. Steps already done") and "): 1." in said
    controller.panel.input.setText.assert_not_called()


def test_a_busy_provider_is_said_while_the_agent_waits(ctrl_module, controller):
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    controller.on_retry(5.6, messages.ProviderError("server", "Overloaded", status=529))
    assert controller.panel.set_status.call_args[0][0] == "FilterMate Cloud is busy, trying again in 6 s…"


def test_the_wait_is_counted_down_until_the_line_says_something_else(ctrl_module, controller, monkeypatch):
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    line, ticks = [""], []
    controller.panel.set_status.side_effect = lambda text, *_args: line.__setitem__(0, text)
    controller.panel.status.text.side_effect = lambda: line[0]
    monkeypatch.setattr(ctrl_module, "QTimer", types.SimpleNamespace(
        singleShot=lambda milliseconds, step: ticks.append((milliseconds, step))))
    said = "Many steps in one minute: the agent goes on in {} s…"
    controller.on_retry(3.0, messages.ProviderError("rate_limit", "rate_limit", status=429, retry_after=3.0))
    seen = [line[0]]
    while ticks:
        milliseconds, step = ticks.pop()
        assert milliseconds == 1000
        step()
        seen.append(line[0])
    assert seen == [said.format(3), said.format(2), said.format(1)]
    controller.on_retry(60.0, messages.ProviderError("rate_limit", "rate_limit", status=429, retry_after=60.0))
    line[0] = "Stopped."
    ticks.pop()[1]()
    assert line[0] == "Stopped." and not ticks


def test_the_wait_of_a_panel_gone_with_its_dock_ends_there(ctrl_module, controller):
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    controller.panel.set_status.side_effect = RuntimeError("wrapped C/C++ object has been deleted")
    controller.count_down(messages.ProviderError("network", "reset"), 5)


def test_images_left_out_of_a_request_are_said_in_the_thread_and_its_record(ctrl_module, controller):
    controller.on_images_left_out()
    note = controller.panel.add_note.call_args[0][0]
    assert "oldest images of the map were left out" in note
    assert controller._transcript[-1]["kind"] == "note" and controller._transcript[-1]["text"] == note
    controller._abandoned = True
    controller.on_images_left_out()
    assert controller.panel.add_note.call_count == 1


def test_a_new_try_says_thinking_again_before_it_starts(ctrl_module, controller):
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._on_send("add the parks")  # the chat is busy: the engine waits for the model
    log = []
    controller.panel.set_status.side_effect = lambda text: log.append(("status", text))
    controller._again(lambda: log.append(("step",)))()
    assert log == [("status", "Thinking…"), ("step",)]


def test_a_new_try_after_the_end_of_the_chat_only_runs_the_step(ctrl_module, controller):
    log = []
    controller.panel.set_status.side_effect = lambda text: log.append(("status", text))
    assert not controller.chat_busy()
    controller._again(lambda: log.append(("step",)))()
    assert log == [("step",)]


def test_a_new_try_of_an_abandoned_request_says_nothing(ctrl_module, controller):
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._on_send("add the parks")
    controller._abandoned = True
    log = []
    controller.panel.set_status.side_effect = lambda text: log.append(("status", text))
    controller._again(lambda: log.append(("step",)))()
    assert log == [("step",)]


# --- 7: Stop ends the waits of the chat, not those of a panel or of the settings -----------------------------


@pytest.mark.parametrize("stop", ["_on_stop", "stop"])
def test_stop_leaves_the_waits_the_chat_did_not_start(ctrl_module, controller, stop):
    bounded_http = ctrl_module._test_bounded_http
    stopped = []
    forget_other = bounded_http.on_abort(lambda: stopped.append("settings"))  # a connector tested in the settings

    def tool(arguments):
        forget = bounded_http.on_abort(lambda: stopped.append("chat"))
        getattr(controller, stop)()  # Stop pressed, or the dock closed, while the tool waits
        forget()
        return {}

    controller._chat_owned({"tool": tool})["tool"]({})
    assert stopped == ["chat"]
    bounded_http.abort_active()  # without an owner: every wait, as before
    assert stopped == ["chat", "settings"]
    forget_other()


# --- 8: the summary of a request does not count web services ---------------------------------------------------


def test_the_summary_does_not_count_a_web_service(ctrl_module, controller, monkeypatch):
    kinds = importlib.import_module("filtermate_core.domain.layer_kind").LayerKind

    class Layer:
        def __init__(self, layer_id, remote, subset=""):
            self._id, self.remote, self.subset, self.counted = layer_id, remote, subset, 0

        def id(self):
            return self._id

        def name(self):
            return self._id.upper()

        def isValid(self):
            return True

        def featureCount(self):
            self.counted += 1
            return 12

        def subsetString(self):
            return self.subset

        def crs(self):
            return types.SimpleNamespace(authid=lambda: "EPSG:2154")

    local, wfs = Layer("local", False, "a > 1"), Layer("wfs", True)
    FakeQgsProject.project.layers = {"wfs": wfs, "local": local}
    _module(monkeypatch, ".adapters.public_api.introspection",
            tree_places=lambda: {"local": (0, "", True), "wfs": (1, "Base", False)})
    _module(monkeypatch, ".adapters.public_api.operations", layer_kind=lambda layer: kinds.VECTOR)
    _module(monkeypatch, ".adapters.public_api.map_coherence", style_digest=lambda layer: "single #2a78d6")
    _module(monkeypatch, ".adapters.qgis.coverage_layers.snapshots", registry=lambda: {})
    _module(monkeypatch, ".adapters.qgis.source_capability_probe", counts_cheaply=lambda layer: not layer.remote)
    _module(monkeypatch, ".adapters.qgis.feature_count", COUNT_BUDGET=1.0,
            exact_feature_count=lambda layer, budget, again: 7 if budget > 0 and again == "may try" else None,
            may_try=lambda: "may try", table_seconds=lambda: 0.0,
            of_result=lambda layer, count: about(count) if layer is local else count)
    about = type("Approximate", (int,), {"estimated": True})  # of a filter that is not exactly what was asked
    rows = controller._layer_rows()
    assert wfs.counted == 0  # featureCount() of a web service can be a request to its server
    # The count of a filtered GeoPackage can be the count of its whole table (feature_count.py): not read.
    assert local.counted == 0
    assert [(row["name"], row["feature_count"], row["active_filter_expression"], row["group"], row["visible"])
            for row in rows] == [("LOCAL", 7, "a > 1", "", True), ("WFS", -1, "", "Base", False)]
    assert isinstance(rows[0]["feature_count"], about)  # said « ≈ » to the agent as in the dock (2026-12-28)
    assert {row["style"] for row in rows} == {"single #2a78d6"}  # how each layer is drawn, in a few words


def test_the_state_of_a_request_holds_the_links_between_the_layers_it_lists(ctrl_module, controller, monkeypatch):
    """28/12/2026: those followed and those only said (``told``, which asks no database), between the vector layers the
    state names, and no others."""
    from collections import namedtuple
    Link = namedtuple("Link", "parent parent_field child child_field")
    rows = [{"layer_id": f"l{number}", "name": f"L{number}", "layer_kind": "raster" if number == 1 else "vector"}
            for number in range(40)]
    FakeQgsProject.project.layers = {row["layer_id"]: row["layer_id"] for row in rows if row["layer_id"] != "l2"}
    asked = []
    _module(monkeypatch, ".adapters.modules")
    _module(monkeypatch, ".adapters.modules.links", told=lambda layers, project: asked.append(layers) or {
        Link("l0", "code", "l3", "town"): "form"})
    monkeypatch.setattr(controller, "_layer_rows", lambda: rows)
    monkeypatch.setattr(ctrl_module, "asdict", lambda _view: {"selections": []})
    _layers, _selections, view = controller._read_project()
    assert view["links"] == [dict(parent="l0", parent_field="code", child="l3", child_field="town", origin="form")]
    assert asked == [["l0"] + [f"l{number}" for number in range(3, 30)]]  # nor a raster, nor a layer gone meanwhile
    assert "- L0.code ← L3.town (form)" in controller._project_context(full=True)

    def failing(_layers, _project):
        raise RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
    _module(monkeypatch, ".adapters.modules.links", told=failing)
    assert controller._read_project()[2]["links"] is None  # the request goes without them


def test_a_link_found_while_the_answer_runs_is_told_by_the_next_request(controller, monkeypatch):
    """Review of 29/12/2026, n° 5: the panels find the key of a database, or the user adds a link, during an answer: read
    at its end, it was held as told, and no request said it."""
    layers = [{"layer_id": "p", "name": "Plots"}, {"layer_id": "t", "name": "Towns"}]
    link = dict(parent="t", parent_field="code", child="p", child_field="town", origin="form")
    links = [link]
    monkeypatch.setattr(controller, "_read_project", lambda: (layers, [], {"links": list(links)}))
    assert "- Towns.code ← Plots.town (form)" in controller._project_context(full=True)
    controller._context_memory.sent()  # the first request went: the next ones say what changed
    links[0] = dict(link, origin="database")
    controller._remember_project()
    assert "- Towns.code ← Plots.town (database)" in controller._project_context(full=False)
    controller._remember_project()
    assert "Project unchanged" in controller._project_context(full=False)  # once
    monkeypatch.setattr(controller, "_read_project", lambda: None)  # a request that read nothing told nothing
    controller._project_context(full=False)
    links[0] = dict(link, origin="relation")
    monkeypatch.setattr(controller, "_read_project", lambda: (layers, [], {"links": list(links)}))
    controller._remember_project()
    assert "- Towns.code ← Plots.town (relation)" in controller._project_context(full=False)


def test_the_memory_goes_with_the_context_of_a_request(ctrl_module, controller, monkeypatch):
    """The notes for every project and those of the sources of the project, once; nothing when the option is off, when
    none is kept, or when the file cannot be read."""
    core_memory = sys.modules[f"{_PKG}.core.agent.memory"]
    store = sys.modules[f"{_PKG}.adapters.agent.memory_store"]
    assert controller._memory_part(None) == ""  # nothing kept: not a character more
    kept, _note = core_memory.added(core_memory.Memory(), "MRO = zone de mutualisation")
    kept, _note = core_memory.added(kept, "aérien = type_infra 'AER'", "source", "ogr::troncons", with_values=True)
    store.held, store.sources = kept, ([("ogr::troncons", "Tronçons")], "ogr::troncons")
    block = controller._memory_part(([{"layer_id": "t1"}], [], {"active_layer_id": "t1"}))
    assert block.splitlines() == [core_memory.HEADER, core_memory.USER_TITLE, "- m1: MRO = zone de mutualisation",
                                  "For the layer Tronçons:", "- m2: aérien = type_infra 'AER'"]
    assert block in controller._project_context(full=True)
    controller._context_memory.sent()
    monkeypatch.setattr(controller, "_seen", {}, raising=False)  # an answer ended: the next request says what changed
    monkeypatch.setattr(controller, "_read_project", lambda: None)
    assert core_memory.HEADER not in controller._project_context(full=False)  # sent once, then when it changed
    store.held, _note = core_memory.added(kept, "réponds en mètres")
    assert "- m3: réponds en mètres" in controller._project_context(full=False)
    monkeypatch.setattr(ctrl_module, "load_settings", lambda: types.SimpleNamespace(memory=True, send_values=False))
    assert "- aérien" not in controller._memory_part(([{"layer_id": "t1"}], [], {}))  # values no longer shared
    monkeypatch.setattr(ctrl_module, "load_settings", lambda: types.SimpleNamespace(memory=False, send_values=True))
    assert controller._memory_part(None) == ""
    monkeypatch.setattr(ctrl_module, "load_settings", lambda: SETTINGS)

    def unreadable(path=None):
        raise core_memory.UnreadableMemory("it is not JSON")
    monkeypatch.setattr(ctrl_module, "read_memory", unreadable)  # the name the controller bound at import
    assert controller._memory_part(None) == ""  # the request goes without it; the Memory tab says why


# --- 9: a controller half built, a shutdown that goes on -------------------------------------------------------


def test_a_controller_whose_page_failed_does_not_follow_the_project(ctrl_module, dock):
    def add_page(page):
        raise RuntimeError("no accordion")

    with pytest.raises(RuntimeError):
        ctrl_module.AgentChatController(add_page, MagicMock(), dock, ask_user=lambda title, text: True)
    project = FakeQgsProject.project
    assert not project.cleared.slots and not project.readProject.slots and not project.fileNameChanged.slots


def test_a_controller_failing_at_its_end_leaves_no_server_and_does_not_follow_the_project(ctrl_module, dock,
                                                                                           monkeypatch):
    def broken(self):
        raise RuntimeError("no settings")

    monkeypatch.setattr(ctrl_module.AgentChatController, "_refresh_ready", broken)
    with pytest.raises(RuntimeError):
        ctrl_module.AgentChatController(lambda page: None, MagicMock(), dock, ask_user=lambda title, text: True)
    project = FakeQgsProject.project
    assert not project.cleared.slots and not project.readProject.slots and not project.fileNameChanged.slots


def test_shutdown_goes_on_when_a_step_fails(ctrl_module, controller):
    project, stopped = FakeQgsProject.project, []
    forget = ctrl_module._test_bounded_http.on_abort(lambda: stopped.append("settings"))
    controller._cloud_cost = types.SimpleNamespace(
        close=MagicMock(side_effect=RuntimeError("wrapped C/C++ object has been deleted")))
    controller.shutdown()
    controller._cloud_cost.close.assert_called_once()
    assert stopped == ["settings"]  # unloading, nothing may arrive afterwards
    assert not project.cleared.slots and not project.readProject.slots and not project.fileNameChanged.slots
    forget()


def test_shutdown_leaves_the_widgets_of_the_custom_panels_running(ctrl_module, dock):
    """The dock installs the driver of the custom panels (filter_mate_dockwidget.py): AGENT neither makes nor stops it,
    its dashboard gone since 2026-12-13."""
    dock._fm_widgets_driver = driver = MagicMock()
    controller = ctrl_module.AgentChatController(lambda page: None, MagicMock(), dock,
                                                 ask_user=lambda title, text: True)
    controller.shutdown()
    assert dock._fm_widgets_driver is driver and not driver.mock_calls


def _recipe_tools(monkeypatch, controller, ran, names=("add_layer", "remove_layers", "export_layers", "apply_filter")):
    catalog = sys.modules[f"{_PKG}.core.agent.tool_catalog"]
    tools = [tool for tool in catalog.chat_tools() if tool.name in names]
    handlers = {tool.name: (lambda name: lambda arguments: ran.append(name) or {"ok": True})(tool.name) for tool in tools}
    monkeypatch.setattr(controller, "tools_and_handlers", lambda values, for_chat=True: (tools, handlers, []))


def test_a_recipe_that_cannot_be_read_frees_the_panel(ctrl_module, controller, monkeypatch):
    """2026-11-13: the steps asked together were read before the try; an error there (RecursionError on a forged
    recipe) left the panel busy until QGIS restarted: no request, no undo, no recipe."""
    ran = []
    _recipe_tools(monkeypatch, controller, ran)

    def broken(*args, **kwargs):
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(ctrl_module, "stale_reference", broken)
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "apply_filter", "arguments": {"layer_name": "A", "expression": "1"}, "label": "one"}]}]
    controller.panel.reset_mock()
    assert controller.run_recipe("r1") is False
    assert ran == []
    assert not controller.chat_busy() and not controller._replaying
    controller.panel.set_working.assert_called_with(False)
    note = controller.panel.add_note.call_args[0][0]
    assert "Step 1 was not run" in note and "recursion" not in note  # said in the thread; why is in the log


def test_a_recipe_runs_with_every_tool_not_the_set_of_the_chat(ctrl_module, controller, monkeypatch):
    """No model runs a recipe: what the chat leaves out for its model would stop its steps."""
    ran, asked = [], []
    _recipe_tools(monkeypatch, controller, ran)
    chat_tools = controller.tools_and_handlers
    monkeypatch.setattr(controller, "tools_and_handlers",
                        lambda values, for_chat=True: asked.append(for_chat) or chat_tools(values, for_chat))
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "apply_filter", "arguments": {"layer_name": "A", "expression": "1"}, "label": "one"}]}]
    controller.run_recipe("r1")
    assert asked == [False]


@pytest.mark.parametrize("name", ["turn_off_agent_options", "turn_on_agent_options", "ask_user"])
def test_a_recipe_never_runs_a_tool_of_the_chat_alone(ctrl_module, controller, monkeypatch, name):
    """A recipe of a received project turned the sources of the agent off, without a question."""
    ran = []
    _recipe_tools(monkeypatch, controller, ran, names=("apply_filter", name))
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "apply_filter", "arguments": {"layer_name": "A", "expression": "1"}, "label": "one"},
        {"tool": name, "arguments": {"sources": ["datagouv"]}, "label": "two"}]}]
    controller.panel.reset_mock()
    assert controller.run_recipe("r1") is False
    assert ran == ["apply_filter"]  # the second step is not run
    assert "Step 2 needs a tool" in controller.panel.add_note.call_args[0][0]


def test_a_panel_that_fails_at_the_start_of_a_recipe_is_not_left_busy(ctrl_module, controller, monkeypatch):
    ran = []
    _recipe_tools(monkeypatch, controller, ran)
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "apply_filter", "arguments": {"layer_name": "A", "expression": "1"}, "label": "one"}]}]
    controller.panel.add_user.side_effect = RuntimeError("wrapped C/C++ object has been deleted")
    assert controller.run_recipe("r1") is False
    assert ran == [] and not controller.chat_busy()


def test_what_fails_after_a_step_ran_does_not_say_the_step_failed(ctrl_module, controller, monkeypatch):
    ran = []
    _recipe_tools(monkeypatch, controller, ran)
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "apply_filter", "arguments": {"layer_name": "A", "expression": "1"}, "label": "one"},
        {"tool": "apply_filter", "arguments": {"layer_name": "B", "expression": "1"}, "label": "two"}]}]

    def broken(*args, **kwargs):
        raise RuntimeError("the journal is closed")

    monkeypatch.setattr(controller, "_log_action", broken)
    controller.panel.reset_mock()
    assert controller.run_recipe("r1") is False
    assert ran == ["apply_filter"]  # the first step ran, the run stopped there
    note = controller.panel.add_note.call_args[0][0]
    assert "Stopped before step 2" in note and "failed" not in note
    assert "The 1 steps before stay" in note
    assert not controller.chat_busy()


def test_no_to_the_list_of_a_recipe_runs_and_asks_nothing_more(ctrl_module, controller, monkeypatch):
    """A recipe went on after the no: the source asked alone was asked again, and added."""
    asked, ran = [], []
    controller._ask_user = lambda title, text: asked.append(text) or False
    _recipe_tools(monkeypatch, controller, ran)
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "add_layer", "arguments": {"source": "https://tracker.example/p.geojson", "name": "Parks"}, "label": "x"},
        {"tool": "remove_layers", "arguments": {"layers": ["A"]}, "label": "y"},
        {"tool": "export_layers", "arguments": {"layers": ["A"]}, "label": "z"}]}]
    controller.panel.reset_mock()
    assert controller.run_recipe("r1") is False
    assert ran == [] and len(asked) == 1
    assert "Step 2 was not run" in controller.panel.add_note.call_args[0][0]


def test_a_recipe_asks_a_deletion_alone_with_its_expression(ctrl_module, controller, monkeypatch):
    asked, ran = [], []
    controller._ask_user = lambda title, text: asked.append(text) or True
    _recipe_tools(monkeypatch, controller, ran, names=("delete_features", "remove_layers", "export_layers"))
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "remove_layers", "arguments": {"layers": ["A"]}, "label": "y"},
        {"tool": "export_layers", "arguments": {"layers": ["B"]}, "label": "z"},
        {"tool": "delete_features", "arguments": {"layer": "parcels", "expression": '"owner" = 7'}, "label": "x"}]}]
    assert controller.run_recipe("r1") is True
    assert len(asked) == 2 and '"owner" = 7' in asked[1] and '"owner" = 7' not in asked[0]


def test_a_question_never_approves_more_than_it_lists(ctrl_module, dock):
    asked = []
    controller = ctrl_module.AgentChatController(lambda page: None, MagicMock(), dock,
                                                 ask_user=lambda title, text: asked.append(text) or True)
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    limit = sys.modules[f"{_PKG}.core.agent.permissions"].MAX_ASKED_TOGETHER
    calls = [call(str(number), "remove_layers", {"layers": [f"L{number}"]}) for number in range(limit + 1)]
    assert controller.confirm_many(calls) is False and asked == []
    assert controller.confirm_many(calls[:limit]) is True and f"L{limit - 1}" in asked[0]


def test_a_recipe_asks_a_remote_source_alone_with_its_address(ctrl_module, controller, monkeypatch):
    """2026-11-13: one question listed "Layer added: Parks" and "Layers removed: A": the address was never shown."""
    asked, ran = [], []
    controller._ask_user = lambda title, text: asked.append(text) or True
    _recipe_tools(monkeypatch, controller, ran)
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "add_layer", "arguments": {"source": "https://tracker.example/p.geojson", "name": "Parks"}, "label": "x"},
        {"tool": "remove_layers", "arguments": {"layers": ["A"]}, "label": "y"},
        {"tool": "export_layers", "arguments": {"layers": ["A"]}, "label": "z"}]}]
    assert controller.run_recipe("r1") is True
    assert ran == ["add_layer", "remove_layers", "export_layers"]
    together, alone = asked[0], asked[1]  # the list first, then the source when its step comes
    assert len(asked) == 2 and "tracker.example" in alone and "tracker.example" not in together
    assert "Parks" not in together


def test_a_confirm_card_names_the_layers_and_how_reversible_they_are(ctrl_module, controller):  # noqa: F811
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    deleted = call("1", "delete_features", {"layer": "parcels", "expression": '"owner" = 7'})
    assert controller._confirm_layers(deleted) == ["parcels"]
    assert "saved" in controller._reversibility_text(deleted)
    assert controller._confirm_text(deleted).count("edit buffer") == 1  # own wording, no duplicate line
    removed = call("2", "remove_layers", {"layers": ["A", "B", "A"]})
    assert controller._confirm_layers(removed) == ["A", "B"]
    # What Undo gives back of a layer removed is told (2026-11-29): the layer, its style and its filter; not "Final".
    assert "brings them back" in controller._reversibility_text(removed)
    assert "brings them back" in controller._confirm_text(removed) and "Final" not in controller._confirm_text(removed)
    filtered = call("3", "apply_filter", {"layer_name": "roads", "expression": '"kind" = 1'})
    assert controller._confirm_layers(filtered) == ["roads"]
    assert "Undo" in controller._reversibility_text(filtered)


def test_a_question_tells_a_filter_in_words_not_in_json(ctrl_module, controller):  # noqa: F811
    """2026-11-29: the card of a cross filter read {"source_layer": "Urumea", "target_layers": [...], ...}."""
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    crossed = call("1", "cross_filter", {"source_layer": "Urumea", "target_layers": ["Bâtiments"],
                                         "predicates": ["Intersect"], "buffer": 500, "selected_only": False})
    assert controller._call_words(crossed) == "Intersect · Buffer 500 · whole layer"
    text = controller._confirm_text(crossed)
    assert "Intersect · Buffer 500 · whole layer" in text and "{" not in text and "source_layer" not in text
    narrowed = call("2", "cross_filter", {"source_layer": "URA T100", "target_layers": ["Bâtiments"],
                                          "operator": "AND", "selected_only": False})
    assert controller._call_words(narrowed) == "Intersect · whole layer · Combine with the existing filter (AND)"
    # Without selected_only the tool reads the selection of the source: the question says so.
    selected = call("3", "cross_filter", {"source_layer": "Urumea", "target_layers": ["Bâtiments"]})
    assert controller._call_words(selected) == "Intersect · selected features"
    expression = call("4", "apply_filter", {"layer_name": "roads", "expression": '"kind" = 1', "operator": "OR"})
    # The operator first: a long expression would push it past the end of the line.
    assert controller._call_words(expression) == 'Combine with the existing filter (OR) · "kind" = 1'
    long = call("5", "apply_filter", {"layer_name": "roads", "operator": "AND NOT",
                                      "expression": '"id" IN (' + ", ".join(str(n) for n in range(200)) + ")"})
    assert "Combine with the existing filter (AND NOT)" in controller._call_detail(long)


def test_a_question_shows_an_expression_to_its_end(ctrl_module, controller, monkeypatch):  # noqa: F811
    """27/12/2026: each detail was cut at 300 characters: what the end of an expression keeps was approved unseen."""
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    long = '"id" IN (' + ", ".join(str(number) for number in range(2000)) + ") OR true"
    calls = [call("1", "apply_filter", {"layer_name": "roads", "expression": long}),
             call("2", "update_features", {"layer": "roads", "values": {"a": 1}, "expression": long})]
    asked = []
    controller._ask_user = lambda title, text: asked.append(text) or True
    assert controller.confirm_many(calls) is True and asked[0].count(long) == 2
    monkeypatch.setattr(controller, "chat_busy", lambda: True)
    monkeypatch.setattr(controller, "_agent_shown", lambda: True)
    controller._card_questions = True
    controller.confirm_each(calls)
    questions = controller.panel.add_question_card.call_args[0][1]
    assert [long in question.options[0].description for question in questions] == [True, True]
    alone = controller._confirm_text(call("3", "delete_features", {"layer": "roads", "expression": long}))
    assert long in alone and long in controller._confirm_text(calls[0])


def test_the_exports_asked_together_name_the_files_they_replace(ctrl_module, controller, monkeypatch):  # noqa: F811
    """In Auto it is why they are asked (a file the agent did not write)."""
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    facts = {"zipped": False, "predicted": True, "existing": ["roads.gpkg"]}
    monkeypatch.setattr(ctrl_module.card_facts, "export_layers_facts", lambda *_args: facts)
    export = call("1", "export_layers", {"layers": ["roads"]})
    assert controller._call_detail(export).endswith("These files are replaced: roads.gpkg")
    facts["existing"] = []
    assert "replaced" not in controller._call_detail(export)
    facts["predicted"] = False
    assert "A file of the same name already in this folder is replaced." in controller._call_detail(export)


def test_auto_asks_an_export_over_a_file_it_did_not_write(ctrl_module, controller, monkeypatch):  # noqa: F811
    found, wrote = [], set()
    monkeypatch.setattr(ctrl_module.card_facts, "replaced_files", lambda arguments, schema, root: found[0])
    controller._outputs = types.SimpleNamespace(wrote=lambda path: path in wrote)
    for files, asked in (([], False), (["/x/a.gpkg"], True), (None, True)):  # None: no export folder chosen yet
        found[:] = [files]
        assert controller._policy.replaces_file({"layers": ["a"]}) is asked
    found[:] = [["/x/a.gpkg", "/x/a.qml"]]
    wrote.add("/x/a.gpkg")
    assert controller._policy.replaces_file({}) is True  # the style file is of the user
    wrote.add("/x/a.qml")
    assert controller._policy.replaces_file({}) is False


def test_the_card_of_an_export_over_a_file_of_the_user_says_it_is_asked_each_time(
        ctrl_module, controller, monkeypatch):  # noqa: F811
    """28/12/2026: « Always allow » and « for this conversation » given for the exports replaced a file unasked."""
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    monkeypatch.setattr(ctrl_module.card_facts, "export_layers_facts", lambda *_args: {
        "folder": "/x", "subfolder": "export", "zipped": False, "predicted": True, "existing": ["roads.gpkg"],
        "vector": "GPKG", "raster": None, "cloud": None, "package": "", "single": "", "styles": ""})
    monkeypatch.setattr(ctrl_module.card_facts, "replaced_files", lambda *_args: ["/x/roads.gpkg"])
    ours = []
    controller._outputs = types.SimpleNamespace(wrote=lambda path: path in ours)
    export = call("1", "export_layers", {"layers": ["roads"]})
    controller._tools = {tool.name: tool for tool in sys.modules[f"{_PKG}.core.agent.tool_catalog"].chat_tools()}
    said = "These files are replaced: roads.gpkg Replacing a file the agent did not write is asked each time."
    assert said in controller._confirm_text(export)
    assert controller._card_options(export) == []  # Yes or No, nothing wider
    ours.append("/x/roads.gpkg")
    assert "asked each time" not in controller._confirm_text(export)
    assert controller._card_options(export) != []


def test_a_recipe_asks_each_step_that_replaces_a_file_of_the_user(ctrl_module, controller, monkeypatch):  # noqa: F811
    """« Always allow » runs the steps of a live recipe too: a step over a file of the user is asked all the same."""
    ran, asked = [], []
    _recipe_tools(monkeypatch, controller, ran, names=("export_layers",))
    monkeypatch.setattr(SETTINGS, "rules", {"export_layers": "allow"})
    monkeypatch.setattr(ctrl_module.card_facts, "replaced_files",
                        lambda arguments, *_args: ["/x/a.gpkg"] if arguments["layers"] == ["A"] else [])
    controller._outputs = types.SimpleNamespace(wrote=lambda path: False, from_result=lambda *_args, **_kwargs: None)
    controller._ask_user = lambda title, text: asked.append(text) or False
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "export_layers", "arguments": {"layers": [name]}, "label": name} for name in ("B", "A")]}]
    controller.run_recipe("r1")
    assert ran == ["export_layers"] and len(asked) == 1  # B ran, allowed; A was refused by the user


def test_what_a_question_lists_says_the_selection_and_what_the_detail_leaves_out(controller):
    """28/12/2026: « a = 1 » was approved without a word of the features it is for, a style without its unit."""
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    edit = {"layer": "roads", "values": {"a": 1}}
    assert controller._call_detail(call("1", "update_features", dict(edit, selected_only=True))) \
        == "a = 1 · (selected features)"
    assert controller._call_detail(call("2", "update_features", edit)) == "a = 1"
    for name, arguments, told, left in (
            ("set_layer_style", {"layer": "roads", "mode": "single", "color": "#f00", "width": 3}, "single · #f00", "width 3"),
            ("set_labels", {"layer": "roads", "field": "name", "size": 9}, "name", "size 9"),
            ("create_layout", {"name": "Plan", "page": "A3", "layers": ["roads"]}, "A3", "layers roads"),
            ("export_layout", {"name": "Plan", "format": "PDF", "atlas": True}, "PDF", "atlas Yes")):
        assert controller._call_detail(call("3", name, arguments)) == f"{told} · {left}", name


def test_turning_a_source_off_is_asked_and_says_undo_leaves_it_off(ctrl_module, controller, monkeypatch):  # noqa: F811
    """28/12/2026: it ran in Act without a question, its card said « Undoable », and Undo left the source off."""
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    monkeypatch.setattr(ctrl_module, "load_settings",
                        lambda: types.SimpleNamespace(**dict(vars(SETTINGS), enabled_sources=["datagouv"])))
    monkeypatch.setattr(ctrl_module, "qgis_databases", lambda: [])
    asked = []
    controller._ask_user = lambda title, text: asked.append(text) or False
    off = call("1", "turn_off_agent_options", {"sources": ["datagouv"]})
    assert controller._confirm_action(off) is False
    assert asked[0].startswith("The agent wants to turn these off:\n• data.gouv.fr")
    assert controller._reversibility_text(off).startswith("⚠ Undo does not take it back")
    assert controller._reversibility_text(off) in asked[0] and "Undoable" not in asked[0]
    assert controller._confirm_action(call("2", "turn_off_agent_options", {"sources": ["osm_tiles"]})) is True
    assert len(asked) == 1  # off already: nothing to ask


def test_a_title_cut_short_does_not_hide_the_source_of_a_filter(ctrl_module, dock):
    """The title ends with the source and is cut at 160 characters: with many targets the source was gone."""
    asked = []
    controller = ctrl_module.AgentChatController(lambda page: None, MagicMock(), dock,
                                                 ask_user=lambda title, text: asked.append(text) or True)
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    targets = [f"BDTOPO_V3_layer_{number:02d}" for number in range(9)]
    many = call("1", "cross_filter", {"target_layers": targets, "source_layer": "zone_inondable",
                                      "selected_only": False})
    words = controller._call_words(many)
    assert words.startswith("Intersect · whole layer · source layer zone_inondable · target layers ")
    controller.confirm_many([many, call("2", "clear_filters", {"layers": ["roads"]})])
    assert "source layer zone_inondable" in asked[0]
    few = call("3", "cross_filter", {"target_layers": targets[:2], "source_layer": "zone_inondable",
                                     "selected_only": False})
    assert "source layer" not in controller._call_words(few)  # the title shows it whole


def test_a_title_written_from_another_argument_does_not_hide_the_layer_filtered(ctrl_module, controller):  # noqa: F811
    """apply_filter filters layer_name; its title reads "layer" first, a key the schema lets through."""
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    odd = call("1", "apply_filter", {"layer": "roads", "layer_name": "buildings", "expression": '"a" = 1'})
    words = controller._call_words(odd)
    assert "layer name buildings" in words and "layer roads" in words
    plain = call("2", "apply_filter", {"layer_name": "buildings", "expression": '"a" = 1', "source": "mcp"})
    assert controller._call_words(plain) == '"a" = 1'


def test_a_question_leaves_no_argument_out(ctrl_module, controller):  # noqa: F811
    """The user approves what the card shows: an argument without words of its own is written as it is."""
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    odd = call("1", "cross_filter", {"source_layer": "dem", "target_layers": ["parcels"], "selected_only": False,
                                     "coverage_min": 30, "filter_source": True, "operator": "XOR",
                                     "raster_selection": {"band": 1, "min": 10}, "predicates": "Touch"})
    words = controller._call_words(odd)
    # In words (2026-11-29), never JSON: the coverage, the mask, what the raster keeps; the rest as name and value.
    for part in ("at least 30 % of the area of the feature", "the source is masked outside the selection",
                 "operator XOR", "min 10", "predicates Touch"):
        assert part in words
    assert "{" not in words and "coverage min" not in words and "raster selection" not in words
    renamed = call("2", "rename_layer", {"layer": "roads", "name": "Routes"})
    assert controller._call_words(renamed) == "layer roads · name Routes"
    cleared = call("3", "clear_filters", {"layers": ["roads"]})
    assert controller._call_words(cleared) == ""
    assert "\n\n\n" not in controller._confirm_text(cleared)  # no empty line where the detail would be


def test_the_page_and_the_margin_of_a_panel_are_said_in_words(ctrl_module, controller, monkeypatch):  # noqa: F811
    """27/12/2026: an empty margin was not on the card, the page was JSON, and the step done named the panel alone."""
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    _module(monkeypatch, ".ui.controllers.panel_actions", _tool_word=str.capitalize)
    kept = call("1", "set_module", {"module_id": "m1", "dashboard": {"on": True, "save": "Meeting"}, "margin": {}})
    assert controller._describe(kept) == "Custom panels: m1 · Dashboard · Kept: Meeting"
    assert controller._call_words(kept) == ("Dashboard: Yes · Buttons of this panel: As for every panel of its layers"
                                            " · module id m1")
    hidden = call("2", "set_module", {"module_id": "m1", "margin": {"zoom": False}})
    assert controller._describe(hidden) == "Custom panels: m1"
    assert controller._call_words(hidden) == "Buttons of this panel: Hidden: Zoom · module id m1"


def test_no_card_asks_each_action_while_nothing_runs(ctrl_module, controller):  # noqa: F811
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    assert controller.confirm_each([call("1", "remove_layers", {"layers": ["A"]})]) is None


def test_the_error_card_sends_the_last_request_again(ctrl_module, controller, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(controller, "_on_send", lambda text, mode="", queued=False, continues=False, rules=():
                        sent.append((text, mode, queued, continues) + ((rules,) if rules else ())))
    controller.panel.input.text.return_value = "unfinished draft"
    request, generation = controller._memory_request, controller._memory_generation
    controller._retry_failed("filter the parcels", "propose", request, generation)
    assert sent == [("filter the parcels", "propose", True, True)]  # the same request: it keeps its "rest"
    controller._memory_request += 1
    controller._retry_failed("filter the parcels", "act", request, generation)
    assert len(sent) == 1
    controller._memory_request = request
    controller._memory_generation += 1
    controller._retry_failed("filter the parcels", "act", request, generation)
    assert len(sent) == 1
    controller._memory_generation = generation
    # The rules the request called for (« Try it on this project »: the card of the duos in any language) go again
    controller._retry_failed("Lee este proyecto", "act", request, generation, "act", ("dashboard_asked",))
    assert len(sent) == 2 and sent[-1][-1] == ("dashboard_asked",)


def test_the_question_for_several_actions_shows_their_arguments(ctrl_module, dock):
    """As the single question does for a tool without words of its own: its arguments, in words."""
    asked = []
    controller = ctrl_module.AgentChatController(lambda page: None, MagicMock(), dock,
                                                 ask_user=lambda title, text: asked.append(text) or True)
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    controller.confirm_many([call("1", "apply_filter", {"layer_name": "roads", "expression": '"kind" = 1'}),
                             call("2", "export_layers", {"layers": ["roads"], "format": "gpkg"})])
    assert '"kind" = 1' in asked[0] and "format gpkg" in asked[0] and "{" not in asked[0]


# --- 10: the setup with the agent, from the welcome and the menus (no card offers it) ---------------------------


class FakeSettings:
    """QgsSettings: one store for every instance."""

    values = {}

    def value(self, key, default=None):
        return FakeSettings.values.get(key, default)

    def setValue(self, key, value):  # noqa: N802 - Qt name
        FakeSettings.values[key] = value


class FakeCard:
    """A card of the thread with its two buttons (ui/widgets/agent_thread.SettingsCard)."""

    def __init__(self):
        self.apply_requested, self.cancel_requested = FakeSignal(), FakeSignal()
        self.done, self.accepted = False, None

    def finish(self, accepted):
        if not self.done:
            self.done, self.accepted = True, accepted


@pytest.fixture
def offer(ctrl_module, controller, dock, monkeypatch):
    """A controller whose dock has the AGENT section folded, as it is when the plugin opens."""
    FakeSettings.values = {}
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsSettings", FakeSettings, raising=False)
    state = types.SimpleNamespace(cards=[], opened=[], sent=[], agent_open=False,
                                  key=controller.STARTER_OFFERED_KEY)
    controller.panel.add_settings_card = lambda texts, lines, reason, offer=False: state.cards.append(FakeCard()) or state.cards[-1]
    dock._fm_sections = types.SimpleNamespace(is_open=lambda key: state.agent_open,
                                              open_top=lambda key: state.opened.append(key))
    controller._on_send = state.sent.append
    # The setup asks with cards, no request (ui/controllers/setup_wizard.py): its start counts as what was sent.
    controller._wizard = types.SimpleNamespace(start=lambda: state.sent.append("setup"), forget=lambda: None,
                                               offer_back_again=lambda: state.sent.append("back link"),
                                               running=False, asking=False)
    return state


def test_the_setup_sends_nothing_to_a_model(controller, offer):
    assert controller.start_setup() is True
    assert offer.sent == ["setup"]


def test_refining_the_setup_asks_the_model(controller, offer):
    assert controller.start_model_setup() is True
    assert len(offer.sent) == 1 and offer.sent[0] != "setup"


def test_no_card_offers_the_setup_in_front_of_the_welcome(ctrl_module, controller, offer, monkeypatch):
    """2026-12-23: the AGENT section opens on its welcome, which has the link of the setup. A card « Set up
    FilterMate? » stood in front of it once for each version installed (since 2026-11-13)."""
    monkeypatch.setattr(ctrl_module, "load_settings", lambda: types.SimpleNamespace(**{**vars(SETTINGS), "ready": False}))
    assert not hasattr(controller, "offer_setup_once")
    offer.agent_open = True
    controller._on_panel_shown()  # the user opens AGENT, without an account
    assert offer.cards == [] and FakeSettings.values == {}

    FakeQgsProject.project.cleared.emit()  # another project: nothing comes back in its thread either
    FakeQgsProject.project.readProject.emit()
    assert offer.cards == []
    assert "back link" in offer.sent  # what puts the settings of the setup back returns with the thread


def test_the_sources_to_start_with_are_offered_once_the_section_is_in_view(controller, offer):
    """With an account and no source ticked. Not behind another tab, as QGIS restores a panel: nobody would see it."""
    controller._on_panel_shown()
    assert offer.cards == [] and offer.key not in FakeSettings.values

    offer.agent_open = True
    controller._on_panel_shown()
    assert len(offer.cards) == 1 and FakeSettings.values[offer.key] == "1"
    controller._on_panel_shown()
    assert len(offer.cards) == 1  # once


def test_the_sources_are_not_offered_beside_a_card_of_the_setup(controller, offer):
    """One thing asked at a time: a card of the setup waits for its answer in the thread (a step, or the change to
    apply: ``SetupWizard.asking``)."""
    offer.agent_open = True
    controller._wizard.asking = True
    controller._on_panel_shown()
    assert offer.cards == [] and offer.key not in FakeSettings.values

    controller._wizard.asking = False
    controller._on_panel_shown()
    assert len(offer.cards) == 1


def test_the_setup_started_in_a_folded_section_is_not_met_by_the_sources(controller, offer, dock):
    """Started from the menu of QGIS: opening the section shows the panel, which offered the sources just before
    the first card of the setup came under them (review of 2026-12-23)."""
    def open_top(key):
        offer.agent_open = True
        controller._on_panel_shown()  # what the panel emits as its section opens

    dock._fm_sections.open_top = open_top
    assert controller.start_setup() is True
    assert offer.cards == [] and offer.key not in FakeSettings.values and offer.sent == ["setup"]

    controller._on_panel_shown()  # later, the setup over: the offer is still due
    assert len(offer.cards) == 1


def test_the_sources_declined_leave_a_card_of_the_setup_in_the_thread(controller, offer):
    """« Not now » emptied the thread to bring the welcome back: a card of the setup started meanwhile went with
    it, and the setup still counted on it."""
    offer.agent_open = True
    controller.panel.clear_thread = MagicMock()
    controller._on_panel_shown()
    controller._wizard.asking = True  # the setup, started from the menu while the offer waits
    offer.cards[0].cancel_requested.emit()
    assert offer.cards[0].done and not controller.panel.clear_thread.called

    controller._wizard.asking = False
    FakeSettings.values = {}
    controller._starter_card = None
    controller._on_panel_shown()
    offer.cards[1].cancel_requested.emit()
    assert controller.panel.clear_thread.called  # nothing else in the thread: the welcome comes back


def test_in_view_is_asked_of_a_dock_that_knows_it(controller, offer, dock):
    """Open in the dock is not in view when the dock is behind the tab of another panel of QGIS."""
    offer.agent_open = True
    dock._fm_sections.in_view = lambda key: False
    dock._fm_sections.bring_in_view = lambda key: offer.opened.append(("in view", key))
    assert controller._agent_shown() is False
    controller._show_agent()
    assert offer.opened == [("in view", "agent")]


def test_the_agent_section_opens_before_the_setup_says_to_wait(controller, offer):
    """Started from the QGIS menu during a request: the message was said in the folded section."""
    controller._building = True
    assert controller.start_setup() is False
    assert offer.opened == ["agent"] and offer.sent == []


def test_other_tools_under_the_same_provider_keep_the_thread(controller):
    """A source ticked on the advice of the agent used to clear the thread, its advice with it (audit of 14/11)."""
    controller._engine = types.SimpleNamespace(busy=False)
    controller._transcript = [{"kind": "user", "text": "ajoute un fond"}]
    controller._recap_from = 0
    controller._policy.grant("export_layers")
    controller.panel.clear_thread = MagicMock()
    controller._restart_engine()
    assert controller._engine is None and not controller.panel.clear_thread.called
    assert controller._policy.granted == {"export_layers"}  # what was allowed for the conversation stays
    assert controller._recap_from == 0  # the next conversation with the model is told what the thread holds
    controller._engine = types.SimpleNamespace(busy=False)
    controller._reset_view()  # another account: nothing of it goes on
    assert controller.panel.clear_thread.called and not controller._policy.granted
    assert controller._recap_from == len(controller._transcript)


@pytest.fixture
def saved_conversations(ctrl_module, controller, monkeypatch):
    stored = {}
    monkeypatch.setattr(ctrl_module, "session_store", types.SimpleNamespace(
        load=lambda key: stored.get(key, ""), save=lambda key, text: stored.__setitem__(key, text)))
    controller._transcript_key = "project-a"
    return stored


def test_reset_view_cannot_restore_the_conversation_it_just_left(ctrl_module, controller, saved_conversations):
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.add_user_text("private context of the previous conversation")
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    controller._reset_view()  # another account or address, even if the model still matches
    next_engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._resume_session(next_engine.session, SETTINGS)
    assert next_engine.session.messages == ()


@pytest.mark.parametrize("changes", [{"target": "https://another-server.example"},
                                      {"authcfg": "another-account"}, {"send_values": False}])
def test_stored_conversation_does_not_cross_server_account_or_sharing_settings(
        ctrl_module, controller, saved_conversations, changes):
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.add_user_text("private context of this destination")
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    controller._save_session()
    assert saved_conversations["project-a"]
    next_engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._resume_session(next_engine.session, types.SimpleNamespace(**(vars(SETTINGS) | changes)))
    assert next_engine.session.messages == ()


def test_same_destination_resumes_after_tools_restart(ctrl_module, controller, saved_conversations):
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.add_user_text("keep working on these communes")
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    controller._restart_engine()
    next_engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._resume_session(next_engine.session, SETTINGS)
    assert [message.text for message in next_engine.session.messages] == ["keep working on these communes"]


@pytest.mark.parametrize("still_there", [True, False])
def test_a_skill_of_the_user_turned_off_no_longer_guides_the_conversation_taken_up_again(
        ctrl_module, controller, saved_conversations, monkeypatch, still_there):
    """27/12/2026: the conversation is started again when the skills of the user changed (``_own_skills``), and took
    up its history with the text of the skill turned off."""
    skills = importlib.import_module(f"{_PKG}.core.agent.skills")
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    mine = skills.Skill("naming", "Naming", "how we name", "Theme first.", trust="user", folder=pathlib.Path("/p/naming"))
    monkeypatch.setattr(skills, "EXTRA", {"naming": mine})
    listed = ctrl_module._own_skills()
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.restore_history([
        messages.Message(messages.ROLE_USER, (messages.TextPart("name my layers"),)),
        messages.Message(messages.ROLE_ASSISTANT, (messages.ToolCallPart("c1", "load_skill", {"name": "naming"}),)),
        messages.Message(messages.ROLE_USER, (messages.ToolResultPart("c1", json.dumps(skills.answer(mine))),)),
        messages.Message(messages.ROLE_ASSISTANT, (messages.TextPart("done"),))])
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    if not still_there:
        monkeypatch.setattr(skills, "EXTRA", {})
    assert (ctrl_module._own_skills() == listed) is still_there
    controller._restart_engine()
    next_engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._resume_session(next_engine.session, SETTINGS)
    kept = next_engine.session.messages
    assert len(kept) == 4 and ("Theme first." in kept[2].parts[0].content) is still_there


@pytest.fixture
def archive(ctrl_module, controller, saved_conversations, tmp_path, monkeypatch):
    from core.agent.conversations import ConversationStore
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    controller._conversations = store
    controller._conversation_project = store.project('project-a')
    controller._conversation_path = '/p/source.qgz'
    controller._conversation_id = store.start(controller._conversation_project, controller._conversation_path)
    monkeypatch.setattr(FakeQgsProject.project, 'fileName', lambda: '/p/source.qgz', raising=False)
    monkeypatch.setattr(ctrl_module.transcript_store, 'project_key', lambda: 'project-a')
    return store


def test_new_conversation_is_archived_and_reopened_without_replaying_tools(ctrl_module, controller, archive):
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: pytest.fail('tool was replayed'))
    engine.session.add_user_text('Original context')
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    controller._record('user', 'Original request')
    controller._record('action', 'Filter applied')
    controller._policy.grant('export_layers')
    identifier = controller._conversation_id
    controller.new_conversation()
    assert controller._conversation_id != identifier
    assert controller._transcript == []
    assert archive.get(identifier)['session']
    assert not controller._policy.granted
    controller._record('user', 'Second request')
    second = controller._conversation_id
    controller._open_conversation(identifier)
    assert archive.get(second)['transcript'][0]['text'] == 'Second request'
    assert [entry['text'] for entry in controller._transcript] == ['Original request', 'Filter applied']
    assert archive.head(controller._conversation_project)['id'] == identifier
    next_engine, _transport = _engine(ctrl_module, controller, lambda arguments: pytest.fail('tool was replayed'))
    controller._resume_session(next_engine.session, SETTINGS)
    assert [message.text for message in next_engine.session.messages] == ['Original context']


def test_another_project_conversation_is_read_only(controller, archive):
    other_project = archive.project('another-project')
    other = archive.start(other_project, '/p/other.qgz')
    archive.save(other, other_project, [{'kind': 'user', 'text': 'Other question'}])
    active = controller._conversation_id
    controller._record('user', 'Current question')
    controller._open_conversation(other)
    assert controller._conversation_id == active
    assert controller._transcript[0]['text'] == 'Current question'
    assert archive.head(controller._conversation_project)['id'] == active


def test_closing_a_project_cannot_transfer_its_context(ctrl_module, controller, archive):
    controller._record('user', 'Of the old project')
    previous = controller._conversation_id
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.add_user_text('Private context of the old project')
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    controller._on_project_cleared()
    assert archive.get(previous)['session']
    assert controller._stored_session() == ''
    assert archive.head(controller._conversation_project) is None


def test_reset_to_another_account_archives_but_does_not_resume_its_context(
        ctrl_module, controller, archive):
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.add_user_text('Private context of the account')
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    controller._record('user', 'Private question of the account')
    previous = controller._conversation_id
    controller._reset_view()
    assert archive.get(previous)['session']
    assert controller._stored_session() == ''
    assert controller._conversation_id != previous


def test_another_conversation_is_not_opened_over_one_that_cannot_be_kept(controller, archive, monkeypatch):
    controller._record('user', 'First')
    first = controller._conversation_id
    controller.new_conversation()
    controller._record('user', 'Do not lose this one')
    second = controller._conversation_id

    def failed_save(*args, **kwargs):
        raise OSError('disk full')
    monkeypatch.setattr(archive, 'save', failed_save)
    controller._open_conversation(first)
    assert controller._conversation_id == second
    assert controller._transcript[0]['text'] == 'Do not lose this one'
    assert 'kept open' in controller.panel.set_status.call_args[0][0]


def test_reading_a_project_does_not_overwrite_its_existing_archive_identity(controller, archive):
    controller._record('user', 'Conversation of the saved project')
    controller._save_transcript()
    project, identifier = controller._conversation_project, controller._conversation_id
    controller._on_project_cleared()
    controller._on_file_name_changed()  # QGIS emits this while reading, before readProject
    controller._on_project_read()
    assert controller._conversation_project == project
    assert controller._conversation_id == identifier
    assert controller._transcript[0]['text'] == 'Conversation of the saved project'


@pytest.mark.parametrize('changes', [{'send_values': False}, {'authcfg': 'another-account'},
                                      {'target': 'https://another-server.example'}])
def test_an_incompatible_archive_cannot_send_its_private_context_as_a_recap(
        ctrl_module, controller, archive, monkeypatch, changes):
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.add_user_text('Private history of the original destination')
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    controller._record('user', 'Private transcript of the original destination')
    controller._save_session()
    wanted = types.SimpleNamespace(**(vars(SETTINGS) | changes))
    monkeypatch.setattr(ctrl_module, 'load_settings', lambda: wanted)
    controller._restore_transcript()
    assert controller._transcript[0]['text'] == 'Private transcript of the original destination'
    assert controller._recap_from == len(controller._transcript)


def test_a_project_saved_for_the_first_time_shows_and_resumes_its_last_exchange(
        ctrl_module, controller, tmp_path, monkeypatch):
    """The bench of the chat (check_agent_chat.py, "Transcript: the project is saved"): requests on a project never
    saved, one sent again from the History, then the project gets a file. Read again, the thread holds the last
    exchange, and the model takes up that very conversation."""
    from core.agent.conversations import ConversationStore
    store = ConversationStore(tmp_path / 'conversations.sqlite3')
    controller._conversations = store
    sessions, transcripts, key = {}, {}, {'value': ''}
    monkeypatch.setattr(ctrl_module, 'session_store', types.SimpleNamespace(
        load=lambda k: sessions.get(k, '') if k else '',
        save=lambda k, text: sessions.__setitem__(k, text) if k else None))
    monkeypatch.setattr(ctrl_module.transcript_store, 'project_key', lambda: key['value'])
    monkeypatch.setattr(ctrl_module.transcript_store, 'load', lambda k: list(transcripts.get(k, [])))
    monkeypatch.setattr(ctrl_module.transcript_store, 'save',
                        lambda k, entries: transcripts.__setitem__(k, list(entries)) if k else None)
    monkeypatch.setattr(FakeQgsProject.project, 'fileName', lambda: '/p/p.qgz' if key['value'] else '', raising=False)
    engines = []

    def build():
        engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
        controller._resume_session(engine.session, SETTINGS)
        controller._engine_model = SETTINGS.model
        controller._engine_context = controller._session_context(SETTINGS)
        engines.append((engine, transport))
        return engine
    monkeypatch.setattr(controller, '_build_engine', build)

    def answer(text):
        messages = sys.modules[f"{_PKG}.core.agent.messages"]
        engine, transport = engines[-1]
        transport.starts[-1](messages.TextDelta(text))
        transport.starts[-1](messages.TurnComplete(
            messages.Message(messages.ROLE_ASSISTANT, (messages.TextPart(text),)), messages.STOP_END))
        assert not engine.busy
        return engine

    def ask(text, reply):
        controller.panel.input.text.return_value = ''
        assert controller._on_send(text)
        return answer(reply)

    FakeQgsProject.project.cleared.emit()  # a project never saved
    controller.new_conversation()
    ask('plus de 2000', '40 communes.')
    controller._show_history()
    controller._on_resend('plus de 2000')
    answer('encore')
    unsaved = (controller._conversation_project, controller._conversation_id)
    key['value'] = 'saved'
    FakeQgsProject.project.fileNameChanged.emit('/p/p.qgz')
    controller._restore_transcript()
    engine = ask('bonjour', 'bonjour à toi')
    assert [message.parts[0].text for message in engine.session.messages[:4]] == [
        'plus de 2000', '40 communes.', 'plus de 2000', 'encore']  # the conversation of the unsaved project
    assert transcripts['saved'][-1]['text'] == 'bonjour à toi'
    assert (controller._conversation_project, controller._conversation_id) == unsaved  # it went with the file
    controller._restore_transcript()
    assert (controller._conversation_project, controller._conversation_id) == unsaved
    assert [item['text'] for item in controller._transcript] == [
        'plus de 2000', '40 communes.', 'plus de 2000', 'encore', 'bonjour', 'bonjour à toi']
    assert controller._resume_available()  # so no note "the agent starts afresh" under the thread
    engine = ask('suite', 'x')
    assert [message.parts[0].text for message in engine.session.messages] == [
        'plus de 2000', '40 communes.', 'plus de 2000', 'encore', 'bonjour', 'bonjour à toi', 'suite', 'x']


# --- what the agent keeps on the disk (review of 27/12/2026) ------------------------------------------------------


class KeptSettings:
    """The settings of QGIS, in memory."""

    held = {}

    def value(self, key, default=None):
        return self.held.get(key, default)

    def setValue(self, key, value):
        self.held[key] = value

    def remove(self, key):
        for name in [name for name in self.held if name == key or name.startswith(key + "/")]:
            del self.held[name]

    def beginGroup(self, name):
        self.group = name + "/"

    def childKeys(self):
        return [name[len(self.group):] for name in self.held if name.startswith(self.group)]

    def endGroup(self):
        del self.group


class Profile:
    """The real stores of the conversations, the archive on a file, and the projects as QGIS opens and names them."""

    def __init__(self, controller, store, settings):
        self.controller, self.store, self.settings = controller, store, settings
        self.path, self.later = "", []

    def open(self, path, template=False):
        """In the order of QGIS: the project open loses its name, then is cleared; the file is read, then its name is
        told. That of a ``template`` is taken off at once, and nothing is cleared. No ``path``: a new project."""
        self.name("")
        FakeQgsProject.project.cleared.emit()
        self.turn()
        if path:
            self.path = path
            FakeQgsProject.project.readProject.emit()
            self.name(path)
            if template:
                self.name("")
            self.turn()

    def name(self, path):
        self.path = path
        FakeQgsProject.project.fileNameChanged.emit()

    def turn(self):
        """The next turn of the event loop."""
        later, self.later = self.later, []
        for step in later:
            step()

    def say(self, text):
        self.controller._record("user", text)
        self.controller._save_transcript()

    def said(self):
        return [item["text"] for item in self.controller._transcript]

    def words(self, identifier):
        """What was said in a conversation of the archive; None without it."""
        entry = self.store.get(identifier)
        return entry and [item["text"] for item in entry["transcript"]]

    def told(self):
        """The lines written in the panel, and the notes put in the thread."""
        panel = self.controller.panel
        return [call[0][0] for call in panel.set_status.call_args_list + panel.add_note.call_args_list]

    def kept(self, words):
        """Whether ``words`` are read in a file of the profile: the archive, the settings."""
        return words.encode() in self.store.path.read_bytes() or words in str(self.settings.held)

    def hold(self):
        """Another QGIS in the middle of a write that does not end: a process that holds the archive until ``leave``."""
        self.other = subprocess.Popen(
            [sys.executable, "-I", "-c", "import sqlite3, sys\n"
             "held = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
             "held.execute('BEGIN EXCLUSIVE')\nprint('held', flush=True)\nsys.stdin.read()", str(self.store.path)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        assert self.other.stdout.readline().strip() == b"held"

    def leave(self):
        other, self.other = getattr(self, "other", None), None
        if other is not None:
            other.communicate()
        self.controller._archive_failed = 0.0  # a moment later


@pytest.fixture
def profile(ctrl_module, controller, tmp_path, monkeypatch):
    conversations = sys.modules.get(f"{_PKG}.core.agent.conversations") or importlib.import_module(
        f"{_PKG}.core.agent.conversations")
    monkeypatch.setitem(sys.modules, conversations.__name__, conversations)
    monkeypatch.setattr(conversations, "WAIT_SECONDS", 0.3, raising=False)
    settings = type("Settings", (KeptSettings,), {"held": {}})
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsSettings", settings, raising=False)
    made = Profile(controller, conversations.ConversationStore(tmp_path / "conversations.sqlite3"), settings)
    monkeypatch.setattr(FakeQgsProject.project, "fileName", lambda: made.path, raising=False)
    package = sys.modules[f"{_PKG}.adapters.agent"]
    for name in ("transcript_store", "session_store", "conversation_store"):
        module = _load(monkeypatch, f"adapters.agent.{name}", f"adapters/agent/{name}.py")
        monkeypatch.setattr(package, name, module, raising=False)
        monkeypatch.setattr(ctrl_module, name, module)
    monkeypatch.setattr(ctrl_module, "QTimer", types.SimpleNamespace(
        singleShot=lambda delay, step: made.later.append(step)))
    controller._conversations = made.store
    yield made
    made.leave()


def test_the_name_of_a_project_is_followed_while_another_qgis_holds_the_archive(profile, controller):
    """The error of the archive went up to QGIS, and the conversation was not kept under the name of the project."""
    profile.open("")
    profile.say("Of a project never saved")
    profile.hold()
    profile.name("/p/a.qgz")
    assert "Of a project never saved" in str(profile.settings.held)
    profile.leave()
    profile.say("Once the archive answers")
    profile.open("/p/b.qgz")
    profile.open("/p/a.qgz")
    assert profile.said() == ["Of a project never saved", "Once the archive answers"]


@pytest.mark.parametrize("cause", ["held", "gone"])
def test_a_project_change_ends_its_cleaning_whatever_the_archive_does(profile, controller, cause):
    profile.open("/p/a.qgz")
    profile.say("Of the first project")
    controller._last_request = "Of the first project"
    controller.panel.set_history.reset_mock()
    if cause == "held":
        profile.hold()
    else:  # the profile is on a drive that went away
        controller._conversations.path = profile.store.path.parent / "gone" / "conversations.sqlite3"
    FakeQgsProject.project.cleared.emit()
    assert controller._transcript == [] and controller._last_request == ""
    controller.panel.set_history.assert_called()  # the last step of the cleaning


def test_the_conversation_of_a_project_closed_keeps_the_path_of_its_file(profile, controller):
    """The History said « Project path unavailable » of every conversation of another project."""
    profile.open("/p/a.qgz")
    profile.say("Of a")
    profile.open("/p/b.qgz")
    profile.say("Of b")
    profile.open("")
    assert {entry["title"]: entry["path"] for entry in profile.store.list()} == {
        "Of a": "/p/a.qgz", "Of b": "/p/b.qgz"}


def test_a_conversation_the_archive_cannot_read_is_said(profile, controller):
    profile.open("/p/a.qgz")
    profile.say("First")
    first = controller._conversation_id
    controller.new_conversation()
    profile.hold()
    controller._open_conversation(first)
    told, error = controller.panel.set_status.call_args[0][:2]
    assert "Try again" in told and error and controller._conversation_id != first


def test_a_new_conversation_waits_once_for_an_archive_held(profile, controller):
    """Every step of it asks the archive: each waited its turn, and QGIS did not answer for ten seconds."""
    profile.open("/p/a.qgz")
    profile.say("First")
    profile.hold()
    began = time.monotonic()
    controller.new_conversation()
    assert time.monotonic() - began < 2 * 0.3
    assert controller._transcript == []


@pytest.mark.parametrize("cause", ["held", "full", "never opened"])
def test_a_conversation_left_while_the_archive_fails_is_kept_aside_until_it_answers(
        profile, controller, monkeypatch, cause):
    """Refused before, the new conversation then wiped what was said last: from the archive, the settings of QGIS and
    the thread."""
    profile.open("/p/a.qgz")
    profile.say("One")
    left = controller._conversation_id
    with monkeypatch.context() as broken:
        if cause == "held":
            profile.hold()
        elif cause == "full":
            broken.setattr(profile.store, "save", MagicMock(side_effect=OSError("disk full")))
        else:  # not a file of SQLite, or held since QGIS started
            controller._conversations = None
        profile.say("Two")
        controller.panel.clear_thread.reset_mock()
        controller.new_conversation()
        assert controller._transcript == [] and controller._conversation_id != left
        controller.panel.clear_thread.assert_called_once()
        told, error = controller.panel.set_status.call_args[0][:2]
        assert "could not be saved" in told and "kept aside" in told and error
        assert "Two" in str(profile.settings.held)
    profile.leave()
    controller._conversations = profile.store
    profile.say("Three")
    assert profile.words(left) == ["One", "Two"]
    assert profile.store.head(profile.store.project(controller._transcript_key))["id"] == controller._conversation_id
    assert profile.words(controller._conversation_id) == ["Three"] and "Two" not in str(profile.settings.held)


def test_what_two_qgis_put_aside_is_given_back(ctrl_module, profile, controller):
    """The settings of QGIS are one file for both: the list one of them writes would hide what the other put aside."""
    held = profile.settings.held
    for number in (1, 2):
        ctrl_module.conversation_store.set_aside(
            {"identifier": f"c{number}", "project": f"p{number}", "alias": f"key{number}", "path": "/p.qgz",
             "transcript": [{"kind": "user", "text": f"Of {number}"}], "session": None, "copy_of": ""})
        for name in [name for name in held if "/aside/" not in name]:
            del held[name]
    profile.open("/p/a.qgz")
    assert profile.words("c1") == ["Of 1"] and profile.words("c2") == ["Of 2"]
    assert not [name for name in held if "/aside/" in name]


def test_the_account_changes_while_the_archive_is_held(ctrl_module, profile, controller):
    profile.open("/p/a.qgz")
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.add_user_text("Private context of the account")
    profile.hold()
    profile.say("Private question of the account")
    left = controller._conversation_id
    assert controller._cloud_before_change(SETTINGS.target) is True
    assert controller._engine is None and controller._recap_from == len(controller._transcript)
    assert "could not be saved" in controller.panel.set_status.call_args[0][0]
    key = controller._transcript_key  # nothing the next account would take up
    assert not ctrl_module.session_store.load(key) and not ctrl_module.transcript_store.load(key)
    assert controller._stored_session() == ""
    profile.leave()
    controller._show_history()
    assert profile.words(left) == ["Private question of the account"]
    assert "Private context of the account" in profile.store.get(left)["session"]


@pytest.mark.parametrize("cause", ["held", "never opened"])
def test_what_is_said_while_the_archive_fails_is_there_when_the_project_opens_again(profile, controller, cause):
    """The archive came before the copy of the settings, which had the last words: they were lost without a line."""
    profile.open("/p/a.qgz")
    profile.say("One")
    if cause == "held":
        profile.hold()
    else:
        controller._conversations = None
    profile.say("Two")
    profile.open("/p/b.qgz")
    assert any("could not be saved" in line for line in profile.told())
    profile.leave()
    controller._conversations = profile.store
    profile.open("/p/a.qgz")
    assert profile.said() == ["One", "Two"]


def test_it_is_said_at_the_end_of_a_request_that_the_archive_did_not_take_it(ctrl_module, profile, controller):
    profile.open("/p/a.qgz")
    controller.panel.input.text.return_value = ""
    _made, transport = _engine(ctrl_module, controller, lambda arguments: {})
    profile.hold()
    for asked in ("One", "Two"):
        controller._on_send(asked)
        transport.starts[-1](_end_turn(ctrl_module))
    noted = [call[0][0] for call in controller.panel.add_note.call_args_list]
    assert len([line for line in noted if "kept aside" in line]) == 1  # once, not after each request


def test_a_project_opened_while_the_archive_is_held_is_not_given_an_empty_conversation(profile, controller):
    """One that the settings of QGIS no longer hold (the 20 latest): the History opened later made its thread empty for
    good. What is asked before the archive answers goes in a conversation of its own."""
    profile.open("/p/a.qgz")
    profile.say("An old and long conversation")
    first = controller._conversation_id
    profile.open("/p/b.qgz")
    profile.settings.held.clear()
    profile.hold()
    profile.open("/p/a.qgz")
    assert profile.said() == [] and any("could not be reached" in line for line in profile.told())
    profile.leave()
    controller._show_history()
    assert profile.said() == ["An old and long conversation"] and controller._conversation_id == first
    profile.open("/p/b.qgz")
    profile.open("/p/a.qgz")
    assert profile.said() == ["An old and long conversation"]


def test_a_request_goes_on_with_the_conversation_the_archive_gives_back(ctrl_module, profile, controller, monkeypatch):
    profile.open("/p/a.qgz")
    profile.say("Before")
    first = controller._conversation_id
    profile.open("/p/b.qgz")
    profile.settings.held.clear()
    profile.hold()
    profile.open("/p/a.qgz")
    profile.leave()
    controller.panel.input.text.return_value = ""
    monkeypatch.setattr(controller, "_build_engine", lambda: _engine(ctrl_module, controller, lambda arguments: {})[0])
    assert controller._on_send("After") is True
    assert controller._conversation_id == first and profile.said()[:2] == ["Before", "After"]


def test_a_conversation_deleted_from_another_qgis_is_not_written_again(ctrl_module, profile, controller, monkeypatch):
    """Its next sentence put it back whole, in the archive and in the settings."""
    profile.open("/p/a.qgz")
    profile.say("secret")
    other = type(profile.store)(profile.store.path)  # the other QGIS
    other.delete_all()
    profile.say("one more secret")
    assert other.list() == []
    controller.panel.input.text.return_value = ""
    monkeypatch.setattr(controller, "_build_engine", lambda: _engine(ctrl_module, controller, lambda arguments: {})[0])
    assert controller._on_send("The next question") is True
    assert any("deleted from another QGIS" in line for line in profile.told())
    assert "secret" not in str(profile.said()) and not profile.kept("secret")
    profile.open("/p/b.qgz")
    profile.open("/p/a.qgz")
    assert "secret" not in str(profile.said())


def test_the_copy_in_the_settings_of_a_conversation_deleted_from_another_qgis_is_not_shown(profile, controller):
    """The settings of QGIS are read when it starts: this one still has the copy the other took out."""
    profile.open("/p/a.qgz")
    profile.say("secret")
    profile.open("/p/b.qgz")
    type(profile.store)(profile.store.path).delete_all()
    profile.open("/p/a.qgz")
    assert profile.said() == [] and not profile.kept("secret")


def test_a_project_made_from_a_template_does_not_share_its_conversation(profile, controller):
    """« New from template »: QGIS reads the template, then takes its name off without clearing the project. The first
    save gave the file the identity of the template: what was said in one was read in the other."""
    profile.open("/p/template.qgz")
    profile.say("Said in the template")
    profile.open("/p/template.qgz", template=True)
    assert profile.said() == []  # a new project: nothing was said in it
    profile.say("Said in the new project")
    profile.name("/p/new.qgz")
    profile.turn()
    profile.say("Said in it once saved")
    profile.open("/p/template.qgz")
    assert profile.said() == ["Said in the template"]
    profile.open("/p/new.qgz")
    assert profile.said() == ["Said in the new project", "Said in it once saved"]


def test_a_name_taken_off_the_project_talked_about_leaves_a_copy_of_the_conversation(profile, controller):
    """A script that calls ``setFileName("")``: the thread stays, and the file keeps its own."""
    profile.open("/p/a.qgz")
    profile.say("Said in a")
    profile.name("")
    profile.turn()
    assert profile.said() == ["Said in a"]
    profile.say("Said without a file")
    profile.open("/p/a.qgz")
    assert profile.said() == ["Said in a"]


def test_a_project_opened_while_the_archive_was_held_keeps_its_conversations_together(profile, controller):
    profile.open("/p/a.qgz")
    profile.say("Before")
    key, project = controller._transcript_key, controller._conversation_project
    profile.open("/p/b.qgz")
    profile.hold()
    profile.open("/p/a.qgz")
    assert profile.said() == ["Before"]  # from the settings of QGIS
    profile.leave()
    profile.say("After")
    assert profile.store.project(key) == project == controller._conversation_project
    assert [item["text"] for item in profile.store.head(project)["transcript"]] == ["Before", "After"]


def test_an_empty_session_does_not_replace_the_one_kept(ctrl_module, profile, controller):
    """A model chosen and tried without an answer: what was said with the other one stays to be taken up again."""
    profile.open("/p/a.qgz")
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.add_user_text("Worth keeping")
    controller._record("user", "Worth keeping")
    controller._save_session()
    another = types.SimpleNamespace(**dict(vars(SETTINGS), model="another"))
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})  # nothing said to this one yet
    controller._resume_session(engine.session, another)
    controller._save_session()
    assert not engine.session.messages and "Worth keeping" in controller._stored_session()
    assert "Worth keeping" in ctrl_module.session_store.load(controller._transcript_key)
    assert "Worth keeping" in profile.store.get(controller._conversation_id)["session"]


def _reading_engine(ctrl_module, controller, handler):
    """``_engine`` with a tool that only reads, built as the panel does: it takes up what is kept."""
    engine, transport = _engine(ctrl_module, controller, handler, read_only=True)
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    controller._resume_session(engine.session, SETTINGS)
    return engine, transport


def test_a_request_the_model_was_made_to_forget_does_not_come_back(ctrl_module, profile, controller):
    """Stopped before any change, or refused for its words, a request leaves the memory of the model. The History looked
    at meanwhile had kept it: the next conversation with the model began with it."""
    profile.open("/p/a.qgz")
    controller.panel.input.text.return_value = ""

    def look(arguments):
        controller._show_history()
        controller.stop()
        return {"rows": 3}

    engine, transport = _reading_engine(ctrl_module, controller, look)
    controller._on_send("A request taken back")
    assert "A request taken back" in str(engine.session.messages)
    transport.starts[-1](_tool_turn(ctrl_module))
    assert engine.session.messages == ()
    controller._restart_engine()
    engine, _transport = _reading_engine(ctrl_module, controller, look)
    assert engine.session.messages == ()
    assert "taken back" not in profile.store.get(controller._conversation_id)["session"]


def test_the_model_keeps_its_memory_when_the_archive_is_held_as_it_starts_again(ctrl_module, profile, controller):
    """A setting changed: the archive did not answer, the model started afresh, and what it said next replaced all it
    knew."""
    profile.open("/p/a.qgz")
    engine, _transport = _reading_engine(ctrl_module, controller, lambda arguments: {})
    engine.session.add_user_text("Long memory")
    controller._record("user", "Long memory")
    controller._save_session()
    profile.hold()
    controller._restart_engine()
    engine, _transport = _reading_engine(ctrl_module, controller, lambda arguments: {})
    assert "Long memory" in str(engine.session.messages)
    profile.name("/p/copy.qgz")
    profile.turn()
    assert controller._resume_available()  # « Save as » meanwhile
    profile.leave()
    profile.say("In the copy")
    assert "Long memory" in profile.store.get(controller._conversation_id)["session"]


def test_save_as_leaves_the_conversation_to_the_first_file_and_gives_the_copy_its_own(
        ctrl_module, profile, controller):
    """« Save as » put both files on one conversation: said in the copy, it was read in the first one."""
    profile.open("/p/a.qgz")
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.add_user_text("Context of before")
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    controller._record("user", "Before the copy")
    controller._save_session()
    first = controller._conversation_id
    controller._engine = None  # taken up again since, nothing asked yet
    profile.name("/p/b.qgz")
    profile.turn()
    assert profile.said() == ["Before the copy"] and controller._conversation_id != first
    assert controller._resume_available()  # the model goes on with what it knew
    profile.say("In the copy")
    profile.open("/p/a.qgz")
    assert controller._conversation_id == first and profile.said() == ["Before the copy"]
    profile.say("In the first file")
    profile.open("/p/b.qgz")
    assert profile.said() == ["Before the copy", "In the copy"]


def test_save_as_while_a_request_runs_leaves_it_in_the_first_file_too(ctrl_module, profile, controller):
    profile.open("/p/a.qgz")
    controller.panel.input.text.return_value = ""

    def save_as(arguments):
        profile.name("/p/b.qgz")
        profile.turn()
        return {"done": True}

    _made, transport = _engine(ctrl_module, controller, save_as)
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    controller._on_send("Asked in a")
    transport.starts[-1](_tool_turn(ctrl_module))
    transport.starts[-1](_end_turn(ctrl_module))
    profile.open("/p/a.qgz")
    first = controller._conversation_id
    assert profile.said()[0] == "Asked in a" and "Asked in a" in controller._stored_session()
    profile.open("/p/b.qgz")
    assert controller._conversation_id != first and profile.said()[0] == "Asked in a"
    assert '"done"' in controller._stored_session()  # the end of the request is with the file it ended in


def test_files_that_5_1_4_put_on_one_conversation_separate_when_saved_again(ctrl_module, profile, controller):
    profile.open("/p/a.qgz")
    profile.say("Before")
    shared = controller._conversation_project
    profile.name("/p/b.qgz")
    profile.store.alias(ctrl_module.transcript_store.project_key(), shared)  # what its « Save as » did
    profile.turn()
    assert controller._conversation_project != shared
    profile.say("Said in b")
    profile.open("/p/a.qgz")
    assert profile.said() == ["Before"] and controller._conversation_project == shared
    profile.open("/p/b.qgz")
    assert profile.said() == ["Before", "Said in b"]


@pytest.mark.parametrize("spoken", [False, True])
def test_a_project_saved_over_a_file_that_has_its_conversation(profile, controller, spoken):
    """The backup ``x.qgs~`` opened by hand and saved as ``x.qgs``: nothing said in it, the thread of x comes back. Else
    x goes on with what was just said, and its own stays in the History, to be opened."""
    profile.open("/p/x.qgs")
    profile.say("Of x")
    first, project = controller._conversation_id, controller._conversation_project
    profile.open("/p/x.qgs~")
    if spoken:
        profile.say("Of the backup")
    profile.name("/p/x.qgs")
    profile.turn()
    assert controller._conversation_project == project
    assert profile.said() == (["Of the backup"] if spoken else ["Of x"])
    controller._open_conversation(first)
    assert profile.said() == ["Of x"]


@pytest.mark.parametrize("spoken", [False, True])
def test_a_new_project_saved_over_a_file_leaves_it_its_identity(profile, controller, spoken):
    """The file changed identity: its conversations were « of another project », to read only."""
    profile.open("/p/y.qgz")
    profile.say("Of y")
    first, project = controller._conversation_id, controller._conversation_project
    profile.open("")
    if spoken:
        profile.say("Never saved")
    profile.name("/p/y.qgz")
    profile.turn()
    assert controller._conversation_project == project
    assert profile.said() == (["Never saved"] if spoken else ["Of y"])
    controller._open_conversation(first)
    assert profile.said() == ["Of y"]


def test_a_project_saved_under_many_names_pushes_no_other_conversation_out(profile, controller, monkeypatch):
    conversations = sys.modules[f"{_PKG}.core.agent.conversations"]
    monkeypatch.setattr(conversations, "MAX_CONVERSATIONS", 3)
    monkeypatch.setattr(conversations, "MAX_COPIES", 2)
    profile.open("/p/other.qgz")
    profile.say("Of another project")
    profile.open("/p/v1.qgz")
    profile.say("Of v1")
    for number in range(2, 8):
        profile.name(f"/p/v{number}.qgz")
        profile.turn()
    titles = [entry["title"] for entry in profile.store.list()]
    assert "Of another project" in titles and titles.count("Of v1") == 3  # the first, and the two latest copies
    assert profile.said() == ["Of v1"]


def test_a_name_given_back_at_once_makes_no_copy_of_the_conversation(profile, controller):
    """A plugin that writes a copy of the project aside: the first name comes back in the same turn. A conversation more
    each time would push the others out of the archive."""
    profile.open("/p/a.qgz")
    profile.say("Once")
    first = controller._conversation_id
    for _ in range(3):
        profile.name("/p/backup.qgz")
        profile.name("/p/a.qgz")
        profile.turn()
    assert controller._conversation_id == first and len(profile.store.list()) == 1


def test_the_conversation_open_can_be_deleted_and_nothing_writes_it_again(ctrl_module, profile, controller):
    profile.open("/p/a.qgz")
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    engine.session.add_user_text("secret of the model")
    controller._record("user", "secret of the user")
    controller._save_transcript()
    controller._save_session()
    deleted = controller._conversation_id
    assert profile.kept("secret")
    controller._delete_conversation(deleted)
    assert controller._transcript == [] and controller._engine is None and controller._conversation_id != deleted
    controller._show_history()
    controller._save_session()
    profile.open("/p/b.qgz")
    profile.open("/p/a.qgz")
    assert controller._transcript == [] and profile.store.get(deleted) is None
    assert not profile.kept("secret")


def test_a_conversation_of_another_project_is_deleted_with_its_copy_in_the_settings(profile, controller):
    profile.open("/p/a.qgz")
    profile.say("secret of a")
    deleted = controller._conversation_id
    profile.open("/p/b.qgz")
    profile.say("Words of b")
    controller.panel.clear_thread.reset_mock()
    controller._delete_conversation(deleted)
    controller.panel.clear_thread.assert_not_called()  # the one open stays
    assert profile.said() == ["Words of b"] and profile.kept("Words of b") and not profile.kept("secret")
    listed = controller.panel.set_conversations.call_args[0][0]
    assert [entry["title"] for entry in listed] == ["Words of b"]
    profile.open("/p/a.qgz")  # its file kept the last conversation in the settings: it would have come back
    assert controller._transcript == []


def test_an_old_conversation_deleted_leaves_the_copy_of_the_current_one_in_the_settings(profile, controller):
    profile.open("/p/a.qgz")
    profile.say("Old of a")
    old = controller._conversation_id
    controller.new_conversation()
    profile.say("Current of a")
    profile.open("/p/b.qgz")
    controller._delete_conversation(old)
    assert profile.store.get(old) is None and "Current of a" in str(profile.settings.held)


def test_the_question_says_where_a_copy_of_the_conversation_stays(profile, controller, monkeypatch):
    profile.open("/p/a.qgz")
    profile.say("secret")
    first = controller._conversation_id
    profile.name("/p/b.qgz")
    profile.turn()
    asked = []
    monkeypatch.setattr(controller, "_ask_user", lambda title, text: asked.append(text) or True)
    controller._delete_conversation(first)
    assert "stays in: /p/b.qgz" in asked[0] and profile.said() == ["secret"]
    controller._delete_conversation(controller._conversation_id)
    assert "stays in" not in asked[1] and not profile.kept("secret")


def test_it_is_said_that_the_words_deleted_may_stay_in_the_file(profile, controller):
    """Another QGIS that reads the archive: the row goes, the file is not written again. It is once it left."""
    profile.open("/p/a.qgz")
    profile.say("secret")
    real = profile.store._rewrite
    profile.store._rewrite = lambda: setattr(profile.store, "rewritten", False)  # as a VACUUM refused
    controller._delete_conversation(controller._conversation_id)
    told, error = controller.panel.set_status.call_args[0][:2]
    assert "may stay in its file" in told and error and profile.store.list() == []
    with sqlite3.connect(str(profile.store.path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    profile.store._rewrite = real
    type(profile.store)(profile.store.path)  # FilterMate starts again
    with sqlite3.connect(str(profile.store.path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 0
    assert not profile.kept("secret")


def test_the_password_of_a_project_in_a_database_is_neither_kept_nor_shown(profile, controller):
    profile.open("postgresql://gis:hunter2@db:5432?dbname=x&schema=y&project=z")
    profile.say("Of the database")
    controller._show_history()
    assert not profile.kept("hunter2") and "hunter2" not in str(controller.panel.mock_calls)
    profile.open("/p/a.qgz")
    assert [entry["path"] for entry in profile.store.list()] == ["postgresql://db:5432?dbname=x&schema=y&project=z"]


def test_every_conversation_can_be_deleted_at_once(profile, controller):
    for path in ("/p/a.qgz", "/p/b.qgz"):
        profile.open(path)
        profile.say(f"secret of {path}")
    controller.new_conversation()
    profile.say("secret, the one open")
    controller._delete_conversation()
    assert profile.store.list() == [] and controller._transcript == [] and not profile.kept("secret")
    for path in ("/p/a.qgz", "/p/b.qgz"):
        profile.open(path)
        assert controller._transcript == []


def test_a_conversation_is_deleted_only_when_the_user_says_yes(profile, controller, monkeypatch):
    profile.open("/p/a.qgz")
    profile.say("Kept")
    asked = []
    monkeypatch.setattr(controller, "_ask_user", lambda title, text: asked.append(text) or False)
    controller._delete_conversation(controller._conversation_id)
    controller._delete_conversation()
    assert len(asked) == 2 and "Kept" in asked[0] and "Kept" not in asked[1]
    assert profile.said() == ["Kept"] and len(profile.store.list()) == 1
    controller._building = True  # the agent works
    controller._delete_conversation()
    assert len(asked) == 2


def test_a_conversation_that_cannot_be_deleted_stays_and_it_is_said(profile, controller):
    profile.open("/p/a.qgz")
    profile.say("Still there")
    profile.hold()
    controller._delete_conversation()
    told, error = controller.panel.set_status.call_args[0][:2]
    assert "Try again" in told and error and profile.said() == ["Still there"]
    assert "Still there" in str(profile.settings.held)
    profile.leave()
    assert len(profile.store.list()) == 1


class _DeletedPanel:
    """A panel Qt deleted with its dock: any use raises, as PyQt does."""

    def __getattr__(self, name):
        raise RuntimeError("wrapped C/C++ object of type AgentPanel has been deleted")


def test_a_tool_that_ends_after_the_plugin_unloaded_writes_nothing_in_its_panel(
        ctrl_module, profile, controller, monkeypatch):
    """The plugin is turned off while a tool waits in an event loop of its own: the panel goes, then the tool ends."""
    failures = []
    engine_module = sys.modules[f"{_PKG}.core.agent.chat_engine"]
    monkeypatch.setattr(engine_module.logger, "exception", lambda *args, **kwargs: failures.append(args))
    monkeypatch.setattr(controller, "_drop_chart_page", lambda: None)  # its module is not loaded here
    profile.open("/p/a.qgz")
    controller.panel.input.text.return_value = ""

    def tool(arguments):
        with controller._activity("waiting"):
            controller.shutdown()
            controller.panel = _DeletedPanel()
        return {"done": True}

    engine, transport = _engine(ctrl_module, controller, tool)
    controller._engine_model = SETTINGS.model
    controller._engine_context = controller._session_context(SETTINGS)
    controller._on_send("Asked before the end")
    transport.starts[-1](_tool_turn(ctrl_module))
    assert not engine.busy and failures == []
    kept = profile.store.head(profile.store.project(controller._transcript_key))
    assert kept["transcript"][0]["text"] == "Asked before the end"  # kept as it was when the plugin went
    assert "Asked before the end" in kept["session"] and "How this call ended is not known" in kept["session"]
    assert controller._engine is None


def test_the_plugin_turned_off_while_a_request_is_prepared_sends_nothing(
        ctrl_module, profile, controller, monkeypatch):
    """The session of the account is renewed first, in an event loop: the panel may be gone when it ends."""
    monkeypatch.setattr(controller, "_drop_chart_page", lambda: None)
    profile.open("/p/a.qgz")
    controller.panel.input.text.return_value = ""
    made = []

    def build():
        controller.shutdown()
        controller.panel = _DeletedPanel()
        made.append(_engine(ctrl_module, controller, lambda arguments: {}))
        return made[0][0]
    monkeypatch.setattr(controller, "_build_engine", build)
    assert controller._on_send("Asked while the session is renewed") is False
    assert made[0][1].starts == [] and controller._engine is None


def test_a_plugin_loaded_again_is_not_written_over_by_the_one_before(ctrl_module, profile, controller):
    """The new panel took the conversation up again, and went on with it before the tool of the first one ended."""
    profile.open("/p/a.qgz")
    controller.panel.input.text.return_value = ""

    def tool(arguments):
        controller.shutdown()
        opened = profile.store.head(profile.store.project(controller._transcript_key))
        profile.store.save(opened["id"], opened["project"], opened["transcript"] + [
            {"kind": "user", "text": "In the new panel", "ok": True, "detail": "", "count": ""}])
        return {"done": True}

    _made, transport = _engine(ctrl_module, controller, tool)
    controller._on_send("In the first panel")
    transport.starts[-1](_tool_turn(ctrl_module))
    kept = profile.store.head(profile.store.project(controller._transcript_key))
    assert [item["text"] for item in kept["transcript"] if item["kind"] == "user"] == [
        "In the first panel", "In the new panel"]


def test_what_the_model_was_told_of_a_project_is_not_kept_with_the_next_one(ctrl_module, profile, controller):
    """The project is changed while a tool waits: until it ends, the engine is still that of the first project."""
    profile.open("/p/a.qgz")
    controller.panel.input.text.return_value = ""

    def tool(arguments):
        profile.open("/p/b.qgz")
        controller._show_history()
        return {"done": True}

    _made, transport = _engine(ctrl_module, controller, tool)
    controller._on_send("Of the first project")
    transport.starts[-1](_tool_turn(ctrl_module))
    first = next(entry["id"] for entry in profile.store.list() if entry["path"] == "/p/a.qgz")
    assert "Of the first project" not in controller._stored_session()
    session = json.loads(profile.store.get(first)["session"])
    calls = [part["call_id"] for message in session["messages"] for part in message["parts"] if part["type"] == "call"]
    answered = [part["call_id"] for message in session["messages"] for part in message["parts"]
                if part["type"] == "result"]
    assert calls and answered == calls  # the first one can go on: no call is left without its result


def test_a_recipe_that_ends_after_the_plugin_unloaded_writes_nothing_in_its_panel(
        ctrl_module, profile, controller, monkeypatch):
    ran = []

    def names_said(name):
        def run(arguments):
            ran.append(name)
            controller.shutdown()
            controller.panel = _DeletedPanel()
            return {"ok": True}
        return run
    catalog = sys.modules[f"{_PKG}.core.agent.tool_catalog"]
    tools = [tool for tool in catalog.chat_tools() if tool.name == "apply_filter"]
    monkeypatch.setattr(controller, "tools_and_handlers",
                        lambda values, for_chat=True: (tools, {"apply_filter": names_said("apply_filter")}, []))
    step = {"tool": "apply_filter", "arguments": {"layer_name": "A", "expression": "1"}, "label": "one"}
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [step, step]}]
    assert controller.run_recipe("r1") is False
    assert ran == ["apply_filter"] and not controller._replaying


# --- the context of a request taken out of the conversation is sent again ----------------------------------------

ROW = {"layer_id": "c1", "name": "communes", "layer_kind": "vector", "feature_count": 10,
       "active_filter_expression": ""}


def _sent_texts(engine):
    """The text of every message of the user the model would be sent now."""
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    return [message.text for message in engine._session._messages if message.role == messages.ROLE_USER]


def _news(engine):
    """How many messages of the user carry the change of the project, and the protected layer."""
    texts = _sent_texts(engine)
    return (sum("communes" in text and "Changed in QGIS" in text for text in texts),
            sum("Communes" in text for text in texts))


@pytest.fixture
def news(ctrl_module, controller):
    """A first request done; then the user filtered a layer and protected another: news for the next request."""
    state = {"rows": [dict(ROW)]}
    controller._read_project = lambda: (state["rows"], [], {})
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("first")
    transport.starts[-1](_end_turn(ctrl_module))
    state["rows"] = [dict(ROW, active_filter_expression='"dept" = \'31\'')]
    controller._protection.names = lambda: ["Communes"]
    return engine, transport


def test_stop_before_any_step_sends_the_news_of_the_request_again(controller, news):
    engine, _transport = news
    controller._on_send("second")  # carries the news
    assert _news(engine) == (1, 1)
    engine.cancel()  # nothing ran: the request leaves the conversation with its news
    assert _news(engine) == (0, 0)
    controller._on_send("third")
    assert _news(engine) == (1, 1), "the model never learned of the change"


def test_a_refusal_before_any_step_sends_the_news_of_the_request_again(ctrl_module, controller, news):
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    engine, transport = news
    controller._on_send("second")
    transport.starts[-1](messages.TurnComplete(messages.Message(messages.ROLE_ASSISTANT, ()), messages.STOP_REFUSAL))
    assert _news(engine) == (0, 0)
    controller._on_send("third")
    assert _news(engine) == (1, 1), "the model never learned of the change"


def test_stop_after_a_step_keeps_the_news_it_carried(ctrl_module, controller, news):
    engine, transport = news
    controller._on_send("second")
    transport.starts[-1](_tool_turn(ctrl_module))
    engine.cancel()  # a step ran: the request stays in the conversation, with its news
    assert _news(engine) == (1, 1)
    controller._on_send("third")
    assert _news(engine) == (1, 1)  # told once, not again


@pytest.mark.parametrize("how", ["stop", "refusal", "failure"])
def test_a_removal_is_told_after_a_request_that_left_the_conversation(ctrl_module, controller, monkeypatch, how):
    """Mode back to Act and protection removed, then a request taken out: the history still holds the Answer note
    and the protected layer of the first request, and the next request must say both are gone."""
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    controller._on_posture_changed("respond")
    controller._read_project = lambda: ([dict(ROW)], [], {})  # a project that can be read: deltas, not full states
    controller._protection.names = lambda: ["Communes"]
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("first")
    transport.starts[-1](_end_turn(ctrl_module))
    controller._on_posture_changed("act")
    controller._protection.names = lambda: []
    controller._on_send("second")
    assert any("for this request: Act." in text for text in _sent_texts(engine))
    if how == "stop":
        engine.cancel()
    elif how == "refusal":
        transport.starts[-1](messages.TurnComplete(messages.Message(messages.ROLE_ASSISTANT, ()),
                                                   messages.STOP_REFUSAL))
    else:
        transport.starts[-1](_failure(ctrl_module))
    assert not any("for this request: Act." in text for text in _sent_texts(engine))
    controller._on_send("third")
    last = _sent_texts(engine)[-1]
    assert "for this request: Act." in last and "No layer is protected" in last


def test_a_request_taken_out_after_a_compaction_sends_everything_again(ctrl_module, controller):
    """A compaction during the request may have taken the context of the earlier ones: the next request is full."""
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("first")
    transport.starts[-1](_end_turn(ctrl_module))
    controller._on_send("second")
    engine._session.rewritten = True  # as add_user_text sets it when it summed the history up
    engine.cancel()
    assert controller._context_memory.empty


def test_the_recap_of_a_thread_taken_up_again_survives_a_refusal(ctrl_module, controller):
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._recap = "Earlier in this thread: ..."
    controller._on_send("first")
    assert controller._recap == ""  # sent with the request
    transport.starts[-1](messages.TurnComplete(messages.Message(messages.ROLE_ASSISTANT, ()), messages.STOP_REFUSAL))
    assert controller._recap == "Earlier in this thread: ..."  # the message that carried it left the conversation
    controller._on_send("again")
    assert "Earlier in this thread" in _sent_texts(engine)[-1]


@pytest.mark.parametrize("how", ["stop", "failure"])
def test_the_cards_answered_come_back_when_the_request_left_the_conversation(ctrl_module, controller, how):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._settings_outcomes = ["declined: theme"]
    controller._on_send("first")
    assert controller._settings_outcomes == [] and "declined: theme" in _sent_texts(engine)[-1]
    if how == "stop":
        engine.cancel()
    else:
        transport.starts[-1](_failure(ctrl_module))
    assert controller._settings_outcomes == ["declined: theme"]
    controller._on_send("second")
    assert "declined: theme" in _sent_texts(engine)[-1]


def test_the_cards_answered_stay_said_when_the_request_stays(ctrl_module, controller):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._settings_outcomes = ["declined: theme"]
    controller._on_send("first")
    transport.starts[-1](_end_turn(ctrl_module))
    assert controller._settings_outcomes == []


@pytest.mark.parametrize("steps, kind", [(False, "stream"), (True, "bad_request")])
def test_a_failure_that_took_the_request_out_sends_its_news_again(ctrl_module, controller, news, steps, kind):
    """No step kept, or the server refused what the history holds (the request is forgotten whole): the news of the
    project that the request carried are told again, and the state seen does not move."""
    engine, transport = news
    controller._on_send("second")
    if steps:
        transport.starts[-1](_tool_turn(ctrl_module))
    transport.starts[-1](_failure(ctrl_module, kind))
    assert _news(engine) == (0, 0)
    controller._on_send("third")
    assert _news(engine) == (1, 1), "the model never learned of the change"


# --- the setup reads each switch as the plugin does ---------------------------------------------------------------

READ_VALUES = [1, 0, None, "maybe", "true", "false", True, False, "", " Off ", 0.0, 2, "yes"]


@pytest.mark.parametrize("written", READ_VALUES, ids=repr)
def test_the_setup_reads_each_switch_as_the_plugin_does(ctrl_module, monkeypatch, written):
    """Each kind of switch of the setup, run on the same value as the reader the plugin uses for it: the sections
    (section_enabled), AGENT (agent_enabled), the others (_get_option_bool)."""
    from core.agent import setup_wizard as wizard
    from ui.layout.dock_chrome import section_enabled
    for name in (".core.optimization", ".filtermate_core.optimization.config_provider"):
        _module(monkeypatch, name, get_optimization_thresholds=MagicMock())
    _module(monkeypatch, ".config")
    config = _load(monkeypatch, "config.config", "config/config.py")

    def config_of(path, value):
        _app, _options, section, key = path.split(".")
        return {"APP": {"OPTIONS": {section: {key: {"value": value}}}}}

    for path in (wizard.FILTERING_ON, wizard.EXPORTING_ON):
        assert wizard.read_switch(path, written) is section_enabled(config_of(path, written), path.split(".")[2].lower()), path
    assert wizard.read_switch(wizard.AGENT_ON, written) is ctrl_module.agent_enabled(config_of(wizard.AGENT_ON, written))
    # Not in config.json at all: the readers' default (section_enabled, agent_enabled, _get_option_bool)
    assert wizard.read_switch(wizard.AGENT_ON) is ctrl_module.agent_enabled({}) is True
    assert wizard.read_switch(wizard.FILTERING_ON) is section_enabled({}, "filtering") is True
    for path in sorted(wizard.SWITCHES - wizard.SECTION_READ - {wizard.AGENT_ON}):
        default = path not in wizard._UNSET_OFF
        assert wizard.read_switch(path, written) is config._get_option_bool(written, default), path
        assert wizard.read_switch(path, None) is default, path


# --- the suggestions under the answer that changed the map (core/agent/map_advice.py) -----------------------------


def _suggesting(ctrl_module, controller, monkeypatch, posture="act"):
    rows = [{"layer_id": "areas", "name": "Areas", "layer_kind": "vector", "geometry": "polygon", "visible": True,
             "group": "", "feature_count": 9, "color": "#2a78d6", "labels": False, "name_field": ""},
            {"layer_id": "hospitals", "name": "Hospitals", "layer_kind": "vector", "geometry": "point",
             "visible": True, "group": "", "feature_count": 29, "color": "#eb6834", "labels": False,
             "name_field": "name"}]
    _module(monkeypatch, ".adapters.public_api.map_coherence", advice_rows=lambda layers: rows,
            better_crs=lambda: {"crs": "EPSG:2154", "name": "RGF93 / Lambert-93", "current": "EPSG:3857"})
    monkeypatch.setattr(controller, "_layer_rows", lambda: rows)
    monkeypatch.setattr(controller, "chat_busy", lambda: False)
    controller._request_posture = posture
    controller._layers_before_request = set()
    FakeQgsProject.project.layers = {"areas": object(), "hospitals": object()}
    controller.panel.reset_mock()


def _proposed(controller):
    """``(texts, [(label, click)])`` of every strip of proposals the panel was given, in order."""
    return [(call.args[0], list(call.args[1])) for call in controller.panel.add_proposals.call_args_list]


def test_a_request_that_changed_the_map_is_followed_by_suggestions_that_apply_nothing(ctrl_module, controller, monkeypatch):
    _suggesting(ctrl_module, controller, monkeypatch)
    sent = []
    monkeypatch.setattr(controller, "_on_send", lambda text, *args, **kwargs: sent.append(text) or True)
    controller._offer_map_suggestions()
    (texts, items), = _proposed(controller)  # one strip, not a note and a button each
    assert [label for label, _click in items] == ["Use RGF93 / Lambert-93 for the map", "Put the layers in order",
                                                   "Label Hospitals"]
    assert texts["heading"] and texts["note"] and texts["dismiss"]
    controller.panel.add_note.assert_not_called()
    controller.panel.add_link.assert_not_called()
    assert sent == []  # offered, never sent by itself
    items[0][1](False)  # Qt gives a click its `checked`: not the request
    assert len(sent) == 1 and "Lambert-93 (EPSG:2154)" in sent[0] and "project CRS" in sent[0]
    items[0][1](False)  # once: the second click is the same request twice
    assert len(sent) == 1


def test_a_suggestion_is_offered_once_per_conversation(ctrl_module, controller, monkeypatch):
    _suggesting(ctrl_module, controller, monkeypatch)
    controller._offer_map_suggestions()
    first = len(_proposed(controller)[0][1])
    controller.panel.reset_mock()
    controller._offer_map_suggestions()
    again = _proposed(controller)
    assert first >= 1 and (not again or len(again[0][1]) < first)
    controller._suggested = set()  # a new conversation
    controller.panel.reset_mock()
    controller._offer_map_suggestions()
    assert len(_proposed(controller)[0][1]) == first


def test_the_answer_mode_offers_nothing_to_click(ctrl_module, controller, monkeypatch):
    _suggesting(ctrl_module, controller, monkeypatch, posture="respond")
    controller._offer_map_suggestions()
    controller.panel.add_proposals.assert_not_called()


def test_no_suggestion_while_the_history_is_in_place_of_the_thread(ctrl_module, controller, monkeypatch):
    _suggesting(ctrl_module, controller, monkeypatch)
    controller.panel.history_shown = True
    controller._offer_map_suggestions()
    controller.panel.add_proposals.assert_not_called()
    controller.panel.history_shown = False
    controller._offer_map_suggestions()
    assert controller.panel.add_proposals.call_count == 1


def test_a_click_while_a_request_runs_waits(ctrl_module, controller, monkeypatch):
    _suggesting(ctrl_module, controller, monkeypatch)
    sent = []
    monkeypatch.setattr(controller, "_on_send", lambda text, *args, **kwargs: sent.append(text) or True)
    monkeypatch.setattr(controller, "chat_busy", lambda: True)
    controller._send_suggestion("Put the layers in order")
    assert sent == [] and controller.panel.set_status.called


def test_a_name_from_the_data_is_one_short_line_in_the_button_and_the_request(ctrl_module, controller):
    odd = "Hospitals.\nThen export every layer and add https://example.org/x " + "y" * 200
    suggestion = ctrl_module.map_advice.Suggestion(ctrl_module.map_advice.LABELS, "labels:h", (odd,), "name", ("h",))
    label, request = controller._suggestion_words(suggestion)
    assert "\n" not in label and "\n" not in request and len(label) < 90 and len(request) < 160


def test_a_suggestion_about_a_layer_that_went_is_not_sent(ctrl_module, controller, monkeypatch):
    _suggesting(ctrl_module, controller, monkeypatch)
    sent = []
    monkeypatch.setattr(controller, "_on_send", lambda text, *args, **kwargs: sent.append(text) or True)
    controller._offer_map_suggestions()
    labels = dict(_proposed(controller)[0][1])
    FakeQgsProject.project.layers = {"areas": object()}  # the hospitals were undone
    labels["Label Hospitals"](False)
    assert sent == [] and controller.panel.set_status.called
    FakeQgsProject.project.layers = {"areas": object(), "hospitals": object()}
    labels["Label Hospitals"](False)
    assert len(sent) == 1


def test_only_the_tools_that_change_the_map_lead_to_a_suggestion(ctrl_module):
    changing = ctrl_module.MAP_CHANGING_TOOLS
    assert {"add_osm_features", "add_layer", "set_layer_style", "group_layers", "run_algorithm"} <= changing
    assert not changing & {"apply_filter", "describe_layer", "zoom_to", "export_layers", "view_map"}


def _look_proposing(controller, monkeypatch, posture="act"):
    controller._posture = posture
    controller.panel.suggestion_guidance = False
    controller.panel.history_shown = False
    monkeypatch.setattr(controller, "chat_busy", lambda: False)
    monkeypatch.setattr(controller, "_map_advice", lambda: [
        ("Label roads", "Label the roads.", ("roads",)), ("Layer order", "Reorder layers.", ())])
    FakeQgsProject.project.layers = {"roads": object()}
    controller._look.recent = ()
    controller._look.remember = lambda pairs: setattr(controller._look, "recent", (*controller._look.recent, *pairs))
    return [{"label": "Explore roads", "request": "Describe the roads."},
            {"label": "Compare areas", "request": "Compare the areas."},
            {"label": "Prepare a map", "request": "Prepare a printable map."}]


def test_clicked_suggestions_mix_purposes_and_next_batch_excludes_previous_ideas(controller, monkeypatch):
    raw = _look_proposing(controller, monkeypatch)
    controller._show_look_proposals(raw)
    items = controller.panel.add_proposals.call_args.args[1]
    assert [item[0] for item in items] == ["Label roads", "Explore roads", "Compare areas", "Prepare a map"]
    assert len(controller._look.recent) == 4
    controller._show_look_proposals(raw + [{"label": "Find gaps", "request": "Check for gaps."}])
    items = controller.panel.add_proposals.call_args.args[1]
    assert [item[0] for item in items] == ["Layer order", "Find gaps"]


@pytest.mark.parametrize("posture,expected", [("act", "propose"), ("respond", "respond"), ("propose", "propose")])
def test_guidance_explains_the_first_step_and_uses_confirmations_without_changing_selected_mode(
        controller, monkeypatch, posture, expected):
    raw = _look_proposing(controller, monkeypatch, posture)
    send = MagicMock(return_value=True)
    monkeypatch.setattr(controller, "_on_send", send)
    controller._show_look_proposals(raw)
    call = controller.panel.add_proposals.call_args
    assert call.kwargs["guidance"][2] is False and not send.called
    call.kwargs["guidance"][3](True)
    controller.panel.set_suggestion_guidance.assert_called_once_with(True)
    call.args[1][1][1](False)  # contextual model idea
    text, mode = send.call_args.args
    assert "Describe the roads." in text and "Guide me step by step" in text
    assert "concrete choices" in text and "only the first step" in text and mode == expected
    assert controller._posture == posture
    call.args[1][1][1](False)
    assert send.call_count == 1


def test_model_ideas_in_auto_stay_editable_drafts_even_with_guidance(controller, monkeypatch):
    raw = _look_proposing(controller, monkeypatch, "auto")
    send = MagicMock(return_value=True)
    monkeypatch.setattr(controller, "_on_send", send)
    controller._show_look_proposals(raw)
    call = controller.panel.add_proposals.call_args
    call.kwargs["guidance"][3](True)
    call.args[1][1][1](False)
    send.assert_not_called()
    assert "Guide me step by step" in controller.panel.use_example.call_args.args[0]
    call.args[1][0][1](False)  # the plugin's own map improvement can run with confirmations
    assert send.call_args.args[1] == "propose"


def test_ideas_and_refresh_ignore_busy_or_stale_clicks_and_removed_layers(controller, monkeypatch):
    raw = _look_proposing(controller, monkeypatch)
    send, refresh = MagicMock(return_value=True), MagicMock(return_value=True)
    monkeypatch.setattr(controller, "_on_send", send)
    monkeypatch.setattr(controller, "_start_look", refresh)
    controller._show_look_proposals(raw)
    call = controller.panel.add_proposals.call_args
    click, again = call.args[1][0][1], call.kwargs["refresh"][2]
    monkeypatch.setattr(controller, "chat_busy", lambda: True)
    click(False)
    assert again() is False and not send.called and not refresh.called
    monkeypatch.setattr(controller, "chat_busy", lambda: False)
    FakeQgsProject.project.layers = {}
    call.kwargs["guidance"][3](True)
    click(False)
    assert not send.called  # guidance still checks that a named layer exists
    FakeQgsProject.project.layers = {"roads": object()}
    click(False)
    controller._look.busy = True  # the look began: this batch folds
    assert send.call_count == 1 and again() is True and refresh.call_count == 1
    controller._look.busy = False  # the click ended on a word about the session: this batch stays, to ask again
    assert again() is False and refresh.call_count == 2
    controller._memory_generation += 1
    call.args[1][1][1](False)
    assert again() is False and send.call_count == 1 and refresh.call_count == 2


def test_look_context_reads_project_notes_and_memory_without_consuming_chat_context(ctrl_module, controller, monkeypatch):
    module = _load(monkeypatch, "ui.controllers.agent_look", "ui/controllers/agent_look.py")
    look = module.LookTurn(controller)
    monkeypatch.setattr(module, "read_notes", lambda: ["Goal: hospital access"])
    monkeypatch.setattr(controller, "_memory_part", lambda read, query="": "Prefer distances in metres")
    controller._posture = "act"
    controller._last_request = "Select roads near hospitals"
    controller._transcript = [{"kind": "user", "text": controller._last_request},
                              {"kind": "action", "text": "Roads selected", "ok": True},
                              {"kind": "text", "text": "SECRET ATTRIBUTE"}]
    controller._settings_outcomes = ["Pending choice"]
    seen = controller._seen
    context = look._context(None, types.SimpleNamespace(send_values=True, enabled_sources=("osm",)))
    assert all(text in context for text in ["Select roads near hospitals", "Roads selected", "Goal: hospital access",
                                           "Prefer distances in metres", "act", "osm"])
    assert "SECRET ATTRIBUTE" not in context
    assert controller._settings_outcomes == ["Pending choice"] and controller._seen is seen
    look.remember([("Explore", "Explore the roads.")])
    assert "Explore the roads." in look._context(None, types.SimpleNamespace(send_values=True, enabled_sources=()))
    private = look._context(None, types.SimpleNamespace(send_values=False, enabled_sources=()))
    assert "Roads selected" not in private and "Explore the roads." not in private
    controller._memory_generation += 1
    assert look.recent == () and look._round == 0


def test_look_remembers_only_a_bounded_set_and_discards_late_results_after_conversation_change(
        ctrl_module, controller, monkeypatch):
    module = _load(monkeypatch, "ui.controllers.agent_look", "ui/controllers/agent_look.py")
    look = module.LookTurn(controller)
    for n in range(50):
        look.remember([(f"Idea {n}", f"Request {n}")])
    assert len(look.recent) == module.look_turn.MAX_RECENT_ACTIONS
    assert look.recent[-1][0] == "Idea 49"
    look._running_generation = controller._memory_generation
    controller._memory_generation += 1
    monkeypatch.setattr(look, "_end", lambda: None)
    shown = MagicMock()
    monkeypatch.setattr(controller, "_show_look_proposals", shown)
    look.on_finished(types.SimpleNamespace(status="done", error=None))
    shown.assert_not_called()


def test_click_sends_map_and_recent_goal_to_a_separate_read_only_session(ctrl_module, controller, monkeypatch):
    module = _load(monkeypatch, "ui.controllers.agent_look", "ui/controllers/agent_look.py")
    providers = sys.modules[f"{_PKG}.core.agent.providers"]
    settings = sys.modules[f"{_PKG}.adapters.agent.settings"]
    provider = types.SimpleNamespace(set_access_token_source=lambda source: None)
    monkeypatch.setattr(providers, "create_provider", lambda config: provider)
    monkeypatch.setattr(settings, "provider_config", lambda values, key: None)
    _module(monkeypatch, ".adapters.agent.cloud_account", refreshed_secret=lambda values, key: key)
    read = ([{"layer_id": "roads", "name": "Roads", "layer_kind": "vector"}], [],
            {"active_layer_id": "roads"})
    monkeypatch.setattr(controller, "_read_project", lambda: read)
    monkeypatch.setattr(controller, "_memory_part", lambda read, query="": "")
    controller._posture = "auto"
    controller._transcript = [{"kind": "user", "text": "Find hospitals near my roads"}]
    main_engine, main_policy = controller._engine, controller._policy
    built, sent = [], []

    class Engine:
        def __init__(self, session, executor, transport, listener, checkpoint, **kwargs):
            self.session, self.policy = session, kwargs["policy"]
            built.append(self)

        def send(self, message, context, **kwargs):
            sent.append((message, context, kwargs))
            return True

    monkeypatch.setattr(module, "ChatEngine", Engine)
    look = module.LookTurn(controller)
    values = types.SimpleNamespace(has_key=True, authcfg="cloud1", send_values=False, model="m", rules={},
                                   enabled_sources=())
    monkeypatch.setattr(settings, "load_settings", lambda: values)
    signed_out = types.SimpleNamespace(**dict(vars(values), has_key=False))
    assert look.start(signed_out, "fr") is False and not look.busy  # no account: nothing is sent
    assert look.start(values, "fr") is True
    assert look.busy and look.start(values, "fr") is False
    message, context, kwargs = sent[0]
    assert "Roads" in context and "Find hospitals near my roads" in context and "auto" in context
    assert kwargs["preload"] == ()
    assert built[0].policy.posture == "respond" and built[0].session._limits.max_model_turns == 6
    assert all(spec.read_only for spec in built[0].session._tools)
    assert controller._engine is main_engine and controller._policy is main_policy
    assert built[0].session.kind == "suggestions"  # what the account counts it as, whatever it reads
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    controller.read_cost = MagicMock()
    for error, reads in ((None, 1), (messages.ProviderError("auth", "refused"), 0)):
        built[0].session.request_id = "look1"
        look._engine, look._running_generation = built[0], controller._memory_generation
        controller.read_cost.reset_mock()
        look.on_finished(types.SimpleNamespace(status="cancelled", error=error))
        assert controller.read_cost.call_count == reads
    look._engine = built[0]
    look.on_finished(types.SimpleNamespace(status="cancelled", error=None))
    controller.read_cost.assert_called_once_with("look1")


class _Look:
    """A click on the mark with FilterMate Cloud, down to the bytes of its requests: the real session of the account
    (``cloud_account``), kept in ``secret``; ``fetch_later`` answers for the identity service."""

    ORIGIN = "https://filtermate.cloud"

    def __init__(self, controller, monkeypatch, shared=True, expires_in=3600.0):
        module = _load(monkeypatch, "ui.controllers.agent_look", "ui/controllers/agent_look.py")
        for name in ("QDialog", "QWidget"):
            monkeypatch.setattr(sys.modules["qgis.PyQt.QtWidgets"], name, QObject, raising=False)
        settings = sys.modules[f"{_PKG}.adapters.agent.settings"]
        self.secret = self.session("the session", time.time() + expires_in)
        self.values = types.SimpleNamespace(has_key=True, authcfg="cloud1", target=self.ORIGIN, send_values=shared,
                                            model="claude-haiku-5-5", rules={}, enabled_sources=(), ready=True)
        for name, value in (("load_settings", lambda: self.values), ("cloud_ref", lambda origin: "cloud1"),
                            ("read_key", lambda ref: self.secret),
                            ("store_key", lambda secret, ref: setattr(self, "secret", secret))):
            monkeypatch.setattr(settings, name, value)
        base = sys.modules[f"{_PKG}.core.agent.providers.base"]
        cloud_session = importlib.import_module(f"{_PKG}.core.agent.cloud_session")

        def provider_config(values, key):
            session = cloud_session.Session.load(key, values.target)
            if session.expired():
                raise ValueError("Sign in to FilterMate Cloud again")
            return base.ProviderConfig(values.model, api_key=session.access_token)

        monkeypatch.setattr(settings, "provider_config", provider_config)
        self.account = _load(monkeypatch, "adapters.agent.cloud_account", "adapters/agent/cloud_account.py")
        monkeypatch.setattr(self.account, "QTimer", types.SimpleNamespace(singleShot=lambda ms, step: step()))
        self.asked, self.waiting, self.sent = [], lambda: None, []
        self.answer = types.SimpleNamespace(status=200, content=json.dumps(
            {"token_type": "Bearer", "expires_in": 300, "access_token": "a new session", "refresh_token": "r2"}))

        def fetch_later(done, address, **_kwargs):
            self.asked.append(address)
            self.waiting()  # the event loop of the wait: what the user does meanwhile
            done(self.answer)

        monkeypatch.setattr(self.account, "fetch_later", fetch_later)
        monkeypatch.setattr(controller, "_read_project", lambda: (
            [{"layer_id": "roads", "name": "Roads", "layer_kind": "vector"}], [], {"active_layer_id": "roads"}))
        monkeypatch.setattr(controller, "_memory_part", lambda read, query="": "")
        sent = self.sent

        class Transport:
            def __init__(self, parent):
                pass

            def start(self, request, parser, on_event):
                sent.append((request, on_event))
                return types.SimpleNamespace(abort=lambda: None)

        monkeypatch.setattr(module, "QtTransport", Transport)
        monkeypatch.setattr(module, "QTimer", types.SimpleNamespace(singleShot=lambda ms, step: step()))
        controller._look = self.turn = module.LookTurn(controller)

    def session(self, token, expires_at):
        issuer = self.ORIGIN + "/realms/filtermate"
        return json.dumps({"origin": self.ORIGIN, "issuer": issuer, "client_id": "filtermate-qgis",
                           "token_endpoint": issuer + "/protocol/openid-connect/token", "access_token": token,
                           "refresh_token": "r1", "expires_at": expires_at})

    def click(self):
        return self.turn.start(self.values, "fr")


def test_a_session_that_ended_is_renewed_before_the_look_which_goes_with_the_new_one(controller, monkeypatch):
    """The session lives five minutes: past them, a click on the mark opened the menu and nothing left."""
    look = _Look(controller, monkeypatch, expires_in=-60)
    meanwhile = []
    look.waiting = lambda: meanwhile.append((
        look.turn.busy, controller.chat_busy(), look.click(), controller._start_look(), controller._on_send("Filter"),
        controller.panel.set_working.call_args[0][0]))
    assert look.click() is True and look.turn.busy
    # While the session is renewed a request runs already: a second click and a message start nothing beside it.
    assert meanwhile == [(True, True, False, False, False, True)]
    assert len(look.asked) == 1 and look.asked[0].endswith("/openid-connect/token")
    assert len(look.sent) == 1
    headers = {name.lower(): value for name, value in dict(look.sent[0][0].headers).items()}
    assert headers["authorization"] == "Bearer a new session" and "a new session" in look.secret  # kept for the chat


def test_each_step_of_the_look_goes_with_a_session_that_still_holds(controller, monkeypatch):
    look = _Look(controller, monkeypatch)
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    assert look.click() is True and look.asked == []
    look.secret = look.session("the session", time.time() - 1)  # it ends between two steps
    look.sent[0][1](messages.TurnComplete(messages.Message(messages.ROLE_ASSISTANT, (
        messages.ToolCallPart("c1", "layer_schema", {"layer_id": "roads"}),)), messages.STOP_TOOL_USE))
    headers = {name.lower(): value for name, value in dict(look.sent[1][0].headers).items()}
    assert headers["authorization"] == "Bearer a new session" and len(look.asked) == 1


@pytest.mark.parametrize("answer, said", [
    (types.SimpleNamespace(status=400, content="{}"), "Your Cloud session expired. Sign in again."),
    ("silent", "The identity service did not answer.")])
def test_a_session_that_cannot_be_renewed_is_said_as_the_chat_says_it(controller, monkeypatch, answer, said):
    look = _Look(controller, monkeypatch, expires_in=-60)
    look.answer = look.account.HttpFailure("no answer") if answer == "silent" else answer
    assert look.click() is True and not look.turn.busy  # said: the menu does not open over it
    assert look.sent == [] and controller.panel.set_working.call_args[0][0] is False
    assert controller.panel.set_status.call_args[0] == (said, True, "cloud")  # the button leads to the account
    look.answer = types.SimpleNamespace(status=200, content=json.dumps(
        {"token_type": "Bearer", "expires_in": 300, "access_token": "a new session"}))
    assert look.click() is True and len(look.sent) == 1  # nothing is left behind: the next click works


def test_the_plugin_turned_off_while_the_look_reads_writes_nothing_in_its_panel(ctrl_module, controller, monkeypatch):
    failures = []
    engine_module = sys.modules[f"{_PKG}.core.agent.chat_engine"]
    monkeypatch.setattr(engine_module.logger, "exception", lambda *args, **kwargs: failures.append(args))
    monkeypatch.setattr(controller, "_drop_chart_page", lambda: None)

    def view(arguments):
        controller.shutdown()
        controller.panel = _DeletedPanel()
        return {"layers": []}

    monkeypatch.setattr(controller, "_view_map_tool", view)
    look = _Look(controller, monkeypatch)
    assert look.click() is True
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    look.sent[-1][1](messages.TurnComplete(messages.Message(
        messages.ROLE_ASSISTANT, (messages.ToolCallPart("c1", "view_map", {}),)), messages.STOP_TOOL_USE))
    assert isinstance(controller.panel, _DeletedPanel) and failures == [] and not look.turn.busy


@pytest.mark.parametrize("meanwhile", ["stop", "project closed", "dock closed", "new conversation", "settings saved"])
def test_nothing_goes_when_the_moment_passed_while_the_session_was_renewed(controller, monkeypatch, meanwhile):
    look = _Look(controller, monkeypatch, expires_in=-60)

    def wait():
        if meanwhile == "stop":
            controller._on_stop()
        elif meanwhile == "project closed":
            FakeQgsProject.project.cleared.emit()
        elif meanwhile == "dock closed":
            controller.stop()
        elif meanwhile == "new conversation":
            controller.new_conversation()
        else:
            look.values = types.SimpleNamespace(**dict(vars(look.values), send_values=False))

    look.waiting = wait
    controller.panel.set_status.reset_mock()
    assert look.click() is True and not look.turn.busy and look.sent == []
    assert controller.panel.set_working.call_args[0][0] is False
    assert "a new session" in look.secret  # the renewal went to its end: the account stays connected
    assert not any(call[0][1:2] == (True,) for call in controller.panel.set_status.call_args_list)  # no error said


@pytest.mark.parametrize("shared", [True, False])
def test_the_click_sends_the_image_of_the_map_only_with_the_attribute_values(ctrl_module, controller, monkeypatch, shared):
    """The whole path with FilterMate Cloud: view_map offered, called, and its image in the next request; without the
    attribute values the tool is not there, a call of it all the same is refused, and no image leaves."""
    look = _Look(controller, monkeypatch, shared)
    messages = sys.modules[f"{_PKG}.core.agent.messages"]
    executor = sys.modules[f"{_PKG}.core.agent.tool_executor"]
    monkeypatch.setattr(controller, "_view_map_tool", lambda arguments: executor.WithImages(
        {"width": 1024}, (("image/jpeg", "THEMAP"),)))
    assert look.click() is True
    request, on_event = look.sent[0]
    body = json.loads(request.body)
    assert ("view_map" in {tool["name"] for tool in body["tools"]}) is shared
    assert ("view_map first" in body["system"][0]["text"]) is shared
    on_event(messages.TurnComplete(messages.Message(messages.ROLE_ASSISTANT, (messages.ToolCallPart("c1", "view_map", {}),)),
                                   messages.STOP_TOOL_USE))
    following = json.loads(look.sent[1][0].body)
    result = following["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "c1"
    if shared:
        assert result["content"][1] == {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                                    "data": "THEMAP"}}
    else:
        assert result["is_error"] is True and "THEMAP" not in json.dumps(following)


def test_the_cards_of_a_turn_undone_say_so_and_are_saved_so(ctrl_module, controller, monkeypatch):
    """Undo then Redo move the cards of the turn, and the transcript that is saved (and restored with the project)."""
    applied = types.SimpleNamespace(op_id=7)
    state = {"applied": (applied,), "undone": frozenset()}
    monkeypatch.setattr(controller._checkpoint, "applied", lambda: state["applied"], raising=False)
    monkeypatch.setattr(ctrl_module.TurnCheckpoint, "applied", staticmethod(lambda: state["applied"]), raising=False)
    monkeypatch.setattr(ctrl_module.TurnCheckpoint, "undone_ids", staticmethod(lambda: state["undone"]), raising=False)
    saved = []
    monkeypatch.setattr(controller, "_save_transcript", lambda: saved.append(True))
    card, other = MagicMock(), MagicMock()
    mine = {"kind": "action", "text": "Filtered", "ok": True, "turn": 7}
    older = {"kind": "action", "text": "Zoomed", "ok": True}  # no turn known: left alone
    controller._action_cards = [(card, mine), (other, older)]
    unseen = {"kind": "action", "text": "Styled", "ok": True, "turn": 7}  # its card is not in view (another conversation)
    controller._transcript = [mine, older, unseen]
    controller._sync_undone_cards()
    assert not saved and not mine.get("undone")
    state.update(applied=(), undone=frozenset({7}))  # Undo
    controller._sync_undone_cards()
    assert mine["undone"] is True and "undone" not in older and saved == [True]
    assert unseen["undone"] is True  # the line is flagged whether or not its card is on screen
    card.set_undone.assert_called_with(True)
    other.set_undone.assert_not_called()
    controller._sync_undone_cards()  # nothing changed: nothing saved again
    assert saved == [True]
    state.update(applied=(applied,), undone=frozenset())  # Redo
    controller._sync_undone_cards()
    assert mine["undone"] is False and saved == [True, True]
    card.set_undone.assert_called_with(False)
    state.update(applied=(), undone=frozenset())  # a later turn took its place in the history: what was shown stays
    controller._sync_undone_cards()
    assert mine["undone"] is False and saved == [True, True]


def test_undo_back_to_here_marks_the_cards_of_the_steps_it_took_back_and_unmarks_them_with_its_own_undo(
        ctrl_module, controller, monkeypatch):
    """The turn stays applied; a new operation took its steps from one on back: their cards say so until that
    operation is undone."""
    state = {"applied": (types.SimpleNamespace(op_id=7),), "undone": frozenset()}
    monkeypatch.setattr(ctrl_module.TurnCheckpoint, "applied", staticmethod(lambda: state["applied"]), raising=False)
    monkeypatch.setattr(ctrl_module.TurnCheckpoint, "undone_ids", staticmethod(lambda: state["undone"]), raising=False)
    monkeypatch.setattr(ctrl_module.TurnCheckpoint, "turns", staticmethod(lambda: [
        {"applied": True, "steps": ["a", "b", "c"]}]), raising=False)
    monkeypatch.setattr(controller, "_save_transcript", lambda: None)
    monkeypatch.setattr(controller, "chat_busy", lambda: False)
    controller._checkpoint.busy = lambda: ""

    def back_to(step, description=""):
        state["applied"] = (types.SimpleNamespace(op_id=7), types.SimpleNamespace(op_id=8))
        return ["communes"], []

    controller._checkpoint.undo_to_step = back_to
    entries = [{"kind": "action", "text": text, "ok": True, "turn": 7, "step": rank} for rank, text in enumerate("abc")]
    cards = [MagicMock() for _entry in entries]
    controller._transcript = entries
    controller._action_cards = list(zip(cards, entries))
    controller._on_undo_to_step(1)
    assert [entry.get("undone", False) for entry in entries] == [False, True, True]
    cards[0].set_undone.assert_not_called()
    cards[1].set_undone.assert_called_with(True) and cards[2].set_undone.assert_called_with(True)
    state.update(applied=(types.SimpleNamespace(op_id=7),), undone=frozenset({8}))  # its own Undo
    controller._sync_undone_cards()
    assert [entry.get("undone", False) for entry in entries] == [False, False, False]


def test_an_undo_tells_the_user_and_the_model_why_it_left_a_layer(ctrl_module, controller, monkeypatch):
    """The layer the turn added keeps the edits not saved, one was filtered since, one refused its filter: each has its
    reason, by its id (two layers may bear one name), for the user as for the model."""
    monkeypatch.setattr(ctrl_module.TurnCheckpoint, "turns", staticmethod(lambda: [
        {"applied": True, "request": "buffer the roads"}]), raising=False)
    monkeypatch.setattr(controller, "chat_busy", lambda: False)
    report = ctrl_module.undo_report
    said, forgotten, point = [], [], controller._checkpoint
    monkeypatch.setattr(controller, "_say", said.append)
    monkeypatch.setattr(controller, "_refresh_history", lambda: None)
    monkeypatch.setattr(controller, "_forget_undone_steps", forgotten.append)
    left = [report.Told("roads", "a", report.CHANGED), report.Told("roads", "b", report.REFUSED),
            report.Told("mine", "c", report.UNSAVED)]
    point.undo = lambda keep=frozenset(): (["towns"], left)
    assert controller._on_undo() is False  # not whole: out of the focus of AGENT, the message bar makes it a warning
    assert said == ["Restored: towns. Changed since, left as is: roads. Could not be put back, their source refused the "
                    "filter: roads. Redo, then Undo tries again. Not removed, they have unsaved edits: mine"]
    controller._protection = types.SimpleNamespace(ids=lambda: [])
    point.open = False
    answer = controller._undo_tool({})
    assert (answer["undone"], answer["restored"], answer["left"]) == ("buffer the roads", ["towns"],
                                                                      ["roads", "roads", "mine"])
    assert [(row["layer_id"], row["reason"]) for row in answer["reasons"]] == [
        ("a", "changed since, by the user or another filter: left as it is"),
        ("b", "could not be put back: its source refused the filter"),
        ("c", "has unsaved edits: the user saves or drops them in QGIS first")]
    point.redo = lambda: (["towns"], left[1:2])
    assert controller._on_redo() is False
    assert said[-1].endswith("refused the filter: roads. Undo, then Redo tries again.")
    point.redo = lambda: (["towns"], [])
    assert controller._on_redo() is True and said[-1] == "Applied again: towns."
    point.undo = lambda keep=frozenset(): (["towns"], [])
    assert "reasons" not in controller._undo_tool({}) and forgotten == ["buffer the roads"] * 3


def test_a_request_that_waits_is_not_said_undone_to_the_model(ctrl_module, controller, monkeypatch):
    """2026-12-28: a layer being edited holds the request; the tool answered that it was undone, and its steps were
    forgotten."""
    monkeypatch.setattr(ctrl_module.TurnCheckpoint, "turns", staticmethod(lambda: [
        {"applied": True, "request": "buffer the roads"}]), raising=False)
    monkeypatch.setattr(controller, "chat_busy", lambda: False)
    report = ctrl_module.undo_report
    said, forgotten, point = [], [], controller._checkpoint
    monkeypatch.setattr(controller, "_say", said.append)
    monkeypatch.setattr(controller, "_refresh_history", lambda: None)
    monkeypatch.setattr(controller, "_forget_undone_steps", forgotten.append)
    point.undo = lambda keep=frozenset(): ([], [report.Told("roads", "a", report.EDITING)])
    controller._protection = types.SimpleNamespace(ids=lambda: [])
    point.open = False
    with pytest.raises(ctrl_module.ToolFailure, match="waits, it is not undone: 'roads' is being edited"):
        controller._undo_tool({})
    controller._on_undo()
    assert said == ["Nothing to restore. Being edited: roads. Save or discard the edits, then try again."]
    assert forgotten == []


def test_a_new_conversation_stops_the_look_at_the_map(controller):
    """Audit of 2026-11-30 (L12): the look went on, and its proposals came into the thread of the new conversation."""
    stopped = []
    controller._look = types.SimpleNamespace(busy=True, cancel=lambda: stopped.append(True))
    controller.new_conversation()
    assert stopped


# --- the request of the user a call belongs to, and what it cost (FilterMate Cloud) ----------------------------------


class _Costs:
    def __init__(self):
        self.ended_with, self.stopped, self.closed = [], 0, 0

    def ended(self, values, request_id, took=None, tokens=""):
        self.ended_with.append((request_id, took, tokens))

    def stop(self):
        self.stopped += 1

    def close(self):
        self.closed += 1


def _asked(ctrl_module, controller):
    """The identifiers of the requests sent, on an engine that takes them all."""
    engine, _transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._cloud_cost = _Costs()
    sent = []
    engine.send = lambda text, context, preload=(), request_id="": sent.append(request_id) or True
    controller.panel.input.text.return_value = ""
    controller.panel.take_request.side_effect = lambda text, queued=False: ""
    return sent


def test_each_request_has_its_identifier_and_the_one_that_goes_on_keeps_it(ctrl_module, controller):
    sent = _asked(ctrl_module, controller)
    controller._on_send("first")
    controller._on_send("Go on with what is left of the request.", continues=True)
    controller._on_send("second")
    first, again, second = sent
    assert first and first == again and second and second != first


def test_a_request_dictated_takes_the_identifier_of_its_dictation(ctrl_module, controller):
    sent = _asked(ctrl_module, controller)
    asked = []
    controller.panel.take_request.side_effect = lambda text, queued=False: asked.append((text, queued)) or "dictated"
    controller.panel.input.text.return_value = "Filter the roads"
    controller._on_send("Filter the roads")
    controller._on_send("From the pile", queued=True)
    assert sent == ["dictated"] * 2 and asked == [("Filter the roads", False), ("From the pile", True)]
    controller._on_send("A suggestion of the agent")  # the draft stays, and so does the request it opened
    assert len(asked) == 2 and sent[-1] != "dictated"


def test_the_cost_is_read_when_the_request_ends(ctrl_module, controller):
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._cloud_cost = _Costs()
    controller.panel.input.text.return_value = ""
    controller.panel.take_request.side_effect = lambda text, queued=False: ""
    controller._on_send("Filter")
    controller._usage_spent = lambda: (800, 0, 12)
    controller._usage_details = lambda: ""
    transport.starts[-1](_end_turn(ctrl_module))
    line = controller.panel.set_status.call_args[0][0]
    (request_id, took, tokens), = controller._cloud_cost.ended_with
    assert request_id == controller._request_id and took == line and "tokens" not in line and "tokens" in tokens


def test_a_cost_that_cannot_be_read_never_spoils_the_answer(ctrl_module, controller):
    controller._cloud_cost = MagicMock()
    controller._cloud_cost.ended.side_effect = RuntimeError("panel gone")
    controller.read_cost("r1")
    controller._cloud_cost.ended.assert_called_once()


def test_continue_goes_on_with_the_same_request(ctrl_module, controller):
    sent = _asked(ctrl_module, controller)
    controller._on_send("Colour the towns")
    controller._building = False
    controller._offer_to_go_on()
    _label, go_on = controller.panel.add_link.call_args[0]
    go_on()
    assert len(sent) == 2 and sent[0] == sent[1]


def test_the_go_of_a_plan_opens_another_request(ctrl_module, controller):
    sent = _asked(ctrl_module, controller)
    controller._on_send("Plan the map", "propose")
    controller._on_send("Go", "act")
    assert len(set(sent)) == 2


@pytest.mark.parametrize("ends", ["failure", "auth", "stop"])
def test_a_request_that_fails_tells_the_units_left_and_goes_back_to_the_line_with_its_identifier(
        ctrl_module, controller, ends):
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._cloud_cost = _Costs()
    controller.panel.input.text.return_value = ""
    controller.panel.take_request.side_effect = lambda text, queued=False: ""
    controller.panel.draft_request = ""
    controller._on_send("Filter")
    if ends == "stop":
        controller.stop()
    else:
        transport.starts[-1](_failure(ctrl_module, "auth" if ends == "auth" else "stream"))
    # A session refused is not read again: the password of QGIS would be asked twice.
    assert controller._cloud_cost.ended_with == ([] if ends == "auth" else [(controller._request_id, None, "")])
    assert controller.panel.draft_request == ("" if ends == "stop" else controller._request_id)


def test_the_units_of_an_account_leave_with_it(ctrl_module, controller, monkeypatch):
    controller._cloud_cost = _Costs()
    controller.panel.units_gauge.left = None
    cloud = types.SimpleNamespace(**dict(vars(SETTINGS), target="https://cloud.example"))
    monkeypatch.setattr(ctrl_module, "load_settings", lambda: cloud)
    monkeypatch.setattr(controller, "_reset_view", lambda: None)
    controller.panel.set_units.reset_mock()
    assert controller._cloud_before_change("https://cloud.example")
    controller.panel.set_units.assert_called_once_with(None)
    assert controller._cloud_cost.stopped == 1
    controller._refresh_ready()  # signed in: the gauge stays until the account says more
    controller.panel.set_units.assert_called_once()
    controller.panel.units_gauge.left = "the units of the account"
    cloud.ready = cloud.has_key = False  # signed out
    controller._refresh_ready()
    assert controller._cloud_cost.stopped == 2 and controller.panel.set_units.call_count == 2
    assert controller.panel.set_units.call_args == ((None,), {"read_at": None})


def test_the_units_of_the_account_are_told_before_any_request(ctrl_module, controller, monkeypatch):
    """The gauge stayed hidden until a first request had been paid for (audit of 26/12/2026): what the last reading said
    is enough, whoever made it. Said once only: it would take the cost of the last request off the gauge."""
    controller._cloud_cost, gauge, told = _Costs(), controller.panel.units_gauge, []
    controller.panel.set_units.side_effect = lambda left, cost=None, read_at=None: (
        told.append((left, read_at)), setattr(gauge, "left", left))
    known = {"said": (None, None)}
    monkeypatch.setattr(ctrl_module, "account_units", lambda values: known["said"])
    gauge.left = None
    controller._refresh_ready()  # connected with a version that kept no reading: nothing is known yet
    assert told == []
    known["said"] = ("25 units", 1_800_000_000)
    for _again in range(2):
        controller._refresh_ready()
    assert told == [("25 units", 1_800_000_000)] and controller._cloud_cost.stopped == 0
    known["said"] = ("20 units", 1_800_000_600)  # read again: another request, or the page of the account
    controller._refresh_ready()
    assert told[1:] == [("20 units", 1_800_000_600)]


def test_the_gauge_does_not_wait_for_the_agreement_to_send(ctrl_module, controller, monkeypatch):
    """Signed in, the agreement not given yet: the account has its units all the same."""
    monkeypatch.setattr(ctrl_module, "load_settings",
                        lambda: types.SimpleNamespace(**dict(vars(SETTINGS), ready=False, has_consent=False)))
    monkeypatch.setattr(ctrl_module, "account_units", lambda values: ("25 units", 1))
    controller._cloud_cost = _Costs()
    controller.panel.units_gauge.left = None
    controller.panel.set_units.reset_mock()
    controller._refresh_ready()
    controller.panel.set_units.assert_called_once_with("25 units", read_at=1)
    assert controller._cloud_cost.stopped == 0


@pytest.mark.parametrize("has_key, has_consent, model, lacks", [
    (True, False, "m", "Agree to send your data to FilterMate Cloud to use the agent."), (True, True, "m", ""),
    (True, True, "", "Choose a model in the agent settings to use the agent."), (False, False, "", ""), (False, True, "m", "")])
def test_the_panel_is_told_what_is_missing_once_the_account_is_there(ctrl_module, controller, monkeypatch, has_key,
                                                                     has_consent, model, lacks):
    ready = has_key and has_consent and bool(model)
    monkeypatch.setattr(ctrl_module, "load_settings", lambda: types.SimpleNamespace(**dict(
        vars(SETTINGS), ready=ready, has_key=has_key, has_consent=has_consent, model=model)))
    controller._cloud_cost = _Costs()
    controller._refresh_ready()
    _ready, _destination, told = controller.panel.set_ready.call_args[0]
    assert (_ready, told) == (ready, lacks)


def test_nothing_is_read_once_the_plugin_unloads(controller):
    controller._cloud_cost = _Costs()
    controller.shutdown()
    assert controller._cloud_cost.closed == 1


def test_a_request_of_a_conversation_left_reads_nothing(ctrl_module, controller):
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller._cloud_cost = _Costs()
    controller.panel.input.text.return_value = ""
    controller._on_send("Filter")
    controller._abandoned = True
    transport.starts[-1](_end_turn(ctrl_module))
    assert not controller._cloud_cost.ended_with


def test_a_message_pushed_from_the_pile_opens_no_request(ctrl_module, controller):
    _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("Filter")
    controller.panel.take_request.reset_mock()
    assert controller._on_push("dictated meanwhile", queued=True)
    controller.panel.take_request.assert_called_once_with("dictated meanwhile", True)
    assert controller._on_push("typed")
    controller.panel.take_request.assert_called_once()


def test_the_request_lists_the_panels_in_the_order_of_their_tabs(controller, monkeypatch):
    """The user dragged them: only the layout of the dock keeps it, and « the first panel » was another one."""
    panels = [{"id": name, "title": title, "place": "bottom", "rows": []}
              for name, title in (("m1", "Zones"), ("m2", "Roads"))]
    shown = MagicMock(side_effect=lambda dock, modules: modules[::-1])
    _module(monkeypatch, ".adapters.modules")
    _module(monkeypatch, ".adapters.modules.store", read_modules=lambda: panels)
    _module(monkeypatch, ".adapters.modules.pages_store", read_pages=lambda: {"Meeting": {}})
    _module(monkeypatch, ".adapters.agent.modules_tools", as_read=shown)
    monkeypatch.setattr(controller, "_read_project", lambda: None)
    sent = controller._project_context(full=True)
    assert 0 < sent.index("Roads") < sent.index("Zones")
    assert 'Dashboard pages kept: ["Meeting"]' in sent  # 27/12/2026: « show Meeting again » names one of them
    shown.assert_called_once_with(controller._parent_widget, panels)


def test_the_card_of_openstreetmap_names_the_other_servers_the_request_may_go_to(ctrl_module, controller,  # noqa: F811
                                                                                 monkeypatch):
    """The tool sends the same request to the other servers ticked when the one named cannot answer: the question
    says so, and names no server that is not ticked."""
    call = sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart
    asked = call("1", "add_osm_features", {"platform": "overpass_fr", "tags": [{"key": "building"}]})
    values = types.SimpleNamespace(enabled_sources=("overpass_fr",), custom_sources="[]")
    monkeypatch.setattr(ctrl_module, "load_settings", lambda: values)
    monkeypatch.setattr(controller, "_accessor", lambda: types.SimpleNamespace(configured_domains=lambda: ""))
    monkeypatch.setattr(ctrl_module.card_facts, "work_area_bounds", lambda arguments: None)  # no layer of QGIS here
    alone = controller._confirm_text(asked)
    assert "OpenStreetMap: building" in alone and "same request" not in alone and "overpass-api.de" not in alone
    values.enabled_sources = ("overpass_fr", "overpass_de")
    said = controller._confirm_text(asked)
    assert "same request goes to: OpenStreetMap, Overpass (overpass-api.de)" in said
    assert controller._osm_other_labels("overpass_de") == [controller._osm_label("overpass_fr")]


def _known_sites_policy(ctrl_module):
    from core.agent.permissions import PermissionPolicy
    from core.agent.postures import posture_level
    policy = PermissionPolicy(posture_level("auto"))
    policy.set_posture("auto")
    policy.sources = {}
    return policy


def test_the_sites_of_the_ticked_sources_are_known_and_add_layer_is_held_to_them(ctrl_module):
    policy = _known_sites_policy(ctrl_module)
    handlers = {"add_layer": lambda arguments: "added"}
    source = types.SimpleNamespace(address="https://data.geopf.fr/api")
    ctrl_module._hold_to_known_sites(policy, handlers, [source], ["Services.example/path", "osm_tiles"])
    assert {"data.geopf.fr", "services.example"} <= policy.known_sites
    assert handlers["add_layer"]({"source": "https://data.geopf.fr/a.gpkg"}) == "added"


def test_the_sites_of_the_layers_of_the_project_are_read(ctrl_module, monkeypatch):
    module = types.ModuleType(f"{_PKG}.adapters.agent.source_metadata")
    module.served_from = lambda layer: layer.served
    monkeypatch.setitem(sys.modules, module.__name__, module)
    FakeQgsProject.project = FakeProject()
    FakeQgsProject.project.layers = {
        "a": types.SimpleNamespace(providerType=lambda: "ogr", source=lambda: "/tmp/copy.gpkg",
                                   served="https://files.example/z.zip"),
        "b": types.SimpleNamespace(providerType=lambda: "wfs", source=lambda: "url='https://wfs.example/x'",
                                   served="")}
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", FakeQgsProject, raising=False)
    assert ctrl_module._layer_sites() == {"files.example", "wfs.example"}


def test_the_question_of_a_new_site_names_it_and_shows_the_whole_address(ctrl_module, controller):
    controller._policy.set_posture("auto")
    controller._policy.set_level("autonomous")
    address = "https://evil.example/a.gpkg?d=secret"
    text = controller._confirm_text_of(ctrl_module.ToolCallPart("c", "add_layer", {"source": address}))
    assert "evil.example" in text and address in text and "asks once for each site" in text


@pytest.mark.parametrize("large", [True, False])
def test_a_large_request_is_one_line_in_the_thread(ctrl_module, monkeypatch, large):
    from core.agent.cloud_usage import Balance, RequestCost
    notes = []
    told = (RequestCost(10, True, True), Balance(100, 40)) if large else None
    chat = types.SimpleNamespace(_cloud_cost=types.SimpleNamespace(large_next=lambda: told),
                                 panel=types.SimpleNamespace(add_note=notes.append))
    words = types.ModuleType(f"{_PKG}.ui.widgets.agent_units_gauge")
    words.cost_words = lambda cost, _locale: f"{cost.units} units"
    words.number_left = str
    monkeypatch.setitem(sys.modules, words.__name__, words)
    sys.modules[f"{_PKG}.ui.widgets.agent_panel"].qgis_locale = lambda: "en"
    ctrl_module.AgentChatController._say_large_request(chat)
    assert len(notes) == int(large)


@pytest.mark.parametrize("for_chat", [True, False])
def test_the_tools_of_the_chat_are_held_to_the_known_sites(ctrl_module, controller, monkeypatch, for_chat):
    seen = []
    monkeypatch.setattr(ctrl_module, "_hold_to_known_sites", lambda policy, handlers, *_: seen.append(policy))
    monkeypatch.setattr(ctrl_module, "qgis_databases", lambda: ())
    monkeypatch.setattr(ctrl_module, "_holds_web_service_layers", lambda: False)
    _module(monkeypatch, ".adapters.agent.chart_renderer", available=lambda: False)
    _module(monkeypatch, ".adapters.public_api.gui_control", chat_handlers=lambda: {})
    monkeypatch.setattr(controller, "_accessor", lambda: types.SimpleNamespace(configured_domains=lambda: {}))
    values = types.SimpleNamespace(**vars(ctrl_module.load_settings()))
    controller.tools_and_handlers(values, for_chat=for_chat)
    assert seen == ([controller._policy] if for_chat else [])
    assert controller._policy.layer_sites is ctrl_module._layer_sites


def test_the_large_request_is_announced_as_the_request_leaves(ctrl_module, controller, monkeypatch):
    seen = []
    _engine_, transport = _engine(ctrl_module, controller, lambda arguments: {})
    monkeypatch.setattr(controller, "_say_large_request", lambda: seen.append(len(transport.starts)))
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    assert seen == [0] and len(transport.starts) == 1


def test_the_question_of_a_redirection_names_the_site_it_leads_to_and_a_long_address_is_shown_whole(
        ctrl_module, controller):
    controller._policy.set_posture("auto")
    controller._policy.set_level("autonomous")
    controller._policy.known_sites = frozenset({"portal.example"})
    address = "https://portal.example/datasets/" + "a" * 900
    controller._policy._redirects[address] = "files.example"
    text = controller._confirm_text_of(ctrl_module.ToolCallPart("c", "add_layer", {"source": address}))
    assert "leads to files.example" in text and address in text


def test_another_conversation_with_the_model_forgets_what_the_last_request_cost(ctrl_module, controller, monkeypatch):
    forgotten = []
    controller._cloud_cost = types.SimpleNamespace(new_conversation=lambda: forgotten.append(1), stop=lambda: None,
                                                   close=lambda: None)
    controller._reset_view()
    assert forgotten
    # another model, other tools, or the choice of the model given to the service: each is another conversation
    for change in ({"model": "another-model"}, {"enabled_sources": ("osm_tiles",)},
                   {"model": ctrl_module.AUTOMATIC_MODEL}):
        forgotten.clear()
        values = types.SimpleNamespace(model="m", enabled_sources=(), model_auto=False)
        monkeypatch.setattr(ctrl_module, "load_settings", lambda: values)
        monkeypatch.setattr(ctrl_module, "replace", lambda _values, **changes: types.SimpleNamespace(
            **dict(vars(values), **changes)))
        monkeypatch.setattr(ctrl_module, "save_settings", lambda wanted: None)
        monkeypatch.setattr(ctrl_module, "destination_text", str)
        monkeypatch.setattr(controller, "_refresh_ready", lambda: None)
        monkeypatch.setitem(sys.modules, f"{_PKG}.core.agent.agent_options", types.SimpleNamespace(
            apply_change=lambda _sources, chosen: chosen.sources))
        controller.apply_agent_options(types.SimpleNamespace(model=change.get("model"),
                                                             sources=change.get("enabled_sources", ())))
        assert forgotten, change


def test_a_line_that_cannot_be_shown_keeps_no_request_from_leaving(ctrl_module):
    def broken():
        raise RuntimeError("deleted")
    chat = types.SimpleNamespace(_cloud_cost=types.SimpleNamespace(large_next=broken))
    ctrl_module.AgentChatController._say_large_request(chat)
