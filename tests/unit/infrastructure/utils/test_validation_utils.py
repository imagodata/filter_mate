# -*- coding: utf-8 -*-
"""
Regression tests for validation_utils.is_filter_expression and
should_skip_expression_for_filtering.

Focus: 2026-04-23 fix for operator characters trapped inside SQL string
literals (`'<NULL>'`) being mistaken for top-level comparison operators.
That false positive made the favorites controller push a standalone
COALESCE display expression into the filter widget, which then reached
PostgreSQL as `WHERE COALESCE(...)` → "argument of WHERE must be type
boolean".

Module tested: infrastructure.utils.validation_utils
"""
# NOTE: importing ``infrastructure.utils.validation_utils`` through the
# package triggers ``infrastructure/utils/__init__.py``, which in turn imports
# ``provider_utils`` with a triple-dot relative import that requires the
# plugin to be loaded under its parent package (``filter_mate.*``).
# In the unit-test environment pytest uses the plugin dir as the rootdir, so
# that parent package doesn't exist and the collection fails.
# We load ``validation_utils.py`` straight from disk to sidestep the chain.
import importlib.util
from pathlib import Path

import pytest

_VALIDATION_UTILS_PATH = (
    Path(__file__).resolve().parents[4]
    / "infrastructure" / "utils" / "validation_utils.py"
)
_spec = importlib.util.spec_from_file_location(
    "filter_mate_validation_utils_under_test", _VALIDATION_UTILS_PATH
)
_validation_utils = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_validation_utils)

is_filter_expression = _validation_utils.is_filter_expression
should_skip_expression_for_filtering = _validation_utils.should_skip_expression_for_filtering


class TestIsFilterExpressionFalsePositive:
    """Display expressions with operator-looking literal content must NOT
    be misreported as filter expressions."""

    def test_coalesce_with_null_placeholder_is_not_a_filter(self):
        # Exact shape from the 2026-04-23 bug report.
        expr = "COALESCE( \"identifier\", '<NULL>' )"
        assert is_filter_expression(expr) is False

    def test_coalesce_with_inequality_literal_is_not_a_filter(self):
        expr = "COALESCE(\"label\", '>invalid<')"
        assert is_filter_expression(expr) is False

    def test_concat_with_operator_literal_is_not_a_filter(self):
        expr = "CONCAT(\"a\", ' != ', \"b\")"
        assert is_filter_expression(expr) is False


class TestIsFilterExpressionValidFilters:
    """Valid boolean filters (including ones with literal content that
    *looks* like an operator) must still be recognised."""

    def test_simple_comparison(self):
        assert is_filter_expression('"population" > 1000') is True

    def test_equality(self):
        assert is_filter_expression('"status" = 1') is True

    def test_in_clause(self):
        assert is_filter_expression('"id" IN (1, 2, 3)') is True

    def test_is_not_null(self):
        assert is_filter_expression('"name" IS NOT NULL') is True

    def test_like_with_literal_containing_angle_brackets(self):
        # The '<' inside the literal was previously the only trigger; now
        # only the actual LIKE operator should drive the decision.
        assert is_filter_expression("\"desc\" LIKE '<prefix>%'") is True

    def test_equality_against_placeholder_literal(self):
        # Real filter with the same '<NULL>' placeholder as a comparison value.
        assert is_filter_expression("\"code\" = '<NULL>'") is True

    def test_and_combined(self):
        assert is_filter_expression('"a" = 1 AND "b" > 2') is True

    def test_coalesce_inside_a_comparison_still_a_filter(self):
        # COALESCE used as a value inside a real predicate: the outer '='
        # makes it a filter. Unchanged by the fix.
        expr = "COALESCE(\"label\", '<NULL>') = 'foo'"
        assert is_filter_expression(expr) is True


