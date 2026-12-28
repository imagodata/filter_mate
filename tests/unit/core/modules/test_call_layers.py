"""The layers a call of the agent on the custom panels makes them filter, without naming them (2026-12-27: a layer
protected from the agent was filtered through a panel that filters directly)."""
import pytest

from core.modules import kinds, model
from core.modules.apply_plan import settings
from core.modules.call_layers import chooses, filtered
from core.modules.spatial import make_spatial

pytestmark = pytest.mark.unit


def _row(row_id, kind, layer, **more):
    entry = dict(id=row_id, kind=kind, layer_id=layer, layer_name=layer, field="n", title="")
    return kinds.get(kind).make(entry, **more)


def _range(row_id, layer, low=4):
    return dict(_row(row_id, "range", layer, minimum=0, maximum=10), low=low)


def _spatial(row_id, source, *targets, **more):
    row = make_spatial(dict(id=row_id, kind="spatial", layer_id=source, layer_name=source, title="", field=""),
                       key="id", targets=[dict(layer_id=name, layer_name=name) for name in targets], **more)
    return dict(row, chosen=[1])


def _panel(panel_id, *rows, **more):
    return dict(model.make_module([], panel_id.upper()), id=panel_id, rows=list(rows), **more)


@pytest.fixture
def panels():
    """m1 applies a range on roads, shows a number on cadastre and filters parcels around the zones; m2 a range on
    rivers."""
    return [_panel("m1", _range("m1.w1", "roads"), _row("m1.w2", "stat", "cadastre"),
                   _spatial("m1.w3", "zones", "parcels", filter_source=False), applied={"roads": {}}),
            _panel("m2", _range("m2.w1", "rivers"))]


def test_a_widget_that_filters_removed_makes_its_panel_filter_again(panels):
    assert filtered(panels, True, "remove_widget", {"widget_id": "m1.w1"}) == ["parcels", "roads"]
    assert filtered(panels, True, "remove_widget", {"widget_id": "m1.w3"}) == ["roads"]


def test_a_widget_that_only_shows_removed_or_remade_filters_nothing(panels):
    assert filtered(panels, True, "remove_widget", {"widget_id": "m1.w2"}) == []
    assert filtered(panels, True, "set_widget", {"widget_id": "m1.w2", "kind": "stat", "layer": "cadastre"}) == []


def test_panels_that_wait_for_filter_filter_nothing(panels):
    for name, arguments in (("remove_widget", {"widget_id": "m1.w1"}), ("split_module", {"module_id": "m1"}),
                            ("set_widget", {"widget_id": "m1.w1", "kind": "range", "layer": "roads", "field": "n"})):
        assert filtered(panels, False, name, arguments) == [], name


@pytest.mark.parametrize("arguments, layers", [
    ({"kind": "range", "layer": "roads", "field": "m"}, ["roads", "parcels"]),  # its condition is taken back
    ({"title": "Length"}, []), ({"options": {"folded": True}}, []), ({"title": "L", "options": {"height": 40}}, []),
    ({"options": {"icon": "tree"}}, []),
    ({"options": {"position": 2}}, []),  # one spatial filter: the order changes nothing
    ({"options": {"position": "last"}}, []),  # refused by the tool
])
def test_a_widget_changed_filters_again_unless_only_its_look_changes(panels, arguments, layers):
    assert filtered(panels, True, "set_widget", {"widget_id": "m1.w1", **arguments}) == layers


def test_a_spatial_filter_moved_among_others_filters_again(panels):
    panels[0]["rows"].append(_spatial("m1.w4", "parcels", "trees", filter_source=False))
    moved = {"widget_id": "m1.w4", "options": {"position": 0}}
    assert filtered(panels, True, "set_widget", moved) == ["roads", "parcels", "trees"]


def test_a_choice_given_to_a_widget_that_had_none_filters_its_panel(panels):
    panels[0]["rows"].append(_row("m1.w5", "range", "roads", minimum=0, maximum=10))
    remade = {"widget_id": "m1.w5", "kind": "pick", "layer": "roads", "field": "name"}
    assert filtered(panels, True, "set_widget", remade) == []
    chosen = dict(remade, options={"mode": "custom_selection", "expression": '"name" = \'A6\''})
    assert filtered(panels, True, "set_widget", chosen) == ["roads", "parcels"]


def test_a_split_filters_again_when_it_moves_what_filters(panels):
    def split(*widgets):
        return filtered(panels, True, "split_module",
                        {"module_id": "M1", "parts": [{"title": "Apart", "widgets": list(widgets)}]})  # by its title
    assert split("m1.w1") == ["roads", "parcels"] and split("m1.w2") == []
    assert split("m9.w1") == []  # refused by the tool
    assert filtered(panels, True, "split_module", {"module_id": "m1"}) == []  # too small: none is proposed


def test_the_option_ticked_filters_every_panel_that_waits(panels):
    for name in ("create_module", "set_module"):
        assert filtered(panels, False, name, {"module_id": "m2", "title": "x", "auto": True}) == [
            "roads", "parcels", "rivers"]
        assert filtered(panels, True, name, {"module_id": "m2", "title": "x", "auto": True}) == []  # ticked already
        assert filtered(panels, False, name, {"module_id": "m2", "title": "x", "auto": False}) == []
    panels[0]["applied_settings"] = settings(panels[0])
    assert filtered(panels, False, "set_module", {"module_id": "m2", "auto": True}) == ["rivers"]


