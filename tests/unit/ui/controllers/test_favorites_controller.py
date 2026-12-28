# -*- coding: utf-8 -*-
"""Unit tests for FavoritesController groupbox capture/restore helpers.

Focused on the 2026-04-21 fix: favorites must survive a project reopen even
when the source feature that was selected at save-time is no longer pinned
on the feature picker. The tests exercise:

- _should_downgrade_single_selection (pure predicate — no QGIS needed once the
  class is importable).
- _ensure_applicable_groupbox_for_favorite (thin wrapper that dispatches the
  predicate through a MagicMock dockwidget).

QGIS/Qt dependencies are mocked the same way as in
test_filtering_controller.py so the class can be imported in a plain
Python 3 runner.
"""
import sys
import types
import pathlib
import importlib.util
from unittest.mock import MagicMock

import pytest

from ...module_sandbox import ModuleSandbox


_project_root = pathlib.Path(__file__).resolve().parents[4]


_SAVED_QT_STUBS = {}


def _restore_qt_stubs():
    """Put back the QtCore names that _ensure_favorites_mocks replaced."""
    qtcore = sys.modules["qgis.PyQt.QtCore"]
    for name, value in _SAVED_QT_STUBS.items():
        setattr(qtcore, name, value)
    _SAVED_QT_STUBS.clear()


def _ensure_favorites_mocks():
    """Install the minimum set of mocks needed to import FavoritesController."""
    ROOT = "filter_mate"
    if ROOT not in sys.modules:
        fm = types.ModuleType(ROOT)
        fm.__path__ = [str(_project_root)]
        fm.__package__ = ROOT
        sys.modules[ROOT] = fm

    _packages = {
        f"{ROOT}.ui": _project_root / "ui",
        f"{ROOT}.ui.controllers": _project_root / "ui" / "controllers",
        f"{ROOT}.infrastructure": _project_root / "infrastructure",
    }
    for pkg_name, pkg_dir in _packages.items():
        if pkg_name not in sys.modules:
            pkg = types.ModuleType(pkg_name)
            pkg.__path__ = [str(pkg_dir)]
            pkg.__package__ = pkg_name
            sys.modules[pkg_name] = pkg

    # Core Qt/QGIS mocks
    qgis_mocks = {
        "qgis": MagicMock(),
        "qgis.core": MagicMock(),
        "qgis.PyQt": MagicMock(),
        "qgis.PyQt.QtCore": MagicMock(),
        "qgis.PyQt.QtGui": MagicMock(),
        "qgis.PyQt.QtWidgets": MagicMock(),
        "qgis.utils": MagicMock(),
    }
    for name, mock_obj in qgis_mocks.items():
        sys.modules.setdefault(name, mock_obj)

    # pyqtSignal returns a callable that yields a MagicMock descriptor. These two
    # stubs are only needed while the controller module is imported: the previous
    # values come back in _restore_qt_stubs (a QObject left as ``object`` made
    # every later FavoritesService(...) of the session fail).
    qtcore = sys.modules["qgis.PyQt.QtCore"]
    _SAVED_QT_STUBS.update({name: getattr(qtcore, name) for name in ("pyqtSignal", "QObject") if hasattr(qtcore, name)})
    qtcore.pyqtSignal = MagicMock(side_effect=lambda *a, **kw: MagicMock())
    qtcore.QObject = object

    # Provide a FakeBaseController so we don't hit the QObject/ABCMeta metaclass
    # conflict that arises when QObject is a MagicMock.
    class FakeBaseController:
        def __init__(self, dockwidget, filter_service=None, signal_manager=None):
            self._dockwidget = dockwidget
            self._filter_service = filter_service
            self._signal_manager = signal_manager
            self._is_active = False

        @property
        def dockwidget(self):
            return self._dockwidget

        def setup(self): pass
        def teardown(self): pass

        def tr(self, text):
            return text

        def _show_success(self, *a, **kw): pass
        def _show_warning(self, *a, **kw): pass
        def _show_error(self, *a, **kw): pass

    base_mod = types.ModuleType("filter_mate.ui.controllers.base_controller")
    base_mod.__package__ = "filter_mate.ui.controllers"
    base_mod.BaseController = FakeBaseController
    base_mod.QObjectABCMeta = type
    sys.modules["filter_mate.ui.controllers.base_controller"] = base_mod

    # Also install it under the path favorites_controller will actually import
    # from. The controller uses `from .base_controller import BaseController`
    # AND `from ..styles.favorites_styles import ...`, so the shim needs a
    # parent ``ui`` package and a ``styles`` sibling for the second import to
    # resolve.
    shim_root = "_fm_test_ui_shim"
    if shim_root not in sys.modules:
        shim_root_mod = types.ModuleType(shim_root)
        shim_root_mod.__path__ = [str(_project_root / "ui")]
        shim_root_mod.__package__ = shim_root
        sys.modules[shim_root] = shim_root_mod

    shim_pkg_name = f"{shim_root}.controllers"
    if shim_pkg_name not in sys.modules:
        shim_pkg = types.ModuleType(shim_pkg_name)
        shim_pkg.__path__ = [str(_project_root / "ui" / "controllers")]
        shim_pkg.__package__ = shim_pkg_name
        sys.modules[shim_pkg_name] = shim_pkg
        sys.modules[f"{shim_pkg_name}.base_controller"] = base_mod

    styles_pkg_name = f"{shim_root}.styles"
    if styles_pkg_name not in sys.modules:
        styles_pkg = types.ModuleType(styles_pkg_name)
        styles_pkg.__path__ = [str(_project_root / "ui" / "styles")]
        styles_pkg.__package__ = styles_pkg_name
        sys.modules[styles_pkg_name] = styles_pkg

        styles_full = f"{styles_pkg_name}.favorites_styles"
        styles_spec = importlib.util.spec_from_file_location(
            styles_full,
            str(_project_root / "ui" / "styles" / "favorites_styles.py"),
        )
        styles_mod = importlib.util.module_from_spec(styles_spec)
        sys.modules[styles_full] = styles_mod
        styles_spec.loader.exec_module(styles_mod)

    # F16 phase 4: favorites_controller does ``from ...filtermate_core.domain.exceptions``.
    # The shim is two-level deep (``_fm_test_ui_shim.controllers.X``), so
    # three dots reaches above the shim root and fails. Add an inner ``ui``
    # layer so the loader can register the controller as
    # ``_fm_test_ui_shim.ui.controllers.favorites_controller`` and the
    # three-dot import resolves to ``_fm_test_ui_shim.filtermate_core.domain.exceptions``.
    inner_ui = f"{shim_root}.ui"
    if inner_ui not in sys.modules:
        ui_mod = types.ModuleType(inner_ui)
        ui_mod.__path__ = [str(_project_root / "ui")]
        ui_mod.__package__ = inner_ui
        sys.modules[inner_ui] = ui_mod
        # Re-register controllers + styles + base_controller stub under
        # the inner namespace so the new import path finds them.
        sys.modules[f"{inner_ui}.controllers"] = sys.modules[shim_pkg_name]
        sys.modules[f"{inner_ui}.controllers.base_controller"] = sys.modules[
            f"{shim_pkg_name}.base_controller"
        ]
        sys.modules[f"{inner_ui}.styles"] = sys.modules[styles_pkg_name]
        sys.modules[f"{inner_ui}.styles.favorites_styles"] = sys.modules[
            f"{styles_pkg_name}.favorites_styles"
        ]

    core_pkg_name = f"{shim_root}.core"
    if core_pkg_name not in sys.modules:
        core_pkg = types.ModuleType(core_pkg_name)
        core_pkg.__path__ = [str(_project_root / "core")]
        core_pkg.__package__ = core_pkg_name
        sys.modules[core_pkg_name] = core_pkg

        domain_pkg = types.ModuleType(f"{core_pkg_name}.domain")
        domain_pkg.__path__ = [str(_project_root / "core" / "domain")]
        domain_pkg.__package__ = f"{core_pkg_name}.domain"
        sys.modules[f"{core_pkg_name}.domain"] = domain_pkg

    # The exceptions the controller raises are those of the core, under the name its three dots lead to.
    sys.modules.setdefault(f"{shim_root}.filtermate_core.domain.exceptions",
                           importlib.import_module("filtermate_core.domain.exceptions"))

    # The spatial handler asks whether the current layer is read in tasks: these
    # fake layers are local (a web service is covered by test_favorites_spatial_handler).
    probe_name = f"{shim_root}.adapters.qgis.source_capability_probe"
    if probe_name not in sys.modules:
        probe_mod = types.ModuleType(probe_name)
        probe_mod.counts_cheaply = lambda layer: True
        sys.modules[probe_name] = probe_mod


# The stand-ins below are this file's only: see tests/unit/module_sandbox.py.
_SANDBOX = ModuleSandbox()
_SANDBOX.open()
_ensure_favorites_mocks()


