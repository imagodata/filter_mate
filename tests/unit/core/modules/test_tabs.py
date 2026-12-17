"""One tab for each duo of panels (core/modules/tabs.py)."""
from core.modules import tabs
from core.modules.tabs import Tab

TOP = ["agent", "exploring", "module_m1", "module_m4"]
BOTTOM = ["filtering", "exporting", "configuration", "module_m2", "module_m3"]
MATES = {"module_m1": "module_m2", "module_m2": "module_m1"}
CUSTOM = {"module_m1", "module_m2", "module_m3", "module_m4"}
NATIVE = Tab("exploring", "exploring", "filtering")


def listed(top=TOP, bottom=BOTTOM):
    return tabs.tabs(top, bottom, MATES, CUSTOM)


def test_the_duo_of_filtermate_comes_first_then_one_tab_for_each_duo_and_each_panel_alone():
    assert listed() == [NATIVE, Tab("module_m1", "module_m1", "module_m2"), Tab("module_m4", "module_m4", ""),
                        Tab("module_m3", "", "module_m3")]


def test_agent_exporting_and_configuration_are_no_duo():
    assert not {"agent", "exporting", "configuration"} & {tab.key for tab in listed()}


def test_a_half_out_of_the_dock_leaves_the_other_its_tab():
    assert listed(top=["agent", "module_m1"])[0] == Tab("filtering", "", "filtering")
    assert listed(bottom=["exporting"])[0] == Tab("exploring", "exploring", "")
    assert Tab("module_m2", "", "module_m2") in listed(top=["exploring"])
    assert Tab("module_m1", "module_m1", "") in listed(bottom=["filtering"])


def test_the_tab_open_is_the_one_that_holds_what_the_stacks_show():
    all_tabs = listed()
    assert tabs.current(all_tabs, "exploring", "filtering") == NATIVE
    assert tabs.current(all_tabs, None, "module_m2").key == "module_m1"
    assert tabs.current(all_tabs, "exploring", "module_m3", last="module_m3").key == "module_m3"
    assert tabs.current(all_tabs, "exploring", "module_m3").key == "exploring"
    assert tabs.current(all_tabs, "agent", None) is None


def test_the_folded_half_of_the_tab_keeps_its_header():
    duo = Tab("module_m1", "module_m1", "module_m2")
    assert tabs.halves(duo, "module_m1", None) == ("module_m1", "module_m2")
    assert tabs.halves(duo, None, "module_m2") == ("module_m1", "module_m2")
    assert tabs.halves(Tab("module_m3", "", "module_m3"), None, "module_m3") == ("", "module_m3")


def test_nothing_comes_back_beside_agent_exporting_and_configuration():
    assert tabs.halves(None, "agent", None) == ("agent", "")
    assert tabs.halves(NATIVE, "agent", "module_m2") == ("agent", "module_m2")
    assert tabs.halves(NATIVE, None, "exporting") == ("", "exporting")


def test_a_tab_moved_keeps_the_halves_of_the_duos_together():
    assert tabs.moved(listed(), "module_m4", 0) == ["module_m4", "module_m1", "module_m2", "module_m3"]
    assert tabs.moved(listed(), "module_m1", 9) == ["module_m4", "module_m1", "module_m3", "module_m2"]
    assert tabs.moved(listed(), "exploring", 1) == []


def test_a_duo_has_the_name_of_its_upper_panel_and_says_what_it_opens():
    titles = {"module_m1": "Places", "module_m2": "Quality", "module_m3": "Ages", "exploring": "EXPLORING",
              "filtering": "FILTERING"}
    named = tabs.labels(listed(), titles, "Explore + filter")
    assert named["exploring"] == ("Explore + filter", "EXPLORING + FILTERING")
    assert named["module_m1"] == ("Places", "Places + Quality")
    assert named["module_m3"] == ("Ages", "Ages")
    assert tabs.labels(listed(bottom=[]), titles, "Explore + filter")["exploring"][0] == "EXPLORING"


def test_chosen_separately_each_half_has_a_tab_for_each_of_its_panels():
    above, below = tabs.apart(TOP, BOTTOM, CUSTOM)
    assert above == [Tab("exploring", "exploring", ""), Tab("module_m1", "module_m1", ""),
                     Tab("module_m4", "module_m4", "")]
    assert below == [Tab("filtering", "", "filtering"), Tab("module_m2", "", "module_m2"),
                     Tab("module_m3", "", "module_m3")]
    assert tabs.apart(["module_m1", "exploring"], ["exporting"], CUSTOM) == (above[:2], [])


def test_a_tab_moved_in_its_half_leaves_the_other_half():
    above, below = tabs.apart(TOP, BOTTOM, CUSTOM)
    assert tabs.moved(above, "module_m4", 0) == ["module_m4", "module_m1"]
    assert tabs.moved(below, "module_m2", 1) == ["module_m3", "module_m2"]


def test_a_panel_in_the_place_of_exploring_has_a_tab_that_opens_filtering():
    found = tabs.tabs(TOP, BOTTOM, MATES, CUSTOM, explorers=["module_m4"])
    assert found == [NATIVE, Tab("module_m1", "module_m1", "module_m2"), Tab("module_m4", "module_m4", "filtering"),
                     Tab("module_m3", "", "module_m3")]
    assert tabs.current(found, "module_m4", "filtering", last="exploring").key == "module_m4"
    assert tabs.current(found, "exploring", "filtering", last="module_m4") == NATIVE
    assert tabs.moved(found, "module_m4", 0) == ["module_m4", "module_m1", "module_m2", "module_m3"]
    named = tabs.labels(found, {"module_m4": "Types", "filtering": "FILTERING"}, "Explore + filter")
    assert named["module_m4"] == ("Types", "Types + FILTERING")
    folded = tabs.tabs(TOP, ["exporting"], MATES, CUSTOM, explorers=["module_m4"])
    assert Tab("module_m4", "module_m4", "") in folded, "FILTERING is in a panel of its own"
