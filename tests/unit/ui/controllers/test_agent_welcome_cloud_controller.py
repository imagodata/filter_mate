# -*- coding: utf-8 -*-
"""« Try it on this project » in the controller (2026-12-20, review of the welcome with FilterMate Cloud): FilterMate
Cloud made the destination only for an account that can be used and only just before its request, the provider of
before kept and put back when the request is not sent, the consent asked by the settings once, and what the welcome
started stopped by the dock, another project or another provider.

The controller and agent_welcome_cloud.py are loaded for real under a synthetic package, their methods run on a small
host (as test_agent_quick_options.py does); QGIS stays mocked by the root conftest, and the settings are a dict that
fills the session of FilterMate Cloud as load_settings does.
"""
import importlib
import pathlib
import sys
import types
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_welcome_cloud_controller_test"


def _load():
    for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.controllers", _ROOT / "ui" / "controllers")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    stubs = [name for name in ("qgis.PyQt.QtNetwork", "qgis.PyQt.QtXml") if name not in sys.modules]
    sys.modules.update({name: MagicMock() for name in stubs})
    try:  # bound at import; taken out again so that no other test sees them
        return (importlib.import_module(f"{_PKG}.ui.controllers.agent_chat_controller"),
                importlib.import_module(f"{_PKG}.adapters.agent.settings"),
                importlib.import_module(f"{_PKG}.ui.controllers.agent_welcome_cloud"),
                importlib.import_module(f"{_PKG}.core.agent.agent_options"))
    finally:
        for name in stubs:
            sys.modules.pop(name, None)


chat_controller, agent_settings, welcome_module, agent_options = _load()
Controller = chat_controller.AgentChatController
AgentSettings, ProviderEntry = agent_settings.AgentSettings, agent_options.ProviderEntry
CLOUD = chat_controller.PRESETS["filtermate_cloud"][1]
REQUEST = "Read this project and propose the dashboards that fit it"
CONSENT = "Choose a model and agree to send your data to use the agent."
WAIT = "Wait for the end of the request, then try again."
BEFORE = AgentSettings(preset="anthropic", model="claude-x", authcfg="key1", key_target="https://api.anthropic.com",
                       send_values=False)


class Store:
    """The settings as load_settings and save_settings keep them: FilterMate Cloud reads its session by its address."""

    def __init__(self, values, sessions=(CLOUD,)):
        self.values, self.sessions, self.saved = values, set(sessions), 0

    def load(self):
        values = self.values
        if values.preset == "filtermate_cloud":
            ref = "cloud-session" if values.target in self.sessions else ""
            return replace(values, authcfg=ref, key_target=values.target if ref else "")
        return values

    def save(self, values):
        self.saved += 1
        self.values = replace(values, authcfg="", key_target="") if values.preset == "filtermate_cloud" else values


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class Account:
    """The Cloud account page the welcome reads, signed in, its profile what GET /v1/me answers."""

    def __init__(self, status, words="Signed in as a@example.test"):
        self.account_changed = FakeSignal()
        self.login = SimpleNamespace(active=False, trial_units=0, completed=FakeSignal(), failed=FakeSignal(),
                                     cancelled=FakeSignal())
        self.note = SimpleNamespace(text=lambda: words)
        self.signed_in, self.expired, self.read, self.answer, self._status = True, False, False, status, {}

    @property
    def status(self):
        return dict(self._status)

    def forget_reading(self):
        self._status, self.read = {}, False

    def refresh(self):
        self._status, self.read = dict(self.answer), True
        return True


ACTIVE = {"subscription_status": "active", "plan": "essential", "remaining_units": 12}


@pytest.fixture
def host(monkeypatch):
    store, providers = Store(BEFORE), {"list": ()}
    monkeypatch.setattr(chat_controller, "load_settings", store.load)
    monkeypatch.setattr(chat_controller, "save_settings", store.save)
    monkeypatch.setattr(chat_controller, "read_providers", lambda: providers["list"])
    monkeypatch.setattr(chat_controller, "write_providers", lambda entries: providers.update(list=tuple(entries)))
    words = SimpleNamespace(translate=lambda context, text: text)
    monkeypatch.setattr(chat_controller, "QCoreApplication", words)
    monkeypatch.setattr(welcome_module, "QCoreApplication", words)
    made = SimpleNamespace(store=store, providers=providers, vector=True, sends=[])
    for name in ("welcome_moment", "send_on_cloud", "use_cloud", "put_back_provider", "_provider_changed",
                 "cloud_origin", "try_cloud", "welcome_cloud", "_on_send", "_build_engine", "chat_busy"):
        setattr(made, name, types.MethodType(getattr(Controller, name), made))
    made.has_vector_layer = lambda: made.vector
    made._restart_engine, made._refresh_ready, made._policy = MagicMock(), MagicMock(), MagicMock()
    made._settings_dialog = MagicMock(return_value=False)  # the consent asked, and the box closed
    made._set_request_posture, made._standing_of, made._posture = MagicMock(), MagicMock(), "act"
    made._mcp, made._look = SimpleNamespace(busy=False), SimpleNamespace(busy=False)
    made._engine, made._building, made._replaying, made._settings_open = None, False, False, False
    made._transcript, made._recap_from, made._memory_request = ["a", "b", "c"], 0, 0
    made._parent_widget = SimpleNamespace(isVisible=lambda: True)
    made._cloud_before = made._welcome_cloud = None
    made._cloud_before_change = lambda origin: True
    made.panel = MagicMock()
    return made