def _load_favorites_controller():
    """Load favorites_controller.py inside the shim package.

    Three relative-import paths must resolve:
      - ``from .base_controller`` -> shim base_controller stub.
      - ``from ..styles.favorites_styles`` -> real styles file.
      - ``from ...filtermate_core.domain.exceptions`` -> real exceptions file.

    The third one needs three levels of parents, so we load the
    controller under ``_fm_test_ui_shim.ui.controllers.X`` rather than
    ``_fm_test_ui_shim.controllers.X``.
    """
    mod_name = "_fm_test_ui_shim.ui.controllers.favorites_controller"
    if mod_name in sys.modules:
        return sys.modules[mod_name]

    src = _project_root / "ui" / "controllers" / "favorites_controller.py"
    spec = importlib.util.spec_from_file_location(mod_name, str(src))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


favorites_controller = _load_favorites_controller()
_restore_qt_stubs()
FavoritesController = favorites_controller.FavoritesController

# F4 step 3 phase 2 (2026-04-28): tests that monkeypatch ``layer_signature_for``
# need a handle on the helpers module too — the function bodies that
# call it now live there, so patching the controller's binding alone
# is no longer enough.
favorites_spatial_helpers = sys.modules[
    "_fm_test_ui_shim.ui.controllers.favorites_spatial_helpers"
]
_SANDBOX.close()
_stand_ins_during_tests = _SANDBOX.fixture()


# ---------------------------------------------------------------------------
# _should_downgrade_single_selection — pure predicate
# ---------------------------------------------------------------------------

class TestShouldDowngradeSingleSelection:
    def test_downgrades_when_single_selection_has_no_source_feature(self):
        assert favorites_spatial_helpers.should_downgrade_single_selection(
            current_groupbox='single_selection',
            has_restored_features=False,
            picker_feature_valid=False,
            selected_feature_count=0,
        ) is True

    def test_no_downgrade_if_picker_has_valid_feature(self):
        assert favorites_spatial_helpers.should_downgrade_single_selection(
            current_groupbox='single_selection',
            has_restored_features=False,
            picker_feature_valid=True,
            selected_feature_count=0,
        ) is False

    def test_no_downgrade_if_restored_task_features_available(self):
        assert favorites_spatial_helpers.should_downgrade_single_selection(
            current_groupbox='single_selection',
            has_restored_features=True,
            picker_feature_valid=False,
            selected_feature_count=0,
        ) is False

    def test_no_downgrade_if_layer_has_selected_features(self):
        assert favorites_spatial_helpers.should_downgrade_single_selection(
            current_groupbox='single_selection',
            has_restored_features=False,
            picker_feature_valid=False,
            selected_feature_count=3,
        ) is False

    def test_no_downgrade_in_multiple_selection_mode(self):
        assert favorites_spatial_helpers.should_downgrade_single_selection(
            current_groupbox='multiple_selection',
            has_restored_features=False,
            picker_feature_valid=False,
            selected_feature_count=0,
        ) is False

    def test_no_downgrade_in_custom_selection_mode(self):
        assert favorites_spatial_helpers.should_downgrade_single_selection(
            current_groupbox='custom_selection',
            has_restored_features=False,
            picker_feature_valid=False,
            selected_feature_count=0,
        ) is False

    def test_no_downgrade_when_groupbox_unset(self):
        assert favorites_spatial_helpers.should_downgrade_single_selection(
            current_groupbox=None,
            has_restored_features=False,
            picker_feature_valid=False,
            selected_feature_count=0,
        ) is False


# ---------------------------------------------------------------------------
# _ensure_applicable_groupbox_for_favorite — MagicMock dockwidget
# ---------------------------------------------------------------------------

def _make_controller_with_dw(**dw_attrs):
    """Build a FavoritesController wired to a MagicMock dockwidget.

    Bypasses __init__ (which wires services) — we only need `self.dockwidget`
    resolved correctly for the helper under test.
    """
    ctrl = FavoritesController.__new__(FavoritesController)
    dw = MagicMock()
    for attr, value in dw_attrs.items():
        setattr(dw, attr, value)
    ctrl._dockwidget = dw
    return ctrl, dw


def _make_favorite(name="fav"):
    fav = MagicMock()
    fav.name = name
    return fav


class TestEnsureApplicableGroupboxForFavorite:
    def test_noop_when_widgets_not_initialized(self):
        ctrl, dw = _make_controller_with_dw(
            widgets_initialized=False,
            current_exploring_groupbox='single_selection',
        )
        ctrl._spatial.ensure_applicable_groupbox_for_favorite(_make_favorite())
        dw._restore_groupbox_ui_state.assert_not_called()

    def test_downgrades_when_single_selection_has_no_feature(self):
        # No restored features, picker returns None, no layer selection
        picker = MagicMock()
        picker.feature.return_value = None
        widgets = {
            "EXPLORING": {
                "SINGLE_SELECTION_FEATURES": {"WIDGET": picker},
            }
        }
        layer = MagicMock()
        layer.selectedFeatureCount.return_value = 0

        ctrl, dw = _make_controller_with_dw(
            widgets_initialized=True,
            current_exploring_groupbox='single_selection',
            _restored_task_features=None,
            widgets=widgets,
            current_layer=layer,
        )
        ctrl._spatial.ensure_applicable_groupbox_for_favorite(_make_favorite())
        dw._restore_groupbox_ui_state.assert_called_once_with('custom_selection')

    def test_no_downgrade_when_picker_has_valid_feature(self):
        picker_feat = MagicMock()
        picker_feat.isValid.return_value = True
        picker = MagicMock()
        picker.feature.return_value = picker_feat
        widgets = {
            "EXPLORING": {
                "SINGLE_SELECTION_FEATURES": {"WIDGET": picker},
            }
        }
        layer = MagicMock()
        layer.selectedFeatureCount.return_value = 0

        ctrl, dw = _make_controller_with_dw(
            widgets_initialized=True,
            current_exploring_groupbox='single_selection',
            _restored_task_features=None,
            widgets=widgets,
            current_layer=layer,
        )
        ctrl._spatial.ensure_applicable_groupbox_for_favorite(_make_favorite())
        dw._restore_groupbox_ui_state.assert_not_called()

    def test_no_downgrade_when_restored_task_features_present(self):
        picker = MagicMock()
        picker.feature.return_value = None
        widgets = {
            "EXPLORING": {
                "SINGLE_SELECTION_FEATURES": {"WIDGET": picker},
            }
        }
        layer = MagicMock()
        layer.selectedFeatureCount.return_value = 0

        ctrl, dw = _make_controller_with_dw(
            widgets_initialized=True,
            current_exploring_groupbox='single_selection',
            _restored_task_features=[MagicMock()],
            widgets=widgets,
            current_layer=layer,
        )
        ctrl._spatial.ensure_applicable_groupbox_for_favorite(_make_favorite())
        dw._restore_groupbox_ui_state.assert_not_called()

    def test_no_downgrade_when_layer_has_selection(self):
        picker = MagicMock()
        picker.feature.return_value = None
        widgets = {
            "EXPLORING": {
                "SINGLE_SELECTION_FEATURES": {"WIDGET": picker},
            }
        }
        layer = MagicMock()
        layer.selectedFeatureCount.return_value = 5

        ctrl, dw = _make_controller_with_dw(
            widgets_initialized=True,
            current_exploring_groupbox='single_selection',
            _restored_task_features=None,
            widgets=widgets,
            current_layer=layer,
        )
        ctrl._spatial.ensure_applicable_groupbox_for_favorite(_make_favorite())
        dw._restore_groupbox_ui_state.assert_not_called()

    def test_no_downgrade_in_non_single_selection_mode(self):
        ctrl, dw = _make_controller_with_dw(
            widgets_initialized=True,
            current_exploring_groupbox='custom_selection',
            _restored_task_features=None,
            widgets={},
            current_layer=None,
        )
        ctrl._spatial.ensure_applicable_groupbox_for_favorite(_make_favorite())
        dw._restore_groupbox_ui_state.assert_not_called()

    def test_tolerates_runtime_error_on_selected_feature_count(self):
        picker = MagicMock()
        picker.feature.return_value = None
        widgets = {
            "EXPLORING": {
                "SINGLE_SELECTION_FEATURES": {"WIDGET": picker},
            }
        }
        layer = MagicMock()
        layer.selectedFeatureCount.side_effect = RuntimeError("C++ object deleted")

        ctrl, dw = _make_controller_with_dw(
            widgets_initialized=True,
            current_exploring_groupbox='single_selection',
            _restored_task_features=None,
            widgets=widgets,
            current_layer=layer,
        )
        # Should still decide to downgrade (no selection detected because the
        # call raised, which we interpret as 0 selected features).
        ctrl._spatial.ensure_applicable_groupbox_for_favorite(_make_favorite())
        dw._restore_groupbox_ui_state.assert_called_once_with('custom_selection')


# ---------------------------------------------------------------------------
# _favorite_matches_current_layer — cross-layer apply guard
# ---------------------------------------------------------------------------

