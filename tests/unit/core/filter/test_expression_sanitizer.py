# -*- coding: utf-8 -*-
"""
Regression tests for sanitize_subset_string().

Focus: 2026-04-23 fix for standalone display expressions (COALESCE, CONCAT,
field-only) leaking into the layer subsetString and reaching PostgreSQL as
`WHERE <display_expression>` → "argument of WHERE must be type boolean".

Module tested: filtermate_core.filter.expression_sanitizer
"""
from filtermate_core.filter.expression_sanitizer import sanitize_subset_string


class TestStandaloneDisplayExpressions:
    """Standalone (not AND/OR-prefixed) display expressions must be stripped."""

    def test_standalone_coalesce_is_cleared(self):
        # Exact shape from the 2026-04-23 bug report:
        # PostgreSQL: `WHERE COALESCE( "identifier", '<NULL>' )`
        expr = "COALESCE( \"identifier\", '<NULL>' )"
        assert sanitize_subset_string(expr) == ''

    def test_standalone_lowercase_coalesce_is_cleared(self):
        expr = "coalesce(\"label\", '')"
        assert sanitize_subset_string(expr) == ''

    def test_standalone_concat_is_cleared(self):
        expr = "concat(\"first\", ' ', \"last\")"
        assert sanitize_subset_string(expr) == ''

    def test_standalone_field_name_is_cleared(self):
        expr = '"identifier"'
        assert sanitize_subset_string(expr) == ''

    def test_standalone_case_without_boolean_is_cleared(self):
        # CASE returning text values (display/classification, not a filter).
        expr = "CASE WHEN \"type\" = 1 THEN 'A' ELSE 'B' END"
        # Has '=' so it still has a comparison operator → considered a filter
        # expression by is_filter_expression. We keep the current behaviour
        # (do not strip) because the inner '=' makes the predicate evaluable.
        assert sanitize_subset_string(expr) == expr


class TestM2HardeningUnknownDisplayFunctions:
    """M2 hardening (audit 2026-04-23, fix 2026-04-27): the previous
    detection only triggered on a hardcoded denylist of QGIS display
    functions. Any future / custom display function bypassed the check.

    The new logic treats ANY function call without a top-level boolean
    operator as a non-WHERE expression.
    """

    def test_unknown_display_function_is_cleared(self):
        # Hypothetical display function not in _DISPLAY_FUNCTION_PREFIXES
        expr = "geom_to_wkt(\"geometry\")"
        assert sanitize_subset_string(expr) == ''

    def test_camelcase_display_function_is_cleared(self):
        expr = "MyCustomDisplay(\"field\", 'sep')"
        assert sanitize_subset_string(expr) == ''

    def test_unknown_function_with_top_level_comparison_preserved(self):
        # Same unknown function but used in a WHERE-compatible comparison —
        # must NOT be stripped.
        expr = "geom_to_wkt(\"geometry\") = 'POINT(0 0)'"
        assert sanitize_subset_string(expr) == expr

    def test_boolean_literal_true_preserved(self):
        # `WHERE TRUE` is a valid SQL clause and must not be stripped.
        assert sanitize_subset_string("TRUE") == "TRUE"

    def test_boolean_literal_false_preserved(self):
        assert sanitize_subset_string("FALSE") == "FALSE"


class TestBooleanFiltersPreserved:
    """Valid boolean filters must pass through untouched."""

    def test_simple_comparison_preserved(self):
        expr = '"population" > 1000'
        assert sanitize_subset_string(expr) == expr

    def test_equality_preserved(self):
        expr = '"status" = 1'
        assert sanitize_subset_string(expr) == expr

    def test_in_clause_preserved(self):
        expr = '"id" IN (1, 2, 3)'
        assert sanitize_subset_string(expr) == expr

    def test_is_null_preserved(self):
        expr = '"name" IS NOT NULL'
        assert sanitize_subset_string(expr) == expr

    def test_and_combined_preserved(self):
        expr = '"a" = 1 AND "b" > 2'
        assert sanitize_subset_string(expr) == expr

    def test_coalesce_with_equality_preserved(self):
        # COALESCE used inside a boolean comparison is a legit filter.
        expr = "COALESCE(\"label\", '') = 'foo'"
        # The outer expression has '=', so is_filter_expression returns True
        # and Phase -1 does not short-circuit. Sanitizer leaves it alone.
        assert sanitize_subset_string(expr) == expr


