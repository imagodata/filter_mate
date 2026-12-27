# -*- coding: utf-8 -*-
"""What FilterMate remarks of a custom panel as it stands (core/modules/panel_review.py).

Facts only. The review of 26/12/2026 found three remarks that were none: the reading order (said of the panels
FilterMate proposes itself, and against skills/modules), « nothing counts » (the band of a panel counts, a raster has
no feature) and two filters of one field (no panel can hold two; two duos may start with the same choice). They are
gone, and the panels FilterMate makes get no remark.
"""
import pytest

from core.modules import model, panel_review as review, profile, ready_duos, widget_fit
from core.modules.map_choice import MAP_CHOICE

from core.modules.facets import Link

from test_profile import fibre
from test_ready_duos import DISTRICTS, EVERY, KEYS, LINKS, PLACES, STOPS, TREES, VISITS, F, L, few

pytestmark = pytest.mark.unit


def row(number, kind, field="", title="", layer="Sites", module="m1", **more):
    return dict({"id": f"{module}.w{number}", "kind": kind, "field": field, "title": title, "layer_id": "L_" + layer,
                 "layer_name": layer, "on": True}, **more)


def panel(*rows, module="m1", title="Sites", **more):
    return dict({"id": module, "title": title, "place": "bottom", "rows": list(rows)}, **more)


GOOD = panel(row(1, "values", "usage", "Usages"), row(2, "range", "surface", "Surface"), row(3, "stat", title="Sites"),
             row(4, "chart", "usage", "Par usage"))


def test_a_panel_that_reads_well_gets_no_remark():
    assert review.remarks(GOOD, [GOOD]) == []


def test_an_empty_panel_is_said_empty_and_nothing_else():
    assert review.remarks(panel(), []) == [review.EMPTY]
    assert review.remarks(panel(row(1, MAP_CHOICE)), []) == [review.EMPTY]  # a choice on the map is no widget


# --- what the review of 26/12/2026 took out

@pytest.mark.parametrize("rows", [
    # an order the user may prefer: the count first, the chart, then what chooses
    (row(1, "stat", title="Total"), row(2, "chart", "usage", "Par usage"), row(3, "range", "surface", "Surface"),
     row(4, "values", "usage", "Usages")),
    # the order skills/panel-design gives: what chooses, the figures, the charts
    (row(1, "values", "usage", "Usages"), row(2, "stat", title="Total"), row(3, "chart", "usage", "Par usage")),
    (row(1, "results", "nom", "Sites"), row(2, "values", "usage", "Usages")),
], ids=["count first", "choices first", "results first"])
def test_the_order_of_the_widgets_is_no_remark(rows):
    tab = panel(*rows)
    assert review.remarks(tab, [tab]) == []


@pytest.mark.parametrize("rows", [
    (row(1, "pick", "nom", "Un site"),),  # the default panel: a choice above FILTERING, whose band counts
    (row(1, "range", "", "Altitude", layer="MNT"), row(2, "zone_values", title="Altitudes", layer="MNT")),  # a raster
    (row(1, "values", "usage", "Usages"),),
], ids=["a pick", "a raster", "a list"])
def test_a_panel_without_a_count_is_no_remark(rows):
    tab = panel(*rows)
    assert review.remarks(tab, [tab]) == []


def test_the_same_choice_at_the_top_of_two_panels_is_no_remark():
    """Two ready duos start with the pick of one field (« Lieux », « Arrêts »): keeping one would break the other."""
    one = panel(row(1, "pick", "nom", "Quartiers", key="id"), row(2, "pick", "nom", "Lieux", layer="Lieux"))
    two = panel(row(1, "pick", "nom", "Quartiers", key="id", module="m2"), module="m2", title="Arrêts")
    assert review.remarks(one, [one, two]) == [] and review.remarks(two, [one, two]) == []


