"""Two panels that open together: how they are chosen, created and kept (the two stacks of the dock are checked in a
real QGIS, tests/qgis_headless/check_panel_duos.py); and the rail with more panels than room."""
import importlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    BINDING, PKG, QtWidgets, View, host, layout_editor, model, real_qt,
)

pytestmark = pytest.mark.unit
QTest = importlib.import_module(BINDING + ".QtTest").QTest


@pytest.fixture
def three(host):  # noqa: F811
    """m1 and m2 below, m3 above."""
    ctrl, state, project, dock, driver = host
    ctrl.create("Second", source_id="m1")
    ctrl.create("Above & on top", source_id="m1", place="top")
    ctrl._view = View()  # the dock has its row of tabs: a panel can stand above FILTERING

    def paired(key):
        """As the dock: a panel linked to FILTERING, once opened with it, shows in the place of EXPLORING."""
        module_id = key[len("module_"):]
        ctrl._view.above = key if module_id in model.explorers(state.data) else ""
    dock._fm_sections.pair = Mock(side_effect=paired)
    dock._fm_sections.set_duos = Mock()
    return ctrl, state, dock


def offered(ctrl, module_id):
    menu = QtWidgets.QMenu()
    ctrl.fill_mates(menu, module_id)
    return menu, {action.objectName()[len("action_panel_mate_"):]: action for action in menu.actions()
                  if action.objectName()}


def role_menu(ctrl, module_id):
    """(the menu, « Role ▸ », its entries by role): the menu is kept, its submenu and actions go with it."""
    menu = QtWidgets.QMenu()
    sub = ctrl.fill_roles(menu, module_id)
    return menu, sub, {action.objectName()[len("action_panel_role_"):]: action for action in sub.actions()}


def placement_menu(ctrl, module_id):
    """(the menu, « Placement ▸ », its entries by placement): the menu is kept, its entries go with it."""
    menu = QtWidgets.QMenu()
    sub = ctrl.fill_placement(menu, module_id)
    return menu, sub, {action.objectName()[len("action_panel_place_"):]: action for action in sub.actions()}


def window(windowed=(), movable=True):
    """The panels of the dock as « Placement ▸ » reads them: which are in the panels window, which can go there."""
    return SimpleNamespace(in_window=lambda key: key in windowed, can_detach=lambda _key: movable, to_window=Mock())


def test_placement_checks_where_a_panel_opens_and_puts_it_elsewhere(three):
    """Lot 3 of the proposal of 21/12/2026, § 2: the forms of the page « + », drawn, to change them after."""
    ctrl, state, dock = three
    ctrl._follower.leads = lambda _host, _layer: None
    dock._fm_panels = window()
    menu, sub, found = placement_menu(ctrl, "m3")
    assert sub.title() == "Placement" and list(found) == ["alone", "above", "duo", "window"]
    assert [action.text() for action in sub.actions()] == ["Alone", "Above FILTERING", "Duo", "Dashboard"]
    assert found["alone"].isChecked() and all(not action.icon().isNull() for action in found.values())
    assert all(action.isEnabled() for action in found.values())
    found["above"].trigger()
    assert model.explorers(state.data) == ["m3"]
    menu, sub, found = placement_menu(ctrl, "m3")
    assert found["above"].isChecked()
    found["alone"].trigger()
    assert model.explorers(state.data) == [] and model.duos(state.data) == {}
    ctrl.set_mate("m3", "m1")
    menu, sub, found = placement_menu(ctrl, "m1")
    assert found["duo"].isChecked()
    writes = state.writes
    found["duo"].trigger()  # in a duo already: nothing to do
    assert state.writes == writes
    found["window"].trigger()
    dock._fm_panels.to_window.assert_called_once_with("module_m1")


def test_placement_makes_the_other_half_of_a_duo_by_its_dialog(three, monkeypatch):
    ctrl, state, dock = three
    asked = []
    monkeypatch.setattr(ctrl, "edit_module", lambda source_id="", mate="": asked.append(mate))
    menu, sub, found = placement_menu(ctrl, "m3")
    found["duo"].trigger()
    assert asked == ["m3"] and model.duos(state.data) == {}


def test_placement_in_the_panels_window_waits_for_the_panel_to_come_back(three):
    ctrl, state, dock = three
    dock._fm_panels = window(windowed=("module_m3",), movable=False)
    menu, sub, found = placement_menu(ctrl, "m3")
    assert found["window"].isChecked() and found["window"].isEnabled()
    assert [name for name, action in found.items() if not action.isEnabled()] == ["alone", "above", "duo"]
    # B6 (audit of 23/12/2026): a greyed placement says why in its entry, as a greyed role does
    assert [found[name].text() for name in ("alone", "above", "duo", "window")] == [
        "Alone: bring it back to the dock first", "Above FILTERING: bring it back to the dock first",
        "Duo: bring it back to the dock first", "Dashboard"]
    assert all(found[name].toolTip() == found[name].text() for name in ("alone", "above", "duo"))
    menu, sub, found = placement_menu(ctrl, "m1")  # the dock cannot let it go: no window for it
    assert found["alone"].isChecked() and not found["window"].isEnabled()
    del dock._fm_panels  # no panels window in this dock
    menu, sub, found = placement_menu(ctrl, "m1")
    assert not found["window"].isEnabled() and found["alone"].isEnabled()