class TestBooleanReturningFunctionsPreserved:
    """Regression 2026-04-27: the M2 hardening's generic-function-call rule
    wiped any `IDENT(...)` without a top-level boolean operator, which broke
    the chain-filter cascade. Target-layer subsets are pushed as
    `EXISTS (SELECT 1 FROM <source> AS __source WHERE ST_Intersects(...))`
    — a single function call whose body is wrapped in parens, so no
    boolean operator surfaces at depth 0. They must survive sanitization.
    """

    def test_exists_subquery_preserved(self):
        expr = (
            'EXISTS (SELECT 1 FROM "tmp"."fm_chain_xxx" AS __source '
            'WHERE ST_Intersects("target"."geom", __source.geom))'
        )
        assert sanitize_subset_string(expr) == expr

    def test_exists_lowercase_preserved(self):
        expr = 'exists(SELECT 1 FROM s)'
        assert sanitize_subset_string(expr) == expr

    def test_not_clause_preserved(self):
        expr = 'NOT ("field" = 5)'
        assert sanitize_subset_string(expr) == expr

    def test_not_no_space_preserved(self):
        expr = 'NOT("field" = 5)'
        assert sanitize_subset_string(expr) == expr

    def test_chained_exists_preserved(self):
        expr = 'EXISTS (SELECT 1 FROM s) AND "foo" = 1'
        assert sanitize_subset_string(expr) == expr


class TestSpatialPredicatesPreserved:
    """Regression 2026-04-29: spatialite (and PostGIS) cascades push a
    standalone `ST_Intersects(...)` (or any ST_* predicate) onto target
    layers. These are boolean-returning function calls without a top-level
    boolean operator, which made the M2 generic-function-call rule wipe
    them — the cascade then silently no-oped (target layer subset = ''
    → completion handler logs "filter already applied" against the
    pre-existing empty subset, distant features stay fully visible).

    Same regression class as the EXISTS/NOT 2026-04-27 fix, just a
    different family of boolean-returning functions.
    """

    def test_st_intersects_preserved(self):
        expr = (
            "ST_Intersects(geom, MakeValid("
            "GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))', 31370)))"
        )
        assert sanitize_subset_string(expr) == expr

    def test_st_contains_preserved(self):
        expr = "ST_Contains(\"geometry\", GeomFromText('POINT(1 1)', 31370))"
        assert sanitize_subset_string(expr) == expr

    def test_st_within_preserved(self):
        expr = "ST_Within(geom, GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))', 4326))"
        assert sanitize_subset_string(expr) == expr

    def test_st_dwithin_preserved(self):
        # ST_DWithin takes a third arg (distance); balanced-parens check
        # must walk past the inner GeomFromText close and still see the
        # outer ST_DWithin close as the terminator.
        expr = "ST_DWithin(geom, GeomFromText('POINT(0 0)', 4326), 100)"
        assert sanitize_subset_string(expr) == expr

    def test_st_touches_preserved(self):
        expr = "ST_Touches(geom, GeomFromText('LINESTRING(0 0, 1 1)', 4326))"
        assert sanitize_subset_string(expr) == expr

    def test_st_overlaps_preserved(self):
        expr = "ST_Overlaps(geom, GeomFromText('POLYGON((0 0, 2 0, 2 2, 0 2, 0 0))', 4326))"
        assert sanitize_subset_string(expr) == expr

    def test_st_covers_preserved(self):
        expr = "ST_Covers(geom, GeomFromText('POINT(0 0)', 4326))"
        assert sanitize_subset_string(expr) == expr

    def test_st_intersects_lowercase_preserved(self):
        # Spatialite SQL is case-insensitive; the QGIS subsetString may
        # arrive in any case. The allowlist check uppercases first.
        expr = "st_intersects(geom, GeomFromText('POINT(0 0)', 4326))"
        assert sanitize_subset_string(expr) == expr

    def test_st_intersects_with_top_level_and_preserved(self):
        # When ST_Intersects is combined with an attribute filter via AND,
        # the existing top-level-operator path already preserves the
        # expression. Pin this to make sure neither code path drops it.
        expr = (
            "ST_Intersects(geom, GeomFromText('POINT(0 0)', 4326)) "
            "AND \"id\" = 1"
        )
        assert sanitize_subset_string(expr) == expr

    def test_st_intersects_chained_drop_blocked(self):
        # S3 invariant: trailing chained DDL must still be caught even
        # though ST_Intersects is now in the allowlist. The balanced-call
        # check disqualifies any non-empty tail past the closing paren.
        expr = "ST_Intersects(geom, x); DROP TABLE foo; --"
        result = sanitize_subset_string(expr)
        assert "DROP" not in result.upper()
        assert ";" not in result


