"""The sections apart and the order of the tabs from one project to the next: those the profile keeps in a project
without a layout of its own, those of the project in the others (regression of 04/12/2026, after 5.1.4)."""
import ast
import importlib
import json
from pathlib import Path
import random
import sys
from unittest.mock import Mock

import pytest

from .test_layout_session_persist_qt import _dirty_project
from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    PKG, QtCore, QtWidgets, host, layout_editor, module, real_qt,
)

pytestmark = pytest.mark.unit
ENTRY = ("FilterMate", "ui_layout")
APART = "FilterMate/panels/detached"
TOP, BOTTOM = "FilterMate/sections/top_order", "FilterMate/sections/bottom_order"


class Settings:
    """The settings of the profile."""
    held = {}

    def value(self, key, default=None, **_options):
        return self.held.get(key, default)

    def setValue(self, key, value):  # noqa: N802 - Qt name
        self.held[key] = value


class Interface(QtCore.QObject):
    """What QGIS says of its projects, beside the project itself."""
    newProjectCreated = QtCore.pyqtSignal()


@pytest.fixture(autouse=True)
def profile(monkeypatch, real_qt):  # noqa: F811 - the Qt of the tests first
    Settings.held, Settings.qgis = {}, Interface()
    monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QSettings", Settings)
    monkeypatch.setattr(sys.modules["qgis.utils"].iface, "newProjectCreated", Settings.qgis.newProjectCreated)
    return Settings.held


# --- the panels themselves -----------------------------------------------------------------------------------------

class _Sections:
    """The two stacks of the dock, as SectionPanels reaches them: AGENT and EXPLORING above, the tool box below."""

    def __init__(self, contents, toolbox):
        self.detached, self._nothing = set(), QtWidgets.QWidget()
        self._above = QtWidgets.QVBoxLayout(contents)
        self._pages = {}
        for key in ("agent", "exploring"):
            self._pages[key] = QtWidgets.QWidget(contents)
            self._above.addWidget(self._pages[key])
        self._above.addWidget(toolbox)
        toolbox.addItem(self._nothing, "")
        self.off = set()

    def is_open(self, _key):
        return False

    def release_top(self, key):
        self._above.removeWidget(self._pages[key])

    def place_top(self, key):
        self._above.insertWidget(0, self._pages[key])
        self._pages[key].show()

    def refresh_rails(self):
        pass

    def bottom_key(self):
        return None

    def pair(self, _key, by_user=False):
        pass

    def give(self, key, toolbox):
        """The page of a custom panel of the lower stack."""
        self._pages[key] = QtWidgets.QWidget()
        toolbox.addItem(self._pages[key], key)

    def take(self, key, toolbox):
        """It goes with its project."""
        toolbox.removeItem(toolbox.indexOf(self._pages.pop(key)))

    def section_shown(self, key):
        return key not in self.off

    _open_in_stack = is_open


@pytest.fixture
def apart(monkeypatch):
    """The panels of FilterMate on a main window, and the moves they make."""
    monkeypatch.setattr(sys.modules["qgis.gui"], "QgsDockWidget", QtWidgets.QDockWidget, raising=False)
    module = importlib.import_module(PKG + ".ui.layout.section_panels")
    main = QtWidgets.QMainWindow()
    main.resize(1200, 800)
    dock = QtWidgets.QDockWidget("FilterMate", main)
    dock.setObjectName("FilterMate")
    contents = dock.dockWidgetContents = QtWidgets.QWidget(dock)
    contents.setObjectName("dockWidgetContents")
    dock.setWidget(contents)
    toolbox = dock.toolBox_tabTools = QtWidgets.QToolBox(contents)
    dock._fm_sections = _Sections(contents, toolbox)
    dock._fm_rails = []
    for name in ("FILTERING", "EXPORTING", "CONFIGURATION"):
        page = QtWidgets.QWidget()
        setattr(dock, name, page)
        toolbox.addItem(page, name)
        dock._fm_sections._pages[name.lower()] = page
    main.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, dock)
    panels = module.SectionPanels(dock, main)
    main.show()
    moves = []
    for name in ("attach", "detach", "move"):
        real = getattr(panels, name)
        monkeypatch.setattr(panels, name, lambda key, *args, _real=real, _name=name, **options: (
            _real(key, *args, **options) and (moves.append((_name, key)) or True)))
    yield panels, moves
    panels.shutdown()
    for _round in range(3):
        QtWidgets.QApplication.instance().processEvents()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    main.close()
    main.deleteLater()


def test_the_panels_as_they_are_kept_do_not_move(apart, profile):
    panels, moves = apart
    assert panels.detach("agent") and panels.detach("filtering") and panels.group("exporting", "filtering")
    held = [panels.panel("agent"), panels.panel("filtering")]
    held[1].open("filtering")
    moves.clear()
    assert panels.restore_kept() == [] and moves == []
    assert panels.groups() == (("agent",), ("filtering", "exporting"))
    assert [panels.panel("agent"), panels.panel("filtering")] == held and held[1].current() == "filtering"


def test_the_panels_of_another_project_give_way_to_those_kept(apart, profile):
    panels, moves = apart
    profile[APART] = "agent,filtering+exporting"
    panels.detach("agent", remember=False)
    panels.detach("configuration", remember=False)
    panels.move("exporting", panels.panel("configuration"), remember=False)
    held = panels.panel("agent")
    moves.clear()
    assert panels.restore_kept() == ["filtering"]  # EXPORTING keeps its panel, CONFIGURATION leaves it
    assert panels.groups() == (("agent",), ("filtering", "exporting")) and panels.panel("agent") is held
    assert ("attach", "agent") not in moves and panels.in_dock() == ("exploring", "configuration")
    assert profile[APART] == "agent,filtering+exporting"


def test_a_section_kept_apart_but_turned_off_moves_no_panel(apart, profile):
    panels, moves = apart
    profile[APART] = "agent+exporting"
    panels._dock._fm_sections.off = {"agent"}
    panels.restore_kept()
    assert panels.groups() == (("exporting",),)
    moves.clear()
    panels.restore_kept()
    assert panels.groups() == (("exporting",),) and not moves


def test_no_panel_is_placed_before_the_dock_is(apart, profile, monkeypatch):
    """A project opened while the dock is built: its panels come after it (``restore``)."""
    panels, moves = apart
    profile[APART] = "agent"
    monkeypatch.setattr(panels._dock, "parentWidget", lambda: None)
    assert panels.restore_kept() == [] and not moves


# --- from one project to the next --------------------------------------------------------------------------------------

M1 = "module_m1"  # the custom panel of the fixture, in the lower stack