def test_placement_says_why_a_panel_does_not_go_above_filtering(three, monkeypatch):
    ctrl, state, dock = three
    roles = importlib.import_module(PKG + ".core.modules.roles")
    monkeypatch.setattr(roles, "filters", lambda module: module["id"] == "m3")
    menu, sub, found = placement_menu(ctrl, "m3")
    assert not found["above"].isEnabled()
    assert found["above"].text() == found["above"].toolTip() == (
        "Above FILTERING: untick the layers of its spatial filter")
    ctrl._view.on = False  # a dock without its row of tabs
    menu, sub, found = placement_menu(ctrl, "m1")
    assert not found["above"].isEnabled()
    assert found["above"].text() == found["above"].toolTip() == (
        "Above FILTERING: FILTERING does not open under a panel in this dock")
    ctrl._feedback = object()  # a pass under way: nothing moves
    try:
        menu, sub, found = placement_menu(ctrl, "m1")
        assert not any(action.isEnabled() for action in found.values())
    finally:
        ctrl._feedback = None


def test_a_panel_is_offered_the_panels_of_the_other_stack_then_those_of_its_own(three):
    ctrl, state, dock = three
    menu, found = offered(ctrl, "m1")
    assert list(found) == ["none", "m3", "m2", "new"] and found["none"].isChecked() and not found["m3"].isChecked()
    assert found["m3"].text() == "Above && on top" and "above" in found["new"].text()
    menu, found = offered(ctrl, "m3")
    # FILTERING is no partner there: « Placement ▸ Above FILTERING » puts a panel above it (lot 3, decision 2)
    assert list(found) == ["none", "m1", "m2", "new"] and "below" in found["new"].text()


def test_a_partner_of_the_same_stack_goes_to_the_other_one_in_the_same_step(three, monkeypatch):
    """Lot 3 of the proposal of 21/12/2026: « Move to the top / bottom » is gone from the menu, and the row of tabs moves
    no panel while its halves open together. Chosen in « Opens with », a panel of the same stack goes to the other one,
    by the save that makes the duo, or not at all."""
    ctrl, state, dock = three
    writes = state.writes
    menu, found = offered(ctrl, "m1")
    assert found["m2"].text() == "Second (comes above)", "the entry says the partner changes its stack"
    found["m2"].trigger()
    places = {module["id"]: module["place"] for module in state.data}
    assert places == {"m1": "bottom", "m2": "top", "m3": "top"} and model.duos(state.data) == {"m2": "m1"}
    assert state.writes == writes + 1
    dock._fm_sections.pair.assert_called_once_with("module_m1")
    menu, found = offered(ctrl, "m3")  # m2 and m3 above: m3 takes m2 below, out of its duo with m1
    assert list(found) == ["none", "m1", "m2", "new"] and "now with" in found["m1"].text()
    assert found["m2"].text() == "Second (comes below) (now with “Zones”)", "it changes its stack and leaves its duo"
    found["m2"].trigger()
    places = {module["id"]: module["place"] for module in state.data}
    assert places == {"m1": "bottom", "m2": "bottom", "m3": "top"} and model.duos(state.data) == {"m3": "m2"}
    writes = state.writes
    with monkeypatch.context() as patch:  # refused as the chain is: nothing moves
        patch.setattr(ctrl, "_zone_left", lambda *_args: ("Second", "Above"))
        menu, found = offered(ctrl, "m1")
        found["m2"].trigger()
    places = {module["id"]: module["place"] for module in state.data}
    assert state.writes == writes and places["m2"] == "bottom" and model.duos(state.data) == {"m3": "m2"}
    assert "would lose its zone" in ctrl.tab("m1")._status.text()


def test_a_panel_out_of_the_dock_is_offered_only_the_other_stack(three):
    """Review of lot 3: a partner of the same stack changes its stack, which only the dock has. A panel in the panels
    window or in a panel of QGIS (``detached``) neither takes one nor is taken."""
    ctrl, state, dock = three
    for apart in ({"module_m2"}, {"module_m1"}):
        dock._fm_sections.detached = apart
        menu, found = offered(ctrl, "m1")
        assert list(found) == ["none", "m3", "new"], apart