class TestBooleanFunctionChainBypassBlocked:
    """S3 hardening (audit 2026-04-29): the regex `^(EXISTS|NOT)\\s*\\(` only
    checked the prefix. A payload like `NOT(1=1); DROP TABLE x; --` matched
    and was preserved as a "boolean function call". The balanced-parens
    check now requires the matching `)` to end the expression — chained
    statements / DDL / comments past the close fall through to the
    generic display-expression drop.
    """

    def test_chained_drop_after_not_is_dropped(self):
        # Should NOT be preserved. Sanitizer drops it as display expression.
        expr = "NOT(1=1); DROP TABLE x; --"
        result = sanitize_subset_string(expr)
        assert "DROP" not in result.upper()
        assert ";" not in result

    def test_chained_delete_after_exists_is_dropped(self):
        expr = "EXISTS(SELECT 1) ; DELETE FROM users"
        result = sanitize_subset_string(expr)
        assert "DELETE" not in result.upper()
        assert ";" not in result

    def test_chained_comment_after_not_is_dropped(self):
        expr = "NOT(1=1) -- AND \"secret\" = 'x'"
        result = sanitize_subset_string(expr)
        assert "--" not in result

    def test_unbalanced_parens_dropped(self):
        # Closing paren never reached: not a clean call → not preserved.
        expr = "NOT(SELECT 1 FROM evil"
        result = sanitize_subset_string(expr)
        assert result.strip() == ""

    def test_double_function_call_dropped(self):
        # Two side-by-side calls: `NOT(...)EXISTS(...)`. The first ')' closes
        # the NOT, but trailing tokens disqualify it as a single call.
        expr = "NOT(1=1)EXISTS(SELECT 1)"
        result = sanitize_subset_string(expr)
        assert result.strip() == ""

    def test_not_with_embedded_quote_with_chained_payload_dropped(self):
        # The ';' inside the literal must NOT trick the balanced-parens
        # check, but the trailing DROP after the close must still be caught.
        expr = "NOT(\"x\" = 'a;b'); DROP TABLE x"
        result = sanitize_subset_string(expr)
        assert "DROP" not in result.upper()

    def test_clean_not_with_semicolon_inside_literal_preserved(self):
        # No chained statement — the ';' is only inside the string literal.
        # The balanced check ignores literals; the call is balanced; tail
        # is empty → preserved.
        expr = "NOT(\"label\" = 'a;b')"
        assert sanitize_subset_string(expr) == expr

    def test_clean_exists_with_nested_parens_preserved(self):
        expr = "EXISTS(SELECT 1 FROM s WHERE (a=1 OR b=2))"
        assert sanitize_subset_string(expr) == expr


class TestAndPrefixedCoalesceStillStripped:
    """Prior AND/OR-prefixed stripping must still work after the Phase -1 addition."""

    def test_and_prefixed_coalesce_stripped(self):
        # Valid filter that got a dangling display expression glued on
        expr = '"population" > 1000 AND ( COALESCE( "LABEL", \'<NULL>\' ) )'
        result = sanitize_subset_string(expr)
        assert 'COALESCE' not in result.upper()
        assert '"population" > 1000' in result


class TestEmptyInputs:
    """Empty / None inputs must be returned as-is."""

    def test_empty_string(self):
        assert sanitize_subset_string('') == ''

    def test_none(self):
        assert sanitize_subset_string(None) is None


class TestNonStandardWhitespace:
    """P1-SAN-WS (audit 2026-04-29): the top-level boolean marker scan
    used to compare against literal-space markers (``' AND '``,
    ``' IN '``…). Tab- or `\\v`/`\\f`-separated input survived as a
    "display expression" and got dropped — false negative on legitimate
    filters built by code that emits SQL with non-standard whitespace.

    The fix collapses all whitespace runs in the top-level projection
    to a single ASCII space before the marker scan. The function's
    Phase 3 already normalises output whitespace, so we assert on the
    *normalised* form: not empty + the operator is preserved.
    """

    def test_tab_separated_and_is_recognised_as_filter(self):
        # ``"field"\tAND\tvalue`` shape — the AND must still be detected
        # so the expression is preserved as a filter, not dropped to ''.
        expr = '"a" = 1\tAND\t"b" = 2'
        result = sanitize_subset_string(expr)
        assert result, "tab-separated AND must not be dropped as display expr"
        assert 'AND' in result.upper()
        # Phase 3 normalises whitespace, so spaces (not tabs) survive.
        assert result == '"a" = 1 AND "b" = 2'

    def test_newline_separated_or_is_recognised(self):
        expr = '"a" = 1\nOR\n"b" = 2'
        result = sanitize_subset_string(expr)
        assert result, "newline-separated OR must not be dropped"
        assert 'OR' in result.upper()

    def test_mixed_whitespace_in_clause_is_recognised(self):
        # `IN(` marker must match even with tab separators around it.
        expr = '"x"\tIN\t(1, 2, 3)'
        result = sanitize_subset_string(expr)
        assert result, "tab-separated IN must not be dropped"
        assert 'IN' in result.upper()

    def test_form_feed_between_operands_recognised(self):
        # `\f` is valid SQL whitespace per ANSI grammar — the `=` marker
        # is single-char so detection works regardless, but the output
        # whitespace is normalised by Phase 3.
        expr = '"a"\f=\f"b"'
        result = sanitize_subset_string(expr)
        assert result, "form-feed-separated comparison must not be dropped"
        assert '=' in result

    def test_tab_only_between_keyword_and_operand_for_is_null(self):
        # ' IS NULL' marker requires the space prefix; tab must be
        # normalised to space in the marker scan for the substring
        # match to succeed.
        expr = '"a"\tIS NULL'
        result = sanitize_subset_string(expr)
        assert result, "tab-prefixed IS NULL must not be dropped"
        assert 'IS NULL' in result.upper()

    def test_pre_fix_regression_tab_and_was_dropped(self):
        # Without the P1-SAN-WS fix, this exact shape returned '' because
        # the marker scan compared ``' AND '`` (literal spaces) against a
        # tab-separated projection. Pin the post-fix behaviour.
        expr = '"category" = \'A\'\tAND\t"value" > 10'
        result = sanitize_subset_string(expr)
        assert result != '', (
            "P1-SAN-WS regression: tab-separated AND was dropped as a "
            "display expression"
        )


