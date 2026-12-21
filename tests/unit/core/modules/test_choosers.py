"""The widgets that choose one thing or show it: a list, a period, the card of a feature, the results."""
from datetime import date

import pytest

from core.modules import choosers, facet_rows, kinds, model, periods
from core.modules.facets import grouped, in_order

pytestmark = pytest.mark.unit


def base(kind, number=1, field="name", layer="P", **more):
    return dict(id=f"m1.w{number}", kind=kind, layer_id=layer, layer_name="Places", field=field, title="", **more)


def make(kind, number=1, card="", **args):
    entry = base(kind, number, **{name: args.pop(name) for name in ("field", "layer") if name in args})
    row = kinds.get(kind).make(entry, **args)
    return dict(row, card=card) if card else row


def stored(row):
    """As a project gives it back."""
    return model.parse(model.dumps([dict(model.make_module([], "A"), rows=[row])]))[0][0]["rows"][0]


def condition(row):
    return kinds.get(row["kind"]).condition(row, lambda name: f'"{name}"',
                                            lambda value: f"'{value}'" if isinstance(value, str) else str(value))


TODAY = date(2026, 12, 17)


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    """The periods of one click are counted from today (``clean_period``)."""
    monkeypatch.setattr(periods, "today", lambda: TODAY)


def _rows():
    real, periods.today = periods.today, lambda: TODAY
    try:
        return [
            make("pick", key="id", chosen=[12], name="Port"), make("pick", field="district", key="district"),
            make("period", field="seen", low="2026-01-01", high="2026-12-31", preset="year"),
            make("record", key="id", fields=["stars", "open"], subtitle='"type"', chosen=["k1"], name="Café",
                 related=dict(layer_id="V", layer_name="Visits", fields=["day", "status"], field="status",
                              among=["todo"])),
            make("results", key="id", fields=["stars"], related=dict(layer_id="V", layer_name="Visits"), lines=8),
        ]
    finally:
        periods.today = real


ROWS = _rows()


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row["kind"])
def test_a_widget_comes_back_from_the_project_as_it_was(row):
    back = stored(row)
    assert {key: back[key] for key in row} == row
    assert kinds.filters(row["kind"]) and kinds.named_when_new(row["kind"])


@pytest.mark.parametrize("kind, args", [("pick", dict(field="")), ("record", {}), ("results", {}),
                                        ("record", dict(field="", key="id")), ("period", dict(field=""))])
def test_a_widget_without_its_field_or_its_key_is_refused(kind, args):
    with pytest.raises(Exception, match="need"):
        make(kind, **args)


def test_a_list_without_a_key_chooses_the_values_of_its_field():
    row = make("pick", field="district")
    assert row["key"] == "district" and choosers.by_value(row)
    assert not choosers.by_value(make("pick", key="id"))


def test_one_feature_at_most_is_chosen_and_its_name_goes_with_it():
    row = make("pick", key="id", chosen=[3, 4], name="Bar")
    assert row["chosen"] == [3] and row["name"] == "Bar"
    assert "name" not in make("pick", key="id", name="Bar")
    assert choosers.choose(row, 5, "Port")["chosen"] == [5] and choosers.choose(row, 5, "Port")["name"] == "Port"
    assert choosers.choose(row) == {key: value for key, value in dict(row, chosen=[]).items() if key != "name"}
    damaged = kinds.get("pick").clean(dict(row, chosen=[None, [1], float("nan")]), base("pick"))
    assert damaged["chosen"] == [] and "name" not in damaged


def test_yes_or_no_is_a_value_a_list_chooses():
    row = make("pick", field="open", key="open", chosen=[True], name="Yes")
    assert row["chosen"] == [True] and stored(row)["chosen"] == [True]
    assert condition(row) == '"open" IN (True)'
    asks = facet_rows.test_of(row)
    assert asks(True) and not asks(False) and not asks(None)


