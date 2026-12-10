# -*- coding: utf-8 -*-
"""Filter and Unfilter of the action bar say what they act on (audit of 2026-12-08, frictions 14 and 15).

The last panel focused keeps the buttons, even detached, and Unfilter acts on the source and its targets, on the one
filtered layer, or offers a choice: the tooltips said "Filter" and "Remove the filters" whatever they did.
"""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

QtCore = pytest.importorskip("PyQt5.QtCore")
from PyQt5 import QtGui, QtWidgets  # noqa: E402

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[4]
_PKG = "fm_action_tips"
_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def tips(monkeypatch):
    """The module alone, in a package of its own, on real Qt."""
    for name, value in (("QtCore", QtCore), ("QtGui", QtGui), ("QtWidgets", QtWidgets)):
        monkeypatch.setitem(sys.modules, "qgis.PyQt." + name, value)
    for name, path in ((_PKG, None), (f"{_PKG}.ui", None), (f"{_PKG}.ui.controllers", None),
                       (f"{_PKG}.core", _ROOT / "core")):
        package = types.ModuleType(name)
        package.__path__ = [str(path)] if path else []
        monkeypatch.setitem(sys.modules, name, package)
    spec = importlib.util.spec_from_file_location(f"{_PKG}.ui.controllers.action_tips",
                                                  _ROOT / "ui" / "controllers" / "action_tips.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "_tr", lambda text: text)
    return module


def test_filter_names_the_panel_or_the_source_and_its_targets(tips):
    assert tips.filter_tip(panel="Zones") == "Filter the panel Zones"
    assert tips.filter_tip(source="communes") == "Filter communes"
    assert (tips.filter_tip(source="communes", targets=["roads", "buildings"])
            == "Filter communes and the layers it filters: roads, buildings")
    assert tips.filter_tip() == ""


def test_long_lists_are_cut(tips):
    assert tips.names_text(["a", "b", "c", "d", "a", ""]) == "a, b, c, …"


def test_unfilter_says_what_a_click_does(tips):
    mode = tips.UnfilterMode
    assert tips.unfilter_tip(panel="Zones") == "Remove the filter of the panel Zones"
    assert tips.unfilter_tip(mode=mode.LEGACY, names=["communes", "roads"]) == "Remove the filters of communes, roads"
    assert tips.unfilter_tip(mode=mode.DIRECT, names=["roads"]) == "Remove the filter of roads"
    assert tips.unfilter_tip(mode=mode.MENU, names=["roads", "dem"]) == "Choose the filters to remove: roads, dem"
    assert tips.unfilter_tip(mode=mode.NONE) == ""


def _dock(filter_text="", unfilter_text=""):
    dock = QtWidgets.QWidget()
    dock.pushButton_action_filter = QtWidgets.QPushButton(dock)
    dock.pushButton_action_filter.setObjectName("pushButton_action_filter")
    dock.pushButton_action_filter.setToolTip("Filter")
    dock.pushButton_action_unfilter = QtWidgets.QPushButton(dock)
    dock.pushButton_action_unfilter.setObjectName("pushButton_action_unfilter")
    dock.pushButton_action_unfilter.setToolTip("Remove the filters")
    return dock


def _hover(button):
    event = QtGui.QHelpEvent(QtCore.QEvent.Type.ToolTip, QtCore.QPoint(2, 2), button.mapToGlobal(QtCore.QPoint(2, 2)))
    return QtWidgets.QApplication.sendEvent(button, event)


def test_the_tooltip_is_read_when_it_is_shown_and_the_button_keeps_its_own(tips, monkeypatch):
    shown = []
    monkeypatch.setattr(tips.QToolTip, "showText", staticmethod(lambda pos, text, *rest: shown.append(text)))
    dock = _dock()
    watcher = tips.ActionTips(dock)
    monkeypatch.setattr(watcher, "text_for", lambda name: {"pushButton_action_filter": "Filter the panel Zones"}.get(name, ""))
    _hover(dock.pushButton_action_filter)
    assert shown == ["Filter the panel Zones"]
    assert dock.pushButton_action_filter.toolTip() == "Filter"  # the accessible name and the fallback stay
    _hover(dock.pushButton_action_unfilter)  # nothing to say: Qt shows the tooltip of the button
    assert shown == ["Filter the panel Zones"]


def test_a_failing_reading_leaves_the_tooltip_of_the_button(tips, monkeypatch):
    shown = []
    monkeypatch.setattr(tips.QToolTip, "showText", staticmethod(lambda pos, text, *rest: shown.append(text)))
    dock = _dock()
    watcher = tips.ActionTips(dock)

    def broken(_name):
        raise RuntimeError("deleted")
    monkeypatch.setattr(watcher, "text_for", broken)
    _hover(dock.pushButton_action_filter)
    assert shown == []


def test_the_filter_of_filtering_names_what_the_task_takes(tips):
    """The targets are those the task builds (FilterMateApp._build_layers_to_filter), not the combo box."""
    source = types.SimpleNamespace(name=lambda: "communes", id=lambda: "c")
    app = types.SimpleNamespace(_build_layers_to_filter=lambda layer: [{"layer_name": "roads"}, {"layer_name": "dem"}],
                                _build_all_filtered_layers=lambda layer: [])
    dock = types.SimpleNamespace(current_layer=source, filter_mate_app=app, _fm_modules=None)
    watcher = tips.ActionTips.__new__(tips.ActionTips)
    watcher._dock = dock
    assert watcher.text_for("pushButton_action_filter") == "Filter communes and the layers it filters: roads, dem"


def test_unfilter_from_filtering_names_the_source_and_what_the_task_unfilters(tips):
    source = types.SimpleNamespace(name=lambda: "communes", id=lambda: "c")
    app = types.SimpleNamespace(_build_layers_to_filter=lambda layer: [],
                                _build_all_filtered_layers=lambda layer: [{"layer_name": "roads"}])
    menu = types.SimpleNamespace(choice=lambda: (tips.UnfilterMode.LEGACY, []))
    dock = types.SimpleNamespace(current_layer=source, filter_mate_app=app, _fm_modules=None, _unfilter_menu=menu)
    watcher = tips.ActionTips.__new__(tips.ActionTips)
    watcher._dock = dock
    assert watcher.text_for("pushButton_action_unfilter") == "Remove the filters of communes, roads"
    dock._unfilter_menu = types.SimpleNamespace(choice=lambda: (tips.UnfilterMode.MENU, ["roads", "dem"]))
    assert watcher.text_for("pushButton_action_unfilter") == "Choose the filters to remove: roads, dem"


def test_a_panel_that_has_the_buttons_is_named(tips, monkeypatch):
    modules = types.SimpleNamespace(active_id=lambda: "m1", modules=lambda: [{"id": "m1", "title": "Zones"}])
    dock = types.SimpleNamespace(current_layer=None, filter_mate_app=None, _fm_modules=modules)
    watcher = tips.ActionTips.__new__(tips.ActionTips)
    watcher._dock = dock
    assert watcher.text_for("pushButton_action_filter") == "Filter the panel Zones"
    assert watcher.text_for("pushButton_action_unfilter") == "Remove the filter of the panel Zones"
