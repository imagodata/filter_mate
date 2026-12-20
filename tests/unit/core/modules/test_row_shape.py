"""The height and the type a widget is given from its menu in a layout session (core/modules/row_shape.py), and the
height the project keeps (asked on 18/12/2026)."""
import pytest

from core.modules import model, row_shape

pytestmark = pytest.mark.unit


def row(**values):
    return dict(dict(id="m1.w1", layer_id="L", layer_name="Layer", title="Kind", field="kind"), **values)


def test_what_draws_larger_when_it_is_given_height():
    assert row_shape.grows(row(kind="chart", mode="histogram"))
    assert row_shape.grows(row(kind="chart", mode="categories", shape="columns"))
    assert row_shape.grows(row(kind="chart", mode="categories", shape="pie"))
    assert not row_shape.grows(row(kind="chart", mode="categories"))  # bars: as tall as their values
    assert row_shape.grows(row(kind="range", minimum=0, maximum=10))
    assert not row_shape.grows(row(kind="range", minimum=3, maximum=3))  # no histogram
    assert not row_shape.grows(row(kind="values"))
    assert row_shape.resizable(row(kind="results", lines=5)) and not row_shape.grows(row(kind="results", lines=5))
    assert not row_shape.resizable(row(kind="record"))


def test_the_height_is_bounded_and_goes_at_zero():
    chart = row(kind="chart", mode="histogram")
    assert row_shape.with_height(chart, 80)["height"] == 80
    assert row_shape.with_height(chart, 10_000)["height"] == row_shape.MOST_HEIGHT
    assert "height" not in row_shape.with_height(dict(chart, height=80), -5)
    assert row_shape.resized(chart, 1)["height"] == row_shape.HEIGHT_STEP
    assert row_shape.resized(chart, -1) is None  # at its own height already
    assert row_shape.resized(dict(chart, height=row_shape.MOST_HEIGHT), 1) is None
    assert row_shape.size_of(dict(chart, height=True)) == 0  # damaged: no height


def test_the_results_are_given_lines():
    results = row(kind="results", lines=5)
    assert row_shape.resized(results, 1)["lines"] == 5 + row_shape.LINES_STEP
    assert row_shape.with_height(results, 10_000)["lines"] == 50
    assert row_shape.with_height(results, 0)["lines"] == 3
    assert row_shape.size_of(results) == 5 and "height" not in row_shape.resized(results, 1)


def test_the_types_a_widget_of_one_field_can_take():
    assert row_shape.type_of(row(kind="values")) == "values"
    assert row_shape.type_of(row(kind="range")) == "range"
    assert row_shape.type_of(row(kind="pick", key="kind")) == "pick"
    assert row_shape.type_of(row(kind="pick", key="fid")) == ""  # chooses a feature by its key
    assert row_shape.type_of(row(kind="chart", mode="categories")) == "bars"
    assert row_shape.type_of(row(kind="chart", mode="histogram")) == "histogram"
    assert row_shape.type_of(row(kind="chart", mode="categories", shape="pie")) == "pie"
    assert row_shape.type_of(row(kind="chart", mode="categories", label_expression="upper(kind)")) == ""
    assert row_shape.type_of(row(kind="stat", field="")) == ""
    assert row_shape.changes(row(kind="values"), numeric=False) == ["bars", "values", "pick"]
    assert row_shape.changes(row(kind="values"), numeric=True) == ["bars", "values", "pick", "histogram", "range"]
    assert row_shape.changes(row(kind="stat", field=""), numeric=True) == []


def test_a_widget_made_another_type_keeps_its_layer_field_and_name():
    values = row(kind="values", show_title=False, card="Shops")
    assert row_shape.described(values, "bars") == dict(layer="L", field="kind", title="Kind", show_title=False,
                                                       card="Shops", kind="chart", shape="bars")
    assert row_shape.described(values, "pick") == dict(layer="L", field="kind", title="Kind", show_title=False,
                                                       card="Shops", kind="pick", key="kind")
    chart = row(kind="chart", mode="categories", scope="selection")
    assert row_shape.described(chart, "histogram")["scope"] == "selection"
    assert row_shape.described(chart, "range") == dict(layer="L", field="kind", title="Kind", kind="range")


