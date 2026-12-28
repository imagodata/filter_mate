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
    before = set(app.topLevelWidgets())
    found = types.SimpleNamespace(app=app, **{
        name: importlib.import_module(f"{PACKAGE}.ui.layout.{module}") for name, module in (
            ("chrome", "dock_chrome"), ("view", "duo_view"), ("layout", "mockup_layout"), ("room", "stack_room"),
            ("sections", "section_registry"))})
    yield found
    # The docks of this module, and their timers (the room of the stacks waits a few seconds), go before the package:
    # a timer of theirs firing in the next module would import from a package gone, and PyQt5 aborts
    for widget in [widget for widget in app.topLevelWidgets() if widget not in before]:
        for timer in widget.findChildren(QtCore.QTimer):
            timer.stop()
        widget.close()
        widget.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()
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


class Criteria:
    """What the custom panels choose: one criterion in the panel A, as the band says it."""

    def __init__(self):
        self.found = {A: [types.SimpleNamespace(row_id="w1", text="cafe")]}

    def every(self):
        return self.found

    def title(self, key):
        return key

    def figures(self, _keys, only=False):
        return "1 chosen"

    def is_busy(self):
        return False

    def clear(self, _key):
        self.found = {}


def lend_the_band(dock):
    """What NativeDuo lends to the dock: a widget in the slot of the band of EXPLORING and FILTERING."""
    dock.view.slot.layout().addWidget(QtWidgets.QLabel("band of EXPLORING and FILTERING"))
    dock.view.criteria = Criteria()
    dock.view.refresh()


def whole_dock(dock):
    """AGENT has the whole dock: nothing below, no band, and a line with its name only."""
    view, sections = dock.view, dock.sections
    assert dock.shown() == ("agent", None), dock.shown()
    assert sections._toolbox.currentWidget() is sections._nothing
    assert view.lower_line.isHidden() and view.lower_row.isHidden() and not view.keeps_below
    assert view.band.isHidden() and view.slot.isHidden()
    line = view.upper_line
    assert line.isVisible() and line.title.text() == "AGENT"
    assert line.menu_button.isHidden() and line.fold_button.isHidden()
    assert not any(hasattr(line, name) for name in ("above", "whole", "close_button"))
    assert [button for button in line.findChildren(QtWidgets.QPushButton) if not button.isHidden()] == []


# what prepares each situation, the clicks that bring it with the chain open and with it closed, and what shows
SITUATIONS = {
    "two custom panels": (lambda dock: dock.sections.set_duos({A: B}), (A, B), (A,), (A, B)),
    "exploring and filtering": (lambda dock: None, (), ("exploring",), ("exploring", "filtering")),
    "a panel above filtering": (lambda dock: dock.sections.set_duos({}, {A}), (A,), (A,), (A, "filtering")),
}


@pytest.mark.parametrize("closed", [False, True], ids=["chain open", "chain closed"])
@pytest.mark.parametrize("situation", SITUATIONS)
def test_agent_takes_the_whole_dock_and_gives_back_what_was_there(dock, situation, closed):
    """Asked on 21/12/2026: AGENT is always on the whole dock. Its button again, or a tab, gives the panels back."""
    prepare, apart, together, expected = SITUATIONS[situation]
    prepare(dock)
    if closed:
        dock.view.set_apart(False)
    dock.sections.refresh_rails()
    dock.settle()
    dock.open(*(together if closed else apart))
    lend_the_band(dock)
    assert dock.shown() == expected
    dock.open("agent")  # the button of AGENT in the row
    whole_dock(dock)
    dock.open("agent")
    assert dock.shown() == expected
    dock.open("agent")
    whole_dock(dock)
    dock.open(expected[0])  # a tab
    assert dock.shown() == expected


def test_the_band_of_criteria_is_not_shown_under_agent(dock):
    dock.sections.set_duos({A: B})
    dock.view.set_apart(False)
    dock.settle()
    dock.open(A)
    lend_the_band(dock)
    assert dock.view.band.isVisible()
    dock.open("agent")
    assert dock.view.band.isHidden() and dock.view.criteria.found  # nothing lost: what is chosen stays chosen
    dock.open("agent")
    assert dock.view.band.isVisible()


def test_the_slot_of_the_band_of_exploring_and_filtering_is_not_shown_under_agent(dock):
    dock.view.set_apart(False)
    dock.settle()
    dock.open("exploring")
    lend_the_band(dock)
    assert dock.view.slot.isVisible()
    dock.open("agent")
    assert dock.view.slot.isHidden() and not dock.view.filter_in_view()
    assert dock.sections.acting_key() is None  # Filter has nothing to keep: the buttons do not act for FILTERING
    dock.open("agent")
    assert dock.view.slot.isVisible()


def test_agent_gives_back_a_half_the_user_folded_still_folded(dock):
    dock.open(A, B, A)  # the half above folded
    assert dock.shown() == (None, B)
    dock.open("agent")
    whole_dock(dock)
    dock.open("agent")
    assert dock.shown() == (None, B)
    dock.open(A, B)  # the half below folded
    assert dock.shown() == (A, None)
    dock.open("agent")
    whole_dock(dock)
    dock.open("agent")
    assert dock.shown() == (A, None)


def test_agent_opened_by_code_takes_the_whole_dock_too(dock):
    """Whoever opens AGENT (a click, its own code, another controller): the lower stack shows nothing."""
    dock.open(A, B)
    dock.sections.open_top("agent")
    dock.settle()
    whole_dock(dock)
    dock.sections.open_top(C)
    dock.settle()
    assert dock.shown() == (C, B)


def test_a_panel_opened_by_code_under_agent_waits_and_comes_back_with_it_apart(dock):
    dock.open(A, B, "agent")
    changes = []
    dock.sections._toolbox.currentChanged.connect(changes.append)
    dock.sections.open_section(D)  # as the agent, or another controller, opens one
    dock.settle()
    whole_dock(dock)
    assert dock.view.showing() == (A, D) and len(changes) == 2  # the page, then nothing: it did not loop
    dock.open("agent")
    assert dock.shown() == (A, D)


