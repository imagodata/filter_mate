"""What a pass of a panel starts from, and what Unfilter writes back."""
from collections import Counter

import pytest

from core.modules import pass_state
from core.modules.cross import fingerprint

pytestmark = pytest.mark.unit

USER = '"kind" = \'a\''
BOTH = '("pop" >= 10) AND ("pop" <= 20)'


def entry(printed, **more):
    return {"print": fingerprint(printed), "conditions": [], **more}


def test_a_layer_the_panel_never_filtered_starts_from_what_it_holds():
    assert pass_state.starting_subset(USER, None) == (USER, False)
    assert pass_state.starting_subset("", {}) == ("", False)


def test_a_layer_still_carrying_the_print_starts_from_its_base():
    current = f'({USER}) AND ("pop" >= 10)'
    kept = entry(current, conditions=['"pop" >= 10'], base=USER)
    assert pass_state.starting_subset(current, kept) == (USER, False)
    assert pass_state.starting_subset("x", dict(kept, base="")) == ("x", True)  # another print
    assert pass_state.starting_subset(current, dict(kept, base="")) == ("", False)  # the base can be empty


def test_a_layer_changed_since_starts_from_what_it_holds_now():
    kept = entry("before", conditions=['"pop" >= 10'], base=USER)
    assert pass_state.starting_subset(USER, kept) == (USER, True)


def test_an_entry_of_5_1_5_without_base_recomposes_the_filter():
    current = f'({USER}) AND ("pop" >= 10) AND ("pop" <= 20)'
    split = entry(current, conditions=['"pop" >= 10', '"pop" <= 20'])
    assert pass_state.starting_subset(current, split) == (USER, False)


def test_an_older_whole_condition_is_cut_like_the_filter_holds_it():
    current = f'({USER}) AND ("pop" >= 10) AND ("pop" <= 20)'
    whole = entry(current, conditions=['"pop" >= 10 AND "pop" <= 20'])
    assert pass_state.starting_subset(current, whole) == (USER, False)
    alone = entry(BOTH, conditions=['"pop" >= 10 AND "pop" <= 20'])
    assert pass_state.starting_subset(BOTH, alone) == ("", False)
    assert pass_state.starting_subset(BOTH, entry(BOTH, conditions=['"pop" >= 10', '"pop" <= 20'])) == ("", False)


def test_an_entry_of_5_1_5_of_a_spatial_pass_starts_from_nothing():
    current = '"id" IN (1, 2)'
    assert pass_state.starting_subset(current, entry(current, spatial=True)) == ("", False)
    assert pass_state.starting_subset(current, entry(current)) == ("", False)  # nothing of the panel to take out


def test_the_words_of_the_widgets_are_recomposed_when_the_provider_rewrote_the_filter():
    held, words = '(USER_REWRITTEN) AND ("pop" >= 10)', f'({USER}) AND ("pop" >= 10)'
    legacy = entry(held, conditions=['"pop" >= 10'])
    assert pass_state.starting_subset(held, legacy, words) == (USER, False)
    assert pass_state.unfilter_subset(held, legacy, words) == USER


def test_unfilter_writes_the_base_or_nothing_when_changed_since():
    current = f'({USER}) AND ("pop" >= 10)'
    kept = entry(current, conditions=['"pop" >= 10'], base=USER)
    assert pass_state.unfilter_subset(current, kept) == USER
    assert pass_state.unfilter_subset(current, dict(kept, base="")) == ""
    assert pass_state.unfilter_subset(USER, kept) is None
    assert pass_state.unfilter_subset("", kept) is None


def test_unfilter_of_an_entry_without_base():
    current = f'({USER}) AND ("pop" >= 10) AND ("pop" <= 20)'
    whole = entry(current, conditions=['"pop" >= 10 AND "pop" <= 20'])
    assert pass_state.unfilter_subset(current, whole) == USER
    assert pass_state.unfilter_subset(current, entry(current, spatial=True)) == ""
    assert pass_state.unfilter_subset(USER, whole) is None