def test_a_widget_made_another_type_reads_the_layer_found_by_its_name():
    assert row_shape.described(row(kind="values"), "bars", layer="L2")["layer"] == "L2"  # its own id is stale
    assert row_shape.described(row(kind="values"), "bars")["layer"] == "L"


def test_a_card_of_lists_is_left_by_what_enters_its_lists_from_an_end():
    district = row(id="m.w1", kind="pick", key="kind", card="Where")
    place = row(id="m.w2", kind="pick", key="kind", card="Where")
    shops = row(id="m.w3", kind="values", card="Where")
    lists = [district, place, shops]
    assert "card" not in row_shape.described(shops, "pick", rows=lists)  # it would choose under « place »
    assert row_shape.described(shops, "bars", rows=lists)["card"] == "Where"  # no list: it stays in its card
    first = [dict(shops, id="m.w0"), district, place]
    assert "card" not in row_shape.described(first[0], "pick", rows=first)  # « district » would choose under it
    alone = [row(id="m.w4", kind="pick", key="kind", card="Shops"), row(id="m.w5", kind="values", card="Shops")]
    assert row_shape.described(alone[0], "values", rows=alone)["card"] == "Shops"  # no other list in its card
    facts = [row(id="m.w6", kind="values", card="Facts"), row(id="m.w7", kind="range", card="Facts")]
    assert row_shape.described(facts[0], "pick", rows=facts)["card"] == "Facts"  # the only list of its card


def changed(rows, row_id, to):
    """``rows`` with ``row_id`` made a widget of type ``to``, as « Change to » saves it."""
    return [dict({key: value for key, value in other.items() if key != "card"},
                 **row_shape.described(other, to, rows=rows)) if other["id"] == row_id else other for other in rows]


@pytest.mark.parametrize("middle, to", [("pick", "values"), ("values", "pick")])
def test_a_widget_in_the_middle_of_a_card_of_lists_keeps_the_card_whole(middle, to):
    from core.modules import choosers
    rows = [row(id="m.1", kind="pick", key="kind", card="Choose"), row(id="m.2", kind=middle, card="Choose"),
            row(id="m.3", kind="pick", key="kind", card="Choose")]
    if middle == "pick":
        rows[1]["key"] = "kind"
    now = changed(rows, "m.2", to)
    assert now[1]["card"] == "Choose" and model.shared_cards(now) == [("Choose", ["m.1", "m.2", "m.3"])]
    under = [other["id"] for other in choosers.under(now[0], now)]
    assert under == (["m.3"] if to == "values" else ["m.2", "m.3"])  # the last list still chooses under the first


def test_a_name_that_only_said_its_type_says_the_new_one():
    names = {"histogram": ("Histogramme", "Histogram"), "range": ("Plage numérique", "Numeric range")}
    chart = row(kind="chart", mode="histogram", title="histogram")
    assert row_shape.described(chart, "range", names=names)["title"] == "Plage numérique"
    assert row_shape.described(dict(chart, title="Histogramme "), "range", names=names)["title"] == "Plage numérique"
    assert row_shape.described(dict(chart, title="Stars"), "range", names=names)["title"] == "Stars"  # the user's
    assert row_shape.described(dict(chart, title=""), "range", names=names)["title"] == ""


def test_the_project_keeps_a_height_and_drops_a_damaged_one():
    stored = row(kind="range", minimum=0, maximum=10, low=0, high=10)
    heights = [model._row(dict(stored, height=height), "m1").get("height")
               for height in (80, model.MOST_ROW_HEIGHT, 0, -3, model.MOST_ROW_HEIGHT + 1, True, "80")]
    assert heights == [80, model.MOST_ROW_HEIGHT, None, None, None, None, None]
    assert model.shows_only(stored, dict(stored, height=80))  # it only shows the widget: Filter waits for nothing
