# -*- coding: utf-8 -*-
"""The plugin of FilterMate Cloud has no MCP server of its own (core/agent/served.py, ``CLOUD_ONLY``). Its code stays in
the repository, out of the zip (scripts/served_stubs.py, ``OUT_OF_CLOUD``); tests/qgis_headless/check_cloud_build.py checks
such a copy in QGIS.

Here the switch is turned by hand: the repository itself always holds the texts (``CLOUD_ONLY`` False).
"""
import importlib
import importlib.util
import pathlib
import subprocess
import sys
import types

import pytest

from core.agent import agent_options, mcp_shared, served
from core.agent.agent_options import plan_on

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


def test_the_repository_itself_is_the_full_copy():
    assert served.CLOUD_ONLY is False


def test_the_mcp_server_is_read_only_when_used():
    """What the zip of FilterMate Cloud leaves out is never imported by what it keeps (here, without QGIS)."""
    code = (
        "import sys\n"
        f"sys.path[:0] = [{str(_ROOT / 'core')!r}, {str(_ROOT)!r}]\n"
        "import agent.providers, agent.agent_options, agent.mcp_shared, agent.served, agent.session\n"
        "assert 'agent.mcp_server' not in sys.modules\n"
    )
    done = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


def test_the_mcp_server_and_the_plugin_share_their_constants():
    from core.agent import mcp_server
    assert mcp_server.DEFAULT_PORT == mcp_shared.DEFAULT_PORT == agent_settings.DEFAULT_PORT
    assert mcp_server.EXTERNAL_MARK is mcp_shared.EXTERNAL_MARK and mcp_server.one_line is mcp_shared.one_line
    assert mcp_shared.one_line("a\tb\n\x00c  d", 5) == "a b c"


def test_the_agent_cannot_start_an_mcp_server_in_the_cloud_copy(monkeypatch):
    change, answer = plan_on((), (), (), True, "")
    assert change.mcp_server is True and answer["mcp_server"] is True
    monkeypatch.setattr(served, "CLOUD_ONLY", True)
    with pytest.raises(ValueError, match="no MCP server"):
        plan_on((), (), (), True, "")
    change, _answer = plan_on((), (), (), None, "")
    assert change.mcp_server is None
    assert agent_options.plan_off((), (), (), False)[0].mcp_server is False  # stopping is always allowed


def _profile_of_a_fuller_copy(store):
    prefix = "filter_mate/agent/"
    store.update({prefix + "preset": "filtermate_cloud", prefix + "model": "claude-haiku-5-5",
                  prefix + "mcp_enabled": True, prefix + "mcp_port": 17900, prefix + "mcp_token": "token1"})
    return prefix


def test_the_cloud_copy_does_not_run_the_mcp_server_of_a_fuller_copy(stored, cloud_copy):
    _profile_of_a_fuller_copy(stored)
    values = agent_settings.load_settings()
    assert (values.model, values.mcp_enabled) == ("claude-haiku-5-5", False)


def test_the_full_copy_reads_the_same_profile_with_its_mcp_server(stored):
    _profile_of_a_fuller_copy(stored)
    values = agent_settings.load_settings()
    assert (values.model, values.mcp_enabled, values.mcp_port) == ("claude-haiku-5-5", True, 17900)


def test_the_cloud_copy_keeps_what_a_fuller_copy_saved(stored, cloud_copy):
    prefix = _profile_of_a_fuller_copy(stored)
    agent_settings.save_settings(agent_settings.AgentSettings(model="claude-sonnet-5-5"))
    assert (stored[prefix + "mcp_enabled"], stored[prefix + "mcp_port"], stored[prefix + "mcp_token"]) == (
        True, 17900, "token1")
    assert stored[prefix + "model"] == "claude-sonnet-5-5"


def test_the_zip_leaves_out_what_stays_in_the_repository(tmp_path):
    stubs = _served_stubs()
    build = tmp_path / "filter_mate"
    kept = ["metadata.txt", "core/agent/providers/anthropic_messages.py", "core/agent/providers/filtermate_cloud.py",
            "core/agent/mcp_shared.py", "core/agent/mcp_client.py", "skills/cartography/SKILL.md", "filtermate_api/__init__.py"]
    left = ["core/agent/mcp_server.py", "adapters/agent/native_mcp.py",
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
