# -*- coding: utf-8 -*-
"""
FilterMate Test Configuration -- Root conftest.py

Provides shared fixtures for all test modules.
All fixtures mock QGIS dependencies so tests run without a QGIS environment.

Usage:
    pytest                       # Run all unit tests (default marker filter)
    pytest -m unit               # Run only unit-marked tests
    pytest -m integration        # Run only integration tests (requires QGIS)
    pytest tests/unit/core/      # Run only core unit tests
"""
import logging
import os
import pkgutil
import sys
import tempfile
import unittest.mock
from unittest.mock import MagicMock

import pytest

# ---------------------------------------------------------------------------
# Log files -- never write in the repository's logs/
# ---------------------------------------------------------------------------
# infrastructure/logging opens logs/filtermate.log (rotating, 10 MB x 5) on the
# first record the plugin code emits, which happens while the tests import it:
# every pytest run grew the repository's log (and a local zip would embed it).
# The folder is read from FILTERMATE_LOG_DIR when the logging module is
# imported, so it is set here, before any plugin module is.
_TEST_LOG_DIR = tempfile.mkdtemp(prefix="filtermate_test_logs_")
os.environ["FILTERMATE_LOG_DIR"] = _TEST_LOG_DIR


# ---------------------------------------------------------------------------
# Real Qt widgets -- one binding and one QApplication for the whole run
# ---------------------------------------------------------------------------
# Some tests draw real widgets, offscreen. Two things crashed the interpreter (audit of 2026-11-30):
# - PyQt5 and PyQt6 loaded in the same process: 14 files import PyQt5, 4 took PyQt6 first when it was there, and
#   scripts/full_suite.sh installs both. One binding per run, FILTERMATE_TEST_QT_BINDING (PyQt5 when it is installed,
#   as most files ask for it); importing the other one raises ImportError, which every one of these files handles
#   (a fallback, or importorskip);
# - a QApplication held by a local variable of a fixture, deleted with it, then made again by the next file while
#   widgets of the first were still waiting for the garbage collector: a segmentation fault that came and went with
#   the files collected. The application is made here once and kept; every file finds it with instance().
_QT_BINDINGS = ("PyQt5", "PyQt6")


def _qt_binding():
    """The binding of this run: the one asked for, else PyQt5 when installed, else PyQt6, else None."""
    import importlib.util
    asked = os.environ.get("FILTERMATE_TEST_QT_BINDING", "")
    for name in ((asked,) if asked in _QT_BINDINGS else _QT_BINDINGS):
        if sys.modules.get(name, "") is not None and importlib.util.find_spec(name) is not None:
            return name
    return None


def _one_qt():
    import importlib
    binding = _qt_binding()
    for name in _QT_BINDINGS:
        if name != binding:
            sys.modules[name] = None  # "import PyQt6" raises ImportError from here on
    if binding is None:
        return None
    os.environ["FILTERMATE_TEST_QT_BINDING"] = binding
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        widgets = importlib.import_module(binding + ".QtWidgets")
    except ImportError:  # the binding without its widgets (a headless build): the Qt tests skip as before
        return None
    return widgets.QApplication.instance() or widgets.QApplication([])


QT_APPLICATION = _one_qt()  # never deleted: see above


# ---------------------------------------------------------------------------
# mock.patch target resolution -- align Python 3.10 with 3.11+
# ---------------------------------------------------------------------------
# Many test modules register plugin packages as stubs in ``sys.modules``
# without attaching each child as an attribute of its parent. Python 3.11+
# resolves ``patch("pkg.mod.name")`` through ``pkgutil.resolve_name``, which
# reads ``sys.modules`` directly, so that works. Python 3.10 still walks a
# getattr chain from the top-level module and fails with
# ``AttributeError: module 'pkg' has no attribute 'mod'``. Use the same
# resolver on every version so the suite behaves identically on the CI
# matrix (3.10 and 3.12).
if getattr(unittest.mock, "_importer", None) is not pkgutil.resolve_name:
    unittest.mock._importer = pkgutil.resolve_name