# --- where a pass starts (starting_point) ----------------------------------------------------------------------

def test_a_pass_starts_from_the_words_of_a_layer_the_panel_never_filtered():
    assert pass_state.starting_point('("a"=1)', None, USER) == (USER, (), False)
    assert pass_state.starting_point(USER, {}) == (USER, (), False)


def test_a_pass_starts_from_the_base_of_a_layer_still_carrying_the_print():
    current = f'({USER}) AND ("pop" >= 10)'
    kept = entry(current, conditions=['"pop" >= 10'], base=USER)
    assert pass_state.starting_point(current, kept) == (USER, (), False)


def test_on_a_layer_changed_since_the_conditions_of_the_panel_keep_their_place():
    current = f'("pop" >= 10) AND ({USER})'
    changed = entry("before", conditions=['"pop" >= 10'], base="")
    assert pass_state.starting_point(current, changed) == (current, ('"pop" >= 10',), False)
    gone = entry("before", conditions=['"pop" >= 10 AND "pop" <= 20'], base="")  # cut like the filter holds it
    assert pass_state.starting_point(USER, gone) == (USER, ('"pop" >= 10', '"pop" <= 20'), True)  # nothing held


def test_the_spatial_filter_a_pass_left_is_taken_out_of_a_layer_changed_since():
    left = f'({USER}) AND ("fid" IN (1, 2))'
    spatial = entry(left, spatial=True, base=USER, left=left)
    assert pass_state.starting_point(left + ' AND ("x" = 1)', spatial) == (f'({USER}) AND ("x" = 1)', (), False)
    replaced = entry('"fid" IN (1, 2)', spatial=True, base=USER, left='"fid" IN (1, 2)')  # no combine: replaced
    claimed = Counter([fingerprint(USER)])  # what it replaced is still the own of another panel: it goes back
    assert pass_state.starting_point('("fid" IN (1, 2)) AND ("x" = 1)', replaced, claimed=claimed) == (
        f'({USER}) AND ("x" = 1)', (), False)
    # No one's any more (no panel holds it, the layer does not): not guessed, the pass builds on the layer as it is
    assert pass_state.starting_point('("fid" IN (1, 2)) AND ("x" = 1)', replaced) == (
        '("fid" IN (1, 2)) AND ("x" = 1)', (), True)


def test_a_spatial_filter_no_longer_held_verbatim_is_left_and_said():
    left = '("fid" IN (1, 2)) AND ("t" = 1)'
    spatial = entry(left, conditions=['"t" = 1'], spatial=True, base="", left=left)
    rewritten = '("fid" IN (1, 2) OR "x" = 1) AND ("t" = 1)'
    assert pass_state.starting_point(rewritten, spatial) == (rewritten, ('"t" = 1',), True)
    older = entry(left, conditions=['"t" = 1'], spatial=True, base="")  # no "left": kept before 5.2
    assert pass_state.starting_point(left + ' AND ("x" = 1)', older) == (
        left + ' AND ("x" = 1)', ('"t" = 1',), True)


S, OLD, NEW, ZERO, PARK = '"fid" IN (1,2,3)', "\"rating\" IN ('old')", "\"rating\" IN ('new')", '"old" = 0', "\"kind\" = 'park'"


def spatial_entry(base, held, conditions=()):
    """What a spatial pass recorded on a layer it left holding ``held``, from ``base``."""
    from core.agent.widgets import conjuncts
    return entry(held, conditions=list(conditions), base=base, spatial=True,
                 left=[fingerprint(part) for part in conjuncts(held)])


def claims(*entries):
    found = Counter()
    for one in entries:
        found.update(pass_state.own_prints(one))
    return found


