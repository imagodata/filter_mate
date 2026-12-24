# -*- coding: utf-8 -*-
"""Ctrl+PgDown and Ctrl+PgUp walk the row of tabs, and its list shows the history of the project (DuoView.step and
_show_history, DuoTabs.walk and set_history), on the real sections of a minimal dock."""
import importlib
import types

from . import test_panels_apart_qt as apart
from .test_panels_apart_qt import A, B, C, D, QtWidgets

# The dock of the halves chosen separately (pytest finds its fixtures in this module's names).
loaded, dock = apart.loaded, apart.dock


def together(dock):
    dock.view.set_apart(False)
    dock.settle()


def walked(dock, forth, times):
    seen = []
    for _turn in range(times):
        assert dock.view.step(forth)
        dock.settle()
        seen.append(dock.view.row.current())
    return seen


def test_the_walk_is_the_row_agent_first_and_exporting_last(dock):
    together(dock)
    keys = dock.view.row.walk()
    assert keys[0] == "agent" and keys[-1] == "exporting" and "configuration" not in keys
    assert len(keys) > 3 and len(set(keys)) == len(keys)
    dock.open("configuration")  # by the list: it has a button while it is open, and is of the walk
    assert dock.view.row.walk() == keys + ["configuration"]


def test_page_down_opens_each_button_in_turn_and_comes_round(dock):
    together(dock)
    keys = dock.view.row.walk()
    dock.open("agent")
    assert dock.view.row.current() == "agent"
    assert walked(dock, True, len(keys)) == keys[1:] + keys[:1]


def test_page_up_goes_the_other_way_round(dock):
    together(dock)
    keys = dock.view.row.walk()
    dock.open("agent")
    assert walked(dock, False, len(keys)) == list(reversed(keys))


def test_a_tab_reached_by_the_keys_shows_both_its_panels(dock):
    dock.sections.set_duos({A: B, C: D})
    together(dock)
    dock.open(A)
    assert dock.shown() == (A, B)
    assert dock.view.step(True)
    dock.settle()
    assert dock.shown() == (C, D)
    assert dock.view.step(False)
    dock.settle()
    assert dock.shown() == (A, B)


def test_with_the_halves_chosen_separately_the_keys_walk_the_half_the_keyboard_is_in(dock, loaded, monkeypatch):
    dock.open(A, B)
    view = dock.view
    assert view.apart and view.lower_row.isVisible()
    assert view.lower_row.walk() == ["filtering", B, D]  # AGENT and EXPORTING are of the row at the top
    monkeypatch.setattr(loaded.view.QApplication, "focusWidget", staticmethod(lambda: None))
    assert view.step(True)
    dock.settle()
    assert dock.shown() == (C, B)  # the half above, the other one stays
    monkeypatch.setattr(loaded.view.QApplication, "focusWidget", staticmethod(lambda: dock.sections._pages[B]))
    assert view.step(True)
    dock.settle()
    assert dock.shown() == (C, D)
    assert view.step(True)  # round the row below
    dock.settle()
    assert dock.shown() == (C, "filtering")
    assert view.step(True)
    dock.settle()
    assert dock.shown() == (C, B)
    monkeypatch.setattr(loaded.view.QApplication, "focusWidget", staticmethod(lambda: dock.sections._pages[C]))
    assert view.step(False)
    dock.settle()
    assert dock.shown() == (A, B)


def test_nothing_to_walk_without_the_row(dock):
    dock.open(A, B)
    dock.sections.set_headers("rails")
    dock.settle()
    assert not dock.view.on and dock.view.step(True) is False
    assert dock.shown() == (A, B)


def test_the_list_of_the_row_at_the_top_ends_with_the_history_of_the_project(dock):
    opened = []
    dock.sections._dock._history_controller = lambda: types.SimpleNamespace(open=lambda: opened.append("history"))
    creator = QtWidgets.QPushButton()
    dock.view.set_panels(None, creator)
    menu = dock.view.row.more_menu()
    last = menu.actions()[-1]
    assert last.objectName() == "action_duo_history" and last.text() == "Project history…"
    assert menu.actions()[-2].menu().objectName() == "menu_duo_layout" and menu.actions()[-3].isSeparator()
    last.trigger()
    assert opened == ["history"]
    lower = dock.view.lower_row.more_menu()
    assert "action_duo_history" not in [action.objectName() for action in lower.actions()]
    for held in (menu, lower, creator):
        held.deleteLater()


