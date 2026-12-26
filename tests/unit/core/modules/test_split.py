"""A panel with many widgets is proposed as several that filter the same layers."""
from copy import deepcopy

import pytest

from core.modules import icons, kinds, model, split
from core.modules.spatial import make_spatial

pytestmark = pytest.mark.unit


def _base(number, kind, layer, field="n"):
    return dict(id=f"m1.w{number}", kind=kind, layer_id=layer, layer_name=layer.title(), title=f"{kind} {number}",
                field=field)


def make(number, kind, layer="roads", field="n", **options):
    if kind == "spatial":
        targets = [dict(layer_id=name, layer_name=name.title()) for name in options.pop("targets")]
        return make_spatial(dict(_base(number, kind, layer, ""), field=""), key="id", targets=targets)
    if kind == "range":
        options = dict(minimum=0, maximum=10, **options)
    if kind == "values":
        options = dict(values=["a", "b"], **options)
    return kinds.get(kind).make(_base(number, kind, layer, field), **options)


def panel(*rows, title="Network"):
    modules = model.with_module([], dict(model.make_module([], title), rows=list(rows)))
    return modules[0]


def ids(found):
    return [list(part.rows) for part in found.parts]


def numbered(*kinds_and_layers):
    return [make(number, *spec) if isinstance(spec, tuple) else make(number, spec)
            for number, spec in enumerate(kinds_and_layers, 1)]


def test_a_panel_a_dock_shows_whole_is_not_split():
    rows = numbered("stat", "chart", "range", "values", "stat", "chart")
    assert split.proposal(panel(*rows)) is None
    assert split.proposal(panel()) is None


def test_no_split_is_proposed_when_the_project_is_full():
    rows = numbered("stat", "chart", "range", "values", "stat", "chart", "chart")
    assert split.proposal(panel(*rows), room=0) is None
    assert split.proposal(panel(*rows), room=1) is not None


def test_layers_nothing_links_go_apart_and_a_spatial_filter_keeps_its_layers_together():
    rows = [make(1, "spatial", "zones", targets=["roads"]), make(2, "values", "roads", "kind"),
            make(3, "stat", "roads"), make(4, "chart", "roads", "kind"),
            make(5, "stat", "trees"), make(6, "chart", "trees", "species"), make(7, "range", "trees", "height")]
    found = split.proposal(panel(*rows))
    assert found.how == split.LAYERS
    assert ids(found) == [["m1.w1", "m1.w2", "m1.w3", "m1.w4"], ["m1.w5", "m1.w6", "m1.w7"]]
    assert found.parts[0].said == () and split.titled(found.parts[1]) == "Trees"


def test_small_groups_of_layers_share_a_panel_up_to_what_a_dock_shows():
    rows = [make(1, "stat", "a"), make(2, "chart", "a"), make(3, "stat", "b"), make(4, "chart", "b"),
            make(5, "stat", "c"), make(6, "chart", "c"), make(7, "stat", "d"), make(8, "chart", "d")]
    found = split.proposal(panel(*rows))
    assert found.how == split.LAYERS
    assert ids(found) == [["m1.w1", "m1.w2", "m1.w3", "m1.w4", "m1.w5", "m1.w6"], ["m1.w7", "m1.w8"]]
    assert split.titled(found.parts[1]) == "D"


def test_the_rows_of_a_layer_stay_together_whatever_the_order_shown():
    rows = [make(1, "stat", "a"), make(2, "stat", "b"), make(3, "chart", "a"), make(4, "chart", "b"),
            make(5, "range", "a"), make(6, "range", "b"), make(7, "values", "a", "kind"),
            make(8, "values", "b", "kind")]
    found = split.proposal(panel(*rows))
    assert ids(found) == [["m1.w1", "m1.w3", "m1.w5", "m1.w7"], ["m1.w2", "m1.w4", "m1.w6", "m1.w8"]]
    shown = ["m1.w8", "m1.w7"]
    assert ids(split.proposal(panel(*rows), order=shown))[0][0] == "m1.w8"


def test_one_layer_keeps_its_filters_and_sends_what_they_show_beside():
    rows = numbered("values", "range", "stat", "chart", "chart", "stat", "chart")
    rows[0] = make(1, "values", field="kind")
    found = split.proposal(panel(*rows))
    assert found.how == split.ROLES
    assert ids(found) == [["m1.w1", "m1.w2"], ["m1.w3", "m1.w4", "m1.w5", "m1.w6", "m1.w7"]]
    assert split.titled(found.parts[1]) == "Network · figures"
    assert split.titled(found.parts[1], {"{} · figures": "{} · chiffres"}.get) == "Network · chiffres"


