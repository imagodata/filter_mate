"""
Expression Combiner Module

EPIC-1 Phase E3: Extracted from modules/tasks/filter_task.py

Provides expression combination operations:
- Combine new expressions with existing subset strings
- Support for logical operators (AND, OR, NOT, REPLACE)
- Duplicate expression detection and prevention
- OGR fallback handling for PostgreSQL syntax
- Chain multiple EXISTS filters from different sources (v4.2.9)

Used by FilterEngineTask for building combined filter expressions.

Author: FilterMate Team
Created: January 2026 (EPIC-1 Phase E3)
Updated: January 2026 (v4.2.9 - Filter chaining with multiple EXISTS)
"""

import logging
import re
from enum import Enum
from typing import Optional, List, Dict, Tuple

from .sql_quotes import mask_quoted, matching_close, strip_outer_parens, unmask_quoted

logger = logging.getLogger('FilterMate.Core.Filter.Combiner')


class CombineOperator(Enum):
    """SQL combination operators for filter expressions."""
    AND = "AND"
    OR = "OR"
    NOT = "AND NOT"
    REPLACE = None  # Replace old expression entirely


def normalize_expression(expr: str) -> str:
    """
    Normalize expression for comparison (strip whitespace and outer parentheses).

    2026-10-17: outside string literals and identifiers only; ``'a  b'`` and
    ``'a b'`` are different values, and a ``)`` inside a value is not one of
    the outer parentheses.

    Args:
        expr: Expression to normalize

    Returns:
        str: Normalized expression
    """
    if not expr:
        return ""
    masked, parts = mask_quoted(expr)
    # Normalize whitespace (replace runs with one space), remove outer parentheses
    masked = strip_outer_parens(re.sub(r'\s+', ' ', masked))
    return unmask_quoted(masked, parts)


def _same_expression(first: str, second: str) -> bool:
    """normalize_expression(first) == normalize_expression(second), without unmasking.

    Two texts normalize alike iff their normalized masked forms and their
    quoted parts are equal (stripping spaces and outer parentheses never
    drops a quoted part); unmasking a 100,000-value list costs 30 ms.
    """
    if ''.join(first.split()).strip('()') != ''.join(second.split()).strip('()'):
        return False  # necessary condition, cheap
    first_masked, first_parts = mask_quoted(first)
    second_masked, second_parts = mask_quoted(second)
    return (tuple(first_parts) == tuple(second_parts)
            and strip_outer_parens(' '.join(first_masked.split())) == strip_outer_parens(' '.join(second_masked.split())))


def _strip_where_prefix(expression: str) -> str:
    """``WHERE x`` -> ``x`` (FIX 2026-01-16: no "WHERE WHERE" syntax error)."""
    clean = expression.lstrip()
    if clean.upper().startswith('WHERE '):
        clean = clean[6:].lstrip()
        logger.debug(f"Stripped WHERE prefix from new_expression: '{clean[:50]}...'")
    return clean


def _drop_excess_closing_parens(subset: str) -> str:
    """Legacy malformed subsets: drop trailing ``)`` that close nothing.

    2026-09-14: only when the subset really has an excess closing
    parenthesis (a GeoPackage R-tree prefilter is balanced and ends in
    ``)))``). 2026-10-17: counted outside string literals and identifiers.
    """
    masked, parts = mask_quoted(subset)
    excess = masked.count(')') - masked.count('(')
    if excess <= 0:
        return subset
    trailing = re.search(r'\)+\s*$', masked)
    if not trailing or trailing.group().strip().count(')') < excess:
        return subset
    return unmask_quoted(masked[:trailing.start()] + ')' * (trailing.group().count(')') - excess), parts)


def wrap_combination(old_subset: str, combine_operator: str, new_expression: str) -> str:
    """``( old ) <operator> ( new )``, the only shape every operator is exact in.

    2026-10-17: the combiners split an old subset containing ``WHERE`` (a
    subquery, or a value) and re-joined it unparenthesized, so
    ``a IN (SELECT .. WHERE ..) OR b`` AND ``c`` was evaluated
    ``a OR (b AND c)``, and a space was inserted into values such as
    ``'WHERE x'``. 2026-12-27: a side that ends with a ``--`` comment ends
    its line, or the comment took the closing parenthesis.
    """
    return (
        f'( {closable(_drop_excess_closing_parens(old_subset))} ) {combine_operator} '
        f'( {closable(_strip_where_prefix(new_expression))} )'
    )


