# -*- coding: utf-8 -*-
"""What each word of « With the filter already set » leaves in a layer (adapters/qgis/target_matches.left)."""
import importlib.util
import pathlib
import sys

import pytest

pytestmark = pytest.mark.unit
_PATH = pathlib.Path(__file__).resolve().parents[3] / "adapters" / "qgis" / "target_matches.py"
_SPEC = importlib.util.spec_from_file_location("fm_target_matches_test", _PATH)
reads = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = reads  # its dataclasses look for their module
_SPEC.loader.exec_module(reads)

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
