"""
Quote-aware rewriting of SQL / QGIS expression text.

2026-10-17: the sanitizer, the combiners and the QGIS -> SQL converters
rewrote whole strings with regular expressions, so the text of a value or of a
column name was rewritten too: ``"libelle" = 'Plages, dunes et sable'`` became
``'Plages, dunes AND sable'``, ``'Case-Pilote'`` became ``' CASE -Pilote'`` and
``"buffer_m"`` became ``"ST_Buffer_m"``. The helpers below hide the quoted
parts behind placeholders while a rewrite runs, then put them back verbatim.

- ``'...'`` is a string literal; ``''`` and ``\\'`` (QGIS) inside it are
  escaped quotes. ``$$...$$`` / ``$tag$...$tag$`` (PostgreSQL) is a literal too.
  A backslash is a plain character in the SQL of PostgreSQL and SQLite:
  ``'C:\\'`` is whole. See :func:`_mask` for which one a text is read as.
- ``"..."`` is an identifier, ``""`` inside it is an escaped quote.
- ``-- ...`` (to the end of the line, newline included) and ``/* ... */`` are
  comments: hidden like the rest, so nothing inside them is rewritten.
- An unterminated quote or comment runs to the end of the text (kept verbatim).

Placeholders are made of control characters and digits only: no regular
expression of the callers matches them as a word, a keyword, a quote, a
parenthesis or whitespace. Those control characters, when the text itself
contains them, are hidden too (restored verbatim, never read as placeholders).
"""

import functools
import re
from typing import Callable, List, Sequence, Tuple

# A masked string literal / identifier, as it appears in masked text.
LITERAL_PLACEHOLDER = '\x02\\d+\x03'
IDENTIFIER_PLACEHOLDER = '\x04\\d+\x05'

_PLACEHOLDER_RE = re.compile('[\x02\x04\x06](\\d+)[\x03\x05\x07]')

# One quoted run per match, scanned by the regex engine (a Python loop per
# character cost ~0.1 s per MB of subset).
_QGIS_LITERAL = r"""'(?:[^'\\]+|\\(?:.|\Z)|'')*(?:'|(?P<open>\Z))"""  # 'literal', '' and \' escapes
_SQL_LITERAL = r"""'(?:[^']+|'')*(?:'|(?P<open>\Z))"""  # 'literal', '' escapes only
_OTHER_QUOTED = (
    r'''|"(?:[^"]+|"")*(?:"|(?P<open_name>\Z))'''       # "identifier"
    r"""|\$(?P<tag>(?:[A-Za-z_]\w*)?)\$(?:.*?\$(?P=tag)\$|.*\Z)"""  # $$dollar quoted$$
    r"""|--[^\n]*\n?"""                                  # -- comment
    r"""|/\*(?:.*?\*/|.*\Z)"""                           # /* comment */
    r"""|[\x02-\x07]+"""                                 # the placeholders' own characters
)
_QUOTED_RE = re.compile(_QGIS_LITERAL + _OTHER_QUOTED, re.DOTALL)
_SQL_QUOTED_RE = re.compile(_SQL_LITERAL + _OTHER_QUOTED, re.DOTALL)
# What an SQL or a QGIS text never holds outside its quotes: two values side by side, without an operator or a
# keyword between them (a word before a literal is one: date '2026-12-28', E'...'), or an operator at the end.
_KEYWORDS = (r'(?:AND|OR|XOR|NOT|IN|IS|I?LIKE|BETWEEN|SIMILAR|ESCAPE|COLLATE|REGEXP|GLOB|MATCH|DIV|ISNULL|NOTNULL|CASE'
             r'|WHEN|THEN|ELSE|END|AS|SELECT|DISTINCT|FROM|JOIN|ON|WHERE|GROUP|ORDER|BY|HAVING|LIMIT|OFFSET|UNION|ASC|DESC)\b')
_SLIP_RE = re.compile(
    rf'[\x03\x05)]\s*(?!{_KEYWORDS})(?:[\w$\x02\x04]|@\w)|(?<![\w.$@])(?!{_KEYWORDS})\w+\s+(?!{_KEYWORDS})(?:[\w$]|@\w)'
    r'|[,=<>|+%/^~-]\s*\Z',
    re.IGNORECASE)
_COMMENT_RE = re.compile('\x06\\d+\x07')
_MASKED_CHARS = ("'", '"', '$', '-', '/', '\x02', '\x03', '\x04', '\x05', '\x06', '\x07')


def mask_quoted(text: str) -> Tuple[str, Sequence[str]]:
    """Replace string literals, identifiers and comments by placeholders.

    Args:
        text: SQL or QGIS expression text.

    Returns:
        Tuple of (masked text, quoted parts); :func:`unmask_quoted` restores.
        The parts are a tuple: the result is cached (a combination masks the
        same 100,000-key subset several times).
    """
    if not text or not any(char in text for char in _MASKED_CHARS):
        return text, ()
    return _mask(text)


