# -*- coding: utf-8 -*-
"""
Tests for the FilterMate extension registry and base extension class.
"""

from unittest.mock import MagicMock, patch

import pytest

from extensions.base import (
    BaseExtension,
    ExtensionMetadata,
    ExtensionState,
)
from extensions.registry import (
    ExtensionRegistry,
    reset_extension_registry,
)


# ---------------------------------------------------------------------------
# Test fixtures
# ---------------------------------------------------------------------------

class DummyExtension(BaseExtension):
    """Minimal extension for testing."""

    def __init__(self, available=True):
        super().__init__()
        self._available = available

    @property
    def metadata(self) -> ExtensionMetadata:
        return ExtensionMetadata(
            id="dummy",
            name="Dummy Extension",
            version="1.0.0",
            description="Test extension",
        )

    def check_dependencies(self) -> bool:
        return self._available

    def initialize(self, iface) -> None:
        self.register_service('test', {'initialized': True})

    def create_ui(self, toolbar, menu_name):
        action = MagicMock()
        self._actions.append(action)
        return [action]

    def teardown(self) -> None:
        self._services.clear()


class FailingExtension(BaseExtension):
    """Extension that fails during initialization."""

    @property
    def metadata(self) -> ExtensionMetadata:
        return ExtensionMetadata(
            id="failing",
            name="Failing Extension",
            version="0.1.0",
            description="Always fails",
        )

    def check_dependencies(self) -> bool:
        return True

    def initialize(self, iface) -> None:
        raise RuntimeError("Intentional init failure")

    def teardown(self) -> None:
        pass


class UnavailableExtension(BaseExtension):
    """Extension whose dependencies are not met."""

    @property
    def metadata(self) -> ExtensionMetadata:
        return ExtensionMetadata(
            id="unavailable",
            name="Unavailable Extension",
            version="1.0.0",
            description="Missing deps",
            dependencies=["nonexistent_package"],
        )

    def check_dependencies(self) -> bool:
        return False

    def initialize(self, iface) -> None:
        pass

    def teardown(self) -> None:
        pass


@pytest.fixture
def registry():
    """Fresh extension registry for each test."""
    reg = ExtensionRegistry()
    yield reg
    reg.teardown_all()


@pytest.fixture(autouse=True)
def clean_global_registry():
    """Reset global registry between tests."""
    yield
    reset_extension_registry()


# ---------------------------------------------------------------------------
# BaseExtension tests
# ---------------------------------------------------------------------------

class TestBaseExtension:
    """Tests for BaseExtension lifecycle."""

    def test_initial_state_is_unloaded(self):
        ext = DummyExtension()
        assert ext.state == ExtensionState.UNLOADED

    def test_is_available_checks_dependencies(self):
        ext = DummyExtension(available=True)
        assert ext.is_available() is True
        assert ext.state == ExtensionState.DEPENDENCIES_CHECKED

    def test_is_available_returns_false_when_deps_missing(self):
        ext = DummyExtension(available=False)
        assert ext.is_available() is False

    def test_is_available_sets_error_on_exception(self):
        ext = DummyExtension()
        ext.check_dependencies = MagicMock(side_effect=ImportError("boom"))
        assert ext.is_available() is False
        assert ext.state == ExtensionState.ERROR
        assert "boom" in ext.error_message

    def test_register_and_get_service(self):
        ext = DummyExtension()
        ext.register_service('foo', {'bar': 42})
        assert ext.get_service('foo') == {'bar': 42}
        assert ext.get_service('nonexistent') is None

    def test_metadata_returns_expected_values(self):
        ext = DummyExtension()
        m = ext.metadata
        assert m.id == "dummy"
        assert m.name == "Dummy Extension"
        assert m.version == "1.0.0"


# ---------------------------------------------------------------------------
# ExtensionRegistry tests
# ---------------------------------------------------------------------------