def _make_layer(layer_id="layer-A", name="Foo"):
    layer = MagicMock()
    layer.id.return_value = layer_id
    layer.name.return_value = name
    return layer


class TestFavoriteMatchesCurrentLayer:
    def test_returns_false_when_current_layer_is_none(self):
        ctrl, _ = _make_controller_with_dw()
        fav = MagicMock()
        fav.layer_id = "layer-A"
        assert favorites_spatial_helpers.favorite_matches_current_layer(fav, None) is False

    def test_matches_by_signature_when_available(self, monkeypatch):
        ctrl, _ = _make_controller_with_dw()
        layer = _make_layer(layer_id="local-uuid-B", name="Renamed")

        # F4.2 (2026-04-28): favorite_matches_current_layer lives in
        # favorites_spatial_helpers and calls layer_signature_for from
        # that module's namespace — patch the helpers binding, not the
        # controller (which no longer re-exports it).
        monkeypatch.setattr(
            favorites_spatial_helpers,
            "layer_signature_for",
            lambda layer: "postgres::public.points",
        )

        fav = MagicMock()
        fav.spatial_config = {"source_layer_signature": "postgres::public.points"}
        fav.layer_id = "original-uuid-A"  # stale UUID, signature wins
        fav.layer_name = "Points de demande"
        assert favorites_spatial_helpers.favorite_matches_current_layer(fav, layer) is True

    def test_matches_by_layer_id_when_no_signature(self):
        ctrl, _ = _make_controller_with_dw()
        layer = _make_layer(layer_id="layer-A", name="Foo")
        fav = MagicMock()
        fav.spatial_config = None
        fav.layer_id = "layer-A"
        fav.layer_name = "Bar"
        assert favorites_spatial_helpers.favorite_matches_current_layer(fav, layer) is True

    def test_matches_by_layer_name_as_last_resort(self):
        ctrl, _ = _make_controller_with_dw()
        layer = _make_layer(layer_id="local-uuid", name="MyLayer")
        fav = MagicMock()
        fav.spatial_config = {}
        fav.layer_id = None
        fav.layer_name = "MyLayer"
        assert favorites_spatial_helpers.favorite_matches_current_layer(fav, layer) is True

    def test_rejects_cross_layer_apply(self, monkeypatch):
        """Different layer_id, different name, different signature -> reject."""
        ctrl, _ = _make_controller_with_dw()
        layer = _make_layer(layer_id="layer-Z", name="OtherLayer")

        # F4.2: see TestFavoriteMatchesCurrentLayer above for the why.
        monkeypatch.setattr(
            favorites_spatial_helpers,
            "layer_signature_for",
            lambda layer: "ogr::other",
        )

        fav = MagicMock()
        fav.spatial_config = {"source_layer_signature": "postgres::public.points"}
        fav.layer_id = "layer-A"
        fav.layer_name = "MyLayer"
        assert favorites_spatial_helpers.favorite_matches_current_layer(fav, layer) is False

    def test_tolerates_runtime_error_on_layer_id(self):
        """A deleted QGIS layer raises on .id()/.name() — must not crash."""
        ctrl, _ = _make_controller_with_dw()
        layer = MagicMock()
        layer.id.side_effect = RuntimeError("C++ object deleted")
        layer.name.side_effect = RuntimeError("C++ object deleted")
        fav = MagicMock()
        fav.spatial_config = None
        fav.layer_id = "layer-A"
        fav.layer_name = "Foo"
        # No match possible, but the predicate should return False gracefully
        assert favorites_spatial_helpers.favorite_matches_current_layer(fav, layer) is False


# ---------------------------------------------------------------------------
# Geometric predicate capture/restore — 2026-04-23 regression
# ---------------------------------------------------------------------------
#
# The favorites controller used to read/write ``PROJECT_LAYERS[id]['filtering']
# ['predicates']`` as a dict — a key that nothing in the code actually writes.
# Favorites therefore lost their predicate configuration on save, and after
# project reopen the filter task ran with ``has_geometric_predicates=False``
# while the combobox still showed ``['Intersect']`` (persisted by QGIS at the
# project level). The tests below pin the capture → serialize → restore
# round-trip against the canonical keys.


def _make_dockwidget_for_predicate_capture(combobox_items, button_checked):
    dw = MagicMock()

    combo = MagicMock()
    combo.checkedItems.return_value = list(combobox_items)
    dw.comboBox_filtering_geometric_predicates = combo

    btn = MagicMock()
    btn.isChecked.return_value = button_checked
    dw.pushButton_checkable_filtering_geometric_predicates = btn

    # Keep _capture_spatial_config from branching into feature / groupbox /
    # custom-expression capture paths we don't care about for this test.
    dw.current_exploring_groupbox = None
    dw.get_current_features.return_value = ([], None)
    dw.widgets = {"EXPLORING": {"CUSTOM_SELECTION_EXPRESSION": {"WIDGET": None}}}
    dw.PROJECT_LAYERS = {}
    dw.current_layer = None

    spinbox = MagicMock()
    spinbox.value.return_value = 0.0
    dw.mQgsDoubleSpinBox_filtering_buffer_value = spinbox

    return dw, combo, btn


class TestCapturePredicates:
    """_capture_spatial_config must write the canonical keys from live widgets."""

    def test_captures_predicates_list_and_flag_from_widgets(self):
        ctrl = FavoritesController.__new__(FavoritesController)
        dw, _, _ = _make_dockwidget_for_predicate_capture(
            combobox_items=['Intersect'], button_checked=True
        )
        ctrl._dockwidget = dw

        config = ctrl._spatial.capture_spatial_config()

        assert config is not None
        assert config['geometric_predicates'] == ['Intersect']
        assert config['has_geometric_predicates'] is True
        # Legacy bogus key must not be written anymore.
        assert 'predicates' not in config

    def test_returns_none_when_no_predicates_and_no_other_state(self):
        ctrl = FavoritesController.__new__(FavoritesController)
        dw, _, _ = _make_dockwidget_for_predicate_capture(
            combobox_items=[], button_checked=False
        )
        ctrl._dockwidget = dw

        # Nothing to capture → None so _create_favorite's guard still fires.
        assert ctrl._spatial.capture_spatial_config() is None

    def test_captures_multiple_predicates(self):
        ctrl = FavoritesController.__new__(FavoritesController)
        dw, _, _ = _make_dockwidget_for_predicate_capture(
            combobox_items=['Intersect', 'Contain', 'Are within'],
            button_checked=True,
        )
        ctrl._dockwidget = dw

        config = ctrl._spatial.capture_spatial_config()
        assert config['geometric_predicates'] == ['Intersect', 'Contain', 'Are within']
        assert config['has_geometric_predicates'] is True

    def test_falls_back_to_project_layers_when_widget_missing(self):
        """Headless contexts (no dockwidget widgets) must still read stored state."""
        ctrl = FavoritesController.__new__(FavoritesController)
        dw = MagicMock(spec=[
            'PROJECT_LAYERS', 'current_layer', 'widgets',
            'current_exploring_groupbox', 'get_current_features',
            'mQgsDoubleSpinBox_filtering_buffer_value',
        ])
        # Simulate absent attributes — getattr returns None through spec.
        current_layer = MagicMock()
        current_layer.id.return_value = 'layer-xyz'
        dw.PROJECT_LAYERS = {
            'layer-xyz': {
                'filtering': {
                    'has_geometric_predicates': True,
                    'geometric_predicates': ['Intersect'],
                }
            }
        }
        dw.current_layer = current_layer
        dw.current_exploring_groupbox = None
        dw.get_current_features.return_value = ([], None)
        dw.widgets = {"EXPLORING": {"CUSTOM_SELECTION_EXPRESSION": {"WIDGET": None}}}
        spinbox = MagicMock()
        spinbox.value.return_value = 0.0
        dw.mQgsDoubleSpinBox_filtering_buffer_value = spinbox
        ctrl._dockwidget = dw

        config = ctrl._spatial.capture_spatial_config()
        assert config is not None
        assert config['geometric_predicates'] == ['Intersect']
        assert config['has_geometric_predicates'] is True


def _make_dockwidget_for_predicate_restore(layer_props=None):
    """Build a dockwidget wired for _restore_filtering_ui_from_favorite.

    Only the widgets the restore path actually touches are populated so the
    test's assertions stay focused on the predicate flow. We bypass the
    ``QgsProject.instance().mapLayers()`` scan by leaving remote_layers empty.
    """
    dw = MagicMock()
    dw.widgets_initialized = True

    combo = MagicMock()
    dw.comboBox_filtering_geometric_predicates = combo

    btn = MagicMock()
    dw.pushButton_checkable_filtering_geometric_predicates = btn

    layers_btn = MagicMock()
    dw.pushButton_checkable_filtering_layers_to_filter = layers_btn

    buffer_btn = MagicMock()
    dw.pushButton_checkable_filtering_buffer_value = buffer_btn

    # widgets dict keeps the LAYERS_TO_FILTER lookup harmless.
    dw.widgets = {"FILTERING": {"LAYERS_TO_FILTER": {"WIDGET": None}}}

    current_layer = MagicMock()
    current_layer.id.return_value = 'source-layer'
    dw.current_layer = current_layer

    dw.PROJECT_LAYERS = {'source-layer': layer_props if layer_props is not None else {}}

    return dw, combo, btn