def test_a_panel_opened_by_code_under_agent_waits_and_comes_back_with_the_chain_closed(dock):
    dock.sections.set_duos({A: B})
    dock.view.set_apart(False)
    dock.settle()
    dock.open(A)
    dock.open("agent")
    dock.sections.open_section(D)
    dock.settle()
    whole_dock(dock)
    dock.open("agent")
    assert dock.shown() == (None, D) and dock.view._last == D  # D opens alone: A is not part of its tab
    dock.open(A)
    assert dock.shown() == (A, B)


def test_filtering_opened_by_code_under_agent_waits_too(dock):
    dock.view.set_apart(False)
    dock.settle()
    dock.open("exploring", "agent")
    dock.sections.open_section("filtering")
    dock.settle()
    whole_dock(dock)
    dock.open("exploring")
    assert dock.shown() == ("exploring", "filtering")


@pytest.mark.parametrize("page", ["exporting", "configuration"])
@pytest.mark.parametrize("closed", [False, True], ids=["chain open", "chain closed"])
def test_a_page_that_takes_the_dock_opened_by_code_under_agent_is_seen_and_agent_gives_way(dock, page, closed):
    """The link of the agent to a setting opens CONFIGURATION from its own thread: the user must see it."""
    dock.sections.set_duos({A: B})
    if closed:
        dock.view.set_apart(False)
        dock.settle()
    dock.open(A, "agent") if closed else dock.open(A, B, "agent")
    dock.sections.open_section(page)
    dock.settle()
    assert dock.shown() == (None, page) and dock.sections._pages[page].isVisible()
    assert not dock.sections._pages["agent"].isVisible()
    dock.open(page)  # its button again: the panels as they were
    assert dock.shown() == (A, B)


def test_a_panel_opened_under_agent_while_a_session_of_the_layout_edits_is_seen(dock):
    """The session brings the panels it edits into view (``show_exit``): AGENT gives way, nothing waits."""
    dock.open(A, B, "agent")
    dock.sections._dock._fm_layout_editor = types.SimpleNamespace(
        editing=True, edited_duo=lambda: (), host_of=lambda _key: None)
    try:
        dock.sections.open_section(D)
        dock.settle()
        assert dock.shown() == (None, D)
    finally:
        del dock.sections._dock._fm_layout_editor


def test_a_session_begun_under_agent_gives_the_dock_back_before_it_opens_what_it_edits(dock):
    """``LayoutEditor.begin_panel`` opens the sections before the session is editing: AGENT leaves first, or the panel
    waits and the session edits what nobody sees (review of 21/12/2026)."""
    dock.view.set_apart(False)
    dock.settle()
    dock.open(D, "agent")
    assert dock.sections.agent_has_the_dock()
    dock.sections.give_back_dock()
    dock.sections.open_section(D)  # what begin_panel does, the session not yet editing
    dock.sections._dock._fm_layout_editor = types.SimpleNamespace(
        editing=True, edited_duo=lambda: (), host_of=lambda _key: None)
    try:
        dock.sections.refresh_rails()  # then it is editing
        dock.settle()
        assert dock.shown() == (None, D) and not dock.sections.agent_has_the_dock()
    finally:
        del dock.sections._dock._fm_layout_editor


@pytest.mark.parametrize("closed", [False, True], ids=["chain open", "chain closed"])
def test_a_held_panel_removed_before_agent_leaves_gives_back_the_panel_that_was_below(dock, closed):
    """Review of 21/12/2026: the agent makes a panel, which waits, then deletes it: B was overwritten by it."""
    dock.sections.set_duos({A: B})
    if closed:
        dock.view.set_apart(False)
        dock.settle()
        dock.open(A)
    else:
        dock.open(A, B)
    dock.open("agent")
    dock.sections.open_section(D)
    dock.settle()
    dock.sections.remove_section(D)
    dock.settle()
    dock.open("agent")
    assert dock.shown() == (A, B)


@pytest.mark.parametrize("closed", [False, True], ids=["chain open", "chain closed"])
def test_agent_moved_to_its_own_panel_gives_back_the_panels_it_held(dock, closed):
    """Review of 21/12/2026: the lower stack was empty, EXPLORING (and FILTERING) came in the place of the panels."""
    panels = importlib.import_module(PACKAGE + ".ui.layout.section_panels")
    dock.sections.set_duos({A: B})
    if closed:
        dock.view.set_apart(False)
        dock.settle()
        dock.open(A)
    else:
        dock.open(A, B)
    expected = dock.shown()
    dock.open("agent")
    owner = types.SimpleNamespace(_sections=lambda: dock.sections)
    try:
        assert panels.SectionPanels._out_of_dock(owner, "agent") is dock.sections._pages["agent"]
        dock.sections.refresh_rails()
        dock.settle()
        assert dock.shown() == expected
    finally:
        dock.sections.detached.discard("agent")
        dock.sections.place_top("agent")


def out_of_dock(dock, key):
    """``SectionPanels._out_of_dock``, the page of ``key`` leaving the dock for a panel of QGIS."""
    panels = importlib.import_module(PACKAGE + ".ui.layout.section_panels")
    owner = types.SimpleNamespace(_sections=lambda: dock.sections)
    return panels.SectionPanels._out_of_dock(owner, key)


def back_in_dock(dock, *keys):
    for key in keys:
        dock.sections.detached.discard(key)
        dock.sections.place_top(key) if key in ("agent", "exploring") else None