def _provider(values):
    return (values.preset, values.model, values.base_url, values.consent, values.consent_target, values.authcfg,
            values.key_target)


# --- where the welcome signs in, and FilterMate Cloud made the destination ------------------------------------------

def test_the_cloud_signed_in_to_is_the_one_set_up_else_the_usual_one(host):
    assert host.cloud_origin() == CLOUD
    host.store.values = AgentSettings(preset="filtermate_cloud", model="m", base_url="https://cloud.example/")
    assert host.cloud_origin() == "https://cloud.example"


def test_cloud_made_the_destination_keeps_the_provider_of_before_and_its_key(host):
    host.use_cloud(CLOUD)
    values = host.store.load()
    assert (values.preset, values.target, values.has_consent) == ("filtermate_cloud", CLOUD, False)
    assert values.model == chat_controller.MODEL_SUGGESTIONS["filtermate_cloud"][0]
    assert values.send_values is False  # the other settings stay as they were
    # The provider of before is in the list, its key with it, even without its consent: never a key left orphan
    assert host.providers["list"][0] == ProviderEntry("anthropic", "claude-x", "", "key1", "",
                                                      "https://api.anthropic.com")
    host._restart_engine.assert_called_once()
    host._policy.forget.assert_called_once()
    host._refresh_ready.assert_called_once()
    assert host._recap_from == len(host._transcript)  # the next conversation is not told what came before
    assert host._cloud_before[0] == BEFORE


def test_a_cloud_set_up_before_comes_back_with_its_model_and_its_consent(host):
    host.providers["list"] = (ProviderEntry("filtermate_cloud", "cloud-model", "", consent_target=CLOUD),)
    host.use_cloud(CLOUD)
    values = host.store.load()
    assert values.model == "cloud-model" and values.has_consent and values.ready


def test_the_cloud_in_use_is_left_as_it_is(host):
    host.store.values = AgentSettings(preset="filtermate_cloud", model="m")
    host.use_cloud(CLOUD)
    assert host.store.saved == 0 and host._cloud_before is None
    host._restart_engine.assert_not_called()


# --- send_on_cloud: nothing changes before it can send ------------------------------------------------------------

@pytest.mark.parametrize("busy", ["request", "replay", "mcp", "settings"])
def test_a_request_under_way_is_waited_for_before_anything_changes(host, busy):
    if busy == "request":
        host._engine = SimpleNamespace(busy=True)
    elif busy == "replay":
        host._replaying = True
    elif busy == "mcp":
        host._mcp.busy = True
    else:
        host._settings_open = True
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, WAIT)
    assert host.store.saved == 0 and host.providers["list"] == ()
    host._settings_dialog.assert_not_called()


def test_a_provider_ready_is_never_replaced_from_the_welcome(host):
    host.store.values = replace(BEFORE, consent=True, consent_target="https://api.anthropic.com")
    assert host.store.load().ready
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, "")
    assert host.store.saved == 0 and host.providers["list"] == () and host._cloud_before is None
    host._settings_dialog.assert_not_called()


def test_a_project_without_a_vector_layer_sends_nothing_and_says_so(host):
    host.vector = False
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, "Add a vector layer to the project to create a widget.")
    assert host.store.saved == 0


def test_the_real_path_asks_the_consent_once_and_puts_the_provider_back_when_it_is_refused(host):
    sent, words = host.send_on_cloud(CLOUD, REQUEST)
    assert (sent, words) == (False, CONSENT)
    host._settings_dialog.assert_called_once_with()  # _on_send, _build_engine: the settings ask the consent
    assert _provider(host.store.load()) == _provider(BEFORE)  # back as it was, its key with it
    assert host._cloud_before is None and host._memory_request == 0
    assert host._engine is None and host._building is False


def test_the_settings_open_never_open_a_second_box(host):
    host.use_cloud(CLOUD)
    host._settings_open = True  # a sign-in ended behind the settings dialog
    assert host._build_engine() is None
    host._settings_dialog.assert_not_called()