class TestRestorePredicates:
    """_restore_filtering_ui_from_favorite must tick both widgets and persist
    the canonical keys in PROJECT_LAYERS so task_builder sees a consistent state."""

    def test_restores_new_format_canonical_keys(self):
        ctrl = FavoritesController.__new__(FavoritesController)
        layer_props = {}
        dw, combo, btn = _make_dockwidget_for_predicate_restore(layer_props)
        ctrl._dockwidget = dw

        fav = MagicMock()
        fav.name = "WithPred"
        fav.spatial_config = {
            'has_geometric_predicates': True,
            'geometric_predicates': ['Intersect'],
        }
        fav.remote_layers = {}

        ctrl._spatial.restore_filtering_ui_from_favorite(fav)

        combo.setCheckedItems.assert_called_once_with(['Intersect'])
        btn.setChecked.assert_called_once_with(True)
        assert layer_props['filtering']['has_geometric_predicates'] is True
        assert layer_props['filtering']['geometric_predicates'] == ['Intersect']

    def test_restores_legacy_predicates_dict(self):
        """Old favorites stored a dict under ``predicates`` — still supported."""
        ctrl = FavoritesController.__new__(FavoritesController)
        layer_props = {}
        dw, combo, btn = _make_dockwidget_for_predicate_restore(layer_props)
        ctrl._dockwidget = dw

        fav = MagicMock()
        fav.name = "Legacy"
        fav.spatial_config = {'predicates': {'Intersect': True, 'Contain': True}}
        fav.remote_layers = {}

        ctrl._spatial.restore_filtering_ui_from_favorite(fav)

        # Dict keys become the predicate list; order not guaranteed but contents are.
        args, _ = combo.setCheckedItems.call_args
        assert set(args[0]) == {'Intersect', 'Contain'}
        btn.setChecked.assert_called_once_with(True)
        assert layer_props['filtering']['has_geometric_predicates'] is True
        assert set(layer_props['filtering']['geometric_predicates']) == {'Intersect', 'Contain'}

    def test_restore_preserves_live_widgets_when_keys_absent(self):
        """FIX 2026-04-27: when the favorite carries no predicate info at all,
        restore must NOT push setCheckedItems([]) / setChecked(False) — that
        used to wipe the user's manual selection on every legacy-favorite apply.
        """
        ctrl = FavoritesController.__new__(FavoritesController)
        layer_props = {
            'filtering': {
                # User had Intersect ticked manually before applying the favorite.
                'has_geometric_predicates': True,
                'geometric_predicates': ['Intersect'],
            }
        }
        dw, combo, btn = _make_dockwidget_for_predicate_restore(layer_props)
        ctrl._dockwidget = dw

        fav = MagicMock()
        fav.name = "NoPred"
        fav.spatial_config = {}  # capture skipped predicates
        fav.remote_layers = {}

        ctrl._spatial.restore_filtering_ui_from_favorite(fav)

        combo.setCheckedItems.assert_not_called()
        btn.setChecked.assert_not_called()
        # PROJECT_LAYERS predicate state must also stay untouched.
        assert layer_props['filtering']['has_geometric_predicates'] is True
        assert layer_props['filtering']['geometric_predicates'] == ['Intersect']

    def test_restore_explicit_empty_list_clears_widgets(self):
        """When the favorite explicitly stores ``geometric_predicates: []``
        (not just missing), the widgets ARE cleared — that's a deliberate
        capture, not a legacy gap."""
        ctrl = FavoritesController.__new__(FavoritesController)
        layer_props = {
            'filtering': {
                'has_geometric_predicates': True,
                'geometric_predicates': ['Intersect'],
            }
        }
        dw, combo, btn = _make_dockwidget_for_predicate_restore(layer_props)
        ctrl._dockwidget = dw

        fav = MagicMock()
        fav.name = "ExplicitEmpty"
        fav.spatial_config = {
            'has_geometric_predicates': False,
            'geometric_predicates': [],
        }
        fav.remote_layers = {}

        ctrl._spatial.restore_filtering_ui_from_favorite(fav)

        combo.setCheckedItems.assert_called_once_with([])
        btn.setChecked.assert_called_once_with(False)
        assert layer_props['filtering']['has_geometric_predicates'] is False
        assert layer_props['filtering']['geometric_predicates'] == []


class TestBackfillLegacyPredicateDefault:
    """_backfill_legacy_predicate_default heals favorites saved before the
    predicate-capture fix: spatial_config has neither geometric_predicates
    nor has_geometric_predicates, but remote_layers is non-empty."""

    def _make_ctrl(self, manager=None):
        ctrl = FavoritesController.__new__(FavoritesController)
        ctrl._dockwidget = MagicMock()
        ctrl._favorites_service = manager
        return ctrl

    def test_backfills_when_predicate_info_missing_and_remote_layers_present(self):
        manager = MagicMock()
        manager.update_favorite.return_value = True
        ctrl = self._make_ctrl(manager=manager)

        fav = MagicMock()
        fav.id = "fav-1"
        fav.name = "testy"
        fav.spatial_config = {
            'exploring_groupbox': 'single_selection',
            'task_feature_ids': [66],
        }
        fav.remote_layers = {
            'postgres::infra.cables': {'expression': '... ST_Intersects ...'}
        }

        assert ctrl._spatial.backfill_legacy_predicate_default(fav) is True
        assert fav.spatial_config['geometric_predicates'] == ['Intersect']
        assert fav.spatial_config['has_geometric_predicates'] is True
        manager.update_favorite.assert_called_once()
        kwargs = manager.update_favorite.call_args.kwargs
        assert kwargs['spatial_config']['geometric_predicates'] == ['Intersect']
        assert kwargs['bump_updated_at'] is False

    def test_skip_when_predicates_already_present(self):
        manager = MagicMock()
        ctrl = self._make_ctrl(manager=manager)

        fav = MagicMock()
        fav.id = "fav-2"
        fav.spatial_config = {'geometric_predicates': ['Contain']}
        fav.remote_layers = {'a': {}}

        assert ctrl._spatial.backfill_legacy_predicate_default(fav) is False
        manager.update_favorite.assert_not_called()
        # Existing predicate must be untouched.
        assert fav.spatial_config['geometric_predicates'] == ['Contain']

    def test_skip_when_only_flag_present(self):
        """Even just the ``has_geometric_predicates`` key is enough signal
        that the favorite went through the post-fix capture pipeline."""
        manager = MagicMock()
        ctrl = self._make_ctrl(manager=manager)

        fav = MagicMock()
        fav.id = "fav-3"
        fav.spatial_config = {'has_geometric_predicates': False}
        fav.remote_layers = {'a': {}}

        assert ctrl._spatial.backfill_legacy_predicate_default(fav) is False
        manager.update_favorite.assert_not_called()

    def test_skip_when_no_remote_layers(self):
        """Source-only favorites don't need predicates — no remote filtering
        means the predicate combobox is irrelevant."""
        manager = MagicMock()
        ctrl = self._make_ctrl(manager=manager)

        fav = MagicMock()
        fav.id = "fav-4"
        fav.spatial_config = {}
        fav.remote_layers = None

        assert ctrl._spatial.backfill_legacy_predicate_default(fav) is False
        manager.update_favorite.assert_not_called()
        assert 'geometric_predicates' not in fav.spatial_config

    def test_inmemory_patch_persists_when_manager_unavailable(self):
        """No favorites_manager → still patch the in-memory model so the
        current apply call works; a future load will retry the heal."""
        ctrl = self._make_ctrl(manager=None)

        fav = MagicMock()
        fav.id = "fav-5"
        fav.spatial_config = None
        fav.remote_layers = {'a': {}}

        assert ctrl._spatial.backfill_legacy_predicate_default(fav) is True
        assert fav.spatial_config['geometric_predicates'] == ['Intersect']
        assert fav.spatial_config['has_geometric_predicates'] is True