# ---------------------------------------------------------------------------
# QGIS Mock Setup -- patch qgis.* BEFORE any plugin code is imported
# ---------------------------------------------------------------------------

def _create_qgis_mocks():
    """Create a comprehensive set of QGIS mock modules.

    Returns a dict mapping module name -> mock object, suitable
    for patching into sys.modules.
    """
    mocks = {}

    # qgis top-level
    qgis_mock = MagicMock()
    mocks["qgis"] = qgis_mock

    # qgis.core -- most commonly imported
    qgis_core = MagicMock()
    # Provide commonly referenced classes as distinct mocks so
    # isinstance() checks don't accidentally pass for unrelated types.
    qgis_core.QgsVectorLayer = MagicMock
    qgis_core.QgsRasterLayer = MagicMock
    qgis_core.QgsProject = MagicMock
    qgis_core.QgsFeatureRequest = MagicMock
    qgis_core.QgsDataSourceUri = MagicMock
    qgis_core.QgsField = MagicMock
    qgis_core.QgsFields = MagicMock
    qgis_core.QgsFeature = MagicMock
    qgis_core.QgsGeometry = MagicMock
    qgis_core.QgsTask = MagicMock
    qgis_core.QgsTaskManager = MagicMock
    qgis_core.QgsCoordinateReferenceSystem = MagicMock
    qgis_core.QgsCoordinateTransform = MagicMock
    qgis_core.QgsWkbTypes = MagicMock
    qgis_core.QgsPointXY = MagicMock
    qgis_core.QgsRectangle = MagicMock
    mocks["qgis.core"] = qgis_core

    # qgis.gui
    qgis_gui = MagicMock()
    mocks["qgis.gui"] = qgis_gui

    # qgis.utils (provides iface)
    qgis_utils = MagicMock()
    qgis_utils.iface = MagicMock()
    mocks["qgis.utils"] = qgis_utils

    # qgis.PyQt wrappers
    qgis_pyqt = MagicMock()
    qgis_pyqt_qtcore = MagicMock()
    qgis_pyqt_qtcore.QObject = MagicMock
    qgis_pyqt_qtwidgets = MagicMock()
    qgis_pyqt_qtgui = MagicMock()
    mocks["qgis.PyQt"] = qgis_pyqt
    mocks["qgis.PyQt.QtCore"] = qgis_pyqt_qtcore
    mocks["qgis.PyQt.QtWidgets"] = qgis_pyqt_qtwidgets
    mocks["qgis.PyQt.QtGui"] = qgis_pyqt_qtgui

    return mocks


# Install mocks into sys.modules so any subsequent `import qgis.core` picks
# them up. This runs at import-time of conftest, i.e. before test collection.
_qgis_mocks = _create_qgis_mocks()
for _mod_name, _mock_obj in _qgis_mocks.items():
    if _mod_name not in sys.modules:
        sys.modules[_mod_name] = _mock_obj


# ---------------------------------------------------------------------------
# The core under the package the test files share
# ---------------------------------------------------------------------------
# Many test files build a ``filter_mate`` package by hand and load a module of the plugin in it, with stand-ins
# for what that module imports. A stand-in left at ``filter_mate.filtermate_core.x`` is, for every module loaded
# after that file, the module ``x`` of the core: the modules of the core import each other by these names (a fake
# GeometricFilterPort left there took the methods of both SQL builders, 52 tests, 2026-12-07). A file removes its
# stand-ins of the core once its module is loaded; what is left when every file is imported is recorded here and
# read by tests/test_filtermate_core_imports.py.
_PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SHARED_CORE = "filter_mate.filtermate_core"


def _stand_ins_of_the_core():
    """The ``filter_mate.filtermate_core.*`` entries of ``sys.modules`` that are not the core's own modules."""
    left = []
    for name, module in list(sys.modules.items()):
        if name != _SHARED_CORE and not name.startswith(_SHARED_CORE + "."):
            continue
        base = os.path.join(_PLUGIN_ROOT, *name.split(".")[1:])
        origin = getattr(module, "__file__", None)
        own = {os.path.realpath(base + ".py"), os.path.realpath(os.path.join(base, "__init__.py"))}
        if not isinstance(origin, str) or os.path.realpath(origin) not in own:
            left.append(name)
    return sorted(left)