class TestIsFilterExpressionReadsWholeWords:
    """2026-12-27: the operators were searched as text, so any name holding IN, OR, AND or NOT was a filter."""

    @pytest.mark.parametrize("expression", [
        'importance', '"importance"', 'ORIGINE', '"ORIGINE"', 'COLOR', 'code_insee', 'commandes', '"note"',
        'upper("origine")', 'min("pop")', 'to_int("code")', 'coalesce("ordre", \'a OR b\')', '"nom" -- in the notes',
        'concat(@project_title, "nom")', '"regexp_match"',
        'array_to_string(overlay_intersects(\'communes\', "nom"))',
        "if(is_valid($geometry), 'yes', 'no')", "case when within($geometry, @g) then 'in' else 'out' end",
    ])
    def test_a_field_or_a_display_is_not_a_filter(self, expression):
        assert is_filter_expression(expression) is False
        assert should_skip_expression_for_filtering(expression)[0] is True

    @pytest.mark.parametrize("expression", [
        '"id" IN(1,2)', '"id" in(1,2)', '"id" NOT IN(1)', '"a"=1', '"a"<>1', 'NOT "actif"', 'NOT("actif")',
        '("a")OR("b")', '"n" BETWEEN 1 AND 2', '"n" is not null', '"r" @> 3', '"g" && "h"', '"l\'age" > 3',
        'EXISTS (SELECT 1 FROM t)',
    ])
    def test_an_operator_is_read_whatever_is_around_it(self, expression):
        assert is_filter_expression(expression) is True

    @pytest.mark.parametrize("expression", [
        'regexp_match("n", \'^A\')', 'is_empty($geometry)', 'array_contains("l", 3)',
        'intersects($geometry, @g)', 'within($geometry, @g)', 'contains($geometry, @g)', 'disjoint($geometry, @g)',
        'touches($geometry, @g)', 'ST_DWithin("geom", "g", 3)', "overlay_within('communes')",
        "with_variable('z', geometry(@f), intersects($geometry, @z))", 'coalesce(within($geometry, @g), false)',
        'case when within($geometry, @g) then true else false end',
    ])
    def test_a_function_that_answers_true_or_false_is_a_filter(self, expression):
        assert is_filter_expression(expression) is True

    @pytest.mark.parametrize("expression", [
        'within($geometry, @zone)', 'regexp_match("name", @motif)', "relate($geometry, @g, 'T*T***T**')",
        'intersects($geometry, if(@a, @b, @c))', "overlay_intersects(layer_property('a', 'name'))",
        'overlay_intersects(@layer)', 'file_exists("path")', "is_directory('x')", '"name" NOTNULL', '("name" NOTNULL)',
        'MbrIntersects("geom", BuildMbr(0,0,1,1))', 'MbrWithin("geom", "g")', 'PtDistWithin("geom", MakePoint(0,0), 10)',
        'ST_3DIntersects("geom", "g")', 'ST_3DDWithin("geom", "g", 3)', 'ST_DFullyWithin("geom", "g", 3)',
        'ST_OrderingEquals("geom", "g")', 'ST_PointInsideCircle("geom", 0, 0, 5)', '"a" XOR "b"',
        'try(within($geometry, @g), false)', '((within($geometry, @g)))', 'if(within($geometry, @g), true, false)',
    ])
    def test_a_filter_of_before_is_still_one(self, expression):
        """2026-12-28 (review): the words IN, OR, NOT found inside their names had made them filters, rightly."""
        assert is_filter_expression(expression) is True

    @pytest.mark.parametrize("expression", ["is_file('x')", 'to_bool("active")', 'NOT is_valid($geometry)',
                                            'coalesce(try(regexp_match("n", \'x\')), false)'])
    def test_other_functions_that_test(self, expression):
        assert is_filter_expression(expression) is True

    @pytest.mark.parametrize("expression", [
        'concat("a", is_valid($geometry))', 'regexp_match("name", \'[0-9]+\') + 1', '"a" || regexp_match("name", \'x\')',
        'array_filter("tags", regexp_match(@element, \'x\'))', 'to_string(within($geometry, @g))',
        'aggregate(\'communes\', \'concatenate\', "nom", intersects($geometry, geometry(@parent)))',
        "overlay_intersects('communes', $id)[0]", 'if(within($geometry, @g), 1, 0)', 'relate($geometry, @g)',
        'coalesce("a", is_valid($geometry))', "with_variable('ok', is_valid($geometry), \"name\")",
        'array_contains("l", 3)::text', '',
    ])
    def test_a_value_made_with_a_test_is_a_display(self, expression):
        """2026-12-28 (review): a function that tests was looked for anywhere in the expression."""
        assert is_filter_expression(expression) is False


class TestShouldSkipExpressionForFiltering:
    """should_skip_expression_for_filtering must short-circuit the favorites
    controller path for standalone display expressions, even when the literal
    carries characters that look like operators."""

    def test_standalone_coalesce_with_null_placeholder_is_skipped(self):
        # Regression for the 2026-04-23 favorite-load bug: the favorites
        # controller calls this to decide whether to drop the expression
        # before pushing it to the filtering widget.
        expr = "COALESCE( \"identifier\", '<NULL>' )"
        skip, reason = should_skip_expression_for_filtering(expr)
        assert skip is True
        assert 'COALESCE' in reason

    def test_real_filter_is_not_skipped(self):
        skip, _ = should_skip_expression_for_filtering('"population" > 1000')
        assert skip is False

    def test_empty_expression_is_skipped(self):
        skip, _ = should_skip_expression_for_filtering('')
        assert skip is True