@pytest.mark.parametrize("closed", [False, True], ids=["chain open", "chain closed"])
def test_agent_moved_out_with_exploring_in_its_own_panel_still_gives_the_panels_back(dock, closed):
    """Review of 21/12/2026: the guard « EXPLORING is in the dock » was for ``rest_top`` (it opens EXPLORING); what
    AGENT held comes back all the same."""
    dock.sections.set_duos({A: B})
    assert out_of_dock(dock, "exploring") is not None
    dock.sections.refresh_rails()
    dock.settle()
    if closed:
        dock.view.set_apart(False)
        dock.settle()
        dock.open(A)
    else:
        dock.open(A, B)
    expected = dock.shown()
    assert expected[0] == A, expected
    dock.open("agent")
    whole_dock(dock)
    try:
        out_of_dock(dock, "agent")
        dock.sections.refresh_rails()
        dock.settle()
        assert dock.shown() == expected
    finally:
        back_in_dock(dock, "agent", "exploring")


@pytest.mark.parametrize("below", ["filtering", "exporting", "configuration"])
@pytest.mark.parametrize("mode", ["rails", "stacked"])
def test_agent_moved_out_without_the_row_of_tabs_leaves_exploring_above_what_was_below(dock, mode, below):
    """As on main: without the row of tabs (rails, stacked headers) nothing held a panel for AGENT; EXPLORING comes
    in its place, over EXPORTING and CONFIGURATION too."""
    dock.open("exploring")
    assert dock.sections.set_headers(mode)
    dock.settle()
    sections = dock.sections
    sections._toolbox.setCurrentWidget(sections._pages[below])
    dock.settle()
    sections.open_top("agent", by_user=True)
    dock.settle()
    try:
        out_of_dock(dock, "agent")
        sections.refresh_rails()
        dock.settle()
        assert dock.shown() == ("exploring", below)
    finally:
        back_in_dock(dock, "agent")
        sections.set_headers("rail")
        dock.settle()


def test_the_row_and_the_halves_are_told_when_a_panel_waits_above(dock):
    """Review of 21/12/2026: ``hold_above`` fitted nothing: the row named the old tab as the one to come back to and
    the halves were not told, as they are for a panel held below."""
    dock.sections.set_duos({A: B})
    dock.open(A, B, "agent")
    changes = dock.modules.changes
    dock.sections.open_section(C)
    dock.settle()
    assert dock.view.showing() == (C, B)
    assert dock.view.row._resting == C
    assert dock.modules.changes > changes


def test_the_row_names_the_tab_a_panel_that_waits_above_comes_back_to_with_the_chain_closed(dock):
    dock.view.set_apart(False)
    dock.settle()
    dock.sections.set_duos({A: B})
    dock.open("exploring", "agent")
    dock.sections.open_section(A)
    dock.settle()
    assert dock.view.row._resting == dock.view._last == A


@pytest.mark.parametrize("closed", [False, True], ids=["chain open", "chain closed"])
def test_filtering_turned_off_is_not_put_under_a_panel_that_waits_above(dock, closed):
    """Review of 21/12/2026: with FILTERING off the dock must not show its page when AGENT leaves."""
    dock.sections.set_duos({}, explorers=[C])
    if closed:
        dock.view.set_apart(False)
        dock.settle()
        dock.open(A)
    else:
        dock.open(A, B)
    assert dock.sections.set_section_shown("filtering", False)
    dock.settle()
    try:
        dock.open("agent")
        dock.sections.open_section(C)
        dock.settle()
        assert "filtering" not in dock.view.showing()
        dock.open("agent")
        assert dock.shown()[0] == C and dock.shown()[1] != "filtering"
        assert dock.sections._toolbox.currentWidget() is not dock.sections._pages["filtering"]
    finally:
        dock.sections.set_section_shown("filtering", True)


def test_filtering_in_its_own_panel_is_not_put_under_a_panel_that_waits_above(dock):
    """The panel that was below stays, and the lower stack is not asked for a page it does not hold."""
    dock.sections.set_duos({}, explorers=[C])
    dock.open(A, B)
    dock.sections.detached.add("filtering")
    dock.sections.refresh_rails()
    dock.settle()
    try:
        dock.open("agent")
        dock.sections.open_section(C)
        assert dock.view.showing() == (C, B)
        dock.open("agent")
        assert dock.shown() == (C, B)
    finally:
        dock.sections.detached.discard("filtering")


def held_above_filtering(dock):
    """A panel made above FILTERING while AGENT has the dock, FILTERING having been seen under EXPLORING."""
    told = []
    dock.view.on_explorer = told.append
    dock.sections.set_duos({}, explorers=[C])
    dock.view.set_apart(False)
    dock.settle()
    dock.open("exploring")
    del told[:]
    dock.open("agent")
    assert dock.sections.open_section(C) is False
    dock.settle()
    return told


def test_agent_moved_out_says_the_panel_that_waited_above_filtering_to_filtering(dock):
    told = held_above_filtering(dock)
    try:
        out_of_dock(dock, "agent")
        dock.sections.refresh_rails()
        dock.settle()
        assert dock.shown() == (C, "filtering") and told == [C]
    finally:
        back_in_dock(dock, "agent")


def test_the_dock_given_back_by_a_click_or_a_session_says_the_explorer_once(dock):
    told = held_above_filtering(dock)
    dock.sections.give_back_dock()  # ``begin_panel``, or a click on a section
    dock.settle()
    assert dock.shown() == (C, "filtering") and told == [C]
    dock.sections.give_back_dock()  # nothing is held now: it does not say it again
    assert told == [C]


def test_the_dock_given_back_to_the_panel_filtering_was_seen_under_says_nothing(dock):
    """The rule of leaving AGENT by its button: the layer the user or the agent gave FILTERING meanwhile stays."""
    told = []
    dock.view.on_explorer = told.append
    dock.sections.set_duos({}, explorers=[C])
    dock.view.set_apart(False)
    dock.settle()
    dock.open(C)
    assert told == [C]
    del told[:]
    dock.open("agent")
    dock.sections.give_back_dock()
    dock.settle()
    assert dock.shown() == (C, "filtering") and told == []


