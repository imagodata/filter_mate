# -*- coding: utf-8 -*-
"""The personal keys an earlier version left in the authentication database of QGIS: found without unlocking it, deleted
only once the user said yes, who is asked once (audit of 2026-12-26: nothing read them, nothing said they were there).

The modules are loaded for real under a synthetic package; the settings and the authentication manager of QGIS are
stand-ins of what they read of them.
"""
import importlib
import json
import pathlib
import sys
import types
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_former_keys_test"
PREFIX = "filter_mate/agent/"
CLOUD = "https://filtermate.cloud"


def _load():
    for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.controllers", _ROOT / "ui" / "controllers")):
        package = types.ModuleType(_PKG + name)  # without the __init__ of the controllers, which loads them all
        package.__path__ = [str(path)]
        sys.modules[package.__name__] = package
    return tuple(importlib.import_module(f"{_PKG}.{name}") for name in (
        "adapters.agent.settings", "adapters.agent.former_keys", "ui.controllers.agent_former_keys"))


agent_settings, former, question = _load()


class Manager:
    """The authentication database: ``held`` is {reference: [name, method, user name, key]}."""

    def __init__(self, held):
        self.held, self.unlocked, self.asked_password = held, True, 0

    def isDisabled(self):  # noqa: N802 - names of QGIS from here on
        return False

    def availableAuthMethodConfigs(self):  # noqa: N802
        return {key: SimpleNamespace(name=lambda row=row: row[0], method=lambda row=row: row[1])
                for key, row in self.held.items()}

    def setMasterPassword(self, _verify):  # noqa: N802
        self.asked_password += 1
        return self.unlocked

    def loadAuthenticationConfig(self, reference, _config, _full):  # noqa: N802
        row = self.held[reference]
        return True, SimpleNamespace(config=lambda name: {"username": row[2], "password": row[3]}[name])

    def removeAuthenticationConfig(self, reference):  # noqa: N802
        return self.held.pop(reference, None) is not None


def ours(key="sk-1"):
    return ["FilterMate agent key", "Basic", "filtermate-agent", key]


@pytest.fixture
def qgis(monkeypatch):
    """A profile: ``store`` its settings, ``manager`` its authentication database, ``said`` and ``asked`` what the user
    saw, ``yes`` what they answer."""
    store = {}

    class Settings:
        def value(self, key, default=None, type=None):
            return store.get(key, default)

        def setValue(self, key, value):  # noqa: N802
            store[key] = value

        def contains(self, key):
            return key in store

        def remove(self, key):
            store.pop(key, None)

        def allKeys(self):  # noqa: N802
            return list(store)

    state = SimpleNamespace(store=store, manager=Manager({}), said=[], asked=[], yes=True)
    for module in (agent_settings, former):
        monkeypatch.setattr(module, "QgsSettings", Settings)
        monkeypatch.setattr(module, "QgsApplication", SimpleNamespace(authManager=lambda: state.manager))
    for module in (agent_settings, question):
        monkeypatch.setattr(module, "QCoreApplication", SimpleNamespace(translate=lambda _context, text: text))
    state.offer = lambda: question.offer_to_delete(
        lambda title, text: state.asked.append(text) or state.yes,
        lambda text, error=False: state.said.append((text, error)))
    return state


def in_use(store, preset, reference, base_url=""):
    store.update({PREFIX + "preset": preset, PREFIX + "authcfg": reference, PREFIX + "base_url": base_url})


def set_up(store, *rows):
    store[PREFIX + "providers"] = json.dumps([
        {"preset": preset, "model": "m", "base_url": base_url, "authcfg": reference} for preset, reference, base_url in rows])


def test_a_yes_deletes_the_keys_of_every_former_provider_and_nothing_else(qgis):
    in_use(qgis.store, "anthropic", "key1")
    set_up(qgis.store, ("anthropic", "key1", ""), ("mistral", "key2", ""), ("openai", "key3", "https://relay.example.com/v1"),
           ("ollama", "", "http://localhost:11434"))
    qgis.store[PREFIX + "cloud_auth/abc"] = "session"
    qgis.manager.held = {"key1": ours(), "key2": ours(), "key3": ours(), "session": ours("{}"),
                         "postgres": ["the town database", "Basic", "bob", "secret"]}
    qgis.offer()
    assert len(qgis.asked) == 1 and "keys of yours: Anthropic, Mistral, https://relay.example.com/v1." in qgis.asked[0]
    assert set(qgis.manager.held) == {"session", "postgres"}
    assert qgis.said == [("The keys were deleted from QGIS.", False)]
    qgis.offer()
    assert len(qgis.asked) == 1


