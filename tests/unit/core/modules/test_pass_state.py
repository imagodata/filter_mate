"""What a pass of a panel starts from, and what Unfilter writes back."""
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
    assert pass_state.starting_point('("fid" IN (1, 2)) AND ("x" = 1)', replaced) == (
        f'({USER}) AND ("x" = 1)', (), False)


def test_a_spatial_filter_no_longer_held_verbatim_is_left_and_said():
    left = '("fid" IN (1, 2)) AND ("t" = 1)'
    spatial = entry(left, conditions=['"t" = 1'], spatial=True, base="", left=left)
    rewritten = '("fid" IN (1, 2) OR "x" = 1) AND ("t" = 1)'
    assert pass_state.starting_point(rewritten, spatial) == (rewritten, ('"t" = 1',), True)
    older = entry(left, conditions=['"t" = 1'], spatial=True, base="")  # no "left": kept before 5.2
    assert pass_state.starting_point(left + ' AND ("x" = 1)', older) == (
        left + ' AND ("x" = 1)', ('"t" = 1',), True)