def test_out_of_the_dock_role_and_placement_wait_for_the_panel_to_come_back(three):
    """Review of lot 3: « Role ▸ Explore » and « Placement ▸ Above FILTERING » change the stack of a panel of below,
    which brought it back from the panels window or from its panel of QGIS without a word."""
    ctrl, state, dock = three
    ctrl._follower.leads = lambda _host, _layer: None
    for module in state.data:  # figures only: « Explore » would put the panel above FILTERING
        module["rows"] = [row for row in module["rows"] if row["kind"] == "stat"]
    dock._fm_sections.detached = {"module_m1"}  # in a panel of QGIS: not in the panels window
    menu, sub, found = role_menu(ctrl, "m1")
    assert found["read"].isChecked() and not found["explore"].isEnabled()
    assert found["explore"].text() == found["explore"].toolTip() == "Explore: bring it back to the dock first"
    kept, place_sub, placed = placement_menu(ctrl, "m1")  # both menus kept: their entries go with them
    assert placed["alone"].isChecked() and not any(action.isEnabled() for action in placed.values())
    assert placed["above"].text() == placed["above"].toolTip() == "Above FILTERING: bring it back to the dock first"
    assert placed["alone"].text() == "Alone"  # where the panel is: checked, it keeps its name
    writes = state.writes
    found["explore"].trigger()
    placed["above"].trigger()
    assert state.writes == writes and model.explorers(state.data) == []
    dock._fm_sections.detached = set()  # back in the dock
    menu, sub, found = role_menu(ctrl, "m1")
    assert found["explore"].isEnabled()


def test_no_partner_is_chosen_while_a_panel_works_or_asks(three, monkeypatch):
    """Review of lot 3: « Opens with » answered during a pass or a question, and a partner of the same stack changed
    its stack under it. Its entries are greyed then, and ``set_mate`` refuses a partner that moves."""
    ctrl, state, dock = three
    ctrl._confirming = object()  # a panel asks before it filters
    try:
        menu, found = offered(ctrl, "m1")
        assert not any(action.isEnabled() for name, action in found.items() if name != "new")
        assert found["new"].isEnabled(), "a new panel moves none: it waits only for a pass, as its button"
        writes = state.writes
        with pytest.raises(model.ModuleError, match="Wait for filtering to finish"):
            ctrl.set_mate("m1", "m2")
        assert state.writes == writes and model.duos(state.data) == {}
    finally:
        ctrl._confirming = None


def test_choosing_one_makes_the_duo_and_shows_it_now(three):
    ctrl, state, dock = three
    menu, found = offered(ctrl, "m1")
    found["m3"].trigger()
    assert model.duos(state.data) == {"m3": "m1"}
    dock._fm_sections.pair.assert_called_once_with("module_m1")
    assert dock._fm_sections.set_duos.call_args.args == ({"module_m3": "module_m1"}, [])
    menu, found = offered(ctrl, "m3")
    assert found["m1"].isChecked() and not found["none"].isChecked()
    menu, taken = offered(ctrl, "m2")
    assert "now with" in taken["m3"].text() and not taken["m3"].isChecked()
    taken["m3"].trigger()
    assert model.duos(state.data) == {"m3": "m2"}
    menu, found = offered(ctrl, "m3")
    found["none"].trigger()
    assert model.duos(state.data) == {} and dock._fm_sections.pair.call_count == 2  # nothing to open


def test_a_panel_above_takes_the_place_of_exploring(three):
    """Asked on 17/12/2026: a custom panel above, in a duo with FILTERING; by « Placement ▸ Above FILTERING » since
    lot 3."""
    ctrl, state, dock = three
    menu, sub, found = placement_menu(ctrl, "m3")
    found["above"].trigger()
    assert model.explorers(state.data) == ["m3"] and model.duos(state.data) == {}
    assert dock._fm_sections.set_duos.call_args.args == ({}, ["module_m3"])
    dock._fm_sections.pair.assert_called_once_with("module_m3")
    menu, found = offered(ctrl, "m3")
    assert not found["none"].isChecked() and not any(action.isChecked() for action in found.values())
    found["m1"].trigger()
    assert model.explorers(state.data) == [] and model.duos(state.data) == {"m3": "m1"}


