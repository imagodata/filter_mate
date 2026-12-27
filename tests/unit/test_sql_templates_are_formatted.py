# -*- coding: utf-8 -*-
"""Guard against SQL/text templates that lost their ``f`` prefix.

The plugin-checker clean-up of 2026-02-10 stripped the ``f`` prefix of dozens
of triple-quoted SQL templates: the placeholders were then sent verbatim to the
database (``CREATE MATERIALIZED VIEW {full_name} AS`` → ``syntax error at or
near "{"``) and the fast paths silently fell back to slow ones. This test scans
the package for string literals holding ``{identifier}`` placeholders that are
neither f-strings nor ``.format()``-ed.
"""
from __future__ import annotations

import ast
import os
import re
from typing import Iterator, Set, Tuple

PROJECT_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
SKIP_DIRS = {"tests", "_bmad", "_bmad-output", "dist", "knowledge", ".claude", "docs",
             "__pycache__", "scripts", "filtermate_api", ".git", "venv", ".venv"}
PLACEHOLDER = re.compile(r"\{[a-z_][a-z_0-9]*(\.[a-z_][a-z_0-9]*)*\}")

# Templates formatted somewhere else than in their own function/statement.
ALLOWLIST = {
    ("adapters/backends/postgresql/cleanup.py", "SESSION_VIEW_PATTERN"),
    ("adapters/agent/modules_tools.py", "WIDGET_PANELS_FULL"),
    ("adapters/agent/modules_tools.py", "WIDGET_PANEL_FULL"),
    ("adapters/agent/modules_tools.py", "SPLIT_SMALL"),
    ("adapters/agent/modules_tools.py", "SPLIT_CHAINED"),
    ("adapters/agent/modules_tools.py", "FILTERING_NEXT"),  # filled where the first widget above FILTERING is made
    ("adapters/agent/modules_tools.py", "ABOVE_REFUSED"),  # filled by create_module, with why the duo was refused
    ("adapters/agent/modules_tools.py", "NOT_ABOVE"),  # filled by create_widget, with why its new panel is alone
    ("adapters/agent/modules_tools.py", "OWN_FILTER"),  # filled by run, with the panel of the answer
    ("adapters/agent/modules_tools.py", "OWN_FILTER_KEPT"),
    ("adapters/agent/modules_tools.py", "UNDER_AGAIN"),
    ("adapters/agent/modules_tools.py", "HIDDEN_ROW"),  # the refusals of set_widget
    ("core/modules/row_look.py", "PLACE_REFUSED"),  # the refusal of a position (#258), filled where it is read
    ("adapters/agent/modules_tools.py", "SET_WHOLE"),
    ("config/config.py", "_MARGIN_SETTINGS_KEY"),  # filled for each kind of layer by the functions that move them
    ("core/modules/band_words.py", "BY"),  # filled by band_words._said, with the sentences of WORDS
    ("core/modules/band_words.py", "ALSO"),
    ("core/modules/band_words.py", "FILTERED_BY"),
    ("infrastructure/wording.py", "PATTERN"),  # filled by labelled, when no translation can be
    ("infrastructure/invalid_features_note.py", "MESSAGE"),  # filled by message, one or the other
    ("infrastructure/invalid_features_note.py", "words"),
}
# QSS templates use their own ``{token}`` substitution tables.
# Tile templates keep their ``{z}``, ``{x}``, ``{y}``: QGIS replaces them, for each tile it asks.
SKIP_PREFIXES = ("ui/styles/", "ui/layout/", "core/agent/basemaps.py")
# The tokens of a tile address alone, wherever they are written (2026-11-27: core/agent/sources.py tells an XYZ
# source by them): nothing formats them, and no SQL template holds only these.
TILE_TOKENS = frozenset({"{z}", "{x}", "{y}"})
# A table of sentences, each translated there (``_tr``) for the catalogues and filled where it is said.
TRANSLATED_TABLE = "ui/widgets/criteria_band.py"


def _python_files() -> Iterator[str]:
    for dirpath, dirnames, filenames in os.walk(PROJECT_ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name.endswith(".py"):
                yield os.path.join(dirpath, name)


def _add_parents(tree: ast.AST) -> None:
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            child._parent = node  # type: ignore[attr-defined]


def _enclosing_function(node: ast.AST) -> ast.AST:
    while node is not None and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
        node = getattr(node, "_parent", None)
    return node


def _named(node: ast.AST) -> ast.AST:
    """The assignment a string goes to through ``_tr(…)`` and a choice between two (``… if … else …``); ``node``
    itself otherwise."""
    found = node
    while True:
        if isinstance(found, ast.Call) and isinstance(found.func, ast.Name) and found.func.id == "_tr":
            found = getattr(found, "_parent", None)
        elif isinstance(found, ast.IfExp):
            found = getattr(found, "_parent", None)
        else:
            break
    return found if isinstance(found, ast.Assign) else node


def _names(node: ast.AST) -> Set[str]:
    return {found.id for found in ast.walk(node) if isinstance(found, ast.Name)}


def _formatted_names(tree: ast.AST) -> Set[str]:
    """The names of a module that something fills: ``NAME.format(…)``, ``NAME % …``, one of several
    (``(ONE if … else OTHER).format(…)``), or each in turn (``for words, found in ((ONE, …), (OTHER, …)):`` then
    ``words.format(…)``)."""
    filled: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            filled |= _names(node.func.value)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            filled |= _names(node.left)
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.comprehension)) and _names(node.target) & filled:
            filled |= _names(node.iter)
    return filled