@functools.lru_cache(maxsize=8)
def _mask(text: str) -> Tuple[str, Tuple[str, ...]]:
    """Mask ``text``, ``\\'`` read as an escaped quote (QGIS) unless SQL reads the text better.

    2026-12-27: ``"path" = 'C:\\' AND "note" = 'a  b'``, the subset of a
    PostgreSQL or SQLite layer, was cut in the middle of the next value, whose
    text was then rewritten. A quote taken for an escaped one turns the rest
    inside out: the words of a value stand outside the quotes, next to each
    other, and a quote or a parenthesis may stay open. The reading with fewer
    of these slips is the right one, then the one whose comments hold no lone
    apostrophe; QGIS when both read as well.
    """
    masked, parts, slips = _hide_quoted(_QUOTED_RE, text)
    if any(slips):
        as_sql = _hide_quoted(_SQL_QUOTED_RE, text)
        if as_sql[2] < slips:
            masked, parts, _ = as_sql
    return masked, parts


def _hide_quoted(pattern, text: str) -> Tuple[str, Tuple[str, ...], Tuple[int, int]]:
    """(masked text, quoted parts, slips of this reading and of its comments: looked for in a text with ``\\'``)."""
    parts: List[str] = []
    slips = lone = 0

    def _hide(match):
        nonlocal slips, lone
        slips += match.lastgroup in ('open', 'open_name')
        quoted = match.group()
        first = quoted[0]
        if first in ("'", '$'):
            opening, closing = '\x02', '\x03'
        elif first == '"':
            opening, closing = '\x04', '\x05'
        else:  # comment, stray control characters
            opening, closing = '\x06', '\x07'
            lone += quoted.count("'") % 2
        parts.append(quoted)
        return f'{opening}{len(parts) - 1}{closing}'

    masked = pattern.sub(_hide, text)
    if "\\'" not in text:
        return masked, tuple(parts), (0, 0)
    outside = _COMMENT_RE.sub(' ', masked)
    slips += (outside.count('(') != outside.count(')')) + len(_SLIP_RE.findall(outside))
    return masked, tuple(parts), (slips, lone)


def unmask_quoted(masked: str, parts: Sequence[str]) -> str:
    """Put back the quoted parts hidden by :func:`mask_quoted`."""
    if not parts:
        return masked
    return _PLACEHOLDER_RE.sub(lambda m: parts[int(m.group(1))], masked)


def map_outside_quotes(text: str, transform: Callable[[str], str]) -> str:
    """Apply ``transform`` to ``text`` with its quoted parts hidden.

    ``transform`` must keep the placeholders it is given (it may move or
    drop them, never edit them).
    """
    if not text:
        return text
    masked, parts = mask_quoted(text)
    return unmask_quoted(transform(masked), parts)


_PAREN_RE = re.compile(r'[()]')


def matching_close(masked: str, open_index: int) -> int:
    """Index of the ``)`` closing the ``(`` at ``open_index`` of masked text, -1 if none.

    Visits the parentheses only (a key list of 100,000 values has two).
    """
    depth = 0
    for match in _PAREN_RE.finditer(masked, open_index):
        if match.group() == '(':
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return match.start()
    return -1


def strip_outer_parens(masked: str) -> str:
    """``( x )`` -> ``x`` while the outer parentheses enclose the whole masked text."""
    text = masked.strip()
    while text.startswith('(') and text.endswith(')') and matching_close(text, 0) == len(text) - 1:
        text = text[1:-1].strip()
    return text


_COMPARISON_RE = re.compile(r'[=<>~@]|&&|\b(?:IN|LIKE|ILIKE|IS|BETWEEN|NOT|AND|OR|SIMILAR)\b', re.IGNORECASE)


def has_comparison_operator(expression: str) -> bool:
    """Whether ``expression`` holds a comparison / boolean operator outside quotes.

    2026-10-17: the callers tested ``'IN' in expression.upper()``, so
    ``"importance"``, ``"origine"`` or ``"ordre"`` (IN, OR in the name) passed
    for filters and ``( old ) AND ( "importance" )`` reached the provider.
    """
    masked, _ = mask_quoted(expression or '')
    return bool(_COMPARISON_RE.search(masked))


def qgis_literals_to_sql(parts: List[str]) -> List[str]:
    """QGIS string literals of ``parts`` written as SQL ones: ``\\'`` -> ``''``, ``\\\\`` -> ``\\``.

    For the QGIS -> SQL converters only (a QGIS expression may escape a quote
    with a backslash; SQL standard strings cannot). The quote that closes the
    literal is never an escaped one: ``'C:\\'`` stays as it is.
    """
    def _convert(part):
        if not part.startswith("'") or '\\' not in part:
            return part
        return "'" + re.sub(r"\\(['\\])", lambda m: "''" if m.group(1) == "'" else '\\', part[1:-1]) + part[-1]

    return [_convert(part) for part in parts]


# QGIS -> SQL rewrites shared by ExpressionService and the backends'
# converters. Both work on text masked by mask_quoted().