def test_a_base_a_spatial_replace_took_off_and_no_panel_holds_any_more_leaves_the_layer_as_it_is():
    """Review of 20/12/2026 (probe 1): « Ratings » filters the old places, « Areas » replaces that by its zone (its
    base: the old places), « Ratings » now filters the new ones on the zone. Unfilter of « Areas » keeping the filter
    of « Ratings » wrote (old) AND (new): an empty layer, the old places no one's. Not guessed: left as it is, and a
    pass of « Areas » builds on the layer as it is."""
    areas = spatial_entry(OLD, S)
    ratings = entry(f"({S}) AND ({NEW})", conditions=[NEW], base=S)
    current = f"({S}) AND ({NEW})"
    assert pass_state.without_spatial(current, areas, claims(ratings)) is None
    assert pass_state.unfilter_subset(current, areas) is None
    assert pass_state.starting_point(current, areas, None, claims(ratings)) == (current, (), True)
    # Left as it is, the zone still stands there: still the filter of « Areas »; not once it went, nor for a list
    assert pass_state.holds_own(current, areas) and not pass_state.holds_own(NEW, areas)
    assert not pass_state.holds_own(current, ratings)
    # « Ratings » still holds the old places as its own (it did not filter again): they go back
    ratings = entry(OLD, conditions=[OLD], base="")
    assert pass_state.without_spatial(f"({S}) AND ({ZERO})", areas, claims(ratings)) == f"({OLD}) AND ({ZERO})"
    assert pass_state.starting_point(f"({S}) AND ({ZERO})", areas, None, claims(ratings)) == (
        f"({OLD}) AND ({ZERO})", (), False)


def test_the_base_a_pass_records_never_holds_what_its_spatial_filter_left_there():
    """Review of 21/12/2026 (probe 2): « Areas » replaced the old places of « Ratings » by its zone, « Ratings »
    filtered the new ones on it since. A pass of « Areas » leaves the layer as it is (the old places are no one's), its
    zone with it; it recorded that zone in its new base, and its Unfilter put it back, no one's. The base is the layer
    without what « Areas » holds there as its own; the old places are still not guessed."""
    from core.agent.widgets import recomposed
    areas = spatial_entry(OLD, S)
    ratings = entry(f"({S}) AND ({NEW})", conditions=[NEW], base=S)
    current = f"({S}) AND ({NEW})"
    text, own, left = pass_state.starting_point(current, areas, None, claims(ratings))
    assert (text, own, left) == (current, (), True)
    assert pass_state.pass_base(text, own, areas, left) == NEW
    # Its field conditions with it; a zone another panel holds too stays once; the words of the widgets are read
    fields = spatial_entry(OLD, f"({S}) AND ({ZERO})", conditions=[ZERO])
    text, own, left = pass_state.starting_point(f"({S}) AND ({ZERO}) AND ({NEW})", fields, None, claims(ratings))
    assert (own, left) == ((ZERO,), True) and pass_state.pass_base(text, own, fields, left) == NEW
    assert pass_state.pass_base(f"({S}) AND ({S}) AND ({NEW})", (), areas, True) == f"({S}) AND ({NEW})"
    rewritten = f"({S}) AND (rating = 'new')"
    text, own, left = pass_state.starting_point(rewritten, areas, current, claims(ratings))
    assert (text, left) == (current, True) and pass_state.pass_base(text, own, areas, left) == NEW
    # Its zone gone, or not known (no "left", kept before 5.2), or an empty filter: nothing to take out
    assert pass_state.pass_base(NEW, (), areas, True) == NEW
    assert pass_state.pass_base(current, (), entry(S, spatial=True, base=OLD), True) == current
    assert pass_state.pass_base("", (), areas, True) == ""
    # Anywhere else the base is where the pass starts, as before
    for text, own in [(OLD, ()), (current, (NEW,))]:
        assert pass_state.pass_base(text, own, areas, False) == recomposed(text, own, ())
        assert pass_state.pass_base(text, own, ratings, True) == recomposed(text, own, ())
    assert pass_state.pass_base(current, (), None, False) == current