def _rows(widgets, module):
    """The widgets of a ready duo as rows of a panel, with the card they share (their layers under the ids of the
    profile)."""
    return [dict(id=f"{module}.w{rank}", kind=widget["kind"], field=widget.get("field", ""), on=True,
                 title=ready_duos.said(widget["title"]) if isinstance(widget.get("title"), tuple) else widget.get("title", ""),
                 layer_id=widget.get("layer", ""), layer_name=widget.get("layer", ""),
                 **{name: widget[name] for name in ("card", "shape", "aggregate") if widget.get(name)},
                 **({"mode": "histogram"} if widget.get("shape") == "histogram" else {}))
            for rank, widget in enumerate(widgets, 1)]


def _misfits(rows, project):
    """What describe_module tells of widgets whose field another one shows better (core/modules/widget_fit.py)."""
    layers = {layer.layer_id: layer for layer in project.layers}
    said = {item["id"]: widget_fit.misfit(item, layers.get(item["layer_id"]), made=False) for item in rows}
    return {key: words for key, words in said.items() if words}


REGIONS = L("r", "Régions", profile.POLYGON, 3, (0, 0, 1, 1), key="id", fields=(
    F("id", profile.INTEGER, technical=True, **few(1, 2, 3)), F("nom", profile.TEXT, **few("Nord", "Centre", "Sud"))))
DISTRICTS_OF = L("q", "Quartiers", profile.POLYGON, 8, (0, 0, 1, 1), key="id", fields=DISTRICTS.fields + (
    F("region_id", profile.INTEGER, minimum=1, maximum=3, **few(1, 2, 3)),))
THREE_LEVELS = profile.ProjectProfile((REGIONS, DISTRICTS_OF, PLACES, VISITS))
THREE_LINKS = [Link("r", "id", "q", "region_id"), *LINKS]


def test_the_panels_filtermate_proposes_get_no_remark():
    """« A panel that reads well is left as it is »: true first of those FilterMate makes (profile.propose, the duos
    of « + » and of the card of the agent, in their three forms). Review of the correction: a family of three levels
    makes a single panel of seven widgets (three choices in one card, two figures in another), which was said too
    long: a card is one block."""
    modules = []
    for proposal in profile.propose(fibre(), limit=8).proposals:
        modules.append(profile.to_module(proposal, modules))
    assert len(modules) == 3
    assert [review.remarks(tab, modules, misfits=_misfits(tab["rows"], fibre())) for tab in modules] == [[], [], []]
    seen, most = 0, 0
    for project, links in ((EVERY, LINKS), (profile.ProjectProfile((TREES,)), ()),
                           (profile.ProjectProfile((STOPS, PLACES)), ()), (THREE_LEVELS, THREE_LINKS)):
        for offer in ready_duos.offers(project, links, keys=dict(KEYS, r="id"), limit=8):
            for duo in offer.duos:
                above, below = panel(*_rows(duo.above, "m1")), panel(*_rows(duo.below, "m2"), module="m2")
                single = panel(*_rows(tuple(duo.above) + tuple(duo.below), "m3"), module="m3")
                for tab in (above, below, single):
                    assert review.remarks(tab, [above, below], misfits=_misfits(tab["rows"], project)) == [], (
                        duo.named(), tab["id"])
                seen, most = seen + 1, max(most, len(single["rows"]))
    assert seen >= 8 and most >= 7, (seen, most)  # the single panel of the family of three levels: seven widgets


# --- what is remarked

def test_a_layer_gone_and_one_that_does_not_answer_come_first_each_in_its_words():
    tab = panel(row(1, "values", "usage", "Usages"), row(2, "stat", title="N"), row(3, "chart", "usage", "Par usage"),
                row(4, "spatial", title="Zone", on=False))
    assert review.remarks(tab, [tab], gone={"m1.w2"}, unread={"m1.w1", "m1.w3"}) == [
        review.GONE.format(ids="m1.w2"), review.UNREAD.format(ids="m1.w1, m1.w3"), review.OFF.format(ids="m1.w4")]
    assert "no longer in the project" not in review.UNREAD and "cannot be read" not in review.GONE


