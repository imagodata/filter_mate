# -*- coding: utf-8 -*-
"""What FilterMate remarks of a custom panel as it stands (core/modules/panel_review.py)."""
import pytest

from core.modules import panel_review as review
from core.modules.map_choice import MAP_CHOICE

pytestmark = pytest.mark.unit


def row(number, kind, field="", title="", layer="Sites", module="m1", **more):
    return dict({"id": f"{module}.w{number}", "kind": kind, "field": field, "title": title, "layer_id": "L_" + layer,
                 "layer_name": layer, "on": True}, **more)


def panel(*rows, module="m1", title="Sites"):
    return {"id": module, "title": title, "place": "bottom", "rows": list(rows)}


GOOD = panel(row(1, "values", "usage", "Usages"), row(2, "range", "surface", "Surface"), row(3, "stat", title="Sites"),
             row(4, "chart", "usage", "Par usage"))


def test_a_panel_that_reads_well_gets_no_remark():
    assert review.remarks(GOOD, [GOOD]) == []


def test_an_empty_panel_is_said_empty_and_nothing_else():
    assert review.remarks(panel(), []) == [review.EMPTY]
    assert review.remarks(panel(row(1, MAP_CHOICE)), []) == [review.EMPTY]  # a choice on the map is no widget


def test_more_widgets_than_a_dock_shows_are_counted_and_a_split_offered_from_seven():
    six = panel(*(row(n, "stat", title=f"T{n}") for n in range(1, 7)))
    assert review.remarks(six, [six]) == []
    seven = panel(*(row(n, "stat", title=f"T{n}") for n in range(1, 8)))
    found, = review.remarks(seven, [seven])
    assert found == "7 widgets: a dock shows about 6 without scrolling. FilterMate has a split to propose for it."


def test_what_chooses_under_what_it_changes_is_named_with_the_widget_above_it():
    tab = panel(row(1, "stat", title="Total"), row(2, "chart", "usage", "Par usage"),
                row(3, "values", "usage", "Usages"), row(4, "stat", title="Surface"))
    found = [text for text in review.remarks(tab, [tab]) if "stands under" in text]
    assert found == [review.ORDER.format(low="m1.w3", low_part="chooses", high="m1.w2",
                                         high_part="a chart or a list of features", more=", and 1 more do")]


def test_kinds_that_read_a_raster_or_a_cloud_have_no_place_in_the_reading_order():
    tab = panel(row(1, "zone_values", title="Altitudes"), row(2, "values", "usage", "Usages"),
                row(3, "stat", title="Total"))
    assert not [text for text in review.remarks(tab, [tab]) if "stands under" in text]


def test_two_widgets_that_filter_one_field_of_a_layer_are_named_together():
    tab = panel(row(1, "values", "usage", "Usages"), row(2, "pick", "usage", "Un usage"),
                row(3, "chart", "usage", "Par usage"), row(4, "stat", title="Total"))
    found = [text for text in review.remarks(tab, [tab]) if "same field" in text]
    assert found == [review.SAME_FIELD.format(ids="m1.w1, m1.w2", field="usage", layer="Sites")]


def test_a_chart_and_a_list_of_one_field_are_not_two_filters():
    tab = panel(row(1, "values", "usage", "Usages"), row(2, "stat", title="N"), row(3, "chart", "usage", "Par usage"))
    assert review.remarks(tab, [tab]) == []


def test_the_same_field_of_another_layer_is_another_field():
    tab = panel(row(1, "values", "usage", "Usages"), row(2, "values", "usage", "Usages des zones", layer="Zones"),
                row(3, "stat", title="N"))
    assert review.remarks(tab, [tab]) == []


def test_a_field_filtered_in_another_panel_too_is_said_once_with_that_panel():
    tab = panel(row(1, "values", "usage", "Usages"), row(2, "stat", title="N"))
    other = panel(row(1, "range", "surface", "Surface", module="m2"), row(2, "values", "usage", "Usage", module="m2"),
                  module="m2", title="Détail")
    third = panel(row(1, "values", "usage", "Usage", module="m3"), module="m3", title="Autre")
    found = [text for text in review.remarks(tab, [tab, other, third]) if "of the panel" in text]
    assert found == [review.SAME_FIELD_ELSEWHERE.format(id="m1.w1", field="usage", layer="Sites", other="m2.w2",
                                                        panel="Détail (m2)")]