class TestNativeTranslationSubsets:
    """2026-11-12: subsets written by the native translation (#354) must survive.

    SQLite writes LIKE / ILIKE as GLOB; a quote or a parenthesis in a field
    name made the literal scrub open a false literal. Both wiped the subset
    to '' (``safe_set_subset_string`` then showed the whole layer, silently).
    """

    def test_coalesce_glob_is_a_filter(self):
        expr = "COALESCE(\"nom\", '') GLOB 'R*'"
        assert sanitize_subset_string(expr) == expr

    def test_coalesce_glob_letter_classes_is_a_filter(self):
        expr = "COALESCE(\"nom\", '') GLOB '[rR]*'"
        assert sanitize_subset_string(expr) == expr

    def test_not_glob_on_a_field_with_an_apostrophe(self):
        expr = "NOT (\"nom d'usage\" GLOB 'A*')"
        assert sanitize_subset_string(expr) == expr

    def test_not_over_a_comparison_on_a_field_with_an_apostrophe(self):
        expr = "NOT (\"type d'occupation\" > 2)"
        assert sanitize_subset_string(expr) == expr

    def test_parenthesis_in_a_field_name(self):
        expr = "NOT (\"surface (m2)\" > 2)"
        assert sanitize_subset_string(expr) == expr

    def test_escaped_quote_in_a_field_name(self):
        expr = "NOT (\"a\"\"b\" GLOB 'x*')"
        assert sanitize_subset_string(expr) == expr

    def test_display_expressions_are_still_cleared(self):
        assert sanitize_subset_string("COALESCE(\"nom d'usage\", '')") == ''
        assert sanitize_subset_string("\"nom d'usage\"") == ''

    def test_chained_statement_after_not_is_still_cleared(self):
        assert sanitize_subset_string("NOT (\"a\" = 1); DROP TABLE t; --") == ''

    def test_operator_inside_an_identifier_is_not_a_filter(self):
        # "a = b" is a column name, not a comparison: still a display expression
        assert sanitize_subset_string("COALESCE(\"a = b\", '')") == ''

    def test_quote_in_a_comment_does_not_hide_a_chained_statement(self):
        # S3 (2026-04-29): a quote inside a comment opened a false identifier or literal that swallowed the rest
        for expr in ("NOT(1=1 /* \" */); DROP TABLE t; -- \")",
                     "EXISTS(SELECT 1 /* \" */); DROP TABLE t; -- \")",
                     "NOT(1=1 -- \"\n); DROP TABLE t; -- \"\n)",
                     "NOT(1=1 /* ' */); DROP TABLE t; -- ')"):
            assert sanitize_subset_string(expr) == '', expr

    def test_comment_inside_a_boolean_call_is_kept(self):
        expr = "NOT (\"a\" = 1 /* note */)"
        assert sanitize_subset_string(expr) == expr

    def test_a_column_named_glob_is_not_an_operator(self):
        assert sanitize_subset_string("COALESCE(x, '') || glob || 'y'") == ''

    def test_not_glob_is_a_filter(self):
        expr = "COALESCE(\"nom\", '') NOT GLOB '[rR]*'"
        assert sanitize_subset_string(expr) == expr
