"""Two custom panels of one title in one stack: found, offered, made one, kept apart, and the merge taken back
(core/modules/twins.py, asked on 18/12/2026)."""
import pytest

from core.modules import choosers, kinds, model, twins
from core.modules.duos import FILTERING
from core.modules.map_choice import MAP_CHOICE
from core.modules.map_zone import MAP_ZONE
from core.modules.similar_objects import SIMILAR_OBJECTS, print_of
from core.modules.spatial import make_spatial

pytestmark = pytest.mark.unit


def row(module_id, number, kind, layer="places", field="type", **options):
    base = dict(id=f"{module_id}.w{number}", kind=kind, layer_id=layer, layer_name=layer.title(),
                title=f"{kind} {field}", field=field)
    if kind == "spatial":
        targets = [dict(layer_id=name, layer_name=name.title()) for name in options.pop("targets")]
        return make_spatial(dict(base, field=""), key="id", targets=targets)
    if kind == "range":
        options = dict(dict(minimum=0, maximum=10), **options)
    if kind == "values":
        options = dict(dict(values=["cafe", "bar", "pub"]), **options)
    return kinds.get(kind).make(base, **options)


def panels(*specs):
    """``(title, place, [(kind, field, options)…])`` each, m1, m2… in this order."""
    made = []
    for title, place, rows in specs:
        module = model.make_module(made, title, place)
        module["rows"] = [row(module["id"], number, kind, field=field, **options)
                          for number, (kind, field, options) in enumerate(rows, 1)]
        made = model.with_module(made, module)
    return made


def held(modules, module_id):
    return next(module for module in modules if module["id"] == module_id)


def fields(module):
    return [(item["kind"], item["field"]) for item in model.widget_rows(module["rows"])]


TYPE, STARS = ("chart", "type", {}), ("range", "stars", {})


# --- what is found ----------------------------------------------------------------------------------------------------

def test_two_panels_of_one_title_in_one_stack_are_twins_whatever_their_case_and_spaces():
    modules = panels(("Aménités", "top", [TYPE]), ("  aménités ", "top", [STARS]), ("Aménités", "bottom", [TYPE]),
                     ("Parks  and water", "bottom", []), ("parks and Water", "bottom", []))
    assert twins.groups(modules) == [["m1", "m2"], ["m4", "m5"]]  # the upper stack first
    assert twins.twins_of(modules, "m2") == ["m1"] and twins.twins_of(modules, "m3") == []
    assert twins.title_key(" Parks \t and   Water ") == "parks and water"
    assert twins.title_key("Ame\u0301nite\u0301s") == twins.title_key("Aménités")  # accents in two pieces, or one


def test_the_older_panel_is_kept_and_a_pair_kept_apart_is_not_offered_again():
    modules = panels(("Places", "top", [TYPE]), ("Other", "top", []), ("places", "top", [STARS]))
    (offer,) = twins.proposals(modules)
    assert offer.merges == (("m1", "m3"),) and not offer.whole and offer.alone == ()
    assert twins.proposals(modules, offer.pairs()) == [] and offer.pairs() == {"m1|m3"}


def test_three_twins_are_offered_one_pair_at_a_time():
    modules = panels(("A", "bottom", []), ("A", "bottom", []), ("A", "bottom", []))
    assert [offer.merges for offer in twins.proposals(modules)] == [(("m1", "m2"),)]
    assert [offer.merges for offer in twins.proposals(modules, {"m1|m2"})] == [(("m1", "m3"),)]
    assert [offer.merges for offer in twins.proposals(modules, {"m1|m2", "m1|m3"})] == [(("m2", "m3"),)]


def test_two_duos_alike_are_merged_whole_from_either_half():
    modules = panels(("Aménités", "top", [TYPE]), ("Choose", "bottom", [STARS]),
                     ("Aménités", "top", [TYPE]), ("choose", "bottom", []))
    modules = model.with_duo(model.with_duo(modules, "m1", "m2"), "m3", "m4")
    (offer,) = twins.proposals(modules)
    assert offer.merges == (("m1", "m3"), ("m2", "m4")) and offer.whole and offer.alone == ()
    assert twins.proposal(modules, "m4", "m2") == twins.Proposal((("m3", "m1"), ("m4", "m2")))  # the upper pair first
    # The lower pair kept apart: the upper panels alone are merged, the lower one of the other duo opens alone
    (offer,) = twins.proposals(modules, {"m2|m4"})
    assert offer.merges == (("m1", "m3"),) and offer.alone == ("m4",)