@pytest.fixture
def plugin(apart, layout_editor, monkeypatch):  # noqa: F811
    """The layout editor and the panels it moves, each telling the other as in the dock; a custom panel made or deleted
    has its page there or not."""
    editor, ctrl, state, project, dock, entries = layout_editor
    panels, _moves = apart
    project.modules = state  # the custom panels of the project open (``_clear``, ``_read``)
    stacks, toolbox = panels._dock._fm_sections, panels._dock.toolBox_tabTools
    stacks.give(M1, toolbox)
    add, remove = dock._fm_sections.add_section, dock._fm_sections.remove_section

    def added(section, page):
        add(section, page)
        stacks.give(section.key, toolbox)

    def removed(key):
        if key in panels.detached():  # as DockSections.remove_section: out of its panel first
            stacks.bring_back(key)
        stacks.take(key, toolbox)
        remove(key)
    monkeypatch.setattr(dock._fm_sections, "add_section", added)
    monkeypatch.setattr(dock._fm_sections, "remove_section", removed)
    for key in ("agent", "configuration"):
        dock._fm_sections._pages[key] = QtWidgets.QWidget(dock)
    dock._fm_sections.top_rail.set_sections(["agent", "exploring"])
    dock._fm_sections.bottom_rail.set_sections(["filtering", "exporting", "configuration", M1])
    dock._fm_panels, panels._dock._fm_layout_editor = panels, editor
    yield editor, panels, dock, entries
    panels._dock._fm_layout_editor = None


def _clear(editor, entries):
    """The project goes, with its custom panels: QGIS has an empty one, without a name."""
    project = editor.project
    project.aboutToBeCleared.emit()
    entries.clear()
    project.modules.data, project.file_name = [], ""
    project.cleared.emit()


def _read(editor, entries, custom=None, **layout):
    """The project QGIS opens, with ``layout`` or with none. ``custom``: it has the panel M1 (else when its layout
    names it)."""
    project = editor.project
    project.file_name = "other.qgz"
    if layout:
        entries[ENTRY] = json.dumps(dict({"rails": {"top": [], "bottom": []}, "panels": [], "rows": {}}, version=1,
                                         **layout))
    project.modules.data = [module()] if (M1 in json.dumps(layout) if custom is None else custom) else []
    project.readProject.emit()


def _loop():
    for _round in range(3):
        QtWidgets.QApplication.instance().processEvents()


def _open(editor, entries, custom=None, **layout):
    """Another project, as QGIS opens it: ``aboutToBeCleared``, ``cleared`` (the project is empty), its events
    (« Loading project », in its status bar), then ``readProject``."""
    _clear(editor, entries)
    _loop()
    _read(editor, entries, custom, **layout)


def _new(editor, entries):
    """« New project »: cleared too, then QGIS says that it is a new one."""
    _clear(editor, entries)
    Settings.qgis.newProjectCreated.emit()


def _kept(entries):
    return json.loads(entries[ENTRY])


def _groups(*names):
    return tuple(tuple(name.split("+")) for name in names)


def test_a_project_without_a_layout_keeps_the_sections_of_the_profile_where_they_are(plugin, apart, profile):
    editor, panels, dock, entries = plugin
    profile[APART] = "filtering,exporting"
    panels.restore()
    apart[1].clear()
    for _project in range(2):
        _open(editor, entries)
        assert panels.groups() == (("filtering",), ("exporting",)) and not apart[1]
    assert not entries and profile[APART] == "filtering,exporting"


def test_a_project_with_a_layout_keeps_its_own_and_gives_them_to_no_other(plugin, profile):
    editor, panels, dock, entries = plugin
    profile[APART] = "filtering"
    _open(editor, entries, panels=[["exporting"]])
    assert panels.groups() == (("exporting",),)
    _open(editor, entries)
    assert panels.groups() == (("filtering",),)
    _open(editor, entries, panels=[])  # a layout with every section in the dock is one too
    assert panels.groups() == ()
    _open(editor, entries)
    assert panels.groups() == (("filtering",),) and profile[APART] == "filtering" and not entries


def test_a_custom_panel_goes_with_its_project_and_leaves_the_section_it_was_with(plugin, apart, profile):
    editor, panels, dock, entries = plugin
    panels.detach("filtering")
    panels.group(M1, "filtering")
    apart[1].clear()
    _open(editor, entries)
    assert apart[1] == [("attach", M1)] and panels.groups() == (("filtering",),) and profile[APART] == "filtering"
    assert M1 not in panels._present()


def test_the_dock_is_not_left_empty_when_the_custom_panel_that_held_it_goes(plugin, profile):
    """« Take every section out » with EXPLORING apart leaves the last one: a custom panel, of the project alone."""
    editor, panels, dock, entries = plugin
    assert panels.detach("exploring") and len(panels.detach_all()) == 4 and panels.in_dock() == (M1,)
    kept = profile[APART]
    _open(editor, entries)
    assert panels.in_dock() == ("exploring",) and len(panels.detached()) == 4
    assert profile[APART] == kept and "exploring" in kept and not entries  # nothing the user did
    assert [list(group) for group in panels.groups()] == editor._state["panels"]


@pytest.mark.parametrize("groups", ([], [["configuration"]], [["agent"], ["filtering", "exporting"]],
                                    [["agent"], ["exploring"], ["filtering", "exporting", "configuration"]]),
                         ids=("all in the dock", "one apart", "as the profile", "all apart"))
def test_from_one_project_with_a_layout_to_another_nothing_moves_in_vain(plugin, apart, profile, groups):
    """QGIS says ``cleared`` before it reads: the panels of the profile came out for the empty project between the two,
    and went back in for the one read."""
    editor, panels, dock, entries = plugin
    profile[APART] = "agent,filtering+exporting"
    _open(editor, entries, panels=groups)
    here = panels.groups()
    apart[1].clear()
    _open(editor, entries, panels=groups)
    _open(editor, entries, panels=groups[::-1])  # listed in another order
    assert apart[1] == [] and panels.groups() == here and profile[APART] == "agent,filtering+exporting"
    assert editor._state["panels"] == groups[::-1]


def test_only_what_differs_moves_from_one_project_to_the_next(plugin, apart, profile):
    editor, panels, dock, entries = plugin
    profile[APART] = "agent,filtering+exporting"
    _open(editor, entries)
    for layout, moves in (({"panels": [["agent"], ["filtering", "exporting", "configuration"]]},
                           [("move", "configuration")]),
                          ({}, [("attach", "configuration")]),
                          ({"panels": [["agent"], ["exporting"]]}, [("attach", "filtering")]),
                          ({"panels": [["exporting", "filtering"], ["agent"]]}, [("move", "filtering")])):
        apart[1].clear()
        _open(editor, entries, **layout)
        assert apart[1] == moves
    assert panels.groups() == (("agent",), ("exporting", "filtering"))


def test_a_new_project_has_the_sections_of_the_profile(plugin, apart, profile):
    editor, panels, dock, entries = plugin
    profile[APART] = "agent,filtering+exporting"
    _open(editor, entries, panels=[["configuration"]])
    _new(editor, entries)
    assert panels.groups() == _groups("agent", "filtering+exporting") and not entries
    assert editor._state["panels"] == [["agent"], ["filtering", "exporting"]]
    apart[1].clear()
    _new(editor, entries)
    assert not apart[1] and editor.change_exploring_tools("vector", ["identify"])
    assert _kept(entries)["panels"] == [["agent"], ["filtering", "exporting"]]
    Settings.qgis.newProjectCreated.emit()  # said of no project cleared since
    assert not apart[1] and _kept(entries)["panels"] == [["agent"], ["filtering", "exporting"]]


