"""The role of a panel, read in its widgets, and what the dock makes of ``place`` and ``duo`` with it."""
import pytest

from core.modules import duos, model, roles

pytestmark = pytest.mark.unit

TARGETS = [{"layer_id": "roads", "layer_name": "Roads", "centroid": False}]


def row(kind, **more):
    return {"id": "w", "kind": kind, "layer_id": "places", "layer_name": "Places", **more}


def panel(*rows, place="top", duo=None, name="m1"):
    made = {"id": name, "title": name, "place": place, "rows": [dict(item, id=f"{name}.w{number}")
                                                              for number, item in enumerate(rows, 1)]}
    return dict(made, duo=duo) if duo else made


# --- the table of the roles: one test for each of its rules -----------------------------------------------------------

@pytest.mark.parametrize("kind", ["pick", "values", "range", "period", "chart"])
def test_a_panel_with_a_widget_that_chooses_explores(kind):
    assert roles.role(panel(row("stat"), row(kind))) == roles.EXPLORE


def test_a_spatial_filter_with_no_layer_ticked_only_chooses():
    module = panel(row("spatial", targets=[]))
    assert roles.role(module) == roles.EXPLORE and not roles.filters(module) and roles.chooses(module)


@pytest.mark.parametrize("kind", ["spatial", "cross"])
def test_a_panel_with_a_spatial_filter_whose_layers_are_ticked_filters(kind):
    module = panel(row(kind, targets=TARGETS))
    assert roles.role(module) == roles.FILTER and roles.filters(module) and not roles.chooses(module)


def test_a_spatial_filter_turned_off_still_makes_a_panel_that_filters():
    # Its button of the margin turns it on and off: the panel does not change its place at each click
    assert roles.role(panel(row("spatial", targets=TARGETS, on=False))) == roles.FILTER


@pytest.mark.parametrize("kinds", [("stat",), ("summary", "stat"), ("results",), ("record", "stat"),
                                   ("zone_values",), ("cloud_cut",), ("clicked_object", "objects_alike"), ()])
def test_a_panel_that_only_shows_reads(kinds):
    module = panel(*(row(kind) for kind in kinds), place="bottom")
    assert roles.role(module) == roles.READ and not roles.chooses(module) and not roles.filters(module)


def test_what_was_chosen_on_the_map_with_the_margin_is_no_widget_that_chooses():
    assert roles.role(panel(row("stat"), row("map_choice"), row("map_zone"), place="bottom")) == roles.READ


def test_a_panel_that_chooses_and_filters_filters_and_still_chooses():
    module = panel(row("pick"), row("spatial", targets=TARGETS))
    assert roles.role(module) == roles.FILTER and roles.chooses(module) and roles.filters(module)


def test_a_panel_the_user_put_above_filtering_explores_whatever_it_holds():
    assert roles.role(panel(row("stat"), duo=duos.FILTERING)) == roles.EXPLORE
    assert roles.role(panel(row("stat"), place="bottom", duo=duos.FILTERING)) == roles.READ  # no such link below
    assert roles.role(panel(row("stat"), place="bottom", duo="m2")) == roles.READ  # a duo of two panels says nothing


def test_a_widget_of_a_later_version_or_a_damaged_row_says_nothing():
    module = panel(row("hologram", targets=TARGETS), {"kind": None}, row("stat"), place="bottom")
    assert roles.role(module) == roles.READ
    assert roles.role({"id": "m1", "place": "bottom"}) == roles.READ


# --- what opens with FILTERING ----------------------------------------------------------------------------------------

def test_a_panel_that_filters_by_itself_does_not_open_with_filtering_though_the_project_links_them():
    modules = [panel(row("pick"), duo=duos.FILTERING, name="m1"),
               panel(row("spatial", targets=TARGETS), duo=duos.FILTERING, name="m2"),
               panel(row("pick"), row("spatial", targets=TARGETS), duo=duos.FILTERING, name="m3"),
               panel(row("pick"), name="m4")]
    assert model.explorers(modules) == ["m1", "m2", "m3"]  # what the project says, as before
    assert roles.explorers(modules) == ["m1"]
    assert roles.own(modules) == ["m2", "m3"]


def test_the_link_holds_again_once_no_layer_is_ticked():
    ticked = [panel(row("spatial", targets=TARGETS), duo=duos.FILTERING)]
    unticked = [panel(row("spatial", targets=[]), duo=duos.FILTERING)]
    assert roles.explorers(ticked) == [] and roles.explorers(unticked) == ["m1"]