def test_many_figures_go_to_a_panel_of_numbers_and_a_panel_of_charts():
    rows = [make(1, "values", field="kind"), make(2, "range"), make(3, "stat"), make(4, "stat"), make(5, "summary"),
            make(6, "chart"), make(7, "chart"), make(8, "chart"), make(9, "chart")]
    found = split.proposal(panel(*rows))
    assert found.how == split.ROLES
    assert ids(found) == [["m1.w1", "m1.w2"], ["m1.w3", "m1.w4", "m1.w5"], ["m1.w6", "m1.w7", "m1.w8", "m1.w9"]]
    assert [split.titled(part) for part in found.parts[1:]] == ["Network · numbers", "Network · charts"]
    two = split.proposal(panel(*rows), room=1)  # one panel only can be added
    assert ids(two) == [["m1.w1", "m1.w2"], ["m1.w3", "m1.w4", "m1.w5", "m1.w6", "m1.w7", "m1.w8", "m1.w9"]]


def test_a_panel_of_figures_keeps_its_numbers_and_sends_its_charts_beside():
    rows = numbered("range", "stat", "stat", "chart", "chart", "chart", "chart")
    found = split.proposal(panel(*rows))
    assert found.how == split.FIGURES
    assert ids(found) == [["m1.w1", "m1.w2", "m1.w3"], ["m1.w4", "m1.w5", "m1.w6", "m1.w7"]]
    assert split.titled(found.parts[1]) == "Network · charts"


def test_a_panel_of_filters_keeps_its_zones_and_sends_the_fields_beside():
    rows = [make(1, "spatial", "zones", targets=["blocks", "roads"]), make(2, "spatial", "blocks", targets=["roads"]),
            make(3, "stat", "roads")]
    rows += [make(number, "values", f"layer{number}", "kind") for number in range(4, 8)]
    found = split.proposal(panel(*rows))
    assert found.how == split.FILTERS
    assert ids(found) == [["m1.w1", "m1.w2", "m1.w3"], ["m1.w4", "m1.w5", "m1.w6", "m1.w7"]]
    assert split.titled(found.parts[1]) == "Network · values"


def test_the_filters_of_layers_a_spatial_filter_links_are_never_parted():
    """One pass chains them (a spatial filter reads its source as the filters before it left it, and « — » empties
    a layer first): two panels would not (review of 2026-12-14)."""
    chain = [make(1, "spatial", "zones", targets=["blocks", "roads"]), make(2, "spatial", "blocks", targets=["roads"]),
             make(3, "stat", "roads")]
    fields = [make(number, "values", "roads", f"f{number}") for number in range(4, 8)]
    assert split.proposal(panel(*chain, *fields)) is None  # neither its zones apart, nor equal parts
    # What only shows goes beside: the filters stay together.
    shown = [make(number, "chart", "roads", f"f{number}") for number in range(8, 11)]
    found = split.proposal(panel(*chain, *fields, *shown))
    assert found.how == split.ROLES
    assert ids(found)[0] == ["m1.w1", "m1.w2", "m1.w4", "m1.w5", "m1.w6", "m1.w7"]
    # Equal parts of a chain of zones would cut it: not proposed.
    cascade = [make(1, "spatial", "zones", targets=["blocks"]), make(2, "values", "blocks", "kind"),
               make(3, "range", "blocks", "area"), make(4, "spatial", "blocks", targets=["roads"]),
               make(5, "values", "roads", "kind"), make(6, "range", "roads", "length"),
               make(7, "values", "zones", "kind")]
    assert split.proposal(panel(*cascade)) is None


def test_no_new_panel_gets_two_filters_of_one_field():
    """``model.moved_row`` refuses the second: a panel read from an older project can hold both."""
    rows = [make(number, "chart", field=f"f{number}") for number in range(1, 5)]
    rows += [make(5, "values", "roads", "same"), make(6, "range", "roads", "same"), make(7, "values", "roads", "kind")]
    module = panel(*rows)
    found = split.proposal(module)
    if found is not None:
        split.made([module], "m1", found)  # whatever is proposed can be made
        for part in found.parts[1:]:
            assert not {"m1.w5", "m1.w6"} <= set(part.rows)


def test_a_row_read_as_it_is_does_not_break_the_proposal():
    """A row of a kind this version does not know is kept as it was written, whatever its layer holds."""
    rows = numbered("stat", "chart", "range", "values", "stat", "chart", "chart")
    rows.append(dict(id="m1.w8", kind="later", layer_id={"x": 1}, targets=[{"layer_id": ["y"]}]))
    rows.append(dict(id="m1.w9", kind="later", layer_id=["x"]))
    assert split.proposal(dict(panel(), rows=rows)) is not None


def test_a_title_survives_a_translation_that_cannot_be_filled():
    part = split.Part(("m1.w1",), (split.CHARTS_TITLE, "Network"))
    assert split.titled(part, lambda message: "{} {} trop") == "Network · charts"
    assert split.titled(part, lambda message: "{title} trop") == "Network · charts"
    assert split.titled(part, lambda message: "{} · " + "z" * 30)[:1] != "·"
    assert split.titled(split.Part(("m1.w1",), (split.PLAIN_TITLE, ""))) == ""


def test_a_panel_nothing_else_cuts_goes_in_equal_parts():
    rows = [make(number, "chart", field=f"f{number}") for number in range(1, 10)]
    found = split.proposal(panel(*rows))
    assert found.how == split.HALVES
    assert [len(part.rows) for part in found.parts] == [4, 5]
    assert split.titled(found.parts[1]) == "Network · 2"
    thirteen = dict(panel(), rows=[make(number, "chart", field=f"f{number}") for number in range(1, 14)])
    assert [len(part.rows) for part in split.proposal(thirteen).parts] == [4, 4, 5]


