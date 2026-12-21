"""A spatial filter reads the choice of the list of its layer, in its panel (core/modules/shared_choice.py)."""
import pytest

from core.modules import kinds, model, shared_choice
from core.modules.apply_plan import FieldStep, SpatialStep, follows, last_spatial, pass_order, plan, settings, steps
from core.modules.criteria import criteria
from core.modules.pass_state import derived_stages
from core.modules.spatial import CUSTOM, MULTIPLE, acts, chooses, make_spatial, takes_over

pytestmark = pytest.mark.unit


def quoted(name):
    return '"' + name + '"'


def spatial(row_id="m1.w9", layer="zones", **change):
    row = make_spatial(dict(id=row_id, kind="spatial", layer_id=layer, layer_name="Zones", title="Around", field=""),
                       key="id", targets=[dict(layer_id="cables", layer_name="Cables")])
    return dict(row, **change)


def pick(row_id="m1.w1", layer="zones", chosen=(), **change):
    row = kinds.get("pick").make(dict(id=row_id, kind="pick", layer_id=layer, layer_name="Zones", title="Zone",
                                      field="name"), key="id", chosen=list(chosen), name="North" if chosen else "")
    return dict(row, **change)


def values(row_id="m1.w2", layer="zones", chosen=("a", "b", "c"), **change):
    row = kinds.get("values").make(dict(id=row_id, kind="values", layer_id=layer, layer_name="Zones", title="Types",
                                        field="type"), values=["a", "b", "c"])
    return dict(row, chosen=list(chosen), **change)


def on_the_map(row_id="m1.w3", layer="zones", chosen=()):
    return kinds.get("map_choice").make(dict(id=row_id, kind="map_choice", layer_id=layer, layer_name="Zones",
                                             field="id", title="On the map"), chosen=list(chosen))


def panel(*rows, **more):
    return dict(model.make_module([], "Zones"), rows=list(rows), **more)


def test_a_filter_alone_in_its_panel_chooses_by_itself():
    row = spatial(chosen=[7])
    assert shared_choice.lists(row, [row]) == []
    assert shared_choice.read(row, [row]) is row
    assert shared_choice.as_read([row]) == [row]
    assert shared_choice.read(row, None) is row and shared_choice.as_read(None) == []


def test_the_list_of_its_layer_is_what_it_reads():
    chooser, row = pick(chosen=[4]), spatial(chosen=[7], mode=MULTIPLE)
    rows = [chooser, row]
    assert shared_choice.lists(row, rows) == [chooser]
    seen = shared_choice.read(row, rows, quoted, repr)
    assert seen["mode"] == CUSTOM and seen["expression"] == '"id" IN (4)' and seen["chosen"] == []
    assert seen["filter_source"] is False  # the list filters the layer already
    assert seen["targets"] == row["targets"] and seen["settings"] == row["settings"] and seen["key"] == "id"
    assert row["chosen"] == [7] and row["mode"] == MULTIPLE and row["filter_source"] is True  # nothing is written
    assert chooses(seen) and acts(seen)
    assert shared_choice.as_read(rows, quoted, repr) == [chooser, seen]


@pytest.mark.parametrize("other", [
    pick(layer="roads", chosen=[4]),  # a list of another layer
    pick(chosen=[4], on=False),  # one turned off
    dict(kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id="zones", field="n"), minimum=0, maximum=9),
         low=4),  # a range is no list
    on_the_map(chosen=[4]),  # what was chosen on the map comes and goes: it hides no selector
])
def test_only_a_list_of_its_layer_that_is_on_is_read(other):
    row = spatial(chosen=[7])
    assert shared_choice.lists(row, [other, row]) == []
    assert shared_choice.read(row, [other, row]) is row


def test_no_list_is_read_by_a_row_that_is_no_spatial_filter():
    chooser = pick(chosen=[4])
    assert shared_choice.lists(values(), [chooser, values()]) == []
    assert shared_choice.read(chooser, [chooser, values()]) is chooser