def test_a_no_keeps_the_keys_and_is_never_asked_again(qgis):
    in_use(qgis.store, "openai", "key1")
    qgis.manager.held = {"key1": ours()}
    qgis.yes = False
    qgis.offer()
    qgis.offer()
    assert len(qgis.asked) == 1 and set(qgis.manager.held) == {"key1"} and not qgis.said
    assert qgis.manager.asked_password == 0  # nor was the master password of QGIS


@pytest.mark.parametrize("held", [
    {},  # deleted by hand
    {"key1": ["my own key", "Basic", "filtermate-agent", "k"]},  # renamed: the user's own
    {"key1": ["FilterMate agent key", "OAuth2", "filtermate-agent", "k"]},
])
def test_what_filtermate_did_not_make_or_is_gone_is_not_asked_about(qgis, held):
    in_use(qgis.store, "anthropic", "key1")
    qgis.manager.held = held
    qgis.offer()
    assert not qgis.asked and PREFIX + "former_keys_asked" not in qgis.store


def test_the_session_of_the_account_is_never_taken_for_a_former_key(qgis):
    """Made by FilterMate under the same name: it is told by its reference, wherever an earlier version kept it."""
    in_use(qgis.store, "filtermate_cloud", "session1")
    set_up(qgis.store, ("filtermate_cloud", "session2", ""), ("anthropic", "session1", ""), ("mistral", "session3", ""))
    qgis.store[PREFIX + "cloud_auth/abc"] = "session3"
    qgis.manager.held = {name: ours("{}") for name in ("session1", "session2", "session3")}
    qgis.offer()
    assert not qgis.asked and len(qgis.manager.held) == 3


def test_a_key_replaced_by_the_cloud_before_the_question_is_still_found(qgis):
    """5.1.1 and before kept the reference beside the preset alone, which any save of the settings gives to the Cloud."""
    in_use(qgis.store, "mistral", "key1")
    qgis.manager.held = {"key1": ours()}
    agent_settings.save_settings(agent_settings.AgentSettings(model="claude-haiku-5-5"))
    agent_settings.save_settings(agent_settings.AgentSettings(model="claude-haiku-5-5"))
    assert qgis.store[PREFIX + "authcfg"] == ""
    qgis.offer()
    assert "keys of yours: Mistral." in qgis.asked[0] and not qgis.manager.held


def test_a_locked_database_is_said_and_the_question_comes_back(qgis):
    in_use(qgis.store, "anthropic", "key1")
    qgis.manager.held, qgis.manager.unlocked = {"key1": ours()}, False
    qgis.offer()
    assert set(qgis.manager.held) == {"key1"} and "master password" in qgis.said[0][0] and qgis.said[0][1]
    qgis.manager.unlocked = True
    qgis.offer()
    assert len(qgis.asked) == 2 and not qgis.manager.held


def test_a_key_that_stays_is_said(qgis):
    in_use(qgis.store, "anthropic", "key1")
    qgis.manager.held = {"key1": ["FilterMate agent key", "Basic", "someone", "k"]}  # not the user name FilterMate sets
    qgis.offer()
    assert set(qgis.manager.held) == {"key1"} and qgis.said[0][1] and "could not be deleted" in qgis.said[0][0]


@pytest.mark.parametrize("providers", ["", "not json", "{}", "[1, null]", '[{"preset": null, "authcfg": null}]'])
def test_settings_that_cannot_be_read_hold_no_key(qgis, providers):
    qgis.store[PREFIX + "providers"] = providers
    qgis.offer()
    assert not qgis.asked


def test_without_the_authentication_database_there_is_no_question(qgis):
    in_use(qgis.store, "anthropic", "key1")
    qgis.manager = None
    qgis.offer()
    assert not qgis.asked


def test_the_question_waiting_is_not_asked_a_second_time(qgis):
    in_use(qgis.store, "anthropic", "key1")
    qgis.manager.held = {"key1": ours()}

    def ask(_title, _text):  # something opens the settings again in the event loop of the question
        qgis.offer()
        return False
    question.offer_to_delete(ask, None)
    assert not qgis.asked and set(qgis.manager.held) == {"key1"}