def test_a_click_on_the_mate_of_a_panel_in_its_own_panel_brings_the_other_one_under_agent(dock):
    """Review of 21/12/2026: duo A/B with B in a panel of QGIS, AGENT open: the user clicks B, A opens in the dock (as
    on main); the program doing it, A waits."""
    raised = []
    dock.sections.raise_detached = lambda key, by_user=False: raised.append((key, by_user))
    dock.sections.set_duos({A: B})
    dock.view.set_apart(False)
    dock.settle()
    dock.open(A)
    dock.sections.detached.add(B)
    dock.sections.refresh_rails()
    dock.settle()
    try:
        dock.open("exploring", "agent")
        dock.sections.open_section(B)  # by the program: A waits
        dock.settle()
        whole_dock(dock)
        dock.open("agent")
        dock.open("agent")
        assert dock.sections.open_section(B, by_user=True) is True  # a click
        dock.settle()
        assert dock.shown()[0] == A
        assert raised[-1] == (B, True)
    finally:
        dock.sections.detached.discard(B)


def test_a_section_chosen_in_the_rail_of_its_own_panel_brings_its_mate_as_a_click(dock):
    """``SectionPanels._note_open`` → ``pair``: the user picks a section in the rail of its panel of QGIS."""
    raised = []
    dock.sections.raise_detached = lambda key, by_user=False: raised.append((key, by_user))
    dock.sections.set_duos({A: B})
    dock.view.set_apart(False)
    dock.settle()
    dock.open(A)
    dock.sections.detached.add(B)
    dock.sections.refresh_rails()
    dock.settle()
    try:
        dock.open("exploring", "agent")
        dock.sections.pair(B, by_user=True)
        dock.settle()
        assert dock.shown()[0] == A
    finally:
        dock.sections.detached.discard(B)


@pytest.mark.parametrize("closed", [False, True], ids=["chain open", "chain closed"])
def test_a_panel_of_the_upper_stack_opened_by_code_under_agent_waits_and_comes_back(dock, closed):
    """Decided on 21/12/2026: what code opens under AGENT waits, whatever its stack (the agent makes a panel while its
    request is going on); a click of the user still takes the dock."""
    dock.sections.set_duos({A: B})
    if closed:
        dock.view.set_apart(False)
        dock.settle()
        dock.open(A)
    else:
        dock.open(A, B)
    expected = (C, None) if closed else (C, B)  # C goes alone with the chain closed, beside B with it open
    dock.open("agent")
    told = len(dock.modules.opened)
    assert dock.sections.open_section(C) is False  # it did not open
    dock.settle()
    whole_dock(dock)
    assert dock.modules.opened[told:] == [None]  # told what is true: nothing is open below
    dock.open("agent")
    assert dock.shown() == expected
    dock.open("agent")
    dock.open(A)  # a click on a tab takes the dock
    assert dock.shown() == (A, B)


@pytest.mark.parametrize("closed", [False, True], ids=["chain open", "chain closed"])
def test_coming_back_to_a_panel_that_waited_above_filtering_says_it_to_filtering(dock, closed):
    """Coordinator, 21/12/2026: the agent makes a panel above FILTERING while AGENT has the dock; when the user leaves
    AGENT, FILTERING shows under it for the first time: ``on_explorer`` is told once (``_say_explorer``), so that
    FILTERING takes the layer the panel reads at once. While it waits, the panel is what the dock comes back to."""
    told = []
    dock.view.on_explorer = told.append
    dock.sections.set_duos({}, explorers=[C])
    if closed:
        dock.view.set_apart(False)
        dock.settle()
    if closed:
        dock.open("exploring")  # the tab of EXPLORING and FILTERING (chain open, they are open already)
    assert dock.shown() == ("exploring", "filtering")
    del told[:]
    dock.open("agent")
    told_before = len(dock.modules.opened)
    assert dock.sections.open_section(C) is False  # made by code: it waits
    dock.settle()
    whole_dock(dock)
    assert told == []  # FILTERING is not under it yet: nothing to say
    assert dock.view.showing() == (C, "filtering")  # what the tool reads to find the panel that is open
    assert dock.view.served() == [C]  # and what the controller serves: it names it as the active one
    assert dock.modules.opened[told_before:] == [None]
    dock.open("agent")  # the user leaves AGENT by its tab
    assert dock.shown() == (C, "filtering")
    assert told == [C]
    dock.open("agent")
    dock.open("agent")  # and again: FILTERING stays under the same panel
    assert dock.shown() == (C, "filtering") and told == [C]


def test_a_panel_above_filtering_that_waits_brings_filtering_even_when_another_panel_was_below(dock):
    """Chosen separately, a panel made above FILTERING and opened by code under AGENT comes back with FILTERING, as the
    dock opens both when it makes one (``open_pair``), not with the panel that happened to be below."""
    told = []
    dock.view.on_explorer = told.append
    dock.sections.set_duos({}, explorers=[C])
    dock.open(A, B)
    del told[:]  # A was above FILTERING for a moment, on its way
    dock.open("agent")
    dock.sections.open_section(C)
    dock.settle()
    assert dock.view.showing() == (C, "filtering")
    dock.open("agent")
    assert dock.shown() == (C, "filtering") and told == [C]


@pytest.mark.parametrize("closed", [False, True], ids=["chain open", "chain closed"])
def test_coming_back_from_agent_to_the_same_panel_above_filtering_says_nothing(dock, closed):
    """The rule of ``_say_explorer``: the layer the user or the agent gave FILTERING meanwhile stays."""
    told = []
    dock.view.on_explorer = told.append
    dock.sections.set_duos({}, explorers=[C])
    if closed:
        dock.view.set_apart(False)
        dock.settle()
    dock.open(C)
    assert dock.shown() == (C, "filtering") and told == [C]
    del told[:]
    dock.open("agent")
    dock.open("agent")
    assert dock.shown() == (C, "filtering")
    assert told == []