def test_one_entry_of_the_menu_puts_a_panel_above_filtering(three):
    """Asked on 20/12/2026: « faciliter duo avec filtering en bas ». One entry where « Opens with » took three
    gestures, and five for a panel of the lower stack, which is moved above first: « Placement ▸ Above FILTERING »
    since lot 3 of the proposal of 21/12/2026, in the place of « Open with FILTERING » and « Move to the top /
    bottom ». « Role ▸ » checks what the panel does; a panel that chooses explores already, its entry does nothing."""
    ctrl, state, dock = three
    followed = []
    ctrl._follower.leads = lambda key, layer: followed.append((key, layer))
    menu, sub, found = role_menu(ctrl, "m3")
    assert sub.title() == "Role" and sub.menuAction().objectName() == "action_panel_roles"
    assert [action.text() for action in sub.actions()] == [
        "Explore", "Filter: add a spatial filter and tick its layers", "Read: one of its widgets chooses features"]
    assert found["explore"].isChecked() and found["explore"].isEnabled(), "it chooses: it explores, alone"
    assert not found["filter"].isEnabled() and not found["read"].isEnabled()
    assert found["filter"].toolTip() == found["filter"].text()
    writes = state.writes
    found["explore"].trigger()
    assert state.writes == writes and model.explorers(state.data) == [], "the role it has: nothing moves"
    menu, sub, found = placement_menu(ctrl, "m3")
    found["above"].trigger()
    assert model.explorers(state.data) == ["m3"] and model.duos(state.data) == {}
    dock._fm_sections.pair.assert_called_once_with("module_m3")
    dock._fm_sections.halves_changed.assert_called()  # FILTERING takes its short form at once, not at the first choice
    writes = state.writes
    menu, sub, found = placement_menu(ctrl, "m3")  # the menu is kept: its entries go with it
    found["above"].trigger()
    assert state.writes == writes and dock._fm_sections.pair.call_count == 1, "there already: nothing written"
    menu, sub, below = placement_menu(ctrl, "m1")
    below["above"].trigger()
    places = {module["id"]: module["place"] for module in state.data}
    assert places["m1"] == "top" and sorted(model.explorers(state.data)) == ["m1", "m3"]
    # The layer its widgets read is the source of FILTERING before any choice: each of the two reads « L » only
    assert followed == [("module_m3", "L"), ("module_m1", "L")]
    ctrl._view.on = False  # a dock without its row of tabs: a panel linked to FILTERING filters by itself there
    menu, sub, found = placement_menu(ctrl, "m2")
    assert not found["above"].isEnabled()
    found["above"].trigger()
    assert "m2" not in model.explorers(state.data), "it explores where it is: nothing to put above"


def test_a_panel_that_only_reads_explores_above_filtering_and_reads_again_alone(three):
    ctrl, state, dock = three
    ctrl._follower.leads = lambda _host, _layer: None
    for module in state.data:  # figures only: the panels read
        module["rows"] = [row for row in module["rows"] if row["kind"] == "stat"]
    menu, sub, found = role_menu(ctrl, "m3")
    assert found["read"].isChecked() and found["explore"].isEnabled() and found["read"].isEnabled()
    found["explore"].trigger()
    assert model.explorers(state.data) == ["m3"]
    menu, sub, found = role_menu(ctrl, "m3")
    assert found["explore"].isChecked(), "the user put it above FILTERING: it explores"
    found["read"].trigger()
    assert model.explorers(state.data) == [] and model.duos(state.data) == {}
    assert next(module for module in state.data if module["id"] == "m3")["place"] == "top", "where it was"
    ctrl._view.on = False  # FILTERING cannot stand under it in this dock: said in the entry
    menu, sub, found = role_menu(ctrl, "m3")
    assert not found["explore"].isEnabled()
    assert found["explore"].text() == "Explore: FILTERING does not open under a panel in this dock"


def test_a_panel_of_below_is_put_above_filtering_in_one_step_or_not_at_all(three, monkeypatch):
    """Review of 20/12/2026: moved by one save and linked by another, a panel whose link was refused stayed above
    without FILTERING, and the entry answered while a panel worked. Refused as the chain is (``link``)."""
    ctrl, state, dock = three
    ctrl._follower.leads = lambda _host, _layer: None
    writes = state.writes
    ctrl.above_filtering("m1")
    places = {module["id"]: module["place"] for module in state.data}
    assert state.writes == writes + 1 and places["m1"] == "top" and model.explorers(state.data) == ["m1"]
    ctrl.above_filtering("m1")
    assert state.writes == writes + 1, "it is there already: nothing to write"
    with monkeypatch.context() as patch:
        patch.setattr(ctrl, "_zone_left", lambda *_args: ("Second", "Above"))
        with pytest.raises(model.ModuleError, match="would lose its zone"):
            ctrl.above_filtering("m2")
    ctrl._feedback = object()  # a pass under way
    try:
        menu, sub, found = role_menu(ctrl, "m2")
        assert not found["explore"].isEnabled() and found["explore"].isChecked()
        with pytest.raises(model.ModuleError):
            ctrl.above_filtering("m2")
    finally:
        ctrl._feedback = None
    places = {module["id"]: module["place"] for module in state.data}
    assert state.writes == writes + 1 and places["m2"] == "bottom" and model.explorers(state.data) == ["m1"]
    dock._fm_sections.shown["filtering"] = False  # FILTERING turned off: nothing to open with
    menu, sub, found = placement_menu(ctrl, "m2")
    assert not found["above"].isEnabled()
    found["above"].trigger()
    assert state.writes == writes + 1 and model.explorers(state.data) == ["m1"]


