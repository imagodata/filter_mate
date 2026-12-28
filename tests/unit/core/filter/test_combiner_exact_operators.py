"""The combiners always mean ``(old) <operator> (new)``.

2026-10-17, wrong results found by audit:

- substring shortcuts: ``"id" = 1`` is a substring of ``"id" = 12``, so
  AND returned ``"id" = 12`` alone; any textual inclusion returned one side
  whatever the operator; identical expressions under AND NOT returned X
  instead of nothing;
- an old subset containing WHERE (subquery, or a value) was not
  parenthesized: ``a IN (SELECT .. WHERE ..) OR b`` AND ``c`` was evaluated
  ``a OR (b AND c)``, and SubsetStringBuilder left the new side bare
  (``old AND NOT x OR y``);
- OGR: an old subset with FROM in a value was dropped, and an R-tree
  subset was cut after its first WHERE (unbalanced SQL).

The 4.9.2 fixes (R-tree subset kept verbatim, combination unchecked =
replace) are covered by test_expression_combiner.py.
"""

import sqlite3
from pathlib import Path

import pytest

from core.filter.expression_builder import build_combined_filter_expression
from filtermate_core.domain.cross_filter import combine_subset
from filtermate_core.filter.expression_combiner import combine_with_old_filter, combine_with_old_subset
from filtermate_core.tasks.builders.subset_string_builder import SubsetStringBuilder

RTREE_OLD_SUBSET = (
    'ROWID IN (SELECT id FROM "rtree_troncon_de_route_geometrie" '
    'WHERE minx <= 584218.8 AND maxx >= 551572.5) '
    'AND ST_Intersects(ST_PointOnSurface("geometrie"), '
    "ST_MakeValid(ST_GeomFromText('Polygon ((0 0, 1 0, 1 1, 0 0))', 2154)))"
)

COMBINERS = [
    pytest.param(lambda new, old, op: combine_with_old_subset(new, old, op, 'spatialite'), id="expression_combiner"),
    pytest.param(lambda new, old, op: combine_with_old_subset(new, old, op, 'ogr'), id="expression_combiner_ogr"),
    pytest.param(build_combined_filter_expression, id="expression_builder"),
    pytest.param(
        lambda new, old, op: SubsetStringBuilder.__new__(SubsetStringBuilder)._manual_combine(new, old, op),
        id="subset_string_builder",
    ),
]


@pytest.fixture(scope="module")
def table():
    connection = sqlite3.connect(":memory:")
    connection.execute('CREATE TABLE t ("fid" INTEGER PRIMARY KEY, "id" INTEGER, "a" INTEGER, "b" INTEGER, "note" TEXT)')
    rows = [(fid, fid % 20, fid % 3, fid % 5, "WHERE x" if fid % 7 == 0 else "Paris from above") for fid in range(1, 101)]
    connection.executemany('INSERT INTO t VALUES (?, ?, ?, ?, ?)', rows)
    yield connection
    connection.close()


def _fids(table, where):
    return {row[0] for row in table.execute(f'SELECT "fid" FROM t WHERE {where}')}  # nosec B608 - test data


def _expected(table, old, op, new):
    old_set, new_set = _fids(table, old), _fids(table, new)
    return {"AND": old_set & new_set, "OR": old_set | new_set, "AND NOT": old_set - new_set}[op]


CASES = [
    ('"id" = 12', '"id" = 1'),                      # new is a substring of old
    ('"id" = 1', '"id" = 12'),                      # old is a substring of new
    ('"a" = 1 AND "b" = 2', '"b" = 2'),             # new contained in old
    ('"a" = 1', '"a" = 1 OR "b" = 3'),              # old contained in new
    ('"a" = 1', '"a" = 1'),                         # identical
    ('"a" = 1', '( "a" = 1 )'),                     # identical once parenthesized
    ('"fid" IN (SELECT "fid" FROM t WHERE "a" = 0) OR "b" = 1', '"a" = 2'),
    ('"note" = \'WHERE x\' OR "b" = 1', '"a" = 2'),
    ('"note" = \'Paris from above\'', '"b" = 1'),
]


@pytest.mark.parametrize("combine", COMBINERS)
@pytest.mark.parametrize("operator", ["AND", "OR", "AND NOT"])
@pytest.mark.parametrize("old, new", CASES)
def test_combined_subset_selects_old_operator_new(table, combine, operator, old, new):
    combined = combine(new, old, operator)
    assert _fids(table, combined) == _expected(table, old, operator, new), combined


@pytest.mark.parametrize("operator", ["AND", "OR"])
def test_combiner_keeps_one_copy_of_an_identical_expression(operator):
    assert combine_with_old_subset('"a" = 1', ' ( "a"  = 1 ) ', operator, 'spatialite') == '"a" = 1'


def test_identical_expressions_under_and_not_select_nothing():
    combined = combine_with_old_subset('"a" = 1', '"a" = 1', 'AND NOT', 'spatialite')
    assert combined == '( "a" = 1 ) AND NOT ( "a" = 1 )'


def test_spaces_inside_values_make_expressions_different():
    combined = combine_with_old_subset("\"n\" = 'a b'", "\"n\" = 'a  b'", 'AND', 'spatialite')
    assert combined == "( \"n\" = 'a  b' ) AND ( \"n\" = 'a b' )"