def test_a_project_cleared_by_a_script_has_the_sections_of_the_profile_a_moment_later(plugin, profile):
    """Nothing says that it is a new one, but that no other is read."""
    editor, panels, dock, entries = plugin
    profile[APART] = "agent"
    _open(editor, entries, panels=[["configuration"]])
    _clear(editor, entries)
    _clear(editor, entries)
    _loop()
    assert panels.groups() == (("configuration",),) and editor._profile_timer.isActive()
    editor._profile_timer.start(0)
    _loop()
    assert panels.groups() == (("agent",),) and not entries


def test_a_session_begun_in_a_project_just_cleared_has_the_sections_of_the_profile(plugin, profile):
    editor, panels, dock, entries = plugin
    _open(editor, entries, panels=[["configuration"]])
    profile[APART] = "agent"
    _clear(editor, entries)
    assert editor.begin() and panels.groups() == (("agent",),)
    _loop()
    assert not editor.changed() and editor.abandon() and not entries


def test_qgis_is_heard_no_more_once_the_plugin_is_gone(plugin):
    editor, said = plugin[0], Settings.qgis.newProjectCreated
    assert Settings.qgis.receivers(said) == 1
    editor.teardown()
    assert Settings.qgis.receivers(said) == 0 and not editor._profile_timer.isActive()


def test_a_project_long_to_read_moves_nothing_meanwhile(plugin, apart, profile):
    """Its layers may be read in a loop of events, once it has its name."""
    editor, panels, dock, entries = plugin
    profile[APART] = "agent,filtering+exporting"
    _open(editor, entries, panels=[["configuration"]])
    apart[1].clear()
    _clear(editor, entries)
    editor.project.file_name = "other.qgz"
    editor._profile_timer.start(0)
    _loop()
    _read(editor, entries, panels=[["configuration"]])
    _loop()
    assert apart[1] == [] and panels.groups() == (("configuration",),)


def test_the_dock_is_not_left_empty_while_a_project_is_read(plugin, profile):
    editor, panels, dock, entries = plugin
    groups = [["agent"], ["exploring"], ["filtering", "exporting", "configuration"]]
    _open(editor, entries, custom=True, panels=groups)
    assert panels.in_dock() == (M1,)
    _clear(editor, entries)
    editor.project.file_name = "other.qgz"
    editor._profile_timer.start(0)
    _loop()
    assert panels.in_dock() == ("exploring",)  # and if it cannot be read
    _read(editor, entries, custom=True, panels=groups)
    assert panels.in_dock() == (M1,) and not profile.get(APART)


@pytest.mark.parametrize("own", (False, True), ids=("of the profile", "of the project"))
def test_exploring_stays_in_the_dock_when_every_section_is_apart(plugin, apart, profile, own):
    """The last one of the list stayed at the start, CONFIGURATION, and another one with the next project."""
    editor, panels, dock, entries = plugin
    _open(editor, entries)
    every = [["exploring"], ["agent"], ["filtering", "exporting"], ["configuration"]]
    layout = {"panels": every} if own else {}
    if not own:
        profile[APART] = "exploring,agent,filtering+exporting,configuration"
        editor.restore_panels()  # the start
        assert panels.in_dock() == ("exploring",) and len(panels.detached()) == 4
        apart[1].clear()
    for _project in range(2):
        _open(editor, entries, **layout)
        assert panels.in_dock() == ("exploring",) and len(panels.detached()) == 4
    assert own or not apart[1]


def test_exploring_comes_back_alone_when_the_custom_panel_that_held_the_dock_is_gone(plugin, apart):
    editor, panels, dock, entries = plugin
    _open(editor, entries, custom=True, panels=[["exploring"], ["agent", "filtering"], ["exporting", "configuration"]])
    apart[1].clear()
    _open(editor, entries, panels=[["exploring", "agent", "filtering"], ["exporting", "configuration"]])
    assert apart[1] == [("attach", "exploring")] and panels.in_dock() == ("exploring",)


def test_the_custom_panel_that_the_window_takes_does_not_hold_the_dock(plugin):
    editor, panels, dock, entries = plugin
    _open(editor, entries, panels=[["exploring"], ["agent"], ["filtering", "exporting", "configuration"]],
          window={"members": [M1]})
    assert panels.in_dock() == ("exploring",) and panels.windowed() == (M1,)


def test_a_project_made_from_a_template_keeps_the_layout_of_it(plugin, apart, profile):
    """QGIS reads it as any other, then takes its name away."""
    editor, panels, dock, entries = plugin
    profile[APART] = "agent"
    _open(editor, entries, panels=[["configuration"]])
    editor.project.file_name = ""
    apart[1].clear()
    Settings.qgis.newProjectCreated.emit()
    assert editor.begin() and editor.abandon()
    assert not apart[1] and panels.groups() == (("configuration",),) and _kept(entries)["panels"] == [["configuration"]]


def test_a_section_the_dock_does_not_have_moves_no_panel_when_a_project_opens(plugin, apart):
    editor, panels, dock, entries = plugin
    for one in (panels._dock, dock):
        one._fm_sections._pages.pop("agent")
    _open(editor, entries, panels=[["agent", "exporting"], ["filtering"]])
    assert panels.groups() == (("exporting",), ("filtering",))
    apart[1].clear()
    _open(editor, entries, panels=[["agent", "exporting"], ["filtering"]])
    assert apart[1] == [] and editor._state["panels"] == [["agent", "exporting"], ["filtering"]]


def test_the_sections_of_the_profile_move_as_those_of_a_layout_put_back(plugin, monkeypatch, profile):
    """``restoring``: nothing of it is taken for a change of the user; the docks are sized once they are in place."""
    editor, panels, dock, entries = plugin
    _open(editor, entries)
    said, sized, detach = [], [], panels.detach
    monkeypatch.setattr(panels, "detach", lambda *args, **options: said.append(editor.restoring) or detach(*args, **options))
    monkeypatch.setattr(panels, "_resize_soon", lambda *args, **_options: sized.append((args, panels._restoring)))
    _open(editor, entries)
    assert not said and ((), False) not in sized
    profile[APART] = "agent"
    _open(editor, entries)
    assert said == [True] and not editor.restoring and sized[-1] == ((), False)


def test_nothing_is_written_in_the_settings_when_a_project_opens(plugin, profile, monkeypatch):
    """Not the name of the layout, nor two panels that QGIS puts back as tabs of each other, which merge."""
    editor, panels, dock, entries = plugin
    named, place = [], panels._place
    preset = importlib.import_module(PKG + ".ui.layout.layout_preset")
    monkeypatch.setattr(preset, "refresh_soon", lambda _dock: named.append(1))

    def as_tabs(panel, window, where=None):
        place(panel, window, where)
        for other in panels._panels:
            if other is not panel:
                window.tabifyDockWidget(other, panel)
    monkeypatch.setattr(panels, "_place", as_tabs)
    profile[APART] = "filtering,exporting"
    held = dict(profile)
    _open(editor, entries)
    assert panels.groups() == _groups("filtering+exporting") and profile == held and not entries and not named
    _open(editor, entries, panels=[["agent"], ["configuration"]])
    assert panels.groups() == _groups("agent+configuration") and profile == held and not named
    assert _kept(entries)["panels"] == [["agent"], ["configuration"]]