def combine_without_old_subset(new_expression: str, combine_operator: Optional[str]) -> str:
    """The filter of a layer that has none yet, under ``combine_operator``.

    2026-11-12: AND NOT takes the new selection out of the whole layer,
    ``NOT ( new )``, as ``( old ) AND NOT ( new )`` takes it out of the old
    filter. The new expression was returned, so AND NOT on a layer without a
    filter kept only what it was asked to remove. AND, OR and no operator
    (replace) give the new expression. As with an old filter, a feature for
    which the new expression is NULL is not kept.
    """
    if (new_expression and new_expression.strip()
            and (combine_operator or '').strip().upper() == CombineOperator.NOT.value):
        # On its own lines: a trailing ``-- comment`` of the expression would
        # otherwise comment out the closing parenthesis.
        return f'NOT (\n{_strip_where_prefix(new_expression)}\n)'
    return new_expression


def _ogr_statement_where(subset: str) -> Optional[str]:
    """WHERE body of an OGR subset written as a full ``SELECT`` statement.

    None when the subset is not a statement (the usual WHERE body, R-tree
    subqueries included); ``1 = 1`` for a statement without WHERE (the whole
    layer). Keywords are searched outside quotes and at parenthesis depth 0.
    """
    masked, parts = mask_quoted(subset)
    if not re.match(r'\s*SELECT\b', masked, re.IGNORECASE):
        return None
    depth = 0
    for match in re.finditer(r'\(|\)|\bWHERE\b', masked, re.IGNORECASE):
        symbol = match.group()
        if symbol == '(':
            depth += 1
        elif symbol == ')':
            depth -= 1
        elif depth == 0:
            return unmask_quoted(masked[match.end():], parts).strip() or '1 = 1'
    return '1 = 1'


def apply_combine_operator(
    primary_key_name: str,
    param_expression: str,
    param_old_subset: Optional[str],
    param_combine_operator: Optional[str]
) -> str:
    """
    Apply SQL set operator to combine with existing subset.

    Used for PostgreSQL IN subqueries with UNION, INTERSECT, EXCEPT operators.

    Args:
        primary_key_name: Primary key field name
        param_expression: The subquery expression
        param_old_subset: Existing subset to combine with (optional)
        param_combine_operator: SQL set operator (UNION, INTERSECT, EXCEPT) (optional)

    Returns:
        str: Complete IN expression with optional combine operator
    """
    if param_old_subset and param_combine_operator:
        return (
            f'"{primary_key_name}" IN ( {param_old_subset} '
            f'{param_combine_operator} {param_expression} )'
        )
    else:
        return f'"{primary_key_name}" IN {param_expression}'


def extract_exists_clauses(expression: str) -> List[Dict[str, str]]:
    """
    Extract all EXISTS clauses from an expression.

    v4.2.9: Used for filter chaining to identify and preserve spatial filters.

    Example:
        Input: "EXISTS (SELECT 1 FROM zone_pop AS __source WHERE ...) AND field='value'"
        Output: [{'sql': 'EXISTS (SELECT 1 FROM zone_pop AS __source WHERE ...)',
                  'table': 'zone_pop', 'alias': '__source'}]

    Args:
        expression: SQL expression potentially containing EXISTS clauses

    Returns:
        List of dicts with extracted EXISTS clause info
    """
    if not expression:
        return []

    exists_clauses = []

    # Find all EXISTS with proper parenthesis matching
    i = 0
    while i < len(expression):
        match = re.search(r'EXISTS\s*\(', expression[i:], re.IGNORECASE)
        if not match:
            break

        start = i + match.start()
        # Find matching closing parenthesis
        paren_count = 0
        j = i + match.end()

        while j < len(expression):
            if expression[j] == '(':
                paren_count += 1
            elif expression[j] == ')':
                if paren_count == 0:
                    # Found matching closing paren
                    exists_sql = expression[start:j + 1]

                    # Extract table name
                    table_match = re.search(
                        r'FROM\s+"?(\w+)"?\s*\.\s*"?(\w+)"?\s+AS\s+(\w+)',
                        exists_sql,
                        re.IGNORECASE
                    )
                    if not table_match:
                        # Try simpler pattern without schema
                        table_match = re.search(
                            r'FROM\s+"?(\w+)"?\s+AS\s+(\w+)',
                            exists_sql,
                            re.IGNORECASE
                        )

                    if table_match:
                        if len(table_match.groups()) == 3:
                            # schema.table AS alias
                            exists_clauses.append({
                                'sql': exists_sql,
                                'schema': table_match.group(1),
                                'table': table_match.group(2),
                                'alias': table_match.group(3),
                                'start': start,
                                'end': j + 1
                            })
                        else:
                            # table AS alias
                            exists_clauses.append({
                                'sql': exists_sql,
                                'schema': 'public',
                                'table': table_match.group(1),
                                'alias': table_match.group(2),
                                'start': start,
                                'end': j + 1
                            })
                    else:
                        # Couldn't parse table name, still include the clause
                        exists_clauses.append({
                            'sql': exists_sql,
                            'schema': 'unknown',
                            'table': 'unknown',
                            'alias': '__source',
                            'start': start,
                            'end': j + 1
                        })

                    i = j + 1
                    break
                else:
                    paren_count -= 1
            j += 1
        else:
            # No matching paren found
            i = j

    return exists_clauses