def test_the_filter_they_write():
    assert condition(make("pick", key="id", chosen=[12])) == '"id" IN (12)'
    assert condition(make("record", key="id", chosen=["a"])) == "\"id\" IN ('a')"
    assert condition(make("results", key="id")) == condition(make("pick", key="id")) == ""
    assert condition(make("period", field="seen")) == ""
    whole = make("period", field="seen", low="2026-01-01", high="2026-12-31")
    assert condition(whole) == "\"seen\" >= '2026-01-01' AND \"seen\" < '2027-01-01'"
    assert condition(dict(whole, low=None)) == "\"seen\" < '2027-01-01'"


def test_a_period_has_its_days_in_order_and_no_name_without_a_day():
    row = make("period", field="seen", low="2026-05-02T10:00:00", high="2026-05-01")
    assert (row["low"], row["high"]) == ("2026-05-01", "2026-05-02") and "preset" not in row
    assert "preset" not in make("period", field="seen", preset="30d")
    assert make("period", field="seen", low="yesterday", high=12)["low"] is None


def test_a_period_of_one_click_is_counted_again_from_today(monkeypatch):
    """« 30 days » saved in May is the last thirty days when the project is opened in December."""
    row = make("period", field="seen", low="2026-05-01", high="2026-05-30", preset="30d")
    assert (row["low"], row["high"], row["preset"]) == ("2026-11-18", "2026-12-17", "30d")
    monkeypatch.setattr(periods, "today", lambda: date(2027, 1, 2))
    assert (stored(row)["low"], stored(row)["high"]) == ("2026-12-04", "2027-01-02")
    year = stored(ROWS[2])
    assert (year["low"], year["high"], year["preset"]) == ("2027-01-01", "2027-12-31", "year")


def test_what_they_ask_of_the_values_read():
    asks = facet_rows.test_of(make("pick", key="id", chosen=[12]))
    assert asks(12) and not asks(13) and not asks(None)
    assert facet_rows.test_of(make("pick", key="id")) is None
    assert facet_rows.test_of(make("period", field="seen")) is None
    asks = facet_rows.test_of(make("period", field="seen", low="2026-01-01", high="2026-01-31"))
    assert [asks(day) for day in ("2025-12-31", "2026-01-01", "2026-01-31T23:59:59", "2026-02-01", None)] == [
        False, True, True, False, False]


def test_what_they_read():
    record, results = ROWS[3], ROWS[4]
    assert facet_rows.column_of(record) == (False, "id")
    assert facet_rows.columns_of(record) == [(False, "id"), (False, "name"), (False, "stars"), (False, "open"),
                                             (True, '"type"')]
    assert facet_rows.linked_to(record) == ("V", [(False, "day"), (False, "status")])
    assert facet_rows.linked_to(results) == ("V", [])
    assert facet_rows.linked_to(make("pick", key="id")) is None
    assert facet_rows.chooses_only(ROWS[0]) and not facet_rows.chooses_only(record)


def test_a_widget_tells_nothing_of_its_own_layer():
    row = make("record", key="id", related=dict(layer_id="P", layer_name="Places"))
    assert "related" not in row


def test_the_results_are_sorted_by_what_is_linked_first():
    assert (ROWS[4]["sort"], ROWS[4]["descending"], ROWS[4]["lines"]) == (choosers.RELATED, True, 8)
    row = make("results", key="id", fields=["stars"])
    assert (row["sort"], row["descending"], row["lines"]) == (choosers.TITLE, False, choosers.LINES)
    assert make("results", key="id", sort="gone")["sort"] == choosers.TITLE
    assert make("results", key="id", lines=1000)["lines"] == choosers.MOST_LINES


def test_the_field_of_the_names_is_not_a_column_again():
    """2026-12-18: an agent listed « name » among the columns of results named by it: « Nom » stood twice."""
    row = make("results", key="id", fields=["name", "tourism", "historic", "open"], sort="name")
    assert row["fields"] == ["tourism", "historic", "open"] and row["sort"] == choosers.TITLE
    kept = dict(make("results", key="id"), fields=["name", "tourism"], sort="tourism")  # as a project stored it
    assert (stored(kept)["fields"], stored(kept)["sort"]) == (["tourism"], "tourism")