def _widget(ctrl, kinds, module_id, layer_id, row_id=""):
    """The panels with a widget more in ``module_id``, or its widget ``row_id`` read from another layer."""
    modules = ctrl.modules()
    tab = next(item for item in modules if item["id"] == module_id)
    row = kinds.get("stat").make(dict(id=row_id or model.new_row_id(tab), kind="stat", layer_id=layer_id,
                                      layer_name=layer_id, title="", field=""))
    return model.replaced_row(modules, row) if row_id else model.with_row(modules, module_id, row)


@pytest.fixture
def led(three):
    """m3 above FILTERING without a widget, and what leads: ``[(panel, layer)]``."""
    ctrl, state, dock = three
    kinds = importlib.import_module(PKG + ".core.modules.kinds")
    followed = []
    ctrl._follower.leads = lambda key, layer: followed.append((key, layer))
    ctrl.save([dict(module, rows=[]) if module["id"] == "m3" else module for module in model._copy(state.data)])
    ctrl.set_mate("m3", "filtering")
    assert followed == [], "no widget yet: no layer to take"
    return ctrl, state, dock, followed, lambda *args, write=True: (
        ctrl.save(_widget(ctrl, kinds, *args)) if write else _widget(ctrl, kinds, *args))


def test_filtering_takes_the_first_layer_a_panel_above_it_reads_and_keeps_its_source_after(led):
    """Review of 20/12/2026: each widget added above FILTERING, in a layout session too, took the source of
    FILTERING, and the active layer of QGIS with it, back to the layer of the panel. And the rule ran for
    ``save_widget`` only, which the form in place does not call (``ModuleEditors.commit`` saves the panels with one
    row more): it is one of ``save``, whoever writes the widget."""
    ctrl, state, dock, followed, added = led
    added("m3", "A")
    assert followed == [("module_m3", "A")], "its first widget: the layer it reads is the source"
    added("m3", "A")
    added("m3", "B")
    assert followed == [("module_m3", "A")], "a widget more leaves the source where the user has it"
    del followed[:]
    ctrl.save([dict(module, rows=[]) if module["id"] == "m2" else module for module in ctrl.modules()])
    added("m2", "A")
    assert followed == [], "the first widget of a panel that does not stand above FILTERING takes no source"
    # The rows of EXPLORING or of FILTERING being rearranged: another layer would rebuild them under the session
    ctrl._view.above = "module_m1"
    ctrl.source_follows("m1")
    assert followed == [("module_m1", "L")]
    dock._fm_layout_editor = SimpleNamespace(is_editing=lambda key: key == "filtering")
    try:
        ctrl.source_follows("m1")
    finally:
        del dock._fm_layout_editor
    assert followed == [("module_m1", "L")]


def test_the_tab_of_a_panel_clicked_above_filtering_leads_its_layer_at_once(led):
    """Asked on 20/12/2026 (« changing just the panel above, keeping FILTERING below »): with two panels above
    FILTERING, the tab of the other one clicked left FILTERING on the layer of the first until something was chosen.
    The view says the panel a click put above FILTERING (``DuoView.on_explorer``)."""
    ctrl, state, dock, followed, added = led
    ctrl._view.above = "module_m1"
    ctrl._explorer_chosen("module_m1")
    assert followed == [("module_m1", "L")]
    for other in ("module_m2", "exploring", "", None):  # not the panel that shows above FILTERING, or no panel
        ctrl._explorer_chosen(other)
    assert followed == [("module_m1", "L")]
    ctrl._closed = True
    try:
        ctrl._explorer_chosen("module_m1")
    finally:
        ctrl._closed = False
    assert followed == [("module_m1", "L")]


def test_the_layer_of_its_only_widget_changed_leads_too(led):
    """Review of 20/12/2026: the form in place saves a widget on the layer the dock shows, then on the one the user
    picks: FILTERING kept the first as its source, under a panel that reads the second alone."""
    ctrl, state, dock, followed, added = led
    added("m3", "A")
    row_id = next(module for module in state.data if module["id"] == "m3")["rows"][0]["id"]
    added("m3", "B", row_id)
    assert followed == [("module_m3", "A"), ("module_m3", "B")]
    added("m3", "B", row_id)
    assert len(followed) == 2, "the same layer: nothing moves"