def test_a_request_sent_keeps_cloud_and_calls_for_the_card_of_the_duos(host):
    asked = []
    host._on_send = lambda text, **kwargs: asked.append((text, kwargs)) or True
    assert host.send_on_cloud(CLOUD, REQUEST) == (True, "")
    assert asked == [(REQUEST, {"rules": ("dashboard_asked",)})]
    assert host.store.load().preset == "filtermate_cloud" and host._cloud_before is None


def test_a_request_not_sent_for_another_reason_puts_the_provider_back_without_words(host):
    host._on_send = lambda text, **kwargs: False  # _build_engine said why, under the line
    host.providers["list"] = (ProviderEntry("filtermate_cloud", "cloud-model", "", consent_target=CLOUD),)
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, "")
    assert _provider(host.store.load()) == _provider(BEFORE)


def test_a_provider_chosen_since_is_never_replaced(host):
    host.use_cloud(CLOUD)
    host.store.values = AgentSettings(preset="ollama", model="qwen3:8b", consent=True,
                                      consent_target="http://localhost:11434")  # chosen in the settings meanwhile
    assert host.put_back_provider() is False
    assert host.store.values.preset == "ollama"


# --- the moment of a click ----------------------------------------------------------------------------------------

def test_the_moment_of_a_click_changes_with_another_provider_a_request_the_dock_or_the_settings(host):
    moment = host.welcome_moment()
    assert host.welcome_moment() == moment
    host.store.values = AgentSettings(preset="filtermate_cloud", model="m", consent=True, consent_target=CLOUD)
    assert host.store.load().ready and host.welcome_moment()[0] is False  # Cloud ready is the click's own end
    host.store.values = replace(BEFORE, consent=True, consent_target="https://api.anthropic.com")
    assert host.store.load().ready and host.welcome_moment() != moment  # another provider set up
    host.store.values = BEFORE
    host._memory_request += 1
    assert host.welcome_moment() != moment
    host._memory_request -= 1
    host._parent_widget = SimpleNamespace(isVisible=lambda: False)
    assert host.welcome_moment() != moment
    host._parent_widget = SimpleNamespace(isVisible=lambda: True)
    host._settings_open = True
    assert host.welcome_moment() != moment


# --- try_cloud: the click, on the real welcome, to the consent box --------------------------------------------------

def test_the_click_reads_the_account_then_asks_the_consent_and_says_it_refused(host, monkeypatch):
    account = Account(ACTIVE)
    monkeypatch.setattr(welcome_module, "_account_page", lambda chat: account)
    assert host.try_cloud() is False
    assert isinstance(host._welcome_cloud, welcome_module.WelcomeCloud)
    host._settings_dialog.assert_called_once_with()
    assert _provider(host.store.load()) == _provider(BEFORE)
    host.panel.set_cloud_words.assert_called_with(CONSENT, "")
    # The consent given this time: the click sends, once
    host._settings_dialog.reset_mock()
    host._on_send = lambda text, **kwargs: host.sends.append(text) or True
    assert host.try_cloud() is True and host.sends == [REQUEST]
    host.panel.set_cloud_words.assert_called_with("", "")


def test_the_click_on_an_account_that_cannot_be_used_switches_nothing(host, monkeypatch):
    account = Account({"subscription_status": "none", "checkout_available": True}, words="Connected.")
    monkeypatch.setattr(welcome_module, "_account_page", lambda chat: account)
    assert host.try_cloud() is False
    assert host.store.saved == 0 and host.providers["list"] == ()
    host.panel.set_cloud_words.assert_called_with("Connected.", "plans")


# --- what stops what the welcome started ----------------------------------------------------------------------------

@pytest.mark.parametrize("method", ["stop", "_on_project_read", "_on_project_cleared"])
def test_the_dock_closed_or_another_project_stops_the_welcome(method):
    host = MagicMock()
    getattr(Controller, method)(host)
    host._welcome_cloud.stop.assert_called_once_with()


@pytest.mark.parametrize("values, stopped", [
    (replace(BEFORE, consent=True, consent_target="https://api.anthropic.com"), True),  # another provider set up
    (AgentSettings(preset="filtermate_cloud", model="m", consent=True, consent_target=CLOUD,
                   authcfg="s", key_target=CLOUD), False),  # FilterMate Cloud ready: the end of the click itself
    (BEFORE, False),
])
def test_another_provider_set_up_stops_the_welcome(monkeypatch, values, stopped):
    monkeypatch.setattr(chat_controller, "load_settings", lambda: values)
    monkeypatch.setattr(chat_controller, "read_effort", lambda values: "")
    host = MagicMock()
    host._header_label = None
    Controller._refresh_ready(host)
    assert host._welcome_cloud.stop.called is stopped