def test_the_mate_of_the_panel_gone_opens_alone_and_filtering_is_no_mate_to_leave():
    modules = panels(("Places", "top", [TYPE]), ("Quality", "bottom", []), ("Places", "top", [STARS]))
    modules = model.with_duo(modules, "m3", "m2")
    assert twins.proposals(modules)[0].alone == ("m2",)
    assert twins.proposal(modules, "m3", "m1").alone == ()  # m1 opens alone: nothing left
    modules = model.with_duo(modules, "m3", FILTERING)
    assert twins.proposals(modules)[0].alone == ()


def test_a_proposal_of_panels_that_are_no_twins_is_refused():
    modules = panels(("Places", "top", []), ("Places", "bottom", []), ("Other", "top", []))
    for kept, gone in (("m1", "m2"), ("m1", "m3"), ("m1", "m1"), ("m1", "m9")):
        with pytest.raises(model.ModuleError):
            twins.proposal(modules, kept, gone)


# --- the merge --------------------------------------------------------------------------------------------------------

def test_the_widgets_of_the_panel_gone_follow_those_of_the_panel_kept_which_keeps_what_is_its_own():
    modules = panels(("Places", "top", [TYPE, ("stat", "stars", {"aggregate": "mean"})]),
                     ("places", "top", [STARS, ("chart", "type", {"shape": "pie"}),
                                        ("stat", "stars", {"aggregate": "sum"})]))
    modules = model.changed_module(modules, "m1", icon="zoom.png", layout="rows", auto=True,
                                   margin={"zoom": False})
    kept = held(modules, "m1")
    after, report = twins.merged(modules, twins.proposal(modules, "m1", "m2"))
    module = held(after, "m1")
    assert [item["id"] for item in after] == ["m1"]
    # A pie of the field of a chart there is that chart; a sum is no mean
    assert fields(module) == [("chart", "type"), ("stat", "stars"), ("range", "stars"), ("stat", "stars")]
    assert [item["id"] for item in module["rows"]] == ["m1.w1", "m1.w2", "m1.w3", "m1.w4"]
    assert report.added == 2 and report.left_out == ("chart type",) and report.lost == ()
    assert {key: module[key] for key in ("title", "icon", "place", "layout", "auto", "margin", "applied")} == {
        key: kept[key] for key in ("title", "icon", "place", "layout", "auto", "margin", "applied")}


def test_spatial_filters_of_one_source_and_other_targets_are_two_widgets():
    modules = panels(("Near", "bottom", [("spatial", "", {"targets": ["roads"]})]),
                     ("Near", "bottom", [("spatial", "", {"targets": ["roads"]}),
                                         ("spatial", "", {"targets": ["trees"]})]))
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    assert [item["targets"][0]["layer_id"] for item in held(after, "m1")["rows"]] == ["roads", "trees"]
    assert report.added == 1 and len(report.left_out) == 1


def test_the_choices_follow_their_widgets_and_one_left_out_is_never_lost_in_silence():
    modules = panels(("Places", "top", [("values", "type", {}), ("range", "stars", {})]),
                     ("Places", "top", [("values", "type", {}), ("range", "stars", {}), ("range", "rank", {})]))
    first, second = held(modules, "m1"), held(modules, "m2")
    first["rows"][1].update(low=2, high=8)  # chosen here
    second["rows"][0]["chosen"] = ["cafe"]  # chosen there, nothing chosen here: it comes
    second["rows"][1].update(low=5, high=9)  # chosen in both, otherwise: the one here stays, the other is said
    second["rows"][2].update(low=3, high=4)  # a widget that comes, with its choice
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    module = held(after, "m1")
    assert module["rows"][0]["chosen"] == ["cafe"]
    assert (module["rows"][1]["low"], module["rows"][1]["high"]) == (2, 8)
    assert (module["rows"][2]["field"], module["rows"][2]["low"], module["rows"][2]["high"]) == ("rank", 3, 4)
    assert report.lost == ("range stars",) and report.left_out == ("values type", "range stars")