def test_a_panel_above_filtering_opened_by_code_under_agent_comes_back_with_filtering(dock):
    dock.sections.set_duos({}, {A})
    dock.view.set_apart(False)
    dock.sections.refresh_rails()
    dock.settle()
    dock.open("exploring", "agent")
    dock.sections.open_section(A)
    dock.settle()
    whole_dock(dock)
    dock.open("agent")
    assert dock.shown() == (A, "filtering")


def test_a_panel_of_the_upper_stack_opened_apart_by_code_under_agent_waits(dock):
    dock.open(A, B, "agent")
    dock.sections.open_section(C)
    dock.settle()
    whole_dock(dock)
    assert dock.view.showing() == (C, B)
    dock.open("agent")
    assert dock.shown() == (C, B)


def test_the_user_opening_a_panel_while_agent_has_the_dock_takes_it(dock):
    dock.open(A, B, "agent")
    assert dock.sections.open_section(C, by_user=True) is True
    dock.settle()
    assert dock.shown() == (C, B)
    dock.open("agent")
    assert dock.sections.open_section(D, by_user=True) is True
    dock.settle()
    assert dock.shown() == (C, D)


def test_the_mate_of_a_panel_in_its_own_panel_is_held_under_agent_and_comes_back(dock):
    """``_bring_mate``: A is in a panel of QGIS, B its mate stays in the dock."""
    raised = []
    dock.sections.raise_detached = raised.append
    dock.sections.set_duos({A: B})
    dock.view.set_apart(False)
    dock.sections.detached.add(A)
    dock.sections.refresh_rails()
    dock.settle()
    dock.open("agent")
    dock.sections.open_section(A)  # A is raised in its panel, B is brought
    dock.settle()
    whole_dock(dock)
    assert raised == [A]
    dock.open("agent")
    assert dock.shown() == (None, B)
    dock.sections.detached.discard(A)


def test_agent_opened_over_a_page_that_takes_the_dock_shows_agent(dock):
    dock.open(A, B, "exporting", "agent")
    whole_dock(dock)
    dock.open("agent")
    assert dock.shown() == (A, B)


def test_a_click_on_a_panel_of_the_other_half_under_agent_gives_the_panels_back_and_shows_it(dock):
    dock.open(A, B, "agent")
    dock.view.choose(D)  # the list of the row names the panels of the half that has no row under AGENT
    dock.settle()
    assert dock.shown() == (A, D)


def test_closing_the_chain_under_agent_keeps_the_panel_below_for_the_way_back(dock):
    dock.open(A, B, "agent")
    dock.view.set_apart(False)
    dock.settle()
    whole_dock(dock)
    assert not dock.view.apart and dock.view._last == B
    assert Settings.held[dock.view.set_apart.__globals__["APART_KEY"]] is False
    dock.open("agent")
    assert dock.shown() == (None, B)  # the panel that was below stays, as it did when AGENT stood over it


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


def test_closing_the_chain_brings_the_pair_of_the_panel_above(dock):
    dock.sections.set_duos({A: B})
    dock.open(A, D)
    dock.view.set_apart(False)
    dock.settle()
    assert dock.shown() == (A, B)
    dock.view.set_apart(True)
    dock.open(C)
    assert dock.shown() == (C, B)


# --- the chain links what is seen (asked on 18/12/2026) ---------------------------------------------------------------

@pytest.fixture
def linking(dock):
    """The project as the view asks it to make a duo: what it was asked, and the duos it then says."""
    asked, refused = [], []

    def link(above, below):
        asked.append((above, below))
        if refused:
            return False
        pairs = {key: mate for key, mate in dock.sections._mates.items() if key in (A, C) and above not in (key, mate)
                 and below not in (key, mate)}
        explorers = set(dock.sections._explorers) - {above}
        if below == "filtering":
            explorers.add(above)
        else:
            pairs[above] = below
        dock.sections.set_duos(pairs, explorers)
        dock.sections.refresh_rails()
        return True
    dock.view.on_link = link
    return types.SimpleNamespace(asked=asked, refused=refused)


def test_the_chain_closed_on_two_panels_makes_them_a_duo(dock, linking):
    dock.sections.set_duos({A: B})
    dock.open(A, D)
    assert dock.view.to_link() == (A, D) and not dock.view.chain.isChecked() and "“A”" in dock.view.chain.toolTip()
    dock.view.chain.click()
    dock.settle()
    assert linking.asked == [(A, D)]
    assert dock.shown() == (A, D) and not dock.view.apart  # the one below stays: it left until 18/12/2026
    assert dock.view.chain.isChecked() and dock.sections._mates == {A: D, D: A}
    dock.open(C)
    assert dock.shown() == (C, None)  # B opens alone now, C always did
    dock.open(A)
    assert dock.shown() == (A, D)


def test_the_chain_links_no_filtering_under_a_panel_that_filters_by_itself(dock, linking):
    """core/modules/roles.py: FILTERING there would be a second filter under the first, and take the Filter button.
    The link was written and never held: the chain offered it again at each click."""
    dock.sections.set_duos({}, own=[A])
    dock.open(A)
    assert dock.shown() == (A, "filtering")  # the halves are chosen separately: the user may still put it there
    assert dock.view.explorer() == "", "the bar is the one of the panel: FILTERING there is as under EXPLORING"
    assert dock.view.to_link() is None and "FILTERING" not in dock.view.chain.toolTip()
    dock.view.pull(False)  # as the chain does once clicked
    dock.settle()
    assert linking.asked == [] and not dock.view.apart
    assert dock.shown() == (A, None), "the chain closed, the panel opens alone"
    dock.sections.set_duos({}, explorers=[A])  # no layer ticked any more: the link the project keeps holds again
    dock.open(A)
    assert dock.shown() == (A, "filtering") and dock.view.explorer() == A


def test_the_chain_closed_on_a_panel_above_filtering_puts_it_in_the_place_of_exploring(dock, linking):
    dock.open(A)
    assert dock.shown() == (A, "filtering") and "“FILTERING”" in dock.view.chain.toolTip()
    dock.view.pull(False)  # as the chain does once clicked
    dock.settle()
    assert linking.asked == [(A, "filtering")] and dock.shown() == (A, "filtering") and not dock.view.apart
    dock.open("exploring")
    assert dock.shown() == ("exploring", "filtering")
    dock.open(A)
    assert dock.shown() == (A, "filtering")


