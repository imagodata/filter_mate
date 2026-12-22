"""« Choose » with « One · Several » (lot 5, docs/superpowers/specs/2026-12-22-widget-choisir-une-plusieurs-design.md):
a list to pick from chooses one thing or several, and a version that knows only one reads the panel without a wrong
filter."""
import json

import pytest

from core.modules import choosers, criteria, facet_rows, kinds, model, row_shape, twins

pytestmark = pytest.mark.unit


def base(kind="pick", number=1, field="name", layer="P", **more):
    return dict(id=f"m1.w{number}", kind=kind, layer_id=layer, layer_name="Places", field=field, title="", **more)


def make(kind="pick", number=1, **args):
    entry = base(kind, number, **{name: args.pop(name) for name in ("field", "layer") if name in args})
    return kinds.get(kind).make(entry, **args)


def module(*rows):
    return dict(model.make_module([], "A"), rows=[dict(row, id=f"m1.w{n}") for n, row in enumerate(rows, 1)])


def stored(row):
    """As a project gives it back."""
    return model.parse(model.dumps([module(row)]))[0][0]["rows"][0]


def written(row):
    """As the project holds it: what a version of before reads."""
    return json.loads(model.dumps([module(row)]))["modules"][0]["rows"][0]


def condition(row):
    return kinds.get(row["kind"]).condition(row, lambda name: f'"{name}"',
                                            lambda value: f"'{value}'" if isinstance(value, str) else str(value))


def old_clean(stored_row):
    """What 5.1 keeps of a list to pick from: the keys it knows, one thing chosen at most (``choosers._choice`` of
    then)."""
    chosen = stored_row.get("chosen")
    chosen = [value for value in chosen if isinstance(value, (str, int, float))][:1] if isinstance(chosen, list) else []
    return dict(key=stored_row["key"], chosen=chosen, **({"name": stored_row.get("name")} if chosen else {}))


SEVERAL = make(key="id", chosen=[3, 4, 5], name="Bar", mode=choosers.MULTIPLE)


def test_a_list_of_before_is_one_and_says_no_mode():
    row = make(key="id", chosen=[3, 4], name="Bar")
    assert row["chosen"] == [3] and "mode" not in row and "several" not in row
    assert "mode" not in make(key="id", mode=choosers.SINGLE) and "mode" not in make(key="id", mode="other")
    assert choosers.mode_of(row) == choosers.SINGLE


def test_several_keep_all_they_chose_and_the_name_of_the_first():
    assert SEVERAL["chosen"] == [3, 4, 5] and SEVERAL["mode"] == choosers.MULTIPLE and SEVERAL["name"] == "Bar"
    assert choosers.mode_of(SEVERAL) == choosers.MULTIPLE
    assert make(key="id", chosen=[3, 3, None, [1], 4], mode=choosers.MULTIPLE)["chosen"] == [3, 4]
    assert "name" not in make(key="id", name="Bar", mode=choosers.MULTIPLE)


def test_more_than_a_choice_on_the_map_holds_are_none_and_not_a_part():
    """Cut, the list would filter other features than those ticked; none is all of them, as the list says."""
    most = list(range(choosers.MOST_SEVERAL))
    assert make(key="id", chosen=most, mode=choosers.MULTIPLE)["chosen"] == most
    assert make(key="id", chosen=most + [-1], mode=choosers.MULTIPLE)["chosen"] == []
    assert choosers.choose_several(SEVERAL, most + [-1])["chosen"] == []


def test_a_name_left_empty_comes_back_as_it_was():
    """One of a list of values to tick has no name: Several then keeps « name: "" », and the project the same."""
    row = choosers.with_mode(make(key="id", chosen=[3]), choosers.MULTIPLE)
    assert row["name"] == "" and stored(row)["name"] == ""
    assert {key: stored(row)[key] for key in row} == row


def test_several_come_back_from_the_project_as_they_were():
    back = stored(SEVERAL)
    assert {key: back[key] for key in SEVERAL} == SEVERAL and "several" not in back
    assert stored(make(key="id", mode=choosers.MULTIPLE))["chosen"] == []


def test_a_version_of_before_reads_several_as_nothing_chosen():
    """Read as one, the first would filter alone without a word: chosen stays empty, the list says « All »."""
    held = written(SEVERAL)
    assert held["chosen"] == [] and held["several"] == [3, 4, 5] and held["mode"] == choosers.MULTIPLE
    assert old_clean(held)["chosen"] == [] and "name" not in old_clean(held)
    one = written(make(key="id", chosen=[3], name="Bar"))
    assert one["chosen"] == [3] and "several" not in one and "mode" not in one