_SUBQUERY_START = re.compile(r'\(\s*SELECT\b', re.IGNORECASE)
# The left side of the PostgreSQL envelope prefilter, ``"t"."geom" && (SELECT ...)``
# (``~`` for Contains / Covers / Equals), on masked text: a quoted name, maybe qualified.
_PREFILTER_LEFT = re.compile(r'(?:\x04\d+\x05\s*\.\s*)?\x04\d+\x05\s*(?:&&|~)')
_EXISTS_CONJUNCTION_REST = re.compile(r'(?:\s|[()]|\bEXISTS\b|\bNOT\b|\bAND\b)*', re.IGNORECASE)


def _outside_subqueries(masked: str) -> str:
    """Masked text with the bodies of its ``(SELECT ...)`` subqueries removed (an EXISTS keeps its keyword)."""
    kept, i = [], 0
    for match in _SUBQUERY_START.finditer(masked):
        if match.start() < i:
            continue  # inside a subquery already skipped
        kept.append(masked[i:match.start()])
        close = matching_close(masked, match.start())
        i = len(masked) if close < 0 else close + 1
    kept.append(masked[i:])
    return ' '.join(kept)


def has_or_outside_subqueries(expression: str) -> bool:
    """Whether an ``OR`` joins parts of ``expression`` outside its ``(SELECT ...)`` subqueries.

    2026-11-12: a target subset now combines a new geometric filter with the
    previous one under OR, ``(EXISTS (...)) OR (EXISTS (...))``. The filter
    chain, which joins the EXISTS clauses of a source subset with AND, must
    not read that union as an intersection. Literals, quoted names and the
    bodies of the subqueries (an EXISTS, an envelope prefilter) are ignored.

    Args:
        expression: SQL subset string.

    Returns:
        True when an OR combines top-level parts (at any parenthesis depth).
    """
    if not expression:
        return False
    masked, _ = mask_quoted(expression)
    return bool(re.search(r'\bOR\b', _outside_subqueries(masked), re.IGNORECASE))


def is_exists_conjunction(expression: str) -> bool:
    """Whether ``expression`` is nothing but EXISTS clauses joined by AND (each maybe under NOT).

    2026-11-12 (review): the filter chain keeps the EXISTS clauses of a
    source subset only. ``("pk" IN (...)) AND (EXISTS a)`` (a key list, then
    a geometric filter combined under AND) lost its key list. The envelope
    prefilter of the PostgreSQL builder (``"t"."geom" && (SELECT ...)``) is
    allowed: it only repeats a necessary condition of its EXISTS.

    Args:
        expression: SQL subset string.

    Returns:
        True when, literals masked, subqueries and prefilters removed, only
        EXISTS / NOT / AND keywords and parentheses remain (at least one EXISTS),
        and each NOT covers one EXISTS alone.
    """
    if not expression:
        return False
    masked, _ = mask_quoted(expression)
    rest = _PREFILTER_LEFT.sub(' ', _outside_subqueries(masked))
    if not re.search(r'\bEXISTS\b', rest, re.IGNORECASE) or not _EXISTS_CONJUNCTION_REST.fullmatch(rest):
        return False
    # 2026-12-17: NOT (EXISTS a AND EXISTS b) and NOT (<envelope> AND EXISTS a) (AND NOT without a buffer) are no
    # conjunction of EXISTS: the chain, which puts a NOT back in front of the EXISTS it directly precedes, kept the
    # opposite features. Nor is NOT (NOT EXISTS a) (AND NOT of a Disjoint).
    for match in re.finditer(r'\bNOT\b\s*(\()', rest, re.IGNORECASE):
        close = matching_close(rest, match.start(1))
        if close < 0 or re.search(r'\b(?:AND|NOT)\b', rest[match.end():close], re.IGNORECASE):
            return False
    return True