def pytest_collection_finish(session):
    session.config._filtermate_core_stand_ins = _stand_ins_of_the_core()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

_REPO_LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")


def _redirect_repo_log_handlers():
    """Point every file handler that writes in the repository's logs/ to the temp folder.

    Covers handlers made before the environment variable was read (a logging
    module imported under another name) and the per-module task logs, whose
    path is relative to the working directory.
    """
    repo_logs = os.path.normcase(_REPO_LOG_DIR)
    loggers = [logging.getLogger()] + [
        candidate for candidate in logging.root.manager.loggerDict.values()
        if isinstance(candidate, logging.Logger)
    ]
    for candidate in loggers:
        for handler in candidate.handlers:
            target = getattr(handler, "baseFilename", None)
            if isinstance(handler, logging.FileHandler) and target \
                    and os.path.normcase(os.path.dirname(target)) == repo_logs:
                handler.close()  # reopened lazily on the next record, at the new path
                handler.baseFilename = os.path.join(_TEST_LOG_DIR, os.path.basename(target))


@pytest.fixture(scope="session", autouse=True)
def _isolate_plugin_logs():
    """Keep the plugin's log files out of the repository for the whole run."""
    _redirect_repo_log_handlers()
    yield
    _redirect_repo_log_handlers()


@pytest.fixture
def mock_iface():
    """Return a mock QGIS iface with common methods."""
    iface = MagicMock()
    iface.mapCanvas.return_value = MagicMock()
    iface.messageBar.return_value = MagicMock()
    iface.mainWindow.return_value = MagicMock()
    return iface


@pytest.fixture
def mock_vector_layer():
    """Return a mock QgsVectorLayer with common attributes."""
    layer = MagicMock()
    layer.id.return_value = "test_layer_001"
    layer.name.return_value = "test_layer"
    layer.isValid.return_value = True
    layer.providerType.return_value = "ogr"
    layer.featureCount.return_value = 100
    layer.source.return_value = "/tmp/test.gpkg|layername=test"  # nosec B108
    layer.subsetString.return_value = ""
    layer.setSubsetString.return_value = True
    layer.hasSubsetString = MagicMock(return_value=False)

    # Fields mock
    fields = MagicMock()
    fields.indexOf.return_value = 0
    field_mock = MagicMock()
    field_mock.name.return_value = "id"
    field_mock.typeName.return_value = "integer"
    field_mock.isNumeric.return_value = True
    fields.__getitem__ = MagicMock(return_value=field_mock)
    layer.fields.return_value = fields

    # Primary key
    layer.primaryKeyAttributes.return_value = [0]

    # Selected features
    layer.selectedFeatureCount.return_value = 0
    layer.selectedFeatures.return_value = []

    return layer


@pytest.fixture
def mock_raster_layer():
    """Return a mock QgsRasterLayer."""
    layer = MagicMock()
    layer.id.return_value = "raster_layer_001"
    layer.name.return_value = "test_raster"
    layer.isValid.return_value = True
    layer.providerType.return_value = "gdal"
    layer.bandCount.return_value = 3
    layer.width.return_value = 1000
    layer.height.return_value = 800
    layer.source.return_value = "/tmp/test.tif"  # nosec B108
    return layer


@pytest.fixture
def mock_qgs_project():
    """Return a mock QgsProject singleton."""
    project = MagicMock()
    project.instance.return_value = project
    project.mapLayers.return_value = {}
    return project


@pytest.fixture
def mock_feature():
    """Return a mock QgsFeature."""
    feature = MagicMock()
    feature.id.return_value = 1
    feature.geometry.return_value = MagicMock()
    feature.attribute.return_value = 1
    feature.isValid.return_value = True
    return feature
