"""The map of the relations: the layers the panels read, their links, each widget wired to what it reads."""
import itertools
import random

import pytest

from core.modules import relations_map
from core.modules.facets import Criterion, Facets, Link, ancestors
from core.modules.relations_map import BOTTOM, TOP, build, carried, followed, least_width, place, reach, touched

pytestmark = pytest.mark.unit

NAMES = {"D": "Districts", "P": "Places", "V": "Visits", "T": "Trees"}
LINKS = [Link("D", "id", "P", "district"), Link("P", "id", "V", "place")]


def links_of(layers):
    return [link for link in LINKS if link.parent in layers and link.child in layers]


def row(number, kind, layer, field="", module="m1", **more):
    return dict(id=f"{module}.w{number}", kind=kind, layer_id=layer, layer_name=NAMES.get(layer, layer), title=f"W{number}",
                field=field, **more)


def panels():
    return [
        dict(id="m1", title="Places", place=TOP, rows=[row(1, "values", "D", "name"), row(2, "stat", "P")]),
        dict(id="m2", title="Kinds", place=BOTTOM, duo="m1",
             rows=[row(1, "chart", "P", "type", "m2"), row(2, "range", "P", "stars", "m2")]),
        dict(id="m3", title="Visits", place=BOTTOM,
             rows=[row(1, "values", "V", "status", "m3"), row(2, "stat", "V", module="m3"),
                   row(3, "stat", "V", module="m3")]),
        dict(id="m4", title="Gone", place=TOP, rows=[row(1, "stat", "X", module="m4"),
                                                      dict(id="m4.w2", kind="unknown", layer_id="P")]),
    ]


def drawn():
    return build(panels(), {"m1": "m2"}, NAMES, links_of)


def test_a_duo_is_a_band_its_upper_panel_first_and_a_panel_alone_keeps_its_side():
    found = drawn()
    assert [(top and top.panel, low and low.panel) for top, low in found.duos] == [
        ("m1", "m2"), (None, "m3"), ("m4", None)]
    assert [band.title for band in found.bands()] == ["Places", "Kinds", "Visits", "Gone"]
    assert found.node("m4", "m4.w1") is None and not found.duos[2][0].nodes  # a layer gone, a kind unknown: not drawn


def test_the_agent_reads_the_map_in_facts_its_links_those_guessed_and_what_follows_each_choice():
    guess = Link("P", "id", "T", "place")
    trees = [*panels(), dict(id="m5", title="Trees", place=TOP, rows=[row(1, "values", "T", "kind", "m5")])]
    found = build(trees, {"m1": "m2"}, NAMES, links_of, guessed_of=lambda _layers: [guess])
    assert relations_map.facts(found, NAMES) == {
        "links": ["Places.district holds Districts.id", "Visits.place holds Places.id"],
        "guessed": ["Trees.place holds Places.id"],  # no panel follows it: nothing follows the trees, nor they a place
        "follows": {"m1.w1": ["Places", "Visits"], "m2.w1": ["Visits"], "m2.w2": ["Visits"]}}
    assert relations_map.facts(build([], {}, {}, links_of), {}) == {"links": []}
    many = found._replace(links=tuple(Link("P", f"f{index}", "V", "place") for index in range(43)))
    assert relations_map.facts(many, NAMES)["links"][-2:] == ["Visits.place holds Places.f39", "3 more"]


def test_what_is_chosen_on_the_map_has_no_widget_and_no_row():
    found = build([dict(id="m1", title="A", place=TOP, rows=[
        row(1, "values", "P", "type"), dict(id="m1.w2", kind="map_choice", layer_id="P", field="id", chosen=[1, 2]),
        dict(id="m1.w3", kind="map_zone", layer_id="P", wkt="", area=0)])], {}, NAMES, links_of)
    assert [node.row for node in found.bands()[0].nodes] == ["m1.w1"]


def test_a_widget_says_what_it_reads_and_whether_it_chooses():
    found = drawn()
    chosen, shown = found.node("m1", "m1.w1"), found.node("m1", "m1.w2")
    assert (chosen.layer, chosen.field, chosen.acts) == ("D", "name", True)
    assert (shown.layer, shown.field, shown.acts) == ("P", "", False)
    card = build([dict(id="m1", title="A", place=TOP, rows=[
        row(1, "record", "P", key="id", related=dict(layer_id="V", layer_name="Visits", fields=["day"]))])],
        {}, NAMES, links_of).node("m1", "m1.w1")
    assert card.field == "id" and card.also == ("V",)
    count = build([dict(id="m1", title="A", place=TOP, rows=[row(1, "stat", "P", "stars", aggregate="count"),
                                                               row(2, "stat", "P", "stars", aggregate="mean"),
                                                               row(3, "stat", "P", data_expression='"stars" * 2')])],
                  {}, NAMES, links_of)
    assert [node.field for node in count.bands()[0].nodes] == ["", "stars", '"stars" * 2']  # a count reads no field
    gone = build([dict(id="m1", title="A", place=TOP, rows=[
        row(1, "record", "P", key="id", related=dict(layer_id="X", layer_name="Gone", fields=["day"]))])],
        {}, NAMES, links_of).node("m1", "m1.w1")
    assert gone.also == ()  # the other layer is gone: the card still reads its own


def test_the_layers_come_each_after_those_above_it_with_the_fields_read():
    found = drawn()
    assert [card.layer for card in found.cards] == ["D", "P", "V"]  # no tree is read: not drawn
    places = found.cards[1]
    assert places.name == "Places"
    assert [(field.name, field.kinds, field.key) for field in places.fields] == [
        ("district", (), True), ("id", (), True), ("type", ("chart",), False), ("stars", ("range",), False)]
    assert [(field.name, field.key) for field in found.cards[0].fields] == [("id", True), ("name", False)]
    assert set(found.links) == set(LINKS)


def test_each_duo_is_about_the_layer_most_of_its_widgets_read():
    assert drawn().subjects == {"m1": "P", "m2": "P", "m3": "V", "m4": ""}


def test_a_choice_leads_to_the_layers_under_it_and_up_to_the_subject_of_its_duo():
    assert reach("D", "P", LINKS) == ["P", "V"]
    assert reach("P", "P", LINKS) == ["V"]  # a place chosen hides no district
    assert reach("V", "P", LINKS) == ["P"]  # the places that have a visit chosen
    assert reach("V", "V", LINKS) == [] and reach("V", "D", LINKS) == ["D", "P"]
    assert reach("T", "P", LINKS) == []
    found = drawn()
    assert touched(found, found.node("m1", "m1.w1")) == ["D", "P", "V"]  # those that follow, as the map shows them
    assert touched(found, found.node("m1", "m1.w2")) == ["P"]  # it only shows
    assert touched(found, found.node("m3", "m3.w1")) == ["V"]