def test_only_the_panel_that_shows_above_filtering_leads_and_never_what_undo_brings_back(led):
    """Review of 20/12/2026: a panel filled while closed (by the agent), or in a dock without its row of tabs, moved
    the active layer of QGIS under the hands of the user; Undo of a session that brought its first widget back led
    a second time."""
    ctrl, state, dock, followed, added = led
    ctrl._view.above = ""  # FILTERING folded, another section over the panel, or the panel out of the dock
    added("m3", "A")
    assert followed == []
    ctrl.save([dict(module, rows=[]) if module["id"] == "m3" else module for module in ctrl.modules()])
    ctrl._view.above = "module_m3"
    previous = {module["id"]: module for module in ctrl.modules()}
    added("m3", "A")
    assert followed == [("module_m3", "A")], "written by the user, under the panel that shows: it leads"
    written = ctrl.modules()
    dock._fm_layout_editor = SimpleNamespace(restoring=True)  # Undo, Redo or Discard writes the panels of before
    try:
        ctrl._lead_first(previous, written)
    finally:
        del dock._fm_layout_editor
    assert len(followed) == 1, "the same rows, brought back: nothing was added"
    ctrl._lead_first(previous, written)
    assert followed == [("module_m3", "A")] * 2, "the same rows, written by the user"
    ctrl._view = None  # the classic dock: a panel linked to FILTERING filters by itself
    ctrl._lead_first(previous, written)
    assert len(followed) == 2


def test_a_panel_linked_to_filtering_by_a_plain_save_leads_when_it_shows(three):
    """The chain of the splitter and the agent write the link without opening anything (``link``, ``set_module``):
    FILTERING kept the layer that happened to be active (review of 20/12/2026)."""
    ctrl, state, dock = three
    followed = []
    ctrl._follower.leads = lambda key, layer: followed.append((key, layer))
    ctrl._view.above = "module_m3"  # it shows over FILTERING already: the chain closes on the two
    assert ctrl.link("module_m3", "filtering") is True
    assert followed == [("module_m3", "L")]
    ctrl.save(ctrl.modules())
    assert followed == [("module_m3", "L")], "linked already: a save more leads nothing"


def test_a_panel_that_went_meanwhile_is_not_paired(three):
    ctrl, state, dock = three
    menu, found = offered(ctrl, "m1")
    ctrl.delete("m3")
    found["m3"].trigger()
    assert model.duos(state.data) == {} and "m3" in ctrl.tab("m1").status()[0]


def test_moving_one_of_the_two_ends_the_duo(three):
    ctrl, state, dock = three
    ctrl.set_mate("m1", "m3")
    ctrl.move("m3", "bottom")
    assert all("duo" not in module for module in state.data)


def test_a_new_panel_made_for_another_goes_in_the_other_stack(three):
    ctrl, state, dock = three
    editor = ctrl.edit_module(mate="m1")
    assert editor.findChild(QtWidgets.QLabel, "label_module_mate").text() == model._copy(state.data)[0]["title"]
    editor.title.setText("Mate")
    described = editor.description()
    assert (described["place"], described["mate"]) == ("top", "m1")
    editor.close()
    described["widget"], described["source_id"] = None, "m1"
    made = ctrl.create(**described)
    assert model.duos(state.data) == {made: "m1"}
    plain = ctrl.edit_module()  # the mate asked once is not the one of the next dialog
    assert plain.description().get("mate") in (None, "filtering")
    plain.source.setCurrentIndex(plain.source.findData("__rows__"))
    assert "mate" not in plain.description()


def test_a_dock_without_filtering_makes_a_panel_of_groups_below_as_before(three):
    """Review of 20/12/2026: with FILTERING turned off, « Groups » made a panel above, linked to a section that
    does not show."""
    ctrl, state, dock = three
    dialog = ctrl.edit_module()
    dialog.source.setCurrentIndex(dialog.source.findData("__groups__"))
    assert (dialog.description()["place"], dialog.description().get("mate")) == ("top", "filtering")
    dialog.close()
    dock._fm_sections.shown["filtering"] = False
    dialog = ctrl.edit_module()
    dialog.source.setCurrentIndex(dialog.source.findData("__groups__"))
    described = dialog.description()
    assert described["place"] == "bottom" and "mate" not in described and dialog.where.text() == "At the bottom."
    dialog.close()


def test_a_panel_made_with_filtering_shows_with_it_at_once(three):
    """Review of 20/12/2026: made by the dialog, the panel opened above FILTERING left in its long form until the
    first choice; the entry of the menu gave the short one at once."""
    ctrl, state, dock = three
    followed = []
    ctrl._follower.leads = lambda key, layer: followed.append((key, layer))
    dock._fm_sections.halves_changed.reset_mock()
    made = ctrl.create("Types", source_id="m3", place="top", mate="filtering")
    assert made in model.explorers(state.data)
    dock._fm_sections.pair.assert_called_with("module_" + made)
    dock._fm_sections.halves_changed.assert_called()
    assert followed == [("module_" + made, "L")]