def _top_level_operands(masked: str, operator: str) -> List[str]:
    """Masked operands of ``masked`` joined by ``operator`` (AND / OR) at depth 0, nested ones flattened.

    An operand of ``AND NOT`` keeps its NOT. Under AND, a text with an OR at depth 0 is one operand: in
    ``a OR b AND c``, ``c`` does not bind the whole.
    """
    text = strip_outer_parens(masked)
    operands, depth, start = [], 0, 0
    for match in re.finditer(r'[()]|\bAND\b|\bOR\b', text, re.IGNORECASE):
        part = match.group().upper()
        if part == '(':
            depth += 1
        elif part == ')':
            depth -= 1
        elif depth == 0 and part == operator:
            operands.append(text[start:match.start()])
            start = match.end()
        elif depth == 0 and part == 'OR':
            return [text]
    if not operands:
        return [text]
    operands.append(text[start:])
    flattened = []
    for operand in operands:
        flattened.extend(_top_level_operands(operand, operator))
    return flattened


def combine_target_subset(old_subset: str, combine_operator: str, new_expression: str) -> str:
    """``(old) <operator> (new)``, the subset a target gets from a new geometric filter.

    2026-11-12 (review): filtering again with the same selection wrote
    ``(E) AND (E)``, then ``((E) AND (E)) AND (E)``. Under AND and OR (both
    idempotent) the old subset is kept as it is when the new expression is
    already one of its top-level operands joined by the same operator, or the
    whole old subset. A new selection still adds an operand at each step: the
    subset grows with the number of different filters combined (no cap).
    2026-12-17: so does AND NOT when the old subset already takes the new
    expression out, ``(E) AND NOT (N)`` or ``NOT (N)`` alone.

    Args:
        old_subset: Subset of the target, kept.
        combine_operator: AND, OR or AND NOT.
        new_expression: Filter of the new selection.

    Returns:
        The combined subset string.
    """
    operator = (combine_operator or '').strip().upper()
    if operator in ('AND', 'OR'):
        if _same_expression(old_subset, new_expression):  # its own top level may be cut in operands too
            return old_subset
        masked, parts = mask_quoted(old_subset)
        for operand in _top_level_operands(masked, operator):
            if _same_expression(unmask_quoted(operand, parts), new_expression):
                return old_subset
    elif operator == 'AND NOT':
        masked, parts = mask_quoted(old_subset)
        for operand in _top_level_operands(masked, 'AND'):
            taken_out = re.match(r'\s*NOT\s*(?=\()', operand, re.IGNORECASE)
            body = operand[taken_out.end():].rstrip() if taken_out else ''
            if body and matching_close(body, 0) == len(body) - 1 \
                    and _same_expression(unmask_quoted(body, parts), new_expression):
                return old_subset
    return f"({closable(old_subset)}) {combine_operator} ({closable(new_expression)})"


def closable(expression: str) -> str:
    """``expression`` as it goes between parentheses: a comment that ends it is ended too, or it would take the closing one.

    For ``--`` its line, for a ``/*`` left open its ``*/``.
    """
    _, parts = mask_quoted(expression)
    last = parts[-1] if parts else ''
    if last.startswith('--') and not last.endswith('\n'):
        return f"{expression}\n"
    if last.startswith('/*') and not (last.endswith('*/') and len(last) > 3):
        return f"{expression} */"
    return expression


def adapt_exists_for_nested_context(
    exists_sql: str,
    original_table: str,
    new_alias: str = '__source',
    original_schema: Optional[str] = None
) -> str:
    """
    Adapt an EXISTS clause for use in a nested context.

    v4.2.9: When an EXISTS filter from a source layer is used as source_filter
    in a new EXISTS (for distant layers), table references must be updated.

    Problem:
        Original filter on ducts:
            EXISTS (SELECT 1 FROM zone_pop AS __source
                    WHERE ST_Intersects(ST_PointOnSurface("ducts"."geom"), __source."geom"))

        When used in distant layer context:
            EXISTS (SELECT 1 FROM ducts AS __source WHERE ... AND (original_filter))

        The "ducts"."geom" reference is invalid because "ducts" is not in the FROM clause!
        It should be __source."geom" (the outer EXISTS alias).

    Solution:
        Replace "original_table"."column" with new_alias."column"

    Args:
        exists_sql: The EXISTS SQL to adapt
        original_table: Original table name to replace (e.g., "ducts")
        new_alias: New alias to use (default: "__source")
        original_schema: Optional schema of the original table

    Returns:
        Adapted EXISTS SQL with table references updated
    """
    if not exists_sql or not original_table:
        return exists_sql

    adapted = exists_sql

    # Pattern 1: "schema"."table"."column" → new_alias."column"
    if original_schema:
        pattern1 = rf'"{re.escape(original_schema)}"\s*\.\s*"{re.escape(original_table)}"\s*\.\s*"(\w+)"'
        adapted = re.sub(pattern1, rf'{new_alias}."\1"', adapted, flags=re.IGNORECASE)

    # Pattern 2: "table"."column" → new_alias."column"
    pattern2 = rf'"{re.escape(original_table)}"\s*\.\s*"(\w+)"'
    adapted = re.sub(pattern2, rf'{new_alias}."\1"', adapted, flags=re.IGNORECASE)

    # Pattern 3: table."column" (without quotes on table) → new_alias."column"
    pattern3 = rf'\b{re.escape(original_table)}\s*\.\s*"(\w+)"'
    adapted = re.sub(pattern3, rf'{new_alias}."\1"', adapted, flags=re.IGNORECASE)

    if adapted != exists_sql:
        logger.info("🔄 Adapted EXISTS for nested context:")
        logger.info(f"   → Replaced references to '{original_table}' with '{new_alias}'")
        logger.debug(f"   → Original: {exists_sql[:100]}...")
        logger.debug(f"   → Adapted: {adapted[:100]}...")

    return adapted


