# -*- coding: utf-8 -*-
"""The plugin of FilterMate Cloud offers its service alone (core/agent/served.py, ``CLOUD_ONLY``): no other provider,
no key of the user, no MCP server of the plugin. Their code stays in the repository, out of its zip
(scripts/served_stubs.py, ``OUT_OF_CLOUD``); tests/qgis_headless/check_cloud_build.py checks such a copy in QGIS.

Here the switch is turned by hand: the repository itself always holds the texts (``CLOUD_ONLY`` False).
"""
import importlib
import importlib.util
import json
import pathlib
import subprocess
import sys
import types

import pytest

from core.agent import agent_options, mcp_shared, served
from core.agent.agent_options import ProviderEntry, plan_on
from core.agent.providers import (ALL_PRESETS, CLOUD_ONLY_REFUSAL, KIND_FILTERMATE_CLOUD, PRESETS, create_provider,
                                  offered)
from core.agent.providers.base import ProviderConfig

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_cloud_only_test"


def _settings_module():
    package = types.ModuleType(_PKG)
    package.__path__ = [str(_ROOT)]
    sys.modules[_PKG] = package
    return importlib.import_module(f"{_PKG}.adapters.agent.settings")


agent_settings = _settings_module()


def _served_stubs():
    spec = importlib.util.spec_from_file_location("served_stubs_cloud_only", _ROOT / "scripts" / "served_stubs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def stored(monkeypatch):
    """QgsSettings of the settings module backed by a dict, which is yielded."""
    store = {}

    class FakeQgsSettings:
        def value(self, key, default=None, type=None):
            value = store.get(key, default)
            return bool(value) if type is bool else value

        def setValue(self, key, value):
            store[key] = value

        def contains(self, key):
            return key in store

        def remove(self, key):
            store.pop(key, None)

    monkeypatch.setattr(agent_settings, "QgsSettings", FakeQgsSettings)
    return store


@pytest.fixture
def cloud_copy(monkeypatch):
    """The settings module as the plugin of FilterMate Cloud reads them."""
    monkeypatch.setattr(agent_settings, "CLOUD_ONLY", True)
    monkeypatch.setattr(agent_settings, "PRESETS", offered(True))
    monkeypatch.setattr(agent_settings, "DEFAULT_PRESET", "filtermate_cloud")
    monkeypatch.setattr(agent_settings, "cloud_ref", lambda origin: "")


def test_the_repository_offers_every_provider():
    assert served.CLOUD_ONLY is False and PRESETS == ALL_PRESETS == offered(False)
    assert agent_settings.DEFAULT_PRESET == "anthropic"


def test_the_cloud_copy_offers_its_service_alone():
    assert offered(True) == {"filtermate_cloud": ALL_PRESETS["filtermate_cloud"]}


def test_the_cloud_copy_makes_no_other_provider(monkeypatch):
    monkeypatch.setattr(served, "CLOUD_ONLY", True)
    for preset, (kind, address) in ALL_PRESETS.items():
        config = ProviderConfig(kind, "a-model", base_url=address, api_key="key")
        if kind == KIND_FILTERMATE_CLOUD:
            assert create_provider(config) is not None
            continue
        with pytest.raises(ValueError, match="FilterMate Cloud account") as refused:
            create_provider(config)
        assert str(refused.value) == CLOUD_ONLY_REFUSAL, preset


def test_the_adapters_of_other_providers_and_the_mcp_server_are_read_only_when_used():
    """What the zip of FilterMate Cloud leaves out is never imported by what it keeps (here, without QGIS)."""
    code = (
        "import sys\n"
        f"sys.path[:0] = [{str(_ROOT / 'core')!r}, {str(_ROOT)!r}]\n"
        "import agent.providers, agent.agent_options, agent.mcp_shared, agent.served, agent.session\n"
        "from agent.providers.base import native_base\n"
        "left = [name for name in ('agent.providers.openai_chat', 'agent.providers.ollama_chat',\n"
        "        'agent.providers.model_list', 'agent.mcp_server')\n"
        "        if name in sys.modules]\n"
        "assert not left, left\n"
    )
    done = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


def test_the_mcp_server_and_the_plugin_share_their_constants():
    from core.agent import mcp_server
    assert mcp_server.DEFAULT_PORT == mcp_shared.DEFAULT_PORT == agent_settings.DEFAULT_PORT
    assert mcp_server.EXTERNAL_MARK is mcp_shared.EXTERNAL_MARK and mcp_server.one_line is mcp_shared.one_line
    assert mcp_shared.one_line("a\tb\n\x00c  d", 5) == "a b c"


def test_the_agent_cannot_start_an_mcp_server_in_the_cloud_copy(monkeypatch):
    current = ProviderEntry("filtermate_cloud", "claude-haiku-5-5", "")
    change, answer = plan_on((), (), (), True, "", (), current)
    assert change.mcp_server is True and answer["mcp_server"] is True
    monkeypatch.setattr(served, "CLOUD_ONLY", True)
    with pytest.raises(ValueError, match="no MCP server"):
        plan_on((), (), (), True, "", (), current)
    change, _answer = plan_on((), (), (), None, "", (), current)
    assert change.mcp_server is None
    assert agent_options.plan_off((), (), (), False)[0].mcp_server is False  # stopping is always allowed


def _profile_of_a_fuller_copy(store):
    anthropic = agent_settings.target_of("anthropic", "")
    prefix = "filter_mate/agent/"
    store.update({prefix + "preset": "anthropic", prefix + "model": "gpt-like-model", prefix + "consent": True,
                  prefix + "consent_target": anthropic, prefix + "authcfg": "key1", prefix + "key_target": anthropic,
                  prefix + "mcp_enabled": True, prefix + "mcp_port": 17900, prefix + "mcp_token": "token1",
                  prefix + "providers": json.dumps([
                      {"preset": "anthropic", "model": "claude-sonnet-5-5", "base_url": "", "authcfg": "key1",
                       "consent_target": anthropic, "key_target": anthropic},
                      {"preset": "filtermate_cloud", "model": "claude-haiku-5-5", "base_url": "", "authcfg": "",
                       "consent_target": "", "key_target": ""}])})
    return prefix


def test_a_profile_of_another_provider_reads_as_filtermate_cloud(stored, cloud_copy):
    _profile_of_a_fuller_copy(stored)
    values = agent_settings.load_settings()
    assert (values.preset, values.model, values.base_url, values.mcp_enabled) == ("filtermate_cloud", "", "", False)
    assert not values.ready


def test_the_full_copy_reads_the_same_profile_as_before(stored):
    _profile_of_a_fuller_copy(stored)
    values = agent_settings.load_settings()
    assert (values.preset, values.model, values.mcp_enabled, values.mcp_port) == ("anthropic", "gpt-like-model", True,
                                                                                  17900)


def test_the_cloud_copy_keeps_what_a_fuller_copy_saved(stored, cloud_copy):
    prefix = _profile_of_a_fuller_copy(stored)
    assert [entry.preset for entry in agent_settings.read_providers()] == ["filtermate_cloud"]
    agent_settings.write_providers((ProviderEntry("filtermate_cloud", "claude-sonnet-5-5", ""),))
    rows = json.loads(stored[prefix + "providers"])
    assert [(row["preset"], row["model"], row["authcfg"]) for row in rows] == [
        ("filtermate_cloud", "claude-sonnet-5-5", ""), ("anthropic", "claude-sonnet-5-5", "key1")]
    agent_settings.save_settings(agent_settings.AgentSettings(preset="filtermate_cloud", model="claude-haiku-5-5"))
    assert (stored[prefix + "mcp_enabled"], stored[prefix + "mcp_port"], stored[prefix + "mcp_token"]) == (
        True, 17900, "token1")


def test_the_full_copy_still_lists_a_provider_no_copy_knows(stored):
    """The relay of the free quota (removed in 5.1) was listed: it still is, and a save does not keep it twice."""
    agent_settings.write_providers((ProviderEntry("free", "claude-haiku-5-5", ""),
                                    ProviderEntry("ollama", "qwen3:8b", "")))
    assert [entry.preset for entry in agent_settings.read_providers()] == ["free", "ollama"]
    agent_settings.write_providers(agent_settings.read_providers()[1:])
    assert [entry.preset for entry in agent_settings.read_providers()] == ["ollama"]


def test_the_zip_leaves_out_what_stays_in_the_repository(tmp_path):
    stubs = _served_stubs()
    build = tmp_path / "filter_mate"
    kept = ["metadata.txt", "core/agent/providers/anthropic_messages.py", "core/agent/providers/filtermate_cloud.py",
            "core/agent/mcp_shared.py", "core/agent/mcp_client.py", "skills/cartography/SKILL.md", "filtermate_api/__init__.py"]
    left = ["core/agent/providers/openai_chat.py", "core/agent/providers/ollama_chat.py",
            "core/agent/providers/model_list.py", "core/agent/mcp_server.py", "adapters/agent/native_mcp.py",
            "ui/controllers/agent_mcp_bridge.py", "filtermate_api/server/app.py", "filtermate_api/mcp/server.py",
            "filtermate_api/run_api.py", "filtermate_api/__main__.py", "filtermate_api/README.md",
            "skills/cartography/evals.json"]
    for relative in kept + left:
        (build / relative).parent.mkdir(parents=True, exist_ok=True)
        (build / relative).write_text("x", encoding="utf-8")
    folders = ("filtermate_api/server", "filtermate_api/mcp")  # removed whole, not file by file
    expected = sorted([path for path in left if not path.startswith(tuple(folder + "/" for folder in folders))]
                      + list(folders))
    assert sorted(str(path.relative_to(build)) for path in stubs.out_of_cloud(build)) == expected
    assert sorted(stubs.leave_out(build)) == expected
    assert not stubs.out_of_cloud(build)
    assert all((build / relative).exists() for relative in kept)
    assert not any((build / relative).exists() for relative in left)


def test_every_module_left_out_exists_in_the_repository():
    """A path of OUT_OF_CLOUD that no longer exists is a module moved, whose new place would be zipped."""
    stubs = _served_stubs()
    assert all(list(_ROOT.glob(pattern)) for pattern in stubs.OUT_OF_CLOUD), [
        pattern for pattern in stubs.OUT_OF_CLOUD if not list(_ROOT.glob(pattern))]
