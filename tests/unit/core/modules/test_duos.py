"""The panels that open together: the link kept in the project, and what the two stacks of the dock show with it."""
import json

import pytest

from core.modules import duos, model

pytestmark = pytest.mark.unit


def panels(*places):
    """m1, m2… in these stacks."""
    made = []
    for number, place in enumerate(places, 1):
        made = model.with_module(made, model.make_module(made, f"P{number}", place))
    return made


def kept(modules):
    return model.parse(model.dumps(modules))[0]


# --- the link ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("first, second", [("m1", "m2"), ("m2", "m1")])
def test_a_duo_reads_the_same_from_its_two_panels_and_travels_with_the_project(first, second):
    modules = kept(model.with_duo(panels("top", "bottom"), first, second))
    assert model.duos(modules) == {"m1": "m2"}
    assert (model.mate(modules, "m1"), model.mate(modules, "m2")) == ("m2", "m1")
    assert [module.get("duo") for module in modules] == [None, "m1"]  # on the lower panel alone


def test_panels_without_a_duo_are_written_as_before():
    modules = panels("top", "bottom")
    assert "duo" not in model.dumps(modules) and model.duos(modules) == {} and model.mate(modules, "m1") == ""
    assert model.dumps(model.with_duo(model.with_duo(modules, "m1", "m2"), "m2")) == model.dumps(modules)


def test_a_panel_is_in_one_duo_at_a_time():
    modules = model.with_duo(panels("top", "bottom", "bottom", "top"), "m1", "m2")
    modules = model.with_duo(modules, "m4", "m3")
    assert model.duos(modules) == {"m1": "m2", "m4": "m3"}
    modules = model.with_duo(modules, "m1", "m3")  # each leaves the panel it opened with
    assert model.duos(modules) == {"m1": "m3"}


def test_two_panels_of_the_same_stack_make_no_duo():
    with pytest.raises(model.ModuleError, match="upper stack"):
        model.with_duo(panels("bottom", "bottom"), "m1", "m2")
    with pytest.raises(model.ModuleError, match="m9"):
        model.with_duo(panels("top"), "m1", "m9")


def test_a_panel_moved_or_deleted_leaves_its_duo_for_good():
    modules = model.with_duo(panels("top", "bottom"), "m1", "m2")
    moved = model.changed_module(modules, "m1", place="bottom")
    assert model.duos(model.changed_module(moved, "m1", place="top")) == {}
    left = model.without_module(modules, "m1")
    again = model.with_module(left, model.make_module(left, "Another", "top"))
    assert again[-1]["id"] == "m1" and model.duos(again) == {}  # it has the id of the panel that went


def test_renaming_or_ordering_keeps_the_duo():
    modules = model.with_duo(panels("top", "bottom", "bottom"), "m1", "m2")
    modules = model.changed_module(modules, "m2", title="Other", icon="zip.png", auto=True, position=0)
    assert model.duos(modules) == {"m1": "m2"}


def test_a_copy_is_another_panel_without_the_duo():
    modules = model.with_duo(panels("top", "bottom"), "m1", "m2")
    assert "duo" not in model.copy_module(modules, "m2", "Copy")


@pytest.mark.parametrize("value", [3, "", "m0", "agent", ["m1"], "m2", "m7", None])
def test_a_damaged_link_is_no_duo_and_the_panel_stays(value):
    entry = json.loads(model.dumps(panels("top", "bottom")))
    entry["modules"][1]["duo"] = value
    modules = model.parse(json.dumps(entry))[0]
    assert len(modules) == 2 and model.duos(modules) == {}
    assert "duo" not in model.dumps(model.settled(modules))


def test_the_first_of_two_panels_that_claim_the_same_one_has_it():
    entry = json.loads(model.dumps(panels("top", "bottom", "bottom")))
    for module in entry["modules"][1:]:
        module["duo"] = "m1"
    modules = model.parse(json.dumps(entry))[0]
    assert model.duos(modules) == {"m1": "m2"} and model.duos(model.settled(modules)) == {"m1": "m2"}
    assert "duo" not in model.settled(modules)[2]


def test_a_panel_above_opens_with_filtering_in_the_place_of_exploring():
    modules = kept(model.with_duo(panels("top", "bottom", "top"), "m1", duos.FILTERING))
    assert model.explorers(modules) == ["m1"] and model.duos(modules) == {} and model.mate(modules, "m1") == ""
    assert model.explorers(model.settled(modules)) == ["m1"]
    paired = model.with_duo(modules, "m1", "m2")
    assert model.explorers(paired) == [] and model.duos(paired) == {"m1": "m2"}
    back = model.with_duo(paired, "m1", duos.FILTERING)
    assert model.explorers(back) == ["m1"] and model.duos(back) == {}, "each choice replaces the one before"
    assert model.explorers(model.with_duo(back, "m1")) == []
    assert model.explorers(model.changed_module(modules, "m1", title="Other")) == ["m1"]


def test_only_a_panel_above_stands_in_the_place_of_exploring():
    with pytest.raises(model.ModuleError, match="upper stack"):
        model.with_duo(panels("bottom"), "m1", duos.FILTERING)
    modules = model.with_duo(panels("top"), "m1", duos.FILTERING)
    moved = model.changed_module(modules, "m1", place="bottom")
    assert model.explorers(moved) == [] and model.explorers(model.changed_module(moved, "m1", place="top")) == []
    entry = json.loads(model.dumps(panels("bottom")))
    entry["modules"][0]["duo"] = duos.FILTERING
    assert "duo" not in model.dumps(model.parse(json.dumps(entry))[0])