def test_the_bar_of_a_session_offers_it_too(layout_editor):  # noqa: F811
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    menu = editor.panel_menu()
    mates = menu.findChild(QtWidgets.QMenu, "menu_layout_panel_mates")
    assert [action.objectName() for action in mates.actions() if action.objectName()] == [
        "action_panel_mate_none", "action_panel_mate_new"]


# --- more panels than room --------------------------------------------------------------------------------------------

@pytest.fixture
def rail(host):  # noqa: F811
    registry = importlib.import_module(PKG + ".ui.layout.section_registry")
    rails = importlib.import_module(PKG + ".ui.widgets.section_rail")
    keys = [f"module_m{number}" for number in range(50, 70)]
    for key in keys:
        registry.REGISTRY.add(registry.Section(key, f"Panel {key[7:]}", "zoom.png", "bottom", custom=True))
    holder = QtWidgets.QWidget()
    row = QtWidgets.QVBoxLayout(holder)
    made = rails.make_rail(holder, icons=None)
    row.addWidget(made)
    made.set_sections(["filtering", "exporting"] + keys)
    made.add_action("+", "Create")
    holder.resize(320, 80)
    holder.show()
    QTest.qWait(30)
    yield made, keys, holder
    holder.close()
    for key in keys:
        registry.REGISTRY.remove(key)


def test_the_chips_without_room_are_named_in_a_menu(rail):
    made, keys, holder = rail
    over = made.overflow()
    assert over and over == keys[-len(over):] and holder.width() == 320  # not widened for its panels
    assert all(made.chip(key).isHidden() for key in over) and not made.chip("exporting").isHidden()
    more = made.findChild(QtWidgets.QPushButton, "pushButton_rail_more")
    assert not more.isHidden() and more.geometry().right() <= made.width()
    menu, chosen = made.more_menu(), Mock()
    made.chosen.connect(chosen)
    assert [action.text() for action in menu.actions()] == ["Panel " + key[7:] for key in over]
    menu.actions()[-1].trigger()
    chosen.assert_called_once_with(over[-1])


def test_the_open_panel_has_its_chip_wherever_it_stands(rail):
    made, keys, holder = rail
    made.set_current(keys[-1])
    assert keys[-1] not in made.overflow() and not made.chip(keys[-1]).isHidden()
    made.set_current("filtering")
    assert keys[-1] in made.overflow()


def test_a_wide_rail_shows_every_chip_and_no_button(rail):
    made, keys, holder = rail
    holder.resize(2400, 80)
    QTest.qWait(30)
    assert made.overflow() == [] and made.findChild(QtWidgets.QPushButton, "pushButton_rail_more").isHidden()
    holder.resize(320, 80)
    QTest.qWait(30)
    assert made.overflow()


def test_a_chip_dropped_at_the_end_lands_after_the_last_one_in_view(rail):
    made, keys, holder = rail
    holder.resize(700, 80)
    QTest.qWait(30)
    last = [key for key in made.shown_sections() if key not in made.overflow()][-1]
    assert made.drop(keys[0], 5000, source=made)
    order = made.sections()
    assert order.index(keys[0]) == order.index(last) + 1 < len(order) - 1


# --- the chain of the splitter links the two panels that show (asked on 18/12/2026) ----------------------------------

def test_the_chain_makes_a_duo_of_the_two_panels_that_show(three):
    ctrl, state, dock = three
    assert ctrl.link("module_m3", "module_m1") is True
    assert model.duos(state.data) == {"m3": "m1"}
    assert dock._fm_sections.set_duos.call_args.args == ({"module_m3": "module_m1"}, [])
    dock._fm_sections.pair.assert_not_called()  # they show already: nothing opens, nothing folds
    assert ctrl.link("module_m3", "module_m2") is True  # each leaves the duo it was in
    assert model.duos(state.data) == {"m3": "m2"}


def test_the_chain_puts_a_panel_in_the_place_of_exploring(three):
    ctrl, state, dock = three
    ctrl.set_mate("m3", "m1")
    assert ctrl.link("module_m3", "filtering") is True
    assert model.explorers(state.data) == ["m3"] and model.duos(state.data) == {}


def test_a_duo_already_made_is_not_written_again(three, monkeypatch):
    ctrl, state, dock = three
    ctrl.set_mate("m3", "m1")
    monkeypatch.setattr(ctrl, "save", Mock(side_effect=AssertionError("written again")))
    assert ctrl.link("module_m3", "module_m1") is True
    ctrl.save.assert_not_called()


def test_a_duo_the_project_cannot_write_is_said_in_the_panel_above(three, monkeypatch):
    ctrl, state, dock = three
    monkeypatch.setattr(ctrl, "save", Mock(side_effect=model.ModuleError("Wait for the panel.")))
    assert ctrl.link("module_m3", "module_m1") is False
    assert ctrl.tab("m3").status() == ("Wait for the panel.", True) and model.duos(state.data) == {}