def test_what_a_panel_unfiltered_in_the_same_click_held_never_comes_back_whatever_the_order():
    """Probe 3: the panel above of a duo (T) filters the parks, the spatial « — » below (B) replaces that (its base: the
    parks), T runs again on it, another block adds (old = 0). « Keep » of the duo: T, then B, put the parks back. Both
    take back their own, in either order: what the other block wrote stays alone. The same with nothing added since
    (the layer as B and T left it): nothing stays."""
    below = spatial_entry(PARK, S)
    above = entry(f"({S}) AND ({PARK})", conditions=[PARK], base=S)
    other = entry(f"({S}) AND ({PARK}) AND ({ZERO})", conditions=[ZERO], base=f"({S}) AND ({PARK})")
    current = f"({S}) AND ({PARK}) AND ({ZERO})"
    from core.agent.widgets import recomposed
    above_first = pass_state.without_spatial(recomposed(current, [PARK], ()), below, claims(other), claims(above))
    below_first = recomposed(pass_state.without_spatial(current, below, claims(other), claims(above)), [PARK], ())
    assert above_first == below_first == ZERO
    # Unfilter of the bar, nothing added since: T puts back its base, then B its own, the parks going with T
    current = f"({S}) AND ({PARK})"
    above_first = pass_state.unfilter_subset(pass_state.unfilter_subset(current, above), below, None, Counter(),
                                             claims(above))
    below_first = recomposed(pass_state.without_spatial(current, below, Counter(), claims(above)), [PARK], ())
    assert above_first == below_first == ""
    # Alone, Unfilter of B on a layer it left as it is puts its base back, as always
    assert pass_state.unfilter_subset(S, below) == PARK
    assert pass_state.unfilter_subset(S, below, None, Counter(), Counter()) == PARK


def test_what_a_replace_of_the_same_click_took_off_is_gone_with_it():
    """Review of 21/12/2026: T wrote the parks, the « — » of B replaced them. Unfiltered in one click, B first left
    the layer without them: T has nothing left there, it is not « Changed since »; B last, the same on its zone. A park
    still on the layer beyond what the panels that stay hold, one B kept under an operator, one taken off before B, or
    a panel holding nothing: not gone with the click."""
    above, below = entry(PARK, conditions=[PARK], base=""), spatial_entry(PARK, S)
    assert pass_state.taken_in_click("", above, Counter(), [below])
    assert pass_state.taken_in_click(S, above, None, [None, below])
    assert pass_state.taken_in_click(PARK, above, Counter([fingerprint(PARK)]), [below])  # another panel's park
    assert not pass_state.taken_in_click(PARK, above, Counter(), [below])
    assert not pass_state.taken_in_click(S, above, Counter(), [spatial_entry(PARK, f"({PARK}) AND ({S})")])
    assert not pass_state.taken_in_click(S, above, Counter(), [spatial_entry(ZERO, S)])
    assert not pass_state.taken_in_click(S, above, Counter(), [])
    assert not pass_state.taken_in_click(S, entry("x", base=""), Counter(), [below])
    # Two parks of T, one replaced: one is still to take back
    twice = entry(f"({PARK}) AND ({PARK})", conditions=[PARK, PARK], base="")
    assert not pass_state.taken_in_click(S, twice, Counter(), [below])
    assert pass_state.taken_in_click(S, twice, Counter(), [spatial_entry(f"({PARK}) AND ({PARK})", S)])


def test_a_condition_two_panels_hold_goes_back_as_many_times():
    """Probe 4: the base a spatial « — » replaced held (stars >= 3) of one panel; a twin wrote it again on the zone.
    Unfilter of the spatial filter keeps both: the twin taking back its own leaves the other's."""
    stars = '"stars" >= 3'
    areas = spatial_entry(stars, S)
    first = entry(stars, conditions=[stars], base="")
    twin = entry(f"({S}) AND ({stars})", conditions=[stars], base=S)
    after = pass_state.without_spatial(f"({S}) AND ({stars})", areas, claims(first, twin))
    assert after == f"({stars}) AND ({stars})"
    # The same panel that wrote it again: once
    assert pass_state.without_spatial(f"({S}) AND ({stars})", areas, claims(twin)) == stars