class TestExtensionRegistry:
    """Tests for ExtensionRegistry."""

    def test_register_extension(self, registry):
        ext = DummyExtension()
        registry.register(ext)
        assert registry.get_extension("dummy") is ext

    def test_get_nonexistent_extension_returns_none(self, registry):
        assert registry.get_extension("nonexistent") is None

    def test_get_available_extensions(self, registry):
        available = DummyExtension(available=True)
        unavailable = UnavailableExtension()

        registry.register(available)
        registry.register(unavailable)

        result = registry.get_available_extensions()
        assert available in result
        assert unavailable not in result

    def test_initialize_all(self, registry):
        ext = DummyExtension()
        registry.register(ext)

        iface = MagicMock()
        results = registry.initialize_all(iface)

        assert results["dummy"] is True
        assert ext.state == ExtensionState.INITIALIZED
        assert ext.get_service('test') == {'initialized': True}

    def test_initialize_unavailable_extension_returns_false(self, registry):
        ext = UnavailableExtension()
        registry.register(ext)

        iface = MagicMock()
        results = registry.initialize_all(iface)

        assert results["unavailable"] is False

    def test_initialize_failing_extension_sets_error(self, registry):
        ext = FailingExtension()
        registry.register(ext)

        iface = MagicMock()
        results = registry.initialize_all(iface)

        assert results["failing"] is False
        assert ext.state == ExtensionState.ERROR
        assert "Intentional init failure" in ext.error_message

    def test_create_all_ui(self, registry):
        ext = DummyExtension()
        registry.register(ext)
        registry.initialize_all(MagicMock())

        toolbar = MagicMock()
        ui_results = registry.create_all_ui(toolbar, "TestMenu")

        assert "dummy" in ui_results
        assert len(ui_results["dummy"]) == 1
        assert ext.state == ExtensionState.UI_CREATED

    def test_teardown_all(self, registry):
        ext = DummyExtension()
        registry.register(ext)
        registry.initialize_all(MagicMock())

        registry.teardown_all()

        assert ext.state == ExtensionState.TORN_DOWN
        assert registry.get_extension("dummy") is None

    def test_teardown_reverse_order(self, registry):
        """Extensions should be torn down in reverse load order."""
        teardown_order = []

        class OrderedExt(DummyExtension):
            def __init__(self, ext_id):
                super().__init__()
                self._ext_id = ext_id

            @property
            def metadata(self):
                return ExtensionMetadata(
                    id=self._ext_id, name=self._ext_id,
                    version="1.0", description=""
                )

            def teardown(self):
                teardown_order.append(self._ext_id)

        ext_a = OrderedExt("a")
        ext_b = OrderedExt("b")
        ext_c = OrderedExt("c")

        registry.register(ext_a)
        registry.register(ext_b)
        registry.register(ext_c)
        registry.initialize_all(MagicMock())

        registry.teardown_all()
        assert teardown_order == ["c", "b", "a"]

    def test_notify_project_loaded(self, registry):
        ext = DummyExtension()
        ext.on_project_loaded = MagicMock()
        registry.register(ext)
        registry.initialize_all(MagicMock())

        registry.notify_project_loaded()
        ext.on_project_loaded.assert_called_once()

    def test_notify_project_closed(self, registry):
        ext = DummyExtension()
        ext.on_project_closed = MagicMock()
        registry.register(ext)
        registry.initialize_all(MagicMock())

        registry.notify_project_closed()
        ext.on_project_closed.assert_called_once()

    def test_status_summary(self, registry):
        ext = DummyExtension()
        registry.register(ext)
        registry.initialize_all(MagicMock())

        summary = registry.get_status_summary()
        assert "dummy" in summary
        assert summary["dummy"]["state"] == "initialized"
        assert summary["dummy"]["available"] is True
        assert summary["dummy"]["version"] == "1.0.0"

    def test_initialize_continues_after_failure(self, registry):
        """One extension crashing during init must not prevent others from initializing."""
        class OkExt(DummyExtension):
            @property
            def metadata(self):
                return ExtensionMetadata(
                    id="ok", name="Ok", version="1.0", description=""
                )

        failing = FailingExtension()
        ok = OkExt()

        registry.register(failing)
        registry.register(ok)

        results = registry.initialize_all(MagicMock())

        assert results["failing"] is False
        assert results["ok"] is True
        assert failing.state == ExtensionState.ERROR
        assert ok.state == ExtensionState.INITIALIZED

    def test_register_duplicate_id_replaces_and_keeps_order(self, registry):
        """Registering a second extension with the same ID replaces in place."""
        ext_a = DummyExtension()
        ext_b = DummyExtension()

        registry.register(ext_a)
        registry.register(ext_b)

        assert registry.get_extension("dummy") is ext_b
        # load order should not duplicate the ID
        assert registry._load_order.count("dummy") == 1

    def test_teardown_skips_errored_extensions(self, registry):
        """Extensions in ERROR state must not have teardown() called."""
        teardown_calls = []

        class TrackingFailing(FailingExtension):
            def teardown(self):
                teardown_calls.append("failing")

        class TrackingOk(DummyExtension):
            @property
            def metadata(self):
                return ExtensionMetadata(
                    id="ok", name="Ok", version="1.0", description=""
                )
            def teardown(self):
                teardown_calls.append("ok")
                super().teardown()

        failing = TrackingFailing()
        ok = TrackingOk()
        registry.register(failing)
        registry.register(ok)
        registry.initialize_all(MagicMock())

        registry.teardown_all()

        # Only the successfully-initialized extension gets torn down
        assert teardown_calls == ["ok"]
        assert failing.state == ExtensionState.ERROR  # unchanged

    def test_teardown_swallows_exception_in_one_extension(self, registry):
        """An exception in one teardown() must not prevent others from running."""
        teardown_calls = []

        class RaisingTeardown(DummyExtension):
            @property
            def metadata(self):
                return ExtensionMetadata(
                    id="raiser", name="Raiser", version="1.0", description=""
                )
            def teardown(self):
                teardown_calls.append("raiser")
                raise RuntimeError("teardown boom")

        class OkTeardown(DummyExtension):
            @property
            def metadata(self):
                return ExtensionMetadata(
                    id="survivor", name="Survivor", version="1.0", description=""
                )
            def teardown(self):
                teardown_calls.append("survivor")

        raiser = RaisingTeardown()
        survivor = OkTeardown()
        registry.register(raiser)
        registry.register(survivor)
        registry.initialize_all(MagicMock())

        # Must not propagate — teardown order is reverse, so survivor first then raiser
        registry.teardown_all()
        assert teardown_calls == ["survivor", "raiser"]

    def test_create_ui_skips_non_initialized_extensions(self, registry):
        """Extensions not in INITIALIZED state must be skipped by create_all_ui."""
        failing = FailingExtension()
        ok = DummyExtension()

        registry.register(failing)
        registry.register(ok)
        registry.initialize_all(MagicMock())

        ui_results = registry.create_all_ui(MagicMock(), "TestMenu")

        assert "dummy" in ui_results
        # failing extension is in ERROR state, so create_ui wasn't called and no entry was recorded
        assert "failing" not in ui_results

    def test_teardown_all_after_unavailable_extension(self, registry):
        """Extensions skipped at init (unavailable) must not raise on teardown."""
        unavailable = UnavailableExtension()
        ok = DummyExtension()

        registry.register(unavailable)
        registry.register(ok)
        registry.initialize_all(MagicMock())

        # Should not raise
        registry.teardown_all()
        assert ok.state == ExtensionState.TORN_DOWN


