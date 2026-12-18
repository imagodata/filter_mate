# -*- coding: utf-8 -*-
"""The two halves of the dock chosen separately, on the real sections of a minimal dock (ui/layout/duo_view.py)."""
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
PACKAGE = "filter_mate_panels_apart"
A, B, C, D = "module_m1", "module_m2", "module_m3", "module_m4"


class Settings:
    held = {}

    def value(self, key, default=None, **_options):
        return self.held.get(key, default)

    def setValue(self, key, value):  # noqa: N802 - Qt name
        self.held[key] = value


@pytest.fixture(scope="module")
def loaded():
    names = {"qgis": types.ModuleType("qgis"), "qgis.PyQt": types.ModuleType("qgis.PyQt"),
             "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui, "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in names}
    sys.modules.update(names)
    for suffix in ("", ".core", ".core.modules", ".ui", ".ui.widgets", ".ui.styles", ".ui.layout", ".ui.controllers"):
        package = types.ModuleType(PACKAGE + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        sys.modules[package.__name__] = package
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    found = types.SimpleNamespace(app=app, **{
        name: importlib.import_module(f"{PACKAGE}.ui.layout.{module}") for name, module in (
            ("chrome", "dock_chrome"), ("view", "duo_view"), ("layout", "mockup_layout"), ("room", "stack_room"),
            ("sections", "section_registry"))})
    yield found
    for name in [name for name in sys.modules if name.startswith(PACKAGE)]:
        del sys.modules[name]
    for name, module in saved.items():
        if module is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = module


class Modules:
    """What the panels are told."""

    def __init__(self):
        self.opened, self.changes = [], 0

    def section_opened(self, key):
        self.opened.append(key)

    def halves_changed(self):
        self.changes += 1

    def can_move_section(self, key):
        return key.startswith("module_")


@pytest.fixture
def dock(loaded, monkeypatch):
    Settings.held = {loaded.view.APART_KEY: True}
    monkeypatch.setattr(loaded.view, "QSettings", Settings)
    monkeypatch.setattr(loaded.layout, "lay_out_rows", lambda _dock: None)
    monkeypatch.setattr(loaded.room, "_project_key", lambda: "")
    holder = QtWidgets.QDockWidget()
    holder._icon_manager = types.SimpleNamespace(is_dark_mode=False, set_button_icon=lambda *_args: None)
    holder.CONFIG_DATA = {"APP": {"DOCKWIDGET": {"SECTION_HEADERS": "rail"}}}
    contents = holder.dockWidgetContents = QtWidgets.QWidget(holder)
    contents.setObjectName("dockWidgetContents")
    holder.setWidget(contents)
    column = QtWidgets.QVBoxLayout(contents)
    splitter = holder.splitter_main = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical, contents)
    column.addWidget(splitter)
    holder.frame_exploring = QtWidgets.QFrame()
    QtWidgets.QVBoxLayout(holder.frame_exploring)
    splitter.addWidget(holder.frame_exploring)
    below = QtWidgets.QWidget()
    boxed = QtWidgets.QVBoxLayout(below)
    holder.toolBox_tabTools = QtWidgets.QToolBox(below)
    boxed.addWidget(holder.toolBox_tabTools)
    splitter.addWidget(below)
    for name in ("FILTERING", "EXPORTING", "CONFIGURATION"):
        page = QtWidgets.QWidget()
        setattr(holder, name, page)
        holder.toolBox_tabTools.addItem(page, name)
    holder._fm_modules = Modules()
    holder.resize(400, 900)
    holder.show()
    sections = holder._fm_sections = loaded.chrome.DockSections(holder)
    registry = loaded.sections.REGISTRY

    def add(key, title, stack):
        if registry.get(key) is None:
            registry.add(loaded.sections.Section(key, title, "filter_multi.png", stack, True))
        page = QtWidgets.QWidget()
        page.setMinimumHeight(50)
        sections.add_section(registry.get(key), page)
    for key, title, stack in ((A, "A", "top"), (B, "B", "bottom"), (C, "C", "top"), (D, "D", "bottom")):
        add(key, title, stack)
    if "agent" not in sections._pages:
        sections.add_section(registry.get("agent"), QtWidgets.QWidget())
    settle(loaded)
    yield types.SimpleNamespace(sections=sections, view=sections.view, modules=holder._fm_modules,
                                open=lambda *keys: [sections.view.choose(key) for key in keys] and settle(loaded),
                                shown=lambda: sections.view._open_keys(), settle=lambda: settle(loaded))
    for key in (A, B, C, D):
        if key in sections._pages:
            sections.remove_section(key)
    holder.close()
    holder.deleteLater()
    settle(loaded)