def test_a_project_of_a_newer_format_shows_what_the_profile_keeps(plugin, profile):
    """Its layout cannot be read: its panels followed the profile, its tabs nothing."""
    editor, panels, dock, entries = plugin
    profile[BOTTOM], profile[APART] = "exporting,filtering", "agent"
    _clear(editor, entries)
    entries[ENTRY] = text = json.dumps({"version": 2, "panels": [["exporting"]]})
    editor.project.readProject.emit()
    assert panels.groups() == (("agent",),) and _native(dock) == ["exporting", "filtering"]
    assert entries == {ENTRY: text}


# --- the start --------------------------------------------------------------------------------------------------------------

def _start(dock):
    """What the dock does once every section is in it (``FilterMateDockWidget.restore_section_panels``)."""
    source = Path(__file__).resolve().parents[4] / "filter_mate_dockwidget.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if getattr(node, "name", "") == "FilterMateDockWidget")
    method = next(node for node in cls.body if getattr(node, "name", "") == "restore_section_panels")
    names = {"logger": Mock(), "__name__": PKG + ".filter_mate_dockwidget", "__package__": PKG}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), names)
    names["restore_section_panels"](dock)
    names["logger"].exception.assert_not_called()


def test_the_start_shows_the_sections_of_the_profile_and_the_project_takes_note(plugin, profile):
    editor, panels, dock, entries = plugin
    profile[APART] = "agent,filtering"
    _start(dock)
    assert panels.groups() == _groups("agent", "filtering") and not entries
    assert editor.change_exploring_tools("vector", ["identify"])
    assert _kept(entries)["panels"] == [["agent"], ["filtering"]]


def test_the_start_in_a_project_with_a_layout_shows_its_own(plugin, profile):
    editor, panels, dock, entries = plugin
    profile[APART] = "agent"
    _open(editor, entries, panels=[["exporting"]])
    panels.attach("exporting", remember=False)  # every section is in the dock when it is built
    _start(dock)
    assert panels.groups() == (("exporting",),) and profile[APART] == "agent"


def test_agent_installed_during_a_session_is_no_change_of_it(plugin, profile):
    editor, panels, dock, entries = plugin
    profile[APART] = "agent"
    assert editor.begin()
    editor.restore_panels()
    assert panels.groups() == (("agent",),) and not editor.changed()
    assert editor.abandon() and not entries


def test_what_a_project_is_given_later_is_written_with_the_sections_apart(plugin, profile):
    """Written without them, the project had a layout that put them all in the dock at its next opening."""
    editor, panels, dock, entries = plugin
    profile[APART] = "filtering"
    _open(editor, entries)
    assert editor.change_exploring_tools("vector", ["identify"])
    assert _kept(entries)["panels"] == [["filtering"]]


def test_what_a_project_is_given_after_the_start_is_written_with_the_sections_apart(plugin, profile):
    editor, panels, dock, entries = plugin
    profile[APART] = "filtering"
    editor.restore_panels()  # QGIS started: every section is in the dock by now
    assert panels.groups() == (("filtering",),) and not entries
    assert editor.change_exploring_tools("vector", ["identify"])
    assert _kept(entries)["panels"] == [["filtering"]]


# --- a section turned off, then on ----------------------------------------------------------------------------------------

def _turn(plugin, key, shown):
    """``key`` turned off or on in the configuration (``dock_chrome.apply_sections``)."""
    editor, panels, dock, entries = plugin
    toolbox, sections = panels._dock.toolBox_tabTools, panels._dock._fm_sections
    if not shown:
        sections.bring_back(key)
    (sections.off.discard if shown else sections.off.add)(key)
    toolbox.setItemEnabled(toolbox.indexOf(sections._pages[key]), shown)
    dock._fm_sections.shown[key] = shown
    importlib.import_module(PKG + ".ui.layout.dock_chrome")._follow_sections(dock)


@pytest.mark.parametrize("on_again", (True, False))
def test_a_section_off_when_the_project_opens_is_written_apart_in_it(plugin, profile, on_again):
    """EXPORTING is kept apart, and off: ``panels: []`` was written in the project, on or not by then."""
    editor, panels, dock, entries = plugin
    profile[APART] = "filtering+exporting"
    _turn(plugin, "exporting", False)
    _open(editor, entries)
    assert panels.groups() == (("filtering",),)
    if on_again:
        _turn(plugin, "exporting", True)
        assert panels.groups() == (("filtering", "exporting"),) and not entries
    assert editor.change_exploring_tools("vector", ["identify"])
    assert _kept(entries)["panels"] == [["filtering", "exporting"]]


def test_a_section_turned_on_in_a_project_with_a_layout_moves_none_of_the_profile(plugin, apart, profile):
    editor, panels, dock, entries = plugin
    profile[APART] = "filtering"
    _open(editor, entries, panels=[])
    text = dict(entries)
    for shown in (False, True):
        _turn(plugin, "exporting", shown)
        assert panels.groups() == ()
    assert entries == text and profile[APART] == "filtering"


def test_a_section_turned_on_goes_where_the_project_has_it(plugin, apart, profile):
    editor, panels, dock, entries = plugin
    _open(editor, entries, custom=True, panels=[["filtering"], ["exporting"]])
    _turn(plugin, "exporting", False)
    assert panels.detach(M1)  # the layout is written meanwhile
    assert ["exporting"] in _kept(entries)["panels"]
    apart[1].clear()
    _turn(plugin, "exporting", True)
    assert apart[1] == [("detach", "exporting")]  # no other panel moves
    _turn(plugin, "exporting", False)
    panels.attach_all()  # every section in the dock: the one turned off too
    _turn(plugin, "exporting", True)
    assert panels.groups() == () and _kept(entries)["panels"] == [] and not profile[APART]


def test_a_section_off_stays_apart_in_the_project_when_a_panel_of_widgets_changes(plugin):
    editor, panels, dock, entries = plugin
    _open(editor, entries, custom=True, panels=[["exporting"]])
    _turn(plugin, "exporting", False)
    dock._fm_modules.rename("m1", "Other")
    assert panels.groups() == () and _kept(entries)["panels"] == [["exporting"]]


@pytest.mark.parametrize("own", (False, True), ids=("of the profile", "of the project"))
def test_the_last_section_of_the_dock_turned_off_exploring_comes_back_until_it_is_on(plugin, profile, own):
    """EXPLORING came back for good in the profile."""
    editor, panels, dock, entries = plugin
    groups = [["agent"], ["exploring"], ["filtering", "configuration"]]
    profile[APART] = "agent" if own else "agent,exploring,filtering+configuration"
    _open(editor, entries, **({"panels": groups} if own else {}))
    held, text = dict(profile), dict(entries)
    assert panels.in_dock() == ("exporting",)
    _turn(plugin, "exporting", False)
    assert panels.in_dock() == ("exploring",) and panels.groups() == _groups("agent", "filtering+configuration")
    assert profile == held and entries == text
    _turn(plugin, "exporting", True)
    assert panels.in_dock() == ("exporting",) and sorted(panels.groups()) == sorted(map(tuple, groups))
    assert profile == held and entries == text