def chain_exists_filters(
    old_expression: str,
    new_exists_clause: str,
    combine_operator: str = 'AND'
) -> str:
    """
    Chain multiple EXISTS filters from different sources.

    v4.2.9: Implements filter chaining for sequential filtering scenarios.

    Scenario:
        1. Filter 1 (zone_pop): Spatial selection on source features
           → EXISTS (SELECT 1 FROM zone_pop AS __source WHERE ST_Intersects(...))

        2. Filter 2 (ducts): Buffer intersection from filtered ducts
           → EXISTS (SELECT 1 FROM ducts AS __source WHERE ST_Intersects(..., ST_Buffer(...)))

        Result for distant layers (subducts):
           → EXISTS (zone_pop filter) AND EXISTS (ducts buffer filter)

    This function:
    1. Detects if old_expression contains EXISTS clauses
    2. Verifies new_exists_clause is a valid EXISTS
    3. Combines them with the specified operator
    4. Preserves non-EXISTS conditions from old_expression

    Args:
        old_expression: Existing filter expression (may contain EXISTS)
        new_exists_clause: New EXISTS clause to add
        combine_operator: Logical operator ('AND' or 'OR')

    Returns:
        Combined expression with chained EXISTS filters
    """
    if not old_expression:
        return new_exists_clause

    if not new_exists_clause:
        return old_expression

    # Validate combine_operator
    combine_operator = combine_operator.upper()
    if combine_operator not in ('AND', 'OR'):
        combine_operator = 'AND'

    # Extract EXISTS clauses from old expression
    old_exists_clauses = extract_exists_clauses(old_expression)
    new_exists_clauses = extract_exists_clauses(new_exists_clause)

    logger.info(f"🔗 Filter Chaining: Combining {len(old_exists_clauses)} existing EXISTS with {len(new_exists_clauses)} new EXISTS")

    if old_exists_clauses:
        # Log existing spatial filters
        for i, clause in enumerate(old_exists_clauses):
            logger.debug(f"   → Old EXISTS #{i + 1}: table={clause['table']}")

    if new_exists_clauses:
        # Log new spatial filters
        for i, clause in enumerate(new_exists_clauses):
            logger.debug(f"   → New EXISTS #{i + 1}: table={clause['table']}")

    # Check if new_exists_clause is a valid EXISTS
    is_new_exists = new_exists_clause.strip().upper().startswith('EXISTS')

    if is_new_exists:
        # Both are EXISTS - combine with operator
        # Wrap each part in parentheses for clarity
        combined = f"({old_expression}) {combine_operator} ({new_exists_clause})"

        logger.info(f"   ✅ Combined with {combine_operator}: {len(combined)} chars")
        logger.debug(f"   → Preview: {combined[:200]}...")

        return combined
    else:
        # New expression is not an EXISTS (e.g., field condition)
        # Use standard combination
        combined = f"({old_expression}) {combine_operator} ({new_exists_clause})"

        logger.info(f"   ℹ️ Combined EXISTS with non-EXISTS condition: {len(combined)} chars")

        return combined