def test_two_widgets_of_one_title_are_named_whatever_the_case():
    tab = panel(row(1, "values", "usage", "Type"), row(2, "chart", "nature", " type "), row(3, "stat", title="N"))
    assert review.SAME_NAME.format(ids="m1.w1, m1.w2", name="Type") in review.remarks(tab, [tab])


def test_widgets_named_by_their_field_are_listed_with_those_fields():
    tab = panel(row(1, "values", "cd_usage"), row(2, "range", "surf_m2"), row(3, "stat"),
                row(4, "chart", "cd_usage", show_title=False))
    assert review.remarks(tab, [tab]) == [review.NO_TITLE.format(ids="m1.w1, m1.w2", fields="cd_usage, surf_m2")]


def test_a_layer_gone_comes_first():
    tab = panel(row(1, "values", "usage", "Usages"), row(2, "stat", title="N"), row(3, "values", "usage", "Encore"))
    found = review.remarks(tab, [tab], gone={"m1.w2"})
    assert found[0] == review.GONE.format(ids="m1.w2") and "same field" in found[1]


def test_a_spatial_filter_turned_off_is_said():
    tab = panel(row(1, "spatial", title="Dans la zone", on=False), row(2, "stat", title="N"))
    assert review.remarks(tab, [tab]) == [review.OFF.format(ids="m1.w1")]


def test_a_panel_that_filters_and_counts_nothing_is_told_unless_its_mate_counts():
    tab = panel(row(1, "values", "usage", "Usages"))
    assert review.remarks(tab, [tab]) == [review.NO_COUNT]
    mate = panel(row(1, "results", title="Sites", module="m2"), module="m2")
    assert review.remarks(tab, [tab, mate], mate=mate) == []
    shows = panel(row(1, "chart", "usage", "Par usage"))  # a chart counts by value what its own choice leaves
    assert review.remarks(shows, [shows]) == []


def test_many_widgets_in_one_remark_are_counted_past_four():
    tab = panel(*(row(n, "values", f"f{n}", "Type") for n in range(1, 7)), row(7, "stat", title="N"))
    found = next(text for text in review.remarks(tab, [tab]) if "same title" in text)
    assert found.startswith("m1.w1, m1.w2, m1.w3, m1.w4 and 2 more: the same title (Type)")


def test_a_reading_keeps_to_a_few_remarks_and_counts_the_rest():
    rows = [row(1, "chart", "a", "Type"), row(2, "values", "a", "Type"), row(3, "values", "a", "X"),
            row(4, "values", "b", "Y"), row(5, "values", "b", "Z"), row(6, "values", "c", "Nom"),
            row(7, "values", "c", "nom"), row(8, "spatial", title="Zone", on=False), row(9, "range", "d")]
    tab = panel(*rows)
    other = panel(row(1, "values", "d", "D", module="m2"), module="m2")
    found = review.remarks(tab, [tab, other], gone={"m1.w4"})
    # a layer gone, four fields filtered twice (one of them in another panel), one turned off, two titles twice, too
    # many widgets, the reading order, a widget named by its field: eleven, eight said
    assert len(found) == review.MOST_REMARKS + 1 and found[-1] == review.MORE.format(count=3)
    assert found[0].startswith("m1.w4: the layer is no longer")


def test_the_field_of_each_widget_is_added_to_what_the_tools_tell_of_a_panel():
    tab = panel(row(1, "values", "usage", "Usages"), row(2, "stat", title="N"))
    told = {"id": "m1", "title": "Sites", "rows": [{"id": "m1.w1", "kind": "values"}, {"id": "m1.w2", "kind": "stat"}]}
    assert review.with_fields(told, tab) == {"id": "m1", "title": "Sites", "rows": [
        {"id": "m1.w1", "kind": "values", "field": "usage"}, {"id": "m1.w2", "kind": "stat"}]}
    assert "field" not in told["rows"][0]  # what was told is not changed


def test_a_remark_says_a_fact_and_leaves_what_to_do_to_the_skill():
    """The published plugin holds these words; what to do of a remark is said by skills/panel-review, which
    FilterMate Cloud holds (core/agent/notes.py, 26/12/2026)."""
    for text in (review.LONG, review.LONG_SPLIT, review.ORDER, review.SAME_FIELD, review.SAME_FIELD_ELSEWHERE,
                 review.SAME_NAME, review.NO_TITLE, review.GONE, review.OFF, review.NO_COUNT, review.MORE):
        assert not [word for word in ("split_module", "set_widget", "set_module", "should", "must", "propose a", "fix")
                    if word in text], text