@pytest.mark.parametrize("layout", ({}, {"panels": [["exporting"]]}), ids=("of the profile", "of the project"))
def test_every_section_put_back_while_the_one_apart_is_off_is_the_last_word(plugin, profile, layout):
    editor, panels, dock, entries = plugin
    profile[APART] = "exporting"
    _open(editor, entries, **layout)
    _turn(plugin, "exporting", False)
    assert panels.groups() == () and editor._state["panels"] == [["exporting"]]
    panels.attach_all()  # none to move
    _turn(plugin, "exporting", True)
    assert panels.groups() == () and profile[APART] == ""
    # The project with a layout forgets it too; one without any is not written for that
    assert (_kept(entries)["panels"] == []) if layout else (ENTRY not in entries)


def test_the_panels_window_does_not_keep_apart_a_section_that_is_off(plugin, profile):
    """« Everything in FilterMate » of the setup leaves the panels window: the custom panel there is not what it moves."""
    editor, panels, dock, entries = plugin
    profile[APART] = "exporting"
    _open(editor, entries, custom=True)
    _turn(plugin, "exporting", False)
    assert panels.to_window(M1)
    panels.attach_all(window=False)
    assert panels.windowed() == (M1,) and profile[APART] == ""
    _turn(plugin, "exporting", True)
    assert panels.groups() == ()


def test_every_section_put_back_when_they_all_are_gives_the_project_no_layout(plugin):
    editor, panels, dock, entries = plugin
    _open(editor, entries)
    panels.attach_all()
    assert not entries


@pytest.mark.parametrize("window", (True, False), ids=("everything", "the layout « Classic »"))
@pytest.mark.parametrize("groups", ([], [[M1]], [[M1], ["exporting"]]), ids=("none", "a custom panel", "both"))
def test_everything_in_filtermate_is_said_for_every_project(plugin, profile, groups, window):
    """The setup says so (« They stay for every project »), whatever was apart in the project open."""
    editor, panels, dock, entries = plugin
    profile[APART] = "agent,filtering"
    _open(editor, entries, custom=True, panels=groups)
    panels.attach_all(window=window)
    assert panels.groups() == () and profile[APART] == ""
    _open(editor, entries)
    assert panels.groups() == ()


# --- the moves of a custom panel ------------------------------------------------------------------------------------------

def _joined(panels):
    panel = panels.panel("exporting")
    assert panels.group(M1, "exporting")
    panels._on_reordered(panel, [M1, "exporting"])  # its chip dragged before the other one
    assert panels.groups() == ((M1, "exporting"),)
    assert panels.detach(M1)


@pytest.mark.parametrize("own, move", (
    ([], lambda panels: panels.detach(M1) and panels.attach(M1)),
    ([], lambda panels: panels.to_window(M1) and panels.back_from_window([M1])),
    ([], lambda panels: panels.all_to_window() and panels.all_from_window()),
    ([["exporting"]], _joined),
), ids=("out and back", "the panels window", "every panel in the window", "with a section"))
def test_a_custom_panel_moved_gives_the_layout_of_its_project_to_no_other(plugin, apart, profile, own, move):
    editor, panels, dock, entries = plugin
    profile[APART] = "agent,filtering+exporting"
    _open(editor, entries, custom=True, panels=own)
    before = panels.groups()
    move(panels)
    assert profile[APART] == "agent,filtering+exporting"
    panels.attach(M1)
    assert panels.groups() == before and profile[APART] == "agent,filtering+exporting"


def test_the_panels_window_closed_by_the_user_is_kept_so_in_the_project(plugin, profile):
    editor, panels, dock, entries = plugin
    _open(editor, entries, custom=True)
    assert panels.to_window(M1) and _kept(entries)["window"]["members"] == [M1]
    panels._panels_window.hide()
    panels._attach_window_closed()
    assert panels.windowed() == () and _kept(entries)["window"]["members"] == [] and not profile.get(APART)


def _close(key):
    """The panel of ``key`` closed by its cross."""
    return lambda panels: panels._attach_closed(panels.panel(key))


def _chips(*order):
    return lambda panels: panels._on_reordered(panels.panel(order[0]), list(order))


def _dropped_on(key, other):
    """The panel of ``key`` dropped as a tab of the one of ``other``: they merge."""
    def drop(panels):
        moved, there = panels.panel(key), panels.panel(other)
        panels._window.tabifyDockWidget(there, moved)
        assert panels._fuse_tabbed(moved)
    return drop


@pytest.mark.parametrize("saved, own, move, after, kept", (
    ("agent,filtering+exporting", ["configuration"], _close("configuration"), [], "agent,filtering+exporting"),
    ("agent,filtering+exporting", [], lambda panels: panels.detach("configuration"), ["configuration"],
     "agent,filtering+exporting,configuration"),
    ("agent,filtering+exporting", ["agent", "configuration"], _close("agent"), ["configuration"],
     "filtering+exporting"),
    ("agent", ["filtering+exporting"], lambda panels: panels.detach("exporting"), ["filtering", "exporting"],
     "agent,exporting"),
    ("agent,filtering", ["filtering", "exporting"], lambda panels: panels.group("exporting", "filtering"),
     ["filtering+exporting"], "agent,filtering+exporting"),
    ("agent", ["filtering", "exporting"], _dropped_on("exporting", "filtering"), ["filtering+exporting"],
     "agent,exporting"),
    ("agent", ["filtering+exporting"], _chips("exporting", "filtering"), ["exporting+filtering"], "agent"),
    ("filtering+exporting", ["filtering+exporting"], _chips("exporting", "filtering"), ["exporting+filtering"],
     "exporting+filtering"),
    ("filtering+exporting", ["exporting+filtering+" + M1], _chips(M1, "exporting", "filtering"),
     [M1 + "+exporting+filtering"], "filtering+exporting"),
    ("agent,configuration", ["filtering", "configuration"],
     lambda panels: panels.arrange([["exporting", "filtering"], ["configuration"]]),
     ["configuration", "exporting+filtering"], "agent,configuration,exporting+filtering"),
    ("agent,filtering+exporting", ["filtering+exporting", "configuration"],
     lambda panels: panels.arrange([["exporting", "filtering"]]), ["exporting+filtering"], "agent,exporting+filtering"),
), ids=("put back", "taken out", "a kept one put back", "out of a shared panel", "joins another", "panels merged",
        "chips of others", "chips dragged", "the chip of a custom panel", "arranged", "arranged in another order"))
def test_the_profile_follows_the_section_moved_not_the_others_of_the_project(plugin, profile, saved, own, move, after,
                                                                             kept):
    """CONFIGURATION put back in a project with a layout of its own: the others lost AGENT, FILTERING and EXPORTING."""
    editor, panels, dock, entries = plugin
    profile[APART] = saved
    _open(editor, entries, panels=[list(group) for group in _groups(*own)])
    move(panels)
    assert sorted(panels.groups()) == sorted(_groups(*after)) and profile[APART] == kept
    assert sorted(map(tuple, _kept(entries)["panels"])) == sorted(_groups(*after))


# --- the order of the tabs ------------------------------------------------------------------------------------------------

def _dragged(dock, order):
    """The chips of the lower rail as the user leaves them, said as ``DockSections`` says it."""
    chrome = importlib.import_module(PKG + ".ui.layout.dock_chrome")
    dock._fm_sections._dock = dock
    dock._fm_sections.bottom_rail.set_sections(order + ["configuration"])
    chrome.DockSections._save_orders(dock._fm_sections)


