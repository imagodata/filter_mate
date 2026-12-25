# -*- coding: utf-8 -*-
"""« Try it on this project » in the controller (2026-12-20, reviews of the welcome with FilterMate Cloud): FilterMate
Cloud made the destination only for an account that can be used and only just before its request, its consent never
taken from elsewhere, the provider of before kept apart (never in the list of the providers, which holds only those
agreed to) and put back as it was when the request is not sent, the consent asked by the settings once, the request
sent only to FilterMate Cloud and only while the click holds, and what the welcome started stopped by the dock,
another project or another provider.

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
CONSENT = "Connect to FilterMate Cloud and agree to send your data to use the agent."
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
        self.busy = False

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
    for name in ("welcome_moment", "send_on_cloud", "use_cloud", "put_back_provider", "cloud_origin", "try_cloud",
                 "welcome_cloud", "_on_send", "_build_engine", "chat_busy"):
        setattr(made, name, types.MethodType(getattr(Controller, name), made))
    made.has_vector_layer = lambda: made.vector
    made._restart_engine, made._refresh_ready, made._policy = MagicMock(), MagicMock(), MagicMock()
    made._settings_dialog = MagicMock(return_value=False)  # the consent asked, and the box closed
    made._say = MagicMock()
    made._set_request_posture, made._standing_of, made._posture = MagicMock(), MagicMock(), "act"
    made._mcp, made._look = SimpleNamespace(busy=False), SimpleNamespace(busy=False)
    made._engine, made._building, made._replaying, made._settings_open = None, False, False, False
    made._transcript, made._recap_from, made._memory_request = ["a", "b", "c"], 0, 0
    made._parent_widget = SimpleNamespace(isVisible=lambda: True)
    made._cloud_before = made._welcome_cloud = None
    made._cloud_before_change = lambda origin: True
    made.panel = MagicMock()
    made.panel.input.text.return_value = ""  # the line under the thread is empty
    return made


def _provider(values):
    return (values.preset, values.model, values.base_url, values.consent, values.consent_target, values.authcfg,
            values.key_target)


# --- where the welcome signs in, and FilterMate Cloud made the destination ------------------------------------------

def test_the_cloud_signed_in_to_is_the_one_set_up_else_the_usual_one(host):
    assert host.cloud_origin() == CLOUD
    host.store.values = AgentSettings(preset="filtermate_cloud", model="m", base_url="https://cloud.example/")
    assert host.cloud_origin() == "https://cloud.example"


def test_cloud_made_the_destination_keeps_the_provider_of_before_apart(host):
    agreed = (ProviderEntry("ollama", "qwen3:8b", "", consent_target="http://localhost:11434"),)
    host.providers["list"] = agreed
    host.use_cloud(CLOUD)
    values = host.store.load()
    assert (values.preset, values.target, values.has_consent) == ("filtermate_cloud", CLOUD, False)
    assert values.model == chat_controller.MODEL_SUGGESTIONS["filtermate_cloud"][0]
    assert values.send_values is False  # the other settings stay as they were
    # Never in the list of the providers, which holds only those agreed to: kept here, as it was, to be put back
    assert host.providers["list"] == agreed and host._cloud_before[0] == BEFORE
    # Nothing else changes before the request goes: the settings that ask the consent start the next conversation
    host._restart_engine.assert_not_called()
    host._policy.forget.assert_not_called()
    assert host._recap_from == 0
    host._refresh_ready.assert_called_once()


def test_the_conversation_of_the_provider_of_before_never_takes_the_request(host):
    host._engine = SimpleNamespace(busy=False)  # made before its key went
    host.use_cloud(CLOUD)
    host._restart_engine.assert_called_once()


def test_a_cloud_set_up_before_comes_back_with_its_model_never_its_consent(host):
    host.providers["list"] = (ProviderEntry("filtermate_cloud", "cloud-model", "", consent_target=CLOUD),)
    host.use_cloud(CLOUD)
    values = host.store.load()
    assert values.model == "cloud-model" and not values.has_consent  # the settings ask for it before the request


@pytest.mark.parametrize("sent", [False, True])
def test_a_provider_never_agreed_to_never_joins_the_list(host, sent):
    """Review of 2026-12-20: OpenAI set up without its consent (the settings keep its address as consent_target)
    joined the list, and choosing it there later switched to it with a consent never given."""
    target = chat_controller.target_of("openai", "")
    before = AgentSettings(preset="openai", model="gpt-x", authcfg="k1", key_target=target, consent=False,
                           consent_target=target)
    host.store.values = before
    if sent:
        host._on_send = lambda text, **kwargs: True
    assert host.send_on_cloud(CLOUD, REQUEST)[0] is sent
    assert host.providers["list"] == ()
    if not sent:  # put back as it was: still without its consent
        assert host.store.values == before and not host.store.load().has_consent


def test_a_provider_without_a_model_is_put_back_with_its_key(host):
    target = chat_controller.target_of("openai", "")
    host.store.values = AgentSettings(preset="openai", model="", authcfg="k9", key_target=target)
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, CONSENT)
    assert host.store.values.authcfg == "k9" and host.providers["list"] == ()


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
    # Neutral: the conversation, what was allowed and what the next one is told are as before the click
    host._restart_engine.assert_not_called()
    host._policy.forget.assert_not_called()
    assert host._recap_from == 0


def test_the_settings_open_never_open_a_second_box_and_say_why(host):
    host.use_cloud(CLOUD)
    host._settings_open = True  # a sign-in ended behind the settings dialog
    assert host._build_engine() is None
    host._settings_dialog.assert_not_called()
    host._say.assert_called_once_with(CONSENT)


def test_a_request_sent_keeps_cloud_and_calls_for_the_card_of_the_duos(host):
    asked = []
    host._on_send = lambda text, **kwargs: asked.append((text, kwargs)) or True
    assert host.send_on_cloud(CLOUD, REQUEST) == (True, "")
    assert [(text, kwargs["rules"]) for text, kwargs in asked] == [(REQUEST, ("dashboard_asked",))]
    assert callable(asked[0][1]["still"])
    assert host.store.load().preset == "filtermate_cloud" and host._cloud_before is None


def _built(host, values, identity):
    """_build_engine after the settings it opened: ``values`` saved there, a conversation made for them."""
    def build():
        host.store.values = values
        host._engine_identity = identity
        return SimpleNamespace(busy=False, session=SimpleNamespace(messages=["kept"]), send=MagicMock())
    return build


def test_another_provider_chosen_in_the_settings_never_gets_the_request_of_the_welcome(host):
    """Review of 2026-12-20: the settings the request opened for the consent were used to choose OpenAI."""
    openai = AgentSettings(preset="openai", model="gpt-x", authcfg="k1", key_target="https://api.openai.com/v1",
                           consent=True, consent_target="https://api.openai.com/v1")
    host._build_engine = _built(host, openai, ("openai", "gpt-x"))
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, "")
    host._engine.send.assert_not_called()
    assert host.store.values == openai  # never replaced
    host.panel.input.setText.assert_called_once_with(REQUEST)  # the user's to send there
    host._say.assert_called_once_with("The request is back in the line below: send it again when you are ready.")


def test_a_draft_in_the_line_is_never_replaced(host):
    openai = AgentSettings(preset="openai", model="gpt-x", consent=True, consent_target="https://api.openai.com/v1")
    host._build_engine = _built(host, openai, ("openai", "gpt-x"))
    host.panel.input.text.return_value = "my own request"
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, "")
    host.panel.input.setText.assert_not_called()
    host._say.assert_not_called()


def test_a_click_that_no_longer_holds_once_the_conversation_is_made_sends_nothing(host):
    cloud = AgentSettings(preset="filtermate_cloud", model="m", consent=True, consent_target=CLOUD)
    host._build_engine = _built(host, cloud, ("filtermate_cloud", "m"))
    assert host.send_on_cloud(CLOUD, REQUEST, holds=lambda: False) == (False, "")
    host._engine.send.assert_not_called()
    assert host._memory_request == 0
    assert host.store.load().preset == "filtermate_cloud"  # agreed to in the settings: it stays
    host.panel.input.setText.assert_not_called()


def test_a_request_not_sent_before_the_settings_puts_the_provider_back_without_words(host):
    host._on_send = lambda text, **kwargs: False  # refused before the settings: the line under the thread says why
    host._mcp.busy = False
    host.store.values = replace(BEFORE)
    sent, words = host.send_on_cloud(CLOUD, REQUEST)
    assert not sent and _provider(host.store.load()) == _provider(BEFORE)
    assert words == CONSENT  # FilterMate Cloud was never agreed to: that is what the welcome says


def test_a_request_not_sent_once_agreed_to_keeps_cloud_and_says_nothing_more(host):
    agreed = AgentSettings(preset="filtermate_cloud", model="m", consent=True, consent_target=CLOUD)

    def on_send(text, **kwargs):  # the consent given in the settings, then the session not found: said under the line
        host.store.values = agreed
        return False
    host._on_send = on_send
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, "")
    assert host.store.values == agreed  # the user's choice in the settings stays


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


# --- a Send it again keeps the rules; the layers the duos are made from -------------------------------------------

def test_a_request_sent_again_calls_for_the_rules_of_the_first():
    host = MagicMock()
    host._memory_generation, host._memory_request = 3, 7
    host.panel.input.text.return_value = ""
    Controller._retry_failed(host, REQUEST, "act", 7, 3, "act", ("dashboard_asked",))
    assert host._on_send.call_args.kwargs["rules"] == ("dashboard_asked",)
    host._on_send.reset_mock()
    Controller._retry_failed(host, REQUEST, "act", 6, 3, "act", ("dashboard_asked",))  # another request since
    host._on_send.assert_not_called()


def test_only_a_valid_vector_layer_with_geometries_counts(host, monkeypatch):
    monkeypatch.setitem(sys.modules, f"{_PKG}.adapters.public_api.operations",
                        SimpleNamespace(layer_kind=lambda layer: SimpleNamespace(value=layer.kind)))
    layers = {}
    monkeypatch.setattr(chat_controller, "QgsProject",
                        SimpleNamespace(instance=lambda: SimpleNamespace(mapLayers=lambda: layers)))
    has_vector_layer = types.MethodType(Controller.has_vector_layer, host)

    def layer(kind, valid=True, spatial=True):
        return SimpleNamespace(kind=kind, isValid=lambda: valid, isSpatial=lambda: spatial)
    layers.update(a=layer("raster"), b=layer("vector", valid=False), c=layer("vector", spatial=False))
    assert has_vector_layer() is False  # a raster, a broken layer, a table without geometries
    layers["d"] = layer("vector")
    assert has_vector_layer() is True
