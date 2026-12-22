"""A panel that filters by itself and the dock (core/modules/roles.py): what the controller tells the dock, what its
menus offer, and what opens when a layer is ticked. The two stacks are checked in a real QGIS
(tests/qgis_headless/check_panel_roles.py)."""
import importlib
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    PKG, QtWidgets, host, layout_editor, model, real_qt,
)
from .test_module_tab_qt import _APP
from .test_panel_duos_qt import led, offered, role_menu, three  # noqa: F401 - led and three are fixtures

pytestmark = pytest.mark.unit
roles = importlib.import_module(PKG + ".core.modules.roles")


OWN = "Filters by itself"


@pytest.fixture
def own(three, monkeypatch):
    """A panel filters by itself once it is titled so: the control of a spatial filter reads a layer of QGIS, and
    what makes a panel one of them is checked without Qt (tests/unit/core/modules/test_roles.py). Returns what gives
    a panel that title, or takes it back: a save, as a layer ticked in its spatial filter."""
    ctrl = three[0]
    monkeypatch.setattr(roles, "filters", lambda module: module["title"].startswith(OWN))
    return lambda module_id, on=True: ctrl.rename(module_id, f"{OWN} {module_id}" if on else module_id)


def told(dock):
    call = dock._fm_sections.set_duos.call_args
    return call.args, call.kwargs


def in_view(ctrl, state, dock, panel="module_m3", below="filtering"):
    """``panel`` is the one open above, ``below`` under it, and the row of tabs opens a tab as the dock does: the
    tab of a panel brings FILTERING under it when they open together, and folds what is below otherwise. Returns
    what is open below, as the dock says it."""
    shown = {"below": below}

    def opened(key):
        explores = key[len("module_"):] in roles.explorers(state.data)
        ctrl._view.above, shown["below"] = (key, "filtering") if explores else ("", None)
    ctrl._view.open_tab = Mock(side_effect=opened)
    ctrl._view.above = panel if below == "filtering" and panel[len("module_"):] in roles.explorers(state.data) else ""
    dock._fm_sections._open_in_stack = lambda key: key == panel
    dock._fm_sections.bottom_key = lambda: shown["below"]
    return shown


def test_the_dock_is_told_who_opens_with_filtering_now_and_who_filters_by_itself(three, own):
    ctrl, state, dock = three
    ctrl.set_mate("m3", "filtering")
    assert told(dock) == (({}, ["module_m3"]), {"own": []})
    own("m3")
    assert told(dock) == (({}, []), {"own": ["module_m3"]})
    assert model.explorers(state.data) == ["m3"], "the link stays written: it holds again once no layer is ticked"
    own("m3", False)
    assert told(dock) == (({}, ["module_m3"]), {"own": []})


def test_in_view_above_filtering_a_panel_opens_alone_as_soon_as_it_filters_by_itself_and_back(three, own):
    """FILTERING left under it would still have the bar: Filter would run FILTERING, not the widgets of the panel."""
    ctrl, state, dock = three
    ctrl.set_mate("m3", "filtering")
    shown = in_view(ctrl, state, dock)
    ctrl.save(ctrl.modules())
    ctrl._view.open_tab.assert_not_called()  # nothing changed
    assert ctrl._view.explorer() == "module_m3"
    own("m3")
    ctrl._view.open_tab.assert_called_once_with("module_m3")
    assert shown["below"] is None and ctrl.active_id() == "m3", "the bar is the one of the panel"
    own("m3", False)
    assert ctrl._view.open_tab.call_count == 2 and shown["below"] == "filtering"
    assert ctrl.active_id() is None  # FILTERING is back, with the bar


def test_filtering_back_under_the_panel_takes_the_layer_it_reads(led, own):
    """Review of 21/12/2026: the source was said before FILTERING came back, to a panel that was not above it yet,
    and FILTERING showed the options of the active layer of QGIS under the panel."""
    ctrl, state, dock, followed, added = led
    added("m3", "A")
    in_view(ctrl, state, dock)
    own("m3")
    del followed[:]
    own("m3", False)
    assert ctrl._view.explorer() == "module_m3" and followed == [("module_m3", "A")]


@pytest.mark.parametrize("below", ["module_m1", None])
def test_another_panel_open_below_or_filtering_folded_by_hand_is_not_what_the_role_moves(three, own, below):
    """Review of 21/12/2026: with FILTERING turned off or out of the dock, a layer ticked folded the panel the user
    or the agent had opened below. Only FILTERING leaves from under a panel that filters by itself."""
    ctrl, state, dock = three
    ctrl.set_mate("m3", "filtering")
    shown = in_view(ctrl, state, dock, below=below)
    own("m3")
    ctrl._view.open_tab.assert_not_called()
    assert shown["below"] == below
    if below is not None:
        own("m3", False)
        ctrl._view.open_tab.assert_not_called()  # FILTERING does not take the place of the panel open below


def session(dock, editing=True):
    dock._fm_layout_editor = Mock(editing=editing, restoring=False, _project_changing=False, _updating_modules=False,
                                  host_of=lambda row_id: None, is_editing=lambda key: False,
                                  forget_later=lambda retired: False)
    return dock._fm_layout_editor