def _unformatted_templates(path: str) -> Iterator[Tuple[int, str]]:
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    _add_parents(tree)
    filled = _formatted_names(tree)
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        if not PLACEHOLDER.search(node.value):
            continue
        if all(match.group(0) in TILE_TOKENS for match in PLACEHOLDER.finditer(node.value)):
            continue
        parent = getattr(node, "_parent", None)
        # docstrings, f-string parts, dict keys/values (lookup tables)
        if isinstance(parent, (ast.Expr, ast.JoinedStr, ast.Dict)):
            continue
        # « "{label}" not in pattern »: a name looked for in a sentence, nothing to fill
        if isinstance(parent, ast.Compare):
            continue
        if isinstance(parent, ast.Attribute) and parent.attr == "format":
            continue
        # logging calls use %-style or are diagnostics
        if isinstance(parent, ast.Call):
            func = parent.func
            if isinstance(func, ast.Attribute) and func.attr in {
                "debug", "info", "warning", "error", "critical", "log", "exception",
                "log_debug", "log_info", "log_warning", "log_error", "translate", "tr",
            }:
                continue
            # a table of sentences, each translated there: a lookup table, as above
            if isinstance(func, ast.Name) and func.id == "_tr" and isinstance(getattr(parent, "_parent", None), ast.Dict):
                continue
            # the sentences of the band, translated one by one and filled by core/modules/band_words.py
            if isinstance(func, ast.Name) and func.id == "_tr" and path.replace(os.sep, "/").endswith(TRANSLATED_TABLE):
                continue
        stmt = parent
        while stmt is not None and not isinstance(stmt, ast.stmt):
            stmt = getattr(stmt, "_parent", None)
        stmt_src = ast.get_source_segment(src, stmt) or ""
        if ".format(" in stmt_src or " % " in stmt_src:
            continue
        # A sentence translated, kept under a name and filled further down: ``text = _tr("… {title} …")``, or one
        # of two (``text = _tr(…) if … else _tr(…)``), then ``text.format(title=…)``.
        parent = _named(parent)
        if isinstance(parent, ast.Assign) and parent.targets and isinstance(parent.targets[0], ast.Name):
            name = parent.targets[0].id
            rel = os.path.relpath(path, PROJECT_ROOT).replace(os.sep, "/")
            if (rel, name) in ALLOWLIST:
                continue
            scope = _enclosing_function(parent)
            # A sentence of the module (``OFF = "{ids}: turned off…"``), filled by a function further down: a module
            # has no source segment of its own, so every such sentence was reported (red from 26/12/2026 on
            # core/modules/panel_review.py, whose sentences are all filled).
            if isinstance(scope, ast.Module) and name in filled:
                continue
            fn_src = ast.get_source_segment(src, scope) or ""
            if re.search(rf"\b{re.escape(name)}\.format\(", fn_src) or re.search(rf"\b{re.escape(name)}\s*%\s", fn_src):
                continue
        yield node.lineno, node.value.strip().splitlines()[0][:80]


def test_no_template_left_unformatted():
    offenders = []
    for path in _python_files():
        rel = os.path.relpath(path, PROJECT_ROOT).replace(os.sep, "/")
        if rel.startswith(SKIP_PREFIXES):
            continue
        for lineno, preview in _unformatted_templates(path):
            offenders.append(f"{rel}:{lineno}: {preview!r}")
    assert not offenders, (
        "Placeholders never formatted (missing f prefix or .format()):\n  " + "\n  ".join(offenders)
    )


def _reported(tmp_path, source: str):
    path = tmp_path / "sentences.py"
    path.write_text(source, encoding="utf-8")
    return [preview for _line, preview in _unformatted_templates(str(path))]


def test_a_sentence_of_the_module_filled_further_down_is_not_reported(tmp_path):
    assert _reported(tmp_path, (
        'OFF = "{ids}: turned off."\n'
        'GONE = "{ids}: gone."\n'
        'LESS = "{ids}: fewer."\n'
        'ONE = "{ids}: one."\n'
        'OTHER = "{ids}: other."\n'
        'OLD = "%s of {ids}"\n'
        'def remarks(rows, lost):\n'
        '    out = [OFF.format(ids=rows), (GONE if lost else LESS).format(ids=rows), OLD % rows]\n'
        '    for words, found in ((ONE, rows), (OTHER, lost)):\n'
        '        out.append(words.format(ids=found))\n'
        '    return out\n')) == []


def test_a_sentence_of_the_module_nothing_fills_is_still_reported(tmp_path):
    assert _reported(tmp_path, (
        'VIEW = "CREATE MATERIALIZED VIEW {full_name} AS"\n'
        'OFF = "{ids}: turned off."\n'
        'def remarks(rows, cursor):\n'
        '    cursor.execute(VIEW)\n'
        '    return OFF.format(ids=rows)\n')) == ["CREATE MATERIALIZED VIEW {full_name} AS"]
