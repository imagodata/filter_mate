"""Regression tests for combining a new filter with an existing subset string.

2026-09-14: a GeoPackage layer already filtered as a target carries a subset
of the form ``ROWID IN (SELECT id FROM "rtree_..." WHERE ...) AND
ST_Intersects(..., ST_MakeValid(ST_GeomFromText('...', 2154)))``. When that
layer became the source of the next step, the combiners saw the ``WHERE``
and blindly dropped one trailing ``)`` (legacy handling for malformed
subsets), producing invalid SQL: SQLite answered "incomplete input" and the
source layer showed 0 features.
"""

import re

import pytest

from core.filter.expression_builder import build_combined_filter_expression
from filtermate_core.filter.expression_combiner import combine_with_old_subset
from filtermate_core.tasks.builders.subset_string_builder import SubsetStringBuilder


RTREE_OLD_SUBSET = (
    'ROWID IN (SELECT id FROM "rtree_troncon_de_route_geometrie" '
    'WHERE minx <= 584218.8 AND maxx >= 551572.5) '
    'AND ST_Intersects(ST_PointOnSurface("geometrie"), '
    "ST_MakeValid(ST_GeomFromText('Polygon ((0 0, 1 0, 1 1, 0 0))', 2154)))"
)
NEW_EXPRESSION = '"importance" in (\'1\', \'2\', \'3\', \'4\')'
# Legacy malformed subset: one closing parenthesis too many after the WHERE.
LEGACY_UNBALANCED_OLD_SUBSET = '"fid" IN (SELECT id FROM t WHERE a = 1))'


def _is_balanced(expression: str) -> bool:
    return expression.count('(') == expression.count(')')


def _squash(expression: str) -> str:
    # The combiners split the old subset at WHERE and re-join with a space;
    # the sanitizer collapses that double space before setSubsetString.
    return re.sub(r'\s+', ' ', expression)


@pytest.mark.parametrize(
    "combine",
    [
        pytest.param(
            lambda new, old: combine_with_old_subset(new, old, 'AND', 'spatialite'),
            id="expression_combiner",
        ),
        pytest.param(
            lambda new, old: build_combined_filter_expression(new, old, 'AND'),
            id="expression_builder",
        ),
        pytest.param(
            lambda new, old: SubsetStringBuilder.__new__(SubsetStringBuilder)._manual_combine(
                new, old, 'AND'
            ),
            id="subset_string_builder",
        ),
    ],
)
class TestCombineKeepsBalancedOldSubset:
    def test_rtree_prefilter_subset_is_kept_verbatim(self, combine):
        assert _is_balanced(RTREE_OLD_SUBSET)

        combined = _squash(combine(NEW_EXPRESSION, RTREE_OLD_SUBSET))

        assert _is_balanced(combined), combined
        assert RTREE_OLD_SUBSET in combined
        assert combined.index(RTREE_OLD_SUBSET) < combined.index(NEW_EXPRESSION)
        assert ' AND ' in combined[len(RTREE_OLD_SUBSET):]

    def test_legacy_excess_parenthesis_is_still_dropped(self, combine):
        combined = _squash(combine(NEW_EXPRESSION, LEGACY_UNBALANCED_OLD_SUBSET))

        assert _is_balanced(combined), combined
        assert '"fid" IN (SELECT id FROM t WHERE a = 1)' in combined
        assert 'a = 1))' not in combined


def test_none_operator_replaces_old_subset():
    # REPLACE mode: the combine option is off, the old subset is dropped.
    assert combine_with_old_subset(NEW_EXPRESSION, RTREE_OLD_SUBSET, None, 'spatialite') == NEW_EXPRESSION


# ---------------------------------------------------------------------------
# 2026-11-12: has_or_outside_subqueries (a target subset combined under OR)
# ---------------------------------------------------------------------------

_EXISTS_A = 'EXISTS (SELECT 1 FROM "s"."a" AS __source WHERE ST_Intersects("t"."geom", __source."geom"))'
_EXISTS_B = 'EXISTS (SELECT 1 FROM "s"."b" AS __source WHERE "x" = 1 OR "y" = 2)'


@pytest.mark.parametrize("expression, expected", [
    (f"({_EXISTS_A}) OR ({_EXISTS_B})", True),
    (f"(({_EXISTS_A}) OR ({_EXISTS_B})) AND ({_EXISTS_A})", True),        # at any depth
    (f"(\"nature\" = 'x') OR ({_EXISTS_A})", True),
    (f"({_EXISTS_A}) AND ({_EXISTS_B})", False),                          # the OR is inside the subquery
    (f"(\"t\".\"geom\" && (SELECT ST_Extent(g) FROM s WHERE a OR b)) AND {_EXISTS_A}", False),
    (f"NOT ({_EXISTS_A})", False),
    ("\"nature\" = 'x OR y'", False),                                    # a literal
    ("\"OR\" = 1", False),                                                # a quoted name
    ("\"color\" = 1", False),
    ("", False),
    (None, False),
])
def test_has_or_outside_subqueries(expression, expected):
    from filtermate_core.filter.expression_combiner import has_or_outside_subqueries
    assert has_or_outside_subqueries(expression) is expected


# ---------------------------------------------------------------------------
# 2026-11-12 (review): is_exists_conjunction, combine_target_subset
# ---------------------------------------------------------------------------

_PREFILTER = '("t"."geom" && (SELECT ST_Extent(g) FROM "s"."a" AS __source WHERE "id" IN (1, 2)))'