def test_a_long_title_is_cut_for_its_suffix_to_show():
    rows = [make(number, "chart", field=f"f{number}") for number in range(1, 10)]
    found = split.proposal(panel(*rows, title="Réseau d'assainissement"))
    title = split.titled(found.parts[1])
    assert len(title) <= model.MAX_TITLE and title.endswith("… · 2") and title.startswith("Réseau d'assain")
    assert split.titled(split.Part(("m1.w1",), title="x" * 40)) == "x" * model.MAX_TITLE


def test_a_split_moves_the_rows_with_their_choices_to_panels_placed_after_their_source():
    rows = numbered("values", "range", "stat", "chart", "chart", "stat", "chart")
    rows[0] = dict(make(1, "values", field="kind"), chosen=["a"])
    source = dict(panel(*rows), place="top", layout="groups", auto=True, icon="layers.png",
                  applied={"roads": {"print": "p", "conditions": ["x"]}}, applied_settings="a" * 16)
    other = dict(model.make_module([source], "Other"), rows=[])
    modules = model.with_module(model.with_module([], source), other)
    before = deepcopy(modules)
    found = split.proposal(modules[0], room=model.MAX_MODULES - len(modules))
    result, created = split.made(modules, "m1", found)
    assert modules == before and created == ("m3",)
    assert [module["id"] for module in result] == ["m1", "m3", "m2"]
    kept, added = result[0], result[1]
    assert [row["id"] for row in kept["rows"]] == ["m1.w1", "m1.w2"] and kept["rows"][0]["chosen"] == ["a"]
    assert kept["applied"] == source["applied"] and kept["applied_settings"] == "a" * 16
    assert [row["kind"] for row in added["rows"]] == ["stat", "chart", "chart", "stat", "chart"]
    assert [row["id"] for row in added["rows"]] == [f"m3.w{number}" for number in range(1, 6)]
    assert (added["title"], added["place"], added["layout"], added["auto"], added["icon"]) == (
        "Network · figures", "top", "groups", True, icons.WORDS["road"])  # what it shows, not its source's once more
    assert added["applied"] == {} and split.proposal(kept) is None


def test_the_panels_of_a_split_take_no_id_of_a_panel_gone():
    source = panel(*numbered("values", "stat", "chart"))
    found = split.chosen(source, [{"title": "Charts", "widgets": ["m1.w3"]}, {"title": "Counts", "widgets": ["m1.w2"]}])
    result, created = split.made([source], "m1", found, retired=("m2", "m4"))
    assert created == ("m3", "m5")
    assert [[row["id"] for row in module["rows"]] for module in result] == [["m1.w1"], ["m3.w1"], ["m5.w1"]]


def test_a_split_is_refused_whole_when_the_project_cannot_take_its_panels():
    rows = [make(number, "chart", field=f"f{number}") for number in range(1, 10)]
    modules = model.with_module([], panel(*rows))
    for number in range(2, model.MAX_MODULES + 1):
        modules = model.with_module(modules, model.make_module(modules, f"P{number}"))
    with pytest.raises(model.ModuleError, match=f"at most {model.MAX_MODULES} panels"):
        split.made(modules, "m1", split.proposal(modules[0]))


def test_a_caller_chooses_its_own_parts_and_what_it_does_not_name_stays():
    rows = numbered("values", "range", "stat", "chart")
    rows[0] = make(1, "values", field="kind")
    source = panel(*rows)
    found = split.chosen(source, [{"title": " Charts ", "widgets": ["m1.w4"]}, {"title": "Counts", "widgets": ["m1.w3"]}])
    assert found.how == split.CHOSEN and ids(found) == [["m1.w1", "m1.w2"], ["m1.w4"], ["m1.w3"]]
    result, created = split.made([source], "m1", found)
    assert [(module["id"], module["title"], len(module["rows"])) for module in result] == [
        ("m1", "Network", 2), ("m2", "Charts", 1), ("m3", "Counts", 1)]
    assert created == ("m2", "m3")


@pytest.mark.parametrize("parts, message", [
    (None, "parts must list"), ([], "parts must list"), (["m1.w1"], "object with a title"),
    ([{"title": " ", "widgets": ["m1.w1"]}], "needs a title"),
    ([{"title": "A", "widgets": []}], "at least one widget"),
    ([{"title": "A", "widgets": ["m1.w9"]}], "No widget 'm1.w9'"),
    ([{"title": "A", "widgets": ["m1.w1"]}, {"title": "B", "widgets": ["m1.w1"]}], "named twice"),
    ([{"title": "A", "widgets": ["m1.w1", "m1.w2"]}], "Leave at least one widget"),
])
def test_parts_a_caller_cannot_have_are_refused_with_the_reason(parts, message):
    source = panel(make(1, "stat"), make(2, "chart"))
    with pytest.raises(model.ModuleError, match=message):
        split.chosen(source, parts)