def test_a_role_that_changes_while_the_layout_is_edited_is_followed_once_the_session_is_over(three, own):
    """Review of 21/12/2026: the layers of a spatial filter are ticked in a session too (the form of the widget),
    and nothing opened the tab again after Done: FILTERING stayed under a panel that filters by itself."""
    ctrl, state, dock = three
    ctrl.set_mate("m3", "filtering")
    shown = in_view(ctrl, state, dock)
    editor = session(dock)
    own("m3")
    ctrl._view.open_tab.assert_not_called()  # the panels stay as the session shows them
    editor.session_changed.connect.assert_called_once_with(ctrl._roles_after_session)
    ctrl._roles_after_session()
    _APP.processEvents()
    ctrl._view.open_tab.assert_not_called()  # the session is not over
    editor.editing = False
    ctrl._roles_after_session()  # as the signal of the editor, once Done
    _APP.processEvents()
    ctrl._view.open_tab.assert_called_once_with("module_m3")
    assert shown["below"] is None and ctrl.active_id() == "m3"
    ctrl._roles_after_session()
    _APP.processEvents()
    assert ctrl._view.open_tab.call_count == 1  # once


def test_the_session_of_the_real_editor_says_when_it_is_over(layout_editor, three, own):  # noqa: F811
    """Its signal is what tells the panels: begun and ended as the pencil and Done do."""
    editor = layout_editor[0]
    ctrl, state, dock = three
    ctrl.set_mate("m3", "filtering")
    shown = in_view(ctrl, state, dock)
    assert editor.begin()
    own("m3")
    _APP.processEvents()
    ctrl._view.open_tab.assert_not_called()
    editor.finish()
    assert not editor.editing
    _APP.processEvents()
    ctrl._view.open_tab.assert_called_once_with("module_m3")
    assert shown["below"] is None


def test_a_role_changed_and_put_back_in_a_session_moves_nothing_after_it(three, own):
    ctrl, state, dock = three
    ctrl.set_mate("m3", "filtering")
    shown = in_view(ctrl, state, dock)
    editor = session(dock)
    own("m3")
    own("m3", False)  # unticked again, or the session discarded
    editor.editing = False
    ctrl._roles_after_session()
    _APP.processEvents()
    ctrl._view.open_tab.assert_not_called()
    assert shown["below"] == "filtering"


def test_with_the_halves_chosen_separately_filtering_stays_and_the_bar_goes_to_the_panel_that_filters(three, own):
    """Review of 21/12/2026: FILTERING already under the panel, a layer ticked left the bar to FILTERING, and the
    layers ticked in the panel were never filtered. The real row of tabs says no panel explores above FILTERING then
    (tests/unit/ui/layout/test_panels_apart_qt.py); here, as it would."""
    ctrl, state, dock = three
    ctrl.set_mate("m3", "filtering")
    shown = in_view(ctrl, state, dock)
    ctrl._view.apart = True
    ctrl.section_opened("module_m3")
    assert ctrl.active_id() is None  # it explores: the bar serves FILTERING
    ctrl._view.explorer = lambda: "" if "m3" in roles.own(state.data) else ctrl._view.above
    own("m3")
    ctrl._view.open_tab.assert_not_called()
    assert shown["below"] == "filtering" and ctrl.active_id() == "m3"
    own("m3", False)
    assert ctrl.active_id() is None


@pytest.mark.parametrize("case", ["another panel in view", "the halves chosen separately", "no row of tabs"])
def test_a_panel_that_is_not_in_view_or_whose_half_is_chosen_by_hand_is_left_where_it_is(three, own, case):
    ctrl, state, dock = three
    ctrl.set_mate("m3", "filtering")
    in_view(ctrl, state, dock, "module_m1" if case == "another panel in view" else "module_m3")
    ctrl._view.apart = case == "the halves chosen separately"
    ctrl._view.on = case != "no row of tabs"
    own("m3")
    ctrl._view.open_tab.assert_not_called()


def test_a_link_the_user_changes_is_opened_by_its_own_gesture_only(three, own):
    ctrl, state, dock = three
    in_view(ctrl, state, dock)
    own("m3")  # not linked to FILTERING: nothing to open again
    ctrl.set_mate("m3", "filtering")
    ctrl.set_mate("m3")
    own("m3", False)
    ctrl._view.open_tab.assert_not_called()


def test_filtering_is_not_offered_to_a_panel_that_filters_by_itself(three, own):
    ctrl, state, dock = three
    ctrl.set_mate("m3", "filtering")
    own("m3"), own("m1")
    menu, found = offered(ctrl, "m3")
    assert list(found) == ["none", "m1", "m2", "new"] and found["none"].isChecked()
    found["none"].trigger()  # checked already: a click on it does not take away the link the project keeps
    assert model.explorers(state.data) == ["m3"]
    # « Role ▸ » (lot 3): « Filter » checked, « Explore » greyed with what to do, above or below
    for module_id in ("m3", "m1"):
        menu, sub, entries = role_menu(ctrl, module_id)
        assert entries["filter"].isChecked() and entries["filter"].isEnabled()
        assert not entries["explore"].isEnabled()
        assert entries["explore"].text() == "Explore: untick the layers of its spatial filter"
        assert entries["read"].text() == "Read: it filters other layers"
    menu, sub, entries = role_menu(ctrl, "m2")
    assert entries["explore"].isEnabled() and entries["explore"].isChecked()
    own("m3", False), own("m1", False)
    menu, found = offered(ctrl, "m3")
    assert list(found) == ["none", "m1", "m2", "new"] and not found["none"].isChecked()
    menu, sub, entries = role_menu(ctrl, "m3")
    assert entries["explore"].isChecked() and entries["explore"].isEnabled()