def settle(loaded):
    for _ in range(5):
        loaded.app.processEvents()


def test_a_tab_changes_its_half_alone(dock):
    dock.open(A, B)
    assert dock.view.apart and dock.shown() == (A, B)
    dock.open(C)
    assert dock.shown() == (C, B)
    dock.open("exploring")
    assert dock.shown() == ("exploring", B) and not dock.sections.together()
    dock.open("filtering")
    assert dock.shown() == ("exploring", "filtering") and dock.sections.together()


def test_exporting_gives_the_panels_back_as_they_were(dock):
    dock.open(A, B, "exporting")
    assert dock.shown() == (None, "exporting")
    dock.open("exporting")
    assert dock.shown() == (A, B)
    dock.open(A)  # folded
    assert dock.shown() == (None, B)
    dock.open("exporting", "exporting")
    assert dock.shown() == (None, B)
    dock.open(A)
    assert dock.shown() == (A, B)


def test_agent_gives_the_panels_back_by_its_cross_or_by_a_tab(dock):
    dock.open(A, B, "agent")
    assert dock.shown() == ("agent", B)
    dock.view.place_agent("whole")
    assert dock.shown() == ("agent", None)
    dock.view.place_agent("close")
    assert dock.shown() == (A, B)
    dock.open("agent")
    dock.view.place_agent("whole")
    dock.open(C)
    assert dock.shown() == (C, B)


def test_the_list_names_the_panels_whose_row_is_hidden(dock):
    def listed():
        menu = dock.view.row.more_menu()
        names = [action.objectName() for action in menu.actions() if action.objectName()]
        menu.deleteLater()
        return names
    dock.open(A, B)
    assert "action_duo_" + D not in listed()  # its own row shows it
    dock.open("exporting")
    assert "action_duo_" + D in listed() and "action_duo_" + B in listed()


def test_the_panels_that_work_together_are_told_each_time_they_change(dock):
    dock.open(A, B)
    told = dock.modules.changes
    dock.open(B, B)  # folded, then open: the same two
    assert dock.modules.changes == told
    dock.open(C)
    assert dock.modules.changes == told + 1
    dock.sections.set_headers("rails")
    dock.settle()
    assert dock.modules.changes == told + 2 and not dock.view.apart
    assert dock.view.working({A: D, D: A}) == {A: D, D: A}


def test_a_duo_with_a_panel_out_of_the_dock_stays_one(dock):
    raised = []
    dock.sections.raise_detached = raised.append
    dock.sections.set_duos({A: D})
    dock.open(C, B)
    dock.sections.detached.add(D)
    dock.sections.refresh_rails()
    dock.settle()
    told = dock.modules.changes
    dock.open(A)
    assert raised == [D] and dock.view.working({A: D, D: A}) == {A: D, D: A}
    assert dock.modules.changes == told + 1
    dock.sections.detached.discard(D)


def test_exploring_back_from_its_own_panel_takes_the_place_of_none(dock):
    dock.open("exploring", "filtering")
    dock.sections.detached.add("exploring")
    dock.sections._pages["exploring"].hide()
    dock.open(A)
    assert dock.shown() == (A, "filtering")
    dock.sections.detached.discard("exploring")
    dock.sections.place_top("exploring")
    dock.settle()
    assert dock.shown() == (A, "filtering")


def test_a_section_out_of_the_dock_comes_back_by_either_row(dock):
    dock.sections.detached.add("filtering")
    assert dock.view._takes("filtering", "top") and dock.view._takes("filtering", "bottom")
    assert not dock.view._takes("exporting", "top")  # in the dock: not a panel to move
    assert dock.view._takes(A, "bottom")
    dock.sections.detached.discard("filtering")


def test_closing_the_chain_under_agent_keeps_the_panel_below(dock):
    dock.open(A, B, "agent")
    dock.view.set_apart(False)
    dock.settle()
    assert dock.shown() == ("agent", B) and not dock.view.apart
    assert Settings.held[dock.view.set_apart.__globals__["APART_KEY"]] is False


def test_closing_the_chain_brings_the_pair_of_the_panel_above(dock):
    dock.sections.set_duos({A: B})
    dock.open(A, D)
    dock.view.set_apart(False)
    dock.settle()
    assert dock.shown() == (A, B)
    dock.view.set_apart(True)
    dock.open(C)
    assert dock.shown() == (C, B)