def test_the_project_is_read_and_written_as_before():
    made = model.with_module([], model.make_module([], "P1", "top"))
    made = model.with_duo(made, "m1", duos.FILTERING)
    written = model.dumps(made)
    roles.explorers(made), roles.own(made), roles.role(made[0])
    assert model.dumps(made) == written and "role" not in written


# --- the margin of buttons of a duo: in the half that explores, never in both -----------------------------------------

def halves(upper, lower):
    return panel(*upper, name="m1"), panel(*lower, place="bottom", duo="m1", name="m2")


@pytest.mark.parametrize("upper, lower, holder", [
    ((row("pick"),), (row("spatial", targets=TARGETS),), "m1"),  # the duo of the table: explores above, filters below
    ((row("stat"),), (row("pick"),), "m2"),  # figures above the list that chooses
    ((row("results"), row("map_choice")), (row("range"),), "m2"),  # what was chosen on the map is no widget
    ((row("spatial", targets=TARGETS),), (row("range"),), "m1"),  # beside the list of features of the spatial filter
    ((row("spatial", targets=[]),), (row("range"),), "m1"),  # ticking its layers does not move the margin
    ((row("stat"),), (row("cross", targets=TARGETS),), "m2"),
    ((row("pick"),), (row("chart"),), "m1"),  # both choose: above, as before
    ((row("stat"),), (row("results"),), "m1"),  # neither does: above, as before
    ((row("stat"),), (row("spatial", targets=TARGETS),), "m2"),  # figures above the spatial filter and its list
    ((), (row("stat"),), "m1"),
])
def test_the_margin_of_a_duo_stands_in_the_half_that_explores(upper, lower, holder):
    assert roles.margin(*halves(upper, lower)) == holder


def test_features_are_chosen_in_a_spatial_filter_whether_its_layers_are_ticked_or_not():
    """« Choose on the map » writes in its list of features: the margin stays beside it (review of 21/12/2026)."""
    for targets in ([], TARGETS):
        assert roles.picks(panel(row("spatial", targets=targets)))
    assert roles.picks(panel(row("stat"), row("chart")))
    assert not roles.picks(panel(row("stat"), row("results"), row("map_choice"), row("map_zone")))
    assert not roles.picks(panel())


def test_a_panel_that_chooses_and_filters_keeps_the_margin_above_a_panel_that_chooses():
    upper, lower = halves((row("pick"), row("spatial", targets=TARGETS)), (row("range"),))
    assert roles.role(upper) == roles.FILTER and roles.margin(upper, lower) == "m1"


# --- « Role ▸ »: what each entry does, or why it is greyed (lot 3) -------------------------------------------------------

def offered(modules, module_id="m1", filtering=True):
    return {name: (does, why) for name, does, why in roles.offers(modules, module_id, filtering)}


def test_the_three_roles_are_offered_in_their_order():
    assert [name for name, _does, _why in roles.offers([panel(row("pick"))], "m1")] == list(roles.ROLES)


@pytest.mark.parametrize("place", ["top", "bottom"])
def test_a_panel_that_chooses_alone_already_explores_so_explore_does_nothing(place):
    # Where it opens is « Placement ▸ »: the checked entry stays where it is.
    found = offered([panel(row("pick"), place=place)])
    assert found[roles.EXPLORE] == (roles.STAY, "")
    assert found[roles.FILTER] == (roles.STAY, roles.NO_SPATIAL)
    assert found[roles.READ] == (roles.STAY, roles.CHOOSES)


def test_a_panel_above_filtering_already_stays_where_it_is():
    found = offered([panel(row("pick"), duo=duos.FILTERING)])
    assert found[roles.EXPLORE] == (roles.STAY, "") and found[roles.READ] == (roles.STAY, roles.CHOOSES)


@pytest.mark.parametrize("which", ["upper", "lower"])
def test_the_half_that_explores_of_a_duo_stays_in_it(which):
    upper, lower = panel(row("stat"), name="m1"), panel(row("pick"), place="bottom", duo="m1", name="m2")
    if which == "upper":
        upper, lower = panel(row("pick"), name="m1"), panel(row("stat"), place="bottom", duo="m1", name="m2")
    explorer = "m1" if which == "upper" else "m2"
    assert offered([upper, lower], explorer)[roles.EXPLORE] == (roles.STAY, "")