def test_the_base_an_operator_kept_under_a_spatial_filter_is_the_others_own():
    """An operator added the zone to what the layer held (the old places of « Ratings »): « Keep » of « Ratings » took
    them out since. The zone still stands, the spatial filter is still seen there and takes back its zone alone."""
    areas = spatial_entry(OLD, f"({OLD}) AND ({S})")
    assert pass_state.own_prints(areas) == [fingerprint(S)]
    assert pass_state.without_spatial(S, areas) == ""
    assert pass_state.without_spatial(f"({OLD}) AND ({S}) AND ({ZERO})", areas) == f"({OLD}) AND ({ZERO})"
    assert pass_state.own_prints(entry("x", conditions=['"a" >= 1 AND "a" <= 2'])) == [
        fingerprint('"a" >= 1'), fingerprint('"a" <= 2')]


def _quote(value):
    return '"' + value + '"' if not isinstance(value, (int, float)) else repr(value)


def test_the_stage_of_a_spatial_filter_is_worked_out_from_the_base_and_the_widgets_before_it():
    """No pass of the session says it (a project opened again, a Redo): the state before the panel of its source,
    with the conditions of the field widgets placed before it on that layer (I2)."""
    from core.modules import kinds, model
    tab = model.make_module([], "Zones")
    values = dict(kinds.get("values").make(dict(id="m1.w1", kind="values", layer_id="Z", layer_name="Z", field="t",
                                                title=""), values=["a", "b"]), chosen=["a"])
    first = dict(id="m1.w2", kind="spatial", layer_id="Z", on=True)
    later = dict(kinds.get("values").make(dict(id="m1.w3", kind="values", layer_id="Z", layer_name="Z", field="u",
                                               title=""), values=["x", "y"]), chosen=["x"])
    second = dict(id="m1.w4", kind="spatial", layer_id="B", on=True)
    gone = dict(id="m1.w5", kind="spatial", layer_id="C", on=True)
    off = dict(id="m1.w6", kind="spatial", layer_id="Z", on=False)
    tab = dict(tab, rows=[values, first, later, second, gone, off],
               applied={"Z": {"print": "p", "conditions": [], "base": USER},
                        "B": {"print": "q", "conditions": [], "spatial": True, "base": ""},
                        "C": {"print": "r", "conditions": [], "base": "x"}})

    found = pass_state.derived_stages(tab, _quote, _quote, {"Z", "B"})

    assert found == {"m1.w2": f'({USER}) AND ("t" IN ("a"))', "m1.w4": ""}  # C changed since: read as it is
    shown = pass_state.derived_stages(tab, _quote, _quote, {"Z"}, order=["m1.w3", "m1.w2", "m1.w1"])
    assert shown == {"m1.w2": f'({USER}) AND ("u" IN ("x"))'}