def test_nothing_is_linked_while_a_panel_works(three, monkeypatch):
    ctrl, state, dock = three
    monkeypatch.setattr(ctrl, "working", lambda: True)
    assert ctrl.link("module_m3", "module_m1") is False
    assert model.duos(state.data) == {} and ctrl.tab("m3").status()[1] is True


def test_a_link_that_would_take_the_zone_of_a_panel_is_refused(three, monkeypatch):
    """Found by the review of 18/12/2026: ``settled`` takes out the zone no widget of its duo reads any more, and
    nothing brings it back. By a click on the chain it would go unseen."""
    ctrl, state, dock = three
    kinds = importlib.import_module(PKG + ".core.modules.kinds")
    reads = dict(kinds.get("range").make(dict(id="m3.w9", kind="range", layer_id="R", layer_name="Heights", title="",
                                              field="@1"), field="@1", minimum=0, maximum=18))
    zone = kinds.get("map_zone").make(dict(id="m1.w9", kind="map_zone", layer_id="R", layer_name="Heights", field="@",
                                           title="Zone"), wkt="Polygon ((0 0, 9 0, 9 9, 0 0))", area=40.0)
    modules = [dict(module, rows=[zone], duo="m3") if module["id"] == "m1"
               else dict(module, rows=[reads]) if module["id"] == "m3" else dict(module, rows=[])
               for module in model._copy(state.data)]
    assert model.settled(modules)[0]["rows"] == [zone]  # kept: the panel it opens with reads its raster
    monkeypatch.setattr(ctrl, "modules", lambda: model._copy(modules))
    saved = Mock()
    monkeypatch.setattr(ctrl, "save", saved)
    assert ctrl.link("module_m3", "module_m2") is False
    saved.assert_not_called()
    said, error = ctrl.tab("m3").status()
    assert error and "Not linked" in said and "would lose its zone" in said
    assert ctrl._zone_left(modules, model.with_duo(modules, "m3", "m1")) is None  # the duo it has: nothing goes
    assert ctrl.link("module_m3", "module_m1") is True  # and nothing to write


def test_no_gesture_takes_the_zone_a_panel_keeps_for_its_duo(three, monkeypatch):
    """Audit of 21/12/2026: the chain refused it (``link``), « Move to the top / bottom », « Opens with » and « New
    panel below… » did not. The zone went without a word, and no Undo brought it back."""
    ctrl, state, dock = three
    kinds = importlib.import_module(PKG + ".core.modules.kinds")
    reads = dict(kinds.get("range").make(dict(id="m3.w9", kind="range", layer_id="R", layer_name="Heights", title="",
                                              field="@1"), field="@1", minimum=0, maximum=18))
    zone = kinds.get("map_zone").make(dict(id="m1.w9", kind="map_zone", layer_id="R", layer_name="Heights", field="@",
                                           title="Zone"), wkt="Polygon ((0 0, 9 0, 9 9, 0 0))", area=40.0)
    modules = [dict(module, rows=[zone], duo="m3") if module["id"] == "m1"
               else dict(module, rows=[reads]) if module["id"] == "m3" else dict(module, rows=[])
               for module in model._copy(state.data)]
    assert model.settled(modules)[0]["rows"] == [zone]  # kept: the panel it opens with reads its raster
    monkeypatch.setattr(ctrl, "modules", lambda: model._copy(modules))
    saved = Mock()
    monkeypatch.setattr(ctrl, "save", saved)
    ended = Mock()
    monkeypatch.setattr(dock, "_fm_layout_editor", SimpleNamespace(links_change=ended, editing=False), raising=False)
    moves = (lambda: ctrl.move("m3", "bottom"), lambda: ctrl.move("m1", "top"))
    links = (lambda: ctrl.set_mate("m3", "m2"), lambda: ctrl.set_mate("m3"), lambda: ctrl.set_mate("m1"),
             lambda: ctrl.create("New", place="bottom", allow_empty=True, mate="m3"))
    for gestures, said in ((moves, "Not moved: “Zones” would lose its zone, which “Above & on top” reads."),
                           (links, "Not linked: “Zones” would lose its zone, which “Above & on top” reads.")):
        for rank, gesture in enumerate(gestures):
            with pytest.raises(model.ModuleError) as refused:
                gesture()
            assert str(refused.value) == said, (rank, str(refused.value))
    saved.assert_not_called()
    ended.assert_not_called()  # refused before the session of the duo ends for it
    ctrl.move("m2", "top")  # a panel that keeps no zone and reads none moves as before
    ctrl.set_mate("m3", "m1")  # the duo it has: nothing goes
    assert saved.call_count == 2