def test_the_project_is_written_without_changing_the_panels_in_memory():
    panels = [module(SEVERAL)]
    before = json.dumps(panels, sort_keys=True)
    model.dumps(panels)
    assert json.dumps(panels, sort_keys=True) == before
    assert model.stored_modules(panels)[0]["rows"][0]["several"] == [3, 4, 5]
    assert panels[0]["rows"][0]["chosen"] == [3, 4, 5]


def test_several_filter_and_count_as_any_of_them():
    assert condition(SEVERAL) == '"id" IN (3, 4, 5)'
    assert condition(make(key="id", mode=choosers.MULTIPLE)) == ""
    asks = facet_rows.test_of(SEVERAL)
    assert asks(4) and not asks(6)
    assert facet_rows.test_of(make(key="id", mode=choosers.MULTIPLE)) is None


def test_one_to_several_keeps_the_choice_and_back_keeps_the_first():
    one = make(key="id", chosen=[3], name="Bar")
    several = choosers.with_mode(one, choosers.MULTIPLE)
    assert (several["chosen"], several["name"], several["mode"]) == ([3], "Bar", choosers.MULTIPLE)
    back = choosers.with_mode(dict(SEVERAL, name="Bar"), choosers.SINGLE)
    assert (back["chosen"], back["name"]) == ([3], "Bar") and "mode" not in back
    assert choosers.with_mode(make(key="id", mode=choosers.MULTIPLE), choosers.SINGLE)["chosen"] == []
    assert choosers.with_mode(one, choosers.SINGLE) == one


def test_ticking_several():
    row = choosers.choose_several(make(key="id", mode=choosers.MULTIPLE), [5, 3, 5], "Port")
    assert (row["chosen"], row["name"]) == ([5, 3], "Port")
    assert "name" not in choosers.choose_several(row, [])
    assert choosers.choose_several(row, [])["chosen"] == []
    assert choosers.choose_several(row, [4])["name"] == ""


def test_undo_gives_the_mode_back_with_the_choice():
    now = module(choosers.with_mode(SEVERAL, choosers.SINGLE))
    back = model.with_choices(now, [dict(SEVERAL, id="m1.w1")])["rows"][0]
    assert (back["chosen"], back["mode"]) == ([3, 4, 5], choosers.MULTIPLE)
    again = model.with_choices(module(SEVERAL), [dict(choosers.with_mode(SEVERAL, choosers.SINGLE), id="m1.w1")])
    assert again["rows"][0]["chosen"] == [3] and "mode" not in again["rows"][0]


def test_the_mode_of_a_spatial_filter_stays_part_of_its_definition():
    assert "mode" not in model.choice_keys(dict(kind="spatial"))
    assert "mode" in model.choice_keys(dict(kind="pick"))


def test_reset_chooses_nothing_and_keeps_the_mode():
    row = model.neutral(module(SEVERAL))["rows"][0]
    assert row["chosen"] == [] and row["mode"] == choosers.MULTIPLE and "name" not in row


def test_one_and_several_of_one_field_are_one_widget():
    assert twins.identity(SEVERAL) == twins.identity(make(key="id", chosen=[9]))


def test_what_the_band_says_of_several():
    assert criteria._text(SEVERAL) == "Bar +2"
    assert criteria._text(make(key="id", chosen=[3], name="Bar", mode=choosers.MULTIPLE)) == "Bar"
    assert criteria._text(make(key="id", chosen=[3, 4], mode=choosers.MULTIPLE)) == "3 +1"


def test_what_the_agent_is_told():
    told = kinds.get("pick").summary(SEVERAL, True)
    assert told["mode"] == choosers.MULTIPLE and told["chosen"] == [3, 4, 5]
    assert kinds.get("pick").summary(SEVERAL, False)["chosen"] == 3
    assert "mode" not in kinds.get("pick").summary(make(key="id", chosen=[3]), True)


def test_values_ticked_become_a_list_of_several_and_back():
    """« Change to » kept no choice (M7 of the audit of 21/12/2026)."""
    ticked = make("values", field="kind", values=["a", "b", "c"], chosen=["a", "c"])
    assert ticked["chosen"] == ["a", "c"]
    told = row_shape.described(ticked, row_shape.PICK)
    assert (told["chosen"], told["mode"]) == (["a", "c"], choosers.MULTIPLE)
    one = row_shape.described(dict(ticked, chosen=["b"]), row_shape.PICK)
    assert one["chosen"] == ["b"] and "mode" not in one
    assert "chosen" not in row_shape.described(dict(ticked, chosen=["a", "b", "c"]), row_shape.PICK)
    picked = make(field="kind", key="kind", chosen=["a", "c"], mode=choosers.MULTIPLE)
    assert row_shape.described(picked, row_shape.VALUES)["chosen"] == ["a", "c"]
    assert "chosen" not in row_shape.described(make(field="kind", key="kind"), row_shape.VALUES)
    # « no value » ticked: a list does not choose it, it keeps all rather than a part
    assert "chosen" not in row_shape.described(dict(ticked, chosen=["a", None]), row_shape.PICK)