def _native(dock):
    return [key for key in dock._fm_sections.bottom_rail.sections() if key not in (M1, "configuration")]


def test_a_tab_dragged_is_kept_in_the_project_and_in_the_profile(plugin, profile):
    editor, panels, dock, entries = plugin
    _dragged(dock, ["exporting", M1, "filtering"])
    assert _kept(entries)["rails"]["bottom"] == ["exporting", M1, "filtering", "configuration"]
    assert profile[BOTTOM] == "exporting,filtering,configuration"  # nothing of the project
    assert TOP not in profile  # the other rail did not change


def test_the_tab_of_a_custom_panel_dragged_gives_the_order_of_its_project_to_no_other(plugin, profile):
    editor, panels, dock, entries = plugin
    profile[BOTTOM] = "filtering,exporting"
    _open(editor, entries, rails={"top": ["exploring"], "bottom": ["exporting", "filtering", M1]})
    _dragged(dock, [M1, "exporting", "filtering"])
    assert _kept(entries)["rails"]["bottom"] == [M1, "exporting", "filtering", "configuration"]
    assert profile[BOTTOM] == "filtering,exporting"


def test_the_order_of_the_profile_is_that_of_the_projects_without_a_layout(plugin, profile):
    editor, panels, dock, entries = plugin
    _dragged(dock, ["exporting", "filtering", M1])
    _open(editor, entries)
    assert _native(dock) == ["exporting", "filtering"] and not entries
    _open(editor, entries, rails={"top": ["exploring"], "bottom": ["filtering", "exporting"]})
    assert _native(dock) == ["filtering", "exporting"]  # its own comes first
    assert profile[BOTTOM] == "exporting,filtering,configuration"
    _open(editor, entries)
    assert _native(dock) == ["exporting", "filtering"]


def test_the_usual_order_without_any_in_the_profile(plugin):
    editor, panels, dock, entries = plugin
    _open(editor, entries, rails={"top": ["exploring"], "bottom": ["exporting", "filtering"]})
    assert _native(dock) == ["exporting", "filtering"]
    _open(editor, entries)
    assert _native(dock) == ["filtering", "exporting"]


def test_agent_installed_after_the_start_keeps_the_place_the_user_gave_it(plugin):
    editor, panels, dock, entries = plugin
    dock._fm_sections.top_rail.set_sections(["exploring", "agent"])  # as ``DockSections.add_section`` reads the profile
    editor.restore_panels()
    editor.sync()
    assert dock._fm_sections.top_rail.sections() == ["exploring", "agent"]


@pytest.mark.parametrize("kept, order", (("exploring", ["agent", "exploring"]), ("", ["agent", "exploring"]),
                                         ("exploring,agent", ["exploring", "agent"])))
def test_agent_comes_first_when_the_profile_does_not_name_it(plugin, profile, kept, order):
    """5.1.4 wrote ``exploring`` alone when a chip was dragged with AGENT off: turned on, it came after EXPLORING."""
    editor, panels, dock, entries = plugin
    profile[TOP] = kept
    chrome = importlib.import_module(PKG + ".ui.layout.dock_chrome")
    assert chrome.kept_order("top") == order  # what ``DockSections.add_section`` gives its rail
    _open(editor, entries)
    assert dock._fm_sections.top_rail.sections() == order


# --- Undo and Discard ---------------------------------------------------------------------------------------------------------

def _moved(plugin, move):
    """A section moved during the session of every panel: one step."""
    editor, panels, dock, entries = plugin
    editor.section_drag_started()
    move()
    editor.section_drag_finished()


def test_undo_of_a_row_gives_nothing_of_the_project_to_the_profile(plugin, profile):
    editor, panels, dock, entries = plugin
    profile[APART] = "filtering"
    _open(editor, entries, panels=[["exporting"]], rails={"top": ["exploring"], "bottom": ["exporting", "filtering"]})
    held = dict(profile)
    assert editor.begin_panel("exporting")
    names = list(editor.positions()["exporting"])
    assert editor.move_row(names[0], "exporting", 1)
    editor.undo()
    assert editor.positions()["exporting"] == names and profile == held


def test_undo_gives_the_profile_back_what_it_kept_and_redo_what_the_move_wrote(plugin, profile):
    """In a project with a layout of its own, Undo wrote that layout in the profile."""
    editor, panels, dock, entries = plugin
    profile[APART] = "agent,filtering"
    _open(editor, entries, panels=[["exporting"], ["agent"]])
    assert editor.begin()
    _moved(plugin, lambda: panels.attach("agent"))
    assert panels.groups() == (("exporting",),) and profile[APART] == "filtering"
    editor.undo()
    assert panels.groups() == _groups("exporting", "agent") and profile[APART] == "agent,filtering"
    editor.redo()
    assert panels.groups() == (("exporting",),) and profile[APART] == "filtering"
    editor.undo()
    _open(editor, entries)
    assert panels.groups() == (("agent",), ("filtering",))


def test_undo_of_every_section_put_back_in_the_dock(plugin, profile):
    """A step a section; AGENT, turned off, is kept apart by the profile alone. All of them taken back, the project has
    no layout of its own, as before."""
    editor, panels, dock, entries = plugin
    panels._dock._fm_sections.off = {"agent"}
    profile[APART] = "filtering,exporting,agent"
    _open(editor, entries)
    assert editor.begin()
    panels.attach_all()
    assert panels.groups() == () and profile[APART] == "" and _kept(entries)["panels"] == []
    while editor.history.undo_stack:
        editor.undo()
    assert set(panels.groups()) == {("filtering",), ("exporting",)} and profile[APART] == "filtering,exporting,agent"
    assert editor._state["panels"] == [["filtering"], ["exporting"], ["agent"]] and not entries
    while editor.history.redo_stack:
        editor.redo()
    assert panels.groups() == () and profile[APART] == "" and _kept(entries)["panels"] == []


def test_a_drag_taken_back_by_undo_is_taken_back_in_the_profile(plugin, profile):
    editor, panels, dock, entries = plugin
    profile[BOTTOM] = "filtering,exporting"
    _open(editor, entries, rails={"top": ["exploring"], "bottom": ["exporting", "filtering", M1]})
    assert editor.begin()
    _moved(plugin, lambda: _dragged(dock, ["exporting", M1, "filtering"]))
    assert profile[BOTTOM] == "filtering,exporting"  # the tab of the custom panel moved
    _moved(plugin, lambda: _dragged(dock, [M1, "filtering", "exporting"]))
    _moved(plugin, lambda: _dragged(dock, ["exporting", "filtering", M1]))
    assert profile[BOTTOM] == "exporting,filtering,configuration"
    editor.undo()
    editor.undo()
    assert _native(dock) == ["exporting", "filtering"] and profile[BOTTOM] == "filtering,exporting"
    editor.redo()
    editor.redo()
    assert _native(dock) == ["exporting", "filtering"] and profile[BOTTOM] == "exporting,filtering,configuration"