def build_chained_distant_filter(
    base_spatial_filter: str,
    new_source_exists: str,
    additional_conditions: Optional[List[str]] = None,
    combine_operator: str = 'AND'
) -> str:
    """
    Build complete filter for distant layer with multiple chained spatial conditions.

    v4.2.9: Main entry point for filter chaining on distant layers.

    Scenario (user's request):
        1. Filter 1: zone_pop → intersects all distant layers
        2. Filter 2: ducts (with buffer) → intersects distant layers while keeping zone_pop filter

    Result for "subducts" layer:
        EXISTS (SELECT 1 FROM zone_pop AS __source
                WHERE ST_Intersects(ST_PointOnSurface("subducts"."geom"), __source."geom")
                AND (__source."id" IN (...)))
        AND
        EXISTS (SELECT 1 FROM ducts AS __source
                WHERE ST_Intersects("subducts"."geom", ST_Buffer(__source."geom", 10)))

    Args:
        base_spatial_filter: First EXISTS filter (e.g., zone_pop)
        new_source_exists: Second EXISTS filter (e.g., ducts with buffer)
        additional_conditions: Optional list of non-spatial conditions to include
        combine_operator: How to combine filters ('AND' or 'OR')

    Returns:
        Complete chained filter expression
    """
    if not base_spatial_filter and not new_source_exists:
        return ""

    if not base_spatial_filter:
        base_expr = new_source_exists
    elif not new_source_exists:
        base_expr = base_spatial_filter
    else:
        # Chain the two EXISTS filters
        base_expr = chain_exists_filters(
            base_spatial_filter,
            new_source_exists,
            combine_operator
        )

    # Add additional conditions if provided
    if additional_conditions:
        for condition in additional_conditions:
            if condition and condition.strip():
                base_expr = f"({base_expr}) {combine_operator} ({condition.strip()})"

    logger.info(f"🎯 Built chained distant filter: {len(base_expr)} chars")
    logger.debug(f"   → Final: {base_expr[:300]}...")

    return base_expr


def detect_filter_chain_scenario(
    source_layer_subset: str,
    custom_expression: Optional[str],
    buffer_expression: Optional[str],
    has_combine_operator: bool
) -> Tuple[str, Dict]:
    """
    Detect the filter chaining scenario based on current state.

    v4.2.9: Analyzes the filtering context to determine the correct chaining strategy.

    Scenarios:
        A. "spatial_only": Only spatial filter (zone_pop), no custom expression
        B. "custom_only": Only custom expression, no spatial filter
        C. "spatial_with_custom": Spatial filter + custom expression (exploring mode)
        D. "spatial_chain": Spatial filter + new spatial filter (buffer) - CHAIN BOTH
        E. "spatial_chain_with_custom": All three - CHAIN spatial, ignore custom for distant

    Args:
        source_layer_subset: Current subsetString of source layer
        custom_expression: Custom expression for exploring
        buffer_expression: Buffer expression for new spatial filter
        has_combine_operator: Whether combine operator is active

    Returns:
        Tuple of (scenario_name, context_dict)
    """
    context = {
        'has_spatial_filter': False,
        'has_custom_expression': bool(custom_expression and custom_expression.strip()),
        'has_buffer_expression': bool(buffer_expression and buffer_expression.strip()),
        'has_combine_operator': has_combine_operator,
        'spatial_exists_clauses': []
    }

    # Check for spatial filter (EXISTS clauses)
    if source_layer_subset:
        exists_clauses = extract_exists_clauses(source_layer_subset)
        context['has_spatial_filter'] = len(exists_clauses) > 0
        context['spatial_exists_clauses'] = exists_clauses

    # Determine scenario
    if context['has_spatial_filter'] and context['has_buffer_expression']:
        if context['has_custom_expression']:
            scenario = 'spatial_chain_with_custom'
            logger.info("🔗 Filter Chain Scenario: SPATIAL_CHAIN_WITH_CUSTOM")
            logger.info("   → Spatial filter + buffer expression + custom expression")
            logger.info("   → Strategy: Chain spatial filters, custom expression for source only")
        else:
            scenario = 'spatial_chain'
            logger.info("🔗 Filter Chain Scenario: SPATIAL_CHAIN")
            logger.info("   → Spatial filter + buffer expression")
            logger.info("   → Strategy: Chain both spatial filters for distant layers")
    elif context['has_spatial_filter'] and context['has_custom_expression']:
        scenario = 'spatial_with_custom'
        logger.info("🔗 Filter Chain Scenario: SPATIAL_WITH_CUSTOM")
        logger.info("   → Spatial filter + custom expression (exploring)")
    elif context['has_spatial_filter']:
        scenario = 'spatial_only'
        logger.info("🔗 Filter Chain Scenario: SPATIAL_ONLY")
    elif context['has_custom_expression']:
        scenario = 'custom_only'
        logger.info("🔗 Filter Chain Scenario: CUSTOM_ONLY")
    else:
        scenario = 'none'
        logger.info("🔗 Filter Chain Scenario: NONE")

    return scenario, context