def test_a_click_that_puts_another_panel_above_filtering_says_it(dock):
    """Asked on 20/12/2026 (« changing just the panel above, keeping FILTERING below »): FILTERING takes the layer of
    the panel a click puts above it, at once. Said for a click of the row only, and only when the panel above
    FILTERING is another one."""
    dock.view.set_apart(False)
    dock.sections.set_duos({}, {A, C})
    dock.sections.refresh_rails()
    dock.settle()
    said = []
    dock.view.on_explorer = said.append
    dock.open(A)
    assert dock.shown() == (A, "filtering") and dock.view.explorer() == A and said == [A]
    dock.open(C)
    assert dock.shown() == (C, "filtering") and said == [A, C]
    dock.open(C)
    assert said == [A, C]  # the open tab clicked again: no other panel above FILTERING
    # AGENT in front, then the click that brings the panels back: the same panel above FILTERING, and the layer the
    # user, the legend or the agent gave FILTERING meanwhile stays (third review of 20/12/2026: it was led again)
    dock.open("agent", "agent")
    assert dock.view.explorer() == C and said == [A, C]
    dock.open("exploring")
    assert dock.view.explorer() == "" and said == [A, C]  # EXPLORING is no panel to say
    dock.open(C)
    assert said == [A, C, C]  # EXPLORING stood above FILTERING meanwhile: FILTERING may be on another layer
    dock.sections.open_section(A)  # opened by other code: no layer moves under the hands of the user
    dock.settle()
    assert said == [A, C, C]
    dock.view.on_explorer = lambda key: 1 / 0  # a reader that fails leaves the click as it is
    dock.open(C)
    assert dock.shown() == (C, "filtering")


def test_a_duo_the_project_cannot_write_leaves_the_chain_open(dock, linking):
    dock.open(A, D)
    linking.refused.append(True)
    dock.view.chain.click()
    dock.settle()
    assert linking.asked == [(A, D)] and dock.view.apart and dock.shown() == (A, D)
    assert not dock.view.chain.isChecked()


def test_nothing_is_linked_with_one_half_alone_nor_under_exploring(dock, linking):
    dock.sections.set_duos({A: B})
    dock.open(A, D, D)  # the one below folded
    assert dock.shown() == (A, None) and dock.view.to_link() is None
    dock.view.chain.click()
    dock.settle()
    assert linking.asked == [] and dock.shown() == (A, B)  # as ever: the panel above brings the one it goes with
    dock.view.chain.click()
    dock.open("exploring", D)
    assert dock.view.to_link() is None  # EXPLORING goes with FILTERING
    dock.view.chain.click()
    dock.settle()
    assert linking.asked == [] and dock.shown() == ("exploring", "filtering")


def test_the_chain_closed_by_code_links_nothing(dock, linking):
    """``set_apart`` is what the page of « + » calls to show the duo it made: what was in view is no duo of its."""
    dock.sections.set_duos({A: B})
    dock.open(A, D)
    dock.view.set_apart(False)
    dock.settle()
    assert linking.asked == [] and dock.shown() == (A, B)


def test_one_row_of_tabs_and_two_panels_that_make_no_duo_the_chain_links_them(dock, linking):
    dock.view.set_apart(False)
    dock.open(A)
    assert dock.shown() == (A, None) and not dock.view.chain.isChecked()
    assert "“A” opens alone" in dock.view.chain.toolTip()
    dock.sections.open_section(D)  # as the agent, or the list of the panels, opens one beside another
    dock.settle()
    assert dock.shown() == (A, D) and not dock.view.chain.isChecked() and "“D”" in dock.view.chain.toolTip()
    dock.view.chain.click()
    dock.settle()
    assert linking.asked == [(A, D)] and dock.shown() == (A, D) and not dock.view.apart
    assert dock.view.chain.isChecked()
    dock.view.chain.click()  # a duo in view: the chain opens, as ever
    dock.settle()
    assert linking.asked == [(A, D)] and dock.view.apart and dock.shown() == (A, D)


def test_the_chain_is_drawn_closed_over_a_duo_only(dock, linking):
    dock.sections.set_duos({A: B})
    dock.view.set_apart(False)
    dock.open(A)
    assert dock.shown() == (A, B) and dock.view.chain.isChecked() and "open together" in dock.view.chain.toolTip()
    dock.open(C)
    assert dock.shown() == (C, None) and not dock.view.chain.isChecked()
    assert "“C” opens alone" in dock.view.chain.toolTip()
    dock.open("exploring")
    assert dock.shown() == ("exploring", "filtering") and dock.view.chain.isChecked()


def test_closed_under_a_half_the_user_folded_the_panel_below_stays(dock, linking):
    """Found by the review of 18/12/2026: the panel the folded half would come back to brought its own."""
    dock.sections.set_duos({A: B})
    dock.open(A, D, A)  # the one above folded
    assert dock.shown() == (None, D)
    dock.view.chain.click()
    dock.settle()
    assert linking.asked == [] and not dock.view.apart and dock.shown() == (None, D)
    assert not dock.view.chain.isChecked() and "“D” opens alone" in dock.view.chain.toolTip()