# ---------------------------------------------------------------------------
# Harmonized config API (BaseExtension.config_schema / get_config / set_config)
# ---------------------------------------------------------------------------


class SchemaExtension(BaseExtension):
    """Extension that declares a schema for config API tests."""

    @property
    def metadata(self) -> ExtensionMetadata:
        return ExtensionMetadata(
            id="schema_ext",
            name="Schema Ext",
            version="1.0.0",
            description="Exposes a config schema",
        )

    def config_schema(self):
        return {
            "endpoint": {
                "value": "https://default.example/api",
                "description": "API endpoint",
            },
            "timeout": {"value": 30, "min": 1, "max": 300},
            "enabled_flag": {"value": True, "choices": [True, False]},
        }

    def check_dependencies(self) -> bool:
        return True

    def initialize(self, iface) -> None:
        pass

    def teardown(self) -> None:
        pass


class TestConfigAPI:
    """Tests for the harmonized BaseExtension config surface."""

    @pytest.fixture
    def in_memory_config(self, tmp_path, monkeypatch):
        """Wire ENV_VARS to an in-memory CONFIG_DATA + tmp config.json.

        Defends against ``tests/unit/core/tasks/conftest.py`` — it
        replaces ``sys.modules['filter_mate.config.config']`` with a
        ``MagicMock`` and never restores it. Any later test pulling
        ``ENV_VARS`` from that module would get a MagicMock instead of
        a real dict, and every call to ``.get(...)`` would return
        another MagicMock rather than our seeded values.
        """
        import sys
        import types

        cfg_path = tmp_path / "config.json"
        cfg_data = {"EXTENSIONS": {}}

        saved_cc = sys.modules.get("filter_mate.config.config")
        saved_c = sys.modules.get("filter_mate.config")
        saved_fm = sys.modules.get("filter_mate")

        # Build a minimal but real module tree so `from filter_mate.config.config
        # import ENV_VARS` returns our dict.
        real_cc = types.ModuleType("filter_mate.config.config")
        real_cc.ENV_VARS = {
            "CONFIG_DATA": cfg_data,
            "CONFIG_JSON_PATH": str(cfg_path),
        }

        def _get_option_value(option, default=""):
            if option is None:
                return default
            if isinstance(option, dict) and "value" in option:
                return option["value"]
            return option

        real_cc._get_option_value = _get_option_value

        # Mirror the real ``_sync_metadata`` so seed_default_config() can
        # refresh schema-owned metadata fields. Kept in lock-step with
        # config/config.py — extend ``_METADATA_KEYS`` there if you change
        # this set.
        _METADATA_KEYS = frozenset({
            "description", "choices", "min", "max", "applies_to",
            "_hidden", "_display_name",
        })

        def _sync_metadata(user, ref):
            if not (isinstance(user, dict) and isinstance(ref, dict)):
                return False
            dirty = False
            for key, ref_val in ref.items():
                if key == "value":
                    continue
                if key in _METADATA_KEYS:
                    if user.get(key) != ref_val:
                        user[key] = ref_val
                        dirty = True
                    continue
                if isinstance(ref_val, dict) and isinstance(user.get(key), dict):
                    if _sync_metadata(user[key], ref_val):
                        dirty = True
            return dirty

        real_cc._sync_metadata = _sync_metadata
        real_cc._METADATA_KEYS = _METADATA_KEYS

        real_c = types.ModuleType("filter_mate.config")
        real_c.__path__ = []
        real_c.config = real_cc

        # Preserve or synthesize the top-level ``filter_mate`` package
        if saved_fm is None or not hasattr(saved_fm, "__path__"):
            real_fm = types.ModuleType("filter_mate")
            real_fm.__path__ = []
            sys.modules["filter_mate"] = real_fm
        sys.modules["filter_mate.config"] = real_c
        sys.modules["filter_mate.config.config"] = real_cc
        # extensions.* import config relatively: re-root them under the fake filter_mate package
        from tests.unit.extensions.plugin_alias import alias_package
        alias_package(monkeypatch, "extensions.registry", "extensions.base")

        try:
            yield cfg_data, cfg_path
        finally:
            # Restore prior module state exactly
            if saved_cc is not None:
                sys.modules["filter_mate.config.config"] = saved_cc
            else:
                sys.modules.pop("filter_mate.config.config", None)
            if saved_c is not None:
                sys.modules["filter_mate.config"] = saved_c
            else:
                sys.modules.pop("filter_mate.config", None)
            if saved_fm is not None:
                sys.modules["filter_mate"] = saved_fm
            elif "filter_mate" in sys.modules and not hasattr(
                sys.modules["filter_mate"], "__real__"
            ):
                sys.modules.pop("filter_mate", None)

    def test_full_schema_merges_common_keys(self):
        ext = SchemaExtension()
        schema = ext.full_config_schema()
        # Common keys injected automatically
        assert "enabled" in schema
        assert "dismiss_missing_deps_warning" not in schema  # silenced a notice that is gone (2026-12-23)
        # Extension-specific keys preserved
        assert schema["endpoint"]["value"] == "https://default.example/api"
        assert schema["timeout"]["min"] == 1

    def test_get_config_falls_back_to_schema_default(self, in_memory_config):
        ext = SchemaExtension()
        # Key absent from CONFIG_DATA → schema default returned
        assert ext.get_config("endpoint") == "https://default.example/api"
        assert ext.get_config("timeout") == 30
        assert ext.is_enabled() is True

    def test_set_config_persists_and_wraps(self, in_memory_config):
        cfg_data, cfg_path = in_memory_config
        ext = SchemaExtension()

        assert ext.set_config("endpoint", "https://custom.example/api") is True

        # In-memory update is wrapped ({"value": ..., "description": ...})
        stored = cfg_data["EXTENSIONS"]["schema_ext"]["endpoint"]
        assert isinstance(stored, dict)
        assert stored["value"] == "https://custom.example/api"
        assert stored["description"] == "API endpoint"

        # Persisted to disk
        import json
        on_disk = json.loads(cfg_path.read_text())
        assert on_disk["EXTENSIONS"]["schema_ext"]["endpoint"]["value"] == \
            "https://custom.example/api"

        # Round-trip through get_config
        assert ext.get_config("endpoint") == "https://custom.example/api"

    def test_set_enabled(self, in_memory_config):
        ext = SchemaExtension()
        assert ext.set_enabled(False) is True
        assert ext.is_enabled() is False

    def test_seed_takes_a_retired_key_out_of_an_older_config(self, in_memory_config):
        """``dismiss_missing_deps_warning`` silenced a notice that is gone: a config written by an older release
        loses the key at the next seed, so CONFIGURATION shows no switch that does nothing."""
        cfg_data, _ = in_memory_config
        ext = SchemaExtension()
        ext.seed_default_config()
        cfg_data["EXTENSIONS"]["schema_ext"]["dismiss_missing_deps_warning"] = {"value": True, "choices": [True, False]}

        assert ext.seed_default_config() is True
        assert "dismiss_missing_deps_warning" not in cfg_data["EXTENSIONS"]["schema_ext"]
        assert cfg_data["EXTENSIONS"]["schema_ext"]["endpoint"]["value"] == "https://default.example/api"
        assert ext.seed_default_config() is False  # once

    def test_seed_default_config_inserts_missing_keys(self, in_memory_config):
        cfg_data, _ = in_memory_config
        ext = SchemaExtension()

        dirty = ext.seed_default_config()
        assert dirty is True

        seeded = cfg_data["EXTENSIONS"]["schema_ext"]
        for key in ("enabled", "endpoint", "timeout", "enabled_flag"):
            assert key in seeded
            assert "value" in seeded[key]

        # Idempotent — second call is a no-op
        dirty_again = ext.seed_default_config()
        assert dirty_again is False

    def test_seed_preserves_user_overrides(self, in_memory_config):
        cfg_data, _ = in_memory_config
        # User already customized the endpoint
        cfg_data["EXTENSIONS"]["schema_ext"] = {
            "endpoint": {"value": "https://user.example/api"},
        }

        ext = SchemaExtension()
        ext.seed_default_config()

        # User value preserved, missing keys added
        seeded = cfg_data["EXTENSIONS"]["schema_ext"]
        assert seeded["endpoint"]["value"] == "https://user.example/api"
        assert seeded["timeout"]["value"] == 30
        assert seeded["enabled"]["value"] is True

    def test_discover_extensions_auto_seeds(self, in_memory_config, registry):
        """Registry.discover_extensions() seeds schema keys on startup."""
        cfg_data, cfg_path = in_memory_config
        ext = SchemaExtension()
        registry.register(ext)

        # Simulate what discover_extensions does after loading a module
        if ext.seed_default_config():
            registry._persist_config()

        assert cfg_data["EXTENSIONS"]["schema_ext"]["endpoint"]["value"] == \
            "https://default.example/api"
        # Persisted
        import json
        on_disk = json.loads(cfg_path.read_text())
        assert on_disk["EXTENSIONS"]["schema_ext"]["timeout"]["value"] == 30

    def test_persist_preserves_env_vars_reference(self, in_memory_config, registry):
        """Regression 2026-04-23: _persist_config must mutate the live
        CONFIG_DATA dict in place, never reassign ENV_VARS['CONFIG_DATA'].

        Before the fix, reassignment broke every other holder of the live
        reference (app.CONFIG_DATA, dockwidget.CONFIG_DATA, config tree
        model) — seeded extensions disappeared from the Configuration
        panel even though they were persisted to disk.
        """
        import sys
        cfg_data, cfg_path = in_memory_config
        # Capture the reference the way app/dockwidget do at init
        caller_ref = cfg_data

        real_cc = sys.modules["filter_mate.config.config"]
        env_vars = real_cc.ENV_VARS
        assert env_vars["CONFIG_DATA"] is caller_ref

        ext = SchemaExtension()
        registry.register(ext)
        ext.seed_default_config()
        registry._persist_config()

        # ENV_VARS slot must still point at the ORIGINAL dict
        assert env_vars["CONFIG_DATA"] is caller_ref, (
            "ExtensionRegistry._persist_config reassigned "
            "ENV_VARS['CONFIG_DATA'] — callers holding the live reference "
            "would desync and miss the seeded extension keys."
        )
        # And the mutation is visible through the caller's reference
        assert "schema_ext" in caller_ref["EXTENSIONS"]

    def test_base_persist_preserves_env_vars_reference(self, in_memory_config):
        """Same contract for BaseExtension._persist_config (called from
        set_config(persist=True))."""
        import sys
        cfg_data, cfg_path = in_memory_config
        caller_ref = cfg_data

        real_cc = sys.modules["filter_mate.config.config"]
        env_vars = real_cc.ENV_VARS
        assert env_vars["CONFIG_DATA"] is caller_ref

        ext = SchemaExtension()
        ext.seed_default_config()
        # set_config triggers BaseExtension._persist_config
        ext.set_config("timeout", 60, persist=True)

        assert env_vars["CONFIG_DATA"] is caller_ref, (
            "BaseExtension._persist_config reassigned "
            "ENV_VARS['CONFIG_DATA'] — same reference-desync bug."
        )
        assert caller_ref["EXTENSIONS"]["schema_ext"]["timeout"]["value"] == 60

    def test_seed_refreshes_stale_metadata(self, in_memory_config):
        """When the schema's description/choices/min/max are updated in a
        new release, seed_default_config() must overlay the fresh metadata
        on the user's existing config without touching ``value``.

        Without this, the Configuration panel keeps showing tooltips,
        dropdown choices, and bounds frozen from the version that first
        seeded the key — so what users see no longer matches the schema.
        """
        cfg_data, _ = in_memory_config
        # Pre-seed with stale metadata + a user-customized value on every key.
        cfg_data["EXTENSIONS"]["schema_ext"] = {
            "endpoint": {
                "value": "https://user.example/api",
                "description": "OLD description",
            },
            "timeout": {
                "value": 99,
                "min": 0,
                "max": 100,
                "description": "OLD timeout",
            },
            "enabled_flag": {
                "value": True,
                "choices": [True],
                "description": "OLD flag",
            },
        }

        ext = SchemaExtension()
        dirty = ext.seed_default_config()
        assert dirty is True

        seeded = cfg_data["EXTENSIONS"]["schema_ext"]
        # Values preserved
        assert seeded["endpoint"]["value"] == "https://user.example/api"
        assert seeded["timeout"]["value"] == 99
        assert seeded["enabled_flag"]["value"] is True
        # Metadata refreshed from schema
        assert seeded["endpoint"]["description"] == "API endpoint"
        assert seeded["timeout"]["min"] == 1
        assert seeded["timeout"]["max"] == 300
        assert seeded["enabled_flag"]["choices"] == [True, False]

        # Idempotent — second call is a no-op now that schema and config agree
        assert ext.seed_default_config() is False