def combine_with_old_subset(
    new_expression: str,
    old_subset: str,
    combine_operator: Optional[str],
    provider_type: str = 'postgresql',
    optimize_duplicates_fn: Optional[callable] = None
) -> str:
    """
    Combine new expression with existing subset string using combine operator.

    Uses logical operators (AND, AND NOT, OR) for source layer filtering.

    Process:
    1. REPLACE (operator None): new expression only
    2. Identical expressions under AND / OR: new expression only (X AND X = X)
    3. OGR subset written as a full SELECT statement: combine its WHERE body
    4. Combine ``( old ) <operator> ( new )``
    5. Optimize duplicate IN clauses

    2026-10-17: the shortcuts on textual inclusion are gone. ``"id" = 1`` is
    a substring of ``"id" = 12``, so AND returned ``"id" = 12`` alone; an
    inclusion returned one side whatever the operator; identical expressions
    under AND NOT returned X instead of nothing. The OGR branch no longer
    drops an old subset with FROM in a value nor cuts an R-tree subset after
    its first WHERE.

    Args:
        new_expression: New filter expression
        old_subset: Existing subset string from layer
        combine_operator: Logical operator ('AND', 'OR', 'AND NOT', None for REPLACE)
        provider_type: Provider type ('postgresql', 'spatialite', 'ogr')
        optimize_duplicates_fn: Optional callback to optimize duplicate IN clauses
            Signature: optimize_duplicates_fn(expression: str) -> str

    Returns:
        str: Combined expression
    """
    # No existing filter: the new expression, NOT ( new ) under AND NOT
    if not old_subset:
        return combine_without_old_subset(new_expression, combine_operator)

    # If REPLACE operator (None), return new expression only
    if combine_operator is None:
        logger.info("FilterMate: REPLACE operator - using new expression only")
        return new_expression

    # Default to AND if no operator specified (preserve existing filters)
    if not combine_operator:
        combine_operator = 'AND'
        logger.info(
            "FilterMate: No combine operator specified, using AND by default "
            "to preserve existing filter"
        )

    # If expressions are identical, don't duplicate (exact for AND and OR only)
    if combine_operator in ('AND', 'OR') and _same_expression(new_expression, old_subset):
        logger.info("FilterMate: New expression identical to old subset - skipping duplication")
        return new_expression

    # OGR subset written as a full statement (``SELECT * FROM t WHERE ...``):
    # only its WHERE body can be combined.
    if provider_type == 'ogr':
        where_body = _ogr_statement_where(old_subset)
        if where_body is not None:
            logger.info(f"FilterMate: Extracted WHERE clause for OGR: {where_body[:80]}...")
            old_subset = where_body

    if 'EXISTS' in old_subset.upper():
        logger.debug(f"FilterMate: Combining an EXISTS subset with {combine_operator}: {old_subset[:150]}...")

    combined = wrap_combination(old_subset, combine_operator, new_expression)

    # Optimize duplicate IN clauses if callback provided
    if optimize_duplicates_fn:
        optimized = optimize_duplicates_fn(combined)
        if optimized != combined:
            original_len = len(combined)
            optimized_len = len(optimized)
            savings = original_len - optimized_len
            logger.info(
                f"FilterMate: OPTIMIZATION - Reduced expression size from {original_len} "
                f"to {optimized_len} bytes ({savings} bytes saved, "
                f"{100 * savings / original_len:.1f}% reduction)"
            )
            return optimized

    return combined