@pytest.mark.parametrize("expression, expected", [
    (_EXISTS_A, True),
    (f"({_EXISTS_A}) AND ({_EXISTS_B})", True),
    (f"{_PREFILTER} AND {_EXISTS_A}", True),                    # the envelope prefilter repeats the EXISTS
    (f"NOT ({_EXISTS_A})", True),
    (f"(\"pk\" IN (1, 2)) AND ({_EXISTS_A})", False),           # a key list beside it
    (f"(\"nature\" = 'x') AND ({_EXISTS_A})", False),
    (f"({_EXISTS_A}) OR ({_EXISTS_B})", False),
    (f"({_EXISTS_A}) AND NOT ({_EXISTS_B})", True),
    (f"({_EXISTS_A}) AND NOT EXISTS (SELECT 1 FROM \"s\".\"b\" AS __source)", True),
    # 2026-12-17: a NOT that covers more than one EXISTS: the chain would negate, or not, the wrong one
    (f"NOT ({_EXISTS_A} AND {_EXISTS_B})", False),
    (f"({_EXISTS_A}) AND NOT ({_PREFILTER} AND {_EXISTS_B})", False),
    (f"NOT (NOT {_EXISTS_A})", False),
    ('"pk" IN (1, 2)', False),
    ("", False),
])
def test_is_exists_conjunction(expression, expected):
    from filtermate_core.filter.expression_combiner import is_exists_conjunction
    assert is_exists_conjunction(expression) is expected


@pytest.mark.parametrize("old, operator, new, expected", [
    ('"a" = 1', "AND", '"a" = 1', '"a" = 1'),
    ('("a" = 1) AND ("b" = 2)', "AND", '"b" = 2', '("a" = 1) AND ("b" = 2)'),
    ('(("a" = 1) OR ("b" = 2)) OR ("c" = 3)', "OR", '( "b" = 2 )', '(("a" = 1) OR ("b" = 2)) OR ("c" = 3)'),
    ('("a" = 1) OR ("b" = 2)', "AND", '"b" = 2', '(("a" = 1) OR ("b" = 2)) AND ("b" = 2)'),
    ('("a" = 1) AND NOT ("b" = 2)', "AND", '"b" = 2', '(("a" = 1) AND NOT ("b" = 2)) AND ("b" = 2)'),
    ('"a" = 1', "AND NOT", '"a" = 1', '("a" = 1) AND NOT ("a" = 1)'),
    # 2026-12-17: taken out once is enough
    ('("a" = 1) AND NOT ("b" = 2)', "AND NOT", '"b" = 2', '("a" = 1) AND NOT ("b" = 2)'),
    ('(("a" = 1) AND NOT ("b" = 2)) AND NOT ("c" = 3)', "AND NOT", '"b" = 2',
     '(("a" = 1) AND NOT ("b" = 2)) AND NOT ("c" = 3)'),
    ('NOT (\n"b" = 2\n)', "AND NOT", '"b" = 2', 'NOT (\n"b" = 2\n)'),
    ('("a" = 1) OR ("b" = 2)', "AND NOT", '"b" = 2', '(("a" = 1) OR ("b" = 2)) AND NOT ("b" = 2)'),
    ('("a" = 1) AND NOT ("b" = 2)', "AND NOT", '"c" = 3', '(("a" = 1) AND NOT ("b" = 2)) AND NOT ("c" = 3)'),
    # NOT binds the first group only
    ('NOT ("b" = 2) OR ("c" = 3)', "AND NOT", '("b" = 2) OR ("c" = 3)',
     '(NOT ("b" = 2) OR ("c" = 3)) AND NOT (("b" = 2) OR ("c" = 3))'),
    ('"a" = 1 OR "b" = 2 AND "c" = 3', "AND", '"c" = 3', '("a" = 1 OR "b" = 2 AND "c" = 3) AND ("c" = 3)'),
    ("\"n\" = 'x AND y'", "AND", "\"n\" = 'x", "(\"n\" = 'x AND y') AND (\"n\" = 'x)"),    # literals stay whole
    ('"a" = 1', "OR", '"a" = 2', '("a" = 1) OR ("a" = 2)'),
    # the same filter again, its own AND NOT or AND at its top level (a Disjoint, an Intersects on PostgreSQL)
    ('("g" IS NOT NULL AND NOT EXISTS (SELECT 1))', "AND", '("g" IS NOT NULL AND NOT EXISTS (SELECT 1))',
     '("g" IS NOT NULL AND NOT EXISTS (SELECT 1))'),
    ('"g" && (SELECT 1) AND EXISTS (SELECT 2)', "AND", '"g" && (SELECT 1) AND EXISTS (SELECT 2)',
     '"g" && (SELECT 1) AND EXISTS (SELECT 2)'),
    # a comment at the end of a filter does not take the parenthesis that closes it
    ('"a" = 1 -- mine', "AND NOT", '"b" = 2', '("a" = 1 -- mine\n) AND NOT ("b" = 2)'),
    ('"a" = 1 -- mine\n', "AND", '"b" = 2 -- theirs', '("a" = 1 -- mine\n) AND ("b" = 2 -- theirs\n)'),
    ("\"a\" = '-- no comment'", "OR", '"b" = 2', "(\"a\" = '-- no comment') OR (\"b\" = 2)"),
])
def test_combine_target_subset_adds_no_duplicate(old, operator, new, expected):
    from filtermate_core.filter.expression_combiner import combine_target_subset
    assert combine_target_subset(old, operator, new) == expected
