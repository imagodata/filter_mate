"""The catalogue of the widgets the editor offers (core/modules/catalogue.py): one entry for the kinds that do the
same thing but for an option, the kinds of the project unchanged."""
import pytest

from core.modules import catalogue, kinds

pytestmark = pytest.mark.unit


def test_ten_entries_stand_for_the_fourteen_kinds_the_editor_offered():
    """« Choose » is a list or values to tick since lot 5 (22/12/2026)."""
    assert catalogue.entries() == ("range", "pick", "results", "spatial", "stat", "chart", "zone_values",
                                   "cloud_cut", "clicked_object", "objects_alike")
    held = [kind for entry in catalogue.entries() for kind in catalogue.members(entry)]
    assert len(held) == len(set(held)) == 14
    # Every kind of the project but the ones no editor offers: the spatial list of 5.1.5, read as a spatial filter
    assert sorted(held) == sorted(name for name in kinds.names() if name != "cross")


def test_an_entry_is_named_after_the_kind_it_starts_with():
    for entry in catalogue.entries():
        assert catalogue.members(entry)[0] == entry
    assert catalogue.members("period") == () and catalogue.members("") == ()


@pytest.mark.parametrize("kind, entry", [
    ("range", "range"), ("period", "range"), ("results", "results"), ("record", "results"), ("stat", "stat"),
    ("summary", "stat"), ("values", "pick"), ("pick", "pick"), ("spatial", "spatial"), ("chart", "chart"),
    ("cross", ""), ("map_choice", ""), ("map_zone", ""), ("", ""),
])
def test_the_entry_of_a_kind(kind, entry):
    assert catalogue.entry_of(kind) == entry


def test_the_field_says_whether_a_range_is_of_numbers_or_of_days():
    assert catalogue.by_field("range") and not catalogue.by_field("results") and not catalogue.by_field("stat")
    assert catalogue.for_field("range", days=False) == "range" and catalogue.for_field("range", days=True) == "period"
    assert catalogue.for_field("pick", days=True) == "pick"  # no other entry follows its field


def test_the_user_chooses_between_a_list_and_a_card_a_figure_and_its_table():
    assert catalogue.variants("results") == ("results", "record")
    assert catalogue.variants("stat") == ("stat", "summary")
    assert catalogue.variants("range") == ()  # its field decides
    assert catalogue.variants("pick") == ("pick", "values")  # a list, or values to tick
    assert catalogue.variants("values") == () and catalogue.variants("nothing") == ()