def test_a_list_that_chooses_nothing_gives_it_no_choice_whatever_was_chosen_in_the_row():
    row = spatial(chosen=[7])
    for chooser in (pick(), values()):  # no line picked, every value ticked
        seen = shared_choice.read(row, [chooser, row], quoted, repr)
        assert seen["expression"] == "" and seen["chosen"] == [] and not chooses(seen) and not acts(seen)


def test_every_value_unticked_is_no_choice_to_start_from():
    """The layer then shows nothing: a filter that starts from no feature would be refused, and fail the pass."""
    row = spatial()
    assert shared_choice.condition(row, [values(chosen=()), row], quoted, repr) == ""
    assert shared_choice.condition(row, [values(chosen=()), pick(chosen=[4]), row], quoted, repr) == ""
    assert steps(panel(values(chosen=()), row), quoted, repr) == (FieldStep("zones", "1 = 0", "m1.w2"),)


def test_several_lists_and_what_was_chosen_on_the_map_are_read_together():
    row = spatial()
    rows = [pick(chosen=[4]), values(chosen=["a"]), on_the_map(chosen=[4, 5]), row]
    assert shared_choice.condition(row, rows, quoted, repr) == (
        '("id" IN (4)) AND ("type" IN (\'a\')) AND ("id" IN (4, 5))')
    assert shared_choice.condition(row, [values(chosen=["a"]), on_the_map(), row], quoted, repr) == '"type" IN (\'a\')'
    # Twice the same condition is said once
    assert shared_choice.condition(row, [pick(chosen=[4]), on_the_map(chosen=[4]), row], quoted, repr) == '"id" IN (4)'


def test_the_pass_runs_the_filter_from_what_the_list_chooses():
    chooser, row = values(chosen=["a"]), spatial(chosen=[7])
    found = steps(panel(chooser, row), quoted, repr, quote_value_for_layer=lambda _key: lambda value: f"<{value}>")
    # The condition of the list in the quotes of its layer; the choice of the filter in those of QGIS
    assert found[0] == FieldStep("zones", '"type" IN (<a>)', "m1.w2")
    assert isinstance(found[1], SpatialStep)
    assert found[1].row == dict(row, mode=CUSTOM, expression='"type" IN (\'a\')', chosen=[], filter_source=False)
    assert steps(panel(values(), row), quoted, repr) == ()  # nothing chosen in the list: no step, its own choice aside
    assert [step.row for step in steps(panel(dict(chooser, on=False), row), quoted, repr)] == [row]


def test_what_the_panel_applied_changes_with_the_choice_of_the_list():
    row = spatial(chosen=[7])
    one, other = panel(values(chosen=["a"]), row), panel(values(chosen=["b"]), row)
    assert settings(one) != settings(other)
    assert settings(one) == settings(panel(values(chosen=["a"]), dict(row, chosen=[8])))  # its own choice is not read
    assert plan(one, quoted, repr).layers == ("zones", "cables")
    assert plan(one, quoted, repr).spatial[0]["filter_source"] is False


def test_follow_the_choice_goes_to_what_the_list_chooses():
    row = spatial(chosen=[7])
    assert last_spatial(panel(pick(chosen=[4]), row), None, quoted, repr)["expression"] == '"id" IN (4)'
    assert last_spatial(panel(pick(), row)) is None
    assert last_spatial(panel(row))["chosen"] == [7]


def test_the_order_of_two_panels_reads_the_filter_as_its_panel_runs_it():
    row = spatial(chosen=[7])
    assert takes_over([pick(chosen=[4]), dict(row, chosen=[])])  # by the list, though nothing is chosen in the row
    assert not takes_over([pick(), row])  # the list chooses nothing: what was chosen in the row filters nothing
    # It leaves its source to the list: it goes after a panel that filters that source, as a filter told to keep it
    number = dict(kinds.get("range").make(dict(id="m2.w1", kind="range", layer_id="zones", field="n"), minimum=0,
                                          maximum=9), low=4)
    assert follows([pick(chosen=[4]), row], [number]) and not follows([row], [number])
    rows = {"m1": [pick(chosen=[4]), row], "m2": [number]}
    assert pass_order(["m1", "m2"], rows) == ["m2", "m1"]