def test_a_chart_that_comes_keeps_the_choice_it_applied_and_choices_on_the_map_stay_last():
    """The filter of the panel gone is taken off its layers: Filter applies the bar it chose again, in the panel kept."""
    modules = panels(("Places", "top", [STARS]), ("Places", "top", [TYPE]))
    second = held(modules, "m2")
    second["rows"][0]["applied_pick"] = {"values": ["cafe"], "named": [], "others": False}
    second["rows"].append(kinds.get(MAP_CHOICE).make(dict(id="m2.w9", kind=MAP_CHOICE, layer_id="places",
                                                           layer_name="Places", title="", field="id"), chosen=[1, 2]))
    after, _report = twins.merged(model._copy(modules), twins.proposals(modules)[0])
    rows = held(after, "m1")["rows"]
    assert [item["kind"] for item in rows] == ["range", "chart", MAP_CHOICE]
    assert rows[1]["applied_pick"] == {"values": ["cafe"], "named": [], "others": False} and rows[2]["chosen"] == [1, 2]


def test_the_choice_a_chart_applied_goes_to_the_same_chart_that_applies_none():
    pick, other = ({"values": [name], "named": [], "others": False} for name in ("cafe", "bar"))
    modules = panels(("Places", "top", [TYPE]), ("Places", "top", [("chart", "type", {"shape": "pie"})]))
    held(modules, "m2")["rows"][0]["applied_pick"] = pick
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    assert held(after, "m1")["rows"][0]["applied_pick"] == pick and report.lost == ()
    held(modules, "m1")["rows"][0]["applied_pick"] = other  # each applied its own: the one here stays, said
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    assert held(after, "m1")["rows"][0]["applied_pick"] == other and report.lost == ("chart type",)


def test_a_histogram_and_bars_of_one_field_are_two_widgets():
    """The bars choose values, the histogram bounds (``widget_types.pick_criterion``)."""
    modules = panels(("Places", "top", [("chart", "stars", {})]),
                     ("Places", "top", [("chart", "stars", {"numeric": True})]))
    assert [item["mode"] for item in model.widget_rows(held(modules, "m1")["rows"] + held(modules, "m2")["rows"])] \
        == ["categories", "histogram"]
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    assert len(held(after, "m1")["rows"]) == 2 and report.added == 1


def test_the_values_of_a_zone_and_its_slope_are_two_widgets_of_one_raster():
    """D10 of the audit of 21/12/2026: what a segment of the widget shows asks no pass (``model._SHOWN_KEYS``), but a
    panel that measures the heights of a zone and its twin that measures its slope hold two widgets. The merge kept
    one and said the other « already here »."""
    heights, slope = (("zone_values", "band_1", {"quantity": quantity}) for quantity in ("value", "slope"))
    modules = panels(("Relief", "top", [heights]), ("Relief", "top", [slope]))
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    assert [item["quantity"] for item in held(after, "m1")["rows"]] == ["value", "slope"] and report.added == 1
    same = panels(("Relief", "top", [heights]), ("Relief", "top", [heights]))
    after, report = twins.merged(same, twins.proposals(same)[0])
    assert [item["quantity"] for item in held(after, "m1")["rows"]] == ["value"] and report.added == 0


def zone(module_id, number, layer, name):
    return kinds.get(MAP_ZONE).make(dict(id=f"{module_id}.w{number}", kind=MAP_ZONE, layer_id=layer, layer_name=name,
                                         title="", field=""), wkt="POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))", area=1.0)


def test_a_zone_goes_with_its_raster_and_one_no_widget_reads_any_more_is_said_lost():
    """The mate left alone held the zone of the raster its panel merged away read: the zone goes where the raster is
    read now."""
    modules = panels(("Places", "top", [STARS]), ("Places", "top", [("range", "height", {})]),
                     ("Quality", "bottom", [("stat", "type", {})]))
    held(modules, "m3")["rows"].append(zone("m3", 2, "ortho", "Ortho"))
    held(modules, "m2")["rows"][0].update(layer_id="ortho", layer_name="Ortho")  # the raster the zone cuts
    modules = model.with_duo(modules, "m2", "m3")
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    assert [item["kind"] for item in held(after, "m3")["rows"]] == ["stat"] and report.lost == ()
    assert [item["kind"] for item in held(after, "m1")["rows"]] == ["range", "range", MAP_ZONE]
    # The raster read in the duo kept after the merge: its zone stays where it was
    modules = model.with_duo(model.with_duo(modules, "m1", "m3"), "m2", "")
    after, report = twins.merged(modules, twins.proposal(modules, "m1", "m2"))
    assert [item["kind"] for item in held(after, "m3")["rows"]] == ["stat", MAP_ZONE] and report.lost == ()
    # The zone of the panel gone, for the raster its mate left alone reads: no widget of the duo kept reads it
    modules = panels(("Places", "top", [STARS]), ("Places", "top", [("stat", "type", {})]),
                     ("Quality", "bottom", [("range", "height", {})]))
    held(modules, "m2")["rows"].append(zone("m2", 2, "ortho", "Ortho"))
    held(modules, "m3")["rows"][0].update(layer_id="ortho", layer_name="Ortho")
    modules = model.with_duo(modules, "m2", "m3")
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    assert MAP_ZONE not in [item["kind"] for module in after for item in module["rows"]] and report.lost == ("Ortho",)


