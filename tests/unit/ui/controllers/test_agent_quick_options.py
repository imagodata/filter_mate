# -*- coding: utf-8 -*-
"""The model, the sources and the MCP server changed from the agent: from the menu of the AGENT panel at once,
from the chat once the request ends (2026-11-16). QGIS stays mocked by the root conftest; the controller is loaded
for real under a synthetic package."""
import importlib
import importlib.util
import pathlib
import sys
import types
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_quick_options_test"


def _load():
    for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.controllers", _ROOT / "ui" / "controllers")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    stubs = [name for name in ("qgis.PyQt.QtNetwork", "qgis.PyQt.QtXml") if name not in sys.modules]
    sys.modules.update({name: MagicMock() for name in stubs})
    try:  # bound at import; taken out again so that no other test sees them
        return (importlib.import_module(f"{_PKG}.ui.controllers.agent_chat_controller"),
                importlib.import_module(f"{_PKG}.adapters.agent.settings"))
    finally:
        for name in stubs:
            sys.modules.pop(name, None)


chat_controller, agent_settings = _load()
Controller = chat_controller.AgentChatController
CLOUD = agent_settings.target_of("")


# --- one way to apply a change, at once (a click) or once the request ends (the agent) ---------------------------


from core.agent.agent_options import PROVIDER, Change  # noqa: E402


@pytest.fixture
def host(monkeypatch):
    store = {"values": agent_settings.AgentSettings(model="claude-haiku-5-5", consent=True, consent_target=CLOUD,
                                                    authcfg="key1", key_target=CLOUD, enabled_sources=("datagouv",))}
    monkeypatch.setattr(chat_controller, "load_settings", lambda: store["values"])
    monkeypatch.setattr(chat_controller, "save_settings", lambda values: store.update(values=values))
    made = SimpleNamespace(_reset_view=MagicMock(), _restart_engine=MagicMock(), _sync_mcp=MagicMock(),
                           _refresh_ready=MagicMock(), _say=MagicMock(), _pending_options=[], store=store)
    made.apply_agent_options = lambda change: Controller.apply_agent_options(made, change)
    made._click_option = lambda change: Controller._click_option(made, change)
    made._options_sources = lambda values: Controller._options_sources(made, values)
    made._policy, made._transcript, made._recap_from = MagicMock(), [], 0
    made.panel = SimpleNamespace(set_status=MagicMock(), fill_options=MagicMock())
    made._memory_generation = 0
    for name in ('_activity', '_set_activity', '_confirm_action'):
        setattr(made, name, types.MethodType(getattr(Controller, name), made))
    made._engine = None
    made.chat_busy = lambda: made._engine is not None and made._engine.busy
    return made


def test_a_click_applies_at_once(host):
    Controller.apply_agent_options(host, Change(sources_on=("osm_tiles",)))
    assert host.store["values"].enabled_sources == ("datagouv", "osm_tiles")
    host._restart_engine.assert_called_once()
    host._reset_view.assert_not_called()


def test_the_mcp_server_follows(host):
    Controller.apply_agent_options(host, Change(mcp_server=True))
    assert host.store["values"].mcp_enabled is True
    host._sync_mcp.assert_called_once()
    host._restart_engine.assert_not_called()


def test_a_source_ticked_or_unticked_reaches_the_mcp_server(host):
    host.store["values"] = agent_settings.AgentSettings(model="m", consent=True, authcfg="key1",
                                                        enabled_sources=("datagouv", "osm_tiles"), mcp_enabled=True)
    Controller.apply_agent_options(host, Change(sources_off=("osm_tiles",)))
    assert host.store["values"].enabled_sources == ("datagouv",)
    host._sync_mcp.assert_called_once()  # the tools the other applications see follow the sources
    host._sync_mcp.reset_mock()
    Controller.apply_agent_options(host, Change(sources_on=("osm_tiles",)))
    host._sync_mcp.assert_called_once()


def test_a_change_that_touches_neither_sources_nor_server_leaves_the_mcp_server(host):
    Controller.apply_agent_options(host, Change(sources_on=("datagouv",)))  # already on
    host._sync_mcp.assert_not_called()


def test_a_server_that_fails_after_a_source_change_stays_ticked(host):
    host.store["values"] = agent_settings.AgentSettings(model="m", consent=True, authcfg="key1",
                                                        enabled_sources=("datagouv",), mcp_enabled=True)
    host._mcp = SimpleNamespace(error="tools unavailable")
    Controller.apply_agent_options(host, Change(sources_off=("datagouv",)))
    assert host.store["values"].mcp_enabled is True  # the user did not ask for the server to go


