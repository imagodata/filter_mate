# -*- coding: utf-8 -*-
"""Audit 2026-10 (FilterMate 5) — the export root is private to the user.

The default root was ``/tmp/filtermate_exports_<user>``: a predictable name in
a shared folder, which another account could create first (or as a link to
``/etc``) to read or redirect the exports. It now lives in the user's own
folders, is created 0700, and a root that is a link, a file or someone
else's folder is refused.
"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
import types
from pathlib import Path

import pytest

from core.agent.messages import ToolCallPart
from core.agent.tool_catalog import chat_tools
from core.agent.tool_executor import ToolExecutor
from filtermate_api import config as config_module
from filtermate_api.accessors import LayerSummary
from tests.memory_accessor import InMemoryAccessor
from filtermate_api.agent_tools import build_handlers
from filtermate_api.export_root import ExportRootError, prepare_export_root, resolve_export_folder

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX modes, links and owners")


@pytest.fixture
def plugin_env(monkeypatch):
    """The FilterMate plugin loaded in this process, with its ENV_VARS."""
    def _install(**env_vars):
        # Discovery requires the loaded plugin API, not only its config module.
        monkeypatch.setitem(sys.modules, "filter_mate.filtermate_api", types.ModuleType("filter_mate.filtermate_api"))
        module = types.SimpleNamespace(ENV_VARS=dict(env_vars))
        monkeypatch.setitem(sys.modules, "filter_mate.config.config", module)
    monkeypatch.delitem(sys.modules, "filter_mate.config.config", raising=False)
    return _install


class TestDefaultRoot:
    def test_never_in_the_shared_temp_folder(self, plugin_env):
        root = config_module._default_export_root()
        assert Path(tempfile.gettempdir()) not in root.parents
        assert root == Path.home() / 'Documents' / 'FilterMate' / 'exports'

    def test_never_in_the_qgis_profile_when_the_plugin_runs(self, plugin_env, tmp_path):
        plugin_env(QGIS_SETTINGS_PATH=str(tmp_path / "profile"),
                   PLUGIN_CONFIG_DIRECTORY=str(tmp_path / "team_share" / "FilterMate"))
        assert config_module._default_export_root() == Path.home() / 'Documents' / 'FilterMate' / 'exports'


class TestPrepareRoot:
    @staticmethod
    def _prepare(root):
        return prepare_export_root(root)

    @posix_only
    def test_created_private(self, tmp_path):
        root = self._prepare(tmp_path / "a" / "exports")
        assert root.is_dir()
        assert (root.stat().st_mode & 0o777) == 0o700

    @posix_only
    def test_link_is_refused(self, tmp_path):
        target = tmp_path / "elsewhere"
        target.mkdir()
        (tmp_path / "exports").symlink_to(target)
        with pytest.raises(ExportRootError, match="not a real folder"):
            self._prepare(tmp_path / "exports")

    @posix_only
    def test_dangling_link_is_refused(self, tmp_path):
        (tmp_path / "exports").symlink_to(tmp_path / "missing")
        with pytest.raises(ExportRootError):
            self._prepare(tmp_path / "exports")

    def test_file_is_refused(self, tmp_path):
        (tmp_path / "exports").write_text("x")
        with pytest.raises(ExportRootError):
            self._prepare(tmp_path / "exports")

    @posix_only
    def test_existing_root_readable_by_others_made_private(self, tmp_path):
        root = tmp_path / "exports"
        root.mkdir(mode=0o755)
        os.chmod(root, 0o755)
        self._prepare(root)
        assert (root.stat().st_mode & 0o777) == 0o700

    def test_windows_junction_is_refused(self, tmp_path, monkeypatch):
        from filtermate_api import export_root as export_module
        (tmp_path / "exports").mkdir()
        real_lstat = os.lstat

        def junction_lstat(path, *args, **kwargs):
            info = real_lstat(path, *args, **kwargs)
            return types.SimpleNamespace(st_mode=info.st_mode, st_uid=info.st_uid, st_file_attributes=0x400)

        monkeypatch.setattr(export_module.os, "lstat", junction_lstat)
        with pytest.raises(ExportRootError, match="not a real folder"):
            self._prepare(tmp_path / "exports")

    @posix_only
    def test_folder_of_another_user_is_refused(self, tmp_path, monkeypatch):
        (tmp_path / "exports").mkdir()
        monkeypatch.setattr(os, "getuid", lambda: os.stat(tmp_path).st_uid + 1)
        with pytest.raises(ExportRootError, match="another user"):
            self._prepare(tmp_path / "exports")

    @pytest.mark.parametrize('place', ['default/exports', 'another/exports'])
    def test_exports_cannot_create_any_folder_inside_qgis_profiles(self, plugin_env, tmp_path, place):
        plugin_env(QGIS_SETTINGS_PATH=str(tmp_path / 'profiles' / 'default'))
        destination = tmp_path / 'profiles' / place
        with pytest.raises(ExportRootError, match='QGIS profile'):
            self._prepare(destination)
        assert not destination.exists()

    def test_subfolder_cannot_reenter_a_qgis_profile_below_an_allowed_root(self, plugin_env, tmp_path):
        plugin_env(QGIS_SETTINGS_PATH=str(tmp_path / 'profiles' / 'default'))
        with pytest.raises(ExportRootError, match='QGIS profile'):
            resolve_export_folder(tmp_path, 'profiles/default/export')

    @posix_only
    def test_a_user_selected_existing_folder_keeps_its_permissions(self, tmp_path, monkeypatch):
        root = tmp_path / 'chosen'
        root.mkdir(mode=0o755)
        os.chmod(root, 0o755)
        monkeypatch.setattr(config_module, 'configured_export_root', lambda: root)
        self._prepare(root)
        assert (root.stat().st_mode & 0o777) == 0o755

    def test_a_callable_root_is_resolved_only_when_preparing_an_export(self, tmp_path):
        calls = []
        def choose():
            calls.append(True)
            return tmp_path / 'chosen'
        assert not calls
        assert self._prepare(choose) == tmp_path / 'chosen'
        assert calls == [True]


class TestSubfolder:
    @pytest.mark.parametrize("subfolder", ["a\n", "zone/a\n", "a\nb", "a/.."])
    def test_one_that_is_not_a_plain_name_is_refused(self, tmp_path, subfolder):
        with pytest.raises(ValueError):
            resolve_export_folder(tmp_path, subfolder)

    def test_a_plain_one_resolves_below_the_root(self, tmp_path):
        assert resolve_export_folder(tmp_path, "zone/2026-10") == (tmp_path / "zone" / "2026-10").resolve()


class _RecordingAccessor(InMemoryAccessor):
    def export_layers(self, *args, **kwargs):  # type: ignore[override]
        self.exported = True
        return super().export_layers(*args, **kwargs)


@posix_only
def test_the_export_tool_refuses_a_linked_root(tmp_path, caplog):
    (tmp_path / "etc").mkdir()
    (tmp_path / "exports").symlink_to(tmp_path / "etc")
    accessor = _RecordingAccessor(layers=[LayerSummary(layer_id="L1", name="communes", provider_type="ogr")])
    executor = ToolExecutor(chat_tools(), build_handlers(accessor, tmp_path / "exports"))
    with caplog.at_level(logging.ERROR, logger="filtermate_api"):
        result = executor.execute(ToolCallPart("c", "export_layers", {"layers": ["communes"]}))
    assert result.is_error and result.content == "The export folder is not available."
    assert not getattr(accessor, "exported", False)
    assert "not a real folder" in caplog.text  # the user reads why in the log