def card(module, codes):
    """The widgets of ``module`` in cards: ``codes``, one by widget ("" for none)."""
    for item, code in zip(model.widget_rows(module["rows"]), codes):
        if code:
            item["card"] = code
        else:
            item.pop("card", None)


def test_a_card_that_comes_stays_whole_under_the_list_it_depends_on_and_never_joins_another():
    district, place, quay = (("pick", name, {}) for name in ("district", "place", "quay"))
    modules = panels(("Places", "top", [district, place, STARS]),
                     ("Places", "top", [district, quay, TYPE, ("chart", "name", {}), ("values", "kind", {})]))
    card(held(modules, "m1"), ["a", "a", "c"])
    card(held(modules, "m2"), ["a", "a", "c", "c", ""])
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    rows = model.widget_rows(held(after, "m1")["rows"])
    assert [item["field"] for item in rows] == ["district", "place", "quay", "stars", "type", "name", "kind"]
    cards = model.shared_cards(rows)
    assert [ids for _name, ids in cards] == [["m1.w1", "m1.w2", "m1.w4"], ["m1.w3"], ["m1.w5", "m1.w6"]]
    assert cards[0][0] == "a" and cards[1][0] == "c" and cards[2][0] not in ("a", "c", "")
    assert [item["field"] for item in choosers.under(rows[0], rows)] == ["place", "quay"]  # its places, its quays
    assert report.added == 4 and report.left_out == ("pick district",)
    # A card of a name the panel kept has: another name, its words kept
    named = panels(("Places", "top", [STARS]), ("Places", "top", [TYPE]))
    card(held(named, "m1"), ["Choose"])
    card(held(named, "m2"), ["Choose"])
    rows = held(twins.merged(named, twins.proposals(named)[0])[0], "m1")["rows"]
    assert [item["card"] for item in rows] == ["Choose", "Choose 2"]


def test_the_results_and_the_card_of_one_layer_keep_one_feature_chosen():
    """Two views of one choice: one more feature chosen would have Filter keep none."""
    record = ("record", "name", {"key": "id", "fields": ["type"], "chosen": [5], "name": "Five"})
    results = ("results", "name", {"key": "id", "fields": ["stars"], "chosen": [7], "name": "Seven"})
    modules = panels(("Places", "top", [record]), ("Places", "top", [results, STARS]))
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    rows = held(after, "m1")["rows"]
    assert [(item["kind"], item["chosen"]) for item in rows[:2]] == [("record", [5]), ("results", [])]
    assert "name" not in rows[1] and report.lost == ("results name",)
    # In the duo of the panel kept too; a view that chooses nothing there takes nothing
    modules = panels(("Places", "top", [STARS]), ("Choose", "bottom", [record]), ("Places", "top", [results]))
    modules = model.with_duo(modules, "m1", "m2")
    after, report = twins.merged(modules, twins.proposal(modules, "m1", "m3"))
    assert held(after, "m1")["rows"][1]["chosen"] == [] and report.lost == ("results name",)
    held(modules, "m2")["rows"][0].update(chosen=[])
    held(modules, "m2")["rows"][0].pop("name")
    after, report = twins.merged(modules, twins.proposal(modules, "m1", "m3"))
    assert held(after, "m1")["rows"][1]["chosen"] == [7] and report.lost == ()
    # The results of one layer and key, whatever their columns, are one widget
    modules = panels(("Places", "top", [("results", "name", {"key": "id", "fields": ["type"]})]),
                     ("Places", "top", [results]))
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    assert [item["chosen"] for item in held(after, "m1")["rows"]] == [[7]] and report.left_out == ("results name",)


