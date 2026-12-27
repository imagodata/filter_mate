# -*- coding: utf-8 -*-
"""What an earlier version saved with another provider is never taken for FilterMate Cloud's: the session of the account
goes to its own service, whatever model and address the profile holds.

The settings module is loaded for real under a synthetic package (its relative imports reach ``core`` and
``filtermate_api``); QGIS stays mocked by the root conftest.
"""
import importlib
import json
import pathlib
import sys
import time
import types

import pytest

from core.agent.cloud_session import Session

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_settings_providers_test"
PREFIX = "filter_mate/agent/"
CLOUD = "https://filtermate.cloud"
OPENAI = "https://api.openai.com/v1"


def _load():
    package = types.ModuleType(_PKG)
    package.__path__ = [str(_ROOT)]
    sys.modules[_PKG] = package
    return importlib.import_module(f"{_PKG}.adapters.agent.settings")


agent_settings = _load()


def stored_session(origin=CLOUD, lifetime=3600):
    """The session of an account as the authentication database keeps it."""
    issuer = origin + "/auth/realms/filtermate"
    return Session(origin, issuer, issuer + "/protocol/openid-connect/token", "filtermate-plugin", "personal-access",
                   "personal-refresh", time.time() + lifetime).serialize()


@pytest.fixture
def fake_qgs_settings(monkeypatch):
    """QgsSettings of the settings module backed by a dict, which is yielded."""
    store = {}

    class FakeQgsSettings:
        def value(self, key, default=None, type=None):
            return store.get(key, default)

        def setValue(self, key, value):
            store[key] = value

        def contains(self, key):
            return key in store

        def remove(self, key):
            store.pop(key, None)

    monkeypatch.setattr(agent_settings, "QgsSettings", FakeQgsSettings)
    return store


def profile(preset, base_url, target):
    """A profile complete for ``preset``: a model, an address, a key and the consent."""
    stored = {"model": "their-model", "base_url": base_url, "consent": True, "consent_target": target, "authcfg": "key1",
              "key_target": target, "local_filtering_only": True,
              "providers": json.dumps([{"preset": preset, "model": "their-model", "base_url": base_url,
                                        "authcfg": "key1", "consent_target": target, "key_target": target}])}
    if preset is not None:
        stored["preset"] = preset
    return {PREFIX + name: value for name, value in stored.items()}


OTHERS = [
    ("openai", "", OPENAI),
    ("openai", "https://relay.example.com/v1", "https://relay.example.com/v1"),
    ("custom", "https://relay.example.com/v1", "https://relay.example.com/v1"),
    ("ollama", "http://localhost:11434", "http://localhost:11434"),
    ("anthropic", "", "https://api.anthropic.com"),
    (None, "https://relay.example.com", "https://relay.example.com"),  # no preset saved: Anthropic, the default then
]


@pytest.mark.parametrize("preset, base_url, target", OTHERS)
def test_the_model_and_the_address_of_another_provider_are_not_the_clouds(fake_qgs_settings, preset, base_url, target):
    fake_qgs_settings.update(profile(preset, base_url, target))
    values = agent_settings.load_settings()
    assert (values.model, values.base_url, values.target) == ("", "", CLOUD)
    assert values.authcfg == "" and not values.has_key  # nor its key: it is no session
    assert not values.has_consent and not values.ready  # given for another server


@pytest.mark.parametrize("preset, base_url, target", OTHERS)
def test_the_session_of_the_account_never_goes_to_the_address_of_another_provider(fake_qgs_settings, preset, base_url,
                                                                                   target):
    """Signed in while the profile still holds the other provider: the request goes to the service."""
    fake_qgs_settings.update(profile(preset, base_url, target))
    agent_settings.set_cloud_ref(CLOUD, "cloud1")
    values = agent_settings.load_settings()
    assert (values.authcfg, values.key_target, values.target) == ("cloud1", CLOUD, CLOUD)
    config = agent_settings.provider_config(values, stored_session())
    assert (config.base_url, config.model, config.api_key) == (CLOUD, "", "personal-access")


def test_the_session_of_another_address_is_refused(fake_qgs_settings):
    values = agent_settings.AgentSettings(model="claude-haiku-5-5", base_url="https://cloud.example.org")
    with pytest.raises(ValueError):
        agent_settings.provider_config(values, stored_session())
    config = agent_settings.provider_config(values, stored_session("https://cloud.example.org"))
    assert config.base_url == "https://cloud.example.org"


# Named cases: the id of the third one held the time it was collected at, and pytest-xdist refuses workers
# that do not collect the same ids ("Different tests were collected between gw0 and gw1").
@pytest.mark.parametrize("key", ["", "sk-a-key-of-the-user", stored_session(lifetime=-1)],
                         ids=["no-key", "a-key-of-the-user", "an-expired-session"])
def test_without_a_session_there_is_no_request(fake_qgs_settings, key):
    with pytest.raises(ValueError):
        agent_settings.provider_config(agent_settings.AgentSettings(model="claude-haiku-5-5"), key)


@pytest.mark.parametrize("preset, base_url, target", OTHERS)
def test_a_save_marks_the_profile_as_the_clouds_and_erases_nothing_else(fake_qgs_settings, preset, base_url, target):
    fake_qgs_settings.update(profile(preset, base_url, target))
    providers = fake_qgs_settings[PREFIX + "providers"]
    agent_settings.save_settings(agent_settings.AgentSettings(model="claude-haiku-5-5"))
    assert fake_qgs_settings[PREFIX + "preset"] == "filtermate_cloud"
    assert (fake_qgs_settings[PREFIX + "providers"], fake_qgs_settings[PREFIX + "local_filtering_only"]) == (providers, True)
    assert not [name for name in fake_qgs_settings if "cloud_auth" in name]  # their key did not become a session
    values = agent_settings.load_settings()
    assert (values.model, values.target, values.has_key) == ("claude-haiku-5-5", CLOUD, False)


def test_what_was_saved_with_the_cloud_is_read_as_before(fake_qgs_settings):
    fake_qgs_settings.update(profile("filtermate_cloud", "https://cloud.example.org", "https://cloud.example.org"))
    values = agent_settings.load_settings()
    assert (values.model, values.base_url, values.authcfg) == ("their-model", "https://cloud.example.org", "key1")
    assert values.ready


def test_the_reference_kept_beside_the_address_moves_to_its_own_place(fake_qgs_settings):
    settings = agent_settings
    origin = settings.target_of('')
    assert origin == CLOUD
    fake_qgs_settings.update({PREFIX + 'preset': 'filtermate_cloud', PREFIX + 'authcfg': 'old-cloud',
                              PREFIX + 'key_target': origin})
    assert settings.load_settings().authcfg == 'old-cloud'
    settings.save_settings(settings.AgentSettings(base_url='https://cloud.example.org'))
    assert settings.cloud_ref(origin) == 'old-cloud' and fake_qgs_settings[PREFIX + 'authcfg'] == ''
    assert settings.load_settings().authcfg == ''  # no session at the other address
    settings.set_cloud_ref(origin, '')
    assert settings.cloud_ref(origin) == ''
    settings.set_cloud_ref(origin, 'second-account')
    settings.save_settings(settings.AgentSettings())
    assert settings.load_settings().authcfg == 'second-account'
    assert settings.cloud_ref('https://other.invalid') == ''