def test_a_spatial_filter_whose_layers_to_filter_are_gone_is_said_with_their_number():
    targets = [dict(layer_id="a", layer_name="A"), dict(layer_id="b", layer_name="B"), dict(layer_id="c", layer_name="C")]
    tab = panel(row(1, "spatial", title="Zones", targets=targets), row(2, "spatial", title="Autres", targets=targets[:2]),
                row(3, "spatial", title="Bon", targets=targets))
    assert review.remarks(tab, [tab], targets_gone={"m1.w1": 3, "m1.w2": 1}) == [
        review.TARGETS_GONE.format(id="m1.w1", count=3), review.TARGETS_LESS.format(id="m1.w2", lost=1, count=2)]
    # ... and those of a source that does not answer are said, not left as if the panel read well
    assert review.remarks(tab, [tab], targets_unread={"m1.w3": 2}) == [
        review.TARGETS_UNREAD.format(id="m1.w3", lost=2, count=3)]


def test_a_spatial_filter_turned_off_is_said():
    tab = panel(row(1, "spatial", title="Dans la zone", on=False), row(2, "stat", title="N"))
    assert review.remarks(tab, [tab]) == [review.OFF.format(ids="m1.w1")]


def test_two_widgets_of_one_title_are_named_whatever_the_case():
    tab = panel(row(1, "values", "usage", "Type"), row(2, "chart", "nature", " type "), row(3, "stat", title="N"))
    assert review.remarks(tab, [tab]) == [review.SAME_NAME.format(ids="m1.w1, m1.w2", name="Type")]


def test_two_widgets_named_by_one_field_show_one_name_too():
    """A list and a chart of one field, neither titled: both are shown under the name of the field."""
    tab = panel(row(1, "values", "cd_usage"), row(2, "chart", "cd_usage"), row(3, "stat", title="N"))
    assert review.remarks(tab, [tab]) == [review.SAME_NAME.format(ids="m1.w1, m1.w2", name="cd_usage"),
                                          review.NO_TITLE.format(ids="m1.w1, m1.w2", fields="cd_usage")]


def test_widgets_named_by_their_field_are_listed_with_those_fields():
    tab = panel(row(1, "values", "cd_usage"), row(2, "range", "surf_m2"), row(3, "stat"))
    assert review.remarks(tab, [tab]) == [review.NO_TITLE.format(ids="m1.w1, m1.w2", fields="cd_usage, surf_m2")]


def test_the_name_shown_is_the_title_then_the_field_then_the_layer_whatever_the_kind():
    """Follow-up of 26/12/2026 (ui/widgets/module_tab.py: « title or field or layer_name », for every kind): the field
    was read for the kinds named by it only. Two figures without a title of one layer show one name, a figure of a
    field shows that field, a list of results without a field shows its layer: nothing was said of the three."""
    figures = panel(row(1, "stat"), row(2, "stat", aggregate="count"), row(3, "values", "usage", "Usages"))
    assert review.remarks(figures, [figures]) == [review.SAME_NAME.format(ids="m1.w1, m1.w2", name="Sites")]
    mean = panel(row(1, "stat", "surf_m2", aggregate="mean"), row(2, "values", "usage", "Usages"))
    assert review.remarks(mean, [mean]) == [review.NO_TITLE.format(ids="m1.w1", fields="surf_m2")]
    named = panel(row(1, "results"), row(2, "stat", title="Sites"))
    assert review.remarks(named, [named]) == [review.SAME_NAME.format(ids="m1.w1, m1.w2", name="Sites")]
    apart = panel(row(1, "stat"), row(2, "stat", layer="Zones"))  # two layers: two names
    assert review.remarks(apart, [apart]) == []
    one_field = panel(row(1, "stat", "surf_m2", aggregate="mean"), row(2, "stat", "surf_m2", aggregate="sum"))
    assert review.remarks(one_field, [one_field]) == [
        review.SAME_NAME.format(ids="m1.w1, m1.w2", name="surf_m2"),
        review.NO_TITLE.format(ids="m1.w1, m1.w2", fields="surf_m2")]