class TestDirectSubsetApply:
    """Favorites push saved subsets directly to the resolved layers.

    Validates the 2026-04-27 rewrite: ``_apply_favorite_subsets_directly``
    must (a) resolve the source layer via signature/UUID/name and apply
    ``favorite.expression`` on it, (b) resolve each ``remote_layers``
    entry and apply its ``expression``, (c) tolerate missing layers
    without aborting, (d) push everything via ``safe_set_subset_string``.
    """

    @staticmethod
    def _make_layer(name, signature, layer_id):
        layer = MagicMock()
        layer.name.return_value = name
        layer.id.return_value = layer_id
        return layer

    @staticmethod
    def _stub_qgis_project(layers_by_id):
        """Install a QgsProject.instance() stub returning ``layers_by_id``."""
        project = MagicMock()
        project.mapLayers.return_value = layers_by_id
        project.mapLayer.side_effect = lambda lid: layers_by_id.get(lid)
        sys.modules["qgis.core"].QgsProject = MagicMock()
        sys.modules["qgis.core"].QgsProject.instance.return_value = project
        return project

    def _patch_safe_set_subset_string(self, monkeypatch, sink):
        """Patch the safe_set_subset_string used by the controller so we can
        assert each (layer_name, subset) pair the apply pushed.

        The handler imports ``...infrastructure.database.sql_utils`` relatively, which in this
        test shim is ``_fm_test_ui_shim.infrastructure.database.sql_utils``: register a stub there
        (the real module would pull the whole infrastructure layer).
        """
        def _record(layer, subset):
            sink.append((layer.name(), subset))
            return True

        shim = "_fm_test_ui_shim.infrastructure"
        stub = types.ModuleType(f"{shim}.database.sql_utils")
        stub.safe_set_subset_string = _record
        for name in (shim, f"{shim}.database"):
            package = types.ModuleType(name)
            package.__path__ = []
            monkeypatch.setitem(sys.modules, name, package)
        monkeypatch.setitem(sys.modules, stub.__name__, stub)
        return _record

    def test_pushes_source_and_target_subsets(self, monkeypatch):
        zone_pop = self._make_layer("Zones POP", "postgres::infra.zone_pop", "zonepop-id")
        cables = self._make_layer("Cables", "postgres::infra.cables", "cables-id")
        demand = self._make_layer("Points de demande", "postgres::infra.demand_points", "demand-id")

        layers_by_id = {
            zone_pop.id(): zone_pop,
            cables.id(): cables,
            demand.id(): demand,
        }
        self._stub_qgis_project(layers_by_id)

        # F4.1: layer_signature_for is now a module-level function imported
        # into favorites_controller; patch the binding in the controller module.
        monkeypatch.setattr(
            favorites_spatial_helpers, "layer_signature_for",
            lambda layer: {
                zone_pop: "postgres::infra.zone_pop",
                cables: "postgres::infra.cables",
                demand: "postgres::infra.demand_points",
            }.get(layer, "unknown::?")
        )

        applied = []
        self._patch_safe_set_subset_string(monkeypatch, applied)

        ctrl = FavoritesController.__new__(FavoritesController)
        ctrl._dockwidget = MagicMock()
        ctrl._favorites_service = None

        fav = MagicMock()
        fav.name = "testy"
        fav.layer_id = None
        fav.layer_name = "Zones POP"
        fav.expression = "\"zone_pop\".\"id\" IN ('943b')"
        fav.spatial_config = {'source_layer_signature': 'postgres::infra.zone_pop'}
        fav.remote_layers = {
            'postgres::infra.cables': {
                'expression': 'EXISTS (SELECT 1 FROM zone_pop AS __source WHERE ST_Intersects(...))',
                'layer_signature': 'postgres::infra.cables',
                'display_name': 'Cables',
            },
            'postgres::infra.demand_points': {
                'expression': 'EXISTS (SELECT 1 FROM zone_pop AS __source WHERE ST_Intersects(demand))',
                'layer_signature': 'postgres::infra.demand_points',
                'display_name': 'Points de demande',
            },
        }

        assert ctrl._spatial.apply_favorite_subsets_directly(fav) is True

        names_to_subsets = dict(applied)
        # Source layer received the favorite expression
        assert names_to_subsets["Zones POP"] == "\"zone_pop\".\"id\" IN ('943b')"
        # Both remote layers received their EXISTS subsets
        assert "EXISTS" in names_to_subsets["Cables"]
        assert "EXISTS" in names_to_subsets["Points de demande"]

    def _record_zoom(self, monkeypatch):
        """Stub adapters.auto_zoom (imported by the apply at call time) and record the zoom."""
        calls = {}
        stub = types.ModuleType("_fm_test_ui_shim.adapters.auto_zoom")

        def zoom_layers_for_filter(source, targets=(), source_filtered=True):
            calls["for_filter"] = (source, list(targets), source_filtered)
            return ["zoom-layers"]

        stub.zoom_layers_for_filter = zoom_layers_for_filter
        stub.bump_subset_change_token = lambda: 7
        stub.auto_zoom_to_filtered = lambda layers, *a, **k: calls.setdefault("zoomed", layers)
        if "_fm_test_ui_shim.adapters" not in sys.modules:
            package = types.ModuleType("_fm_test_ui_shim.adapters")
            package.__path__ = []
            monkeypatch.setitem(sys.modules, package.__name__, package)
        monkeypatch.setitem(sys.modules, stub.__name__, stub)
        return calls

    def _two_target_favorite(self, monkeypatch, expression):
        zone_pop = self._make_layer("Zones POP", "postgres::infra.zone_pop", "zonepop-id")
        cables = self._make_layer("Cables", "postgres::infra.cables", "cables-id")
        demand = self._make_layer("Points de demande", "postgres::infra.demand_points", "demand-id")
        self._stub_qgis_project({zone_pop.id(): zone_pop, cables.id(): cables, demand.id(): demand})
        signatures = {zone_pop: "postgres::infra.zone_pop", cables: "postgres::infra.cables",
                      demand: "postgres::infra.demand_points"}
        monkeypatch.setattr(favorites_spatial_helpers, "layer_signature_for",
                            lambda layer: signatures.get(layer, "unknown::?"))
        self._patch_safe_set_subset_string(monkeypatch, [])
        ctrl = FavoritesController.__new__(FavoritesController)
        ctrl._dockwidget = MagicMock()
        ctrl._favorites_service = None
        fav = MagicMock()
        fav.name = "zoomy"
        fav.layer_id = None
        fav.layer_name = "Zones POP"
        fav.expression = expression
        fav.spatial_config = {'source_layer_signature': 'postgres::infra.zone_pop'}
        fav.remote_layers = {
            sig: {'expression': 'EXISTS (...)', 'layer_signature': sig}
            for sig in ('postgres::infra.cables', 'postgres::infra.demand_points')
        }
        return ctrl, fav, zone_pop, cables, demand

    def test_replay_zooms_to_the_filtered_source_layer(self, monkeypatch):
        """2026-11-24: the map goes to the source of the favorite, not to the union with its targets."""
        calls = self._record_zoom(monkeypatch)
        ctrl, fav, zone_pop, cables, demand = self._two_target_favorite(monkeypatch, "\"id\" = 1")
        assert ctrl._spatial.apply_favorite_subsets_directly(fav) is True
        assert calls["for_filter"] == (zone_pop, [cables, demand], True)
        assert calls["zoomed"] == ["zoom-layers"]

    def test_replay_without_source_expression_zooms_to_the_targets(self, monkeypatch):
        """A favorite that filters only its targets: its source is unfiltered, the map goes to the targets."""
        calls = self._record_zoom(monkeypatch)
        ctrl, fav, zone_pop, cables, demand = self._two_target_favorite(monkeypatch, "  ")
        assert ctrl._spatial.apply_favorite_subsets_directly(fav) is True
        assert calls["for_filter"] == (zone_pop, [cables, demand], False)

    def test_unresolvable_target_does_not_abort(self, monkeypatch):
        """A target layer that's no longer in the project is logged-skipped;
        other applies still go through and the call still reports success."""
        zone_pop = self._make_layer("Zones POP", "postgres::infra.zone_pop", "zonepop-id")
        cables = self._make_layer("Cables", "postgres::infra.cables", "cables-id")
        layers_by_id = {zone_pop.id(): zone_pop, cables.id(): cables}
        self._stub_qgis_project(layers_by_id)

        monkeypatch.setattr(
            favorites_spatial_helpers, "layer_signature_for",
            lambda layer: {
                zone_pop: "postgres::infra.zone_pop",
                cables: "postgres::infra.cables",
            }.get(layer, "unknown::?")
        )

        applied = []
        self._patch_safe_set_subset_string(monkeypatch, applied)

        ctrl = FavoritesController.__new__(FavoritesController)
        ctrl._dockwidget = MagicMock()
        ctrl._favorites_service = None

        fav = MagicMock()
        fav.name = "partial"
        fav.layer_id = "zonepop-id"
        fav.layer_name = "Zones POP"
        fav.expression = "\"id\" = 1"
        fav.spatial_config = {'source_layer_signature': 'postgres::infra.zone_pop'}
        fav.remote_layers = {
            'postgres::infra.cables': {
                'expression': 'EXISTS (SELECT 1 FROM ... AS __source ...)',
                'layer_signature': 'postgres::infra.cables',
            },
            'postgres::infra.removed_table': {
                'expression': 'EXISTS (...)',
                'layer_signature': 'postgres::infra.removed_table',
                'display_name': 'Removed',
            },
        }

        assert ctrl._spatial.apply_favorite_subsets_directly(fav) is True
        names_to_subsets = dict(applied)
        # Resolved layers got their subsets…
        assert names_to_subsets["Zones POP"] == "\"id\" = 1"
        assert "EXISTS" in names_to_subsets["Cables"]
        # …unresolvable entry never reached the sink.
        assert "Removed" not in names_to_subsets

    def test_returns_false_when_nothing_resolves(self, monkeypatch):
        """If neither source nor any target can be resolved, the apply
        is a no-op and reports failure (so the caller can warn)."""
        self._stub_qgis_project({})
        monkeypatch.setattr(
            favorites_spatial_helpers, "layer_signature_for",
            lambda layer: "ghost::?"
        )
        applied = []
        self._patch_safe_set_subset_string(monkeypatch, applied)

        ctrl = FavoritesController.__new__(FavoritesController)
        ctrl._dockwidget = MagicMock()
        ctrl._favorites_service = None

        # Stub _show_warning so the no-resolve path doesn't hit feedback module
        ctrl._show_warning = MagicMock()
        ctrl.tr = lambda s: s

        fav = MagicMock()
        fav.name = "ghost"
        fav.layer_id = "missing-id"
        fav.layer_name = "Missing"
        fav.expression = ""
        fav.spatial_config = {}
        fav.remote_layers = {}

        assert ctrl._spatial.apply_favorite_subsets_directly(fav) is False
        assert applied == []
        ctrl._show_warning.assert_called_once()