def test_no_stage_is_worked_out_for_a_source_an_earlier_spatial_filter_filtered():
    """B1: the base and the widgets before it are what a source held at its step only while no spatial filter of
    the panel filtered it before: a cascade (its target), a « — » that replaced the widgets before it, or a source
    the step itself filtered. Those read the layer as it is; the first step keeps its stage."""
    from core.modules import kinds, model
    tab = model.make_module([], "Zones")

    def spatial(row_id, layer_id, targets, **more):
        return dict(id=row_id, kind="spatial", layer_id=layer_id, on=True, key="id", chosen=[3],
                    targets=[dict(layer_id=key) for key in targets], **more)
    on_z = dict(kinds.get("values").make(dict(id="m1.w1", kind="values", layer_id="Z", layer_name="Z", field="t",
                                              title=""), values=["a", "b"]), chosen=["a"])
    applied = {"Y": {"print": "p", "conditions": [], "base": "y"}, "Z": {"print": "q", "conditions": [], "base": "z"},
               "B": {"print": "r", "conditions": [], "base": "b"}}
    carried = {"Y", "Z", "B"}

    cascade = dict(tab, rows=[spatial("m1.w2", "Y", ["Z"]), spatial("m1.w3", "Z", ["B"])], applied=applied)
    assert pass_state.derived_stages(cascade, _quote, _quote, carried) == {"m1.w2": "y"}
    replaced = dict(tab, rows=[on_z, spatial("m1.w2", "Y", ["Z"]), spatial("m1.w3", "Z", ["B"])], applied=applied)
    assert pass_state.derived_stages(replaced, _quote, _quote, carried) == {"m1.w2": "y"}
    first = dict(tab, rows=[on_z, spatial("m1.w3", "Z", ["B"])], applied=applied)
    assert pass_state.derived_stages(first, _quote, _quote, carried) == {"m1.w3": '(z) AND ("t" IN ("a"))'}
    twice = dict(tab, rows=[spatial("m1.w2", "Z", ["B"]), spatial("m1.w3", "Z", ["Y"])], applied=applied)
    assert pass_state.derived_stages(twice, _quote, _quote, carried) == {"m1.w2": "z"}
    kept = dict(tab, rows=[spatial("m1.w2", "Z", ["B"], filter_source=False), spatial("m1.w3", "Z", ["Y"])],
                applied=applied)
    assert pass_state.derived_stages(kept, _quote, _quote, carried) == {"m1.w2": "z", "m1.w3": "z"}


def test_an_empty_spatial_choice_does_not_hide_the_exact_stage_of_a_later_filter():
    """An empty earlier choice runs no step, so the later list can still propose the source before its filter."""
    from core.modules import model
    empty = dict(id="m1.w1", kind="spatial", layer_id="Y", on=True, key="id", chosen=[],
                 targets=[dict(layer_id="Z")])
    later = dict(id="m1.w2", kind="spatial", layer_id="Z", on=True, key="id", chosen=[3],
                 targets=[dict(layer_id="B")])
    tab = dict(model.make_module([], "Zones"), rows=[empty, later],
               applied={"Z": {"print": "p", "conditions": [], "base": '"id" IN (3, 4)'}})

    assert pass_state.derived_stages(tab, _quote, _quote, {"Z"}) == {"m1.w2": '"id" IN (3, 4)'}


@pytest.mark.parametrize("text", [r"a\b", "a\nb", "a\tb", "L'Isle"])
def test_derived_field_conditions_keep_the_subset_dialect_of_their_layer(text):
    """The stage must read the same value as the pass, including SQL backslashes, newlines and apostrophes."""
    import sqlite3
    from core.modules import kinds, model
    from filtermate_core.filter.pk_formatter import qgis_string_literal, sql_string_literal

    values = dict(kinds.get("values").make(dict(id="m1.w1", kind="values", layer_id="Z", layer_name="Z", field="name",
                                                title=""), values=[text, "other"]), chosen=[text])
    spatial = dict(id="m1.w2", kind="spatial", layer_id="Z", on=True, key="id", chosen=[3],
                   targets=[dict(layer_id="B")])
    tab = dict(model.make_module([], "Zones"), rows=[values, spatial],
               applied={"Z": {"print": "p", "conditions": [], "base": ""}})
    shown = pass_state.derived_stages(tab, _quote, qgis_string_literal, {"Z"},
                                     quote_value_for_layer=lambda key: sql_string_literal if key == "Z" else _quote)

    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE source (name TEXT)")
        db.executemany("INSERT INTO source VALUES (?)", [(text,), ("other",)])
        assert db.execute("SELECT name FROM source WHERE " + shown["m1.w2"]).fetchall() == [(text,)]
