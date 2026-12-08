"""What an expression is for: a filter (it returns true or false) or a display (a field, a label, a value).

PURE PYTHON, no QGIS: the rule is shared by the validation of the plugin and by the compilation of a panel's pass
(core/modules/spatial.is_display_expression), which runs without QGIS.
"""
import re


def _blank_sql_string_literals(expr: str) -> str:
    """Replace the contents of single-quoted SQL string literals with spaces.

    Keeps the surrounding quotes and preserves string length so downstream
    regex indices stay aligned. Doubled '' inside a literal is treated as an
    escaped quote, matching SQL semantics.

    Used by is_filter_expression() to prevent operator characters trapped
    inside literals (notably `<` / `>` in `'<NULL>'` placeholders) from
    being mistaken for top-level comparison operators.
    """
    if not expr or "'" not in expr:
        return expr
    out = []
    i = 0
    n = len(expr)
    while i < n:
        c = expr[i]
        if c != "'":
            out.append(c)
            i += 1
            continue
        out.append("'")
        i += 1
        while i < n:
            if expr[i] == "'":
                if i + 1 < n and expr[i + 1] == "'":
                    # escaped '' inside the literal — blank both, stay inside
                    out.append("  ")
                    i += 2
                    continue
                out.append("'")
                i += 1
                break
            out.append(' ')
            i += 1
    return ''.join(out)


def is_filter_expression(expression: str) -> bool:
    """
    Determine if an expression is a filter expression (returns boolean).

    A filter expression is one that contains comparison or logical operators
    that would evaluate to True/False. Non-filter expressions include:
    - Simple field names (e.g., "nom_collaboratif_gauche")
    - COALESCE expressions (e.g., "COALESCE(field_a, field_b)")
    - CONCAT expressions
    - Aggregate functions (e.g., "count(field)")
    - Arithmetic expressions (e.g., "field_a + field_b")

    Args:
        expression: Expression string to analyze

    Returns:
        True if expression is a filter (boolean) expression, False otherwise

    Examples:
        >>> is_filter_expression('"field_name"')
        False
        >>> is_filter_expression('COALESCE("field_a", "field_b")')
        False
        >>> is_filter_expression('"population" > 1000')
        True
        >>> is_filter_expression('"status" = 1 AND "active" = true')
        True
        >>> is_filter_expression('"name" LIKE \'test%\'')
        True
        >>> is_filter_expression('"id" IN (1, 2, 3)')
        True
        >>> is_filter_expression('"name" IS NOT NULL')
        True
    """
    if not expression or not expression.strip():
        return False

    expr = expression.strip()

    # FIX 2026-04-23: blank single-quoted string literals before scanning for
    # operators. Without this, a display expression like
    # `COALESCE("id", '<NULL>')` leaks the '<' and '>' inside the '<NULL>'
    # literal into the operator scan, making the function report "this is a
    # filter" and causing the favorites controller to push a non-boolean
    # subset to PostgreSQL (→ "argument of WHERE must be type boolean").
    expr_scan = _blank_sql_string_literals(expr)
    expr_upper = expr_scan.upper()

    # List of comparison/logical operators that make an expression a filter
    # These operators return boolean values
    filter_operators = [
        # Comparison operators
        ' = ', ' != ', ' <> ',
        ' > ', ' < ', ' >= ', ' <= ',
        # String comparison operators (with spaces to avoid false positives)
        ' LIKE ', ' ILIKE ', ' SIMILAR TO ',
        ' ~ ', ' ~* ', ' !~ ', ' !~* ',  # PostgreSQL regex
        # NULL checks
        ' IS NULL', ' IS NOT NULL',
        ' ISNULL(', ' ISNOTNULL(',  # QGIS functions
        # Membership tests
        ' IN ', ' NOT IN ', ' IN(',
        ' BETWEEN ', ' NOT BETWEEN ',
        # Logical operators (indicate boolean expression)
        ' AND ', ' OR ', ' NOT ',
        # Existence checks
        'EXISTS ', 'EXISTS(',
        # Boolean literals (often part of comparisons)
        '= TRUE', '= FALSE', '= true', '= false',
        '!= TRUE', '!= FALSE', '!= true', '!= false',
    ]

    # Check if any filter operator is present
    for op in filter_operators:
        if op in expr_upper or op.strip() in expr_upper:
            return True

    # Check for operators without spaces (edge cases)
    # These patterns indicate comparisons
    # Pattern for comparisons like "field"=value, "field">value, etc.
    comparison_pattern = r'["\']?\w+["\']?\s*[!=<>]+\s*'
    if re.search(comparison_pattern, expr_scan):
        return True

    # If we get here, it's likely a non-filter expression
    # (field name, COALESCE, CONCAT, aggregate function, etc.)
    return False