def test_a_dock_without_history_opens_none(dock):
    dock.view._show_history()  # the minimal dock has no history: nothing, and no error
    dock.sections._dock._history_controller = lambda: None  # not built yet
    dock.view._show_history()


def test_the_history_entry_is_off_while_the_dock_has_no_history_to_show(dock):
    """A dock whose history is not built: an entry that opened nothing was a click for nothing (review, 18/12/2026)."""
    dock.sections._dock._history_controller = lambda: None
    creator = QtWidgets.QPushButton()
    dock.view.set_panels(None, creator)
    menu = dock.view.row.more_menu()
    assert menu.actions()[-1].objectName() == "action_duo_history" and not menu.actions()[-1].isEnabled()
    dock.sections._dock._history_controller = lambda: types.SimpleNamespace(open=lambda: None)
    later = dock.view.row.more_menu()  # read when the list opens
    assert later.actions()[-1].isEnabled()
    for held in (menu, later, creator):
        held.deleteLater()


def test_the_list_offers_the_layouts_of_the_panel_with_their_drawing(dock, monkeypatch):
    """« Layout ▸ » (audit of 23/12/2026, A7): the three names, each drawn, the one there is checked."""
    preset = importlib.import_module(type(dock.view).__module__.rsplit(".", 1)[0] + ".layout_preset")
    asked, now = [], ["hybrid"]
    monkeypatch.setattr(preset, "preset_now", lambda _dock: now[0])
    monkeypatch.setattr(preset, "put_soon", lambda _dock, name: asked.append(name))
    creator = QtWidgets.QPushButton()
    dock.view.set_panels(None, creator)
    menu = dock.view.row.more_menu()
    layouts = next(action.menu() for action in menu.actions() if action.menu() is not None)
    entries = layouts.actions()
    assert layouts.title() == "Layout" and [entry.text() for entry in entries] == ["Classic", "Hybrid", "Separate panels"]
    assert [entry.isChecked() for entry in entries] == [False, True, False]
    assert all(not entry.icon().isNull() and entry.toolTip() != entry.text() for entry in entries)
    entries[2].trigger()
    assert asked == ["panels"]
    now[0] = "custom"  # a layout of the user's own: none is checked
    later = dock.view.row.more_menu()
    layouts = next(action.menu() for action in later.actions() if action.menu() is not None)
    assert not any(entry.isChecked() for entry in layouts.actions())
    monkeypatch.setattr(dock.view, "_editing", lambda: True)  # a layout session: said, and nothing moves
    said = []
    monkeypatch.setattr(dock.view, "_say_editing", said.append)
    layouts.actions()[0].trigger()
    assert asked == ["panels"] and len(said) == 1
    lower = dock.view.lower_row.more_menu()
    assert not any(action.menu() for action in lower.actions())
    for held in (menu, later, lower, creator):
        held.deleteLater()


def test_a_step_hands_the_keyboard_back_to_the_row_when_the_dock_lost_it(dock, loaded, monkeypatch):
    """The page that had the focus is hidden by the step: wherever Qt sent the focus, the next key is the dock's."""
    together(dock)
    dock.open("agent")
    view, outside, given = dock.view, QtWidgets.QPushButton(), []  # outside: the map, another panel of QGIS
    monkeypatch.setattr(view.row, "setFocus", lambda *reason: given.append(reason))
    monkeypatch.setattr(loaded.view.QApplication, "focusWidget", staticmethod(lambda: outside))
    assert view.step(True)
    assert len(given) == 1
    monkeypatch.setattr(loaded.view.QApplication, "focusWidget", staticmethod(lambda: None))
    assert view.step(True)
    assert len(given) == 2
    assert view.row.isVisible() and dock.sections._dock.isAncestorOf(view.row)
    monkeypatch.setattr(loaded.view.QApplication, "focusWidget", staticmethod(lambda: view.row))
    assert view.step(True)
    assert len(given) == 2  # in the dock, and shown: the focus stays where it is
    outside.deleteLater()


def test_the_row_has_no_history_entry_until_it_is_given_one(dock):
    menu = dock.view.row.more_menu()
    assert "action_duo_history" not in [action.objectName() for action in menu.actions()]
    menu.deleteLater()