def test_a_pending_change_applies_over_the_current_settings(host):
    host._pending_options.append(Change(sources_off=("datagouv",)))
    host.store["values"] = agent_settings.AgentSettings(  # the user ticked another meanwhile, from the menu
        model="m", consent=True, authcfg="key1", enabled_sources=("datagouv", "ign_wfs"))
    Controller._apply_pending_options(host)
    assert host.store["values"].enabled_sources == ("ign_wfs",) and host._pending_options == []


def test_nothing_applies_during_the_request(host):
    host._pending_options.append(Change(sources_on=("osm_tiles",)))
    assert host.store["values"].enabled_sources == ("datagouv",)  # queued only


def test_a_click_during_a_request_waits_for_its_end(host):
    host._engine = SimpleNamespace(busy=True)
    Controller._click_option(host, Change(sources_on=("osm_tiles",)))
    assert host._pending_options == [Change(sources_on=("osm_tiles",))]
    assert host.store["values"].enabled_sources == ("datagouv",)
    host._engine = None
    Controller._click_option(host, Change(sources_on=("osm_tiles",)))
    assert host.store["values"].enabled_sources == ("datagouv", "osm_tiles")


def test_the_menu_is_filled_from_the_settings(host, monkeypatch):
    monkeypatch.setattr(chat_controller, "qgis_databases", lambda: [])
    host.panel = SimpleNamespace(fill_options=MagicMock(), save_project_action=MagicMock())
    host._mcp = SimpleNamespace(busy=False)
    Controller._fill_options(host)
    sources, models = host.panel.fill_options.call_args.args
    assert [source_id for source_id, _name in sources] == ["datagouv"]  # only the ticked ones: the rest is in Settings
    assert models == [("claude-haiku-5-5", True), ("claude-sonnet-5-6", False)]
    host.panel.save_project_action.setEnabled.assert_called_once()


def test_the_menu_has_the_model_typed_and_none_before_the_agent_is_ready(host, monkeypatch):
    monkeypatch.setattr(chat_controller, "qgis_databases", lambda: [])
    host.panel = SimpleNamespace(fill_options=MagicMock(), save_project_action=MagicMock())
    host.store["values"] = replace(host.store["values"], model="claude-opus-5-5")
    Controller._fill_options(host)
    assert host.panel.fill_options.call_args.args[1] == [
        ("claude-haiku-5-5", False), ("claude-sonnet-5-6", False), ("claude-opus-5-5", True)]
    host.store["values"] = replace(host.store["values"], key_target="https://other.example.org")  # no session there
    Controller._fill_options(host)
    assert host.panel.fill_options.call_args.args[1] == []


def test_another_model_keeps_the_thread_the_account_and_the_consent(host):
    host._transcript = ["a", "b"]
    before = host.store["values"]
    Controller._on_model_chosen(host, "claude-sonnet-5-5")
    assert host.store["values"] == replace(before, model="claude-sonnet-5-5")
    host._reset_view.assert_not_called()
    host._restart_engine.assert_called_once()
    host._policy.forget.assert_called_once()
    assert host._recap_from == 2  # the new model is not told what came before
    host._sync_mcp.assert_not_called()


def test_the_model_in_use_clicked_again_changes_nothing(host):
    Controller._on_model_chosen(host, "claude-haiku-5-5")
    host._restart_engine.assert_not_called()
    host._policy.forget.assert_not_called()
    host._say.assert_not_called()


def test_a_model_clicked_during_a_request_waits_for_its_end(host):
    host._engine = SimpleNamespace(busy=True)
    Controller._on_model_chosen(host, "claude-sonnet-5-5")
    assert [change.model for change in host._pending_options] == ["claude-sonnet-5-5"]
    assert host.store["values"].model == "claude-haiku-5-5"
    host._engine = None
    Controller._apply_pending_options(host)
    assert host.store["values"].model == "claude-sonnet-5-5"


# --- the tools of the chat: they queue, the end of the request applies ----------------------------------------------

def _tools_host(host, monkeypatch):
    monkeypatch.setattr(chat_controller, "qgis_databases", lambda: [])
    return host


def test_turn_off_queues_without_changing(host, monkeypatch):
    _tools_host(host, monkeypatch)
    answer = Controller._turn_off_options_tool(host, {"sources": ["datagouv"]})
    assert answer == {"turned_off": ["datagouv"], "already": [], "applies": "after this request"}
    assert [change.sources_off for change in host._pending_options] == [("datagouv",)]
    assert host.store["values"].enabled_sources == ("datagouv",)