def test_layers_ticked_in_a_filter_that_reads_a_list_holding_a_choice_are_a_choice_made():
    old, new = spatial(targets=[]), spatial()
    assert shared_choice.ticks_only(old, new, [old])  # alone, with nothing chosen: its targets are prepared
    assert shared_choice.ticks_only(old, new, [pick(), old])  # the list chooses nothing either
    assert not shared_choice.ticks_only(old, new, [pick(chosen=[4]), old])
    assert not shared_choice.ticks_only(dict(old, chosen=[7]), dict(new, chosen=[7]), [old])  # as before
    assert shared_choice.ticks_only(dict(old, chosen=[7]), dict(new, chosen=[7]), [pick(), old])  # not read


def test_the_panel_says_the_filter_by_its_title_while_the_list_chooses():
    def texts(*rows):
        return [(found.row_id, found.text) for found in criteria(panel(*rows))]
    row = spatial(chosen=[7])
    assert texts(row) == [("m1.w9", "Around: 1")]
    assert texts(pick(chosen=[4]), row) == [("m1.w1", "North"), ("m1.w9", "Around")]
    assert texts(pick(), row) == []  # what was chosen in the row is not what it filters by
    assert texts(pick(chosen=[4]), dict(row, on=False)) == [("m1.w1", "North")]


def test_the_stage_of_a_later_filter_counts_the_layers_it_filters_as_its_panel_runs_it():
    """A filter that reads its list leaves its source to it: the source is not counted as filtered by a place."""
    first, second = spatial("m1.w8", chosen=[7]), spatial("m1.w9", chosen=[8])
    module = panel(first, second, applied={"zones": dict(print="p", conditions=[], base="")})
    alone = derived_stages(module, quoted, repr, {"zones"})
    assert "m1.w9" not in alone  # the first one filtered their source: the second reads it as it is
    shared = panel(pick(chosen=[4]), first, second, applied=module["applied"])
    assert "m1.w9" in derived_stages(shared, quoted, repr, {"zones"})


def test_reset_takes_back_what_the_panel_shows_not_what_the_row_of_a_reader_holds():
    """« Reset all » and the cross of a criterion (``shared_choice.neutral``): the list chooses nothing again, and
    the filter beside it keeps what it chose by itself, which is not what the panel read."""
    chooser, reader = values(chosen=["a"]), spatial(chosen=[7], mode=MULTIPLE)
    other = spatial("m1.w8", layer="roads", chosen=[2], mode=MULTIPLE)  # no list on its layer: it chooses by itself
    module = panel(chooser, reader, other)
    still = {row["id"]: row for row in shared_choice.neutral(module)["rows"]}
    assert still["m1.w2"]["chosen"] == ["a", "b", "c"]
    assert still["m1.w9"] == reader and still["m1.w9"] is not reader
    assert still["m1.w8"]["chosen"] == []
    assert reader["chosen"] == [7] and module["rows"][0]["chosen"] == ["a"]  # nothing of the panel is changed
    off = panel(dict(chooser, on=False), reader)  # a list turned off is read by no filter
    assert shared_choice.neutral(off)["rows"][1]["chosen"] == []
    assert shared_choice.neutral(panel())["rows"] == []


def test_the_cross_of_a_reader_leaves_what_its_row_chose():
    from core.modules.criteria import without_choice
    reader = spatial(chosen=[7], mode=MULTIPLE)
    assert without_choice(panel(pick(chosen=[4]), reader), "m1.w9") == reader
    assert without_choice(panel(reader), "m1.w9")["chosen"] == []