class TestExactFilteredFeatureCount:
    """``_exact_filtered_feature_count`` must iterate the filtered cursor
    instead of trusting ``layer.featureCount()`` (PG returns ``pg_class.
    reltuples`` estimates that collapse to 1 for complex EXISTS subsets).
    """

    def test_returns_zero_for_none_layer(self):
        assert favorites_controller.exact_filtered_feature_count(None) == 0

    def test_returns_zero_for_invalid_layer(self):
        layer = MagicMock()
        layer.isValid.return_value = False
        assert favorites_controller.exact_filtered_feature_count(layer) == 0

    def test_counts_via_iteration(self, monkeypatch):
        """Iterating the filtered cursor must drive the count, not the
        featureCount() estimate."""
        sys.modules["qgis.core"].QgsFeatureRequest = MagicMock(return_value=MagicMock())

        layer = MagicMock()
        layer.isValid.return_value = True
        layer.getFeatures.return_value = iter([MagicMock() for _ in range(7)])
        # Stale estimate the helper must NOT trust.
        layer.featureCount.return_value = 1

        assert favorites_controller.exact_filtered_feature_count(layer) == 7

    def test_falls_back_to_featurecount_on_iteration_failure(self):
        """If the iteration path raises (provider quirk, headless test
        context, …), the helper must return ``layer.featureCount()``
        instead of crashing the favorite save."""
        sys.modules["qgis.core"].QgsFeatureRequest = MagicMock(return_value=MagicMock())

        layer = MagicMock()
        layer.isValid.return_value = True
        layer.getFeatures.side_effect = RuntimeError("provider lost connection")
        layer.featureCount.return_value = 42

        assert favorites_controller.exact_filtered_feature_count(layer) == 42


class TestCaptureRestoreRoundTrip:
    """End-to-end: capture → spatial_config → restore must keep the state."""

    def test_round_trip_single_predicate(self):
        # Capture
        ctrl_cap = FavoritesController.__new__(FavoritesController)
        dw_cap, _, _ = _make_dockwidget_for_predicate_capture(
            combobox_items=['Intersect'], button_checked=True
        )
        ctrl_cap._dockwidget = dw_cap
        captured = ctrl_cap._spatial.capture_spatial_config()
        assert captured is not None

        # Restore from the captured config
        ctrl_res = FavoritesController.__new__(FavoritesController)
        layer_props = {}
        dw_res, combo, btn = _make_dockwidget_for_predicate_restore(layer_props)
        ctrl_res._dockwidget = dw_res

        fav = MagicMock()
        fav.name = "RT"
        fav.spatial_config = captured
        fav.remote_layers = {}

        ctrl_res._spatial.restore_filtering_ui_from_favorite(fav)

        combo.setCheckedItems.assert_called_once_with(['Intersect'])
        btn.setChecked.assert_called_once_with(True)
        assert layer_props['filtering']['has_geometric_predicates'] is True
        assert layer_props['filtering']['geometric_predicates'] == ['Intersect']


# ---------------------------------------------------------------------------
# A4 (audit 2026-04-29): FavoritesNotInitialized must be caught and surfaced
# as a warning. The early ``if not self._favorites_service`` guard only
# covers the "slot is None" case; the service can raise even when set.
# ---------------------------------------------------------------------------


class TestApplyFavoriteCatchesNotInitialized:
    def _make_controller(self, manager_mock):
        ctrl = FavoritesController.__new__(FavoritesController)
        ctrl._favorites_service = manager_mock
        ctrl._show_warning = MagicMock()
        ctrl._show_error = MagicMock()
        ctrl.tr = lambda s: s
        ctrl.favorite_applied = MagicMock()
        ctrl.favorites_changed = MagicMock()
        return ctrl

    def test_get_favorite_raising_not_initialized_returns_false(self):
        # Trigger the same exception class the controller imports.
        from _fm_test_ui_shim.filtermate_core.domain.exceptions import FavoritesNotInitialized

        manager = MagicMock()
        manager.get_favorite.side_effect = FavoritesNotInitialized("manager not ready")

        ctrl = self._make_controller(manager)
        result = ctrl.apply_favorite("fav-1")

        assert result is False
        ctrl._show_warning.assert_called_once()
        warning_msg = ctrl._show_warning.call_args.args[0]
        assert "not ready" in warning_msg.lower()
        # mark_favorite_used must NOT be called when the apply path bailed
        manager.mark_favorite_used.assert_not_called()

    def test_mark_favorite_used_failure_does_not_break_apply(self):
        # apply_favorite_expression succeeds, then mark_favorite_used raises
        # FavoritesNotInitialized (race: service re-init between calls).
        # The bookkeeping failure is non-critical and must not roll back
        # the user-visible apply success.
        from _fm_test_ui_shim.filtermate_core.domain.exceptions import FavoritesNotInitialized

        manager = MagicMock()
        favorite = MagicMock()
        favorite.name = "fav-1"
        favorite.spatial_config = {}
        favorite.remote_layers = {}
        manager.get_favorite.return_value = favorite
        manager.mark_favorite_used.side_effect = FavoritesNotInitialized("re-init")

        ctrl = self._make_controller(manager)
        ctrl._spatial_instance = MagicMock()
        ctrl._spatial_instance.backfill_legacy_predicate_default = MagicMock()
        ctrl._apply_favorite_expression = MagicMock(return_value=True)

        result = ctrl.apply_favorite("fav-1")

        # Apply itself succeeded — bookkeeping failure logged, not raised.
        assert result is True
        ctrl.favorite_applied.emit.assert_called_once()

    def test_waits_while_the_layout_of_filtering_is_edited(self):
        # Audit 2026-12-06 (E3): the favorites of the title bar filtered while FILTERING, whose Filter, Undo and
        # Unfilter are held, was being rearranged.
        manager = MagicMock()
        favorite = MagicMock(spatial_config={}, remote_layers={})
        favorite.name = "fav-1"
        manager.get_favorite.return_value = favorite
        ctrl = self._make_controller(manager)
        ctrl._spatial_instance = MagicMock()
        ctrl._apply_favorite_expression = MagicMock(return_value=True)
        editor = MagicMock()
        editor.is_editing.side_effect = lambda panel: panel == "filtering"
        ctrl._dockwidget = MagicMock(_fm_layout_editor=editor)
        ctrl._show_warning = MagicMock()
        assert ctrl.apply_favorite("fav-1") is False
        ctrl._apply_favorite_expression.assert_not_called()
        # Said in the message bar: the click did nothing that could be seen (review of that change).
        ctrl._show_warning.assert_called_once_with("Finish editing the panel layout before applying a favorite.")
        editor.is_editing.side_effect = lambda panel: panel == "exporting"  # another panel: no reason to wait
        assert ctrl.apply_favorite("fav-1") is True
        ctrl._apply_favorite_expression.assert_called_once_with(favorite)