def test_a_layer_a_widget_only_tells_of_does_not_follow_its_choice():
    found = build([dict(id="m1", title="A", place=TOP, rows=[
        row(1, "record", "P", key="id", related=dict(layer_id="T", layer_name="Trees", fields=["kind"])),
        row(2, "stat", "V")])], {}, NAMES, links_of)
    card = found.node("m1", "m1.w1")
    assert touched(found, card) == ["P", "T", "V"]  # it reads the places and their trees, the visits follow
    assert followed(found, card) == ["V"]  # the trees are shown, whatever is chosen
    assert followed(found, found.node("m1", "m1.w2")) == []  # it only shows


def test_a_choice_rises_to_every_layer_above_its_own_but_those_above_the_subject():
    # The visits hold the key of a place and that of a guide; the guides have their languages
    links = LINKS + [Link("G", "id", "V", "guide"), Link("G", "id", "Q", "guide")]
    assert reach("V", "P", links) == ["P", "G", "Q"]  # the places and the guides of the visits chosen, their languages
    assert reach("P", "P", links) == ["V"]  # the visits of the places chosen; a guide keeps all of them
    assert reach("G", "P", links) == ["V", "Q"]
    assert reach("V", "X", [Link("G", "id", "V", "guide")]) == ["G"]  # a subject no link reaches: it rises all the same
    names = dict(NAMES, G="Guides", Q="Languages")
    found = build([dict(id="m1", title="A", place=TOP, rows=[row(1, "stat", "P"), row(2, "stat", "G"), row(3, "stat", "Q"),
                                                              row(4, "values", "V", "status")])], {}, names,
                  lambda layers: [link for link in links if link.parent in layers and link.child in layers])
    status = found.node("m1", "m1.w4")
    assert found.subjects == {"m1": "P"} and followed(found, status) == ["P", "G", "Q"]
    assert carried(found, status) == {links[1], links[2], links[3]}  # not the link of the districts


def engine_follows(layer, subject, links, layers, picker):
    """The layers the panels restrict for a choice made in ``layer``, by the features themselves."""
    ids = {name: frozenset(range(6)) for name in layers}
    data = {name: {"id": {feature: feature for feature in range(6)}} for name in layers}
    for link in links:
        data[link.child].setdefault(link.child_field, {feature: picker.randrange(6) for feature in range(6)})
    facets = Facets(ids, links, lambda name, field: data[name][field], [Criterion("w", layer, frozenset({0}))], subject)
    return {name for name in layers if name != layer and facets.kept(name) is not None}


def test_the_layers_that_follow_a_choice_are_those_the_panels_restrict():
    picker = random.Random(5)
    seen = 0
    for _run in range(600):
        layers = list("ABCDE"[:picker.randint(2, 5)])
        links = []
        for _link in range(picker.randint(1, 5)):
            parent, child = picker.sample(layers, 2)
            links.append(Link(parent, "id", child, "k" + parent))
        links = list(dict.fromkeys(links))
        for layer, subject in itertools.product(layers, layers):
            assert set(reach(layer, subject, links, layers)) == engine_follows(layer, subject, links, layers, picker), (
                links, layer, subject)
            seen += 1
    assert seen > 5000


def test_a_spatial_filter_filters_its_targets_by_where_they_stand_and_its_duo_follows_no_link():
    names = dict(NAMES, B="Buildings", R="Roads")
    spatial = dict(id="m1.w1", kind="spatial", layer_id="D", title="Zone", mode="multiple_selection", key="id",
                   chosen=[1], targets=[dict(layer_id="B", layer_name="Buildings"), dict(layer_id="R", layer_name="Roads"),
                                        dict(layer_id="X", layer_name="Gone")])
    panels_of = lambda *rows: [dict(id="m1", title="A", place=TOP, rows=list(rows)),  # noqa: E731
                               dict(id="m2", title="B", place=BOTTOM, rows=[row(1, "values", "P", "type", "m2")])]
    found = build(panels_of(spatial, row(2, "stat", "V")), {"m1": "m2"}, names, links_of)
    zone = found.node("m1", "m1.w1")
    assert (zone.acts, zone.also, zone.targets) == (True, (), ("B", "R"))  # a layer gone is not drawn
    assert followed(found, zone) == ["B", "R"] and touched(found, zone) == ["D", "B", "R"]
    assert carried(found, zone) == set()  # by where they stand: no link is followed
    assert found.apart == {"m1", "m2"}  # QGIS alone reads the duo: what its other widgets choose follows no link
    assert followed(found, found.node("m2", "m2.w1")) == [] and carried(found, found.node("m2", "m2.w1")) == set()
    wires = {wire.layer: wire for wire in place(found, 1200).wires if wire.row == "m1.w1"}
    assert sorted(wires) == ["B", "D", "R"] and all(wire.acts for wire in wires.values())
    # Switched off, it filters nothing: it says what it would read, and the duo follows its links again
    off = build(panels_of(dict(spatial, on=False), row(2, "stat", "V")), {"m1": "m2"}, names, links_of)
    zone = off.node("m1", "m1.w1")
    assert (zone.acts, zone.also, zone.targets) == (False, ("B", "R"), ()) and followed(off, zone) == []
    assert off.apart == frozenset() and followed(off, off.node("m2", "m2.w1")) == ["V"]
    assert not any(wire.acts for wire in place(off, 1200).wires if wire.row == "m1.w1")
    # One that chooses nothing yet leaves the duo to the links
    idle = build(panels_of(dict(spatial, chosen=[]), row(2, "stat", "V")), {"m1": "m2"}, names, links_of)
    assert idle.apart == frozenset() and followed(idle, idle.node("m2", "m2.w1")) == ["V"]
    # Beside a list of its layer, it acts by what the list chooses (core/modules/shared_choice.py), not by its own
    listed = dict(row(3, "values", "D", "name"), values=["a", "b"], chosen=["a"])
    read = build(panels_of(dict(spatial, chosen=[]), listed), {"m1": "m2"}, names, links_of)
    assert read.apart == {"m1", "m2"}
    unread = build(panels_of(spatial, dict(listed, chosen=["a", "b"])), {"m1": "m2"}, names, links_of)
    assert unread.apart == frozenset()


def test_a_duo_is_about_what_the_panels_find_with_the_widgets_the_map_does_not_draw():
    # Only widgets that lead to others: the lowest of the layers chosen in, the one chosen on the map too
    rows = [row(1, "values", "D", "name"), dict(id="m1.w2", kind="map_choice", layer_id="P", field="id", chosen=[1])]
    found = build([dict(id="m1", title="A", place=TOP, rows=rows)], {}, NAMES, links_of)
    assert [node.row for node in found.bands()[0].nodes] == ["m1.w1"] and found.subjects == {"m1": "P"}
    # A raster is read, and no duo is about it: the panels filter the layers of features
    names = dict(NAMES, X="Relief")
    rows = [row(1, "stat", "X"), row(2, "stat", "X"), row(3, "stat", "P")]
    panel = [dict(id="m1", title="A", place=TOP, rows=rows)]
    assert build(panel, {}, names, links_of).subjects == {"m1": "X"}
    assert build(panel, {}, names, links_of, filtered=["D", "P", "V", "T"]).subjects == {"m1": "P"}


