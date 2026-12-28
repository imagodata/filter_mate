# -*- coding: utf-8 -*-
"""« Try it on this project » in the controller (2026-12-20, reviews of the welcome with FilterMate Cloud): sent only
for an account that can be used, the consent asked by the settings once, the request sent only to the address the
click signed in to and only while the click holds, and what the welcome started stopped by the dock or another project.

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
                importlib.import_module(f"{_PKG}.ui.controllers.agent_welcome_cloud"))
    finally:
        for name in stubs:
            sys.modules.pop(name, None)


chat_controller, agent_settings, welcome_module = _load()
Controller = chat_controller.AgentChatController
AgentSettings = agent_settings.AgentSettings
CLOUD = agent_settings.target_of("")
ELSEWHERE = "https://cloud.example"
REQUEST = "Read this project and propose the dashboards that fit it"
CONSENT = "Agree to send your data to FilterMate Cloud to use the agent."
WAIT = "Wait for the end of the request, then try again."
BEFORE = AgentSettings(send_values=False)  # signed in from the welcome: no model chosen, nothing agreed to


class Store:
    """The settings as load_settings and save_settings keep them: the session is read by the address."""

    def __init__(self, values, sessions=(CLOUD,)):
        self.values, self.sessions, self.saved = values, set(sessions), 0

    def load(self):
        ref = "cloud-session" if self.values.target in self.sessions else ""
        return replace(self.values, authcfg=ref, key_target=self.values.target if ref else "")

    def save(self, values):
        self.saved += 1
        self.values = replace(values, authcfg="", key_target="")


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
        self.account_changed, self.account_read, self.sign_in_cancelled = FakeSignal(), FakeSignal(), FakeSignal()
        self.login = SimpleNamespace(active=False, trial_units=0, completed=FakeSignal(), failed=FakeSignal(),
                                     cancelled=FakeSignal(), page_opened=FakeSignal(), address="")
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
    store = Store(BEFORE)
    monkeypatch.setattr(chat_controller, "load_settings", store.load)
    monkeypatch.setattr(chat_controller, "save_settings", store.save)
    words = SimpleNamespace(translate=lambda context, text: text)
    monkeypatch.setattr(chat_controller, "QCoreApplication", words)
    monkeypatch.setattr(welcome_module, "QCoreApplication", words)
    monkeypatch.setattr(sys.modules[f"{_PKG}.ui.controllers.agent_error_texts"], "QCoreApplication", words)
    made = SimpleNamespace(store=store, vector=True, sends=[])
    for name in ("welcome_moment", "send_on_cloud", "cloud_origin", "try_cloud", "welcome_cloud", "_on_send",
                 "_build_engine", "chat_busy", "_cloud_account_in_use"):
        setattr(made, name, types.MethodType(getattr(Controller, name), made))
    made.has_vector_layer = lambda: made.vector
    made._restart_engine, made._refresh_ready, made._policy = MagicMock(), MagicMock(), MagicMock()
    made._settings_dialog = MagicMock(return_value=False)  # the consent asked, and the box closed
    made._say = MagicMock()
    made._set_request_posture, made._standing_of, made._posture = MagicMock(), MagicMock(), "act"
    made._look = SimpleNamespace(busy=False)
    made._catch_up, made._unloaded = MagicMock(), False  # the archive of the conversations has nothing new to say
    made._engine, made._building, made._replaying, made._settings_open = None, False, False, False
    made._transcript, made._recap_from, made._memory_request = ["a", "b", "c"], 0, 0
    made._parent_widget = SimpleNamespace(isVisible=lambda: True)
    made._welcome_cloud = None
    made._cloud_before_change = lambda origin: True
    made.panel = MagicMock()
    made.panel.input.text.return_value = ""  # the line under the thread is empty
    return made


# --- where the welcome signs in ---------------------------------------------------------------------------------------

def test_the_cloud_signed_in_to_is_the_one_set_up_else_the_usual_one(host):
    assert host.cloud_origin() == CLOUD
    host.store.values = AgentSettings(model="m", base_url=ELSEWHERE + "/")
    assert host.cloud_origin() == ELSEWHERE


# --- send_on_cloud: nothing changes before it can send ------------------------------------------------------------

@pytest.mark.parametrize("busy", ["request", "replay", "settings"])
def test_a_request_under_way_is_waited_for_before_anything_changes(host, busy):
    if busy == "request":
        host._engine = SimpleNamespace(busy=True)
    elif busy == "replay":
        host._replaying = True
    else:
        host._settings_open = True
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, WAIT)
    assert host.store.saved == 0
    host._settings_dialog.assert_not_called()


def test_a_project_without_a_vector_layer_sends_nothing_and_says_so(host):
    host.vector = False
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, "Add a vector layer to the project to create a widget.")
    assert host.store.saved == 0


def test_the_real_path_asks_the_consent_once_and_changes_nothing_when_it_is_refused(host):
    sent, words = host.send_on_cloud(CLOUD, REQUEST)
    assert (sent, words) == (False, CONSENT)
    host._settings_dialog.assert_called_once_with()  # _on_send, _build_engine: the settings ask the consent
    assert host.store.saved == 0 and host.store.values == BEFORE and host._memory_request == 0
    assert host._engine is None and host._building is False
    # Neutral: the conversation, what was allowed and what the next one is told are as before the click
    host._restart_engine.assert_not_called()
    host._policy.forget.assert_not_called()
    assert host._recap_from == 0


def test_the_settings_open_never_open_a_second_box_and_say_why(host):
    host._settings_open = True  # a sign-in ended behind the settings dialog
    assert host._build_engine() is None
    host._settings_dialog.assert_not_called()
    host._say.assert_called_once_with(CONSENT)


def test_a_request_sent_calls_for_the_card_of_the_duos(host):
    asked = []
    host._on_send = lambda text, **kwargs: asked.append((text, kwargs)) or True
    assert host.send_on_cloud(CLOUD, REQUEST) == (True, "")
    assert [(text, kwargs["rules"]) for text, kwargs in asked] == [(REQUEST, ("dashboard_asked",))]
    assert asked[0][1]["still"]() is True
    host.store.values = replace(BEFORE, base_url=ELSEWHERE)
    assert asked[0][1]["still"]() is False  # another address since


def _built(host, values):
    """_build_engine after the settings it opened: ``values`` saved there, a conversation made for them."""
    def build():
        host.store.values = values
        return SimpleNamespace(busy=False, session=SimpleNamespace(messages=["kept"]), send=MagicMock())
    return build


def test_another_address_given_in_the_settings_never_gets_the_request_of_the_welcome(host):
    """Review of 2026-12-20: the settings the request opened for the consent were used to choose another service."""
    elsewhere = AgentSettings(model="m", base_url=ELSEWHERE, consent=True, consent_target=ELSEWHERE)
    host._build_engine = _built(host, elsewhere)
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, "")
    host._engine.send.assert_not_called()
    assert host.store.values == elsewhere  # never replaced
    host.panel.input.setText.assert_called_once_with(REQUEST)  # the user's to send there
    host._say.assert_called_once_with("The request is back in the line below: send it again when you are ready.")


def test_a_draft_in_the_line_is_never_replaced(host):
    host._build_engine = _built(host, AgentSettings(model="m", base_url=ELSEWHERE, consent=True, consent_target=ELSEWHERE))
    host.panel.input.text.return_value = "my own request"
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, "")
    host.panel.input.setText.assert_not_called()
    host._say.assert_not_called()


def test_a_click_that_no_longer_holds_once_the_conversation_is_made_sends_nothing(host):
    agreed = AgentSettings(model="m", consent=True, consent_target=CLOUD)
    host._build_engine = _built(host, agreed)
    assert host.send_on_cloud(CLOUD, REQUEST, holds=lambda: False) == (False, "")
    host._engine.send.assert_not_called()
    assert host._memory_request == 0
    assert host.store.values == agreed  # in the settings: it stays
    host.panel.input.setText.assert_not_called()


def test_a_request_not_sent_once_agreed_to_says_nothing_more(host):
    agreed = AgentSettings(model="m", consent=True, consent_target=CLOUD)

    def on_send(text, **kwargs):  # the consent given in the settings, then the session not found: said under the line
        host.store.values = agreed
        return False
    host._on_send = on_send
    assert host.send_on_cloud(CLOUD, REQUEST) == (False, "")
    assert host.store.values == agreed  # the user's choice in the settings stays


# --- the moment of a click ----------------------------------------------------------------------------------------

def test_the_moment_of_a_click_changes_with_the_address_a_request_the_dock_or_the_settings(host):
    moment = host.welcome_moment()
    assert host.welcome_moment() == moment
    host.store.values = AgentSettings(model="m", consent=True, consent_target=CLOUD)
    assert host.store.load().ready and host.welcome_moment() == moment  # agreed to: the click's own end
    host.store.values = replace(BEFORE, base_url=ELSEWHERE)
    assert host.welcome_moment() != moment  # another address given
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
    assert host.store.saved == 0
    host.panel.set_cloud_words.assert_called_with(CONSENT, "")
    # The consent given this time: the click sends, once
    host._settings_dialog.reset_mock()
    host._on_send = lambda text, **kwargs: host.sends.append(text) or True
    assert host.try_cloud() is True and host.sends == [REQUEST]
    host.panel.set_cloud_words.assert_called_with("", "")


def test_the_click_on_an_account_that_cannot_be_used_sends_nothing(host, monkeypatch):
    account = Account({"subscription_status": "none", "checkout_available": True}, words="Connected.")
    monkeypatch.setattr(welcome_module, "_account_page", lambda chat: account)
    host._on_send = lambda text, **kwargs: host.sends.append(text) or True
    assert host.try_cloud() is False
    assert host.store.saved == 0 and host.sends == []
    host._settings_dialog.assert_not_called()
    host.panel.set_cloud_words.assert_called_with("Connected.", "plans")


# --- what stops what the welcome started ----------------------------------------------------------------------------

@pytest.mark.parametrize("method", ["stop", "_on_project_read", "_on_project_cleared"])
def test_the_dock_closed_or_another_project_stops_the_welcome(method):
    host = MagicMock()
    getattr(Controller, method)(host)
    host._welcome_cloud.stop.assert_called_once_with()


# --- another account signed in to while the agent works --------------------------------------------------------------

@pytest.mark.parametrize("work", ["request", "replay", "look", "building"])
def test_an_account_at_work_is_never_changed_under_its_conversation(host, work):
    before_change = types.MethodType(Controller._cloud_before_change, host)
    host._reset_view = MagicMock()
    assert host._cloud_account_in_use(CLOUD) is False
    if work == "request":
        host._engine = SimpleNamespace(busy=True)
    elif work == "replay":
        host._replaying = True
    elif work == "look":
        host._look.busy = True
    else:
        host._building = True  # its session is being renewed, before the request goes
    assert host._cloud_account_in_use(CLOUD) is True and before_change(CLOUD) is False
    host._reset_view.assert_not_called()
    assert host._cloud_account_in_use(ELSEWHERE) is False and before_change(ELSEWHERE) is True  # not the one at work
    host._reset_view.assert_not_called()


def test_a_request_that_opened_the_settings_lets_them_change_the_account(host):
    """It waits for them, for the consent or the session: held back, the sign-in would wait for its own end."""
    host._building = host._settings_open = True
    host._reset_view, host._cloud_cost = MagicMock(return_value=None), MagicMock()
    assert host._cloud_account_in_use(CLOUD) is False
    assert types.MethodType(Controller._cloud_before_change, host)(CLOUD) is True
    host._reset_view.assert_called_once_with()


def test_the_page_of_the_account_asks_the_controller_whether_it_is_in_use(host, monkeypatch):
    made = MagicMock()
    monkeypatch.setitem(sys.modules, f"{_PKG}.adapters.agent.cloud_account", SimpleNamespace(CloudAccountWidget=made))
    assert welcome_module._account_page(host) is made.return_value
    made.assert_called_once_with(host.cloud_origin, None, host._cloud_before_change, host._cloud_account_in_use)
    made.return_value.hide.assert_called_once_with()


@pytest.mark.parametrize("stopped", [True, False])
def test_stop_while_the_session_is_renewed_is_said_without_an_error(host, monkeypatch, stopped):
    """It said « The identity service did not answer. », in red, with the way to the settings."""
    failure = ValueError("Stopped." if stopped else "The identity service did not answer.")
    failure.stopped = stopped

    def renewed(_values, _key):
        raise failure
    monkeypatch.setitem(sys.modules, f"{_PKG}.adapters.agent.cloud_account",
                        SimpleNamespace(refreshed_secret=renewed, access_token_source=MagicMock()))
    monkeypatch.setattr(chat_controller, "read_key", lambda ref: "the session")
    host.store.values = AgentSettings(model="m", consent=True, consent_target=CLOUD)
    assert host._build_engine() is None
    if stopped:
        host._say.assert_called_once_with("Stopped.")
    else:
        host._say.assert_called_once_with("The identity service did not answer.", error=True,
                                          offer_settings=chat_controller.ACCOUNT_TAB)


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