def test_the_other_layer_a_widget_reads_is_said_after_its_own_each_in_its_words():
    """Follow-up of 26/12/2026: a figure counted per a layer that is gone, a list whose related layer does not
    answer. Only the layer of the widget was looked at, and the panel was said to read well."""
    tab = panel(row(1, "stat", title="Par zone", aggregate="per", per=dict(layer_id="L_Zones", layer_name="Zones")),
                row(2, "results", "nom", "Liste", related=dict(layer_id="L_Visites", layer_name="Visites")),
                row(3, "values", "usage", "Usages"))
    assert review.remarks(tab, [tab]) == []
    assert review.remarks(tab, [tab], gone={"m1.w3"}, others_gone={"m1.w1"}, others_unread={"m1.w2"}) == [
        review.GONE.format(ids="m1.w3"), review.OTHER_GONE.format(ids="m1.w1"),
        review.OTHER_UNREAD.format(ids="m1.w2")]
    assert "cannot be read" not in review.OTHER_GONE and "no longer in the project" not in review.OTHER_UNREAD


def test_a_name_hidden_counts_only_where_it_hides():
    """In groups (the default) each widget is a card under its name whatever show_title says; a name hides in rows,
    and in a card that is named (row_look.names)."""
    rows = (row(1, "values", "cd_usage", show_title=False), row(2, "stat", title="N"))
    groups, lines = panel(*rows), panel(*rows, layout="rows")
    assert model.layout_of(groups) == model.DEFAULT_LAYOUT != model.layout_of(lines)
    assert review.remarks(groups, [groups]) == [review.NO_TITLE.format(ids="m1.w1", fields="cd_usage")]
    assert review.remarks(lines, [lines]) == []


def test_more_widgets_open_than_a_dock_shows_are_counted_and_the_folded_ones_are_not():
    six = panel(*(row(n, "stat", title=f"T{n}") for n in range(1, 7)))
    assert review.remarks(six, [six]) == []
    eight = [row(n, "stat", title=f"T{n}") for n in range(1, 9)]
    found, = review.remarks(panel(*eight), [])
    assert found.startswith("8 widgets or cards open: a dock shows about 6 without scrolling.")
    folded = panel(*(dict(item, collapsed=True) if rank < 2 else item for rank, item in enumerate(eight)))
    assert review.remarks(folded, []) == []


def test_a_card_of_several_widgets_is_one_block_and_folds_with_its_first_one():
    """Review of the correction (26/12/2026): the four figures of a card folded were counted four widgets open; the
    agent folded the card as the skill says, read again, and was told the same."""
    figures = [row(n, "stat", title=f"T{n}", card="In figures") for n in range(1, 5)]
    lists = [row(n, "values", f"f{n}", f"U{n}") for n in range(5, 12)]
    assert review.remarks(panel(*figures, *lists[:5]), []) == []  # a card and five lists: six blocks
    found, = review.remarks(panel(*figures, *lists[:6]), [])
    assert found.startswith("7 widgets or cards open")
    folded = [dict(figures[0], collapsed=True), *figures[1:]]
    assert review.remarks(panel(*folded, *lists[:6]), []) == []  # the card folded takes a line
    second = [figures[0], dict(figures[1], collapsed=True), *figures[2:]]
    assert review.remarks(panel(*second, *lists[:6]), [])  # a card folds with its first widget only
    lines = panel(*folded, *lists[:6], layout="rows")  # in rows no card is formed: each widget stands apart
    assert review.remarks(lines, [])[0].startswith("9 widgets or cards open")


def test_a_split_is_promised_only_where_split_module_makes_one():
    """Review of 26/12/2026: the remark said « FilterMate has a split to propose » of a panel whose spatial filter
    chains every widget, and of a project that is full; split_module then refused."""
    apart = panel(*(row(n, "values", f"f{n}", f"T{n}") for n in range(1, 5)),
                  *(row(n, "values", f"g{n}", f"U{n}", layer="Zones") for n in range(5, 9)))
    found, = review.remarks(apart, [apart])
    assert found == review.LONG.format(count=8, most=6) + review.LONG_SPLIT
    full = [apart] + [panel(module=f"m{n}") for n in range(2, model.MAX_MODULES + 1)]
    assert review.remarks(apart, full) == [review.LONG.format(count=8, most=6)]
    target = [dict(layer_id="L_Zones", layer_name="Zones")]
    chained = panel(row(1, "spatial", title="Zone", targets=target),
                    *(row(n, "values", f"g{n}", f"U{n}", layer="Zones") for n in range(2, 7)), row(7, "stat", title="N"))
    assert review.remarks(chained, [chained]) == [review.LONG.format(count=7, most=6)]