def overlap(one, other):
    return (one[0] < other[0] + other[2] and other[0] < one[0] + one[2]
            and one[1] < other[1] + other[3] and other[1] < one[1] + one[3])


@pytest.mark.parametrize("width", [0, relations_map.LEAST_WIDTH, 1100, 1900])
def test_nothing_of_the_map_stands_on_anything_else(width):
    found = drawn()
    plan = place(found, width)
    wide, tall = plan.size
    assert wide == max(width, relations_map.LEAST_WIDTH)
    boxes = [*plan.bands.values(), *plan.cards.values()]
    assert all(x >= 0 and y >= 0 and x + w <= wide and y + h <= tall for x, y, w, h in boxes), (plan.size, boxes)
    assert not [(one, other) for index, one in enumerate(boxes) for other in boxes[index + 1:] if overlap(one, other)]
    assert plan.bands["m1"][0] < plan.cards["P"][0] < plan.bands["m2"][0]  # upper panel, layers, lower panel
    assert plan.bands["m1"][1] == plan.bands["m2"][1] and plan.bands["m1"][3] == plan.bands["m2"][3]  # one band
    assert plan.bands["m3"][0] == plan.bands["m2"][0] and plan.bands["m4"][0] == plan.bands["m1"][0]  # alone: its side
    assert plan.cards["D"][1] < plan.cards["P"][1] < plan.cards["V"][1]
    assert len({card[0] for card in plan.cards.values()}) == 1  # one column
    for (panel, _row), (x, y, w, h) in plan.nodes.items():
        band = plan.bands[panel]
        assert band[0] < x and x + w < band[0] + band[2] and band[1] < y and y + h <= band[1] + band[3]


def test_with_panels_on_one_side_only_the_layers_stand_at_the_other_edge():
    # 23/12/2026: at 1 600 px the layers stood in the middle, the panels at the right, the left 40 % of the map empty
    def lone(side):
        return build([dict(id="m1", title="Places", place=side, rows=[row(1, "values", "D", "name"), row(2, "stat", "P")]),
                      dict(id="m3", title="Visits", place=side, rows=[row(1, "values", "V", "status", "m3")])],
                     {}, NAMES, links_of)
    for width in (relations_map.LEAST_WIDTH, 1600):
        right = place(lone(BOTTOM), width)
        assert {card[0] for card in right.cards.values()} == {relations_map.EDGE}  # at the left edge, as a panel
        assert {band[0] for band in right.bands.values()} == {width - relations_map.EDGE - relations_map.SIDE}
        wire = next(wire for wire in right.wires if (wire.panel, wire.row) == ("m1", "m1.w1"))
        card = right.cards["D"]
        assert wire.end[0] == card[0] + card[2] and wire.start[0] == right.nodes["m1", "m1.w1"][0]
        assert wire.start[0] - wire.end[0] == width - 2 * relations_map.EDGE - relations_map.SIDE - card[2] \
            + relations_map.PAD  # the whole width of the map between them
        left = place(lone(TOP), width)
        assert {band[0] for band in left.bands.values()} == {relations_map.EDGE}
        ends = {card[0] + card[2] for card in left.cards.values()}
        assert len({card[0] for card in left.cards.values()}) == 1  # one column
        assert max(ends) == width - relations_map.EDGE - relations_map.AISLE  # the room of a link around them kept
        boxes = [*left.bands.values(), *left.cards.values(), *right.bands.values()]
        assert all(x >= 0 and x + w <= width for x, _y, w, _h in boxes)
    both = place(drawn(), 1600)  # panels on both sides: the layers in the middle, as before
    card = both.cards["P"]
    assert abs((card[0] + card[2] / 2) - 800) <= 1
    none = place(build([], {}, NAMES, links_of), 1600)
    assert none.cards == {}


def test_the_layers_at_the_left_edge_leave_the_room_the_keys_of_their_links_ask():
    five = graph(SHAPES["five links between two layers"], sides=(BOTTOM, BOTTOM))
    plan = place(five, 1600)
    labels = [bond.label for bond in plan.bonds]
    column = {card[0] for card in plan.cards.values()}
    assert min(label[0] for label in labels) == relations_map.EDGE and len(column) == 1  # the leftmost key at the edge
    assert relations_map.EDGE < min(column) < 800 - relations_map.CARD // 2  # moved right by that, not to the middle
    assert place(five, 1600) == plan  # the same at each reading
    one = place(graph(SHAPES["one child"], sides=(BOTTOM, BOTTOM)), 1600)
    assert {card[0] for card in one.cards.values()} == {relations_map.EDGE}  # nothing asks for room: at the edge


def test_a_panel_of_the_panels_window_is_told_so():
    found = build(panels(), {"m1": "m2"}, NAMES, links_of, windowed=["m2", "m3", "m9"])
    assert {band.panel: band.windowed for band in found.bands()} == {"m1": False, "m2": True, "m3": True, "m4": False}
    assert [band.side for band in found.bands()] == [TOP, BOTTOM, BOTTOM, TOP]  # where it stands on the map: unchanged
    assert not any(band.windowed for band in drawn().bands())
    assert place(found, 1200) == place(drawn(), 1200)  # named another way, drawn at the same place