EXPRESSION = make(key="id", chosen=[3, 4], name="Bar", mode=choosers.CUSTOM, expression=' "stars" > 3 ')


def test_an_expression_keeps_what_it_says_and_the_choices_beside_it():
    assert (EXPRESSION["mode"], EXPRESSION["expression"], EXPRESSION["chosen"]) == (
        choosers.CUSTOM, '"stars" > 3', [3, 4])
    assert condition(EXPRESSION) == '("stars" > 3)'
    assert condition(dict(EXPRESSION, expression="")) == ""
    assert make(key="id", mode=choosers.CUSTOM, expression="x" * 1001)["expression"] == ""


def test_a_field_alone_keeps_every_feature_as_in_exploring():
    shown = dict(EXPRESSION, expression='"name"')
    assert condition(shown) == "" and not choosers.filters_by_expression(shown)
    assert facet_rows.told(shown) and choosers.filters_by_expression(EXPRESSION)


def test_the_agent_is_not_told_the_values_an_expression_compares_when_they_are_not_shared():
    assert kinds.get("pick").summary(EXPRESSION, False)["expression"] == ""


def test_an_expression_is_read_back_and_a_version_of_before_sees_nothing_chosen():
    back = stored(EXPRESSION)
    assert {key: back[key] for key in EXPRESSION} == EXPRESSION
    held = written(EXPRESSION)
    assert held["chosen"] == [] and held["several"] == [3, 4] and old_clean(held)["chosen"] == []


def test_from_an_expression_several_find_their_choices_and_one_the_first():
    several = choosers.with_mode(EXPRESSION, choosers.MULTIPLE)
    assert several["chosen"] == [3, 4] and several["mode"] == choosers.MULTIPLE and "expression" not in several
    assert stored(several) == {**several, **{key: stored(several)[key] for key in ("icon", "on")}}
    one = choosers.with_mode(EXPRESSION, choosers.SINGLE)
    assert one["chosen"] == [3] and "mode" not in one and "expression" not in one
    assert choosers.with_mode(make(key="id"), choosers.CUSTOM)["expression"] == ""


def test_an_expression_is_a_choice_undone_reset_and_not_counted_here():
    back = model.with_choices(module(dict(EXPRESSION, expression='"stars" > 4')), [dict(EXPRESSION, id="m1.w1")])
    assert back["rows"][0]["expression"] == '"stars" > 3'
    reset = model.neutral(module(EXPRESSION))["rows"][0]
    assert reset["expression"] == "" and reset["mode"] == choosers.CUSTOM and condition(reset) == ""
    assert facet_rows.test_of(EXPRESSION) is None and not facet_rows.told(EXPRESSION)
    assert facet_rows.told(dict(EXPRESSION, expression=""))
    assert twins.identity(EXPRESSION) == twins.identity(make(key="id"))
    assert criteria._text(dict(EXPRESSION, title="Places")) == "Places" and criteria._text(dict(EXPRESSION, expression="")) == ""
    told = kinds.get("pick").summary(EXPRESSION, True)
    assert (told["mode"], told["expression"], told["chosen"]) == (choosers.CUSTOM, '"stars" > 3', None)
    assert "chosen" not in row_shape.described(dict(EXPRESSION, field="kind", key="kind"), row_shape.VALUES)


def test_values_made_with_a_choice_keep_it_among_their_values():
    row = make("values", field="kind", values=["a", "b"], chosen=["b", "z"])
    assert row["chosen"] == ["b"]
    assert make("values", field="kind", values=["a", "b"])["chosen"] == ["a", "b"]
    # none of them among the values read: all ticked, as a new list; none would keep no feature
    assert make("values", field="kind", values=["a", "b"], chosen=["z"])["chosen"] == ["a", "b"]


def test_a_list_searched_reads_its_layer_without_its_own_choice_only():
    text = '"district" = 2 AND "id" IN (7)'
    # its own condition is in the filter: the other choices of the panel (the district) stay
    assert choosers.search_base(text, ('"id" IN (7)',), ('"district" = 2', '"id" IN (7)')) == '"district" = 2'
    # its choice waits for Filter: what the panel wrote all goes, as the figures of the panel read it
    assert choosers.search_base(text, ('"id" IN (9)',), ('"district" = 2', '"id" IN (7)')) == ""
    assert choosers.search_base("", (), ()) == ""