def test_a_panel_removed_takes_its_filter_off_whatever_the_option_says(panels):
    for direct in (True, False):
        assert filtered(panels, direct, "remove_module", {"module_id": "m1"}) == ["roads"]


def test_the_panel_that_follows_the_one_changed_filters_too(panels):
    """The duo « around »: below, the layers around what the panel above keeps."""
    panels[1].update(place="bottom", duo="m1", rows=[_spatial("m2.w1", "roads", "trees", filter_source=False)])
    panels[0]["place"] = "top"
    assert filtered(panels, True, "remove_widget", {"widget_id": "m1.w1"}) == ["parcels", "roads"]  # nothing to follow
    panels[0]["rows"].append(_range("m1.w4", "roads", low=6))
    assert filtered(panels, True, "remove_widget", {"widget_id": "m1.w1"}) == ["parcels", "roads", "trees"]


def _near(given, **more):
    return dict({"widget_id": "m2.w2", "kind": "objects_alike", "layer": "photo", "options": given}, **more)


@pytest.mark.parametrize("given, kept", [({"near": 25}, 0), ({"near": 50}, 25), ({"near": 0}, 25)])
def test_keep_nearby_changed_or_taken_off_chooses_in_every_layer_of_the_panel(panels, given, kept):
    panels[1]["rows"] += [_row("m2.w2", "objects_alike", "photo", near=kept), _row("m2.w3", "stat", "cadastre")]
    assert filtered(panels, True, "set_widget", _near(given)) == ["rivers", "cadastre"]
    assert filtered(panels, False, "set_widget", _near(given)) == []


def test_keep_nearby_filters_what_the_spatial_filters_of_the_duo_do(panels):
    """What is near the objects kept is the choice of the spatial filter that starts from its layer, in this panel or in
    the other one: its targets are filtered, not the layer it only reads."""
    around = dict(_spatial("m2.w3", "buildings", "parcels", filter_source=False), chosen=[])
    panels[1].update(rows=[_row("m2.w2", "objects_alike", "photo", near=0), around], applied={"trees": {}})
    for given, kept in (({"near": 25}, 0), ({"near": 0}, 25)):
        panels[1]["rows"][0]["near"] = kept
        assert filtered(panels, True, "set_widget", _near(given)) == ["parcels", "trees"]
    panels[1].update(place="bottom", duo="m1", rows=[_row("m2.w2", "objects_alike", "photo", near=0)])
    panels[0].update(place="top", rows=[dict(around, id="m1.w1")])
    assert filtered(panels, True, "set_widget", _near({"near": 25})) == ["trees", "parcels", "roads"]


@pytest.mark.parametrize("call", [
    dict(widget_id="m2.w2", title="Like it"), dict(widget_id="m2.w2", options={"folded": True}), _near({}),
    _near({"near": 25}), _near({"likeness": 80})])
def test_keep_nearby_left_as_it_is_filters_nothing(panels, call):
    panels[1]["rows"] += [_row("m2.w2", "objects_alike", "photo", near=25), _row("m2.w3", "stat", "cadastre")]
    assert filtered(panels, True, "set_widget", call) == []


@pytest.mark.parametrize("options, source", [({"filter_source": True}, ["zones"]), ({}, ["zones"]),
                                             ({"filter_source": False}, [])])
def test_a_spatial_filter_made_again_filters_the_source_of_the_choice_it_keeps(panels, options, source):
    """« roads » is taken back, as before: only the source, which it read so far, depends on the call."""
    call = {"widget_id": "m1.w3", "kind": "spatial", "layer": "zones", "targets": ["parcels"], "options": options}
    assert sorted(filtered(panels, True, "set_widget", call)) == sorted(["roads", "parcels", *source])
    elsewhere = dict(call, layer="towns")  # its choice goes: « zones » is no longer read
    assert "zones" not in filtered(panels, True, "set_widget", elsewhere)
    assert filtered(panels, False, "set_widget", call) == []


@pytest.mark.parametrize("arguments, chosen", [
    ({"kind": "pick", "options": {"mode": "custom_selection", "expression": '"n" > 3'}}, True),
    ({"kind": "spatial", "options": {"mode": "custom_selection", "expression": '"n" > 3'}}, True),
    ({"kind": "spatial", "options": {"expression": '"name"'}}, False),  # what its features are named by
    ({"kind": "spatial", "options": {"mode": "multiple_selection", "expression": '"name"'}}, False),
    ({"kind": "pick", "options": {"expression": " "}}, False), ({"kind": "pick"}, False),
    ({"kind": "pick", "options": "x"}, False)])
def test_what_a_widget_is_made_with_is_a_choice_or_a_name(arguments, chosen):
    assert chooses(arguments) is chosen


@pytest.mark.parametrize("name, arguments", [
    ("remove_widget", {"widget_id": "m9.w1"}), ("set_widget", {"widget_id": "m9.w1", "title": "x"}), ("set_widget", {}),
    ("remove_module", {"module_id": "m9"}), ("split_module", {"module_id": "none"})])
def test_a_call_its_tool_refuses_filters_nothing(panels, name, arguments):
    assert filtered(panels, True, name, arguments) == []
