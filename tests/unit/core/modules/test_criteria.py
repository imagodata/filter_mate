"""What the band over the splitter says of the choices of a panel (core/modules/criteria.py)."""
from core.modules.criteria import criteria, without_choice


def panel(*rows):
    return {"id": "m1", "rows": [dict(row, id=f"m1.w{index}") for index, row in enumerate(rows, 1)]}


def values(chosen, every=("cafe", "bar", "atm", "museum"), **more):
    return dict(kind="values", title="Types", values=list(every), chosen=list(chosen), **more)


def stars(low, high, **more):
    return dict(kind="range", title="Stars", minimum=1, maximum=5000, low=low, high=high, **more)


def texts(*rows):
    return [found.text for found in criteria(panel(*rows))]


def test_a_panel_whose_rows_choose_nothing_has_no_criterion():
    assert texts(values(("cafe", "bar", "atm", "museum")), stars(1, 5000),
                 dict(kind="spatial", title="Zones", mode="single_selection", key="id", chosen=[]),
                 dict(kind="chart", title="Pie"), dict(kind="stat", aggregate="count")) == []


def test_one_or_two_values_are_named_more_are_counted():
    assert texts(values(("cafe",))) == ["cafe"]
    assert texts(values(("cafe", "bar"))) == ["cafe, bar"]
    assert texts(values(("cafe", "bar", "atm"))) == ["Types: 3 / 4"]
    assert texts(values(())) == ["Types: 0"]


def test_a_range_says_the_bounds_moved():
    assert texts(stars(3, 1200)) == ["Stars 3 – 1 200"]
    assert texts(stars(3, 5000)) == ["Stars ≥ 3"]
    assert texts(stars(1, 2.5)) == ["Stars ≤ 2.5"]


def test_the_bars_of_a_chart_and_the_zones_of_a_spatial_filter():
    assert texts(dict(kind="chart", title="Pie", applied_pick={"values": ["cafe"]}),
                 dict(kind="chart", title="Ages", applied_pick={"low": 10, "high": 20, "last": False}),
                 dict(kind="chart", title="Rest", applied_pick={"values": [], "others": True, "named": ["cafe"]}),
                 dict(kind="spatial", title="Zones", mode="multiple_selection", key="id", chosen=[1, 2, 3])) == [
        "cafe", "Ages 10 – 20", "Rest: 1", "Zones: 3"]


def test_a_row_turned_off_is_no_criterion():
    assert texts(values(("cafe",), on=False)) == []


def test_one_criterion_taken_back_leaves_the_others():
    module = panel(values(("cafe",)), stars(3, 1200))
    row = without_choice(module, "m1.w2")
    assert (row["low"], row["high"]) == (1, 5000)
    assert without_choice(module, "m1.w9") is None


def test_the_classes_of_a_cloud_are_named_in_the_words_of_the_user():
    classes = dict(kind="values", title="Classes", values=[1, 2, 6], chosen=[2, 6], coding="las")
    named = {1: "Unclassified", 2: "Ground", 6: "Building"}.get
    assert [found.text for found in criteria(panel(classes), named)] == ["Ground, Building"]
    assert texts(classes) == ["2, 6"]  # without the names: the codes
    plain = dict(classes)
    plain.pop("coding")
    assert [found.text for found in criteria(panel(plain), named)] == ["2, 6"]  # plain values are not class codes