def test_a_wire_goes_from_the_side_of_its_widget_to_the_field_it_reads():
    found = drawn()
    plan = place(found, 1200)
    wires = {(wire.panel, wire.row): wire for wire in plan.wires}
    assert set(wires) == {("m1", "m1.w1"), ("m1", "m1.w2"), ("m2", "m2.w1"), ("m2", "m2.w2"), ("m3", "m3.w1"),
                          ("m3", "m3.w2"), ("m3", "m3.w3")}
    left, right = wires["m1", "m1.w1"], wires["m2", "m2.w1"]
    node, field = plan.nodes["m1", "m1.w1"], plan.fields["D", "name"]
    assert left.start == (node[0] + node[2], node[1] + node[3] // 2)
    assert left.end == (field[0], field[1] + field[3] // 2) and left.acts
    card, field = plan.cards["P"], plan.fields["P", "type"]
    assert right.start[0] == plan.nodes["m2", "m2.w1"][0] and right.end == (card[0] + card[2], field[1] + field[3] // 2)
    count = wires["m1", "m1.w2"]  # the features of the layer: to its head
    assert plan.cards["P"][1] < count.end[1] < plan.cards["P"][1] + relations_map.CARD_HEAD and not count.acts


def test_a_widget_that_tells_of_another_layer_has_a_wire_to_it_too_which_only_shows_it():
    found = build([dict(id="m1", title="A", place=TOP, rows=[
        row(1, "record", "P", key="id", related=dict(layer_id="V", layer_name="Visits", fields=["day"]))])],
        {}, NAMES, links_of)
    plan = place(found, 1200)
    assert [(wire.layer, wire.acts) for wire in plan.wires] == [("P", True), ("V", False)]  # a feature picked chooses
    own, other = plan.wires
    assert own.start == other.start and other.end[0] == plan.cards["V"][0]
    assert plan.cards["V"][1] < other.end[1] < plan.cards["V"][1] + relations_map.CARD_HEAD


def test_a_link_goes_straight_down_from_a_layer_to_the_one_under_it():
    plan = place(drawn(), 1200)
    bonds = {(bond.link.parent, bond.link.child): bond for bond in plan.bonds}
    assert set(bonds) == {("D", "P"), ("P", "V")}
    bond = bonds["D", "P"]
    upper, under = plan.cards["D"], plan.cards["P"]
    (x1, y1), (x2, y2) = bond.path
    assert x1 == x2 and upper[0] < x1 < upper[0] + upper[2] and (y1, y2) == (upper[1] + upper[3], under[1])
    x, y, wide, tall = place(drawn(), 1200, lambda link: 90).bonds[0].label  # its key on its line, at its middle
    assert (x + wide // 2, wide, tall) == (x1, 90, relations_map.PILL) and y1 < y and y + tall < y2
    assert y + tall // 2 == (y1 + y2) // 2
    assert bond.label[2] == relations_map.LABEL  # the widest, when nothing says how wide its key is


def tree():
    """Districts over places and trees, visits and reviews under the places, stops under the visits."""
    names = dict(NAMES, R="Reviews", S="Stops")
    links = [Link("D", "id", "P", "district"), Link("D", "id", "T", "district"), Link("P", "id", "V", "place"),
             Link("P", "id", "R", "place"), Link("V", "id", "S", "visit")]
    rows = [row(index, "stat", layer) for index, layer in enumerate("TRSVPD")]
    return build([dict(id="m1", title="All", place=TOP, rows=rows)], {}, names,
                 lambda layers: [link for link in links if link.parent in layers and link.child in layers])


def test_the_layers_are_read_as_a_tree_each_one_followed_by_those_under_it():
    assert [card.layer for card in tree().cards] == ["D", "P", "V", "S", "R", "T"]


@pytest.mark.parametrize("width", [relations_map.LEAST_WIDTH, 1400])
def test_a_link_over_other_layers_passes_at_their_right_and_crosses_nothing(width):
    plan = place(tree(), width)
    bonds = {(bond.link.parent, bond.link.child): bond for bond in plan.bonds}
    for (parent, child), bond in bonds.items():
        (x, top), (same, bottom) = bond.path
        assert x == same and top == plan.cards[parent][1] + plan.cards[parent][3] and bottom == plan.cards[child][1]
        for end in (parent, child):  # it leaves one layer and reaches the other
            assert plan.cards[end][0] < x < plan.cards[end][0] + plan.cards[end][2], (parent, child, end)
        for layer, card in plan.cards.items():  # and no layer stands on its way
            if top < card[1] < bottom and layer != child:
                assert x > card[0] + card[2], (parent, child, layer)
    lines = sorted({bonds[pair].path[0][0] for pair in (("D", "T"), ("P", "R"))})
    assert len(lines) == 2 and bonds["D", "T"].path[0][0] == lines[1]  # the longer one further right
    assert plan.cards["V"][2] < plan.cards["R"][2] < plan.cards["D"][2]  # narrower under two links than under one
    assert all(card[2] >= relations_map.CARD_LEAST for card in plan.cards.values())
    aside = bonds["P", "R"]  # its key ends on its line, just above the layer it reaches
    x, y, wide, tall = aside.label
    assert x + wide == aside.path[0][0] + 10 and y + tall // 2 == plan.cards["R"][1] - relations_map.LEVEL_GAP // 2


def test_a_second_link_to_a_layer_goes_around_the_layers_and_a_layer_linked_to_itself_has_no_line():
    links = [Link("D", "id", "P", "district"), Link("P", "id", "V", "place"), Link("D", "id", "V", "district"),
             Link("P", "id", "P", "parent")]
    found = build([dict(id="m1", title="All", place=TOP, rows=[row(1, "stat", "D"), row(2, "stat", "P"),
                                                                 row(3, "stat", "V")])], {}, NAMES,
                  lambda layers: [link for link in links if link.parent in layers and link.child in layers])
    assert [field.name for field in found.cards[1].fields if field.key] == ["district", "id", "parent"]
    plan = place(found, 1200)
    assert [(bond.link.parent, bond.link.child, len(bond.path)) for bond in plan.bonds] == [
        ("D", "P", 2), ("P", "V", 2), ("D", "V", 4)]
    around = plan.bonds[2]
    right = max(card[0] + card[2] for card in plan.cards.values())
    assert around.path[1][0] == around.path[2][0] > right and around.path[0][0] == plan.cards["D"][0] + plan.cards["D"][2]
    assert around.path[1][0] < 1200 - relations_map.EDGE  # at the right of the layers, in the map: no panel there
    both = build([dict(id="m1", title="All", place=TOP, rows=[row(1, "stat", "D"), row(2, "stat", "P")]),
                  dict(id="m2", title="Low", place=BOTTOM, rows=[row(1, "stat", "V", module="m2")])], {}, NAMES,
                 lambda layers: [link for link in links if link.parent in layers and link.child in layers])
    around = place(both, 1200).bonds[2]
    assert around.path[1][0] < 1200 - relations_map.EDGE - relations_map.SIDE  # before the panels of the right
    assert around.label[0] + around.label[2] == around.path[1][0] + 10  # its key ends on its line
    assert not overlap(around.label, plan.bonds[0].label) and not overlap(around.label, plan.bonds[1].label)


def graph(links, layers=None, guessed=(), sides=(TOP, BOTTOM)):
    """A panel that counts each layer of ``links`` and of the links ``guessed``, and one that chooses in the last:
    a duo, the first at the left and the second at the right; or both on one side (``sides``), each alone."""
    layers = layers or list(dict.fromkeys(name for link in (*links, *guessed) for name in (link.parent, link.child)))
    rows = [row(index, "stat", layer) for index, layer in enumerate(layers)]
    return build([dict(id="m1", title="All", place=sides[0], rows=rows),
                  dict(id="m2", title="Low", place=sides[1], rows=[row(1, "values", layers[-1], "name", "m2")])],
                 {"m1": "m2"} if sides == (TOP, BOTTOM) else {}, {layer: layer for layer in layers},
                 lambda asked: [link for link in links if link.parent in asked and link.child in asked],
                 guessed_of=lambda asked: [link for link in guessed if link.parent in asked and link.child in asked])


def star(children):
    return [Link("A", "id", f"C{number:02d}", "a") for number in range(children)]


CHAIN = [Link(one, "id", other, "up") for one, other in zip("ABCDEFG", "BCDEFGH")]
SHAPES = {
    "one child": star(1), "two children": star(2), "four children": star(4), "eight children": star(8),
    "eleven children": star(11), "fourteen children": star(14),
    "two parents, the far one first": [Link("D", "id", "V", "district"), Link("D", "id", "P", "district"),
                                       Link("P", "id", "V", "place")],
    "a diamond": [Link("A", "id", "B", "a"), Link("A", "id", "C", "a"), Link("B", "id", "D", "b"),
                  Link("C", "id", "D", "c")],
    "a loop": [Link("A", "id", "B", "a"), Link("B", "id", "C", "b"), Link("C", "id", "A", "c")],
    "seven links around": CHAIN + [Link("A", "id", other, "top") for other in "CDEFGH"] + [Link("B", "id", "H", "b")],
    "stars under a star": star(3) + [Link("C00", "id", f"E{number}", "c") for number in range(4)]
    + [Link("C01", "id", f"F{number}", "c") for number in range(3)],
    "three links between two layers": [Link("P", "id", "T", "origin"), Link("P", "id", "T", "destination"),
                                       Link("T", "id", "P", "last_trip")],
    "five links between two layers": [Link("P", "id", "T", f"key_{number}") for number in range(5)],
    "a layer under a loop, read first": [Link("B", "id", "C", "b"), Link("A", "id", "B", "a"), Link("B", "id", "A", "b")],
    "reviews of a place and of its district": [
        Link("D", "id", "P", "district"), Link("P", "id", "V", "place"), Link("V", "id", "S", "visit"),
        Link("P", "id", "R", "place"), Link("D", "id", "R", "district")],
    "links both ways": [Link("D", "id", "C", "a"), Link("B", "id", "A", "b"), Link("A", "id", "D", "c"),
                        Link("D", "id", "A", "c")],
}
ORDERS = {"a layer under a loop, read first": ["C", "A", "B"], "links both ways": ["B", "C", "A", "D"]}


@pytest.mark.parametrize("label_wide", [60, 120, relations_map.LABEL])
@pytest.mark.parametrize("width", [0, relations_map.LEAST_WIDTH, 972, 1400, 1900])
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_whatever_the_links_no_link_crosses_a_layer_and_each_one_reaches_its_two(shape, width, label_wide):
    drawn_cleanly(graph(SHAPES[shape], ORDERS.get(shape)), shape, width, label_wide)


@pytest.mark.parametrize("label_wide", [60, relations_map.LABEL])
@pytest.mark.parametrize("width", [0, 972, 1600])
@pytest.mark.parametrize("sides", [(BOTTOM, BOTTOM), (TOP, TOP)])
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_with_panels_on_one_side_only_the_links_are_drawn_as_cleanly(shape, sides, width, label_wide):
    drawn_cleanly(graph(SHAPES[shape], ORDERS.get(shape), sides=sides), shape, width, label_wide)


def drawn_cleanly(found, shape, width, label_wide):
    """No link of ``found`` crosses a layer, each one reaches its two, no key stands on another one or on a layer."""
    plan = place(found, width, lambda link: label_wide)
    wide, tall = plan.size
    assert wide == max(width, least_width(found)) and least_width(found) >= relations_map.LEAST_WIDTH
    cards = plan.cards
    at_left, at_right = (any(pair[index] is not None for pair in found.duos) for index in (0, 1))
    # Between the panels; on a side without one, up to the edge of the map
    inner = relations_map.EDGE + (relations_map.SIDE if at_left else -1)
    outer = wide - relations_map.EDGE - (relations_map.SIDE if at_right else -1)
    assert all(card[2] >= relations_map.CARD_LEAST and inner < card[0] and card[0] + card[2] < outer
               for card in cards.values()), cards
    boxes = [*plan.bands.values(), *cards.values()]
    assert all(x >= 0 and y >= 0 and x + w <= wide and y + h <= tall for x, y, w, h in boxes)
    assert not [(one, other) for index, one in enumerate(boxes) for other in boxes[index + 1:] if overlap(one, other)]
    rightmost = max(card[0] + card[2] for card in cards.values())
    for bond in plan.bonds:
        parent, child = cards[bond.link.parent], cards[bond.link.child]
        if len(bond.path) == 2:  # straight down
            (x, top), (same, bottom) = bond.path
            assert x == same and (top, bottom) == (parent[1] + parent[3], child[1]) and top < bottom, bond.link
            for end in (parent, child):
                assert end[0] < x < end[0] + end[2], (bond.link, end)
            for layer, card in cards.items():
                if top < card[1] < bottom and layer != bond.link.child:
                    assert x > card[0] + card[2], (bond.link, layer)
        else:  # around the layers
            first, turn, back, last = bond.path
            assert turn[0] == back[0] and first[1] == turn[1] and back[1] == last[1]
            assert rightmost < turn[0] < outer, bond.link
            assert first[0] == parent[0] + parent[2] and parent[1] < first[1] < parent[1] + relations_map.CARD_HEAD // 2
            assert last[0] == child[0] + child[2] and child[1] < last[1] < child[1] + relations_map.CARD_HEAD // 2
            assert not any(wire.end in (first, last) for wire in plan.wires)  # not where a wire of a panel ends
    around = [bond for bond in plan.bonds if len(bond.path) == 4]
    assert len({bond.path[1][0] for bond in around}) == len(around)  # each one on its own line
    for layer in cards:  # and up to three of them leave a layer each at its own height
        arms = [point[1] for bond in around for name, point in ((bond.link.parent, bond.path[0]),
                                                                 (bond.link.child, bond.path[3])) if name == layer]
        assert len(set(arms)) == min(len(arms), 3), (layer, arms)
    labels = [bond.label for bond in plan.bonds]
    assert all(label[2:] == (label_wide, relations_map.PILL) for label in labels)
    assert all(label[0] + label[2] <= wide for label in labels), labels
    if at_left != at_right and wide >= 1600:  # the layers at an edge of a map with room: no key out of it
        assert all(label[0] >= relations_map.EDGE for label in labels), labels
    assert not [(one, other) for index, one in enumerate(labels) for other in labels[index + 1:] if overlap(one, other)]
    assert not [(one, card) for one in labels for card in cards.values() if overlap(one, card)]
    for bond in plan.bonds:  # the key of a link is said on its own line, or ends on it; a guessed one takes what is left
        x, _y, wide, _tall = bond.label
        line = bond.path[0][0] if len(bond.path) == 2 else bond.path[1][0]
        assert x <= line <= x + wide + 10 or bond.guessed or shape in ("three links between two layers",
                                                                       "five links between two layers"), bond.link
    # No layer above one of those it depends on, but in a loop of links
    assert all(cards[link.parent][1] < cards[link.child][1] for link in found.links
               if link.child not in ancestors(found.links, link.parent)), found.cards
    # Each link once, those guessed after the others
    assert [bond.link for bond in plan.bonds] == [link for link in (*dict.fromkeys(found.links), *found.guessed)
                                                  if link.parent != link.child]
    assert [bond.guessed for bond in plan.bonds] == [bond.link in found.guessed for bond in plan.bonds]


def test_a_layer_under_two_others_stands_under_both_and_hangs_by_the_nearest():
    found = graph(SHAPES["two parents, the far one first"])
    assert [card.layer for card in found.cards] == ["D", "P", "V"]
    plan = place(found, 1200)
    assert {(bond.link.parent, bond.link.child): len(bond.path) for bond in plan.bonds} == {
        ("D", "P"): 2, ("P", "V"): 2, ("D", "V"): 4}
    diamond = graph(SHAPES["a diamond"])
    assert [card.layer for card in diamond.cards] == ["A", "B", "C", "D"]
    assert [bond.link.parent for bond in place(diamond, 1200).bonds if bond.link.child == "D"
            and len(bond.path) == 2] == ["C"]


def test_a_loop_of_links_is_drawn_from_the_first_layer_given_and_closed_around():
    found = graph(SHAPES["a loop"])
    assert [card.layer for card in found.cards] == ["A", "B", "C"]
    closing = next(bond for bond in place(found, 1200).bonds if bond.link.child == "A")
    assert len(closing.path) == 4 and closing.path[0][1] > closing.path[3][1]  # it goes back up
    # A layer under the loop does not start, whatever the panels read first: it stands under the one it depends on
    under = graph(SHAPES["a layer under a loop, read first"], ["C", "A", "B"])
    assert [card.layer for card in under.cards] == ["A", "B", "C"]
    assert {(bond.link.parent, bond.link.child): len(bond.path) for bond in place(under, 1200).bonds} == {
        ("A", "B"): 2, ("B", "C"): 2, ("B", "A"): 4}


def hidden(plan, bond):
    """The other links whose line goes down behind the label of ``bond``."""
    x, y, wide, tall = bond.label
    found = []
    for other in plan.bonds:
        line = other.path[0][0] if len(other.path) == 2 else other.path[1][0]
        low, high = sorted((other.path[0][1], other.path[-1][1]))
        if other is not bond and x <= line <= x + wide and low < y + tall and y < high:
            found.append((other.link.parent, other.link.child))
    return found


def test_the_key_of_a_link_around_the_layers_stands_where_it_hides_no_other_link():
    found = graph(SHAPES["reviews of a place and of its district"])
    assert [card.layer for card in found.cards] == ["D", "P", "V", "S", "R"]
    for label_wide in (90, 120, relations_map.LABEL):
        plan = place(found, 1300, lambda link, wide=label_wide: wide)
        bonds = {(bond.link.parent, bond.link.child): bond for bond in plan.bonds}
        around = bonds["D", "R"]
        assert len(around.path) == 4 and hidden(plan, around) == [], label_wide
        # Between the districts and the places, beside the key of the places: not on the line of the reviews
        assert plan.cards["D"][1] < around.label[1] < plan.cards["P"][1]
        assert around.label[1] > bonds["D", "P"].label[1]
        assert all(hidden(plan, bond) == [] for bond in plan.bonds)


def test_several_links_between_two_layers_say_each_its_key():
    found = graph(SHAPES["three links between two layers"])
    plan = place(found, 1300, lambda link: 120)
    labels = {bond.link.child_field: bond.label for bond in plan.bonds}
    assert sorted(labels) == ["destination", "last_trip", "origin"]
    assert labels["origin"][1] < labels["destination"][1] == labels["last_trip"][1]  # one above, two side by side
    assert not overlap(labels["destination"], labels["last_trip"])
    both = graph(SHAPES["links both ways"], ORDERS["links both ways"])
    plan = place(both, 1300, lambda link: 120)
    tops = sorted(bond.label[1] for bond in plan.bonds if len(bond.path) == 4)
    assert len(set(tops)) == len(tops) == 2  # each one in a room of its own, while one is free


def test_many_layers_under_one_make_the_map_wider_than_cut_a_layer_under_its_least():
    assert least_width(graph(star(2))) == least_width(drawn()) == relations_map.LEAST_WIDTH
    assert least_width(graph(star(4))) == relations_map.LEAST_WIDTH + relations_map.LANE
    many = graph(star(11))
    assert least_width(many) == relations_map.LEAST_WIDTH + 8 * relations_map.LANE
    plan = place(many, relations_map.LEAST_WIDTH)
    assert plan.size[0] == least_width(many)
    assert plan.cards["C00"][2] == relations_map.CARD_LEAST < plan.cards["C10"][2] == plan.cards["A"][2]
    lines = sorted(bond.path[0][0] for bond in plan.bonds if bond.link.child != "C00")  # those in a lane
    assert len(lines) == 10 and len(set(lines)) == 10
    # More links around the layers than the room beside them holds: that room grows, each link on its own line
    names = "ABCDEFGHIJKL"
    links = [Link(one, "id", other, "up") for one, other in zip(names, names[1:])]
    links += [Link("A", "id", other, "top") for other in names[2:]]
    around = graph(links)
    assert least_width(around) == 2 * (relations_map.EDGE + relations_map.SIDE + 11 * relations_map.AROUND) \
        + relations_map.CARD_LEAST > relations_map.LEAST_WIDTH
    plan = place(around, 0)
    lines = [bond.path[1][0] for bond in plan.bonds if len(bond.path) == 4]
    assert len(set(lines)) == 10 and max(lines) < plan.size[0] - relations_map.EDGE - relations_map.SIDE


def test_a_long_chain_of_links_is_hung_without_a_call_into_itself():
    names = [f"L{number}" for number in range(3000)]
    links = [Link(one, "id", other, "up") for one, other in zip(names, names[1:])]
    placed, hangs = relations_map._hang(names, links)
    assert placed == names and len(hangs) == 2999 and hangs["L1"] == links[0]


def test_a_project_without_a_panel_or_without_a_layer_draws_nothing():
    empty = build([], {}, NAMES, links_of)
    assert empty.duos == () and empty.cards == () and place(empty, 900).bonds == []
    assert place(empty, 900).size == (900, relations_map.EDGE)
    alone = build([dict(id="m1", title="A", place=TOP, rows=[])], {}, {}, links_of)
    assert alone.cards == () and place(alone, 900).bands["m1"][3] == relations_map.HEAD + relations_map.FOOT


# --- links only guessed (the mockup: dotted, « field ? », a click confirms them) ------------------------------------

GUESS = Link("D", "name", "S", "district")  # the stops bear the name of their district: nothing declares it


def with_stops(guessed, links=LINKS, first=None):
    """Districts over places over visits, and stops a duo counts; ``guessed`` between the layers it reads (None: no
    guess asked)."""
    names = dict(NAMES, S="Stops")
    rows = [row(1, "values", "D", "name"), row(2, "stat", "P"), row(3, "values", "S", "line")]
    if first is not None:
        rows.insert(0, row(9, "stat", first))
    panels_of = [dict(id="m1", title="Districts", place=TOP, rows=rows),
                 dict(id="m2", title="Visits", place=BOTTOM, rows=[row(1, "values", "V", "status", "m2")])]
    asked = []

    def guessed_of(layers):
        asked.append(sorted(layers))
        return [link for link in guessed if link.parent in layers and link.child in layers]
    return build(panels_of, {"m1": "m2"}, names, lambda layers: [
        link for link in links if link.parent in layers and link.child in layers],
        guessed_of=guessed_of if guessed is not None else None), asked


def test_a_guessed_link_is_drawn_apart_and_changes_nothing_the_panels_follow():
    found, asked = with_stops([GUESS])
    plain = with_stops(None)[0]
    assert found.guessed == (GUESS,) and asked == [["D", "P", "S", "V"]]  # asked once, for the layers drawn
    assert found._replace(guessed=()) == plain  # the same cards, links, subjects
    assert GUESS not in found.links and not any(field.key for card in found.cards if card.layer == "S"
                                                for field in card.fields)
    for node in (node for band in found.bands() for node in band.nodes):
        assert followed(found, node) == followed(plain, node) and carried(found, node) == carried(plain, node)
        assert touched(found, node) == touched(plain, node)
    district = found.node("m1", "m1.w1")
    assert "S" not in followed(found, district)  # a district chosen does not reach the stops by a guess
    plan = place(found, 1200)
    assert [(bond.link, bond.guessed) for bond in plan.bonds] == [(LINKS[0], False), (LINKS[1], False), (GUESS, True)]
    assert relations_map.Bond(GUESS, (), (0, 0, 0, 0)).guessed is False  # a link of the project by default
    # Once the project declares it, it is a link as the others: followed, its key among the fields
    confirmed = with_stops([GUESS], LINKS + [GUESS])[0]
    assert confirmed.guessed == () and GUESS in confirmed.links and "S" in followed(confirmed, district)


def test_a_guessed_link_between_two_linked_layers_or_a_second_one_between_two_layers_is_left_out():
    other = Link("D", "code", "S", "district_code")
    guessed = [Link("D", "code", "P", "district_code"), Link("P", "district", "D", "id"),  # already linked
               GUESS, other,  # a second one between the districts and the stops
               Link("D", "name", "T", "district"),  # the trees: not drawn
               Link("S", "id", "S", "next")]  # a layer to itself
    found = with_stops(guessed)[0]
    assert found.guessed == (GUESS,)
    assert with_stops([other, GUESS])[0].guessed == (other,)  # the first one given
    assert with_stops([])[0].guessed == () and build([], {}, NAMES, links_of, guessed_of=lambda layers: [GUESS]).guessed == ()


def test_the_guesses_are_asked_for_one_layer_or_none_too():
    """Third review of 29/12/2026, A: a panel taken away left one layer, nothing told so to what waited for the links of
    the two (adapters/modules/ready_duos.py ``guessed_between``), and the map read itself ten times a second."""
    asked = []
    for rows, layers in (([row(1, "values", "D", "name")], ["D"]), ([], [])):
        drawn = build([dict(id="m1", title="A", place=TOP, rows=rows)], {}, NAMES, links_of,
                      guessed_of=lambda read: asked.append(list(read)) or ())
        assert asked.pop() == layers and drawn.guessed == ()


def test_a_layer_only_a_guessed_link_holds_stands_under_the_layer_it_would_be_linked_to():
    found = with_stops([GUESS], first="S")[0]  # the stops read first: alone, they would stand at the top
    assert [card.layer for card in found.cards] == ["S", "D", "P", "V"]  # what the panels follow keeps its order
    plan = place(found, 1200)
    assert plan.cards["D"][1] < plan.cards["P"][1] < plan.cards["V"][1]
    assert plan.cards["D"][1] < plan.cards["S"][1]
    bond = next(bond for bond in plan.bonds if bond.guessed)
    (x, top), (same, bottom) = bond.path  # straight down from the districts, beside the layers between
    assert x == same and top == plan.cards["D"][1] + plan.cards["D"][3] and bottom == plan.cards["S"][1]
    for layer, card in plan.cards.items():
        if top < card[1] < bottom:
            assert x > card[0] + card[2], layer
    drawn_cleanly(found, "stops", 1200, 120)


def test_a_guessed_link_that_would_close_a_loop_or_hang_a_layer_twice_goes_around_the_layers():
    chain = [Link("A", "id", "B", "a"), Link("B", "id", "C", "b")]
    back = Link("C", "id", "A", "c")  # the first layer under the last: a loop
    found = graph(chain, guessed=[back])
    plan = place(found, 1200)
    assert [card.layer for card in found.cards] == ["A", "B", "C"]
    assert plan.cards["A"][1] < plan.cards["B"][1] < plan.cards["C"][1]
    bond = plan.bonds[-1]
    assert bond.guessed and len(bond.path) == 4 and bond.path[0][1] > bond.path[3][1]  # around, back up
    over = Link("A", "code", "C", "a_code")  # the last layer hangs by the link of the project already
    bond = place(graph(chain, guessed=[over]), 1200).bonds[-1]
    assert bond.guessed and len(bond.path) == 4
    twice = [Link("A", "id", "X", "a"), Link("B", "id", "X", "b")]  # one layer, two guesses: it hangs by the first
    plan = place(graph(chain, guessed=twice), 1200)
    assert [len(bond.path) for bond in plan.bonds if bond.guessed] == [2, 4]
    for guessed in ([back], [over], twice):
        for width in (0, 1400):
            drawn_cleanly(graph(chain, guessed=guessed), "guessed", width, 120)


GUESSED_SHAPES = {
    "a layer under a loop by a guess": (SHAPES["a loop"], [Link("C", "id", "X", "c")]),
    "a star and its guesses": (star(4), [Link("C00", "id", "G0", "c"), Link("C01", "id", "G1", "c"),
                                         Link("G0", "id", "G2", "g")]),
    "a guess beside a key": (SHAPES["two parents, the far one first"], [Link("D", "code", "X", "d")]),
    "guesses only": ([], [Link("A", "id", "B", "a"), Link("B", "id", "C", "b"), Link("C", "id", "A", "c")]),
}


@pytest.mark.parametrize("width", [0, 1400])
@pytest.mark.parametrize("shape", sorted(GUESSED_SHAPES))
def test_whatever_the_guesses_no_link_crosses_a_layer_and_each_one_reaches_its_two(shape, width):
    links, guessed = GUESSED_SHAPES[shape]
    found = graph(links, guessed=guessed)
    assert set(found.guessed) == set(guessed)
    drawn_cleanly(found, shape, width, 120)


def _key(parent, field, child):
    return Link(parent, field, child, "k" + parent)


# Keys of the project a guessed key pushed off their lines, and maps the review of 18/12/2026 drew at random
CROWDED = [
    (["A", "B", "C", "D"], [_key("D", "id0", "B"), _key("C", "id1", "D"), _key("C", "id0", "D"), _key("B", "id0", "D"),
                            _key("A", "id1", "C")], [_key("B", "id0", "A")]),
    (["A", "B", "C"], [_key("C", "id1", "B"), _key("C", "id1", "A"), _key("B", "id1", "C"), _key("A", "id1", "C")],
     [_key("B", "id1", "A")]),
    (["A", "B", "C", "D"], [_key("A", "id0", "D"), _key("D", "id1", "A"), _key("B", "id1", "A"), _key("B", "id0", "A")],
     [_key("A", "id1", "C"), _key("D", "id0", "B")]),
    (["A", "B", "C"], [_key("B", "id1", "A"), _key("C", "id0", "A"), _key("A", "id1", "C"), _key("A", "id1", "B")],
     [_key("B", "id0", "C"), _key("A", "id0", "B")]),
]


@pytest.mark.parametrize("width", [0, 1400])
@pytest.mark.parametrize("case", range(len(CROWDED)))
def test_a_guessed_key_takes_the_room_the_keys_of_the_project_leave(case, width):
    layers, links, guessed = CROWDED[case]
    for found in (graph(links, layers), graph(links, layers, guessed)):
        drawn_cleanly(found, "crowded", width, 120)  # each key of the project on its line, with a guess or without


def test_guesses_drawn_at_random_never_change_what_the_panels_follow():
    picker = random.Random(11)
    for _run in range(400):
        layers = list("ABCDEFG"[:picker.randint(2, 7)])
        links, guessed = [], []
        for _link in range(picker.randint(0, 7)):
            parent, child = picker.sample(layers, 2)
            (guessed if picker.random() < 0.4 else links).append(_key(parent, f"id{picker.randint(0, 1)}", child))
        found, plain = graph(links, layers, guessed), graph(links, layers)
        assert found._replace(guessed=()) == plain
        assert not {frozenset((link.parent, link.child)) for link in found.guessed} & {
            frozenset((link.parent, link.child)) for link in found.links}
        plan = place(found, 1200)
        shown = sorted(plan.cards, key=lambda layer: plan.cards[layer][1])  # the layers as the map shows them
        for node in (node for band in found.bands() for node in band.nodes):
            assert sorted(followed(found, node)) == sorted(followed(plain, node))
            assert carried(found, node) == carried(plain, node)
            assert followed(found, node) == [layer for layer in shown if layer in followed(found, node)]  # its order
        assert sorted(bond.link for bond in plan.bonds if bond.guessed) == sorted(found.guessed)
        for bond in plan.bonds:
            if bond.guessed and len(bond.path) == 2:  # one a layer hangs by goes down to it
                assert plan.cards[bond.link.parent][1] < plan.cards[bond.link.child][1], (links, guessed)
        try:
            for width in (0, 1400):
                drawn_cleanly(plain, "random", width, 120)
        except AssertionError:
            continue  # a map the links of the project crowd by themselves (three between two layers)
        for width in (0, 1400):
            drawn_cleanly(found, "random", width, 120)


def _plan():
    drawn = build(panels(), {"m1": "m2"}, NAMES, links_of)
    return drawn, place(drawn, 1100)


def test_a_card_gets_lines_more_its_fold_and_the_layers_under_it_go_down():
    drawn, plan = _plan()
    more = place(drawn, 1100, more=lambda layer: 3 if layer == "D" else 0)
    x, y, wide, tall = plan.cards["D"]
    assert more.cards["D"] == (x, y, wide, tall + 3 * relations_map.FIELD)
    assert more.cards["P"][1] == plan.cards["P"][1] + 3 * relations_map.FIELD
    assert more.fields == plan.fields or all(more.fields[key][1] >= plan.fields[key][1] for key in plan.fields)


def test_what_stands_under_a_point_a_band_a_layer_or_nothing():
    drawn, plan = _plan()
    x, y, wide, tall = plan.bands["m2"]
    assert relations_map.at(plan, x + 5, y + tall - 2) == ("band", "m2")
    card = plan.cards["P"]
    assert relations_map.at(plan, card[0] + 3, card[1] + 3) == ("card", "P")
    assert relations_map.at(plan, 2, 2) == ("", "")
    assert relations_map.at(plan, x + wide + 1, y + 1) != ("band", "m2")


def test_a_point_just_beside_a_band_or_a_layer_is_not_clear_of_them():
    _drawn, plan = _plan()
    x, y, wide, tall = plan.bands["m2"]
    card = plan.cards["P"]
    assert not relations_map.clear_of(plan, x + 5, y + 5, 12)  # on it
    assert not relations_map.clear_of(plan, x + wide + 5, y + 5, 12)  # beside it, missed by a few pixels
    assert not relations_map.clear_of(plan, card[0] - 5, card[1] + 5, 12)
    assert relations_map.clear_of(plan, x + wide + 5, y + 5, 0) == (relations_map.at(plan, x + wide + 5, y + 5)
                                                                   == ("", ""))
    width, height = plan.size
    far = [(px, py) for px in range(0, width, 8) for py in range(0, height + 40, 8)
           if relations_map.at(plan, px, py) == ("", "") and relations_map.clear_of(plan, px, py, 12)]
    assert far  # room enough between them for a new panel
    for px, py in far:
        assert all(not (left - 12 <= px < left + w + 12 and top - 12 <= py < top + t + 12)
                   for left, top, w, t in (*plan.bands.values(), *plan.cards.values()))


def test_a_widget_dropped_in_a_band_takes_the_place_its_middle_is_under():
    drawn, plan = _plan()
    first = plan.nodes["m2", "m2.w1"]
    second = plan.nodes["m2", "m2.w2"]
    assert relations_map.insertion(plan, drawn, "m2", first[1]) == 0
    assert relations_map.insertion(plan, drawn, "m2", first[1] + first[3] // 2 + 1) == 1
    assert relations_map.insertion(plan, drawn, "m2", second[1] + second[3]) == 2
    assert relations_map.insertion(plan, drawn, "gone", 0) == 0