@pytest.mark.parametrize("back", (False, True), ids=("moved", "moved, then moved back"))
def test_discard_gives_the_profile_back_what_it_kept(plugin, profile, back):
    editor, panels, dock, entries = plugin
    profile[APART] = "agent,filtering+exporting"
    _open(editor, entries, panels=[["exporting"]])
    assert editor.begin()
    _moved(plugin, lambda: panels.attach("exporting"))
    assert profile[APART] == "agent,filtering"
    if back:
        _moved(plugin, lambda: panels.detach("exporting"))
        assert profile[APART] == "agent,filtering,exporting" and not editor.changed()
    assert editor.abandon()
    assert panels.groups() == (("exporting",),) and profile[APART] == "agent,filtering+exporting"


@pytest.mark.parametrize("scoped", (False, True), ids=("of every panel", "of one panel"))
def test_discard_gives_the_profile_back_when_no_section_had_to_move(plugin, profile, scoped):
    """« Everything in FilterMate » where it is so already: only the profile changed. No step to take back; beside the
    session of one panel, it is not of that session."""
    editor, panels, dock, entries = plugin
    profile[APART] = "filtering"
    _open(editor, entries, panels=[])
    assert editor.begin_panel("filtering") if scoped else editor.begin()
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    panels.attach_all()
    assert profile[APART] == "" and len(editor.history.undo_stack) == 1
    editor.undo()
    editor.redo()
    assert editor.abandon() and editor.positions()["filtering"] == names
    assert profile[APART] == ("" if scoped else "filtering")


def test_undo_of_a_custom_panel_deleted_leaves_the_profile(plugin, profile):
    editor, panels, dock, entries = plugin
    profile[APART] = "filtering"
    _open(editor, entries, panels=[["exporting"], [M1]])
    assert editor.begin()
    dock._fm_modules.save([])
    assert panels.groups() == (("exporting",),)
    editor.undo()
    assert panels.groups() == (("exporting",), (M1,)) and profile[APART] == "filtering"


@pytest.mark.parametrize("session", (False, True), ids=("live", "in a session"))
def test_the_custom_panel_that_holds_the_dock_deleted_exploring_comes_back(plugin, profile, session):
    editor, panels, dock, entries = plugin
    every = [["agent"], ["exploring"], ["filtering", "exporting", "configuration"]]
    profile[APART] = "filtering"
    _open(editor, entries, custom=True, panels=every)
    assert panels.in_dock() == (M1,) and (not session or editor.begin())
    dock._fm_modules.save([])
    assert panels.in_dock() == ("exploring",)
    assert _kept(entries)["panels"] == [["agent"], ["filtering", "exporting", "configuration"]]
    if session:
        editor.undo()
        assert panels.in_dock() == (M1,) and _kept(entries)["panels"] == every
        editor.redo()
        assert panels.in_dock() == ("exploring",) and M1 not in panels._present()
        assert editor.abandon() and panels.in_dock() == (M1,) and _kept(entries)["panels"] == every
    assert profile[APART] == "filtering"


@pytest.mark.parametrize("way", ("discard", "moved back", "row", "undo"))
def test_a_project_without_a_layout_has_none_again_once_its_session_is_taken_back(plugin, profile, way):
    """Discard gave it one, and it followed the profile no more."""
    editor, panels, dock, entries = plugin
    profile[APART] = "filtering"
    _open(editor, entries)
    dirty = _dirty_project(editor.project)
    assert editor.begin()
    if way == "row":
        names = list(editor.positions()["exporting"])
        assert editor.move_row(names[0], "exporting", 1)
    else:
        _moved(plugin, lambda: panels.detach("exporting"))
    assert ENTRY in entries and dirty["dirty"]
    if way == "moved back":
        _moved(plugin, lambda: panels.attach("exporting"))
        assert not editor.changed()
    if way == "undo":
        editor.project.setDirty(False)  # saved meanwhile, with that layout
        editor.undo()
        assert not entries and dirty["dirty"]
        editor.redo()
        assert _kept(entries)["panels"] == [["filtering"], ["exporting"]]
        editor.undo()
        assert editor.finish()
    else:
        assert editor.abandon() and not dirty["dirty"]
    assert not entries and panels.groups() == (("filtering",),) and profile[APART] == "filtering"
    assert editor.own_panels() is None
    profile[APART] = "agent"  # moved in another project
    _open(editor, entries)
    assert panels.groups() == (("agent",),)


@pytest.mark.parametrize("beside", ("a section", "a tool of the rail"))
def test_what_was_done_beside_the_session_of_a_panel_stays_after_discard(plugin, beside):
    """In a project that had no layout: it has one from then on."""
    editor, panels, dock, entries = plugin
    _open(editor, entries)
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    if beside == "a section":
        assert panels.detach("exporting")
    else:
        assert editor.change_exploring_tools("vector", ["identify"])
    assert editor.abandon() and editor.positions()["filtering"] == names
    kept = _kept(entries)
    assert kept["panels"] == ([["exporting"]] if beside == "a section" else [])
    assert beside == "a section" or "identify" in kept["exploring"]["vector"]["hidden"]


def test_discard_with_the_custom_panel_in_the_window_leaves_no_section_in_the_dock(plugin):
    """It was still in the window when the sections went out: the last one could not, against what the project says."""
    editor, panels, dock, entries = plugin
    own = [["agent"], ["exploring"], ["configuration"], ["filtering", "exporting"]]
    _open(editor, entries, custom=True, panels=own)
    assert editor.begin()
    panels.attach_all()
    assert panels.to_window(M1) and editor.abandon()
    assert panels.in_dock() == (M1,) and panels.windowed() == ()
    assert sorted(panels.groups()) == sorted(map(tuple, own)) and _kept(entries)["panels"] == own


def test_undo_of_a_section_leaves_the_panels_window_as_it_is(plugin, apart):
    editor, panels, dock, entries = plugin
    _open(editor, entries, custom=True, panels=[])
    assert panels.to_window(M1) and editor.begin()
    _moved(plugin, lambda: panels.detach("exporting"))
    apart[1].clear()
    editor.undo()
    assert apart[1] == [("attach", "exporting")] and panels.windowed() == (M1,)


def test_a_section_moved_during_the_session_of_one_panel_is_no_step_of_it(plugin, profile):
    """The section stays where it went after Undo and Discard, and the profile keeps it there."""
    editor, panels, dock, entries = plugin
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    assert panels.detach("exporting")
    editor.undo()
    assert editor.positions()["filtering"] == names
    assert editor.move_row(names[0], "filtering", 1) and editor.abandon()
    assert panels.groups() == (("exporting",),) and profile[APART] == "exporting"


# --- any gestures, any projects -----------------------------------------------------------------------------------------------

NATIVE = ("agent", "exploring", "filtering", "exporting", "configuration")


def _sound(panels, done):
    """The dock is never empty, and each page is where the panels say."""
    assert panels.in_dock(), (done, panels.groups())
    for key in panels._present():
        home = panels._home.get(key)
        inside = [holder for holder in panels._holders() if holder.isAncestorOf(panels._page(key))]
        assert inside == ([home] if home is not None else []), (done, key, home)


