# -*- coding: utf-8 -*-
"""What each word of « With the filter already set » leaves in a layer (adapters/qgis/target_matches.left)."""
import importlib.util
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit
_PATH = pathlib.Path(__file__).resolve().parents[3] / "adapters" / "qgis" / "target_matches.py"
_SPEC = importlib.util.spec_from_file_location("fm_target_matches_test", _PATH)
reads = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = reads  # its dataclasses look for their module
_SPEC.loader.exec_module(reads)
_COUNT = importlib.util.spec_from_file_location("fm_feature_count_left_test", _PATH.parent / "feature_count.py")
counts = importlib.util.module_from_spec(_COUNT)
_COUNT.loader.exec_module(counts)

LAYER = range(20)  # the identifiers of a layer of 20 features


def filtered_by(way, before, choice):
    """What a layer whose filter keeps ``before`` (None: no filter) shows, once filtered by ``choice`` with ``way``."""
    if before is None:
        return set(LAYER) - choice if way == reads.EXCLUDE else choice
    return {reads.REPLACE: choice, reads.REFINE: before & choice, reads.ADD: before | choice,
            reads.EXCLUDE: before - choice}[way]


@pytest.mark.parametrize("way", reads.WAYS)
@pytest.mark.parametrize("before", [None, {0, 1, 2, 3, 4, 5}, {7}, set()])
@pytest.mark.parametrize("choice", [{0, 1}, {4, 5, 6, 7}, {15}, set()])
def test_it_is_the_number_the_filter_leaves(way, before, choice):
    shown = set(LAYER) if before is None else before
    assert reads.left(way, len(shown), len(shown & choice), len(choice), before is not None) \
        == len(filtered_by(way, before, choice))


@pytest.mark.parametrize("way, shown, kept, everywhere, filtered, said", [
    ("exclude", None, 2, 2, True, None),  # the features shown were not counted
    ("exclude", 6, 2, None, True, 4),  # it needs those shown only
    ("refine", None, 2, None, True, 2),
    ("add", 6, 2, None, True, None),  # the whole layer was not read
    ("add", 6, None, 3, True, None),
    ("replace", 6, 2, None, True, None),
    ("replace", 6, 2, None, False, 2),  # no filter: what is shown is the whole layer
])
def test_a_number_that_is_not_known_gives_none(way, shown, kept, everywhere, filtered, said):
    assert reads.left(way, shown, kept, everywhere, filtered) == said


@pytest.mark.parametrize("way, shown, kept, everywhere, rest, said", [
    ("exclude", 8, 3, 3, 2, 2),  # an expression says nothing of three features (NULL): they go with those it keeps
    ("exclude", 8, 3, 3, None, 5),  # features chosen one by one: all the others stay
    ("refine", 8, 3, 3, 2, 3),  # the other words do not read it
])
def test_an_expression_taken_away_leaves_what_it_says_no_of(way, shown, kept, everywhere, rest, said):
    assert reads.left(way, shown, kept, everywhere, True, rest) == said
    assert reads.left(way, shown, kept, everywhere, False, rest) == said


@pytest.mark.parametrize("way, shown, kept, everywhere, filtered", [
    ("add", 6, 2, 0, True),  # the whole layer was read without a field of the layer: « Add » would hide features
    ("refine", 6, 7, 7, True),
    ("exclude", 6, 7, 7, True),
])
def test_a_number_that_contradicts_its_word_is_not_said(way, shown, kept, everywhere, filtered):
    assert reads.left(way, shown, kept, everywhere, filtered) is None


@pytest.mark.parametrize("way, kept, rest, said, estimate", [
    ("replace", 210, None, 210, False),  # no filter: what the choice keeps, counted, past reltuples (old statistics)
    ("refine", 12, None, 12, False),
    ("add", 12, None, 12, False),
    ("exclude", 12, None, 183, True),  # what is shown less what is chosen: an estimate
    ("exclude", 12, 150, 150, False),  # what an expression taken away leaves, counted
    ("exclude", 210, None, None, False),  # less than nothing: not known
])
def test_what_postgresql_estimates_is_compared_with_nothing_and_what_comes_of_it_is_an_estimate(
        way, kept, rest, said, estimate):
    """A layer without a filter whose count is the ``reltuples`` of PostgreSQL (``feature_count.Estimate``): 195 for
    200 rows, the choice may keep more. Its outcome is not dropped as a contradiction (23/12/2026)."""
    found = reads.left(way, counts.Estimate(195), kept, kept, False, rest)
    assert found == said and isinstance(found, counts.Estimate) is estimate
    assert reads.left("replace", 195, 210, 210, False) is None, "a number counted is still compared"


def test_add_to_a_filter_over_an_estimate_is_an_estimate():
    """« Add » over a layer that shows an estimate: what is shown, and what the choice brings that is not (review of
    #180)."""
    found = reads.left("add", counts.Estimate(195), 5, 20, True)
    assert found == 210 and isinstance(found, counts.Estimate)


@pytest.mark.parametrize("way, kept, said, about", [
    ("replace", 12, 12, False), ("refine", 12, 12, False), ("exclude", 12, 183, True), ("add", 12, 200, True),
    ("refine", 210, None, False), ("exclude", 210, None, False)])
def test_a_result_that_is_not_exactly_what_was_asked_was_counted_all_the_same(way, kept, said, about):
    """2026-12-28: said « ≈ » as an estimate of PostgreSQL is, it was compared with nothing: « Refine » announced more
    features than the layer shows."""
    found = reads.left(way, counts.Approximate(195), kept, 17 if way == "add" else kept, True)
    assert found == said and isinstance(found, counts.Approximate) is about


def test_a_count_is_about_when_a_note_says_why(monkeypatch):
    """« ≈ » wherever such a number is written: ``number`` of FILTERING, the panels, the agent (``Estimate``)."""
    notes = types.SimpleNamespace(result_note=lambda layer: layer)
    monkeypatch.setitem(sys.modules, "fm_left_pkg", types.ModuleType("fm_left_pkg"))
    monkeypatch.setitem(sys.modules, "fm_left_pkg.result_notes", notes)
    monkeypatch.setattr(counts, "__package__", "fm_left_pkg")
    assert counts.of_result("", 12) == 12 and not isinstance(counts.of_result("", 12), counts.Estimate)
    found = counts.of_result("a distance too short", 12)
    assert found == 12 and isinstance(found, counts.Approximate) and found.estimated and found.counted
    whole = counts.Estimate(300_000)  # what PostgreSQL estimates stays one: it was not counted
    assert counts.of_result("a distance too short", whole) is whole and counts.of_result("why", None) is None
