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
    assert tips.unfilter_tip(mode.ACTIVE, ["roads"]) == "Remove the filter of roads"
    assert (tips.unfilter_tip(mode.ACTIVE, ["roads"], True)
            == "Remove the filter of roads\nRight-click to choose other layers")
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


class _Combo:
    def __init__(self, ids):
        self.ids = ids

    def count(self):
        return len(self.ids)

    def itemCheckState(self, index):  # noqa: N802 - Qt name
        return QtCore.Qt.CheckState.Checked

    def itemData(self, index, role):  # noqa: N802 - Qt name
        return {"layer_id": self.ids[index]}


def _filtering_dock(tips, checked=(), predicates=("intersects",), predicates_on=True, filtered=(), kinds=None,
                    unfilter=None):
    kinds = kinds or {}
    names = {"c": "communes", "r": "roads", "d": "dem", "b": "buildings"}
    project_layers = {layer_id: {"infos": {"layer_name": name, "layer_provider_type": kinds.get(layer_id, "ogr")}}
                      for layer_id, name in names.items()}
    layers = {layer_id: types.SimpleNamespace(subsetString=lambda f=layer_id in filtered: '"a" = 1' if f else "")
              for layer_id in names}
    return types.SimpleNamespace(
        current_layer=types.SimpleNamespace(name=lambda: "communes", id=lambda: "c"), _fm_modules=None,
        PROJECT_LAYERS=project_layers, PROJECT=types.SimpleNamespace(mapLayer=layers.get),
        widgets={"FILTERING": {"LAYERS_TO_FILTER": {"WIDGET": _Combo(list(checked))}}},
        pushButton_checkable_filtering_geometric_predicates=types.SimpleNamespace(isChecked=lambda: predicates_on),
        comboBox_filtering_geometric_predicates=types.SimpleNamespace(checkedItems=lambda: list(predicates)),
        _unfilter_menu=types.SimpleNamespace(choice=lambda: unfilter or (tips.UnfilterMode.NONE, [], False)))


def _watcher(tips, dock):
    watcher = tips.ActionTips.__new__(tips.ActionTips)
    watcher._dock = dock
    return watcher


def test_the_filter_of_filtering_names_the_layers_checked_as_the_click_reads_them(tips):
    """The layers checked in the combo box (the task syncs it before it runs), raster targets too (the coverage
    controller clips them)."""
    dock = _filtering_dock(tips, checked=("r", "d"), kinds={"d": "raster"})
    assert _watcher(tips, dock).text_for("pushButton_action_filter") == \
        "Filter communes and the layers it filters: roads, dem"


def test_without_geometric_predicates_filter_names_the_source_alone(tips):
    """Review of lot 6c: the task filters the targets only with the predicates on and one predicate at least."""
    watcher = _watcher(tips, _filtering_dock(tips, checked=("r",), predicates_on=False))
    assert watcher.text_for("pushButton_action_filter") == "Filter communes"
    watcher = _watcher(tips, _filtering_dock(tips, checked=("r",), predicates=()))
    assert watcher.text_for("pushButton_action_filter") == "Filter communes"


def test_a_raster_source_keeps_the_tooltip_of_the_buttons(tips):
    """Its Filter goes to the coverage controller, not to the vector task."""
    watcher = _watcher(tips, _filtering_dock(tips, checked=("r",), kinds={"c": "raster"}, filtered=("c",)))
    assert watcher.text_for("pushButton_action_filter") == ""


def test_unfilter_says_what_its_controller_would_do(tips):
    """Whichever panel has the buttons: the active layer, or the choice of the layers."""
    mode = tips.UnfilterMode
    dock = _filtering_dock(tips, unfilter=(mode.ACTIVE, ["communes"], False))
    assert _watcher(tips, dock).text_for("pushButton_action_unfilter") == "Remove the filter of communes"
    dock = _filtering_dock(tips, unfilter=(mode.MENU, ["roads", "dem"], False))
    assert _watcher(tips, dock).text_for("pushButton_action_unfilter") == "Choose the filters to remove: roads, dem"
    assert _watcher(tips, _filtering_dock(tips)).text_for("pushButton_action_unfilter") == ""


def test_a_panel_that_has_the_buttons_is_named(tips):
    modules = types.SimpleNamespace(active_id=lambda: "m1", modules=lambda: [{"id": "m1", "title": "Zones"}])
    dock = types.SimpleNamespace(current_layer=None, _fm_modules=modules)
    watcher = _watcher(tips, dock)
    assert watcher.text_for("pushButton_action_filter") == "Filter the panel Zones"
    modules.served_titles = lambda: ["Zones", "Trees"]  # two panels that act as one
    assert watcher.text_for("pushButton_action_filter") == "Filter the panels Zones, Trees"
    dock._fm_modules = types.SimpleNamespace(active_id=lambda: "m3", modules=lambda: [{"id": "m3", "title": ""}])
    assert watcher.text_for("pushButton_action_filter") == ""  # never the internal id


def test_a_click_the_layout_editor_holds_keeps_the_tooltip_of_the_buttons(tips):
    dock = _filtering_dock(tips, checked=("r",))
    dock._fm_layout_editor = types.SimpleNamespace(blocks_action=lambda command: True)
    assert _watcher(tips, dock).text_for("pushButton_action_filter") == ""


def test_filter_off_in_panels_that_filter_directly_says_why(tips, monkeypatch):
    shown = []
    monkeypatch.setattr(tips.QToolTip, "showText", staticmethod(lambda pos, text, *rest: shown.append(text)))
    dock = _dock()
    state = {"idle": True}
    dock._fm_modules = types.SimpleNamespace(direct_idle=lambda: state["idle"])
    watcher = tips.ActionTips(dock)
    monkeypatch.setattr(watcher, "text_for", lambda name: "Filter the panel Zones")
    dock.pushButton_action_filter.setEnabled(False)
    dock.pushButton_action_unfilter.setEnabled(False)
    _hover(dock.pushButton_action_filter)
    assert shown == ["These panels filter at each choice: nothing waits for Filter."]
    _hover(dock.pushButton_action_unfilter)  # off for another reason: its own tooltip
    state["idle"] = False
    _hover(dock.pushButton_action_filter)  # off because it is busy, or has nothing to filter: its own tooltip
    assert len(shown) == 1
    dock.pushButton_action_filter.setEnabled(True)
    _hover(dock.pushButton_action_filter)
    assert shown[-1] == "Filter the panel Zones"
    del dock._fm_modules  # a dock without panels
    dock.pushButton_action_filter.setEnabled(False)
    _hover(dock.pushButton_action_filter)
    assert len(shown) == 2