def test_nothing_is_linked_while_the_layout_is_edited(dock, linking, monkeypatch):
    """Given up, a session puts its panels back as they were: a duo made meanwhile would be half undone."""
    dock.sections.set_duos({A: B})
    dock.open(A, D)
    assert dock.view.to_link() == (A, D)
    dock.sections._dock._fm_layout_editor = types.SimpleNamespace(
        editing=True, host_of=lambda _row: None, name_rows=lambda: None, sections_changed=lambda: None,
        sync=lambda: None)
    dock.sections.refresh_rails()
    assert dock.view.to_link() is None and "“A”" not in dock.view.chain.toolTip()
    dock.view.chain.click()
    dock.settle()
    # Nor are they parted, nor do they come together: the panels edited stay in view, and the chain says why (asked
    # on 18/12/2026; it brought the panel above its own until then, the one below out of view).
    assert linking.asked == [] and dock.shown() == (A, D) and dock.view.apart
    assert dock.view.chain.toolTip() == "Finish editing the layout to link or part the panels."
    dock.view.pull(False)  # the chain closed
    dock.settle()
    assert linking.asked == [] and dock.shown() == (A, D)
    # Nor by the entry of the list, which only puts the halves together: it says why too. Its row is given the entry
    # as ``set_panels`` gives it (this dock has no panels controller; check_duo_edit sees the plugin's own)
    said = []
    monkeypatch.setattr(dock.view, "_say_editing", said.append)
    dock.view.row.set_chain(lambda: dock.view.unchained, dock.view._apart_asked)
    menu = dock.view.row.more_menu()
    next(action for action in menu.actions() if action.objectName() == "action_duo_chain").trigger()
    menu.deleteLater()
    dock.settle()
    assert said == ["Finish editing the layout to link or part the panels."]
    assert dock.view.apart and linking.asked == [] and dock.shown() == (A, D)


def test_the_chain_says_the_session_as_soon_as_it_begins_and_ends(dock, linking):
    words = "Finish editing the layout to link or part the panels."
    dock.sections.set_duos({A: B})
    dock.open(A, D)
    assert dock.view.chain.toolTip() != words
    editor = dock.sections._dock._fm_layout_editor = types.SimpleNamespace(
        editing=True, host_of=lambda _row: None, name_rows=lambda: None, sections_changed=lambda: None,
        sync=lambda: None)
    dock.view.editing_changed()  # what the layout editor calls at each start and end (LayoutEditor._links_follow)
    assert dock.view.chain.toolTip() == words
    editor.editing = False
    dock.view.editing_changed()
    assert dock.view.chain.toolTip() != words


def test_the_tabs_of_the_duo_being_edited_stay_in_place(dock, monkeypatch):
    """The session of a duo: a tab of its panels dragged elsewhere, or out of the dock, is said to wait (asked on
    18/12/2026); the other tabs go, and every tab during the session of one panel, as before."""
    words = "Finish editing the layout to move the tabs."
    dock.sections.set_duos({A: B})
    dock.open(A, B)
    editor = dock.sections._dock._fm_layout_editor = types.SimpleNamespace(
        editing=True, editing_host=A, edited_duo=lambda: (A, B), host_of=lambda _row: None, name_rows=lambda: None,
        sections_changed=lambda: None, sync=lambda: None)
    said = []
    monkeypatch.setattr(dock.view, "_say_editing", said.append)
    rails = dock.sections.top_rail.sections(), dock.sections.bottom_rail.sections()
    dock.view._on_moved([A, 2])
    dock.view._on_dropped_out(A, None)
    assert said == [words, words] and A not in dock.sections.detached
    assert (dock.sections.top_rail.sections(), dock.sections.bottom_rail.sections()) == rails
    dock.view._on_moved([C, 0])  # not one of the duo
    moved = dock.sections.top_rail.sections()
    assert said == [words, words] and moved != rails[0]
    editor.edited_duo = lambda: ()  # the session of one panel
    dock.view._on_moved([A, 0])
    assert said == [words, words] and dock.sections.top_rail.sections() != moved



def test_a_chip_of_the_duo_being_edited_dropped_on_a_rail_of_the_dock_stays_apart(dock, monkeypatch):
    """The rails of the dock itself (the row of tabs off) wait as the row of tabs does, before the chip changes stack."""
    dock.sections._dock._fm_layout_editor = types.SimpleNamespace(
        editing=True, editing_host=A, edited_duo=lambda: (A, B), host_of=lambda _row: None, name_rows=lambda: None,
        sections_changed=lambda: None, sync=lambda: None)
    said, came = [], []
    monkeypatch.setattr(dock.view, "_say_editing", said.append)
    monkeypatch.setattr(dock.sections, "on_dropped", lambda key, _index: came.append(key))
    dock.sections._on_dropped_in(B, 0, "bottom")
    dock.sections._on_dropped_in(C, 0, "top")  # not one of the duo: it comes back
    assert said == ["Finish editing the layout to move the tabs."] and came == [C]

def test_agent_turned_on_comes_first_when_the_order_kept_does_not_name_it(dock, loaded, monkeypatch):
    """5.1.4 wrote ``exploring`` alone when a chip was dragged with AGENT off: turned on, it came after EXPLORING."""
    sections = dock.sections
    monkeypatch.setattr(loaded.chrome, "_saved_order", lambda _key: "exploring")
    sections._pages.pop("agent")
    sections._headers.pop("agent").deleteLater()
    sections.top_rail.set_sections([key for key in sections.top_rail.sections() if key != "agent"])
    sections.add_section(loaded.sections.REGISTRY.get("agent"), QtWidgets.QWidget())
    assert [key for key in sections.top_rail.sections() if key in ("agent", "exploring")] == ["agent", "exploring"]


def test_the_panels_that_work_together_are_told_again_once_linked_above_filtering(dock, linking):
    dock.open(A)
    assert dock.shown() == (A, "filtering")
    told = dock.modules.changes
    dock.view.chain.click()
    dock.settle()
    assert linking.asked == [(A, "filtering")] and dock.modules.changes > told  # the same two halves, other duos


def test_a_duo_in_view_with_the_chain_open_is_not_said_to_be_made(dock, linking):
    dock.sections.set_duos({A: B})
    dock.open(A, B)
    assert dock.view.apart and dock.shown() == (A, B)
    assert not dock.view.chain.isChecked() and "chosen separately" in dock.view.chain.toolTip()
    dock.view.chain.click()
    dock.settle()
    assert linking.asked == [(A, B)] and dock.shown() == (A, B) and dock.view.chain.isChecked()


