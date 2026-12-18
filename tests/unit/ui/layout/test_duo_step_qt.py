# -*- coding: utf-8 -*-
"""Ctrl+PgDown and Ctrl+PgUp walk the row of tabs, and its list shows the history of the project (DuoView.step and
_show_history, DuoTabs.walk and set_history), on the real sections of a minimal dock."""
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
    assert menu.actions()[-2].isSeparator()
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


def test_the_row_has_no_history_entry_until_it_is_given_one(dock):
    menu = dock.view.row.more_menu()
    assert "action_duo_history" not in [action.objectName() for action in menu.actions()]
    menu.deleteLater()