def test_a_panel_that_only_reads_explores_above_filtering_and_leaves_its_duo():
    """As « Open with FILTERING » did: the duo it was in parts (``model.with_duo``)."""
    modules = [panel(row("stat"), name="m1"), panel(row("pick"), place="bottom", duo="m1", name="m2")]
    found = offered(modules, "m1")
    assert found[roles.EXPLORE] == (roles.ABOVE, "") and found[roles.READ] == (roles.STAY, "")


def test_a_panel_that_reads_above_filtering_only_by_its_link_reads_again_alone():
    found = offered([panel(row("stat"), duo=duos.FILTERING)])
    assert found[roles.EXPLORE] == (roles.STAY, "") and found[roles.READ] == (roles.ALONE, "")
    after = model.with_duo([panel(row("stat"), duo=duos.FILTERING)], "m1")
    assert roles.role(after[0]) == roles.READ, "what ALONE writes makes it read"


@pytest.mark.parametrize("kind", ["spatial", "cross"])
def test_a_panel_that_filters_by_itself_is_checked_on_filter_and_greyed_elsewhere(kind):
    for module in (panel(row(kind, targets=TARGETS)), panel(row("pick"), row(kind, targets=TARGETS), duo=duos.FILTERING)):
        found = offered([module])
        assert found[roles.FILTER] == (roles.STAY, "")
        assert found[roles.EXPLORE] == (roles.STAY, roles.UNTICK)
        assert found[roles.READ] == (roles.STAY, roles.FILTERS)


def test_a_spatial_filter_with_no_layer_ticked_says_to_tick_them():
    found = offered([panel(row("spatial", targets=[]), place="bottom")])
    assert found[roles.FILTER] == (roles.STAY, roles.NO_TARGETS)
    assert found[roles.READ] == (roles.STAY, roles.CHOOSES), "its list of features chooses"


def test_where_filtering_cannot_stand_under_a_panel_explore_puts_nothing_above_it():
    assert offered([panel(row("pick"))], filtering=False)[roles.EXPLORE] == (roles.STAY, "")
    assert offered([panel(row("stat"))], filtering=False)[roles.EXPLORE] == (roles.STAY, roles.NO_ROW)


def test_each_offer_leads_to_the_role_it_names():
    """What ABOVE and ALONE write (``model.changed_module``, ``model.with_duo``) gives the panel the role chosen."""
    for module in (panel(row("pick"), place="bottom"), panel(row("stat")), panel(row("stat"), place="bottom")):
        if offered([module])[roles.EXPLORE][0] != roles.ABOVE:
            continue
        after = model.with_duo(model.changed_module([module], "m1", place="top"), "m1", duos.FILTERING)
        assert roles.role(after[0]) == roles.EXPLORE and "m1" in roles.explorers(after)


# --- « Placement ▸ »: where a panel opens (lot 3) ---------------------------------------------------------------------

def test_a_panel_opens_alone_above_filtering_in_a_duo_or_in_the_window():
    lone, above = panel(row("pick"), name="m1"), panel(row("stat"), duo=duos.FILTERING, name="m2")
    upper, lower = panel(row("stat"), name="m3"), panel(row("pick"), place="bottom", duo="m3", name="m4")
    modules = [lone, above, upper, lower]
    assert [roles.placement(modules, name) for name in ("m1", "m2", "m3", "m4")] == [
        roles.ALONE, roles.ABOVE, roles.DUO, roles.DUO]
    assert roles.placement(modules, "m3", windowed=True) == roles.WINDOW


def test_a_panel_that_filters_by_itself_opens_alone_whatever_its_link_says():
    module = panel(row("spatial", targets=TARGETS), duo=duos.FILTERING)
    assert roles.placement([module], "m1") == roles.ALONE
    assert dict(roles.placements([module], "m1"))[roles.ABOVE] == roles.UNTICK


def test_every_placement_is_offered_but_above_where_filtering_cannot_stand():
    modules = [panel(row("stat"))]
    assert roles.placements(modules, "m1") == [(name, "") for name in roles.PLACEMENTS]
    assert dict(roles.placements(modules, "m1", filtering=False))[roles.ABOVE] == roles.NO_ROW


def test_in_the_panels_window_the_placements_of_the_dock_wait_for_it_to_come_back():
    assert roles.placements([panel(row("pick"))], "m1", windowed=True) == [
        (roles.ALONE, roles.IN_WINDOW), (roles.ABOVE, roles.IN_WINDOW), (roles.DUO, roles.IN_WINDOW), (roles.WINDOW, "")]