def _gesture(rng, plugin, off, turns=True):
    editor, panels, dock, entries = plugin
    custom = [M1] if M1 in panels._present() else []
    key = rng.choice([*NATIVE, M1])
    kind = rng.choice(["detach", "detach", "attach", "attach", "group", "chips", "all out", "all in", "classic", "tabs",
                       "window", "back"] + ["turn"] * turns)
    if kind in ("detach", "attach"):
        getattr(panels, kind)(key)
    elif kind == "group" and panels.detached():
        panels.group(key, rng.choice(panels.detached()))
    elif kind == "chips":
        shared = [panel for panel in panels._panels if len(panel.members) > 1]
        if shared:
            panel = rng.choice(shared)
            key = rng.sample(panel.members, len(panel.members))
            if key != list(panel.members):
                panels._on_reordered(panel, key)
    elif kind == "all out":
        panels.detach_all()
    elif kind in ("all in", "classic"):
        panels.attach_all(window=kind == "all in")
    elif kind == "tabs":
        key = rng.sample(["filtering", "exporting", *custom], 2 + len(custom))
        _dragged(dock, key)
    elif kind == "window":
        panels.to_window(M1)
    elif kind == "back":
        panels.all_from_window()
    elif kind == "turn":
        key = rng.choice(["filtering", "exporting"])
        (off.discard if key in off else off.add)(key)
        _turn(plugin, key, key not in off)
    return kind, key


def _layout(rng):
    """A project: with M1 or not, with a layout or with none."""
    layout = {"custom": rng.random() < 0.6}
    if rng.random() < 0.6:
        groups = []
        for key in rng.sample([*NATIVE, M1], rng.randint(0, 6)):
            if groups and rng.random() < 0.4:
                groups[-1].append(key)
            else:
                groups.append([key])
        layout.update(panels=groups, rails={"top": rng.choice([["agent", "exploring"], ["exploring", "agent"]]),
                                            "bottom": rng.sample(["filtering", "exporting", "configuration", M1], 4)})
    return layout


def _shown(panels, groups):
    """``groups`` as the dock can show them: the sections it has, EXPLORING in it when it would keep none."""
    here = panels._present()
    out = {key for group in groups for key in group}
    if out.issuperset(here):
        out.discard("exploring")
    shown = [tuple(key for key in group if key in here and key in out) for group in groups]
    return {group for group in shown if group}


def _said(profile):
    """What the profile gives the projects without a layout."""
    return {key: profile.get(key) or "" for key in (APART, TOP, BOTTOM)}


def _all(plugin, profile):
    editor, panels, dock, entries = plugin
    rails = [rail.sections() for rail in (dock._fm_sections.top_rail, dock._fm_sections.bottom_rail)]
    return set(panels.groups()), panels.windowed(), rails, _said(profile), ENTRY in entries


@pytest.mark.parametrize("turns", (False, True), ids=("", "sections turned off and on"))
@pytest.mark.parametrize("seed", range(16))
def test_undo_redo_and_discard_of_any_gestures(plugin, profile, seed, turns):
    editor, panels, dock, entries = plugin
    rng, off, done = random.Random(seed), set(), []
    profile[APART] = ",".join(rng.sample(NATIVE, rng.randint(0, 3)))
    _open(editor, entries, **_layout(rng))
    _sound(panels, done)
    assert editor.begin()
    start, unsaid = _all(plugin, profile), False
    for _step in range(rng.randint(1, 6)):
        dragged, held, steps = rng.random() < 0.5, _said(profile), len(editor.history.undo_stack)
        if dragged:
            editor.section_drag_started()
        done.append(_gesture(rng, plugin, off, turns))
        if dragged:
            editor.section_drag_finished()
        # « Everything in FilterMate » where it is so: the profile alone changes, no step says it, Discard gives it back
        unsaid = unsaid or (_said(profile) != held and len(editor.history.undo_stack) == steps)
        _sound(panels, done)
    end = _all(plugin, profile)

    def back_at(state, way, but=()):
        now = _all(plugin, profile)
        for index, name in enumerate(("panels", "window", "tabs", "profile", "layout of its own")):
            assert name in but or (off and index < 3) or now[index] == state[index], (way, name, done)

    steps = len(editor.history.undo_stack)
    while editor.history.undo_stack:
        editor.undo()
        _sound(panels, done)
    if steps:
        back_at(start, "undo", ["profile"] * unsaid)
        while editor.history.redo_stack:
            editor.redo()
            _sound(panels, done)
        back_at(end, "redo", ["layout of its own"])  # none, when the last step had put everything back
    for _step in range(rng.randint(0, steps)):
        editor.undo()
    assert editor.abandon()
    _sound(panels, done)
    back_at(start, "discard")


@pytest.mark.parametrize("seed", range(16))
def test_any_projects_one_after_the_other(plugin, apart, profile, seed):
    editor, panels, dock, entries = plugin
    rng, off, done = random.Random(1000 + seed), set(), []
    for _project in range(6):
        layout, held = _layout(rng), _said(profile)
        done.append(layout)
        for again in (False, True):
            apart[1].clear()
            _open(editor, entries, **layout)
            assert _said(profile) == held and (ENTRY in entries) == ("panels" in layout), done
            assert "panels" not in layout or _kept(entries)["panels"] == layout["panels"], done
            _sound(panels, done)
            assert set(panels.groups()) == _shown(panels, layout.get("panels", panels.kept_apart())), done
            assert not again or not [key for _way, key in apart[1] if key != M1], (apart[1], done)
        if rng.random() < 0.3:
            assert editor.begin()
        for _step in range(rng.randint(0, 3)):
            done.append(_gesture(rng, plugin, off))
            _sound(panels, done)


@pytest.mark.parametrize("seed", range(16))
def test_gestures_beside_the_session_of_a_panel_then_in_the_session_of_all(plugin, profile, seed):
    """A section moved beside the session of one panel is no step of it; once the session is widened, it is."""
    editor, panels, dock, entries = plugin
    rng = random.Random(seed)
    profile[APART] = rng.choice(["", "filtering", "agent,filtering+exporting"])
    _open(editor, entries, custom=True, **rng.choice([{}, {"panels": [["exporting"]]},
                                                      {"panels": [["configuration", "agent"]]}]))

    def gesture():
        key = rng.choice([*NATIVE, M1])
        kind = rng.choice(["detach", "attach", "tabs", "group"])
        if kind == "tabs":
            _dragged(dock, rng.sample(["filtering", "exporting", M1], 3))
        elif kind == "group":
            panels.detached() and panels.group(key, rng.choice(panels.detached()))
        else:
            getattr(panels, kind)(key)

    assert editor.begin_panel("filtering")
    for _step in range(3):
        gesture()
        names = list(editor.positions()["filtering"])
        editor.move_row(names[0], "filtering", rng.randint(0, len(names) - 1))
    middle = _all(plugin, profile)[:4]
    for _step in range(rng.randint(0, 3)):
        editor.undo()
    assert _all(plugin, profile)[:4] == middle and editor.widen()
    depth = len(editor.history.undo_stack)
    for _step in range(3):
        gesture()
    while len(editor.history.undo_stack) > depth:
        editor.undo()
    assert _all(plugin, profile)[:4] == middle
    while editor.history.redo_stack:
        editor.redo()
    assert editor.abandon() and _all(plugin, profile)[:4] == middle
