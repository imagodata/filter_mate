# -*- coding: utf-8 -*-
"""Checks of the code and the models the agent shows on a card, without QGIS and without running anything (2026-12-01).

Plain Python. The code is read as text: ``compile`` to an AST and a walk of the tree, never ``exec``, never an import
of the code. The first time a script runs is when the user clicks Install and QGIS loads it.
"""
import ast
import re
import warnings
from typing import Any, List, Tuple

KINDS = ("pyqgis", "processing_script", "model")
MAX_CODE = 60_000
NAME_PATTERN = r"^[A-Za-z][A-Za-z0-9_]{0,79}$"  # the same as the names of a model (processing_models._IDENTIFIER)
# Names Windows keeps for its devices, in any case and whatever follows the dot: CON.py is no file there.
RESERVED_NAMES = frozenset(["con", "prn", "aux", "nul"] + [f"{port}{number}" for port in ("com", "lpt")
                                                           for number in range(10)])
# Characters that make code read otherwise than it runs ("Trojan Source"): the bidirectional controls, and the
# characters of no width.
HIDDEN = re.compile("[\u061c\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]")  # U+061C: the Arabic letter mark

BASE_CLASS = "QgsProcessingAlgorithm"
ALGORITHM_METHODS = ("name", "createInstance", "initAlgorithm", "processAlgorithm")


def reserved_name(name: str) -> bool:
    """Whether ``name`` (of a file, before its suffix) is one Windows keeps for a device (``RESERVED_NAMES``)."""
    return str(name).lower() in RESERVED_NAMES


def _hidden_problem(code: str) -> str:
    """"" when the code holds no character of ``HIDDEN``, else ``line N: U+XXXX ...`` for the first one."""
    found = HIDDEN.search(code)
    if found is None:
        return ""
    line = code.count("\n", 0, found.start()) + 1
    return (f"line {line}: U+{ord(found.group()):04X}, a character that is not seen and makes the code read otherwise "
            "than it runs: remove it")


def _registers_alg(node: ast.AST) -> bool:
    """Whether a decorator is ``@alg`` or ``@alg(...)``: what QGIS registers. ``@alg.input(...)`` alone is not."""
    node = node.func if isinstance(node, ast.Call) else node
    return isinstance(node, ast.Name) and node.id == "alg"


def _base_name(node: ast.AST) -> str:
    """The last name of a base class: ``QgsProcessingAlgorithm`` of ``QgsProcessingAlgorithm`` or ``core.X``."""
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _syntax_problem(code: str) -> Tuple[Any, str]:
    """``(tree, "")`` for code that compiles, else ``(None, "line N: message")`` or a sentence."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # a SyntaxWarning (an invalid escape) is the code's, not a line of our log
            tree = ast.parse(code, filename="<code>")
            compile(tree, "<code>", "exec")  # what the parser alone lets through (a return outside a function...)
    except SyntaxError as exc:
        return None, f"line {exc.lineno or 1}: {exc.msg}"
    except (ValueError, RecursionError, MemoryError) as exc:
        return None, f"the code cannot be read: {exc}"
    return tree, ""


def _algorithm_problem(tree: ast.AST) -> str:
    """"" when the tree defines a Processing algorithm (a class, or a function with ``@alg``), else what is missing."""
    missing = ""
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if any(_registers_alg(decorator) for decorator in node.decorator_list):
                return ""
        elif isinstance(node, ast.ClassDef) and any(_base_name(base).endswith(BASE_CLASS) for base in node.bases):
            defined = {item.name for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
            absent = [method for method in ALGORITHM_METHODS if method not in defined]
            if not absent:
                return ""
            missing = missing or f"class {node.name} lacks {', '.join(absent)}"
    return missing or (
        f"a Processing script defines a class that derives from {BASE_CLASS} (with {', '.join(ALGORITHM_METHODS)}) "
        "or a function decorated with @alg")


def code_problem(kind: str, code: str) -> str:
    """What is wrong with ``code`` of this ``kind``, without running it: "" when fine, else ``line N: message`` or
    a sentence the agent reads to fix it. A model has no code here (``build_model`` checks its definition).
    """
    if kind not in KINDS:
        return f"kind is one of {', '.join(KINDS)}"
    if kind == "model":
        return ""
    if not isinstance(code, str) or not code.strip():
        return "the code is empty"
    if len(code) > MAX_CODE:
        return f"the code is {len(code):,} characters; {MAX_CODE:,} at most"
    hidden = _hidden_problem(code)
    if hidden:
        return hidden
    tree, problem = _syntax_problem(code)
    if problem or kind == "pyqgis":
        return problem
    return _algorithm_problem(tree)


def model_outline(definition: Any) -> List[Tuple[str, List[str]]]:
    """A model definition (the JSON ``build_model`` reads) as readable lists, without QGIS:
    ``[("Inputs", names), ("Steps", ["id: algorithm_id"]), ("Outputs", names)]``. What is not well formed is left out;
    ``build_model`` is the one that refuses it.
    """
    definition = definition if isinstance(definition, dict) else {}

    def items(key: str) -> List[dict]:
        found = definition.get(key)
        return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []

    return [
        ("Inputs", [str(item["name"]) for item in items("inputs") if item.get("name")]),
        ("Steps", [f"{item.get('id', '')}: {item.get('algorithm_id', '')}" for item in items("steps")]),
        ("Outputs", [str(item["name"]) for item in items("outputs") if item.get("name")]),
    ]