class TestOgrOldSubset:
    def test_from_inside_a_value_keeps_the_old_filter(self):
        old = "\"titre\" = 'Paris from above'"
        assert combine_with_old_subset('"b" = 1', old, 'AND', 'ogr') == f'( {old} ) AND ( "b" = 1 )'

    def test_rtree_subset_is_kept_whole(self):
        combined = combine_with_old_subset('"b" = 1', RTREE_OLD_SUBSET, 'AND', 'ogr')
        assert combined == f'( {RTREE_OLD_SUBSET} ) AND ( "b" = 1 )'

    def test_full_select_statement_keeps_its_where_body(self):
        old = 'SELECT * FROM "troncon" WHERE "nature" = \'Route\' AND ("a" = 1 OR "b" = 2)'
        combined = combine_with_old_subset('"c" = 3', old, 'OR', 'ogr')
        assert combined == '( "nature" = \'Route\' AND ("a" = 1 OR "b" = 2) ) OR ( "c" = 3 )'

    def test_select_statement_without_where_is_the_whole_layer(self):
        assert combine_with_old_subset('"c" = 3', 'SELECT * FROM "troncon"', 'OR', 'ogr') == '( 1 = 1 ) OR ( "c" = 3 )'


@pytest.mark.parametrize("operator, expected", [
    (None, '"c" = 3'),        # combination off: replace (it defaulted to AND)
    ('', '"c" = 3'),
    ('OR', '("nature" = \'Route\') OR ("c" = 3)'),
])
def test_combine_with_old_filter_none_replaces(operator, expected):
    assert combine_with_old_filter('"c" = 3', '"nature" = \'Route\'', operator) == expected


def test_no_combine_operator_forced_to_and_in_the_v3_paths():
    root = Path(__file__).resolve().parents[4]
    for relative in ("core/tasks/v3_bridge_handler.py", "core/tasks/executors/spatial_filter_executor.py"):
        source = (root / relative).read_text(encoding="utf-8")
        assert "or 'AND'" not in source and "combine_operator='AND'" not in source, relative


# ---------------------------------------------------------------------------
# 2026-11-12: AND NOT on a layer without a filter takes the new selection out
# of the whole layer (NOT (new)); every combiner returned the new expression,
# keeping only what AND NOT was asked to remove. AND, OR and replace give new.
# ---------------------------------------------------------------------------

NO_OLD_COMBINERS = [
    pytest.param(lambda new, op: combine_with_old_subset(new, '', op, 'spatialite'), id="expression_combiner"),
    pytest.param(lambda new, op: combine_with_old_subset(new, None, op, 'ogr'), id="expression_combiner_ogr"),
    pytest.param(lambda new, op: combine_with_old_filter(new, None, op), id="combine_with_old_filter"),
    pytest.param(lambda new, op: combine_with_old_filter(new, '"x" = 1', op, sanitize_fn=lambda subset: ''),
                 id="combine_with_old_filter_sanitized_away"),
    pytest.param(lambda new, op: build_combined_filter_expression(new, '', op), id="expression_builder"),
    pytest.param(
        lambda new, op: SubsetStringBuilder.__new__(SubsetStringBuilder).combine_expressions(new, None, op).expression,
        id="subset_string_builder",
    ),
]


@pytest.mark.parametrize("combine", NO_OLD_COMBINERS)
@pytest.mark.parametrize("new", ['"a" = 1', '"a" = 1 OR "b" = 3', 'WHERE "b" = 2'])
def test_and_not_without_old_subset_removes_the_new_selection_from_the_layer(table, combine, new):
    combined = combine(new, 'AND NOT')
    everything = _fids(table, "1 = 1")
    assert _fids(table, combined) == everything - _fids(table, new.replace('WHERE ', '')), combined
    assert combined.startswith("NOT (")


@pytest.mark.parametrize("combine", NO_OLD_COMBINERS)
@pytest.mark.parametrize("operator", ["AND", "OR", None])
def test_other_operators_without_old_subset_give_the_new_expression(combine, operator):
    assert combine('"a" = 1', operator) == '"a" = 1'


@pytest.mark.parametrize("combine", NO_OLD_COMBINERS)
def test_a_trailing_comment_does_not_swallow_the_closing_parenthesis(table, combine):
    """2026-11-12 (review): ``NOT ( x -- note )`` commented out its own parenthesis (a syntax error)."""
    combined = combine('"a" = 1 -- the note of a user', 'AND NOT')
    assert _fids(table, combined) == _fids(table, "1 = 1") - _fids(table, '"a" = 1')


def test_the_cross_filter_combiner_survives_a_trailing_comment(table):
    from filtermate_core.domain.cross_filter import combine_subset
    combined = combine_subset("", '"a" = 1 -- the note of a user', "AND NOT")
    assert _fids(table, combined) == _fids(table, "1 = 1") - _fids(table, '"a" = 1')


@pytest.mark.parametrize("combine", COMBINERS + [
    pytest.param(lambda new, old, op: combine_with_old_filter(new, old, op), id="combine_with_old_filter"),
    pytest.param(lambda new, old, op: combine_subset(old, new, op), id="cross_filter"),
])
@pytest.mark.parametrize("operator", ["AND", "OR", "AND NOT"])
@pytest.mark.parametrize("old, new", [
    ('"a" = 1 -- the note of a user', '"b" = 2'),
    ('"a" = 1', '"b" = 2 -- the note of a user'),
    ('"a" = 1 -- one\n', '"b" = 2 -- two'),
    ('"a" = 1 -- one\n OR "a" = 1', '"b" = 2'),
])
def test_a_filter_that_ends_with_a_comment_is_combined(table, combine, operator, old, new):
    """2026-12-27: ``( x -- note ) AND ( y )`` commented out the parenthesis that closes x: the provider refused it."""
    a, b, everything = _fids(table, '"a" = 1'), _fids(table, '"b" = 2'), _fids(table, "1 = 1")
    expected = {"AND": a & b, "OR": a | b, "AND NOT": a & (everything - b)}[operator]
    assert _fids(table, combine(new, old, operator)) == expected