class TestMissingDependenciesNotice:
    """An optional extension without its dependencies says nothing while QGIS starts: no dialog (found by the dock
    smoke test: every new user without resource_sharing got one, in French), and since 2026-12-23 no sticky
    notice in the message bar either. The reason waits on its row of CONFIGURATION (``waiting``)."""

    @pytest.fixture(autouse=True)
    def identity_translation(self):
        import sys
        qtcore = sys.modules["qgis.PyQt.QtCore"]  # what `from qgis.PyQt.QtCore import ...` reads
        with patch.object(qtcore, "QCoreApplication", MagicMock(translate=lambda context, text: text)):
            yield

    def test_start_is_silent(self, registry):
        registry.register(UnavailableExtension())
        iface = MagicMock()
        with patch("qgis.PyQt.QtWidgets.QMessageBox") as message_box:
            results = registry.initialize_all(iface)
        assert results == {"unavailable": False}
        message_box.assert_not_called()
        iface.messageBar.assert_not_called()

    def test_the_sentence_names_the_extension_and_what_is_missing(self, registry):
        text = registry.missing_deps_text(UnavailableExtension())
        assert "Unavailable Extension" in text and "nonexistent_package" in text
        assert "pip install nonexistent_package" in text and "restart QGIS" in text

    def test_plugin_hint_names_the_plugin(self, registry):
        ext = UnavailableExtension()
        ext.missing_deps_hint = lambda: {"method": "qgis_plugin", "install_command": "Resource Sharing"}
        assert "install the QGIS plugin Resource Sharing" in registry.missing_deps_text(ext)

    def test_waiting_lists_the_extension_left_on_without_its_dependency(self, registry):
        registry.register(UnavailableExtension())
        registry.register(DummyExtension())
        registry.initialize_all(MagicMock())
        waiting = registry.waiting()
        assert list(waiting) == ["unavailable"]
        short, sentence = waiting["unavailable"]
        assert short == "Off: nonexistent_package is missing"
        assert sentence == registry.missing_deps_text(registry.extensions["unavailable"])

    def test_an_extension_turned_off_does_not_wait(self, registry):
        ext = UnavailableExtension()
        ext.is_enabled = lambda: False
        registry.register(ext)
        registry.initialize_all(MagicMock())
        assert registry.waiting() == {}

    def test_a_state_that_cannot_be_read_is_one_note_less(self, registry):
        ext = UnavailableExtension()
        registry.register(ext)
        ext.is_enabled = MagicMock(side_effect=RuntimeError("config gone"))
        assert registry.waiting() == {}


class TestPluginFolderName:
    """The extension subpackages are imported relative to the plugin's real folder name."""

    def test_discovery_uses_the_root_package_not_a_literal(self, monkeypatch):
        import sys
        import types

        from tests.unit.extensions.plugin_alias import alias_package, register_plugin_package_helper

        register_plugin_package_helper(monkeypatch, root="fm_main")
        alias_package(monkeypatch, "extensions.registry", root="fm_main")
        calls = []
        module = types.ModuleType("fm_main.extensions.demo")
        module.Extension = None
        monkeypatch.setattr(sys.modules["extensions.registry"].importlib, "import_module",
                            lambda path, package=None: calls.append((path, package)) or module)

        ExtensionRegistry()._load_extension_module("demo")

        assert calls == [(".extensions.demo", "fm_main")]