def test_a_field_named_as_a_sort_is_sorted_by():
    """« title » and « related » are fields as any other: what sorts by the names is no name of a field."""
    row = make("results", key="id", fields=["title", "related"], sort="title", descending=True)
    assert row["sort"] == "title" != choosers.TITLE
    assert make("results", key="id", fields=["stars"], sort="title")["sort"] == choosers.TITLE  # as first written
    linked = make("results", key="id", sort="related", related=dict(layer_id="V", layer_name="Visits"))
    assert linked["sort"] == choosers.RELATED
    assert kinds.get("results").summary(linked, True)["sort"] == "related"


def test_a_feature_chosen_in_the_results_or_in_the_card_is_the_only_one():
    card, results = dict(ROWS[3], id="m1.w4"), dict(ROWS[4], id="m1.w5", chosen=["k2"], name="Bar")
    assert choosers.other_views(card, [card, results]) == [results]
    assert choosers.other_views(results, [card, results]) == [card]
    assert choosers.other_views(card, [card, dict(ROWS[4], id="m1.w5"), ROWS[0]]) == []  # they hold no choice


def test_reset_chooses_nothing():
    module = dict(model.make_module([], "A"), rows=[dict(row, id=f"m1.w{n}") for n, row in enumerate(ROWS, 1)])
    for row in model.neutral(module)["rows"]:
        assert condition(row) == "" and "name" not in row and "preset" not in row


def test_undo_gives_a_choice_back_with_its_name():
    now = dict(model.make_module([], "A"), rows=[choosers.choose(ROWS[0]), dict(ROWS[2], low=None, high=None)])
    now["rows"][1]["id"] = "m1.w2"
    back = model.with_choices(now, [ROWS[0], dict(ROWS[2], id="m1.w2")])["rows"]
    assert (back[0]["chosen"], back[0]["name"]) == ([12], "Port")
    assert (back[1]["low"], back[1]["preset"]) == ("2026-01-01", "year")


def test_the_lists_of_a_card_follow_the_one_above():
    rows = [make("pick", 1, card="Choose", key="id", layer="D"), make("stat", 2, card="Choose"),
            make("pick", 3, card="Choose", key="id"), make("pick", 4, card="Other", key="id")]
    assert [row["id"] for row in choosers.under(rows[0], rows)] == ["m1.w3"]
    assert choosers.under(rows[2], rows) == [] and choosers.under(rows[1], rows) == []
    assert choosers.under(make("pick", 5, key="id"), rows) == []


def test_the_results_and_the_card_of_a_layer_show_one_choice():
    assert choosers.same_choice(ROWS[3], ROWS[4])
    assert not choosers.same_choice(ROWS[3], dict(ROWS[4], layer_id="other"))
    assert not choosers.same_choice(ROWS[0], ROWS[4])


# --- the dates -----------------------------------------------------------------------


def test_the_periods_of_one_click():
    today = date(2026, 12, 17)
    low, high = periods.bounds("30d", today)
    assert (low, high) == ("2026-11-18", "2026-12-17") and (date.fromisoformat(high) - date.fromisoformat(low)).days == 29
    assert periods.bounds("12m", today) == ("2025-12-18", "2026-12-17")
    assert periods.bounds("year", today) == ("2026-01-01", "2026-12-31")
    assert periods.bounds("", today) == (None, None)
    assert periods.bounds("12m", date(2028, 2, 29))[0] == "2027-03-01"


@pytest.mark.parametrize("value, day", [("2026-12-17", "2026-12-17"), ("2026-12-17T08:00:00Z", "2026-12-17"),
                                        ("2026/12/17", "2026-12-17"), ("17/12/2026", None), ("2026-13-01", None),
                                        (None, None), (20261217, None)])
def test_the_day_of_a_value(value, day):
    assert periods.day_of(value) == day


def test_a_few_days_have_a_bar_each():
    found = periods.spans(["2026-12-15", "2026-12-17", None])
    assert found.unit == "day" and found.starts == ("2026-12-15", "2026-12-16", "2026-12-17")
    assert periods.count(found, ["2026-12-15", "2026-12-15T10:00:00", "2026-12-17", None]) == ([2, 0, 1], 0)
    assert periods.last_day(found, 2) == "2026-12-17"


