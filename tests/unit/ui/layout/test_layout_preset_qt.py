# -*- coding: utf-8 -*-
"""The layout named after what there is, and a layout chosen put in place (ui/layout/layout_preset.py): on a dock of
the test whose configuration is a dict and whose sections move in a store of the test; the rows of the settings of
the layouts in a real tree of Qt."""
import importlib
import os
import sys
import types
from pathlib import Path

import pytest

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore = importlib.import_module(BINDING + ".QtCore")
QtGui = importlib.import_module(BINDING + ".QtGui")
ROOT = Path(__file__).resolve().parents[4]
PACKAGE = "filter_mate_layout_preset"

AB = "APP.DOCKWIDGET.ACTION_BAR_POSITION"
HEADERS = "APP.DOCKWIDGET.SECTION_HEADERS"
SIZING = "APP.DOCKWIDGET.PANEL_SIZING"
NAME = "APP.DOCKWIDGET.LAYOUT_PRESET"


@pytest.fixture(scope="module")
def module():
    names = {"qgis": types.ModuleType("qgis"), "qgis.PyQt": types.ModuleType("qgis.PyQt"),
             "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui, "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in names}
    sys.modules.update(names)
    for suffix in ("", ".core", ".core.domain", ".ui", ".ui.layout"):  # their __init__ not run: pure Python
        package = types.ModuleType(PACKAGE + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        sys.modules[package.__name__] = package
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    try:
        yield importlib.import_module(PACKAGE + ".ui.layout.layout_preset")
    finally:
        for name, before in saved.items():
            if before is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = before


def _leaf(config, path):
    node = config
    for part in path.split(".")[:-1]:
        node = node.get(part, {})
    return node.get(path.split(".")[-1])


def _set(config, path, value):
    node = config
    *parents, leaf = path.split(".")
    for part in parents:
        node = node.setdefault(part, {})
    node[leaf] = value


class Manager:
    """ConfigModelManager.apply_settings: each value written, and what the configuration tree then hears."""

    def __init__(self, dock, layout_preset):
        self.dock, self.layout_preset = dock, layout_preset
        self.calls, self.fail = [], False

    def apply_settings(self, values):
        if self.fail:
            raise RuntimeError("the settings could not be applied")
        self.calls.append((dict(values), self.layout_preset.naming(), self.layout_preset._putting))
        for path, value in values.items():
            _set(self.dock.CONFIG_DATA, path, value)
        # an edit of a setting of the layout names it again (the controller, here at once): never while the panel
        # names it or puts one in place
        assert self.layout_preset.refresh(self.dock) is None
        return list(values)


class Panels:
    """SectionPanels as much as the layouts use it: which sections are apart, which can still leave the dock."""

    def __init__(self, apart=(), movable=True):
        self.apart, self.movable, self.moves = list(apart), movable, []

    def detached(self):
        return tuple(self.apart)

    def in_window(self, _key):
        return False

    def can_detach(self, key):
        return self.movable and key in ("agent", "filtering") and key not in self.apart

    def detach_all(self):
        self.moves.append("detach_all")
        self.apart, self.movable = ["agent", "filtering"], False

    def stack_short(self):
        self.moves.append("stack_short")

    def attach_all(self, window=True):
        self.moves.append(("attach_all", window))
        self.apart, self.movable = [], True


@pytest.fixture
def dock(module):
    view = types.SimpleNamespace(hidden=0)
    view.hide_rows = lambda: setattr(view, "hidden", view.hidden + 1)
    dock = types.SimpleNamespace(CONFIG_DATA={"APP": {"DOCKWIDGET": {"LAYOUT_PRESET": {"value": "classic"}}}},
                                 widgets_initialized=True, _fm_panels=Panels(), config_view=view)
    dock._config_model_manager = Manager(dock, module)
    return dock


def _name(dock):
    value = _leaf(dock.CONFIG_DATA, NAME)
    return value.get("value") if isinstance(value, dict) else value


def test_the_name_written_is_the_layout_there_is(module, dock):
    assert module.refresh(dock) is None  # classic, as written
    assert dock._config_model_manager.calls == [] and dock.config_view.hidden == 1
    _set(dock.CONFIG_DATA, AB, "sections")
    assert module.refresh(dock) == "hybrid" and _name(dock) == "hybrid"
    assert dock._config_model_manager.calls == [({NAME: "hybrid"}, True, False)]  # the panel naming it
    assert module.naming() is False


def test_a_section_taken_out_by_hand_is_custom_and_back_it_is_the_layout_again(module, dock):
    dock._fm_panels.apart = ["filtering"]
    assert module.refresh(dock) == "custom"
    dock._fm_panels.apart = []
    assert module.refresh(dock) == "classic"


def test_every_section_apart_with_their_own_buttons_is_separate_panels(module, dock):
    _set(dock.CONFIG_DATA, AB, "sections")
    dock._fm_panels = Panels(apart=["agent", "filtering"], movable=False)
    assert module.refresh(dock) == "panels"
    _set(dock.CONFIG_DATA, AB, "bottom")  # one bar for all: no layout has it
    assert module.refresh(dock) == "custom"


def test_separate_panels_put_in_place_sets_then_moves_then_names(module, dock):
    assert module.put(dock, "panels") == "panels"
    calls = dock._config_model_manager.calls
    assert calls[0] == ({AB: "sections"}, False, True)  # the settings while it is put: not named meanwhile
    assert calls[-1] == ({NAME: "panels"}, True, False) and len(calls) == 2
    assert dock._fm_panels.moves == ["detach_all"] and _name(dock) == "panels"


def test_separate_panels_chosen_again_only_puts_agent_with_filtering_when_the_column_is_short(module, dock):
    _set(dock.CONFIG_DATA, AB, "sections")
    _set(dock.CONFIG_DATA, NAME, "panels")
    dock._fm_panels = Panels(apart=["agent", "filtering"], movable=False)
    module.put(dock, "panels")
    assert dock._fm_panels.moves == ["stack_short"] and _name(dock) == "panels"
    dock._fm_panels = Panels()
    module.put(dock, "classic")
    assert dock._fm_panels.moves == []


def test_classic_put_back_brings_the_sections_back_but_the_panels_window(module, dock):
    _set(dock.CONFIG_DATA, AB, "sections")
    _set(dock.CONFIG_DATA, SIZING, "manual")
    _set(dock.CONFIG_DATA, NAME, "custom")  # every section apart, their heights left as set
    dock._fm_panels = Panels(apart=["agent", "filtering"], movable=False)
    assert module.put(dock, "classic") == "classic"
    assert dock._config_model_manager.calls[0] == ({AB: "bottom"}, False, True)  # the heights left as they are
    assert dock._fm_panels.moves == [("attach_all", False)]


def test_custom_puts_nothing_and_the_name_says_what_there_is(module, dock):
    _set(dock.CONFIG_DATA, NAME, "custom")
    assert module.put(dock, "custom") == "classic"
    assert dock._config_model_manager.calls == [({NAME: "classic"}, True, False)] and dock._fm_panels.moves == []


def test_separate_panels_without_a_section_that_can_leave_is_hybrid(module, dock):
    dock._fm_panels = None
    assert module.put(dock, "panels") == "hybrid"
    _set(dock.CONFIG_DATA, HEADERS, "stacked")
    assert module.put(dock, "hybrid") is None  # named so already
    assert _leaf(dock.CONFIG_DATA, HEADERS) == "rail" and _name(dock) == "hybrid"


def test_nothing_is_named_before_the_panel_is_ready_or_when_the_change_fails(module, dock):
    _set(dock.CONFIG_DATA, AB, "sections")
    dock.widgets_initialized = False
    assert module.refresh(dock) is None and _name(dock) == "classic"
    dock.widgets_initialized = True
    dock._config_model_manager.fail = True
    assert module.refresh(dock) is None and _name(dock) == "classic" and module.naming() is False


@pytest.mark.parametrize("apart, movable, place", [
    ((), True, "dock"), (("filtering",), True, "as_now"), (("agent", "filtering"), False, "panels"), ((), False, ""),
])
def test_where_the_sections_are(module, apart, movable, place):
    assert module.place_of(Panels(apart=apart, movable=movable)) == place
    assert module.place_of(None) == ""


def _tree(module, value):
    """A configuration tree of Qt: APP > DOCKWIDGET with the settings of the layouts and one other, its model set
    after the hider, as the panel sets a model again."""
    model = QtGui.QStandardItemModel()
    app = QtGui.QStandardItem("APP")
    dock_item = QtGui.QStandardItem("Dock")
    dock_item.setData("DOCKWIDGET", QtCore.Qt.ItemDataRole.UserRole)  # shown under its _display_name
    app.appendRow([dock_item, QtGui.QStandardItem()])
    model.invisibleRootItem().appendRow([app, QtGui.QStandardItem()])
    keys = ["LAYOUT_PRESET", "ACTION_BAR_POSITION", "SECTION_HEADERS", "DOCK_POSITION", "PANEL_SIZING"]
    for key in keys:
        dock_item.appendRow([QtGui.QStandardItem(key), QtGui.QStandardItem("")])
    config = {"APP": {"DOCKWIDGET": {"LAYOUT_PRESET": {"value": value}}}}
    view = QtWidgets.QTreeView()
    view.row_hider = lambda tree: module.hide_rows(tree, config)
    view.setModel(model)
    module.hide_rows(view, config)
    return view, dock_item, keys, config


@pytest.mark.parametrize("value, hidden", [("classic", True), ("panels", True), ("custom", False)])
def test_the_settings_of_the_layouts_show_in_the_tree_only_with_a_custom_one(module, value, hidden):
    view, dock_item, keys, config = _tree(module, value)
    shown = {key: not view.isRowHidden(row, dock_item.index()) for row, key in enumerate(keys)}
    assert shown == {"LAYOUT_PRESET": True, "ACTION_BAR_POSITION": not hidden, "SECTION_HEADERS": not hidden,
                     "DOCK_POSITION": True, "PANEL_SIZING": not hidden}
    config["APP"]["DOCKWIDGET"]["LAYOUT_PRESET"]["value"] = "custom" if hidden else "hybrid"
    module.hide_rows(view, config)  # the name changed: the rows follow
    assert view.isRowHidden(1, dock_item.index()) is not hidden