def test_the_agent_cannot_turn_on_another_provider(host, monkeypatch):
    _tools_host(host, monkeypatch)
    with pytest.raises(chat_controller.ToolFailure, match="FilterMate Cloud only"):
        Controller._turn_on_options_tool(host, {"provider": "ollama · qwen3:8b"})
    answer = Controller._turn_on_options_tool(host, {"provider": PROVIDER})
    assert answer["already"] == [PROVIDER] and host._pending_options == []


def test_a_call_with_nothing_or_an_unknown_source_fails(host, monkeypatch):
    ToolFailure = chat_controller.ToolFailure  # the class of the package loaded here
    _tools_host(host, monkeypatch)
    with pytest.raises(ToolFailure):
        Controller._turn_off_options_tool(host, {})
    with pytest.raises(ToolFailure, match="nowhere"):
        Controller._turn_on_options_tool(host, {"sources": ["nowhere"]})
    assert host._pending_options == []


def test_the_options_read(host, monkeypatch):
    _tools_host(host, monkeypatch)
    view = Controller._agent_options_tool(host, {})
    assert view["provider"] == PROVIDER and view["providers"] == [PROVIDER]
    row = next(source for source in view['sources'] if source['id'] == 'datagouv')
    assert row['title'] == 'data.gouv.fr' and row['group'] == 'open_data' and row['on'] is True
    assert row['origin'] == 'official' and 'France' in row['description']


# --- 2026-11-16, review of #505 -------------------------------------------------------------------------------------

def test_a_click_during_a_recipe_waits_and_says_so(host):
    host._engine, host._building, host._replaying = None, False, True
    host.panel = SimpleNamespace(set_status=MagicMock())
    host.chat_busy = lambda: True
    Controller._click_option(host, Change(sources_on=("osm_tiles",)))
    assert len(host._pending_options) == 1 and host.store["values"].enabled_sources == ("datagouv",)
    host.panel.set_status.assert_called_once()


def test_the_mcp_server_does_not_wait_for_the_request(host):
    host.panel = SimpleNamespace(set_status=MagicMock())
    host.chat_busy = lambda: True
    Controller._click_option(host, Change(mcp_server=True))
    assert host._pending_options == [] and host.store["values"].mcp_enabled is True


def test_an_mcp_server_that_fails_is_unticked(host):
    host._mcp = SimpleNamespace(error="port taken")
    Controller.apply_agent_options(host, Change(mcp_server=True))
    assert host.store["values"].mcp_enabled is False


def _call(arguments):
    from core.agent.messages import ToolCallPart
    return ToolCallPart("c1", "turn_on_agent_options", arguments)


def test_nothing_to_turn_on_asks_nothing(host, monkeypatch):
    _tools_host(host, monkeypatch)
    host._ask_user = MagicMock(return_value=False)
    assert Controller.confirm(host, _call({"sources": ["datagouv"]})) is True  # already on
    host._ask_user.assert_not_called()


def test_the_question_names_the_sources_and_where_data_goes(host, monkeypatch):
    _tools_host(host, monkeypatch)
    monkeypatch.setattr(chat_controller, "_tr", lambda text: text)  # the words themselves, not a mocked Qt
    monkeypatch.setattr(chat_controller, "source_group_titles", lambda: [("connectors", "MCP connectors")])
    host._ask_user = MagicMock(return_value=True)
    host._turn_on_question = lambda change: Controller._turn_on_question(host, change)
    assert Controller.confirm(host, _call({"sources": ["osm_mcp"], "mcp_server": True})) is True
    question = host._ask_user.call_args.args[1]
    assert "(MCP connectors)" in question and "sends what the agent asks to" in question
    assert "other applications on this computer" in question and "osm_mcp" not in question


def test_closing_the_project_keeps_what_the_user_clicked(monkeypatch):
    clicked = Change(sources_on=("osm_tiles",))
    queued = Change(sources_off=("datagouv",), by_agent=True)
    host = MagicMock()
    host._pending_options = [clicked, queued, Change(model="claude-sonnet-5-5")]
    host._replaying, host._engine = False, None
    Controller._on_project_cleared(host)
    assert len(host._pending_options) == 2 and host._pending_options[0] is clicked
    assert not any(change.by_agent for change in host._pending_options)


def test_the_tools_of_the_chat_mark_what_they_queue(host, monkeypatch):
    _tools_host(host, monkeypatch)
    Controller._turn_off_options_tool(host, {"sources": ["datagouv"]})
    Controller._turn_on_options_tool(host, {"sources": ["osm_tiles"]})
    assert [change.by_agent for change in host._pending_options] == [True, True]