def test_the_objects_a_search_found_and_those_rejected_follow_their_card():
    found = [{"wkt": f"POINT({number} {number})", "area": 1.0, "score": 0.9} for number in range(3)]
    alike = (SIMILAR_OBJECTS, "", {})
    modules = panels(("Objects", "top", [alike]), ("Objects", "top", [alike]))
    searched = dict(found=found, searched_from="POINT(0 0)", rejected=[print_of(found[1]["wkt"])], near=25)
    held(modules, "m2")["rows"][0].update(searched)
    assert twins._chooses(held(modules, "m2")["rows"][0]) and not twins._chooses(held(modules, "m1")["rows"][0])
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    (row,) = held(after, "m1")["rows"]
    assert {key: row[key] for key in searched} == searched and report.lost == () and report.left_out
    held(modules, "m1")["rows"][0].update(dict(searched, rejected=[]))  # each kept other objects
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    assert held(after, "m1")["rows"][0]["rejected"] == [] and report.lost == (row["title"],)


def test_a_spatial_filter_takes_the_features_chosen_with_what_its_layer_selector_keeps():
    modules = panels(("Near", "bottom", [("spatial", "", {"targets": ["roads"]})]),
                     ("Near", "bottom", [("spatial", "", {"targets": ["roads"]})]))
    held(modules, "m1")["rows"][0]["by_layer"] = {"roads": {"chosen": [1]}}
    held(modules, "m2")["rows"][0].update(chosen=[4, 5], by_layer={"roads": {"chosen": [4]}})
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    (row,) = held(after, "m1")["rows"]
    assert (row["chosen"], row["by_layer"]) == ([4, 5], {"roads": {"chosen": [4]}}) and report.added == 0


def test_the_widgets_that_come_follow_the_order_their_panel_shows_them_in():
    modules = panels(("Places", "top", []), ("Places", "top", [STARS, TYPE, ("values", "kind", {})]))
    after, _report = twins.merged(modules, twins.proposals(modules)[0], {"m2": ["m2.w3", "m2.w1"]})
    assert [item["field"] for item in held(after, "m1")["rows"]] == ["kind", "stars", "type"]


def test_a_panel_in_the_place_of_exploring_hands_it_to_the_panel_kept():
    modules = panels(("Places", "top", [STARS]), ("Places", "top", [TYPE]), ("Quality", "bottom", []))
    modules = model.with_duo(modules, "m2", FILTERING)
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    assert model.explorers(after) == ["m1"] and report.explorer == "m1"
    modules = model.with_duo(modules, "m1", "m3")  # the panel kept has a duo of its own: one would lose its place
    with pytest.raises(twins.Explorer) as refused:
        twins.merged(modules, twins.proposals(modules)[0])
    assert refused.value.mate == "Quality"
    after, report = twins.merged(modules, twins.proposal(modules, "m2", "m1"))  # from the menu of the explorer
    assert model.explorers(after) == ["m2"] and report.explorer == "" and model.duos(after) == {}


def test_choices_made_on_the_map_past_what_a_project_keeps_are_not_merged():
    def choices(module_id, layers):
        return [kinds.get(MAP_CHOICE).make(dict(id=f"{module_id}.w{number}", kind=MAP_CHOICE, layer_id=name,
                                                layer_name=name, title="", field="id"), chosen=[1])
                for number, name in enumerate(layers, 2)]
    modules = panels(("Places", "top", [STARS]), ("Places", "top", [STARS]))
    held(modules, "m1")["rows"] += choices("m1", [f"a{number}" for number in range(7)])
    held(modules, "m2")["rows"] += choices("m2", [f"b{number}" for number in range(6)])
    with pytest.raises(twins.TooMany) as refused:
        twins.merged(modules, twins.proposals(modules)[0])
    assert (refused.value.count, refused.value.on_map) == (13, True)


def test_a_panel_that_would_hold_too_many_widgets_is_not_merged():
    many = [("range", f"f{number}", {}) for number in range(8)]
    modules = panels(("Places", "top", many), ("Places", "top", [("range", f"g{number}", {}) for number in range(5)]))
    with pytest.raises(twins.TooMany) as refused:
        twins.merged(modules, twins.proposals(modules)[0])
    assert (refused.value.title, refused.value.count) == ("Places", 13)
    # Widgets it has already do not count
    modules = panels(("Places", "top", many), ("Places", "top", many[:4] + [STARS]))
    assert len(model.widget_rows(held(twins.merged(modules, twins.proposals(modules)[0])[0], "m1")["rows"])) == 9


