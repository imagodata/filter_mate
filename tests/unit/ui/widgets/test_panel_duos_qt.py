"""Two panels that open together: how they are chosen, created and kept (the two stacks of the dock are checked in a
real QGIS, tests/qgis_headless/check_panel_duos.py); and the rail with more panels than room."""
import importlib
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    BINDING, PKG, QtWidgets, host, layout_editor, model, real_qt,
)

pytestmark = pytest.mark.unit
QTest = importlib.import_module(BINDING + ".QtTest").QTest


@pytest.fixture
def three(host):  # noqa: F811
    """m1 and m2 below, m3 above."""
    ctrl, state, project, dock, driver = host
    ctrl.create("Second", source_id="m1")
    ctrl.create("Above & on top", source_id="m1", place="top")
    dock._fm_sections.pair = Mock()
    dock._fm_sections.set_duos = Mock()
    return ctrl, state, dock


def offered(ctrl, module_id):
    menu = QtWidgets.QMenu()
    ctrl.fill_mates(menu, module_id)
    return menu, {action.objectName()[len("action_panel_mate_"):]: action for action in menu.actions()
                  if action.objectName()}


def test_a_panel_is_offered_the_panels_of_the_other_stack(three):
    ctrl, state, dock = three
    menu, found = offered(ctrl, "m1")
    assert list(found) == ["none", "m3", "new"] and found["none"].isChecked() and not found["m3"].isChecked()
    assert found["m3"].text() == "Above && on top" and "above" in found["new"].text()
    menu, found = offered(ctrl, "m3")
    assert list(found) == ["none", "filtering", "m1", "m2", "new"] and "below" in found["new"].text()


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
    """Asked on 17/12/2026: a custom panel above, in a duo with FILTERING."""
    ctrl, state, dock = three
    menu, found = offered(ctrl, "m3")
    found["filtering"].trigger()
    assert model.explorers(state.data) == ["m3"] and model.duos(state.data) == {}
    assert dock._fm_sections.set_duos.call_args.args == ({}, ["module_m3"])
    dock._fm_sections.pair.assert_called_once_with("module_m3")
    menu, found = offered(ctrl, "m3")
    assert found["filtering"].isChecked() and not found["none"].isChecked()
    found["m1"].trigger()
    assert model.explorers(state.data) == [] and model.duos(state.data) == {"m3": "m1"}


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
    assert "mate" not in ctrl.edit_module().description()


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