class TestApplyGlobalFavorite:
    """Applying a global favorite imports it into the project once."""

    def _make_controller(self, service):
        ctrl = FavoritesController.__new__(FavoritesController)
        ctrl._favorites_service = service
        ctrl._show_error = MagicMock()
        ctrl.tr = lambda s: s
        ctrl.update_indicator = MagicMock()
        ctrl.apply_favorite = MagicMock(return_value=True)
        return ctrl

    @staticmethod
    def _favorite(fav_id, name, expression="\"a\" = 1"):
        fav = MagicMock()
        fav.id, fav.name, fav.expression = fav_id, name, expression
        return fav

    def test_applying_a_global_favorite_twice_keeps_one_copy(self):
        service = MagicMock()
        service.get_global_favorites.return_value = [self._favorite("g1", "Roads")]
        service.get_all_favorites.return_value = [
            self._favorite("p0", "Other", "TRUE"),
            self._favorite("p1", "Roads"),
        ]
        ctrl = self._make_controller(service)

        assert ctrl._apply_global_favorite("g1") is True

        service.import_global_to_project.assert_not_called()
        ctrl.apply_favorite.assert_called_once_with("p1")

    def test_a_global_favorite_is_not_copied_into_the_project_while_filtering_is_edited(self):
        # The copy was made, then the favorite refused without a word: the project changed for nothing.
        service = MagicMock()
        service.get_global_favorites.return_value = [self._favorite("g1", "Roads")]
        service.get_all_favorites.return_value = []
        ctrl = self._make_controller(service)
        ctrl._show_warning = MagicMock()
        editor = MagicMock()
        editor.is_editing.side_effect = lambda panel: panel == "filtering"
        ctrl._dockwidget = MagicMock(_fm_layout_editor=editor)

        assert ctrl._apply_global_favorite("g1") is False

        service.import_global_to_project.assert_not_called()
        ctrl.apply_favorite.assert_not_called()
        ctrl._show_warning.assert_called_once()

    def test_the_copy_made_by_copy_to_global_is_found_without_its_suffix(self):
        service = MagicMock()
        service.get_global_favorites.return_value = [self._favorite("g1", "Roads (Global)")]
        service.get_all_favorites.return_value = [self._favorite("p1", "Roads")]
        ctrl = self._make_controller(service)

        ctrl._apply_global_favorite("g1")

        service.import_global_to_project.assert_not_called()
        ctrl.apply_favorite.assert_called_once_with("p1")

    def test_a_global_favorite_without_a_project_copy_is_imported_then_applied(self):
        service = MagicMock()
        service.get_global_favorites.return_value = [self._favorite("g1", "Roads")]
        service.get_all_favorites.return_value = [self._favorite("p1", "Roads", "\"b\" = 2")]
        service.import_global_to_project.return_value = "p2"
        ctrl = self._make_controller(service)

        assert ctrl._apply_global_favorite("g1") is True

        service.import_global_to_project.assert_called_once_with("g1")
        ctrl.apply_favorite.assert_called_once_with("p2")

    def test_an_unknown_global_favorite_is_not_applied(self):
        service = MagicMock()
        service.get_global_favorites.return_value = []
        ctrl = self._make_controller(service)

        assert ctrl._apply_global_favorite("g1") is False

        service.import_global_to_project.assert_not_called()
        ctrl.apply_favorite.assert_not_called()


class TestRemoveFavoriteCatchesNotInitialized:
    def _make_controller(self, manager_mock):
        ctrl = FavoritesController.__new__(FavoritesController)
        ctrl._favorites_service = manager_mock
        ctrl._show_warning = MagicMock()
        ctrl._show_error = MagicMock()
        ctrl.tr = lambda s: s
        ctrl.favorite_removed = MagicMock()
        ctrl.favorites_changed = MagicMock()
        ctrl.update_indicator = MagicMock()
        return ctrl

    def test_get_favorite_raising_not_initialized_returns_false(self):
        from _fm_test_ui_shim.filtermate_core.domain.exceptions import FavoritesNotInitialized

        manager = MagicMock()
        manager.get_favorite.side_effect = FavoritesNotInitialized("not ready")

        ctrl = self._make_controller(manager)
        result = ctrl.remove_favorite("fav-1")

        assert result is False
        ctrl._show_warning.assert_called_once()
        manager.remove_favorite.assert_not_called()

    def test_remove_favorite_raising_not_initialized_returns_false(self):
        # get_favorite succeeds but the actual remove raises.
        from _fm_test_ui_shim.filtermate_core.domain.exceptions import FavoritesNotInitialized

        manager = MagicMock()
        favorite = MagicMock()
        favorite.name = "fav-1"
        manager.get_favorite.return_value = favorite
        manager.remove_favorite.side_effect = FavoritesNotInitialized("re-init")

        ctrl = self._make_controller(manager)
        result = ctrl.remove_favorite("fav-1")

        assert result is False
        ctrl._show_warning.assert_called_once()
        ctrl.favorite_removed.emit.assert_not_called()

    def test_save_after_remove_failing_not_initialized_logs_only(self):
        from _fm_test_ui_shim.filtermate_core.domain.exceptions import FavoritesNotInitialized

        manager = MagicMock()
        favorite = MagicMock()
        favorite.name = "fav-1"
        manager.get_favorite.return_value = favorite
        manager.remove_favorite.return_value = True
        manager.save.side_effect = FavoritesNotInitialized("save unavail")

        ctrl = self._make_controller(manager)
        result = ctrl.remove_favorite("fav-1")

        # The remove itself succeeded; save() failure is downgraded to log.
        assert result is True
        ctrl.favorite_removed.emit.assert_called_once_with("fav-1")


# ---------------------------------------------------------------------------
# teardown — the favorites service belongs to FilterMateApp
# ---------------------------------------------------------------------------

class TestTeardown:
    """setup() now runs (and teardown() at unload): the controller lets go of
    the app's favorites service it connected to."""

    def test_teardown_disconnects_from_the_service(self):
        ctrl = FavoritesController.__new__(FavoritesController)
        service = MagicMock()
        ctrl._favorites_service = service
        ctrl.teardown()
        service.favorites_changed.disconnect.assert_called_once_with(ctrl._on_favorites_loaded)
        assert ctrl._favorites_service is None

    def test_teardown_without_service(self):
        ctrl = FavoritesController.__new__(FavoritesController)
        ctrl._favorites_service = None
        ctrl.teardown()
        assert ctrl._favorites_service is None


# ---------------------------------------------------------------------------
# add_current_to_favorites / import_favorites — honest messages
# ---------------------------------------------------------------------------

@pytest.fixture
def _empty_project(monkeypatch):
    """The add path reads the project's layers: give it an empty one."""
    project = MagicMock()
    project.mapLayers.return_value = {}
    monkeypatch.setattr(favorites_controller, "QgsProject", MagicMock(instance=lambda: project))


@pytest.fixture
def real_feedback(monkeypatch):
    """The real infrastructure.feedback (and config.feedback_config) behind the controller, with a fake QGIS iface.

    Returns the iface: ``iface.messageBar()`` records what the helpers push.
    """
    shim = "_fm_test_ui_shim"

    def load(name, relative, search=False):
        path = _project_root / relative
        spec = importlib.util.spec_from_file_location(
            name, str(path), submodule_search_locations=[str(path.parent)] if search else None
        )
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
        return module

    for pkg, directory in ((f"{shim}.config", "config"), (f"{shim}.infrastructure", "infrastructure")):
        package = types.ModuleType(pkg)
        package.__path__ = [str(_project_root / directory)]
        monkeypatch.setitem(sys.modules, pkg, package)
    config = load(f"{shim}.config.feedback_config", "config/feedback_config.py")
    monkeypatch.setattr(config, "_current_level", config.FeedbackLevel.NORMAL)
    load(f"{shim}.infrastructure.feedback", "infrastructure/feedback/__init__.py", search=True)
    iface = MagicMock()
    monkeypatch.setitem(sys.modules, "qgis.utils", types.SimpleNamespace(iface=iface))
    return iface


def _make_message_controller(service):
    ctrl = FavoritesController.__new__(FavoritesController)
    ctrl._favorites_service = service
    ctrl._dockwidget = MagicMock()
    ctrl._spatial_instance = MagicMock()
    ctrl._show_warning = MagicMock()
    ctrl._show_error = MagicMock()
    ctrl._show_info = MagicMock()
    ctrl._show_success = MagicMock()
    ctrl.tr = lambda s: s
    ctrl.get_current_filter_expression = lambda: '"a" = 1'
    ctrl._validate_favorite_name = lambda name: True
    ctrl.favorite_added = MagicMock()
    ctrl.favorites_changed = MagicMock()
    ctrl.update_indicator = MagicMock()
    return ctrl