def test_a_panel_whose_other_one_is_out_of_the_dock_is_not_said_alone(dock, linking):
    dock.sections.raise_detached = lambda _key: None
    dock.sections.set_duos({A: D})
    dock.view.set_apart(False)
    dock.sections.detached.add(D)
    dock.sections.refresh_rails()
    dock.open(A)
    dock.settle()
    assert "opens alone" not in dock.view.chain.toolTip() and dock.view.chain.isChecked()
    dock.sections.detached.discard(D)


def test_under_agent_the_chain_is_not_drawn(dock, linking):
    dock.sections.set_duos({A: B})
    dock.view.set_apart(False)
    dock.open(A)
    assert dock.view.chain.isChecked()
    dock.open("agent")
    dock.sections.open_section(D)
    dock.settle()
    assert dock.shown() == ("agent", None) and dock.view.chain.isHidden()  # the dock is AGENT's


def test_a_panel_given_another_icon_shows_it_on_its_tab_at_once(dock):
    """« pb lors de creation duo puis changement icone, icone n'apparait pas » (Simon, 21/12/2026): a tab of a panel
    had no icon, and the rows of tabs were not drawn again when it changed. Each half has its row here."""
    registry = importlib.import_module(PACKAGE + ".ui.layout.section_registry")
    drawn = []

    def draw(button, name):
        button.setProperty("icon_name", name)
        drawn.append((button.property("fm_section"), name))
    dock.sections._dock._icon_manager.set_button_icon = draw
    new = "module_m5"
    try:
        registry.REGISTRY.add(registry.Section(new, "E", "shop.png", "top", True))
        dock.sections.add_section(registry.REGISTRY.get(new), QtWidgets.QWidget())
        dock.open(new, B)
        assert dock.view.row.chip(new).property("icon_name") == "shop.png", "a panel just made"
        dock.sections.change_section(new, icon="star.png")
        dock.settle()
        assert dock.view.row.chip(new).property("icon_name") == "star.png"
        dock.sections.change_section(B, icon="tree.png")
        dock.settle()
        assert dock.view.lower_row.chip(B).property("icon_name") == "tree.png"
        assert dock.view.row.chip(new).text() == "E" and dock.view.lower_row.chip(B).text() == "B", "open: named"
    finally:
        dock.sections.change_section(B, icon="filter_multi.png")
        dock.sections.remove_section(new)
        registry.REGISTRY.remove(new)


def _mouse(widget, kind, place=None):
    held = QtCore.Qt.MouseButton.NoButton if kind == QtCore.QEvent.Type.MouseButtonRelease \
        else QtCore.Qt.MouseButton.LeftButton
    place = place if place is not None else widget.rect().center()
    QtWidgets.QApplication.sendEvent(widget, QtGui.QMouseEvent(
        kind, QtCore.QPointF(place), QtCore.QPointF(widget.mapToGlobal(place)), QtCore.Qt.MouseButton.LeftButton,
        held, QtCore.Qt.KeyboardModifier.NoModifier))


def _clicked_twice(first, second=None, place=None):
    """A double click: the first press and release on ``first``; the second press, which Qt makes a double click, and
    its release on ``second``, the widget under the pointer by then (``first`` unless the first click moved it)."""
    second = second if second is not None else first
    _mouse(first, QtCore.QEvent.Type.MouseButtonPress)
    _mouse(first, QtCore.QEvent.Type.MouseButtonRelease)
    QtWidgets.QApplication.processEvents()
    _mouse(second, QtCore.QEvent.Type.MouseButtonDblClick, place)
    _mouse(second, QtCore.QEvent.Type.MouseButtonRelease, place)
    for _ in range(5):
        QtWidgets.QApplication.processEvents()


@pytest.fixture
def renamed(dock):
    asked = []
    dock.modules.rename_from_tab = lambda key: asked.append(key) or key.startswith("module_")
    yield asked
    del dock.modules.rename_from_tab


def test_a_double_click_on_the_open_tab_of_a_panel_renames_it_and_leaves_it_open(dock, renamed):
    """Its first click folds an open half (review of PR 4, « Autour »): the double click renames the panel and leaves
    it open, as the two clicks it was did (fold, then open)."""
    dock.open(A, B)
    assert dock.shown() == (A, B)
    _clicked_twice(dock.view.row.chip(A))
    assert renamed == [A] and dock.shown() == (A, B)
    _clicked_twice(dock.view.lower_row.chip(B))
    assert renamed == [A, B] and dock.shown() == (A, B)


def test_a_double_click_on_the_open_chip_of_a_rail_leaves_it_open(dock, renamed):
    dock.open(A, B)
    _clicked_twice(dock.sections.bottom_rail.chip(B))
    assert renamed == [B] and dock.shown() == (A, B)


def test_a_double_click_renames_the_tab_pressed_first_when_the_first_click_moved_the_tabs(dock, renamed):
    """The first click opens a tab, which takes its name, and the tabs beside it move: the second press may fall on
    another tab, or between two (review of PR 4). It renames the one pressed first, and clicks no other."""
    dock.open(A, B)
    _clicked_twice(dock.view.row.chip(C), dock.view.row.chip(A))
    assert renamed == [C] and dock.shown() == (C, B)
    _clicked_twice(dock.view.row.chip(A), dock.view.row, QtCore.QPoint(dock.view.row.width() - 2, 2))
    assert renamed == [C, A] and dock.shown() == (A, B)


def test_a_double_click_on_a_section_that_is_no_panel_stays_two_clicks(dock, renamed):
    dock.modules.rename_from_tab = lambda key: renamed.append(key) and False
    dock.open(A, B)
    _clicked_twice(dock.view.row.chip(A))
    assert renamed == [A] and dock.shown() == (A, B)  # folded, then opened: two clicks
    _clicked_twice(dock.view.row.chip(C))
    assert renamed == [A, C] and dock.shown() == (None, B)  # opened, then folded
