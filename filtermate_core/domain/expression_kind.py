"""What an expression is for: a filter (it returns true or false) or a display (a field, a label, a value).

PURE PYTHON, no QGIS: the rule is shared by the validation of the plugin and by the compilation of a panel's pass
(core/modules/spatial.is_display_expression), which runs without QGIS.
"""
import re
from typing import List

from ..filter.sql_quotes import has_comparison_operator, mask_quoted, matching_close, strip_outer_parens

# The functions that answer true or false, those of QGIS and those of the SQL of PostGIS and SpatiaLite
_TESTS = (
    r'(?:st_|mbr)?(?:contains|crosses|disjoint|intersects|overlaps|touches|within)|intersects_bbox|ptdistwithin|mbrequal'
    r'|st_(?:3d)?(?:intersects|dwithin|dfullywithin)|st_(?:containsproperly|coveredby|covers|(?:ordering)?equals)'
    r'|st_pointinsidecircle|is_(?:closed|directory|empty|empty_or_null|file|multipart|valid)|isnull|isnotnull'
    r'|array_(?:all|contains)|map_exist|file_exists|regexp_match|to_bool|exists'
)
_OVERLAYS = r'overlay_(?:contains|crosses|disjoint|equals|intersects|touches|within)'
_TEST_RE = re.compile(_TESTS, re.IGNORECASE)
_OVERLAY_RE = re.compile(_OVERLAYS, re.IGNORECASE)
_TEST_CALL_RE = re.compile(rf'\b(?:{_TESTS}|{_OVERLAYS})\s*\(', re.IGNORECASE)
_CALL_RE = re.compile(r'([A-Za-z_]\w*)\s*\(')
_CASE_RE = re.compile(r'CASE\b.*\bEND\Z', re.IGNORECASE | re.DOTALL)
_TRUE_OR_FALSE_RE = re.compile(r'\b(?:TRUE|FALSE)\b', re.IGNORECASE)
_SQL_TEST_RE = re.compile(r'\b(?:NOTNULL|ISNULL)\s*(?=\Z|\))|\bXOR\b', re.IGNORECASE)  # "name" NOTNULL
_VARIABLE_RE = re.compile(r'@(?=\w)')  # a variable of QGIS, not the @ operator of PostgreSQL
_COMMENT_RE = re.compile('\x06\\d+\x07')  # masked, see sql_quotes
_COMMA_OR_BRACKET_RE = re.compile(r'[,()\[\]]')


def _arguments(masked: str) -> List[str]:
    """The arguments of a call, cut at the commas outside its own calls and brackets."""
    cuts, depth = [-1], 0
    for match in _COMMA_OR_BRACKET_RE.finditer(masked):
        if match.group() == ',':
            if depth == 0:
                cuts.append(match.start())
        else:
            depth += 1 if match.group() in '([' else -1
    return [masked[start + 1:end] for start, end in zip(cuts, cuts[1:] + [len(masked)])]


def _answers(masked: str) -> bool:
    """Whether masked text without an operator is one test, not a value made with one (``concat("a", is_valid(...))``)."""
    text = strip_outer_parens(masked)
    call = _CALL_RE.match(text)
    if not call or matching_close(text, call.end() - 1) != len(text) - 1:
        return bool(_CASE_RE.match(text) and _TEST_CALL_RE.search(text) and _TRUE_OR_FALSE_RE.search(text))
    name, arguments = call.group(1).lower(), _arguments(text[call.end():-1])
    if name in ('coalesce', 'try'):
        return _answers(arguments[0])
    if name == 'with_variable':
        return _answers(arguments[-1])
    if name == 'if':  # one of its values, not the answer of its test
        return bool(_TEST_CALL_RE.search(text)) and any(
            _answers(value) or _TRUE_OR_FALSE_RE.fullmatch(value.strip()) for value in arguments[1:])
    if name in ('relate', 'st_relate'):  # with a pattern; the pattern itself without one
        return len(arguments) == 3
    if _OVERLAY_RE.fullmatch(name):  # with a second argument, the values of the other layer
        return len(arguments) == 1
    return bool(_TEST_RE.fullmatch(name))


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

    2026-12-27: operators are whole words outside quotes (has_comparison_operator), or the expression is one function
    that answers true or false. The former list was searched as text: a lone field named "importance", ORIGINE or
    code_insee (OR, IN) was a filter, and so were within() and contains(), but not touches() nor regexp_match().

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
        >>> is_filter_expression('regexp_match("name", \'^A\')')
        True
    """
    masked, _ = mask_quoted(expression or '')
    text = _VARIABLE_RE.sub('', _COMMENT_RE.sub(' ', masked)).strip()
    return has_comparison_operator(text) or bool(_SQL_TEST_RE.search(text)) or _answers(text)