class TestCreateFavoriteFromCurrent:
    @pytest.fixture
    def capture(self, monkeypatch):
        service = MagicMock()
        service.get_favorite_by_name.return_value = None
        service.add_favorite.return_value = "saved-id"
        ctrl = _make_message_controller(service)
        source = MagicMock()
        source.id.return_value = "source-id"
        source.name.return_value = "Source"
        source.providerType.return_value = "ogr"
        source.subsetString.return_value = '"population" > 1000'
        ctrl._dockwidget.current_layer = source
        ctrl.get_current_filter_expression = lambda: '"draft_not_applied" = 1'
        ctrl._spatial_instance.capture_spatial_config.return_value = {"predicates": ["Intersect"], "buffer": 25}
        ctrl._capture_coverage_layers = MagicMock(return_value=[])
        ctrl._is_coverage_layer = lambda layer: False
        project = MagicMock()
        project.mapLayers.return_value = {"source-id": source}
        monkeypatch.setattr(favorites_controller, "QgsProject", MagicMock(instance=lambda: project))
        monkeypatch.setattr(favorites_controller, "layer_signature_for", lambda layer: "ogr::" + layer.id())
        monkeypatch.setattr(favorites_controller, "exact_filtered_feature_count", lambda layer: 7)
        return ctrl, service, source, project

    def test_saves_applied_state_and_identity_instead_of_an_unapplied_widget(self, capture):
        ctrl, service, source, project = capture
        remote = MagicMock()
        remote.id.return_value = "remote-id"
        remote.name.return_value = "Target"
        remote.providerType.return_value = "postgres"
        remote.subsetString.return_value = '"height" > 12'
        project.mapLayers.return_value["remote-id"] = remote
        coverage = [{"layer_id": "raster-id", "selection": {"minimum": 10}},
                    {"layer_id": "cloud-id", "criteria": {"classes": [2, 6]}}]
        ctrl._capture_coverage_layers.return_value = coverage

        assert ctrl.create_favorite_from_current("  Kept  ", "All filters") == "saved-id"

        saved = service.add_favorite.call_args.kwargs
        assert saved["name"] == "Kept" and saved["description"] == "All filters"
        assert saved["expression"] == source.subsetString() and saved["layer_id"] == "source-id"
        assert saved["layer_name"] == "Source" and saved["layer_provider"] == "ogr"
        assert saved["remote_layers"] == {"ogr::remote-id": {
            "expression": '"height" > 12', "feature_count": 7, "layer_id": "remote-id",
            "layer_signature": "ogr::remote-id", "display_name": "Target", "provider": "postgres"}}
        assert saved["spatial_config"] == {"predicates": ["Intersect"], "buffer": 25,
                                            "source_layer_signature": "ogr::source-id", "coverage_layers": coverage}
        ctrl.favorite_added.emit.assert_called_once_with("Kept")
        ctrl.favorites_changed.emit.assert_called_once_with()
        ctrl._capture_coverage_layers.assert_called_once_with(strict=True)

    def test_an_unapplied_expression_does_not_create_a_favorite(self, capture):
        ctrl, service, source, project = capture
        source.subsetString.return_value = ""
        assert ctrl.create_favorite_from_current("Kept") is None
        service.add_favorite.assert_not_called()
        ctrl.favorite_added.emit.assert_not_called()

    def test_a_remote_filter_is_kept_when_the_current_layer_has_none(self, capture):
        ctrl, service, source, project = capture
        remote = MagicMock()
        remote.id.return_value = "remote-id"
        remote.name.return_value = "Target"
        remote.subsetString.return_value = '"height" > 12'
        source.subsetString.return_value = ""
        project.mapLayers.return_value["remote-id"] = remote
        assert ctrl.create_favorite_from_current("Kept") == "saved-id"
        saved = service.add_favorite.call_args.kwargs
        assert saved["expression"] == "" and saved["remote_layers"]["ogr::remote-id"]["expression"] == '"height" > 12'

    def test_a_coverage_clip_can_be_saved_without_a_current_vector_layer(self, capture):
        ctrl, service, source, project = capture
        project.mapLayers.return_value = {}
        ctrl._dockwidget.current_layer = None
        coverage = [{"layer_id": "cloud-id", "criteria": {"classes": [2]}}]
        ctrl._capture_coverage_layers.return_value = coverage
        assert ctrl.create_favorite_from_current("Kept") == "saved-id"
        assert service.add_favorite.call_args.kwargs["spatial_config"]["coverage_layers"] == coverage

    def test_a_taken_or_blank_name_does_not_replace_anything(self, capture):
        ctrl, service, source, project = capture
        assert ctrl.create_favorite_from_current("  ") is None
        service.get_favorite_by_name.return_value = object()
        assert ctrl.create_favorite_from_current("Kept") is None
        service.add_favorite.assert_not_called()
        ctrl.favorites_changed.emit.assert_not_called()

    @pytest.mark.parametrize("failure", ["capture", "persist"])
    def test_capture_and_persistence_failures_never_report_success(self, capture, failure):
        ctrl, service, source, project = capture
        if failure == "capture":
            ctrl._capture_coverage_layers.side_effect = RuntimeError("coverage state unreadable")
        else:
            service.add_favorite.return_value = None
        with pytest.raises(RuntimeError):
            ctrl.create_favorite_from_current("Kept")
        ctrl.favorite_added.emit.assert_not_called()
        ctrl.favorites_changed.emit.assert_not_called()


@pytest.mark.usefixtures("_empty_project")
class TestAddCurrentToFavorites:
    def test_add_failure_is_said(self):
        service = MagicMock()
        service.add_favorite.return_value = None
        ctrl = _make_message_controller(service)

        assert ctrl.add_current_to_favorites("Roads") is False

        ctrl._show_warning.assert_called_once_with(
            "The favorite could not be saved. Details in filtermate.log."
        )
        ctrl._show_success.assert_not_called()

    def test_add_success_does_not_warn(self):
        service = MagicMock()
        service.add_favorite.return_value = "fav-1"
        ctrl = _make_message_controller(service)

        assert ctrl.add_current_to_favorites("Roads") is True

        ctrl._show_warning.assert_not_called()
        ctrl._show_success.assert_called_once()


@pytest.mark.usefixtures("_empty_project")
class TestImportFavorites:
    def test_import_has_no_replace_all(self, monkeypatch):
        service = MagicMock()
        service.import_favorites.return_value = types.SimpleNamespace(imported_count=2, skipped_count=1)
        ctrl = _make_message_controller(service)
        question = MagicMock()
        monkeypatch.setattr(favorites_controller, "QMessageBox", question)

        assert ctrl.import_favorites("/tmp/favs.json") == 2

        question.question.assert_not_called()
        service.import_favorites.assert_called_once_with("/tmp/favs.json", skip_duplicates=True)
        ctrl._show_success.assert_called_once_with("2 favorite(s) imported, 1 skipped (already there).")

    def test_import_of_only_duplicates_says_so(self):
        service = MagicMock()
        service.import_favorites.return_value = types.SimpleNamespace(imported_count=0, skipped_count=3)
        ctrl = _make_message_controller(service)

        assert ctrl.import_favorites("/tmp/favs.json") == 0

        ctrl._show_warning.assert_called_once_with("0 favorite(s) imported, 3 skipped (already there).")
        ctrl._show_info.assert_not_called()

    def test_import_of_only_duplicates_reaches_the_message_bar_at_the_default_level(self, real_feedback):
        """Through the real feedback helpers and should_show_message: 'info' is hidden by default, so it must not be info."""
        service = MagicMock()
        service.import_favorites.return_value = types.SimpleNamespace(imported_count=0, skipped_count=3)
        ctrl = _make_message_controller(service)
        for name in ("_show_info", "_show_warning"):
            setattr(ctrl, name, getattr(FavoritesController, name).__get__(ctrl))

        ctrl.import_favorites("/tmp/favs.json")

        real_feedback.messageBar().pushWarning.assert_called_once_with(
            "FilterMate", "0 favorite(s) imported, 3 skipped (already there)."
        )
        real_feedback.messageBar().pushInfo.assert_not_called()

    def test_import_of_nothing_warns(self):
        service = MagicMock()
        service.import_favorites.return_value = types.SimpleNamespace(imported_count=0, skipped_count=0)
        ctrl = _make_message_controller(service)

        assert ctrl.import_favorites("/tmp/favs.json") == 0

        ctrl._show_warning.assert_called_once_with("No favorites imported")


class TestShowManagerDialog:
    """The empty-state hint and the dialog's life cycle."""

    @staticmethod
    def _controller(service, sharing=False):
        ctrl = _make_message_controller(service)
        ctrl._is_sharing_extension_active = lambda: sharing
        ctrl._extension_bridge = None
        ctrl.favorites_changed = MagicMock()
        return ctrl

    @staticmethod
    def _service(count, global_favorites):
        service = MagicMock()
        service.count = count
        service.get_global_favorites.return_value = global_favorites
        return service

    def test_no_favorite_at_all_says_so_with_a_warning(self, monkeypatch):
        dialogs = MagicMock()
        monkeypatch.setitem(sys.modules, "_fm_test_ui_shim.ui.dialogs", dialogs)
        ctrl = self._controller(self._service(0, []))

        ctrl.show_manager_dialog()

        ctrl._show_warning.assert_called_once()
        assert "No favorites saved yet" in ctrl._show_warning.call_args.args[0]
        ctrl._show_info.assert_not_called()
        dialogs.FavoritesManagerDialog.assert_not_called()

    def test_global_favorites_alone_open_the_manager_and_the_dialog_is_deleted(self, monkeypatch):
        dialogs = MagicMock()
        monkeypatch.setitem(sys.modules, "_fm_test_ui_shim.ui.dialogs", dialogs)
        ctrl = self._controller(self._service(0, [MagicMock()]))

        ctrl.show_manager_dialog()

        dialog = dialogs.FavoritesManagerDialog.return_value
        dialog.exec.assert_called_once()
        dialog.deleteLater.assert_called_once()
        ctrl._show_warning.assert_not_called()