def test_the_last_two_years_have_a_bar_for_each_month_and_what_is_older_is_told():
    values = ["2016-02-24", "2024-12-31", "2025-01-01", "2026-12-16", "2026-12-01"]
    found = periods.spans(values)
    assert found.unit == "month" and len(found.starts) == 24
    assert (found.starts[0], found.starts[-1]) == ("2025-01-01", "2026-12-01")
    assert (found.first, found.last) == ("2016-02-24", "2026-12-16")
    counts, older = periods.count(found, values)
    assert (counts[0], counts[-1], sum(counts), older) == (1, 2, 3, 2)
    assert periods.last_day(found, 23) == "2026-12-31" and periods.last_day(found, 0) == "2025-01-31"


def test_old_dates_have_a_bar_for_each_year():
    found = periods.spans([f"{year}-06-01" for year in range(1990, 2021)])
    assert found.unit == "year" and len(found.starts) == 24 and found.starts[-1] == "2020-01-01"
    assert periods.last_day(found, 23) == "2020-12-31"
    assert periods.spans([None, "no"]) is None


# --- what they read together ----------------------------------------------------------


def test_the_order_of_values_of_any_kind():
    values = [None, "bar", 3, "Café", "Bar", 1.5, True]
    assert sorted(values, key=in_order) == [True, 1.5, 3, "bar", "Bar", "Café", None]


def test_the_children_of_each_parent():
    assert grouped({1: 10, 2: 20, 3: None}, {7: 10.0, 8: 10, 9: 30, 6: None}) == {1: [7, 8]}
    assert grouped({1: 10}, {7: "10", 8: "11"}) == {1: [7]}  # a key kept as a text
    assert grouped({1: 10, 2: 20}, {7: 10, 8: 10, 9: 20}, frozenset({8})) == {1: [8]}


# --- « List · Card »: the results and the card of a feature are one widget (21/12/2026) -----------------------------

RELATED = dict(layer_id="V", layer_name="visits", title="Visits")


def a_list(**more):
    return stored(dict(make("results", key="fid", fields=["kind", "day", "size"], related=RELATED, sort="day",
                            descending=True, lines=8, chosen=[7], name="Seven"), **more))


def test_the_results_made_a_card_keep_the_feature_chosen_and_come_back_as_they_were():
    results = a_list(title="Places", show_title=True, card="Around")
    card = choosers.switched(results)
    assert card["kind"] == "record" and (card["chosen"], card["name"]) == ([7], "Seven")
    assert (card["id"], card["layer_id"], card["field"], card["key"]) == ("m1.w1", "P", "name", "fid")
    assert (card["title"], card["show_title"], card["card"], card["on"]) == ("Places", True, "Around", True)
    assert card["fields"] == ["kind", "day", "size"] and card["related"]["layer_id"] == "V"
    assert not {"sort", "descending", "lines"} & set(card), "what a card has no use for is not among its settings"
    assert card["other_view"] == dict(fields=["kind", "day", "size"], related=results["related"], sort="day",
                                      descending=True, lines=8)
    assert stored(card) == card, "a project gives it back whole"
    back = choosers.switched(card)
    assert back == dict(results, other_view=choosers.own(card)), "as they were, the card kept beside them in turn"
    assert stored(back) == back and choosers.switched(back) == card


def test_a_card_made_the_results_keeps_its_own_settings_beside_them():
    card = stored(make("record", key="fid", fields=["kind", "day", "size", "more", "last"], subtitle='"kind"',
                       related=dict(RELATED, fields=["when", "who"], field="state", among=["to do"]), chosen=[3],
                       name="Three"))
    results = choosers.switched(card)
    assert results["kind"] == "results" and (results["chosen"], results["name"]) == ([3], "Three")
    assert results["fields"] == ["kind", "day", "size"], "three columns, the first fields of the card"
    assert (results["sort"], results["descending"], results["lines"]) == (":related", True, 5), "as new results"
    assert "subtitle" not in results and results["related"]["fields"] == []
    assert results["other_view"]["fields"] == ["kind", "day", "size", "more", "last"]
    assert results["other_view"]["subtitle"] == '"kind"' and results["other_view"]["related"]["fields"] == ["when", "who"]
    sorted_since = dict(results, sort="kind", descending=False)  # a heading clicked while the list shows
    again = choosers.switched(stored(sorted_since))
    assert again == dict(card, other_view=choosers.own(sorted_since))
    assert choosers.switched(again)["sort"] == "kind"