def test_many_widgets_in_one_remark_are_counted_past_four():
    tab = panel(*(row(n, "values", f"f{n}", "Type") for n in range(1, 7)))
    found = next(text for text in review.remarks(tab, [tab]) if "same name" in text)
    assert found.startswith("m1.w1, m1.w2, m1.w3, m1.w4 and 2 more: the same name shown (Type)")


def test_a_reading_keeps_to_a_few_remarks_and_counts_the_rest():
    def pairs(count):
        return [row(2 * n + side, "values", f"f{2 * n + side}", f"Titre {n}") for n in range(count) for side in (1, 2)]
    nine = panel(*pairs(7), row(15, "spatial", title="Zone", on=False), layout="rows")
    found = review.remarks(nine, [])
    # off, seven names twice, too long: nine, one more than a reading says. It is said itself, not « 1 more »
    assert len(found) == review.MOST_REMARKS + 1 and "more remarks" not in found[-1]
    assert found[0] == review.OFF.format(ids="m1.w15") and found[-1].startswith("15 widgets or cards open")
    ten = panel(*pairs(8), row(17, "spatial", title="Zone", on=False), layout="rows")
    found = review.remarks(ten, [])
    assert len(found) == review.MOST_REMARKS + 1 and found[-1] == review.MORE.format(count=2)


def test_the_field_of_each_widget_is_added_to_what_the_tools_tell_of_a_panel():
    tab = panel(row(1, "values", "usage", "Usages"), row(2, "stat", title="N"))
    told = {"id": "m1", "title": "Sites", "rows": [{"id": "m1.w1", "kind": "values"}, {"id": "m1.w2", "kind": "stat"}]}
    assert review.with_fields(told, tab) == {"id": "m1", "title": "Sites", "rows": [
        {"id": "m1.w1", "kind": "values", "field": "usage"}, {"id": "m1.w2", "kind": "stat"}]}
    assert "field" not in told["rows"][0]  # what was told is not changed


def test_a_remark_says_a_fact_and_leaves_what_to_do_to_the_skill():
    """The published plugin holds these words; what to do of a remark is said by skills/panel-review, which
    FilterMate Cloud holds (core/agent/notes.py, 26/12/2026)."""
    for text in (review.LONG, review.LONG_SPLIT, review.SAME_NAME, review.NO_TITLE, review.GONE, review.UNREAD,
                 review.TARGETS_GONE, review.TARGETS_LESS, review.TARGETS_UNREAD, review.OFF, review.MORE,
                 review.OTHER_GONE, review.OTHER_UNREAD):
        assert not [word for word in ("split_module", "set_widget", "set_module", "should", "must", "propose a", "fix")
                    if word in text], text
    for gone in ("ORDER", "NO_COUNT", "SAME_FIELD", "SAME_FIELD_ELSEWHERE"):
        assert not hasattr(review, gone)


def test_a_widget_whose_field_another_shows_better_is_said_after_what_shows_nothing():
    """27/12/2026: the same words as those of the widget the agent makes, without « made as asked »."""
    layer = L("L_Sites", "Sites", profile.POINT, 100, (0, 0, 1, 1), fields=(F("usage", profile.TEXT, distinct=14),))
    tab = panel(row(1, "chart", "usage", "Par usage", mode="categories", shape="pie"), row(2, "stat", title="Sites"),
                row(3, "stat", title="Sites"))
    misfits = _misfits(tab["rows"], profile.ProjectProfile((layer,)))
    assert list(misfits) == ["m1.w1"] and "14 values" in misfits["m1.w1"]
    assert not misfits["m1.w1"].endswith(widget_fit.AS_ASKED)
    said = review.remarks(tab, [tab], gone={"m1.w2"}, misfits=misfits)
    assert said == [review.GONE.format(ids="m1.w2"), "m1.w1: " + misfits["m1.w1"],
                    review.SAME_NAME.format(ids="m1.w2, m1.w3", name="Sites")]