def should_replace_old_subset(old_subset: str) -> tuple:
    """
    Check if old subset contains patterns that should trigger replacement instead of combination.

    Patterns that require replacement:
    - __source alias OUTSIDE of EXISTS subqueries (invalid context)
    - FilterMate materialized view references
    - QGIS style/symbology expressions

    NOTE: EXISTS subqueries and spatial predicates are now combinable (v4.2.8+).
    These patterns no longer trigger automatic replacement.
    __source INSIDE EXISTS is valid and should NOT trigger replacement (v4.2.9).

    Args:
        old_subset: Existing subset string to check

    Returns:
        tuple: (should_replace: bool, reasons: list of str)
    """
    import re

    if not old_subset:
        return False, []

    reasons = []
    old_subset.upper()

    # Pattern 1: __source alias - ONLY if OUTSIDE of EXISTS subqueries
    # v4.2.9 FIX: __source INSIDE EXISTS is valid (self-contained alias scope)
    # Only trigger replacement if __source appears OUTSIDE EXISTS context
    if '__source' in old_subset.lower():
        # Check if ALL occurrences of __source are inside EXISTS
        # If any __source is OUTSIDE EXISTS, trigger replacement
        exists_clauses = extract_exists_clauses(old_subset)
        if exists_clauses:
            # Extract all EXISTS SQL
            ' '.join([c['sql'] for c in exists_clauses])

            # Remove EXISTS portions from old_subset to check remaining
            remaining = old_subset
            for clause in sorted(exists_clauses, key=lambda c: c['start'], reverse=True):
                remaining = remaining[:clause['start']] + remaining[clause['end']:]

            # If __source still exists in remaining (outside EXISTS), that's invalid
            if '__source' in remaining.lower():
                reasons.append("__source alias outside EXISTS context")
                logger.debug("   ⚠️ Found __source OUTSIDE EXISTS - will replace")
            else:
                # All __source are inside EXISTS - this is VALID for chaining!
                logger.debug("   ✅ All __source references inside EXISTS - combinable")
        else:
            # No EXISTS found but __source present - invalid
            reasons.append("__source alias without EXISTS context")

    # Pattern 2: EXISTS subquery - NO LONGER TRIGGERS REPLACEMENT (v4.2.8+)
    # We can now combine EXISTS patterns intelligently: EXISTS(...) AND (new_filter)
    # if 'EXISTS (' in old_subset_upper or 'EXISTS(' in old_subset_upper:
    #     reasons.append("EXISTS subquery")

    # Pattern 3: Spatial predicates - NO LONGER TRIGGERS REPLACEMENT (v4.2.8+)
    # Spatial filters can be combined with attribute filters
    # spatial_predicates = [
    #     'ST_INTERSECTS', 'ST_CONTAINS', 'ST_WITHIN', 'ST_TOUCHES',
    #     'ST_OVERLAPS', 'ST_CROSSES', 'ST_DISJOINT', 'ST_EQUALS',
    #     'ST_DWITHIN', 'ST_COVERS', 'ST_COVEREDBY'
    # ]
    # if any(pred in old_subset_upper for pred in spatial_predicates):
    #     reasons.append("spatial predicate")

    # Pattern 4: FilterMate materialized view reference
    if re.search(
        r'IN\s*\(\s*SELECT.*FROM\s+["\']?filter_mate_temp["\']?\s*\.\s*["\']?mv_',
        old_subset,
        re.IGNORECASE | re.DOTALL
    ):
        reasons.append("FilterMate materialized view (mv_)")

    # Pattern 5: QGIS style/symbology expressions
    style_patterns = [
        r'AND\s+TRUE\s*\)',
        r'THEN\s+true',
        r'THEN\s+false',
        r'SELECT\s+CASE',
        r'\)\s*AND\s+TRUE\s*\)',
    ]
    if any(re.search(pattern, old_subset, re.IGNORECASE) for pattern in style_patterns):
        reasons.append("QGIS style pattern")

    return bool(reasons), reasons


def combine_with_old_filter(
    new_expression: str,
    old_subset: Optional[str],
    combine_operator: Optional[str] = 'AND',
    sanitize_fn: Optional[callable] = None
) -> str:
    """
    Combine new expression with existing layer filter.

    Similar to combine_with_old_subset but for distant layer filtering.
    Handles special patterns that should trigger replacement instead of combination.

    Args:
        new_expression: New filter expression
        old_subset: Existing subset string from layer
        combine_operator: Logical operator ('AND', 'OR', 'AND NOT'), None to replace
        sanitize_fn: Optional callback to sanitize old_subset

    Returns:
        str: Combined or replaced expression
    """
    # No existing filter: the new expression, NOT (new) under AND NOT (2026-11-12)
    if not old_subset:
        return combine_without_old_subset(new_expression, combine_operator)

    # Sanitize if callback provided
    if sanitize_fn:
        old_subset = sanitize_fn(old_subset)
        if not old_subset:
            return combine_without_old_subset(new_expression, combine_operator)

    # Check if we should replace instead of combine
    should_replace, reasons = should_replace_old_subset(old_subset)
    if should_replace:
        logger.info(f"Old subset contains {', '.join(reasons)} - replacing instead of combining")
        return new_expression

    # No operator: REPLACE, as combine_with_old_subset and the backends
    # (2026-10-17: it defaulted to AND, keeping a filter the user replaced)
    if not combine_operator:
        logger.info("No combine operator (combination off) - replacing the old subset")
        return new_expression

    return f"({closable(old_subset)}) {combine_operator} ({closable(new_expression)})"