def test_a_card_without_a_feature_chosen_makes_results_that_choose_none():
    card = stored(make("record", key="fid", fields=["kind"]))
    results = choosers.switched(card)
    assert results["chosen"] == [] and "name" not in results and results["sort"] == ":title"
    assert choosers.switched(results) == dict(card, other_view=choosers.own(results))


def test_what_the_other_view_keeps_is_read_as_a_row_of_that_view():
    """Its bounds are those of the view it is of; what is no setting of it goes, and so does one that is no object."""
    kept = dict(fields=["a", "b", "c", "d", 7], related=dict(RELATED, fields=["x"]), sort="nowhere", descending="yes",
                lines=10_000, subtitle="not of results", other_view=dict(fields=["nested"]), chosen=[1], key="else")
    card = stored(dict(make("record", key="fid", fields=["kind"]), other_view=kept))
    assert card["other_view"] == dict(fields=["a", "b", "c"], related=dict(layer_id="V", layer_name="visits",
                                                                         fields=[], title="Visits"),
                                      sort=":title", descending=True, lines=50)
    assert "other_view" not in stored(dict(make("record", key="fid", fields=["kind"]), other_view=["fields"]))
    assert "other_view" not in stored(dict(make("pick"), other_view=dict(fields=["a"]))), "of the two views only"


def test_a_view_turned_is_no_choice_and_two_views_turned_alike_are_one_widget():
    from core.modules import twins
    results = a_list()
    card = choosers.switched(results)
    assert choosers.turned(results, card) and choosers.turned(card, results)
    assert not choosers.turned(results, results) and not choosers.turned(None, card)
    assert not choosers.turned(results, dict(card, chosen=[8])), "another feature: a choice"
    assert not choosers.turned(results, dict(card, id="m1.w2")) and not choosers.turned(results, dict(card, key="x"))
    assert not choosers.turned(results, dict(card, field="kind")), "named by another field: the widget was edited"
    assert model.shows_only(card, dict(card, other_view={})), "what the other view keeps only shows the row"
    assert twins.identity(card) == twins.identity(dict(card, other_view=dict(fields=["kind"])))
    with pytest.raises(choosers.WidgetError):
        choosers.switched(dict(make("record", key="fid"), field=""))


def test_a_step_undone_gives_its_choice_back_to_a_widget_turned_since():
    """Review of 21/12/2026: a turn changed what ``with_choices`` reads as the definition of the row, and a panel
    that filters by itself kept every choice of the step undone while its layers went back."""
    def panel(*rows):
        return dict(model.make_module([], "A"), rows=list(rows))
    step = a_list(chosen=[], name="")
    card = choosers.switched(a_list())  # chosen since (7), then made a card
    back = model.with_choices(panel(card), [step])["rows"][0]
    assert back["kind"] == "record" and back["chosen"] == [] and "name" not in back
    assert {name: value for name, value in back.items() if name != "chosen"} == {
        name: value for name, value in card.items() if name not in ("chosen", "name")}, "the card it is now"
    assert model.with_choices(panel(a_list()), [choosers.switched(step)])["rows"][0]["chosen"] == []  # the other way
    # A widget edited since keeps what it holds, turned or not
    for edited in (dict(card, key="other"), dict(card, layer_id="M"), dict(card, field="kind"),
                   dict(a_list(), fields=["kind"])):
        assert model.with_choices(panel(edited), [step])["rows"][0] == edited


@pytest.mark.parametrize("sort", [["day"], {"day": 1}, 3, None])
def test_an_order_that_is_no_name_is_that_of_new_results(sort):
    """Review of 21/12/2026: a list or a dict there stopped every panel of the project from opening, and what a card
    keeps of its results (``other_view``) is read from the project as well."""
    results = stored(dict(make("results", key="fid", fields=["kind", "day"]), sort=sort))
    assert results["sort"] == ":title"
    card = stored(dict(make("record", key="fid", fields=["kind"]), other_view=dict(fields=["day"], sort=sort)))
    assert card["other_view"]["sort"] == ":title" and choosers.switched(card)["sort"] == ":title"
