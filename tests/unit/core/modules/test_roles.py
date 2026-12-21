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