# QGIS functions returning a geometry: length() of one is a geometric length.
GEOMETRY_FUNCTIONS = frozenset((
    'buffer', 'single_sided_buffer', 'offset_curve', 'centroid', 'point_on_surface', 'pointonsurface',
    'convex_hull', 'convexhull', 'envelope', 'bounds', 'boundary', 'simplify', 'simplify_vw', 'smooth',
    'union', 'intersection', 'difference', 'sym_difference', 'symdifference', 'combine', 'collect',
    'transform', 'make_valid', 'makevalid', 'geometry', 'geometry_n', 'geometryn', 'start_point', 'startpoint',
    'end_point', 'endpoint', 'point_n', 'pointn', 'exterior_ring', 'exteriorring', 'interior_ring_n',
    'geom_from_wkt', 'geomfromtext', 'geom_from_gml', 'make_line', 'makeline', 'make_polygon', 'reverse',
    'translate', 'rotate', 'scale', 'segmentize', 'line_merge', 'shortest_line', 'line_substring',
    'densify_by_count', 'densify_by_distance', 'extend', 'force_rhr', 'force_2d', 'tapered_buffer',
))

_NUMBER = r'(?<![\w.\x02-\x07])(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?(?![\w.])'
_COLUMN = rf'(?:{IDENTIFIER_PLACEHOLDER}\s*\.\s*)?{IDENTIFIER_PLACEHOLDER}'
_OPERAND = rf'(?:{_COLUMN}(?:\s*::\s*\w+)?|{_NUMBER})'
_CHAIN_RE = re.compile(rf'{_OPERAND}(?:\s*[-+*/]\s*{_OPERAND})*')
_OPERAND_RE = re.compile(_OPERAND)
_COMPARED_AFTER_RE = re.compile(rf'\s*(?:<=|>=|<(?!>)|>)\s*[-+]?{_NUMBER}')
_COMPARED_BEFORE_RE = re.compile(rf'{_NUMBER}\s*(?:<=|>=|(?<!<)>|<(?!>))\s*$')
_CASTABLE_COLUMN_RE = re.compile(rf'({_COLUMN})(?!\s*(?:::|\.))')
_LENGTH_RE = re.compile(
    r'\blength(\s*\()(?=\s*(\$geometry\b|\$geom\b|\x04(\d+)\x05(?!\s*\.)|([A-Za-z_]\w*)\s*\())',
    re.IGNORECASE,
)


def _unquote(identifier: str) -> str:
    return identifier[1:-1].replace('""', '"')


def map_geometry_length(masked: str, parts: List[str], geometry_column: str, function: str) -> str:
    """``length(<geometry>)`` -> ``<function>(<geometry>)``, any other length() kept.

    A geometry is ``$geometry``, the layer's geometry column (case-insensitive)
    or a call of a function returning one (:data:`GEOMETRY_FUNCTIONS`, ``ST_``
    prefix allowed). 2026-10-17: in QGIS length(string) is its number of
    characters, ST_Length / GLength of a text is an error. ``parts`` are the
    quoted parts returned with ``masked``.
    """
    column = (geometry_column or '').lower()

    def _replace(match):
        argument, index, call = match.group(2), match.group(3), match.group(4)
        if index is not None:
            geometric = _unquote(parts[int(index)]).lower() == column
        elif call is not None:
            name = call.lower()
            geometric = name in GEOMETRY_FUNCTIONS or (name.startswith('st_') and name[3:] in GEOMETRY_FUNCTIONS)
        else:
            geometric = argument.startswith('$')
        return f'{function}{match.group(1)}' if geometric else match.group(0)

    return _LENGTH_RE.sub(_replace, masked)


def cast_numeric_operands(masked: str, cast: str, arithmetic: bool = False) -> str:
    """Cast the columns of a numeric term: ``"x" > 10`` -> ``"x"::numeric > 10``.

    A term is a chain of columns and numbers joined by + - * /. Its columns
    are cast when the term is compared (< > <= >=) with a number, or when it
    adds / multiplies... a number. With ``arithmetic`` (buffer expressions,
    numeric by definition) every column of a term with an operator is cast:
    ``"a" * "b"`` too. 2026-10-17: the cast was added whatever the other side,
    so ``"nature" <> 'Route'``, dates and now() comparisons failed in
    PostgreSQL (invalid input syntax for type numeric); ``"x" - "y" > 0`` now
    casts both columns. ``=``, ``<>`` and ``!=`` never cast. ``cast`` is a
    replacement template on the column (group 1).
    """
    if '\x04' not in masked:
        return masked

    def _cast(match):
        term = match.group()
        if '\x04' not in term:
            return term
        operated = not _OPERAND_RE.fullmatch(term)
        compared = bool(_COMPARED_AFTER_RE.match(masked, match.end())
                        or _COMPARED_BEFORE_RE.search(masked[max(0, match.start() - 64):match.start()]))
        if compared or (operated and (arithmetic or re.search(_NUMBER, term))):
            return _CASTABLE_COLUMN_RE.sub(lambda column: column.expand(cast), term)
        return term

    return _CHAIN_RE.sub(_cast, masked)