def test_two_duos_merged_whole_stay_one_duo_and_a_mate_left_alone_opens_alone():
    modules = panels(("Aménités", "top", [TYPE]), ("Choose", "bottom", [STARS]),
                     ("Aménités", "top", [("chart", "name", {})]), ("Choose", "bottom", [("values", "name", {})]))
    modules = model.with_duo(model.with_duo(modules, "m1", "m2"), "m3", "m4")
    after, report = twins.merged(modules, twins.proposals(modules)[0])
    assert [item["id"] for item in after] == ["m1", "m2"] and model.duos(after) == {"m1": "m2"}
    assert fields(held(after, "m2")) == [("range", "stars"), ("values", "name")] and report.added == 2
    after, _report = twins.merged(modules, twins.proposals(modules, {"m2|m4"})[0])
    assert [item["id"] for item in after] == ["m1", "m2", "m4"] and model.duos(after) == {"m1": "m2"}
    assert "duo" not in held(after, "m4")  # alone, at its place
    assert model.parse(model.dumps(after))[0] == after


# --- kept apart, taken back -------------------------------------------------------------------------------------------

def test_the_pairs_kept_apart_travel_with_the_project_and_go_with_their_twins():
    assert twins.read_apart(twins.dump_apart({"m2|m10", "m1|m3"})) == {"m2|m10", "m1|m3"}
    assert twins.dump_apart({"m2|m10", "m1|m3"}) == '["m1|m3", "m2|m10"]'
    assert twins.pair_key("m10", "m2") == "m2|m10"
    assert twins.read_apart('["m10|m2", "m3|m3", "m4|m1"]') == {"m2|m10", "m1|m4"}  # as pair_key writes them
    for damaged in ("", "{", "{}", '["m1"]', '[3, "x|y"]', None):
        assert twins.read_apart(damaged) == frozenset()
    modules = panels(("A", "top", []), ("A", "top", []), ("B", "top", []), ("C", "top", []))
    apart = {"m1|m2", "m3|m4", "m1|m9"}
    assert twins.still_apart(modules, apart) == {"m1|m2"}  # m3 and m4 have two titles, m9 is gone
    renamed = model.changed_module(modules, "m2", title="Z")
    assert twins.still_apart(renamed, apart) == frozenset()


def test_undo_gives_back_the_two_panels_as_they_were_whatever_changed_elsewhere():
    modules = panels(("Places", "top", [TYPE]), ("Quality", "bottom", [STARS]), ("Places", "top", [STARS]),
                     ("Other", "bottom", []))
    modules = model.with_duo(modules, "m3", "m2")
    held(modules, "m3")["applied"] = {"places": {"print": "0123456789abcdef", "conditions": ['"stars" >= 2']}}
    offer = twins.proposals(modules)[0]
    assert offer.merges == (("m1", "m3"),) and offer.alone == ("m2",)
    after, _report = twins.merged(modules, offer)
    later = model.changed_module(after, "m4", title="Changed since")
    later = model.with_module(later, dict(model.make_module(later, "Made since", "top"), id="m5"))
    back = twins.unmerged(later, modules, after, offer)
    assert [item["id"] for item in back] == ["m1", "m2", "m3", "m4", "m5"]  # the panel made since, last
    for name in ("m1", "m2", "m3"):
        assert held(back, name) == held(modules, name)
    assert held(back, "m4")["title"] == "Changed since" and model.duos(back) == {"m3": "m2"}
    # The panel kept changed since, or a new panel took the id of the one gone (``make_module`` takes the first one
    # free): nothing is taken back
    for changed in (model.changed_module(after, "m1", title="Renamed"),
                    model.with_module(after, model.make_module(after, "New", "bottom")),
                    model.with_duo(after, "m1", "m4")):  # the panel kept in a duo since: written on m4
        with pytest.raises(model.ModuleError):
            twins.unmerged(changed, modules, after, offer)
    # The others keep the order they were given since: a panel taken back goes back after the panel it followed
    modules = panels(("Places", "top", [TYPE]), ("B", "bottom", []), ("C", "bottom", []), ("Places", "top", [STARS]))
    offer = twins.proposals(modules)[0]
    after, _report = twins.merged(modules, offer)
    reordered = [held(after, "m3"), held(after, "m1"), held(after, "m2")]
    assert [item["id"] for item in twins.unmerged(reordered, modules, after, offer)] == ["m1", "m3", "m4", "m2"]


def test_the_model_is_told_of_the_twin_of_a_panel_it_made_unless_kept_apart():
    modules = panels(("Places", "top", []), ("places", "top", []), ("Places", "bottom", []))
    said = twins.agent_note(modules, "m2")
    assert "upper stack" in said and "(m1)" in said and "merge" in said
    assert twins.agent_note(modules, "m3") == "" and twins.agent_note(modules, "m2", {"m1|m2"}) == ""
    assert twins.agent_notes(modules, ["m2", "m2", "m9"]) == said
