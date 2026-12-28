"""Small leftovers of the dock (audit of 27/12/2026): the layer put back under the same id, the question kept in memory,
the features of a choice that are gone, the shutdown of the panels stopped by a signal already cut."""
import ast
import importlib
import logging
from pathlib import Path
import sys
import types
from unittest.mock import MagicMock

import pytest

from .test_module_tab_qt import PKG, QtCore, QtWidgets, real_qt  # noqa: F401 - a fixture

pytestmark = pytest.mark.unit
_DOCK = Path(__file__).resolve().parents[4] / "filter_mate_dockwidget.py"


def _module(name):
    return importlib.import_module(PKG + name)


# --- a layer put back under the same id ------------------------------------------------------------------------------

def test_a_layer_that_leaves_is_no_longer_followed_although_qgis_still_has_it(real_qt, monkeypatch):  # noqa: F811
    counts_module = _module(".ui.controllers.target_counts")
    project = types.SimpleNamespace(mapLayer=lambda layer_id: object())  # « about to be removed »: still there
    monkeypatch.setattr(counts_module, "QgsProject", types.SimpleNamespace(instance=lambda: project))
    shown = counts_module.ShownCounts()
    shown._known = {"a": object(), "b": object()}
    counts = types.SimpleNamespace(_watched={"a": True, "b": True}, _ours={"a": frozenset()}, _bare={"a": (), "b": ()},
                                   _native=types.SimpleNamespace(shown=shown))
    counts_module.TargetCounts.forget_layers(counts, ["a"])
    assert (list(counts._watched), list(shown._known), counts._ours, list(counts._bare)) == (["b"], ["b"], {}, ["b"])


def test_the_export_band_follows_again_a_layer_put_back(real_qt, monkeypatch):  # noqa: F811
    band_module = _module(".ui.widgets.export_band")
    project = types.SimpleNamespace(mapLayer=lambda layer_id: object())
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", types.SimpleNamespace(instance=lambda: project),
                        raising=False)
    band = types.SimpleNamespace(_watched={"a": True, "b": True}, read=lambda: None)
    band_module.ExportBand.forget_layers(band, ["a"])
    assert list(band._watched) == ["b"]


# --- the question « Filter? » -----------------------------------------------------------------------------------------

def test_the_question_to_filter_is_not_kept_once_closed(real_qt):  # noqa: F811
    controller_module = _module(".ui.controllers.modules_controller")
    cls = controller_module.ModulesController
    controller = types.SimpleNamespace(_generation=1, _dock=QtWidgets.QWidget(), _menus=[], _confirming=None,
                                       _duos=MagicMock(), _passes=0, run=MagicMock())
    if hasattr(cls, "_drop_menu"):
        controller._drop_menu = types.MethodType(cls._drop_menu, controller)
    cls._confirm_filter(controller, "m1", ["Layer"])
    menu = controller._menus[0]
    destroyed = []
    menu.destroyed.connect(lambda *_args: destroyed.append(True))
    menu.close()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    QtWidgets.QApplication.processEvents()
    assert controller._menus == [] and destroyed == [True]


# --- the shutdown of the panels ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("signal", ("worked", "focusChanged", "layer_changed"))
def test_the_shutdown_of_the_panels_goes_on_when_a_signal_is_already_cut(real_qt, signal):  # noqa: F811
    cls = _module(".ui.controllers.modules_controller").ModulesController
    controller = MagicMock(_closed=False, _tabs={})
    cut = {"worked": controller._driver.worked, "focusChanged": controller._application.focusChanged,
           "layer_changed": controller._driver.layer_changed}[signal]
    cut.disconnect.side_effect = TypeError("not connected")
    cls.teardown(controller)
    controller._status_timer.stop.assert_called_once()
    controller._project.cleared.disconnect.assert_called_once()


# --- a choice some features of which are gone -------------------------------------------------------------------------

class _Feature:
    def __init__(self, fid):
        self._fid = fid

    def id(self):
        return self._fid


def _method(name, namespace):
    tree = ast.parse(_DOCK.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body
               if isinstance(node, ast.ClassDef) and node.name == "FilterMateDockWidget")
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(_DOCK), "exec"), namespace)
    return namespace[name]


def _choice(asked, found, by_key=None, key_index=-1):
    """The dock whose list of several holds ``asked``; QGIS finds ``found`` by id, ``by_key`` by the key."""
    said = []
    namespace = {"logger": logging.getLogger("test_leftovers"), "show_warning": lambda *words: said.append(words),
                 "QgsFeatureRequest": lambda: types.SimpleNamespace(setFilterFids=lambda ids: ids),
                 "__name__": PKG + ".filter_mate_dockwidget", "__package__": PKG}
    picker = types.SimpleNamespace(checkedItemsData=lambda: list(asked), layer=None)
    layer = types.SimpleNamespace(id=lambda: "L", name=lambda: "Layer", selectedFeatures=lambda: [],
                                  providerType=lambda: "memory")
    dock = types.SimpleNamespace(
        current_layer=layer, current_exploring_groupbox="multiple_selection", said=said,
        widgets={"EXPLORING": {"MULTIPLE_SELECTION_FEATURES": {"WIDGET": picker}}},
        mFeaturePickerWidget_exploring_single_selection=None,
        _choice_layer=lambda: types.SimpleNamespace(getFeatures=lambda request: [_Feature(i) for i in found]),
        _known_by_id=lambda features: True, _key_index=lambda: key_index,
        _features_of_keys=lambda keys: [_Feature(i) for i in (by_key or [])],
        tr=lambda text: text, _is_layer_valid=lambda: True)
    for name in ("_fallback_get_current_features", "_say_missing"):
        try:
            setattr(dock, name, types.MethodType(_method(name, dict(namespace)), dock))
        except StopIteration:  # not there: nothing is said
            pass
    return dock


def _ids(result):
    return [feature.id() for feature in result[0]]


def test_a_part_of_the_choice_that_is_gone_is_said_once():
    dock = _choice([1, 2, 3], [1, 2])
    assert _ids(dock._fallback_get_current_features()) == [1, 2]
    assert _ids(dock._fallback_get_current_features()) == [1, 2]
    assert dock.said == [("FilterMate", "1 of the 3 chosen features were not found: they are left out.")]


def test_a_part_hidden_by_the_filter_of_a_file_is_read_by_its_key_without_a_word():
    dock = _choice([1, 2, 3], [1, 2], by_key=[1, 2, 3], key_index=0)
    assert _ids(dock._fallback_get_current_features()) == [1, 2, 3] and dock.said == []


def test_a_whole_choice_says_nothing():
    dock = _choice([1, 2], [1, 2])
    assert _ids(dock._fallback_get_current_features()) == [1, 2] and dock.said == []
