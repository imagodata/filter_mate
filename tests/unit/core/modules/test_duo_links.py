"""The duos a click on the chain undoes, and how « Undo » gives them back (Simon, 18/12/2026)."""
import pytest

from core.modules import duo_links, model
from core.modules.duos import FILTERING

pytestmark = pytest.mark.unit


def panels(*places):
    """m1, m2… in these stacks."""
    made = []
    for number, place in enumerate(places, 1):
        made = model.with_module(made, model.make_module(made, f"P{number}", place))
    return made


def two_duos():
    """m1 + m2 and m3 + m4."""
    return model.with_duo(model.with_duo(panels("top", "bottom", "top", "bottom"), "m1", "m2"), "m3", "m4")


def test_the_links_are_the_duos_and_the_panels_above_filtering():
    modules = model.with_duo(two_duos(), "m3", FILTERING)
    assert duo_links.links(modules) == {("m1", "m2"), ("m3", FILTERING)}


def test_a_link_between_two_duos_undoes_both():
    assert duo_links.broken_by(two_duos(), "m1", "m4") == [("m1", "m2"), ("m3", "m4")]


def test_a_link_of_a_panel_alone_undoes_the_duo_of_the_other_one():
    modules = model.with_duo(panels("top", "bottom", "top"), "m1", "m2")
    assert duo_links.broken_by(modules, "m3", "m2") == [("m1", "m2")]
    assert duo_links.broken_by(modules, "m3", FILTERING) == []  # FILTERING opens with several panels


def test_two_panels_without_a_duo_undo_nothing():
    assert duo_links.broken_by(panels("top", "bottom"), "m1", "m2") == []


def test_a_panel_above_filtering_linked_to_a_panel_leaves_filtering():
    modules = model.with_duo(panels("top", "bottom"), "m1", FILTERING)
    assert duo_links.broken_by(modules, "m1", "m2") == [("m1", FILTERING)]


def test_undo_gives_back_the_duos_and_keeps_what_changed_since():
    before = two_duos()
    after = model.with_duo(before, "m1", "m4")
    changed = model.changed_module(after, "m2", title="Renamed")  # a change made in between
    back = model.settled(duo_links.with_links_of(changed, before))
    assert duo_links.links(back) == duo_links.links(before)
    assert next(module for module in back if module["id"] == "m2")["title"] == "Renamed"


def test_a_panel_made_since_stays():
    before = two_duos()
    later = model.with_module(model.with_duo(before, "m1", "m4"), model.make_module(before, "P5", "bottom"))
    back = model.settled(duo_links.with_links_of(later, before))
    assert duo_links.links(back) == duo_links.links(before) and [m["id"] for m in back][-1] == "m5"