def test_a_project_holds_as_many_panels_as_wanted():
    modules = panels(*["top", "bottom"] * 20)
    assert len(kept(modules)) == 40


# --- what the other stack shows ---------------------------------------------------------------------------------------

BELOW = ("filtering", "exporting", "configuration", "module_m2", "module_m4")
ABOVE = ("agent", "exploring", "module_m1", "module_m3")
CUSTOM = {name for name in ABOVE + BELOW if name.startswith("module_")}
MATES = duos.both_ways({"module_m1": "module_m2"})


def beside(key, shown, without=()):
    other = BELOW if key in ABOVE else ABOVE
    return duos.beside(key, shown, MATES, CUSTOM, [name for name in other if name not in without])


def test_exploring_and_filtering_open_together():
    for shown in (None, "agent", "module_m1", "module_m3"):
        assert beside("filtering", shown) == "exploring"
    for shown in (None, "module_m2", "module_m4"):
        assert beside("exploring", shown) == "filtering"
    for shown in ("exporting", "configuration", "filtering"):
        assert beside("exploring", shown) == duos.KEEP


def test_filtering_turned_off_or_in_its_own_panel_is_not_asked_for():
    assert beside("exploring", "module_m2", without=("filtering",)) == duos.KEEP
    assert beside("filtering", "agent", without=("exploring",)) == duos.KEEP


@pytest.mark.parametrize("key, mate, shown", [
    ("module_m1", "module_m2", "filtering"), ("module_m1", "module_m2", None), ("module_m1", "module_m2", "module_m4"),
    ("module_m2", "module_m1", "exploring"), ("module_m2", "module_m1", "agent")])
def test_a_panel_opens_with_the_one_it_makes_a_duo_with(key, mate, shown):
    assert beside(key, shown) == mate


def test_a_panel_alone_does_without_exploring_or_filtering():
    assert beside("module_m4", "exploring") is None and beside("module_m3", "filtering") is None
    # its mate elsewhere (in a panel of QGIS): still no EXPLORING beside it
    assert beside("module_m2", "exploring", without=("module_m1",)) is None


def test_a_panel_alone_leaves_the_other_sections_where_they_are():
    for shown in (None, "agent", "module_m1", "module_m3"):
        assert beside("module_m4", shown) == duos.KEEP
    for shown in (None, "exporting", "configuration", "module_m2"):
        assert beside("module_m3", shown) == duos.KEEP


def test_filtering_stays_below_the_panel_in_the_place_of_exploring():
    def asked(key, shown, present=ABOVE + BELOW):
        return duos.beside(key, shown, MATES, CUSTOM, present, explorers=["module_m3"])
    for shown in (None, "exporting", "module_m2"):
        assert asked("module_m3", shown) == "filtering"
    assert asked("filtering", "module_m3") == duos.KEEP, "EXPLORING does not take its place"
    assert asked("filtering", "module_m1") == "exploring" and asked("exploring", "filtering") == duos.KEEP
    assert asked("module_m3", "filtering", present=("exporting",)) is None, "FILTERING turned off: the panel is alone"


def test_exporting_and_configuration_have_exploring_above_when_nothing_is():
    for key in ("exporting", "configuration"):
        assert beside(key, None) == "exploring" and beside(key, "agent") == duos.KEEP
        assert beside(key, "module_m1") == duos.KEEP
    assert beside("agent", None) == duos.KEEP


# --- one history for the two panels -----------------------------------------------------------------------------------

def test_undo_takes_the_newest_step_and_the_one_the_same_click_made():
    together = [{"m1": 4, "m2": 5}]
    assert duos.undone({"m1": 4, "m2": 5}, together) == ["m2", "m1"]  # the last one applied first
    assert duos.undone({"m1": 4, "m2": 6}, together) == ["m2"]  # a step made alone since
    assert duos.undone({"m1": 7, "m2": 5}, together) == ["m1"]
    assert duos.undone({"m2": 5}, together) == ["m2"] and duos.undone({}, together) == []


def test_redo_takes_the_first_step_undone_unless_another_was_made_since():
    together = [{"m1": 4, "m2": 5}]
    assert duos.redone({"m1": 4, "m2": 5}, {}, together) == ["m1", "m2"]  # in the order they were made
    assert duos.redone({"m1": 4, "m2": 5}, {"m1": 3}, together) == ["m1", "m2"]
    assert duos.redone({"m1": 4}, {"m2": 6}, together) == []  # the map is no longer the one it changed
    assert duos.redone({"m1": 8, "m2": 5}, {}, []) == ["m2"]


def test_the_steps_of_one_click_count_once():
    together = [{"m1": 4, "m2": 5}, {"m1": 7, "m2": 8}]
    assert duos.clicks({"m1": [4, 7], "m2": [5, 6, 8]}, together, False) == 3
    assert duos.clicks({"m1": [7, 4], "m2": [8, 5]}, together, True) == 2
    assert duos.clicks({"m1": [7, 4], "m2": []}, together, True, newest=6) == 0  # 4 was undone before 6 was made,
    assert duos.redone({"m1": 4}, {"m2": 6}, together) == []  # and Redo takes the operations in their order only
    assert duos.clicks({"m1": [7], "m2": []}, together, True, newest=6) == 1
    assert duos.clicks({}, together, False) == 0
